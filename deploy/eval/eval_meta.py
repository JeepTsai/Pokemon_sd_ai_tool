#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""eval_meta.py — 以 OTS meta 隊伍池做可重現 ONNX 對戰評估。

用法：
    python deploy/eval/eval_meta.py --a model_a.onnx [--b model_b.onnx] \
        --pool data/static/meta_teams_ots.json --matchups 50 --ots 1

- 隊伍池由 `data/scripts/build_meta_team_pool.py` 從 OTS replay showteam 產出。
- 每場 matchup 隨機抽兩隊（可同隊？避免同隊：抽到同隊就重抽）、各抽 2 隻首發
  （lead）與 seed，並以 A/B 各持一隊、先後手各一場（2 games/matchup）
  對稱化以降低隊伍/側別偏差。
- greedy policy、`sim.legal_actions` 精確遮罩、擊倒替補由仿真器處理。
- 預設 --b 省略時對手為合法隨機 baseline。
"""
from __future__ import annotations

import argparse
import csv
import json
import os
import sys

import numpy as np

REPO = os.path.abspath(os.path.join(os.path.dirname(__file__),
                                    os.pardir, os.pardir))
if REPO not in sys.path:
    sys.path.insert(0, REPO)

import onnxruntime as ort  # noqa: E402
from bindings import JointChoice, MonConfig, Sim, TEAM_SIZE  # noqa: E402
from bindings.sim import JOINT_MOVE, JOINT_NONE, JOINT_SWITCH  # noqa: E402

EXPLICIT_TARGET_CLASSES = {
    "normal", "any", "adjacentfoe", "randomnormal",
    "adjacentally", "adjacentallyorself",
}


def load_move_targets():
    out = {}
    path = os.path.join(REPO, "data", "static", "moves.csv")
    with open(path, encoding="utf-8", newline="") as fp:
        for row in csv.DictReader(fp):
            out[int(row["move_id"])] = row["target"]
    return out


def mon_move_id(mon, slot):
    if int(mon.transformed):
        return int(mon.trans_moves[slot])
    return int(mon.cfg.moves[slot])


def legal_classes(mask, slot):
    lc = []
    mm = int(mask.move_mask[slot])
    for k in range(4):
        if mm & (1 << k):
            lc.append(k)
    sm = int(mask.switch_mask[slot])
    for k in range(6):
        if sm & (1 << k):
            lc.append(4 + k)
    return lc


def _damage_target_score(sim, st, side, slot, move_slot, ts, tslot):
    """1-ply 精確傷害代理分數（C damage_preview；僅用於 OTS 重排目標）。"""
    p = sim.damage_preview(st, side, slot, move_slot, ts, tslot)
    if p is None:
        return None
    if not (int(p.flags) & 0x04):   # PREVIEW_FLAG_DAMAGING
        return None
    if int(p.flags) & 0x01:         # IMMUNE
        return 0.0
    ti = int(st.active_slots[ts][tslot])
    hp = max(1, int(st.mons[ts][ti].hp))
    hit = float(p.hit_pct) / 100.0
    frac = float(p.dmg_mean) / float(hp)
    capped = min(frac, 1.0)
    over = max(frac - 1.0, 0.0)
    guaranteed = 1.0 if int(p.dmg_min) >= hp else 0.0
    # 溢出（overkill）飽和懲罰避免把大砲浪費在殘血目標
    return hit * (capped + 0.25 * guaranteed) - 0.10 * (over / (1.0 + over))


def pick_target(sim, st, side, slot, move_slot, move_id, target_logits,
                move_targets, rng, greedy=True, is_ots=True,
                target_mode="model", damage_weight=2.0):
    cls = move_targets.get(move_id, "")
    if cls not in EXPLICIT_TARGET_CLASSES:
        return 0xFF, 0xFF
    cands = [(side, 0, 0), (side, 1, 1),
             (1 - side, 0, 2), (1 - side, 1, 3)]
    valid = []
    for ts, tslot, rel in cands:
        ti = int(st.active_slots[ts][tslot])
        if ti >= 0 and int(st.mons[ts][ti].hp) > 0:
            valid.append((rel, ts, tslot))
    if not valid:
        return 0xFF, 0xFF
    if greedy and target_mode != "model" and is_ots and \
            cls not in ("adjacentally", "adjacentallyorself"):
        scored = []
        for rel, ts, tslot in valid:
            ds = _damage_target_score(sim, st, side, slot, move_slot,
                                      ts, tslot)
            if ds is None:
                scored = []
                break
            if target_mode == "damage":
                score = ds
            else:   # blend
                score = float(target_logits[rel]) + damage_weight * ds
            scored.append((score, rel, ts, tslot))
        if scored:
            best = max(scored, key=lambda x: x[0])
            return best[2], best[3]
    if greedy:
        best = max(valid, key=lambda x: float(target_logits[x[0]]))
    else:
        probs = np.array([float(target_logits[x[0]]) for x in valid])
        probs = np.exp(probs - probs.max())
        probs /= probs.sum()
        best = valid[int(rng.choice(len(valid), p=probs))]
    return best[1], best[2]


def _move_action_damage_score(sim, st, side, slot, move_slot, move_id,
                              move_targets):
    """OTS move 候選的 1-ply 傷害分數（最佳敵方 active 目標；非攻擊/友方=0）。"""
    cls = move_targets.get(move_id, "")
    if cls in ("adjacentally", "adjacentallyorself"):
        return 0.0
    enemy = 1 - side
    best = None
    for d in range(2):
        di = int(st.active_slots[enemy][d])
        if di < 0 or int(st.mons[enemy][di].hp) == 0:
            continue
        ds = _damage_target_score(sim, st, side, slot, move_slot, enemy, d)
        if ds is None:
            continue
        if best is None or ds > best:
            best = ds
    return 0.0 if best is None else float(best)


def choose_policy(sim, st, side, sess, is_ots, move_targets, rng,
                  greedy=True, switch_bias=0.0, target_mode="model",
                  damage_weight=2.0, action_damage_weight=0.0):
    ids, floats = sim.encode(st, perspective=side, is_ots=bool(is_ots))
    feeds = {
        "ids": ids.astype(np.int64)[None, :],
        "floats": floats.astype(np.float32)[None, :],
        "is_ots": np.array([1 if is_ots else 0], dtype=np.int64),
    }
    # sess 可為單一 session 或 session list（多模型 logits 平均集成）
    sess_list = sess if isinstance(sess, (list, tuple)) else [sess]
    act_acc = None
    tgt_acc = None
    md = None
    for s in sess_list:
        sfeeds = feeds
        if any(i.name == "move_damage" for i in s.get_inputs()):
            if md is None:
                md = sim.move_damage_features(st, side, bool(is_ots))
            sfeeds = dict(feeds)
            sfeeds["move_damage"] = md[None, ...]
        outs = s.run(None, sfeeds)
        a = outs[0][0].astype(np.float32)
        t = outs[1][0].astype(np.float32)
        act_acc = a if act_acc is None else act_acc + a
        tgt_acc = t if tgt_acc is None else tgt_acc + t
    act_logits = act_acc / len(sess_list)
    tgt_logits = tgt_acc / len(sess_list)
    if switch_bias:
        act_logits = act_logits + np.array(
            [0.0, 0.0, 0.0, 0.0, switch_bias, switch_bias, switch_bias,
             switch_bias, switch_bias, switch_bias], dtype=act_logits.dtype)
    mask = sim.legal_actions(st, side)
    acts = []
    for slot in range(2):
        ti = int(st.active_slots[side][slot])
        lc = legal_classes(mask, slot)
        act = {"kind": JOINT_NONE, "move_slot": 0, "target_side": 0xFF,
               "target_slot": 0xFF, "mega": 0, "tera": 0,
               "switch_team_idx": 0}
        if ti < 0 or not lc:
            acts.append(act)
            continue
        if greedy and action_damage_weight and is_ots:
            scores = {}
            for c in lc:
                s = float(act_logits[slot, c])
                if c < 4:
                    mid_c = mon_move_id(st.mons[side][ti], c)
                    ds = _move_action_damage_score(
                        sim, st, side, slot, c, mid_c, move_targets)
                    s += action_damage_weight * ds
                scores[c] = s
            chosen = max(lc, key=lambda c: scores[c])
        elif greedy:
            chosen = max(lc, key=lambda c: float(act_logits[slot, c]))
        else:
            logits = np.array([float(act_logits[slot, c]) for c in lc])
            p = np.exp(logits - logits.max())
            p /= p.sum()
            chosen = lc[int(rng.choice(len(lc), p=p))]
        if chosen < 4:
            act["kind"] = JOINT_MOVE
            act["move_slot"] = chosen
            mid = mon_move_id(st.mons[side][ti], chosen)
            ts, tslot = pick_target(
                sim, st, side, slot, chosen, mid, tgt_logits[slot],
                move_targets, rng, greedy, is_ots=is_ots,
                target_mode=target_mode, damage_weight=damage_weight)
            act["target_side"] = ts
            act["target_slot"] = tslot
        else:
            act["kind"] = JOINT_SWITCH
            act["switch_team_idx"] = chosen - 4
        acts.append(act)
    return acts


def choose_random(sim, st, side, move_targets, rng):
    mask = sim.legal_actions(st, side)
    acts = []
    for slot in range(2):
        ti = int(st.active_slots[side][slot])
        lc = legal_classes(mask, slot)
        act = {"kind": JOINT_NONE, "move_slot": 0, "target_side": 0xFF,
               "target_slot": 0xFF, "mega": 0, "tera": 0,
               "switch_team_idx": 0}
        if ti < 0 or not lc:
            acts.append(act)
            continue
        chosen = int(rng.choice(lc))
        if chosen < 4:
            act["kind"] = JOINT_MOVE
            act["move_slot"] = chosen
            mid = mon_move_id(st.mons[side][ti], chosen)
            ts, tslot = pick_target(
                sim, st, side, slot, chosen, mid,
                np.zeros(4), move_targets, rng, greedy=False,
                target_mode="model")
            act["target_side"] = ts
            act["target_slot"] = tslot
        else:
            act["kind"] = JOINT_SWITCH
            act["switch_team_idx"] = chosen - 4
        acts.append(act)
    return acts


def fill_choice(choice, acts_by_side):
    for side in (0, 1):
        for slot in (0, 1):
            a = acts_by_side[side][slot]
            ja = choice.act[side][slot]
            ja.kind = int(a["kind"])
            ja.move_slot = int(a["move_slot"])
            ja.target_side = int(a["target_side"])
            ja.target_slot = int(a["target_slot"])
            ja.mega = int(a["mega"])
            ja.tera = int(a["tera"])
            ja.switch_team_idx = int(a["switch_team_idx"])
    return choice


def handle_replacements(sim, st, rng):
    reps = []
    for side in (0, 1):
        a0, a1 = int(st.active_slots[side][0]), int(st.active_slots[side][1])
        for slot in (0, 1):
            ti = int(st.active_slots[side][slot])
            if ti < 0:
                continue
            mon = st.mons[side][ti]
            if int(mon.hp) == 0 or ((int(mon.volatile_flags) >> 63) & 1):
                bench = [t for t in range(6)
                         if t not in (a0, a1)
                         and int(st.mons[side][t].cfg.species_id) != 0
                         and int(st.mons[side][t].hp) > 0]
                if bench:
                    reps.append((side, slot, int(rng.choice(bench))))
    applied = False
    for side, slot, idx in reps:
        rc = sim.replace_apply(st, side, slot, idx)
        if rc == 0:
            applied = True
    if applied:
        sim.replace_commit(st)


def team_to_cfgs(team_dicts):
    out = []
    for d in team_dicts:
        m = MonConfig()
        m.species_id = int(d["species_id"])
        m.forme_id = int(d["forme_id"])
        m.item_id = int(d["item_id"])
        m.ability_id = int(d["ability_id"])
        for i, mv in enumerate(list(d["moves"])[:4]):
            m.moves[i] = int(mv)
        m.level = int(d["level"])
        for i in range(6):
            m.evs[i] = int(d["evs"][i])
            m.ivs[i] = int(d["ivs"][i])
        m.nature_id = int(d["nature_id"])
        m.tera_type = int(d["tera_type"])
        m.happiness = int(d["happiness"])
        m.gender = int(d["gender"])
        out.append(m)
    while len(out) < TEAM_SIZE:
        out.append(MonConfig())
    return out


def run_game(sim, team_a, team_b, leads, seed, sess_by_side, is_ots,
             move_targets, rng, bias_by_side=(0.0, 0.0),
             target_mode_by_side=("model", "model"),
             damage_weight_by_side=(2.0, 2.0),
             action_weight_by_side=(0.0, 0.0), max_turns=80):
    st = sim.reset(team_a, team_b, tuple(leads), seed=seed)
    for _turn in range(max_turns):
        if int(st.game_over) != 0:
            break
        acts = {}
        for side in (0, 1):
            sess = sess_by_side[side]
            if sess is None:
                acts[side] = choose_random(sim, st, side, move_targets, rng)
            else:
                acts[side] = choose_policy(
                    sim, st, side, sess, is_ots, move_targets, rng,
                    greedy=True, switch_bias=float(bias_by_side[side]),
                    target_mode=target_mode_by_side[side],
                    damage_weight=float(damage_weight_by_side[side]),
                    action_damage_weight=float(action_weight_by_side[side]))
        ch = JointChoice()
        fill_choice(ch, acts)
        rc = sim.step(st, ch)
        if rc != 0:
            rc = sim.step(st, sim.default_choice(JOINT_NONE))
            if rc != 0:
                break
        handle_replacements(sim, st, rng)
    if int(st.game_over) == 0:
        return -1
    return int(st.winner)


def _team_sig(team_dicts):
    return tuple(sorted((
        int(d["species_id"]), int(d["item_id"]), int(d["ability_id"]),
        tuple(sorted(int(x) for x in d["moves"] if int(x) > 0)),
    ) for d in team_dicts))


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--a", required=True,
                    help="model A ONNX；逗號分隔多檔＝logits 平均集成")
    ap.add_argument("--b", default=None,
                    help="model B ONNX（逗號分隔＝集成；省略＝合法隨機）")
    ap.add_argument("--pool", default=os.path.join(
        REPO, "data", "static", "meta_teams_ots.json"))
    ap.add_argument("--matchups", type=int, default=30)
    ap.add_argument("--ots", type=int, default=1)
    ap.add_argument("--seed", type=int, default=777)
    ap.add_argument("--a-bias", type=float, default=0.0,
                    help="model A switch logits (classes 4..9) 加值")
    ap.add_argument("--b-bias", type=float, default=0.0,
                    help="model B switch logits 加值")
    ap.add_argument("--a-target-mode", default="model",
                    choices=("model", "damage", "blend"),
                    help="A 的目標選擇：model=target_head；damage=1-ply "
                         "C damage_preview；blend=logit+w*damage（OTS only）")
    ap.add_argument("--b-target-mode", default="model",
                    choices=("model", "damage", "blend"))
    ap.add_argument("--a-damage-weight", type=float, default=2.0)
    ap.add_argument("--b-damage-weight", type=float, default=2.0)
    ap.add_argument("--a-action-weight", type=float, default=0.0,
                    help="OTS move 候選 logit 加 action_weight×傷害分數")
    ap.add_argument("--b-action-weight", type=float, default=0.0)
    args = ap.parse_args()
    with open(args.pool, encoding="utf-8") as fp:
        pool = json.load(fp)["teams"]
    # 去除同隊重複簽名
    uniq = []
    seen = set()
    for t in pool:
        s = _team_sig(t)
        if s in seen:
            continue
        seen.add(s)
        uniq.append(t)
    pool = uniq
    cfgs = [team_to_cfgs(t) for t in pool]
    print(f"[eval_meta] pool teams={len(pool)} matchups={args.matchups} "
          f"ots={args.ots}", flush=True)
    sa = [ort.InferenceSession(p.strip(),
                               providers=["CPUExecutionProvider"])
          for p in args.a.split(",") if p.strip()]
    sb = ([ort.InferenceSession(p.strip(),
                                providers=["CPUExecutionProvider"])
           for p in args.b.split(",") if p.strip()] if args.b else None)
    mt = load_move_targets()
    rng = np.random.RandomState(args.seed)
    a_wins = b_wins = draws = 0
    a_wins_ots = a_wins_cts = 0
    n_ots = n_cts = 0
    total_turns = 0
    with Sim() as sim:
        for mi in range(args.matchups):
            ia = int(rng.randint(len(pool)))
            ib = int(rng.randint(len(pool) - 1))
            if ib >= ia:
                ib += 1
            ta, tb = cfgs[ia], cfgs[ib]
            lead_a = rng.permutation(6)[:2].tolist()
            lead_b = rng.permutation(6)[:2].tolist()
            seed = int((args.seed * 1000003 + mi * 7919 + args.ots * 104729)
                       & 0xFFFFFFFF)
            # 四場對稱（隊伍 × 側別 2×2）：
            #  1) A 持 ta 在 side0 vs B 持 tb side1
            #  2) B 持 tb 在 side0 vs A 持 ta side1
            #  3) A 持 tb 在 side0 vs B 持 ta side1
            #  4) B 持 ta 在 side0 vs A 持 tb side1
            # 無模型 B（對隨機）時 A 固定 side0，改以兩種隊伍各打一場。
            configs = []
            for team_a_side0, a_side in ((True, 0), (True, 1),
                                         (False, 0), (False, 1)):
                if team_a_side0:
                    t0, t1 = ta, tb
                    leads = [lead_a[0], lead_a[1], lead_b[0], lead_b[1]]
                else:
                    t0, t1 = tb, ta
                    leads = [lead_b[0], lead_b[1], lead_a[0], lead_a[1]]
                if sb is None:
                    if a_side == 1:
                        continue
                    sess_by_side = {0: sa, 1: None}
                    a_side_eff = 0
                    biases = (args.a_bias, args.b_bias)
                    tmodes = (args.a_target_mode, "model")
                    tweights = (args.a_damage_weight,
                                args.b_damage_weight)
                    aweights = (args.a_action_weight,
                                args.b_action_weight)
                elif a_side == 0:
                    sess_by_side = {0: sa, 1: sb}
                    a_side_eff = 0
                    biases = (args.a_bias, args.b_bias)
                    tmodes = (args.a_target_mode, args.b_target_mode)
                    tweights = (args.a_damage_weight,
                                args.b_damage_weight)
                    aweights = (args.a_action_weight,
                                args.b_action_weight)
                else:
                    sess_by_side = {0: sb, 1: sa}
                    a_side_eff = 1
                    biases = (args.b_bias, args.a_bias)
                    tmodes = (args.b_target_mode, args.a_target_mode)
                    tweights = (args.b_damage_weight,
                                args.a_damage_weight)
                    aweights = (args.b_action_weight,
                                args.a_action_weight)
                configs.append((t0, t1, leads, sess_by_side, a_side_eff,
                                biases, tmodes, tweights, aweights))
            for (t0, t1, leads, sess_by_side, a_side, biases,
                 tmodes, tweights, aweights) in configs:
                w = run_game(sim, t0, t1, leads, seed, sess_by_side,
                             bool(args.ots), mt, rng,
                             bias_by_side=biases,
                             target_mode_by_side=tmodes,
                             damage_weight_by_side=tweights,
                             action_weight_by_side=aweights)
                if w == -1:
                    draws += 1
                elif w == a_side:
                    a_wins += 1
                else:
                    b_wins += 1
    total = a_wins + b_wins + draws
    print(json.dumps({
        "a_wins": a_wins, "b_wins": b_wins, "draws": draws,
        "games": total, "a_win_rate": a_wins / max(1, total),
        "matchups": args.matchups, "ots": bool(args.ots),
        "pool_teams": len(pool),
    }, ensure_ascii=False), flush=True)


if __name__ == "__main__":
    main()
