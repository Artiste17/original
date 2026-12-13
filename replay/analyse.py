#!/usr/bin/env python3
"""Read what the original program stored and logged during a replay, and compare it with the real chain.

The decisive evidence is the program's own block file, datadir/blk0001.dat. v0.1.3 appends each block
it accepts as: message start f9beb4d9, 4-byte size, the block (src/main.h, CBlock::WriteToDisk). If that
file holds exactly the real blocks of heights 0..N, each once, the program accepted every one of them.
debug.log is read too: every 'new best' line must name the real block at its height (it shows only 14 hex digits,
about 24 bits beyond the leading zeros, so the block file is the decisive check). A 'yes' also requires that the run
was the one described: the released binaries, the checked blocks, a verified isolation, and a complete feed.

    python replay/analyse.py OUT_FOLDER --blocks artifacts/chain/blocks-2009.dat \
        --manifest evidence/manifest-v0.1.3.tsv --chain replay/CHAIN.json --write replay/RESULT.json
"""
import argparse
import hashlib
import json
import os
import re
import struct
import sys

MAGIC = bytes.fromhex('f9beb4d9')
BEST = re.compile(rb'AddToBlockIndex: new best=([0-9a-f]{14})\s+height=(\d+)')


def dsha(b):
    return hashlib.sha256(hashlib.sha256(b).digest()).digest()


def load_json(path):
    with open(path, encoding='utf-8') as f:
        return json.load(f)


def load_text(path):
    with open(path, encoding='utf-8') as f:
        return f.read()


def sha256_file(path):
    h = hashlib.sha256()
    with open(path, 'rb') as f:
        for chunk in iter(lambda: f.read(1 << 20), b''):
            h.update(chunk)
    return h.hexdigest()


def real_blocks(path):
    out, i = [], 0
    with open(path, 'rb') as f:
        data = f.read()
    while i < len(data):
        n, = struct.unpack_from('<I', data, i)
        out.append(data[i + 4:i + 4 + n])
        i += 4 + n
    return out


def client_blocks(path):
    """Records of the program's blk0001.dat, in file order. Zero padding at the end is allowed."""
    out, i = [], 0
    with open(path, 'rb') as f:
        data = f.read()
    while i < len(data):
        if data[i:i + 4] != MAGIC:
            if data[i:].strip(b'\x00') == b'':
                break
            raise ValueError('blk0001.dat: no record start at offset %d' % i)
        n, = struct.unpack_from('<I', data, i + 4)
        out.append(data[i + 8:i + 8 + n])
        i += 8 + n
    return out


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument('out')
    ap.add_argument('--blocks', required=True)
    ap.add_argument('--manifest', required=True, help='evidence/manifest-<version>.tsv: the released binaries')
    ap.add_argument('--chain', required=True, help='replay/CHAIN.json: the blocks file that was fetched and checked')
    ap.add_argument('--write')
    a = ap.parse_args()

    real = real_blocks(a.blocks)
    real_hash = [dsha(b[:80]) for b in real]
    height_of = {h: i for i, h in enumerate(real_hash)}
    stored = client_blocks(os.path.join(a.out, 'datadir', 'blk0001.dat'))

    heights, foreign, altered = [], 0, 0
    for b in stored:
        h = dsha(b[:80])
        if h not in height_of:
            foreign += 1
            continue
        heights.append(height_of[h])
        if b != real[height_of[h]]:
            altered += 1
    every_once = sorted(heights) == list(range(len(real)))

    with open(os.path.join(a.out, 'debug.log'), 'rb') as f:
        log = f.read()
    best_lines = [(m.group(1).decode(), int(m.group(2))) for m in BEST.finditer(log)]
    best_bad = [(p, h) for p, h in best_lines if h >= len(real) or not real_hash[h][::-1].hex().startswith(p)]
    best_heights = sorted({h for _, h in best_lines})
    # The program logs block 0 as its first 'new best' when it builds its index; heights 1..N must all follow.
    every_height = set(range(1, len(real))) <= set(best_heights) <= set(range(0, len(real)))
    status = load_json(os.path.join(a.out, 'feeder-status.json')) \
        if os.path.isfile(os.path.join(a.out, 'feeder-status.json')) else {}
    env = load_text(os.path.join(a.out, 'environment.txt')) \
        if os.path.isfile(os.path.join(a.out, 'environment.txt')) else ''
    iso = load_text(os.path.join(a.out, 'isolation.txt')) \
        if os.path.isfile(os.path.join(a.out, 'isolation.txt')) else ''

    inputs = {}
    if os.path.isfile(os.path.join(a.out, 'inputs.sha256')):
        for line in load_text(os.path.join(a.out, 'inputs.sha256')).splitlines():
            digest, name = line.split()
            inputs[name.lstrip('*')] = digest

    # The run itself must be the run described: released binaries, the checked blocks, isolation, a complete feed.
    pinned = {}
    for line in load_text(a.manifest).splitlines():
        if not line.startswith('#'):
            path, _, digest = line.split('\t')[:3]
            pinned[path] = digest
    chain = load_json(a.chain)
    run_checks = {
        'binaries_are_the_released_ones': all(inputs.get(n) == pinned.get(n) for n in ('bitcoin.exe', 'libeay32.dll', 'mingwm10.dll')),
        'blocks_given_are_the_checked_ones': inputs.get('blocks-2009.dat') == chain['blocks_file_sha256'] == sha256_file(a.blocks),
        'isolation_verified_before_the_program_started': '== verdict: isolated' in iso and 'REACHABLE' not in iso,
        'feeder_reported_complete': status.get('result') == 'complete',
    }
    content_checks = {
        'real_blocks_each_stored_once': every_once,
        'no_foreign_or_altered_record': not foreign and not altered,
        'log_names_only_real_blocks': not best_bad,
        'log_reaches_every_height': every_height,
    }

    result = {
        'question': 'does the original v0.1.3 program, unmodified, accept the real blocks of 2009?',
        'answer': 'yes' if all(run_checks.values()) and all(content_checks.values()) else 'no',
        'run_checks': run_checks,
        'content_checks': content_checks,
        'blocks_offered': len(real),
        'last_height': len(real) - 1,
        'last_hash': real_hash[-1][::-1].hex(),
        'program_block_file': {
            'records': len(stored),
            'real_blocks_each_stored_once': every_once,
            'records_not_in_the_real_chain': foreign,
            'records_differing_from_the_real_block': altered,
            'sha256': sha256_file(os.path.join(a.out, 'datadir', 'blk0001.dat')),
        },
        'program_debug_log': {
            'new_best_lines': len(best_lines),
            'heights_reached_as_best': '%d..%d' % (best_heights[0], best_heights[-1]) if best_heights else 'none',
            'every_height_1_to_last_reached': every_height,
            'lines_naming_a_block_that_is_not_the_real_one': len(best_bad),
            'error_lines_of_any_kind': len(re.findall(rb'ERROR|FAILED', log)),
            'distinct_error_lines': sorted({ln.strip().decode('latin-1')[:120] for ln in log.splitlines()
                                            if b'ERROR' in ln or b'FAILED' in ln})[:40],
            'sha256': hashlib.sha256(log).hexdigest(),
        },
        'inputs_sha256': inputs,
        'feeder': status,
        'isolation': [ln for ln in iso.splitlines() if ln.strip()],
        'environment': [ln for ln in env.splitlines() if ln.strip()],
    }
    text = json.dumps(result, indent=1)
    print(text)
    if a.write:
        with open(a.write, 'w', encoding='utf-8', newline='\n') as w:
            w.write(text + '\n')
    return 0 if result['answer'] == 'yes' else 1


if __name__ == '__main__':
    sys.exit(main())
