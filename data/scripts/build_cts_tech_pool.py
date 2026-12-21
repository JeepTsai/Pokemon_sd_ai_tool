#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""build_cts_tech_pool.py — 產生 CTS 資訊差 tech 評估隊伍池。

輸出 `data/static/cts_tech_teams_v1.json`（meta team pool 格式 + scenarios
名稱），含：
  - tech_wp_aj：Weakness Policy/Weak Armor Armarouge + Aqua Jet Primarina
    （Aqua Jet 先制打自己 Armarouge 觸發 Weakness Policy / Weak Armor）
  - control_no_aj：同隊但 Primarina 改 Calm Mind（無 Aqua Jet 對照）
  - tech_wp_aj_alt：Primarina 帶 Assault Vest + Aqua Jet 變體
其餘 4 隻採常見 meta 配置（Incineroar/Rillaboom/Urshifu/Amoonguss），
由 `replay_to_sim.team_from_sets` 轉為 MonConfig 並序列化（同 meta pool）。
"""
from __future__ import annotations

import json
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.abspath(os.path.join(HERE, os.pardir, os.pardir))
if HERE not in sys.path:
    sys.path.insert(0, HERE)
if REPO not in sys.path:
    sys.path.insert(0, REPO)

import replay_to_sim as r2s  # noqa: E402

OUT_PATH = os.path.join(REPO, "data", "static", "cts_tech_teams_v1.json")


def _set(species, item, ability, moves, nature=""):
    return {"species": species, "item": item, "ability": ability,
            "moves": moves, "nature": nature, "evs": None, "ivs": None,
            "level": 50, "tera_type": None, "gender": None}


META_POOL_PATH = os.path.join(REPO, "data", "static",
                              "meta_teams_ots.json")


def _pick_fillers(tables):
    """由既有合法 meta pool 取 4 隻合法隊友（避開 Armarouge/Primarina）。"""
    arm = tables.species_lookup("Armarouge")[0]
    prim = tables.species_lookup("Primarina")[0]
    with open(META_POOL_PATH, encoding="utf-8") as fp:
        teams = json.load(fp).get("teams") or []
    for team in teams:
        if len(team) != 6:
            continue
        sids = [int(m.get("species_id", 0)) for m in team]
        if arm in sids or prim in sids:
            continue
        if any(s <= 0 for s in sids):
            continue
        return [dict(m) for m in team[:4]]
    raise SystemExit("找不到合適 meta pool 隊友")


def _team(fillers, armarouge_item, armarouge_moves, prim_item,
          prim_ability, prim_moves, tables):
    arm_set = _set("Armarouge", armarouge_item, "Weak Armor",
                   armarouge_moves, "Modest")
    prim_set = _set("Primarina", prim_item, prim_ability, prim_moves,
                    "Modest")
    arm = _mon_to_dict(r2s.mon_config_from_set(
        arm_set, tables, assume_evs=(0,) * 6))
    prim = _mon_to_dict(r2s.mon_config_from_set(
        prim_set, tables, assume_evs=(0,) * 6))
    return [arm, prim] + fillers


def _scenarios(tables):
    fillers = _pick_fillers(tables)
    return [
        ("tech_wp_aj", _team(
            fillers, "Weakness Policy",
            ["Stored Power", "Armor Cannon", "Expanding Force", "Protect"],
            "Leftovers", "Torrent",
            ["Aqua Jet", "Hyper Voice", "Moonblast", "Protect"], tables)),
        ("control_no_aj", _team(
            fillers, "Weakness Policy",
            ["Stored Power", "Armor Cannon", "Expanding Force", "Protect"],
            "Leftovers", "Torrent",
            ["Calm Mind", "Hyper Voice", "Moonblast", "Protect"], tables)),
        ("tech_wp_aj_av", _team(
            fillers, "Weakness Policy",
            ["Stored Power", "Armor Cannon", "Expanding Force", "Protect"],
            "Assault Vest", "Torrent",
            ["Aqua Jet", "Hyper Voice", "Moonblast", "Surf"], tables)),
    ]


def _mon_to_dict(cfg) -> dict:
    return {
        "species_id": int(cfg.species_id),
        "forme_id": int(cfg.forme_id),
        "item_id": int(cfg.item_id),
        "ability_id": int(cfg.ability_id),
        "moves": [int(x) for x in cfg.moves if int(x) > 0],
        "level": int(cfg.level),
        "evs": [int(x) for x in cfg.evs],
        "ivs": [int(x) for x in cfg.ivs],
        "nature_id": int(cfg.nature_id),
        "tera_type": int(cfg.tera_type),
        "happiness": int(cfg.happiness),
        "gender": int(cfg.gender),
    }


def main() -> int:
    tables = r2s.StaticTables()
    scenarios = []
    for name, team in _scenarios(tables):
        mons = [dict(m) for m in team]
        if len(mons) != 6 or any(int(m["species_id"]) <= 0 for m in mons):
            raise SystemExit(f"{name} team invalid")
        scenarios.append({"name": name, "team": mons})
    payload = {
        "format": "cts_tech_pool_v1",
        "note": "CTS hidden-info tech scenarios for evaluation (generated)",
        "teams": [s["team"] for s in scenarios],
        "scenarios": [{"name": s["name"]} for s in scenarios],
    }
    os.makedirs(os.path.dirname(os.path.abspath(OUT_PATH)), exist_ok=True)
    with open(OUT_PATH, "w", encoding="utf-8") as fp:
        json.dump(payload, fp, ensure_ascii=False, separators=(",", ":"))
    print(f"[cts_tech_pool] scenarios={len(scenarios)} out={OUT_PATH} "
          f"bytes={os.path.getsize(OUT_PATH)}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
