"""Proves every rule of check_rules.py: each fires on a commit that breaks it, and none fires on
a commit that follows them all.

usage: test_check_rules.py <empty work dir>

It builds a throwaway git repository in <work dir> with a good and a bad branch, one with the
sources in a module, one with renamed classes, one with paths that are not ASCII, and one with
paths that have a space, runs check_rules.py on each and prints what is missing or unexpected.
Exit 0 means every rule behaved. Run it after every change to check_rules.py, and give a new rule a bad and a good case.
"""
import json
import os
import re
import shutil
import subprocess
import sys
import time

os.environ["GIT_CONFIG_GLOBAL"] = os.devnull  # no global Git setting, such as a hook or a signing key, reaches the test

here = os.path.dirname(os.path.abspath(__file__))
checker = os.path.join(here, "check_rules.py")
CLAUDE_MD = """- Commit Messages:
  - **Commit Types:** `feat:`, `fix:`, `docs:`, `refactor:`, `test:`, `build:`, `ci:`, `perf:`, `release:`
  - **Scopes:** `h2`, `ai`, `annotations`, `assertion`, `pom`, `ci`, `database`, `dataset`, `junit`, `site`, `util`
"""
root = sys.argv[1]
repo = os.path.join(root, "repo%d" % time.time())
os.makedirs(repo)
def g(*a): return subprocess.run(["git", "-C", repo, *a], capture_output=True, text=True, check=True).stdout
def w(path, text, mode="w"):
    p = os.path.join(repo, path); os.makedirs(os.path.dirname(p), exist_ok=True)
    with open(p, mode, encoding="utf-8", newline="") as f: f.write(text)
def commit(msg): g("add", "-A"); g("-c", "core.autocrlf=false", "commit", "-q", "--allow-empty", "-m", msg)
def plant(path, data):
    """Stages the bytes as the blob of path with no conversion; the working tree never sees it."""
    sha = subprocess.run(["git", "-C", repo, "hash-object", "-w", "--no-filters", "--stdin"], input=data,
                         capture_output=True, check=True).stdout.decode().strip()
    g("update-index", "--add", "--cacheinfo", f"100644,{sha},{path}")
ATTRIBUTES = b"* text=auto\n*.bat text eol=crlf\n*.csv -text\n"
g("init", "-q"); g("config", "user.name", "T"); g("config", "user.email", "t@t"); g("config", "core.autocrlf", "false")
w("CLAUDE.md", CLAUDE_MD)
CX = '''<?xml version="1.0"?>
<document xmlns="http://maven.apache.org/changes/2.0.0">
  <body>
    <release version="1.0" date="TBD" description="x">
%s    </release>
  </body>
</document>
'''
ACT = '      <action dev="d" type="fix" issue="%s" system="github" due-to="d">\n          %s\n      </action>\n'
w("src/changes/changes.xml", CX % (ACT % ("1", "Old one.") + ACT % ("2", "Old two.")))
POM = '''<?xml version="1.0" encoding="ISO-8859-1"?>
<project xmlns="http://maven.apache.org/POM/4.0.0">
  <version>%s</version>
  <properties>
    <project.build.outputTimestamp>%s</project.build.outputTimestamp>
    <libVersion>%s</libVersion>
  </properties>
</project>
'''
OLD_TIME, NEW_TIME = "2026-01-01T00:00:00Z", "2026-02-01T00:00:00Z"
w("pom.xml", POM % ("1.0-SNAPSHOT", OLD_TIME, "1"))
w("src/main/java/a/Old.java", "package a;\n")
commit("build: Start")
base = g("rev-parse", "HEAD").strip()
def run(head, *options):
    out = os.path.join(root, "out.json")
    subprocess.run([sys.executable, "-I", "-X", "utf8", checker, repo, base, head, "--json", out, *options], capture_output=True)
    with open(out, encoding="utf-8") as f:
        hits = json.load(f)["hits"]
    return {rule: len(found) for rule, found in hits.items()}
# ---- good branch
g("checkout", "-q", "-b", "good")
w("src/main/java/a/Good.java", '''package a;

/**
 * Holds a value.
 */
public class Good
{
    private static final org.slf4j.Logger LOG = org.slf4j.LoggerFactory.getLogger(Good.class);

    /**
     * Returns the value.
     *
     * @return The value.
     */
    public int value(int x)
    {
        if (x == 1)
        {
            return 1;
        }
        else
        {
            return 2;
        }
    }

    @Override
    public String toString()
    {
        return "g";
    }
}
''')
w("src/test/java/a/GoodTest.java", '''package a;

import org.junit.jupiter.api.Test;

class GoodTest
{
    @Test
    void testValue_one_isOne()
    {
        assertThat(1).as("The value must be one,"
                + " always.").isEqualTo(1);
        assertThat(2).as("Formatted %s.", "x").isEqualTo(2);
        assertThat(3).as(message()).isEqualTo(3);
    }

    @Nested
    class Inner
    {
        @Test
        void testInner_nested_isChecked()
        {
        }
    }

    static class Fixture
    {
        @Test
        void anyName()
        {
        }

        @Nested
        class NestedFixture
        {
            @Test
            void alsoAnyName()
            {
            }
        }
    }
}
''')
w("src/changes/changes.xml", CX % (ACT % ("1", "Old one, reworded.") + ACT % ("2", "Old two.") + ACT % ("3", "New three.")))
w("src/site/asciidoc/p.adoc", "|===\n|a |b\n|link:other.html[x]\n|===\n")
w("src/main/java/a/IdentityRef.java", '''package a;

/**
 * Refers to a value by identity.
 */
final class IdentityRef
{
    private final Object value;

    IdentityRef(Object value)
    {
        this.value = value;
    }

    /**
     * {@inheritDoc}
     */
    @Override
    public boolean equals(Object other)
    {
        return other instanceof IdentityRef && ((IdentityRef) other).value == value;
    }

    /**
     * {@inheritDoc}
     */
    @Override
    public int hashCode()
    {
        return System.identityHashCode(value);
    }
}
''')
w("src/main/java/a/WeakHolder.java", '''package a;

/**
 * Holds a value weakly.
 */
final class WeakHolder extends java.lang.ref.WeakReference<Object>
{
    WeakHolder(Object value)
    {
        super(value);
    }
}
''')
commit("""feat(dataset): Add the good value

Why the change is needed, wrapped at seventy-two characters or fewer
in a short paragraph.

* Add Good, which returns the value.
* Add its test, which checks it with a long bullet that wraps onto a
  second line indented by two spaces.

BREAKING-CHANGE: none really, but the subject has the bang
Refs: 3
Co-Authored-By: Claude <noreply@anthropic.com>
Reviewed-by: https://example.org/reviews/0123456789012345678901234567890123456789
""".replace("feat(dataset):", "feat(dataset)!:"))
w("src/changes/changes.xml", '''<?xml version="1.0"?>
<document xmlns="http://maven.apache.org/changes/2.0.0">
  <body>
    <release version="1.0" date="TBD" description="x">
''' + ACT % ("1", "Old one, reworded.") + ACT % ("3", "New three.") + '''    </release>
    <release version="0.9" date="Jan 1, 2026" description="y">
''' + ACT % ("2", "Old two.") + '''    </release>
  </body>
</document>
''')
commit("docs(site): Move an entry to the 0.9 release\n\nCo-Authored-By: X <x@x>\n")
# CRs that git leaves as they are: a cmd.exe script under text=auto, a -text file, and content
# with a lone CR, which git's heuristic calls binary.
plant(".gitattributes", ATTRIBUTES)
plant("tools/run.cmd", b"@echo off\r\necho run\r\n")
plant("src/test/resources/a/rows.csv", b"ID,NAME\r\n1,a\r\n")
plant("src/test/resources/a/lone-cr.txt", b"one\rtwo\r\nthree\r\n")
g("-c", "core.autocrlf=false", "commit", "-q", "-m", "build: Add the line ending attributes\n\nCo-Authored-By: X <x@x>\n")
# A Dependabot commit and the changelog workflow's record keep their generators' format.
BUMP = ("build(deps): bump lib from 1 to 2\n\nBumps [lib](https://example.org/lib) from 1 to 2.\n"
        "- [Commits](https://example.org/lib/commits)\n\n---\nupdated-dependencies:\n"
        "- dependency-name: lib\n  dependency-version: '2'\n\nSigned-off-by: dependabot[bot] <support@github.com>\n")
w("pom.xml", POM % ("1.0-SNAPSHOT", OLD_TIME, "2"))
g("add", "pom.xml")
g("-c", "core.autocrlf=false", "commit", "-q", "--author=dependabot[bot] <49699333+dependabot[bot]@users.noreply.github.com>", "-m", BUMP)
with open(os.path.join(repo, "src/changes/changes.xml"), encoding="utf-8") as f:
    recorded = f.read().replace("    </release>\n", '      <action dev="dependabot" type="update" due-to="Dependabot">'
                                "Update maven dependency lib from 1 to 2 (#5).</action>\n    </release>\n", 1)
w("src/changes/changes.xml", recorded)
g("add", "src/changes/changes.xml")
g("-c", "core.autocrlf=false", "commit", "-q", "--author=github-actions[bot] <41898282+github-actions[bot]@users.noreply.github.com>",
  "-m", "docs(changes): record Dependabot update for lib [skip ci]")
# A pom change that keeps the SNAPSHOT version needs no new build timestamp; a release prep does.
snapshot = run("good")
w("pom.xml", POM % ("1.0", NEW_TIME, "2"))
g("add", "pom.xml")
g("-c", "core.autocrlf=false", "commit", "-q", "-m", "release: Prep 1.0\n\nCo-Authored-By: X <x@x>\n")
good = run("good")
# ---- bad branch
g("checkout", "-q", "-b", "bad", base)
w("src/main/java/a/LoaderSupport.java", '''package a;

/** Loads. */
public class LoaderSupport
{
}
''')
w("src/main/java/a/BadUtils.java", '''package a;

public final class BadUtils
{
    private int count;
    private static final org.slf4j.Logger LOG = org.slf4j.LoggerFactory.getLogger(BadUtils.class);

    public int value(int x)
    {

        if (x != 1)
        {
            return 1;
        }
        else
        {
            return 2;
        }
    }
}
''')
w("src/test/java/a/BadTest.java", '''package a;

import org.junit.Test;
import static org.junit.Assert.assertEquals;

class BadTest
{
    @org.junit.jupiter.api.Test
    void valueIsOne()
    {
        assertThat(1).as("no period").isEqualTo(1);
    }

    @Nested
    class Inner
    {
        @Test
        void innerBadName()
        {
        }
    }
}
''')
w("src/test/java/a/DbThing.java", "package a;\nclass DbThing\n{\n    @Test\n    void testA_b_c()\n    {\n    }\n}\n")
w("src/test/java/a/UsesDbTest.java", "package a;\nclass UsesDbTest extends AbstractDatabaseIT\n{\n}\n")
w("src/main/java/a/Crlf.java", "package a;\r\nclass Crlf\r\n{\r\n}\r\n")
w("src/changes/changes.xml", CX % (ACT % ("1", "Old one.") + '      <action dev="d" type="change" system="jira">\n          Line one.\n          Line two.\n      </action>\n' + ACT % ("2", "Old two.")))
w("src/site/asciidoc/p.adoc", "|===\na|cell\n|link:/root.html[x]\n|===\n")
commit("""Fixed stuff for #12.

This commit has a body line that is far too long to fit within the seventy-two limit.
- a dash bullet
* A bullet without period
continuation not indented
* Another bullet.

* After a blank line.
Uses `code` and **bold**.

Refs: 12

Co-Authored-By: X <x@x>
""")
commit("""chore(nowhere): Adds a thing that makes the subject line far too long for it.

Refs: #5
Co-Authored-By: X <x@x>
Refs: 6
""")
w("src/main/java/a/Late.java", "package a;\n/** D. */\npublic class Late\n{\n}\n")
commit("fix(dataset)!: Change Late\n\nCo-Authored-By: X <x@x>\n")
commit("fix: lower case subject for #7\n\nCo-Authored-By: X <x@x>\nClaude-Session: https://example.org/s\n")
w("src/main/java/a/Late.java", "package a;\n/** D. */\npublic class Late\n{\n    int x;\n}\n")
commit("fix(dataset): Fix Late\n\nRefs: 99\n")
w("src/changes/changes.xml", CX % (ACT % ("1", "Old one.") + '      <action dev="d" type="change" system="jira">\n          Line one.\n          Line two.\n      </action>\n' + ACT % ("2", "Old two.") + ACT % ("77", "New seventy-seven.")))
commit("docs(site): Add the entry\n\nCo-Authored-By: X <x@x>\n")
w("src/main/java/a/Zero.java", "package a;\nclass Zero\n{\n    char c = '\0';\n}\n")
commit("release(site): Prep 1.0\n\nCo-Authored-By: X <x@x>\n")
g("commit", "-q", "--allow-empty", "--author=Claude <noreply@anthropic.com>", "-m",
  "docs(site): Add nothing\n\nCo-Authored-By: X <x@x>\n")
g("commit", "-q", "--allow-empty", "-m", "fixup! feat(ai): Add nothing")
g("commit", "-q", "--allow-empty", "-m", "amend! feat(ai): Add nothing\n\nfeat(ai): Added nothing.\n")
# A cmd.exe script that git stores with LF (text eol=crlf), committed with CRLF; Crlf.java,
# committed earlier with no attributes, now falls under text=auto.
plant(".gitattributes", ATTRIBUTES)
plant("tools/run.bat", b"@echo off\r\necho run\r\n")
g("-c", "core.autocrlf=false", "commit", "-q", "-m", "build: Add the line ending attributes\n\nCo-Authored-By: X <x@x>\n")
# The same message from a person breaks the rules, and the release version keeps the old timestamp.
w("pom.xml", POM % ("1.0", OLD_TIME, "2"))
g("add", "pom.xml")
g("-c", "core.autocrlf=false", "commit", "-q", "-m", "build(deps): bump lib from 1 to 2\n\nCo-Authored-By: X <x@x>\n")
human_bump = g("rev-parse", "HEAD").strip()[:9]
bad = run("bad")
with open(os.path.join(root, "out.json"), encoding="utf-8") as f:
    capital_hits = json.load(f)["hits"].get("subject-capital", [])
# ---- the sources of a module, at any depth; those of an example project under src/ are neither
g("checkout", "-q", "-B", "module", base)
FINAL = "package a;\npublic final class %s\n{\n    private int a;\n    private static final ILog LOG = ILog.of(X.class);\n}\n"
w("bundles/m/src/main/java/a/Mod.java", FINAL % "Mod")
w("src/example/src/main/java/a/Sample.java", FINAL % "Sample")
commit("feat: Add a module\n\n* Add it.")
w("bundles/m/src/test/java/a/ModTest.java", "package a;\nclass ModTest\n{\n    @Test\n    void wrongName()\n    {\n    }\n}\n")
commit("test: Test the module\n\n* Test it.")
module = run("module")
expected_module = {"final-class": 1, "javadoc-missing": 1, "logger-first": 2, "test-method-name": 1, "no-test-change": 1}
# ---- renamed classes, with and without a change to the content, and classes that only move to another package
g("checkout", "-q", "-B", "renamed", base)
MAIN, TEST = "src/main/java/a/", "src/test/java/a/"
w(MAIN + "Loader.java", "package a;\n\n/** Loads the rows of a table. */\npublic class Loader\n{\n    /** Loads. */\n    public void load()\n    {\n    }\n}\n")
w(MAIN + "Reader.java", "package a;\n\n/** Reads one line. */\npublic interface Reader\n{\n    /** Reads. */\n    String readLine();\n}\n")
w(MAIN + "JoinUtils.java", "package a;\n\n/** Joins texts. */\npublic enum JoinUtils\n{\n    COMMA, SPACE, TAB, NONE\n}\n")
w(TEST + "LoaderTest.java", "package a;\n\nclass LoaderTest\n{\n    @Test\n    void testLoad_Row_Loads()\n    {\n        new Loader().load();\n    }\n}\n")
w(TEST + "AccountIT.java", "package a;\n\nclass AccountIT\n{\n    private DatabaseEnvironment environment;\n\n    @Test\n    void testInsert_Account_Inserts()\n    {\n        environment.open();\n    }\n}\n")
w(TEST + "SortChecks.java", "package a;\n\nclass SortChecks\n{\n    @ParameterizedTest\n    void testSort_Mixed_Sorts(final String[] names)\n    {\n        Arrays.sort(names);\n    }\n}\n")
w(TEST + "Rows.java", "package a;\n\n/** Holds the rows that the tests expect. */\nclass Rows\n{\n    final int count = 2;\n}\n")
w(TEST + "OrderIT.java", "package a;\n\nclass OrderIT\n{\n    private DatabaseEnvironment environment;\n\n    @Test\n    void testDelete_Order_Deletes()\n    {\n        environment.close();\n    }\n}\n")
commit("feat: Add the classes\n\n* Add them.")
renamed_base = g("rev-parse", "HEAD").strip()
def rename(old, new, **words):
    os.makedirs(os.path.dirname(os.path.join(repo, new)), exist_ok=True)
    g("mv", old, new)
    with open(os.path.join(repo, new), encoding="utf-8", newline="") as f: text = f.read()
    for before, after in words.items(): text = text.replace(before, after)
    w(new, text)
rename(MAIN + "Loader.java", MAIN + "LoaderUtils.java", Loader="LoaderUtils")
rename(MAIN + "Reader.java", MAIN + "ReaderHelper.java")
rename(MAIN + "JoinUtils.java", MAIN + "b/JoinUtils.java", **{"package a;": "package a.b;"})
rename(TEST + "LoaderTest.java", TEST + "LoaderChecks.java", LoaderTest="LoaderChecks")
rename(TEST + "AccountIT.java", TEST + "AccountTest.java", AccountIT="AccountTest")
rename(TEST + "SortChecks.java", TEST + "b/SortChecks.java", **{"package a;": "package a.b;"})
rename(TEST + "Rows.java", TEST + "ExpectedRows.java", Rows="ExpectedRows")
rename(TEST + "OrderIT.java", TEST + "OrderRowsIT.java", OrderIT="OrderRowsIT")
commit("refactor: Rename the classes\n\n* Rename them.")
rename_states = {line[0] for line in g("diff", "--name-status", "-M", renamed_base, "HEAD").splitlines()}
subprocess.run([sys.executable, "-I", "-X", "utf8", checker, repo, renamed_base, "HEAD", "--json", os.path.join(root, "renamed.json")], capture_output=True)
with open(os.path.join(root, "renamed.json"), encoding="utf-8") as f:
    renamed = {rule: sorted(hit["where"] for hit in found) for rule, found in json.load(f)["hits"].items()}
expected_renamed = {"util-helper-name": [MAIN + "LoaderUtils.java", MAIN + "ReaderHelper.java"],
                    "test-class-suffix": [TEST + "LoaderChecks.java"], "test-needs-db-it": [TEST + "AccountTest.java"]}
# ---- paths that are not ASCII, which Git quotes with this setting, its default
g("checkout", "-q", "-B", "non-ascii", base)
g("config", "core.quotePath", "true")
for key, value in (("diff.noprefix", "true"), ("diff.external", "echo"), ("color.ui", "always")):  # they change what git diff prints
    g("config", key, value)
w(MAIN + "ö/JoinUtils.java", "package a;\n\n/** Joins texts. */\npublic enum JoinUtils\n{\n    COMMA, SPACE, TAB, NONE\n}\n")
w(MAIN + "ListUtils.java", "package a;\n\n/** Sorts lists. */\npublic interface ListUtils\n{\n    /** Sorts. */\n    void sort(List<String> names);\n}\n")
w(MAIN + "ö/Loader.java", "package a;\n\n/** Loads the rows of a table. */\npublic class Loader\n{\n    /** Loads. */\n    public void load()\n    {\n    }\n}\n")
commit("feat: Add the classes\n\n* Add them.")
non_ascii_base = g("rev-parse", "HEAD").strip()
rename(MAIN + "ö/JoinUtils.java", MAIN + "b/JoinUtils.java")
rename(MAIN + "ListUtils.java", MAIN + "ö/ListUtils.java")
rename(MAIN + "ö/Loader.java", MAIN + "ö/LoaderUtils.java")
commit("refactor: Rename the classes\n\n* Rename them.")
w(MAIN + "ö/Rows.java", "package a;\n\npublic final class Rows\n{\n}\n")
commit("fix: Change a class without its test\n\n* Change it.")
w(MAIN + "Table.java", "package a;\n\n/** A table. */\npublic class Table\n{\n}\n")
w(TEST + "ö/TableTest.java", "package a;\n")
commit("fix: Change a class with its test\n\n* Change both.")
w("docs/größe.txt", "one\r\ntwo\r\n")
w("src/site/asciidoc/größe.adoc", "link:/root.html[x]\n")
commit("docs: Describe the size\n\n* Describe it.")
def places(start, name):
    """Maps each rule that fires on the commits after the start to the places it names, without the hash of a commit."""
    out = os.path.join(root, f"{name}.json")
    subprocess.run([sys.executable, "-I", "-X", "utf8", checker, repo, start, "HEAD", "--json", out], capture_output=True)
    with open(out, encoding="utf-8") as f:
        return {rule: [re.sub("^[0-9a-f]{9} ", "", hit["where"]) for hit in found] for rule, found in json.load(f)["hits"].items()}
non_ascii = places(non_ascii_base, "non-ascii")
expected_non_ascii = {"util-helper-name": [MAIN + "ö/LoaderUtils.java"], "final-class": [MAIN + "ö/Rows.java:3"],
                      "javadoc-missing": [MAIN + "ö/Rows.java:3"], "no-test-change": ["fix: Change a class without its test"],
                      "eol-crlf-blob": ["docs/größe.txt"], "site-root-link": ["src/site/asciidoc/größe.adoc:1"]}
# ---- paths that have a space, after which Git writes a tab in a diff
g("checkout", "-q", "-B", "space", base)
w("release notes/changes.xml", CX % (ACT % ("1", "Old one.")))
commit("docs: Add another changelog\n\n* Add it.")
space_base = g("rev-parse", "HEAD").strip()
w("release notes/changes.xml", CX % (ACT % ("1", "Old one.") + ACT % ("2", "New two.")))
w(MAIN + "my rows/Rows.java", "package a;\n\npublic final class Rows\n{\n}\n")
w("src/site/asciidoc/two words.adoc", "++++\n<br>\n++++\n++ x\nlink:/root.html[x]\n")  # in a diff, ++ x looks like the name of a file
commit("docs: Describe the rows\n\n* Describe them.")
w(".claude/repository.json", '{"changelog": "release notes/changes.xml"}')
space = places(space_base, "space")
shutil.rmtree(os.path.join(repo, ".claude"))
expected_space = {"final-class": [MAIN + "my rows/Rows.java:3"], "javadoc-missing": [MAIN + "my rows/Rows.java:3"],
                  "site-root-link": ["src/site/asciidoc/two words.adoc:5"], "changes-xml-without-refs": ["docs: Describe the rows"]}
# ---- a CLAUDE.md that lists no types, and names its scopes without backticks
g("checkout", "-q", "-B", "unlisted", base)
w("CLAUDE.md", "- Commit Messages:\n  - **Scopes:** arch, pom, and more\n")
commit("chore(arch): Name the scopes\n\n* Name them.")
unlisted = run("unlisted")
printed = subprocess.run([sys.executable, "-I", "-X", "utf8", checker, repo, base, "unlisted"],
                         capture_output=True, text=True, encoding="utf-8").stdout
printed_skip = subprocess.run([sys.executable, "-I", "-X", "utf8", checker, repo, base, "unlisted", "--skip", "subject-type"],
                              capture_output=True, text=True, encoding="utf-8").stdout
# ---- another changelog, by a setting that only the checkout has, and none
g("checkout", "-q", "-B", "moved", base)
w("docs/changes.xml", CX % (ACT % ("1", "Old one.") + ACT % ("2", "Old two.")))
g("rm", "-q", "src/changes/changes.xml")
commit("docs: Move the changelog\n\n* Move it.")
moved_base = g("rev-parse", "HEAD").strip()
w("docs/changes.xml", CX % (ACT % ("3", "Above.") + ACT % ("1", "Old one.") + ACT % ("2", "Old two.")))
w("src/main/java/a/Moved.java", "package a;\n\n/** Moved. */\npublic class Moved\n{\n}\n")
w("src/test/java/a/MovedTest.java", "package a;\n")
commit("fix(h2): Fix a bug\n\n* Fix it.\n\nRefs: 4")
def run_moved():
    out = subprocess.run([sys.executable, "-I", "-X", "utf8", checker, repo, moved_base, "moved"], capture_output=True, text=True, encoding="utf-8").stdout
    return {rule for rule in ("changes-xml-order", "changes-xml-without-refs", "refs-without-changes-xml") if f" {rule} (" in out}, "as moved has no changes.xml" in out
without_changelog = run_moved()
w(".claude/repository.json", '{"changelog": "docs/changes.xml"}')
moved = run_moved()
w(".claude/repository.json", '{"changelog": "doc/changes.xml"}')
wrong_path = subprocess.run([sys.executable, "-I", "-X", "utf8", checker, repo, moved_base, "moved"], capture_output=True, text=True, encoding="utf-8").stdout
w(".claude/repository.json", '{"skipRules": ["final-class"]}')
skipped_by_setting = run("bad", "--skip", "test-method-name")
w(".claude/repository.json", '{"skipRules": ["final-classes"]}')
unknown_rule = subprocess.run([sys.executable, "-I", "-X", "utf8", checker, repo, base, "bad"], capture_output=True, text=True, encoding="utf-8")
w(".claude/repository.json", '{"changelog": "CHANGELOG.md"}')
other_changelog = run_moved()
shutil.rmtree(os.path.join(repo, ".claude"))
# ---- the other forms of a changes.xml that the Maven Changes Plugin reads
NAMESPACE = ' xmlns="http://maven.apache.org/changes/2.0.0"'
by_namespace = {}
for name, namespace in (("2.0.0", NAMESPACE), ("1.0.0", NAMESPACE.replace("2.0.0", "1.0.0")), ("none", "")):
    form = CX.replace(NAMESPACE, namespace)
    g("checkout", "-q", "-B", f"namespace-{name}", base)
    w("src/changes/changes.xml", form % (ACT % ("1", "Old one.") + ACT % ("2", "Old two.")))
    commit("docs: Use another form\n\n* Use it.")
    form_base = g("rev-parse", "HEAD").strip()
    w("src/changes/changes.xml", form % ((ACT % ("3", "Above.")).replace('"fix"', '"change"') + ACT % ("1", "Old one.") + ACT % ("2", "Old two.")))
    commit("docs: Record it\n\n* Record it.\n\nRefs: 3")
    subprocess.run([sys.executable, "-I", "-X", "utf8", checker, repo, form_base, "HEAD", "--json", os.path.join(root, f"form-{name}.json")], capture_output=True)
    with open(os.path.join(root, f"form-{name}.json"), encoding="utf-8") as f:
        by_namespace[name] = {rule: len(found) for rule, found in json.load(f)["hits"].items()}
# ---- a release of a pom that has a parent, which can have the build timestamp
def release_pom(version, timestamp, parent):
    text = (POM % (version, timestamp, "1")).replace("  <version>", f"  {parent}\n  <version>", 1)
    return text if timestamp is not None else re.sub(r" *<project\.build\.outputTimestamp>.*\n", "", text)
PARENT = "<parent><groupId>g</groupId><artifactId>parent</artifactId><version>1</version></parent>"
by_timestamp = {}
for name, before, after, parent in (("only-in-the-parent", None, None, PARENT), ("still-the-old-one", OLD_TIME, OLD_TIME, PARENT),
                                    ("taken-out", OLD_TIME, None, PARENT), ("no-parent", None, None, ""),
                                    ("still-empty", "", "", PARENT), ("empty-now", None, "", PARENT), ("empty-before", "", None, PARENT)):
    g("checkout", "-q", "-B", f"timestamp-{name}", base)
    w("pom.xml", release_pom("1.0-SNAPSHOT", before, parent))
    commit("build: Use another pom\n\n* Use it.")
    pom_base = g("rev-parse", "HEAD").strip()
    w("pom.xml", release_pom("1.0", after, parent))
    commit("release: Prep 1.0\n\n* Set the version.")
    subprocess.run([sys.executable, "-I", "-X", "utf8", checker, repo, pom_base, "HEAD", "--json", os.path.join(root, f"timestamp-{name}.json")], capture_output=True)
    with open(os.path.join(root, f"timestamp-{name}.json"), encoding="utf-8") as f:
        by_timestamp[name] = [(rule, hit["detail"].split(": set it")[0]) for rule, found in json.load(f)["hits"].items() for hit in found]
expected_bad = {"subject-format", "subject-type", "subject-scope", "subject-length", "subject-period",
    "subject-issue-number", "subject-imperative", "body-wrap", "bullet-dash", "bullet-period", "bullet-indent",
    "bullet-blank-line", "body-markdown", "body-filler", "footer-split", "footer-refs-format", "footer-order", "footer-session",
    "breaking-footer", "leftover-fixup", "subject-capital", "junit4-testng", "assertj-as-period",
    "test-method-name", "final-class", "javadoc-missing", "not-equal-with-else", "blank-after-brace",
    "logger-first", "util-helper-name", "test-class-suffix", "test-needs-db-it", "site-a-cell",
    "site-root-link", "changes-xml-order", "changes-xml-attribute", "changes-xml-type",
    "changes-xml-one-line", "eol-crlf-blob", "no-test-change", "changes-xml-without-refs",
    "refs-without-changes-xml", "release-scope", "nul-byte", "author-ai",
    "release-timestamp"}
left_out = {"final-class", "test-method-name"}
skipped = run("bad", "--skip", ",".join(sorted(left_out)))
expected_skipped = {rule: n for rule, n in bad.items() if rule not in left_out}
missing = sorted(expected_bad - set(bad))
unexpected = sorted(set(bad) - expected_bad)
problems = []
if skipped != expected_skipped:
    problems.append(f"fired with --skip: {skipped}, expected {expected_skipped}")
if skipped_by_setting != expected_skipped:
    problems.append(f"fired with a skipRules setting: {skipped_by_setting}, expected {expected_skipped}")
if not unknown_rule.returncode or "'final-classes'" not in unknown_rule.stderr or "final-class," not in unknown_rule.stderr:
    problems.append(f"a rule in skipRules that does not exist: exit code {unknown_rule.returncode}, and the script said {unknown_rule.stderr}")
sys.path.insert(0, here)
import check_rules  # noqa: E402
with open(checker, encoding="utf-8") as f:
    reported = set(re.findall(r'rep\.add\(\s*"\w+",\s*"([^"]+)"', f.read()))
if set(getattr(check_rules, "RULES", ())) != reported:
    problems.append(f"RULES and the rules that the script reports differ: {sorted(set(getattr(check_rules, 'RULES', ())) ^ reported)}")
if snapshot:
    problems.append(f"fired on the good branch before its release prep: {snapshot}")
if good:
    problems.append(f"fired on the good branch: {good}")
if missing:
    problems.append(f"did not fire on the bad branch: {missing}")
if unexpected:
    problems.append(f"unexpected on the bad branch: {unexpected}")
if not any(h["where"].startswith(human_bump) for h in capital_hits):
    problems.append("subject-capital did not fire on a person's commit with Dependabot's message")
if unlisted:
    problems.append(f"fired where CLAUDE.md lists no types and scopes: {unlisted}")
not_checked = "rules not checked, as CLAUDE.md at unlisted has no list for them: "
for text, rules in ((printed, "subject-scope, subject-type"), (printed_skip, "subject-scope")):
    if f"{not_checked}{rules}\n" not in text:
        problems.append(f"did not say that it left out {rules}: {text}")
if moved != ({"changes-xml-order", "changes-xml-without-refs", "refs-without-changes-xml"}, False):
    problems.append(f"the changelog that the setting names: fired and said {moved}")
if "rules not checked, as moved has no doc/changes.xml, which the changelog setting names: " not in wrong_path:
    problems.append(f"did not say that the file of the changelog setting is missing: {wrong_path}")
if without_changelog != (set(), True) or other_changelog != (set(), True):
    problems.append(f"without a changes.xml, fired and said {without_changelog}, and with another kind of changelog {other_changelog}")
if any(found != {"changes-xml-order": 1, "changes-xml-type": 1} for found in by_namespace.values()):
    problems.append(f"fired by the namespace of the changes.xml: {by_namespace}")
states = {"only-in-the-parent": None, "still-the-old-one": f"still {OLD_TIME}", "still-empty": "empty", "empty-now": "empty"}
if by_timestamp != {name: [("release-timestamp", f"project.build.outputTimestamp is {state}")] if state else []
                    for name in by_timestamp for state in [states.get(name, "missing")]}:
    problems.append(f"fired by the build timestamp of a release: {by_timestamp}")
if rename_states != {"R"}:
    problems.append(f"Git does not list each renamed class as renamed: {rename_states}")
if renamed != expected_renamed:
    problems.append(f"fired on the renamed classes: {renamed}, expected {expected_renamed}")
if non_ascii != expected_non_ascii:
    problems.append(f"fired on the paths that are not ASCII: {non_ascii}, expected {expected_non_ascii}")
if space != expected_space:
    problems.append(f"fired on the paths that have a space: {space}, expected {expected_space}")
if module != expected_module:
    problems.append(f"fired in a module: {module}, expected {expected_module}")
if bad.get("util-helper-name") != 2:
    problems.append(f"util-helper-name fired {bad.get('util-helper-name')} times, expected 2 (BadUtils, LoaderSupport)")
if bad.get("final-class") != 1:
    problems.append(f"final-class fired {bad.get('final-class')} times, expected 1 (BadUtils)")
if bad.get("eol-crlf-blob") != 2:
    problems.append(f"eol-crlf-blob fired {bad.get('eol-crlf-blob')} times, expected 2 "
                    "(Crlf.java under text=auto and run.bat under text eol=crlf)")
if bad.get("test-method-name") != 2:
    problems.append(f"test-method-name fired {bad.get('test-method-name')} times, expected 2 "
                    "(a top-level test and a @Nested one; none in static fixtures)")
print("\n".join(problems) or f"all {len(expected_bad)} rules behave")
shutil.rmtree(repo, ignore_errors=True)
sys.exit(1 if problems else 0)
