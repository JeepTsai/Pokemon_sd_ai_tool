#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""client.py — Pokémon Showdown WebSocket 連線、登入、天梯搜尋與戰鬥房間。

支援：
- `wss://sim3.psim.us/showdown/websocket`（SockJS WebSocket 協議，純文字行）
- 註冊帳號登入：讀取 `PS_USERNAME`/`PS_PASSWORD` 或 CLI 參數，收到
  `|challstr|` 後 POST `https://play.pokemonshowdown.com/api/login` 取得
  assertion，送 `|/trn USER,0,ASSERTION`。未提供帳密時以 Guest 連線（僅供
  連線/除錯；正式天梯請用註冊帳號）。
- 天梯搜尋：`|/utm PACKED_TEAM` → `|/search FORMAT`；收到 battle room 建立
  `BattleSession`，逐行餵給 mirror/agent，送出 `/choose` 指令。
- 錯誤處理：`|error|` 時重送 `default` 安全後備（最多 2 次）；隊戰結束
  立即將完整 replay log 與 bot 決策 append 到 JSONL 檔（可直接餵
  `parse_replay`/`build_bc_dataset` 管線）。
"""
from __future__ import annotations

import asyncio
import json
import os
import sys
import time
import urllib.parse
import urllib.request

import numpy as np
import websockets

REPO = os.path.abspath(os.path.join(os.path.dirname(__file__),
                                    os.pardir, os.pardir))
for _p in (REPO, os.path.join(REPO, "data", "scripts"),
           os.path.join(REPO, "deploy", "inference"),
           os.path.join(REPO, "deploy", "expectimax")):
    if _p not in sys.path:
        sys.path.insert(0, _p)

import parse_replay as pr  # noqa: E402
import replay_to_sim as r2s  # noqa: E402
from agent import (choose_force_switch, choose_move_choice,  # noqa: E402
                   choose_team_preview)
from mirror import filter_sim_lines  # noqa: E402
from team import StaticNames, choose_team_order, team_to_packed  # noqa: E402
from policy import OnnxPolicy  # noqa: E402
from bindings import Sim  # noqa: E402

WEBSOCKET_URL = "wss://sim3.psim.us/showdown/websocket"
LOGIN_URL = "https://play.pokemonshowdown.com/api/login"


def _to_id(text) -> str:
    return pr.to_id(text or "")


def _http_login(username: str, password: str, challstr: str) -> str:
    """POST /api/login → assertion 字串。"""
    data = urllib.parse.urlencode({
        "name": username, "pass": password, "challstr": challstr,
    }).encode("utf-8")
    req = urllib.request.Request(
        LOGIN_URL, data=data,
        headers={"User-Agent": "PokemonSDAI/1.0"},
        method="POST")
    with urllib.request.urlopen(req, timeout=30) as resp:
        text = resp.read().decode("utf-8", errors="replace")
    if text.startswith("]"):
        text = text[1:]
    try:
        js = json.loads(text)
    except json.JSONDecodeError as exc:
        raise RuntimeError(f"login response parse failed: {text[:200]!r}") from exc
    if not js.get("assertion"):
        raise RuntimeError(f"login failed: {js}")
    return js["assertion"]


class LiveAgent:
    """跨戰鬥共用的模擬器／策略／表格與我方配置（side 由房內 request 決定）。"""

    def __init__(self, sim, tables, names, policy, our_team_dicts,
                 team_order=None, seed=42, our_sets=None,
                 preview_search=False, shallow_search_config=None):
        self.sim = sim
        self.tables = tables
        self.names = names
        self.policy = policy
        self.our_team_dicts = our_team_dicts
        self.team_order = list(team_order) if team_order else None
        self.our_sets = our_sets
        self.preview_search = bool(preview_search)
        self.rng = np.random.RandomState(int(seed))
        self.side = 0  # 每場戰鬥由 request.side.id 更新
        self.shallow_search_config = dict(shallow_search_config or {})
        self.searcher = None
        if self.shallow_search_config:
            from shallow_search import ShallowSearcher
            self.searcher = ShallowSearcher(policy,
                                            self.shallow_search_config)

    def get_search_health(self):
        if self.searcher is None:
            return {}
        return dict(self.searcher.health)


def _safe_search_health(agent) -> dict:
    getter = getattr(agent, "get_search_health", None)
    if not callable(getter):
        return {}
    try:
        return dict(getter() or {})
    except Exception:
        return {}


class BattleSession:
    def __init__(self, room_id: str, client: "ShowdownClient"):
        self.room_id = room_id
        self.client = client
        self.battle_id = (room_id[len("battle-"):]
                          if room_id.startswith("battle-") else room_id)
        self.lines: list[str] = []
        self.players: dict = {}
        self.our_side: int | None = None
        self.ended = False
        self.winner_name = None
        self.result = None  # win / loss / draw / None
        self.decisions: list[dict] = []
        self.last_rqid = None
        self.last_choice = None
        self.error_retries = 0
        self.start_time = time.time()
        self.last_activity = time.time()
        self.turn = 0
        self.request_count = 0
        self.ots_requested = False
        self.search_health_start = _safe_search_health(
            getattr(client, "agent", None))

    # ---- 訊息入口 -----------------------------------------------------
    def feed_lines(self, lines):
        self.last_activity = time.time()
        for line in lines:
            if not line:
                continue
            self.lines.append(line)
            if line.startswith("|player|"):
                parts = line.split("|")
                if len(parts) >= 3:
                    side = parts[2]
                    name = parts[3] if len(parts) > 3 else ""
                    rating = None
                    if len(parts) > 5 and parts[5].strip():
                        try:
                            rating = float(parts[5])
                        except ValueError:
                            rating = None
                    self.players[side] = {
                        "name": name,
                        "avatar": parts[4] if len(parts) > 4 else "",
                        "rating": rating,
                    }
                    if (_to_id(name) == _to_id(self.client.username)):
                        self.our_side = 0 if side == "p1" else 1
            elif line.startswith("|teampreview"):
                if not self.ots_requested:
                    self.ots_requested = True
                    self.client.send_room_cmd(
                        self.room_id, "/acceptopenteamsheets")
            elif line.startswith("|turn|"):
                try:
                    self.turn = int(line.split("|")[2])
                except (IndexError, ValueError):
                    pass
            elif line.startswith("|request|"):
                raw = line[len("|request|"):]
                try:
                    req = json.loads(raw)
                except json.JSONDecodeError:
                    continue
                if req.get("wait"):
                    continue
                if (req.get("teamPreview")
                        and not self.client.team_order_debug):
                    # Wait briefly for |showteam| lines (OTS) before choosing;
                    # otherwise the first preview request arrives before the
                    # server emits opponent team sheets and we fall back to
                    # |poke| typing-only preview.
                    asyncio.create_task(
                        self._deferred_team_preview(req))
                    continue
                self._on_request(req)
            elif line.startswith("|error|"):
                self._on_error(line)
            elif line.startswith("|tier|"):
                self.client.format_title = line[len("|tier|"):].strip()
            elif line.startswith("|win|"):
                name = line.split("|")[2] if line.count("|") >= 2 else ""
                self.winner_name = name
                self.ended = True
                self.result = ("win" if _to_id(name) ==
                               _to_id(self.client.username) else "loss")
                self.client.on_battle_end(self)
            elif line.startswith("|tie"):
                self.ended = True
                self.result = "draw"
                self.client.on_battle_end(self)

    async def _deferred_team_preview(self, req):
        our_sid = (req.get("side") or {}).get("id") or "p1"
        opp_sid = "p2" if our_sid == "p1" else "p1"
        wait_s = float(getattr(self.client, "preview_ots_wait", 5.0))
        deadline = time.monotonic() + max(0.0, wait_s)
        rejected_msg = "An opponent has already rejected open team sheets"
        while time.monotonic() < deadline and not self.ended:
            has_opp_sets = any(
                ln.startswith(f"|showteam|{opp_sid}|") for ln in self.lines)
            if has_opp_sets:
                break
            if any(rejected_msg in ln for ln in self.lines):
                break
            await asyncio.sleep(0.05)
        if self.ended:
            return
        self._on_request(req)

    # ---- request 處理 -------------------------------------------------
    def _agent_side(self, req) -> int:
        sid = (req.get("side") or {}).get("id")
        if sid == "p1":
            self.our_side = 0
        elif sid == "p2":
            self.our_side = 1
        if self.our_side is not None:
            self.client.agent.side = int(self.our_side)
        return int(self.our_side or 0)

    def _on_request(self, req: dict):
        self.request_count += 1
        self.error_retries = 0
        rqid = req.get("rqid")
        self.last_rqid = rqid
        # 更新 agent side
        self._agent_side(req)
        agent = self.client.agent
        agent.side = int(self.our_side or 0)
        if req.get("teamPreview"):
            if not self.ots_requested:
                self.ots_requested = True
                self.client.send_room_cmd(
                    self.room_id, "/acceptopenteamsheets")
            choice = choose_team_preview(agent, req, self.lines)
            source = "heuristic"
            info = {"turn": self.turn, "req": "teamPreview"}
            pinfo = getattr(agent, "last_preview_info", None)
            if isinstance(pinfo, dict):
                info.update(pinfo)
                psrc = pinfo.get("preview_source")
                if psrc in ("sim", "fallback_heuristic", "override"):
                    source = psrc
            if self.client.team_order_debug:
                info["team_order"] = self.client.team_order_debug
        elif req.get("forceSwitch"):
            choice = choose_force_switch(
                req, agent=agent, lines=self.lines, battle_id=self.battle_id)
            source = "force_switch"
            info = {"turn": self.turn, "req": "forceSwitch",
                    "forceSwitch": req.get("forceSwitch")}
            if choice is None:
                choice = "default"
                source = "default"
        elif req.get("active") is not None:
            choice, info = choose_move_choice(
                agent, req, self.lines, self.battle_id)
            info["req"] = "move"
            if choice is None:
                choice = "default"
                source = "default"
            else:
                source = info.get("source") or "model"
        else:
            return
        self.last_choice = choice
        dec = {
            "n": len(self.decisions) + 1,
            "turn": self.turn,
            "req": info.get("req"),
            "rqid": rqid,
            "choice": choice,
            "source": source,
            "sim_ok": info.get("sim_ok"),
            "sim_status": info.get("sim_status"),
            "sim_reason": info.get("sim_reason"),
            "classes": info.get("classes"),
            "value_logit": info.get("value_logit"),
            "reason": info.get("reason"),
        }
        for _k in ("preview_source", "preview_order",
                   "preview_elapsed", "preview_reason",
                   "search_stats", "search_error"):
            if info.get(_k) is not None:
                dec[_k] = info[_k]
        self.decisions.append(dec)
        if self.client.verbose:
            print(f"[battle {self.battle_id[-6:]}] t{self.turn} "
                  f"{dec['req']} -> {choice} ({source})", flush=True)
        if self.client.dry_run:
            return
        self.client.send_choice(self.room_id, choice, rqid)

    def _on_error(self, line: str):
        if self.ended:
            return
        if self.client.verbose:
            print(f"[battle {self.battle_id[-6:]}] {line}", flush=True)
        # Non-choice protocol errors (OTS rejection etc.) or late choices
        # must not trigger a `default` action for the current request.
        if "open team sheets" in line or "too late to make a different move" in line:
            return
        if "[Invalid choice]" not in line:
            return
        self.error_retries += 1
        if self.error_retries > 2:
            return
        choice = "default"
        dec = {"n": len(self.decisions) + 1, "turn": self.turn,
               "req": "error_retry", "rqid": self.last_rqid,
               "choice": choice, "source": "default",
               "error": line[:300]}
        self.decisions.append(dec)
        self.client.send_choice(self.room_id, choice, self.last_rqid)

    def make_record(self) -> dict:
        log_lines = filter_sim_lines(self.lines)
        our_key = "p1" if self.our_side == 0 else "p2"
        rating = None
        if our_key in self.players:
            rating = self.players[our_key].get("rating")
        cur_health = _safe_search_health(
            getattr(self.client, "agent", None))
        if cur_health:
            health = {}
            for k, v in cur_health.items():
                sv = self.search_health_start.get(k, 0)
                if (isinstance(v, (int, float))
                        and not isinstance(v, bool)
                        and isinstance(sv, (int, float))
                        and not isinstance(sv, bool)):
                    dv = v - sv
                    health[k] = round(dv, 3) if isinstance(v, float) else dv
                else:
                    health[k] = v
        else:
            health = {}
        return {
            "id": self.battle_id,
            "format": self.client.format_title,
            "formatid": self.client.format_id,
            "players": self.players,
            "rating": rating,
            "uploadtime": int(time.time()),
            "log": "\n".join(log_lines),
            "bot": {
                "username": self.client.username,
                "side": our_key,
                "result": self.result,
                "winner": self.winner_name,
                "model": self.client.model_label,
                "seconds": round(time.time() - self.start_time, 2),
                "decisions": self.decisions[:300],
                "search_health": health,
            },
        }


class ShowdownClient:
    def __init__(self, agent: LiveAgent, packed_team: str, format_id: str,
                 username: str | None = None, password: str | None = None,
                 games: int = 1, out_path: str | None = None,
                 websocket_url: str = WEBSOCKET_URL,
                 search_timeout: float = 300.0, verbose: bool = True,
                 dry_run: bool = False, team_order=None,
                 format_title: str = "", preview_ots_wait: float = 5.0):
        self.agent = agent
        self.packed_team = packed_team
        self.format_id = format_id
        self.username = username or ""
        self.password = password or ""
        self.games = int(games)
        self.out_path = out_path
        self.websocket_url = websocket_url
        self.search_timeout = float(search_timeout)
        self.verbose = verbose
        self.dry_run = dry_run
        self.team_order_debug = team_order
        self.format_title = format_title or format_id
        self.preview_ots_wait = float(preview_ots_wait)
        self.model_label = getattr(agent.policy, "label", None) or \
            ",".join(getattr(agent.policy, "onnx_paths", []) or [])
        self.ws = None
        self.logged_in = False
        self.login_sent = False
        self.got_challstr = False
        self.got_updateuser = False
        self.ready_to_search = False
        self.named_username = ""
        self.cur_battle: BattleSession | None = None
        self.games_done = 0
        self.results = {"win": 0, "loss": 0, "draw": 0}
        self.search_started = None
        self.joined_rooms = set()
        self.finished_rooms = set()
        self.output_fp = None
        self.stop_after_current = False

    # ---- 基本發送 -----------------------------------------------------
    async def send(self, text: str):
        if self.ws is None:
            return
        if self.verbose and not text.startswith("|/utm "):
            print(f"[send] {text[:160]}", flush=True)
        await self.ws.send(text)

    def send_choice(self, room_id: str, choice: str, rqid):
        text = f"{room_id}|/choose {choice}"
        if rqid is not None:
            text += f"|{rqid}"
        asyncio.create_task(self.send(text))

    def send_room_cmd(self, room_id: str, cmd: str):
        asyncio.create_task(self.send(f"{room_id}|{cmd}"))

    def send_global(self, cmd: str):
        asyncio.create_task(self.send(f"|{cmd}"))

    # ---- 登入 ---------------------------------------------------------
    def _login_sync(self, username: str, password: str, challstr: str) -> str:
        return _http_login(username, password, challstr)

    async def handle_challstr(self, challstr: str):
        if not self.username or not self.password:
            if self.verbose:
                print("[client] no credentials -> guest session "
                      "(use PS_USERNAME/PS_PASSWORD for ladder)", flush=True)
            return
        loop = asyncio.get_event_loop()
        try:
            assertion = await loop.run_in_executor(
                None, self._login_sync, self.username, self.password,
                challstr)
        except Exception as exc:  # noqa: BLE001
            print(f"[client] login failed: {exc}", flush=True)
            raise
        await self.send(f"|/trn {self.username},0,{assertion}")

    # ---- 輸出落盤 -----------------------------------------------------
    def _ensure_out(self):
        if self.output_fp is not None or not self.out_path:
            return
        os.makedirs(os.path.dirname(os.path.abspath(self.out_path)),
                    exist_ok=True)
        self.output_fp = open(self.out_path, "a", encoding="utf-8")

    def on_battle_end(self, sess: BattleSession):
        if self.cur_battle is not sess:
            return
        if self.verbose:
            print(f"[client] battle end result={sess.result} "
                  f"winner={sess.winner_name} decisions={len(sess.decisions)}",
                  flush=True)
        rec = sess.make_record()
        self._ensure_out()
        if self.output_fp is not None:
            self.output_fp.write(json.dumps(rec, ensure_ascii=False) + "\n")
            self.output_fp.flush()
        if sess.result in self.results:
            self.results[sess.result] += 1
        self.games_done += 1
        self.finished_rooms.add(sess.room_id)
        self.cur_battle = None
        if self.games_done < self.games and not self.stop_after_current:
            self._start_search_soon()
        else:
            self.stop_after_current = True

    def _start_search_soon(self):
        async def _go():
            await asyncio.sleep(1.0)
            await self.send(f"|/utm {self.packed_team}")
            await self.send(f"|/search {self.format_id}")
            self.search_started = time.time()
        asyncio.create_task(_go())

    # ---- 主事件迴圈 ---------------------------------------------------
    async def run(self) -> int:
        async with websockets.connect(self.websocket_url, ping_interval=20,
                                      max_size=8 * 1024 * 1024) as ws:
            self.ws = ws
            pending_start = True
            while True:
                timeout = None
                if self.search_started and self.cur_battle is None:
                    elapsed = time.time() - self.search_started
                    if elapsed > self.search_timeout:
                        print(f"[client] search timeout ({elapsed:.0f}s)",
                              flush=True)
                        await self.send("|/cancelsearch")
                        return 2
                    timeout = max(1.0, self.search_timeout - elapsed)
                if self.cur_battle is not None:
                    idle = time.time() - self.cur_battle.last_activity
                    if idle > 240.0:
                        print(f"[client] battle idle timeout ({idle:.0f}s) "
                              f"room={self.cur_battle.room_id}", flush=True)
                        return 2
                    idle_left = max(1.0, 240.0 - idle)
                    timeout = (idle_left if timeout is None
                               else min(timeout, idle_left))
                try:
                    msg = await asyncio.wait_for(ws.recv(), timeout=timeout)
                except asyncio.TimeoutError:
                    continue
                except websockets.ConnectionClosed:
                    print("[client] connection closed", flush=True)
                    return 1
                await self._handle_message(msg)
                if (pending_start and self.ready_to_search
                        and self.search_started is None
                        and self.cur_battle is None):
                    pending_start = False
                    await self.send(f"|/utm {self.packed_team}")
                    await self.send(f"|/search {self.format_id}")
                    self.search_started = time.time()
                if self.stop_after_current and self.cur_battle is None:
                    break
        if self.output_fp is not None:
            self.output_fp.close()
        print(f"[client] done games={self.games_done} results={self.results}",
              flush=True)
        return 0

    async def _handle_message(self, msg: str):
        if not msg:
            return
        lines = msg.split("\n")
        room_id = None
        if lines and lines[0].startswith(">"):
            room_id = lines[0][1:].strip()
            lines = lines[1:]
        for line in lines:
            if not line:
                continue
            if room_id is not None:
                await self._handle_room_line(room_id, line)
            else:
                await self._handle_global_line(line)

    async def _handle_global_line(self, line: str):
        if line.startswith("|challstr|"):
            challstr = line[len("|challstr|"):]
            self.got_challstr = True
            if self.username and self.password:
                await self.handle_challstr(challstr)
                self.login_sent = True
            else:
                self.logged_in = True
                if self.got_updateuser:
                    self.ready_to_search = True
        elif line.startswith("|updateuser|"):
            parts = line.split("|")
            # |updateuser|USER|NAMED|AVATAR|SETTINGS
            if len(parts) >= 3:
                user = parts[2]
                named = parts[3] if len(parts) > 3 else "0"
                self.got_updateuser = True
                if named == "1":
                    self.named_username = user
                    self.logged_in = True
                    if self.login_sent:
                        self.ready_to_search = True
                    if self.verbose:
                        print(f"[client] logged in as {user}", flush=True)
                else:
                    # guest：保留 server 給的 Guest 名稱（登入中的帳號勿覆寫）
                    if not self.username:
                        self.username = user
                    if self.got_challstr and not self.login_sent:
                        self.logged_in = True
                        self.ready_to_search = True
                    if self.verbose:
                        print(f"[client] guest user={user}", flush=True)
        elif line.startswith("|popup|"):
            print("[popup]", line[len("|popup|"):][:400], flush=True)
        elif line.startswith("|updatesearch|"):
            js = line[len("|updatesearch|"):]
            try:
                d = json.loads(js)
            except json.JSONDecodeError:
                d = None
            if self.verbose and d is not None:
                print("[updatesearch]", json.dumps(d)[:300], flush=True)
            # 新對局房間可能不會自動收到 room 訊息（多場連打時），
            # 看到 updatesearch.games 就顯式 /join 一次。
            if isinstance(d, dict):
                games = d.get("games")
                if isinstance(games, dict):
                    for rid in games:
                        if (rid.startswith("battle-")
                                and rid not in self.joined_rooms):
                            self.joined_rooms.add(rid)
                            await self.send(f"|/join {rid}")
        elif line.startswith("|error|"):
            print("[global error]", line[:300], flush=True)
        elif line.startswith("|queryresponse|"):
            if self.verbose:
                print("[query]", line[:200], flush=True)

    async def _handle_room_line(self, room_id: str, line: str):
        if not room_id.startswith("battle-"):
            return
        # Late lines from a finished battle room must not recreate a stale
        # BattleSession and starve the next search with an idle timeout.
        if room_id in getattr(self, "finished_rooms", set()):
            return
        if self.cur_battle is None:
            if line.startswith("|init|battle") or line.startswith("|player|"):
                self.cur_battle = BattleSession(room_id, self)
                if self.search_started is not None:
                    self.search_started = None
                # 啟動計時器，避免對手在 team preview/回合中 AFK 造成卡住
                self.send_room_cmd(room_id, "/timer on")
            else:
                return
        sess = self.cur_battle
        if sess.room_id != room_id:
            return
        sess.feed_lines([line])
