#!/usr/bin/env python3
"""Write a binding record: which program file is running on this node, as which process, right now.

    python3 binding.py NODE_DIR PHASE OUT.json

It reads only the operating system's own records (/proc) and the files on disk, at the moment it runs.
Each record is written fresh when it is taken, not copied from an earlier one. If no bitcoin.exe process
is running, the record says so (process: null) rather than being skipped.

What it identifies a process by: its pid, its start time in clock ticks since boot (field 22 of
/proc/PID/stat), and the boot id. A pid alone can be reused. A start time in UTC is derived from the
boot time, which moves whenever the system clock is adjusted -- on the first rehearsal the same process
read 5 seconds apart at start and at stop -- so it is recorded for reading, not compared.
"""
import datetime
import hashlib
import json
import os
import socket
import subprocess
import sys

FILES = ('bitcoin.exe', 'libeay32.dll', 'mingwm10.dll')


def sha256(path):
    h = hashlib.sha256()
    with open(path, 'rb') as f:
        for chunk in iter(lambda: f.read(1 << 20), b''):
            h.update(chunk)
    return h.hexdigest()


def boot_time():
    with open('/proc/stat') as f:
        for line in f:
            if line.startswith('btime '):
                return int(line.split()[1])
    raise RuntimeError('no btime in /proc/stat')


def processes():
    """Every process whose command line names bitcoin.exe (Wine runs it under its preloader)."""
    hz = os.sysconf('SC_CLK_TCK')
    bt = boot_time()
    found = []
    for pid in filter(str.isdigit, os.listdir('/proc')):
        try:
            with open('/proc/%s/cmdline' % pid, 'rb') as f:
                argv = [a.decode('utf-8', 'replace') for a in f.read().split(b'\0') if a]
            with open('/proc/%s/stat' % pid) as f:
                stat = f.read()
        except OSError:
            continue
        if not argv or not any(a.lower().endswith('bitcoin.exe') for a in argv[:2]):
            continue
        fields = stat[stat.rindex(')') + 2:].split()
        ticks = int(fields[19])                     # field 22 of /proc/PID/stat: clock ticks since boot
        start = bt + ticks / hz
        found.append({
            'pid': int(pid),
            'start_ticks': ticks,
            'start_utc_approx': datetime.datetime.fromtimestamp(start, datetime.timezone.utc)
                                .strftime('%Y-%m-%dT%H:%M:%SZ'),
            'command_line': argv,
        })
    return found


def main():
    node, phase, out = sys.argv[1], sys.argv[2], sys.argv[3]
    procs = processes()
    try:
        wine = subprocess.run(['wine', '--version'], capture_output=True, text=True, timeout=30).stdout.strip()
    except (OSError, subprocess.SubprocessError):
        wine = None
    rec = {
        'phase': phase,
        'captured_utc': datetime.datetime.now(datetime.timezone.utc).strftime('%Y-%m-%dT%H:%M:%S.%f')[:-4] + 'Z',
        'hostname': socket.gethostname(),
        'boot_id': open('/proc/sys/kernel/random/boot_id').read().strip(),
        'node_dir': os.path.abspath(node),
        'sha256': {name: sha256(os.path.join(node, name)) for name in FILES},
        'wine': wine,
        'process': procs[0] if len(procs) == 1 else None,
        'processes_found': len(procs),
    }
    if len(procs) > 1:
        rec['all_processes'] = procs
    with open(out, 'x') as f:                    # 'x': an existing record is not overwritten
        json.dump(rec, f, indent=2)
        f.write('\n')
    print(json.dumps({k: rec[k] for k in ('phase', 'captured_utc', 'processes_found')}))


if __name__ == '__main__':
    main()
