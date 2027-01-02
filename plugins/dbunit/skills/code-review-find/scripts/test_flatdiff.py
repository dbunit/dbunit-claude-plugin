"""Checks the lines that flatdiff.py lists, and the name and the line number of each, on a throwaway repository, and that
flatdiff.py and retired_names.py stop when Git fails.

usage: test_flatdiff.py <empty work dir>

Prints "every case behaves" and exits 0, or names the failing case and exits 1.
"""
import os
import subprocess
import sys

os.environ["GIT_CONFIG_GLOBAL"] = os.devnull  # no global Git setting, such as a hook or a signing key, reaches the test

HERE = os.path.dirname(os.path.abspath(__file__))
NAMES = ("größe.txt", "plain.txt", "two words.txt")


def run(args, cwd):
    done = subprocess.run(args, cwd=cwd, capture_output=True, text=True, encoding="utf-8")
    if done.returncode:
        sys.exit(f"{' '.join(args)} failed: {done.stderr}")
    return done.stdout


def commit(repo, message, text, names=NAMES):
    for name in names:
        with open(os.path.join(repo, name), "w", encoding="utf-8", newline="\n") as stream:
            stream.write(text)
    run(["git", "add", "-A"], repo)
    run(["git", "commit", "-q", "-m", message], repo)


def flatdiff(work, repo):
    run([sys.executable, "-I", "-X", "utf8", os.path.join(HERE, "flatdiff.py"), repo, "HEAD~1", "HEAD", os.path.join(work, "flat")], work)


def listed(work, kind):
    with open(os.path.join(work, f"flat-{kind}.txt"), encoding="utf-8") as stream:
        return stream.read().removesuffix("\n").split("\n")


def expect(name, actual, wanted):
    if actual != wanted:
        print(f"FAILED: {name}\n  expected {wanted}\n  but was  {actual}")
        sys.exit(1)


def main(work):
    repo = os.path.join(work, "repo")
    os.makedirs(repo)
    run(["git", "init", "-q"], repo)
    for key, value in (("user.name", "Test"), ("user.email", "test@example.org"), ("core.autocrlf", "false"),
                       ("commit.gpgsign", "false"), ("core.quotePath", "true"),
                       ("diff.noprefix", "true"), ("diff.external", "echo"), ("color.ui", "always")):
        run(["git", "config", key, value], repo)
    commit(repo, "chore: Base", "one\ntwo\nthree\n")
    commit(repo, "docs: Change a line and add one", "one\n2\nthree\nfour\n")
    flatdiff(work, repo)
    expect("the added lines of each file, whatever its name", sorted(listed(work, "added")),
           [f"{name}:{line}" for name in NAMES for line in ("2:2", "4:four")])
    expect("the removed lines of each file, whatever its name", sorted(listed(work, "removed")), [f"{name}:2:two" for name in NAMES])
    commit(repo, "feat: Create a table", "-- old\none\ntwo\nthree\n", ["table.sql"])
    commit(repo, "feat: Change the table", "++ new\n1\ntwo\n3\n", ["table.sql"])
    flatdiff(work, repo)
    expect("the added lines, of which one looks like the name of a file", listed(work, "added"), ["table.sql:1:++ new", "table.sql:2:1", "table.sql:4:3"])
    expect("the removed lines, of which one looks like the name of a file", listed(work, "removed"), ["table.sql:1:-- old", "table.sql:2:one", "table.sql:4:three"])
    commit(repo, "docs: Add a page break", "one\x0c+1\ntwo\n", ["page.txt"])
    flatdiff(work, repo)
    expect("the added lines, of which one has a form feed", listed(work, "added"), ["page.txt:1:one\x0c+1", "page.txt:2:two"])
    run(["git", "rm", "-q", "plain.txt"], repo)
    run(["git", "mv", "größe.txt", "size.txt"], repo)
    commit(repo, "docs: Delete a file, and rename one", "one\n2\nthree\n", ["size.txt"])
    flatdiff(work, repo)
    expect("the removed lines of a deleted and of a renamed file, each with its old name", sorted(listed(work, "removed")),
           ["größe.txt:4:four", "plain.txt:1:one", "plain.txt:2:2", "plain.txt:3:three", "plain.txt:4:four"])
    for name, args in (("flatdiff.py", [repo, "no-such-tag", "HEAD", os.path.join(work, "wrong")]), ("retired_names.py", [repo, "no-such-tag", repo, os.path.join(work, "wrong")])):
        done = subprocess.run([sys.executable, "-I", "-X", "utf8", os.path.join(HERE, name), *args], capture_output=True, text=True, encoding="utf-8")
        written = [file for file in os.listdir(work) if file.startswith("wrong")]
        expect(f"{name} with a base that Git does not know: it stops, names the base, and writes nothing", (done.returncode, "no-such-tag" in done.stderr, written), (1, True, []))
    print("every case behaves")


if __name__ == "__main__":
    if len(sys.argv) != 2 or os.path.isdir(sys.argv[1]) and os.listdir(sys.argv[1]):
        sys.exit(__doc__)
    main(os.path.abspath(sys.argv[1]))
