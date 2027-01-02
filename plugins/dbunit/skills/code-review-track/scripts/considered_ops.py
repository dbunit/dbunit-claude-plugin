"""Reads and edits the considered TODO and DONE tables without disturbing the rest of the file.

usage:
  python -I -X utf8 considered_ops.py stats  <todo.adoc> <done.adoc>
  python -I -X utf8 considered_ops.py show   <doc.adoc> <title prefix or anchor>
  python -I -X utf8 considered_ops.py append <doc.adoc> <rows file> --backup-dir <dir>
  python -I -X utf8 considered_ops.py status <doc.adoc> <title prefix or anchor> <new status> --backup-dir <dir>
  python -I -X utf8 considered_ops.py move   <todo.adoc> <done.adoc> <title prefix or anchor> <new status> --backup-dir <dir>
  python -I -X utf8 considered_ops.py lint   <todo.adoc> <done.adoc>

Each table is the first |=== table of its file: a one-line header of 7 cells (|Severity |Status |Claude
Recommendation |Title |Description |Reasons to Do It |Reasons to Not Do It), then rows of 7 cells, each cell
starting with "|" at the start of a line, rows separated by a blank line.

A rows file holds one or more rows: cells separated by a line "@@CELL@@" and rows by a line "@@ROW@@", in
column order, written with LF line ends and without the leading "|".

Every write: copies the file into --backup-dir first, keeps the file's line ending (CRLF or LF), checks that
the title prefix matches exactly one row, re-parses the result, asserts that only the intended rows changed
and that the row count moved by the expected amount, and lints the touched cells (a literal pipe splits a
cell, an odd number of backticks, a quote next to a backtick, list markers that a default cell does not
render, and <<refs>> to anchors that are not in the same file).
"""
import os
import re
import shutil
import sys
import time

CELLS = 7
NAMES = ["Severity", "Status", "Recommendation", "Title", "Description", "Reasons to Do", "Reasons Not"]


def load(path):
    data = open(path, "rb").read()
    crlf = data.count(b"\r\n")
    lf = data.count(b"\n")
    if crlf and crlf != lf:
        sys.exit(f"ABORT: {path} has mixed line ends ({crlf} CRLF of {lf})")
    eol = "\r\n" if crlf else "\n"
    return data.decode("utf-8").replace("\r\n", "\n"), eol


def save(path, text, eol):
    out = text.replace("\n", eol).encode("utf-8")
    open(path, "wb").write(out)
    if open(path, "rb").read() != out:
        sys.exit(f"ABORT: read back of {path} differs")


def backup(path, backup_dir):
    if not backup_dir:
        sys.exit("ABORT: --backup-dir is required for a write")
    os.makedirs(backup_dir, exist_ok=True)
    stem = os.path.join(backup_dir, os.path.basename(path) + time.strftime(".%Y%m%d-%H%M%S"))
    target = stem + ".bak"
    n = 1
    while os.path.exists(target):
        n += 1
        target = f"{stem}-{n}.bak"
    shutil.copy2(path, target)
    return target


class Table:
    """The first table of a document, with the offsets of every row."""

    def __init__(self, text):
        self.text = text
        m = re.search(r"(?m)^\|===\n", text)
        if not m:
            sys.exit("ABORT: no |=== table")
        self.body_start = m.end()
        end = re.search(r"(?m)^\|===[ \t]*$", text[self.body_start:])
        self.body_end = self.body_start + end.start()
        body = text[self.body_start:self.body_end]
        # cell starts: a "|" at the start of a line
        starts = [mm.start() for mm in re.finditer(r"(?m)^\|", body)]
        if not starts or not body[starts[0]:].lower().startswith("|severity"):
            sys.exit("ABORT: the table does not start with a |Severity header line")
        header_end = body.index("\n", starts[0]) + 1
        cell_starts = [s for s in starts if s >= header_end]
        if len(cell_starts) % CELLS:
            sys.exit(f"ABORT: {len(cell_starts)} cells is not a multiple of {CELLS}")
        self.rows = []
        for i in range(0, len(cell_starts), CELLS):
            group = cell_starts[i:i + CELLS]
            row_end = cell_starts[i + CELLS] if i + CELLS < len(cell_starts) else len(body)
            cells = []
            for j, s in enumerate(group):
                e = group[j + 1] if j + 1 < CELLS else row_end
                cells.append(body[s + 1:e].strip("\n"))
            self.rows.append({
                "start": self.body_start + group[0],
                "end": self.body_start + row_end,
                "cells": [c.strip() for c in cells],
            })

    def anchors(self):
        return set(re.findall(r"\[\[([\w-]+)\]\]", self.text))


def title_of(row):
    return re.sub(r"^\[\[[\w-]+\]\]", "", row["cells"][3]).strip()


def find(table, key):
    hits = []
    for i, row in enumerate(table.rows):
        title = row["cells"][3]
        anchor = re.match(r"^\[\[([\w-]+)\]\]", title)
        if (anchor and anchor.group(1) == key) or title_of(row).startswith(key) or title.startswith(key):
            hits.append(i)
    if len(hits) != 1:
        sys.exit(f"ABORT: {len(hits)} rows match {key!r}")
    return hits[0]


def lint_cells(cells, anchors, where):
    problems = []
    for name, cell in zip(NAMES, cells):
        plain = re.sub(r"`[^`]*`", "", cell)
        if re.search(r"(?<!\\)\|", plain):
            problems.append(f"{where} {name}: a literal pipe splits the cell; write \\| or reword")
        if cell.count("`") % 2:
            problems.append(f"{where} {name}: odd number of backticks")
        if re.search(r"\"`|`\"", cell):
            problems.append(f"{where} {name}: a quote next to a backtick reads as a curved quote; put a space or reword")
        if re.search(r"(?m)^\s*(\*{1,2}|-|\.)\s+\S", cell):
            problems.append(f"{where} {name}: a list marker at a line start; a default cell does not render lists")
        for ref in re.findall(r"<<([\w-]+)", cell):
            if ref not in anchors:
                problems.append(f"{where} {name}: <<{ref}>> has no anchor in this file; name the row by its title")
    if cells[0] not in ("Very High", "High", "Med", "Low", "Very Low"):
        problems.append(f"{where} Severity: {cells[0]!r} is not Very High, High, Med, Low or Very Low")
    if cells[2] not in ("Do", "Skip"):
        problems.append(f"{where} Recommendation: {cells[2]!r} is not Do or Skip")
    return problems


def render_row(cells):
    return "\n".join("|" + c.strip("\n") for c in cells) + "\n\n"


def read_rows_file(path):
    text = open(path, encoding="utf-8").read().replace("\r\n", "\n")
    rows = []
    for chunk in re.split(r"(?m)^@@ROW@@\n", text):
        if not chunk.strip():
            continue
        cells = [c.strip("\n") for c in re.split(r"(?m)^@@CELL@@\n", chunk)]
        if len(cells) != CELLS:
            sys.exit(f"ABORT: a row in {path} has {len(cells)} cells, not {CELLS}")
        rows.append(cells)
    return rows


def insert_at_end(text, table, block):
    before = text[:table.body_end]
    if not before.endswith("\n\n"):
        block = "\n" + block
    return before + block + text[table.body_end:]


def check_after(path_text, old_table, expect_delta, changed, label):
    new_table = Table(path_text)
    if len(new_table.rows) != len(old_table.rows) + expect_delta:
        sys.exit(f"ABORT: {label}: {len(new_table.rows)} rows, expected {len(old_table.rows) + expect_delta}")
    old_cells = [r["cells"] for r in old_table.rows]
    new_cells = [r["cells"] for r in new_table.rows]
    unchanged_old = [c for i, c in enumerate(old_cells) if i not in changed.get("old", set())]
    unchanged_new = [c for i, c in enumerate(new_cells) if i not in changed.get("new", set())]
    if unchanged_old != unchanged_new:
        sys.exit(f"ABORT: {label}: rows other than the intended ones changed")
    return new_table


def cmd_stats(todo, done):
    for path in (todo, done):
        text, eol = load(path)
        table = Table(text)
        counts = {}
        for row in table.rows:
            status = row["cells"][1]
            word = "No action" if status.startswith("No action") else status.split(" ")[0].rstrip(":")
            key = (row["cells"][0], word, row["cells"][2])
            counts[key] = counts.get(key, 0) + 1
        print(f"{os.path.basename(path)}: {len(table.rows)} rows, {'CRLF' if eol == chr(13) + chr(10) else 'LF'}")
        for (sev, status, rec), n in sorted(counts.items()):
            print(f"  {n:4d}  {sev:9s} {status:12s} {rec}")


def cmd_show(path, key):
    text, _ = load(path)
    table = Table(text)
    row = table.rows[find(table, key)]
    for name, cell in zip(NAMES, row["cells"]):
        print("## " + name)
        print(cell)
        print()


def cmd_lint(todo, done):
    total = 0
    for path in (todo, done):
        text, _ = load(path)
        table = Table(text)
        anchors = table.anchors()
        for i, row in enumerate(table.rows, 1):
            for p in lint_cells(row["cells"], anchors, f"{os.path.basename(path)} row {i}"):
                print(p)
                total += 1
    print(f"{total} problems (older rows may carry some; fix only the rows you touch)")


def cmd_append(path, rows_file, backup_dir):
    text, eol = load(path)
    table = Table(text)
    rows = read_rows_file(rows_file)
    anchors = table.anchors() | set(a for r in rows for a in re.findall(r"\[\[([\w-]+)\]\]", r[3]))
    problems = []
    for n, cells in enumerate(rows, 1):
        problems += lint_cells(cells, anchors, f"new row {n}")
        for a in re.findall(r"\[\[([\w-]+)\]\]", cells[3]):
            if a in table.anchors():
                problems.append(f"new row {n}: anchor [[{a}]] already exists")
    if problems:
        sys.exit("ABORT:\n" + "\n".join(problems))
    saved = backup(path, backup_dir)
    new_text = insert_at_end(text, table, "".join(render_row(c) for c in rows))
    start = len(table.rows)
    check_after(new_text, table, len(rows), {"new": set(range(start, start + len(rows)))}, path)
    save(path, new_text, eol)
    print(f"appended {len(rows)} rows to {path}; backup {saved}")


def replace_status(row_text, new_status):
    lines = row_text.split("\n")
    # the second cell is the second line that starts with "|"
    seen = 0
    for i, line in enumerate(lines):
        if line.startswith("|"):
            seen += 1
            if seen == 2:
                lines[i] = "|" + new_status
                return "\n".join(lines)
    sys.exit("ABORT: no Status cell")


def cmd_status(path, key, new_status, backup_dir):
    text, eol = load(path)
    table = Table(text)
    i = find(table, key)
    row = table.rows[i]
    if "\n" in row["cells"][1]:
        sys.exit("ABORT: the Status cell spans lines; edit it by hand")
    saved = backup(path, backup_dir)
    new_text = text[:row["start"]] + replace_status(text[row["start"]:row["end"]], new_status) + text[row["end"]:]
    new_table = check_after(new_text, table, 0, {"old": {i}, "new": {i}}, path)
    if new_table.rows[i]["cells"][1] != new_status:
        sys.exit("ABORT: the Status did not change")
    save(path, new_text, eol)
    print(f"row {i + 1} of {path}: Status -> {new_status}; backup {saved}")


def cmd_move(todo, done, key, new_status, backup_dir):
    ttext, teol = load(todo)
    dtext, deol = load(done)
    ttable = Table(ttext)
    dtable = Table(dtext)
    i = find(ttable, key)
    row = ttable.rows[i]
    moved = replace_status(ttext[row["start"]:row["end"]], new_status).rstrip("\n") + "\n\n"
    refs = set(re.findall(r"<<([\w-]+)", moved))
    missing = refs - dtable.anchors() - set(re.findall(r"\[\[([\w-]+)\]\]", moved))
    if missing:
        print(f"WARNING: the moved row refers to anchors not in {os.path.basename(done)}: {sorted(missing)}")
    remaining_refs = set(re.findall(r"<<([\w-]+)", ttext[:row["start"]] + ttext[row["end"]:]))
    lost = remaining_refs & set(re.findall(r"\[\[([\w-]+)\]\]", moved))
    if lost:
        print(f"WARNING: rows left in {os.path.basename(todo)} refer to anchors that move away: {sorted(lost)}")
    tsaved = backup(todo, backup_dir)
    dsaved = backup(done, backup_dir)
    new_t = ttext[:row["start"]] + ttext[row["end"]:]
    new_d = insert_at_end(dtext, dtable, moved)
    check_after(new_t, ttable, -1, {"old": {i}}, todo)
    new_dtable = check_after(new_d, dtable, 1, {"new": {len(dtable.rows)}}, done)
    if new_dtable.rows[-1]["cells"][3] != row["cells"][3]:
        sys.exit("ABORT: the moved row is not the last row of DONE")
    save(todo, new_t, teol)
    save(done, new_d, deol)
    print(f"moved {title_of(row)[:80]!r} to the end of {done} as {new_status!r}; backups {tsaved}, {dsaved}")


def main():
    args = sys.argv[1:]
    backup_dir = None
    if "--backup-dir" in args:
        at = args.index("--backup-dir")
        backup_dir = args[at + 1]
        args = args[:at] + args[at + 2:]
    if not args:
        sys.exit(__doc__)
    cmd, rest = args[0], args[1:]
    if cmd == "stats":
        cmd_stats(*rest)
    elif cmd == "show":
        cmd_show(*rest)
    elif cmd == "lint":
        cmd_lint(*rest)
    elif cmd == "append":
        cmd_append(rest[0], rest[1], backup_dir)
    elif cmd == "status":
        cmd_status(rest[0], rest[1], rest[2], backup_dir)
    elif cmd == "move":
        cmd_move(rest[0], rest[1], rest[2], rest[3], backup_dir)
    else:
        sys.exit(__doc__)


if __name__ == "__main__":
    main()
