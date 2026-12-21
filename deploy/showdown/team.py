#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""team.py — meta 隊伍（MonConfig dict）↔ Showdown packed team／選隊啟發式。

- `StaticNames`：從 data/static CSV 與 showdown_dex.json 建 id→顯示名稱表。
- `team_to_packed()`：將 meta_teams_ots.json 的 6 隻 MonConfig dict 轉成
  Showdown packed team（與 sim/teams.ts pack() 相容，供 `/utm` 使用）。
- `choose_team_order()`：團隊預覽 4 帶 2 先發的簡單啟發式（BST、屬性相剋、
  Protect/Fake Out 等）；可用 CLI `--team-order` 覆寫。
"""
from __future__ import annotations

import csv
import io
import json
import os
import re
import sys


def pack_name(text) -> str:
    """Showdown Teams.packName：去除非英數字但保留大小寫。"""
    if not text:
        return ""
    return re.sub(r"[^A-Za-z0-9]+", "", str(text))

REPO = os.path.abspath(os.path.join(os.path.dirname(__file__),
                                    os.pardir, os.pardir))
for _p in (REPO, os.path.join(REPO, "data", "scripts")):
    if _p not in sys.path:
        sys.path.insert(0, _p)

import parse_replay as pr  # noqa: E402

_TYPE_NAMES = [
    "normal", "fire", "water", "electric", "grass", "ice", "fighting",
    "poison", "ground", "flying", "psychic", "bug", "rock", "ghost",
    "dragon", "dark", "steel", "fairy", "stellar",
]
_TYPE_IDX = {n: i for i, n in enumerate(_TYPE_NAMES)}


class StaticNames:
    """species/item/ability/move/nature 的 id → 名稱與基本資料表。"""

    def __init__(self, static_dir: str | None = None,
                 dex_path: str | None = None):
        self.static_dir = static_dir or os.path.join(REPO, "data", "static")
        self.dex_path = dex_path or os.path.join(REPO, "data", "raw",
                                                 "showdown_dex.json")
        self.species = {}          # (species_id, forme_id) -> name
        self.species_info = {}     # (species_id, forme_id) -> (types, stats)
        self.species_by_id = {}    # to_id(name) -> (species_id, forme_id)
        self.moves = {}            # move_id -> name
        self.move_by_id = {}       # to_id(name) / to_id(moveid) -> move_id
        self.items = {}
        self.abilities = {}
        self.natures = []          # index -> name
        self.type_chart = None     # [def_type, atk_type] multiplier
        self._load()

    def _load(self):
        with io.open(os.path.join(self.static_dir, "species.csv"),
                     encoding="utf-8", newline="") as fp:
            for row in csv.DictReader(fp):
                sid = int(row["species_id"])
                fid = int(row["forme_id"])
                key = (sid, fid)
                name = row["name"]
                self.species[key] = name
                tps = tuple(_TYPE_IDX.get(pr.to_id(t), 18)
                            for t in (row.get("types") or "").split("/") if t)
                try:
                    bs = tuple(int(x) for x in
                               (row.get("base_stats") or "").split("/"))
                except ValueError:
                    bs = (0, 0, 0, 0, 0, 0)
                if len(bs) != 6:
                    bs = (0, 0, 0, 0, 0, 0)
                self.species_info[key] = (tps, bs)
                for k in (pr.to_id(name), pr.to_id(row.get("speciesid", ""))):
                    if k:
                        self.species_by_id.setdefault(k, key)
        with io.open(os.path.join(self.static_dir, "moves.csv"),
                     encoding="utf-8", newline="") as fp:
            for row in csv.DictReader(fp):
                mid = int(row["move_id"])
                self.moves[mid] = row["name"]
                for k in (pr.to_id(row["name"]), pr.to_id(row["moveid"])):
                    if k:
                        self.move_by_id.setdefault(k, mid)
        with io.open(os.path.join(self.static_dir, "items.csv"),
                     encoding="utf-8", newline="") as fp:
            for row in csv.DictReader(fp):
                self.items[int(row["item_id"])] = row["name"]
        with io.open(os.path.join(self.static_dir, "abilities.csv"),
                     encoding="utf-8", newline="") as fp:
            for row in csv.DictReader(fp):
                self.abilities[int(row["ability_id"])] = row["name"]
        with open(self.dex_path, encoding="utf-8") as fp:
            dex = json.load(fp)
        self.natures = [str(n.get("name") or n.get("id") or "")
                        for n in dex.get("natures", [])]
        _stat_idx = {"atk": 1, "def": 2, "spa": 3, "spd": 4, "spe": 5}
        self.nature_mods = []
        for nat in dex.get("natures", []):
            self.nature_mods.append((
                _stat_idx.get(pr.to_id(nat.get("plus") or ""), -1),
                _stat_idx.get(pr.to_id(nat.get("minus") or ""), -1),
            ))
        # type_chart[def][atk]
        chart = [[1.0] * 19 for _ in range(19)]
        mp = {0: 1.0, 1: 2.0, 2: 0.5, 3: 0.0}
        tids = {str(t.get("name", "")).lower(): int(t.get("id", i))
                for i, t in enumerate(dex.get("types", []))}
        # dex type id == _TYPE_NAMES index（extract_showdown_dex 已排序）
        for def_t, row in (dex.get("type_chart") or {}).items():
            di = tids.get(def_t.lower(), _TYPE_IDX.get(def_t.lower()))
            if di is None or not (0 <= di < 19):
                continue
            for atk_t, v in row.items():
                ai = tids.get(atk_t.lower(), _TYPE_IDX.get(atk_t.lower()))
                if ai is None or not (0 <= ai < 19):
                    continue
                chart[di][ai] = mp.get(int(v), 1.0)
        self.type_chart = chart

    # ---- 查詢輔助 -----------------------------------------------------
    def name_of_cfg(self, cfg) -> str:
        return self.species.get((int(cfg.species_id),
                                 int(cfg.forme_id)), "")

    def info_of_cfg(self, cfg):
        return self.species_info.get(
            (int(cfg.species_id), int(cfg.forme_id)), ((), (0,) * 6))

    def move_id(self, text: str):
        return self.move_by_id.get(pr.to_id(text))

    def lookup_species_name(self, name: str):
        return self.species_by_id.get(pr.to_id(name))

    def lookup_species_id_str(self, name: str):
        key = self.lookup_species_name(name)
        return pr.to_id(self.species.get(key, "")) if key else ""

    def species_name_of_cfg(self, cfg) -> str:
        return self.species.get((int(cfg.species_id),
                                 int(cfg.forme_id)), "")


_MOVE_INFO = None
_MEGA_STONE_ITEMS = None
_MEGA_STONE_MAP = None
_SPECIES_ABILITIES = None
_MOVE_CAT = {"physical": 0, "special": 1, "status": 2}
_ATE_ABILITY = {
    "aerilate": 9, "pixilate": 17, "refrigerate": 5, "galvanize": 3,
}


def _load_move_info() -> dict:
    """moves.csv -> {move_id: (cat:int, base_power:float, type_idx:int, spread:int)}."""
    global _MOVE_INFO
    if _MOVE_INFO is not None:
        return _MOVE_INFO
    out = {}
    path = os.path.join(REPO, "data", "static", "moves.csv")
    with io.open(path, encoding="utf-8", newline="") as fp:
        for row in csv.DictReader(fp):
            try:
                mid = int(row["move_id"])
            except (TypeError, ValueError):
                continue
            cat = _MOVE_CAT.get((row.get("category") or "").strip().lower(), 2)
            try:
                bp = float(row.get("base_power") or 0)
            except ValueError:
                bp = 0.0
            tidx = _TYPE_IDX.get((row.get("type") or "").strip().lower(), 18)
            tgt = (row.get("target") or "").strip()
            spread = 1 if tgt in ("allAdjacentFoes", "allAdjacent") else 0
            out[mid] = (cat, bp, tidx, spread)
    _MOVE_INFO = out
    return out


def _load_mega_stone_items() -> set:
    """items.csv -> set of item_ids whose megaStone field is non-empty."""
    global _MEGA_STONE_ITEMS
    if _MEGA_STONE_ITEMS is not None:
        return _MEGA_STONE_ITEMS
    out = set()
    path = os.path.join(REPO, "data", "static", "items.csv")
    with io.open(path, encoding="utf-8", newline="") as fp:
        for row in csv.DictReader(fp):
            ms = (row.get("megaStone") or "").strip()
            if ms and ms not in ("{}", "null"):
                try:
                    out.add(int(row["item_id"]))
                except (TypeError, ValueError):
                    pass
    _MEGA_STONE_ITEMS = out
    return out


def _load_mega_stone_map() -> dict:
    """items.csv -> {to_id(itemid/name): mega species name}."""
    global _MEGA_STONE_MAP
    if _MEGA_STONE_MAP is not None:
        return _MEGA_STONE_MAP
    out = {}
    path = os.path.join(REPO, "data", "static", "items.csv")
    with io.open(path, encoding="utf-8", newline="") as fp:
        for row in csv.DictReader(fp):
            ms = (row.get("megaStone") or "").strip()
            if not ms or ms in ("{}", "null"):
                continue
            try:
                stones = json.loads(ms)
            except (ValueError, TypeError):
                continue
            if isinstance(stones, dict) and stones:
                mega = str(next(iter(stones.values())))
                for key in (row.get("itemid"), row.get("name")):
                    k = pr.to_id(key or "")
                    if k:
                        out[k] = mega
    _MEGA_STONE_MAP = out
    return out


def _load_species_abilities() -> dict:
    """species.csv -> {(species_id, forme_id): tuple(ability_id_name)}."""
    global _SPECIES_ABILITIES
    if _SPECIES_ABILITIES is not None:
        return _SPECIES_ABILITIES
    out = {}
    path = os.path.join(REPO, "data", "static", "species.csv")
    with io.open(path, encoding="utf-8", newline="") as fp:
        for row in csv.DictReader(fp):
            try:
                key = (int(row["species_id"]), int(row["forme_id"]))
            except (KeyError, TypeError, ValueError):
                continue
            ids_l = []
            for x in (row.get("abilities") or "").split("/"):
                try:
                    aid = int(x)
                except ValueError:
                    continue
                if aid > 0:
                    ids_l.append(aid)
            out[key] = tuple(ids_l)
    # convert ability ids to to_id names using abilities.csv directly
    ab_by_id = {}
    path = os.path.join(REPO, "data", "static", "abilities.csv")
    with io.open(path, encoding="utf-8", newline="") as fp:
        for row in csv.DictReader(fp):
            try:
                ab_by_id[int(row["ability_id"])] = pr.to_id(row.get("name") or "")
            except (KeyError, TypeError, ValueError):
                pass
    for key, ids in list(out.items()):
        out[key] = tuple(ab_by_id.get(int(a), "") for a in ids)
    _SPECIES_ABILITIES = out
    return out


def assign_ev_spreads(team_dicts, names: StaticNames) -> list[dict]:
    """為 meta 隊伍產生合法的 Champions Stat Points 配點（0..32/項、總 66）。

    注意 Reg M-D 是 Champions 規則：MonConfig `evs`／Showdown packed `evs` 欄位
    存的是 Stat Points（C 模擬器 statcalc.c：HP=base+點+75、其他=base+點+20），
    不是主線 EV（/4）。總點數 66：
    - 速度 base>=70 且具攻擊力：32 主攻（依性格修正後 atk/spa）＋32 Spe＋2 HP
    - 其餘：32 HP＋32 主攻＋2 較高防禦
    """
    move_info = _load_move_info()
    out = []
    for m in team_dicts:
        d = dict(m)
        key = (int(d["species_id"]), int(d.get("forme_id", 0)))
        _types, bs = names.species_info.get(key, ((), (50,) * 6))
        if len(bs) < 6:
            bs = (50,) * 6
        nid = int(d.get("nature_id", 0))
        plus, minus = ((names.nature_mods[nid]
                        if 0 <= nid < len(names.nature_mods)
                        else (-1, -1)))
        def _nat(stat_i):
            if stat_i == plus:
                return 1.1
            if stat_i == minus:
                return 0.9
            return 1.0
        # M3g-fix: pick offensive stat from actual damaging moves (not base
        # Attack/Special Attack alone).  Timid special Salamence (base Atk 135
        # > SpA 110) used to receive 32 Atk / 0 SpA.
        phys_bp = 0.0
        spec_bp = 0.0
        for mid in (d.get("moves") or []):
            try:
                mid = int(mid)
            except (TypeError, ValueError):
                continue
            info = move_info.get(mid)
            if not info:
                continue
            cat, bp, _tid, _sp = info
            if cat == 2 or bp < 40.0:
                continue
            if cat == 0:
                phys_bp += bp
            elif cat == 1:
                spec_bp += bp
        if phys_bp > spec_bp:
            off_stat = 1
        elif spec_bp > phys_bp:
            off_stat = 3
        else:
            atk_score = bs[1] * _nat(1)
            spa_score = bs[3] * _nat(3)
            off_stat = 1 if atk_score >= spa_score else 3
        evs = [0, 0, 0, 0, 0, 0]
        if bs[5] >= 70 and max(bs[1], bs[3]) >= 80:
            evs[off_stat] = 32
            evs[5] = 32
            evs[0] = 2
        else:
            evs[0] = 32
            evs[off_stat] = 32
            evs[2 if bs[2] >= bs[4] else 4] = 2
        d["evs"] = evs
        d["ivs"] = [31] * 6
        out.append(d)
    return out


def meta_team_to_sets(team_dicts, names: StaticNames) -> list[dict]:
    """meta MonConfig dict list → replay_to_sim set dict list（我方完整配置）。"""
    out = []
    for m in team_dicts:
        sp_key = (int(m["species_id"]), int(m.get("forme_id", 0)))
        species = names.species.get(sp_key, "")
        item = names.items.get(int(m.get("item_id", 0)), "")
        ability = names.abilities.get(int(m.get("ability_id", 0)), "")
        moves = [names.moves[int(x)] for x in (m.get("moves") or [])
                 if int(x) > 0]
        nid = int(m.get("nature_id", 0))
        nature = names.natures[nid] if 0 <= nid < len(names.natures) else ""
        evs = [int(x) for x in (m.get("evs") or [0] * 6)]
        ivs = [int(x) for x in (m.get("ivs") or [31] * 6)]
        while len(evs) < 6:
            evs.append(0)
        while len(ivs) < 6:
            ivs.append(31)
        g = int(m.get("gender", 0))
        gender = "M" if g == 1 else ("F" if g == 2 else None)
        tera = m.get("tera_type", 0)
        tera_name = (_tera_type_name(int(tera), names)
                     if tera else None)
        out.append({
            "name": species, "species": species, "item": item,
            "ability": ability, "moves": moves, "nature": nature,
            "evs": evs, "ivs": ivs, "level": int(m.get("level", 50)),
            "gender": gender, "shiny": False,
            "happiness": int(m.get("happiness", 255)),
            "tera_type": tera_name, "hp_type": "", "pokeball": "",
            "gigantamax": False, "dynamax_level": 10,
        })
    return out


def team_to_packed(team_dicts, names: StaticNames) -> str:
    """meta_teams_ots.json 的隊伍（list of MonConfig dict）→ packed team。"""
    sets = []
    for m in team_dicts:
        sp_key = (int(m["species_id"]), int(m.get("forme_id", 0)))
        species = names.species.get(sp_key)
        if not species:
            raise KeyError(f"species id 無名稱：{sp_key}")
        item = names.items.get(int(m.get("item_id", 0)), "")
        ability = names.abilities.get(int(m.get("ability_id", 0)), "")
        moves = [names.moves[int(x)] for x in (m.get("moves") or [])
                 if int(x) > 0]
        nature = ""
        nid = int(m.get("nature_id", 0))
        if 0 <= nid < len(names.natures):
            nature = names.natures[nid]
        evs = [int(x) for x in (m.get("evs") or [0] * 6)]
        ivs = [int(x) for x in (m.get("ivs") or [31] * 6)]
        while len(evs) < 6:
            evs.append(0)
        while len(ivs) < 6:
            ivs.append(31)
        ev_s = ",".join("" if v == 0 else str(v) for v in evs)
        if ev_s == ",,,,,":
            ev_s = ""
        iv_s = ",".join("" if v == 31 else str(v) for v in ivs)
        if iv_s == ",,,,,":
            iv_s = ""
        g = int(m.get("gender", 0))
        gender = "M" if g == 1 else ("F" if g == 2 else "")
        level = int(m.get("level", 50))
        happy = int(m.get("happiness", 255))
        # misc（field 11）：happiness[,hpType,pokeball,gigantamax,dynamax,tera]
        misc = "" if happy == 255 else str(happy)
        tera = m.get("tera_type", 0)
        if tera:
            # meta pool 的 tera_type=0 代表未設定；非 0 時需 type 名稱
            tname = _tera_type_name(int(tera), names)
            if tname:
                if not misc:
                    misc = ""
                misc += f",,,,,{tname}"
        fields = [
            pack_name(species),  # name（無暱稱）
            "",                  # species（與 name 相同→空）
            pack_name(item) if item else "",
            pack_name(ability) if ability else "",
            ",".join(pack_name(x) for x in moves),
            pack_name(nature) if nature else "",
            ev_s,
            gender,
            iv_s,
            "",                  # shiny
            "" if level == 100 else str(level),
            misc,
        ]
        sets.append("|".join(fields))
    return "]".join(sets)


def _tera_type_name(tera_id: int, names: StaticNames) -> str:
    # dex types id → 名稱（type id 與 _TYPE_NAMES 索引一致）
    if 0 <= int(tera_id) < len(_TYPE_NAMES):
        return _TYPE_NAMES[int(tera_id)].capitalize()
    return ""


def choose_team_order(our_team_dicts, opp_species_names, max_choose,
                      names: StaticNames, opp_sets=None):
    """Return 0-based order (length max_choose; first two are leads).

    opp_sets: optional list of unpacked Showdown showteam dicts (OTS).  When
    given, uses opponent moves/items/abilities for matchup and roles; otherwise
    falls back to opponent species types from |poke|.
    """
    n = len(our_team_dicts)
    max_choose = min(int(max_choose or 4), n)
    move_info = _load_move_info()
    type_chart = names.type_chart
    mega_stones = _load_mega_stone_items()

    opp_profiles = []
    if opp_sets:
        for st in opp_sets:
            spn = st.get("species") or st.get("name") or ""
            key = names.lookup_species_name(spn)
            if not key:
                continue
            tps = list(names.species_info.get(key, ((), ()))[0] or ())
            if not tps:
                continue
            item_key = pr.to_id(st.get("item_id") or st.get("item") or "")
            mega_name = _load_mega_stone_map().get(item_key)
            ab_names = []
            kidx = None
            if mega_name:
                kidx = names.lookup_species_name(mega_name)
                if kidx is not None:
                    ab_names = list(_load_species_abilities().get(kidx, ()))
            if not ab_names:
                ab_name = pr.to_id(st.get("ability_id")
                                   or st.get("ability") or "")
                if ab_name:
                    ab_names = [ab_name]
            ate_ab = None
            for an in ab_names:
                if an in _ATE_ABILITY:
                    ate_ab = an
                    break
            raw_moves = []
            for mid in (st.get("move_ids") or []):
                try:
                    mid = int(mid)
                except (TypeError, ValueError):
                    continue
                info = move_info.get(mid)
                if info and info[0] != 2 and info[1] > 0:
                    raw_moves.append(info)
            if not raw_moves:
                for nm in (st.get("moves") or []):
                    mid = names.move_by_id.get(pr.to_id(nm))
                    info = move_info.get(mid) if mid else None
                    if info and info[0] != 2 and info[1] > 0:
                        raw_moves.append(info)
            if not raw_moves:
                for t in tps:
                    raw_moves.append((1, 80.0, int(t), 0))
            mv_list = []
            for cat, bp, mt, sp in raw_moves:
                if ate_ab is not None and mt == 0:
                    mt = _ATE_ABILITY[ate_ab]
                    bp = bp * 1.2
                mv_list.append((cat, bp, mt, sp))
            opp_profiles.append({
                "types": tps, "moves": mv_list,
                "mega_ability": ate_ab or (ab_names[0] if ab_names else ""),
            })
    else:
        for nm in opp_species_names or []:
            key = names.lookup_species_name(nm)
            if not key:
                continue
            tps = list(names.species_info.get(key, ((), ()))[0] or ())
            if tps:
                # CTS/no-showteam fallback: synthesize STAB attacks from species
                # types so 4x weaknesses / spread Ice (Blizzard) still affect
                # preview scoring and lead risk.
                moves = []
                for t in tps:
                    ti = int(t)
                    if ti == 5:      # Ice -> Blizzard spread proxy
                        moves.append((1, 110.0, ti, 1))
                    else:
                        moves.append((1, 100.0, ti, 0))
                opp_profiles.append({"types": tps, "moves": moves})

    def _eff(def_types, atk_type):
        e = 1.0
        for dt in def_types:
            if 0 <= int(dt) < len(type_chart):
                e *= float(type_chart[int(dt)][int(atk_type)])
        return e

    ability_immune_type = {
        "flashfire": 1, "wellbakedbody": 1,
        "waterabsorb": 2, "stormdrain": 2, "dryskin": 2,
        "voltabsorb": 3, "lightningrod": 3, "motordrive": 3,
        "sapsipper": 4, "levitate": 8, "eartheater": 8,
    }

    def _def_eff(p, atk_type):
        if ability_immune_type.get(p.get("ability", "")) == int(atk_type):
            return 0.0
        return _eff(p["types"] or [0], atk_type)

    profiles = []
    for i, m in enumerate(our_team_dicts):
        sp = names.species.get((int(m["species_id"]),
                                int(m.get("forme_id", 0))))
        key = names.lookup_species_name(sp or "")
        tps = list(names.species_info.get(key, ((), ()))[0]) if key else []
        bs = names.species_info.get(key, ((), (0,) * 6))[1] if key else (0,) * 6
        if len(bs) < 6:
            bs = (0,) * 6
        mv_list = []
        mv_names = set()
        for x in (m.get("moves") or []):
            try:
                mid = int(x)
            except (TypeError, ValueError):
                continue
            if mid <= 0:
                continue
            nm = names.moves.get(mid, "")
            if nm:
                mv_names.add(pr.to_id(nm))
            info = move_info.get(mid)
            if info and info[0] != 2 and info[1] > 0:
                mv_list.append(info)
        ab_name = pr.to_id(names.abilities.get(int(m.get("ability_id", 0)),
                                               ""))
        it_id = int(m.get("item_id", 0))
        it_name = pr.to_id(names.items.get(it_id, ""))
        profiles.append({
            "i": i, "sp": sp, "types": tps, "bs": bs, "moves": mv_list,
            "mv_names": mv_names, "ability": ab_name, "item": it_name,
            "item_id": it_id,
        })

    # --- individual matchup scores -------------------------------------
    for p in profiles:
        tps = p["types"]
        bs = p["bs"]
        mv_list = p["moves"]
        bst = float(sum(bs))
        spe = float(bs[5]) if len(bs) > 5 else 0.0
        off = 0.0
        dfn = 0.0
        if opp_profiles:
            for op in opp_profiles:
                otps = op["types"]
                omoves = op["moves"]
                if mv_list:
                    best = 0.0
                    for cat, bp, mt, _sp in mv_list:
                        e = _eff(otps, mt)
                        if e <= 0.0:
                            continue
                        stab = 1.3 if mt in tps else 1.0
                        best = max(best, e * (bp / 100.0) * stab)
                    off += best
                else:
                    best = 0.0
                    for st in (tps or [0]):
                        best = max(best, _eff(otps, st))
                    off += best
                if omoves:
                    worst = 0.0
                    for cat, bp, mt, _sp in omoves:
                        e = _def_eff(p, mt)
                        worst = max(worst, e * (bp / 100.0))
                    dfn += worst
                else:
                    worst = 1.0 if not tps else 0.0
                    for st in otps:
                        worst = max(worst, _def_eff(p, st))
                    dfn += worst
            off /= max(1, len(opp_profiles))
            dfn /= max(1, len(opp_profiles))
        weak4_spread = False
        weak4_single = False
        spread_resist = 0.0
        for op in opp_profiles:
            for cat, bp, mt, sp in op["moves"]:
                if bp < 70.0:
                    continue
                e = _def_eff(p, mt)
                if e >= 4.0 and bp >= 80.0:
                    if sp:
                        weak4_spread = True
                    else:
                        weak4_single = True
                if sp and bp >= 90.0 and e <= 0.5:
                    spread_resist = max(
                        spread_resist,
                        0.40 if e <= 0.25 else 0.12)
        p["weak4_penalty"] = (0.70 if weak4_spread else 0.0) + (
            0.10 if weak4_single else 0.0)
        p["spread_resist_bonus"] = spread_resist
        p["off"] = off
        p["dfn"] = dfn
        p["bst"] = bst
        p["spe"] = spe

    # --- role / ability synergy ----------------------------------------
    terrain_setter = {
        "grassysurge": "grassy", "electricsurge": "electric",
        "psychicsurge": "psychic", "mistysurge": "misty",
    }
    seed_terrain = {
        "grassyseed": "grassy", "electricseed": "electric",
        "psychicseed": "psychic", "mistyseed": "misty",
    }
    terrain_moves = {
        "grassyglide": "grassy", "expandingforce": "psychic",
        "risingvoltage": "electric",
    }
    weather_setter = {
        "drizzle": "rain", "drought": "sun", "sandstream": "sand",
        "snowwarning": "snow",
    }
    weather_speed = {
        "swiftswim": "rain", "chlorophyll": "sun", "sandrush": "sand",
        "slushrush": "snow",
    }
    syn_base = [0.0] * n
    syn_lead = [0.0] * n
    for a in range(n):
        for b in range(n):
            if a == b:
                continue
            pa, pb = profiles[a], profiles[b]
            # Terrain setter + seed/terrain-abuser.
            t = terrain_setter.get(pa["ability"])
            if t:
                consumed = (seed_terrain.get(pb["item"]) == t
                            or any(terrain_moves.get(mv) == t
                                   for mv in pb["mv_names"])
                            or (pb["ability"] == "quarkdrive"
                                and t == "electric")
                            or (pb["ability"] == "protosynthesis"
                                and t == "sun"))
                if consumed:
                    bonus = 0.25
                    lead_bonus = 0.25
                    if (pb["ability"] == "unburden"
                            and seed_terrain.get(pb["item"]) == t):
                        bonus += 0.12
                        lead_bonus += 0.28
                    syn_base[a] += bonus
                    syn_base[b] += bonus
                    syn_lead[a] += lead_bonus
                    syn_lead[b] += lead_bonus
            # Weather setter + weather speed ability.
            w = weather_setter.get(pa["ability"])
            if w and weather_speed.get(pb["ability"]) == w:
                syn_base[a] += 0.18
                syn_base[b] += 0.18
                syn_lead[a] += 0.12
                syn_lead[b] += 0.12
    for p in profiles:
        p["base_score"] = (0.40 * p["off"] - 0.35 * p["dfn"]
                           + p["bst"] / 650.0 + p["spe"] / 900.0
                           - p["weak4_penalty"]
                           + p["spread_resist_bonus"])
        p["lead_score"] = (0.40 * p["off"] - 0.35 * p["dfn"]
                           + p["spe"] / 400.0)

    # --- utility / roles ----------------------------------------------
    spread_moves = {
        "heatwave", "hypervoice", "rockslide", "dazzlinggleam", "blizzard",
        "dragonenergy", "earthquake", "surf", "discharge", "electroweb",
        "icywind", "makeitrain", "expandingforce", "muddywater", "eruption",
        "waterspout", "lavaplume", "sludgewave",
    }
    protect_moves = {
        "protect", "detect", "spikyshield", "banefulbunker", "kingsshield",
        "obstruct", "silktrap", "burningbulwark",
    }
    setup_moves = {
        "swordsdance", "nastyplot", "calmmind", "dragondance", "bulkup",
        "quiverdance", "shellsmash", "curse",
    }
    pivot_moves = {"uturn", "flipturn", "partingshot", "voltswitch"}
    for p in profiles:
        mv_names = p["mv_names"]
        it_name = p["item"]
        ab_name = p["ability"]
        util = 0.0
        if mv_names & protect_moves:
            util += 0.25
        if "fakeout" in mv_names:
            util += 0.35
        if mv_names & {"tailwind", "trickroom"}:
            util += 0.15
        if mv_names & {"followme", "ragepowder"}:
            util += 0.25
        if "helpinghand" in mv_names:
            util += 0.08
        if mv_names & setup_moves:
            util += 0.10
        if mv_names & pivot_moves:
            util += 0.08
        if mv_names & spread_moves:
            util += 0.12
        if p["item_id"] in mega_stones:
            util += 0.30  # win-condition option (not stackable in battle)
        if it_name.startswith("choice"):
            util += 0.15
        if it_name in ("assaultvest", "focussash", "leftovers",
                       "sitrusberry"):
            util += 0.06
        if ab_name in ("intimidate", "drought", "drizzle", "sandstream",
                       "snowwarning", "psychicsurge", "grassysurge",
                       "electricsurge"):
            util += 0.12
        p["util"] = util
        p["base_total"] = p["base_score"] + util + syn_base[p["i"]]
        p["lead_total"] = p["lead_score"] + util + syn_lead[p["i"]]
        # Lead hazard: known opponent moves that hit this mon super-effectively
        # with high base power make it a risky lead.
        lead_risk = 0.0
        if opp_profiles:
            for op in opp_profiles:
                m = 0.0
                severe = False
                spread_hit = False
                for cat, bp, mt, sp in op["moves"]:
                    e = _def_eff(profiles[p["i"]], mt)
                    m = max(m, e * (bp / 100.0))
                    if e >= 2.0 and bp >= 80.0:
                        severe = True
                    if sp and e >= 1.0 and bp >= 100.0:
                        spread_hit = True
                if m > 1.5:
                    lead_risk += 0.05 * (m - 1.5)
                if severe:
                    lead_risk += 0.20
                if spread_hit:
                    lead_risk += 0.15
        p["lead_total"] -= lead_risk
        if "fakeout" in mv_names:
            p["lead_total"] += 0.20
        if mv_names & {"tailwind", "trickroom"}:
            p["lead_total"] += 0.10

    if os.environ.get("TEAM_PREVIEW_DEBUG"):
        for p in profiles:
            print("[preview] %d %s off=%.3f dfn=%.3f base=%.3f "
                  "lead=%.3f util=%.3f syn_base=%.3f syn_lead=%.3f"
                  % (p["i"], p["sp"], p["off"], p["dfn"],
                     p["base_total"], p["lead_total"], p["util"],
                     syn_base[p["i"]], syn_lead[p["i"]]), flush=True)
    scored = sorted(profiles, key=lambda p: (-p["base_total"], p["i"]))
    chosen = scored[:max_choose]
    if len(chosen) >= 2:
        leads = sorted(chosen, key=lambda p: (-p["lead_total"], p["i"]))[:2]
        lead_ids = {p["i"] for p in leads}
        rest = [p for p in chosen if p["i"] not in lead_ids]
        order = [p["i"] for p in leads] + [p["i"] for p in rest]
    else:
        order = [p["i"] for p in chosen]
    return order
