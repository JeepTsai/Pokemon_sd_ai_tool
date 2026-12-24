#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""train_ppo.py — Phase 3.2 on-policy PPO self-play（Kaggle GPU）。

- 以 BC checkpoint（v31）初始化 policy 與 frozen reference（KL 正則）。
- 同步批次收集自我對戰 trajectories（C 模擬器 `sim.step`；隊伍池 meta+CTS tech）。
- 每回合對所有 active games 的 2G 視角做一次 batched model forward，抽樣
  action class（合法遮罩 softmax）與 target（顯式目標招 target head），
  存 obs / action / target / legal mask / old logprob / value。
- terminal reward：win=1 / loss=0（draw 略過）；advantage = win − sigmoid(old_value)。
- PPO clipped surrogate + value BCE + entropy bonus + KL-to-reference action KL。
- 定時存 checkpoint（latest 每 iter、iter_NN 每 `--save-every` iter）；
  `--resume latest.pt` 載回 model/optimizer/iter/RNG state 續訓，
  `--iters` 視為總 iteration 數。
- 僅雲端 GPU 執行（本機無 torch）；C 模擬器於 kernel 內以 gcc 編譯。
"""
from __future__ import annotations

import argparse
import copy
import glob
import importlib.util
import json
import os
import sys
import time

import numpy as np

# REPO layout: 本檔在 <repo>/training/selfplay，或 kernel 解壓後的 repo root
HERE = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.abspath(os.path.join(HERE, os.pardir, os.pardir))
for _p in (HERE, REPO, os.path.join(REPO, "training", "bc"),
           os.path.join(REPO, "deploy", "inference")):
    if _p not in sys.path:
        sys.path.insert(0, _p)

import torch  # noqa: E402
import torch.nn.functional as F  # noqa: E402

import train_bc  # noqa: E402
from mega_prior import mega_prior_prob  # noqa: E402
from bindings import JointChoice, Sim, TEAM_SIZE  # noqa: E402
from bindings.sim import (  # noqa: E402
    JOINT_MOVE, JOINT_NONE, JOINT_SWITCH, MonConfig)
from selfplay_utils import explicit_target_candidates, preview_order  # noqa: E402

EXPLICIT_TARGET_CLASSES = {
    "normal", "any", "adjacentfoe", "randomnormal",
    "adjacentally", "adjacentallyorself",
}


def _load_move_target_classes():
    import csv
    out = {}
    path = os.path.join(REPO, "data", "static", "moves.csv")
    with open(path, encoding="utf-8", newline="") as fp:
        for row in csv.DictReader(fp):
            try:
                out[int(row["move_id"])] = (row.get("target") or "").lower()
            except Exception:
                continue
    return out


def _team_sig(team):
    return tuple(sorted((
        int(d["species_id"]), int(d["item_id"]), int(d["ability_id"]),
        tuple(sorted(int(x) for x in d["moves"] if int(x) > 0)),
    ) for d in team))


def _team_cfgs(team_dicts):
    arr = (MonConfig * TEAM_SIZE)()
    for i, d in enumerate(team_dicts[:TEAM_SIZE]):
        m = arr[i]
        m.species_id = int(d["species_id"])
        m.forme_id = int(d["forme_id"])
        m.item_id = int(d["item_id"])
        m.ability_id = int(d["ability_id"])
        for j, mv in enumerate(list(d.get("moves") or [])[:4]):
            m.moves[j] = int(mv)
        m.level = int(d.get("level", 50))
        for j in range(6):
            m.evs[j] = int(d["evs"][j]) if d.get("evs") else 0
            m.ivs[j] = int(d["ivs"][j]) if d.get("ivs") else 31
        m.nature_id = int(d.get("nature_id", 0))
        m.tera_type = int(d.get("tera_type", 0))
        m.happiness = int(d.get("happiness", 255))
        m.gender = int(d.get("gender", 0))
    return arr


def _load_team_pools(stat_points="infer"):
    with open(os.path.join(REPO, "data", "static",
                           "meta_teams_ots.json"), encoding="utf-8") as fp:
        meta = json.load(fp)["teams"]
    uniq, seen = [], set()
    for t in meta:
        sig = _team_sig(t)
        if sig in seen:
            continue
        seen.add(sig)
        uniq.append(t)
    tech_path = os.path.join(REPO, "data", "static",
                             "cts_tech_teams_v1.json")
    tech = []
    if os.path.isfile(tech_path):
        with open(tech_path, encoding="utf-8") as fp:
            tech = list(json.load(fp).get("teams") or [])
    if stat_points == "infer":
        scripts_dir = os.path.join(REPO, "data", "scripts")
        if scripts_dir not in sys.path:
            sys.path.insert(0, scripts_dir)
        import replay_to_sim as r2s
        tables = r2s.StaticTables()

        def _with_sp(team):
            out = []
            for d in team:
                nd = dict(d)
                evs = nd.get("evs")
                if not evs or sum(int(x) for x in evs) == 0:
                    nd["evs"] = r2s.infer_stat_points(
                        int(nd["species_id"]), int(nd.get("forme_id", 0)),
                        int(nd.get("nature_id", 0)), tables)
                nd["ivs"] = [31] * 6
                out.append(nd)
            return out
        uniq = [_with_sp(t) for t in uniq]
        tech = [_with_sp(t) for t in tech]
    return uniq, tech


def _legal10_bits(mask, slot):
    mm = int(mask.move_mask[slot]) & 0x0F
    sm = int(mask.switch_mask[slot]) & 0x3F
    return (mm | (sm << 4)) & 0x3FF


def _mon_move_id(mon, slot):
    if int(mon.transformed):
        return int(mon.trans_moves[slot])
    return int(mon.cfg.moves[slot])


def _handle_replacements(sim, st, rng):
    reps = []
    for side in (0, 1):
        a0 = int(st.active_slots[side][0])
        a1 = int(st.active_slots[side][1])
        for slot in (0, 1):
            ti = int(st.active_slots[side][slot])
            if ti < 0:
                continue
            mon = st.mons[side][ti]
            if int(mon.hp) == 0 or ((int(mon.volatile_flags) >> 63) & 1):
                bench = [t for t in range(6)
                         if t not in (a0, a1)
                         and int(st.mons[side][t].cfg.species_id) != 0
                         and int(st.mons[side][t].hp) > 0]
                if bench:
                    reps.append((side, slot, int(rng.choice(bench))))
    applied = False
    for side, slot, idx in reps:
        if sim.replace_apply(st, side, slot, idx) == 0:
            applied = True
    if applied:
        sim.replace_commit(st)


def _fill_choice(choice, acts_by_side):
    for side in (0, 1):
        for slot in (0, 1):
            a = acts_by_side[side][slot]
            ja = choice.act[side][slot]
            ja.kind = int(a["kind"])
            ja.move_slot = int(a["move_slot"])
            ja.target_side = int(a["target_side"])
            ja.target_slot = int(a["target_slot"])
            ja.mega = int(a.get("mega", 0))
            ja.tera = 0
            ja.switch_team_idx = int(a["switch_team_idx"])


def _masked_log_softmax(logits, mask_bool):
    return torch.log_softmax(logits.masked_fill(~mask_bool, -1e9),
                             dim=-1)


def _new_logprob(out, ids_t, kind_t, move_slot_t, sw_idx_t,
                 target_rel_t, tgt_bits_t, action_mask10_t,
                 mega_t, mega_legal_t):
    act_logits = out["action"].float()
    legal_bits = ((action_mask10_t.unsqueeze(-1) >> torch.arange(
        10, device=act_logits.device)) & 1).bool()
    any_legal = legal_bits.any(dim=-1, keepdim=True)
    safe = torch.where(any_legal, legal_bits,
                       torch.ones_like(legal_bits))
    logp = torch.log_softmax(act_logits.masked_fill(~safe, -1e9),
                             dim=-1)
    label = torch.where(
        kind_t == JOINT_MOVE, move_slot_t,
        torch.where(kind_t == JOINT_SWITCH, 4 + sw_idx_t,
                    torch.zeros_like(move_slot_t))).clamp(0, 9)
    slot_lp = logp.gather(-1, label.unsqueeze(-1)).squeeze(-1)
    slot_w = (kind_t != JOINT_NONE).float()
    lp = (slot_lp * slot_w).sum(dim=-1)
    # target logits (masked by stored target-valid bits)
    tgt_logits = out["target"].float()                  # [B,2,4]
    bits = tgt_bits_t.long()
    tmask = ((bits.unsqueeze(-1) >> torch.arange(
        4, device=tgt_logits.device)) & 1).bool()
    tany = tmask.any(dim=-1, keepdim=True)
    tsafe = torch.where(tany, tmask, torch.ones_like(tmask))
    tlogp = torch.log_softmax(
        tgt_logits.masked_fill(~tsafe, -1e9), dim=-1)
    trel = target_rel_t.clamp(min=0, max=3)
    t_lp = tlogp.gather(-1, trel.unsqueeze(-1)).squeeze(-1)
    t_used = (target_rel_t >= 0).float()
    lp = lp + (t_lp * t_used).sum(dim=-1)
    # mega Bernoulli（只在可 Mega 且出招的槽計入）
    mega_logits = out["mega"].float()                  # [B,2]
    mlp = -F.binary_cross_entropy_with_logits(
        mega_logits, mega_t.float(), reduction="none")
    mlp = (mlp * mega_legal_t.float()).sum(dim=-1)
    lp = lp + mlp
    return lp, logp, safe, slot_w, tlogp, tmask, slot_lp, t_lp, mlp


def collect_rollout(model, sim, meta_cfgs, tech_cfgs, meta_teams, tech_teams,
                    names, cfg, is_ots, rng,
                    move_targets, args, device):
    """同步收集 N 場自對戰；回傳 decisions list（已填 win）與統計。"""
    games = []
    for gi in range(args.games_per_iter):
        if tech_cfgs and rng.rand() < args.tech_prob:
            ia = int(rng.randint(len(tech_cfgs)))
            ta_team, ta_cfg = tech_teams[ia], tech_cfgs[ia]
        else:
            ia = int(rng.randint(len(meta_cfgs)))
            ta_team, ta_cfg = meta_teams[ia], meta_cfgs[ia]
        if tech_cfgs and rng.rand() < args.tech_prob:
            ib = int(rng.randint(len(tech_cfgs)))
            tb_team, tb_cfg = tech_teams[ib], tech_cfgs[ib]
        else:
            ib = int(rng.randint(len(meta_cfgs)))
            tb_team, tb_cfg = meta_teams[ib], meta_cfgs[ib]
        g_ots = (bool(is_ots) if is_ots is not None
                 else not (rng.rand() < args.cts_prob))
        if getattr(args, "bring4", 0):
            order_a = preview_order(ta_team, tb_team,
                                    getattr(args, "preview", "heur"),
                                    names, rng, g_ots)
            order_b = preview_order(tb_team, ta_team,
                                    getattr(args, "preview", "heur"),
                                    names, rng, g_ots)
            ta_cfg = _team_cfgs([ta_team[int(x)] for x in order_a])
            tb_cfg = _team_cfgs([tb_team[int(x)] for x in order_b])
            leads = (0, 1, 0, 1)
        else:
            lead_a = rng.permutation(6)[:2].tolist()
            lead_b = rng.permutation(6)[:2].tolist()
            leads = (lead_a[0], lead_a[1], lead_b[0], lead_b[1])
        seed = int((args.seed * 1000003 + gi * 7919
                    + len(games) * 17) & 0xFFFFFFFF)
        st = sim.reset(ta_cfg, tb_cfg, leads, seed=seed)
        games.append({"st": st, "traj": [], "turn": 0, "done": False,
                      "is_ots": g_ots})
    model.eval()
    total_decisions = 0
    with torch.no_grad():
        for turn in range(args.max_turns):
            active = [g for g in games if not g["done"]]
            if not active:
                break
            ids_l, fl_l, md_l, iso_l = [], [], [], []
            legal_masks = []
            meta_rows = []
            for g in active:
                g["turn"] += 1
                st = g["st"]
                g_ots = bool(g["is_ots"])
                for side in (0, 1):
                    ids, floats = sim.encode(st, perspective=side,
                                             is_ots=g_ots)
                    if cfg.damage_features:
                        md = sim.move_damage_features(st, side, g_ots)
                    else:
                        md = np.zeros((2, 4, 2, 5), dtype=np.float32)
                    mask = sim.legal_actions(st, side)
                    ids_l.append(ids.astype(np.int64))
                    fl_l.append(floats.astype(np.float32))
                    md_l.append(md.astype(np.float32))
                    iso_l.append(1 if g_ots else 0)
                    legal_masks.append(mask)
                    meta_rows.append((g, side))
                    # placeholder decisions appended after sampling
            ids_t = torch.from_numpy(np.stack(ids_l)).to(device)
            fl_t = torch.from_numpy(np.stack(fl_l)).to(device)
            md_t = torch.from_numpy(np.stack(md_l)).to(device)
            iso_t = torch.tensor(iso_l, dtype=torch.long, device=device)
            out = model(ids_t, fl_t, is_ots=iso_t, move_damage=md_t)
            act_logits = out["action"].float().detach()
            tgt_logits = out["target"].float().detach().cpu().numpy()
            mega_logits_np = out["mega"].float().detach().cpu().numpy()
            val_logits = out["value"].float().detach().cpu().numpy().reshape(-1)
            B = len(active) * 2
            mask10 = np.zeros((B, 2, 10), dtype=np.int64)
            for bi, mk in enumerate(legal_masks):
                for slot in range(2):
                    bits = _legal10_bits(mk, slot)
                    for c in range(10):
                        if (bits >> c) & 1:
                            mask10[bi, slot, c] = 1
            mask_t = torch.from_numpy(mask10.astype(bool)).to(device)
            legal_bits = mask_t
            slot_has = legal_bits.any(dim=-1)           # [B,2]
            safe = torch.where(slot_has.unsqueeze(-1), legal_bits,
                               torch.ones_like(legal_bits))
            logp = torch.log_softmax(
                act_logits.masked_fill(~safe, -1e9), dim=-1)
            probs = logp.exp()
            chosen = torch.zeros((B, 2), dtype=torch.long, device=device)
            act_logprob = torch.zeros((B, 2), dtype=torch.float32, device=device)
            # sample only slots with any legal action
            flat_active = slot_has.reshape(-1).nonzero(as_tuple=False).view(-1)
            if flat_active.numel() > 0:
                p_active = probs.reshape(-1, 10)[flat_active]
                p_active = p_active / p_active.sum(dim=-1, keepdim=True).clamp(min=1e-9)
                smp = torch.multinomial(p_active, 1).view(-1)
                chosen.reshape(-1)[flat_active] = smp
                act_logprob.reshape(-1)[flat_active] = logp.reshape(-1, 10)[
                    flat_active, smp]
            chosen_np = chosen.cpu().numpy()
            act_lp_np = act_logprob.cpu().numpy()
            # per-row CPU loop for target sampling & action dicts
            acts_by_game = {}
            row_idx = 0
            for gi, g in enumerate(active):
                st = g["st"]
                acts_side = {}
                for side in (0, 1):
                    bi = row_idx
                    row_idx += 1
                    mk = legal_masks[bi]
                    acts = []
                    kinds = [0, 0]
                    mslots = [255, 255]
                    swidxs = [255, 255]
                    tgt_rel = [-1, -1]
                    tgt_bits = [0, 0]
                    mega_flags = [0, 0]
                    mega_legal = [0, 0]
                    for slot in range(2):
                        cl = int(chosen_np[bi, slot])
                        bits = _legal10_bits(mk, slot)
                        if bits == 0:
                            acts.append({"kind": JOINT_NONE, "move_slot": 0,
                                         "target_side": 0xFF,
                                         "target_slot": 0xFF,
                                         "mega": 0,
                                         "switch_team_idx": 0})
                            continue
                        ti = int(st.active_slots[side][slot])
                        if cl < 4:
                            kinds[slot] = JOINT_MOVE
                            mslots[slot] = cl
                            mid = _mon_move_id(st.mons[side][ti], cl)
                            # Mega：head=模型抽樣（policy action）；
                            # prior=固定人類時機先驗（當環境，不進 policy
                            # gradient，與 eval/client 的 prior Mega 對齊）
                            mleg = 0
                            meg = 0
                            if (int(args.mega) != 0
                                    and ((int(mk.mega_mask) >> slot) & 1)):
                                if getattr(args, "mega_rule",
                                           "head") == "prior":
                                    sp_id = int(
                                        st.mons[side][ti].cfg.species_id)
                                    p_meg = mega_prior_prob(sp_id, mid)
                                    meg = 1 if p_meg >= 0.5 else 0
                                    mleg = 0
                                else:
                                    mleg = 1
                                    z = float(mega_logits_np[bi, slot])
                                    p_meg = 1.0 / (1.0 + np.exp(
                                        -max(-30.0, min(30.0, z))))
                                    meg = 1 if rng.rand() < p_meg else 0
                                    lp_meg = (-np.log1p(np.exp(-z)) if meg
                                              else -np.log1p(np.exp(z)))
                                    act_lp_np[bi, slot] += float(lp_meg)
                            mega_legal[slot] = mleg
                            mega_flags[slot] = meg
                            tclass = move_targets.get(mid, "")
                            ts_abs = 0xFF
                            tsl_abs = 0xFF
                            if tclass in EXPLICIT_TARGET_CLASSES:
                                valid = explicit_target_candidates(
                                    st, side, slot, tclass)
                                if valid:
                                    bm = 0
                                    for rel, _, _ in valid:
                                        bm |= (1 << rel)
                                    tgt_bits[slot] = bm
                                    rels = [v[0] for v in valid]
                                    tl = tgt_logits[bi, slot, rels].astype(
                                        np.float64)
                                    tl -= tl.max()
                                    pp = np.exp(tl)
                                    pp /= pp.sum()
                                    pick = int(rng.choice(len(rels), p=pp))
                                    rel = rels[pick]
                                    tgt_rel[slot] = rel
                                    # store target logprob in target
                                    act_lp_np[bi, slot] += float(
                                        np.log(max(pp[pick], 1e-12)))
                                    ts_abs = valid[pick][1]
                                    tsl_abs = valid[pick][2]
                            acts.append({"kind": JOINT_MOVE,
                                         "move_slot": cl,
                                         "target_side": ts_abs,
                                         "target_slot": tsl_abs,
                                         "mega": meg,
                                         "switch_team_idx": 0})
                        else:
                            kinds[slot] = JOINT_SWITCH
                            swidxs[slot] = cl - 4
                            acts.append({"kind": JOINT_SWITCH,
                                         "move_slot": 0,
                                         "target_side": 0xFF,
                                         "target_slot": 0xFF,
                                         "mega": 0,
                                         "switch_team_idx": cl - 4})
                    acts_side[side] = acts
                    dec = {
                        "ids": ids_l[bi],
                        "floats": fl_l[bi],
                        "move_damage": md_l[bi],
                        "is_ots": 1 if g_ots else 0,
                        "kind": kinds,
                        "move_slot": mslots,
                        "switch_idx": swidxs,
                        "target_rel": tgt_rel,
                        "tgt_bits": tgt_bits,
                        "mega": mega_flags,
                        "legal_mega": mega_legal,
                        "legal_move": [int(mk.move_mask[s]) & 0x0F
                                       for s in range(2)],
                        "legal_switch": [int(mk.switch_mask[s]) & 0x3F
                                         for s in range(2)],
                        "old_logprob": float(act_lp_np[bi].sum()),
                        "old_value_logit": float(val_logits[bi]),
                        "perspective": side,
                        "win": -1,
                    }
                    g["traj"].append(dec)
                acts_by_game[gi] = acts_side
            # step all active games
            for gi, g in enumerate(active):
                ch = JointChoice()
                _fill_choice(ch, acts_by_game[gi])
                rc = sim.step(g["st"], ch)
                if rc != 0:
                    rc = sim.step(g["st"], sim.default_choice(JOINT_NONE))
                if rc != 0:
                    g["done"] = True
                    g["winner"] = -1
                    continue
                _handle_replacements(sim, g["st"], rng)
                if int(g["st"].game_over) != 0:
                    g["done"] = True
                    g["winner"] = int(g["st"].winner)
    decisions = []
    wins = draws = 0
    total_turns = 0
    for g in games:
        w = int(g.get("winner", -1))
        total_turns += int(g.get("turn", 0))
        if w in (0, 1):
            wins += 1
        else:
            draws += 1
        for d in g["traj"]:
            if w in (0, 1):
                d["win"] = 1 if w == d["perspective"] else 0
            else:
                d["win"] = -1
            if d["win"] >= 0:
                decisions.append(d)
    n_mega_legal = sum(1 for d in decisions for s in (0, 1)
                       if d.get("legal_mega", [0, 0])[s])
    n_mega_used = sum(1 for d in decisions for s in (0, 1)
                      if d.get("mega", [0, 0])[s])
    return decisions, {"games": len(games), "decisions": len(decisions),
                       "wins_side0": wins, "draws": draws,
                       "turns": total_turns,
                       "cts_games": sum(1 for g in games if not g["is_ots"]),
                       "ots_games": sum(1 for g in games if g["is_ots"]),
                       "mega_legal": n_mega_legal,
                       "mega_used": n_mega_used}


def _tensors_from_decisions(decs, device):
    ids = torch.tensor(np.stack([d["ids"] for d in decs]), dtype=torch.long,
                       device=device)
    fl = torch.tensor(np.stack([d["floats"] for d in decs]),
                      dtype=torch.float32, device=device)
    md = torch.tensor(np.stack([d["move_damage"] for d in decs]),
                      dtype=torch.float32, device=device)
    iso = torch.tensor([d["is_ots"] for d in decs], dtype=torch.long,
                       device=device)
    kind = torch.tensor([d["kind"] for d in decs], dtype=torch.long,
                        device=device)
    ms = torch.tensor([d["move_slot"] for d in decs], dtype=torch.long,
                      device=device)
    sw = torch.tensor([d["switch_idx"] for d in decs], dtype=torch.long,
                      device=device)
    trel = torch.tensor([d["target_rel"] for d in decs], dtype=torch.long,
                        device=device)
    tbits = torch.tensor([d["tgt_bits"] for d in decs], dtype=torch.long,
                         device=device)
    lmv = torch.tensor([d["legal_move"] for d in decs], dtype=torch.long,
                       device=device)
    lsw = torch.tensor([d["legal_switch"] for d in decs], dtype=torch.long,
                       device=device)
    mask10 = lmv | (lsw << 4)
    old_lp = torch.tensor([d["old_logprob"] for d in decs],
                          dtype=torch.float32, device=device)
    old_val = torch.tensor([d["old_value_logit"] for d in decs],
                           dtype=torch.float32, device=device)
    win = torch.tensor([d["win"] for d in decs], dtype=torch.float32,
                       device=device)
    mega = torch.tensor([d.get("mega", [0, 0]) for d in decs],
                        dtype=torch.float32, device=device)
    mega_legal = torch.tensor([d.get("legal_mega", [0, 0]) for d in decs],
                              dtype=torch.long, device=device)
    return {"ids": ids, "floats": fl, "md": md, "iso": iso, "kind": kind,
            "ms": ms, "sw": sw, "trel": trel, "tbits": tbits,
            "mask10": mask10, "old_lp": old_lp, "old_val": old_val,
            "win": win, "mega": mega, "mega_legal": mega_legal}


def ppo_update(model, ref_model, decs, args, device, optimizer):
    tensors = _tensors_from_decisions(decs, device)
    N = len(decs)
    stats_acc = {
        "policy_loss": 0.0, "value_loss": 0.0, "entropy": 0.0,
        "kl": 0.0, "clipfrac": 0.0, "approx_kl": 0.0, "n": 0,
    }
    model.eval()
    for ep in range(args.ppo_epochs):
        perm = torch.randperm(N, device=device)
        for s in range(0, N, args.minibatch):
            idx = perm[s:s + args.minibatch]
            ids = tensors["ids"][idx]
            fl = tensors["floats"][idx]
            md = tensors["md"][idx]
            iso = tensors["iso"][idx]
            kind = tensors["kind"][idx]
            ms = tensors["ms"][idx]
            sw = tensors["sw"][idx]
            trel = tensors["trel"][idx]
            tbits = tensors["tbits"][idx]
            mask10 = tensors["mask10"][idx]
            old_lp = tensors["old_lp"][idx]
            old_val = tensors["old_val"][idx]
            win = tensors["win"][idx]
            mega = tensors["mega"][idx]
            mega_legal = tensors["mega_legal"][idx]
            out = model(ids, fl, is_ots=iso, move_damage=md)
            new_lp, logp, safe, slot_w, tlogp, tmask, slot_lp, t_lp, mlp = \
                _new_logprob(out, ids, kind, ms, sw, trel, tbits, mask10,
                             mega, mega_legal)
            ratio = torch.exp((new_lp - old_lp).clamp(-10.0, 10.0))
            adv = win - torch.sigmoid(old_val)
            if adv.numel() > 1 and float(adv.std()) > 1e-6:
                adv = (adv - adv.mean()) / (adv.std() + 1e-8)
            surr1 = ratio * adv
            surr2 = torch.clamp(ratio, 1.0 - args.clip_eps,
                                1.0 + args.clip_eps) * adv
            policy_loss = -torch.min(surr1, surr2).mean()
            vlog = out["value"].reshape(-1)
            value_loss = F.binary_cross_entropy_with_logits(vlog, win)
            probs = logp.exp()
            ent_slot = -(probs * logp).sum(dim=-1)
            entropy = (ent_slot * slot_w).sum() / slot_w.sum().clamp(min=1.0)
            kl = torch.tensor(0.0, device=device)
            if ref_model is not None and args.kl_coef > 0:
                with torch.no_grad():
                    rout = ref_model(ids, fl, is_ots=iso, move_damage=md)
                rlogp = torch.log_softmax(
                    rout["action"].float().masked_fill(
                        ~safe, -1e9), dim=-1)
                kl_terms = rlogp.exp() * (rlogp - logp)
                kl = (kl_terms.sum(dim=-1) * slot_w).sum() / \
                    slot_w.sum().clamp(min=1.0)
                # target head KL (only decisions with explicit targets)
                tused = (trel >= 0).float()
                tany = tmask.any(dim=-1, keepdim=True)
                tsafe = torch.where(tany, tmask,
                                    torch.ones_like(tmask))
                rtlogp = torch.log_softmax(
                    rout["target"].float().masked_fill(~tsafe, -1e9),
                    dim=-1)
                tkl_terms = (rtlogp.exp() * (rtlogp - tlogp)).sum(dim=-1)
                kl = kl + (tkl_terms * tused).sum() / \
                    tused.sum().clamp(min=1.0)
                # mega Bernoulli KL (ref || model)
                pr = torch.sigmoid(rout["mega"].float())
                pm = torch.sigmoid(out["mega"].float())
                pr_c = pr.clamp(1e-6, 1.0 - 1e-6)
                pm_c = pm.clamp(1e-6, 1.0 - 1e-6)
                mkl = (pr_c * (torch.log(pr_c) - torch.log(pm_c))
                       + (1.0 - pr_c) * (torch.log1p(-pr_c)
                                         - torch.log1p(-pm_c)))
                mkl = mkl * mega_legal.float()
                kl = kl + mkl.sum() / mega_legal.sum().clamp(min=1.0)
            loss = (policy_loss + args.vf_coef * value_loss
                    - args.ent_coef * entropy + args.kl_coef * kl)
            if ep == 0 and s == 0:
                print("[ppo-dbg] finite new_lp/old_lp/ratio/adv/val:",
                      bool(torch.isfinite(new_lp).all()),
                      bool(torch.isfinite(old_lp).all()),
                      bool(torch.isfinite(ratio).all()),
                      bool(torch.isfinite(adv).all()),
                      bool(torch.isfinite(vlog).all()),
                      "losses", float(policy_loss), float(value_loss),
                      float(entropy), float(kl), flush=True)
            optimizer.zero_grad(set_to_none=True)
            loss.backward()
            torch.nn.utils.clip_grad_norm_(model.parameters(), args.grad_clip)
            optimizer.step()
            stats_acc["policy_loss"] += float(policy_loss.detach())
            stats_acc["value_loss"] += float(value_loss.detach())
            stats_acc["entropy"] += float(entropy.detach())
            stats_acc["kl"] += float(kl.detach())
            with torch.no_grad():
                stats_acc["clipfrac"] += float(
                    ((ratio - 1.0).abs() > args.clip_eps).float().mean())
                stats_acc["approx_kl"] += float(
                    (old_lp - new_lp).mean())
            stats_acc["n"] += 1
    n = max(1, stats_acc["n"])
    return {k: (v / n if k != "n" else v) for k, v in stats_acc.items()}


def main(argv=None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--ckpt", required=True, help="BC init checkpoint (v31)")
    ap.add_argument("--out-dir", required=True)
    ap.add_argument("--iters", type=int, default=4)
    ap.add_argument("--games-per-iter", type=int, default=64)
    ap.add_argument("--tech-prob", type=float, default=0.25)
    ap.add_argument("--cts-prob", type=float, default=0.5)
    ap.add_argument("--max-turns", type=int, default=60)
    ap.add_argument("--ppo-epochs", type=int, default=2)
    ap.add_argument("--minibatch", type=int, default=128)
    ap.add_argument("--lr", type=float, default=3e-5)
    ap.add_argument("--clip-eps", type=float, default=0.2)
    ap.add_argument("--vf-coef", type=float, default=0.5)
    ap.add_argument("--ent-coef", type=float, default=0.01)
    ap.add_argument("--kl-coef", type=float, default=0.05)
    ap.add_argument("--grad-clip", type=float, default=1.0)
    ap.add_argument("--seed", type=int, default=42)
    ap.add_argument("--save-every", type=int, default=2)
    ap.add_argument("--mega", type=int, default=1,
                    help="1=自我對戰啟用 Mega；0=停用")
    ap.add_argument("--mega-rule", default="head",
                    choices=("head", "prior"),
                    help="head=模型 mega head 抽樣（進 logprob/KL）；"
                         "prior=招式條件先驗固定 Mega（當環境，不進 policy "
                         "gradient，與 eval/client 對齊）")
    ap.add_argument("--stat-points", default="infer",
                    choices=("zero", "infer"),
                    help="隊伍池 Champions Stat Points：infer=依 species/nature"
                         " 推估 32/32/2（SP-aware rollout）；zero=舊 evs=0")
    ap.add_argument("--bring4", type=int, default=0, choices=(0, 1),
                    help="1=live-aligned 4 帶 2（6 選 4 先發 2）；0=舊 6 隻全隊")
    ap.add_argument("--preview", default="heur", choices=("heur", "random"),
                    help="bring4 的 team preview 策略（heur 對齊 live/eval）")
    ap.add_argument("--resume", default=None,
                    help="續訓 checkpoint（latest.pt）；--iters 為總 iteration 數")
    ap.add_argument("--device", default="cuda")
    ap.add_argument("--smoke", action="store_true")
    args = ap.parse_args(argv)
    try:
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    except AttributeError:
        pass
    torch.manual_seed(args.seed)
    np.random.seed(args.seed)
    device = torch.device(args.device if torch.cuda.is_available()
                           else "cpu")
    print(f"[ppo] device={device} ckpt={args.ckpt}", flush=True)
    ck = torch.load(args.ckpt, map_location="cpu", weights_only=False)
    mcfg = train_bc.ModelConfig(**ck["model_config"])
    model = train_bc.EntityTransformerPolicy(mcfg).to(device)
    model.load_state_dict(ck["model"])
    model.eval()
    ref_model = None
    if args.kl_coef > 0:
        ref_model = copy.deepcopy(model).eval()
        for p in ref_model.parameters():
            p.requires_grad_(False)
    optimizer = torch.optim.AdamW(model.parameters(), lr=args.lr,
                                  weight_decay=0.0)
    rng = np.random.RandomState(args.seed)
    start_iter = 0
    if args.resume:
        rck = torch.load(args.resume, map_location="cpu", weights_only=False)
        model.load_state_dict(rck["model"])
        if "optimizer" in rck:
            optimizer.load_state_dict(rck["optimizer"])
        start_iter = int(rck.get("iter", 0))
        if "rng_numpy" in rck:
            rng.set_state(rck["rng_numpy"])
        if "rng_torch" in rck:
            torch.set_rng_state(rck["rng_torch"])
        print(f"[ppo] resumed from {args.resume} iter={start_iter}",
              flush=True)
    os.makedirs(args.out_dir, exist_ok=True)
    meta_teams, tech_teams = _load_team_pools(args.stat_points)
    meta_cfgs = [_team_cfgs(t) for t in meta_teams]
    tech_cfgs = [_team_cfgs(t) for t in tech_teams]
    names = None
    if args.bring4:
        import team as team_lib
        names = team_lib.StaticNames()
    move_targets = _load_move_target_classes()
    print(f"[ppo] meta_teams={len(meta_teams)} tech={len(tech_teams)} "
          f"bring4={args.bring4} preview={args.preview}", flush=True)
    with Sim() as sim:
        for it in range(start_iter, args.iters):
            t0 = time.time()
            decs, rstats = collect_rollout(
                model, sim, meta_cfgs, tech_cfgs, meta_teams, tech_teams,
                names, mcfg, None, rng, move_targets, args, device)
            t_roll = time.time() - t0
            if not decs:
                print("[ppo] empty rollout, skip", flush=True)
                continue
            t1 = time.time()
            ustats = ppo_update(model, ref_model, decs, args, device,
                                optimizer)
            t_upd = time.time() - t1
            # save checkpoint
            ck_out = {
                "format": "bc_ckpt_v1",
                "obs_schema_version": train_bc.OBS_SCHEMA_VERSION,
                "torch_version": torch.__version__,
                "model_config": ck["model_config"],
                "train_config": ck.get("train_config", {}),
                "model": {k: v.detach().cpu()
                          for k, v in model.state_dict().items()},
                "optimizer": optimizer.state_dict(),
                "iter": it + 1,
                "args": vars(args),
                "rng_numpy": rng.get_state(),
                "rng_torch": torch.get_rng_state(),
                "rollout": rstats,
                "update": ustats,
            }
            torch.save(ck_out, os.path.join(args.out_dir, "latest.pt"))
            if (args.save_every > 0 and
                    ((it + 1) % args.save_every == 0 or
                     it + 1 == args.iters)):
                torch.save(ck_out,
                           os.path.join(args.out_dir, f"iter_{it + 1:02d}.pt"))
            print(json.dumps({
                "iter": it + 1,
                "mode": f"cts={rstats['cts_games']}/ots={rstats['ots_games']}",
                "games": rstats["games"],
                "decisions": rstats["decisions"],
                "turns": rstats["turns"],
                "mega_legal": rstats.get("mega_legal", 0),
                "mega_used": rstats.get("mega_used", 0),
                "roll_sec": round(t_roll, 2),
                "update_sec": round(t_upd, 2),
                "games_per_sec": round(rstats["games"] / max(t_roll, 1e-6), 2),
                "policy_loss": round(ustats["policy_loss"], 4),
                "value_loss": round(ustats["value_loss"], 4),
                "entropy": round(ustats["entropy"], 4),
                "kl": round(ustats["kl"], 4),
                "clipfrac": round(ustats["clipfrac"], 4),
            }, ensure_ascii=False), flush=True)
    print("[ppo] done", flush=True)
    return 0


def unwrap(x):
    return x


if __name__ == "__main__":
    raise SystemExit(main())
