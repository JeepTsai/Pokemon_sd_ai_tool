#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""mech.py -- generic observable mechanism/tactical scoring for OnnxPolicy.

All features are derived from the encoded observation (``sim.encode`` ids /
floats) plus static move/ability/item tables, so the same code is valid for
OTS and CTS (unrevealed opponent data stays hidden by encode).

Nothing here bans a legal action or target.  It only adds bounded score terms
for general battle mechanics that the BC policy systematically under-ranks:

* ally/self trigger outcomes of damaging moves (Weakness Policy, Justified,
  Storm Drain, Flash Fire, Water Absorb, ...), including lethal-hit guard;
* zero-effect / blocked status moves (Good as Gold, Soundproof, Bulletproof);
* low-HP Protect, Wide/Quick Guard, redirection and Helping Hand expected
  outcome estimates from visible opponent moves;
* threatened active switches that reduce visible incoming damage.

The rule is mechanism-generic: species/team names never appear; all mappings
are ability/item/move-name/data-table driven and preserve every legal action.
"""
from __future__ import annotations

import csv
import json
import os

import numpy as np

from policy import (EXPLICIT_TARGET_CLASSES, FAKE_OUT_MOVE_ID, _TYPE_NAMES,
                    _ID_GLOBAL_TERRAIN_OFFSET, TERRAIN_PSYCHIC_ID,
                    _obs_active_index, _obs_damage_score_generic,
                    _obs_dmg_frac, _obs_mon_grounded, load_obs_tables,
                    load_protect_move_ids, obs_damage_target_score,
                    obs_priority_blocked, obs_type_eff)

REPO = os.path.abspath(os.path.join(os.path.dirname(__file__),
                                    os.pardir, os.pardir))
_TABLES = None


def load_tables():
    global _TABLES
    if _TABLES is not None:
        return _TABLES
    abl = {}
    with open(os.path.join(REPO, "data", "static", "abilities.csv"),
              encoding="utf-8-sig") as f:
        for r in csv.DictReader(f):
            nm = (r.get("name") or "").strip().lower()
            if nm:
                abl[nm] = int(r["ability_id"])
    itm = {}
    with open(os.path.join(REPO, "data", "static", "items.csv"),
              encoding="utf-8-sig") as f:
        for r in csv.DictReader(f):
            nm = (r.get("name") or "").strip().lower()
            if nm:
                itm[nm] = int(r["item_id"])
    with open(os.path.join(REPO, "data", "raw", "showdown_dex.json"),
              encoding="utf-8") as f:
        dex = json.load(f)
    dex_moves = {m["id"]: m for m in dex["moves"]}
    tidx = {n: i for i, n in enumerate(_TYPE_NAMES)}
    moves = {}
    with open(os.path.join(REPO, "data", "static", "moves.csv"),
              encoding="utf-8-sig") as f:
        for r in csv.DictReader(f):
            try:
                mid = int(r["move_id"])
            except Exception:
                continue
            cat = (r.get("category") or "").strip().lower()
            category = 0 if cat == "physical" else (
                1 if cat == "special" else 2)
            d = dex_moves.get((r.get("moveid") or "").strip(), {})
            flags = d.get("flags") or {}
            moves[mid] = {
                "id": mid,
                "name": (r.get("name") or "").strip(),
                "type": (r.get("type") or "").strip().lower(),
                "type_idx": tidx.get((r.get("type") or "").strip().lower(), 19),
                "cat": category,
                "bp": float(r.get("base_power") or 0),
                "acc": float(r.get("accuracy") or 0),
                "target": (r.get("target") or "").strip().lower(),
                "priority": int(float(r.get("priority") or 0)),
                "flags": flags,
                "sound": bool(flags.get("sound")),
                "bullet": bool(flags.get("bullet")),
                "wind": bool(flags.get("wind")),
                "powder": bool(flags.get("powder")),
                "punch": bool(flags.get("punch")),
                "bypasssub": bool(flags.get("bypasssub")),
            }
    names = [
        "good as gold", "storm drain", "water absorb", "dry skin",
        "volt absorb", "lightning rod", "motor drive", "flash fire",
        "well-baked body", "sap sipper", "earth eater", "thermal exchange",
        "justified", "weak armor", "stamina", "water compaction",
        "steam engine", "rattled", "armor tail", "queenly majesty",
        "dazzling", "soundproof", "bulletproof", "inner focus", "levitate",
        "clear body", "white smoke", "full metal body", "mirror armor",
        "contrary", "defiant", "competitive",
    ]
    item_names = [
        "weakness policy", "absorb bulb", "cell battery", "luminous moss",
        "snowball", "focus sash", "air balloon", "clear amulet",
        "safety goggles", "covert cloak", "assault vest", "leftovers",
        "lum berry", "utility umbrella",
    ]
    A = {n: abl.get(n) for n in names}
    I = {n: itm.get(n) for n in item_names}
    # Static species + megaStone mapping for visible Mega ability/type
    # potential (target ally with mega stone and side-Mega not yet used).
    species = {}
    with open(os.path.join(REPO, "data", "static", "species.csv"),
              encoding="utf-8-sig") as f:
        for r in csv.DictReader(f):
            nm = (r.get("name") or "").strip().lower()
            if not nm:
                continue
            try:
                sp = int(r.get("species_id") or 0)
                forme = int(r.get("forme_id") or 0)
            except ValueError:
                continue
            ab_raw = (r.get("abilities") or "").split("/")
            abil = int(ab_raw[0]) if ab_raw and ab_raw[0] else 0
            tps = [x for x in (r.get("types") or "").split("/") if x]
            t0 = tidx.get(tps[0].strip().lower(), 20) if tps else 20
            t1 = tidx.get(tps[1].strip().lower(), 20) if len(tps) > 1 else 20
            species[nm] = (sp, forme, abil, t0, t1)
    mega = {}
    with open(os.path.join(REPO, "data", "static", "items.csv"),
              encoding="utf-8-sig") as f:
        for r in csv.DictReader(f):
            raw_ms = (r.get("megaStone") or "").strip()
            if not raw_ms or raw_ms == "{}":
                continue
            try:
                item_id = int(r.get("item_id") or 0)
                ms = json.loads(raw_ms)
            except Exception:
                continue
            for base_nm, mega_nm in ms.items():
                b = species.get(str(base_nm).strip().lower())
                m = species.get(str(mega_nm).strip().lower())
                if b is None or m is None:
                    continue
                mega[(item_id, b[0], b[1])] = (m[1], m[2], m[3], m[4])
    _TABLES = (moves, A, I, mega)
    return _TABLES


def move_info(mid):
    return load_tables()[0].get(int(mid))


def _active_idx_by_side(ids, perspective, tside, tslot):
    base = 0 if int(tside) == int(perspective) else 6
    for m in range(6):
        idx = (base + m) * 17
        if int(ids[idx + 12]) == int(tslot):
            return base + m, idx
    return -1, -1


def ability_immunity(abil_id, item_id, info):
    A = load_tables()[1]
    if info["target"] == "self":
        return False
    t = info["type"]
    is_dmg = info["cat"] != 2 and info["bp"] > 0
    if is_dmg:
        if abil_id in (A.get("water absorb"), A.get("storm drain"),
                       A.get("dry skin")) and t == "water":
            return True
        if abil_id in (A.get("volt absorb"), A.get("lightning rod"),
                       A.get("motor drive")) and t == "electric":
            return True
        if abil_id in (A.get("flash fire"), A.get("well-baked body")) \
                and t == "fire":
            return True
        if abil_id == A.get("sap sipper") and t == "grass":
            return True
        if abil_id == A.get("earth eater") and t == "ground":
            return True
        if abil_id == A.get("levitate") and t == "ground":
            return True
        if abil_id == A.get("soundproof") and info["sound"]:
            return True
        if abil_id == A.get("bulletproof") and info["bullet"]:
            return True
    else:
        if abil_id == A.get("soundproof") and info["sound"]:
            return True
        if abil_id == A.get("bulletproof") and info["bullet"]:
            return True
    if item_id == load_tables()[2].get("air balloon") and t == "ground":
        return True
    return False


def blocked_target(ids, jidx, info, target_is_foe):
    abil = int(ids[jidx + 2])
    item = int(ids[jidx + 3])
    A = load_tables()[1]
    if ability_immunity(abil, item, info):
        return True
    if info["cat"] == 2 and abil == A.get("good as gold") and target_is_foe:
        return True
    if info.get("id") == FAKE_OUT_MOVE_ID and target_is_foe:
        try:
            terrain = int(ids[_ID_GLOBAL_TERRAIN_OFFSET])
        except (IndexError, TypeError, ValueError):
            terrain = 0
        if terrain == TERRAIN_PSYCHIC_ID and _obs_mon_grounded(
                ids, int(jidx) // 17):
            return True
    return False


def _mega_target_info(ids, perspective, tside, tslot):
    """Visible Mega potential for target token: mega stone + base species/
    forme mapping + side team_mechanic_flags Mega-used bit clear."""
    tidx_m, jidx = _active_idx_by_side(ids, perspective, tside, tslot)
    if tidx_m < 0:
        return None
    sp = int(ids[jidx + 0])
    forme = int(ids[jidx + 1])
    item = int(ids[jidx + 3])
    mega = load_tables()[3].get((item, sp, forme))
    if mega is None:
        return None
    gbase = 12 * 17 + (0 if int(tside) == int(perspective) else 9) + 8
    if gbase >= len(ids):
        return None
    if (int(ids[gbase]) & 2) != 0:
        return None
    if forme == mega[0]:
        return None
    return mega


STAGE = {"atk": 0.30, "def": 0.15, "spa": 0.30, "spd": 0.15, "spe": 0.22}


def trigger_effect(ids, floats, perspective, move_type_idx, is_dmg,
                   super_eff, abil, item, move_cat=None):
    A = load_tables()[1]
    I = load_tables()[2]
    t = (_TYPE_NAMES[int(move_type_idx)]
         if 0 <= int(move_type_idx) < len(_TYPE_NAMES) else "")
    benefit = 0.0
    if not is_dmg:
        return 0.0
    if abil == A.get("storm drain") and t == "water":
        benefit += 0.40
    elif abil == A.get("lightning rod") and t == "electric":
        benefit += 0.40
    elif abil == A.get("motor drive") and t == "electric":
        benefit += 0.30
    elif abil == A.get("flash fire") and t == "fire":
        benefit += 0.45
    elif abil == A.get("well-baked body") and t == "fire":
        benefit += 2 * STAGE["def"]
    elif abil == A.get("sap sipper") and t == "grass":
        benefit += 0.35
    elif abil == A.get("thermal exchange") and t == "fire":
        benefit += 0.35
    elif abil == A.get("justified") and t == "dark":
        benefit += 0.50
    elif abil == A.get("weak armor"):
        # In-game Weak Armor activates only on physical damaging hits.
        if move_cat is None or int(move_cat) == 0:
            benefit += 0.35
    elif abil == A.get("stamina"):
        benefit += 0.18
    elif abil == A.get("water compaction") and t == "water":
        benefit += 2 * STAGE["def"]
    elif abil == A.get("steam engine") and t in ("water", "fire"):
        benefit += 0.50
    elif abil == A.get("rattled") and t in ("bug", "dark", "ghost"):
        benefit += 0.25
    if item == I.get("weakness policy") and super_eff:
        benefit += 1.20
    elif item == I.get("absorb bulb") and t == "water":
        benefit += 0.40
    elif item == I.get("cell battery") and t == "electric":
        benefit += 0.35
    elif item == I.get("luminous moss") and t == "water":
        benefit += 0.20
    elif item == I.get("snowball") and t == "ice":
        benefit += 0.35
    if t == "water" and abil in (A.get("water absorb"), A.get("dry skin")):
        benefit += 0.35
    if t == "electric" and abil == A.get("volt absorb"):
        benefit += 0.35
    if t == "ground" and abil == A.get("earth eater"):
        benefit += 0.35
    return benefit


def valid_targets_for_move(st, perspective, side, slot, info):
    if info is None:
        return []
    tcls = info["target"]
    if tcls not in EXPLICIT_TARGET_CLASSES:
        return []
    ally_only = tcls in ("adjacentally", "adjacentallyorself")
    foe_only = tcls in ("adjacentfoe",)
    out = []
    for tside in (side, 1 - side):
        for tslot in (0, 1):
            if ally_only and tside != side:
                continue
            if foe_only and tside == side:
                continue
            if tside == side and tslot == slot \
                    and tcls != "adjacentallyorself":
                continue
            ti = int(st.active_slots[tside][tslot])
            if ti < 0 or int(st.mons[tside][ti].hp) <= 0:
                continue
            out.append((tside, tslot))
    return out


def target_effect(ids, floats, perspective, side, slot, move_slot, mid,
                  tside, tslot, weights, info=None, spread_factor=1.0):
    info = info or move_info(mid)
    if info is None:
        return 0.0, {}
    is_dmg = info["cat"] != 2 and info["bp"] > 0
    tidx_m, jidx = _active_idx_by_side(ids, perspective, tside, tslot)
    if tidx_m < 0:
        return 0.0, {}
    abil = int(ids[jidx + 2])
    item = int(ids[jidx + 3])
    eff = obs_type_eff(ids, perspective, tside, tslot, info["type_idx"])
    immune = (eff == 0.0) or ability_immunity(abil, item, info)
    blocked = blocked_target(ids, jidx, info,
                             target_is_foe=(tside != perspective))
    is_ally = int(tside) == int(perspective)
    if is_ally and int(tslot) == int(slot) \
            and info["target"] not in ("adjacentallyorself",):
        return -1.0, {"self": True}
    ds = 0.0
    if is_dmg and not immune:
        txt = _obs_damage_score_generic(ids, floats, perspective,
                                        perspective, slot, move_slot,
                                        tside, tslot)
        ds = float(txt if txt is not None else 0.0) * spread_factor
    trig = trigger_effect(ids, floats, perspective, info["type_idx"],
                          is_dmg, eff > 1.0, abil, item,
                          move_cat=info.get("cat"))
    hp_r = float(floats[tidx_m * 28 + 0])
    # ds from policy._obs_damage_score_generic is a fraction of the target's
    # CURRENT hp (capped near 1; overkill penalty), not max-hp fraction.
    lethal = bool(is_dmg and not immune and hp_r > 0.0 and ds >= 0.97)
    if lethal:
        trig = 0.0
    # Visible Mega trigger ability support (opt-in via mega_trigger_enabled).
    # Approximation: covers beneficial trigger abilities whose move can still
    # hit (m_eff>0) and reuses base-form ds for lethal guard; Mega-only type
    # immunity (m_eff==0) / non-trigger defensive abilities do not alter
    # immune here.
    if is_dmg and float(weights.get("mega_trigger_enabled", 0.0)) > 0.0:
        mega = _mega_target_info(ids, perspective, tside, tslot)
        if mega is not None:
            _mforme, m_abil, m_t0, m_t1 = mega
            chart = load_obs_tables()[1]
            m_eff = (float(chart[int(m_t0), info["type_idx"]])
                     * float(chart[int(m_t1), info["type_idx"]]))
            if m_eff > 0.0:
                m_immune = bool(ability_immunity(m_abil, 0, info))
                m_benefit = trigger_effect(
                    ids, floats, perspective, info["type_idx"], True,
                    m_eff > 1.0, m_abil, 0, move_cat=info.get("cat"))
                m_lethal = bool((not m_immune) and hp_r > 0.0
                                and ds >= 0.97)
                if m_benefit > 0.0 and not m_lethal and m_benefit > trig:
                    trig = m_benefit
                    immune = m_immune
    if is_ally:
        if is_dmg:
            cost = 0.0 if immune else ds * float(weights.get("ally_cost", 1.0))
            net = trig - cost
            if lethal:
                net -= 0.4
            return net, {"is_ally": True, "benefit": trig, "cost": cost,
                         "immune": immune, "ds": ds, "lethal": lethal}
        return 0.0, {"is_ally": True, "status": True}
    if is_dmg:
        if blocked:
            return -float(weights.get("blocked_pen", 0.8)), {"blocked": True}
        pen = float(weights.get("foe_trigger_pen", 0.5)) * trig
        return ds - pen, {"foe": True, "ds": ds, "foe_pen": pen}
    if blocked:
        return -float(weights.get("blocked_pen", 0.8)), {"blocked": True}
    return 0.0, {"status": True}


def _opp_active_indices(ids, perspective):
    out = []
    base = 6
    for m in range(6):
        idx = (base + m) * 17
        slot = int(ids[idx + 12])
        if slot in (0, 1) and int(ids[idx]) != 0:
            out.append((slot, base + m, idx))
    return out


def incoming_threat(ids, floats, perspective, target_slot, mode="all",
                    cache=None):
    if cache is not None:
        key = ("inc", target_slot, mode)
        if key in cache:
            return cache[key]
    total = 0.0
    for oslot, omidx, oidx in _opp_active_indices(ids, perspective):
        if float(floats[omidx * 28 + 0]) <= 0.0:
            continue
        best = 0.0
        for ms in range(4):
            mid = int(ids[oidx + 5 + ms])
            if mid <= 0:
                continue
            info = move_info(mid)
            if info is None or info["cat"] == 2 or info["bp"] <= 0:
                continue
            tgt = info["target"]
            if mode == "spread" and tgt not in (
                    "alladjacent", "alladjacentfoes", "all"):
                continue
            if mode == "priority" and info["priority"] <= 0:
                continue
            if mode == "single" and tgt not in (
                    "normal", "any", "adjacentfoe", "randomnormal"):
                continue
            ds = _obs_damage_score_generic(ids, floats, perspective,
                                           1 - perspective, oslot, ms,
                                           perspective, target_slot)
            if ds is not None and ds > best:
                best = float(ds)
        total += best
    if cache is not None:
        cache[key] = total
    return total


def bench_incoming_threat(ids, floats, perspective, team_idx, cache=None):
    if cache is not None:
        key = ("bench", int(team_idx))
        if key in cache:
            return cache[key]
    moves, chart = load_obs_tables()
    base = int(team_idx) * 17
    if int(ids[base]) == 0:
        return 9.9
    c_stats = [float(floats[team_idx * 28 + 2 + k]) for k in range(6)]
    c_types = [int(ids[base + 15]), int(ids[base + 16])]
    c_types = [t for t in c_types if 0 <= t < 19]
    c_abil = int(ids[base + 2])
    c_hp = max(1.0, float(floats[team_idx * 28 + 1]))
    total = 0.0
    for oslot, omidx, oidx in _opp_active_indices(ids, perspective):
        if float(floats[omidx * 28 + 0]) <= 0.0:
            continue
        o_stats = [float(floats[omidx * 28 + 2 + k]) for k in range(6)]
        o_types = [int(ids[oidx + 15]), int(ids[oidx + 16])]
        o_types = [t for t in o_types if 0 <= t < 19]
        o_abil = int(ids[oidx + 2])
        best = 0.0
        for ms in range(4):
            mid = int(ids[oidx + 5 + ms])
            if mid <= 0:
                continue
            d = _obs_dmg_frac(moves, chart, mid, o_stats, o_types, o_abil,
                              c_stats, c_types, c_hp)
            if d > best:
                best = float(d)
        total += best
    if cache is not None:
        cache[key] = total
    return total


def _move_tactical_utility(ids, floats, perspective, side, slot, move_slot,
                           mid, info, st, weights, cache=None):
    if info is None or not weights.get("def_features", True):
        return 0.0
    name = (info["name"] or "").strip().lower()
    aim = _active_idx_by_side(ids, perspective, side, slot)[0]
    hp_r = float(floats[aim * 28 + 0]) if aim >= 0 else 1.0
    hp_r = max(0.02, min(1.0, hp_r))
    prot_streak = int(floats[aim * 28 + 25]) & 7 if aim >= 0 else 0
    def _sf(s):
        return 1.0 / (2.2 ** max(0, int(s)))
    if int(mid) in load_protect_move_ids() or name in (
            "protect", "detect", "spikyshield", "banefulbunker",
            "kingsshield", "obstruct", "silktrap", "burningbulwark"):
        inc = incoming_threat(ids, floats, perspective, slot, "all", cache)
        if inc <= 0.35:
            return 0.0
        prevented = min(1.5, inc)
        low_hp = (1.0 - hp_r) ** 1.5
        val = prevented * low_hp * _sf(prot_streak)
        if inc >= hp_r * 0.95:
            val += 0.25 * (0.2 + 0.8 * low_hp) * _sf(prot_streak)
        return float(weights.get("protect_w", 0.35)) * val
    if name in ("wide guard", "quick guard"):
        mode = "spread" if name == "wide guard" else "priority"
        total = 0.0
        for s in (0, 1):
            am = _active_idx_by_side(ids, perspective, side, s)[0]
            if am < 0 or float(floats[am * 28 + 0]) <= 0.0:
                continue
            t = incoming_threat(ids, floats, perspective, s, mode, cache)
            h = max(0.05, min(1.0, float(floats[am * 28 + 0])))
            total += min(1.5, t) * (0.5 + 0.5 * (1.0 - h))
        if total <= 0.35:
            return 0.0
        wkey = "wide_guard_w" if name == "wide guard" else "quick_guard_w"
        return float(weights.get(wkey, 0.35)) * max(0.0, total - 0.2) * _sf(prot_streak)
    if name in ("follow me", "rage powder"):
        partner = 1 - slot
        p_aim = _active_idx_by_side(ids, perspective, side, partner)[0]
        if p_aim < 0:
            return 0.0
        p_hp = max(0.02, min(1.0, float(floats[p_aim * 28 + 0])))
        p_single = incoming_threat(ids, floats, perspective, partner,
                                   "single", cache)
        self_single = incoming_threat(ids, floats, perspective, slot,
                                      "single", cache)
        if p_single <= 0.15:
            return 0.0
        before = min(self_single, hp_r) + min(p_single, p_hp)
        after = min(self_single + p_single, hp_r)
        saved = before - after
        ko_bonus = 0.30 if (p_single >= p_hp and saved > 0) else 0.0
        tgt_bonus = max(0.0, saved + ko_bonus)
        return float(weights.get("redirect_w", 0.35)) * min(1.2, tgt_bonus)
    if name == "helping hand":
        partner = 1 - slot
        p_aim = _active_idx_by_side(ids, perspective, side, partner)[0]
        if p_aim < 0 or float(floats[p_aim * 28 + 0]) <= 0.0:
            return 0.0
        pidx = 0 if side == perspective else 6
        pm = None
        for m in range(6):
            ii = (pidx + m) * 17
            if int(ids[ii + 12]) == partner and int(ids[ii]) != 0:
                pm = pidx + m
                break
        if pm is None:
            return 0.0
        best_total = 0.0
        for ms in range(4):
            mid2 = int(ids[pm * 17 + 5 + ms])
            if mid2 <= 0:
                continue
            inf2 = move_info(mid2)
            if inf2 is None or inf2["cat"] == 2 or inf2["bp"] <= 0:
                continue
            tot = 0.0
            for fs in (0, 1):
                faim = _active_idx_by_side(ids, perspective,
                                           1 - perspective, fs)[0]
                if faim < 0 or float(floats[faim * 28 + 0]) <= 0.0:
                    continue
                ds = _obs_damage_score_generic(ids, floats, perspective,
                                               perspective, partner, ms,
                                               1 - perspective, fs)
                if ds is not None:
                    spread = inf2["target"] in (
                        "alladjacent", "alladjacentfoes", "all")
                    tot += float(ds) * (0.75 if spread else 1.0)
            if tot > best_total:
                best_total = tot
        if best_total <= 0.25:
            return 0.0
        return float(weights.get("helping_w", 0.60)) * (
            0.5 * min(1.6, best_total))
    return 0.0


def switch_bonus(ids, floats, perspective, side, slot, team_idx, st, weights,
                 cache=None):
    if not weights.get("def_features", True):
        return 0.0
    aim = _active_idx_by_side(ids, perspective, side, slot)[0]
    if aim < 0:
        return 0.0
    hp_r = max(0.05, min(1.0, float(floats[aim * 28 + 0])))
    cur = incoming_threat(ids, floats, perspective, slot, "all", cache)
    if cur < max(0.75, hp_r * 0.75):
        return 0.0
    bench = bench_incoming_threat(ids, floats, perspective, team_idx, cache)
    if bench >= cur - 0.20:
        return 0.0
    saved = min(2.5, cur) - min(2.5, bench)
    surv = 0.45 if (cur >= hp_r * 0.95 and bench < hp_r * 0.95) else 0.0
    val = 0.55 * saved + surv
    if val <= 0.20:
        return 0.0
    return float(weights.get("switch_w", 0.45)) * min(1.25, val)


def move_components(ids, floats, perspective, side, slot, move_slot, mid,
                    st, weights, cache=None):
    info = move_info(mid)
    if info is None:
        return {"ally_bonus": 0.0, "block_pen": 0.0, "def_bonus": 0.0,
                "total": 0.0}
    def_bonus = _move_tactical_utility(ids, floats, perspective, side, slot,
                                       move_slot, mid, info, st, weights,
                                       cache)
    tcls = info["target"]
    if tcls in EXPLICIT_TARGET_CLASSES:
        tgts = valid_targets_for_move(st, perspective, side, slot, info)
        ally_us = []
        foe_bs = []
        for (ts, tsl) in tgts:
            u, b = target_effect(ids, floats, perspective, side, slot,
                                 move_slot, mid, ts, tsl, weights, info=info)
            if int(ts) == int(perspective):
                ally_us.append((u, b))
            else:
                foe_bs.append((u, b))
        ally_bonus = max([u for u, b in ally_us if u > 0.0] or [0.0])
        all_blocked = bool(foe_bs) and all(b.get("blocked") for u, b in foe_bs)
        block_pen = (-float(weights.get("blocked_pen", 0.8))
                     if all_blocked else 0.0)
        if not foe_bs:
            block_pen = 0.0
        return {"ally_bonus": ally_bonus, "block_pen": block_pen,
                "def_bonus": def_bonus,
                "total": ally_bonus + block_pen + def_bonus,
                "all_blocked": all_blocked}
    if tcls in ("alladjacent", "alladjacentfoes", "all"):
        sf = 0.75
        ally_bonus = 0.0
        for ts in (0, 1):
            for tsl in (0, 1):
                if ts == perspective and tsl == slot:
                    continue
                if ts == perspective and tcls == "alladjacentfoes":
                    continue
                ti = int(st.active_slots[ts][tsl])
                if ti < 0 or int(st.mons[ts][ti].hp) <= 0:
                    continue
                if ts == perspective:
                    u, b = target_effect(ids, floats, perspective, side,
                                         slot, move_slot, mid, ts, tsl,
                                         weights, info=info,
                                         spread_factor=sf)
                    if u > 0.0:
                        ally_bonus += u
        return {"ally_bonus": ally_bonus, "block_pen": 0.0,
                "def_bonus": def_bonus,
                "total": ally_bonus + def_bonus, "all_blocked": False}
    return {"ally_bonus": 0.0, "block_pen": 0.0, "def_bonus": def_bonus,
            "total": def_bonus}


def score_target_candidates(valid, ids, floats, perspective, side, slot,
                            move_slot, move_id, target_logits, weights,
                            info=None, ally_damage_penalty=None,
                            damage_weight=1.0, pol=None):
    """Generic mechanism/block target scoring for a valid candidate list.

    Shared by pick_target_tactical (sim state) and offline rare-tactic
    diagnostics (observation only). Preserves all candidates and never bans a
    legal target; only adjusts score when visible mechanics justify it.
    """
    info = info or move_info(move_id)
    if info is None:
        return [(float(target_logits[rel]), rel, tside, tslot)
                for rel, tside, tslot in valid]
    cls = info["target"]
    ally_only = cls in ("adjacentally", "adjacentallyorself")
    is_dmg = bool(info["cat"] != 2 and info["bp"] > 0)
    if info is not None and not is_dmg and not ally_only:
        scored = []
        for rel, tside, tslot in valid:
            tl = float(target_logits[rel])
            _u, b = target_effect(ids, floats, perspective, side, slot,
                                  move_slot, move_id, tside, tslot,
                                  weights, info=info)
            if tside != side and b.get("blocked"):
                scored.append((tl - float(weights.get("blocked_pen", 0.8)),
                               rel, tside, tslot))
            else:
                scored.append((tl, rel, tside, tslot))
        return scored
    if info is not None and not ally_only:
        is_fakeout = int(move_id) == 268
        scored = []
        ap = float(getattr(pol, "ally_damage_penalty", 5.0)
                   if ally_damage_penalty is None and pol is not None
                   else (5.0 if ally_damage_penalty is None
                         else ally_damage_penalty))
        for rel, tside, tslot in valid:
            _u, b = target_effect(ids, floats, perspective, side, slot,
                                  move_slot, move_id, tside, tslot,
                                  weights, info=info)
            tl = float(target_logits[rel])
            if tside == side:
                ds = float(b.get("ds", 0.0))
                benefit = float(b.get("benefit", 0.0))
                if is_fakeout:
                    scored.append((-1e9, rel, tside, tslot))
                    continue
                if benefit > 0.0 and not b.get("lethal"):
                    cost = 0.0 if b.get("immune") else (
                        float(weights.get("ally_cost", 1.0)) * ds)
                    bias = float(weights.get("trigger_target_bias", 0.0))
                    min_ben = float(weights.get(
                        "trigger_bias_min_benefit", 0.5))
                    max_ds = float(weights.get("trigger_bias_max_ds", 0.30))
                    min_pri = float(weights.get(
                        "trigger_bias_min_priority", 1.0))
                    prior = (bias * min(1.0, benefit)
                             if (benefit >= min_ben and ds <= max_ds
                                 and int(info["priority"]) >= min_pri)
                             else 0.0)
                    score = tl + benefit + prior - cost
                else:
                    score = tl - 0.25 - ap * ds
                scored.append((score, rel, tside, tslot))
            else:
                if is_fakeout and (b.get("blocked") or obs_priority_blocked(
                        ids, perspective, tside, tslot)):
                    scored.append((
                        tl - float(weights.get("blocked_pen", 0.8)),
                        rel, tside, tslot))
                    continue
                if is_fakeout and obs_type_eff(
                        ids, perspective, tside, tslot, 0) == 0.0:
                    scored.append((-1e9, rel, tside, tslot))
                    continue
                if b.get("blocked"):
                    scored.append((tl - float(weights.get("blocked_pen", 0.8)),
                                   rel, tside, tslot))
                    continue
                ds = float(b.get("ds", 0.0))
                pen = float(b.get("foe_pen", 0.0))
                if is_fakeout:
                    tm_i = _obs_active_index(
                        ids, perspective, tside, tslot)
                    threat = 0.0
                    if tm_i >= 0:
                        from policy import obs_target_threat_score
                        try:
                            threat = obs_target_threat_score(
                                ids, floats, perspective, tside, tslot)
                        except Exception:
                            threat = 0.0
                    ab_id = int(ids[tm_i * 17 + 2]) if tm_i >= 0 else 0
                    item_id = int(ids[tm_i * 17 + 3]) if tm_i >= 0 else 0
                    flinch_immune = (ab_id == 39 or item_id == 529)
                    if flinch_immune:
                        score = tl + 0.35 * ds - pen
                    else:
                        ko_bonus = 0.5 if threat >= 1.0 else 0.0
                        score = tl + 2.0 * threat + ko_bonus + 0.35 * ds - pen
                else:
                    score = tl + float(damage_weight) * ds - pen
                scored.append((score, rel, tside, tslot))
        return scored
    return [(float(target_logits[rel]), rel, tside, tslot)
            for rel, tside, tslot in valid]


def pick_target_tactical(pol, sim, st, side, slot, move_slot, move_id,
                         target_logits, rng, ids, floats, weights,
                         ally_damage_penalty=None):
    """obs_blend target picker with generic mechanism/block adjustments.

    Preserves all legal targets; only changes target scores when a mechanics
    trigger/block is visible in the observation.
    """
    cls = pol.move_targets.get(int(move_id), "")
    if cls not in EXPLICIT_TARGET_CLASSES:
        return 0xFF, 0xFF
    ally_only = cls in ("adjacentally", "adjacentallyorself")
    foe_only = cls in ("adjacentfoe",)
    valid = []
    for rel, tslot in ((0, 0), (1, 1), (2, 0), (3, 1)):
        tside = side if rel < 2 else 1 - side
        if ally_only and tside != side:
            continue
        if foe_only and tside == side:
            continue
        if tside == side and tslot == slot and cls != "adjacentallyorself":
            continue
        ti = int(st.active_slots[tside][tslot])
        if ti < 0 or int(st.mons[tside][ti].hp) <= 0:
            continue
        valid.append((rel, tside, tslot))
    if not valid:
        return 0xFF, 0xFF
    scored = score_target_candidates(
        valid, ids, floats, side, side, slot, move_slot, move_id,
        target_logits, weights, info=move_info(move_id),
        ally_damage_penalty=ally_damage_penalty,
        damage_weight=float(getattr(pol, "damage_weight", 1.0)), pol=pol)
    best = max(scored, key=lambda x: x[0])
    return best[2], best[3]
