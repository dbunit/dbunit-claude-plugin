# dbunit-extension

The script defaults fit this repository.

* **Release tags.** `dbunit-<x.y.z>`.
* **Layout.** One Maven module: `src/main/java`, `src/test/java`, and the site pages in `src/site/asciidoc`.
* **Rules check.** Every rule applies: no `--skip`.
* **Credit check.** It applies.
* **Snapshot for probes.** `snapshot.sh . <sha> <dir>`, with no Maven arguments.
* **Compiling one commit.** The default command of `compile_changed.sh`.
* **Tip checks.** `verify_copy.sh . <work dir> <name>`, with no steps. It runs the unit suite, javadoc, checkstyle, `changes:changes-validate`, and a test compile against the oldest supported versions (`-Poldest-supported-versions`), which fails on a JUnit or Spring API newer than the documented minimum. Expect no new javadoc warnings and 0 checkstyle errors. Also run `SiteAsciiDocTest` after doc edits.
* **Database checks.** For anything that touches JDBC, SQL, metadata, or type handling, run `its_all_profiles.sh . HEAD <work dir> <touched IT classes>` (Docker needed), and the whole IT suite on hsqldb. Code that is not database-specific needs one hsqldb `clean verify`.
* **Sweeps.** All of `sweeps.md`.

## Rules reviews keep catching

* Don't use `final` on classes.
* dbUnit never commits or rolls back a transaction it did not begin.
* The same annotation behaves the same in the JUnit and Spring bindings.
