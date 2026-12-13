#!/usr/bin/env bash
# Runs inside the namespaces created by run_isolated.sh; not meant to be called directly.
# Every isolation step must succeed and be verified before the program starts; any failure ends the run.
set -euo pipefail
RUN=$1; HERE=$2

fail() { echo "ISOLATION FAILED: $*" | tee -a "$RUN/isolation.txt"; exit 4; }

# 1. Isolation.
ip link set lo up
hostname replay
mount -t tmpfs tmpfs /run                   # no sockets of the host: name service, D-Bus, WSL interop
mount -t tmpfs tmpfs /tmp                   # no X server, lock file or socket of the host
mount --bind "$RUN/hosts" /etc/hosts

{
  echo "== network interfaces"; ip -o link
  echo "== addresses"; ip -o addr
  echo "== routes"; ip route; echo "(end of routes)"
  echo "== hosts file"; cat /etc/hosts
  echo "== the names the program looks up"
  for n in replay chat.freenode.net www.ipaddressworld.com checkip.dyndns.org; do echo "$n -> $(getent hosts "$n")"; done
  echo "== a name outside the hosts file"; getent hosts example.com || echo "example.com does not resolve"
  echo "== an outside address"
  if timeout 5 bash -c 'exec 3<>/dev/tcp/1.1.1.1/80' 2>/dev/null; then echo "1.1.1.1:80 REACHABLE"; else echo "1.1.1.1:80 unreachable"; fi
  echo "== WSL interop"; if [ -e /run/WSL ] || [ -n "${WSL_INTEROP:-}" ]; then echo "PRESENT"; else echo "absent"; fi
} > "$RUN/isolation.txt" 2>&1

[ "$(ip -o link | wc -l)" -eq 1 ] || fail "an interface other than loopback exists"
ip -o link | grep -q 'lo:.*UP' || fail "loopback is not up"
[ -z "$(ip route)" ] || fail "a route exists"
for n in replay chat.freenode.net www.ipaddressworld.com checkip.dyndns.org; do
  [ "$(getent hosts "$n" | awk '{print $1}')" = "127.0.0.1" ] || fail "$n does not resolve to 127.0.0.1"
done
! getent hosts example.com >/dev/null || fail "an outside name resolves"
! grep -q REACHABLE "$RUN/isolation.txt" || fail "an outside address is reachable"
! grep -q PRESENT "$RUN/isolation.txt" || fail "WSL interop is reachable"
echo "== verdict: isolated" >> "$RUN/isolation.txt"
if [ "${ISOLATION_ONLY:-0}" = 1 ]; then cat "$RUN/isolation.txt"; exit 0; fi

# 2. A private display, and a fresh Wine prefix.
export WINEPREFIX="$RUN/wineprefix" WINEDEBUG=-all WINEDLLOVERRIDES="mscoree=;mshtml="
Xvfb :77 -nolisten tcp -screen 0 1024x768x24 >"$RUN/xvfb.txt" 2>&1 &
for _ in $(seq 1 40); do [ -S /tmp/.X11-unix/X77 ] && break; sleep 0.5; done
[ -S /tmp/.X11-unix/X77 ] || fail "the private display did not start"
export DISPLAY=:77
wineboot -i >"$RUN/wineboot.txt" 2>&1

# 3. The program, unmodified. It writes debug.log to its working folder.
cd "$RUN"
DATADIR=$(winepath -w "$RUN/datadir")
wine bitcoin.exe "/datadir=$DATADIR" >"$RUN/wine-stdout.txt" 2>&1 &
WINE=$!

# 4. The feeder serves the blocks and returns when the program's best height is the last block.
set +e
python3 "$HERE/feed_v01.py" --blocks "$RUN/blocks-2009.dat" --debug-log "$RUN/debug.log" \
  --status "$RUN/feeder-status.json"
RC=$?

# 5. Let the last writes settle, then stop the program. Leaving this namespace ends every process in it.
sleep 10
wineserver -k 2>/dev/null
wait "$WINE" 2>/dev/null
exit $RC
