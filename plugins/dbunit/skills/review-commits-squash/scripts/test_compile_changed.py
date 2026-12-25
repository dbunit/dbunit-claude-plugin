"""Checks that compile_changed.sh builds every commit of its list, on a throwaway repository.

usage: test_compile_changed.py <empty work dir>

Prints "every case behaves" and exits 0, or names the failing case and exits 1. It runs
compile_changed.sh with Git's bash, which on Windows is not the bash on the PATH.
"""
import os
import subprocess
import sys

os.environ["GIT_CONFIG_GLOBAL"] = os.devnull  # no global Git setting, such as a hook or a signing key, reaches the test

HERE = os.path.dirname(os.path.abspath(__file__))
FAILURES = []


def run(args, cwd, env=None):
    return subprocess.run(args, cwd=cwd, env=env, capture_output=True, text=True, encoding="utf-8")


def git(repo, *args):
    env = dict(os.environ, GIT_AUTHOR_NAME="Jeff Jensen", GIT_AUTHOR_EMAIL="jeff@example.org",
               GIT_COMMITTER_NAME="Jeff Jensen", GIT_COMMITTER_EMAIL="jeff@example.org")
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


def repository(work):
    """Makes a repository with three commits, and the list of them."""
    repo = os.path.join(work, "repo")
    os.makedirs(repo)
    git(repo, "init", "-q")
    git(repo, "config", "commit.gpgsign", "false")
    for i in range(1, 4):
        with open(os.path.join(repo, "x.txt"), "w", encoding="utf-8", newline="\n") as stream:
            stream.write(f"x{i}\n")
        git(repo, "add", "-A")
        git(repo, "commit", "-q", "-m", f"commit {i}")
    shas = git(repo, "rev-list", "--reverse", "HEAD").split()
    with open(os.path.join(work, "list.txt"), "w", encoding="utf-8", newline="\n") as stream:
        stream.write("\n".join(shas) + "\n")
    return shas


def build(work, name, command):
    """Runs compile_changed.sh with a build command, and returns the result line of each commit."""
    env = dict(os.environ, SQUASH_BUILD_CMD=command)
    paths = [os.path.join(work, path) for path in ("repo", f"{name}-tree", "list.txt", f"{name}.txt")]
    done = run([git_bash(), os.path.join(HERE, "compile_changed.sh"), *paths], work, env)
    if done.returncode:
        sys.exit(f"compile_changed.sh failed: {done.stdout}{done.stderr}")
    with open(paths[-1], encoding="utf-8") as stream:
        lines = stream.read().splitlines()
    return [line.split()[1:3] for line in lines if line != "DONE"]


def check(name, condition, detail=""):
    if not condition:
        FAILURES.append(f"{name}: {detail}")


def main():
    work = os.path.abspath(sys.argv[1])
    os.makedirs(work, exist_ok=True)
    if os.listdir(work):
        sys.exit(f"{work} is not empty")
    shas = repository(work)
    # Like npm, cat reads all of its input, which must not be the list of commits.
    found = build(work, "reads", "cat")
    check("a build that reads its input: the script builds every commit", found == [[sha, "OK"] for sha in shas], str(found))
    found = build(work, "fails", "false")
    check("a build that fails: the script reports every commit", found == [[sha, "FAIL"] for sha in shas], str(found))


main()
if FAILURES:
    print("\n".join(FAILURES))
    sys.exit(1)
print("every case behaves")
