#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""gen_selfplay.py — 自我對戰 rollout 產生器（Phase 3.0 smoke/benchmark）。

以目前 ONNX policy（v30 系列；obs_blend target rerank）在 C 模擬器自對戰，
隊伍抽自 meta pool（+ 以 --tech-prob 混入 cts tech pool），隨機首發。
- 預設只輸出吞吐摘要（不收集資料）；
- `--out file.npz` 時收集與 bc_npz_v1 相容的逐回合雙視角決策（可被
  training/bc/train_bc.py 的 BcDataset 讀取）；
- `--workers N` 使用多 process（各自 ONNX session/Sim），可用於吞吐 scaling。

範例：
  python training/selfplay/gen_selfplay.py --onnx v30.onnx --games 8 --ots 1 \
      --workers 1
  python training/selfplay/gen_selfplay.py --onnx v30.onnx --games 4 --ots 0 \
      --out selfplay_smoke.npz
"""
from __future__ import annotations

import argparse
import json
import os
import sys
import time

import numpy as np

HERE = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.abspath(os.path.join(HERE, os.pardir, os.pardir))
for _p in (HERE, REPO, os.path.join(REPO, "deploy", "eval"),
           os.path.join(REPO, "deploy", "inference"),
           os.path.join(REPO, "data", "scripts")):
    if _p not in sys.path:
        sys.path.insert(0, _p)

from bindings import JointChoice, Sim  # noqa: E402
from bindings.sim import JOINT_MOVE, JOINT_NONE, JOINT_SWITCH  # noqa: E402
from selfplay_utils import preview_order  # noqa: E402

_CTX = {}


def _load_pools(tech_prob, stat_points="infer"):
    with open(os.path.join(REPO, "data", "static", "meta_teams_ots.json"),
              encoding="utf-8") as fp:
        meta = json.load(fp)["teams"]
    uniq, seen = [], set()
    for t in meta:
        sig = tuple(sorted((
            int(d["species_id"]), int(d["item_id"]), int(d["ability_id"]),
            tuple(sorted(int(x) for x in d["moves"] if int(x) > 0)),
        ) for d in t))
        if sig in seen:
            continue
        seen.add(sig)
        uniq.append(t)
    tech = []
    tp = os.path.join(REPO, "data", "static", "cts_tech_teams_v1.json")
    if tech_prob > 0 and os.path.isfile(tp):
        with open(tp, encoding="utf-8") as fp:
            tech = json.load(fp).get("teams") or []
    if stat_points == "infer":
        import eval_meta as em
        tables = em.r2s.StaticTables()
        uniq = [em.apply_stat_points(t, tables, infer=True) for t in uniq]
        tech = [em.apply_stat_points(t, tables, infer=True) for t in tech]
    return uniq, tech, tech_prob


def _team_cfgs(team_dicts):
    # 重用 eval_meta.team_to_cfgs 的轉換（保持欄位一致）
    import eval_meta as em
    return em.team_to_cfgs(team_dicts)


def _init_ctx(onnx_paths, is_ots, seed, mega_mode="prior",
              mega_threshold=-2.0, stat_points="infer",
              tech_prob=0.15, bring4=False, preview="heur"):
    import eval_meta as em
    import policy as polmod
    _CTX["em"] = em
    _CTX["sim"] = Sim()
    _CTX["policy"] = polmod.OnnxPolicy(
        onnx_paths, is_ots=is_ots, target_mode="obs_blend",
        damage_weight=1.0, mega_mode=mega_mode,
        mega_threshold=mega_threshold)
    _CTX["rng"] = np.random.RandomState(seed)
    _CTX["is_ots"] = bool(is_ots)
    _CTX["stat_points"] = stat_points
    _CTX["move_targets"] = polmod.load_move_targets()
    meta, tech, _tp = _load_pools(tech_prob, stat_points)
    _CTX["meta_teams"] = meta
    _CTX["tech_teams"] = tech
    _CTX["meta_cfgs"] = [_team_cfgs(t) for t in meta]
    _CTX["tech_cfgs"] = [_team_cfgs(t) for t in tech]
    _CTX["tech_prob"] = float(tech_prob)
    _CTX["bring4"] = bool(bring4)
    _CTX["preview"] = preview
    if bring4:
        import team as team_lib
        _CTX["names"] = team_lib.StaticNames()
    else:
        _CTX["names"] = None


def _acts_to_row(st, sim, side, is_ots, acts, mask, turn):
    ids, floats = sim.encode(st, perspective=side, is_ots=is_ots)
    md = sim.move_damage_features(st, side, is_ots)
    kind = [0, 0]
    move_slot = [255, 255]
    switch_idx = [255, 255]
    tgt_side = [255, 255]
    tgt_slot = [255, 255]
    mega = [0, 0]
    tera = [0, 0]
    for s in range(2):
        a = acts[s]
        k = int(a["kind"])
        kind[s] = k
        if k == JOINT_MOVE:
            move_slot[s] = int(a["move_slot"])
            ts_abs = int(a["target_side"])
            tsl = int(a["target_slot"])
            if ts_abs in (0, 1) and tsl in (0, 1):
                tgt_side[s] = 0 if ts_abs == side else 1
                tgt_slot[s] = tsl
            mega[s] = 1 if int(a["mega"]) else 0
            tera[s] = 1 if int(a["tera"]) else 0
        elif k == JOINT_SWITCH:
            switch_idx[s] = int(a["switch_team_idx"])
    return {
        "ids": np.array(ids, dtype=np.int32),
        "floats": np.array(floats, dtype=np.float32),
        "move_damage": np.asarray(md, dtype=np.float32),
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
        "perspective": int(side),
        "turn": int(turn),
        "is_ots": 1 if is_ots else 0,
        "win": -1,
    }


def _play_game(seed, collect, game_idx=0):
    em = _CTX["em"]
    sim = _CTX["sim"]
    policy = _CTX["policy"]
    rng = _CTX["rng"]
    is_ots = _CTX["is_ots"]
    meta_cfgs = _CTX["meta_cfgs"]
    tech_cfgs = _CTX["tech_cfgs"]
    meta_teams = _CTX["meta_teams"]
    tech_teams = _CTX["tech_teams"]
    tp = _CTX.get("tech_prob", 0.0)
    if tech_cfgs and rng.rand() < tp:
        ia = int(rng.randint(len(tech_cfgs)))
        ta_team, ta_cfg = tech_teams[ia], tech_cfgs[ia]
    else:
        ia = int(rng.randint(len(meta_cfgs)))
        ta_team, ta_cfg = meta_teams[ia], meta_cfgs[ia]
    if tech_cfgs and rng.rand() < tp:
        ib = int(rng.randint(len(tech_cfgs)))
        tb_team, tb_cfg = tech_teams[ib], tech_cfgs[ib]
    else:
        ib = int(rng.randint(len(meta_cfgs)))
        tb_team, tb_cfg = meta_teams[ib], meta_cfgs[ib]
    if _CTX.get("bring4", False):
        order_a = preview_order(ta_team, tb_team, _CTX.get("preview", "heur"),
                                _CTX["names"], rng, is_ots)
        order_b = preview_order(tb_team, ta_team, _CTX.get("preview", "heur"),
                                _CTX["names"], rng, is_ots)
        ta_cfg = _team_cfgs([ta_team[int(x)] for x in order_a])
        tb_cfg = _team_cfgs([tb_team[int(x)] for x in order_b])
        leads = (0, 1, 0, 1)
    else:
        lead_a = rng.permutation(6)[:2].tolist()
        lead_b = rng.permutation(6)[:2].tolist()
        leads = (lead_a[0], lead_a[1], lead_b[0], lead_b[1])
    st = sim.reset(ta_cfg, tb_cfg, leads, seed=seed)
    rows = []
    turns = 0
    for _turn in range(80):
        if int(st.game_over) != 0:
            break
        turns += 1
        acts = {
            0: policy.choose_actions(sim, st, 0, rng),
            1: policy.choose_actions(sim, st, 1, rng),
        }
        if collect:
            for side in (0, 1):
                mask = sim.legal_actions(st, side)
                rows.append(_acts_to_row(st, sim, side, is_ots, acts[side],
                                         mask, turns))
        ch = JointChoice()
        em.fill_choice(ch, acts)
        rc = sim.step(st, ch)
        if rc != 0:
            rc = sim.step(st, sim.default_choice(JOINT_NONE))
            if rc != 0:
                break
        em.handle_replacements(sim, st, rng)
    winner = int(st.winner) if int(st.game_over) != 0 else -1
    if collect:
        for r in rows:
            r["replay_idx"] = int(game_idx)
            if winner in (0, 1):
                r["win"] = 1 if winner == int(r["perspective"]) else 0
            else:
                r["win"] = -1
    return turns, rows, winner


def _run_chunk(args):
    (onnx_paths, is_ots, seeds, collect, tech_prob, rng_seed,
     mega_mode, mega_threshold, stat_points, bring4, preview) = args
    _init_ctx(onnx_paths, is_ots, rng_seed, mega_mode=mega_mode,
              mega_threshold=mega_threshold, stat_points=stat_points,
              tech_prob=tech_prob, bring4=bring4, preview=preview)
    rows = []
    turns_total = 0
    turns_per_game = []
    for gi, s in enumerate(seeds):
        t, rs, _w = _play_game(int(s), collect, game_idx=gi)
        turns_total += t
        turns_per_game.append(int(t))
        if collect:
            rows.extend(rs)
    return len(seeds), turns_total, rows, turns_per_game


def _pack_rows(rows, replay_ids, replay_turns, meta):
    replay_idx = np.array([int(r.get("replay_idx", 0)) for r in rows],
                          dtype=np.int32) if rows else np.zeros((0,), np.int32)
    n = len(rows)
    import importlib
    # 直接組出與 bc_npz_v1 相容欄位（重用 build_bc_dataset 的 schema）
    out = {
        "ids": np.stack([r["ids"] for r in rows]).astype(np.int32)
        if n else np.zeros((0, 234), np.int32),
        "floats": np.stack([r["floats"] for r in rows]).astype(np.float32)
        if n else np.zeros((0, 336), np.float32),
    }
    specs = {
        "move_damage": np.float32,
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
        "perspective": np.uint8,
        "turn": np.uint16,
        "is_ots": np.uint8,
        "win": np.int8,
    }
    out["move_damage"] = (np.stack([r["move_damage"] for r in rows])
                          .astype(np.float32) if n
                          else np.zeros((0, 2, 4, 2, 5), np.float32))
    for k, spec in specs.items():
        if k == "move_damage":
            continue
        if isinstance(spec, tuple):
            dtype, width = spec
            out[k] = (np.array([r[k] for r in rows], dtype=dtype) if n
                      else np.zeros((0, width), dtype=dtype))
        else:
            out[k] = (np.array([r[k] for r in rows], dtype=spec) if n
                      else np.zeros((0,), dtype=spec))
    out["replay_idx"] = replay_idx
    out["replay_ids"] = np.array(replay_ids, dtype=str)
    out["replay_turns"] = np.array(replay_turns, dtype=np.int32)
    meta = dict(meta)
    meta["n_samples"] = int(n)
    meta["n_replays"] = int(len(replay_ids))
    out["meta_json"] = np.array(json.dumps(meta, ensure_ascii=False,
                                           sort_keys=True))
    return out


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description="自我對戰 rollout 產生器")
    ap.add_argument("--onnx", required=True)
    ap.add_argument("--games", type=int, default=8)
    ap.add_argument("--ots", type=int, default=1)
    ap.add_argument("--seed", type=int, default=777)
    ap.add_argument("--tech-prob", type=float, default=0.15)
    ap.add_argument("--workers", type=int, default=1)
    ap.add_argument("--out", default=None)
    ap.add_argument("--mega-mode", default="prior",
                    choices=("off", "always", "head", "prior", "action"))
    ap.add_argument("--mega-threshold", type=float, default=-2.0)
    ap.add_argument("--stat-points", default="infer",
                    choices=("zero", "infer"),
                    help="meta/tech pool Stat Points：infer=推估 32/32/2"
                         "（SP-aware 自對戰，預設）；zero=舊 pool evs=0")
    ap.add_argument("--bring4", type=int, default=0, choices=(0, 1),
                    help="1=live-aligned 4 帶 2（6 選 4 先發 2）；0=舊 6 隻全隊")
    ap.add_argument("--preview", default="heur", choices=("heur", "random"),
                    help="bring4 的 team preview 策略（heur 對齊 live/eval）")
    args = ap.parse_args(argv)
    onnx_paths = [p.strip() for p in args.onnx.split(",") if p.strip()]
    collect = args.out is not None
    if collect and args.workers > 1:
        raise SystemExit("--out 收集資料目前僅支援 --workers 1")
    seeds = [int((args.seed * 1000003 + i * 7919) & 0xFFFFFFFF)
             for i in range(args.games)]
    t0 = time.time()
    if args.workers > 1:
        import concurrent.futures as cf
        chunks = [seeds[i::args.workers] for i in range(args.workers)]
        jobs = [(onnx_paths, bool(args.ots), ch, collect, args.tech_prob,
                 int(args.seed + 1000 * wi + 1), args.mega_mode,
                 args.mega_threshold, args.stat_points, args.bring4,
                 args.preview)
                for wi, ch in enumerate(chunks) if ch]
        with cf.ProcessPoolExecutor(max_workers=args.workers) as ex:
            results = list(ex.map(_run_chunk, jobs))
    else:
        results = [_run_chunk((onnx_paths, bool(args.ots), seeds, collect,
                               args.tech_prob, int(args.seed + 1),
                               args.mega_mode, args.mega_threshold,
                               args.stat_points, args.bring4, args.preview))]
    elapsed = time.time() - t0
    games = sum(r[0] for r in results)
    turns = sum(r[1] for r in results)
    rows = []
    replay_turns = []
    if collect:
        for r in results:
            rows.extend(r[2])
            replay_turns.extend(r[3])
    replay_ids = [f"selfplay-{i}-{seeds[i]}" for i in range(games)]
    if not replay_turns:
        replay_turns = [int(round(turns / max(1, games)))] * games
    meta = {
        "format": "bc_npz_v1",
        "obs_schema_version": 1,
        "source": "selfplay_gen_v1",
        "mode": "ots" if args.ots else "cts",
        "onnx": args.onnx,
        "tech_prob": args.tech_prob,
        "mega_mode": args.mega_mode,
        "mega_threshold": args.mega_threshold,
        "stat_points": args.stat_points,
        "bring4": bool(args.bring4),
        "preview": args.preview,
        "seed": args.seed,
        "workers": args.workers,
        "games": games,
        "turns": turns,
        "approximations": [
            "self-play using ONNX policy + obs_blend target search",
            "KO replacements randomized (eval convention)",
            "teams from meta_teams_ots.json + cts_tech_teams_v1.json",
        ] + (["bring4 4-of-6 preview using heuristic/random policy"]
             if args.bring4 else []),
    }
    if collect:
        # 為避免多 worker rows 的 replay_idx 全部 0，重新編 replay_idx 近似由
        # 每場回合數回推過於複雜：單 worker 精確；多 worker 請用單 worker收集。
        # 單 worker 時 rows 已按遊戲順序；直接寫出（win/obs 完整）。
        npz = _pack_rows(rows, replay_ids, replay_turns, meta)
        out_dir = os.path.dirname(os.path.abspath(args.out))
        if out_dir:
            os.makedirs(out_dir, exist_ok=True)
        np.savez_compressed(args.out, **npz)
        meta["samples"] = len(rows)
    summary = {
        "mode": "ots" if args.ots else "cts",
        "games": games,
        "turns": turns,
        "rows": len(rows) if collect else None,
        "elapsed_sec": round(elapsed, 3),
        "games_per_sec": round(games / max(elapsed, 1e-9), 3),
        "turns_per_sec": round(turns / max(elapsed, 1e-9), 3),
        "workers": args.workers,
        "tech_prob": args.tech_prob,
    }
    print(json.dumps(summary, ensure_ascii=False), flush=True)
    if collect:
        print(f"[selfplay] wrote {args.out} rows={len(rows)}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
