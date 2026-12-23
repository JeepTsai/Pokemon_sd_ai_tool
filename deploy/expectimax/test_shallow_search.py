#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""test_shallow_search.py -- unit tests for deploy/expectimax/shallow_search.py."""
from __future__ import annotations

import os
import sys
import unittest

import numpy as np

HERE = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.abspath(os.path.join(HERE, os.pardir, os.pardir))
for _p in (HERE, REPO, os.path.join(REPO, "deploy", "inference"),
           os.path.join(REPO, "deploy", "eval"),
           os.path.join(REPO, "data", "scripts")):
    if _p not in sys.path:
        sys.path.insert(0, _p)

from bindings import JointChoice, Sim  # noqa: E402
from bindings.sim import (JOINT_MOVE, JOINT_NONE, JOINT_SWITCH)  # noqa: E402
import eval_meta as em  # noqa: E402
import tactic_matrix as tm  # noqa: E402
from policy import load_move_targets, load_static_tables  # noqa: E402
import shallow_search as ss  # noqa: E402


class FakePolicy:
    """Minimal OnnxPolicy-compatible stub with deterministic logits/value."""

    def __init__(self):
        self.is_ots = True
        self.greedy = True
        self.target_mode = "obs_blend"
        self.tactical_scoring = False
        self.mega_mode = "off"
        self.move_targets = load_move_targets()

    def _forward(self, sim, st, side):
        act = np.zeros((2, 10), dtype=np.float32)
        for slot in range(2):
            for c in range(10):
                act[slot, c] = 0.01 * c + 0.001 * int(st.turn) + 0.0001 * side
        tgt = np.zeros((2, 4), dtype=np.float32)
        tgt[:, 2] = 0.5
        tgt[:, 3] = 0.4
        tgt[:, 0] = 0.1
        tgt[:, 1] = 0.2
        val = 0.1 * float(st.turn) + (0.05 if side == 0 else -0.05)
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


class HpPolicy(FakePolicy):
    """Value logit depends on total active HP ratio (proves roll aggregation)."""

    def _forward(self, sim, st, side):
        out = list(super()._forward(sim, st, side))
        hp_sum = 0.0
        max_sum = 0.0
        for sd in (0, 1):
            for sl in (0, 1):
                ti = int(st.active_slots[sd][sl])
                if ti < 0:
                    continue
                mon = st.mons[sd][ti]
                hp_sum += float(mon.hp)
                max_sum += float(mon.max_hp)
        out[2] = 4.0 * (hp_sum / max_sum if max_sum > 0 else 0.5) - 2.0
        return tuple(out)


def _state(sim, name="wp_aqua_jet"):
    scenarios = {n: b for n, c, b in tm.SCENARIOS}
    our, opp, mutate, check = scenarios[name]()
    st = sim.reset(em.team_to_cfgs(our), em.team_to_cfgs(opp),
                   (0, 1, 0, 1), seed=1234)
    if mutate is not None:
        mutate(st)
    return st


class ShallowSearchTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.sim = Sim()

    @classmethod
    def tearDownClass(cls):
        cls.sim.shutdown()

    def test_zero_sum_solver_rps_and_dominated(self):
        A = np.array([[0.0, -1.0, 1.0],
                      [1.0, 0.0, -1.0],
                      [-1.0, 1.0, 0.0]])
        p, q, v = ss.solve_zero_sum_matrix(A, iterations=6000)
        self.assertAlmostEqual(v, 0.0, places=2)
        np.testing.assert_allclose(p, np.full(3, 1.0 / 3.0), atol=0.06)
        np.testing.assert_allclose(q, np.full(3, 1.0 / 3.0), atol=0.06)
        D = np.array([[1.0, 1.0], [2.0, 2.0]])
        p2, q2, v2 = ss.solve_zero_sum_matrix(D, iterations=2000)
        self.assertGreater(p2[1], 0.9)
        self.assertAlmostEqual(v2, 2.0, places=1)
        p1, q1, v1 = ss.solve_zero_sum_matrix(np.array([[0.3]]))
        self.assertEqual(float(p1[0]), 1.0)
        self.assertEqual(float(q1[0]), 1.0)
        self.assertAlmostEqual(v1, 0.3)

    def test_determinism_and_state_immutability(self):
        st = _state(self.sim)
        before = bytes(st)
        pol = FakePolicy()
        cfg = {"top_k_per_slot": 2, "max_joint_candidates": 2,
               "opp_top_k_per_slot": 1, "opp_max_joint_candidates": 1,
               "roll_branches": 4, "use_matrix_game": False}
        s1 = ss.ShallowSearcher(pol, cfg)
        s2 = ss.ShallowSearcher(pol, cfg)
        a1 = s1.choose_actions(self.sim, st, 0, np.random.RandomState(7))
        a2 = s2.choose_actions(self.sim, st, 0, np.random.RandomState(7))
        self.assertIsNotNone(a1)
        self.assertEqual(a1, a2)
        self.assertEqual(before, bytes(st))
        self.assertEqual(s1.health["searched"], 1)
        self.assertGreater(s1.last_stats["steps"], 0)

    def test_formerly_unsupported_now_supported_and_fallback(self):
        st = _state(self.sim)
        tables = load_static_tables()
        abil = {str(v).strip().lower(): int(k)
                for k, v in tables["abilities"].items()}
        ti = int(st.active_slots[0][0])
        saved = int(st.mons[0][ti].current_ability_id)
        # C3/C4/C5 mechanics are now modeled by C sim -> no fallback.
        for name in ("illusion", "neutralizing gas", "commander"):
            st.mons[0][ti].current_ability_id = abil[name]
            self.assertIsNone(ss.unsupported_reason(FakePolicy(), st))
        st.mons[0][ti].current_ability_id = saved
        # C2 Encore/Disable moves are modeled -> no fallback.
        import csv
        ids = {}
        with open(os.path.join(REPO, "data", "static", "moves.csv"),
                  encoding="utf-8", newline="") as fp:
            for row in csv.DictReader(fp):
                ids[(row.get("name") or "").strip().lower()] = int(row["move_id"])
        old_move = int(st.mons[0][ti].cfg.moves[0])
        for name in ("encore", "disable"):
            st.mons[0][ti].cfg.moves[0] = ids[name]
            self.assertIsNone(ss.unsupported_reason(FakePolicy(), st))
        st.mons[0][ti].cfg.moves[0] = old_move
        # The hook still triggers clean fallback when an unsupported id exists.
        saved_cache = ss._UNSUPPORTED_IDS
        try:
            ss._UNSUPPORTED_IDS = ({abil["illusion"]}, set())
            st.mons[0][ti].current_ability_id = abil["illusion"]
            pol = FakePolicy()
            s = ss.ShallowSearcher(pol, {"roll_branches": 1})
            res = s.choose_actions(self.sim, st, 0, np.random.RandomState(0))
            self.assertIsNone(res)
            self.assertEqual(s.health["fallback_unsupported"], 1)
        finally:
            ss._UNSUPPORTED_IDS = saved_cache
            st.mons[0][ti].current_ability_id = saved

    def test_exact_roll_enumeration_and_multi_roll_fallback(self):
        st = _state(self.sim)
        pol = HpPolicy()
        ti = int(st.active_slots[0][0])
        mid = int(ss.mon_move_id(st.mons[0][ti], 0))
        meta = ss._move_meta()[mid]
        self.assertNotEqual(meta["category"], "status")
        self.assertGreater(meta["base_power"], 0)
        own = [ss._empty_action(), ss._empty_action()]
        opp = [ss._empty_action(), ss._empty_action()]
        own[0] = {
            "kind": JOINT_MOVE, "move_slot": 0,
            "target_side": 1, "target_slot": 0,
            "mega": 0, "tera": 0, "switch_team_idx": 0,
        }
        s = ss.ShallowSearcher(pol, {"roll_branches": 3})
        val, steps = s._pair_value(self.sim, st, 0, own, opp)
        self.assertEqual(steps, 16)
        self.assertEqual(s.health["exact_roll_pairs"], 1)
        self.assertEqual(s.last_stats.get("roll_mode"), "exact16")
        # Manual exact expectation across forced rolls 0..15.
        vals = []
        for r in range(16):
            st2 = ss.BattleState.from_buffer_copy(bytes(st))
            ch = JointChoice()
            pol._choice_actions_into(ch, {0: own, 1: opp})
            rc = self.sim.step_forced_rolls(st2, ch, [r])
            if rc != 0:
                continue
            if int(st2.game_over) != 0:
                vals.append(1.0 if int(st2.winner) == 0 else 0.0)
                continue
            pol._resolve_faints(self.sim, st2)
            vals.append(ss._value_prob(pol, self.sim, st2, 0))
        self.assertEqual(len(vals), 16)
        self.assertAlmostEqual(val, float(np.mean(vals)), places=7)
        # Two damaging single-target moves -> multi-roll fallback branches.
        oti = int(st.active_slots[1][0])
        omid = int(ss.mon_move_id(st.mons[1][oti], 3))
        ometa = ss._move_meta()[omid]
        self.assertNotEqual(ometa["category"], "status")
        opp2 = [dict(ss._empty_action()), dict(ss._empty_action())]
        opp2[0] = {
            "kind": JOINT_MOVE, "move_slot": 3,
            "target_side": 0, "target_slot": 0,
            "mega": 0, "tera": 0, "switch_team_idx": 0,
        }
        s2 = ss.ShallowSearcher(pol, {"roll_branches": 3})
        _v2, steps2 = s2._pair_value(self.sim, st, 0, own, opp2)
        self.assertEqual(steps2, 3)
        self.assertEqual(s2.health["fallback_roll_pairs"], 1)
        self.assertEqual(s2.last_stats.get("roll_mode"), "fallback")

    def test_candidate_space_keeps_all_legal_classes_and_ally_targets(self):
        st = _state(self.sim, "wp_aqua_jet")
        pol = FakePolicy()
        cfg = ss.SearchConfig(top_k_per_slot=10, max_joint_candidates=1000,
                              opp_top_k_per_slot=1,
                              opp_max_joint_candidates=1,
                              max_targets_per_move=4)
        cands = ss.generate_candidates(pol, self.sim, st, 0, cfg,
                                       np.random.RandomState(0))
        mask = self.sim.legal_actions(st, 0)
        for slot in range(2):
            want = set(ss.legal_classes(mask, slot))
            got = set()
            for cand in cands:
                a = cand["actions"][slot]
                if a["kind"] == JOINT_MOVE:
                    got.add(int(a["move_slot"]))
                elif a["kind"] == JOINT_SWITCH:
                    got.add(4 + int(a["switch_team_idx"]))
            self.assertEqual(got, want)
        ally = [c for c in cands
                if any(a["kind"] == JOINT_MOVE and a["target_side"] == 0
                       and a["target_slot"] in (0, 1)
                       for a in c["actions"])]
        self.assertTrue(ally, "ally-target candidates must remain in space")

    def test_matrix_game_mode_deterministic(self):
        st = _state(self.sim)
        pol = FakePolicy()
        cfg = {"top_k_per_slot": 2, "max_joint_candidates": 2,
               "opp_top_k_per_slot": 2, "opp_max_joint_candidates": 2,
               "roll_branches": 2, "use_matrix_game": True,
               "sample_mixed": False}
        s = ss.ShallowSearcher(pol, cfg)
        a = s.choose_actions(self.sim, st, 0, np.random.RandomState(3))
        b = s.choose_actions(self.sim, st, 0, np.random.RandomState(3))
        self.assertIsNotNone(a)
        self.assertEqual(a, b)
        self.assertEqual(s.health["matrix_games"], 2)
        self.assertEqual(s.last_stats["mode"], "matrix_game")

    def test_time_limit_falls_back(self):
        st = _state(self.sim)
        pol = FakePolicy()
        s = ss.ShallowSearcher(pol, {"roll_branches": 2,
                                     "time_limit_ms": 0.0})
        res = s.choose_actions(self.sim, st, 0, np.random.RandomState(0))
        self.assertIsNone(res)
        self.assertEqual(s.health["fallback_error"]
                         + s.health["fallback_timeout"], 1)


if __name__ == "__main__":
    unittest.main(verbosity=2)
