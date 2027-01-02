"""Checks issue_status.py on a throwaway repository for each of two dbUnit repositories.

usage: test_issue_status.py <empty work dir>

Prints "every case behaves" and exits 0, or names the failing case and exits 1. It runs the script
with --offline, so it needs no GitHub access.
"""
import contextlib
import io
import json
import os
import subprocess
import sys

SCRIPTS = os.path.dirname(os.path.abspath(__file__))
SCRIPT = os.path.join(SCRIPTS, "issue_status.py")
sys.path.insert(0, SCRIPTS)
import issue_status  # noqa: E402

os.environ["GIT_CONFIG_GLOBAL"] = os.devnull  # no global Git setting, such as a hook or a signing key, reaches the test

CHANGES = "src/changes/changes.xml"


def run(args, cwd):
    return subprocess.run(args, cwd=cwd, capture_output=True, text=True, encoding="utf-8")


def git(repo, *args):
    done = run(["git", *args], repo)
    if done.returncode:
        sys.exit(f"git {' '.join(args)} failed: {done.stderr}")
    return done.stdout.strip()


def commit(repo, message, release=None, action=None, folder=""):
    """Commits a new file, and with a release, a changes.xml whose newest release it is."""
    name = folder + "File" + git(repo, "rev-list", "--count", "--all") + ".java"
    os.makedirs(os.path.join(repo, folder), exist_ok=True)
    with open(os.path.join(repo, name), "w", encoding="utf-8", newline="\n") as stream:
        stream.write("class File {}\n")
    if release:
        os.makedirs(os.path.join(repo, os.path.dirname(CHANGES)), exist_ok=True)
        with open(os.path.join(repo, CHANGES), "w", encoding="utf-8", newline="\n") as stream:
            entry = f'<action dev="jeffjensen" type="fix" issue="{action}">Fix.</action>' if action else ""
            old = '<release version="1.0-SNAPSHOT" date="(not released)"><action issue="9">Old.</action></release>'
            stream.write(f'<document>\n<release version="{release}" date="TBD">\n{entry}\n</release>\n{old}\n</document>\n')
    git(repo, "add", "-A")
    git(repo, "commit", "-q", "-m", message)


def collect(repo, branch, *options, since="dbunit-3.5.0", main=("--main", "main")):
    out = os.path.join(os.path.dirname(repo), "out.json")
    done = run([sys.executable, "-I", "-X", "utf8", SCRIPT, repo, out, *(("--since", since) if since else ()),
                *main, "--branch", branch, "--offline", *options], repo)
    if done.returncode:
        sys.exit(f"issue_status.py failed on {branch}: {done.stderr or done.stdout}")
    with open(out, encoding="utf-8") as stream:
        result = json.load(stream)
    return done.stdout, {entry["number"]: entry for entry in result["issues"]}


def online(work, repo, *options, **answers):
    """Runs the script with canned answers of GitHub, which has nothing but those. Returns what it printed and its result."""
    canned = {"fetch_labels": set(), "open_pull_for": None, "fetch_commit_pulls": {}, "fetch_issues": {}, "fetch_milestones": {},
              "milestone_issues": [], "fetch_link_alerts": [], "refresh": None, **answers}
    real, arguments, out = {name: getattr(issue_status, name) for name in canned}, sys.argv, os.path.join(work, "online.json")
    sys.argv = ["issue_status.py", repo, out, "--main", "main", *options]
    printed = io.StringIO()
    try:
        for name, answer in canned.items():
            setattr(issue_status, name, lambda *_, answer=answer: answer)
        with contextlib.redirect_stdout(printed):
            issue_status.main()
    finally:
        sys.argv = arguments
        for name, function in real.items():
            setattr(issue_status, name, function)
    with open(out, encoding="utf-8") as stream:
        return printed.getvalue(), json.load(stream)


def expect(name, actual, wanted):
    if actual != wanted:
        print(f"FAILED: {name}\n  expected {wanted}\n  but was  {actual}")
        sys.exit(1)


def state(issues, number):
    expected = issues[number]["expected"]
    return expected["state"], expected["milestone"]


def create(work, name):
    """Creates a repository whose origin remote has the name."""
    repo = os.path.join(work, name, "repo")
    os.makedirs(repo)
    git(repo, "init", "-q", "-b", "main")
    git(repo, "remote", "add", "origin", f"https://github.com/dbunit/{name}.git")
    for key, value in (("user.name", "Jeff Jensen"), ("user.email", "jeff@example.org"),
                       ("core.autocrlf", "false"), ("commit.gpgsign", "false"), ("tag.gpgsign", "false"), ("core.quotePath", "true")):
        git(repo, "config", key, value)
    return repo


def build(work):
    repo = create(work, "dbunit-extension")
    commit(repo, "chore: Base", "3.5.0")
    git(repo, "tag", "dbunit-3.5.0")
    git(repo, "tag", "release-2.9.0")

    git(repo, "switch", "-q", "-c", "releases/3.5.x")
    commit(repo, "fix: Released in the patch\n\nRefs: 13", "3.5.1")
    git(repo, "tag", "dbunit-3.5.1")
    git(repo, "switch", "-q", "-c", "minor-from-tag")
    commit(repo, "build: Set project version to 3.6.0-SNAPSHOT", "3.6.0-SNAPSHOT")
    commit(repo, "feat: On the minor's branch\n\nRefs: 14")
    git(repo, "switch", "-q", "releases/3.5.x")
    commit(repo, "fix: Landed on the release branch\n\nRefs: 20", "3.5.2-SNAPSHOT")

    git(repo, "switch", "-q", "main")
    commit(repo, "fix: On main\n\nRefs: 12", "3.6.0-SNAPSHOT")
    commit(repo, "feat: Only on main\n\nRefs: 15")
    git(repo, "switch", "-q", "-c", "feature")
    commit(repo, "feat: On a branch from main\n\nRefs: 10")

    git(repo, "switch", "-q", "-c", "patch-fixes", "releases/3.5.x")
    commit(repo, "fix(dataset): On a branch from the release branch\n\nRefs: 11", "3.5.2-SNAPSHOT", "11")
    commit(repo, "fix: Main's fix, carried\n\nRefs: 12")
    commit(repo, "fix: Follow up\n\nRefs: 13")
    commit(repo, "docs(site): Show the notes\n\nRefs: 16")
    commit(repo, "docs(dataset): Describe the formats\n\nRefs: 17")
    commit(repo, "build: Update a plugin\n\nRefs: 18")
    commit(repo, "feat(dataset): Read a format\n\nRefs: 19", folder="src/site/")
    return repo


def check_changelog(work):
    """Checks a repository whose settings name another changes.xml."""
    repo = create(work, "moved")
    commit(repo, "chore: Base")
    git(repo, "tag", "v1.0.0")
    git(repo, "switch", "-q", "-c", "feature")
    for folder in ("docs", ".claude"):
        os.makedirs(os.path.join(repo, folder))
    with open(os.path.join(repo, "docs", "changes.xml"), "w", encoding="utf-8", newline="\n") as stream:
        stream.write('<document>\n<release version="1.1.0-SNAPSHOT" date="TBD">\n<action type="fix" issue="4">Fix.</action>\n</release>\n</document>\n')
    commit(repo, "fix: Record it\n\nRefs: 4")
    with open(os.path.join(repo, ".claude", "repository.json"), "w", encoding="utf-8") as stream:
        json.dump({"changelog": "docs/changes.xml"}, stream)
    printed, issues = collect(repo, "feature", since="v1.0.0")
    expect("the actions come from the changes.xml that the setting names", issues[4]["changes"], ["1.1.0@feature"])
    expect("the script says nothing about a main without that file", "changelog setting" in printed, False)
    with open(os.path.join(repo, ".claude", "repository.json"), "w", encoding="utf-8") as stream:
        json.dump({"changelog": "doc/changes.xml"}, stream)
    printed, _ = collect(repo, "feature", since="v1.0.0")
    expect("without the file that the setting names, the script says so once",
           printed.count("NOTE: feature has no doc/changes.xml, which the changelog setting names"), 1)


def check_repository_without_project(work):
    """Checks a repository with modules, another tag prefix, no project, and labels only for its scopes."""
    repo = create(work, "dbunit-eclipse-plugin")
    commit(repo, "chore: Base", "1.0.0")
    git(repo, "tag", "eclipse-plugin-1.0.0")
    commit(repo, "fix(grid): Released in the patch\n\nRefs: 3", "1.0.1")
    git(repo, "tag", "eclipse-plugin-1.0.1")
    git(repo, "switch", "-q", "-c", "feature")
    grid = "bundles/org.dbunit.eclipse.dataset.ui/src/main/java/org/dbunit/eclipse/dataset/ui/grid/"
    commit(repo, "feat(grid): Drag the rows\n\nRefs: 4", folder=grid)
    commit(repo, "docs(grid): Describe the drag\n\nRefs: 5", folder="src/site/")

    _, issues = collect(repo, "feature", since="eclipse-plugin-1.0.0")
    expect("a patch tagged on main released its issue", state(issues, 3), ("CLOSED", "1.0.1"))
    expect("a branch from main ships after the newest x.y.0 tag", state(issues, 4), ("OPEN", "1.1.0"))
    ctx = {"gh_repo": "o/r", "owner": "o", "branchName": None, "branchPull": None, "commitPulls": {},
           "linkTargets": {}, "labels": None, "project": None}
    now = {"kind": "issue", "state": "OPEN", "stateReason": None, "milestone": "1.1.0", "type": "Feature",
           "assignees": ["jeffjensen"], "labels": ["area: grid", "format: flat-xml"], "branches": [],
           "pullRequests": [], "url": "u", "projectItems": []}
    expect("no project and no labels of its packages bring no problem",
           issue_status.check_issue(issues[4], now, ctx), ([], []))
    path = os.path.join(repo, ".claude", "repository.json")
    os.makedirs(os.path.dirname(path))
    with open(path, "w", encoding="utf-8") as stream:
        stream.write('{"project": "5"}')
    done = run([sys.executable, "-I", "-X", "utf8", SCRIPT, repo, os.path.join(work, "text.json"), "--main", "main", "--offline"], repo)
    expect("a project number that is text stops the script, which names the setting",
           (done.returncode, "the project setting '5' is no number" in done.stderr), (1, True))
    now["labels"] = ["format: flat-xml", "wontfix", "type: ci"]
    expect("the labels of its scopes and types are still checked", issue_status.check_labels(issues[4], now),
           (["area: grid"], ["type: ci", "wontfix"]))


def check_other_paths(work):
    """Checks a product with settings of its own: the labels of its paths, with a root package and without one."""
    repo = create(work, "core")
    commit(repo, "chore: Base", "1.0.0")
    git(repo, "tag", "v1.0.0")
    git(repo, "switch", "-q", "-c", "feature")
    commit(repo, "feat: Read a rule\n\nRefs: 4", folder="modules/a/src/main/java/io/audits/rule/")
    commit(repo, "feat: Draw a rule\n\nRefs: 5", folder="web/rule/")
    commit(repo, "feat: Read more\n\nRefs: 6", folder="modules/a/src/main/java/io/others/rule/")  # as long as io/audits/
    commit(repo, "feat: Read the size\n\nRefs: 7", folder="größe/")
    path = os.path.join(repo, ".claude", "repository.json")
    os.makedirs(os.path.dirname(path))

    def labels(**settings):
        with open(path, "w", encoding="utf-8") as stream:
            json.dump(settings, stream)
        _, issues = collect(repo, "feature", since="v1.0.0")
        return [issues[number]["labelsAllowed"] for number in (4, 5, 6, 7)]

    expect("the labels of the paths below the root package", labels(rootPackage="io.audits", pathLabels=[["rule/", "area: rule"], ["r", "area: r"]]),
           [["area: rule"], [], [], []])
    expect("the labels of the paths in the repository", labels(pathLabels=[["web/", "area: web"], ["modules/a/src/main/java/io/others/", "area: other"], ["größe/", "area: size"]]),
           [[], ["area: web"], ["area: other"], ["area: size"]])

    printed, _ = online(work, repo, "--since", "v1.0.0", "--branch", "feature", fetch_labels={"area: web", "area: size"})
    expect("the script names the labels of the settings that GitHub does not have",
           [line for line in printed.splitlines() if line.startswith("NOTE:")],
           ["NOTE: the settings name labels that dbunit/core does not have, so no issue misses them: area: other"])


def check_milestones_with_v(work):
    """Checks a product whose milestones have a v before the version, as its tags do."""
    expect("a milestone with a v is a release like one without it, and v2.6.* is an old one",
           [issue_status.released_before(title, (3, 0, 0)) for title in ("v3.1.0", "3.1.0", "v2.6.*", "v2.5.1", "v3.0.0")], [False, False, True, True, True])
    repo = create(work, "milestones")
    commit(repo, "chore: Base")
    git(repo, "tag", "v3.0.0")
    commit(repo, "fix: Released\n\nRefs: 5")
    git(repo, "tag", "v3.1.0")

    def found(milestone, reason, *titles):
        now = {"number": 5, "kind": "issue", "id": "I", "url": "u", "title": "t", "state": "CLOSED", "stateReason": reason, "milestone": milestone,
               "assignees": ["jeffjensen"], "type": "Bug", "labels": [], "branches": [], "pullRequests": [], "projectItems": []}
        _, result = online(work, repo, "--since", "v3.0.0", "--branch", "main", fetch_issues={5: now},
                           fetch_milestones={title: {"number": 1, "state": "closed"} for title in titles})
        return result["issues"][0]["problems"], result["issues"][0]["fixes"], result["milestones"]

    both = ("v3.1.0", "v3.2.0")
    expect("an issue in the milestone of its release has no problem, and the milestone is there", found("v3.1.0", "COMPLETED", *both), ([], [], []))
    expect("one that someone closed for the wrong reason has a problem", found("v3.1.0", "NOT_PLANNED", *both)[0], ["closed as NOT_PLANNED, expected COMPLETED"])
    problems, fixes, _ = found("v3.2.0", "COMPLETED", *both)
    expect("one in the wrong milestone moves to the title that the repository has", (problems, ['--milestone "v3.1.0"' in fix for fix in fixes]),
           (["milestone v3.2.0, expected v3.1.0"], [True]))
    expect("of two titles for one version, the one without a v counts", found("3.1.0", "COMPLETED", "3.1.0", "v3.1.0", "3.2.0"), ([], [], []))


def check_fetch(work):
    """Checks that the script fetches before it reads anything, unless an option says not to."""
    arguments, refresh, asked = sys.argv, issue_status.refresh, []

    def record(repo, skip):
        asked.append((repo, skip))
        sys.exit("stopped")

    issue_status.refresh = record
    try:
        for options in ([], ["--no-fetch"], ["--offline"]):
            sys.argv = ["issue_status.py", work, "out.json", *options]
            try:
                issue_status.main()
            except SystemExit as stop:
                expect("the fetch comes first", str(stop), "stopped")
    finally:
        sys.argv, issue_status.refresh = arguments, refresh
    expect("the script fetches, but not with --no-fetch or --offline", asked, [(work, False), (work, True), (work, True)])


def check_default_branch(work):
    """Checks a clone whose default branch is not main, without --main."""
    origin = create(work, "master-origin")
    git(origin, "switch", "-q", "-c", "master")
    commit(origin, "chore: Base", "1.0.0")
    git(origin, "tag", "v1.0.0")
    commit(origin, "fix: On the default branch\n\nRefs: 3")
    repo = os.path.join(work, "master", "repo")
    git(work, "clone", "-q", origin, repo)
    for key, value in (("user.name", "Jeff Jensen"), ("user.email", "jeff@example.org"), ("core.autocrlf", "false"), ("commit.gpgsign", "false")):
        git(repo, "config", key, value)
    git(repo, "remote", "set-url", "origin", "https://github.com/dbunit/master.git")
    git(repo, "switch", "-q", "-c", "feature")
    commit(repo, "feat: On a branch\n\nRefs: 4")
    _, issues = collect(repo, "feature", since="v1.0.0", main=())
    expect("without --main, an issue on the default branch master is closed, and one on a branch from it is open",
           [state(issues, number) for number in (3, 4)], [("CLOSED", "1.1.0"), ("OPEN", "1.1.0")])


def configure(repo, settings):
    """Writes the settings of a repository, without a commit."""
    path = os.path.join(repo, ".claude", "repository.json")
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w", encoding="utf-8") as stream:
        stream.write(settings)


def check_without_releases(work):
    """Checks a product whose settings say that it has no release."""
    repo = create(work, "unreleased")
    commit(repo, "chore: Base", "1.0.0-SNAPSHOT", "6")
    git(repo, "tag", "nightly")
    commit(repo, "fix: Earlier on main\n\nRefs: 4")
    commit(repo, "fix: On main\n\nRefs: 5")
    git(repo, "switch", "-q", "-c", "feature")
    commit(repo, "feat: On a branch\n\nRefs: 7")
    commit(repo, "fix: Follow up\n\nRefs: 5")

    def stops(settings):
        configure(repo, settings)
        done = run([sys.executable, "-I", "-X", "utf8", SCRIPT, repo, os.path.join(work, "stop.json"), "--main", "main", "--branch", "feature", "--offline"], repo)
        return done.returncode, done.stderr

    git(repo, "tag", "-d", "nightly")
    code, error = stops("{}")
    expect("without a release and the released setting, the script stops, and names the setting",
           (code, "no x.y.0 release tag is an ancestor of main" in error, '"released": false' in error), (1, True, True))
    git(repo, "tag", "nightly", "main")
    expect("where the released setting is false, the script goes on", stops('{"released": false}')[0], 0)

    printed, issues = collect(repo, "feature", since=None)
    expect("an issue on main is delivered, one only on the branch is open, and neither needs a milestone",
           [state(issues, number) for number in (5, 7)], [("CLOSED", None), ("OPEN", None)])
    expect("the script says where the commits are", [(issues[number]["where"], issues[number]["alsoOnBranch"]) for number in (4, 5, 7)], [("main", False), ("main", True), ("branch", False)])
    expect("the changes.xml of the coming release counts", issues[6]["changes"], ["1.0.0-SNAPSHOT@main", "1.0.0-SNAPSHOT@feature"])
    expect("the script says that it expects no milestone", printed.splitlines()[0], "no release, as the released setting is false: a commit on main is delivered, and the script expects no milestone")
    expect("the summary names no milestone", "milestone None" in printed, False)

    def now(number, state, reason, milestone, issue_type):
        return {"number": number, "kind": "issue", "id": "I", "url": "u", "title": "t", "state": state, "stateReason": reason, "milestone": milestone,
                "assignees": ["jeffjensen"], "type": issue_type, "labels": [], "branches": ["feature"], "pullRequests": [], "projectItems": []}

    def found(*answers):
        _, result = online(work, repo, "--branch", "feature", "--issue", "5", "7", fetch_issues={answer["number"]: answer for answer in answers})
        return [entry["problems"] for entry in result["issues"]], result["milestones"]

    expect("an issue without a milestone and one with any milestone have no problem",
           found(now(5, "CLOSED", "COMPLETED", None, "Bug"), now(7, "OPEN", None, "1.0.0", "Feature")), ([[], []], []))
    expect("a wrong state is a problem, also for a closed issue with a milestone",
           found(now(5, "OPEN", None, None, "Bug"), now(7, "CLOSED", "COMPLETED", "1.0.0", "Feature")),
           ([["state OPEN, expected CLOSED"], ["state CLOSED, expected OPEN"]], []))
    expect("a milestone that is no version is no earlier release",
           found(now(5, "CLOSED", "NOT_PLANNED", "Backlog", "Bug"), now(7, "OPEN", None, None, "Feature"))[0], [["closed as NOT_PLANNED, expected COMPLETED"], []])
    done = run([sys.executable, "-I", "-X", "utf8", SCRIPT, repo, os.path.join(work, "stop.json"), "--main", "main", "--since", "v1.0.0", "--offline"], repo)
    expect("--since still needs a release tag", (done.returncode, "--since v1.0.0 is not a release tag" in done.stderr), (1, True))
    printed, result = online(work, repo, "--branch", "feature", fetch_issues={5: now(5, "CLOSED", "COMPLETED", None, "Bug"), 7: now(7, "OPEN", None, None, "Feature")})
    expect("the script looks for no milestone", (result["milestones"], "2 of 4 issues match" in printed), ([], True))

    ready = create(work, "first-release")
    commit(ready, "chore: Prepare the first release", "1.0.0", "6")
    configure(ready, '{"released": false}')
    _, issues = collect(ready, "main", since=None)
    expect("the changes.xml of the first release counts without -SNAPSHOT too", {number: entry["changes"] for number, entry in issues.items()}, {6: ["1.0.0@main"]})

    parser = create(work, "first-commit")
    commit(parser, "feat: Add the parser\n\nRefs: 3", folder="src/parser/")
    configure(parser, '{"released": false, "pathLabels": [["src/parser/", "area: parser"]]}')
    _, issues = collect(parser, "main", since=None)
    expect("the files of the first commit of the repository support a label", "area: parser" in issues[3]["labelsAllowed"], True)

    trunk = create(work, "trunk")
    git(trunk, "switch", "-q", "-c", "trunk")
    commit(trunk, "chore: Base")
    configure(trunk, '{"released": false, "changelog": "doc/changes.xml"}')
    printed, _ = collect(trunk, "trunk", since=None, main=("--main", "trunk"))
    expect("the messages name the default branch, and expect no milestone", printed.splitlines()[:2],
           ["NOTE: trunk has no doc/changes.xml, which the changelog setting names, so the script knows no action of the branch",
            "no release, as the released setting is false: a commit on trunk is delivered, and the script expects no milestone"])

    git(repo, "tag", "v1.2.3", "main")
    code, error = stops('{"released": false}')
    expect("from the first release tag on, the released setting no longer counts", (code, "no x.y.0 release tag is an ancestor of main" in error), (1, True))


def main(work):
    repo = build(work)
    check_changelog(work)

    _, issues = collect(repo, "feature")
    expect("a branch from main ships in the next minor release", state(issues, 10), ("OPEN", "3.6.0"))
    expect("main alone ships in the next minor release", state(issues, 12), ("CLOSED", "3.6.0"))

    printed, issues = collect(repo, "patch-fixes")
    expect("a branch from a release branch ships in its next patch", state(issues, 11), ("OPEN", "3.5.2"))
    expect("its SNAPSHOT action is of that patch", issues[11]["changes"], ["3.5.2@patch-fixes"])
    expect("a fix of main carried to the branch ships there first", state(issues, 12), ("CLOSED", "3.5.2"))
    expect("a follow-up leaves a released issue in its release", state(issues, 13), ("CLOSED", "3.5.1"))
    expect("a fix on the release branch ships in its next patch", state(issues, 20), ("CLOSED", "3.5.2"))
    expect("an issue only on main keeps the next minor release", state(issues, 15), ("CLOSED", "3.6.0"))
    expect("a release that never came is not the next one", 9 in issues, False)
    expect("the summary names the branch's release",
           "main..patch-fixes  -> milestone 3.5.2" in printed, True)

    _, issues = collect(repo, "minor-from-tag")
    expect("a minor's branch from a patch tag ships in the minor", state(issues, 14), ("OPEN", "3.6.0"))

    printed, issues = collect(repo, "patch-fixes", "--issue", "11", "99")
    expect("--issue keeps only the issues it names", sorted(issues), [11])
    expect("--issue names an issue nothing references",
           "#99: no commit or changes.xml action in scope references it" in printed, True)

    _, issues = collect(repo, "patch-fixes")
    ctx = {"gh_repo": "o/r", "owner": "o", "branchName": None, "branchPull": None, "commitPulls": {},
           "linkTargets": {}, "labels": None, "project": {"number": 5, "id": "P", "statusField": "S",
                                          "options": {"Done": "d", "In progress": "p"}}}
    now = {"kind": "issue", "state": "OPEN", "stateReason": None, "milestone": "3.5.2", "type": "Bug",
           "assignees": ["jeffjensen"], "labels": ["area: dataset"], "branches": [], "pullRequests": [],
           "url": "u", "projectItems": [{"id": "I", "project": 5, "status": "In progress"}]}
    expect("an issue in the branch's release has no problem",
           issue_status.check_issue(issues[11], now, ctx), ([], []))
    now["milestone"] = "3.6.0"
    expect("an issue in the next minor release moves to the branch's release",
           issue_status.check_issue(issues[11], now, ctx),
           (["milestone 3.6.0, expected 3.5.2"], ['gh issue edit 11 -R o/r --milestone "3.5.2"']))

    def missing_labels(number, *labels):
        return issue_status.check_labels(issues[number], {"labels": list(labels)})[0]

    expect("a docs issue needs no area label", missing_labels(16, "documentation"), [])
    expect("a docs issue needs the documentation label", missing_labels(16), ["documentation"])
    expect("a docs issue needs the area of its commit scope", missing_labels(17, "documentation"), ["area: dataset"])
    expect("an issue without docs or scopes needs some area label", missing_labels(18, "type: build"),
           ["an area, db or format label"])

    expect("a changed site page allows the documentation label",
           issue_status.check_labels(issues[19], {"labels": ["area: dataset", "documentation"]})[1], [])
    expect("an area that no commit supports is unexpected",
           issue_status.check_labels(issues[11], {"labels": ["area: dataset", "area: ant"]})[1], ["area: ant"])

    known = {"area: dataset", "documentation"}
    expect("an issue misses no label that the repository does not have",
           [issue_status.check_labels(issues[number], {"labels": []}, labels)[0]
            for number, labels in ((18, known), (18, {"bug"}), (17, known), (17, {"bug"}), (16, {"bug"}))],
           [["an area, db or format label"], [], ["area: dataset", "documentation"], [], []])

    check_repository_without_project(work)
    check_other_paths(work)
    check_milestones_with_v(work)
    check_default_branch(work)
    check_without_releases(work)
    check_fetch(work)
    print("every case behaves")


if __name__ == "__main__":
    if len(sys.argv) != 2 or os.path.isdir(sys.argv[1]) and os.listdir(sys.argv[1]):
        sys.exit(__doc__)
    main(os.path.abspath(sys.argv[1]))
