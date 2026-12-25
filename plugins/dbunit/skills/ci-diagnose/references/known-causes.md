# Known causes of red CI runs

`ci_summary.py` names the cause by the first signature that matches the job log. This page says what each cause means and what to do about it. The first part holds for every dbUnit repository, and the second for `dbunit-extension` only. A cause that reads like infrastructure is not always infrastructure: read the evidence lines before you recommend a re-run.

# In every repository

## maven-download: Maven Central refused a download

`status code: 429` (Maven 3.9), `HTTP Status: 429` (Maven 3.10), `Could not transfer artifact`, or, for the POM of a build extension, only `Failed to read artifact descriptor`, without the status. Infrastructure, so re-run. A version that does not exist fails the same way on every run: look for the artifact on Maven Central before you re-run twice.

`Could not find artifact <artifact> in central`, with the cause `unknown`: the version does not exist, or Maven Central did not find it for a moment. Look for it on Maven Central. When it is there, re-run. Otherwise, correct the version.

Where the `.mvn/maven.config` of a repository sets the retries, Maven tries a file again 10 times after a 429 or a 503, waiting 5 seconds longer each time, 275 seconds in all. When the answer names a wait (`Retry-After`), Maven waits that long each time instead. When that wait is more than 60 seconds, Maven 3.10 waits 60 seconds each time, and Maven 3.9 gives up at once.

`(attempt 1 of 4)` in the log means that Maven did not read these settings and used its default of 3 retries, which wait 30 seconds in all. Maven 3.10 reads `aether.transport.http.*`, Maven 3.9 reads `aether.connector.http.*`, and each ignores the names of the other without a warning. So compare the names with the Maven version in `.mvn/wrapper/maven-wrapper.properties`; an older branch can have no such settings or the wrong names. Maven 3.9 does not log its retries.

The settings cover only what Maven downloads from its repositories, not the download of Maven by the wrapper, of the JDK by `setup-java`, or of Eclipse bundles by Tycho.

## maven-wrapper: the wrapper or Maven did not download

`Could not find or load main class org.apache.maven.wrapper.MavenWrapperMain`, in the first step that runs `./mvnw`. A `mvnw` script that runs the wrapper jar downloads `.mvn/wrapper/maven-wrapper.jar` in every job, as the jar is not committed, and deletes it again when the download fails (`wget ... || rm -f`), so `./mvnw` then fails at once. The jar-free script of wrapper 3.3.4 (`distributionType=only-script`, no `MavenWrapperMain` in `mvnw`) downloads only the Maven distribution; a branch that still fails this way has the older script.

`Failed to fetch .../apache-maven-<version>-bin.zip`: the Maven distribution itself did not download.

Both are infrastructure, so re-run the failed jobs.

## p2-download: an Eclipse bundle did not download

`Could not mirror artifact ... into the local Maven repository`, often after `SHA-512 hash is not as expected`: the Eclipse download site sent something else than the bundle. When several bundles or both jobs report the same wrong hash, the site sent the same wrong file each time. Infrastructure, so re-run the failed jobs.

## compile, checkstyle, pmd, javadoc

Real failures of the code. Reproduce them in a snapshot of the commit. In `dbunit-extension`: `./mvnw clean test-compile`, `./mvnw checkstyle:check` (the rules of `checkstyle.xml` on the main sources; every build also runs it in the `compile` phase), `./mvnw javadoc:javadoc` in a fresh copy (an up-to-date check can skip it and report success). In `dbunit-eclipse-plugin`, `./mvnw clean verify -DskipTests` compiles and runs PMD, SpotBugs, and Error Prone.

## test-failure: a test failed

The summary lists the failing tests. Read the assertion message in the saved log, and reproduce the class as the repository's file says. A test that fails only in CI often depends on something that differs there: Linux instead of Windows (paths, line ends, and the order of files), the time zone UTC, or, for the tests of the Eclipse UI, a display without a window manager. For `dbunit-extension`, check the traps of its own part below, too.

## timeout, runner, cancelled, skipped, action_required

* `timeout`: the job hit its `timeout-minutes`. Find the step that hung; a hang in the ITs is often a lock wait on a row another connection holds.
* `runner`: the runner died, ran out of disk, or never came: GitHub found no machine for the job within 15 minutes, and lists the job as cancelled in a failed run. Re-run.
* `cancelled`: a newer push to the same ref cancelled the run (the workflow's concurrency group). Look at the newer run.
* `skipped`: a job that needs a failed job is skipped, so look at the failed one. A build run that skipped every job is the pull request run of a branch of the repository, where the repository's file says that the build skips it: look at the newest push run of the branch. That run did not build the merge with the base branch.
* `action_required`: GitHub waits for an approval before it runs the workflow, as for a new contributor. The run tested nothing. Read the change first, above all under `.github`; then someone with write access can approve the run on its page.

## Workflows other than the build

* The workflow that publishes the site (`publish-docs.yml` or `publish-site.yml`) runs only for main. For a branch, build the site locally in a snapshot, as the repository's file says, then check the changed pages under `target/site`. The file also names the workflow that checks the site of a pull request, where the repository has one.
* `lint-workflows.yml` runs actionlint, zizmor, and the tests of the scripts in `.github/scripts`, which the Maven build does not run. It starts for a pull request, or a push to main, that changes `.github`, and on main every Monday, so it can turn red without a push; for a branch without a pull request, start it by hand. When it checks more in a repository, the repository's file says so. Locally, with `actionlint`, `uv`, and `pytest` installed:
  * `actionlint`;
  * `uvx --from zizmor==1.30.1 zizmor --offline --strict-collection --format plain --persona regular --collect all -- .github/`;
  * `python -m pytest .github/scripts`, on Windows in Git Bash.

# Only in dbunit-extension

## connection-leak: ORA-12516 on Oracle

`ORA-12516, TNS:listener could not find available handler` fails dozens of tests of one or two IT classes at once, typically the classes that connect most often, such as `SQLHelperIT`. It is not a flake to re-run away. Oracle Free has 200 processes. Its listener counts every accepted connection and learns the real load only at the next service update, so it blocks new connections at 199 until then. The ITs leave so many sessions open that a burst of connections reaches that limit.

* The signal is the `License high water mark = N` line in the log of each Oracle job, printed when the container stops. It shows even on a green run. A suite that closes its connections shows about 14 on Oracle 23 and 20 on Oracle 18. The leaking suite showed 62 to 69. A rise between runs can mean that a new or changed IT keeps connections open.
* A smaller rise need not be a leak, because the mark counts Oracle's own sessions too. Oracle 18 runs about 16 startup jobs for the first 30 seconds or so, and a test that holds many connections at once during that time raises the mark. To tell, run the ITs on the profile locally and sample `select count(*) from v$session where username = 'DBUNIT'`: a leak keeps growing from class to class, an overlap falls back to one or two.
* A log without the line says nothing either way. Oracle prints it at the end of its shutdown, and the build can remove the container before that. Compare another run.
* Look for the leak in the ITs the range touched: a `getConnection()` or `createConnection()` result that is never closed, a field overwritten without closing the old connection, a `tearDown` that sets a connection to null without closing it.
* Do not add Failsafe re-runs or connection retries. They hide the leak, and do not cover the Ant, Spring and extension ITs.

## registry-timeout: an image pull

`Error response from daemon: ... i/o timeout`, and `Pulling icr.io/db2_community/db2:... failed on attempt 5.` as the last line of the step that pulls the DB2 image. icr.io regularly times out. The workflow keeps the image in the Actions cache and retries a pull for up to ten minutes. A job that still fails here failed on infrastructure: recommend `gh run rerun <run id> --failed -R <repo>`, and run it only when the user asks. On a branch without that step, the Docker plugin of Maven pulls the image and writes `Unable to pull 'icr.io/db2_community/db2:...' from registry 'icr.io'`.

`Unable to pull '<image>' : {...}` with `429 Too Many Requests` or `authentication required - incorrect username or password`: Docker Hub refused the image of MariaDB, MySQL, Oracle, or PostgreSQL. The workflow does not log in to Docker Hub, so this is no wrong password in the repository. Nothing retries these pulls, and a re-run within minutes can fail the same way, so wait longer before the next one. The evidence can cut the answer off: read it in the saved log.

For every image: when the Docker plugin could not pull it, the summary also lists `container-start`, which is the same event. An image that does not exist fails the same way on every run: check its name and tag before you re-run twice.

## maven-download: the cache

When a refused download repeats, an artifact may be missing from the Maven cache: the cache is keyed on the pom hash, and the first job to finish saves it. A job that runs in parallel with `compile-and-unit-test` and resolves less can save a cache without the test dependencies. A version that does not exist is never cached and hits Central on every run; find it locally with `grep "POM for .* is missing"` on the step's output.

## test-failure: the traps

Before calling a failing test a real failure, check these:

* **Row order on MSSQL and Oracle.** `DatabaseDataSet` reads a table without a primary key with no `ORDER BY`, and MSSQL and Oracle return such a heap in an order that depends on the slots earlier tests freed. A test that compares its rows by position passes everywhere else and fails there now and then. Example: `InsertOperationIT.testExecute_withMissingColumns_nullsUnspecifiedColumns` compared the keyless `EMPTY_TABLE` by position (`expected: "row 0 col 0" but was: "row 1 col 0"`). The fix is to sort both tables by a column (`SortedTable`) before the compare, not a retry.
* **IT class order.** Failsafe runs the IT classes in the runner's file system order, which changes between pushes and differs from the alphabetical order of a Windows checkout. A test that depends on state an earlier class left behind can fail only in CI. On H2 and HSQLDB the `DatabaseEnvironment` connection, and its `DatabaseConfig`, outlives every test. Get the CI order from the job log (`grep -oE "Running org\.dbunit\.[A-Za-z0-9_.]*IT"`) and replay the classes before the failing one in that order. `-Dfailsafe.runOrder=alphabetical` also sorts the methods, which can hide the dependency.
* **Time zones.** The unit tests run in Europe/Berlin (the pom's `test.timezone`). The ITs run in the machine's time zone, which is UTC on the runner and something else locally. A date or timestamp failure that does not reproduce locally may need `-Duser.timezone=UTC`.
* **A profile that differs.** A failure on one database only is usually that database's behavior: case of identifiers, a null catalog (MySQL, MariaDB), padded schema names (DB2), types. Reproduce on that profile before changing shared code.

## The oldest-supported-versions job

It compiles against JUnit Jupiter 5.7.0 and runs the extension tests against it, the YAML tests against SnakeYAML 1.26, and the JSON tests against Jackson 2.9.4. The branch's workflow file has the versions; an older branch may not have the job. A failure there means the code calls an API newer than the documented minimum, or a test relies on newer behavior. The fix is code that works on the minimum, or a raised minimum in the docs and the workflow together, which is the maintainer's decision.
