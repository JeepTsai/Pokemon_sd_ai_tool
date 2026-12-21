#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""build_awr_dataset.py — 合併人類 BC 資料與自我對戰勝方資料（Stage 3.1）。

輸出與 `bc_npz_v1` 相容（可被 BcDataset 讀取）；自對戰檔缺少的欄位
（foe_prior/foe_move_label）以 0 補齊，並以 `aux_mask` 標記 aux loss 只套
在人類資料（aux_mask=1），自對戰列為 0（忽略 aux loss）。

用法：
  python training/selfplay/build_awr_dataset.py \
      --human data/datasets/bc_v1_mixed_aux.npz \
      --selfplay data/datasets/selfplay_ots_v30.npz \
      --selfplay data/datasets/selfplay_cts_v30.npz \
      --win-only 1 --selfplay-repeat 1 \
      --out data/datasets/awr_v1.npz
"""
from __future__ import annotations

import argparse
import json
import os
import sys

import numpy as np


def _load_npz(path):
    d = np.load(path, allow_pickle=False)
    return {k: d[k] for k in d.files}


def main(argv=None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--human", required=True)
    ap.add_argument("--selfplay", nargs="*", default=[])
    ap.add_argument("--win-only", type=int, default=1)
    ap.add_argument("--selfplay-repeat", type=int, default=1)
    ap.add_argument("--human-repeat", type=int, default=1)
    ap.add_argument("--out", required=True)
    args = ap.parse_args(argv)
    human = _load_npz(args.human)
    n_h = int(human["ids"].shape[0])
    fields = [
        "ids", "floats", "move_damage", "foe_prior", "foe_move_label",
        "aux_mask", "action_kind", "action_move_slot",
        "action_switch_idx", "action_target_side", "action_target_slot",
        "action_mega", "action_tera", "legal_move_mask",
        "legal_switch_mask", "legal_mega_mask", "legal_tera_mask",
        "win", "replay_idx", "perspective", "turn", "is_ots",
    ]
    # prepare human pieces
    parts = {k: [] for k in fields}
    rep_ids = []
    rep_turns = []
    h_rep_offset = 0
    h_ids = [str(x) for x in human["replay_ids"]]
    h_ri = human["replay_idx"].astype(np.int64)
    for rep in range(max(1, args.human_repeat)):
        for k in fields:
            if k == "aux_mask":
                arr = np.ones((n_h,), dtype=np.uint8)
            elif k in human:
                arr = np.asarray(human[k])
            else:
                arr = None
            if arr is None:
                continue
            parts[k].append(arr)
        # repeat same replay_ids/replay_turns with offset
        rids = [f"h{rep}:{x}" for x in h_ids]
        rep_ids.extend(rids)
        rep_turns.extend([int(x) for x in human["replay_turns"]])
        # replay_idx offset for this block
        if rep == max(1, args.human_repeat) - 1:
            # handled below by concatenating blocks with offsets
            pass
    # compute offsets properly: rebuild human blocks per repeat manually
    parts = {k: [] for k in fields}
    rep_ids = []
    rep_turns = []
    next_rep = 0
    for rep in range(max(1, args.human_repeat)):
        for k in fields:
            if k == "aux_mask":
                arr = np.ones((n_h,), dtype=np.uint8)
            elif k in human:
                arr = np.asarray(human[k])
            else:
                continue
            if k == "replay_idx":
                arr = arr.astype(np.int64) + next_rep
            parts[k].append(arr)
        rep_ids.extend([f"h{rep}:{x}" for x in h_ids])
        rep_turns.extend([int(x) for x in human["replay_turns"]])
        next_rep += len(h_ids)
    h_nrep = next_rep
    selfplay_stats = []
    for spi, spath in enumerate(args.selfplay):
        sp = _load_npz(spath)
        ns = int(sp["ids"].shape[0])
        if args.win_only:
            sel = np.where(sp["win"].astype(np.int64) == 1)[0]
        else:
            sel = np.arange(ns)
        if len(sel) == 0:
            continue
        ns_sel = len(sel)
        sp_ids = [f"s{spi}:{x}" for x in sp["replay_ids"]]
        sp_ri_base = sp["replay_idx"].astype(np.int64)
        n_sp_rep = len(sp_ids)
        for rep in range(max(1, args.selfplay_repeat)):
            for k in fields:
                if k == "foe_prior":
                    arr = np.zeros((ns_sel, 2, 28), dtype=np.float32)
                elif k == "foe_move_label":
                    arr = np.zeros((ns_sel, 2, 128), dtype=np.uint8)
                elif k == "aux_mask":
                    arr = np.zeros((ns_sel,), dtype=np.uint8)
                elif k == "replay_idx":
                    arr = sp_ri_base[sel] + next_rep
                elif k in sp:
                    arr = np.asarray(sp[k])[sel]
                else:
                    continue
                parts[k].append(arr)
            rep_ids.extend([f"{x}#r{rep}" if rep else x for x in sp_ids])
            rep_turns.extend([int(x) for x in sp["replay_turns"]])
            next_rep += n_sp_rep
        selfplay_stats.append({
            "path": os.path.basename(spath), "rows_total": ns,
            "rows_selected": ns_sel,
            "win_rate_rows": float(ns_sel / max(1, ns))})
    if not parts["ids"]:
        raise SystemExit("合併後無資料")
    out = {}
    for k in fields:
        if not parts[k]:
            continue
        out[k] = np.concatenate(parts[k], axis=0)
    out["replay_ids"] = np.array(rep_ids, dtype=str)
    out["replay_turns"] = np.array(rep_turns, dtype=np.int32)
    # human rows aux_mask=1 already; if human lacked foe_move_label, aux_mask still present
    meta = {
        "format": "bc_npz_v1",
        "obs_schema_version": 1,
        "source": "awr_merge_v1",
        "human": os.path.basename(args.human),
        "human_rows": int(n_h),
        "selfplay": selfplay_stats,
        "win_only": bool(args.win_only),
        "selfplay_repeat": int(args.selfplay_repeat),
        "human_repeat": int(args.human_repeat),
        "approximations": [
            "self-play rows are winning-policy trajectories (filtered BC/AWR)",
            "aux_mask=0 on self-play rows (aux move labels unavailable)",
            "replay_idx assigned per source; use --val-frac 0 if self-play "
            "rows should not enter validation",
        ],
    }
    out["meta_json"] = np.array(json.dumps(meta, ensure_ascii=False,
                                           sort_keys=True))
    os.makedirs(os.path.dirname(os.path.abspath(args.out)), exist_ok=True)
    np.savez_compressed(args.out, **out)
    n = out["ids"].shape[0]
    print(f"[awr_merge] total={n} human={n_h}*{args.human_repeat} "
          f"selfplay_sel={sum(s['rows_selected'] for s in selfplay_stats)}"
          f"*{args.selfplay_repeat} out={args.out}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
