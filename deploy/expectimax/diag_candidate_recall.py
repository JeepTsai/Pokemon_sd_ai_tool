#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""diag_candidate_recall.py -- tactic-matrix candidate recall diagnostic.

Plan 010 step 2: for every tactic_matrix scenario, generate the shallow-search
side-0 candidate list with the formal-evaluation search config, decode each
candidate with tactic_matrix._decode and run the scenario check.  Reports:
  - pure policy pass (choose_actions with _skip_search=True)
  - whether any candidate passes
  - rank (1-based) of the first passing candidate
  - number of candidates
  - whether the actual shallow-search chosen action passes
Inference-only, no training, no sim changes.
"""
from __future__ import annotations

import argparse
import json
import os
import sys

import numpy as np

HERE = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.abspath(os.path.join(HERE, os.pardir, os.pardir))
for _p in (HERE, REPO, os.path.join(REPO, "deploy", "inference"),
           os.path.join(REPO, "deploy", "eval"),
           os.path.join(REPO, "data", "scripts")):
    if _p not in sys.path:
        sys.path.insert(0, _p)

from bindings import Sim  # noqa: E402
import shallow_search as ss  # noqa: E402
import tactic_matrix as tm  # noqa: E402
from bindings.sim import JOINT_MOVE, JOINT_SWITCH  # noqa: E402


def _format_actions(dec):
    out = []
    for a in dec:
        if a["kind"] == JOINT_MOVE:
            name = a["move_name"]
            if a["target_side"] == 0:
                tgt = "ally%d" % a["target_slot"]
            elif a["target_side"] == 1:
                tgt = "foe%d" % a["target_slot"]
            else:
                tgt = "-"
        elif a["kind"] == JOINT_SWITCH:
            name, tgt = "SW%d" % a["switch_team_idx"], "-"
        else:
            name, tgt = "PASS", "-"
        out.append("%s->%s" % (name, tgt))
    return out


def _safe_check(check, st, dec):
    try:
        ok, detail = check(st, dec)
        return bool(ok), str(detail)
    except Exception as exc:  # report errors as failures
        return False, "ERROR: %r" % (exc,)


def evaluate_scenario(sim, policy, name, category, builder, cfg, seed=0):
    """Evaluate one tactic scenario and return its recall row."""
    st, check = tm._build_state(sim, builder)
    rng_cand = np.random.default_rng(int(seed))
    cands = ss.generate_candidates(policy, sim, st, 0, cfg, rng_cand)
    cand_rows = []
    first_rank = None
    for rank, cand in enumerate(cands, start=1):
        dec = tm._decode(cand["actions"], st, 0)
        ok, detail = _safe_check(check, st, dec)
        if ok and first_rank is None:
            first_rank = rank
        cand_rows.append({
            "rank": rank,
            "pass": ok,
            "detail": detail,
            "actions": _format_actions(dec),
        })
    # Pure policy (search disabled).
    base_acts = None
    try:
        base_acts = policy.choose_actions(
            sim, st, 0, np.random.default_rng(int(seed)), _skip_search=True)
    except TypeError:
        base_acts = policy.choose_actions(
            sim, st, 0, np.random.default_rng(int(seed)))
    base_dec = tm._decode(base_acts, st, 0) if base_acts is not None else []
    if base_acts is not None:
        pure_pass, pure_detail = _safe_check(check, st, base_dec)
    else:
        pure_pass, pure_detail = False, "ERROR: choose_actions returned None"
    # Actual shallow search choice.
    searcher = ss.ShallowSearcher(policy, cfg)
    search_acts = searcher.choose_actions(
        sim, st, 0, np.random.default_rng(int(seed)))
    fallback = search_acts is None
    if fallback:
        search_acts = base_acts
    search_dec = tm._decode(search_acts, st, 0) if search_acts is not None else []
    if search_acts is not None:
        search_pass, search_detail = _safe_check(check, st, search_dec)
    else:
        search_pass, search_detail = False, "ERROR: no search/base action"
    return {
        "name": name,
        "category": category,
        "pure_policy_pass": bool(pure_pass),
        "pure_policy_detail": pure_detail,
        "pure_policy_actions": _format_actions(base_dec),
        "any_candidate_pass": bool(first_rank is not None),
        "first_pass_rank": first_rank,
        "candidate_count": int(len(cands)),
        "search_chosen_pass": bool(search_pass),
        "search_chosen_detail": search_detail,
        "search_chosen_actions": _format_actions(search_dec),
        "search_fallback": bool(fallback),
        "search_harm": bool(pure_pass and not search_pass),
        "search_health": dict(searcher.health),
        "candidates": cand_rows,
    }


def run_recall(sim, policy, cfg, only=None, seed=0, verbose=True):
    cfg = ss.SearchConfig.from_dict(cfg)
    rows = {}
    for name, category, builder in tm.SCENARIOS:
        if only and name not in only:
            continue
        row = evaluate_scenario(sim, policy, name, category, builder, cfg,
                                seed=seed)
        rows[name] = row
        if verbose:
            print("[recall] %-28s [%s]" % (name, category))
            print("    pure=%s any=%s first=%s n=%d search=%s%s" % (
                "PASS" if row["pure_policy_pass"] else "FAIL",
                "PASS" if row["any_candidate_pass"] else "FAIL",
                row["first_pass_rank"], row["candidate_count"],
                "PASS" if row["search_chosen_pass"] else "FAIL",
                " HARM" if row["search_harm"] else ""))
            print("    pure_acts=%s | search_acts=%s" % (
                ", ".join(row["pure_policy_actions"]),
                ", ".join(row["search_chosen_actions"])))
            sys.stdout.flush()
    n = len(rows)
    summary = {
        "n_scenarios": n,
        "pure_policy_pass": sum(1 for r in rows.values()
                                if r["pure_policy_pass"]),
        "any_candidate_pass": sum(1 for r in rows.values()
                                  if r["any_candidate_pass"]),
        "search_chosen_pass": sum(1 for r in rows.values()
                                  if r["search_chosen_pass"]),
        "pure_fail_any_candidate_pass": sum(
            1 for r in rows.values()
            if (not r["pure_policy_pass"]) and r["any_candidate_pass"]),
        "pure_fail_no_candidate_pass": sum(
            1 for r in rows.values()
            if (not r["pure_policy_pass"]) and (not r["any_candidate_pass"])),
        "search_harm": sum(1 for r in rows.values() if r["search_harm"]),
        "candidate_recall_rate": (
            float(sum(1 for r in rows.values() if r["any_candidate_pass"]))
            / float(n) if n else None),
    }
    return {
        "seed": int(seed),
        "config": dict(cfg.__dict__),
        "summary": summary,
        "scenarios": rows,
    }


def main(argv=None, policy=None, sim=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("--onnx", nargs="+", default=None)
    ap.add_argument("--only", nargs="*", default=None)
    ap.add_argument("--ally-damage-penalty", type=float, default=3.0)
    ap.add_argument("--no-tactical", action="store_true",
                    help="disable generic mechanism/tactical scoring")
    ap.add_argument("--search-config", default=None,
                    help="JSON dict or file path overriding SearchConfig")
    ap.add_argument("--seed", type=int, default=0)
    ap.add_argument("--json", default=None)
    args = ap.parse_args(argv)
    cfg = {}
    if args.search_config:
        if os.path.isfile(args.search_config):
            with open(args.search_config, encoding="utf-8") as fp:
                cfg = json.load(fp)
        else:
            cfg = json.loads(args.search_config)
    if policy is None:
        if not args.onnx:
            ap.error("--onnx is required")
        from policy import OnnxPolicy
        policy = OnnxPolicy(
            args.onnx, is_ots=True,
            ally_damage_penalty=args.ally_damage_penalty,
            tactical_scoring=not args.no_tactical,
            shallow_search=False)
    own_sim = sim is None
    if own_sim:
        sim = Sim()
    try:
        report = run_recall(sim, policy, cfg, only=args.only,
                            seed=args.seed)
    finally:
        if own_sim:
            sim.shutdown()
    print("\n=== Recall summary ===")
    for k, v in report["summary"].items():
        print("  %-32s %s" % (k, v))
    out = json.dumps(report, indent=2, ensure_ascii=False)
    if args.json:
        with open(args.json, "w", encoding="utf-8") as fp:
            fp.write(out)
        print("[recall] wrote", args.json)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
