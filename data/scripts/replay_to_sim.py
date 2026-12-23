#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""replay_to_sim.py — Replay → C 模擬器軌跡重建（Phase 2 BC 資料管線第三步）

把 parse_replay.py 的結構化紀錄（目前僅 OTS 有完整 showteam 配置）餵入
C 模擬器（bindings.Sim）逐回合重播，供後續以 sim.encode 產出訓練集。

已知近似（必須在資料集 metadata 記錄，不可當精確還原）：
  1. **Champions 能力點數未公開**：OTS showteam 的 evs/ivs 為 null（
     Showdown battle.ts 刻意剝除）；本模組預設以全 0 點（assume_evs）重建
     MonConfig——實算能力值/傷害與真實對局不同。
  2. **PRNG seed 未公開**：replay log 不含 seed；以 replay_id 之 crc32
     決定性衍生 seed（同 replay 同軌跡，但與實機亂數不同）。
  3. **CTS（無 showteam）**：無法還原道具/特性/招式配置，直接略過
     （status="no_showteam"）。
  4. 模擬器未支援之機制（例：換人同時 Mega、Instruct 同回合二次行動）
     或軌跡分歧（active slot 物種/招式不符、-3、替換不同步）→ 停止該場
     並記錄 reason；已成功重播之回合數計入 turns_simulated。
  5. **HP 百分比交叉驗證（hp_tolerance，預設 0 嚴格）**：每回合 step 後
     比對模擬 active 的 floor(100*hp/max_hp) 與 replay log 最後回報的
     `-damage/-heal/-sethp/faint` 百分比（Champions getHealth 語意），
     不一致即停（reason="turn N: hp mismatch ..."）。這可攔截 EV 未知
     或引擎機制缺口造成的靜默漂移，避免污染後續回合的訓練狀態；需要
     寬鬆比較時用 --hp-tolerance N。
  6. **resync=True（BC 資料集重建模式；近似軌跡）**：EV 全 0 與未知 PRNG
     令模擬 HP 必然漂移，resync 以 log HP 百分比逐回合對齊 active hp，
     並依 log 驅動擊倒旗標（MON_PERM_FAINTED）與替換：
       - log 0% 而模擬活 → 強制擊倒後 replace_apply/commit；
       - log >0% 而模擬已擊倒 → 還原 hp、清 FAINTED，並補跑被跳過的
         endTurn（turn++、存活 active 的 active_turns++）；
       - 無 log 替換的擊倒槽：該側已無板凳（VGC 只帶 4 隻，以 brought/
         log_fainted 追蹤）→ active_slots 設 -1（Showdown 單隻在場留空）；
       - 樞紐換人（parse_replay 標記 pivot：Flip Turn/U-turn/Parting Shot
         等，原 active 未死）→ 近似直接換 active（不經引擎 switchIn）；
       - 重播最後一回合的擊倒不換人視為正常終局。
  7. **on_turn 回調**：每回合 step 前快照 state_before/choice，step 後呼叫
     `on_turn(report)`；report 含 turn、state_before（BattleState 副本）、
     choice（JointChoice 副本）、actions（每槽 kind/move_slot/target_side/
     target_slot/mega/tera/switch_team_idx 純量）、rc——供 BC 資料集
     builder 逐回合以 sim.encode 取觀測與動作標籤。

輸出（simulate_replay 回傳 report dict）：
  replay_id, status ("ok" / "stopped" / "no_showteam"),
  reason, turns_simulated, turns_total, winner_sim, winner_log,
  outcome_match (True/False/None), warnings,
  state（可選 keep_state=True 回傳最終 BattleState 供 encode 測試）

其他實作細節：
  - showteam 物種以 species_id 回查 team index（Mega 形態 species_id 不變）。
  - 招式目標：normal/any/adjacentFoe/randomNormal/adjacentAlly/
    adjacentAllyOrSelf 顯式帶 target_side/slot；其餘由 C 引擎自解。
  - C 引擎無 PHASE_FORCE_SWITCH：擊倒待替換 = 場上 active 帶
    MON_PERM_FAINTED（bit 63）且 turn 凍結，呼叫 replace_apply/commit。

CLI（統計）：
  python data/scripts/replay_to_sim.py data/raw/replays/*.gz
  python data/scripts/replay_to_sim.py data/raw/replays/*.gz --hp-tolerance 5
  python data/scripts/replay_to_sim.py data/raw/replays/*.gz --dump-id <id>
"""
from __future__ import annotations

import argparse
import csv
import ctypes
import gzip
import io
import json
import os
import re
import sys
import zlib
from typing import Optional

HERE = os.path.dirname(os.path.abspath(__file__))
REPO_ROOT = os.path.abspath(os.path.join(HERE, os.pardir, os.pardir))
if HERE not in sys.path:
    sys.path.insert(0, HERE)
if REPO_ROOT not in sys.path:
    sys.path.insert(0, REPO_ROOT)

import parse_replay as pr  # noqa: E402
from bindings import Sim, JointChoice, MonConfig, TEAM_SIZE  # noqa: E402
from bindings.sim import (JOINT_MOVE, JOINT_NONE, JOINT_SWITCH,  # noqa: E402
                          BattleState, VolatileCounters)

# MonState.volatile_flags bit 63（ids.h MON_PERM_FAINTED）；換手/回合遮罩
MON_PERM_FAINTED = 1 << 63
VOL_MASK_TURN = 0x0000000000FFFFFF
VOL_MASK_SWITCH = 0x00FFFFFFFF000000
VOL_MASK_PERSIST = 0xFF00000000000000

TYPE_NAMES = [
    "Normal", "Fire", "Water", "Electric", "Grass", "Ice", "Fighting",
    "Poison", "Ground", "Flying", "Psychic", "Bug", "Rock", "Ghost",
    "Dragon", "Dark", "Steel", "Fairy", "Stellar",
]
TYPE_IDS = {pr.to_id(n): i for i, n in enumerate(TYPE_NAMES)}

# 需要顯式目標 loc 的招式 target 類別（C turn.c 其餘類別自解目標：
# self/allySide/all/allyTeam/allAdjacentFoes/allAdjacent/foeSide）。缺此表
# 會令 adjacentAlly（Helping Hand）等誤指自身。
EXPLICIT_TARGET_CLASSES = {
    "normal", "any", "adjacentfoe", "randomnormal",
    "adjacentally", "adjacentallyorself",
}


class StaticTables:
    """data/static CSV + showdown_dex natures → name/id 查表（唯讀）。"""

    def __init__(self, static_dir: Optional[str] = None,
                 dex_path: Optional[str] = None):
        static_dir = static_dir or os.path.join(REPO_ROOT, "data", "static")
        dex_path = dex_path or os.path.join(REPO_ROOT, "data", "raw",
                                            "showdown_dex.json")
        self.species = {}
        self.species_info = {}
        with io.open(os.path.join(static_dir, "species.csv"), encoding="utf-8",
                     newline="") as fp:
            for row in csv.DictReader(fp):
                key = (int(row["species_id"]), int(row["forme_id"]))
                for k in (pr.to_id(row["name"]), pr.to_id(row["speciesid"])):
                    if k:
                        self.species.setdefault(k, key)
                # 供 pipeline 端還原 Transform 用（Pivot 換人近似不經 C
                # switchIn）：types 與 base_stats 與 staticdb 同源。
                tps = [TYPE_IDS[pr.to_id(t)] for t in
                       (row.get("types") or "").split("/") if t]
                try:
                    bs = [int(x) for x in (row.get("base_stats") or "").split("/")]
                except ValueError:
                    bs = []
                if len(bs) == 6:
                    self.species_info[key] = (tps, bs)
        self.moves = {}
        self.move_target = {}
        self.move_name = {}
        with io.open(os.path.join(static_dir, "moves.csv"), encoding="utf-8",
                     newline="") as fp:
            for row in csv.DictReader(fp):
                mid = int(row["move_id"])
                for k in (pr.to_id(row["name"]), pr.to_id(row["moveid"])):
                    if k:
                        self.moves.setdefault(k, mid)
                self.move_target[mid] = pr.to_id(row["target"])
                self.move_name[mid] = row["name"]
        self.abilities = {}
        with io.open(os.path.join(static_dir, "abilities.csv"),
                     encoding="utf-8", newline="") as fp:
            for row in csv.DictReader(fp):
                aid = int(row["ability_id"])
                for k in (pr.to_id(row["name"]), pr.to_id(row["abilityid"])):
                    if k:
                        self.abilities.setdefault(k, aid)
        self.items = {}
        with io.open(os.path.join(static_dir, "items.csv"), encoding="utf-8",
                     newline="") as fp:
            for row in csv.DictReader(fp):
                iid = int(row["item_id"])
                for k in (pr.to_id(row["name"]), pr.to_id(row["itemid"])):
                    if k:
                        self.items.setdefault(k, iid)
        self.natures = {}
        with io.open(dex_path, encoding="utf-8") as fp:
            dex = json.load(fp)
        # Mega 形態名（Mega 進化後特性與基礎形態不同，CTS 重建隊伍只取
        # 基礎形態特性；Mega 特性揭露僅用於 revealed_moves 遮罩）
        self.mega_species = {
            pr.to_id(sp.get("name", ""))
            for sp in dex.get("species", [])
            if sp.get("isMega") and sp.get("name")
        }
        self.nature_mods = {}
        _stat_idx = {"atk": 1, "def": 2, "spa": 3, "spd": 4, "spe": 5}
        for idx, nat in enumerate(dex.get("natures", [])):
            for k in (pr.to_id(nat.get("id", "")), pr.to_id(nat.get("name", ""))):
                if k:
                    self.natures.setdefault(k, idx)
            self.nature_mods[idx] = (
                _stat_idx.get(pr.to_id(nat.get("plus") or ""), -1),
                _stat_idx.get(pr.to_id(nat.get("minus") or ""), -1),
            )
        self.neutral_nature = self.natures.get("serious", 0)

    def species_lookup(self, name: str):
        key = self.species.get(pr.to_id(name))
        if key is None and name and "-" in name:
            # 外觀差異形態（Alcremie-Rainbow-Swirl、Vivillon-Icy Snow 等）
            # 不在 staticdb 獨立條目，外觀不影響對戰數值 → 回退基礎物種。
            key = self.species.get(pr.to_id(name.split("-", 1)[0]))
        if key is None:
            raise KeyError(f"species 查無：{name!r}")
        return key

    def move_id(self, name: str) -> int:
        mid = self.moves.get(pr.to_id(name))
        if mid is None:
            raise KeyError(f"move 查無：{name!r}")
        return mid

    def ability_id(self, name: str) -> int:
        if not name:
            return 0
        aid = self.abilities.get(pr.to_id(name))
        if aid is None:
            raise KeyError(f"ability 查無：{name!r}")
        return aid

    def item_id(self, name: str) -> int:
        if not name:
            return 0
        iid = self.items.get(pr.to_id(name))
        if iid is None:
            raise KeyError(f"item 查無：{name!r}")
        return iid

    def nature_id(self, name: str) -> int:
        if not name:
            # CTS 無 showteam／未公開性格：以中性性格近似（Serious）。
            return self.neutral_nature
        nid = self.natures.get(pr.to_id(name))
        if nid is None:
            raise KeyError(f"nature 查無：{name!r}")
        return nid

    def type_id(self, name: str) -> int:
        tid = TYPE_IDS.get(pr.to_id(name or "Normal"))
        if tid is None:
            raise KeyError(f"type 查無：{name!r}")
        return tid


def infer_stat_points(species_id: int, forme_id: int, nature_id: int,
                      tables: "StaticTables") -> list:
    """由 species/nature 推估 Champions Stat Points（0..32/項、總 66）。

    OTS showteam 隱藏 Stat Points；使用與 client 相同的標準啟發式：
    速度 base>=70 且具攻擊力 → 32 主攻+32 速+2 HP；否則 32 HP+32 主攻+
    2 較高防禦。C statcalc 直接以 MonConfig.evs 作 Stat Points 加法。
    """
    key = (int(species_id), int(forme_id))
    _types, bs = tables.species_info.get(key, ((), (50,) * 6))
    if len(bs) < 6:
        bs = (50,) * 6
    plus, minus = tables.nature_mods.get(int(nature_id), (-1, -1))

    def _nat(i):
        return 1.1 if i == plus else (0.9 if i == minus else 1.0)

    off = 1 if bs[1] * _nat(1) >= bs[3] * _nat(3) else 3
    evs = [0, 0, 0, 0, 0, 0]
    if bs[5] >= 70 and max(bs[1], bs[3]) >= 80:
        evs[off] = 32
        evs[5] = 32
        evs[0] = 2
    else:
        evs[0] = 32
        evs[off] = 32
        evs[2 if bs[2] >= bs[4] else 4] = 2
    return evs


def mon_config_from_set(s: dict, tables: StaticTables,
                        assume_evs=(0, 0, 0, 0, 0, 0),
                        infer_stat_points_flag: bool = False) -> MonConfig:
    cfg = MonConfig()
    species_id, forme_id = tables.species_lookup(s["species"])
    cfg.species_id = species_id
    cfg.forme_id = forme_id
    cfg.item_id = tables.item_id(s.get("item") or "")
    cfg.ability_id = tables.ability_id(s.get("ability") or "")
    for i, mv in enumerate((s.get("moves") or [])[:4]):
        cfg.moves[i] = tables.move_id(mv)
    cfg.level = int(s.get("level") or 50)
    cfg.nature_id = tables.nature_id(s.get("nature") or "")
    evs = s.get("evs")
    if evs is None:
        if infer_stat_points_flag:
            evs = infer_stat_points(cfg.species_id, cfg.forme_id,
                                    cfg.nature_id, tables)
        else:
            evs = assume_evs
    for i in range(6):
        cfg.evs[i] = int(evs[i]) if i < len(evs) else 0
    ivs = s.get("ivs")
    if ivs is None:
        ivs = [31] * 6
    for i in range(6):
        cfg.ivs[i] = int(ivs[i]) if i < len(ivs) else 31
    tera = s.get("tera_type")
    cfg.tera_type = tables.type_id(tera) if tera else 0
    cfg.happiness = int(s.get("happiness") if s.get("happiness")
                        is not None else 255)
    g = s.get("gender")
    cfg.gender = 1 if g == "M" else (2 if g == "F" else 0)
    return cfg


def _canonicalize_moves(sets: list, tables: StaticTables) -> None:
    """把每個 set 的招式槽按 move_id 升冪排序（就地）。

    OTS showteam 的招式順序是玩家自訂/隨機，CTS 過去用首次使用順序，兩者
    槽位分布完全不同（OTS 0..3 均勻、CTS 偏 slot0），模型會學到 slot 偏誤並
    在 OTS 崩潰。改用共同的 move_id 排序，讓 slot 語意跨模式一致；招式本身
    仍以 ID embedding 表示，build_choice 用招式 ID 對映槽位。
    """
    for s in sets:
        mvs = s.get("moves") or []
        if len(mvs) > 1:
            s["moves"] = sorted(mvs, key=lambda m: tables.move_id(m))


def team_from_sets(sets: list, tables: StaticTables,
                   assume_evs=(0, 0, 0, 0, 0, 0),
                   infer_stat_points_flag: bool = False) -> list:
    """showteam sets（最多 6）→ [MonConfig]*6；缺位/空槽補 species_id=0。"""
    out = []
    for s in sets[:TEAM_SIZE]:
        if not s.get("species"):
            out.append(MonConfig())
            continue
        out.append(mon_config_from_set(
            s, tables, assume_evs,
            infer_stat_points_flag=infer_stat_points_flag))
    while len(out) < TEAM_SIZE:
        out.append(MonConfig())
    return out


# revealed_moves 位元（sim/include/encode.h）：bits0..3 招式槽、bit4 道具、
# bit5 特性、bit6 太晶。C 引擎尚未事件驅動寫入，BC 管線逐回合自設。
REVEAL_MOVE_BITS = (0x01, 0x02, 0x04, 0x08)
REVEAL_ITEM_BIT = 0x10
REVEAL_ABILITY_BIT = 0x20
REVEAL_TERA_BIT = 0x40


_CTS_PRIOR_CACHE = None


def _load_cts_prior():
    """Build species -> meta-team member candidates for CTS prior completion."""
    global _CTS_PRIOR_CACHE
    if _CTS_PRIOR_CACHE is not None:
        return _CTS_PRIOR_CACHE
    static = os.path.join(REPO_ROOT, "data", "static")
    sp_rev = {}
    with io.open(os.path.join(static, "species.csv"), encoding="utf-8",
                 newline="") as fp:
        for row in csv.DictReader(fp):
            sp_rev[int(row["species_id"])] = row["name"]
    mv_rev = {}
    with io.open(os.path.join(static, "moves.csv"), encoding="utf-8",
                 newline="") as fp:
        for row in csv.DictReader(fp):
            mv_rev[int(row["move_id"])] = row["name"]
    ab_rev = {}
    with io.open(os.path.join(static, "abilities.csv"), encoding="utf-8",
                 newline="") as fp:
        for row in csv.DictReader(fp):
            ab_rev[int(row["ability_id"])] = row["name"]
    it_rev = {}
    with io.open(os.path.join(static, "items.csv"), encoding="utf-8",
                 newline="") as fp:
        for row in csv.DictReader(fp):
            it_rev[int(row["item_id"])] = row["name"]
    nat_names = {}
    dex_path = os.path.join(REPO_ROOT, "data", "raw", "showdown_dex.json")
    with io.open(dex_path, encoding="utf-8") as fp:
        dex = json.load(fp)
    for idx, nat in enumerate(dex.get("natures", [])):
        nat_names[idx] = nat.get("name") or ""
    pool_path = os.path.join(static, "meta_teams_ots.json")
    by_species = {}
    move_counts = {}
    if os.path.isfile(pool_path):
        with io.open(pool_path, encoding="utf-8") as fp:
            teams = (json.load(fp).get("teams") or [])
        for team in teams:
            for d in team:
                sid = int(d.get("species_id", 0))
                if sid <= 0:
                    continue
                moves = [mv_rev[int(m)] for m in (d.get("moves") or [])
                         if int(m) in mv_rev]
                cand = {
                    "moves": moves,
                    "item": it_rev.get(int(d.get("item_id", 0)), ""),
                    "ability": ab_rev.get(int(d.get("ability_id", 0)), ""),
                    "nature": nat_names.get(int(d.get("nature_id", 0)), ""),
                }
                by_species.setdefault(sid, []).append(cand)
                mc = move_counts.setdefault(sid, {})
                for mv in moves:
                    mc[mv] = mc.get(mv, 0) + 1
    _CTS_PRIOR_CACHE = (by_species, move_counts)
    return _CTS_PRIOR_CACHE


def _cts_prior_fill(sets_by_side, tables, stats):
    """Fill missing moves/item/ability/nature of CTS sets from meta pool prior."""
    by_species, move_counts = _load_cts_prior()
    for side in ("p1", "p2"):
        for s in sets_by_side.get(side) or []:
            species = s.get("species") or ""
            if not species:
                continue
            try:
                sid, _forme = tables.species_lookup(species)
            except KeyError:
                continue
            cands = by_species.get(int(sid), [])
            obs_moves = [pr.to_id(m) for m in (s.get("moves") or [])]
            best = None
            best_score = -1
            for cand in cands:
                cm = {pr.to_id(m) for m in cand["moves"]}
                score = 100 * int(all(k in cm for k in obs_moves))
                if cand["ability"] and pr.to_id(cand["ability"]) == pr.to_id(
                        s.get("ability") or ""):
                    score += 10
                if cand["item"] and pr.to_id(cand["item"]) == pr.to_id(
                        s.get("item") or ""):
                    score += 5
                if score > best_score:
                    best_score = score
                    best = cand
            if best is None:
                # fallback: species-only prior candidates / empty candidate
                best = {"moves": [], "item": "", "ability": "", "nature": ""}
            if not s.get("ability") and best.get("ability"):
                s["ability"] = best["ability"]
                stats["abilities"] = stats.get("abilities", 0) + 1
            if not s.get("item") and best.get("item"):
                s["item"] = best["item"]
                stats["items"] = stats.get("items", 0) + 1
            if not s.get("nature") and best.get("nature"):
                s["nature"] = best["nature"]
            have = {pr.to_id(m) for m in s.get("moves") or []}
            added = 0
            for mv in best.get("moves") or []:
                k = pr.to_id(mv)
                if k in have or len(s["moves"]) >= 4:
                    continue
                s["moves"].append(mv)
                have.add(k)
                added += 1
            if len(s.get("moves") or []) < 4:
                for mv, _cnt in sorted(
                        (move_counts.get(int(sid), {}) or {}).items(),
                        key=lambda kv: (-kv[1], kv[0])):
                    k = pr.to_id(mv)
                    if k in have or len(s["moves"]) >= 4:
                        continue
                    s["moves"].append(mv)
                    have.add(k)
                    added += 1
            if added:
                stats["prior_moves_filled"] = (
                    stats.get("prior_moves_filled", 0) + added)
    stats["prior_fill"] = True
    return sets_by_side


def build_cts_sets(parsed: dict, tables: StaticTables,
                   assume_evs=(0, 0, 0, 0, 0, 0),
                   prior_fill: bool = False) -> tuple:
    """CTS（無 showteam）隊伍重建：poke 物種＋log 全場 reveal。

    回傳 (sets_by_side, stats)。近似（必須記入資料集 metadata）：
      - 未使用過的招式、未觸發/未消耗的道具、未宣告的特性/太晶 → 未知
        （維持空值 → MonConfig 0；不可當真值）。
      - 招式槽順序 = log 首次出招順序（最多 4）；訓練標籤 move_slot 亦
        依此順序，故同場內一致。
      - 性格未知 → 中性（Serious）；EV/IV 未公開 → assume_evs / 31。
    """
    sets_by_side = {}
    stats = {
        "reveal_events": 0, "moves": 0, "abilities": 0, "items": 0,
        "tera": 0, "unknown_species": 0, "unknown_value": 0,
        "move_overflow": 0, "conflicts": [],
    }
    for side in ("p1", "p2"):
        poke = parsed.get("poke", {}).get(side) or []
        if not poke:
            raise ValueError(f"{side} 無 poke 物種（非 OTS 且缺 team preview）")
        sets = []
        for p in poke[:TEAM_SIZE]:
            species = p.get("species") or ""
            sets.append({
                "name": species,
                "species": species,
                "item": "",
                "ability": "",
                "moves": [],
                "nature": "",
                "evs": None,
                "ivs": None,
                "level": p.get("level") or 50,
                "gender": p.get("gender"),
                "tera_type": None,
            })
        while len(sets) < TEAM_SIZE:
            sets.append({"name": "", "species": "", "item": "",
                         "ability": "", "moves": [], "nature": "",
                         "evs": None, "ivs": None, "level": 50,
                         "gender": None, "tera_type": None})
        sets_by_side[side] = sets

    for ev in parsed.get("reveal_events", []):
        side = ev.get("side")
        if side not in sets_by_side:
            continue
        sets = sets_by_side[side]
        idx = _team_index_for_species(ev.get("species", ""), sets, tables)
        if idx is None or idx >= len(sets) or not sets[idx].get("species"):
            stats["unknown_species"] += 1
            continue
        s = sets[idx]
        kind = ev.get("kind")
        value = ev.get("value") or ""
        if not value:
            continue
        stats["reveal_events"] += 1
        if kind == "move":
            key = pr.to_id(value)
            if any(pr.to_id(m) == key for m in s["moves"]):
                continue
            if len(s["moves"]) >= 4:
                stats["move_overflow"] += 1
                continue
            try:
                tables.move_id(value)
            except KeyError:
                stats["unknown_value"] += 1
                continue
            s["moves"].append(value)
            stats["moves"] += 1
        elif kind == "ability":
            # Mega 形態特性（如 Floette-Mega Fairy Aura / Scovillain-Mega
            # Spicy Spray）不可當基礎形態特性；模擬器 exec_mega 會自靜態
            # 表切換特性。基礎形態特性若全場未觸發 → 維持空值（未知）。
            if pr.to_id(ev.get("species", "")) in tables.mega_species:
                stats.setdefault("mega_ability_skipped", 0)
                stats["mega_ability_skipped"] += 1
                continue
            try:
                tables.ability_id(value)
            except KeyError:
                stats["unknown_value"] += 1
                continue
            v_id = pr.to_id(value)
            cur_id = pr.to_id(s["ability"]) if s["ability"] else ""
            # Trace 會複製對手特性並在後續事件（如 Surge 場地 [from]
            # ability: X [of] Gardevoir）被觀察到；Trace 本身才是基礎
            # 特性，複製到的新特性不可當衝突/覆寫。若 Trace 晚到而先
            # 看到複製特性，則以 Trace 為準修正。
            if cur_id == "trace" and v_id != "trace":
                stats["trace_copied_skipped"] = (
                    stats.get("trace_copied_skipped", 0) + 1)
                continue
            if v_id == "trace" and cur_id and cur_id != "trace":
                s["ability"] = value
                stats["trace_late_fix"] = stats.get("trace_late_fix", 0) + 1
                continue
            if not s["ability"]:
                s["ability"] = value
                stats["abilities"] += 1
            elif cur_id != v_id:
                stats["conflicts"].append(
                    f"{side} {s['species']}: ability "
                    f"{s['ability']} vs {value}")
        elif kind == "item":
            try:
                tables.item_id(value)
            except KeyError:
                stats["unknown_value"] += 1
                continue
            if not s["item"]:
                s["item"] = value
                stats["items"] += 1
            elif pr.to_id(s["item"]) != pr.to_id(value):
                stats["conflicts"].append(
                    f"{side} {s['species']}: item {s['item']} vs {value}")
        elif kind == "tera":
            try:
                tables.type_id(value)
            except KeyError:
                stats["unknown_value"] += 1
                continue
            if not s["tera_type"]:
                s["tera_type"] = value
                stats["tera"] += 1
            elif pr.to_id(s["tera_type"]) != pr.to_id(value):
                stats["conflicts"].append(
                    f"{side} {s['species']}: tera {s['tera_type']} vs {value}")
    if prior_fill:
        _cts_prior_fill(sets_by_side, tables, stats)
    # 跨模式一致的招式槽順序（move_id 升冪），與 OTS 共用 canonical 排序
    for side in ("p1", "p2"):
        _canonicalize_moves(sets_by_side[side], tables)
    return sets_by_side, stats


class RevealTracker:
    """依時間順序累積 reveal 位元（供 CTS 逐回合 revealed_moves 遮罩）。"""

    def __init__(self, events: list, sets_by_side: dict,
                 tables: StaticTables):
        self.events = events or []
        self.sets_by_side = sets_by_side
        self.tables = tables
        self.masks = {"p1": [0] * TEAM_SIZE, "p2": [0] * TEAM_SIZE}
        self.pos = 0
        self.warnings = []

    def apply_before(self, turn_no: int) -> None:
        """套用 turn < turn_no 的 reveal（決策點前的可見資訊）。"""
        while (self.pos < len(self.events)
               and int(self.events[self.pos].get("turn", 0)) < turn_no):
            self._apply(self.events[self.pos])
            self.pos += 1

    def _apply(self, ev: dict) -> None:
        side = ev.get("side")
        if side not in self.masks:
            return
        sets = self.sets_by_side.get(side) or []
        idx = _team_index_for_species(ev.get("species", ""), sets, self.tables)
        if idx is None or idx >= len(sets):
            self.warnings.append(
                f"reveal species unresolved: {ev.get('species')!r}")
            return
        kind = ev.get("kind")
        value = ev.get("value") or ""
        if kind == "move":
            key = pr.to_id(value)
            slot = None
            for k, m in enumerate(sets[idx].get("moves") or []):
                if pr.to_id(m) == key:
                    slot = k
                    break
            if slot is None:
                self.warnings.append(
                    f"reveal move not in set: {side} {ev.get('species')} "
                    f"{value}")
                return
            self.masks[side][idx] |= REVEAL_MOVE_BITS[slot]
        elif kind == "ability":
            self.masks[side][idx] |= REVEAL_ABILITY_BIT
        elif kind == "item":
            self.masks[side][idx] |= REVEAL_ITEM_BIT
        elif kind == "tera":
            self.masks[side][idx] |= REVEAL_TERA_BIT

    def snapshot(self) -> dict:
        return {"p1": list(self.masks["p1"]), "p2": list(self.masks["p2"])}


def _team_index_for_species(species_name: str, sets: list,
                            tables: Optional["StaticTables"] = None
                            ) -> Optional[int]:
    """species 名 → team idx。先精確比對；再以 species_id 比對（Mega 等
    形態變化的 species_id 不變，例 Raichu-Mega-Y → 26 = Raichu）。"""
    key = pr.to_id(species_name)
    for idx, s in enumerate(sets):
        if pr.to_id(s["species"]) == key:
            return idx
    if tables is not None:
        try:
            sid, _ = tables.species_lookup(species_name)
        except KeyError:
            return None
        for idx, s in enumerate(sets):
            try:
                s_sid, _ = tables.species_lookup(s["species"])
            except KeyError:
                continue
            if s_sid == sid:
                return idx
    return None


def _team_index_for_actor(actor_name: str, sets: list) -> Optional[int]:
    key = pr.to_id(actor_name)
    for idx, s in enumerate(sets):
        if pr.to_id(s.get("name", "")) == key or \
                pr.to_id(s["species"]) == key:
            return idx
    return None


def apply_tera_overrides(parsed: dict, sets_by_side: dict,
                         tables: StaticTables) -> None:
    """OTS showteam 常無 teraType；以 log 的 -terastallize 宣告回填 cfg 候選
    （只影響重建 cfg，非 replay 原文）。"""
    for turn in parsed.get("turns", []):
        for a in turn.get("actions", []):
            if a.get("kind") != "tera":
                continue
            side = a["side"]
            sets = sets_by_side.get(side)
            if not sets:
                continue
            idx = _team_index_for_actor(a.get("actor", "").split(": ", 1)[-1],
                                        sets)
            if idx is None:
                continue
            try:
                sets[idx]["tera_type"] = a.get("tera_type")
            except Exception:  # noqa: BLE001
                pass


def _ident_slot(token: str):
    """`p1a: X` → (side_i, slot_i)；無 pos 回 None。"""
    d = pr.parse_ident(token or "")
    if not d or not d.get("pos"):
        return None
    return (0 if d["side"] == "p1" else 1, 0 if d["pos"] == "a" else 1)


def _hp_token_percent(token) -> Optional[int]:
    """log HP token（`44/100`、`0 fnt`）→ 整數百分比。
    Champions `getHealth` 用 floor(100*hp/maxhp)（min 1）＋20/50 y/r/g
    後綴；若 token 是真實 hp/maxhp（分母 != 100）亦換算 floor 百分比。"""
    if not token:
        return None
    tok = str(token).strip()
    if "fnt" in tok:
        return 0
    m = re.match(r"^(\d+)/(\d+)", tok)
    if not m:
        return None
    hp, mx = int(m.group(1)), int(m.group(2))
    if mx <= 0:
        return None
    if mx == 100:
        return hp
    if hp <= 0:
        return 0
    return max(1, hp * 100 // mx)


def _apply_hp_event(log_hp: dict, ev: list, flip_pos: bool = False) -> None:
    """把單一 parsed event 的 HP 變化寫入 log_hp[(side_i,slot_i)]。"""
    if not ev:
        return
    cmd = ev[0]
    if cmd in ("-damage", "-heal", "-sethp") and len(ev) >= 3:
        key = _ident_slot(ev[1])
        pct = _hp_token_percent(ev[2])
        if key is not None and pct is not None:
            if flip_pos:
                key = (key[0], 1 - key[1])
            log_hp[key] = pct
    elif cmd == "faint" and len(ev) >= 2:
        key = _ident_slot(ev[1])
        if key is not None:
            if flip_pos:
                key = (key[0], 1 - key[1])
            log_hp[key] = 0
    elif cmd == "switch" and len(ev) >= 4:
        key = _ident_slot(ev[1])
        pct = _hp_token_percent(ev[3])
        if key is not None and pct is not None:
            if flip_pos:
                key = (key[0], 1 - key[1])
            log_hp[key] = pct


def _apply_turn_log_hp(log_hp: dict, events: list) -> None:
    """套用一回合（upkeep 前）HP events，並把 Ally Switch swap 前 event
    位置映射到回合末 final slot（C sim 已即時 swap active_slots）。

    Log ident 位置是事件當下位置；對某事件而言，剩餘 swap 數為奇數即 flip
    該側 slot 0/1，讓同一隻寶可夢的事件落在回合末正確的 active_slot。"""
    evs = []
    totals = [0, 0]
    for ev in events:
        if not ev:
            continue
        if ev[0] == "upkeep":
            break
        evs.append(ev)
        if ev[0] == "swap" and len(ev) > 1:
            ident = pr.parse_ident(ev[1])
            if ident and ident.get("side") in ("p1", "p2"):
                totals[0 if ident["side"] == "p1" else 1] += 1
    seen = [0, 0]
    for ev in evs:
        if ev[0] == "swap":
            ident = pr.parse_ident(ev[1]) if len(ev) > 1 else None
            if ident and ident.get("side") in ("p1", "p2"):
                seen[0 if ident["side"] == "p1" else 1] += 1
            continue
        key = _ident_slot(ev[1]) if len(ev) > 1 else None
        flip = False
        if key is not None:
            side_i = key[0]
            flip = ((totals[side_i] - seen[side_i]) & 1) == 1
        _apply_hp_event(log_hp, ev, flip_pos=flip)


def _ally_switch_override(turn: dict) -> dict:
    """replay resync 用：由 log 判斷本回合各側 Ally Switch 結果，回傳
    {side_i: mode}（mode 1=強制 PrepareHit 失敗、2=強制成功、3=強制成功但
    onHit 失敗/NOT_FAIL；寫入 SideState.reserved[0] bits0..1）。

    重播沒有真實 PRNG seed（crc32 近似），連續 Ally Switch 的 1/3^n 檢定
    可能與實機 log 相反；以 log 結果覆寫才能維持事件位置對齊。
    N2 限制：每側僅 2 bits，同側同回合多發 Ally Switch 僅記最後一個。"""
    swap_sides = set()
    onhit_fail_sides = set()
    for ev in turn.get("events", []):
        if not ev:
            continue
        if ev[0] == "swap" and len(ev) > 1:
            ident = pr.parse_ident(ev[1])
            if ident and ident.get("side") in ("p1", "p2"):
                swap_sides.add(ident["side"])
        elif (ev[0] == "-fail" and len(ev) > 2
              and "ally switch" in str(ev[2]).lower()):
            ident = pr.parse_ident(ev[1])
            if ident and ident.get("side") in ("p1", "p2"):
                onhit_fail_sides.add(ident["side"])
    modes = {}
    for a in turn.get("actions", []):
        if a.get("kind") != "move":
            continue
        mid = str(a.get("move_id") or "").lower()
        if mid not in ("allyswitch", "ally switch"):
            continue
        side = a.get("side")
        if side not in ("p1", "p2"):
            continue
        side_i = 0 if side == "p1" else 1
        if side in swap_sides:
            mode = 2
        elif side in onhit_fail_sides:
            mode = 3
        else:
            mode = 1
        modes[side_i] = mode
    return modes


def _clone_struct(struct):
    buf = ctypes.string_at(ctypes.byref(struct), ctypes.sizeof(struct))
    return type(struct).from_buffer_copy(buf)


def _sync_from_log_hp(state, log_hp):
    """resync 模式：以 replay log HP 百分比對齊模擬 active 的 hp/fainted。

    EV 全 0 近似與未知 PRNG 令模擬 HP 與 log 必然分歧；BC 資料集需要
    軌跡能走完整場，故以 log 百分比為準同步：
      - log 0% 而模擬仍活 → 強制擊倒（hp=0 + MON_PERM_FAINTED），回傳進
        fainted_slots，供後續 replace_apply。
      - log >0% 而模擬已帶 FAINTED（模擬傷害過高先行擊倒）→ 還原 hp、
        清 FAINTED，回傳進 revived，由呼叫端補跑被跳過的 endTurn。
      - log >0% 而模擬活 → hp 對齊 floor 百分比（max(1, pct*max_hp//100)）。
    回傳 (fainted_slots: set[(side, slot)], revived: list[(side, slot)])。
    """
    fainted = set()
    revived = []
    for side_i in range(2):
        for slot in range(2):
            ti = int(state.active_slots[side_i][slot])
            if ti < 0:
                continue
            mon = state.mons[side_i][ti]
            lp = log_hp.get((side_i, slot))
            if lp is None:
                continue
            is_fnt = (int(mon.hp) == 0
                      or (int(mon.volatile_flags) & MON_PERM_FAINTED) != 0)
            if lp <= 0:
                if not is_fnt:
                    mon.hp = 0
                    mon.volatile_flags = (int(mon.volatile_flags)
                                          | MON_PERM_FAINTED)
                fainted.add((side_i, slot))
                continue
            mh = int(mon.max_hp)
            hp = max(1, min(mh, lp * mh // 100))
            if is_fnt:
                mon.volatile_flags = (int(mon.volatile_flags)
                                      & ~MON_PERM_FAINTED)
                mon.hp = hp
                revived.append((side_i, slot))
                continue
            mon.hp = hp
    return fainted, revived


def _side_has_available_bench(state, side_i: int, brought, log_fainted,
                              exclude=()) -> bool:
    """log 視角：該側是否仍有「已帶出場（brought）且未在 log 擊倒」的板凳。
    未帶出場的 team preview 成員不算可用（VGC 只帶 4 隻）；exclude 為本回合
    已被 log 指定換入（(side, team_idx)）之個體。"""
    act0 = int(state.active_slots[side_i][0])
    act1 = int(state.active_slots[side_i][1])
    for t in brought[side_i]:
        if t == act0 or t == act1 or t in log_fainted[side_i]:
            continue
        if (side_i, t) in exclude:
            continue
        mon = state.mons[side_i][t]
        if (int(mon.hp) > 0
                and (int(mon.volatile_flags) & MON_PERM_FAINTED) == 0):
            return True
    return False


def _complete_end_turn(state, new_turn: int) -> None:
    """補跑被模擬 needs_replace 凍結而跳過的 endTurn（turn.c needs_replace=0
    分支）：turn = new_turn、存活 active 的 active_turns++。"""
    state.turn = new_turn
    for side_i in range(2):
        for slot in range(2):
            ti = int(state.active_slots[side_i][slot])
            if ti < 0:
                continue
            mon = state.mons[side_i][ti]
            if (int(mon.volatile_flags) & MON_PERM_FAINTED) != 0:
                continue
            mon.vol.active_turns = int(mon.vol.active_turns) + 1


def _recalc_stats_py(mon, tables: StaticTables, sp_id: int, fm_id: int) -> None:
    """鏡像 C statcalc.mon_recalc_stats（CL 點數制）：還原 Transform 用。"""
    info = tables.species_info.get((int(sp_id), int(fm_id)))
    if not info:
        return
    base = info[1]
    plus, minus = tables.nature_mods.get(int(mon.cfg.nature_id), (-1, -1))
    evs = [int(mon.cfg.evs[i]) for i in range(6)]
    stats = [0] * 6
    stats[0] = (base[0] + evs[0] + 75) & 0xFFFF
    for st in range(1, 6):
        v = base[st] + evs[st] + 20
        if st == plus:
            v = ((v * 110) % 65536) // 100
        elif st == minus:
            v = ((v * 90) % 65536) // 100
        stats[st] = v & 0xFFFF
    for i in range(6):
        mon.stats[i] = stats[i]


def _clear_transform_mon(mon, tables: StaticTables) -> None:
    """鏡像 C mon_clear_transform（Pivot 近似換人前手動還原變身個體）。"""
    if not int(mon.transformed):
        return
    sp_id = int(mon.pre_species_id)
    fm_id = int(mon.pre_forme_id)
    ab_id = int(mon.pre_ability_id)
    mon.transformed = 0
    mon.current_species_id = sp_id
    mon.current_forme_id = fm_id
    mon.current_ability_id = ab_id
    info = tables.species_info.get((sp_id, fm_id))
    if info:
        tps = info[0]
        t0 = tps[0] if tps else 0
        t1 = tps[1] if len(tps) > 1 else 255
        if (int(mon.volatile_flags) & (1 << 56)) != 0:   # MON_PERM_TERA
            tera = int(mon.cfg.tera_type)
            if tera != 18:                               # TYPE_STELLAR
                t0, t1 = tera, 255
        mon.current_types[0] = t0
        mon.current_types[1] = t1
        _recalc_stats_py(mon, tables, sp_id, fm_id)
    for i in range(4):
        mon.pp[i] = int(mon.saved_pp[i])
        mon.maxpp[i] = int(mon.saved_maxpp[i])
        mon.trans_moves[i] = 0
        mon.saved_pp[i] = 0
        mon.saved_maxpp[i] = 0
    mon.pre_species_id = 0
    mon.pre_forme_id = 0
    mon.pre_ability_id = 0


def _apply_pivot_switch(state, side_i: int, slot: int, new_idx: int,
                        log_hp: dict, tables: StaticTables) -> None:
    """近似樞紐換人（Flip Turn/U-turn 等）：換下清掃、換入設 active；不經
    引擎 switchIn（C 引擎無半途中換 API），hp 由 log 對齊。"""
    old = int(state.active_slots[side_i][slot])
    if old >= 0 and old != new_idx:
        om = state.mons[side_i][old]
        _clear_transform_mon(om, tables)
        for k in range(7):
            om.boosts[k] = 0
        om.volatile_flags = int(om.volatile_flags) & VOL_MASK_PERSIST
        om.stellar_boosted_mask = 0
        om.vol = VolatileCounters()
    state.active_slots[side_i][slot] = new_idx
    nm = state.mons[side_i][new_idx]
    _clear_transform_mon(nm, tables)
    for k in range(7):
        nm.boosts[k] = 0
    nm.volatile_flags = int(nm.volatile_flags) & VOL_MASK_PERSIST
    nm.stellar_boosted_mask = 0
    nm.vol = VolatileCounters()
    nm.vol.active_turns = 1
    lp = log_hp.get((side_i, slot))
    if lp is not None and lp > 0:
        mh = int(nm.max_hp)
        nm.hp = max(1, min(mh, lp * mh // 100))


def _snapshot_action(ja) -> dict:
    return {
        "kind": int(ja.kind),
        "move_slot": int(ja.move_slot),
        "target_side": int(ja.target_side),
        "target_slot": int(ja.target_slot),
        "mega": int(ja.mega),
        "tera": int(ja.tera),
        "switch_team_idx": int(ja.switch_team_idx),
    }


def build_choice(turn: dict, state, sets_by_side: dict,
                 tables: StaticTables):
    """單回合 parsed turn → (JointChoice, errors list, warnings list)。"""
    choice = JointChoice()
    for side in range(2):
        for slot in range(2):
            choice.act[side][slot].target_side = 0xFF
            choice.act[side][slot].target_slot = 0xFF
    errors = []
    warnings = []
    mega_flags = set()
    tera_flags = set()
    for a in turn.get("actions", []):
        kind = a.get("kind")
        side_i = 0 if a.get("side") == "p1" else 1
        slot = 0 if a.get("pos") == "a" else (1 if a.get("pos") == "b"
                                               else None)
        if slot is None:
            continue
        if kind == "mega":
            mega_flags.add((side_i, slot))
        elif kind == "tera":
            tera_flags.add((side_i, slot))
    handled = set()
    for a in turn.get("actions", []):
        kind = a.get("kind")
        if kind not in ("move", "switch"):
            continue
        side_i = 0 if a.get("side") == "p1" else 1
        slot = 0 if a.get("pos") == "a" else (1 if a.get("pos") == "b"
                                               else None)
        if slot is None:
            errors.append(f"bad slot: {a}")
            continue
        if (side_i, slot) in handled:
            errors.append(f"duplicate action same slot: side={side_i} "
                          f"slot={slot} ({a.get('kind')} {a.get('move')})")
            continue
        handled.add((side_i, slot))
        ti = int(state.active_slots[side_i][slot])
        if ti < 0:
            errors.append(f"empty active slot side={side_i} slot={slot}")
            continue
        ja = choice.act[side_i][slot]
        if kind == "move":
            try:
                mid = tables.move_id(a.get("move", ""))
            except KeyError as exc:
                errors.append(str(exc))
                continue
            mon = state.mons[side_i][ti]
            # M3f：變身狀態的招式槽由 trans_moves 提供（cfg.moves 原樣保留）；
            # 非變身照舊讀 cfg.moves。
            moves = (list(mon.trans_moves) if int(mon.transformed)
                     else list(mon.cfg.moves))
            ms = None
            for k in range(4):
                if int(moves[k]) == mid:
                    ms = k
                    break
            if ms is None:
                errors.append(f"move {a.get('move')!r} not in active moves of "
                              f"active side={side_i} slot={slot} "
                              f"(species_id={mon.cfg.species_id})")
                continue
            ja.kind = JOINT_MOVE
            ja.move_slot = ms
            tgt_cls = tables.move_target.get(mid, "")
            if tgt_cls in EXPLICIT_TARGET_CLASSES:
                ts = a.get("target_side")
                tp = a.get("target_pos")
                if ts in ("p1", "p2") and tp in ("a", "b"):
                    ja.target_side = 0 if ts == "p1" else 1
                    ja.target_slot = 0 if tp == "a" else 1
                else:
                    # 招式在 replay log 中無目標（例如失敗而未動畫的招式、
                    # Encore 強制招 `|move|...||[still]`）：C2 已實作
                    # Encore/Disable/Taunt 與 request 驗證，不可再以 pass
                    # 近似（會漏算行動/PP 與 volatile 時序）；改為補上合法
                    # 預設目標（規範上 log 仍保有招式與結果事件）。
                    ts_i = None
                    tp_i = None
                    if tgt_cls in ("adjacentally", "adjacentallyorself"):
                        other = 1 - slot
                        oti = int(state.active_slots[side_i][other])
                        if oti >= 0 and int(state.mons[side_i][oti].hp) > 0:
                            ts_i, tp_i = side_i, other
                        elif tgt_cls == "adjacentallyorself":
                            ts_i, tp_i = side_i, slot
                    else:
                        for fslot in range(2):
                            fti = int(state.active_slots[1 - side_i][fslot])
                            if (fti >= 0 and
                                    int(state.mons[1 - side_i][fti].hp) > 0):
                                ts_i, tp_i = 1 - side_i, fslot
                                break
                    if ts_i is not None:
                        ja.target_side = ts_i
                        ja.target_slot = tp_i
                    else:
                        ja.target_side = 0xFF
                        ja.target_slot = 0xFF
            else:
                ja.target_side = 0xFF
                ja.target_slot = 0xFF
            ja.mega = 1 if (side_i, slot) in mega_flags else 0
            ja.tera = 1 if (side_i, slot) in tera_flags else 0
        elif kind == "switch":
            sets = sets_by_side.get(a.get("side"), [])
            idx = _team_index_for_species(a.get("species", ""), sets,
                                          tables)
            if idx is None:
                errors.append(f"switch species {a.get('species')!r} not in "
                              f"team side={side_i}")
                continue
            ja.kind = JOINT_SWITCH
            ja.switch_team_idx = idx
            if (side_i, slot) in mega_flags or (side_i, slot) in tera_flags:
                warnings.append("mega/tera on switch unsupported by C engine")
    return choice, errors, warnings


def simulate_replay(parsed: dict, sim: Sim, tables: StaticTables,
                    assume_evs=(0, 0, 0, 0, 0, 0),
                    seed: Optional[int] = None, keep_state: bool = False,
                    max_turns: int = 0, hp_tolerance: int = 0,
                    on_turn=None, resync: bool = False,
                    live_prefix: bool = False,
                    sets_override: Optional[dict] = None,
                    infer_stat_points_flag: bool = False,
                    cts_prior_fill: bool = False) -> dict:
    rid = parsed.get("replay_id") or ""
    turns_list = parsed.get("turns", [])
    report = {
        "replay_id": rid,
        "status": "ok",
        "reason": None,
        "turns_simulated": 0,
        "turns_total": len(turns_list),
        "winner_sim": None,
        "winner_log": parsed.get("winner"),
        "outcome_match": None,
        "warnings": [],
        "mode": None,
        "reveal_stats": None,
    }
    has_showteam = (bool(parsed.get("ots"))
                    and bool(parsed.get("showteam", {}).get("p1"))
                    and bool(parsed.get("showteam", {}).get("p2")))
    if not has_showteam:
        poke = parsed.get("poke", {})
        if not (poke.get("p1") and poke.get("p2")):
            report["status"] = "no_team"
            report["reason"] = "missing poke/showteam"
            return report
    try:
        if has_showteam:
            report["mode"] = "ots"
            sets_by_side = {
                "p1": [dict(s) for s in parsed["showteam"]["p1"]],
                "p2": [dict(s) for s in parsed["showteam"]["p2"]],
            }
            apply_tera_overrides(parsed, sets_by_side, tables)
            _canonicalize_moves(sets_by_side["p1"], tables)
            _canonicalize_moves(sets_by_side["p2"], tables)
            report["reveal_stats"] = {"source": "showteam"}
        else:
            report["mode"] = "cts"
            sets_by_side, cts_stats = build_cts_sets(
                parsed, tables, assume_evs, prior_fill=cts_prior_fill)
            report["reveal_stats"] = cts_stats
        if sets_override:
            for side_key, ov in sets_override.items():
                if side_key in sets_by_side and ov:
                    sets_by_side[side_key] = [dict(s) for s in ov]
                    _canonicalize_moves(sets_by_side[side_key], tables)
        team_a = team_from_sets(
            sets_by_side["p1"], tables, assume_evs,
            infer_stat_points_flag=infer_stat_points_flag)
        team_b = team_from_sets(
            sets_by_side["p2"], tables, assume_evs,
            infer_stat_points_flag=infer_stat_points_flag)
    except (KeyError, ValueError) as exc:
        report["status"] = "stopped"
        report["reason"] = f"team build: {exc}"
        return report

    leads = [-1, -1, -1, -1]
    for ld in parsed.get("leads", []):
        side_i = 0 if ld.get("side") == "p1" else 1
        slot = 0 if ld.get("pos") == "a" else (1 if ld.get("pos") == "b"
                                               else None)
        if slot is None:
            continue
        sets = sets_by_side[ld.get("side")]
        idx = _team_index_for_species(ld.get("species", ""), sets, tables)
        if idx is None:
            report["status"] = "stopped"
            report["reason"] = f"lead species not in team: {ld.get('species')}"
            return report
        leads[side_i * 2 + slot] = idx
    if any(x < 0 for x in leads):
        report["status"] = "stopped"
        report["reason"] = f"incomplete leads: {leads}"
        return report

    if seed is None:
        seed = zlib.crc32(rid.encode("utf-8")) & 0xFFFFFFFF
    try:
        state = sim.reset(team_a, team_b, tuple(leads), seed=seed)
    except ValueError as exc:
        report["status"] = "stopped"
        report["reason"] = f"sim.reset: {exc}"
        return report

    reps_by_turn = {}
    for rep in parsed.get("replacements", []):
        reps_by_turn.setdefault(rep.get("after_turn"), []).append(rep)
    # log 視角追蹤：brought=已上場過（leads/switches/replacements）之 team
    # index；log_fainted=log 已擊倒之 team index（供空槽/板凳判定）。
    brought = [set(), set()]
    for s_i in range(2):
        for k in range(2):
            li = leads[s_i * 2 + k]
            if li >= 0:
                brought[s_i].add(li)
    log_fainted = [set(), set()]

    # log HP 追蹤（Champions 百分比 = floor(100*hp/maxhp)）；用於每回合後
    # 交叉驗證模擬狀態是否仍與 replay 一致（EV 未知/機制缺口即時攔截，
    # 不讓錯誤狀態繼續污染後續回合）。
    log_hp = {}
    for ev in parsed.get("pre_turn_events", []):
        _apply_hp_event(log_hp, ev)

    tracker = RevealTracker(parsed.get("reveal_events", []),
                            sets_by_side, tables)

    for turn in turns_list:
        tno = turn.get("turn")
        if max_turns and report["turns_simulated"] >= max_turns:
            report["status"] = "stopped"
            report["reason"] = f"max_turns {max_turns}"
            break
        if int(state.phase) != 1:
            report["status"] = "stopped"
            report["reason"] = (f"turn {tno}: phase={state.phase} before step")
            break
        if int(state.turn) != int(tno):
            report["status"] = "stopped"
            report["reason"] = (f"turn mismatch: sim turn={state.turn} "
                                f"log turn={tno}")
            break
        # 決策點前可見之 reveal 位元（前回合所有事件，含回合末/替換入場）
        tracker.apply_before(int(tno))
        choice, errors, warnings = build_choice(turn, state, sets_by_side,
                                                tables)
        report["warnings"].extend(warnings)
        if errors:
            report["status"] = "stopped"
            report["reason"] = f"turn {tno}: " + "; ".join(errors[:3])
            break
        rec = None
        if on_turn is not None:
            # 決策前觀測＋標籤（choice 可能被 step 就地清零非法欄位，先快照）
            snap = _clone_struct(state)
            for side_i, side_key in ((0, "p1"), (1, "p2")):
                for ti_m in range(TEAM_SIZE):
                    m_val = tracker.masks[side_key][ti_m]
                    # 變身中的招式槽來自目標（trans_moves），與基礎
                    # revealed_moves 的 bit 槽序不一致 → 保守隱藏招式位元
                    # （保留道具/特性/太晶位元），避免 CTS 對手視角錯位揭露。
                    if int(state.mons[side_i][ti_m].transformed):
                        m_val &= ~0x0F
                    snap.revealed_moves[side_i][ti_m] = m_val
            rec = {
                "turn": int(tno),
                "state_before": snap,
                "choice": _clone_struct(choice),
                "actions": [
                    [_snapshot_action(choice.act[s][k]) for k in range(2)]
                    for s in range(2)
                ],
                "reveal_masks": tracker.snapshot(),
            }
        ally_override = _ally_switch_override(turn)
        if ally_override:
            for side_i, mode in ally_override.items():
                cur = int(state.sides[side_i].reserved[0])
                state.sides[side_i].reserved[0] = (
                    (cur & ~0x03) | (int(mode) & 0x03))
        rc = sim.step(state, choice)
        if ally_override:
            for side_i in ally_override:
                cur = int(state.sides[side_i].reserved[0])
                state.sides[side_i].reserved[0] = cur & ~0x03
        if rec is not None:
            rec["rc"] = rc
            on_turn(rec)
        if rc != 0:
            report["status"] = "stopped"
            report["reason"] = f"turn {tno}: sim.step rc={rc}"
            break
        report["turns_simulated"] += 1

        # 1) 以 log 事件更新 log_hp（只到 upkeep 為止；upkeep 後是擊倒替換
        #    換入，另行由 replacements 更新）。Ally Switch swap 前事件映射到
        #    回合末 slot（C 引擎已在 swap 行動即時交換 active_slots）。
        _apply_turn_log_hp(log_hp, turn.get("events", []))
        # 2) HP 百分比交叉驗證（模擬 active vs log 最後回報 HP）。
        mismatch = None
        for side_i in range(2):
            for slot in range(2):
                ti = int(state.active_slots[side_i][slot])
                if ti < 0:
                    continue
                mon = state.mons[side_i][ti]
                if int(mon.hp) == 0:
                    sim_pct = 0
                else:
                    sim_pct = max(1, int(mon.hp) * 100 // int(mon.max_hp))
                lp = log_hp.get((side_i, slot))
                if lp is not None and abs(sim_pct - lp) > hp_tolerance:
                    mismatch = (side_i, slot, sim_pct, lp)
                    break
            if mismatch:
                break
        if mismatch:
            side_i, slot, sim_pct, lp = mismatch
            report["status"] = "stopped"
            report["reason"] = (f"turn {tno}: hp mismatch side={side_i} "
                                f"slot={slot} sim={sim_pct} log={lp}")
            break

        reps = reps_by_turn.get(tno, [])
        apply_reps = reps
        # C 引擎無 PHASE_FORCE_SWITCH：擊倒待替換 = 場上 active 帶
        # MON_PERM_FAINTED（bit 63）且 turn 凍結於本回合。
        fainted_slots = set()
        if resync:
            fainted_slots, revived = _sync_from_log_hp(state, log_hp)
            for side_i in range(2):
                for slot in range(2):
                    ti_a = int(state.active_slots[side_i][slot])
                    if ti_a >= 0:
                        brought[side_i].add(ti_a)
            for side_i, slot in fainted_slots:
                ti_f = int(state.active_slots[side_i][slot])
                if ti_f >= 0:
                    log_fainted[side_i].add(ti_f)
            if revived:
                if int(state.game_over) != 0:
                    report["status"] = "stopped"
                    report["reason"] = (f"turn {tno}: resync sim game_over "
                                        f"but log continues")
                    break
                if int(state.turn) == int(tno):
                    # 模擬因誤擊倒而跳過 endTurn（turn 凍結）：補跑
                    # turn++ 與存活 active 的 active_turns++（鏡像 turn.c
                    # needs_replace=0 分支）。
                    state.turn = int(tno) + 1
                    for side_i in range(2):
                        for slot in range(2):
                            ti_r = int(state.active_slots[side_i][slot])
                            if ti_r < 0:
                                continue
                            m_r = state.mons[side_i][ti_r]
                            if (int(m_r.volatile_flags)
                                    & MON_PERM_FAINTED) != 0:
                                continue
                            m_r.vol.active_turns = (
                                int(m_r.vol.active_turns) + 1)
                report["warnings"].append(
                    f"turn {tno}: resync revived sim-fainted slot(s) "
                    f"{revived}")
            # 樞紐換人（Flip Turn/U-turn/Parting Shot 等，原 active 未死）：
            # 近似直接換 active（C 引擎無半途中換 API）；擊倒替換照舊走
            # replace_apply/commit。
            pivot_reps = [r for r in reps if r.get("pivot")]
            faint_reps = [r for r in reps if not r.get("pivot")]
            apply_reps = faint_reps
            pivot_failed = False
            for rep in pivot_reps:
                side_i = 0 if rep.get("side") == "p1" else 1
                slot = 0 if rep.get("pos") == "a" else 1
                sets = sets_by_side[rep.get("side")]
                idx = _team_index_for_species(rep.get("species", ""), sets,
                                              tables)
                if idx is None:
                    report["status"] = "stopped"
                    report["reason"] = (f"turn {tno}: pivot species "
                                        f"{rep.get('species')!r} not in team")
                    pivot_failed = True
                    break
                if (side_i, slot) not in fainted_slots:
                    _apply_pivot_switch(state, side_i, slot, idx, log_hp,
                                        tables)
                    brought[side_i].add(idx)
                    report["warnings"].append(
                        f"turn {tno}: pivot switch side={side_i} slot={slot} "
                        f"-> {rep.get('species')}")
            if pivot_failed:
                break
            rep_slots = set()
            incoming = set()
            for rep in faint_reps:
                r_side = 0 if rep.get("side") == "p1" else 1
                rep_slots.add((r_side, 0 if rep.get("pos") == "a" else 1))
                r_idx = _team_index_for_species(
                    rep.get("species", ""), sets_by_side[rep.get("side")],
                    tables)
                if r_idx is not None:
                    incoming.add((r_side, r_idx))
            if faint_reps and int(state.game_over) == 0:
                # log 明確替換此槽 → 現任必已擊倒；log 缺 faint 事件時補強
                for side_i, slot in rep_slots:
                    if (side_i, slot) in fainted_slots:
                        continue
                    ti_old = int(state.active_slots[side_i][slot])
                    if ti_old >= 0:
                        m_old = state.mons[side_i][ti_old]
                        m_old.hp = 0
                        m_old.volatile_flags = (int(m_old.volatile_flags)
                                                | MON_PERM_FAINTED)
                        log_fainted[side_i].add(ti_old)
                    fainted_slots.add((side_i, slot))
            # 無替換紀錄的擊倒槽：Showdown 單隻在場時該槽留空；若 log 仍有
            # 已帶出場未死的板凳卻無替換紀錄 → 日誌/解析不完整，停場。
            end_of_log = False
            # live_prefix=True：即時連線前綴（後面還有回合），不可視為
            # 重播末回合的擊倒替換省略；缺替換且無板凳 → 空槽、續跑
            # endTurn（例：VGC 剩 1 隻在場，另槽擊倒後保持空槽）。
            last_turn = ((not live_prefix) and bool(turns_list)
                         and (turn is turns_list[-1]))
            for side_i, slot in sorted(fainted_slots - rep_slots):
                if int(state.game_over) != 0 or last_turn:
                    fainted_slots.discard((side_i, slot))
                    if last_turn and int(state.game_over) == 0:
                        end_of_log = True
                    continue
                if _side_has_available_bench(state, side_i, brought,
                                             log_fainted, incoming):
                    report["status"] = "stopped"
                    report["reason"] = (f"turn {tno}: resync fainted slot "
                                        f"side={side_i} slot={slot} without "
                                        f"log replacement "
                                        f"(bench available)")
                    fainted_slots.clear()
                    break
                state.active_slots[side_i][slot] = -1
                fainted_slots.discard((side_i, slot))
                report["warnings"].append(
                    f"turn {tno}: empty active slot side={side_i} "
                    f"slot={slot} (no bench left)")
            if report["status"] == "stopped":
                break
            if not fainted_slots and int(state.turn) == int(tno):
                # 模擬因誤判有替換而凍結 endTurn；已無替換要做 → 補跑
                _complete_end_turn(state, int(tno) + 1)
            if end_of_log:
                break
        else:
            for side_i in range(2):
                for slot in range(2):
                    ti = int(state.active_slots[side_i][slot])
                    if ti < 0:
                        continue
                    vf = int(state.mons[side_i][ti].volatile_flags)
                    if (vf >> 63) & 1:
                        fainted_slots.add((side_i, slot))
        if fainted_slots:
            if not apply_reps:
                if resync:
                    # 重播尾端（無後續替換紀錄）：不阻斷，保留已重播回合
                    report["warnings"].append(
                        f"turn {tno}: resync fainted slot without log "
                        f"replacement; stopping after turn")
                    break
                report["status"] = "stopped"
                report["reason"] = (f"turn {tno}: sim needs replacement "
                                    f"but log has none")
                break
            # 模擬端是否已凍結回合（其 early-return 未跑 endTurn）：若模擬
            # 自行擊倒 → turn 仍 == tno；若 resync 強制擊倒（模擬原以為
            # 活著、endTurn 已跑並 turn++）→ commit 內 endTurn 會多加一次，
            # 稍後補償。
            frozen = (int(state.turn) == int(tno))
            ok = True
            covered = set()
            for rep in apply_reps:
                side_i = 0 if rep.get("side") == "p1" else 1
                slot = 0 if rep.get("pos") == "a" else 1
                if (side_i, slot) not in fainted_slots:
                    report["status"] = "stopped"
                    report["reason"] = (f"turn {tno}: log replacement for "
                                        f"non-fainted slot side={side_i} "
                                        f"slot={slot}")
                    ok = False
                    break
                covered.add((side_i, slot))
                sets = sets_by_side[rep.get("side")]
                idx = _team_index_for_species(rep.get("species", ""), sets,
                                              tables)
                if idx is None:
                    report["status"] = "stopped"
                    report["reason"] = (f"turn {tno}: replacement species "
                                        f"{rep.get('species')!r} not in team")
                    ok = False
                    break
                rc2 = sim.replace_apply(state, side_i, slot, idx)
                if rc2 != 0:
                    report["status"] = "stopped"
                    report["reason"] = (f"turn {tno}: replace_apply rc={rc2} "
                                        f"side={side_i} slot={slot} "
                                        f"idx={idx} "
                                        f"species={rep.get('species')!r}")
                    ok = False
                    break
                brought[side_i].add(idx)
            if not ok:
                break
            if covered != fainted_slots:
                report["status"] = "stopped"
                report["reason"] = (f"turn {tno}: log replacements "
                                    f"incomplete for fainted slots")
                break
            rc3 = sim.replace_commit(state)
            if rc3 != 0:
                report["status"] = "stopped"
                report["reason"] = f"turn {tno}: replace_commit rc={rc3}"
                break
            if not frozen:
                # commit 的 endTurn 多加了一次：turn 還原（tno+1）並把
                # 「未替換之存活 active」的 active_turns 扣回（換入者為 1
                # 已正確）。PRNG 消耗差異屬近似軌跡容忍範圍。
                state.turn = int(state.turn) - 1
                for side_i in range(2):
                    for slot in range(2):
                        if (side_i, slot) in covered:
                            continue
                        ti = int(state.active_slots[side_i][slot])
                        if ti < 0:
                            continue
                        mon = state.mons[side_i][ti]
                        if (int(mon.volatile_flags) & MON_PERM_FAINTED) != 0:
                            continue
                        at = int(mon.vol.active_turns)
                        if at > 0:
                            mon.vol.active_turns = at - 1
            for rep in apply_reps:
                key = _ident_slot(rep.get("actor", ""))
                if key is None:
                    key = (0 if rep.get("side") == "p1" else 1,
                           0 if rep.get("pos") == "a" else 1)
                pct = _hp_token_percent(rep.get("hp"))
                log_hp[key] = pct if pct is not None else 100
        elif (not resync) and reps and int(state.game_over) == 0:
            report["status"] = "stopped"
            report["reason"] = (f"turn {tno}: log has replacement but sim "
                                f"has no fainted active slot")
            break
        if int(state.phase) == 3:
            break

    # reveal 追蹤警告（去重、上限 20 條，避免大量重複事件洗版）
    seen_warn = set(report["warnings"])
    for w in tracker.warnings:
        if w not in seen_warn:
            seen_warn.add(w)
            report["warnings"].append(w)
            if len(report["warnings"]) >= 20:
                break
    if int(state.game_over) != 0:
        w = int(state.winner)
        report["winner_sim"] = "p1" if w == 0 else ("p2" if w == 1 else None)
    if report["winner_log"] is not None:
        if report["winner_sim"] is None:
            report["outcome_match"] = False
        else:
            report["outcome_match"] = (report["winner_sim"]
                                       == report["winner_log"])
    if keep_state:
        report["state"] = state
    return report


def _reason_key(reason: Optional[str]) -> str:
    if not reason:
        return ""
    if reason.startswith("turn "):
        rest = reason.split(": ", 1)[-1]
        if rest.startswith("hp mismatch"):
            return "hp mismatch"
        return rest[:60]
    return reason[:60]


def summarize_sim(paths, assume_evs=(0, 0, 0, 0, 0, 0),
                  max_turns: int = 0, hp_tolerance: int = 0,
                  sim: Optional[Sim] = None, resync: bool = False) -> dict:
    stats = {
        "games": 0, "ots": 0, "cts": 0, "no_team": 0, "ok": 0, "stopped": 0,
        "turns_simulated": 0, "turns_total": 0, "reasons": {},
        "outcome_matches": 0, "outcome_mismatches": 0,
    }
    tables = StaticTables()
    own_sim = sim is None
    if own_sim:
        sim = Sim()
    try:
        for path in paths:
            for rec in pr.iter_replay_records([path]):
                stats["games"] += 1
                parsed = pr.parse_replay_record(rec)
                if parsed.get("ots"):
                    stats["ots"] += 1
                elif parsed.get("poke", {}).get("p1"):
                    stats["cts"] += 1
                else:
                    stats["no_team"] += 1
                    continue
                rep = simulate_replay(parsed, sim, tables, assume_evs,
                                      max_turns=max_turns,
                                      hp_tolerance=hp_tolerance,
                                      resync=resync)
                stats["turns_simulated"] += rep["turns_simulated"]
                stats["turns_total"] += rep["turns_total"]
                if rep["outcome_match"] is True:
                    stats["outcome_matches"] += 1
                elif rep["outcome_match"] is False:
                    stats["outcome_mismatches"] += 1
                if rep["status"] == "ok":
                    stats["ok"] += 1
                elif rep["status"] == "stopped":
                    stats["stopped"] += 1
                    key = _reason_key(rep["reason"])
                    stats["reasons"][key] = stats["reasons"].get(key, 0) + 1
    finally:
        if own_sim:
            sim.shutdown()
    return stats


def main(argv: Optional[list] = None) -> int:
    try:
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    except AttributeError:
        pass
    ap = argparse.ArgumentParser(description="Replay → C 模擬器軌跡重建")
    ap.add_argument("paths", nargs="+", help=".gz JSONL 分塊或 .json replay")
    ap.add_argument("--max-turns", type=int, default=0)
    ap.add_argument("--hp-tolerance", type=int, default=0,
                    help="每回合 HP 百分比容差（0=嚴格；預設 0）")
    ap.add_argument("--assume-evs", default="0,0,0,0,0,0",
                    help="OTS 能力點數未公開時假設值（6 個逗號整數）")
    ap.add_argument("--resync", action="store_true",
                    help="以 replay log 的 HP 百分比對齊模擬 active hp/"
                         "擊倒旗標（BC 資料集重建用；近似軌跡）")
    ap.add_argument("--dump-id", default=None,
                    help="輸出指定 replay_id 的重建 report JSON")
    args = ap.parse_args(argv)
    try:
        assume_evs = tuple(int(x) for x in args.assume_evs.split(","))
    except ValueError:
        ap.error("--assume-evs 須為 6 個逗號分隔整數")
    if len(assume_evs) != 6:
        ap.error("--assume-evs 須為 6 個逗號分隔整數")
    if args.dump_id:
        tables = StaticTables()
        with Sim() as sim:
            for path in args.paths:
                for rec in pr.iter_replay_records([path]):
                    if rec.get("id") == args.dump_id:
                        parsed = pr.parse_replay_record(rec)
                        rep = simulate_replay(parsed, sim, tables,
                                              assume_evs=assume_evs,
                                              max_turns=args.max_turns,
                                              hp_tolerance=args.hp_tolerance,
                                              resync=args.resync)
                        rep.pop("state", None)
                        print(json.dumps(rep, ensure_ascii=False, indent=1))
                        return 0
        print(f"[sim] 找不到 replay_id={args.dump_id}", file=sys.stderr)
        return 1
    stats = summarize_sim(args.paths, assume_evs=assume_evs,
                          max_turns=args.max_turns,
                          hp_tolerance=args.hp_tolerance,
                          resync=args.resync)
    print("[sim] summary " + json.dumps(stats, ensure_ascii=False,
                                         sort_keys=True))
    return 0


if __name__ == "__main__":
    sys.exit(main())
