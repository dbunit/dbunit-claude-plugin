import subprocess, sys, re
# usage: flatdiff.py <repo> <from> <to> <outprefix> <pathspec...>
repo, a, b, out = sys.argv[1:5]
paths = sys.argv[5:]
# git diff would follow the settings of the person who runs this, such as diff.noprefix and diff.external
done = subprocess.run(["git", "-C", repo, "-c", "core.quotePath=false", "diff-tree", "-p", "-U0", "-M40%", a, b, "--"] + paths,
                      capture_output=True)
if done.returncode:
    sys.exit(f"git diff-tree failed: {done.stderr.decode('utf-8', 'replace').strip()}")
raw = done.stdout.decode("utf-8", "replace")
added, removed = [], []
path = old_path = None
newl = oldl = 0
in_hunk = False  # there, "--- x" is the removed line "-- x", and "+++ x" the added line "++ x"
for line in raw.split("\n"):  # splitlines() would also split at a form feed, or at U+0085
    if line.startswith("diff --git "):
        in_hunk = False
        continue
    if line.startswith("+++ ") and not in_hunk:
        path = line[6:].removesuffix("\t") if line.startswith("+++ b/") else None
        continue
    if line.startswith("--- ") and not in_hunk:
        old_path = line[6:].removesuffix("\t") if line.startswith("--- a/") else None
        continue
    m = re.match(r"@@ -(\d+)(?:,\d+)? \+(\d+)(?:,\d+)? @@", line)
    if m:
        in_hunk = True
        oldl = int(m.group(1))
        newl = int(m.group(2))
        continue
    if not in_hunk:
        continue
    if line.startswith("+"):
        added.append(f"{path}:{newl}:{line[1:].rstrip(chr(13))}"); newl += 1
    elif line.startswith("-"):
        removed.append(f"{old_path}:{oldl}:{line[1:].rstrip(chr(13))}"); oldl += 1
with open(out + "-added.txt", "w", encoding="utf-8") as f:
    f.write("\n".join(added) + "\n")
with open(out + "-removed.txt", "w", encoding="utf-8") as f:
    f.write("\n".join(removed) + "\n")
print(out, len(added), len(removed))
