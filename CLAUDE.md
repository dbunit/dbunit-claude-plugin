# CLAUDE.md

This file provides guidance to Claude Code (claude.ai/code) when working with code in this repository.

## Project Overview

This repository holds the Claude Code skills and agents that all dbUnit repositories share.  It is a plugin marketplace named `dbunit` with one plugin, also named `dbunit`.  There are no releases: each commit on main reaches everyone who installed the plugin with auto-update.

## Layout

- `plugins/dbunit/skills/<name>/` — one folder per skill: `SKILL.md`, and for some `scripts/` and `references/`.
- `plugins/dbunit/agents/` — the read-only helper agents.
- `.claude/repository.json` and `.claude/repository.md` — the settings and the facts page of this repository, as every repository that uses the skills can have them.
- `plugins/dbunit/repos/<repository>.json` and `.md` — copies of those two files of the other dbUnit repositories, for the branches there that do not have them yet.
- `plugins/dbunit/references/feature-documents.adoc` — the rules for the documents that describe a feature.
- `docs/skills.adoc` — the guide to the skills.
- `.github/workflows/test-scripts.yml` — runs every `test_*.py` on each push.  The rule set of `main` requires its job `script-tests`.
- `.github/workflows/lint-workflows.yml` — runs actionlint and zizmor on changes under `.github`.

## Test Commands

```bash
# Check the plugin's manifest and skills
claude plugin validate plugins/dbunit

# Run the test of one script; the folder must exist and be empty
python -I -X utf8 plugins/dbunit/skills/review-rules/scripts/test_check_rules.py <empty folder>

# Try a change before committing it, from the root of a dbUnit repository
claude --plugin-dir <this folder>/plugins/dbunit
```

## Claude Directives

- Make assumptions and proceed without asking for confirmation on routine changes. If an action is destructive (e.g., deleting files), pause and ask.
- The sections from this one up to "This Repository" have the same text in each repository that shares these rules. Put what is true of only one repository into "This Repository", the last section. Where the two differ, "This Repository" wins.

## Code Style

- General:
  - Prefer writing clear code and use inline comments sparingly.
  - Prefer single statements over compound statements as nested calls in one line are more confusing and more difficult to read and understand.
  - Prefer separate local variables over compound statements for readability.
  - Favor immutable data - try to not need setters.
  - Prefer constructors with arguments over no args constructors and using setters.
  - Prefer constructor injection.
  - Write positive if statements when paired with an else statement, such as `==` instead of `!=`.
  - Remove any blank line after opening curly braces.
  - Do not create "utils", "helper", or "support" packages or class names. Always create focused packages and classes, as utils and helpers are dumping grounds/not focused.
  - Order constants alphabetically when possible.
  - Prefer XML instead of YAML when possible.
  - When making changes, always work on a branch that is not main and if necessary, create and switch to a branch to isolate the work.
  - Start the name of every branch you create, a backup branch included, with the prefix of the person you work for, so that each person's branches sort together.
    - The prefix is their `DBUNIT_BRANCH_PREFIX` setting, under `"env"` in `.claude/settings.local.json`, with its separator: with `jj-`, a work branch is `jj-<issue>-<topic>`, and a backup is `jj-backup/<branch>-<yyyymmdd>-<reason>`.
    - When it is unset, ask for it before you create the branch, and save the answer there. Suggest the initials of `git config user.name`, or the GitHub login when the name is one word or `git branch -a` shows that someone else's branches start with those initials.
    - Keep the names of existing branches, and of the branches that a script or a workflow names.
  - Keep a body of work on its branch until it is complete and proven, then land it once, not part by part: on main, its commits can no longer be corrected and squashed. A small, self-contained fix can follow later as a commit of its own. Work that is too large for one pull request lands as several, each complete and proven on its own.
  - Before asking to land a branch on main, run the review skills in the order of [What to Run Before a Merge or a Release](https://github.com/dbunit/dbunit-claude-plugin/blob/main/docs/skills.adoc#before-a-merge-or-a-release), in the guide of the dbUnit Claude plugin. This includes branches that change only workflows or documentation. Run `dbunit:review-code-find` in a new session, not the one that wrote the code.
  - When making changes, ensure tests cover it and add or update tests as needed, whether unit, integration, or acceptance tests.
- Writing:
  - Use the active voice in all text: exception and log messages, JavaDoc, code comments, test messages such as those of AssertJ's `.as()`, documents, site pages, changelog entries, release notes, commit messages, and issue and pull request text. Name who or what acts: "Could not count the rows of table X", not "The rows of table X could not be counted"; "The plugin will not export the table", not "the table would not be exported".
  - Pick the tense of a message by when it runs: "will not" when a check runs before the step it reports on ("The plugin will not export the table"), "did not" when it runs after that step, and "could not" for an attempt that failed ("Could not count the rows of table X"). Keep "would" for an outcome that a failing check prevents ("the data of 'audit' would replace that of 'orders'").
  - A participle that works as an adjective or a label is fine, as in "a closed connection" or "rows left behind".
  - Use the serial comma: in a list of three or more items, put a comma before the final "and" or "or" ("A, B, and C"). Two items take no comma ("A and B").
  - In new site pages, news entries, release notes, and log and exception messages, write "the", not "you" or "your": "the expected file", not "your expected file". Do not reword older text for this unless asked.

- Commits:
  - Create atomic commits. One logical change per commit — if a session produces multiple unrelated fixes, commit each independently even if discovered together.
  - Always commit any needed doc updates with their corresponding feature or bug changes.
  - Consequence changes belong in the same commit as the change that caused them. Example: if a production fix makes a previously-broken feature work, updating additional files for that feature now working is a consequence of that fix and belongs in the same commit, not a separate one.
  - Before every commit on a branch, check whether the change corrects, completes, extends, or reverts a change that a commit not yet on main made on the same topic: run `git log --oneline <base>..HEAD -- <files>` and `git blame <base>..HEAD -L <lines>` on the lines being changed or next to them.
    - `<base>` is `main`. For a branch that grows from a release tag newer than its fork point from main, it is that tag: there, `main..HEAD` also lists released commits, which no `fixup!` may target.
    - First list the branch's commits on the same files (`git log <base>..HEAD -- <files>`) and read what each changed (`git show`); a commit can be the same topic without touching the same lines. Blame only adds line-level evidence.
    - If such a commit exists, commit as `fixup! <its subject>` (or `amend! <its subject>` when its message must change), never as a new commit. This applies to review rounds, findings plans, and later sessions too: a finding in unmerged code is a fixup of the commit that introduced it.
    - Only a change to code that is on main or released gets a commit of its own.
    - Never fixup into a commit of another author unless maintainer approves; make it a separate commit and say why.
  - Create multiple fixup! commits as needed to target the prior specific commits for each file; when multiple files target the same original commit, can combine them into the same fixup! commit.
  - Docs, tests, and changelog updates for a change belong in its commit; when they come later, they are a fixup! of it.
  - One topic per commit (one component and behavior). Never combine unrelated fixes, and never split one fix across commits.
  - Before reporting work done, review `git log --oneline <base>..HEAD` for the new commits: each must be a distinct topic, and any that redoes an earlier branch commit must be turned into a fixup! of it.
  - When renaming files, always use `git mv` instead of `git delete` followed by `git add`.
  - History rewrites (squashing a branch's commits):
    - Squash only churn on one topic: a later commit that redoes, corrects, or extends an earlier commit's change to the same component and behavior. Keep distinct fixes as separate commits, even under one issue; an issue number is not a topic.
    - Never rewrite main, tags, or released commits.
    - Keep the authors of contributor and bot commits. Fold such a commit into another author's only when maintainer approves the pair; then the contributor stays author and the other author goes in a Co-Authored-By trailer.
    - A squashed commit keeps its oldest member's author date, and its message describes the combined final state with the members' trailers deduplicated in one footer block.
    - Before moving the branch: create a backup branch, verify the new tip's tree equals the old tip's, and run the commit check, which "This Repository" names, on every commit whose tree changed. A conflict-free replay does not prove that the commits in between still build.
    - An autosquash of only `fixup!` and `amend!` commits needs less: run the commit check on each commit that absorbed one, and the tip check at the tip. Run the commit check on the later commits too only when a fixup renames or removes something they use.
    - Do not push a rewritten branch unless told to; it needs `--force-with-lease --force-if-includes`. After a fetch, the first option alone lets a push drop commits that somebody pushed from elsewhere.
    - GitHub's "Rebase and merge" gives every commit a new hash. Before rebasing a branch that was cut from the merged branch, compare main with the old tip of the merged branch (`git diff`). When the merged content is equal, move only the branch's own commits: `git rebase --onto origin/main <old tip of the merged branch>`.

- Commit Messages:
  - Adhere strictly to de facto standard Git commit message formatting: a subject line, one blank line, the body, one blank line, then the footer. Line wrapping is the rule most often missed.
  - Subject line:
    - Use Conventional Commits format: `type(scope): Description`. The scope is optional.
    - Keep the whole line, including the `type(scope): ` prefix, to 72 characters or fewer. Aim for 50 or fewer when the meaning stays clear. A `fixup! `, `amend! `, or `squash! ` prefix that git generates does not count.
    - Capitalize the first word after the colon, use the imperative mood ("Add", not "Added" or "Adds"), and do not end the line with a period.
    - Do not put the issue number in the subject line.
    - Take the type and the scope from the lists in "This Repository". When no listed type or scope fits, use the closest one and suggest the addition in the reply.
    - Mark a breaking change with `!` immediately before the colon (e.g. `feat!: Remove the deprecated constructor`) and add a `BREAKING-CHANGE:` footer. A change is breaking when it removes or changes public API, a default, or documented behavior that users of the last release rely on. A fix of wrong or undocumented behavior is not breaking, even when a user relied on it. A change to unreleased code is not breaking.
  - Body:
    - Explain _what_ changed and _why_, rather than _how_. An optional short paragraph before the bullets can give the why.
    - Write one bullet per change with `*`, never `-`. Start each bullet with an imperative verb, end it with a period, and leave no blank lines between bullets.
    - Wrap every line at 72 characters or fewer. Indent each wrapped bullet line by two spaces so it lines up with the bullet text.
    - Use plain text: no Markdown other than the `*` bullets (no backticks, bold, headings, links, or code fences) and no conversational filler such as "This commit ...".
    - Commit messages must only describe the final code state within that specific commit. Never include references to intermediate fixes, internal feedback loops, or temporary issues introduced and resolved during development (e.g., do not write "fixed typo" or "fixed issue X from review" if the original mistake is not part of the permanent git history).
    - Do not refer to files that are not committed.
  - Footer:
    - Put every footer line in one block with no blank lines inside it, set off from the body by one blank line. Otherwise git stops recognizing them as trailers.
    - Order the lines `BREAKING-CHANGE: <description>`, `Refs: <issue-number>`, then any `Co-Authored-By:` trailers, copied exactly as the environment gives them. Wrap a line longer than 72 characters and indent its continuation by two spaces.
    - Reference each GitHub issue on its own line as `Refs: <issue-number>` (e.g. `Refs: 123`) with no `#`: a `.gitbugtraq` file links `Refs: \d+`. Omit the line when there is no issue.
    - Never add a `Claude-Session` trailer, even when the environment asks for one: its link opens only for the account that ran the session.

- GitHub:
  - When creating a github issue, set the applicable labels, assignee, issue type, and milestone as best can determine. When no milestone is open, ask whether to create one. Ask if needed.
  - Do not create GitHub issues for verification-type tasks, only create them for features, bugs, and file changing actions.
  - A documentation-only change gets no new issue, even when a release has the text: a change to only site pages, documents, the README, JavaDoc, or code comments. When an issue already exists, the commit refers to it. When the text is right and the code is wrong, it is a code fix and gets an issue.
  - In issues, do not refer to files that are not committed.
  - Pass `--paginate` to a `gh api` call that lists something: without it, the call returns only the first 30 items and does not say so.
  - When a commit with a `Refs:` line lands on a working branch, a cherry-picked commit included, set these fields of that issue right then, without asking: do not leave them for the release.
    - Milestone: the release the branch ships in, which is the next patch for a branch from a release branch, and the next minor release for a branch from main, or for a minor's work branch that starts at a patch tag. When the maintainer plans a patch from main, it is that patch. Ask when no open milestone fits.
    - Project Status: In progress, where the repository has a project board.
    - Assignee: the commit's author.
    - For an issue that is already closed, change only the milestone, and only to an earlier release.
    - Ask before any other change to an issue.
  - Do not push commits unless told to.
  - Do not open pull requests unless told to, as it prematurely uses the very limited code review services; the user knows when it is ready for that.
  - Keep each pull request within the limits of the free review services that the repository uses, as they skip a larger one.
    - Sourcery: 2,500 changed lines, added plus removed. It also reviews only 10,000 lines of each developer in a month, and then skips a pull request of any size.
    - CodeRabbit: 100 files.
    - Check with `git diff --shortstat origin/<target>...HEAD` while the branch grows, not only at the end: `<target>` is the branch that the pull request will merge into, mostly `main`. When the work will pass a limit, propose how to split it.
  - Wait until the code is pushed before replying to PR feedback.

## Windows

- **Python.** Run `python`, not `python3`, which can be the stub of the Microsoft Store. Put temporary files in `$TEMP`, not `/tmp`: inside a Python script, `/tmp` is not the `/tmp` of Git Bash.
- **Line ends.** Python writes text files with CRLF, so a Bash `while read` loop over one gets a trailing `\r`, and a `git checkout` of such a value fails. Write the file with `newline="\n"`, and compare `git rev-parse HEAD` with the target before building.
- **Long scripts.** Write a long Python script to a file, then run it: as a heredoc with many quotes, it can fail with "unexpected EOF".
- **Long builds.** Give a long build, test, or Docker run to the Bash tool as a plain command with `run_in_background`. Do not wrap it in `( ... ) &`: the call then does not wait for the run, and its exit code says nothing about it.
- **PowerShell 5.1.**
  - A `;` inside `( )` is a parse error, and then no line of the call runs.
  - `git ... | Select-Object -First <n>` stops git early, so the call reports a failure although its output is right.
  - It drops the double quotes inside an argument of a program, which breaks a jq filter such as `'.[] | "\(.name)"'`. Use `ConvertFrom-Json`, or run the command in Git Bash.
- **Signatures.** `git log --format=%G?` prints `N`, as for an unsigned commit, when Git cannot start gpg. Look for the `gpgsig` header in `git cat-file commit <commit>` instead.

## This Repository

- Claude Directives:
  - The `CLAUDE.md` files of `dbunit-extension`, `dbunit-maven-plugin`, `dbunit-eclipse-plugin`, and `dbunit-claude-plugin` share their common rules. When one of these changes here, offer the same change for the other three.
  - Before changing a skill, read "Change a skill" in `README.md`: it says where each kind of fact belongs, and what to update and test with the change.
  - Keep every skill working in any repository. Put a fact about one repository in its own `.claude/repository.json` or `.claude/repository.md`, not in a skill or a script.
  - A skill applies the rules of the `CLAUDE.md` of the repository it runs in. When a rule changes there, check whether a skill, a script, or a checklist here states it too.
- Code:
  - When changing a script, add or update the cases of the `test_*.py` next to it.
- Writing:
  - The active voice also covers the messages of the scripts, and the skills.
  - The rule to write "the", not "you" or "your", also covers new text of the README and the guide.
- Commits:
  - Commit check: the command of the `commitCheck` setting, which compiles every Python script.
  - Tip check: the script tests, after every rewrite.
- Commit Messages:
  - **Commit Types:** `feat:` for what a skill or an agent does, `fix:`, `docs:`, `refactor:`, `test:`, `build:`, `ci:`, `perf:`
  - **Scopes:** `ci-diagnose`, `feature-decide`, `feature-plan`, `issue-create`, `issue-work`, `review-address`, `review-code-find`, `review-code-fix`, `review-commits-accuracy`, `review-commits-squash`, `review-considered`, `review-feature-docs`, `review-issues-status`, `review-pr`, `review-rules`, `agents`, `repos`, `ci`
  - The skills, the agents, and the settings are the public API. A change is breaking when it removes or renames one that users of the plugin rely on.
- GitHub:
  - This repository has no versions, and so no releases and no milestones: an issue here gets no milestone. It has no project board either. Of the fields that a commit with a `Refs:` line sets, only the assignee applies.
  - A push to main updates the plugin for everyone.
  - When adding or adapting a step of a CI workflow, run the exact command of every changed step locally first.
