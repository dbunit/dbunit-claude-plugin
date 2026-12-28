"""Checks dbunit_repository.py on a throwaway repository.

usage: test_dbunit_repository.py <empty work dir>

Prints "every case behaves" and exits 0, or names the failing case and exits 1. It needs no GitHub access.
"""
import itertools
import os
import subprocess
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import dbunit_repository as repository  # noqa: E402

os.environ["GIT_CONFIG_GLOBAL"] = os.devnull  # no global Git setting, such as a hook or a signing key, reaches the test


def git(repo, *args):
    done = subprocess.run(["git", "-C", repo, *args], capture_output=True, text=True, encoding="utf-8")
    if done.returncode:
        sys.exit(f"git {' '.join(args)} failed: {done.stderr}")
    return done.stdout.strip()


def commit(repo, *tags):
    git(repo, "commit", "-q", "--allow-empty", "-m", "chore: Commit")
    for tag in tags:
        git(repo, "tag", tag)
    return git(repo, "rev-parse", "HEAD")


def expect(name, actual, wanted):
    if actual != wanted:
        print(f"FAILED: {name}\n  expected {wanted}\n  but was  {actual}")
        sys.exit(1)


def stops(function, *args):
    try:
        function(*args)
    except SystemExit:
        return True
    return False


def check_local_state(repo, start):
    """Compares local branches with the head of a pull request of the dbUnit repository, or of the fork "them"."""
    numbers = itertools.count()

    def child(parent):
        return git(repo, "commit-tree", "-p", parent, "-m", f"fix: Change {next(numbers)}", f"{parent}^{{tree}}")

    def state(local, head, pushed=(), here=(), owner="dbunit", origin="https://github.com/dbunit/r.git"):
        """Uses a new branch: origin had the commits of pushed, one after the other, and this clone those of here."""
        name = f"branch-{next(numbers)}"
        git(repo, "remote", "set-url", "origin", origin)
        for ref, commits in ((f"refs/remotes/origin/{name}", pushed), (f"refs/heads/{name}", (*here, local))):
            for index, sha in enumerate(commits):
                # As after a clone, the reflog of origin/<branch> does not start before the first fetch.
                logged = ["-c", "core.logAllRefUpdates=false"] if ref.startswith("refs/remotes/") and not index else []
                git(repo, *logged, "update-ref", ref, sha)
        pull = {"headRefName": name, "headRefOid": head, "isCrossRepository": owner != "dbunit", "headRepositoryOwner": {"login": owner}}
        return repository.local_state(repo, pull, name, local)

    old, new, fork = child(start), child(start), "https://github.com/Them/r.git"
    for case, actual, wanted in (
            ("it is the head", state(new, new, pushed=[old, new]), "head"),
            ("the head has all of its commits", state(start, new, pushed=[start]), "behind"),
            ("someone dropped its newest commit here", state(start, new, pushed=[start, new], here=[new]), "dropped"),
            ("the same, and then someone pushed on top of the dropped commit",
             state(start, child(new), pushed=[start, new], here=[new]), "dropped"),
            ("someone dropped two commits here, and the head has only the first of them",
             state(start, child(new), pushed=[start], here=[child(new)]), "dropped"),
            ("someone updated it to a rewrite, and then someone pushed on top of that",
             state(new, child(new), pushed=[old, new], here=[old]), "behind"),
            ("it has all commits of the head", state(child(new), new, pushed=[new], here=[new]), "ahead"),
            ("someone took its newest commit out elsewhere, and this clone did not fetch that", state(new, start, pushed=[start, new]), "withdrawn"),
            ("someone took its newest commit out elsewhere, and this clone fetched that", state(new, start, pushed=[new, start]), "withdrawn"),
            ("a branch of a fork, when the dbUnit repository had its newest commit", state(new, start, pushed=[new], owner="them"), "ahead"),
            ("someone pushed a rewrite, and this clone did not fetch it", state(old, new, pushed=[old]), "replaced"),
            ("someone pushed a rewrite, and this clone fetched it", state(old, new, pushed=[old, new]), "replaced"),
            ("the same, with an origin that is not on GitHub", state(old, new, pushed=[old], origin="../r.git"), "replaced"),
            ("the same, for the branch of a fork in a clone of that fork",
             state(old, new, pushed=[old], owner="them", origin=fork), "replaced"),
            ("someone rewrote it here", state(new, old, pushed=[old], here=[old]), "rewritten"),
            ("someone pushed a rewrite, and it has a commit of its own", state(child(old), new, pushed=[old, new], here=[old]), "diverged"),
            ("someone rewrote it here, and pushed another commit from elsewhere",
             state(new, child(old), pushed=[old], here=[old]), "diverged"),
            ("it was at the head, and is back at a commit that someone pushed before",
             state(old, new, pushed=[old, new], here=[old, new]), "diverged"),
            ("this clone never fetched the branch", state(old, new), "diverged"),
            ("a branch of a fork, when only the dbUnit repository had the commit", state(old, new, pushed=[old], owner="them"), "diverged"),
            ("the same, when nobody can tell whose origin it is",
             state(old, new, pushed=[old], owner="them", origin="../r.git"), "diverged"),
            ("a branch of the dbUnit repository, when only the fork had the commit", state(old, new, pushed=[old], origin=fork), "diverged")):
        expect(f"the state of a local branch: {case}", actual, wanted)


def main(work):
    repo = os.path.join(work, "repo")
    os.makedirs(repo)
    git(repo, "init", "-q", "-b", "main")
    for key, value in (("user.name", "Jeff Jensen"), ("user.email", "jeff@example.org"),
                       ("commit.gpgsign", "false"), ("tag.gpgsign", "false")):
        git(repo, "config", key, value)

    expect("a checkout without an origin has no name", repository.repository_name(repo), None)
    expect("a checkout without an origin stops the script", stops(repository.github_repo, repo), True)
    expect("a repository without a facts file has no facts", repository.script_facts(repo), {})
    git(repo, "remote", "add", "origin", "https://github.com/dbunit/dbunit-eclipse-plugin.git")
    for url in ("https://github.com/dbunit/dbunit-eclipse-plugin.git", "https://github.com/dbunit/dbunit-eclipse-plugin",
                "git@github.com:someone/dbunit-eclipse-plugin.git", "https://github.com/dbunit/dbunit-eclipse-plugin/"):
        git(repo, "remote", "set-url", "origin", url)
        expect(f"the repository of {url}", repository.github_repo(repo), "dbunit/dbunit-eclipse-plugin")
        expect(f"the owner of {url}", repository.origin_owner(repo), "someone" if "someone" in url else "dbunit")

    expect("no tags, no releases", repository.release_tags(repo), {})
    expect("a folder that Git cannot read stops the check of the tags, as no tag would pass it",
           stops(repository.version_tags, os.path.join(work, "none")), True)
    expect("no releases, no next minor", repository.next_minor(repo), None)
    first = commit(repo, "eclipse-plugin-1.0.0", "old-0.9.0", "v7.0.0-beta", "dbunit-7.0.0@12")
    patch = commit(repo, "eclipse-plugin-1.0.1")
    tenth = commit(repo, "eclipse-plugin-1.10.0", "eclipse-plugin-1.9.0")
    expect("the releases have the newest prefix, in the order of their numbers", repository.release_tags(repo),
           {(1, 0, 0): "eclipse-plugin-1.0.0", (1, 0, 1): "eclipse-plugin-1.0.1",
            (1, 9, 0): "eclipse-plugin-1.9.0", (1, 10, 0): "eclipse-plugin-1.10.0"})
    expect("the next minor follows the newest x.y.0", repository.next_minor(repo), "1.11.0")
    unreleased = commit(repo)
    expect("a commit's first release", [repository.first_release(repo, sha) for sha in (first, patch, tenth, unreleased)],
           ["eclipse-plugin-1.0.0", "eclipse-plugin-1.0.1", "eclipse-plugin-1.9.0", None])
    git(repo, "switch", "-q", "-c", "later")
    expect("a release from before the fork point is not the base of a branch", repository.branch_base(repo, commit(repo), "main"), unreleased)
    git(repo, "switch", "-q", "main")

    commit(repo, "v2.0.0")
    commit(repo, "v2.1.0", "v2.1.1-rc1")
    expect("releases with a v before the version", repository.release_tags(repo), {(2, 0, 0): "v2.0.0", (2, 1, 0): "v2.1.0"})
    expect("their next minor has no v", repository.next_minor(repo), "2.2.0")
    bare = commit(repo, "3.0.0", "20261227")
    expect("releases that are only the version", repository.release_tags(repo), {(3, 0, 0): "3.0.0"})
    expect("a commit's first release, only the version", repository.first_release(repo, bare), "3.0.0")
    git(repo, "reset", "-q", "--hard", unreleased)

    git(repo, "update-ref", "refs/remotes/origin/main", first)
    git(repo, "branch", "topic", patch)
    expect("the local branch of a pull request", [repository.local_head(repo, {"headRefName": name, "isCrossRepository": fork,
                                                                                "headRepositoryOwner": {"login": "Them"}})
                                                  for name, fork in (("main", False), ("topic", True), ("gone", False))],
           [unreleased, patch, ""])
    of_fork = {"headRefName": "main", "isCrossRepository": True, "headRepositoryOwner": {"login": "Them"}}
    expect("the branch main of a fork is not the local main", repository.local_head(repo, of_fork), "")
    git(repo, "remote", "set-url", "origin", "https://github.com/them/dbunit-eclipse-plugin.git")
    expect("in a clone of that fork, it is", repository.local_head(repo, of_fork), unreleased)
    check_local_state(repo, first)

    expect("a version", repository.parse_version("3.5.12"), (3, 5, 12))
    expect("other text is no version", [repository.parse_version(text) for text in ("3.5", "v2.6.*", "3.5.0-SNAPSHOT", None)],
           [None] * 4)

    expect("no workflow", repository.build_workflow(repo), None)
    workflows = os.path.join(repo, ".github", "workflows")
    os.makedirs(workflows)
    for name in ("release.yml", "build-any-branch-with-all-dbs.yml"):
        open(os.path.join(workflows, name), "w", encoding="utf-8").close()
    expect("the build workflow", repository.build_workflow(repo), "build-any-branch-with-all-dbs.yml")
    open(os.path.join(workflows, "build-any-branch.yml"), "w", encoding="utf-8").close()
    expect("two build workflows are not clear", repository.build_workflow(repo), None)

    print("every case behaves")


if __name__ == "__main__":
    if len(sys.argv) != 2 or os.path.isdir(sys.argv[1]) and os.listdir(sys.argv[1]):
        sys.exit(__doc__)
    main(os.path.abspath(sys.argv[1]))
