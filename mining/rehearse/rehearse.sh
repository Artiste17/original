#!/usr/bin/env bash
# Rehearse chain B on one Linux machine (or WSL) before any VM is built: the IRC server and two nodes, each
# in its own network, hostname, mount and process namespaces, joined by a private 172.16.0.0/24 bridge with
# no route anywhere else. The same node scripts the VMs use (mining/node/) start each node.
#
#   bash mining/rehearse/rehearse.sh STAGE OUT [MINUTES]
#     STAGE    folder from mining/stage.py (bitcoin.exe, libeay32.dll, mingwm10.dll)
#     OUT      folder that receives the rehearsal's records (created; must not exist)
#     MINUTES  how long the nodes run after the first shared block (default 5); WAIT_MINUTES (env,
#              default 180) bounds the wait for that block: at difficulty 1 a block takes about 4.3
#              billion hashes, tens of minutes for two nodes under Wine, more on a slow machine
#
# What it checks: both nodes find each other over IRC and connect; one mines a block and the other receives
# it over that connection; each node is captured with mining/node/capture.sh from inside its own namespaces;
# and mining/verify_b.py passes both captures.
#
# Needs: wine, Xvfb, python3, unshare, nsenter, ip, ircd-hybrid (its service disabled; this starts its own).
set -euo pipefail
unset CDPATH  # with CDPATH set, cd can print the directory or resolve a relative path elsewhere
STAGE=$(cd "$1" && pwd); OUT=$2; MINUTES=${3:-5}
HERE=$(cd "$(dirname "$0")" && pwd); ROOT=$(cd "$HERE/../.." && pwd)
for tool in wine wineserver winepath wineboot Xvfb python3 unshare nsenter ip ircd-hybrid; do
  command -v "$tool" >/dev/null || { echo "missing: $tool"; exit 3; }
done
[ -e "$OUT" ] && { echo "refusing: $OUT already exists"; exit 3; }
BASE="${XDG_CACHE_HOME:-$HOME/.cache}/original-b"; mkdir -p "$BASE"
WORK=$(mktemp -d "$BASE/rehearse.XXXXXX")
for n in 1 2; do
  mkdir -p "$WORK/b-node-$n"
  cp "$STAGE/bitcoin.exe" "$STAGE/libeay32.dll" "$STAGE/mingwm10.dll" "$WORK/b-node-$n/"
done
set +e
env -u WSL_INTEROP -u WSLENV -u WSL_DISTRO_NAME -u DISPLAY -u WAYLAND_DISPLAY -u XDG_RUNTIME_DIR \
    -u DBUS_SESSION_BUS_ADDRESS -u PULSE_SERVER \
  unshare --user --map-root-user --net --mount --uts --pid --fork --kill-child \
  bash "$HERE/inside.sh" "$WORK" "$ROOT" "$MINUTES"
RC=$?
set -e
mkdir -p "$OUT"
( cd "$WORK" && tar --exclude='wineprefix' --exclude='*.exe' --exclude='*.dll' -cf - . ) | ( cd "$OUT" && tar -xf - )
rm -rf "$WORK"
echo "rehearsal finished with status $RC; records in $OUT"
exit $RC
