#!/usr/bin/env python3
"""Tests of mining/verify_b.py. Each check has a case that must pass and a control that must fail.

The passing cases use the real 2009 chain (artifacts/chain/blocks-2009.dat from replay/fetch_chain.py):
blocks the release's own program accepts, including Bitcoin's first difficulty change at height 32,256.
Without that file the chain tests are skipped and say so.

    python mining/test_verify_b.py
"""
import json
import os
import shutil
import struct
import sys
import tempfile
import unittest
from contextlib import contextmanager
from unittest import mock

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, HERE)
import verify_b as vb  # noqa: E402

CHAIN = os.path.join(ROOT, 'artifacts', 'chain', 'blocks-2009.dat')


def real_blocks(n=None):
    data, out, i = open(CHAIN, 'rb').read(), [], 0
    while i < len(data) and (n is None or len(out) < n):
        k, = struct.unpack_from('<I', data, i)
        out.append(data[i + 4:i + 4 + k])
        i += 4 + k
    return out


def blockfile(blocks):
    return b''.join(vb.MAGIC + struct.pack('<I', len(b)) + b for b in blocks)


class Capture:
    def __init__(self, blocks, extra=b''):
        self.dir = tempfile.mkdtemp()
        os.makedirs(os.path.join(self.dir, 'datadir'))
        with open(os.path.join(self.dir, 'datadir', 'blk0001.dat'), 'wb') as f:
            f.write(blockfile(blocks) + extra)
        pins = vb.pins()
        rec = {'phase': 'capture', 'captured_utc': 'x', 'sha256': {n: pins[n] for n in vb.BINARIES},
               'boot_id': 'b1', 'process': {'pid': 7, 'start_ticks': 1000, 'command_line': ['bitcoin.exe']}}
        with open(os.path.join(self.dir, 'binding.json'), 'w') as f:
            json.dump(rec, f)
        os.makedirs(os.path.join(self.dir, 'runs', 'r1'))
        with open(os.path.join(self.dir, 'runs', 'r1', 'binding-start.json'), 'w') as f:
            json.dump(dict(rec, phase='start'), f)

    def run(self, *extra):
        out = os.path.join(self.dir, 'report.json')
        rc = vb.main([self.dir, '--json', out] + list(extra))
        return rc, json.load(open(out))

    def close(self):
        shutil.rmtree(self.dir, ignore_errors=True)


class Units(unittest.TestCase):
    def test_compact_roundtrip(self):
        for bits in (0x1d00ffff, 0x1d00d86a, 0x1c7fff80, 0x1b0404cb):
            self.assertEqual(vb.compact(vb.target(bits)), bits)

    def test_retarget_rule_on_exact_spans(self):
        def chain(span):                       # only blocks h-2016 and h-1 enter the rule
            c = [{'time': 0, 'bits': vb.LIMIT_BITS} for _ in range(2017)]
            c[2015]['time'] = span
            return c
        self.assertEqual(vb.expected_bits(chain(vb.TIMESPAN), 2016), 0x1d00ffff)        # exactly 14 days: unchanged
        self.assertEqual(vb.expected_bits(chain(vb.TIMESPAN // 2), 2016), 0x1c7fff80)   # half: the target halves
        self.assertEqual(vb.expected_bits(chain(1), 2016), 0x1c3fffc0)                  # clamp: at most a quarter
        self.assertEqual(vb.expected_bits(chain(vb.TIMESPAN * 9), 2016), 0x1d00ffff)    # slow: capped at the limit
        self.assertEqual(vb.expected_bits(chain(vb.TIMESPAN), 2015), vb.LIMIT_BITS)     # not a retarget height

    def test_the_original_off_by_one(self):
        """Blocks every 600 s for 2,016 blocks span 2,015 intervals, a little under 14 days, so the rule
        makes the target slightly harder: 0xffff * 2015/2016 -> 0xffde."""
        c = [{'time': k * 600, 'bits': vb.LIMIT_BITS} for k in range(2017)]
        self.assertEqual(vb.expected_bits(c, 2016), 0x1d00ffde)


class Reports(unittest.TestCase):
    def test_partial_json_write_preserves_the_previous_report(self):
        capture = Capture([])
        self.addCleanup(capture.close)
        report = os.path.join(capture.dir, 'report.json')
        previous = '{"previous": true}\n'
        with open(report, 'w', encoding='utf-8', newline='\n') as f:
            f.write(previous)

        existing_files = os.listdir(capture.dir)

        @contextmanager
        def partial_write(path, **kwargs):
            with open(path, 'w', **kwargs) as stream:
                def write_prefix(text):
                    stream.write(text[:8])
                    raise OSError('simulated report write failure')

                yield mock.Mock(write=write_prefix)

        def open_with_write_error(path, mode='r', **kwargs):
            if mode == 'w':
                return partial_write(path, **kwargs)
            return open(path, mode, **kwargs)

        with mock.patch.object(vb, 'open', open_with_write_error, create=True):
            with self.assertRaisesRegex(OSError, 'simulated report write failure'):
                vb.main([capture.dir, '--json', report])

        with open(report, encoding='utf-8') as f:
            self.assertEqual(f.read(), previous)
        self.assertCountEqual(os.listdir(capture.dir), existing_files)

        self.assertEqual(vb.main([capture.dir, '--json', report]), 1)
        with open(report, encoding='utf-8') as f:
            self.assertTrue(json.load(f)['failures'])


@unittest.skipUnless(os.path.exists(CHAIN), 'artifacts/chain/blocks-2009.dat not fetched')
class RealChain(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.blocks = real_blocks()

    def test_the_whole_2009_chain_passes_including_the_first_retarget(self):
        c = Capture(self.blocks)
        try:
            rc, r = c.run()
            rep = r[c.dir]
            self.assertEqual(rc, 0, r['failures'])
            self.assertEqual(rep['height'], len(self.blocks) - 1)
            self.assertIn('1d00d86a', rep['nbits_seen'])                       # height 32,256
            self.assertTrue(rep['same_process_since_start'])
        finally:
            c.close()

    def test_control_a_changed_transaction_fails_the_merkle_check(self):
        bad = list(self.blocks[:20])
        raw = bytearray(bad[9])
        raw[-10] ^= 1                                                          # inside the coinbase output
        bad[9] = bytes(raw)
        c = Capture(bad)
        try:
            rc, r = c.run()
            self.assertEqual(rc, 1)
            self.assertTrue(any('merkle' in f for f in r['failures']))
        finally:
            c.close()

    def test_control_a_changed_nonce_fails_proof_of_work_and_breaks_the_chain(self):
        bad = list(self.blocks[:20])
        raw = bytearray(bad[9])
        raw[79] ^= 1
        bad[9] = bytes(raw)
        c = Capture(bad)
        try:
            rc, r = c.run()
            self.assertEqual(rc, 1)
            self.assertTrue(any('above its target' in f for f in r['failures']))
            self.assertEqual(r[c.dir]['height'], 9)                         # the changed block still links to 8
            self.assertEqual(len(r[c.dir]['off_chain']), 10)                 # 10-19 now point at a hash that is gone
        finally:
            c.close()

    def test_control_a_wrong_nbits_after_block_0_fails(self):
        bad = list(self.blocks[:3])
        raw = bytearray(bad[2])
        raw[72:76] = struct.pack('<I', 0x1c7fff80)                             # easier is impossible; harder breaks PoW too
        bad[2] = bytes(raw)
        c = Capture(bad)
        try:
            rc, r = c.run()
            self.assertEqual(rc, 1)
        finally:
            c.close()

    def test_a_partly_written_last_record_is_reported_not_counted(self):
        c = Capture(self.blocks[:10], extra=vb.MAGIC + struct.pack('<I', 215) + b'\x01' * 40)
        try:
            rc, r = c.run()
            self.assertEqual(rc, 0, r['failures'])
            self.assertEqual(r[c.dir]['partial_tail_bytes'], 48)
            self.assertEqual(r[c.dir]['height'], 9)
        finally:
            c.close()

    def test_append_only_against_a_previous_capture(self):
        prev = Capture(self.blocks[:10])
        cur = Capture(self.blocks[:15])
        other = Capture(self.blocks[:1] + self.blocks[2:3])                    # does not start with prev
        try:
            pf = os.path.join(prev.dir, 'datadir', 'blk0001.dat')
            rc, r = cur.run('--prev', pf)
            self.assertEqual(rc, 0, r['failures'])
            self.assertTrue(r[cur.dir]['appended_only'])
            rc, r = other.run('--prev', pf)
            self.assertEqual(rc, 1)
        finally:
            for c in (prev, cur, other):
                c.close()

    def test_two_nodes_on_one_chain_and_a_control_that_is_not(self):
        a, b = Capture(self.blocks[:30]), Capture(self.blocks[:28])
        try:
            out = os.path.join(a.dir, 'cmp.json')
            self.assertEqual(vb.main([a.dir, b.dir, '--json', out]), 0)
            self.assertEqual(json.load(open(out))['comparison']['common_prefix_blocks'], 28)
        finally:
            a.close(); b.close()

    def test_control_a_binary_that_is_not_the_release_fails(self):
        c = Capture(self.blocks[:5])
        try:
            p = os.path.join(c.dir, 'binding.json')
            rec = json.load(open(p))
            rec['sha256']['bitcoin.exe'] = '0' * 64
            json.dump(rec, open(p, 'w'))
            rc, r = c.run()
            self.assertEqual(rc, 1)
            self.assertTrue(any('bitcoin.exe' in f for f in r['failures']))
        finally:
            c.close()

    def test_a_restarted_process_is_reported(self):
        c = Capture(self.blocks[:5])
        try:
            p = os.path.join(c.dir, 'binding.json')
            rec = json.load(open(p))
            rec['process']['start_ticks'] = 2000                             # same pid, another process
            json.dump(rec, open(p, 'w'))
            rc, r = c.run()
            self.assertFalse(r[c.dir]['same_process_since_start'])
        finally:
            c.close()


if __name__ == '__main__':
    unittest.main(verbosity=1)
