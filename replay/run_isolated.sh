#!/usr/bin/env bash
# Run the release's own bitcoin.exe, unmodified, under Wine, with no network but loopback, and serve it the
# real 2009 blocks. Linux (or WSL); no root needed: user, network, mount, UTS and PID namespaces give the run
# its own loopback-only network, its own hosts file, its own hostname, empty /run and /tmp, and its own
# process tree, which ends with it.
#
#   bash replay/run_isolated.sh STAGE BLOCKS OUT
#     STAGE   folder holding bitcoin.exe, libeay32.dll and mingwm10.dll, checked against the manifest
#     BLOCKS  artifacts/chain/blocks-2009.dat
#     OUT     folder that receives the run's evidence (created; must not exist)
#
# Needs: wine (with 32-bit support), Xvfb, python3, unshare (util-linux), ip (iproute2), and a kernel that
# allows unprivileged user namespaces.
set -euo pipefail
unset CDPATH  # with CDPATH set, cd can print the directory or resolve a relative path elsewhere

STAGE=$(cd "$1" && pwd); BLOCKS=$(cd "$(dirname "$2")" && pwd)/$(basename "$2"); OUT=$3
HERE=$(cd "$(dirname "$0")" && pwd)
for tool in wine wineserver winepath wineboot Xvfb python3 unshare ip getent; do
  command -v "$tool" >/dev/null || { echo "missing: $tool (see replay/README.md)"; exit 3; }
done
[ -e "$OUT" ] && { echo "refusing: $OUT already exists"; exit 3; }

# The run lives on the Linux filesystem, outside /tmp (which the run replaces with an empty one):
# Berkeley DB under Wine is not reliable on a Windows-mounted path.
BASE="${XDG_CACHE_HOME:-$HOME/.cache}/original-replay"
mkdir -p "$BASE"
RUN=$(mktemp -d "$BASE/run.XXXXXX")
trap 'rm -rf "$RUN"' EXIT
mkdir -p "$RUN/datadir" "$RUN/wineprefix"
cp "$STAGE/bitcoin.exe" "$STAGE/libeay32.dll" "$STAGE/mingwm10.dll" "$RUN/"
cp "$BLOCKS" "$RUN/blocks-2009.dat"
( cd "$RUN" && sha256sum bitcoin.exe libeay32.dll mingwm10.dll blocks-2009.dat > inputs.sha256 )

# Every name v0.1.3 looks up, pointed at loopback. Three of the lookups use the result unchecked, so a failed
# lookup crashes the program: chat.freenode.net (src/irc.cpp:164) at once, and www.ipaddressworld.com and
# checkip.dyndns.org (src/net.cpp:152, :170) after its direct connections to 70.86.96.218 and 208.78.68.70
# fail. The fourth is the machine's own name (src/net.cpp:939).
cat > "$RUN/hosts" <<'EOF'
127.0.0.1 localhost replay chat.freenode.net www.ipaddressworld.com checkip.dyndns.org
EOF

{
  echo "date_utc: $(date -u +%Y-%m-%dT%H:%M:%SZ)"
  echo "kernel: $(uname -sr)"
  echo "wine: $(wine --version 2>/dev/null)"
  echo "xvfb: $(dpkg-query -W -f='${Version}' xvfb 2>/dev/null || echo unknown)"
  echo "python3: $(python3 --version 2>&1)"
} > "$RUN/environment.txt"

set +e
env -u WSL_INTEROP -u WSLENV -u WSL_DISTRO_NAME -u DISPLAY -u WAYLAND_DISPLAY -u XDG_RUNTIME_DIR \
    -u DBUS_SESSION_BUS_ADDRESS -u PULSE_SERVER \
  unshare --user --map-root-user --net --mount --uts --pid --fork --kill-child \
  bash "$HERE/inside_namespace.sh" "$RUN" "$HERE"
RC=$?
set -e

mkdir -p "$OUT"
( cd "$RUN" && tar --exclude=./wineprefix -cf - . ) | ( cd "$OUT" && tar -xf - )
echo "run finished with status $RC; evidence in $OUT"
exit $RC
