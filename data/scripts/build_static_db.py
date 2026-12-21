#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
build_static_db.py — 由 showdown_dex.json 產生 C 端靜態資料庫（M1）

輸入（上游自動產出，禁止手刻）:
  data/raw/showdown_dex.json       ← extract_showdown_dex.mjs

輸出（全部自動產生，存放於 data/static/）:
  registry_lock.json               永久 ID 鎖定表（Append-Only，既有 ID 只增不改）
  staticdb.bin                     C 端 fread 載入之二進位靜態表（含 PKSD header + CRC32）
  ruleset_reg_md.bin                VGC 2026 Reg M-D 合法性 RulesetMask
  ruleset_all_dex.bin               全開放 RulesetMask（測試 / 校準用）
  manifest.json                     上游 commit、筆數、SHA-256、CRC32 供自檢與審計
  species.csv / moves.csv / abilities.csv / items.csv   人類可讀檢視表

二進位佈局（全部 little-endian，結構體大小以 _Static_assert 鎖定）:
  StaticDBHeader                     64 B
  uint16_t species_forme_offset[4096] 8192 B  (0xFFFF = 無資料)
  uint8_t  species_forme_count[4096]  4096 B
  SpeciesEntry dex_entries[N]          28 B each
  MoveEntry    moves[1 + max_move_id]  28 B each (schema 2: +effect_arg2/arg3; index == move_id)
  AbilityEntry abilities[1 + max_ability_id] 12 B each
  ItemEntry    items[1 + max_item_id]  20 B each
  uint8_t  type_chart_q2[20][20]        400 B (value = multiplier * 4)

用法:
  python data/scripts/build_static_db.py
  python data/scripts/build_static_db.py --rebuild-lock   # ⚠ 僅開發期重建，破壞跨賽季 ID 穩定性
"""

from __future__ import annotations

import argparse
import csv
import hashlib
import json
import os
import struct
import sys
import zlib

# ---------------------------------------------------------------------------
# 與 sim/include/ids.h / staticdb.h 對齊之常數（單一真理來源 = 本檔與 headers 同步）
# ---------------------------------------------------------------------------

SCHEMA_VERSION = 2
MAGIC_PKSD = 0x504B5344  # little-endian bytes: 'P','K','S','D'

SPECIES_MAX = 4096
FORME_MAX = 64
DEX_ENTRY_MAX = 4096
MOVE_MAX = 4096
ABILITY_MAX = 1024
ITEM_MAX = 2048
TYPE_MAX = 32
TYPE_CHART_DIM = 20  # 0..17 標準 + 18 Stellar + 19 Typeless

# TypeID（順序必須等於 showdown_dex.json 的 type_order）
TYPE_ORDER = [
    "Normal", "Fire", "Water", "Electric", "Grass", "Ice", "Fighting", "Poison", "Ground",
    "Flying", "Psychic", "Bug", "Rock", "Ghost", "Dragon", "Dark", "Steel", "Fairy", "Stellar",
]
TYPE_ID = {name: i for i, name in enumerate(TYPE_ORDER)}
TYPE_ID["???"] = 19          # Typeless
TYPE_NONE = 0xFF

# Showdown damageTaken code → Q2 定點倍率（value = multiplier * 4）
# Showdown: 0=等倍(1x), 1=效果絕佳(2x), 2=減半(0.5x), 3=免疫(0x)
DAMAGE_TAKEN_TO_Q2 = {0: 4, 1: 8, 2: 2, 3: 0}

# 招式 category
CATEGORY_PHYSICAL = 0
CATEGORY_SPECIAL = 1
CATEGORY_STATUS = 2
CATEGORY_MAP = {"Physical": CATEGORY_PHYSICAL, "Special": CATEGORY_SPECIAL, "Status": CATEGORY_STATUS}

# M3c-4：天氣/場地 ID（ids.h WeatherID/TerrainID 枚舉同步）
WEATHER_ID = {"sunnyday": 1, "raindance": 2, "sandstorm": 3,
              "snowscape": 4, "hail": 4, "desolateland": 5, "primordialsea": 6}
TERRAIN_ID = {"electricterrain": 1, "grassyterrain": 2,
              "psychicterrain": 3, "mistyterrain": 4}

# 招式 target（對齊 ids.h 的 MoveTarget 枚舉；順序固定不可重排）
MOVE_TARGETS = [
    "normal",            # 0 單體
    "allAdjacentFoes",   # 1 敵方全體
    "allAdjacent",       # 2 全場鄰近（含己方）
    "any",               # 3 任意單體
    "self",              # 4 自身
    "allySide",          # 5 己方陣營
    "foeSide",           # 6 敵方陣營
    "randomNormal",      # 7 隨機敵方
    "all",               # 8 全場全體
    "allyTeam",          # 9 己方全隊
    "adjacentAlly",      # 10 相鄰隊友
    "adjacentAllyOrSelf",  # 11 相鄰隊友或自身
    "adjacentFoe",       # 12 相鄰敵方
    "scripted",          # 13 腳本指定（由效果決定）
]
TARGET_ID = {name: i for i, name in enumerate(MOVE_TARGETS)}

# 招式 effect_flags 位元（對齊 ids.h 的 MOVE_FLAG_*）
MOVE_FLAG_BITS = [
    ("protect", 0),
    ("mirror", 1),
    ("contact", 2),
    ("sound", 3),
    ("punch", 4),
    ("bite", 5),
    ("pulse", 6),
    ("bullet", 7),
    ("wind", 8),
    ("slicing", 9),
    ("powder", 10),
    ("heal", 11),
    ("bypasssub", 12),
    ("allyanim", 13),
    ("metronome", 14),
    ("gravity", 15),
    ("charge", 16),
    ("recharge", 17),
    ("failencore", 18),
    ("nonsky", 19),
    ("distance", 20),
    ("noassist", 21),
    ("futuremove", 22),
    ("failinstruct", 26),   # M3d-2 批六二：instruct.onHit 之失敗條件（lastMove.flags.failinstruct）
    ("mustpressure", 27),    # M3d-2 批六三：getMoveTargets pressureTargets=全活敵方（spikes/terablast 等）
]

# 特性 effect_flags 位元（對齊 ids.h 的 ABILITY_FLAG_*）
ABILITY_FLAG_BREAKABLE = 1 << 0       # flags.breakable
ABILITY_FLAG_CANTSUPPRESS = 1 << 1    # flags.cantsuppress
ABILITY_FLAG_NOENTRAIN = 1 << 2       # flags.noentrain
ABILITY_FLAG_NOTRACE = 1 << 3         # flags.notrace
ABILITY_FLAG_FAILSKILLSWAP = 1 << 4   # flags.failskillswap

# 道具 effect_flags 位元（對齊 ids.h 的 ITEM_FLAG_*）
ITEM_FLAG_BERRY = 1 << 0
ITEM_FLAG_CHOICE = 1 << 1
ITEM_FLAG_GEM = 1 << 2
ITEM_FLAG_MEGA_STONE = 1 << 3
ITEM_FLAG_POKEBALL = 1 << 4

# 物種 species_flags 位元（對齊 design doc §2.4 與 ids.h）
SPECIES_FLAG_RESTRICTED_LEGENDARY = 1 << 0
SPECIES_FLAG_MYTHICAL = 1 << 1
SPECIES_FLAG_PARADOX = 1 << 2
SPECIES_FLAG_BATTLE_ONLY = 1 << 3
SPECIES_FLAG_NFE = 1 << 4

# Showdown data/moves.ts hasSheerForceBoost（extract_showdown_dex.mjs 尚未輸出該欄位；
# 目前僅 Order Up / Electro Shot 兩招——以 ID 清單過渡，未來改由 raw dex 欄位提供）
SHEER_FORCE_BOOST_MOVES = {"orderup", "electroshot"}

# MoveEntry.spare[0] 位元（staticdb.h MOVE_SPARE_*）
MOVE_SPARE_HAS_SECONDARY = 0x01
MOVE_SPARE_HAS_FLINCH = 0x02
MOVE_SPARE_SHEER_FORCE_BOOST = 0x04
MOVE_SPARE_SECONDARY_SELF = 0x08
MOVE_SPARE_BREAKSPROTECT = 0x10   # breaksProtect (Feint/Phantom Force/Shadow Force/Hyperspace*)

# RulesetMask.ruleset_flags 位元
RULESET_ALLOW_TERA = 1 << 0
RULESET_ALLOW_MEGA = 1 << 1
RULESET_OTS = 1 << 2
RULESET_SPECIES_CLAUSE = 1 << 3
RULESET_ITEM_CLAUSE = 1 << 4

REG_MD_FLAGS = (RULESET_ALLOW_TERA | RULESET_ALLOW_MEGA | RULESET_OTS |
                RULESET_SPECIES_CLAUSE | RULESET_ITEM_CLAUSE)
REG_MD_RESTRICTED_LIMIT = 0
REG_MD_BRING_COUNT = 4
ALL_DEX_FLAGS = REG_MD_FLAGS
ALL_DEX_RESTRICTED_LIMIT = 2

# ---------------------------------------------------------------------------
# 路徑
# ---------------------------------------------------------------------------

REPO_ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", ".."))
RAW_DEX = os.path.join(REPO_ROOT, "data", "raw", "showdown_dex.json")
STATIC_DIR = os.path.join(REPO_ROOT, "data", "static")
LOCK_PATH = os.path.join(STATIC_DIR, "registry_lock.json")


# ---------------------------------------------------------------------------
# registry_lock.json：Append-Only 永久 ID 鎖定
# ---------------------------------------------------------------------------

def load_lock():
    if os.path.exists(LOCK_PATH):
        with open(LOCK_PATH, "r", encoding="utf-8") as f:
            return json.load(f)
    return None


def build_lock_fresh(dex):
    """初次建立：依確定性規則編號，0 保留為 NONE/HIDDEN。"""
    lock = {"schema": 1, "species_formes": {}, "moves": {}, "abilities": {}, "items": {}}

    # --- 物種：species_id = 全國圖鑑編號；forme_id = 該編號下型態順序（基礎型態 = 0）---
    by_num = {}
    for s in dex["species"]:
        num = s["num"]
        if not isinstance(num, int) or num < 1 or num >= SPECIES_MAX:
            continue
        by_num.setdefault(num, []).append(s)

    for num in sorted(by_num):
        entries = by_num[num]
        # 基礎型態優先（無 baseSpecies 者），其餘依 speciesid 字典序
        bases = sorted([e for e in entries if not e.get("baseSpecies")], key=lambda e: e["speciesid"])
        rest = sorted([e for e in entries if e.get("baseSpecies")], key=lambda e: e["speciesid"])
        ordered = bases + rest
        del ordered[FORME_MAX:]
        lock["species_formes"][str(num)] = [e["speciesid"] for e in ordered]

    # --- 招式 / 特性 / 道具：num > 0 者先依 num（同 num 依 id 字典序），其餘追加於後 ---
    def assign(rows, key_name, limit):
        with_num = sorted([r for r in rows if isinstance(r.get("num"), int) and r["num"] > 0],
                          key=lambda r: (r["num"], r["id"]))
        without = sorted([r for r in rows if not (isinstance(r.get("num"), int) and r["num"] > 0)],
                         key=lambda r: r["id"])
        mapping = {}
        nxt = 1  # 0 保留 = NONE / HIDDEN
        for r in with_num + without:
            mapping[r["id"]] = nxt
            nxt += 1
        if nxt > limit:
            raise SystemExit(f"[FATAL] {key_name} 數量 {nxt - 1} 超出上限 {limit - 1}")
        return mapping

    lock["moves"] = assign(dex["moves"], "moves", MOVE_MAX)
    lock["abilities"] = assign(dex["abilities"], "abilities", ABILITY_MAX)
    lock["items"] = assign(dex["items"], "items", ITEM_MAX)
    return lock


def update_lock(lock, rows, section, limit):
    """Append-Only：保留既有映射，新條目追加至 max_id + 1。"""
    mapping = lock[section]
    if mapping:
        max_id = max(mapping.values())
    else:
        max_id = 0
    # 已存在的 id 全部視為保留（即使目前資料中暫時消失）
    new_rows = [r for r in rows if r["id"] not in mapping]
    if new_rows:
        # 新條目：num>0 先依 num，再依 id
        new_rows.sort(key=lambda r: (r["num"] if isinstance(r.get("num"), int) and r["num"] > 0 else 10**9, r["id"]))
        for r in new_rows:
            max_id += 1
            mapping[r["id"]] = max_id
    if max_id >= limit:
        raise SystemExit(f"[FATAL] {section} 最大 ID {max_id} 超出上限 {limit - 1}")
    return new_rows


def update_lock_species(lock, dex):
    """Append-Only：保留既有物種型態順序，新型態尾端追加。"""
    by_num = {}
    for s in dex["species"]:
        num = s["num"]
        if isinstance(num, int) and 1 <= num < SPECIES_MAX:
            by_num.setdefault(str(num), []).append(s["speciesid"])
    sf = lock["species_formes"]
    added = 0
    for num_str, ids in by_num.items():
        lst = sf.setdefault(num_str, [])
        for sid in sorted(ids):
            if sid not in lst:
                lst.append(sid)
                added += 1
        if len(lst) > FORME_MAX:
            raise SystemExit(f"[FATAL] 物種 {num_str} 型態數 {len(lst)} 超出 FORME_MAX={FORME_MAX}")
    return added


# ---------------------------------------------------------------------------
# 欄位編碼
# ---------------------------------------------------------------------------

def map_type(name):
    if name is None:
        return TYPE_NONE
    if name not in TYPE_ID:
        raise SystemExit(f"[FATAL] 未知屬性名稱: {name!r}")
    return TYPE_ID[name]


def encode_move_flags(flags):
    bits = 0
    if not flags:
        return bits
    for key, bit in MOVE_FLAG_BITS:
        if flags.get(key):
            bits |= (1 << bit)
    return bits


def encode_move_flags_full(move):
    """encode_move_flags + 附加位元：bit23 = willCrit（必定要害；引擎對
    willCrit !== undefined 不擲 crit 骰且恆要害）；
    bit24 = 變化技仍受型別免疫（thunderwave ignoreImmunity:false —
    電系招式 vs Ground 之型別免疫照樣 -immune）。"""
    bits = encode_move_flags(move.get("flags"))
    if move.get("willCrit"):
        bits |= (1 << 23)
    if (move.get("category") == "Status" and move.get("ignoreImmunity") is False):
        bits |= (1 << 24)
    if move.get("category") != "Status":
        sb = (move.get("self") or {}).get("boosts")
        if isinstance(sb, dict) and sb and encode_boost_n(sb, 0):
            bits |= (1 << 25)   # MOVE_FLAG_SELF_BOOST（effect_arg2/arg3 編碼）
    return bits


def normalize_fraction(pair):
    """Showdown drain/recoil [num, den] → 百分比（0..100）。"""
    if not pair:
        return 0
    num, den = pair[0], pair[1]
    if not den:
        return 0
    return min(100, int(round(num * 100.0 / den)))


def encode_recoil_drain(move):
    """bit7=1 表 recoil，bit7=0 表 drain；低 7 bits 為百分比。"""
    if move.get("drain"):
        return normalize_fraction(move["drain"]) & 0x7F
    if move.get("recoil"):
        return 0x80 | (normalize_fraction(move["recoil"]) & 0x7F)
    return 0


STATUS_CODE = {"brn": 1, "par": 2, "psn": 3, "tox": 4, "slp": 5, "frz": 6}
STAT_INDEX = {"atk": 0, "def": 1, "spa": 2, "spd": 3, "spe": 4, "accuracy": 5, "evasion": 6}


def encode_secondary_chance(move):
    """取 secondary / secondaries 的最高機率（0 = 無通用附加效果）。
    變化技之 top-level status（雷霆波等，M3c-1 effect_id 3）→ 機率 100。"""
    sec = move.get("secondary")
    secs = move.get("secondaries")
    chance = 0
    if isinstance(sec, dict):
        chance = max(chance, int(sec.get("chance", 0) or 0))
    if isinstance(secs, list):
        for s in secs:
            if isinstance(s, dict):
                chance = max(chance, int(s.get("chance", 0) or 0))
    if (move.get("category") == "Status" and chance == 0):
        st = move.get("status")
        if isinstance(st, str) and st.lower() in STATUS_CODE:
            chance = 100
        else:
            eff, src = _boost_source(move)
            if eff != 0:
                chance = 100
    return min(100, chance)


def encode_secondary_arg(move):
    """
    通用附加效果參數（M1 先編碼：bits 0..2 = status code，bits 4..6 = 能力索引，bit7 = 能力下降）。
    0 = 無。M3 若需要多重附加效果再擴充（保留 secondaries 原始資料於 showdown_dex.json）。
    變化技之 top-level status（M3c-1 effect_id 3）→ 狀態碼。"""
    arg = 0
    sec = move.get("secondary")
    secs = move.get("secondaries")
    candidates = []
    if isinstance(sec, dict):
        candidates.append(sec)
    if isinstance(secs, list):
        candidates.extend([s for s in secs if isinstance(s, dict)])
    for c in candidates:
        st = c.get("status")
        if st and st.lower() in STATUS_CODE:
            arg = STATUS_CODE[st.lower()]
            break
    if arg == 0:
        for c in candidates:
            if c.get("volatileStatus") == "flinch":
                arg = 7   # SECONDARY_FLINCH（addVolatile，無骰）
                break
    if arg == 0:
        for c in candidates:
            boosts = c.get("boosts")
            if isinstance(boosts, dict) and boosts:
                idx_down = encode_boost_n(boosts, 0) if len(boosts) == 1 else 0
                if idx_down:
                    arg = idx_down | 0x08  # bit3 = boost 標記（與狀態碼 bits0..2 區分）
                    break
    if arg == 0 and move.get("category") == "Status":
        st = move.get("status")
        if isinstance(st, str) and st.lower() in STATUS_CODE:
            arg = STATUS_CODE[st.lower()]
    if arg == 0 and move.get("category") == "Status":
        boosts = move.get("boosts")
        if isinstance(boosts, dict) and boosts:
            arg = encode_boost_n(boosts, 0)
    if arg == 0 and move.get("category") == "Status":
        # 守住家族 / side / field variant（effect_id 6/7/8 之 arg）
        name = move.get("name", "").lower().replace(" ", "")
        if name in PROTECT_VARIANTS:
            arg = PROTECT_VARIANTS[name]
        elif move.get("sideCondition") in SIDE_COND_VARIANTS:
            arg = SIDE_COND_VARIANTS[move.get("sideCondition")]
        elif move.get("pseudoWeather") in FIELD_COND_VARIANTS:
            arg = FIELD_COND_VARIANTS[move.get("pseudoWeather")]
        elif move.get("weather") and WEATHER_ID.get(move.get("weather").lower()) is not None:
            arg = WEATHER_ID[move.get("weather").lower()]   # effect_id 14（WeatherID）
        elif move.get("terrain") and TERRAIN_ID.get(move.get("terrain").lower()) is not None:
            arg = TERRAIN_ID[move.get("terrain").lower()]   # effect_id 15（TerrainID）
    if arg == 0 and move.get("category") == "Status":
        # foeSide hazard（effect_id 17 之 arg；M3d-2 批六三——spikes/stealthrock/
        # toxicspikes/stickyweb 各自 variant，勿落 0（= spikes））
        hz = move.get("sideCondition")
        if hz in HAZARD_VARIANTS:
            arg = HAZARD_VARIANTS[hz]
    if arg == 0 and move.get("category") == "Status":
        # heal（effect_id 13）：arg = num | den<<4
        heal = move.get("heal")
        if isinstance(heal, list) and len(heal) == 2 and 1 <= int(heal[0]) <= 7 and 1 <= int(heal[1]) <= 7:
            arg = (int(heal[0]) & 0x07) | ((int(heal[1]) & 0x07) << 4)
    return arg & 0xFF


def encode_crit_multihit(move):
    """bit3 = hasCrashDamage（Reckless 系），bits 0..2 = critRatio（預設 1），
    bits 4..7 = multihit 模式。"""
    crit = int(move.get("critRatio", 1) or 1) & 0x07
    multihit = move.get("multihit")
    mh_code = 0
    if isinstance(multihit, int):
        mh_code = 1 if multihit == 2 else (2 if multihit == 3 else (3 if multihit == 4 else (4 if multihit == 5 else (5 if multihit >= 6 else 0))))
    elif isinstance(multihit, list):
        mh_code = 6  # 範圍連擊 (2..5)
    crash = 8 if move.get("hasCrashDamage") else 0
    return (crit & 0x07) | crash | ((mh_code & 0x0F) << 4)


STATUS_MOVE_EFFECT_PROTECT   = 6
STATUS_MOVE_EFFECT_SIDE      = 7
STATUS_MOVE_EFFECT_FIELD     = 8
STATUS_MOVE_EFFECT_CONFUSION = 9
STATUS_MOVE_EFFECT_INSTRUCT  = 16   # M3d-2 批六二：instruct.onHit（佇列插入重複 action）
STATUS_MOVE_EFFECT_HELPING_HAND = 18   # M3e：Helping Hand（volatile helpinghand）
STATUS_MOVE_EFFECT_HAZARD    = 17   # M3d-2 批六三：foeSide hazard（addSideCondition；
                                    # arg bits0..2 = HAZARD_VARIANTS 種類）

PROTECT_VARIANTS = {"protect": 0, "spikyshield": 1, "banefulbunker": 2,
                    "burningbulwark": 3, "silktrap": 4, "kingsshield": 5}
SIDE_COND_VARIANTS = {"tailwind": 0, "reflect": 1, "lightscreen": 2,
                      "auroraveil": 3, "safeguard": 4, "mist": 5,
                      "wideguard": 6, "quickguard": 7}
FIELD_COND_VARIANTS = {"trickroom": 0}
# M3d-2 批六三：foeSide hazard（層數語意＝SideState.hazard_flags；
# stickyweb 無 mustpressure → getMoveTargets 之 foeSide 壓力例外適用）
HAZARD_VARIANTS = {"spikes": 0, "stealthrock": 1, "toxicspikes": 2, "stickyweb": 3}


def encode_boost_item(stat, delta):
    idx = STAT_INDEX.get(stat.lower(), 0)
    mag = abs(int(delta))
    down = 1 if delta < 0 else 0
    return (idx & 0x07) | ((mag & 0x07) << 4) | (down << 7)


def encode_boost_n(boosts, n):
    """boosts dict 之第 n 項（0-based）編碼；不足或非 dict → 0。
    順序 = Showdown boosts 物件插入序（runMoveEffects 之迭代序）。"""
    items = list(boosts.items()) if isinstance(boosts, dict) else []
    return encode_boost_item(items[n][0], items[n][1]) if len(items) > n else 0


def _boost_source(move):
    """effect_id 4/5 之 boosts 來源（5 = self.boosts、4 = top-level boosts）。"""
    self_boosts = (move.get("self") or {}).get("boosts")
    if isinstance(self_boosts, dict) and self_boosts and encode_boost_n(self_boosts, 0):
        return 5, self_boosts
    boosts = move.get("boosts")
    if isinstance(boosts, dict) and boosts and encode_boost_n(boosts, 0):
        return 4, boosts
    return 0, None


def encode_boost_arg_n(move, n):
    """MoveEntry.effect_arg2/arg3（schema 2）：
    傷害招式：self.boosts 第 n-2 項（arg2=第 1 項、arg3=第 2 項；M3c-5）；
    變化技：boosts 第 n-1 項（arg1=secondary_arg=第 1 項）。"""
    if move.get("category") != "Status":
        sb = (move.get("self") or {}).get("boosts")
        items = list(sb.items()) if isinstance(sb, dict) else []
        return encode_boost_item(items[n - 2][0], items[n - 2][1]) if len(items) >= n - 1 else 0
    eff, src = _boost_source(move)
    if eff == 0 or src is None:
        return 0
    return encode_boost_n(src, n - 1)


def encode_move_effect(move):
    """effect_id 編碼（M3b/M3c）：
    傷害招式：0 = 標準威力公式；1 = damage:'level'；2 = OHKO；
    100..65535 = 固定常數傷害（dragonrage=140、sonicboom=120）。
    damageCallback 系（superfang/ruination/endeavor/psywave）留 M3c 後續。

    變化技（category==Status）M3c-1：
      3 = trySetStatus(target)：arg bits0..2 = 狀態碼（STATUS_CODE）
      4 = boosts(target)：arg = encode_boost_arg
      5 = self.boosts：arg = encode_boost_arg
      6 = 守住家族：arg bits0..2 = variant（PROTECT_VARIANTS）
      7 = sideCondition：arg = variant（SIDE_COND_VARIANTS）
      8 = pseudoWeather：arg = variant（FIELD_COND_VARIANTS）
      9 = volatileStatus 'confusion'：arg 0
    多重效果招式（守住+接觸反制除外——接觸反制由 variant 涵蓋）不在 M3c-1
    案例範圍，不得編碼（C 端不得猜測未編碼效果）。
    M3d-2 批六二：16 = instruct.onHit（prioritizeAction 佇列插入——
    dist data/moves.js instruct.onHit；非 runMoveEffects 之表驅動效果，
    onHit 語意由 turn.c 特製分派）。"""
    if move.get("category") != "Status":
        # --- 傷害招式（M3b 語意不變） ---
        dmg = move.get("damage")
        if move.get("ohko"):
            return 2
        if dmg == "level":
            return 1
        if isinstance(dmg, int) and dmg > 0:
            return 100 + dmg
        if move.get("hasDamageCallback"):
            name = move.get("name", "").lower().replace(" ", "")
            # damageCallback 系（M3c-2 編碼；getDamage 直回值、無骰、無 randomizer）
            if name == "superfang":
                return 60   # clampIntRange(target.hp / 2, 1)
            if name == "ruination":
                return 61   # clampIntRange(floor(target.hp / 2), 1)
            if name == "endeavor":
                return 62   # target.hp - source.hp（onTryImmunity：source.hp < target.hp）
            return 0  # 其餘 damageCallback（psywave 等）M3c-3（案例不使用）
        return 0
    # --- 變化技（M3c-1/M3c-2）---
    name = move.get("name", "").lower().replace(" ", "")
    if name == "endure":
        return 10
    if name == "followme":
        return 11
    if name == "ragepowder":
        return 12
    heal = move.get("heal")
    if isinstance(heal, list) and len(heal) == 2 and 1 <= int(heal[0]) <= 7 and 1 <= int(heal[1]) <= 7:
        return 13   # arg = num | den<<4（recover/roost/moonlight = [1,2]）
    wx = move.get("weather")
    if isinstance(wx, str):
        wx_code = WEATHER_ID.get(wx.lower())
        if wx_code is not None:
            return 14   # arg = WeatherID（build_static_db WEATHER_ID 同步 ids.h）
    ter = move.get("terrain")
    if isinstance(ter, str):
        ter_code = TERRAIN_ID.get(ter.lower())
        if ter_code is not None:
            return 15   # arg = TerrainID
    if name == "helpinghand":
        return STATUS_MOVE_EFFECT_HELPING_HAND
    if move.get("volatileStatus") == "confusion":
        return STATUS_MOVE_EFFECT_CONFUSION
    if name in PROTECT_VARIANTS:
        return STATUS_MOVE_EFFECT_PROTECT
    sc = move.get("sideCondition")
    if sc in SIDE_COND_VARIANTS:
        return STATUS_MOVE_EFFECT_SIDE
    pw = move.get("pseudoWeather")
    if pw in FIELD_COND_VARIANTS:
        return STATUS_MOVE_EFFECT_FIELD
    st = move.get("status")
    if isinstance(st, str) and st.lower() in STATUS_CODE:
        return 3
    self_boosts = (move.get("self") or {}).get("boosts")
    eff, _ = _boost_source(move)
    if eff == 5:
        return 5
    if eff == 4:
        return 4
    if name == "instruct":
        return STATUS_MOVE_EFFECT_INSTRUCT
    hz = move.get("sideCondition")
    if hz in HAZARD_VARIANTS:
        return STATUS_MOVE_EFFECT_HAZARD   # arg = HAZARD_VARIANTS[hz]
    return 0


def encode_species_flags(s):
    f = 0
    tags = s.get("tags") or []
    if "Restricted Legendary" in tags:
        f |= SPECIES_FLAG_RESTRICTED_LEGENDARY
    if "Mythical" in tags:
        f |= SPECIES_FLAG_MYTHICAL
    if "Paradox" in tags:
        f |= SPECIES_FLAG_PARADOX
    if s.get("battleOnly"):
        f |= SPECIES_FLAG_BATTLE_ONLY
    # NFE（Showdown species.nfe）：champions natDexTier 對所有非 CAP 物種與
    # 「是否有進化」完全等價（LC/NFE ↔ nfe=true；adversarially verified）。
    tier = s.get("natDexTier_champions") or s.get("natDexTier_base") or ""
    if tier in ("LC", "NFE"):
        f |= SPECIES_FLAG_NFE
    return f


def encode_ability_flags(ab):
    flags = ab.get("flags") or {}
    f = 0
    if flags.get("breakable"):
        f |= ABILITY_FLAG_BREAKABLE
    if flags.get("cantsuppress"):
        f |= ABILITY_FLAG_CANTSUPPRESS
    if flags.get("noentrain"):
        f |= ABILITY_FLAG_NOENTRAIN
    if flags.get("notrace"):
        f |= ABILITY_FLAG_NOTRACE
    if flags.get("failskillswap"):
        f |= ABILITY_FLAG_FAILSKILLSWAP
    return f


def encode_secondary_meta(move):
    """MoveEntry.spare[0]：附加效果存在/flinch/sheer-force 條件旗標。"""
    meta = 0
    if move.get("breaksProtect"):
        meta |= MOVE_SPARE_BREAKSPROTECT
    if move.get("category") == "Status":
        return meta
    sec = move.get("secondary")
    secs = move.get("secondaries")
    has_any = False
    has_flinch = False
    for c in ([sec] if isinstance(sec, dict) else []) + (secs if isinstance(secs, list) else []):
        if not isinstance(c, dict):
            continue
        has_any = True
        if c.get("volatileStatus") == "flinch":
            has_flinch = True
    if has_any:
        meta |= MOVE_SPARE_HAS_SECONDARY
    if has_flinch:
        meta |= MOVE_SPARE_HAS_FLINCH
    mid = (move.get("id") or "").lower()
    if mid in SHEER_FORCE_BOOST_MOVES:
        meta |= MOVE_SPARE_SHEER_FORCE_BOOST
    if encode_secondary_self(move):
        meta |= MOVE_SPARE_SECONDARY_SELF
    return meta


def encode_secondary_self(move):
    """secondary.self.boosts → spare[1]（0=無；0xFF=五主能力全+1；其餘 boost_arg）。"""
    if move.get("category") == "Status":
        return 0
    sec = move.get("secondary")
    secs = move.get("secondaries")
    cands = ([sec] if isinstance(sec, dict) else []) + (secs if isinstance(secs, list) else [])
    for c in cands:
        if not isinstance(c, dict):
            continue
        sb = (c.get("self") or {}).get("boosts")
        if not isinstance(sb, dict) or not sb:
            continue
        keys = set(sb.keys())
        if keys == {"atk", "def", "spa", "spd", "spe"} and all(int(sb[k]) == 1 for k in keys):
            return 0xFF
        first = next(iter(sb.items()))
        return encode_boost_item(first[0], first[1])
    return 0


def encode_item_flags(it):
    f = 0
    if it.get("isBerry"):
        f |= ITEM_FLAG_BERRY
    if it.get("isChoice"):
        f |= ITEM_FLAG_CHOICE
    if it.get("isGem"):
        f |= ITEM_FLAG_GEM
    if it.get("megaStone"):
        f |= ITEM_FLAG_MEGA_STONE
    if it.get("isPokeball"):
        f |= ITEM_FLAG_POKEBALL
    return f


# ---------------------------------------------------------------------------
# 二進位打包
# ---------------------------------------------------------------------------

HDR_FMT = "<7I9I"            # StaticDBHeader = 64 B
SPECIES_FMT = "<6Hf12B"      # SpeciesEntry = 28 B
MOVE_FMT = "<HHHBBBBbBBBBBIIBBBB"  # MoveEntry = 28 B（M3c-4 schema 2：+effect_arg2/arg3；spare[2] 明確寫入）
ABILITY_FMT = "<HHII"        # AbilityEntry = 12 B
ITEM_FMT = "<HHHBBBBHII"     # ItemEntry = 20 B

assert struct.calcsize(HDR_FMT) == 64
assert struct.calcsize(SPECIES_FMT) == 28
assert struct.calcsize(MOVE_FMT) == 28
assert struct.calcsize(ABILITY_FMT) == 12
assert struct.calcsize(ITEM_FMT) == 20


# ---------------------------------------------------------------------------
# 事件遮罩（M2b-5）：hooks → EVT_* 位元遮罩（位元定義與 sim/include/ids.h 同步）
# ---------------------------------------------------------------------------

EVT_ON_BASE_POWER = 1 << 0
EVT_ON_MODIFY_ATK = 1 << 1
EVT_ON_MODIFY_DEF = 1 << 2
EVT_ON_MODIFY_SPA = 1 << 3
EVT_ON_MODIFY_SPD = 1 << 4
EVT_ON_MODIFY_SPE = 1 << 5
EVT_ON_MODIFY_PRIORITY = 1 << 6
EVT_ON_MODIFY_DAMAGE = 1 << 7
EVT_ON_TRY_HIT = 1 << 8
EVT_ON_HIT = 1 << 9
EVT_ON_AFTER_MOVE = 1 << 10
EVT_ON_SWITCH_IN = 1 << 11
EVT_ON_SWITCH_OUT = 1 << 12
EVT_ON_RESIDUAL = 1 << 13
EVT_ON_DAMAGING_HIT = 1 << 14
EVT_ON_ALLY_TRY_HIT = 1 << 15
EVT_ON_WEATHER_MODIFY_DAMAGE = 1 << 16
EVT_ON_MODIFY_STAB = 1 << 17

HOOK_EVT_MAP = {
    # 威力 / 場地型招式預套用（onModifyMove 多與 BP/屬性相關）
    "onBasePower": EVT_ON_BASE_POWER,
    "onAllyBasePower": EVT_ON_BASE_POWER,
    "onModifyMove": EVT_ON_BASE_POWER,
    "onModifyType": EVT_ON_BASE_POWER,
    # 能力值修正（含 Source/Any/Ally 前綴）
    "onModifyAtk": EVT_ON_MODIFY_ATK,
    "onSourceModifyAtk": EVT_ON_MODIFY_ATK,
    "onAnyModifyAtk": EVT_ON_MODIFY_ATK,
    "onAllyModifyAtk": EVT_ON_MODIFY_ATK,
    "onModifyDef": EVT_ON_MODIFY_DEF,
    "onSourceModifyDef": EVT_ON_MODIFY_DEF,
    "onAnyModifyDef": EVT_ON_MODIFY_DEF,
    "onAllyModifyDef": EVT_ON_MODIFY_DEF,
    "onModifySpA": EVT_ON_MODIFY_SPA,
    "onSourceModifySpA": EVT_ON_MODIFY_SPA,
    "onAnyModifySpA": EVT_ON_MODIFY_SPA,
    "onAllyModifySpA": EVT_ON_MODIFY_SPA,
    "onModifySpD": EVT_ON_MODIFY_SPD,
    "onSourceModifySpD": EVT_ON_MODIFY_SPD,
    "onAnyModifySpD": EVT_ON_MODIFY_SPD,
    "onAllyModifySpD": EVT_ON_MODIFY_SPD,
    "onModifySpe": EVT_ON_MODIFY_SPE,
    # 傷害修正
    "onModifyDamage": EVT_ON_MODIFY_DAMAGE,
    "onSourceModifyDamage": EVT_ON_MODIFY_DAMAGE,
    "onAnyModifyDamage": EVT_ON_MODIFY_DAMAGE,
    "onWeatherModifyDamage": EVT_ON_WEATHER_MODIFY_DAMAGE,
    "onModifySTAB": EVT_ON_MODIFY_STAB,
    # 命中管線（M3 使用；先回填遮罩）
    "onTryHit": EVT_ON_TRY_HIT,
    "onAllyTryHit": EVT_ON_ALLY_TRY_HIT,
    "onHit": EVT_ON_HIT,
    "onAfterMove": EVT_ON_AFTER_MOVE,
    "onAfterMoveSecondarySelf": EVT_ON_AFTER_MOVE,
    "onDamagingHit": EVT_ON_DAMAGING_HIT,
    "onSwitchIn": EVT_ON_SWITCH_IN,
    "onSwitchOut": EVT_ON_SWITCH_OUT,
    "onResidual": EVT_ON_RESIDUAL,
}


def encode_event_mask(entry):
    """hooks（name → priority）→ EVT_* 位元遮罩；未知 hook 名不計入（superset 需人工確認）。"""
    hooks = entry.get("hooks") or {}
    mask = 0
    for name in hooks:
        bit = HOOK_EVT_MAP.get(name)
        if bit:
            mask |= bit
    return mask


def pack_type_chart(dex):
    chart = dex["type_chart"]
    out = bytearray(TYPE_CHART_DIM * TYPE_CHART_DIM)
    for ddef in range(TYPE_CHART_DIM):
        for atk in range(TYPE_CHART_DIM):
            if ddef >= 18 or atk >= 18:
                val = 4  # 預設等倍（Stellar/Typeless 基礎倍率 1.0x，攻防分離由 M2 damage.c 處理）
            else:
                def_name = TYPE_ORDER[ddef]
                atk_name = TYPE_ORDER[atk]
                code = chart[def_name][atk_name]
                val = DAMAGE_TAKEN_TO_Q2[code]
            out[ddef * TYPE_CHART_DIM + atk] = val
    return bytes(out)


# ---------------------------------------------------------------------------
# RulesetMask
# ---------------------------------------------------------------------------

RULESET_STRUCT_FMT = "<256H4096Q256H64H128H4B"
# 256H=512B + 4096Q=32768B + 256H=512B + 64H=128B + 128H=256B + 4B = 34180B → pad 4B to 34184
RULESET_STRUCT_SIZE = 34184


def build_ruleset_mask(dex, species_by_id, moves_by_id, abilities_by_id, items_by_id):
    def pack(flags, restricted_limit, bring_count, all_legal):
        species_mask = [0] * (SPECIES_MAX // 16)
        forme_mask = [0] * SPECIES_MAX  # each uint64 (FORME_MAX/64 = 1)
        move_mask = [0] * (MOVE_MAX // 16)
        ability_mask = [0] * (ABILITY_MAX // 16)
        item_mask = [0] * (ITEM_MAX // 16)

        for species_id, entries in species_by_id.items():
            for forme_id, s in enumerate(entries):
                if all_legal or s.get("regmd_legal"):
                    species_mask[species_id >> 4] |= (1 << (species_id & 15))
                    if forme_id < FORME_MAX:
                        forme_mask[species_id] |= (1 << forme_id)

        for mid, mv in moves_by_id.items():
            if all_legal or not mv.get("isNonstandard"):
                move_mask[mid >> 4] |= (1 << (mid & 15))
        for aid, ab in abilities_by_id.items():
            if all_legal or not ab.get("isNonstandard"):
                ability_mask[aid >> 4] |= (1 << (aid & 15))
        for iid, it in items_by_id.items():
            if all_legal or not it.get("isNonstandard"):
                item_mask[iid >> 4] |= (1 << (iid & 15))

        raw = struct.pack(
            "<256H4096Q256H64H128H4B",
            *species_mask, *forme_mask, *move_mask, *ability_mask, *item_mask,
            flags, restricted_limit, bring_count, 0,
        )
        assert len(raw) == 34180, len(raw)
        raw += b"\x00" * (RULESET_STRUCT_SIZE - len(raw))
        assert len(raw) == RULESET_STRUCT_SIZE
        return raw

    reg_md = pack(REG_MD_FLAGS, REG_MD_RESTRICTED_LIMIT, REG_MD_BRING_COUNT, all_legal=False)
    all_dex = pack(ALL_DEX_FLAGS, ALL_DEX_RESTRICTED_LIMIT, REG_MD_BRING_COUNT, all_legal=True)
    return reg_md, all_dex


# ---------------------------------------------------------------------------
# CSV 匯出（人類可讀審計表）
# ---------------------------------------------------------------------------

def write_csv(path, header, rows):
    with open(path, "w", encoding="utf-8", newline="") as f:
        w = csv.writer(f)
        w.writerow(header)
        w.writerows(rows)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--rebuild-lock", action="store_true", help="⚠ 重建 registry_lock.json（破壞跨賽季穩定性，僅開發期）")
    args = ap.parse_args()

    if not os.path.exists(RAW_DEX):
        print("[FATAL] 找不到 data/raw/showdown_dex.json，請先執行 node data/scripts/extract_showdown_dex.mjs", file=sys.stderr)
        sys.exit(2)

    with open(RAW_DEX, "r", encoding="utf-8") as f:
        dex = json.load(f)

    os.makedirs(STATIC_DIR, exist_ok=True)

    # --- 1. registry_lock.json ---
    lock = None if args.rebuild_lock else load_lock()
    if lock is None:
        lock = build_lock_fresh(dex)
        print("[lock] 初次建立 registry_lock.json")
    else:
        update_lock_species(lock, dex)
        update_lock(lock, dex["moves"], "moves", MOVE_MAX)
        update_lock(lock, dex["abilities"], "abilities", ABILITY_MAX)
        update_lock(lock, dex["items"], "items", ITEM_MAX)
        print("[lock] 已載入既有 registry_lock.json（Append-Only 更新）")
    with open(LOCK_PATH, "w", encoding="utf-8") as f:
        json.dump(lock, f, ensure_ascii=False, indent=1, sort_keys=True)
        f.write("\n")

    # --- 2. 以 lock 指派 ID ---
    moves_by_id = {lock["moves"][m["id"]]: m for m in dex["moves"] if m["id"] in lock["moves"]}
    # champions mod scripts.init()：pp > 20 一律改 20（引擎資料層行為；M3b-1 補）
    for _m in moves_by_id.values():
        if isinstance(_m.get("pp"), int) and _m["pp"] > 20:
            _m["pp"] = 20
    abilities_by_id = {lock["abilities"][a["id"]]: a for a in dex["abilities"] if a["id"] in lock["abilities"]}
    items_by_id = {lock["items"][i["id"]]: i for i in dex["items"] if i["id"] in lock["items"]}

    # 特性名稱 → ability_id（SpeciesEntry.abilities 以名稱儲存）
    abilities_by_name = {}
    for aid, ab in abilities_by_id.items():
        abilities_by_name[ab["name"]] = aid

    # 物種：以 lock 順序決定 forme_id
    species_by_id = {}
    species_by_name = {}
    name_to_speciesid = {s["speciesid"]: s for s in dex["species"]}
    for num_str, forme_speciesids in lock["species_formes"].items():
        num = int(num_str)
        entries = []
        for forme_id, sid in enumerate(forme_speciesids):
            s = name_to_speciesid.get(sid)
            if s is None:
                # lock 保留但資料暫缺 → 佔位
                entries.append({
                    "speciesid": sid, "num": num, "name": sid, "types": [],
                    "baseStats": [0] * 6, "abilities": [None, None, None],
                    "weightkg": 0.0, "genderRatio": 255, "tags": [], "regmd_legal": False,
                })
                continue
            s = dict(s)
            s["species_id"] = num
            s["forme_id"] = forme_id
            # abilities 以名稱→ID 轉換
            ab_names = s.get("abilities") or [None, None, None]
            s["abilities"] = [ab_names[0], ab_names[1], ab_names[2]]
            entries.append(s)
        species_by_id[num] = entries
        for forme_id, s in enumerate(entries):
            species_by_name[s["name"]] = {"species_id": num, "forme_id": forme_id}

    # mega_item_id：由道具 megaStone 反推
    for iid, it in items_by_id.items():
        ms = it.get("megaStone")
        if isinstance(ms, dict):
            for holder, target_name in ms.items():
                tgt = species_by_name.get(target_name)
                if tgt:
                    sid = tgt["species_id"]
                    fid = tgt["forme_id"]
                    if sid in species_by_id and fid < len(species_by_id[sid]):
                        species_by_id[sid][fid]["_mega_item_id"] = iid

    # 將 abilities 名稱轉為 ID 供打包
    for num, entries in species_by_id.items():
        for s in entries:
            names = s.get("abilities") or [None, None, None]
            s["abilities"] = [abilities_by_name.get(n, 0) if n else 0 for n in names]

    blob, stats = _pack_bin(
        dex, species_by_id, moves_by_id, abilities_by_id, items_by_id, species_by_name
    )

    db_path = os.path.join(STATIC_DIR, "staticdb.bin")
    with open(db_path, "wb") as f:
        f.write(blob)

    reg_md, all_dex = build_ruleset_mask(dex, species_by_id, moves_by_id, abilities_by_id, items_by_id)
    with open(os.path.join(STATIC_DIR, "ruleset_reg_md.bin"), "wb") as f:
        f.write(reg_md)
    with open(os.path.join(STATIC_DIR, "ruleset_all_dex.bin"), "wb") as f:
        f.write(all_dex)

    # --- ruleset_reg_md.json：人類可讀之賽季規則摘要（與 .bin 同源同步） ---
    def _legal_count(mapping):
        return sum(1 for m in mapping.values() if not m.get("isNonstandard"))
    reg_md_meta = {
        "format": "Gen 9 Champions VGC 2026 Reg M-D",
        "upstream_commit": dex.get("meta", {}).get("upstream_commit", "unknown"),
        "built_by": "data/scripts/build_static_db.py",
        "bin": "ruleset_reg_md.bin",
        "bin_size": len(reg_md),
        "bin_sha256": hashlib.sha256(reg_md).hexdigest(),
        "ruleset_flags": REG_MD_FLAGS,
        "allow_tera": True,
        "allow_mega": True,
        "open_team_sheets": True,
        "species_clause": True,
        "item_clause": True,
        "restricted_limit": REG_MD_RESTRICTED_LIMIT,
        "bring_count": REG_MD_BRING_COUNT,
        "legal_counts": {
            "dex_entries": sum(1 for entries in species_by_id.values() for s in entries if s.get("regmd_legal")),
            "species": sum(1 for entries in species_by_id.values() if any(s.get("regmd_legal") for s in entries)),
            "moves": _legal_count(moves_by_id),
            "abilities": _legal_count(abilities_by_id),
            "items": _legal_count(items_by_id),
        },
    }
    with open(os.path.join(STATIC_DIR, "ruleset_reg_md.json"), "w", encoding="utf-8") as f:
        json.dump(reg_md_meta, f, ensure_ascii=False, indent=1)
        f.write("\n")

    # --- CSV ---
    write_csv(
        os.path.join(STATIC_DIR, "species.csv"),
        ["species_id", "forme_id", "speciesid", "name", "types", "base_stats", "weight_kg",
         "gender_ratio", "abilities", "regmd_legal", "regmd_tier"],
        [[s.get("species_id", ""), s.get("forme_id", ""), s.get("speciesid", ""), s.get("name", ""),
          "/".join(s.get("types") or []), "/".join(str(x) for x in (s.get("baseStats") or [])),
          s.get("weightkg", ""), s.get("genderRatio", ""), "/".join(str(a) for a in (s.get("abilities") or [])),
          s.get("regmd_legal", False), s.get("regmd_effective_tier", "")] for entries in species_by_id.values() for s in entries],
    )
    write_csv(
        os.path.join(STATIC_DIR, "moves.csv"),
        ["move_id", "moveid", "name", "type", "category", "base_power", "accuracy", "pp", "priority", "target", "regmd_legal"],
        [[mid, m.get("id", ""), m.get("name", ""), m.get("type", ""), m.get("category", ""),
          m.get("basePower", ""), m.get("accuracy", ""), m.get("pp", ""), m.get("priority", ""),
          m.get("target", ""), not m.get("isNonstandard")]
         for mid, m in sorted(moves_by_id.items())],
    )
    write_csv(
        os.path.join(STATIC_DIR, "abilities.csv"),
        ["ability_id", "abilityid", "name", "regmd_legal"],
        [[aid, a.get("id", ""), a.get("name", ""), not a.get("isNonstandard")]
         for aid, a in sorted(abilities_by_id.items())],
    )
    write_csv(
        os.path.join(STATIC_DIR, "items.csv"),
        ["item_id", "itemid", "name", "megaStone", "regmd_legal"],
        [[iid, it.get("id", ""), it.get("name", ""), json.dumps(it.get("megaStone") or {}, ensure_ascii=False),
          not it.get("isNonstandard")]
         for iid, it in sorted(items_by_id.items())],
    )

    # --- manifest.json ---
    h = hashlib.sha256(blob).hexdigest()
    manifest = {
        "schema_version": SCHEMA_VERSION,
        "built_by": "data/scripts/build_static_db.py",
        "upstream_commit": dex.get("meta", {}).get("upstream_commit", "unknown"),
        "vgc_mod": dex.get("meta", {}).get("vgc_mod", "champions"),
        "staticdb_sha256": h,
        "staticdb_bytes": len(blob),
        "stats": stats,
        "file_sha256": {
            "staticdb.bin": h,
            "ruleset_reg_md.bin": hashlib.sha256(reg_md).hexdigest(),
            "ruleset_all_dex.bin": hashlib.sha256(all_dex).hexdigest(),
            "registry_lock.json": hashlib.sha256(open(LOCK_PATH, "rb").read()).hexdigest(),
        },
    }
    with open(os.path.join(STATIC_DIR, "manifest.json"), "w", encoding="utf-8") as f:
        json.dump(manifest, f, ensure_ascii=False, indent=1)
        f.write("\n")

    print("=== build_static_db 完成 ===")
    print(f"  staticdb.bin       : {len(blob)} bytes  sha256={h[:16]}…")
    print(f"  dex_entries        : {stats['num_dex_entries']}")
    print(f"  moves / abilities  : {stats['num_moves']} / {stats['num_abilities']}")
    print(f"  items              : {stats['num_items']}  (num_species={stats['num_species']})")
    print(f"  payload_crc32      : 0x{stats['payload_crc32']:08X}")
    print(f"  ruleset_reg_md.bin : {len(reg_md)} bytes")
    print(f"  ruleset_all_dex.bin: {len(all_dex)} bytes")


def _pack_bin(dex, species_by_id, moves_by_id, abilities_by_id, items_by_id, species_by_name):
    forme_offset = [0xFFFF] * SPECIES_MAX
    forme_count = [0] * SPECIES_MAX
    dex_entries = []
    for species_id in sorted(species_by_id.keys()):
        entries = species_by_id[species_id]
        start = len(dex_entries)
        forme_offset[species_id] = start
        forme_count[species_id] = len(entries)
        for forme_id, s in enumerate(entries):
            dex_entries.append((start + forme_id, species_id, forme_id, s))

    if len(dex_entries) > DEX_ENTRY_MAX:
        raise SystemExit(f"[FATAL] dex_entries 數 {len(dex_entries)} 超出 DEX_ENTRY_MAX={DEX_ENTRY_MAX}")

    dex_payload = bytearray()
    for dex_entry_id, species_id, forme_id, s in dex_entries:
        abilities = s.get("abilities") or [0, 0, 0]
        ab_ids = [int(a) if isinstance(a, int) else 0 for a in abilities]
        while len(ab_ids) < 3:
            ab_ids.append(0)
        mega_item_id = int(s.get("_mega_item_id", 0) or 0)
        bs = s.get("baseStats") or s.get("base_stats") or [0, 0, 0, 0, 0, 0]
        t = list(s.get("types") or [])
        t0 = map_type(t[0]) if len(t) > 0 else TYPE_NONE
        t1 = map_type(t[1]) if len(t) > 1 else TYPE_NONE
        weight = float(s.get("weightkg") if s.get("weightkg") is not None else 0.0)
        gender = int(s.get("genderRatio") if s.get("genderRatio") is not None else 127) & 0xFF
        hp_fixed = int(s.get("maxHP") or 0) & 0xFF   # Shedinja maxHP=1（M3c-5；0=無覆寫）
        flags = encode_species_flags(s)
        dex_payload += struct.pack(
            SPECIES_FMT,
            dex_entry_id, species_id, ab_ids[0], ab_ids[1], ab_ids[2], mega_item_id,
            weight, forme_id, t0, t1,
            int(bs[0]) & 0xFF, int(bs[1]) & 0xFF, int(bs[2]) & 0xFF,
            int(bs[3]) & 0xFF, int(bs[4]) & 0xFF, int(bs[5]) & 0xFF,
            gender, flags, hp_fixed,
        )

    num_moves = (max(moves_by_id.keys()) + 1) if moves_by_id else 1
    num_moves = max(num_moves, 1)
    move_payload = bytearray()
    for mid in range(num_moves):
        mv = moves_by_id.get(mid)
        if mv is None:
            move_payload += struct.pack(MOVE_FMT, 0, 0, 0, TYPE_NONE, CATEGORY_STATUS, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0)
            continue
        mtype = map_type(mv.get("type"))
        cat = CATEGORY_MAP.get(mv.get("category", "Status"), CATEGORY_STATUS)
        bp = mv.get("basePower") if isinstance(mv.get("basePower"), int) else 0
        acc = int(mv.get("accuracy") or 0) & 0xFF
        pp = int(mv.get("pp") or 0) & 0xFF
        prio = int(mv.get("priority") or 0)
        tgt = TARGET_ID.get(mv.get("target", "scripted"), len(MOVE_TARGETS) - 1)
        move_payload += struct.pack(
            MOVE_FMT, mid, bp & 0xFFFF, encode_move_effect(mv), mtype, cat, acc, pp, prio, tgt & 0xFF,
            encode_secondary_chance(mv), encode_secondary_arg(mv),
            encode_recoil_drain(mv), encode_crit_multihit(mv),
            encode_move_flags_full(mv), encode_event_mask(mv),
            encode_boost_arg_n(mv, 2), encode_boost_arg_n(mv, 3),
            encode_secondary_meta(mv), encode_secondary_self(mv),
        )

    num_abilities = (max(abilities_by_id.keys()) + 1) if abilities_by_id else 1
    ab_payload = bytearray()
    for aid in range(num_abilities):
        ab = abilities_by_id.get(aid)
        if ab is None:
            ab_payload += struct.pack(ABILITY_FMT, 0, 0, 0, 0)
            continue
        ab_payload += struct.pack(ABILITY_FMT, aid, 0, encode_ability_flags(ab), encode_event_mask(ab))

    num_items = (max(items_by_id.keys()) + 1) if items_by_id else 1
    item_payload = bytearray()
    for iid in range(num_items):
        it = items_by_id.get(iid)
        if it is None:
            item_payload += struct.pack(ITEM_FMT, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0)
            continue
        mega_species_id = 0
        mega_forme_id = 0
        ms = it.get("megaStone")
        if isinstance(ms, dict) and ms:
            target_name = next(iter(ms.values()))
            tgt = species_by_name.get(target_name)
            if tgt:
                mega_species_id = tgt["species_id"]
                mega_forme_id = tgt["forme_id"]
        ng = it.get("naturalGift") or {}
        ng_type = map_type(ng.get("type")) if isinstance(ng, dict) and ng.get("type") else TYPE_NONE
        ng_power = int(ng.get("basePower") or 0) if isinstance(ng, dict) else 0
        fling = int(it.get("flingPower") or 0) & 0xFF
        item_payload += struct.pack(
            ITEM_FMT, iid, 0, mega_species_id, mega_forme_id, fling, ng_power & 0xFF, ng_type & 0xFF,
            0, encode_item_flags(it), encode_event_mask(it),
        )

    type_chart = pack_type_chart(dex)
    payload = b"".join([
        struct.pack("<%dH" % SPECIES_MAX, *forme_offset),
        bytes(forme_count),
        bytes(dex_payload),
        bytes(move_payload),
        bytes(ab_payload),
        bytes(item_payload),
        type_chart,
    ])
    crc = zlib.crc32(payload) & 0xFFFFFFFF
    header = struct.pack(
        HDR_FMT, MAGIC_PKSD, SCHEMA_VERSION,
        len(dex_entries), num_moves, num_abilities, num_items, crc,
        0, 0, 0, 0, 0, 0, 0, 0, 0,
    )
    stats = {
        "num_dex_entries": len(dex_entries),
        "num_moves": num_moves,
        "num_abilities": num_abilities,
        "num_items": num_items,
        "payload_crc32": crc,
        "num_species": len(species_by_id),
    }
    return header + payload, stats


if __name__ == "__main__":
    main()
