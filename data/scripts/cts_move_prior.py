#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""cts_move_prior.py — CTS 團隊條件招式先驗特徵（28 維/敵方 active）。

`PriorModel.features(target_sid, teammate_sids)` 由
`data/static/cts_move_prior_v1.json` 查到 base + pair 增量，聚合成：
  18 攻擊屬性覆蓋機率 + phys/spec/status + priority/protect/spread/setup/
  pivot/heal + 平均威力（/150）。
供 `build_bc_dataset.py` 與推論端（eval_meta / policy / review）共用。
"""
from __future__ import annotations

import csv
import json
import os

import numpy as np

HERE = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.abspath(os.path.join(HERE, os.pardir, os.pardir))
PRIOR_PATH = os.path.join(REPO, "data", "static",
                          "cts_move_prior_v1.json")
F_DIM = 28

_MOVE_META = None


def load_move_meta():
    global _MOVE_META
    if _MOVE_META is not None:
        return _MOVE_META
    meta = {}
    dex_path = os.path.join(REPO, "data", "raw", "showdown_dex.json")
    with open(dex_path, encoding="utf-8") as fp:
        dex = json.load(fp)
    dex_moves = {str(m.get("id", "")): m for m in dex.get("moves", [])}
    csv_path = os.path.join(REPO, "data", "static", "moves.csv")
    with open(csv_path, encoding="utf-8", newline="") as fp:
        for row in csv.DictReader(fp):
            try:
                mid = int(row["move_id"])
            except Exception:
                continue
            cat_s = (row.get("category") or "").strip().lower()
            cat = 0 if cat_s == "physical" else (
                1 if cat_s == "special" else 2)
            try:
                bp = float(row.get("base_power") or 0)
                prio = float(row.get("priority") or 0)
            except ValueError:
                bp, prio = 0.0, 0.0
            tidx = {
                "normal": 0, "fire": 1, "water": 2, "electric": 3,
                "grass": 4, "ice": 5, "fighting": 6, "poison": 7,
                "ground": 8, "flying": 9, "psychic": 10, "bug": 11,
                "rock": 12, "ghost": 13, "dragon": 14, "dark": 15,
                "steel": 16, "fairy": 17, "stellar": 18,
            }.get((row.get("type") or "").strip().lower(), 19)
            dm = dex_moves.get((row.get("moveid") or "").strip(), {})
            protect = dm.get("volatileStatus") == "protect"
            spread = dm.get("target") in ("allAdjacent", "allAdjacentFoes")
            setup = bool(dm.get("boosts")) or bool(
                (dm.get("self") or {}).get("boosts"))
            if not setup:
                for sec in (dm.get("secondaries") or []):
                    if isinstance(sec, dict) and sec.get("boosts"):
                        setup = True
                        break
            pivot = bool(dm.get("selfSwitch"))
            heal = dm.get("heal") is not None
            meta[mid] = (tidx, cat, bp, prio, protect, spread, setup,
                         pivot, heal)
    _MOVE_META = meta
    return meta


class PriorModel:
    def __init__(self, path: str = PRIOR_PATH):
        with open(path, encoding="utf-8") as fp:
            data = json.load(fp)
        self.move_meta = load_move_meta()
        self.species = {}
        for sid_s, sp in (data.get("species") or {}).items():
            sid = int(sid_s)
            base = {int(m): float(v)
                    for m, v in (sp.get("base") or {}).items()}
            pairs = {}
            for tid_s, deltas in (sp.get("pairs") or {}).items():
                pairs[int(tid_s)] = {int(m): float(v)
                                     for m, v in deltas.items()}
            self.species[sid] = (base, pairs)
        self._cache = {}

    def _aggregate(self, probs: dict) -> np.ndarray:
        type_p = [0.0] * 18
        phys = spec = status = priority = protect = 0.0
        spread = setup = pivot = heal = 0.0
        bp_num = bp_den = 0.0
        mm = self.move_meta
        for mid, p in probs.items():
            if p == 0.0:
                continue
            meta = mm.get(mid)
            if meta is None:
                continue
            tidx, cat, bp, prio, prot, spr, stp, piv, hl = meta
            if cat in (0, 1):
                if 0 <= tidx < 18:
                    type_p[tidx] += p
                if cat == 0:
                    phys += p
                else:
                    spec += p
                if bp > 0:
                    bp_num += p * bp
                    bp_den += p
                if prio > 0:
                    priority += p
                if spr:
                    spread += p
            else:
                status += p
            if prot:
                protect += p
            if stp:
                setup += p
            if piv:
                pivot += p
            if hl:
                heal += p
        out = np.zeros(F_DIM, dtype=np.float32)
        for i in range(18):
            out[i] = min(1.0, type_p[i])
        out[18] = min(1.0, phys)
        out[19] = min(1.0, spec)
        out[20] = min(1.0, status)
        out[21] = min(1.0, priority)
        out[22] = min(1.0, protect)
        out[23] = min(1.0, spread)
        out[24] = min(1.0, setup)
        out[25] = min(1.0, pivot)
        out[26] = min(1.0, heal)
        avg_bp = bp_num / max(bp_den, 1e-6) if bp_den > 0 else 0.0
        out[27] = min(1.0, avg_bp / 150.0)
        return out

    def features(self, target_sid: int, teammate_sids) -> np.ndarray:
        key = (int(target_sid), tuple(sorted(int(x) for x in teammate_sids)))
        cached = self._cache.get(key)
        if cached is not None:
            return cached
        entry = self.species.get(int(target_sid))
        if entry is None:
            out = np.zeros(F_DIM, dtype=np.float32)
            self._cache[key] = out
            return out
        base, pairs = entry
        probs = dict(base)
        for tid in set(int(x) for x in teammate_sids):
            if tid == int(target_sid):
                continue
            deltas = pairs.get(tid)
            if not deltas:
                continue
            for mid, d in deltas.items():
                probs[mid] = probs.get(mid, 0.0) + d
        for mid in list(probs):
            p = probs[mid]
            if p <= 0.0:
                del probs[mid]
            elif p > 1.0:
                probs[mid] = 1.0
        out = self._aggregate(probs)
        self._cache[key] = out
        return out


_DEFAULT_MODEL = None


def get_prior_model() -> PriorModel:
    global _DEFAULT_MODEL
    if _DEFAULT_MODEL is None:
        _DEFAULT_MODEL = PriorModel()
    return _DEFAULT_MODEL


def foe_prior_features_from_state(state, perspective: int,
                                  model: PriorModel = None) -> np.ndarray:
    """[2, F_DIM]：敵方 active 0/1 的團隊條件招式先驗（物種/隊友由 state 讀取）。"""
    if model is None:
        model = get_prior_model()
    enemy = 1 - int(perspective)
    sids = []
    for t in range(6):
        sid = int(state.mons[enemy][t].cfg.species_id)
        if sid > 0:
            sids.append(sid)
    out = np.zeros((2, F_DIM), dtype=np.float32)
    for slot in range(2):
        ai = int(state.active_slots[enemy][slot])
        if ai < 0:
            continue
        mon = state.mons[enemy][ai]
        sid = int(mon.cfg.species_id)
        if sid <= 0 or int(mon.hp) <= 0:
            continue
        mates = list(sids)
        if sid in mates:
            mates.remove(sid)
        out[slot] = model.features(sid, mates)
    return out
