#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""train_bc.py — Phase 2 Behavior Cloning（Entity-Transformer）雲端訓練腳本

輸入：`data/scripts/build_bc_dataset.py` 產出的 `bc_npz_v1`（obs schema 1）：
    ids int32[N,234]、floats float32[N,336]（C 層 sim.encode 唯一特徵源），
    動作標籤 action_kind/action_move_slot/action_switch_idx/
    action_target_side/action_target_slot/action_mega/action_tera、
    合法遮罩 legal_move_mask/legal_switch_mask、視角相對 win、replay_idx、
    is_ots（1=OTS 0=CTS；僅作分模式指標，不輸入網路；舊資料集缺省時由
    meta.is_ots 推斷）。驗證指標除整體外另輸出 ots_* / cts_* 分模式指標。

模型（Entity-Transformer）：
    - 12 個寶可夢 Entity Token（ally 6 + foe 6；全圖鑑 ID embedding＋
      數值特徵線性投影）＋1 個 Global Token（側條件/場地/turn/bo3 ids）
      ＋2 個 Slot Query Token（預測雙打各槽動作）→ TransformerEncoder。
    - 每個槽輸出因子化策略：
        action logits[10]（move_slot 0..3、switch team_idx 0..5；以
        sim.legal_actions 遮罩非法項）
        target logits[4]（視角相對：ally0/ally1/foe0/foe1；僅顯式目標招）
        mega / tera logit（二元）
    - Global Token 輸出 value logit（win：1 勝 / 0 負；-1 忽略）。
    - 損失：action CE + 0.5×target CE + 0.2×mega BCE + 0.2×tera BCE
      + 0.5×value BCE；log 內未出現動作（action_kind=0/sim NONE，例如
      出手前已倒地）之槽不計 action 損失（非真實 no-op 標籤）。

Checkpoint / 斷點續訓（鐵則 #3）：
    - 每 `--save-every-steps`（預設 500）步與每 epoch 結束原子寫出
      `latest.pt`（model / optimizer / scheduler / GradScaler / RNG
      states / epoch / batches_done / global_step / best_val / model_config）。
    - `--resume <path|latest>` 還原全部狀態並自中斷批次續訓。
    - `best.pt` 依驗證損失（無驗證集時用訓練損失）更新。
    - 週期性 `ckpt_epoch*_step*.pt` 依 `--keep-periodic` 保留最近數個。

⚠ 嚴禁在本機執行訓練（AGENTS.md 鐵則 #2）；僅在 Kaggle / Colab / Vast.ai
   以 `pip install -r training/requirements-cloud.txt` 安裝後執行。

用法（雲端）：
    python training/bc/train_bc.py \
        --data data/datasets/bc_v1.npz \
        --out-dir checkpoints/bc_v1 \
        --epochs 20 --batch-size 256 --lr 3e-4
    # 斷點續訓
    python training/bc/train_bc.py --data ... --out-dir ... --resume latest
"""
from __future__ import annotations

import argparse
import contextlib
import csv
import dataclasses
import hashlib
import io
import json
import math
import os
import random
import shutil
import sys
import time
from dataclasses import dataclass
from typing import Dict, List, Optional, Tuple

import numpy as np

try:
    import torch
    import torch.nn as nn
    import torch.nn.functional as F
except ImportError as exc:  # pragma: no cover - 本機無 torch 時給明確指示
    raise SystemExit(
        "train_bc.py 需要 PyTorch（僅限雲端）："
        "pip install -r training/requirements-cloud.txt") from exc

DATASET_FORMAT = "bc_npz_v1"
OBS_SCHEMA_VERSION = 1
CKPT_FORMAT = "bc_ckpt_v1"

# encode.h schema 1 佈局常數（與 sim/include/encode.h 同步鎖定）
OBS_MON_IDS = 17
OBS_MON_FLOATS = 28
TEAM_SIZE = 6
OBS_ID_DIM = 234
OBS_FLOAT_DIM = 336
NUM_MONS = 2 * TEAM_SIZE

# JointAction.kind（sim/include/api.h）
KIND_NONE, KIND_MOVE, KIND_SWITCH = 0, 1, 2
KIND_TARGET_ONLY = 3  # target-head-only row (action loss masked)
NUM_MOVE_SLOTS = 4
NUM_TEAM_SLOTS = 6
NUM_ACTION_CLASSES = NUM_MOVE_SLOTS + NUM_TEAM_SLOTS   # 10
NUM_TARGETS = 4                                       # ally0/1, foe0/1
INVALID_LABEL = 255

# ids[] mon 欄位索引（encode.h 頭註）
MON_ID_FIELDS = 17
# 每個 mon id 欄位的 (名稱, 保留 vocab 上限, embedding 維度)。
# vocab = 完整官方資料庫 ID 上限＋哨兵；`_safe_ids` 將 id v 映射到 row v+1，
# 負值／超界（例如 active_pos=-1）映射到 row 0（未知哨兵）。
MON_ID_SPECS: List[Tuple[str, int, int]] = [
    ("species", 2048, 24),       # 0
    ("forme", 512, 8),           # 1
    ("ability", 512, 12),        # 2
    ("item", 2048, 16),          # 3
    ("tera_type", 256, 8),       # 4 (0..18；255=OBS_TERA_HIDDEN)
    ("move0", 1280, 12),         # 5
    ("move1", 1280, 12),         # 6
    ("move2", 1280, 12),         # 7
    ("move3", 1280, 12),         # 8
    ("level", 128, 4),           # 9
    ("status_code", 64, 8),      # 10
    ("status_counter", 32, 4),   # 11
    ("active_pos", 8, 4),        # 12（-1 板凳 → 哨兵 row 0）
    ("fainted", 4, 4),           # 13
    ("last_move_id", 1280, 12),  # 14
    ("type0", 256, 4),           # 15 (0..19；255=TYPE_NONE)
    ("type1", 256, 4),           # 16 (0..19；255=TYPE_NONE → 單屬性)
]
assert len(MON_ID_SPECS) == MON_ID_FIELDS

# floats[] mon 28 欄位的固定縮放常數（見 encode.h 頭註）：
# 0 hp_ratio / 1 max_hp / 2..7 stats / 8..14 boosts / 15..18 pp /
# 19..22 maxpp / 23 substitute_hp / 24 active_turns / 25 protect_streak /
# 26 confusion_turns / 27 taunt_turns
FLOAT_SCALES: List[float] = (
    [1.0, 300.0]
    + [250.0] * 6
    + [6.0] * 7
    + [64.0] * 4
    + [64.0] * 4
    + [100.0, 10.0, 5.0, 5.0, 5.0]
)
assert len(FLOAT_SCALES) == OBS_MON_FLOATS

# Global ids 30：ally 側 9 + foe 側 9 + 場地 8 + turn 1 + bo3 3
NUM_GLOBAL_IDS = OBS_ID_DIM - NUM_MONS * OBS_MON_IDS   # 30
GLOBAL_ID_VOCAB = 1024
GLOBAL_ID_EMB_DIM = 8


@dataclass
class ModelConfig:
    d_model: int = 128
    n_layers: int = 3
    n_heads: int = 4
    ff_dim: int = 256
    dropout: float = 0.1
    mode_embed: bool = False
    pointer_head: bool = False
    switch_mlp: bool = False
    move_features: bool = False
    damage_features: bool = False
    prior_features: bool = False
    aux_move_head: bool = False
    factorized_head: bool = False
    switch_features: bool = False
    mega_action_head: bool = False
    move_target_head: bool = False
    target_cand_features: bool = False
    action_dmg_features: bool = False
    switch_threat_features: bool = False
    gate_threat_features: bool = False


# 換人候選特徵維度（_switch_candidate_features 產出）
SWITCH_FEAT_DIM = 23


_TYPE_NAMES = [
    "normal", "fire", "water", "electric", "grass", "ice", "fighting",
    "poison", "ground", "flying", "psychic", "bug", "rock", "ghost",
    "dragon", "dark", "steel", "fairy", "stellar",
]
_TYPE_INDEX = {n: i for i, n in enumerate(_TYPE_NAMES)}


def _find_asset(base_dir: str, name: str, fallback_rel: str) -> str:
    cand = os.path.join(base_dir, name)
    if os.path.isfile(cand):
        return cand
    repo = os.path.abspath(os.path.join(os.path.dirname(__file__),
                                        os.pardir, os.pardir))
    cand2 = os.path.join(repo, fallback_rel)
    if os.path.isfile(cand2):
        return cand2
    raise FileNotFoundError(
        f"move_features 需要 {name}（找過 {cand} 與 {cand2}）")


_MOVE_CLASS_TABLE_CACHE = None


def _action_class_kind_table(base_dir: str = "."):
    """Move-id -> 0 other / 1 protect-family / 2 status / 3 damaging."""
    global _MOVE_CLASS_TABLE_CACHE
    if _MOVE_CLASS_TABLE_CACHE is not None:
        return _MOVE_CLASS_TABLE_CACHE
    moves_path = _find_asset(base_dir, "moves.csv", "data/static/moves.csv")
    table = torch.zeros((1280,), dtype=torch.long)
    protect_names = {
        "protect", "detect", "spikyshield", "banefulbunker", "kingsshield",
        "obstruct", "silktrap", "burningbulwark",
    }
    with io.open(moves_path, encoding="utf-8", newline="") as fp:
        for row in csv.DictReader(fp):
            try:
                mid = int(row.get("move_id", ""))
            except ValueError:
                continue
            if not (0 <= mid < 1280):
                continue
            nm = (row.get("name") or "").lower().replace(" ", "").replace("-", "")
            cat = (row.get("category") or "").strip().lower()
            if nm in protect_names:
                table[mid] = 1
            elif cat == "status":
                table[mid] = 2
            else:
                table[mid] = 3
    _MOVE_CLASS_TABLE_CACHE = table
    return table


def _load_move_feature_tables(base_dir: str):
    """載入靜態 move 特徵與屬性相剋表（供 pointer head 使用）。"""
    moves_path = _find_asset(base_dir, "moves.csv", "data/static/moves.csv")
    chart_path = _find_asset(base_dir, "type_chart.json",
                             "data/raw/showdown_dex.json")
    move_type = torch.full((1280,), 19, dtype=torch.long)
    move_num = torch.zeros((1280, 6), dtype=torch.float32)
    with io.open(moves_path, encoding="utf-8", newline="") as fp:
        for row in csv.DictReader(fp):
            try:
                mid = int(row.get("move_id", ""))
            except ValueError:
                continue
            if not (0 <= mid < 1280):
                continue
            t = _TYPE_INDEX.get((row.get("type") or "").strip().lower(), 19)
            move_type[mid] = t
            try:
                bp = float(row.get("base_power") or 0)
            except ValueError:
                bp = 0.0
            try:
                pr = float(row.get("priority") or 0)
            except ValueError:
                pr = 0.0
            try:
                acc = float(row.get("accuracy") or 0)
            except ValueError:
                acc = 0.0
            cat = (row.get("category") or "").strip().lower()
            phys = 1.0 if cat == "physical" else 0.0
            spec = 1.0 if cat == "special" else 0.0
            stat = 1.0 if cat == "status" else 0.0
            move_num[mid] = torch.tensor([
                min(max(bp, 0.0), 250.0) / 250.0,
                max(-7.0, min(7.0, pr)) / 5.0,
                phys, spec, stat,
                1.0 if acc <= 0 else min(acc, 100.0) / 100.0,
            ], dtype=torch.float32)
    chart = torch.ones((21, 21), dtype=torch.float32)
    with io.open(chart_path, encoding="utf-8") as fp:
        data = json.load(fp)
    if "chart" in data:
        raw = data["chart"]
        for i in range(min(19, len(raw))):
            for j in range(min(19, len(raw[i]))):
                chart[i, j] = float(raw[i][j])
    else:
        idx = {str(t.get("name", "")).lower(): int(t.get("id", i))
               for i, t in enumerate(data.get("types", []))}
        mp = {0: 1.0, 1: 2.0, 2: 0.5, 3: 0.0}
        for def_t, row in (data.get("type_chart") or {}).items():
            di = idx.get(def_t.lower())
            if di is None:
                continue
            for atk_t, v in row.items():
                ai = idx.get(atk_t.lower())
                if ai is None:
                    continue
                chart[di, ai] = mp.get(int(v), 1.0)
    return move_type, move_num, chart


_MECH_META = None
_MECH_DEV_TENSORS: Dict[str, Dict[str, "torch.Tensor"]] = {}


def _load_mechanism_meta():
    """Load generic mechanism trigger ability/item tables (names -> IDs).

    All rules are static-table/type-generic (no species/team names): a
    damaging single-target move aimed at an ally with a matching visible
    trigger ability/item is mechanism-positive supervision.
    """
    global _MECH_META
    if _MECH_META is not None:
        return _MECH_META
    base = os.path.dirname(os.path.abspath(__file__))
    ab_path = _find_asset(base, "abilities.csv", "data/static/abilities.csv")
    it_path = _find_asset(base, "items.csv", "data/static/items.csv")
    ab_names: Dict[str, int] = {}
    with io.open(ab_path, encoding="utf-8-sig", newline="") as fp:
        for row in csv.DictReader(fp):
            nm = (row.get("name") or "").strip().lower()
            if not nm:
                continue
            try:
                ab_names[nm] = int(row.get("ability_id") or 0)
            except ValueError:
                continue
    it_names: Dict[str, int] = {}
    with io.open(it_path, encoding="utf-8-sig", newline="") as fp:
        for row in csv.DictReader(fp):
            nm = (row.get("name") or "").strip().lower()
            if not nm:
                continue
            try:
                it_names[nm] = int(row.get("item_id") or 0)
            except ValueError:
                continue
    ab_max = max(ab_names.values(), default=0) + 2
    it_max = max(it_names.values(), default=0) + 2
    ab_trig = torch.zeros((ab_max, len(_TYPE_NAMES)), dtype=torch.bool)
    it_trig = torch.zeros((it_max, len(_TYPE_NAMES)), dtype=torch.bool)
    ab_immune = torch.zeros((ab_max, len(_TYPE_NAMES)), dtype=torch.bool)

    def _mark(table, names, ability_name, types):
        idx = names.get(ability_name)
        if idx is None or not (0 <= idx < table.shape[0]):
            return
        for t in types:
            ti = _TYPE_INDEX.get(t)
            if ti is not None:
                table[idx, ti] = True

    all_dmg_types = tuple(_TYPE_NAMES[:-1])  # 0..18
    # Generic trigger abilities (mirrors deploy/inference/mech.py rules).
    # Weak Armor is physical-only (handled separately in the mask via move cat).
    _mark(ab_trig, ab_names, "stamina", all_dmg_types)
    for nm, types in (
        ("storm drain", ("water",)),
        ("water absorb", ("water",)),
        ("dry skin", ("water",)),
        ("water compaction", ("water",)),
        ("steam engine", ("water", "fire")),
        ("lightning rod", ("electric",)),
        ("motor drive", ("electric",)),
        ("volt absorb", ("electric",)),
        ("flash fire", ("fire",)),
        ("well-baked body", ("fire",)),
        ("thermal exchange", ("fire",)),
        ("sap sipper", ("grass",)),
        ("earth eater", ("ground",)),
        ("justified", ("dark",)),
        ("rattled", ("bug", "dark", "ghost")),
    ):
        _mark(ab_trig, ab_names, nm, types)
    for nm, types in (
        ("water absorb", ("water",)),
        ("storm drain", ("water",)),
        ("dry skin", ("water",)),
        ("volt absorb", ("electric",)),
        ("lightning rod", ("electric",)),
        ("motor drive", ("electric",)),
        ("flash fire", ("fire",)),
        ("well-baked body", ("fire",)),
        ("sap sipper", ("grass",)),
        ("earth eater", ("ground",)),
        ("levitate", ("ground",)),
    ):
        _mark(ab_immune, ab_names, nm, types)
    for nm, types in (
        ("absorb bulb", ("water",)),
        ("luminous moss", ("water",)),
        ("cell battery", ("electric",)),
        ("snowball", ("ice",)),
    ):
        _mark(it_trig, it_names, nm, types)
    wp = it_names.get("weakness policy")
    air_balloon = it_names.get("air balloon")
    # Numeric mechanism benefit tables shared with candidate features
    # (mirrors deploy/inference/mech.trigger_effect; Weak Armor handled via
    # physical category separately).
    ab_benefit = torch.zeros((ab_max, len(_TYPE_NAMES)), dtype=torch.float32)
    it_benefit = torch.zeros((it_max, len(_TYPE_NAMES)), dtype=torch.float32)

    def _mark_b(table, names, ability_name, types, val):
        idx = names.get(ability_name)
        if idx is None or not (0 <= idx < table.shape[0]):
            return
        for t in types:
            ti = _TYPE_INDEX.get(t)
            if ti is not None:
                table[idx, ti] = float(val)

    _mark_b(ab_benefit, ab_names, "stamina", all_dmg_types, 0.18)
    for nm, types, val in (
        ("storm drain", ("water",), 0.40),
        ("water absorb", ("water",), 0.35),
        ("dry skin", ("water",), 0.35),
        ("water compaction", ("water",), 0.30),
        ("steam engine", ("water", "fire"), 0.50),
        ("lightning rod", ("electric",), 0.40),
        ("motor drive", ("electric",), 0.30),
        ("volt absorb", ("electric",), 0.35),
        ("flash fire", ("fire",), 0.45),
        ("well-baked body", ("fire",), 0.30),
        ("thermal exchange", ("fire",), 0.35),
        ("sap sipper", ("grass",), 0.35),
        ("earth eater", ("ground",), 0.35),
        ("justified", ("dark",), 0.50),
        ("rattled", ("bug", "dark", "ghost"), 0.25),
    ):
        _mark_b(ab_benefit, ab_names, nm, types, val)
    for nm, types, val in (
        ("absorb bulb", ("water",), 0.40),
        ("luminous moss", ("water",), 0.20),
        ("cell battery", ("electric",), 0.35),
        ("snowball", ("ice",), 0.35),
    ):
        _mark_b(it_benefit, it_names, nm, types, val)
    _MECH_META = {
        "ab_trig": ab_trig,
        "it_trig": it_trig,
        "ab_immune": ab_immune,
        "ab_benefit": ab_benefit,
        "it_benefit": it_benefit,
        "wp_id": int(wp) if wp is not None else -1,
        "air_balloon_id": int(air_balloon) if air_balloon is not None else -1,
        "weak_armor_id": int(ab_names.get("weak armor", -1)),
        "ability_ids": ab_names,
        "item_ids": it_names,
    }
    return _MECH_META


def _mechanism_tensors(device):
    key = str(device)
    if key in _MECH_DEV_TENSORS:
        return _MECH_DEV_TENSORS[key]
    base = os.path.dirname(os.path.abspath(__file__))
    move_type, move_num, chart = _load_move_feature_tables(base)
    move_dmg = ((move_num[:, 2] + move_num[:, 3]) > 0.0) & (
        move_num[:, 0] > 0.0)
    meta = _load_mechanism_meta()
    tcm = _load_target_cand_tables()
    tensors = {
        "move_type": move_type.to(device),
        "move_dmg": move_dmg.to(device),
        "move_num": move_num.to(device),
        "ab_trig": meta["ab_trig"].to(device),
        "it_trig": meta["it_trig"].to(device),
        "ab_immune": meta["ab_immune"].to(device),
        "wp_id": meta["wp_id"],
        "air_balloon_id": meta["air_balloon_id"],
        "weak_armor_id": meta["weak_armor_id"],
        "mega_item": tcm["mega_item"].to(device),
        "mega_base_sp": tcm["mega_base_sp"].to(device),
        "mega_base_forme": tcm["mega_base_forme"].to(device),
        "mega_forme": tcm["mega_forme"].to(device),
        "mega_ability": tcm["mega_ability"].to(device),
        "mega_t0": tcm["mega_t0"].to(device),
        "mega_t1": tcm["mega_t1"].to(device),
        "chart": chart.to(device),
    }
    _MECH_DEV_TENSORS[key] = tensors
    return tensors


_TARGET_CAND_META = None


def _load_target_cand_tables():
    """Generic visible Mega/form + mechanism tables for target-candidate
    features (no species/team whitelist; maps item+species/forme -> mega
    ability/types from static CSVs)."""
    global _TARGET_CAND_META
    if _TARGET_CAND_META is not None:
        return _TARGET_CAND_META
    base = os.path.dirname(os.path.abspath(__file__))
    sp_path = _find_asset(base, "species.csv", "data/static/species.csv")
    it_path = _find_asset(base, "items.csv", "data/static/items.csv")
    by_name = {}
    with io.open(sp_path, encoding="utf-8-sig", newline="") as fp:
        for row in csv.DictReader(fp):
            nm = (row.get("name") or "").strip().lower()
            if not nm:
                continue
            sp = int(row.get("species_id") or 0)
            forme = int(row.get("forme_id") or 0)
            abil_raw = (row.get("abilities") or "").split("/")
            abil = int(abil_raw[0]) if abil_raw and abil_raw[0] else 0
            types = [t for t in (row.get("types") or "").split("/") if t]
            t0 = _TYPE_INDEX.get(types[0].strip().lower(), 20) if types else 20
            # Single-type forms use neutral 1.0 chart column 20 for type1,
            # never duplicate type0 (which would square weaknesses/resists).
            t1 = (_TYPE_INDEX.get(types[1].strip().lower(), 20)
                  if len(types) > 1 else 20)
            by_name[nm] = [sp, forme, abil, t0, t1]
    rows = []  # item_id, base_sp, base_forme, mega_forme, mega_abil, mt0, mt1
    with io.open(it_path, encoding="utf-8-sig", newline="") as fp:
        for row in csv.DictReader(fp):
            ms_raw = (row.get("megaStone") or "").strip()
            if not ms_raw or ms_raw == "{}":
                continue
            try:
                ms = json.loads(ms_raw)
            except Exception:
                continue
            try:
                item_id = int(row.get("item_id") or 0)
            except ValueError:
                continue
            for base_nm, mega_nm in ms.items():
                b = by_name.get(str(base_nm).strip().lower())
                m = by_name.get(str(mega_nm).strip().lower())
                if b is None or m is None:
                    continue
                rows.append([item_id, b[0], b[1], m[1], m[2], m[3], m[4]])
    if not rows:
        rows.append([-1, -1, -1, -1, 0, 0, 0])
    cols = list(zip(*rows))
    meta = _load_mechanism_meta()
    _TARGET_CAND_META = {
        "mega_item": torch.tensor(cols[0], dtype=torch.long),
        "mega_base_sp": torch.tensor(cols[1], dtype=torch.long),
        "mega_base_forme": torch.tensor(cols[2], dtype=torch.long),
        "mega_forme": torch.tensor(cols[3], dtype=torch.long),
        "mega_ability": torch.tensor(cols[4], dtype=torch.long),
        "mega_t0": torch.tensor(cols[5], dtype=torch.long),
        "mega_t1": torch.tensor(cols[6], dtype=torch.long),
        "ab_benefit": meta["ab_benefit"],
        "it_benefit": meta["it_benefit"],
        "ab_immune": meta["ab_immune"],
        "wp_id": int(meta["wp_id"]),
        "air_balloon_id": int(meta["air_balloon_id"]),
        "weak_armor_id": int(meta["weak_armor_id"]),
    }
    return _TARGET_CAND_META


TARGET_CAND_FEAT_DIM = 21
ACTION_DMG_FEAT_DIM = 10
SWITCH_THREAT_FEAT_DIM = 10
GATE_THREAT_FEAT_DIM = 10


def _mechanism_ally_target_mask(batch: Dict[str, torch.Tensor],
                                tgt_valid: "torch.Tensor",
                                tgt_side: "torch.Tensor",
                                tgt_slot: "torch.Tensor",
                                is_move: "torch.Tensor",
                                move_slot: "torch.Tensor"
                                ) -> "torch.Tensor":
    """Boolean [B,2] mask: valid ally-target label of a damaging move whose
    target ally token has a visible matching trigger ability/item, excluding
    lethal ally hits (which cannot yield the intended trigger/boost) and
    type/ability-immune hits. All rules are static generic tables.
    """
    if batch.get("ids") is None:
        return torch.zeros_like(tgt_valid, dtype=torch.bool)
    ids = batch["ids"].long()
    b = int(ids.shape[0])
    mon = ids[:, :NUM_MONS * OBS_MON_IDS].reshape(b, NUM_MONS, OBS_MON_IDS)
    ally = mon[:, :TEAM_SIZE, :].float()            # [B,6,17]
    ap = ally[:, :, 12]
    floats = batch.get("floats")
    if floats is None:
        floats = torch.zeros((b, OBS_FLOAT_DIM), dtype=torch.float32,
                             device=ids.device)
    else:
        floats = floats.float()
    fl = floats.reshape(b, NUM_MONS, OBS_MON_FLOATS)
    ally_f = fl[:, :TEAM_SIZE, :]

    def _slot_tok(slot: int):
        m = (ap == float(slot)).unsqueeze(-1).float()
        return (ally * m).sum(dim=1).long()        # [B,17]

    def _slot_f(slot: int):
        m = (ap == float(slot)).unsqueeze(-1).float()
        return (ally_f * m).sum(dim=1)             # [B,28]

    active = torch.stack([_slot_tok(0), _slot_tok(1)], dim=1)  # [B,2,17]
    active_f = torch.stack([_slot_f(0), _slot_f(1)], dim=1)    # [B,2,28]
    cand_moves = active[:, :, 5:9]                  # [B,2,4] (slot, move)
    valid_action = is_move
    ms = torch.where(valid_action, move_slot.clamp(0, NUM_MOVE_SLOTS - 1),
                     torch.zeros_like(move_slot))
    mid = cand_moves.gather(2, ms.unsqueeze(-1)).squeeze(-1).clamp(0, 1279)
    tsl = tgt_slot.clamp(0, 1)
    tsel = tsl.unsqueeze(-1).expand(-1, -1, OBS_MON_IDS)
    tgt_tok = torch.gather(active, 1, tsel)         # [B,2,17]
    fsel = tsl.unsqueeze(-1).expand(-1, -1, OBS_MON_FLOATS)
    tgt_f = torch.gather(active_f, 1, fsel)         # [B,2,28]
    t = _mechanism_tensors(ids.device)
    raw_mt = t["move_type"][mid]                    # may be 19 (unknown id)
    valid_move = (mid > 0) & (raw_mt < len(_TYPE_NAMES))
    mtype = raw_mt.clamp(0, len(_TYPE_NAMES) - 1)   # safe for table indexing
    dmg = t["move_dmg"][mid]
    mnum = t["move_num"][mid]                       # [B,2,6]
    phys = mnum[:, :, 2] > 0.5
    abil = tgt_tok[:, :, 2].clamp(0, t["ab_trig"].shape[0] - 1)
    item = tgt_tok[:, :, 3].clamp(0, t["it_trig"].shape[0] - 1)
    t0 = tgt_tok[:, :, 15].clamp(0, 20)
    t1 = tgt_tok[:, :, 16].clamp(0, 20)
    a0 = active[:, :, 15].long()
    a1 = active[:, :, 16].long()
    eff = t["chart"][t0, mtype] * t["chart"][t1, mtype]
    wa_hit = (abil == int(t["weak_armor_id"])) & phys
    ab_hit = t["ab_trig"][abil, mtype] | wa_hit
    it_hit = t["it_trig"][item, mtype]
    wp_hit = (item == int(t["wp_id"])) & (eff > 1.0)
    trigger_cur = dmg & valid_move & (eff > 0.0) & (ab_hit | it_hit | wp_hit)
    # visible Mega potential (same table/global flag semantics as features)
    hp_ratio = tgt_f[:, :, 0]
    max_hp = tgt_f[:, :, 1]
    glob_ally = ids[:, NUM_MONS * OBS_MON_IDS + 8]
    ally_mega_used = torch.remainder(glob_ally, 4) >= 2
    kk = int(t["mega_item"].shape[0])
    tsp = tgt_tok[:, :, 0]
    tforme = tgt_tok[:, :, 1]
    titem_raw = tgt_tok[:, :, 3]
    match = ((tsp.unsqueeze(-1) == t["mega_base_sp"].view(1, 1, kk))
             & (tforme.unsqueeze(-1) == t["mega_base_forme"].view(1, 1, kk))
             & (titem_raw.unsqueeze(-1) == t["mega_item"].view(1, 1, kk)))
    mf = match.float()
    any_mega = match.any(dim=-1)
    m_form = (mf * t["mega_forme"].view(1, 1, kk).float()).sum(-1).long()
    m_abil = (mf * t["mega_ability"].view(1, 1, kk).float()).sum(-1).long().clamp(
        0, t["ab_trig"].shape[0] - 1)
    m_t0 = (mf * t["mega_t0"].view(1, 1, kk).float()).sum(-1).long().clamp(0, 20)
    m_t1 = (mf * t["mega_t1"].view(1, 1, kk).float()).sum(-1).long().clamp(0, 20)
    mega_possible = (any_mega & (~ally_mega_used[:, None]) & (tsp > 0)
                     & (hp_ratio > 0) & (tforme != m_form))
    m_eff = t["chart"][m_t0, mtype] * t["chart"][m_t1, mtype]
    m_wa = (m_abil == int(t["weak_armor_id"])) & phys
    m_ab_hit = t["ab_trig"][m_abil, mtype] | m_wa
    trigger_mega = dmg & valid_move & mega_possible & (m_eff > 0.0) & m_ab_hit
    # 排除會 KO 隊友的攻擊（與 deploy/inference/mech.py 的 lethal guard
    # 同義：估算傷害 frac 對「當前 HP」；ds>=0.97 視為 lethal；免疫觸發不算）。
    ground_idx = _TYPE_INDEX["ground"]
    immune = t["ab_immune"][abil, mtype] | (
        (item == int(t["air_balloon_id"])) & (mtype == ground_idx))
    m_immune = t["ab_immune"][m_abil, mtype]
    hp = (hp_ratio * max_hp).clamp(min=1.0)

    def _stage(boost):
        bb = boost.clamp(-6.0, 6.0)
        return torch.where(bb >= 0.0, (2.0 + bb) / 2.0, 2.0 / (2.0 - bb))

    atk_stat = torch.where(
        phys, active_f[:, :, 3] * _stage(active_f[:, :, 8]),
        active_f[:, :, 5] * _stage(active_f[:, :, 10]))
    def_stat = torch.where(
        phys, tgt_f[:, :, 4] * _stage(tgt_f[:, :, 9]),
        tgt_f[:, :, 6] * _stage(tgt_f[:, :, 11])).clamp(min=1.0)
    stab = torch.where((mtype == a0) | (mtype == a1),
                       torch.full_like(eff, 1.5), torch.ones_like(eff))
    bp = mnum[:, :, 0] * 250.0
    hit = mnum[:, :, 5]

    def _ds_eff(eff_val):
        dmg_est = ((22.0 * bp * atk_stat / def_stat) / 50.0 + 2.0) * stab * eff_val
        frac = dmg_est / hp
        capped = frac.clamp(max=1.0)
        over = (frac - 1.0).clamp(min=0.0)
        guar = (frac >= 1.0).float()
        return hit * (capped + 0.25 * guar) - 0.10 * (over / (1.0 + over))

    ds_cur = _ds_eff(eff)
    ds_m = _ds_eff(m_eff)
    lethal_cur = (eff > 0.0) & (~immune) & (hp_ratio > 0.0) & (ds_cur >= 0.97)
    lethal_m = (m_eff > 0.0) & (~m_immune) & (hp_ratio > 0.0) & (ds_m >= 0.97)
    safe_cur = trigger_cur & (~lethal_cur)
    safe_m = trigger_mega & (~lethal_m)
    return (tgt_valid & valid_action & (tgt_side == 0)
            & (safe_cur | safe_m))


@dataclass
class TrainConfig:
    label_smoothing: float = 0.02
    target_weight: float = 0.5
    target_ally_weight: float = 1.0
    target_mech_weight: float = 1.0
    mega_weight: float = 0.2
    tera_weight: float = 0.2
    value_weight: float = 0.5
    switch_weight: float = 1.0
    protect_weight: float = 1.0
    status_weight: float = 1.0
    switch_margin_weight: float = 0.0
    switch_margin_pos_weight: float = 1.0
    # factorized_head 輔助損失權重（move/switch 族內 CE＋switch gate BCE）
    move_aux_weight: float = 0.5
    switch_aux_weight: float = 0.5
    gate_weight: float = 0.5
    gate_pos_weight: float = 1.0
    aux_move_weight: float = 0.2
    aux_neg_weight: float = 0.05
    mega_action_weight: float = 0.5
    kl_coef: float = 0.0


def _safe_ids(x: torch.Tensor, vocab: int) -> torch.Tensor:
    """int32 id → embedding row：合法 v∈[0,vocab) → v+1；其餘（負/超界）→ 0。"""
    x = x.long()
    valid = (x >= 0) & (x < vocab)
    return torch.where(valid, x + 1, torch.zeros_like(x))


class EntityTransformerPolicy(nn.Module):
    """12 mon entity tokens + global token + 2 slot query tokens。"""

    def __init__(self, cfg: ModelConfig) -> None:
        super().__init__()
        self.cfg = cfg
        self.mon_id_embs = nn.ModuleList([
            nn.Embedding(vocab + 1, dim) for (_n, vocab, dim) in MON_ID_SPECS
        ])
        id_in_dim = sum(dim for (_n, _v, dim) in MON_ID_SPECS)
        self.register_buffer(
            "float_scales",
            torch.tensor(FLOAT_SCALES, dtype=torch.float32),
            persistent=False,
        )
        self.float_proj = nn.Sequential(
            nn.Linear(OBS_MON_FLOATS, 32),
            nn.GELU(),
        )
        mon_in_dim = id_in_dim + 32
        self.mon_in = nn.Sequential(
            nn.LayerNorm(mon_in_dim),
            nn.Linear(mon_in_dim, cfg.d_model),
            nn.GELU(),
        )
        self.global_id_embs = nn.ModuleList([
            nn.Embedding(GLOBAL_ID_VOCAB + 1, GLOBAL_ID_EMB_DIM)
            for _ in range(NUM_GLOBAL_IDS)
        ])
        glob_in_dim = NUM_GLOBAL_IDS * GLOBAL_ID_EMB_DIM
        self.global_in = nn.Sequential(
            nn.LayerNorm(glob_in_dim),
            nn.Linear(glob_in_dim, cfg.d_model),
            nn.GELU(),
        )
        # OTS/CTS 模式條件輸入（不變更 obs schema；資料集 is_ots 欄位）
        self.mode_emb = nn.Embedding(2, cfg.d_model) if cfg.mode_embed else None
        self.slot_queries = nn.Parameter(
            torch.randn(2, cfg.d_model) * 0.02)
        self.pos_emb = nn.Parameter(
            torch.randn(NUM_MONS + 1 + 2, cfg.d_model) * 0.02)
        layer = nn.TransformerEncoderLayer(
            d_model=cfg.d_model,
            nhead=cfg.n_heads,
            dim_feedforward=cfg.ff_dim,
            dropout=cfg.dropout,
            activation="gelu",
            batch_first=True,
            norm_first=True,
        )
        self.encoder = nn.TransformerEncoder(
            layer, num_layers=cfg.n_layers,
            enable_nested_tensor=False)
        self.final_norm = nn.LayerNorm(cfg.d_model)
        self.slot_head = nn.Sequential(
            nn.Linear(cfg.d_model, cfg.d_model),
            nn.GELU(),
            nn.Linear(cfg.d_model, NUM_ACTION_CLASSES + NUM_TARGETS + 2),
        )
        if cfg.move_target_head:
            if not cfg.pointer_head:
                raise ValueError("--move-target-head requires --pointer-head")
            self.move_target_head = nn.Sequential(
                nn.Linear(cfg.d_model + 32, 64),
                nn.GELU(),
                nn.Linear(64, NUM_TARGETS),
            )
            nn.init.zeros_(self.move_target_head[2].weight)
            nn.init.zeros_(self.move_target_head[2].bias)
        else:
            self.move_target_head = None
        if cfg.target_cand_features:
            if not (cfg.pointer_head and cfg.move_target_head):
                raise ValueError(
                    "--target-cand-features requires --pointer-head and "
                    "--move-target-head")
            _tcm = _load_target_cand_tables()
            self.register_buffer("tc_mega_item", _tcm["mega_item"], persistent=False)
            self.register_buffer("tc_mega_base_sp", _tcm["mega_base_sp"], persistent=False)
            self.register_buffer("tc_mega_base_forme", _tcm["mega_base_forme"], persistent=False)
            self.register_buffer("tc_mega_forme", _tcm["mega_forme"], persistent=False)
            self.register_buffer("tc_mega_ability", _tcm["mega_ability"], persistent=False)
            self.register_buffer("tc_mega_t0", _tcm["mega_t0"], persistent=False)
            self.register_buffer("tc_mega_t1", _tcm["mega_t1"], persistent=False)
            self.register_buffer("tc_ab_benefit", _tcm["ab_benefit"], persistent=False)
            self.register_buffer("tc_it_benefit", _tcm["it_benefit"], persistent=False)
            self.register_buffer("tc_ab_immune", _tcm["ab_immune"], persistent=False)
            self.tc_wp_id = int(_tcm["wp_id"])
            self.tc_air_id = int(_tcm["air_balloon_id"])
            self.tc_wa_id = int(_tcm["weak_armor_id"])
            self.target_cand_head = nn.Sequential(
                nn.Linear(cfg.d_model + 32 + TARGET_CAND_FEAT_DIM, 64),
                nn.GELU(),
                nn.Linear(64, 1),
            )
            nn.init.zeros_(self.target_cand_head[2].weight)
            nn.init.zeros_(self.target_cand_head[2].bias)
        else:
            self.target_cand_head = None
        if cfg.action_dmg_features:
            if not (cfg.pointer_head and cfg.move_features):
                raise ValueError(
                    "--action-dmg-features requires --pointer-head and "
                    "--move-features")
            self.action_dmg_head = nn.Sequential(
                nn.Linear(cfg.d_model + 32 + ACTION_DMG_FEAT_DIM, 64),
                nn.GELU(),
                nn.Linear(64, 1),
            )
            nn.init.zeros_(self.action_dmg_head[2].weight)
            nn.init.zeros_(self.action_dmg_head[2].bias)
        else:
            self.action_dmg_head = None
        # 候選打分 pointer head：招式槽由「實際 move ID embedding」打分、
        # 換人槽由 ally 6 隻 mon entity token 打分；消除 OTS/CTS 間招式槽
        # 順序/截斷造成的 slot 位置偏誤。
        if cfg.pointer_head:
            self.move_cand_emb = nn.Embedding(1281, 16)  # vocab 1280 + row0 哨兵
            base_dir_m = os.path.dirname(os.path.abspath(__file__))
            mt, mn, chart = _load_move_feature_tables(base_dir_m)
            self.register_buffer("move_type_buf", mt, persistent=False)
            self.register_buffer("move_num_buf", mn, persistent=False)
            self.register_buffer("type_chart_buf", chart, persistent=False)
            if cfg.move_features:
                self.move_type_emb = nn.Embedding(21, 8)
                feat_in_dim = 6 + 8 + 4 + (10 if cfg.damage_features else 0)
                self.move_feat_proj = nn.Sequential(
                    nn.Linear(feat_in_dim, 32),
                    nn.GELU(),
                    nn.Linear(32, 32),
                )
                self.move_cand_key = nn.Linear(16 + 32, 32)
            else:
                self.move_type_emb = None
                self.move_feat_proj = None
                self.move_cand_key = nn.Linear(16, 32)
            self.action_query = nn.Linear(cfg.d_model, 32)
            if cfg.mega_action_head:
                self.mega_action_query = nn.Linear(cfg.d_model, 32)
                self.mega_action_bias = nn.Parameter(
                    torch.zeros(2, 1))
            else:
                self.mega_action_query = None
                self.mega_action_bias = None
            if cfg.switch_features:
                self.switch_feat_proj = nn.Sequential(
                    nn.Linear(SWITCH_FEAT_DIM, 32),
                    nn.GELU(),
                )
                self.switch_cand_key = nn.Linear(cfg.d_model + 32, 32)
            else:
                self.switch_feat_proj = None
                self.switch_cand_key = nn.Linear(cfg.d_model, 32)
            self.gate_head = (
                nn.Sequential(
                    nn.Linear(cfg.d_model, 64),
                    nn.GELU(),
                    nn.Linear(64, 1),
                ) if cfg.factorized_head else None)
        else:
            self.move_cand_emb = None
            self.move_cand_key = None
            self.action_query = None
            self.mega_action_query = None
            self.mega_action_bias = None
            self.switch_cand_key = None
            self.move_type_emb = None
            self.move_feat_proj = None
            self.switch_feat_proj = None
            self.gate_head = None
        if cfg.pointer_head and cfg.switch_mlp:
            self.switch_scorer = nn.Sequential(
                nn.Linear(cfg.d_model * 2, 64),
                nn.GELU(),
                nn.Linear(64, 1),
            )
        else:
            self.switch_scorer = None
        if cfg.switch_threat_features:
            if not cfg.pointer_head:
                raise ValueError(
                    "--switch-threat-features requires --pointer-head")
            self.switch_threat_head = nn.Sequential(
                nn.Linear(cfg.d_model * 2 + SWITCH_THREAT_FEAT_DIM, 64),
                nn.GELU(),
                nn.Linear(64, 1),
            )
            nn.init.zeros_(self.switch_threat_head[2].weight)
            nn.init.zeros_(self.switch_threat_head[2].bias)
        else:
            self.switch_threat_head = None
        if cfg.gate_threat_features:
            if not (cfg.pointer_head and cfg.factorized_head):
                raise ValueError(
                    "--gate-threat-features requires --pointer-head and "
                    "--factorized-head")
            self.gate_threat_head = nn.Sequential(
                nn.Linear(cfg.d_model + GATE_THREAT_FEAT_DIM, 64),
                nn.GELU(),
                nn.Linear(64, 1),
            )
            nn.init.zeros_(self.gate_threat_head[2].weight)
            nn.init.zeros_(self.gate_threat_head[2].bias)
        else:
            self.gate_threat_head = None
        self.value_head = nn.Sequential(
            nn.Linear(cfg.d_model, cfg.d_model),
            nn.GELU(),
            nn.Linear(cfg.d_model, 1),
        )
        if cfg.prior_features:
            self.foe_prior_proj = nn.Sequential(
                nn.Linear(28, 64),
                nn.GELU(),
                nn.Linear(64, cfg.d_model),
            )
            # 小初始化，讓模型從 v27 等價行為開始漸進利用先驗（避免破壞表徵）
            nn.init.normal_(self.foe_prior_proj[2].weight, std=0.01)
            nn.init.zeros_(self.foe_prior_proj[2].bias)
        else:
            self.foe_prior_proj = None
        if cfg.mega_action_head and not cfg.pointer_head:
            raise ValueError("--mega-action-head 需要 --pointer-head")
        if cfg.aux_move_head:
            self.foe_move_head = nn.Sequential(
                nn.Linear(cfg.d_model, cfg.d_model),
                nn.GELU(),
                nn.Linear(cfg.d_model, 128),
            )
        else:
            self.foe_move_head = None

    def _switch_candidate_features(
            self, mon_ids: torch.Tensor, ids_l: torch.Tensor,
            raw_f: torch.Tensor, b: int) -> torch.Tensor:
        """每隻我方寶可夢的換人候選特徵 [B,6,SWITCH_FEAT_DIM]。

        與 move 候選的靜態特徵對稱：場上狀態（HP/板凳/瀕死/異常/能力值/
        能力階級）＋相對敵方 active 的速度差、最佳攻擊招式複合威力與屬性
        相剋、自身屬性防禦面最差弱點／最佳抗性。板凳寶可夢的 boosts 由
        引擎不變量恆為 0；換下再上場的回合成本交由 encoder／slot query。
        """
        ally_ids = mon_ids[:, :TEAM_SIZE, :]
        ally_raw = raw_f[:, :TEAM_SIZE, :]
        foe_ids = mon_ids[:, TEAM_SIZE:2 * TEAM_SIZE, :]
        foe_raw = raw_f[:, TEAM_SIZE:2 * TEAM_SIZE, :]
        active_pos = ally_ids[:, :, 12]
        fainted = mon_ids[:, :TEAM_SIZE, 13].float()
        status_code = mon_ids[:, :TEAM_SIZE, 10].float()
        is_bench = ((active_pos < 0) & (fainted < 0.5)).float()
        status_flag = (status_code > 0).float() * (1.0 - fainted)
        hp = ally_raw[:, :, 0]
        max_hp = ally_raw[:, :, 1] / 300.0
        # stats 欄位 HP/Atk/Def/SpA/SpD/Spe → 取 Atk..Spe 五項
        stats = ally_raw[:, :, 2:8][:, :, 1:6] / 250.0
        boosts = ally_raw[:, :, 8:13] / 6.0

        foe_apos = foe_ids[:, :, 12]
        foe_masks = torch.stack(
            [(foe_apos == 0), (foe_apos == 1)], dim=1).float()  # [B,2,6]
        foe_cnt = foe_masks.sum(dim=2).clamp(min=1.0)           # [B,2]
        present = (foe_masks.sum(dim=2, keepdim=True) > 0.5).float()
        present_f = present.squeeze(-1).unsqueeze(1)            # [B,1,2]
        foe_spe = (foe_masks * foe_raw[:, :, 7].unsqueeze(1)).sum(
            dim=2) / foe_cnt                                    # [B,2]
        ally_spe = ally_raw[:, :, 7]                            # [B,6]
        speed_diff = torch.tanh(
            (ally_spe.unsqueeze(2) - foe_spe.unsqueeze(1)) / 100.0)
        speed_diff = speed_diff * present_f                     # [B,6,2]

        foe_types = foe_ids[:, :, 15:17].clamp(0, 20).long()
        foe_t = (foe_masks.unsqueeze(-1) *
                 foe_types.float().unsqueeze(1)).sum(dim=2).long()
        ally_types = ally_ids[:, :, 15:17].clamp(0, 20).long()
        ally_moves = mon_ids[:, :TEAM_SIZE, 5:9].long()
        midx = ally_moves.clamp(0, 1279)
        m_num = self.move_num_buf[midx]                         # [B,6,4,6]
        m_type = self.move_type_buf[midx]                       # [B,6,4]
        stab_mask = (m_type.unsqueeze(-1) ==
                     ally_types.unsqueeze(2)).any(dim=-1)       # [B,6,4]
        mt_f = m_type.float()
        stab = torch.where(stab_mask, torch.full_like(mt_f, 1.5),
                           torch.full_like(mt_f, 1.0))
        atk = m_type.view(b, TEAM_SIZE, 4, 1, 1).expand(
            b, TEAM_SIZE, 4, 2, 2)
        defi = foe_t.view(b, 1, 1, 2, 2).expand(
            b, TEAM_SIZE, 4, 2, 2)
        mult = self.type_chart_buf[defi, atk]                   # [B,6,4,2,2]
        eff = mult.prod(dim=-1)                                 # [B,6,4,2]
        base_pow = m_num[:, :, :, 0].unsqueeze(-1) * 250.0      # [B,6,4,1]
        proxy = base_pow * stab.unsqueeze(-1) * eff             # [B,6,4,2]
        best_proxy = proxy.max(dim=2).values                    # [B,6,2]
        best_proxy_f = torch.where(
            best_proxy > 0,
            torch.log2(best_proxy.clamp(min=1.0) / 50.0),
            torch.full_like(best_proxy, -4.0))
        best_eff = eff.max(dim=2).values
        best_eff_f = torch.where(
            best_eff > 0, torch.log2(best_eff.clamp(min=0.125)),
            torch.full_like(best_eff, -4.0))
        best_proxy_f = best_proxy_f * present_f
        best_eff_f = best_eff_f * present_f

        # 防禦面：自身屬性對全 18 種攻擊屬性的最差弱點／最佳抗性
        rows = self.type_chart_buf[ally_types]                  # [B,6,2,21]
        inc = rows.prod(dim=2)[:, :, :18]                       # [B,6,18]
        max_weak = torch.log2(inc.max(dim=2).values.clamp(min=0.25))
        min_mult = inc.min(dim=2).values
        best_resist = torch.where(
            min_mult > 0, torch.log2(min_mult.clamp(min=0.125)),
            torch.full_like(min_mult, -4.0))

        feat = torch.cat([
            hp.unsqueeze(-1),
            is_bench.unsqueeze(-1),
            fainted.unsqueeze(-1),
            status_flag.unsqueeze(-1),
            max_hp.unsqueeze(-1),
            stats,
            boosts,
            speed_diff,
            max_weak.unsqueeze(-1),
            best_resist.unsqueeze(-1),
            best_proxy_f,
            best_eff_f,
        ], dim=-1)
        return feat

    def _switch_threat_features(self, mon_ids: torch.Tensor,
                                raw_f: torch.Tensor) -> torch.Tensor:
        """Observable switch candidate threat features [B,6,10].

        For each team member (including bench): best stat-based incoming
        damage fraction from each active foe's visible damaging moves, and
        best outgoing damage fraction to each active foe; plus lethal flags,
        best matchup difference, and safe-incoming indicator. Works in both
        OTS (full moves) and CTS (visible/revealed moves only; zeros for
        unknown). No species/team whitelist; uses only ids/floats + static
        move/type tables.
        """
        b = mon_ids.shape[0]
        ally_ids = mon_ids[:, :TEAM_SIZE, :]
        ally_f = raw_f[:, :TEAM_SIZE, :]
        foe_ids = mon_ids[:, TEAM_SIZE:2 * TEAM_SIZE, :]
        foe_f = raw_f[:, TEAM_SIZE:2 * TEAM_SIZE, :]

        def _stage(x):
            bb = x.clamp(-6.0, 6.0)
            neg_den = (2.0 - bb).clamp(min=0.5)
            return torch.where(bb >= 0.0, (2.0 + bb) / 2.0, 2.0 / neg_den)

        fmask = torch.stack(
            [(foe_ids[:, :, 12] == 0), (foe_ids[:, :, 12] == 1)],
            dim=1).float()                              # [B,2,6]
        foe_tok = (foe_ids.float().unsqueeze(1)
                   * fmask.unsqueeze(-1)).sum(dim=2).long()  # [B,2,17]
        foe_act_f = (foe_f.unsqueeze(1)
                     * fmask.unsqueeze(-1)).sum(dim=2)   # [B,2,28]
        foe_present = ((foe_tok[:, :, 0] > 0)
                       & (foe_act_f[:, :, 0] > 0))       # [B,2]
        cand_present = ((ally_ids[:, :, 0] > 0)
                        & (ally_f[:, :, 0] > 0)).float()  # [B,6]

        # Candidate outgoing move metadata [B,6,4].
        c_mid = ally_ids[:, :, 5:9].long().clamp(0, 1279)
        c_raw_mt = self.move_type_buf[c_mid]
        c_valid = (ally_ids[:, :, 5:9] > 0) & (
            c_raw_mt < len(_TYPE_NAMES))
        c_mt = c_raw_mt.clamp(0, len(_TYPE_NAMES) - 1)
        c_num = self.move_num_buf[c_mid]                # [B,6,4,6]
        c_dmg = (((c_num[..., 2] + c_num[..., 3]) > 0.0)
                 & (c_num[..., 0] > 0.0) & c_valid)
        c_phys = c_num[..., 2] > 0.5
        c_bp = c_num[..., 0] * 250.0
        c_hit = c_num[..., 5]
        c_atk_phys = (ally_f[:, :, 3].unsqueeze(-1)
                      * _stage(ally_f[:, :, 8]).unsqueeze(-1))
        c_atk_spec = (ally_f[:, :, 5].unsqueeze(-1)
                      * _stage(ally_f[:, :, 10]).unsqueeze(-1))
        c_atk = torch.where(c_phys, c_atk_phys, c_atk_spec)
        c_t0 = ally_ids[:, :, 15].clamp(0, 20).view(b, TEAM_SIZE, 1)
        c_t1 = ally_ids[:, :, 16].clamp(0, 20).view(b, TEAM_SIZE, 1)
        c_stab = torch.where((c_mt == c_t0) | (c_mt == c_t1),
                             torch.full_like(c_bp, 1.5),
                             torch.ones_like(c_bp))

        # Outgoing best ds vs each active foe [B,6,2].
        f_def_phys = foe_act_f[:, :, 4] * _stage(foe_act_f[:, :, 9])
        f_def_spec = foe_act_f[:, :, 6] * _stage(foe_act_f[:, :, 11])
        f_t0 = foe_tok[:, :, 15].clamp(0, 20).view(b, 1, 1, 2)
        f_t1 = foe_tok[:, :, 16].clamp(0, 20).view(b, 1, 1, 2)
        c_mte = c_mt.unsqueeze(-1)
        eff_out = (self.type_chart_buf[f_t0, c_mte]
                   * self.type_chart_buf[f_t1, c_mte])   # [B,6,4,2]
        def_out = torch.where(
            c_phys.unsqueeze(-1),
            f_def_phys.view(b, 1, 1, 2),
            f_def_spec.view(b, 1, 1, 2)).clamp(min=1.0)
        out_dmg = ((22.0 * c_bp.unsqueeze(-1)
                    * c_atk.unsqueeze(-1) / def_out) / 50.0 + 2.0) \
            * c_stab.unsqueeze(-1) * eff_out
        f_hp_eff = (foe_act_f[:, :, 0].view(b, 1, 1, 2)
                    * foe_act_f[:, :, 1].view(b, 1, 1, 2)
                    ).clamp(min=1.0)
        frac_out = out_dmg / f_hp_eff
        over_out = (frac_out - 1.0).clamp(min=0.0)
        ds_out = c_hit.unsqueeze(-1) * (
            frac_out.clamp(max=1.0)
            + 0.25 * (frac_out >= 1.0).float()
            - 0.10 * (over_out / (1.0 + over_out)))
        valid_out = (c_dmg.unsqueeze(-1) & (eff_out > 0.0)
                     & foe_present.view(b, 1, 1, 2)
                     & (cand_present.view(b, TEAM_SIZE, 1, 1) > 0.5))
        ds_out = torch.where(valid_out, ds_out, torch.zeros_like(ds_out))
        best_out = ds_out.max(dim=2).values             # [B,6,2]

        # Incoming best ds from active foe visible moves [B,6,2].
        f_mid = foe_tok[:, :, 5:9].long().clamp(0, 1279)
        f_raw_mt = self.move_type_buf[f_mid]
        f_valid = (foe_tok[:, :, 5:9] > 0) & (
            f_raw_mt < len(_TYPE_NAMES))
        f_mt = f_raw_mt.clamp(0, len(_TYPE_NAMES) - 1)
        f_num = self.move_num_buf[f_mid]                # [B,2,4,6]
        f_dmg = (((f_num[..., 2] + f_num[..., 3]) > 0.0)
                 & (f_num[..., 0] > 0.0) & f_valid)
        f_phys = f_num[..., 2] > 0.5
        f_bp = f_num[..., 0] * 250.0
        f_hit = f_num[..., 5]
        f_atk_phys = (foe_act_f[:, :, 3].unsqueeze(-1)
                      * _stage(foe_act_f[:, :, 8]).unsqueeze(-1))
        f_atk_spec = (foe_act_f[:, :, 5].unsqueeze(-1)
                      * _stage(foe_act_f[:, :, 10]).unsqueeze(-1))
        f_atk = torch.where(f_phys, f_atk_phys, f_atk_spec)
        f_t0s = foe_tok[:, :, 15].clamp(0, 20).unsqueeze(-1)
        f_t1s = foe_tok[:, :, 16].clamp(0, 20).unsqueeze(-1)
        f_stab = torch.where((f_mt == f_t0s) | (f_mt == f_t1s),
                             torch.full_like(f_bp, 1.5),
                             torch.ones_like(f_bp))
        c_t0e = ally_ids[:, :, 15].clamp(0, 20).view(
            b, TEAM_SIZE, 1, 1)
        c_t1e = ally_ids[:, :, 16].clamp(0, 20).view(
            b, TEAM_SIZE, 1, 1)
        f_mte = f_mt.view(b, 1, 2, 4)
        eff_in = (self.type_chart_buf[c_t0e, f_mte]
                  * self.type_chart_buf[c_t1e, f_mte])    # [B,6,2,4]
        c_def_phys = (ally_f[:, :, 4] * _stage(ally_f[:, :, 9])
                      ).view(b, TEAM_SIZE, 1, 1)
        c_def_spec = (ally_f[:, :, 6] * _stage(ally_f[:, :, 11])
                      ).view(b, TEAM_SIZE, 1, 1)
        f_phys_e = f_phys.view(b, 1, 2, 4)
        def_in = torch.where(f_phys_e, c_def_phys, c_def_spec).clamp(
            min=1.0)
        in_dmg = ((22.0 * f_bp.view(b, 1, 2, 4)
                   * f_atk.view(b, 1, 2, 4) / def_in) / 50.0 + 2.0) \
            * f_stab.view(b, 1, 2, 4) * eff_in
        c_hp_eff = (ally_f[:, :, 0].view(b, TEAM_SIZE, 1, 1)
                    * ally_f[:, :, 1].view(b, TEAM_SIZE, 1, 1)
                    ).clamp(min=1.0)
        frac_in = in_dmg / c_hp_eff
        over_in = (frac_in - 1.0).clamp(min=0.0)
        ds_in = f_hit.view(b, 1, 2, 4) * (
            frac_in.clamp(max=1.0)
            + 0.25 * (frac_in >= 1.0).float()
            - 0.10 * (over_in / (1.0 + over_in)))
        valid_in = (f_dmg.view(b, 1, 2, 4) & (eff_in > 0.0)
                    & foe_present.view(b, 1, 2, 1)
                    & (cand_present.view(b, TEAM_SIZE, 1, 1) > 0.5))
        ds_in = torch.where(valid_in, ds_in, torch.zeros_like(ds_in))
        best_in = ds_in.max(dim=-1).values              # [B,6,2]

        lethal_in = (best_in >= 0.97).float()
        lethal_out = (best_out >= 0.97).float()
        in_max = best_in.max(dim=-1).values
        out_max = best_out.max(dim=-1).values
        safe_in = ((in_max <= 0.25) & (cand_present > 0.5)).float()
        feats = torch.stack([
            best_in[..., 0], best_in[..., 1],
            lethal_in[..., 0], lethal_in[..., 1],
            best_out[..., 0], best_out[..., 1],
            lethal_out[..., 0], lethal_out[..., 1],
            (out_max - in_max).clamp(-1.0, 1.0),
            safe_in,
        ], dim=-1)
        return feats * cand_present.view(b, TEAM_SIZE, 1)

    def _gate_threat_features(self, mon_ids: torch.Tensor,
                              raw_f: torch.Tensor,
                              st_feat: torch.Tensor) -> torch.Tensor:
        """Slot-level switch-gate context features [B,2,10].

        Summarises the current active member's danger/offense and the best
        available bench alternatives from `_switch_threat_features`:
        [active in_f0, in_f1, max_lethal_in, active out_f0, out_f1,
         active matchup_diff, active hp_ratio, bench_min_incoming_max,
         bench_best_diff, active_safe_in].
        """
        b = mon_ids.shape[0]
        ally_ids = mon_ids[:, :TEAM_SIZE, :]
        ally_f = raw_f[:, :TEAM_SIZE, :]
        active_pos = ally_ids[:, :, 12]
        alive = ((ally_ids[:, :, 0] > 0) & (ally_f[:, :, 0] > 0))
        act_mask = torch.stack(
            [(active_pos == 0), (active_pos == 1)], dim=1).float()  # [B,2,6]
        act_feat = (act_mask.unsqueeze(-1)
                    * st_feat.unsqueeze(1)).sum(dim=2)       # [B,2,10]
        hp_act = (act_mask * ally_f[:, :, 0].unsqueeze(1)).sum(dim=2)
        bench_mask = ((active_pos < 0) & alive).float()      # [B,6]
        has_bench = bench_mask.sum(dim=1, keepdim=True) > 0.5
        bench_in_max = torch.maximum(st_feat[:, :, 0], st_feat[:, :, 1])
        bench_big = torch.where(bench_mask > 0.5, bench_in_max,
                                torch.full_like(bench_in_max, 2.0))
        bench_min_in = torch.where(
            has_bench,
            bench_big.min(dim=1, keepdim=True).values,
            torch.ones_like(bench_big[:, :1]))
        bench_diff = torch.where(
            bench_mask > 0.5, st_feat[:, :, 8],
            torch.full_like(st_feat[:, :, 8], -1.0))
        bench_best_diff = bench_diff.max(dim=1, keepdim=True).values
        bench_min_exp = bench_min_in.expand(-1, 2)
        bench_diff_exp = bench_best_diff.expand(-1, 2)
        return torch.stack([
            act_feat[:, :, 0], act_feat[:, :, 1],
            torch.maximum(act_feat[:, :, 2], act_feat[:, :, 3]),
            act_feat[:, :, 4], act_feat[:, :, 5],
            act_feat[:, :, 8], hp_act,
            bench_min_exp, bench_diff_exp, act_feat[:, :, 9],
        ], dim=-1)

    def _target_candidate_features(self, ids_l: torch.Tensor,
                                   floats_raw: torch.Tensor,
                                   cand_move_ids: torch.Tensor
                                   ) -> torch.Tensor:
        """Generic target-candidate mechanism features [B,2,4move,4tgt,F].

        Uses only observable ids/floats + static tables (ability/item/move/
        type + Mega stone/form mapping). Includes visible Mega evolution
        potential (ability + types) gated by global side mega-used bit.
        """
        b = ids_l.shape[0]
        dev = ids_l.device
        mon_ids = ids_l[:, :NUM_MONS * OBS_MON_IDS].reshape(
            b, NUM_MONS, OBS_MON_IDS)
        mon_f = floats_raw.float()[:, :NUM_MONS * OBS_MON_FLOATS].reshape(
            b, NUM_MONS, OBS_MON_FLOATS)
        ally_ids = mon_ids[:, :TEAM_SIZE, :]
        foe_ids = mon_ids[:, TEAM_SIZE:2 * TEAM_SIZE, :]
        ally_f = mon_f[:, :TEAM_SIZE, :]
        foe_f = mon_f[:, TEAM_SIZE:2 * TEAM_SIZE, :]

        def _slot_tok(side_ids, side_f, slot):
            m = (side_ids[:, :, 12] == float(slot)).float().unsqueeze(-1)
            tok = (side_ids.float() * m).sum(dim=1).long()
            ff = (side_f * m).sum(dim=1)
            return tok, ff

        toks, fs, atk_toks, atk_fs = [], [], [], []
        for s in (0, 1):
            tk, ff = _slot_tok(ally_ids, ally_f, s)
            atk_toks.append(tk)
            atk_fs.append(ff)
            toks.append(tk)
            fs.append(ff)
        for s in (0, 1):
            tk, ff = _slot_tok(foe_ids, foe_f, s)
            toks.append(tk)
            fs.append(ff)
        tgt_tok = torch.stack(toks, dim=1)          # [B,4,17]
        tgt_f = torch.stack(fs, dim=1)              # [B,4,28]
        atk_tok = torch.stack(atk_toks, dim=1)      # [B,2,17]
        atk_f = torch.stack(atk_fs, dim=1)          # [B,2,28]
        glob = ids_l[:, NUM_MONS * OBS_MON_IDS:]    # [B,30]
        # ONNX-exportable bit1 check (avoid bitwise & on non-bool tensors).
        ally_mega_used = torch.remainder(glob[:, 8], 4) >= 2
        foe_mega_used = torch.remainder(glob[:, 17], 4) >= 2
        mega_used = torch.stack([
            ally_mega_used, ally_mega_used,
            foe_mega_used, foe_mega_used], dim=1)   # [B,4]

        tsp = tgt_tok[:, :, 0]
        tforme = tgt_tok[:, :, 1]
        titem_raw = tgt_tok[:, :, 3]
        tabil = tgt_tok[:, :, 2].clamp(
            0, self.tc_ab_benefit.shape[0] - 1)
        titem = titem_raw.clamp(0, self.tc_it_benefit.shape[0] - 1)
        ttyp0 = tgt_tok[:, :, 15].clamp(0, 20)
        ttyp1 = tgt_tok[:, :, 16].clamp(0, 20)
        thp_ratio = tgt_f[:, :, 0]
        tmax_hp = tgt_f[:, :, 1]

        # Visible Mega potential: item + base species/forme -> mega ability/types.
        kk = int(self.tc_mega_item.shape[0])
        match = ((tsp.unsqueeze(-1) == self.tc_mega_base_sp.view(1, 1, kk))
                 & (tforme.unsqueeze(-1) == self.tc_mega_base_forme.view(1, 1, kk))
                 & (titem_raw.unsqueeze(-1) == self.tc_mega_item.view(1, 1, kk)))
        mf = match.float()
        any_mega = match.any(dim=-1)
        mega_forme_sel = (mf * self.tc_mega_forme.view(1, 1, kk).float()
                          ).sum(dim=-1).long()
        mega_abil_sel = (mf * self.tc_mega_ability.view(1, 1, kk).float()
                         ).sum(dim=-1).long().clamp(
            0, self.tc_ab_benefit.shape[0] - 1)
        mega_t0_sel = (mf * self.tc_mega_t0.view(1, 1, kk).float()
                       ).sum(dim=-1).long().clamp(0, 20)
        mega_t1_sel = (mf * self.tc_mega_t1.view(1, 1, kk).float()
                       ).sum(dim=-1).long().clamp(0, 20)
        mega_possible = (any_mega & (~mega_used) & (tsp > 0)
                         & (thp_ratio > 0) & (tforme != mega_forme_sel))

        mraw = cand_move_ids.long().clamp(0, 1279)  # [B,2,4]
        raw_mt = self.move_type_buf[mraw]
        valid_move = (mraw > 0) & (raw_mt < len(_TYPE_NAMES))
        mt = raw_mt.clamp(0, len(_TYPE_NAMES) - 1)  # [B,2,4]
        mnum = self.move_num_buf[mraw]              # [B,2,4,6]
        is_dmg = (((mnum[..., 2] + mnum[..., 3]) > 0.0)
                  & (mnum[..., 0] > 0.0) & valid_move)
        phys = mnum[..., 2] > 0.5
        bp = mnum[..., 0] * 250.0
        hit = mnum[..., 5]

        def _c4(x):
            return x[:, None, None, :]

        def _a4(x):
            return x.unsqueeze(2).unsqueeze(3)

        mt4 = mt.unsqueeze(-1)                      # [B,2,4,1]
        dmg4 = is_dmg.unsqueeze(-1)
        phys4 = phys.unsqueeze(-1)
        bp4 = bp.unsqueeze(-1)
        hit4 = hit.unsqueeze(-1)
        t0e = _c4(ttyp0)
        t1e = _c4(ttyp1)
        able = _c4(tabil)
        iteme = _c4(titem)
        mt0e = _c4(mega_t0_sel)
        mt1e = _c4(mega_t1_sel)
        mable = _c4(mega_abil_sel)
        mpos_e = _c4(mega_possible)
        hp_re = _c4(thp_ratio)
        hp_eff = (_c4(thp_ratio) * _c4(tmax_hp)).clamp(min=1.0)

        eff_cur = (self.type_chart_buf[t0e, mt4]
                   * self.type_chart_buf[t1e, mt4])  # [B,2,4,4]
        eff_mega = (self.type_chart_buf[mt0e, mt4]
                    * self.type_chart_buf[mt1e, mt4])
        wa_cur = ((able == int(self.tc_wa_id)) & phys4).float() * 0.35
        ab_ben_cur = self.tc_ab_benefit[able, mt4] + wa_cur
        it_ben_cur = (self.tc_it_benefit[iteme, mt4]
                      + ((iteme == int(self.tc_wp_id))
                         & (eff_cur > 1.0)).float() * 1.20)
        ab_ben_mega = (self.tc_ab_benefit[mable, mt4]
                       + ((mable == int(self.tc_wa_id)) & phys4).float() * 0.35)
        abil_trig_cur = torch.where(dmg4 & (eff_cur > 0.0),
                                    ab_ben_cur, torch.zeros_like(ab_ben_cur))
        item_trig_cur = torch.where(dmg4 & (eff_cur > 0.0),
                                    it_ben_cur, torch.zeros_like(it_ben_cur))
        trig_cur = abil_trig_cur + item_trig_cur
        mega_trig = torch.where(mpos_e & dmg4 & (eff_mega > 0.0),
                                ab_ben_mega, torch.zeros_like(ab_ben_mega))
        type_imm_cur = eff_cur == 0.0
        ab_imm_cur = self.tc_ab_immune[able, mt4]
        balloon_imm = ((iteme == int(self.tc_air_id))
                       & (mt4 == _TYPE_INDEX["ground"]))
        immune_cur = type_imm_cur | ab_imm_cur | balloon_imm
        immune_mega = ((eff_mega == 0.0) | self.tc_ab_immune[mable, mt4])

        # Stat-based damage proxy (same current-HP fraction semantics as mech)
        mt_a = mt                                  # [B,2,4]
        a0 = atk_tok[:, :, 15].unsqueeze(2)        # [B,2,1]
        a1 = atk_tok[:, :, 16].unsqueeze(2)
        stab_m = torch.where((mt_a == a0) | (mt_a == a1),
                             torch.full_like(bp, 1.5), torch.ones_like(bp))
        stab4 = stab_m.unsqueeze(-1)

        def _stage(x):
            bb = x.clamp(-6.0, 6.0)
            neg_den = (2.0 - bb).clamp(min=0.5)
            return torch.where(bb >= 0.0, (2.0 + bb) / 2.0, 2.0 / neg_den)

        atk_stat = torch.where(
            phys4,
            _a4(atk_f[:, :, 3]) * _stage(_a4(atk_f[:, :, 8])),
            _a4(atk_f[:, :, 5]) * _stage(_a4(atk_f[:, :, 10])))
        def_stat = torch.where(
            phys4,
            _c4(tgt_f[:, :, 4]) * _stage(_c4(tgt_f[:, :, 9])),
            _c4(tgt_f[:, :, 6]) * _stage(_c4(tgt_f[:, :, 11]))).clamp(min=1.0)

        def _ds_for(eff, immune):
            dmg_est = ((22.0 * bp4 * atk_stat / def_stat) / 50.0 + 2.0) \
                * stab4 * eff
            frac = dmg_est / hp_eff
            capped = frac.clamp(max=1.0)
            over = (frac - 1.0).clamp(min=0.0)
            guar = (frac >= 1.0).float()
            ds = hit4 * (capped + 0.25 * guar) - 0.10 * (over / (1.0 + over))
            return torch.where(
                dmg4 & (eff > 0.0) & (~immune), ds, torch.zeros_like(ds))

        ds_cur = _ds_for(eff_cur, immune_cur)
        ds_mega = _ds_for(eff_mega, immune_mega)
        lethal_cur = (dmg4 & (eff_cur > 0.0) & (~immune_cur)
                      & (hp_re > 0.0) & (ds_cur >= 0.97))
        lethal_mega = (mpos_e & dmg4 & (eff_mega > 0.0) & (~immune_mega)
                       & (hp_re > 0.0) & (ds_mega >= 0.97))
        safe_trig = (((trig_cur > 0.0) & (eff_cur > 0.0) & (~lethal_cur))
                     | (mpos_e & (mega_trig > 0.0) & (eff_mega > 0.0)
                        & (~lethal_mega))).float()

        z = torch.zeros_like(eff_cur)
        rel = torch.arange(NUM_TARGETS, device=dev).view(1, 1, 1, NUM_TARGETS)
        sl_idx = torch.arange(2, device=dev).view(1, 2, 1, 1)
        eff_log = torch.where(
            eff_cur > 0.0,
            torch.log(eff_cur.clamp(min=0.125)) / math.log(2.0),
            torch.full_like(eff_cur, -4.0))
        eff_mega_log = torch.where(
            mpos_e & (eff_mega > 0.0),
            torch.log(eff_mega.clamp(min=0.125)) / math.log(2.0),
            torch.zeros_like(eff_mega))
        feats = torch.stack([
            _c4((((tsp > 0) & (thp_ratio > 0)).float())) + z,
            ((rel < 2).float() + z),
            (((rel == sl_idx) & (rel < 2)).float() + z),
            (hp_re + z),
            eff_log,
            (eff_cur > 1.0).float(),
            immune_cur.float(),
            (dmg4.float() + z),
            ds_cur,
            lethal_cur.float(),
            abil_trig_cur,
            item_trig_cur,
            trig_cur,
            (mpos_e.float() + z),
            eff_mega_log,
            (mpos_e & (eff_mega > 1.0)).float(),
            (mpos_e & immune_mega).float(),
            mega_trig,
            torch.where(mpos_e, ds_mega, torch.zeros_like(ds_mega)),
            lethal_mega.float(),
            safe_trig,
        ], dim=-1)
        return feats

    def _action_dmg_features(self, mon_ids: torch.Tensor,
                             raw_f: torch.Tensor,
                             cand_move_ids: torch.Tensor
                             ) -> torch.Tensor:
        """Observable stat/HP/type damage features [B,2,4move,10].

        Mirrors the generic stat-based damage proxy used by
        `_target_candidate_features` so the action head has damage/KO
        context in BOTH OTS and CTS (dataset `move_damage` is all-zero in
        CTS).  Uses only visible ids/floats and static move/type tables.
        Features per move slot:
          ds_f0, ds_f1, lethal_f0, lethal_f1, immune_f0, immune_f1,
          best_ds, ds_sum, lethal_cnt, is_dmg
        """
        b = mon_ids.shape[0]
        ally_ids = mon_ids[:, :TEAM_SIZE, :]
        ally_f = raw_f[:, :TEAM_SIZE, :]
        foe_ids = mon_ids[:, TEAM_SIZE:2 * TEAM_SIZE, :]
        foe_f = raw_f[:, TEAM_SIZE:2 * TEAM_SIZE, :]

        def _slot_feat(side_ids, side_f, slot):
            m = (side_ids[:, :, 12] == float(slot)).float().unsqueeze(-1)
            tok = (side_ids.float() * m).sum(dim=1).long()
            ff = (side_f * m).sum(dim=1)
            return tok, ff

        atk_toks, atk_fs = [], []
        for s in (0, 1):
            tk, ff = _slot_feat(ally_ids, ally_f, s)
            atk_toks.append(tk)
            atk_fs.append(ff)
        atk_tok = torch.stack(atk_toks, dim=1)          # [B,2,17]
        atk_f = torch.stack(atk_fs, dim=1)              # [B,2,28]
        tgt_toks, tgt_fs = [], []
        for s in (0, 1):
            tk, ff = _slot_feat(foe_ids, foe_f, s)
            tgt_toks.append(tk)
            tgt_fs.append(ff)
        tgt_tok = torch.stack(tgt_toks, dim=1)          # [B,2,17]
        tgt_f = torch.stack(tgt_fs, dim=1)              # [B,2,28]

        mraw = cand_move_ids.long().clamp(0, 1279)      # [B,2,4]
        raw_mt = self.move_type_buf[mraw]
        valid_move = (mraw > 0) & (raw_mt < len(_TYPE_NAMES))
        mt = raw_mt.clamp(0, len(_TYPE_NAMES) - 1)      # [B,2,4]
        mnum = self.move_num_buf[mraw]                  # [B,2,4,6]
        is_dmg = (((mnum[..., 2] + mnum[..., 3]) > 0.0)
                  & (mnum[..., 0] > 0.0) & valid_move)
        phys = mnum[..., 2] > 0.5
        bp = mnum[..., 0] * 250.0
        hit = mnum[..., 5]

        def _stage(x):
            bb = x.clamp(-6.0, 6.0)
            neg_den = (2.0 - bb).clamp(min=0.5)
            return torch.where(bb >= 0.0, (2.0 + bb) / 2.0, 2.0 / neg_den)

        # Attacker stats/boosts per active slot, broadcast over move slots.
        atk_phys = (atk_f[:, :, 3].unsqueeze(-1)
                    * _stage(atk_f[:, :, 8]).unsqueeze(-1))
        atk_spec = (atk_f[:, :, 5].unsqueeze(-1)
                    * _stage(atk_f[:, :, 10]).unsqueeze(-1))
        atk_stat = torch.where(phys, atk_phys, atk_spec)   # [B,2,4]
        atk_t0 = atk_tok[:, :, 15].clamp(0, 20).unsqueeze(-1)
        atk_t1 = atk_tok[:, :, 16].clamp(0, 20).unsqueeze(-1)
        stab = torch.where((mt == atk_t0) | (mt == atk_t1),
                           torch.full_like(bp, 1.5), torch.ones_like(bp))

        # Defender stats/types/HP per foe active slot -> [B,1,1,T].
        tf_phys = (tgt_f[:, :, 4].unsqueeze(1).unsqueeze(2)
                   * _stage(tgt_f[:, :, 9]).unsqueeze(1).unsqueeze(2))
        tf_spec = (tgt_f[:, :, 6].unsqueeze(1).unsqueeze(2)
                   * _stage(tgt_f[:, :, 11]).unsqueeze(1).unsqueeze(2))
        def_stat = torch.where(
            phys.unsqueeze(-1), tf_phys, tf_spec).clamp(min=1.0)
        t0 = tgt_tok[:, :, 15].clamp(0, 20).view(b, 1, 1, 2)
        t1 = tgt_tok[:, :, 16].clamp(0, 20).view(b, 1, 1, 2)
        mt_e = mt.unsqueeze(-1)
        eff = (self.type_chart_buf[t0, mt_e]
               * self.type_chart_buf[t1, mt_e])            # [B,2,4,2]
        hp_re = tgt_f[:, :, 0].view(b, 1, 1, 2)
        max_hp = tgt_f[:, :, 1].view(b, 1, 1, 2)
        present = ((tgt_tok[:, :, 0].view(b, 1, 1, 2) > 0)
                   & (hp_re > 0.0))
        hp_eff = (hp_re * max_hp).clamp(min=1.0)
        hit_e = hit.unsqueeze(-1)
        dmg_est = ((22.0 * bp.unsqueeze(-1) * atk_stat.unsqueeze(-1)
                    / def_stat) / 50.0 + 2.0) \
            * stab.unsqueeze(-1) * eff
        frac = dmg_est / hp_eff
        capped = frac.clamp(max=1.0)
        over = (frac - 1.0).clamp(min=0.0)
        raw_ds = hit_e * (capped + 0.25 * (frac >= 1.0).float()
                          - 0.10 * (over / (1.0 + over)))
        valid_hit = is_dmg.unsqueeze(-1) & present & (eff > 0.0)
        ds = torch.where(valid_hit, raw_ds, torch.zeros_like(raw_ds))
        lethal = (valid_hit & (ds >= 0.97)).float()
        immune = (is_dmg.unsqueeze(-1) & present
                  & (eff <= 0.0)).float()
        best_ds = ds.max(dim=-1).values
        ds_sum = ds.sum(dim=-1).clamp(max=1.5)
        lethal_cnt = lethal.sum(dim=-1)
        is_dmg_f = (is_dmg & valid_move).float()
        return torch.stack([
            ds[..., 0], ds[..., 1],
            lethal[..., 0], lethal[..., 1],
            immune[..., 0], immune[..., 1],
            best_ds, ds_sum, lethal_cnt, is_dmg_f,
        ], dim=-1)

    def forward(self, ids: torch.Tensor,
                floats: torch.Tensor,
                is_ots: Optional[torch.Tensor] = None,
                move_damage: Optional[torch.Tensor] = None,
                foe_prior: Optional[torch.Tensor] = None
                ) -> Dict[str, torch.Tensor]:
        b = ids.shape[0]
        ids_l = ids.long()
        mon_ids = ids_l[:, :NUM_MONS * OBS_MON_IDS].view(
            b, NUM_MONS, OBS_MON_IDS)
        glob_ids = ids_l[:, NUM_MONS * OBS_MON_IDS:]
        # entity tokens
        id_parts = []
        for j, (_name, vocab, _dim) in enumerate(MON_ID_SPECS):
            id_parts.append(
                self.mon_id_embs[j](_safe_ids(mon_ids[:, :, j], vocab)))
        id_feat = torch.cat(id_parts, dim=-1)          # [B,12,id_dims]
        raw_f = floats.view(b, NUM_MONS, OBS_MON_FLOATS)
        f = raw_f / self.float_scales
        f = torch.clamp(f, -10.0, 10.0)
        f_feat = self.float_proj(f)                    # [B,12,32]
        mon_tokens = self.mon_in(torch.cat([id_feat, f_feat], dim=-1))
        if self.foe_prior_proj is not None and foe_prior is not None:
            # 團隊條件招式先驗只在 CTS（is_ots=0）啟用；OTS 全公開不需要
            fp_in = foe_prior.float()
            if is_ots is not None:
                fp_in = fp_in * (is_ots.long() == 0).float().view(b, 1, 1)
            pe = self.foe_prior_proj(fp_in)  # [B,2,D]
            foe_apos = mon_ids[:, TEAM_SIZE:2 * TEAM_SIZE, 12]  # [B,6]
            m0 = (foe_apos == 0).unsqueeze(-1).float()
            m1 = (foe_apos == 1).unsqueeze(-1).float()
            add = m0 * pe[:, 0:1, :] + m1 * pe[:, 1:2, :]
            mon_tokens = torch.cat([
                mon_tokens[:, :TEAM_SIZE, :],
                mon_tokens[:, TEAM_SIZE:2 * TEAM_SIZE, :] + add,
            ], dim=1)

        # global token
        g_parts = [
            self.global_id_embs[j](
                _safe_ids(glob_ids[:, j], GLOBAL_ID_VOCAB))
            for j in range(NUM_GLOBAL_IDS)
        ]
        glob_tok = self.global_in(torch.cat(g_parts, dim=-1)).unsqueeze(1)
        if self.mode_emb is not None:
            if is_ots is None:
                mode = torch.zeros(b, dtype=torch.long, device=ids.device)
            else:
                mode = is_ots.long()
            glob_tok = glob_tok + self.mode_emb(mode).unsqueeze(1)
        slots = self.slot_queries.unsqueeze(0).expand(b, -1, -1)
        tokens = torch.cat([mon_tokens, glob_tok, slots], dim=1)
        tokens = tokens + self.pos_emb.unsqueeze(0)
        tokens = self.encoder(tokens)
        tokens = self.final_norm(tokens)
        slot_out = tokens[:, NUM_MONS + 1:, :]          # [B,2,D]
        head = self.slot_head(slot_out)
        mega_action_logits = None
        move_key_for_target = None
        if self.move_cand_emb is not None:
            # ally 6 隻的 active_pos（ids 欄位 12）與招式 ID（5..8）
            ally_ids = mon_ids[:, :TEAM_SIZE, :]
            active_pos = ally_ids[:, :, 12]
            move_ids = ally_ids[:, :, 5:9].float()      # [B,6,4]
            masks = torch.stack(
                [(active_pos == 0), (active_pos == 1)], dim=1).float()
            # [B,2,4]：各場上槽 active 寶可夢的 4 個 move ID
            cand_move_ids = (
                masks.unsqueeze(-1) * move_ids.unsqueeze(1)
            ).sum(dim=2).long()
            m_emb = self.move_cand_emb(
                _safe_ids(cand_move_ids, 1280))         # [B,2,4,16]
            if self.move_feat_proj is not None:
                mid_idx = cand_move_ids.clamp(0, 1279)
                m_num = self.move_num_buf[mid_idx]      # [B,2,4,6]
                m_type = self.move_type_buf[mid_idx]    # [B,2,4]
                type_e = self.move_type_emb(m_type)     # [B,2,4,8]
                foe_ids = mon_ids[:, TEAM_SIZE:2 * TEAM_SIZE, :]
                foe_apos = foe_ids[:, :, 12]            # [B,6]
                foe_types = foe_ids[:, :, 15:17].clamp(0, 20).long()
                foe_masks = torch.stack(
                    [(foe_apos == 0), (foe_apos == 1)], dim=1).float()
                present = foe_masks.sum(dim=2, keepdim=True).clamp(0.0, 1.0)
                foe_t = (foe_masks.unsqueeze(-1) *
                         foe_types.float().unsqueeze(1)).sum(
                    dim=2).long()                       # [B,2,2]
                foe_t = torch.where(
                    present.expand_as(foe_t) > 0.5, foe_t,
                    torch.full_like(foe_t, 19))
                atk = m_type.view(b, 2, 4, 1, 1).expand(b, 2, 4, 2, 2)
                defi = foe_t.view(b, 1, 1, 2, 2).expand(b, 2, 4, 2, 2)
                mult = self.type_chart_buf[defi, atk]   # [B,2,4,2,2]
                eff = mult.prod(dim=-1)                 # [B,2,4,2]
                eff_f = torch.where(
                    eff > 0, torch.log2(eff.clamp(min=0.125)),
                    torch.full_like(eff, -4.0))
                # 複合威力代理：base_power × STAB × 天氣/場地 × 屬性相剋，
                # 避免只給相剋倍率而忽略本系/天氣/場地加成（使用者指出）。
                ally_types = ally_ids[:, :, 15:17].clamp(0, 20).long()
                ally_masks = torch.stack(
                    [(active_pos == 0), (active_pos == 1)], dim=1).float()
                ally_present = ally_masks.sum(
                    dim=2, keepdim=True).clamp(0.0, 1.0)
                ally_t = (ally_masks.unsqueeze(-1) *
                          ally_types.float().unsqueeze(1)).sum(
                    dim=2).long()                       # [B,2,2]
                ally_t = torch.where(
                    ally_present.expand_as(ally_t) > 0.5, ally_t,
                    torch.full_like(ally_t, 19))
                stab_mask = (m_type.unsqueeze(-1) ==
                             ally_t.unsqueeze(2)).any(dim=-1)  # [B,2,4]
                mt_f = m_type.float()
                stab = torch.where(stab_mask, torch.full_like(mt_f, 1.5),
                                   torch.full_like(mt_f, 1.0))
                weather = glob_ids[:, 18].float().unsqueeze(1).unsqueeze(2)
                terrain = glob_ids[:, 20].float().unsqueeze(1).unsqueeze(2)
                sun = (((weather == 1.0) | (weather == 5.0))).float()
                rain = (((weather == 2.0) | (weather == 6.0))).float()
                is_fire = (mt_f == 1.0).float()
                is_water = (mt_f == 2.0).float()
                is_elec = (mt_f == 3.0).float()
                is_grass = (mt_f == 4.0).float()
                is_psy = (mt_f == 10.0).float()
                wmod = (1.0 + 0.5 * sun * is_fire + 0.5 * rain * is_water
                        - 0.5 * rain * is_fire - 0.5 * sun * is_water)
                wmod = wmod * (1.0 + 0.3 * (terrain == 1.0).float() * is_elec
                               + 0.3 * (terrain == 2.0).float() * is_grass
                               + 0.3 * (terrain == 3.0).float() * is_psy)
                base_pow = m_num[..., 0:1] * 250.0    # [B,2,4,1]
                proxy = (base_pow * stab.unsqueeze(-1) *
                         wmod.unsqueeze(-1) * eff)       # [B,2,4,2]
                proxy_f = torch.where(
                    proxy > 0,
                    torch.log2(proxy.clamp(min=1.0) / 50.0),
                    torch.full_like(proxy, -8.0))
                # 註：v18 目標感知 hurt/HP/overkill/命中率特徵與 v19
                # move semantics 73 維特徵皆未優於 v17 複合威力 proxy，
                # 已移除；維持 v17 特徵以保持最佳 checkpoint 相容。
                # --damage-features：C 層 sim_damage_preview 精確傷害/命中
                # 特徵（dataset move_damage [B,2,4,2,5]；OTS 計算、CTS 全 0）。
                if self.cfg.damage_features:
                    if move_damage is None:
                        dfeat = torch.zeros(
                            (b, 2, 4, 10), device=ids.device,
                            dtype=proxy_f.dtype)
                    else:
                        md = move_damage.float()
                        mean_f = md[..., 0]
                        min_f = md[..., 1]
                        max_f = md[..., 2]
                        hit = md[..., 3]
                        exp_cap = hit * mean_f.clamp(max=1.0)
                        over = hit * (mean_f - 1.0).clamp(min=0.0)
                        over_sat = over / (1.0 + over)
                        span = (max_f - min_f).clamp(min=1e-4)
                        ko_cond = torch.where(
                            max_f <= min_f,
                            (mean_f >= 1.0).float(),
                            ((mean_f - 1.0) / span + 0.5).clamp(0.0, 1.0))
                        ko_prob = hit * ko_cond
                        log_mean = torch.where(
                            mean_f > 0,
                            torch.log2(mean_f.clamp(min=0.0625)),
                            torch.full_like(mean_f, -4.0))
                        dfeat = torch.cat([
                            exp_cap.unsqueeze(-1),
                            over_sat.unsqueeze(-1),
                            ko_prob.unsqueeze(-1),
                            log_mean.unsqueeze(-1),
                            hit.unsqueeze(-1),
                        ], dim=-1).reshape(b, 2, 4, 10)
                    feat = self.move_feat_proj(torch.cat(
                        [m_num, type_e, eff_f, proxy_f, dfeat], dim=-1))
                else:
                    feat = self.move_feat_proj(
                        torch.cat([m_num, type_e, eff_f, proxy_f], dim=-1))
                m_key = self.move_cand_key(
                    torch.cat([m_emb, feat], dim=-1))   # [B,2,4,32]
            else:
                m_key = self.move_cand_key(m_emb)       # [B,2,4,32]
            move_key_for_target = m_key
            q = self.action_query(slot_out)             # [B,2,32]
            scale = 32.0 ** 0.5
            move_logits = (q.unsqueeze(2) * m_key).sum(dim=-1) / scale
            if self.action_dmg_head is not None:
                adf = self._action_dmg_features(
                    mon_ids, raw_f, cand_move_ids)   # [B,2,4,10]
                ad_ctx = torch.cat([
                    slot_out.unsqueeze(2).expand(
                        -1, -1, NUM_MOVE_SLOTS, -1),
                    m_key, adf,
                ], dim=-1)
                move_logits = move_logits + self.action_dmg_head(
                    ad_ctx).squeeze(-1)
            if self.mega_action_query is not None:
                mq = self.mega_action_query(slot_out)   # [B,2,32]
                mega_action_logits = (
                    torch.einsum("bsd,bsmd->bsm", mq, m_key) / scale
                    + self.mega_action_bias.view(1, 2, 1))
            # 換人候選必須用 encoder 後的 ally 6 隻 token（含全場上下文），
            # 不是 raw mon_tokens；先前用 raw token 令 switch acc 幾乎為 0。
            ally_tokens = tokens[:, :TEAM_SIZE, :]      # [B,6,D]（encoder 後）
            if self.switch_scorer is not None:
                q_exp = slot_out.unsqueeze(2).expand(
                    -1, -1, TEAM_SIZE, -1)               # [B,2,6,D]
                a_exp = ally_tokens.unsqueeze(1).expand(
                    -1, 2, -1, -1)                       # [B,2,6,D]
                switch_logits = self.switch_scorer(
                    torch.cat([q_exp, a_exp], dim=-1)).squeeze(-1)
            else:
                if self.switch_feat_proj is not None:
                    sw_feat = self._switch_candidate_features(
                        mon_ids, ids_l, raw_f, b)       # [B,6,23]
                    sw_feat_h = self.switch_feat_proj(sw_feat)
                    sw_key = self.switch_cand_key(
                        torch.cat([ally_tokens, sw_feat_h], dim=-1))
                else:
                    sw_key = self.switch_cand_key(ally_tokens)  # [B,6,32]
                switch_logits = torch.einsum(
                    "bsd,btd->bst", q, sw_key) / scale      # [B,2,6]
            st_feat = None
            if (self.switch_threat_head is not None
                    or self.gate_threat_head is not None):
                st_feat = self._switch_threat_features(
                    mon_ids, raw_f)                     # [B,6,10]
            if self.switch_threat_head is not None:
                st_ctx = torch.cat([
                    slot_out.unsqueeze(2).expand(
                        -1, -1, TEAM_SIZE, -1),
                    ally_tokens.unsqueeze(1).expand(-1, 2, -1, -1),
                    st_feat.unsqueeze(1).expand(-1, 2, -1, -1),
                ], dim=-1)
                switch_logits = switch_logits + self.switch_threat_head(
                    st_ctx).squeeze(-1)
            gate_logit = None
            if self.gate_head is not None:
                # 因子化 switch gate：10-way softmax 中給 switch 族一個
                # 獨立偏移量，避免 move 類別數優勢壓垮 switch。
                gate_logit = self.gate_head(slot_out).squeeze(-1)  # [B,2]
                if self.gate_threat_head is not None:
                    gf = self._gate_threat_features(
                        mon_ids, raw_f, st_feat)        # [B,2,10]
                    gate_logit = gate_logit + self.gate_threat_head(
                        torch.cat([slot_out, gf], dim=-1)).squeeze(-1)
                action_logits = torch.cat(
                    [move_logits,
                     switch_logits + gate_logit.unsqueeze(-1)], dim=-1)
            else:
                action_logits = torch.cat(
                    [move_logits, switch_logits], dim=-1)   # [B,2,10]
        else:
            action_logits = head[..., :NUM_ACTION_CLASSES]
            gate_logit = None
        off = NUM_ACTION_CLASSES
        target_logits = head[..., off:off + NUM_TARGETS]
        if self.move_target_head is not None:
            if move_key_for_target is None:
                raise ValueError("move_target_head requires pointer move keys")
            ctx = torch.cat([
                slot_out.unsqueeze(2).expand(-1, -1, NUM_MOVE_SLOTS, -1),
                move_key_for_target,
            ], dim=-1)
            resid = self.move_target_head(ctx)          # [B,2,4move,4tgt]
            target_logits = target_logits.unsqueeze(2) + resid
        if self.target_cand_head is not None:
            if move_key_for_target is None:
                raise ValueError("target_cand_features requires move keys")
            cand_feat = self._target_candidate_features(
                ids_l, floats, cand_move_ids)            # [B,2,4,4,F]
            ctx_s = slot_out.unsqueeze(2).unsqueeze(3).expand(
                -1, -1, NUM_MOVE_SLOTS, NUM_TARGETS, -1)
            ctx_m = move_key_for_target.unsqueeze(3).expand(
                -1, -1, -1, NUM_TARGETS, -1)
            ctx_c = torch.cat([ctx_s, ctx_m, cand_feat], dim=-1)
            cand_resid = self.target_cand_head(ctx_c).squeeze(-1)
            target_logits = target_logits + cand_resid
        mega_logit = head[..., off + NUM_TARGETS]
        tera_logit = head[..., off + NUM_TARGETS + 1]
        value_logit = self.value_head(tokens[:, NUM_MONS, :]).squeeze(-1)
        res = {
            "action": action_logits,
            "target": target_logits,
            "mega": mega_logit,
            "tera": tera_logit,
            "value": value_logit,
        }
        if mega_action_logits is not None:
            res["mega_action"] = mega_action_logits
        if gate_logit is not None:
            res["gate"] = gate_logit
            res["move"] = move_logits
            res["switch"] = switch_logits
        if self.foe_move_head is not None:
            foe_tokens = tokens[:, TEAM_SIZE:2 * TEAM_SIZE, :]
            foe_apos = mon_ids[:, TEAM_SIZE:2 * TEAM_SIZE, 12]
            m0 = (foe_apos == 0).unsqueeze(-1).float()
            m1 = (foe_apos == 1).unsqueeze(-1).float()
            t0 = (foe_tokens * m0).sum(dim=1)
            t1 = (foe_tokens * m1).sum(dim=1)
            foe_tok = torch.stack([t0, t1], dim=1)
            res["foe_move"] = self.foe_move_head(foe_tok)
        return res


def compute_loss_and_stats(
        model: EntityTransformerPolicy, batch: Dict[str, torch.Tensor],
        tcfg: TrainConfig,
        ref_model: Optional[EntityTransformerPolicy] = None
        ) -> Tuple[torch.Tensor, Dict[str, float]]:
    """因子化 BC 損失＋累計計數（供 epoch 加權平均）。

    回傳 (loss, stats)；stats 內 *_sum 為總和、*_n 為樣本數。
    """
    out = model(batch["ids"], batch["floats"], is_ots=batch.get("is_ots"),
                move_damage=batch.get("move_damage"),
                foe_prior=batch.get("foe_prior"))
    kind = batch["action_kind"].long()                 # [B,2]
    b_ = int(kind.shape[0])
    sw_b = batch.get("sample_weight")
    if sw_b is None:
        sw_b = torch.ones(b_, device=kind.device)
    else:
        sw_b = sw_b.float().clamp(min=0.0)
    sw_slot = sw_b.unsqueeze(1)                       # [B,1]
    is_move = kind == KIND_MOVE
    is_switch = kind == KIND_SWITCH
    is_target_only = kind == KIND_TARGET_ONLY
    has_action = is_move | is_switch

    move_slot = batch["action_move_slot"].long()
    sw_idx = batch["action_switch_idx"].long()
    act_label = torch.where(
        is_move,
        move_slot,
        torch.where(is_switch, NUM_MOVE_SLOTS + sw_idx,
                    torch.zeros_like(move_slot)),
    ).clamp(0, NUM_ACTION_CLASSES - 1)

    move_mask = batch["legal_move_mask"].long() & 0x0F
    sw_mask = batch["legal_switch_mask"].long() & 0x3F
    legal10 = move_mask | (sw_mask << NUM_MOVE_SLOTS)   # [B,2] 10-bit
    ar = torch.arange(NUM_ACTION_CLASSES, device=legal10.device)
    legal_bits = ((legal10.unsqueeze(-1) >> ar) & 1).bool()
    # 只保留有合法動作且標籤落於合法遮罩內的槽（log 未出手的 NONE 槽忽略）
    in_legal = ((legal10 >> act_label) & 1).bool() & (legal10 != 0)
    slot_valid = has_action & in_legal

    # 動作損失：手動在「合法子集」上做 label smoothing（B1：不可用
    # F.cross_entropy 的 label_smoothing＋-1e4 遮罩——平滑項會把機率質量
    # 分給被遮成 -1e4 的非法類，單樣本損失被放大約 100 倍且語意錯誤）。
    any_legal = legal_bits.any(dim=-1, keepdim=True)
    safe_bits = torch.where(any_legal, legal_bits, torch.ones_like(legal_bits))
    masked_action = out["action"].float().masked_fill(
        ~safe_bits, float("-inf"))
    logp = torch.log_softmax(masked_action, dim=-1)
    nll = -logp.gather(-1, act_label.unsqueeze(-1)).squeeze(-1)
    n_legal = safe_bits.sum(dim=-1).clamp(min=1).float()
    smooth = -(torch.where(safe_bits, logp,
                           torch.zeros_like(logp)).sum(dim=-1) / n_legal)
    eps = float(tcfg.label_smoothing)
    per_slot = (1.0 - eps) * nll + eps * smooth
    per_slot = torch.where(slot_valid, per_slot, torch.zeros_like(per_slot))
    per_slot_w = per_slot * sw_slot
    # opt-in class-balance weighting: switch / protect / status labels.
    sw_w = float(tcfg.switch_weight)
    pr_w = float(getattr(tcfg, "protect_weight", 1.0))
    st_w = float(getattr(tcfg, "status_weight", 1.0))
    if sw_w != 1.0 or pr_w != 1.0 or st_w != 1.0:
        mon_ids = batch["ids"].long()[:, :NUM_MONS * OBS_MON_IDS].view(
            b_, NUM_MONS, OBS_MON_IDS)
        label_kind = torch.zeros((b_, 2), dtype=torch.long,
                                 device=per_slot.device)
        tbl = _action_class_kind_table(
            os.path.dirname(os.path.abspath(__file__))).to(per_slot.device)
        ms = move_slot.clamp(0, NUM_MOVE_SLOTS - 1)
        for m in range(TEAM_SIZE):
            tok = mon_ids[:, m, :]
            pos = tok[:, 12]
            sp = tok[:, 0]
            for ss in (0, 1):
                sel = (pos == ss) & (sp > 0)
                if not bool(sel.any()):
                    continue
                mids = tok.gather(1, (5 + ms[:, ss]).unsqueeze(1)).squeeze(1)
                kk = tbl[mids.clamp(0, 1279)]
                label_kind[:, ss] = torch.where(sel, kk, label_kind[:, ss])
        w_slot = torch.ones_like(per_slot)
        if sw_w != 1.0:
            w_slot = torch.where(is_switch, torch.full_like(w_slot, sw_w),
                                 w_slot)
        if pr_w != 1.0:
            w_slot = torch.where((label_kind == 1) & is_move,
                                 torch.full_like(w_slot, pr_w), w_slot)
        if st_w != 1.0:
            w_slot = torch.where((label_kind == 2) & is_move,
                                 torch.full_like(w_slot, st_w), w_slot)
        num = (per_slot_w * w_slot).sum()
        den = (slot_valid.float() * sw_slot * w_slot).sum().clamp(min=1e-8)
        action_loss = num / den
        action_ce_sum = per_slot_w.sum()
    else:
        action_ce_sum = per_slot_w.sum()
        action_loss = action_ce_sum / (
            slot_valid.float() * sw_slot).sum().clamp(min=1e-8)
    action_n = slot_valid.sum()
    switch_margin_loss = None
    sm_sum = None
    sm_den = None
    sm_w = float(getattr(tcfg, "switch_margin_weight", 0.0))

    # 目標：僅顯式目標招（action_target_side/slot 為 0/1；否則 255）
    tgt_side = batch["action_target_side"].long()
    tgt_slot = batch["action_target_slot"].long()
    tgt_valid = ((slot_valid & is_move) | is_target_only) \
        & (tgt_side >= 0) & (tgt_side < 2) \
        & (tgt_slot >= 0) & (tgt_slot < 2)
    tgt_label = tgt_side * 2 + tgt_slot
    tgt_label = torch.where(tgt_valid, tgt_label,
                            torch.full_like(tgt_label, INVALID_LABEL))
    tgt_out = out["target"]
    if tgt_out.dim() == 4:
        sel_m = move_slot.clamp(0, NUM_MOVE_SLOTS - 1).view(
            b_, 2, 1, 1).expand(b_, 2, 1, NUM_TARGETS)
        tgt_out = torch.gather(tgt_out, 2, sel_m).squeeze(2)
    tgt_ce_el = F.cross_entropy(
        tgt_out.reshape(-1, NUM_TARGETS),
        tgt_label.reshape(-1),
        ignore_index=INVALID_LABEL,
        label_smoothing=tcfg.label_smoothing,
        reduction="none").reshape_as(tgt_label)
    tgt_w = tgt_valid.float() * sw_slot
    ally_w = float(tcfg.target_ally_weight)
    if ally_w != 1.0:
        tgt_w = tgt_w * torch.where(
            tgt_side == 0,
            torch.full_like(tgt_w, ally_w),
            torch.ones_like(tgt_w))
    mech_w = float(tcfg.target_mech_weight)
    mech_mask = None
    if mech_w != 1.0:
        # 機制式 ally-trigger 監督：只加權「傷害招 + 目標隊友可見對應
        # 觸發特性/道具(WP/吸收/Stamina 等)」的合法 ally target 標籤；
        # 不硬禁用/改動任何合法 target，也不對一般 ally status/非觸發加權。
        mech_mask = _mechanism_ally_target_mask(
            batch, tgt_valid, tgt_side, tgt_slot,
            is_move | is_target_only, move_slot)
        tgt_w = tgt_w * torch.where(
            mech_mask,
            torch.full_like(tgt_w, mech_w),
            torch.ones_like(tgt_w))
    target_ce_sum = (tgt_ce_el * tgt_w).sum()
    target_n = tgt_valid.sum()
    target_loss = target_ce_sum / tgt_w.sum().clamp(min=1e-8)

    move_valid = slot_valid & is_move
    mega_n = move_valid.sum()
    mv_w = move_valid.float() * sw_slot
    mega_el = F.binary_cross_entropy_with_logits(
        out["mega"], batch["action_mega"].float(), reduction="none")
    mega_sum = (mega_el * mv_w).sum()
    mega_loss = mega_sum / mv_w.sum().clamp(min=1e-8)

    tera_n = move_valid.sum()
    tera_el = F.binary_cross_entropy_with_logits(
        out["tera"], batch["action_tera"].float(), reduction="none")
    tera_sum = (tera_el * mv_w).sum()
    tera_loss = tera_sum / mv_w.sum().clamp(min=1e-8)

    win = batch["win"]
    win_valid = win >= 0
    win_n = win_valid.sum()
    win_f = torch.where(win_valid, win, torch.zeros_like(win)).float()
    val_el = F.binary_cross_entropy_with_logits(
        out["value"], win_f, reduction="none")
    val_w = win_valid.float() * sw_b
    value_sum = (val_el * val_w).sum()
    value_loss = value_sum / val_w.sum().clamp(min=1e-8)

    loss = (action_loss
            + tcfg.target_weight * target_loss
            + tcfg.mega_weight * mega_loss
            + tcfg.tera_weight * tera_loss
            + tcfg.value_weight * value_loss)
    if sm_w > 0.0:
        # switch-vs-move 決策 margin 輔助損失：直接監督最終合法 action
        # logits 的 max(switch) vs max(move) gap（與 argmax 決策一致）。
        raw_act = out["action"].float()
        leg_logits = torch.where(
            legal_bits, raw_act, torch.full_like(raw_act, -1e9))
        has_mv = legal_bits[..., :NUM_MOVE_SLOTS].any(dim=-1)
        has_sw = legal_bits[..., NUM_MOVE_SLOTS:].any(dim=-1)
        fam_valid = slot_valid & has_mv & has_sw
        mv_max = leg_logits[..., :NUM_MOVE_SLOTS].max(dim=-1).values
        sw_max = leg_logits[..., NUM_MOVE_SLOTS:].max(dim=-1).values
        gap = torch.where(fam_valid, sw_max - mv_max,
                          torch.zeros_like(sw_max))
        sm_pos_w = float(getattr(tcfg, "switch_margin_pos_weight", 1.0))
        sm_el = F.softplus(torch.where(is_switch, -gap, gap))
        if sm_pos_w != 1.0:
            sm_el = sm_el * torch.where(
                is_switch, torch.full_like(sm_el, sm_pos_w),
                torch.ones_like(sm_el))
        sm_wt = fam_valid.float() * sw_slot
        sm_sum = (sm_el * sm_wt).sum()
        sm_den = sm_wt.sum().clamp(min=1e-8)
        switch_margin_loss = sm_sum / sm_den
        loss = loss + sm_w * switch_margin_loss
    # Action-conditioned Mega head：只在可 Mega 且出招的槽做 BCE（時機監督）
    mega_action_loss = None
    ma_sum_t = torch.zeros((), device=kind.device)
    ma_n = torch.zeros((), dtype=torch.long, device=kind.device)
    ma_logits = None
    ma_valid = None
    if (out.get("mega_action") is not None
            and batch.get("legal_mega_mask") is not None):
        lm = batch["legal_mega_mask"].long()
        ar2 = torch.arange(2, device=lm.device)
        lm_bits = ((lm.unsqueeze(-1) >> ar2) & 1).bool()
        ma_valid = move_valid & lm_bits
        ma_logits = out["mega_action"].float().gather(
            -1, move_slot.clamp(0, 3).unsqueeze(-1)).squeeze(-1)
        ma_el = F.binary_cross_entropy_with_logits(
            ma_logits, batch["action_mega"].float(), reduction="none")
        ma_w = ma_valid.float() * sw_slot
        ma_sum_t = (ma_el * ma_w).sum()
        mega_action_loss = ma_sum_t / ma_w.sum().clamp(min=1e-8)
        ma_n = ma_valid.sum()
        loss = loss + tcfg.mega_action_weight * mega_action_loss
    # 因子化頭輔助損失：族內 CE（move 4 選 1／switch 6 選 1，各自只在
    # 合法子集上 softmax）＋ switch gate BCE；讓 switch 不必在 10-way
    # softmax 中與 move 類別數硬碰，也讓 move/switch 族內排序獨立學習。
    gate_loss = None
    move_aux_loss = None
    switch_aux_loss = None
    if out.get("gate") is not None:
        gate = out["gate"].float()
        move_l = out["move"].float()
        switch_l = out["switch"].float()
        ar_m = torch.arange(NUM_MOVE_SLOTS, device=legal10.device)
        ar_s = torch.arange(NUM_TEAM_SLOTS, device=legal10.device)
        m_bits = ((move_mask.unsqueeze(-1) >> ar_m) & 1).bool()
        s_bits = ((sw_mask.unsqueeze(-1) >> ar_s) & 1).bool()
        m_safe = torch.where(m_bits.any(dim=-1, keepdim=True), m_bits,
                             torch.ones_like(m_bits))
        s_safe = torch.where(s_bits.any(dim=-1, keepdim=True), s_bits,
                             torch.ones_like(s_bits))
        m_logp = torch.log_softmax(
            move_l.masked_fill(~m_safe, -1e9), dim=-1)
        m_ce = -m_logp.gather(
            -1, move_slot.clamp(0, 3).unsqueeze(-1)).squeeze(-1)
        mv_w = move_valid.float() * sw_slot
        move_aux_num = (m_ce * mv_w).sum()
        move_aux_den = mv_w.sum().clamp(min=1e-8)
        move_aux_loss = move_aux_num / move_aux_den
        s_logp = torch.log_softmax(
            switch_l.masked_fill(~s_safe, -1e9), dim=-1)
        s_ce = -s_logp.gather(
            -1, sw_idx.clamp(0, 5).unsqueeze(-1)).squeeze(-1)
        sv = slot_valid & is_switch
        sv_w = sv.float() * sw_slot
        switch_aux_num = (s_ce * sv_w).sum()
        switch_aux_den = sv_w.sum().clamp(min=1e-8)
        switch_aux_loss = switch_aux_num / switch_aux_den
        g_w = slot_valid.float() * sw_slot
        g_bce = F.binary_cross_entropy_with_logits(
            gate, is_switch.float(), reduction="none")
        gp_w = float(getattr(tcfg, "gate_pos_weight", 1.0))
        if gp_w != 1.0:
            g_bce = g_bce * torch.where(
                is_switch, torch.full_like(g_bce, gp_w),
                torch.ones_like(g_bce))
        gate_num = (g_bce * g_w).sum()
        gate_den = g_w.sum().clamp(min=1e-8)
        gate_loss = gate_num / gate_den
        loss = (loss
                + tcfg.gate_weight * gate_loss
                + tcfg.move_aux_weight * move_aux_loss
                + tcfg.switch_aux_weight * switch_aux_loss)
    aux_move_loss = None
    if out.get("foe_move") is not None and \
            batch.get("foe_move_label") is not None:
        fml = batch["foe_move_label"].float()          # [B,2,128]
        fmlog = out["foe_move"].float()
        b_ = fmlog.shape[0]
        ids_l = batch["ids"].long()
        mon = ids_l[:, :NUM_MONS * OBS_MON_IDS].view(
            b_, NUM_MONS, OBS_MON_IDS)
        foe_apos = mon[:, TEAM_SIZE:2 * TEAM_SIZE, 12]
        foe_sp = mon[:, TEAM_SIZE:2 * TEAM_SIZE, 0]
        act0 = ((foe_apos == 0) & (foe_sp != 0)).any(dim=1).float()
        act1 = ((foe_apos == 1) & (foe_sp != 0)).any(dim=1).float()
        active = torch.stack([act0, act1], dim=1)      # [B,2]
        if batch.get("aux_mask") is not None:
            active = active * batch["aux_mask"].float().unsqueeze(-1)
        is_ots_b = batch.get("is_ots")
        if is_ots_b is None:
            is_ots_b = torch.ones(b_, dtype=torch.long,
                                  device=ids_l.device)
        else:
            is_ots_b = is_ots_b.long()
        neg_w = torch.where(
            is_ots_b == 1,
            torch.ones_like(is_ots_b, dtype=torch.float32),
            torch.full_like(is_ots_b, float(tcfg.aux_neg_weight),
                            dtype=torch.float32))
        bce = F.binary_cross_entropy_with_logits(
            fmlog, fml, reduction="none")
        w = fml + (1.0 - fml) * neg_w.view(-1, 1, 1)
        vdim = float(fml.shape[-1])
        aux_num = (bce * w * active.unsqueeze(-1)
                   * sw_b.view(-1, 1, 1)).sum()
        aux_den = (active * sw_b.unsqueeze(1)).sum() * vdim
        aux_den = aux_den.clamp(min=1e-8)
        aux_move_loss = aux_num / aux_den
        loss = loss + tcfg.aux_move_weight * aux_move_loss
    kl_loss = None
    if tcfg.kl_coef > 0.0 and ref_model is not None:
        with torch.no_grad():
            ref_out = ref_model(
                batch["ids"], batch["floats"],
                is_ots=batch.get("is_ots"),
                move_damage=batch.get("move_damage"),
                foe_prior=batch.get("foe_prior"))
        ref_masked = ref_out["action"].float().masked_fill(
            ~safe_bits, float("-inf"))
        ref_logp = torch.log_softmax(ref_masked, dim=-1)
        # 遮罩非法類：0 * (-inf) 會產生 NaN，先以 safe_bits 夾成 0
        kl_terms = torch.where(
            safe_bits,
            ref_logp.exp() * (ref_logp - logp),
            torch.zeros_like(logp))
        kl = kl_terms.sum(dim=-1)
        kl_w = slot_valid.float() * sw_slot
        kl_num = (kl * kl_w).sum()
        kl_den = kl_w.sum().clamp(min=1e-8)
        kl_loss = kl_num / kl_den
        loss = loss + tcfg.kl_coef * kl_loss

    with torch.no_grad():
        pred_action = masked_action.argmax(dim=-1)
        action_correct = (pred_action == act_label) & slot_valid
        action_correct = action_correct.sum()
        sw_true = is_switch & slot_valid
        sw_pred = (pred_action >= NUM_MOVE_SLOTS) & slot_valid
        sw_tp = (sw_true & sw_pred).sum()
        tgt_pred_src = out["target"]
        if tgt_pred_src.dim() == 4:
            sel_m2 = move_slot.clamp(0, NUM_MOVE_SLOTS - 1).view(
                b_, 2, 1, 1).expand(b_, 2, 1, NUM_TARGETS)
            tgt_pred_src = torch.gather(
                tgt_pred_src, 2, sel_m2).squeeze(2)
        target_correct = ((tgt_pred_src.argmax(dim=-1) == tgt_label)
                          & tgt_valid).sum()
        value_correct = ((out["value"] > 0).long() == win.long())
        value_correct = (value_correct & win_valid).sum()
        ma_correct = 0
        if ma_logits is not None and ma_valid is not None:
            ma_pred = (ma_logits > 0.0)
            ma_y = batch["action_mega"] > 0.5
            ma_correct = int(((ma_pred == ma_y) & ma_valid).sum())
        is_none = kind == KIND_NONE
        is_illegal = has_action & ~in_legal
        stats = {
            "action_ce_sum": float(action_ce_sum.detach()),
            "slot_none_n": int(is_none.sum()),
            "slot_illegal_n": int(is_illegal.sum()),
            "slot_total_n": int(kind.numel()),
            "action_loss_sum": float(action_loss.detach()) * int(action_n),
            "action_n": int(action_n),
            "action_correct": int(action_correct),
            "target_ce_sum": float(target_ce_sum.detach()),
            "target_loss_sum": float(target_loss.detach()) * int(target_n),
            "target_n": int(target_n),
            "target_correct": int(target_correct),
            "target_mech_n": int(mech_mask.sum()) if mech_mask is not None else 0,
            "mega_sum": float(mega_sum.detach()),
            "mega_n": int(mega_n),
            "mega_action_sum": float(ma_sum_t.detach()),
            "mega_action_n": int(ma_n),
            "tera_sum": float(tera_sum.detach()),
            "tera_n": int(tera_n),
            "value_sum": float(value_sum.detach()),
            "value_n": int(win_n),
            "value_correct": int(value_correct),
            "action_loss": float(action_loss.detach()),
            "target_loss": float(target_loss.detach()),
            "mega_loss": float(mega_loss.detach()),
            "tera_loss": float(tera_loss.detach()),
            "value_loss": float(value_loss.detach()),
            "switch_tp": int(sw_tp),
            "switch_true_n": int(sw_true.sum()),
            "switch_pred_n": int(sw_pred.sum()),
            "mega_action_correct": int(ma_correct),
        }
        aux_pos_n = 0
        aux_hit_n = 0
        if aux_move_loss is not None:
            pos_slots = (fml.sum(dim=-1) > 0) & (active > 0.5)
            top5 = fmlog.topk(5, dim=-1).indices
            hits = torch.gather(fml, -1, top5).sum(dim=-1) > 0
            aux_pos_n = int(pos_slots.sum())
            aux_hit_n = int((pos_slots & hits).sum())
        if gate_loss is not None:
            gate_l = out["gate"].float()
            gate_correct = (((gate_l > 0) == is_switch) & slot_valid).sum()
            stats.update({
                "gate_correct": int(gate_correct),
                "gate_n": int(slot_valid.sum()),
                "gate_loss_sum": float(gate_num.detach()),
                "gate_loss_n": float(gate_den.detach()),
                "move_aux_loss_sum": float(move_aux_num.detach()),
                "move_aux_loss_n": float(move_aux_den.detach()),
                "switch_aux_loss_sum": float(switch_aux_num.detach()),
                "switch_aux_loss_n": float(switch_aux_den.detach()),
            })
        if aux_move_loss is not None:
            stats.update({
                "aux_move_loss_sum": float(aux_num.detach()),
                "aux_move_loss_n": float(aux_den.detach()),
                "aux_move_n": int(action_n),
                "aux_pos_n": int(aux_pos_n),
                "aux_hit_n": int(aux_hit_n),
            })
        if kl_loss is not None:
            stats.update({
                "kl_loss_sum": float(kl_num.detach()),
                "kl_loss_n": float(kl_den.detach()),
            })
    if switch_margin_loss is not None:
        stats.update({
            "switch_margin_loss_sum": float(sm_sum.detach()),
            "switch_margin_loss_n": float(sm_den.detach()),
        })
    return loss, stats


def _merge_stats(acc: Dict[str, float], add: Dict[str, float]) -> None:
    for k, v in add.items():
        acc[k] = acc.get(k, 0.0) + float(v)


def _summarize_stats(acc: Dict[str, float]) -> Dict[str, float]:
    def _div(num: str, den: str) -> float:
        return acc.get(num, 0.0) / max(1.0, acc.get(den, 0.0))
    return {
        "loss": _div("loss_sum", "loss_batches"),
        "action_loss": _div("action_loss_sum", "action_n"),
        "action_acc": _div("action_correct", "action_n"),
        "target_loss": _div("target_loss_sum", "target_n"),
        "target_acc": _div("target_correct", "target_n"),
        "target_mech_rate": _div("target_mech_n", "target_n"),
        "mega_loss": _div("mega_sum", "mega_n"),
        "mega_action_loss": _div("mega_action_sum", "mega_action_n"),
        "mega_action_acc": _div("mega_action_correct", "mega_action_n"),
        "tera_loss": _div("tera_sum", "tera_n"),
        "value_loss": _div("value_sum", "value_n"),
        "value_acc": _div("value_correct", "value_n"),
        "switch_recall": _div("switch_tp", "switch_true_n"),
        "switch_precision": _div("switch_tp", "switch_pred_n"),
        "gate_acc": _div("gate_correct", "gate_n"),
        "gate_loss": _div("gate_loss_sum", "gate_loss_n"),
        "move_aux_loss": _div("move_aux_loss_sum", "move_aux_loss_n"),
        "switch_aux_loss": _div("switch_aux_loss_sum", "switch_aux_loss_n"),
        "switch_margin_loss": _div("switch_margin_loss_sum", "switch_margin_loss_n"),
        "aux_move_loss": _div("aux_move_loss_sum", "aux_move_loss_n"),
        "aux_pos_top5": _div("aux_hit_n", "aux_pos_n"),
        "kl_loss": _div("kl_loss_sum", "kl_loss_n"),
        "n_slots": acc.get("action_n", 0.0),
        "none_slot_rate": _div("slot_none_n", "slot_total_n"),
        "illegal_slot_rate": _div("slot_illegal_n", "slot_total_n"),
    }


class BcDataset:
    """npz → 常駐 CPU tensor；get_batch(idx) 回傳裝置上的 batch。"""

    _FIELDS = (
        "ids", "floats", "action_kind", "action_move_slot",
        "action_switch_idx", "action_target_side", "action_target_slot",
        "action_mega", "action_tera", "legal_move_mask",
        "legal_switch_mask", "win", "replay_idx", "perspective", "turn",
    )
    # 每批只需搬到裝置的欄位（perspective/turn/replay_idx/is_ots 僅後設）
    _LOSS_FIELDS = (
        "ids", "floats", "action_kind", "action_move_slot",
        "action_switch_idx", "action_target_side", "action_target_slot",
        "action_mega", "action_tera", "legal_move_mask",
        "legal_switch_mask", "win", "is_ots",
    )

    def __init__(self, npz: Dict[str, np.ndarray]) -> None:
        meta = json.loads(str(npz["meta_json"]))
        if meta.get("format") != DATASET_FORMAT:
            raise ValueError(
                f"資料集 format 不符：{meta.get('format')!r} "
                f"(期望 {DATASET_FORMAT})")
        if int(meta.get("obs_schema_version", -1)) != OBS_SCHEMA_VERSION:
            raise ValueError(
                "obs_schema_version 不符："
                f"{meta.get('obs_schema_version')!r} "
                f"(期望 {OBS_SCHEMA_VERSION})——特徵契約已變更，須重新產生資料集")
        ids = npz["ids"]
        floats = npz["floats"]
        if ids.ndim != 2 or ids.shape[1] != OBS_ID_DIM:
            raise ValueError(f"ids shape 不符：{ids.shape}")
        if floats.ndim != 2 or floats.shape[1] != OBS_FLOAT_DIM:
            raise ValueError(f"floats shape 不符：{floats.shape}")
        n = ids.shape[0]
        # 範圍/有限性檢查：避免 _safe_ids 靜默吞掉超界 ID 或 NaN 汙染 loss
        if n:
            mon = ids[:, :NUM_MONS * OBS_MON_IDS].reshape(
                n, NUM_MONS, OBS_MON_IDS)
            for j, (name, vocab, _dim) in enumerate(MON_ID_SPECS):
                mx = int(mon[:, :, j].max())
                if mx >= vocab:
                    raise ValueError(
                        f"ids mon 欄位 {name}({j}) 值 {mx} 超過 vocab {vocab}"
                        "——請更新 train_bc.py MON_ID_SPECS 並記錄 schema 變更")
            gmax = int(ids[:, NUM_MONS * OBS_MON_IDS:].max())
            if gmax >= GLOBAL_ID_VOCAB:
                raise ValueError(
                    f"global ids 值 {gmax} 超過 vocab {GLOBAL_ID_VOCAB}")
            if not np.isfinite(floats).all():
                raise ValueError("floats 含 NaN/Inf——資料集特徵異常")
        self.n = int(n)
        self.meta = meta
        self.tensors: Dict[str, torch.Tensor] = {}
        # ids/floats 已載入區域變數：直接零拷貝轉 tensor（dtype/連續性已對
        # 則不複製），避免重複解壓與 2× 峰值 RAM（複驗 N3）
        self.tensors["ids"] = torch.from_numpy(
            np.ascontiguousarray(ids, dtype=np.int32))
        self.tensors["floats"] = torch.from_numpy(
            np.ascontiguousarray(floats, dtype=np.float32))
        for k in self._FIELDS:
            if k in ("ids", "floats"):
                continue
            if k not in npz:
                raise ValueError(f"資料集缺少欄位 {k!r}")
            arr = np.asarray(npz[k])
            if arr.shape[0] != n:
                raise ValueError(
                    f"欄位 {k!r} 樣本數不符：{arr.shape} vs {n}")
            self.tensors[k] = torch.from_numpy(np.ascontiguousarray(arr))
        # is_ots（選填；舊資料集無此欄 → 依 meta.is_ots 推斷）
        if "is_ots" in npz:
            iso = np.asarray(npz["is_ots"], dtype=np.uint8)
            if iso.shape != (n,):
                raise ValueError(f"is_ots shape 不符：{iso.shape} vs ({n},)")
        else:
            default = 1 if meta.get("is_ots") is True else 0
            if default == 0 and "is_ots" not in meta:
                print("[bc] WARN dataset missing is_ots/meta.is_ots; "
                      "treating all samples as CTS for mode metrics",
                      flush=True)
            iso = np.full((n,), default, dtype=np.uint8)
        self.tensors["is_ots"] = torch.from_numpy(
            np.ascontiguousarray(iso))
        self.is_ots = self.tensors["is_ots"].numpy()
        self.replay_idx = self.tensors["replay_idx"].numpy().astype(np.int64)
        self.replay_ids = ([str(x) for x in np.asarray(npz["replay_ids"])]
                           if "replay_ids" in npz else [])
        # 傷害/命中預覽特徵（選填；舊資料集無此欄）
        self.has_move_damage = "move_damage" in npz
        if self.has_move_damage:
            md = np.asarray(npz["move_damage"], dtype=np.float32)
            if md.shape != (n, 2, 4, 2, 5):
                raise ValueError(
                    f"move_damage shape 不符：{md.shape} vs ({n},2,4,2,5)")
            if n and not np.isfinite(md).all():
                raise ValueError("move_damage 含 NaN/Inf")
            self.tensors["move_damage"] = torch.from_numpy(
                np.ascontiguousarray(md))
        # 敵方 active 團隊條件招式先驗（選填；舊資料集無此欄）
        self.has_foe_prior = "foe_prior" in npz
        if self.has_foe_prior:
            fp = np.asarray(npz["foe_prior"], dtype=np.float32)
            if fp.shape != (n, 2, 28):
                raise ValueError(
                    f"foe_prior shape 不符：{fp.shape} vs ({n},2,28)")
            if n and not np.isfinite(fp).all():
                raise ValueError("foe_prior 含 NaN/Inf")
            self.tensors["foe_prior"] = torch.from_numpy(
                np.ascontiguousarray(fp))
        # PU 輔助招式標籤（選填；[N,2,128] uint8）
        self.has_aux_labels = "foe_move_label" in npz
        if self.has_aux_labels:
            fl = np.asarray(npz["foe_move_label"], dtype=np.uint8)
            if fl.shape != (n, 2, 128):
                raise ValueError(
                    f"foe_move_label shape 不符：{fl.shape} vs ({n},2,128)")
            self.tensors["foe_move_label"] = torch.from_numpy(
                np.ascontiguousarray(fl))
            if "aux_mask" in npz:
                am = np.asarray(npz["aux_mask"], dtype=np.uint8)
                if am.shape != (n,):
                    raise ValueError(
                        f"aux_mask shape 不符：{am.shape} vs ({n},)")
            else:
                am = np.ones((n,), dtype=np.uint8)
            self.tensors["aux_mask"] = torch.from_numpy(
                np.ascontiguousarray(am))
        # AWR 樣本權重（選填；舊資料集預設 1）
        self.has_sample_weight = "sample_weight" in npz
        if self.has_sample_weight:
            sw = np.asarray(npz["sample_weight"], dtype=np.float32)
            if sw.shape != (n,):
                raise ValueError(
                    f"sample_weight shape 不符：{sw.shape} vs ({n},)")
            if n and not np.isfinite(sw).all():
                raise ValueError("sample_weight 含 NaN/Inf")
            self.tensors["sample_weight"] = torch.from_numpy(
                np.ascontiguousarray(sw))
        # legal_mega_mask（選填；[N] uint8 bit0/1，mega_action_head 訓練必需）
        self.has_legal_mega = "legal_mega_mask" in npz
        if self.has_legal_mega:
            lm = np.asarray(npz["legal_mega_mask"], dtype=np.uint8)
            if lm.shape != (n,):
                raise ValueError(
                    f"legal_mega_mask shape 不符：{lm.shape} vs ({n},)")
            self.tensors["legal_mega_mask"] = torch.from_numpy(
                np.ascontiguousarray(lm))
        # 資料集內容指紋（供 resume 比對，避免同 count 但換了資料靜默續訓）
        h = hashlib.sha256()
        h.update(np.ascontiguousarray(ids, dtype=np.int32).tobytes())
        h.update(np.ascontiguousarray(floats, dtype=np.float32).tobytes())
        if self.has_move_damage:
            h.update(np.ascontiguousarray(
                np.asarray(npz["move_damage"], dtype=np.float32)).tobytes())
        if self.has_foe_prior:
            h.update(np.ascontiguousarray(
                np.asarray(npz["foe_prior"], dtype=np.float32)).tobytes())
        if self.has_aux_labels:
            h.update(np.ascontiguousarray(
                np.asarray(npz["foe_move_label"], dtype=np.uint8)).tobytes())
        if self.has_sample_weight:
            h.update(np.ascontiguousarray(
                np.asarray(npz["sample_weight"], dtype=np.float32)).tobytes())
        if self.has_legal_mega:
            h.update(np.ascontiguousarray(
                np.asarray(npz["legal_mega_mask"], dtype=np.uint8)).tobytes())
        for _k in ("action_kind", "action_move_slot", "action_switch_idx",
                   "action_target_side", "action_target_slot",
                   "action_mega", "action_tera", "win", "perspective",
                   "turn", "is_ots"):
            h.update(np.ascontiguousarray(
                np.asarray(npz[_k] if _k != "is_ots" else iso,
                           dtype=np.int64)).tobytes())
        h.update(np.asarray(npz["replay_ids"]).astype(str).tobytes())
        h.update(np.asarray(npz["replay_turns"], dtype=np.int64).tobytes())
        self.fingerprint = h.hexdigest()

    def get_batch(self, idx: torch.Tensor,
                  device: torch.device) -> Dict[str, torch.Tensor]:
        batch = {}
        for k in self._LOSS_FIELDS:
            v = self.tensors[k][idx].to(device=device, non_blocking=True)
            if k == "ids":
                v = v.long()
            elif k == "floats":
                v = v.float()
            batch[k] = v
        if self.has_move_damage:
            batch["move_damage"] = self.tensors["move_damage"][idx].to(
                device=device, non_blocking=True).float()
        if self.has_foe_prior:
            batch["foe_prior"] = self.tensors["foe_prior"][idx].to(
                device=device, non_blocking=True).float()
        if self.has_aux_labels:
            batch["foe_move_label"] = self.tensors["foe_move_label"][idx].to(
                device=device, non_blocking=True)
            batch["aux_mask"] = self.tensors["aux_mask"][idx].to(
                device=device, non_blocking=True)
        if self.has_sample_weight:
            batch["sample_weight"] = self.tensors["sample_weight"][idx].to(
                device=device, non_blocking=True).float()
        if self.has_legal_mega:
            batch["legal_mega_mask"] = self.tensors[
                "legal_mega_mask"][idx].to(
                device=device, non_blocking=True)
        return batch


def split_replays(n_replays: int, val_frac: float,
                  seed: int,
                  replay_modes: Optional[List[int]] = None
                  ) -> Tuple[List[int], List[int]]:
    """以 replay 為單位切分 train/val（避免同場對局同時落入兩邊洩漏）。

    replay_modes（每場 1=OTS 0=CTS）存在時照模式分層切分：每組各自隨機取
    val_frac（至少 1 場、至多 len-1），避免小樣本 OTS 在 val 缺席或過少。
    """
    all_idx = list(range(n_replays))
    if n_replays <= 1 or val_frac <= 0.0:
        return all_idx, []
    rng = np.random.RandomState(seed)
    if replay_modes is None or len(replay_modes) != n_replays:
        n_val = int(round(n_replays * val_frac))
        n_val = max(1, min(n_replays - 1, n_val))
        perm = rng.permutation(n_replays).tolist()
        return sorted(perm[n_val:]), sorted(perm[:n_val])
    groups: Dict[int, List[int]] = {}
    for i, m in enumerate(replay_modes):
        groups.setdefault(int(m), []).append(i)
    train: List[int] = []
    val: List[int] = []
    for m in sorted(groups):
        idxs = groups[m]
        if len(idxs) <= 1:
            train.extend(idxs)
            continue
        n_val_g = int(round(len(idxs) * val_frac))
        n_val_g = max(1, min(len(idxs) - 1, n_val_g))
        perm = rng.permutation(len(idxs)).tolist()
        ordered = [idxs[j] for j in perm]
        val.extend(ordered[:n_val_g])
        train.extend(ordered[n_val_g:])
    return sorted(train), sorted(val)


class _SplitData:
    """以 replay 集合切出 train/val 的樣本索引（每 epoch 可重算）。"""

    def __init__(self, ds: BcDataset, train_replays: List[int],
                 val_replays: List[int]) -> None:
        tr = set(train_replays)
        va = set(val_replays)
        self.train_idx: List[int] = []
        self.val_idx: List[int] = []
        for i, r in enumerate(ds.replay_idx.tolist()):
            if r in tr:
                self.train_idx.append(i)
            elif r in va:
                self.val_idx.append(i)

    def train_tensor(self) -> torch.Tensor:
        return torch.tensor(self.train_idx, dtype=torch.long)

    def val_tensor(self) -> torch.Tensor:
        return torch.tensor(self.val_idx, dtype=torch.long)


def _make_scheduler(optimizer: torch.optim.Optimizer, warmup_steps: int,
                    total_steps: int) -> torch.optim.lr_scheduler.LambdaLR:
    total_steps = max(1, int(total_steps))
    warmup_steps = max(0, min(int(warmup_steps), total_steps))

    def _factor(step: int) -> float:
        if warmup_steps > 0 and step < warmup_steps:
            return float(step + 1) / float(warmup_steps)
        prog = (step - warmup_steps) / float(max(1, total_steps - warmup_steps))
        prog = min(1.0, max(0.0, prog))
        return 0.05 + 0.95 * 0.5 * (1.0 + math.cos(math.pi * prog))

    return torch.optim.lr_scheduler.LambdaLR(optimizer, lr_lambda=_factor)


def _capture_rng(use_cuda: bool) -> Dict[str, object]:
    state = {
        "python": random.getstate(),
        "numpy": np.random.get_state(),
        "torch": torch.get_rng_state(),
    }
    if use_cuda and torch.cuda.is_available():
        state["cuda"] = torch.cuda.get_rng_state_all()
    return state


def _restore_rng(state: Dict[str, object], use_cuda: bool) -> None:
    if not state:
        return
    if "python" in state:
        random.setstate(state["python"])  # type: ignore[arg-type]
    if "numpy" in state:
        np.random.set_state(state["numpy"])  # type: ignore[arg-type]
    if "torch" in state:
        torch.set_rng_state(state["torch"])  # type: ignore[arg-type]
    if use_cuda and torch.cuda.is_available() and "cuda" in state:
        # 跨 Kaggle session 可能 GPU 數（1 vs 2）或 CUDA/torch 版本不同；
        # RNG state 只用於 dropout 復現，best-effort 還原，失敗不應中斷續訓。
        try:
            n_dev = int(torch.cuda.device_count())
            for i, st in enumerate(list(state["cuda"])):
                if i >= n_dev:
                    break
                torch.cuda.set_rng_state(st, i)
        except Exception as exc:  # noqa: BLE001
            print("[bc] WARN restore cuda rng failed (ignored): "
                  f"{exc}", flush=True)


def _atomic_save(obj: dict, path: str) -> None:
    os.makedirs(os.path.dirname(os.path.abspath(path)), exist_ok=True)
    tmp = path + ".tmp"
    with open(tmp, "wb") as fp:
        torch.save(obj, fp)
        fp.flush()
        os.fsync(fp.fileno())
    os.replace(tmp, path)
    # fsync 目錄（POSIX；Windows 無此語意，忽略失敗）確保 rename 耐久
    try:
        dfd = os.open(os.path.dirname(os.path.abspath(path)), os.O_RDONLY)
        try:
            os.fsync(dfd)
        finally:
            os.close(dfd)
    except OSError:
        pass


def save_checkpoint(path: str, model: EntityTransformerPolicy,
                    optimizer: torch.optim.Optimizer,
                    scheduler: torch.optim.lr_scheduler.LambdaLR,
                    scaler, mcfg: ModelConfig, tcfg: TrainConfig,
                    epoch: int, batches_done: int, global_step: int,
                    best_val: float, use_cuda: bool,
                    data_meta: dict, args_meta: dict) -> None:
    obj = {
        "format": CKPT_FORMAT,
        "obs_schema_version": OBS_SCHEMA_VERSION,
        "torch_version": torch.__version__,
        "model_config": dataclasses.asdict(mcfg),
        "train_config": dataclasses.asdict(tcfg),
        "model": {k: v.detach().cpu()
                  for k, v in model.state_dict().items()},
        "optimizer": optimizer.state_dict(),
        "scheduler": scheduler.state_dict(),
        "scaler": scaler.state_dict() if scaler is not None else None,
        "epoch": int(epoch),
        "batches_done": int(batches_done),
        "global_step": int(global_step),
        "best_val": float(best_val),
        "rng": _capture_rng(use_cuda),
        "data_meta": data_meta,
        "args": args_meta,
    }
    _atomic_save(obj, path)


def load_checkpoint(path: str) -> dict:
    try:
        ckpt = torch.load(path, map_location="cpu", weights_only=False)
    except TypeError:  # PyTorch < 2.0 無 weights_only 參數
        ckpt = torch.load(path, map_location="cpu")
    if ckpt.get("format") != CKPT_FORMAT:
        raise ValueError(f"checkpoint format 不符：{ckpt.get('format')!r}")
    if int(ckpt.get("obs_schema_version", -1)) != OBS_SCHEMA_VERSION:
        raise ValueError("checkpoint obs_schema_version 不符")
    return ckpt


def _resolve_resume_path(resume: Optional[str], out_dir: str) -> Optional[str]:
    if not resume:
        return None
    if resume == "latest":
        return os.path.join(out_dir, "latest.pt")
    return resume


def _add_loss(acc: Dict[str, float], loss: torch.Tensor) -> None:
    acc["loss_sum"] = acc.get("loss_sum", 0.0) + float(loss.detach())
    acc["loss_batches"] = acc.get("loss_batches", 0.0) + 1.0


def _autocast_ctx(enabled: bool):
    if not enabled:
        return contextlib.nullcontext()
    if hasattr(torch, "amp") and hasattr(torch.amp, "autocast"):
        return torch.amp.autocast(device_type="cuda", dtype=torch.float16)
    return torch.cuda.amp.autocast(enabled=True)


def _make_grad_scaler(enabled: bool):
    if not enabled:
        return None
    if hasattr(torch, "amp") and hasattr(torch.amp, "GradScaler"):
        return torch.amp.GradScaler("cuda", enabled=True)
    return torch.cuda.amp.GradScaler(enabled=True)


@torch.no_grad()
def _run_validation_subset(model: EntityTransformerPolicy, ds: BcDataset,
                           idx: torch.Tensor, device: torch.device,
                           tcfg: TrainConfig,
                           batch_size: int) -> Dict[str, float]:
    acc: Dict[str, float] = {}
    nb = max(1, int(math.ceil(len(idx) / batch_size)))
    for bi in range(nb):
        sub = idx[bi * batch_size:(bi + 1) * batch_size]
        if len(sub) == 0:
            continue
        batch = ds.get_batch(sub, device)
        loss, stats = compute_loss_and_stats(model, batch, tcfg)
        _merge_stats(acc, stats)
        _add_loss(acc, loss)
    return _summarize_stats(acc)


@torch.no_grad()
def run_validation(model: EntityTransformerPolicy, ds: BcDataset,
                   idx: torch.Tensor, device: torch.device,
                   tcfg: TrainConfig, batch_size: int) -> Dict[str, float]:
    model.eval()
    out = _run_validation_subset(model, ds, idx, device, tcfg, batch_size)
    if len(idx) and ds.is_ots is not None:
        idx_np = idx.detach().cpu().numpy()
        modes = ds.is_ots[idx_np]
        for name, flag in (("ots", 1), ("cts", 0)):
            sel_np = idx_np[modes == flag]
            if len(sel_np) == 0:
                continue
            sel = torch.from_numpy(sel_np.astype(np.int64))
            sub = _run_validation_subset(
                model, ds, sel, device, tcfg, batch_size)
            for k, v in sub.items():
                out[f"{name}_{k}"] = v
    model.train()
    return out


def _prune_periodic(out_dir: str, keep: int) -> None:
    if keep <= 0:
        return
    try:
        names = [n for n in os.listdir(out_dir)
                 if n.startswith("ckpt_epoch") and n.endswith(".pt")
                 and "_end_" not in n]
    except OSError:
        return
    if len(names) <= keep:
        return
    # 檔名 ckpt_epoch{03d}_step{06d}.pt 零填充 → 字典序即時間序
    names.sort()
    for n in names[:-keep]:
        try:
            os.remove(os.path.join(out_dir, n))
        except OSError:
            pass


def _log_metrics(out_dir: str, rec: dict) -> None:
    os.makedirs(out_dir, exist_ok=True)
    with open(os.path.join(out_dir, "metrics.jsonl"), "a",
              encoding="utf-8") as fp:
        fp.write(json.dumps(rec, ensure_ascii=False, sort_keys=True) + "\n")


def train(args: argparse.Namespace) -> int:
    if args.epochs <= 0:
        raise ValueError("--epochs 必須 > 0")
    if args.batch_size <= 0:
        raise ValueError("--batch-size 必須 > 0")
    if args.lr <= 0:
        raise ValueError("--lr 必須 > 0")
    if not 0.0 <= args.val_frac < 1.0:
        raise ValueError("--val-frac 必須在 [0, 1)")
    if args.grad_clip <= 0:
        raise ValueError("--grad-clip 必須 > 0")
    if not 0.0 <= args.label_smoothing < 1.0:
        raise ValueError("--label-smoothing 必須在 [0, 1)")
    for _name in ("weight_decay", "target_weight", "mega_weight",
                  "tera_weight", "value_weight", "switch_weight",
                  "protect_weight", "status_weight",
                  "switch_margin_weight", "switch_margin_pos_weight",
                  "move_aux_weight", "switch_aux_weight", "gate_weight",
                  "gate_pos_weight",
                  "aux_move_weight", "aux_neg_weight", "mega_action_weight",
                  "kl_coef"):
        if getattr(args, _name) < 0:
            raise ValueError(f"--{_name.replace('_', '-')} 必須 >= 0")
    if args.switch_weight <= 0:
        raise ValueError("--switch-weight 必須 > 0")
    if args.protect_weight <= 0:
        raise ValueError("--protect-weight 必須 > 0")
    if args.status_weight <= 0:
        raise ValueError("--status-weight 必須 > 0")
    if args.gate_pos_weight <= 0:
        raise ValueError("--gate-pos-weight 必須 > 0")
    if args.switch_margin_pos_weight <= 0:
        raise ValueError("--switch-margin-pos-weight 必須 > 0")
    if args.target_ally_weight <= 0:
        raise ValueError("--target-ally-weight 必須 > 0")
    if args.target_mech_weight <= 0:
        raise ValueError("--target-mech-weight 必須 > 0")
    if args.factorized_head and not args.pointer_head:
        raise ValueError("--factorized-head 需同時開啟 --pointer-head")
    if args.switch_features and not args.pointer_head:
        raise ValueError("--switch-features 需同時開啟 --pointer-head")
    if args.damage_features and not args.move_features:
        raise ValueError("--damage-features 需同時開啟 --move-features")
    if args.prior_features and not args.pointer_head:
        raise ValueError("--prior-features 需同時開啟 --pointer-head")
    if args.max_steps < 0:
        raise ValueError("--max-steps 必須 >= 0")
    if args.save_every_steps < 0:
        raise ValueError("--save-every-steps 必須 >= 0")
    if args.ots_repeat < 1:
        raise ValueError("--ots-repeat 必須 >= 1")

    device_str = args.device
    if device_str == "auto":
        device_str = "cuda" if torch.cuda.is_available() else "cpu"
    device = torch.device(device_str)
    use_cuda = device.type == "cuda"
    if use_cuda:
        torch.backends.cudnn.benchmark = True
    print(f"[bc] device={device} data={args.data} out={args.out_dir}",
          flush=True)

    # 固定種子（前向/權重初始化可重現；資料排列另以 Generator 固定）
    random.seed(args.seed)
    np.random.seed(args.seed)
    torch.manual_seed(args.seed)
    if use_cuda:
        torch.cuda.manual_seed_all(args.seed)

    npz = np.load(args.data, allow_pickle=False)
    ds = BcDataset(npz)
    n_replays = int(npz["replay_ids"].shape[0])
    npz.close()
    if args.damage_features and not ds.has_move_damage:
        raise ValueError(
            "--damage-features 需要資料集含 move_damage 欄位"
            "（用新版 build_bc_dataset.py 重建資料集）")
    if args.prior_features and not ds.has_foe_prior:
        raise ValueError(
            "--prior-features 需要資料集含 foe_prior 欄位"
            "（用新版 build_bc_dataset.py 重建資料集）")
    if args.aux_move_head and not ds.has_aux_labels:
        raise ValueError(
            "--aux-move-head 需要資料集含 foe_move_label 欄位"
            "（用新版 build_bc_dataset.py 重建資料集）")
    # 每場 replay 的模式（1=OTS 0=CTS；若同場混合樣本標 -1）；供分層切分
    replay_modes: List[Optional[int]] = [None] * n_replays
    for _i, _r in enumerate(ds.replay_idx.tolist()):
        _m = int(ds.is_ots[_i])
        if replay_modes[_r] is None:
            replay_modes[_r] = _m
        elif replay_modes[_r] != _m:
            replay_modes[_r] = -1
    modes_int = [int(x) if x is not None else -1 for x in replay_modes]
    train_replays, val_replays = split_replays(
        n_replays, args.val_frac, args.seed, modes_int)
    split = _SplitData(ds, train_replays, val_replays)
    if len(split.train_idx) == 0:
        raise ValueError(
            "訓練集為空——資料集樣本數=0 或 val_frac 切分後無訓練樣本")
    train_idx = split.train_tensor()
    val_idx = split.val_tensor()
    if args.ots_repeat > 1:
        # Only oversample real OTS rows; synthetic OTS rows already carry
        # explicit sample_weight and must not be silently doubled.
        # Dataset convention: synthetic replay_ids start with "syn_" (or
        # "ho_syn_"); real replay_ids never do.
        ots_mask = ds.is_ots[train_idx.numpy()] == 1
        if ds.replay_ids:
            row_syn = np.asarray([
                str(ds.replay_ids[int(r)]).startswith("syn_")
                for r in ds.replay_idx], dtype=bool)
            real_ots = ots_mask & (~row_syn[train_idx.numpy()])
        else:
            real_ots = ots_mask
        ots_rows = train_idx[torch.from_numpy(real_ots)]
        if int(ots_rows.numel()) > 0:
            train_idx = torch.cat(
                [train_idx] + [ots_rows] * (args.ots_repeat - 1))
    n_train = int(train_idx.numel())
    n_val = int(val_idx.numel())
    batches_per_epoch = int(math.ceil(n_train / args.batch_size))
    total_steps = batches_per_epoch * args.epochs
    print(f"[bc] samples total={ds.n} train={n_train} val={n_val} "
          f"replays train={len(train_replays)} val={len(val_replays)} "
          f"batches/epoch={batches_per_epoch} total_steps={total_steps}",
          flush=True)
    meta = ds.meta
    if isinstance(meta, dict) and meta.get("approximations"):
        print(f"[bc] dataset is approximate (resync/EV0): "
              f"{len(meta['approximations'])} noted approximations",
              flush=True)

    mcfg = ModelConfig(
        d_model=args.d_model, n_layers=args.n_layers,
        n_heads=args.n_heads, ff_dim=args.ff_dim, dropout=args.dropout,
        mode_embed=args.mode_embed, pointer_head=args.pointer_head,
        switch_mlp=args.switch_mlp, move_features=args.move_features,
        damage_features=args.damage_features,
        prior_features=args.prior_features,
        aux_move_head=args.aux_move_head,
        factorized_head=args.factorized_head,
        switch_features=args.switch_features,
        mega_action_head=args.mega_action_head,
        move_target_head=args.move_target_head,
        target_cand_features=args.target_cand_features,
        action_dmg_features=args.action_dmg_features,
        switch_threat_features=args.switch_threat_features,
        gate_threat_features=args.gate_threat_features)
    tcfg = TrainConfig(
        label_smoothing=args.label_smoothing,
        target_weight=args.target_weight,
        target_ally_weight=args.target_ally_weight,
        target_mech_weight=args.target_mech_weight,
        mega_weight=args.mega_weight,
        tera_weight=args.tera_weight,
        value_weight=args.value_weight,
        switch_weight=args.switch_weight,
        protect_weight=args.protect_weight,
        status_weight=args.status_weight,
        switch_margin_weight=args.switch_margin_weight,
        switch_margin_pos_weight=args.switch_margin_pos_weight,
        move_aux_weight=args.move_aux_weight,
        switch_aux_weight=args.switch_aux_weight,
        gate_weight=args.gate_weight,
        gate_pos_weight=args.gate_pos_weight,
        aux_move_weight=args.aux_move_weight,
        aux_neg_weight=args.aux_neg_weight,
        mega_action_weight=args.mega_action_weight,
        kl_coef=args.kl_coef)
    model = EntityTransformerPolicy(mcfg).to(device)
    _cur_cfg_d = dataclasses.asdict(mcfg)
    if args.init_from:
        _init_ck = load_checkpoint(args.init_from)
        _init_mcfg = ModelConfig(**_init_ck["model_config"])
        _init_cfg_d = dataclasses.asdict(_init_mcfg)
        _diff_keys = {k for k in _cur_cfg_d
                      if _init_cfg_d.get(k) != _cur_cfg_d[k]}
        _optional_partial = {"mega_action_head", "move_target_head",
                             "target_cand_features", "action_dmg_features",
                             "switch_threat_features",
                             "gate_threat_features"}
        if _diff_keys and _diff_keys <= _optional_partial:
            # 允許從舊 checkpoint 初始化新增 head（mega_action / move_target
            # / target_cand_features）：共用權重載入，新模組權重保留初始化。
            _res = model.load_state_dict(_init_ck["model"], strict=False)
            _bad_missing = [
                k for k in _res.missing_keys
                if not k.startswith(("mega_action_query.",
                                     "mega_action_bias",
                                     "move_target_head.",
                                     "target_cand_head.",
                                     "action_dmg_head.",
                                     "switch_threat_head.",
                                     "gate_threat_head."))]
            if _res.unexpected_keys or _bad_missing:
                raise ValueError(
                    "init_from partial load 失敗："
                    f"missing={_bad_missing} unexpected={_res.unexpected_keys}")
            print(f"[bc] init model weights (partial: keep new "
                  f"head weights) from {args.init_from}", flush=True)
        else:
            if _diff_keys:
                raise ValueError(
                    "init_from model_config 與目前 args 不一致："
                    f"{_init_cfg_d} vs {_cur_cfg_d}")
            model.load_state_dict(_init_ck["model"])
            print(f"[bc] init model weights from {args.init_from}",
                  flush=True)
    ref_model = None
    if float(args.kl_coef) > 0.0:
        _ref_path = args.ref_ckpt or args.init_from
        if not _ref_path:
            raise ValueError("--kl-coef > 0 需要 --ref-ckpt 或 --init-from")
        _ref_ck = load_checkpoint(_ref_path)
        _ref_mcfg = ModelConfig(**_ref_ck["model_config"])
        _ref_d = dataclasses.asdict(_ref_mcfg)
        _diff_ref = {k for k in _cur_cfg_d if _ref_d.get(k) != _cur_cfg_d[k]}
        if _diff_ref - {"mega_action_head", "move_target_head",
                        "target_cand_features", "action_dmg_features",
                        "switch_threat_features",
                        "gate_threat_features"}:
            raise ValueError(
                "ref_ckpt model_config 與目前 args 不一致："
                f"diff={_diff_ref}")
        ref_model = EntityTransformerPolicy(_ref_mcfg).to(device)
        ref_model.load_state_dict(_ref_ck["model"])
        ref_model.eval()
        for _p in ref_model.parameters():
            _p.requires_grad_(False)
        print(f"[bc] KL ref model from {_ref_path} coef={args.kl_coef}",
              flush=True)
    n_params = sum(p.numel() for p in model.parameters())
    print(f"[bc] model params={n_params} config={dataclasses.asdict(mcfg)}",
          flush=True)

    # 標準 weight decay 分組：embedding / LayerNorm / bias 不做 decay
    no_decay_ids = set()
    for _m in model.modules():
        if isinstance(_m, (nn.Embedding, nn.LayerNorm)):
            for _p in _m.parameters(recurse=False):
                no_decay_ids.add(id(_p))
    decay_params, no_decay_params = [], []
    for _name, _p in model.named_parameters():
        if not _p.requires_grad:
            continue
        if (id(_p) in no_decay_ids or _p.ndim < 2
                or _name.endswith(".bias")):
            no_decay_params.append(_p)
        else:
            decay_params.append(_p)
    optimizer = torch.optim.AdamW(
        [
            {"params": decay_params, "weight_decay": args.weight_decay},
            {"params": no_decay_params, "weight_decay": 0.0},
        ],
        lr=args.lr)
    eff_warmup = (min(args.warmup_steps, max(1, total_steps // 10))
                  if args.warmup_steps > 0 else 0)
    if eff_warmup != args.warmup_steps:
        print(f"[bc] warmup capped {args.warmup_steps} -> {eff_warmup} "
              f"(10% of total_steps={total_steps})", flush=True)
    scheduler = _make_scheduler(optimizer, eff_warmup, total_steps)
    use_amp = bool(use_cuda and args.amp)
    scaler = _make_grad_scaler(use_amp)

    os.makedirs(args.out_dir, exist_ok=True)
    data_meta = {
        "n_samples": ds.n,
        "n_replays": n_replays,
        "n_train": n_train,
        "n_val": n_val,
        "train_replays": train_replays,
        "val_replays": val_replays,
        "split_strategy": "stratified_is_ots",
        "val_ots_replays": int(sum(1 for r in val_replays
                                   if modes_int[r] == 1)),
        "val_cts_replays": int(sum(1 for r in val_replays
                                   if modes_int[r] == 0)),
        "ots_repeat": int(args.ots_repeat),
        "seed": args.seed,
        "val_frac": args.val_frac,
        "batch_size": args.batch_size,
        "obs_schema_version": OBS_SCHEMA_VERSION,
        "dataset_format": meta.get("format"),
        "approximate": bool(meta.get("approximations")),
        "source_paths": meta.get("source_paths", []),
        "obs_mode": meta.get("obs_mode"),
        "dataset_fingerprint": ds.fingerprint,
        "mode_samples": {
            "ots": int((ds.is_ots == 1).sum()),
            "cts": int((ds.is_ots == 0).sum()),
        },
    }
    args_meta = {
        "data": os.path.abspath(args.data),
        "out_dir": os.path.abspath(args.out_dir),
        "epochs": args.epochs,
        "batch_size": args.batch_size,
        "lr": args.lr,
        "weight_decay": args.weight_decay,
        "warmup_steps": eff_warmup,
        "warmup_steps_requested": args.warmup_steps,
        "total_steps": total_steps,
        "grad_clip": args.grad_clip,
        "val_frac": args.val_frac,
        "seed": args.seed,
        "max_steps": args.max_steps,
        "save_every_steps": args.save_every_steps,
        "keep_periodic": args.keep_periodic,
        "amp": bool(use_amp),
        "mode_embed": bool(args.mode_embed),
        "ots_repeat": int(args.ots_repeat),
        "pointer_head": bool(args.pointer_head),
        "switch_mlp": bool(args.switch_mlp),
        "switch_weight": float(args.switch_weight),
        "protect_weight": float(args.protect_weight),
        "status_weight": float(args.status_weight),
        "switch_margin_weight": float(args.switch_margin_weight),
        "switch_margin_pos_weight": float(args.switch_margin_pos_weight),
        "move_features": bool(args.move_features),
        "damage_features": bool(args.damage_features),
        "prior_features": bool(args.prior_features),
        "aux_move_head": bool(args.aux_move_head),
        "factorized_head": bool(args.factorized_head),
        "switch_features": bool(args.switch_features),
        "gate_weight": float(args.gate_weight),
        "gate_pos_weight": float(args.gate_pos_weight),
        "move_aux_weight": float(args.move_aux_weight),
        "switch_aux_weight": float(args.switch_aux_weight),
        "init_from": args.init_from,
        "ref_ckpt": args.ref_ckpt,
        "kl_coef": float(args.kl_coef),
    }

    start_epoch = 0
    start_batch = 0
    global_step = 0
    best_val = float("inf")
    resume_path = _resolve_resume_path(args.resume, args.out_dir)
    if resume_path:
        if not os.path.isfile(resume_path):
            raise FileNotFoundError(f"resume checkpoint 不存在：{resume_path}")
        # best.pt 可能只存在於 checkpoint 來源目錄（跨 session 搬 latest.pt
        # 時漏搬 best.pt）→ 補複製，避免新目錄永遠沒有 best.pt。
        best_dst = os.path.join(args.out_dir, "best.pt")
        if not os.path.isfile(best_dst):
            best_src = os.path.join(
                os.path.dirname(os.path.abspath(resume_path)), "best.pt")
            if (os.path.isfile(best_src)
                    and os.path.abspath(best_src) != os.path.abspath(best_dst)):
                os.makedirs(args.out_dir, exist_ok=True)
                shutil.copy2(best_src, best_dst)
                print(f"[bc] copied best.pt from {best_src}", flush=True)
        ckpt = load_checkpoint(resume_path)
        ck_tv = ckpt.get("torch_version")
        if ck_tv and ck_tv != torch.__version__:
            print(f"[bc] WARN resume torch version differs: "
                  f"ckpt={ck_tv} now={torch.__version__}", flush=True)
        ck_mcfg = ModelConfig(**ckpt["model_config"])
        if dataclasses.asdict(ck_mcfg) != dataclasses.asdict(mcfg):
            raise ValueError(
                "resume 模型架構與 --d-model/--n-layers/... 不一致："
                f"ckpt={dataclasses.asdict(ck_mcfg)} vs "
                f"args={dataclasses.asdict(mcfg)}")
        ck_data = ckpt.get("data_meta") or {}
        for _key in ("n_samples", "n_replays", "n_train", "n_val",
                     "train_replays", "val_replays", "seed", "val_frac",
                     "batch_size", "dataset_fingerprint", "mode_samples",
                     "obs_mode", "split_strategy", "ots_repeat"):
            if _key in ck_data and ck_data[_key] != data_meta[_key]:
                raise ValueError(
                    "resume 資料集/切分參數不符（" + _key + "）："
                    f"ckpt={ck_data[_key]!r} vs now={data_meta[_key]!r}"
                    "——請用相同 --seed/--val-frac/--batch-size 與資料集")
        ck_tcfg = ckpt.get("train_config")
        if ck_tcfg and ck_tcfg != dataclasses.asdict(tcfg):
            print("[bc] WARN resume train_config differs: "
                  f"ckpt={ck_tcfg} vs now={dataclasses.asdict(tcfg)}",
                  flush=True)
        ck_total = (ckpt.get("args") or {}).get("total_steps")
        if ck_total is not None and int(ck_total) != total_steps:
            print(f"[bc] WARN total_steps changed {ck_total} -> "
                  f"{total_steps}; cosine LR shape differs from original",
                  flush=True)
        model.load_state_dict(ckpt["model"])
        optimizer.load_state_dict(ckpt["optimizer"])
        scheduler.load_state_dict(ckpt["scheduler"])
        if scaler is not None and ckpt.get("scaler") is not None:
            scaler.load_state_dict(ckpt["scaler"])
        start_epoch = int(ckpt["epoch"])
        start_batch = int(ckpt["batches_done"])
        global_step = int(ckpt["global_step"])
        best_val = float(ckpt.get("best_val", float("inf")))
        _restore_rng(ckpt.get("rng", {}), use_cuda)
        print(f"[bc] resumed {resume_path}: epoch={start_epoch} "
              f"batch={start_batch} step={global_step} "
              f"best_val={best_val:.6f}", flush=True)

    model.train()
    for epoch in range(start_epoch, args.epochs):
        # 每 epoch 資料排列由 (seed, epoch) 決定性生成 → 斷點續訓可從
        # batches_done 精確跳過已訓練批次（同 epoch 同順序）。用 numpy
        # RandomState 而非 torch.randperm：跨 torch 版本排列穩定。
        rng_ep = np.random.RandomState(
            (args.seed * 1000003 + epoch) & 0x7FFFFFFF)
        perm = torch.from_numpy(
            rng_ep.permutation(n_train).astype(np.int64))
        skip_batches = start_batch if epoch == start_epoch else 0
        if skip_batches > batches_per_epoch:
            raise ValueError(
                f"checkpoint batches_done={skip_batches} > "
                f"batches_per_epoch={batches_per_epoch}")
        if skip_batches == batches_per_epoch:
            skip_batches = 0
        acc: Dict[str, float] = {}
        t0 = time.time()
        n_batches_run = 0
        stopped_mid_epoch = False
        for bi in range(skip_batches, batches_per_epoch):
            if args.max_steps and global_step >= args.max_steps:
                stopped_mid_epoch = True
                break
            sub_pos = perm[bi * args.batch_size:(bi + 1) * args.batch_size]
            sub_idx = train_idx[sub_pos]
            batch = ds.get_batch(sub_idx, device)
            if use_amp:
                with _autocast_ctx(True):
                    loss, stats = compute_loss_and_stats(
                        model, batch, tcfg, ref_model=ref_model)
            else:
                loss, stats = compute_loss_and_stats(
                    model, batch, tcfg, ref_model=ref_model)
            if not torch.isfinite(loss):
                raise FloatingPointError(
                    f"non-finite loss at epoch={epoch} batch={bi} "
                    f"step={global_step}: {loss.item()}")
            optimizer.zero_grad(set_to_none=True)
            if scaler is not None:
                scaler.scale(loss).backward()
                scaler.unscale_(optimizer)
                torch.nn.utils.clip_grad_norm_(
                    model.parameters(), args.grad_clip)
                scaler.step(optimizer)
                scaler.update()
            else:
                loss.backward()
                torch.nn.utils.clip_grad_norm_(
                    model.parameters(), args.grad_clip)
                optimizer.step()
            scheduler.step()
            global_step += 1
            n_batches_run += 1
            _merge_stats(acc, stats)
            _add_loss(acc, loss)
            if args.save_every_steps > 0 and \
                    global_step % args.save_every_steps == 0:
                done_in_epoch = bi + 1
                if done_in_epoch >= batches_per_epoch:
                    ck_epoch, ck_batch = epoch + 1, 0
                else:
                    ck_epoch, ck_batch = epoch, done_in_epoch
                save_checkpoint(
                    os.path.join(args.out_dir, "latest.pt"),
                    model, optimizer, scheduler, scaler, mcfg, tcfg,
                    ck_epoch, ck_batch, global_step, best_val,
                    use_cuda, data_meta, args_meta)
                per_name = (f"ckpt_epoch{epoch:03d}_"
                            f"step{global_step:06d}.pt")
                save_checkpoint(
                    os.path.join(args.out_dir, per_name),
                    model, optimizer, scheduler, scaler, mcfg, tcfg,
                    ck_epoch, ck_batch, global_step, best_val,
                    use_cuda, data_meta, args_meta)
                _prune_periodic(args.out_dir, args.keep_periodic)
                cur = _summarize_stats(acc)
                print(f"[bc] step={global_step} epoch={epoch} "
                      f"loss={cur['loss']:.4f} "
                      f"action_acc={cur['action_acc']:.3f} "
                      f"value_acc={cur['value_acc']:.3f} "
                      f"lr={scheduler.get_last_lr()[0]:.2e} "
                      f"({time.time() - t0:.1f}s) -> saved latest.pt",
                      flush=True)
        train_stats = _summarize_stats(acc)
        if n_batches_run == 0:
            # 進入本輪時已達 max_steps：直接收尾（不重複存檔）
            break
        val_stats: Dict[str, float] = {}
        if n_val > 0:
            val_stats = run_validation(
                model, ds, val_idx, device, tcfg, args.batch_size)
            v_modes = ds.is_ots[val_idx.detach().cpu().numpy()]
            val_stats["val_ots_n"] = int((v_modes == 1).sum())
            val_stats["val_cts_n"] = int((v_modes == 0).sum())
        monitor = val_stats.get("loss", train_stats["loss"]) if n_val > 0 \
            else train_stats["loss"]
        improved = monitor < best_val
        if improved:
            best_val = monitor
        if stopped_mid_epoch:
            # 於 epoch 中途達 max_steps：記住目前位置，下次續訓可續
            next_epoch = epoch
            next_batch = min(batches_per_epoch,
                             skip_batches + n_batches_run)
        else:
            next_epoch = epoch + 1
            next_batch = 0
        save_checkpoint(
            os.path.join(args.out_dir, "latest.pt"),
            model, optimizer, scheduler, scaler, mcfg, tcfg,
            next_epoch, next_batch, global_step, best_val,
            use_cuda, data_meta, args_meta)
        if getattr(args, "save_epoch_checkpoints", False):
            save_checkpoint(
                os.path.join(
                    args.out_dir,
                    f"ckpt_epoch{epoch:03d}_end_step{global_step:06d}.pt"),
                model, optimizer, scheduler, scaler, mcfg, tcfg,
                next_epoch, next_batch, global_step, best_val,
                use_cuda, data_meta, args_meta)
        if improved:
            save_checkpoint(
                os.path.join(args.out_dir, "best.pt"),
                model, optimizer, scheduler, scaler, mcfg, tcfg,
                next_epoch, next_batch, global_step, best_val,
                use_cuda, data_meta, args_meta)
        rec = {
            "epoch": epoch,
            "global_step": global_step,
            "train": train_stats,
            "val": val_stats,
            "monitor": monitor,
            "best_val": best_val,
            "improved": bool(improved),
            "lr": float(scheduler.get_last_lr()[0]),
            "elapsed_sec": round(time.time() - t0, 3),
        }
        _log_metrics(args.out_dir, rec)
        mode_note = ""
        if n_val > 0:
            for _m in ("ots", "cts"):
                if f"{_m}_loss" in val_stats:
                    mode_note += (f" val_{_m}_loss={val_stats[f'{_m}_loss']:.4f}"
                                  f" val_{_m}_acc="
                                  f"{val_stats[f'{_m}_action_acc']:.3f}")
            mode_note += (f" val_sw_rec="
                          f"{val_stats.get('switch_recall', 0.0):.3f}"
                          f" val_sw_pre="
                          f"{val_stats.get('switch_precision', 0.0):.3f}")
            mode_note += (f" val_n(ots/cts)="
                          f"{val_stats.get('val_ots_n', 0)}/"
                          f"{val_stats.get('val_cts_n', 0)}")
        print(f"[bc] epoch={epoch} step={global_step} "
              f"train_loss={train_stats['loss']:.4f} "
              f"train_action_acc={train_stats['action_acc']:.3f}"
              + (f" val_loss={val_stats.get('loss', 0.0):.4f} "
                 f"val_action_acc={val_stats.get('action_acc', 0.0):.3f}"
                 if n_val > 0 else "")
              + mode_note
              + f" lr={scheduler.get_last_lr()[0]:.2e} "
              + ("*" if improved else "")
              + f" ({time.time() - t0:.1f}s)", flush=True)
        if stopped_mid_epoch or (args.max_steps
                                 and global_step >= args.max_steps):
            print(f"[bc] reached max_steps={args.max_steps}; stopping",
                  flush=True)
            break
    print(f"[bc] done global_step={global_step} best_val={best_val:.6f} "
          f"out={args.out_dir}", flush=True)
    return 0


def build_arg_parser() -> argparse.ArgumentParser:
    ap = argparse.ArgumentParser(
        description="Phase 2 BC（Entity-Transformer）雲端訓練——"
                    "必含 checkpoint 續訓；嚴禁本機訓練")
    ap.add_argument("--data", required=True, help="bc_npz_v1 .npz 資料集")
    ap.add_argument("--out-dir", default="checkpoints/bc",
                    help="checkpoint/metrics 輸出目錄")
    ap.add_argument("--resume", default=None,
                    help="斷點續訓：'latest' 或 checkpoint 路徑")
    ap.add_argument("--epochs", type=int, default=20)
    ap.add_argument("--batch-size", type=int, default=256)
    ap.add_argument("--lr", type=float, default=3e-4)
    ap.add_argument("--weight-decay", type=float, default=1e-2)
    ap.add_argument("--warmup-steps", type=int, default=500)
    ap.add_argument("--grad-clip", type=float, default=1.0)
    ap.add_argument("--val-frac", type=float, default=0.1,
                    help="依 replay 切分驗證集比例（0=不切）")
    ap.add_argument("--seed", type=int, default=42)
    ap.add_argument("--device", default="auto",
                    choices=("auto", "cuda", "cpu"))
    ap.add_argument("--amp", action=argparse.BooleanOptionalAction,
                    default=True, help="CUDA 上使用 FP16 AMP（預設開）")
    ap.add_argument("--max-steps", type=int, default=0,
                    help=">0 時於指定 global step 停止（煙霧測試用）")
    ap.add_argument("--save-every-steps", type=int, default=500,
                    help="週期自動存檔間隔（0=僅 epoch 存檔）")
    ap.add_argument("--keep-periodic", type=int, default=2,
                    help="保留最近幾個週期 checkpoint（0=不刪）")
    ap.add_argument("--save-epoch-checkpoints",
                    action=argparse.BooleanOptionalAction, default=False,
                    help="每個 epoch 結束另存 ckpt_epoch*_end_step*.pt 供選模")
    # 模型架構
    ap.add_argument("--d-model", type=int, default=128)
    ap.add_argument("--n-layers", type=int, default=3)
    ap.add_argument("--n-heads", type=int, default=4)
    ap.add_argument("--ff-dim", type=int, default=256)
    ap.add_argument("--dropout", type=float, default=0.1)
    ap.add_argument("--mode-embed", action=argparse.BooleanOptionalAction,
                    default=False,
                    help="將 is_ots 模式 embedding 加入 global token（預設關）")
    ap.add_argument("--ots-repeat", type=int, default=1,
                    help="訓練集 OTS 樣本重複倍數（緩解 OTS/CTS 不平衡；預設 1）")
    ap.add_argument("--pointer-head", action=argparse.BooleanOptionalAction,
                    default=False,
                    help="候選打分動作頭（move ID embedding / ally token "
                         "打分；消除招式槽順序偏誤；預設關）")
    ap.add_argument("--switch-mlp", action=argparse.BooleanOptionalAction,
                    default=False,
                    help="pointer head 的換人候選改用 MLP scorer（query+"
                         "ally token；預設關）")
    ap.add_argument("--switch-weight", type=float, default=1.0,
                    help="action loss 中 switch 樣本權重（緩解 switch 預測率過低）")
    ap.add_argument("--protect-weight", type=float, default=1.0,
                    help="action loss 中 Protect 家族標籤權重（class balance）")
    ap.add_argument("--status-weight", type=float, default=1.0,
                    help="action loss 中非 Protect status 招式標籤權重")
    ap.add_argument("--switch-margin-weight", type=float, default=0.0,
                    help="switch-vs-move decision-margin 輔助損失權重"
                         "（0=關閉；以最終合法 action logits 的 max switch"
                         " − max move gap 做 softplus margin BCE）")
    ap.add_argument("--switch-margin-pos-weight", type=float, default=1.0,
                    help="switch margin BCE 正例（switch）權重")
    ap.add_argument("--move-features", action=argparse.BooleanOptionalAction,
                    default=False,
                    help="pointer head 加入靜態 move 特徵（type/power/priority/"
                         "category/accuracy/STAB/天氣場地複合 proxy）與屬性相剋；"
                         "需要 moves.csv 與 type_chart.json（或 repo dex）")
    ap.add_argument("--damage-features", action=argparse.BooleanOptionalAction,
                    default=False,
                    help="pointer head 招式候選加入 C 層精確傷害/命中預覽特徵"
                         "（move_damage，OTS 計算；需資料集含 move_damage）")
    ap.add_argument("--prior-features", action=argparse.BooleanOptionalAction,
                    default=False,
                    help="敵方 active mon token 加入 CTS 團隊條件招式先驗特徵"
                         "（foe_prior [B,2,28]；需資料集含 foe_prior）")
    ap.add_argument("--aux-move-head", action=argparse.BooleanOptionalAction,
                    default=False,
                    help="PU auxiliary 對手 active 招式 multi-label head"
                         "（128 詞彙；需資料集含 foe_move_label）")
    ap.add_argument("--init-from", default=None,
                    help="只載入 checkpoint 模型權重作為初始化（非 resume）")
    ap.add_argument("--ref-ckpt", default=None,
                    help="KL 正則參考模型 checkpoint（預設同 --init-from）")
    ap.add_argument("--kl-coef", type=float, default=0.0,
                    help="action 分佈 KL(ref||model) 係數（需 --ref-ckpt）")
    ap.add_argument("--factorized-head", action=argparse.BooleanOptionalAction,
                    default=False,
                    help="因子化 switch gate＋move/族內 CE 輔助損失")
    ap.add_argument("--switch-features", action=argparse.BooleanOptionalAction,
                    default=False,
                    help="pointer head 換人候選加入 23 維靜態/場況特徵"
                         "（HP/板凳/能力值/對敵速度差/最佳攻擊威力/防禦面）")
    ap.add_argument("--move-target-head", action=argparse.BooleanOptionalAction,
                    default=False,
                    help="action-conditioned target head: target logits "
                         "[B,2,4move,4target] = base + move-conditioned "
                         "residual; requires --pointer-head")
    ap.add_argument("--target-cand-features",
                    action=argparse.BooleanOptionalAction, default=False,
                    help="target head 加通用 target-candidate 機制特徵"
                         "（屬性相剋/觸發 ability-item/HP lethal/可見 Mega "
                         "形態能力與屬性）；需 --pointer-head --move-target-head")
    ap.add_argument("--action-dmg-features",
                    action=argparse.BooleanOptionalAction, default=False,
                    help="action pointer head 加 observable 狀態傷害特徵"
                         "（attacker/defender stats+boosts+HP+type 推估 ds/"
                         "lethal/免疫，OTS/CTS 都有效，不依賴 CTS 全零的 "
                         "move_damage）；需 --pointer-head --move-features")
    ap.add_argument("--switch-threat-features",
                    action=argparse.BooleanOptionalAction, default=False,
                    help="switch head 加 observable context 威脅特徵"
                         "（每個 candidate 對 active foe 的 incoming/outgoing "
                         "ds/lethal/safe 10 維；含 CTS visible moves fallback）；"
                         "zero-init residual switch_threat_head；需 --pointer-head")
    ap.add_argument("--gate-threat-features",
                    action=argparse.BooleanOptionalAction, default=False,
                    help="factorized gate_head 加 slot-level switch 威脅 context "
                         "（active incoming/outgoing ds/diff/hp + bench safest/"
                         "best diff，共 10 維）；zero-init gate_threat_head；"
                         "需 --pointer-head --factorized-head")
    ap.add_argument("--mega-action-head", action=argparse.BooleanOptionalAction,
                    default=False,
                    help="action-conditioned Mega head：輸出 [B,2,4] 每招式槽"
                         " Mega logit（需 --pointer-head 與資料集 legal_mega_mask）")
    # 損失權重
    ap.add_argument("--label-smoothing", type=float, default=0.02)
    ap.add_argument("--target-weight", type=float, default=0.5)
    ap.add_argument("--target-ally-weight", type=float, default=1.0,
                    help="target CE 對 ally target (target_side=0) 的權重；"
                         "預設 1，>1 強化隊友目標學習但不移除任何合法 target")
    ap.add_argument("--target-mech-weight", type=float, default=1.0,
                    help="機制式 ally-trigger 監督：只對『傷害招 + ally 目標"
                         "可見對應觸發特性/道具(Storm Drain/Justified/"
                         "Stamina/Weakness Policy 等)』的合法 ally target 標籤"
                         "乘上此權重；不改變任何合法 target/action")
    ap.add_argument("--mega-weight", type=float, default=0.2)
    ap.add_argument("--tera-weight", type=float, default=0.2)
    ap.add_argument("--value-weight", type=float, default=0.5)
    ap.add_argument("--gate-weight", type=float, default=0.5,
                    help="factorized head 的 switch gate BCE 權重")
    ap.add_argument("--gate-pos-weight", type=float, default=1.0,
                    help="factorized switch gate BCE 正例（switch）權重，"
                         "class-balanced 監督；預設 1.0")
    ap.add_argument("--move-aux-weight", type=float, default=0.5,
                    help="factorized head 的 move 族內 CE 權重")
    ap.add_argument("--switch-aux-weight", type=float, default=0.5,
                    help="factorized head 的 switch 族內 CE 權重")
    ap.add_argument("--aux-move-weight", type=float, default=0.2,
                    help="PU auxiliary move head 損失權重")
    ap.add_argument("--aux-neg-weight", type=float, default=0.05,
                    help="CTS PU 未標記 negative 權重（OTS 完整標籤固定 1.0）")
    ap.add_argument("--mega-action-weight", type=float, default=0.5,
                    help="action-conditioned Mega head BCE 權重")
    return ap


def main(argv: Optional[List[str]] = None) -> int:
    try:
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    except AttributeError:
        pass
    ap = build_arg_parser()
    args = ap.parse_args(argv)
    if args.d_model % args.n_heads != 0:
        ap.error("--d-model 必須可被 --n-heads 整除")
    if not 0.0 <= args.dropout < 1.0:
        ap.error("--dropout 必須在 [0, 1)")
    return train(args)


if __name__ == "__main__":
    sys.exit(main())
