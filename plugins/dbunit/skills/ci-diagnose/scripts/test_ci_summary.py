"""Checks the runs ci_summary.py picks and what it says of them, on canned runs and a throwaway repository.

usage: test_ci_summary.py <empty work dir>

Prints "every case behaves" and exits 0, or names the failing case and exits 1. The runs are
canned, so it needs no GitHub access.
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


def summarise(repo, work, run, job="compile-and-unit-test", conclusion="success"):
    """Returns what the script prints for one run, named by its id, with one job."""
    ci_summary.gh = lambda *args: json.dumps(run)
    ci_summary.gh_json_lines = lambda *args: [{"id": 1, "name": job, "status": "completed", "conclusion": conclusion}]
    printed = io.StringIO()
    with contextlib.redirect_stdout(printed):
        ci_summary.main([repo, "--run", str(run["id"]), "--out", os.path.join(work, "logs")])
    return printed.getvalue()


def main(work):
    repo = os.path.join(work, "repo")
    os.makedirs(repo)
    git(repo, "init", "-q", "-b", "main")
    git(repo, "remote", "add", "origin", "https://github.com/dbunit/dbunit-extension.git")
    for key, value in (("user.name", "Jeff Jensen"), ("user.email", "jeff@example.org"),
                       ("core.autocrlf", "false"), ("commit.gpgsign", "false")):
        git(repo, "config", key, value)
    with open(os.path.join(repo, "database-profiles.txt"), "w", encoding="utf-8", newline="\n") as stream:
        stream.write("h2-1-4\n")
    code = commit(repo, "src/main/java/A.java")
    docs = commit(repo, "src/site/site.xml", "README.md", "docs/designs/a.adoc")
    more = commit(repo, "src/main/java/B.java", "README.md")

    skipped = run_of(2, code, "pull_request", "skipped")
    expect("the push run stands for the skipped pull request run",
           find(repo, [run_of(1, code), skipped], code), ([1], ""))
    expect("a push run in progress counts",
           find(repo, [run_of(1, code, conclusion=None), skipped], code), ([1], ""))
    expect("the pull request run of a fork counts",
           find(repo, [run_of(1, code, "pull_request", "failure")], code), ([1], ""))

    ids, note = find(repo, [run_of(1, code), run_of(3, docs, "pull_request", "skipped")], docs)
    expect("a head that changes only docs takes the run of the commit before", ids, [1])
    expect("its note says that the run tested the same code", "Only docs differ" in note, True)

    ids, note = find(repo, [run_of(1, code), run_of(3, more, "pull_request", "skipped")], more)
    expect("a head that changes code takes the newest run there is", ids, [1])
    expect("its note names the code that the run did not test",
           "1 other file differs" in note and "src/main/java/B.java" in note, True)

    expect("a branch whose head has a run needs no note", find_branch(repo, [run_of(1, code)], code), ([1], ""))
    ids, note = find_branch(repo, [run_of(1, code)], docs)
    expect("a branch whose head changes only docs takes the run of the commit before", ids, [1])
    expect("and says so, as for a pull request", "Only docs differ" in note, True)
    gone = find_branch(repo, [run_of(1, code)], None, "gh: No commit found for SHA: heads/work (HTTP 422)")
    expect("a branch that the repository does not have shows its newest run, and says so", gone,
           ([1], f"o/r has no branch work: someone deleted it, or a fork has it. Showing the newest run of work, for {code[:9]}."))
    unread = find_branch(repo, [run_of(1, code)], None, "gh: Server Error (HTTP 502)")
    expect("a branch whose newest commit the script could not read is not called gone", unread,
           ([1], "Could not read the newest commit of work on GitHub, so newer commits can lack a run. "
                 f"Showing the newest run of work, for {code[:9]}."))

    asked = []
    ci_summary.gh = lambda *args: asked.append(args[1]) or code + "\n"
    ci_summary.gh_json_lines = lambda path, _: asked.append(path) or []
    ci_summary.find_runs({"gh_repo": "o/r", "workflow": "w.yml", "branch": "fix/a#b"}, repo)
    expect("a # in the name of a branch does not cut off the URL", [path for path in asked if "head_sha" not in path],
           ["repos/o/r/commits/heads/fix/a%23b", "repos/o/r/actions/workflows/w.yml/runs?branch=fix/a%23b&per_page=20"])

    _, note = find(repo, [run_of(1, "0" * 40)], docs)
    expect("the note says when a commit is not in the checkout", "lacks one of the two commits" in note, True)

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
    printed = summarise(repo, work, run_of(1, code, "pull_request", "action_required"))
    expect("a run that waits for an approval ran no job", "NOT RUN" in printed and "approves" in printed, True)
    expect("and misses no profile", "MISSING" in printed, False)
    printed = summarise(repo, work, run_of(1, code, workflow="lint-workflows.yml"), "actionlint")
    expect("a run of another workflow misses no profile", "MISSING" in printed, False)
    expect("a run of the build with the ref in its path is still one of the build",
           ci_summary.is_build({"path": ".github/workflows/build-any-branch.yml@refs/heads/main"}), True)
    printed = summarise(repo, work, run_of(1, code, conclusion="failure"), "ITs", "skipped")
    expect("ITs skipped with the job they need miss no profile", "MISSING" in printed, False)
    expect("but the summary says that they did not run", "NOT RUN" in printed, True)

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
        ci_summary.main([repo, "--run", "1", "--out", os.path.join(work, "logs")])
    expect("a job that no machine took is not a cancelled one", "cause: runner" in printed.getvalue(), True)

    print("every case behaves")


if __name__ == "__main__":
    if len(sys.argv) != 2 or os.path.isdir(sys.argv[1]) and os.listdir(sys.argv[1]):
        sys.exit(__doc__)
    main(os.path.abspath(sys.argv[1]))
