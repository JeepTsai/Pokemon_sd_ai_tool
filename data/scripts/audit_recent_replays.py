#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""audit_recent_replays.py — 取出最近新增的高分 replay，重建 NPZ 並跑人類決策 audit。

供 6 小時一次的分析 subagent 使用：
  1. 從 replay_index.sqlite 找 fetched_at 在最近 --since-hours 內、
     rating >= --min-rating 的已下載 replay（依 rating 高到低取前 N 筆）。
  2. 從 data/raw/replays/*.jsonl.gz 抽出這些 replay 記錄成暫存 jsonl.gz。
  3. 呼叫 build_bc_dataset.py 產生最近 NPZ。
  4. 呼叫 audit_human_replays.py 產生 markdown 報告。
  5. 印出摘要與報告路徑（不改 repo 追蹤檔）。
"""
from __future__ import annotations

import argparse
import gzip
import json
import os
import sqlite3
import subprocess
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.abspath(os.path.join(HERE, os.pardir, os.pardir))
DEFAULT_INDEX = os.path.join(REPO, "data", "raw", "replay_index.sqlite")
DEFAULT_ONNX = os.path.join(
    os.environ.get("TEMP", r"C:\Users\jepk0\AppData\Local\Temp"),
    "opencode", "kaggle_export", "output_ppo3", "bc_v34.onnx")


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("--since-hours", type=float, default=6.0)
    ap.add_argument("--min-rating", type=float, default=1500.0)
    ap.add_argument("--max-replays", type=int, default=150)
    ap.add_argument("--onnx", default=DEFAULT_ONNX if os.path.exists(
        DEFAULT_ONNX) else None)
    ap.add_argument("--index", default=DEFAULT_INDEX)
    ap.add_argument("--out-dir", default=os.path.join(
        os.environ.get("TEMP", r"C:\Users\jepk0\AppData\Local\Temp"),
        "opencode", "replay_audit_6h"))
    ap.add_argument("--stamp", default=None)
    args = ap.parse_args(argv)
    if not args.onnx or not os.path.exists(args.onnx):
        raise SystemExit("--onnx not found: %s" % args.onnx)
    now = int(time.time())
    cutoff = now - int(args.since_hours * 3600)
    con = sqlite3.connect(args.index)
    rows = con.execute(
        "SELECT replay_id, rating, chunk_file FROM replays "
        "WHERE status='downloaded' AND rating>=? AND fetched_at>=? "
        "ORDER BY rating DESC, fetched_at DESC LIMIT ?",
        (float(args.min_rating), cutoff, int(args.max_replays))).fetchall()
    con.close()
    if not rows:
        print("[recent-audit] no new replays in last %g hours (rating>=%g)" % (
            args.since_hours, args.min_rating))
        return 0
    stamp = args.stamp or time.strftime("%Y%m%d_%H%M%S", time.localtime(now))
    out_dir = os.path.join(args.out_dir, stamp)
    os.makedirs(out_dir, exist_ok=True)
    by_chunk = {}
    need = {}
    for rid, rating, chunk in rows:
        if not chunk:
            continue
        by_chunk.setdefault(chunk, set()).add(rid)
        need[rid] = float(rating) if rating is not None else 0.0
    extracted = {}
    for chunk, ids in by_chunk.items():
        path = chunk
        if not os.path.isabs(path):
            path = os.path.join(REPO, path)
        if not os.path.exists(path):
            continue
        with gzip.open(path, "rt", encoding="utf-8", errors="replace") as gz:
            for ln in gz:
                ln = ln.strip()
                if not ln:
                    continue
                try:
                    rec = json.loads(ln)
                except json.JSONDecodeError:
                    continue
                rid = rec.get("id")
                if rid in ids:
                    extracted[rid] = rec
                    if len(extracted) >= len(need):
                        break
    if not extracted:
        print("[recent-audit] no replay records extracted from chunks")
        return 0
    recent_gz = os.path.join(out_dir, "recent_replays.jsonl.gz")
    with gzip.open(recent_gz, "wt", encoding="utf-8") as fp:
        for rid in need:
            rec = extracted.get(rid)
            if rec is not None:
                fp.write(json.dumps(rec, ensure_ascii=False) + "\n")
    npz_path = os.path.join(out_dir, "recent_bc.npz")
    report_path = os.path.join(out_dir, "human_audit.md")
    build_cmd = [
        sys.executable, os.path.join(HERE, "build_bc_dataset.py"),
        recent_gz, "--out", npz_path, "--infer-stat-points",
        "--obs-mode", "auto", "--include-partial",
    ]
    print("[recent-audit] build:", " ".join(build_cmd))
    rc = subprocess.call(build_cmd)
    if rc != 0:
        print("[recent-audit] build_bc_dataset failed rc=%d" % rc)
        return rc
    audit_cmd = [
        sys.executable, os.path.join(HERE, "audit_human_replays.py"),
        "--npz", npz_path, "--onnx", args.onnx,
        "--min-rating", str(args.min_rating),
        "--out", report_path,
    ]
    print("[recent-audit] audit:", " ".join(audit_cmd))
    rc = subprocess.call(audit_cmd)
    if rc != 0:
        print("[recent-audit] audit_human_replays failed rc=%d" % rc)
        return rc
    print("[recent-audit] new_replays=%d out_dir=%s" % (
        len(extracted), out_dir))
    print("[recent-audit] report=%s" % report_path)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
