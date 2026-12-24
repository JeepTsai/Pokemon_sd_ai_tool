#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""build_awr_dataset.py — 合併人類 BC 資料與自我對戰資料（Stage 3.1 AWR）。

- 支援 `--win-only` 過濾勝方列、`--selfplay-repeat` 重複倍數。
- `--ref-onnx` + `--adv-temp`：以參考 value head 計算 AWR 優勢加權
  `w = exp((win - p_ref(state)) / temp) * scale`，寫入 `sample_weight`；
  人類樣本權重為 `--human-weight`（預設 1）。
- 自對戰列 `aux_mask=0`（忽略 aux move loss），缺欄（foe_prior/foe_move_label）
  以 0 補齊。輸出相容 `bc_npz_v1`，可被 BcDataset 讀取。

用法：
  python training/selfplay/build_awr_dataset.py \
      --human data/datasets/bc_v1_mixed_aux.npz \
      --selfplay data/datasets/selfplay_ots_v30.npz ... \
      --win-only 1 --ref-onnx ref_v31.onnx --adv-temp 1.0 \
      --out data/datasets/awr_v3.npz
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


def _value_output_index(output_names):
    names = [str(x) for x in output_names]
    if "value" in names:
        return names.index("value")
    if len(names) > 4:
        return 4
    raise ValueError("ONNX model has no value output")


def _compute_weights(sp, sel, ref_onnx, adv_temp, scale, clip):
    if not ref_onnx:
        return np.full((len(sel),), float(scale), dtype=np.float32)
    import onnxruntime as ort
    sess = ort.InferenceSession(ref_onnx, providers=["CPUExecutionProvider"])
    names = {i.name for i in sess.get_inputs()}
    value_idx = _value_output_index([o.name for o in sess.get_outputs()])
    p = np.zeros((len(sel),), dtype=np.float32)
    for s in range(0, len(sel), 256):
        idx = sel[s:s + 256]
        feeds = {
            "ids": np.asarray(sp["ids"])[idx].astype(np.int64),
            "floats": np.asarray(sp["floats"])[idx].astype(np.float32),
            "is_ots": np.asarray(sp["is_ots"])[idx].astype(np.int64),
        }
        if "move_damage" in names:
            md = (np.asarray(sp["move_damage"])[idx].astype(np.float32)
                  if "move_damage" in sp else
                  np.zeros((len(idx), 2, 4, 2, 5), dtype=np.float32))
            feeds["move_damage"] = md
        if "foe_prior" in names:
            fp = (np.asarray(sp["foe_prior"])[idx].astype(np.float32)
                  if "foe_prior" in sp else
                  np.zeros((len(idx), 2, 28), dtype=np.float32))
            feeds["foe_prior"] = fp
        outs = sess.run(None, feeds)
        v = np.asarray(outs[value_idx], dtype=np.float64).reshape(-1)
        p[s:s + len(idx)] = 1.0 / (1.0 + np.exp(-v))
    win = np.asarray(sp["win"])[sel].astype(np.float64)
    adv = win - p
    w = np.exp(np.clip(adv / max(1e-6, adv_temp), -3.0, 3.0)) * scale
    return np.clip(w, 0.05, clip).astype(np.float32)


def main(argv=None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--human", required=True)
    ap.add_argument("--selfplay", nargs="*", default=[])
    ap.add_argument("--win-only", type=int, default=1)
    ap.add_argument("--selfplay-repeat", type=int, default=1)
    ap.add_argument("--human-repeat", type=int, default=1)
    ap.add_argument("--human-weight", type=float, default=1.0)
    ap.add_argument("--selfplay-weight-scale", type=float, default=1.0)
    ap.add_argument("--ref-onnx", default=None,
                    help="參考 value head ONNX（提供則計算 AWR 優勢權重）")
    ap.add_argument("--adv-temp", type=float, default=1.0)
    ap.add_argument("--weight-clip", type=float, default=2.5)
    ap.add_argument("--selfplay-win-mode", default="keep",
                    choices=("keep", "mask"),
                    help="mask=self-play rows win=-1（value loss 只用人類資料）")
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
        "sample_weight",
    ]
    parts = {k: [] for k in fields}
    rep_ids = []
    rep_turns = []
    next_rep = 0
    h_ids = [str(x) for x in human["replay_ids"]]
    for rep in range(max(1, args.human_repeat)):
        for k in fields:
            if k == "aux_mask":
                arr = np.ones((n_h,), dtype=np.uint8)
            elif k == "sample_weight":
                arr = np.full((n_h,), args.human_weight, dtype=np.float32)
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
        sp_w = _compute_weights(sp, sel, args.ref_onnx, args.adv_temp,
                               args.selfplay_weight_scale,
                               args.weight_clip)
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
                elif k == "sample_weight":
                    arr = sp_w
                elif k == "replay_idx":
                    arr = sp_ri_base[sel] + next_rep
                elif k in sp:
                    arr = np.asarray(sp[k])[sel]
                    if k == "win" and args.selfplay_win_mode == "mask":
                        arr = np.full_like(arr, -1)
                else:
                    continue
                parts[k].append(arr)
            rep_ids.extend([f"{x}#r{rep}" if rep else x for x in sp_ids])
            rep_turns.extend([int(x) for x in sp["replay_turns"]])
            next_rep += n_sp_rep
        selfplay_stats.append({
            "path": os.path.basename(spath), "rows_total": ns,
            "rows_selected": ns_sel,
            "weight_mean": float(sp_w.mean()),
            "weight_min": float(sp_w.min()),
            "weight_max": float(sp_w.max())})
    if not parts["ids"]:
        raise SystemExit("合併後無資料")
    out = {}
    for k in fields:
        if parts[k]:
            out[k] = np.concatenate(parts[k], axis=0)
    out["replay_ids"] = np.array(rep_ids, dtype=str)
    out["replay_turns"] = np.array(rep_turns, dtype=np.int32)
    meta = {
        "format": "bc_npz_v1",
        "obs_schema_version": 1,
        "source": "awr_merge_v1",
        "human": os.path.basename(args.human),
        "human_rows": int(n_h),
        "human_weight": float(args.human_weight),
        "selfplay": selfplay_stats,
        "win_only": bool(args.win_only),
        "selfplay_repeat": int(args.selfplay_repeat),
        "human_repeat": int(args.human_repeat),
        "ref_onnx": args.ref_onnx,
        "adv_temp": float(args.adv_temp),
        "selfplay_weight_scale": float(args.selfplay_weight_scale),
        "weight_clip": float(args.weight_clip),
        "selfplay_win_mode": args.selfplay_win_mode,
        "approximations": [
            "self-play rows weighted by AWR advantage exp((win-p_ref)/temp)",
            "aux_mask=0 on self-play rows",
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
