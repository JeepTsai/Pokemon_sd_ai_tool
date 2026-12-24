#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""selfplay_utils.py -- torch-free helpers for selfplay/RL scripts.

Shared by gen_selfplay.py and train_ppo.py so target legality and bring-4
preview ordering do not drift between training and live/eval.
"""
from __future__ import annotations

import os
import sys

import numpy as np

REPO = os.path.abspath(os.path.join(os.path.dirname(__file__),
                                    os.pardir, os.pardir))
_SHOWDOWN = os.path.join(REPO, "deploy", "showdown")
if _SHOWDOWN not in sys.path:
    sys.path.insert(0, _SHOWDOWN)

EXPLICIT_TARGET_CLASSES = {
    "normal", "any", "adjacentfoe", "randomnormal",
    "adjacentally", "adjacentallyorself",
}


def explicit_target_candidates(st, side, slot, tclass):
    """Return legal (rel, target_side, target_slot) for explicit targets.

    Mirrors deploy/inference/policy.py:_pick_target legality: adjacentally
    and adjacentallyorself exclude foes; adjacentfoe excludes allies; self
    target is allowed only for adjacentallyorself; fainted targets skipped.
    `rel` matches the model target head index (0 ally0, 1 ally1, 2 foe0,
    3 foe1).
    """
    if tclass not in EXPLICIT_TARGET_CLASSES:
        return []
    cands = [(0, side, 0), (1, side, 1),
             (2, 1 - side, 0), (3, 1 - side, 1)]
    ally_only = tclass in ("adjacentally", "adjacentallyorself")
    foe_only = tclass == "adjacentfoe"
    out = []
    for rel, ts, tslot in cands:
        if ally_only and ts != side:
            continue
        if foe_only and ts == side:
            continue
        if ts == side and tslot == slot and tclass != "adjacentallyorself":
            continue
        ti = int(st.active_slots[ts][tslot])
        if ti < 0 or int(st.mons[ts][ti].hp) <= 0:
            continue
        out.append((rel, ts, tslot))
    return out


def preview_order(team_dicts, opp_team, strategy, names, rng, is_ots):
    """Choose 4 brought (leads first 2) from a 6-mon team.

    Matches deploy/eval/eval_cross_team.py:_preview_order and live
    heuristic preview. ``rng`` is a numpy RandomState/Generator with
    permutation/randint support.
    """
    if strategy == "fixed":
        return [0, 1, 2, 3]
    if strategy == "random":
        return [int(x) for x in rng.permutation(len(team_dicts))[:4]]
    if strategy == "heur":
        import team as team_lib
        opp_sp = [names.species.get(
            (int(m["species_id"]), int(m.get("forme_id", 0))), "")
            for m in opp_team]
        opp_sets = (team_lib.meta_team_to_sets(opp_team, names)
                    if is_ots else None)
        return [int(x) for x in team_lib.choose_team_order(
            team_dicts, opp_sp, 4, names, opp_sets=opp_sets)]
    raise ValueError(f"unknown preview strategy: {strategy!r}")
