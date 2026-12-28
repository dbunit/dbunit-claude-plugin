---
argument-hint: '[run, pull request, commit or branch]'
name: ci-diagnose
description: Investigates a red or suspicious GitHub Actions run of a dbUnit repository's build workflow for a branch, commit, or pull request. It summarises every job (such as the unit tests, the integration tests of each database profile, or the build against each Eclipse release), names the cause of each failed job from the known failure signatures (refused downloads, a missing runner, compile, checkstyle, PMD, and javadoc errors, failed tests, and in dbunit-extension an Oracle connection leak and a failed image pull), reproduces a failing test locally, and proposes the fix as a local commit. Use it whenever the user asks in a dbUnit repository why CI, the build, a job, a database profile or a pull request check failed, whether the CI run of a branch is green, to look at or check the latest run, or to fix a CI failure. It never pushes, re-runs or cancels a run unless asked. Do not use it to verify a change on the database profiles before a push (the dbunit:review-code-fix skill's profile runner does that) or for pull request review comments.
---

# Diagnose a dbUnit CI run

Paths such as `scripts/` and `references/` are relative to this skill's folder, `${CLAUDE_SKILL_DIR}`. The shell starts at the root of the repository. Run Python as `python -I -X utf8 <script>`.

`references/known-causes.md` explains each cause the script names, with the repository's traps and the right response. Read the section of each cause you report.

## The repository

The dbUnit repositories share this skill, but not their layout, tools, and rules. Before step 1, read `${CLAUDE_PLUGIN_ROOT}/repos/<name>.md`, where `<name>` is the last part of `git remote get-url origin`, without `.git`. It gives the build workflow and its jobs, whether you can start a run by hand, how to reproduce a failure, and which causes of the reference apply. Leave out what the file says the repository does not have, and say so in the report. The repository's `CLAUDE.md` wins where the two differ. Without a file for the repository, take the facts from its `CLAUDE.md` and `pom.xml`, and say in the report what you assumed.

In the commands, `<repo>` is the GitHub repository, as `python -I -X utf8 "${CLAUDE_PLUGIN_ROOT}/scripts/dbunit_repository.py" repository .` prints it. The scripts find it by themselves.

## 1. Find the run and summarise it

```
python -I -X utf8 "${CLAUDE_SKILL_DIR}/scripts/ci_summary.py" . [--run <id> | --pr <n> | --sha <sha> [--branch <name>] | --branch <name>] --out <work>/ci
```

With no selector it takes the runs of the local `HEAD`. It leaves out skipped runs. Where the repository's file says that the build skips the pull request run of a branch of the repository, the push run of the branch stands for it, and only a fork's pull request has a run of its own. That push run leaves two gaps, so name the ones that apply before a merge:
* it built the branch, not its merge with the base branch, which matters when the base has newer commits: `gh api repos/<repo>/compare/<head sha>...<base> --jq .ahead_by` counts them;
* a last push that changes only files that the workflow ignores, such as docs, or whose message has `[skip ci]`, has no run, and the pull request does not show whether the run before it was red. The `NOTE` line below names that run.

The script prints:
* one line per job, a `MISSING` line for a profile of `database-profiles.txt` that has no job, and a `NOT RUN` line when the ITs were skipped because the job that they need did not succeed, or when the whole run waits for an approval;
* for each failed job, the cause, the failing tests and the evidence lines, with the cleaned log saved under `--out`;
* for each Oracle job, the license high water mark, with a verdict, or that the log has none.

Read the `NOTE` line when there is one. The build workflow of each repository ignores pushes that change only `src/site`, `.adoc` or `.md` files, so the newest commit may have no run of its own. The script then shows the newest run of the branch, and the note says what differs between the two commits:
* only files that the workflow ignores, such as docs: the run tested the same code, so it counts for the newest commit too;
* code: the run tested other code, such as before a commit or a rewrite that is not pushed, so do not rely on it;
* a `paths-ignore` with a pattern that the script could not read: list the files that differ (`git diff --name-only --no-renames <run sha> <newest sha>`). The run tested the same code only when the workflow ignores each of them at both commits;
* a commit that the checkout lacks: fetch it when GitHub has it, then compare the trees of the two commits that the note names (`git diff --name-only --no-renames <run sha> <newest sha>`). The checkout can be on another branch, so do not compare with `HEAD`.

When the note says that GitHub did not say whether it has the commit, run the script again, as one of its reasons can then drop out.

With `--branch`, the note can also say that the repository has no such branch. When someone deleted it, the run is its last one. When a fork has it, pass `--pr <n>` instead, which takes the newest commit of the pull request. When the note says that the script could not read the newest commit, run the script again. When it still says so, do not rely on the run for the state of the branch, as a newer commit can lack a run.

When the run it shows was cancelled, no complete run tested the code. Where the workflow can start by hand, offer that, and run `gh workflow run <workflow> --ref <branch> -R <repo>` only when the user asks. Elsewhere, offer to re-run the cancelled run (`gh run rerun <id> -R <repo>`).

A run still in progress: wait with `gh run watch <id> -R <repo> --exit-status` in the background and summarise when it ends. Don't poll.

Other workflows: `--workflow lint-workflows.yml` works the same, but its `NOTE` line only names the two commits, as each workflow checks other files: compare them (`git diff <run sha> <newest sha> --stat`). The workflow that publishes the site runs only for main; see the reference for checking the site of a branch.

After a change to `ci_summary.py`, run `python -I -X utf8 "${CLAUDE_SKILL_DIR}/scripts/test_ci_summary.py" <empty work dir>`. It must print that every case behaves.

## 2. Diagnose

For each failed job, take the cause the script names as a lead, not a verdict:
* Read the evidence lines and, for a test failure, the test's assertion message in the saved log (search for the test name).
* Infrastructure causes (`registry-timeout`, `maven-wrapper`, `maven-download`, `p2-download`, `runner`, `cancelled`) need no code change. Recommend a re-run, and run `gh run rerun <id> --failed -R <repo>` only when the user asks.
* In `dbunit-extension`, a `connection-leak` is a code cause in the ITs. A high water mark that rose since the last green run can be one too, even when the run is green: the reference says how to tell.
* For a code cause, find the commits of the range that touched the failing code or test: `git log --oneline <base>..<run sha> -- <files>`. A failure on code nothing in the range touched points to an order, time zone or database trap from the reference.

## 3. Reproduce locally

Never build in the working checkout. Make a throwaway copy of the run's commit, or of the local `HEAD` when the run's commit is gone:

```
git archive <sha> | tar -x -C <short work dir>
```

Then, in that copy, run the failing test as the repository's file says. In `dbunit-extension`:
* a unit test: `./mvnw -o test -Dtest=<Class>`;
* an IT on its profile: `./mvnw -o verify -P<profile> -Dtest=NoSuchTest -Dsurefire.failIfNoSpecifiedTests=false -Dfailsafe.failIfNoSpecifiedTests=false "-Dit.test=<Class>"`. The server profiles need Docker running. Add `-Duser.timezone=UTC` for a date or time failure: the CI runner runs the ITs in UTC.
* an order-dependent IT: replay the classes the job ran before it, in the job's order (see the reference);
* the touched ITs on every profile, when the database checks of the repository's file call for it: `bash "${CLAUDE_PLUGIN_ROOT}/skills/review-code-fix/scripts/its_all_profiles.sh" . <sha> <work dir> <classes>`.

Run long builds in the background and wait for the completion notice. Read the `Tests run:` lines: exit 0 alone does not prove the classes ran. Check `docker ps` afterwards for containers left running.

Say so when a failure does not reproduce, and which conditions you could not match (runner, class order, time zone).

## 4. Propose and wait

Report in chat: the run and its commit, one line per failed job with its cause, the evidence, whether it reproduced, and the fix you propose. Stop there until the user decides.

## 5. Fix, when asked

* Write the test that fails first when there is none, then the fix, and run the failing class in a fresh copy, on its profile where the repository has profiles.
* Place the commit by CLAUDE.md: a `fixup!` of the branch commit that introduced the failure, or a commit of its own for code on main or released. In every repository, a test-only fix of an order or time zone dependency needs no issue and no `changes.xml` entry unless the user asks for them.
* Check the commit with `python -I -X utf8 "${CLAUDE_PLUGIN_ROOT}/skills/review-rules/scripts/check_rules.py" . <base> HEAD`.
* Do not push. Tell the user the fix is ready; after they push, run step 1 again on the new run.
