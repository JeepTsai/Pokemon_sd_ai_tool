#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""build_meta_team_pool.py — 從 OTS replay showteam 建構 meta 隊伍池。

用途：提供 Phase 2.5 可重現胜率評估用的多樣隊伍池（取代固定 Teams.A/B）。
輸出 `data/static/meta_teams_ots.json`：由 showteam 解析出的合法 6 隻配置，
以隊伍集合簽名去重；能力點數（EV/IV）依 OTS 契約未知，沿用 replay_to_sim
的 assume_evs=0 近似。

執行：python data/scripts/build_meta_team_pool.py [replay.jsonl.gz ...]
"""
from __future__ import annotations

import argparse
import glob
import json
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.abspath(os.path.join(HERE, os.pardir, os.pardir))
if HERE not in sys.path:
    sys.path.insert(0, HERE)
if REPO not in sys.path:
    sys.path.insert(0, REPO)

import parse_replay as pr  # noqa: E402
import replay_to_sim as r2s  # noqa: E402

OUT_PATH = os.path.join(REPO, "data", "static", "meta_teams_ots.json")


def _set_sig(s: dict) -> tuple:
    return (
        str(s.get("species", "")),
        str(s.get("item") or ""),
        str(s.get("ability") or ""),
        tuple(sorted(str(m) for m in (s.get("moves") or []))),
        str(s.get("nature") or ""),
    )


def main(argv=None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("paths", nargs="*",
                    help="replay *.jsonl.gz（預設 data/raw/replays/*.gz）")
    ap.add_argument("--out", default=OUT_PATH)
    args = ap.parse_args(argv)
    paths = args.paths or sorted(glob.glob(os.path.join(
        REPO, "data", "raw", "replays", "*.jsonl.gz")))
    tables = r2s.StaticTables()
    seen = set()
    teams_out = []
    n_records = 0
    n_ots = 0
    for path in paths:
        with open(path, "rb") as fp:
            import gzip
            # 依副檔名判斷是否 gzip
            if path.endswith(".gz"):
                fp.close()
                fp = gzip.open(path, "rb")
            with fp:
                for line in fp:
                    if isinstance(line, bytes):
                        line = line.decode("utf-8")
                    if not line.strip():
                        continue
                    try:
                        rec = json.loads(line)
                    except ValueError:
                        continue
                    n_records += 1
                    try:
                        parsed = pr.parse_replay_record(rec)
                    except Exception:
                        continue
                    showteam = parsed.get("showteam") or {}
                    if not (showteam.get("p1") and showteam.get("p2")):
                        continue
                    n_ots += 1
                    for side in ("p1", "p2"):
                        sets = showteam[side]
                        if len(sets) < 6:
                            continue
                        try:
                            team = r2s.team_from_sets(
                                sets, tables, assume_evs=(0,) * 6)
                        except Exception:
                            continue
                        mons = []
                        sig = []
                        ok = True
                        for s, cfg in zip(sets, team):
                            if int(cfg.species_id) <= 0:
                                ok = False
                                break
                            moves = [int(x) for x in cfg.moves if int(x) > 0]
                            if not moves:
                                ok = False
                                break
                            sig.append(_set_sig(s))
                            mons.append({
                                "species_id": int(cfg.species_id),
                                "forme_id": int(cfg.forme_id),
                                "item_id": int(cfg.item_id),
                                "ability_id": int(cfg.ability_id),
                                "moves": moves,
                                "level": int(cfg.level),
                                "evs": [int(x) for x in cfg.evs],
                                "ivs": [int(x) for x in cfg.ivs],
                                "nature_id": int(cfg.nature_id),
                                "tera_type": int(cfg.tera_type),
                                "happiness": int(cfg.happiness),
                                "gender": int(cfg.gender),
                            })
                        if not ok or len(mons) != 6:
                            continue
                        team_sig = tuple(sorted(sig))
                        if team_sig in seen:
                            continue
                        seen.add(team_sig)
                        teams_out.append(mons)
    payload = {
        "format": "meta_team_pool_v1",
        "source_records": n_records,
        "ots_records": n_ots,
        "n_teams": len(teams_out),
        "ev_note": "OTS showteam EV/IV unknown; assume EV 0 / IV 31 (replay_to_sim)",
        "teams": teams_out,
    }
    os.makedirs(os.path.dirname(os.path.abspath(args.out)), exist_ok=True)
    with open(args.out, "w", encoding="utf-8") as fp:
        json.dump(payload, fp, ensure_ascii=False, separators=(",", ":"))
    print(f"[meta_pool] records={n_records} ots={n_ots} "
          f"teams={len(teams_out)} out={args.out} "
          f"bytes={os.path.getsize(args.out)}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
