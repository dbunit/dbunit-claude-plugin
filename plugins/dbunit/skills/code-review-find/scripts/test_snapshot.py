"""Checks snapshot.sh on a throwaway repository, whose mvnw is a stub that writes down its arguments.

usage: test_snapshot.py <empty work dir>

Prints "every case behaves" and exits 0, or names the failing case and exits 1. It needs no Maven
and no network. It runs snapshot.sh with Git's bash, which on Windows is not the bash on the PATH.
"""
import os
import re
import subprocess
import sys

os.environ["GIT_CONFIG_GLOBAL"] = os.devnull  # no global Git setting, such as a hook or a signing key, reaches the test

SCRIPT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "snapshot.sh").replace(os.sep, "/")
PLUGIN = r"org\.apache\.maven\.plugins:maven-dependency-plugin:\d+(?:\.\d+)+"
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


def check(name, condition, detail=""):
    if not condition:
        FAILURES.append(f"{name}: {detail}")


def commit(repo, maven_exit_code):
    """Commits an mvnw that adds its arguments to mvnw-args.txt, one on each line, and ends with the exit code."""
    with open(os.path.join(repo, "mvnw"), "w", encoding="utf-8", newline="\n") as stream:
        stream.write(f"#!/bin/sh\nprintf '%s\\n' \"$@\" >> mvnw-args.txt\nexit {maven_exit_code}\n")
    env = dict(os.environ, GIT_AUTHOR_NAME="Test", GIT_AUTHOR_EMAIL="test@example.org",
               GIT_COMMITTER_NAME="Test", GIT_COMMITTER_EMAIL="test@example.org")
    git(repo, "add", "-A")
    git(repo, "update-index", "--chmod=+x", "mvnw")
    git(repo, "commit", "-q", "-m", f"mvnw ends with {maven_exit_code}", env=env)
    return git(repo, "rev-parse", "HEAD")


def maven_arguments(dest):
    path = os.path.join(dest, "mvnw-args.txt")
    if not os.path.exists(path):
        return []
    with open(path, encoding="utf-8") as stream:
        return stream.read().splitlines()


def maven_works(work, repo, sha):
    # The space shows that the script quotes the folder and the extra arguments.
    dest = f"{work}/maven works"
    os.makedirs(dest)
    with open(f"{dest}/old.txt", "w", encoding="utf-8") as stream:
        stream.write("from an earlier snapshot\n")
    done = run([git_bash(), SCRIPT, repo, sha, dest, "-pl", "a module"], work)
    check("a snapshot that Maven made exits with 0", done.returncode == 0, f"{done.returncode} {done.stderr}")
    check("it says where the snapshot is", done.stdout == f"snapshot of {git(repo, 'rev-parse', '--short', sha)} ready in {dest}\n",
          done.stdout)
    check("it replaces an earlier snapshot", not os.path.exists(f"{dest}/old.txt"), "old.txt is still there")
    arguments = maven_arguments(dest)
    goals = [argument for argument in arguments if argument.endswith(":build-classpath")]
    check("the goal of the dependency plugin names a version", len(goals) == 1 and re.fullmatch(f"{PLUGIN}:build-classpath", goals[0]),
          goals)
    expected = ["-o", "-q", "-DskipTests", "test-compile", *goals, "-Dmdep.outputFile=cp.txt", "-Dmdep.includeScope=test",
                "-pl", "a module"]
    check("Maven runs once, offline, and gets the extra arguments", arguments == expected, arguments)


def maven_fails(work, repo, sha):
    dest = f"{work}/maven fails"
    done = run([git_bash(), SCRIPT, repo, sha, dest], work)
    check("a snapshot that Maven did not make exits with 1", done.returncode == 1, done.returncode)
    check("it does not say that the snapshot is ready", done.stdout == "", done.stdout)
    used = [argument for argument in maven_arguments(dest) if argument.endswith(":build-classpath")]
    command = re.search(r"(?m)^  (\(cd .*\))$", done.stderr)
    check("it prints the command that downloads the plugin", command, done.stderr)
    if command and used:
        os.remove(f"{dest}/mvnw-args.txt")
        run([git_bash(), "-c", command[1]], work)
        expected = ["-q", "-N", used[0].replace(":build-classpath", ":help")]
        check("that command runs online in the copy, with the same version of the plugin", maven_arguments(dest) == expected,
              maven_arguments(dest))


def no_maven_wrapper(work, repo):
    git(repo, "rm", "-q", "-f", "mvnw")
    env = dict(os.environ, GIT_AUTHOR_NAME="Test", GIT_AUTHOR_EMAIL="test@example.org", GIT_COMMITTER_NAME="Test", GIT_COMMITTER_EMAIL="test@example.org")
    git(repo, "commit", "-q", "-m", "no mvnw", env=env)
    done = run([git_bash(), SCRIPT, repo, "HEAD", f"{work}/no-maven"], work)
    check("a commit without a Maven wrapper stops the script, which says so", done.returncode == 1 and "has no Maven wrapper" in done.stderr, done.stderr)


def argument_missing(work, repo, sha):
    done = run([git_bash(), SCRIPT, repo, sha], work)
    check("a call without a folder exits with 2", done.returncode == 2, done.returncode)
    check("it prints the usage", done.stderr.startswith("usage: snapshot.sh "), done.stderr)


def main(work):
    repo = f"{work}/repo"
    os.makedirs(repo)
    git(repo, "init", "-q")
    git(repo, "config", "core.autocrlf", "false")
    # The first commit is not the head, so its case also shows that the copy is of the commit that the call names.
    works = commit(repo, 0)
    fails = commit(repo, 1)
    maven_works(work, repo, works)
    maven_fails(work, repo, fails)
    argument_missing(work, repo, works)
    no_maven_wrapper(work, repo)
    if FAILURES:
        print("\n".join(FAILURES))
        sys.exit(1)
    print("every case behaves")


if __name__ == "__main__":
    if len(sys.argv) != 2 or os.path.isdir(sys.argv[1]) and os.listdir(sys.argv[1]):
        sys.exit(__doc__)
    main(os.path.abspath(sys.argv[1]).replace(os.sep, "/"))
