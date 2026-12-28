"""Collects the GitHub state of a pull request for a readiness check or a review.

usage: pr_state.py <repo dir> <pr number> [--gh-repo <owner>/<name>] [--json <out file>]

Read-only. It fetches the pull request head as refs/pr/<n> (never checking it out), and prints
the pull request's facts, the merge rules of its base branch, the latest deciding review of
each reviewer, every unresolved review thread, the issues it closes, its commits with their
authors, how many commits of the base it lacks, and how the local branch of the same name differs
from it.
"""
import json
import os
import re
import subprocess
import sys
from urllib.parse import quote

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..", "..", "scripts"))
from dbunit_repository import github_repo, local_head, local_state, origin_repository  # noqa: E402

THREADS_QUERY = """
query($owner: String!, $name: String!, $number: Int!, $endCursor: String) {
  repository(owner: $owner, name: $name) {
    pullRequest(number: $number) {
      reviewThreads(first: 100, after: $endCursor) {
        pageInfo { hasNextPage endCursor }
        nodes {
          id isResolved isOutdated path line originalLine
          comments(first: 30) { totalCount nodes { author { login } body createdAt url } }
        }
      }
    }
  }
}
"""

ISSUES_QUERY = """
query($owner: String!, $name: String!, $number: Int!) {
  repository(owner: $owner, name: $name) {
    pullRequest(number: $number) {
      closingIssuesReferences(first: 50) { nodes { number title state } }
    }
  }
}
"""


def run(args, check=True):
    out = subprocess.run(args, capture_output=True)
    if check and out.returncode != 0:
        raise RuntimeError(" ".join(args[:3]) + ": " + out.stderr.decode("utf-8", "replace").strip())
    return out.stdout.decode("utf-8", "replace")


def behind_line(lacking, base, others=""):
    """Returns what the number of commits that the head lacks means, where None is an unknown number.
    others says which two repositories origin and the pull request have, when they are not the same."""
    if lacking is None:
        why = others or f"could not fetch {base} from the pull request's repository"
        return f"could not count the commits of {base} that the head lacks: {why}, so the base above can be too old or missing"
    if lacking:
        return (f"the head lacks {lacking} commit{'' if lacking == 1 else 's'} of {base}, "
                f"so its push run did not build the merge")
    return f"the head has every commit of {base}"


def behind(repo, ref, base_ref):
    """Returns how many commits of the base the pull request's head lacks, or None without the base in the checkout."""
    count = run(["git", "-C", repo, "rev-list", "--count", f"{ref}..{base_ref}"], check=False).strip()
    return int(count) if count else None


def branch_rules(gh_repo, base):
    """Returns the rules that the active rule sets apply to the branch, or None when GitHub does not tell them."""
    try:
        lines = run(["gh", "api", "--paginate", f"repos/{gh_repo}/rules/branches/{quote(base)}?per_page=100", "--jq", ".[]"])
    except RuntimeError:
        return None
    return [json.loads(line) for line in lines.splitlines() if line.strip()]


def rules_line(base, protection, rules):
    """Returns what a merge into the base needs, by its branch protection and its rule sets together."""
    protected = bool(protection.get("url"))
    hidden = not protected and protection.get("message") != "Branch not protected"
    unread = "could not read the branch protection (it needs admin rights: with them, run the script again)" if hidden else "no branch protection"
    untold = "could not read the rule sets (run the script again)"
    # What one of the two asks for is certain. What neither asks for is not, when the script could not read one of them.
    partial = hidden or rules is None
    if not protected and not rules and not partial:
        return f"rules of {base}: no rule set, and {unread}"

    def enabled(key):
        return (protection.get(key) or {}).get("enabled", False)

    def settings(kind):
        return [rule.get("parameters") or {} for rule in rules or [] if rule["type"] == kind]

    reviews, statuses = settings("pull_request"), settings("required_status_checks")
    old_statuses = protection.get("required_status_checks") or {}
    approvals = max([(protection.get("required_pull_request_reviews") or {}).get("required_approving_review_count", 0)]
                    + [review.get("required_approving_review_count", 0) for review in reviews])
    resolution = enabled("required_conversation_resolution") or \
        any(review.get("required_review_thread_resolution") for review in reviews)
    linear = enabled("required_linear_history") or bool(settings("required_linear_history"))
    checks = list(dict.fromkeys((old_statuses.get("contexts") or [])
                                + [check["context"] for status in statuses for check in status["required_status_checks"]]))
    strict = old_statuses.get("strict") or any(status.get("strict_required_status_checks_policy") for status in statuses)
    otherwise = "unknown" if partial else "not required"
    failed = [text for text, true in ((untold, rules is None), (unread, hidden)) if true]
    source = f"; {', and '.join(failed)}, which can ask for more" if partial else \
        "" if protected else f"; from the rule sets alone, as there is {unread}"
    return (f"rules of {base}: {'at least ' if partial else ''}{approvals} approvals, "
            f"conversation resolution {'required' if resolution else otherwise}, "
            f"linear history {'required' if linear else otherwise}, "
            f"required checks: {', '.join(checks) or ('unknown' if partial else 'none')}, "
            f"up-to-date branch {'required' if strict else otherwise}{source}")


def summary_line(body):
    """Returns the first line of a review comment that reads as text, without badges, markup or emoji."""
    text = re.sub(r"!\[[^\]]*\]\([^)]*\)", "", body.replace("\r", ""))
    text = re.sub(r"<[^>]+>", "", text)
    for line in text.split("\n"):
        if "|" in line:
            continue
        plain = re.sub(r"[*_`|#>\[\]]", "", line).strip()
        if len(re.findall(r"[A-Za-z]{2,}", plain)) >= 4:
            return plain[:110]
    return text.strip().split("\n")[0][:110]


def graphql_pages(query, owner, name, number):
    text = run(["gh", "api", "graphql", "--paginate", "-f", f"query={query}", "-F", f"owner={owner}",
                "-F", f"name={name}", "-F", f"number={number}",
                "--jq", ".data.repository.pullRequest.reviewThreads.nodes[]"])
    return [json.loads(line) for line in text.splitlines() if line.strip()]


def main(argv):
    if len(argv) < 2:
        print(__doc__)
        return 2
    repo, number = argv[0], argv[1].lstrip("#")
    gh_repo = argv[argv.index("--gh-repo") + 1] if "--gh-repo" in argv else github_repo(repo)
    owner, name = gh_repo.split("/")
    pr = json.loads(run(["gh", "pr", "view", number, "-R", gh_repo, "--json",
                         "number,title,author,state,isDraft,baseRefName,headRefName,headRefOid,headRepository,headRepositoryOwner,isCrossRepository,"
                         "mergeStateStatus,mergeable,reviewDecision,reviews,commits,body,url,statusCheckRollup"]))
    print(f"{pr['number']}: {pr['title']}")
    print(f"{pr['url']}")
    print(f"author {pr['author']['login']}, {pr['state']}{' draft' if pr['isDraft'] else ''}, "
          f"{pr['headRepositoryOwner']['login']}:{pr['headRefName']} -> {pr['baseRefName']}, head {pr['headRefOid'][:9]}")
    print(f"merge state {pr['mergeStateStatus']}, mergeable {pr['mergeable']}, "
          f"review decision {pr['reviewDecision'] or 'none'}")

    ref, head = f"refs/pr/{number}", pr["headRefOid"]
    # Fetch the commit that the answer above is about. refs/pull/<n>/head can lag behind it, and a push can move it.
    fetched = subprocess.run(["git", "-C", repo, "fetch", "-q", "--no-prune", "origin", f"+{head}:{ref}"],
                             capture_output=True).returncode == 0
    base_ref = f"origin/{pr['baseRefName']}"
    # The name alone updates origin/<base> only in a clone that tracks that branch: name both sides.
    base_fetched = subprocess.run(["git", "-C", repo, "fetch", "-q", "--no-prune", "origin",
                                   f"+refs/heads/{pr['baseRefName']}:refs/remotes/{base_ref}"],
                                  capture_output=True).returncode == 0
    # The base branch of a fork can lack the newest commits of the original. The two can have the same owner.
    origin = origin_repository(repo)
    others = f"origin is {origin}, and the pull request is in {gh_repo}" if origin.lower() not in ("", gh_repo.lower()) else ""
    if fetched:
        merge_base = run(["git", "-C", repo, "merge-base", base_ref, ref], check=False).strip()
        print(f"fetched {head[:9]} as {ref}; base for reviews and checks: {merge_base[:9]} ({base_ref})")
        print(behind_line(behind(repo, ref, base_ref) if base_fetched and not others else None, pr["baseRefName"], others))
        local = local_head(repo, pr)
        if local:
            same_tree = run(["git", "-C", repo, "rev-parse", f"{local}^{{tree}}"]).strip() == \
                run(["git", "-C", repo, "rev-parse", f"{ref}^{{tree}}"]).strip()
            state = local_state(repo, pr, pr["headRefName"], local)
            why = {"ahead": "new, not pushed", "rewritten": "rewritten here, not pushed",
                   "withdrawn": "pushed before: someone took them out elsewhere, or GitHub lags",
                   "replaced": "old: someone pushed a rewrite of them",
                   "diverged": "rewritten or new here and not pushed, or from before a rewrite that someone pushed from elsewhere"}
            if state == "head":
                print(f"local {pr['headRefName']} is the pull request head")
            elif state == "behind":
                print(f"local {pr['headRefName']} ({local[:9]}) is behind the head, which has all of its commits")
            elif state == "dropped":
                print(f"local {pr['headRefName']} ({local[:9]}) is behind the head, as someone moved it back here")
            elif same_tree:
                print(f"local {pr['headRefName']} ({local[:9]}) has the same tree as the head, in other commits ({why[state]})")
            else:
                ahead = run(["git", "-C", repo, "rev-list", "--count", f"{ref}..{local}"]).strip()
                print(f"local {pr['headRefName']} ({local[:9]}) differs from the head: {ahead} of its commits are "
                      f"not in the head ({why[state]}); a review of the head does not cover them")
    else:
        print(f"could not fetch {head[:9]}, the head of the pull request")

    protection = json.loads(run(["gh", "api", f"repos/{gh_repo}/branches/{quote(pr['baseRefName'])}/protection"],
                                check=False) or "{}")
    settings = json.loads(run(["gh", "api", f"repos/{gh_repo}", "--jq",
                               "{allow_rebase_merge, allow_squash_merge, allow_merge_commit}"]))
    rules = branch_rules(gh_repo, pr["baseRefName"])
    print(rules_line(pr["baseRefName"], protection, rules))
    methods = [m for m, key in (("rebase", "allow_rebase_merge"), ("squash", "allow_squash_merge"),
                                ("merge commit", "allow_merge_commit")) if settings.get(key)]
    print(f"merge methods allowed: {', '.join(methods)}")

    print("\n== checks")
    failing = skipped = 0
    for check in pr["statusCheckRollup"] or []:
        state = check.get("conclusion") or check.get("state") or check.get("status")
        if state == "SKIPPED":
            skipped += 1
        elif state not in ("SUCCESS", "NEUTRAL"):
            failing += 1
            print(f"  {state}: {check.get('workflowName', '')} {check.get('name') or check.get('context')}")
    print(f"  {len(pr['statusCheckRollup'] or [])} checks, {failing} not green, {skipped} skipped" if pr["statusCheckRollup"] else "  none")

    print("\n== reviews (latest deciding review per reviewer; a later comment does not clear it)")
    latest, commented = {}, {}
    for review in pr["reviews"]:
        login = review["author"]["login"]
        if review["state"] in ("APPROVED", "CHANGES_REQUESTED", "DISMISSED"):
            latest[login] = review
        elif review["state"] == "COMMENTED":
            commented[login] = review
    for login in sorted(set(latest) | set(commented)):
        decided = latest.get(login)
        state = f"{decided['state']} {decided['submittedAt'][:10]}" if decided else "no deciding review"
        last_comment = f", last comment {commented[login]['submittedAt'][:10]}" if login in commented else ""
        print(f"  {login}: {state}{last_comment}")
    if not latest and not commented:
        print("  none")
    for login, review in latest.items():
        if review["state"] == "CHANGES_REQUESTED":
            print(f"  CHANGES REQUESTED by {login} still stands")

    print("\n== review threads")
    threads = graphql_pages(THREADS_QUERY, owner, name, number)
    open_threads = [t for t in threads if not t["isResolved"]]
    print(f"  {len(threads)} threads, {len(open_threads)} unresolved")
    for thread in open_threads:
        first = thread["comments"]["nodes"][0] if thread["comments"]["nodes"] else {}
        last = thread["comments"]["nodes"][-1] if thread["comments"]["nodes"] else {}
        where = f"{thread['path']}:{thread['line'] or thread['originalLine']}"
        flags = " outdated" if thread["isOutdated"] else ""
        body = summary_line(first.get("body") or "")
        print(f"  - {where}{flags} ({(first.get('author') or {}).get('login', '?')}, "
              f"{thread['comments']['totalCount']} comments, last by {(last.get('author') or {}).get('login', '?')})")
        print(f"    {body}")
        print(f"    {first.get('url', '')}  thread {thread['id']}")

    print("\n== issues it closes")
    issues = json.loads(run(["gh", "api", "graphql", "-f", f"query={ISSUES_QUERY}", "-F", f"owner={owner}",
                             "-F", f"name={name}", "-F", f"number={number}", "--jq",
                             ".data.repository.pullRequest.closingIssuesReferences.nodes"]))
    for issue in issues:
        print(f"  {issue['number']} {issue['state']} {issue['title'][:90]}")
    if not issues:
        print("  none")

    print("\n== commits")
    if fetched and merge_base:
        log = run(["git", "-C", repo, "log", "--format=%h%x09%an%x09%s", f"{merge_base}..{ref}"]).splitlines()
        authors = {}
        for line in log:
            author = line.split("\t")[1]
            authors[author] = authors.get(author, 0) + 1
        print(f"  {len(log)} commits; authors: " + ", ".join(f"{a} ({n})" for a, n in sorted(authors.items())))
        for line in log:
            sha, _, subject = line.split("\t", 2)
            if subject.startswith(("fixup! ", "amend! ", "squash! ")):
                print(f"  leftover: {sha} {subject[:80]}")
    else:
        print(f"  {len(pr['commits'])} commits (GitHub lists at most 100)")

    if "--json" in argv:
        with open(argv[argv.index("--json") + 1], "w", encoding="utf-8") as f:
            json.dump({"pr": pr, "threads": threads, "closing_issues": issues, "protection": protection,
                       "rules": rules}, f, indent=1)
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
