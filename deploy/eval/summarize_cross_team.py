#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""summarize_cross_team.py -- pooled Wilson CI summary for eval_cross_team JSONs.

Usage:
    python deploy/eval/summarize_cross_team.py manifest_4242.json manifest_9001.json
Prints per-manifest and pooled overall / per-mode / per-archetype winrate with
Wilson 95% CI, plus summed decision audit counters.
"""
from __future__ import annotations

import json
import math
import os
import sys


def wilson(w: int, l: int, d: int = 0):
    n = w + l + d
    if n <= 0:
        return {"n": 0, "wr": float("nan"), "ci95": [float("nan")] * 2,
                "w": 0, "l": 0, "d": 0}
    wr = (w + 0.5 * d) / n
    z = 1.96
    den = 1.0 + z * z / n
    center = (wr + z * z / (2.0 * n)) / den
    half = z * math.sqrt(max(0.0, wr * (1.0 - wr)) / n) / den
    return {"n": n, "wr": wr, "ci95": [max(0.0, center - half),
                                       min(1.0, center + half)],
            "w": w, "l": l, "d": d}


PARAM_KEYS = ("candidate", "baseline", "teams", "opponents", "seeds",
              "modes", "bring4", "cand_preview", "base_preview", "tactical")


def validate_manifests(named_data):
    base_sig = None
    base_name = None
    for name, d in named_data:
        p = d.get("params", {})
        sig = tuple(p.get(k) for k in PARAM_KEYS)
        if base_sig is None:
            base_sig, base_name = sig, name
        elif sig != base_sig:
            raise ValueError(
                "incompatible manifest params: %s vs %s "
                "(candidate/baseline/modes/bring4/previews must match)"
                % (base_name, name))


def _fmt(tag, s):
    return ("%-14s W-L-D=%d-%d-%d n=%d wr=%.4f CI %.4f..%.4f" % (
        tag, s["w"], s["l"], s["d"], s["n"], s["wr"],
        s["ci95"][0], s["ci95"][1]))


def main(paths):
    if not paths:
        raise SystemExit("usage: summarize_cross_team.py <json> [...]")
    named = []
    for p in paths:
        with open(p, encoding="utf-8") as f:
            named.append((p, json.load(f)))
    validate_manifests(named)
    pooled = {"all": [0, 0, 0], "ots": [0, 0, 0], "cts": [0, 0, 0]}
    arches = {}
    audits = {}
    for p, d in named:
        o = d["overall"]
        for i in range(3):
            pooled["all"][i] += int(o[i])
        print("manifest", os.path.basename(p), _fmt("overall", wilson(*o)))
        for m in ("ots", "cts"):
            if m in d.get("by_mode", {}):
                bm = d["by_mode"][m]
                w, l, dr = int(bm["w"]), int(bm["l"]), int(bm["d"])
                pooled[m][0] += w
                pooled[m][1] += l
                pooled[m][2] += dr
                print(" ", _fmt("mode=" + m, wilson(w, l, dr)))
        for g in d.get("games", []):
            r = g["res"]
            idx = 0 if r == 1.0 else (1 if r == 0.0 else 2)
            arches.setdefault(g["arch_i"], {"ots": [0, 0, 0],
                                             "cts": [0, 0, 0]})
            arches[g["arch_i"]][g["mode"]][idx] += 1
        for k, v in d.get("audit", {}).items():
            audits[k] = audits.get(k, 0) + int(v)
    print("=== pooled ===")
    for k in ("all", "ots", "cts"):
        if k == "all" or pooled[k] != [0, 0, 0]:
            print(_fmt(k, wilson(*pooled[k])))
    for a in sorted(arches):
        parts = []
        for m in ("ots", "cts"):
            v = arches[a][m]
            if sum(v):
                parts.append(_fmt(m, wilson(*v)))
        print("%-12s %s" % (a, " | ".join(parts)))
    print("pooled_audit", json.dumps(audits, sort_keys=True))


if __name__ == "__main__":
    main(sys.argv[1:])
