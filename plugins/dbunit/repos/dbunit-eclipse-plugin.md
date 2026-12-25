# dbunit-eclipse-plugin

* **Release tags.** `eclipse-plugin-<x.y.z>`.
* **Layout.** A Maven and Tycho build with modules. The code is in `bundles/org.dbunit.eclipse.dataset.core` (no UI, plain JUnit tests) and `bundles/org.dbunit.eclipse.dataset.ui` (its tests run in an Eclipse workbench), each with `src/main/java` and `src/test/java`. The site pages are in `src/site/asciidoc`.
* **Rules check.** `--skip final-class`: the `CLAUDE.md` does not have this rule, and most classes are `final`.
* **Credit check.** It applies: `due-to` is a GitHub login.
* **Snapshot for probes.** Only the core bundle can run probes: `snapshot.sh . <sha> <dir> -Dmaven.main.skip -pl releng/org.dbunit.eclipse.target,bundles/org.dbunit.eclipse.dataset.core`. The snapshot is then `<dir>/bundles/org.dbunit.eclipse.dataset.core`. Name the target platform module too, as Tycho needs it. Prove a claim about the UI bundle with a test in that bundle, run on a copy of the repository.
* **Compiling one commit.** `export SQUASH_BUILD_CMD="./mvnw -o -q -DskipTests -Dspotbugs.skip -Dmaven.main.skip -Dpmd.skip=true clean verify"`. Tycho needs the `package` phase to give one bundle's classes to the next, so `test-compile` is not enough.
* **Tip checks.** `verify_copy.sh . <work dir> <name> "baseline=./mvnw -B clean verify" "latest=./mvnw -B clean verify -Platest-target"`. Each step runs all tests, SpotBugs, Error Prone, and PMD, against the oldest and the newest supported Eclipse. The UI tests open windows, so do not run two builds at a time; on Linux without a display, put `xvfb-run -a` before `./mvnw`.
* **Database checks.** None: the plugin uses no database.
* **Sweeps.** The written rules, probes, stale names, and the flat diff lists. The others need the single module, the released jar, or the databases of `dbunit-extension`.
* **Checks while working.** For the core bundle, `./mvnw clean verify -pl releng/org.dbunit.eclipse.target,bundles/org.dbunit.eclipse.dataset.core -Dtest=<Class>`, and without `-Dtest` for all of its tests. A change to the UI bundle needs `./mvnw clean verify`.
* **Site.** Build it in a throwaway copy with `./mvnw -N clean site`, and read the changed pages under `target/site`.
* **CI.** `build-any-branch.yml`: the job "Build and test" against the baseline and the latest Eclipse release, each with all tests, SpotBugs, Error Prone, and PMD. It can start by hand. It skips the pull request run of a branch of the repository, as the push run built the branch. Reproduce with `./mvnw clean verify`, for the latest release with `-Platest-target`. After a failure, `gh run download <id> -R dbunit/dbunit-eclipse-plugin -n test-results-0` (the baseline) or `-n test-results-1` (the latest) gives the test reports and the workbench log. Only the first part of `known-causes.md` applies. `publish-site.yml` publishes the site.
* **Releases.** Every release so far shipped from `main`, the patch 1.0.1 too, and there is no release branch. `issue_status.py` expects the next minor release for work on `main`: when the maintainer plans a patch release from `main`, that patch is the right milestone, and the difference is no mistake.
* **Issues.** Label groups `area:`, `format:`, `os:`, and `type:`. The project board is project 6, "dbunit-eclipse-plugin Kanban". The `CLAUDE.md` wants an issue's milestone, Status, and assignee set, without asking, when its commit lands.

## Rules reviews keep catching

* The core bundle has no UI dependency, and calls no `ILog.of`: it takes a log sink through the constructor.
* The document text is the single source of truth: a grid edit is a minimal text edit, and one undo step.
* All SWT access is on the UI thread, and the code disposes each color, font, image, and cursor that it creates.
* No Eclipse internal packages.
