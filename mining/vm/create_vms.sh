#!/usr/bin/env bash
# Create chain B's three VirtualBox VMs on the host: b-irc, b-node-1, b-node-2.
#
#   bash mining/vm/create_vms.sh create ISO      make the VMs and start an unattended Ubuntu Server install
#   bash mining/vm/create_vms.sh seal            after guest_setup.sh: remove the install-time NAT adapter
#   bash mining/vm/create_vms.sh show            print each VM's network adapters
#
# ISO: an Ubuntu Server 24.04 image. Runs wherever VBoxManage does (Linux, macOS, Git Bash on Windows).
# Sizes can be changed with environment variables before `create`:
#   NODE_RAM_MB=1536  IRC_RAM_MB=512  NODE_CPUS=1  NODE_CPU_CAP=50  DISK_MB=20000
#
# Adapter 1 is NAT, only so the guests can install their packages; `seal` removes it. Adapter 2 is the
# internal network `obl-b`: no host access, no route out. Nothing else is attached.
set -euo pipefail
VBM=${VBOXMANAGE:-VBoxManage}
NODE_RAM_MB=${NODE_RAM_MB:-1536}; IRC_RAM_MB=${IRC_RAM_MB:-512}
NODE_CPUS=${NODE_CPUS:-1}; NODE_CPU_CAP=${NODE_CPU_CAP:-50}; DISK_MB=${DISK_MB:-20000}
VMS="b-irc b-node-1 b-node-2"

create() {
  local iso=$1
  [ -f "$iso" ] || { echo "no ISO at $iso"; exit 3; }
  for vm in $VMS; do
    if $VBM showvminfo "$vm" >/dev/null 2>&1; then echo "refusing: $vm already exists"; exit 3; fi
  done
  for vm in $VMS; do
    local ram=$NODE_RAM_MB cap=$NODE_CPU_CAP
    [ "$vm" = b-irc ] && { ram=$IRC_RAM_MB; cap=25; }
    $VBM createvm --name "$vm" --ostype Ubuntu_64 --register
    $VBM modifyvm "$vm" --memory "$ram" --cpus "$NODE_CPUS" --cpuexecutioncap "$cap" \
      --nic1 nat --nic2 intnet --intnet2 obl-b --audio-enabled off --usb off --clipboard-mode disabled \
      --drag-and-drop disabled --rtc-use-utc on
    local folder; folder=$($VBM showvminfo "$vm" --machinereadable | sed -n 's/^CfgFile="\(.*\)\/[^/]*"$/\1/p')
    $VBM createmedium disk --filename "$folder/$vm.vdi" --size "$DISK_MB"
    $VBM storagectl "$vm" --name SATA --add sata --controller IntelAhci
    $VBM storageattach "$vm" --storagectl SATA --port 0 --device 0 --type hdd --medium "$folder/$vm.vdi"
    $VBM unattended install "$vm" --iso="$iso" --hostname="$vm.b" --user=b --password=b \
      --time-zone=UTC --locale=en_US --country=US --start-vm=gui || {
        echo "unattended install was not accepted for $vm: install Ubuntu Server from the ISO by hand"
        echo "(user b, hostname $vm), then continue with guest_setup.sh"; }
  done
  echo "when the installs finish: copy mining/ and the staged binaries into each guest and run"
  echo "  sudo bash guest_setup.sh irc | node1 | node2"
}

seal() {
  for vm in $VMS; do
    if $VBM showvminfo "$vm" --machinereadable | grep -q '^VMState="running"'; then
      echo "power off $vm first"; exit 3; fi
  done
  for vm in $VMS; do $VBM modifyvm "$vm" --nic1 none; done
  show
}

show() {
  for vm in $VMS; do
    echo "== $vm"
    $VBM showvminfo "$vm" --machinereadable | grep -E '^(nic[1-8]|intnet[1-8])=' | grep -v '"none"'
  done
}

case "${1:-}" in
  create) create "${2:?ISO path}" ;;
  seal) seal ;;
  show) show ;;
  *) sed -n '2,13p' "$0"; exit 2 ;;
esac
