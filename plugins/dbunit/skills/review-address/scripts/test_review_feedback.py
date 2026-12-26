"""Checks which commits review_feedback.py counts to a pull request, on canned answers and a throwaway repository.

usage: test_review_feedback.py <empty work dir>

Prints "every case behaves" and exits 0, or names the failing case and exits 1. It needs no GitHub access.
"""
import contextlib
import io
import json
import os
import subprocess
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import review_feedback  # noqa: E402

os.environ["GIT_CONFIG_GLOBAL"] = os.devnull  # no global Git setting, such as a hook or a signing key, reaches the test


def git(repo, *args):
    done = subprocess.run(["git", *args], cwd=repo, capture_output=True, text=True, encoding="utf-8")
    if done.returncode:
        sys.exit(f"git {' '.join(args)} failed: {done.stderr}")
    return done.stdout.strip()


def commit(repo, name, subject):
    with open(os.path.join(repo, name), "w", encoding="utf-8", newline="\n") as stream:
        stream.write("line\n")
    git(repo, "add", "-A")
    git(repo, "commit", "-q", "-m", subject)
    return git(repo, "rev-parse", "HEAD")


def expect(name, actual, wanted):
    if actual != wanted:
        print(f"FAILED: {name}\n  expected {wanted}\n  but was  {actual}")
        sys.exit(1)


def thread_on(path):
    return {"id": path, "isResolved": False, "isOutdated": False, "path": path, "line": 1, "originalLine": 1,
            "startLine": None, "diffSide": "RIGHT", "resolvedBy": None, "comments": {"nodes": []}}


def main(work):
    repo, origin = os.path.join(work, "repo"), os.path.join(work, "origin.git")
    os.makedirs(repo)
    git(repo, "init", "-q", "-b", "main")
    for key, value in (("user.name", "Jeff Jensen"), ("user.email", "jeff@example.org"),
                       ("core.autocrlf", "false"), ("commit.gpgsign", "false")):
        git(repo, "config", key, value)
    start = commit(repo, "start.txt", "feat: Start")
    base = commit(repo, "base.txt", "fix: Change the base")
    git(repo, "switch", "-q", "-c", "work")
    head = commit(repo, "work.txt", "fix: Change the branch")
    git(work, "init", "-q", "--bare", origin)
    git(repo, "remote", "add", "origin", origin)
    git(repo, "push", "-q", "origin", "main", "work:refs/pull/7/head")

    # A clone that tracks only the branch work, with a copy of main from before the fork.
    git(repo, "config", "remote.origin.fetch", "+refs/heads/work:refs/remotes/origin/work")
    git(repo, "update-ref", "refs/remotes/origin/main", start)

    pull = {"number": 7, "title": "Change the branch", "url": "https://github.com/o/r/pull/7", "author": {"login": "me"},
            "state": "OPEN", "baseRefName": "main", "headRefName": "work", "headRefOid": head}
    threads = "\n".join(json.dumps(thread_on(path)) for path in ("base.txt", "work.txt"))

    def answer(args, check=True):
        if args[0] == "git":
            return real(args, check)
        return json.dumps(pull) if args[1:3] == ["pr", "view"] else threads if args[2] == "graphql" else "[[]]"

    real = review_feedback.run

    def attempt():
        """Runs the script. Returns its exit code and the lines it prints."""
        review_feedback.run, printed = answer, io.StringIO()
        with contextlib.redirect_stdout(printed):
            code = review_feedback.main([repo, "7", "--gh-repo", "o/r"])
        review_feedback.run = real
        return code, [line.strip() for line in printed.getvalue().splitlines()]

    code, lines = attempt()
    expect("the script succeeds", code, 0)
    expect("it updates the base also in a clone that tracks only another branch",
           [line for line in lines if line.startswith("head ")], [f"head {head[:9]} as refs/pr/7, merge base {base[:9]}"])
    expect("a commit of the base is not one of the pull request",
           [line.split(" | ")[1] for line in lines if line.startswith("line last changed by ")],
           ["fix: Change the base (on the base, not in this pull request)", "fix: Change the branch (in this pull request)"])

    git(repo, "update-ref", "refs/remotes/origin/main", head)
    _, lines = attempt()
    expect("it takes a base whose history someone rewrote", [line for line in lines if line.startswith("head ")],
           [f"head {head[:9]} as refs/pr/7, merge base {base[:9]}"])
    git(origin, "update-ref", "-d", "refs/heads/main")
    _, lines = attempt()
    expect("it notes that it could not fetch the base", [line for line in lines if line.startswith("NOTE could ")],
           ["NOTE could not fetch main, so the merge base can be too old or missing: a commit that the lines below count to "
            "this pull request can be one of main"])
    git(repo, "update-ref", "-d", "refs/remotes/origin/main")
    code, lines = attempt()
    expect("without any copy of the base, it still shows the threads, and does not say where a commit is",
           (code, [line.split(" (")[-1] for line in lines if line.startswith(("head ", "line last changed by "))][-1],
            any(line.endswith("merge base") for line in lines)),
           (0, "the script cannot tell whether it is in this pull request)", True))
    print("every case behaves")


if __name__ == "__main__":
    if len(sys.argv) != 2 or os.path.isdir(sys.argv[1]) and os.listdir(sys.argv[1]):
        sys.exit(__doc__)
    main(os.path.abspath(sys.argv[1]))
