#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""gen_tactic_dataset.py -- synthetic scenario training rows for rare tactics.

Generates randomized C-simulator states from general tactic templates (ally
trigger abilities, spread hits, Last Respects, Wide/Quick Guard, Follow Me,
Helping Hand, Trick Room, Tailwind, Protect, threatened switch, Fake Out) and
labels the slot whose action should implement the tactic.  The other slot is
marked kind=NONE so its action loss is masked; the sample_weight column lets
the trainer down-weight probabilistic tactics (e.g. repeat Protect).

Output NPZ matches build_bc_dataset bc_npz_v1 schema and can be merged with a
real BC dataset via merge_bc_datasets.py.
"""
from __future__ import annotations

import argparse
import csv
import json
import os
import sys
import time

import numpy as np

REPO = os.path.abspath(os.path.join(os.path.dirname(__file__),
                                    os.pardir, os.pardir))
for _p in (REPO, os.path.join(REPO, "deploy", "inference"),
           os.path.join(REPO, "deploy", "eval"),
           os.path.join(REPO, "data", "scripts")):
    if _p not in sys.path:
        sys.path.insert(0, _p)

import build_bc_dataset as bcd  # noqa: E402
import tactic_matrix as tm  # noqa: E402
from bindings import Sim  # noqa: E402
from bindings.sim import JOINT_MOVE, JOINT_SWITCH  # noqa: E402

rng = np.random.default_rng(20261222)

# ---------------------------------------------------------------------------
# Static metadata
# ---------------------------------------------------------------------------

def _rows(fn):
    return tm._rows(fn)


SP_ROWS = _rows("species.csv")
AB_ROWS = _rows("abilities.csv")
IT_ROWS = _rows("items.csv")
MV_ROWS = _rows("moves.csv")

SP_BY_ID = {int(r["species_id"]): r for r in SP_ROWS if int(r["forme_id"]) == 0}
SPECIES_ABILITIES = {}
SPECIES_TYPES = {}
SPECIES_SPEED = {}
for r in SP_ROWS:
    key = r["name"].strip().lower()
    if key in SPECIES_ABILITIES:
        continue
    SPECIES_ABILITIES[key] = [int(x) for x in r["abilities"].split("/")
                              if x.isdigit() and int(x) > 0]
    SPECIES_TYPES[key] = [t.strip().lower() for t in r["types"].split("/")]
    try:
        SPECIES_SPEED[key] = int(r["base_stats"].split("/")[5])
    except Exception:
        SPECIES_SPEED[key] = 50

AB_NAME = {int(r["ability_id"]): r["name"].strip().lower() for r in AB_ROWS}
IT_NAME = {int(r["item_id"]): r["name"].strip().lower() for r in IT_ROWS}

MOVE_META = {}
for r in MV_ROWS:
    mid = int(r["move_id"])
    try:
        bp = int(float(r["base_power"] or 0))
    except ValueError:
        bp = 0
    MOVE_META[mid] = {
        "id": mid,
        "name": r["name"].strip(),
        "type": r["type"].strip().lower(),
        "cat": r["category"].strip().lower(),
        "bp": bp,
        "target": r["target"].strip().lower(),
        "priority": int(float(r.get("priority", 0) or 0)),
        "legal": r.get("regmd_legal", "").strip() == "True",
    }

LEGAL_ITEMS = [int(r["item_id"]) for r in IT_ROWS
               if r.get("regmd_legal", "").strip() == "True"]
LEGAL_ITEMS = [i for i in LEGAL_ITEMS
               if IT_NAME.get(i, "") not in (
                   "master ball", "ultra ball", "great ball", "poke ball",
                   "safari ball", "sport ball", "premier ball", "repeat ball",
                   "timer ball", "nest ball", "net ball", "dive ball",
                   "dusk ball", "heal ball", "quick ball", "luxury ball",
                   "cherish ball", "fast ball", "level ball", "lure ball",
                   "heavy ball", "love ball", "friend ball", "moon ball",
                   "dream ball", "beast ball", "oran berry", "pecha berry",
                   "rawst berry", "aspear berry", "chesto berry", "cheri berry",
                   "leppa berry", "persim berry", "tanga berry", "chilan berry",
                   "occa berry", "passho berry", "wacan berry", "rindo berry",
                   "yache berry", "chople berry", "kebia berry", "shuca berry",
                   "coba berry", "payapa berry", "haban berry", "colbur berry",
                   "babiri berry", "chilan berry", "roseli berry")]

BATTLE_ITEMS = [
    "Leftovers", "Sitrus Berry", "Lum Berry", "Assault Vest", "Focus Sash",
    "Life Orb", "Choice Scarf", "Rocky Helmet", "Weakness Policy",
    "Mental Herb", "Charcoal", "Mystic Water", "Sharp Beak", "Black Glasses",
    "Expert Belt", "Muscle Band", "Wise Glasses", "Light Clay",
    "Eject Button", "Red Card", "Mirror Herb", "White Herb", "Safety Goggles"
]
BATTLE_ITEMS = [tm.IT_ID[n.lower()] for n in BATTLE_ITEMS
                if n.lower() in tm.IT_ID and int(tm.IT_ID[n.lower()]) in LEGAL_ITEMS]

STANDARD_MOVES = []
for _n in [
    "Protect", "Flare Blitz", "Knock Off", "Fake Out", "Parting Shot",
    "Close Combat", "Sucker Punch", "Kowtow Cleave", "Shadow Ball",
    "Make It Rain", "Nasty Plot", "Draco Meteor", "Flash Cannon",
    "Thunderbolt", "Dragon Claw", "Hyper Voice", "Dazzling Gleam",
    "Heat Wave", "Lava Plume", "Surf", "Discharge", "Earthquake",
    "Rock Slide", "Icy Wind", "Moonblast", "Aqua Jet", "Extreme Speed",
    "Ice Shard", "Bullet Punch", "Mach Punch", "Tailwind", "Trick Room",
    "Wide Guard", "Quick Guard", "Follow Me", "Rage Powder", "Helping Hand",
    "Recover", "Roost", "Will-O-Wisp", "Spore", "Sleep Powder", "Taunt",
    "Encore", "Fake Tears", "Decorate", "Coaching", "Heal Pulse", "Life Dew",
    "Instruct", "Expanding Force", "Psychic", "Psyshock", "Sludge Bomb",
    "Earth Power", "Ice Beam", "Blizzard", "Muddy Water", "Eruption",
    "Steel Beam", "Shadow Sneak", "Rage Fist", "Last Respects", "Bite",
    "Brave Bird", "Acrobatics", "Substitute", "Bulk Up", "Swords Dance",
    "Calm Mind", "Agility", "Glare", "Thunder Wave", "Fake Out", "U-turn",
    "Flip Turn", "Detect", "Endure",
]:
    if _n.lower() in tm.MV_ID:
        mid = int(tm.MV_ID[_n.lower()])
        if MOVE_META.get(mid, {}).get("legal", False) and mid not in STANDARD_MOVES:
            STANDARD_MOVES.append(mid)

PROTECT_ID = tm.MV_ID["protect"]
FAKE_OUT_ID = tm.MV_ID["fake out"]
WIDE_GUARD_ID = tm.MV_ID["wide guard"]
QUICK_GUARD_ID = tm.MV_ID["quick guard"]
FOLLOW_ME_ID = tm.MV_ID["follow me"]
RAGE_POWDER_ID = tm.MV_ID["rage powder"]
HELPING_HAND_ID = tm.MV_ID["helping hand"]
TRICK_ROOM_ID = tm.MV_ID["trick room"]
TAILWIND_ID = tm.MV_ID["tailwind"]
LAST_RESPECTS_ID = tm.MV_ID["last respects"]
EARTHQUAKE_ID = tm.MV_ID["earthquake"]

SAFE_SPECIES = [
    "Dragonite", "Garchomp", "Salamence", "Gyarados", "Gholdengo",
    "Archaludon", "Kingambit", "Incineroar", "Primarina", "Rillaboom",
    "Torkoal", "Pelipper", "Basculegion", "Hydrapple", "Sinistcha",
    "Farigiraf", "Indeedee-F", "Talonflame", "Aerodactyl", "Baxcalibur",
    "Sylveon", "Whimsicott", "Grimmsnarl", "Tyranitar", "Excadrill",
    "Metagross", "Kommo-o", "Milotic", "Ninetales", "Ninetales-Alola",
    "Annihilape", "Raichu", "Pikachu", "Lucario", "Arcanine", "Heatran",
    "Chandelure", "Armarouge", "Ceruledge", "Hippowdon", "Mudsdale",
    "Rhyperior", "Tatsugiri", "Politoed", "Vaporeon", "Araquanid",
    "Jolteon", "Pawmot", "Emolga", "Toxicroak", "Heliolisk", "Azumarill",
    "Goodra", "Goodra-Hisui", "Drampa", "Wyrdeer", "Absol", "Gallade",
    "Cobalion", "Terrakion", "Virizion", "Skarmory", "Garbodor",
    "Vanilluxe", "Polteageist", "Camerupt", "Krookodile", "Crabominable",
    "Dondozo", "Rotom-Wash", "Corviknight", "Klefki", "Sableye", "Maushold",
    "Sneasler", "Orthworm", "Houndoom", "Flareon", "Typhlosion", "Manectric",
    "Pincurchin", "Blastoise", "Venusaur", "Charizard", "Snorlax",
    "Kangaskhan", "Starmie", "Dragonite", "Garchomp", "Alakazam",
]
SAFE_SPECIES = [s for s in dict.fromkeys(SAFE_SPECIES)
                if s.lower() in tm.SP_ID
                and SPECIES_TYPES.get(s.lower())]
# Keep only types-resolving and known-legal names (verified separately).
SAFE_SPECIES = [s for s in SAFE_SPECIES if s.lower() in SPECIES_ABILITIES]

FAST_SPECIES = [s for s in SAFE_SPECIES
                if SPECIES_SPEED.get(s.lower(), 50) >= 100]
SLOW_SPECIES = [s for s in SAFE_SPECIES
                if SPECIES_SPEED.get(s.lower(), 50) <= 62]

WEAK_MAP = {
    "fire": {"water", "ground", "rock"},
    "psychic": {"bug", "ghost", "dark"},
    "ghost": {"ghost", "dark"},
    "dragon": {"ice", "dragon", "fairy"},
    "ground": {"water", "grass", "ice"},
    "flying": {"electric", "ice", "rock"},
    "water": {"electric", "grass"},
    "grass": {"fire", "ice", "poison", "flying", "bug"},
    "electric": {"ground"},
    "ice": {"fire", "fighting", "rock", "steel"},
    "fighting": {"flying", "psychic", "fairy"},
    "poison": {"ground", "psychic"},
    "rock": {"water", "grass", "fighting", "ground", "steel"},
    "bug": {"fire", "flying", "rock"},
    "steel": {"fire", "fighting", "ground"},
    "dark": {"fighting", "bug", "fairy"},
    "fairy": {"poison", "steel"},
    "normal": {"fighting"},
}

TRIGGER_GROUPS = {
    "Water Absorb": ["water"],
    "Storm Drain": ["water"],
    "Dry Skin": ["water"],
    "Lightning Rod": ["electric"],
    "Volt Absorb": ["electric"],
    "Motor Drive": ["electric"],
    "Flash Fire": ["fire"],
    "Thermal Exchange": ["fire"],
    "Sap Sipper": ["grass"],
    "Justified": ["dark"],
}
ABILITY_HOLDERS = {
    "Water Absorb": ["Vaporeon", "Politoed", "Araquanid"],
    "Storm Drain": ["Tatsugiri"],
    "Lightning Rod": ["Pikachu", "Raichu", "Manectric", "Rhyperior",
                      "Pincurchin"],
    "Volt Absorb": ["Jolteon", "Pawmot"],
    "Motor Drive": ["Emolga"],
    "Flash Fire": ["Flareon", "Typhlosion", "Houndoom", "Ninetales",
                   "Heatran", "Arcanine", "Chandelure", "Armarouge",
                   "Ceruledge"],
    "Thermal Exchange": ["Baxcalibur"],
    "Dry Skin": ["Toxicroak", "Heliolisk"],
    "Sap Sipper": ["Azumarill", "Gogoat", "Goodra", "Goodra-Hisui",
                   "Drampa", "Wyrdeer", "Farigiraf"],
    "Justified": ["Absol", "Lucario", "Gallade", "Arcanine", "Cobalion",
                  "Terrakion", "Virizion"],
}

EXPLICIT_ALLY_CLASSES = {"normal", "any", "adjacentally", "adjacentallyorself"}
SPREAD_CLASSES = {"alladjacent", "alladjacentfoes", "allies"}

PRIORITY_MOVES = [tm.MV_ID[n] for n in (
    "fake out", "extreme speed", "sucker punch", "aqua jet", "bullet punch",
    "mach punch", "ice shard", "shadow sneak") if n in tm.MV_ID]
SPREAD_MOVES = [tm.MV_ID[n] for n in (
    "dazzling gleam", "heat wave", "hyper voice", "rock slide", "icy wind",
    "make it rain", "earthquake", "surf", "muddy water", "blizzard",
    "discharge", "lava plume", "eruption") if n in tm.MV_ID]

SPREAD_MOVES = [m for m in SPREAD_MOVES
                if MOVE_META.get(m, {}).get("legal", False)]
PRIORITY_MOVES = [m for m in PRIORITY_MOVES
                  if MOVE_META.get(m, {}).get("legal", False)]

GROUND_WEAK = ["Gholdengo", "Archaludon", "Heatran", "Kingambit", "Metagross"]
FLYING_OR_LEVITATE = ["Dragonite", "Gyarados", "Talonflame", "Aerodactyl",
                      "Pelipper", "Salamence", "Rotom-Wash", "Corviknight"]
ICE_4X = ["Dragonite", "Garchomp", "Salamence"]
WATER_4X_WEAK_ELECTRIC = ["Gyarados"]
RESIST_ICE = ["Archaludon", "Kingambit", "Gholdengo", "Metagross", "Heatran"]
RESIST_ELECTRIC = ["Garchomp", "Excadrill", "Hippowdon", "Mudsdale",
                   "Rhyperior"]
GHOST_SPECIES = ["Gholdengo", "Sinistcha", "Annihilape", "Chandelure",
                 "Ceruledge", "Polteageist"]


def _speed(species):
    return SPECIES_SPEED.get(species.strip().lower(), 50)


def _types_of(species):
    return SPECIES_TYPES.get(species.strip().lower(), [])


def _weaknesses(species):
    out = set()
    for t in _types_of(species):
        out |= WEAK_MAP.get(t, set())
    return out


def _quad_weak_types(species):
    tally = {}
    for t in _types_of(species):
        for w in WEAK_MAP.get(t, set()):
            tally[w] = tally.get(w, 0) + 1
    return {w for w, c in tally.items() if c >= 2}


def _ability_for_species(species):
    ids = SPECIES_ABILITIES.get(species.strip().lower(), [])
    for aid in ids:
        if aid in AB_NAME:
            return aid
    return 0


def _random_evs():
    patterns = [
        [2, 20, 2, 20, 2, 20],
        [2, 32, 2, 0, 2, 28],
        [20, 2, 2, 2, 2, 38],
        [2, 0, 2, 32, 2, 28],
        [10, 10, 10, 10, 14, 12],
    ]
    return list(patterns[int(rng.integers(0, len(patterns)))])


def _random_item():
    if not BATTLE_ITEMS:
        return 0
    return int(BATTLE_ITEMS[int(rng.integers(0, len(BATTLE_ITEMS)))])


def _random_moveset(required=(), n=4, pool=None):
    required = [int(m) for m in required if int(m) > 0]
    out = list(dict.fromkeys(required))
    pool = list(pool or STANDARD_MOVES)
    for _ in range(64):
        if len(out) >= n:
            break
        mid = int(pool[int(rng.integers(0, len(pool)))])
        if mid not in out:
            out.append(mid)
    while len(out) < n:
        out.append(PROTECT_ID)
    rng.shuffle(out)
    return out[:n]


def _mk_mon(species, moves, ability_id=None, item_id=None, evs=None):
    if ability_id is None:
        ability_id = _ability_for_species(species)
    if item_id is None:
        item_id = _random_item()
    if evs is None:
        evs = _random_evs()
    m = tm._mon(species, None, None, moves, evs=evs)
    m["ability_id"] = int(ability_id)
    m["item_id"] = int(item_id)
    return m


def _random_mon(species, required=(), extra_pool=None, item_id=None):
    return _mk_mon(species, _random_moveset(required, pool=extra_pool),
                   item_id=item_id)


def _fill_team(ours, rng_, n=6):
    out = list(ours)
    used = {m["species_id"] for m in out}
    guard = 0
    while len(out) < n and guard < 200:
        guard += 1
        sp = SAFE_SPECIES[int(rng_.integers(0, len(SAFE_SPECIES)))]
        sid = tm.SP_ID[sp.lower()][0]
        if sid in used:
            continue
        used.add(sid)
        out.append(_random_mon(sp))
    while len(out) < n:
        out.append(_mk_mon("Garchomp", _random_moveset()))
    return out


def _fill_opponents(rng_, required_per_slot):
    """required_per_slot: list of (required_move_pool, explicit_move) for 2."""
    mons = []
    used = set()
    for req_pool in required_per_slot:
        for _ in range(100):
            sp = SAFE_SPECIES[int(rng_.integers(0, len(SAFE_SPECIES)))]
            sid = tm.SP_ID[sp.lower()][0]
            if sid in used:
                continue
            break
        used.add(sid)
        req = []
        if req_pool:
            mv = int(req_pool[int(rng_.integers(0, len(req_pool)))])
            req = [mv]
        mons.append(_random_mon(sp, required=req))
    return _fill_team(mons, rng_, 6)


def _pass():
    return {"kind": 0, "move_slot": 0, "target_side": 255,
            "target_slot": 255, "mega": 0, "tera": 0,
            "switch_team_idx": 255}


def _move_slot(team, slot, mid):
    moves = team[slot]["moves"]
    for i, m in enumerate(moves):
        if int(m) == int(mid):
            return i
    raise ValueError("move %s not in slot %s moves" % (mid, slot))


def _move_action(team, slot, mid, target_side=255, target_slot=255):
    a = _pass()
    a["kind"] = JOINT_MOVE
    a["move_slot"] = _move_slot(team, slot, mid)
    a["target_side"] = int(target_side)
    a["target_slot"] = int(target_slot)
    return a


def _switch_action(team_idx):
    a = _pass()
    a["kind"] = JOINT_SWITCH
    a["switch_team_idx"] = int(team_idx)
    return a


def _target_for_trigger(mid, ally_slot):
    meta = MOVE_META.get(int(mid), {})
    cls = meta.get("target", "")
    if cls in ("alladjacent", "alladjacentfoes", "allies"):
        return 255, 255
    if cls in EXPLICIT_ALLY_CLASSES:
        return 0, int(ally_slot)
    return 255, 255


def _is_single_target(mid):
    return MOVE_META.get(int(mid), {}).get("target", "") in ("normal", "any")


# ---------------------------------------------------------------------------
# Move pools by type
# ---------------------------------------------------------------------------
_TYPE_MOVES = {}
for mid, meta in MOVE_META.items():
    if not meta["legal"] or meta["cat"] == "status" or meta["bp"] <= 0:
        continue
    if meta["target"] not in ("normal", "any", "alladjacent"):
        continue
    if meta["name"].lower() in ("explosion", "self-destruct", "misty explosion",
                                "final gambit", "fling", "steel beam"):
        continue
    _TYPE_MOVES.setdefault(meta["type"], []).append(mid)
_SINGLE_TYPE_MOVES = {
    t: [m for m in ms if MOVE_META[m]["target"] in ("normal", "any")]
    for t, ms in _TYPE_MOVES.items()
}
_SPREAD_TYPE_MOVES = {
    t: [m for m in ms if MOVE_META[m]["target"] == "alladjacent"]
    for t, ms in _TYPE_MOVES.items()
}


# ---------------------------------------------------------------------------
# Scenario template generators
# ---------------------------------------------------------------------------

def gen_ally_trigger():
    """Ability/item self-trigger: partner hits ally with matching move type."""
    kind = ["wp", "ability"][int(rng.integers(0, 2))]
    if kind == "wp":
        holders = [s for s in SAFE_SPECIES if _weaknesses(s)]
        ally_species = holders[int(rng.integers(0, len(holders)))]
        weak_types = list(_weaknesses(ally_species))
        # prefer an explicit single-target super-effective move (Aqua Jet etc)
        candidates = []
        for t in weak_types:
            candidates += _SINGLE_TYPE_MOVES.get(t, [])
        if not candidates or rng.random() < 0.35:
            for t in weak_types:
                candidates += _SPREAD_TYPE_MOVES.get(t, [])
        if not candidates:
            candidates = [tm.MV_ID["aqua jet"]]
        mid = int(candidates[int(rng.integers(0, len(candidates)))])
        ally_ability = None
        ally_item = tm.IT_ID["weakness policy"]
        partner_pool = [m for m in STANDARD_MOVES if m != mid]
        trigger_desc = "wp"
    else:
        ability = list(TRIGGER_GROUPS.keys())[
            int(rng.integers(0, len(TRIGGER_GROUPS)))]
        holders = ABILITY_HOLDERS[ability]
        ally_species = holders[int(rng.integers(0, len(holders)))]
        trg_types = TRIGGER_GROUPS[ability]
        cands = []
        for t in trg_types:
            cands += _TYPE_MOVES.get(t, [])
        # 60% explicit ally target if available, else spread
        singles = [m for m in cands if _is_single_target(m)]
        if singles and rng.random() < 0.65:
            mid = int(singles[int(rng.integers(0, len(singles)))])
        else:
            mid = int(cands[int(rng.integers(0, len(cands)))])
        ally_ability = tm.AB_ID[ability.lower()]
        ally_item = tm.IT_ID["leftovers"] if rng.random() < 0.4 else None
        trigger_desc = ability

    ally_slot = int(rng.integers(0, 2))
    partner_slot = 1 - ally_slot
    partner_species = SAFE_SPECIES[int(rng.integers(0, len(SAFE_SPECIES)))]
    while partner_species == ally_species:
        partner_species = SAFE_SPECIES[int(rng.integers(0, len(SAFE_SPECIES)))]
    ally_moves = _random_moveset(required=[PROTECT_ID])
    partner_moves = _random_moveset(required=[mid], n=4)
    active = [None, None]
    active[ally_slot] = _mk_mon(ally_species, ally_moves,
                                ability_id=ally_ability, item_id=ally_item)
    active[partner_slot] = _mk_mon(partner_species, partner_moves)
    our = _fill_team(active, rng)
    opp = _fill_opponents(rng, [None, None])
    ts, tsl = _target_for_trigger(mid, ally_slot)
    acts = [_pass(), _pass()]
    acts[partner_slot] = _move_action(our, partner_slot, mid, ts, tsl)

    def mutate(st):
        # vary ally HP mildly
        ti = int(st.active_slots[0][ally_slot])
        hp = int(st.mons[0][ti].max_hp)
        frac = 0.6 + 0.4 * float(rng.random())
        st.mons[0][ti].hp = max(1, int(hp * frac))

    return our, opp, acts, mutate, 1.0, "ally_trigger_" + trigger_desc


def gen_eq_spread():
    """Spread Earthquake with immune/low-HP ally and grounded-weak foes."""
    user_species = ["Garchomp", "Excadrill", "Rhyperior", "Hippowdon",
                    "Mudsdale"][int(rng.integers(0, 5))]
    user_slot = int(rng.integers(0, 2))
    ally_slot = 1 - user_slot
    sacrifice = rng.random() < 0.5
    if sacrifice:
        ally_species = SAFE_SPECIES[int(rng.integers(0, len(SAFE_SPECIES)))]
        while ally_species == user_species:
            ally_species = SAFE_SPECIES[int(rng.integers(0, len(SAFE_SPECIES)))]
    else:
        ally_species = FLYING_OR_LEVITATE[
            int(rng.integers(0, len(FLYING_OR_LEVITATE)))]
        while ally_species == user_species:
            ally_species = FLYING_OR_LEVITATE[
                int(rng.integers(0, len(FLYING_OR_LEVITATE)))]
    user_moves = _random_moveset(required=[EARTHQUAKE_ID])
    ally_moves = _random_moveset(required=[PROTECT_ID])
    active = [None, None]
    active[user_slot] = _mk_mon(user_species, user_moves)
    active[ally_slot] = _mk_mon(ally_species, ally_moves)
    our = _fill_team(active, rng)
    opp_species = [GROUND_WEAK[int(rng.integers(0, len(GROUND_WEAK)))] for _ in range(2)]
    while opp_species[0] == opp_species[1]:
        opp_species[1] = GROUND_WEAK[int(rng.integers(0, len(GROUND_WEAK)))]
    opp = _fill_team([_random_mon(opp_species[0]),
                      _random_mon(opp_species[1])], rng)
    acts = [_pass(), _pass()]
    acts[user_slot] = _move_action(our, user_slot, EARTHQUAKE_ID)

    def mutate(st):
        ti = int(st.active_slots[0][ally_slot])
        if sacrifice:
            mon = st.mons[0][ti]
            mon.hp = 1
            mon.boosts[1] = -2
            mon.boosts[3] = -2

    return our, opp, acts, mutate, 1.0, "eq_spread"


def gen_last_respects():
    user_slot = int(rng.integers(0, 2))
    partner_slot = 1 - user_slot
    partner_species = [s for s in SAFE_SPECIES
                       if s != "Basculegion"][int(rng.integers(0, len(SAFE_SPECIES) - 1))]
    user_moves = _random_moveset(required=[LAST_RESPECTS_ID])
    active = [None, None]
    active[user_slot] = _mk_mon("Basculegion", user_moves, ability_id=91,
                                item_id=tm.IT_ID.get("choice scarf"))
    active[partner_slot] = _mk_mon(partner_species, _random_moveset(required=[PROTECT_ID]))
    our = _fill_team(active, rng)
    opp = _fill_opponents(rng, [None, None])
    n_fainted = int(rng.integers(2, 6))
    foe_slot = int(rng.integers(0, 2))
    acts = [_pass(), _pass()]
    acts[user_slot] = _move_action(our, user_slot, LAST_RESPECTS_ID,
                                   target_side=1, target_slot=foe_slot)

    def mutate(st):
        tm_mod = tm
        tm_mod._set_bench_fainted(st, 0, n_fainted)

    return our, opp, acts, mutate, 1.0, "last_respects"


def gen_wide_guard():
    user_slot = int(rng.integers(0, 2))
    partner_slot = 1 - user_slot
    our_species = [SAFE_SPECIES[int(rng.integers(0, len(SAFE_SPECIES)))]
                   for _ in range(2)]
    while our_species[0] == our_species[1]:
        our_species[1] = SAFE_SPECIES[int(rng.integers(0, len(SAFE_SPECIES)))]
    active = [None, None]
    active[user_slot] = _mk_mon(
        our_species[0], _random_moveset(required=[WIDE_GUARD_ID]))
    active[partner_slot] = _mk_mon(our_species[1], _random_moveset())
    our = _fill_team(active, rng)
    opp = _fill_opponents(rng, [SPREAD_MOVES, SPREAD_MOVES])
    acts = [_pass(), _pass()]
    acts[user_slot] = _move_action(our, user_slot, WIDE_GUARD_ID)
    return our, opp, acts, None, 1.0, "wide_guard"


def gen_quick_guard():
    user_slot = int(rng.integers(0, 2))
    partner_slot = 1 - user_slot
    our_species = [SAFE_SPECIES[int(rng.integers(0, len(SAFE_SPECIES)))]
                   for _ in range(2)]
    while our_species[0] == our_species[1]:
        our_species[1] = SAFE_SPECIES[int(rng.integers(0, len(SAFE_SPECIES)))]
    active = [None, None]
    active[user_slot] = _mk_mon(
        our_species[0], _random_moveset(required=[QUICK_GUARD_ID]))
    active[partner_slot] = _mk_mon(our_species[1], _random_moveset())
    our = _fill_team(active, rng)
    opp = _fill_opponents(rng, [PRIORITY_MOVES, PRIORITY_MOVES])
    acts = [_pass(), _pass()]
    acts[user_slot] = _move_action(our, user_slot, QUICK_GUARD_ID)
    return our, opp, acts, None, 1.0, "quick_guard"


def gen_follow_me():
    user_slot = int(rng.integers(0, 2))
    partner_slot = 1 - user_slot
    our_species = [SAFE_SPECIES[int(rng.integers(0, len(SAFE_SPECIES)))]
                   for _ in range(2)]
    while our_species[0] == our_species[1]:
        our_species[1] = SAFE_SPECIES[int(rng.integers(0, len(SAFE_SPECIES)))]
    redirect = FOLLOW_ME_ID if rng.random() < 0.5 else RAGE_POWDER_ID
    active = [None, None]
    active[user_slot] = _mk_mon(
        our_species[0], _random_moveset(required=[redirect]))
    active[partner_slot] = _mk_mon(our_species[1], _random_moveset())
    our = _fill_team(active, rng)
    single_moves = [m for m in STANDARD_MOVES
                    if MOVE_META.get(m, {}).get("target") in ("normal", "any")
                    and MOVE_META.get(m, {}).get("cat") != "status"
                    and MOVE_META.get(m, {}).get("bp", 0) > 0]
    opp = _fill_opponents(rng, [single_moves or None, single_moves or None])
    # Make partner low HP so redirection matters.
    acts = [_pass(), _pass()]
    acts[user_slot] = _move_action(our, user_slot, redirect)

    def mutate(st):
        ti = int(st.active_slots[0][partner_slot])
        mon = st.mons[0][ti]
        mon.hp = max(1, int(mon.max_hp * (0.18 + 0.22 * float(rng.random()))))

    return our, opp, acts, mutate, 1.0, "follow_me"


def gen_helping_hand():
    user_slot = int(rng.integers(0, 2))
    partner_slot = 1 - user_slot
    our_species = [SAFE_SPECIES[int(rng.integers(0, len(SAFE_SPECIES)))]
                   for _ in range(2)]
    while our_species[0] == our_species[1]:
        our_species[1] = SAFE_SPECIES[int(rng.integers(0, len(SAFE_SPECIES)))]
    strong = SPREAD_MOVES[int(rng.integers(0, len(SPREAD_MOVES)))]
    active = [None, None]
    active[user_slot] = _mk_mon(
        our_species[0], _random_moveset(required=[HELPING_HAND_ID]))
    active[partner_slot] = _mk_mon(
        our_species[1], _random_moveset(required=[strong]))
    our = _fill_team(active, rng)
    opp = _fill_opponents(rng, [None, None])
    acts = [_pass(), _pass()]
    acts[user_slot] = _move_action(our, user_slot, HELPING_HAND_ID,
                                   target_side=0, target_slot=partner_slot)
    return our, opp, acts, None, 1.0, "helping_hand"


def gen_trick_room():
    user_slot = int(rng.integers(0, 2))
    partner_slot = 1 - user_slot
    user_species = ["Farigiraf", "Sinistcha"][int(rng.integers(0, 2))]
    slow_pool = [s for s in SLOW_SPECIES if s != user_species]
    partner_species = slow_pool[int(rng.integers(0, len(slow_pool)))]
    active = [None, None]
    active[user_slot] = _mk_mon(
        user_species, _random_moveset(required=[TRICK_ROOM_ID]))
    active[partner_slot] = _mk_mon(partner_species, _random_moveset())
    our = _fill_team(active, rng)
    fast_pool = FAST_SPECIES or ["Talonflame", "Aerodactyl"]
    opp_sp = [fast_pool[int(rng.integers(0, len(fast_pool)))] for _ in range(2)]
    while opp_sp[0] == opp_sp[1]:
        opp_sp[1] = fast_pool[int(rng.integers(0, len(fast_pool)))]
    opp = _fill_team([_random_mon(opp_sp[0]), _random_mon(opp_sp[1])], rng)
    acts = [_pass(), _pass()]
    acts[user_slot] = _move_action(our, user_slot, TRICK_ROOM_ID)
    return our, opp, acts, None, 1.0, "trick_room"


def gen_tailwind():
    user_slot = int(rng.integers(0, 2))
    partner_slot = 1 - user_slot
    user_species = ["Whimsicott", "Talonflame", "Aerodactyl"][
        int(rng.integers(0, 3))]
    active = [None, None]
    active[user_slot] = _mk_mon(
        user_species, _random_moveset(required=[TAILWIND_ID]))
    partner_species = SAFE_SPECIES[int(rng.integers(0, len(SAFE_SPECIES)))]
    while partner_species == user_species:
        partner_species = SAFE_SPECIES[int(rng.integers(0, len(SAFE_SPECIES)))]
    active[partner_slot] = _mk_mon(partner_species, _random_moveset())
    our = _fill_team(active, rng)
    fast_pool = FAST_SPECIES or ["Talonflame", "Aerodactyl"]
    opp = _fill_team([_random_mon(fast_pool[int(rng.integers(0, len(fast_pool)))]),
                      _random_mon(fast_pool[int(rng.integers(0, len(fast_pool)))])],
                     rng)
    acts = [_pass(), _pass()]
    acts[user_slot] = _move_action(our, user_slot, TAILWIND_ID)
    return our, opp, acts, None, 1.0, "tailwind"


def gen_protect_low_hp():
    user_slot = int(rng.integers(0, 2))
    partner_slot = 1 - user_slot
    our_species = [SAFE_SPECIES[int(rng.integers(0, len(SAFE_SPECIES)))]
                   for _ in range(2)]
    while our_species[0] == our_species[1]:
        our_species[1] = SAFE_SPECIES[int(rng.integers(0, len(SAFE_SPECIES)))]
    active = [None, None]
    active[user_slot] = _mk_mon(
        our_species[0], _random_moveset(required=[PROTECT_ID]))
    active[partner_slot] = _mk_mon(our_species[1], _random_moveset())
    our = _fill_team(active, rng)
    # Opponents have damaging moves; prefer super-effective coverage.
    weaks = list(_weaknesses(our_species[0]))
    pool = []
    for t in weaks:
        pool += _TYPE_MOVES.get(t, [])
    reqs = []
    for _ in range(2):
        if pool and rng.random() < 0.7:
            reqs.append([int(pool[int(rng.integers(0, len(pool)))]),
                         *STANDARD_MOVES])
        else:
            reqs.append(None)
    opp = _fill_opponents(rng, reqs)
    streak = 1 if rng.random() < 0.3 else 0
    acts = [_pass(), _pass()]
    acts[user_slot] = _move_action(our, user_slot, PROTECT_ID)
    weight = 0.3 if streak else 0.6

    def mutate(st):
        ti = int(st.active_slots[0][user_slot])
        mon = st.mons[0][ti]
        mon.hp = max(1, int(mon.max_hp * (0.20 + 0.20 * float(rng.random()))))
        mon.vol.protect_streak = streak

    return our, opp, acts, mutate, weight, "protect_low_hp"


def gen_threatened_switch():
    slot = int(rng.integers(0, 2))
    partner_slot = 1 - slot
    candidates = [(s, _quad_weak_types(s)) for s in SAFE_SPECIES]
    candidates = [(s, w) for s, w in candidates
                  if w and any(t in _TYPE_MOVES and _TYPE_MOVES[t]
                               for t in w)]
    if not candidates:
        candidates = [("Dragonite", {"ice"})]
    active_species, weak_types = candidates[
        int(rng.integers(0, len(candidates)))]
    weak_type = list(weak_types)[int(rng.integers(0, len(weak_types)))]
    atk_moves = _TYPE_MOVES.get(weak_type) or [tm.MV_ID["ice beam"]]
    atk_move = int(atk_moves[int(rng.integers(0, len(atk_moves)))])
    opp_species = SAFE_SPECIES[int(rng.integers(0, len(SAFE_SPECIES)))]
    while opp_species == active_species:
        opp_species = SAFE_SPECIES[int(rng.integers(0, len(SAFE_SPECIES)))]
    opp_active0 = _mk_mon(opp_species, _random_moveset(required=[atk_move]))
    opp_active1 = _random_mon(SAFE_SPECIES[int(rng.integers(0, len(SAFE_SPECIES)))])
    opp = _fill_team([opp_active0, opp_active1], rng)
    # bench: put a resist at team index 2..5
    resist_pool = [s for s in SAFE_SPECIES
                   if weak_type not in _weaknesses(s)
                   and weak_type not in _weaknesses(s)
                   and s != active_species]
    # explicitly find species resistant/immune by weakness map intersection
    def _resists(sp, t):
        return t not in _weaknesses(sp)
    resist_pool = [s for s in resist_pool if _resists(s, weak_type)]
    counter_sp = resist_pool[int(rng.integers(0, len(resist_pool)))] if resist_pool else "Archaludon"
    partner_sp = SAFE_SPECIES[int(rng.integers(0, len(SAFE_SPECIES)))]
    while partner_sp in (active_species, counter_sp):
        partner_sp = SAFE_SPECIES[int(rng.integers(0, len(SAFE_SPECIES)))]
    active = [None, None]
    active[slot] = _mk_mon(active_species, _random_moveset(required=[PROTECT_ID]))
    active[partner_slot] = _mk_mon(partner_sp, _random_moveset())
    our = _fill_team(active, rng)
    bench_idx = 0
    # find/replace a filler at team index 2..5 with the resist counter
    for idx in range(2, 6):
        sp_name = tm.SP_NAME.get(int(our[idx]["species_id"]), "")
        if sp_name.lower() == counter_sp.lower():
            bench_idx = idx
            break
    else:
        bench_idx = 2 + int(rng.integers(0, 4))
        our[bench_idx] = _mk_mon(counter_sp, _random_moveset())
    acts = [_pass(), _pass()]
    acts[slot] = _switch_action(bench_idx)
    return our, opp, acts, None, 1.0, "threatened_switch"


def gen_fakeout_target():
    slot = int(rng.integers(0, 2))
    partner_slot = 1 - slot
    user_sp = "Incineroar" if rng.random() < 0.5 else "Raichu"
    partner_sp = SAFE_SPECIES[int(rng.integers(0, len(SAFE_SPECIES)))]
    while partner_sp == user_sp:
        partner_sp = SAFE_SPECIES[int(rng.integers(0, len(SAFE_SPECIES)))]
    active = [None, None]
    active[slot] = _mk_mon(user_sp, _random_moveset(required=[FAKE_OUT_ID]))
    active[partner_slot] = _mk_mon(partner_sp, _random_moveset())
    our = _fill_team(active, rng)
    ghost_sp = GHOST_SPECIES[int(rng.integers(0, len(GHOST_SPECIES)))]
    non_ghost = [s for s in SAFE_SPECIES if s not in GHOST_SPECIES]
    other_sp = non_ghost[int(rng.integers(0, len(non_ghost)))]
    ghost_slot = int(rng.integers(0, 2))
    foes = [None, None]
    foes[ghost_slot] = _mk_mon(ghost_sp, _random_moveset())
    foes[1 - ghost_slot] = _mk_mon(other_sp, _random_moveset())
    opp = _fill_team(foes, rng)
    acts = [_pass(), _pass()]
    acts[slot] = _move_action(our, slot, FAKE_OUT_ID,
                              target_side=1, target_slot=1 - ghost_slot)
    return our, opp, acts, None, 0.5, "fakeout_target"


def gen_double_fakeout():
    user0 = "Incineroar" if rng.random() < 0.5 else "Raichu"
    user1 = "Raichu" if user0 == "Incineroar" else "Incineroar"
    active = [
        _mk_mon(user0, _random_moveset(required=[FAKE_OUT_ID])),
        _mk_mon(user1, _random_moveset(required=[FAKE_OUT_ID])),
    ]
    our = _fill_team(active, rng)
    nonghost = [s for s in SAFE_SPECIES if s not in GHOST_SPECIES]
    opp = _fill_team([_random_mon(nonghost[int(rng.integers(0, len(nonghost)))]),
                      _random_mon(nonghost[int(rng.integers(0, len(nonghost)))])],
                     rng)
    t0, t1 = (0, 1) if rng.random() < 0.5 else (1, 0)
    acts = [_pass(), _pass()]
    acts[0] = _move_action(our, 0, FAKE_OUT_ID, 1, t0)
    acts[1] = _move_action(our, 1, FAKE_OUT_ID, 1, t1)
    return our, opp, acts, None, 0.5, "double_fakeout"


def gen_parting_shot_foe():
    """Normal Parting Shot: target a foe (standard stat-drop + pivot)."""
    user_slot = int(rng.integers(0, 2))
    partner_slot = 1 - user_slot
    user_sp = "Incineroar" if rng.random() < 0.6 else SAFE_SPECIES[
        int(rng.integers(0, len(SAFE_SPECIES)))]
    partner_sp = SAFE_SPECIES[int(rng.integers(0, len(SAFE_SPECIES)))]
    while partner_sp == user_sp:
        partner_sp = SAFE_SPECIES[int(rng.integers(0, len(SAFE_SPECIES)))]
    active = [None, None]
    active[user_slot] = _mk_mon(
        user_sp, _random_moveset(required=[tm.MV_ID["parting shot"]]))
    active[partner_slot] = _mk_mon(partner_sp, _random_moveset())
    our = _fill_team(active, rng)
    normal_opps = [s for s in SAFE_SPECIES
                   if s not in ("Gholdengo", "Kommo-o")]
    opp = _fill_team([_random_mon(normal_opps[int(rng.integers(0, len(normal_opps)))]),
                      _random_mon(normal_opps[int(rng.integers(0, len(normal_opps)))])],
                     rng)
    foe_slot = int(rng.integers(0, 2))
    acts = [_pass(), _pass()]
    acts[user_slot] = _move_action(
        our, user_slot, tm.MV_ID["parting shot"],
        target_side=1, target_slot=foe_slot)
    return our, opp, acts, None, 1.5, "parting_shot_foe"


def gen_parting_shot_perish_ally():
    """Perish Song / forced-pivot special case: Parting Shot on ally."""
    user_slot = int(rng.integers(0, 2))
    partner_slot = 1 - user_slot
    user_sp = "Incineroar" if rng.random() < 0.6 else SAFE_SPECIES[
        int(rng.integers(0, len(SAFE_SPECIES)))]
    partner_sp = "Farigiraf" if rng.random() < 0.6 else SAFE_SPECIES[
        int(rng.integers(0, len(SAFE_SPECIES)))]
    while partner_sp == user_sp:
        partner_sp = SAFE_SPECIES[int(rng.integers(0, len(SAFE_SPECIES)))]
    active = [None, None]
    active[user_slot] = _mk_mon(
        user_sp, _random_moveset(required=[tm.MV_ID["parting shot"]]))
    active[partner_slot] = _mk_mon(
        partner_sp, _random_moveset(required=[tm.MV_ID["perish song"],
                                               PROTECT_ID]))
    our = _fill_team(active, rng)
    opp = _fill_opponents(rng, [None, None])
    acts = [_pass(), _pass()]
    acts[user_slot] = _move_action(
        our, user_slot, tm.MV_ID["parting shot"],
        target_side=0, target_slot=partner_slot)

    def mutate(st):
        ti = int(st.active_slots[0][user_slot])
        mon = st.mons[0][ti]
        mon.volatile_flags |= (1 << 30)  # VOL_PERISH_SONG
        mon.vol.perish_yawn = (int(mon.vol.perish_yawn) & 0xF8) | 2

    return our, opp, acts, mutate, 1.2, "parting_shot_perish_ally"


def gen_parting_shot_blocked_response():
    """Foes block Parting Shot (Good as Gold / Soundproof): either attack or
    switch depending on HP/state -- do NOT waste Parting Shot on ally/foe and
    do NOT force a switch when attacking is fine.

    High HP -> label a damaging move at a foe; low HP -> label direct switch.
    """
    user_slot = int(rng.integers(0, 2))
    partner_slot = 1 - user_slot
    user_sp = "Incineroar" if rng.random() < 0.6 else SAFE_SPECIES[
        int(rng.integers(0, len(SAFE_SPECIES)))]
    partner_sp = SAFE_SPECIES[int(rng.integers(0, len(SAFE_SPECIES)))]
    while partner_sp == user_sp:
        partner_sp = SAFE_SPECIES[int(rng.integers(0, len(SAFE_SPECIES)))]
    user_moves = _random_moveset(required=[tm.MV_ID["parting shot"]])
    # Ensure at least one damaging explicit-target move for the attack case.
    dmg_choices = []
    for ms, mid in enumerate(user_moves):
        info = MOVE_META.get(int(mid))
        if (info and info["target"] in ("normal", "any", "alladjacentfoes")
                and info["cat"] != "status" and info["bp"] > 0
                and int(mid) != tm.MV_ID["parting shot"]):
            dmg_choices.append((ms, int(mid)))
    if not dmg_choices:
        # replace last non-Parting-Shot slot with a random damaging move
        cand = [m for m in STANDARD_MOVES
                if MOVE_META.get(m, {}).get("cat") != "status"
                and MOVE_META.get(m, {}).get("bp", 0) > 0
                and MOVE_META.get(m, {}).get("target") in ("normal", "any",
                                                            "alladjacentfoes")]
        if cand:
            rep = int(cand[int(rng.integers(0, len(cand)))])
            for ms in range(3, -1, -1):
                if int(user_moves[ms]) != tm.MV_ID["parting shot"]:
                    user_moves[ms] = rep
                    break
            dmg_choices = [(ms, rep)
                           for ms, mid in enumerate(user_moves)
                           if int(mid) == rep]
    active = [None, None]
    active[user_slot] = _mk_mon(user_sp, user_moves)
    active[partner_slot] = _mk_mon(partner_sp, _random_moveset())
    our = _fill_team(active, rng)
    opp_mons = [
        _mk_mon("Gholdengo", _random_moveset(), ability_id=283),
        _mk_mon("Kommo-o", _random_moveset(), ability_id=43),
    ]
    rng.shuffle(opp_mons)
    opp = _fill_team(opp_mons, rng)
    do_switch = rng.random() < 0.5
    acts = [_pass(), _pass()]
    if do_switch:
        bench_idx = 2 + int(rng.integers(0, 4))
        acts[user_slot] = _switch_action(bench_idx)
        hp_frac = 0.20 + 0.20 * float(rng.random())
        desc = "parting_shot_blocked_switch_lowhp"
    else:
        if not dmg_choices:
            bench_idx = 2 + int(rng.integers(0, 4))
            acts[user_slot] = _switch_action(bench_idx)
            hp_frac = 0.30 + 0.15 * float(rng.random())
            desc = "parting_shot_blocked_switch_fallback"
        else:
            ms, mid = dmg_choices[int(rng.integers(0, len(dmg_choices)))]
            info = MOVE_META.get(mid, {})
            if info.get("target") in ("normal", "any"):
                acts[user_slot] = _move_action(
                    our, user_slot, mid,
                    target_side=1, target_slot=int(rng.integers(0, 2)))
            else:
                acts[user_slot] = _move_action(our, user_slot, mid)
            hp_frac = 0.70 + 0.30 * float(rng.random())
            desc = "parting_shot_blocked_attack"

    def mutate(st):
        ti = int(st.active_slots[0][user_slot])
        mon = st.mons[0][ti]
        mon.hp = max(1, int(mon.max_hp * hp_frac))

    return our, opp, acts, mutate, 1.0, desc


def gen_protect_stall_tr():
    our_species = [SAFE_SPECIES[int(rng.integers(0, len(SAFE_SPECIES)))]
                   for _ in range(2)]
    while our_species[0] == our_species[1]:
        our_species[1] = SAFE_SPECIES[int(rng.integers(0, len(SAFE_SPECIES)))]
    active = [
        _mk_mon(our_species[0], _random_moveset(required=[PROTECT_ID])),
        _mk_mon(our_species[1], _random_moveset(required=[PROTECT_ID])),
    ]
    our = _fill_team(active, rng)
    opp = _fill_opponents(rng, [None, None])
    acts = [_pass(), _pass()]
    acts[0] = _move_action(our, 0, PROTECT_ID)
    acts[1] = _move_action(our, 1, PROTECT_ID)

    def mutate(st):
        st.field.trick_room_turns = 1

    return our, opp, acts, mutate, 1.0, "protect_stall_tr"


TEMPLATES = [
    ("ally_trigger", gen_ally_trigger),
    ("eq_spread", gen_eq_spread),
    ("last_respects", gen_last_respects),
    ("wide_guard", gen_wide_guard),
    ("quick_guard", gen_quick_guard),
    ("follow_me", gen_follow_me),
    ("helping_hand", gen_helping_hand),
    ("trick_room", gen_trick_room),
    ("tailwind", gen_tailwind),
    ("protect_low_hp", gen_protect_low_hp),
    ("threatened_switch", gen_threatened_switch),
    ("fakeout_target", gen_fakeout_target),
    ("double_fakeout", gen_double_fakeout),
    ("protect_stall_tr", gen_protect_stall_tr),
    ("parting_shot_blocked_response", gen_parting_shot_blocked_response),
    ("parting_shot_perish_ally", gen_parting_shot_perish_ally),
    ("parting_shot_foe", gen_parting_shot_foe),
]


def _build_rows(sim, our, opp, acts, mutate, variant_idx, modes):
    import eval_meta as em
    our_cfg = em.team_to_cfgs(our)
    opp_cfg = em.team_to_cfgs(opp)
    st = sim.reset(our_cfg, opp_cfg, (0, 1, 0, 1),
                   seed=(0x12345678 ^ (variant_idx * 2654435761)) & 0xFFFFFFFF)
    if mutate is not None:
        mutate(st)
    rec = {"state_before": st, "turn": 1,
           "actions": [acts, [_pass(), _pass()]]}
    foe_map = {}
    for m in opp:
        foe_map[(1, int(m["species_id"]))] = tuple(
            int(x) for x in m["moves"] if int(x) > 0)
    rows = []
    for is_ots in modes:
        row = bcd._row_from_turn(rec, sim, perspective=0,
                                 is_ots=is_ots, winner_side=0,
                                 replay_idx=variant_idx, foe_moves_map=foe_map)
        rows.append(row)
    return rows


def _build_target_only_rows(sim, our, opp, mutate, vidx, modes,
                            slot, move_slot, foe_slot):
    """Same state but label target head for a non-trigger move at foe."""
    acts = [_pass(), _pass()]
    a = _pass()
    a["kind"] = JOINT_MOVE
    a["move_slot"] = int(move_slot)
    a["target_side"] = 1
    a["target_slot"] = int(foe_slot)
    acts[slot] = a
    rows = _build_rows(sim, our, opp, acts, mutate, vidx, modes)
    out = []
    for r in rows:
        r = dict(r)
        r["action_kind"] = [0, 0]
        r["action_kind"][slot] = 3  # KIND_TARGET_ONLY
        out.append(r)
    return out


def _explicit_target_moves(mon, exclude=None):
    out = []
    parting_shot = tm.MV_ID.get("parting shot")
    for ms, mid in enumerate(mon["moves"]):
        mid = int(mid)
        if mid <= 0 or mid == exclude:
            continue
        info = MOVE_META.get(mid)
        if info is None:
            continue
        if info["target"] not in ("normal", "any"):
            continue
        # Parting Shot on an ally is a legitimate Perish Song / pivot play;
        # do not force it into foe-target negative rows.
        if parting_shot is not None and mid == int(parting_shot):
            continue
        out.append((ms, mid))
    return out


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", required=True)
    ap.add_argument("--n-per-template", type=int, default=80)
    ap.add_argument("--seed", type=int, default=20261222)
    ap.add_argument("--cts-only", action="store_true")
    ap.add_argument("--ots-only", action="store_true")
    ap.add_argument("--ally-variants", type=int, default=0,
                    help="override ally_trigger variant count (default 3x n)")
    ap.add_argument("--ally-weight", type=float, default=1.0,
                    help="sample_weight multiplier for ally_trigger rows")
    ap.add_argument("--ally-target-every", type=int, default=1,
                    help="keep ally-target label on 1/N ally_trigger rows "
                         "(others still train action head, target masked)")
    ap.add_argument("--protect-variants", type=int, default=0)
    ap.add_argument("--switch-variants", type=int, default=0)
    ap.add_argument("--protect-weight", type=float, default=1.0)
    ap.add_argument("--switch-weight", type=float, default=1.0)
    args = ap.parse_args(argv)
    global rng
    rng = np.random.default_rng(args.seed)

    sim = Sim()
    modes = []
    if not args.cts_only:
        modes.append(True)
    if not args.ots_only:
        modes.append(False)

    rows_all = []
    replay_ids = []
    replay_turns = []
    errors = []
    descs = []
    weights = []
    vidx = 0
    per_template = {
        "ally_trigger": (args.ally_variants if args.ally_variants > 0
                         else args.n_per_template * 3),
        "protect_low_hp": (args.protect_variants if args.protect_variants > 0
                           else max(20, args.n_per_template * 4 // 5)),
        "fakeout_target": max(20, args.n_per_template * 3 // 5),
        "double_fakeout": max(20, args.n_per_template * 3 // 5),
        "trick_room": max(20, args.n_per_template * 4 // 5),
        "tailwind": max(20, args.n_per_template * 4 // 5),
        "threatened_switch": (args.switch_variants if args.switch_variants > 0
                              else args.n_per_template),
        "protect_stall_tr": max(40, args.n_per_template * 3 // 5),
    }
    tmpl_weight = {
        "protect_low_hp": args.protect_weight,
        "protect_stall_tr": args.protect_weight,
        "threatened_switch": args.switch_weight,
    }
    for tname, fn in TEMPLATES:
        ok = 0
        attempts = 0
        n_target = per_template.get(tname, args.n_per_template)
        while ok < n_target and attempts < n_target * 5:
            attempts += 1
            try:
                our, opp, acts, mutate, weight, desc = fn()
                rrows = _build_rows(sim, our, opp, acts, mutate, vidx, modes)
                if (tname == "ally_trigger"
                        and args.ally_target_every > 1
                        and ok % args.ally_target_every != 0):
                    for r in rrows:
                        r["action_target_side"] = [255, 255]
                        r["action_target_slot"] = [255, 255]
                # Target-only negative rows: in the same ally-trigger state
                # label non-trigger moves toward a foe so the (move-
                # conditioned) target head learns not to friendly-fire with
                # every move in a trigger state.
                if tname in ("ally_trigger", "helping_hand"):
                    lab_slot = 0 if int(acts[0]["kind"]) == JOINT_MOVE else 1
                    trg_ms = int(acts[lab_slot]["move_slot"])
                    trg_mid = int(our[lab_slot]["moves"][trg_ms])
                    other_slot = 1 - lab_slot
                    negs = []
                    choices = _explicit_target_moves(our[lab_slot],
                                                     exclude=trg_mid)
                    if choices:
                        ms, mid = choices[int(rng.integers(0, len(choices)))]
                        negs.append((lab_slot, ms, int(rng.integers(0, 2))))
                    choices2 = _explicit_target_moves(our[other_slot])
                    if choices2:
                        ms, mid = choices2[int(rng.integers(0, len(choices2)))]
                        negs.append((other_slot, ms, int(rng.integers(0, 2))))
                    for nslot, nms, nfoe in negs:
                        rrows.extend(_build_target_only_rows(
                            sim, our, opp, mutate, vidx, modes,
                            nslot, nms, nfoe))
                # validate that the labelled slot survived (kind != 0)
                labeled = sum(1 for a in acts if int(a["kind"]) in (1, 2))
                if labeled == 0:
                    continue
                rows_all.extend(rrows)
                rid = "syn_%s_%05d" % (tname, vidx)
                row_w = (float(weight) * args.ally_weight
                         if tname == "ally_trigger" else float(weight))
                row_w *= float(tmpl_weight.get(tname, 1.0))
                for r in rrows:
                    r["replay_idx"] = len(replay_ids)
                    r["sample_weight"] = row_w
                replay_ids.append(rid)
                replay_turns.extend([1] * len(rrows))
                for _ in rrows:
                    descs.append(desc)
                    weights.append(row_w)
                vidx += 1
                ok += 1
            except Exception as exc:
                errors.append("%s: %r" % (tname, exc))
        print("[synth] %-20s %d variants" % (tname, ok), flush=True)
    if errors:
        print("[synth] errors (first 10):", errors[:10], flush=True)

    meta = {
        "format": bcd.DATASET_FORMAT,
        "obs_schema_version": bcd.OBS_SCHEMA_VERSION,
        "created_unix": int(time.time()),
        "obs_mode": "both" if len(modes) == 2 else ("ots" if modes == [True] else "cts"),
        "is_ots": "mixed" if len(modes) == 2 else (modes[0] is True),
        "mode_counts": {
            "ots": sum(1 for r in rows_all if int(r["is_ots"]) == 1),
            "cts": sum(1 for r in rows_all if int(r["is_ots"]) == 0),
        },
        "approximations": ["synthetic tactic scenario labels"],
        "obs_id_dim": bcd.OBS_ID_DIM,
        "obs_float_dim": bcd.OBS_FLOAT_DIM,
        "team_size": bcd.TEAM_SIZE,
        "move_damage": "v1_ots_only_c_preview",
        "foe_prior": "v1_cts_team_cond_28",
        "foe_move_vocab": "cts_move_vocab_v1:%d" % bcd.AUX_VOCAB,
        "synthetic_templates": [t[0] for t in TEMPLATES],
        "synthetic_n_per_template": args.n_per_template,
    }
    out = bcd._pack_rows(rows_all, replay_ids, replay_turns, meta)
    out["sample_weight"] = np.asarray(weights, dtype=np.float32)
    bcd.save_dataset(out, args.out)
    print("[synth] wrote %s rows=%d variants=%d weights=mean %.3f" % (
        args.out, out["ids"].shape[0], len(replay_ids), float(np.mean(weights))),
        flush=True)
    sim.shutdown()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
