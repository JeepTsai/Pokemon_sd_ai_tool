#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""crawl_replays.py — Showdown Replay 禮貌爬蟲（Phase 2 BC 資料集上游）

規格來源：.opencode/plans/001-c-sim-architecture.md §6.1 軌道 B。
用途：以「天梯種子檢索法」蒐集 Reg M-D 高分段公開 Replay，落盤原始 JSON
（gzip JSONL 分塊）並以 SQLite 建立去重索引與續抓游標。

契約（§6.1，違反即為 bug）：
  1. 檢索路徑：
     - 天梯名單：https://pokemonshowdown.com/ladder/{ladder_format}.json
       → toplist[].userid（Top 500 種子；bo3 之 ladder 用去後綴的基礎 format）
     - 搜尋：    https://replay.pokemonshowdown.com/search.json
                 ?user={userid}&format={format}&page={page}
     - 抓取：    https://replay.pokemonshowdown.com/{replay_id}.json
  2. 限流：單執行緒 concurrency=1；每次請求（含重試）前經 Limiter：
     interval = min_interval(0.9s) + random(jitter_min=0.1, jitter_max=0.5)
     → 實際間隔 1.0~1.4s。
  3. SQLite 索引（預設 data/raw/replay_index.sqlite）：
     - replays：replay_id PK、format、rating、uploadtime、has_showteam、
       status、chunk_file、fetched_at。已入表之 ID **絕不重複請求**。
       （抓取前先寫入 pending 列，成功後更新；永久失敗則刪列允許未來重試。）
     - cursors：(format, userid) → next_page / done（斷點續抓）。
     - chunks：分塊檔中繼（count/bytes）。
  4. 退避：HTTP 429 或 5xx（及網路錯誤）→ 有 Retry-After 依其秒數
     （或 HTTP-date）；否則 5s → 15s → 45s → 120s 指數退避，最多 5 次重試。
     連續 429 達 --max-consecutive-429（預設 3）→ 安全存檔退出（exit 2）。
  5. 壓縮儲存：原始 replay JSON 逐筆以 gzip member 追加至
     data/raw/replays/replays-{format}-{seq:05d}.jsonl.gz（每塊預設 500 筆）；
     gzip 串接多 member 為合法格式，逐筆關檔=崩潰安全。

用法：
  python data/scripts/crawl_replays.py --format gen9championsvgc2026regmdbo3
  python data/scripts/crawl_replays.py --format gen9championsvgc2026regmd \\
      --max-users 50 --max-replays-per-user 20 --max-replays 200
  python data/scripts/crawl_replays.py --format gen9championsvgc2026regmd \\
      --users alice,bob --max-replays-per-user 5

退出碼：0 正常完成；1 參數/致命錯誤；2 連續限流安全退出（可續跑）。
"""
from __future__ import annotations

import argparse
import dataclasses
import email.utils
import gzip
import io
import json
import os
import random
import sqlite3
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from typing import Callable, Iterable, Optional

REPO_ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), os.pardir, os.pardir))
DEFAULT_INDEX = os.path.join(REPO_ROOT, "data", "raw", "replay_index.sqlite")
DEFAULT_OUT_DIR = os.path.join(REPO_ROOT, "data", "raw", "replays")

LADDER_URL = "https://pokemonshowdown.com/ladder/{ladder_format}.json"
SEARCH_URL = ("https://replay.pokemonshowdown.com/search.json"
              "?user={user}&format={format}&page={page}")
REPLAY_URL = "https://replay.pokemonshowdown.com/{replay_id}.json"

USER_AGENT = ("pokemon-sd-ai-tool replay-crawler "
              "(https://github.com/; polite 1 req / 1.0-1.4s)")
BACKOFF_SECONDS = (5, 15, 45, 120)
DEFAULT_CHUNK_SIZE = 500
DEFAULT_TIMEOUT = 30.0


def ladder_format_for(fmt: str) -> str:
    """bo1/bo3 後綴格式之天梯名單用基礎 format id。"""
    for suffix in ("bo3", "bo1"):
        if fmt.endswith(suffix) and len(fmt) > len(suffix):
            return fmt[: -len(suffix)]
    return fmt


def parse_retry_after(value: Optional[str]) -> Optional[float]:
    """Retry-After：秒數或 HTTP-date；無法解析回 None。"""
    if not value:
        return None
    value = value.strip()
    try:
        secs = float(value)
        return max(0.0, secs)
    except ValueError:
        pass
    try:
        dt = email.utils.parsedate_to_datetime(value)
    except (TypeError, ValueError):
        return None
    if dt is None:
        return None
    return max(0.0, dt.timestamp() - time.time())


@dataclasses.dataclass
class Response:
    status: int
    headers: dict
    body: bytes

    def json(self):
        return json.loads(self.body.decode("utf-8"))


class TransportError(Exception):
    """網路層錯誤（連線失敗/逾時）——視同可重試。"""


class UrllibTransport:
    """預設 HTTP 傳輸：urllib.request；HTTPError 轉為 Response（保留 headers）。"""

    def __init__(self, timeout: float = DEFAULT_TIMEOUT,
                 user_agent: str = USER_AGENT):
        self.timeout = timeout
        self.user_agent = user_agent

    def get(self, url: str) -> Response:
        req = urllib.request.Request(url, headers={"User-Agent": self.user_agent})
        try:
            with urllib.request.urlopen(req, timeout=self.timeout) as resp:
                body = resp.read()
                headers = {k.lower(): v for k, v in resp.headers.items()}
                return Response(resp.status, headers, body)
        except urllib.error.HTTPError as exc:
            try:
                body = exc.read()
            except Exception:
                body = b""
            headers = {}
            try:
                headers = {k.lower(): v for k, v in exc.headers.items()}
            except Exception:
                pass
            return Response(exc.code, headers, body)
        except (urllib.error.URLError, OSError, TimeoutError) as exc:
            raise TransportError(str(exc)) from exc


class Limiter:
    """單執行緒禮貌限流：每次請求前確保距上次請求 >= min_interval + jitter。"""

    def __init__(self, min_interval: float = 0.9,
                 jitter_min: float = 0.1, jitter_max: float = 0.5,
                 clock: Callable[[], float] = time.monotonic,
                 sleep: Callable[[float], None] = time.sleep,
                 rng: Optional[random.Random] = None):
        if min_interval < 0 or jitter_min < 0 or jitter_max < jitter_min:
            raise ValueError("Limiter 參數不合法")
        self.min_interval = min_interval
        self.jitter_min = jitter_min
        self.jitter_max = jitter_max
        self._clock = clock
        self._sleep = sleep
        self._rng = rng or random.Random()
        self._last_request: Optional[float] = None
        self.request_count = 0

    def wait(self) -> None:
        now = self._clock()
        if self._last_request is not None:
            interval = self.min_interval + self._rng.uniform(
                self.jitter_min, self.jitter_max)
            remaining = self._last_request + interval - now
            if remaining > 0:
                self._sleep(remaining)
                now = self._clock()
        self._last_request = now
        self.request_count += 1


class RateLimitAbort(Exception):
    """連續限流達門檻：安全存檔退出（exit 2）。"""


class FetchFailed(Exception):
    """單一 URL 重試耗盡仍失敗（status=None 表網路層失敗）。"""

    def __init__(self, message: str, status: Optional[int] = None):
        super().__init__(message)
        self.status = status


@dataclasses.dataclass
class CrawlConfig:
    format: str
    index_path: str = DEFAULT_INDEX
    out_dir: str = DEFAULT_OUT_DIR
    max_users: int = 500
    max_pages_per_user: int = 0        # 0 = 無上限（直到空頁）
    max_replays_per_user: int = 0      # 0 = 無上限
    max_replays: int = 0               # 本次執行總上限；0 = 無上限
    min_rating: float = 0.0
    chunk_size: int = DEFAULT_CHUNK_SIZE
    max_retries: int = 5
    max_consecutive_429: int = 3
    ladder_url: Optional[str] = None
    sleep: Callable[[float], None] = time.sleep
    clock: Callable[[], float] = time.time


class ReplayCrawler:
    def __init__(self, transport, limiter: Limiter, config: CrawlConfig):
        self.transport = transport
        self.limiter = limiter
        self.cfg = config
        os.makedirs(os.path.dirname(os.path.abspath(config.index_path)),
                    exist_ok=True)
        os.makedirs(config.out_dir, exist_ok=True)
        self.db = sqlite3.connect(config.index_path)
        self.db.row_factory = sqlite3.Row
        self._init_schema()
        self.consecutive_429 = 0
        self.stats = {
            "requests": 0, "search_hits": 0, "already_indexed": 0,
            "downloaded": 0, "skipped": 0, "showteam": 0,
            "users_processed": 0, "users_skipped_done": 0,
        }
        self._current_chunk: Optional[sqlite3.Row] = None

    # -- schema ------------------------------------------------------------
    def _init_schema(self) -> None:
        self.db.executescript(
            """
            CREATE TABLE IF NOT EXISTS replays (
                replay_id   TEXT PRIMARY KEY,
                format      TEXT NOT NULL,
                rating      REAL,
                uploadtime  INTEGER,
                has_showteam INTEGER NOT NULL DEFAULT 0,
                status      TEXT NOT NULL,
                chunk_file  TEXT,
                fetched_at  INTEGER NOT NULL
            );
            CREATE TABLE IF NOT EXISTS cursors (
                format      TEXT NOT NULL,
                userid      TEXT NOT NULL,
                next_page   INTEGER NOT NULL DEFAULT 1,
                done        INTEGER NOT NULL DEFAULT 0,
                updated_at  INTEGER NOT NULL,
                PRIMARY KEY (format, userid)
            );
            CREATE TABLE IF NOT EXISTS chunks (
                id          INTEGER PRIMARY KEY AUTOINCREMENT,
                format      TEXT NOT NULL,
                path        TEXT NOT NULL UNIQUE,
                count       INTEGER NOT NULL DEFAULT 0,
                bytes       INTEGER NOT NULL DEFAULT 0,
                created_at  INTEGER NOT NULL
            );
            """
        )
        self.db.commit()

    def close(self) -> None:
        self.db.commit()
        self.db.close()

    # -- HTTP 面 -----------------------------------------------------------
    def fetch(self, url: str) -> Response:
        """限流 + 退避重試。成功回 Response；重試耗盡丟 FetchFailed；
        連續 429 達門檻丟 RateLimitAbort。"""
        attempt = 0
        while True:
            self.limiter.wait()
            self.stats["requests"] += 1
            status = None
            headers = {}
            try:
                resp = self.transport.get(url)
                status, headers, body = resp.status, resp.headers, resp.body
            except TransportError:
                body = b""

            if status is not None and 200 <= status < 300:
                self.consecutive_429 = 0
                return Response(status, headers, body)

            is_429 = status == 429
            retryable = is_429 or status is None or 500 <= status < 600
            if is_429:
                self.consecutive_429 += 1
                if self.consecutive_429 >= self.cfg.max_consecutive_429:
                    raise RateLimitAbort(
                        f"連續 429 達 {self.consecutive_429} 次——安全存檔退出")
            if not retryable or attempt >= self.cfg.max_retries:
                raise FetchFailed(f"HTTP {status}（重試 {attempt} 次）：{url}",
                                  status=status)

            wait = None
            if is_429 or status is not None:
                wait = parse_retry_after(headers.get("retry-after"))
            if wait is None:
                idx = min(attempt, len(BACKOFF_SECONDS) - 1)
                wait = float(BACKOFF_SECONDS[idx])
            attempt += 1
            self.cfg.sleep(wait)

    # -- 索引面 ------------------------------------------------------------
    def _replay_status(self, replay_id: str) -> Optional[str]:
        row = self.db.execute(
            "SELECT status FROM replays WHERE replay_id=?", (replay_id,)
        ).fetchone()
        return row["status"] if row else None

    def _is_indexed(self, replay_id: str) -> bool:
        """非 pending 列 = 已結案（下載或明確略過），絕不再請求。
        pending 列（前次崩潰殘留）視為未結案，可安全重抓。"""
        status = self._replay_status(replay_id)
        return status is not None and status != "pending"

    def _get_cursor(self, fmt: str, userid: str):
        row = self.db.execute(
            "SELECT next_page, done FROM cursors WHERE format=? AND userid=?",
            (fmt, userid)).fetchone()
        if row is None:
            return 1, 0
        return int(row["next_page"]), int(row["done"])

    def _set_cursor(self, fmt: str, userid: str, next_page: int,
                    done: bool) -> None:
        self.db.execute(
            "INSERT INTO cursors(format, userid, next_page, done, updated_at) "
            "VALUES(?,?,?,?,?) ON CONFLICT(format, userid) DO UPDATE SET "
            "next_page=excluded.next_page, done=excluded.done, "
            "updated_at=excluded.updated_at",
            (fmt, userid, next_page, 1 if done else 0, int(self.cfg.clock())))
        self.db.commit()

    def _current_chunk_row(self, fmt: str):
        if (self._current_chunk is not None
                and self._current_chunk["format"] == fmt
                and self._current_chunk["count"] < self.cfg.chunk_size):
            return self._current_chunk
        row = self.db.execute(
            "SELECT * FROM chunks WHERE format=? AND count<? ORDER BY id DESC "
            "LIMIT 1", (fmt, self.cfg.chunk_size)).fetchone()
        if row is None:
            seq = self.db.execute(
                "SELECT COUNT(*) AS c FROM chunks WHERE format=?", (fmt,)
            ).fetchone()["c"]
            path = os.path.join(
                self.cfg.out_dir, f"replays-{fmt}-{seq:05d}.jsonl.gz")
            self.db.execute(
                "INSERT INTO chunks(format, path, count, bytes, created_at) "
                "VALUES(?,?,0,0,?)",
                (fmt, path, int(self.cfg.clock())))
            self.db.commit()
            row = self.db.execute(
                "SELECT * FROM chunks WHERE path=?", (path,)).fetchone()
        self._current_chunk = row
        return row

    def _store_record(self, record: dict, fmt: str) -> str:
        """追加一筆原始 replay 至當前分塊（逐筆 gzip member），回傳檔路徑。"""
        chunk = self._current_chunk_row(fmt)
        line = (json.dumps(record, ensure_ascii=False, separators=(",", ":"))
                + "\n").encode("utf-8")
        with gzip.open(chunk["path"], "ab") as gz:
            gz.write(line)
        self.db.execute(
            "UPDATE chunks SET count=count+1, bytes=bytes+? WHERE id=?",
            (len(line), chunk["id"]))
        self.db.commit()
        row = self.db.execute("SELECT * FROM chunks WHERE id=?",
                              (chunk["id"],)).fetchone()
        self._current_chunk = row
        return chunk["path"]

    def _mark_skipped(self, replay_id: str, fmt: str, rating,
                      uploadtime, status: str) -> None:
        self.db.execute(
            "INSERT OR REPLACE INTO replays(replay_id, format, rating, "
            "uploadtime, has_showteam, status, chunk_file, fetched_at) "
            "VALUES(?,?,?,?,0,?,NULL,?)",
            (replay_id, fmt, rating, uploadtime, status,
             int(self.cfg.clock())))
        self.db.commit()

    # -- 業務面 ------------------------------------------------------------
    def fetch_ladder_users(self, fmt: str, max_users: int) -> list:
        url = self.cfg.ladder_url or LADDER_URL.format(
            ladder_format=ladder_format_for(fmt))
        resp = self.fetch(url)
        data = resp.json()
        toplist = data.get("toplist") if isinstance(data, dict) else None
        if not isinstance(toplist, list):
            raise FetchFailed(f"ladder JSON 缺 toplist：{url}")
        users = []
        for item in toplist:
            if not isinstance(item, dict):
                continue
            uid = item.get("userid") or item.get("username")
            if uid:
                users.append(str(uid))
            if max_users and len(users) >= max_users:
                break
        return users

    def _crawl_replay(self, item: dict, fmt: str, userid: str) -> bool:
        """處理單筆搜尋命中；回傳是否下載成功（供每使用者上限計數）。"""
        replay_id = item.get("id")
        if not replay_id:
            return False
        if self._is_indexed(replay_id):
            self.stats["already_indexed"] += 1
            return False
        rating = item.get("rating")
        uploadtime = item.get("uploadtime")
        if item.get("private") or item.get("password"):
            self._mark_skipped(replay_id, fmt, rating, uploadtime,
                               "skipped_private")
            self.stats["skipped"] += 1
            return False
        if self.cfg.min_rating and rating is not None \
                and float(rating) < self.cfg.min_rating:
            self._mark_skipped(replay_id, fmt, rating, uploadtime,
                               "skipped_rating")
            self.stats["skipped"] += 1
            return False

        # 先佔位（pending）→ 成功改 downloaded；任何失敗皆刪列允許未來重試。
        self.db.execute(
            "INSERT OR REPLACE INTO replays(replay_id, format, rating, "
            "uploadtime, has_showteam, status, chunk_file, fetched_at) "
            "VALUES(?,?,?,?,0,'pending',NULL,?)",
            (replay_id, fmt, rating, uploadtime, int(self.cfg.clock())))
        self.db.commit()
        try:
            resp = self.fetch(REPLAY_URL.format(replay_id=replay_id))
            data = resp.json()
        except FetchFailed as exc:
            self.db.execute("DELETE FROM replays WHERE replay_id=? AND "
                            "status='pending'", (replay_id,))
            self.db.commit()
            if exc.status is not None and 400 <= exc.status < 500 \
                    and exc.status != 429:
                # 單筆 4xx（已刪除/不存在）≠ 致命：記 skipped 不再重試
                self._mark_skipped(replay_id, fmt, rating, uploadtime,
                                   f"skipped_http_{exc.status}")
                self.stats["skipped"] += 1
                return False
            raise
        except ValueError as exc:
            self.db.execute("DELETE FROM replays WHERE replay_id=? AND "
                            "status='pending'", (replay_id,))
            self.db.commit()
            raise FetchFailed(f"replay JSON 解析失敗：{replay_id}: {exc}")
        except BaseException:
            self.db.execute("DELETE FROM replays WHERE replay_id=? AND "
                            "status='pending'", (replay_id,))
            self.db.commit()
            raise
        log = data.get("log") or ""
        has_showteam = "|showteam|" in log
        record = {
            "id": replay_id,
            "format": fmt,
            "formatid": data.get("formatid"),
            "players": data.get("players"),
            "rating": data.get("rating", rating),
            "uploadtime": data.get("uploadtime", uploadtime),
            "seed_userid": userid,
            "log": log,
        }
        chunk_path = self._store_record(record, fmt)
        self.db.execute(
            "UPDATE replays SET status='downloaded', has_showteam=?, "
            "rating=?, uploadtime=?, chunk_file=?, fetched_at=? "
            "WHERE replay_id=?",
            (1 if has_showteam else 0, record["rating"],
             record["uploadtime"], chunk_path, int(self.cfg.clock()),
             replay_id))
        self.db.commit()
        self.stats["downloaded"] += 1
        if has_showteam:
            self.stats["showteam"] += 1
        return True

    def crawl_user(self, fmt: str, userid: str,
                   budget: Optional[list]) -> None:
        """抓單一使用者的搜尋分頁（尊重 cursor 續抓）。budget=[remaining]
        為本次執行總下載上限（可變容器；None=無上限）。"""
        next_page, done = self._get_cursor(fmt, userid)
        if done:
            self.stats["users_skipped_done"] += 1
            return
        self.stats["users_processed"] += 1
        downloads = 0
        pages = 0
        while True:
            if self.cfg.max_pages_per_user and pages >= self.cfg.max_pages_per_user:
                self._set_cursor(fmt, userid, next_page, False)
                return
            url = SEARCH_URL.format(user=urllib.parse.quote(userid),
                                    format=urllib.parse.quote(fmt),
                                    page=next_page)
            resp = self.fetch(url)
            try:
                items = resp.json()
            except ValueError:
                raise FetchFailed(f"search.json 非 JSON：{url}")
            if not isinstance(items, list):
                raise FetchFailed(f"search.json 形狀異常：{url}")
            if not items:
                self._set_cursor(fmt, userid, next_page, True)
                return
            for item in items:
                self.stats["search_hits"] += 1
                if self.cfg.max_replays_per_user \
                        and downloads >= self.cfg.max_replays_per_user:
                    self._set_cursor(fmt, userid, next_page, False)
                    return
                if budget is not None and budget[0] <= 0:
                    self._set_cursor(fmt, userid, next_page, False)
                    return
                replay_id = item.get("id") if isinstance(item, dict) else None
                if replay_id and self._is_indexed(replay_id):
                    self.stats["already_indexed"] += 1
                    continue
                got = self._crawl_replay(item, fmt, userid)
                if got:
                    downloads += 1
                    if budget is not None:
                        budget[0] -= 1
            pages += 1
            next_page += 1
            # 本頁處理完即存游標（斷點：下頁起）
            self._set_cursor(fmt, userid, next_page, False)

    def run(self, users: Optional[Iterable[str]] = None) -> dict:
        """主迴圈；回傳 stats。RateLimitAbort 由呼叫端接住（DB 已即時提交）。"""
        fmt = self.cfg.format
        if users is None:
            users = self.fetch_ladder_users(fmt, self.cfg.max_users)
        else:
            users = list(users)
            if self.cfg.max_users:
                users = users[: self.cfg.max_users]
        budget = [self.cfg.max_replays] if self.cfg.max_replays else None
        for userid in users:
            if budget is not None and budget[0] <= 0:
                break
            self.crawl_user(fmt, userid, budget)
        return self.stats


# ---------------------------------------------------------------------------
# CLI
# ---------------------------------------------------------------------------

def build_arg_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(
        description="Showdown Replay 禮貌爬蟲（PLAN §6.1 軌道 B）")
    p.add_argument("--format", required=True,
                   help="Showdown format id（例 gen9championsvgc2026regmd / "
                        "gen9championsvgc2026regmdbo3）")
    p.add_argument("--users", default=None,
                   help="逗號分隔 userid（省略 = 由天梯 Top N 取名單）")
    p.add_argument("--index", default=DEFAULT_INDEX, help="SQLite 索引路徑")
    p.add_argument("--out-dir", default=DEFAULT_OUT_DIR, help="gzip 分塊輸出目錄")
    p.add_argument("--max-users", type=int, default=500)
    p.add_argument("--max-pages-per-user", type=int, default=0,
                   help="0 = 無上限（直到空頁）")
    p.add_argument("--max-replays-per-user", type=int, default=0,
                   help="0 = 無上限")
    p.add_argument("--max-replays", type=int, default=0,
                   help="本次執行總下載上限；0 = 無上限")
    p.add_argument("--min-rating", type=float, default=0.0)
    p.add_argument("--chunk-size", type=int, default=DEFAULT_CHUNK_SIZE)
    p.add_argument("--min-interval", type=float, default=0.9)
    p.add_argument("--jitter-min", type=float, default=0.1)
    p.add_argument("--jitter-max", type=float, default=0.5)
    p.add_argument("--max-retries", type=int, default=5)
    p.add_argument("--max-consecutive-429", type=int, default=3)
    p.add_argument("--timeout", type=float, default=DEFAULT_TIMEOUT)
    p.add_argument("--ladder-url", default=None, help="覆寫天梯 URL（測試用）")
    p.add_argument("--seed", type=int, default=None, help="jitter RNG seed")
    return p


def main(argv: Optional[list] = None, transport=None,
         limiter: Optional[Limiter] = None) -> int:
    try:
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
        sys.stderr.reconfigure(encoding="utf-8", errors="replace")
    except AttributeError:
        pass
    args = build_arg_parser().parse_args(argv)
    if args.max_users < 0 or args.chunk_size <= 0:
        print("[crawl] 參數不合法", file=sys.stderr)
        return 1
    cfg = CrawlConfig(
        format=args.format,
        index_path=args.index,
        out_dir=args.out_dir,
        max_users=args.max_users,
        max_pages_per_user=args.max_pages_per_user,
        max_replays_per_user=args.max_replays_per_user,
        max_replays=args.max_replays,
        min_rating=args.min_rating,
        chunk_size=args.chunk_size,
        max_retries=args.max_retries,
        max_consecutive_429=args.max_consecutive_429,
        ladder_url=args.ladder_url,
    )
    if transport is None:
        transport = UrllibTransport(timeout=args.timeout)
    if limiter is None:
        limiter = Limiter(min_interval=args.min_interval,
                          jitter_min=args.jitter_min,
                          jitter_max=args.jitter_max,
                          rng=random.Random(args.seed))
    crawler = ReplayCrawler(transport, limiter, cfg)
    users = None
    if args.users:
        users = [u.strip() for u in args.users.split(",") if u.strip()]
    rc = 0
    try:
        stats = crawler.run(users)
    except RateLimitAbort as exc:
        print(f"[crawl] 安全退出：{exc}")
        stats = crawler.stats
        rc = 2
    except FetchFailed as exc:
        print(f"[crawl] 失敗：{exc}", file=sys.stderr)
        stats = crawler.stats
        rc = 1
    finally:
        crawler.close()
    print("[crawl] summary " + json.dumps(stats, ensure_ascii=False,
                                           sort_keys=True))
    return rc


if __name__ == "__main__":
    sys.exit(main())
