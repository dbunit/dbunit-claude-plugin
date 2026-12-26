"""Tells the scripts of the skills which dbUnit repository a checkout is, and what its releases are.

A script imports it from the plugin's scripts folder:

    sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..", "..", "scripts"))
    from dbunit_repository import github_repo  # noqa: E402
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
RELEASE_TAG = re.compile(r"([A-Za-z][A-Za-z-]*-)" + VERSION.pattern)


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
