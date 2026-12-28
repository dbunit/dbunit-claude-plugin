"""Tells the scripts of the skills which dbUnit repository a checkout is, what its releases are, and how a
local branch compares with the head of a pull request.

A script imports it from the plugin's scripts folder:

    sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..", "..", "scripts"))
    from dbunit_repository import github_repo  # noqa: E402

A bash script and a skill run it, and it prints one name in each line:

usage: dbunit_repository.py tags <repo>                the tags that a rewrite must not lose
       dbunit_repository.py base <repo> <head> <main>  the release tag or the commit that a branch grows from
       dbunit_repository.py repository <repo>          the GitHub repository, as <owner>/<name>
"""
import glob
import json
import os
import re
import subprocess
import sys

REPOS = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "repos")
SETTINGS = os.path.join(".claude", "repository.json")
VERSION = re.compile(r"(\d+)\.(\d+)\.(\d+)")
RELEASE_TAG = re.compile(r"((?:[A-Za-z][A-Za-z-]*-)?v?)" + VERSION.pattern)  # dbunit-3.5.4, v3.1.0, or 1.2.0
# A remote on GitHub: https://github.com/dbunit/dbunit-extension.git, git@github.com:dbunit/dbunit-extension.git, or with a port,
# as in ssh://git@ssh.github.com:443/dbunit/dbunit-extension.git, the address of GitHub for a network that blocks port 22.
GITHUB_URL = re.compile(r"(?:[a-z+]+://)?(?:[^/@]+@)?(?:ssh\.|www\.)?github\.com(?::\d+/|[:/])/*([^/]+/[^/]+?)(?:\.git)?/?", re.IGNORECASE)
NOTED = set()  # the repositories that check_released() printed its note about


def git(repo, *args):
    run = subprocess.run(["git", "-C", repo, *args], capture_output=True, text=True, encoding="utf-8")
    return run.stdout.strip() if run.returncode == 0 else ""


def repository_name(repo):
    """Returns the name of the origin remote's repository, or None without such a remote."""
    name = re.search(r"([^/:\\]+?)(?:\.git)?/?$", git(repo, "remote", "get-url", "origin"))
    return name.group(1) if name else None


def origin_repository(repo):
    """Returns the GitHub repository of the origin remote, such as dbunit/dbunit-extension, or "" for another host."""
    origin = GITHUB_URL.fullmatch(git(repo, "remote", "get-url", "origin"))
    return origin.group(1) if origin else ""


def origin_owner(repo):
    """Returns the owner of the origin remote on GitHub in lower case, such as dbunit, or "" for another host."""
    return origin_repository(repo).split("/")[0].lower()


def github_repo(repo):
    """Returns the GitHub repository of a checkout, such as dbunit/dbunit-extension.

    The repository setting names it, so that a fork uses the issues of the repository it was forked from.
    Without the setting, it is the one of the origin remote. It stops the script when that is not on GitHub:
    a script that writes to GitHub must not guess the repository.
    """
    setting = script_facts(repo).get("repository")
    if setting is not None:
        if not isinstance(setting, str) or not re.fullmatch(r"[\w.-]+/[\w.-]+", setting):
            sys.exit(f"the repository setting {setting!r} is not <owner>/<name>")
        return setting
    origin = origin_repository(repo)
    if not origin:
        sys.exit(f"{repo} has no origin remote on GitHub: pass --gh-repo <owner>/<name>, or set repository in {SETTINGS}")
    return origin


def local_head(repo, pull):
    """Returns the commit of the local branch of a pull request, or "" without one.

    A branch of a fork can have the name of one that the dbUnit repository has too, such as main. The local
    branch of that name is then not the one of the pull request. It is when origin is that fork.
    """
    name, owner = pull["headRefName"], (pull["headRepositoryOwner"] or {}).get("login") or "?"
    if pull["isCrossRepository"] and origin_owner(repo) != owner.lower() and git(repo, "rev-parse", "--verify", "-q", f"refs/remotes/origin/{name}"):
        return ""
    return git(repo, "rev-parse", "--verify", "-q", name)


def was_at(repo, ref, commit):
    """Says whether a branch was at the commit before, by its reflog in this clone.

    git reflog does not list the first commit of a branch that a clone made; --fork-point knows it too.
    """
    return git(repo, "merge-base", "--fork-point", ref, commit) == commit


def local_state(repo, pull, branch, local):
    """Returns how the commit of a local branch compares with the head of a pull request:

    head       it is the head
    behind     the head has all of its commits
    dropped    the same, but the branch had more of them before: someone moved it back in this clone
    ahead      it has all commits of the head, and commits of its own
    withdrawn  the same, but someone pushed it before: someone took its newest commits out elsewhere, or GitHub lags
    replaced   someone pushed it before, and then a rewrite of it from elsewhere: only the head is current
    rewritten  the branch was at the head before, and someone rewrote it in this clone: nobody pushed that
    diverged   each has commits that the other lacks, and the reflogs do not say which one is current

    The clone needs the commit of the head. This does not fetch the branch of the pull request: once
    origin/<branch> is up to date, Git no longer rejects a push --force-with-lease of a replaced branch.
    """
    name, head, owner = pull["headRefName"], pull["headRefOid"], (pull["headRepositoryOwner"] or {}).get("login") or "?"
    if local == head:
        return "head"
    common = git(repo, "merge-base", local, head)
    # origin/<branch> is another branch of the same name when origin is not the repository that has the head.
    of_origin = origin_owner(repo) == owner.lower() or not origin_owner(repo) and not pull["isCrossRepository"]
    pushed = of_origin and was_at(repo, f"refs/remotes/origin/{name}", local)
    if common == head:
        return "withdrawn" if pushed else "ahead"
    ref = git(repo, "rev-parse", "--symbolic-full-name", branch)  # The branch can be a full name; a hash has no name and no reflog.
    if common == local:
        # The newest commit of the head that the branch had, by its reflog; none when it was only at a commit on top of that one.
        return "dropped" if ref and git(repo, "merge-base", "--fork-point", ref, head) != local else "behind"
    rewritten = was_at(repo, ref, head)
    return "diverged" if pushed == rewritten else "replaced" if pushed else "rewritten"


def parse_version(text):
    """Returns the numbers of a version x.y.z, or None for other text."""
    match = VERSION.fullmatch(text or "")
    return tuple(int(part) for part in match.groups()) if match else None


def version_text(version):
    return ".".join(str(part) for part in version)


def release_tags(repo):
    """Maps the version of each release to its tag, such as (3, 5, 0) to dbunit-3.5.0, oldest first.

    When two products have the same version, only one of the two tags is in it.
    """
    return dict(sorted((version, tag) for tag, version in counted_tags(repo).items()))


def counted_tags(repo):
    """Maps the tag of each release that counts to its version, such as dbunit-3.5.0 to (3, 5, 0).

    Without the releaseTag setting, a repository can hold tags of an older naming, so only tags with the prefix of
    the newest version count.
    """
    versions = version_tags(repo)
    if versions and script_facts(repo).get("releaseTag") is None:
        prefix = {tag: RELEASE_TAG.fullmatch(tag).group(1) for tag in versions}
        newest = prefix[max(versions, key=versions.get)]
        versions = {tag: version for tag, version in versions.items() if prefix[tag] == newest}
    return versions


def release_pattern(facts):
    """Returns the expression that matches a release tag, by the releaseTag setting, else RELEASE_TAG. Its last three
    groups are the numbers of the version. A setting that cannot work stops the script.
    """
    text = facts.get("releaseTag")
    if text is None:
        return RELEASE_TAG
    try:
        pattern = re.compile(text)
    except (re.error, TypeError) as error:
        sys.exit(f"the releaseTag setting {text!r} is no regular expression: {error}")
    if pattern.groups != 3:
        sys.exit(f"the releaseTag setting {text!r} needs three groups, the major, minor, and patch number, but has {pattern.groups}")
    return pattern


def check_released(repo, facts, tags, versions):
    """Stops the script when the repository has tags, and none is a release: then the releaseTag setting is missing or
    wrong. A repository without a release yet says so with the released setting, which counts until the first one.
    """
    released, setting = facts.get("released"), facts.get("releaseTag")
    if released is not None and not isinstance(released, bool):
        sys.exit(f"the released setting {released!r} has to be true or false")
    if versions and released is not False or not tags:
        return
    if versions:
        note = f"the released setting of {repo} is false, though {max(versions, key=versions.get)} is a release: take the setting out, or let releaseTag leave out that tag"
    else:
        none = f"the releaseTag setting {setting!r} matches none of the tags of {repo}, such as {tags[-1]}" if setting else \
            f"none of the tags of {repo}, such as {tags[-1]}, has the form of dbunit-3.5.4, v3.1.0, or 1.2.0"
        if released is not False:
            sys.exit(f"{none}: {'correct it' if setting else 'set releaseTag'} in {SETTINGS}, or, before the first release, set released there to false")
        note = f"{none}. The scripts go on without a release, as the released setting is false"
    if repo not in NOTED:
        NOTED.add(repo)
        print(f"NOTE: {note}", file=sys.stderr)


def version_tags(repo):
    """Maps each release tag to its version, such as dbunit-3.5.0 to (3, 5, 0). Only the expression says what a release is."""
    listed = subprocess.run(["git", "-C", repo, "tag"], capture_output=True, text=True, encoding="utf-8")
    if listed.returncode:
        sys.exit(f"could not read the tags of {repo}: {listed.stderr.strip()}")
    facts, tags, versions = script_facts(repo), listed.stdout.splitlines(), {}
    pattern = release_pattern(facts)
    for tag in tags:
        match = pattern.fullmatch(tag)
        if match:
            numbers = [part or "0" for part in match.groups()[-3:]]
            if not all(part.isdecimal() for part in numbers):
                sys.exit(f"the releaseTag setting {pattern.pattern!r} gives no version for the tag {tag}, but {numbers}")
            versions[tag] = tuple(int(part) for part in numbers)
    check_released(repo, facts, tags, versions)
    return versions


def branch_base(repo, head, main):
    """Returns what the own commits of a branch start from: the newest release tag that the branch grows from,
    when that tag is newer than the fork point of the branch from main, and else that fork point.
    """
    fork = git(repo, "merge-base", head, main)
    if not fork:
        sys.exit(f"{repo} has no commit that both {head} and {main} grow from")
    releases = version_tags(repo)
    tags = [tag for tag in git(repo, "tag", "--merged", head, "--contains", fork).splitlines() if tag in releases]
    return git(repo, "describe", "--tags", "--abbrev=0", *(f"--match={tag}" for tag in tags), head) if tags else fork


def first_release(repo, commit):
    """Returns the tag of the earliest release that has the commit, or None when no release has it."""
    versions = counted_tags(repo)
    containing = [tag for tag in git(repo, "tag", "--contains", commit).splitlines() if tag in versions]
    return min(containing, key=versions.get, default=None)


def next_minor(repo):
    """Returns the version after the newest x.y.0 release, such as 3.6.0, or None without such a release."""
    minors = [version for version in release_tags(repo) if version[2] == 0]
    return version_text((minors[-1][0], minors[-1][1] + 1, 0)) if minors else None


def script_facts(repo):
    """Returns the settings of the repository, or nothing without any.

    They are in its own .claude/repository.json. For a dbUnit repository, the plugin's repos/<name>.json has
    them, and one that is in both files counts as its own file says.
    """
    facts = {}
    for path in (os.path.join(REPOS, f"{repository_name(repo)}.json"), os.path.join(repo, SETTINGS)):
        if os.path.exists(path):
            with open(path, encoding="utf-8") as stream:
                try:
                    found = json.load(stream)
                except ValueError as error:
                    sys.exit(f"{path} is no JSON: {error}")
            if not isinstance(found, dict):
                sys.exit(f"{path} has to hold a JSON object")
            facts.update(found)
    return facts


def build_workflow(repo):
    """Returns the file name of the workflow that builds every branch, or None when it is not clear.

    The workflow setting names it. Without the setting, it is the one build-any-branch*.yml file.
    """
    setting = script_facts(repo).get("workflow")
    if setting:
        return setting
    found = glob.glob(os.path.join(glob.escape(repo), ".github", "workflows", "build-any-branch*.yml"))
    return os.path.basename(found[0]) if len(found) == 1 else None


def main(argv):
    sys.stdout.reconfigure(newline="\n")  # bash keeps the CR of a Windows line end
    if len(argv) == 2 and argv[0] == "tags":
        print("\n".join(version_tags(argv[1])))
    elif len(argv) == 4 and argv[0] == "base":
        print(branch_base(*argv[1:]))
    elif len(argv) == 2 and argv[0] == "repository":
        print(github_repo(argv[1]))
    else:
        sys.exit(__doc__)


if __name__ == "__main__":
    main(sys.argv[1:])
