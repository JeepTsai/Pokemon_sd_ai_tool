#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""policy.py — 正式推論策略模組（ONNX＋C 模擬器＋obs_blend 目標重排搜尋）。

提供可重用 `OnnxPolicy`：輸入 v27 系列 ONNX（可多模型 logits 平均），對每個
決策點輸出雙打兩槽 action dict；支援 OTS/CTS、`obs_blend` 1-ply 目標重排
（只用 sim.encode 可見觀測＋moves.csv/typechart，不洩漏 CTS 未揭示配置）。

用法：
    with Sim() as sim:
        pol = OnnxPolicy(["deploy/onnx/reg_md_v27.onnx"], is_ots=True)
        acts = pol.choose_actions(sim, state, side=0, rng)
        # 轉入 JointChoice 見 eval_meta.fill_choice 或自行填欄位
"""
from __future__ import annotations

import csv
import json
import os

import numpy as np

REPO = os.path.abspath(os.path.join(os.path.dirname(__file__),
                                    os.pardir, os.pardir))
try:
    from bindings.sim import (JOINT_MOVE, JOINT_NONE, JOINT_SWITCH)
except ImportError:  # 允許以 repo root 為 sys.path 匯入
    import sys
    if REPO not in sys.path:
        sys.path.insert(0, REPO)
    from bindings.sim import (JOINT_MOVE, JOINT_NONE, JOINT_SWITCH)
try:
    import cts_move_prior as cts_prior
except ImportError:
    import sys
    if os.path.join(REPO, "data", "scripts") not in sys.path:
        sys.path.insert(0, os.path.join(REPO, "data", "scripts"))
    import cts_move_prior as cts_prior

EXPLICIT_TARGET_CLASSES = {
    "normal", "any", "adjacentfoe", "randomnormal",
    "adjacentally", "adjacentallyorself",
}

_TYPE_NAMES = [
    "normal", "fire", "water", "electric", "grass", "ice", "fighting",
    "poison", "ground", "flying", "psychic", "bug", "rock", "ghost",
    "dragon", "dark", "steel", "fairy", "stellar",
]
_OBS_TABLES = None


def load_move_targets():
    out = {}
    path = os.path.join(REPO, "data", "static", "moves.csv")
    with open(path, encoding="utf-8", newline="") as fp:
        for row in csv.DictReader(fp):
            out[int(row["move_id"])] = row["target"]
    return out


def load_obs_tables():
    """moves.csv + showdown_dex type chart（供 obs_blend 傷害估計）。"""
    global _OBS_TABLES
    if _OBS_TABLES is not None:
        return _OBS_TABLES
    tidx = {n: i for i, n in enumerate(_TYPE_NAMES)}
    moves = {}
    path = os.path.join(REPO, "data", "static", "moves.csv")
    with open(path, encoding="utf-8", newline="") as fp:
        for row in csv.DictReader(fp):
            try:
                mid = int(row["move_id"])
            except Exception:
                continue
            cat = (row.get("category") or "").strip().lower()
            category = 0 if cat == "physical" else (
                1 if cat == "special" else 2)
            try:
                bp = float(row.get("base_power") or 0)
            except ValueError:
                bp = 0.0
            try:
                acc = float(row.get("accuracy") or 0)
            except ValueError:
                acc = 0.0
            moves[mid] = (
                tidx.get((row.get("type") or "").strip().lower(), 19),
                category, bp, acc)
    chart = np.ones((21, 21), dtype=np.float32)
    dex_path = os.path.join(REPO, "data", "raw", "showdown_dex.json")
    with open(dex_path, encoding="utf-8") as fp:
        data = json.load(fp)
    mp = {0: 1.0, 1: 2.0, 2: 0.5, 3: 0.0}
    tids = {str(t.get("name", "")).lower(): int(t.get("id", i))
            for i, t in enumerate(data.get("types", []))}
    for def_t, row in (data.get("type_chart") or {}).items():
        di = tids.get(def_t.lower(), tidx.get(def_t.lower()))
        if di is None:
            continue
        for atk_t, v in row.items():
            ai = tids.get(atk_t.lower(), tidx.get(atk_t.lower()))
            if ai is None:
                continue
            chart[di, ai] = mp.get(int(v), 1.0)
    _OBS_TABLES = (moves, chart)
    return _OBS_TABLES


def mon_move_id(mon, slot):
    if int(mon.transformed):
        return int(mon.trans_moves[slot])
    return int(mon.cfg.moves[slot])


def legal_classes(mask, slot):
    lc = []
    mm = int(mask.move_mask[slot])
    for k in range(4):
        if mm & (1 << k):
            lc.append(k)
    sm = int(mask.switch_mask[slot])
    for k in range(6):
        if sm & (1 << k):
            lc.append(4 + k)
    return lc


def _stage_mult(boost):
    b = max(-6, min(6, int(boost)))
    return (2.0 + b) / 2.0 if b >= 0 else 2.0 / (2.0 - b)


def _obs_active_index(ids, side, tside, tslot):
    base = 0 if tside == side else 6
    for m in range(6):
        idx = (base + m) * 17
        if int(ids[idx + 12]) == tslot:
            return base + m
    return -1


def obs_damage_target_score(ids, floats, side, slot, move_slot,
                            tside, tslot):
    """只用 encode 觀測（CTS 已遮罩）估目標傷害分數。"""
    moves, chart = load_obs_tables()
    am = _obs_active_index(ids, side, side, slot)
    tm = _obs_active_index(ids, side, tside, tslot)
    if am < 0 or tm < 0:
        return None
    mid = int(ids[am * 17 + 5 + move_slot])
    if mid <= 0 or mid not in moves:
        return None
    mtype, cat, bp, acc = moves[mid]
    if cat == 2 or bp <= 0:
        return None
    tbase = tm * 28
    hp_ratio = float(floats[tbase + 0])
    max_hp = float(floats[tbase + 1])
    hp = max(1.0, hp_ratio * max_hp)
    if hp_ratio <= 0.0:
        return None
    t0 = int(ids[tm * 17 + 15])
    t1 = int(ids[tm * 17 + 16])
    eff = 1.0
    if 0 <= t0 < 19:
        eff *= float(chart[t0, mtype])
    if 0 <= t1 < 19:
        eff *= float(chart[t1, mtype])
    if eff == 0.0:
        return 0.0
    a0 = int(ids[am * 17 + 15])
    a1 = int(ids[am * 17 + 16])
    stab = 1.5 if mtype in (a0, a1) else 1.0
    abase = am * 28
    if cat == 0:
        atk = float(floats[abase + 3]) * _stage_mult(floats[abase + 8])
        df = float(floats[tbase + 4]) * _stage_mult(floats[tbase + 9])
    else:
        atk = float(floats[abase + 5]) * _stage_mult(floats[abase + 10])
        df = float(floats[tbase + 6]) * _stage_mult(floats[tbase + 11])
    df = max(1.0, df)
    dmg = ((22.0 * bp * atk / df) / 50.0 + 2.0) * stab * eff
    hit = 1.0 if acc <= 0 else min(acc, 100.0) / 100.0
    frac = dmg / hp
    capped = min(frac, 1.0)
    over = max(frac - 1.0, 0.0)
    guaranteed = 1.0 if frac >= 1.0 else 0.0
    return hit * (capped + 0.25 * guaranteed) - 0.10 * (over / (1.0 + over))


class OnnxPolicy:
    """ONNX greedy + 可選 1-ply obs_blend 目標重排（OTS/CTS 通用）。"""

    def __init__(self, onnx_paths, is_ots=True, target_mode="obs_blend",
                 damage_weight=1.0, switch_bias=0.0, greedy=True,
                 joint_search=False, joint_top_k=2, joint_chance=1,
                 joint_prior_weight=0.0, mega_mode="off",
                 mega_threshold=-2.0, mega_prob_threshold=0.5):
        import onnxruntime as ort
        if isinstance(onnx_paths, str):
            onnx_paths = [onnx_paths]
        self.onnx_paths = [str(p) for p in onnx_paths]
        self.sessions = [
            ort.InferenceSession(p, providers=["CPUExecutionProvider"])
            for p in onnx_paths
        ]
        self.is_ots = bool(is_ots)
        self.target_mode = target_mode
        self.damage_weight = float(damage_weight)
        self.switch_bias = float(switch_bias)
        self.greedy = bool(greedy)
        self.joint_search = bool(joint_search)
        self.joint_top_k = int(joint_top_k)
        self.joint_chance = int(joint_chance)
        self.joint_prior_weight = float(joint_prior_weight)
        if mega_mode not in ("off", "always", "head", "prior", "action"):
            raise ValueError(f"mega_mode 無效：{mega_mode}")
        self.mega_mode = mega_mode
        self.mega_threshold = float(mega_threshold)
        self.mega_prob_threshold = float(mega_prob_threshold)
        self.move_targets = load_move_targets()

    def _pick_target(self, sim, st, side, slot, move_slot, move_id,
                     target_logits, rng, ids, floats):
        cls = self.move_targets.get(move_id, "")
        if cls not in EXPLICIT_TARGET_CLASSES:
            return 0xFF, 0xFF
        cands = [(side, 0, 0), (side, 1, 1),
                 (1 - side, 0, 2), (1 - side, 1, 3)]
        valid = []
        for ts, tslot, rel in cands:
            ti = int(st.active_slots[ts][tslot])
            if ti >= 0 and int(st.mons[ts][ti].hp) > 0:
                valid.append((rel, ts, tslot))
        if not valid:
            return 0xFF, 0xFF
        if self.greedy and self.target_mode == "obs_blend" and \
                cls not in ("adjacentally", "adjacentallyorself"):
            scored = []
            for rel, ts, tslot in valid:
                ds = obs_damage_target_score(
                    ids, floats, side, slot, move_slot, ts, tslot)
                if ds is None:
                    scored = []
                    break
                scored.append((float(target_logits[rel])
                               + self.damage_weight * ds, rel, ts, tslot))
            if scored:
                best = max(scored, key=lambda x: x[0])
                return best[2], best[3]
        if self.greedy:
            best = max(valid, key=lambda x: float(target_logits[x[0]]))
        else:
            probs = np.array([float(target_logits[x[0]]) for x in valid])
            probs = np.exp(probs - probs.max())
            probs /= probs.sum()
            best = valid[int(rng.choice(len(valid), p=probs))]
        return best[1], best[2]

    def _forward(self, sim, st, side):
        ids, floats = sim.encode(st, perspective=side,
                                 is_ots=self.is_ots)
        feeds = {
            "ids": ids.astype(np.int64)[None, :],
            "floats": floats.astype(np.float32)[None, :],
            "is_ots": np.array([1 if self.is_ots else 0], dtype=np.int64),
        }
        act_acc = None
        tgt_acc = None
        mega_acc = None
        tera_acc = None
        ma_acc = None
        val_acc = None
        md = None
        fp = None
        for sess in self.sessions:
            sfeeds = feeds
            names = {i.name for i in sess.get_inputs()}
            if "move_damage" in names:
                if md is None:
                    md = sim.move_damage_features(st, side,
                                                  bool(self.is_ots))
                sfeeds = dict(sfeeds)
                sfeeds["move_damage"] = md[None, ...]
            if "foe_prior" in names:
                if fp is None:
                    fp = cts_prior.foe_prior_features_from_state(st, side)
                sfeeds = dict(sfeeds)
                sfeeds["foe_prior"] = fp[None, ...]
            outs = sess.run(None, sfeeds)
            o_names = [o.name for o in sess.get_outputs()]
            a = outs[0][0].astype(np.float32)
            t = outs[1][0].astype(np.float32)
            m = outs[2][0].astype(np.float32)
            te = outs[3][0].astype(np.float32)
            v = float(outs[4][0]) if np.ndim(outs[4]) > 0 else float(outs[4])
            ma = (outs[o_names.index("mega_action")][0].astype(np.float32)
                  if "mega_action" in o_names else None)
            act_acc = a if act_acc is None else act_acc + a
            tgt_acc = t if tgt_acc is None else tgt_acc + t
            mega_acc = m if mega_acc is None else mega_acc + m
            tera_acc = te if tera_acc is None else tera_acc + te
            if ma is not None:
                ma_acc = ma if ma_acc is None else ma_acc + ma
            val_acc = v if val_acc is None else val_acc + v
        act_logits = act_acc / len(self.sessions)
        tgt_logits = tgt_acc / len(self.sessions)
        mega_logits = mega_acc / len(self.sessions)
        tera_logits = tera_acc / len(self.sessions)
        ma_logits = (ma_acc / len(self.sessions)
                     if ma_acc is not None else None)
        val_logit = val_acc / len(self.sessions)
        if self.switch_bias:
            act_logits = act_logits + np.array(
                [0.0, 0.0, 0.0, 0.0, self.switch_bias, self.switch_bias,
                 self.switch_bias, self.switch_bias, self.switch_bias,
                 self.switch_bias], dtype=act_logits.dtype)
        return (act_logits, tgt_logits, val_logit, ids, floats,
                mega_logits, tera_logits, ma_logits)

    def _mega_for_slot(self, st, side, slot, chosen_class, mask,
                       mega_logits, mega_action_logits=None):
        if chosen_class is None or int(chosen_class) >= 4:
            return 0
        if (int(mask.mega_mask) >> int(slot)) & 1 == 0:
            return 0
        if self.mega_mode == "off":
            return 0
        if self.mega_mode == "always":
            return 1
        if self.mega_mode == "head":
            if mega_logits is not None and \
                    float(mega_logits[slot]) > self.mega_threshold:
                return 1
            return 0
        if self.mega_mode == "action":
            if mega_action_logits is None:
                return 0
            if float(mega_action_logits[slot, int(chosen_class)]) > \
                    self.mega_threshold:
                return 1
            return 0
        if self.mega_mode == "prior":
            try:
                from mega_prior import mega_prior_prob
            except ImportError:
                import sys as _sys
                _sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
                from mega_prior import mega_prior_prob
            ti = int(st.active_slots[side][slot])
            if ti < 0:
                return 0
            mon = st.mons[side][ti]
            mid = mon_move_id(mon, int(chosen_class))
            p = mega_prior_prob(int(mon.cfg.species_id), int(mid))
            return 1 if p >= self.mega_prob_threshold else 0
        return 0

    def _action_for_class(self, sim, st, side, slot, cls, tgt_logits, rng,
                          ids, floats):
        ti = int(st.active_slots[side][slot])
        act = {"kind": JOINT_NONE, "move_slot": 0,
               "target_side": 0xFF, "target_slot": 0xFF,
               "mega": 0, "tera": 0, "switch_team_idx": 0}
        if ti < 0:
            return act
        if cls < 4:
            act["kind"] = JOINT_MOVE
            act["move_slot"] = int(cls)
            mid = mon_move_id(st.mons[side][ti], int(cls))
            ts, tslot = self._pick_target(
                sim, st, side, slot, int(cls), mid, tgt_logits[slot],
                rng, ids, floats)
            act["target_side"] = ts
            act["target_slot"] = tslot
        else:
            act["kind"] = JOINT_SWITCH
            act["switch_team_idx"] = int(cls) - 4
        return act

    def _candidate_joint(self, sim, st, side, act_logits, tgt_logits,
                         ids, floats, rng, top_k):
        mask = sim.legal_actions(st, side)
        pass_act = {"kind": JOINT_NONE, "move_slot": 0,
                    "target_side": 0xFF, "target_slot": 0xFF,
                    "mega": 0, "tera": 0, "switch_team_idx": 0}
        per_slot = []
        for slot in range(2):
            ti = int(st.active_slots[side][slot])
            lc = legal_classes(mask, slot)
            if ti < 0 or not lc:
                per_slot.append([(None, 0.0, 0.0, dict(pass_act))])
                continue
            vals = np.array([float(act_logits[slot, c]) for c in lc],
                            dtype=np.float64)
            vals = vals - vals.max()
            lse = float(np.log(np.exp(vals).sum()))
            logp = {c: float(v - lse) for c, v in zip(lc, vals)}
            ranked = sorted(lc, key=lambda c: float(act_logits[slot, c]),
                            reverse=True)[:max(1, top_k)]
            per_slot.append([(c, float(act_logits[slot, c]), logp[c],
                              self._action_for_class(
                                  sim, st, side, slot, c, tgt_logits, rng,
                                  ids, floats)) for c in ranked])
        out = []
        all_pairs = []
        for c0, l0, lp0, a0 in per_slot[0]:
            for c1, l1, lp1, a1 in per_slot[1]:
                pair = (l0 + l1, lp0 + lp1, [a0, a1])
                all_pairs.append(pair)
                if (c0 is not None and c0 >= 4 and
                        c1 is not None and c1 >= 4 and c0 == c1):
                    continue
                out.append(pair)
        if not out:
            out = all_pairs
        out.sort(key=lambda x: -x[0])
        return [(x[1], x[2]) for x in out]

    def _choice_actions_into(self, choice, acts_by_side):
        for side in (0, 1):
            for slot in (0, 1):
                a = acts_by_side[side][slot]
                ja = choice.act[side][slot]
                ja.kind = int(a["kind"])
                ja.move_slot = int(a["move_slot"])
                ja.target_side = int(a["target_side"])
                ja.target_slot = int(a["target_slot"])
                ja.mega = int(a["mega"])
                ja.tera = int(a["tera"])
                ja.switch_team_idx = int(a["switch_team_idx"])

    def _resolve_faints(self, sim, st2):
        reps = []
        for sd in (0, 1):
            a0 = int(st2.active_slots[sd][0])
            a1 = int(st2.active_slots[sd][1])
            for slot in (0, 1):
                ti = int(st2.active_slots[sd][slot])
                if ti < 0:
                    continue
                mon = st2.mons[sd][ti]
                if int(mon.hp) == 0 or ((int(mon.volatile_flags) >> 63) & 1):
                    bench = [t for t in range(6)
                             if t not in (a0, a1)
                             and int(st2.mons[sd][t].cfg.species_id) != 0
                             and int(st2.mons[sd][t].hp) > 0]
                    if bench:
                        best = max(bench, key=lambda t: int(
                            st2.mons[sd][t].hp))
                        reps.append((sd, slot, best))
        applied = False
        for sd, slot, idx in reps:
            if sim.replace_apply(st2, sd, slot, idx) == 0:
                applied = True
        if applied:
            sim.replace_commit(st2)

    def _step_value(self, sim, st, side, own_acts, opp_acts, rng, k):
        from bindings.sim import BattleState, JointChoice, JOINT_NONE
        st2 = BattleState.from_buffer_copy(bytes(st))
        if k > 0:
            m = (0x9E3779B97F4A7C15 * (k + 1)) & 0xFFFFFFFFFFFFFFFF
            st2.rng.raw[0] ^= m
            st2.rng.raw[1] ^= m ^ 0xA5A5A5A5A5A5A5A5
        acts = {side: own_acts, 1 - side: opp_acts}
        ch = JointChoice()
        self._choice_actions_into(ch, acts)
        rc = sim.step(st2, ch)
        if rc != 0:
            return None
        if int(st2.game_over) != 0:
            return 1.0 if int(st2.winner) == int(side) else 0.0
        self._resolve_faints(sim, st2)
        _, _, vlogit, _, _, _, _, _ = self._forward(sim, st2, side)
        try:
            return 1.0 / (1.0 + float(np.exp(-vlogit)))
        except Exception:
            return 0.5

    def choose_actions(self, sim, st, side, rng):
        (act_logits, tgt_logits, _, ids, floats,
         mega_logits, _tera_logits, mega_action_logits) = self._forward(
            sim, st, side)
        if self.joint_search and self.is_ots and self.greedy:
            # top-k 我方聯合動作；對手以模型 greedy + obs_blend 預測
            cands = self._candidate_joint(
                sim, st, side, act_logits, tgt_logits, ids, floats, rng,
                self.joint_top_k)
            opp = 1 - side
            oa, ot, _, oids, ofloats, _, _, _ = self._forward(sim, st, opp)
            opp_cands = self._candidate_joint(
                sim, st, opp, oa, ot, oids, ofloats, rng, 1)
            opp_pair = opp_cands[0][1]
            best_pair = None
            best_val = -1e9
            for ci, (lp, pair) in enumerate(cands):
                vals = []
                for k in range(max(1, self.joint_chance)):
                    v = self._step_value(sim, st, side, pair, opp_pair,
                                         rng, k)
                    if v is not None:
                        vals.append(v)
                if not vals:
                    continue
                vmu = float(np.mean(vals))
                # 以 value 為主，可選 action log-prob 正則化避免亂偏離模型
                score = (vmu + self.joint_prior_weight * lp) * 100.0 \
                    - ci * 1e-3
                if score > best_val:
                    best_val = score
                    best_pair = pair
            if best_pair is not None:
                return best_pair
        mask = sim.legal_actions(st, side)
        acts = []
        for slot in range(2):
            ti = int(st.active_slots[side][slot])
            lc = legal_classes(mask, slot)
            act = {"kind": JOINT_NONE, "move_slot": 0,
                   "target_side": 0xFF, "target_slot": 0xFF,
                   "mega": 0, "tera": 0, "switch_team_idx": 0}
            if ti < 0 or not lc:
                acts.append(act)
                continue
            if self.greedy:
                chosen = max(lc, key=lambda c: float(act_logits[slot, c]))
            else:
                logits = np.array([float(act_logits[slot, c]) for c in lc])
                p = np.exp(logits - logits.max())
                p /= p.sum()
                chosen = lc[int(rng.choice(len(lc), p=p))]
            act = self._action_for_class(
                sim, st, side, slot, chosen, tgt_logits, rng, ids, floats)
            act["mega"] = self._mega_for_slot(
                st, side, slot, chosen, mask, mega_logits,
                mega_action_logits)
            acts.append(act)
        return acts
