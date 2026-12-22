#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""eval_synthetic_templates.py -- teacher-forced accuracy on synthetic tactic NPZ.

Reports legal-masked action top-1 and explicit target top-1 per synthetic
template (derived from replay_ids prefix syn_<template>_*), split OTS/CTS.
"""
from __future__ import annotations

import argparse
import collections
import os
import sys

import numpy as np


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("--npz", required=True)
    ap.add_argument("--onnx", nargs="+", required=True)
    args = ap.parse_args(argv)
    import onnxruntime as ort
    z = np.load(args.npz)
    ids = z["ids"].astype(np.int64)
    floats = z["floats"].astype(np.float32)
    is_ots = z["is_ots"].astype(np.int64)
    md = z["move_damage"].astype(np.float32)
    fp = z["foe_prior"].astype(np.float32) if "foe_prior" in z else None
    ak = z["action_kind"].astype(np.int64)
    ams = z["action_move_slot"].astype(np.int64)
    asi = z["action_switch_idx"].astype(np.int64)
    ats = z["action_target_side"].astype(np.int64)
    atsl = z["action_target_slot"].astype(np.int64)
    lm = z["legal_move_mask"].astype(np.int64)
    lsw = z["legal_switch_mask"].astype(np.int64)
    ridx = z["replay_idx"].astype(np.int64)
    replay_ids = [str(x) for x in z["replay_ids"]]
    N = len(ids)

    def template_of_row(i):
        rid = replay_ids[int(ridx[i])] if 0 <= int(ridx[i]) < len(replay_ids) else ""
        for prefix in ("ho_syn_", "holdout_syn_", "syn_"):
            if rid.startswith(prefix):
                rest = rid[len(prefix):]
                parts = rest.split("_")
                return "_".join(parts[:-1]) if len(parts) > 1 else rest
        return "real"

    row_tmpl = [template_of_row(i) for i in range(N)]
    has_action = (ak == 1) | (ak == 2)
    act_label = np.where(ak == 1, ams, np.where(ak == 2, 4 + asi, 0))
    legal10 = (lm & 0x0F) | ((lsw & 0x3F) << 4)
    in_legal = (((legal10 >> act_label) & 1) != 0) & (legal10 != 0)
    valid = has_action & in_legal
    tgt_valid = ((valid & (ak == 1)) | (ak == 3)) \
        & (ats >= 0) & (ats < 2) & (atsl >= 0) & (atsl < 2)
    tgt_label = ats * 2 + atsl

    print("[synth-eval] samples=%d templates=%d" % (
        N, len(set(row_tmpl))))
    for path in args.onnx:
        sess = ort.InferenceSession(path, providers=["CPUExecutionProvider"])
        in_names = {i.name for i in sess.get_inputs()}
        pred = np.zeros((N, 2), dtype=np.int64)
        tpred = np.zeros((N, 2), dtype=np.int64)
        tsrc = np.zeros((N, 2, 4), dtype=np.float32)
        for s in range(0, N, 1024):
            sl = slice(s, min(N, s + 1024))
            feeds = {"ids": ids[sl], "floats": floats[sl],
                     "is_ots": is_ots[sl]}
            if "move_damage" in in_names:
                feeds["move_damage"] = md[sl]
            if "foe_prior" in in_names and fp is not None:
                feeds["foe_prior"] = fp[sl]
            outs = sess.run(None, feeds)
            act_l = outs[0]
            # mask illegal action classes
            bits = np.array([(legal10[sl] >> c) & 1 for c in range(10)],
                            dtype=np.int64).transpose(1, 2, 0)
            act_l = np.where(bits != 0, act_l, -1e9)
            pred[sl] = act_l.argmax(-1)
            if outs[1].ndim == 4:
                mv = np.clip(ams[sl], 0, 3)
                idx = mv.reshape(mv.shape[0], 2, 1, 1).repeat(4, axis=3)
                tsrc[sl] = np.take_along_axis(outs[1], idx, axis=2).squeeze(2)
            else:
                tsrc[sl] = outs[1]
        tpred = tsrc.argmax(-1)

        act_ok = (pred == act_label) & valid
        tgt_ok = (tpred == tgt_label) & tgt_valid
        groups = sorted(set(row_tmpl))
        overall_a = act_ok.sum() / max(1, valid.sum())
        overall_t = tgt_ok.sum() / max(1, tgt_valid.sum())
        print("\n[synth-eval] %s overall action=%.4f (%d/%d) target=%.4f (%d/%d)" % (
            os.path.basename(path), overall_a, int(act_ok.sum()),
            int(valid.sum()), overall_t, int(tgt_ok.sum()),
            int(tgt_valid.sum())))
        print("  %-18s %5s %8s %8s | %5s %8s %8s" % (
            "template", "nA", "OTS", "CTS", "nT", "OTS", "CTS"))
        for g in groups:
            if g == "real":
                continue
            mask = np.array([row_tmpl[i] == g for i in range(N)])[:, None]
            row = []
            for arr, vmask in ((act_ok, valid), (tgt_ok, tgt_valid)):
                out = []
                for ots in (1, 0):
                    m = vmask & mask & (is_ots == ots)[:, None]
                    n = int(m.sum())
                    acc = float(arr[m].sum() / n) if n else float("nan")
                    out.append((n, acc))
                row.append(out)
            print("  %-18s %5d %8.4f %8.4f | %5d %8.4f %8.4f" % (
                g,
                row[0][0][0] + row[0][1][0], row[0][0][1], row[0][1][1],
                row[1][0][0] + row[1][1][0], row[1][0][1], row[1][1][1]))


if __name__ == "__main__":
    main()
