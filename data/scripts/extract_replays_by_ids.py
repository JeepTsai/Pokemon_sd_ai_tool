#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""extract_replays_by_ids.py -- pull selected raw replay records by replay_id.

Scans gzipped raw JSONL chunks (data/raw/replays/*.jsonl.gz by default) and
writes a single gzipped JSONL containing the records whose "id" is in the
requested set (sorted by id). The requested ids can come from one or more
bc_npz_v1 files (--from-npz, non-synthetic ids only) and/or a text file
(--ids-file, one id per line).

Usage:
  python data/scripts/extract_replays_by_ids.py \
      --ids-file ids.txt --raw-dir data/raw/replays --out subset.jsonl.gz
  python data/scripts/extract_replays_by_ids.py \
      --from-npz data/datasets/foo.npz --out subset.jsonl.gz
"""
from __future__ import annotations

import argparse
import gzip
import json
import os
import sys


def collect_ids(from_npz=(), ids_files=()):
    ids = set()
    for p in from_npz:
        import numpy as np
        d = np.load(p, allow_pickle=False)
        if "replay_ids" not in d.files:
            raise ValueError("npz has no replay_ids: %s" % p)
        for r in d["replay_ids"]:
            s = str(r)
            if not s.startswith("syn_"):
                ids.add(s)
    for p in ids_files:
        with open(p, encoding="utf-8-sig") as fp:
            for line in fp:
                s = line.strip()
                if s:
                    ids.add(s)
    return ids


def scan_raw(raw_dir, ids):
    """Return {id: record} for requested ids found in raw_dir/*.jsonl.gz."""
    import glob
    wanted = set(ids)
    found = {}
    files = sorted(glob.glob(os.path.join(raw_dir, "*.jsonl.gz")))
    for p in files:
        with gzip.open(p, "rt", encoding="utf-8", errors="replace") as fp:
            for line in fp:
                line = line.strip()
                if not line:
                    continue
                try:
                    d = json.loads(line)
                except ValueError:
                    continue
                rid = str(d.get("id"))
                if rid in wanted and rid not in found:
                    found[rid] = d
    return found, files


def write_jsonl_gz(path, records_by_id, ids):
    d = os.path.dirname(os.path.abspath(path))
    if d:
        os.makedirs(d, exist_ok=True)
    with gzip.open(path, "wt", encoding="utf-8") as fp:
        for rid in sorted(ids):
            rec = records_by_id.get(rid)
            if rec is not None:
                fp.write(json.dumps(rec, ensure_ascii=False) + "\n")


def main(argv=None):
    ap = argparse.ArgumentParser(description="extract raw replays by id")
    ap.add_argument("--from-npz", action="append", default=[],
                    help="bc_npz_v1 file to take replay_ids from (repeatable)")
    ap.add_argument("--ids-file", action="append", default=[],
                    help="text file with one replay_id per line (repeatable)")
    ap.add_argument("--raw-dir", default=os.path.join(
        os.path.dirname(os.path.abspath(__file__)), os.pardir, "raw", "replays"))
    ap.add_argument("--out", required=True)
    ap.add_argument("--allow-missing", action="store_true",
                    help="do not fail when some requested ids are not found")
    args = ap.parse_args(argv)
    ids = collect_ids(args.from_npz, args.ids_file)
    if not ids:
        raise SystemExit("no replay ids requested")
    found, files = scan_raw(os.path.abspath(args.raw_dir), ids)
    missing = sorted(ids - set(found))
    print("[extract] chunks=%d requested=%d found=%d missing=%d" % (
        len(files), len(ids), len(found), len(missing)))
    for rid in missing[:20]:
        print("[extract] missing:", rid)
    if missing and not args.allow_missing:
        raise SystemExit("[extract] missing %d requested replays" % len(missing))
    write_jsonl_gz(args.out, found, ids)
    print("[extract] wrote", args.out, "records", len(found))
    return 0


if __name__ == "__main__":
    sys.exit(main())
