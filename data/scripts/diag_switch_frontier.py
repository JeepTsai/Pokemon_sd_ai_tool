#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""diag_switch_frontier.py -- switch recall/precision frontier diagnostics.

For each ONNX policy evaluated on the valid decision slots (action_kind != 0
and at least one legal switch action) of one or more bc_npz_v1 holdout files:

  - switch recall / precision / TP / FP / FN at raw argmax (bias 0)
  - per-turn-bucket recall / precision (turn 1, 2-3, 4-6, 7+)
  - switch-bias sweep b in [-1.0, +2.0] step 0.1 added to action classes 4..9
    (legal-masked argmax) -> (recall, precision, pred_n) per point
  - recall_at_p45: max recall among sweep points with precision >= 0.45
    (0.0 with found=false when no point qualifies)
  - switch-family probability AUC (sum of legal softmax over classes 4..9)
  - replay-level bootstrap 95% CIs for bias-0 recall/precision and
    recall_at_p45

Definitions mirror data/scripts/diag_model_errors.py (same legal-mask/label
construction, same rating selection via _select_by_rating); only the switch
sub-metrics are added. Slots with no legal switch are excluded from the switch
metrics (a switch cannot be predicted there). Undefined ratios are emitted as
null (never NaN; JSON is dumped with allow_nan=False).

Usage:
  python data/scripts/diag_switch_frontier.py \
      --npz data/datasets/bc_v2_clean_cts_holdout_v63_hi_aux_sp.npz \
      --onnx v49=C:/.../v49a_e2.onnx --onnx v68e7=C:/.../v68a_e7.onnx \
      --min-rating 0 --bootstrap 2000 --seed 20261223 \
      --json out.json --md out.md
"""
from __future__ import annotations

import argparse
import hashlib
import json
import math
import os
import sqlite3
import sys

import numpy as np

HERE = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.abspath(os.path.join(HERE, os.pardir, os.pardir))
if HERE not in sys.path:
    sys.path.insert(0, HERE)

from diag_model_errors import _select_by_rating  # noqa: E402

DEFAULT_INDEX = os.path.join(REPO, "data", "raw", "replay_index.sqlite")
SWEEP_BIASES = [round(-1.0 + 0.1 * i, 1) for i in range(31)]  # -1.0 .. +2.0
PRECISION_FLOOR = 0.45
TURN_BUCKETS = (("1", 1, 1), ("2-3", 2, 3), ("4-6", 4, 6), ("7+", 7, 10 ** 9))

_NPZ_KEYS = ("ids", "floats", "is_ots", "move_damage", "action_kind",
             "action_move_slot", "action_switch_idx", "legal_move_mask",
             "legal_switch_mask", "turn", "replay_idx")
_OPTIONAL_NPZ_KEYS = ("foe_prior",)


def _num(x):
    """JSON-safe number: None for undefined/NaN/inf, else float."""
    try:
        v = float(x)
    except (TypeError, ValueError):
        return None
    return v if math.isfinite(v) else None


def _load_npz_group(paths):
    """Load and concatenate one or more bc_npz_v1 files.

    replay_idx is offset per file so that replay-level grouping/id stays
    unique across files; replay_ids are concatenated in the same order.
    """
    parts = {k: [] for k in _NPZ_KEYS}
    opt_parts = {}
    replay_ids = []
    replay_off = 0
    meta = []
    for p in paths:
        z = np.load(p, allow_pickle=False)
        files = set(z.files)
        missing = [k for k in _NPZ_KEYS if k not in files]
        if missing:
            raise ValueError("npz %s missing keys: %s" % (p, missing))
        for k in _NPZ_KEYS:
            parts[k].append(z[k])
        rids = [str(r) for r in z["replay_ids"]]
        if parts["replay_idx"][-1].size:
            loc = parts["replay_idx"][-1].copy()
            if loc.min() < 0 or loc.max() >= len(rids):
                raise ValueError("npz %s replay_idx out of range" % p)
            parts["replay_idx"][-1] = loc + replay_off
        replay_ids.extend(rids)
        replay_off += len(rids)
        for k in _OPTIONAL_NPZ_KEYS:
            if k in files:
                opt_parts.setdefault(k, []).append(z[k])
        if "meta_json" in files:
            try:
                meta.append(json.loads(str(z["meta_json"])))
            except (ValueError, TypeError):
                meta.append(None)
    out = {}
    for k in _NPZ_KEYS:
        out[k] = np.concatenate(parts[k], axis=0)
    for k in _OPTIONAL_NPZ_KEYS:
        if k in opt_parts and len(opt_parts[k]) == len(paths):
            out[k] = np.concatenate(opt_parts[k], axis=0)
    out["replay_ids"] = np.asarray(replay_ids)
    out["_meta"] = meta
    return out


def _legal_and_labels(arrays, idx):
    n = len(idx)
    lm = arrays["legal_move_mask"][idx]
    ls = arrays["legal_switch_mask"][idx]
    legal = np.zeros((n, 2, 10), dtype=bool)
    for slot in (0, 1):
        for c in range(4):
            legal[:, slot, c] = ((lm[:, slot] >> c) & 1) != 0
        for c in range(6):
            legal[:, slot, 4 + c] = ((ls[:, slot] >> c) & 1) != 0
    ak = arrays["action_kind"][idx]
    ams = arrays["action_move_slot"][idx]
    asi = arrays["action_switch_idx"][idx]
    label = np.where(ak == 1, ams, np.where(ak == 2, 4 + asi, 0)).astype(np.int64)
    valid = ak != 0
    return legal, label, valid


def _run_onnx(onnx_path, arrays, idx, batch=1024):
    import onnxruntime as ort
    sess = ort.InferenceSession(onnx_path, providers=["CPUExecutionProvider"])
    in_names = [i.name for i in sess.get_inputs()]
    out_names = [o.name for o in sess.get_outputs()]
    ids = arrays["ids"].astype(np.int64)
    floats = arrays["floats"].astype(np.float32)
    is_ots = arrays["is_ots"].astype(np.int64)
    md = arrays["move_damage"].astype(np.float32)
    valid = arrays["action_kind"] != 0
    action = np.zeros((len(idx), 2, 10), dtype=np.float64)
    for s in range(0, len(idx), batch):
        sl = idx[s:s + batch]
        m = len(sl)
        feeds = {}
        for name in in_names:
            if name == "ids":
                feeds[name] = ids[sl]
            elif name == "floats":
                feeds[name] = floats[sl]
            elif name == "is_ots":
                feeds[name] = is_ots[sl]
            elif name == "move_damage":
                feeds[name] = md[sl]
            elif name == "foe_prior":
                if "foe_prior" not in arrays:
                    raise ValueError(
                        "ONNX %s requires foe_prior input but npz has no foe_prior"
                        % onnx_path)
                feeds[name] = arrays["foe_prior"][sl].astype(np.float32)
            else:
                raise ValueError(
                    "ONNX %s has unsupported input %r" % (onnx_path, name))
        outs = sess.run(None, feeds)
        if "action" in out_names:
            act = outs[out_names.index("action")]
        else:
            act = outs[0]
        action[s:s + m] = np.asarray(act).astype(np.float64).reshape(m, 2, 10)
        if not valid[idx[s:s + m]].any():
            pass
    return action


def _switch_counts(logits, legal, is_sw, bias):
    adj = logits.copy()
    adj[:, 4:] += bias
    masked = np.where(legal, adj, -1e9)
    pred = masked.argmax(-1)
    pred_sw = pred >= 4
    tp = int((pred_sw & is_sw).sum())
    fp = int((pred_sw & ~is_sw).sum())
    fn = int((~pred_sw & is_sw).sum())
    return tp, fp, fn


def _rec_prec(tp, fp, fn):
    rec = (tp / float(tp + fn)) if (tp + fn) > 0 else None
    prec = (tp / float(tp + fp)) if (tp + fp) > 0 else None
    return rec, prec


def switch_metrics(logits, legal, is_sw, biases=None, precision_floor=PRECISION_FLOOR):
    """Core switch metrics for slot arrays [S,10] / [S] (already filtered).

    Returns dict with bias-0 counts, sweep, recall_at_p45 and family AUC.
    `logits` are raw action logits; `legal` bool [S,10]; `is_sw` bool [S].
    """
    logits = np.asarray(logits, dtype=np.float64)
    legal = np.asarray(legal, dtype=bool)
    is_sw = np.asarray(is_sw, dtype=bool)
    tp, fp, fn = _switch_counts(logits, legal, is_sw, 0.0)
    rec, prec = _rec_prec(tp, fp, fn)
    if biases is None:
        biases = SWEEP_BIASES
    sweep = []
    for b in biases:
        btp, bfp, bfn = _switch_counts(logits, legal, is_sw, float(b))
        brec, bprec = _rec_prec(btp, bfp, bfn)
        sweep.append({"bias": float(b), "recall": brec, "precision": bprec,
                      "tp": btp, "fp": bfp, "fn": bfn, "pred_n": btp + bfp})
    best_rec = None
    best_bias = None
    best_prec = None
    for pt in sweep:
        if pt["precision"] is None or pt["recall"] is None:
            continue
        if pt["precision"] < precision_floor:
            continue
        if best_rec is None:
            better = True
        elif pt["recall"] > best_rec:
            better = True
        elif pt["recall"] == best_rec and pt["precision"] > best_prec:
            better = True
        elif (pt["recall"] == best_rec and pt["precision"] == best_prec
              and abs(pt["bias"]) < abs(best_bias)):
            better = True
        else:
            better = False
        if better:
            best_rec = pt["recall"]
            best_bias = pt["bias"]
            best_prec = pt["precision"]
    # switch-family probability (legal softmax, bias 0) -> AUC
    masked = np.where(legal, logits, -1e9)
    mmax = masked.max(axis=-1, keepdims=True)
    ex = np.exp(masked - mmax)
    p = ex / ex.sum(axis=-1, keepdims=True)
    p_sw = p[:, 4:].sum(axis=-1)
    auc = _auc(p_sw, is_sw)
    return {
        "recall": rec, "precision": prec,
        "tp": tp, "fp": fp, "fn": fn,
        "actual_n": int(is_sw.sum()), "pred_n": tp + fp,
        "sweep": sweep,
        "recall_at_p45": best_rec if best_rec is not None else 0.0,
        "recall_at_p45_bias": best_bias,
        "recall_at_p45_precision": best_prec,
        "recall_at_p45_found": best_rec is not None,
        "auc": auc,
    }


def _auc(scores, labels):
    """Rank-based AUC (Mann-Whitney) with average ranks for ties."""
    scores = np.asarray(scores, dtype=np.float64)
    labels = np.asarray(labels, dtype=bool)
    n1 = int(labels.sum())
    n0 = int(labels.size - n1)
    if n1 == 0 or n0 == 0:
        return None
    order = np.argsort(scores, kind="mergesort")
    s_sorted = scores[order]
    ranks = np.empty(scores.size, dtype=np.float64)
    i = 0
    n = scores.size
    while i < n:
        j = i
        while j + 1 < n and s_sorted[j + 1] == s_sorted[i]:
            j += 1
        avg = 0.5 * (i + j) + 1.0  # 1-based average rank
        ranks[order[i:j + 1]] = avg
        i = j + 1
    rank_sum_pos = ranks[labels].sum()
    return float((rank_sum_pos - n1 * (n1 + 1) / 2.0) / (n1 * n0))


def _turn_bucket(turn):
    for name, lo, hi in TURN_BUCKETS:
        if lo <= turn <= hi:
            return name
    return None


def _percentile_ci(values, lo=2.5, hi=97.5):
    vals = np.asarray([v for v in values if v is not None and math.isfinite(v)],
                      dtype=np.float64)
    if vals.size == 0:
        return [None, None]
    return [_num(np.percentile(vals, lo)), _num(np.percentile(vals, hi))]


def metric_slots(arrays, idx, action):
    """Flatten [N,2] slots -> switch metric slot set.

    Keeps slots with action_kind != 0 AND at least one legal switch action
    (a switch cannot be predicted on slots without legal switches, so they
    are excluded from the switch metrics).
    """
    legal, _label_idx, valid = _legal_and_labels(arrays, idx)
    n = len(idx)
    legal_f = legal.reshape(n * 2, 10)
    valid_f = valid.reshape(n * 2)
    ak_f = arrays["action_kind"][idx].reshape(n * 2)
    # turn / replay_idx are per-row [N] -> broadcast to both slots [N*2]
    turn_f = np.repeat(arrays["turn"][idx].astype(np.int64), 2)
    ridx_f = np.repeat(arrays["replay_idx"][idx].astype(np.int64), 2)
    logits = np.asarray(action, dtype=np.float64).reshape(n * 2, 10)
    has_legal_sw = legal_f[:, 4:].any(axis=-1)
    sel = valid_f & has_legal_sw
    return {"logits": logits[sel], "legal": legal_f[sel],
            "is_sw": ak_f[sel] == 2, "turn": turn_f[sel],
            "replay_idx": ridx_f[sel]}


def evaluate_model(label, onnx_path, arrays, idx, bootstrap=2000, seed=20261223):
    action = _run_onnx(onnx_path, arrays, idx)
    ms = metric_slots(arrays, idx, action)
    logits_s = ms["logits"]
    legal_s = ms["legal"]
    is_sw = ms["is_sw"]
    turn_s = ms["turn"]
    ridx_s = ms["replay_idx"]
    sel = np.ones(len(is_sw), dtype=bool)

    base = switch_metrics(logits_s, legal_s, is_sw)
    by_turn = {}
    for name, lo, hi in TURN_BUCKETS:
        m = (turn_s >= lo) & (turn_s <= hi)
        if not m.any():
            by_turn[name] = {"n": 0, "recall": None, "precision": None,
                             "actual_n": 0, "pred_n": 0}
            continue
        mm = switch_metrics(logits_s[m], legal_s[m], is_sw[m])
        by_turn[name] = {"n": int(m.sum()), "recall": mm["recall"],
                         "precision": mm["precision"],
                         "tp": mm["tp"], "fp": mm["fp"], "fn": mm["fn"],
                         "actual_n": mm["actual_n"], "pred_n": mm["pred_n"]}

    rec_ci = [None, None]
    prec_ci = [None, None]
    p45_ci = [None, None]
    n_boot = 0
    if bootstrap and bootstrap > 0:
        rng = np.random.RandomState(int(seed))
        uniq = np.unique(ridx_s)
        groups = [np.where(ridx_s == u)[0] for u in uniq]
        n_boot = int(bootstrap)
        recs, precs, p45s = [], [], []
        for _ in range(n_boot):
            pick = rng.randint(0, len(uniq), size=len(uniq))
            idx_b = np.concatenate([groups[k] for k in pick])
            mb = switch_metrics(logits_s[idx_b], legal_s[idx_b], is_sw[idx_b])
            recs.append(mb["recall"])
            precs.append(mb["precision"])
            p45s.append(mb["recall_at_p45"] if mb["recall_at_p45_found"] else None)
        rec_ci = _percentile_ci(recs)
        prec_ci = _percentile_ci(precs)
        p45_ci = _percentile_ci(p45s)
    out = {
        "label": label,
        "onnx": onnx_path,
        "sha256_8": _sha8(onnx_path),
        "n_slots": int(sel.sum()),
        "switch": {
            "recall": _num(base["recall"]), "precision": _num(base["precision"]),
            "tp": base["tp"], "fp": base["fp"], "fn": base["fn"],
            "actual_n": base["actual_n"], "pred_n": base["pred_n"],
            "recall_ci95": rec_ci, "precision_ci95": prec_ci,
        },
        "by_turn": by_turn,
        "sweep": [
            {"bias": pt["bias"], "recall": _num(pt["recall"]),
             "precision": _num(pt["precision"]), "pred_n": pt["pred_n"]}
            for pt in base["sweep"]
        ],
        "recall_at_p45": _num(base["recall_at_p45"]),
        "recall_at_p45_bias": _num(base["recall_at_p45_bias"]),
        "recall_at_p45_precision": _num(base["recall_at_p45_precision"]),
        "recall_at_p45_found": bool(base["recall_at_p45_found"]),
        "recall_at_p45_ci95": p45_ci,
        "auc": _num(base["auc"]),
        "bootstrap": {"n": n_boot, "seed": int(seed)},
    }
    return out


def _sha8(path):
    h = hashlib.sha256()
    with open(path, "rb") as fp:
        for chunk in iter(lambda: fp.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()[:8]


def _fmt(v, nd=3):
    return "n/a" if v is None else ("%.*f" % (nd, v))


def _fmt_ci(pair, nd=3):
    if pair is None or pair[0] is None:
        return "n/a"
    return "%s-%s" % (_fmt(pair[0], nd), _fmt(pair[1], nd))


def _md_table(result):
    lines = []
    lines.append("| label | recall (95% CI) | precision (95% CI) | recall@P>=.45 (95% CI) | AUC | pred/actual |")
    lines.append("|---|---|---|---|---|---|")
    for m in result["models"]:
        sw = m["switch"]
        if m["recall_at_p45_found"]:
            p45 = "%s @b=%s (%s)" % (
                _fmt(m["recall_at_p45"]), _fmt(m["recall_at_p45_bias"], 1),
                _fmt_ci(m["recall_at_p45_ci95"]))
        else:
            p45 = "n/a (no sweep point with precision>=.45)"
        lines.append("| %s | %s (%s) | %s (%s) | %s | %s | %d/%d |" % (
            m["label"],
            _fmt(sw["recall"]), _fmt_ci(sw["recall_ci95"]),
            _fmt(sw["precision"]), _fmt_ci(sw["precision_ci95"]),
            p45, _fmt(m["auc"]), sw["pred_n"], sw["actual_n"]))
    lines.append("")
    lines.append("| label | " + " | ".join("turn %s recall (n)" % b[0]
                                             for b in TURN_BUCKETS) + " |")
    lines.append("|---|" + "---|" * len(TURN_BUCKETS))
    for m in result["models"]:
        cells = []
        for name, _lo, _hi in TURN_BUCKETS:
            bt = m["by_turn"][name]
            cells.append("%s (%d)" % (_fmt(bt["recall"]), bt["actual_n"]))
        lines.append("| %s | %s |" % (m["label"], " | ".join(cells)))
    return "\n".join(lines)


def _json_clean(obj):
    if isinstance(obj, dict):
        return {k: _json_clean(v) for k, v in obj.items()}
    if isinstance(obj, (list, tuple)):
        return [_json_clean(v) for v in obj]
    if isinstance(obj, (np.floating, np.integer)):
        return _json_clean(obj.item())
    if isinstance(obj, float):
        return obj if math.isfinite(obj) else None
    return obj


def main(argv=None):
    ap = argparse.ArgumentParser(description="switch frontier diagnostics")
    ap.add_argument("--npz", action="append", required=True,
                    help="bc_npz_v1 file (repeatable; pooled)")
    ap.add_argument("--onnx", action="append", required=True,
                    help="LABEL=PATH (repeatable)")
    ap.add_argument("--index", default=DEFAULT_INDEX)
    ap.add_argument("--min-rating", type=float, default=0.0,
                    help="global rating floor (0 = all rows)")
    ap.add_argument("--min-rating-ots", type=float, default=1200.0)
    ap.add_argument("--min-rating-cts", type=float, default=1500.0)
    ap.add_argument("--bootstrap", type=int, default=2000)
    ap.add_argument("--seed", type=int, default=20261223)
    ap.add_argument("--json", default=None)
    ap.add_argument("--md", default=None)
    args = ap.parse_args(argv)

    arrays = _load_npz_group(args.npz)
    n_rows = arrays["ids"].shape[0]
    ratings = {}
    if os.path.exists(args.index):
        con = sqlite3.connect(args.index)
        for rid, rat in con.execute("SELECT replay_id, rating FROM replays"):
            ratings[str(rid)] = float(rat) if rat is not None else 0.0
        con.close()
    rid_arr = arrays["replay_ids"]
    sample_rating = np.array(
        [ratings.get(str(rid_arr[int(arrays["replay_idx"][i])]), 0.0)
         for i in range(n_rows)], dtype=np.float32)
    sel, min_ots, min_cts = _select_by_rating(
        arrays["is_ots"], sample_rating,
        min_rating=args.min_rating if args.min_rating is not None else 0.0,
        min_rating_ots=args.min_rating_ots,
        min_rating_cts=args.min_rating_cts)
    idx = np.where(sel)[0]
    if len(idx) == 0:
        raise SystemExit("no rows selected")

    models = []
    for spec in args.onnx:
        if "=" not in spec:
            label, path = os.path.basename(spec), spec
        else:
            label, path = spec.split("=", 1)
        models.append(evaluate_model(label, path, arrays, idx,
                                     bootstrap=args.bootstrap, seed=args.seed))
    out = _json_clean({
        "npz": list(args.npz),
        "n_rows_selected": int(len(idx)),
        "n_replays_selected": len(set(int(x) for x in
                                      arrays["replay_idx"][idx])),
        "min_rating": args.min_rating,
        "min_rating_ots": min_ots,
        "min_rating_cts": min_cts,
        "models": models,
    })
    if args.json:
        d = os.path.dirname(os.path.abspath(args.json))
        if d:
            os.makedirs(d, exist_ok=True)
        with open(args.json, "w", encoding="utf-8") as fp:
            json.dump(out, fp, indent=2, ensure_ascii=False, allow_nan=False)
    md = _md_table(out)
    if args.md:
        d = os.path.dirname(os.path.abspath(args.md))
        if d:
            os.makedirs(d, exist_ok=True)
        with open(args.md, "w", encoding="utf-8") as fp:
            fp.write(md + "\n")
    print(md)
    return 0


if __name__ == "__main__":
    sys.exit(main())
