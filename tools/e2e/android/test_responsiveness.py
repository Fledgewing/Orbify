#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
"""Responsiveness assertions reject stalled, stale and idle-polling runs."""
import unittest
from responsiveness import assert_budget, combine, SCENARIOS

class ResponsivenessTest(unittest.TestCase):
    def row(self, **changes):
        return {**dict(operation="all", elapsed_ms=100, max_stall_ms=20, reads=3,
                    sqlite_reads=0, store_reads=0, lookups=0, probes=0,store_file_reads=0,patches=0), **changes}

    def test_opening_budget_and_main_loop_are_independent(self):
        assert_budget(self.row())
        for key, value in (("elapsed_ms", 500), ("max_stall_ms", 100.1),
                           ("sqlite_reads", 1), ("store_reads", 1), ("lookups", 1), ("probes", 1)):
            row=self.row();row[key]=value
            with self.subTest(key=key),self.assertRaises(AssertionError): assert_budget(row)

    def test_idle_cannot_pass_with_background_library_polling(self):
        row=self.row();row.update(operation="idle",elapsed_ms=5000,reads=0)
        assert_budget(row)
        for key in ("reads","store_file_reads","patches"):
            bad=dict(row);bad[key]=1
            with self.subTest(key=key),self.assertRaisesRegex(AssertionError,"idle screen"): assert_budget(bad)

    def test_refresh_has_a_stall_budget_without_an_opening_time_budget(self):
        row=self.row();row.update(operation="refresh",elapsed_ms=150000,reads=1000)
        assert_budget(row)
        row["max_stall_ms"]=111.5  # worst good refresh, run 48766340076
        assert_budget(row)
        row["max_stall_ms"]=73*2  # a refresh twice as slow as base stalls twice as long
        with self.assertRaisesRegex(AssertionError,"main-loop stall"): assert_budget(row)

    def test_open_is_the_median_of_cold_samples(self):
        rows=[self.row(elapsed_ms=ms,max_stall_ms=st) for ms,st in ((339.7,30),(165.1,50),(254.1,20))]
        row=combine(rows)
        self.assertEqual(254.1,row["elapsed_ms"])
        self.assertEqual(50,row["max_stall_ms"])
        self.assertEqual([339.7,165.1,254.1],row["samples_ms"])
        rows[0]["sqlite_reads"]=1
        self.assertEqual(1,combine(rows)["sqlite_reads"])

    def test_every_good_open_passes_and_twice_as_slow_fails(self):
        # Base is the worst good median of 3 cold opens: ui-authors 263.6 ms,
        # run 48766335939; every other good median is below it.
        for good in (130.7, 161.0, 207.7, 254.1, 263.6):
            assert_budget(self.row(elapsed_ms=good))
        with self.assertRaisesRegex(AssertionError,"open"):
            assert_budget(self.row(elapsed_ms=263.6*2))

    def test_missing_projection_cannot_pass_a_fast_placeholder(self):
        row=self.row();row["error"]="projection did not become ready"
        with self.assertRaisesRegex(AssertionError,"projection"): assert_budget(row)

    def test_every_fixed_path_is_release_tagged(self):
        self.assertEqual({"ui-home","ui-all","ui-authors","ui-series","ui-collections",
                          "ui-search","ui-details","ui-idle"},set(SCENARIOS))
        self.assertTrue(all(tags=={"release"} for tags in SCENARIOS.values()))

if __name__=="__main__": unittest.main()
