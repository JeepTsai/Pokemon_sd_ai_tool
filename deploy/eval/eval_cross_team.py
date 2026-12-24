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
           os.path.join(REPO, "deploy", "showdown"),
           os.path.join(REPO, "data", "scripts")):
    if _p not in sys.path:
        sys.path.insert(0, _p)

import eval_meta as em  # noqa: E402
import team as team_lib  # noqa: E402
from bindings import JointChoice, Sim  # noqa: E402
from bindings.sim import JOINT_MOVE, JOINT_SWITCH  # noqa: E402
from policy import OnnxPolicy  # noqa: E402

DRIZZLE, DROUGHT, SANDSTREAM, SNOWWARNING = 2, 70, 45, 117
TRICK_ROOM_ID = 449
FAKE_OUT_ID = 268
PROTECT_IDS = {182, 197, 612, 659, 790, 850, 906}  # protect family, not Endure
GUARD_IDS = {485, 517}  # Wide Guard / Quick Guard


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
        if mid in GUARD_IDS:
            out["guard"] += 1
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


def _preview_order(team_dicts, opp_team, strategy, names, rng, is_ots):
    """Choose 4 brought (leads first 2) from a 6-mon meta team.

    Generic preview only (no species/team whitelist); `heur` mirrors the live
    client's `choose_team_order` using opponent sets when OTS is available.
    """
    if strategy == "fixed":
        return [0, 1, 2, 3]
    if strategy == "random":
        return rng.permutation(len(team_dicts))[:4].tolist()
    if strategy == "heur":
        opp_sp = [names.species.get(
            (int(m["species_id"]), int(m.get("forme_id", 0))), "")
            for m in opp_team]
        opp_sets = (team_lib.meta_team_to_sets(opp_team, names)
                    if is_ots else None)
        return team_lib.choose_team_order(
            team_dicts, opp_sp, 4, names, opp_sets=opp_sets)
    raise ValueError(f"unknown preview strategy: {strategy!r}")


def _bring4_cfg(team_dicts, order):
    """Build 4-mon MonConfig array for C sim (selected mons only; 2 empty)."""
    return em.team_to_cfgs([team_dicts[int(x)] for x in order])


def _stats_triple(win, loss, draw):
    """W-L-D -> n, wr, Normal-approximation 95% CI (not exact Wilson), z vs 0.5."""
    n = win + loss + draw
    if n <= 0:
        return {"n": 0, "wr": float("nan"), "ci95": [float("nan"), float("nan")],
                "w": 0, "l": 0, "d": 0, "se": float("nan")}
    wr = (win + 0.5 * draw) / n
    # Wilson score interval (uses winrate including half draws as fractional wins)
    z = 1.96
    denom = 1.0 + z * z / n
    center = (wr + z * z / (2.0 * n)) / denom
    half = z * (max(0.0, wr * (1.0 - wr)) / n) ** 0.5 / denom
    return {"n": n, "wr": wr, "w": win, "l": loss, "d": draw,
            "se": (0.25 / n) ** 0.5,
            "ci95": [max(0.0, center - half), min(1.0, center + half)]}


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
    ap.add_argument("--modes", default="ots,cts",
                    help="comma-separated modes: ots,cts")
    ap.add_argument("--no-tactical", action="store_true",
                    help="disable generic mechanism/tactical scoring")
    ap.add_argument("--cand-tactical-weights", default=None,
                    help="JSON tactical weight overrides for candidate")
    ap.add_argument("--base-tactical-weights", default=None,
                    help="JSON tactical weight overrides for baseline")
    ap.add_argument("--cand-mega-mode", default="off",
                    choices=("off", "always", "head", "prior", "action"),
                    help="candidate Mega mode (live default prior; gate off)")
    ap.add_argument("--base-mega-mode", default="off",
                    choices=("off", "always", "head", "prior", "action"),
                    help="baseline Mega mode")
    ap.add_argument("--shallow-search", action="store_true",
                    help="enable 1-ply shallow search for candidate (OTS)")
    ap.add_argument("--search-config", default=None,
                    help="JSON dict overriding shallow search config")
    ap.add_argument("--bring4", action="store_true",
                    help="VGC live-aligned 4-brought/2-leads preview mode "
                         "(default: legacy 6-mon all-usable mode)")
    ap.add_argument("--cand-preview", choices=("heur", "fixed", "random"),
                    default="heur",
                    help="candidate team-preview strategy (requires --bring4)")
    ap.add_argument("--base-preview", choices=("heur", "fixed", "random"),
                    default="heur",
                    help="baseline team-preview strategy (requires --bring4)")
    ap.add_argument("--out", default=None)
    args = ap.parse_args(argv)
    mode_list = [m.strip().lower() for m in args.modes.split(",") if m.strip()]
    for m in mode_list:
        if m not in ("ots", "cts"):
            ap.error("invalid modes entry: %r" % m)
    if not args.bring4 and (args.cand_preview != "heur"
                            or args.base_preview != "heur"):
        ap.error("--cand-preview/--base-preview require --bring4")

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
    names = team_lib.StaticNames() if args.bring4 else None
    preview_cache = {}
    rng_preview = np.random.default_rng(args.seed + 12345)
    tw_c = (json.loads(args.cand_tactical_weights)
            if args.cand_tactical_weights else None)
    tw_b = (json.loads(args.base_tactical_weights)
            if args.base_tactical_weights else None)
    search_cfg = None
    if args.search_config:
        if os.path.isfile(args.search_config):
            with open(args.search_config, encoding="utf-8") as _fp:
                search_cfg = json.load(_fp)
        else:
            search_cfg = json.loads(args.search_config)
    pol_c = OnnxPolicy(args.onnx, is_ots=True,
                       tactical_scoring=not args.no_tactical,
                       tactical_weights=tw_c,
                       mega_mode=args.cand_mega_mode,
                       shallow_search=args.shallow_search,
                       shallow_search_config=search_cfg)
    pol_b = OnnxPolicy(args.baseline, is_ots=True,
                       tactical_scoring=not args.no_tactical,
                       tactical_weights=tw_b,
                       mega_mode=args.base_mega_mode)
    sim = Sim()
    audit = {"move": 0, "switch": 0, "none": 0, "protect": 0, "guard": 0,
             "fake_out": 0, "ally_target": 0, "friendly_fire_dmg": 0,
             "foe_target": 0, "step_retry": 0, "step_fail": 0}
    per_team = {}
    per_arch = {}
    win = loss = draw = 0
    mode_totals = {m: [0, 0, 0] for m in mode_list}
    game_records = []
    rng_game = np.random.default_rng(args.seed + 7)
    n = len(picked)
    for mode in mode_list:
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
                        # Candidate is picked[i] when cand_side=0 else
                        # picked[j]; baseline is the other team.
                        ci = i if cand_side == 0 else j
                        bi = j if cand_side == 0 else i
                        rec_preview = None
                        if args.bring4:
                            kc = ("c", ci, bi, args.cand_preview, ots)
                            if kc not in preview_cache:
                                preview_cache[kc] = _preview_order(
                                    picked[ci], picked[bi],
                                    args.cand_preview, names,
                                    rng_preview, ots)
                            kb = ("b", bi, ci, args.base_preview, ots)
                            if kb not in preview_cache:
                                preview_cache[kb] = _preview_order(
                                    picked[bi], picked[ci],
                                    args.base_preview, names,
                                    rng_preview, ots)
                            order_c = preview_cache[kc]
                            order_b = preview_cache[kb]
                            cfg_c = _bring4_cfg(picked[ci], order_c)
                            cfg_b = _bring4_cfg(picked[bi], order_b)
                            rec_preview = {
                                "cand_order": list(order_c),
                                "base_order": list(order_b),
                            }
                            if cand_side == 0:
                                w = run_game(sim, cfg_c, cfg_b, seed,
                                             pol_c, pol_b, ots, rng_game,
                                             0, audit)
                            else:
                                w = run_game(sim, cfg_b, cfg_c, seed,
                                             pol_b, pol_c, ots, rng_game,
                                             1, audit)
                        elif cand_side == 0:
                            w = run_game(sim, cfgs[i], cfgs[j], seed,
                                         pol_c, pol_b, ots, rng_game,
                                         0, audit)
                        else:
                            # side0 = baseline picked[i] (pol_b),
                            # side1 = candidate picked[j] (pol_c).
                            w = run_game(sim, cfgs[i], cfgs[j], seed,
                                         pol_b, pol_c, ots, rng_game,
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
                        mode_totals[mode][0 if res == 1.0 else (1 if res == 0.0 else 2)] += 1
                        key = "T%02d:%s:%s" % (
                            ci, _team_label(picked[ci]), archs[ci])
                        bkey = "T%02d:%s:%s" % (
                            bi, _team_label(picked[bi]), archs[bi])
                        rec_game = {
                            "i": i, "j": j, "mode": mode, "seed_i": seed_i,
                            "seed": int(seed), "cand_side": cand_side,
                            "res": res, "team_i": key, "team_j": bkey,
                            "arch_i": archs[ci], "arch_j": archs[bi],
                            "cand_team": key, "base_team": bkey,
                            "cand_arch": archs[ci], "base_arch": archs[bi],
                        }
                        if rec_preview is not None:
                            rec_game.update(rec_preview)
                        game_records.append(rec_game)
                        rec = per_team.setdefault(
                            key, {"ots": [0, 0, 0], "cts": [0, 0, 0]})
                        rec[mode][0] += int(res == 1.0)
                        rec[mode][1] += int(res == 0.5)
                        rec[mode][2] += 1
                        arec = per_arch.setdefault(
                            archs[ci], {"ots": [0, 0, 0], "cts": [0, 0, 0]})
                        arec[mode][0] += int(res == 1.0)
                        arec[mode][1] += int(res == 0.5)
                        arec[mode][2] += 1
    total = win + loss + draw
    overall_stats = _stats_triple(win, loss, draw)
    by_mode_stats = {m: _stats_triple(*mode_totals[m]) for m in mode_list}
    print("[cross-team] candidate=%s baseline=%s teams=%d games=%d " % (
        os.path.basename(args.onnx), os.path.basename(args.baseline), n,
        total))
    print("[cross-team] overall W-L-D = %d-%d-%d (wr=%.3f, "
          "95%%CI %.3f..%.3f, se=%.3f)" % (
              win, loss, draw, overall_stats["wr"],
              overall_stats["ci95"][0], overall_stats["ci95"][1],
              overall_stats["se"]))
    for m in mode_list:
        st = by_mode_stats[m]
        print("[cross-team] mode=%s W-L-D=%d-%d-%d wr=%.3f "
              "95%%CI %.3f..%.3f" % (
                  m, st["w"], st["l"], st["d"], st["wr"],
                  st["ci95"][0], st["ci95"][1]))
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
    search_health = (pol_c.get_search_health()
                     if hasattr(pol_c, "get_search_health") else {})
    if search_health:
        print("[cross-team] search_health:", json.dumps(
            search_health, sort_keys=True))
    if args.out:
        with open(args.out, "w", encoding="utf-8") as f:
            json.dump({
                "overall": [win, loss, draw],
                "stats": overall_stats,
                "by_mode": by_mode_stats,
                "params": {
                    "teams": args.teams, "opponents": args.opponents,
                    "seeds": args.seeds, "seed": args.seed,
                    "modes": mode_list, "candidate": args.onnx,
                    "baseline": args.baseline,
                    "tactical": not args.no_tactical,
                    "bring4": bool(args.bring4),
                    "cand_preview": args.cand_preview,
                    "base_preview": args.base_preview,
                    "cand_mega_mode": args.cand_mega_mode,
                    "base_mega_mode": args.base_mega_mode,
                    "cand_shallow_search": bool(args.shallow_search),
                    "cand_search_config": search_cfg or {},
                },
                "manifest": [{
                    "i": i, "label": _team_label(picked[i]),
                    "archetype": archs[i],
                } for i in range(n)],
                "per_team": per_team, "per_archetype": per_arch,
                "audit": audit,
                "search_health": search_health,
                "games": game_records,
            }, f, indent=2, ensure_ascii=False)
    sim.shutdown()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
