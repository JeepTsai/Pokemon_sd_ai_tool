#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""build_bc_dataset.py — Replay 軌跡 → BC 訓練集 npz（Phase 2）

流程：parse_replay_record → replay_to_sim.simulate_replay(resync=True,
on_turn=…) → 每回合以 C 層 sim.encode（SIM_OBS_SCHEMA_VERSION=1）編碼
雙方視角觀測 → 以 log 實際動作作監督標籤 + sim.legal_actions 合法遮罩 →
打包單一 .npz。

每個樣本 = 一回合中「某一方視角」的決策點：
    - 觀測：ids int32[234]、floats float32[336]（encode.h schema 1；
      己方 = ally 在前、對手 foe 在後；is_ots 欄位 = 1 表 OTS、0 表 CTS）。
      觀測模式（--obs-mode）：auto（依 replay 有無 showteam 自動判 OTS/CTS）／
      ots／cts／both（每決策點同時產出 OTS 與 CTS 遮罩視角；OTS 場次的 CTS
      視角為增廣，預設關閉）。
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
      replay_idx（指到 replay_ids）、is_ots（1=OTS 0=CTS）。

CTS 模式（無 showteam）：以 `|poke|` 建 6 隻 MonConfig，招式/道具/特性/
太晶由 log reveal 事件重建；OTS/CTS 招式槽統一按 `move_id` 升冪排序
（canonical order，避免 CTS 首次使用順序造成的 slot0 偏誤與 OTS 崩潰）；
每回合決策前依「本回合前已 reveal」設定 state_before.revealed_moves（供
encode 對 foe_cts 遮蔽；C 引擎尚未事件驅動寫入）。未公開性格→中性、EV 全 0 近似。

近似（必記於 meta_json，不可當精確還原）：OTS EV 全 0（assume_evs）、
PRNG seed=crc32(replay_id)、resync 以 log HP 對齊 active、pivot 換人近似、
CTS 未揭示欄位維持 0 與己方全場 reveal 近似、C 引擎尚未完整建模的少數
邊緣機制。C1–C5（Commander/Illusion/Encore/Disable/Taunt/Neutralizing
Gas/Weather Ball 等）已不再列為模擬器未支援近似。預設只收 status=="ok"
的完整重播；`--include-partial` 容許 stopped 場次已成功重播的回合。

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
import cts_move_prior as cts_prior  # noqa: E402
from bindings import Sim, TEAM_SIZE  # noqa: E402
from bindings.sim import (  # noqa: E402
    JOINT_MOVE, JOINT_SWITCH, OBS_FLOAT_DIM, OBS_ID_DIM)

OBS_SCHEMA_VERSION = 1
DATASET_FORMAT = "bc_npz_v1"
AUX_MOVES = []
AUX_MIDX = {}
_AUX_PATH = os.path.join(REPO_ROOT, "data", "static",
                         "cts_move_vocab_v1.json")
if os.path.isfile(_AUX_PATH):
    with open(_AUX_PATH, encoding="utf-8") as _fp:
        AUX_MOVES = [int(m) for m in json.load(_fp).get("moves", [])]
    AUX_MIDX = {m: i for i, m in enumerate(AUX_MOVES)}
AUX_VOCAB = len(AUX_MOVES)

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
    "is_ots": np.uint8,
}


def _empty_columns() -> dict:
    cols = {
        "ids": [], "floats": [],
    }
    for k in _ARRAY_FIELDS:
        cols[k] = []
    return cols


def _row_from_turn(rec: dict, sim: Sim, perspective: int, is_ots: bool,
                   winner_side: int, replay_idx: int,
                   foe_moves_map: Optional[dict] = None) -> dict:
    """單回合單視角 → 一列（dict of scalars / arrays）。"""
    st = rec["state_before"]
    ids, floats = sim.encode(st, perspective=perspective, is_ots=is_ots)
    # 傷害/命中預覽特徵 [2,4,2,5]：僅 OTS 計算（CTS 全 0 避免洩漏未揭示配置）
    move_damage = sim.move_damage_features(st, perspective, bool(is_ots))
    # 敵方 active 團隊條件招式先驗 [2,28]（Team Preview 物種＋CTS reveal 統計）
    foe_prior = cts_prior.foe_prior_features_from_state(st, perspective)
    # PU auxiliary 招式詞彙標籤 [2,AUX_VOCAB]：OTS=showteam 完整、CTS=reveal 正例
    foe_move_label = np.zeros((2, AUX_VOCAB), dtype=np.uint8)
    if foe_moves_map:
        enemy = 1 - perspective
        for _slot in range(2):
            _ai = int(st.active_slots[enemy][_slot])
            if _ai < 0:
                continue
            _sid = int(st.mons[enemy][_ai].cfg.species_id)
            for _mid in foe_moves_map.get((enemy, _sid), ()):
                _idx = AUX_MIDX.get(int(_mid))
                if _idx is not None:
                    foe_move_label[_slot, _idx] = 1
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
        "move_damage": np.asarray(move_damage, dtype=np.float32),
        "foe_prior": np.asarray(foe_prior, dtype=np.float32),
        "foe_move_label": foe_move_label,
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
        "is_ots": 1 if is_ots else 0,
    }


def collect_episode(parsed: dict, sim: Sim, tables: r2s.StaticTables,
                    assume_evs=(0, 0, 0, 0, 0, 0), hp_tolerance: int = 100,
                    obs_modes=(True,),
                    infer_stat_points_flag: bool = False,
                    cts_prior_fill: bool = False) -> tuple:
    """單一 replay → (rows: list[dict], report: dict)。

    使用 resync=True 的近似重建；只收 step rc==0 的回合。winner 標籤取
    log winner（模擬 winner 近似不可靠）。obs_modes 可含多個 is_ots
    （例如 (True, False) 同時產生 OTS 與 CTS 遮罩視角）。"""
    winner = parsed.get("winner")
    winner_side = 0 if winner == "p1" else (1 if winner == "p2" else -1)
    rows = []
    foe_moves_map = {}
    st_show = parsed.get("showteam") or {}
    for side_name, si in (("p1", 0), ("p2", 1)):
        sets = st_show.get(side_name) or []
        if sets:
            for s in sets:
                try:
                    sid = tables.species_lookup(s.get("species", ""))[0]
                except Exception:
                    continue
                for mv in s.get("moves") or []:
                    try:
                        mid = tables.move_id(mv)
                    except Exception:
                        continue
                    foe_moves_map.setdefault((si, sid), set()).add(mid)
        else:
            for ev in parsed.get("reveal_events") or []:
                if ev.get("side") != side_name or ev.get("kind") != "move":
                    continue
                try:
                    sid = tables.species_lookup(ev.get("species", ""))[0]
                    mid = tables.move_id(ev.get("value", ""))
                except Exception:
                    continue
                foe_moves_map.setdefault((si, sid), set()).add(mid)

    def _on_turn(rec: dict) -> None:
        if int(rec.get("rc", 0)) != 0:
            return
        for persp in (0, 1):
            for is_ots in obs_modes:
                rows.append(_row_from_turn(rec, sim, persp, is_ots,
                                           winner_side, 0, foe_moves_map))

    report = r2s.simulate_replay(
        parsed, sim, tables, assume_evs=assume_evs,
        hp_tolerance=hp_tolerance, on_turn=_on_turn, resync=True,
        infer_stat_points_flag=infer_stat_points_flag,
        cts_prior_fill=cts_prior_fill)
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
    if n:
        out["move_damage"] = np.stack(
            [r["move_damage"] for r in rows]).astype(np.float32)
    else:
        out["move_damage"] = np.zeros((0, 2, 4, 2, 5), np.float32)
    assert out["move_damage"].shape == (n, 2, 4, 2, 5)
    if n:
        out["foe_prior"] = np.stack(
            [r["foe_prior"] for r in rows]).astype(np.float32)
    else:
        out["foe_prior"] = np.zeros((0, 2, cts_prior.F_DIM),
                                    dtype=np.float32)
    assert out["foe_prior"].shape == (n, 2, cts_prior.F_DIM)
    if AUX_VOCAB:
        if n:
            out["foe_move_label"] = np.stack(
                [r["foe_move_label"] for r in rows]).astype(np.uint8)
        else:
            out["foe_move_label"] = np.zeros(
                (0, 2, AUX_VOCAB), dtype=np.uint8)
        assert out["foe_move_label"].shape == (n, 2, AUX_VOCAB)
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


def _has_showteam(parsed: dict) -> bool:
    """雙方皆公開 showteam 才算 OTS（與 replay_to_sim 判定一致）。"""
    return (bool(parsed.get("ots"))
            and bool(parsed.get("showteam", {}).get("p1"))
            and bool(parsed.get("showteam", {}).get("p2")))


def _obs_modes_for(parsed: dict, obs_mode: str) -> tuple:
    """每場 replay 要產生的觀測模式（is_ots bool tuple）。

    both 只對真正 OTS 場次加產 CTS 遮罩視角；CTS 場次無完整配置，
    不可反過來產假 OTS 視角（N1）。
    """
    base = _has_showteam(parsed)
    if obs_mode == "auto":
        return (base,)
    if obs_mode == "ots":
        return (True,)
    if obs_mode == "cts":
        return (False,)
    if obs_mode == "both":
        return (True, False) if base else (False,)
    raise ValueError(f"obs_mode 不合法：{obs_mode!r}")


def build_dataset(paths: list, sim: Optional[Sim] = None,
                  assume_evs=(0, 0, 0, 0, 0, 0), hp_tolerance: int = 100,
                  obs_mode: str = "auto", max_replays: int = 0,
                  include_partial: bool = False,
                  min_turns: int = 1,
                  infer_stat_points_flag: bool = False,
                  cts_prior_fill: bool = False) -> tuple:
    """解析全部輸入 → (npz dict, stats dict)。

    obs_mode：auto（OTS 場→is_ots=True、CTS 場→False）／ots／cts／
    both（每決策點同時產出 OTS 與 CTS 遮罩視角）。"""
    if obs_mode not in ("auto", "ots", "cts", "both"):
        raise ValueError(f"obs_mode 不合法：{obs_mode!r}")
    tables = r2s.StaticTables()
    own_sim = sim is None
    if own_sim:
        sim = Sim(ruleset=False)
    rows_all = []
    replay_ids = []
    replay_turns = []
    stats = {
        "games": 0, "ots": 0, "cts": 0, "no_team": 0, "skipped": 0,
        "accepted_replays": 0, "samples": 0, "turns_simulated": 0,
        "turns_total": 0, "reasons": {}, "obs_mode": obs_mode,
        "mode_samples": {"ots": 0, "cts": 0},
        "augmented_ots_replays": 0,
        "reveal": {"unknown_species": 0, "unknown_value": 0,
                   "move_overflow": 0, "conflicts": 0},
    }
    try:
        for path in paths:
            for rec in pr.iter_replay_records([path]):
                if max_replays and stats["games"] >= max_replays:
                    break
                stats["games"] += 1
                parsed = pr.parse_replay_record(rec)
                has_showteam = _has_showteam(parsed)
                poke = parsed.get("poke", {})
                has_poke = bool(poke.get("p1")) and bool(poke.get("p2"))
                if not has_showteam and not has_poke:
                    stats["no_team"] += 1
                    continue
                if has_showteam:
                    stats["ots"] += 1
                else:
                    stats["cts"] += 1
                modes = _obs_modes_for(parsed, obs_mode)
                if has_showteam and False in modes:
                    stats["augmented_ots_replays"] += 1
                rows, rep = collect_episode(
                    parsed, sim, tables, assume_evs=assume_evs,
                    hp_tolerance=hp_tolerance, obs_modes=modes,
                    infer_stat_points_flag=infer_stat_points_flag,
                    cts_prior_fill=cts_prior_fill)
                rs = rep.get("reveal_stats")
                if isinstance(rs, dict):
                    for k in stats["reveal"]:
                        v = rs.get(k, 0)
                        if isinstance(v, list):
                            v = len(v)
                        stats["reveal"][k] += int(v)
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
    n_ots = sum(1 for r in rows_all if int(r["is_ots"]) == 1)
    n_cts = len(rows_all) - n_ots
    stats["mode_samples"] = {"ots": n_ots, "cts": n_cts}
    approximations = [
        ("OTS showteam evs/ivs 未公開 → 依 species/nature 推估 Champions "
         "Stat Points（32/32/2）" if infer_stat_points_flag else
         "OTS showteam evs/ivs 未公開 → assume_evs（預設全 0）"),
        "PRNG seed = crc32(replay_id)（非實機亂數）",
        "resync=True：以 log HP% 對齊 active hp、log 驅動擊倒/替換",
        "pivot 換人（Flip Turn/U-turn 等）近似直接換 active",
        "winner 標籤取 log winner；模擬 winner 近似不可靠",
    ]
    if stats["cts"] or n_cts:
        approximations += [
            "CTS 無 showteam：招式/道具/特性/太晶由 log reveal 重建"
            "（未使用/未觸發欄位維持 0；性格中性、EV 全 0 近似；"
            "招式槽與 OTS 統一按 move_id 排序避免槽位分布偏誤）",
            "CTS 己方視角：己方配置以全場 reveal 近似（log 未必揭露"
            "玩家全部配置）",
            "CTS 對手視角：revealed_moves 依當回合前 log reveal 遮罩"
            "（C 引擎尚未事件驅動寫入，由管線逐回合設定）",
        ]
    if stats["augmented_ots_replays"]:
        approximations.append(
            "含 OTS 場次之 CTS 遮罩增廣視角（reveal 時序與未揭露欄位近似）")
    if n_ots and n_cts:
        is_ots_meta = "mixed"
    elif n_ots:
        is_ots_meta = True
    elif n_cts:
        is_ots_meta = False
    else:
        is_ots_meta = None
    meta = {
        "format": DATASET_FORMAT,
        "obs_schema_version": OBS_SCHEMA_VERSION,
        "created_unix": int(time.time()),
        "obs_mode": obs_mode,
        "is_ots": is_ots_meta,
        "mode_counts": {"ots": int(n_ots), "cts": int(n_cts)},
        "assume_evs": [int(x) for x in assume_evs],
        "infer_stat_points": bool(infer_stat_points_flag),
        "hp_tolerance": int(hp_tolerance),
        "source_paths": [os.path.basename(str(p)) for p in paths],
        "approximations": approximations,
        "obs_id_dim": OBS_ID_DIM,
        "obs_float_dim": OBS_FLOAT_DIM,
        "team_size": TEAM_SIZE,
        "move_damage": "v1_ots_only_c_preview",
        "foe_prior": "v1_cts_team_cond_28",
        "foe_move_vocab": f"cts_move_vocab_v1:{AUX_VOCAB}",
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
    ap.add_argument("--infer-stat-points", action="store_true",
                    help="OTS/CTS 未公開 evs 時依 species/nature 推估 "
                         "Champions Stat Points (0..32/項、總66)")
    ap.add_argument("--obs-mode", default="auto",
                    choices=("auto", "ots", "cts", "both"),
                    help="auto=依 replay 是否 OTS 選 is_ots；ots/cts/both="
                         "強制或雙視角（both 對 OTS 場次另產 CTS 遮罩增廣）")
    ap.add_argument("--max-replays", type=int, default=0)
    ap.add_argument("--min-turns", type=int, default=1)
    ap.add_argument("--cts-prior-fill", action="store_true",
                    help="no-showteam CTS: fill missing own/opponent moves/"
                         "item/ability/nature from meta_team_pool prior before "
                         "simulation; opponent stays temporally masked")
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
        obs_mode=args.obs_mode, max_replays=args.max_replays,
        include_partial=args.include_partial, min_turns=args.min_turns,
        infer_stat_points_flag=args.infer_stat_points,
        cts_prior_fill=args.cts_prior_fill)
    save_dataset(npz, args.out)
    print("[bc] " + json.dumps(stats, ensure_ascii=False, sort_keys=True))
    print(f"[bc] wrote {args.out} samples={npz['ids'].shape[0]} "
          f"replays={len(npz['replay_ids'])}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
