#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""test_diag_model_errors.py -- rating bucket/mode-split tests."""
from __future__ import annotations

import os
import sys
import unittest

import numpy as np

HERE = os.path.dirname(os.path.abspath(__file__))
if HERE not in sys.path:
    sys.path.insert(0, HERE)

import diag_model_errors as dme  # noqa: E402


class RatingSplitTest(unittest.TestCase):
    def test_buckets_separate_1200_1300_1330_1500(self):
        self.assertEqual(dme._bucket(0), "unknown")
        self.assertEqual(dme._bucket(1100), "<1200")
        self.assertEqual(dme._bucket(1200), "1200-1299")
        self.assertEqual(dme._bucket(1299), "1200-1299")
        self.assertEqual(dme._bucket(1300), "1300-1329")
        self.assertEqual(dme._bucket(1329), "1300-1329")
        self.assertEqual(dme._bucket(1330), "1330-1499")
        self.assertEqual(dme._bucket(1499), "1330-1499")
        self.assertEqual(dme._bucket(1500), "1500-1599")
        self.assertEqual(dme._bucket(1700), ">=1700")

    def test_mode_specific_thresholds(self):
        is_ots = np.array([1, 1, 1, 1, 0, 0, 0], dtype=np.int64)
        ratings = np.array([1199.0, 1200.0, 1329.0, 1330.0, 1400.0, 1500.0, 0.0],
                           dtype=np.float32)
        sel, mo, mc = dme._select_by_rating(is_ots, ratings)
        self.assertEqual((mo, mc), (1200.0, 1500.0))
        self.assertEqual(sel.tolist(), [False, True, True, True, False, True, False])
        # OTS top500 threshold 1330 can be requested explicitly
        sel_t, mo2, mc2 = dme._select_by_rating(
            is_ots, ratings, min_rating_ots=1330.0, min_rating_cts=1500.0)
        self.assertEqual((mo2, mc2), (1330.0, 1500.0))
        self.assertEqual(sel_t.tolist(), [False, False, False, True, False, True, False])
        # explicit global override (e.g. 0 for low-rating diagnostic)
        sel0, mo0, mc0 = dme._select_by_rating(is_ots, ratings, min_rating=0.0)
        self.assertEqual((mo0, mc0), (0.0, 0.0))
        self.assertTrue(sel0.all())


if __name__ == "__main__":
    unittest.main(verbosity=2)
