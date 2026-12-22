#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""merge_bc_datasets.py -- concatenate real BC NPZ with synthetic tactic NPZ.

Keeps replay_idx contiguous across both sources, adds sample_weight (default
1.0 for rows lacking it), and writes a bc_npz_v1-compatible NPZ.
"""
from __future__ import annotations

import argparse
import json
import os
import time

import numpy as np


def _load(path):
    z = np.load(path, allow_pickle=False)
    return {k: z[k] for k in z.files}


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("--real", required=True)
    ap.add_argument("--synth", required=True)
    ap.add_argument("--out", required=True)
    ap.add_argument("--synth-scale", type=float, default=1.0)
    ap.add_argument("--real-scale", type=float, default=1.0)
    args = ap.parse_args(argv)

    real = _load(args.real)
    synth = _load(args.synth)
    n_real = int(real["ids"].shape[0])
    n_synth = int(synth["ids"].shape[0])
    n_real_replays = int(real["replay_ids"].shape[0])
    n_synth_replays = int(synth["replay_ids"].shape[0])

    # Offset synthetic replay_idx so replay IDs are disjoint.
    synth = dict(synth)
    synth["replay_idx"] = (synth["replay_idx"].astype(np.int32)
                           + np.int32(n_real_replays))

    def w(arr, n, scale):
        if arr is None:
            return np.full((n,), scale, dtype=np.float32)
        return (np.asarray(arr, dtype=np.float32) * float(scale)).astype(np.float32)

    real_w = w(real.get("sample_weight"), n_real, args.real_scale)
    synth_w = w(synth.get("sample_weight"), n_synth, args.synth_scale)

    keys = set(real.keys()) | set(synth.keys())
    special = {"replay_idx", "replay_ids", "meta_json", "sample_weight"}
    out = {}
    for k in sorted(keys - special):
        if k not in real or k not in synth:
            raise KeyError("field %r missing in %s" % (
                k, "real" if k not in real else "synth"))
        a, b = real[k], synth[k]
        if a.shape[1:] != b.shape[1:]:
            raise ValueError("field %r trailing shape mismatch %s vs %s" % (
                k, a.shape, b.shape))
        out[k] = np.concatenate([a, b], axis=0)
    out["replay_idx"] = np.concatenate([
        real["replay_idx"].astype(np.int32),
        synth["replay_idx"].astype(np.int32),
    ])
    out["replay_ids"] = np.concatenate([
        np.asarray(real["replay_ids"], dtype=str),
        np.asarray(synth["replay_ids"], dtype=str),
    ])
    if out["replay_turns"].shape[0] != out["replay_ids"].shape[0]:
        raise ValueError(
            "replay_turns length mismatch after merge: %d vs %d"
            % (out["replay_turns"].shape[0], out["replay_ids"].shape[0]))
    out["sample_weight"] = np.concatenate([real_w, synth_w])

    meta_real = json.loads(str(real["meta_json"]))
    meta_synth = json.loads(str(synth["meta_json"]))
    meta = dict(meta_real)
    n_total = n_real + n_synth
    meta["n_samples"] = int(n_total)
    meta["n_replays"] = int(n_real_replays + n_synth_replays)
    if "is_ots" in out:
        n_ots = int((out["is_ots"] == 1).sum())
        n_cts = int((out["is_ots"] == 0).sum())
        meta["mode_counts"] = {"ots": n_ots, "cts": n_cts}
        meta["is_ots"] = "mixed" if n_ots and n_cts else (True if n_ots else False)
    meta["created_unix"] = int(time.time())
    meta["source_paths"] = list(meta_real.get("source_paths", [])) + [
        "synthetic_tactic:" + os.path.basename(args.synth)]
    approx = list(meta_real.get("approximations", []))
    approx.append("synthetic tactic rows from gen_tactic_dataset.py (labels are template-generated)")
    meta["approximations"] = approx
    meta["synthetic_merge"] = {
        "real_samples": n_real,
        "synth_samples": n_synth,
        "real_replays": n_real_replays,
        "synth_replays": n_synth_replays,
        "synth_scale": float(args.synth_scale),
        "real_scale": float(args.real_scale),
        "synth_templates": meta_synth.get("synthetic_templates"),
        "synth_n_per_template": meta_synth.get("synthetic_n_per_template"),
    }
    out["meta_json"] = np.array(json.dumps(meta, ensure_ascii=False,
                                           sort_keys=True))

    os.makedirs(os.path.dirname(os.path.abspath(args.out)), exist_ok=True)
    np.savez_compressed(args.out, **out)
    print("[merge] wrote %s samples=%d (real=%d synth=%d) replays=%d "
          "weight_sum=%.1f" % (
              args.out, n_total, n_real, n_synth,
              n_real_replays + n_synth_replays, float(out["sample_weight"].sum())))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
