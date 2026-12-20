#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""test_replay_to_sim.py — replay_to_sim.py 離線測試（不依賴網路/raw 資料）

使用合成 OTS log fixture（合法 staticdb 物種；Sim(ruleset=False) 避開
賽季 mask 對測試招式/特性的限制）驗證：
  - 完整重播 + 擊倒替換（apply/commit、active slot 切換、HP 驗證）
  - HP 百分比交叉驗證（嚴格容差 → stopped；大容差 → 略過）
  - CTS 無 showteam 略過、outcome_match 判定
  - MonConfig 建構（evs None → assume_evs、tera、nature、gender）
  - Mega 形態以 species_id 回查 team index
  - build_choice 目標映射（含 adjacentAlly 目標）
  - summarize_sim 讀 .jsonl.gz
  - parse_replay `-anim` 補蓄力招目標

執行：python data/scripts/test_replay_to_sim.py
"""
from __future__ import annotations

import gzip
import io
import json
import os
import sys
import tempfile
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
REPO_ROOT = os.path.abspath(os.path.join(HERE, os.pardir, os.pardir))
for p in (HERE, REPO_ROOT):
    if p not in sys.path:
        sys.path.insert(0, p)

import parse_replay as pr  # noqa: E402
import replay_to_sim as r2s  # noqa: E402
from bindings import Sim, JointChoice, TEAM_SIZE  # noqa: E402
from bindings.sim import JOINT_MOVE  # noqa: E402

OTS_HEADER = """|gametype|doubles
|player|p1|Alice|1|1700
|player|p2|Bob|2|1650
|gen|9
|tier|[Gen 9 Champions] VGC 2026 Reg M-D (Bo3)
|rated|
|clearpoke
|poke|p1|Garchomp, L50, M|
|poke|p1|Incineroar, L50, M|
|poke|p2|Pikachu, L50, M|
|poke|p2|Sableye, L50, M|
|poke|p2|Rillaboom, L50, M|
|teampreview|4
|showteam|p1|Garchomp|||SandVeil|DragonClaw,Protect|Adamant||M|||50|]Incineroar|||Intimidate|Protect,Tackle|Adamant||M|||50|
|showteam|p2|Pikachu|||Static|Protect,Tackle|Timid||M|||50|]Sableye|||KeenEye|Protect,Tackle|Careful||M|||50|]Rillaboom|||Overgrow|Protect,Tackle|Adamant||M|||50|
|start
|switch|p1a: Garchomp|Garchomp, L50, M|100/100
|switch|p1b: Incineroar|Incineroar, L50, M|100/100
|switch|p2a: Pikachu|Pikachu, L50, M|100/100
|switch|p2b: Sableye|Sableye, L50, M|100/100
"""

OTS_FULL = OTS_HEADER + """|turn|1
|move|p1a: Garchomp|Dragon Claw|p2a: Pikachu
|-damage|p2a: Pikachu|0 fnt
|faint|p2a: Pikachu
|move|p1b: Incineroar|Protect|p1b: Incineroar
|-singleturn|p1b: Incineroar|Protect
|move|p2b: Sableye|Protect|p2b: Sableye
|-singleturn|p2b: Sableye|Protect
|upkeep
|switch|p2a: Rillaboom|Rillaboom, L50, M|100/100
|turn|2
|move|p1a: Garchomp|Protect|p1a: Garchomp
|-singleturn|p1a: Garchomp|Protect
|move|p1b: Incineroar|Protect|p1b: Incineroar
|-singleturn|p1b: Incineroar|Protect
|move|p2a: Rillaboom|Protect|p2a: Rillaboom
|-singleturn|p2a: Rillaboom|Protect
|move|p2b: Sableye|Protect|p2b: Sableye
|-singleturn|p2b: Sableye|Protect
|upkeep
"""

CTS_LOG = """|player|p1|Carol|1|1600
|player|p2|Dave|2|1550
|gen|9
|tier|[Gen 9 Champions] VGC 2026 Reg M-D
|rated|
|clearpoke
|poke|p1|Garchomp, L50, M|
|poke|p2|Gholdengo, L50, G|
|start
|switch|p1a: Garchomp|Garchomp, L50, M|100/100
|switch|p2a: Gholdengo|Gholdengo, L50, G|100/100
|turn|1
|move|p1a: Garchomp|Earthquake|p2a: Gholdengo
|-immune|p2a: Gholdengo
|move|p2a: Gholdengo|Make It Rain|p1a: Garchomp
|-damage|p1a: Garchomp|55/100
|upkeep
|win|Dave
"""


def make_parsed(log, rid="test-ots-1"):
    rec = {"id": rid, "format": "fmt", "formatid": "fmt",
           "rating": 1700, "log": log}
    return pr.parse_replay_record(rec)


class TestReplayToSim(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tables = r2s.StaticTables()
        cls.sim = Sim(ruleset=False)

    @classmethod
    def tearDownClass(cls):
        cls.sim.shutdown()

    def test_ots_full_replay_and_replacement(self):
        parsed = make_parsed(OTS_FULL)
        rep = r2s.simulate_replay(parsed, self.sim, self.tables,
                                  keep_state=True)
        self.assertEqual(rep["status"], "ok", rep["reason"])
        self.assertEqual(rep["turns_simulated"], 2)
        self.assertEqual(rep["turns_total"], 2)
        self.assertEqual(rep["warnings"], [])
        self.assertIsNone(rep["winner_sim"])
        self.assertIsNone(rep["winner_log"])
        self.assertIsNone(rep["outcome_match"])
        st = rep["state"]
        # p2a Pikachu(0) fainted → 替換為 Rillaboom(team idx 2)
        self.assertEqual(int(st.active_slots[1][0]), 2)
        self.assertEqual(int(st.mons[1][0].hp), 0)
        self.assertEqual(int(st.turn), 3)

    def test_winner_outcome_mismatch_on_forfeit(self):
        parsed = make_parsed(OTS_FULL + "|win|Alice\n")
        rep = r2s.simulate_replay(parsed, self.sim, self.tables)
        self.assertEqual(rep["status"], "ok")
        self.assertEqual(rep["winner_log"], "p1")
        self.assertIsNone(rep["winner_sim"])
        self.assertIs(rep["outcome_match"], False)

    def test_hp_mismatch_stops_strict_and_tolerates(self):
        log = OTS_HEADER + """|turn|1
|move|p1a: Garchomp|Protect|p1a: Garchomp
|-singleturn|p1a: Garchomp|Protect
|-damage|p1a: Garchomp|50/100
|upkeep
"""
        parsed = make_parsed(log)
        rep = r2s.simulate_replay(parsed, self.sim, self.tables)
        self.assertEqual(rep["status"], "stopped")
        self.assertIn("hp mismatch", rep["reason"])
        self.assertIn("sim=100 log=50", rep["reason"])
        rep2 = r2s.simulate_replay(parsed, self.sim, self.tables,
                                   hp_tolerance=100)
        self.assertEqual(rep2["status"], "ok")
        self.assertEqual(rep2["turns_simulated"], 1)

    def test_cts_without_showteam_skipped(self):
        parsed = make_parsed(CTS_LOG, rid="test-cts-1")
        rep = r2s.simulate_replay(parsed, self.sim, self.tables)
        self.assertEqual(rep["status"], "no_showteam")
        self.assertIn("showteam", rep["reason"])
        self.assertEqual(rep["turns_simulated"], 0)

    def test_mon_config_from_set(self):
        base = {"species": "Pikachu", "item": "", "ability": "Static",
                "moves": ["Protect", "Tackle"], "nature": "Timid",
                "level": 50, "gender": "F", "tera_type": None}
        s = dict(base, evs=None, ivs=None)
        cfg = r2s.mon_config_from_set(s, self.tables,
                                      assume_evs=(1, 2, 3, 4, 5, 6))
        self.assertEqual(list(cfg.evs), [1, 2, 3, 4, 5, 6])
        self.assertEqual(list(cfg.ivs), [31] * 6)
        self.assertEqual(cfg.gender, 2)
        self.assertEqual(cfg.tera_type, 0)
        self.assertEqual(cfg.level, 50)
        self.assertEqual(cfg.moves[0], self.tables.move_id("Protect"))
        self.assertEqual(cfg.moves[1], self.tables.move_id("Tackle"))
        self.assertEqual(cfg.moves[2], 0)
        # 有明確 evs/tera 時照用
        s2 = dict(base, evs=[32, 0, 0, 0, 0, 0], ivs=[31] * 6,
                  tera_type="Fairy")
        cfg2 = r2s.mon_config_from_set(s2, self.tables)
        self.assertEqual(list(cfg2.evs), [32, 0, 0, 0, 0, 0])
        self.assertEqual(cfg2.tera_type, self.tables.type_id("Fairy"))
        self.assertEqual(cfg2.gender, 2)

    def test_team_index_species_mega_by_species_id(self):
        sets = [{"species": "Raichu"}, {"species": "Gholdengo"}]
        self.assertEqual(
            r2s._team_index_for_species("Raichu-Mega-Y", sets, self.tables), 0)
        self.assertEqual(
            r2s._team_index_for_species("Gholdengo", sets, self.tables), 1)
        self.assertIsNone(
            r2s._team_index_for_species("MissingNo", sets, self.tables))

    def test_build_choice_targets_including_adjacent_ally(self):
        sets_p1 = [
            {"species": "Garchomp", "item": "", "ability": "SandVeil",
             "moves": ["DragonClaw", "Protect"], "nature": "Adamant",
             "level": 50, "gender": "M"},
            {"species": "Incineroar", "item": "", "ability": "Intimidate",
             "moves": ["HelpingHand", "Protect"], "nature": "Adamant",
             "level": 50, "gender": "M"},
        ]
        sets_p2 = [
            {"species": "Pikachu", "item": "", "ability": "Static",
             "moves": ["Protect", "Tackle"], "nature": "Timid",
             "level": 50, "gender": "M"},
            {"species": "Sableye", "item": "", "ability": "KeenEye",
             "moves": ["Protect", "Tackle"], "nature": "Careful",
             "level": 50, "gender": "M"},
        ]
        sets_by_side = {"p1": sets_p1, "p2": sets_p2}
        ta = r2s.team_from_sets(sets_p1, self.tables)
        tb = r2s.team_from_sets(sets_p2, self.tables)
        st = self.sim.reset(ta, tb, (0, 1, 0, 1), seed=7)
        turn = {"actions": [
            {"kind": "move", "side": "p1", "pos": "a", "actor": "p1a: Garchomp",
             "move": "Dragon Claw", "target": "p2a: Pikachu",
             "target_side": "p2", "target_pos": "a"},
            {"kind": "move", "side": "p1", "pos": "b",
             "actor": "p1b: Incineroar", "move": "Helping Hand",
             "target": "p1a: Garchomp", "target_side": "p1",
             "target_pos": "a"},
        ]}
        choice, errors, warnings = r2s.build_choice(
            turn, st, sets_by_side, self.tables)
        self.assertEqual(errors, [])
        self.assertEqual(warnings, [])
        a = choice.act[0][0]
        self.assertEqual(a.kind, JOINT_MOVE)
        self.assertEqual((a.target_side, a.target_slot), (1, 0))
        b = choice.act[0][1]
        self.assertEqual(b.kind, JOINT_MOVE)
        self.assertEqual((b.target_side, b.target_slot), (0, 0))

    def test_summarize_gz_jsonl(self):
        with tempfile.TemporaryDirectory() as td:
            path = os.path.join(td, "replays-test.jsonl.gz")
            with gzip.open(path, "wt", encoding="utf-8") as fp:
                fp.write(json.dumps({"id": "ots-1", "format": "fmt",
                                     "formatid": "fmt", "rating": 1700,
                                     "log": OTS_FULL}) + "\n")
                fp.write(json.dumps({"id": "cts-1", "format": "fmt",
                                     "formatid": "fmt", "rating": 1600,
                                     "log": CTS_LOG}) + "\n")
            stats = r2s.summarize_sim([path], sim=self.sim)
            self.assertEqual(stats["games"], 2)
            self.assertEqual(stats["ots"], 1)
            self.assertEqual(stats["no_showteam"], 1)
            self.assertEqual(stats["ok"], 1)
            self.assertEqual(stats["stopped"], 0)
            self.assertEqual(stats["turns_simulated"], 2)
            self.assertEqual(stats["turns_total"], 2)

    def test_parse_anim_fills_still_move_target(self):
        log = OTS_HEADER + """|turn|1
|move|p2b: Sableye|Tackle||[still]
|-anim|p2b: Sableye|Tackle|p1a: Garchomp
|upkeep
"""
        p = pr.parse_log(log)
        act = p["turns"][0]["actions"][0]
        self.assertEqual(act["move"], "Tackle")
        self.assertEqual(act["target"], "p1a: Garchomp")
        self.assertEqual((act["target_side"], act["target_pos"]), ("p1", "a"))


    def test_on_turn_callback_snapshots(self):
        parsed = make_parsed(OTS_FULL)
        seen = []
        rep = r2s.simulate_replay(parsed, self.sim, self.tables,
                                  on_turn=seen.append)
        self.assertEqual(rep["status"], "ok", rep["reason"])
        self.assertEqual([r["turn"] for r in seen], [1, 2])
        self.assertEqual([r["rc"] for r in seen], [0, 0])
        self.assertEqual(int(seen[0]["state_before"].turn), 1)
        self.assertEqual(int(seen[1]["state_before"].turn), 2)
        a = seen[0]["actions"][0][0]
        self.assertEqual(a["kind"], JOINT_MOVE)
        self.assertEqual((a["target_side"], a["target_slot"]), (1, 0))
        # 快照在 step 後不被覆寫
        self.assertEqual(int(seen[0]["state_before"].turn), 1)

    def test_resync_hp_and_forced_faint_replacement(self):
        log = OTS_HEADER + """|turn|1
|move|p1a: Garchomp|Dragon Claw|p2a: Pikachu
|-damage|p2a: Pikachu|50/100
|move|p1b: Incineroar|Protect|p1b: Incineroar
|-singleturn|p1b: Incineroar|Protect
|move|p2a: Pikachu|Tackle|p1a: Garchomp
|move|p2b: Sableye|Protect|p2b: Sableye
|-singleturn|p2b: Sableye|Protect
|upkeep
|turn|2
|move|p1a: Garchomp|Dragon Claw|p2a: Pikachu
|-damage|p2a: Pikachu|0 fnt
|faint|p2a: Pikachu
|move|p1b: Incineroar|Protect|p1b: Incineroar
|-singleturn|p1b: Incineroar|Protect
|move|p2b: Sableye|Protect|p2b: Sableye
|-singleturn|p2b: Sableye|Protect
|upkeep
|switch|p2a: Rillaboom|Rillaboom, L50, M|100/100
"""
        parsed = make_parsed(log)
        strict = r2s.simulate_replay(parsed, self.sim, self.tables)
        self.assertEqual(strict["status"], "stopped")
        self.assertIn("hp mismatch", strict["reason"])
        rep = r2s.simulate_replay(parsed, self.sim, self.tables,
                                  hp_tolerance=100, resync=True,
                                  keep_state=True)
        self.assertEqual(rep["status"], "ok", rep["reason"])
        self.assertEqual(rep["turns_simulated"], 2)
        st = rep["state"]
        # Pikachu(0) 擊倒（resync 對齊 log）→ 替換 Rillaboom（team idx 2）
        self.assertEqual(int(st.active_slots[1][0]), 2)
        self.assertEqual(int(st.mons[1][0].hp), 0)

    def test_resync_pivot_switch_not_faint(self):
        header = OTS_HEADER.replace(
            "Sableye|||KeenEye|Protect,Tackle",
            "Sableye|||KeenEye|Protect,FlipTurn")
        log = header + """|turn|1
|move|p1a: Garchomp|Dragon Claw|p2a: Pikachu
|-damage|p2a: Pikachu|50/100
|move|p1b: Incineroar|Protect|p1b: Incineroar
|-singleturn|p1b: Incineroar|Protect
|move|p2a: Pikachu|Tackle|p1a: Garchomp
|move|p2b: Sableye|Flip Turn|p1a: Garchomp
|switch|p2b: Rillaboom|Rillaboom, L50, M|100/100|[from] move: Flip Turn
|upkeep
|win|Alice
"""
        parsed = make_parsed(log)
        reps = parsed["replacements"]
        self.assertEqual(len(reps), 1)
        self.assertTrue(reps[0].get("pivot"))
        self.assertEqual(reps[0]["after_turn"], 1)
        self.assertEqual(reps[0].get("from"), "[from] move: Flip Turn")
        rep = r2s.simulate_replay(parsed, self.sim, self.tables,
                                  hp_tolerance=100, resync=True,
                                  keep_state=True)
        self.assertEqual(rep["status"], "ok", rep["reason"])
        st = rep["state"]
        # p2b 換入 Rillaboom(2)；Sableye(1) 未死（不是擊倒替換）
        self.assertEqual(int(st.active_slots[1][1]), 2)
        self.assertEqual(int(st.mons[1][1].hp),
                         int(st.mons[1][1].max_hp))
        self.assertEqual(int(st.mons[1][1].volatile_flags) & (1 << 63), 0)


if __name__ == "__main__":
    unittest.main(verbosity=2)
