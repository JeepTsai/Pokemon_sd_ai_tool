#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""eval_cts_tech.py — CTS 資訊差 tech 情境對戰評估（含 Aqua Jet 觸發計數）。

對 `data/static/cts_tech_teams_v1.json` 的每個 scenario（tech/control）：
  - 固定 tech 隊首發前兩隻（Armarouge+Primarina），對手從 meta pool 抽隊與首發；
  - 每 matchup 兩場：game0 A 持 tech 隊 side0 vs B 持 meta team side1；
    game1 B 持 tech 隊 side0 vs A 持 meta team side1（側別／隊伍對稱）；
  - 雙方使用 OnnxPolicy（預設 v27 系列 ONNX＋obs_blend W=1.0）；
  - 統計每 scenario A 胜率並額外記錄 Aqua Jet 使用次數（驗證 tech 有被執行）。
"""
from __future__ import annotations

import argparse
import json
import os
import sys

import numpy as np

REPO = os.path.abspath(os.path.join(os.path.dirname(__file__),
                                    os.pardir, os.pardir))
for p in (REPO, os.path.join(REPO, "deploy", "eval"),
          os.path.join(REPO, "deploy", "inference"),
          os.path.join(REPO, "data", "scripts")):
    if p not in sys.path:
        sys.path.insert(0, p)

import eval_meta as em  # noqa: E402
import policy as polmod  # noqa: E402
from bindings import JointChoice, Sim  # noqa: E402
from bindings.sim import JOINT_MOVE, JOINT_NONE  # noqa: E402


def _move_id_for_num(tables, num):
    name = tables.move_name.get(num)
    return num


def run_game(sim, team_a, team_b, leads, seed, pol_a, pol_b, rng,
             aqua_jet_id=None, counters=None, max_turns=80):
    st = sim.reset(team_a, team_b, tuple(leads), seed=seed)
    for _turn in range(max_turns):
        if int(st.game_over) != 0:
            break
        acts = {
            0: pol_a.choose_actions(sim, st, 0, rng),
            1: pol_b.choose_actions(sim, st, 1, rng),
        }
        if aqua_jet_id is not None and counters is not None:
            for side in (0, 1):
                for slot in (0, 1):
                    a = acts[side][slot]
                    if int(a["kind"]) != JOINT_MOVE:
                        continue
                    ti = int(st.active_slots[side][slot])
                    if ti < 0:
                        continue
                    mid = polmod.mon_move_id(st.mons[side][ti],
                                             int(a["move_slot"]))
                    if mid == aqua_jet_id:
                        counters[side] += 1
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
    ap = argparse.ArgumentParser(description="CTS tech 情境評估")
    ap.add_argument("--a", required=True, help="模型 A ONNX（可逗號分隔集成）")
    ap.add_argument("--b", required=True, help="模型 B ONNX")
    ap.add_argument("--tech-pool", default=os.path.join(
        REPO, "data", "static", "cts_tech_teams_v1.json"))
    ap.add_argument("--opp-pool", default=os.path.join(
        REPO, "data", "static", "meta_teams_ots.json"))
    ap.add_argument("--matchups", type=int, default=10,
                    help="每 scenario 的 meta 對手隊數（每隊 2 場）")
    ap.add_argument("--ots", type=int, default=0)
    ap.add_argument("--seed", type=int, default=900)
    ap.add_argument("--out", default=None)
    ap.add_argument("--a-mega-mode", default="off",
                    choices=("off", "always", "head", "prior", "action"))
    ap.add_argument("--b-mega-mode", default="off",
                    choices=("off", "always", "head", "prior", "action"))
    ap.add_argument("--a-mega-threshold", type=float, default=-2.0)
    ap.add_argument("--b-mega-threshold", type=float, default=-2.0)
    ap.add_argument("--stat-points", default="zero",
                    choices=("zero", "infer"))
    args = ap.parse_args(argv)
    with open(args.tech_pool, encoding="utf-8") as fp:
        tech_data = json.load(fp)
    scenarios = tech_data.get("scenarios") or []
    tech_teams = tech_data.get("teams") or []
    names = [s.get("name", f"scenario_{i}") for i, s in enumerate(scenarios)]
    if len(names) != len(tech_teams):
        names = [f"scenario_{i}" for i in range(len(tech_teams))]
    with open(args.opp_pool, encoding="utf-8") as fp:
        raw_pool = json.load(fp)["teams"]
    if args.stat_points == "infer":
        import replay_to_sim as _r2s
        _sp_tables = _r2s.StaticTables()
        tech_teams = [em.apply_stat_points(t, _sp_tables, infer=True)
                      for t in tech_teams]
        raw_pool = [em.apply_stat_points(t, _sp_tables, infer=True)
                    for t in raw_pool]
    tech_cfgs = [em.team_to_cfgs(t) for t in tech_teams]
    uniq = []
    seen = set()
    for t in raw_pool:
        sig = em._team_sig(t)
        if sig in seen:
            continue
        seen.add(sig)
        uniq.append(t)
    opp_cfgs = [em.team_to_cfgs(t) for t in uniq]
    pol_a = polmod.OnnxPolicy(
        [p.strip() for p in args.a.split(",") if p.strip()],
        is_ots=bool(args.ots), target_mode="obs_blend", damage_weight=1.0,
        mega_mode=args.a_mega_mode, mega_threshold=args.a_mega_threshold)
    pol_b = polmod.OnnxPolicy(
        [p.strip() for p in args.b.split(",") if p.strip()],
        is_ots=bool(args.ots), target_mode="obs_blend", damage_weight=1.0,
        mega_mode=args.b_mega_mode, mega_threshold=args.b_mega_threshold)
    import replay_to_sim as r2s
    tables = r2s.StaticTables()
    aqua_jet_id = tables.move_id("Aqua Jet")
    rng = np.random.RandomState(args.seed)
    per = {}
    wins_total = games_total = draws_total = 0
    with Sim() as sim:
        for si, (name, tech_cfg) in enumerate(zip(names, tech_cfgs)):
            w = l = d = 0
            aj_counts = [0, 0]
            for mi in range(args.matchups):
                oi = int(rng.randint(len(opp_cfgs)))
                opp_cfg = opp_cfgs[oi]
                lead_m = rng.permutation(6)[:2].tolist()
                seed = int((args.seed * 1000003 + si * 10007 + mi * 7919)
                           & 0xFFFFFFFF)
                # game0: A holds tech side0, B holds opp side1
                counters0 = [0, 0]
                r0 = run_game(sim, tech_cfg, opp_cfg,
                              [0, 1, lead_m[0], lead_m[1]], seed,
                              pol_a, pol_b, rng,
                              aqua_jet_id=aqua_jet_id, counters=counters0)
                if r0 == -1:
                    d += 1
                elif r0 == 0:
                    w += 1
                else:
                    l += 1
                aj_counts[0] += counters0[0]
                # game1: B holds tech side0, A holds opp side1
                counters1 = [0, 0]
                r1 = run_game(sim, tech_cfg, opp_cfg,
                              [0, 1, lead_m[0], lead_m[1]], seed + 17,
                              pol_b, pol_a, rng,
                              aqua_jet_id=aqua_jet_id, counters=counters1)
                if r1 == -1:
                    d += 1
                elif r1 == 1:
                    w += 1
                else:
                    l += 1
                aj_counts[1] += counters1[0]
            g = w + l + d
            per[name] = {"games": g, "a_wins": w, "b_wins": l,
                         "draws": d, "a_win_rate": w / max(1, g),
                         "aqua_jet_uses_tech_side": aj_counts[0],
                         "aqua_jet_uses_opp_side": aj_counts[1]}
            wins_total += w
            draws_total += d
            games_total += g
            print(f"[cts_tech] {name}: A {w}-{l}-{d} "
                  f"({w / max(1, g):.3f}) AJ tech/opp="
                  f"{aj_counts[0]}/{aj_counts[1]}", flush=True)
    res = {"mode": "ots" if args.ots else "cts",
           "matchups_per_scenario": args.matchups,
           "games": games_total, "a_wins": wins_total,
           "b_wins": games_total - wins_total - draws_total,
           "draws": draws_total,
           "a_win_rate": wins_total / max(1, games_total),
           "scenarios": per}
    print(json.dumps(res, ensure_ascii=False), flush=True)
    if args.out:
        with open(args.out, "w", encoding="utf-8") as fp:
            json.dump(res, fp, ensure_ascii=False, indent=2)
        print(f"[cts_tech] wrote {args.out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
