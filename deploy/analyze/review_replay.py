#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""review_replay.py — 對局檢討 CLI（Phase 2.6 MVP）。

將 Showdown replay 以 C 模擬器 resync 重建逐回合狀態，然後以 v27 ONNX 模型
評估該視角玩家的實際動作（機率/排名）、列出模型 top-k 替代動作與 C 精確
傷害/命中預覽，並依低機率/與模型首選差異排序標出關鍵回合。

用法：
    python deploy/analyze/review_replay.py replay.json.gz \
        --replay-id gen9championsvgc2026regmd-123 \
        --onnx deploy/onnx/reg_md_v27.onnx \
        --perspective p1 --out report.md

注意：replay 重建為 resync 近似（EV/性格/CTS 未揭露欄位近似，見
data/scripts/replay_to_sim.py）；CTS 模式的傷害預覽僅供參考，不代表對手真實配置。
"""
from __future__ import annotations

import argparse
import csv
import gzip
import json
import os
import sys
from typing import Optional

import numpy as np

REPO = os.path.abspath(os.path.join(os.path.dirname(__file__),
                                    os.pardir, os.pardir))
for p in (os.path.join(REPO, "data", "scripts"), REPO,
          os.path.join(REPO, "deploy", "inference")):
    if p not in sys.path:
        sys.path.insert(0, p)

import parse_replay as pr  # noqa: E402
import replay_to_sim as r2s  # noqa: E402
import cts_move_prior as cts_prior  # noqa: E402
import policy as polmod  # noqa: E402
from bindings import Sim  # noqa: E402
from bindings.sim import JOINT_MOVE, JOINT_NONE, JOINT_SWITCH  # noqa: E402


def _load_replay(path: str, replay_id: Optional[str]) -> dict:
    records = []
    if path.endswith(".gz"):
        with gzip.open(path, "rt", encoding="utf-8") as fp:
            for line in fp:
                if line.strip():
                    records.append(json.loads(line))
    else:
        with open(path, encoding="utf-8") as fp:
            data = json.load(fp)
        records = data if isinstance(data, list) else [data]
    for rec in records:
        if replay_id is None or str(rec.get("id")) == replay_id:
            return rec
    raise SystemExit(f"replay_id {replay_id!r} 找不到於 {path}")


def _load_species_names() -> dict:
    out = {}
    path = os.path.join(REPO, "data", "static", "species.csv")
    with open(path, encoding="utf-8", newline="") as fp:
        for row in csv.DictReader(fp):
            key = (int(row["species_id"]), int(row["forme_id"]))
            out.setdefault(key, row["name"])
    return out


def _softmax_masked(logits: np.ndarray, lc: list) -> dict:
    vals = np.array([float(logits[c]) for c in lc], dtype=np.float64)
    vals -= vals.max()
    ex = np.exp(vals)
    ex /= ex.sum()
    return {c: float(p) for c, p in zip(lc, ex)}


def _class_label(cls, st, side, slot, tables, species_names) -> str:
    ti = int(st.active_slots[side][slot])
    if ti < 0:
        return "pass"
    mon = st.mons[side][ti]
    if cls < 4:
        mid = polmod.mon_move_id(mon, cls)
        return tables.move_name.get(mid, f"move#{mid}")
    ti2 = cls - 4
    m2 = st.mons[side][ti2]
    key = (int(m2.current_species_id), int(m2.current_forme_id))
    name = species_names.get(key, f"sp#{key[0]}")
    hp = int(m2.hp)
    mx = max(1, int(m2.max_hp))
    return f"switch→{name} ({100 * hp // mx}% HP)"


def _damage_note(sim, st, side, slot, move_slot, tables) -> str:
    enemy = 1 - side
    parts = []
    for d in range(2):
        di = int(st.active_slots[enemy][d])
        if di < 0 or int(st.mons[enemy][di].hp) == 0:
            continue
        p = sim.damage_preview(st, side, slot, move_slot, enemy, d)
        if p is None:
            continue
        hp = max(1, int(st.mons[enemy][di].hp))
        key = (int(st.mons[enemy][di].current_species_id),
               int(st.mons[enemy][di].current_forme_id))
        name = _species_names_cache.get(key, f"foe{d}")
        if int(p.flags) & 0x01 and int(p.flags) & 0x04:
            parts.append(f"{name}: immune")
        elif int(p.flags) & 0x04:
            parts.append(
                f"{name}: {p.dmg_min}-{p.dmg_max} "
                f"({100 * p.dmg_min // hp}-{100 * p.dmg_max // hp}% HP, "
                f"hit {p.hit_pct}%)")
    return "; ".join(parts)


_species_names_cache: dict = {}


def _embed_for_review(relative_paths: list) -> str:
    out = []
    for rel in relative_paths:
        path = os.path.join(REPO, rel)
        if os.path.isfile(path):
            out.append(f"![{os.path.basename(rel)}]({rel})")
    return "\n\n".join(out)


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description="Showdown replay 對局檢討 CLI")
    ap.add_argument("replay", help="replay .json / .jsonl(.gz)")
    ap.add_argument("--replay-id", default=None)
    ap.add_argument("--onnx", required=True,
                    help="v27 系列 ONNX（逗號分隔可集成）")
    ap.add_argument("--perspective", default="p1", choices=("p1", "p2"))
    ap.add_argument("--is-ots", default="auto",
                    choices=("auto", "1", "0"))
    ap.add_argument("--top-k", type=int, default=3)
    ap.add_argument("--flag-prob", type=float, default=0.25,
                    help="實際動作機率低於此值視為可疑/關鍵回合")
    ap.add_argument("--max-turns", type=int, default=0)
    ap.add_argument("--out", default=None, help="輸出 Markdown 路徑")
    ap.add_argument("--no-embed-images", action="store_true")
    args = ap.parse_args(argv)

    rec = _load_replay(args.replay, args.replay_id)
    parsed = pr.parse_replay_record(rec)
    tables = r2s.StaticTables()
    species_names = _load_species_names()
    _species_names_cache.clear()
    _species_names_cache.update(species_names)

    has_showteam = (bool(parsed.get("showteam", {}).get("p1"))
                    and bool(parsed.get("showteam", {}).get("p2")))
    if args.is_ots == "auto":
        is_ots = has_showteam
    else:
        is_ots = args.is_ots == "1"
    side = 0 if args.perspective == "p1" else 1

    import onnxruntime as ort
    paths = [p.strip() for p in args.onnx.split(",") if p.strip()]
    sessions = [ort.InferenceSession(p, providers=["CPUExecutionProvider"])
                for p in paths]
    search_policy = polmod.OnnxPolicy(
        paths, is_ots=is_ots, target_mode="obs_blend", damage_weight=1.0)

    turns = []

    def on_turn(trec: dict):
        if int(trec.get("rc", 0)) != 0:
            return
        if args.max_turns and int(trec["turn"]) > args.max_turns:
            return
        st = trec["state_before"]
        ids, floats = sim.encode(st, perspective=side, is_ots=is_ots)
        feeds = {
            "ids": ids.astype(np.int64)[None, :],
            "floats": floats.astype(np.float32)[None, :],
            "is_ots": np.array([1 if is_ots else 0], dtype=np.int64),
        }
        act_acc = None
        tgt_acc = None
        val_acc = None
        md = None
        fp = None
        for sess in sessions:
            sfeeds = feeds
            names = {i.name for i in sess.get_inputs()}
            if "move_damage" in names:
                if md is None:
                    md = sim.move_damage_features(st, side, bool(is_ots))
                sfeeds = dict(sfeeds)
                sfeeds["move_damage"] = md[None, ...]
            if "foe_prior" in names:
                if fp is None:
                    fp = cts_prior.foe_prior_features_from_state(st, side)
                sfeeds = dict(sfeeds)
                sfeeds["foe_prior"] = fp[None, ...]
            outs = sess.run(None, sfeeds)
            a = outs[0][0].astype(np.float32)
            t = outs[1][0].astype(np.float32)
            v = float(outs[4][0]) if np.ndim(outs[4]) > 0 else float(outs[4])
            act_acc = a if act_acc is None else act_acc + a
            tgt_acc = t if tgt_acc is None else tgt_acc + t
            val_acc = v if val_acc is None else val_acc + v
        act_logits = act_acc / len(sessions)
        val_logit = val_acc / len(sessions)
        try:
            win_prob = 1.0 / (1.0 + np.exp(-val_logit))
        except Exception:
            win_prob = 0.5
        mask = sim.legal_actions(st, side)
        raw_acts = trec["actions"][side]
        slot_reports = []
        for slot in range(2):
            lc = polmod.legal_classes(mask, slot)
            if not lc:
                continue
            probs = _softmax_masked(act_logits[slot], lc)
            rank = sorted(lc, key=lambda c: probs[c], reverse=True)
            model_top = rank[0]
            a = raw_acts[slot]
            kind = int(a["kind"])
            if kind == JOINT_MOVE:
                actual_cls = int(a["move_slot"])
            elif kind == JOINT_SWITCH:
                actual_cls = 4 + int(a["switch_team_idx"])
            else:
                actual_cls = None
            actual_prob = probs.get(actual_cls, 0.0) if actual_cls is not None else None
            actual_label = (_class_label(actual_cls, st, side, slot,
                                         tables, species_names)
                            if actual_cls is not None else "pass")
            alts = []
            for c in rank[:args.top_k]:
                label = _class_label(c, st, side, slot, tables, species_names)
                dmg = ""
                if c < 4:
                    dmg = _damage_note(sim, st, side, slot, c, tables)
                alts.append({
                    "cls": c, "label": label, "prob": probs[c],
                    "is_actual": (c == actual_cls), "dmg": dmg,
                })
            slot_reports.append({
                "slot": slot,
                "actual_cls": actual_cls,
                "actual_label": actual_label,
                "actual_prob": actual_prob,
                "model_top": model_top,
                "model_top_label": _class_label(
                    model_top, st, side, slot, tables, species_names),
                "model_top_prob": probs[model_top],
                "top_gap": probs[model_top] - (
                    actual_prob if actual_prob is not None else 0.0),
                "alts": alts,
            })
        search_acts = search_policy.choose_actions(st=st, sim=sim, side=side,
                                                   rng=np.random.RandomState(0))
        search_labels = []
        for slot in range(2):
            sa = search_acts[slot]
            if int(sa["kind"]) == JOINT_MOVE:
                lb = _class_label(int(sa["move_slot"]), st, side, slot,
                                  tables, species_names)
                if sa["target_side"] in (0, 1):
                    lb += f" → target side{sa['target_side']} slot{sa['target_slot']}"
                search_labels.append(lb)
            elif int(sa["kind"]) == JOINT_SWITCH:
                lb = _class_label(4 + int(sa["switch_team_idx"]), st, side,
                                  slot, tables, species_names)
                search_labels.append(lb)
            else:
                search_labels.append("pass")
        sus = 0.0
        for sr in slot_reports:
            if sr["actual_prob"] is not None:
                sus += max(0.0, 1.0 - sr["actual_prob"])
        turns.append({
            "turn": int(trec["turn"]),
            "win_prob": win_prob,
            "slots": slot_reports,
            "search_labels": search_labels,
            "sus": sus,
        })

    with Sim() as sim_ctx:
        sim = sim_ctx
        report = r2s.simulate_replay(
            parsed, sim, tables, assume_evs=(0, 0, 0, 0, 0, 0),
            hp_tolerance=100, on_turn=on_turn, resync=True)
    report.pop("state", None)

    # 產生 Markdown
    lines = []
    lines.append(f"# 對局檢討報告 — {parsed.get('replay_id')}")
    lines.append("")
    lines.append(f"- 視角：**{args.perspective}**（模擬器側別 {side}）")
    lines.append(f"- 模式：**{'OTS' if is_ots else 'CTS'}**"
                 f"（{'全公開隊伍表' if is_ots else 'CTS：未揭示欄位為近似，傷害預覽僅供參考'}）")
    lines.append(f"- 模型：`{args.onnx}`")
    lines.append(f"- 模擬重建：status={report.get('status')} "
                 f"turns={report.get('turns_simulated')}/"
                 f"{report.get('turns_total')} 近似=resync EV0")
    if not args.no_embed_images:
        emb = _embed_for_review([
            f"deploy/../../../runs/review_{parsed.get('replay_id')}.png"])
        if emb:
            lines.append("")
            lines.append(emb)
    lines.append("")
    if not turns:
        lines.append("（無可評估回合）")
    else:
        total_prob = sum(
            sr["actual_prob"] for t in turns for sr in t["slots"]
            if sr["actual_prob"] is not None)
        n_slots = sum(1 for t in turns for sr in t["slots"]
                      if sr["actual_prob"] is not None)
        mismatch = sum(1 for t in turns for sr in t["slots"]
                       if sr["actual_prob"] is not None
                       and sr["actual_cls"] != sr["model_top"])
        flagged = sum(
            1 for t in turns for sr in t["slots"]
            if sr["actual_prob"] is not None
            and sr["actual_prob"] < args.flag_prob)
        lines.append("## 摘要")
        lines.append("")
        lines.append(f"- 評估回合數：{len(turns)}；動作槽數：{n_slots}")
        lines.append(f"- 實際動作平均模型機率："
                     f"{(total_prob / max(1, n_slots)):.3f}")
        lines.append(f"- 實際動作≠模型首選槽數：{mismatch}")
        lines.append(f"- 低於門檻（<{args.flag_prob:.2f}）槽數：{flagged}")
        lines.append("")
        lines.append("## 逐回合概覽")
        lines.append("")
        lines.append("| Turn | 預估勝率 | 實際動作（機率） | 模型首選 | 搜尋建議 |")
        lines.append("|---:|---:|---|---|---|")
        for t in turns:
            act_cells = []
            for sr in t["slots"]:
                ap = sr["actual_prob"]
                phat = "—" if ap is None else f"{ap:.2f}"
                act_cells.append(f"S{sr['slot']} {sr['actual_label']} ({phat})")
            top_cells = [f"S{sr['slot']} {sr['model_top_label']} "
                         f"({sr['model_top_prob']:.2f})"
                         for sr in t["slots"]]
            lines.append(
                f"| {t['turn']} | {t['win_prob']:.2f} | "
                + "<br>".join(act_cells) + " | "
                + "<br>".join(top_cells) + " | "
                + "<br>".join(t["search_labels"]) + " |")
        lines.append("")
        lines.append("## 關鍵回合（依與模型偏好差異排序）")
        lines.append("")
        ranked = sorted(turns, key=lambda x: -x["sus"])[:8]
        for t in ranked:
            lines.append(f"### Turn {t['turn']}（模型估計我方勝率 "
                         f"{t['win_prob']:.2f}，差異分 {t['sus']:.2f}）")
            lines.append("")
            for sr in t["slots"]:
                ap = sr["actual_prob"]
                phat = "—" if ap is None else f"{ap:.3f}"
                lines.append(f"- **Slot {sr['slot']}** 實際：{sr['actual_label']}"
                             f"（機率 {phat}）；模型首選："
                             f"{sr['model_top_label']}（{sr['model_top_prob']:.3f}）")
                for alt in sr["alts"]:
                    mark = "★" if alt["is_actual"] else " "
                    dmg = f"；{alt['dmg']}" if alt["dmg"] else ""
                    lines.append(f"  - {mark} 替代：{alt['label']} "
                                 f"p={alt['prob']:.3f}{dmg}")
            lines.append(f"- 搜尋建議（obs_blend W=1.0）："
                         + "；".join(t["search_labels"]))
            lines.append("")
    text = "\n".join(lines) + "\n"
    if args.out:
        os.makedirs(os.path.dirname(os.path.abspath(args.out)),
                    exist_ok=True)
        with open(args.out, "w", encoding="utf-8") as fp:
            fp.write(text)
        print(f"[review] wrote {args.out} ({len(turns)} turns)")
    else:
        sys.stdout.reconfigure(encoding="utf-8")
        print(text)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
