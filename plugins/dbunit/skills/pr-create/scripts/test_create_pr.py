"""Checks create_pr.py on a throwaway repository: above all, when it opens a pull request and when it refuses.

usage: test_create_pr.py <empty work dir>

Prints "every case behaves" and exits 0, or names the failing case and exits 1. It never calls GitHub: canned answers
take the place of gh, and a call without one fails the test.
"""
import contextlib
import io
import json
import os
import subprocess
import sys
from types import SimpleNamespace
from urllib.parse import unquote

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import create_pr  # noqa: E402

os.environ["GIT_CONFIG_GLOBAL"] = os.devnull  # no global Git setting, such as a hook or a signing key, reaches the test

URL = "https://github.com/o/r/pull/9"
TITLE = "fix(reader): Read empty tables"
BODY = "The reader keeps empty tables.\n\n### Checked\n\n* The unit tests.\n\nCloses #3, closes #4\n"
RULES = "  - **Commit Types:** `feat:`, `fix:`\n  - **Scopes:** `reader`, `writer`\n"
ISSUES = {3: {"state": "open", "title": "Empty tables"}, 4: {"state": "open", "title": "Null rows"},
          5: {"state": "closed", "title": "Old work"}, 6: {"state": "open", "title": "A pull request", "pull_request": {}}}


class GitHub:
    """Answers the calls of the script, and records the pull request that it opens."""

    def __init__(self, triage=True, pulls=(), linked=(3, 4)):
        """linked has the issues that GitHub links to the pull request, or is None when GitHub does not answer."""
        self.triage, self.pulls, self.linked, self.opened = triage, list(pulls), linked, []
        self.target = None  # the folder with the branches of o/r

    def run(self, args, **_):
        code, answer, error = 0, "", ""
        call = args[1:]
        if call[:1] == ["api"] and call[1].startswith("repos/o/r/issues/"):
            number = int(call[1].rsplit("/", 1)[1])
            issue = ISSUES.get(number)
            code, answer, error = (0, json.dumps(issue), "") if issue else (1, '{"message":"Not Found"}', "gh: Not Found (HTTP 404)")
            if number == 8:
                code, answer, error = 1, "", "gh: API rate limit exceeded (HTTP 403)"
        elif call[:1] == ["api"] and call[1].startswith("repos/o/r/git/ref/heads/"):
            branch = unquote(call[1].split("#")[0].removeprefix("repos/o/r/git/ref/heads/"))  # an address ends at a "#"
            found = git(self.target, "for-each-ref", "--format=%(objectname)", f"refs/heads/{branch}")
            code, answer, error = (0, json.dumps({"object": {"sha": found}}), "") if found else (1, '{"message":"Not Found"}', "gh: Not Found (HTTP 404)")
        elif call == ["api", "repos/o/r", "--jq", ".permissions"]:
            answer = json.dumps({"triage": self.triage})
        elif call[:2] == ["pr", "list"]:
            answer = json.dumps([{"url": URL, "headRepositoryOwner": {"login": owner}} for owner in self.pulls])
        elif call[:2] == ["pr", "view"] and self.linked is None:
            code, error = 1, "HTTP 502: Bad Gateway"
        elif call[:2] == ["pr", "view"] and call[2] == URL:
            answer = json.dumps({"closingIssuesReferences": [{"number": number} for number in self.linked]})
        elif call[:2] == ["pr", "create"]:
            self.opened.append(call[2:])
            answer = f"{URL}\n"
        else:
            sys.exit(f"FAILED: the script made a call that the test does not know: {' '.join(args)}")
        return subprocess.CompletedProcess(args, code, answer, error)


def git(repo, *args):
    done = subprocess.run(["git", *args], cwd=repo, capture_output=True, text=True, encoding="utf-8")
    if done.returncode:
        sys.exit(f"git {' '.join(args)} failed: {done.stderr}")
    return done.stdout.strip()


def commit(repo, name, message, text="x\n"):
    with open(os.path.join(repo, name), "w", encoding="utf-8", newline="\n") as stream:
        stream.write(text)
    git(repo, "add", "-A")
    git(repo, "commit", "-q", "-m", message)


def expect(name, actual, wanted):
    if actual != wanted:
        print(f"FAILED: {name}\n  expected {wanted}\n  but was  {actual}")
        sys.exit(1)


def main(work):
    repo, origin, body_file = os.path.join(work, "repo"), os.path.join(work, "origin.git"), os.path.join(work, "body.md")
    os.makedirs(repo)
    git(work, "init", "-q", "--bare", "-b", "main", origin)
    git(repo, "init", "-q", "-b", "main")
    for key, value in (("user.name", "Test"), ("user.email", "test@example.org"), ("core.autocrlf", "false"), ("commit.gpgsign", "false")):
        git(repo, "config", key, value)
    git(repo, "remote", "add", "origin", origin)
    commit(repo, "CLAUDE.md", "docs: Add the rules", RULES)
    git(repo, "push", "-q", "origin", "main", "main:releases/1.x")
    git(repo, "switch", "-q", "-c", "work")
    commit(repo, "a.txt", "fix(reader): Keep empty tables\n\n* Keep them.\n\nRefs: 3\nRefs: 5")
    commit(repo, "b.txt", "fix(reader): Keep null rows\n\n* Keep them.\n\nRefs: 4")
    git(repo, "push", "-q", "origin", "work")

    def attempt(*options, title=TITLE, body=BODY, github=None):
        """Runs the script. Returns its exit code, the lines that it printed, and the pull requests that it opened."""
        github = github or GitHub()
        github.target = origin
        create_pr.subprocess = SimpleNamespace(run=github.run)
        arguments = [repo, "--gh-repo", "o/r", *options]
        if title is not None:
            with open(body_file, "w", encoding="utf-8", newline="\n") as stream:
                stream.write(body)
            arguments += ["--title", title, "--body-file", body_file]
        printed = io.StringIO()
        with contextlib.redirect_stdout(printed):
            code = create_pr.main(arguments)
        return code, printed.getvalue().splitlines(), github.opened

    def problems(printed):
        return [line.removeprefix("PROBLEM:").strip() for line in printed if line.startswith("PROBLEM:")]

    def notes(printed):
        return [line.removeprefix("note:").strip() for line in printed if line.startswith("note:")]

    def refused(case, reason, *options, **more):
        code, printed, opened = attempt(*options, "--create", **more)
        expect(f"--create refuses {case}", (code, opened), (1, []))
        expect(f"the only problem is {case}", [reason in problem for problem in problems(printed)], [True])

    code, printed, _ = attempt(title=None)
    expect("without a title, the script lists the commits, the oldest first, and every issue that they refer to",
           (code, [line.removeprefix("commit:").strip() for line in printed if line.startswith("commit:")], [line for line in printed if line.startswith("issue:")]),
           (0, [git(repo, "log", "-1", "--format=%h %s", ref) for ref in ("work~1", "work")],
            ["issue:     3 (open) Empty tables", "issue:     4 (open) Null rows", "issue:     5 (closed) Old work"]))
    expect("it gives the size", [line.split(" (")[0] for line in printed if line.startswith("size:")], ["size:      2 changed lines in 2 files"])

    opened_as = ["-R", "o/r", "--base", "main", "--head", "work", "--title", TITLE, "--body-file", body_file, "--assignee", "@me"]
    code, printed, opened = attempt()
    expect("a dry run without a problem opens nothing", (code, problems(printed), notes(printed), opened), (0, [], [], []))
    expect("a dry run says that it is one", any(line.startswith("dry run") for line in printed), True)
    expect("a problem gives the exit code 1 in a dry run and without a title too",
           [attempt(title=title, github=GitHub(pulls=("O",)))[0] for title in (TITLE, None)], [1, 1])
    code, printed, opened = attempt("--create")
    expect("--create opens one pull request, and gives its address", (code, opened, printed[-1]), (0, [opened_as], f"opened {URL}"))
    _, printed, opened = attempt("--draft", "--assignee", "somebody", "--create", github=GitHub(linked=(3,)))
    expect("a draft for another assignee", opened, [[*opened_as[:-1], "somebody", "--draft"]])
    expect("the script names an issue that GitHub did not link", printed[-1].startswith("GitHub did not link 4 yet"), True)
    code, printed, opened = attempt("--create", github=GitHub(linked=None))
    expect("when GitHub does not answer for the links, the pull request is open all the same, and the script says what it could not check",
           (code, len(opened), printed[-2], "could not check which issues GitHub linked" in printed[-1]), (0, 1, f"opened {URL}", True))
    code, printed, opened = attempt("--create", github=GitHub(triage=False))
    expect("without triage rights, the pull request has no assignee, and a note says so",
           (code, opened, ["no assignee" in note for note in notes(printed)]), (0, [opened_as[:-2]], [True]))

    refused("an open issue without its line", "no 'Closes #4' line", body=BODY.replace(", closes #4", ""))
    refused("one keyword for two issues, as GitHub reads only the first", "no 'Closes #4' line", body=BODY.replace(", closes #4", ", #4"))
    refused("a keyword in code, which GitHub does not read", "no 'Closes #4' line", body=BODY.replace("closes #4", "`closes #4`"))
    refused("a description that closes an issue to keep open", "closes 4, which --keep-open", "--keep-open", "4")
    code, _, opened = attempt("--keep-open", "4", "--create", body=BODY.replace(", closes #4", ""))
    expect("--keep-open takes a branch that does a part of an issue", (code, len(opened)), (0, 1))
    code, printed, _ = attempt(body=BODY + "This does not fix #12.\n")
    expect("a note names an issue that the merge will close, and no commit refers to", (code, notes(printed)), (0, ["the merge will close 12, to which no commit refers"]))
    refused("a description that does not say what was checked", "no '### Checked' section", body=BODY.replace("### Checked", "Checked"))
    refused("a Checked section that is only an example in code", "no '### Checked' section", body=BODY.replace("### Checked", "```\n### Checked\n```"))
    refused("a link to a Claude session", "links a Claude session", body=BODY + "https://claude.ai/code/session_01\n")
    refused("a name that notifies somebody", "bare @somebody", body=BODY + "As @somebody said, `@Test` and a@example.org.\n")
    for title, reason in (("fix(reader): Read " + "a" * 60, "subject-length"), ("fix(reader): Read empty tables.", "subject-period"),
                          ("fix(reader): Read tables as in #3", "subject-issue-number"), ("Read empty tables", "subject-format"),
                          ("fix(parser): Read empty tables", "subject-scope"), ("docs: Read empty tables", "subject-type")):
        refused(f"the title {title}", reason, title=title)
    code, printed, _ = attempt(title="fix(reader): Keeps empty tables")
    expect("a title that may not be imperative is a note", (code, ["subject-imperative" in note for note in notes(printed)]), (0, [True]))
    refused("a branch that has an open pull request", f"already has an open pull request: {URL}", github=GitHub(pulls=("O",)))
    code, _, opened = attempt("--create", github=GitHub(pulls=("fork",)))
    expect("the pull request of a fork whose branch has the same name does not count", (code, len(opened)), (0, 1))

    code, printed, opened = attempt("--base", "releases/1.x", "--create", body=BODY.replace("Closes #3, closes #4", ""), github=GitHub(linked=()))
    expect("into a release branch, no line has to close an issue", (code, opened[0][2:4], printed[-1]), (0, ["--base", "releases/1.x"], f"opened {URL}"))
    _, printed, _ = attempt("--base", "releases/1.x", "--create", github=GitHub(linked=()))
    expect("there, a note says that GitHub closes nothing, so the script does not miss a link",
           (["will not close an issue" in note for note in notes(printed)], printed[-1]), ([True], f"opened {URL}"))

    commit(repo, "c.txt", "fix(reader): Keep views\n\nRefs: 6\nRefs: 7")
    refused_all = problems(attempt("--create")[1])
    expect("a commit that is not on GitHub, a pull request as an issue, and a number without an issue are problems",
           [reason in problem for reason, problem in zip(("o/r has work at", "refers to 6, which is a pull request", "refers to 7, which o/r does not have"), refused_all, strict=True)], [True] * 3)
    git(repo, "reset", "-q", "--hard", "HEAD~1")
    commit(repo, "d.txt", "fix(reader): Keep views\n\nRefs: 8")
    try:
        attempt()
        expect("the script stops when GitHub does not answer for an issue", "it went on", "it stopped")
    except SystemExit as stop:
        expect("the script stops when GitHub does not answer for an issue, and says why", "rate limit" in str(stop), True)
    git(repo, "reset", "-q", "--hard", "HEAD~1")
    commit(repo, "e.txt", "fix(reader): Keep views\n\n* Keep them. This fixes #4 in part.\n\nRefs: 4")
    git(repo, "push", "-q", "--force", "origin", "work")
    part = BODY.replace(", closes #4", "")
    refused("a commit that closes an issue to keep open", "closes 4, which --keep-open", "--keep-open", "4", body=part)
    expect("without --keep-open, the commit may close the issue", attempt()[0], 0)
    expect("into a release branch, it closes nothing", attempt("--base", "releases/1.x", "--keep-open", "4", body=part)[0], 0)
    git(repo, "reset", "-q", "--hard", "HEAD~1")
    commit(repo, "CLAUDE.md", "docs: Add a scope", RULES.replace("`writer`", "`writer`, `parser`"))
    expect("the title can have a scope that the branch adds", [problem for problem in problems(attempt(title="fix(parser): Read empty tables")[1]) if "scope" in problem], [])
    git(repo, "reset", "-q", "--hard", "HEAD~1")
    for kind in ("fixup", "amend", "squash"):
        commit(repo, "a.txt", f"{kind}! fix(reader): Keep empty tables", f"{kind}\n")
        git(repo, "push", "-q", "--force", "origin", "work")
        refused(f"a leftover {kind}!", "leftover-fixup")
        git(repo, "reset", "-q", "--hard", "HEAD~1")
    git(repo, "push", "-q", "--force", "origin", "work")

    with open(os.path.join(repo, "open.txt"), "w", encoding="utf-8") as stream:
        stream.write("no commit has this\n")
    expect("a note names changes without a commit", ["without a commit" in note for note in notes(attempt()[1])], [True])
    os.remove(os.path.join(repo, "open.txt"))

    git(repo, "branch", "-q", "local")
    _, printed, _ = attempt("--head", "local")
    expect("a branch that GitHub does not have is a problem", ["does not have the branch local" in problem for problem in problems(printed)], [True])
    git(repo, "branch", "-q", "tables#2")
    git(repo, "push", "-q", "origin", "tables#2")
    expect("the name of a branch can have a character with a meaning in an address", problems(attempt("--head", "tables#2")[1]), [])
    git(repo, "branch", "-q", "empty", "main")
    git(repo, "push", "-q", "origin", "empty")
    _, printed, _ = attempt("--head", "empty", title=None)
    expect("a branch without a commit of its own is a problem", problems(printed), ["the branch has no commit that the base lacks"])

    git(repo, "remote", "add", "alias", origin)
    git(repo, "config", "branch.work.pushRemote", "alias")
    expect("a remote can have the target at an address that does not name github.com", attempt("--create")[0], 0)
    mirror = os.path.join(work, "mirror.git")
    git(work, "init", "-q", "--bare", "-b", "main", mirror)
    git(repo, "remote", "set-url", "alias", mirror)
    commit(repo, "g.txt", "fix(reader): Keep more\n\nRefs: 4")
    git(repo, "push", "-q", "alias", "work")
    refused("a commit that only another repository has, as gh would open the branch of the target", "o/r has work at")
    git(repo, "reset", "-q", "--hard", "HEAD~1")
    git(repo, "remote", "add", "fork", "https://github.com/me/r.git")
    git(repo, "config", "branch.work.pushRemote", "fork")
    asked, real = [], create_pr.pushed_commit

    def pushed(folder, remote, branch):
        asked.append((remote, branch))
        return git(folder, "rev-parse", branch)
    create_pr.pushed_commit = pushed
    _, _, opened = attempt("--create")
    create_pr.pushed_commit = real
    expect("a branch that goes to a fork: the script asks the fork, and gh gets the owner", (asked, opened[0][4:6]), ([("fork", "work")], ["--head", "me:work"]))
    git(repo, "config", "--unset", "branch.work.pushRemote")
    git(repo, "config", "branch.work.remote", ".")
    git(repo, "config", "branch.work.merge", "refs/heads/main")
    expect("a branch that tracks a local one goes to origin", attempt()[0], 0)

    other = os.path.join(work, "other")
    git(work, "clone", "-q", origin, other)
    git(other, "config", "user.name", "Test")
    git(other, "config", "user.email", "test@example.org")
    commit(other, "late.txt", "feat: Add something else")
    git(other, "push", "-q", "origin", "main")
    expect("with --no-fetch, the script goes by what the checkout has", notes(attempt("--no-fetch")[1]), [])
    expect("without it, it fetches first, and says how many commits of main the branch lacks", notes(attempt()[1]), ["the branch lacks 1 commits of main"])

    for case, options, reason in (("the base as the head", ("--head", "main"), "main is the base"), ("a base that GitHub does not have", ("--base", "gone"), "origin/gone")):
        try:
            attempt(*options)
            expect(f"the script stops for {case}", "it went on", "it stopped")
        except SystemExit as stop:
            expect(f"the script stops for {case}, and says why", reason in str(stop), True)
    git(repo, "switch", "-q", "--detach")
    for case, options, reason in (("a checkout on no branch", (), "on no branch"), ("--create without a title", ("--create",), "--create needs both")):
        try:
            attempt(*options, title=None)
            expect(f"the script stops for {case}", "it went on", "it stopped")
        except SystemExit as stop:
            expect(f"the script stops for {case}, and says why", reason in str(stop), True)

    print("every case behaves")


if __name__ == "__main__":
    if len(sys.argv) != 2 or os.path.isdir(sys.argv[1]) and os.listdir(sys.argv[1]):
        sys.exit(__doc__)
    main(os.path.abspath(sys.argv[1]))
