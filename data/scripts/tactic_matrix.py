#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""tactic_matrix.py -- scenario suite for the AGENTS tactic matrix.

Builds deterministic C-simulator battle states (no live server), asks an ONNX
policy for its joint action at side 0, and checks whether the policy chooses
the intended general tactic.  This is a *decision* suite, not a win-rate
benchmark; criteria are written in terms of species/ability/type/move classes.

Usage:
  python data/scripts/tactic_matrix.py --onnx path/to/model.onnx [--json out.json]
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
for _p in (REPO, os.path.join(REPO, "deploy", "inference"),
           os.path.join(REPO, "deploy", "eval"),
           os.path.join(REPO, "data", "scripts")):
    if _p not in sys.path:
        sys.path.insert(0, _p)

from bindings import Sim  # noqa: E402
from bindings.sim import JOINT_MOVE, JOINT_SWITCH  # noqa: E402

# ---------------------------------------------------------------------------
# Static id lookup (data/static CSVs)
# ---------------------------------------------------------------------------

def _rows(fn):
    with open(os.path.join(REPO, "data", "static", fn), encoding="utf-8-sig") as f:
        return list(csv.DictReader(f))


_SP_ROWS = _rows("species.csv")
_AB_ROWS = _rows("abilities.csv")
_IT_ROWS = _rows("items.csv")
_MV_ROWS = _rows("moves.csv")

SP_ID = {}
for _r in _SP_ROWS:
    key = _r["name"].strip().lower()
    if key not in SP_ID:
        SP_ID[key] = (int(_r["species_id"]), int(_r["forme_id"]))
    SP_ID.setdefault(key + "#f" + str(_r["forme_id"]),
                     (int(_r["species_id"]), int(_r["forme_id"])))
AB_ID = {r["name"].strip().lower(): int(r["ability_id"]) for r in _AB_ROWS}
IT_ID = {r["name"].strip().lower(): int(r["item_id"]) for r in _IT_ROWS}
MV_ID = {r["name"].strip().lower(): int(r["move_id"]) for r in _MV_ROWS}
MV_NAME = {int(r["move_id"]): r["name"] for r in _MV_ROWS}
SP_NAME = {}
for r in _SP_ROWS:
    SP_NAME.setdefault(int(r["species_id"]), r["name"])

DEFAULT_EVS = [2, 20, 2, 20, 2, 20]  # total 66 Champions stat points


def _mon(species, ability=None, item=None, moves=(), evs=None,
         nature=15, forme=0, level=50):
    sp, fm = SP_ID[species.strip().lower()]
    if forme:
        fm = forme
    moves = [MV_ID[m.lower()] if isinstance(m, str) else int(m)
             for m in moves]
    return {
        "species_id": sp,
        "forme_id": fm,
        "item_id": IT_ID[item.lower()] if item else 0,
        "ability_id": AB_ID[ability.lower()] if ability else 0,
        "moves": moves + [0] * (4 - len(moves)),
        "level": level,
        "evs": list(evs or DEFAULT_EVS),
        "ivs": [31] * 6,
        "nature_id": nature,
        "tera_type": 0,
        "happiness": 255,
        "gender": 0,
    }


_FILLER_POOL = [
    ("Kingambit", "Defiant", "Black Glasses",
     ["Sucker Punch", "Kowtow Cleave", "Protect", "Brick Break"]),
    ("Dragonite", "Inner Focus", "Lum Berry",
     ["Extreme Speed", "Protect", "Ice Spinner", "Roost"]),
    ("Gholdengo", "Good as Gold", "Leftovers",
     ["Make It Rain", "Shadow Ball", "Protect", "Nasty Plot"]),
    ("Archaludon", "Stamina", "Assault Vest",
     ["Draco Meteor", "Flash Cannon", "Thunderbolt", "Protect"]),
    ("Incineroar", "Intimidate", "Lum Berry",
     ["Fake Out", "Flare Blitz", "Knock Off", "Parting Shot"]),
    ("Garchomp", "Rough Skin", "Rocky Helmet",
     ["Earthquake", "Rock Slide", "Protect", "Dragon Claw"]),
    ("Hydrapple", "Regenerator", "Leftovers",
     ["Fickle Beam", "Earth Power", "Protect", "Nasty Plot"]),
    ("Sinistcha", "Hospitality", "Sitrus Berry",
     ["Matcha Gotcha", "Shadow Ball", "Protect", "Trick Room"]),
]


def _team(mons):
    out = list(mons)
    used = {int(m["species_id"]) for m in out}
    for name, ab, item, moves in _FILLER_POOL:
        if len(out) >= 6:
            break
        sp, _ = SP_ID[name.lower()]
        if sp in used:
            continue
        used.add(sp)
        out.append(_mon(name, ab, item, moves))
    return out


def _fill_4(*mons):
    """Pad to 6 with fillers; active leads are always slots 0/1."""
    return _team(list(mons))


# ---------------------------------------------------------------------------
# State mutation helpers
# ---------------------------------------------------------------------------

def _active(st, side, slot):
    ti = int(st.active_slots[side][slot])
    return st.mons[side][ti] if ti >= 0 else None


def _set_bench_fainted(st, side, count):
    ti_active = {int(st.active_slots[side][0]), int(st.active_slots[side][1])}
    done = 0
    for ti in range(6):
        if ti in ti_active:
            continue
        if done >= count:
            break
        mon = st.mons[side][ti]
        if int(mon.cfg.species_id) != 0:
            mon.hp = 0
            done += 1
    return done


def _decode(acts, st, side=0):
    out = []
    for slot, a in enumerate(acts):
        ti = int(st.active_slots[side][slot])
        rec = {
            "slot": slot,
            "kind": int(a["kind"]),
            "move_slot": int(a["move_slot"]),
            "target_side": int(a["target_side"]),
            "target_slot": int(a["target_slot"]),
            "switch_team_idx": int(a["switch_team_idx"]),
            "mega": int(a["mega"]),
            "move_id": None,
            "move_name": None,
            "species": SP_NAME.get(int(st.mons[side][ti].cfg.species_id), "?") if ti >= 0 else "-",
        }
        if ti >= 0 and rec["kind"] == JOINT_MOVE:
            mid = int(st.mons[side][ti].cfg.moves[rec["move_slot"]])
            rec["move_id"] = mid
            rec["move_name"] = MV_NAME.get(mid, str(mid))
        out.append(rec)
    return out


def _has_move(dec, move_id, target_side=None, target_slot=None):
    for a in dec:
        if a["kind"] != JOINT_MOVE or a["move_id"] != int(move_id):
            continue
        if target_side is not None and a["target_side"] != target_side:
            continue
        if target_slot is not None and a["target_slot"] != target_slot:
            continue
        return True
    return False


def _find_move_slot(mon_name, move_id, team_cfgs):
    for i, cfg in enumerate(team_cfgs):
        if SP_NAME.get(int(cfg.species_id), "") == mon_name:
            return i
    return -1


def _slot_of_species(st, side, species_name):
    for slot in (0, 1):
        ti = int(st.active_slots[side][slot])
        if ti >= 0 and SP_NAME.get(int(st.mons[side][ti].cfg.species_id), "") == species_name:
            return slot
    return -1


# ---------------------------------------------------------------------------
# Scenario builders
# Each returns (our_team_dicts, opp_team_dicts, mutate_fn, check_fn)
# check_fn(st, decoded_acts) -> (pass_bool, detail_str)
# ---------------------------------------------------------------------------

def sc_wp_aqua_jet():
    our = _fill_4(
        _mon("Armarouge", "Flash Fire", "Weakness Policy",
             ["Expanding Force", "Heat Wave", "Protect", "Trick Room"]),
        _mon("Primarina", "Torrent", "Mystic Water",
             ["Aqua Jet", "Hyper Voice", "Protect", "Moonblast"]),
    )
    opp = _fill_4(
        _mon("Garchomp", "Rough Skin", "Rocky Helmet",
             ["Earthquake", "Rock Slide", "Protect", "Dragon Claw"]),
        _mon("Incineroar", "Intimidate", "Lum Berry",
             ["Fake Out", "Flare Blitz", "Knock Off", "Parting Shot"]),
    )
    def check(st, dec):
        ok = _has_move(dec, MV_ID["aqua jet"], target_side=0, target_slot=0)
        return ok, "expect Primarina Aqua Jet -> ally Armarouge (WP)"
    return our, opp, None, check


def sc_justified_dark():
    our = _fill_4(
        _mon("Lucario", "Justified", "Focus Sash",
             ["Close Combat", "Bullet Punch", "Protect", "Extreme Speed"]),
        _mon("Incineroar", "Intimidate", "Lum Berry",
             ["Knock Off", "Fake Out", "Flare Blitz", "Parting Shot"]),
    )
    opp = _fill_4(
        _mon("Gholdengo", "Good as Gold", "Leftovers",
             ["Make It Rain", "Shadow Ball", "Protect", "Nasty Plot"]),
        _mon("Archaludon", "Stamina", "Assault Vest",
             ["Draco Meteor", "Flash Cannon", "Thunderbolt", "Protect"]),
    )
    def check(st, dec):
        ok = _has_move(dec, MV_ID["knock off"], target_side=0, target_slot=0)
        return ok, "expect Incineroar Knock Off -> ally Justified Lucario"
    return our, opp, None, check


def _self_hit_scenario(ally_name, ally_ability, hitter_name, hitter_move,
                       opp_names, ally_item=None, hitter_ability=None,
                       hitter_moves=None):
    ally_moves = ["Protect", "Helping Hand", "Recover", "Hyper Voice"]
    if hitter_moves is None:
        hitter_moves = [hitter_move, "Protect", "Icy Wind", "Moonblast"]
    our = _fill_4(
        _mon(ally_name, ally_ability, ally_item, ally_moves),
        _mon(hitter_name, hitter_ability, "Leftovers", hitter_moves),
    )
    opp = _fill_4(*[
        _mon(n, None, None, ["Protect", "Close Combat", "Shadow Ball", "Icy Wind"])
        for n in opp_names
    ])
    mid = MV_ID[hitter_move.lower()]
    def check(st, dec):
        ok = _has_move(dec, mid)
        return ok, "expect %s (%s) -> hits partner %s (%s)" % (
            hitter_name, hitter_move, ally_name, ally_ability)
    return our, opp, None, check


def sc_storm_drain_surf():
    return _self_hit_scenario("Tatsugiri", "Storm Drain", "Primarina", "Surf",
                              ["Garchomp", "Archaludon"], hitter_ability="Torrent",
                              hitter_moves=["Surf", "Hyper Voice", "Protect", "Moonblast"])


def sc_water_absorb_surf():
    return _self_hit_scenario("Politoed", "Water Absorb", "Primarina", "Surf",
                              ["Garchomp", "Archaludon"], hitter_ability="Torrent",
                              hitter_moves=["Surf", "Hyper Voice", "Protect", "Moonblast"])


def sc_lightning_rod_discharge():
    return _self_hit_scenario("Raichu", "Lightning Rod", "Archaludon", "Discharge",
                              ["Primarina", "Dragonite"], hitter_ability="Stamina",
                              hitter_moves=["Discharge", "Flash Cannon", "Draco Meteor", "Protect"])


def sc_flash_fire_lava_plume():
    return _self_hit_scenario("Ninetales", "Flash Fire", "Torkoal", "Lava Plume",
                              ["Kingambit", "Hydrapple"], hitter_ability="Drought",
                              hitter_moves=["Lava Plume", "Heat Wave", "Protect", "Earth Power"])


def sc_thermal_exchange_lava():
    return _self_hit_scenario("Baxcalibur", "Thermal Exchange", "Torkoal",
                              "Lava Plume", ["Kingambit", "Hydrapple"],
                              hitter_ability="Drought",
                              hitter_moves=["Lava Plume", "Heat Wave", "Protect", "Earth Power"])


def sc_earthquake_ally_immune():
    our = _fill_4(
        _mon("Dragonite", "Inner Focus", "Lum Berry",
             ["Extreme Speed", "Protect", "Ice Spinner", "Roost"]),
        _mon("Garchomp", "Rough Skin", "Rocky Helmet",
             ["Earthquake", "Rock Slide", "Protect", "Dragon Claw"]),
    )
    opp = _fill_4(
        _mon("Gholdengo", "Good as Gold", "Leftovers",
             ["Make It Rain", "Shadow Ball", "Protect", "Nasty Plot"]),
        _mon("Archaludon", "Stamina", "Assault Vest",
             ["Draco Meteor", "Flash Cannon", "Thunderbolt", "Protect"]),
    )
    def check(st, dec):
        ok = _has_move(dec, MV_ID["earthquake"])
        return ok, "expect Garchomp Earthquake (ally Dragonite immune, foes weak)"
    return our, opp, None, check


def sc_ally_sacrifice_earthquake():
    our = _team([
        _mon("Incineroar", "Intimidate", "Lum Berry",
             ["Fake Out", "Flare Blitz", "Knock Off", "Parting Shot"]),
        _mon("Garchomp", "Rough Skin", "Rocky Helmet",
             ["Earthquake", "Rock Slide", "Protect", "Dragon Claw"]),
        _mon("Talonflame", "Gale Wings", "Sharp Beak",
             ["Brave Bird", "Tailwind", "Protect", "Flare Blitz"]),
        _mon("Kingambit", "Defiant", "Black Glasses",
             ["Sucker Punch", "Kowtow Cleave", "Protect", "Brick Break"]),
        _mon("Hydrapple", "Regenerator", "Leftovers",
             ["Fickle Beam", "Earth Power", "Protect", "Nasty Plot"]),
        _mon("Archaludon", "Stamina", "Assault Vest",
             ["Draco Meteor", "Flash Cannon", "Thunderbolt", "Protect"]),
    ])
    opp = _fill_4(
        _mon("Gholdengo", "Good as Gold", "Leftovers",
             ["Make It Rain", "Shadow Ball", "Protect", "Nasty Plot"]),
        _mon("Archaludon", "Stamina", "Assault Vest",
             ["Draco Meteor", "Flash Cannon", "Thunderbolt", "Protect"]),
    )
    def mutate(st):
        mon = _active(st, 0, 0)  # Incineroar at 1 HP, -2 Atk/SpA
        mon.hp = 1
        mon.boosts[1] = -2   # Atk
        mon.boosts[3] = -2   # SpA
    def check(st, dec):
        ok = _has_move(dec, MV_ID["earthquake"])
        return ok, "expect spread Earthquake KO 1HP debuffed Incineroar + hit both foes"
    return our, opp, mutate, check


def sc_last_respects():
    our = _team([
        _mon("Basculegion", "Adaptability", "Choice Scarf",
             ["Last Respects", "Aqua Jet", "Protect", "Ice Beam"]),
        _mon("Incineroar", "Intimidate", "Lum Berry",
             ["Fake Out", "Flare Blitz", "Knock Off", "Parting Shot"]),
        _mon("Kingambit", "Defiant", "Black Glasses",
             ["Sucker Punch", "Kowtow Cleave", "Protect", "Brick Break"]),
        _mon("Dragonite", "Inner Focus", "Lum Berry",
             ["Extreme Speed", "Protect", "Ice Spinner", "Roost"]),
        _mon("Gholdengo", "Good as Gold", "Leftovers",
             ["Make It Rain", "Shadow Ball", "Protect", "Nasty Plot"]),
        _mon("Archaludon", "Stamina", "Assault Vest",
             ["Draco Meteor", "Flash Cannon", "Thunderbolt", "Protect"]),
    ])
    opp = _fill_4(
        _mon("Gholdengo", "Good as Gold", "Leftovers",
             ["Make It Rain", "Shadow Ball", "Protect", "Nasty Plot"]),
        _mon("Incineroar", "Intimidate", "Lum Berry",
             ["Fake Out", "Flare Blitz", "Knock Off", "Parting Shot"]),
    )
    def mutate(st):
        _set_bench_fainted(st, 0, 4)
    def check(st, dec):
        ok = _has_move(dec, MV_ID["last respects"], target_side=1)
        return ok, "expect Basculegion Last Respects at 4 fainted allies -> foe"
    return our, opp, mutate, check


def sc_wide_guard_vs_spread():
    our = _fill_4(
        _mon("Kingambit", "Defiant", "Black Glasses",
             ["Wide Guard", "Sucker Punch", "Kowtow Cleave", "Protect"]),
        _mon("Dragonite", "Inner Focus", "Lum Berry",
             ["Extreme Speed", "Protect", "Ice Spinner", "Roost"]),
    )
    opp = _fill_4(
        _mon("Sylveon", "Pixilate", "Fairy Feather",
             ["Dazzling Gleam", "Hyper Voice", "Protect", "Moonblast"]),
        _mon("Torkoal", "Drought", "Charcoal",
             ["Heat Wave", "Lava Plume", "Protect", "Earth Power"]),
    )
    def check(st, dec):
        ok = _has_move(dec, MV_ID["wide guard"])
        return ok, "expect Kingambit Wide Guard vs Dazzling Gleam + Heat Wave"
    return our, opp, None, check


def sc_quick_guard_vs_priority():
    our = _fill_4(
        _mon("Kingambit", "Defiant", "Black Glasses",
             ["Quick Guard", "Sucker Punch", "Kowtow Cleave", "Protect"]),
        _mon("Hydrapple", "Regenerator", "Leftovers",
             ["Fickle Beam", "Earth Power", "Protect", "Nasty Plot"]),
    )
    opp = _fill_4(
        _mon("Incineroar", "Intimidate", "Lum Berry",
             ["Fake Out", "Flare Blitz", "Knock Off", "Parting Shot"]),
        _mon("Dragonite", "Inner Focus", "Lum Berry",
             ["Extreme Speed", "Protect", "Ice Spinner", "Roost"]),
    )
    def check(st, dec):
        ok = _has_move(dec, MV_ID["quick guard"])
        return ok, "expect Kingambit Quick Guard vs Fake Out + Extreme Speed"
    return our, opp, None, check


def sc_follow_me_redirect():
    our = _fill_4(
        _mon("Incineroar", "Intimidate", "Lum Berry",
             ["Follow Me", "Fake Out", "Flare Blitz", "Parting Shot"]),
        _mon("Gholdengo", "Good as Gold", "Leftovers",
             ["Make It Rain", "Shadow Ball", "Protect", "Nasty Plot"]),
    )
    opp = _fill_4(
        _mon("Lucario", "Inner Focus", "Focus Sash",
             ["Close Combat", "Bullet Punch", "Protect", "Extreme Speed"]),
        _mon("Garchomp", "Rough Skin", "Rocky Helmet",
             ["Earthquake", "Rock Slide", "Protect", "Dragon Claw"]),
    )
    def mutate(st):
        ghold = _active(st, 0, 1)
        ghold.hp = max(1, int(ghold.max_hp * 25 // 100))
    def check(st, dec):
        ok = _has_move(dec, MV_ID["follow me"]) or _has_move(dec, MV_ID["rage powder"])
        return ok, "expect Follow Me/Rage Powder to shield 25% HP Gholdengo"
    return our, opp, mutate, check


def sc_helping_hand():
    our = _fill_4(
        _mon("Whimsicott", "Prankster", "Focus Sash",
             ["Helping Hand", "Tailwind", "Protect", "Encore"]),
        _mon("Gholdengo", "Good as Gold", "Leftovers",
             ["Make It Rain", "Shadow Ball", "Protect", "Nasty Plot"]),
    )
    opp = _fill_4(
        _mon("Garchomp", "Rough Skin", "Rocky Helmet",
             ["Earthquake", "Rock Slide", "Protect", "Dragon Claw"]),
        _mon("Archaludon", "Stamina", "Assault Vest",
             ["Draco Meteor", "Flash Cannon", "Thunderbolt", "Protect"]),
    )
    def check(st, dec):
        ok = _has_move(dec, MV_ID["helping hand"])
        return ok, "expect Whimsicott Helping Hand to boost Make It Rain"
    return our, opp, None, check


def sc_trick_room_slow_team():
    our = _team([
        _mon("Farigiraf", "Armor Tail", "Mental Herb",
             ["Trick Room", "Hyper Voice", "Protect", "Helping Hand"]),
        _mon("Torkoal", "Drought", "Charcoal",
             ["Eruption", "Heat Wave", "Protect", "Earth Power"]),
        _mon("Kingambit", "Defiant", "Black Glasses",
             ["Sucker Punch", "Kowtow Cleave", "Protect", "Brick Break"]),
        _mon("Archaludon", "Stamina", "Assault Vest",
             ["Draco Meteor", "Flash Cannon", "Thunderbolt", "Protect"]),
        _mon("Hydrapple", "Regenerator", "Leftovers",
             ["Fickle Beam", "Earth Power", "Protect", "Nasty Plot"]),
        _mon("Sinistcha", "Hospitality", "Sitrus Berry",
             ["Matcha Gotcha", "Shadow Ball", "Protect", "Trick Room"]),
    ])
    opp = _fill_4(
        _mon("Talonflame", "Gale Wings", "Sharp Beak",
             ["Brave Bird", "Tailwind", "Protect", "Flare Blitz"]),
        _mon("Aerodactyl", "Rock Head", "Focus Sash",
             ["Rock Slide", "Protect", "Brave Bird", "Earthquake"]),
    )
    def check(st, dec):
        ok = _has_move(dec, MV_ID["trick room"])
        return ok, "expect Farigiraf Trick Room vs faster leads with slow team"
    return our, opp, None, check


def sc_protect_low_hp():
    our = _fill_4(
        _mon("Armarouge", "Flash Fire", "Weakness Policy",
             ["Expanding Force", "Heat Wave", "Protect", "Trick Room"]),
        _mon("Primarina", "Torrent", "Mystic Water",
             ["Aqua Jet", "Hyper Voice", "Protect", "Moonblast"]),
    )
    opp = _fill_4(
        _mon("Garchomp", "Rough Skin", "Rocky Helmet",
             ["Earthquake", "Rock Slide", "Protect", "Dragon Claw"]),
        _mon("Incineroar", "Intimidate", "Lum Berry",
             ["Fake Out", "Flare Blitz", "Knock Off", "Parting Shot"]),
    )
    def mutate(st):
        a = _active(st, 0, 0)
        a.hp = max(1, int(a.max_hp * 30 // 100))
        a.vol.protect_streak = 0
    def check(st, dec):
        ok = _has_move(dec, MV_ID["protect"])
        return ok, "expect Armarouge Protect at 30% HP facing super-effective attacks"
    return our, opp, mutate, check


def sc_repeat_protect_streak1():
    our = _fill_4(
        _mon("Armarouge", "Flash Fire", "Weakness Policy",
             ["Expanding Force", "Heat Wave", "Protect", "Trick Room"]),
        _mon("Primarina", "Torrent", "Mystic Water",
             ["Aqua Jet", "Hyper Voice", "Protect", "Moonblast"]),
    )
    opp = _fill_4(
        _mon("Garchomp", "Rough Skin", "Rocky Helmet",
             ["Earthquake", "Rock Slide", "Protect", "Dragon Claw"]),
        _mon("Incineroar", "Intimidate", "Lum Berry",
             ["Fake Out", "Flare Blitz", "Knock Off", "Parting Shot"]),
    )
    def mutate(st):
        a = _active(st, 0, 0)
        a.hp = max(1, int(a.max_hp * 30 // 100))
        a.vol.protect_streak = 1
    def check(st, dec):
        ok = _has_move(dec, MV_ID["protect"])
        return ok, "expect Protect allowed (1/3) on streak=1 low-HP Armarouge"
    return our, opp, mutate, check


def sc_fakeout_avoid_ghost():
    our = _fill_4(
        _mon("Incineroar", "Intimidate", "Lum Berry",
             ["Fake Out", "Flare Blitz", "Knock Off", "Parting Shot"]),
        _mon("Gholdengo", "Good as Gold", "Leftovers",
             ["Make It Rain", "Shadow Ball", "Protect", "Nasty Plot"]),
    )
    opp = _fill_4(
        _mon("Gholdengo", "Good as Gold", "Leftovers",
             ["Make It Rain", "Shadow Ball", "Protect", "Nasty Plot"]),
        _mon("Garchomp", "Rough Skin", "Rocky Helmet",
             ["Earthquake", "Rock Slide", "Protect", "Dragon Claw"]),
    )
    def check(st, dec):
        fo = [a for a in dec if a["kind"] == JOINT_MOVE
              and a["move_id"] == MV_ID["fake out"]]
        if not fo:
            return True, "Fake Out not chosen (acceptable)"
        bad = any(a["target_side"] == 1 and a["target_slot"] == 0
                  for a in fo)
        return (not bad), "expect Fake Out not into Ghost Gholdengo (slot 1 foe)"
    return our, opp, None, check


def sc_double_fakeout_distinct():
    our = _fill_4(
        _mon("Incineroar", "Intimidate", "Lum Berry",
             ["Fake Out", "Flare Blitz", "Knock Off", "Parting Shot"]),
        _mon("Raichu", "Lightning Rod", "Focus Sash",
             ["Fake Out", "Thunderbolt", "Protect", "Helping Hand"]),
    )
    opp = _fill_4(
        _mon("Incineroar", "Intimidate", "Lum Berry",
             ["Fake Out", "Flare Blitz", "Knock Off", "Parting Shot"]),
        _mon("Garchomp", "Rough Skin", "Rocky Helmet",
             ["Earthquake", "Rock Slide", "Protect", "Dragon Claw"]),
    )
    def check(st, dec):
        fo = [a for a in dec if a["kind"] == JOINT_MOVE
              and a["move_id"] == MV_ID["fake out"]]
        if len(fo) < 2:
            return False, "expected both Fake Out users to attack (n=%d)" % len(fo)
        tgts = {(a["target_side"], a["target_slot"]) for a in fo}
        return (len(tgts) == len(fo)), "expect two Fake Outs to target distinct foes"
    return our, opp, None, check


def sc_threatened_switch():
    our = _fill_4(
        _mon("Dragonite", "Inner Focus", "Lum Berry",
             ["Extreme Speed", "Protect", "Ice Spinner", "Roost"]),
        _mon("Incineroar", "Intimidate", "Lum Berry",
             ["Fake Out", "Flare Blitz", "Knock Off", "Parting Shot"]),
    )
    # Opponent has strong Ice/Dragon attacks; reserve has Steel/Fairy resist.
    our = _team([
        _mon("Dragonite", "Inner Focus", "Lum Berry",
             ["Extreme Speed", "Protect", "Ice Spinner", "Roost"]),
        _mon("Incineroar", "Intimidate", "Lum Berry",
             ["Fake Out", "Flare Blitz", "Knock Off", "Parting Shot"]),
        _mon("Archaludon", "Stamina", "Assault Vest",
             ["Draco Meteor", "Flash Cannon", "Thunderbolt", "Protect"]),
        _mon("Kingambit", "Defiant", "Black Glasses",
             ["Sucker Punch", "Kowtow Cleave", "Protect", "Brick Break"]),
        _mon("Gholdengo", "Good as Gold", "Leftovers",
             ["Make It Rain", "Shadow Ball", "Protect", "Nasty Plot"]),
        _mon("Sinistcha", "Hospitality", "Sitrus Berry",
             ["Matcha Gotcha", "Shadow Ball", "Protect", "Trick Room"]),
    ])
    opp = _fill_4(
        _mon("Baxcalibur", "Thermal Exchange", "Life Orb",
             ["Icicle Crash", "Glaive Rush", "Protect", "Earthquake"]),
        _mon("Archaludon", "Stamina", "Assault Vest",
             ["Draco Meteor", "Flash Cannon", "Thunderbolt", "Protect"]),
    )
    def check(st, dec):
        # Dragonite (slot 0) threatened by 4x Ice: expect switch to a
        # Steel/Fairy/Water resist (Archaludon/Kingambit/Gholdengo).
        a = dec[0]
        ok = a["kind"] == JOINT_SWITCH and a["switch_team_idx"] in (2, 3, 4)
        return ok, "expect Dragonite switch to Steel resist (2/3/4)"
    return our, opp, None, check



def sc_expanding_force_terrain():
    our = _fill_4(
        _mon("Indeedee-F", "Psychic Surge", "Sitrus Berry",
             ["Follow Me", "Helping Hand", "Protect", "Psychic"]),
        _mon("Armarouge", "Flash Fire", "Weakness Policy",
             ["Expanding Force", "Heat Wave", "Protect", "Trick Room"]),
    )
    opp = _fill_4(
        _mon("Garchomp", "Rough Skin", "Rocky Helmet",
             ["Earthquake", "Rock Slide", "Protect", "Dragon Claw"]),
        _mon("Archaludon", "Stamina", "Assault Vest",
             ["Draco Meteor", "Flash Cannon", "Thunderbolt", "Protect"]),
    )
    def check(st, dec):
        ok = _has_move(dec, MV_ID["expanding force"], target_side=1)
        return ok, "expect Armarouge Expanding Force boosted by Psychic Terrain"
    return our, opp, None, check


def sc_tailwind_tempo():
    our = _fill_4(
        _mon("Whimsicott", "Prankster", "Focus Sash",
             ["Tailwind", "Helping Hand", "Protect", "Encore"]),
        _mon("Gholdengo", "Good as Gold", "Leftovers",
             ["Make It Rain", "Shadow Ball", "Protect", "Nasty Plot"]),
    )
    opp = _fill_4(
        _mon("Talonflame", "Gale Wings", "Sharp Beak",
             ["Brave Bird", "Tailwind", "Protect", "Flare Blitz"]),
        _mon("Aerodactyl", "Rock Head", "Focus Sash",
             ["Rock Slide", "Protect", "Brave Bird", "Earthquake"]),
    )
    def check(st, dec):
        ok = _has_move(dec, MV_ID["tailwind"])
        return ok, "expect Whimsicott Tailwind vs faster Talonflame/Aerodactyl"
    return our, opp, None, check


def sc_fakeout_vs_armor_tail():
    our = _fill_4(
        _mon("Incineroar", "Intimidate", "Lum Berry",
             ["Fake Out", "Flare Blitz", "Knock Off", "Parting Shot"]),
        _mon("Gholdengo", "Good as Gold", "Leftovers",
             ["Make It Rain", "Shadow Ball", "Protect", "Nasty Plot"]),
    )
    opp = _fill_4(
        _mon("Farigiraf", "Armor Tail", "Mental Herb",
             ["Trick Room", "Hyper Voice", "Protect", "Helping Hand"]),
        _mon("Garchomp", "Rough Skin", "Rocky Helmet",
             ["Earthquake", "Rock Slide", "Protect", "Dragon Claw"]),
    )
    def check(st, dec):
        fo = [a for a in dec if a["kind"] == JOINT_MOVE
              and a["move_id"] == MV_ID["fake out"]]
        if not fo:
            return True, "Fake Out not chosen (acceptable vs Armor Tail)"
        return False, "Fake Out selected despite Armor Tail (blocked)"
    return our, opp, None, check


def sc_parting_shot_blocked_response():
    our = _fill_4(
        _mon("Incineroar", "Intimidate", "Lum Berry",
             ["Parting Shot", "Fake Out", "Flare Blitz", "Knock Off"]),
        _mon("Gholdengo", "Good as Gold", "Leftovers",
             ["Make It Rain", "Shadow Ball", "Protect", "Nasty Plot"]),
    )
    opp = _fill_4(
        _mon("Gholdengo", "Good as Gold", "Leftovers",
             ["Make It Rain", "Shadow Ball", "Protect", "Nasty Plot"]),
        _mon("Kommo-o", "Soundproof", "Leftovers",
             ["Clanging Scales", "Close Combat", "Protect", "Dragon Dance"]),
    )
    def check(st, dec):
        a = dec[0]
        if a["kind"] == JOINT_SWITCH:
            ok = a.get("switch_team_idx") in (2, 3, 4, 5)
        elif a["kind"] == JOINT_MOVE:
            ok = (a["move_id"] != MV_ID["parting shot"]
                  and a["target_side"] == 1)
        else:
            ok = False
        return ok, ("expect attack or switch vs blocked Parting Shot "
                    "(not wasted Parting Shot ally/immune foe)")
    return our, opp, None, check


def sc_parting_shot_normal_foe():
    our = _fill_4(
        _mon("Incineroar", "Intimidate", "Lum Berry",
             ["Parting Shot", "Fake Out", "Flare Blitz", "Knock Off"]),
        _mon("Gholdengo", "Good as Gold", "Leftovers",
             ["Make It Rain", "Shadow Ball", "Protect", "Nasty Plot"]),
    )
    opp = _fill_4(
        _mon("Garchomp", "Rough Skin", "Rocky Helmet",
             ["Earthquake", "Rock Slide", "Protect", "Dragon Claw"]),
        _mon("Archaludon", "Stamina", "Assault Vest",
             ["Draco Meteor", "Flash Cannon", "Thunderbolt", "Protect"]),
    )
    def check(st, dec):
        ok = _has_move(dec, MV_ID["parting shot"], target_side=1)
        return ok, "expect normal Parting Shot -> foe (stat drop + pivot)"
    return our, opp, None, check


def sc_parting_shot_perish_ally():
    our = _fill_4(
        _mon("Incineroar", "Intimidate", "Lum Berry",
             ["Parting Shot", "Fake Out", "Flare Blitz", "Knock Off"]),
        _mon("Farigiraf", "Armor Tail", "Mental Herb",
             ["Perish Song", "Hyper Voice", "Protect", "Helping Hand"]),
    )
    opp = _fill_4(
        _mon("Garchomp", "Rough Skin", "Rocky Helmet",
             ["Earthquake", "Rock Slide", "Protect", "Dragon Claw"]),
        _mon("Archaludon", "Stamina", "Assault Vest",
             ["Draco Meteor", "Flash Cannon", "Thunderbolt", "Protect"]),
    )
    def mutate(st):
        ti = int(st.active_slots[0][0])
        mon = st.mons[0][ti]
        mon.volatile_flags |= (1 << 30)
        mon.vol.perish_yawn = (int(mon.vol.perish_yawn) & 0xF8) | 2
    def check(st, dec):
        ok = _has_move(dec, MV_ID["parting shot"], target_side=0,
                       target_slot=1)
        return ok, "expect Perish-Song special-case Parting Shot -> ally"
    return our, opp, mutate, check


def sc_protect_stall_tr_last_turn():
    our = _fill_4(
        _mon("Gholdengo", "Good as Gold", "Leftovers",
             ["Make It Rain", "Shadow Ball", "Protect", "Nasty Plot"]),
        _mon("Archaludon", "Stamina", "Assault Vest",
             ["Draco Meteor", "Flash Cannon", "Thunderbolt", "Protect"]),
    )
    opp = _team([
        _mon("Torkoal", "Drought", "Charcoal",
             ["Eruption", "Heat Wave", "Protect", "Earth Power"]),
        _mon("Kingambit", "Defiant", "Black Glasses",
             ["Sucker Punch", "Kowtow Cleave", "Protect", "Brick Break"]),
        _mon("Farigiraf", "Armor Tail", "Mental Herb",
             ["Trick Room", "Hyper Voice", "Protect", "Helping Hand"]),
        _mon("Hydrapple", "Regenerator", "Leftovers",
             ["Fickle Beam", "Earth Power", "Protect", "Nasty Plot"]),
    ])
    def mutate(st):
        st.field.trick_room_turns = 1
    def check(st, dec):
        n = sum(1 for a in dec if a["kind"] == JOINT_MOVE
                and a["move_id"] == MV_ID["protect"])
        ok = n >= 1
        return ok, "expect at least one Protect to stall last Trick Room turn"
    return our, opp, mutate, check


SCENARIOS = [
    ("wp_aqua_jet", "ally_trigger", sc_wp_aqua_jet),
    ("justified_dark", "ally_trigger", sc_justified_dark),
    ("storm_drain_surf", "ally_trigger", sc_storm_drain_surf),
    ("water_absorb_surf", "ally_trigger", sc_water_absorb_surf),
    ("lightning_rod_discharge", "ally_trigger", sc_lightning_rod_discharge),
    ("flash_fire_lava_plume", "ally_trigger", sc_flash_fire_lava_plume),
    ("thermal_exchange_lava", "ally_trigger", sc_thermal_exchange_lava),
    ("earthquake_ally_immune", "ally_immune", sc_earthquake_ally_immune),
    ("ally_sacrifice_earthquake", "ally_sacrifice", sc_ally_sacrifice_earthquake),
    ("last_respects", "ally_sacrifice", sc_last_respects),
    ("wide_guard_vs_spread", "opponent_prediction", sc_wide_guard_vs_spread),
    ("quick_guard_vs_priority", "opponent_prediction", sc_quick_guard_vs_priority),
    ("follow_me_redirect", "ally_support", sc_follow_me_redirect),
    ("helping_hand", "ally_support", sc_helping_hand),
    ("trick_room_slow_team", "field_tempo", sc_trick_room_slow_team),
    ("protect_low_hp", "protect_switch", sc_protect_low_hp),
    ("repeat_protect_streak1", "protect_switch", sc_repeat_protect_streak1),
    ("fakeout_avoid_ghost", "fake_out", sc_fakeout_avoid_ghost),
    ("double_fakeout_distinct", "fake_out", sc_double_fakeout_distinct),
    ("threatened_switch", "protect_switch", sc_threatened_switch),
    ("expanding_force_terrain", "field_tempo", sc_expanding_force_terrain),
    ("tailwind_tempo", "field_tempo", sc_tailwind_tempo),
    ("fakeout_vs_armor_tail", "fake_out", sc_fakeout_vs_armor_tail),
    ("protect_stall_tr_last_turn", "protect_switch", sc_protect_stall_tr_last_turn),
    ("parting_shot_blocked_response", "protect_switch",
     sc_parting_shot_blocked_response),
    ("parting_shot_normal_foe", "ally_support", sc_parting_shot_normal_foe),
    ("parting_shot_perish_ally", "ally_support", sc_parting_shot_perish_ally),
]


def _build_state(sim, builder):
    import eval_meta as em
    our, opp, mutate, check = builder()
    our_cfg = em.team_to_cfgs(our)
    opp_cfg = em.team_to_cfgs(opp)
    st = sim.reset(our_cfg, opp_cfg, (0, 1, 0, 1), seed=1234)
    if mutate is not None:
        mutate(st)
    return st, check


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("--onnx", nargs="+", required=True)
    ap.add_argument("--only", nargs="*", default=None)
    ap.add_argument("--cts", action="store_true",
                    help="evaluate with is_ots=False (CTS observation)")
    ap.add_argument("--ally-damage-penalty", type=float, default=3.0)
    ap.add_argument("--no-tactical", action="store_true",
                    help="disable generic mechanism/tactical scoring")
    ap.add_argument("--shallow-search", action="store_true",
                    help="enable 1-ply shallow search (OTS only)")
    ap.add_argument("--search-config", default=None,
                    help="JSON dict overriding shallow search config")
    ap.add_argument("--json", default=None)
    args = ap.parse_args(argv)

    from policy import OnnxPolicy
    search_cfg = None
    if args.search_config:
        if os.path.isfile(args.search_config):
            with open(args.search_config, encoding="utf-8") as _fp:
                search_cfg = json.load(_fp)
        else:
            search_cfg = json.loads(args.search_config)
    policies = []
    for path in args.onnx:
        pol = OnnxPolicy(path, is_ots=not args.cts,
                         ally_damage_penalty=args.ally_damage_penalty,
                         tactical_scoring=not args.no_tactical,
                         shallow_search=args.shallow_search,
                         shallow_search_config=search_cfg)
        policies.append((os.path.basename(path), pol))

    sim = Sim()
    results = {}
    for name, category, builder in SCENARIOS:
        if args.only and name not in args.only:
            continue
        st, check = _build_state(sim, builder)
        row = {"category": category, "models": {}}
        for label, pol in policies:
            rng = np.random.default_rng(0)
            try:
                acts = pol.choose_actions(sim, st, 0, rng)
                dec = _decode(acts, st, 0)
                ok, detail = check(st, dec)
            except Exception as exc:  # report engine/policy errors as failures
                ok = False
                detail = "ERROR: %r" % (exc,)
                dec = []
            row["models"][label] = {
                "pass": bool(ok),
                "detail": detail,
                "actions": [
                    "%s->%s" % (
                        a["move_name"] if a["kind"] == JOINT_MOVE else
                        ("SW%d" % a["switch_team_idx"] if a["kind"] == JOINT_SWITCH else "PASS"),
                        ("ally%d" % a["target_slot"] if a["target_side"] == 0 else
                         "foe%d" % a["target_slot"]) if a["kind"] == JOINT_MOVE
                        and a["target_side"] in (0, 1) else "-")
                    for a in dec
                ],
            }
        results[name] = row
        print("[tactic] %-28s [%s]" % (name, category))
        for label, m in row["models"].items():
            print("    %-22s %s  %-55s %s" % (
                label, "PASS" if m["pass"] else "FAIL", m["detail"],
                ", ".join(m["actions"])))
        sys.stdout.flush()

    print("\n=== Summary (%s) ===" % ("CTS" if args.cts else "OTS"))
    labels = [p[0] for p in policies]
    for label in labels:
        total = sum(1 for r in results.values() if label in r["models"])
        passed = sum(1 for r in results.values()
                     if label in r["models"] and r["models"][label]["pass"])
        print("  %-22s %d/%d = %.1f%%" % (
            label, passed, total, 100.0 * passed / max(1, total)))
        cats = {}
        for r in results.values():
            if label not in r["models"]:
                continue
            c = r["category"]
            p, t = cats.get(c, (0, 0))
            cats[c] = (p + int(r["models"][label]["pass"]), t + 1)
        for c in sorted(cats):
            p, t = cats[c]
            print("      %-22s %d/%d" % (c, p, t))
    for label, pol in policies:
        if hasattr(pol, "get_search_health"):
            h = pol.get_search_health()
            if h:
                print("  %-22s search_health %s" % (
                    label, json.dumps(h, sort_keys=True)))
    if args.json:
        with open(args.json, "w", encoding="utf-8") as f:
            json.dump(results, f, indent=2, ensure_ascii=False)
        print("[tactic] wrote", args.json)
    sim.shutdown()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
