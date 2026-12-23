#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""audit_search_human_replay.py -- search-vs-pure human OTS replay audit.

Plan 011 G3: rebuild each OTS replay decision state with replay_to_sim, then
compare the human action/target with (a) plain BC and (b) rollout shallow
search on the same state.  Reports action/target agreement and category rates.

Usage:
  python data/scripts/audit_search_human_replay.py \
    --npz data/datasets/bc_v2_ots_holdout_v5_fresh_aux_sp.npz \
    --raw-glob "data/raw/replays/*.gz" --onnx <v49a_e2.onnx> \
    --search-config deploy/expectimax/search_configs/rollout4_sampled.json \
    --min-rating 1300 --out <tmp>/search_human.json
"""
from __future__ import annotations

import argparse
import glob
import json
import os
import sys

import numpy as np

REPO = os.path.abspath(os.path.join(os.path.dirname(__file__),
                                    os.pardir, os.pardir))
for _p in (REPO, os.path.join(REPO, "data", "scripts"),
           os.path.join(REPO, "deploy", "inference"),
           os.path.join(REPO, "deploy", "expectimax")):
    if _p not in sys.path:
        sys.path.insert(0, _p)

import parse_replay as pr  # noqa: E402
import replay_to_sim as r2s  # noqa: E402
import shallow_search as ss  # noqa: E402
from bindings import Sim  # noqa: E402
from bindings.sim import JOINT_MOVE, JOINT_NONE, JOINT_SWITCH  # noqa: E402
from bindings.sim import BattleState  # noqa: E402
from policy import OnnxPolicy  # noqa: E402


def _cls(a):
    kind = int(a.get("kind", 0))
    if kind == JOINT_MOVE:
        return ("move", int(a.get("move_slot", 0)))
    if kind == JOINT_SWITCH:
        return ("switch", int(a.get("switch_team_idx", 0)))
    return ("none", 0)


def _target(a):
    if int(a.get("kind", 0)) != JOINT_MOVE:
        return None
    return (int(a.get("target_side", -1)), int(a.get("target_slot", -1)))


def _is_ots(parsed):
    st = parsed.get("showteam") or {}
    return bool(parsed.get("ots")) and bool(st.get("p1")) and bool(
        st.get("p2"))


def _bucket(rating):
    if rating >= 1500:
        return ">=1500"
    if rating >= 1330:
        return "1330-1499"
    if rating >= 1300:
        return "1300-1329"
    return "<1300"


def _new_stats():
    return {
        "decisions": 0, "slots": 0,
        "pure_action": 0, "search_action": 0,
        "pure_target": 0, "search_target": 0,
        "search_changed": 0,
        "pure_switch": 0, "search_switch": 0,
        "pure_protect": 0, "search_protect": 0,
        "human_switch": 0, "human_protect": 0,
        "pure_ally_target": 0, "search_ally_target": 0,
        "human_ally_target": 0,
        "target_slots": 0,
    }


def _is_protect(st, side, slot, a):
    if a is None or int(a.get("kind", 0)) != JOINT_MOVE:
        return False
    ti = int(st.active_slots[side][slot])
    if ti < 0:
        return False
    mid = int(ss.mon_move_id(st.mons[side][ti],
                             int(a.get("move_slot", 0))))
    meta = ss._move_meta().get(mid) or {}
    return meta.get("moveid") == "protect"


def _is_ally_target(side, a):
    return (a is not None and int(a.get("kind", 0)) == JOINT_MOVE
            and int(a.get("target_side", -1)) == int(side))


def _ids_from_ids_file(path):
    with open(path, encoding="utf-8") as fp:
        text = fp.read().strip()
    try:
        extra = json.loads(text)
        if isinstance(extra, dict):
            for key in ("replay_ids", "audited_replay_ids",
                        "extra_replay_ids"):
                if key in extra:
                    extra = extra[key]
                    break
            else:
                extra = []
        return set(str(x) for x in extra)
    except json.JSONDecodeError:
        return set(x.strip() for x in text.splitlines() if x.strip())


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("--npz", nargs="*", default=[],
                    help="holdout npz(s) whose replay_ids define the set")
    ap.add_argument("--ids-file", default=None,
                    help="optional text/JSON file of extra replay_ids")
    ap.add_argument("--raw-glob", default=os.path.join(
        REPO, "data", "raw", "replays", "*.gz"))
    ap.add_argument("--onnx", required=True)
    ap.add_argument("--search-config", default=os.path.join(
        REPO, "deploy", "expectimax", "search_configs",
        "rollout4_sampled.json"))
    ap.add_argument("--min-rating", type=float, default=1300.0)
    ap.add_argument("--max-decisions", type=int, default=0)
    ap.add_argument("--out", default=None)
    args = ap.parse_args(argv)

    wanted = set()
    for npz in args.npz:
        z = np.load(npz)
        wanted.update(str(x) for x in z["replay_ids"])
    if args.ids_file:
        wanted.update(_ids_from_ids_file(args.ids_file))
    if not wanted:
        ap.error("--npz or --ids-file is required")
    with open(args.search_config, encoding="utf-8") as fp:
        cfg = ss.SearchConfig.from_dict(json.load(fp))
    policy = OnnxPolicy([args.onnx], is_ots=True, shallow_search=False)
    searcher = ss.ShallowSearcher(policy, cfg)
    sim = Sim()
    tables = r2s.StaticTables()
    stats = _new_stats()
    by_bucket = {}
    replay_rows = []
    paths = sorted(glob.glob(args.raw_glob))
    try:
        for rec in pr.iter_replay_records(paths):
            rid = str(rec.get("id") or "")
            if wanted and rid not in wanted:
                continue
            rating = float(rec.get("rating") or 0.0)
            if rating < args.min_rating:
                continue
            parsed = pr.parse_replay_record(rec)
            if not _is_ots(parsed):
                continue
            decisions = []

            def _on_turn(turn_rec, _dec=decisions):
                if int(turn_rec.get("rc", 0)) != 0:
                    return
                st = turn_rec.get("state_before")
                if st is None:
                    return
                _dec.append((bytes(st), turn_rec["turn"],
                             [[dict(a) for a in turn_rec["actions"][s]]
                              for s in (0, 1)]))

            rep = r2s.simulate_replay(
                parsed, sim, tables, on_turn=_on_turn, resync=True,
                hp_tolerance=100, infer_stat_points_flag=True)
            if rep.get("status") != "ok":
                continue
            bucket = _bucket(rating)
            bs = by_bucket.setdefault(bucket, _new_stats())
            for state_bytes, turn, human_acts in decisions:
                st = BattleState.from_buffer_copy(state_bytes)
                for side in (0, 1):
                    human = human_acts[side]
                    rng = np.random.RandomState(0)
                    pure = policy.choose_actions(
                        sim, st, side, rng, _skip_search=True)
                    srng = np.random.RandomState(0)
                    search = searcher.choose_actions(sim, st, side, srng)
                    if search is None:
                        search = pure
                    for slot in (0, 1):
                        h = human[slot] if slot < len(human) else None
                        if h is None or int(h.get("kind", 0)) == JOINT_NONE:
                            continue
                        stats["slots"] += 1
                        bs["slots"] += 1
                        hcls = _cls(h)
                        if hcls[0] == "switch":
                            stats["human_switch"] += 1
                            bs["human_switch"] += 1
                        pa = pure[slot] if slot < len(pure) else None
                        sa = search[slot] if slot < len(search) else None
                        if pa is not None and _cls(pa) == hcls:
                            stats["pure_action"] += 1
                            bs["pure_action"] += 1
                        if sa is not None and _cls(sa) == hcls:
                            stats["search_action"] += 1
                            bs["search_action"] += 1
                        ht = _target(h)
                        if ht is not None:
                            stats["target_slots"] += 1
                            bs["target_slots"] += 1
                            if pa is not None and _target(pa) == ht:
                                stats["pure_target"] += 1
                                bs["pure_target"] += 1
                            if sa is not None and _target(sa) == ht:
                                stats["search_target"] += 1
                                bs["search_target"] += 1
                        if pa is not None and _cls(pa)[0] == "switch":
                            stats["pure_switch"] += 1
                            bs["pure_switch"] += 1
                        if sa is not None and _cls(sa)[0] == "switch":
                            stats["search_switch"] += 1
                            bs["search_switch"] += 1
                        if _is_protect(st, side, slot, h):
                            stats["human_protect"] += 1
                            bs["human_protect"] += 1
                        if _is_protect(st, side, slot, pa):
                            stats["pure_protect"] += 1
                            bs["pure_protect"] += 1
                        if _is_protect(st, side, slot, sa):
                            stats["search_protect"] += 1
                            bs["search_protect"] += 1
                        if _is_ally_target(side, h):
                            stats["human_ally_target"] += 1
                            bs["human_ally_target"] += 1
                        if _is_ally_target(side, pa):
                            stats["pure_ally_target"] += 1
                            bs["pure_ally_target"] += 1
                        if _is_ally_target(side, sa):
                            stats["search_ally_target"] += 1
                            bs["search_ally_target"] += 1
                        if pa is not None and sa is not None and _cls(pa) != _cls(sa):
                            stats["search_changed"] += 1
                            bs["search_changed"] += 1
                stats["decisions"] += 1
                bs["decisions"] += 1
                if args.max_decisions and stats["decisions"] >= args.max_decisions:
                    break
            replay_rows.append({"replay_id": rid, "rating": rating,
                                "bucket": bucket, "turns": len(decisions)})
            if args.max_decisions and stats["decisions"] >= args.max_decisions:
                break
    finally:
        sim.shutdown()

    def _finish(s):
        n = max(1, int(s["slots"]))
        t = max(1, int(s["target_slots"]))
        return {
            "decisions": int(s["decisions"]),
            "slots": int(s["slots"]),
            "pure_action_acc": s["pure_action"] / n,
            "search_action_acc": s["search_action"] / n,
            "pure_target_acc": s["pure_target"] / t,
            "search_target_acc": s["search_target"] / t,
            "search_changed_rate": s["search_changed"] / n,
            "pure_switch_rate": s["pure_switch"] / n,
            "search_switch_rate": s["search_switch"] / n,
            "human_switch_rate": s["human_switch"] / n,
            "pure_protect_rate": s["pure_protect"] / n,
            "search_protect_rate": s["search_protect"] / n,
            "human_protect_rate": s["human_protect"] / n,
            "pure_ally_target_rate": s["pure_ally_target"] / n,
            "search_ally_target_rate": s["search_ally_target"] / n,
            "human_ally_target_rate": s["human_ally_target"] / n,
        }

    out = {
        "npz": args.npz,
        "ids_file": args.ids_file,
        "n_wanted_replays": len(wanted),
        "onnx": args.onnx,
        "search_config": args.search_config,
        "min_rating": args.min_rating,
        "n_replays": len(replay_rows),
        "overall": _finish(stats),
        "by_bucket": {k: _finish(v) for k, v in sorted(by_bucket.items())},
        "replays": replay_rows,
        "search_health": dict(searcher.health),
    }
    text = json.dumps(out, indent=2, ensure_ascii=False)
    if args.out:
        with open(args.out, "w", encoding="utf-8") as fp:
            fp.write(text)
        print("[search-human] wrote", args.out)
    print(text)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
