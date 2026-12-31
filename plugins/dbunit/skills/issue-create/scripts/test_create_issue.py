"""Checks create_issue.py on a throwaway repository: above all, when it creates an issue and when it refuses.

usage: test_create_issue.py <empty work dir>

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
import create_issue  # noqa: E402

os.environ["GIT_CONFIG_GLOBAL"] = os.devnull  # no global Git setting, such as a hook or a signing key, reaches the test

LABELS = ["area: dataset", "type: regression", "from-sourceforge"]
BUG = "## Problem\n\nIt fails.\n\n## Steps to reproduce\n\nRead `Old.java`.\n\n" \
      "## Actual result\n\nAn error.\n\n## Expected result\n\nNo error.\n"
SIBLING = {"title": "Read a table", "labels": [{"name": "area: dataset"}, {"name": "from-sourceforge"}],
           "assignees": [{"login": "somebody"}], "issueType": {"name": "Bug"}}


class GitHub:
    """Answers the calls of the script, and records what it would write."""

    def __init__(self, triage=True, similar=(), milestones=({"title": "3.6.0", "number": 36}, {"title": "3.5.1", "number": 35}), closed=("3.5.0",)):
        self.triage, self.similar, self.milestones, self.written = triage, list(similar), list(milestones), []
        self.closed = list(closed)

    def run(self, args, check=True):
        if args[0] == "git":
            done = subprocess.run(args, capture_output=True, text=True, encoding="utf-8")
            if check and done.returncode:
                raise RuntimeError(done.stderr)
            return done.stdout
        call = args[1:]
        if "POST" in call:
            self.written.append(args)
            return json.dumps({"number": 7, "html_url": "https://github.com/o/r/issues/7"})
        if call[:2] == ["issue", "view"]:
            return json.dumps(SIBLING)
        if call[:2] == ["api", "--paginate"] and call[2].startswith("repos/o/r/labels"):
            return "\n".join(LABELS) + "\n"
        if call[:2] == ["api", "repos/o/r/milestones?state=open&per_page=100"]:
            return json.dumps(self.milestones)
        if call == ["api", "--paginate", "repos/o/r/milestones?state=closed&per_page=100", "--jq", ".[].title"]:
            return "".join(title + "\n" for title in self.closed)
        if call == ["api", "repos/o/r", "--jq", ".permissions"]:
            return json.dumps({"triage": self.triage})
        if call[:4] == ["api", "-X", "GET", "search/issues"]:
            return json.dumps({"items": self.similar})
        sys.exit(f"FAILED: the script made a call that the test does not know: {' '.join(args)}")


def git(repo, *args):
    done = subprocess.run(["git", *args], cwd=repo, capture_output=True, text=True, encoding="utf-8")
    if done.returncode:
        sys.exit(f"git {' '.join(args)} failed: {done.stderr}")
    return done.stdout.strip()


def write(path, text):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w", encoding="utf-8", newline="\n") as stream:
        stream.write(text)


def expect(name, actual, wanted):
    if actual != wanted:
        print(f"FAILED: {name}\n  expected {wanted}\n  but was  {actual}")
        sys.exit(1)


def create_repository(work, name="repo", released=True):
    """Creates a repository with the release 3.5.0, which has Old.java but not New.java, or one without a release."""
    repo = os.path.join(work, name)
    os.makedirs(repo)
    git(repo, "init", "-q", "-b", "main")
    for key, value in (("user.name", "Test"), ("user.email", "test@example.org"), ("core.autocrlf", "false"),
                       ("commit.gpgsign", "false"), ("tag.gpgsign", "false"), ("core.quotePath", "true")):
        git(repo, "config", key, value)
    for name in ("Old.java", "New.java"):
        write(os.path.join(repo, name), "class A {\n}\n")
        git(repo, "add", "-A")
        git(repo, "commit", "-q", "-m", f"feat: Add {name}")
        if released and name == "Old.java":
            git(repo, "tag", "dbunit-3.5.0")
    return repo


def main(work):
    repo = create_repository(work)
    body_file = os.path.join(work, "body.md")

    def attempt(*options, body=BUG, title="Reader fails on empty tables", github=None, repo=repo):
        """Runs the script. Returns its exit code, what it printed, and what it wrote to GitHub."""
        write(body_file, body)
        github = github or GitHub()
        create_issue.run = github.run
        printed = io.StringIO()
        with contextlib.redirect_stdout(printed):
            code = create_issue.main([repo, "--title", title, "--body-file", body_file, "--gh-repo", "o/r", *options])
        return code, printed.getvalue(), github.written

    label = ("--label", "area: dataset")
    bug = ("--type", "Bug", *label)
    released = ("--lines", "Old.java:1-2")

    code, printed, written = attempt(*bug, *released)
    expect("a dry run without a problem succeeds", (code, "PROBLEM" in printed), (0, False))
    expect("a dry run creates nothing", written, [])
    expect("a dry run says that it is one", "dry run" in printed, True)
    expect("the milestone is the next minor release", "milestone: 3.6.0 (number 36)" in printed, True)

    code, printed, written = attempt(*bug, *released, "--assignee", "me", "--create")
    expect("--create succeeds", (code, "created 7: https://github.com/o/r/issues/7" in printed), (0, True))
    expect("--create makes one issue, with everything that the dry run showed", written,
           [["gh", "api", "repos/o/r/issues", "-X", "POST", "-f", "title=Reader fails on empty tables",
             "-F", f"body=@{body_file}", "-f", "type=Bug", "-F", "milestone=36", "-f", "labels[]=area: dataset",
             "-f", "assignees[]=me"]])

    for case, options, more, problem in (
            ("a bug without its sections", (*bug, *released), {"body": "## Problem\n"}, "no '## Expected result' section"),
            ("a name that notifies somebody", (*bug, *released), {"body": BUG + "Ask @somebody.\n"}, "bare @somebody"),
            ("an unknown type", ("--type", "Defect", *label), {}, "type 'Defect' is not"),
            ("a title with an issue number", (*bug, *released), {"title": "Reader fails as in #12"}, "names an issue number"),
            ("a title that is too long", (*bug, *released), {"title": "a" * 257}, "longer than 256"),
            ("no label", ("--type", "Bug", *released), {}, "no labels"),
            ("a label that does not exist", (*bug, *released, "--label", "area: gone"), {}, "label 'area: gone' does not exist"),
            ("a milestone that is not open", (*bug, *released, "--milestone", "9.9.0"), {}, "no open milestone '9.9.0'"),
            ("no rights to set labels", (*bug, *released), {"github": GitHub(triage=False)}, "no triage rights"),
            ("a bug that names no lines", bug, {}, "a Bug needs --lines"),
            ("a bug in unreleased code", (*bug, "--lines", "New.java:1-2"), {}, "no line named by --lines is in a release"),
            ("lines that do not exist", (*bug, "--lines", "Old.java:8-9"), {}, "no blame for Old.java:8-9"),
            ("lines after the end of the file", (*bug, "--lines", "Old.java:1-3"), {}, "Old.java has only 2 of the 3 lines of Old.java:1-3"),
            ("lines in another form", (*bug, "--lines", "Old.java"), {}, "is not <path>:<from>-<to>")):
        code, printed, written = attempt(*options, "--create", **more)
        expect(f"--create refuses {case}", (code, written), (1, []))
        expect(f"the script names the problem: {case}",
               any(problem in line for line in printed.splitlines() if line.startswith("PROBLEM:")), True)

    _, printed, _ = attempt(*bug, *released, "--milestone", "9.9.0")
    expect("a milestone that is not open comes with the open ones, and the command that creates it",
           "open ones: 3.6.0, 3.5.1" in printed and "gh api repos/o/r/milestones -f title=9.9.0" in printed, True)
    _, printed, _ = attempt(*bug, *released, "--milestone", "Next release")
    expect("the command quotes a title with a space", "gh api repos/o/r/milestones -f 'title=Next release'. Then" in printed, True)
    _, printed, _ = attempt(*bug, *released, "--milestone", "3.5.0")
    expect("the script names a closed milestone as closed, without a command that creates it again",
           ("the milestone '3.5.0' is closed; open ones: 3.6.0, 3.5.1. " in printed, "-f title=3.5.0" in printed), (True, False))
    with_v, without = {"title": "v3.6.0", "number": 61}, {"title": "3.6.0", "number": 36}
    for case, milestones, line in (("the open milestone of the version may have a v", [with_v], "milestone: v3.6.0 (number 61)"),
                                   ("of two titles for one version, the one without a v counts", [with_v, without], "milestone: 3.6.0 (number 36)")):
        _, printed, _ = attempt(*bug, *released, github=GitHub(milestones=milestones))
        expect(case, (line in printed.splitlines(), "PROBLEM" in printed), (True, False))
    _, printed, _ = attempt(*bug, *released, "--milestone", "3.5.0", github=GitHub(closed=["v3.5.0"]))
    expect("the script names a closed milestone with a v as closed, without a command that creates it again",
           ("the milestone 'v3.5.0' is closed; " in printed, "-f title=" in printed), (True, False))
    unreleased, task = create_repository(work, "unreleased", released=False), ("--type", "Task", *label)
    _, printed, _ = attempt(*task, github=GitHub(milestones=[{"title": "v2.6.*", "number": 26}]), repo=unreleased)
    expect("without a release, no open milestone counts, whatever its title", "no milestone, as no release tag gives the next one; open ones: v2.6.*. " in printed, True)
    code, printed, written = attempt(*task, "--create", github=GitHub(milestones=()), repo=unreleased)
    expect("--create refuses without a release and a milestone", (code, written), (1, []))
    expect("the script asks for a title, and names the command that creates a milestone",
           "PROBLEM:   no milestone, as no release tag gives the next one; open ones: none. " in printed
           and "gh api repos/o/r/milestones -f 'title=<title>'" in printed, True)
    names_setting = 'note:      a repository without releases needs no milestone when .claude/repository.json has "released": false'
    _, unused, _ = attempt(*task, github=GitHub(milestones=(), closed=()), repo=unreleased)
    expect("without a release tag and an open milestone, the script names the released setting", names_setting in unused, True)
    code, _, written = attempt(*task, "--milestone", "1.0.0", "--create", repo=unreleased,
                               github=GitHub(milestones=[{"title": "1.0.0", "number": 1}]))
    expect("with the milestone that the maintainer chose, --create succeeds", (code, "milestone=1" in written[0]), (0, True))

    write(os.path.join(unreleased, ".claude", "repository.json"), '{"released": false}')
    code, printed, written = attempt(*task, "--create", github=GitHub(milestones=(), closed=()), repo=unreleased)
    expect("where the released setting is false and no milestone is open, --create needs none, and says so",
           (code, [call[9:] for call in written], "note:      no milestone, as " in printed), (0, [["-f", "type=Task", "-f", "labels[]=area: dataset"]], True))
    code, printed, written = attempt(*task, "--create", github=GitHub(milestones=[{"title": "1.0.0", "number": 1}], closed=()), repo=unreleased)
    expect("with that setting, the script still asks when a milestone is open", (code, written, "open ones: 1.0.0. Ask" in printed), (1, [], True))
    git(unreleased, "tag", "nightly")
    code, _, written = attempt(*task, "--create", github=GitHub(milestones=(), closed=()), repo=unreleased)
    expect("with that setting, a tag that is no release changes nothing", (code, len(written)), (0, 1))
    git(unreleased, "tag", "-d", "nightly")
    code, printed, written = attempt(*task, "--milestone", "1.0.0", "--create", github=GitHub(milestones=(), closed=()), repo=unreleased)
    expect("with that setting, --create still refuses a milestone that does not exist", (code, written, "no open milestone '1.0.0'" in printed), (1, [], True))
    write(os.path.join(unreleased, ".claude", "repository.json"), '{"released": true}')
    code, _, written = attempt(*task, "--create", github=GitHub(milestones=(), closed=()), repo=unreleased)
    expect("where the released setting is true, --create still needs a milestone", (code, written), (1, []))
    write(os.path.join(unreleased, ".claude", "repository.json"), '{"released": false}')
    git(unreleased, "tag", "v1.2.3")
    code, _, written = attempt(*task, "--create", github=GitHub(milestones=(), closed=()), repo=unreleased)
    expect("from the first release tag on, the released setting no longer counts, and --create needs a milestone", (code, written), (1, []))

    behind, origin = create_repository(work, "behind"), os.path.join(work, "origin.git")
    git(work, "clone", "-q", "--bare", behind, origin)
    git(behind, "remote", "add", "origin", origin)
    git(behind, "tag", "-d", "dbunit-3.5.0")
    code, printed, _ = attempt(*bug, *released, "--no-fetch", repo=behind)
    expect("--no-fetch goes on with the tags of the checkout", (code, "is in no release tag" in printed), (1, True))
    code, printed, _ = attempt(*bug, *released, repo=behind)
    expect("without it, the script fetches the tag of the release first", (code, "is released, first in dbunit-3.5.0" in printed), (0, True))

    code, printed, written = attempt("--type", "Bug", *released, "--no-labels", "--create")
    expect("--no-labels takes an issue without labels", (code, [call[9:] for call in written], "labels:    -" in printed),
           (0, [["-f", "type=Bug", "-F", "milestone=36"]], True))
    code, _, written = attempt("--like", "5", *released, "--no-labels", "--create")
    expect("with --no-labels, --like copies the type and the assignee, but no label", (code, [call[9:] for call in written]),
           (0, [["-f", "type=Bug", "-F", "milestone=36", "-f", "assignees[]=somebody"]]))
    code, printed, written = attempt(*bug, *released, "--no-labels", "--create")
    expect("--create refuses --no-labels together with --label", (code, written, "PROBLEM:   --no-labels and --label" in printed), (1, [], True))

    code, _, written = attempt(*bug, "--lines", "New.java:1", "--lines", "Old.java:1", "--create")
    expect("one released line is enough", (code, len(written)), (0, 1))
    code, _, written = attempt(*bug, "--no-release-check", "--create")
    expect("--no-release-check takes a bug without lines", (code, len(written)), (0, 1))
    code, printed, written = attempt(*bug, "--lines", "New.java:1", "--no-release-check", "--create")
    expect("--no-release-check takes a bug in lines without a release tag, and still names their commit",
           (code, len(written), "is in no release tag" in printed), (0, 1, True))
    for lines in ("Old.java:8-9", "New.java:1-3"):
        code, _, written = attempt(*bug, "--lines", lines, "--no-release-check", "--create")
        expect(f"but no lines that do not exist: {lines}", (code, written), (1, []))
    code, _, written = attempt("--type", "Feature", *label, "--create", body="## Problem\n\nMail a@example.org, `@Test`.\n")
    expect("a feature needs only the problem, and code and mail addresses notify nobody", (code, len(written)), (0, 1))

    code, printed, written = attempt("--like", "5", "--label", "type: regression", *released, "--milestone", "3.5.1", "--create")
    expect("--like copies the type, the assignee, and the labels, but not the mark of the migration", (code, written[0][9:]),
           (0, ["-f", "type=Bug", "-F", "milestone=35", "-f", "labels[]=area: dataset", "-f", "labels[]=type: regression",
                "-f", "assignees[]=somebody"]))

    _, _, written = attempt("--like", "5", "--type", "Task", "--assignee", "me", "--assignee", "you", "--create")
    expect("--type and --assignee replace what --like copied", written[0][9:],
           ["-f", "type=Task", "-F", "milestone=36", "-f", "labels[]=area: dataset", "-f", "assignees[]=me",
            "-f", "assignees[]=you"])

    similar = [{"number": 3, "state": "closed", "title": "Reader fails on empty tables"},
               {"number": 4, "state": "open", "title": "Document the writer"}]
    _, printed, _ = attempt(*bug, *released, github=GitHub(similar=similar))
    expect("an issue with the same title is a likely duplicate", "LIKELY DUPLICATE 3 100% (closed)" in printed, True)
    expect("the script does not list an issue about something else", "Document the writer" in printed, False)

    write(os.path.join(repo, "src", "changes", "changes.xml"), '<action issue="8" type="fix">REUSE ME</action>\n')
    write(os.path.join(repo, "Größe.java"), "class B {\n}\n")
    git(repo, "add", "Größe.java")
    git(repo, "commit", "-q", "-m", "feat: Add a class")
    _, printed, _ = attempt(*bug, *released, body=BUG + "See Gone.java and Größe.java.\n")
    expect("the script names a reserved issue number", "changes.xml reserves issue 8" in printed, True)
    write(os.path.join(repo, "docs", "changes.xml"), '<action issue="9" type="fix">REUSE ME</action>\n')
    settings = os.path.join(repo, ".claude", "repository.json")
    write(settings, '{"changelog": "docs/changes.xml"}')
    _, named, _ = attempt(*bug, *released)
    expect("it reads the changes.xml that the setting names", [number for number in (8, 9) if f"changes.xml reserves issue {number}" in named], [9])
    write(settings, '{"changelog": "doc/changes.xml"}')
    _, missing, _ = attempt(*bug, *released)
    expect("it says when that file is missing, but not when the file is only not committed",
           ["which the changelog setting names" in text for text in (missing, named)], [True, False])
    os.remove(settings)
    expect("the script names a file that is not committed", "'Gone.java' is not a committed file" in printed, True)
    expect("the script does not name a committed file, whatever its name", [name for name in ("Old", "Größe") if f"'{name}.java' is not" in printed], [])

    print("every case behaves")


if __name__ == "__main__":
    if len(sys.argv) != 2 or os.path.isdir(sys.argv[1]) and os.listdir(sys.argv[1]):
        sys.exit(__doc__)
    main(os.path.abspath(sys.argv[1]))
