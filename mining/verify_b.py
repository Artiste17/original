#!/usr/bin/env python3
"""Verify chain B captures from the bytes: the block files the release's own program wrote, and the
binding records taken beside them.

    python mining/verify_b.py CAPTURE [CAPTURE ...] [--prev BLK0001.DAT] [--json OUT]

A CAPTURE is a folder from mining/node/capture.sh (datadir/blk0001.dat, binding.json, runs/). With two
captures (one per node) the two chains are also compared.

Every rule is the one in the release's own source (release/v0.1.3/src/main.cpp):
  - block 0 is the 2009 block 0, 000000000019d6689c085ae165831e934ff763ae46a2a6c172b3f1b60a8ce26f;
  - every block's hash is at or below the target its nBits encodes, and that target is at or below the
    limit 0x1d00ffff;
  - every merkle root is rebuilt from the block's own transactions;
  - nBits: unchanged between retargets; at a height that is a multiple of 2016, recomputed from the time
    between blocks h-2016 and h-1 (the original off-by-one), clamped to a quarter and four times 14 days,
    and capped at the limit;
  - every block's time is later than the median of the 11 before it.
The program writes each block as 4 bytes f9beb4d9, a 4-byte size, then the block. A copy taken while it
runs can end in a partly written record; that tail is reported, not counted.
Exit 0 only if every check passes.
"""
import argparse
import glob
import hashlib
import json
import os
import shutil
import struct
import sys
import tempfile

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
MAGIC = bytes.fromhex('f9beb4d9')
GENESIS = '000000000019d6689c085ae165831e934ff763ae46a2a6c172b3f1b60a8ce26f'
LIMIT_BITS = 0x1d00ffff
INTERVAL = 2016
TIMESPAN = 14 * 24 * 60 * 60
BINARIES = ('bitcoin.exe', 'libeay32.dll', 'mingwm10.dll')


def dsha(b):
    return hashlib.sha256(hashlib.sha256(b).digest()).digest()


def target(bits):
    return (bits & 0xffffff) << (8 * ((bits >> 24) - 3))


def compact(t):
    """GetCompact() of src/bignum.h for a positive target."""
    size = (t.bit_length() + 7) // 8
    if size <= 3:
        word = t << (8 * (3 - size))
    else:
        word = t >> (8 * (size - 3))
    if word & 0x00800000:
        word >>= 8
        size += 1
    return (size << 24) | word


def varint(b, i):
    n = b[i]
    if n < 0xfd:
        return n, i + 1
    if n == 0xfd:
        return struct.unpack_from('<H', b, i + 1)[0], i + 3
    if n == 0xfe:
        return struct.unpack_from('<I', b, i + 1)[0], i + 5
    return struct.unpack_from('<Q', b, i + 1)[0], i + 9


def parse_block(raw):
    """Header fields and the transactions' bytes; raises if the block does not parse to its end."""
    h = raw[:80]
    ntx, i = varint(raw, 80)
    txs = []
    for _ in range(ntx):
        start = i
        i += 4
        nin, i = varint(raw, i)
        for _ in range(nin):
            i += 36
            sl, i = varint(raw, i)
            i += sl + 4
        nout, i = varint(raw, i)
        outs = []
        for _ in range(nout):
            val = struct.unpack_from('<q', raw, i)[0]
            i += 8
            sl, i = varint(raw, i)
            outs.append((val, raw[i:i + sl]))
            i += sl
        i += 4
        txs.append((raw[start:i], outs))
    if i != len(raw):
        raise ValueError('block does not end where its transactions do')
    return {
        'hash': dsha(h)[::-1].hex(), 'prev': h[4:36][::-1].hex(), 'root': h[36:68],
        'time': struct.unpack_from('<I', h, 68)[0], 'bits': struct.unpack_from('<I', h, 72)[0],
        'txs': txs, 'raw': raw,
    }


def merkle(txs):
    layer = [dsha(t) for t, _ in txs]
    while len(layer) > 1:
        if len(layer) % 2:
            layer.append(layer[-1])
        layer = [dsha(layer[k] + layer[k + 1]) for k in range(0, len(layer), 2)]
    return layer[0]


def read_blockfile(path):
    data = open(path, 'rb').read()
    blocks, i, tail, stray = [], 0, 0, 0
    while i < len(data):
        if data[i:i + 4] != MAGIC:
            j = data.find(MAGIC, i)
            stray += (j if j >= 0 else len(data)) - i
            if j < 0:
                break
            i = j
            continue
        if i + 8 > len(data):
            tail = len(data) - i
            break
        n = struct.unpack_from('<I', data, i + 4)[0]
        if i + 8 + n > len(data):
            tail = len(data) - i
            break
        blocks.append(data[i + 8:i + 8 + n])
        i += 8 + n
    return data, blocks, tail, stray


def active_chain(blocks):
    """Longest chain by accumulated work from the 2009 block 0; returns (chain, off_chain)."""
    by_hash = {b['hash']: b for b in blocks}
    kids = {}
    for b in blocks:
        kids.setdefault(b['prev'], []).append(b['hash'])
    if GENESIS not in by_hash:
        return [], list(blocks)
    work = {GENESIS: (1 << 256) // (target(by_hash[GENESIS]['bits']) + 1)}
    best, order = GENESIS, [GENESIS]
    while order:
        h = order.pop()
        for k in kids.get(h, []):
            work[k] = work[h] + (1 << 256) // (target(by_hash[k]['bits']) + 1)
            if work[k] > work[best]:
                best = k
            order.append(k)
    chain, h = [], best
    while True:
        chain.append(by_hash[h])
        if h == GENESIS:
            break
        h = by_hash[h]['prev']
    chain.reverse()
    on = {b['hash'] for b in chain}
    return chain, [b for b in blocks if b['hash'] not in on]


def expected_bits(chain, h):
    prev = chain[h - 1]
    if h % INTERVAL:
        return prev['bits']
    span = prev['time'] - chain[h - INTERVAL]['time']
    span = max(TIMESPAN // 4, min(TIMESPAN * 4, span))
    new = target(prev['bits']) * span // TIMESPAN
    return LIMIT_BITS if new > target(LIMIT_BITS) else compact(new)


def check_chain(blocks_raw):
    res, bad = {}, []
    parsed = []
    for raw in blocks_raw:
        try:
            parsed.append(parse_block(raw))
        except (ValueError, IndexError, struct.error) as e:
            bad.append('a record does not parse as a block: %s' % e)
    chain, off = active_chain(parsed)
    if not chain:
        bad.append('the 2009 block 0 is not in the file')
        return res, bad, chain
    for b in parsed:
        if target(b['bits']) > target(LIMIT_BITS):
            bad.append('block %s: nBits above the limit' % b['hash'][:16])
        if int(b['hash'], 16) > target(b['bits']):
            bad.append('block %s: hash above its target' % b['hash'][:16])
        if merkle(b['txs']) != b['root']:
            bad.append('block %s: merkle root does not rebuild' % b['hash'][:16])
    for h in range(1, len(chain)):
        if chain[h]['bits'] != expected_bits(chain, h):
            bad.append('height %d: nBits %08x, the rule gives %08x' % (h, chain[h]['bits'], expected_bits(chain, h)))
        past = sorted(c['time'] for c in chain[max(0, h - 11):h])
        if chain[h]['time'] <= past[len(past) // 2]:
            bad.append('height %d: time not after the median of the 11 before it' % h)
    res.update({
        'blocks_in_file': len(parsed), 'active_chain_blocks': len(chain), 'height': len(chain) - 1,
        'tip': chain[-1]['hash'], 'tip_time': chain[-1]['time'],
        'off_chain': [b['hash'] for b in off],
        'nbits_seen': sorted({'%08x' % b['bits'] for b in chain}),
    })
    return res, bad, chain


def load_json(path):
    with open(path, encoding='utf-8') as f:
        return json.load(f)


def check_binding(cap, pins):
    out, bad = {}, []
    path = os.path.join(cap, 'binding.json')
    if not os.path.exists(path):
        return {'binding': None}, ['no binding.json in %s' % cap]
    b = load_json(path)
    for name in BINARIES:
        if b['sha256'].get(name) != pins.get(name):
            bad.append('%s: %s differs from the manifest' % (cap, name))
    proc = b.get('process')
    out['binding'] = {'phase': b.get('phase'), 'captured_utc': b.get('captured_utc'), 'process': proc}
    starts = sorted(glob.glob(os.path.join(cap, 'runs', '*', 'binding-start.json')))
    if starts:
        s = load_json(starts[-1])
        same = bool(proc and s.get('process') and b.get('boot_id') == s.get('boot_id')
                    and proc['pid'] == s['process']['pid']
                    and proc['start_ticks'] == s['process']['start_ticks'])
        out['same_process_since_start'] = same
        if not proc:
            bad.append('%s: no bitcoin.exe process at capture time' % cap)
    return out, bad


def pins():
    out = {}
    with open(os.path.join(ROOT, 'evidence', 'manifest-v0.1.3.tsv'), encoding='utf-8') as f:
        for line in f:
            if line.strip() and not line.startswith('#'):
                p = line.rstrip('\n').split('\t')
                out[p[0]] = p[2]
    return out


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument('captures', nargs='+')
    ap.add_argument('--prev', help="a previous capture's blk0001.dat, to prove this one only appended")
    ap.add_argument('--json')
    a = ap.parse_args(argv)
    report, failures, chains = {}, [], {}
    pinned = pins()
    for cap in a.captures:
        blk = os.path.join(cap, 'datadir', 'blk0001.dat')
        data, raws, tail, stray = read_blockfile(blk)
        r, bad, chain = check_chain(raws)
        r['partial_tail_bytes'], r['stray_bytes'] = tail, stray
        if stray:
            bad.append('%d byte(s) outside any block record' % stray)
        if a.prev:
            prev = open(a.prev, 'rb').read()
            r['appended_only'] = data[:len(prev)] == prev
            if not r['appended_only']:
                bad.append('the previous block file is not a prefix of this one')
        b, bbad = check_binding(cap, pinned)
        r.update(b)
        report[cap] = r
        failures += ['%s: %s' % (cap, x) for x in bad + bbad]
        chains[cap] = [c['hash'] for c in chain]
    if len(a.captures) == 2:
        x, y = (chains[c] for c in a.captures)
        common = 0
        while common < min(len(x), len(y)) and x[common] == y[common]:
            common += 1
        report['comparison'] = {'common_prefix_blocks': common, 'heights': [len(x) - 1, len(y) - 1]}
        if common < min(len(x), len(y)) - 6:
            failures.append('the two nodes differ more than 6 blocks below the shorter tip')
    report['failures'] = failures
    text = json.dumps(report, indent=2)
    if a.json:
        destination = os.path.realpath(a.json)
        with tempfile.TemporaryDirectory(prefix='.verify-b-', dir=os.path.dirname(destination)) as work:
            staged = os.path.join(work, 'report.json')
            with open(staged, 'w', encoding='utf-8', newline='\n') as f:
                f.write(text + '\n')
            if os.path.isfile(destination):
                shutil.copymode(destination, staged)
            os.replace(staged, destination)
    print(text)
    print('\n%s' % ('ALL CHECKS PASS' if not failures else '%d FAILURE(S)' % len(failures)))
    return 0 if not failures else 1


if __name__ == '__main__':
    sys.exit(main())
