#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""test_diag_switch_frontier.py -- hand-computed switch metric tests."""
from __future__ import annotations

import json
import os
import sys
import tempfile
import unittest

import numpy as np

HERE = os.path.dirname(os.path.abspath(__file__))
if HERE not in sys.path:
    sys.path.insert(0, HERE)

import diag_switch_frontier as dsf  # noqa: E402


def _legal_all():
    return np.ones((4, 10), dtype=bool)


class SwitchMetricsTest(unittest.TestCase):
    def test_hand_computed_recall_precision(self):
        logits = np.full((4, 10), -5.0, dtype=np.float64)
        # slot0: actual move (not switch); switch4 wins -> FP
        logits[0, 0] = 0.0
        logits[0, 4] = 2.0
        # slot1: actual switch; switch4 wins -> TP
        logits[1, 0] = 0.0
        logits[1, 4] = 2.0
        # slot2: actual switch; switch4 wins over move1 -> TP
        logits[2, 1] = 0.5
        logits[2, 4] = 3.0
        # slot3: actual move; move0 wins -> TN
        logits[3, 0] = 1.0
        logits[3, 4] = -1.0
        is_sw = np.array([False, True, True, False])
        out = dsf.switch_metrics(logits, _legal_all(), is_sw)
        self.assertEqual((out["tp"], out["fp"], out["fn"]), (2, 1, 0))
        self.assertAlmostEqual(out["recall"], 1.0)
        self.assertAlmostEqual(out["precision"], 2.0 / 3.0)
        self.assertEqual(out["actual_n"], 2)
        self.assertEqual(out["pred_n"], 3)

    def test_auc_hand_computed(self):
        self.assertAlmostEqual(
            dsf._auc([0.9, 0.8, 0.2, 0.1], [1, 0, 1, 0]), 0.75)
        # all tied scores -> 0.5
        self.assertAlmostEqual(
            dsf._auc([0.5, 0.5, 0.5, 0.5], [1, 0, 1, 0]), 0.5)
        # single class -> undefined
        self.assertIsNone(dsf._auc([0.1, 0.2], [1, 1]))

    def test_recall_at_p45_needs_negative_bias(self):
        # 10 slots: 1 strong switch, 3 weak false switches, 6 clear moves
        logits = np.full((10, 10), -5.0, dtype=np.float64)
        is_sw = np.zeros(10, dtype=bool)
        # strong TP: switch margin +2.0
        logits[0, 0] = 0.0
        logits[0, 4] = 2.0
        is_sw[0] = True
        # weak FP: switch margin +0.15 -> killed at bias -0.2
        for i in (1, 2, 3):
            logits[i, 0] = 0.0
            logits[i, 4] = 0.15
        for i in range(4, 10):
            logits[i, 0] = 1.0
            logits[i, 4] = -2.0
        out = dsf.switch_metrics(logits, np.ones((10, 10), dtype=bool), is_sw)
        # bias 0: 1 TP + 3 FP -> precision .25 (< .45)
        self.assertAlmostEqual(out["recall"], 1.0)
        self.assertAlmostEqual(out["precision"], 0.25)
        # at bias -0.2: only the strong TP remains -> precision 1.0
        # (ties in recall/precision prefer the bias closest to 0)
        self.assertTrue(out["recall_at_p45_found"])
        self.assertAlmostEqual(out["recall_at_p45"], 1.0)
        self.assertAlmostEqual(out["recall_at_p45_bias"], -0.2)
        self.assertAlmostEqual(out["recall_at_p45_precision"], 1.0)
        # verify the sweep point itself
        pt = [p for p in out["sweep"] if abs(p["bias"] - (-0.2)) < 1e-9][0]
        self.assertEqual((pt["tp"], pt["fp"], pt["fn"]), (1, 0, 0))
        # bias +0.2 keeps the weak FPs: precision .25 -> not eligible
        pt_bad = [p for p in out["sweep"] if abs(p["bias"] - 0.2) < 1e-9][0]
        self.assertEqual((pt_bad["tp"], pt_bad["fp"], pt_bad["fn"]), (1, 3, 0))

    def test_recall_at_p45_not_found_and_no_nan(self):
        # no actual switches and no switch predictions -> undefined metrics
        logits = np.full((3, 10), -5.0, dtype=np.float64)
        logits[:, 0] = 1.0
        out = dsf.switch_metrics(logits, np.ones((3, 10), dtype=bool),
                                 np.zeros(3, dtype=bool))
        self.assertIsNone(out["recall"])
        self.assertIsNone(out["precision"])
        self.assertFalse(out["recall_at_p45_found"])
        self.assertEqual(out["recall_at_p45"], 0.0)
        cleaned = dsf._json_clean(out)
        json.dumps(cleaned, allow_nan=False)  # must not raise

    def test_slot_filtering_excludes_no_legal_switch(self):
        # 1 row x 2 slots; slot0 has legal move only and action=move;
        # slot1 has a legal switch and action=switch -> only slot1 kept.
        n = 1
        arrays = {
            "action_kind": np.array([[1, 2]], dtype=np.uint8),
            "action_move_slot": np.array([[0, 255]], dtype=np.uint8),
            "action_switch_idx": np.array([[255, 2]], dtype=np.uint8),
            "legal_move_mask": np.array([[0b0001, 0b0001]], dtype=np.uint8),
            "legal_switch_mask": np.array([[0b0000, 0b0100]], dtype=np.uint8),
            "turn": np.array([2], dtype=np.uint16),
            "replay_idx": np.array([7], dtype=np.int32),
        }
        action = np.zeros((n, 2, 10), dtype=np.float64)
        action[0, 1, 6] = 5.0
        ms = dsf.metric_slots(arrays, np.array([0]), action)
        self.assertEqual(ms["is_sw"].tolist(), [True])
        self.assertEqual(ms["logits"].shape, (1, 10))
        self.assertEqual(int(ms["turn"][0]), 2)
        self.assertEqual(int(ms["replay_idx"][0]), 7)
        # action_kind == 0 slots are excluded too
        arrays2 = dict(arrays)
        arrays2["action_kind"] = np.array([[0, 2]], dtype=np.uint8)
        ms2 = dsf.metric_slots(arrays2, np.array([0]), action)
        self.assertEqual(ms2["is_sw"].tolist(), [True])
        arrays3 = dict(arrays)
        arrays3["action_kind"] = np.array([[0, 0]], dtype=np.uint8)
        ms3 = dsf.metric_slots(arrays3, np.array([0]), action)
        self.assertEqual(ms3["is_sw"].size, 0)


class PoolingTest(unittest.TestCase):
    def test_pool_two_npz_offsets_replay_idx(self):
        def make(ids_local, rid):
            n = len(ids_local)
            z = {
                "ids": np.zeros((n, 234), dtype=np.int32),
                "floats": np.zeros((n, 336), dtype=np.float32),
                "is_ots": np.ones(n, dtype=np.uint8),
                "move_damage": np.zeros((n, 2, 4, 2, 5), dtype=np.float32),
                "action_kind": np.ones((n, 2), dtype=np.uint8),
                "action_move_slot": np.zeros((n, 2), dtype=np.uint8),
                "action_switch_idx": np.full((n, 2), 255, dtype=np.uint8),
                "legal_move_mask": np.ones((n, 2), dtype=np.uint8),
                "legal_switch_mask": np.zeros((n, 2), dtype=np.uint8),
                "turn": np.ones(n, dtype=np.uint16),
                "replay_idx": np.asarray(ids_local, dtype=np.int32),
                "replay_ids": np.asarray(rid),
                "meta_json": np.asarray("{}"),
            }
            return z

        with tempfile.TemporaryDirectory() as td:
            pa = os.path.join(td, "a.npz")
            pb = os.path.join(td, "b.npz")
            np.savez(pa, **make([0, 1, 1], ["rA0", "rA1"]))
            np.savez(pb, **make([0, 0], ["rB0"]))
            g = dsf._load_npz_group([pa, pb])
            self.assertEqual(g["replay_idx"].tolist(), [0, 1, 1, 2, 2])
            self.assertEqual(g["replay_ids"].tolist(), ["rA0", "rA1", "rB0"])
            self.assertEqual(g["ids"].shape, (5, 234))
            self.assertEqual(g["turn"].shape, (5,))

    def test_missing_required_key_raises(self):
        with tempfile.TemporaryDirectory() as td:
            pa = os.path.join(td, "bad.npz")
            np.savez(pa, ids=np.zeros((1, 234), dtype=np.int32))
            with self.assertRaises(ValueError):
                dsf._load_npz_group([pa])


if __name__ == "__main__":
    unittest.main(verbosity=2)
