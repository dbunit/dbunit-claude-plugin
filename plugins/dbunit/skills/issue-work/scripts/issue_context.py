"""Collects what is known about a GitHub issue before any work on it starts.

usage: issue_context.py <repo dir> <issue number> [--no-fetch] [--gh-repo <owner>/<name>]

Read-only on GitHub. It fetches every branch and tag first; when that fails, it asks, and --no-fetch goes on
without. The issue is one of the repository that the settings of the checkout name, or else of the origin
remote, unless --gh-repo names another. It prints the issue (the SourceForge migration header dropped, the GitHub facts
kept), its comments, the issues it or its comments mention, the commits on any ref whose
message references it, the release tags and branches those commits are in, the changes.xml
actions with its number at HEAD, the pull requests and local branches that mention it, and
its row in a plan document under $DBUNIT_PLANS_DIR, if one has a row for it.
"""
import glob
import json
import os
import re
import subprocess
import sys

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..", "..", "scripts"))
from dbunit_repository import changes_xml, default_branch, first_release, github_repo, missing_changes_xml, refresh  # noqa: E402


def run(args, check=False):
    out = subprocess.run(args, capture_output=True)
    if check and out.returncode != 0:
        raise RuntimeError(out.stderr.decode("utf-8", "replace").strip())
    return out.stdout.decode("utf-8", "replace")


def git(repo, *args):
    return run(["git", "-C", repo, *args]).strip()


def without_migration_header(body):
    body = re.sub(r"<!--\s*sf-migration.*?-->\s*", "", body or "", flags=re.S)
    return re.sub(r"(?m)^> \*\*Migrated from SourceForge\*\*.*(\n>.*)*\n?", "", body)


def section(title):
    print(f"\n== {title}")


def main(argv):
    if len(argv) < 2:
        print(__doc__)
        return 2
    repo, number = argv[0], argv[1].lstrip("#")
    refresh(repo, "--no-fetch" in argv)
    main_branch = default_branch(repo).removeprefix("origin/")
    gh_repo = argv[argv.index("--gh-repo") + 1] if "--gh-repo" in argv else github_repo(repo)
    issue = json.loads(run(["gh", "issue", "view", number, "-R", gh_repo, "--json",
                            "number,title,state,stateReason,labels,milestone,assignees,issueType,"
                            "body,comments,url,createdAt"], check=True))
    labels = ", ".join(l["name"] for l in issue["labels"]) or "-"
    print(f"{issue['number']}: {issue['title']}")
    print(f"{issue['url']}")
    print(f"state {issue['state']}{' (' + issue['stateReason'] + ')' if issue.get('stateReason') else ''}, "
          f"type {(issue.get('issueType') or {}).get('name', '-')}, "
          f"milestone {(issue.get('milestone') or {}).get('title', '-')}, labels {labels}, "
          f"assignees {', '.join(a['login'] for a in issue['assignees']) or '-'}")
    migrated = "sf-migration" in (issue["body"] or "")
    if migrated:
        print("migrated from SourceForge: cite only the GitHub number and facts above")

    section("body")
    print(without_migration_header(issue["body"]).strip() or "(empty)")

    section(f"comments ({len(issue['comments'])})")
    for comment in issue["comments"]:
        print(f"--- {comment['author']['login']} {comment['createdAt'][:10]}")
        print(without_migration_header(comment["body"]).strip())

    text = issue["body"] + "\n".join(c["body"] for c in issue["comments"])
    mentioned = sorted({int(n) for n in re.findall(r"(?:#|issues/)(\d+)\b", text)} - {int(number)})
    section("issues it mentions")
    for other in mentioned[:15]:
        info = run(["gh", "issue", "view", str(other), "-R", gh_repo, "--json", "title,state,stateReason,milestone",
                    "--jq", '"\\(.state) \\(.stateReason // "") \\(.milestone.title // "-") | \\(.title)"'])
        print(f"{other}: {info.strip() or '(not an issue, or not found)'}")
    if not mentioned:
        print("none")

    section("commits that reference it (all refs)")
    log = git(repo, "log", "--all", "-E", "--format=%H %h %an | %s",
              f"--grep=^Refs: {number}$", f"--grep=#{number}([^0-9]|$)", f"--grep=issue {number}([^0-9]|$)")
    if not log:
        print("none")
    for line in log.splitlines()[:30]:
        sha, rest = line.split(" ", 1)
        tag = first_release(repo, sha)
        branches = git(repo, "for-each-ref", "--contains", sha, "--format=%(refname:short)", "refs/heads", "refs/remotes").split()
        on_main = f"origin/{main_branch}" in branches or main_branch in branches
        release_branches = sorted(b for b in branches if "releases/" in b)
        # A branch counts once, whether it is here, on GitHub, or both. origin is the short name of origin/HEAD.
        work = sorted({b.removeprefix("origin/") for b in branches if "backup" not in b and "releases/" not in b} - {main_branch, "origin"})
        where = [f"first released in {tag}" if tag else "in no release",
                 f"on {main_branch}" if on_main else f"not on {main_branch}"]
        if release_branches:
            where.append("on " + ", ".join(release_branches))
        if branches and not on_main and not release_branches and not work:
            where.append("only on backup branches: the branch was rewritten since")
        if work and not on_main:  # each newer branch has a commit of main too
            where.append("on " + ", ".join(work[:3]) + (f" (+{len(work) - 3})" if len(work) > 3 else ""))
        print(f"{rest}\n    {'; '.join(where)}")

    section("changes.xml actions at HEAD")
    path = changes_xml(repo)
    changes = git(repo, "show", f"HEAD:{path}") if path else ""
    actions = re.findall(r'(<release version="([^"]+)")|<action [^>]*issue="' + number + r'"[^>]*>\s*(.*?)\s*</action>',
                         changes, re.S)
    release, found = None, False
    for whole, version, text_ in actions:
        if whole:
            release = version
        elif text_:
            found = True
            print(f"{release}: {text_[:200]}")
    if not found:
        print(missing_changes_xml(repo, "HEAD") or "none")

    section("pull requests that mention it")
    found = run(["gh", "pr", "list", "-R", gh_repo, "--state", "all", "--search", f"{number} in:title,body",
                 "--limit", "50", "--json", "number,title,state,headRefName,body"])
    name = re.escape(gh_repo.split("/")[1])
    reference = re.compile(rf"(?:(?<![\w/])#|{name}/issues/|Refs:\s*|[Ii]ssues?\s+){number}\b|^{number}-",
                           re.M)
    shown = 0
    for pr in json.loads(found or "[]"):
        if pr["headRefName"].startswith("dependabot/"):
            continue
        if reference.search(pr["title"]) or reference.search(pr["body"] or "") or reference.search(pr["headRefName"]):
            print(f"{pr['number']} {pr['state']} {pr['headRefName']} | {pr['title']}")
            shown += 1
    if not shown:
        print("none")

    section("local and remote branches named for it")
    branches = git(repo, "branch", "-a", "--format=%(refname:short)", "--list", f"*{number}*")
    print(branches or "none")

    plans_dir = os.environ.get("DBUNIT_PLANS_DIR")
    if plans_dir and os.path.isdir(plans_dir):
        section("plan document rows")
        hits = 0
        for path in glob.glob(os.path.join(plans_dir, "**", "*.adoc"), recursive=True):
            with open(path, encoding="utf-8", errors="replace") as f:
                lines = f.read().replace("\r\n", "\n").split("\n")
            for i, line in enumerate(lines):
                if re.search(rf"issues/{number}\[", line):
                    start = i
                    while start > 0 and lines[start - 1].strip():
                        start -= 1
                    end = i
                    while end + 1 < len(lines) and lines[end + 1].strip():
                        end += 1
                    print(f"--- {os.path.relpath(path, plans_dir)}:{start + 1}")
                    for row_line in lines[start:end + 1]:
                        print(row_line[:300])
                    hits += 1
        if not hits:
            print("none")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
