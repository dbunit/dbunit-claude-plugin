"""Checks that range_facts.sh and verify_rewrite.sh see a release tag of every form, on a throwaway repository.

usage: test_release_tags.py <empty work dir>

Prints "every case behaves" and exits 0, or names the failing cases and exits 1. It runs the
scripts with Git's bash, which on Windows is not the bash on the PATH.
"""
import os
import subprocess
import sys

os.environ["GIT_CONFIG_GLOBAL"] = os.devnull  # no global Git setting, such as a hook or a signing key, reaches the test
for role in ("AUTHOR", "COMMITTER"):
    os.environ.update({f"GIT_{role}_NAME": "Jeff Jensen", f"GIT_{role}_EMAIL": "jeff@example.org", f"GIT_{role}_DATE": "1700000000 +0000"})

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


def script(name, repo, *args):
    """Returns the exit code of a script and the lines it printed about a tag."""
    done = subprocess.run([git_bash(), os.path.join(HERE, name), repo, *args], capture_output=True, text=True, encoding="utf-8")
    return done.returncode, [line.strip() for line in done.stdout.splitlines() if "is inside the range" in line or "no longer an ancestor" in line]


def expect(name, actual, wanted):
    if actual != wanted:
        FAILURES.append(f"FAILED: {name}\n  expected {wanted}\n  but was  {actual}")


def main(work):
    repo = os.path.join(work, "repo")
    os.makedirs(repo)
    git(repo, "init", "-q", "-b", "main")
    git(repo, "commit", "-q", "--allow-empty", "-m", "feat: Start")
    base = git(repo, "rev-parse", "HEAD")
    tree = f"{base}^{{tree}}"
    released = git(repo, "commit-tree", "-p", base, "-m", "feat: Add a", tree)
    old = git(repo, "commit-tree", "-p", released, "-m", "feat: Add b", tree)
    keeps = git(repo, "commit-tree", "-p", released, "-m", "feat: Add c", tree)
    drops = git(repo, "commit-tree", "-p", base, "-m", "feat: Add a and b", tree)

    git(repo, "tag", "archive/old-main-2026-12", released)
    expect("a tag without a version is no release", script("range_facts.sh", repo, base, old), (0, []))
    tags = ("1.1.0", "lib-1.1.0", "v1.1.0", "v1.1.0-beta")
    for tag in tags:
        git(repo, "tag", tag, released)
    expect("a release inside the range stops the review", script("range_facts.sh", repo, base, old),
           (1, [f"STOP: {tag} is inside the range" for tag in tags]))
    expect("a release at the base is not inside the range", script("range_facts.sh", repo, released, old), (0, []))
    expect("a rewrite that drops a release fails", script("verify_rewrite.sh", repo, base, old, drops),
           (1, [f"release tag {tag} is no longer an ancestor" for tag in tags]))
    expect("a rewrite after the release passes", script("verify_rewrite.sh", repo, base, old, keeps), (0, []))


if __name__ == "__main__":
    if len(sys.argv) != 2 or os.path.isdir(sys.argv[1]) and os.listdir(sys.argv[1]):
        sys.exit(__doc__)
    main(os.path.abspath(sys.argv[1]))
    if FAILURES:
        print("\n".join(FAILURES))
        sys.exit(1)
    print("every case behaves")
