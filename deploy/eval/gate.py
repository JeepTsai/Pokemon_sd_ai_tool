#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""gate.py — Phase 3 promotion gate 一鍵評估。

依序執行：
  1) OTS meta 池： candidate (A) vs reference (B)
  2) CTS meta 池： candidate (A) vs reference (B)
  3) CTS tech 池： candidate (A) vs reference (B)

預設門檻（可用參數覆寫）：
  OTS meta ≥ 0.52、CTS meta ≥ 0.52、CTS tech ≥ 0.47
  （AWR1 通過時 tech=48.0%；未達門檻即不替換現有 checkpoint）

用法：
  python deploy/eval/gate.py --cand ppo1_i8.onnx --ref ref_v31.onnx \
      --matchups 50 --tech-matchups 10
"""
from __future__ import annotations

import argparse
import json
import os
import subprocess
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.abspath(os.path.join(HERE, os.pardir, os.pardir))
THIS = os.path.abspath(__file__)
EVAL_META = os.path.join(HERE, "eval_meta.py")
EVAL_TECH = os.path.join(HERE, "eval_cts_tech.py")


def _run(cmd):
    print("[gate] $", " ".join(cmd), flush=True)
    p = subprocess.run([sys.executable] + cmd,
                       cwd=REPO, capture_output=True, text=True,
                       encoding="utf-8", errors="replace")
    if p.returncode != 0:
        print(p.stdout)
        print(p.stderr, file=sys.stderr)
        raise SystemExit(f"[gate] command failed rc={p.returncode}")
    lines = [ln.strip() for ln in p.stdout.splitlines() if ln.strip()]
    last_json = None
    for ln in reversed(lines):
        if ln.startswith("{") and ln.endswith("}"):
            try:
                last_json = json.loads(ln)
                break
            except json.JSONDecodeError:
                continue
    if last_json is None:
        print(p.stdout)
        raise SystemExit("[gate] no JSON summary in output")
    return last_json


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description="Phase 3 promotion gate")
    ap.add_argument("--cand", required=True, help="candidate ONNX (A)")
    ap.add_argument("--ref", required=True, help="reference ONNX (B)")
    ap.add_argument("--matchups", type=int, default=50,
                    help="meta 池每模式 matchups（每場 4 局）")
    ap.add_argument("--tech-matchups", type=int, default=10,
                    help="CTS tech 每 scenario 對手隊數（每隊 2 局）")
    ap.add_argument("--seed", type=int, default=777)
    ap.add_argument("--tech-seed", type=int, default=901)
    ap.add_argument("--min-ots", type=float, default=0.52)
    ap.add_argument("--min-cts", type=float, default=0.52)
    ap.add_argument("--min-tech", type=float, default=0.47)
    ap.add_argument("--a-mega-mode", default="off",
                    choices=("off", "always", "head", "prior", "action"))
    ap.add_argument("--b-mega-mode", default="off",
                    choices=("off", "always", "head", "prior", "action"))
    ap.add_argument("--a-mega-threshold", type=float, default=-2.0)
    ap.add_argument("--b-mega-threshold", type=float, default=-2.0)
    ap.add_argument("--stat-points", default="infer",
                    choices=("zero", "infer"),
                    help="Champions Stat Points 評估（預設 infer＝實戰近似）")
    ap.add_argument("--out", default=None, help="輸出 JSON 路徑")
    args = ap.parse_args(argv)

    common_t = [
        "--a-target-mode", "obs_blend", "--a-damage-weight", "1.0",
        "--b-target-mode", "obs_blend", "--b-damage-weight", "1.0",
        "--a-mega-mode", args.a_mega_mode,
        "--b-mega-mode", args.b_mega_mode,
        "--a-mega-threshold", str(args.a_mega_threshold),
        "--b-mega-threshold", str(args.b_mega_threshold),
        "--stat-points", args.stat_points,
    ]
    ots = _run([EVAL_META, "--a", args.cand, "--b", args.ref,
                "--matchups", str(args.matchups), "--ots", "1",
                "--seed", str(args.seed)] + common_t)
    cts = _run([EVAL_META, "--a", args.cand, "--b", args.ref,
                "--matchups", str(args.matchups), "--ots", "0",
                "--seed", str(args.seed)] + common_t)
    tech = _run([EVAL_TECH, "--a", args.cand, "--b", args.ref,
                 "--matchups", str(args.tech_matchups),
                 "--seed", str(args.tech_seed),
                 "--a-mega-mode", args.a_mega_mode,
                 "--b-mega-mode", args.b_mega_mode,
                 "--a-mega-threshold", str(args.a_mega_threshold),
                 "--b-mega-threshold", str(args.b_mega_threshold),
                 "--stat-points", args.stat_points])

    res = {
        "cand": args.cand,
        "ref": args.ref,
        "ots_meta": ots["a_win_rate"],
        "cts_meta": cts["a_win_rate"],
        "cts_tech": tech["a_win_rate"],
        "details": {"ots": ots, "cts": cts, "tech": tech},
        "thresholds": {"ots": args.min_ots, "cts": args.min_cts,
                       "tech": args.min_tech},
    }
    res["pass_ots"] = res["ots_meta"] >= args.min_ots
    res["pass_cts"] = res["cts_meta"] >= args.min_cts
    res["pass_tech"] = res["cts_tech"] >= args.min_tech
    res["pass_all"] = bool(res["pass_ots"] and res["pass_cts"]
                           and res["pass_tech"])
    print(f"[gate] OTS meta  : {res['ots_meta']:.3f} "
          f"({ots['a_wins']}-{ots['b_wins']}-{ots['draws']})"
          f" -> {'PASS' if res['pass_ots'] else 'FAIL'}")
    print(f"[gate] CTS meta  : {res['cts_meta']:.3f} "
          f"({cts['a_wins']}-{cts['b_wins']}-{cts['draws']})"
          f" -> {'PASS' if res['pass_cts'] else 'FAIL'}")
    tech_b = int(tech.get("b_wins",
                          tech["games"] - tech["a_wins"] - tech.get("draws", 0)))
    print(f"[gate] CTS tech  : {res['cts_tech']:.3f} "
          f"({tech['a_wins']}-{tech_b}-{tech.get('draws', 0)})"
          f" -> {'PASS' if res['pass_tech'] else 'FAIL'}")
    print(f"[gate] ALL       : "
          f"{'PASS' if res['pass_all'] else 'FAIL'}")
    if args.out:
        with open(args.out, "w", encoding="utf-8") as fp:
            json.dump(res, fp, ensure_ascii=False, indent=2)
        print(f"[gate] wrote {args.out}")
    return 0 if res["pass_all"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
