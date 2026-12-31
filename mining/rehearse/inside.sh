#!/usr/bin/env bash
# Runs inside the namespaces created by rehearse.sh; not meant to be called directly.
set -euo pipefail
unset CDPATH  # with CDPATH set, cd can print the directory or resolve a relative path elsewhere
WORK=$1; ROOT=$2; MINUTES=$3; WAIT_MINUTES=${WAIT_MINUTES:-180}
HERE=$(cd "$(dirname "$0")" && pwd)
LOG="$WORK/rehearsal.txt"
say() { echo "$(date -u +%H:%M:%S) $*" | tee -a "$LOG"; }
fail() { say "FAILED: $*"; for n in 1 2; do touch "$WORK/b-node-$n/STOP"; done; sleep 20; exit 5; }

mount -t tmpfs tmpfs /run
mount -t tmpfs tmpfs /tmp
ip link set lo up
hostname b-irc

# The closed network: a bridge, the IRC server's address on it, no route anywhere else.
ip link add br0 type bridge
ip addr add 172.16.0.2/24 dev br0
ip link set br0 up
{ echo "== outer network"; ip -o addr; ip route; } >> "$LOG"

# The IRC server, as an ordinary user (ircd-hybrid refuses to run as root).
mkdir -p "$WORK/irc"
sed 's/IRC_ADDRESS/172.16.0.2/' "$ROOT/mining/irc/ircd.conf" > "$WORK/irc/ircd.conf"
for f in kline dline xline resv; do : > "$WORK/irc/$f.db"; done
unshare --user --map-user=1000 --map-group=1000 ircd-hybrid -foreground \
  -configfile "$WORK/irc/ircd.conf" -logfile "$WORK/irc/ircd.log" -pidfile "$WORK/irc/ircd.pid" \
  -klinefile "$WORK/irc/kline.db" -dlinefile "$WORK/irc/dline.db" -xlinefile "$WORK/irc/xline.db" \
  -resvfile "$WORK/irc/resv.db" > "$WORK/irc/stdout.txt" 2>&1 &
for _ in $(seq 1 20); do ss -ltn | grep -q '172.16.0.2:6667' && break; sleep 0.5; done
ss -ltn | grep -q '172.16.0.2:6667' || fail "IRC server is not listening"
say "IRC server listening on 172.16.0.2:6667"

# Two nodes, each in its own network, hostname, mount and process namespaces, wired to the bridge.
for n in 1 2; do
  NODE="$WORK/b-node-$n"
  printf 'NAME=b-node-%s\nADDRESS=172.16.0.1%s\nIRC_ADDRESS=172.16.0.2\n' "$n" "$n" > "$NODE/node.env"
  printf '127.0.0.1 localhost www.ipaddressworld.com checkip.dyndns.org\n172.16.0.1%s b-node-%s\n172.16.0.2 chat.freenode.net\n' \
    "$n" "$n" > "$NODE/hosts"
  unshare --net --mount --uts --pid --fork --mount-proc bash "$HERE/node_ns.sh" "$NODE" "$ROOT" "$n" \
    > "$NODE/node_ns.txt" 2>&1 &
  P=$!
  for _ in $(seq 1 50); do [ "$(readlink /proc/$P/ns/net)" != "$(readlink /proc/self/ns/net)" ] && break; sleep 0.1; done
  ip link add "vb$n" type veth peer name eth0 netns "$P"
  ip link set "vb$n" master br0 up
  say "b-node-$n wired as 172.16.0.1$n"
done

# 1. Discovery: each node's log shows the other's nick over IRC and a connection between them.
ok=0
for _ in $(seq 1 180); do
  if grep -aq 'GOT \(JOIN\|WHO\): \[u' "$WORK/b-node-1/debug.log" 2>/dev/null &&
     grep -aq 'GOT \(JOIN\|WHO\): \[u' "$WORK/b-node-2/debug.log" 2>/dev/null &&
     grep -aqE '(connected|accepted connection from) 172\.16\.0\.12' "$WORK/b-node-1/debug.log" 2>/dev/null &&
     grep -aqE '(connected|accepted connection from) 172\.16\.0\.11' "$WORK/b-node-2/debug.log" 2>/dev/null; then ok=1; break; fi
  sleep 5
done
for n in 1 2; do
  { echo "== b-node-$n"; grep -aE 'GOT (JOIN|WHO)|^connected|accepted connection|BitcoinMiner started' "$WORK/b-node-$n/debug.log" | head -12; } >> "$LOG" 2>/dev/null || true
done
[ $ok = 1 ] || fail "the nodes did not find each other over IRC within 15 minutes"
say "discovery: both nodes saw each other's nick over IRC and connected"

# 2. A mined block on both: one node mines, the other receives it over the connection they found.
ok=0
for _ in $(seq 1 $((WAIT_MINUTES * 12))); do
  h1=$( (grep -aoE 'new best=[0-9a-f]+  height=[1-9][0-9]*' "$WORK/b-node-1/debug.log" 2>/dev/null || true) | tail -1 | cut -d= -f2 | cut -c1-14)
  h2=$( (grep -aoE 'new best=[0-9a-f]+  height=[1-9][0-9]*' "$WORK/b-node-2/debug.log" 2>/dev/null || true) | tail -1 | cut -d= -f2 | cut -c1-14)
  [ -n "$h1" ] && [ "$h1" = "$h2" ] && { ok=1; break; }
  sleep 5
done
for n in 1 2; do grep -aE 'proof-of-work found|  hash: |new best|ProcessBlock: ACCEPTED' "$WORK/b-node-$n/debug.log" | sed "s/^/b-node-$n: /" >> "$LOG" || true; done
[ $ok = 1 ] || fail "no mined block reached both nodes within $WAIT_MINUTES minutes"
say "mining and relay: both nodes have the same mined block at their tip ($h1)"

# 3. Run on for a while, capture each node from inside its own namespaces, stop them, verify the captures.
say "running for $MINUTES more minute(s)"
sleep $((MINUTES * 60))
for n in 1 2; do touch "$WORK/b-node-$n/CAPTURE"; done
for n in 1 2; do for _ in $(seq 1 60); do [ -e "$WORK/b-node-$n/CAPTURED" ] && break; sleep 2; done; done
for n in 1 2; do touch "$WORK/b-node-$n/STOP"; done
for n in 1 2; do for _ in $(seq 1 60); do [ -e "$WORK/b-node-$n/STOPPED" ] && break; sleep 2; done; done
python3 "$ROOT/mining/verify_b.py" "$WORK/capture-1" "$WORK/capture-2" --json "$WORK/verify.json" > "$WORK/verify.txt" 2>&1 \
  && say "verify_b.py: ALL CHECKS PASS" || fail "verify_b.py reported failures (see verify.txt)"
python3 - "$WORK/verify.json" >> "$LOG" <<'PY'
import json, sys
r = json.load(open(sys.argv[1]))
for k, v in r.items():
    if isinstance(v, dict) and 'height' in v:
        print('%s: height %d, tip %s, same process since start: %s' % (k.rsplit('/', 1)[-1], v['height'], v['tip'][:16], v.get('same_process_since_start')))
print('comparison:', r.get('comparison'))
PY
say "rehearsal complete"
