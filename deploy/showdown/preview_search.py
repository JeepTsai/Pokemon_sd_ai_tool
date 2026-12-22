#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""preview_search.py — C-sim rollout team-preview (bring 4 / lead 2) search.

Uses the same mirror C simulator + OnnxPolicy as live battles to score
candidate 4-mon subsets / ordered lead pairs against the opponent's
heuristic preview order when OTS showteam sets are available.  Falls back to
the existing heuristic (`choose_team_order`) when sets are unavailable or
time budget is exceeded.

Generic mechanism only: no species/team whitelist or hardcoded strategy.
"""
from __future__ import annotations

import copy
import itertools
import time

import numpy as np

from bindings import JointChoice, MonConfig  # noqa: E402
from bindings.sim import JOINT_NONE  # noqa: E402
from team import choose_team_order  # noqa: E402


def _fill_choice(choice, acts):
    for side in (0, 1):
        for slot in (0, 1):
            a = acts[side][slot]
            ja = choice.act[side][slot]
            ja.kind = int(a["kind"])
            ja.move_slot = int(a["move_slot"])
            ja.target_side = int(a["target_side"])
            ja.target_slot = int(a["target_slot"])
            ja.mega = int(a["mega"])
            ja.tera = int(a["tera"])
            ja.switch_team_idx = int(a["switch_team_idx"])


def _handle_replacements(sim, st, rng):
    reps = []
    for side in (0, 1):
        a0 = int(st.active_slots[side][0])
        a1 = int(st.active_slots[side][1])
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
        if sim.replace_apply(st, side, slot, idx) == 0:
            applied = True
    if applied:
        sim.replace_commit(st)


def _run_sim_game(sim, ca, cb, seed, policy, is_ots, rng=None, max_turns=80):
    # Fresh per-game RNG so candidate scores are independent of evaluation
    # order / time-budget truncation; policy.is_ots always restored.
    if rng is None:
        rng = np.random.default_rng((int(seed) ^ 0x5BD1E995) & 0xFFFFFFFF)
    st = sim.reset(ca, cb, (0, 1, 0, 1), seed=seed)
    old_ots = getattr(policy, "is_ots", True)
    policy.is_ots = bool(is_ots)
    try:
        for _ in range(max_turns):
            if int(st.game_over) != 0:
                break
            acts = {
                0: policy.choose_actions(sim, st, 0, rng),
                1: policy.choose_actions(sim, st, 1, rng),
            }
            ch = JointChoice()
            _fill_choice(ch, acts)
            rc = sim.step(st, ch)
            if rc != 0:
                rc = sim.step(st, sim.default_choice(JOINT_NONE))
                if rc != 0:
                    break
            _handle_replacements(sim, st, rng)
    finally:
        policy.is_ots = old_ots
    if int(st.game_over) == 0:
        return -1
    return int(st.winner)


def _dicts_to_cfgs(team_dicts):
    out = []
    for d in list(team_dicts)[:6]:
        m = MonConfig()
        m.species_id = int(d.get("species_id", 0))
        m.forme_id = int(d.get("forme_id", 0))
        m.item_id = int(d.get("item_id", 0))
        m.ability_id = int(d.get("ability_id", 0))
        moves = sorted(int(mv) for mv in (d.get("moves") or [])
                       if int(mv) > 0)[:4]
        for i, mv in enumerate(moves):
            m.moves[i] = mv
        m.level = int(d.get("level", 50))
        evs = list(d.get("evs") or [0] * 6)
        ivs = list(d.get("ivs") or [31] * 6)
        for i in range(6):
            m.evs[i] = int(evs[i]) if i < len(evs) else 0
            m.ivs[i] = int(ivs[i]) if i < len(ivs) else 31
        m.nature_id = int(d.get("nature_id", 0))
        m.tera_type = int(d.get("tera_type", 0))
        m.happiness = int(d.get("happiness", 255))
        m.gender = int(d.get("gender", 0))
        out.append(m)
    while len(out) < 6:
        out.append(MonConfig())
    return out


def _cfg_to_dict(c):
    return {
        "species_id": int(c.species_id), "forme_id": int(c.forme_id),
        "item_id": int(c.item_id), "ability_id": int(c.ability_id),
        "moves": [int(c.moves[i]) for i in range(4) if int(c.moves[i]) > 0],
        "level": int(c.level), "evs": [int(c.evs[i]) for i in range(6)],
        "ivs": [int(c.ivs[i]) for i in range(6)],
        "nature_id": int(c.nature_id), "tera_type": int(c.tera_type),
        "happiness": int(c.happiness), "gender": int(c.gender),
    }


def _ordered_cfgs(cfgs, order):
    out = [MonConfig() for _ in range(6)]
    for pos, idx in enumerate(list(order)[:4]):
        out[pos] = cfgs[int(idx)]
    return out


def _opponent_cfgs(opp_sets, tables):
    """Build opponent MonConfig list matching live mirror preprocessing.

    Deep-copies showteam sets, canonicalises move slots by move_id, fills
    missing Stat Points with mirror._default_spread_for_set (actual move
    physical/special aware), then team_from_sets with no extra inference.
    """
    import replay_to_sim as r2s
    from mirror import _default_spread_for_set
    sets = copy.deepcopy(list(opp_sets))
    for s in sets:
        if isinstance(s, dict) and not s.get("evs"):
            s["evs"] = _default_spread_for_set(s, tables)
            s["ivs"] = [31] * 6
    r2s._canonicalize_moves(sets, tables)
    return r2s.team_from_sets(
        sets, tables, infer_stat_points_flag=False)


def choose_preview_simsearch(agent, opp_sets, opp_species, max_choose=4,
                             time_budget=10.0, seeds_per_candidate=2,
                             info=None):
    """Return 0-based ordered list of brought 4 (leads first) or None."""
    t0 = time.monotonic()
    if int(max_choose) != 4:
        if info is not None:
            info["preview_reason"] = "max_choose_not_4"
        return None
    if not opp_sets or len(opp_sets) < 4:
        if info is not None:
            info["preview_reason"] = "no_showteam_sets"
        return None
    sim = getattr(agent, "sim", None)
    policy = getattr(agent, "policy", None)
    tables = getattr(agent, "tables", None)
    names = getattr(agent, "names", None)
    our_dicts = getattr(agent, "our_team_dicts", None)
    if sim is None or policy is None or tables is None or names is None \
            or not our_dicts or len(our_dicts) != 6:
        if info is not None:
            info["preview_reason"] = "invalid_agent_or_team"
        return None
    try:
        opp_cfgs = _opponent_cfgs(opp_sets, tables)
    except Exception:
        if info is not None:
            info["preview_reason"] = "opp_cfg_failed"
        return None
    if len(opp_cfgs) < 6 or sum(
            1 for c in opp_cfgs if int(c.species_id) > 0) < 4:
        if info is not None:
            info["preview_reason"] = "opp_incomplete"
        return None
    try:
        our_cfgs = _dicts_to_cfgs(our_dicts)
        opp_dicts = [_cfg_to_dict(c) for c in opp_cfgs]
        our_species = [names.species.get(
            (int(d.get("species_id", 0)), int(d.get("forme_id", 0))), "")
            for d in our_dicts]
        opp_order = choose_team_order(
            opp_dicts, our_species, 4, names,
            opp_sets=getattr(agent, "our_sets", None))
        opp_cfg = _ordered_cfgs(opp_cfgs, opp_order)
        opp_sp = [names.species.get(
            (int(d.get("species_id", 0)), int(d.get("forme_id", 0))), "")
            for d in opp_dicts]
    except Exception:
        if info is not None:
            info["preview_reason"] = "setup_failed"
        return None
    is_ots = True
    subsets = list(itertools.combinations(range(6), 4))
    best = None
    for si, comb in enumerate(subsets):
        if time.monotonic() - t0 > time_budget:
            break
        sub_dicts = [our_dicts[i] for i in comb]
        try:
            sub_order = choose_team_order(
                sub_dicts, opp_sp, 4, names, opp_sets=opp_sets)
            order_orig = [comb[int(k)] for k in sub_order]
        except Exception:
            order_orig = list(comb)
        cfg = _ordered_cfgs(our_cfgs, order_orig)
        score = 0.0
        played = 0
        for k in range(max(1, int(seeds_per_candidate))):
            if time.monotonic() - t0 > time_budget:
                break
            seed = (0x9E3779B1 ^ (si * 101 + k * 13)) & 0xFFFFFFFF
            w = _run_sim_game(sim, cfg, opp_cfg, seed, policy, is_ots)
            played += 1
            if w == 0:
                score += 1.0
            elif w < 0:
                score += 0.5
        if played <= 0:
            break
        key = (score / played, -si)
        if best is None or key > best[0]:
            best = (key, comb, order_orig)
    if best is None:
        if info is not None:
            info["preview_reason"] = "no_subset_evaluated"
        return None
    comb = best[1]
    best2 = None
    for li, (a, b) in enumerate(itertools.permutations(comb, 2)):
        if time.monotonic() - t0 > time_budget:
            break
        order_orig = [a, b] + [x for x in comb if x not in (a, b)]
        cfg = _ordered_cfgs(our_cfgs, order_orig)
        score = 0.0
        played = 0
        for k in range(max(1, int(seeds_per_candidate))):
            if time.monotonic() - t0 > time_budget:
                break
            seed = (0x9E3779B1 ^ (50000 + li * 101 + k * 13)) & 0xFFFFFFFF
            w = _run_sim_game(sim, cfg, opp_cfg, seed, policy, is_ots)
            played += 1
            if w == 0:
                score += 1.0
            elif w < 0:
                score += 0.5
        if played <= 0:
            break
        key = (score / played, -li)
        if best2 is None or key > best2[0]:
            best2 = (key, order_orig)
    if best2 is None:
        out = best[2]
    else:
        out = best2[1]
    if info is not None:
        info["preview_elapsed"] = round(time.monotonic() - t0, 2)
        info["preview_order"] = list(out)
    return out
