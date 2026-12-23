# dbunit-maven-plugin

* **Release tags.** `plugin-<x.y.z>`.
* **Layout.** One Maven module: `src/main/java`, `src/test/java`, and the site pages in `src/site`. `src/example` holds the example project that the integration tests run.
* **Rules check.** `--skip final-class,bullet-period,body-markdown`: the `CLAUDE.md` has none of these rules. It allows each database name as a scope without listing the names, so ignore a `subject-scope` hit on one.
* **Credit check.** It applies: `due-to` is a GitHub login.
* **Snapshot for probes.** `snapshot.sh . <sha> <dir>`, with no Maven arguments.
* **Compiling one commit.** The default command of `compile_changed.sh`.
* **Tip checks.** `verify_copy.sh . <work dir> <name> "verify=./mvnw -B clean verify"`. It runs the unit tests, and the integration tests with `maven-invoker-plugin`.
* **Database checks.** None beyond the tip checks, which use an in-memory HSQLDB.
* **Sweeps.** The written rules, probes, the public API diff (the Mojo parameters are public API too, and `javap` does not show those), stale names, and the flat diff lists.
