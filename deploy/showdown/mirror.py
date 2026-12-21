#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""mirror.py — 從即時 Showdown 戰鬥 log 重建 C 模擬器狀態（OTS 鏡像）。

作法：每回合需要決策時，把目前收集到的 battle room 協定行丟進
`parse_replay.parse_log` + `replay_to_sim.simulate_replay(resync=True,
hp_tolerance=100)`，重建至當前回合開頭的近似狀態，再交給 C 模擬器
`sim.encode`／`move_damage_features` 產生模型輸入。

與訓練資料（build_bc_dataset.py）使用同一條重建管徑，確保 OTS 觀測分佈
一致（EV 全 0、resync 以 log HP 對齊 active、pivot 置換近似）。
"""
from __future__ import annotations

import os
import sys
import zlib

REPO = os.path.abspath(os.path.join(os.path.dirname(__file__),
                                    os.pardir, os.pardir))
for _p in (REPO, os.path.join(REPO, "data", "scripts")):
    if _p not in sys.path:
        sys.path.insert(0, _p)

import parse_replay as pr  # noqa: E402
import replay_to_sim as r2s  # noqa: E402

# 不進 replay log（live battle 專用或介面訊息）
_SKIP_PREFIXES = (
    "|request|", "|error|", "|init|", "|title|", "|updatesearch|",
    "|pm|", "|popup|", "|challstr|", "|updateuser|", "|queryresponse|",
    "|uhtml|", "|uhtmlchange|", "|html|", "|notify|", "|usercount|",
)


def filter_sim_lines(lines) -> list[str]:
    out = []
    for line in lines:
        if not line:
            continue
        if line.startswith(_SKIP_PREFIXES):
            continue
        out.append(line)
    return out


def log_turn_number(lines) -> int:
    """目前 log 最後一個 `|turn|N` 的 N（沒有則 0）。"""
    turn = 0
    for line in lines:
        if line.startswith("|turn|"):
            try:
                turn = int(line.split("|")[2])
            except (IndexError, ValueError):
                pass
    return turn


def build_mirror_state(sim, tables: r2s.StaticTables, battle_id: str,
                       lines, max_turns: int = 0,
                       cts_our_sets=None, our_side_key: str | None = None):
    """重建當前決策點狀態。

    回傳 dict：state, report, parsed, turn, ok, is_ots。
    `lines` 為 battle room 目前累積的所有協定行（含 |request| 也可，
    內部會過濾）。決策點呼叫時 log 最後應停在 `|turn|N` 或 `|request|`；
    尚未開始行動的空 turn N 會被剪掉，state 即為 N 回合開始前。

    若對手未同意 OTS（log 無 showteam），改走 CTS 重建：對手用 poke＋已
    揭露招式組隊，我方以 `cts_our_sets`（自己的完整配置）覆寫，並回傳
    `is_ots=False` 讓 policy 改用 CTS 觀測遮罩。
    """
    clean = filter_sim_lines(lines)
    text = "\n".join(clean)
    parsed = pr.parse_log(text)
    has_showteam = bool(
        parsed.get("ots")
        and parsed.get("showteam", {}).get("p1")
        and parsed.get("showteam", {}).get("p2"))
    turns = list(parsed.get("turns") or [])
    while turns and not turns[-1].get("actions") and not turns[-1].get("events"):
        turns.pop()
    parsed["turns"] = turns
    seed = zlib.crc32(str(battle_id).encode("utf-8")) & 0xFFFFFFFF
    sets_override = None
    if (not has_showteam) and cts_our_sets and our_side_key:
        sets_override = {our_side_key: cts_our_sets}
    report = r2s.simulate_replay(
        parsed, sim, tables, assume_evs=(0, 0, 0, 0, 0, 0),
        seed=seed, keep_state=True, max_turns=max_turns,
        hp_tolerance=100, resync=True, live_prefix=True,
        sets_override=sets_override)
    state = report.get("state")
    turn = log_turn_number(lines)
    sim_turns = len(turns)
    ok = bool(
        state is not None
        and report.get("status") in ("ok", "stopped")
        and report.get("turns_simulated", 0) == sim_turns
        and int(state.turn) == max(1, turn)
        and int(state.phase) == 1
        and int(state.game_over) == 0
    )
    return {
        "state": state,
        "report": report,
        "parsed": parsed,
        "turn": turn,
        "sim_turns": sim_turns,
        "is_ots": has_showteam,
        "ok": ok,
    }
