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
if [ ! -f mvnw ]; then
  echo "$short has no Maven wrapper: make the snapshot as the facts of the repository say" >&2
  exit 1
fi
# The goal needs its version: Maven 3.10 no longer sets one for this plugin, and without it, Maven
# has to look up the newest one, which it cannot do offline.
dependency_plugin=org.apache.maven.plugins:maven-dependency-plugin:3.10.0
if ! ./mvnw -o -q -DskipTests test-compile "$dependency_plugin:build-classpath" "-Dmdep.outputFile=cp.txt" "-Dmdep.includeScope=test" "$@"; then
  echo "Maven could not make the snapshot. If it did not find the dependency plugin, which no build has to use," >&2
  echo "download it once, and then run this script again:" >&2
  echo "  (cd \"$dest\" && ./mvnw -q -N $dependency_plugin:help)" >&2
  exit 1
fi
echo "snapshot of $short ready in $dest"
