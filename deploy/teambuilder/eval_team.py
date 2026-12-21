#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""eval_team.py — 組隊工具 MVP：評估自訂隊伍對 meta 隊伍池的勝率。

用法：
    python deploy/teambuilder/eval_team.py --team my_team.json \
        --onnx deploy/onnx/reg_md_v27.onnx --matchups 20 --ots 1
    python deploy/teambuilder/eval_team.py --team-packed-file team.txt ...

- `--team`：JSON list，每隻 = {species,item,ability,moves:[...],nature,evs:[6]}
  （evs 可省略 → assume 0）。
- `--team-packed-file`：Showdown packed showteam 字串（`unpack_showteam` 格式）。
- 對 meta pool `data/static/meta_teams_ots.json` 隨機抽隊／抽 meta 首發；我方
  預設首發前兩隻（`--user-leads` 可改）。每 matchup 打 2 場（側別對稱），
  雙方皆用 v27 ONNX + `obs_blend` 搜尋（與正式推論策略一致）。
"""
from __future__ import annotations

import argparse
import json
import os
import sys

import numpy as np

REPO = os.path.abspath(os.path.join(os.path.dirname(__file__),
                                    os.pardir, os.pardir))
for p in (os.path.join(REPO, "data", "scripts"), REPO,
          os.path.join(REPO, "deploy", "eval"),
          os.path.join(REPO, "deploy", "inference")):
    if p not in sys.path:
        sys.path.insert(0, p)

import parse_replay as pr  # noqa: E402
import replay_to_sim as r2s  # noqa: E402
import eval_meta as em  # noqa: E402
import policy as polmod  # noqa: E402
from bindings import JointChoice, Sim  # noqa: E402
from bindings.sim import JOINT_NONE  # noqa: E402


def _load_team_sets(args):
    if args.team:
        with open(args.team, encoding="utf-8") as fp:
            sets = json.load(fp)
        if isinstance(sets, dict) and "sets" in sets:
            sets = sets["sets"]
    else:
        with open(args.team_packed_file, encoding="utf-8") as fp:
            text = fp.read().strip()
        # 支援 replay log 行（|showteam|p1|...）或純 packed
        if "|showteam|" in text:
            parts = text.split("|showteam|", 1)[1].split("|")
            text = parts[-1]
        sets = pr.unpack_showteam(text)
    if not isinstance(sets, list) or len(sets) != 6:
        raise SystemExit(f"隊伍需 6 隻配置，實得 {len(sets) if isinstance(sets, list) else type(sets)}")
    return sets


def run_game(sim, team_a, team_b, leads, seed, policy, rng, max_turns=80):
    st = sim.reset(team_a, team_b, tuple(leads), seed=seed)
    for _turn in range(max_turns):
        if int(st.game_over) != 0:
            break
        acts = {
            0: policy.choose_actions(sim, st, 0, rng),
            1: policy.choose_actions(sim, st, 1, rng),
        }
        ch = JointChoice()
        em.fill_choice(ch, acts)
        rc = sim.step(st, ch)
        if rc != 0:
            rc = sim.step(st, sim.default_choice(JOINT_NONE))
            if rc != 0:
                break
        em.handle_replacements(sim, st, rng)
    if int(st.game_over) == 0:
        return -1
    return int(st.winner)


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description="隊伍對 meta pool 胜率評估")
    ap.add_argument("--team", default=None, help="隊伍 JSON（sets 列表）")
    ap.add_argument("--team-packed-file", default=None)
    ap.add_argument("--onnx", required=True)
    ap.add_argument("--pool", default=os.path.join(
        REPO, "data", "static", "meta_teams_ots.json"))
    ap.add_argument("--matchups", type=int, default=20)
    ap.add_argument("--ots", type=int, default=1)
    ap.add_argument("--seed", type=int, default=777)
    ap.add_argument("--user-leads", default="0,1")
    ap.add_argument("--out", default=None)
    args = ap.parse_args(argv)
    if not args.team and not args.team_packed_file:
        raise SystemExit("需指定 --team 或 --team-packed-file")
    tables = r2s.StaticTables()
    sets = _load_team_sets(args)
    try:
        user_cfgs = r2s.team_from_sets(sets, tables, assume_evs=(0,) * 6)
    except Exception as exc:
        raise SystemExit(f"隊伍配置轉換失敗：{exc}")
    if any(int(m.species_id) <= 0 for m in user_cfgs):
        raise SystemExit("隊伍含無效 species_id")
    with open(args.pool, encoding="utf-8") as fp:
        raw_pool = json.load(fp)["teams"]
    uniq = []
    seen = set()
    for t in raw_pool:
        sig = em._team_sig(t)
        if sig in seen:
            continue
        seen.add(sig)
        uniq.append(t)
    pool_cfgs = [em.team_to_cfgs(t) for t in uniq]
    lead_u = [int(x) for x in args.user_leads.split(",")]
    if len(lead_u) != 2 or len(set(lead_u)) != 2 or \
            any(x < 0 or x >= 6 for x in lead_u):
        raise SystemExit("--user-leads 需為兩個不同的 0..5 索引")
    policy = polmod.OnnxPolicy(
        [p.strip() for p in args.onnx.split(",") if p.strip()],
        is_ots=bool(args.ots), target_mode="obs_blend", damage_weight=1.0)
    rng = np.random.RandomState(args.seed)
    wins = losses = draws = 0
    matchups_out = []
    with Sim() as sim:
        for mi in range(args.matchups):
            pi = int(rng.randint(len(pool_cfgs)))
            meta_cfgs = pool_cfgs[pi]
            lead_m = rng.permutation(6)[:2].tolist()
            seed = int((args.seed * 1000003 + mi * 7919) & 0xFFFFFFFF)
            # game0: user side0, meta side1; game1: meta side0, user side1
            for swap in (0, 1):
                if swap == 0:
                    t0, t1 = user_cfgs, meta_cfgs
                    leads = [lead_u[0], lead_u[1], lead_m[0], lead_m[1]]
                    u_side = 0
                else:
                    t0, t1 = meta_cfgs, user_cfgs
                    leads = [lead_m[0], lead_m[1], lead_u[0], lead_u[1]]
                    u_side = 1
                w = run_game(sim, t0, t1, leads, seed, policy, rng)
                if w == -1:
                    draws += 1
                elif w == u_side:
                    wins += 1
                else:
                    losses += 1
    total = wins + losses + draws
    res = {
        "mode": "ots" if args.ots else "cts",
        "games": total, "wins": wins, "losses": losses, "draws": draws,
        "win_rate": wins / max(1, total),
        "matchups": args.matchups, "pool_teams": len(pool_cfgs),
        "search": "v27 ONNX + obs_blend W=1.0",
    }
    print(json.dumps(res, ensure_ascii=False), flush=True)
    if args.out:
        os.makedirs(os.path.dirname(os.path.abspath(args.out)),
                    exist_ok=True)
        with open(args.out, "w", encoding="utf-8") as fp:
            fp.write(f"# 隊伍評估報告\n\n- 模式：{res['mode'].upper()}\n"
                     f"- 場數：{total}（{wins} 勝 {losses} 負 {draws} 和）\n"
                     f"- 勝率：**{res['win_rate']:.3f}**\n"
                     f"- 隊伍池：{len(pool_cfgs)} 隊；搜尋：{res['search']}\n"
                     f"- 近似：EV 缺省 0、OTS showteam 配置；resync 對局模擬\n")
        print(f"[teambuilder] wrote {args.out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
