"""Checks the commit onto which dryrun_autosquash.sh squashes, on a throwaway repository.

usage: test_dryrun_autosquash.py <empty work dir>

Prints "every case behaves" and exits 0, or names the failing cases and exits 1. It runs
dryrun_autosquash.sh with Git's bash, which on Windows is not the bash on the PATH.
"""
import itertools
import os
import subprocess
import sys

os.environ["GIT_CONFIG_GLOBAL"] = os.devnull  # no global Git setting, such as a hook or a signing key, reaches the test
for role in ("AUTHOR", "COMMITTER"):
    os.environ.update({f"GIT_{role}_NAME": "Jeff Jensen", f"GIT_{role}_EMAIL": "jeff@example.org"})

HERE = os.path.dirname(os.path.abspath(__file__))
FAILURES = []


def git(repo, *args):
    done = subprocess.run(["git", "-C", repo, *args], capture_output=True, text=True, encoding="utf-8")
    if done.returncode:
        sys.exit(f"git {' '.join(args)} failed: {done.stderr}")
    return done.stdout.strip()


def git_bash():
    if os.name != "nt":
        return "bash"
    root = os.path.normpath(os.path.join(git(".", "--exec-path"), "..", "..", ".."))
    for candidate in (os.path.join(root, "bin", "bash.exe"), os.path.join(root, "usr", "bin", "bash.exe")):
        if os.path.exists(candidate):
            return candidate
    sys.exit(f"no bash.exe under {root}")


def commit(repo, message):
    git(repo, "commit", "-q", "--allow-empty", "-m", message)
    return git(repo, "rev-parse", "HEAD")


def expect(name, actual, wanted):
    if actual != wanted:
        FAILURES.append(f"FAILED: {name}\n  expected {wanted}\n  but was  {actual}")


def main(work):
    repo = os.path.join(work, "repo")
    os.makedirs(repo)
    git(repo, "init", "-q", "-b", "main")
    fork = commit(repo, "feat: Start")
    git(repo, "switch", "-q", "-c", "work")
    released = commit(repo, "feat: Add a")
    later = commit(repo, "feat: Add b")
    commit(repo, "fixup! feat: Add b")

    def dry_run():
        """Returns the upstream that the script names, and the number of commits before and after the squash."""
        done = subprocess.run([git_bash(), os.path.join(HERE, "dryrun_autosquash.sh"), repo, work],
                              capture_output=True, text=True, encoding="utf-8")
        facts = dict(line.split(": ", 1) for line in done.stdout.splitlines() if line.startswith(("upstream: ", "commits: ")))
        return facts.get("upstream"), facts.get("commits")

    def left_behind():
        """Returns the tags that the script names as those that stay on the old commits."""
        done = subprocess.run([git_bash(), os.path.join(HERE, "dryrun_autosquash.sh"), repo, work], capture_output=True, text=True, encoding="utf-8")
        lines = done.stdout.splitlines()
        start = next((number for number, line in enumerate(lines) if line.startswith("tags that stay on the old commits")), None)
        return None if start is None else [line.strip() for line in itertools.takewhile(lambda line: line.startswith("  "), lines[start + 1:])]

    expect("without a release tag, the fork point", dry_run(), (fork, "3 -> 2"))
    for tag in ("lib-1.1.0", "v1.1.0", "1.1.0"):
        git(repo, "tag", tag, released)
        expect(f"the release {tag} that the branch grows from", dry_run(), (tag, "2 -> 1"))
        git(repo, "tag", "-d", tag)
    git(repo, "tag", "v1.0.0", fork + "^{}")
    expect("a release at the fork point", dry_run(), ("v1.0.0", "3 -> 2"))
    git(repo, "tag", "archive/old-main-2026-12", released)
    expect("a tag without a version is no release", dry_run(), ("v1.0.0", "3 -> 2"))
    expect("the squashed branch has the tags of the commits before the first change", left_behind(), [])
    with open(os.path.join(repo, "a.txt"), "w", encoding="utf-8") as stream:  # without a file, the squash can give a commit its old hash
        stream.write("a\n")
    git(repo, "add", "a.txt")
    commit(repo, "fixup! feat: Add a")
    git(repo, "tag", "v1.1.0-rc1", later)
    expect("the squash names the tags that stay on the old commits", left_behind(), ["archive/old-main-2026-12", "v1.1.0-rc1"])
    git(repo, "tag", "-d", "v1.0.0")
    expect("no dry run without a base, when no tag is a release", dry_run(), (None, None))

    other = os.path.join(work, "other")
    os.makedirs(other)
    git(other, "init", "-q", "-b", "master")
    commit(other, "feat: Start")
    git(other, "switch", "-q", "-c", "later")
    fork = commit(other, "feat: Go on")
    git(other, "switch", "-q", "master")
    git(other, "merge", "-q", "later")
    repo = os.path.join(work, "clone")
    git(work, "clone", "-q", other, repo)
    git(repo, "switch", "-q", "-c", "work")
    commit(repo, "feat: Add a")
    commit(repo, "fixup! feat: Add a")
    git(repo, "branch", "-f", "master", "origin/master~1")
    expect("the fork point of a default branch with another name, whose local branch is behind", dry_run(), (fork, "2 -> 1"))


if __name__ == "__main__":
    if len(sys.argv) != 2 or os.path.isdir(sys.argv[1]) and os.listdir(sys.argv[1]):
        sys.exit(__doc__)
    main(os.path.abspath(sys.argv[1]))
    if FAILURES:
        print("\n".join(FAILURES))
        sys.exit(1)
    print("every case behaves")
