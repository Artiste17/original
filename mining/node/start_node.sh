#!/usr/bin/env bash
# Start the release's own program on a chain B node, mining, after checking the program and the network.
#
#   bash mining/node/start_node.sh NODE_DIR
#
# NODE_DIR holds bitcoin.exe, libeay32.dll and mingwm10.dll (from mining/stage.py) and node.env:
#   NAME=b-node-1   ADDRESS=172.16.0.11   IRC_ADDRESS=172.16.0.2
# The program's data goes to NODE_DIR/datadir, its debug.log to NODE_DIR, and this run's records to
# NODE_DIR/runs/<UTC time>/. Every check must pass before the program starts; any failure stops here.
set -euo pipefail
unset CDPATH  # with CDPATH set, cd can print the directory or resolve a relative path elsewhere
NODE=$(cd "$1" && pwd)
HERE=$(cd "$(dirname "$0")" && pwd)
ROOT=$(cd "$HERE/../.." && pwd)
# shellcheck disable=SC1091
. "$NODE/node.env"
: "${NAME:?}" "${ADDRESS:?}" "${IRC_ADDRESS:?}"

RUN="$NODE/runs/$(date -u +%Y%m%dT%H%M%SZ)"
mkdir -p "$RUN" "$NODE/datadir"
fail() { echo "NOT STARTED: $*" | tee -a "$RUN/checks.txt"; exit 4; }

if pgrep -f 'bitcoin\.exe' >/dev/null; then fail "bitcoin.exe is already running"; fi

# 1. The program is the program released, byte for byte.
for f in bitcoin.exe libeay32.dll mingwm10.dll; do
  want=$(awk -F'\t' -v f="$f" '$1==f {print $3}' "$ROOT/evidence/manifest-v0.1.3.tsv")
  got=$(sha256sum "$NODE/$f" | cut -d' ' -f1)
  echo "$f $got" >> "$RUN/checks.txt"
  [ -n "$want" ] && [ "$got" = "$want" ] || fail "$f does not match evidence/manifest-v0.1.3.tsv"
done

# 2. The network is the closed one: no default route, no way out, and the four names the program looks up
#    resolve as chain B needs (src/net.cpp 939, src/irc.cpp 164, src/net.cpp 152 and 170).
{
  echo "== hostname"; hostname
  echo "== addresses"; ip -o addr
  echo "== routes"; ip route; echo "(end of routes)"
  echo "== names"
  for n in "$NAME" chat.freenode.net www.ipaddressworld.com checkip.dyndns.org; do
    echo "$n -> $(getent hosts "$n" | awk '{print $1}' | head -1)"; done
  echo "== a name outside the hosts file"; getent hosts example.com || echo "example.com does not resolve"
  echo "== an outside address"
  if timeout 5 bash -c 'exec 3<>/dev/tcp/1.1.1.1/80' 2>/dev/null; then echo "1.1.1.1:80 REACHABLE"; else echo "1.1.1.1:80 unreachable"; fi
} >> "$RUN/checks.txt" 2>&1
[ "$(hostname)" = "$NAME" ] || fail "hostname is $(hostname), not $NAME"
[ -z "$(ip route show default)" ] || fail "a default route exists"
ip -o addr | grep -q " inet $ADDRESS/" || fail "$ADDRESS is not configured"
r() { getent hosts "$1" | awk '{print $1}' | head -1; }
[ "$(r "$NAME")" = "$ADDRESS" ] || fail "$NAME resolves to $(r "$NAME"), not $ADDRESS"
[ "$(r chat.freenode.net)" = "$IRC_ADDRESS" ] || fail "chat.freenode.net does not resolve to $IRC_ADDRESS"
for n in www.ipaddressworld.com checkip.dyndns.org; do
  [ "$(r "$n")" = "127.0.0.1" ] || fail "$n does not resolve to 127.0.0.1"; done
! getent hosts example.com >/dev/null || fail "an outside name resolves"
! grep -q REACHABLE "$RUN/checks.txt" || fail "an outside address is reachable"
echo "== verdict: closed network, program as released" >> "$RUN/checks.txt"

# 3. A display (the desktop's, or a private one) and the node's own Wine prefix.
export WINEPREFIX="$NODE/wineprefix" WINEDEBUG=-all WINEDLLOVERRIDES="mscoree=;mshtml="
if [ -z "${DISPLAY:-}" ]; then
  Xvfb :77 -nolisten tcp -screen 0 1024x768x24 >"$RUN/xvfb.txt" 2>&1 &
  for _ in $(seq 1 40); do [ -S /tmp/.X11-unix/X77 ] && break; sleep 0.5; done
  export DISPLAY=:77
fi
[ -d "$WINEPREFIX" ] || wineboot -i >"$RUN/wineboot.txt" 2>&1

# 4. The program, unmodified, mining (/gen, src/ui.cpp 3021).
cd "$NODE"
DATADIR=$(winepath -w "$NODE/datadir")
nohup wine bitcoin.exe /gen "/datadir=$DATADIR" >"$RUN/wine-stdout.txt" 2>&1 &
for _ in $(seq 1 60); do pgrep -f 'bitcoin\.exe' >/dev/null && break; sleep 1; done
sleep 5
python3 "$HERE/binding.py" "$NODE" start "$RUN/binding-start.json"
echo "started $NAME at $ADDRESS; records in $RUN"
