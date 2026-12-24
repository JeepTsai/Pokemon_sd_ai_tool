#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""test_selfplay_tools.py -- torch-free selfplay utility tests."""
from __future__ import annotations

import json
import os
import sys
import unittest

import numpy as np

HERE = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.abspath(os.path.join(HERE, os.pardir, os.pardir))
for _p in (HERE, REPO, os.path.join(REPO, "deploy", "showdown"),
           os.path.join(REPO, "deploy", "inference")):
    if _p not in sys.path:
        sys.path.insert(0, _p)

from selfplay_utils import explicit_target_candidates, preview_order  # noqa: E402
from build_awr_dataset import _value_output_index  # noqa: E402


class _Mon:
    def __init__(self, hp=100):
        self.hp = hp


class _State:
    def __init__(self, hp=None):
        self.active_slots = [[0, 1], [0, 1]]
        h = hp or [[100, 100], [100, 100]]
        self.mons = [[_Mon(h[0][0]), _Mon(h[0][1])],
                     [_Mon(h[1][0]), _Mon(h[1][1])]]


class SelfplayUtilsTest(unittest.TestCase):
    def test_explicit_target_candidates_legality(self):
        st = _State()
        self.assertEqual(explicit_target_candidates(
            st, 0, 0, "adjacentally"), [(1, 0, 1)])
        self.assertEqual(explicit_target_candidates(
            st, 0, 1, "adjacentally"), [(0, 0, 0)])
        self.assertEqual(explicit_target_candidates(
            st, 0, 0, "adjacentallyorself"), [(0, 0, 0), (1, 0, 1)])
        self.assertEqual(explicit_target_candidates(
            st, 0, 0, "adjacentfoe"), [(2, 1, 0), (3, 1, 1)])
        self.assertEqual(explicit_target_candidates(
            st, 0, 0, "normal").__len__(), 3)
        self.assertNotIn((0, 0, 0), explicit_target_candidates(
            st, 0, 0, "normal"))
        self.assertIn((0, 0, 0), explicit_target_candidates(
            st, 0, 1, "normal"))
        # Fainted target skipped; ally_only empties when partner fainted.
        dead_partner = _State(hp=[[100, 0], [100, 100]])
        self.assertEqual(explicit_target_candidates(
            dead_partner, 0, 0, "adjacentally"), [])
        self.assertEqual(explicit_target_candidates(
            dead_partner, 0, 0, "adjacentfoe"), [(2, 1, 0), (3, 1, 1)])
        self.assertEqual(explicit_target_candidates(
            st, 0, 0, "alladjacent"), [])

    def test_preview_order_shapes(self):
        with open(os.path.join(REPO, "data", "static",
                               "meta_teams_ots.json"), encoding="utf-8") as fp:
            teams = json.load(fp)["teams"]
        import team as team_lib
        names = team_lib.StaticNames()
        rng = np.random.RandomState(0)
        for strategy in ("heur", "random", "fixed"):
            o = preview_order(teams[0], teams[1], strategy, names, rng, True)
            self.assertEqual(len(o), 4)
            self.assertEqual(len(set(o)), 4)
            self.assertTrue(all(0 <= int(x) < 6 for x in o))
        self.assertEqual(preview_order(teams[0], teams[1], "fixed",
                                       names, rng, False), [0, 1, 2, 3])
        with self.assertRaises(ValueError):
            preview_order(teams[0], teams[1], "bad", names, rng, True)

    def test_value_output_index_by_name(self):
        self.assertEqual(_value_output_index(
            ["action", "target", "mega", "tera", "value", "foe_move"]), 4)
        self.assertEqual(_value_output_index(
            ["value", "action", "target", "mega", "tera"]), 0)
        self.assertEqual(_value_output_index(
            ["a", "b", "c", "d", "old_index"]), 4)
        with self.assertRaises(ValueError):
            _value_output_index(["action", "target"])


if __name__ == "__main__":
    unittest.main(verbosity=2)
