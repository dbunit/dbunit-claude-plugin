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
    expect("the script says to push first", "push the fixes first" in printed, True)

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

    git(repo, "branch", "-f", "topic", unpushed)
    for case, name, fork, options in (("a fork's branch with commits that are not pushed", "topic", True, []),
                                      ("another branch that --branch names", "main", True, ["--branch", "other"])):
        pull.update(headRefName=name, isCrossRepository=fork)
        code, printed, _ = attempt(good, *options)
        expect(f"the script says to push first, and nothing else: {case}",
               (code, [line for line in printed.splitlines() if line.startswith("PROBLEM ")]),
               (1, [f"PROBLEM local {options[-1] if options else name} is {unpushed[:9]}, the pull request head is {head[:9]}: "
                    "push the fixes first, or pass --branch"]))

    git(repo, "branch", "-D", "topic")  # removes its reflog too: it was at the head
    git(repo, "branch", "topic", fix)
    for case, name, fork, options in (("a branch of the repository", "topic", False, []),
                                      ("a fork's branch that someone checked out", "topic", True, []),
                                      ("another branch that --branch names", "main", True, ["--branch", "topic"]),
                                      ("the same, with its full name", "main", True, ["--branch", "refs/heads/topic"]),
                                      ("a commit that --branch names", "main", True, ["--branch", fix])):
        pull.update(headRefName=name, isCrossRepository=fork)
        code, printed, written = attempt(good, "--post", *options)
        expect(f"for a local branch that is only behind the head, --post refuses, and the script does not say to push: {case}",
               (code, written, [line for line in printed.splitlines() if line.startswith("PROBLEM ")]),
               (1, [], [f"PROBLEM local {options[-1] if options else name} is {fix[:9]}, behind the pull request head {head[:9]}: "
                        "update it or pass --branch refs/pr/7 when there is no fix left to push, "
                        "or pass --branch <the branch that has the fixes>"]))

    squashed = git(repo, "commit-tree", "-p", fix, "-m", "fix: Squashed", f"{fix}^{{tree}}")
    git(repo, "branch", "unknown", squashed)
    git(repo, "branch", "replaced", squashed)
    git(repo, "update-ref", "refs/remotes/origin/replaced", squashed)
    git(repo, "branch", "dropped", head)
    git(repo, "branch", "-f", "dropped", fix)
    pull.update(headRefName="dropped", isCrossRepository=False)
    code, printed, written = attempt(good, "--post")
    expect("for a local branch that someone moved back here, --post refuses, and the script names both ways",
           (code, written, [line for line in printed.splitlines() if line.startswith("PROBLEM ")]),
           (1, [], [f"PROBLEM local dropped is {fix[:9]}, which someone moved back here, behind the pull request head {head[:9]}: "
                    "push it, which takes --force-with-lease, when the pull request has to lose the commits after it, or "
                    "update it or pass --branch refs/pr/7 when there is no fix left to push, "
                    "or pass --branch <the branch that has the fixes>"]))
    git(repo, "branch", "withdrawn", unpushed)
    git(repo, "update-ref", "refs/remotes/origin/withdrawn", unpushed)
    pull.update(headRefName="withdrawn")
    code, printed, written = attempt(good, "--post")
    expect("for a local branch whose newest commits someone took out elsewhere, --post refuses, and the script does not say to push first",
           (code, written, [line for line in printed.splitlines() if line.startswith("PROBLEM ")]),
           (1, [], [f"PROBLEM local withdrawn is {unpushed[:9]}, which someone pushed before, and the pull request head {head[:9]} is an "
                    "older commit of it: run this again when that push is new, as GitHub can lag; otherwise, someone took the newer "
                    "commits out elsewhere, and a push brings them back: push it only when the pull request has to have them, or "
                    "update it or pass --branch refs/pr/7 when there is no fix left to push, "
                    "or pass --branch <the branch that has the fixes>"]))
    git(repo, "branch", "rewritten", head)
    git(repo, "branch", "-f", "rewritten", squashed)
    for name, problem in (
            ("replaced", f", which someone pushed before the pull request head {head[:9]} replaced it: do not push it again; "
                         "update it or pass --branch refs/pr/7 when there is no fix left to push, "
                         "or pass --branch <the branch that has the fixes>"),
            ("rewritten", f", which someone rewrote here from the pull request head {head[:9]}: "
                          "push the fixes first, which takes --force-with-lease, or pass --branch"),
            ("unknown", f", the pull request head is {head[:9]}, and each has commits that the other lacks: push the fixes first when "
                        "only the local branch has them (a forced push drops the commits that only the head has), "
                        "or pass --branch refs/pr/7 when there is no fix left to push, "
                        "or pass --branch <the branch that has the fixes>")):
        pull.update(headRefName=name, isCrossRepository=False)
        code, printed, written = attempt(good, "--post")
        expect(f"for a local branch and a head that each have a commit of their own, --post refuses, and the script says why: {name}",
               (code, written, [line for line in printed.splitlines() if line.startswith("PROBLEM ")]),
               (1, [], [f"PROBLEM local {name} is {squashed[:9]}{problem}"]))
    pull.update(headRefName="gone")
    code, printed, _ = attempt(good, "--branch", "rewritten")
    expect("the script looks at what happened to the branch that --branch names", (code, "which someone rewrote here" in printed), (1, True))
    pull.update(headRefName="replaced")
    code, printed, _ = attempt(good, "--branch", "unknown")
    expect("the script looks at what someone pushed to the branch of the pull request, not to the one that --branch names",
           (code, "which someone pushed before" in printed), (1, True))
    pull.update(headRefName="gone")
    code, printed, _ = attempt(good, "--branch", "gone")
    expect("the script says that a --branch does not exist", (code, "local gone is missing" in printed), (1, True))

    print("every case behaves")


if __name__ == "__main__":
    if len(sys.argv) != 2 or os.path.isdir(sys.argv[1]) and os.listdir(sys.argv[1]):
        sys.exit(__doc__)
    main(os.path.abspath(sys.argv[1]))
