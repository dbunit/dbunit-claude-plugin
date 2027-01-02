---
argument-hint: '[feature] [release folder]'
name: feature-plan
description: Writes a feature's implementation plan from its decided requirements and design - the change to each component against a named commit (keep, rename, move, change, add, or remove), phases that each name the requirement IDs they build and the tests that prove them, where each commit goes by the CLAUDE.md commit rules, the checks of each phase and before the merge, a Status column, and the notes a building agent needs. It writes the plan only when no decisions row is open and the design's trace table has no gap. Use it whenever the user asks to write, draft, or update the implementation plan, the build plan, or the phases of a feature, or to say what is left before a feature can be built. Do not use it to review the requirements and design (dbunit:feature-docs-review), to decide rows (dbunit:feature-decide), to build the phases, or for a code findings plan (dbunit:code-review-find).
---

# Write a feature's implementation plan

The shell starts at the repository root. `${CLAUDE_PLUGIN_ROOT}/references/feature-documents.adoc` holds the rules of the plan (its Rules for the Implementation Plan) and of the documents it builds from.

## The repository

The repositories that use this skill differ in their layout, tools, and rules. Before the preconditions, run `python -I -X utf8 "${CLAUDE_PLUGIN_ROOT}/scripts/dbunit_repository.py" facts .`, and read the page that it names, the facts page of the repository. It gives the checks of each phase and before the merge. Leave out what the page says the repository does not have, and say so in the report. The repository's `CLAUDE.md` wins where the two differ. When the command prints `none`, take the facts from the `CLAUDE.md` and the build files, and say in the report what you assumed.

## Preconditions

Read the feature's checklist (`<feature>-checklist.adoc` next to the decisions document) first. Check these before writing; when one fails, report what blocks the plan and stop.

* **No open row.** Read every row's Status cell of the feature's decisions document on disk (`$DBUNIT_PLANS_DIR/todo/<release folder>/`). Every row other than `Skip` has a Decided line. A decided row whose outcome is not yet in the requirements or the design is open too.
* **No gap.** Run the script of `dbunit:feature-docs-review` on the pair. It reports no `design-uncited`, `design-no-trace`, or `trace-missing-id`.
* **Committed.** The requirements and the design are committed (`git status`), so that the plan names the commit it reads them at. When they are not, offer the commit.

## Where it goes

`$DBUNIT_PLANS_DIR/todo/<release folder>/<feature>-implementation-plan.adoc`, never in the repository. Name the head commit at the top: every line number in the plan is at that commit.

## What it holds

1. **Sources.** The requirements, design, and decisions documents, and the commit at which the plan reads the code.
2. **Components.** A table with the columns Component, Change, Requirement IDs, Rows, and Now. Change is keep, rename, move, change, add, or remove. Now is the file at the head commit, or "new". Every type the design names has a row; so does every class the change removes.
3. **Phases.** One table per phase with the columns ID (such as `P2.3`), Status, Step, Requirement IDs, Tests, and Commit. A step is one commit's worth of change, with its documentation and its `changes.xml` in the same step. Tests names the test classes and methods that prove the IDs, new or changed, by the naming rules of `CLAUDE.md`; a probe that shows a row's behaviour becomes one of them. Commit names where the step goes (below). Status is `TODO`, `Doing`, `Partial Done`, `Done` with the commit hash, or `Skip`.
4. **Checks.** Those of each phase and those before the merge, including the process items that the requirements leave to the plan: the usage scenarios' integration tests and what they run on (the database profiles or the Eclipse releases), a sweep of the messages, and the CI jobs.
5. **Notes for Processing.** A flat list for the building agent (below).

## Phases

* Put renames, moves, and small API first, so that later phases use the final names.
* Group the steps that share a mechanism or a class, so that one session holds what it needs.
* One phase per session, ending in verified local commits that the maintainer reviews before the next. Never push.
* Say which phases land together in one pull request. The free review services skip a large one, so estimate the size of each, and plan several for a large feature, each complete and proven on its own. `python -I -X utf8 "${CLAUDE_PLUGIN_ROOT}/skills/pr-create/scripts/branch_size.py" .` prints the limits, and the building agent checks the size with it after each phase.
* Name a model for each phase: one that is specified to the letter can go to a smaller model; one that rests on the internals of JUnit, Spring, a driver, Maven, or Eclipse, or on the loading of an optional library, goes to the strongest, as a wrong guess there passes the unit tests and fails later. Whichever model builds a phase, a review of its commits with `dbunit:commit-rules-review` and a read of the diff against the requirement IDs comes before the next.
* Name the order inside each phase, and say once that the phases rule over any other order the decisions document gives.

## Where each commit goes

For each step, find the branch's own commits that touch its files: `git log --oneline <base>..HEAD -- <files>`, then `git show` each, and `git blame <base>..HEAD -L <lines>` for the lines it changes. `<base>` is the release tag that the branch grows from, when that tag is newer than the branch's fork point from `main`, and else that fork point.

* A change to lines that a branch commit introduced is a `fixup!` of that commit (`amend!` when its message must change).
* A change to code on `main` or released is a commit of its own.
* Code on `main` but in no release changes no released behaviour: no `!`, no `BREAKING-CHANGE` footer, and no GitHub issue. Reword the `changes.xml` actions of the release that name the changed API instead of adding actions; remove the action of a removed feature.
* Never a `fixup!` of another author's commit without the maintainer's approval.

## Notes for Processing

Write these into the plan, each fitted to the feature:

* Read every Status cell on disk first. A `Skip` row is out of scope; only decided rows are built. The Decided line in a row's title cell rules, with the Amended lines under it; an Options pick that differs from it is history.
* Line numbers are at the named commit. An autosquash moves lines and hashes, so find each place by its text.
* A rename uses `git mv`, and finds every mention of the old name: code, messages, test names, site pages, anchors, `site.xml`, and `changes.xml`.
* A prototype patch is evidence, not code. Apply it to a snapshot of the commit it was made on to read it, and port it by hand, with Javadoc and tests by the repository rules.
* Tests that pin a behaviour the decisions change are changed, not kept.
* Verify each step by the checks of the facts page: the tests and the tip checks, the site when a page changes, and the database checks that the step needs.
* Set each step's Status as it lands: `Doing`, then `Done` with the commit hash.

## Report

In the checklist, set the plan-written row to Done with the plan's path, and the build row's evidence to the plan's phases; the build's per-step status stays in the plan.

In chat: the path of the plan, the phases each in a line with its IDs and model, the steps that are `fixup!` commits and of which commits, and anything the preconditions left open. Commit nothing; the plan is not in the repository.

## What this skill does not do

It does not review the documents (`dbunit:feature-docs-review`), decide rows (`dbunit:feature-decide`), or build a phase.
