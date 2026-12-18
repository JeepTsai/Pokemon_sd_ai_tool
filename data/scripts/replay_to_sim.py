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
from bindings.sim import JOINT_MOVE, JOINT_SWITCH  # noqa: E402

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
        with io.open(os.path.join(static_dir, "species.csv"), encoding="utf-8",
                     newline="") as fp:
            for row in csv.DictReader(fp):
                key = (int(row["species_id"]), int(row["forme_id"]))
                for k in (pr.to_id(row["name"]), pr.to_id(row["speciesid"])):
                    if k:
                        self.species.setdefault(k, key)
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
        for idx, nat in enumerate(dex.get("natures", [])):
            for k in (pr.to_id(nat.get("id", "")), pr.to_id(nat.get("name", ""))):
                if k:
                    self.natures.setdefault(k, idx)

    def species_lookup(self, name: str):
        key = self.species.get(pr.to_id(name))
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
            return 0
        nid = self.natures.get(pr.to_id(name))
        if nid is None:
            raise KeyError(f"nature 查無：{name!r}")
        return nid

    def type_id(self, name: str) -> int:
        tid = TYPE_IDS.get(pr.to_id(name or "Normal"))
        if tid is None:
            raise KeyError(f"type 查無：{name!r}")
        return tid


def mon_config_from_set(s: dict, tables: StaticTables,
                        assume_evs=(0, 0, 0, 0, 0, 0)) -> MonConfig:
    cfg = MonConfig()
    species_id, forme_id = tables.species_lookup(s["species"])
    cfg.species_id = species_id
    cfg.forme_id = forme_id
    cfg.item_id = tables.item_id(s.get("item") or "")
    cfg.ability_id = tables.ability_id(s.get("ability") or "")
    for i, mv in enumerate((s.get("moves") or [])[:4]):
        cfg.moves[i] = tables.move_id(mv)
    cfg.level = int(s.get("level") or 50)
    evs = s.get("evs")
    if evs is None:
        evs = assume_evs
    for i in range(6):
        cfg.evs[i] = int(evs[i]) if i < len(evs) else 0
    ivs = s.get("ivs")
    if ivs is None:
        ivs = [31] * 6
    for i in range(6):
        cfg.ivs[i] = int(ivs[i]) if i < len(ivs) else 31
    cfg.nature_id = tables.nature_id(s.get("nature") or "")
    tera = s.get("tera_type")
    cfg.tera_type = tables.type_id(tera) if tera else 0
    cfg.happiness = int(s.get("happiness") if s.get("happiness")
                        is not None else 255)
    g = s.get("gender")
    cfg.gender = 1 if g == "M" else (2 if g == "F" else 0)
    return cfg


def team_from_sets(sets: list, tables: StaticTables,
                   assume_evs=(0, 0, 0, 0, 0, 0)) -> list:
    """showteam sets（最多 6）→ [MonConfig]*6；缺位補 species_id=0。"""
    out = []
    for s in sets[:TEAM_SIZE]:
        out.append(mon_config_from_set(s, tables, assume_evs))
    while len(out) < TEAM_SIZE:
        out.append(MonConfig())
    return out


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


def _apply_hp_event(log_hp: dict, ev: list) -> None:
    """把單一 parsed event 的 HP 變化寫入 log_hp[(side_i,slot_i)]。"""
    if not ev:
        return
    cmd = ev[0]
    if cmd in ("-damage", "-heal", "-sethp") and len(ev) >= 3:
        key = _ident_slot(ev[1])
        pct = _hp_token_percent(ev[2])
        if key is not None and pct is not None:
            log_hp[key] = pct
    elif cmd == "faint" and len(ev) >= 2:
        key = _ident_slot(ev[1])
        if key is not None:
            log_hp[key] = 0
    elif cmd == "switch" and len(ev) >= 4:
        key = _ident_slot(ev[1])
        pct = _hp_token_percent(ev[3])
        if key is not None and pct is not None:
            log_hp[key] = pct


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
            ms = None
            for k in range(4):
                if int(mon.cfg.moves[k]) == mid:
                    ms = k
                    break
            if ms is None:
                errors.append(f"move {a.get('move')!r} not in cfg.moves of "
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
                    ja.target_side = 0xFF
                    ja.target_slot = 0xFF
                    warnings.append(f"target move {a.get('move')} missing "
                                    f"target")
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
                    max_turns: int = 0, hp_tolerance: int = 0) -> dict:
    rid = parsed.get("replay_id") or ""
    report = {
        "replay_id": rid,
        "status": "ok",
        "reason": None,
        "turns_simulated": 0,
        "turns_total": len(parsed.get("turns", [])),
        "winner_sim": None,
        "winner_log": parsed.get("winner"),
        "outcome_match": None,
        "warnings": [],
    }
    if not parsed.get("ots") or not parsed.get("showteam", {}).get("p1"):
        report["status"] = "no_showteam"
        report["reason"] = "CTS or missing showteam"
        return report
    try:
        sets_by_side = {
            "p1": [dict(s) for s in parsed["showteam"]["p1"]],
            "p2": [dict(s) for s in parsed["showteam"]["p2"]],
        }
        apply_tera_overrides(parsed, sets_by_side, tables)
        team_a = team_from_sets(sets_by_side["p1"], tables, assume_evs)
        team_b = team_from_sets(sets_by_side["p2"], tables, assume_evs)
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

    # log HP 追蹤（Champions 百分比 = floor(100*hp/maxhp)）；用於每回合後
    # 交叉驗證模擬狀態是否仍與 replay 一致（EV 未知/機制缺口即時攔截，
    # 不讓錯誤狀態繼續污染後續回合）。
    log_hp = {}
    for ev in parsed.get("pre_turn_events", []):
        _apply_hp_event(log_hp, ev)

    for turn in parsed.get("turns", []):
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
        choice, errors, warnings = build_choice(turn, state, sets_by_side,
                                                tables)
        report["warnings"].extend(warnings)
        if errors:
            report["status"] = "stopped"
            report["reason"] = f"turn {tno}: " + "; ".join(errors[:3])
            break
        rc = sim.step(state, choice)
        if rc != 0:
            report["status"] = "stopped"
            report["reason"] = f"turn {tno}: sim.step rc={rc}"
            break
        report["turns_simulated"] += 1

        # 1) 以 log 事件更新 log_hp（只到 upkeep 為止；upkeep 後是擊倒替換
        #    換入，另行由 replacements 更新）。
        for ev in turn.get("events", []):
            if ev[0] == "upkeep":
                break
            _apply_hp_event(log_hp, ev)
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
        # C 引擎無 PHASE_FORCE_SWITCH：擊倒待替換 = 場上 active 帶
        # MON_PERM_FAINTED（bit 63）且 turn 凍結於本回合。
        fainted_slots = set()
        for side_i in range(2):
            for slot in range(2):
                ti = int(state.active_slots[side_i][slot])
                if ti < 0:
                    continue
                vf = int(state.mons[side_i][ti].volatile_flags)
                if (vf >> 63) & 1:
                    fainted_slots.add((side_i, slot))
        if fainted_slots:
            if not reps:
                report["status"] = "stopped"
                report["reason"] = (f"turn {tno}: sim needs replacement "
                                    f"but log has none")
                break
            ok = True
            covered = set()
            for rep in reps:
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
                    report["reason"] = (f"turn {tno}: replace_apply rc={rc2}")
                    ok = False
                    break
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
            for rep in reps:
                key = _ident_slot(rep.get("actor", ""))
                if key is None:
                    key = (0 if rep.get("side") == "p1" else 1,
                           0 if rep.get("pos") == "a" else 1)
                pct = _hp_token_percent(rep.get("hp"))
                log_hp[key] = pct if pct is not None else 100
        elif reps and int(state.game_over) == 0:
            report["status"] = "stopped"
            report["reason"] = (f"turn {tno}: log has replacement but sim "
                                f"has no fainted active slot")
            break
        if int(state.phase) == 3:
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
                  sim: Optional[Sim] = None) -> dict:
    stats = {
        "games": 0, "ots": 0, "no_showteam": 0, "ok": 0, "stopped": 0,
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
                if not parsed["ots"]:
                    stats["no_showteam"] += 1
                    continue
                stats["ots"] += 1
                rep = simulate_replay(parsed, sim, tables, assume_evs,
                                      max_turns=max_turns,
                                      hp_tolerance=hp_tolerance)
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
                                              hp_tolerance=args.hp_tolerance)
                        rep.pop("state", None)
                        print(json.dumps(rep, ensure_ascii=False, indent=1))
                        return 0
        print(f"[sim] 找不到 replay_id={args.dump_id}", file=sys.stderr)
        return 1
    stats = summarize_sim(args.paths, assume_evs=assume_evs,
                          max_turns=args.max_turns,
                          hp_tolerance=args.hp_tolerance)
    print("[sim] summary " + json.dumps(stats, ensure_ascii=False,
                                         sort_keys=True))
    return 0


if __name__ == "__main__":
    sys.exit(main())
