---
argument-hint: '[plan] [findings and options]'
name: code-review-fix
description: Executes a "Code Review Findings and Fix Plan N" document. It implements the chosen options test first, places each change as a fixup!, amend! or ordinary commit, prepares or creates the GitHub issues the plan calls for, verifies with an autosquash dry run and the repository's own checks, and records Status and Processed notes in the plan. Use it whenever the user asks to process, do, perform, or execute a findings plan or some of its findings ("do plan 48 per your recommendations", "process F2 and F4 with option B", "perform the plan"). Do not use it to write a new plan (dbunit:code-review-find) or for GitHub PR review threads.
---

# Process a findings plan

Paths such as `scripts/` are relative to this skill's folder, `${CLAUDE_SKILL_DIR}`. The shell starts at the root of the repository under review. The review skill's scripts are in `${CLAUDE_PLUGIN_ROOT}/skills/code-review-find/scripts/`.

A findings plan was written so that this session can execute it without the review's context. The plan is the spec. Its "Instructions for the processing agent" section, the repository `CLAUDE.md`, and the user's words in chat are the rules, in rising order of authority.

## The repository

The repositories that use this skill differ in their layout, tools, and rules. Before step 1, run `python -I -X utf8 "${CLAUDE_PLUGIN_ROOT}/scripts/dbunit_repository.py" facts .`, and read the page that it names, the facts page of the repository. It gives the snapshot command, the tip checks, and the database checks. Leave out what the page says the repository does not have, and say so in the report. The repository's `CLAUDE.md` wins where the two differ. When the command prints `none`, take the facts from the `CLAUDE.md` and the build files, and say in the report what you assumed.

## 1. Before touching anything

* Read the whole plan, including every finding's *Commit as*, *Tests* and options.
* Check the checkout:
  * `git status` shows only the untracked local files the plan names.
  * The branch is the plan's.
  * `git log --oneline -1` matches the plan's head.

  The branch may have been rewritten since the plan was written, for example autosquashed. Find the targets by subject (`git log --format='%h %s' <base>..HEAD | grep -F '<subject>'`) and say that they moved. Here and below, `<base>` is the release tag that the branch grows from, when that tag is newer than the branch's fork point from the default branch, and else that fork point.
* Make a backup branch, `<prefix>backup/<branch>-<yyyymmdd>-preplan<N>`, with the person's branch prefix that CLAUDE.md describes. Work on the plan's branch, never on `main`.
* **Decisions.** Implement a finding marked *Needs maintainer decision: No* as written. Implement the others only with the option the maintainer chose.
  * "Per your recommendations" means the options marked recommended.
  * If a needed choice is missing, ask. First explain what happens today with a small example, then each option's good and bad, then your pick. The plan's option text is shorthand.
  * An option to "keep" is implemented by recording `No action`.

## 2. Follow the plan's order and method

The plan's order and method, and the maintainer's words, win over a better idea of yours. If the plan turns out to be wrong at a point, stop and ask before doing it another way. Examples: a sentence it asks for would be false, a target commit does not fold, or a fix needs another file. Small, forced deviations, such as an extra test file or a different hunk owner, can go ahead. Record each one in the finding's *Processed* paragraph and in the final report.

Deviations and new findings that need a decision become the next findings plan, written with the `dbunit:code-review-find` skill. Offer to write it.

## 3. Each finding: test first

1. Write the new tests from the plan's *Tests* and run them on the unfixed code. They must fail for the reason the finding gives. A test that passes before the fix tests nothing.
2. Make the fix, then run the touched test classes and the plan's probe on a compiled copy (`"${CLAUDE_PLUGIN_ROOT}/skills/code-review-find/scripts/run_probe.py"`; `snapshot.sh` for the copy).
3. For a new rule, mutate one line of the fix (flip a guard, change a constant). Check that exactly the intended tests fail, then revert the mutation.
4. Update the docs and Javadoc the finding names, in the same commit as the code.
5. Released code gets a `changes.xml` action, as `CLAUDE.md` describes, written as one plain-text line. When it brings a theme that the release's `description` attribute does not name yet, extend the description too. Unreleased code gets neither, and neither does a documentation-only change: one to only site pages, the README, Javadoc, or code comments.

**Editing files.** On Windows with `core.autocrlf=true`, the working tree is CRLF, and multi-line exact-match edits often fail. Use `python -I -X utf8 "${CLAUDE_SKILL_DIR}/scripts/crlf_edit.py" <spec.py>`. It applies `EDITS = [(path, old, new)]` written with LF line ends, requires each `old` to occur exactly once, keeps each file's line ending, and writes nothing unless every edit applies.

**Rules reviews keep catching**, beyond `CLAUDE.md`:
* Write Javadoc, docs, and exception and log messages in the active voice (CLAUDE.md "Writing"). Sweep added lines by eye; a regex misses wrapped lines.
* Use neutral table names (ACCOUNT, CUSTOMER, TRANSACTION).
* A likely misconfiguration fails with an explanation; it never passes silently.
* The rules of the facts page, under "Rules reviews keep catching".

## 4. Commits

Follow the commit rules of `CLAUDE.md`. They cover message format, fixups, atomic topics, `changes.xml` and other authors' commits. In addition:

**Placement.** Re-check the plan's *Commit as* against the current tree. Run `python -I "${CLAUDE_PLUGIN_ROOT}/skills/code-review-find/scripts/blame_owners.py" . HEAD <base> <file> <from> <to>` on the lines each hunk changes:
* Lines owned only by the base get an ordinary commit.
* Otherwise the change is a `fixup!` of the latest branch owner of the changed lines.
* A hunk that uses something a later commit added goes into that later commit.

**Placement traps:**
* A `changes.xml` action is one long line that several commits rewrite. Its hunk goes in its own `fixup!` of the last commit that touched that line.
* Edits that touch a line a later commit changed conflict. So does an insertion where a later commit also inserted. Narrow the hunk, keep the neighbouring lines byte-identical, or move the hunk to the later commit.
* An ordinary commit that edits a line a fixup also edits must be created after that fixup.

**Messages.** When fixups make a target's message untrue, add one `amend!` per target, created after that target's last fixup. It holds the full new message after its `amend! <subject>` line and keeps the original trailers. Commit with `git commit -F <message file>`. Stage an explicit file list per commit, and run `git status` before each commit.

**Issues.** Only released code gets an issue, and a documentation-only change gets none. Create it only once the maintainer has chosen an option that needs one, with the `dbunit:issue-create` skill. The skill checks that the code is released, searches for duplicates, takes the labels, type and assignee from a sibling issue, sets the milestone, and points out a reserved REUSE ME number to repurpose. Without triage rights, or when the maintainer does not approve the dry run, write the title, body and suggested labels into the finding's *Processed* paragraph for the maintainer to file, and leave `Refs:` and the `changes.xml` issue number for later.

## 5. Verify, in proportion

* **Autosquash dry run.** Run `bash "${CLAUDE_SKILL_DIR}/scripts/dryrun_autosquash.sh" . <work dir>`. It first prints the upstream it squashes onto: the release tag that the branch grows from, or the branch's fork point from the default branch. It must report no conflict, an equal tree, no leftover fixups, and unchanged authors and dates. When it names a tag that stays on the old commits, name the tag in the report, and ask before the real squash. A conflict stops at the first one, so fix it and run again. Afterwards remove the worktree and the `dryrun-squash` branch.
* **Fixup targets.** At each rewritten fixup target in the dry-run worktree, compile and run the touched test classes. Do this only at the targets, not at every commit. Compile every commit only when a fixup renames or removes something later commits use, and ask before you do.
* **Tip checks.** Run `bash "${CLAUDE_SKILL_DIR}/scripts/verify_copy.sh" . <work dir> <name>` in the background. It runs the steps of the repository's `tipChecks` setting on a copy of the commit and the working tree's changes, and writes one status line per step.
* **Probes.** Rerun the plan's probes on a compiled copy of the fixed tree and append the output to the plan's `probe-results.txt`.
* **Size.** Run `python -I -X utf8 "${CLAUDE_PLUGIN_ROOT}/skills/pr-create/scripts/branch_size.py" .`, with `--base <branch>` for work that goes to a release branch. When the branch passes a limit or soon will, propose how to split it, as `dbunit:pr-create` describes.
* **Database checks.** Run those that the facts page gives, when the change calls for them. Their scripts are in `${CLAUDE_SKILL_DIR}/scripts/`. Read the "Tests run:" lines, not only the exit codes.

Run long jobs in the background and wait for the completion notice; polling them across many turns costs tokens.

## 6. Record and report

**In the plan doc**, edited with `crlf_edit.py`:
* Flip each Summary Status cell as its commit lands, not at the end. Use exactly `TODO`, `Doing`, `Partial Done`, `Done <hash>` or `No action`.
* Write what belongs to one finding in a `*Processed (<date>).*` paragraph under it: the option, the commits, the issue, its tests, and any deviation with its reason.
* Write what belongs to the whole plan in a flat `== Processing log` after the findings: the autosquash dry run, the checks at the tip, the database runs, and the squash. The log has no bullet per finding.
* Add a `|Processed |` row to the header table: the date, the options, the number of commits, "nothing is pushed", and the backup branch.

**Leave alone.** Don't move the plan or touch a considered table; those are separate requests.

**Report** in this order:
1. Take every hash from a fresh `git log --oneline <base>..HEAD` run after the background work ended. Hashes noted earlier may have moved. If they did, `git reflog --date=iso` and `git patch-id --stable` show what moved.
2. List the commits, the issues, the verification results, and the deviations.
3. Offer the next steps: the deviations plan, and squashing.

**Squashing**, only when asked:
1. Make a backup branch.
2. Run `GIT_SEQUENCE_EDITOR=true git -c rerere.enabled=false rebase --autosquash <upstream>`, with the upstream that the dry run printed. Without `-i` it needs no editor. Some GUI clients drop `amend!` messages, so use the command line.
   * When other local branches end inside the range, as in a stack of branches, add `--update-refs`, which moves each of them to its rewritten commit. Without it they keep the unsquashed commits. Back up each of them in step 1, and check in step 3 that each one has its own commits and no leftover fixup.
   * Git refuses the rebase in a checkout with uncommitted changes. Run it in a clone instead, fetch the result, and move each branch with `git update-ref <ref> <new> <old>`. The tip trees are equal, so the checkout and its uncommitted changes stay as they are.
3. Check that the tip tree equals the pre-squash tip and that `Refs:` lines survived.

Never push and never open a pull request unless told to.
