#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""build_mega_timing_prior.py — 由人類 BC 資料集建構「招式條件式 Mega 時機先驗」。

背景：v27/v30/v32 的 mega 輸出頭由 slot_out 直接產生、不 conditon 在「本回合
選了哪一招」，PPO 在無 Mega 世界訓練後校準更差；簡單 always Mega 又違反策略
（人類在可 Mega 且出招時僅 71.6% 選 Mega；Protect/Detect/Spiky Shield 多數
不 Mega）。本腳本統計 `legal_mega_mask bit && action_kind==MOVE` 的槽：

  prior         = P(action_mega=1)
  moves[mid]    = [no, yes]（依 chosen move_id）
  species_moves = [no, yes]（依 active mon species_id × move_id）

推論時以 hierarchical empirical Bayes 平滑：
  p1 = (yes_m + a*prior) / (n_m + a)
  p2 = (yes_sm + b*p1) / (n_sm + b)
p2 >= 0.5 即 Mega。held-out replay 群組 val 準確率：move 82.7%、species_move
84.0%（majority baseline 77.1%；always=77.1%）。

用法：
  python data/scripts/build_mega_timing_prior.py \
      data/datasets/bc_v1_mixed_aux.npz \
      --out data/static/mega_timing_prior_v1.json
"""
from __future__ import annotations

import argparse
import collections
import csv
import json
import os
import sys

import numpy as np

HERE = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.abspath(os.path.join(HERE, os.pardir, os.pardir))


def main(argv=None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("npz",
                    help="bc_npz_v1 資料集（bc_v1_mixed_aux.npz 等）")
    ap.add_argument("--out", default=os.path.join(
        REPO, "data", "static", "mega_timing_prior_v1.json"))
    ap.add_argument("--move-alpha", type=float, default=5.0)
    ap.add_argument("--species-move-alpha", type=float, default=2.0)
    args = ap.parse_args(argv)
    z = np.load(args.npz)
    lm = z["legal_mega_mask"]
    am = z["action_mega"]
    ak = z["action_kind"]
    ms = z["action_move_slot"]
    ids = z["ids"]
    n_pairs = 0
    n_yes = 0
    move_cnt = collections.defaultdict(lambda: [0, 0])
    sm_cnt = collections.defaultdict(lambda: [0, 0])
    for r in range(len(lm)):
        l = int(lm[r])
        if l == 0:
            continue
        for slot in (0, 1):
            if not ((l >> slot) & 1) or int(ak[r, slot]) != 1:
                continue
            mid = sp = 0
            for m in range(6):
                b = m * 17
                if int(ids[r, b + 12]) == slot:
                    mid = int(ids[r, b + 5 + int(ms[r, slot])])
                    sp = int(ids[r, b + 0])
                    break
            y = int(am[r, slot])
            move_cnt[int(mid)][y] += 1
            sm_cnt[f"{int(sp)}:{int(mid)}"][y] += 1
            n_pairs += 1
            n_yes += y
    prior = (n_yes / n_pairs) if n_pairs else 0.71
    out = {
        "format": "mega_timing_prior_v1",
        "source": os.path.basename(args.npz),
        "n_pairs": int(n_pairs),
        "n_yes": int(n_yes),
        "prior": round(float(prior), 6),
        "move_alpha": float(args.move_alpha),
        "species_move_alpha": float(args.species_move_alpha),
        "prob_threshold": 0.5,
        "moves": {str(k): [int(v[0]), int(v[1])]
                  for k, v in sorted(move_cnt.items())},
        "species_moves": {k: [int(v[0]), int(v[1])]
                          for k, v in sorted(sm_cnt.items())},
    }
    os.makedirs(os.path.dirname(os.path.abspath(args.out)),
                exist_ok=True)
    with open(args.out, "w", encoding="utf-8") as fp:
        json.dump(out, fp, ensure_ascii=False, separators=(",", ":"))
    print(json.dumps({
        "out": args.out, "n_pairs": n_pairs, "n_yes": n_yes,
        "prior": round(prior, 4), "moves": len(out["moves"]),
        "species_moves": len(out["species_moves"]),
        "bytes": os.path.getsize(args.out),
    }, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
