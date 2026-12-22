#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""test_mech.py -- unit tests for generic observation-only mechanism scoring.

Runs without ONNX: builds deterministic C-simulator states from tactic_matrix
scenarios and checks trigger/block/lethal/target-preservation behavior.
"""
from __future__ import annotations

import os
import sys
import types
import unittest

import numpy as np

HERE = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.abspath(os.path.join(HERE, os.pardir, os.pardir))
for _p in (HERE, REPO, os.path.join(REPO, "deploy", "eval"),
           os.path.join(REPO, "deploy", "inference"),
           os.path.join(REPO, "data", "scripts")):
    if _p not in sys.path:
        sys.path.insert(0, _p)

from bindings import Sim  # noqa: E402
import eval_meta as em  # noqa: E402
import mech  # noqa: E402
import tactic_matrix as tm  # noqa: E402
from policy import load_move_targets  # noqa: E402


WEIGHTS = {
    "action_weight": 3.0, "ally_cost": 1.0, "blocked_pen": 0.8,
    "foe_trigger_pen": 0.5, "protect_w": 0.35, "wide_guard_w": 0.35,
    "quick_guard_w": 0.35, "redirect_w": 0.35, "helping_w": 0.60,
    "switch_w": 0.45, "def_features": True,
}


def _move_slot(team_mon, move_name):
    mid = tm.MV_ID[move_name.lower()]
    for k in range(4):
        if int(team_mon["moves"][k]) == mid:
            return k, mid
    raise AssertionError("move not found: " + move_name)


class MechScoringTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.sim = Sim()
        cls.scenarios = {n: b for n, c, b in tm.SCENARIOS}

    @classmethod
    def tearDownClass(cls):
        cls.sim.shutdown()

    def _state(self, name):
        our, opp, mutate, check = self.scenarios[name]()
        st = self.sim.reset(em.team_to_cfgs(our), em.team_to_cfgs(opp),
                            (0, 1, 0, 1), seed=1234)
        if mutate is not None:
            mutate(st)
        return st, our, opp

    def _dummy_policy(self):
        return types.SimpleNamespace(
            move_targets=load_move_targets(),
            damage_weight=1.0, ally_damage_penalty=5.0)

    def test_weakness_policy_ally_trigger_positive_and_target_ally(self):
        st, our, _opp = self._state("wp_aqua_jet")
        ids, floats = self.sim.encode(st, perspective=0, is_ots=True)
        ms, mid = _move_slot(our[1], "Aqua Jet")
        comp = mech.move_components(ids, floats, 0, 0, 1, ms, mid, st,
                                    WEIGHTS)
        self.assertGreater(comp["ally_bonus"], 0.5)
        pol = self._dummy_policy()
        tlog = np.zeros(4, dtype=np.float32)
        ts, tsl = mech.pick_target_tactical(
            pol, self.sim, st, 0, 1, ms, mid, tlog,
            np.random.RandomState(0), ids, floats, WEIGHTS)
        self.assertEqual((ts, tsl), (0, 0))

    def test_nonlethal_damaged_ally_trigger_positive(self):
        # protect_low_hp has ally0 at ~30% max HP; Aqua Jet hurls ~74% of
        # CURRENT HP (not lethal; old unit bug mis-flagged it via hp_ratio).
        st, our, _opp = self._state("protect_low_hp")
        ids, floats = self.sim.encode(st, perspective=0, is_ots=True)
        ms, mid = _move_slot(our[1], "Aqua Jet")
        _u, b = mech.target_effect(ids, floats, 0, 0, 1, ms, mid, 0, 0,
                                   WEIGHTS)
        self.assertFalse(b.get("lethal"))
        self.assertEqual(b.get("benefit"), 1.2)
        comp = mech.move_components(ids, floats, 0, 0, 1, ms, mid, st,
                                    WEIGHTS)
        self.assertGreater(comp["ally_bonus"], 0.0)

    def test_lethal_ally_hit_does_not_grant_trigger_bonus(self):
        st, our, _opp = self._state("protect_low_hp")
        # Lower ally0 to 10% max HP so predicted damage >= 97% current HP.
        ti = int(st.active_slots[0][0])
        mon = st.mons[0][ti]
        mon.hp = max(1, int(mon.max_hp * 10 // 100))
        ids, floats = self.sim.encode(st, perspective=0, is_ots=True)
        ms, mid = _move_slot(our[1], "Aqua Jet")
        _u, b = mech.target_effect(ids, floats, 0, 0, 1, ms, mid, 0, 0,
                                   WEIGHTS)
        self.assertTrue(b.get("lethal"))
        self.assertEqual(b.get("benefit"), 0.0)
        comp = mech.move_components(ids, floats, 0, 0, 1, ms, mid, st,
                                    WEIGHTS)
        self.assertEqual(comp["ally_bonus"], 0.0)

    def test_good_as_gold_blocks_parting_shot_action(self):
        st, our, _opp = self._state("parting_shot_blocked_response")
        ids, floats = self.sim.encode(st, perspective=0, is_ots=True)
        ms, mid = _move_slot(our[0], "Parting Shot")
        comp = mech.move_components(ids, floats, 0, 0, 0, ms, mid, st,
                                    WEIGHTS)
        self.assertTrue(comp["all_blocked"])
        self.assertLess(comp["block_pen"], 0.0)
        self.assertLess(comp["total"], 0.0)

    def test_ally_target_stays_legal_even_with_strong_target_logits(self):
        st, our, _opp = self._state("wp_aqua_jet")
        ids, floats = self.sim.encode(st, perspective=0, is_ots=True)
        ms, mid = _move_slot(our[1], "Aqua Jet")
        pol = self._dummy_policy()
        # Even if the lethal/weak ally is not attractive, the target picker
        # must still return a legal target and preserve all four candidates.
        tlog = np.array([-100.0, 0.0, 50.0, 0.0], dtype=np.float32)
        ts, tsl = mech.pick_target_tactical(
            pol, self.sim, st, 0, 1, ms, mid, tlog,
            np.random.RandomState(0), ids, floats, WEIGHTS)
        self.assertIn(ts, (0, 1))
        self.assertIn(tsl, (0, 1))
        # Strong ally preference still selects the ally (not hard-banned).
        tlog2 = np.array([100.0, 0.0, 0.0, 0.0], dtype=np.float32)
        st_p, our_p, _ = self._state("wp_aqua_jet")
        ids2, floats2 = self.sim.encode(st_p, perspective=0, is_ots=True)
        ts2, tsl2 = mech.pick_target_tactical(
            pol, self.sim, st_p, 0, 1, ms, mid, tlog2,
            np.random.RandomState(0), ids2, floats2, WEIGHTS)
        self.assertEqual((ts2, tsl2), (0, 0))

    def test_spread_absorb_and_block_status_components(self):
        st, our, _opp = self._state("storm_drain_surf")
        ids, floats = self.sim.encode(st, perspective=0, is_ots=True)
        ms, mid = _move_slot(our[1], "Surf")
        comp = mech.move_components(ids, floats, 0, 0, 1, ms, mid, st,
                                    WEIGHTS)
        self.assertGreater(comp["ally_bonus"], 0.2)

    def test_trigger_target_bias_selects_visible_wp_ally(self):
        st, our, _opp = self._state("wp_aqua_jet")
        ids, floats = self.sim.encode(st, perspective=0, is_ots=True)
        ms, mid = _move_slot(our[1], "Aqua Jet")
        pol = self._dummy_policy()
        # Raw logits strongly prefer foe1 over ally0 (real rare-state gap).
        tlog = np.array([-1.6, 0.0, 1.1, 0.0], dtype=np.float32)
        w = dict(WEIGHTS)
        w["trigger_target_bias"] = 2.0
        w["mega_trigger_enabled"] = 1.0
        ts, tsl = mech.pick_target_tactical(
            pol, self.sim, st, 0, 1, ms, mid, tlog,
            np.random.RandomState(0), ids, floats, w)
        self.assertEqual((ts, tsl), (0, 0))
        w0 = dict(w)
        w0["trigger_target_bias"] = 0.0
        ts0, tsl0 = mech.pick_target_tactical(
            pol, self.sim, st, 0, 1, ms, mid, tlog,
            np.random.RandomState(0), ids, floats, w0)
        self.assertNotEqual((ts0, tsl0), (0, 0))

    def test_visible_mega_ability_trigger(self):
        ids = np.zeros(234, dtype=np.int32)
        floats = np.zeros(336, dtype=np.float32)
        # Ally target token0: base Sceptile + Sceptilite (-> Mega Lightning Rod)
        ids[0 * 17 + 0] = 254
        ids[0 * 17 + 1] = 0
        ids[0 * 17 + 2] = 65      # Overgrow (non-trigger)
        ids[0 * 17 + 3] = 311     # Sceptilite
        ids[0 * 17 + 12] = 0
        ids[0 * 17 + 15] = 4      # Grass
        ids[0 * 17 + 16] = 255
        floats[0 * 28 + 0] = 1.0
        floats[0 * 28 + 1] = 100.0
        # Ally attacker token1 active slot1 (any species)
        ids[1 * 17 + 0] = 25
        ids[1 * 17 + 12] = 1
        ids[1 * 17 + 15] = 3
        elec = next(mid for mid, info in mech.load_tables()[0].items()
                    if info["type"] == "electric" and info["cat"] != 2
                    and info["bp"] > 0)
        _u, b = mech.target_effect(ids, floats, 0, 0, 1, 0, elec, 0, 0,
                                   dict(WEIGHTS, mega_trigger_enabled=1.0))
        self.assertGreater(float(b.get("benefit", 0.0)), 0.0)
        ids[204 + 8] = 2          # ally side mega-used flag set
        _u2, b2 = mech.target_effect(ids, floats, 0, 0, 1, 0, elec, 0, 0,
                                     dict(WEIGHTS, mega_trigger_enabled=1.0))
        self.assertEqual(float(b2.get("benefit", 0.0)), 0.0)


if __name__ == "__main__":
    unittest.main(verbosity=2)
