#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""test_audit_search_human_replay.py -- manifest/ids loading tests."""
from __future__ import annotations

import json
import os
import sys
import tempfile
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.abspath(os.path.join(HERE, os.pardir, os.pardir))
if HERE not in sys.path:
    sys.path.insert(0, HERE)

import audit_search_human_replay as audit  # noqa: E402


class AuditSearchHumanReplayIdsTest(unittest.TestCase):
    def test_committed_manifest_loads_31_audited_ids(self):
        path = os.path.join(REPO, "data", "datasets", "holdout_manifests",
                            "ots_search_human_plan011.json")
        ids = audit._ids_from_ids_file(path)
        self.assertEqual(len(ids), 31)
        with open(path, encoding="utf-8") as fp:
            manifest = json.load(fp)
        self.assertEqual(ids, set(manifest["audited_replay_ids"]))

    def test_ids_file_accepts_replay_ids_and_lines(self):
        with tempfile.TemporaryDirectory() as td:
            p = os.path.join(td, "m.json")
            with open(p, "w", encoding="utf-8") as fp:
                json.dump({"replay_ids": ["a", "b"]}, fp)
            self.assertEqual(audit._ids_from_ids_file(p), {"a", "b"})
            p2 = os.path.join(td, "ids.txt")
            with open(p2, "w", encoding="utf-8", newline="\n") as fp:
                fp.write("x\n\ny\n")
            self.assertEqual(audit._ids_from_ids_file(p2), {"x", "y"})


if __name__ == "__main__":
    unittest.main(verbosity=2)
