"""Checks which commits review_feedback.py counts to a pull request, and which head it names, on canned answers and a throwaway repository.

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
            "state": "OPEN", "baseRefName": "main", "headRefName": "work", "headRefOid": head, "headRepository": {"name": "r"}, "headRepositoryOwner": {"login": "o"},
            "isCrossRepository": False}
    threads = "\n".join(json.dumps({"head": head, **thread_on(path)}) for path in ("base.txt", "work.txt"))

    def answer(args, check=True):
        """Answers in place of gh. The filter of the script adds the head to each thread."""
        if args[0] == "git":
            return real(args, check)
        if args[1:3] == ["pr", "view"]:
            return json.dumps({field: pull[field] for field in args[args.index("--json") + 1].split(",")})
        if args[2] == "graphql":
            expect("the script asks for the head of the threads",
                   ("headRefOid" in review_feedback.THREADS_QUERY, "{head: $head} + ." in args[-1]), (True, True))
            return threads
        return "[[]]"

    real = review_feedback.run

    def attempt(gh_repo="o/r"):
        """Runs the script. Returns its exit code and the lines it prints."""
        review_feedback.run, printed = answer, io.StringIO()
        with contextlib.redirect_stdout(printed):
            code = review_feedback.main([repo, "7", "--gh-repo", gh_repo])
        review_feedback.run = real
        return code, [line.strip() for line in printed.getvalue().splitlines()]

    code, lines = attempt()
    expect("the script succeeds", code, 0)
    expect("it updates the base also in a clone that tracks only another branch",
           [line for line in lines if line.startswith("head ")], [f"head {head[:9]} as refs/pr/7, merge base {base[:9]}"])
    expect("a commit of the base is not one of the pull request",
           [line.split(" | ")[1] for line in lines if line.startswith("line last changed by ")],
           ["fix: Change the base (on the base, not in this pull request)", "fix: Change the branch (in this pull request)"])
    expect("a head that stays needs no note", [line for line in lines if line.startswith("NOTE ")], [])
    pull.update(headRefName="main", isCrossRepository=True)
    _, lines = attempt()
    expect("the branch main of a fork is not the local main", [line for line in lines if line.startswith("NOTE ")], [])
    pull.update(headRefName="work", isCrossRepository=False)

    git(origin, "update-ref", "refs/pull/7/head", "main")
    git(repo, "update-ref", "refs/pr/7", git(repo, "commit-tree", "-p", base, "-m", "fix: Before a squash", f"{base}^{{tree}}"))
    code, lines = attempt()
    expect("it takes the head that GitHub named, also when refs/pull/7/head is at another commit, and refs/pr/7 at an older one",
           (code, [line for line in lines if line.startswith(("head ", "NOTE "))], git(repo, "rev-parse", "refs/pr/7")),
           (0, [f"head {head[:9]} as refs/pr/7, merge base {base[:9]}"], head))

    git(repo, "switch", "-q", "--detach")
    later = commit(repo, "later.txt", "fix: Change the branch again")
    git(repo, "push", "-q", "origin", "HEAD:refs/heads/work")
    threads = "\n".join(json.dumps({"head": named, **thread_on(path)}) for named, path in ((head, "work.txt"), (later, "later.txt")))
    code, lines = attempt()
    expect("after a push during the run, it takes the head of the threads, and notes that the local branch is behind it",
           (code, [line for line in lines if line.startswith(("head ", "NOTE ", "line last changed by "))]),
           (0, [f"head {later[:9]} as refs/pr/7, merge base {base[:9]}",
                f"NOTE local work is {head[:9]}, behind the head: it lacks commits that the threads below can be about; "
                "update it before you read the code",
                f"line last changed by {git(repo, 'rev-parse', '--short', head)} Jeff Jensen | "
                "fix: Change the branch (in this pull request)",
                f"line last changed by {git(repo, 'rev-parse', '--short', later)} Jeff Jensen | "
                "fix: Change the branch again (in this pull request)"]))

    unpushed = git(repo, "commit-tree", "-p", later, "-m", "fix: Not pushed", f"{later}^{{tree}}")
    git(repo, "branch", "-f", "work", unpushed)
    _, lines = attempt()
    expect("it notes that the local branch has a commit that nobody pushed", [line for line in lines if line.startswith("NOTE ")],
           [f"NOTE local work is {unpushed[:9]}, ahead of the head: the threads below are about the head; "
            "read the code at the local branch before fixing"])
    git(repo, "update-ref", "refs/remotes/origin/work", unpushed)
    _, lines = attempt()
    expect("it notes that someone took the newest commit of the local branch out elsewhere",
           [line for line in lines if line.startswith("NOTE ")],
           [f"NOTE local work is {unpushed[:9]}, which someone pushed before, and the head is an older commit of it: unless GitHub "
            "lags, someone took the newer commits out elsewhere; ask whether they have to stay out, before you read the code"])
    git(repo, "update-ref", "refs/remotes/origin/work", later)
    squashed = git(repo, "commit-tree", "-p", base, "-m", "fix: Squashed", f"{later}^{{tree}}")
    git(repo, "branch", "-f", "work", squashed)
    _, lines = attempt()
    expect("it notes that the local branch and the head each have commits that the other lacks",
           [line for line in lines if line.startswith("NOTE ")],
           [f"NOTE local work is {squashed[:9]}, not the head, and each has commits that the other lacks: "
            "ask which one has the newest fixes, and read the code there before fixing"])
    git(repo, "update-ref", "refs/remotes/origin/work", squashed)
    _, lines = attempt()
    expect("it notes that someone pushed the local branch before, and then a rewrite of it",
           [line for line in lines if line.startswith("NOTE ")],
           [f"NOTE local work is {squashed[:9]}, which someone pushed before the head replaced it: it can lack code that the "
            "threads below are about; update it before you read the code"])
    git(repo, "update-ref", "refs/remotes/origin/work", later)
    git(repo, "branch", "-f", "work", later)
    rewritten = git(repo, "commit-tree", "-p", base, "-m", "fix: Rewritten", f"{later}^{{tree}}")
    git(repo, "branch", "-f", "work", rewritten)
    _, lines = attempt()
    expect("it notes that someone rewrote the local branch here", [line for line in lines if line.startswith("NOTE ")],
           [f"NOTE local work is {rewritten[:9]}, which someone rewrote here from the head: the threads below are about the head; "
            "read the code at the local branch before fixing"])
    git(repo, "branch", "-f", "work", later)
    git(repo, "branch", "-f", "work", head)
    _, lines = attempt()
    expect("it notes that someone moved the local branch back here", [line for line in lines if line.startswith("NOTE ")],
           [f"NOTE local work is {head[:9]}, which someone moved back here, behind the head: ask whether the pull request has to lose "
            "the commits after it, before you update it or read the code"])

    git(repo, "update-ref", "refs/remotes/origin/main", later)
    _, lines = attempt()
    expect("it takes a base whose history someone rewrote", [line for line in lines if line.startswith("head ")],
           [f"head {later[:9]} as refs/pr/7, merge base {base[:9]}"])
    read_origin = review_feedback.origin_repository
    for origin_name, noted in (("them/R", ["NOTE origin is them/R, and the pull request is in O/r, so the merge base"]),
                               ("O/fork", ["NOTE origin is O/fork, and the pull request is in O/r, so the merge base"]), ("o/R", [])):
        review_feedback.origin_repository = lambda _, name=origin_name: name
        _, lines = attempt("O/r")
        expect(f"it notes when the base can be that of a fork, with the origin {origin_name}",
               [line.partition(" can be ")[0] for line in lines if line.startswith(("NOTE could ", "NOTE origin "))], noted)
    review_feedback.origin_repository = read_origin
    git(origin, "update-ref", "-d", "refs/heads/main")
    _, lines = attempt()
    expect("it notes that it could not fetch the base", [line for line in lines if line.startswith("NOTE could ")],
           ["NOTE could not fetch main from the pull request's repository, so the merge base can be too old or missing: a commit "
            "that the lines below count to this pull request can be one of main"])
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
