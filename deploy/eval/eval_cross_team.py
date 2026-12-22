#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""eval_cross_team.py -- multi-team OTS/CTS C-sim cross-team evaluation.

Maps each selected meta team against two other selected teams (side-swapped),
for OTS and CTS observations, and reports per-team / per-archetype winrate plus
decision audit counters for the candidate policy.
"""
from __future__ import annotations

import argparse
import json
import os
import sys

import numpy as np

REPO = os.path.abspath(os.path.join(os.path.dirname(__file__),
                                    os.pardir, os.pardir))
for _p in (REPO, os.path.join(REPO, "deploy", "eval"),
           os.path.join(REPO, "deploy", "inference"),
           os.path.join(REPO, "data", "scripts")):
    if _p not in sys.path:
        sys.path.insert(0, _p)

import eval_meta as em  # noqa: E402
from bindings import JointChoice, Sim  # noqa: E402
from bindings.sim import JOINT_MOVE, JOINT_SWITCH  # noqa: E402
from policy import OnnxPolicy  # noqa: E402

DROUGHT, DRIZZLE, SANDSTREAM, SNOWWARNING = 73, 2, 45, 81
TRICK_ROOM_ID = 449
FAKE_OUT_ID = 268
PROTECT_IDS = {182, 197, 203}


def _archetype(team):
    abil = {int(d.get("ability_id", 0)) for d in team}
    moves = {int(m) for d in team for m in d.get("moves", [])}
    if DRIZZLE in abil:
        return "rain"
    if DROUGHT in abil:
        return "sun"
    if SANDSTREAM in abil:
        return "sand"
    if SNOWWARNING in abil:
        return "snow"
    if TRICK_ROOM_ID in moves:
        return "trick_room"
    return "balance"


def _team_label(team):
    import csv
    global _SP_NAME
    if "_SP_NAME" not in globals():
        with open(os.path.join(REPO, "data", "static", "species.csv"),
                  encoding="utf-8-sig") as f:
            _SP_NAME = {}
            for r in csv.DictReader(f):
                _SP_NAME.setdefault(int(r["species_id"]), r["name"])
    sp = []
    for d in team[:2]:
        sp.append(_SP_NAME.get(int(d["species_id"]), str(d["species_id"])))
    return "/".join(sp)


def _decode_audit(sim, st, side, acts, out):
    for slot, a in enumerate(acts):
        ti = int(st.active_slots[side][slot])
        if ti < 0:
            continue
        kind = int(a["kind"])
        if kind == JOINT_SWITCH:
            out["switch"] += 1
            continue
        if kind != JOINT_MOVE:
            out["none"] += 1
            continue
        mid = int(st.mons[side][ti].cfg.moves[int(a["move_slot"])])
        if mid in PROTECT_IDS:
            out["protect"] += 1
        if mid == FAKE_OUT_ID:
            out["fake_out"] += 1
        ts = int(a["target_side"])
        if ts == side:
            out["ally_target"] += 1
            minfo = em._load_obs_tables()[0].get(mid)
            if minfo and minfo[1] != 2 and minfo[2] > 0:
                out["friendly_fire_dmg"] += 1
        elif ts in (0, 1):
            out["foe_target"] += 1
        out["move"] += 1


def run_game(sim, ca, cb, seed, pol_a, pol_b, is_ots, rng, candidate_side,
             audit, max_turns=80):
    st = sim.reset(ca, cb, (0, 1, 0, 1), seed=seed)
    for _turn in range(max_turns):
        if int(st.game_over) != 0:
            break
        acts = {
            0: pol_a.choose_actions(sim, st, 0, rng),
            1: pol_b.choose_actions(sim, st, 1, rng),
        }
        if candidate_side == 0:
            _decode_audit(sim, st, 0, acts[0], audit)
        else:
            _decode_audit(sim, st, 1, acts[1], audit)
        ch = JointChoice()
        em.fill_choice(ch, acts)
        rc = sim.step(st, ch)
        if rc != 0:
            audit["step_retry"] += 1
            rc = sim.step(st, sim.default_choice(0))
            if rc != 0:
                audit["step_fail"] += 1
                break
        em.handle_replacements(sim, st, rng)
    if int(st.game_over) == 0:
        return -1
    return int(st.winner)


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("--onnx", required=True, help="candidate ONNX")
    ap.add_argument("--baseline", required=True, help="baseline ONNX")
    ap.add_argument("--pool", default=os.path.join(
        REPO, "data", "static", "meta_teams_ots.json"))
    ap.add_argument("--teams", type=int, default=8)
    ap.add_argument("--opponents", type=int, default=2)
    ap.add_argument("--seeds", type=int, default=2)
    ap.add_argument("--seed", type=int, default=4242)
    ap.add_argument("--out", default=None)
    args = ap.parse_args(argv)

    with open(args.pool, encoding="utf-8") as fp:
        pool = json.load(fp)["teams"]
    uniq = []
    seen = set()
    for t in pool:
        sig = em._team_sig(t)
        if sig in seen:
            continue
        seen.add(sig)
        uniq.append(t)
    rng = np.random.default_rng(args.seed)
    order = rng.permutation(len(uniq))[:args.teams].tolist()
    picked = [uniq[i] for i in order]
    # Strategically include archetype diversity where available.
    try:
        import replay_to_sim as r2s
        tables = r2s.StaticTables()
        picked = [em.apply_stat_points(t, tables, infer=True) for t in picked]
    except Exception:
        tables = None
    cfgs = [em.team_to_cfgs(t) for t in picked]
    archs = [_archetype(t) for t in picked]
    pol_c = OnnxPolicy(args.onnx, is_ots=True)
    pol_b = OnnxPolicy(args.baseline, is_ots=True)
    sim = Sim()
    audit = {"move": 0, "switch": 0, "none": 0, "protect": 0,
             "fake_out": 0, "ally_target": 0, "friendly_fire_dmg": 0,
             "foe_target": 0, "step_retry": 0, "step_fail": 0}
    per_team = {}
    per_arch = {}
    win = loss = draw = 0
    rng_game = np.random.default_rng(args.seed + 7)
    n = len(picked)
    for mode in ("ots", "cts"):
        for i in range(n):
            for k in range(args.opponents):
                j = (i + 1 + k * 2) % n
                if j == i:
                    j = (j + 1) % n
                ots = (mode == "ots")
                pol_c.is_ots = ots
                pol_b.is_ots = ots
                for seed_i in range(args.seeds):
                    for cand_side in (0, 1):
                        seed = (args.seed * 1000003 + i * 1009 + j * 37
                                + seed_i * 11 + cand_side) & 0xFFFFFFFF
                        if cand_side == 0:
                            w = run_game(sim, cfgs[i], cfgs[j], seed,
                                         pol_c, pol_b, ots, rng_game,
                                         0, audit)
                        else:
                            w = run_game(sim, cfgs[j], cfgs[i], seed,
                                         pol_c, pol_b, ots, rng_game,
                                         1, audit)
                        if w < 0:
                            draw += 1
                            res = 0.5
                        elif w == cand_side:
                            win += 1
                            res = 1.0
                        else:
                            loss += 1
                            res = 0.0
                        key = "T%02d:%s:%s" % (i, _team_label(picked[i]), archs[i])
                        rec = per_team.setdefault(
                            key, {"ots": [0, 0, 0], "cts": [0, 0, 0]})
                        rec[mode][0] += int(res == 1.0)
                        rec[mode][1] += int(res == 0.5)
                        rec[mode][2] += 1
                        arec = per_arch.setdefault(
                            archs[i], {"ots": [0, 0, 0], "cts": [0, 0, 0]})
                        arec[mode][0] += int(res == 1.0)
                        arec[mode][1] += int(res == 0.5)
                        arec[mode][2] += 1
    total = win + loss + draw
    print("[cross-team] candidate=%s baseline=%s teams=%d games=%d " % (
        os.path.basename(args.onnx), os.path.basename(args.baseline), n,
        total))
    print("[cross-team] overall W-L-D = %d-%d-%d (wr=%.3f)" % (
        win, loss, draw, (win + 0.5 * draw) / max(1, total)))
    for key in sorted(per_team):
        parts = []
        for mode in ("ots", "cts"):
            r = per_team[key].get(mode, [0, 0, 0])
            parts.append("%s W%d/D%d/%d" % (mode, r[0], r[1], r[2]))
        print("  %-34s %s" % (key, " | ".join(parts)))
    print("[cross-team] archetypes:")
    for a in sorted(per_arch):
        parts = []
        for mode in ("ots", "cts"):
            r = per_arch[a].get(mode, [0, 0, 0])
            parts.append("%s %.3f (%d/%d)" % (
                mode, (r[0] + 0.5 * r[1]) / max(1, r[2]), r[0], r[2]))
        print("  %-12s %s" % (a, " | ".join(parts)))
    print("[cross-team] audit:", json.dumps(audit, sort_keys=True))
    if args.out:
        with open(args.out, "w", encoding="utf-8") as f:
            json.dump({"overall": [win, loss, draw],
                       "per_team": per_team, "per_archetype": per_arch,
                       "audit": audit}, f, indent=2, ensure_ascii=False)
    sim.shutdown()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
