---
name: review-considered
description: Maintains the considered-items tables of a dbUnit repository, <branch>-findings-plan-considered-TODO.adoc and <branch>-findings-plan-considered-DONE.adoc. It merges a findings plan's "Considered and not reported" items into them (an open item becomes a filled TODO row, while checks that found nothing wrong and duplicates get no row), moves rows whose work is now done, re-verifies that TODO rows still hold at the head, and fills in rows the maintainer pasted with only a title and description. Use it whenever the user asks in a dbUnit repository to update, fill or re-verify the TODO Yet table, the considered table or file, or to add a plan's considered or row items ("update the TODO Yet table with the items from plan 21", "fill out all the columns", "verify the TODO rows are still valid"). Do not use it to write or process a findings plan (dbunit:review-code-find, dbunit:review-code-fix).
---

# Merge into the considered tables

Paths such as `scripts/` are relative to this skill's folder, `${CLAUDE_SKILL_DIR}`. The shell starts at the root of the repository. The skill works the same in every dbUnit repository, so it needs none of the facts in `${CLAUDE_PLUGIN_ROOT}/repos`.

The considered tables record every candidate a review looked at and did not report as a finding:
* **TODO table:** open work, and rows the maintainer set to `Skip`.
* **DONE table:** what was resolved or checked. A row reaches DONE in only one way: a TODO row moves there once its work is done, it is merged into another row, or the maintainer decides on no action. Nothing from a findings plan goes straight into DONE: not its own findings (F1..Fn), and not a check that found nothing wrong.

The maintainer chooses later findings plans from the TODO table, so each row has to stand alone. It needs a claim for a title, a location with current line numbers, the evidence, a candidate action, and honest reasons both ways.

The files are next to the findings plans, under `DBUNIT_PLANS_DIR` (set in the repository's `.claude/settings.local.json` under `"env"`; ask if it is unset): `<branch>-findings-plan-considered-TODO.adoc` and `-DONE.adoc`. Both are CRLF. They may be open in the maintainer's editor, where an unsaved buffer would overwrite your edit, so say when you changed them. The `-TODO-<release>-feature-rows.adoc` list is the maintainer's index of in-scope rows. Don't edit it unless asked; tell the maintainer which of its lines your changes make stale.

## Row format

Each table has seven cells per row, in this order:

1. **Severity:** `Very High`, `High`, `Med`, `Low` or `Very Low`. The table spells it `Med`, while the plans write "Medium". It is the impact if the item is left as it is, independent of the recommendation.
2. **Status:** `TODO`, `Skip` (only the maintainer sets this), `Partial Done <hash>`, `Done <hash>`, `No action`, `Duplicate of <<anchor,...>>`, or `Obsolete: merged into <<anchor,...>>`.
3. **Claude Recommendation:** `Do` or `Skip`, nothing else. If a row offers options, say in chat which one `Do` means.
4. **Title:** a claim, for example "X does Y, and no page says so", optionally led by an anchor `[[kebab-name]]`.
5. **Description:** it starts with "Location: `path:line` ... Checked at `<live head>`.", then the facts and the probe evidence, then `*Candidate action:* ...`.
6. **Reasons to Do It:** prose.
7. **Reasons to Not Do It:** prose.

Cells are prose paragraphs. A default cell does not render lists, so don't use `*` or `-` bullets. A literal `|` splits a cell. A `"` next to a backtick renders as a curved quote. A `<<ref>>` works only to an anchor in the same file; name a row in the other file by its title.

## Merging a plan's Considered items

The source is the plan's `== Considered and not reported` section, including items marked *row*. For each bullet, decide:

* **Open work** gets a TODO row with every cell filled. This covers a defect not fixed, docs that do not say something, or an optional action. A row that still offers "optionally ..." or "later ..." stays in TODO.
* **A check that found nothing wrong** gets no row in either table. It is a verification result, not an action, and it stays in the plan's Considered section. Name it in the report as left out. Existing `No action` rows stay as they are.
* **A duplicate of an existing row** gets no row; drop it. If it brings a new fact, fold that fact into the existing row in place and say so in the report.
* **A point the plan never ran** ("not re-traced", "not probed") gets no row.
* **The plan's own findings (F1..Fn)** never go in either table. They live in the plan's Summary and Processed notes. Remove any that a processing session added.

Search for duplicates with `python -I -X utf8 "${CLAUDE_SKILL_DIR}/scripts/considered_ops.py" show <doc> <title prefix or anchor>`. For a keyword search, use `python -I -X utf8 "${CLAUDE_PLUGIN_ROOT}/skills/review-code-find/scripts/considered_rows.py" <doc> <regex>...`.

Before writing "Checked at", re-read `git log --oneline -1`; the maintainer autosquashes in this checkout. Take line numbers from the head, not from the plan's reviewed head. If a bullet's claim matters and was never run, probe it before writing the row: plans have misread their own evidence, and a probe has corrected a plan claim more than once.

## Status sweep: rows the work completed

Use `git diff --name-only <plan's reviewed head> HEAD` (a hash orphaned by a squash still works with `git diff`). Map those files onto every TODO row that cites them, and read each such row against the code at HEAD:

* A row whose candidate action is now done moves to the end of DONE as `Done <hashes>`. If it was done another way than the row proposed, add a `*Done instead:*` paragraph. If a later change altered it, add `*Changed later:*`.
* Done in part means `Partial Done <hash>`, and the row stays in TODO.
* A row the maintainer set to `Skip` stays in TODO; leave the maintainer's statuses alone. If a `Skip` looks worth reopening, ask.
* Merging duplicate rows takes three steps. Append one new row with the merged facts and an anchor. Set each old row to `Obsolete: merged into <<anchor,...>>`. Then move the Obsolete rows to DONE.

When the ask is "verify the TODO rows are still valid", change only Status cells unless told otherwise. Report drifted facts and line numbers without refreshing them, and offer the refresh.

## Filling pasted rows

The maintainer sometimes pastes rows with only a title and a description. Fill in Severity, Status, Recommendation and both Reasons cells. Rewrite the title as a claim, and correct the description against the code at the head, probing where it matters. Do it row by row, and report any row whose premise was wrong.

## Editing

Use `scripts/considered_ops.py`; it is the only safe way to touch these tables:

```
python -I -X utf8 "${CLAUDE_SKILL_DIR}/scripts/considered_ops.py" stats  <todo> <done>
python -I -X utf8 "${CLAUDE_SKILL_DIR}/scripts/considered_ops.py" append <doc> <rows file> --backup-dir <scratchpad>/considered-backup
python -I -X utf8 "${CLAUDE_SKILL_DIR}/scripts/considered_ops.py" status <doc> <title prefix|anchor> "<new status>" --backup-dir ...
python -I -X utf8 "${CLAUDE_SKILL_DIR}/scripts/considered_ops.py" move   <todo> <done> <title prefix|anchor> "<new status>" --backup-dir ...
python -I -X utf8 "${CLAUDE_SKILL_DIR}/scripts/considered_ops.py" lint   <todo> <done>
```

For each write, the script does the following:
* backs the file up;
* keeps CRLF;
* requires exactly one matching row;
* asserts that only the intended rows changed and that the row count moved as expected;
* lints the touched cells.

A rows file holds the cells without their leading `|`, separated by a line `@@CELL@@`, and rows separated by `@@ROW@@`. For an edit inside a cell (a new paragraph or a refreshed line number), use `"${CLAUDE_PLUGIN_ROOT}/skills/review-code-fix/scripts/crlf_edit.py"`. Anchor it on text that occurs exactly once, then run `lint` and `stats` again.

## Report

Give the counts before and after, as TODO n→m and DONE n→m. List each new row (severity, recommendation and title), each moved row, each dropped duplicate and the row it duplicates, and any judgment calls. Name facts you found stale but did not change, and say what you would refresh. Update the plan's project memory entry with what went into the tables. The backups live in the scratchpad, which is gone after the session, so say that too.
