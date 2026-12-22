#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""audit_human_replays.py — 公開高 rating replay 的離線決策對照。

使用既有 BC dataset（或 build_bc_dataset 產出的 npz）＋ replay_index.sqlite
rating，不需等待真人思考，直接統計：
  - 模型 top-1 action 與人類動作一致率（依 OTS/CTS、rating bucket 分開）
  - 人類 Fake Out 目標 vs 目前 threat-based heuristic 目標一致率
  - 人類 Protect / 換人 / Fake Out 使用比例、重複 Protect 次數
  - 高 rating 例子（Fake Out target mismatch）

用法：
  python data/scripts/audit_human_replays.py \
    --onnx C:/Users/.../v49a_e2.onnx \
    --min-rating-ots 1200 --min-rating-cts 1500 \
    --out C:/Users/.../Temp/opencode/human_audit.md
"""
from __future__ import annotations

import argparse
import collections
import io
import json
import os
import sqlite3
import sys

import numpy as np

REPO = os.path.abspath(os.path.join(os.path.dirname(__file__),
                                    os.pardir, os.pardir))
for _p in (REPO, os.path.join(REPO, "deploy", "inference"),
           os.path.join(REPO, "data", "scripts")):
    if _p not in sys.path:
        sys.path.insert(0, _p)

from policy import (  # noqa: E402
    load_protect_move_ids, obs_damage_target_score, obs_target_threat_score,
    obs_type_eff, _obs_active_index, FAKE_OUT_MOVE_ID,
    ABILITY_INNER_FOCUS, ITEM_COVERT_CLOAK,
)

DEFAULT_ONNX = os.path.join(
    os.environ.get("TEMP", r"C:\Users\jepk0\AppData\Local\Temp"),
    "opencode", "kaggle_export", "output_v49", "v49a_e2.onnx")
DEFAULT_NPZ = os.path.join(REPO, "data", "datasets",
                           "bc_v1_mixed_aux_sp.npz")
DEFAULT_INDEX = os.path.join(REPO, "data", "raw", "replay_index.sqlite")


def _active_mon_index(ids_row, slot):
    for k in range(6):
        if int(ids_row[k * 17 + 12]) == int(slot):
            return k
    return -1


def _move_id_for(ids_row, slot, move_slot):
    m = _active_mon_index(ids_row, slot)
    if m < 0 or move_slot is None or int(move_slot) >= 4:
        return 0
    return int(ids_row[m * 17 + 5 + int(move_slot)])


def fakeout_heuristic_target(ids_row, floats_row, tgt_row, slot, move_slot,
                             perspective):
    """Same scoring as OnnxPolicy._pick_target Fake Out branch (opponent targets only)."""
    best = None
    for tslot in (0, 1):
        ts = 1 - perspective
        tm = _obs_active_index(ids_row, perspective, ts, tslot)
        if tm < 0:
            continue
        hp = float(floats_row[tm * 28 + 0]) * float(floats_row[tm * 28 + 1])
        if hp <= 0.0:
            continue
        rel = 2 + tslot
        ds = obs_damage_target_score(
            ids_row, floats_row, perspective, slot, move_slot, ts, tslot)
        if ds is None:
            continue
        if obs_type_eff(ids_row, perspective, ts, tslot, 0) == 0.0:
            score = -1e9
        else:
            ab_id = int(ids_row[tm * 17 + 2])
            item_id = int(ids_row[tm * 17 + 3])
            immune = (ab_id == ABILITY_INNER_FOCUS
                      or item_id == ITEM_COVERT_CLOAK)
            thr = obs_target_threat_score(
                ids_row, floats_row, perspective, ts, tslot)
            if immune:
                score = float(tgt_row[rel]) + 0.35 * ds
            else:
                score = (float(tgt_row[rel]) + 2.0 * thr
                         + (0.5 if thr >= 1.0 else 0.0) + 0.35 * ds)
        if best is None or score > best[0]:
            best = (score, ts, tslot)
    return None if best is None else (best[1], best[2])


def rating_bucket(r):
    if r is None:
        return "unknown"
    if r < 1300:
        return "<1300"
    if r < 1450:
        return "1300-1449"
    if r < 1600:
        return "1450-1599"
    if r < 1700:
        return "1600-1699"
    return ">=1700"


def acc_stats(mask_sel, pred, label, ak, is_ots):
    out = {}
    for name, sel in (
        ("all", mask_sel),
        ("ots", mask_sel & (is_ots == 1)),
        ("cts", mask_sel & (is_ots == 0)),
    ):
        n = 0
        ok = 0
        for slot in (0, 1):
            valid = sel & (ak[:, slot] != 0)
            n += int(valid.sum())
            ok += int(((pred[:, slot] == label[:, slot]) & valid).sum())
        out[name] = (ok / n if n else float("nan"), n)
    return out


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("--npz", default=DEFAULT_NPZ)
    ap.add_argument("--index", default=DEFAULT_INDEX)
    ap.add_argument("--onnx", default=DEFAULT_ONNX if os.path.exists(
        DEFAULT_ONNX) else None)
    ap.add_argument("--min-rating", type=float, default=None,
                    help="legacy global override for both modes")
    ap.add_argument("--min-rating-ots", type=float, default=1200.0,
                    help="OTS rating floor (broad ref >=1200; high-ref >=1300; top500 ~1330)")
    ap.add_argument("--min-rating-cts", type=float, default=1500.0,
                    help="CTS rating floor (default 1500)")
    ap.add_argument("--max-samples", type=int, default=0)
    ap.add_argument("--out", default=os.path.join(
        REPO, "data", "raw", "showdown_live", "human_audit.md"))
    args = ap.parse_args(argv)
    if not args.onnx or not os.path.exists(args.onnx):
        raise SystemExit("--onnx not found: %s" % args.onnx)
    import onnxruntime as ort
    z = np.load(args.npz)
    ids = z["ids"].astype(np.int64)
    floats = z["floats"].astype(np.float32)
    is_ots = z["is_ots"].astype(np.int64)
    md = z["move_damage"].astype(np.float32)
    ak = z["action_kind"]
    ams = z["action_move_slot"]
    asi = z["action_switch_idx"]
    ats = z["action_target_side"]
    atsl = z["action_target_slot"]
    lmove = z["legal_move_mask"]
    lsw = z["legal_switch_mask"]
    replay_idx = z["replay_idx"]
    replay_ids = z["replay_ids"]
    perspectives = z["perspective"]
    # ratings from sqlite
    ratings = {}
    if os.path.exists(args.index):
        con = sqlite3.connect(args.index)
        for rid, rat in con.execute("SELECT replay_id, rating FROM replays"):
            ratings[str(rid)] = float(rat) if rat is not None else None
        con.close()
    sample_rating = np.zeros(len(ids), dtype=np.float32)
    for i in range(len(ids)):
        rid = str(replay_ids[int(replay_idx[i])])
        sample_rating[i] = ratings.get(rid) or 0.0
    if args.min_rating is not None:
        min_ots = min_cts = float(args.min_rating)
    else:
        min_ots = float(args.min_rating_ots)
        min_cts = float(args.min_rating_cts)
    thr = np.where(is_ots == 1, min_ots, min_cts)
    sel = sample_rating >= thr
    idx_all = np.where(sel)[0]
    if args.max_samples and len(idx_all) > args.max_samples:
        idx_all = idx_all[:args.max_samples]
    if len(idx_all) == 0:
        raise SystemExit(
            "no samples >= rating OTS %g / CTS %g" % (min_ots, min_cts))
    N = len(idx_all)
    # legal masks [N,2,10]
    legal = np.zeros((N, 2, 10), dtype=bool)
    lm = lmove[idx_all]
    ls = lsw[idx_all]
    for slot in (0, 1):
        for c in range(4):
            legal[:, slot, c] = ((lm[:, slot] >> c) & 1) != 0
        for c in range(6):
            legal[:, slot, 4 + c] = ((ls[:, slot] >> c) & 1) != 0
    label = np.where(
        ak[idx_all] == 1, ams[idx_all],
        np.where(ak[idx_all] == 2, 4 + asi[idx_all], 0)).astype(np.int64)
    sess = ort.InferenceSession(args.onnx, providers=["CPUExecutionProvider"])
    pred = np.zeros((N, 2), dtype=np.int64)
    tgt_all = np.zeros((N, 2, 4), dtype=np.float32)
    for s in range(0, N, 1024):
        sl = idx_all[s:s + 1024]
        m = min(1024, N - s)
        feeds = {
            "ids": ids[sl], "floats": floats[sl],
            "is_ots": is_ots[sl], "move_damage": md[sl],
        }
        outs = sess.run(None, feeds)
        act = outs[0]
        tgt = outs[1]
        if tgt.ndim == 4:
            mv = np.clip(ams[sl], 0, 3)
            gidx = mv.reshape(m, 2, 1, 1).repeat(4, axis=3)
            tgt = np.take_along_axis(tgt, gidx, axis=2).squeeze(2)
        pred[s:s + m] = np.where(
            legal[s:s + m], act, -1e9).argmax(-1)
        tgt_all[s:s + m] = tgt
    # accuracy by rating bucket and ots/cts
    bucket = np.array([rating_bucket(float(r)) for r in sample_rating[idx_all]])
    pred_map = {}
    pred_map["all"] = pred
    # per bucket accuracy
    lines = []
    lines.append("# Human replay offline audit (rating >= OTS %g / CTS %g)" % (
        min_ots, min_cts))
    lines.append("")
    lines.append("- npz: `%s`" % args.npz)
    lines.append("- onnx: `%s`" % args.onnx)
    lines.append("- samples: **%d** (replays: %d)" % (
        N, len(set(int(x) for x in replay_idx[idx_all]))))
    lines.append("")
    st_all = acc_stats(np.ones(N, dtype=bool), pred, label,
                       ak[idx_all], is_ots[idx_all])
    lines.append("## Action top-1 accuracy (legal-masked)")
    lines.append("")
    lines.append("| bucket | n | OTS acc | CTS acc | all acc |")
    lines.append("|---|---|---|---|---|")
    buckets = sorted(set(bucket))
    for b in buckets:
        m = (bucket == b)
        st = acc_stats(m, pred, label, ak[idx_all], is_ots[idx_all])
        lines.append("| %s | %d | %.4f | %.4f | %.4f |" % (
            b, int(m.sum()), st["ots"][0], st["cts"][0], st["all"][0]))
    lines.append("| ALL | %d | %.4f | %.4f | %.4f |" % (
        N, st_all["ots"][0], st_all["cts"][0], st_all["all"][0]))
    lines.append("")
    # behavior stats: Protect / switch / Fake Out
    prot_ids = load_protect_move_ids()
    protect_cnt = protect_repeat = switch_cnt = fo_cnt = 0
    fo_mismatch = fo_ally = fo_immune = 0
    fo_examples = []
    rating_pos = {int(orig): float(sample_rating[orig]) for orig in idx_all}
    for n, orig in enumerate(idx_all):
        row_id = ids[orig]
        row_fl = floats[orig]
        persp = int(perspectives[orig])
        for slot in (0, 1):
            k = int(ak[orig, slot])
            if k == 2:
                switch_cnt += 1
                continue
            if k != 1:
                continue
            mid = _move_id_for(row_id, slot, int(ams[orig, slot]))
            if mid in prot_ids:
                protect_cnt += 1
                m = _active_mon_index(row_id, slot)
                if m >= 0 and (int(row_fl[m * 28 + 25]) & 0x7) > 0:
                    protect_repeat += 1
            if mid == FAKE_OUT_MOVE_ID:
                fo_cnt += 1
                # human target label is perspective-relative side (0 ally, 1 foe)
                hts = persp if int(ats[orig, slot]) == 0 else 1 - persp
                htsl = int(atsl[orig, slot])
                if hts == persp:
                    fo_ally += 1
                if int(atsl[orig, slot]) > 1 or int(ats[orig, slot]) > 1:
                    continue
                rec = fakeout_heuristic_target(
                    row_id, row_fl, tgt_all[n, slot], slot,
                    int(ams[orig, slot]), persp)
                if (rec is not None
                        and (rec[0], rec[1]) != (hts, htsl)):
                    fo_mismatch += 1
                    if len(fo_examples) < 8:
                        fo_examples.append({
                            "rating": rating_pos.get(int(orig)),
                            "persp": persp, "slot": slot,
                            "human": (hts, htsl), "rec": rec,
                            "is_ots": int(is_ots[orig]),
                        })
    lines.append("## Human behavior stats")
    lines.append("")
    n_slots = int((ak[idx_all] != 0).sum())
    lines.append("- total active slot actions: %d" % n_slots)
    lines.append("- Protect moves: %d (%.1f%% of actions), repeat-protect (streak>0): %d" % (
        protect_cnt, 100.0 * protect_cnt / max(1, n_slots), protect_repeat))
    lines.append("- Switch actions: %d (%.1f%%)" % (
        switch_cnt, 100.0 * switch_cnt / max(1, n_slots)))
    lines.append("- Fake Out actions: %d; heuristic target mismatch: %d (%.1f%%), ally-target: %d" % (
        fo_cnt, fo_mismatch, (100.0 * fo_mismatch / fo_cnt if fo_cnt else 0.0), fo_ally))
    lines.append("")
    if fo_examples:
        lines.append("### Fake Out target mismatch examples")
        for e in fo_examples:
            lines.append("- rating=%.0f persp=%d slot=%d human=%s rec=%s ots=%d" % (
                e["rating"], e["persp"], e["slot"], e["human"], e["rec"],
                e["is_ots"]))
        lines.append("")
    report = "\n".join(lines) + "\n"
    os.makedirs(os.path.dirname(os.path.abspath(args.out)), exist_ok=True)
    with io.open(args.out, "w", encoding="utf-8", newline="\n") as fp:
        fp.write(report)
    print("[human-audit] samples=%d rating>=OTS%g/CTS%g" % (
        N, min_ots, min_cts))
    print("  all=%.4f OTS=%.4f CTS=%.4f" % (
        st_all["all"][0], st_all["ots"][0], st_all["cts"][0]))
    print("  protect=%d repeat_protect=%d switch=%d fakeout=%d mismatch=%d" % (
        protect_cnt, protect_repeat, switch_cnt, fo_cnt, fo_mismatch))
    print("[human-audit] report:", args.out)


if __name__ == "__main__":
    main()
