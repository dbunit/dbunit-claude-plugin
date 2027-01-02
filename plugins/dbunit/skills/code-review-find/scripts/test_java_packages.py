"""Checks that mutsweep.py, doc_snippets.py, and run_tz.sh fit a product with any root package.

usage: test_java_packages.py <empty work dir>

Prints "every case behaves" and exits 0, or names the failing case and exits 1. It needs no JDK and no
Maven: stubs stand for both. It runs run_tz.sh with Git's bash, which on Windows is not the bash on the PATH.
"""
import contextlib
import io
import os
import re
import runpy
import subprocess
import sys
import zipfile
from types import SimpleNamespace

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import mutsweep  # noqa: E402


def expect(name, actual, wanted):
    if actual != wanted:
        print(f"FAILED: {name}\n  expected {wanted}\n  but was  {actual}")
        sys.exit(1)


def write(path, text=""):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w", encoding="utf-8", newline="\n") as stream:
        stream.write(text)


def git_bash():
    if os.name != "nt":
        return "bash"
    where = subprocess.run(["git", "--exec-path"], capture_output=True, text=True).stdout.strip()
    root = os.path.normpath(os.path.join(where, "..", "..", ".."))
    for candidate in (os.path.join(root, "bin", "bash.exe"), os.path.join(root, "usr", "bin", "bash.exe")):
        if os.path.exists(candidate):
            return candidate
    sys.exit(f"no bash.exe under {root}")


def mutants(work):
    write(os.path.join(work, "mutants.py"), 'MUTANTS = [("M01", M + "Rule.java", "a", "b", "RuleTest")]\n')

    def path(name, *files):
        for file in files:
            write(os.path.join(work, name, "src", "main", "java", file))
        return mutsweep.load_mutants(os.path.join(work, "mutants.py"), os.path.join(work, name))[0][1]

    expect("M is the folder of the root package", path("a", "module-info.java", "io/audits/core/Rule.java", "io/audits/core/xml/Reader.java"),
           "src/main/java/io/audits/core/Rule.java")
    expect("M is the folder that two packages share", path("b", "io/audits/xml/Reader.java", "io/audits/csv/Reader.java"),
           "src/main/java/io/audits/Rule.java")
    expect("M is the source folder when they share none", path("c", "io/A.java", "org/B.java"), "src/main/java/Rule.java")

    lombok = os.path.join(work, "lombok-1.18.46.jar")
    expect("a mutant of a product with Lombok compiles with it", mutsweep.annotation_processing(os.pathsep.join(["a.jar", lombok])), ["-processorpath", lombok])
    expect("without Lombok, no processor runs", mutsweep.annotation_processing(os.pathsep.join(["a.jar", "lombok-ast-1.jar"])), ["-proc:none"])


def compile_error(work):
    root, report = os.path.join(work, "copy"), os.path.join(work, "report.txt")
    write(os.path.join(root, "src", "main", "java", "io", "A.java"), "return 1;")
    write(os.path.join(root, "cp.txt"), "lombok-1.18.46.jar")
    write(os.path.join(work, "mutants.py"), 'MUTANTS = [("M01", M + "A.java", "1", "x", "ATest")]\n')
    warnings = "".join(f"WARNING: {text}\n" for text in (
        "A terminally deprecated method in sun.misc.Unsafe has been called",
        "sun.misc.Unsafe::objectFieldOffset has been called by lombok.permit.Permit",
        "Please consider reporting this to the maintainers of class lombok.permit.Permit",
        "sun.misc.Unsafe::objectFieldOffset will be removed in a future release"))
    real, arguments, home = mutsweep.run, sys.argv, os.environ.get("JAVA_HOME")
    os.environ["JAVA_HOME"] = work
    mutsweep.run = lambda *_: SimpleNamespace(stdout="", stderr=warnings + "A.java:1: error: cannot find symbol\n", returncode=1)
    sys.argv = ["mutsweep.py", root, report, "--mutants", os.path.join(work, "mutants.py")]
    try:
        with contextlib.redirect_stdout(io.StringIO()):
            mutsweep.main()
    finally:
        mutsweep.run, sys.argv = real, arguments
        os.environ.pop("JAVA_HOME") if home is None else os.environ.update(JAVA_HOME=home)
    with open(report, encoding="utf-8") as stream:
        expect("the report has the error of a mutant, and not the warnings that Lombok causes on a new JDK", stream.read(),
               "M01 COMPILE-ERROR src/main/java/io/A.java: A.java:1: error: cannot find symbol\n")


def imports(work):
    classes = os.path.join(work, "classes")
    for name in ("io/audits/core/Rule.class", "org/other/Tool.class", "META-INF/versions/21/io/audits/new/Rule.class", "module-info.class",
                 "io/audits/package-info.class"):
        write(os.path.join(classes, name))
    write(os.path.join(work, "site", "page.adoc"), "[source,java]\n----\nRule rule = new Rule();\n----\n")
    libraries = [os.path.join(work, "junit.jar"), os.path.join(work, "assertj.jar")]
    for jar, name in zip(libraries, ("org/junit/jupiter/api/Test.class", "org/assertj/core/api/Assertions.class")):
        with zipfile.ZipFile(jar, "w") as stream:
            stream.writestr(name, "")
    write(os.path.join(work, "cp.txt"), os.pathsep.join(libraries + ["missing.jar"]) + "\n")
    real, arguments, home = subprocess.run, sys.argv, os.environ.get("JAVA_HOME")
    os.environ["JAVA_HOME"] = work
    subprocess.run = lambda *_, **__: SimpleNamespace(stdout=b"", stderr=b"", returncode=0)
    sys.argv = ["doc_snippets.py", os.path.join(work, "site"), classes, os.path.join(work, "cp.txt"), os.path.join(work, "snippets"),
                os.path.join(work, "report.txt")]
    try:
        header = runpy.run_path(os.path.join(HERE, "doc_snippets.py"))["header"]
    finally:
        subprocess.run, sys.argv = real, arguments
        os.environ.pop("JAVA_HOME") if home is None else os.environ.update(JAVA_HOME=home)
    names = [name for name in re.findall(r"(?m)^import (?:static )?(.+)\.\*;", header) if not name.startswith("java")]
    expect("a block of the docs sees every package that has classes, and only the libraries of the class path", names,
           ["io.audits.core", "org.other", "org.junit.jupiter.api", "org.assertj.core.api.Assertions"])


def time_zones(work):
    copy = os.path.join(work, "copy")
    write(os.path.join(copy, "mvnw"), "#!/bin/sh\necho \"$@\"\n")
    os.chmod(os.path.join(copy, "mvnw"), 0o755)

    def run(pom):
        write(os.path.join(copy, "pom.xml"), pom)
        return subprocess.run([git_bash(), os.path.join(HERE, "run_tz.sh").replace(os.sep, "/"), copy.replace(os.sep, "/"), work.replace(os.sep, "/"), "Asia/Kolkata"],
                              capture_output=True, text=True, encoding="utf-8")

    done, log = run("<project/>\n"), os.path.join(work, "tz-Asia_Kolkata.log")
    expect("a pom that does not read test.timezone stops the run", (done.returncode, "does not read test.timezone" in done.stderr, os.path.exists(log)), (1, True, False))
    run("<argLine>-Duser.timezone=${test.timezone}</argLine>\n")
    with open(log, encoding="utf-8") as stream:
        expect("a pom that reads it runs the tests in the zone", "-Dtest.timezone=Asia/Kolkata" in stream.read(), True)


def main(work):
    mutants(os.path.join(work, "mutants"))
    compile_error(os.path.join(work, "compile"))
    imports(os.path.join(work, "imports"))
    time_zones(os.path.join(work, "zones"))
    print("every case behaves")


if __name__ == "__main__":
    if len(sys.argv) != 2 or os.path.isdir(sys.argv[1]) and os.listdir(sys.argv[1]):
        sys.exit(__doc__)
    main(os.path.abspath(sys.argv[1]))
