"""Checks dbunit_repository.py on a throwaway repository.

usage: test_dbunit_repository.py <empty work dir>

Prints "every case behaves" and exits 0, or names the failing case and exits 1. It needs no GitHub access: a bare
repository takes the place of GitHub.
"""
import glob
import itertools
import json
import os
import subprocess
import sys
from contextlib import redirect_stderr
from io import StringIO

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import dbunit_repository as repository  # noqa: E402

os.environ["GIT_CONFIG_GLOBAL"] = os.devnull  # no global Git setting, such as a hook or a signing key, reaches the test

NUMBERS = itertools.count(1)


def git(repo, *args):
    done = subprocess.run(["git", "-C", repo, *args], capture_output=True, text=True, encoding="utf-8")
    if done.returncode:
        sys.exit(f"git {' '.join(args)} failed: {done.stderr}")
    return done.stdout.strip()


def commit(repo, *tags):
    # The number keeps apart two commits of the same second on the same parent: they would be one commit, with the tags of both.
    git(repo, "commit", "-q", "--allow-empty", "-m", f"chore: Commit {next(NUMBERS)}")
    for tag in tags:
        git(repo, "tag", tag)
    return git(repo, "rev-parse", "HEAD")


def expect(name, actual, wanted):
    if actual != wanted:
        print(f"FAILED: {name}\n  expected {wanted}\n  but was  {actual}")
        sys.exit(1)


def stops(function, *args):
    try:
        function(*args)
    except SystemExit:
        return True
    return False


def message(function, *args):
    """Returns the message with which the function stops the script, or None when it does not."""
    try:
        function(*args)
    except SystemExit as stop:
        return str(stop)
    return None


def check_names(repo, settings):
    """Stops on a name that is no setting, and finds none in the settings that the plugin has."""
    for name in ("releaseTags", "releasetag", "skipRule"):
        settings({"project": 5, name: "x"})
        said = message(repository.script_facts, repo) or ""
        expect(f"{name} is no setting, and the message names it and those that are", (repr(name) in said, "releaseTag, changelog" in said), (True, True))
    here = os.path.dirname(os.path.abspath(repository.__file__))
    files = glob.glob(os.path.join(here, "..", "repos", "*.json")) + glob.glob(os.path.join(here, "..", "..", "..", ".claude", "repository.json"))
    expect("the plugin has settings to look at", len(files) > 0, True)
    for path in files:
        with open(path, encoding="utf-8") as stream:
            expect(f"every name in {os.path.normpath(path)} is a setting", sorted(set(json.load(stream)) - set(repository.NAMES)), [])


def check_settings(repo, start):
    """Reads the settings that a repository has in its own .claude folder, and the release tags that they name."""
    path = os.path.join(repo, ".claude", "repository.json")
    os.makedirs(os.path.dirname(path))

    def settings(text):
        with open(path, "w", encoding="utf-8") as stream:
            stream.write(text if isinstance(text, str) else json.dumps(text))

    git(repo, "switch", "-q", "-c", "settings", start)
    check_names(repo, settings)
    settings({"repository": "Audits/core", "workflow": "ci.yml"})
    expect("the setting names the repository", repository.github_repo(repo), "Audits/core")
    expect("the setting names the workflow", repository.build_workflow(repo), "ci.yml")
    settings({"workflow": ".github/workflows/ci.yml"})
    expect("a path names the workflow too", repository.build_workflow(repo), "ci.yml")
    settings({"workflow": ["ci.yml"]})
    expect("a list names no workflow", "workflow setting" in (message(repository.build_workflow, repo) or ""), True)
    for wrong in ("core", "https://github.com/Audits/core", ["Audits", "core"]):
        settings({"repository": wrong})
        expect(f"{wrong} names no repository", stops(repository.github_repo, repo), True)
    settings({"project": 99})
    facts = repository.script_facts(repo)
    expect("a setting of the repository replaces that of the plugin, and leaves the others",
           (facts["project"], facts["scopeLabels"]["grid"]), (99, "area: grid"))

    fork = commit(repo)
    released = commit(repo, "REL_4_0", "REL_4_0_1", "v9.9.9", "REL_4_x")
    tip = commit(repo, "9.9.10")
    expect("without the setting, the newest version is the base", repository.branch_base(repo, tip, fork), "9.9.10")
    settings({"releaseTag": r"REL_(\d+)_(\d+)(?:_(\d+))?"})
    expect("the setting says what a release is, and a number that is not there is 0", repository.release_tags(repo),
           {(4, 0, 0): "REL_4_0", (4, 0, 1): "REL_4_0_1"})
    expect("a commit's first release, by the setting", repository.first_release(repo, tip), None)
    expect("the same for a released commit", repository.first_release(repo, released), "REL_4_0")
    expect("the next minor, by the setting", repository.next_minor(repo), "4.1.0")
    expect("the base is a release of the setting", repository.branch_base(repo, tip, fork) in ("REL_4_0", "REL_4_0_1"), True)
    expect("the tags that a rewrite must not lose are the releases of the setting", sorted(repository.version_tags(repo)), ["REL_4_0", "REL_4_0_1"])
    settings({"releaseTag": r"v(\d+)\.(\d+)"})
    try:
        said = str(repository.release_tags(repo))
    except SystemExit as stop:
        said = str(stop)
    expect("a setting with two groups stops the script, which says how many it needs", "needs three groups" in said and said.endswith("but has 2"), True)
    for case, text in (("no JSON", "{"), ("no object", "[]"), ("no regular expression", {"releaseTag": "v("}), ("no text", {"releaseTag": 3}),
                       ("one group in place of three", {"releaseTag": r"v(\d+\.\d+\.\d+)"}),
                       ("a group that is no number", {"releaseTag": r"REL_(\d+)_(\w+)()"})):
        settings(text)
        expect(f"a setting with {case} stops the script", stops(repository.release_tags, repo), True)
    expect("it stops the check of the tags too", stops(repository.version_tags, repo), True)
    os.remove(path)
    # The plugin has no settings for a product of someone else.
    git(repo, "remote", "set-url", "origin", "https://github.com/Audits/core.git")
    check_commands(repo, settings)
    git(repo, "remote", "set-url", "origin", "https://github.com/dbunit/dbunit-eclipse-plugin.git")
    check_facts_page(repo, settings, path)
    git(repo, "switch", "-q", "main")


def check_commands(repo, settings):
    """Reads the changelog, the checks, and the root package from the settings, and what counts without them."""
    settings({})
    expect("without the setting, the changelog is that of the Maven Changes Plugin", (repository.changelog(repo), repository.changes_xml(repo)),
           ("src/changes/changes.xml", "src/changes/changes.xml"))
    expect("without a Maven wrapper or a setting, no command checks a commit", stops(repository.commit_check, repo), True)
    expect("without the setting, there are no tip checks to run", stops(repository.tip_checks, repo), True)
    expect("without the setting, there is no root package", repository.root_folder(repo), None)

    with open(os.path.join(repo, "mvnw"), "w", encoding="utf-8") as stream:
        stream.write("x\n")
    expect("with a Maven wrapper, Maven compiles a commit", repository.commit_check(repo), "./mvnw -o -q -DskipTests test-compile")
    checks = {"unit": 'npm test -- "a b"', "lint": "npm run lint && echo done"}
    settings({"changelog": "CHANGELOG.md", "commitCheck": "npm run check", "tipChecks": checks, "rootPackage": "io.github.audits",
              "skipRules": ["final-class"]})
    expect("the setting names the rules to skip", repository.skipped_rules(repo), ["final-class"])
    expect("the setting names the changelog, which is then no changes.xml",
           (repository.changelog(repo), repository.changes_xml(repo)), ("CHANGELOG.md", None))
    expect("the setting names the command for a commit", repository.commit_check(repo), "npm run check")
    settings({"changelog": "./docs/changes.xml"})
    expect("the path of the changelog is the one that Git has", (repository.changelog(repo), repository.changes_xml(repo)),
           ("docs/changes.xml", "docs/changes.xml"))
    settings({"changelog": "CHANGELOG.md", "commitCheck": "npm run check", "tipChecks": checks, "rootPackage": "io.github.audits"})
    expect("the setting names the tip checks, in their order", list(repository.tip_checks(repo).items()), list(checks.items()))
    expect("the setting names the root package", repository.root_folder(repo), "io/github/audits/")

    clone = os.path.join(os.path.dirname(repo), "any-name")
    git(repo, "clone", "-q", "--shared", "--no-checkout", repo, clone)
    expect("a clone cannot read the settings", stops(repository.commit_check, clone), True)
    repository.keep(repo, clone)
    expect("until it gets them", (repository.changelog(clone), repository.commit_check(clone)), ("CHANGELOG.md", "npm run check"))
    settings({})
    git(repo, "add", "mvnw")
    git(repo, "commit", "-q", "-m", "build: Add the wrapper")
    bare = os.path.join(os.path.dirname(repo), "no-files")
    git(repo, "clone", "-q", "--shared", "--no-checkout", repo, bare)
    expect("a clone without files has those of its newest commit", repository.commit_check(bare), "./mvnw -o -q -DskipTests test-compile")

    for name, function, wrong in (("changelog", repository.changelog, ["a"]), ("commitCheck", repository.commit_check, " "),
                                  ("commitCheck", repository.commit_check, "a\nb"), ("rootPackage", repository.root_folder, "org/dbunit"),
                                  ("tipChecks", repository.tip_checks, ["npm test"]), ("tipChecks", repository.tip_checks, {"a b": "x"}),
                                  ("tipChecks", repository.tip_checks, {"unit": ""}), ("skipRules", repository.skipped_rules, "final-class"), ("tipChecks", repository.tip_checks, {"unit": "a\nb"})):
        settings({name: wrong})
        expect(f"{name} {wrong!r} stops the script", stops(function, repo), True)


def check_default_branch(work):
    """Finds the default branch: the one of origin/HEAD, else origin/main, else main, and never a guess."""
    repo = os.path.join(work, "default")
    os.makedirs(repo)
    git(repo, "init", "-q", "-b", "main")
    for key, value in (("user.name", "Jeff Jensen"), ("user.email", "jeff@example.org"), ("commit.gpgsign", "false")):
        git(repo, "config", key, value)
    fork = commit(repo)
    git(repo, "switch", "-q", "-c", "work")
    commit(repo)
    git(repo, "branch", "trunk", commit(repo))
    git(repo, "update-ref", "refs/remotes/origin/main", fork)
    git(repo, "update-ref", "refs/remotes/origin/trunk", "HEAD~1")
    git(repo, "symbolic-ref", "refs/remotes/origin/HEAD", "refs/remotes/origin/trunk")

    def base(*main):
        done = subprocess.run([sys.executable, "-I", "-X", "utf8", repository.__file__, "base", repo, "HEAD", *main],
                              capture_output=True, text=True, encoding="utf-8")
        return done.stdout.strip() or done.stderr.strip()

    expect("the default branch is the one of origin/HEAD, also next to a branch main", repository.default_branch(repo), "origin/trunk")
    expect("the base of a branch comes from it", base(), git(repo, "rev-parse", "HEAD~1"))
    git(repo, "symbolic-ref", "--delete", "refs/remotes/origin/HEAD")
    expect("without origin/HEAD, it is origin/main", repository.default_branch(repo), "origin/main")
    expect("the base without a branch is the one with it", (base(), base("origin/main")), (fork, fork))
    git(repo, "update-ref", "-d", "refs/remotes/origin/main")
    expect("without origin/main, it is main", repository.default_branch(repo), "main")
    git(repo, "branch", "-m", "main", "master")
    for said in (message(repository.default_branch, repo) or "", base()):
        expect("without any of them, the script stops and says what is missing", f"{repo} has no origin/main and no main, and origin/HEAD names no branch that it has" in said and "Add the origin remote" in said, True)


def check_facts_page(repo, settings, path):
    """Finds the facts page: the one of the setting, else the repository's own, else that of the plugin."""
    def page():
        found = repository.facts_page(repo)
        return found and "/".join(found.split("/")[-2:])

    settings({})
    expect("a dbUnit repository without a page has that of the plugin", page(), "repos/dbunit-eclipse-plugin.md")
    for name in (os.path.join(repo, ".claude", "repository.md"), os.path.join(repo, "skills.adoc")):
        with open(name, "w", encoding="utf-8") as stream:
            stream.write("facts\n")
    expect("its own page counts first", page(), ".claude/repository.md")
    settings({"facts": "skills.adoc"})
    expect("the setting names another page", page(), os.path.basename(repo) + "/skills.adoc")
    settings({"facts": "gone.adoc"})
    expect("a page that is not there stops the script", stops(repository.facts_page, repo), True)
    for name in (path, os.path.join(repo, ".claude", "repository.md"), os.path.join(repo, "skills.adoc")):
        os.remove(name)


def check_fetch(work):
    """Brings a clone up to date that lacks everything that Git leaves out by default, and asks when it cannot."""
    folder = os.path.join(work, "fetch")
    github, maintainer, repo = (os.path.join(folder, name) for name in ("github.git", "maintainer", "repo"))
    os.makedirs(maintainer)
    git(folder, "init", "-q", "--bare", "-b", "main", github)
    git(maintainer, "init", "-q", "-b", "main")
    settings = (("user.name", "Jeff Jensen"), ("user.email", "jeff@example.org"), ("commit.gpgsign", "false"), ("tag.gpgsign", "false"))
    for key, value in settings:
        git(maintainer, "config", key, value)
    git(maintainer, "remote", "add", "origin", github)
    start = commit(maintainer, "nightly")
    git(maintainer, "push", "-q", "origin", "main", "main:refs/heads/gone", "nightly")
    git(folder, "clone", "-q", "--no-tags", "--single-branch", github, repo)
    for key, value in settings:
        git(repo, "config", key, value)
    git(repo, "update-ref", "refs/remotes/origin/gone", start)
    git(repo, "tag", "mine")
    git(repo, "tag", "nightly", commit(repo))
    mine = git(repo, "rev-parse", "HEAD")

    released = commit(maintainer, "dbunit-3.5.0")
    git(maintainer, "tag", "-f", "nightly")
    git(maintainer, "push", "-q", "-f", "origin", "main:trunk", "main:releases/3.5.x", ":gone", "nightly", "dbunit-3.5.0")
    git(github, "symbolic-ref", "HEAD", "refs/heads/trunk")

    def refs():
        listed = git(repo, "for-each-ref", "--format=%(refname) %(objectname)", "refs/remotes", "refs/tags").splitlines()
        return {name.removeprefix("refs/"): {start: "start", released: "released", mine: "mine"}[sha] for name, sha in (line.split() for line in listed)}

    os.environ.pop("GIT_TERMINAL_PROMPT", None)
    before = refs()
    expect("the clone lacks the release", "tags/dbunit-3.5.0" in before, False)
    git(repo, "remote", "set-url", "origin", os.path.join(folder, "unreachable.git"))
    said = message(repository.refresh, repo) or ""
    expect("without GitHub, the script stops, says why, and asks", [text in said for text in (
        "Could not fetch the branches and tags of ", "unreachable.git", "Continue anyway? Y/n", "run this again with --no-fetch")], [True] * 4)
    git(repo, "remote", "set-url", "origin", "git@github.com:o/r.git")
    git(repo, "config", "core.sshCommand", r"printf 'nicht verf\374gbar' >&2; false")
    expect("a message that is not UTF-8 is a reason too", "nicht verf\ufffdgbar" in (message(repository.refresh, repo) or ""), True)
    expect("Git does not wait for a password", os.environ.pop("GIT_TERMINAL_PROMPT", None), "0")
    expect("after a yes, it goes on", message(repository.refresh, repo, True), None)
    expect("and the checkout is as it was", refs(), before)

    def facts(*options):
        done = subprocess.run([sys.executable, "-I", "-X", "utf8", repository.__file__, "facts", repo, *options], capture_output=True, text=True, encoding="utf-8")
        return done.returncode, "Continue anyway?" in done.stderr, done.stdout.startswith("none: ")

    expect("the command that each skill starts with asks too", facts(), (1, True, False))
    expect("and takes the yes", facts("--no-fetch"), (0, False, True))
    git(repo, "remote", "set-url", "origin", github)
    expect("with GitHub, it needs no answer", facts(), (0, False, True))
    expect("it fetches every branch and every tag, and drops only the branch that GitHub no longer has", refs(), {
        "remotes/origin/HEAD": "released", "remotes/origin/main": "start", "remotes/origin/trunk": "released", "remotes/origin/releases/3.5.x": "released",
        "tags/dbunit-3.5.0": "released", "tags/nightly": "released", "tags/mine": "start"})
    expect("the default branch is the one of GitHub", repository.default_branch(repo), "origin/trunk")
    expect("the local branch stays", (git(repo, "rev-parse", "main"), git(repo, "status", "--porcelain")), (mine, ""))
    run = subprocess.run
    for name, codes, stopped, left in (("another fetch at the same time does not stop the script", (1, 0), False, []),
                                       ("a ref that stays locked stops the script after the second try", (1, 1, 0), True, [0]),
                                       ("the script does not try a failed connection again", (128, 0), True, [0])):
        answers = list(codes)
        repository.subprocess.run = lambda args, **options: \
            subprocess.CompletedProcess(args, answers.pop(0), "", "said by Git") if "fetch" in args else run(args, **options)
        expect(name, (stops(repository.refresh, repo), answers), (stopped, left))
    repository.subprocess.run = run
    git(repo, "remote", "remove", "origin")
    expect("a repository without an origin has nothing to fetch", message(repository.refresh, repo), None)


def check_local_state(repo, start):
    """Compares local branches with the head of a pull request of the repository, or of the fork "them"."""
    numbers = itertools.count()

    def child(parent):
        return git(repo, "commit-tree", "-p", parent, "-m", f"fix: Change {next(numbers)}", f"{parent}^{{tree}}")

    def state(local, head, pushed=(), here=(), owner="dbunit", origin="https://github.com/dbunit/r.git", name_of_head="r"):
        """Uses a new branch: origin had the commits of pushed, one after the other, and this clone those of here."""
        name = f"branch-{next(numbers)}"
        git(repo, "remote", "set-url", "origin", origin)
        for ref, commits in ((f"refs/remotes/origin/{name}", pushed), (f"refs/heads/{name}", (*here, local))):
            for index, sha in enumerate(commits):
                # As after a clone, the reflog of origin/<branch> does not start before the first fetch.
                logged = ["-c", "core.logAllRefUpdates=false"] if ref.startswith("refs/remotes/") and not index else []
                git(repo, *logged, "update-ref", ref, sha)
        pull = {"url": "https://github.com/dbunit/r/pull/7", "headRefName": name, "headRefOid": head, "isCrossRepository": (owner, name_of_head) != ("dbunit", "r"),
                "headRepository": {"name": name_of_head}, "headRepositoryOwner": {"login": owner}}
        return repository.local_state(repo, pull, name, local)

    old, new, fork, renamed = child(start), child(start), "https://github.com/Them/r.git", "https://github.com/dbunit/before-the-rename.git"
    for case, actual, wanted in (
            ("it is the head", state(new, new, pushed=[old, new]), "head"),
            ("the head has all of its commits", state(start, new, pushed=[start]), "behind"),
            ("someone dropped its newest commit here", state(start, new, pushed=[start, new], here=[new]), "dropped"),
            ("the same, and then someone pushed on top of the dropped commit",
             state(start, child(new), pushed=[start, new], here=[new]), "dropped"),
            ("someone dropped two commits here, and the head has only the first of them",
             state(start, child(new), pushed=[start], here=[child(new)]), "dropped"),
            ("someone updated it to a rewrite, and then someone pushed on top of that",
             state(new, child(new), pushed=[old, new], here=[old]), "behind"),
            ("it has all commits of the head", state(child(new), new, pushed=[new], here=[new]), "ahead"),
            ("someone took its newest commit out elsewhere, and this clone did not fetch that", state(new, start, pushed=[start, new]), "withdrawn"),
            ("someone took its newest commit out elsewhere, and this clone fetched that", state(new, start, pushed=[new, start]), "withdrawn"),
            ("a branch of a fork, when the original had its newest commit", state(new, start, pushed=[new], owner="them"), "ahead"),
            ("someone pushed a rewrite, and this clone did not fetch it", state(old, new, pushed=[old]), "replaced"),
            ("someone pushed a rewrite, and this clone fetched it", state(old, new, pushed=[old, new]), "replaced"),
            ("the same, with an origin that is not on GitHub", state(old, new, pushed=[old], origin="../r.git"), "replaced"),
            ("the same, for the branch of a fork in a clone of that fork",
             state(old, new, pushed=[old], owner="them", origin=fork), "replaced"),
            ("the same, with an origin that has an old name of the fork",
             state(old, new, pushed=[old], owner="them", origin=fork, name_of_head="after-the-rename"), "replaced"),
            ("the same, for a fork with the owner of the original in a clone of that fork",
             state(old, new, pushed=[old], origin="https://github.com/DbUnit/fork.git", name_of_head="Fork"), "replaced"),
            ("the same, with an origin that has an old name of the repository", state(old, new, pushed=[old], origin=renamed), "replaced"),
            ("someone took its newest commit out elsewhere, with such an origin", state(new, start, pushed=[start, new], origin=renamed), "withdrawn"),
            ("someone rewrote it here", state(new, old, pushed=[old], here=[old]), "rewritten"),
            ("someone pushed a rewrite, and it has a commit of its own", state(child(old), new, pushed=[old, new], here=[old]), "diverged"),
            ("someone rewrote it here, and pushed another commit from elsewhere",
             state(new, child(old), pushed=[old], here=[old]), "diverged"),
            ("it was at the head, and is back at a commit that someone pushed before",
             state(old, new, pushed=[old, new], here=[old, new]), "diverged"),
            ("this clone never fetched the branch", state(old, new), "diverged"),
            ("a branch of a fork, when only the original had the commit", state(old, new, pushed=[old], owner="them"), "diverged"),
            ("the same, when the fork has the owner of the original", state(old, new, pushed=[old], name_of_head="fork"), "diverged"),
            ("the same, when nobody can tell whose origin it is",
             state(old, new, pushed=[old], owner="them", origin="../r.git"), "diverged"),
            ("a branch of the original, when only the fork had the commit", state(old, new, pushed=[old], origin=fork), "diverged")):
        expect(f"the state of a local branch: {case}", actual, wanted)


def check_released(work):
    """Stops when a repository has tags and none is a release, until its settings say what a release is, or that there is none yet."""
    version, product = r"v(\d+)\.(\d+)\.(\d+)", r"product-(\d+)\.(\d+)\.(\d+)"
    missing, wrong = "has the form of dbunit-3.5.4, v3.1.0, or 1.2.0: set releaseTag in ", "matches none of the tags of "
    bypass, until, out = "or, before the first release, set released there to false", "as the released setting is false", "is a release: take the setting out"
    for name, tags, settings, releases, said in (
            ("no tag", (), {}, [], None), ("no tag, and a setting", (), {"releaseTag": version}, [], None), ("no tag, and no release yet", (), {"released": False}, [], None),
            ("a release", ("nightly", "v1.0.0"), {}, ["v1.0.0"], None), ("a pre-release next to a release", ("v1.0.0", "v1.1.0-rc1"), {}, ["v1.0.0"], None),
            ("releases of two products", ("a-1.0.0", "b-2.0.0"), {}, ["a-1.0.0", "b-2.0.0"], None), ("a calendar release", ("2026.12.28",), {}, ["2026.12.28"], None),
            ("a release by the setting", ("REL_1_1_0", "nightly"), {"releaseTag": r"REL_(\d+)_(\d+)_(\d+)"}, ["REL_1_1_0"], None),
            ("the setting is missing", ("REL_1_1_0",), {}, None, (", such as REL_1_1_0, " + missing, bypass)), ("two numbers", ("v1.2",), {}, None, (missing, bypass)),
            ("only a nightly", ("nightly",), {}, None, (missing, bypass)), ("only a pre-release", ("v1.0.0-rc1",), {"released": True}, None, (missing, bypass)),
            ("the setting is wrong", ("REL_1_1_0",), {"releaseTag": r"REL-(\d+)_(\d+)_(\d+)"}, None, (wrong, ", such as REL_1_1_0: correct it in", bypass)),
            ("no release yet", ("nightly",), {"released": False}, [], (", such as nightly, ", until)),
            ("no release yet, and a tag of something else", ("schema-1.2.0",), {"releaseTag": product, "released": False}, [], (wrong, "schema-1.2.0", until)),
            ("the first release", ("nightly", "v1.0.0"), {"released": False}, ["v1.0.0"], ("v1.0.0 " + out,)),
            ("two releases, and released is still false", ("v1.0.0", "v1.1.0"), {"released": False}, ["v1.0.0", "v1.1.0"], ("v1.1.0 " + out,)),
            ("a tag of something else that counts as one", ("schema-1.2.0",), {"released": False}, ["schema-1.2.0"], ("schema-1.2.0 " + out, "let releaseTag leave out that tag")),
            ("a text in place of false", ("v1.0.0",), {"released": "false"}, None, ("the released setting 'false' has to be true or false",))):
        repo = os.path.join(work, "released, " + name)
        os.makedirs(os.path.join(repo, ".claude"))
        git(repo, "init", "-q", "-b", "main")
        for key, value in (("user.name", "Jeff Jensen"), ("user.email", "jeff@example.org"), ("commit.gpgsign", "false"), ("tag.gpgsign", "false")):
            git(repo, "config", key, value)
        head = commit(repo, *tags)
        with open(os.path.join(repo, ".claude", "repository.json"), "w", encoding="utf-8") as stream:
            json.dump(settings, stream)
        for function, *args in ((repository.version_tags, repo), (repository.release_tags, repo), (repository.branch_base, repo, "main", "main")):
            repository.NOTED.clear()
            found = None
            with redirect_stderr(StringIO()) as printed:
                try:
                    found = function(*args)
                    function(*args)
                except SystemExit as stop:
                    print(stop, file=sys.stderr)
            lines = printed.getvalue().splitlines()
            expect(f"{name}: {function.__name__}() says it once, or nothing", (len(lines), [text for text in said or () if text not in lines[0]] if lines else []), (int(said is not None), []))
            expect(f"{name}: only a stop has no NOTE", [line.startswith("NOTE: ") for line in lines], [releases is not None] * len(lines))
            wanted = {"version_tags": lambda: sorted(found) == releases, "release_tags": lambda: set(found.values()) <= set(releases) and bool(found) == bool(releases),
                      "branch_base": lambda: found in releases if releases else found == head}[function.__name__]
            expect(f"{name}: {function.__name__}() stops, or finds the releases", found is None if releases is None else wanted(), True)

    repo = os.path.join(work, "released, releases of two products")
    head = commit(repo, "a-2.1.0")
    expect("the base of a branch can be a release of the product without the newest version", repository.branch_base(repo, commit(repo), f"{head}~1"), "a-2.1.0")
    git(repo, "tag", "b-3.0.0", f"{head}~1")
    expect("without the setting, the releases are those with the prefix of the newest version", repository.release_tags(repo), {(2, 0, 0): "b-2.0.0", (3, 0, 0): "b-3.0.0"})
    expect("the base is still the release of the other product", repository.branch_base(repo, "main", f"{head}~1"), "a-2.1.0")
    with open(os.path.join(repo, ".claude", "repository.json"), "w", encoding="utf-8") as stream:
        json.dump({"releaseTag": r"[ab]-(\d+)\.(\d+)\.(\d+)"}, stream)
    expect("with the setting, each tag that it matches is a release", list(repository.release_tags(repo).values()), ["a-1.0.0", "b-2.0.0", "a-2.1.0", "b-3.0.0"])
    git(repo, "switch", "-q", "-c", "product-b")
    ours = commit(repo, "b-4.0.0")
    git(repo, "switch", "-q", "main")
    theirs = commit(repo, "a-4.0.0")
    expect("two products with the same version each have a first release", [repository.first_release(repo, sha) for sha in (theirs, ours)], ["a-4.0.0", "b-4.0.0"])
    commit(repo, "a-4.1.0")
    expect("a later release of one of them is not the first one", repository.first_release(repo, theirs), "a-4.0.0")


def main(work):
    repo = os.path.join(work, "repo")
    os.makedirs(repo)
    git(repo, "init", "-q", "-b", "main")
    for key, value in (("user.name", "Jeff Jensen"), ("user.email", "jeff@example.org"),
                       ("commit.gpgsign", "false"), ("tag.gpgsign", "false")):
        git(repo, "config", key, value)

    expect("a checkout without an origin has no name", repository.repository_name(repo), None)
    expect("a checkout without an origin stops the script", stops(repository.github_repo, repo), True)
    expect("a repository without a facts file has no facts", repository.script_facts(repo), {})
    git(repo, "remote", "add", "origin", "https://github.com/dbunit/dbunit-eclipse-plugin.git")
    for url in ("https://github.com/dbunit/dbunit-eclipse-plugin.git", "https://github.com/dbunit/dbunit-eclipse-plugin",
                "git@github.com:someone/dbunit-eclipse-plugin.git", "https://github.com/dbunit/dbunit-eclipse-plugin/"):
        git(repo, "remote", "set-url", "origin", url)
        expect(f"the repository of {url}", repository.github_repo(repo), "dbunit/dbunit-eclipse-plugin")
        expect(f"the owner of {url}", repository.origin_owner(repo), "someone" if "someone" in url else "dbunit")

    for url in ("https://github.com/Audits/core.git", "git@github.com:Audits/core.git", "https://github.com/Audits/core/",
                "https://www.github.com/Audits/core", "git@github.com:/Audits/core.git",
                "https://github.com:443/Audits/core.git", "ssh://git@github.com:22/Audits/core.git", "ssh://git@github.com/Audits/core",
                "ssh://git@ssh.github.com:443/Audits/core.git", "https://me:secret@GitHub.com/Audits/core.git"):
        git(repo, "remote", "set-url", "origin", url)
        expect(f"without a setting, the repository is the origin {url}", repository.github_repo(repo), "Audits/core")
        expect(f"the owner of the origin {url}", repository.origin_owner(repo), "audits")
    git(repo, "remote", "set-url", "origin", "git@github.com:42/7.git")
    expect("an owner that is a number is no port", repository.github_repo(repo), "42/7")
    for url in ("../core.git", "https://notgithub.com/Audits/core.git", "https://example.org/github.com/Audits/core.git"):
        git(repo, "remote", "set-url", "origin", url)
        expect(f"the origin {url}, which is not on GitHub, stops the script", stops(repository.github_repo, repo), True)
        expect(f"the origin {url} has no owner on GitHub", repository.origin_owner(repo), "")
    git(repo, "remote", "set-url", "origin", "https://github.com/dbunit/dbunit-eclipse-plugin.git")

    expect("no tags, no releases", repository.release_tags(repo), {})
    git(repo, "config", "tag.sort", "invalid-field")
    expect("tags that Git cannot list stop the script", stops(repository.version_tags, repo), True)
    git(repo, "config", "--unset", "tag.sort")
    expect("a folder that Git cannot read stops the check of the tags, as no tag would pass it",
           stops(repository.version_tags, os.path.join(work, "none")), True)
    expect("no releases, no next minor", repository.next_minor(repo), None)
    first = commit(repo, "eclipse-plugin-1.0.0", "old-0.9.0", "v7.0.0-beta", "dbunit-7.0.0@12")
    patch = commit(repo, "eclipse-plugin-1.0.1")
    tenth = commit(repo, "eclipse-plugin-1.10.0", "eclipse-plugin-1.9.0")
    expect("the releases have the newest prefix, in the order of their numbers", repository.release_tags(repo),
           {(1, 0, 0): "eclipse-plugin-1.0.0", (1, 0, 1): "eclipse-plugin-1.0.1",
            (1, 9, 0): "eclipse-plugin-1.9.0", (1, 10, 0): "eclipse-plugin-1.10.0"})
    expect("the next minor follows the newest x.y.0", repository.next_minor(repo), "1.11.0")
    unreleased = commit(repo)
    expect("a commit's first release", [repository.first_release(repo, sha) for sha in (first, patch, tenth, unreleased)],
           ["eclipse-plugin-1.0.0", "eclipse-plugin-1.0.1", "eclipse-plugin-1.9.0", None])
    git(repo, "switch", "-q", "-c", "later")
    expect("a release from before the fork point is not the base of a branch", repository.branch_base(repo, commit(repo), "main"), unreleased)
    git(repo, "switch", "-q", "main")

    commit(repo, "v2.0.0")
    commit(repo, "v2.1.0", "v2.1.1-rc1")
    expect("releases with a v before the version", repository.release_tags(repo), {(2, 0, 0): "v2.0.0", (2, 1, 0): "v2.1.0"})
    expect("their next minor has no v", repository.next_minor(repo), "2.2.0")
    bare = commit(repo, "3.0.0", "20261227")
    expect("releases that are only the version", repository.release_tags(repo), {(3, 0, 0): "3.0.0"})
    expect("a commit's first release, only the version", repository.first_release(repo, bare), "3.0.0")
    git(repo, "reset", "-q", "--hard", unreleased)

    git(repo, "update-ref", "refs/remotes/origin/main", first)
    git(repo, "branch", "topic", patch)
    expect("the local branch of a pull request", [repository.local_head(repo, {"url": "https://github.com/dbunit/dbunit-eclipse-plugin/pull/7", "headRefName": name, "isCrossRepository": fork,
                                                                                "headRepository": {"name": "dbunit-eclipse-plugin"}, "headRepositoryOwner": {"login": "Them"}})
                                                  for name, fork in (("main", False), ("topic", True), ("gone", False))],
           [unreleased, patch, ""])
    of_fork = {"url": "https://github.com/dbunit/dbunit-eclipse-plugin/pull/7", "headRefName": "main", "isCrossRepository": True,
               "headRepository": {"name": "dbunit-eclipse-plugin"}, "headRepositoryOwner": {"login": "Them"}}
    expect("the branch main of a fork is not the local main", repository.local_head(repo, of_fork), "")
    expect("nor is that of a fork that GitHub does not name", repository.local_head(repo, {**of_fork, "headRepository": None, "headRepositoryOwner": None}), "")
    git(repo, "remote", "set-url", "origin", "https://github.com/them/original.git")
    expect("nor is that of a fork with the owner of the original",
           repository.local_head(repo, {**of_fork, "url": "https://github.com/Them/original/pull/7"}), "")
    expect("in a clone of a fork with its old name, it is", repository.local_head(repo, of_fork), unreleased)
    git(repo, "remote", "set-url", "origin", "https://github.com/them/dbunit-eclipse-plugin.git")
    expect("in a clone of that fork, it is", repository.local_head(repo, of_fork), unreleased)
    check_settings(repo, unreleased)
    check_local_state(repo, first)
    check_fetch(work)
    check_released(work)

    expect("a version", repository.parse_version("3.5.12"), (3, 5, 12))
    expect("other text is no version", [repository.parse_version(text) for text in ("3.5", "v2.6.*", "3.5.0-SNAPSHOT", None)],
           [None] * 4)

    expect("no workflow", repository.build_workflow(repo), None)
    workflows = os.path.join(repo, ".github", "workflows")
    os.makedirs(workflows)
    for name in ("release.yml", "build-any-branch-with-all-dbs.yml"):
        open(os.path.join(workflows, name), "w", encoding="utf-8").close()
    expect("the build workflow", repository.build_workflow(repo), "build-any-branch-with-all-dbs.yml")
    open(os.path.join(workflows, "build-any-branch.yml"), "w", encoding="utf-8").close()
    expect("two build workflows are not clear", repository.build_workflow(repo), None)

    check_default_branch(work)
    print("every case behaves")


if __name__ == "__main__":
    if len(sys.argv) != 2 or os.path.isdir(sys.argv[1]) and os.listdir(sys.argv[1]):
        sys.exit(__doc__)
    main(os.path.abspath(sys.argv[1]))
