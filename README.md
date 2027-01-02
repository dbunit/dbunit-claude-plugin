# dbUnit Claude Code plugin

This repository holds the [Claude Code](https://code.claude.com/docs) skills and agents that all dbUnit repositories share, so that each one has a single definition. A change here reaches every repository.

It is a plugin marketplace named `dbunit` with one plugin, also named `dbunit`.

The table lists the skills in the usual order of the work, from the plan of a feature to the merge. Not every change needs every stage. `/dbunit:pr-create` also checks the size of a branch while it grows, and `/dbunit:issue-status-review` runs again after the merge.

| Stage | Skill | What it does |
|---|---|---|
| **Plan a feature** | `/dbunit:feature-decide` | Keeps the open questions of a feature, and walks you through deciding them. |
| | `/dbunit:feature-docs-review` | Reviews the requirements and the design of a feature. |
| | `/dbunit:feature-plan` | Writes the implementation plan of a feature from its requirements and design. |
| **Work on an issue** | `/dbunit:issue-create` | Prepares a GitHub issue, checks it for duplicates and released code, and creates it once you approve. |
| | `/dbunit:issue-work` | Works one issue from the investigation to a verified local commit. |
| **Review the code** | `/dbunit:code-review-find` | Reviews a branch and writes a findings plan, with a probe behind each claim. |
| | `/dbunit:code-review-fix` | Carries out a findings plan, test first. |
| | `/dbunit:code-review-track` | Keeps the tables of the candidates that reviews looked at and did not report. |
| **Prepare the commits** | `/dbunit:commit-squash-review` | Finds the commits of a branch to squash, proves each group, and applies the approved ones. |
| | `/dbunit:commit-accuracy-review` | Checks that each commit message and each `changes.xml` action is true of the code. |
| | `/dbunit:commit-rules-review` | Checks a commit range against the written rules: commit messages, `changes.xml`, Java and test conventions, site pages, and line endings. |
| | `/dbunit:issue-status-review` | Checks that the state, milestone, labels, and links of each issue fit its commits. |
| **Push and merge** | `/dbunit:ci-diagnose` | Finds out why a GitHub Actions run is red. |
| | `/dbunit:pr-create` | Checks the size of a branch, writes the title and the description of its pull request, and opens it after the approval. |
| | `/dbunit:pr-feedback-address` | Sorts the review feedback on a pull request, fixes it, and posts the replies after your push. |
| | `/dbunit:pr-review` | Checks whether a pull request is ready to merge, or reviews it in full. |

[The guide to the skills](docs/skills.adoc) says for each one what it does, where it stops for you, what you can say to it, and which ones to run, in which order, before a merge or a release.

The agents `dbunit:search`, `dbunit:grep`, and `dbunit:docs` are read-only helpers for these skills.

`plugins/dbunit/references/feature-documents.adoc` holds the rules for the documents that describe a feature before it is built.

## Install

Run this once on each computer:

```
claude plugin marketplace add dbunit/dbunit-claude-plugin
claude plugin install dbunit@dbunit
```

To enable the plugin for everyone who works on a dbUnit repository, commit this as its `.claude/settings.json`. It does not install the plugin, so everyone still runs the two commands above once on each computer.

```json
{
  "extraKnownMarketplaces": {
    "dbunit": {
      "source": { "source": "github", "repo": "dbunit/dbunit-claude-plugin" },
      "autoUpdate": true
    }
  },
  "enabledPlugins": { "dbunit@dbunit": true }
}
```

To opt out in one repository, set `"dbunit@dbunit": false` under `"enabledPlugins"` in its `.claude/settings.local.json`. A `false` in the user settings has no effect there, because the project settings override it.

A cloud session that Anthropic hosts does not add the marketplace, so this file does not give it the plugin.

The plugin has no version number on purpose, so each new commit on `main` is an update. With a number, users would get an update only after somebody changes it. With `autoUpdate`, Claude Code fetches each update by itself, and the next session uses it. A marketplace added with the command above starts without it: turn on auto-update for `dbunit` under `/plugin`, **Marketplaces**.

## What the skills need

* Python 3 as `python`, Git 2.40 or later, and `bash` (on Windows, Git for Windows).
* The JDK that the repository's own build needs, in `JAVA_HOME`.
* The [GitHub CLI](https://cli.github.com), signed in, for the skills that read or change GitHub. `/dbunit:issue-status-review` also needs the `read:project` scope, and the `project` scope to change a project Status: `gh auth refresh -h github.com -s read:project,project`.
* Docker, running, only to verify `dbunit-extension` against the server databases.
* One normal build of the repository on this computer first: the scripts run Maven offline. The first snapshot also needs the Maven dependency plugin, which no build downloads. When it is missing, `snapshot.sh` prints the command that downloads it.
* `unzip` in Git Bash, the first time a script runs `./mvnw`. Without it, the Maven wrapper reports that the distribution "might be compromised".
* `DBUNIT_PLANS_DIR`, the folder for the review documents of a repository. Set it under `"env"` in the repository's `.claude/settings.local.json`, which is not committed. [The guide](docs/skills.adoc#setup) describes this and the other setting.

## Change a skill

* **The guide.** Update `docs/skills.adoc` and the table above when you add or remove a skill, or change what one does.
* **The name.** Start the name of a skill with what the skill works on, and end it with what it does: `<noun>[-<aspect>]-<verb>`, with the noun in the singular, such as `issue-create`, `pr-review`, or `commit-squash-review`. So a sorted list groups the skills that belong together. The folder, the `name` in the `SKILL.md`, and the commit scope in `CLAUDE.md` are the same.
* **What differs between repositories** is in each repository, not in a skill or a script: `.claude/repository.json` holds the settings that the scripts read, and `.claude/repository.md` the facts that Claude reads. [The guide](docs/skills.adoc#repository-settings) describes both. Give a new setting a default that comes from the files of the repository, or let the script stop and name the setting. Add its name to `NAMES` in `plugins/dbunit/scripts/dbunit_repository.py`, as the scripts stop on a setting that is not in that list. For the dbUnit repositories, `plugins/dbunit/repos/` has a copy of the two files, for the branches that do not have them yet. Change both together.
* **The scripts** take the settings and the release tags from `plugins/dbunit/scripts/dbunit_repository.py`, so none of them names a repository. A script that works on a clone or a copy gets them from the checkout: `make_clone.sh` shows how.
* **Fetch first.** Do not let a script or a skill check whether the checkout is old or lacks a branch, a tag, or a commit. `refresh()` in `dbunit_repository.py` fetches every branch and tag, and asks when it cannot reach GitHub; `fetch_from()` and `fetch_pull()` fetch the commits of a run or a pull request. A script that reads them calls one of these first. Do not call them for a throwaway clone, whose origin is a folder.
* **Paths.** A `SKILL.md` names its own folder `${CLAUDE_SKILL_DIR}` and the plugin's folder `${CLAUDE_PLUGIN_ROOT}`. Claude Code replaces these only in a `SKILL.md`, so the reference files write `<plugin>`.
* **A description with a space and then a `#`**, such as `do #933`, needs single quotes around all of it. Without them, YAML reads the rest as a comment, and Claude gets only the part before it. `plugins/dbunit/scripts/test_front_matter.py` finds this and other mistakes in the lines above a skill or an agent; `claude plugin validate` does not.
* **Try a change** before you commit it: `claude --plugin-dir <this folder>/plugins/dbunit`, started in the repository to try it on.
* **Test it.** Run `claude plugin validate plugins/dbunit`, and the `test_*.py` script next to each script you changed: `python -I -X utf8 <test script> <empty folder>`. On each push, the workflow `test-scripts.yml` runs every `test_*.py` of the repository on Linux, so a new one needs no entry there. The last line it prints has to say that every case behaves, as in the tests there are: the workflow fails a test without that line.

## License

GNU Lesser General Public License, version 2.1, as for dbUnit. See `LICENSE.txt`.
