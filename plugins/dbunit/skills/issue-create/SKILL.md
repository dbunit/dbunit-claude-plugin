---
argument-hint: '[problem or feature] [similar issue] [milestone]'
name: issue-create
description: Prepares and creates a GitHub issue the repository's way - checks that the code is released (a defect only in unreleased code gets no issue, nor does a documentation-only change), searches open and closed issues for duplicates, writes the body in the Problem / Steps to reproduce / Actual result / Expected result form about committed code only, takes the labels, type and assignee from a sibling issue, sets the milestone of the release the fix ships in (the next minor release by default), and creates it only after a dry run the user approved. Use it whenever the user asks to create, file, open or raise a GitHub issue, to record a problem found in passing (a flaky test, an unrelated bug, tech debt), or when another skill of this plugin needs an issue number (dbunit:review-code-fix, dbunit:issue-work, dbunit:review-address). Do not use it to check or fix the state, labels or milestones of existing issues (dbunit:review-issues-status) or to work on an issue (dbunit:issue-work).
---

# Create a GitHub issue

Paths such as `scripts/` are relative to this skill's folder, `${CLAUDE_SKILL_DIR}`. The shell starts at the root of the repository. Run Python as `python -I -X utf8 <script>`.

## The repository

The repositories that use this skill differ in their layout, tools, and rules. Before step 1, run `python -I -X utf8 "${CLAUDE_PLUGIN_ROOT}/scripts/dbunit_repository.py" facts .`, and read the page that it names, the facts page of the repository. It gives the labels, the milestones, and the project board. Leave out what the page says the repository does not have, and say so in the report. The repository's `CLAUDE.md` wins where the two differ. When the command prints `none`, take the facts from the `CLAUDE.md` and the build files, and say in the report what you assumed.

In the commands, `<repo>` is the GitHub repository, as `python -I -X utf8 "${CLAUDE_PLUGIN_ROOT}/scripts/dbunit_repository.py" repository .` prints it. The scripts find it by themselves.

## 1. Decide whether an issue is due

An issue exists for the users of a release. Create one only for a feature, a bug, or work that changes files, never for a verification task. Before writing one:
* **A bug only in unreleased code** (on the branch or on main, in no release tag) gets no issue. It is fixed as a `fixup!` of the commit that introduced it, and the commit is the record. The script checks this from the lines the bug is about.
* **A documentation-only change** gets no new issue and no `changes.xml` action, even when a release has the text: a change to only site pages, the README, Javadoc, or code comments. When an issue already exists, the commit refers to it. When the text is right and the code is wrong, it is a code fix and gets both. The maintainer can still ask for an issue, for example to fix the text later.
* **A bug the session found and fixed itself** gets an issue only when the user asks, or when it changes behavior users of a release see.
* **A reserved number.** A `changes.xml` action whose text says REUSE ME holds an issue number for the next item. Repurpose that issue (`gh issue edit <n> --title ... --body-file ...`) instead of creating one; the script points it out.
* **One issue per area.** Findings of the same component and behavior share one issue; distinct fixes get their own.

## 2. Write the body

Write it to a file in a temporary folder, never in the repository. For a Bug: `## Problem`, `## Steps to reproduce`, `## Actual result`, `## Expected result`. For a Feature or Task: at least `## Problem`, then what to add or change. Issue 1031 of `dbunit-extension` is a good model.
* Describe the committed code only: name no file, class or plan document that is not committed, and no conversation or review round.
* Put every `@Annotation` and code name in backticks. A bare `@name` notifies the GitHub user of that name.
* Use neutral names in examples (`ACCOUNT`, `CUSTOMER`, `TRANSACTION`), never names from a customer's code.
* Cite GitHub issue numbers, never SourceForge ids.
* Say which releases are affected when you know, such as "every release" or "since 3.4.0".

The title states the defect or the feature in one sentence, with no issue number and no period.

## 3. Dry run

```
python -I -X utf8 "${CLAUDE_SKILL_DIR}/scripts/create_issue.py" . --title "<title>" --body-file <file> \
  --like <sibling issue> [--type Bug|Feature|Task] [--label "<label>"]... [--no-labels] [--assignee <login>] \
  [--milestone <title>] --lines <path>:<from>-<to> [--lines ...]
```

* `--like` copies a sibling's labels, type, and assignees. `--label` adds to the copied labels, and `--type` and `--assignee` replace the copied type and assignees. Without a sibling, pick the labels from `gh label list -R <repo> --limit 200`: an `area:` label, and the labels of the other groups that the repository has, such as `db:` for one database or `format:` for one dataset format. Pass `--no-labels` only when no label of the repository fits, and say so when you show the issue: `--like` then copies no label.
* The milestone defaults to the next minor release (newest `x.y.0` release tag plus one minor), which is not the `changes.xml` SNAPSHOT version. Pass the next patch, such as `--milestone 3.5.4`, for a fix that goes to a release branch or to a work branch cut from one. A minor's work branch that starts at a patch tag takes the default. When that milestone is not open, or no release tag gives the next one, the script says so and names the command that creates one. Ask the maintainer which open milestone to use, or whether to create one and with which title. Create it only after they agree, and pass it with `--milestone`. Where the settings have `"released": false`, no release tag exists, and the repository has no milestones, open or closed, the issue goes without one, and a note says so.
* For a closed milestone, the script names no such command. When its release is out, the checkout can lack the tag: run `git fetch --tags`, and try again. Otherwise ask the maintainer which open milestone to use.
* `--lines` names the code a Bug is about, at `HEAD`; the script blames it and checks the owning commits against the release tags. A backport has another SHA on its release branch, so a line on main can be released though no tag contains its commit: then check the release branch and pass `--no-release-check`, saying why.
* The assignee is whoever does the work. Ask when you are not sure; every `CLAUDE.md` wants one set.

It prints the issue it would create, the similar issues with a word-overlap score, notes and every `PROBLEM`, then the exact command. It exits 1 while a problem remains. Read the similar issues: a `LIKELY DUPLICATE` that is open means adding to it, not filing anew.

## 4. Ask, then create

Creating an issue is visible to everyone and notifies its assignee. Show the user the title, type, labels, milestone, assignee, the body and the similar issues, and create only after they approve, by running the same command with `--create`. It refuses while a problem remains, and without triage rights, when GitHub would drop the labels, milestone and assignee: then give the user the title, body and labels to file.

## 5. After creating

Report the number and URL. The work that references it then carries `Refs: <n>` in its commit footer and `issue="<n>"` on its `changes.xml` action, which the calling skill or the user adds.

Where the repository has a project board, a new issue starts in its Backlog. When its work starts now, or its commit is there already, set the project Status to In progress right away (without asking where the repository's `CLAUDE.md` wants that, and else once the user agrees), with the commands of "When a commit lands" in the `dbunit:review-issues-status` skill; leave an issue for later in the Backlog. The development links are that skill's job too.
