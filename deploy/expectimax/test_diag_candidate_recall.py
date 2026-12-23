#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""test_diag_candidate_recall.py -- tests for diag_candidate_recall.py."""
from __future__ import annotations

import json
import os
import sys
import tempfile
import unittest

import numpy as np

HERE = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.abspath(os.path.join(HERE, os.pardir, os.pardir))
for _p in (HERE, REPO, os.path.join(REPO, "deploy", "inference"),
           os.path.join(REPO, "deploy", "eval"),
           os.path.join(REPO, "data", "scripts")):
    if _p not in sys.path:
        sys.path.insert(0, _p)

from bindings import Sim  # noqa: E402
import diag_candidate_recall as dcr  # noqa: E402
from policy import load_move_targets  # noqa: E402
import shallow_search as ss  # noqa: E402


class RecallFakePolicy:
    """Stub policy for candidate-recall tests (no ONNX needed)."""

    def __init__(self, slot1_pref=0, ally_target_first=False):
        self.is_ots = True
        self.greedy = True
        self.target_mode = "obs_blend"
        self.tactical_scoring = False
        self.mega_mode = "off"
        self.move_targets = load_move_targets()
        self.slot1_pref = int(slot1_pref)
        self.ally_target_first = bool(ally_target_first)

    def _forward(self, sim, st, side):
        act = np.zeros((2, 10), dtype=np.float32)
        # Slot 0 prefers its first move (Armarouge Expanding Force).
        act[0, 0] = 2.0
        act[0, 1] = 1.0
        # Slot 1 prefers `slot1_pref` (0 = Primarina Aqua Jet).
        act[1, self.slot1_pref] = 2.0
        act[1, 1 - self.slot1_pref] = 1.0
        tgt = np.zeros((2, 4), dtype=np.float32)
        if self.ally_target_first:
            tgt[:, :] = 0.0
        else:
            tgt[:, 2] = 0.9
            tgt[:, 3] = 0.8
            tgt[:, 0] = 0.1
            tgt[:, 1] = 0.2
        val = 0.0
        mega = np.zeros((2,), dtype=np.float32)
        tera = np.zeros((2,), dtype=np.float32)
        ma = np.zeros((2, 10), dtype=np.float32)
        return act, tgt, val, None, None, mega, tera, ma

    def _mega_for_slot(self, st, side, slot, cls, mask, mega_logits,
                       ma_logits=None):
        return 0

    def _choice_actions_into(self, choice, acts_by_side):
        for side in (0, 1):
            for slot in (0, 1):
                a = acts_by_side[side][slot]
                ja = choice.act[side][slot]
                ja.kind = int(a["kind"])
                ja.move_slot = int(a["move_slot"])
                ja.target_side = int(a["target_side"])
                ja.target_slot = int(a["target_slot"])
                ja.mega = int(a["mega"])
                ja.tera = int(a["tera"])
                ja.switch_team_idx = int(a["switch_team_idx"])

    def _resolve_faints(self, sim, st2):
        return None

    def choose_actions(self, sim, st, side, rng, allowed_team_indices=None,
                       _skip_search=False):
        a0 = ss._empty_action()
        a0["kind"] = ss.JOINT_MOVE
        a0["move_slot"] = 0
        a0["target_side"] = 1
        a0["target_slot"] = 0
        a1 = ss._empty_action()
        a1["kind"] = ss.JOINT_MOVE
        a1["move_slot"] = self.slot1_pref
        if self.ally_target_first:
            a1["target_side"] = 0
            a1["target_slot"] = 0
        else:
            a1["target_side"] = 1
            a1["target_slot"] = 0
        return [a0, a1]


class DiagCandidateRecallTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.sim = Sim()

    @classmethod
    def tearDownClass(cls):
        cls.sim.shutdown()

    def test_single_scenario_writes_json(self):
        pol = RecallFakePolicy(slot1_pref=0, ally_target_first=True)
        with tempfile.TemporaryDirectory() as td:
            out = os.path.join(td, "recall.json")
            rc = dcr.main(
                ["--only", "wp_aqua_jet", "--json", out, "--seed", "0",
                 "--search-config",
                 json.dumps({"top_k_per_slot": 2,
                             "max_joint_candidates": 2,
                             "max_targets_per_move": 1})],
                policy=pol, sim=self.sim)
            self.assertEqual(rc, 0)
            self.assertTrue(os.path.isfile(out))
            with open(out, encoding="utf-8") as fp:
                rep = json.load(fp)
        self.assertIn("wp_aqua_jet", rep["scenarios"])
        self.assertEqual(rep["summary"]["n_scenarios"], 1)
        row = rep["scenarios"]["wp_aqua_jet"]
        for key in ("pure_policy_pass", "any_candidate_pass",
                    "first_pass_rank", "candidate_count",
                    "search_chosen_pass"):
            self.assertIn(key, row)
        self.assertTrue(row["pure_policy_pass"])

    def test_no_candidate_pass_means_no_recall(self):
        # Prefer Hyper Voice (class 1) over Aqua Jet and cap the joint list
        # to 1: the passing Aqua Jet -> ally candidate is not included.
        pol = RecallFakePolicy(slot1_pref=1, ally_target_first=False)
        cfg = ss.SearchConfig.from_dict({
            "top_k_per_slot": 2, "max_joint_candidates": 1,
            "max_targets_per_move": 2})
        report = dcr.run_recall(
            self.sim, pol, cfg, only=["wp_aqua_jet"], seed=0, verbose=False)
        row = report["scenarios"]["wp_aqua_jet"]
        self.assertFalse(row["pure_policy_pass"])
        self.assertFalse(row["any_candidate_pass"])
        self.assertIsNone(row["first_pass_rank"])
        self.assertEqual(row["candidate_count"], 1)
        self.assertEqual(report["summary"]["pure_fail_no_candidate_pass"], 1)
        self.assertEqual(report["summary"]["candidate_recall_rate"], 0.0)


if __name__ == "__main__":
    unittest.main(verbosity=2)
