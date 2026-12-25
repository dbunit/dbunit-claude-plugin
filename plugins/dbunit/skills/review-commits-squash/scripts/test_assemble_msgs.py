"""Checks the footer that assemble_msgs.py writes, on a throwaway repository.

usage: test_assemble_msgs.py <empty work dir>

Prints "every case behaves" and exits 0, or names the failing case and exits 1.
"""
import os
import subprocess
import sys

os.environ["GIT_CONFIG_GLOBAL"] = os.devnull  # no global Git setting, such as a hook or a signing key, reaches the test

HERE = os.path.dirname(os.path.abspath(__file__))
CLAUDE = "Co-Authored-By: Claude <noreply@anthropic.com>"
SESSION = "Claude-Session: https://example.org/session_"
MEMBERS = [
    f"feat: Add one\n\nRefs: 1\n{CLAUDE}\n{SESSION}1\n",
    f"feat: Extend one\n\nBREAKING-CHANGE: one\nRefs: 1\nRefs: 2\n{CLAUDE}\n{SESSION}2\n",
    f"docs: Describe two\n\n{SESSION}3\n",
    "docs: Describe three\n\nCo-Authored-By: B <b@example.org>\n",
]
BODIES = """@@@ duplicates 1 2
feat!: Add one

* Add it.
@@@ only-session 3
docs: Describe two
@@@ coauthor 3 4 +co
docs: Describe two and three
"""
EXPECTED = {
    "duplicates": f"feat!: Add one\n\n* Add it.\n\nBREAKING-CHANGE: one\nRefs: 1\nRefs: 2\n{CLAUDE}\n",
    "only-session": "docs: Describe two\n",
    "coauthor": "docs: Describe two and three\n\nCo-Authored-By: A <a@example.org>\n"
                "Co-Authored-By: B <b@example.org>\n",
}

work = os.path.abspath(sys.argv[1])
repo, messages = os.path.join(work, "repo"), os.path.join(work, "messages")
os.makedirs(repo)
os.makedirs(messages)


def git(*args):
    subprocess.run(["git", "-C", repo, *args], capture_output=True, text=True, encoding="utf-8", check=True)


git("init", "-q")
git("config", "user.name", "A")
git("config", "user.email", "a@example.org")
git("commit", "-q", "--allow-empty", "-m", "build: Start")
git("branch", "base")
for member in MEMBERS:
    git("commit", "-q", "--allow-empty", "-m", member)
git("branch", "tip")
with open(os.path.join(messages, "bodies.txt"), "w", encoding="utf-8", newline="\n") as stream:
    stream.write(BODIES)

environment = {key: value for key, value in os.environ.items() if key != "SQUASH_COAUTHOR"}
done = subprocess.run([sys.executable, "-I", "-X", "utf8", os.path.join(HERE, "assemble_msgs.py"), repo, messages],
                      env=environment, capture_output=True, text=True, encoding="utf-8")
failures = []
if done.returncode:
    failures.append(f"exit code {done.returncode}: {done.stdout}{done.stderr}")
for name, expected in EXPECTED.items():
    path = os.path.join(messages, f"{name}.txt")
    actual = None
    if os.path.exists(path):
        with open(path, encoding="utf-8") as stream:
            actual = stream.read()
    if actual != expected:
        failures.append(f"{name}: expected {expected!r}, got {actual!r}")
print("\n".join(failures) or "every case behaves")
sys.exit(1 if failures else 0)
