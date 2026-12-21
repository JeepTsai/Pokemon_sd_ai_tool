#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""mega_prior.py — 招式條件式 Mega 時機先驗查表（inference/eval 共用）。

表由 `data/scripts/build_mega_timing_prior.py` 產生
（`data/static/mega_timing_prior_v1.json`）。
"""
from __future__ import annotations

import json
import os

REPO = os.path.abspath(os.path.join(os.path.dirname(__file__),
                                    os.pardir, os.pardir))
DEFAULT_PATH = os.path.join(REPO, "data", "static",
                            "mega_timing_prior_v1.json")
_CACHE = {}


def load_mega_prior(path: str | None = None) -> dict:
    p = path or DEFAULT_PATH
    if p not in _CACHE:
        with open(p, encoding="utf-8") as fp:
            _CACHE[p] = json.load(fp)
    return _CACHE[p]


def mega_prior_prob(species_id: int, move_id: int,
                    path: str | None = None) -> float:
    tab = load_mega_prior(path)
    prior = float(tab.get("prior", 0.71))
    a = float(tab.get("move_alpha", 5.0))
    b = float(tab.get("species_move_alpha", 2.0))
    no_m, yes_m = tab.get("moves", {}).get(str(int(move_id)), [0, 0])
    p1 = (yes_m + a * prior) / (yes_m + no_m + a)
    no_s, yes_s = tab.get("species_moves", {}).get(
        f"{int(species_id)}:{int(move_id)}", [0, 0])
    return (yes_s + b * p1) / (yes_s + no_s + b)
