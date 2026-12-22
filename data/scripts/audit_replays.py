#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""audit_replays.py — 自動 replay / live log 決策批判器。

Reads our live JSONL records (data/raw/showdown_live/live_*.jsonl), rebuilds
each decision state with mirror + C simulator, runs the current ONNX policy
(including heuristics), and flags automated error candidates:

  - fakeout_target      : Fake Out target differs from threat-based heuristic
  - immune_target       : damaging move targets an immune target
  - target_suboptimal   : explicit-target attack target differs from best
                          damage target by >= threshold
  - action_diff         : current policy would choose a different action class
  - mega_diff           : actual Mega decision differs from current selection
  - repeat_protect      : Protect used while protect_streak > 0 (informational)
  - switch_actual / errors / force_switch defaults are counted too.

Usage:
  python data/scripts/audit_replays.py \
    --input data/raw/showdown_live/live_v34fix_team382fakeout.jsonl \
    --onnx C:/.../v49a_e2.onnx \
    --team-json data/static/custom_teams/team382_raichu_fakeout.json \
    --out C:/Users/.../Temp/opencode/replay_audit.md
"""
from __future__ import annotations

import argparse
import collections
import glob
import io
import json
import os
import sys

import numpy as np

REPO = os.path.abspath(os.path.join(os.path.dirname(__file__),
                                    os.pardir, os.pardir))
for _p in (REPO, os.path.join(REPO, "deploy", "showdown"),
           os.path.join(REPO, "deploy", "inference"),
           os.path.join(REPO, "data", "scripts")):
    if _p not in sys.path:
        sys.path.insert(0, _p)

import parse_replay as pr  # noqa: E402
import replay_to_sim as r2s  # noqa: E402
import mirror  # noqa: E402
from bindings import Sim  # noqa: E402
from bindings.sim import JOINT_MOVE, JOINT_SWITCH  # noqa: E402
from policy import (  # noqa: E402
    OnnxPolicy, load_move_targets, mon_move_id, obs_damage_target_score,
    obs_target_threat_score, obs_type_eff, load_protect_move_ids,
    target_logits_for_move,
    FAKE_OUT_MOVE_ID, ABILITY_INNER_FOCUS, ITEM_COVERT_CLOAK,
)
from team import (  # noqa: E402
    StaticNames, assign_ev_spreads, meta_team_to_sets,
)

DEFAULT_ONNX = os.path.join(
    os.environ.get("TEMP", r"C:\Users\jepk0\AppData\Local\Temp"),
    "opencode", "kaggle_export", "output_v49", "v49a_e2.onnx")


def parse_choice_parts(choice: str):
    """Parse Showdown choice string into per-slot dicts."""
    parts = [p.strip() for p in str(choice or "").split(",")]
    out = []
    for p in parts:
        toks = p.split()
        if not toks:
            out.append(None)
            continue
        if toks[0] == "move":
            mv = toks[1].lower() if len(toks) > 1 else ""
            loc = None
            mega = False
            for t in toks[2:]:
                tl = t.lower()
                if tl in ("mega", "megax", "megay"):
                    mega = True
                else:
                    try:
                        loc = int(t)
                    except ValueError:
                        pass
            out.append({"kind": "move", "move": mv, "loc": loc,
                        "mega": mega})
        elif toks[0] == "switch":
            out.append({"kind": "switch",
                        "idx": toks[1] if len(toks) > 1 else ""})
        elif toks[0] == "pass":
            out.append({"kind": "pass"})
        else:
            out.append(None)
    while len(out) < 2:
        out.append(None)
    return out


def loc_to_target(loc, side):
    if loc is None:
        return None, None
    if loc > 0:
        return 1 - int(side), int(loc) - 1
    return int(side), (-int(loc)) - 1


def _name_of_cfg(names, mon):
    return names.name_of_cfg(mon.cfg)


def _parse_jsonl(paths):
    rows = []
    for pat in paths:
        for fn in sorted(glob.glob(pat)):
            with io.open(fn, encoding="utf-8", errors="replace") as fp:
                for ln in fp:
                    ln = ln.strip()
                    if not ln:
                        continue
                    try:
                        r = json.loads(ln)
                    except json.JSONDecodeError:
                        continue
                    r["_file"] = os.path.basename(fn)
                    rows.append(r)
    return rows


def brought_team_indices(record):
    for d in (record.get("bot") or {}).get("decisions") or []:
        if d.get("req") == "teamPreview":
            ch = str(d.get("choice") or "")
            if ch.startswith("team "):
                digits = [x for x in ch.split()[1] if x.isdigit()]
                if digits:
                    return {int(x) - 1 for x in digits}
    return None


def _turn_line_indices(lines):
    d = {}
    for i, ln in enumerate(lines):
        if ln.startswith("|turn|"):
            try:
                t = int(ln.split("|")[2])
            except (IndexError, ValueError):
                continue
            if t not in d:
                d[t] = i
    return d


def analyze_decision(pol, sim, tables, names, record, decisions,
                     our_sets, lines, turn_idx, brought=None):
    """Analyze one live move decision; returns (event_or_None, meta)."""
    bot = record.get("bot") or {}
    side_key = bot.get("side") or "p1"
    side = 0 if side_key == "p1" else 1
    turn = int(decisions.get("turn") or 0)
    choice = decisions.get("choice") or ""
    classes = decisions.get("classes")
    idx = turn_idx.get(turn)
    if idx is None:
        return None, "no_turn_line"
    prefix = lines[:idx + 1]
    mir = mirror.build_mirror_state(
        sim, tables, record.get("id") or "audit", prefix,
        cts_our_sets=our_sets, our_side_key=side_key)
    if not mir.get("ok"):
        return None, "mirror_fail:" + str((mir.get("report") or {}).get("status"))
    state = mir["state"]
    pol.is_ots = bool(mir.get("is_ots", True))
    (act_logits, tgt_logits, val_logit, ids, floats,
     mega_logits, _tera, mega_action_logits) = pol._forward(
        sim, state, side)
    rng = np.random.RandomState(123)
    rec_acts = pol.choose_actions(sim, state, side, rng,
                                  allowed_team_indices=brought)
    parsed = parse_choice_parts(choice)

    ev = {
        "game": record.get("id"),
        "file": record.get("_file"),
        "turn": turn,
        "result": bot.get("result"),
        "side": side_key,
        "opp": (record.get("players", {}).get(
            "p2" if side_key == "p1" else "p1", {}) or {}).get("name"),
        "opp_rating": (record.get("players", {}).get(
            "p2" if side_key == "p1" else "p1", {}) or {}).get("rating"),
        "actual": choice,
        "value_logit": (round(float(val_logit), 3)
                        if val_logit is not None else None),
        "flags": [],
        "slots": [],
    }
    for slot in (0, 1):
        ti = int(state.active_slots[side][slot])
        if ti < 0:
            continue
        mon = state.mons[side][ti]
        if int(mon.hp) == 0:
            continue
        actual_cls = None
        if isinstance(classes, list) and len(classes) > slot:
            if classes[slot] is not None:
                try:
                    actual_cls = int(classes[slot])
                except (TypeError, ValueError):
                    actual_cls = None
        ra = rec_acts[slot] if slot < len(rec_acts) else {}
        ra_kind = int(ra.get("kind", 0))
        slot_info = {
            "slot": slot,
            "mon": _name_of_cfg(names, mon),
            "hp": int(mon.hp),
            "max_hp": int(mon.max_hp),
            "actual_class": actual_cls,
            "actual_target": None,
            "actual_move": None,
            "rec_move": None,
            "rec_target": None,
            "rec_mega": int(ra.get("mega", 0)),
        }
        rec_final_target = None
        if ra_kind == JOINT_MOVE:
            rec_final_target = (int(ra.get("target_side", 0xFF)),
                                int(ra.get("target_slot", 0xFF)))
        # Current policy recommendation label.
        if ra_kind == JOINT_MOVE:
            rti = int(state.active_slots[side][slot])
            rmid = mon_move_id(state.mons[side][rti],
                               int(ra.get("move_slot", 0)))
            slot_info["rec_move"] = names.moves.get(rmid, str(rmid))
            slot_info["rec_target"] = (int(ra.get("target_side", 0xFF)),
                                       int(ra.get("target_slot", 0xFF)))
        elif ra_kind == JOINT_SWITCH:
            sw_ti = int(ra.get("switch_team_idx", 0))
            sw_cfg = state.mons[side][sw_ti].cfg
            slot_info["rec_move"] = "switch " + _name_of_cfg(names, state.mons[side][sw_ti])

        p = parsed[slot] if slot < len(parsed) else None
        # Mega diff
        actual_mega = bool(p and p.get("kind") == "move" and p.get("mega"))
        if actual_mega != bool(ra.get("mega", 0)):
            ev["flags"].append("mega_diff")
            slot_info["mega_diff"] = {
                "actual_mega": actual_mega,
                "rec_mega": int(ra.get("mega", 0)),
            }
        # Action class diff
        if actual_cls is not None:
            actual_kind = JOINT_MOVE if actual_cls < 4 else JOINT_SWITCH
            if ra_kind != actual_kind or (
                    actual_cls < 4 and int(ra.get("move_slot", -1)) != actual_cls):
                ev["flags"].append("action_diff")
                slot_info["action_diff"] = True
        if actual_cls is None or actual_cls >= 4:
            ev["slots"].append(slot_info)
            continue
        mid = mon_move_id(mon, actual_cls)
        mname = names.moves.get(mid, str(mid))
        slot_info["actual_move"] = mname
        target_cls = pol.move_targets.get(mid, "")
        ts = tsl = None
        if p and p.get("kind") == "move" and p.get("loc") is not None:
            ts, tsl = loc_to_target(p["loc"], side)
            slot_info["actual_target"] = (ts, tsl)
        if ts is not None and (ts not in (0, 1) or tsl not in (0, 1)):
            ts = tsl = None
        # repeat Protect informational
        if mid in load_protect_move_ids() and (
                int(mon.vol.protect_streak) & 0x07) > 0:
            ev["flags"].append("repeat_protect")
            slot_info["protect_streak"] = int(mon.vol.protect_streak) & 0x07
        # damaging / target diagnostics
        if target_cls in ("normal", "any", "adjacentfoe"):
            if p and p.get("move") and p.get("move") != pr.to_id(mname):
                slot_info["parse_move_mismatch"] = p.get("move")
            # Determine actual target via parsed loc, else policy rec.
            a_ts, a_tsl = ts, tsl
            if a_ts is None and rec_final_target is not None:
                a_ts, a_tsl = rec_final_target
            valid_t = (a_ts in (0, 1) and a_tsl in (0, 1)
                       and int(state.active_slots[a_ts][a_tsl]) >= 0
                       and int(state.mons[a_ts][int(
                           state.active_slots[a_ts][a_tsl])].hp) > 0)
            ds_a = None
            if valid_t:
                ds_a = obs_damage_target_score(
                    ids, floats, side, slot, actual_cls, a_ts, a_tsl)
            if ds_a is not None and ds_a <= 0.0:
                ev["flags"].append("immune_target")
                slot_info["immune_target"] = (a_ts, a_tsl)
            # Final policy target for this slot (already collision-resolved
            # when Fake Out targets collide); fallback to single-slot pick.
            if (rec_final_target is not None
                    and rec_final_target[0] in (0, 1)
                    and rec_final_target[1] in (0, 1)
                    and ra_kind == JOINT_MOVE
                    and int(ra.get("move_slot", -1)) == int(actual_cls)):
                rec_ts, rec_tsl = rec_final_target
            else:
                rec_ts, rec_tsl = pol._pick_target(
                    sim, state, side, slot, actual_cls, mid,
                    target_logits_for_move(tgt_logits, slot, actual_cls),
                    rng, ids, floats)
            if (rec_ts in (0, 1) and rec_tsl in (0, 1)
                    and (rec_ts, rec_tsl) != (a_ts, a_tsl)):
                if int(mid) == FAKE_OUT_MOVE_ID:
                    ev["flags"].append("fakeout_target")
                    thr = {}
                    for dslot in (0, 1):
                        if int(state.active_slots[1 - side][dslot]) >= 0:
                            thr[dslot] = round(
                                obs_target_threat_score(
                                    ids, floats, side, 1 - side, dslot), 3)
                    slot_info["fakeout_threat"] = thr
                else:
                    ds_r = obs_damage_target_score(
                        ids, floats, side, slot, actual_cls,
                        rec_ts, rec_tsl)
                    if ds_r is not None and (
                            ds_a is None or ds_r > ds_a + 0.20):
                        ev["flags"].append("target_suboptimal")
                        slot_info["target_damage"] = {
                            "actual": round(float(ds_a), 3)
                            if ds_a is not None else None,
                            "recommended": round(float(ds_r), 3),
                        }
            slot_info["rec_target_actual_move"] = (
                int(rec_ts), int(rec_tsl))
        ev["slots"].append(slot_info)
    ev["flags"] = list(dict.fromkeys(ev["flags"]))
    return ev, "ok"


def fmt_event(ev):
    bits = []
    for s in ev.get("slots", []):
        seg = "%s(s%d hp%d/%d): actual=%s" % (
            s.get("mon"), s.get("slot"), s.get("hp"), s.get("max_hp"),
            s.get("actual_move") or (
                "switch" if s.get("actual_class") is not None
                and s.get("actual_class", 0) >= 4 else "?"))
        if s.get("actual_target") is not None:
            seg += " -> t%s" % (s["actual_target"],)
        if s.get("rec_move") is not None:
            seg += " | policy=%s" % s["rec_move"]
            if s.get("rec_target_actual_move") is not None:
                seg += " t%s" % (s["rec_target_actual_move"],)
        if s.get("fakeout_threat"):
            seg += " | threat=%s" % (s["fakeout_threat"],)
        if s.get("target_damage"):
            seg += " | dmg=%s" % (s["target_damage"],)
        if s.get("mega_diff"):
            seg += " | mega=%s" % (s["mega_diff"],)
        if s.get("action_diff"):
            seg += " | action_diff"
        bits.append(seg)
    return "; ".join(bits)


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("--input", nargs="+",
                    default=[os.path.join(REPO, "data", "raw",
                                          "showdown_live", "live_*.jsonl")])
    ap.add_argument("--onnx", default=DEFAULT_ONNX if os.path.exists(
        DEFAULT_ONNX) else None)
    ap.add_argument("--team-json", default=None)
    ap.add_argument("--out", default=os.path.join(
        REPO, "data", "raw", "showdown_live", "replay_audit.md"))
    ap.add_argument("--max-examples", type=int, default=4,
                    help="max examples per category in markdown")
    ap.add_argument("--limit-games", type=int, default=0)
    args = ap.parse_args(argv)
    if not args.onnx or not os.path.exists(args.onnx):
        raise SystemExit("--onnx not found: %s" % args.onnx)
    names = StaticNames()
    tables = r2s.StaticTables()
    our_sets = None
    if args.team_json:
        with open(args.team_json, encoding="utf-8") as fp:
            team_raw = json.load(fp)
        if isinstance(team_raw, dict):
            team_raw = team_raw.get("team") or team_raw.get("teams", [None])[0]
        team_raw = assign_ev_spreads(team_raw, names)
        our_sets = meta_team_to_sets(team_raw, names)
    rows = _parse_jsonl(args.input)
    if args.limit_games:
        rows = rows[:args.limit_games]
    pol = OnnxPolicy([args.onnx], is_ots=True, target_mode="obs_blend",
                     damage_weight=1.0, greedy=True, mega_mode="prior",
                     mega_threshold=-2.0, mega_prob_threshold=0.5)
    cat_counts = collections.Counter()
    game_meta = collections.Counter()
    examples = collections.defaultdict(list)
    game_rows = []
    all_events = []
    with Sim() as sim:
        for rec in rows:
            bot = rec.get("bot") or {}
            key = "%s|%s|%s" % (rec.get("_file"), rec.get("id"),
                                rec.get("players"))
            lines = str(rec.get("log") or "").splitlines()
            turn_idx = _turn_line_indices(lines)
            n_dec = len(bot.get("decisions") or [])
            n_ok = 0
            n_mir_fail = 0
            g_flags = collections.Counter()
            brought = brought_team_indices(rec)
            for dec in (bot.get("decisions") or []):
                req = dec.get("req")
                if req == "error_retry" or dec.get("error"):
                    cat_counts["error_retry"] += 1
                    game_meta["error_retry"] += 1
                    continue
                if dec.get("source") == "default":
                    cat_counts["default_decision"] += 1
                    game_meta["default_decision"] += 1
                if req == "teamPreview":
                    continue
                if req == "forceSwitch":
                    cat_counts["force_switch"] += 1
                    continue
                if req != "move":
                    continue
                ev, status = analyze_decision(
                    pol, sim, tables, names, rec, dec, our_sets, lines,
                    turn_idx, brought=brought)
                if status != "ok":
                    cnt_key = "audit_" + status.split(":")[0]
                    cat_counts[cnt_key] += 1
                    game_meta[cnt_key] += 1
                    if status.startswith("mirror_fail"):
                        n_mir_fail += 1
                    continue
                if ev is None:
                    continue
                n_ok += 1
                all_events.append(ev)
                for fl in ev.get("flags", []):
                    cat_counts[fl] += 1
                    game_meta[fl] += 1
                    g_flags[fl] += 1
                    if len(examples[fl]) < args.max_examples:
                        examples[fl].append(ev)
            game_rows.append({
                "id": rec.get("id"), "file": rec.get("_file"),
                "result": bot.get("result"),
                "opp": (rec.get("players", {}).get(
                    "p2" if bot.get("side") == "p1" else "p1", {}) or {}).get("name"),
                "opp_rating": (rec.get("players", {}).get(
                    "p2" if bot.get("side") == "p1" else "p1", {}) or {}).get("rating"),
                "decisions": n_dec, "audited": n_ok,
                "mirror_fail": n_mir_fail, "flags": dict(g_flags),
                "error_retry": sum(
                    1 for d in (bot.get("decisions") or [])
                    if d.get("req") == "error_retry" or d.get("error")),
            })

    # ---- markdown report ----
    out_lines = []
    out_lines.append("# Replay / live decision audit")
    out_lines.append("")
    out_lines.append("- input games: **%d**" % len(rows))
    out_lines.append("- onnx: `%s`" % args.onnx)
    out_lines.append("- team-json: `%s`" % (args.team_json or "(from logs/OTS)"))
    wins = sum(1 for g in game_rows if g["result"] == "win")
    losses = sum(1 for g in game_rows if g["result"] == "loss")
    out_lines.append("- result: %dW-%dL" % (wins, losses))
    out_lines.append("- audited move decisions: **%d**" % len(all_events))
    out_lines.append("")
    out_lines.append("## Flag counts")
    out_lines.append("")
    for k, v in cat_counts.most_common():
        out_lines.append("- `%s`: %d" % (k, v))
    out_lines.append("")
    out_lines.append("## Games")
    out_lines.append("")
    out_lines.append("| file | id | result | opp | rating | dec | audited | mirror_fail | flags |")
    out_lines.append("|---|---|---|---|---|---|---|---|---|")
    for g in game_rows:
        fl = ", ".join("%s:%d" % (k, v) for k, v in sorted(g["flags"].items()))
        out_lines.append("| %s | %s | %s | %s | %s | %d | %d | %d | %s |" % (
            g["file"], str(g["id"])[-10:], g["result"], g["opp"],
            g["opp_rating"], g["decisions"], g["audited"],
            g["mirror_fail"], fl))
    out_lines.append("")
    out_lines.append("## Examples")
    out_lines.append("")
    for fl, evs in sorted(examples.items()):
        out_lines.append("### %s" % fl)
        for ev in evs:
            out_lines.append("- `%s` t%d %s vs %s (%s): `%s`" % (
                str(ev["game"])[-10:], ev["turn"], ev["side"],
                ev["opp"], ev["result"], ev["actual"]))
            out_lines.append("  - %s" % fmt_event(ev))
        out_lines.append("")
    report = "\n".join(out_lines) + "\n"
    os.makedirs(os.path.dirname(os.path.abspath(args.out)), exist_ok=True)
    with io.open(args.out, "w", encoding="utf-8", newline="\n") as fp:
        fp.write(report)
    print("[audit] games=%d W=%d L=%d audited=%d" % (
        len(game_rows), wins, losses, len(all_events)))
    print("[audit] flags:", dict(cat_counts))
    print("[audit] report:", args.out)


if __name__ == "__main__":
    main()
