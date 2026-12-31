"""Brings a checkout up to date with GitHub, and tells the scripts of the skills which repository it is, and what its
settings and its releases are.

A script imports it from the plugin's scripts folder:

    sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..", "..", "scripts"))
    from dbunit_repository import github_repo  # noqa: E402

A bash script and a skill run it, and it prints one name or command in each line:

usage: dbunit_repository.py tags <repo>                the tags that a rewrite must not lose
       dbunit_repository.py base <repo> <head> [main]  the release tag or the commit that a branch grows from
       dbunit_repository.py default-branch <repo>      the ref of the default branch, such as origin/main
       dbunit_repository.py repository <repo>          the GitHub repository, as <owner>/<name>
       dbunit_repository.py facts <repo> [--no-fetch]  the page with the facts that the skills need. It fetches every
                                                       branch and tag first, as each skill starts with it
       dbunit_repository.py pull <repo> <n>            the merge base of a pull request, whose head it fetches as refs/pr/<n>,
                                                       and whose base branch as refs/pr-base/<n>
       dbunit_repository.py commit-check <repo>        the command that checks one commit
       dbunit_repository.py tip-checks <repo>          each check of the finished work, as <step>=<command>
       dbunit_repository.py keep <repo> <clone>        prints nothing: gives a clone the settings of the repository
"""
import glob
import json
import os
import posixpath
import re
import subprocess
import sys

REPOS = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "repos")
SETTINGS = ".claude/repository.json"
FACTS = ".claude/repository.md"
NAMES = ("repository", "workflow", "released", "releaseTag", "changelog", "commitCheck", "tipChecks", "skipRules", "facts", "project",
         "scopeLabels", "pathLabels", "nameLabels", "rootPackage")
KEPT = "skills.settings"  # in the Git configuration of a clone that keep() gave the settings
CHANGES_XML = "src/changes/changes.xml"  # where the Maven Changes Plugin has it by default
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


def of_origin(repo, pull):
    """Says whether origin is the repository that has the branch of a pull request.

    The owner is enough, as origin can have the name from before a rename. Only for a fork with the owner of the original
    does the whole name have to fit: an organization can fork a repository into itself, and then has both. For a branch of
    the original, origin can also be no address on GitHub.
    """
    owner, name = ((pull[field] or {}).get(key) or "?" for field, key in (("headRepositoryOwner", "login"), ("headRepository", "name")))
    original = pull["url"].split("/")[3]  # https://github.com/<owner>/<name>/pull/<n>
    if pull["isCrossRepository"] and owner.lower() == original.lower():
        return origin_repository(repo).lower() == f"{owner}/{name}".lower()
    return origin_owner(repo) == owner.lower() or not origin_owner(repo) and not pull["isCrossRepository"]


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

    A branch of a fork can have the name of one that the original has too, such as main. The local
    branch of that name is then not the one of the pull request. It is when origin is that fork.
    """
    name = pull["headRefName"]
    if pull["isCrossRepository"] and not of_origin(repo, pull) and git(repo, "rev-parse", "--verify", "-q", f"refs/remotes/origin/{name}"):
        return ""
    return git(repo, "rev-parse", "--verify", "-q", name)


def fetch(repo, *args):
    """Runs git fetch. Returns what Git says when that fails, or "" when it does not."""
    os.environ["GIT_TERMINAL_PROMPT"] = "0"  # nobody can type a password here, so Git must not wait for one
    command = ["git", "-C", repo, "fetch", "--quiet", *args]
    for _ in range(2):
        done = subprocess.run(command, stdin=subprocess.DEVNULL, capture_output=True, text=True, encoding="utf-8", errors="replace")
        if done.returncode != 1:  # 1 is a ref that Git could not set, as when another fetch set it at the same time, and not a failed connection
            break
    return (done.stderr.strip() or f"exit code {done.returncode}") if done.returncode else ""


def refresh(repo, skip=False):
    """Brings the checkout up to date with GitHub: every branch, every tag, and which branch is the default one.

    A script that reads them calls this first, so no script has to ask later whether the checkout lacks something. When
    the fetch fails, it stops the script with a question for the user, and skip is the answer yes. A repository without an
    origin remote has nothing to fetch.
    """
    if skip or not git(repo, "remote", "get-url", "origin"):
        return
    # --tags keeps the tags that only the checkout has. As a refspec, refs/tags/* would let --prune delete them.
    failed = fetch(repo, "--prune", "--tags", "--force", "origin", "+refs/heads/*:refs/remotes/origin/*")
    if failed:
        sys.exit(f"Could not fetch the branches and tags of {origin_repository(repo) or os.path.abspath(repo)}, so they can be out of date: {failed}\n"
                 "Continue anyway? Y/n. Ask the user, and after a yes, run this again with --no-fetch.")
    git(repo, "remote", "set-head", "origin", "--auto")


def fetch_from(repo, gh_repo, *refspecs):
    """Fetches branches or commits of the repository on GitHub that a script works on, and stops the script when that fails.
    When origin is another repository, as in the clone of a fork, its address with the name of this one keeps SSH or HTTPS.
    """
    url = git(repo, "remote", "get-url", "origin")
    origin = GITHUB_URL.fullmatch(url)
    source = url[:origin.start(1)] + gh_repo + url[origin.end(1):] if origin else "origin"
    failed = fetch(repo, "--no-prune", source, *refspecs)
    if failed:
        sys.exit(f"could not fetch {' and '.join(refspecs)} of {gh_repo}: {failed}")


def fetch_pull(repo, gh_repo, number, pull):
    """Fetches the head of a pull request as refs/pr/<n>, and returns its base: the newest commit of the base branch.

    It takes the head that GitHub names, as refs/pull/<n>/head can lag behind it. The base has a ref of its own, as
    another fetch at the same time replaces FETCH_HEAD.
    """
    fetch_from(repo, gh_repo, f"+refs/heads/{pull['baseRefName']}:refs/pr-base/{number}", f"+{pull['headRefOid']}:refs/pr/{number}")
    return git(repo, "rev-parse", f"refs/pr-base/{number}")


def difference(repo, name, local, head):
    """Returns how a local branch differs from the head of its pull request, or "" when it is that head."""
    if local == head:
        return ""
    ahead, behind = git(repo, "rev-list", "--left-right", "--count", f"{local}...{head}").split()
    trees = git(repo, "rev-parse", f"{local}^{{tree}}", f"{head}^{{tree}}").split()
    return (f"local {name} ({local[:9]}) is {ahead} ahead of and {behind} behind the pull request head {head[:9]}"
            + (", with the same files" if trees[0] == trees[1] else ""))


def parse_version(text):
    """Returns the numbers of a version x.y.z, or None for other text."""
    match = VERSION.fullmatch(text or "")
    return tuple(int(part) for part in match.groups()) if match else None


def version_text(version):
    return ".".join(str(part) for part in version)


def milestone_version(title):
    """Returns the version of a milestone such as 3.1.0 or v3.1.0, or None for another title."""
    return parse_version((title or "").removeprefix("v"))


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


def default_branch(repo):
    """Returns the ref of the default branch, such as origin/main: the one that origin/HEAD names, as git clone sets it,
    or else origin/main or main. It stops the script without them: a script that looks for what is already merged
    must not guess the branch.
    """
    for ref in (git(repo, "symbolic-ref", "--short", "refs/remotes/origin/HEAD"), "origin/main", "main"):
        if ref and git(repo, "rev-parse", "--verify", "--quiet", f"{ref}^{{commit}}"):
            return ref
    sys.exit(f"{repo} has no origin/main and no main, and origin/HEAD names no branch that it has, so the script does not know the default branch. "
             "Add the origin remote when it is missing")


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
    them, and one that is in both files counts as its own file says. A clone has those that keep() gave it.
    """
    kept = git(repo, "config", "--get", KEPT)
    if kept:
        return json.loads(kept)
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
            unknown = [name for name in found if name not in NAMES]
            if unknown:
                sys.exit(f"{path} has {unknown[0]!r}, which is no setting. The settings are {', '.join(NAMES)}")
            facts.update(found)
    return facts


def keep(repo, clone):
    """Gives a clone of the repository its settings. The clone cannot read them by itself: it has no files checked
    out, its origin is a folder of any name, and its older commits can lack the file.
    """
    subprocess.run(["git", "-C", clone, "config", KEPT, json.dumps(script_facts(repo))], check=True)


def text_setting(repo, name):
    """Returns a setting that has to be a text, or None without it."""
    setting = script_facts(repo).get(name)
    if setting is not None and not (isinstance(setting, str) and setting.strip() and "\n" not in setting):
        sys.exit(f"the {name} setting {setting!r} is no text of one line")
    return setting


def has_file(repo, path):
    """Says whether the checkout or its newest commit has the file. A clone can have no files checked out."""
    return os.path.exists(os.path.join(repo, path)) or bool(git(repo, "ls-tree", "--name-only", "HEAD", "--", path))


def changelog(repo):
    """Returns the path of the changelog, by the changelog setting, else that of the Maven Changes Plugin.

    A repository without a changelog needs no setting: a script that finds no file there has nothing to read.
    """
    path = text_setting(repo, "changelog")
    return posixpath.normpath(path) if path else CHANGES_XML


def changes_xml(repo):
    """Returns the path of the changelog when it is a changes.xml, whose actions a script can read, or None."""
    path = changelog(repo)
    return path if path.endswith(".xml") else None


def missing_changes_xml(repo, ref):
    """Returns what to say when the ref lacks the changes.xml that the changelog setting names, or None. A repository
    without the setting needs no such file.
    """
    path = changes_xml(repo)
    if not path or not text_setting(repo, "changelog") or git(repo, "ls-tree", "--name-only", ref, "--", path):
        return None
    return f"{ref} has no {path}, which the changelog setting names"


def commit_check(repo):
    """Returns the command that checks one commit, by the commitCheck setting, else a compile with the Maven wrapper
    when the repository has one. It stops the script without both.
    """
    command = text_setting(repo, "commitCheck") or ("./mvnw -o -q -DskipTests test-compile" if has_file(repo, "mvnw") else None)
    this = os.path.abspath(__file__).replace(os.sep, "/")
    again = f'. Set it in the checkout, and then give this clone its settings again: python -I -X utf8 "{this}" keep <checkout> "{repo}"' \
        if git(repo, "config", "--get", KEPT) else ""
    return command or sys.exit(f"{repo} has no Maven wrapper: set commitCheck in {SETTINGS} to the command that checks one commit{again}")


def tip_checks(repo):
    """Returns the tipChecks setting, the command of each check of the finished work by its name, in their order.
    It stops the script without them: no check is no result.
    """
    setting = script_facts(repo).get("tipChecks")
    if not setting:
        sys.exit(f"{repo} names no checks: pass <step>=<command>, or set tipChecks in {SETTINGS}")
    if not isinstance(setting, dict) or not all(re.fullmatch(r"[\w.-]+", step) and isinstance(command, str) and command.strip()
                                                and "\n" not in command for step, command in setting.items()):
        sys.exit(f"the tipChecks setting {setting!r} has to give each step, a name without spaces, its command in one line")
    return setting


def skipped_rules(repo):
    """Returns the skipRules setting: the rules of check_rules.py that the repository does not have."""
    setting = script_facts(repo).get("skipRules", [])
    if not isinstance(setting, list) or not all(isinstance(rule, str) for rule in setting):
        sys.exit(f"the skipRules setting {setting!r} has to be a list of rules")
    return setting


def root_folder(repo):
    """Returns the folder of the rootPackage setting below a source folder, such as org/dbunit/, or None without it."""
    package = text_setting(repo, "rootPackage")
    if package and not re.fullmatch(r"\w+(\.\w+)*", package):
        sys.exit(f"the rootPackage setting {package!r} names no package")
    return package.replace(".", "/") + "/" if package else None


def facts_page(repo):
    """Returns the page with the facts about the repository that the skills need, or None without one.

    The facts setting names it. Without the setting, it is the repository's own .claude/repository.md, else, for a
    dbUnit repository, the plugin's repos/<name>.md.
    """
    setting = text_setting(repo, "facts")
    if setting and not os.path.exists(os.path.join(repo, setting)):
        sys.exit(f"{repo} has no {setting}, which its facts setting names")
    pages = [os.path.join(repo, setting or FACTS), os.path.join(REPOS, f"{repository_name(repo)}.md")]
    return next((os.path.abspath(page).replace(os.sep, "/") for page in pages if os.path.exists(page)), None)


def build_workflow(repo):
    """Returns the file name of the workflow that builds every branch, or None when it is not clear.

    The workflow setting names it. Without the setting, it is the one build-any-branch*.yml file.
    """
    setting = text_setting(repo, "workflow")
    if setting:
        return os.path.basename(setting)
    found = glob.glob(os.path.join(glob.escape(repo), ".github", "workflows", "build-any-branch*.yml"))
    return os.path.basename(found[0]) if len(found) == 1 else None


def main(argv):
    sys.stdout.reconfigure(newline="\n")  # bash keeps the CR of a Windows line end
    if len(argv) == 2 and argv[0] == "tags":
        print("\n".join(version_tags(argv[1])))
    elif len(argv) in (3, 4) and argv[0] == "base":
        print(branch_base(argv[1], argv[2], argv[3] if len(argv) == 4 else default_branch(argv[1])))
    elif len(argv) == 2 and argv[0] == "default-branch":
        print(default_branch(argv[1]))
    elif len(argv) == 2 and argv[0] == "repository":
        print(github_repo(argv[1]))
    elif len(argv) in (2, 3) and argv[0] == "facts" and argv[2:] in ([], ["--no-fetch"]):
        refresh(argv[1], skip=len(argv) == 3)
        print(facts_page(argv[1]) or "none: take the facts from CLAUDE.md and the build files")
    elif len(argv) == 3 and argv[0] == "pull":
        repo, number, gh_repo = argv[1], argv[2].lstrip("#"), github_repo(argv[1])
        named = subprocess.run(["gh", "pr", "view", number, "-R", gh_repo, "--json", "headRefOid,baseRefName"], capture_output=True, text=True, encoding="utf-8")
        if named.returncode:
            sys.exit(f"could not read pull request {number} of {gh_repo}: {named.stderr.strip()}")
        pull = json.loads(named.stdout)
        base = fetch_pull(repo, gh_repo, number, pull)
        print(git(repo, "merge-base", base, f"refs/pr/{number}"))
    elif len(argv) == 2 and argv[0] == "commit-check":
        print(commit_check(argv[1]))
    elif len(argv) == 2 and argv[0] == "tip-checks":
        print("\n".join(f"{step}={command}" for step, command in tip_checks(argv[1]).items()))
    elif len(argv) == 3 and argv[0] == "keep":
        keep(*argv[1:])
    else:
        sys.exit(__doc__)


if __name__ == "__main__":
    main(sys.argv[1:])
