# dbunit-eclipse-plugin

* **Release tags.** `eclipse-plugin-<x.y.z>`.
* **Layout.** A Maven and Tycho build with modules. The code is in `bundles/org.dbunit.eclipse.dataset.core` (no UI, plain JUnit tests) and `bundles/org.dbunit.eclipse.dataset.ui` (its tests run in an Eclipse workbench), each with `src/main/java` and `src/test/java`. The site pages are in `src/site/asciidoc`.
* **Rules check.** `--skip final-class,bullet-period,body-markdown`: the `CLAUDE.md` has none of these rules, and most classes are `final`.
* **Credit check.** It does not apply: `due-to` is a person's name, not a GitHub login.
* **Snapshot for probes.** Only the core bundle can run probes: `snapshot.sh . <sha> <dir> -Dmaven.main.skip -pl releng/org.dbunit.eclipse.target,bundles/org.dbunit.eclipse.dataset.core`. The snapshot is then `<dir>/bundles/org.dbunit.eclipse.dataset.core`. Name the target platform module too, as Tycho needs it. Prove a claim about the UI bundle with a test in that bundle, run on a copy of the repository.
* **Compiling one commit.** `export SQUASH_BUILD_CMD="./mvnw -o -q -DskipTests -Dspotbugs.skip -Dmaven.main.skip -Dpmd.skip=true clean verify"`. Tycho needs the `package` phase to give one bundle's classes to the next, so `test-compile` is not enough.
* **Tip checks.** `verify_copy.sh . <work dir> <name> "baseline=./mvnw -B clean verify" "latest=./mvnw -B clean verify -Platest-target"`. Each step runs all tests, SpotBugs, Error Prone, and PMD, against the oldest and the newest supported Eclipse. The UI tests open windows, so do not run two builds at a time; on Linux without a display, put `xvfb-run -a` before `./mvnw`.
* **Database checks.** None: the plugin uses no database.
* **Sweeps.** The written rules, probes, stale names, and the flat diff lists. The others need the single module, the released jar, or the databases of `dbunit-extension`.

## Rules reviews keep catching

* The core bundle has no UI dependency, and calls no `ILog.of`: it takes a log sink through the constructor.
* The document text is the single source of truth: a grid edit is a minimal text edit, and one undo step.
* All SWT access is on the UI thread, and the code disposes each color, font, image, and cursor that it creates.
* No Eclipse internal packages.
