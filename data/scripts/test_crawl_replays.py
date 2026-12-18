#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""test_crawl_replays.py — crawl_replays.py 離線單元測試（無網路）

以 FakeTransport / FakeClock 注入，驗證 PLAN §6.1 契約：
限流間隔、SQLite 去重與續抓、退避與 Retry-After、連續 429 安全退出、
gzip 分塊輪替與內容可還原、4xx 單筆略過、pending 崩潰可重抓。

執行：python data/scripts/test_crawl_replays.py
"""
from __future__ import annotations

import gzip
import io
import json
import os
import random
import sqlite3
import sys
import tempfile
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
if HERE not in sys.path:
    sys.path.insert(0, HERE)

import crawl_replays as cr  # noqa: E402

FMT = "gen9championsvgc2026regmdbo3"
LADDER_FMT = "gen9championsvgc2026regmd"


class FakeClock:
    def __init__(self):
        self.now = 1000.0
        self.sleeps = []

    def clock(self):
        return self.now

    def sleep(self, dt):
        self.sleeps.append(dt)
        self.now += dt


class FakeTransport:
    """handler(url) -> cr.Response 或 raise cr.TransportError。"""

    def __init__(self, handler):
        self.handler = handler
        self.calls = []

    def get(self, url):
        self.calls.append(url)
        return self.handler(url)


def json_resp(obj, status=200, headers=None):
    return cr.Response(status, headers or {},
                       json.dumps(obj).encode("utf-8"))


def replay_obj(rid, has_team=True, rating=1800, upload=123):
    log = "|player|p1|A|1|\n|start\n|turn|1\n"
    if has_team:
        log = ("|showteam|p1|Raichu||RaichuniteY|LightningRod|ZapCannon|Timid|"
               "|F|||50|\n" + log)
    return {"id": rid, "format": FMT, "formatid": FMT, "players": ["A", "B"],
            "rating": rating, "uploadtime": upload, "log": log,
            "private": 0}


class CrawlerTestBase(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.index = os.path.join(self.tmp.name, "replay_index.sqlite")
        self.out_dir = os.path.join(self.tmp.name, "replays")
        self.clock = FakeClock()

    def tearDown(self):
        self.tmp.cleanup()

    def make_cfg(self, **kw):
        kw.setdefault("format", FMT)
        kw.setdefault("index_path", self.index)
        kw.setdefault("out_dir", self.out_dir)
        return cr.CrawlConfig(sleep=self.clock.sleep, clock=self.clock.clock,
                              **kw)

    def make_limiter(self):
        return cr.Limiter(min_interval=0.9, jitter_min=0.1, jitter_max=0.5,
                          clock=self.clock.clock, sleep=self.clock.sleep,
                          rng=random.Random(7))

    def read_chunk_records(self):
        recs = []
        for name in sorted(os.listdir(self.out_dir)):
            if not name.endswith(".jsonl.gz"):
                continue
            with gzip.open(os.path.join(self.out_dir, name), "rt",
                           encoding="utf-8") as fp:
                for line in fp:
                    if line.strip():
                        recs.append(json.loads(line))
        return recs

    def query(self, sql, args=()):
        db = sqlite3.connect(self.index)
        try:
            return db.execute(sql, args).fetchall()
        finally:
            db.close()


class TestHelpers(unittest.TestCase):
    def test_ladder_format_for(self):
        self.assertEqual(cr.ladder_format_for("gen9championsvgc2026regmdbo3"),
                         "gen9championsvgc2026regmd")
        self.assertEqual(cr.ladder_format_for("gen9championsvgc2026regmd"),
                         "gen9championsvgc2026regmd")

    def test_parse_retry_after(self):
        self.assertEqual(cr.parse_retry_after("12"), 12.0)
        self.assertEqual(cr.parse_retry_after("1.5"), 1.5)
        self.assertIsNone(cr.parse_retry_after("garbage"))
        self.assertIsNone(cr.parse_retry_after(None))

    def test_limiter_spacing(self):
        clock = FakeClock()
        lim = cr.Limiter(clock=clock.clock, sleep=clock.sleep,
                         rng=random.Random(1))
        stamps = []
        for _ in range(10):
            lim.wait()
            stamps.append(clock.now)
        gaps = [b - a for a, b in zip(stamps, stamps[1:])]
        for g in gaps:
            self.assertGreaterEqual(g, 1.0 - 1e-9)
            self.assertLessEqual(g, 1.4 + 1e-9)
        self.assertEqual(lim.request_count, 10)

    def test_limiter_bad_args(self):
        with self.assertRaises(ValueError):
            cr.Limiter(min_interval=-1)
        with self.assertRaises(ValueError):
            cr.Limiter(jitter_min=0.5, jitter_max=0.1)


class TestCrawlEndToEnd(CrawlerTestBase):
    def test_end_to_end_chunk_rotation_and_index(self):
        replays = {
            "r1": replay_obj("r1", has_team=True),
            "r2": replay_obj("r2", has_team=False, rating=1750),
            "r3": replay_obj("r3", has_team=True),
        }
        pages = {
            1: [{"id": "r1", "rating": 1800, "uploadtime": 1},
                {"id": "priv", "rating": 1800, "uploadtime": 2,
                 "private": 1},
                {"id": "r2", "rating": 1750, "uploadtime": 3}],
            2: [{"id": "r3", "rating": 1800, "uploadtime": 4}],
            3: [],
        }

        def handler(url):
            if "ladder/" in url:
                return json_resp({"toplist": [{"userid": "alice"},
                                              {"userid": "bob"}]})
            if "search.json" in url:
                page = int(url.split("page=")[1])
                return json_resp(pages.get(page, []))
            if "replay.pokemonshowdown.com/" in url:
                rid = url.rsplit("/", 1)[1].split(".")[0]
                return json_resp(replays[rid])
            raise AssertionError("unexpected url " + url)

        tr = FakeTransport(handler)
        cfg = self.make_cfg(chunk_size=2)
        crawler = cr.ReplayCrawler(tr, self.make_limiter(), cfg)
        try:
            stats = crawler.run(None)
        finally:
            crawler.close()

        self.assertEqual(stats["downloaded"], 3)
        self.assertEqual(stats["showteam"], 2)
        self.assertEqual(stats["skipped"], 1)   # private 未發請求
        self.assertFalse(any("priv.json" in u for u in tr.calls))
        # 所有請求間隔 >= 1.0s（含 ladder/search/replay）
        self.assertEqual(stats["requests"], len(tr.calls))

        rows = {r[0]: r for r in self.query(
            "SELECT replay_id, has_showteam, status, chunk_file FROM replays")}
        self.assertEqual(set(rows), {"r1", "r2", "r3", "priv"})
        self.assertEqual(rows["r1"][1], 1)
        self.assertEqual(rows["r2"][1], 0)
        self.assertEqual(rows["priv"][2], "skipped_private")
        self.assertEqual(rows["r1"][2], "downloaded")
        self.assertIsNotNone(rows["r1"][3])

        # chunk_size=2 → 3 筆下載輪替為 2 個檔
        files = sorted(f for f in os.listdir(self.out_dir)
                       if f.endswith(".jsonl.gz"))
        self.assertEqual(files, [f"replays-{FMT}-00000.jsonl.gz",
                                 f"replays-{FMT}-00001.jsonl.gz"])
        recs = self.read_chunk_records()
        self.assertEqual(sorted(r["id"] for r in recs), ["r1", "r2", "r3"])
        self.assertTrue(all(r["seed_userid"] == "alice" for r in recs))

        # alice 完成（done=1）；bob 也跑過 page1 空 → done=1
        curs = self.query("SELECT userid, done FROM cursors")
        self.assertEqual(dict(curs), {"alice": 1, "bob": 1})

    def test_bo3_ladder_uses_base_format(self):
        tr = FakeTransport(lambda url: json_resp({"toplist": []}))
        crawler = cr.ReplayCrawler(tr, self.make_limiter(), self.make_cfg())
        try:
            crawler.run(None)
        finally:
            crawler.close()
        self.assertIn(f"ladder/{LADDER_FMT}.json", tr.calls[0])
        self.assertNotIn("regmdbo3.json", tr.calls[0])


class TestResumeAndDedupe(CrawlerTestBase):
    def test_max_replays_budget_resume_without_refetch(self):
        pages = {1: [{"id": "r1", "rating": 1800, "uploadtime": 1},
                     {"id": "r2", "rating": 1800, "uploadtime": 2}]}
        replays = {k: replay_obj(k) for k in ("r1", "r2")}

        def handler(url):
            if "search.json" in url:
                page = int(url.split("page=")[1])
                return json_resp(pages.get(page, []))
            rid = url.rsplit("/", 1)[1].split(".")[0]
            return json_resp(replays[rid])

        tr = FakeTransport(handler)
        # 第一次：總上限 1 → 只抓 r1，游標停在 page 1
        crawler = cr.ReplayCrawler(
            tr, self.make_limiter(), self.make_cfg(max_replays=1))
        try:
            st1 = crawler.run(["alice"])
        finally:
            crawler.close()
        self.assertEqual(st1["downloaded"], 1)
        self.assertEqual(self.query("SELECT next_page, done FROM cursors"),
                         [(1, 0)])

        # 第二次：續抓 → 不重抓 r1，抓 r2，page2 空 → done
        crawler = cr.ReplayCrawler(tr, self.make_limiter(), self.make_cfg())
        try:
            st2 = crawler.run(["alice"])
        finally:
            crawler.close()
        self.assertEqual(st2["downloaded"], 1)
        self.assertEqual(st2["already_indexed"], 1)
        self.assertEqual(self.query("SELECT next_page, done FROM cursors"),
                         [(2, 1)])
        replay_fetches = [u for u in tr.calls
                          if "replay.pokemonshowdown.com/" in u
                          and "search.json" not in u]
        self.assertEqual(len(replay_fetches), 2)
        self.assertEqual(len(set(replay_fetches)), 2)

        # 第三次：done 使用者不再發任何搜尋請求
        before = len(tr.calls)
        crawler = cr.ReplayCrawler(tr, self.make_limiter(), self.make_cfg())
        try:
            st3 = crawler.run(["alice"])
        finally:
            crawler.close()
        self.assertEqual(len(tr.calls), before)
        self.assertEqual(st3["users_skipped_done"], 1)

    def test_max_pages_per_user_cursor(self):
        calls = []

        def handler(url):
            calls.append(url)
            page = int(url.split("page=")[1])
            if page == 1:
                return json_resp([{"id": "r1", "rating": 1, "uploadtime": 1}])
            if page == 2:
                return json_resp([{"id": "r2", "rating": 1, "uploadtime": 2}])
            return json_resp([])

        tr = FakeTransport(handler)
        # 無 replay 抓取需求：r1/r2 先標記為已索引（skipped_rating 非 pending）
        db = sqlite3.connect(self.index)
        db.execute("CREATE TABLE replays (replay_id TEXT PRIMARY KEY, "
                   "format TEXT, rating REAL, uploadtime INTEGER, "
                   "has_showteam INTEGER, status TEXT, chunk_file TEXT, "
                   "fetched_at INTEGER)")
        db.executemany("INSERT INTO replays VALUES(?,?,?,?,0,?,NULL,0)",
                       [("r1", FMT, 1, 1, "skipped_rating"),
                        ("r2", FMT, 1, 2, "skipped_rating")])
        db.commit()
        db.close()
        crawler = cr.ReplayCrawler(
            tr, self.make_limiter(), self.make_cfg(max_pages_per_user=1))
        try:
            crawler.run(["alice"])
        finally:
            crawler.close()
        self.assertEqual(self.query("SELECT next_page, done FROM cursors"),
                         [(2, 0)])
        self.assertEqual(len(calls), 1)
        self.assertIn("page=1", calls[0])

    def test_pending_row_recovered(self):
        db = sqlite3.connect(self.index)
        db.execute("CREATE TABLE replays (replay_id TEXT PRIMARY KEY, "
                   "format TEXT, rating REAL, uploadtime INTEGER, "
                   "has_showteam INTEGER, status TEXT, chunk_file TEXT, "
                   "fetched_at INTEGER)")
        db.execute("INSERT INTO replays VALUES('r1',?,1,1,0,'pending',NULL,0)",
                   (FMT,))
        db.commit()
        db.close()

        def handler(url):
            if "search.json" in url:
                page = int(url.split("page=")[1])
                return json_resp(
                    [{"id": "r1", "rating": 1, "uploadtime": 1}]
                    if page == 1 else [])
            return json_resp(replay_obj("r1"))

        tr = FakeTransport(handler)
        crawler = cr.ReplayCrawler(tr, self.make_limiter(), self.make_cfg())
        try:
            st = crawler.run(["alice"])
        finally:
            crawler.close()
        self.assertEqual(st["downloaded"], 1)
        self.assertEqual(self.query("SELECT status FROM replays"), [("downloaded",)])


class TestRetryAndAbort(CrawlerTestBase):
    def test_retry_after_honored(self):
        state = {"n": 0}

        def handler(url):
            state["n"] += 1
            if state["n"] == 1:
                return cr.Response(429, {"retry-after": "7"}, b"")
            return cr.Response(200, {}, b"ok")

        tr = FakeTransport(handler)
        cfg = self.make_cfg()
        crawler = cr.ReplayCrawler(tr, self.make_limiter(), cfg)
        try:
            resp = crawler.fetch("http://x")
        finally:
            crawler.close()
        self.assertEqual(resp.body, b"ok")
        self.assertIn(7.0, self.clock.sleeps)

    def test_backoff_sequence_then_fail(self):
        tr = FakeTransport(lambda url: cr.Response(503, {}, b""))
        cfg = self.make_cfg(max_retries=2)
        crawler = cr.ReplayCrawler(tr, self.make_limiter(), cfg)
        try:
            with self.assertRaises(cr.FetchFailed) as ctx:
                crawler.fetch("http://x")
        finally:
            crawler.close()
        self.assertEqual(ctx.exception.status, 503)
        self.assertEqual([s for s in self.clock.sleeps if s >= 5], [5.0, 15.0])
        self.assertEqual(len(tr.calls), 3)   # 1 首發 + 2 重試

    def test_transport_error_retryable(self):
        state = {"n": 0}

        def handler(url):
            state["n"] += 1
            if state["n"] == 1:
                raise cr.TransportError("boom")
            return cr.Response(200, {}, b"ok")

        tr = FakeTransport(handler)
        crawler = cr.ReplayCrawler(tr, self.make_limiter(), self.make_cfg())
        try:
            self.assertEqual(crawler.fetch("http://x").body, b"ok")
        finally:
            crawler.close()
        self.assertIn(5.0, self.clock.sleeps)

    def test_consecutive_429_aborts_safely_and_persists(self):
        replays = {"r1": replay_obj("r1"), "r2": replay_obj("r2")}

        def handler(url):
            if "search.json" in url:
                page = int(url.split("page=")[1])
                return json_resp(
                    [{"id": "r1", "rating": 1, "uploadtime": 1},
                     {"id": "r2", "rating": 1, "uploadtime": 2}]
                    if page == 1 else [])
            if url.endswith("r1.json"):
                return json_resp(replays["r1"])
            return cr.Response(429, {"retry-after": "1"}, b"")

        tr = FakeTransport(handler)
        crawler = cr.ReplayCrawler(
            tr, self.make_limiter(),
            self.make_cfg(max_consecutive_429=2))
        try:
            with self.assertRaises(cr.RateLimitAbort):
                crawler.run(["alice"])
            stats = crawler.stats
        finally:
            crawler.close()
        self.assertEqual(stats["downloaded"], 1)
        # r1 已持久化、r2 無 pending 殘留（可續抓）
        rows = dict(self.query("SELECT replay_id, status FROM replays"))
        self.assertEqual(rows, {"r1": "downloaded"})
        recs = self.read_chunk_records()
        self.assertEqual([r["id"] for r in recs], ["r1"])

    def test_main_exit_code_2_on_rate_limit(self):
        def handler(url):
            if "search.json" in url:
                return json_resp([{"id": "r1", "rating": 1, "uploadtime": 1}])
            return cr.Response(429, {"retry-after": "1"}, b"")

        tr = FakeTransport(handler)
        lim = cr.Limiter(clock=self.clock.clock, sleep=self.clock.sleep)
        rc = cr.main(["--format", FMT, "--users", "alice",
                      "--index", self.index, "--out-dir", self.out_dir,
                      "--max-consecutive-429", "1",
                      "--max-retries", "0"],
                     transport=tr, limiter=lim)
        self.assertEqual(rc, 2)

    def test_replay_404_skipped_and_continues(self):
        replays = {"r2": replay_obj("r2")}

        def handler(url):
            if "search.json" in url:
                page = int(url.split("page=")[1])
                return json_resp(
                    [{"id": "r1", "rating": 1, "uploadtime": 1},
                     {"id": "r2", "rating": 1, "uploadtime": 2}]
                    if page == 1 else [])
            if url.endswith("r1.json"):
                return cr.Response(404, {}, b"")
            return json_resp(replays["r2"])

        tr = FakeTransport(handler)
        crawler = cr.ReplayCrawler(tr, self.make_limiter(), self.make_cfg())
        try:
            st = crawler.run(["alice"])
        finally:
            crawler.close()
        self.assertEqual(st["downloaded"], 1)
        self.assertEqual(st["skipped"], 1)
        rows = dict(self.query("SELECT replay_id, status FROM replays"))
        self.assertEqual(rows, {"r1": "skipped_http_404",
                                "r2": "downloaded"})

    def test_min_rating_filter(self):
        def handler(url):
            if "search.json" in url:
                page = int(url.split("page=")[1])
                return json_resp(
                    [{"id": "low", "rating": 1500, "uploadtime": 1}]
                    if page == 1 else [])
            return json_resp({})

        tr = FakeTransport(handler)
        crawler = cr.ReplayCrawler(
            tr, self.make_limiter(), self.make_cfg(min_rating=1700))
        try:
            st = crawler.run(["alice"])
        finally:
            crawler.close()
        self.assertEqual(st["skipped"], 1)
        self.assertEqual(self.query("SELECT status FROM replays"),
                         [("skipped_rating",)])
        self.assertFalse(any("low.json" in u for u in tr.calls))


class TestMainCli(CrawlerTestBase):
    def test_main_end_to_end(self):
        def handler(url):
            if "search.json" in url:
                page = int(url.split("page=")[1])
                return json_resp(
                    [{"id": "r1", "rating": 1800, "uploadtime": 1}]
                    if page == 1 else [])
            return json_resp(replay_obj("r1"))

        tr = FakeTransport(handler)
        lim = cr.Limiter(clock=self.clock.clock, sleep=self.clock.sleep,
                         rng=random.Random(3))
        rc = cr.main(["--format", FMT, "--users", "alice",
                      "--index", self.index, "--out-dir", self.out_dir],
                     transport=tr, limiter=lim)
        self.assertEqual(rc, 0)
        recs = self.read_chunk_records()
        self.assertEqual([r["id"] for r in recs], ["r1"])


if __name__ == "__main__":
    unittest.main(verbosity=2)
