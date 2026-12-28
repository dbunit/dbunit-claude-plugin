"""Checks that compile_changed.sh builds every commit of its list, on a throwaway repository.

usage: test_compile_changed.py <empty work dir>

Prints "every case behaves" and exits 0, or names the failing case and exits 1. It runs
compile_changed.sh with Git's bash, which on Windows is not the bash on the PATH.
"""
import json
import os
import re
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


def build(work, name, command=None, stops=False, repo="repo"):
    """Runs compile_changed.sh with a build command, and returns the result line of each commit, or what it says when it stops."""
    env = {key: value for key, value in os.environ.items() if key != "SQUASH_BUILD_CMD"}
    if command:
        env["SQUASH_BUILD_CMD"] = command
    paths = [os.path.join(work, path) for path in (repo, f"{name}-tree", "list.txt", f"{name}.txt")]
    done = run([git_bash(), os.path.join(HERE, "compile_changed.sh"), *paths], work, env)
    if stops:
        return done.returncode, done.stderr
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
    code, said = build(work, "nothing", stops=True)
    check("no command and no setting: the script stops and names the setting", code == 1 and "commitCheck" in said, said)
    check("no clone: the script names no command that gives one its settings", " keep " not in said, said)
    keeper = os.path.join(HERE, "..", "..", "..", "scripts", "dbunit_repository.py")
    git(work, "clone", "-q", "--shared", "--no-checkout", "repo", "clone")
    done = run([sys.executable, "-I", "-X", "utf8", keeper, "keep", "repo", "clone"], work)
    check("a clone takes the settings of a checkout without any", done.returncode == 0, done.stderr)
    os.makedirs(os.path.join(work, "repo", ".claude"))
    with open(os.path.join(work, "repo", ".claude", "repository.json"), "w", encoding="utf-8") as stream:
        json.dump({"commitCheck": 'test "$(cat x.txt)" = x2 && echo "a  b" > "of one"'}, stream)
    found = build(work, "setting")
    check("the setting: bash runs the whole command, with its quotes, for each commit",
          found == [[shas[0], "FAIL"], [shas[1], "OK"], [shas[2], "FAIL"]], str(found))
    code, said = build(work, "clone", stops=True, repo="clone")
    command = re.search(r"python (.* keep <checkout> .*)", said)
    check("a setting that came after the clone: the script stops and names the command that gives the clone its settings again",
          code == 1 and command is not None, said)
    if command:
        given = command.group(1).replace("<checkout>", "repo")
        done = run([git_bash(), "-c", f'"{sys.executable.replace(os.sep, "/")}" {given}'], work)
        check("that command runs", done.returncode == 0, done.stderr)
        found = build(work, "clone", repo="clone")
        check("after that command, the script builds every commit of the clone",
              found == [[shas[0], "FAIL"], [shas[1], "OK"], [shas[2], "FAIL"]], str(found))


main()
if FAILURES:
    print("\n".join(FAILURES))
    sys.exit(1)
print("every case behaves")
