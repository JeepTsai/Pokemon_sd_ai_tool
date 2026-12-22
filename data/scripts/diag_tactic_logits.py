#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""diag_tactic_logits.py -- per-scenario model logit diagnosis for tactic_matrix.

For every tactic_matrix scenario, dumps raw action logits top-k per slot,
heuristic-adjusted top-k, final chosen action/target, target logits for the
chosen move, value probability, and the scenario check result for each ONNX
model. Useful to separate action-head vs target-head vs heuristic failures.
"""
from __future__ import annotations

import argparse
import heapq
import json
import os
import sys

import numpy as np

HERE = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.abspath(os.path.join(HERE, os.pardir, os.pardir))
for _p in (REPO, os.path.join(REPO, "deploy", "inference"),
           os.path.join(REPO, "deploy", "eval"), HERE):
    if _p not in sys.path:
        sys.path.insert(0, _p)

import tactic_matrix as tm  # noqa: E402
from bindings import Sim  # noqa: E402
from policy import (  # noqa: E402
    OnnxPolicy, action_scores_with_heuristics, legal_classes,
    target_logits_for_move,
)


def _cls_name(c, st, side, slot):
    c = int(c)
    if c < 4:
        ti = int(st.active_slots[side][slot])
        mid = int(st.mons[side][ti].cfg.moves[min(c, 3)]) if ti >= 0 else 0
        return "%s(m%d)" % (tm.MV_NAME.get(mid, str(mid)), c)
    return "SW%d" % (c - 4)


def _top_classes(scores, k=4):
    items = [(int(c), float(s)) for c, s in scores.items()]
    return sorted(items, key=lambda x: -x[1])[:k]


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("--onnx", nargs="+", required=True)
    ap.add_argument("--only", nargs="*", default=None)
    ap.add_argument("--cts", action="store_true")
    ap.add_argument("--ally-damage-penalty", type=float, default=3.0)
    ap.add_argument("--json", default=None)
    ap.add_argument("--md", default=None)
    args = ap.parse_args(argv)
    policies = [(os.path.basename(p), OnnxPolicy(
        p, is_ots=not args.cts, ally_damage_penalty=args.ally_damage_penalty))
        for p in args.onnx]
    sim = Sim()
    results = {}
    for name, category, builder in tm.SCENARIOS:
        if args.only and name not in args.only:
            continue
        row = {"category": category, "models": {}}
        for label, pol in policies:
            # rebuild a fresh scenario state per model to avoid any mutation
            st, check = tm._build_state(sim, builder)
            rng = np.random.default_rng(0)
            acts = pol.choose_actions(sim, st, 0, rng)
            dec = tm._decode(acts, st, 0)
            try:
                ok, detail = check(st, dec)
            except Exception as exc:  # noqa: BLE001
                ok, detail = False, "ERROR: %r" % (exc,)
            (act_logits, tgt_logits, val_logit, ids, floats,
             mega_logits, _tera, _ma) = pol._forward(sim, st, 0)
            mask = sim.legal_actions(st, 0)
            slots = []
            for slot in (0, 1):
                lc = legal_classes(mask, slot)
                ti = int(st.active_slots[0][slot])
                rec = {
                    "slot": slot,
                    "species": tm.SP_NAME.get(
                        int(st.mons[0][ti].cfg.species_id), "?") if ti >= 0 else "-",
                    "legal_classes": [int(c) for c in lc],
                    "raw_top": [],
                    "heur_top": [],
                    "chosen": None,
                }
                if lc and ti >= 0:
                    raw = {int(c): float(act_logits[slot, int(c)]) for c in lc}
                    hs = action_scores_with_heuristics(
                        pol, sim, st, 0, slot, lc, act_logits[slot], ids, floats)
                    rec["raw_top"] = [
                        {"c": c, "name": _cls_name(c, st, 0, slot),
                         "logit": round(v, 4)}
                        for c, v in _top_classes(raw)]
                    rec["heur_top"] = [
                        {"c": c, "name": _cls_name(c, st, 0, slot),
                         "score": round(v, 4),
                         "delta": round(v - raw.get(c, 0.0), 4)}
                        for c, v in _top_classes(hs)]
                    a = dec[slot]
                    chosen = None
                    if a["kind"] == 1:
                        chosen = int(a["move_slot"])
                    elif a["kind"] == 2:
                        chosen = 4 + int(a["switch_team_idx"])
                    rec["chosen"] = {
                        "class": chosen,
                        "name": _cls_name(chosen, st, 0, slot) if chosen is not None else "PASS",
                        "target_side": int(a["target_side"]),
                        "target_slot": int(a["target_slot"]),
                        "kind": int(a["kind"]),
                        "move_name": a.get("move_name"),
                        "mega": int(a.get("mega", 0)),
                    }
                    rec["target_logits_by_move"] = {}
                    for c, _v in _top_classes(raw, 4):
                        if c < 4:
                            tv = target_logits_for_move(tgt_logits, slot, c)
                            rec["target_logits_by_move"][_cls_name(c, st, 0, slot)] = [
                                round(float(x), 4)
                                for x in np.asarray(tv).reshape(-1)[:4]]
                            # simulate policy target choice for top raw move
                            try:
                                ti2 = int(st.active_slots[0][slot])
                                mid2 = int(st.mons[0][ti2].cfg.moves[min(c, 3)])
                                rr = np.random.default_rng(0)
                                ts2, tsl2 = pol._pick_target(
                                    sim, st, 0, slot, c, mid2,
                                    target_logits_for_move(tgt_logits, slot, c),
                                    rr, ids, floats)
                                rec["target_logits_by_move"][
                                    _cls_name(c, st, 0, slot) + ":_pick"] = [
                                        int(ts2), int(tsl2)]
                            except Exception as exc:  # noqa: BLE001
                                pass
                    if a["kind"] == 1:
                        tv = target_logits_for_move(
                            tgt_logits, slot, int(a["move_slot"]))
                        rec["target_logits_for_chosen"] = [
                            round(float(x), 4) for x in np.asarray(tv).reshape(-1)[:4]]
                slots.append(rec)
            row["models"][label] = {
                "pass": bool(ok), "detail": detail,
                "value_logit": round(float(val_logit), 4),
                "value_prob": round(float(1.0 / (1.0 + np.exp(-val_logit))), 4)
                if np.isfinite(val_logit) else None,
                "slots": slots,
                "actions": [
                    "%s->%s" % (
                        a["move_name"] if a["kind"] == 1 else
                        ("SW%d" % a["switch_team_idx"] if a["kind"] == 2 else "PASS"),
                        ("ally%d" % a["target_slot"] if a["target_side"] == 0 else
                         "foe%d" % a["target_slot"]) if a["kind"] == 1
                        and a["target_side"] in (0, 1) else "-")
                    for a in dec],
            }
        results[name] = row
    if args.json:
        os.makedirs(os.path.dirname(os.path.abspath(args.json)), exist_ok=True)
        with open(args.json, "w", encoding="utf-8") as fp:
            json.dump(results, fp, indent=2, ensure_ascii=False)
    labels = [l for l, _ in policies]
    lines = ["# Tactic scenario logits (%s)" % ("CTS" if args.cts else "OTS"), ""]
    for label in labels:
        total = len(results)
        passed = sum(1 for r in results.values()
                     if r["models"][label]["pass"])
        lines.append("- %s: %d/%d" % (label, passed, total))
    lines.append("")
    for name, row in results.items():
        m0 = row["models"][labels[0]]
        if m0["pass"]:
            continue
        lines.append("## %s [%s]" % (name, row["category"]))
        for label in labels:
            m = row["models"][label]
            lines.append("- %s: %s | %s | actions=%s | v=%.3f" % (
                label, "PASS" if m["pass"] else "FAIL", m["detail"],
                ", ".join(m["actions"]), m["value_prob"] or 0.0))
            for s in m["slots"]:
                if not s["raw_top"]:
                    continue
                lines.append("  - slot %d %s raw=%s; heur=%s; chosen=%s; tgt=%s" % (
                    s["slot"], s["species"],
                    [(x["name"], x["logit"]) for x in s["raw_top"][:3]],
                    [(x["name"], x["score"]) for x in s["heur_top"][:3]],
                    s["chosen"]["name"] if s["chosen"] else "-",
                    s.get("target_logits_for_chosen")))
        lines.append("")
    text = "\n".join(lines) + "\n"
    if args.md:
        os.makedirs(os.path.dirname(os.path.abspath(args.md)), exist_ok=True)
        with open(args.md, "w", encoding="utf-8") as fp:
            fp.write(text)
    print(text)
    sim.shutdown()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
