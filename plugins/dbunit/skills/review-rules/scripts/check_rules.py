"""Checks a commit range against the mechanical rules.

usage: check_rules.py <repo> <base> <head> [--json <out file>] [--strict] [--skip <rule>,<rule>]

Reads only through git (commit bodies, the base..head diff and head blobs), never the
working tree, so it works on any ref, a pull request head included, and is not fooled by
the CRLF working tree. Content rules look at added lines only, and the rules for class names
only at files with a new name, so legacy code does not drown the signal. Each hit is ERROR
(breaks a written rule), WARN (a heuristic: judge it) or NOTE (leftover fixup!/amend!/squash!
commits; ERROR with --strict, for a merge check).
The commit types and scopes are read from CLAUDE.md at <head>, where they are in backticks. Without
such a list, the output says that it did not check them. The skipRules setting of the repository,
and --skip for one run, leave out rules, and the output names them. Main and test sources are found in every
module of a multi-module repository. The line-ending rule reads the
attributes at <head> with git check-attr --source, which needs git 2.40 or later.
"""
import difflib
import json
import os
import re
import subprocess
import sys
import xml.etree.ElementTree as ET
from collections import defaultdict

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..", "..", "scripts"))
from dbunit_repository import changes_xml, skipped_rules, text_setting  # noqa: E402

TRAILER_KEYS = ["BREAKING-CHANGE", "BREAKING CHANGE", "Refs", "Co-Authored-By", "Co-authored-by",
                "Claude-Session", "Signed-off-by", "Reviewed-by", "Closes", "Fixes"]
TRAILER_RE = re.compile(r"^(" + "|".join(re.escape(k) for k in TRAILER_KEYS) + r"): ")
POM_XML = "pom.xml"
AI_AUTHOR_RE = re.compile(r"^Claude\b|<noreply@anthropic\.com>$")
# Dependabot and the changelog workflow write their messages and actions in their own format.
BOT_AUTHOR_RE = re.compile(r"^[\w.-]+\[bot\] <")
BOT_DEV = "dependabot"
ACTION_TYPES = {"add", "fix", "update", "remove"}
TEXT_EXTENSIONS = (".java", ".xml", ".adoc", ".md", ".py", ".properties", ".sql", ".txt", ".yml",
                   ".yaml", ".json", ".csv", ".sh", ".ps1", ".bat", ".cmd", ".html", ".css", ".js")
NOT_IMPERATIVE_OK = {"Process", "Address", "Pass", "Access", "Bias", "Express", "Discuss", "Bypass",
                     "Suppress", "Compress", "Miss", "Toss", "Gloss", "Focus", "Canvas", "Alias"}
# Every rule that this script can report: a skipRules setting with another one is a mistake.
RULES = ("assertj-as-period", "author-ai", "blank-after-brace", "body-blank-line", "body-filler", "body-markdown",
         "body-wrap", "breaking-footer", "bullet-blank-line", "bullet-dash", "bullet-indent", "bullet-period",
         "changes-xml-attribute", "changes-xml-one-line", "changes-xml-order", "changes-xml-parse", "changes-xml-type",
         "changes-xml-without-refs", "eol-crlf-blob", "final-class", "footer-breaking-key", "footer-order",
         "footer-refs-format", "footer-session", "footer-split", "javadoc-missing", "junit4-testng", "leftover-fixup",
         "logger-first", "no-test-change", "not-equal-with-else", "nul-byte", "refs-without-changes-xml",
         "release-scope", "release-timestamp", "site-a-cell", "site-root-link", "subject-capital", "subject-format",
         "subject-imperative", "subject-issue-number", "subject-length", "subject-period", "subject-scope",
         "subject-type", "test-class-suffix", "test-method-name", "test-needs-db-it", "util-helper-name")
# ILog is the logger of an Eclipse plugin.
LOGGER_FIELD = re.compile(r"\b(static\s+final|final\s+static)\s+(\w+\.)*(Logger|ILog)\s+\w+\s*=")
# The first src folder of the path decides, so the sources of an example project under src/ are neither.
MAIN_PATH = re.compile(r"^(?:(?!src/)[^/]+/)*src/main/")
TEST_PATH = re.compile(r"^(?:(?!src/)[^/]+/)*src/test/")
WINDOWS_SCRIPTS = (".cmd", ".bat")
TEST_ANNOTATIONS = re.compile(r"^\s*@(?:[\w.]+\.)?(Test|ParameterizedTest|RepeatedTest|TestFactory|TestTemplate)\b")


class Report:
    def __init__(self, strict, skipped):
        self.strict = strict
        self.skipped = skipped
        self.hits = defaultdict(list)
        self.levels = {}

    def add(self, level, rule, where, detail):
        if rule in self.skipped:
            return
        if level == "NOTE" and self.strict:
            level = "ERROR"
        self.levels[rule] = level
        self.hits[rule].append({"where": where, "detail": detail})


def git(repo, *args, binary=False):
    # by default, Git quotes a path that is not ASCII, and no file has the quoted name
    command = ["git", "-c", "core.quotePath=false", "-C", repo, *args]
    out = subprocess.run(command, capture_output=True, check=True).stdout
    return out if binary else out.decode("utf-8", "replace")


def blob_lines(repo, ref, path):
    try:
        text = git(repo, "show", f"{ref}:{path}")
    except subprocess.CalledProcessError:
        return None
    return text.replace("\r\n", "\n").split("\n")


def types_and_scopes(repo, head):
    """Returns the types and the scopes that CLAUDE.md lists, each empty without such a list."""
    lines = blob_lines(repo, head, "CLAUDE.md") or []
    types, scopes = [], []
    for line in lines:
        if "**Commit Types:**" in line:
            found = re.findall(r"`(\w+):`", line)
            types = found or types
        if "**Scopes:**" in line:
            found = re.findall(r"`([\w-]+)`", line)
            scopes = found or scopes
    return set(types), set(scopes)


def commits(repo, base, head):
    raw = git(repo, "log", "--reverse", "--format=%H%x1f%an <%ae>%x1f%B%x1e", f"{base}..{head}")
    result = []
    for record in raw.split("\x1e"):
        record = record.strip("\n")
        if not record:
            continue
        sha, author, body = record.split("\x1f", 2)
        result.append((sha, author, body.replace("\r\n", "\n").rstrip("\n")))
    return result


# ---------------------------------------------------------------- commit messages

def paragraphs(lines):
    paras, cur = [], []
    for i, line in enumerate(lines):
        if line.strip() == "":
            if cur:
                paras.append(cur)
                cur = []
        else:
            cur.append((i, line))
    if cur:
        paras.append(cur)
    return paras


def check_subject(rep, where, subject, types, scopes):
    if len(subject) > 72:
        rep.add("ERROR", "subject-length", where, f"{len(subject)} characters")
    if subject.endswith("."):
        rep.add("ERROR", "subject-period", where, "ends with a period")
    if re.search(r"#\d+|\b[Ii]ssue \d+", subject):
        rep.add("ERROR", "subject-issue-number", where, "names an issue number")
    m = re.match(r"^(?P<type>[a-z]+)(\((?P<scope>[^)]*)\))?(?P<bang>!)?: (?P<desc>.*)$", subject)
    if not m:
        rep.add("ERROR", "subject-format", where, "not type(scope): Description")
        return None
    if types and m.group("type") not in types:
        rep.add("ERROR", "subject-type", where, f"type '{m.group('type')}' is not in CLAUDE.md's list")
    if scopes and m.group("scope") is not None and m.group("scope") not in scopes:
        rep.add("ERROR", "subject-scope", where, f"scope '{m.group('scope')}' is not in CLAUDE.md's list")
    if m.group("type") == "release" and m.group("scope") is not None:
        rep.add("ERROR", "release-scope", where, "a release commit takes no scope")
    desc = m.group("desc")
    if desc and not desc[0].isupper():
        rep.add("ERROR", "subject-capital", where, "description does not start with a capital")
    first = desc.split(" ", 1)[0] if desc else ""
    if first.endswith("ed") or first.endswith("ing") or (
            first.endswith("s") and not first.endswith("ss") and first not in NOT_IMPERATIVE_OK):
        rep.add("WARN", "subject-imperative", where, f"'{first}' may not be imperative")
    return m


def check_message(rep, sha, message, types, scopes):
    lines = message.split("\n")
    subject = lines[0]
    where = f"{sha[:9]} {subject[:60]}"
    if subject.startswith(("fixup! ", "squash! ")):
        rep.add("NOTE", "leftover-fixup", where, "fixup!/squash! commit not yet squashed")
        return None
    if subject.startswith("amend! "):
        rep.add("NOTE", "leftover-fixup", where, "amend! commit not yet squashed")
        rest = lines[1:]
        while rest and rest[0].strip() == "":
            rest = rest[1:]
        if not rest:
            return None
        lines = rest
        subject = lines[0]
    m = check_subject(rep, where, subject, types, scopes)
    if len(lines) > 1 and lines[1].strip() != "":
        rep.add("ERROR", "body-blank-line", where, "no blank line after the subject")
    body = lines[1:]
    paras = paragraphs(body)
    trailer_para_idx = None
    if paras and all(TRAILER_RE.match(l) or l.startswith("  ") for _, l in paras[-1]) and TRAILER_RE.match(paras[-1][0][1]):
        trailer_para_idx = len(paras) - 1
    for pi, para in enumerate(paras):
        if pi != trailer_para_idx and any(TRAILER_RE.match(l) for _, l in para):
            key = next(l for _, l in para if TRAILER_RE.match(l)).split(":")[0]
            rep.add("ERROR", "footer-split", where, f"'{key}:' is outside the final footer block")
    for i, line in enumerate(body):
        if len(line) > 72:
            unbreakable = TRAILER_RE.match(line) and len(line.split(": ", 1)[1].split()) == 1
            if " " in line.strip() and not unbreakable:
                rep.add("ERROR", "body-wrap", where, f"line {i + 2} has {len(line)} characters")
    # bullets and markdown, outside the footer
    footer_lines = {i for i, _ in paras[trailer_para_idx]} if trailer_para_idx is not None else set()
    prev_bullet_para = False
    for pi, para in enumerate(paras):
        if pi == trailer_para_idx:
            continue
        if para[0][1].startswith("* ") and prev_bullet_para:
            rep.add("ERROR", "bullet-blank-line", where, "blank line between bullets")
        prev_bullet_para = any(l.startswith("* ") for _, l in para)
        bullet = None
        bullets = []
        for i, line in para:
            if line.startswith("- "):
                rep.add("ERROR", "bullet-dash", where, f"line {i + 2} uses '-' for a bullet")
            if line.startswith("* "):
                bullet = [line]
                bullets.append(bullet)
            elif bullet is not None:
                if not line.startswith("  "):
                    rep.add("ERROR", "bullet-indent", where, f"line {i + 2} is not indented two spaces")
                bullet.append(line)
        for b in bullets:
            if not b[-1].rstrip().endswith("."):
                rep.add("ERROR", "bullet-period", where, f"bullet '{b[0][2:40]}' does not end with a period")
        for i, line in para:
            if "`" in line or "**" in line or re.match(r"^#{1,6} ", line) or re.search(r"\[[^\]]+\]\([^)]+\)", line):
                rep.add("ERROR", "body-markdown", where, f"line {i + 2} has Markdown")
            if re.search(r"\bThis commit\b", line):
                rep.add("WARN", "body-filler", where, f"line {i + 2} says 'This commit'")
    # footer order and values
    refs = set()
    has_breaking = False
    if trailer_para_idx is not None:
        rank_of = lambda key: 0 if key.startswith("BREAKING") else 1 if key == "Refs" else 2
        ranks = []
        for _, line in paras[trailer_para_idx]:
            tm = TRAILER_RE.match(line)
            if not tm:
                continue
            key = tm.group(1)
            ranks.append(rank_of(key))
            value = line.split(": ", 1)[1].strip()
            if key.startswith("BREAKING"):
                has_breaking = True
                if key != "BREAKING-CHANGE":
                    rep.add("ERROR", "footer-breaking-key", where, "use 'BREAKING-CHANGE:'")
            if key == "Refs":
                if re.fullmatch(r"\d+", value):
                    refs.add(value)
                else:
                    rep.add("ERROR", "footer-refs-format", where, f"'Refs: {value}' is not one bare issue number")
        if ranks != sorted(ranks):
            rep.add("ERROR", "footer-order", where, "order is BREAKING-CHANGE, Refs, then attribution")
    for _, para in enumerate(paras):
        for _, line in para:
            if line.startswith("Claude-Session: "):
                rep.add("ERROR", "footer-session", where, "leave out the 'Claude-Session:' trailer")
            if line.startswith("Refs: ") and re.fullmatch(r"\d+", line[6:].strip()):
                refs.add(line[6:].strip())
    if m:
        if m.group("bang") and not has_breaking:
            rep.add("ERROR", "breaking-footer", where, "'!' without a BREAKING-CHANGE footer")
        if has_breaking and not m.group("bang"):
            rep.add("ERROR", "breaking-footer", where, "BREAKING-CHANGE footer without '!'")
    return {"type": m.group("type") if m else None, "refs": refs, "where": where}


# ---------------------------------------------------------------- diffs

def added_lines(diff_text):
    """Maps path -> list of (head line number, text) for added lines of a -U0 diff."""
    result = defaultdict(list)
    path = None
    line_no = 0
    in_hunk = False  # there, "+++ x" is the added line "++ x"
    for line in diff_text.split("\n"):
        if line.startswith("diff --git "):
            in_hunk = False
            continue
        if line.startswith("+++ ") and not in_hunk:
            path = None if line[4:] == "/dev/null" else line[6:].removesuffix("\t")
            continue
        if line.startswith("@@ "):
            m = re.match(r"@@ -\d+(?:,\d+)? \+(\d+)(?:,\d+)? @@", line)
            line_no = int(m.group(1))
            in_hunk = True
            continue
        if path and line.startswith("+"):
            result[path].append((line_no, line[1:].rstrip("\r")))
            line_no += 1
    return result


def name_status(repo, base, head):
    out = git(repo, "diff", "--name-status", "-M", base, head)
    status = {}
    for line in out.splitlines():
        parts = line.split("\t")
        status[parts[-1]] = parts[0][0]
    return status


def newly_named(repo, base, head):
    """Returns the paths of the added files, and of the renamed ones. A file that only moved to
    another folder keeps its name, so it is not among them."""
    out = git(repo, "diff", "--name-status", "--diff-filter=AR", "-M", base, head)
    paths = []
    for line in out.splitlines():
        state, old_path, *new_path = line.split("\t")
        path = new_path[0] if new_path else old_path
        if state == "A" or os.path.basename(path) != os.path.basename(old_path):
            paths.append(path)
    return paths


def guards_identity(lines, index):
    """Returns whether the class declared at lines[index] is a reference wrapper or defines its own
    equals() or hashCode(): a subclass could break that contract, so final is right on it."""
    declaration = []
    depth, started = 0, False
    for k in range(index, len(lines)):
        line = re.sub(r'"(?:\\.|[^"\\])*"|//.*', "", lines[k])
        if not started:
            declaration.append(line)
        for ch in line:
            if ch == "{":
                depth += 1
                started = True
            elif ch == "}":
                depth -= 1
        if started and re.search(r"\bpublic\s+(boolean\s+equals|int\s+hashCode)\s*\(", line) and depth == 1:
            return True
        if started and depth <= 0:
            break
    return bool(re.search(r"\bextends\s+(?:java\.lang\.ref\.)?(Weak|Soft|Phantom)Reference\b", " ".join(declaration)))


def check_java(rep, repo, head, path, added, new_file):
    lines = blob_lines(repo, head, path) or []
    added_nos = {n for n, _ in added}
    in_test = bool(TEST_PATH.match(path))
    in_main = bool(MAIN_PATH.match(path))
    for n, text in added:
        where = f"{path}:{n}"
        if re.match(r"^\s*import\s+(static\s+)?(org\.junit\.(?!jupiter|platform)|junit\.framework|org\.testng)", text):
            rep.add("ERROR", "junit4-testng", where, text.strip())
        for col in [mm.start() for mm in re.finditer(r"\.as\(", text)]:
            message = as_message(lines, n - 1, col)
            if message is not None and not message.rstrip().endswith("."):
                rep.add("ERROR", "assertj-as-period", where, f'.as("...{message[-50:]}") does not end with a period')
        if in_main and (re.search(r"\bfinal\s+(?:static\s+|abstract\s+)?class\s+\w+", text) or re.search(r"\bstatic\s+final\s+class\b", text)) \
                and not guards_identity(lines, n - 1):
            rep.add("WARN", "final-class", where, "final class: allowed only for a wrapper or proxy")
        if in_test:
            m = re.search(r"\bvoid\s+(\w+)\s*\(", text)
            nested = in_static_nested_class(lines, n - 1)
            if m and not nested and any(TEST_ANNOTATIONS.match(lines[k]) for k in range(max(0, n - 6), n - 1) if k < len(lines)):
                name = m.group(1)
                if not re.fullmatch(r"test[A-Z0-9]\w*?_[A-Za-z0-9]+\w*_[A-Za-z0-9]\w*", name):
                    rep.add("ERROR", "test-method-name", where, f"{name} is not test<Method>_<State>_<Outcome>")
        head_of_decl = text.split("(")[0]
        is_type = re.search(r"\b(class|interface|enum|record|@interface)\s+\w+", head_of_decl)
        is_method = "(" in text and "=" not in head_of_decl
        if in_main and re.match(r"^\s*public\s", text) and (is_type or is_method):
            k = n - 2
            while k >= 0 and (lines[k].strip().startswith("@") or lines[k].strip() == ""):
                if lines[k].strip().startswith("@Override"):
                    k = -2
                    break
                k -= 1
            if k != -2 and (k < 0 or not lines[k].strip().endswith("*/")):
                rep.add("WARN", "javadoc-missing", where, text.strip()[:70])
        if "!=" in text and re.match(r"^\s*(\}\s*else\s+)?if\s*\(", text):
            if has_else(lines, n - 1):
                rep.add("WARN", "not-equal-with-else", where, "use == when the if has an else")
    for i in range(1, len(lines)):
        if lines[i].strip() == "" and lines[i - 1].rstrip().endswith("{") and ((i + 1) in added_nos or i in added_nos):
            rep.add("ERROR", "blank-after-brace", f"{path}:{i + 1}", "blank line after an opening brace")
    logger_added = any(LOGGER_FIELD.search(t) for _, t in added)
    if new_file or logger_added:
        check_logger_first(rep, path, lines)


def check_class_name(rep, repo, head, path):
    lines = blob_lines(repo, head, path) or []
    in_test = bool(TEST_PATH.match(path))
    base_name = path.rsplit("/", 1)[-1]
    if re.search(r"(Util|Utils|Helper|Helpers|Support)\.java$", base_name):
        rep.add("WARN", "util-helper-name", path, "utils/helper/support class names are not allowed")
    if in_test and any(TEST_ANNOTATIONS.match(l) for l in lines) and not re.search(r"(Test|IT|AT)\.java$", base_name):
        rep.add("WARN", "test-class-suffix", path, "test class name does not end with Test, IT or AT")
    if in_test and base_name.endswith("Test.java") and any(
            re.search(r"\b(DatabaseEnvironment|AbstractDatabaseIT|AbstractDatabaseTesterIT)\b", l) for l in lines):
        rep.add("WARN", "test-needs-db-it", path, "uses the database environment: name it ...IT")


def as_message(lines, start, col):
    """Returns the message of the first .as( argument starting at lines[start][col], or None
    when it is not made only of string literals (a format with arguments counts by its format)."""
    text = "\n".join(lines[start:start + 12])[col + 4:]
    depth, i, literals, other = 1, 0, [], False
    while i < len(text) and depth > 0:
        ch = text[i]
        if ch == '"':
            j = i + 1
            while j < len(text) and text[j] != '"':
                j += 2 if text[j] == "\\" else 1
            if depth == 1:
                literals.append(text[i + 1:j])
            i = j + 1
            continue
        if ch == "(":
            depth += 1
        elif ch == ")":
            depth -= 1
        elif ch == "," and depth == 1:
            break
        elif depth == 1 and not ch.isspace() and ch != "+":
            other = True
        i += 1
    if not literals or other:
        return None
    return "".join(literals)


def in_static_nested_class(lines, index):
    """Tells whether lines[index] is inside a static nested class, at any depth: an EngineTestKit
    fixture, whose test names do not matter. A @Nested class is not static, so the tests of a
    @Nested class of the test class itself are checked."""
    indent = len(lines[index]) - len(lines[index].lstrip())
    for k in range(index - 1, -1, -1):
        line = lines[k]
        if not line.strip():
            continue
        line_indent = len(line) - len(line.lstrip())
        if line_indent < indent and re.search(r"\b(class|enum|interface|record)\s+\w+", line):
            if line_indent == 0:
                return False
            if re.search(r"\bstatic\b", line):
                return True
            indent = line_indent
    return False


def has_else(lines, start):
    depth = 0
    seen_open = False
    for k in range(start, min(len(lines), start + 400)):
        code = lines[k].split("//")[0]
        for idx, ch in enumerate(code):
            if ch == "{":
                depth += 1
                seen_open = True
            elif ch == "}":
                depth -= 1
                if seen_open and depth == 0:
                    rest = code[idx + 1:].strip()
                    if not rest and k + 1 < len(lines):
                        rest = lines[k + 1].strip()
                    return rest.startswith("else")
        if not seen_open and code.rstrip().endswith(";"):
            nxt = lines[k + 1].strip() if k + 1 < len(lines) else ""
            return nxt.startswith("else")
    return False


def check_logger_first(rep, path, lines):
    for i, line in enumerate(lines):
        if re.match(r"^((public|protected|abstract|final|sealed|non-sealed|static|strictfp)\s+)*(class|enum|interface|record)\s+\w+", line):
            k = i
            while k < len(lines) and "{" not in lines[k]:
                k += 1
            in_comment = False
            for j in range(k + 1, len(lines)):
                s = lines[j].strip()
                if in_comment:
                    in_comment = "*/" not in s
                    continue
                if s.startswith("/*"):
                    in_comment = "*/" not in s
                    continue
                if not s or s.startswith("//") or s.startswith("@"):
                    continue
                if re.search(r"\b(Logger|ILog)\b", s):
                    return
                if any(LOGGER_FIELD.search(l) for l in lines[j:]):
                    rep.add("WARN", "logger-first", f"{path}:{j + 1}", "the Logger is not the first member")
                return
            return


def check_site(rep, path, added):
    for n, text in added:
        if re.search(r"(^|[\s|])a\|", text):
            rep.add("ERROR", "site-a-cell", f"{path}:{n}", "a| cell: the Doxia bridge renders it unprocessed")
        if "link:/" in text:
            rep.add("ERROR", "site-root-link", f"{path}:{n}", "link:/ breaks on the project subpath; use a relative path")


def actions_of(xml_text):
    root = ET.fromstring(xml_text)
    result = []
    for release in root.findall(".//{*}release"):  # with the namespace of any version of the plugin, or with none
        for action in release.findall("{*}action"):
            text = (action.text or "").strip()
            result.append((release.get("version"), dict(action.attrib), text))
    return result


def check_changes_xml(rep, repo, base, head, path):
    try:
        head_xml = git(repo, "show", f"{head}:{path}")
    except subprocess.CalledProcessError:
        return
    try:
        base_xml = git(repo, "show", f"{base}:{path}")
    except subprocess.CalledProcessError:
        base_xml = None
    try:
        head_actions = actions_of(head_xml)
    except ET.ParseError as e:
        rep.add("ERROR", "changes-xml-parse", path, str(e))
        return
    base_actions = actions_of(base_xml) if base_xml else []
    for version in dict.fromkeys(v for v, _, _ in head_actions):
        old = [(a, t) for v, a, t in base_actions if v == version]
        new = [(a, t) for v, a, t in head_actions if v == version]
        old_keys = [t for _, t in old]
        new_keys = [t for _, t in new]
        opcodes = difflib.SequenceMatcher(None, old_keys, new_keys, autojunk=False).get_opcodes()
        changed = []
        for idx, (tag, i1, i2, j1, j2) in enumerate(opcodes):
            if tag == "equal":
                continue
            if tag == "insert" and any(o[0] != "insert" and o[2] > o[1] for o in opcodes[idx + 1:]):
                a, t = new[j1]
                rep.add("ERROR", "changes-xml-order", f"{path} {version} issue={a.get('issue', '?')} '{t[:50]}'",
                        "a new action is above an existing one: add at the bottom")
            changed.extend(new[j1:j2])
        for attrib, text in changed:
            check_action(rep, f"{path} {version}", attrib, text)


def check_action(rep, release, attrib, text):
    where = f"{release} issue={attrib.get('issue', '?')} '{text[:50]}'"
    required = ("dev", "type", "due-to") if attrib.get("dev") == BOT_DEV else ("dev", "type", "issue", "system", "due-to")
    for attr in required:
        if not attrib.get(attr):
            rep.add("ERROR", "changes-xml-attribute", where, f"missing {attr}")
    if attrib.get("system") and attrib["system"] != "github":
        rep.add("ERROR", "changes-xml-attribute", where, "system is not github")
    if attrib.get("type") and attrib["type"] not in ACTION_TYPES:
        rep.add("ERROR", "changes-xml-type", where, f"type '{attrib['type']}' is not add, fix, update or remove")
    if "\n" in text:
        rep.add("ERROR", "changes-xml-one-line", where, "the body has more than one line, and a blank line in it stops the release")


def version_and_timestamp(repo, ref):
    """Returns the project version and the build timestamp of the pom at ref, None for a missing one, and whether it has a parent."""
    try:
        root = ET.fromstring(git(repo, "show", f"{ref}:{POM_XML}", binary=True))
    except (subprocess.CalledProcessError, ET.ParseError):
        return None, None, False
    return (root.findtext("{*}version"), root.findtext("{*}properties/{*}project.build.outputTimestamp"),
            root.find("{*}parent") is not None)


def check_release_timestamp(rep, repo, base, head):
    """Reports a range that sets a release version but keeps the build timestamp of an earlier one.

    Compares base and head, not single commits, so that an amend! of the release prep counts.
    """
    base_version, base_timestamp, _ = version_and_timestamp(repo, base)
    version, timestamp, has_parent = version_and_timestamp(repo, head)
    if not version or version.endswith("-SNAPSHOT") or version == base_version:
        return
    if has_parent and timestamp is None and base_timestamp is None:
        return  # The time comes from the parent, which has releases of its own.
    if not timestamp or timestamp == base_timestamp:
        state = "missing" if timestamp is None else f"still {timestamp}" if timestamp else "empty"
        rep.add("ERROR", "release-timestamp", f"{POM_XML} {version}",
                f"project.build.outputTimestamp is {state}: set it to the current UTC time")


def text_stats(data):
    """Counts the CRLF pairs and tells whether git calls the content binary.

    A port of gather_stats() and convert_is_binary() in git's convert.c: a lone CR, a NUL or too
    many control characters make the content binary, and then text=auto converts nothing.
    """
    crlf = lone_cr = nul = printable = nonprintable = 0
    size = len(data)
    i = 0
    while i < size:
        c = data[i]
        i += 1
        if c == 13:
            if i < size and data[i] == 10:
                crlf += 1
                i += 1
            else:
                lone_cr += 1
        elif c == 10:
            continue
        elif c == 127:
            nonprintable += 1
        elif c < 32:
            if c in (8, 9, 12, 27):
                printable += 1
            else:
                nul += c == 0
                nonprintable += 1
        else:
            printable += 1
    if size and data[-1] == 26:
        nonprintable -= 1
    return crlf, bool(lone_cr or nul or (printable >> 7) < nonprintable)


def head_attributes(repo, head, paths):
    out = git(repo, "check-attr", f"--source={head}", "-z", "text", "eol", "--", *paths)
    fields = out.split("\0")
    attributes = defaultdict(dict)
    for i in range(0, len(fields) - 2, 3):
        attributes[fields[i]][fields[i + 1]] = fields[i + 2]
    return attributes


def check_eol(rep, repo, head, paths):
    """Reports a CRLF blob that git does not leave as it is, the way git itself decides.

    A text attribute that is set, or an eol attribute, makes git store the file with LF, so a
    CRLF blob shows as modified once the file is touched. Under text=auto git keeps a CRLF blob,
    so status stays clean, but checkouts outside Windows get CRLF and a renormalize rewrites
    every line; that is fine only for the scripts cmd.exe runs, which need CRLF. Git converts
    nothing in a -text file or in content its own heuristic calls binary.
    """
    with_crlf = {}
    for path in paths:
        try:
            data = git(repo, "cat-file", "blob", f"{head}:{path}", binary=True)
        except subprocess.CalledProcessError:
            continue
        if b"\0" in data:
            if path.lower().endswith(TEXT_EXTENSIONS):
                rep.add("ERROR", "nul-byte", path,
                        "a text file holds a NUL byte, so git treats it as binary: no line ending"
                        " conversion and no text diff")
            continue
        crlf, binary = text_stats(data)
        if crlf:
            with_crlf[path] = binary
    if not with_crlf:
        return
    attributes = head_attributes(repo, head, list(with_crlf))
    for path, binary in with_crlf.items():
        text = attributes[path].get("text", "unspecified")
        eol = attributes[path].get("eol", "unspecified")
        if text == "unset":
            continue
        if text == "set" or (text == "unspecified" and eol != "unspecified"):
            rep.add("ERROR", "eol-crlf-blob", path,
                    f"committed with CRLF, but its attributes (text {text}, eol {eol}) make git store it"
                    " with LF: it shows as modified once touched; commit it with LF")
        elif not binary and not path.lower().endswith(WINDOWS_SCRIPTS):
            rep.add("ERROR", "eol-crlf-blob", path,
                    "committed with CRLF: checkouts outside Windows get CRLF and a renormalize rewrites"
                    " every line; commit it with LF")


def check_commit_links(rep, repo, sha, info, path, head_issues):
    """Compares the issues of a commit with those of the changes.xml at the path. Without one at the head, head_issues is None."""
    files = git(repo, "show", "--format=", "--name-only", sha).splitlines()
    diff = git(repo, "show", "--format=", "-U0", "--no-color", sha, "--", path) if path in files else ""
    added_issues = set(re.findall(r'^\+.*<action [^>]*issue="(\d+)"', diff, re.M))
    moved_issues = set(re.findall(r'^-.*<action [^>]*issue="(\d+)"', diff, re.M))
    added_issues -= moved_issues
    for issue in sorted(added_issues - info["refs"]):
        rep.add("WARN", "changes-xml-without-refs", info["where"], f"adds a changes.xml action for {issue} without 'Refs: {issue}'")
    touches_main = any(MAIN_PATH.match(f) and "/src/main/java/" in "/" + f for f in files)
    touches_test = any(TEST_PATH.match(f) for f in files)
    if info["type"] in ("feat", "fix") and touches_main and not touches_test:
        rep.add("WARN", "no-test-change", info["where"], "feat/fix changes src/main without a test change")
    missing = sorted(i for i in info["refs"] if i not in head_issues) if head_issues is not None else []
    if missing and info["type"] in ("feat", "fix") and touches_main:
        rep.add("WARN", "refs-without-changes-xml", info["where"], f"changes.xml has no action for {', '.join(missing)}")


def main(argv):
    args = [a for a in argv if not a.startswith("--")]
    strict = "--strict" in argv
    json_out = argv[argv.index("--json") + 1] if "--json" in argv else None
    if json_out:
        args.remove(json_out)
    skip = argv[argv.index("--skip") + 1] if "--skip" in argv else None
    if skip:
        args.remove(skip)
    if len(args) != 3:
        print(__doc__)
        return 2
    repo, base, head = args
    unknown = [rule for rule in skipped_rules(repo) if rule not in RULES]
    if unknown:
        sys.exit(f"the skipRules setting has {unknown[0]!r}, which is no rule. The rules are {', '.join(RULES)}")
    rep = Report(strict, {*skipped_rules(repo), *(skip.split(",") if skip else ())})
    types, scopes = types_and_scopes(repo, head)
    commit_list = commits(repo, base, head)
    changelog = changes_xml(repo)
    head_changes = blob_lines(repo, head, changelog) if changelog else None
    head_issues = set(re.findall(r'issue="(\d+)"', "\n".join(head_changes))) if head_changes is not None else None
    for sha, author, body in commit_list:
        if AI_AUTHOR_RE.search(author):
            rep.add("ERROR", "author-ai", f"{sha[:9]} {body.split(chr(10))[0][:60]}",
                    f"authored by {author}: make the person who runs the agent the author and keep the "
                    "agent in a Co-Authored-By trailer")
        if BOT_AUTHOR_RE.match(author):
            continue
        info = check_message(rep, sha, body, types, scopes)
        if info:
            check_commit_links(rep, repo, sha, info, changelog, head_issues)
    status = name_status(repo, base, head)
    # git diff would follow the settings of the person who runs this, such as diff.noprefix and diff.external
    diff = git(repo, "diff-tree", "-p", "-U0", "--ignore-cr-at-eol", "-M", base, head)
    for path, added in added_lines(diff).items():
        if path.endswith(".java"):
            check_java(rep, repo, head, path, added, status.get(path) == "A")
        elif path.startswith("src/site/") and path.endswith(".adoc"):
            check_site(rep, path, added)
    for path in newly_named(repo, base, head):
        if path.endswith(".java"):
            check_class_name(rep, repo, head, path)
    if changelog in status:
        check_changes_xml(rep, repo, base, head, changelog)
    if POM_XML in status:
        check_release_timestamp(rep, repo, base, head)
    check_eol(rep, repo, head, [p for p, s in status.items() if s != "D"])
    counts = defaultdict(int)
    print(f"{len(commit_list)} commits, {len(status)} files, {base}..{head}")
    if rep.skipped:
        print(f"rules left out: {', '.join(sorted(rep.skipped))}")
    unlisted = {rule for rule, listed in (("subject-scope", scopes), ("subject-type", types)) if not listed} - rep.skipped
    if unlisted:
        print(f"rules not checked, as CLAUDE.md at {head} has no list for them: {', '.join(sorted(unlisted))}")
    if head_changes is None:
        file = f"{changelog}, which the changelog setting names" if changelog and text_setting(repo, "changelog") else "changes.xml"
        print(f"rules not checked, as {head} has no {file}: those that start with changes-xml, and refs-without-changes-xml")
    for rule in sorted(rep.hits, key=lambda r: ({"ERROR": 0, "WARN": 1, "NOTE": 2}[rep.levels[r]], r)):
        level = rep.levels[rule]
        counts[level] += len(rep.hits[rule])
        print(f"\n{level} {rule} ({len(rep.hits[rule])})")
        for hit in rep.hits[rule]:
            print(f"  {hit['where']}: {hit['detail']}")
    print(f"\nERROR {counts['ERROR']}, WARN {counts['WARN']}, NOTE {counts['NOTE']}")
    if json_out:
        with open(json_out, "w", encoding="utf-8") as f:
            json.dump({"levels": rep.levels, "hits": rep.hits}, f, indent=1)
    return 1 if counts["ERROR"] else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
