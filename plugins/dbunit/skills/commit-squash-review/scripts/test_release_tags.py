"""Checks that range_facts.sh and verify_rewrite.sh see a release tag of every form, on a throwaway repository.

usage: test_release_tags.py <empty work dir>

Prints "every case behaves" and exits 0, or names the failing cases and exits 1. It runs the
scripts with Git's bash, which on Windows is not the bash on the PATH.
"""
import itertools
import json
import os
import subprocess
import sys

os.environ["GIT_CONFIG_GLOBAL"] = os.devnull  # no global Git setting, such as a hook or a signing key, reaches the test
for role in ("AUTHOR", "COMMITTER"):
    os.environ.update({f"GIT_{role}_NAME": "Jeff Jensen", f"GIT_{role}_EMAIL": "jeff@example.org", f"GIT_{role}_DATE": "1700000000 +0000"})

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "..", "..", "scripts"))
import dbunit_repository as repository  # noqa: E402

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
    """Returns the exit code of a script and the lines it printed about a tag or the default branch."""
    done = subprocess.run([git_bash(), os.path.join(HERE, name), repo, *args], capture_output=True, text=True, encoding="utf-8")
    return done.returncode, [line.strip() for line in done.stdout.splitlines()
                             if "is inside the range" in line or "no longer an ancestor" in line or "already on" in line and "STOP" in line]


def expect(name, actual, wanted):
    if actual != wanted:
        FAILURES.append(f"FAILED: {name}\n  expected {wanted}\n  but was  {actual}")


def with_other_tags(name, repo, *args):
    """Returns the same as script(), and the names of the other tags that the script printed."""
    done = subprocess.run([git_bash(), os.path.join(HERE, name), repo, *args], capture_output=True, text=True, encoding="utf-8")
    code, said = script(name, repo, *args)
    lines = done.stdout.splitlines()
    start = next((number for number, line in enumerate(lines) if line.startswith("other tags")), len(lines))
    return code, said + [line.strip() for line in itertools.takewhile(lambda line: line.startswith("  "), lines[start + 1:])]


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

    settings = os.path.join(repo, ".claude", "repository.json")
    os.makedirs(os.path.dirname(settings))
    git(repo, "tag", "REL_1_1_0", released)
    git(repo, "tag", "archive/old-main-2026-12", released)
    named = ["archive/old-main-2026-12"]
    for setting, wanted in (({"releaseTag": r"REL_(\d+)_(\d+)_(\d+)"}, (1, ["STOP: REL_1_1_0 is inside the range", *named])),
                            ({"releaseTag": r"REL-(\d+)_(\d+)_(\d+)"}, (2, [])), ({}, (2, [])), ({"released": False}, (0, ["REL_1_1_0", *named]))):
        with open(settings, "w", encoding="utf-8") as stream:
            json.dump(setting, stream)
        expect(f"a release inside the range stops the review, and another tag has its name there: {setting}", with_other_tags("range_facts.sh", repo, base, old), wanted)
    os.remove(settings)
    git(repo, "tag", "-d", "REL_1_1_0")
    git(repo, "tag", "v1.1.0-beta", released)
    named.append("v1.1.0-beta")
    tags = ("1.1.0", "lib-1.1.0", "v1.1.0")
    for tag in tags:
        git(repo, "tag", tag, released)
    expect("a release inside the range stops the review", with_other_tags("range_facts.sh", repo, base, old),
           (1, [f"STOP: {tag} is inside the range" for tag in tags] + named))
    expect("a release at the base is not inside the range", with_other_tags("range_facts.sh", repo, released, old), (0, []))
    with open(settings, "w", encoding="utf-8") as stream:
        stream.write('{"releaseTag": "v("}')
    expect("the review stops when it cannot tell which tags are releases", script("range_facts.sh", repo, base, old), (2, []))
    expect("the check of a rewrite stops then too", script("verify_rewrite.sh", repo, base, old, drops), (2, []))
    os.remove(settings)
    expect("a rewrite that drops a release fails", with_other_tags("verify_rewrite.sh", repo, base, old, drops),
           (1, [f"release tag {tag} is no longer an ancestor" for tag in tags] + named))
    expect("a rewrite after the release passes", with_other_tags("verify_rewrite.sh", repo, base, old, keeps), (0, []))

    for name in ("main", "master"):
        merged, clone = os.path.join(work, f"on-{name}"), os.path.join(work, f"clone-{name}")
        os.makedirs(merged)
        git(merged, "init", "-q", "-b", name)
        for i in range(3):
            git(merged, "commit", "-q", "--allow-empty", "-m", f"feat: Add {i}")
        git(work, "clone", "-q", merged, clone)
        git(clone, "switch", "-q", "-c", "work", "HEAD~1")
        code, said = script("range_facts.sh", clone, "HEAD~1", "work")
        expect(f"commits that are on the default branch {name} stop the review", (code, said), (1, [f"STOP: the head is already on {ref}" for ref in (name, f"origin/{name}")]))

    renamed, clone = os.path.join(work, "renamed"), os.path.join(work, "clone-renamed")
    os.makedirs(renamed)
    git(renamed, "init", "-q", "-b", "develop")
    git(renamed, "commit", "-q", "--allow-empty", "-m", "feat: Add 0")
    git(work, "clone", "-q", renamed, clone)
    git(renamed, "switch", "-q", "-c", "main")
    for i in (1, 2):
        git(renamed, "commit", "-q", "--allow-empty", "-m", f"feat: Add {i}")
    repository.refresh(clone)
    git(clone, "switch", "-q", "--no-track", "-c", "work", "origin/main")
    expect("commits that are on main stop the review, also after the default branch got that name on GitHub",
           script("range_facts.sh", clone, "HEAD~1", "work"), (1, ["STOP: the head is already on origin/main"]))
    git(clone, "commit", "-q", "--allow-empty", "-m", "feat: Add mine")
    expect("so do such commits below the own ones of a branch", script("range_facts.sh", clone, "HEAD~2", "work"),
           (1, ["STOP: the range has commits that are already on origin/main"]))
    expect("but not when only the base is on main", script("range_facts.sh", clone, "HEAD~1", "work"), (0, []))
    git(clone, "branch", "-q", "--no-track", "main", "origin/main")
    expect("a local main counts too", script("range_facts.sh", clone, "HEAD~2", "work"),
           (1, [f"STOP: the range has commits that are already on {ref}" for ref in ("main", "origin/main")]))


if __name__ == "__main__":
    if len(sys.argv) != 2 or os.path.isdir(sys.argv[1]) and os.listdir(sys.argv[1]):
        sys.exit(__doc__)
    main(os.path.abspath(sys.argv[1]))
    if FAILURES:
        print("\n".join(FAILURES))
        sys.exit(1)
    print("every case behaves")
