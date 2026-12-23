#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""play.py — Showdown 天梯客戶端 CLI（v49a_e2 ONNX + obs_blend）。

用法範例（正式天梯需設定 PS_USERNAME / PS_PASSWORD 環境變數）：
  $env:PS_USERNAME = "YourName"
  $env:PS_PASSWORD = "..."
  python deploy/showdown/play.py ^
      --onnx "C:\\Users\\jepk0\\AppData\\Local\\Temp\\opencode\\kaggle_export\\output_v49\\v49a_e2.onnx" ^
      --format gen9championsvgc2026regmd --team-index 0 --games 1 ^
      --out data/raw/showdown_live/live_run1.jsonl --verbose

常用選項：
  --pool data/static/meta_teams_ots.json  隊伍池（6 隻 MonConfig JSON）
  --team-index 0                          使用隊伍池第 N 隊
  --team-order 1234                       團隊預覽順序覆寫（1-based，前二先發）
  --target-mode obs_blend --damage-weight 1.0
  --dry-run                               只接收/決策不送 /choose（除錯）
"""
from __future__ import annotations

import argparse
import asyncio
import json
import os
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.abspath(os.path.join(HERE, os.pardir, os.pardir))
for _p in (REPO, HERE, os.path.join(REPO, "data", "scripts"),
           os.path.join(REPO, "deploy", "inference")):
    if _p not in sys.path:
        sys.path.insert(0, _p)

from bindings import Sim  # noqa: E402
from client import LiveAgent, ShowdownClient, WEBSOCKET_URL  # noqa: E402
from policy import OnnxPolicy  # noqa: E402
from team import (StaticNames, assign_ev_spreads,  # noqa: E402
                  meta_team_to_sets, team_to_packed)


def _load_env_file(path: str) -> None:
    if not os.path.isfile(path):
        return
    with open(path, encoding="utf-8-sig") as fp:
        for raw in fp:
            line = raw.strip()
            if not line or line.startswith("#") or "=" not in line:
                continue
            k, v = line.split("=", 1)
            k, v = k.strip(), v.strip().strip('"').strip("'")
            if k and k not in os.environ:
                os.environ[k] = v
import replay_to_sim as r2s  # noqa: E402


def _load_search_config(value):
    """Load a --shallow-search-config value: JSON file path or JSON string."""
    if not value:
        return None
    if os.path.isfile(value):
        with open(value, encoding="utf-8") as fp:
            return json.load(fp)
    return json.loads(value)


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description="Showdown live ladder client")
    ap.add_argument("--onnx", required=True,
                    help="v32 ONNX 路徑（含 move_damage 輸入）")
    ap.add_argument("--format", default="gen9championsvgc2026regmd")
    ap.add_argument("--format-title", default="")
    ap.add_argument("--pool", default=os.path.join(
        REPO, "data", "static", "meta_teams_ots.json"))
    ap.add_argument("--team-index", type=int, default=0)
    ap.add_argument("--team-json", default=None,
                    help="自訂 team JSON（list of MonConfig dict）；優先於 --pool")
    ap.add_argument("--team-order", default=None,
                    help="團隊預覽覆寫，如 1234（前二先發）")
    ap.add_argument("--preview-mode", default="heur",
                    choices=("heur", "sim"),
                    help="team preview: heur (default) or sim (C-sim "
                         "rollout search when OTS showteam available)")
    ap.add_argument("--shallow-search-config", default=None,
                    help="optional JSON/file SearchConfig to enable rollout "
                         "shallow search for live OTS decisions")
    ap.add_argument("--username", default=os.environ.get("PS_USERNAME"))
    ap.add_argument("--password", default=os.environ.get("PS_PASSWORD"))
    ap.add_argument("--guest", action="store_true",
                    help="強制以 Guest 連線（忽略 .env.showdown；本地測試用）")
    ap.add_argument("--games", type=int, default=1)
    ap.add_argument("--out", default=None,
                    help="輸出 JSONL 路徑（預設 data/raw/showdown_live/live_<ts>.jsonl）")
    ap.add_argument("--target-mode", default="obs_blend",
                    choices=("model", "obs_blend", "damage", "blend"))
    ap.add_argument("--damage-weight", type=float, default=1.0)
    ap.add_argument("--switch-bias", type=float, default=0.0)
    ap.add_argument("--mega-mode", default="prior",
                    choices=("off", "always", "head", "prior", "action"),
                    help="Mega 時機：prior=招式條件式先驗（預設）；"
                         "action=action-conditioned mega head（v33）；"
                         "head=mega head logit>門檻；always 僅診斷用")
    ap.add_argument("--mega-threshold", type=float, default=-2.0)
    ap.add_argument("--mega-prob-threshold", type=float, default=0.5)
    ap.add_argument("--search-timeout", type=float, default=300.0)
    ap.add_argument("--seed", type=int, default=42)
    ap.add_argument("--ws-url", default=WEBSOCKET_URL)
    ap.add_argument("--dry-run", action="store_true")
    ap.add_argument("--verbose", action="store_true")
    ap.add_argument("--quiet", action="store_true")
    args = ap.parse_args(argv)
    try:
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    except AttributeError:
        pass
    if args.guest:
        args.username = None
        args.password = None
    elif not args.username or not args.password:
        _load_env_file(os.path.join(REPO, ".env.showdown"))
        args.username = args.username or os.environ.get("PS_USERNAME")
        args.password = args.password or os.environ.get("PS_PASSWORD")

    if args.team_json:
        with open(args.team_json, encoding="utf-8") as fp:
            team_data = json.load(fp)
        if isinstance(team_data, dict):
            team_data = team_data.get("team") or team_data.get("teams", [None])[0]
    else:
        with open(args.pool, encoding="utf-8") as fp:
            pool = json.load(fp)["teams"]
        if not (0 <= args.team_index < len(pool)):
            raise SystemExit(f"team-index out of range 0..{len(pool) - 1}")
        team_data = pool[args.team_index]
    if not isinstance(team_data, list) or len(team_data) < 4:
        raise SystemExit("team JSON 必須是 6 隻 MonConfig 的 list")

    names = StaticNames()
    # 天梯隊伍用合法 EV 配點（meta pool EV=0 僅為 OTS 未公開近似）
    team_data = assign_ev_spreads(team_data, names)
    packed = team_to_packed(team_data, names)
    our_sets = meta_team_to_sets(team_data, names)
    order = None
    if args.team_order:
        order = [int(ch) - 1 for ch in args.team_order
                 if ch.isdigit()]
        if not order:
            raise SystemExit("--team-order 需為數字字串，如 1234")
    out_path = args.out
    if not out_path:
        ts = time.strftime("%Y%m%d_%H%M%S")
        out_path = os.path.join(REPO, "data", "raw", "showdown_live",
                                f"live_{ts}.jsonl")
    print(f"[play] format={args.format} team={len(team_data)} "
          f"packed={packed[:90]}... out={out_path}", flush=True)
    if not args.username or not args.password:
        print("[play] WARN: PS_USERNAME/PS_PASSWORD not set -> guest mode; "
              "ranked ladder needs registered login", flush=True)

    tables = r2s.StaticTables()
    search_cfg = _load_search_config(args.shallow_search_config)
    with Sim() as sim:
        policy = OnnxPolicy(
            [args.onnx], is_ots=True, target_mode=args.target_mode,
            damage_weight=args.damage_weight, switch_bias=args.switch_bias,
            greedy=True, joint_search=False, mega_mode=args.mega_mode,
            mega_threshold=args.mega_threshold,
            mega_prob_threshold=args.mega_prob_threshold)
        agent = LiveAgent(sim, tables, names, policy, team_data,
                          team_order=order, seed=args.seed,
                          our_sets=our_sets,
                          preview_search=(args.preview_mode == "sim"),
                          shallow_search_config=search_cfg)
        client = ShowdownClient(
            agent, packed, args.format, username=args.username,
            password=args.password, games=args.games, out_path=out_path,
            websocket_url=args.ws_url, search_timeout=args.search_timeout,
            verbose=(not args.quiet) or args.verbose,
            dry_run=args.dry_run,
            team_order=args.team_order, format_title=args.format_title)
        rc = asyncio.run(client.run())
    return rc


if __name__ == "__main__":
    raise SystemExit(main())
