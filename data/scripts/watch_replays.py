#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""watch_replays.py — 增量抓取「最近公開」高分 Reg M-D replays。

不同於 crawl_replays.py 以天梯 Top users 逐頁往歷史爬（cursor done 後不會
再看新上傳），本腳本每次只掃 Showdown search.json 的 format-wide 最近頁
（page=1..N），只下載尚未索引且 rating >= --min-rating 的 replay，寫入同一個
data/raw/replay_index.sqlite 與 data/raw/replays/*.jsonl.gz，可供既有的
parse_replay / build_bc_dataset / audit_human_replays 流程使用。

建議排程：每小時一次（--pages 6 約覆蓋最近 60~70 分鐘，--min-rating 1500）。
"""
from __future__ import annotations

import argparse
import dataclasses
import io
import json
import os
import random
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
if HERE not in sys.path:
    sys.path.insert(0, HERE)

from crawl_replays import (  # noqa: E402
    CrawlConfig, Limiter, ReplayCrawler, UrllibTransport, RateLimitAbort,
    FetchFailed, DEFAULT_INDEX, DEFAULT_OUT_DIR,
)

FORMAT_SEARCH_URL = (
    "https://replay.pokemonshowdown.com/search.json?format={format}&page={page}"
)


def main(argv=None):
    try:
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
        sys.stderr.reconfigure(encoding="utf-8", errors="replace")
    except AttributeError:
        pass
    ap = argparse.ArgumentParser()
    ap.add_argument("--format", default="gen9championsvgc2026regmd")
    ap.add_argument("--index", default=DEFAULT_INDEX)
    ap.add_argument("--out-dir", default=DEFAULT_OUT_DIR)
    ap.add_argument("--pages", type=int, default=6,
                    help="scans recent search pages 1..N")
    ap.add_argument("--min-rating", type=float, default=1500.0)
    ap.add_argument("--max-downloads", type=int, default=200)
    ap.add_argument("--chunk-size", type=int, default=500)
    ap.add_argument("--min-interval", type=float, default=0.6)
    ap.add_argument("--jitter-min", type=float, default=0.1)
    ap.add_argument("--jitter-max", type=float, default=0.4)
    ap.add_argument("--timeout", type=float, default=30.0)
    ap.add_argument("--max-retries", type=int, default=5)
    ap.add_argument("--max-consecutive-429", type=int, default=3)
    ap.add_argument("--seed", type=int, default=None)
    args = ap.parse_args(argv)
    cfg = CrawlConfig(
        format=args.format, index_path=args.index, out_dir=args.out_dir,
        min_rating=args.min_rating, chunk_size=args.chunk_size,
        max_retries=args.max_retries,
        max_consecutive_429=args.max_consecutive_429,
    )
    transport = UrllibTransport(timeout=args.timeout)
    limiter = Limiter(min_interval=args.min_interval,
                      jitter_min=args.jitter_min,
                      jitter_max=args.jitter_max,
                      rng=random.Random(args.seed))
    crawler = ReplayCrawler(transport, limiter, cfg)
    stats = crawler.stats
    new_items = []
    seen_ids = set()
    rc = 0
    try:
        for page in range(1, max(1, args.pages) + 1):
            url = FORMAT_SEARCH_URL.format(
                format=args.format.replace(" ", "%20"), page=page)
            resp = crawler.fetch(url)
            try:
                items = json.loads(resp.body)
            except ValueError:
                raise FetchFailed(f"search.json invalid JSON: {url}")
            if not isinstance(items, list) or not items:
                break
            for item in items:
                if not isinstance(item, dict):
                    continue
                rid = item.get("id")
                if not rid or rid in seen_ids:
                    continue
                seen_ids.add(rid)
                rating = float(item.get("rating") or 0)
                if rating < args.min_rating:
                    stats["skipped"] += 1
                    continue
                if crawler._is_indexed(rid):
                    stats["already_indexed"] += 1
                    continue
                if len(new_items) >= args.max_downloads:
                    break
                new_items.append(item)
            if len(new_items) >= args.max_downloads:
                break
        for item in new_items:
            rid = item.get("id")
            try:
                got = crawler._crawl_replay(item, args.format,
                                            item.get("seed_userid") or
                                            (item.get("players") or ["?"])[0])
            except FetchFailed as exc:
                print(f"[watch] fetch fail {rid}: {exc}", file=sys.stderr)
                continue
            if got:
                stats["search_hits"] += 1
    except RateLimitAbort as exc:
        print(f"[watch] rate-limit abort: {exc}", file=sys.stderr)
        rc = 2
    except FetchFailed as exc:
        print(f"[watch] failed: {exc}", file=sys.stderr)
        rc = 1
    finally:
        crawler.close()
    print("[watch] summary " + json.dumps(stats, ensure_ascii=False,
                                          sort_keys=True))
    print("[watch] new_candidates=%d" % len(new_items))
    return rc


if __name__ == "__main__":
    raise SystemExit(main())
