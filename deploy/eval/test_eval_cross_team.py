#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""test_eval_cross_team.py -- sanity tests for audit/archetype constants."""
from __future__ import annotations

import contextlib
import csv
import io
import json
import os
import sys
import tempfile
import unittest
from unittest import mock

HERE = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.abspath(os.path.join(HERE, os.pardir, os.pardir))
for p in (HERE, REPO, os.path.join(REPO, "deploy", "inference"),
          os.path.join(REPO, "data", "scripts")):
    if p not in sys.path:
        sys.path.insert(0, p)

import eval_cross_team as ect  # noqa: E402


def _ability_ids():
    path = os.path.join(REPO, "data", "static", "abilities.csv")
    with open(path, encoding="utf-8-sig", newline="") as fp:
        return {(r.get("name") or "").strip().lower():
                int(r["ability_id"]) for r in csv.DictReader(fp)}


def _move_ids():
    path = os.path.join(REPO, "data", "static", "moves.csv")
    with open(path, encoding="utf-8-sig", newline="") as fp:
        return {(r.get("name") or "").strip().lower():
                int(r["move_id"]) for r in csv.DictReader(fp)}


class EvalCrossTeamConstantsTest(unittest.TestCase):
    def test_weather_ability_ids_match_static_table(self):
        ab = _ability_ids()
        self.assertEqual(ect.DRIZZLE, ab["drizzle"])
        self.assertEqual(ect.DROUGHT, ab["drought"])
        self.assertEqual(ect.SANDSTREAM, ab["sand stream"])
        self.assertEqual(ect.SNOWWARNING, ab["snow warning"])
        # Regression: 73 is White Smoke and 81 is Snow Cloak, not weather.
        self.assertNotEqual(ect.DROUGHT, ab["white smoke"])
        self.assertNotEqual(ect.SNOWWARNING, ab["snow cloak"])

    def test_protect_and_guard_ids(self):
        mv = _move_ids()
        self.assertEqual(ect.PROTECT_IDS, {
            mv["protect"], mv["detect"], mv["spiky shield"],
            mv["baneful bunker"], mv["obstruct"], mv["silk trap"],
            mv["burning bulwark"]})
        self.assertNotIn(mv["endure"], ect.PROTECT_IDS)
        self.assertEqual(ect.GUARD_IDS, {mv["wide guard"], mv["quick guard"]})

    def test_archetype_classification(self):
        ab = _ability_ids()
        def team(abil_ids, moves=()):
            return [{"ability_id": a, "moves": list(moves)} for a in abil_ids]
        self.assertEqual(ect._archetype(team([ab["drizzle"]])), "rain")
        self.assertEqual(ect._archetype(team([ab["drought"]])), "sun")
        self.assertEqual(ect._archetype(team([ab["sand stream"]])), "sand")
        self.assertEqual(ect._archetype(team([ab["snow warning"]])), "snow")
        self.assertEqual(ect._archetype(
            team([ab["intimidate"]], [ect.TRICK_ROOM_ID])), "trick_room")
        self.assertEqual(ect._archetype(team([ab["intimidate"]])), "balance")


class EvalCrossTeamHarnessTest(unittest.TestCase):
    def _run_stub(self, extra_args):
        calls = []
        pols = []
        self._last_pols = pols

        class FakePol:
            def __init__(self, path, **kw):
                self.path = path
                self.kw = kw
                self.is_ots = True
                pols.append(self)

        class FakeSim:
            def shutdown(self):
                pass

        def fake_run_game(sim, ca, cb, seed, pol_a, pol_b, is_ots,
                          rng, cand_side, audit):
            # Candidate is always the policy with path 'cand.onnx'.
            # side0 uses pol_a, side1 uses pol_b.
            cand_on_side = 0 if pol_a.path == "cand.onnx" else 1
            self.assertEqual(cand_on_side, cand_side)
            calls.append((ca, cb, cand_side))
            return cand_side  # candidate always wins

        def fake_bring4(team_dicts, order):
            self.assertEqual(len(team_dicts), 6)
            self.assertEqual(len(order), 4)
            return ("b4", tuple(int(x) for x in order))

        out_fd, out_path = tempfile.mkstemp(suffix=".json")
        os.close(out_fd)
        try:
            with mock.patch.object(ect, "OnnxPolicy", FakePol), \
                    mock.patch.object(ect, "Sim", lambda: FakeSim()), \
                    mock.patch.object(ect, "run_game",
                                      side_effect=fake_run_game), \
                    mock.patch.object(ect, "_bring4_cfg",
                                      side_effect=fake_bring4), \
                    mock.patch.object(ect.em, "apply_stat_points",
                                      side_effect=lambda t, tables,
                                      infer=True: t), \
                    contextlib.redirect_stdout(io.StringIO()):
                rc = ect.main([
                    "--onnx", "cand.onnx", "--baseline", "base.onnx",
                    "--teams", "2", "--opponents", "1", "--seeds", "1",
                    "--modes", "ots", "--seed", "4242",
                    "--out", out_path,
                ] + list(extra_args))
            self.assertEqual(rc, 0)
            with open(out_path, encoding="utf-8") as f:
                data = json.load(f)
            return data, calls
        finally:
            try:
                os.remove(out_path)
            except OSError:
                pass

    def test_candidate_side_swap_counts_candidate_policy(self):
        data, calls = self._run_stub([])
        self.assertEqual(data["overall"], [4, 0, 0])
        self.assertEqual(len(calls), 4)
        self.assertFalse(data["params"]["bring4"])

    def test_bring4_preview_fixed_and_orders_recorded(self):
        data, calls = self._run_stub([
            "--bring4", "--cand-preview", "fixed",
            "--base-preview", "fixed",
        ])
        self.assertEqual(data["overall"], [4, 0, 0])
        self.assertTrue(data["params"]["bring4"])
        self.assertEqual(len(calls), 4)
        for ca, cb, _ in calls:
            self.assertEqual(ca, ("b4", (0, 1, 2, 3)))
            self.assertEqual(cb, ("b4", (0, 1, 2, 3)))
        for g in data["games"]:
            self.assertEqual(g["cand_order"], [0, 1, 2, 3])
            self.assertEqual(g["base_order"], [0, 1, 2, 3])

    def test_candidate_team_attribution_on_swapped_side(self):
        data, _ = self._run_stub([])
        # Every candidate win must be attributed to the candidate team's
        # index/archetype (ci=j when cand_side=1), not loop index i.
        for g in data["games"]:
            expected_ci = g["i"] if g["cand_side"] == 0 else g["j"]
            self.assertTrue(g["cand_team"].startswith("T%02d:" % expected_ci))
            self.assertEqual(g["arch_i"], g["cand_arch"])
        # Two teams each win both of their candidate-side games.
        self.assertEqual(
            sorted(v["ots"][0] for v in data["per_archetype"].values()),
            [2, 2])

    def test_mega_mode_flags_forwarded_and_recorded(self):
        data, _ = self._run_stub([
            "--cand-mega-mode", "prior", "--base-mega-mode", "off"])
        self.assertEqual(data["params"]["cand_mega_mode"], "prior")
        self.assertEqual(data["params"]["base_mega_mode"], "off")
        self.assertEqual(self._last_pols[0].kw.get("mega_mode"), "prior")
        self.assertEqual(self._last_pols[1].kw.get("mega_mode"), "off")

    def test_summarizer_validation_and_wilson(self):
        import summarize_cross_team as sct
        self.assertAlmostEqual(sct.wilson(10, 10)["wr"], 0.5)
        self.assertAlmostEqual(sct.wilson(10, 10)["ci95"][0], 0.3162,
                               places=3)
        p = {"candidate": "a", "baseline": "b", "teams": 2,
             "opponents": 1, "seeds": 1, "modes": ["ots"],
             "bring4": True, "cand_preview": "heur",
             "base_preview": "heur", "tactical": True}
        sct.validate_manifests([("m1", {"params": dict(p)}),
                                ("m2", {"params": dict(p, seed=99)})])
        with self.assertRaises(ValueError):
            sct.validate_manifests([
                ("m1", {"params": dict(p)}),
                ("m2", {"params": dict(p, bring4=False)})])


if __name__ == "__main__":
    unittest.main(verbosity=2)
