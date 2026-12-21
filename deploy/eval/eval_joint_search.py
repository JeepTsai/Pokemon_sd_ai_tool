#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""eval_joint_search.py — 1-ply 聯合動作搜尋 ablation（OnnxPolicy）。

A 方啟用 `joint_search`（top-k 聯合動作 + C sim step + 模型 value head），
B 方為純 `obs_blend` policy；雙方同模型、meta pool 隊伍、每 matchup 2 場
（A 持 team_a side0/B 持 team_b side1；B 持 team_a side0/A 持 team_b side1）。
僅 OTS 有效（CTS 因 C state 隱藏資訊不洩漏問題先不啟用，會退回一般 policy）。
"""
from __future__ import annotations

import argparse
import json
import os
import sys
import time

import numpy as np

REPO = os.path.abspath(os.path.join(os.path.dirname(__file__),
                                    os.pardir, os.pardir))
for p in (REPO, os.path.join(REPO, "deploy", "eval"),
          os.path.join(REPO, "deploy", "inference")):
    if p not in sys.path:
        sys.path.insert(0, p)

import eval_meta as em  # noqa: E402
import policy as polmod  # noqa: E402
from bindings import JointChoice, Sim  # noqa: E402
from bindings.sim import JOINT_NONE  # noqa: E402


def run_game(sim, team_a, team_b, leads, seed, p0, p1, rng, max_turns=80):
    st = sim.reset(team_a, team_b, tuple(leads), seed=seed)
    for _turn in range(max_turns):
        if int(st.game_over) != 0:
            break
        acts = {
            0: p0.choose_actions(sim, st, 0, rng),
            1: p1.choose_actions(sim, st, 1, rng),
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
    ap = argparse.ArgumentParser()
    ap.add_argument("--a", required=True)
    ap.add_argument("--b", default=None, help="省略＝與 --a 同模型")
    ap.add_argument("--pool", default=os.path.join(
        REPO, "data", "static", "meta_teams_ots.json"))
    ap.add_argument("--matchups", type=int, default=10)
    ap.add_argument("--ots", type=int, default=1)
    ap.add_argument("--seed", type=int, default=777)
    ap.add_argument("--top-k", type=int, default=2)
    ap.add_argument("--chance", type=int, default=1)
    ap.add_argument("--prior-weight", type=float, default=0.0)
    args = ap.parse_args(argv)
    with open(args.pool, encoding="utf-8") as fp:
        raw = json.load(fp)["teams"]
    uniq = []
    seen = set()
    for t in raw:
        s = em._team_sig(t)
        if s in seen:
            continue
        seen.add(s)
        uniq.append(t)
    cfgs = [em.team_to_cfgs(t) for t in uniq]
    paths_a = [p.strip() for p in args.a.split(",") if p.strip()]
    paths_b = ([p.strip() for p in args.b.split(",") if p.strip()]
               if args.b else paths_a)
    pol_a = polmod.OnnxPolicy(
        paths_a, is_ots=bool(args.ots), target_mode="obs_blend",
        damage_weight=1.0, joint_search=True, joint_top_k=args.top_k,
        joint_chance=args.chance, joint_prior_weight=args.prior_weight)
    pol_b = polmod.OnnxPolicy(
        paths_b, is_ots=bool(args.ots), target_mode="obs_blend",
        damage_weight=1.0, joint_search=False)
    rng = np.random.RandomState(args.seed)
    wins = losses = draws = 0
    t0 = time.time()
    with Sim() as sim:
        for mi in range(args.matchups):
            ia = int(rng.randint(len(cfgs)))
            ib = int(rng.randint(len(cfgs) - 1))
            if ib >= ia:
                ib += 1
            ta, tb = cfgs[ia], cfgs[ib]
            lead_a = rng.permutation(6)[:2].tolist()
            lead_b = rng.permutation(6)[:2].tolist()
            seed = int((args.seed * 1000003 + mi * 7919) & 0xFFFFFFFF)
            # game0: A holds ta side0, B holds tb side1
            w0 = run_game(sim, ta, tb,
                          [lead_a[0], lead_a[1], lead_b[0], lead_b[1]],
                          seed, pol_a, pol_b, rng)
            if w0 == -1:
                draws += 1
            elif w0 == 0:
                wins += 1
            else:
                losses += 1
            # game1: B holds ta side0, A holds tb side1
            w1 = run_game(sim, ta, tb,
                          [lead_a[0], lead_a[1], lead_b[0], lead_b[1]],
                          seed + 31, pol_b, pol_a, rng)
            if w1 == -1:
                draws += 1
            elif w1 == 1:
                wins += 1
            else:
                losses += 1
    total = wins + losses + draws
    res = {"mode": "ots" if args.ots else "cts", "games": total,
           "a_wins": wins, "b_wins": losses, "draws": draws,
           "a_win_rate": wins / max(1, total),
           "joint_top_k": args.top_k, "joint_chance": args.chance,
           "joint_prior_weight": args.prior_weight,
           "elapsed_sec": round(time.time() - t0, 1)}
    print(json.dumps(res, ensure_ascii=False), flush=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
