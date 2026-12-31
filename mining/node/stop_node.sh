#!/usr/bin/env bash
# Stop a chain B node the way its own window would: a binding record first, then a close request, so the
# program writes its databases and exits by itself.
#
#   bash mining/node/stop_node.sh NODE_DIR
set -euo pipefail
unset CDPATH  # with CDPATH set, cd can print the directory or resolve a relative path elsewhere
NODE=$(cd "$1" && pwd)
HERE=$(cd "$(dirname "$0")" && pwd)
RUN=$(ls -d "$NODE"/runs/*/ | tail -1)
export WINEPREFIX="$NODE/wineprefix" WINEDEBUG=-all
python3 "$HERE/binding.py" "$NODE" stop "${RUN}binding-stop.json"
wine taskkill /IM bitcoin.exe >/dev/null 2>&1 || true          # a close request, not a kill
for _ in $(seq 1 90); do pgrep -f 'bitcoin\.exe' >/dev/null || break; sleep 1; done
if pgrep -f 'bitcoin\.exe' >/dev/null; then
  echo "bitcoin.exe did not exit within 90 s; ending Wine" | tee -a "${RUN}checks.txt"
  wineserver -k || true
fi
echo "stopped; records in $RUN"
