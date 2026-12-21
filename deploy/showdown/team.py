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


def assign_ev_spreads(team_dicts, names: StaticNames) -> list[dict]:
    """為 meta 隊伍產生合法的 Champions Stat Points 配點（0..32/項、總 66）。

    注意 Reg M-D 是 Champions 規則：MonConfig `evs`／Showdown packed `evs` 欄位
    存的是 Stat Points（C 模擬器 statcalc.c：HP=base+點+75、其他=base+點+20），
    不是主線 EV（/4）。總點數 66：
    - 速度 base>=70 且具攻擊力：32 主攻（依性格修正後 atk/spa）＋32 Spe＋2 HP
    - 其餘：32 HP＋32 主攻＋2 較高防禦
    """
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
                      names: StaticNames):
    """回傳 0-based 出場順序 list（長度 max_choose；前二為先發）。

    our_team_dicts: meta team dict list（6 隻，submitted 順序）。
    opp_species_names: 對手 showteam 物種名 list（可空）。
    """
    n = len(our_team_dicts)
    max_choose = min(int(max_choose or 4), n)
    opp_types = []
    for nm in opp_species_names or []:
        key = names.lookup_species_name(nm)
        if key:
            tps, _ = names.species_info.get(key, ((), ()))
            if tps:
                opp_types.append(list(tps))
    scored = []
    for i, m in enumerate(our_team_dicts):
        sp = names.species.get((int(m["species_id"]),
                                int(m.get("forme_id", 0))))
        key = names.lookup_species_name(sp or "")
        tps = list(names.species_info.get(key, ((), ()))[0]) if key else []
        bs = names.species_info.get(key, ((), (0,) * 6))[1] if key else (0,) * 6
        bst = float(sum(bs))
        spe = float(bs[5]) if len(bs) > 5 else 0.0
        off = 0.0
        dfn = 0.0
        if opp_types:
            for otps in opp_types:
                best = 0.0
                for st in (tps or [0]):
                    e = 1.0
                    for dt in otps:
                        e *= float(names.type_chart[dt][st])
                    best = max(best, e)
                off += best
                oe = 1.0
                for st in otps:
                    e = 1.0
                    for dt in (tps or [0]):
                        e *= float(names.type_chart[dt][st])
                    oe = max(oe, e)
                dfn += oe
            off /= max(1, len(opp_types))
            dfn /= max(1, len(opp_types))
        mv_names = {pr.to_id(names.moves.get(int(x), ""))
                    for x in (m.get("moves") or []) if int(x) > 0}
        util = 0.0
        if mv_names & {"protect", "detect", "spikyshield", "banefulbunker",
                       "kingsshield", "obstruct", "silktrap",
                       "burningbulwark"}:
            util += 0.25
        if "fakeout" in mv_names:
            util += 0.35
        if mv_names & {"tailwind", "trickroom"}:
            util += 0.15
        if mv_names & {"followme", "ragepowder"}:
            util += 0.25
        if "helpinghand" in mv_names:
            util += 0.08
        if mv_names & {"swordsdance", "nastyplot", "calmmind", "dragondance",
                       "bulkup", "quiverdance", "shellsmash", "curse"}:
            util += 0.10
        if mv_names & {"uturn", "flipturn", "partingshot", "voltswitch"}:
            util += 0.08
        if mv_names & {"heatwave", "hypervoice", "rockslide", "dazzlinggleam",
                       "blizzard", "dragonenergy", "earthquake", "surf",
                       "discharge", "electroweb", "icywind", "makeitrain",
                       "expandingforce", "muddywater", "eruption",
                       "waterspout", "lavaplume", "sludgewave"}:
            util += 0.12
        it_name = pr.to_id(names.items.get(int(m.get("item_id", 0)), ""))
        if (("ite" in it_name and "eviolite" not in it_name)
                or it_name.endswith("ite")):
            util += 0.45  # Mega stone = win condition，不因 BST 較低被板凳
        if it_name.startswith("choice"):
            util += 0.15
        if it_name in ("assaultvest", "focussash", "leftovers", "sitrusberry"):
            util += 0.06
        ab_name = pr.to_id(names.abilities.get(int(m.get("ability_id", 0)),
                                               ""))
        if ab_name in ("intimidate", "drought", "drizzle", "sandstream",
                       "snowwarning", "psychicsurge", "grassysurge",
                       "electricsurge"):
            util += 0.12
        base_score = 0.40 * off - 0.35 * dfn + bst / 650.0 \
            + spe / 900.0 + util
        lead_score = 0.40 * off - 0.25 * dfn + spe / 400.0 + util
        if "fakeout" in mv_names:
            lead_score += 0.20
        if mv_names & {"tailwind", "trickroom"}:
            lead_score += 0.10
        scored.append((base_score, lead_score, i))
    scored.sort(key=lambda x: (-x[0], x[2]))
    chosen = scored[:max_choose]
    if len(chosen) >= 2:
        leads = sorted(chosen[:max_choose], key=lambda x: (-x[1], x[2]))[:2]
        rest = [x for x in sorted(chosen, key=lambda x: (-x[0], x[2]))
                if x not in leads]
        order = [x[2] for x in leads] + [x[2] for x in rest]
    else:
        order = [x[2] for x in chosen]
    return order
