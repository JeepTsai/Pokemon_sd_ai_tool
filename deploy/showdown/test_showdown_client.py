#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""test_showdown_client.py — deploy/showdown 離線測試（不依賴網路/外部資料）。

驗證：
  - team_to_packed roundtrip（meta pool → packed → unpack_showteam）
  - choose_team_order 回傳合法 4 帶 2 順序
  - mirror 由合成 live protocol log 重建 turn 1 狀態（含 OTS showteam）
  - allowed_classes_from_request（disabled move 過濾、bring-4 板凳限制）
  - choose_move_choice 的 Showdown choice 語法（move/targetLoc/switch）
  - choose_force_switch 與 choose_team_preview

執行：python deploy/showdown/test_showdown_client.py
"""
from __future__ import annotations

import asyncio
import json
import os
import sys
import types
import unittest
from unittest import mock

HERE = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.abspath(os.path.join(HERE, os.pardir, os.pardir))
for p in (HERE, REPO, os.path.join(REPO, "data", "scripts"),
          os.path.join(REPO, "deploy", "inference")):
    if p not in sys.path:
        sys.path.insert(0, p)

import numpy as np  # noqa: E402
import parse_replay as pr  # noqa: E402
import replay_to_sim as r2s  # noqa: E402
import preview_search as pv_search  # noqa: E402
from bindings import Sim  # noqa: E402
from bindings.sim import (JOINT_MOVE, JOINT_NONE,  # noqa: E402
                          JOINT_SWITCH)
from policy import (OnnxPolicy, action_scores_with_heuristics,  # noqa: E402
                    choose_slot_classes, load_move_targets,
                    obs_priority_blocked, resolve_fakeout_collision,
                    select_mega_slots)

from agent import (allowed_classes_from_request,  # noqa: E402
                   choose_force_switch, choose_move_choice,
                   choose_team_preview, fallback_choice_from_request,
                   format_choice_from_actions, mega_state_from_lines)
from client import BattleSession, LiveAgent, ShowdownClient  # noqa: E402
from play import _load_search_config  # noqa: E402
from mirror import build_mirror_state  # noqa: E402
from team import (StaticNames, assign_ev_spreads,  # noqa: E402
                  choose_team_order, meta_team_to_sets, team_to_packed)


class FakePolicy(OnnxPolicy):
    """不載 ONNX 的測試替身：偏好指定 action class 的 logits。"""

    def __init__(self, cls0=0, cls1=0, tgt_rel0=2, tgt_rel1=3,
                 mega_logits=(-5.0, -5.0), mega_mode="off",
                 mega_threshold=-2.0, mega_prob_threshold=0.5):
        self.move_targets = load_move_targets()
        self.target_mode = "model"
        self.damage_weight = 0.0
        self.switch_bias = 0.0
        self.greedy = True
        self.is_ots = True
        self.cls = (int(cls0), int(cls1))
        self.tgt_rel = (int(tgt_rel0), int(tgt_rel1))
        self.mega_logits = np.array(mega_logits, dtype=np.float32)
        self.mega_mode = mega_mode
        self.mega_threshold = float(mega_threshold)
        self.mega_prob_threshold = float(mega_prob_threshold)

    def _forward(self, sim, st, side):
        ids, floats = sim.encode(st, perspective=side, is_ots=True)
        act = np.full((2, 10), -5.0, dtype=np.float32)
        act[0, self.cls[0]] = 10.0
        act[1, self.cls[1]] = 10.0
        tgt = np.full((2, 4), -5.0, dtype=np.float32)
        tgt[0, self.tgt_rel[0]] = 5.0
        tgt[1, self.tgt_rel[1]] = 5.0
        return (act, tgt, 0.0, ids, floats, self.mega_logits.copy(),
                np.zeros(2, dtype=np.float32),
                np.zeros((2, 4), dtype=np.float32))


class FakeSearcher:
    """Records live search calls; configurable result for parity tests."""

    def __init__(self, result="passthrough", exc=None):
        self.calls = []
        self.health = {"calls": 0, "rollout_timeouts": 0}
        self.last_stats = {"mode": "fake"}
        self.result = result
        self.exc = exc

    def choose_actions(self, sim, st, side, rng, allowed_by_slot=None,
                       allowed_team_indices=None, base_acts=None,
                       mega_allowed_by_slot=None):
        self.calls.append((allowed_by_slot, allowed_team_indices,
                           base_acts, mega_allowed_by_slot))
        self.health["calls"] += 1
        if self.exc is not None:
            raise self.exc
        if self.result == "none":
            self.last_stats = {"fallback": "rollout_timeout"}
            return None
        if self.result == "timeout":
            self.health["rollout_timeouts"] += 1
            self.last_stats = {"fallback": "rollout_timeout",
                               "timed_out": True}
            return [dict(a) for a in base_acts] if base_acts else None
        if self.result == "illegal":
            out = [dict(a) for a in base_acts] if base_acts else []
            for a in out:
                a.update({"kind": JOINT_NONE, "move_slot": 0,
                          "target_side": 0xFF, "target_slot": 0xFF,
                          "mega": 0, "tera": 0, "switch_team_idx": 0})
            return out
        self.last_stats = {"mode": "fake"}
        return [dict(a) for a in base_acts] if base_acts else None


class ShowdownClientOfflineTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.names = StaticNames()
        with open(os.path.join(REPO, "data", "static",
                               "meta_teams_ots.json"),
                  encoding="utf-8") as fp:
            cls.pool = json.load(fp)["teams"]
        cls.tables = r2s.StaticTables()
        cls.sim_cm = Sim(ruleset=False)
        cls.sim = cls.sim_cm.__enter__()
        cls.packed0 = team_to_packed(cls.pool[0], cls.names)
        cls.packed1 = team_to_packed(cls.pool[1], cls.names)
        cls.sets0 = pr.unpack_showteam(cls.packed0)
        cls.sets1 = pr.unpack_showteam(cls.packed1)

    @classmethod
    def tearDownClass(cls):
        cls.sim_cm.__exit__(None, None, None)

    def _base_lines(self, leads0=(0, 1), leads1=(0, 1)):
        s0 = [s["species"] for s in self.sets0]
        s1 = [s["species"] for s in self.sets1]
        lines = [
            "|player|p1|TesterA|1|1000",
            "|player|p2|TesterB|2|1000",
            "|gametype|doubles", "|gen|9",
            "|tier|[Gen 9 Champions] VGC 2026 Reg M-D",
            "|rated|", "|clearpoke",
            "|teampreview|4",
            f"|showteam|p1|{self.packed0}",
            f"|showteam|p2|{self.packed1}",
            "|teamsize|p1|4", "|teamsize|p2|4",
            "|start",
            f"|switch|p1a: {s0[leads0[0]]}|{s0[leads0[0]]}, L50|100/100",
            f"|switch|p1b: {s0[leads0[1]]}|{s0[leads0[1]]}, L50|100/100",
            f"|switch|p2a: {s1[leads1[0]]}|{s1[leads1[0]]}, L50|100/100",
            f"|switch|p2b: {s1[leads1[1]]}|{s1[leads1[1]]}, L50|100/100",
            "|turn|1",
        ]
        return lines

    def _agent(self, policy, side=0, team_order=None):
        return types.SimpleNamespace(
            sim=self.sim, tables=self.tables, names=self.names,
            policy=policy, side=side,
            rng=np.random.RandomState(0),
            our_team_dicts=self.pool[0], team_order=team_order)

    def _request_for_state(self, state, side=0, active_team_indices=(0, 1),
                           brought=(0, 1, 2, 3), disabled=()):
        """依隊本 team index 建 Showdown move request JSON。"""
        entries = []
        for idx in brought:
            s = self.sets0[idx]
            entries.append({
                "ident": f"p1: {s['species']}",
                "details": f"{s['species']}, L50",
                "condition": "100/100",
                "active": idx in active_team_indices,
            })
        active = []
        for slot in range(2):
            ti = int(state.active_slots[side][slot])
            mon = state.mons[side][ti]
            mids = [int(mon.cfg.moves[k]) for k in range(4)
                    if int(mon.cfg.moves[k]) > 0]
            mv_list = []
            for mid in mids:
                name = self.names.moves[mid]
                mid_txt = pr.to_id(name)
                mv_list.append({
                    "move": name, "id": mid_txt, "pp": 10, "maxpp": 10,
                    "disabled": mid_txt in disabled,
                })
            active.append({"moves": mv_list})
        return {"active": active, "side": {"id": "p1", "pokemon": entries},
                "rqid": 7}

    def test_pack_roundtrip_and_order(self):
        self.assertEqual(len(self.sets0), 6)
        self.assertEqual(pr.to_id(self.sets0[0]["species"]),
                         self.names.species[
                             (self.pool[0][0]["species_id"],
                              self.pool[0][0]["forme_id"])].lower()
                         .replace("-", "").replace(" ", ""))
        order = choose_team_order(
            self.pool[0], [s["species"] for s in self.sets1], 4, self.names)
        self.assertEqual(len(order), 4)
        self.assertEqual(len(set(order)), 4)
        self.assertTrue(all(0 <= i < 6 for i in order))

    def test_mirror_turn1(self):
        mir = build_mirror_state(self.sim, self.tables, "test-battle-1",
                                 self._base_lines())
        self.assertTrue(mir["ok"], msg=str(mir["report"]))
        st = mir["state"]
        self.assertEqual(int(st.turn), 1)
        self.assertEqual(int(st.phase), 1)
        for slot in range(2):
            ti = int(st.active_slots[0][slot])
            self.assertEqual(int(st.mons[0][ti].cfg.species_id),
                             int(self.pool[0][slot]["species_id"]))

    def test_disabled_move_and_switch_mapping(self):
        mir = build_mirror_state(self.sim, self.tables, "test-battle-2",
                                 self._base_lines())
        self.assertTrue(mir["ok"])
        state = mir["state"]
        # 找一隻第一槽有 explicit target 招的隊伍；直接用 pool[0] 第 0 隻
        req = self._request_for_state(state)
        ti0 = int(state.active_slots[0][0])
        mon0 = state.mons[0][ti0]
        mids0 = [int(mon0.cfg.moves[k]) for k in range(4)
                 if int(mon0.cfg.moves[k]) > 0]
        tgt_cls = [self.tables.move_target.get(m, "") for m in mids0]
        choosable = [k for k, c in enumerate(tgt_cls)
                     if c in ("normal", "any", "adjacentfoe")]
        self.assertTrue(choosable, msg=f"moves targets={tgt_cls}")
        k0 = choosable[0]
        agent = self._agent(FakePolicy(cls0=k0, cls1=0))
        # 第一槽挑 k0、第二槽挑 class 0；target head 指向 rel2 (foe slot0)
        choice, info = choose_move_choice(agent, req,
                                          self._base_lines(),
                                          "test-battle-2")
        self.assertIsNotNone(choice, msg=str(info))
        self.assertIn("move ", choice)
        self.assertIn(" 1", choice)  # foe slot0 => targetLoc +1
        # 若 k0 被禁用 → 應改挑下一個合法 move class
        m0_txt = pr.to_id(self.names.moves[mids0[k0]])
        req2 = self._request_for_state(state, disabled=(m0_txt,))
        allowed, _ = allowed_classes_from_request(
            req2, state, 0, 0, self.tables, self.names)
        self.assertNotIn(k0, allowed)
        choice2, info2 = choose_move_choice(agent, req2,
                                            self._base_lines(),
                                            "test-battle-2")
        self.assertIsNotNone(choice2, msg=str(info2))
        self.assertNotIn(f"move {m0_txt}", choice2)
        # 換人：class 4+2 (team idx 2) → request side.pokemon 第 3 隻
        agent_sw = self._agent(FakePolicy(cls0=4 + 2, cls1=0))
        choice3, info3 = format_choice_from_actions(
            agent_sw, state, req,
            [{"kind": JOINT_SWITCH, "move_slot": 0, "target_side": 0xFF,
              "target_slot": 0xFF, "switch_team_idx": 2},
             {"kind": JOINT_MOVE, "move_slot": 0, "target_side": 0xFF,
              "target_slot": 0xFF, "switch_team_idx": 0}],
            active_slots=[0, 1])
        self.assertIsNotNone(choice3, msg=info3)
        self.assertTrue(choice3.startswith("switch 3"), msg=choice3)

    def test_ally_target_negative_loc(self):
        mir = build_mirror_state(self.sim, self.tables, "test-battle-3",
                                 self._base_lines())
        state = mir["state"]
        req = self._request_for_state(state)
        agent = self._agent(FakePolicy(cls0=0, cls1=0))
        # 把 slot0 設成 adjacentAlly 類招式（若隊伍有）或直接檢查負 loc
        acts = [
            {"kind": JOINT_MOVE, "move_slot": 0, "target_side": 0,
             "target_slot": 1, "switch_team_idx": 0},
            {"kind": JOINT_MOVE, "move_slot": 0, "target_side": 1,
             "target_slot": 1, "switch_team_idx": 0},
        ]
        # 若第一招不需目標，改用有目標的招 slot
        ti0 = int(state.active_slots[0][0])
        mon0 = state.mons[0][ti0]
        slots = [k for k in range(4)
                 if self.tables.move_target.get(
                     int(mon0.cfg.moves[k]), "") in (
                         "normal", "any", "adjacentally",
                         "adjacentallyorself", "adjacentfoe")]
        if not slots:
            self.skipTest("team0 slot0 has no choosable-target move")
        acts[0]["move_slot"] = slots[0]
        acts[1]["move_slot"] = slots[0]
        choice, reason = format_choice_from_actions(
            agent, state, req, acts, active_slots=[0])
        self.assertIsNotNone(choice, msg=reason)
        self.assertIn("-2", choice)   # ally slot1 -> -2
        self.assertIn(", pass", choice)

    def test_mega_choice_syntax(self):
        mir = build_mirror_state(self.sim, self.tables, "test-battle-4",
                                 self._base_lines())
        state = mir["state"]
        req = self._request_for_state(state)
        # set canMegaEvo on slot0 request active
        req["active"][0]["canMegaEvo"] = True
        agent = self._agent(FakePolicy(cls0=0, cls1=0, mega_mode="always"))
        choice, info = choose_move_choice(agent, req, self._base_lines(),
                                          "test-battle-4")
        self.assertIsNotNone(choice, msg=str(info))
        first = choice.split(", ")[0]
        self.assertTrue(first.startswith("move "), msg=choice)
        self.assertTrue(first.endswith(" mega"), msg=choice)
        # 第二槽無 canMegaEvo → 不應出現第二個 mega
        self.assertEqual(choice.count(" mega"), 1, msg=choice)
        # head threshold：logit 高於門檻才 mega；X/Y 後綴
        agent2 = self._agent(FakePolicy(
            cls0=0, cls1=0, mega_logits=(0.5, -5.0), mega_mode="head",
            mega_threshold=-2.0))
        req_x = self._request_for_state(state)
        req_x["active"][0].pop("canMegaEvo", None)
        req_x["active"][0]["canMegaEvoX"] = True
        choice2, info2 = choose_move_choice(agent2, req_x,
                                            self._base_lines(),
                                            "test-battle-4")
        self.assertIsNotNone(choice2, msg=str(info2))
        self.assertTrue(choice2.split(", ")[0].endswith(" megax"),
                        msg=choice2)

    def test_cts_fallback_without_showteam(self):
        # 無 showteam（對手拒絕 OTS）→ 我方用已知完整配置覆寫、policy 切 CTS
        s0 = [s["species"] for s in self.sets0]
        s1 = [s["species"] for s in self.sets1]
        lines = [
            "|player|p1|TesterA|1|1000",
            "|player|p2|TesterB|2|1000",
            "|gametype|doubles", "|gen|9",
            "|tier|[Gen 9 Champions] VGC 2026 Reg M-D",
            "|rated|", "|clearpoke",
        ]
        for sp in s0:
            lines.append(f"|poke|p1|{sp}, L50|")
        for sp in s1:
            lines.append(f"|poke|p2|{sp}, L50|")
        lines += [
            "|teampreview|4",
            "|teamsize|p1|4", "|teamsize|p2|4",
            "|start",
            f"|switch|p1a: {s0[0]}|{s0[0]}, L50|100/100",
            f"|switch|p1b: {s0[1]}|{s0[1]}, L50|100/100",
            f"|switch|p2a: {s1[0]}|{s1[0]}, L50|100/100",
            f"|switch|p2b: {s1[2]}|{s1[2]}, L50|100/100",
            "|turn|1",
        ]
        our_sets = meta_team_to_sets(self.pool[0], self.names)
        mir = build_mirror_state(self.sim, self.tables, "test-cts-1", lines,
                                 cts_our_sets=our_sets,
                                 our_side_key="p1")
        self.assertFalse(mir["is_ots"])
        self.assertTrue(mir["ok"], msg=str(mir["report"]))
        state = mir["state"]
        req = self._request_for_state(state)
        agent = self._agent(FakePolicy(cls0=0, cls1=0))
        agent.our_sets = our_sets
        agent.searcher = FakeSearcher()
        choice, info = choose_move_choice(agent, req, lines, "test-cts-1")
        self.assertIsNotNone(choice, msg=str(info))
        self.assertTrue(choice.startswith("move "), msg=choice)
        self.assertFalse(agent.policy.is_ots)
        self.assertEqual(agent.searcher.calls, [])

    def test_force_switch_and_team_preview(self):
        req = {
            "forceSwitch": [True, False],
            "side": {"id": "p1", "pokemon": [
                {"ident": "p1: A", "details": "A, L50", "active": True,
                 "condition": "0 fnt"},
                {"ident": "p1: B", "details": "B, L50", "active": True,
                 "condition": "50/100"},
                {"ident": "p1: C", "details": "C, L50", "active": False,
                 "condition": "80/100"},
                {"ident": "p1: D", "details": "D, L50", "active": False,
                 "condition": "0 fnt"},
                {"ident": "p1: E", "details": "E, L50", "active": False,
                 "condition": "60/100"},
            ]},
        }
        self.assertEqual(choose_force_switch(req), "switch 3")
        req["forceSwitch"] = [True, True]
        self.assertEqual(choose_force_switch(req), "switch 3, switch 5")
        # Both active fainted, only one living bench -> switch X, pass
        req_one = {
            "forceSwitch": [True, True],
            "side": {"id": "p1", "pokemon": [
                {"ident": "p1: A", "details": "A, L50", "active": True,
                 "condition": "0 fnt"},
                {"ident": "p1: B", "details": "B, L50", "active": True,
                 "condition": "0 fnt"},
                {"ident": "p1: C", "details": "C, L50", "active": False,
                 "condition": "80/100"},
                {"ident": "p1: D", "details": "D, L50", "active": False,
                 "condition": "0 fnt"},
            ]},
        }
        self.assertEqual(choose_force_switch(req_one), "switch 3, pass")
        req2 = dict(req)
        req2["forceSwitch"] = [False, True]
        self.assertEqual(choose_force_switch(req2), "switch 3")
        agent = self._agent(FakePolicy(), team_order=None)
        lines = self._base_lines()
        tp_req = {"teamPreview": True, "maxChosenTeamSize": 4,
                  "side": {"id": "p1", "pokemon": []}}
        choice = choose_team_preview(agent, tp_req, lines)
        self.assertTrue(choice.startswith("team "))
        digits = choice.split()[1]
        self.assertEqual(len(digits), 4)
        self.assertEqual(len(set(digits)), 4)
        agent2 = self._agent(FakePolicy(), team_order=[2, 0, 3, 1])
        self.assertEqual(choose_team_preview(agent2, tp_req, lines),
                         "team 3142")

    def test_team_preview_uses_poke_fallback(self):
        agent = self._agent(FakePolicy(), team_order=None)
        opp_species = [s["species"] for s in self.sets1]
        lines = [f"|poke|p2|{sp}, L50|" for sp in opp_species]
        tp_req = {"teamPreview": True, "maxChosenTeamSize": 4,
                  "side": {"id": "p1", "pokemon": []}}
        choice = choose_team_preview(agent, tp_req, lines)
        order = choose_team_order(self.pool[0], opp_species, 4,
                                  self.names)
        self.assertEqual(choice, "team " + "".join(str(i + 1)
                                                     for i in order))

    def test_updatesearch_joins_new_battle_room_once(self):
        cli = object.__new__(ShowdownClient)
        cli.verbose = False
        cli.joined_rooms = set()
        sent = []

        async def _send(text):
            sent.append(text)

        cli.send = _send
        line = ('|updatesearch|{"searching": [], "games": '
                '{"battle-gen9-abc": "Battle"}}')
        asyncio.run(cli._handle_global_line(line))
        asyncio.run(cli._handle_global_line(line))
        self.assertEqual(sent, ["|/join battle-gen9-abc"])
        line2 = ('|updatesearch|{"searching": [], "games": '
                 '{"battle-gen9-def": "Battle"}}')
        asyncio.run(cli._handle_global_line(line2))
        self.assertEqual(sent, ["|/join battle-gen9-abc",
                                "|/join battle-gen9-def"])


    def test_finished_battle_room_not_reopened_by_late_lines(self):
        cli = object.__new__(ShowdownClient)
        cli.cur_battle = None
        cli.finished_rooms = {"battle-gen9-old"}
        cli.joined_rooms = set()
        cli.verbose = False
        cli.send_room_cmd = lambda *a, **k: None
        asyncio.run(cli._handle_room_line(
            "battle-gen9-old", "|player|p1|MDBotVGC|1|1000"))
        self.assertIsNone(cli.cur_battle)

    def test_preview_search_integration_calls_helper(self):
        agent = self._agent(FakePolicy(), side=0)
        agent.preview_search = True
        agent.our_sets = self.sets0
        tp_req = {"teamPreview": True, "maxChosenTeamSize": 4}
        lines = [f"|showteam|p2|{self.packed1}"]
        with mock.patch("preview_search.choose_preview_simsearch",
                        return_value=[3, 2, 1, 0]) as mock_fn:
            choice = choose_team_preview(agent, tp_req, lines)
        self.assertTrue(mock_fn.called)
        self.assertEqual(choice, "team 4321")

    def test_preview_search_fallback_to_heuristic(self):
        agent = self._agent(FakePolicy(), side=0)
        agent.preview_search = True
        agent.our_sets = self.sets0
        tp_req = {"teamPreview": True, "maxChosenTeamSize": 4}
        lines = [f"|showteam|p2|{self.packed1}"]
        with mock.patch("preview_search.choose_preview_simsearch",
                        return_value=None):
            choice = choose_team_preview(agent, tp_req, lines)
        opp_species = [s["species"] for s in self.sets1]
        order = choose_team_order(self.pool[0], opp_species, 4,
                                  self.names, opp_sets=self.sets1)
        self.assertEqual(choice, "team " + "".join(
            str(i + 1) for i in order))

    def test_preview_cfgs_match_live_canonical_moves_and_spreads(self):
        cfgs = pv_search._dicts_to_cfgs(self.pool[0])
        for d, c in zip(self.pool[0], cfgs):
            mids = sorted(int(x) for x in (d.get("moves") or [])
                          if int(x) > 0)[:4]
            self.assertEqual(
                [int(c.moves[i]) for i in range(4)],
                mids + [0] * (4 - len(mids)))
        ordered = pv_search._ordered_cfgs(cfgs, [4, 2, 0, 1])
        self.assertEqual(
            [int(ordered[i].species_id) for i in range(4)],
            [int(cfgs[i].species_id) for i in (4, 2, 0, 1)])
        self.assertEqual([int(ordered[i].species_id)
                          for i in (4, 5)], [0, 0])
        # Opponent preprocessing must canonicalize moves and use the same
        # special-aware/default spread as live mirror.
        sets = [{
            "species": "Salamence", "ability": "Intimidate", "item": "",
            "moves": ["Draco Meteor", "Flamethrower", "Tailwind",
                      "Protect"],
            "nature": "Timid", "evs": None, "ivs": None, "level": 50,
        }]
        ocfgs = pv_search._opponent_cfgs(sets, self.tables)
        c0 = ocfgs[0]
        mids = sorted(self.tables.move_id(m) for m in sets[0]["moves"])
        self.assertEqual([int(c0.moves[i]) for i in range(4)], mids)
        self.assertEqual([int(x) for x in c0.evs],
                         [2, 0, 0, 32, 0, 32])

    def test_team_order_override_beats_preview_search(self):
        agent = self._agent(FakePolicy(), side=0)
        agent.team_order = [3, 2, 1, 0]
        agent.preview_search = True
        agent.our_sets = self.sets0
        tp_req = {"teamPreview": True, "maxChosenTeamSize": 4}
        lines = [f"|showteam|p2|{self.packed1}"]
        with mock.patch("preview_search.choose_preview_simsearch") as m:
            choice = choose_team_preview(agent, tp_req, lines)
        self.assertFalse(m.called)
        self.assertEqual(choice, "team 4321")

    def test_run_sim_game_restores_is_ots_on_exception(self):
        class BoomPolicy:
            def __init__(self):
                self.is_ots = False

            def choose_actions(self, *args, **kwargs):
                raise RuntimeError("boom")

        cfgs0 = pv_search._dicts_to_cfgs(self.pool[0])
        cfgs1 = pv_search._dicts_to_cfgs(self.pool[1])
        pol = BoomPolicy()
        with self.assertRaises(RuntimeError):
            pv_search._run_sim_game(self.sim, cfgs0, cfgs1, 123, pol, True)
        self.assertFalse(pol.is_ots)
        self.assertIsNone(pv_search.choose_preview_simsearch(
            None, [], [], max_choose=2))

    def test_mega_state_tracks_already_mega_evolved(self):
        lines = [
            "|-mega|p1a: Raichu|Raichu|Raichunite Y",
            "|-mega|p2b: Salamence|Salamence|Salamencite",
        ]
        used, done = mega_state_from_lines(lines, "p1")
        self.assertTrue(used)
        self.assertEqual(done, {"raichu"})
        used2, done2 = mega_state_from_lines(lines[:1], "p2")
        self.assertFalse(used2)
        self.assertEqual(done2, set())
        # After our side megad, a second request must not emit another mega
        # even if request still advertises canMegaEvo on another slot.
        mir = build_mirror_state(self.sim, self.tables, "test-mega-cap-2",
                                 self._base_lines())
        state = mir["state"]
        req = self._request_for_state(state)
        req["active"][0]["canMegaEvo"] = True
        req["active"][1]["canMegaEvo"] = True
        base_lines = self._base_lines()
        sp0 = self.sets0[0]["species"]
        used_lines = base_lines[:-1] + [
            f"|-mega|p1a: {sp0}|{sp0}|Tyranitarite", "|turn|1"]
        agent = self._agent(FakePolicy(cls0=0, cls1=0,
                                       mega_mode="always"))
        choice, info = choose_move_choice(agent, req, used_lines,
                                          "test-mega-cap-2")
        self.assertIsNotNone(choice, msg=str(info))
        self.assertEqual(choice.count(" mega"), 0, msg=choice)

    def test_mirror_fail_fallback_picks_enabled_move(self):
        agent = self._agent(FakePolicy(), team_order=None)
        req = {
            "active": [
                {"moves": [
                    {"move": "Protect", "id": "protect", "pp": 10},
                    {"move": "Hyper Voice", "id": "hypervoice", "pp": 10,
                     "target": "allAdjacentFoes"},
                ]},
                {"moves": [
                    {"move": "Protect", "id": "protect", "pp": 10},
                    {"move": "Draco Meteor", "id": "dracometeor", "pp": 5,
                     "target": "normal"},
                ]},
            ],
            "side": {"id": "p1", "pokemon": []},
        }
        ch = fallback_choice_from_request(agent, req)
        self.assertIsNotNone(ch)
        self.assertIn("hypervoice", ch)
        self.assertIn("dracometeor 1", ch)

    def test_fallback_single_alive_ignores_fainted_slot(self):
        agent = self._agent(FakePolicy(), team_order=None)
        req = {
            "active": [
                {"moves": [
                    {"move": "Leaf Storm", "id": "leafstorm", "pp": 5,
                     "target": "normal"},
                    {"move": "Protect", "id": "protect", "pp": 10},
                ]},
                {"moves": [
                    {"move": "Heat Wave", "id": "heatwave", "pp": 10,
                     "target": "allAdjacentFoes"},
                ]},
            ],
            "side": {"id": "p2", "pokemon": [
                {"ident": "p2: Venusaur", "details": "Venusaur, L50",
                 "condition": "46/100", "active": True},
                {"ident": "p2: Heatran", "details": "Heatran, L50",
                 "condition": "0 fnt", "active": True},
            ]},
        }
        ch = fallback_choice_from_request(agent, req)
        self.assertEqual(ch, "move leafstorm 1")
        req2 = dict(req)
        req2["active"] = [req["active"][0]]
        self.assertEqual(fallback_choice_from_request(agent, req2),
                         "move leafstorm 1")

    def test_live_choice_applies_tactical_stack(self):
        mir = build_mirror_state(self.sim, self.tables, "test-tactical-1",
                                 self._base_lines())
        state = mir["state"]
        req = self._request_for_state(state)
        pol = FakePolicy(cls0=0, cls1=0)
        pol.target_mode = "obs_blend"
        pol.tactical_scoring = True
        pol.greedy = True
        pol.tactical_weights = {
            "action_weight": 1.0, "def_features": False,
            "trigger_target_bias": 0.0, "mega_trigger_enabled": 0.0,
        }
        agent = self._agent(pol)
        calls = {"move": 0, "target": 0}

        def fake_comp(ids, floats, side, persp, slot, c, mid, st, tw,
                      cache=None):
            calls["move"] += 1
            return {"total": 20.0 if int(c) == 1 else 0.0}

        def fake_target(pol_, sim_, st_, side_, slot_, move_slot_, move_id_,
                        tgt_logits_, rng_, ids_, floats_, weights_,
                        ally_damage_penalty=None):
            calls["target"] += 1
            return 1, 0

        with mock.patch("mech.move_components", side_effect=fake_comp), \
                mock.patch("mech.pick_target_tactical",
                           side_effect=fake_target):
            choice, info = choose_move_choice(
                agent, req, self._base_lines(), "test-tactical-1")
        self.assertIsNotNone(choice, msg=str(info))
        self.assertGreater(calls["move"], 0)
        self.assertGreater(calls["target"], 0)
        ti0 = int(state.active_slots[0][0])
        mid1 = int(state.mons[0][ti0].cfg.moves[1])
        self.assertIn(f"move {pr.to_id(self.names.moves[mid1])}", choice)
        self.assertIn(" 1", choice)

    def test_live_agent_creates_searcher_from_config(self):
        agent = LiveAgent(
            self.sim, self.tables, self.names, FakePolicy(), self.pool[0],
            shallow_search_config={"payoff": "value"})
        self.assertIsNotNone(agent.searcher)
        self.assertIn("calls", agent.get_search_health())
        agent_off = LiveAgent(
            self.sim, self.tables, self.names, FakePolicy(), self.pool[0])
        self.assertIsNone(agent_off.searcher)
        self.assertEqual(agent_off.get_search_health(), {})

    def test_live_shallow_search_uses_request_legality_and_plain_base(self):
        mir = build_mirror_state(self.sim, self.tables, "test-live-search-1",
                                 self._base_lines())
        state = mir["state"]
        req = self._request_for_state(state)
        pol = FakePolicy(cls0=0, cls1=0)
        agent = self._agent(pol)
        agent.searcher = FakeSearcher()
        choice, info = choose_move_choice(
            agent, req, self._base_lines(), "test-live-search-1")
        self.assertIsNotNone(choice, msg=str(info))
        self.assertEqual(info["source"], "model_search")
        self.assertEqual(len(agent.searcher.calls), 1)
        allowed, team_idx, base_acts, mega_slots = agent.searcher.calls[0]
        self.assertEqual(len(allowed), 2)
        self.assertTrue(all(isinstance(x, set) for x in allowed))
        self.assertIsInstance(team_idx, set)
        self.assertTrue(team_idx)
        self.assertIsNotNone(base_acts)
        self.assertEqual(len(base_acts), 2)
        self.assertIsInstance(mega_slots, set)

    def _live_search_case(self, searcher):
        mir = build_mirror_state(self.sim, self.tables, "test-live-search-1",
                                 self._base_lines())
        state = mir["state"]
        req = self._request_for_state(state)
        pol = FakePolicy(cls0=0, cls1=0)
        agent = self._agent(pol)
        agent.searcher = searcher
        choice, info = choose_move_choice(
            agent, req, self._base_lines(), "test-live-search-1")
        self.assertIsNotNone(choice, msg=str(info))
        return choice, info, agent

    def test_live_search_exception_none_timeout_illegal_fall_back(self):
        for result, exc, err_sub in (
                ("passthrough", RuntimeError("boom"), "boom"),
                ("none", None, "rollout_timeout"),
                ("timeout", None, "timeout_fallback_plain"),
                ("illegal", None, "illegal_or_empty_candidate")):
            with self.subTest(result=result):
                s = FakeSearcher(result=result, exc=exc)
                choice, info, agent = self._live_search_case(s)
                self.assertTrue(choice.startswith("move "), msg=choice)
                self.assertNotEqual(info.get("source"), "model_search")
                if result == "passthrough":
                    self.assertIn(err_sub, info.get("search_error", ""))
                else:
                    self.assertIn(err_sub, info.get("search_error", ""))
                    self.assertIn("search_stats", info)

    def test_make_record_search_health_is_per_battle_delta_and_safe(self):
        agent = types.SimpleNamespace()
        cur = {"calls": 5, "searched": 4, "total_ms": 12.5,
               "rollout_timeouts": 1}
        agent.get_search_health = lambda: dict(cur)
        cli = types.SimpleNamespace(
            agent=agent, format_title="t", format_id="f",
            username="u", model_label="m")
        sess = BattleSession("battle-delta-1", cli)
        cur.update({"calls": 8, "searched": 7, "total_ms": 20.5,
                    "rollout_timeouts": 2})
        rec = sess.make_record()
        self.assertEqual(rec["bot"]["search_health"]["calls"], 3)
        self.assertEqual(rec["bot"]["search_health"]["searched"], 3)
        self.assertEqual(rec["bot"]["search_health"]["rollout_timeouts"], 1)
        self.assertAlmostEqual(rec["bot"]["search_health"]["total_ms"], 8.0,
                               places=3)
        # Legacy/mock agent without get_search_health must not crash.
        cli2 = types.SimpleNamespace(
            agent=types.SimpleNamespace(), format_title="t",
            format_id="f", username="u", model_label="m")
        sess2 = BattleSession("battle-delta-2", cli2)
        self.assertEqual(sess2.make_record()["bot"]["search_health"], {})

    def test_play_load_search_config_file_and_json_string(self):
        path = os.path.join(REPO, "deploy", "expectimax", "search_configs",
                            "rollout4_sampled.json")
        cfg = _load_search_config(path)
        self.assertEqual(cfg.get("payoff"), "rollout")
        self.assertEqual(_load_search_config('{"payoff":"value"}'),
                         {"payoff": "value"})
        self.assertIsNone(_load_search_config(None))
        self.assertIsNone(_load_search_config(""))

    def test_format_rejects_self_target_ally_only_move(self):
        import tactic_matrix as tm
        st, _check = tm._build_state(self.sim, tm.sc_helping_hand)
        agent = self._agent(FakePolicy())
        acts = [
            {"kind": JOINT_MOVE, "move_slot": 0,
             "target_side": 0, "target_slot": 0,
             "mega": 0, "tera": 0, "switch_team_idx": 0},
            {"kind": JOINT_MOVE, "move_slot": 0,
             "target_side": 1, "target_slot": 0,
             "mega": 0, "tera": 0, "switch_team_idx": 0},
        ]
        choice, reason = format_choice_from_actions(
            agent, st, {}, acts, active_slots=[0, 1])
        self.assertIsNone(choice)
        self.assertEqual(reason, "slot0_self_target")
        acts[0]["target_slot"] = 1
        choice2, reason2 = format_choice_from_actions(
            agent, st, {}, acts, active_slots=[0, 1])
        self.assertIsNotNone(choice2, msg=reason2)
        self.assertIn("helpinghand -2", choice2)

    def test_fallback_recharge_pseudo_move_gets_target(self):
        agent = self._agent(FakePolicy(), team_order=None)
        req = {
            "active": [
                {"moves": [{"move": "Recharge", "id": "recharge",
                            "pp": 1, "maxpp": 1}]},
                {"moves": [{"move": "Heat Wave", "id": "heatwave",
                            "pp": 10, "target": "allAdjacentFoes"}]},
            ],
            "side": {"id": "p1", "pokemon": []},
        }
        ch = fallback_choice_from_request(agent, req)
        self.assertIsNotNone(ch)
        self.assertIn("move recharge 1", ch)
        self.assertIn("move heatwave", ch)

    def test_single_mega_suffix_never_duplicated(self):
        mir = build_mirror_state(self.sim, self.tables, "test-mega-cap-1",
                                 self._base_lines())
        state = mir["state"]
        req = self._request_for_state(state)
        req["active"][0]["canMegaEvo"] = True
        req["active"][1]["canMegaEvo"] = True
        agent = self._agent(FakePolicy(cls0=0, cls1=0, mega_mode="always"))
        acts = [{"kind": JOINT_MOVE, "move_slot": 0,
                 "target_side": 1, "target_slot": 0,
                 "mega": 1, "tera": 0, "switch_team_idx": 0}
                for _ in range(2)]
        choice, reason = format_choice_from_actions(
            agent, state, req, acts, active_slots=[0, 1])
        self.assertIsNotNone(choice, msg=reason)
        self.assertEqual(choice.count(" mega"), 1, msg=choice)
        choice2, info2 = choose_move_choice(agent, req, self._base_lines(),
                                             "test-mega-cap-1")
        self.assertIsNotNone(choice2, msg=str(info2))
        self.assertEqual(choice2.count(" mega"), 1, msg=choice2)

    def test_team_preview_passes_ots_sets(self):
        agent = self._agent(FakePolicy(), team_order=None)
        lines = self._base_lines()
        tp_req = {"teamPreview": True, "maxChosenTeamSize": 4,
                  "side": {"id": "p1", "pokemon": []}}
        choice = choose_team_preview(agent, tp_req, lines)
        opp_sets = pr.unpack_showteam(self.packed1)
        order = choose_team_order(
            self.pool[0], [s["species"] for s in opp_sets], 4, self.names,
            opp_sets=opp_sets)
        self.assertEqual(choice, "team " + "".join(str(i + 1)
                                                     for i in order))

    def test_fakeout_threat_target_and_mega_preserve(self):
        our_sets = meta_team_to_sets(
            assign_ev_spreads(self.pool[382], self.names), self.names)
        packed_our = team_to_packed(self.pool[382], self.names)
        opp_packed = (
            "Salamence||Salamencite|Intimidate|Protect,Tailwind,DracoMeteor,"
            "HyperVoice|Modest||F|||50|]Incineroar||SitrusBerry|Intimidate|"
            "FakeOut,PartingShot,FlareBlitz,Taunt|Careful||F|||50|]"
            "Rillaboom||LifeOrb|GrassySurge|FakeOut,GrassyGlide,WoodHammer,"
            "HighHorsepower|Adamant||F|||50|]Basculegion||FocusSash|"
            "Adaptability|Protect,AquaJet,LastRespects,Liquidation|Adamant||"
            "M|||50|]Sneasler||WhiteHerb|Unburden|Protect,FakeOut,DireClaw,"
            "CloseCombat|Jolly||M|||50|]Floette-Eternal||Floettite|"
            "FlowerVeil|Moonblast,DrainingKiss,CalmMind,Protect|Modest||"
            "F|||50|")
        lines = [
            "|player|p1|TesterA|1|1000",
            "|player|p2|TesterB|2|1000",
            "|gametype|doubles", "|gen|9",
            "|tier|[Gen 9 Champions] VGC 2026 Reg M-D",
            "|rated|", "|clearpoke",
            f"|showteam|p1|{packed_our}",
            f"|showteam|p2|{opp_packed}",
            "|teamsize|p1|4", "|teamsize|p2|4", "|start",
            "|switch|p1a: Sneasler|Sneasler, L50, M|100/100",
            "|switch|p1b: Salamence|Salamence, L50, M|100/100",
            "|switch|p2a: Salamence|Salamence, L50, F|100/100",
            "|switch|p2b: Incineroar|Incineroar, L50, F|100/100",
            "|turn|1",
        ]
        mir = build_mirror_state(
            self.sim, self.tables, "test-heur-1", lines,
            cts_our_sets=our_sets, our_side_key="p1")
        self.assertTrue(mir["ok"], msg=str(mir["report"]))
        state = mir["state"]
        pol = FakePolicy()
        pol.target_mode = "obs_blend"
        pol.damage_weight = 1.0
        pol.greedy = True
        ids, floats = self.sim.encode(state, perspective=0, is_ots=True)
        snea_slot = 0 if int(state.mons[0][int(state.active_slots[0][0])]
                            .current_species_id) == 903 else 1
        snea_ti = int(state.active_slots[0][snea_slot])
        snea_moves = [int(state.mons[0][snea_ti].cfg.moves[k])
                      for k in range(4)]
        fo_slot = snea_moves.index(268)
        tlog = np.array([0.0, 0.0, 2.3619, 2.9075], dtype=np.float32)
        ts, tsl = pol._pick_target(
            self.sim, state, 0, snea_slot, fo_slot, 268, tlog,
            np.random.RandomState(0), ids, floats)
        self.assertEqual((ts, tsl), (1, 0))
        sala_slot = 1 - snea_slot
        sala_ti = int(state.active_slots[0][sala_slot])
        sala_moves = [int(state.mons[0][sala_ti].cfg.moves[k])
                      for k in range(4)]
        hv_slot = sala_moves.index(320)
        classes = [None, None]
        classes[sala_slot] = hv_slot
        mlog = np.zeros(2, dtype=np.float32)
        ma = np.zeros((2, 4), dtype=np.float32)
        pol.mega_mode = "prior"
        pol.mega_prob_threshold = 0.0
        res = select_mega_slots(
            pol, self.sim, state, 0, classes, {sala_slot}, mlog, ma,
            ids, floats, allowed_team_indices=None)
        self.assertEqual(res, {})
        sala_idx = None
        for ti in range(6):
            if int(state.mons[0][ti].cfg.species_id) == 373:
                sala_idx = ti
        res2 = select_mega_slots(
            pol, self.sim, state, 0, classes, {sala_slot}, mlog, ma,
            ids, floats, allowed_team_indices={sala_idx})
        self.assertEqual(res2, {sala_slot: 1})


    def test_fakeout_collision_retargets_other_foe(self):
        our_sets = meta_team_to_sets(
            assign_ev_spreads(self.pool[382], self.names), self.names)
        packed_our = team_to_packed(self.pool[382], self.names)
        opp_packed = (
            "Salamence||Salamencite|Intimidate|Protect,Tailwind,DracoMeteor,"
            "HyperVoice|Modest||F|||50|]Incineroar||SitrusBerry|Intimidate|"
            "FakeOut,PartingShot,FlareBlitz,Taunt|Careful||F|||50|]"
            "Rillaboom||LifeOrb|GrassySurge|FakeOut,GrassyGlide,WoodHammer,"
            "HighHorsepower|Adamant||F|||50|]Basculegion||FocusSash|"
            "Adaptability|Protect,AquaJet,LastRespects,Liquidation|Adamant||"
            "M|||50|]Sneasler||WhiteHerb|Unburden|Protect,FakeOut,DireClaw,"
            "CloseCombat|Jolly||M|||50|]Floette-Eternal||Floettite|"
            "FlowerVeil|Moonblast,DrainingKiss,CalmMind,Protect|Modest||"
            "F|||50|")
        lines = [
            "|player|p1|TesterA|1|1000",
            "|player|p2|TesterB|2|1000",
            "|gametype|doubles", "|gen|9",
            "|tier|[Gen 9 Champions] VGC 2026 Reg M-D",
            "|rated|", "|clearpoke",
            f"|showteam|p1|{packed_our}",
            f"|showteam|p2|{opp_packed}",
            "|teamsize|p1|4", "|teamsize|p2|4", "|start",
            "|switch|p1a: Sneasler|Sneasler, L50, M|100/100",
            "|switch|p1b: Rillaboom|Rillaboom, L50, M|100/100",
            "|switch|p2a: Salamence|Salamence, L50, F|100/100",
            "|switch|p2b: Incineroar|Incineroar, L50, F|100/100",
            "|turn|1",
        ]
        mir = build_mirror_state(
            self.sim, self.tables, "test-heur-2", lines,
            cts_our_sets=our_sets, our_side_key="p1")
        self.assertTrue(mir["ok"], msg=str(mir["report"]))
        state = mir["state"]
        pol = FakePolicy()
        pol.target_mode = "obs_blend"
        pol.damage_weight = 1.0
        pol.greedy = True
        ids, floats = self.sim.encode(state, perspective=0, is_ots=True)
        acts = []
        for slot in (0, 1):
            ti = int(state.active_slots[0][slot])
            mvs = [int(state.mons[0][ti].cfg.moves[k]) for k in range(4)]
            acts.append({"kind": JOINT_MOVE, "move_slot": mvs.index(268),
                         "target_side": 1, "target_slot": 0,
                         "mega": 0, "tera": 0, "switch_team_idx": 0})
        tlog = np.zeros((2, 4), dtype=np.float32)
        resolve_fakeout_collision(
            pol, self.sim, state, 0, acts, tlog,
            np.random.RandomState(0), ids, floats)
        self.assertEqual(acts[0]["target_slot"], 0)
        self.assertEqual((acts[1]["target_side"], acts[1]["target_slot"]),
                         (1, 1))


    def test_preview_aerilate_salamence_avoids_grass_lead(self):
        with open(os.path.join(REPO, "data", "static", "custom_teams",
                               "team382_raichu_fakeout.json"),
                  encoding="utf-8") as fp:
            custom = json.load(fp)
        opp = (
            "Salamence||Salamencite|Intimidate|Protect,Tailwind,DracoMeteor,"
            "HyperVoice|Modest||F|||50|]Incineroar||SitrusBerry|Intimidate|"
            "FakeOut,PartingShot,FlareBlitz,Taunt|Careful||F|||50|]"
            "Rillaboom||LifeOrb|GrassySurge|FakeOut,GrassyGlide,WoodHammer,"
            "HighHorsepower|Adamant||F|||50|]Basculegion||FocusSash|"
            "Adaptability|Protect,AquaJet,LastRespects,Liquidation|Adamant||"
            "M|||50|]Sneasler||WhiteHerb|Unburden|Protect,FakeOut,DireClaw,"
            "CloseCombat|Jolly||M|||50|]Floette-Eternal||Floettite|"
            "FlowerVeil|Moonblast,DrainingKiss,CalmMind,Protect|Modest||"
            "F|||50|")
        opp_sets = pr.unpack_showteam(opp)
        team = assign_ev_spreads(custom, self.names)
        order = choose_team_order(
            team, [x["species"] for x in opp_sets], 4, self.names,
            opp_sets=opp_sets)
        chosen = [self.names.species.get((int(team[i]["species_id"]),
                                          int(team[i].get("forme_id", 0))))
                  for i in order]
        self.assertIn("Rillaboom", chosen)
        self.assertIn("Raichu", chosen[:2])
        self.assertNotEqual(set(chosen[:2]), {"Sneasler", "Rillaboom"})


    def test_ally_target_not_driven_by_damage_but_remains_legal(self):
        mir = build_mirror_state(self.sim, self.tables, "test-ally-dmg",
                                 self._base_lines())
        self.assertTrue(mir["ok"], msg=str(mir["report"]))
        state = mir["state"]
        pol = FakePolicy()
        pol.target_mode = "obs_blend"
        pol.damage_weight = 1.0
        pol.greedy = True
        ids, floats = self.sim.encode(state, perspective=0, is_ots=True)
        ti = int(state.active_slots[0][0])
        mon = state.mons[0][ti]
        mvs = [int(mon.cfg.moves[k]) for k in range(4)]
        chosen = None
        for k, mid in enumerate(mvs):
            cls = pol.move_targets.get(mid, "")
            if cls not in ("normal", "adjacentfoe"):
                continue
            # try each until we find a damaging move in moves table
            from policy import load_obs_tables
            mt = load_obs_tables()[0].get(mid)
            if mt and mt[1] != 2 and mt[2] > 0:
                chosen = (k, mid)
                break
        if chosen is None:
            self.skipTest("no damaging target move on slot0")
        k, mid = chosen
        # Equal target logits: ally must not win via damage heuristic
        tlog = np.array([0.0, 0.0, 0.0, 0.0], dtype=np.float32)
        ts, tsl = pol._pick_target(
            self.sim, state, 0, 0, k, mid, tlog,
            np.random.RandomState(0), ids, floats)
        self.assertEqual(ts, 1, msg="ally won without target-logit support")
        # But intentional ally-target tactic remains legal when target head
        # strongly prefers the ally (e.g. 點火 / sacrifice line).
        tlog_ally = np.array([0.0, 10.0, 0.0, 0.0], dtype=np.float32)
        ts2, tsl2 = pol._pick_target(
            self.sim, state, 0, 0, k, mid, tlog_ally,
            np.random.RandomState(0), ids, floats)
        self.assertEqual(ts2, 0, msg="ally target was hard-banned")
        self.assertEqual(tsl2, 1, msg="ally target must be partner slot")

    def _cfgs_for_team(self, team_dicts):
        sets = meta_team_to_sets(team_dicts, self.names)
        return r2s.team_from_sets(sets, self.tables,
                                  infer_stat_points_flag=True)

    def test_helping_hand_joint_coordination_with_protect_partner(self):
        # Pick any pool team with Helping Hand and Protect on different mons.
        found = None
        for team in self.pool:
            hh_i = [i for i, d in enumerate(team)
                    if 286 in [int(x) for x in d.get("moves", [])]]
            pr_i = [i for i, d in enumerate(team)
                    if 182 in [int(x) for x in d.get("moves", [])]]
            for hi in hh_i:
                for pi in pr_i:
                    if hi != pi:
                        found = (team, hi, pi)
                        break
                if found:
                    break
            if found:
                break
        self.assertIsNotNone(found, "no HH+Protect pool team")
        team, hi, pi = found
        cfg_a = self._cfgs_for_team(team)
        cfg_b = self._cfgs_for_team(self.pool[2])
        st = self.sim.reset(cfg_a, cfg_b, (hi, pi, 0, 1), seed=11)
        ids, floats = self.sim.encode(st, perspective=0, is_ots=True)
        mon_hh = st.mons[0][int(st.active_slots[0][0])]
        mon_pr = st.mons[0][int(st.active_slots[0][1])]
        hh_cls = [k for k in range(4)
                  if int(mon_hh.cfg.moves[k]) == 286][0]
        pr_cls = [k for k in range(4)
                  if int(mon_pr.cfg.moves[k]) == 182][0]
        # Pick a damaging alternative on the Helping Hand mon.
        from policy import load_obs_tables
        moves_tbl = load_obs_tables()[0]
        alt_cls = None
        for k in range(4):
            if k == hh_cls:
                continue
            mi = moves_tbl.get(int(mon_hh.cfg.moves[k]))
            if mi is not None and mi[1] != 2 and mi[2] > 0:
                alt_cls = k
                break
        self.assertIsNotNone(alt_cls)
        # Pick a damaging move on the Protect mon for the partner-attacks case.
        dmg_cls = None
        for k in range(4):
            if k == pr_cls:
                continue
            mi = moves_tbl.get(int(mon_pr.cfg.moves[k]))
            if mi is not None and mi[1] != 2 and mi[2] > 0:
                dmg_cls = k
                break
        self.assertIsNotNone(dmg_cls)
        allowed = [[0, 1, 2, 3], [0, 1, 2, 3]]
        policy = types.SimpleNamespace(
            tactical_scoring=True, greedy=True, target_mode="obs_blend",
            tactical_weights={"action_weight": 1.0, "helping_w": 0.6,
                              "def_features": True})

        class FakeMech:
            @staticmethod
            def move_components(ids_, floats_, side, persp, slot, move_slot,
                                mid, st_, weights, cache=None):
                if int(mid) != 286:
                    return {"total": 0.0}
                return {"total": 2.0 if float(weights.get("helping_w", 0.0))
                        > 0.0 else 0.0}

            @staticmethod
            def switch_bonus(*args, **kwargs):
                return 0.0

        def _scores(partner_protect):
            def side_effect(pol, sim, st_, side, slot, legal, row, ids_,
                            floats_):
                if slot == 0:
                    return {c: (4.0 if c == hh_cls else
                                (4.5 if c == alt_cls else 0.0))
                            for c in legal}
                return {c: ((5.0 if c == pr_cls else 0.0)
                            if partner_protect else
                            (5.0 if c == dmg_cls else 0.0))
                        for c in legal}
            return side_effect

        with mock.patch("policy.action_scores_with_heuristics",
                        side_effect=_scores(True)):
            chosen = choose_slot_classes(
                policy, self.sim, st, 0, allowed, np.zeros((2, 10)),
                ids, floats, mech_mod=FakeMech, tac_cache={})
        # Independent heads would pick [HH, Protect]; joint consistency sees
        # the partner is not attacking and re-scores HH without its tactical
        # bonus, choosing the damaging alternative instead.
        self.assertEqual(int(chosen[0]), int(alt_cls))
        self.assertEqual(int(chosen[1]), int(pr_cls))

        with mock.patch("policy.action_scores_with_heuristics",
                        side_effect=_scores(False)):
            chosen2 = choose_slot_classes(
                policy, self.sim, st, 0, allowed, np.zeros((2, 10)),
                ids, floats, mech_mod=FakeMech, tac_cache={})
        # Partner attacks: Helping Hand keeps its bonus and is preserved.
        self.assertEqual(int(chosen2[0]), int(hh_cls))
        self.assertEqual(int(chosen2[1]), int(dmg_cls))

    def test_fakeout_psychic_terrain_and_priority_block(self):
        # Find a pool team whose active lead can use Fake Out (268).
        user = None
        for team in self.pool:
            for i, d in enumerate(team):
                if 268 in [int(x) for x in d.get("moves", [])]:
                    user = (team, i)
                    break
            if user:
                break
        self.assertIsNotNone(user)
        team_a, fo_i = user
        cfg_a = self._cfgs_for_team(team_a)
        other = 1 if fo_i != 1 else 0
        from policy import _obs_active_index, _obs_mon_grounded
        cfg_b = None
        st = None
        ids = floats = None
        for opp_team in self.pool[:80]:
            cb = self._cfgs_for_team(opp_team)
            st_try = self.sim.reset(cfg_a, cb, (fo_i, other, 0, 1), seed=13)
            st_try.field.terrain = 3
            ids_try, floats_try = self.sim.encode(
                st_try, perspective=0, is_ots=False)
            fm_try = _obs_active_index(ids_try, 0, 1, 0)
            if (fm_try >= 0 and floats_try[fm_try * 28 + 0] > 0.0
                    and _obs_mon_grounded(ids_try, fm_try)):
                cfg_b, st, ids, floats = cb, st_try, ids_try, floats_try
                break
        self.assertIsNotNone(cfg_b, "no grounded opponent tail found")
        self.assertEqual(int(ids[224]), 3)
        fm = _obs_active_index(ids, 0, 1, 0)
        self.assertGreaterEqual(fm, 0)
        self.assertTrue(_obs_mon_grounded(ids, fm))
        self.assertTrue(obs_priority_blocked(ids, 0, 1, 0))
        # Queenly Majesty / Armor Tail side-wide ability blocks priority.
        ids2 = ids.copy()
        ids2[224] = 0  # no terrain
        ids2[fm * 17 + 2] = 214
        self.assertTrue(obs_priority_blocked(ids2, 0, 1, 0))
        ids2[fm * 17 + 2] = 296
        self.assertTrue(obs_priority_blocked(ids2, 0, 1, 0))
        # Grounded target under Psychic Terrain: Fake Out logit penalized.
        mon0 = st.mons[0][int(st.active_slots[0][0])]
        fo_cls = [k for k in range(4)
                  if int(mon0.cfg.moves[k]) == 268][0]
        row = np.zeros(10, dtype=np.float32)
        out = action_scores_with_heuristics(
            None, self.sim, st, 0, 0, [fo_cls], row, ids, floats)
        self.assertAlmostEqual(float(out[fo_cls]), -3.0)
        # Ungrounded target (Flying type) is not blocked by Psychic Terrain.
        ids3 = ids.copy()
        ids3[fm * 17 + 15] = 9
        ids3[fm * 17 + 16] = 9
        self.assertFalse(obs_priority_blocked(ids3, 0, 1, 0))
        out3 = action_scores_with_heuristics(
            None, self.sim, st, 0, 0, [fo_cls], row, ids3, floats)
        self.assertAlmostEqual(float(out3[fo_cls]), 0.0)


if __name__ == "__main__":
    unittest.main(verbosity=2)
