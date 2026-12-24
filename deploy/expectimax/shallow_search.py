#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""shallow_search.py -- 1-ply shallow search for OnnxPolicy (Stage 0/1/2).

Design: .opencode/plans/008-shallow-search.md

Inference-only.  Uses only legal actions from `sim.legal_actions` and the
visible observation (OTS mode); no species/team whitelist, no hard bans.
Every legal action class and every legal target (including ally targets) is
kept in the candidate space and ranked by policy log-prob before the joint
cap.  For each joint candidate pair the C simulator steps a cloned state with
exact damage-roll enumeration when the joint turn has a single damage roll
(16 forced rolls 0..15 via `sim.step_forced_rolls`), deterministic single step
when no roll can occur, and the legacy deterministic Gen5-RNG branch average
(`roll_branches`, default 4) as fallback for multi-target / multi-hit / unknown
roll counts.  The ONNX value head evaluates the resulting state.  Optional
small zero-sum matrix game over our x opponent candidates returns a mixed
strategy.

All mechanisms listed in earlier plans (C0-C5: forced rolls, Steam Engine,
Weather Ball/Terrain Pulse, grounded/weather fixes, Encore/Disable/Taunt,
Illusion, Commander, Neutralizing Gas) are now modeled by the C simulator; the
unsupported_reason hook is kept for future mechanisms and clean fallback.
"""
from __future__ import annotations

import csv
import json
import sys
import time
from dataclasses import dataclass, fields

import numpy as np

# Keep imports compatible whether this module is imported via deploy/expectimax
# path or through policy.py's lazy hook.
import os
_HERE = os.path.dirname(os.path.abspath(__file__))
_REPO = os.path.abspath(os.path.join(_HERE, os.pardir, os.pardir))
for _p in (_HERE, _REPO, os.path.join(_REPO, "deploy", "inference"),
           os.path.join(_REPO, "deploy", "eval")):
    if _p not in sys.path:
        sys.path.insert(0, _p)

from policy import (  # noqa: E402
    EXPLICIT_TARGET_CLASSES,
    _slot_tactical_scores,
    action_scores_with_heuristics,
    load_static_tables,
    legal_classes,
    mon_move_id,
    target_logits_for_move,
)
from bindings.sim import (  # noqa: E402
    BattleState,
    JOINT_MOVE,
    JOINT_NONE,
    JOINT_SWITCH,
    JointChoice,
)

MASK64 = 0xFFFFFFFFFFFFFFFF
# C0-C5 已完成；保留集合供未來 C 端尚未建模機制使用（目前皆已支援）。
_UNSUPPORTED_ABILITY_NAMES = frozenset()
_UNSUPPORTED_MOVE_NAMES = frozenset()


@dataclass
class SearchConfig:
    # Safe defaults (Stage 1 rerank, ~20 ms/decision on CPU in pilot):
    top_k_per_slot: int = 2
    max_joint_candidates: int = 2
    opp_top_k_per_slot: int = 1
    opp_max_joint_candidates: int = 1
    max_targets_per_move: int = 2
    roll_branches: int = 4
    use_matrix_game: bool = False
    sample_mixed: bool = False
    prior_weight: float = 0.15
    time_limit_ms: float = 1500.0
    # Rollout payoff options (plan 010 step 4).  Defaults preserve the
    # existing value-head behavior exactly.
    payoff: str = "value"                  # "value" | "rollout" | "blend"
    rollout_count: int = 16
    rollout_max_turns: int = 30
    opp_first_action: str = "sampled"      # "sampled" | "top1"
    blend_weight: float = 0.5

    @classmethod
    def from_dict(cls, d):
        if isinstance(d, cls):
            return d
        d = dict(d or {})
        names = {f.name for f in fields(cls)}
        unknown = sorted(set(d) - names)
        if unknown:
            raise ValueError("unknown search config keys: %s" % unknown)
        cfg = cls(**d)
        cfg.validate()
        return cfg

    def validate(self):
        def _pos_int(name, val):
            if isinstance(val, bool) or not isinstance(val, int) or val < 1:
                raise ValueError("%s must be a positive int" % name)
        for _name in ("top_k_per_slot", "max_joint_candidates",
                      "opp_top_k_per_slot", "opp_max_joint_candidates",
                      "roll_branches", "max_targets_per_move",
                      "rollout_count", "rollout_max_turns"):
            _pos_int(_name, getattr(self, _name))
        if self.payoff not in ("value", "rollout", "blend"):
            raise ValueError("payoff must be value/rollout/blend")
        if self.opp_first_action not in ("sampled", "top1"):
            raise ValueError("opp_first_action must be sampled/top1")
        if (isinstance(self.blend_weight, bool)
                or not isinstance(self.blend_weight, (int, float))):
            raise ValueError("blend_weight must be a number in [0, 1]")
        if not (0.0 <= float(self.blend_weight) <= 1.0):
            raise ValueError("blend_weight must be in [0, 1]")


def _empty_action():
    return {"kind": JOINT_NONE, "move_slot": 0,
            "target_side": 0xFF, "target_slot": 0xFF,
            "mega": 0, "tera": 0, "switch_team_idx": 0}


_MOVE_META_CACHE = None


def _move_meta():
    """Lazy table: move_id -> {category, base_power, target, multihit}.

    Uses data/static/moves.csv for category/power/target and canonical
    showdown_dex.json for multihit (moves.csv has no multihit column).
    """
    global _MOVE_META_CACHE
    if _MOVE_META_CACHE is not None:
        return _MOVE_META_CACHE
    rows = {}
    with open(os.path.join(_REPO, "data", "static", "moves.csv"),
              encoding="utf-8", newline="") as fp:
        for row in csv.DictReader(fp):
            try:
                mid = int(row["move_id"])
            except (KeyError, TypeError, ValueError):
                continue
            rows[mid] = {
                "moveid": (row.get("moveid") or "").strip().lower(),
                "category": (row.get("category") or "").strip().lower(),
                "base_power": float(row.get("base_power") or 0),
                "target": (row.get("target") or "").strip().lower(),
            }
    mh = {}
    dex_path = os.path.join(_REPO, "data", "raw", "showdown_dex.json")
    if os.path.exists(dex_path):
        try:
            with open(dex_path, encoding="utf-8") as fp:
                data = json.load(fp)
            for m in data.get("moves", []):
                name = str(m.get("id") or "").strip().lower()
                if name:
                    mh[name] = m.get("multihit")
        except Exception:
            mh = {}
    for mid, meta in rows.items():
        meta["multihit"] = mh.get(meta.get("moveid", ""))
    _MOVE_META_CACHE = rows
    return _MOVE_META_CACHE


def _estimate_roll_plan(st, acts_by_side, policy=None):
    """Return 0, 1, or None.

    0: no damaging move can roll this turn (exact single step).
    1: exactly one single-target, non-multihit damaging roll (exact 16).
    None: multi-target/multi-hit/unknown -> fallback RNG branches.
    Conservative: any uncertainty returns None (never silently treats a
    multi-roll turn as exact single-roll).
    """
    meta = _move_meta()
    total = 0
    for side in (0, 1):
        acts = acts_by_side.get(side) or []
        for slot in range(2):
            a = acts[slot] if slot < len(acts) else None
            if not a or int(a.get("kind", 0)) != int(JOINT_MOVE):
                continue
            ti = int(st.active_slots[side][slot])
            if ti < 0:
                continue
            mon = st.mons[side][ti]
            if int(mon.hp) <= 0:
                continue
            if (int(mon.volatile_flags) & (1 << 63)) != 0:
                continue
            mid = int(mon_move_id(mon, int(a.get("move_slot", 0))))
            m = meta.get(mid)
            if not m:
                return None
            if m["category"] == "status":
                continue
            if m["base_power"] <= 0:
                return None
            mh = m.get("multihit")
            if mh is not None:
                return None
            tgt = m["target"]
            if tgt == "alladjacent":
                n = 0
                for s2 in (0, 1):
                    for sl2 in range(2):
                        if s2 == side and sl2 == slot:
                            continue
                        ti2 = int(st.active_slots[s2][sl2])
                        if ti2 < 0:
                            continue
                        m2 = st.mons[s2][ti2]
                        if int(m2.hp) <= 0:
                            continue
                        if (int(m2.volatile_flags) & (1 << 63)) != 0:
                            continue
                        if (int(m2.volatile_flags) & (1 << 54)) != 0:
                            continue
                        n += 1
                if n > 1:
                    return None
                total += n
                if total > 1:
                    return None
                continue
            if tgt == "alladjacentfoes":
                n = 0
                for sl2 in range(2):
                    ti2 = int(st.active_slots[1 - side][sl2])
                    if ti2 < 0:
                        continue
                    m2 = st.mons[1 - side][ti2]
                    if int(m2.hp) <= 0:
                        continue
                    if (int(m2.volatile_flags) & (1 << 63)) != 0:
                        continue
                    if (int(m2.volatile_flags) & (1 << 54)) != 0:
                        continue
                    n += 1
                if n > 1:
                    return None
                total += n
                if total > 1:
                    return None
                continue
            if tgt in ("foeside", "allyside", "allyteam", "all", "allies"):
                return None
            total += 1
            if total > 1:
                return None
    return total


def _valid_targets(policy, st, side, move_id, slot=None):
    """Return [(rel, target_side, target_slot), ...] for explicit moves."""
    cls = policy.move_targets.get(int(move_id), "")
    if cls not in EXPLICIT_TARGET_CLASSES:
        return [(0, 0xFF, 0xFF)]
    cands = [(side, 0), (side, 1), (1 - side, 0), (1 - side, 1)]
    rels = (0, 1, 2, 3)
    ally_only = cls in ("adjacentally", "adjacentallyorself")
    foe_only = cls in ("adjacentfoe",)
    out = []
    for rel, (ts, tslot) in zip(rels, cands):
        if ally_only and ts != side:
            continue
        if foe_only and ts == side:
            continue
        if (slot is not None and ts == side and tslot == slot
                and cls != "adjacentallyorself"):
            continue
        ti = int(st.active_slots[ts][tslot])
        if ti < 0 or int(st.mons[ts][ti].hp) <= 0:
            continue
        out.append((rel, ts, tslot))
    return out


def _log_softmax_legal(act_logits, legal):
    vals = np.array([float(act_logits[c]) for c in legal], dtype=np.float64)
    vals = vals - vals.max()
    lse = float(np.log(np.exp(vals).sum()))
    return {int(c): float(v - lse) for c, v in zip(legal, vals)}


def generate_candidates(policy, sim, st, side, cfg, rng, perspective_side=None,
                        top_k=None, max_joint=None, allowed_by_slot=None,
                        allowed_team_indices=None,
                        mega_allowed_by_slot=None):
    """Generate ranked joint-action candidates for `side`.

    Returns list of dicts {actions: [slot0, slot1], logp: float,
    class_score: float, score: float}.  All legal classes/targets are
    enumerated for the top-k classes ranked by the deployed policy score
    (model logits + generic heuristics/tactical scoring, same as
    OnnxPolicy.choose_actions); the joint cap only trims the ranked list.
    """
    top_k = cfg.top_k_per_slot if top_k is None else int(top_k)
    max_joint = (cfg.max_joint_candidates if max_joint is None
                 else int(max_joint))
    side = int(side)
    out = policy._forward(sim, st, side)
    act_logits, tgt_logits = out[0], out[1]
    ids = out[3] if len(out) > 3 else None
    floats = out[4] if len(out) > 4 else None
    mega_logits = out[5] if len(out) > 5 else None
    ma_logits = out[7] if len(out) > 7 else None
    mask = sim.legal_actions(st, side)
    tactical = (bool(getattr(policy, "tactical_scoring", False))
                and bool(getattr(policy, "greedy", True))
                and getattr(policy, "target_mode", "obs_blend") == "obs_blend")
    mech = None
    tac_cache = {}
    if tactical and ids is not None and floats is not None:
        try:
            import mech  # noqa: F401
        except ImportError:
            _inf = os.path.join(_REPO, "deploy", "inference")
            if _inf not in sys.path:
                sys.path.insert(0, _inf)
            import mech  # noqa: F401
    per_slot = []
    for slot in range(2):
        ti = int(st.active_slots[side][slot])
        lc = legal_classes(mask, slot)
        if allowed_by_slot is not None:
            allow = set(allowed_by_slot[slot]) if slot < len(
                allowed_by_slot) else set()
            lc = [c for c in lc if c in allow]
        if allowed_team_indices is not None:
            allow_team = set(int(x) for x in allowed_team_indices)
            lc = [c for c in lc if c < 4 or (c - 4) in allow_team]
        if ti < 0 or not lc:
            per_slot.append([{
                "action": _empty_action(), "logp": 0.0,
                "class_score": 0.0, "score": 0.0,
                "cls": None, "tuple": (None, None, None),
            }])
            continue
        logp = _log_softmax_legal(act_logits[slot], lc)
        if ids is not None and floats is not None:
            h = action_scores_with_heuristics(
                policy, sim, st, side, slot, lc, act_logits[slot],
                ids, floats)
            if tactical and mech is not None:
                h = _slot_tactical_scores(
                    policy, sim, st, side, slot, lc, h, ids, floats, mech,
                    getattr(policy, "tactical_weights", {}), tac_cache)
        else:
            h = {int(c): float(act_logits[slot, c]) for c in lc}
        ranked_cls = sorted(
            lc, key=lambda c: (-float(h.get(c, float(act_logits[slot, c]))),
                               c))
        # At least 2 classes per slot so a joint switch to the same bench
        # (illegal) always has a legal alternative before the joint cap.
        ranked_cls = ranked_cls[:max(2, top_k)]
        slot_cands = []
        for c in ranked_cls:
            c = int(c)
            cs = float(h.get(c, float(act_logits[slot, c])))
            if c < 4:
                move_id = mon_move_id(st.mons[side][ti], c)
                tvec = target_logits_for_move(tgt_logits, slot, c)
                targets = _valid_targets(policy, st, side, move_id, slot=slot)
                if not targets:
                    continue
                default_ts, default_tsl = 0xFF, 0xFF
                if hasattr(policy, "_action_for_class"):
                    try:
                        da = policy._action_for_class(
                            sim, st, side, slot, c, tgt_logits, rng,
                            ids, floats)
                        default_ts = int(da.get("target_side", 0xFF))
                        default_tsl = int(da.get("target_slot", 0xFF))
                    except Exception:
                        default_ts, default_tsl = 0xFF, 0xFF
                if (tactical and mech is not None
                        and default_ts in (0, 1)
                        and default_tsl in (0, 1)):
                    try:
                        ts, tsl = mech.pick_target_tactical(
                            policy, sim, st, side, slot, c, int(move_id),
                            tvec, rng, ids, floats,
                            getattr(policy, "tactical_weights", {}))
                        default_ts, default_tsl = int(ts), int(tsl)
                    except Exception:
                        pass
                # default target first, then remaining legal targets by logit
                ordered = []
                if default_ts in (0, 1) and default_tsl in (0, 1):
                    for rt in targets:
                        if int(rt[1]) == default_ts and int(rt[2]) == default_tsl:
                            ordered.append(rt)
                            break
                for rt in sorted(targets, key=lambda rt: (
                        -float(tvec[int(rt[0])]), int(rt[1]), int(rt[2]))):
                    if rt not in ordered:
                        ordered.append(rt)
                ordered = ordered[:cfg.max_targets_per_move]
                mega = 0
                if (mega_allowed_by_slot is None
                        or slot in set(mega_allowed_by_slot)):
                    if hasattr(policy, "_mega_for_slot"):
                        try:
                            mega = int(policy._mega_for_slot(
                                st, side, slot, c, mask, mega_logits,
                                ma_logits))
                        except Exception:
                            mega = 0
                for rel, ts, tslot in ordered:
                    act = _empty_action()
                    act["kind"] = JOINT_MOVE
                    act["move_slot"] = c
                    act["target_side"] = int(ts)
                    act["target_slot"] = int(tslot)
                    act["mega"] = mega
                    t_score = (float(tvec[int(rel)])
                               if ts != 0xFF else 0.0)
                    slot_cands.append({
                        "action": act, "logp": float(logp.get(c, -30.0)),
                        "class_score": cs,
                        "score": cs + 0.01 * t_score,
                        "cls": c, "tuple": (c, int(ts), int(tslot)),
                    })
            else:
                act = _empty_action()
                act["kind"] = JOINT_SWITCH
                act["switch_team_idx"] = c - 4
                slot_cands.append({
                    "action": act, "logp": float(logp.get(c, -30.0)),
                    "class_score": cs, "score": cs,
                    "cls": c, "tuple": (c, -1, -1),
                })
        if not slot_cands:
            slot_cands = [{
                "action": _empty_action(), "logp": 0.0,
                "class_score": 0.0, "score": 0.0,
                "cls": None, "tuple": (None, None, None),
            }]
        slot_cands.sort(key=lambda d: (-d["score"], str(d["tuple"])))
        per_slot.append(slot_cands)
    joint = []
    for c0 in per_slot[0]:
        for c1 in per_slot[1]:
            if (c0["action"]["kind"] == JOINT_SWITCH
                    and c1["action"]["kind"] == JOINT_SWITCH
                    and c0["action"]["switch_team_idx"]
                    == c1["action"]["switch_team_idx"]):
                continue
            joint.append({
                "actions": [dict(c0["action"]), dict(c1["action"])],
                "logp": float(c0["logp"] + c1["logp"]),
                "class_score": float(c0["class_score"] + c1["class_score"]),
                "score": float(c0["score"] + c1["score"]),
                "key": (c0["tuple"], c1["tuple"]),
            })
    joint.sort(key=lambda d: (-d["class_score"], -d["score"], str(d["key"])))
    return joint[:max(1, int(max_joint))]


def unsupported_reason(policy, st):
    """Detect mechanisms not faithfully modeled by C sim (fallback signal)."""
    global _UNSUPPORTED_IDS
    if _UNSUPPORTED_IDS is None:
        tables = load_static_tables()
        abil_names = tables.get("abilities", {})
        unsup_ab = {int(k) for k, v in abil_names.items()
                    if str(v).strip().lower() in _UNSUPPORTED_ABILITY_NAMES}
        unsup_moves = set()
        csv_path = os.path.join(_REPO, "data", "static", "moves.csv")
        with open(csv_path, encoding="utf-8", newline="") as fp:
            for row in csv.DictReader(fp):
                name = (row.get("name") or "").strip().lower()
                if name in _UNSUPPORTED_MOVE_NAMES:
                    try:
                        unsup_moves.add(int(row["move_id"]))
                    except (KeyError, TypeError, ValueError):
                        pass
        _UNSUPPORTED_IDS = (unsup_ab, unsup_moves)
    unsup_ab, unsup_moves = _UNSUPPORTED_IDS
    for side in (0, 1):
        for slot in (0, 1):
            ti = int(st.active_slots[side][slot])
            if ti < 0:
                continue
            mon = st.mons[side][ti]
            if int(mon.cfg.species_id) == 0:
                continue
            if int(mon.current_ability_id) in unsup_ab:
                return "unsupported_ability"
            for k in range(4):
                try:
                    mid = int(mon_move_id(mon, k))
                except Exception:
                    continue
                if mid and mid in unsup_moves:
                    return "unsupported_move"
    return None


_UNSUPPORTED_IDS = None


def solve_zero_sum_matrix(A, iterations=4000):
    """Approximate zero-sum matrix game via regret matching.

    A[i, j] is row-player payoff for own action i vs opponent action j.
    Returns (row_strategy, col_strategy, value).
    """
    A = np.asarray(A, dtype=np.float64)
    if A.ndim != 2 or A.shape[0] < 1 or A.shape[1] < 1:
        raise ValueError("matrix must be non-empty 2-D")
    if not np.all(np.isfinite(A)):
        raise ValueError("matrix contains non-finite values")
    m, n = A.shape
    if m == 1 and n == 1:
        return np.array([1.0]), np.array([1.0]), float(A[0, 0])
    p = np.full(m, 1.0 / m)
    q = np.full(n, 1.0 / n)
    rp = np.zeros(m)
    rq = np.zeros(n)
    p_avg = np.zeros(m)
    q_avg = np.zeros(n)
    for _ in range(int(iterations)):
        u = A @ q
        r = u - float(p @ u)
        rp = np.maximum(0.0, rp + r)
        sp = rp.sum()
        p = (rp / sp) if sp > 1e-15 else np.full(m, 1.0 / m)
        v = p @ A
        rc = float(q @ v) - v
        rq = np.maximum(0.0, rq + rc)
        sq = rq.sum()
        q = (rq / sq) if sq > 1e-15 else np.full(n, 1.0 / n)
        p_avg += p
        q_avg += q
    p_avg /= max(1, int(iterations))
    q_avg /= max(1, int(iterations))
    val = float(p_avg @ A @ q_avg)
    return p_avg, q_avg, val


def _action_agreement(cand_acts, base_acts):
    """Fraction of slots whose action matches the plain policy action."""
    if not base_acts or len(base_acts) != 2 or len(cand_acts) != 2:
        return 0.0
    match = 0
    for s in (0, 1):
        a, b = cand_acts[s], base_acts[s]
        if int(a.get("kind", -1)) != int(b.get("kind", -2)):
            continue
        kind = int(a.get("kind", -1))
        if kind == JOINT_MOVE:
            if (int(a.get("move_slot", -1)) == int(b.get("move_slot", -2))
                    and int(a.get("target_side", -1))
                    == int(b.get("target_side", -2))
                    and int(a.get("target_slot", -1))
                    == int(b.get("target_slot", -2))):
                match += 1
        elif kind == JOINT_SWITCH:
            if (int(a.get("switch_team_idx", -1))
                    == int(b.get("switch_team_idx", -2))):
                match += 1
        else:
            match += 1
    return match / 2.0


def _value_prob(policy, sim, st, side):
    out = policy._forward(sim, st, side)
    logit = float(out[2])
    logit = max(-30.0, min(30.0, logit))
    return 1.0 / (1.0 + np.exp(-logit))


class ShallowSearcher:
    """Run shallow search for an OnnxPolicy-compatible policy object."""

    def __init__(self, policy, config=None):
        self.policy = policy
        self.cfg = SearchConfig.from_dict(config)
        self.cfg.validate()
        self.health = {
            "calls": 0, "searched": 0, "fallback_unsupported": 0,
            "fallback_error": 0, "fallback_timeout": 0,
            "matrix_games": 0, "total_candidates": 0,
            "total_steps": 0, "total_ms": 0.0,
            "exact_roll_pairs": 0, "exact_roll_steps": 0,
            "fallback_roll_pairs": 0, "fallback_roll_steps": 0,
            "rollout_total": 0, "rollout_unfinished": 0,
            "rollout_timeouts": 0,
        }
        self.last_stats = {}
        self._rollout_abort = False

    def choose_actions(self, sim, st, side, rng, allowed_by_slot=None,
                       allowed_team_indices=None, base_acts=None,
                       mega_allowed_by_slot=None):
        t0 = time.perf_counter()
        self.health["calls"] += 1
        self.last_stats = {}
        if not bool(getattr(self.policy, "is_ots", False)):
            return None
        if not bool(getattr(self.policy, "greedy", True)):
            self.health["fallback_unsupported"] += 1
            self.last_stats = {"fallback": "non_greedy"}
            return None
        try:
            reason = unsupported_reason(self.policy, st)
        except Exception:
            reason = "unsupported_scan_error"
        if reason is not None:
            self.health["fallback_unsupported"] += 1
            self.last_stats = {"fallback": reason}
            return None
        try:
            return self._search(sim, st, side, rng, t0,
                                allowed_by_slot=allowed_by_slot,
                                allowed_team_indices=allowed_team_indices,
                                base_acts=base_acts,
                                mega_allowed_by_slot=mega_allowed_by_slot)
        except Exception as exc:  # noqa: BLE001 -- always safe fallback
            self.health["fallback_error"] += 1
            self.last_stats = {"fallback": "error:%r" % (exc,)}
            return None
        finally:
            elapsed_ms = (time.perf_counter() - t0) * 1000.0
            self.health["total_ms"] += elapsed_ms
            self.last_stats["elapsed_ms"] = round(elapsed_ms, 2)

    def _search(self, sim, st, side, rng, t0, allowed_by_slot=None,
                allowed_team_indices=None, base_acts=None,
                mega_allowed_by_slot=None):
        cfg = self.cfg
        side = int(side)
        self._rollout_abort = False
        own = generate_candidates(self.policy, sim, st, side, cfg, rng,
                                  allowed_by_slot=allowed_by_slot,
                                  allowed_team_indices=allowed_team_indices,
                                  mega_allowed_by_slot=mega_allowed_by_slot)
        opp = generate_candidates(
            self.policy, sim, st, 1 - side, cfg, rng,
            top_k=cfg.opp_top_k_per_slot,
            max_joint=cfg.opp_max_joint_candidates)
        if not own or not opp:
            self.health["fallback_error"] += 1
            self.last_stats = {"fallback": "no_candidates"}
            return None
        if base_acts is None and hasattr(self.policy, "choose_actions"):
            try:
                if allowed_team_indices is None:
                    base_acts = self.policy.choose_actions(
                        sim, st, side, rng, _skip_search=True)
                else:
                    base_acts = self.policy.choose_actions(
                        sim, st, side, rng,
                        allowed_team_indices=allowed_team_indices,
                        _skip_search=True)
            except TypeError:
                base_acts = self.policy.choose_actions(
                    sim, st, side, rng, _skip_search=True)
            except Exception:
                base_acts = None
        deadline = t0 + cfg.time_limit_ms / 1000.0
        total_steps = 0
        timed_out = False
        if cfg.use_matrix_game and len(own) > 1 and len(opp) > 1:
            A = np.full((len(own), len(opp)), np.nan, dtype=np.float64)
            for i, oc in enumerate(own):
                for j, pc in enumerate(opp):
                    if time.perf_counter() > deadline:
                        timed_out = True
                        break
                    worst = self._pair_value(sim, st, side, oc["actions"],
                                             pc["actions"], deadline=deadline)
                    total_steps += worst[1]
                    if self._rollout_abort:
                        self.health["fallback_timeout"] += 1
                        self.last_stats = {"fallback": "rollout_timeout"}
                        return None
                    A[i, j] = worst[0] if worst[0] is not None else 0.5
                if timed_out:
                    break
            if timed_out and cfg.payoff != "value":
                self.health["rollout_timeouts"] += 1
                self.health["fallback_timeout"] += 1
                self.last_stats = {"fallback": "rollout_timeout",
                                   "timed_out": True}
                return None
            # fill any partial rows with row means / 0.5 and solve
            finite_rows = [i for i in range(A.shape[0])
                           if np.all(np.isfinite(A[i]))]
            if not finite_rows:
                self.health["fallback_timeout"] += 1
                self.last_stats = {"fallback": "timeout"}
                return None
            if timed_out:
                self.health["fallback_timeout"] += 1
            sub = A[finite_rows]
            p, q, val = solve_zero_sum_matrix(sub)
            self.health["matrix_games"] += 1
            if cfg.sample_mixed:
                idx_sub = int(rng.choice(len(finite_rows), p=p))
                chosen_i = finite_rows[idx_sub]
            else:
                # deterministic best response against col mixed q
                row_exp = sub @ q
                idx_sub = int(np.argmax(row_exp + 1e-12 * p))
                chosen_i = finite_rows[idx_sub]
            self.health["searched"] += 1
            self.health["total_candidates"] += len(own) * len(opp)
            self.health["total_steps"] += total_steps
            self.last_stats.update({
                "mode": "matrix_game", "own_n": len(own), "opp_n": len(opp),
                "value": round(float(val), 5),
                "own_probs": [round(float(x), 4) for x in p],
                "chosen": int(chosen_i),
                "steps": int(total_steps), "timed_out": bool(timed_out),
            })
            return own[chosen_i]["actions"]
        # Stage 1: pure 1-ply value rerank against opponent top candidate
        opp_top = opp[0]["actions"]
        best = None
        best_score = -1e30
        for i, oc in enumerate(own):
            if time.perf_counter() > deadline:
                timed_out = True
                break
            v, steps = self._pair_value(sim, st, side, oc["actions"],
                                        opp_top, deadline=deadline)
            total_steps += steps
            if self._rollout_abort:
                self.health["fallback_timeout"] += 1
                self.last_stats = {"fallback": "rollout_timeout"}
                return None
            if v is None:
                continue
            score = (v + cfg.prior_weight
                     * _action_agreement(oc["actions"], base_acts))
            if score > best_score + 1e-12:
                best_score = score
                best = i
        if timed_out and cfg.payoff != "value":
            self.health["rollout_timeouts"] += 1
            self.health["fallback_timeout"] += 1
            self.last_stats = {"fallback": "rollout_timeout",
                               "timed_out": True}
            return None
        if best is None:
            self.health["fallback_error"] += 1
            self.last_stats = {"fallback": "no_valid_steps"}
            return None
        if timed_out:
            self.health["fallback_timeout"] += 1
        self.health["searched"] += 1
        self.health["total_candidates"] += len(own)
        self.health["total_steps"] += total_steps
        self.last_stats.update({
            "mode": "rerank", "own_n": len(own), "opp_n": len(opp),
            "value": round(float(best_score), 5),
            "chosen": int(best), "steps": int(total_steps),
            "timed_out": bool(timed_out),
        })
        return own[best]["actions"]

    def _policy_acts_nosearch(self, sim, st, side, rng_np):
        if not hasattr(self.policy, "choose_actions"):
            return None
        if not hasattr(self, "_accepts_skip_search"):
            try:
                import inspect
                _ps = inspect.signature(
                    self.policy.choose_actions).parameters
                self._accepts_skip_search = (
                    "_skip_search" in _ps
                    or any(p.kind == inspect.Parameter.VAR_KEYWORD
                           for p in _ps.values()))
            except (TypeError, ValueError):
                self._accepts_skip_search = True
        if self._accepts_skip_search:
            return self.policy.choose_actions(
                sim, st, side, rng_np, _skip_search=True)
        return self.policy.choose_actions(sim, st, side, rng_np)

    def _opp_first_action(self, sim, st, side, opp_acts, rng_np):
        cfg = self.cfg
        if cfg.opp_first_action == "top1":
            return opp_acts
        acts = self._policy_acts_nosearch(sim, st, 1 - side, rng_np)
        if acts is not None:
            return acts
        return opp_acts

    def _rollout_payoff(self, sim, st, side, own_acts, opp_acts, deadline):
        """Policy-continuation rollouts averaged into a payoff (plan 010 §5)."""
        cfg = self.cfg
        side = int(side)
        vals = []
        steps = 0
        timed_out = False
        min_completed = min(8, int(cfg.rollout_count))
        try:
            import eval_meta as _em
        except Exception:
            _em = None
        for r in range(int(cfg.rollout_count)):
            if time.perf_counter() > deadline:
                timed_out = True
                break
            st2 = BattleState.from_buffer_copy(bytes(st))
            if r > 0:
                base = int(st2.rng.raw[0]) & MASK64
                delta = ((0x9E3779B97F4A7C15 * (r + 1)) & MASK64)
                mixed = base ^ delta
                if mixed == 0:
                    mixed = 0x9E3779B97F4A7C15
                st2.rng.raw[0] = mixed
            # State-derived numpy seed, identical across candidates.
            np_seed = ((int(st.rng.raw[0]) & 0x7FFFFFFF)
                       ^ (((r + 1) * 0x9E3779B1) & 0x7FFFFFFF))
            if np_seed == 0:
                np_seed = 1
            rng_np = np.random.RandomState(np_seed)
            opp_first = self._opp_first_action(
                sim, st, side, opp_acts, rng_np)
            if opp_first is None:
                opp_first = opp_acts
            ch = JointChoice()
            self.policy._choice_actions_into(
                ch, {side: own_acts, 1 - side: opp_first})
            rc = sim.step(st2, ch)
            steps += 1
            if rc != 0:
                rc = sim.step(st2, sim.default_choice(0))
                steps += 1
            if rc != 0:
                vals.append(0.5)
                self.health["rollout_unfinished"] += 1
                self.health["rollout_total"] += 1
                continue
            if int(st2.game_over) == 0:
                if _em is not None:
                    _em.handle_replacements(sim, st2, rng_np)
                else:
                    self.policy._resolve_faints(sim, st2)
            for _ in range(int(cfg.rollout_max_turns)):
                if int(st2.game_over) != 0:
                    break
                _a0 = self._policy_acts_nosearch(sim, st2, side, rng_np)
                _a1 = self._policy_acts_nosearch(
                    sim, st2, 1 - side, rng_np)
                if _a0 is not None and _a1 is not None:
                    acts = {side: _a0, 1 - side: _a1}
                else:
                    acts = {side: own_acts, 1 - side: opp_first}
                ch = JointChoice()
                if _em is not None:
                    _em.fill_choice(ch, acts)
                else:
                    self.policy._choice_actions_into(ch, acts)
                rc = sim.step(st2, ch)
                steps += 1
                if rc != 0:
                    rc = sim.step(st2, sim.default_choice(0))
                    steps += 1
                    if rc != 0:
                        break
                if int(st2.game_over) == 0:
                    if _em is not None:
                        _em.handle_replacements(sim, st2, rng_np)
                    else:
                        self.policy._resolve_faints(sim, st2)
            if int(st2.game_over) != 0:
                w = int(st2.winner)
                if w == side:
                    vals.append(1.0)
                elif w == 1 - side:
                    vals.append(0.0)
                else:
                    vals.append(0.5)
            else:
                vals.append(0.5)
                self.health["rollout_unfinished"] += 1
            self.health["rollout_total"] += 1
        if timed_out:
            self.health["rollout_timeouts"] += 1
            if len(vals) < min_completed:
                return None, steps, True
        if not vals:
            return None, steps, False
        return float(np.mean(vals)), steps, False

    def _pair_value(self, sim, st, side, own_acts, opp_acts, deadline=None):
        cfg = self.cfg
        if deadline is None:
            deadline = time.perf_counter() + cfg.time_limit_ms / 1000.0
        steps = 0
        value_part = None
        if cfg.payoff in ("value", "blend"):
            acts_by_side = {side: own_acts, 1 - side: opp_acts}
            roll_plan = _estimate_roll_plan(st, acts_by_side, self.policy)
            vals = []
            if roll_plan == 0:
                # No damage roll possible this turn: one exact step.
                forced_plans = [[]]
                mode = "exact0"
            elif roll_plan == 1:
                # Single damaging roll: exact uniform enumeration of roll 0..15.
                forced_plans = [[r] for r in range(16)]
                mode = "exact16"
            else:
                # Multi-target / multi-hit / unknown: legacy deterministic RNG
                # branch average as explicit fallback (roll_branches).
                forced_plans = None
                mode = "fallback"
            if forced_plans is not None:
                for forced in forced_plans:
                    st2 = BattleState.from_buffer_copy(bytes(st))
                    ch = JointChoice()
                    self.policy._choice_actions_into(ch, acts_by_side)
                    rc = sim.step_forced_rolls(st2, ch, forced)
                    steps += 1
                    if rc != 0:
                        continue
                    if int(st2.game_over) != 0:
                        vals.append(
                            1.0 if int(st2.winner) == int(side) else 0.0)
                        continue
                    self.policy._resolve_faints(sim, st2)
                    vals.append(_value_prob(self.policy, sim, st2, side))
                self.health["exact_roll_pairs"] = (
                    self.health.get("exact_roll_pairs", 0) + 1)
                self.health["exact_roll_steps"] = (
                    self.health.get("exact_roll_steps", 0) + steps)
            else:
                for r in range(cfg.roll_branches):
                    st2 = BattleState.from_buffer_copy(bytes(st))
                    if r > 0:
                        # deterministic Gen5-RNG branch (first 8 raw bytes)
                        base = int(st2.rng.raw[0]) & MASK64
                        delta = ((0x9E3779B97F4A7C15 * (r + 1)) & MASK64)
                        mixed = (base ^ delta)
                        if mixed == 0:
                            mixed = 0x9E3779B97F4A7C15
                        st2.rng.raw[0] = mixed
                    ch = JointChoice()
                    self.policy._choice_actions_into(ch, acts_by_side)
                    rc = sim.step(st2, ch)
                    steps += 1
                    if rc != 0:
                        continue
                    if int(st2.game_over) != 0:
                        vals.append(
                            1.0 if int(st2.winner) == int(side) else 0.0)
                        continue
                    self.policy._resolve_faints(sim, st2)
                    vals.append(_value_prob(self.policy, sim, st2, side))
                self.health["fallback_roll_pairs"] = (
                    self.health.get("fallback_roll_pairs", 0) + 1)
                self.health["fallback_roll_steps"] = (
                    self.health.get("fallback_roll_steps", 0) + steps)
            self.last_stats["roll_mode"] = mode
            if not vals:
                return None, steps
            value_part = float(np.mean(vals))
        if cfg.payoff == "value":
            return value_part, steps
        rollout_val, rsteps, aborted = self._rollout_payoff(
            sim, st, side, own_acts, opp_acts, deadline)
        steps += rsteps
        if aborted or rollout_val is None:
            if aborted:
                self._rollout_abort = True
            return None, steps
        if cfg.payoff == "rollout":
            return rollout_val, steps
        return (float(cfg.blend_weight) * rollout_val
                + (1.0 - float(cfg.blend_weight)) * value_part), steps
