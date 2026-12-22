#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""diag_model_errors.py -- detailed real-only human replay diagnostics for ONNX policies.

Reports action top-1/top-3, switch recall/precision, target accuracy (masked,
teacher-forced on human move), value accuracy/Brier, per OTS/CTS and rating
bucket, move-category breakdown (Protect/Fake Out/status/damaging), target
confusion (incl. ally-target errors), and sample error examples. Input NPZ is
treated as real-only (synthetic rows with win<0 can be excluded via --no-synth).

Usage:
  python data/scripts/diag_model_errors.py --npz <file.npz> \
      --onnx v41=<path> --onnx v47=<path> \
      --min-rating-ots 1200 --min-rating-cts 1500 \
      --json out.json --md out.md
"""
from __future__ import annotations

import argparse
import collections
import csv
import json
import os
import sqlite3
import sys

import numpy as np

REPO = os.path.abspath(os.path.join(os.path.dirname(__file__), os.pardir, os.pardir))
for _p in (REPO, os.path.join(REPO, "deploy", "inference"),
           os.path.join(REPO, "data", "scripts")):
    if _p not in sys.path:
        sys.path.insert(0, _p)

from policy import load_protect_move_ids  # noqa: E402

DEFAULT_INDEX = os.path.join(REPO, "data", "raw", "replay_index.sqlite")
FAKE_OUT_ID = 268
CLASS_NAMES = {0: "move0", 1: "move1", 2: "move2", 3: "move3",
               4: "switch0", 5: "switch1", 6: "switch2", 7: "switch3",
               8: "switch4", 9: "switch5"}


def _load_move_meta():
    names, cats = {}, {}
    with open(os.path.join(REPO, "data", "static", "moves.csv"),
              encoding="utf-8", newline="") as fp:
        for r in csv.DictReader(fp):
            mid = int(r["move_id"])
            names[mid] = r["name"]
            cats[mid] = (r.get("category") or "").strip().lower()
    return names, cats


def _bucket(r):
    """Rating buckets; OTS top-500 threshold is ~1330; broad ref >=1200."""
    if r <= 0:
        return "unknown"
    if r < 1200:
        return "<1200"
    if r < 1300:
        return "1200-1299"
    if r < 1330:
        return "1300-1329"
    if r < 1500:
        return "1330-1499"
    if r < 1600:
        return "1500-1599"
    if r < 1700:
        return "1600-1699"
    return ">=1700"


def _select_by_rating(is_ots, sample_rating, min_rating=None,
                      min_rating_ots=1200.0, min_rating_cts=1500.0):
    """Mode-specific rating gate: OTS broad reference >=1200 (top500 ~1330;
    high-reference >=1300), CTS 1500; explicit min_rating overrides both."""
    if min_rating is not None:
        mo = mc = float(min_rating)
    else:
        mo = float(min_rating_ots)
        mc = float(min_rating_cts)
    thr = np.where(np.asarray(is_ots) == 1, mo, mc)
    return (np.asarray(sample_rating) >= thr), mo, mc


def _ratio(num, den):
    return (float(num) / float(den)) if den else float("nan")


def _acc_stats(sel, pred_correct, is_ots):
    out = {}
    for name, mask in (("all", sel & np.ones_like(sel, dtype=bool)),
                       ("ots", sel & (is_ots == 1)),
                       ("cts", sel & (is_ots == 0))):
        n = int(mask.sum())
        out[name] = {"n": n, "acc": _ratio(int((pred_correct & mask).sum()), n)}
    return out


def _active_mon_slot(ids_row, slot, side_rel=0):
    base = 0 if side_rel == 0 else 6
    for m in range(6):
        idx = (base + m) * 17
        if int(ids_row[idx + 12]) == int(slot):
            return base + m
    return -1


def _move_id_for(ids_row, slot, move_slot):
    m = _active_mon_slot(ids_row, slot, 0)
    if m < 0 or move_slot is None or int(move_slot) >= 4:
        return 0
    return int(ids_row[m * 17 + 5 + int(move_slot)])


def _target_valid_mask(ids, floats):
    n = ids.shape[0]
    valid = np.zeros((n, 2, 4), dtype=bool)
    for m in range(12):
        ap = ids[:, m * 17 + 12]
        hp = floats[:, m * 28 + 0]
        side_rel = 0 if m < 6 else 1
        for slot in (0, 1):
            hit = (hp > 0.0) & (ap == slot)
            for atk_slot in (0, 1):
                valid[hit, atk_slot, side_rel * 2 + slot] = True
    return valid


def _evaluate(model_label, onnx_path, idx_all, arrays, ratings, move_names,
              move_cats, prot_ids, max_examples=25):
    import onnxruntime as ort
    ids = arrays["ids"]
    floats = arrays["floats"]
    is_ots = arrays["is_ots"]
    md = arrays["move_damage"]
    ak = arrays["action_kind"]
    ams = arrays["action_move_slot"]
    asi = arrays["action_switch_idx"]
    ats = arrays["action_target_side"]
    atsl = arrays["action_target_slot"]
    lmove = arrays["legal_move_mask"]
    lsw = arrays["legal_switch_mask"]
    win = arrays["win"]
    replay_idx = arrays["replay_idx"]
    replay_ids = arrays["replay_ids"]
    perspectives = arrays["perspective"]

    N = len(idx_all)
    sel_ots = is_ots[idx_all]
    legal = np.zeros((N, 2, 10), dtype=bool)
    lm = lmove[idx_all]
    ls = lsw[idx_all]
    for slot in (0, 1):
        for c in range(4):
            legal[:, slot, c] = ((lm[:, slot] >> c) & 1) != 0
        for c in range(6):
            legal[:, slot, 4 + c] = ((ls[:, slot] >> c) & 1) != 0
    ak_sel = ak[idx_all]
    ams_sel = ams[idx_all]
    label = np.where(
        ak_sel == 1, ams_sel,
        np.where(ak_sel == 2, 4 + asi[idx_all], 0)).astype(np.int64)
    valid = ak_sel != 0
    pred = np.zeros((N, 2), dtype=np.int64)
    top3_hit = np.zeros((N, 2), dtype=bool)
    tgt_pred = np.zeros((N, 2), dtype=np.int64)
    tgt_valid_out = np.zeros((N, 2), dtype=bool)
    tgt_correct = np.zeros((N, 2), dtype=bool)
    val_logit = np.zeros((N,), dtype=np.float64)

    sess = ort.InferenceSession(onnx_path, providers=["CPUExecutionProvider"])
    for s in range(0, N, 1024):
        sl = idx_all[s:s + 1024]
        m = len(sl)
        feeds = {"ids": ids[sl], "floats": floats[sl],
                 "is_ots": is_ots[sl], "move_damage": md[sl]}
        outs = sess.run(None, feeds)
        act = outs[0].astype(np.float64)
        tgt = outs[1]
        if tgt.ndim == 4:
            mv = np.clip(ams_sel[s:s + m], 0, 3).reshape(m, 2, 1, 1)
            gidx = np.repeat(mv, 4, axis=3)
            tgt = np.take_along_axis(tgt, gidx, axis=2).squeeze(2)
        tgt = tgt.astype(np.float64)
        val_logit[s:s + m] = np.asarray(outs[4]).reshape(-1)[:m]
        masked = np.where(legal[s:s + m], act, -1e9)
        pred[s:s + m] = masked.argmax(-1)
        order = np.argsort(-masked, axis=-1)
        lab = label[s:s + m]
        top3_hit[s:s + m] = (order[:, :, :3] == lab[:, :, None]).any(-1)
        # valid target mask + teacher-forced human move target accuracy
        tv = _target_valid_mask(ids[sl], floats[sl])
        tm = np.where(tv, tgt, -1e9)
        tgt_pred[s:s + m] = tm.argmax(-1)
        tgt_valid_out[s:s + m] = tv.any(-1)
        lab_t = ats[sl].astype(np.int64) * 2 + atsl[sl].astype(np.int64)
        tgt_correct[s:s + m] = (tm.argmax(-1) == lab_t)
    val_ok = win[idx_all] >= 0
    val_pred = (val_logit > 0.0).astype(np.int64)
    val_acc = ((val_pred == win[idx_all]) & val_ok)

    # action accuracy masks (per slot then aggregate over slots)
    corr = (pred == label)
    top3 = top3_hit
    # aggregate arrays over slots for report
    def agg_acc(mask_rows, mode_name):
        sel = mask_rows[:, None] & valid
        n = int(sel.sum())
        c = int((corr & sel).sum())
        t3 = int((top3 & sel).sum())
        out = {"n_slots": n, "acc": _ratio(c, n),
               "top3": _ratio(t3, n)}
        return out

    def acc_mode():
        return {"all": agg_acc(np.ones(N, dtype=bool), "all"),
                "ots": agg_acc(is_ots[idx_all] == 1, "ots"),
                "cts": agg_acc(is_ots[idx_all] == 0, "cts")}

    # per bucket (corrected ranges; OTS >=1300 reference, top500 >=1330)
    buckets = np.array([_bucket(float(ratings.get(str(replay_ids[int(replay_idx[i])]), 0.0)))
                        for i in idx_all])
    by_bucket = {}
    for b in sorted(set(buckets)):
        by_bucket[b] = agg_acc(buckets == b, b)
    by_bucket_mode = {}
    for mode, flag in (("ots", 1), ("cts", 0)):
        mm = (is_ots[idx_all] == flag)
        by_bucket_mode[mode] = {
            b: agg_acc((buckets == b) & mm, b)
            for b in sorted(set(buckets[mm]))}

    # switch recall/precision
    actual_sw = (ak_sel == 2) & valid
    pred_sw = (pred >= 4) & valid
    sw_rec = _ratio(int((actual_sw & pred_sw).sum()), int(actual_sw.sum()))
    sw_pre = _ratio(int((actual_sw & pred_sw).sum()), int(pred_sw.sum()))

    # move category / action confusion
    confuse = collections.Counter()
    move_conf = collections.Counter()
    cat_stats = collections.defaultdict(lambda: [0, 0])  # cat -> [ok, n]
    ally_target = {"actual": 0, "pred_ally_when_foe": 0,
                   "missed_ally": 0, "ally_target_ok": 0}
    tgt_conf = np.zeros((4, 4), dtype=np.int64)
    tgt_cat_stats = collections.defaultdict(lambda: [0, 0])
    examples = []
    for n_i, orig in enumerate(idx_all):
        row_id = ids[orig]
        row_persp = int(perspectives[orig])
        for slot in (0, 1):
            if int(ak_sel[n_i, slot]) == 0:
                continue
            a_lab = int(label[n_i, slot])
            p_lab = int(pred[n_i, slot])
            if p_lab != a_lab:
                confuse[(CLASS_NAMES.get(a_lab, str(a_lab)),
                         CLASS_NAMES.get(p_lab, str(p_lab)))] += 1
            if int(ak_sel[n_i, slot]) == 1:
                ams_i = int(ams_sel[n_i, slot])
                mid = _move_id_for(row_id, slot, ams_i)
                mcat = move_cats.get(mid, "?")
                key = mcat
                cat_stats[key][1] += 1
                if p_lab == a_lab:
                    cat_stats[key][0] += 1
                if mid in prot_ids:
                    key2 = "protect"
                elif mid == FAKE_OUT_ID:
                    key2 = "fakeout"
                else:
                    key2 = None
                if key2:
                    cat_stats[key2][1] += 1
                    if p_lab == a_lab:
                        cat_stats[key2][0] += 1
                if p_lab != a_lab:
                    pred_mid = _move_id_for(row_id, slot, p_lab) if p_lab < 4 else -1
                    move_conf[(
                        move_names.get(mid, str(mid)),
                        move_names.get(pred_mid, "(switch)") if pred_mid >= 0 else "(switch)")] += 1
                    if len(examples) < max_examples:
                        examples.append({
                            "kind": "action", "replay": str(replay_ids[int(replay_idx[orig])]),
                            "row": int(orig), "rating": ratings.get(str(replay_ids[int(replay_idx[orig])])),
                            "is_ots": int(is_ots[orig]), "persp": row_persp, "slot": slot,
                            "actual": move_names.get(mid, str(mid)),
                            "pred": (move_names.get(pred_mid, str(pred_mid)) if pred_mid >= 0
                                     else CLASS_NAMES.get(p_lab, str(p_lab))),
                            "actual_target": (int(ats[orig, slot]), int(atsl[orig, slot])),
                            "pred_target": (int(ats[orig, slot]), int(atsl[orig, slot])),
                        })
                # target diag only explicit target moves
                if int(ats[orig, slot]) in (0, 1) and int(atsl[orig, slot]) in (0, 1):
                    if tgt_valid_out[n_i, slot]:
                        lab_t = int(ats[orig, slot]) * 2 + int(atsl[orig, slot])
                        pt = int(tgt_pred[n_i, slot])
                        tgt_conf[lab_t, pt] += 1
                        tgt_cat_stats[mcat][1] += 1
                        if pt == lab_t:
                            tgt_cat_stats[mcat][0] += 1
                        if lab_t < 2:
                            ally_target["actual"] += 1
                            if pt == lab_t:
                                ally_target["ally_target_ok"] += 1
                        elif pt < 2:
                            ally_target["pred_ally_when_foe"] += 1
                        if lab_t < 2 and pt >= 2:
                            ally_target["missed_ally"] += 1
                        if len(examples) < max_examples and pt != lab_t and mcat != "status":
                            examples.append({
                                "kind": "target", "replay": str(replay_ids[int(replay_idx[orig])]),
                                "row": int(orig), "is_ots": int(is_ots[orig]),
                                "persp": row_persp, "slot": slot,
                                "move": move_names.get(mid, str(mid)),
                                "actual_target": (int(ats[orig, slot]), int(atsl[orig, slot])),
                                "pred_target": (pt // 2, pt % 2),
                            })
    # target aggregate accuracy
    def tgt_agg(rows_mask):
        m = rows_mask[:, None] & np.isfinite(tgt_correct.astype(float)) & \
            (ak_sel == 1) & (ats[idx_all] < 2) & (atsl[idx_all] < 2) & tgt_valid_out
        n = int(m.sum())
        c = int((tgt_correct & m).sum())
        return {"n_slots": n, "acc": _ratio(c, n)}

    tgt_all = {"all": tgt_agg(np.ones(N, dtype=bool)),
               "ots": tgt_agg(is_ots[idx_all] == 1),
               "cts": tgt_agg(is_ots[idx_all] == 0)}
    val_stats = {
        "n": int(val_ok.sum()),
        "acc": _ratio(int((val_acc & val_ok).sum()), int(val_ok.sum())),
        "brier": float(np.mean((1.0 / (1.0 + np.exp(-np.clip(val_logit[val_ok], -30, 30)))
                                - win[idx_all][val_ok]) ** 2)) if val_ok.any() else float("nan"),
        "ots": {"n": int((val_ok & (is_ots[idx_all] == 1)).sum()),
                "acc": _ratio(int((val_acc & val_ok & (is_ots[idx_all] == 1)).sum()),
                              int((val_ok & (is_ots[idx_all] == 1)).sum()))},
        "cts": {"n": int((val_ok & (is_ots[idx_all] == 0)).sum()),
                "acc": _ratio(int((val_acc & val_ok & (is_ots[idx_all] == 0)).sum()),
                              int((val_ok & (is_ots[idx_all] == 0)).sum()))},
    }
    return {
        "onnx": onnx_path,
        "n_samples": N,
        "n_replays": len(set(int(x) for x in replay_idx[idx_all])),
        "action": acc_mode(),
        "by_bucket": by_bucket,
        "by_bucket_mode": by_bucket_mode,
        "switch": {"recall": sw_rec, "precision": sw_pre,
                   "actual_n": int(actual_sw.sum()), "pred_n": int(pred_sw.sum())},
        "move_categories": {k: {"n": v[1], "acc": _ratio(v[0], v[1])}
                            for k, v in sorted(cat_stats.items())},
        "target": {"overall": tgt_all,
                   "confusion_actual4_pred4": tgt_conf.tolist(),
                   "ally": ally_target,
                   "by_move_category": {k: {"n": v[1], "acc": _ratio(v[0], v[1])}
                                        for k, v in sorted(tgt_cat_stats.items())}},
        "value": val_stats,
        "action_confusion_top": [
            {"actual": a, "pred": b, "n": n}
            for (a, b), n in confuse.most_common(20)],
        "move_confusion_top": [
            {"actual": a, "pred": b, "n": n}
            for (a, b), n in move_conf.most_common(20)],
        "examples": examples,
    }


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("--npz", required=True)
    ap.add_argument("--onnx", action="append", required=True,
                    help="LABEL=PATH (repeatable)")
    ap.add_argument("--index", default=DEFAULT_INDEX)
    ap.add_argument("--min-rating", type=float, default=None,
                    help="legacy global override for both modes (e.g. 0 for low-rating diagnostic)")
    ap.add_argument("--min-rating-ots", type=float, default=1200.0,
                    help="OTS rating floor (broad reference >=1200; high-ref >=1300; top500 ~1330)")
    ap.add_argument("--min-rating-cts", type=float, default=1500.0,
                    help="CTS rating floor (default 1500)")
    ap.add_argument("--max-samples", type=int, default=0)
    ap.add_argument("--json", default=None)
    ap.add_argument("--md", default=None)
    args = ap.parse_args(argv)
    z = np.load(args.npz, allow_pickle=False)
    arrays = {k: z[k] for k in z.files if k != "meta_json"}
    arrays["ids"] = arrays["ids"].astype(np.int64)
    arrays["floats"] = arrays["floats"].astype(np.float32)
    arrays["is_ots"] = arrays["is_ots"].astype(np.int64)
    arrays["move_damage"] = arrays["move_damage"].astype(np.float32)
    replay_idx = arrays["replay_idx"]
    replay_ids = arrays["replay_ids"]
    ratings = {}
    if os.path.exists(args.index):
        con = sqlite3.connect(args.index)
        for rid, rat in con.execute("SELECT replay_id, rating FROM replays"):
            ratings[str(rid)] = float(rat) if rat is not None else 0.0
        con.close()
    sample_rating = np.array(
        [ratings.get(str(replay_ids[int(replay_idx[i])]), 0.0)
         for i in range(len(arrays["ids"]))], dtype=np.float32)
    sel, min_ots, min_cts = _select_by_rating(
        arrays["is_ots"], sample_rating, min_rating=args.min_rating,
        min_rating_ots=args.min_rating_ots,
        min_rating_cts=args.min_rating_cts)
    idx_all = np.where(sel)[0]
    if args.max_samples and len(idx_all) > args.max_samples:
        idx_all = idx_all[:args.max_samples]
    if len(idx_all) == 0:
        raise SystemExit(
            "no samples >= rating OTS %g / CTS %g" % (min_ots, min_cts))
    prot_ids = load_protect_move_ids()
    move_names, move_cats = _load_move_meta()
    models = []
    for spec in args.onnx:
        if "=" not in spec:
            label = os.path.basename(spec)
            path = spec
        else:
            label, path = spec.split("=", 1)
        res = _evaluate(label, path, idx_all, arrays, ratings, move_names,
                        move_cats, prot_ids)
        res["label"] = label
        models.append(res)
    out = {"npz": args.npz, "min_rating": args.min_rating,
           "min_rating_ots": min_ots, "min_rating_cts": min_cts,
           "n_rows_selected": int(len(idx_all)), "models": models}
    if args.json:
        os.makedirs(os.path.dirname(os.path.abspath(args.json)), exist_ok=True)
        with open(args.json, "w", encoding="utf-8") as fp:
            json.dump(out, fp, indent=2, ensure_ascii=False)
    lines = ["# Model error diagnostics (real-only)", "",
             "- npz: `%s`" % args.npz,
             "- rows: %d (rating >= OTS %g / CTS %g)" % (
                 len(idx_all), min_ots, min_cts), ""]
    for m in models:
        a = m["action"]
        t = m["target"]["overall"]
        v = m["value"]
        lines += [
            "## %s" % m["label"],
            "- action top1: all %.4f (n=%d) / OTS %.4f (n=%d) / CTS %.4f (n=%d); top3 all %.4f" % (
                a["all"]["acc"], a["all"]["n_slots"], a["ots"]["acc"], a["ots"]["n_slots"],
                a["cts"]["acc"], a["cts"]["n_slots"], a["all"]["top3"]),
            "- switch recall %.3f / precision %.3f; value acc %.4f brier %.4f (n=%d)" % (
                m["switch"]["recall"], m["switch"]["precision"], v["acc"], v["brier"], v["n"]),
            "- target (human move) all %.4f (n=%d) / OTS %.4f / CTS %.4f; ally: %s" % (
                t["all"]["acc"], t["all"]["n_slots"], t["ots"]["acc"], t["cts"]["acc"],
                json.dumps(m["target"]["ally"], ensure_ascii=False)),
            "- move cats: %s" % ", ".join(
                "%s %.3f(%d)" % (k, d["acc"], d["n"])
                for k, d in m["move_categories"].items()),
            "- by bucket: %s" % ", ".join(
                "%s %.3f(%d)" % (k, d["acc"], d["n_slots"])
                for k, d in m["by_bucket"].items()),
            "- by bucket OTS: %s" % ", ".join(
                "%s %.3f(%d)" % (k, d["acc"], d["n_slots"])
                for k, d in m["by_bucket_mode"]["ots"].items()),
            "- by bucket CTS: %s" % ", ".join(
                "%s %.3f(%d)" % (k, d["acc"], d["n_slots"])
                for k, d in m["by_bucket_mode"]["cts"].items()),
            "- top action confusion: %s" % json.dumps(
                m["action_confusion_top"][:8], ensure_ascii=False),
            "- top move confusion: %s" % json.dumps(
                m["move_confusion_top"][:8], ensure_ascii=False),
            "",
        ]
    text = "\n".join(lines) + "\n"
    if args.md:
        os.makedirs(os.path.dirname(os.path.abspath(args.md)), exist_ok=True)
        with open(args.md, "w", encoding="utf-8") as fp:
            fp.write(text)
    print(text)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
