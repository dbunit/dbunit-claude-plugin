"""Checks and posts the replies to a pull request's review threads, after the fixes are pushed.

usage: post_replies.py <repo dir> <pr number> <replies.md> [--post] [--branch <local branch>]
                       [--gh-repo <owner>/<name>]

The replies file is the one review_feedback.py --out wrote: a `## <thread id>` section per
thread with a `resolve: yes|no` line and the reply text, and an optional `## pr` section posted
as one conversation comment. Sections with no text are skipped. A line starting with # is a
note, ignored, only before the section's text begins; inside the text it is part of the reply.

Dry run by default: it prints what it would post and every PROBLEM, and exits 1 while one
remains. A problem is: the local branch is not the pull request head (the fixes are not pushed, or
the branch is old and needs an update, and the script says which, as far as Git knows), the pull
request's branch has no local one (pass --branch with the one that has the fixes, or with
refs/pr/<n> when there is no fix left to push), a reply cites a commit the pushed head does not hold
(a squash rewrote it), a bare @name that would notify that GitHub user, a signature line, a thread
id that is not one of the pull request's, or a thread that is already resolved. With --post and no
problem, it posts each reply, resolves the threads marked `resolve: yes`, and reads the threads back.
"""
import json
import os
import re
import subprocess
import sys

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..", "..", "scripts"))
from dbunit_repository import github_repo, local_head, local_state  # noqa: E402

THREADS_QUERY = """
query($owner: String!, $name: String!, $number: Int!, $endCursor: String) {
  repository(owner: $owner, name: $name) {
    pullRequest(number: $number) {
      reviewThreads(first: 100, after: $endCursor) {
        pageInfo { hasNextPage endCursor }
        nodes { id isResolved path line originalLine comments(last: 1) { nodes { author { login } } } }
      }
    }
  }
}
"""
REPLY_MUTATION = """
mutation($thread: ID!, $body: String!) {
  addPullRequestReviewThreadReply(input: {pullRequestReviewThreadId: $thread, body: $body}) { comment { url } }
}
"""
RESOLVE_MUTATION = """
mutation($thread: ID!) { resolveReviewThread(input: {threadId: $thread}) { thread { isResolved } } }
"""
SIGNATURE = re.compile(r"on behalf of|generated with|claude code|^\s*[-_]{2,}\s*$|🤖", re.I | re.M)


def run(args, check=True):
    out = subprocess.run(args, capture_output=True)
    if check and out.returncode != 0:
        raise RuntimeError(" ".join(args[:3]) + ": " + out.stderr.decode("utf-8", "replace").strip())
    return out.stdout.decode("utf-8", "replace")


def parse(path):
    sections, current = [], None
    with open(path, encoding="utf-8") as f:
        for line in f.read().replace("\r\n", "\n").split("\n"):
            heading = re.match(r"^## (\S+)\s*$", line)
            if heading:
                current = {"id": heading.group(1), "resolve": False, "lines": []}
                sections.append(current)
            elif current is None or (line.startswith("#") and not current["lines"]):
                continue
            elif re.match(r"^resolve:\s*(yes|no)\s*$", line, re.I) and not current["lines"]:
                current["resolve"] = line.split(":")[1].strip().lower() == "yes"
            elif line.strip() or current["lines"]:
                current["lines"].append(line)
    for section in sections:
        section["body"] = "\n".join(section.pop("lines")).strip()
    return [s for s in sections if s["body"]]


def bare_mentions(body):
    outside_code = re.sub(r"```.*?```|`[^`\n]*`", "", body, flags=re.S)
    return re.findall(r"(?<![\w.`/])@([A-Za-z][\w-]*)", outside_code)


def main(argv):
    if len(argv) < 3:
        print(__doc__)
        return 2
    repo, number, replies_path = argv[0], argv[1].lstrip("#"), argv[2]
    gh_repo = argv[argv.index("--gh-repo") + 1] if "--gh-repo" in argv else github_repo(repo)
    owner, name = gh_repo.split("/")
    post = "--post" in argv

    pr = json.loads(run(["gh", "pr", "view", number, "-R", gh_repo, "--json",
                         "headRefName,headRefOid,headRepository,headRepositoryOwner,isCrossRepository,state,url"]))
    branch = argv[argv.index("--branch") + 1] if "--branch" in argv else pr["headRefName"]
    ref, head = f"refs/pr/{number}", pr["headRefOid"]
    # Fetch the commit that GitHub named. refs/pull/<n>/head can lag behind it, and a push can move it.
    run(["git", "-C", repo, "fetch", "-q", "--no-prune", "origin", f"+{head}:{ref}"])
    problems = []
    local = run(["git", "-C", repo, "rev-parse", "--verify", "-q", branch], check=False).strip()
    state = local_state(repo, pr, branch, local) if local else "missing"
    other_ways = f"pass --branch {ref} when there is no fix left to push, or pass --branch <the branch that has the fixes>"
    if state != "head" and "--branch" not in argv and not local_head(repo, pr):
        problems.append(f"found no local branch for {branch}{' of the fork' if pr['isCrossRepository'] else ''}: "
                        f"pass --branch <the branch that has the fixes>, or --branch {ref} when there is no fix left to push")
    elif state == "behind":
        # The branch has no commit to push. Git rejects a push of it, and a forced one takes commits out of the pull request.
        problems.append(f"local {branch} is {local[:9]}, behind the pull request head {head[:9]}: update it or {other_ways}")
    elif state == "dropped":
        problems.append(f"local {branch} is {local[:9]}, which someone moved back here, behind the pull request head {head[:9]}: "
                        f"push it, which takes --force-with-lease, when the pull request has to lose the commits after it, or "
                        f"update it or {other_ways}")
    elif state == "withdrawn":
        problems.append(f"local {branch} is {local[:9]}, which someone pushed before, and the pull request head {head[:9]} is an "
                        f"older commit of it: run this again when that push is new, as GitHub can lag; otherwise, someone took the "
                        f"newer commits out elsewhere, and a push brings them back: push it only when the pull request has to have "
                        f"them, or update it or {other_ways}")
    elif state == "replaced":
        problems.append(f"local {branch} is {local[:9]}, which someone pushed before the pull request head {head[:9]} replaced it: "
                        f"do not push it again; update it or {other_ways}")
    elif state == "rewritten":
        problems.append(f"local {branch} is {local[:9]}, which someone rewrote here from the pull request head {head[:9]}: "
                        f"push the fixes first, which takes --force-with-lease, or pass --branch")
    elif state == "diverged":
        problems.append(f"local {branch} is {local[:9]}, the pull request head is {head[:9]}, and each has commits that the "
                        f"other lacks: push the fixes first when only the local branch has them (a forced push drops the "
                        f"commits that only the head has), or {other_ways}")
    elif state != "head":
        problems.append(f"local {branch} is {local[:9] or 'missing'}, the pull request head is {head[:9]}: "
                        f"push the fixes first, or pass --branch")

    threads = {}
    for line in run(["gh", "api", "graphql", "--paginate", "-f", f"query={THREADS_QUERY}", "-F", f"owner={owner}",
                     "-F", f"name={name}", "-F", f"number={number}", "--jq",
                     ".data.repository.pullRequest.reviewThreads.nodes[]"]).splitlines():
        if line.strip():
            thread = json.loads(line)
            threads[thread["id"]] = thread

    sections = parse(replies_path)
    if not sections:
        print("no reply has text; nothing to post")
        return 0
    for section in sections:
        sid, body = section["id"], section["body"]
        where = "conversation comment" if sid == "pr" else sid
        if sid != "pr":
            thread = threads.get(sid)
            if not thread:
                problems.append(f"{sid}: not a review thread of pull request {number}")
                continue
            where = f"{thread['path']}:{thread['line'] or thread['originalLine']} ({sid})"
            if thread["isResolved"]:
                problems.append(f"{where}: already resolved; drop the reply or reopen the thread on GitHub")
        for sha in sorted(set(re.findall(r"(?<![\w/])([0-9a-f]{7,40})(?![\w])", body))):
            full = run(["git", "-C", repo, "rev-parse", "--verify", "-q", f"{sha}^{{commit}}"], check=False).strip()
            contained = full and subprocess.run(["git", "-C", repo, "merge-base", "--is-ancestor", full, head],
                                                capture_output=True).returncode == 0
            if not contained:
                problems.append(f"{where}: cites {sha}, which the pushed head does not hold; "
                                f"take the SHA from git log {ref}")
        for mention in bare_mentions(body):
            problems.append(f"{where}: bare @{mention} notifies that GitHub user; put it in backticks")
        if SIGNATURE.search(body):
            problems.append(f"{where}: drop the signature or attribution line; replies are plain text")
        print(f"--- {where}{'  then resolve' if section['resolve'] else ''}")
        print("    " + body.replace("\n", "\n    "))

    for problem in problems:
        print(f"PROBLEM {problem}")
    if problems:
        return 1
    if not post:
        print(f"\ndry run: {len(sections)} replies ready; run again with --post to post them")
        return 0

    for section in sections:
        if section["id"] == "pr":
            print(run(["gh", "pr", "comment", number, "-R", gh_repo, "--body", section["body"]]).strip())
            continue
        url = run(["gh", "api", "graphql", "-f", f"query={REPLY_MUTATION}", "-F", f"thread={section['id']}",
                   "-f", f"body={section['body']}", "--jq",
                   ".data.addPullRequestReviewThreadReply.comment.url"]).strip()
        print(f"posted {url}")
        if section["resolve"]:
            run(["gh", "api", "graphql", "-f", f"query={RESOLVE_MUTATION}", "-F", f"thread={section['id']}"])
    after = {}
    for line in run(["gh", "api", "graphql", "--paginate", "-f", f"query={THREADS_QUERY}", "-F", f"owner={owner}",
                     "-F", f"name={name}", "-F", f"number={number}", "--jq",
                     ".data.repository.pullRequest.reviewThreads.nodes[]"]).splitlines():
        if line.strip():
            thread = json.loads(line)
            after[thread["id"]] = thread
    for section in sections:
        if section["id"] in after:
            thread = after[section["id"]]
            last = thread["comments"]["nodes"][0]["author"]["login"] if thread["comments"]["nodes"] else "?"
            print(f"{section['id']}: {'resolved' if thread['isResolved'] else 'open'}, last comment by {last}")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
