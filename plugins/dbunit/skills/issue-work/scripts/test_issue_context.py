"""Checks that issue_context.py says where the commits of an issue are by what GitHub has, not by an old checkout.

usage: test_issue_context.py <empty work dir>

Prints "every case behaves" and exits 0, or names the failing case and exits 1. A bare repository and canned answers
take the place of GitHub, so it needs no GitHub access.
"""
import contextlib
import io
import json
import os
import subprocess
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import issue_context  # noqa: E402

os.environ["GIT_CONFIG_GLOBAL"] = os.devnull  # no global Git setting, such as a hook or a signing key, reaches the test
os.environ.pop("DBUNIT_PLANS_DIR", None)

ISSUE = {"number": 5, "title": "Read a table", "state": "OPEN", "stateReason": "", "labels": [], "milestone": None, "assignees": [],
         "issueType": None, "body": "## Problem", "comments": [], "url": "https://github.com/o/r/issues/5", "createdAt": "2026-12-31T00:00:00Z"}


def git(repo, *args):
    done = subprocess.run(["git", "-C", repo, *args], capture_output=True, text=True, encoding="utf-8")
    if done.returncode:
        sys.exit(f"git {' '.join(args)} failed: {done.stderr}")
    return done.stdout.strip()


def expect(name, actual, wanted):
    if actual != wanted:
        print(f"FAILED: {name}\n  expected {wanted}\n  but was  {actual}")
        sys.exit(1)


def main(work):
    github, maintainer, repo = (os.path.join(work, name) for name in ("github.git", "maintainer", "repo"))
    os.makedirs(maintainer)
    git(work, "init", "-q", "--bare", "-b", "main", github)
    git(maintainer, "init", "-q", "-b", "main")
    for key, value in (("user.name", "Test"), ("user.email", "test@example.org"), ("commit.gpgsign", "false"), ("tag.gpgsign", "false")):
        git(maintainer, "config", key, value)
    git(maintainer, "remote", "add", "origin", github)
    git(maintainer, "commit", "-q", "--allow-empty", "-m", "feat: Start")
    git(maintainer, "push", "-q", "origin", "main")
    git(work, "clone", "-q", github, repo)
    git(maintainer, "commit", "-q", "--allow-empty", "-m", "fix: Read a table\n\nRefs: 5")
    git(maintainer, "tag", "v1.0.0")
    git(maintainer, "push", "-q", "origin", "main", "v1.0.0")
    git(maintainer, "commit", "-q", "--allow-empty", "-m", "test: Read two tables\n\nRefs: 5")
    git(maintainer, "push", "-q", "origin", "main:tests")
    git(maintainer, "commit", "-q", "--allow-empty", "-m", "test: Read no table\n\nRefs: 5")
    git(maintainer, "push", "-q", "origin", "main:jj-backup/tests")
    git(maintainer, "checkout", "-q", "-b", "fixes", "v1.0.0")
    git(maintainer, "commit", "-q", "--allow-empty", "-m", "fix: Read a table twice\n\nRefs: 5")
    git(maintainer, "push", "-q", "origin", "fixes", "fixes:releases/1.0.x")

    def answer(args, check=False):
        if args[0] == "git":
            return real(args, check)
        return json.dumps(ISSUE) if args[1:3] == ["issue", "view"] else "[]"

    real = issue_context.run

    def commits(*options):
        """Runs the script. Returns the lines of the commits that reference the issue, without their hash."""
        issue_context.run, printed = answer, io.StringIO()
        with contextlib.redirect_stdout(printed):
            issue_context.main([repo, "5", "--gh-repo", "o/r", *options])
        issue_context.run = real
        section = printed.getvalue().split("== commits that reference it (all refs)\n")[1].split("\n\n")[0]
        return [] if section == "none" else [line.partition(" ")[2].strip() for line in section.splitlines()]

    expect("with --no-fetch, the script knows only the commits of the checkout", commits("--no-fetch"), [])
    expect("it fetches first, so it finds the commits, the release, and the branches that the checkout lacked", sorted(commits()), sorted([
        "Test | fix: Read a table", "first released in v1.0.0; on main; on origin/releases/1.0.x",
        "Test | test: Read two tables", "in no release; not on main; on tests",
        "Test | fix: Read a table twice", "in no release; not on main; on origin/releases/1.0.x; on fixes",
        "Test | test: Read no table", "in no release; not on main; only on backup branches: the branch was rewritten since"]))
    git(repo, "checkout", "-q", "--no-track", "-b", "mine", "origin/tests")
    git(repo, "checkout", "-q", "--detach")
    expect("a branch that only the checkout has counts too, and a detached HEAD does not", [line for line in commits() if "on tests" in line or "mine" in line],
           ["in no release; not on main; on mine, tests"])
    print("every case behaves")


if __name__ == "__main__":
    if len(sys.argv) != 2 or os.path.isdir(sys.argv[1]) and os.listdir(sys.argv[1]):
        sys.exit(__doc__)
    main(os.path.abspath(sys.argv[1]))
