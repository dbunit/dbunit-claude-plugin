"""Checks link_pr.py: above all, when it changes the description of a pull request, and that it keeps the text there.

usage: test_link_pr.py <empty work dir>

Prints "every case behaves" and exits 0, or names the failing case and exits 1. It never calls GitHub: canned answers
take the place of gh, and a call without one fails the test.
"""
import contextlib
import io
import json
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import link_pr  # noqa: E402


class GitHub:
    """Answers the calls of the script for pull request 7, and records the description that it would write."""

    def __init__(self, body, state="OPEN", base="main", linked=(), links=True):
        self.body, self.state, self.base, self.linked, self.links = body, state, base, list(linked), links
        self.written, self.files = [], []

    def gh(self, *args):
        if args[:5] == ("pr", "view", "7", "-R", "o/r"):
            return json.dumps({"state": self.state, "baseRefName": self.base, "body": self.body,
                               "closingIssuesReferences": [{"number": number} for number in self.linked]})
        if args[:3] == ("repo", "view", "o/r"):
            return "main\n"
        if args[:6] == ("pr", "edit", "7", "-R", "o/r", "--body-file"):
            with open(args[6], encoding="utf-8", newline="") as stream:
                self.written.append(stream.read())
            self.files.append(args[6])
            if self.links:
                self.linked += [int(number) for number in link_pr.KEYWORD.findall(self.written[-1])]
            return ""
        sys.exit(f"FAILED: the script made a call that the test does not know: gh {' '.join(args)}")


def expect(name, actual, wanted):
    if actual != wanted:
        print(f"FAILED: {name}\n  expected {wanted}\n  but was  {actual}")
        sys.exit(1)


def attempt(github, *options):
    """Runs the script for pull request 7. Returns what it printed, and why it stopped, if it did."""
    link_pr.gh = github.gh
    sys.argv = ["link_pr.py", "7", "--gh-repo", "o/r", *options]
    printed, stopped = io.StringIO(), None
    with contextlib.redirect_stdout(printed):
        try:
            link_pr.main()
        except SystemExit as stop:
            stopped = str(stop.code)
    if stopped and stopped.startswith("FAILED"):
        sys.exit(stopped)
    return printed.getvalue(), stopped


def main():
    github = GitHub("Adds a reader.\n")
    printed, stopped = attempt(github, "12", "13")
    expect("without --apply, the script writes nothing", (github.written, stopped), ([], None))
    expect("without --apply, it shows the description", "Adds a reader.\n\nCloses #12\nCloses #13\n" in printed, True)

    for case, body, issues, wanted in (
            ("keeps the description and adds a line for each issue", "Adds a reader.\r\n\r\n* One.\r\n", ("12", "13"),
             "Adds a reader.\n\n* One.\n\nCloses #12\nCloses #13\n"),
            ("needs no description", "", ("12",), "Closes #12\n"),
            ("takes an issue once", "Text", ("12", "12"), "Text\n\nCloses #12\n"),
            ("adds no line for an issue that a keyword names", "Fixes #12, see #13", ("12", "13"),
             "Fixes #12, see #13\n\nCloses #13\n")):
        github = GitHub(body)
        printed, stopped = attempt(github, *issues, "--apply")
        expect(f"the script {case}", (github.written, stopped), ([wanted], None))
        expect("it says that the issues are linked", "every issue is now linked" in printed, True)
        expect("it removes its file", os.path.exists(github.files[0]), False)

    for keyword in ("close", "Closes", "closed", "fix", "Fixes", "fixed", "resolve", "Resolves:", "RESOLVED"):
        github = GitHub(f"{keyword} #12")
        printed, _ = attempt(github, "12", "--apply")
        expect(f"an issue behind {keyword} needs no line", (github.written, "already named" in printed), ([], True))

    for case, github, reason in (
            ("is closed", GitHub("Text", state="CLOSED"), "is CLOSED"),
            ("is merged", GitHub("Text", state="MERGED"), "is MERGED"),
            ("targets another branch", GitHub("Text", base="releases/3.5.x"), "targets releases/3.5.x, not main")):
        _, stopped = attempt(github, "12", "--apply")
        expect(f"the script refuses a pull request that {case}", (github.written, reason in (stopped or "")), ([], True))

    printed, _ = attempt(GitHub("Text", links=False), "12", "--apply")
    expect("the script says when GitHub did not link an issue", "not yet listed as closing issues: 12" in printed, True)
    printed, _ = attempt(GitHub("Text", linked=[12]), "12")
    expect("an issue linked by hand gets a line too", "linked by hand already" in printed and "Closes #12" in printed, True)

    by_hand = list(range(1, link_pr.HAND_LINK_LIMIT + 1))
    expect("an issue that a keyword names is not linked by hand", link_pr.hand_links("Closes #2", [3, 2, 1]), [1, 3])
    expect("one link below the limit gives no alert", link_pr.limit_alert(7, "", by_hand[1:], False), None)
    expect("a keyword does not count for the limit", link_pr.limit_alert(7, "Closes #1", by_hand, False), None)
    expect("the limit gives an alert", "ALERT: pull request 7 has 10 issues linked by hand" in attempt(
        GitHub("Text", linked=by_hand), "12")[0], True)
    expect("after the merge, the alert says to unlink one",
           "unlink one of them" in link_pr.limit_alert(7, "", by_hand, True), True)

    print("every case behaves")


if __name__ == "__main__":
    if len(sys.argv) != 2 or os.path.isdir(sys.argv[1]) and os.listdir(sys.argv[1]):
        sys.exit(__doc__)
    main()
