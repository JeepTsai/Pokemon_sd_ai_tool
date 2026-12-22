#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""parse_replay.py — Showdown Replay log 解析器（Phase 2 BC 資料管線第二步）

輸入 = crawl_replays.py 落盤之原始 replay record（含 log 字串）；
輸出 = 結構化遊戲紀錄（dict，可 JSON 序列化）：
  - 雙方 player / poke / showteam（OTS 有 packed team；CTS 只有 poke 物種）
  - leads（開局上場）
  - turns[]：每回合有序 actions（move/switch/mega/tera/cant）＋原始 events
  - replacements[]：回合間擊倒替換（非玩家當回合選擇）
  - winner（p1/p2/None）

log 語法權威 = Showdown sim/battle.ts 之 `add(...)` 輸出（replay log）。
判定規則（與 Showdown 回合日誌語意對齊）：
  - `|turn|N` 開啟第 N 回合；`|upkeep` 為回合末。
  - 回合內、且在 `upkeep` 之前且尚未出現任何 move 的 `|switch|` =
    主動換人（switch action order 103 < move order 200，故必早於招式）；
    其餘 switch（upkeep 後／已有 move 後）= 擊倒強制替換。
  - `|turn|1` 之前（`|start` 後）的 switch = 開局 leads。
  - `|-mega|` / `|-terastallize|` 記為獨立 action（消費端可據同回合同
    (side,pos) 將其附掛到該寶可夢的 move/switch 選擇上）。
  - `|showteam|` packed 格式 = sim/teams.ts pack()／unpack() 1:1 鏡像；
    ⚠ OTS showteam 由 battle.ts 刻意把 evs/ivs 設 null（隊伍表不公開
    能力點數）——解析結果 evs/ivs 為 None 代表未公開，不是 0。

CLI（統計驗證）：
  python data/scripts/parse_replay.py data/raw/replays/*.gz
"""
from __future__ import annotations

import argparse
import gzip
import json
import os
import re
import sys
import unicodedata
from typing import Iterable, Optional

# 不進入結構化輸出的雜訊/介面指令（replay log 內非戰鬥語意行）
_NOISE_CMDS = {
    "", "t:", "inactive", "j", "l", "c", "raw", "html", "uhtml",
    "uhtmlchange", "message", "chat", "bigerror", "pm", "sent", "error",
    "timer", "askreg", "formats", "seed", "debug",
}
_HEADER_CMDS = {
    "player", "gen", "tier", "rated", "rule", "clearpoke", "poke",
    "teampreview", "showteam", "start", "gametype", "version",
}
_NOISE_KEYS = {"password"}


def to_id(text: str) -> str:
    """Showdown toID 近似：NFKD 去重音、小寫、只留英數。"""
    if not text:
        return ""
    norm = unicodedata.normalize("NFKD", text)
    norm = "".join(ch for ch in norm if not unicodedata.combining(ch))
    return re.sub(r"[^a-z0-9]+", "", norm.lower())


def parse_ident(token: str) -> Optional[dict]:
    """`p1a: Nickname` → {side, pos, name}；`p1: Nick` → pos=None。"""
    if not token or ": " not in token:
        return None
    head, name = token.split(": ", 1)
    m = re.match(r"^p([12])([ab])?$", head)
    if not m:
        return None
    return {"side": f"p{m.group(1)}", "pos": m.group(2), "name": name}


def parse_details(details: str) -> dict:
    """`Species-Mega, L50, M` → {species, level, gender, shiny}。"""
    parts = [p.strip() for p in details.split(",")]
    out = {"species": parts[0] if parts else "", "level": None,
           "gender": None, "shiny": False}
    for tok in parts[1:]:
        if tok == "shiny":
            out["shiny"] = True
        elif tok in ("M", "F"):
            out["gender"] = tok
        elif tok.startswith("L") and tok[1:].isdigit():
            out["level"] = int(tok[1:])
    return out


def unpack_showteam(packed: str) -> list:
    """sim/teams.ts unpack() 鏡像（OTS showteam packed team）。"""
    if not packed:
        return []
    team = []
    for raw_set in packed.split("]"):
        if not raw_set:
            continue
        f = raw_set.split("|")
        if len(f) < 8:
            continue
        name = f[0]
        species = f[1] or name
        item = f[2]
        ability = f[3]
        moves = [m for m in f[4].split(",") if m] if f[4] else []
        nature = f[5]
        evs = None
        if len(f) > 6 and f[6] != "":
            vals = f[6].split(",")
            evs = [int(v) if v.strip() else 0 for v in vals[:6]]
            evs += [0] * (6 - len(evs))
        gender = f[7] if len(f) > 7 and f[7] else None
        ivs = None
        if len(f) > 8 and f[8] != "":
            vals = f[8].split(",")
            ivs = [int(v) if v.strip() else 31 for v in vals[:6]]
            ivs += [31] * (6 - len(ivs))
        shiny = bool(len(f) > 9 and f[9])
        level = 100
        if len(f) > 10 and f[10].strip():
            level = int(f[10])
        happiness = 255
        hp_type = ""
        pokeball = ""
        gigantamax = False
        dynamax_level = 10
        tera_type = None
        if len(f) > 11 and f[11] != "":
            misc = f[11].split(",", 6)
            if len(misc) > 0:
                happiness = int(misc[0]) if misc[0] else 255
            if len(misc) > 1:
                hp_type = misc[1] or ""
            if len(misc) > 2:
                pokeball = misc[2] or ""
            if len(misc) > 3:
                gigantamax = bool(misc[3])
            if len(misc) > 4:
                dynamax_level = int(misc[4]) if misc[4] else 10
            if len(misc) > 5:
                tera_type = misc[5] or None
        team.append({
            "name": name,
            "species": species,
            "species_id": to_id(species),
            "item": item,
            "item_id": to_id(item),
            "ability": ability,
            "ability_id": to_id(ability),
            "moves": moves,
            "move_ids": [to_id(m) for m in moves],
            "nature": nature,
            "evs": evs,
            "ivs": ivs,
            "gender": gender,
            "shiny": shiny,
            "level": level,
            "happiness": happiness,
            "hp_type": hp_type,
            "pokeball": pokeball,
            "gigantamax": gigantamax,
            "dynamax_level": dynamax_level,
            "tera_type": tera_type,
        })
    return team


def _split_line(line: str) -> Optional[list]:
    """`|cmd|a|b` → ["cmd","a","b"]；非 log 行回 None。"""
    if not line or not line.startswith("|"):
        return None
    return line[1:].split("|")


def _event_of(args: list) -> Optional[str]:
    """回傳事件中的 `[of] p1a: X` ident（無則 None）。"""
    for a in args:
        if isinstance(a, str) and a.startswith("[of] "):
            return a[5:]
    return None


def _event_from(args: list, tag: str) -> Optional[str]:
    """回傳事件中的 `[from] <tag>: X` 值（無則 None）。"""
    prefix = f"[from] {tag}: "
    for a in args:
        if isinstance(a, str) and a.startswith(prefix):
            return a[len(prefix):]
    return None


def parse_log(log: str) -> dict:
    out = {
        "gen": None,
        "tier": None,
        "gametype": None,
        "rated": False,
        "players": {},
        "poke": {"p1": [], "p2": []},
        "showteam": {"p1": [], "p2": []},
        "ots": False,
        "winner": None,
        "leads": [],
        "turns": [],
        "replacements": [],
        "pre_turn_events": [],
        "reveal_events": [],
    }
    turn_entries = {}
    cur_turn = 0
    started = False
    saw_upkeep = False
    saw_move = False
    pending_move_act = None
    cur_events = out["pre_turn_events"]

    # 揭露追蹤（CTS 資料源）：把 log 事件中的招式/道具/特性/太晶揭露依
    # 「當下 active slot 的物種」歸戶，供 replay_to_sim 建 CTS 隊伍與
    # 逐回合 revealed_moves 遮罩。active_species 由 switch/drag/replace/
    # detailschange 維護（Mega 形態以 species_id 回查，見 replay_to_sim）。
    active_species = {}
    # Ally Switch / |swap| swaps active positions mid-turn; map current log
    # position back to the pre-turn slot used by action choices and the C sim.
    pre_slot = {"p1": {"a": "a", "b": "b"}, "p2": {"a": "a", "b": "b"}}
    # 每個 slot 目前 active 來源紀錄（leads / switch action / replacement）
    # 與該來源開始後的 reveal_events 索引；Illusion 的 `|replace|` 揭露
    # 真實物種時，把整段揭露改歸戶到真實物種並改寫來源 species。
    active_src = {}
    slot_reveal_idx = {}
    # slot 變身目標物種（`|-transform|user|target`）：變身期間招式與特性
    # 揭露實際屬於複製來的目標（例如 Ditto 用 Earthquake），歸戶到目標
    # 物種避免污染 Ditto 基礎配置；道具/太晶仍歸 Ditto 本人。
    slot_transform_target = {}

    def _set_active_slot(key: tuple, species: str, src: dict) -> None:
        active_species[key] = species
        active_src[key] = src
        slot_reveal_idx[key] = []
        slot_transform_target.pop(key, None)

    def _reveal(kind: str, ident: Optional[str], value: Optional[str]) -> None:
        if not ident or not value:
            return
        d = parse_ident(ident)
        if not d or not d.get("pos"):
            return
        key = (d["side"], d["pos"])
        species = active_species.get(key)
        out_side = d["side"]
        if kind in ("move", "ability") and key in slot_transform_target:
            out_side, species = slot_transform_target[key]
        if not species:
            return
        out["reveal_events"].append({
            "turn": cur_turn if started else 0,
            "side": out_side,
            "species": species,
            "kind": kind,
            "value": value,
        })
        slot_reveal_idx.setdefault(key, []).append(
            len(out["reveal_events"]) - 1)

    def _scan_reveal(ev: list) -> None:
        """單一 parsed event → reveal_events（Showdown 揭露語意）。

        招式只從 `|move|` 與 `|-prepare|` 收集：`-activate/-start/
        -singleturn` 的 `move: X` 是 volatile/場地/效果名（Magma Storm
        陷阱、Psychic Terrain 免疫、通用的 Protect、Psychic Noise 的
        Heal Block），常不屬於 args[0] 也不一定是招式，略過避免誤記。
        """
        if not ev:
            return
        cmd = ev[0]
        args = ev[1:]
        if not args:
            return
        if cmd in ("switch", "drag", "replace", "detailschange"):
            d = parse_ident(args[0])
            if d and d.get("pos") and len(args) > 1:
                det = parse_details(args[1])
                active_species[(d["side"], d["pos"])] = det["species"]
            return
        if cmd == "move" or cmd == "-prepare":
            if len(args) >= 2:
                _reveal("move", args[0], args[1])
            return
        if cmd == "-activate":
            # `ability: Commander` / `item: Focus Sash`（[of] 是搭檔或來源，
            # 不是擁有者）；move: 見上方註解，不揭露。
            if len(args) >= 2:
                if args[1].startswith("ability: "):
                    _reveal("ability", args[0], args[1][9:])
                elif args[1].startswith("item: "):
                    _reveal("item", args[0], args[1][6:])
            return
        if cmd == "-ability":
            # 一般：args[1] = 擁有者能力。Trace 的 [from] ability: Trace
            # 才是本身能力（args[1] 是複製到的新能力）；Worry Seed 等
            # 改寫型則 args[2] 為原能力（args[1] 是新能力）。
            if len(args) < 2:
                return
            from_ability = _event_from(args, "ability")
            if from_ability:
                ability = from_ability
            elif _event_from(args, "move") and len(args) >= 3:
                ability = args[2]
            else:
                ability = args[1]
            _reveal("ability", args[0], ability)
            return
        if cmd == "-terastallize":
            if len(args) >= 2:
                _reveal("tera", args[0], args[1])
            return
        if cmd == "-mega":
            # `-mega|p1a: Gengar|Gengar|Gengarite` → 道具（Mega 石）
            if len(args) >= 3:
                _reveal("item", args[0], args[2])
            return
        # ---- 以下事件可能同時帶 [from] ability/item，先處理專屬欄位再
        #     fallthrough 到通用 [from] 掃描（不可提早 return 漏記）----
        if cmd == "-start":
            if len(args) >= 2 and args[1].startswith("ability: "):
                _reveal("ability", args[0], args[1][9:])
        elif cmd == "cant":
            # `cant|p1b: Farigiraf|ability: Armor Tail|Fake Out|[of] 攻擊者`
            if len(args) >= 2 and args[1].startswith("ability: "):
                _reveal("ability", args[0], args[1][9:])
        elif cmd == "-block":
            # `-block|p1a: Whimsicott|ability: Flower Veil|[of] 擁有者`
            if len(args) >= 2 and args[1].startswith("ability: "):
                _reveal("ability", _event_of(args) or args[0], args[1][9:])
        elif cmd in ("-enditem", "-item"):
            if len(args) >= 2:
                _reveal("item", args[0], args[1])
        item = _event_from(args, "item")
        if item:
            _reveal("item", _event_of(args) or args[0], item)
        ability = _event_from(args, "ability")
        if ability:
            _reveal("ability", _event_of(args) or args[0], ability)

    def ensure_turn(n: int):
        ent = turn_entries.get(n)
        if ent is None:
            ent = {"turn": n, "actions": [], "events": []}
            turn_entries[n] = ent
        return ent

    for line in log.splitlines():
        # showteam 的 packed team 本身含 '|'——必須只切前 3 個分隔符
        if line.startswith("|showteam|"):
            sp = line.split("|", 3)
            if len(sp) == 4 and sp[2] in out["showteam"]:
                out["showteam"][sp[2]] = unpack_showteam(sp[3])
                out["ots"] = True
            continue
        parts = _split_line(line)
        if parts is None:
            continue
        cmd = parts[0]
        if cmd in _NOISE_CMDS:
            continue
        args = parts[1:]

        if cmd == "player":
            if len(args) >= 2:
                side = args[0]
                rating = None
                if len(args) >= 4 and args[3].strip():
                    try:
                        rating = float(args[3])
                    except ValueError:
                        rating = None
                out["players"][side] = {
                    "name": args[1],
                    "avatar": args[2] if len(args) > 2 else "",
                    "rating": rating,
                }
            continue
        if cmd == "gen":
            if args and args[0].isdigit():
                out["gen"] = int(args[0])
            continue
        if cmd == "tier":
            out["tier"] = args[0] if args else None
            continue
        if cmd == "gametype":
            out["gametype"] = args[0] if args else None
            continue
        if cmd == "rated":
            out["rated"] = True
            continue
        if cmd == "poke":
            if len(args) >= 2 and args[0] in out["poke"]:
                d = parse_details(args[1])
                out["poke"][args[0]].append(d)
            continue
        if cmd == "start":
            started = True
            continue
        if cmd == "turn":
            if args and args[0].isdigit():
                cur_turn = int(args[0])
                ent = ensure_turn(cur_turn)
                cur_events = ent["events"]
                saw_upkeep = False
                saw_move = False
                pending_move_act = None
                pre_slot = {"p1": {"a": "a", "b": "b"},
                            "p2": {"a": "a", "b": "b"}}
            continue
        if cmd == "upkeep":
            saw_upkeep = True
            if cur_turn:
                cur_events.append(["upkeep"])
            continue
        if cmd == "win":
            name = args[0] if args else ""
            p1 = out["players"].get("p1", {}).get("name")
            p2 = out["players"].get("p2", {}).get("name")
            if name and name == p1:
                out["winner"] = "p1"
            elif name and name == p2:
                out["winner"] = "p2"
            else:
                out["winner"] = None
            continue
        if cmd == "tie":
            out["winner"] = None
            continue
        if cmd in _HEADER_CMDS:
            continue

        # ---- 戰鬥事件（-damage/-boost/... 及 move/switch/faint/...）----
        ev = [cmd] + args
        if cur_turn and started:
            cur_events.append(ev)
        else:
            out["pre_turn_events"].append(ev)
        _scan_reveal(ev)

        if cmd == "swap":
            ident = parse_ident(args[0]) if args else None
            if ident and ident.get("pos") and len(args) > 1:
                side = ident["side"]
                cur = ident["pos"]
                try:
                    idx = int(args[1])
                except (TypeError, ValueError):
                    idx = None
                tgt = "a" if idx == 0 else ("b" if idx == 1 else None)
                if tgt:
                    for dct in (active_species, active_src, slot_reveal_idx,
                                slot_transform_target):
                        k1 = (side, cur)
                        k2 = (side, tgt)
                        sentinel = object()
                        v1 = dct.get(k1, sentinel)
                        v2 = dct.get(k2, sentinel)
                        if v2 is sentinel:
                            dct.pop(k1, None)
                        else:
                            dct[k1] = v2
                        if v1 is sentinel:
                            dct.pop(k2, None)
                        else:
                            dct[k2] = v1
                    ps = pre_slot.get(side, {})
                    if cur in ps and tgt in ps:
                        ps[cur], ps[tgt] = ps[tgt], ps[cur]
            continue

        if cmd in ("switch", "drag"):
            ident = parse_ident(args[0]) if args else None
            if not ident:
                continue
            details = parse_details(args[1]) if len(args) > 1 else \
                parse_details("")
            sw = {
                "side": ident["side"],
                "pos": ident["pos"],
                "actor": args[0],
                "switch_to": args[0],
                "name": ident["name"],
                "species": details["species"],
                "details": args[1] if len(args) > 1 else "",
                "level": details["level"],
                "gender": details["gender"],
                "hp": args[2] if len(args) > 2 else None,
            }
            if cmd == "drag":
                # Dragon Tail / Roar 等強制換人（非擊倒、非我方樞紐招式）：
                # 以 pivot 替換近似（在該回合 step 後直接換 active）。
                if cur_turn and started:
                    rep = dict(sw)
                    rep["kind"] = "replace"
                    rep["after_turn"] = cur_turn
                    rep["pivot"] = True
                    if len(args) > 3 and args[3]:
                        rep["from"] = args[3]
                    out["replacements"].append(rep)
                    _set_active_slot((ident["side"], ident["pos"]),
                                     details["species"], rep)
                continue
            if not started or cur_turn == 0:
                out["leads"].append(sw)
                _set_active_slot((ident["side"], ident["pos"]),
                                 details["species"], sw)
            elif (not saw_upkeep and not saw_move
                  and cur_turn in turn_entries):
                act = dict(sw)
                act["kind"] = "switch"
                turn_entries[cur_turn]["actions"].append(act)
                _set_active_slot((ident["side"], ident["pos"]),
                                 details["species"], act)
            else:
                rep = dict(sw)
                rep["kind"] = "replace"
                rep["after_turn"] = cur_turn
                # 招式/道具/特性觸發的樞紐換人（Flip Turn/U-turn/Volt Switch/
                # Parting Shot 等，出現在本回合已有 move 後且未 upkeep）：
                # 原 active 並未擊倒。擊倒替換只發生在 upkeep 後（或下回合
                # 開始前）。
                rep["pivot"] = (not saw_upkeep and saw_move)
                if len(args) > 3 and args[3]:
                    rep["from"] = args[3]
                out["replacements"].append(rep)
                _set_active_slot((ident["side"], ident["pos"]),
                                 details["species"], rep)
            continue

        if cmd == "replace":
            # Showdown Illusion 破功：`|replace|p1a: Zoroark|Zoroark-Hisui,...`
            # 槽位真實物種其實一直是 details 物種（先前 switch/lead 記錄顯示
            # 的是被冒充者）。把該槽來源紀錄 species 改寫為真實物種，並把
            # 自上次進場以來歸戶到假冒者名下的 reveal 全部改歸戶真實物種。
            ident = parse_ident(args[0]) if args else None
            details = parse_details(args[1]) if len(args) > 1 else \
                parse_details("")
            if ident and ident.get("pos") and details["species"]:
                key = (ident["side"], ident["pos"])
                real_sp = details["species"]
                for idx in slot_reveal_idx.get(key, []):
                    out["reveal_events"][idx]["species"] = real_sp
                slot_reveal_idx[key] = []
                src = active_src.get(key)
                if src is not None:
                    src["species"] = real_sp
                    if len(args) > 1:
                        src["details"] = args[1]
                active_species[key] = real_sp
                slot_transform_target.pop(key, None)
            continue

        if cmd == "-transform":
            # Transform／Imposter：user 取得 target 當下物種的招式/特性；
            # `_scan_reveal` 已先把 `[from] ability: Imposter` 歸給 user
            # （變身前的基礎特性），這裡再標記後續 move/ability 歸戶 target。
            user = parse_ident(args[0]) if args else None
            target = parse_ident(args[1]) if len(args) > 1 else None
            if user and user.get("pos") and target and target.get("pos"):
                tkey = (target["side"], target["pos"])
                tgt_sp = active_species.get(tkey)
                if tgt_sp:
                    slot_transform_target[(user["side"], user["pos"])] = (
                        tkey[0], tgt_sp)
            continue

        if not cur_turn:
            continue
        ent = turn_entries[cur_turn]

        if cmd == "move":
            saw_move = True
            ident = parse_ident(args[0]) if args else None
            if not ident:
                continue
            # Called / triggered moves (Sleep Talk, Instruct, Magic Bounce,
            # Dancer, ...) are extra |move| events, not the chosen action for
            # that slot.  Keep them in events/reveal but do not append a second
            # action (which breaks build_choice / live mirror with
            # "duplicate action same slot").
            if any(a and a.startswith("[from]") for a in args[3:]):
                continue
            target = parse_ident(args[2]) if len(args) > 2 and args[2] else None
            pre_pos = pre_slot.get(ident["side"], {}).get(
                ident["pos"], ident["pos"])
            act = {
                "kind": "move",
                "side": ident["side"],
                "pos": pre_pos,
                "actor": args[0],
                "move": args[1] if len(args) > 1 else "",
                "move_id": to_id(args[1]) if len(args) > 1 else "",
                "target": args[2] if len(args) > 2 else None,
            }
            if target:
                # With native C-sim Ally Switch swapping active slots at
                # execution time, target positions in log are absolute slot
                # indices (targetLoc) at resolution; keep raw current pos so
                # both C-sim targeting and BC target labels use slot indices.
                # Actor positions still use pre_slot to map actions back to
                # the pre-turn slot index used by JointChoice.
                act["target_side"] = target["side"]
                act["target_pos"] = target["pos"]
            ent["actions"].append(act)
            pending_move_act = act if target is None else None
        elif cmd == "-anim":
            # 蓄力招首回合 `|move|...|Solar Beam||[still]` 無 target；
            # 目標記於隨後 `|-anim|actor|move|target`。
            if (pending_move_act is not None and len(args) >= 3
                    and args[0] == pending_move_act.get("actor")
                    and args[1] == pending_move_act.get("move")):
                tgt = parse_ident(args[2])
                if tgt:
                    pending_move_act["target"] = args[2]
                    pending_move_act["target_side"] = tgt["side"]
                    pending_move_act["target_pos"] = tgt["pos"]
                pending_move_act = None
        elif cmd == "-mega":
            ident = parse_ident(args[0]) if args else None
            if ident:
                ent["actions"].append({
                    "kind": "mega", "side": ident["side"],
                    "pos": pre_slot.get(ident["side"], {}).get(
                        ident["pos"], ident["pos"]),
                    "actor": args[0],
                    "species": args[1] if len(args) > 1 else None,
                    "item": args[2] if len(args) > 2 else None,
                })
        elif cmd == "-terastallize":
            ident = parse_ident(args[0]) if args else None
            if ident:
                ent["actions"].append({
                    "kind": "tera", "side": ident["side"],
                    "pos": pre_slot.get(ident["side"], {}).get(
                        ident["pos"], ident["pos"]),
                    "actor": args[0],
                    "tera_type": args[1] if len(args) > 1 else None,
                })
        elif cmd == "cant":
            ident = parse_ident(args[0]) if args else None
            if ident:
                ent["actions"].append({
                    "kind": "cant", "side": ident["side"],
                    "pos": pre_slot.get(ident["side"], {}).get(
                        ident["pos"], ident["pos"]),
                    "actor": args[0],
                    "reason": args[1] if len(args) > 1 else None,
                })

    out["turns"] = [turn_entries[k] for k in sorted(turn_entries)]
    return out


def parse_replay_record(record: dict) -> dict:
    """crawl_replays.py 落盤 record → 結構化遊戲紀錄。"""
    parsed = parse_log(record.get("log") or "")
    return {
        "replay_id": record.get("id"),
        "format": record.get("format") or record.get("formatid"),
        "formatid": record.get("formatid"),
        "rating": record.get("rating"),
        "uploadtime": record.get("uploadtime"),
        "seed_userid": record.get("seed_userid"),
        **parsed,
    }


def iter_replay_records(paths: Iterable[str]) -> Iterable[dict]:
    """讀取原始 replay 檔：.gz（JSONL 分塊）或 .json（單筆）。"""
    for path in paths:
        if path.endswith(".gz"):
            with gzip.open(path, "rt", encoding="utf-8") as fp:
                for line in fp:
                    if line.strip():
                        yield json.loads(line)
        else:
            with open(path, "r", encoding="utf-8") as fp:
                data = json.load(fp)
            if isinstance(data, list):
                for rec in data:
                    yield rec
            else:
                yield data


def summarize(paths: Iterable[str]) -> dict:
    stats = {
        "games": 0, "ots": 0, "cts": 0, "turns": 0, "actions": 0,
        "replacements": 0, "errors": 0, "no_winner": 0,
    }
    errors = []
    for path in paths:
        try:
            records = list(iter_replay_records([path]))
        except Exception as exc:  # noqa: BLE001
            stats["errors"] += 1
            errors.append(f"{path}: read: {exc}")
            continue
        for rec in records:
            stats["games"] += 1
            try:
                p = parse_replay_record(rec)
            except Exception as exc:  # noqa: BLE001
                stats["errors"] += 1
                if len(errors) < 10:
                    errors.append(f"{rec.get('id')}: {exc}")
                continue
            if p["ots"]:
                stats["ots"] += 1
            else:
                stats["cts"] += 1
            stats["turns"] += len(p["turns"])
            stats["actions"] += sum(len(t["actions"]) for t in p["turns"])
            stats["replacements"] += len(p["replacements"])
            if p["winner"] is None:
                stats["no_winner"] += 1
    if errors:
        stats["error_samples"] = errors
    return stats


def main(argv: Optional[list] = None) -> int:
    try:
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    except AttributeError:
        pass
    ap = argparse.ArgumentParser(description="Showdown Replay log 解析器")
    ap.add_argument("paths", nargs="+", help=".gz JSONL 分塊或 .json replay")
    ap.add_argument("--dump-id", default=None,
                    help="輸出指定 replay_id 的完整解析 JSON")
    args = ap.parse_args(argv)
    if args.dump_id:
        for path in args.paths:
            for rec in iter_replay_records([path]):
                if rec.get("id") == args.dump_id:
                    print(json.dumps(parse_replay_record(rec),
                                     ensure_ascii=False, indent=1))
                    return 0
        print(f"[parse] 找不到 replay_id={args.dump_id}", file=sys.stderr)
        return 1
    print("[parse] summary " + json.dumps(summarize(args.paths),
                                           ensure_ascii=False, sort_keys=True))
    return 0


if __name__ == "__main__":
    sys.exit(main())
