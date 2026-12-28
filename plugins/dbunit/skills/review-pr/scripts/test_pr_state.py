"""Checks how pr_state.py counts the commits of the base that a pull request lacks, and how it names the merge rules.

usage: test_pr_state.py <empty work dir>

Prints "every case behaves" and exits 0, or names the failing case and exits 1. It needs no GitHub access.
"""
import contextlib
import io
import json
import os
import subprocess
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import pr_state  # noqa: E402

os.environ["GIT_CONFIG_GLOBAL"] = os.devnull  # no global Git setting, such as a hook or a signing key, reaches the test

OTHER = ("could not count the commits of main that the head lacks: origin is %s, and the pull request is in O/r, "
         "so the base above can be too old or missing")
UNCOUNTED = ("could not count the commits of main that the head lacks: could not fetch main from the pull request's repository, "
             "so the base above can be too old or missing")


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


def check_rules():
    """Checks the line with the merge rules, for the two places where GitHub keeps them."""
    unprotected, hidden = {"message": "Branch not protected"}, {"message": "Not Found"}
    classic = {"url": "x", "required_status_checks": {"strict": True, "contexts": []},
               "required_conversation_resolution": {"enabled": True}, "required_linear_history": {"enabled": True}}
    rule_set = [{"type": "deletion"}, {"type": "required_linear_history"},
                {"type": "required_status_checks",
                 "parameters": {"strict_required_status_checks_policy": True,
                                "required_status_checks": [{"context": "script-tests", "integration_id": 1}]}}]
    review = {"type": "pull_request",
              "parameters": {"required_approving_review_count": 2, "required_review_thread_resolution": True}}

    expect("branch protection alone", pr_state.rules_line("main", classic, []),
           "rules of main: 0 approvals, conversation resolution required, linear history required, "
           "required checks: none, up-to-date branch required")
    reviewed = {"url": "x", "required_pull_request_reviews": {"required_approving_review_count": 1},
                "required_status_checks": {"strict": False, "contexts": ["build"]}}
    expect("branch protection and a rule set together", pr_state.rules_line("main", reviewed, rule_set),
           "rules of main: 1 approvals, conversation resolution not required, linear history required, "
           "required checks: build, script-tests, up-to-date branch required")
    expect("a rule set alone", pr_state.rules_line("main", unprotected, rule_set),
           "rules of main: 0 approvals, conversation resolution not required, linear history required, "
           "required checks: script-tests, up-to-date branch required; from the rule sets alone, as there is "
           "no branch protection")
    expect("a rule set next to branch protection that the script could not read",
           pr_state.rules_line("main", hidden, rule_set),
           "rules of main: at least 0 approvals, conversation resolution unknown, linear history required, "
           "required checks: script-tests, up-to-date branch required; could not read the branch protection "
           "(it needs admin rights: with them, run the script again), which can ask for more")
    expect("a rule set for pull requests adds to the branch protection",
           pr_state.rules_line("main", {"url": "x"}, [review]),
           "rules of main: 2 approvals, conversation resolution required, linear history not required, "
           "required checks: none, up-to-date branch not required")
    expect("neither of them", pr_state.rules_line("main", unprotected, []),
           "rules of main: no rule set, and no branch protection")
    expect("no rule set, and branch protection that the script could not read", pr_state.rules_line("main", hidden, []),
           "rules of main: at least 0 approvals, conversation resolution unknown, linear history unknown, "
           "required checks: unknown, up-to-date branch unknown; could not read the branch protection "
           "(it needs admin rights: with them, run the script again), which can ask for more")

    def refuse(*_, **__):
        raise RuntimeError("gh api: Not Found (HTTP 404)")

    real, pr_state.run = pr_state.run, refuse
    unread = pr_state.branch_rules("o/r", "main")
    expect("rules that GitHub does not tell are not the same as none", pr_state.rules_line("main", unprotected, unread),
           "rules of main: at least 0 approvals, conversation resolution unknown, linear history unknown, "
           "required checks: unknown, up-to-date branch unknown; could not read the rule sets (run the script again), "
           "which can ask for more")
    expect("when the script could read neither, the line names both", pr_state.rules_line("main", hidden, unread),
           "rules of main: at least 0 approvals, conversation resolution unknown, linear history unknown, "
           "required checks: unknown, up-to-date branch unknown; could not read the rule sets (run the script again), "
           "and could not read the branch protection (it needs admin rights: with them, run the script again), "
           "which can ask for more")
    expect("branch protection does not hide that the rule sets are missing", pr_state.rules_line("main", {"url": "x"}, unread),
           "rules of main: at least 0 approvals, conversation resolution unknown, linear history unknown, "
           "required checks: unknown, up-to-date branch unknown; could not read the rule sets (run the script again), which can ask for more")
    pr_state.run = lambda *_, **__: '{"type":"deletion"}\n{"type":"required_linear_history"}\n'
    expect("GitHub's answer has one rule per line", [r["type"] for r in pr_state.branch_rules("o/r", "main")],
           ["deletion", "required_linear_history"])
    pr_state.run = real


def check_main(work, repo):
    """Runs the script for pull request 7, the branch work of the repository, with canned answers in place of gh."""
    origin = os.path.join(work, "origin.git")
    git(work, "init", "-q", "--bare", origin)
    git(repo, "remote", "add", "origin", origin)
    git(repo, "push", "-q", "origin", "main", "work:refs/pull/7/head")
    git(repo, "update-ref", "refs/remotes/origin/main", "main~2")

    pull = {"number": 7, "title": "Change the branch", "url": "https://github.com/o/r/pull/7", "author": {"login": "me"},
            "state": "OPEN", "isDraft": False, "baseRefName": "main", "headRefName": "work",
            "headRefOid": git(repo, "rev-parse", "work"), "headRepository": {"name": "r"}, "headRepositoryOwner": {"login": "o"}, "isCrossRepository": False,
            "mergeStateStatus": "BEHIND", "mergeable": "MERGEABLE", "reviewDecision": "", "reviews": [], "commits": [],
            "body": "", "statusCheckRollup": []}
    rule = {"type": "required_status_checks", "parameters": {"strict_required_status_checks_policy": True,
                                                             "required_status_checks": [{"context": "script-tests"}]}}
    answers = {"repos/o/r": '{"allow_rebase_merge": true}',
               "repos/o/r/branches/main/protection": '{"url": "x", "required_linear_history": {"enabled": true}}',
               "repos/o/r/rules/branches/main?per_page=100": json.dumps(rule) + "\n",
               f"query={pr_state.THREADS_QUERY}": "",
               f"query={pr_state.ISSUES_QUERY}": "[]"}

    def answer(args, check=True):
        if args[0] == "git":
            return real(args, check)
        if args[1:3] == ["pr", "view"]:
            return json.dumps({field: pull[field] for field in args[args.index("--json") + 1].split(",")})
        called = [arg.replace("repos/O/r", "repos/o/r") for arg in args]  # The case of a name does not matter to GitHub.
        known = [text for call, text in answers.items() if call in called]
        if not known:
            sys.exit(f"FAILED: the script made a call that the test does not know: {' '.join(args)}")
        return known[0]

    real, seen = pr_state.run, []

    def attempt(gh_repo="o/r"):
        """Runs the script. Returns its exit code, what it says about the missing commits, and its line with the rules."""
        pr_state.run, printed = answer, io.StringIO()
        with contextlib.redirect_stdout(printed):
            code = pr_state.main([repo, "7", "--gh-repo", gh_repo])
        pr_state.run = real
        lines = seen[:] = printed.getvalue().splitlines()
        return (code, [line for line in lines if line.startswith(("the head ", "could not count "))],
                [line for line in lines if line.startswith("rules of ")])

    code, lacking, rules = attempt()
    expect("the script succeeds", code, 0)
    expect("it fetches the base, and prints how many commits of it the head lacks", lacking,
           ["the head lacks 2 commits of main, so its push run did not build the merge"])
    expect("it prints the rules of the branch protection and of the rule sets", rules,
           ["rules of main: 0 approvals, conversation resolution not required, linear history required, "
            "required checks: script-tests, up-to-date branch required"])

    head, fork = pull["headRefOid"], git(repo, "merge-base", "main", "work")
    fetched = [f"fetched {head[:9]} as refs/pr/7; base for reviews and checks: {fork[:9]} (origin/main)",
               "local work is the pull request head"]
    expect("it names the commit that it fetched", [line for line in seen if line.startswith(("fetched ", "local "))], fetched)
    with open(os.path.join(repo, "new.txt"), "w", encoding="utf-8") as stream:
        stream.write("new")
    git(repo, "add", "new.txt")
    changed = git(repo, "write-tree")
    git(repo, "rm", "-q", "-f", "new.txt")
    squashed = git(repo, "commit-tree", "-p", fork, "-m", "fix: Squashed", f"{head}^{{tree}}")
    other = git(repo, "commit-tree", "-p", fork, "-m", "fix: Other", changed)
    new = git(repo, "commit-tree", "-p", head, "-m", "fix: New", changed)
    unknown = "rewritten or new here and not pushed, or from before a rewrite that someone pushed from elsewhere"
    lacking = "differs from the head: 1 of its commits are not in the head ({}); a review of the head does not cover them"
    for case, local, before, pushed, line in (
            ("is behind the head", git(repo, "rev-parse", f"{head}~1"), [], [], "is behind the head, which has all of its commits"),
            ("is behind the head, and was at it before", git(repo, "rev-parse", f"{head}~1"), [head], [],
             "is behind the head, as someone moved it back here"),
            ("has a commit that nobody pushed", new, [], [],
             lacking.format("new, not pushed")),
            ("has a commit that someone took out elsewhere", new, [], [new],
             lacking.format("pushed before: someone took them out elsewhere, or GitHub lags")),
            ("has another tree, and someone rewrote it here", other, [head], [], lacking.format("rewritten here, not pushed")),
            ("has another tree, and someone pushed a rewrite of it", other, [], [other],
             lacking.format("old: someone pushed a rewrite of them")),
            ("has another tree, and nothing says which one is newer", other, [], [], lacking.format(unknown)),
            ("has the tree of the head in a commit that nobody pushed", squashed, [head], [],
             "has the same tree as the head, in other commits (rewritten here, not pushed)"),
            ("has the tree of the head in a commit from before a rewrite", squashed, [], [squashed],
             "has the same tree as the head, in other commits (old: someone pushed a rewrite of them)"),
            ("has the tree of the head in another commit", squashed, [], [],
             f"has the same tree as the head, in other commits ({unknown})")):
        for ref, commits in (("refs/heads/work", [*before, local]), ("refs/remotes/origin/work", pushed)):
            git(repo, "update-ref", "-d", ref)  # removes the reflog too
            for sha in commits:
                git(repo, "update-ref", ref, sha)
        attempt()
        expect(f"it says that the local branch {case}", [text for text in seen if text.startswith("local ")],
               [f"local work ({local[:9]}) {line}"])
    git(repo, "update-ref", "-d", "refs/remotes/origin/work")
    git(repo, "update-ref", "refs/heads/work", head)
    pull.update(headRefName="main", isCrossRepository=True)
    attempt()
    expect("the branch main of a fork is not the local main", [line for line in seen if line.startswith("local ")], [])
    pull.update(headRefName="work", isCrossRepository=False)
    git(origin, "update-ref", "refs/pull/7/head", "main")
    git(repo, "update-ref", "refs/pr/7", git(repo, "commit-tree", "-p", fork, "-m", "fix: Before a squash", f"{fork}^{{tree}}"))
    code, lacking, _ = attempt()
    expect("it takes the head that GitHub named, also when refs/pull/7/head is at another commit, and refs/pr/7 at an older one",
           (code, lacking, [line for line in seen if line.startswith(("fetched ", "local "))], git(repo, "rev-parse", "refs/pr/7")),
           (0, ["the head lacks 2 commits of main, so its push run did not build the merge"], fetched, head))
    read_origin = pr_state.origin_repository
    for origin_name, counted in (("them/R", OTHER % "them/R"), ("O/fork", OTHER % "O/fork"), ("o/R", "the head lacks 2 commits of main, so its push run did not build the merge")):
        pr_state.origin_repository = lambda _, name=origin_name: name
        code, lacking, _ = attempt("O/r")
        expect(f"it does not count with the base of a fork, with the origin {origin_name}", (code, lacking), (0, [counted]))
    pr_state.origin_repository = read_origin
    pull["headRefOid"] = "1" * 40
    attempt()
    expect("it says when it could not fetch the head", [line for line in seen if line.startswith(("fetched ", "could not fetch "))],
           ["could not fetch 111111111, the head of the pull request"])
    pull["headRefOid"] = head

    git(repo, "update-ref", "refs/remotes/origin/main", "main~2")
    git(repo, "config", "remote.origin.fetch", "+refs/heads/work:refs/remotes/origin/work")
    code, lacking, _ = attempt()
    expect("it updates the base also in a clone that tracks only another branch", (code, lacking),
           (0, ["the head lacks 2 commits of main, so its push run did not build the merge"]))

    git(origin, "update-ref", "refs/heads/main", git(repo, "rev-parse", "main~1"))
    code, lacking, _ = attempt()
    expect("it takes a base whose history someone rewrote", (code, lacking),
           (0, ["the head lacks 1 commit of main, so its push run did not build the merge"]))

    git(origin, "update-ref", "-d", "refs/heads/main")
    code, lacking, _ = attempt()
    expect("when it cannot fetch the base, it does not count with the old copy of it", (code, lacking),
           (0, [UNCOUNTED]))

    git(repo, "push", "-q", "origin", "main:refs/heads/next#1")
    pull["baseRefName"] = "next#1"
    for path in ("repos/o/r/branches/main/protection", "repos/o/r/rules/branches/main?per_page=100"):
        answers[path.replace("main", "next%231")] = answers.pop(path)
    code, lacking, rules = attempt()
    expect("a # in the name of the base does not cut off the URLs", (code, lacking, rules),
           (0, ["the head lacks 2 commits of next#1, so its push run did not build the merge"],
            ["rules of next#1: 0 approvals, conversation resolution not required, linear history required, "
             "required checks: script-tests, up-to-date branch required"]))


def main(work):
    check_rules()
    repo = os.path.join(work, "repo")
    os.makedirs(repo)
    git(repo, "init", "-q", "-b", "main")
    for key, value in (("user.name", "Jeff Jensen"), ("user.email", "jeff@example.org"), ("commit.gpgsign", "false")):
        git(repo, "config", key, value)
    fork = commit(repo, "feat: Start")
    git(repo, "update-ref", "refs/pr/1", fork)
    git(repo, "switch", "-q", "-c", "work")
    git(repo, "update-ref", "refs/pr/2", commit(repo, "fix: Change the branch"))

    git(repo, "update-ref", "refs/remotes/origin/main", fork)
    expect("a head with commits of its own lacks nothing of an unchanged base",
           pr_state.behind(repo, "refs/pr/2", "origin/main"), 0)

    git(repo, "switch", "-q", "main")
    commit(repo, "fix: Change the base")
    git(repo, "update-ref", "refs/remotes/origin/main", commit(repo, "fix: Change the base again"))
    expect("a head at the fork point lacks both new commits of the base",
           pr_state.behind(repo, "refs/pr/1", "origin/main"), 2)
    expect("the commits of the head itself do not count", pr_state.behind(repo, "refs/pr/2", "origin/main"), 2)

    expect("a base that the checkout lacks stops nothing", pr_state.behind(repo, "refs/pr/1", "origin/gone"), None)
    for lacking, line in ((None, UNCOUNTED), (0, "the head has every commit of main"),
                          (1, "the head lacks 1 commit of main, so its push run did not build the merge"),
                          (2, "the head lacks 2 commits of main, so its push run did not build the merge")):
        expect(f"the line for {lacking}", pr_state.behind_line(lacking, "main"), line)

    check_main(work, repo)
    print("every case behaves")


if __name__ == "__main__":
    if len(sys.argv) != 2 or os.path.isdir(sys.argv[1]) and os.listdir(sys.argv[1]):
        sys.exit(__doc__)
    main(os.path.abspath(sys.argv[1]))
