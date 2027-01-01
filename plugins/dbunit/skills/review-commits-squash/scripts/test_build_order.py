"""Checks the changed list of build_order.py on throwaway repositories, after a split, the changelog of the replays,
the links of blame_deps.py, and the names that helper_inputs.sh lists.

usage: test_build_order.py <empty work dir>

Prints "every case behaves" and exits 0, or names the failing case and exits 1. It runs
make_clone.sh with Git's bash, which on Windows is not the bash on the PATH.
"""
import json
import os
import subprocess
import sys

os.environ["GIT_CONFIG_GLOBAL"] = os.devnull  # no global Git setting, such as a hook or a signing key, reaches the test

HERE = os.path.dirname(os.path.abspath(__file__))
FAILURES = []


def run(args, cwd, env=None):
    return subprocess.run(args, cwd=cwd, env=env, capture_output=True, text=True, encoding="utf-8")


def git(repo, *args, env=None):
    done = run(["git", *args], repo, env)
    if done.returncode:
        sys.exit(f"git {' '.join(args)} failed: {done.stderr}")
    return done.stdout.strip()


def git_bash():
    if os.name != "nt":
        return "bash"
    root = os.path.normpath(os.path.join(run(["git", "--exec-path"], ".").stdout.strip(), "..", "..", ".."))
    for candidate in (os.path.join(root, "bin", "bash.exe"), os.path.join(root, "usr", "bin", "bash.exe")):
        if os.path.exists(candidate):
            return candidate
    sys.exit(f"no bash.exe under {root}")


def script(name, *args, cwd):
    done = run([sys.executable, "-I", "-X", "utf8", os.path.join(HERE, name), *args], cwd)
    if done.returncode:
        sys.exit(f"{name} failed: {done.stderr}")
    return done.stdout


def write(repo, path, content):
    with open(os.path.join(repo, path), "w", encoding="utf-8", newline="\n") as stream:
        stream.write(content)


def commit(repo, message, files, when):
    for path, content in files.items():
        write(repo, path, content)
    env = dict(os.environ, GIT_AUTHOR_NAME="Jeff Jensen", GIT_AUTHOR_EMAIL="jeff@example.org",
               GIT_COMMITTER_NAME="Jeff Jensen", GIT_COMMITTER_EMAIL="jeff@example.org",
               GIT_AUTHOR_DATE=f"{when} -0600", GIT_COMMITTER_DATE=f"{when + 100} -0600")
    git(repo, "add", "-A")
    git(repo, "commit", "-q", "-m", message, env=env)
    return git(repo, "rev-parse", "HEAD")


def branch(work, name, commits, settings=None):
    """Makes a repository with a base commit and the given commits, and a clone by make_clone.sh.

    The settings are only in the checkout: no commit has them.
    """
    repo = os.path.join(work, name)
    os.makedirs(repo, exist_ok=True)
    git(repo, "init", "-q")
    git(repo, "config", "core.autocrlf", "false")
    git(repo, "config", "core.quotePath", "true")
    for key, value in (("diff.noprefix", "true"), ("diff.external", "echo"), ("color.ui", "always"),
                       ("grep.lineNumber", "true"), ("grep.column", "true")):  # they change what git diff and git grep print
        git(repo, "config", key, value)
    base = commit(repo, "base", {"x.txt": "x0\n", "w.txt": "w0\n"}, 1_700_000_000)
    for i, (message, files) in enumerate(commits, 1):
        commit(repo, message, files, 1_700_000_000 + i * 10_000)
    if settings:
        os.makedirs(os.path.join(repo, ".claude"))
        write(repo, ".claude/repository.json", json.dumps(settings))
    clone = os.path.join(work, f"{name}-clone")
    done = run([git_bash(), os.path.join(HERE, "make_clone.sh"), repo, clone, base, "HEAD"], work)
    if done.returncode:
        sys.exit(f"make_clone.sh failed: {done.stdout}{done.stderr}")
    # build_order.py commits in the clone as whoever runs it, and a CI runner has no git identity.
    git(clone, "config", "user.name", "Jeff Jensen")
    git(clone, "config", "user.email", "jeff@example.org")
    git(clone, "config", "core.quotePath", "true")
    return repo, clone


def build(work, clone, outref, order):
    with open(os.path.join(work, f"{outref}-order.txt"), "w", encoding="utf-8", newline="\n") as stream:
        stream.write(order)
    msgdir = os.path.join(work, "msgs")
    os.makedirs(msgdir, exist_ok=True)
    printed = script("build_order.py", clone, f"{outref}-order.txt", msgdir, outref, cwd=work)
    with open(os.path.join(work, f"{outref}-changed.txt"), encoding="utf-8") as stream:
        changed = stream.read().split()
    built = git(clone, "rev-list", "--reverse", f"base..{outref}").split()
    return printed, changed, built


def split_after_group(work):
    """A split half after the first group has a tree the branch never had."""
    _, clone = branch(work, "after", [("one", {"x.txt": "x1\n"}), ("two", {"y.txt": "y2\n"}),
                                       ("three", {"z.txt": "z3\n", "w.txt": "w3\n"})])
    script("split_commit.py", clone, "3", "split", "w.txt", cwd=work)
    git(clone, "update-ref", "refs/heads/tip", "refs/heads/split")
    _, changed, built = build(work, clone, "after-built", "G: 1 2 @by=1\n3\n4\n")
    check("after a group: the split half is listed", changed == [built[1]], f"{changed} vs {built}")


def split_before_group(work):
    """A split half before the first group is reused as it is, and still has a new tree."""
    _, clone = branch(work, "before", [("one", {"x.txt": "x1\n", "w.txt": "w1\n"}),
                                        ("two", {"y.txt": "y2\n"}), ("three", {"z.txt": "z3\n"})])
    script("split_commit.py", clone, "1", "split", "w.txt", cwd=work)
    git(clone, "update-ref", "refs/heads/tip", "refs/heads/split")
    _, changed, built = build(work, clone, "before-built", "1\n2\nG: 3 4 @by=3\n")
    check("before a group: the reused split half is listed", changed == [built[0]], f"{changed} vs {built}")


def clone_without_orig(work):
    """A clone made before make_clone.sh kept the branch compares with the tip, and says so."""
    _, clone = branch(work, "old", [("one", {"x.txt": "x1\n"}), ("two", {"y.txt": "y2\n"})])
    git(clone, "update-ref", "-d", "refs/heads/orig")
    printed, changed, _ = build(work, clone, "old-built", "G: 1 2 @by=1\n")
    check("without orig: nothing listed", changed == [], str(changed))
    check("without orig: a note says so", "NOTE" in printed, printed)


def broken_settings(work):
    """Settings that the script cannot read leave no clone behind, which would stop the next run."""
    repo, _ = branch(work, "broken", [("one", {"x.txt": "x1\n"})])
    clone = os.path.join(work, "broken-again")
    make = [git_bash(), os.path.join(HERE, "make_clone.sh"), repo, clone, "HEAD~1", "HEAD"]
    os.makedirs(os.path.join(repo, ".claude"))
    write(repo, ".claude/repository.json", "{")
    done = run(make, work)
    check("settings that are no JSON: make_clone.sh stops and says so", done.returncode == 1 and "is no JSON" in done.stderr, done.stderr)
    check("settings that are no JSON: it leaves no clone", not os.path.exists(clone), str(os.path.exists(clone)))
    write(repo, ".claude/repository.json", "{}")
    done = run(make, work)
    check("the corrected settings: the same command makes the clone", done.returncode == 0, done.stderr)


def changelog(work, folder, news):
    """Commits that reword the same line of the changelog conflict only there, and the build merges their words."""
    line = "# News\n\n* The %s now skips each empty line and each comment, and names the %s.\n"
    commits = [("one", {"x.txt": "x1\n", news: line % ("reader", "file")}),
               ("two", {"y.txt": "y2\n", news: line % ("parser", "file")}),
               ("three", {"z.txt": "z3\n", news: line % ("parser", "row")})]
    repo, clone = branch(work, folder, commits, {"changelog": news})
    write(work, "plan.txt", "G: 1 3\n")
    printed = script("replay_group.py", clone, "plan.txt", cwd=work)
    check(f"the changelog {news} of the settings: its conflict is none of the group",
          "clean, changelog-only conflicts=" in printed and "equals original=True" in printed, printed)
    printed = script("replay_all.py", clone, "plan.txt", "land.txt", cwd=work)
    check(f"the changelog {news} of the settings: nor of all groups", "final tree equals tip (changelog from tip) = True" in printed, printed)
    printed, _, built = build(work, clone, f"{folder}-built", "G: 1 3 @by=1\n2\n")
    check(f"the changelog {news} of the settings: the build merges it", "changelog word-merged" in printed, printed)
    entries = [git(clone, "show", f"{sha}:{news}") + "\n" for sha in built]
    check(f"the changelog {news} of the settings: each commit has its own words", entries == [line % ("reader", "row"), line % ("parser", "row")], str(entries))
    script("blame_deps.py", repo, git(clone, "rev-parse", "base"), "HEAD", os.path.join(work, "blame.json"), cwd=work)
    with open(os.path.join(work, "blame.json"), encoding="utf-8") as stream:
        blame = json.load(stream)
    last = blame["commits"][blame["order"][2]]
    check(f"the changelog {news} of the settings: its lines link no commits", last["cx"] and not last["deps"], str(last))
    write(work, "groups.txt", "G: 1 3\n")
    printed = script("check_groups.py", "blame.json", "groups.txt", cwd=work)
    check(f"the changelog {news} of the settings: nor is it a file in common", "early=OK" in printed and "same files" not in printed, printed)


def no_changelog(work):
    """The replays need no changelog."""
    write(work, "plan.txt", "G: 1 3\n")
    _, clone = branch(work, "no-news", [("one", {"x.txt": "x1\n"}), ("two", {"y.txt": "y2\n"}), ("three", {"z.txt": "z3\n"})])
    printed = script("replay_group.py", clone, "plan.txt", cwd=work) + script("replay_all.py", clone, "plan.txt", "land.txt", cwd=work)
    check("no changelog: the replays need none", "clean, " in printed and "= True" in printed, printed)


def linked_files(work):
    """A commit that changes the line of another one depends on it, whatever the name of the file, and the helper agents read that name."""
    names = ("plain.txt", "größe.txt", "two words.txt", "line\u2028separator.txt")
    commits = [("add", {name: "one\n" for name in names})] + [(f"change {name}", {name: "two\n"}) for name in names]
    repo, clone = branch(work, "names", commits)
    script("blame_deps.py", repo, git(clone, "rev-parse", "base"), "HEAD", os.path.join(work, "names.json"), cwd=work)
    with open(os.path.join(work, "names.json"), encoding="utf-8") as stream:
        blame = json.load(stream)
    first, *others = blame["order"]
    for name, sha in zip(names, others, strict=True):
        found = blame["commits"][sha]
        check(f"a change of {name}: its file and its link", (found["files"], found["deps"]) == ([name], {first[:9]: 1}), str(found))
    helpers = os.path.join(work, "helpers")
    done = run([git_bash(), os.path.join(HERE, "helper_inputs.sh").replace(os.sep, "/"), repo.replace(os.sep, "/"),
                git(clone, "rev-parse", "base"), "HEAD", helpers.replace(os.sep, "/")], work)
    check("the lists for the helper agents: the script writes them", done.returncode == 0, done.stderr)
    with open(os.path.join(helpers, "name-status.txt"), encoding="utf-8") as stream:
        listed = [line for line in stream.read().split("\n") if line.startswith("M\t")]
    check("the lists for the helper agents: each name as the snapshot has it", listed == [f"M\t{name}" for name in names], str(listed))


def removed_comment(work):
    """A removed comment of SQL looks like the name of a file in the diff, and the lines and the file after it still link their commits."""
    lines = "one\ntwo\nthree\nfour\n"
    commits = [("add", {"table.sql": "-- old\n" + lines, "view.sql": "one\n"}), ("change", {"table.sql": "-- old\n" + lines.replace("four", "4")}),
               ("remove", {"table.sql": lines.replace("four", "FOUR"), "view.sql": "1\n"})]
    repo, clone = branch(work, "comment", commits)
    script("blame_deps.py", repo, git(clone, "rev-parse", "base"), "HEAD", os.path.join(work, "comment.json"), cwd=work)
    with open(os.path.join(work, "comment.json"), encoding="utf-8") as stream:
        blame = json.load(stream)
    first, second, last = blame["order"]
    deps = blame["commits"][last]["deps"]
    check("a removed comment of SQL: every link of the commit", deps == {first: 2, second: 1}, str(deps))


def converted_text(work):
    """A textconv driver, which here prints only the last line, changes the numbers of the lines, and a change still links its commits."""
    lines = "one\ntwo\nthree\n"
    repo, clone = branch(work, "converted", [("add", {"x.long": lines}), ("change", {"x.long": lines.replace("three", "3")})])
    git(repo, "config", "diff.last.textconv", "tail -n 1")
    write(repo, ".git/info/attributes", "*.long diff=last\n")
    script("blame_deps.py", repo, git(clone, "rev-parse", "base"), "HEAD", os.path.join(work, "converted.json"), cwd=work)
    with open(os.path.join(work, "converted.json"), encoding="utf-8") as stream:
        blame = json.load(stream)
    first, last = blame["order"]
    deps = blame["commits"][last]["deps"]
    check("a file with a textconv driver: its link", deps == {first: 1}, str(deps))


def short_lived_method(work):
    """A method that one commit adds and the next one removes is churn, but not one that the next commit only changes."""
    path = "src/main/java/Rows.java"
    os.makedirs(os.path.join(work, "method", os.path.dirname(path)))
    repo, clone = branch(work, "method", [("add", {path: "    public int countRows() {\n    public int sumRows() {\n"}),
                                          ("remove", {path: "    public int sumRows(boolean all) {\n"})])
    printed = script("added_removed.py", repo, git(clone, "rev-parse", "base"), "HEAD", cwd=work)
    check("a method that the next commit removes: added_removed.py names only it", [line.split(":")[0] for line in printed.splitlines()] == ["countRows", "1 identifiers"], printed)


def unknown_base(work):
    """A base that Git does not know stops the two scripts, which otherwise would find nothing."""
    repo, _ = branch(work, "unknown", [("one", {"x.txt": "x1\n"})])
    for name, more in (("blame_deps.py", [os.path.join(work, "unknown.json")]), ("added_removed.py", [])):
        done = run([sys.executable, "-I", "-X", "utf8", os.path.join(HERE, name), repo, "no-such-tag", "HEAD", *more], work)
        check(f"an unknown base: {name} stops and names it", done.returncode == 1 and "no-such-tag" in done.stderr, f"{done.returncode} {done.stdout}{done.stderr}")
    printed = script("added_removed.py", repo, "HEAD~1", "HEAD", cwd=work)
    check("a branch without Java code: added_removed.py finds nothing, and does not stop", printed == "0 identifiers\n", printed)


def killed_git(work):
    """A Git that a signal ends stops added_removed.py, which otherwise would find nothing. Windows has no such signals."""
    if os.name == "nt":
        return
    folder = os.path.join(work, "killed")
    os.makedirs(folder)
    write(folder, "git", "#!/bin/sh\nkill -9 $$\n")
    os.chmod(os.path.join(folder, "git"), 0o755)
    env = dict(os.environ, PATH=folder + os.pathsep + os.environ["PATH"])
    done = run([sys.executable, "-I", "-X", "utf8", os.path.join(HERE, "added_removed.py"), work, "base", "HEAD"], work, env)
    check("a Git that a signal ends: added_removed.py stops", done.returncode == 1 and "git rev-list failed" in done.stderr, f"{done.returncode} {done.stdout}{done.stderr}")


def submodule(work):
    """A submodule has no lines to blame, and the files next to it still link their commits."""
    repo, _ = branch(work, "submodule", [("one", {"x.txt": "x1\n"})])
    os.makedirs(os.path.join(repo, "library"))  # Git leaves the folder of a submodule empty until somebody fetches it
    for number, target in ((2, "a" * 40), (3, "b" * 40)):
        git(repo, "update-index", "--add", "--cacheinfo", f"160000,{target},library")
        commit(repo, f"update {number}", {"x.txt": f"x{number}\n"}, 1_700_000_000 + number * 10_000)
    script("blame_deps.py", repo, "HEAD~3", "HEAD", os.path.join(work, "submodule.json"), cwd=work)
    with open(os.path.join(work, "submodule.json"), encoding="utf-8") as stream:
        blame = json.load(stream)
    _, second, last = blame["order"]
    found = blame["commits"][last]
    check("an update of a submodule: its name and the link of the other file", (sorted(found["files"]), found["deps"]) == (["library", "x.txt"], {second: 1}), str(found))


def failed_blame(work):
    """A git blame that fails stops blame_deps.py, which otherwise would find no link."""
    repo, _ = branch(work, "failed", [("one", {"x.txt": "x1\n"}), ("two", {"x.txt": "x2\n"})])
    git(repo, "config", "blame.ignoreRevsFile", "no-such-file")
    out = os.path.join(work, "failed.json")
    done = run([sys.executable, "-I", "-X", "utf8", os.path.join(HERE, "blame_deps.py"), repo, "HEAD~2", "HEAD", out], work)
    check("a git blame that fails: blame_deps.py stops with its message, and writes no file",
          done.returncode == 1 and "git blame failed" in done.stderr and not os.path.exists(out), f"{done.returncode} {done.stderr}")


def moved_branch(work):
    """A branch that somebody moves or deletes during the run changes nothing. Here, a textconv driver does it."""
    for name, change in (("moved", "git update-ref refs/heads/topic HEAD~2"), ("deleted", "git update-ref -d refs/heads/topic")):
        repo, _ = branch(work, name, [("one", {"x.long": "x1\n"}), ("two", {"x.long": "x2\n"})])
        tip = git(repo, "rev-parse", "HEAD")
        git(repo, "branch", "topic")
        git(repo, "config", "diff.change.textconv", f"{change}; cat")
        write(repo, ".git/info/attributes", "*.long diff=change\n")
        script("blame_deps.py", repo, "HEAD~2", "topic", os.path.join(work, f"{name}.json"), cwd=work)
        left = git(repo, "for-each-ref", "--format=%(objectname)", "refs/heads/topic")
        check(f"a {name} branch: the test changes it during the run", left != tip, left)
        with open(os.path.join(work, f"{name}.json"), encoding="utf-8") as stream:
            blame = json.load(stream)
        check(f"a {name} branch: its head and its commits are those of the start", (blame["head"], len(blame["order"])) == (tip, 2), f"{blame['head']} {blame['order']}")


def changelog_entries(work):
    """New entries at the top of a list change their order, and at the end of the file they stop the merge: an override helps."""
    head, old, below = "# News\n\n", "* Read the old format.\n", "\n## 1.0.0\n\n* Start.\n"
    one, two, three = "* Add the first rule.\n", "* Add the second reader.\n", "* Add the third writer.\n"
    hint = "set the changelog of the step in the overrides file"
    for name, texts, override in (
            ("top", (head + one + old + below, head + two + one + old + below, head + three + two + one + old + below), "2 orig 3\n"),
            ("end", (head + old + below + one, head + old + below + one + two, head + old + below + one + two + three), "1 orig 3\n2 orig 3\n")):
        commits = [("start", {"NEWS.md": head + old + below})] + [(f"add {i}", {f"{i}.txt": "x\n", "NEWS.md": text}) for i, text in enumerate(texts, 1)]
        repo, _ = branch(work, f"entries-{name}", commits, {"changelog": "NEWS.md"})
        clone = os.path.join(work, f"entries-{name}-three")
        done = run([git_bash(), os.path.join(HERE, "make_clone.sh"), repo, clone, "HEAD~3", "HEAD"], work)
        check(f"entries at the {name}: the clone is there", done.returncode == 0, done.stderr)
        git(clone, "config", "user.name", "Jeff Jensen")
        git(clone, "config", "user.email", "jeff@example.org")
        write(work, "order.txt", "G: 1 3 @by=1\n2\n")
        write(work, "overrides.txt", override)
        steps = [sys.executable, "-I", "-X", "utf8", os.path.join(HERE, "build_order.py"), clone, "order.txt", work, name]
        done = run(steps, work)
        check(f"entries at the {name}: the build names the way around the merge",
              hint in done.stdout + done.stderr and "equals tip: True" not in done.stdout, done.stdout + done.stderr)
        done = run([*steps, "overrides.txt"], work)
        check(f"entries at the {name}: with an override, the tree is that of the tip, and there is no hint",
              "final tree equals tip: True" in done.stdout and hint not in done.stdout, done.stdout + done.stderr)


def check(name, condition, detail=""):
    if not condition:
        FAILURES.append(f"{name}: {detail}")


def main():
    work = os.path.abspath(sys.argv[1])
    os.makedirs(work, exist_ok=True)
    if os.listdir(work):
        sys.exit(f"{work} is not empty")
    split_after_group(work)
    split_before_group(work)
    clone_without_orig(work)
    broken_settings(work)
    changelog(work, "news", "NEWS.md")
    changelog(work, "news-not-ascii", "NÉWS.md")
    no_changelog(work)
    linked_files(work)
    removed_comment(work)
    converted_text(work)
    short_lived_method(work)
    unknown_base(work)
    killed_git(work)
    submodule(work)
    failed_blame(work)
    moved_branch(work)
    changelog_entries(work)


main()
if FAILURES:
    print("\n".join(FAILURES))
    sys.exit(1)
print("every case behaves")
