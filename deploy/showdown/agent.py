#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""agent.py — 將 Showdown request JSON 轉成合法 `/choose` 指令並以 v32 決策。

核心原则：
- 策略強度來自 `OnnxPolicy`（v32 ONNX + obs_blend W=1.0）讀取 C 模擬器
  鏡像狀態（`sim.encode` / `move_damage_features`）。
- 但合法動作以 **Showdown request JSON 為權威**（moves 的 disabled/PP、
  side.pokemon 的 active/condition、bring-4 限制），再映射回本機 canonical
  move slot（招式按 move_id 升冪）與 team index；只在 Showdown 允許的類別中
  取模型 argmax。
- target 以 `OnnxPolicy._pick_target`（obs_blend）挑選；輸出 choice 字串時
  依 Showdown 語法（`move <moveid> [targetLoc]`、`switch <1-based slot>`、
  `team <positions>`）轉換，相鄰隊友為負、對手為正。
- 任何鏡像失敗或無合法動作 → 回傳 None，由 client 送 `default` 安全後備。
"""
from __future__ import annotations

import os
import sys

REPO = os.path.abspath(os.path.join(os.path.dirname(__file__),
                                    os.pardir, os.pardir))
for _p in (REPO, os.path.join(REPO, "data", "scripts"),
           os.path.join(REPO, "deploy", "inference")):
    if _p not in sys.path:
        sys.path.insert(0, _p)

import parse_replay as pr  # noqa: E402
from bindings.sim import JOINT_MOVE, JOINT_NONE, JOINT_SWITCH  # noqa: E402
from mirror import build_mirror_state, log_turn_number  # noqa: E402
from mega_prior import mega_prior_prob  # noqa: E402
from policy import (choose_slot_classes, load_obs_tables,  # noqa: E402
                    mon_move_id, obs_switch_in_score,
                    resolve_fakeout_collision, select_mega_slots,
                    target_logits_for_move)
from team import choose_team_order  # noqa: E402

SHOWDOWN_CHOOSABLE_TARGETS = {
    "normal", "any", "adjacentally", "adjacentallyorself", "adjacentfoe",
}


def _species_match(cfg_a_name: str, cfg_b_name: str) -> bool:
    return pr.to_id(cfg_a_name) == pr.to_id(cfg_b_name)


def _request_pokemon_hp_frac(entry: dict) -> float:
    cond = str(entry.get("condition") or "")
    if "fnt" in cond:
        return 0.0
    hp = cond.split(" ", 1)[0]
    if "/" not in hp:
        return 1.0
    try:
        cur, mx = hp.split("/", 1)
        cur = float(cur)
        mx = float(mx)
        return cur / mx if mx > 0 else 0.0
    except ValueError:
        return 0.0


def _request_side_entries(request: dict) -> list[dict]:
    side = request.get("side") or {}
    return list(side.get("pokemon") or [])


def _entry_species(entry: dict) -> str:
    det = entry.get("details") or ""
    if det:
        return pr.parse_details(det).get("species") or ""
    ident = entry.get("ident") or ""
    if ": " in ident:
        return ident.split(": ", 1)[1]
    return ""


def map_team_indices_to_request(request: dict, state, side: int,
                                names) -> tuple[dict, dict]:
    """本機 team index ↔ request.side.pokemon index（以 species 配對）。

    回傳 (local_to_req, req_to_local)。
    """
    entries = _request_side_entries(request)
    l2r, r2l = {}, {}
    local_species = []
    for ti in range(6):
        cfg = state.mons[side][ti].cfg
        if int(cfg.species_id) == 0:
            local_species.append("")
        else:
            local_species.append(names.name_of_cfg(cfg))
    for ri, ent in enumerate(entries):
        sp = _entry_species(ent)
        if not sp:
            continue
        for ti, lsp in enumerate(local_species):
            if not lsp or ti in l2r:
                continue
            if _species_match(lsp, sp):
                l2r[ti] = ri
                r2l[ri] = ti
                break
    return l2r, r2l


def allowed_classes_from_request(request: dict, state, side: int, slot: int,
                                 tables, names) -> tuple[set, list]:
    """依 Showdown request 產生本機 action class 合法集合（0..9）。"""
    allowed = set()
    active = request.get("active") or []
    act = active[slot] if slot < len(active) else None
    ti = int(state.active_slots[side][slot])
    if ti < 0:
        return allowed, []
    if not isinstance(act, dict):
        return allowed, []
    if act.get("commanding") or act.get("reviving"):
        return allowed, []
    # --- moves（map request move id -> 本機 canonical slot）---
    enabled_ids = set()
    for mv in act.get("moves") or []:
        if not isinstance(mv, dict):
            continue
        if mv.get("disabled"):
            continue
        pp = mv.get("pp")
        if pp is not None and int(pp) <= 0:
            continue
        mid_txt = pr.to_id(mv.get("id") or mv.get("move") or "")
        if mid_txt:
            enabled_ids.add(mid_txt)
    mon = state.mons[side][ti]
    if int(mon.transformed):
        moves = [int(mon.trans_moves[k]) for k in range(4)]
    else:
        moves = [int(mon.cfg.moves[k]) for k in range(4)]
    for k in range(4):
        mid = moves[k]
        if mid <= 0:
            continue
        mname = names.moves.get(mid, "")
        if not mname:
            continue
        if pr.to_id(mname) in enabled_ids:
            allowed.add(k)
    # --- switches（request.side.pokemon 中非 active、未擊倒的板凳）---
    if not act.get("trapped"):
        l2r, _ = map_team_indices_to_request(request, state, side, names)
        entries = _request_side_entries(request)
        for ti_m, ri in l2r.items():
            if ti_m == ti:
                continue
            if ti_m == int(state.active_slots[side][1 - slot]):
                continue
            ent = entries[ri]
            if ent.get("active"):
                continue
            if _request_pokemon_hp_frac(ent) <= 0.0:
                continue
            allowed.add(4 + ti_m)
    return allowed, [moves[k] if k < 4 else 0 for k in range(4)]


def _request_alive_active(request: dict) -> list:
    """Return alive active side.pokemon entries (empty if side list absent)."""
    side_pokemon = (request.get("side") or {}).get("pokemon") or []
    out = []
    for p in side_pokemon:
        if not isinstance(p, dict) or not p.get("active"):
            continue
        cond = str(p.get("condition") or "").strip().lower()
        if "fnt" in cond or cond.startswith("0/"):
            continue
        out.append(p)
    return out


def _filter_active_entries_for_alive(agent, entries: list, alive: list) -> list:
    """When request.active still carries a fainted slot, keep alive entries."""
    if not alive or len(entries) <= len(alive):
        return entries
    our_sets = getattr(agent, "our_sets", None) or []
    def _moves_for(species_txt: str):
        target = pr.to_id(species_txt or "")
        if not target:
            return None
        for st in our_sets:
            nm = pr.to_id(st.get("species") or st.get("name") or "")
            if nm and (nm == target or nm in target or target in nm):
                return {pr.to_id(x) for x in (st.get("moves") or [])}
        return None
    chosen = []
    used = set()
    for p in alive:
        sp = p.get("species") or p.get("details") or p.get("ident") or ""
        sm = _moves_for(sp)
        found = None
        if sm:
            for i, act in enumerate(entries):
                if i in used:
                    continue
                mids = {pr.to_id(m.get("id") or m.get("move") or "")
                        for m in (act.get("moves") or [])
                        if isinstance(m, dict)}
                if mids and (mids <= sm or sm <= mids):
                    found = i
                    break
        if found is None and len(chosen) < len(alive):
            for i in range(len(entries)):
                if i not in used:
                    found = i
                    break
        if found is not None:
            used.add(found)
            chosen.append((found, entries[found]))
    chosen.sort(key=lambda x: x[0])
    return [e for _, e in chosen[:len(alive)]]


def fallback_choice_from_request(agent, request: dict):
    """Mirror-fail safety fallback: pick strongest enabled damaging move from
    the Showdown request JSON (do not send `default` -> random/first move).
    Also caps the number of submitted choices to the number of unfainted
    active Pokemon so a stale fainted slot never triggers Showdown
    '[Invalid choice] ... more choices than unfainted Pokemon'."""
    names = agent.names
    moves_tbl, _chart = load_obs_tables()
    active = request.get("active") or []
    entries = []
    for slot in range(min(2, len(active))):
        act = active[slot]
        if (not isinstance(act, dict) or act.get("commanding")
                or act.get("reviving")):
            continue
        if not (act.get("moves") or []):
            continue
        entries.append(act)
    side_pokemon = (request.get("side") or {}).get("pokemon") or []
    alive = _request_alive_active(request)
    if side_pokemon:
        n_alive = len(alive)
        if n_alive <= 0:
            return "pass"
        entries = _filter_active_entries_for_alive(agent, entries, alive)
        entries = entries[:n_alive]
        n_slots = n_alive
    else:
        n_slots = len(entries)
    parts = []
    for act in entries:
        best = None
        first_status = None
        for mv in act.get("moves") or []:
            if not isinstance(mv, dict) or mv.get("disabled"):
                continue
            pp = mv.get("pp")
            if pp is not None and int(pp) <= 0:
                continue
            mid_txt = pr.to_id(mv.get("id") or mv.get("move") or "")
            mid = names.move_by_id.get(mid_txt)
            tgt = mv.get("target") or ""
            if first_status is None:
                first_status = (mid_txt, tgt)
            info = moves_tbl.get(mid) if mid else None
            if not info:
                continue
            _mt, cat, bp, _acc = info
            if cat == 2 or bp <= 0:
                continue
            score = float(bp)
            cand = (score, mid_txt, tgt)
            if best is None or cand[0] > best[0]:
                best = cand
        pick = best or (
            (0.0, first_status[0], first_status[1])
            if first_status is not None else None)
        if pick is None:
            parts.append("pass")
            continue
        _sc, mid_txt, tgt = pick
        mid_id = names.move_by_id.get(mid_txt)
        tgt_cls = tgt if tgt else (
            tables.move_target.get(mid_id, "") if mid_id is not None else "")
        # Locked/recharge requests may omit `target` (e.g. pseudo-move
        # "Recharge"); targetless Showdown moves with a choosable dex target
        # still require a target location in `/choose`.
        if tgt_cls in SHOWDOWN_CHOOSABLE_TARGETS or (
                not tgt and (mid_id is None
                             or tgt_cls in SHOWDOWN_CHOOSABLE_TARGETS)):
            parts.append(f"move {mid_txt} 1")
        else:
            parts.append(f"move {mid_txt}")
    if not parts:
        return "pass"
    # Preserve one comma-separated choice per alive active slot when two
    # actives are alive.  With one alive active, return a single choice only
    # (a trailing ", pass" can be counted as an extra choice by Showdown).
    if n_slots >= 2 and len(parts) == 1:
        parts.append("pass")
    return ", ".join(parts)


def mega_state_from_lines(lines, side_key: str):
    """Return (side_mega_used, set_of_mega_evolved_species_to_id).

    Showdown allows only one Mega Evolution per battle side.  Record every
    |-mega| line for our side (e.g. |-mega|p2a: Raichu|Raichu|Raichunite Y)
    so later turns never attempt a second Mega even if a request still offers
    canMegaEvo for another Mega-stone holder on the bench/active slot.
    """
    used = False
    done = set()
    prefix = f"|-mega|{side_key}"
    for ln in (lines or []):
        if not ln.startswith(prefix):
            continue
        used = True
        parts = ln.split("|")
        ident = parts[2] if len(parts) > 2 else ""
        spn = ident.split(": ", 1)[1] if ": " in ident else (
            parts[3] if len(parts) > 3 else "")
        k = pr.to_id(spn)
        if k:
            done.add(k)
    return used, done


def choose_move_choice(agent, request: dict, lines, battle_id: str):
    """回傳 (choice_str_or_None, info_dict)。"""
    sim = agent.sim
    tables = agent.tables
    names = agent.names
    policy = agent.policy
    side = agent.side
    rng = agent.rng
    our_side_key = "p1" if side == 0 else "p2"
    mir = build_mirror_state(
        sim, tables, battle_id, lines,
        cts_our_sets=getattr(agent, "our_sets", None),
        our_side_key=our_side_key)
    info = {
        "turn": mir.get("turn"),
        "sim_ok": mir.get("ok"),
        "sim_status": (mir.get("report") or {}).get("status"),
        "sim_reason": (mir.get("report") or {}).get("reason"),
        "source": None,
        "classes": None,
        "is_ots": mir.get("is_ots"),
    }
    if not mir["ok"]:
        info["source"] = "fallback_req"
        info["reason"] = "mirror_fail:" + str(info.get("sim_reason"))
        ch = fallback_choice_from_request(agent, request)
        if ch is None:
            info["source"] = "fallback"
            return None, info
        return ch, info
    # 對手未同意 OTS → 改用 CTS 觀測模式（is_ots=False）
    policy.is_ots = bool(mir.get("is_ots", True))
    state = mir["state"]
    (act_logits, tgt_logits, val_logit, ids, floats,
     mega_logits, _tera_logits, mega_action_logits) = policy._forward(
        sim, state, side)
    allowed_by_slot = []
    for slot in range(2):
        allowed, _ = allowed_classes_from_request(
            request, state, side, slot, tables, names)
        allowed_by_slot.append(allowed)
    # active slots 皆需合法動作；若無任何合法動作 → 安全後備 default
    active_slots = [s for s in range(2)
                    if int(state.active_slots[side][s]) >= 0
                    and request.get("active") and s < len(request["active"])
                    and isinstance(request["active"][s], dict)
                    and not request["active"][s].get("commanding")
                    and not request["active"][s].get("reviving")]
    for s in active_slots:
        if not allowed_by_slot[s]:
            info["source"] = "fallback_req"
            info["reason"] = f"slot{s}_no_allowed"
            ch = fallback_choice_from_request(agent, request)
            if ch is None:
                info["source"] = "fallback"
                return None, info
            return ch, info
    tactical = (bool(getattr(policy, "tactical_scoring", False))
                and getattr(policy, "greedy", False)
                and getattr(policy, "target_mode", "obs_blend") == "obs_blend")
    mech = None
    tac_cache = {}
    if tactical:
        try:
            import mech as mech
        except ImportError:
            import sys as _sys
            _here = os.path.join(REPO, "deploy", "inference")
            if _here not in _sys.path:
                _sys.path.insert(0, _here)
            import mech as mech
    # Shared with OnnxPolicy.choose_actions (tactical stack + joint Helping
    # Hand consistency); keeps live/eval parity in one place.
    allowed_slots = [
        set(allowed_by_slot[slot]) if slot in active_slots else set()
        for slot in range(2)
    ]
    side_key = "p1" if side == 0 else "p2"
    mega_used, mega_done_species = mega_state_from_lines(lines, side_key)
    try:
        agent.mega_used_species = set(mega_done_species)
    except Exception:
        pass
    l2r_b, _ = map_team_indices_to_request(request, state, side, names)
    brought = set(int(k) for k in l2r_b.keys())
    mega_allowed_slots = set()
    if not mega_used and getattr(policy, "mega_mode", "off") != "off":
        for slot in range(2):
            if slot not in active_slots:
                continue
            if request_mega_event(request, slot) is None:
                continue
            ti_m = int(state.active_slots[side][slot])
            if ti_m >= 0:
                sp_nm = pr.to_id(names.name_of_cfg(state.mons[side][ti_m].cfg))
                if sp_nm in mega_done_species:
                    continue
            mega_allowed_slots.add(slot)
    chosen = choose_slot_classes(
        policy, sim, state, side, allowed_slots, act_logits, ids, floats,
        mech_mod=mech, tac_cache=tac_cache)
    # 不可兩個槽同時換到同一隻板凳
    if (chosen[0] is not None and chosen[1] is not None
            and chosen[0] >= 4 and chosen[1] >= 4
            and chosen[0] == chosen[1]):
        allowed1 = allowed_by_slot[1] - {chosen[0]}
        if allowed1:
            chosen[1] = max(allowed1,
                            key=lambda c: float(act_logits[1, c]))
    # 組裝行動 dict（target 用 policy._pick_target / obs_blend）
    acts = []
    for slot in range(2):
        cls = chosen[slot]
        if cls is None:
            acts.append({"kind": JOINT_NONE, "move_slot": 0,
                         "target_side": 0xFF, "target_slot": 0xFF,
                         "mega": 0, "tera": 0, "switch_team_idx": 0})
            continue
        a = policy._action_for_class(
            sim, state, side, slot, cls, tgt_logits, rng, ids, floats)
        if tactical and mech is not None and int(cls) < 4:
            ti_t = int(state.active_slots[side][slot])
            mid_t = mon_move_id(state.mons[side][ti_t], int(cls))
            ts, tsl = mech.pick_target_tactical(
                policy, sim, state, side, slot, int(cls), mid_t,
                target_logits_for_move(tgt_logits, slot, int(cls)),
                rng, ids, floats,
                getattr(policy, "tactical_weights", {}))
            a["target_side"] = ts
            a["target_slot"] = tsl
        acts.append(a)
    # Optional live rollout shallow search (OTS only).  Reuse the plain
    # actions as the prior/base so request legality and fallbacks stay exact.
    searcher = getattr(agent, "searcher", None)
    if searcher is not None and bool(getattr(policy, "is_ots", False)):
        plain_acts = [dict(a) for a in acts]
        plain_chosen = list(chosen)
        try:
            h_before = dict(getattr(searcher, "health", {}) or {})
            timeout_before = int(h_before.get("rollout_timeouts", 0))
            s_acts = searcher.choose_actions(
                sim, state, side, agent.rng,
                allowed_by_slot=allowed_slots,
                allowed_team_indices=brought or None,
                base_acts=plain_acts,
                mega_allowed_by_slot=mega_allowed_slots)
            h_after = dict(getattr(searcher, "health", {}) or {})
            timeout_after = int(h_after.get("rollout_timeouts", 0))
            s_stats = dict(getattr(searcher, "last_stats", {}) or {})
            timed_out = (bool(s_stats.get("timed_out"))
                         or timeout_after > timeout_before
                         or s_stats.get("fallback") == "rollout_timeout")
            if s_acts is not None and not timed_out:
                cand = [dict(a) for a in s_acts]
                legal = len(cand) == 2
                if legal:
                    for slot in active_slots:
                        a = cand[slot]
                        kind = int(a.get("kind", 0))
                        if kind == JOINT_MOVE:
                            cls = int(a.get("move_slot", 0))
                            ti = int(state.active_slots[side][slot])
                            if ti < 0:
                                legal = False
                                break
                            mon = state.mons[side][ti]
                            mid = (int(mon.trans_moves[cls])
                                   if int(mon.transformed)
                                   else int(mon.cfg.moves[cls]))
                            tcls = policy.move_targets.get(mid, "")
                            ts = int(a.get("target_side", -1))
                            tsl = int(a.get("target_slot", -1))
                            if (ts == side and tsl == slot
                                    and tcls != "adjacentallyorself"):
                                legal = False
                                break
                        elif kind == JOINT_SWITCH:
                            idx = int(a.get("switch_team_idx", 0))
                            if brought and idx not in brought:
                                legal = False
                                break
                            cls = 4 + idx
                        else:
                            legal = False
                            break
                        if cls not in allowed_slots[slot]:
                            legal = False
                            break
                if not legal:
                    info["search_error"] = "illegal_or_empty_candidate"
                    info["search_stats"] = s_stats
                    acts = plain_acts
                    chosen = plain_chosen
                else:
                    for a in cand:
                        # Mega/tera eligibility is request-driven and
                        # re-applied below; never emit a double Mega.
                        a["mega"] = 0
                        a["tera"] = 0
                    acts = cand
                    for slot, a in enumerate(acts):
                        kind = int(a.get("kind", 0))
                        if kind == JOINT_MOVE:
                            chosen[slot] = int(a.get("move_slot", 0))
                        elif kind == JOINT_SWITCH:
                            chosen[slot] = 4 + int(a.get("switch_team_idx", 0))
                        else:
                            chosen[slot] = None
                    info["source"] = "model_search"
                    info["search_stats"] = s_stats
            else:
                if s_acts is not None and timed_out:
                    info["search_error"] = "timeout_fallback_plain"
                elif s_acts is None:
                    info["search_error"] = str(
                        s_stats.get("fallback", "search_none"))
                info["search_stats"] = s_stats
                acts = plain_acts
                chosen = plain_chosen
        except Exception as exc:  # keep plain policy on any search error
            info["search_error"] = repr(exc)
            acts = plain_acts
            chosen = plain_chosen
    resolve_fakeout_collision(
        policy, sim, state, side, acts, tgt_logits, rng, ids, floats)
    # Mega: decide at most ONE slot via shared helper (prior/smart gate keeps
    # the mega stone for a clearly better teammate, e.g. Raichu-Mega-Y).
    eligible = set()
    classes = []
    for slot in range(2):
        cls = chosen[slot]
        classes.append(int(cls) if cls is not None else None)
        if (not mega_used and cls is not None and cls < 4
                and request_mega_event(request, slot) is not None
                and getattr(policy, "mega_mode", "off") != "off"):
            ti_m = int(state.active_slots[side][slot])
            if ti_m >= 0:
                sp_nm = pr.to_id(names.name_of_cfg(state.mons[side][ti_m].cfg))
                if sp_nm in mega_done_species:
                    continue
            eligible.add(slot)
    megas = select_mega_slots(
        policy, sim, state, side, classes, eligible, mega_logits,
        mega_action_logits, ids, floats,
        allowed_team_indices=brought or None)
    for slot, flag in megas.items():
        if flag:
            acts[slot]["mega"] = 1
    choice, reason = format_choice_from_actions(
        agent, state, request, acts, active_slots)
    if choice is None:
        fb = fallback_choice_from_request(agent, request)
        if fb is not None:
            info["source"] = "fallback_req"
            info["reason"] = reason
            return fb, info
        info["source"] = "fallback"
        info["reason"] = reason
        return None, info
    if info.get("source") != "model_search":
        info["source"] = "model"
    info["classes"] = chosen
    info["value_logit"] = float(val_logit)
    return choice, info


def request_mega_event(request: dict, slot: int):
    """Showdown request.active[slot] 的 Mega 可用性 → 指令後綴字串。"""
    active = request.get("active") or []
    if slot >= len(active) or not isinstance(active[slot], dict):
        return None
    act = active[slot]
    if act.get("canMegaEvo"):
        return "mega"
    if act.get("canMegaEvoX"):
        return "megax"
    if act.get("canMegaEvoY"):
        return "megay"
    return None


def format_choice_from_actions(agent, state, request, acts,
                               active_slots=None):
    """把本機 action dict[2] 轉成 Showdown choice 字串。

    回傳 (choice_str_or_None, reason_or_None)。
    """
    names = agent.names
    tables = agent.tables
    side = int(agent.side)
    if active_slots is None:
        active_slots = [s for s in range(2)
                        if int(state.active_slots[side][s]) >= 0]
    parts = []
    mega_used = False
    l2r, _ = map_team_indices_to_request(request, state, side, names)
    for slot in range(2):
        a = acts[slot]
        if slot not in active_slots:
            parts.append("pass")
            continue
        if a["kind"] == JOINT_MOVE:
            ti = int(state.active_slots[side][slot])
            mon = state.mons[side][ti]
            ms = int(a["move_slot"])
            mid = int(mon.trans_moves[ms]) if int(mon.transformed) \
                else int(mon.cfg.moves[ms])
            mname = names.moves.get(mid, "")
            if not mname:
                return None, f"slot{slot}_unknown_move"
            m_id = pr.to_id(mname)
            tcls = tables.move_target.get(mid, "")
            tgt_txt = ""
            if tcls in SHOWDOWN_CHOOSABLE_TARGETS:
                ts = int(a["target_side"])
                tsl = int(a["target_slot"])
                if ts in (0, 1) and tsl in (0, 1):
                    if (ts == side and tsl == slot
                            and tcls != "adjacentallyorself"):
                        return None, f"slot{slot}_self_target"
                    loc = -(tsl + 1) if ts == side else (tsl + 1)
                    tgt_txt = f" {loc}"
                else:
                    return None, f"slot{slot}_missing_target"
            mega_txt = ""
            if int(a.get("mega", 0)) and not mega_used:
                ev = request_mega_event(request, slot)
                if ev:
                    mega_txt = f" {ev}"
                    mega_used = True
            parts.append(f"move {m_id}{tgt_txt}{mega_txt}")
        elif a["kind"] == JOINT_SWITCH:
            ti = int(a["switch_team_idx"])
            ri = l2r.get(ti)
            if ri is None:
                return None, f"slot{slot}_switch_unmapped"
            parts.append(f"switch {ri + 1}")
        else:
            return None, f"slot{slot}_none"
    return ", ".join(parts), None


def choose_force_switch(request: dict, agent=None, lines=None,
                        battle_id: str | None = None):
    """擊倒替換：存活板凳中挑選最佳登場者。

    無狀態時沿用 HP% 最高 fallback；live 有 agent/state 時以
    obs_switch_in_score（對對手 active 的攻防 + HP）挑選，避免把 4x 弱點
    的 Salamence 換進 Blizzard 之類的自殺替換。
    """
    fs = request.get("forceSwitch") or []
    entries = _request_side_entries(request)
    r2l = {}
    use_state = (agent is not None and lines is not None
                 and battle_id is not None)
    state = None
    side = 0
    ids = floats = None
    if use_state:
        try:
            side = int(agent.side)
            mir = build_mirror_state(
                agent.sim, agent.tables, battle_id, lines,
                cts_our_sets=getattr(agent, "our_sets", None),
                our_side_key="p1" if side == 0 else "p2")
            if mir.get("ok"):
                state = mir["state"]
                l2r, r2l = map_team_indices_to_request(
                    request, state, side, agent.names)
                ids, floats = agent.sim.encode(
                    state, perspective=side,
                    is_ots=bool(mir.get("is_ots", True)))
            else:
                state = None
        except Exception:
            state = None
    bench = []
    for ri, ent in enumerate(entries):
        if ent.get("active"):
            continue
        frac = _request_pokemon_hp_frac(ent)
        if frac <= 0.0:
            continue
        prio = frac
        if state is not None and ids is not None:
            ti = r2l.get(ri)
            if ti is not None:
                try:
                    prio = float(obs_switch_in_score(ids, floats, side, ti))
                except Exception:
                    prio = frac
        bench.append((prio, ri))
    bench.sort(key=lambda x: (-x[0], x[1]))
    parts = []
    used = set()
    for slot, need in enumerate(fs):
        if not need:
            continue
        pick = None
        for prio, ri in bench:
            if ri not in used:
                pick = ri
                break
        if pick is None:
            if not parts:
                return None
            # Doubles: both active fainted but only one bench mon left.
            # Showdown expects one action per switchFlag slot -> use pass.
            parts.append("pass")
            continue
        used.add(pick)
        parts.append(f"switch {pick + 1}")
    if not parts:
        return None
    return ", ".join(parts)


def choose_team_preview(agent, request: dict, lines):
    """團隊預覽：選 4 帶 2 先發並回傳 `team ...` 字串。"""
    max_choose = int(request.get("maxChosenTeamSize") or 4)
    if agent.team_order:
        order = list(agent.team_order)[:max_choose]
        try:
            agent.last_preview_info = {
                "preview_source": "override",
                "preview_order": [int(x) for x in order],
            }
        except Exception:
            pass
        return "team " + "".join(str(i + 1) for i in order)
    # 對手 showteam（從累積 protocol 行取另一側）
    opp_side = "p2" if agent.side == 0 else "p1"
    opp_species = []
    opp_sets = None
    for line in lines:
        if line.startswith(f"|showteam|{opp_side}|"):
            packed = line.split("|", 3)[3] if line.count("|") >= 3 else ""
            opp_sets = pr.unpack_showteam(packed)
            for s in opp_sets:
                opp_species.append(s.get("species", ""))
            break
    if not opp_species:
        # showteam 尚未到（CTS 或隊手未接受 OTS）時，至少用已公開的
        # |poke| 物種名做屬性相剋的帶隊/先發判斷。
        for line in lines:
            if line.startswith(f"|poke|{opp_side}|"):
                parts = line.split("|")
                if len(parts) >= 4:
                    sp = parts[3].split(",")[0].strip()
                    if sp:
                        opp_species.append(sp)
    if not opp_species and opp_sets:
        for s in opp_sets:
            sp = s.get("species") or s.get("name") or ""
            if sp:
                opp_species.append(sp)
    order = None
    preview_info = {"preview_source": "heuristic"}
    if opp_sets and getattr(agent, "preview_search", False):
        sim_info = {}
        try:
            import time as _time
            _t0 = _time.monotonic()
            from preview_search import choose_preview_simsearch
            order = choose_preview_simsearch(
                agent, opp_sets, opp_species, max_choose,
                info=sim_info)
            n_team = len(agent.our_team_dicts)
            if not (isinstance(order, (list, tuple))
                    and len(order) == max_choose
                    and len(set(int(x) for x in order)) == max_choose
                    and all(0 <= int(x) < n_team for x in order)):
                order = None
                preview_info = {
                    "preview_source": "fallback_heuristic",
                    "preview_elapsed": round(_time.monotonic() - _t0, 2),
                }
                preview_info.update(sim_info)
            else:
                order = [int(x) for x in order]
                preview_info = {
                    "preview_source": "sim",
                    "preview_elapsed": round(_time.monotonic() - _t0, 2),
                }
                preview_info.update(sim_info)
        except Exception as _exc:
            order = None
            preview_info = {
                "preview_source": "fallback_heuristic",
                "preview_reason": "exception:" + repr(_exc)[:120],
            }
    if order is None:
        order = choose_team_order(agent.our_team_dicts, opp_species,
                                  max_choose, agent.names,
                                  opp_sets=opp_sets or None)
    try:
        agent.last_preview_info = dict(preview_info)
    except Exception:
        pass
    return "team " + "".join(str(i + 1) for i in order)
