#!/usr/bin/env bash
# Capture a chain B node while it runs: a fresh binding record, then copies of its data and log.
#
#   bash mining/node/capture.sh NODE_DIR OUT
#
# OUT (created; must not exist) receives binding.json, datadir/ (blk0001.dat, blkindex.dat, addr.dat,
# wallet.dat, database/), debug.log, window.png (the program's window) and SHA256SUMS. The program only appends
# to its block file, so a copy taken while it runs is a valid prefix; the other files are as they stood then.
# OUT holds the node's wallet: it belongs in private storage, not in a repository.
set -euo pipefail
unset CDPATH  # with CDPATH set, cd can print the directory or resolve a relative path elsewhere
NODE=$(cd "$1" && pwd); OUT=$2
HERE=$(cd "$(dirname "$0")" && pwd)
[ -e "$OUT" ] && { echo "refusing: $OUT already exists"; exit 3; }
mkdir -p "$OUT"
python3 "$HERE/binding.py" "$NODE" capture "$OUT/binding.json"
cp -a "$NODE/datadir" "$OUT/datadir"
cp -a "$NODE/debug.log" "$OUT/debug.log"
cp -a "$NODE/runs" "$OUT/runs"
# The program's window, from the node's own display (the private one start_node.sh opened, if no desktop).
if command -v import >/dev/null; then
  DISPLAY=${DISPLAY:-:77} import -window root "$OUT/window.png" 2>/dev/null || echo "no window image" > "$OUT/window.txt"
fi
(
  cd "$OUT"
  find . -type f ! -path './SHA256SUMS' -printf '%P\0' |
    LC_ALL=C sort -z |
    xargs -0 sha256sum -- > SHA256SUMS
)
echo "captured $(grep -c . "$OUT/SHA256SUMS") files to $OUT"
