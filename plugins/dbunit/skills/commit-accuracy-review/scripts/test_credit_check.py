"""Checks credit_check.py on a throwaway repository.

usage: test_credit_check.py <empty work dir>

Prints "every case behaves" and exits 0, or names the failing case and exits 1. It runs the check
with --offline, or with a stand-in for the GitHub CLI, so it needs no GitHub access.
"""
import contextlib
import io
import json
import os
import re
import subprocess
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import credit_check  # noqa: E402

os.environ["GIT_CONFIG_GLOBAL"] = os.devnull  # no global Git setting, such as a hook or a signing key, reaches the test

SCRIPT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "credit_check.py")
CHANGES = "src/changes/changes.xml"
JEFF = ("Jeff Jensen", "jeff@example.org")
CONTRIB = ("A Contributor", "111+contrib@users.noreply.github.com")
JACOB = ("Jacob", "222+jacob@users.noreply.github.com")
CASED = ("Cased Author", "333+casedauthor@users.noreply.github.com")
CLAUDE = ("Claude", "noreply@anthropic.com")
STRANGER = ("Stranger", "stranger@example.org")
BOT = ("github-actions[bot]", "41898282+github-actions[bot]@users.noreply.github.com")
GITHUB_USERS = ("jeffjensen", "contrib", "jacob", "earlier", "MixedCase", "CasedAuthor")
POM = """<project>
  <developers>
    <developer>
      <id>jeffjensen</id>
      <name>Jeff Jensen</name>
    </developer>
  </developers>
</project>
"""


def run(args, cwd, env=None):
    return subprocess.run(args, cwd=cwd, env=env, capture_output=True, text=True, encoding="utf-8")


def git(repo, *args, env=None):
    done = run(["git", *args], repo, env)
    if done.returncode:
        sys.exit(f"git {' '.join(args)} failed: {done.stderr}")
    return done.stdout.strip()


def write(repo, path, content):
    full = os.path.join(repo, path)
    os.makedirs(os.path.dirname(full) or repo, exist_ok=True)
    with open(full, "w", encoding="utf-8", newline="\n") as stream:
        stream.write(content)


ACTIONS = []


def action(issue, dev, due_to):
    ACTIONS.append(f'<action dev="{dev}" type="fix" issue="{issue}" system="github" due-to="{due_to}">\n'
                   f"Fix {issue}.\n</action>\n")


def bot_action(text):
    ACTIONS.append(f'<action dev="dependabot" type="update" due-to="Dependabot">{text}</action>\n')


def commit(repo, author, message, code=None):
    write(repo, CHANGES, "<document>\n<release>\n" + "".join(ACTIONS) + "</release>\n</document>\n")
    if code:
        write(repo, "Code.java", code)
    git(repo, "add", "-A")
    env = dict(os.environ, GIT_AUTHOR_NAME=author[0], GIT_AUTHOR_EMAIL=author[1],
               GIT_COMMITTER_NAME=JEFF[0], GIT_COMMITTER_EMAIL=JEFF[1])
    git(repo, "commit", "-q", "--allow-empty", "-m", message, env=env)


def problems(repo, base, *options):
    done = run([sys.executable, "-I", "-X", "utf8", SCRIPT, repo, base, "HEAD", "--offline", *options], repo)
    found = set(re.findall(r"^(CREDIT|UNKNOWN) +\S+ issue=(\d+)", done.stdout, re.M))
    return done, found


def online(repo, base, permissions, assignees):
    """Runs the check with a stand-in for the GitHub CLI, and returns what it prints.

    permissions maps a login to its permission, and assignees maps an issue to its assignees. GitHub
    does not answer for a login or an issue that is missing, nor for a user not in GITHUB_USERS.
    """
    def answer(*args):
        if args[0] == "api" and args[1].startswith("users/"):
            name = args[1].split("/")[1]
            return next((f"{x}\n" for x in GITHUB_USERS if x.lower() == name.lower()), None)
        if args[0] == "api":
            return permissions.get(args[1].split("/")[4])
        logins = assignees.get(args[2])
        return None if logins is None else json.dumps({"assignees": [{"login": x} for x in logins]})

    real, credit_check.gh = credit_check.gh, answer
    out = io.StringIO()
    try:
        with contextlib.redirect_stdout(out):
            credit_check.main([repo, base, "HEAD", "--gh-repo", "dbunit/example"])
    finally:
        credit_check.gh = real
    return out.getvalue()


def lines_of(out, issue):
    return re.findall(rf"^(?:CREDIT|UNKNOWN) +\S+ issue={issue} .*$", out, re.M)


def assignee_lines(out, issue):
    return re.findall(rf"^(?:ASSIGNEE|UNKNOWN) +issue {issue}: .*$", out, re.M)


def clean(found, issue):
    return all(number != issue for _, number in found)


def expect(name, ok, detail=""):
    if not ok:
        print(f"FAILED: {name}\n{detail}")
        sys.exit(1)


def main(work):
    repo = os.path.join(work, "repo")
    os.makedirs(repo)
    git(repo, "init", "-q")
    git(repo, "config", "core.autocrlf", "false")
    write(repo, "pom.xml", POM)
    action("100", "jeffjensen", "jeffjensen")
    action("11", "jeffjensen", "earlier")
    action("12", "jeffjensen", "Jeff Jensen")
    action("13", "jeffjensen", "An Earlier Person")
    ACTIONS.append('<action dev="jeffjensen" type="fix" issue="14" due-to="earlier">Old tracker.</action>\n')
    action("17", "jeffjensen", "no-such-user")
    action("18", "jeffjensen", "mixedcase")
    action("20", "jeffjensen", "CasedAuthor")
    commit(repo, JEFF, "chore: Base")
    base = git(repo, "rev-parse", "HEAD")

    action("1", "jeffjensen", "contrib")
    commit(repo, CONTRIB, "fix: One\n\nRefs: 1")
    action("2", "contrib", "contrib")
    commit(repo, CONTRIB, "fix: Two\n\nRefs: 2")
    action("3", "jeffjensen", "jacob")
    commit(repo, JACOB, "fix: Three\n\nRefs: 3")
    action("4", "jeffjensen", "jeffjensen")
    commit(repo, CLAUDE, "fix: Four\n\nRefs: 4")
    commit(repo, CONTRIB, "fix: Five and seven\n\nRefs: 5\nRefs: 7", code="class Code {}\n")
    action("5", "jeffjensen", "contrib")
    action("7", "jeffjensen", "jeffjensen")
    commit(repo, JEFF, "fix: Record five and seven at the bottom")
    action("8", "jeffjensen", "stranger")
    commit(repo, STRANGER, "fix: Eight\n\nRefs: 8")
    for issue in ("19", "20"):
        action(issue, "jeffjensen", "casedauthor")
        commit(repo, CASED, f"fix: Cased {issue}\n\nRefs: {issue}")
    for issue in ("11", "12", "13", "14", "17", "18"):
        action(issue, "jeffjensen", "contrib")
        commit(repo, CONTRIB, f"fix: More for {issue}\n\nRefs: {issue}")
    ACTIONS.append('<action dev="jeffjensen" type="fix" due-to="stranger">No issue.</action>\n')
    commit(repo, STRANGER, "fix: Without an issue")
    action("16", "jeffjensen", "contrib")
    commit(repo, CONTRIB, "fix: Sixteen\n\nRefs: 16")
    action("16", "jeffjensen", "stranger")
    commit(repo, STRANGER, "fix: More for sixteen\n\nRefs: 16")
    bot_action("Update a from 1 to 2 (#9).")
    commit(repo, BOT, "build(deps): Bump a from 1 to 2")
    bot_action("Update b from 1 to 2 (#10).")
    commit(repo, JEFF, "build(deps): Bump b from 1 to 2")

    done, found = problems(repo, base, "--committers", "jeffjensen,jacob")
    expect("the check exits 1 on a problem", done.returncode == 1, done.stdout + done.stderr)
    expect("a contributor without push rights is due-to, and the committer is dev",
           clean(found, "1"), done.stdout)
    expect("a contributor without push rights is not dev", ("CREDIT", "2") in found, done.stdout)
    expect("a committer who wrote the change is dev", ("CREDIT", "3") in found, done.stdout)
    expect("a commit Claude wrote counts as its committer's", clean(found, "4"), done.stdout)
    expect("an action placed by a later commit credits the commit that references its issue",
           clean(found, "5") and ("CREDIT", "7") in found, done.stdout)
    expect("a name with no login is reported", ("UNKNOWN", "8") in found, done.stdout)
    expect("the base's actions are not checked", clean(found, "100"), done.stdout)
    expect("an action of the Dependabot changelog workflow that a bot wrote is not checked",
           "github-actions[bot]" not in done.stdout, done.stdout)
    expect("an action in the Dependabot format that a person wrote is still checked",
           re.search(r"^CREDIT +\S+ issue=\? \(owner \w+ Jeff Jensen\)", done.stdout, re.M) is not None,
           done.stdout)

    done, found = problems(repo, base)
    expect("offline, dev may be the author or the committer",
           clean(found, "2") and clean(found, "3"), done.stdout)
    expect("offline, due-to is still checked", ("CREDIT", "7") in found, done.stdout)

    pushers = {"jeffjensen": "admin", "jacob": "write"}
    out = online(repo, base, {**pushers, "contrib": "read"}, {})
    expect("GitHub tells who can push",
           not lines_of(out, "1") and "dev contrib, expected jeffjensen" in "".join(lines_of(out, "2"))
           and "dev jeffjensen, expected jacob" in "".join(lines_of(out, "3")), out)
    out = online(repo, base, {}, {})
    expect("without an answer about the author's permission, neither dev is called wrong",
           all(line.startswith("UNKNOWN") for issue in "123" for line in lines_of(out, issue))
           and all(len(lines_of(out, issue)) == 1 for issue in "123"), out)
    expect("without an answer, the login of an author who also committed the change is still right",
           not lines_of(out, "4"), out)
    expect("without an answer, a wrong due-to is still reported",
           "due-to jeffjensen, expected contrib" in "".join(lines_of(out, "7")), out)

    permissions = {**pushers, "contrib": "read"}
    out = online(repo, base, permissions, {"1": ["contrib"], "2": ["jacob"], "11": ["contrib", "earlier"],
                                           "12": ["contrib", "jeffjensen"], "14": ["contrib"]})
    expect("an issue assigned to the author of its action is right", not assignee_lines(out, "1"), out)
    expect("a wrong assignee is reported with the command that fixes it",
           "--add-assignee contrib --remove-assignee jacob" in "".join(assignee_lines(out, "2")), out)
    expect("the issue keeps an assignee whom an action of the base credits",
           not assignee_lines(out, "11"), out)
    expect("a name in an action of the base counts as the login that the pom.xml gives it",
           not assignee_lines(out, "12"), out)
    expect("an action of the base for another issue tracker credits nobody on GitHub",
           not assignee_lines(out, "14"), out)
    expect("the base's actions are checked only for their assignees, not for dev and due-to",
           not lines_of(out, "100") and not assignee_lines(out, "100"), out)
    out = online(repo, base, permissions, {"11": ["earlier"], "13": ["contrib", "former"]})
    expect("only the missing assignee is added",
           assignee_lines(out, "11")[0].endswith("--add-assignee contrib"), out)
    expect("a name without a login in an action of the base may be any of the assignees",
           assignee_lines(out, "13") == ["UNKNOWN  issue 13: contrib, former; found no login for An Earlier Person, "
                                         "so check the assignees by hand"], out)
    out = online(repo, base, permissions, {"17": ["contrib", "former"], "18": ["MixedCase", "contrib"]})
    expect("a name in an action of the base that no GitHub user has may be any of the assignees",
           assignee_lines(out, "17") == ["UNKNOWN  issue 17: contrib, former; found no login for no-such-user, "
                                         "so check the assignees by hand"], out)
    expect("a login in an action of the base counts as GitHub writes it, whatever its case",
           not assignee_lines(out, "18"), out)
    out = online(repo, base, permissions, {"13": ["contrib"], "17": ["contrib"], "18": ["contrib"]})
    expect("an earlier name without a login is reported even when the other assignees are right",
           assignee_lines(out, "13") == ["UNKNOWN  issue 13: contrib; found no login for An Earlier Person, "
                                         "so check the assignees by hand"]
           and assignee_lines(out, "17") == ["UNKNOWN  issue 17: contrib; found no login for no-such-user, "
                                             "so check the assignees by hand"], out)
    expect("the command adds a login as GitHub writes it",
           assignee_lines(out, "18")[0].endswith("--add-assignee MixedCase"), out)
    out = online(repo, base, permissions, {"19": ["CasedAuthor"], "20": ["CasedAuthor"]})
    expect("an assignee is the author of the action, whatever the case of the login",
           not assignee_lines(out, "19") and not assignee_lines(out, "20"), out)
    out = online(repo, base, permissions, {"20": []})
    expect("the command adds an author whom two actions credit in different case only once",
           assignee_lines(out, "20")[0].endswith("20 -R dbunit/example --add-assignee CasedAuthor"), out)

    out = online(repo, base, permissions, {"16": ["contrib", "stranger-login"]})
    expect("an author without a login may be any of the assignees",
           assignee_lines(out, "16") == ["UNKNOWN  issue 16: contrib, stranger-login; found no login for Stranger, "
                                         "so check the assignees by hand"], out)
    out = online(repo, base, permissions, {"16": ["contrib"]})
    expect("without another assignee there is nothing to check", not assignee_lines(out, "16"), out)
    out = online(repo, base, permissions, {"8": ["contrib"]})
    expect("the assignees are checked when no author of the issue has a login",
           assignee_lines(out, "8") == ["UNKNOWN  issue 8: contrib; found no login for Stranger, "
                                        "so check the assignees by hand"], out)
    out = online(repo, base, permissions, {"8": [], "16": ["contrib"]})
    expect("the line of an author without a login asks for a check of the assignees",
           not assignee_lines(out, "8") and all(
               len(lines_of(out, issue)) == 1 and lines_of(out, issue)[0].endswith(
                   "; check dev, due-to, and the assignees by hand") for issue in ("8", "16")), out)
    expect("without an issue there are no assignees to check",
           re.search(r"^UNKNOWN +\S+ issue=\? .*; check dev and due-to by hand$", out, re.M) is not None, out)

    git(repo, "rm", "-q", "src/changes/changes.xml")
    git(repo, "commit", "-q", "-m", "docs: Drop the changelog", env=dict(os.environ, GIT_AUTHOR_NAME="Jeff Jensen",
        GIT_AUTHOR_EMAIL="jeff@example.org", GIT_COMMITTER_NAME="Jeff Jensen", GIT_COMMITTER_EMAIL="jeff@example.org"))
    done = run([sys.executable, "-I", "-X", "utf8", SCRIPT, repo, base, "HEAD", "--offline"], repo)
    expect("a branch without a changes.xml has nothing to check, and the script says so",
           done.returncode == 1 and "HEAD has no changes.xml" in done.stderr, done.stdout + done.stderr)

    write(repo, "docs/changes.xml", '<document>\n<release>\n<action dev="jeffjensen" type="fix" issue="30" due-to="jeffjensen">\n'
                                    "Fix 30.\n</action>\n</release>\n</document>\n")
    git(repo, "add", "docs")
    git(repo, "commit", "-q", "-m", "fix: Thirty\n\nRefs: 30", env=dict(os.environ, GIT_AUTHOR_NAME=CONTRIB[0], GIT_AUTHOR_EMAIL=CONTRIB[1],
                                                                          GIT_COMMITTER_NAME=JEFF[0], GIT_COMMITTER_EMAIL=JEFF[1]))
    write(repo, ".claude/repository.json", '{"changelog": "docs/changes.xml"}')
    done, found = problems(repo, "HEAD~1")
    expect("the check reads the changes.xml that the setting names", ("CREDIT", "30") in found, done.stdout + done.stderr)
    write(repo, ".claude/repository.json", '{"changelog": "doc/changes.xml"}')
    done = run([sys.executable, "-I", "-X", "utf8", SCRIPT, repo, "HEAD~1", "HEAD", "--offline"], repo)
    expect("without the file that the setting names, the script names both, and does not say that the check does not apply",
           done.returncode == 1 and "HEAD has no doc/changes.xml, which the changelog setting names, so the script checked no credit" in done.stderr
           and "does not apply" not in done.stderr, done.stdout + done.stderr)
    write(repo, ".claude/repository.json", '{"changelog": "docs/changes.xml"}')
    done = run([sys.executable, "-I", "-X", "utf8", SCRIPT, repo, "HEAD~2", "HEAD~1", "--offline"], repo)
    expect("the script looks for that file at the head of the range, not at HEAD",
           done.returncode == 1 and "HEAD~1 has no docs/changes.xml, which the changelog setting names" in done.stderr, done.stdout + done.stderr)
    print("every case behaves")


if __name__ == "__main__":
    if len(sys.argv) != 2:
        sys.exit(__doc__)
    main(os.path.abspath(sys.argv[1]))
