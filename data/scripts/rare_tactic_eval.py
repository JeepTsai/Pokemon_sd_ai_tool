#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""rare_tactic_eval.py — rare-tactic recall metric on BC NPZ samples.

Currently measures human-labelled ally-target explicit moves (點火 / WP /
ally sacrifice etc.): action top-1 recall, target top-1 recall on those slots,
and overall action top-1 for context.

Usage:
  python data/scripts/rare_tactic_eval.py --npz data/datasets/bc_v1_mixed_aux_sp.npz \
    --onnx C:/.../bc_v34.onnx C:/.../v35.onnx
"""
from __future__ import annotations

import argparse
import os
import sys

import numpy as np

REPO = os.path.abspath(os.path.join(os.path.dirname(__file__),
                                    os.pardir, os.pardir))
for _p in (REPO, os.path.join(REPO, "deploy", "inference")):
    if _p not in sys.path:
        sys.path.insert(0, _p)

from policy import load_move_targets, load_obs_tables  # noqa: E402
import mech  # noqa: E402


def ally_target_slots(z):
    ids = z["ids"]
    ak = z["action_kind"]
    ams = z["action_move_slot"]
    ats = z["action_target_side"]
    atsl = z["action_target_slot"]
    mt = load_move_targets()
    moves, _ = load_obs_tables()
    rare = []  # (sample_i, slot, move_is_damaging, rel_target)
    for sl in range(2):
        for i in range(len(ids)):
            if int(ak[i, sl]) != 1 or int(ats[i, sl]) != 0:
                continue
            m = -1
            for k in range(6):
                if int(ids[i, k * 17 + 12]) == sl:
                    m = k
                    break
            if m < 0:
                continue
            mid = int(ids[i, m * 17 + 5 + int(ams[i, sl])])
            cls = mt.get(mid, "")
            if cls not in ("normal", "any", "adjacentfoe"):
                continue
            info = moves.get(mid)
            dmg = bool(info and info[1] != 2 and info[2] > 0)
            tsl = int(atsl[i, sl])
            rel = (0 if tsl == 0 else 1)
            rare.append((i, sl, dmg, rel, int(ams[i, sl])))
    return rare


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
    ak = z["action_kind"]
    ams = z["action_move_slot"]
    asi = z["action_switch_idx"]
    lmove = z["legal_move_mask"]
    lsw = z["legal_switch_mask"]
    N = len(ids)
    rare = ally_target_slots(z)
    # Subset of genuine visible mechanism triggers (e.g. Weakness Policy/
    # Weak Armor, Stamina, absorb abilities): damaging ally-target label where
    # static table + obs show a matching trigger benefit. Redirection-only
    # mislabels without visible trigger are excluded from this breakdown.
    mech_keys = []
    for i, sl, dmg, rel, ams_i in rare:
        if not dmg:
            continue
        ids_i = ids[i]
        aoff = -1
        for m in range(6):
            if int(ids_i[m * 17 + 12]) == int(sl):
                aoff = m * 17
                break
        if aoff < 0:
            continue
        mid_i = int(ids_i[aoff + 5 + int(ams_i)])
        info = mech.move_info(mid_i)
        if info is None:
            continue
        tsl = int(z["action_target_slot"][i, sl])
        persp_i = int(z["perspective"][i])
        u, b = mech.target_effect(
            ids_i, floats[i], persp_i, side=persp_i, slot=int(sl),
            move_slot=int(ams_i), mid=mid_i, tside=persp_i, tslot=tsl,
            weights={}, info=info)
        if float(b.get("benefit", 0.0)) > 0.0:
            mech_keys.append((i, int(sl), rel, int(ams_i)))
    tac_info = {}
    mt_map = load_move_targets()
    for i, sl, dmg, rel, ams_i in rare:
        ids_i = ids[i]
        aoff = -1
        for m in range(6):
            if int(ids_i[m * 17 + 12]) == int(sl):
                aoff = m * 17
                break
        if aoff < 0:
            continue
        mid_i = int(ids_i[aoff + 5 + int(ams_i)])
        info = mech.move_info(mid_i)
        if info is None:
            continue
        cls = mt_map.get(mid_i, "")
        ally_only = cls in ("adjacentally", "adjacentallyorself")
        foe_only = cls in ("adjacentfoe",)
        persp_i = int(z["perspective"][i])
        valid = []
        for trel in range(4):
            tside = persp_i if trel < 2 else 1 - persp_i
            tslot = trel % 2
            if ally_only and tside != persp_i:
                continue
            if foe_only and tside == persp_i:
                continue
            if tside == persp_i and tslot == sl \
                    and cls != "adjacentallyorself":
                continue
            m_idx, _ = mech._active_idx_by_side(
                ids_i, persp_i, tside, tslot)
            if m_idx < 0 or float(floats[i, m_idx * 28]) <= 0.0:
                continue
            valid.append((trel, tside, tslot))
        tac_info[(i, sl)] = (mid_i, valid, persp_i)
    # Build legal mask and labels
    legal = np.zeros((N, 2, 10), dtype=bool)
    for sl in range(2):
        for c in range(4):
            legal[:, sl, c] = ((lmove[:, sl] >> c) & 1) != 0
        for c in range(6):
            legal[:, sl, 4 + c] = ((lsw[:, sl] >> c) & 1) != 0
    label = np.where(
        ak == 1, ams,
        np.where(ak == 2, 4 + asi, 0)).astype(np.int64)
    print("[rare] samples=%d rare_ally_slots=%d (damaging=%d) "
          "mech_trigger_slots=%d" % (
              N, len(rare), sum(1 for x in rare if x[2]), len(mech_keys)))
    for path in args.onnx:
        sess = ort.InferenceSession(path, providers=["CPUExecutionProvider"])
        pred = np.zeros((N, 2), dtype=np.int64)
        tgt = None
        for s in range(0, N, 1024):
            sl = slice(s, min(N, s + 1024))
            feeds = {"ids": ids[sl], "floats": floats[sl],
                     "is_ots": is_ots[sl], "move_damage": md[sl]}
            outs = sess.run(None, feeds)
            act = outs[0]
            pred[sl] = np.where(legal[sl], act, -1e9).argmax(-1)
            if tgt is None:
                tshape = (N,) + tuple(outs[1].shape[1:])
                tgt = np.zeros(tshape, dtype=np.float32)
            tgt[sl] = outs[1]
        ok = np.zeros(N, dtype=np.float64)
        tot = 0
        for sl in range(2):
            valid = ak[:, sl] != 0
            ok[sl] = 0
            tot += int(valid.sum())
        oks = 0
        for sl in range(2):
            valid = ak[:, sl] != 0
            oks += int(((pred[:, sl] == label[:, sl]) & valid).sum())
        acc = oks / max(1, tot)
        # rare action + target recall
        rare_act = rare_tgt = rare_act_dmg = rare_tgt_dmg = 0
        dmg_cnt = 0
        for i, sl, dmg, rel, ams_i in rare:
            a_ok = int(pred[i, sl] == int(ams_i))
            tv = tgt[i, sl]
            if tv.ndim == 2:
                tv = tv[int(ams_i)]
            t_ok = int(np.argmax(tv) == rel)
            rare_act += a_ok
            rare_tgt += t_ok
            if dmg:
                dmg_cnt += 1
                rare_act_dmg += a_ok
                rare_tgt_dmg += t_ok
        nr = max(1, len(rare))
        mech_act = mech_tgt = 0
        for i, sl, rel, ams_i in mech_keys:
            mech_act += int(pred[i, sl] == int(ams_i))
            tv = tgt[i, sl]
            if tv.ndim == 2:
                tv = tv[int(ams_i)]
            mech_tgt += int(np.argmax(tv) == rel)
        nm = max(1, len(mech_keys))
        tac_w = {
            "action_weight": 3.0, "ally_cost": 1.0, "blocked_pen": 0.8,
            "foe_trigger_pen": 0.5, "damage_weight": 1.0,
            "trigger_target_bias": 2.0, "mega_trigger_enabled": 1.0,
        }
        tac_tgt = tac_mech = 0
        for i, sl, dmg, rel, ams_i in rare:
            tv = tgt[i, sl]
            if tv.ndim == 2:
                tv = tv[int(ams_i)]
            mid_i, valid_i, persp_i = tac_info.get(
                (i, sl), (None, [], 0))
            if not valid_i:
                continue
            scored = mech.score_target_candidates(
                valid_i, ids[i], floats[i], persp_i, persp_i, int(sl),
                int(ams_i), mid_i, tv, tac_w,
                info=mech.move_info(mid_i), damage_weight=1.0)
            best_rel = max(scored, key=lambda x: x[0])[1]
            tac_tgt += int(best_rel == rel)
        for i, sl, rel, ams_i in mech_keys:
            tv = tgt[i, sl]
            if tv.ndim == 2:
                tv = tv[int(ams_i)]
            mid_i, valid_i, persp_i = tac_info.get(
                (i, sl), (None, [], 0))
            if not valid_i:
                continue
            scored = mech.score_target_candidates(
                valid_i, ids[i], floats[i], persp_i, persp_i, int(sl),
                int(ams_i), mid_i, tv, tac_w,
                info=mech.move_info(mid_i), damage_weight=1.0)
            best_rel = max(scored, key=lambda x: x[0])[1]
            tac_mech += int(best_rel == rel)
        print("[rare] %s: action_acc=%.4f rare_action_recall=%.4f "
              "rare_target_recall=%.4f dmg_target_recall=%.4f "
              "mech_action_recall=%.4f mech_target_recall=%.4f "
              "tactical_target_recall=%.4f tactical_mech_target_recall=%.4f "
              "(rare_n=%d dmg_n=%d mech_n=%d)" % (
                  os.path.basename(path), acc, rare_act / nr,
                  rare_tgt / nr, rare_tgt_dmg / max(1, dmg_cnt),
                  mech_act / nm, mech_tgt / nm,
                  tac_tgt / nr, tac_mech / nm,
                  len(rare), dmg_cnt, len(mech_keys)))


if __name__ == "__main__":
    main()
