#!/bin/bash
# Compiles every commit listed in a file (one SHA per line), in a detached worktree of the clone.
# It checks out each SHA and verifies HEAD before building, because a CRLF list once made every
# checkout fail silently and each "OK" built the wrong tree. Trees already built OK are skipped.
# usage: compile_changed.sh <clone> <worktree> <sha list> <result file>
# env:   SQUASH_BUILD_CMD  build command run in the worktree, in place of the commitCheck setting of the
#                          repository, or of a compile with the Maven wrapper when it has one
#        SQUASH_OK_TREES   file of trees already built OK (default: <result file>.ok-trees)
# Put the worktree on a short path: on Windows a long one passes MAX_PATH under target/.
set -u
clone="$1"; wt="$2"; list="$3"; result="$4"
# The build runs inside the worktree, so its log path must not be relative.
result="$(cd "$(dirname "$result")" && pwd)/$(basename "$result")"
build=${SQUASH_BUILD_CMD:-}
if [ -z "$build" ]; then
  build=$(python -I -X utf8 "$(dirname "$0")/../../../scripts/dbunit_repository.py" commit-check "$clone") || exit 1
fi
ok=${SQUASH_OK_TREES:-$result.ok-trees}
touch "$ok"; : > "$result"
[ -d "$wt" ] || git -C "$clone" worktree add -q --detach "$wt" HEAD || exit 1
i=0
while read -r h; do
  h=${h%$'\r'}
  [ -z "$h" ] && continue
  i=$((i+1))
  t=$(git -C "$clone" rev-parse "$h^{tree}")
  if grep -qx "$t" "$ok"; then echo "$i $h OK(cached)" >> "$result"; continue; fi
  if ! git -C "$wt" checkout -q --detach -f "$h" || [ "$(git -C "$wt" rev-parse HEAD)" != "$h" ]; then
    echo "$i $h CHECKOUT-FAILED" >> "$result"; continue
  fi
  # Without an input of its own, a build such as npm reads the rest of the list, and the loop ends early.
  if (cd "$wt" && bash -c "$build" < /dev/null > "$result.$i.log" 2>&1); then
    echo "$t" >> "$ok"
    echo "$i $h OK $(git -C "$wt" log -1 --format=%s | cut -c1-60)" >> "$result"
  else
    echo "$i $h FAIL $(git -C "$wt" log -1 --format=%s | cut -c1-60)" >> "$result"
  fi
done < "$list"
echo DONE >> "$result"
echo "OK: $(grep -c ' OK' "$result") of $i"
grep -E 'FAIL|CHECKOUT' "$result"
exit 0
