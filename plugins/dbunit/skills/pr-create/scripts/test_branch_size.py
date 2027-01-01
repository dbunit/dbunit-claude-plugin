"""Checks branch_size.py on a throwaway repository: what it counts, and when it says that a service skips the branch.

usage: test_branch_size.py <empty work dir>

Prints "every case behaves" and exits 0, or names the failing case and exits 1.
"""
import contextlib
import io
import os
import subprocess
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import branch_size  # noqa: E402

os.environ["GIT_CONFIG_GLOBAL"] = os.devnull  # no global Git setting, such as a hook or a signing key, reaches the test


def git(repo, *args):
    done = subprocess.run(["git", *args], cwd=repo, capture_output=True, text=True, encoding="utf-8")
    if done.returncode:
        sys.exit(f"git {' '.join(args)} failed: {done.stderr}")
    return done.stdout.strip()


def commit(repo, name, data):
    with open(os.path.join(repo, name), "wb") as stream:
        stream.write(data)
    git(repo, "add", "-A")
    git(repo, "commit", "-q", "-m", f"feat: Change {name}")


def expect(name, actual, wanted):
    if actual != wanted:
        print(f"FAILED: {name}\n  expected {wanted}\n  but was  {actual}")
        sys.exit(1)


def main(work):
    repo, origin = os.path.join(work, "repo"), os.path.join(work, "origin.git")
    os.makedirs(repo)
    git(work, "init", "-q", "--bare", "-b", "main", origin)
    git(repo, "init", "-q", "-b", "main")
    for key, value in (("user.name", "Test"), ("user.email", "test@example.org"), ("core.autocrlf", "false"), ("commit.gpgsign", "false")):
        git(repo, "config", key, value)
    git(repo, "remote", "add", "origin", origin)
    commit(repo, "old.txt", b"".join(b"line %d\n" % number for number in range(20)))
    git(repo, "push", "-q", "origin", "main", "main:releases/1.x")
    git(repo, "switch", "-q", "-c", "work")

    def printed(*options):
        output = io.StringIO()
        with contextlib.redirect_stdout(output):
            branch_size.main([repo, *options])
        return output.getvalue().splitlines()

    def size(*options):
        return printed(*options)[0].split(" (")[0].removeprefix("size:").strip()

    expect("a branch without a commit is empty", size(), "0 changed lines in 0 files")
    commit(repo, "new file.txt", b"a\nb\nc\n")
    expect("the lines of a new file count", size(), "3 changed lines in 1 files")
    commit(repo, "new file.txt", b"a\nB\nc\n")
    expect("only the result counts, not each commit", size(), "3 changed lines in 1 files")
    git(repo, "mv", "old.txt", "moved.txt")
    git(repo, "commit", "-q", "-m", "refactor: Move a file")
    expect("a renamed file counts as one file without a changed line", size(), "3 changed lines in 2 files")
    commit(repo, "moved.txt", b"".join(b"line %d\n" % number for number in range(1, 21)))
    expect("added and removed lines both count", size(), "5 changed lines in 2 files")
    commit(repo, "image.png", b"\x00\x01\x02")
    expect("a binary file counts as a file without lines", size(), "5 changed lines in 3 files")
    with open(os.path.join(repo, "open.txt"), "w", encoding="utf-8") as stream:
        stream.write("no commit has this\n")
    expect("a change without a commit does not count", size(), "5 changed lines in 3 files")
    for key, value in (("diff.external", "false"), ("diff.renames", "false"), ("color.ui", "always"), ("diff.noprefix", "true")):
        git(repo, "config", key, value)
    expect("personal settings of Git change nothing", size(), "5 changed lines in 3 files")

    other = os.path.join(work, "other")
    git(work, "clone", "-q", origin, other)
    git(other, "config", "user.name", "Test")
    git(other, "config", "user.email", "test@example.org")
    commit(other, "on-main.txt", b"x\n" * 50)
    git(other, "push", "-q", "origin", "main")
    expect("the commits that main has since the fork point do not count", size(), "5 changed lines in 3 files")
    git(repo, "fetch", "-q")
    git(repo, "branch", "-q", "merged", "origin/main")
    expect("--head names another branch, and --base another base", size("--head", "merged", "--base", "releases/1.x"), "50 changed lines in 1 files")

    commit(other, "late.txt", b"x\n")
    git(other, "push", "-q", "origin", "HEAD:late")
    expect("the script fetches first, so it knows a branch that only GitHub has", size("--base", "late"), "5 changed lines in 3 files")
    for case, options, reason in (("a base that GitHub does not have", ("--base", "gone"), "origin/gone"), ("a head that does not exist", ("--head", "gone"), "gone")):
        try:
            printed(*options)
            expect(f"the script stops for {case}", "it went on", "it stopped")
        except SystemExit as stop:
            expect(f"the script stops for {case}, with the message of Git", "merge-base" in str(stop) and reason in str(stop), True)

    lines_only, files_only = "TOO LARGE: Sourcery skips a pull request with more than 2,500 changed lines", "TOO LARGE: CodeRabbit skips a pull request with more than 100 files"
    for lines, files, wanted in ((2500, 100, []), (2501, 100, [lines_only]), (2500, 101, [files_only]), (9747, 606, [lines_only, files_only])):
        report = branch_size.size_report(lines, files)
        expect(f"the limits that {lines} lines in {files} files pass", report[1:], wanted)
        expect(f"the size comes first: {lines} lines in {files} files", report[0].startswith(f"size:      {lines:,} changed lines in {files:,} files"), True)
        expect(f"the limits are in the first line only when none is passed: {lines} lines in {files} files", "takes up to" in report[0], not wanted)

    print("every case behaves")


if __name__ == "__main__":
    if len(sys.argv) != 2 or os.path.isdir(sys.argv[1]) and os.listdir(sys.argv[1]):
        sys.exit(__doc__)
    main(os.path.abspath(sys.argv[1]))
