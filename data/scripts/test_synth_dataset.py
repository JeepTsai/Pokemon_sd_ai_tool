#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Regression tests for synthetic tactic dataset invariants and merge checks.

Covers 2026-12-22 fixes:
  - synthetic rows carry win=-1 (unknown) so value BCE ignores template rows;
  - replay_turns has one entry per synthetic variant (matches replay_ids);
  - merge_bc_datasets rejects replay_turns/replay_ids length mismatch.
"""
from __future__ import annotations

import os
import sys
import tempfile
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
REPO_ROOT = os.path.abspath(os.path.join(HERE, os.pardir, os.pardir))
for p in (HERE, REPO_ROOT):
    if p not in sys.path:
        sys.path.insert(0, p)

import numpy as np  # noqa: E402

import gen_tactic_dataset as gtd  # noqa: E402
import merge_bc_datasets as mbd  # noqa: E402


class TestSynthDatasetInvariants(unittest.TestCase):
    def test_synth_win_unknown_and_replay_turns_aligned(self):
        with tempfile.TemporaryDirectory() as td:
            out = os.path.join(td, "synth.npz")
            rc = gtd.main([
                "--out", out,
                "--n-per-template", "1",
                "--ally-variants", "1",
                "--protect-variants", "2",
                "--switch-variants", "2",
                "--ots-only",
            ])
            self.assertEqual(rc, 0)
            with np.load(out, allow_pickle=False) as dz:
                self.assertGreater(int(dz["ids"].shape[0]), 0)
                n_replays = int(dz["replay_ids"].shape[0])
                self.assertEqual(int(dz["replay_turns"].shape[0]), n_replays)
                self.assertTrue(np.all(dz["win"] == -1))
                self.assertEqual(int(dz["sample_weight"].shape[0]),
                                 int(dz["ids"].shape[0]))
                self.assertEqual(int(dz["replay_idx"].max()) + 1, n_replays)
                bad = {k: dz[k] for k in dz.files}
            # merge invariant: corrupt synth replay_turns -> merge must reject
            bad["replay_turns"] = bad["replay_turns"][:-1]
            bad_path = os.path.join(td, "bad_synth.npz")
            np.savez_compressed(bad_path, **bad)
            merged = os.path.join(td, "merged.npz")
            with self.assertRaises(ValueError):
                mbd.main(["--real", out, "--synth", bad_path,
                          "--out", merged])

            # valid merge preserves aligned replay_turns and unknown wins
            ok_path = os.path.join(td, "merged_ok.npz")
            self.assertEqual(mbd.main(["--real", out, "--synth", out,
                                       "--out", ok_path]), 0)
            with np.load(ok_path, allow_pickle=False) as m:
                self.assertEqual(int(m["replay_turns"].shape[0]),
                                 int(m["replay_ids"].shape[0]))
                self.assertTrue(np.all(m["win"] == -1))


if __name__ == "__main__":
    unittest.main()
