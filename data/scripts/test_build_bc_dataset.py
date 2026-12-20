#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""test_build_bc_dataset.py — build_bc_dataset.py 離線測試（不依賴網路/raw）

使用合成 OTS log fixture（Sim(ruleset=False)）驗證：
  - build_dataset 輸出欄位/shape/dtype、meta_json（近似標記、schema 版本）
  - 每回合雙視角樣本數 = 2 × turns_simulated
  - 動作標籤（move_slot / 視角相對 target / switch_team_idx）正確
  - 合法遮罩：玩家實際動作必落在 sim.legal_actions 遮罩內
  - CTS 無 showteam 略過、include_partial（stopped 場次收已重播回合）
  - 空資料集 shape 與 npz 讀寫 round-trip

執行：python data/scripts/test_build_bc_dataset.py
"""
from __future__ import annotations

import gzip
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

import numpy as np  # noqa: E402

import build_bc_dataset as bb  # noqa: E402
from bindings import Sim  # noqa: E402
from bindings.sim import (  # noqa: E402
    JOINT_MOVE, JOINT_NONE, JOINT_SWITCH, OBS_FLOAT_DIM, OBS_ID_DIM)

OTS_HEADER = """|gametype|doubles
|player|p1|Alice|1|1700
|player|p2|Bob|2|1650
|gen|9
|tier|[Gen 9 Champions] VGC 2026 Reg M-D (Bo3)
|rated|
|clearpoke
|poke|p1|Garchomp, L50, M|
|poke|p1|Incineroar, L50, M|
|poke|p1|Rillaboom, L50, M|
|poke|p2|Pikachu, L50, M|
|poke|p2|Sableye, L50, M|
|poke|p2|Rillaboom, L50, M|
|teampreview|4
|showteam|p1|Garchomp|||SandVeil|DragonClaw,Protect|Adamant||M|||50|]Incineroar|||Intimidate|Protect,Tackle|Adamant||M|||50|]Rillaboom|||Overgrow|Protect,Tackle|Adamant||M|||50|
|showteam|p2|Pikachu|||Static|Protect,Tackle|Timid||M|||50|]Sableye|||KeenEye|Protect,HelpingHand,Tackle|Careful||M|||50|]Rillaboom|||Overgrow|Protect,Tackle|Adamant||M|||50|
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
|move|p2b: Sableye|Helping Hand|p2a: Pikachu
|-singleturn|p2a: Pikachu|Helping Hand
|upkeep
|switch|p2a: Rillaboom|Rillaboom, L50, M|100/100
|turn|2
|switch|p1a: Rillaboom|Rillaboom, L50, M|100/100
|move|p1b: Incineroar|Protect|p1b: Incineroar
|-singleturn|p1b: Incineroar|Protect
|move|p2a: Rillaboom|Protect|p2a: Rillaboom
|-singleturn|p2a: Rillaboom|Protect
|move|p2b: Sableye|Protect|p2b: Sableye
|-singleturn|p2b: Sableye|Protect
|upkeep
|win|Alice
"""

OTS_ALL_PROTECT = OTS_HEADER + """|turn|1
|move|p1a: Garchomp|Protect|p1a: Garchomp
|-singleturn|p1a: Garchomp|Protect
|move|p1b: Incineroar|Protect|p1b: Incineroar
|-singleturn|p1b: Incineroar|Protect
|move|p2a: Pikachu|Protect|p2a: Pikachu
|-singleturn|p2a: Pikachu|Protect
|move|p2b: Sableye|Protect|p2b: Sableye
|-singleturn|p2b: Sableye|Protect
|upkeep
"""

# 第 2 回合後段模擬不一致（HP mismatch 停損）→ include_partial 收第 1 回合
OTS_STOP_AFTER_1 = OTS_ALL_PROTECT + """|turn|2
|move|p1a: Garchomp|Protect|p1a: Garchomp
|-singleturn|p1a: Garchomp|Protect
|move|p1b: Incineroar|Protect|p1b: Incineroar
|-singleturn|p1b: Incineroar|Protect
|move|p2a: Pikachu|Protect|p2a: Pikachu
|-singleturn|p2a: Pikachu|Protect
|move|p2b: Sableye|Protect|p2b: Sableye
|-singleturn|p2b: Sableye|Protect
|-damage|p1b: Incineroar|10/100
|upkeep
|turn|3
|move|p1a: Garchomp|Protect|p1a: Garchomp
|-singleturn|p1a: Garchomp|Protect
|move|p1b: Incineroar|Protect|p1b: Incineroar
|-singleturn|p1b: Incineroar|Protect
|move|p2a: Pikachu|Protect|p2a: Pikachu
|-singleturn|p2a: Pikachu|Protect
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


class TestBuildBcDataset(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.sim = Sim(ruleset=False)
        cls.td = tempfile.TemporaryDirectory()
        cls.gz_path = os.path.join(cls.td.name, "replays-bc-test.jsonl.gz")
        with gzip.open(cls.gz_path, "wt", encoding="utf-8") as fp:
            fp.write(json.dumps({"id": "bc-ots-1", "format": "fmt",
                                 "formatid": "fmt", "rating": 1700,
                                 "log": OTS_FULL}) + "\n")
            fp.write(json.dumps({"id": "bc-cts-1", "format": "fmt",
                                 "formatid": "fmt", "rating": 1600,
                                 "log": CTS_LOG}) + "\n")

    @classmethod
    def tearDownClass(cls):
        cls.sim.shutdown()
        cls.td.cleanup()

    def _build(self, path, **kw):
        kw.setdefault("sim", self.sim)
        kw.setdefault("assume_evs", (0, 0, 0, 0, 0, 0))
        return bb.build_dataset([path], **kw)

    def test_dataset_schema_and_meta(self):
        npz, stats = self._build(self.gz_path)
        self.assertEqual(stats["games"], 2)
        self.assertEqual(stats["ots"], 1)
        self.assertEqual(stats["no_showteam"], 1)
        self.assertEqual(stats["accepted_replays"], 1)
        self.assertEqual(stats["turns_simulated"], 2)
        self.assertEqual(stats["samples"], 4)
        self.assertEqual(npz["ids"].shape, (4, OBS_ID_DIM))
        self.assertEqual(npz["ids"].dtype, np.int32)
        self.assertEqual(npz["floats"].shape, (4, OBS_FLOAT_DIM))
        self.assertEqual(npz["floats"].dtype, np.float32)
        for k, spec in bb._ARRAY_FIELDS.items():
            if isinstance(spec, tuple):
                self.assertEqual(npz[k].shape, (4, spec[1]))
                self.assertEqual(npz[k].dtype, spec[0])
            else:
                self.assertEqual(npz[k].shape, (4,))
                self.assertEqual(npz[k].dtype, spec)
        self.assertEqual(list(npz["replay_ids"]), ["bc-ots-1"])
        self.assertEqual(list(npz["replay_turns"]), [2])
        meta = json.loads(str(npz["meta_json"]))
        self.assertEqual(meta["format"], bb.DATASET_FORMAT)
        self.assertEqual(meta["obs_schema_version"], bb.OBS_SCHEMA_VERSION)
        self.assertEqual(meta["n_samples"], 4)
        self.assertEqual(meta["n_replays"], 1)
        self.assertEqual(meta["obs_id_dim"], OBS_ID_DIM)
        self.assertEqual(meta["obs_float_dim"], OBS_FLOAT_DIM)
        self.assertTrue(meta["approximations"])
        # 雙視角：每回合 2 列，perspective 交替 0/1
        self.assertEqual(list(npz["perspective"]), [0, 1, 0, 1])
        self.assertEqual(list(npz["turn"]), [1, 1, 2, 2])
        # win 視角相對：p1 視角 win=1，p2 視角 win=0
        self.assertEqual(list(npz["win"]), [1, 0, 1, 0])
        # 觀測非全零（ids 與 floats 都有內容）
        self.assertGreater(int((npz["ids"][0] != 0).sum()), 0)
        self.assertGreater(int((np.abs(npz["floats"][0]) > 1e-6).sum()), 0)

    def test_action_labels_and_legal_masks(self):
        npz, _ = self._build(self.gz_path)
        # turn 1（idx 0=p1 視角、1=p2 視角）
        # p1a Garchomp Dragon Claw → p2a：DragonClaw 為 moves[0]
        self.assertEqual(int(npz["action_kind"][0, 0]), JOINT_MOVE)
        self.assertEqual(int(npz["action_move_slot"][0, 0]), 0)
        self.assertEqual(int(npz["action_target_side"][0, 0]), 1)  # 對手
        self.assertEqual(int(npz["action_target_slot"][0, 0]), 0)
        # p2 視角下 Sableye Helping Hand → p2a（己方）：絕對 side=1 轉為
        # 視角相對 0，target_slot 維持 0
        self.assertEqual(int(npz["action_kind"][1, 1]), JOINT_MOVE)
        self.assertEqual(int(npz["action_move_slot"][1, 1]), 1)
        self.assertEqual(int(npz["action_target_side"][1, 1]), 0)
        # p1b Incineroar Protect（moves[0]；非顯式目標 → 255）
        self.assertEqual(int(npz["action_kind"][0, 1]), JOINT_MOVE)
        self.assertEqual(int(npz["action_move_slot"][0, 1]), 0)
        self.assertEqual(int(npz["action_target_side"][0, 1]), 255)
        self.assertEqual(int(npz["action_target_slot"][0, 1]), 255)
        # p2a Pikachu 首回合倒地前未出手 → NONE
        self.assertEqual(int(npz["action_kind"][1, 0]), JOINT_NONE)
        self.assertEqual(int(npz["action_move_slot"][1, 0]), 255)
        self.assertEqual(int(npz["action_switch_idx"][1, 0]), 255)
        # turn 2（idx 2=p1 視角、3=p2 視角）
        # p1a 主動換上 Rillaboom（p1 team idx 2）
        self.assertEqual(int(npz["action_kind"][2, 0]), JOINT_SWITCH)
        self.assertEqual(int(npz["action_switch_idx"][2, 0]), 2)
        self.assertEqual(int(npz["action_move_slot"][2, 0]), 255)
        self.assertEqual(int(npz["action_target_side"][2, 0]), 255)
        # p1b Protect（slot 0）
        self.assertEqual(int(npz["action_kind"][2, 1]), JOINT_MOVE)
        self.assertEqual(int(npz["action_move_slot"][2, 1]), 0)
        # 玩家實際動作必落在合法遮罩內（非 NONE 的槽）
        n_checked = 0
        for i in range(len(npz["perspective"])):
            for s in range(2):
                k = int(npz["action_kind"][i, s])
                if k == JOINT_MOVE:
                    ms = int(npz["action_move_slot"][i, s])
                    self.assertTrue(
                        int(npz["legal_move_mask"][i, s]) & (1 << ms),
                        f"row {i} slot {s}: move_slot {ms} not legal")
                    n_checked += 1
                elif k == JOINT_SWITCH:
                    sw = int(npz["action_switch_idx"][i, s])
                    self.assertTrue(
                        int(npz["legal_switch_mask"][i, s]) & (1 << sw),
                        f"row {i} slot {s}: switch_idx {sw} not legal")
                    n_checked += 1
        self.assertEqual(n_checked, 7)

    def test_include_partial_collects_stopped_turns(self):
        path = os.path.join(self.td.name, "replays-partial.jsonl.gz")
        with gzip.open(path, "wt", encoding="utf-8") as fp:
            fp.write(json.dumps({"id": "bc-ots-stop", "format": "fmt",
                                 "formatid": "fmt", "rating": 1700,
                                 "log": OTS_STOP_AFTER_1}) + "\n")
        npz_full, stats_full = self._build(path, hp_tolerance=0)
        self.assertEqual(stats_full["accepted_replays"], 0)
        self.assertEqual(npz_full["ids"].shape, (0, OBS_ID_DIM))
        self.assertEqual(npz_full["action_kind"].shape, (0, 2))
        self.assertEqual(list(npz_full["replay_ids"]), [])
        npz, stats = self._build(
            path, hp_tolerance=0, include_partial=True)
        # 第 2 回合 step 後 HP mismatch 停損（step 本身成功、狀態前一致，
        # 故該回合決策點仍有效）：收下前 2 回合（4 個視角樣本）、第 3 回合不收
        self.assertEqual(stats["accepted_replays"], 1)
        self.assertEqual(stats["turns_simulated"], 2)
        self.assertEqual(stats["turns_total"], 3)
        self.assertEqual(stats["samples"], 4)
        self.assertEqual(list(npz["replay_ids"]), ["bc-ots-stop"])
        self.assertEqual(int(npz["replay_idx"].max()), 0)
        self.assertEqual(list(npz["turn"]), [1, 1, 2, 2])

    def test_empty_dataset_roundtrip(self):
        empty = os.path.join(self.td.name, "replays-empty.jsonl.gz")
        with gzip.open(empty, "wt", encoding="utf-8") as fp:
            fp.write(json.dumps({"id": "bc-cts-only", "format": "fmt",
                                 "formatid": "fmt", "rating": 1600,
                                 "log": CTS_LOG}) + "\n")
        npz, stats = self._build(empty)
        self.assertEqual(stats["samples"], 0)
        self.assertEqual(stats["accepted_replays"], 0)
        out = os.path.join(self.td.name, "empty.npz")
        bb.save_dataset(npz, out)
        loaded = np.load(out, allow_pickle=False)
        self.assertEqual(loaded["ids"].shape, (0, OBS_ID_DIM))
        self.assertEqual(loaded["floats"].shape, (0, OBS_FLOAT_DIM))
        self.assertEqual(loaded["replay_ids"].shape, (0,))
        meta = json.loads(str(loaded["meta_json"]))
        self.assertEqual(meta["n_samples"], 0)
        self.assertEqual(meta["n_replays"], 0)


if __name__ == "__main__":
    unittest.main(verbosity=2)
