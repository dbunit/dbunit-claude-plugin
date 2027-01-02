"""Checks which steps verify_copy.sh runs, and on which files, on a throwaway repository.

usage: test_verify_copy.py <empty work dir>

Prints "every case behaves" and exits 0, or names the failing case and exits 1. It runs
verify_copy.sh with Git's bash, which on Windows is not the bash on the PATH.
"""
import json
import os
import re
import shutil
import subprocess
import sys

os.environ["GIT_CONFIG_GLOBAL"] = os.devnull  # no global Git setting, such as a hook or a signing key, reaches the test

HERE = os.path.dirname(os.path.abspath(__file__))


def run(args, cwd, env=None):
    return subprocess.run(args, cwd=cwd, env=env, capture_output=True, text=True, encoding="utf-8")


def git(repo, *args):
    done = run(["git", "-c", "user.name=Jeff Jensen", "-c", "user.email=jeff@example.org", *args], repo)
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


def write(path, text):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w", encoding="utf-8", newline="\n") as stream:
        stream.write(text)


def expect(name, actual, wanted):
    if actual != wanted:
        print(f"FAILED: {name}\n  expected {wanted}\n  but was  {actual}")
        sys.exit(1)


def verify(work, name, *steps, env=None, repo="repo", folder=None):
    """Returns the exit code, what the script says, and the step, the exit code, and the warnings of each status line."""
    folder = folder or work
    done = run([git_bash(), os.path.join(HERE, "verify_copy.sh"), os.path.join(work, repo), folder, name, *steps], work, env)
    status = os.path.join(folder, f"verify-{name}.status")
    lines = open(status, encoding="utf-8").read() if os.path.exists(status) else ""
    return done.returncode, done.stderr, re.findall(r"(?m)^(\S+) exit=(\d+) warnings=(\d+) ", lines)


def main(work):
    repo = os.path.join(work, "repo")
    write(os.path.join(repo, "a.txt"), "committed\n")
    write(os.path.join(repo, "gone.txt"), "x\n")
    write(os.path.join(repo, "kept.txt"), "x\n")
    write(os.path.join(repo, "größe.txt"), "committed\n")
    write(os.path.join(repo, "müll.txt"), "x\n")
    write(os.path.join(repo, "before.txt"), "the only file with this text\n")
    write(os.path.join(repo, "Lower.txt"), "a name that gets a lower case letter\n")
    write(os.path.join(repo, "upper.txt"), "a name that gets an upper case letter\n")
    write(os.path.join(repo, "untracked.txt"), "a file that Git no longer tracks\n")
    write(os.path.join(repo, "part", "sub", "one.txt"), "a file in a folder that becomes a file\n")
    write(os.path.join(repo, "-n", "-x.txt"), "committed\n")
    write(os.path.join(repo, "-n", "-gone.txt"), "x\n")
    if os.name != "nt":  # Windows has no mode, and its Git makes a link only when the user may
        write(os.path.join(repo, "run.sh"), "a script that nobody can run yet\n")
        for name, target in (("link", "kept.txt"), ("was-link", "kept.txt"), ("folder-link", "part")):
            os.symlink(target, os.path.join(repo, name))
    git(repo, "init", "-q")
    git(repo, "add", "-A")
    git(repo, "-c", "commit.gpgsign=false", "commit", "-q", "-m", "chore: Base")
    write(os.path.join(repo, "a.txt"), "changed\n")
    os.remove(os.path.join(repo, "gone.txt"))
    write(os.path.join(repo, "größe.txt"), "changed\n")
    os.remove(os.path.join(repo, "müll.txt"))
    write(os.path.join(repo, "-n", "-x.txt"), "changed\n")
    os.remove(os.path.join(repo, "-n", "-gone.txt"))
    write(os.path.join(repo, "-new", "-y.txt"), "new\n")
    git(repo, "add", "-A", "./-new")
    if os.name != "nt":
        os.chmod(os.path.join(repo, "run.sh"), 0o755)
        for name in ("link", "was-link", "folder-link"):
            os.remove(os.path.join(repo, name))
        os.symlink("a.txt", os.path.join(repo, "link"))
        os.symlink("-n", os.path.join(repo, "folder-link"))
        write(os.path.join(repo, "was-link"), "a file now\n")
    git(repo, "mv", "before.txt", "after.txt")
    git(repo, "mv", "Lower.txt", "lower.txt")
    git(repo, "mv", "upper.txt", "Upper.txt")
    shutil.rmtree(os.path.join(repo, "part"))
    write(os.path.join(repo, "part"), "a file now\n")
    git(repo, "add", "-A", "part")
    git(repo, "rm", "-q", "--cached", "untracked.txt")

    code, said, steps = verify(work, "none")
    expect("without steps and without the setting, it stops and names the setting", (code, "tipChecks" in said, steps), (1, True, []))
    expect("the steps it gets run, on the changed files", verify(work, "given", "changed=grep -q changed a.txt", "gone=test -e gone.txt")[2],
           [("changed", "0", "0"), ("gone", "1", "0")])
    expect("so they do on files whose name is not ASCII", verify(work, "names", "changed=grep -q changed größe.txt", "gone=test -e müll.txt")[2],
           [("changed", "0", "0"), ("gone", "1", "0")])
    expect("so they do on a file whose name starts with a dash, also in a new folder",
           verify(work, "dash", "changed=grep -q changed ./-n/-x.txt", "gone=test -e ./-n/-gone.txt", "new=test -e ./-new/-y.txt")[2],
           [("changed", "0", "0"), ("gone", "1", "0"), ("new", "0", "0")])
    expect("the copy has a renamed file only under its new name", verify(work, "renamed", "new=test -e after.txt", "old=test -e before.txt")[2],
           [("new", "0", "0"), ("old", "1", "0")])
    expect("so it has one whose new name differs only in case, which only a file system such as that of Windows can get wrong",
           verify(work, "case", "lower=ls | grep -qx lower.txt", "upper=ls | grep -qx Upper.txt")[2], [("lower", "0", "0"), ("upper", "0", "0")])
    expect("a folder that became a file is a file in the copy", verify(work, "part", "file=test -f part")[2], [("file", "0", "0")])
    expect("the copy leaves out a file that Git no longer tracks, which the working tree still has",
           (os.path.exists(os.path.join(repo, "untracked.txt")), verify(work, "untracked", "there=test -e untracked.txt")[2]), (True, [("there", "1", "0")]))
    if os.name != "nt":
        expect("a changed link is a link in the copy, and a file that was a link is a file, so the file that they pointed to stays",
               verify(work, "links", "link=test \"$(readlink link)\" = a.txt", "folder=test \"$(readlink folder-link)\" = -n",
                      "file=test -f was-link -a ! -L was-link", "target=grep -qx x kept.txt")[2],
               [("link", "0", "0"), ("folder", "0", "0"), ("file", "0", "0"), ("target", "0", "0")])
        expect("a script that became executable is so in the copy", verify(work, "mode", "run=test -x run.sh")[2], [("run", "0", "0")])
    folder = os.path.join(work, "4x")  # tar reads the \4 of the Windows path as a character
    for path in (folder.replace(os.sep, "/"), folder):
        expect(f"a file that nobody changed is in the copy, with the work folder {path}", verify(work, "kept", "kept=test -e kept.txt", folder=path)[2],
               [("kept", "0", "0")])
    os.makedirs(os.path.join(work, "empty"))
    git(os.path.join(work, "empty"), "init", "-q")
    write(os.path.join(work, "lenient-tar.sh"), "tar() { cat > /dev/null; }\n")
    lenient = dict(os.environ, BASH_ENV=os.path.join(work, "lenient-tar.sh").replace(os.sep, "/"))
    for case, env in (("without a copy", None), ("without a copy, and with a tar that accepts an empty archive", lenient)):
        write(os.path.join(work, "verify-empty.status"), "old exit=0 warnings=0 12:00:00\ndone\n")
        code, said, steps = verify(work, "empty", "check=true", repo="empty", env=env)
        expect(f"{case}, no check runs, and no status of an earlier run stays", (code, "so no check ran" in said, steps), (1, True, []))
    small = os.path.join(work, "small")  # without a folder that became a file, which stops the script too when it is still there
    names = ("changed-1.txt", "changed-2.txt", "gone-1.txt", "gone-2.txt")
    for name in names:
        write(os.path.join(small, name), "committed\n")
    git(small, "init", "-q")
    git(small, "add", "-A")
    git(small, "-c", "commit.gpgsign=false", "commit", "-q", "-m", "chore: Base")
    for name in names[:2]:
        write(os.path.join(small, name), "changed\n")
    for name in names[2:]:
        os.remove(os.path.join(small, name))
    for case, stub in (("copy a changed file", 'tar() { case "$*" in *-T*) return 1;; esac; command tar "$@"; }'), ("delete a file that is not the last one", 'rm() { case "$*" in *gone-1.txt) return 1;; esac; command rm "$@"; }'),
                       ("list the deleted files", 'git() { case "$*" in *filter=D*) return 1;; esac; command git "$@"; }'),
                       ("list the changed files", 'git() { case "$*" in *filter=d*) return 1;; esac; command git "$@"; }')):
        write(os.path.join(work, "stub.sh"), stub + "\n")
        env = dict(os.environ, BASH_ENV=os.path.join(work, "stub.sh").replace(os.sep, "/"))
        code, said, steps = verify(work, "stale", "check=true", repo="small", env=env)
        expect(f"when it cannot {case}, no check runs on the committed ones", (code, "so no check ran" in said, steps), (1, True, []))
    checks = {"write": "echo \"a  b\" > made.txt && echo 'x.java:1: warning: no comment'", "read": "grep -q 'a  b' made.txt", "input": "cat", "fail": "exit 3"}
    write(os.path.join(repo, ".claude", "repository.json"), json.dumps({"tipChecks": checks}))
    expect("without steps, those of the setting run, in their order", verify(work, "setting")[2],
           [("write", "0", "1"), ("read", "0", "0"), ("input", "0", "0"), ("fail", "3", "0")])
    expect("the steps it gets replace those of the setting", verify(work, "both", "only=true")[2], [("only", "0", "0")])
    write(os.path.join(work, "old-bash.sh"), "enable -n mapfile\n")
    old_bash = dict(os.environ, BASH_ENV=os.path.join(work, "old-bash.sh").replace(os.sep, "/"))
    expect("those of the setting run too in a Bash without mapfile, as macOS has it", verify(work, "old-bash", env=old_bash)[2],
           [("write", "0", "1"), ("read", "0", "0"), ("input", "0", "0"), ("fail", "3", "0")])
    print("every case behaves")


if __name__ == "__main__":
    if len(sys.argv) != 2 or os.path.isdir(sys.argv[1]) and os.listdir(sys.argv[1]):
        sys.exit(__doc__)
    main(os.path.abspath(sys.argv[1]))
