"""Compares the size of a branch with the limits of the free review services, so that a split comes in time.

usage: branch_size.py <repo dir> [--base <branch>] [--head <branch>] [--no-fetch]

It counts as GitHub does for a pull request: the added and the removed lines, and the files, since the fork point from
the base. The base is the default branch without --base, and the head is the checkout's HEAD without --head. Changes
without a commit do not count. It fetches every branch and tag first; when that fails, it asks, and --no-fetch goes on
without. A service can leave out some files, so its own count can be smaller.
"""
import argparse
import os
import subprocess
import sys

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..", "..", "scripts"))
from dbunit_repository import default_branch, refresh  # noqa: E402

LIMITS = (("Sourcery", 2500, "changed lines"), ("CodeRabbit", 100, "files"))


def git(repo, *args):
    """Returns what Git prints, and stops the script with the message of Git when it fails."""
    done = subprocess.run(["git", "-c", "log.showSignature=false", "-C", repo, *args], capture_output=True)
    if done.returncode:
        sys.exit(f"git {' '.join(args)} failed: {done.stderr.decode('utf-8', 'replace').strip()}")
    return done.stdout.decode("utf-8", "replace")


def base_ref(repo, base):
    """Returns the ref to compare with: the branch of that name on GitHub, or else the default branch."""
    return f"origin/{base}" if base else default_branch(repo)


def branch_size(repo, base, head):
    """Returns the changed lines and the files of a pull request from the head into the base."""
    fork = git(repo, "merge-base", base, head).strip()
    lines = files = 0
    # Unlike git diff, git diff-tree does not follow personal settings such as diff.external.
    for change in git(repo, "diff-tree", "-r", "-M", "--numstat", fork, head).splitlines():
        added, removed = change.split("\t")[:2]
        files += 1
        lines += sum(int(count) for count in (added, removed) if count != "-")  # "-" is a binary file
    return lines, files


def size_report(lines, files):
    """Returns the line with the size, and one for each limit that it passes."""
    counts = {"changed lines": lines, "files": files}
    report = [f"size:      {lines:,} changed lines in {files:,} files"]
    for service, limit, unit in LIMITS:
        if counts[unit] > limit:
            report.append(f"TOO LARGE: {service} skips a pull request with more than {limit:,} {unit}")
    if len(report) == 1:
        report[0] += " (" + ", ".join(f"{service} takes up to {limit:,} {unit}" for service, limit, unit in LIMITS) + ")"
    return report


def main(argv):
    parser = argparse.ArgumentParser(usage=__doc__, add_help=False)
    parser.add_argument("repo")
    parser.add_argument("--base")
    parser.add_argument("--head", default="HEAD")
    parser.add_argument("--no-fetch", action="store_true")
    args = parser.parse_args(argv)
    refresh(args.repo, args.no_fetch)
    base = base_ref(args.repo, args.base)
    lines, files = branch_size(args.repo, base, args.head)
    report = size_report(lines, files)
    print("\n".join(report))


if __name__ == "__main__":
    main(sys.argv[1:])
