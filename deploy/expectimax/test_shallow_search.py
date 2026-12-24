#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""test_shallow_search.py -- unit tests for deploy/expectimax/shallow_search.py."""
from __future__ import annotations

import os
import sys
import unittest
from unittest import mock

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


class RolloutPolicy(FakePolicy):
    """FakePolicy + deterministic legal choose_actions for rollout tests."""

    def __init__(self):
        super().__init__()
        self.seen_rng_states = []

    def choose_actions(self, sim, st, side, rng, allowed_team_indices=None,
                       _skip_search=False):
        try:
            self.seen_rng_states.append(int(rng.get_state()[1][0]))
        except Exception:
            pass
        mask = sim.legal_actions(st, side)
        acts = []
        for slot in range(2):
            a = ss._empty_action()
            lc = ss.legal_classes(mask, slot)
            if lc:
                c = int(lc[0])
                if c < 4:
                    a["kind"] = JOINT_MOVE
                    a["move_slot"] = c
                    a["target_side"] = 1 - side
                    a["target_slot"] = 0
                else:
                    a["kind"] = JOINT_SWITCH
                    a["switch_team_idx"] = c - 4
            acts.append(a)
        return acts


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

    def test_generate_candidates_allowed_by_slot_filters(self):
        st = _state(self.sim)
        pol = FakePolicy()
        cfg = ss.SearchConfig(top_k_per_slot=10, max_joint_candidates=1000,
                              opp_top_k_per_slot=1,
                              opp_max_joint_candidates=1,
                              max_targets_per_move=4)
        mask = self.sim.legal_actions(st, 0)
        allowed = []
        for slot in range(2):
            lc = ss.legal_classes(mask, slot)
            allowed.append({int(lc[0])})
        cands = ss.generate_candidates(
            pol, self.sim, st, 0, cfg, np.random.RandomState(0),
            allowed_by_slot=allowed)
        self.assertTrue(cands)
        for cand in cands:
            for slot, a in enumerate(cand["actions"]):
                if int(a["kind"]) == JOINT_MOVE:
                    cls = int(a["move_slot"])
                elif int(a["kind"]) == JOINT_SWITCH:
                    cls = 4 + int(a["switch_team_idx"])
                else:
                    cls = None
                self.assertIn(cls, allowed[slot])

    def test_allowed_team_indices_mega_filter_and_base_acts(self):
        st = _state(self.sim)
        pol = FakePolicy()
        cfg = ss.SearchConfig(top_k_per_slot=10, max_joint_candidates=1000,
                              opp_top_k_per_slot=1,
                              opp_max_joint_candidates=1,
                              max_targets_per_move=4)
        mask = self.sim.legal_actions(st, 0)
        switches = set()
        for slot in range(2):
            switches.update(c - 4 for c in ss.legal_classes(mask, slot)
                            if c >= 4)
        self.assertTrue(switches)
        keep = {min(switches)}
        cands = ss.generate_candidates(
            pol, self.sim, st, 0, cfg, np.random.RandomState(0),
            allowed_team_indices=keep)
        self.assertTrue(cands)
        for cand in cands:
            for a in cand["actions"]:
                if int(a["kind"]) == JOINT_SWITCH:
                    self.assertIn(int(a["switch_team_idx"]), keep)
        # Mega eligibility mask (live request may forbid Mega).
        pol._mega_for_slot = lambda *a, **k: 1
        no_mega = ss.generate_candidates(
            pol, self.sim, st, 0, cfg, np.random.RandomState(0),
            mega_allowed_by_slot=set())
        self.assertTrue(no_mega)
        for cand in no_mega:
            for a in cand["actions"]:
                self.assertEqual(int(a["mega"]), 0)
        allow0 = ss.generate_candidates(
            pol, self.sim, st, 0, cfg, np.random.RandomState(0),
            mega_allowed_by_slot={0})
        self.assertTrue(any(int(a["mega"]) == 1 for cand in allow0
                            for a in cand["actions"]))
        # Provided base_acts must avoid a second policy.choose_actions call.
        pol2 = RolloutPolicy()
        base = [ss._empty_action(), ss._empty_action()]
        for slot in range(2):
            lc = ss.legal_classes(mask, slot)
            c = int(lc[0])
            if c < 4:
                base[slot].update(kind=JOINT_MOVE, move_slot=c,
                                  target_side=1, target_slot=0)
            else:
                base[slot].update(kind=JOINT_SWITCH,
                                  switch_team_idx=c - 4)
        s = ss.ShallowSearcher(pol2, {"payoff": "value",
                                      "top_k_per_slot": 2,
                                      "max_joint_candidates": 2})
        with mock.patch.object(pol2, "choose_actions",
                               side_effect=AssertionError("base_acts ignored")):
            res = s.choose_actions(self.sim, st, 0,
                                   np.random.RandomState(0),
                                   base_acts=base)
        self.assertIsNotNone(res)

    def test_non_greedy_falls_back_with_health(self):
        st = _state(self.sim)
        pol = FakePolicy()
        pol.greedy = False
        s = ss.ShallowSearcher(pol, {"roll_branches": 2})
        self.assertIsNone(s.choose_actions(
            self.sim, st, 0, np.random.RandomState(0)))
        self.assertEqual(s.health["fallback_unsupported"], 1)
        self.assertEqual(s.last_stats.get("fallback"), "non_greedy")

    def test_stage1_partial_deadline_rollout_falls_back(self):
        st = _state(self.sim)
        pol = FakePolicy()
        s = ss.ShallowSearcher(pol, {
            "payoff": "rollout", "rollout_count": 1,
            "rollout_max_turns": 2, "top_k_per_slot": 3,
            "max_joint_candidates": 3, "time_limit_ms": 1.0})
        s._pair_value = lambda *a, **k: (0.5, 1)
        with mock.patch.object(ss.time, "perf_counter",
                               side_effect=[0.0, 0.0, 10.0, 10.0]):
            res = s.choose_actions(self.sim, st, 0,
                                   np.random.RandomState(0))
        self.assertIsNone(res)
        self.assertEqual(s.health["rollout_timeouts"], 1)
        self.assertEqual(s.health["fallback_timeout"], 1)
        self.assertEqual(s.health["searched"], 0)
        self.assertEqual(s.last_stats.get("fallback"),
                         "rollout_timeout")

    def test_valid_targets_excludes_self_for_ally_only_moves(self):
        st = _state(self.sim, "helping_hand")
        pol = FakePolicy()
        mid = None
        for m_id, cls in pol.move_targets.items():
            if cls == "adjacentally":
                mid = int(m_id)
                break
        self.assertIsNotNone(mid)
        targets = ss._valid_targets(pol, st, 0, mid, slot=0)
        self.assertTrue(targets)
        self.assertNotIn((0, 0), [(ts, tsl) for _rel, ts, tsl in targets])
        self.assertIn((0, 1), [(ts, tsl) for _rel, ts, tsl in targets])
        # Plain policy target picker also excludes self for adjacentally.
        from policy import OnnxPolicy
        pol.greedy = True
        pol.target_mode = "model"
        ts, tsl = OnnxPolicy._pick_target(
            pol, self.sim, st, 0, 0, 0, mid, np.zeros(4, dtype=np.float32),
            np.random.RandomState(0), None, None)
        self.assertFalse(ts == 0 and tsl == 0)
        # Search candidates must not contain self-target Helping Hand.
        from bindings.sim import JOINT_MOVE
        cfg = ss.SearchConfig(top_k_per_slot=4, max_joint_candidates=50,
                              opp_top_k_per_slot=1,
                              opp_max_joint_candidates=1,
                              max_targets_per_move=4)
        cands = ss.generate_candidates(pol, self.sim, st, 0, cfg,
                                       np.random.RandomState(0))
        for cand in cands:
            a = cand["actions"][0]
            if (int(a["kind"]) == JOINT_MOVE
                    and int(a["move_slot"]) == 0):
                self.assertFalse(int(a["target_side"]) == 0
                                 and int(a["target_slot"]) == 0)

    def test_rollout_payoff_defaults_and_config(self):
        cfg = ss.SearchConfig()
        self.assertEqual(cfg.payoff, "value")
        self.assertEqual(cfg.rollout_count, 16)
        self.assertEqual(cfg.rollout_max_turns, 30)
        self.assertEqual(cfg.opp_first_action, "sampled")
        self.assertAlmostEqual(cfg.blend_weight, 0.5)
        for bad in ({"payoff": "nope"},
                    {"rollout_count": 0},
                    {"rollout_count": 1.5},
                    {"rollout_count": "4"},
                    {"rollout_count": True},
                    {"rollout_max_turns": 0},
                    {"rollout_max_turns": 2.5},
                    {"opp_first_action": "x"},
                    {"blend_weight": 1.5},
                    {"blend_weight": True}):
            with self.assertRaises(ValueError):
                ss.SearchConfig.from_dict(bad)
        # Default config preserves value-head behavior and zero rollouts.
        st = _state(self.sim)
        before = bytes(st)
        s = ss.ShallowSearcher(FakePolicy(), {"roll_branches": 2})
        res = s.choose_actions(self.sim, st, 0, np.random.RandomState(0))
        self.assertIsNotNone(res)
        self.assertEqual(before, bytes(st))
        self.assertEqual(s.health["rollout_total"], 0)
        self.assertEqual(s.health["rollout_unfinished"], 0)
        self.assertEqual(s.health["rollout_timeouts"], 0)
        self.assertGreater(s.health["exact_roll_pairs"]
                           + s.health["fallback_roll_pairs"], 0)

    def test_rollout_payoff_bounds_determinism_and_immutability(self):
        st = _state(self.sim)
        before = bytes(st)
        pol = RolloutPolicy()
        cfg = {"payoff": "rollout", "rollout_count": 4,
               "rollout_max_turns": 3, "opp_first_action": "sampled",
               "roll_branches": 2}
        sc = ss.SearchConfig.from_dict(cfg)
        own = ss.generate_candidates(pol, self.sim, st, 0, sc,
                                     np.random.RandomState(0))
        opp = ss.generate_candidates(pol, self.sim, st, 1, sc,
                                     np.random.RandomState(0),
                                     top_k=1, max_joint=1)
        self.assertTrue(own and opp)
        s1 = ss.ShallowSearcher(pol, cfg)
        v1, steps1 = s1._pair_value(
            self.sim, st, 0, own[0]["actions"], opp[0]["actions"])
        v2, steps2 = s1._pair_value(
            self.sim, st, 0, own[0]["actions"], opp[0]["actions"])
        self.assertIsNotNone(v1)
        self.assertGreaterEqual(v1, 0.0)
        self.assertLessEqual(v1, 1.0)
        self.assertAlmostEqual(v1, v2, places=12)
        self.assertEqual(steps1, steps2)
        self.assertEqual(before, bytes(st))
        self.assertGreater(s1.health["rollout_total"], 0)
        # blend payoff also stays in [0, 1] and is deterministic.
        sb = ss.ShallowSearcher(pol, dict(cfg, payoff="blend",
                                          blend_weight=0.5))
        vb1, _ = sb._pair_value(
            self.sim, st, 0, own[0]["actions"], opp[0]["actions"])
        vb2, _ = sb._pair_value(
            self.sim, st, 0, own[0]["actions"], opp[0]["actions"])
        self.assertIsNotNone(vb1)
        self.assertGreaterEqual(vb1, 0.0)
        self.assertLessEqual(vb1, 1.0)
        self.assertAlmostEqual(vb1, vb2, places=12)
        self.assertEqual(before, bytes(st))

    def test_rollout_candidates_share_state_seed(self):
        st = _state(self.sim)
        pol = RolloutPolicy()
        cfg = {"payoff": "rollout", "rollout_count": 3,
               "rollout_max_turns": 2, "opp_first_action": "sampled",
               "roll_branches": 2}
        sc = ss.SearchConfig.from_dict(cfg)
        own = ss.generate_candidates(pol, self.sim, st, 0, sc,
                                     np.random.RandomState(0))
        opp = ss.generate_candidates(pol, self.sim, st, 1, sc,
                                     np.random.RandomState(0),
                                     top_k=1, max_joint=1)
        self.assertGreaterEqual(len(own), 2)
        s = ss.ShallowSearcher(pol, cfg)
        pol.seen_rng_states.clear()
        s._pair_value(self.sim, st, 0, own[0]["actions"],
                      opp[0]["actions"])
        first0 = pol.seen_rng_states[0] if pol.seen_rng_states else None
        pol.seen_rng_states.clear()
        s._pair_value(self.sim, st, 0, own[1]["actions"],
                      opp[0]["actions"])
        first1 = pol.seen_rng_states[0] if pol.seen_rng_states else None
        self.assertIsNotNone(first0)
        self.assertEqual(first0, first1)

    def test_rollout_blend_formula_top1_and_side1(self):
        st = _state(self.sim)
        pol = RolloutPolicy()
        base = {"rollout_count": 3, "rollout_max_turns": 2,
                "opp_first_action": "top1", "roll_branches": 2}
        sc = ss.SearchConfig.from_dict(dict(base, payoff="rollout"))
        own = ss.generate_candidates(pol, self.sim, st, 0, sc,
                                     np.random.RandomState(0))
        opp = ss.generate_candidates(pol, self.sim, st, 1, sc,
                                     np.random.RandomState(0),
                                     top_k=1, max_joint=1)
        sv = ss.ShallowSearcher(pol, dict(base, payoff="value"))
        v_val, _ = sv._pair_value(
            self.sim, st, 0, own[0]["actions"], opp[0]["actions"])
        sr = ss.ShallowSearcher(pol, dict(base, payoff="rollout"))
        v_roll1, _ = sr._pair_value(
            self.sim, st, 0, own[0]["actions"], opp[0]["actions"])
        v_roll2, _ = sr._pair_value(
            self.sim, st, 0, own[0]["actions"], opp[0]["actions"])
        self.assertAlmostEqual(v_roll1, v_roll2, places=12)
        sb = ss.ShallowSearcher(pol, dict(base, payoff="blend",
                                          blend_weight=0.3))
        v_blend, _ = sb._pair_value(
            self.sim, st, 0, own[0]["actions"], opp[0]["actions"])
        self.assertAlmostEqual(
            v_blend, 0.3 * v_roll1 + 0.7 * v_val, places=12)
        # top1 returns opp_acts; side=1 rollout stays bounded/deterministic.
        self.assertIs(sr._opp_first_action(
            self.sim, st, 0, opp[0]["actions"],
            np.random.RandomState(0)), opp[0]["actions"])
        opp0 = ss.generate_candidates(pol, self.sim, st, 0, sc,
                                      np.random.RandomState(1),
                                      top_k=1, max_joint=1)
        own1 = ss.generate_candidates(pol, self.sim, st, 1, sc,
                                      np.random.RandomState(1))
        s1 = ss.ShallowSearcher(pol, dict(base, payoff="rollout"))
        v1a, _ = s1._pair_value(
            self.sim, st, 1, own1[0]["actions"], opp0[0]["actions"])
        v1b, _ = s1._pair_value(
            self.sim, st, 1, own1[0]["actions"], opp0[0]["actions"])
        self.assertIsNotNone(v1a)
        self.assertGreaterEqual(v1a, 0.0)
        self.assertLessEqual(v1a, 1.0)
        self.assertAlmostEqual(v1a, v1b, places=12)

    def test_rollout_partial_timeout_and_abort(self):
        st = _state(self.sim)
        pol = RolloutPolicy()
        base = {"payoff": "rollout", "rollout_max_turns": 1,
                "opp_first_action": "top1", "roll_branches": 2}
        sc = ss.SearchConfig.from_dict(dict(base, rollout_count=1))
        own = ss.generate_candidates(pol, self.sim, st, 0, sc,
                                     np.random.RandomState(0))
        opp = ss.generate_candidates(pol, self.sim, st, 1, sc,
                                     np.random.RandomState(0),
                                     top_k=1, max_joint=1)
        # 9 rollouts complete then deadline -> partial mean (>= min 8).
        calls = [0]

        def _slow_after_9():
            calls[0] += 1
            return 0.0 if calls[0] <= 9 else 2.0

        s = ss.ShallowSearcher(pol, dict(base, rollout_count=10))
        with mock.patch.object(ss.time, "perf_counter",
                               side_effect=_slow_after_9):
            val, _steps, aborted = s._rollout_payoff(
                self.sim, st, 0, own[0]["actions"], opp[0]["actions"],
                deadline=1.0)
        self.assertFalse(aborted)
        self.assertIsNotNone(val)
        self.assertGreaterEqual(val, 0.0)
        self.assertLessEqual(val, 1.0)
        self.assertEqual(s.health["rollout_timeouts"], 1)
        self.assertGreaterEqual(s.health["rollout_total"], 8)
        # Only 2 rollouts complete -> insufficient -> abort/fallback.
        calls2 = [0]

        def _slow_after_2():
            calls2[0] += 1
            return 0.0 if calls2[0] <= 2 else 2.0

        s2 = ss.ShallowSearcher(pol, dict(base, rollout_count=8))
        with mock.patch.object(ss.time, "perf_counter",
                               side_effect=_slow_after_2):
            val2, _steps2, aborted2 = s2._rollout_payoff(
                self.sim, st, 0, own[0]["actions"], opp[0]["actions"],
                deadline=1.0)
        self.assertTrue(aborted2)
        self.assertIsNone(val2)
        self.assertEqual(s2.health["rollout_timeouts"], 1)

    def test_rollout_timeout_falls_back(self):
        st = _state(self.sim)
        before = bytes(st)
        pol = RolloutPolicy()
        s = ss.ShallowSearcher(pol, {
            "payoff": "rollout", "rollout_count": 8,
            "rollout_max_turns": 2, "time_limit_ms": 0.0})
        res = s.choose_actions(self.sim, st, 0, np.random.RandomState(0))
        self.assertIsNone(res)
        self.assertGreaterEqual(s.health["rollout_timeouts"], 1)
        self.assertGreaterEqual(s.health["fallback_timeout"], 1)
        self.assertEqual(before, bytes(st))


if __name__ == "__main__":
    unittest.main(verbosity=2)
