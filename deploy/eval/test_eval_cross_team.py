#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""test_eval_cross_team.py -- sanity tests for audit/archetype constants."""
from __future__ import annotations

import csv
import os
import sys
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.abspath(os.path.join(HERE, os.pardir, os.pardir))
for p in (HERE, REPO, os.path.join(REPO, "deploy", "inference"),
          os.path.join(REPO, "data", "scripts")):
    if p not in sys.path:
        sys.path.insert(0, p)

import eval_cross_team as ect  # noqa: E402


def _ability_ids():
    path = os.path.join(REPO, "data", "static", "abilities.csv")
    with open(path, encoding="utf-8-sig", newline="") as fp:
        return {(r.get("name") or "").strip().lower():
                int(r["ability_id"]) for r in csv.DictReader(fp)}


def _move_ids():
    path = os.path.join(REPO, "data", "static", "moves.csv")
    with open(path, encoding="utf-8-sig", newline="") as fp:
        return {(r.get("name") or "").strip().lower():
                int(r["move_id"]) for r in csv.DictReader(fp)}


class EvalCrossTeamConstantsTest(unittest.TestCase):
    def test_weather_ability_ids_match_static_table(self):
        ab = _ability_ids()
        self.assertEqual(ect.DRIZZLE, ab["drizzle"])
        self.assertEqual(ect.DROUGHT, ab["drought"])
        self.assertEqual(ect.SANDSTREAM, ab["sand stream"])
        self.assertEqual(ect.SNOWWARNING, ab["snow warning"])
        # Regression: 73 is White Smoke and 81 is Snow Cloak, not weather.
        self.assertNotEqual(ect.DROUGHT, ab["white smoke"])
        self.assertNotEqual(ect.SNOWWARNING, ab["snow cloak"])

    def test_protect_and_guard_ids(self):
        mv = _move_ids()
        self.assertEqual(ect.PROTECT_IDS, {
            mv["protect"], mv["detect"], mv["spiky shield"],
            mv["baneful bunker"], mv["obstruct"], mv["silk trap"],
            mv["burning bulwark"]})
        self.assertNotIn(mv["endure"], ect.PROTECT_IDS)
        self.assertEqual(ect.GUARD_IDS, {mv["wide guard"], mv["quick guard"]})

    def test_archetype_classification(self):
        ab = _ability_ids()
        def team(abil_ids, moves=()):
            return [{"ability_id": a, "moves": list(moves)} for a in abil_ids]
        self.assertEqual(ect._archetype(team([ab["drizzle"]])), "rain")
        self.assertEqual(ect._archetype(team([ab["drought"]])), "sun")
        self.assertEqual(ect._archetype(team([ab["sand stream"]])), "sand")
        self.assertEqual(ect._archetype(team([ab["snow warning"]])), "snow")
        self.assertEqual(ect._archetype(
            team([ab["intimidate"]], [ect.TRICK_ROOM_ID])), "trick_room")
        self.assertEqual(ect._archetype(team([ab["intimidate"]])), "balance")


if __name__ == "__main__":
    unittest.main(verbosity=2)
