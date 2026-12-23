#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""test_train_bc_weighting.py -- CPU test for sample_weight on all loss terms.

Requires PyTorch (cloud/Kaggle); skips cleanly when torch is unavailable.
"""
from __future__ import annotations

import os
import sys
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
if HERE not in sys.path:
    sys.path.insert(0, HERE)

try:
    import torch
    import torch.nn.functional as F
except ImportError:  # local non-cloud host
    torch = None

if torch is not None:
    import train_bc


if torch is None:
    class _Skip(unittest.TestCase):
        @unittest.skip("PyTorch not installed on local host")
        def test_skip(self):
            pass
else:
    class _DummyModel(torch.nn.Module):
        def __init__(self, scale=1.0):
            super().__init__()
            B = 2
            action = torch.zeros(B, 2, 10)
            action[0, :, 0] = 2.0 * scale
            action[0, :, 1] = -0.5 * scale
            action[1, :, 1] = 1.0 * scale
            action[1, :, 2] = -1.5 * scale
            target = (torch.arange(B * 2 * 4 * 4, dtype=torch.float32)
                      .reshape(B, 2, 4, 4) * 0.03 * scale)
            self.out = {
                "action": action,
                "target": target,
                "mega": torch.zeros(B, 2),
                "tera": torch.zeros(B, 2),
                "value": torch.zeros(B),
                "gate": torch.tensor([[1.0, -0.5], [-1.0, 2.0]]) * scale,
                "move": torch.tensor(
                    [[[0.5, -0.5, 0.0, 1.0], [0.0, 0.2, -0.2, 0.4]],
                     [[-1.0, 1.0, 0.3, -0.3], [0.1, 0.9, -0.9, 0.2]]]) * scale,
                "switch": torch.zeros(B, 2, 6),
                "foe_move": torch.zeros(B, 2, 128),
            }

        def forward(self, ids, floats, is_ots=None, move_damage=None,
                    foe_prior=None):
            return self.out

    class WeightingTest(unittest.TestCase):
        def _batch(self):
            B = 2
            ids = torch.zeros(B, train_bc.OBS_ID_DIM, dtype=torch.long)
            for b in range(B):
                for m, slot in ((6, 0), (7, 1)):
                    ids[b, m * 17 + 12] = slot
                    ids[b, m * 17 + 0] = 25
            batch = {
                "ids": ids,
                "floats": torch.zeros(B, train_bc.OBS_FLOAT_DIM),
                "action_kind": torch.tensor([[1, 1], [1, 2]], dtype=torch.long),
                "action_move_slot": torch.tensor([[0, 1], [2, 0]],
                                                 dtype=torch.long),
                "action_switch_idx": torch.tensor([[0, 0], [0, 3]],
                                                  dtype=torch.long),
                "action_target_side": torch.tensor([[1, 0], [1, 0]],
                                                   dtype=torch.long),
                "action_target_slot": torch.tensor([[0, 1], [0, 1]],
                                                   dtype=torch.long),
                "action_mega": torch.zeros(B, 2),
                "action_tera": torch.zeros(B, 2),
                "legal_move_mask": torch.full((B, 2), 15, dtype=torch.long),
                "legal_switch_mask": torch.full((B, 2), 63, dtype=torch.long),
                "win": torch.tensor([1.0, 0.0]),
                "sample_weight": torch.tensor([1.0, 0.2]),
                "foe_move_label": torch.zeros(B, 2, 128),
                "is_ots": torch.ones(B, dtype=torch.long),
            }
            batch["foe_move_label"][0, 0, 3] = 1.0
            batch["foe_move_label"][1, 1, 5] = 1.0
            return batch

        def test_weighted_aux_terms_match_manual(self):
            batch = self._batch()
            tcfg = train_bc.TrainConfig(kl_coef=1.0)
            model = _DummyModel(1.0)
            ref = _DummyModel(0.5)
            loss, stats = train_bc.compute_loss_and_stats(
                model, batch, tcfg, ref_model=ref)
            self.assertTrue(torch.isfinite(loss))
            loss2, stats2 = train_bc.compute_loss_and_stats(
                model, batch, tcfg, ref_model=ref)
            # gate: weighted BCE over valid slots
            gate = model.out["gate"]
            y = torch.tensor([[0.0, 0.0], [0.0, 1.0]])
            g_bce = F.binary_cross_entropy_with_logits(
                gate, y, reduction="none")
            sw = batch["sample_weight"].view(2, 1)
            g_w = torch.ones_like(g_bce) * sw
            g_exp = (g_bce * g_w).sum() / g_w.sum()
            self.assertAlmostEqual(
                stats["gate_loss_sum"] / stats["gate_loss_n"],
                float(g_exp), places=5)
            # move_aux: only move slots valid; row0 both move, row1 slot0 move
            m_ce = F.cross_entropy(
                model.out["move"].reshape(-1, 4),
                torch.tensor([0, 1, 2, 0]),
                reduction="none").reshape(2, 2)
            mv_mask = torch.tensor([[1.0, 1.0], [1.0, 0.0]])
            m_w = mv_mask * sw
            m_exp = (m_ce * m_w).sum() / m_w.sum()
            self.assertAlmostEqual(
                stats["move_aux_loss_sum"] / stats["move_aux_loss_n"],
                float(m_exp), places=5)
            # switch_aux: only row1 slot1 is switch
            s_ce = F.cross_entropy(
                model.out["switch"].reshape(-1, 6),
                torch.tensor([0, 0, 0, 3]),
                reduction="none").reshape(2, 2)
            sv_mask = torch.tensor([[0.0, 0.0], [0.0, 1.0]])
            s_w = sv_mask * sw
            s_exp = (s_ce * s_w).sum() / s_w.sum()
            self.assertAlmostEqual(
                stats["switch_aux_loss_sum"] / stats["switch_aux_loss_n"],
                float(s_exp), places=5)
            # aux_move weighted by sample_weight per row
            fml = batch["foe_move_label"].float()
            fmlog = model.out["foe_move"]
            bce_full = F.binary_cross_entropy_with_logits(
                fmlog, fml, reduction="none")  # [2,2,128]
            sw3 = batch["sample_weight"].view(2, 1, 1)
            aux_num = (bce_full * sw3).sum()
            aux_den = (torch.ones(2, 2) * sw.view(2, 1)).sum() * 128.0
            aux_exp = aux_num / aux_den
            self.assertAlmostEqual(
                stats["aux_move_loss_sum"] / stats["aux_move_loss_n"],
                float(aux_exp), places=5)
            # KL weighted by sample_weight over valid slots
            logp = torch.log_softmax(model.out["action"].float(), dim=-1)
            ref_logp = torch.log_softmax(ref.out["action"].float(), dim=-1)
            kl = (ref_logp.exp() * (ref_logp - logp)).sum(dim=-1)
            kl_w = torch.ones_like(kl) * sw
            kl_exp = (kl * kl_w).sum() / kl_w.sum()
            self.assertAlmostEqual(
                stats["kl_loss_sum"] / stats["kl_loss_n"],
                float(kl_exp), places=5)
            self.assertGreater(float(kl_exp), 0.0)
            acc = {}
            train_bc._merge_stats(acc, stats)
            acc["loss_sum"] = float(loss)
            acc["loss_batches"] = 1.0
            summ = train_bc._summarize_stats(acc)
            for key in ("gate_loss", "move_aux_loss", "switch_aux_loss",
                        "aux_move_loss", "kl_loss", "gate_acc", "target_acc"):
                self.assertIn(key, summ)
                self.assertTrue(torch.isfinite(torch.tensor(summ[key])))
            # identical repeated call deterministic
            self.assertAlmostEqual(float(loss), float(loss2), places=6)

        def test_target_ally_weight(self):
            batch = self._batch()
            model = _DummyModel(1.0)
            t0 = train_bc.TrainConfig(target_ally_weight=1.0)
            t1 = train_bc.TrainConfig(target_ally_weight=2.5)
            _, s0 = train_bc.compute_loss_and_stats(model, batch, t0)
            _, s1 = train_bc.compute_loss_and_stats(model, batch, t1)
            # valid target slots: action_kind==1 (move); row1 slot1 is switch
            tgt = model.out["target"]
            move_slot = batch["action_move_slot"].long()
            tgt_side = batch["action_target_side"].long()
            tgt_slot = batch["action_target_slot"].long()
            sw = batch["sample_weight"]
            ce = []
            w1 = []
            w2 = []
            for b in range(2):
                for sl in range(2):
                    if int(batch["action_kind"][b, sl]) != 1:
                        continue
                    ms = int(move_slot[b, sl])
                    lab = int(tgt_side[b, sl] * 2 + tgt_slot[b, sl])
                    ce.append(float(F.cross_entropy(
                        tgt[b, sl, ms].reshape(1, -1),
                        torch.tensor([lab]),
                        label_smoothing=float(t0.label_smoothing))))
                    base_w = float(sw[b])
                    w1.append(base_w)
                    w2.append(base_w * (2.5 if int(tgt_side[b, sl]) == 0 else 1.0))
            exp0 = sum(c * w for c, w in zip(ce, w1)) / sum(w1)
            exp1 = sum(c * w for c, w in zip(ce, w2)) / sum(w2)
            self.assertAlmostEqual(
                s0["target_loss_sum"] / s0["target_n"], exp0, places=5)
            self.assertAlmostEqual(
                s1["target_loss_sum"] / s1["target_n"], exp1, places=5)
            self.assertNotAlmostEqual(exp0, exp1, places=4)

        def test_target_mech_weight(self):
            batch = self._batch()
            ids = batch["ids"]
            # Realistic ally active tokens: token0 slot0, token1 slot1.
            for m in range(6):
                ids[:, m * 17 + 12] = -1
            ids[:, 0 * 17 + 12] = 0
            ids[:, 1 * 17 + 12] = 1
            ids[:, 0 * 17 + 0] = 25
            ids[:, 1 * 17 + 0] = 25
            t = train_bc._mechanism_tensors(ids.device)
            meta = train_bc._load_mechanism_meta()
            water_id = int(torch.nonzero(
                (t["move_type"] == 2) & t["move_dmg"])[0, 0].item())
            status_id = int(torch.nonzero(
                (~t["move_dmg"]) & (t["move_num"][:, 4] > 0.5))[0, 0].item())
            storm_id = int(meta["ability_ids"]["storm drain"])
            wp_id = int(meta["wp_id"])
            # Attacker slot1 move1 = Water; ally target slot0 has Storm Drain.
            ids[:, 1 * 17 + 5 + 1] = water_id
            ids[:, 0 * 17 + 2] = storm_id
            ids[:, 0 * 17 + 15] = 2
            ids[:, 0 * 17 + 16] = 2
            # row0 slot1 attacker (slot1) -> ally slot0 (not self-target).
            batch["action_target_slot"][0, 1] = 0
            model = _DummyModel(1.0)
            t0 = train_bc.TrainConfig(target_mech_weight=1.0)
            t1 = train_bc.TrainConfig(target_mech_weight=2.5)
            _, s0 = train_bc.compute_loss_and_stats(model, batch, t0)
            _, s1 = train_bc.compute_loss_and_stats(model, batch, t1)
            self.assertEqual(int(s1["target_mech_n"]), 1)
            # One positive mechanism ally slot (row0 slot1): weight 2.5.
            tgt = model.out["target"]
            move_slot = batch["action_move_slot"].long()
            tgt_side = batch["action_target_side"].long()
            tgt_slot = batch["action_target_slot"].long()
            sw = batch["sample_weight"]
            ce, w0, w1 = [], [], []
            for b in range(2):
                for sl in range(2):
                    if int(batch["action_kind"][b, sl]) != 1:
                        continue
                    ms = int(move_slot[b, sl])
                    lab = int(tgt_side[b, sl] * 2 + tgt_slot[b, sl])
                    ce.append(float(F.cross_entropy(
                        tgt[b, sl, ms].reshape(1, -1),
                        torch.tensor([lab]),
                        label_smoothing=float(t0.label_smoothing))))
                    base_w = float(sw[b])
                    w0.append(base_w)
                    is_mech = (b == 0 and sl == 1 and
                               int(tgt_side[b, sl]) == 0)
                    w1.append(base_w * (2.5 if is_mech else 1.0))
            exp0 = sum(c * w for c, w in zip(ce, w0)) / sum(w0)
            exp1 = sum(c * w for c, w in zip(ce, w1)) / sum(w1)
            self.assertAlmostEqual(
                s0["target_loss_sum"] / s0["target_n"], exp0, places=5)
            self.assertAlmostEqual(
                s1["target_loss_sum"] / s1["target_n"], exp1, places=5)
            self.assertNotAlmostEqual(exp0, exp1, places=4)
            # Non-trigger ability (0) gives zero mechanism-positive slots.
            ids[:, 0 * 17 + 2] = 0
            _, s2 = train_bc.compute_loss_and_stats(model, batch, t1)
            self.assertEqual(int(s2["target_mech_n"]), 0)
            self.assertAlmostEqual(
                s2["target_loss_sum"] / s2["target_n"], exp0, places=5)
            # Weakness Policy branch: super-effective Water vs Fire/Rock ally.
            ids[:, 0 * 17 + 3] = wp_id
            ids[:, 0 * 17 + 15] = 1
            ids[:, 0 * 17 + 16] = 12
            _, s3 = train_bc.compute_loss_and_stats(model, batch, t1)
            self.assertEqual(int(s3["target_mech_n"]), 1)
            self.assertAlmostEqual(
                s3["target_loss_sum"] / s3["target_n"], exp1, places=5)
            # Status move (Protect/etc.) is not mechanism-damaging supervision.
            ids[:, 1 * 17 + 5 + 1] = status_id
            _, s4 = train_bc.compute_loss_and_stats(model, batch, t1)
            self.assertEqual(int(s4["target_mech_n"]), 0)
            # Missing move id (0) rows must not crash / must stay masked false.
            ids[:, 1 * 17 + 5 + 1] = 0
            _, s5 = train_bc.compute_loss_and_stats(model, batch, t1)
            self.assertEqual(int(s5["target_mech_n"]), 0)

        def test_action_class_weights(self):
            batch = self._batch()
            ids = torch.zeros(2, train_bc.OBS_ID_DIM, dtype=torch.long)
            for b in range(2):
                for m, slot in ((0, 0), (1, 1)):
                    ids[b, m * 17 + 12] = slot
                    ids[b, m * 17 + 0] = 25
            # row0 slot0 move_slot0=Protect(182), slot1 move_slot1=Tailwind(382)
            # row1 slot0 move_slot2=Rock Slide(157), slot1 is switch
            ids[:, 0 * 17 + 5 + 0] = 182
            ids[:, 0 * 17 + 5 + 2] = 157
            ids[:, 1 * 17 + 5 + 1] = 382
            batch["ids"] = ids
            model = _DummyModel(1.0)
            eps = 0.02
            sw = batch["sample_weight"]
            slot_w = [[1.5, 1.25], [1.0, 1.2]]
            num = 0.0
            den = 0.0
            for b in range(2):
                for ss in range(2):
                    kind = int(batch["action_kind"][b, ss])
                    if kind == 1:
                        lab = int(batch["action_move_slot"][b, ss])
                    else:
                        lab = train_bc.NUM_MOVE_SLOTS + int(
                            batch["action_switch_idx"][b, ss])
                    logp = torch.log_softmax(
                        model.out["action"][b, ss].float(), dim=-1)
                    per = ((1.0 - eps) * float(-logp[lab])
                           + eps * float(-logp.sum() / 10.0))
                    w = float(sw[b]) * slot_w[b][ss]
                    num += per * w
                    den += w
            exp = num / den
            t0 = train_bc.TrainConfig()
            _, s0 = train_bc.compute_loss_and_stats(model, batch, t0)
            base_num = 0.0
            base_den = 0.0
            for b in range(2):
                for ss in range(2):
                    kind = int(batch["action_kind"][b, ss])
                    lab = (int(batch["action_move_slot"][b, ss])
                           if kind == 1 else
                           train_bc.NUM_MOVE_SLOTS + int(
                               batch["action_switch_idx"][b, ss]))
                    logp = torch.log_softmax(
                        model.out["action"][b, ss].float(), dim=-1)
                    per = ((1.0 - eps) * float(-logp[lab])
                           + eps * float(-logp.sum() / 10.0))
                    w = float(sw[b])
                    base_num += per * w
                    base_den += w
            self.assertAlmostEqual(
                s0["action_loss_sum"] / float(s0["action_n"]),
                base_num / base_den, places=5)
            t1 = train_bc.TrainConfig(
                protect_weight=1.5, status_weight=1.25, switch_weight=1.2)
            loss1, s1 = train_bc.compute_loss_and_stats(model, batch, t1)
            self.assertTrue(torch.isfinite(loss1))
            self.assertEqual(int(s1["action_n"]), 4)
            self.assertAlmostEqual(
                s1["action_loss_sum"] / float(s1["action_n"]),
                exp, places=5)
            self.assertNotAlmostEqual(exp, base_num / base_den, places=4)
            for key in ("gate_loss_sum", "move_aux_loss_sum",
                        "switch_aux_loss_sum", "target_loss_sum",
                        "mega_sum", "tera_sum", "value_sum"):
                self.assertAlmostEqual(
                    float(s0[key]), float(s1[key]), places=5)

        def test_gate_pos_weight(self):
            batch = self._batch()
            model = _DummyModel(1.0)
            t0 = train_bc.TrainConfig(gate_pos_weight=1.0)
            t1 = train_bc.TrainConfig(gate_pos_weight=2.5)
            loss0, s0 = train_bc.compute_loss_and_stats(model, batch, t0)
            loss1, s1 = train_bc.compute_loss_and_stats(model, batch, t1)
            gate = model.out["gate"]
            y = torch.tensor([[0.0, 0.0], [0.0, 1.0]])
            bce = F.binary_cross_entropy_with_logits(
                gate, y, reduction="none")
            sw = batch["sample_weight"].view(2, 1)
            g_w = torch.ones_like(bce) * sw
            exp0 = float((bce * g_w).sum() / g_w.sum())
            bce1 = bce * torch.tensor([[1.0, 1.0], [1.0, 2.5]])
            exp1 = float((bce1 * g_w).sum() / g_w.sum())
            self.assertAlmostEqual(
                s0["gate_loss_sum"] / s0["gate_loss_n"], exp0, places=5)
            self.assertAlmostEqual(
                s1["gate_loss_sum"] / s1["gate_loss_n"], exp1, places=5)
            self.assertGreater(exp1, exp0)
            self.assertAlmostEqual(
                float(loss1) - float(loss0),
                float(t0.gate_weight) * (exp1 - exp0), places=4)
            for key in ("action_loss_sum", "target_loss_sum",
                        "move_aux_loss_sum", "switch_aux_loss_sum",
                        "value_sum"):
                self.assertAlmostEqual(
                    float(s0[key]), float(s1[key]), places=5)

        def test_switch_margin_loss(self):
            batch = self._batch()
            model = _DummyModel(1.0)
            t0 = train_bc.TrainConfig()
            t1 = train_bc.TrainConfig(
                switch_margin_weight=0.5,
                switch_margin_pos_weight=1.5)
            loss0, s0 = train_bc.compute_loss_and_stats(model, batch, t0)
            loss1, s1 = train_bc.compute_loss_and_stats(model, batch, t1)
            raw = model.out["action"].float()
            sw_max = raw[..., 4:].max(-1).values
            mv_max = raw[..., :4].max(-1).values
            gap = sw_max - mv_max
            is_sw = batch["action_kind"].long() == 2
            el = F.softplus(torch.where(is_sw, -gap, gap))
            el = el * torch.where(
                is_sw, torch.full_like(el, 1.5), torch.ones_like(el))
            sw = batch["sample_weight"].view(2, 1)
            exp = float((el * sw).sum() / sw.expand(2, 2).sum())
            self.assertAlmostEqual(
                s1["switch_margin_loss_sum"] / s1["switch_margin_loss_n"],
                exp, places=5)
            self.assertAlmostEqual(
                float(loss1) - float(loss0), 0.5 * exp, places=4)
            for key in ("action_loss_sum", "target_loss_sum",
                        "gate_loss_sum", "move_aux_loss_sum",
                        "switch_aux_loss_sum", "value_sum"):
                self.assertAlmostEqual(
                    float(s0[key]), float(s1[key]), places=5)
            # 無合法 switch 的槽位必須排除且不得產生 NaN。
            batch["legal_switch_mask"][0, 0] = 0
            loss0b, _ = train_bc.compute_loss_and_stats(model, batch, t0)
            loss1b, s1b = train_bc.compute_loss_and_stats(model, batch, t1)
            self.assertTrue(torch.isfinite(loss1b))
            fam = torch.tensor([[False, True], [True, True]])
            wt = sw.expand(2, 2) * fam.float()
            exp2 = float((el * sw * fam.float()).sum() / wt.sum())
            self.assertAlmostEqual(
                s1b["switch_margin_loss_sum"]
                / s1b["switch_margin_loss_n"], exp2, places=5)
            self.assertAlmostEqual(
                float(loss1b) - float(loss0b), 0.5 * exp2, places=4)

        def test_target_candidate_mega_features(self):
            mcfg = train_bc.ModelConfig(
                d_model=32, n_layers=1, n_heads=2, ff_dim=64, dropout=0.0,
                mode_embed=True, pointer_head=True, move_features=True,
                move_target_head=True, target_cand_features=True)
            model = train_bc.EntityTransformerPolicy(mcfg)
            meta = train_bc._load_mechanism_meta()
            scept = int(meta["item_ids"]["sceptilite"])
            ids = torch.zeros(1, train_bc.OBS_ID_DIM, dtype=torch.long)
            floats = torch.zeros(1, train_bc.OBS_FLOAT_DIM,
                                 dtype=torch.float32)
            # Ally slot0: base Sceptile + Sceptilite (mega -> Lightning Rod).
            ids[0, 0 * 17 + 0] = 254
            ids[0, 0 * 17 + 12] = 0
            ids[0, 0 * 17 + 2] = 65       # Overgrow (non-trigger)
            ids[0, 0 * 17 + 3] = scept
            ids[0, 0 * 17 + 15] = 4       # Grass
            ids[0, 0 * 17 + 16] = 4
            floats[0, 0 * 28 + 0] = 1.0
            floats[0, 0 * 28 + 1] = 100.0
            # Ally slot1 alive filler.
            ids[0, 1 * 17 + 0] = 25
            ids[0, 1 * 17 + 12] = 1
            floats[0, 1 * 28 + 0] = 1.0
            floats[0, 1 * 28 + 1] = 100.0
            # First damaging Electric move id in table.
            elec = int(torch.nonzero(
                (model.move_type_buf == 3)
                & (model.move_num_buf[:, 0] > 0)
                & (model.move_num_buf[:, 4] < 0.5))[0, 0].item())
            cm = torch.zeros(1, 2, 4, dtype=torch.long)
            cm[:, :, 0] = elec
            feats = model._target_candidate_features(ids, floats, cm)
            self.assertEqual(tuple(feats.shape),
                             (1, 2, 4, 4,
                              train_bc.TARGET_CAND_FEAT_DIM))
            self.assertEqual(float(feats[0, 0, 0, 0, 13]), 1.0)
            self.assertGreater(float(feats[0, 0, 0, 0, 17]), 0.0)
            # Ally side already mega-used (global ids offset 204+8): no mega.
            ids[0, train_bc.NUM_MONS * train_bc.OBS_MON_IDS + 8] = 2
            feats2 = model._target_candidate_features(ids, floats, cm)
            self.assertEqual(float(feats2[0, 0, 0, 0, 13]), 0.0)
            self.assertEqual(float(feats2[0, 0, 0, 0, 17]), 0.0)
            out = model(ids, floats, is_ots=torch.zeros(1, dtype=torch.long),
                        move_damage=torch.zeros(1, 2, 4, 2, 5))
            self.assertEqual(tuple(out["target"].shape), (1, 2, 4, 4))
            # Single-type Mega regression: Aggron (Steel/Rock) + Aggronite ->
            # Mega Aggron (pure Steel) vs Fighting must be 2x (log2=1), not 4x.
            agg_item = int(meta["item_ids"]["aggronite"])
            ids3 = torch.zeros(1, train_bc.OBS_ID_DIM, dtype=torch.long)
            floats3 = torch.zeros(1, train_bc.OBS_FLOAT_DIM,
                                  dtype=torch.float32)
            ids3[0, 0 * 17 + 0] = 306
            ids3[0, 0 * 17 + 12] = 0
            ids3[0, 0 * 17 + 2] = 5
            ids3[0, 0 * 17 + 3] = agg_item
            ids3[0, 0 * 17 + 15] = 16   # Steel
            ids3[0, 0 * 17 + 16] = 12   # Rock
            floats3[0, 0 * 28 + 0] = 1.0
            floats3[0, 0 * 28 + 1] = 100.0
            fight = int(torch.nonzero(
                (model.move_type_buf == 6)
                & (model.move_num_buf[:, 0] > 0)
                & (model.move_num_buf[:, 4] < 0.5))[0, 0].item())
            cf = torch.zeros(1, 2, 4, dtype=torch.long)
            cf[:, :, 0] = fight
            f3 = model._target_candidate_features(ids3, floats3, cf)
            self.assertEqual(float(f3[0, 0, 0, 0, 13]), 1.0)
            self.assertAlmostEqual(float(f3[0, 0, 0, 0, 14]), 1.0, places=4)
            # Mega-visible ability must also count as mechanism-positive ally
            # mask (base Sceptile Overgrow + Sceptilite Electric -> Mega
            # Sceptile Lightning Rod); disabled once side mega-used bit is set.
            elec_id = int(torch.nonzero(
                (model.move_type_buf == 3)
                & (model.move_num_buf[:, 0] > 0)
                & (model.move_num_buf[:, 4] < 0.5))[0, 0].item())
            ids4 = torch.zeros(1, train_bc.OBS_ID_DIM, dtype=torch.long)
            floats4 = torch.zeros(1, train_bc.OBS_FLOAT_DIM,
                                  dtype=torch.float32)
            ids4[0, 0 * 17 + 0] = 254     # Sceptile
            ids4[0, 0 * 17 + 12] = 0      # active slot0
            ids4[0, 0 * 17 + 2] = 65      # Overgrow (non-trigger)
            ids4[0, 0 * 17 + 3] = scept   # Sceptilite
            ids4[0, 0 * 17 + 15] = 4      # Grass
            ids4[0, 0 * 17 + 16] = 4
            ids4[0, 0 * 17 + 5 + 0] = elec_id
            floats4[0, 0 * 28 + 0] = 1.0
            floats4[0, 0 * 28 + 1] = 100.0
            tv = torch.tensor([[True, False]])
            tsd = torch.tensor([[0, 1]])
            tsl = torch.tensor([[0, 0]])
            ismv = torch.tensor([[True, False]])
            msl = torch.tensor([[0, 0]])
            m_batch = {"ids": ids4, "floats": floats4}
            m0 = train_bc._mechanism_ally_target_mask(
                m_batch, tv, tsd, tsl, ismv, msl)
            self.assertTrue(bool(m0[0, 0]))
            ids4[0, train_bc.NUM_MONS * train_bc.OBS_MON_IDS + 8] = 2
            m1 = train_bc._mechanism_ally_target_mask(
                m_batch, tv, tsd, tsl, ismv, msl)
            self.assertFalse(bool(m1[0, 0]))

        def test_switch_threat_features(self):
            mcfg = train_bc.ModelConfig(
                d_model=32, n_layers=1, n_heads=2, ff_dim=64, dropout=0.0,
                mode_embed=True, pointer_head=True, move_features=True,
                switch_features=True, switch_threat_features=True)
            model = train_bc.EntityTransformerPolicy(mcfg)
            ids = torch.zeros(1, train_bc.OBS_ID_DIM, dtype=torch.long)
            floats = torch.zeros(1, train_bc.OBS_FLOAT_DIM,
                                 dtype=torch.float32)
            elec = int(torch.nonzero(
                (model.move_type_buf == 3)
                & (model.move_num_buf[:, 0] > 0)
                & (model.move_num_buf[:, 4] < 0.5))[0, 0].item())
            # Team member 0: active alive filler.
            ids[0, 0 * 17 + 0] = 25
            ids[0, 0 * 17 + 12] = 0
            floats[0, 0 * 28 + 0] = 1.0
            floats[0, 0 * 28 + 1] = 100.0
            # Team member 1: bench Water, very low HP -> Electric hit lethal.
            ids[0, 1 * 17 + 0] = 25
            ids[0, 1 * 17 + 12] = -1
            ids[0, 1 * 17 + 15] = 2
            ids[0, 1 * 17 + 16] = 19
            floats[0, 1 * 28 + 0] = 0.05
            floats[0, 1 * 28 + 1] = 100.0
            floats[0, 1 * 28 + 4] = 50.0
            floats[0, 1 * 28 + 6] = 50.0
            # Team member 2: bench Ground, full HP -> immune, safe.
            ids[0, 2 * 17 + 0] = 25
            ids[0, 2 * 17 + 12] = -1
            ids[0, 2 * 17 + 15] = 8
            ids[0, 2 * 17 + 16] = 19
            floats[0, 2 * 28 + 0] = 1.0
            floats[0, 2 * 28 + 1] = 100.0
            floats[0, 2 * 28 + 4] = 50.0
            floats[0, 2 * 28 + 6] = 50.0
            # Active foe slot0 (team index 6), Electric attacker with move.
            fb = train_bc.TEAM_SIZE * train_bc.OBS_MON_FLOATS
            ib = train_bc.TEAM_SIZE * train_bc.OBS_MON_IDS
            ids[0, ib + 0 * 17 + 0] = 134
            ids[0, ib + 0 * 17 + 12] = 0
            ids[0, ib + 0 * 17 + 15] = 3
            ids[0, ib + 0 * 17 + 16] = 19
            ids[0, ib + 0 * 17 + 5] = elec
            floats[0, fb + 0 * 28 + 0] = 1.0
            floats[0, fb + 0 * 28 + 1] = 100.0
            floats[0, fb + 0 * 28 + 3] = 200.0
            floats[0, fb + 0 * 28 + 5] = 200.0
            mon_ids = ids[:, :train_bc.NUM_MONS
                          * train_bc.OBS_MON_IDS].reshape(
                1, train_bc.NUM_MONS, train_bc.OBS_MON_IDS)
            raw_f = floats.view(1, train_bc.NUM_MONS,
                                train_bc.OBS_MON_FLOATS)
            feats = model._switch_threat_features(mon_ids, raw_f)
            self.assertEqual(
                tuple(feats.shape),
                (1, 6, train_bc.SWITCH_THREAT_FEAT_DIM))
            self.assertGreater(float(feats[0, 1, 0]), 0.9)   # Water fragile
            self.assertEqual(float(feats[0, 1, 2]), 1.0)     # lethal in
            self.assertEqual(float(feats[0, 1, 9]), 0.0)     # not safe
            self.assertEqual(float(feats[0, 2, 0]), 0.0)     # Ground immune
            self.assertEqual(float(feats[0, 2, 2]), 0.0)
            self.assertEqual(float(feats[0, 2, 9]), 1.0)     # safe
            # Active member 0 is present (Normal filler) and also takes the
            # Electric hit from the active foe.
            self.assertGreater(float(feats[0, 0, 0]), 0.9)
            self.assertEqual(float(feats[0, 0, 2]), 1.0)
            self.assertEqual(int(torch.count_nonzero(
                model.switch_threat_head[2].weight)), 0)
            self.assertEqual(int(torch.count_nonzero(
                model.switch_threat_head[2].bias)), 0)
            out = model(ids, floats,
                        is_ots=torch.zeros(1, dtype=torch.long),
                        move_damage=torch.zeros(1, 2, 4, 2, 5))
            self.assertEqual(tuple(out["action"].shape), (1, 2, 10))
            self.assertTrue(torch.isfinite(out["action"]).all())
            # Gate context features + zero-init gate_threat_head.
            mcfg2 = train_bc.ModelConfig(
                d_model=32, n_layers=1, n_heads=2, ff_dim=64, dropout=0.0,
                mode_embed=True, pointer_head=True, move_features=True,
                switch_features=True, factorized_head=True,
                gate_threat_features=True)
            model2 = train_bc.EntityTransformerPolicy(mcfg2)
            stf = model2._switch_threat_features(mon_ids, raw_f)
            gf = model2._gate_threat_features(mon_ids, raw_f, stf)
            self.assertEqual(
                tuple(gf.shape),
                (1, 2, train_bc.GATE_THREAT_FEAT_DIM))
            self.assertTrue(torch.isfinite(gf).all())
            self.assertEqual(float(gf[0, 0, 2]), 1.0)   # active lethal in
            self.assertEqual(float(gf[0, 0, 6]), 1.0)   # active hp ratio
            self.assertEqual(float(gf[0, 0, 7]), 0.0)   # bench safest in
            self.assertEqual(float(gf[0, 0, 8]), 0.0)   # bench best diff
            self.assertEqual(int(torch.count_nonzero(
                model2.gate_threat_head[2].weight)), 0)
            self.assertEqual(int(torch.count_nonzero(
                model2.gate_threat_head[2].bias)), 0)
            out2 = model2(ids, floats,
                          is_ots=torch.zeros(1, dtype=torch.long),
                          move_damage=torch.zeros(1, 2, 4, 2, 5))
            self.assertEqual(tuple(out2["action"].shape), (1, 2, 10))
            self.assertEqual(tuple(out2["gate"].shape), (1, 2))
            self.assertTrue(torch.isfinite(out2["action"]).all())
            self.assertTrue(torch.isfinite(out2["gate"]).all())

        def test_action_dmg_features(self):
            mcfg = train_bc.ModelConfig(
                d_model=32, n_layers=1, n_heads=2, ff_dim=64, dropout=0.0,
                mode_embed=True, pointer_head=True, move_features=True,
                action_dmg_features=True)
            model = train_bc.EntityTransformerPolicy(mcfg)
            ids = torch.zeros(1, train_bc.OBS_ID_DIM, dtype=torch.long)
            floats = torch.zeros(1, train_bc.OBS_FLOAT_DIM,
                                 dtype=torch.float32)
            # Ally active slot0: Electric attacker.
            ids[0, 0 * 17 + 0] = 25
            ids[0, 0 * 17 + 12] = 0
            ids[0, 0 * 17 + 15] = 3
            ids[0, 0 * 17 + 16] = 19
            floats[0, 0 * 28 + 0] = 1.0
            floats[0, 0 * 28 + 1] = 200.0
            floats[0, 0 * 28 + 3] = 200.0
            floats[0, 0 * 28 + 5] = 200.0
            # Foe active slot0 at team index 6: Ground -> immune to Electric.
            ib = train_bc.TEAM_SIZE * train_bc.OBS_MON_IDS
            fb = train_bc.TEAM_SIZE * train_bc.OBS_MON_FLOATS
            ids[0, ib + 0 * 17 + 0] = 134
            ids[0, ib + 0 * 17 + 12] = 0
            ids[0, ib + 0 * 17 + 15] = 8
            ids[0, ib + 0 * 17 + 16] = 19
            floats[0, fb + 0 * 28 + 0] = 0.05
            floats[0, fb + 0 * 28 + 1] = 100.0
            floats[0, fb + 0 * 28 + 4] = 50.0
            floats[0, fb + 0 * 28 + 6] = 50.0
            elec = int(torch.nonzero(
                (model.move_type_buf == 3)
                & (model.move_num_buf[:, 0] > 0)
                & (model.move_num_buf[:, 4] < 0.5))[0, 0].item())
            cm = torch.zeros(1, 2, 4, dtype=torch.long)
            cm[:, :, 0] = elec
            mon_ids = ids[:, :train_bc.NUM_MONS * train_bc.OBS_MON_IDS].reshape(
                1, train_bc.NUM_MONS, train_bc.OBS_MON_IDS)
            raw_f = floats.view(1, train_bc.NUM_MONS,
                                train_bc.OBS_MON_FLOATS)
            f_imm = model._action_dmg_features(mon_ids, raw_f, cm)
            self.assertEqual(
                tuple(f_imm.shape),
                (1, 2, 4, train_bc.ACTION_DMG_FEAT_DIM))
            self.assertEqual(float(f_imm[0, 0, 0, 0]), 0.0)  # ds f0
            self.assertEqual(float(f_imm[0, 0, 0, 2]), 0.0)  # lethal f0
            self.assertEqual(float(f_imm[0, 0, 0, 4]), 1.0)  # immune f0
            self.assertEqual(float(f_imm[0, 0, 0, 9]), 1.0)  # is_dmg
            # Water defender -> super-effective lethal ds.
            ids[0, ib + 0 * 17 + 15] = 2
            f_sup = model._action_dmg_features(mon_ids, raw_f, cm)
            self.assertGreater(float(f_sup[0, 0, 0, 0]), 0.95)
            self.assertEqual(float(f_sup[0, 0, 0, 2]), 1.0)
            self.assertEqual(float(f_sup[0, 0, 0, 4]), 0.0)
            # Missing foe slot1 stays zero.
            self.assertEqual(float(f_sup[0, 0, 0, 1]), 0.0)
            self.assertEqual(float(f_sup[0, 0, 0, 5]), 0.0)
            self.assertEqual(int(torch.count_nonzero(
                model.action_dmg_head[2].weight)), 0)
            self.assertEqual(int(torch.count_nonzero(
                model.action_dmg_head[2].bias)), 0)
            out = model(ids, floats,
                        is_ots=torch.zeros(1, dtype=torch.long),
                        move_damage=torch.zeros(1, 2, 4, 2, 5))
            self.assertEqual(tuple(out["action"].shape), (1, 2, 10))
            self.assertTrue(torch.isfinite(out["action"]).all())

    _ = WeightingTest

if __name__ == "__main__":
    unittest.main(verbosity=2)
