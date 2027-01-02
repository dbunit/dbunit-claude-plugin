"""Checks post_replies.py on a throwaway repository: above all, when it posts a reply and when it refuses.

usage: test_post_replies.py <empty work dir>

Prints "every case behaves" and exits 0, or names the failing case and exits 1. It never calls GitHub: canned answers
take the place of gh, and a call without one fails the test.
"""
import contextlib
import io
import json
import os
import subprocess
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import post_replies  # noqa: E402

os.environ["GIT_CONFIG_GLOBAL"] = os.devnull  # no global Git setting, such as a hook or a signing key, reaches the test


class GitHub:
    """Answers the calls of the script for pull request 7, and records what it would write."""

    def __init__(self, pull):
        self.pull, self.written, self.resolved = pull, [], {"T_done"}

    def threads(self):
        return "".join(json.dumps({"id": name, "isResolved": name in self.resolved, "path": "A.java", "line": None,
                                   "originalLine": 4, "comments": {"nodes": [{"author": {"login": "me"}}]}}) + "\n"
                       for name in ("T_one", "T_two", "T_done"))

    def run(self, args, check=True):
        if args[0] == "git":
            done = subprocess.run(args, capture_output=True, text=True, encoding="utf-8")
            if check and done.returncode:
                raise RuntimeError(done.stderr)
            return done.stdout
        if args[1:3] == ["pr", "view"]:
            return json.dumps({field: self.pull[field] for field in args[args.index("--json") + 1].split(",")})
        if args[1:3] == ["pr", "comment"]:
            self.written.append(("comment", args[3], args[args.index("--body") + 1]))
            return "https://github.com/o/r/pull/7#issuecomment-1\n"
        if args[1:3] == ["api", "graphql"]:
            fields = dict(value.split("=", 1) for flag, value in zip(args, args[1:]) if flag in ("-f", "-F"))
            if fields["query"] == post_replies.THREADS_QUERY:
                return self.threads()
            if fields["query"] == post_replies.REPLY_MUTATION:
                self.written.append(("reply", fields["thread"], fields["body"]))
                return "https://github.com/o/r/pull/7#discussion_r1\n"
            if fields["query"] == post_replies.RESOLVE_MUTATION:
                self.written.append(("resolve", fields["thread"]))
                self.resolved.add(fields["thread"])
                return ""
        sys.exit(f"FAILED: the script made a call that the test does not know: {' '.join(args)}")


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
    origin, repo = os.path.join(work, "origin.git"), os.path.join(work, "repo")
    os.makedirs(repo)
    git(work, "init", "-q", "--bare", origin)
    git(repo, "init", "-q", "-b", "work")
    for key, value in (("user.name", "Test"), ("user.email", "test@example.org"), ("commit.gpgsign", "false")):
        git(repo, "config", key, value)
    git(repo, "remote", "add", "origin", origin)
    fix = commit(repo, "fix: Read an empty table")
    head = commit(repo, "docs: Describe it")
    git(repo, "push", "-q", "origin", "work:refs/pull/7/head")
    git(repo, "switch", "-q", "-c", "other")
    unpushed = commit(repo, "fix: Not pushed")
    replies = os.path.join(work, "replies.md")
    pull = {"url": "https://github.com/o/r/pull/7", "headRefName": "work", "headRefOid": head, "state": "OPEN", "isCrossRepository": False, "headRepository": {"name": "r"}, "headRepositoryOwner": {"login": "o"}}

    def attempt(text, *options):
        """Runs the script. Returns its exit code, what it printed, and what it wrote to GitHub."""
        with open(replies, "w", encoding="utf-8", newline="\n") as stream:
            stream.write(text)
        github = GitHub(pull)
        post_replies.run = github.run
        printed = io.StringIO()
        with contextlib.redirect_stdout(printed):
            code = post_replies.main([repo, "7", replies, "--gh-repo", "o/r", *options])
        return code, printed.getvalue(), github.written

    good = f"""A line before the first section.

## T_one
# A.java:4, a note for the author
resolve: yes

Done in {fix[:9]}.
# This line is part of the reply.
resolve: no

## T_two
resolve: no
`@Test` stays, as a@example.org said.

## T_done
# no answer
resolve: yes

## pr
Thanks for the review.
"""
    code, printed, written = attempt(good)
    expect("a dry run without a problem succeeds", (code, "PROBLEM" in printed), (0, False))
    expect("a dry run posts nothing", written, [])
    expect("a dry run counts the replies with text", "dry run: 3 replies ready" in printed, True)
    expect("a dry run names the place of a thread", "--- A.java:4 (T_one)  then resolve" in printed, True)

    code, printed, written = attempt(good, "--post")
    expect("--post succeeds", code, 0)
    expect("--post posts each reply once, and resolves only the thread that says yes", written,
           [("reply", "T_one", f"Done in {fix[:9]}.\n# This line is part of the reply.\nresolve: no"),
            ("resolve", "T_one"),
            ("reply", "T_two", "`@Test` stays, as a@example.org said."),
            ("comment", "7", "Thanks for the review.")])
    expect("--post reads the threads back", ("T_one: resolved, last comment by me" in printed,
                                             "T_two: open, last comment by me" in printed), (True, True))

    for case, text, problem in (
            ("a commit that is not pushed", f"## T_one\nDone in {unpushed[:9]}.\n", f"cites {unpushed[:9]}"),
            ("a commit that does not exist", "## pr\nDone in 0123abc.\n", "cites 0123abc"),
            ("a name that notifies somebody", "## T_one\nThanks, @somebody.\n", "bare @somebody"),
            ("a signature", "## T_one\nDone.\n\n--\nMe\n", "drop the signature"),
            ("an attribution", "## pr\nGenerated with a tool.\n", "drop the signature"),
            ("a thread of another pull request", "## T_gone\nDone.\n", "T_gone: not a review thread"),
            ("a thread that is resolved", "## T_done\nDone.\n", "already resolved")):
        code, printed, written = attempt("## T_two\nThis one is right.\n\n" + text, "--post")
        expect(f"--post refuses every reply because of {case}", (code, written), (1, []))
        expect(f"the script names the problem: {case}",
               any(problem in line for line in printed.splitlines() if line.startswith("PROBLEM ")), True)

    code, printed, written = attempt("## T_one\nDone.\n", "--post", "--branch", "other")
    expect("--post refuses while the local branch has commits that are not pushed", (code, written), (1, []))
    ways = "push the fixes, or update the branch; or pass --branch refs/pr/7 when there is no fix left to push, or --branch <the branch that has the fixes>"
    expect("the script says how the branch differs, and what to do", [line for line in printed.splitlines() if line.startswith("PROBLEM ")],
           [f"PROBLEM local other ({unpushed[:9]}) is 1 ahead of and 0 behind the pull request head {head[:9]}, with the same files: {ways}"])

    code, printed, written = attempt("## T_one\nresolve: yes\n", "--post")
    expect("a section without text posts and resolves nothing", (code, written), (0, []))

    git(origin, "update-ref", "refs/pull/7/head", fix)
    git(repo, "update-ref", "refs/pr/7", git(repo, "commit-tree", "-p", fix, "-m", "fix: Before a squash", f"{fix}^{{tree}}"))
    code, _, _ = attempt(good)
    expect("it takes the head that GitHub named, also when refs/pull/7/head is at another commit, and refs/pr/7 at an older one",
           (code, git(repo, "rev-parse", "refs/pr/7")), (0, head))

    git(repo, "branch", "topic", head)
    git(repo, "branch", "main", fix)
    git(repo, "update-ref", "refs/remotes/origin/main", fix)
    pull.update(headRefName="topic", isCrossRepository=True, headRepositoryOwner={"login": "them"})
    code, printed, _ = attempt(good)
    expect("the branch of a fork that someone checked out needs no --branch", (code, "PROBLEM" in printed), (0, False))
    for name, fork, place in (("main", True, " of the fork"), ("gone", True, " of the fork"), ("gone", False, "")):
        pull.update(headRefName=name, isCrossRepository=fork)
        code, printed, written = attempt(good, "--post")
        expect(f"for the branch {name}{place} without a local one, --post refuses, and the script says what to pass",
               (code, written, [line for line in printed.splitlines() if line.startswith("PROBLEM ")]),
               (1, [], [f"PROBLEM found no local branch for {name}{place}: pass --branch <the branch that has the fixes>, "
                        "or --branch refs/pr/7 when there is no fix left to push"]))
        code, printed, _ = attempt(good, "--branch", "refs/pr/7")
        expect(f"and takes the replies with what it says: {name}{place}", (code, "PROBLEM" in printed), (0, False))

    git(repo, "branch", "-f", "main", head)
    pull.update(headRefName="main", isCrossRepository=True)
    code, printed, _ = attempt(good)
    expect("a local branch at the head needs no --branch, also when origin has a branch of that name",
           (code, "PROBLEM" in printed), (0, False))

    squashed = git(repo, "commit-tree", "-p", fix, "-m", "fix: Squashed", f"{fix}^{{tree}}")
    for case, commit_of, counts in (("has commits that nobody pushed", unpushed, "1 ahead of and 0 behind"),
                                    ("lacks commits of the head", fix, "0 ahead of and 1 behind"),
                                    ("has other commits than the head", squashed, "1 ahead of and 1 behind")):
        git(repo, "branch", "-f", "topic", commit_of)
        for name, fork, options in (("topic", False, []), ("topic", True, []), ("main", True, ["--branch", "topic"]),
                                    ("main", True, ["--branch", "refs/heads/topic"]), ("main", True, ["--branch", commit_of])):
            pull.update(headRefName=name, isCrossRepository=fork)
            code, printed, written = attempt(good, "--post", *options)
            expect(f"--post refuses when the branch {case}, and the script says how: {name}, fork {fork}, {options}",
                   (code, written, [line for line in printed.splitlines() if line.startswith("PROBLEM ")]),
                   (1, [], [f"PROBLEM local {options[-1] if options else name} ({commit_of[:9]}) is {counts} the pull request head {head[:9]}, "
                            f"with the same files: {ways}"]))
    pull.update(headRefName="gone")
    code, printed, _ = attempt(good, "--branch", "gone")
    expect("the script says that a --branch does not exist", (code, f"PROBLEM local gone is missing: {ways}" in printed), (1, True))

    print("every case behaves")


if __name__ == "__main__":
    if len(sys.argv) != 2 or os.path.isdir(sys.argv[1]) and os.listdir(sys.argv[1]):
        sys.exit(__doc__)
    main(os.path.abspath(sys.argv[1]))
