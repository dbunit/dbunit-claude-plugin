"""Checks which classes of a jar api_compat.py compares, with canned answers of javap.

usage: test_api_compat.py <empty work dir>

Prints "every case behaves" and exits 0, or names the failing case and exits 1. It needs no JDK.
"""
import contextlib
import io
import os
import runpy
import subprocess
import sys
import zipfile
from types import SimpleNamespace

HERE = os.path.dirname(os.path.abspath(__file__))


def expect(name, actual, wanted):
    if actual != wanted:
        print(f"FAILED: {name}\n  expected {wanted}\n  but was  {actual}")
        sys.exit(1)


def compare(work, old, new):
    """Runs the script on a jar with the old classes, and returns its exit message, its summary, and the classes it misses."""
    jar, report = os.path.join(work, "old.jar"), os.path.join(work, "report.txt")
    with zipfile.ZipFile(jar, "w") as archive:
        for name in old:
            archive.writestr(name, b"")
    if os.path.exists(report):
        os.remove(report)

    def javap(command, **_):
        classes = command[command.index("-cp") + 2:]
        known = classes if command[command.index("-cp") + 1] == jar else [c for c in classes if c in new]
        return SimpleNamespace(stdout="".join(f"public class {c} {{\n  public {c}();\n}}\n" for c in known).encode())

    real, arguments, message, printed = subprocess.run, sys.argv, None, io.StringIO()
    subprocess.run, sys.argv = javap, ["api_compat.py", jar, os.path.join(work, "classes"), report]
    try:
        with contextlib.redirect_stdout(printed):
            runpy.run_path(os.path.join(HERE, "api_compat.py"), run_name="__main__")
    except SystemExit as stop:
        message = stop.code
    finally:
        subprocess.run, sys.argv = real, arguments
    missing = []
    if os.path.exists(report):
        with open(report, encoding="utf-8") as stream:
            missing = [line.strip() for line in stream.read().split("\n\n")[0].splitlines()[1:]]
    return message, printed.getvalue().split(" headers")[0], missing


def main(work):
    os.makedirs(work, exist_ok=True)
    os.environ["JAVA_HOME"] = work
    expect("a class of dbUnit that is gone",
           compare(work, ["org/dbunit/Kept.class", "org/dbunit/Gone.class"], ["org.dbunit.Kept"]),
           (None, "old classes 2 removed 1", ["org.dbunit.Gone"]))
    expect("a class of another product that is gone",
           compare(work, ["io/github/audits/Kept.class", "io/github/audits/Gone.class"], ["io.github.audits.Kept"]),
           (None, "old classes 2 removed 1", ["io.github.audits.Gone"]))
    expect("only the class files of the API count",
           compare(work, ["a/Kept.class", "module-info.class", "META-INF/versions/9/a/Kept.class", "a/notes.txt"], ["a.Kept"]),
           (None, "old classes 1 removed 0", []))
    message, summary, missing = compare(work, ["META-INF/MANIFEST.MF"], [])
    expect("a jar without classes is an error, not a clean result",
           (str(message).endswith("old.jar has no classes to compare"), summary, missing), (True, "", []))
    print("every case behaves")


if __name__ == "__main__":
    if len(sys.argv) != 2 or os.path.isdir(sys.argv[1]) and os.listdir(sys.argv[1]):
        sys.exit(__doc__)
    main(os.path.abspath(sys.argv[1]))
