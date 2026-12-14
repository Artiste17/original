#!/usr/bin/env bash
# One rehearsal node: runs inside its own network, hostname, mount and process namespaces (see inside.sh).
set -euo pipefail
NODE=$1; ROOT=$2; N=$3
mount -t tmpfs tmpfs /tmp
mount -t tmpfs tmpfs /run
mount --bind "$NODE/hosts" /etc/hosts
hostname "b-node-$N"
ip link set lo up
for _ in $(seq 1 100); do ip link show eth0 >/dev/null 2>&1 && break; sleep 0.1; done
ip addr add "172.16.0.1$N/24" dev eth0
ip link set eth0 up
bash "$ROOT/mining/node/start_node.sh" "$NODE"
while [ ! -e "$NODE/STOP" ]; do
  if [ -e "$NODE/CAPTURE" ] && [ ! -e "$NODE/CAPTURED" ]; then
    bash "$ROOT/mining/node/capture.sh" "$NODE" "$(dirname "$NODE")/capture-$N" || true
    touch "$NODE/CAPTURED"
  fi
  sleep 2
done
bash "$ROOT/mining/node/stop_node.sh" "$NODE" || true
touch "$NODE/STOPPED"
