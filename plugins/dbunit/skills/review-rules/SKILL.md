---
argument-hint: '[branch or pull request] [base] [for a merge|--strict]'
name: review-rules
description: Checks a commit range (a branch, a pull request head, or a branch before its merge) against the repository's written rules - commit message format, commit placement, changes.xml entries, Java and test conventions, site AsciiDoc traps, and line endings - with a script for the mechanical rules and a checklist for the ones that need judgement. It reports; it changes nothing unless asked. Use it whenever the user asks whether commits, a branch or a pull request follow the rules of the repository or the CLAUDE.md conventions, to lint commit messages or changes.xml, or as the rules step of another skill of this plugin (dbunit:review-pr, dbunit:issue-work, dbunit:review-code-find). Do not use it to find behavioral bugs (dbunit:review-code-find), to review commits for squashing (dbunit:review-commits-squash), or to check that messages and changes.xml entries are accurate for the changes (dbunit:review-commits-accuracy).
---

# Check a commit range against the rules

Paths such as `scripts/` and `references/` are relative to this skill's folder, `${CLAUDE_SKILL_DIR}`. The shell starts at the root of the repository under review. Run Python as `python -I -X utf8 <script>`. The reference files write `<plugin>` for `${CLAUDE_PLUGIN_ROOT}`.

`references/rules-checklist.md` is the list of rules, each with its source in CLAUDE.md, the script's rule name and its level. Read it before judging hits.

## The repository

The repositories that use this skill differ in their layout, tools, and rules. Before step 1, run `python -I -X utf8 "${CLAUDE_PLUGIN_ROOT}/scripts/dbunit_repository.py" facts .`, and read the page that it names, the facts page of the repository. It says what differs there for the rules. Leave out what the page says the repository does not have, and say so in the report. The repository's `CLAUDE.md` wins where the two differ. When the command prints `none`, take the facts from the `CLAUDE.md` and the build files, and say in the report what you assumed.

## 1. Fix the range

* **Head.** `HEAD`, a branch, or a pull request. For a pull request, run `git fetch --no-prune origin '+<head>:refs/pr/<n>' '+refs/heads/<base>:refs/remotes/origin/<base>'`, with the `headRefOid` and the `baseRefName` that `gh pr view <n> -R <repo> --json headRefOid,baseRefName` prints, and use `refs/pr/<n>`. `python -I -X utf8 "${CLAUDE_PLUGIN_ROOT}/scripts/dbunit_repository.py" repository .` prints `<repo>`. With an old copy of the base, the range also has commits of the base. When `origin` is a fork, run it in a clone of the original, as the base of the fork can be old too. Do not fetch `refs/pull/<n>/head`: it can lag behind the head. Never check a pull request out in the working checkout.
* **Base.** The release tag that the branch grows from, when that tag is newer than the branch's fork point from the default branch, and else that fork point, unless the user names another base. `python -I -X utf8 "${CLAUDE_PLUGIN_ROOT}/scripts/dbunit_repository.py" base . <head>` prints it. For a pull request, its base branch.
* The script reads only through git, so the working tree, its CRLF line endings and uncommitted changes do not matter. Commit first anything that should be checked.

## 2. Run the script

```
python -I -X utf8 "${CLAUDE_SKILL_DIR}/scripts/check_rules.py" . <base> <head> --json <work>/rules.json
```

It leaves out the rules of the repository's `skipRules` setting, and names them in the output.

Add `--strict` for a merge check: leftover `fixup!`, `amend!` and `squash!` commits are then ERROR, not NOTE. It exits 1 when there is an ERROR.

It checks commit messages commit by commit, file content on the lines the range adds, and the names of the classes that the range adds or renames, so older code does not drown the signal. A class that only moves to another folder keeps its name, so the script does not check that name. When the range takes the pom to a release version, it also checks that the build timestamp changed. The diff ignores a CR at the end of a line, so a file committed with CRLF line endings shows only its real changes; the `eol-crlf-blob` rule still reports it when git would not leave the blob as it is (see the checklist).

After a change to `check_rules.py`, run `python -I -X utf8 "${CLAUDE_SKILL_DIR}/scripts/test_check_rules.py" <empty work dir>`. It must print that every rule behaves. A new rule needs a breaking case and a passing case in it.

## 3. Judge the hits

* **ERROR** breaks a written rule. Confirm it on the line, then name the commit that introduced it: `git log -L<line>,<line>:<file> <base>..<head>`, or `python -I "${CLAUDE_PLUGIN_ROOT}/skills/review-code-find/scripts/blame_owners.py" . <head> <base> <file> <from> <to>`.
* **WARN** is a heuristic. Read the code: a `final` wrapper, a JavaDoc that an interface already gives, or a Logger after a constant may be right.
* Then walk the checklist's judgement items that fit the range, such as topics per commit, docs in the commit of the change, and the checks that the facts page wants for some changes. Run the tools it names only where the range calls for them, and say which you skipped.

## 4. Report

In chat, ERROR first: one line per rule with its count, then each hit with its commit or `file:line` and the fix. Group hits a single change fixes, such as one reworded commit message or one file's line endings. For each fix, say how it lands:
* a change to a commit not yet on main: a `fixup!` of that commit, or an `amend!` for its message;
* a change to code on main or released: a commit of its own.

Make no change, commit, push or comment unless the user asks. When asked, follow CLAUDE.md for the commits.

## What this skill does not do

It does not judge whether the code is right; that is a code review (`dbunit:review-code-find`, or `/code-review` for a quick look). It does not reorder or squash commits (`dbunit:review-commits-squash`), and it does not check issue state on GitHub (`dbunit:review-issues-status`). It does not check that a message or a `changes.xml` entry is true of the change (`dbunit:review-commits-accuracy`).
