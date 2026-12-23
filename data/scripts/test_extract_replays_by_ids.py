#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""test_extract_replays_by_ids.py -- extraction tool unit tests."""
from __future__ import annotations

import gzip
import json
import os
import sys
import tempfile
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
if HERE not in sys.path:
    sys.path.insert(0, HERE)

import extract_replays_by_ids as ex  # noqa: E402


class ExtractTest(unittest.TestCase):
    def test_extract_selects_ids_and_sorts(self):
        with tempfile.TemporaryDirectory() as td:
            raw = os.path.join(td, "raw")
            os.makedirs(raw)
            recs = [
                {"id": "c", "log": "x"},
                {"id": "a", "log": "y"},
                {"id": "b", "log": "z"},
            ]
            with gzip.open(os.path.join(raw, "chunk1.jsonl.gz"), "wt",
                           encoding="utf-8") as fp:
                for r in recs[:2]:
                    fp.write(json.dumps(r) + "\n")
            with gzip.open(os.path.join(raw, "chunk2.jsonl.gz"), "wt",
                           encoding="utf-8") as fp:
                fp.write(json.dumps(recs[2]) + "\n")
            ids_file = os.path.join(td, "ids.txt")
            with open(ids_file, "w", encoding="utf-8") as fp:
                fp.write("c\na\n")
            out = os.path.join(td, "out.jsonl.gz")
            rc = ex.main(["--ids-file", ids_file, "--raw-dir", raw, "--out", out])
            self.assertEqual(rc, 0)
            got = []
            with gzip.open(out, "rt", encoding="utf-8") as fp:
                for line in fp:
                    got.append(json.loads(line))
            self.assertEqual([r["id"] for r in got], ["a", "c"])
            self.assertEqual(got[1]["log"], "x")

    def test_duplicate_id_first_occurrence_wins(self):
        with tempfile.TemporaryDirectory() as td:
            raw = os.path.join(td, "raw")
            os.makedirs(raw)
            with gzip.open(os.path.join(raw, "a.jsonl.gz"), "wt",
                           encoding="utf-8") as fp:
                fp.write(json.dumps({"id": "x", "v": 1}) + "\n")
            with gzip.open(os.path.join(raw, "b.jsonl.gz"), "wt",
                           encoding="utf-8") as fp:
                fp.write(json.dumps({"id": "x", "v": 2}) + "\n")
            found, files = ex.scan_raw(raw, {"x"})
            self.assertEqual(found["x"]["v"], 1)
            self.assertEqual(len(files), 2)

    def test_missing_id_fails_by_default(self):
        with tempfile.TemporaryDirectory() as td:
            raw = os.path.join(td, "raw")
            os.makedirs(raw)
            with gzip.open(os.path.join(raw, "a.jsonl.gz"), "wt",
                           encoding="utf-8") as fp:
                fp.write(json.dumps({"id": "x"}) + "\n")
            ids_file = os.path.join(td, "ids.txt")
            with open(ids_file, "w", encoding="utf-8") as fp:
                fp.write("x\nnope\n")
            out = os.path.join(td, "out.jsonl.gz")
            with self.assertRaises(SystemExit):
                ex.main(["--ids-file", ids_file, "--raw-dir", raw, "--out", out])
            self.assertFalse(os.path.exists(out))
            rc = ex.main(["--ids-file", ids_file, "--raw-dir", raw, "--out", out,
                          "--allow-missing"])
            self.assertEqual(rc, 0)
            n = sum(1 for _ in gzip.open(out, "rt", encoding="utf-8"))
            self.assertEqual(n, 1)


if __name__ == "__main__":
    unittest.main(verbosity=2)
