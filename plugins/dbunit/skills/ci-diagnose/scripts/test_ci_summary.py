"""Checks the runs ci_summary.py picks and what it says of them, on canned runs and a throwaway repository.

usage: test_ci_summary.py <empty work dir>

Prints "every case behaves" and exits 0, or names the failing case and exits 1. The runs are canned, and
a bare repository takes the place of GitHub, so it needs no GitHub access.
"""
import contextlib
import io
import json
import os
import subprocess
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import ci_summary  # noqa: E402

os.environ["GIT_CONFIG_GLOBAL"] = os.devnull  # no global Git setting, such as a hook or a signing key, reaches the test


def git(repo, *args):
    done = subprocess.run(["git", *args], cwd=repo, capture_output=True, text=True, encoding="utf-8")
    if done.returncode:
        sys.exit(f"git {' '.join(args)} failed: {done.stderr}")
    return done.stdout.strip()


def commit(repo, *names):
    for name in names:
        path = os.path.join(repo, name)
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "a", encoding="utf-8", newline="\n") as stream:
            stream.write("line\n")
    git(repo, "add", "-A")
    git(repo, "commit", "-q", "-m", "docs: Change " + names[0])
    return git(repo, "rev-parse", "HEAD")


def run_of(number, sha, event="push", conclusion="success", workflow="build-any-branch.yml"):
    return {"id": number, "path": f".github/workflows/{workflow}", "head_sha": sha, "head_branch": "work", "event": event, "conclusion": conclusion,
            "status": "completed" if conclusion else "in_progress",
            "created_at": f"2026-12-16T00:00:{number:02}Z", "html_url": ""}


def expect(name, actual, wanted):
    if actual != wanted:
        print(f"FAILED: {name}\n  expected {wanted}\n  but was  {actual}")
        sys.exit(1)


def find(repo, runs, sha):
    """Returns the ids of the runs picked for a pull request with this head, and the note."""

    def lines(path, _):
        key, value = path.split("?")[1].split("&")[0].split("=")
        field = {"head_sha": "head_sha", "branch": "head_branch"}[key]
        return [run for run in runs if run[field] == value]

    ci_summary.gh_json_lines = lines
    ci_summary.gh = lambda *args: json.dumps({"headRefOid": sha, "headRefName": "work"})
    picked, note = ci_summary.find_runs({"gh_repo": "o/r", "workflow": "w.yml", "pr": "1"}, repo)
    return [run["id"] for run in picked], note or ""


def stop_of(function, *args):
    """Returns the message with which the function stops the script, or None when it does not."""
    try:
        function(*args)
    except SystemExit as stop:
        return str(stop)
    return None


def find_branch(repo, runs, head, error=None):
    """Returns the ids of the runs picked for the branch alone, and the note. An error is the answer in place of a head."""

    def gh(*_):
        if error:
            raise RuntimeError(error)
        return head + "\n"

    find(repo, runs, head)
    ci_summary.gh = gh
    picked, note = ci_summary.find_runs({"gh_repo": "o/r", "workflow": "w.yml", "branch": "work"}, repo)
    return [run["id"] for run in picked], note or ""


def find_sha(repo, runs, sha, answers, error="gh: Server Error (HTTP 502)"):
    """Returns the reasons of the note for a commit of the branch that the caller names. GitHub has the answers, and else the error."""

    def gh(*args):
        if args[1] not in answers:
            raise RuntimeError(error)
        return answers[args[1]] + "\n"

    find(repo, runs, "")
    ci_summary.gh = gh
    return ci_summary.find_runs({"gh_repo": "o/r", "workflow": "w.yml", "sha": sha, "branch": "work"}, repo)[1].split(" Showing")[0]


def find_head(repo, runs):
    """Returns the note for the commit and the branch of the checkout, which the script takes without a commit, a branch, or a pull request.
    GitHub does not have the commit."""

    def gh(*_):
        raise RuntimeError("gh: No commit found for SHA: x (HTTP 422)")

    find(repo, runs, "")
    ci_summary.gh = gh
    return ci_summary.find_runs({"gh_repo": "o/r", "workflow": "w.yml"}, repo)[1]


def summarise(repo, work, run, job="compile-and-unit-test", conclusion="success"):
    """Returns what the script prints for one run, named by its id, with one job."""
    ci_summary.gh = lambda *args: json.dumps(run)
    ci_summary.gh_json_lines = lambda *args: [{"id": 1, "name": job, "status": "completed", "conclusion": conclusion}]
    printed = io.StringIO()
    with contextlib.redirect_stdout(printed):
        ci_summary.main([repo, "--run", str(run["id"]), "--gh-repo", "o/r", "--out", os.path.join(work, "logs")])
    return printed.getvalue()


def main(work):
    repo, github = os.path.join(work, "repo"), os.path.join(work, "github.git")
    os.makedirs(repo)
    git(repo, "init", "-q", "-b", "main")
    git(repo, "config", f"url.{github}.insteadOf", "https://github.com/o/r.git")
    git(repo, "remote", "add", "origin", "https://github.com/dbunit/dbunit-extension.git")
    for key, value in (("user.name", "Jeff Jensen"), ("user.email", "jeff@example.org"),
                       ("core.autocrlf", "false"), ("commit.gpgsign", "false")):
        git(repo, "config", key, value)
    with open(os.path.join(repo, "database-profiles.txt"), "w", encoding="utf-8", newline="\n") as stream:
        stream.write("h2-1-4\n")
    workflows = os.path.join(repo, ".github", "workflows")
    os.makedirs(workflows)

    def workflow(name, text):
        with open(os.path.join(workflows, name), "w", encoding="utf-8", newline="\n") as stream:
            stream.write(text)

    workflow("build-any-branch.yml", "on:\n  pull_request:\n    paths-ignore:\n      - 'x'\n  push:\n    # Branches only.\n    branches: ['**']\n"
                                     "    paths-ignore:\n      - 'src/site/**'\n      # Docs\n      - \"**/*.adoc\"\n\n      - '**/*.md'\n\npermissions: {}\n")
    code = commit(repo, "src/main/java/A.java")
    docs = commit(repo, "src/site/site.xml", "README.md", "docs/designs/a.adoc")
    more = commit(repo, "src/main/java/B.java", "README.md")
    git(work, "clone", "-q", "--bare", repo, github)

    skipped = run_of(2, code, "pull_request", "skipped")
    expect("the push run stands for the skipped pull request run",
           find(repo, [run_of(1, code), skipped], code), ([1], ""))
    expect("a push run in progress counts",
           find(repo, [run_of(1, code, conclusion=None), skipped], code), ([1], ""))
    expect("the pull request run of a fork counts",
           find(repo, [run_of(1, code, "pull_request", "failure")], code), ([1], ""))

    ids, note = find(repo, [run_of(1, code), run_of(3, docs, "pull_request", "skipped")], docs)
    expect("a head that changes only docs takes the run of the commit before", ids, [1])
    expect("its note says that the run tested the same code", "Only files that the workflow ignores differ" in note, True)
    expect("its note names what the workflow ignores", "that change only some files (src/site/**, **/*.adoc, **/*.md), another filter" in note, True)

    ids, note = find(repo, [run_of(1, code), run_of(3, more, "pull_request", "skipped")], more)
    expect("a head that changes code takes the newest run there is", ids, [1])
    expect("its note names the code that the run did not test",
           "1 file that the workflow does not ignore at both commits differs" in note and "src/main/java/B.java" in note, True)
    workflow("build-any-branch.yml", "on:\n  push:\n    paths-ignore: ['src/**', '.github/**']\n")
    expect("a workflow that only the checkout has does not change the note", find(repo, [run_of(1, code)], more)[1], note)
    wider = commit(repo, "src/main/java/B.java")
    git(repo, "reset", "-q", "--hard", more)
    for case, ran, sha, ignored in (("more", more, wider, "src/**, .github/**"), ("fewer", wider, more, "src/site/**, **/*.adoc, **/*.md")):
        note = find(repo, [run_of(1, ran)], sha)[1]
        expect(f"a commit whose workflow ignores {case} files than that of the run is not tested when only one of the two ignores what differs",
               f"so the run did not test {sha[:9]}." in note, True)
        expect(f"the note names what the workflow of the commit ignores, {case} files than that of the run", f"only some files ({ignored})" in note, True)

    expect("a branch whose head has a run needs no note", find_branch(repo, [run_of(1, code)], code), ([1], ""))
    ids, note = find_branch(repo, [run_of(1, code)], docs)
    expect("a branch whose head changes only docs takes the run of the commit before", ids, [1])
    expect("and says so, as for a pull request", "Only files that the workflow ignores differ" in note, True)
    expect("it does not call a commit that GitHub named not pushed", "not pushed" in note, False)
    note = find_head(repo, [dict(run_of(1, code), head_branch="main")])
    expect("the newest commit of the checkout can lack a push", ": GitHub does not have the commit, so it is not pushed. " in note, True)

    note = find(repo, [run_of(1, code, workflow="lint-workflows.yml")], docs)[1]
    expect("for another workflow, the note only names the two commits", note,
           f"No run of w.yml for {docs[:9]}. Showing the newest run of work, for {code[:9]}. Compare the two commits: the run did not check what changed between them.")
    note = find(repo, [run_of(1, more)], docs)[1]
    expect("a commit before the one with the run can have come with the same push",
           "another filter of it left the push out, or a newer commit came with the same push, which starts a run only for its newest commit. " in note, True)

    filters = "the workflow ignores pushes that change only some files (src/site/**, **/*.adoc, **/*.md), another filter of it left the push out, "
    skips = "its message has {}, so GitHub starts no run for a push of it. "
    together = "a newer commit came with the same push, which starts a run only for its newest commit."
    late = filters + "the run did not start yet, or " + together
    unknown, absent = "gh: No commit found for SHA: x (HTTP 422)", "e" * 40

    elsewhere = os.path.join(work, "elsewhere")
    git(work, "clone", "-q", github, elsewhere)
    git(elsewhere, "config", "core.autocrlf", "false")
    as_bot = ("-c", "user.name=github-actions[bot]", "-c", "user.email=bot@example.org", "-c", "commit.gpgsign=false")
    git(elsewhere, "reset", "-q", "--hard", code)

    def push(message, tip="HEAD"):
        """Pushes a commit from elsewhere, so that only GitHub has it."""
        git(elsewhere, "reset", "-q", "--hard", tip)
        with open(os.path.join(elsewhere, "README.md"), "a", encoding="utf-8", newline="\n") as stream:
            stream.write(message + "\n")
        git(elsewhere, "add", "-A")
        git(elsewhere, *as_bot, "commit", "-q", "-m", message)
        sha = git(elsewhere, "rev-parse", "HEAD")
        git(elsewhere, "push", "-q", "origin", f"{sha}:refs/heads/{sha}")
        return sha

    older, newer = push("docs: Change a word"), push("docs: Change another word")
    rewritten, skipping = push("docs: Change both words", code), push("docs: Record an update [skip ci]")
    expect("the checkout lacks the commits from elsewhere",
           [sha for sha in (older, newer, rewritten, skipping) if subprocess.run(["git", "-C", repo, "cat-file", "-e", sha], capture_output=True).returncode == 0], [])
    bot = "another workflow pushed it with a token that starts no run, "
    for case, sha, ran, newest, reason in (
            ("in the history of that of the run", older, newer, newer, filters + bot + "or " + together),
            ("after that of the run", newer, older, rewritten, filters + bot + "the run did not start yet, or " + together),
            ("from before a rewrite of the branch", newer, rewritten, rewritten, filters + bot + "the run did not start yet, or " + together),
            ("that is the newest of the branch", rewritten, newer, rewritten, filters + bot + "or the run did not start yet."),
            ("whose message skips the run", skipping, newer, skipping, skips.format("[skip ci]").strip())):
        answers = {f"repos/o/r/commits/{sha}": sha, "repos/o/r/commits/heads/work": newest}
        expect(f"the note gives the reasons that fit a commit that only GitHub has, {case}",
               find_sha(repo, [run_of(1, ran)], sha, answers), f"No run for {sha[:9]}: {reason}")
        expect(f"it fetched both commits, so it can compare them, for a commit {case}",
               ci_summary.coverage(repo, ran, sha, "build-any-branch.yml").startswith("Only files that the workflow ignores differ"), True)
    expect("a commit that GitHub does not have is not pushed", find_sha(repo, [run_of(1, code)], docs, {}, unknown),
           f"No run for {docs[:9]}: GitHub does not have the commit, so it is not pushed.")
    expect("when GitHub does not answer, the script stops", stop_of(find_sha, repo, [run_of(1, code)], docs, {}),
           f"could not read {docs} of o/r: gh: Server Error (HTTP 502)")
    blob = git(repo, "rev-parse", f"{docs}:README.md")
    names = subprocess.run(["git", "-C", repo, "mktree", "-z"], input=b"100644 blob " + blob.encode() + b"\tGr\xf6\xdfe.java\0", capture_output=True).stdout.decode().strip()
    latin = git(repo, "commit-tree", names, "-m", "feat: Add a name that is not UTF-8")
    expect("a name that is not UTF-8 does not stop the script", "the run did not test" in ci_summary.coverage(repo, docs, latin, "build-any-branch.yml"), True)
    said = stop_of(ci_summary.coverage, repo, absent, docs, "build-any-branch.yml") or ""
    expect("two commits that Git cannot compare do not count as the same code", said.startswith(f"could not compare {absent[:9]} with {docs[:9]}: "), True)
    said = stop_of(find, repo, [run_of(1, absent)], docs) or ""
    expect("so it does when it cannot fetch the commit of the run", said.startswith(f"could not fetch {absent} and {docs} of o/r: "), True)

    def by_short_name(name):
        """Returns the ids of the runs picked for the first seven characters of a commit, and the note, or what the script says when it stops."""

        def gh(*args):
            if args[1] != f"repos/o/r/commits/{absent[:7]}":
                raise RuntimeError(unknown)
            return absent + "\n"

        find(repo, [run_of(1, absent), run_of(2, docs), run_of(3, code)], "")
        ci_summary.gh = gh
        try:
            picked, note = ci_summary.find_runs({"gh_repo": "o/r", "workflow": "w.yml", "sha": name[:7], "branch": "work"}, repo)
        except SystemExit as stop:
            return str(stop)
        return [run["id"] for run in picked], note

    expect("the short name of a commit that only GitHub has finds its run, not the newest of the branch", by_short_name(absent), ([1], None))
    expect("so does that of a commit of the checkout", by_short_name(docs), ([2], None))
    expect("a short name that neither the checkout nor GitHub has stops the script", by_short_name("0" * 40),
           "could not find the commit 0000000 in the checkout or on GitHub")
    before = git(repo, "commit-tree", f"{docs}^{{tree}}", "-p", code, "-m", "docs: Say it in another way")
    for case, sha, ran in (("from before a rewrite", before, more), ("after that of the run", docs, code)):
        for has, answers, error, reason in (("has", {f"repos/o/r/commits/{sha}": sha, "repos/o/r/commits/heads/work": absent}, "", late),
                                            ("does not have", {}, unknown, "GitHub does not have the commit, so it is not pushed.")):
            expect(f"the note gives the reasons that fit a commit of the checkout, {case}, that GitHub {has}",
                   find_sha(repo, [run_of(1, ran)], sha, answers, error), f"No run for {sha[:9]}: {reason}")
    for case, author, message, reason in (
            ("with [skip ci] in its message", "github-actions[bot]", "docs: Record an update [skip ci]", skips.format("[skip ci]")),
            *((f"with {word}, which skips the run too", "Jeff Jensen", f"{word} docs: Record an update", skips.format(word))
              for word in ("[ci skip]", "[no ci]", "[skip actions]", "[actions skip]")),
            ("with the trailer that skips the run", "Jeff Jensen", "docs: Record an update\n\n\nskip-checks: true", skips.format("skip-checks: true")),
            ("with the trailer without a space", "Jeff Jensen", "docs: Record an update\n\n\nskip-checks:true", skips.format("skip-checks:true")),
            ("that only speaks of the trailer", "Jeff Jensen", "docs: Say what this does:\n\nskip-checks: true\n\nIt skips the run.", filters + "or the run did not start yet. "),
            ("whose last line ends like the trailer", "Jeff Jensen", "docs: Explain skip-checks: true", filters + "or the run did not start yet. "),
            ("that a workflow pushed", "github-actions[bot]", "docs: Record an update", filters + "another workflow pushed it with a token that starts no run, or the run did not start yet. "),
            ("of Dependabot, whose pushes start a run", "dependabot[bot]", "docs: Record an update", filters + "or the run did not start yet. ")):
        sha = git(repo, "-c", f"user.name={author}", "commit-tree", f"{more}^{{tree}}", "-p", more, "-m", message)
        expect(f"the note gives the reasons that fit a commit {case}", find(repo, [run_of(1, code)], sha)[1].split("Showing")[0], f"No run for {sha[:9]}: {reason}")
    gone = find_branch(repo, [run_of(1, code)], None, "gh: No commit found for SHA: heads/work (HTTP 422)")
    expect("a branch that the repository does not have shows its newest run, and says so", gone,
           ([1], f"o/r has no branch work: someone deleted it, or a fork has it. Showing the newest run of work, for {code[:9]}."))
    expect("a branch whose newest commit the script could not read is not called gone",
           stop_of(find_branch, repo, [run_of(1, code)], None, "gh: Server Error (HTTP 502)"), "could not read heads/work of o/r: gh: Server Error (HTTP 502)")

    asked = []
    ci_summary.gh = lambda *args: asked.append(args[1]) or code + "\n"
    ci_summary.gh_json_lines = lambda path, _: asked.append(path) or []
    ci_summary.find_runs({"gh_repo": "o/r", "workflow": "w.yml", "branch": "fix/a#b"}, repo)
    expect("a # in the name of a branch does not cut off the URL", [path for path in asked if "head_sha" not in path],
           ["repos/o/r/commits/heads/fix/a%23b", "repos/o/r/actions/workflows/w.yml/runs?branch=fix/a%23b&per_page=20"])

    ids, note = find(repo, [run_of(1, code, "workflow_dispatch", workflow="check-site.yml")], docs)
    expect("another workflow falls back to the newest run of the branch too", ids, [1])
    expect("its note does not say that a change of only docs needs no new run", "tested the same code" in note, False)
    expect("its note names both commits", code[:9] in note and docs[:9] in note, True)

    expect("a skipped run alone is no run", find(repo, [skipped], code)[0], [])

    printed = summarise(repo, work, skipped)
    expect("a skipped run named by its id misses no profile", "MISSING" in printed, False)
    expect("it points to the push run", f"--sha {code[:9]}" in printed, True)
    printed = summarise(repo, work, run_of(3, docs, "pull_request", "skipped"))
    expect("it names the branch too, which finds the run before a last push of only docs",
           f"--sha {docs[:9]} --branch work" in printed, True)
    expect("a run that lacks a profile's job is told", "MISSING" in summarise(repo, work, run_of(1, code)), True)
    expect("also when only GitHub has the commit of the run, which has the list of the profiles",
           "MISSING" in summarise(repo, work, run_of(1, push("docs: Change a last word"))), True)
    printed = summarise(repo, work, run_of(1, code, "pull_request", "action_required"))
    expect("a run that waits for an approval ran no job", "NOT RUN" in printed and "approves" in printed, True)
    expect("and misses no profile", "MISSING" in printed, False)
    printed = summarise(repo, work, run_of(1, code, workflow="lint-workflows.yml"), "actionlint")
    expect("a run of another workflow misses no profile", "MISSING" in printed, False)
    expect("a run of the build with the ref in its path is still one of the build",
           ci_summary.is_build({"path": ".github/workflows/build-any-branch.yml@refs/heads/main"}, repo), True)
    every = "build-any-branch-with-all-dbs.yml"
    os.remove(os.path.join(workflows, "build-any-branch.yml"))
    for case, present in (("no build workflow", ()), ("two build workflows", ("build-any-branch.yml", every))):
        for name in present:
            workflow(name, f"on:\n  push:\n    paths-ignore: ['{name}/**']\n")
        expect(f"with {case} in the checkout, the start of the name says which run is one of the build",
               [ci_summary.is_build(run_of(1, code, workflow=name), repo) for name in (every, "lint-workflows.yml")], [True, False])
        expect(f"with {case} in the checkout, a run that lacks a profile's job is told", "MISSING" in summarise(repo, work, run_of(1, code, workflow=every)), True)
    _, note = find(repo, [run_of(1, code, workflow=f"{every}@refs/heads/main")], commit(repo, "README.md"))
    expect("the note names what the workflow of the run ignores", (f"{every}/**" in note, "build-any-branch.yml/**" in note), (True, False))
    os.remove(os.path.join(workflows, every))
    printed = summarise(repo, work, run_of(1, code, conclusion="failure"), "ITs", "skipped")
    expect("ITs skipped with the job they need miss no profile", "MISSING" in printed, False)
    expect("but the summary says that they did not run", "NOT RUN" in printed, True)

    workflow("ci.yml", "on:\n  push:\n    branches: [main]\n  pull_request:\n    paths-ignore: [a]\n")
    os.makedirs(os.path.join(repo, ".claude"))
    with open(os.path.join(repo, ".claude", "repository.json"), "w", encoding="utf-8") as stream:
        stream.write('{"workflow": "ci.yml"}')
    expect("the build is the workflow that the setting names",
           [ci_summary.is_build(run_of(1, code, workflow=name), repo) for name in ("ci.yml", "build-any-branch.yml")], [True, False])
    built = commit(repo, "README.md")
    newer = commit(repo, "README.md", "src/site/site.xml", "docs/designs/a.adoc")
    ids, note = find(repo, [run_of(1, built, workflow="ci.yml")], newer)
    expect("a workflow that ignores nothing gives no such reason",
           f"No run for {newer[:9]}: a filter of the workflow left the push out or the run did not start yet. " in note, True)
    expect("and every file that differs counts", "3 files that the workflow does not ignore at both commits differ" in note, True)
    workflow("ci.yml", "on:\n  push:\n    paths-ignore: ['docs/*', \"**/README.md\", a.txt]\n")
    ignored = ci_summary.ignored_paths(repo, "ci.yml", commit(repo, "README.md"))
    expect("the script reads a list on one line too", ignored, ["docs/*", "**/README.md", "a.txt"])
    for case, text in (("a comment at the start of a line", "on:\n  push:\n# Docs\n    paths-ignore:\n# Site\n      - 'docs/*'\n      - 'a#b.txt' # Text\n"),
                       ("a comment after the key", "on:\n  push: # All\n    paths-ignore: # Docs\n      - 'docs/*'\n      - 'a#b.txt'\n"),
                       ("an anchor", "on:\n  push:\n    paths-ignore: &docs\n      - 'docs/*'\n      - 'a#b.txt'\n  pull_request:\n    paths-ignore: *docs\n"),
                       ("a list in brackets on more lines", "on:\n  push:\n    paths-ignore: [\n      'docs/*',\n      'a#b.txt'\n    ]\n"),
                       ("line ends of Windows", "on:\r\n  push:\r\n    paths-ignore:\r\n      - 'docs/*'\r\n      - 'a#b.txt'\r\n"),
                       ("a last line that does not end", "jobs: {}\non:\n  push:\n    paths-ignore:\n      - 'docs/*'\n      - 'a#b.txt'")):
        workflow("forms.yml", text)
        expect(f"the script reads a list with {case} too", ci_summary.ignored_paths(repo, "forms.yml", commit(repo, "README.md")), ["docs/*", "a#b.txt"])
    job = "jobs:\n  push:\n    steps:\n      - run: |\n          cat > other.yml <<EOF\n          paths-ignore:\n            - lib\n          EOF\n"
    for case, text, wanted in (("a job named push is not the push event", "on: [push]\n" + job, []),
                               ("nor is one above the events", job + "on:\n  push:\n    paths-ignore: ['docs/*']\n", ["docs/*"]),
                               ("the key of the events can have quotes", "'on':\n  push:\n    paths-ignore: ['docs/*']\n" + job, ["docs/*"]),
                               ("the quotes can be double ones", '"on":\n  push:\n    paths-ignore: [\'docs/*\']\n' + job, ["docs/*"]),
                               ("a bracket in quotes does not end a list", "on:\n  push:\n    paths-ignore: ['docs/*', 'src/[ab]/*', \"[c]/*\", d]\n",
                                ["docs/*", "src/[ab]/*", "[c]/*", "d"]),
                               ("nor does the other quote end a pattern", "on:\n  push:\n    paths-ignore: [\"**/*'*/**\", '*\"*/**']\n", ["**/*'*/**", '*"*/**']),
                               ("nor in a list of lines", "on:\n  push:\n    paths-ignore:\n      - \"**/*'*/**\"\n", ["**/*'*/**"]),
                               ("two apostrophes in single quotes are one", "on:\n  push:\n    paths-ignore: ['*''s/**']\n", ["*'s/**"]),
                               ("a pattern on a line of its own needs no quotes for a comma, a bracket, or a quote",
                                "on:\n  push:\n    paths-ignore:\n      - docs/a,b/**\n      - src/[ab]/*\n      - lib/*'s/**\n",
                                ["docs/a,b/**", "src/[ab]/*", "lib/*'s/**"]),
                               ("a list with a pattern that the script cannot read whole gives None", "on:\n  push:\n    paths-ignore:\n      - docs/** a/b\n      - lib\n", None),
                               ("so does one with a second dash", "on:\n  push:\n    paths-ignore:\n      - docs/** - b\n", None),
                               ("so does one with an escape", "on:\n  push:\n    paths-ignore:\n      - lib\n      - \"docs\\/*\"\n", None),
                               ("so does one with a pattern that goes on in the next line", "on:\n  push:\n    paths-ignore:\n      - docs/**\n        a\n", None),
                               ("so does one whose next line has a dash", "on:\n  push:\n    paths-ignore:\n      - docs/**\n        - a\n", None),
                               ("so does one with a sign of YAML before a pattern", "on:\n  push:\n    paths-ignore:\n      - lib\n      - !docs/a\n", None),
                               ("so does one in brackets", "on:\n  push:\n    paths-ignore: [docs/a b/**, lib]\n", None),
                               ("so does one with a # right after a comma", "on:\n  push:\n    paths-ignore: [\n      docs/**,#lib/**, src/**\n    ]\n", None),
                               ("so does one with a dash on a line of its own", "on:\n  push:\n    paths-ignore:\n    - 'docs/**'\n    -\n      '!docs/a.py'\n", None),
                               ("a comma can end a list", "on:\n  push:\n    paths-ignore: ['docs/*',]\n", ["docs/*"]),
                               ("a list can have the indent of its key", "on:\n  push:\n    paths-ignore:\n    - 'docs/*'\n    branches: [main]\n", ["docs/*"]),
                               ("an input named push is not the push event", "on:\n  workflow_dispatch:\n    inputs:\n      push:\n        paths-ignore: [lib]\n  push:\n    paths-ignore: ['docs/*']\n", ["docs/*"]),
                               ("nor is a text the filter", "on:\n  push:\n    a: |\n      paths-ignore:\n        - lib\n    paths-ignore: ['docs/*']\n", ["docs/*"]),
                               ("a key can have a space before its colon", "on :\n  push :\n    paths-ignore : ['docs/*']\n", ["docs/*"]),
                               ("a filter of events in braces gives None", "on: {push: {paths-ignore: ['docs/*']}}\n", None),
                               ("one of a push in braces gives None", "on:\n  push: {paths-ignore: ['docs/*']}\n", None),
                               ("a push that is an alias gives None", "on:\n  pull_request: &all\n    paths-ignore: ['docs/*']\n  push: *all\n", None),
                               ("so does a filter after an anchor", "on:\n  push:\n    &docs paths-ignore: ['docs/*']\n", None),
                               ("braces without a filter ignore nothing", "on: {push: {branches: [main]}}\n", []),
                               ("a filter of only pull requests is none for pushes", "on:\n  push:\n  pull_request:\n    paths-ignore: [lib]\n", []),
                               ("nor is it one without a push event", "on:\n  pull_request:\n    paths-ignore: [lib]\n", [])):
        workflow("events.yml", text)
        expect(case, ci_summary.ignored_paths(repo, "events.yml", commit(repo, "README.md")), wanted)
    expect("a workflow that the commit does not have ignores nothing known", ci_summary.ignored_paths(repo, "gone.yml", "HEAD"), [])
    expect("a pattern matches as on GitHub",
           [path for path in ("docs/a.md", "docs/b/a.md", "README.md", "x/README.md", "xREADME.md", "a.txt", "b/a.txt", "axtxt")
            if any(ci_summary.matches(pattern, path) for pattern in ignored)], ["docs/a.md", "README.md", "x/README.md", "a.txt"])
    expect("a wildcard that the script does not know is no plain text",
           [pattern for pattern, path in (("*.jsx?", "page.jsx?"), ("v1+/*", "v1+/a.py"), ("src/[ab]/*", "src/[ab]/a.py"))
            if ci_summary.matches(pattern, path)], [])
    expect("a pattern with ! takes a file back out, wherever it is in the list",
           [ci_summary.is_ignored(patterns, "docs/a.py") for patterns in (
               ["docs/**"], ["docs/**", "!docs/*.py"], ["!docs/*.py", "docs/**"], ["docs/**", "!docs/*.py", "docs/a.*"], ["docs/**", "!*.py"], ["!docs/b.py"])],
           [True, False, False, False, True, False])
    expect("a pattern that the script cannot judge leaves open what it can change",
           [ci_summary.is_ignored(patterns, "docs/a.py") for patterns in (
               ["docs/**", "!lib/[ab]/*"], ["docs/**", r"!lib/\*b/*"], ["docs/[ab]*"], ["docs/[ab]*", "docs/**"], ["docs/[ab]*", "!docs/*.py"], None)],
           [None, None, None, True, False, None])
    workflow("build-any-branch.yml", "on:\n  push:\n    paths-ignore: ['**', '!src/**']\n")
    built = commit(repo, "src/main/java/B.java")
    for name, tested in (("README.md", True), ("src/main/java/B.java", False)):
        head = commit(repo, name)
        expect(f"a run did not test a file that the workflow takes back out, with a change of {name}",
               "so the run tested the same code" in ci_summary.coverage(repo, built, head, "build-any-branch.yml"), tested)
        built = head

    def noted(ran, newest, *names):
        """Returns what the note says of two commits, by the paths-ignore that the workflow has at each, when these files differ between them."""
        workflow("build-any-branch.yml", f"on:\n  push:\n    paths-ignore: {ran}\n")
        built = commit(repo, "README.md")
        workflow("build-any-branch.yml", f"on:\n  push:\n    paths-ignore: {newest}\n")
        return ci_summary.coverage(repo, built, commit(repo, *names), "build-any-branch.yml")

    plain, unread, unsure = "['docs/**']", "docs/**", "['docs/[a-z]*']"
    for case, listed in (("the filter", unread), ("a pattern", unsure)):
        said = noted(listed, listed, "docs/a.md")
        expect(f"the note says when the script could not read {case}",
               "could not read every pattern in the paths-ignore of build-any-branch.yml" in said and "docs/a.md" in said, True)
    same = git(repo, "commit-tree", "HEAD^{tree}", "-p", "HEAD", "-m", "docs: Say it in another way")
    expect("a commit without a change needs no filter", "so the run tested the same code" in ci_summary.coverage(repo, "HEAD", same, "build-any-branch.yml"), True)
    for ran, newest in ((plain, unread), (unread, plain)):
        expect(f"a file that one of the two filters does not ignore is enough: {ran} and {newest}",
               "so the run did not test" in noted(ran, newest, "src/main/java/B.java"), True)
    for ran, newest in (("['**']", unread), (unread, "['**']")):
        expect(f"a file that only one of the two filters surely ignores is not tested for sure: {ran} and {newest}",
               "could not read every pattern" in noted(ran, newest, "docs/a.md"), True)
    expect("the note counts the workflow and the code, and not the file that the script cannot judge",
           noted(plain, unread, "docs/a.md", "src/main/java/B.java").startswith("2 files that the workflow does not ignore"), True)
    workflow("build-any-branch.yml", "on:\n  push:\n    paths-ignore: [\"**/*'*/**\"]\n")
    built = commit(repo, "README.md")
    expect("a run did not test a file that only a part of a pattern covers",
           "so the run tested the same code" in ci_summary.coverage(repo, built, commit(repo, "src/main/java/B.java"), "build-any-branch.yml"), False)

    extension = "Unresolveable build extension: Plugin org.example:plugin:1.0 or one of its dependencies could not be resolved:"
    causes, _, evidence = ci_summary.classify(
        ["[ERROR] " + extension, "\tFailed to read artifact descriptor for org.example:plugin:jar:1.0"])
    expect("a refused build extension is a failed download", [cause for cause, _ in causes], ["maven-download"])
    expect("its evidence names the artifact", evidence,
           ["Failed to read artifact descriptor for org.example:plugin:jar:1.0"])
    causes, _, _ = ci_summary.classify(
        ["[ERROR] " + extension, "\tCould not find artifact org.example:plugin:jar:1.0 in central"])
    expect("a build extension that does not exist is none", causes, [])

    for status in ("status code: 429, reason phrase: Too Many Requests (429)", "status code: 503, reason phrase: Service Unavailable (503)",
                   "HTTP Status: 429", "HTTP Status: 503"):
        causes, _, _ = ci_summary.classify(
            [f"[WARNING] Could not transfer metadata org.example:plugin/maven-metadata.xml from/to central (https://repo.maven.apache.org/maven2): {status}"])
        expect(f"metadata refused with '{status}' is a failed download", [cause for cause, _ in causes], ["maven-download"])
    causes, _, _ = ci_summary.classify(
        ["[WARNING] GET request to https://repo.maven.apache.org/maven2/a.pom failed (attempt 1 of 11) due to status 429. Retrying in 5000 ms (due to retryInterval 5000 ms multiplied by execution count 1)...",
         "[ERROR] org.dbunit.FooTest.testBar_whenBaz_fails -- Time elapsed: 0.012 s <<< FAILURE!"])
    expect("a download that a retry brought is no cause", [cause for cause, _ in causes], ["test-failure"])
    causes, _, _ = ci_summary.classify(
        ["[WARNING] GET request to https://repo.maven.apache.org/maven2/a.pom failed (attempt 1 of 11) due to java.net.SocketException: Connection reset by peer. Retrying immediately...",
         "[ERROR] org.dbunit.FooTest.testBar_whenBaz_fails -- Time elapsed: 0.012 s <<< FAILURE!"])
    expect("a download that a retry brought after a connection reset is no cause", [cause for cause, _ in causes], ["test-failure"])
    for reset in ("Connection reset", "Connection reset by peer"):
        causes, _, _ = ci_summary.classify(
            [f"[WARNING] Could not transfer metadata org.example:plugin/maven-metadata.xml from/to central (https://repo.maven.apache.org/maven2): {reset}"])
        expect(f"metadata that Maven gave up on after '{reset}' is a failed download", [cause for cause, _ in causes], ["maven-download"])
    causes, _, _ = ci_summary.classify(
        ["[ERROR] org.dbunit.FooIT.testBar_whenBaz_fails -- Time elapsed: 0.012 s <<< ERROR!",
         "org.postgresql.util.PSQLException: An I/O error occurred while sending to the backend.",
         "Caused by: java.net.SocketException: Connection reset by peer"])
    expect("a database connection that was reset is no failed download", [cause for cause, _ in causes], ["test-failure"])

    refused = "Could not transfer artifact org.example:parent:pom:1.0 from/to central (https://repo.maven.apache.org/maven2): HTTP Status: 429"
    unresolved = ("Non-resolvable parent POM for org.example:child:1.0: The following artifacts could not be resolved: "
                  f"org.example:parent:pom:1.0 (absent): {refused} and 'parent.relativePath' points at no local POM @ line 1, column 94")
    _, _, evidence = ci_summary.classify([f"[FATAL] {unresolved}", f"[ERROR]     {unresolved} -> [Help 2]"])
    expect("the evidence names a refused parent POM once", evidence, [refused])
    unresolved = ("Non-resolvable import POM: The following artifacts could not be resolved: "
                  f"org.example:parent:pom:1.0 (absent): {refused} @ line 1, column 216")
    _, _, evidence = ci_summary.classify([f"[ERROR] {unresolved}", f"[ERROR]     {unresolved} -> [Help 2]"])
    expect("the evidence names a refused BOM once", evidence, [refused])
    metadata = refused.replace("artifact org.example:parent:pom:1.0", "metadata org.example:plugin/maven-metadata.xml")
    _, _, evidence = ci_summary.classify([f"[WARNING] {metadata}"])
    expect("the evidence names a refused metadata file", evidence, [metadata])
    missing = "Could not find artifact org.example:plugin:jar:1.0 in central (https://repo.maven.apache.org/maven2)"
    causes, _, evidence = ci_summary.classify([f"[ERROR] \t{missing}", f"\t{missing}"])
    expect("an artifact that Maven Central did not find has no cause", causes, [])
    expect("but the evidence names it once", evidence, [missing])

    causes, _, evidence = ci_summary.classify(
        ["wget: Failed to fetch https://repo.maven.apache.org/maven2/org/apache/maven/apache-maven/3.9.16/apache-maven-3.9.16-bin.zip"])
    expect("a wrapper that cannot load Maven is a failed download", [cause for cause, _ in causes], ["maven-wrapper"])
    expect("its evidence names the file", len(evidence), 1)
    causes, _, evidence = ci_summary.classify(
        ["[ERROR] An error occurred while transferring artifact canonical: binary,org.eclipse.platform_root,4.32.0 from repository https://download.eclipse.org/releases/2024-06:",
         "[ERROR]       SHA-512 hash is not as expected. Expected: 89fa and found 811d",
         "[ERROR] Could not mirror artifact binary,org.eclipse.platform_root,4.32.0 into the local Maven repository.See log output for details."])
    expect("a damaged bundle is a failed download", [cause for cause, _ in causes], ["p2-download"])
    expect("its evidence names the bundle", len(evidence), 2)
    for refusal in ("failed to fetch oauth token: unexpected status from POST request to https://auth.docker.io/token: 429 Too Many Requests",
                    "authentication required - incorrect username or password"):
        causes, _, evidence = ci_summary.classify([f"[ERROR] DOCKER> I/O Error [Unable to pull 'postgres:16.3' : {{\"message\":\"{refusal}\"}}]"])
        expect(f"an image that Docker Hub refused is no Maven download: {refusal}", [cause for cause, _ in causes], ["registry-timeout"])
        expect(f"its evidence names the image: {refusal}", ["'postgres:16.3'" in line for line in evidence], [True])
    answer = 'Error response from daemon: failed to resolve reference "icr.io/db2_community/db2:11.5.9.0": dial tcp 169.62.37.246:443: i/o timeout'
    attempt = "Pulling icr.io/db2_community/db2:11.5.9.0 failed on attempt 1."
    causes, _, evidence = ci_summary.classify([answer, attempt, "##[error]Process completed with exit code 1."])
    expect("a DB2 image that the workflow could not pull names the registry", [cause for cause, _ in causes], ["registry-timeout"])
    expect("its evidence is the answer of the registry and the last attempt", evidence, [answer, attempt])
    _, _, evidence = ci_summary.classify(["unexpected EOF", attempt, "##[error]Process completed with exit code 1."])
    expect("the evidence has an answer that the daemon did not give", evidence, ["unexpected EOF", attempt])
    causes, _, evidence = ci_summary.classify(
        ['Error response from daemon: Get "https://icr.io/v2/": context deadline exceeded', attempt,
         "Status: Downloaded newer image for icr.io/db2_community/db2:11.5.9.0",
         "[ERROR] org.dbunit.FooIT.testBar_whenBaz_fails -- Time elapsed: 0.012 s <<< FAILURE!"])
    expect("a DB2 image that a retry pulled is no cause", [cause for cause, _ in causes], ["test-failure"])
    expect("and the answer before the retry is no evidence", evidence, [])
    causes, _, _ = ci_summary.classify(
        ["[ERROR] Failed to execute goal org.apache.maven.plugins:maven-pmd-plugin:3.28.0:check (pmd-check) on project core: PMD 7.17.0 has found 64 violations."])
    expect("PMD findings are named", [cause for cause, _ in causes], ["pmd"])
    failed = "org.dbunit.eclipse.dataset.ui.EditorTest.testLoad_whenEmpty_shows"
    _, tests, _ = ci_summary.classify([f"{failed} -- Time elapsed: 0.012 s <<< FAILURE!"])
    expect("a test that Tycho ran is named", tests, [failed])
    failed = "io.github.databaseaudits.audit.CatalogAuditsIT.testAudit_whenNoKey_reports"
    causes, tests, evidence = ci_summary.classify(
        ["[ERROR] Tests run: 3, Failures: 1, Errors: 0, Skipped: 0, Time elapsed: 0.5 s <<< FAILURE! -- in io.github.databaseaudits.audit.CatalogAuditsIT",
         f"[ERROR] {failed} -- Time elapsed: 0.012 s <<< FAILURE!"])
    expect("a failed test of another product is a test failure", [cause for cause, _ in causes], ["test-failure"])
    expect("the list names it, and not the summary of its class", tests, [failed])
    expect("the evidence does not repeat it", [line for line in evidence if failed in line], [])
    failed = ["p.ReaderTest.testRead_whenTwoValues_fails(String, int)[1]", "p.ReaderTest.testRead_whenOneValue_fails(String)[1]",
              "p.ReaderTest.testRead_whenOneValue_fails(String)[2]", "p.ReaderTest.testRead_whenPlain_fails"]
    _, tests, evidence = ci_summary.classify([f"[ERROR] {name} -- Time elapsed: 0.005 s <<< FAILURE!" for name in failed])
    expect("the list names each failure of a parameterized test, with its parameter types and its number", tests, failed)
    expect("the evidence repeats none of them", evidence, [])

    ci_summary.gh = lambda *args: json.dumps(run_of(1, code, conclusion="failure"))
    ci_summary.gh_json_lines = lambda path, _: ["The job was not acquired by Runner of type hosted even after multiple attempts"] \
        if "annotations" in path else [{"id": 1, "name": "build", "status": "completed", "conclusion": "cancelled"}]
    printed = io.StringIO()
    with contextlib.redirect_stdout(printed):
        ci_summary.main([repo, "--run", "1", "--gh-repo", "o/r", "--out", os.path.join(work, "logs")])
    expect("a job that no machine took is not a cancelled one", "cause: runner" in printed.getvalue(), True)

    print("every case behaves")


if __name__ == "__main__":
    if len(sys.argv) != 2 or os.path.isdir(sys.argv[1]) and os.listdir(sys.argv[1]):
        sys.exit(__doc__)
    main(os.path.abspath(sys.argv[1]))
