#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""diag_search_value.py -- 1-ply value-head calibration / ranking diagnostic.

Plan 008 §1.2 prerequisite: before trusting shallow search, measure whether
the ONNX value head predicts *post-step* outcomes better than chance and
whether its candidate ranking agrees with rollout-estimated win rates.

Inference-only onCPU, no training.  Collects OTS self-play states on the meta
team pool, evaluates top-k joint candidates from `shallow_search`, and compares
value-head payoffs with policy-continuation C-sim rollouts.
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
for _p in (HERE, REPO, os.path.join(REPO, "deploy", "inference"),
           os.path.join(REPO, "deploy", "eval"),
           os.path.join(REPO, "data", "scripts")):
    if _p not in sys.path:
        sys.path.insert(0, _p)

import eval_cross_team as ect  # noqa: E402
import eval_meta as em  # noqa: E402
from bindings import JointChoice, Sim  # noqa: E402
from bindings.sim import BattleState  # noqa: E402
from policy import OnnxPolicy  # noqa: E402
import team as team_lib  # noqa: E402
import shallow_search as ss  # noqa: E402


def _clone(st):
    return BattleState.from_buffer_copy(bytes(st))


def _fork_rng(st2, r):
    if r > 0:
        base = int(st2.rng.raw[0]) & ss.MASK64
        delta = ((0x9E3779B97F4A7C15 * (r + 1)) & ss.MASK64)
        mixed = base ^ delta
        if mixed == 0:
            mixed = 0x9E3779B97F4A7C15
        st2.rng.raw[0] = mixed


def _win_from_winner(winner, side):
    if int(winner) == int(side):
        return 1.0
    if int(winner) == int(1 - side):
        return 0.0
    return 0.5


def bootstrap_ci(values, n_boot=2000, seed=0, alpha=0.05):
    """State-level bootstrap 95% CI for the mean of `values`."""
    arr = np.asarray([float(v) for v in values if v is not None],
                     dtype=np.float64)
    if arr.size == 0:
        return None
    rng = np.random.default_rng(int(seed))
    idx = rng.integers(0, arr.size, size=(int(n_boot), arr.size))
    means = arr[idx].mean(axis=1)
    lo, hi = np.percentile(means, [100.0 * alpha / 2.0,
                                   100.0 * (1.0 - alpha / 2.0)])
    return {
        "point": float(arr.mean()),
        "lo": float(lo),
        "hi": float(hi),
        "n": int(arr.size),
        "boot": int(n_boot),
    }


def rollout_estimate(sim, base_st, side, own_acts, opp_acts, policy,
                     n_rollouts, max_turns, seed_base):
    vals = []
    rng = np.random.RandomState(seed_base)
    for r in range(n_rollouts):
        st = _clone(base_st)
        _fork_rng(st, r)
        ch = JointChoice()
        policy._choice_actions_into(
            ch, {side: own_acts, 1 - side: opp_acts})
        rc = sim.step(st, ch)
        if rc != 0:
            continue
        if int(st.game_over) != 0:
            vals.append(_win_from_winner(st.winner, side))
            continue
        em.handle_replacements(sim, st, rng)
        for _ in range(max_turns):
            if int(st.game_over) != 0:
                break
            acts = {
                side: policy.choose_actions(sim, st, side, rng,
                                            _skip_search=True),
                1 - side: policy.choose_actions(sim, st, 1 - side, rng,
                                                _skip_search=True),
            }
            ch = JointChoice()
            em.fill_choice(ch, acts)
            rc = sim.step(st, ch)
            if rc != 0:
                rc = sim.step(st, sim.default_choice(0))
                if rc != 0:
                    break
            if int(st.game_over) == 0:
                em.handle_replacements(sim, st, rng)
        if int(st.game_over) == 0:
            continue
        vals.append(_win_from_winner(st.winner, side))
    if not vals:
        return None
    return float(np.mean(vals))


def _rankdata(a):
    a = np.asarray(a, dtype=np.float64)
    order = np.argsort(a, kind="mergesort")
    ranks = np.empty(len(a), dtype=np.float64)
    i = 0
    while i < len(a):
        j = i
        while j + 1 < len(a) and a[order[j + 1]] == a[order[i]]:
            j += 1
        ranks[order[i:j + 1]] = 0.5 * (i + j) + 1.0
        i = j + 1
    return ranks


def spearman(a, b):
    if len(a) < 2:
        return None
    ra, rb = _rankdata(a), _rankdata(b)
    if np.std(ra) == 0 or np.std(rb) == 0:
        return None
    return float(np.corrcoef(ra, rb)[0, 1])


def pearson(a, b):
    if len(a) < 2:
        return None
    if np.std(a) == 0 or np.std(b) == 0:
        return None
    return float(np.corrcoef(a, b)[0, 1])


def _collect_states(sim, policy, n_teams, max_states, seed, stats=None):
    if stats is None:
        stats = {}
    pool_path = os.path.join(REPO, "data", "static", "meta_teams_ots.json")
    with open(pool_path, encoding="utf-8") as fp:
        pool = json.load(fp)["teams"]
    uniq, seen = [], set()
    for t in pool:
        sig = em._team_sig(t)
        if sig in seen:
            continue
        seen.add(sig)
        uniq.append(t)
    rng_np = np.random.default_rng(seed)
    order = rng_np.permutation(len(uniq))[:n_teams].tolist()
    picked = [uniq[i] for i in order]
    try:
        import replay_to_sim as r2s
        tables = r2s.StaticTables()
        picked = [em.apply_stat_points(t, tables, infer=True) for t in picked]
    except Exception:
        pass
    names = team_lib.StaticNames()
    rng_preview = np.random.default_rng(seed + 12345)
    rng_game = np.random.default_rng(seed + 7)
    states = []
    # Ordered pairings across the selected teams (bring4 heuristic preview,
    # live format) until max_states is reached.  The earlier single-opponent
    # cycle (j = i+1) could yield at most 3*n_teams states.
    for i in range(n_teams):
        if len(states) >= max_states:
            break
        for off in range(1, n_teams):
            j = (i + off) % n_teams
            if j == i:
                continue
            ci, bi = picked[i], picked[j]
            try:
                oc = ect._preview_order(ci, bi, "heur", names,
                                        rng_preview, True)
                ob = ect._preview_order(bi, ci, "heur", names,
                                        rng_preview, True)
                cfg0 = ect._bring4_cfg(ci, oc)
                cfg1 = ect._bring4_cfg(bi, ob)
            except Exception:
                cfg0, cfg1 = em.team_to_cfgs(ci), em.team_to_cfgs(bi)
            game_seed = int((seed * 1000003 + i * 1009 + j * 37)
                            & 0xFFFFFFFF)
            st = sim.reset(cfg0, cfg1, (0, 1, 0, 1), seed=game_seed)
            for turn in range(1, 13):
                if int(st.game_over) != 0 or len(states) >= max_states:
                    break
                if turn in (1, 3, 5):
                    reason = ss.unsupported_reason(policy, st)
                    if reason is None:
                        states.append(_clone(st))
                    else:
                        stats["skipped_unsupported"] = (
                            int(stats.get("skipped_unsupported", 0)) + 1)
                acts = {
                    0: policy.choose_actions(sim, st, 0, rng_game,
                                             _skip_search=True),
                    1: policy.choose_actions(sim, st, 1, rng_game,
                                             _skip_search=True),
                }
                ch = JointChoice()
                em.fill_choice(ch, acts)
                rc = sim.step(st, ch)
                if rc != 0:
                    rc = sim.step(st, sim.default_choice(0))
                    if rc != 0:
                        break
                if int(st.game_over) == 0:
                    em.handle_replacements(sim, st, rng_game)
            if len(states) >= max_states:
                break
    return states


def analyze_state(sim, st, policy, cfg, n_rollouts, max_turns, seed,
                  paired_seeds=True):
    side = 0
    rng = np.random.RandomState(seed)
    own = ss.generate_candidates(policy, sim, st, side, cfg, rng)
    opp = ss.generate_candidates(
        policy, sim, st, 1 - side, cfg, rng,
        top_k=cfg.opp_top_k_per_slot, max_joint=cfg.opp_max_joint_candidates)
    if not own or not opp:
        return None
    base_acts = policy.choose_actions(sim, st, side, rng, _skip_search=True)
    opp_acts = opp[0]["actions"]
    # Two-sided symmetry check on the pre-step state: P(side0 wins) and
    # P(side1 wins) should sum to ~1 if the value head is side-symmetric.
    value_side0 = ss._value_prob(policy, sim, st, side)
    value_side1 = ss._value_prob(policy, sim, st, 1 - side)
    searcher = ss.ShallowSearcher(policy, cfg)
    rows = []
    for ci, oc in enumerate(own):
        v, _ = searcher._pair_value(sim, st, side, oc["actions"], opp_acts)
        if v is None:
            continue
        # Paired seeds: every candidate (and base) uses the same rollout seed
        # base, so common random numbers reduce reference-value noise.
        roll_seed = (seed if paired_seeds else seed + ci * 101)
        r_est = rollout_estimate(sim, st, side, oc["actions"], opp_acts,
                                 policy, n_rollouts, max_turns,
                                 roll_seed)
        if r_est is None:
            continue
        agree = ss._action_agreement(oc["actions"], base_acts)
        rows.append({
            "idx": ci, "pred": float(v), "rollout": float(r_est),
            "agreement": float(agree),
            "score": float(v + cfg.prior_weight * agree),
        })
    base_roll = rollout_estimate(
        sim, st, side, base_acts, opp_acts, policy, n_rollouts, max_turns,
        seed if paired_seeds else seed + 9999)
    if not rows or base_roll is None:
        return None
    # value ranking
    by_val = sorted(rows, key=lambda r: (-r["pred"], r["idx"]))
    by_roll = sorted(rows, key=lambda r: (-r["rollout"], r["idx"]))
    best_roll = by_roll[0]["rollout"]
    val_top = by_val[0]
    default_cfg = cfg
    chosen = max(rows, key=lambda r: (r["score"], -r["idx"]))
    sp = spearman([r["pred"] for r in rows], [r["rollout"] for r in rows])
    return {
        "n_candidates": len(rows),
        "rows": rows,
        "base_rollout": float(base_roll),
        "value_top_rollout": float(val_top["rollout"]),
        "search_chosen_rollout": float(chosen["rollout"]),
        "best_rollout": float(best_roll),
        "value_top1_agrees": bool(
            val_top["idx"] == by_roll[0]["idx"]),
        "search_changed": bool(abs(chosen["agreement"] - 1.0) > 1e-9),
        "spearman": sp,
        "default_prior_weight": default_cfg.prior_weight,
        "value_side0": float(value_side0),
        "value_side1": float(value_side1),
        "two_sided_sum": float(value_side0 + value_side1),
        "search_health": dict(searcher.health),
    }


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("--onnx", required=True)
    ap.add_argument("--teams", type=int, default=8)
    ap.add_argument("--max-states", type=int, default=24)
    ap.add_argument("--rollouts", type=int, default=4)
    ap.add_argument("--roll-branches", type=int, default=4)
    ap.add_argument("--max-turns", type=int, default=30)
    ap.add_argument("--seed", type=int, default=4242)
    ap.add_argument("--paired-seeds", action=argparse.BooleanOptionalAction,
                    default=True,
                    help="share rollout RNG seeds across candidates (default)")
    ap.add_argument("--search-config", default=None)
    ap.add_argument("--out", default=None)
    args = ap.parse_args(argv)
    sc = {}
    if args.search_config:
        if os.path.isfile(args.search_config):
            sc = json.load(open(args.search_config, encoding="utf-8"))
        else:
            sc = json.loads(args.search_config)
    sc.setdefault("top_k_per_slot", 3)
    sc.setdefault("max_joint_candidates", 3)
    sc.setdefault("opp_top_k_per_slot", 1)
    sc.setdefault("opp_max_joint_candidates", 1)
    sc["roll_branches"] = int(args.roll_branches)
    cfg = ss.SearchConfig.from_dict(sc)
    policy = OnnxPolicy([args.onnx], is_ots=True, shallow_search=False)
    t0 = time.time()
    health_totals = {
        "fallback_unsupported": 0, "exact_roll_pairs": 0,
        "fallback_roll_pairs": 0, "exact_roll_steps": 0,
        "fallback_roll_steps": 0, "fallback_error": 0,
        "fallback_timeout": 0,
    }
    collection_stats = {}
    with Sim() as sim:
        states = _collect_states(sim, policy, args.teams, args.max_states,
                                 args.seed, stats=collection_stats)
        health_totals["fallback_unsupported"] += int(
            collection_stats.get("skipped_unsupported", 0))
        results = []
        for si, st in enumerate(states):
            res = analyze_state(
                sim, st, policy, cfg, args.rollouts, args.max_turns,
                args.seed + si * 31, paired_seeds=bool(args.paired_seeds))
            if res is not None:
                sh = res.pop("search_health", {}) or {}
                for key in ("fallback_unsupported", "exact_roll_pairs",
                            "fallback_roll_pairs", "exact_roll_steps",
                            "fallback_roll_steps", "fallback_error",
                            "fallback_timeout"):
                    health_totals[key] = (health_totals.get(key, 0)
                                          + int(sh.get(key, 0)))
                results.append(res)
        sim.shutdown()
    pairs = [(r["pred"], r["rollout"])
             for s in results for r in s["rows"]]
    pred = np.array([p for p, _ in pairs], dtype=np.float64)
    roll = np.array([r for _, r in pairs], dtype=np.float64)
    mse = float(np.mean((pred - roll) ** 2)) if len(pred) else None
    bias = float(np.mean(pred - roll)) if len(pred) else None
    # ECE with 5 equal-width bins over predicted probability
    ece = None
    if len(pred):
        ece = 0.0
        for b in range(5):
            lo, hi = 0.2 * b, 0.2 * (b + 1)
            m = (pred >= lo) & (pred <= hi if b == 4 else pred < hi)
            if m.any():
                ece += (m.sum() / len(pred)) * abs(
                    float(np.mean(pred[m])) - float(np.mean(roll[m])))
    vals = [s for s in results if s["spearman"] is not None]
    agree_vals = [1.0 if s["value_top1_agrees"] else 0.0 for s in results]
    spearman_vals = [s["spearman"] for s in vals]
    boot_seed = int(args.seed) * 1000003 + 17
    agreement_ci = bootstrap_ci(agree_vals, n_boot=2000, seed=boot_seed)
    spearman_ci = bootstrap_ci(spearman_vals, n_boot=2000,
                               seed=boot_seed + 1)
    two_sided = [s["two_sided_sum"] for s in results]
    summary = {
        "n_states": len(results),
        "n_pairs": int(len(pred)),
        "pred_mean": float(np.mean(pred)) if len(pred) else None,
        "rollout_mean": float(np.mean(roll)) if len(roll) else None,
        "bias_pred_minus_rollout": bias,
        "brier_mse": mse,
        "ece_5bin": ece,
        "pearson": pearson(pred, roll),
        "value_side0_mean": (
            float(np.mean([s["value_side0"] for s in results]))
            if results else None),
        "value_side1_mean": (
            float(np.mean([s["value_side1"] for s in results]))
            if results else None),
        "two_sided_sum_mean": (
            float(np.mean(two_sided)) if two_sided else None),
        "value_top1_agreement_rate": (
            float(np.mean(agree_vals)) if agree_vals else None),
        "value_top1_agreement_rate_ci95": agreement_ci,
        "mean_spearman": (
            float(np.mean(spearman_vals)) if spearman_vals else None),
        "mean_spearman_ci95": spearman_ci,
        "fallback_unsupported": int(
            health_totals.get("fallback_unsupported", 0)),
        "exact_roll_pairs": int(health_totals.get("exact_roll_pairs", 0)),
        "fallback_roll_pairs": int(
            health_totals.get("fallback_roll_pairs", 0)),
        "exact_roll_steps": int(health_totals.get("exact_roll_steps", 0)),
        "fallback_roll_steps": int(
            health_totals.get("fallback_roll_steps", 0)),
        "fallback_error": int(health_totals.get("fallback_error", 0)),
        "fallback_timeout": int(health_totals.get("fallback_timeout", 0)),
        "search_changed_rate": (
            float(np.mean([s["search_changed"] for s in results]))
            if results else None),
        "base_rollout_mean": (
            float(np.mean([s["base_rollout"] for s in results]))
            if results else None),
        "search_chosen_rollout_mean": (
            float(np.mean([s["search_chosen_rollout"] for s in results]))
            if results else None),
        "best_candidate_rollout_mean": (
            float(np.mean([s["best_rollout"] for s in results]))
            if results else None),
        "value_top_rollout_mean": (
            float(np.mean([s["value_top_rollout"] for s in results]))
            if results else None),
        "mean_regret_value_top_vs_best": (
            float(np.mean([s["best_rollout"] - s["value_top_rollout"]
                           for s in results])) if results else None),
        "mean_regret_base_vs_best": (
            float(np.mean([s["best_rollout"] - s["base_rollout"]
                           for s in results])) if results else None),
        "elapsed_sec": round(time.time() - t0, 2),
        "paired_seeds": bool(args.paired_seeds),
        "config": sc,
        "states": results,
    }
    out = json.dumps(summary, indent=2, ensure_ascii=False)
    if args.out:
        with open(args.out, "w", encoding="utf-8") as fp:
            fp.write(out)
    print(json.dumps({k: v for k, v in summary.items() if k != "states"},
                     indent=2, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
