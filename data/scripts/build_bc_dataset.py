#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""build_bc_dataset.py — Replay 軌跡 → BC 訓練集 npz（Phase 2）

流程：parse_replay_record → replay_to_sim.simulate_replay(resync=True,
on_turn=…) → 每回合以 C 層 sim.encode（SIM_OBS_SCHEMA_VERSION=1）編碼
雙方視角觀測 → 以 log 實際動作作監督標籤 + sim.legal_actions 合法遮罩 →
打包單一 .npz。

每個樣本 = 一回合中「某一方視角」的決策點：
    - 觀測：ids int32[234]、floats float32[336]（encode.h schema 1；
      己方 = ally 在前、對手 foe 在後；OTS 模式 is_ots=1）。
    - 動作標籤（該方雙槽）：
        action_kind[s]      0=NONE 1=MOVE 2=SWITCH（JointAction.kind）
        action_move_slot    0..3（MOVE；否則 255）
        action_switch_idx   0..5（SWITCH＝team idx；否則 255）
        action_target_side  0=己方 1=對手 255=無（perspective-relative）
        action_target_slot  0/1 255=無
        action_mega/tera    0/1
    - 合法遮罩（sim.legal_actions）：legal_move_mask[s]（bits0..3）、
      legal_switch_mask[s]（bits0..5）、legal_mega_mask、legal_tera_mask。
    - 後設：perspective、turn、win（1 勝 0 負 -1 未知，視角相對）、
      replay_idx（指到 replay_ids）。

近似（必記於 meta_json，不可當精確還原）：OTS EV 全 0（assume_evs）、
PRNG seed=crc32(replay_id)、resync 以 log HP 對齊 active、pivot 換人近似、
模擬器未支援機制（Commander 等）。預設只收 status=="ok" 的完整重播；
`--include-partial` 容許 stopped 場次已成功重播的回合。

CLI：
  python data/scripts/build_bc_dataset.py data/raw/replays/*.gz \
      --out data/datasets/bc_v1.npz
  python data/scripts/build_bc_dataset.py in.jsonl.gz --max-replays 2 \
      --out /tmp/bc_test.npz
"""
from __future__ import annotations

import argparse
import json
import os
import sys
import time
from typing import Optional

HERE = os.path.dirname(os.path.abspath(__file__))
REPO_ROOT = os.path.abspath(os.path.join(HERE, os.pardir, os.pardir))
for _p in (HERE, REPO_ROOT):
    if _p not in sys.path:
        sys.path.insert(0, _p)

import numpy as np  # noqa: E402

import parse_replay as pr  # noqa: E402
import replay_to_sim as r2s  # noqa: E402
from bindings import Sim, TEAM_SIZE  # noqa: E402
from bindings.sim import (  # noqa: E402
    JOINT_MOVE, JOINT_SWITCH, OBS_FLOAT_DIM, OBS_ID_DIM)

OBS_SCHEMA_VERSION = 1
DATASET_FORMAT = "bc_npz_v1"

# npz 欄位（訓練腳本依此讀取；dtype 固定）
_ARRAY_FIELDS = {
    "perspective": np.uint8,
    "turn": np.uint16,
    "action_kind": (np.uint8, 2),
    "action_move_slot": (np.uint8, 2),
    "action_switch_idx": (np.uint8, 2),
    "action_target_side": (np.uint8, 2),
    "action_target_slot": (np.uint8, 2),
    "action_mega": (np.uint8, 2),
    "action_tera": (np.uint8, 2),
    "legal_move_mask": (np.uint8, 2),
    "legal_switch_mask": (np.uint8, 2),
    "legal_mega_mask": np.uint8,
    "legal_tera_mask": np.uint8,
    "win": np.int8,
    "replay_idx": np.int32,
}


def _empty_columns() -> dict:
    cols = {
        "ids": [], "floats": [],
    }
    for k in _ARRAY_FIELDS:
        cols[k] = []
    return cols


def _row_from_turn(rec: dict, sim: Sim, perspective: int, is_ots: bool,
                   winner_side: int, replay_idx: int) -> dict:
    """單回合單視角 → 一列（dict of scalars / arrays）。"""
    st = rec["state_before"]
    ids, floats = sim.encode(st, perspective=perspective, is_ots=is_ots)
    mask = sim.legal_actions(st, perspective)
    raw_acts = rec["actions"][perspective]
    kind = [0, 0]
    move_slot = [255, 255]
    switch_idx = [255, 255]
    tgt_side = [255, 255]
    tgt_slot = [255, 255]
    mega = [0, 0]
    tera = [0, 0]
    for s in range(2):
        a = raw_acts[s]
        k = int(a["kind"])
        kind[s] = k
        if k == JOINT_MOVE:
            move_slot[s] = int(a["move_slot"])
            ts = int(a["target_side"])
            tsl = int(a["target_slot"])
            if ts in (0, 1) and tsl in (0, 1):
                tgt_side[s] = 0 if ts == perspective else 1
                tgt_slot[s] = tsl
            mega[s] = 1 if int(a["mega"]) else 0
            tera[s] = 1 if int(a["tera"]) else 0
        elif k == JOINT_SWITCH:
            switch_idx[s] = int(a["switch_team_idx"])
    if winner_side not in (0, 1):
        win = -1
    else:
        win = 1 if winner_side == perspective else 0
    return {
        "ids": np.array(ids, dtype=np.int32, copy=True),
        "floats": np.array(floats, dtype=np.float32, copy=True),
        "perspective": perspective,
        "turn": int(rec["turn"]),
        "action_kind": kind,
        "action_move_slot": move_slot,
        "action_switch_idx": switch_idx,
        "action_target_side": tgt_side,
        "action_target_slot": tgt_slot,
        "action_mega": mega,
        "action_tera": tera,
        "legal_move_mask": [int(mask.move_mask[s]) for s in range(2)],
        "legal_switch_mask": [int(mask.switch_mask[s]) for s in range(2)],
        "legal_mega_mask": int(mask.mega_mask),
        "legal_tera_mask": int(mask.tera_mask),
        "win": win,
        "replay_idx": replay_idx,
    }


def collect_episode(parsed: dict, sim: Sim, tables: r2s.StaticTables,
                    assume_evs=(0, 0, 0, 0, 0, 0), hp_tolerance: int = 100,
                    is_ots: bool = True) -> tuple:
    """單一 replay → (rows: list[dict], report: dict)。

    使用 resync=True 的近似重建；只收 step rc==0 的回合。winner 標籤取
    log winner（模擬 winner 近似不可靠）。"""
    winner = parsed.get("winner")
    winner_side = 0 if winner == "p1" else (1 if winner == "p2" else -1)
    rows = []

    def _on_turn(rec: dict) -> None:
        if int(rec.get("rc", 0)) != 0:
            return
        for persp in (0, 1):
            rows.append(_row_from_turn(rec, sim, persp, is_ots,
                                       winner_side, 0))

    report = r2s.simulate_replay(
        parsed, sim, tables, assume_evs=assume_evs,
        hp_tolerance=hp_tolerance, on_turn=_on_turn, resync=True)
    report.pop("state", None)
    report["rows"] = len(rows)
    return rows, report


def _pack_rows(rows: list, replay_ids: list, replay_turns: list,
               meta: dict) -> dict:
    n = len(rows)
    out = {
        "ids": (np.stack([r["ids"] for r in rows]).astype(np.int32)
                if n else np.zeros((0, OBS_ID_DIM), np.int32)),
        "floats": (np.stack([r["floats"] for r in rows]).astype(np.float32)
                   if n else np.zeros((0, OBS_FLOAT_DIM), np.float32)),
    }
    for k, spec in _ARRAY_FIELDS.items():
        if isinstance(spec, tuple):
            dtype, width = spec
            if n:
                out[k] = np.array([r[k] for r in rows], dtype=dtype)
            else:
                out[k] = np.zeros((0, width), dtype=dtype)
            assert out[k].shape == (n, width)
        else:
            dtype = spec
            if n:
                out[k] = np.array([r[k] for r in rows], dtype=dtype)
            else:
                out[k] = np.zeros((0,), dtype=dtype)
            assert out[k].shape == (n,)
    out["replay_ids"] = np.array(replay_ids, dtype=str)
    out["replay_turns"] = np.array(replay_turns, dtype=np.int32)
    meta = dict(meta)
    meta["n_samples"] = int(n)
    meta["n_replays"] = int(len(replay_ids))
    out["meta_json"] = np.array(json.dumps(meta, ensure_ascii=False,
                                           sort_keys=True))
    return out


def build_dataset(paths: list, sim: Optional[Sim] = None,
                  assume_evs=(0, 0, 0, 0, 0, 0), hp_tolerance: int = 100,
                  is_ots: bool = True, max_replays: int = 0,
                  include_partial: bool = False,
                  min_turns: int = 1) -> tuple:
    """解析全部輸入 → (npz dict, stats dict)。"""
    tables = r2s.StaticTables()
    own_sim = sim is None
    if own_sim:
        sim = Sim(ruleset=False)
    rows_all = []
    replay_ids = []
    replay_turns = []
    stats = {
        "games": 0, "ots": 0, "no_showteam": 0, "skipped": 0,
        "accepted_replays": 0, "samples": 0, "turns_simulated": 0,
        "turns_total": 0, "reasons": {},
    }
    try:
        for path in paths:
            for rec in pr.iter_replay_records([path]):
                if max_replays and stats["games"] >= max_replays:
                    break
                stats["games"] += 1
                parsed = pr.parse_replay_record(rec)
                if not parsed.get("ots") or \
                        not parsed.get("showteam", {}).get("p1"):
                    stats["no_showteam"] += 1
                    continue
                stats["ots"] += 1
                rows, rep = collect_episode(
                    parsed, sim, tables, assume_evs=assume_evs,
                    hp_tolerance=hp_tolerance, is_ots=is_ots)
                stats["turns_simulated"] += rep["turns_simulated"]
                stats["turns_total"] += rep["turns_total"]
                ok = (rep["status"] == "ok"
                      and rep["turns_simulated"] >= min_turns
                      and rep["turns_simulated"] > 0)
                partial_ok = (include_partial and rep["turns_simulated"]
                              >= min_turns and rep["turns_simulated"] > 0)
                if not (ok or partial_ok):
                    stats["skipped"] += 1
                    key = (rep["reason"] or rep["status"])[:60]
                    stats["reasons"][key] = stats["reasons"].get(key, 0) + 1
                    continue
                ridx = len(replay_ids)
                replay_ids.append(rep["replay_id"])
                replay_turns.append(rep["turns_simulated"])
                for r in rows:
                    r["replay_idx"] = ridx
                rows_all.extend(rows)
                stats["accepted_replays"] += 1
                stats["samples"] += len(rows)
            if max_replays and stats["games"] >= max_replays:
                break
    finally:
        if own_sim:
            sim.shutdown()
    meta = {
        "format": DATASET_FORMAT,
        "obs_schema_version": OBS_SCHEMA_VERSION,
        "created_unix": int(time.time()),
        "is_ots": bool(is_ots),
        "assume_evs": [int(x) for x in assume_evs],
        "hp_tolerance": int(hp_tolerance),
        "source_paths": [os.path.basename(str(p)) for p in paths],
        "approximations": [
            "OTS evs/ivs 未公開 → assume_evs（預設全 0）",
            "PRNG seed = crc32(replay_id)（非實機亂數）",
            "resync=True：以 log HP% 對齊 active hp、log 驅動擊倒/替換",
            "pivot 換人（Flip Turn/U-turn 等）近似直接換 active",
            "winner 標籤取 log winner；模擬 winner 近似不可靠",
        ],
        "obs_id_dim": OBS_ID_DIM,
        "obs_float_dim": OBS_FLOAT_DIM,
        "team_size": TEAM_SIZE,
    }
    npz = _pack_rows(rows_all, replay_ids, replay_turns, meta)
    stats["samples"] = int(npz["ids"].shape[0])
    return npz, stats


def save_dataset(npz: dict, out_path: str) -> None:
    os.makedirs(os.path.dirname(os.path.abspath(out_path)), exist_ok=True)
    np.savez_compressed(out_path, **npz)


def main(argv: Optional[list] = None) -> int:
    try:
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    except AttributeError:
        pass
    ap = argparse.ArgumentParser(description="Replay → BC 訓練集 npz")
    ap.add_argument("paths", nargs="+", help=".gz JSONL 分塊或 .json replay")
    ap.add_argument("--out", required=True, help="輸出 .npz 路徑")
    ap.add_argument("--hp-tolerance", type=int, default=100,
                    help="HP 百分比容差（resync 模式預設 100＝必對齊）")
    ap.add_argument("--assume-evs", default="0,0,0,0,0,0")
    ap.add_argument("--max-replays", type=int, default=0)
    ap.add_argument("--min-turns", type=int, default=1)
    ap.add_argument("--include-partial", action="store_true",
                    help="容許 stopped 場次已成功重播的回合")
    args = ap.parse_args(argv)
    try:
        assume_evs = tuple(int(x) for x in args.assume_evs.split(","))
    except ValueError:
        ap.error("--assume-evs 須為 6 個逗號分隔整數")
    if len(assume_evs) != 6:
        ap.error("--assume-evs 須為 6 個逗號分隔整數")
    npz, stats = build_dataset(
        args.paths, assume_evs=assume_evs, hp_tolerance=args.hp_tolerance,
        max_replays=args.max_replays, include_partial=args.include_partial,
        min_turns=args.min_turns)
    save_dataset(npz, args.out)
    print("[bc] " + json.dumps(stats, ensure_ascii=False, sort_keys=True))
    print(f"[bc] wrote {args.out} samples={npz['ids'].shape[0]} "
          f"replays={len(npz['replay_ids'])}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
