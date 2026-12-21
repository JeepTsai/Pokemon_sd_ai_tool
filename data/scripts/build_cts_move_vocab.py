#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""build_cts_move_vocab.py — 由 replay reveal_events 建 auxiliary move vocab。

輸出 `data/static/cts_move_vocab_v1.json`：出現頻率最高 128 個招式 ID
（供 CTS PU auxiliary move-set prediction head 的 multi-label 詞彙）。
"""
from __future__ import annotations

import argparse
import collections
import glob
import gzip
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

OUT_PATH = os.path.join(REPO, "data", "static", "cts_move_vocab_v1.json")


def main(argv=None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("paths", nargs="*")
    ap.add_argument("--vocab-size", type=int, default=128)
    ap.add_argument("--out", default=OUT_PATH)
    args = ap.parse_args(argv)
    paths = args.paths or sorted(glob.glob(os.path.join(
        REPO, "data", "raw", "replays", "*.jsonl.gz")))
    tables = r2s.StaticTables()
    counts = collections.Counter()
    for path in paths:
        if path.endswith(".gz"):
            with gzip.open(path, "rt", encoding="utf-8") as fp:
                lines = fp
                for line in lines:
                    if not line.strip():
                        continue
                    try:
                        rec = json.loads(line)
                        parsed = pr.parse_replay_record(rec)
                    except Exception:
                        continue
                    for ev in parsed.get("reveal_events") or []:
                        if ev.get("kind") != "move":
                            continue
                        try:
                            mid = tables.move_id(ev.get("value") or "")
                        except Exception:
                            continue
                        counts[mid] += 1
        else:
            with open(path, encoding="utf-8") as fp:
                data = json.load(fp)
            recs = data if isinstance(data, list) else [data]
            for rec in recs:
                try:
                    parsed = pr.parse_replay_record(rec)
                except Exception:
                    continue
                for ev in parsed.get("reveal_events") or []:
                    if ev.get("kind") != "move":
                        continue
                    try:
                        mid = tables.move_id(ev.get("value") or "")
                    except Exception:
                        continue
                    counts[mid] += 1
    moves = [int(m) for m, _ in counts.most_common(args.vocab_size)]
    payload = {
        "format": "cts_move_vocab_v1",
        "vocab_size": len(moves),
        "moves": moves,
        "counts": {str(m): int(counts[m]) for m in moves},
    }
    with open(args.out, "w", encoding="utf-8") as fp:
        json.dump(payload, fp, ensure_ascii=False, separators=(",", ":"))
    print(f"[cts_vocab] moves={len(moves)} top={moves[:5]} "
          f"bytes={os.path.getsize(args.out)}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
