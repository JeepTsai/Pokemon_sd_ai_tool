#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""policy.py — 正式推論策略模組（ONNX＋C 模擬器＋obs_blend 目標重排搜尋）。

提供可重用 `OnnxPolicy`：輸入 v27 系列 ONNX（可多模型 logits 平均），對每個
決策點輸出雙打兩槽 action dict；支援 OTS/CTS、`obs_blend` 1-ply 目標重排
（只用 sim.encode 可見觀測＋moves.csv/typechart，不洩漏 CTS 未揭示配置）。

用法：
    with Sim() as sim:
        pol = OnnxPolicy(["deploy/onnx/reg_md_v27.onnx"], is_ots=True)
        acts = pol.choose_actions(sim, state, side=0, rng)
        # 轉入 JointChoice 見 eval_meta.fill_choice 或自行填欄位
"""
from __future__ import annotations

import csv
import json
import os

import numpy as np

REPO = os.path.abspath(os.path.join(os.path.dirname(__file__),
                                    os.pardir, os.pardir))
try:
    from bindings.sim import (JOINT_MOVE, JOINT_NONE, JOINT_SWITCH)
except ImportError:  # 允許以 repo root 為 sys.path 匯入
    import sys
    if REPO not in sys.path:
        sys.path.insert(0, REPO)
    from bindings.sim import (JOINT_MOVE, JOINT_NONE, JOINT_SWITCH)
try:
    import cts_move_prior as cts_prior
except ImportError:
    import sys
    if os.path.join(REPO, "data", "scripts") not in sys.path:
        sys.path.insert(0, os.path.join(REPO, "data", "scripts"))
    import cts_move_prior as cts_prior

EXPLICIT_TARGET_CLASSES = {
    "normal", "any", "adjacentfoe", "randomnormal",
    "adjacentally", "adjacentallyorself",
}

_TYPE_NAMES = [
    "normal", "fire", "water", "electric", "grass", "ice", "fighting",
    "poison", "ground", "flying", "psychic", "bug", "rock", "ghost",
    "dragon", "dark", "steel", "fairy", "stellar",
]
_OBS_TABLES = None
_STATIC_TABLES = None
FAKE_OUT_MOVE_ID = 268
ABILITY_INNER_FOCUS = 39
ITEM_COVERT_CLOAK = 529
ABILITY_NO_GUARD = 99
ABILITY_AERILATE = 184
ABILITY_LIQUID_VOICE = 204
ABILITY_ARMOR_TAIL = 296
ABILITY_QUEENLY_MAJESTY = 214
ABILITY_DAZZLING = 219
ABILITY_LEVITATE = 26
ITEM_AIR_BALLOON = 237
HELPING_HAND_MOVE_ID = 286
TERRAIN_PSYCHIC_ID = 3
# encode.h global block starts after 12 mon tokens * 17 ids; field layout
# [weather, weather_turns, terrain, terrain_turns, ...].
_ID_GLOBAL_TERRAIN_OFFSET = 12 * 17 + 2 * 9 + 2


def load_move_targets():
    out = {}
    path = os.path.join(REPO, "data", "static", "moves.csv")
    with open(path, encoding="utf-8", newline="") as fp:
        for row in csv.DictReader(fp):
            out[int(row["move_id"])] = (row.get("target") or "").strip().lower()
    return out


def load_obs_tables():
    """moves.csv + showdown_dex type chart（供 obs_blend 傷害估計）。"""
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


def load_static_tables():
    """species/items/abilities static tables + mega stone -> mega form map."""
    global _STATIC_TABLES
    if _STATIC_TABLES is not None:
        return _STATIC_TABLES
    tidx = {n: i for i, n in enumerate(_TYPE_NAMES)}
    species = {}
    with open(os.path.join(REPO, "data", "static", "species.csv"),
              encoding="utf-8", newline="") as fp:
        for row in csv.DictReader(fp):
            try:
                sid = int(row["species_id"])
                fid = int(row["forme_id"])
            except (KeyError, TypeError, ValueError):
                continue
            types = tuple(tidx.get(t.strip().lower(), 18)
                          for t in (row.get("types") or "").split("/") if t)
            try:
                bs = tuple(int(x) for x in
                           (row.get("base_stats") or "").split("/"))
            except ValueError:
                bs = (0,) * 6
            if len(bs) < 6:
                bs = tuple(bs) + (0,) * (6 - len(bs))
            try:
                abil = tuple(int(x) for x in
                             (row.get("abilities") or "").split("/"))
            except ValueError:
                abil = ()
            species[(sid, fid)] = {
                "name": row.get("name") or "",
                "types": types,
                "base_stats": bs,
                "abilities": abil,
            }
    by_name = {info["name"]: key for key, info in species.items()}
    items = {}
    mega_map = {}
    with open(os.path.join(REPO, "data", "static", "items.csv"),
              encoding="utf-8", newline="") as fp:
        for row in csv.DictReader(fp):
            try:
                iid = int(row["item_id"])
            except (KeyError, TypeError, ValueError):
                continue
            try:
                ms = json.loads(row.get("megaStone") or "{}")
            except (TypeError, ValueError):
                ms = {}
            if not isinstance(ms, dict):
                ms = {}
            items[iid] = {"name": row.get("name") or "", "mega": ms}
            for base_name, mega_name in ms.items():
                bk = by_name.get(base_name)
                mk = by_name.get(mega_name)
                if bk is not None and mk is not None:
                    mega_map[(bk[0], bk[1], iid)] = mk
    abilities = {}
    with open(os.path.join(REPO, "data", "static", "abilities.csv"),
              encoding="utf-8", newline="") as fp:
        for row in csv.DictReader(fp):
            try:
                abilities[int(row["ability_id"])] = row.get("name") or ""
            except (KeyError, TypeError, ValueError):
                pass
    _STATIC_TABLES = {
        "species": species, "items": items, "abilities": abilities,
        "mega_map": mega_map,
    }
    return _STATIC_TABLES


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


def _stage_mult(boost):
    b = max(-6, min(6, int(boost)))
    return (2.0 + b) / 2.0 if b >= 0 else 2.0 / (2.0 - b)


def _obs_active_index(ids, perspective, tside, tslot):
    base = 0 if tside == perspective else 6
    for m in range(6):
        idx = (base + m) * 17
        if int(ids[idx + 12]) == tslot:
            return base + m
    return -1


def _obs_damage_score_generic(ids, floats, perspective,
                              atk_side, atk_slot, move_slot,
                              def_side, def_slot):
    moves, chart = load_obs_tables()
    am = _obs_active_index(ids, perspective, atk_side, atk_slot)
    tm = _obs_active_index(ids, perspective, def_side, def_slot)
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


def obs_damage_target_score(ids, floats, side, slot, move_slot,
                            tside, tslot):
    return _obs_damage_score_generic(
        ids, floats, side, side, slot, move_slot, tside, tslot)


def obs_type_eff(ids, perspective, tside, tslot, mtype):
    moves, chart = load_obs_tables()
    tm = _obs_active_index(ids, perspective, tside, tslot)
    if tm < 0:
        return 0.0
    eff = 1.0
    for off in (15, 16):
        t = int(ids[tm * 17 + off])
        if 0 <= t < chart.shape[0]:
            eff *= float(chart[t, int(mtype)])
    return eff


def _obs_mon_grounded(ids, mon_idx):
    """Best-effort grounded test from visible mon fields (Flying type,
    Levitate, Air Balloon). Unknown fields default to grounded."""
    if mon_idx is None or int(mon_idx) < 0:
        return True
    base = int(mon_idx) * 17
    if int(ids[base + 15]) == 9 or int(ids[base + 16]) == 9:
        return False
    if int(ids[base + 2]) == ABILITY_LEVITATE:
        return False
    if int(ids[base + 3]) == ITEM_AIR_BALLOON:
        return False
    return True


def obs_priority_blocked(ids, perspective, tside, tslot):
    """Generic priority-move blocking for a foe target (Fake Out etc.):
    side-wide Armor Tail / Queenly Majesty / Dazzling, or Psychic Terrain on a
    grounded target."""
    if int(tside) == int(perspective):
        return False
    # Side-wide priority blockers on target side.
    base = 6 if int(tside) != int(perspective) else 0
    for m in range(6):
        idx = (base + m) * 17
        if int(ids[idx + 12]) not in (0, 1) or int(ids[idx]) <= 0:
            continue
        if int(ids[idx + 2]) in (ABILITY_ARMOR_TAIL, ABILITY_QUEENLY_MAJESTY,
                                 ABILITY_DAZZLING):
            return True
    try:
        terrain = int(ids[_ID_GLOBAL_TERRAIN_OFFSET])
    except (IndexError, TypeError, ValueError):
        return False
    if terrain != TERRAIN_PSYCHIC_ID:
        return False
    tm = _obs_active_index(ids, perspective, tside, tslot)
    return _obs_mon_grounded(ids, tm)


def obs_target_threat_score(ids, floats, perspective, as_, aslot):
    """Max estimated damage fraction target (as_/aslot) can deal to our
    active slot 0/1 this turn, using only encoded observation."""
    am = _obs_active_index(ids, perspective, as_, aslot)
    if am < 0:
        return 0.0
    best = 0.0
    for k in range(4):
        mid = int(ids[am * 17 + 5 + k])
        if mid <= 0:
            continue
        for dslot in range(2):
            ds = _obs_damage_score_generic(
                ids, floats, perspective, as_, aslot, k,
                perspective, dslot)
            if ds is not None and ds > best:
                best = float(ds)
    return best


_PROTECT_IDS = None


def load_protect_move_ids():
    """IDs of Protect-family moves (consecutive use fails/gambles)."""
    global _PROTECT_IDS
    if _PROTECT_IDS is not None:
        return _PROTECT_IDS
    wanted = {
        "protect", "detect", "spikyshield", "banefulbunker", "kingsshield",
        "obstruct", "silktrap", "burningbulwark",
    }
    out = set()
    with open(os.path.join(REPO, "data", "static", "moves.csv"),
              encoding="utf-8", newline="") as fp:
        for row in csv.DictReader(fp):
            nm = (row.get("name") or "").lower().replace(" ", "").replace("-", "")
            if nm in wanted:
                try:
                    out.add(int(row["move_id"]))
                except (TypeError, ValueError):
                    pass
    _PROTECT_IDS = out
    return out


def _obs_dmg_frac(moves, chart, mid, att_stats, att_types, att_abil,
                  def_stats, def_types, def_hp):
    if mid <= 0 or mid not in moves:
        return 0.0
    mtype, cat, bp, acc = moves[mid]
    if cat == 2 or bp <= 0:
        return 0.0
    if att_abil == ABILITY_AERILATE and mtype == 0:
        mtype = 9
        bp = bp * 1.2
    eff = 1.0
    for dt in def_types:
        if 0 <= dt < chart.shape[0]:
            eff *= float(chart[dt, mtype])
    if eff == 0.0:
        return 0.0
    stab = 1.5 if mtype in att_types else 1.0
    atk = att_stats[1] if cat == 0 else att_stats[3]
    df = def_stats[2] if cat == 0 else def_stats[4]
    df = max(1.0, df)
    hit = 1.0
    if att_abil != ABILITY_NO_GUARD and acc > 0:
        hit = min(acc, 100.0) / 100.0
    dmg = ((22.0 * bp * atk / df) / 50.0 + 2.0) * stab * eff
    frac = dmg / max(1.0, def_hp)
    capped = min(frac, 1.0)
    over = max(frac - 1.0, 0.0)
    guaranteed = 1.0 if frac >= 1.0 else 0.0
    return hit * (capped + 0.25 * guaranteed) - 0.10 * (over / (1.0 + over))


def obs_switch_in_score(ids, floats, perspective, team_idx):
    """Heuristic value of switching in bench team_idx.

    Instead of rejecting any 4x-weak switch-in absolutely, combine:
      - our offensive pressure vs opponent active slots,
      - opponent's *likely* move (the move that best hits our currently
        remaining active mon, if any) evaluated against the switch-in,
      - a smaller worst-case threat term (unlikely coverage move),
      - speed edge vs opponent active mons.
    This rewards predicting e.g. opponent clicks the move that threatens our
    current active into a backline resist while moving first.
    """
    if team_idx < 0 or team_idx >= 6:
        return -1e9
    moves, chart = load_obs_tables()
    base = team_idx * 17
    fb = team_idx * 28
    if int(ids[base]) == 0:
        return -1e9
    c_stats = [float(floats[fb + 2 + k]) for k in range(6)]
    c_types = [int(ids[base + 15]), int(ids[base + 16])]
    c_types = [t for t in c_types if 0 <= t < 19]
    c_moves = [int(ids[base + 5 + k]) for k in range(4)]
    c_abil = int(ids[base + 2])
    c_hp = max(1.0, float(floats[fb + 1]))
    # Our currently active, still-alive mons (inference for opponent's likely
    # move; at forceSwitch a fainted slot is hp 0 and skipped).
    ally_actives = []
    for slot in (0, 1):
        ai = _obs_active_index(ids, perspective, perspective, slot)
        if ai < 0 or int(ids[ai * 17]) == 0:
            continue
        if float(floats[ai * 28 + 0]) <= 0.0:
            continue
        ab = ai * 17
        afb = ai * 28
        ally_actives.append({
            "stats": [float(floats[afb + 2 + k]) for k in range(6)],
            "types": [int(ids[ab + 15]), int(ids[ab + 16])],
            "hp": max(1.0, float(floats[afb + 1])),
        })
    total_off = 0.0
    total_thr = 0.0
    total_speed = 0.0
    n = 0
    for oslot in (0, 1):
        oi = _obs_active_index(ids, perspective, 1 - perspective, oslot)
        if oi < 0:
            continue
        ob = oi * 17
        ofb = oi * 28
        if int(ids[ob]) == 0 or float(floats[ofb + 0]) <= 0.0:
            continue
        o_types = [int(ids[ob + 15]), int(ids[ob + 16])]
        o_types = [t for t in o_types if 0 <= t < 19]
        o_stats = [float(floats[ofb + 2 + k]) for k in range(6)]
        o_hp = max(1.0, float(floats[ofb + 1]))
        o_abil = int(ids[ob + 2])
        o_moves = [int(ids[ob + 5 + k]) for k in range(4)]
        off = 0.0
        for mid in c_moves:
            off = max(off, _obs_dmg_frac(
                moves, chart, mid, c_stats, c_types, c_abil,
                o_stats, o_types, o_hp))
        worst_thr = 0.0
        for mid in o_moves:
            worst_thr = max(worst_thr, _obs_dmg_frac(
                moves, chart, mid, o_stats, o_types, o_abil,
                c_stats, c_types, c_hp))
        # Opponent's likely move = best move against our remaining active mon.
        likely_thr = worst_thr
        if ally_actives:
            best_ally_dmg = -1.0
            likely_mid = None
            for mid in o_moves:
                if mid <= 0 or mid not in moves:
                    continue
                dmax = 0.0
                for ally in ally_actives:
                    d = _obs_dmg_frac(
                        moves, chart, mid, o_stats, o_types, o_abil,
                        ally["stats"], ally["types"], ally["hp"])
                    if d > dmax:
                        dmax = d
                if dmax > best_ally_dmg:
                    best_ally_dmg = dmax
                    likely_mid = mid
            if likely_mid is not None:
                likely_thr = _obs_dmg_frac(
                    moves, chart, likely_mid, o_stats, o_types, o_abil,
                    c_stats, c_types, c_hp)
        thr_mix = 0.70 * likely_thr + 0.30 * worst_thr
        if c_stats[5] > o_stats[5]:
            speed_edge = 1.0
        elif c_stats[5] < o_stats[5]:
            speed_edge = -1.0
        else:
            speed_edge = 0.0
        total_off += off
        total_thr += thr_mix
        total_speed += speed_edge
        n += 1
    if n == 0:
        return 0.0
    hp_ratio = float(floats[fb + 0])
    return (0.60 * (total_off / n) - 0.75 * (total_thr / n)
            + 0.15 * (total_speed / n) + 0.10 * hp_ratio)


def action_scores_with_heuristics(policy, sim, st, side, slot, legal,
                                  act_logits_row, ids, floats):
    """Adjust action logits for systematic live mistakes without hard bans:
      - switch actions with very negative incoming-matchup score are softened
        (avoids e.g. switching 4x-weak Salamence into Snow Blizzard),
      - Fake Out gets a penalty when opponent Armor Tail is active or all
        opposing active targets are flinch-immune (Ghost/Inner Focus/Covert Cloak).
    """
    ti = int(st.active_slots[side][slot])
    if ti < 0:
        return {int(c): float(act_logits_row[int(c)]) for c in legal}
    mon = st.mons[side][ti]
    armor_tail = False
    any_valid_fo = False
    for oslot in (0, 1):
        oi = _obs_active_index(ids, side, 1 - side, oslot)
        if oi < 0 or int(ids[oi * 17]) == 0:
            continue
        if float(floats[oi * 28 + 0]) <= 0.0:
            continue
        ab = int(ids[oi * 17 + 2])
        it = int(ids[oi * 17 + 3])
        if ab in (ABILITY_ARMOR_TAIL, ABILITY_QUEENLY_MAJESTY,
                  ABILITY_DAZZLING):
            armor_tail = True
        blocked_prio = obs_priority_blocked(ids, side, 1 - side, oslot)
        ghost = obs_type_eff(ids, side, 1 - side, oslot, 0) == 0.0
        immune = (ghost or blocked_prio
                  or ab == ABILITY_INNER_FOCUS
                  or it == ITEM_COVERT_CLOAK)
        if not immune:
            any_valid_fo = True
    fo_useless = armor_tail or (not any_valid_fo)
    out = {}
    for c in legal:
        c = int(c)
        val = float(act_logits_row[c])
        if c >= 4:
            try:
                sw = float(obs_switch_in_score(ids, floats, side, c - 4))
            except Exception:
                sw = 0.0
            if sw < 0.0:
                val += 0.80 * sw
        else:
            mid = int(mon_move_id(mon, c))
            if mid == FAKE_OUT_MOVE_ID and fo_useless:
                val -= 3.0
        out[c] = val
    return out


def _est_mega_stats(cur_stats, cur_base, mega_base, evs):
    out = list(cur_stats)
    for k in range(1, 6):
        raw = float(cur_base[k]) + float(evs[k]) + 20.0
        mult = (float(cur_stats[k]) / raw) if raw > 0 else 1.0
        out[k] = round((float(mega_base[k]) + float(evs[k]) + 20.0)
                       * mult, 2)
    return out


def _form_offense_score(ids, floats, moves_list, types, stats, ability_id):
    moves, chart = load_obs_tables()
    total = 0.0
    for j in range(6, 12):
        ib = j * 17
        fb = j * 28
        if int(ids[ib + 0]) == 0:
            continue
        hpr = float(floats[fb + 0])
        if hpr <= 0.0:
            continue
        otypes = [int(ids[ib + 15]), int(ids[ib + 16])]
        ohp = max(1.0, float(floats[fb + 1]))
        odef = [float(floats[fb + 4]), float(floats[fb + 6])]
        weight = 1.0 + (0.5 if int(ids[ib + 12]) >= 0 else 0.0)
        best = 0.0
        for mid in moves_list:
            if mid <= 0 or mid not in moves:
                continue
            mtype, cat, bp, acc = moves[mid]
            if cat == 2 or bp <= 0:
                continue
            if ability_id == ABILITY_AERILATE and mtype == 0:
                mtype = 9  # Flying
                bp = bp * 1.2
            eff = 1.0
            for dt in otypes:
                if 0 <= dt < chart.shape[0]:
                    eff *= float(chart[dt, mtype])
            if eff == 0.0:
                continue
            stab = 1.5 if mtype in types else 1.0
            atk = stats[1] if cat == 0 else stats[3]
            df = odef[0] if cat == 0 else odef[1]
            df = max(1.0, df)
            hit = 1.0
            if ability_id != ABILITY_NO_GUARD and acc > 0:
                hit = min(acc, 100.0) / 100.0
            dmg = ((22.0 * bp * atk / df) / 50.0 + 2.0) * stab * eff
            frac = dmg / ohp
            capped = min(frac, 1.0)
            over = max(frac - 1.0, 0.0)
            guaranteed = 1.0 if frac >= 1.0 else 0.0
            ds = (hit * (capped + 0.25 * guaranteed)
                  - 0.10 * (over / (1.0 + over)))
            if ds > best:
                best = ds
        total += weight * best
    return total


def mega_candidate_deltas(ids, floats, st, side, allowed_indices=None):
    """Return {team_index: {delta, base, mega, mega_key}} for each alive own
    mon holding a legal mega stone, using only encoded observation + state for
    our own EV config (no hidden information).  allowed_indices optionally
    restricts candidates to the 4 brought Pokemon (request side.pokemon)."""
    tbl = load_static_tables()
    species = tbl["species"]
    mega_map = tbl["mega_map"]
    moves, _chart = load_obs_tables()
    out = {}
    for i in range(6):
        if allowed_indices is not None and i not in allowed_indices:
            continue
        base = i * 17
        fb = i * 28
        sid = int(ids[base + 0])
        if sid == 0:
            continue
        if float(floats[fb + 0]) <= 0.0:
            continue
        fid = int(ids[base + 1])
        iid = int(ids[base + 3])
        mf = mega_map.get((sid, fid, iid))
        if mf is None or (sid, fid) == mf:
            continue
        cur_info = species.get((sid, fid))
        mega_info = species.get(mf)
        if cur_info is None or mega_info is None:
            continue
        cur_stats = [float(floats[fb + 2 + k]) for k in range(6)]
        cur_types = [int(ids[base + 15]), int(ids[base + 16])]
        cur_types = [t for t in cur_types if 0 <= t < 19]
        if not cur_types:
            cur_types = list(cur_info["types"])
        abil = int(ids[base + 2])
        moves_list = [int(ids[base + 5 + k]) for k in range(4)]
        base_score = _form_offense_score(
            ids, floats, moves_list, cur_types, cur_stats, abil)
        evs = [0, 0, 0, 0, 0, 0]
        try:
            cfg = st.mons[side][i].cfg
            evs = [int(cfg.evs[k]) for k in range(6)]
        except Exception:
            pass
        mstats = _est_mega_stats(
            cur_stats, cur_info["base_stats"], mega_info["base_stats"], evs)
        mabil = abil
        for a in mega_info["abilities"]:
            if int(a) > 0:
                mabil = int(a)
                break
        mega_score = _form_offense_score(
            ids, floats, moves_list, list(mega_info["types"]), mstats, mabil)
        out[i] = {
            "delta": mega_score - base_score,
            "base": base_score,
            "mega": mega_score,
            "mega_key": mf,
        }
    return out


def select_mega_slots(policy, sim, st, side, classes, eligible_slots,
                      mega_logits, mega_action_logits, ids, floats,
                      allowed_team_indices=None):
    """Decide which single active slot (0/1) mega-evolves this turn.

    Shows down only allows one mega per battle; every mode returns at most one
    slot.  For prior/smart mode, also preserves the mega stone when another
    alive teammate has a clearly better matchup delta (e.g. Raichu-Mega-Y vs
    Salamence-Mega against a Basculegion matchup).
    """
    mode = getattr(policy, "mega_mode", "off")
    if mode == "off":
        return {}
    cands = []
    for slot in (0, 1):
        if slot not in eligible_slots:
            continue
        cls = classes[slot] if slot < len(classes) else None
        if cls is None or int(cls) >= 4:
            continue
        want = False
        prior_p = 1.0
        if mode == "always":
            want = True
        elif mode == "head":
            thr = float(getattr(policy, "mega_threshold", -2.0))
            want = (mega_logits is not None
                    and float(mega_logits[slot]) > thr)
        elif mode == "action":
            thr = float(getattr(policy, "mega_threshold", 0.0))
            want = (mega_action_logits is not None
                    and float(mega_action_logits[slot, int(cls)]) > thr)
        elif mode in ("prior", "smart"):
            ti = int(st.active_slots[side][slot])
            if ti < 0:
                continue
            mon = st.mons[side][ti]
            mid = (int(mon.trans_moves[int(cls)])
                   if int(mon.transformed)
                   else int(mon.cfg.moves[int(cls)]))
            try:
                from mega_prior import mega_prior_prob
            except ImportError:
                import sys as _sys
                _sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
                from mega_prior import mega_prior_prob
            prior_p = float(mega_prior_prob(
                int(mon.cfg.species_id), int(mid)))
            want = prior_p >= float(getattr(
                policy, "mega_prob_threshold", 0.5))
        if want:
            cands.append({"slot": slot, "cls": int(cls),
                          "prior": prior_p})
    if not cands:
        return {}
    deltas = {}
    try:
        deltas = mega_candidate_deltas(
            ids, floats, st, side, allowed_indices=allowed_team_indices)
    except Exception:
        deltas = {}
    for c in cands:
        ti = int(st.active_slots[side][c["slot"]])
        c["delta"] = deltas.get(ti, {}).get("delta")
    if mode in ("prior", "smart") and deltas:
        best_delta = max(float(v["delta"]) for v in deltas.values())
        filtered = []
        for c in cands:
            d = c.get("delta")
            if d is None:
                continue
            if best_delta > float(d) + 0.25:
                continue
            filtered.append(c)
        cands = filtered
        if not cands:
            return {}
        cands.sort(key=lambda c: (
            float(c["delta"]) if c.get("delta") is not None else -1e9,
            float(c.get("prior", 0.0)), -int(c["slot"])), reverse=True)
    else:
        for c in cands:
            c["delta2"] = (float(c["delta"])
                           if c.get("delta") is not None else -1e9)
        cands.sort(key=lambda c: (
            c["delta2"],
            float(mega_logits[c["slot"]]) if mega_logits is not None else 0.0,
            -int(c["slot"])), reverse=True)
    return {int(cands[0]["slot"]): 1}


def target_logits_for_move(tgt_logits, slot, move_slot):
    """Support both legacy [2,4] and move-conditioned [2,4move,4] outputs."""
    t = tgt_logits[int(slot)]
    if getattr(t, "ndim", 1) == 2:
        return t[int(move_slot)]
    return t


def resolve_fakeout_collision(policy, sim, st, side, acts, tgt_logits,
                              rng, ids, floats):
    """If both active slots chose Fake Out on the same foe, retarget slot 1
    to the other living foe (avoid wasting a flinch)."""
    if len(acts) < 2:
        return
    if (acts[0].get("kind") != JOINT_MOVE
            or acts[1].get("kind") != JOINT_MOVE):
        return
    t0 = (int(acts[0].get("target_side", 0xFF)),
          int(acts[0].get("target_slot", 0xFF)))
    t1 = (int(acts[1].get("target_side", 0xFF)),
          int(acts[1].get("target_slot", 0xFF)))
    if t0 != t1 or t0[0] != 1 - int(side) or t0[1] not in (0, 1):
        return
    ti0 = int(st.active_slots[side][0])
    ti1 = int(st.active_slots[side][1])
    if ti0 < 0 or ti1 < 0:
        return
    m0 = mon_move_id(st.mons[side][ti0], int(acts[0]["move_slot"]))
    m1 = mon_move_id(st.mons[side][ti1], int(acts[1]["move_slot"]))
    if int(m0) != FAKE_OUT_MOVE_ID or int(m1) != FAKE_OUT_MOVE_ID:
        return
    other = 1 - int(t0[1])
    oti = int(st.active_slots[1 - side][other])
    if oti < 0 or int(st.mons[1 - side][oti].hp) == 0:
        return
    # Ghost is immune to Fake Out (Normal): don't retarget into an immune foe.
    if obs_type_eff(ids, side, 1 - side, other, 0) == 0.0:
        return
    mod = np.array(target_logits_for_move(
        tgt_logits, 1, int(acts[1]["move_slot"])),
        dtype=np.float64, copy=True)
    mod[2 + int(t0[1])] -= 100.0
    ts, tsl = policy._pick_target(
        sim, st, side, 1, int(acts[1]["move_slot"]), int(m1), mod,
        rng, ids, floats)
    if int(ts) == 1 - int(side) and int(tsl) == other:
        acts[1]["target_side"] = int(ts)
        acts[1]["target_slot"] = int(tsl)


def _slot_tactical_scores(policy, sim, st, side, slot, allowed,
                          h_scores, ids, floats, mech_mod, tw, tac_cache):
    """Add generic mechanism tactical components for one slot's classes."""
    aw = float(tw.get("action_weight", 3.0))
    mon = st.mons[side][int(st.active_slots[side][slot])]
    out = {int(k): float(v) for k, v in h_scores.items()}
    for c in allowed:
        c = int(c)
        if c < 4:
            mid = mon_move_id(mon, c)
            comp = mech_mod.move_components(
                ids, floats, side, side, slot, c, mid, st, tw,
                cache=tac_cache)
            out[c] = out[c] + aw * comp["total"]
        elif tw.get("def_features", True):
            sb = mech_mod.switch_bonus(
                ids, floats, side, side, slot, c - 4, st, tw,
                cache=tac_cache)
            if sb > 0.0:
                out[c] = out[c] + aw * sb
    return out


def _class_is_damaging_move(st, side, slot, cls):
    """Whether chosen slot class is a damaging move (for HH coordination)."""
    if cls is None or int(cls) >= 4 or int(cls) < 0:
        return False
    ti = int(st.active_slots[side][slot])
    if ti < 0:
        return False
    mid = int(mon_move_id(st.mons[side][ti], int(cls)))
    info = load_obs_tables()[0].get(int(mid))
    return bool(info is not None and int(info[1]) != 2
                and float(info[2]) > 0.0)


def choose_slot_classes(policy, sim, st, side, allowed_by_slot, act_logits,
                        ids, floats, mech_mod=None, tac_cache=None):
    """Select per-slot action classes (greedy) with joint consistency.

    Shared by OnnxPolicy.choose_actions and the live Showdown agent to keep
    inference parity.  General interaction fix: Helping Hand's tactical bonus
    is removed when the partner slot's already-chosen action is not a damaging
    move (Protect/status/switch/pass), so the independent slot heads cannot
    combine HH into a wasted turn.  All legal classes stay in the candidate
    space (rescore only, never hard-ban).
    """
    if tac_cache is None:
        tac_cache = {}
    tactical = (bool(getattr(policy, "tactical_scoring", False))
                and bool(getattr(policy, "greedy", False))
                and getattr(policy, "target_mode", "obs_blend") == "obs_blend")
    if tactical and mech_mod is None:
        try:
            import mech as mech_mod
        except ImportError:
            import sys as _sys
            _here = os.path.join(REPO, "deploy", "inference")
            if _here not in _sys.path:
                _sys.path.insert(0, _here)
            import mech as mech_mod
    tw = getattr(policy, "tactical_weights", {}) or {}
    allowed = {s: sorted({int(c) for c in (allowed_by_slot[s] or [])})
               for s in range(2)}
    norm = {}
    nohh = {}
    is_hh_cls = {}
    for slot in range(2):
        ti = int(st.active_slots[side][slot])
        if ti < 0 or not allowed[slot]:
            norm[slot] = {}
            nohh[slot] = {}
            is_hh_cls[slot] = {}
            continue
        h = action_scores_with_heuristics(
            policy, sim, st, side, slot, allowed[slot],
            act_logits[slot], ids, floats)
        if tactical and mech_mod is not None:
            h = _slot_tactical_scores(
                policy, sim, st, side, slot, allowed[slot], h,
                ids, floats, mech_mod, tw, tac_cache)
        norm[slot] = {int(k): float(v) for k, v in h.items()}
        mon = st.mons[side][ti]
        is_hh_cls[slot] = {
            c: (c < 4 and int(mon_move_id(mon, c)) == HELPING_HAND_MOVE_ID)
            for c in allowed[slot]}
        if any(is_hh_cls[slot].values()):
            tw2 = dict(tw)
            tw2["helping_w"] = 0.0
            h2 = action_scores_with_heuristics(
                policy, sim, st, side, slot, allowed[slot],
                act_logits[slot], ids, floats)
            if tactical and mech_mod is not None:
                h2 = _slot_tactical_scores(
                    policy, sim, st, side, slot, allowed[slot], h2,
                    ids, floats, mech_mod, tw2, tac_cache)
            h2 = {int(k): float(v) for k, v in h2.items()}
            # Helping Hand with a non-attacking partner is a wasted move by
            # game mechanics; discourage it without removing it from legal
            # candidates (still chosen only if every alternative is worse).
            for c in allowed[slot]:
                if is_hh_cls[slot].get(c):
                    h2[c] = h2.get(c, 0.0) - 2.0
            nohh[slot] = h2
        else:
            nohh[slot] = norm[slot]
    chosen = [None, None]
    for slot in range(2):
        if norm[slot]:
            chosen[slot] = max(
                allowed[slot], key=lambda c: (norm[slot].get(c, -1e30), -c))

    def _pair_score(c0, c1):
        tot = 0.0
        for s, cs, cp in ((0, c0, c1), (1, c1, c0)):
            if is_hh_cls[s].get(cs) and not _class_is_damaging_move(
                    st, side, 1 - s, cp):
                tot += nohh[s].get(cs, -1e30)
            else:
                tot += norm[s].get(cs, -1e30)
        return tot

    if norm[0] and norm[1]:
        best = None
        for c0 in allowed[0]:
            for c1 in allowed[1]:
                if c0 >= 4 and c1 >= 4 and c0 == c1:
                    continue
                key = (_pair_score(c0, c1), -c0, -c1)
                if best is None or key > best[0]:
                    best = (key, c0, c1)
        if best is not None:
            chosen = [best[1], best[2]]
    return chosen


class OnnxPolicy:
    """ONNX greedy + 可選 1-ply obs_blend 目標重排（OTS/CTS 通用）。"""

    def __init__(self, onnx_paths, is_ots=True, target_mode="obs_blend",
                 damage_weight=1.0, switch_bias=0.0, greedy=True,
                 joint_search=False, joint_top_k=2, joint_chance=1,
                 joint_prior_weight=0.0, mega_mode="off",
                 mega_threshold=-2.0, mega_prob_threshold=0.5,
                 ally_damage_penalty=5.0, tactical_scoring=True,
                 tactical_action_weight=3.0, tactical_weights=None,
                 shallow_search=False, shallow_search_config=None):
        import onnxruntime as ort
        if isinstance(onnx_paths, str):
            onnx_paths = [onnx_paths]
        self.onnx_paths = [str(p) for p in onnx_paths]
        self.sessions = [
            ort.InferenceSession(p, providers=["CPUExecutionProvider"])
            for p in onnx_paths
        ]
        self.is_ots = bool(is_ots)
        self.target_mode = target_mode
        self.damage_weight = float(damage_weight)
        self.switch_bias = float(switch_bias)
        self.greedy = bool(greedy)
        self.joint_search = bool(joint_search)
        self.joint_top_k = int(joint_top_k)
        self.joint_chance = int(joint_chance)
        self.joint_prior_weight = float(joint_prior_weight)
        if mega_mode not in ("off", "always", "head", "prior", "action"):
            raise ValueError(f"mega_mode 無效：{mega_mode}")
        self.mega_mode = mega_mode
        self.mega_threshold = float(mega_threshold)
        self.mega_prob_threshold = float(mega_prob_threshold)
        self.ally_damage_penalty = float(ally_damage_penalty)
        self.tactical_scoring = bool(tactical_scoring)
        self.tactical_action_weight = float(tactical_action_weight)
        self.tactical_weights = {
            "action_weight": self.tactical_action_weight,
            "ally_cost": 1.0, "blocked_pen": 0.8, "foe_trigger_pen": 0.5,
            "protect_w": 0.35, "wide_guard_w": 0.35,
            "quick_guard_w": 0.35, "redirect_w": 0.35,
            "helping_w": 0.60, "switch_w": 0.45, "def_features": True,
            # Opt-in mechanism target policy (default off = legacy parity);
            # enable via tactical_weights overrides / evaluation ablation.
            "trigger_target_bias": 0.0, "mega_trigger_enabled": 0.0,
            "trigger_bias_min_benefit": 0.5, "trigger_bias_max_ds": 0.30,
            "trigger_bias_min_priority": 1.0,
        }
        if tactical_weights:
            self.tactical_weights.update(tactical_weights)
        self.shallow_search = bool(shallow_search)
        self.shallow_search_config = dict(shallow_search_config or {})
        self._shallow_searcher = None
        self.move_targets = load_move_targets()

    def get_search_health(self):
        if self._shallow_searcher is None:
            return {}
        return dict(self._shallow_searcher.health)

    def _pick_target(self, sim, st, side, slot, move_slot, move_id,
                     target_logits, rng, ids, floats):
        cls = self.move_targets.get(move_id, "")
        if cls not in EXPLICIT_TARGET_CLASSES:
            return 0xFF, 0xFF
        cands = [(side, 0, 0), (side, 1, 1),
                 (1 - side, 0, 2), (1 - side, 1, 3)]
        moves_tbl, _chart = load_obs_tables()
        minfo = moves_tbl.get(int(move_id))
        mcat = minfo[1] if minfo is not None else 2
        mbp = minfo[2] if minfo is not None else 0.0
        damaging = (mcat != 2 and mbp > 0.0)
        ally_only = cls in ("adjacentally", "adjacentallyorself")
        foe_only = cls in ("adjacentfoe",)
        valid = []
        for ts, tslot, rel in cands:
            if ally_only and ts != side:
                continue
            if foe_only and ts == side:
                continue
            if (ts == side and tslot == slot
                    and cls != "adjacentallyorself"):
                continue
            ti = int(st.active_slots[ts][tslot])
            if ti < 0 or int(st.mons[ts][ti].hp) <= 0:
                continue
            # General principle: keep ALL legal targets (including ally for
            # normal/any damaging moves) so learned/rare tactics (Weakness
            # Policy, Justified, ally sacrifice to bring faster bench, etc.)
            # remain possible.  We only avoid rewarding friendly damage via
            # the damage heuristic below.
            valid.append((rel, ts, tslot))
        if not valid:
            return 0xFF, 0xFF
        if self.greedy and self.target_mode == "obs_blend" and \
                cls not in ("adjacentally", "adjacentallyorself"):
            is_fakeout = int(move_id) == FAKE_OUT_MOVE_ID
            scored = []
            for rel, ts, tslot in valid:
                ds = obs_damage_target_score(
                    ids, floats, side, slot, move_slot, ts, tslot)
                if ds is None:
                    scored = []
                    break
                if is_fakeout:
                    if ts == side:
                        scored.append((-1e9, rel, ts, tslot))
                        continue
                    tm = _obs_active_index(ids, side, ts, tslot)
                    eff = obs_type_eff(ids, side, ts, tslot, 0)  # Normal
                    if (tm < 0 or eff == 0.0
                            or obs_priority_blocked(ids, side, ts, tslot)):
                        scored.append((-1e9, rel, ts, tslot))
                        continue
                    ab_id = int(ids[tm * 17 + 2])
                    item_id = int(ids[tm * 17 + 3])
                    flinch_immune = (ab_id == ABILITY_INNER_FOCUS
                                     or item_id == ITEM_COVERT_CLOAK)
                    threat = obs_target_threat_score(
                        ids, floats, side, ts, tslot)
                    if flinch_immune:
                        score = float(target_logits[rel]) + 0.35 * ds
                    else:
                        ko_bonus = 0.5 if threat >= 1.0 else 0.0
                        score = (float(target_logits[rel])
                                 + 2.0 * threat + ko_bonus + 0.35 * ds)
                    scored.append((score, rel, ts, tslot))
                elif ts == side:
                    # Ally target: never reward damage dealt to ally. Apply a
                    # general damage-proportional penalty (not a ban) so a
                    # small intentional hit (WP / Justified / sacrifice) can
                    # still win when the learned target head favors the ally.
                    ally_dmg = float(ds) if ds is not None else 0.0
                    ally_pen = float(getattr(self, "ally_damage_penalty", 0.0))
                    scored.append((float(target_logits[rel]) - 0.25
                                   - ally_pen * ally_dmg,
                                   rel, ts, tslot))
                else:
                    scored.append((float(target_logits[rel])
                                   + self.damage_weight * ds,
                                   rel, ts, tslot))
            if scored:
                best = max(scored, key=lambda x: x[0])
                return best[2], best[3]
        if self.greedy:
            best = max(valid, key=lambda x: float(target_logits[x[0]]))
        else:
            probs = np.array([float(target_logits[x[0]]) for x in valid])
            probs = np.exp(probs - probs.max())
            probs /= probs.sum()
            best = valid[int(rng.choice(len(valid), p=probs))]
        return best[1], best[2]

    def _forward(self, sim, st, side):
        ids, floats = sim.encode(st, perspective=side,
                                 is_ots=self.is_ots)
        feeds = {
            "ids": ids.astype(np.int64)[None, :],
            "floats": floats.astype(np.float32)[None, :],
            "is_ots": np.array([1 if self.is_ots else 0], dtype=np.int64),
        }
        act_acc = None
        tgt_acc = None
        mega_acc = None
        tera_acc = None
        ma_acc = None
        val_acc = None
        md = None
        fp = None
        for sess in self.sessions:
            sfeeds = feeds
            names = {i.name for i in sess.get_inputs()}
            if "move_damage" in names:
                if md is None:
                    md = sim.move_damage_features(st, side,
                                                  bool(self.is_ots))
                sfeeds = dict(sfeeds)
                sfeeds["move_damage"] = md[None, ...]
            if "foe_prior" in names:
                if fp is None:
                    fp = cts_prior.foe_prior_features_from_state(st, side)
                sfeeds = dict(sfeeds)
                sfeeds["foe_prior"] = fp[None, ...]
            outs = sess.run(None, sfeeds)
            o_names = [o.name for o in sess.get_outputs()]
            a = outs[0][0].astype(np.float32)
            t = outs[1][0].astype(np.float32)
            m = outs[2][0].astype(np.float32)
            te = outs[3][0].astype(np.float32)
            v = float(outs[4][0]) if np.ndim(outs[4]) > 0 else float(outs[4])
            ma = (outs[o_names.index("mega_action")][0].astype(np.float32)
                  if "mega_action" in o_names else None)
            act_acc = a if act_acc is None else act_acc + a
            tgt_acc = t if tgt_acc is None else tgt_acc + t
            mega_acc = m if mega_acc is None else mega_acc + m
            tera_acc = te if tera_acc is None else tera_acc + te
            if ma is not None:
                ma_acc = ma if ma_acc is None else ma_acc + ma
            val_acc = v if val_acc is None else val_acc + v
        act_logits = act_acc / len(self.sessions)
        tgt_logits = tgt_acc / len(self.sessions)
        mega_logits = mega_acc / len(self.sessions)
        tera_logits = tera_acc / len(self.sessions)
        ma_logits = (ma_acc / len(self.sessions)
                     if ma_acc is not None else None)
        val_logit = val_acc / len(self.sessions)
        if self.switch_bias:
            act_logits = act_logits + np.array(
                [0.0, 0.0, 0.0, 0.0, self.switch_bias, self.switch_bias,
                 self.switch_bias, self.switch_bias, self.switch_bias,
                 self.switch_bias], dtype=act_logits.dtype)
        return (act_logits, tgt_logits, val_logit, ids, floats,
                mega_logits, tera_logits, ma_logits)

    def _mega_for_slot(self, st, side, slot, chosen_class, mask,
                       mega_logits, mega_action_logits=None):
        if chosen_class is None or int(chosen_class) >= 4:
            return 0
        if (int(mask.mega_mask) >> int(slot)) & 1 == 0:
            return 0
        if self.mega_mode == "off":
            return 0
        if self.mega_mode == "always":
            return 1
        if self.mega_mode == "head":
            if mega_logits is not None and \
                    float(mega_logits[slot]) > self.mega_threshold:
                return 1
            return 0
        if self.mega_mode == "action":
            if mega_action_logits is None:
                return 0
            if float(mega_action_logits[slot, int(chosen_class)]) > \
                    self.mega_threshold:
                return 1
            return 0
        if self.mega_mode == "prior":
            try:
                from mega_prior import mega_prior_prob
            except ImportError:
                import sys as _sys
                _sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
                from mega_prior import mega_prior_prob
            ti = int(st.active_slots[side][slot])
            if ti < 0:
                return 0
            mon = st.mons[side][ti]
            mid = mon_move_id(mon, int(chosen_class))
            p = mega_prior_prob(int(mon.cfg.species_id), int(mid))
            return 1 if p >= self.mega_prob_threshold else 0
        return 0

    def _action_for_class(self, sim, st, side, slot, cls, tgt_logits, rng,
                          ids, floats):
        ti = int(st.active_slots[side][slot])
        act = {"kind": JOINT_NONE, "move_slot": 0,
               "target_side": 0xFF, "target_slot": 0xFF,
               "mega": 0, "tera": 0, "switch_team_idx": 0}
        if ti < 0:
            return act
        if cls < 4:
            act["kind"] = JOINT_MOVE
            act["move_slot"] = int(cls)
            mid = mon_move_id(st.mons[side][ti], int(cls))
            ts, tslot = self._pick_target(
                sim, st, side, slot, int(cls), mid,
                target_logits_for_move(tgt_logits, slot, int(cls)),
                rng, ids, floats)
            act["target_side"] = ts
            act["target_slot"] = tslot
        else:
            act["kind"] = JOINT_SWITCH
            act["switch_team_idx"] = int(cls) - 4
        return act

    def _candidate_joint(self, sim, st, side, act_logits, tgt_logits,
                         ids, floats, rng, top_k):
        mask = sim.legal_actions(st, side)
        pass_act = {"kind": JOINT_NONE, "move_slot": 0,
                    "target_side": 0xFF, "target_slot": 0xFF,
                    "mega": 0, "tera": 0, "switch_team_idx": 0}
        per_slot = []
        for slot in range(2):
            ti = int(st.active_slots[side][slot])
            lc = legal_classes(mask, slot)
            if ti < 0 or not lc:
                per_slot.append([(None, 0.0, 0.0, dict(pass_act))])
                continue
            vals = np.array([float(act_logits[slot, c]) for c in lc],
                            dtype=np.float64)
            vals = vals - vals.max()
            lse = float(np.log(np.exp(vals).sum()))
            logp = {c: float(v - lse) for c, v in zip(lc, vals)}
            ranked = sorted(lc, key=lambda c: float(act_logits[slot, c]),
                            reverse=True)[:max(1, top_k)]
            per_slot.append([(c, float(act_logits[slot, c]), logp[c],
                              self._action_for_class(
                                  sim, st, side, slot, c, tgt_logits, rng,
                                  ids, floats)) for c in ranked])
        out = []
        all_pairs = []
        for c0, l0, lp0, a0 in per_slot[0]:
            for c1, l1, lp1, a1 in per_slot[1]:
                pair = (l0 + l1, lp0 + lp1, [a0, a1])
                all_pairs.append(pair)
                if (c0 is not None and c0 >= 4 and
                        c1 is not None and c1 >= 4 and c0 == c1):
                    continue
                out.append(pair)
        if not out:
            out = all_pairs
        out.sort(key=lambda x: -x[0])
        return [(x[1], x[2]) for x in out]

    def _choice_actions_into(self, choice, acts_by_side):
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

    def _resolve_faints(self, sim, st2):
        reps = []
        for sd in (0, 1):
            a0 = int(st2.active_slots[sd][0])
            a1 = int(st2.active_slots[sd][1])
            for slot in (0, 1):
                ti = int(st2.active_slots[sd][slot])
                if ti < 0:
                    continue
                mon = st2.mons[sd][ti]
                if int(mon.hp) == 0 or ((int(mon.volatile_flags) >> 63) & 1):
                    bench = [t for t in range(6)
                             if t not in (a0, a1)
                             and int(st2.mons[sd][t].cfg.species_id) != 0
                             and int(st2.mons[sd][t].hp) > 0]
                    if bench:
                        best = max(bench, key=lambda t: int(
                            st2.mons[sd][t].hp))
                        reps.append((sd, slot, best))
        applied = False
        for sd, slot, idx in reps:
            if sim.replace_apply(st2, sd, slot, idx) == 0:
                applied = True
        if applied:
            sim.replace_commit(st2)

    def _step_value(self, sim, st, side, own_acts, opp_acts, rng, k):
        from bindings.sim import BattleState, JointChoice, JOINT_NONE
        st2 = BattleState.from_buffer_copy(bytes(st))
        if k > 0:
            m = (0x9E3779B97F4A7C15 * (k + 1)) & 0xFFFFFFFFFFFFFFFF
            st2.rng.raw[0] ^= m
            st2.rng.raw[1] ^= m ^ 0xA5A5A5A5A5A5A5A5
        acts = {side: own_acts, 1 - side: opp_acts}
        ch = JointChoice()
        self._choice_actions_into(ch, acts)
        rc = sim.step(st2, ch)
        if rc != 0:
            return None
        if int(st2.game_over) != 0:
            return 1.0 if int(st2.winner) == int(side) else 0.0
        self._resolve_faints(sim, st2)
        _, _, vlogit, _, _, _, _, _ = self._forward(sim, st2, side)
        try:
            return 1.0 / (1.0 + float(np.exp(-vlogit)))
        except Exception:
            return 0.5

    def choose_actions(self, sim, st, side, rng, allowed_team_indices=None,
                       _skip_search=False):
        if (self.shallow_search and not _skip_search and self.is_ots
                and self.greedy):
            if self._shallow_searcher is None:
                import sys as _sys
                _ex = os.path.join(REPO, "deploy", "expectimax")
                if _ex not in _sys.path:
                    _sys.path.insert(0, _ex)
                from shallow_search import ShallowSearcher
                self._shallow_searcher = ShallowSearcher(
                    self, self.shallow_search_config)
            acts = self._shallow_searcher.choose_actions(
                sim, st, side, rng,
                allowed_team_indices=allowed_team_indices)
            if acts is not None:
                return acts
        (act_logits, tgt_logits, _, ids, floats,
         mega_logits, _tera_logits, mega_action_logits) = self._forward(
            sim, st, side)
        tactical = (bool(getattr(self, "tactical_scoring", False))
                    and self.greedy and self.target_mode == "obs_blend")
        if self.joint_search and self.is_ots and self.greedy:
            # top-k 我方聯合動作；對手以模型 greedy + obs_blend 預測
            cands = self._candidate_joint(
                sim, st, side, act_logits, tgt_logits, ids, floats, rng,
                self.joint_top_k)
            opp = 1 - side
            oa, ot, _, oids, ofloats, _, _, _ = self._forward(sim, st, opp)
            opp_cands = self._candidate_joint(
                sim, st, opp, oa, ot, oids, ofloats, rng, 1)
            opp_pair = opp_cands[0][1]
            best_pair = None
            best_val = -1e9
            for ci, (lp, pair) in enumerate(cands):
                vals = []
                for k in range(max(1, self.joint_chance)):
                    v = self._step_value(sim, st, side, pair, opp_pair,
                                         rng, k)
                    if v is not None:
                        vals.append(v)
                if not vals:
                    continue
                vmu = float(np.mean(vals))
                # 以 value 為主，可選 action log-prob 正則化避免亂偏離模型
                score = (vmu + self.joint_prior_weight * lp) * 100.0 \
                    - ci * 1e-3
                if score > best_val:
                    best_val = score
                    best_pair = pair
            if best_pair is not None:
                return best_pair
        mask = sim.legal_actions(st, side)
        mech = None
        tac_cache = {}
        if tactical:
            try:
                import mech as mech
            except ImportError:
                import sys as _sys
                _here = os.path.dirname(os.path.abspath(__file__))
                if _here not in _sys.path:
                    _sys.path.insert(0, _here)
                import mech as mech
        allowed_by_slot = []
        for slot in range(2):
            lc = legal_classes(mask, slot)
            if allowed_team_indices is not None:
                lc = [c for c in lc
                      if c < 4 or (c - 4) in allowed_team_indices]
            allowed_by_slot.append(lc)
        chosen_cls = None
        if self.greedy:
            chosen_cls = choose_slot_classes(
                self, sim, st, side, allowed_by_slot, act_logits, ids,
                floats, mech_mod=mech, tac_cache=tac_cache)
        acts = []
        for slot in range(2):
            ti = int(st.active_slots[side][slot])
            lc = allowed_by_slot[slot]
            act = {"kind": JOINT_NONE, "move_slot": 0,
                   "target_side": 0xFF, "target_slot": 0xFF,
                   "mega": 0, "tera": 0, "switch_team_idx": 0}
            if ti < 0 or not lc:
                acts.append(act)
                continue
            if self.greedy:
                chosen = chosen_cls[slot]
            else:
                logits = np.array([float(act_logits[slot, c]) for c in lc])
                p = np.exp(logits - logits.max())
                p /= p.sum()
                chosen = lc[int(rng.choice(len(lc), p=p))]
            act = self._action_for_class(
                sim, st, side, slot, chosen, tgt_logits, rng, ids, floats)
            if tactical and mech is not None and int(chosen) < 4:
                mid = mon_move_id(st.mons[side][ti], int(chosen))
                ts, tsl = mech.pick_target_tactical(
                    self, sim, st, side, slot, int(chosen), mid,
                    target_logits_for_move(tgt_logits, slot, int(chosen)),
                    rng, ids, floats, self.tactical_weights)
                act["target_side"] = ts
                act["target_slot"] = tsl
            acts.append(act)
        resolve_fakeout_collision(
            self, sim, st, side, acts, tgt_logits, rng, ids, floats)
        classes = [
            (int(acts[s]["move_slot"])
             if acts[s]["kind"] == JOINT_MOVE else None)
            for s in range(2)
        ]
        eligible = {s for s in (0, 1)
                    if ((int(mask.mega_mask) >> s) & 1) != 0}
        megas = select_mega_slots(
            self, sim, st, side, classes, eligible, mega_logits,
            mega_action_logits, ids, floats,
            allowed_team_indices=allowed_team_indices)
        for slot, flag in megas.items():
            if flag:
                acts[slot]["mega"] = 1
        return acts
