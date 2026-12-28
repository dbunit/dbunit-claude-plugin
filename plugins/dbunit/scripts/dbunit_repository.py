"""Tells the scripts of the skills which dbUnit repository a checkout is, what its releases are, and how a
local branch compares with the head of a pull request.

A script imports it from the plugin's scripts folder:

    sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..", "..", "scripts"))
    from dbunit_repository import github_repo  # noqa: E402

A bash script and a skill run it, and it prints one name in each line:

usage: dbunit_repository.py tags <repo>                the tags that a rewrite must not lose
       dbunit_repository.py base <repo> <head> <main>  the release tag or the commit that a branch grows from
"""
import glob
import json
import os
import re
import subprocess
import sys

OWNER = "dbunit"
REPOS = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "repos")
VERSION = re.compile(r"(\d+)\.(\d+)\.(\d+)")
RELEASE_TAG = re.compile(r"((?:[A-Za-z][A-Za-z-]*-)?v?)" + VERSION.pattern)  # dbunit-3.5.4, v3.1.0, or 1.2.0
NAMES_VERSION = re.compile(r"\d\.\d")


def git(repo, *args):
    run = subprocess.run(["git", "-C", repo, *args], capture_output=True, text=True, encoding="utf-8")
    return run.stdout.strip() if run.returncode == 0 else ""


def repository_name(repo):
    """Returns the name of the origin remote's repository, or None without such a remote."""
    name = re.search(r"([^/:\\]+?)(?:\.git)?/?$", git(repo, "remote", "get-url", "origin"))
    return name.group(1) if name else None


def origin_owner(repo):
    """Returns the owner of the origin remote on GitHub in lower case, such as dbunit, or "" for another host."""
    owner = re.search(r"github\.com[:/]+([^/]+)/[^/]+/?$", git(repo, "remote", "get-url", "origin"))
    return owner.group(1).lower() if owner else ""


def github_repo(repo):
    """Returns the GitHub repository of a checkout, such as dbunit/dbunit-extension.

    The owner is always dbunit, so that a fork uses the issues of the repository it was forked from.
    It stops the script when the checkout has no origin remote: a script that writes to GitHub must
    not guess the repository.
    """
    name = repository_name(repo)
    if not name:
        sys.exit(f"{repo} has no origin remote that names its GitHub repository: pass --gh-repo <owner>/<name>")
    return f"{OWNER}/{name}"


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

    A repository can hold tags of an older naming, so only tags with the prefix of the newest version count.
    """
    found = {}
    for tag in git(repo, "tag").splitlines():
        match = RELEASE_TAG.fullmatch(tag)
        if match:
            found.setdefault(match.group(1), {})[tuple(int(part) for part in match.groups()[1:])] = tag
    if not found:
        return {}
    newest = max(found, key=lambda prefix: max(found[prefix]))
    return dict(sorted(found[newest].items()))


def version_tags(repo, *filters):
    """Returns every tag that names a version, also one such as v1.0.0-beta: what guards the releases must not miss one."""
    if not git(repo, "rev-parse", "--git-dir"):
        sys.exit(f"could not read the tags of {repo}")
    return [tag for tag in git(repo, "tag", *filters).splitlines() if NAMES_VERSION.search(tag)]


def branch_base(repo, head, main):
    """Returns what the own commits of a branch start from: the newest release tag that the branch grows from,
    when that tag is newer than the fork point of the branch from main, and else that fork point.
    """
    fork = git(repo, "merge-base", head, main)
    if not fork:
        sys.exit(f"{repo} has no commit that both {head} and {main} grow from")
    tags = version_tags(repo, "--merged", head, "--contains", fork)
    return git(repo, "describe", "--tags", "--abbrev=0", *(f"--match={tag}" for tag in tags), head) if tags else fork


def first_release(repo, commit):
    """Returns the tag of the earliest release that has the commit, or None when no release has it."""
    containing = set(git(repo, "tag", "--contains", commit).splitlines())
    return next((tag for tag in release_tags(repo).values() if tag in containing), None)


def next_minor(repo):
    """Returns the version after the newest x.y.0 release, such as 3.6.0, or None without such a release."""
    minors = [version for version in release_tags(repo) if version[2] == 0]
    return version_text((minors[-1][0], minors[-1][1] + 1, 0)) if minors else None


def script_facts(repo):
    """Returns what repos/<name>.json says about the repository, or nothing without such a file."""
    path = os.path.join(REPOS, f"{repository_name(repo)}.json")
    if not os.path.exists(path):
        return {}
    with open(path, encoding="utf-8") as stream:
        return json.load(stream)


def build_workflow(repo):
    """Returns the file name of the workflow that builds every branch, or None when it is not clear."""
    found = glob.glob(os.path.join(glob.escape(repo), ".github", "workflows", "build-any-branch*.yml"))
    return os.path.basename(found[0]) if len(found) == 1 else None


def main(argv):
    sys.stdout.reconfigure(newline="\n")  # bash keeps the CR of a Windows line end
    if len(argv) == 2 and argv[0] == "tags":
        print("\n".join(version_tags(argv[1])))
    elif len(argv) == 4 and argv[0] == "base":
        print(branch_base(*argv[1:]))
    else:
        sys.exit(__doc__)


if __name__ == "__main__":
    main(sys.argv[1:])
