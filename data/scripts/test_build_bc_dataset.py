#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""test_build_bc_dataset.py — build_bc_dataset.py 離線測試（不依賴網路/raw）

使用合成 OTS/CTS log fixture（Sim(ruleset=False)）驗證：
  - build_dataset 輸出欄位/shape/dtype、meta_json（近似標記、schema 版本）
  - OTS 與 CTS（無 showteam）皆可重建；is_ots 欄位與 mode_counts
  - 每回合雙視角樣本數 = 2 × turns_simulated（obs_mode=both 為 4×）
  - 動作標籤（move_slot / 視角相對 target / switch_team_idx）正確
  - 合法遮罩：玩家實際動作必落在 sim.legal_actions 遮罩內
  - no_team 略過、include_partial（stopped 場次收已重播回合）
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
|poke|p1|Incineroar, L50, M|
|poke|p2|Gholdengo, L50, G|
|poke|p2|Rillaboom, L50, M|
|start
|switch|p1a: Garchomp|Garchomp, L50, M|100/100
|switch|p1b: Incineroar|Incineroar, L50, M|100/100
|switch|p2a: Gholdengo|Gholdengo, L50, G|100/100
|switch|p2b: Rillaboom|Rillaboom, L50, M|100/100
|turn|1
|move|p1a: Garchomp|Protect|p1a: Garchomp
|-singleturn|p1a: Garchomp|Protect
|move|p1b: Incineroar|Protect|p1b: Incineroar
|-singleturn|p1b: Incineroar|Protect
|move|p2a: Gholdengo|Protect|p2a: Gholdengo
|-singleturn|p2a: Gholdengo|Protect
|move|p2b: Rillaboom|Protect|p2b: Rillaboom
|-singleturn|p2b: Rillaboom|Protect
|upkeep
|turn|2
|move|p1a: Garchomp|Protect|p1a: Garchomp
|-singleturn|p1a: Garchomp|Protect
|move|p1b: Incineroar|Protect|p1b: Incineroar
|-singleturn|p1b: Incineroar|Protect
|move|p2a: Gholdengo|Protect|p2a: Gholdengo
|-singleturn|p2a: Gholdengo|Protect
|move|p2b: Rillaboom|Protect|p2b: Rillaboom
|-singleturn|p2b: Rillaboom|Protect
|upkeep
|win|Dave
"""

NO_TEAM_LOG = """|player|p1|A|1|
|player|p2|B|2|
|gen|9
|start
|turn|1
|upkeep
|win|A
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
        self.assertEqual(stats["cts"], 1)
        self.assertEqual(stats["no_team"], 0)
        self.assertEqual(stats["accepted_replays"], 2)
        self.assertEqual(stats["turns_simulated"], 4)
        self.assertEqual(stats["samples"], 8)
        self.assertEqual(stats["mode_samples"], {"ots": 4, "cts": 4})
        self.assertEqual(npz["ids"].shape, (8, OBS_ID_DIM))
        self.assertEqual(npz["ids"].dtype, np.int32)
        self.assertEqual(npz["floats"].shape, (8, OBS_FLOAT_DIM))
        self.assertEqual(npz["floats"].dtype, np.float32)
        for k, spec in bb._ARRAY_FIELDS.items():
            if isinstance(spec, tuple):
                self.assertEqual(npz[k].shape, (8, spec[1]))
                self.assertEqual(npz[k].dtype, spec[0])
            else:
                self.assertEqual(npz[k].shape, (8,))
                self.assertEqual(npz[k].dtype, spec)
        self.assertEqual(list(npz["replay_ids"]), ["bc-ots-1", "bc-cts-1"])
        self.assertEqual(list(npz["replay_turns"]), [2, 2])
        self.assertEqual(list(npz["is_ots"]), [1] * 4 + [0] * 4)
        meta = json.loads(str(npz["meta_json"]))
        self.assertEqual(meta["format"], bb.DATASET_FORMAT)
        self.assertEqual(meta["obs_schema_version"], bb.OBS_SCHEMA_VERSION)
        self.assertEqual(meta["n_samples"], 8)
        self.assertEqual(meta["n_replays"], 2)
        self.assertEqual(meta["obs_id_dim"], OBS_ID_DIM)
        self.assertEqual(meta["obs_float_dim"], OBS_FLOAT_DIM)
        self.assertEqual(meta["obs_mode"], "auto")
        self.assertEqual(meta["is_ots"], "mixed")
        self.assertEqual(meta["mode_counts"], {"ots": 4, "cts": 4})
        self.assertTrue(meta["approximations"])
        self.assertTrue(any("CTS" in s for s in meta["approximations"]))
        # C1-C5 已建模機制不得再列為 simulator-unsupported 近似。
        self.assertFalse(any(
            k in s for s in meta["approximations"]
            for k in ("Commander", "Illusion", "Encore", "Disable",
                      "Neutralizing Gas")))
        # 雙視角：每回合 2 列，perspective 交替 0/1
        self.assertEqual(list(npz["perspective"]), [0, 1, 0, 1, 0, 1, 0, 1])
        self.assertEqual(list(npz["turn"]), [1, 1, 2, 2, 1, 1, 2, 2])
        # win 視角相對：OTS p1 勝 [1,0,1,0]；CTS p2 勝 [0,1,0,1]
        self.assertEqual(list(npz["win"]), [1, 0, 1, 0, 0, 1, 0, 1])
        # 觀測非全零（ids 與 floats 都有內容）
        self.assertGreater(int((npz["ids"][0] != 0).sum()), 0)
        self.assertGreater(int((npz["ids"][4] != 0).sum()), 0)
        self.assertGreater(int((np.abs(npz["floats"][0]) > 1e-6).sum()), 0)

    def test_action_labels_and_legal_masks(self):
        npz, _ = self._build(self.gz_path)
        # turn 1（idx 0=p1 視角、1=p2 視角）
        # canonical move order（move_id 升冪）：Garchomp [Protect, Dragon Claw]
        # → Dragon Claw 為 slot 1
        self.assertEqual(int(npz["action_kind"][0, 0]), JOINT_MOVE)
        self.assertEqual(int(npz["action_move_slot"][0, 0]), 1)
        self.assertEqual(int(npz["action_target_side"][0, 0]), 1)  # 對手
        self.assertEqual(int(npz["action_target_slot"][0, 0]), 0)
        # p2 視角下 Sableye Helping Hand → p2a（己方）：canonical order
        # [Tackle, Protect, Helping Hand] → Helping Hand 為 slot 2
        self.assertEqual(int(npz["action_kind"][1, 1]), JOINT_MOVE)
        self.assertEqual(int(npz["action_move_slot"][1, 1]), 2)
        self.assertEqual(int(npz["action_target_side"][1, 1]), 0)
        # p1b Incineroar Protect（canonical [Tackle, Protect] → slot 1；
        # 非顯式目標 → 255）
        self.assertEqual(int(npz["action_kind"][0, 1]), JOINT_MOVE)
        self.assertEqual(int(npz["action_move_slot"][0, 1]), 1)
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
        # p1b Protect（canonical [Tackle, Protect] → slot 1）
        self.assertEqual(int(npz["action_kind"][2, 1]), JOINT_MOVE)
        self.assertEqual(int(npz["action_move_slot"][2, 1]), 1)
        # CTS 樣本（rows 4..7）：四隻皆僅揭露 Protect（moves[0]）、無顯式目標
        for i in range(4, 8):
            for s in range(2):
                self.assertEqual(int(npz["action_kind"][i, s]), JOINT_MOVE)
                self.assertEqual(int(npz["action_move_slot"][i, s]), 0)
                self.assertEqual(int(npz["action_target_side"][i, s]), 255)
                self.assertEqual(int(npz["action_target_slot"][i, s]), 255)
                self.assertEqual(int(npz["legal_move_mask"][i, s]), 1)
                self.assertEqual(int(npz["legal_switch_mask"][i, s]), 0)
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
        self.assertEqual(n_checked, 15)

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
            fp.write(json.dumps({"id": "bc-noteam", "format": "fmt",
                                 "formatid": "fmt", "rating": 1600,
                                 "log": NO_TEAM_LOG}) + "\n")
        npz, stats = self._build(empty)
        self.assertEqual(stats["samples"], 0)
        self.assertEqual(stats["accepted_replays"], 0)
        self.assertEqual(stats["no_team"], 1)
        out = os.path.join(self.td.name, "empty.npz")
        bb.save_dataset(npz, out)
        loaded = np.load(out, allow_pickle=False)
        self.assertEqual(loaded["ids"].shape, (0, OBS_ID_DIM))
        self.assertEqual(loaded["floats"].shape, (0, OBS_FLOAT_DIM))
        self.assertEqual(loaded["replay_ids"].shape, (0,))
        self.assertEqual(loaded["is_ots"].shape, (0,))
        meta = json.loads(str(loaded["meta_json"]))
        self.assertEqual(meta["n_samples"], 0)
        self.assertEqual(meta["n_replays"], 0)
        self.assertIsNone(meta["is_ots"])

    def test_ditto_transform_accepted(self):
        ditto_log = """|player|p1|Carol|1|1600
|player|p2|Dave|2|1550
|gen|9
|tier|[Gen 9 Champions] VGC 2026 Reg M-D
|rated|
|clearpoke
|poke|p1|Ditto, L50, M|
|poke|p1|Incineroar, L50, M|
|poke|p1|Garchomp, L50, M|
|poke|p2|Gholdengo, L50, G|
|poke|p2|Rillaboom, L50, M|
|start
|switch|p1a: Ditto|Ditto, L50, M|100/100
|switch|p1b: Incineroar|Incineroar, L50, M|100/100
|switch|p2a: Gholdengo|Gholdengo, L50, G|100/100
|switch|p2b: Rillaboom|Rillaboom, L50, M|100/100
|-transform|p1a: Ditto|p2b: Rillaboom|[from] ability: Imposter
|turn|1
|move|p1a: Ditto|U-turn|p2a: Gholdengo
|-damage|p2a: Gholdengo|90/100
|switch|p1a: Garchomp|Garchomp, L50, M|100/100|[from] move: U-turn
|move|p1b: Incineroar|Protect|p1b: Incineroar
|-singleturn|p1b: Incineroar|Protect
|move|p2a: Gholdengo|Protect|p2a: Gholdengo
|-singleturn|p2a: Gholdengo|Protect
|move|p2b: Rillaboom|Protect|p2b: Rillaboom
|-singleturn|p2b: Rillaboom|Protect
|upkeep
|win|Dave
"""
        path = os.path.join(self.td.name, "replays-ditto.jsonl.gz")
        with gzip.open(path, "wt", encoding="utf-8") as fp:
            fp.write(json.dumps({"id": "bc-ditto-1", "format": "fmt",
                                 "formatid": "fmt", "rating": 1500,
                                 "log": ditto_log}) + "\n")
        npz, stats = self._build(path, include_partial=True)
        self.assertEqual(stats["accepted_replays"], 1)
        self.assertEqual(stats["samples"], 2)
        self.assertEqual(stats["skipped"], 0)
        self.assertEqual(stats["reveal"]["conflicts"], 0)
        self.assertEqual(stats["reveal"]["move_overflow"], 0)
        self.assertEqual(list(npz["is_ots"]), [0, 0])
        meta = json.loads(str(npz["meta_json"]))
        self.assertFalse(any("Ditto/Transform" in s
                             for s in meta["approximations"]))

    def test_obs_mode_cts_only_and_both(self):
        cts_path = os.path.join(self.td.name, "replays-cts.jsonl.gz")
        with gzip.open(cts_path, "wt", encoding="utf-8") as fp:
            fp.write(json.dumps({"id": "bc-cts-1", "format": "fmt",
                                 "formatid": "fmt", "rating": 1600,
                                 "log": CTS_LOG}) + "\n")
        npz, stats = self._build(cts_path, obs_mode="auto")
        self.assertEqual(stats["accepted_replays"], 1)
        self.assertEqual(stats["samples"], 4)
        self.assertEqual(stats["reveal"]["unknown_value"], 0)
        self.assertEqual(stats["reveal"]["conflicts"], 0)
        self.assertEqual(list(npz["is_ots"]), [0, 0, 0, 0])
        meta = json.loads(str(npz["meta_json"]))
        self.assertFalse(meta["is_ots"])
        self.assertEqual(meta["mode_counts"], {"ots": 0, "cts": 4})
        # N1：CTS replay + both 不可產生假 OTS 視角（只產 CTS 列）
        npz_cb, stats_cb = self._build(cts_path, obs_mode="both")
        self.assertEqual(stats_cb["samples"], 4)
        self.assertEqual(stats_cb["mode_samples"], {"ots": 0, "cts": 4})
        self.assertEqual(stats_cb["augmented_ots_replays"], 0)
        self.assertEqual(list(npz_cb["is_ots"]), [0, 0, 0, 0])

        ots_path = os.path.join(self.td.name, "replays-ots.jsonl.gz")
        with gzip.open(ots_path, "wt", encoding="utf-8") as fp:
            fp.write(json.dumps({"id": "bc-ots-1", "format": "fmt",
                                 "formatid": "fmt", "rating": 1700,
                                 "log": OTS_FULL}) + "\n")
        npz_b, stats_b = self._build(ots_path, obs_mode="both")
        self.assertEqual(stats_b["accepted_replays"], 1)
        self.assertEqual(stats_b["augmented_ots_replays"], 1)
        self.assertEqual(stats_b["samples"], 8)
        self.assertEqual(stats_b["mode_samples"], {"ots": 4, "cts": 4})
        # 每回合每視角兩視角：p1 ots / p1 cts / p2 ots / p2 cts
        self.assertEqual(list(npz_b["perspective"]),
                         [0, 0, 1, 1, 0, 0, 1, 1])
        self.assertEqual(list(npz_b["is_ots"]), [1, 0, 1, 0, 1, 0, 1, 0])
        # 同決策點：OTS 視角見對手完整配置，CTS 視角遮罩對手（ids 不同）
        self.assertFalse(np.array_equal(npz_b["ids"][0], npz_b["ids"][1]))
        self.assertGreaterEqual(
            int((npz_b["ids"][0] != 0).sum()),
            int((npz_b["ids"][1] != 0).sum()))
        self.assertGreater(
            int((npz_b["ids"][0] != 0).sum()),
            int((npz_b["ids"][1] != 0).sum()))
        # 遮罩不影響動作標籤與合法遮罩
        self.assertTrue(np.array_equal(npz_b["action_kind"][0],
                                       npz_b["action_kind"][1]))
        self.assertTrue(np.array_equal(npz_b["legal_move_mask"][0],
                                       npz_b["legal_move_mask"][1]))
        meta_b = json.loads(str(npz_b["meta_json"]))
        self.assertEqual(meta_b["obs_mode"], "both")
        self.assertEqual(meta_b["is_ots"], "mixed")
        self.assertTrue(any("增廣" in s for s in meta_b["approximations"]))


if __name__ == "__main__":
    unittest.main(verbosity=2)
