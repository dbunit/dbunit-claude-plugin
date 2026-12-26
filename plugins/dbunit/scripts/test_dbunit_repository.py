"""Checks dbunit_repository.py on a throwaway repository.

usage: test_dbunit_repository.py <empty work dir>

Prints "every case behaves" and exits 0, or names the failing case and exits 1. It needs no GitHub access.
"""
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
