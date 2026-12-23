#!/bin/bash
# Makes a compiled git archive copy of a commit for probes, mutation runs and sweeps.
# usage: snapshot.sh <repo> <sha> <dest dir> [Maven argument ...]
# The extra arguments go to Maven, such as -pl <module> for a repository with modules. The files
# below are then in the module's folder of the copy.
# The copy holds target/classes, target/test-classes and cp.txt (the test class path), which
# run_probe.py, mutsweep.py and doc_snippets.py read. Never build in the working checkout: someone
# may be working or rewriting the branch there.
set -e
repo="$1"; sha="$2"; dest="$3"; shift 3 || true
if [ -z "$repo" ] || [ -z "$sha" ] || [ -z "$dest" ]; then
  echo "usage: snapshot.sh <repo> <sha> <dest dir> [Maven argument ...]" >&2
  exit 2
fi
short=$(git -C "$repo" rev-parse --short "$sha")
rm -rf "$dest"
mkdir -p "$dest"
git -C "$repo" archive "$sha" | tar -x -C "$dest"
cd "$dest"
./mvnw -o -q -DskipTests test-compile dependency:build-classpath "-Dmdep.outputFile=cp.txt" "-Dmdep.includeScope=test" "$@"
echo "snapshot of $short ready in $dest"
