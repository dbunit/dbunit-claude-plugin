"""Summarises a run of the repository's build workflow and classifies each failed job.

usage: ci_summary.py <repo dir> [--run <id> | --pr <n> | --sha <sha> [--branch <name>] | --branch <name>]
                     [--out <dir>] [--gh-repo <owner>/<name>] [--workflow <file name>]

The settings of the checkout name the repository and the workflow. Without them, the repository is
the origin remote, and the workflow is the one build-any-branch*.yml file. --gh-repo and --workflow name others.

Without a selector it takes the runs of the checkout's HEAD commit, and for a branch those of its
newest commit on GitHub. It leaves out skipped runs: in some repositories, the workflow skips the
pull request run of a branch of the repository, as the push run built the branch. When the commit
has no other run, as when the workflow ignores pushes that change only docs, it falls back to the
newest run of the branch and says whether that run tested the same code, by the paths-ignore patterns
that the workflow has at both commits. For a workflow other than the build, it only names the two commits.

It prints one line per job, the cause of each failed job with the failing tests and the evidence
lines, and the Oracle license high water mark, which shows a connection leak in the ITs even on a
green run, or that the log has none. The logs of the failed jobs and the Oracle jobs are saved
under --out (default: a ci-logs folder in the system temp folder), without color codes or
timestamps. Read-only: it never re-runs or cancels anything.
"""
import json
import os
import re
import subprocess
import sys
import tempfile
from urllib.parse import quote

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..", "..", "scripts"))
from dbunit_repository import build_workflow, github_repo  # noqa: E402

ANSI = re.compile(r"\x1b\[[0-9;]*[A-Za-z]")
STAMP = re.compile(r"^\d{4}-\d\d-\d\dT[\d:.]+Z ?")
HWM_HEALTHY = 25
HWM_LEAK = 40
# What GitHub reads in the message of a commit to start no run for a push or a pull request.
SKIPS_RUNS = re.compile(r"\[(?:skip ci|ci skip|no ci|skip actions|actions skip)\]|(?m:^)skip-checks: ?true(?=\s*\Z)")

# (cause, regex, what it means and what to do). The first matching cause wins; the rest are
# listed as also seen.
SIGNATURES = [
    ("connection-leak", r"ORA-12516|ORA-12519|ORA-00020",
     "Oracle refused connections: an IT leaks JDBC connections, not an infrastructure flake. "
     "Find the IT that does not close a connection; see the high water mark."),
    ("registry-timeout", r"Unable to pull '[^']+'|Pulling \S+ failed on attempt \d+\.\n##\[error\]",
     "The image registry timed out (icr.io for DB2) or refused the pull (Docker Hub). Infrastructure: re-run "
     "the job; when it repeats, read the registry's answer in the saved log."),
    ("maven-wrapper", r"Could not find or load main class org\.apache\.maven\.wrapper\.MavenWrapperMain|"
                      r"ClassNotFoundException: org\.apache\.maven\.wrapper\.MavenWrapperMain|"
                      r"Failed to fetch \S+/apache-maven-\S+",
     "The Maven wrapper's jar or Maven itself did not download, so ./mvnw could not start. Infrastructure: "
     "re-run the job. The jar-free wrapper script (distributionType=only-script) has no jar."),
    ("maven-download", r"(?:status code|HTTP Status): (?:429|503)|Could not transfer artifact|"
                       r"Failed to read artifact descriptor|Could not transfer metadata .*Connection reset",
     "A Maven Central download failed. Infrastructure: re-run; if it repeats, check the cache "
     "steps of the workflow."),
    ("p2-download", r"Could not mirror artifact|An error occurred while transferring artifact",
     "The Eclipse download site did not deliver a bundle, or delivered a damaged one. Infrastructure: "
     "re-run the job."),
    ("compile", r"COMPILATION ERROR|Compilation failure",
     "The code does not compile. Reproduce with ./mvnw clean test-compile."),
    ("checkstyle", r"maven-checkstyle-plugin.*([Vv]iolation|[Ff]ailed)|You have [1-9]\d* Checkstyle violation",
     "Checkstyle violations. Reproduce with ./mvnw checkstyle:check."),
    ("pmd", r"maven-pmd-plugin.*PMD \S+ has found \d+ violation",
     "PMD violations. Reproduce with ./mvnw verify -DskipTests."),
    ("javadoc", r"maven-javadoc-plugin.*(error|failed)|javadoc: error",
     "Javadoc errors. Reproduce with ./mvnw javadoc:javadoc."),
    ("test-failure", r"<<< (FAILURE|ERROR)!|There are test failures",
     "Tests failed. Reproduce the failing class locally on the job's profile."),
    ("container-start", r"DOCKER> Error occurred during container startup|"
                        r"Wait timeout|Timeout after \d+ ms while waiting",
     "The database container did not start or did not get ready. Re-run once; if it repeats, "
     "read the container log in the job log."),
    ("runner", r"The runner has received a shutdown signal|lost communication with the server|"
               r"No space left on device",
     "The runner failed. Infrastructure: re-run."),
]


def gh(*args):
    out = subprocess.run(["gh", *args], capture_output=True)
    if out.returncode != 0:
        raise RuntimeError(out.stderr.decode("utf-8", "replace").strip())
    return out.stdout.decode("utf-8", "replace")


def gh_json_lines(path, jq):
    text = gh("api", "--paginate", path, "--jq", jq)
    return [json.loads(line) for line in text.splitlines() if line.strip()]


def git(repo, *args):
    return subprocess.run(["git", "-C", repo, *args], capture_output=True).stdout.decode("utf-8", "replace").strip()


def without_skipped(runs):
    return [r for r in runs if r["conclusion"] != "skipped"]


def below(text, key):
    """Returns what a block of YAML has for one of its keys, from the rest of the line of the key on, or "" without it.
    The keys of a block have the indent of its first line, so a key or a text further in is not one of them."""
    first = re.search(r"(?m)^( *)\S", text)
    found = first and re.search(rf"""(?m)^{first[1]}(?:{key}|'{key}'|"{key}")[ \t]*:(?:[ \t]+&\S+)?((?:[ \t][^\n]*)?\n(?:(?:{first[1]}(?: +\S|-(?!\S)|\])[^\n]*|[ \t]*)\n)*)""", text)
    return found[1] if found else ""


def ignored_paths(repo, workflow, sha):
    """Returns the paths-ignore patterns for pushes that a workflow has at a commit: a push that changes only such files
    starts no run. For a commit that the checkout lacks, they are those of its HEAD. It gives None when the script
    cannot read all of them, as a part of a pattern can cover more files than the pattern does."""
    commit = git(repo, "rev-parse", "--verify", "-q", sha + "^{commit}") or "HEAD"
    text = re.sub(r"\r\n?", "\n", git(repo, "show", f"{commit}:.github/workflows/{workflow}")) + "\n"
    text = re.sub(r"(?m)(?:^|(?<=[ \t]))#.*$", "", text)  # without the comments
    events = below(text, "on")
    push = below(events, "push")
    listed = below(push, "paths-ignore")
    if not listed:  # below() finds no key in braces, behind an alias, or after an anchor
        part = push or (events if events.lstrip().startswith("{") else "")
        return None if "paths-ignore" in part or part.lstrip().startswith("*") else []
    quoted = r"""\"[^"\\\n]*"|'(?:[^'\n]|'')*'"""
    start = r"""[^\s'"\[\]{},&*!|>%@`#]"""  # of a pattern without quotes: no sign that YAML itself uses there
    lines = [line.rstrip() for line in listed.split("\n") if line.strip()]
    if lines and lines[0].lstrip().startswith("- "):
        items = [re.fullmatch(rf"""( *)- +({quoted}|{start}\S*)""", line) for line in lines]
        found = [item[2] for item in items] if all(items) and len({item[1] for item in items}) == 1 else None
    else:  # in brackets, where a comma or a bracket ends a pattern without quotes
        one = rf"""(?:{quoted}|{start}[^\s'",\[\]]*)"""
        found = re.findall(one, listed) if re.fullmatch(rf"\[\s*(?:{one}\s*(?:,\s*|(?=\])))*\]", listed.strip()) else None
    return found and [text[1:-1].replace("''", "'") if text[0] == "'" else text[1:-1] if text[0] == '"' else text for text in found]


UNKNOWN = re.compile(r"[?+\[\\]")  # the wildcards ?, +, and [], and the escape \, of a filter pattern, which matches() does not know


def is_ignored(patterns, path):
    """Says whether a paths-ignore pattern of a workflow covers a path, and no pattern with a ! takes the file back out.
    It is None when that depends on a pattern that the script cannot judge, or when the script could not read the patterns.
    The order of the patterns does not count, as GitHub documents it only for paths.
    """
    if patterns is None:
        return None
    covers = {matches(pattern, path) for pattern in patterns if not pattern.startswith("!")}
    back = {matches(pattern[1:], path) for pattern in patterns if pattern.startswith("!")}
    if True in back or not covers - {False}:
        return False
    return True if True in covers and None not in back else None


def matches(pattern, path):
    """Says whether a filter pattern of GitHub Actions matches a path: ** is any text, and * any text without a slash.
    It is None for a pattern with one of the wildcards ?, +, and [], or with an escape.
    """
    if UNKNOWN.search(pattern):
        return None
    parts = {"**/": "(?:.*/)?", "**": ".*", "*": "[^/]*"}
    return re.fullmatch("".join(parts.get(part, re.escape(part)) for part in re.split(r"(\*\*/|\*\*|\*)", pattern)), path) is not None


def coverage(repo, run_sha, sha, workflow):
    """Returns a sentence that says whether the run of one commit tested the code of another. A file that differs does not
    matter only when the workflow ignores it at both commits, so a commit cannot excuse its own changes."""
    diff = subprocess.run(["git", "-C", repo, "diff", "--name-only", "--no-renames", "-z", run_sha, sha],
                          capture_output=True)
    if diff.returncode != 0:
        return ("The local checkout lacks one of the two commits: when GitHub has it, fetch it, and compare their "
                "trees before trusting the run.")
    filters = [ignored_paths(repo, workflow, commit) for commit in (run_sha, sha)]
    verdicts = {p: [is_ignored(ignored, p) for ignored in filters] for p in diff.stdout.decode("utf-8", "replace").split("\0") if p}
    code = [p for p, verdict in verdicts.items() if False in verdict]
    unsure = [p for p, verdict in verdicts.items() if None in verdict]
    if not code and not unsure:
        return "Only files that the workflow ignores differ between the two, so the run tested the same code."
    if not code:
        return (f"The script could not read every pattern in the paths-ignore of {workflow}: compare it with what differs between the two, "
                f"such as {unsure[0]}, before trusting the run.")
    files = "1 file that the workflow does not ignore at both commits differs" if len(code) == 1 else \
        f"{len(code)} files that the workflow does not ignore at both commits differ"
    return f"{files} between the two, such as {code[0]}, so the run did not test {sha[:9]}."


def github_message(gh_repo, sha):
    """Returns the author and the message of a commit on GitHub, "" when GitHub does not have the commit, or None when GitHub did not say."""
    try:
        return gh("api", f"repos/{gh_repo}/commits/{sha}", "--jq", '.commit.author.name + "\n" + .commit.message').strip()
    except RuntimeError as error:
        return "" if "No commit found" in str(error) else None


def github_compare(gh_repo, sha, run_sha):
    """Returns what the commit of a run is to another commit on GitHub, as the checkout can lack them: "ahead", "behind", or "diverged".
    It is "" when GitHub did not compare them."""
    try:
        return gh("api", f"repos/{gh_repo}/compare/{sha}...{run_sha}", "--jq", ".status").strip()
    except RuntimeError:
        return ""


def no_run_reason(gh_repo, repo, sha, run_sha, ignored, newest):
    """Returns why the build can lack a run for the commit: the one reason that its message or GitHub gives, or all that are possible.
    newest says that it is the newest commit of the branch on GitHub, so none came after it in its push."""
    local = git(repo, "log", "-1", "--format=%an%n%B", sha)
    remote = local if newest and local else github_message(gh_repo, sha)
    author, _, message = (local or remote or "").partition("\n")
    skips = SKIPS_RUNS.search(message)
    if skips:
        return f"its message has {skips.group()}, so GitHub starts no run for a push of it"
    reasons = [f"the workflow ignores pushes that change only some files ({', '.join(ignored)})", "another filter of it left the push out"] \
        if ignored else ["a filter of the workflow left the push out"]
    if author == "github-actions[bot]":
        reasons.append("another workflow pushed it with a token that starts no run")
    if remote == "":
        return "GitHub does not have the commit, so it is not pushed"
    unsure = remote is None and not newest
    base = git(repo, "merge-base", sha, run_sha)  # empty when the checkout lacks one of the two
    newer = base == sha or not newest and base != run_sha and github_compare(gh_repo, sha, run_sha) == "ahead"
    if not newer:  # else the run is for a newer commit, so that of this one would be there too
        reasons += ["the run did not start yet"] + (["the commit is not pushed"] if unsure else [])
    if newer or not newest:
        reasons.append("a newer commit came with the same push, which starts a run only for its newest commit")
    return ", ".join(reasons[:-1]) + (", or " if len(reasons) > 2 else " or ") + reasons[-1] + (
        ". GitHub did not say whether it has the commit, so any of these reasons is possible" if unsure and not newer else "")


def branch_head(gh_repo, branch):
    """Returns the newest commit of the branch, "" when the repository has no such branch, or None when GitHub did not say."""
    try:
        return gh("api", f"repos/{gh_repo}/commits/heads/{quote(branch)}", "--jq", ".sha").strip()
    except RuntimeError as error:
        return "" if "No commit found" in str(error) else None


def full_sha(gh_repo, repo, name):
    """Returns the full name of a commit, as GitHub finds no run for a short one: from the checkout, or from GitHub when the checkout lacks the commit."""
    local = git(repo, "rev-parse", "--verify", "-q", name + "^{commit}")
    if local:
        return local
    try:
        return gh("api", f"repos/{gh_repo}/commits/{quote(name)}", "--jq", ".sha").strip()
    except RuntimeError as error:
        sys.exit(f"could not find the commit {name} in the checkout or on GitHub: {error}")


def is_build(run, repo):
    """Returns whether the run is one of the build: only it has a job per database profile."""
    # GitHub can add the ref to the path, as in .github/workflows/build-any-branch.yml@main.
    name, build = os.path.basename(run["path"].split("@")[0]), build_workflow(repo)
    return name == build if build else name.startswith("build-any-branch")


def find_runs(opts, repo):
    base = f"repos/{opts['gh_repo']}/actions/workflows/{opts['workflow']}/runs"
    fields = "{id, path, head_sha, head_branch, event, status, conclusion, created_at, html_url}"
    if opts.get("run"):
        run = json.loads(gh("api", f"repos/{opts['gh_repo']}/actions/runs/{opts['run']}"))
        return [run], None
    sha, branch = opts.get("sha"), opts.get("branch")
    pushed = bool(opts.get("pr"))  # when GitHub itself names the commit
    if opts.get("pr"):
        pr = json.loads(gh("pr", "view", opts["pr"], "-R", opts["gh_repo"], "--json", "headRefOid,headRefName"))
        sha, branch = pr["headRefOid"], pr["headRefName"]
    if not sha and not branch:
        sha = git(repo, "rev-parse", "HEAD")
        branch = git(repo, "rev-parse", "--abbrev-ref", "HEAD")
    if branch and not sha:
        sha = branch_head(opts["gh_repo"], branch)
        pushed = bool(sha)
    if sha and len(sha) < 40:
        sha = full_sha(opts["gh_repo"], repo, sha)
    if sha:
        runs = without_skipped(gh_json_lines(f"{base}?head_sha={sha}&per_page=100", f".workflow_runs[] | {fields}"))
        if runs:
            return runs, None
    if branch:
        runs = without_skipped(gh_json_lines(f"{base}?branch={quote(branch)}&per_page=20", f".workflow_runs[] | {fields}"))
        if runs:
            runs.sort(key=lambda r: r["created_at"], reverse=True)
            latest = [r for r in runs if r["head_sha"] == runs[0]["head_sha"]]
            newest = f"Showing the newest run of {branch}, for {latest[0]['head_sha'][:9]}. "
            lost = f"{opts['gh_repo']} has no branch {branch}: someone deleted it, or a fork has it. " if sha == "" else \
                f"Could not read the newest commit of {branch} on GitHub, so newer commits can lack a run. "
            note = lost + newest.strip()
            if sha:
                if is_build(latest[0], repo):
                    workflow = os.path.basename(latest[0]["path"].split("@")[0])
                    ignored = ignored_paths(repo, workflow, sha)
                    last = pushed or branch_head(opts["gh_repo"], branch) == sha
                    note = (f"No run for {sha[:9]}: {no_run_reason(opts['gh_repo'], repo, sha, latest[0]['head_sha'], ignored, last)}. " + newest
                            + coverage(repo, latest[0]["head_sha"], sha, workflow))
                else:
                    note = (f"No run of {opts['workflow']} for {sha[:9]}. " + newest
                            + "Compare the two commits: the run did not check what changed between them.")
            return latest, note
    return [], f"No run found for {sha or branch}."


def short_name(name):
    m = re.match(r"^(ITs \([^,)]+, [^,)]+)", name)
    return m.group(1) + ")" if m else name


def clean_log(text):
    lines = []
    for line in text.splitlines():
        line = ANSI.sub("", line)
        lines.append(STAMP.sub("", line))
    return lines


def classify(lines):
    joined = "\n".join(lines)
    causes = []
    for cause, pattern, advice in SIGNATURES:
        if re.search(pattern, joined):
            causes.append((cause, advice))
    tests = []
    for line in lines:
        m = re.match(r"^(?:\[ERROR\] )?((?:[\w$]+\.)+[\w$]+(?:\([^)]*\))?(?:\[\d+\])*)[ -]+Time elapsed.*<<< (FAILURE|ERROR)!", line)
        if m and m.group(1) not in tests:
            tests.append(m.group(1))
    evidence = []
    gave_up = re.search(r"(?m)^(.*)\n(Pulling \S+ failed on attempt \d+\.)\n##\[error\]", joined)
    if gave_up:
        # Docker's last words, which need not start with "Error response from daemon".
        evidence = [text.strip()[:220] for text in gave_up.groups()]
    for line in lines:
        if tests and re.match(r"^(?:\[ERROR\] )?(?:[\w$]+\.)+[\w$]+(?:\([^)]*\))?(?:\[\d+\])* -- Time elapsed", line):
            continue
        refused = re.search(r"Could not (?:transfer (?:artifact|metadata)|find artifact) .*?(?= and 'parent\.| @ line |$)", line)
        if refused or re.search(r"ORA-\d{5}|<<< (FAILURE|ERROR)!|Failed to execute goal|Unable to pull|"
                                r"^\s*Failed to read artifact descriptor|Could not mirror artifact|hash is not as expected|"
                                r"^wget: Failed to fetch|"
                                r"COMPILATION ERROR|\.java:\[\d+,\d+\]|^\[ERROR\] +\S+:\d+ ", line):
            text = (refused[0] if refused else line.strip())[:220]
            if text not in evidence:
                evidence.append(text)
    return causes, tests, evidence


def cancelled_cause(messages):
    """Returns the cause of a cancelled job, from the failure annotations GitHub put on it."""
    if any("not acquired by Runner" in message for message in messages):
        return "runner", "GitHub found no machine for the job. Infrastructure: re-run."
    return "cancelled", "Cancelled, usually by a newer push to the same ref."


def high_water_mark(lines):
    for line in lines:
        m = re.search(r"License high water mark = (\d+)", line)
        if m:
            return int(m.group(1))
    return None


def expected_profiles(repo, sha):
    text = git(repo, "show", f"{sha}:database-profiles.txt") if sha else ""
    if not text and os.path.exists(os.path.join(repo, "database-profiles.txt")):
        with open(os.path.join(repo, "database-profiles.txt"), encoding="utf-8") as f:
            text = f.read()
    return [p.strip() for p in text.replace("\r", "").splitlines() if p.strip()]


def main(argv):
    if not argv or argv[0].startswith("--"):
        print(__doc__)
        return 2
    repo = argv[0]
    opts = {"out": os.path.join(tempfile.gettempdir(), "ci-logs")}
    i = 1
    while i < len(argv):
        key = argv[i].lstrip("-").replace("-", "_")
        opts[key] = argv[i + 1]
        i += 2
    opts["gh_repo"] = opts.get("gh_repo") or github_repo(repo)
    opts["workflow"] = opts.get("workflow") or build_workflow(repo)
    if not opts["workflow"] and not opts.get("run"):
        sys.exit("the checkout has no single build-any-branch*.yml workflow: pass --workflow <file name>, or set workflow in .claude/repository.json")
    runs, note = find_runs(opts, repo)
    if note:
        print("NOTE: " + note)
    if not runs:
        return 1
    os.makedirs(opts["out"], exist_ok=True)
    summary = []
    for run in runs:
        print(f"\nRun {run['id']} ({run['event']}, {run['head_branch']} {run['head_sha'][:9]}): "
              f"{run['status']} {run.get('conclusion') or ''}  {run.get('html_url', '')}")
        if run["conclusion"] == "skipped":
            print(f"  It skipped every job. When it is the pull request run of a branch of this repository, "
                  f"a push run built the branch: --sha {run['head_sha'][:9]} --branch {run['head_branch']}")
            continue
        if run["conclusion"] == "action_required":
            print("  NOT RUN  every job: the run waits until someone with write access approves it on its page")
            continue
        jobs = gh_json_lines(f"repos/{opts['gh_repo']}/actions/runs/{run['id']}/jobs?per_page=100",
                             ".jobs[] | {id, name, status, conclusion}")
        jobs.sort(key=lambda j: short_name(j["name"]))
        names = " ".join(j["name"] for j in jobs)
        if any(j["name"] == "ITs" and j["conclusion"] == "skipped" for j in jobs):
            # GitHub lists a skipped matrix as one job, without its profiles.
            print("  NOT RUN  the ITs of every database profile, as the job that they need did not succeed")
        elif is_build(run, repo):
            for profile in expected_profiles(repo, run["head_sha"]):
                if profile not in names:
                    print(f"  MISSING  no job for profile {profile} of database-profiles.txt")
        run_info = {"run": run, "jobs": []}
        for job in jobs:
            state = job["conclusion"] or job["status"]
            print(f"  {state:<10} {short_name(job['name'])}")
            info = {"job": job}
            is_oracle = "oracle-" in job["name"]
            if job["conclusion"] in ("failure", "timed_out") or (is_oracle and job["status"] == "completed"):
                try:
                    raw = gh("api", "--allow-escape-sequences",
                             f"repos/{opts['gh_repo']}/actions/jobs/{job['id']}/logs")
                except RuntimeError as e:
                    print(f"             log not available: {e}")
                    run_info["jobs"].append(info)
                    continue
                lines = clean_log(raw)
                path = os.path.join(opts["out"], f"job-{job['id']}.log")
                with open(path, "w", encoding="utf-8") as f:
                    f.write("\n".join(lines))
                info["log"] = path
                hwm = high_water_mark(lines)
                if hwm is not None:
                    verdict = "healthy" if hwm <= HWM_HEALTHY else "LEAK: an IT keeps connections open" if hwm >= HWM_LEAK else "higher than usual"
                    print(f"             License high water mark = {hwm} ({verdict}; a run without a leak "
                          f"shows about 14 on Oracle 23 and 20 on Oracle 18)")
                    info["high_water_mark"] = hwm
                elif is_oracle:
                    print("             License high water mark: NOT IN THE LOG, so this run does not show whether "
                          "an IT leaks connections; compare another run")
                if job["conclusion"] in ("failure", "timed_out"):
                    causes, tests, evidence = classify(lines)
                    if job["conclusion"] == "timed_out":
                        causes.insert(0, ("timeout", "The job hit its timeout. Find the step that hung in the log."))
                    if not causes:
                        causes = [("unknown", "No known signature. Read the log.")]
                    print(f"             cause: {causes[0][0]}: {causes[0][1]}")
                    for cause, _ in causes[1:]:
                        print(f"             also seen: {cause}")
                    for test in tests[:15]:
                        print(f"             failed: {test}")
                    if len(tests) > 15:
                        print(f"             ... {len(tests) - 15} more failed tests")
                    for line in evidence[:6]:
                        print(f"             | {line}")
                    print(f"             log: {path}")
                    info.update(causes=causes, tests=tests, evidence=evidence)
            elif job["conclusion"] == "cancelled":
                messages = gh_json_lines(f"repos/{opts['gh_repo']}/check-runs/{job['id']}/annotations",
                                         '.[] | select(.annotation_level == "failure") | .message | tojson')
                info["causes"] = [cancelled_cause(messages)]
                print(f"             cause: {info['causes'][0][0]}: {info['causes'][0][1]}")
                for message in messages[:3]:
                    print(f"             | {message[:220]}")
            run_info["jobs"].append(info)
        summary.append(run_info)
    with open(os.path.join(opts["out"], "summary.json"), "w", encoding="utf-8") as f:
        json.dump(summary, f, indent=1)
    print(f"\nsummary: {os.path.join(opts['out'], 'summary.json')}")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
