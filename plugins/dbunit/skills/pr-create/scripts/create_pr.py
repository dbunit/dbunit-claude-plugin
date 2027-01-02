"""Shows what a pull request of a branch would hold, checks its title and description, and opens it only when asked.

usage: create_pr.py <repo dir> [--base <branch>] [--head <branch>] [--title <title> --body-file <file>]
                    [--keep-open <issue>]... [--assignee <login>] [--draft] [--no-fetch] [--create]
                    [--gh-repo <owner>/<name>]

Without --title and --body-file, it prints what the description needs: the commits, the issues that they refer to, and
the size. With both, it also checks the two, and prints the command that it would run. Only --create runs it, and not
while a PROBLEM remains. It never pushes: a branch that GitHub does not have at the same commit is a PROBLEM.

The base is the default branch without --base, and the head is the current branch without --head. Each open issue that
the commits refer to needs a "Closes #<n>" line in the description, so that the merge closes it. --keep-open names an
issue of which the branch does only a part. Into another branch than the default one, GitHub ignores such a line. The
assignee is the account that gh uses, unless --assignee names another. It fetches every branch and tag first; when that
fails, it asks, and --no-fetch goes on without.
"""
import argparse
import json
import os
import re
import shlex
import subprocess
import sys
from urllib.parse import quote

HERE = os.path.dirname(os.path.abspath(__file__))
SKILLS = os.path.join(HERE, "..", "..")
sys.path[:0] = [HERE, os.path.join(SKILLS, "..", "scripts"),
                *(os.path.join(SKILLS, skill, "scripts") for skill in ("issue-create", "issue-status-review", "commit-rules-review"))]
from branch_size import base_ref, branch_size, git, size_report  # noqa: E402
from check_rules import Report, check_subject, types_and_scopes  # noqa: E402
from create_issue import strip_code  # noqa: E402
from dbunit_repository import GITHUB_URL, default_branch, github_repo, refresh, skipped_rules  # noqa: E402
from link_pr import KEYWORD  # noqa: E402

REFS = re.compile(r"^Refs:\s*(.+)$", re.MULTILINE)
LEFTOVER = re.compile(r"(?:fixup|amend|squash)! ")
CHECKED = re.compile(r"^#{2,} Checked\b", re.MULTILINE)
SESSION_LINK = re.compile(r"claude\.ai/code/session")


def gh(*args, missing=None):
    """Returns what gh prints, or the value of missing when GitHub does not have what the call asks for."""
    done = subprocess.run(["gh", *args], capture_output=True, text=True, encoding="utf-8", errors="replace")
    if done.returncode and missing is not None and "HTTP 404" in done.stderr:
        return missing
    if done.returncode:
        sys.exit(f"gh {' '.join(args[:3])} failed: {done.stderr.strip()}")
    return done.stdout


def push_remote(repo, branch):
    """Returns the remote that a push of the branch goes to: that of a fork, when Git is set up so, or else origin."""
    remote = git(repo, "for-each-ref", "--format=%(push:remotename)", f"refs/heads/{branch}").strip()
    return remote if remote and remote != "." else "origin"  # "." is a branch that tracks a local one


def pushed_commit(repo, remote, branch):
    """Returns the commit that the remote has for the branch, or "" when it does not have the branch."""
    return git(repo, "ls-remote", remote, f"refs/heads/{branch}").split("\t")[0].strip()


def target_commit(gh_repo, branch):
    """Returns the commit that the repository of the pull request has for the branch, or "" when it does not have the branch."""
    ref = json.loads(gh("api", f"repos/{gh_repo}/git/ref/heads/{quote(branch)}", missing="null"))
    return ref["object"]["sha"] if ref else ""


def remote_owner(repo, remote):
    """Returns the owner of the remote's repository on GitHub, or "" for another host."""
    url = GITHUB_URL.fullmatch(git(repo, "remote", "get-url", remote).strip())
    return url.group(1).split("/")[0] if url else ""


def commits(repo, base, head):
    """Returns the short hash, the subject, and the message of each commit, the oldest first."""
    found = []
    for record in git(repo, "log", "--reverse", "--format=%h%x1f%B%x1e", f"{base}..{head}").split("\x1e"):
        if record.strip():
            sha, message = record.strip("\n").split("\x1f", 1)
            found.append((sha, message.split("\n", 1)[0], message.replace("\r\n", "\n")))
    return found


def referenced(found):
    """Returns the numbers in the Refs lines of the commits, in the order of the numbers."""
    return sorted({int(number) for _, _, message in found for line in REFS.findall(message) for number in re.findall(r"\d+", line)})


def read_issues(gh_repo, numbers, problems):
    """Maps each number to the state and the title of its issue. A pull request is no issue, so it is left out."""
    issues = {}
    for number in numbers:
        issue = json.loads(gh("api", f"repos/{gh_repo}/issues/{number}", missing="null"))
        if not issue:
            problems.append(f"a commit refers to {number}, which {gh_repo} does not have")
        elif "pull_request" in issue:
            problems.append(f"a commit refers to {number}, which is a pull request and no issue")
        else:
            issues[number] = (issue["state"], issue["title"])
    return issues


def check_branch(repo, gh_repo, branch, found, problems, notes):
    """Checks that GitHub has the branch as it is here, and no open pull request for it. Returns the head for gh."""
    remote = push_remote(repo, branch)
    target_owner = gh_repo.split("/")[0]
    owner = remote_owner(repo, remote) or target_owner
    in_target = owner.lower() == target_owner.lower()
    local = git(repo, "rev-parse", branch).strip()
    if in_target:  # gh then opens the branch of the target, also when the remote is another repository
        place, pushed = gh_repo, target_commit(gh_repo, branch)
    else:
        place, pushed = remote, pushed_commit(repo, remote, branch)
    if not pushed:
        problems.append(f"{place} does not have the branch {branch}: the user has to push it first")
    elif pushed != local:
        problems.append(f"{place} has {branch} at {pushed[:9]}, and it is at {local[:9]} here: the user has to push it first")
    pulls = json.loads(gh("pr", "list", "-R", gh_repo, "--head", branch, "--state", "open", "--json", "url,headRepositoryOwner"))
    for pull in pulls:
        if ((pull["headRepositoryOwner"] or {}).get("login") or "").lower() == owner.lower():
            problems.append(f"the branch already has an open pull request: {pull['url']}")
    if not found:
        problems.append("the branch has no commit that the base lacks")
    if git(repo, "rev-parse", "HEAD").strip() == local and git(repo, "status", "--porcelain").strip():
        notes.append("the checkout has changes without a commit, which the pull request will not have")
    return branch if in_target else f"{owner}:{branch}"


def check_subjects(repo, head, title, found, problems, notes):
    """Checks the title by the rules for the subject of a commit, and that no commit still waits for its squash."""
    report = Report(True, set(skipped_rules(repo)))
    if title is not None:
        check_subject(report, "the title", title, *types_and_scopes(repo, head))
    for sha, subject, _ in found:
        if LEFTOVER.match(subject):
            report.add("NOTE", "leftover-fixup", sha, f"squash it first: {subject}")
    for rule, hits in report.hits.items():
        target = problems if report.levels[rule] == "ERROR" else notes
        target.extend(f"{hit['where']}: {hit['detail']} ({rule})" for hit in hits)


def check_messages(found, keep_open, problems):
    """Checks that no commit closes an issue to keep open, as GitHub reads the keywords in commit messages too."""
    for sha, _, message in found:
        closed = {int(number) for number in KEYWORD.findall(message)}
        for number in sorted(closed & keep_open):
            problems.append(f"the message of {sha} closes {number}, which --keep-open keeps open")


def check_body(body, issues, keep_open, closes, problems, notes):
    """Checks the description. closes says whether GitHub closes an issue when this pull request merges."""
    prose = strip_code(body)
    named = {int(number) for number in KEYWORD.findall(prose)}
    if not CHECKED.search(prose):
        problems.append("the description has no '### Checked' section")
    if SESSION_LINK.search(body):
        problems.append("the description links a Claude session, which opens only for the account that ran it")
    for name in sorted(set(re.findall(r"(?<![\w.@/])@([A-Za-z][\w-]*)", prose))):
        problems.append(f"bare @{name} outside backticks notifies a GitHub user; put it in backticks")
    for number in sorted(named & keep_open):
        problems.append(f"the description closes {number}, which --keep-open keeps open")
    if not closes:
        if named:
            notes.append("GitHub will not close an issue by this pull request, as it does not go into the default branch")
        return
    for number, (state, _) in issues.items():
        if state == "open" and number not in named | keep_open:
            problems.append(f"the description has no 'Closes #{number}' line; pass --keep-open {number} when the branch does only a part of it")
    for number in sorted(named - set(issues)):
        notes.append(f"the merge will close {number}, to which no commit refers")


def unlinked(gh_repo, url, body):
    """Returns the issues that the description closes and GitHub did not link to the pull request."""
    linked = json.loads(gh("pr", "view", url, "-R", gh_repo, "--json", "closingIssuesReferences"))["closingIssuesReferences"]
    return sorted({int(number) for number in KEYWORD.findall(strip_code(body))} - {issue["number"] for issue in linked})


def parse(argv):
    parser = argparse.ArgumentParser(usage=__doc__, add_help=False)
    parser.add_argument("repo")
    for option in ("--base", "--head", "--title", "--body-file", "--gh-repo"):
        parser.add_argument(option)
    parser.add_argument("--assignee", default="@me")
    parser.add_argument("--keep-open", type=int, action="append", default=[])
    for option in ("--draft", "--no-fetch", "--create"):
        parser.add_argument(option, action="store_true")
    args = parser.parse_args(argv)
    if (args.title is None) != (args.body_file is None) or args.create and args.title is None:
        sys.exit("pass --title and --body-file together; --create needs both")
    return args


def main(argv):
    args = parse(argv)
    repo = args.repo
    refresh(repo, args.no_fetch)
    gh_repo = args.gh_repo or github_repo(repo)
    branch = args.head or git(repo, "branch", "--show-current").strip()
    if not branch:
        sys.exit("the checkout is on no branch: pass --head <branch>")
    default, base = default_branch(repo), base_ref(repo, args.base)
    base_name = base.removeprefix("origin/")
    if branch == base_name:
        sys.exit(f"{branch} is the base: pass the branch with the work as --head")
    problems, notes = [], []
    found = commits(repo, base, branch)
    head = check_branch(repo, gh_repo, branch, found, problems, notes)
    issues = read_issues(gh_repo, referenced(found), problems)
    check_subjects(repo, branch, args.title, found, problems, notes)
    behind = int(git(repo, "rev-list", "--count", f"{branch}..{base}"))
    if behind:
        notes.append(f"the branch lacks {behind} commits of {base_name}")

    print(f"from:      {head}")
    print(f"into:      {base_name} of {gh_repo}")
    lines, files = branch_size(repo, base, branch)
    report = size_report(lines, files)
    print("\n".join(report))
    for sha, subject, _ in found:
        print(f"commit:    {sha} {subject}")
    for number, (state, title) in issues.items():
        print(f"issue:     {number} ({state}) {title}")
    command = ["gh", "pr", "create", "-R", gh_repo, "--base", base_name, "--head", head]
    if args.title is not None:
        with open(args.body_file, encoding="utf-8") as stream:
            body = stream.read()
        keep_open = set(args.keep_open)
        check_body(body, issues, keep_open, base == default, problems, notes)
        if base == default:
            check_messages(found, keep_open, problems)
        command += ["--title", args.title, "--body-file", args.body_file]
        if json.loads(gh("api", f"repos/{gh_repo}", "--jq", ".permissions")).get("triage"):
            command += ["--assignee", args.assignee]
        else:
            notes.append("no assignee, as the account of gh has no triage rights")
        command += ["--draft"] if args.draft else []
        print(f"title:     {args.title}")
        print(f"body:      {args.body_file}")
    for note in notes:
        print(f"note:      {note}")
    for problem in problems:
        print(f"PROBLEM:   {problem}")
    if args.title is None:
        return 1 if problems else 0
    if not args.create:
        print(f"\ndry run; the command it would run:\n  {shlex.join(command)}")
        return 1 if problems else 0
    if problems:
        print("\nnot opened: fix the problems first")
        return 1
    url = gh(*command[1:]).strip().splitlines()[-1]
    print(f"\nopened {url}")
    try:
        missing = unlinked(gh_repo, url, body) if base == default else []
    except SystemExit as failure:  # the pull request is open all the same
        print(f"could not check which issues GitHub linked: {failure}")
        return 0
    if missing:
        print(f"GitHub did not link {', '.join(map(str, missing))} yet: check the Development links again in a minute")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
