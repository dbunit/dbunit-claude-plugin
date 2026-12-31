"""Prepares a GitHub issue, checks it, and creates it only when asked.

usage: create_issue.py <repo dir> --title <title> --body-file <file> [--type Bug|Feature|Task]
                       [--label <label>]... [--no-labels] [--assignee <login>] [--like <issue number>]
                       [--milestone <title>] [--lines <path>:<from>-<to>]...
                       [--no-release-check] [--create] [--gh-repo <owner>/<name>]

Without --create it changes nothing: it prints the checks, possible duplicates and the
command it would run. The issue belongs to the repository that the settings of the checkout
name, or else to that of the origin remote, unless --gh-repo names another. --like copies the labels (except from-sourceforge, which marks migrated
issues), the type and the assignees of a sibling issue;
--label adds to its labels, and --type and --assignee replace its type and assignees. An issue without
labels needs --no-labels, with which --like copies none. The milestone defaults to the next minor release (the newest
x.y.0 release tag plus one minor), never the changes.xml SNAPSHOT version; when it is not
open, the script says that it is closed, or names the command that creates one, and does not run it. An issue
goes without a milestone only where the released setting is false, no release tag exists, and the repository has no milestones, open or closed. A Bug needs
--lines for the code it is about, so that the script can check that the code is released: an
issue is for users of a release, so a defect only in unreleased code gets none. With
--no-release-check, it still says which commits own the lines, and takes the issue. It refuses
--create while a check fails.
"""
import json
import os
import re
import shlex
import subprocess
import sys

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..", "..", "scripts"))
from dbunit_repository import SETTINGS, changes_xml, first_release, github_repo, milestone_version, missing_changes_xml, next_minor, release_tags, script_facts  # noqa: E402

BUG_SECTIONS = ["## Problem", "## Steps to reproduce", "## Actual result", "## Expected result"]
STOP_WORDS = {"the", "and", "for", "with", "from", "that", "this", "when", "into", "does", "not", "its",
              "are", "but", "has", "have", "was", "were", "which", "their", "them", "then", "than",
              "fails", "fail", "make", "makes", "dbunit"}
TYPES = {"Bug", "Feature", "Task"}
NOT_COPIED = {"from-sourceforge"}


def run(args, check=True):
    out = subprocess.run(args, capture_output=True)
    if check and out.returncode != 0:
        raise RuntimeError(f"{' '.join(args[:4])}...: " + out.stderr.decode("utf-8", "replace").strip())
    return out.stdout.decode("utf-8", "replace")


def gh_json(*args):
    return json.loads(run(["gh", *args]))


def parse(argv):
    opts = {"labels": [], "assignees": [], "lines": [], "create": False, "no_release_check": False,
            "no_labels": False, "gh_repo": None}
    if not argv or argv[0].startswith("--"):
        return None
    opts["repo"] = argv[0]
    i = 1
    while i < len(argv):
        arg = argv[i]
        if arg in ("--create", "--no-release-check", "--no-labels"):
            opts[arg[2:].replace("-", "_")] = True
            i += 1
            continue
        value = argv[i + 1]
        if arg == "--label":
            opts["labels"].append(value)
        elif arg == "--assignee":
            opts["assignees"].append(value)
        elif arg == "--lines":
            opts["lines"].append(value)
        else:
            opts[arg[2:].replace("-", "_")] = value
        i += 2
    return opts


def strip_code(text):
    text = re.sub(r"```.*?```", "", text, flags=re.S)
    return re.sub(r"`[^`\n]*`", "", text)


def check_body(body, issue_type, repo, problems, notes):
    for section in BUG_SECTIONS if issue_type == "Bug" else BUG_SECTIONS[:1]:
        if section not in body:
            problems.append(f"the body has no '{section}' section")
    prose = strip_code(body)
    for name in sorted(set(re.findall(r"(?<![\w.@/])@([A-Za-z][\w-]*)", prose))):
        problems.append(f"bare @{name} outside backticks notifies a GitHub user; put it in backticks")
    tracked = run(["git", "-C", repo, "ls-files"]).splitlines()
    names = {os.path.basename(p) for p in tracked}
    for path in sorted(set(re.findall(r"[\w./-]+\.(?:java|adoc|xml|md|py|sh|yml|yaml|json|properties)\b", body))):
        if path.startswith(("http", "www.")) or "://" in path:
            continue
        if path not in tracked and os.path.basename(path) not in names:
            notes.append(f"'{path}' is not a committed file; an issue names only committed files")


def release_check(repo, specs, problems, notes):
    released = False
    for spec in specs:
        m = re.fullmatch(r"(.+):(\d+)-(\d+)", spec) or re.fullmatch(r"(.+):(\d+)", spec)
        if not m:
            problems.append(f"--lines '{spec}' is not <path>:<from>-<to>")
            continue
        path, start = m.group(1), m.group(2)
        end = m.group(3) if m.lastindex == 3 else start
        blame = run(["git", "-C", repo, "blame", "-l", "-s", "-L", f"{start},{end}", "HEAD", "--", path], check=False)
        found, wanted = blame.split("\n")[:-1], abs(int(end) - int(start)) + 1
        owners = sorted({line[:40].lstrip("^") for line in found})
        if not owners:
            problems.append(f"no blame for {spec}")
            continue
        if len(found) < wanted:  # git blame leaves out the lines after the end of the file, without an error
            problems.append(f"{path} has only {len(found)} of the {wanted} lines of {spec}")
        for sha in owners:
            tag = first_release(repo, sha)
            subject = run(["git", "-C", repo, "log", "-1", "--format=%h %s", sha]).strip()
            if tag:
                released = True
                notes.append(f"{spec}: {subject} is released, first in {tag}")
            else:
                notes.append(f"{spec}: {subject} is in no release tag")
    return released


def significant_words(text):
    return {w.lower().rstrip(".") for w in re.findall(r"[A-Za-z][\w.]+", text)
            if len(w) > 3 and w.lower() not in STOP_WORDS}


def duplicates(gh_repo, title):
    """Searches the issues, open and closed, with the title's words, and scores each hit by the
    share of the title's significant words its title contains."""
    words = [w for w in re.findall(r"[A-Za-z][\w.]+", title) if len(w) > 3 and w.lower() not in STOP_WORDS]
    wanted = significant_words(title)
    if not wanted:
        return []
    queries = [" ".join(words[:6])]
    if len(words) > 3:
        queries.append(" ".join(words[:3]))
    seen = {}
    for query in queries:
        found = gh_json("api", "-X", "GET", "search/issues", "-f", f"q=repo:{gh_repo} is:issue {query}",
                        "-f", "per_page=10")
        for item in found.get("items", []):
            have = significant_words(item["title"])
            score = len(wanted & have) / len(wanted)
            seen[item["number"]] = (score, item["number"], item["state"], item["title"])
    return sorted((hit for hit in seen.values() if hit[0] > 0.3), reverse=True)


def placeholders(repo):
    path = changes_xml(repo)
    if not path or not os.path.exists(os.path.join(repo, path)):
        return []
    text = open(os.path.join(repo, path), encoding="utf-8").read()
    return re.findall(r'issue="(\d+)"[^>]*>\s*[^<]*REUSE ME', text, re.I)


def titled(titles, wanted):
    """Returns the title that is the wanted one, or else that of the same version, such as v3.6.0 for 3.6.0, or None."""
    version = milestone_version(wanted)
    return wanted if wanted in titles else next((title for title in titles if version and milestone_version(title) == version), None)


def goes_without_releases(repo):
    """Returns whether the released setting is false and still counts, as no release tag exists."""
    return script_facts(repo).get("released") is False and not release_tags(repo)


def main(argv):
    opts = parse(argv)
    if not opts or "title" not in opts or "body_file" not in opts:
        print(__doc__)
        return 2
    repo = opts["repo"]
    gh_repo = opts["gh_repo"] or github_repo(repo)
    problems, notes = [], []
    with open(opts["body_file"], encoding="utf-8") as f:
        body = f.read()
    labels, assignees, issue_type = list(opts["labels"]), list(opts["assignees"]), opts.get("type")
    if opts.get("like"):
        sib = gh_json("issue", "view", opts["like"], "-R", gh_repo, "--json", "labels,assignees,issueType,title")
        copied = [] if opts["no_labels"] else [l["name"] for l in sib["labels"] if l["name"] not in NOT_COPIED]
        labels = copied + [l for l in labels if l not in copied]
        assignees = assignees or [a["login"] for a in sib["assignees"]]
        issue_type = issue_type or (sib.get("issueType") or {}).get("name")
        notes.append(f"copied from {opts['like']} ({sib['title'][:60]})")
    if issue_type not in TYPES:
        problems.append(f"type '{issue_type}' is not Bug, Feature or Task")
    title = opts["title"]
    if len(title) > 256:
        problems.append("the title is longer than 256 characters")
    if re.search(r"#\d+", title):
        problems.append("the title names an issue number")
    check_body(body, issue_type, repo, problems, notes)

    if issue_type == "Bug":
        if opts["lines"]:
            if not release_check(repo, opts["lines"], problems, notes) and not opts["no_release_check"]:
                problems.append("no line named by --lines is in a release: a defect only in unreleased "
                                "code gets no issue; fix it as a fixup! of the commit that made it")
        elif not opts["no_release_check"]:
            problems.append("a Bug needs --lines <path>:<from>-<to> for the released-code check "
                            "(or --no-release-check, with the reason given to the maintainer)")

    repo_labels = set(run(["gh", "api", "--paginate", f"repos/{gh_repo}/labels?per_page=100",
                           "--jq", ".[].name"]).splitlines())
    for label in labels:
        if label not in repo_labels:
            problems.append(f"label '{label}' does not exist in {gh_repo}")
    if labels and opts["no_labels"]:
        problems.append("--no-labels and --label exclude each other: give one of them")
    elif not labels and not opts["no_labels"]:
        problems.append("no labels: give --label or --like, or --no-labels when no label of the repository fits")

    milestone_title = opts.get("milestone") or next_minor(repo)
    milestones = gh_json("api", f"repos/{gh_repo}/milestones?state=open&per_page=100")
    open_title = titled([m["title"] for m in milestones], milestone_title)
    milestone = next((m for m in milestones if m["title"] == open_title), None)
    milestone_title = open_title or milestone_title
    closed = [] if milestone else run(["gh", "api", "--paginate", f"repos/{gh_repo}/milestones?state=closed&per_page=100",
                                       "--jq", ".[].title"]).splitlines()
    if not milestone_title and not milestones and not closed and goes_without_releases(repo):
        notes.append("no milestone, as the released setting is false and the repository has no milestones")
    elif not milestone:
        open_ones = f"open ones: {', '.join(m['title'] for m in milestones) or 'none'}"
        milestone_title = titled(closed, milestone_title) or milestone_title
        if milestone_title in closed:
            problems.append(f"the milestone '{milestone_title}' is closed; {open_ones}. When its release is out, the checkout "
                            f"can lack the tag: run git fetch --tags, and try again. Or pass an open one with --milestone")
        else:
            missing = f"no open milestone '{milestone_title}'" if milestone_title else \
                "no milestone, as no release tag gives the next one"
            create = shlex.join(["gh", "api", f"repos/{gh_repo}/milestones", "-f", f"title={milestone_title or '<title>'}"])
            tags = ". When a release is out, the checkout can lack its tag: run git fetch --tags, and try again" \
                if closed and not milestone_title else ""
            if not (milestone_title or milestones or closed or release_tags(repo)):
                notes.append(f'a repository without releases needs no milestone when {SETTINGS} has "released": false')
            problems.append(f"{missing}; {open_ones}. Ask the maintainer which one to use, or whether to create one: "
                            f"{create}. Then pass it with --milestone{tags}")

    permissions = gh_json("api", f"repos/{gh_repo}", "--jq", ".permissions")
    if not permissions.get("triage"):
        problems.append("no triage rights: GitHub would drop the labels, milestone and assignee; "
                        "give the maintainer the title, body and labels to file instead")

    missing = missing_changes_xml(repo, "HEAD")
    if missing and not os.path.exists(os.path.join(repo, changes_xml(repo))):
        notes.append(f"{missing}, so the script did not look for a REUSE ME placeholder")
    reserved = placeholders(repo)
    if reserved:
        notes.append("changes.xml reserves issue " + ", ".join(reserved)
                     + " with a REUSE ME placeholder: repurpose it instead of creating a new issue")

    print(f"title:     {title}")
    print(f"type:      {issue_type}")
    print(f"labels:    {', '.join(labels) or '-'}")
    print(f"assignee:  {', '.join(assignees) or '-'}")
    print(f"milestone: {milestone_title or '-'}" + (f" (number {milestone['number']})" if milestone else ""))
    print(f"body:      {opts['body_file']}")
    for note in notes:
        print(f"note:      {note}")
    dups = duplicates(gh_repo, title)
    for score, number, state, dup_title in dups[:8]:
        flag = "LIKELY DUPLICATE " if score >= 0.75 and len(significant_words(title)) > 1 else ""
        print(f"similar:   {flag}{number} {score:.0%} ({state}) {dup_title[:90]}")
    if not dups:
        print("similar:   none found")
    for problem in problems:
        print(f"PROBLEM:   {problem}")

    command = ["gh", "api", f"repos/{gh_repo}/issues", "-X", "POST", "-f", f"title={title}",
               "-F", f"body=@{opts['body_file']}", "-f", f"type={issue_type}"]
    if milestone:
        command += ["-F", f"milestone={milestone['number']}"]
    for label in labels:
        command += ["-f", f"labels[]={label}"]
    for login in assignees:
        command += ["-f", f"assignees[]={login}"]
    if not opts["create"]:
        print("\ndry run; the command it would run:")
        print("  " + " ".join(f"'{c}'" if " " in c or "[" in c else c for c in command))
        return 1 if problems else 0
    if problems:
        print("\nnot created: fix the problems first")
        return 1
    created = json.loads(run(command))
    print(f"\ncreated {created['number']}: {created['html_url']}")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
