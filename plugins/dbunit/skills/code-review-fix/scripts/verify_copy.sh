#!/bin/bash
# Runs the pre-report checks on a copy of HEAD plus the working-tree changes, so the checkout stays
# editable and the maintainer's concurrent work is not disturbed.
# usage: verify_copy.sh <repo> <work dir> <name> [<step>=<command> ...]
# Writes <work dir>/verify-<name>.status (one line per step with its exit code) and one log per step.
# Each command runs in the copy's root, one after the other. Without steps, it runs those of the
# repository's tipChecks setting, in the order there. A status line also counts the lines of the log
# with "warning:", as javadoc and javac write them.
repo="$1"; work="$2"; name="$3"; shift 3
if [ -z "$repo" ] || [ -z "$work" ] || [ -z "$name" ]; then
  echo "usage: verify_copy.sh <repo> <work dir> <name> [<step>=<command> ...]" >&2
  exit 2
fi
# tar reads the \4 or the \t of a Windows path as a character, so it needs the path of Bash.
mkdir -p "$work" && work=$(cd "$work" && pwd) || exit 1
rm -f "$work/verify-$name.status"
if [ $# -eq 0 ]; then
  checks=$(python -I -X utf8 "$(dirname "$0")/../../../scripts/dbunit_repository.py" tip-checks "$repo") || exit 1
  steps=()  # without mapfile, which the Bash 3.2 of macOS does not have
  while IFS= read -r step; do steps+=("$step"); done <<< "$checks"
  set -- "${steps[@]}"
fi
dest="$work/verify-$name"
status="$work/verify-$name.status"
rm -rf "$dest"
mkdir -p "$dest"
cd "$repo" || exit 1
if ! (set -o pipefail; git archive HEAD | tar -x -C "$dest"); then
  echo "could not copy the files of $repo to $dest, so no check ran" >&2
  exit 1
fi
# overlay modified files; a file that the working tree deleted, or that Git no longer tracks, is deleted in the copy too
# without -z, Git quotes a name that is not ASCII, and no file has the quoted name; with renames, it leaves out the old name
# the deleted files first: where a name can have either case, as on Windows, the new name of a file can be the old one in another case
# with ./ in front, a name that starts with a dash is no option
# tar copies a link as a link, where cp would write into the file that the link of the copy points to, and it keeps the mode of a file
if ! (set -o pipefail
  git diff --name-only --no-renames --diff-filter=D -z HEAD | while IFS= read -r -d '' f; do
    cd "$dest" && rm -rf "./$f" || exit 1
    rmdir -p "$(dirname "./$f")" 2> /dev/null || true  # an empty folder goes too, as a file can have its name now
  done &&
  git diff --name-only --no-renames --diff-filter=d -z HEAD | tar --null --no-recursion -T - -cf - | tar -x -C "$dest"); then
  echo "could not copy the changed files of $repo to $dest, so no check ran" >&2
  exit 1
fi
echo "copy of $(git rev-parse --short HEAD) plus $(git diff --name-only --no-renames HEAD | wc -l) changed files" > "$status"
cd "$dest" || exit 1
for step in "$@"; do
  label="${step%%=*}"
  log="$work/verify-$name-$label.log"
  bash -c "${step#*=}" > "$log" 2>&1 < /dev/null
  echo "$label exit=$? warnings=$(grep -c 'warning:' "$log") $(date +%T)" >> "$status"
done
echo done >> "$status"
