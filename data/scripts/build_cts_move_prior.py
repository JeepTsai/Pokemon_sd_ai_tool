#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""build_cts_move_prior.py — 從 CTS replay reveal_events 建團隊條件招式先驗。

輸出 `data/static/cts_move_prior_v1.json`：
  species[s].base[m]        = P(move m 在物種 s 招式中 | CTS reveal 統計，平滑)
  species[s].pairs[t][m]    = pair 條件相對 base 的增量（s 與隊友 t 同隊時）
CTS reveal 為 censored（只在招式使用時出現），故用 empirical Bayes 平滑；
OTS showteam 僅作低權重 fallback（公開隊伍表下 tech/資訊差套路分佈不同）。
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

OUT_PATH = os.path.join(REPO, "data", "static", "cts_move_prior_v1.json")


def _iter_records(paths):
    for path in paths:
        if path.endswith(".gz"):
            with gzip.open(path, "rt", encoding="utf-8") as fp:
                for line in fp:
                    if line.strip():
                        yield json.loads(line)
        else:
            with open(path, encoding="utf-8") as fp:
                data = json.load(fp)
            if isinstance(data, list):
                for rec in data:
                    yield rec
            else:
                yield data


def main(argv=None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("paths", nargs="*")
    ap.add_argument("--out", default=OUT_PATH)
    ap.add_argument("--ots-weight", type=float, default=0.25)
    ap.add_argument("--smooth-alpha", type=float, default=1.0)
    ap.add_argument("--pair-smooth", type=float, default=5.0)
    ap.add_argument("--pair-min-n", type=int, default=5)
    ap.add_argument("--pair-min-delta", type=float, default=0.02)
    args = ap.parse_args(argv)
    paths = args.paths or sorted(glob.glob(os.path.join(
        REPO, "data", "raw", "replays", "*.jsonl.gz")))
    tables = r2s.StaticTables()

    n_cts = collections.Counter()
    c_cts = collections.defaultdict(collections.Counter)
    n_pair = collections.Counter()
    c_pair = collections.defaultdict(collections.Counter)
    n_ots = collections.Counter()
    c_ots = collections.defaultdict(collections.Counter)
    global_c = collections.Counter()
    n_records = n_cts_teams = n_ots_teams = 0

    def _sp_id(name):
        try:
            return tables.species_lookup(name)[0]
        except Exception:
            return None

    for rec in _iter_records(paths):
        n_records += 1
        try:
            parsed = pr.parse_replay_record(rec)
        except Exception:
            continue
        st = parsed.get("showteam") or {}
        has_show = bool(st.get("p1")) and bool(st.get("p2"))
        if has_show:
            for side in ("p1", "p2"):
                sets = st.get(side) or []
                if len(sets) < 6:
                    continue
                sids = []
                ok = True
                for s in sets:
                    sid = _sp_id(s.get("species", ""))
                    if sid is None:
                        ok = False
                        break
                    sids.append(sid)
                if not ok:
                    continue
                n_ots_teams += 1
                for s, sid in zip(sets, sids):
                    n_ots[sid] += 1
                    for mv in set(s.get("moves") or []):
                        try:
                            mid = tables.move_id(mv)
                        except Exception:
                            continue
                        c_ots[sid][mid] += 1
                        global_c[mid] += 1
            continue
        # CTS：poke 全 6 物種 + reveal_events
        poke = parsed.get("poke") or {}
        revs = collections.defaultdict(set)
        for ev in parsed.get("reveal_events") or []:
            if ev.get("kind") != "move":
                continue
            side = ev.get("side")
            sid = _sp_id(ev.get("species", ""))
            if side not in ("p1", "p2") or sid is None:
                continue
            try:
                mid = tables.move_id(ev.get("value") or "")
            except Exception:
                continue
            revs[(side, sid)].add(mid)
        for side in ("p1", "p2"):
            sids = []
            for p in (poke.get(side) or [])[:6]:
                sid = _sp_id(p.get("species", ""))
                if sid is not None:
                    sids.append(sid)
            if len(sids) < 2:
                continue
            n_cts_teams += 1
            team_set = list(dict.fromkeys(sids))
            for sid in sids:
                n_cts[sid] += 1
                mvs = revs.get((side, sid), set())
                for mid in mvs:
                    c_cts[sid][mid] += 1
                    global_c[mid] += 1
                for t in team_set:
                    if t == sid:
                        continue
                    n_pair[(sid, t)] += 1
                    for mid in mvs:
                        c_pair[(sid, t)][mid] += 1

    total_mon_teams = sum(n_cts.values()) + max(1, args.ots_weight) * sum(
        n_ots.values())
    g = {m: c / max(1.0, total_mon_teams) for m, c in global_c.items()}
    species_out = {}
    all_species = set(n_cts) | set(n_ots)
    base_rates = {}
    for sid in all_species:
        den = (n_cts[sid] + args.ots_weight * n_ots[sid]
               + args.smooth_alpha)
        moves = set(c_cts[sid]) | set(c_ots[sid])
        base = {}
        for mid in moves:
            num = (c_cts[sid][mid] + args.ots_weight * c_ots[sid][mid]
                   + args.smooth_alpha * g.get(mid, 0.0))
            p = max(0.0, min(1.0, num / max(1e-9, den)))
            if p > 1e-4:
                base[mid] = round(p, 5)
        base_rates[sid] = base
    n_pairs_kept = n_deltas = 0
    for (sid, tid), npair in n_pair.items():
        if npair < args.pair_min_n:
            continue
        base = base_rates.get(sid, {})
        cand = set(c_pair[(sid, tid)]) | set(base)
        deltas = {}
        for mid in cand:
            b = base.get(mid, 0.0)
            cp = c_pair[(sid, tid)].get(mid, 0)
            prate = (cp + args.pair_smooth * b) / (npair + args.pair_smooth)
            d = prate - b
            if abs(d) >= args.pair_min_delta:
                deltas[mid] = round(d, 5)
        if deltas:
            n_pairs_kept += 1
            n_deltas += len(deltas)
            so = species_out.setdefault(str(sid), {"base": {}, "pairs": {}})
            so["pairs"].setdefault(str(tid), {}).update(
                {str(m): v for m, v in deltas.items()})
    for sid in all_species:
        so = species_out.setdefault(str(sid), {"base": {}, "pairs": {}})
        so["base"] = {str(m): v for m, v in base_rates.get(sid, {}).items()}
        if not so["base"] and not so["pairs"]:
            species_out.pop(str(sid), None)
    payload = {
        "format": "cts_move_prior_v1",
        "source": {
            "records": n_records,
            "cts_teams": n_cts_teams,
            "ots_teams": n_ots_teams,
            "ots_weight": args.ots_weight,
            "smooth_alpha": args.smooth_alpha,
            "pair_smooth": args.pair_smooth,
            "pair_min_n": args.pair_min_n,
            "pair_min_delta": args.pair_min_delta,
            "pairs_kept": n_pairs_kept,
            "pair_deltas": n_deltas,
        },
        "species": species_out,
    }
    os.makedirs(os.path.dirname(os.path.abspath(args.out)), exist_ok=True)
    with open(args.out, "w", encoding="utf-8") as fp:
        json.dump(payload, fp, ensure_ascii=False, separators=(",", ":"))
    print(f"[cts_prior] records={n_records} cts_teams={n_cts_teams} "
          f"ots_teams={n_ots_teams} species={len(species_out)} "
          f"pairs_kept={n_pairs_kept} deltas={n_deltas} "
          f"bytes={os.path.getsize(args.out)}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
