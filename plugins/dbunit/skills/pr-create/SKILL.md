---
argument-hint: '[base branch] [draft]'
name: pr-create
description: Opens a GitHub pull request for a branch the repository's way, and checks whether a branch is small enough for the free review services. Use the size check without being asked, after each larger step of the work on a branch, so that a split comes in time. Use the skill whenever the user asks to open, create, or raise a pull request, to write or draft a pull request title or description, or whether a branch is small enough for one. Never open a pull request without being told to. It checks that the branch is pushed and squashed, writes the title and a description that says what changed, what can now fail, and what was checked, makes the merge close each open issue that the commits refer to, sets the assignee, and opens it only after a dry run the user approved. It never pushes unless asked. Do not use it to check whether an open pull request can merge (dbunit:pr-review), to answer review feedback (dbunit:pr-feedback-address), or to create an issue (dbunit:issue-create).
---

# Open a pull request

Paths such as `scripts/` are relative to this skill's folder, `${CLAUDE_SKILL_DIR}`. The shell starts at the root of the repository. Run Python as `python -I -X utf8 <script>`.

Open one only when the user asks for it. Each pull request starts the review services, whose free reviews are few, so the user decides when a branch is ready for them.

## The repository

The repositories that use this skill differ in their layout, tools, and rules. Before step 1, run `python -I -X utf8 "${CLAUDE_PLUGIN_ROOT}/scripts/dbunit_repository.py" facts .`, and read the page that it names, the facts page of the repository. It gives what CI does and does not test, and the release branches. Leave out what the page says the repository does not have, and say so in the report. The repository's `CLAUDE.md` wins where the two differ. When the command prints `none`, take the facts from the `CLAUDE.md` and the build files, and say in the report what you assumed.

## The size of a branch

```
python -I -X utf8 "${CLAUDE_SKILL_DIR}/scripts/branch_size.py" . [--base <branch>] [--head <branch>]
```

It prints the changed lines and the files of the branch, and a `TOO LARGE` line for each review service that skips a pull request of that size. A limit counts only where the repository uses the service: the comments on its earlier pull requests show that.

* **While a branch grows,** run it after each larger step, not only at the end: splitting a finished branch costs much more. When the work will pass a limit, propose how to split it: which commits go into which pull request, and in which order. Each part has to be complete and proven on its own.
* **The user decides.** A branch that nobody can split well may go out too large. Then say which service will skip it, and offer `dbunit:code-review-find` in a new session in place of that review.
* **The quota.** Sourcery also reviews only 10,000 lines of each developer in a month, over all repositories, and then skips a pull request of any size. Its comment on the newest pull request says when that happened. Say so before the user opens one: waiting for the next month can be worth it.

## 1. Check that the branch is ready

```
python -I -X utf8 "${CLAUDE_SKILL_DIR}/scripts/create_pr.py" . [--base <branch>]
```

It prints the commits, the issues that they refer to with their state, the size, notes, and every `PROBLEM`. It changes nothing.

* **The base** is the default branch. For a fix that goes to a release branch, pass it, such as `--base releases/3.5.x`. Commits in the list that are not of this work mean that the base is wrong.
* **A branch that is not pushed,** or that GitHub has at another commit: push only when the user asks for it, and else give them the command. The script looks in the repository of the pull request, or in the fork that Git pushes the branch to. For a branch in a fork, `git push -u <remote of the fork> <branch>` sets that remote. Its address has to name `github.com`, and not an SSH alias, as the script takes the owner of the fork from it.
* **A leftover `fixup!`, `amend!`, or `squash!`** needs its autosquash first, as `dbunit:code-review-fix` describes under "Squashing".
* **Commits of the base that the branch lacks** matter when they touch the same code. Offer a rebase, and run the checks again after it.
* **The rules:** `python -I -X utf8 "${CLAUDE_PLUGIN_ROOT}/skills/commit-rules-review/scripts/check_rules.py" . $(git merge-base origin/<base> HEAD) HEAD`. Every ERROR needs a fix first.
* **CI:** `python -I -X utf8 "${CLAUDE_PLUGIN_ROOT}/skills/ci-diagnose/scripts/ci_summary.py" . --sha <head> --out <work dir>/ci`. A red job goes to `dbunit:ci-diagnose` first.
* **The reviews before a merge:** `dbunit:code-review-find`, `dbunit:commit-squash-review`, and `dbunit:commit-accuracy-review`. Each can change commits, so they belong before the pull request. Say which of them you cannot show to have run on this head, and let the user decide whether to go on.

## 2. Write the title and the description

**The title** follows the rules of `CLAUDE.md` for the subject of a commit. For a branch with one commit, take its subject. For one with several topics, name the one or two that matter most to users.

**The description** goes into a file in a temporary folder, never in the repository. Write it from the diff and the commit messages, not from memory, for a reader who knows the product and not this work. In this order:

1. **What it does,** without a heading: one to three sentences on what users get, and which releases have the problem.
2. **What changed:** a bullet for each topic, which starts with the topic in bold and its issue, such as `* **Blank text in an integer column (#1145):**`. Say what happened before and what happens now, with the message or the value that a user sees. Group the bullets under bold lines when there are more than about six.
3. **What can now fail or behave differently** for somebody who updates, and what to do about it. This comes before the other changes when it is the main news. Leave it out when nothing can.
4. **How to review,** only when the order of the commits matters or a part needs special care.
5. **`### Checked`:** what ran, on what, and with which result, such as the number of tests, the databases, and the CI run of the head. Name only checks whose result you saw for this head, and say what nobody checked.
6. **A line for each issue** that the merge closes, such as `Closes #1145`. GitHub reads one number after each keyword, so `Closes #1, #2` closes only the first. For an issue of which the branch does only a part, write no such line, and say in the text what is left.
7. **The attribution line** that the environment asks for, but no link to a Claude session: the link opens only for the account that ran it.

The writing rules of `CLAUDE.md` apply. Name only committed files, and no review round, findings plan, or conversation. Put each `@Annotation` in backticks, as a bare `@name` notifies the GitHub user of that name. Nothing like "does not fix #12" either: GitHub closes that issue.

## 3. Dry run

```
python -I -X utf8 "${CLAUDE_SKILL_DIR}/scripts/create_pr.py" . --title "<title>" --body-file <file> \
  [--base <branch>] [--keep-open <issue>]... [--assignee <login>] [--draft]
```

It checks the title, the `Checked` section, and that each open issue of the commits has its closing line, and prints the command that it would run. It exits 1 while a problem remains.

* `--keep-open <n>` names an issue of which the branch does only a part. No commit message may close it either: GitHub also reads `Fixes #<n>` there.
* The assignee is the account that `gh` uses. Pass another one when somebody else does the work.
* It sets no labels and no milestone: the issues have them.
* Into another branch than the default one, GitHub closes no issue. `dbunit:issue-status-review` does that after the merge.

## 4. Ask, then open

Opening a pull request is visible to everyone, and uses up free reviews. Show the user the title, the description, the base, the issues that it closes, every note, and every `TOO LARGE` line, and open it only after they approve, by running the same command with `--create`. It refuses while a problem remains.

## 5. After opening

Report the number and the URL, and each issue that the script says GitHub did not link. Look again after a minute, also when the script could not check the links, with `gh pr view <url> --json closingIssuesReferences`. When one is still missing, tell the user, who can link it under Development on the page of the pull request.

Then `dbunit:pr-feedback-address` handles the feedback, and `dbunit:pr-review` says whether the pull request can merge. The review services add a summary of their own to the description: keep it in a later edit.

## What this skill does not do

* Push, rebase, or squash, unless the user asks for that one action.
* Merge, or answer a review.
* Change an issue, but for the ones that the merge closes.

After a change to `create_pr.py` or `branch_size.py`, run its test, `python -I -X utf8 "${CLAUDE_SKILL_DIR}/scripts/test_create_pr.py" <empty work dir>` or `python -I -X utf8 "${CLAUDE_SKILL_DIR}/scripts/test_branch_size.py" <empty work dir>`. It must print that every case behaves.
