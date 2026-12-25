"""Checks how pr_state.py counts the commits of the base that a pull request lacks, in a throwaway repository.

usage: test_pr_state.py <empty work dir>

Prints "every case behaves" and exits 0, or names the failing case and exits 1. It needs no GitHub access.
"""
import os
import subprocess
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import pr_state  # noqa: E402

os.environ["GIT_CONFIG_GLOBAL"] = os.devnull  # no global Git setting, such as a hook or a signing key, reaches the test

UNCOUNTED = ("could not count the commits of main that the head lacks: the fetch of main failed, "
             "so the base above can be too old or missing")


def git(repo, *args):
    done = subprocess.run(["git", *args], cwd=repo, capture_output=True, text=True, encoding="utf-8")
    if done.returncode:
        sys.exit(f"git {' '.join(args)} failed: {done.stderr}")
    return done.stdout.strip()


def commit(repo, subject):
    git(repo, "commit", "-q", "--allow-empty", "-m", subject)
    return git(repo, "rev-parse", "HEAD")


def expect(name, actual, wanted):
    if actual != wanted:
        print(f"FAILED: {name}\n  expected {wanted}\n  but was  {actual}")
        sys.exit(1)


def main(work):
    repo = os.path.join(work, "repo")
    os.makedirs(repo)
    git(repo, "init", "-q", "-b", "main")
    for key, value in (("user.name", "Jeff Jensen"), ("user.email", "jeff@example.org"), ("commit.gpgsign", "false")):
        git(repo, "config", key, value)
    fork = commit(repo, "feat: Start")
    git(repo, "update-ref", "refs/pr/1", fork)
    git(repo, "switch", "-q", "-c", "work")
    git(repo, "update-ref", "refs/pr/2", commit(repo, "fix: Change the branch"))

    git(repo, "update-ref", "refs/remotes/origin/main", fork)
    expect("a head with commits of its own lacks nothing of an unchanged base",
           pr_state.behind(repo, "refs/pr/2", "origin/main"), 0)

    git(repo, "switch", "-q", "main")
    commit(repo, "fix: Change the base")
    git(repo, "update-ref", "refs/remotes/origin/main", commit(repo, "fix: Change the base again"))
    expect("a head at the fork point lacks both new commits of the base",
           pr_state.behind(repo, "refs/pr/1", "origin/main"), 2)
    expect("the commits of the head itself do not count", pr_state.behind(repo, "refs/pr/2", "origin/main"), 2)

    expect("a base that the checkout lacks stops nothing", pr_state.behind(repo, "refs/pr/1", "origin/gone"), None)
    for lacking, line in ((None, UNCOUNTED), (0, "the head has every commit of main"),
                          (1, "the head lacks 1 commit of main, so its push run did not build the merge"),
                          (2, "the head lacks 2 commits of main, so its push run did not build the merge")):
        expect(f"the line for {lacking}", pr_state.behind_line(lacking, "main"), line)

    print("every case behaves")


if __name__ == "__main__":
    if len(sys.argv) != 2 or os.path.isdir(sys.argv[1]) and os.listdir(sys.argv[1]):
        sys.exit(__doc__)
    main(os.path.abspath(sys.argv[1]))
