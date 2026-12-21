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
import types

import numpy as np

REPO = os.path.abspath(os.path.join(os.path.dirname(__file__),
                                    os.pardir, os.pardir))
for _p in (REPO, os.path.join(REPO, "data", "scripts"),
           os.path.join(REPO, "deploy", "inference")):
    if _p not in sys.path:
        sys.path.insert(0, _p)

import cts_move_prior as cts_prior  # noqa: E402
from mega_prior import mega_prior_prob  # noqa: E402
import replay_to_sim as r2s  # noqa: E402
import onnxruntime as ort  # noqa: E402
from bindings import JointChoice, MonConfig, Sim, TEAM_SIZE  # noqa: E402
from bindings.sim import JOINT_MOVE, JOINT_NONE, JOINT_SWITCH  # noqa: E402
from policy import (  # noqa: E402
    FAKE_OUT_MOVE_ID, ABILITY_INNER_FOCUS, ITEM_COVERT_CLOAK,
    action_scores_with_heuristics, obs_target_threat_score, obs_type_eff,
    select_mega_slots,
)

EXPLICIT_TARGET_CLASSES = {
    "normal", "any", "adjacentfoe", "randomnormal",
    "adjacentally", "adjacentallyorself",
}


def load_move_targets():
    out = {}
    path = os.path.join(REPO, "data", "static", "moves.csv")
    with open(path, encoding="utf-8", newline="") as fp:
        for row in csv.DictReader(fp):
            out[int(row["move_id"])] = (row.get("target") or "").strip().lower()
    return out


_TYPE_NAMES = [
    "normal", "fire", "water", "electric", "grass", "ice", "fighting",
    "poison", "ground", "flying", "psychic", "bug", "rock", "ghost",
    "dragon", "dark", "steel", "fairy", "stellar",
]
_OBS_TABLES = None


def _load_obs_tables():
    """moves.csv + showdown_dex type chart（供 CTS 觀察值版傷害估計）。"""
    global _OBS_TABLES
    if _OBS_TABLES is not None:
        return _OBS_TABLES
    tidx = {n: i for i, n in enumerate(_TYPE_NAMES)}
    moves = {}
    path = os.path.join(REPO, "data", "static", "moves.csv")
    with open(path, encoding="utf-8", newline="") as fp:
        for row in csv.DictReader(fp):
            try:
                mid = int(row["move_id"])
            except Exception:
                continue
            cat = (row.get("category") or "").strip().lower()
            category = 0 if cat == "physical" else (
                1 if cat == "special" else 2)
            try:
                bp = float(row.get("base_power") or 0)
            except ValueError:
                bp = 0.0
            try:
                acc = float(row.get("accuracy") or 0)
            except ValueError:
                acc = 0.0
            moves[mid] = (
                tidx.get((row.get("type") or "").strip().lower(), 19),
                category, bp, acc)
    chart = np.ones((21, 21), dtype=np.float32)
    dex_path = os.path.join(REPO, "data", "raw", "showdown_dex.json")
    with open(dex_path, encoding="utf-8") as fp:
        data = json.load(fp)
    mp = {0: 1.0, 1: 2.0, 2: 0.5, 3: 0.0}
    tids = {str(t.get("name", "")).lower(): int(t.get("id", i))
            for i, t in enumerate(data.get("types", []))}
    for def_t, row in (data.get("type_chart") or {}).items():
        di = tids.get(def_t.lower(), tidx.get(def_t.lower()))
        if di is None:
            continue
        for atk_t, v in row.items():
            ai = tids.get(atk_t.lower(), tidx.get(atk_t.lower()))
            if ai is None:
                continue
            chart[di, ai] = mp.get(int(v), 1.0)
    _OBS_TABLES = (moves, chart)
    return _OBS_TABLES


def _stage_mult(boost):
    b = max(-6, min(6, int(boost)))
    return (2.0 + b) / 2.0 if b >= 0 else 2.0 / (2.0 - b)


def _obs_active_index(ids, side, tside, tslot):
    base = 0 if tside == side else 6
    for m in range(6):
        idx = (base + m) * 17
        if int(ids[idx + 12]) == tslot:
            return base + m
    return -1


def _obs_damage_target_score(ids, floats, side, slot, move_slot,
                             tside, tslot):
    """只用 encode 觀測（CTS 遮罩後）估目標傷害分數；不洩漏未揭示配置。"""
    moves, chart = _load_obs_tables()
    am = _obs_active_index(ids, side, side, slot)
    tm = _obs_active_index(ids, side, tside, tslot)
    if am < 0 or tm < 0:
        return None
    mid = int(ids[am * 17 + 5 + move_slot])
    if mid <= 0 or mid not in moves:
        return None
    mtype, cat, bp, acc = moves[mid]
    if cat == 2 or bp <= 0:
        return None
    tbase = tm * 28
    hp_ratio = float(floats[tbase + 0])
    max_hp = float(floats[tbase + 1])
    hp = max(1.0, hp_ratio * max_hp)
    if hp_ratio <= 0.0:
        return None
    t0 = int(ids[tm * 17 + 15])
    t1 = int(ids[tm * 17 + 16])
    eff = 1.0
    if 0 <= t0 < 19:
        eff *= float(chart[t0, mtype])
    if 0 <= t1 < 19:
        eff *= float(chart[t1, mtype])
    if eff == 0.0:
        return 0.0
    a0 = int(ids[am * 17 + 15])
    a1 = int(ids[am * 17 + 16])
    stab = 1.5 if mtype in (a0, a1) else 1.0
    abase = am * 28
    if cat == 0:
        atk = float(floats[abase + 3]) * _stage_mult(floats[abase + 8])
        df = float(floats[tbase + 4]) * _stage_mult(floats[tbase + 9])
    else:
        atk = float(floats[abase + 5]) * _stage_mult(floats[abase + 10])
        df = float(floats[tbase + 6]) * _stage_mult(floats[tbase + 11])
    df = max(1.0, df)
    dmg = ((22.0 * bp * atk / df) / 50.0 + 2.0) * stab * eff
    hit = 1.0 if acc <= 0 else min(acc, 100.0) / 100.0
    frac = dmg / hp
    capped = min(frac, 1.0)
    over = max(frac - 1.0, 0.0)
    guaranteed = 1.0 if frac >= 1.0 else 0.0
    return hit * (capped + 0.25 * guaranteed) - 0.10 * (over / (1.0 + over))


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
                target_mode="model", damage_weight=2.0,
                obs_ids=None, obs_floats=None):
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
    use_c = target_mode in ("damage", "blend") and is_ots
    use_obs = target_mode == "obs_blend" and obs_ids is not None
    if greedy and (use_c or use_obs) and \
            cls not in ("adjacentally", "adjacentallyorself"):
        scored = []
        for rel, ts, tslot in valid:
            if use_c:
                ds = _damage_target_score(sim, st, side, slot, move_slot,
                                          ts, tslot)
            else:
                ds = _obs_damage_target_score(
                    obs_ids, obs_floats, side, slot, move_slot, ts, tslot)
            if ds is None:
                scored = []
                break
            if use_obs and int(move_id) == FAKE_OUT_MOVE_ID:
                from policy import _obs_active_index
                tm = _obs_active_index(obs_ids, side, ts, tslot)
                eff = obs_type_eff(obs_ids, side, ts, tslot, 0)
                if tm < 0 or eff == 0.0:
                    score = -1e9
                else:
                    ab_id = int(obs_ids[tm * 17 + 2])
                    item_id = int(obs_ids[tm * 17 + 3])
                    immune = (ab_id == ABILITY_INNER_FOCUS
                              or item_id == ITEM_COVERT_CLOAK)
                    threat = obs_target_threat_score(
                        obs_ids, obs_floats, side, ts, tslot)
                    if immune:
                        score = float(target_logits[rel]) + 0.35 * ds
                    else:
                        score = (float(target_logits[rel])
                                 + 2.0 * threat
                                 + (0.5 if threat >= 1.0 else 0.0)
                                 + 0.35 * ds)
            elif target_mode == "damage":
                score = ds
            else:   # blend / obs_blend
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
                  damage_weight=2.0, action_damage_weight=0.0,
                  mega_mode="off", mega_threshold=-2.0):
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
    mega_acc = None
    ma_acc = None
    md = None
    fp = None
    for s in sess_list:
        sfeeds = feeds
        names = {i.name for i in s.get_inputs()}
        if "move_damage" in names:
            if md is None:
                md = sim.move_damage_features(st, side, bool(is_ots))
            sfeeds = dict(sfeeds)
            sfeeds["move_damage"] = md[None, ...]
        if "foe_prior" in names:
            if fp is None:
                fp = cts_prior.foe_prior_features_from_state(st, side)
            sfeeds = dict(sfeeds)
            sfeeds["foe_prior"] = fp[None, ...]
        outs = s.run(None, sfeeds)
        a = outs[0][0].astype(np.float32)
        t = outs[1][0].astype(np.float32)
        m = outs[2][0].astype(np.float32)
        o_names = [o.name for o in s.get_outputs()]
        ma = (outs[o_names.index("mega_action")][0].astype(np.float32)
              if "mega_action" in o_names else None)
        act_acc = a if act_acc is None else act_acc + a
        tgt_acc = t if tgt_acc is None else tgt_acc + t
        mega_acc = m if mega_acc is None else mega_acc + m
        if ma is not None:
            ma_acc = ma if ma_acc is None else ma_acc + ma
    act_logits = act_acc / len(sess_list)
    tgt_logits = tgt_acc / len(sess_list)
    mega_logits = mega_acc / len(sess_list)
    mega_action_logits = (ma_acc / len(sess_list)
                          if ma_acc is not None else None)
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
        h_scores = action_scores_with_heuristics(
            None, sim, st, side, slot, lc, act_logits[slot], ids, floats)
        if greedy and action_damage_weight and is_ots:
            scores = {}
            for c in lc:
                s = h_scores[int(c)]
                if c < 4:
                    mid_c = mon_move_id(st.mons[side][ti], c)
                    ds = _move_action_damage_score(
                        sim, st, side, slot, c, mid_c, move_targets)
                    s += action_damage_weight * ds
                scores[c] = s
            chosen = max(lc, key=lambda c: scores[c])
        elif greedy:
            chosen = max(lc, key=lambda c: h_scores[int(c)])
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
                target_mode=target_mode, damage_weight=damage_weight,
                obs_ids=ids, obs_floats=floats)
            act["target_side"] = ts
            act["target_slot"] = tslot
        else:
            act["kind"] = JOINT_SWITCH
            act["switch_team_idx"] = chosen - 4
        acts.append(act)
    classes = [
        (int(acts[s]["move_slot"]) if acts[s]["kind"] == JOINT_MOVE else None)
        for s in range(2)
    ]
    eligible = {s for s in (0, 1)
                if ((int(mask.mega_mask) >> s) & 1) != 0}
    pol_adapter = types.SimpleNamespace(
        mega_mode=mega_mode, mega_threshold=mega_threshold,
        mega_prob_threshold=0.5)
    megas = select_mega_slots(
        pol_adapter, sim, st, side, classes, eligible, mega_logits,
        mega_action_logits, ids, floats)
    for slot, flag in megas.items():
        if flag:
            acts[slot]["mega"] = 1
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


def apply_stat_points(team_dicts, tables, infer=True):
    """Champions Stat Points 評估：meta pool evs 全 0 → 依 species/nature 推估
    （與 build_bc_dataset --infer-stat-points / client 相同啟發式）。"""
    out = []
    for d in team_dicts:
        nd = dict(d)
        evs = nd.get("evs")
        if infer and (not evs or sum(int(x) for x in evs) == 0):
            nd["evs"] = r2s.infer_stat_points(
                int(nd["species_id"]), int(nd.get("forme_id", 0)),
                int(nd.get("nature_id", 0)), tables)
        nd["ivs"] = [31] * 6
        out.append(nd)
    return out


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
             action_weight_by_side=(0.0, 0.0),
             mega_mode_by_side=("off", "off"),
             mega_threshold_by_side=(-2.0, -2.0), max_turns=80):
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
                    action_damage_weight=float(action_weight_by_side[side]),
                    mega_mode=mega_mode_by_side[side],
                    mega_threshold=float(mega_threshold_by_side[side]))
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
                    choices=("model", "damage", "blend", "obs_blend"),
                    help="A 的目標選擇：model=target_head；damage/blend=1-ply "
                         "C damage_preview（OTS）；obs_blend=只用 encode "
                         "可見資訊估傷害（OTS/CTS 皆可用）")
    ap.add_argument("--b-target-mode", default="model",
                    choices=("model", "damage", "blend", "obs_blend"))
    ap.add_argument("--a-damage-weight", type=float, default=2.0)
    ap.add_argument("--b-damage-weight", type=float, default=2.0)
    ap.add_argument("--a-action-weight", type=float, default=0.0,
                    help="OTS move 候選 logit 加 action_weight×傷害分數")
    ap.add_argument("--b-action-weight", type=float, default=0.0)
    ap.add_argument("--a-mega-mode", default="off",
                    choices=("off", "always", "head", "prior", "action"),
                    help="A 的 Mega 宣告：off/always/head/prior/action"
                         "（action=action-conditioned mega head）")
    ap.add_argument("--b-mega-mode", default="off",
                    choices=("off", "always", "head", "prior", "action"))
    ap.add_argument("--a-mega-threshold", type=float, default=-2.0)
    ap.add_argument("--b-mega-threshold", type=float, default=-2.0)
    ap.add_argument("--stat-points", default="zero",
                    choices=("zero", "infer"),
                    help="meta pool Stat Points：zero=沿用 pool evs=0；"
                         "infer=依 species/nature 推估 32/32/2（實戰近似）")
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
    if args.stat_points == "infer":
        _sp_tables = r2s.StaticTables()
        pool = [apply_stat_points(t, _sp_tables, infer=True) for t in pool]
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
                    mmodes = (args.a_mega_mode, "off")
                    mthresh = (args.a_mega_threshold,
                               args.b_mega_threshold)
                elif a_side == 0:
                    sess_by_side = {0: sa, 1: sb}
                    a_side_eff = 0
                    biases = (args.a_bias, args.b_bias)
                    tmodes = (args.a_target_mode, args.b_target_mode)
                    tweights = (args.a_damage_weight,
                                args.b_damage_weight)
                    aweights = (args.a_action_weight,
                                args.b_action_weight)
                    mmodes = (args.a_mega_mode, args.b_mega_mode)
                    mthresh = (args.a_mega_threshold,
                               args.b_mega_threshold)
                else:
                    sess_by_side = {0: sb, 1: sa}
                    a_side_eff = 1
                    biases = (args.b_bias, args.a_bias)
                    tmodes = (args.b_target_mode, args.a_target_mode)
                    tweights = (args.b_damage_weight,
                                args.a_damage_weight)
                    aweights = (args.b_action_weight,
                                args.a_action_weight)
                    mmodes = (args.b_mega_mode, args.a_mega_mode)
                    mthresh = (args.b_mega_threshold,
                               args.a_mega_threshold)
                configs.append((t0, t1, leads, sess_by_side, a_side_eff,
                                biases, tmodes, tweights, aweights,
                                mmodes, mthresh))
            for (t0, t1, leads, sess_by_side, a_side, biases,
                 tmodes, tweights, aweights, mmodes, mthresh) in configs:
                w = run_game(sim, t0, t1, leads, seed, sess_by_side,
                             bool(args.ots), mt, rng,
                             bias_by_side=biases,
                             target_mode_by_side=tmodes,
                             damage_weight_by_side=tweights,
                             action_weight_by_side=aweights,
                             mega_mode_by_side=mmodes,
                             mega_threshold_by_side=mthresh)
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
