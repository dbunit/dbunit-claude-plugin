"""Checks the front matter of every skill and agent: the lines between the first two ---, with its name and description.

usage: test_front_matter.py <empty work dir>

Prints "every case behaves" and exits 0, or names what is wrong and exits 1. It needs no YAML library.

Claude chooses a skill by its description, but `claude plugin validate` says nothing when YAML cuts the description off
or cannot read it. So this test accepts only values on one line, and wants quotes around a value that YAML could read
in another way. It checks its own rules on broken files first, and then reads the files of the plugin.
"""
import os
import re
import sys

PLUGIN = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..")
SINGLE_QUOTED = re.compile(r"'(?:[^']|'')*'")
DOUBLE_QUOTED = re.compile(r'"(?:[^"\\]|\\["\\/nt])*"')
NOT_TEXT = re.compile(r"~|null|true|false|yes|no|on|off|[-+]?\.(inf|nan)|[-+]?0(x[\da-f_]+|b[01_]+)|0o[0-7]+|=|<<|"
                      r"\d{4}-\d\d?-\d\d?([t ].*)?|"
                      r"[-+]?(\d[\d_]*(:[0-5]?\d)*(\.[\d_]*)?|\.\d[\d_]*)(e[-+]?\d+)?", re.IGNORECASE)


def value_problem(value):
    """Returns why YAML would not read the value as the text that it shows, or None."""
    if value.startswith("'"):
        return None if SINGLE_QUOTED.fullmatch(value) else "a single quote inside needs a second one, and one has to end it"
    if value.startswith('"'):
        return None if DOUBLE_QUOTED.fullmatch(value) else "a double quote inside needs a backslash, and one has to end it"
    if re.search(r"\s#", value):
        return "YAML cuts it off at the space and the #: put single quotes around it"
    if re.search(r":(\s|$)", value):
        return "YAML reads the colon as the end of a key: put single quotes around it"
    if re.match(r"[\[\]{},&*!|>%@`#]|[-?](\s|$)", value):
        return f"YAML gives the {value[0]} at its start a meaning: put single quotes around it"
    return None


def text_of(value):
    """Returns the text that YAML reads from a value in which value_problem() finds nothing."""
    if value.startswith("'"):
        return value[1:-1].replace("''", "'")
    if value.startswith('"'):
        return re.sub(r"\\(.)", lambda match: {"n": "\n", "t": "\t"}.get(match[1], match[1]), value[1:-1])
    return value


def problems(path, name):
    """Returns what is wrong with the front matter of the file, which has to give the name."""
    if not os.path.exists(path):
        return ["the file is missing"]
    with open(path, encoding="utf-8") as stream:
        lines = stream.read().split("\n")
    if lines[0] != "---" or "---" not in lines[1:]:
        return ["the file does not start with a front matter between two lines of ---"]
    found, values = [], {}
    for line in lines[1:lines.index("---", 1)]:
        entry = re.fullmatch(r"([A-Za-z][\w-]*):(?:\s+(.*?))?\s*", line)
        if not entry:
            found.append(f"not a key and its value on one line: {line[:60]}")
            continue
        key, value = entry.group(1), entry.group(2) or ""
        if key in values:
            found.append(f"{key} is there twice")
        problem = value_problem(value)
        if not problem and key in ("name", "description") and NOT_TEXT.fullmatch(value):
            problem = f"YAML reads {value} not as text: put single quotes around it"
        if problem:
            found.append(f"{key}: {problem}")
        values[key] = None if problem else text_of(value)
    for key in ("name", "description"):
        if key not in values or values[key] is not None and not values[key].strip():
            found.append(f"it has no {key}")
    if values.get("name") and values["name"] != name:
        found.append(f"its name is {values['name']}, not {name}")
    return found


def expect(name, actual, wanted):
    if actual != wanted:
        print(f"FAILED: {name}\n  expected {wanted}\n  but was  {actual}")
        sys.exit(1)


def has_files(folder):
    """Returns whether the folder has a file of the plugin: Git leaves the __pycache__ of a removed skill behind."""
    return any(files for path, _, files in os.walk(folder) if os.path.basename(path) != "__pycache__")


def check_rules(work):
    """Checks the rules above on a file for each of them."""
    path = os.path.join(work, "SKILL.md")

    def found(*lines):
        with open(path, "w", encoding="utf-8", newline="\n") as stream:
            stream.write("\n".join(lines) + "\n")
        return problems(path, "work")

    def described(description):
        return found("---", "name: work", f"description: {description}", "---", "# Work")

    for good in ("Works one issue", 'Writes a dbUnit "Plan N", a repository\'s own (C#, a:b) - not more.',
                 "'Such as do #933: the repository''s way'", r'"Such as \"do #933\": more"', "'null'",
                 "12 rules", "3 bad cafe", "Not true"):
        expect(f"a description that YAML reads as it is: {good}", described(good), [])
    for bad, reason in (("Such as do #933", "cuts it off"), ("Two kinds: a and b", "end of a key"),
                        ("Two kinds:", "end of a key"), ("[a] or b", "at its start"), ("- a", "at its start"),
                        ("> a", "at its start"), ("'the repository's way'", "single quote"), ("'a", "single quote"),
                        ('"a "b" c"', "double quote"), (r'"C:\dir"', "double quote"), ("null", "not as text"),
                        ("~", "not as text"), ("True", "not as text"), ("-12.5", "not as text"),
                        ("2026-12-25", "not as text"), ("0b1010", "not as text"), ("-0x10", "not as text"),
                        ("=", "not as text"), ("<<", "not as text")):
        actual = described(bad)
        expect(f"one problem with the description: {bad}", len(actual), 1)
        expect(f"the reason for the description: {bad}", reason in actual[0], True)

    description = "description: Works one issue"
    for case, lines, wanted in (
            ("no name", ("---", description, "---"), ["it has no name"]),
            ("another name", ("---", "name: play", description, "---"), ["its name is play, not work"]),
            ("a name in quotes", ("---", "name: 'work'", description, "---"), []),
            ("quotes that are part of the name", ("---", "name: '\"work\"'", description, "---"),
             ['its name is "work", not work']),
            ("a name with a quote that does not end", ("---", "name: 'work", description, "---"),
             ["name: a single quote inside needs a second one, and one has to end it"]),
            ("no description", ("---", "name: work", "---"), ["it has no description"]),
            ("an empty description", ("---", "name: work", "description: ''", "---"), ["it has no description"]),
            ("two descriptions", ("---", "name: work", description, description, "---"), ["description is there twice"]),
            ("a value on two lines", ("---", "name: work", description, "  and more", "---"),
             ["not a key and its value on one line:   and more"]),
            ("a key that takes true", ("---", "name: work", description, "user-invocable: true", "---"), []),
            ("another key", ("---", "name: work", description, "argument-hint: [issue]", "---"),
             ["argument-hint: YAML gives the [ at its start a meaning: put single quotes around it"]),
            ("no front matter", ("# Work",), ["the file does not start with a front matter between two lines of ---"]),
            ("no end", ("---", "name: work", description),
             ["the file does not start with a front matter between two lines of ---"])):
        expect(case, found(*lines), wanted)
    expect("no file", problems(os.path.join(work, "gone.md"), "gone"), ["the file is missing"])

    removed = os.path.join(work, "removed", "scripts", "__pycache__")
    os.makedirs(removed)
    open(os.path.join(removed, "a.pyc"), "w").close()
    expect("the __pycache__ of a removed skill is no skill", has_files(os.path.join(work, "removed")), False)
    open(os.path.join(work, "removed", "scripts", "a.py"), "w").close()
    expect("a folder with a script is one", has_files(os.path.join(work, "removed")), True)


def main(work):
    os.makedirs(work, exist_ok=True)
    check_rules(work)

    skills, agents = os.path.join(PLUGIN, "skills"), os.path.join(PLUGIN, "agents")
    files = [(os.path.join(skills, name, "SKILL.md"), name) for name in sorted(os.listdir(skills))
             if has_files(os.path.join(skills, name))]
    files += [(os.path.join(agents, name), name[:-3]) for name in sorted(os.listdir(agents)) if name.endswith(".md")]
    expect("the plugin has skills and agents to check", len(files) > 1, True)
    wrong = [f"{os.path.relpath(path, PLUGIN)}: {problem}" for path, name in files for problem in problems(path, name)]
    if wrong:
        print("FAILED: " + "\nFAILED: ".join(wrong))
        sys.exit(1)

    print("every case behaves")


if __name__ == "__main__":
    if len(sys.argv) != 2 or os.path.isdir(sys.argv[1]) and os.listdir(sys.argv[1]):
        sys.exit(__doc__)
    main(os.path.abspath(sys.argv[1]))
