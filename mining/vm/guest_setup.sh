#!/usr/bin/env bash
# Set up one chain B guest while it still has its install-time NAT adapter. Run as root inside the guest,
# from a clone of this repository:
#
#   sudo bash mining/vm/guest_setup.sh irc      b-irc     172.16.0.2   the IRC server
#   sudo bash mining/vm/guest_setup.sh node1    b-node-1  172.16.0.11  a node
#   sudo bash mining/vm/guest_setup.sh node2    b-node-2  172.16.0.12  a node
#
# Then power the three guests off and run `create_vms.sh seal` on the host: the NAT adapter goes, and the
# internal network obl-b is the guests' only connection.
#
# The clock: with no network after sealing there is no time server, and the program rejects a block whose
# time is more than 2 hours ahead of its own. virtualbox-guest-utils keeps each guest's clock on the host's.
set -euo pipefail
unset CDPATH  # with CDPATH set, cd can print the directory or resolve a relative path elsewhere
ROLE=${1:?irc | node1 | node2}
HERE=$(cd "$(dirname "$0")" && pwd); ROOT=$(cd "$HERE/../.." && pwd)
case "$ROLE" in
  irc)   NAME=b-irc;    ADDRESS=172.16.0.2 ;;
  node1) NAME=b-node-1; ADDRESS=172.16.0.11 ;;
  node2) NAME=b-node-2; ADDRESS=172.16.0.12 ;;
  *) echo "role must be irc, node1 or node2"; exit 2 ;;
esac
IRC_ADDRESS=172.16.0.2
USER_NAME=${SUDO_USER:-b}
export DEBIAN_FRONTEND=noninteractive

# 1. Packages, while the NAT adapter is still there.
apt-get update -q
apt-get install -y -q virtualbox-guest-utils python3
if [ "$ROLE" = irc ]; then
  apt-get install -y -q ircd-hybrid
  systemctl disable --now ircd-hybrid 2>/dev/null || true
else
  dpkg --add-architecture i386
  add-apt-repository -y multiverse
  apt-get update -q
  apt-get install -y -q wine wine32:i386 xvfb imagemagick 7zip 7zip-rar
fi

# 2. The internal adapter: the en* interface that is not carrying the default route (that one is NAT).
NAT_IF=$(ip route show default | awk '{print $5; exit}')
B_IF=$(ip -o link | awk -F': ' '{print $2}' | grep -E '^en' | grep -vx "$NAT_IF" | head -1)
[ -n "$B_IF" ] || { echo "no second adapter found (is adapter 2 attached to obl-b?)"; exit 3; }
MAC=$(cat "/sys/class/net/$B_IF/address")
cat > /etc/netplan/60-obl-b.yaml <<EOF
network:
  version: 2
  ethernets:
    obl-b:
      match: {macaddress: "$MAC"}
      set-name: obl-b
      dhcp4: false
      dhcp6: false
      addresses: [$ADDRESS/24]
EOF
chmod 600 /etc/netplan/60-obl-b.yaml
netplan apply

# 3. The name and the names the program looks up. No 127.0.1.1 line: the node's own name must resolve to
#    its 172.16 address, or the program announces an address nobody can reach (src/irc.cpp 186-189).
hostnamectl set-hostname "$NAME"
cat > /etc/hosts <<EOF
127.0.0.1 localhost www.ipaddressworld.com checkip.dyndns.org
$ADDRESS $NAME
$IRC_ADDRESS chat.freenode.net b-irc
EOF

# 4. The role.
if [ "$ROLE" = irc ]; then
  install -d -m 755 /etc/obl-b
  sed "s/IRC_ADDRESS/$IRC_ADDRESS/" "$ROOT/mining/irc/ircd.conf" > /etc/obl-b/ircd.conf
  install -d -o irc -g irc /var/lib/obl-b-irc
  cat > /etc/systemd/system/b-irc.service <<EOF
[Unit]
Description=chain B IRC server (ircd-hybrid) on $IRC_ADDRESS:6667
Wants=network-online.target
After=network-online.target
[Service]
User=irc
Group=irc
WorkingDirectory=/var/lib/obl-b-irc
# ircd-hybrid keeps running without a listener if it cannot bind its address, so start it only once
# the address is on the interface: after sealing, the boot's wait for the network can time out first.
ExecStartPre=/bin/sh -c 'for i in \$(seq 120); do ip -4 -o addr show | grep -q " $IRC_ADDRESS/" && exit 0; sleep 1; done; echo "$IRC_ADDRESS not up"; exit 1'
RestartSec=5
ExecStart=/usr/sbin/ircd-hybrid -foreground -configfile /etc/obl-b/ircd.conf -logfile /var/lib/obl-b-irc/ircd.log -pidfile /var/lib/obl-b-irc/ircd.pid -klinefile /var/lib/obl-b-irc/kline.db -dlinefile /var/lib/obl-b-irc/dline.db -xlinefile /var/lib/obl-b-irc/xline.db -resvfile /var/lib/obl-b-irc/resv.db
Restart=always
[Install]
WantedBy=multi-user.target
EOF
  systemctl daemon-reload
  systemctl enable --now b-irc
  echo "b-irc ready on $IRC_ADDRESS:6667"
else
  NODE=/home/$USER_NAME/$NAME
  sudo -u "$USER_NAME" bash -c "cd '$ROOT' && python3 tools/fetch.py && python3 mining/stage.py '$NODE'"
  printf 'NAME=%s\nADDRESS=%s\nIRC_ADDRESS=%s\n' "$NAME" "$ADDRESS" "$IRC_ADDRESS" > "$NODE/node.env"
  chown "$USER_NAME:$USER_NAME" "$NODE/node.env"
  echo "$NAME ready: after sealing, as $USER_NAME run  bash $ROOT/mining/node/start_node.sh $NODE"
fi
