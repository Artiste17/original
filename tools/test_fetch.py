#!/usr/bin/env python3
"""Tests for the offline parts of fetch.py: capture-name parsing and grouping of record rows.

    python tools/test_fetch.py
"""
import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import fetch  # noqa: E402
import verify  # noqa: E402


class Names(unittest.TestCase):
    def test_mirror_layouts(self):
        for url in ('http://voxel.dl.sourceforge.net/project/bitcoin/Bitcoin/bitcoin-0.1.5.rar/bitcoin-0.1.5.rar',
                    'http://heanet.dl.sourceforge.net/sourceforge/bitcoin/bitcoin-0.1.5.rar',
                    'http://downloads.sourceforge.net/bitcoin/bitcoin-0.1.5.rar?use_mirror=voxel',
                    'http://sourceforge.net/projects/bitcoin/files/Bitcoin/bitcoin-0.1.5.rar/download',
                    'http://dl.sourceforge.net/sourceforge/bitcoin/bitcoin%2D0.1.5.rar'):
            self.assertEqual(fetch.rar_names_in(url), ['bitcoin-0.1.5.rar'], url)

    def test_control_query_string_is_not_a_name(self):
        self.assertEqual(fetch.rar_names_in('http://x/download.php?file=bitcoin-0.1.5.rar'), [])


class Groups(unittest.TestCase):
    def test_same_bytes_under_two_names_form_one_group(self):
        groups = fetch.group_rows(verify.read_record(verify.load_pins()))
        names = sorted(sorted(r['file'] for r in rows) for rows in groups.values())
        self.assertEqual(names, [['bitcoin-0.1.0.rar', 'bitcoin-0.1.3.rar'], ['bitcoin-0.1.2.rar'], ['bitcoin-0.1.5.rar']])

    def test_non_release_rows_are_left_out(self):
        groups = fetch.group_rows(verify.read_record(verify.load_pins()))
        self.assertNotIn('bitcoin.pdf', {r['file'] for rows in groups.values() for r in rows})


if __name__ == '__main__':
    unittest.main(verbosity=2)
