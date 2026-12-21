#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""train_mega_head.py — 只重訓 mega 輸出列的校準（Kaggle/Colab GPU only）。

背景：v32（PPO r2）的 action/target 較強，但 PPO 獎勵與 KL 未含 mega 頭，
shared encoder 漂移後 mega head 校準變差（threshold 0 recall 11% vs v31 21%）。
本腳本凍結 v32 全部權重，只訓練 `slot_head` 最後一層的 mega logit 列
（index NUM_ACTION_CLASSES+NUM_TARGETS），以人類 BC 資料的
`action_mega` 標籤（僅 legal Mega 且出招的槽）做 BCE；其餘 action/target/
tera 輸出列在每步後還原，確保不改變既有 action 強度。

規範：雲端 GPU 執行；每 epoch 存 latest.pt、最佳存 best.pt，支援 --resume。
用法（Kaggle kernel）：
  python train_mega_head.py --ckpt ref_v32.pt --data bc_v1_mixed_aux.npz \
      --out-dir /kaggle/working/out_megahead
"""
from __future__ import annotations

import argparse
import copy
import json
import os
import sys

import numpy as np


def main(argv=None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--ckpt", required=True)
    ap.add_argument("--data", required=True)
    ap.add_argument("--out-dir", required=True)
    ap.add_argument("--epochs", type=int, default=25)
    ap.add_argument("--lr", type=float, default=1e-3)
    ap.add_argument("--batch", type=int, default=256)
    ap.add_argument("--val-frac", type=float, default=0.1)
    ap.add_argument("--seed", type=int, default=42)
    ap.add_argument("--save-every", type=int, default=5)
    ap.add_argument("--resume", default=None)
    ap.add_argument("--device", default="cuda")
    args = ap.parse_args(argv)
    try:
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    except AttributeError:
        pass

    import torch
    import torch.nn.functional as F
    HERE = os.path.dirname(os.path.abspath(__file__))
    if HERE not in sys.path:
        sys.path.insert(0, HERE)
    import train_bc  # noqa: E402

    torch.manual_seed(args.seed)
    np.random.seed(args.seed)
    device = torch.device(args.device if (args.device == "cuda"
                                          and torch.cuda.is_available())
                          else "cpu")
    ck = torch.load(args.ckpt, map_location="cpu", weights_only=False)
    mcfg = train_bc.ModelConfig(**ck["model_config"])
    model = train_bc.EntityTransformerPolicy(mcfg).to(device)
    model.load_state_dict(ck["model"])
    model.eval()
    for p in model.parameters():
        p.requires_grad_(False)

    # 找 slot_head 最後一層 Linear（輸出 dim = 10+4+mega+tera）
    last_lin = None
    for m in model.modules():
        if isinstance(m, torch.nn.Linear):
            last_lin = m  # 依註冊順序最後一個未必是 slot_head[2]
    # 明確取 slot_head 內最後 Linear
    lin = None
    for m in model.slot_head.modules():
        if isinstance(m, torch.nn.Linear):
            lin = m
    if lin is None:
        raise RuntimeError("找不到 slot_head 的 Linear")
    out_dim = lin.out_features
    mega_idx = train_bc.NUM_ACTION_CLASSES + train_bc.NUM_TARGETS
    if out_dim <= mega_idx:
        raise RuntimeError(f"slot_head out_dim={out_dim} 不含 mega idx {mega_idx}")
    W0 = lin.weight.detach().clone()
    b0 = lin.bias.detach().clone()
    lin.weight.requires_grad_(True)
    lin.bias.requires_grad_(True)
    opt = torch.optim.AdamW([lin.weight, lin.bias], lr=args.lr,
                            weight_decay=0.0)
    start_epoch = 0
    best_val = 1e9
    if args.resume:
        rck = torch.load(args.resume, map_location="cpu",
                         weights_only=False)
        model.load_state_dict(rck["model"])
        lin = None
        for m in model.slot_head.modules():
            if isinstance(m, torch.nn.Linear):
                lin = m
        lin.weight.requires_grad_(True)
        lin.bias.requires_grad_(True)
        W0 = rck["mega_recal"]["W0"].to(device)
        b0 = rck["mega_recal"]["b0"].to(device)
        opt = torch.optim.AdamW([lin.weight, lin.bias], lr=args.lr,
                                weight_decay=0.0)
        if "optimizer" in rck:
            try:
                opt.load_state_dict(rck["optimizer"])
            except Exception:  # noqa: BLE001
                pass
        start_epoch = int(rck.get("mega_recal", {}).get("epoch", 0))
        best_val = float(rck.get("mega_recal", {}).get("best_val", 1e9))
        print(f"[megahead] resumed epoch={start_epoch}", flush=True)

    # ---- 載入資料與 split（以 replay_idx 分組避免洩漏）----
    z = np.load(args.data)
    N = len(z["ids"])
    replay_idx = z["replay_idx"]
    uniq = np.unique(replay_idx)
    rng = np.random.RandomState(args.seed)
    perm = rng.permutation(len(uniq))
    n_val = max(1, int(round(len(uniq) * args.val_frac)))
    val_ids = set(int(x) for x in uniq[perm[:n_val]])
    is_val = np.array([int(r) in val_ids for r in replay_idx], dtype=bool)
    tr_idx = np.where(~is_val)[0]
    va_idx = np.where(is_val)[0]
    print(f"[megahead] N={N} train={len(tr_idx)} val={len(va_idx)} "
          f"replays={len(uniq)} device={device}", flush=True)

    ids_all = z["ids"].astype(np.int64)
    fl_all = z["floats"].astype(np.float32)
    md_all = z["move_damage"].astype(np.float32)
    iso_all = z["is_ots"].astype(np.int64)
    lm_all = z["legal_mega_mask"].astype(np.int64)
    am_all = z["action_mega"].astype(np.float32)
    ak_all = z["action_kind"].astype(np.int64)
    # 每樣本/槽有效 mask：合法 Mega bit 且該槽動作是 MOVE
    slot_idx = np.arange(2)[None, :]
    mlegal = ((lm_all[:, None] >> slot_idx) & 1).astype(np.float32) * \
        (ak_all == 1).astype(np.float32)
    print("[megahead] valid pairs train=", int(mlegal[tr_idx].sum()),
          "val=", int(mlegal[va_idx].sum()), flush=True)

    def run_batch(idx, train=True):
        ids = torch.from_numpy(ids_all[idx]).to(device)
        fl = torch.from_numpy(fl_all[idx]).to(device)
        md = torch.from_numpy(md_all[idx]).to(device)
        iso = torch.from_numpy(iso_all[idx]).to(device)
        out = model(ids, fl, is_ots=iso, move_damage=md)
        logits = out["mega"].float()                  # [B,2]
        y = torch.from_numpy(am_all[idx]).to(device)
        w = torch.from_numpy(mlegal[idx]).to(device)
        bce = F.binary_cross_entropy_with_logits(
            logits, y, reduction="none")
        loss = (bce * w).sum() / w.sum().clamp(min=1.0)
        return loss, logits.detach(), y, w

    def restore_rows():
        with torch.no_grad():
            # 只還原非 mega 列；mega 列（mega_idx）保留 optimizer 更新
            lin.weight[:mega_idx] = W0[:mega_idx]
            lin.weight[mega_idx + 1:] = W0[mega_idx + 1:]
            lin.bias[:mega_idx] = b0[:mega_idx]
            lin.bias[mega_idx + 1:] = b0[mega_idx + 1:]

    def eval_val():
        model.eval()
        tot_loss = 0.0
        n_b = 0
        logits_l, y_l, w_l = [], [], []
        with torch.no_grad():
            for s in range(0, len(va_idx), args.batch):
                idx = va_idx[s:s + args.batch]
                loss, logits, y, w = run_batch(idx, train=False)
                tot_loss += float(loss)
                n_b += 1
                logits_l.append(logits.cpu().numpy())
                y_l.append(y.cpu().numpy())
                w_l.append(w.cpu().numpy())
        logits = np.concatenate(logits_l, 0)
        y = np.concatenate(y_l, 0)
        w = np.concatenate(w_l, 0).astype(bool)
        lp = logits[w]
        yv = y[w].astype(int)
        res = {"val_loss": tot_loss / max(1, n_b), "n": int(w.sum())}
        for thr in (-3.0, -2.5, -2.0, -1.5, -1.0, 0.0):
            pred = (lp > thr).astype(int)
            tp = int(((pred == 1) & (yv == 1)).sum())
            fp = int(((pred == 1) & (yv == 0)).sum())
            fn = int(((pred == 0) & (yv == 1)).sum())
            tn = int(((pred == 0) & (yv == 0)).sum())
            res[f"acc@{thr}"] = round((tp + tn) / max(1, len(yv)), 4)
            res[f"rec@{thr}"] = round(tp / max(1, tp + fn), 4)
            res[f"prec@{thr}"] = round(tp / max(1, tp + fp), 4)
        return res

    os.makedirs(args.out_dir, exist_ok=True)
    for ep in range(start_epoch, args.epochs):
        model.eval()  # dropout off（凍結推論特徵）
        perm_tr = np.random.RandomState(args.seed + ep).permutation(tr_idx)
        model.train()
        # 需要 dropout? 凍結 backbone 用 eval 保持與匯出推論一致
        model.eval()
        run_loss = 0.0
        nb = 0
        for s in range(0, len(perm_tr), args.batch):
            idx = perm_tr[s:s + args.batch]
            loss, _, _, _ = run_batch(idx, train=True)
            opt.zero_grad(set_to_none=True)
            loss.backward()
            opt.step()
            restore_rows()
            run_loss += float(loss.detach())
            nb += 1
        val = eval_val()
        log = {"epoch": ep + 1, "train_loss": run_loss / max(1, nb), **val}
        print("[megahead]", json.dumps(log, ensure_ascii=False), flush=True)
        ck_out = {
            "format": ck.get("format", "bc_ckpt_v1"),
            "obs_schema_version": ck.get("obs_schema_version",
                                         train_bc.OBS_SCHEMA_VERSION),
            "torch_version": torch.__version__,
            "model_config": ck["model_config"],
            "train_config": ck.get("train_config", {}),
            "model": {k: v.detach().cpu()
                      for k, v in model.state_dict().items()},
            "optimizer": opt.state_dict(),
            "mega_recal": {
                "epoch": ep + 1, "best_val": min(best_val,
                                                 val["val_loss"]),
                "W0": W0.cpu(), "b0": b0.cpu(),
                "metrics": log,
            },
        }
        torch.save(ck_out, os.path.join(args.out_dir, "latest.pt"))
        if (args.save_every > 0
                and ((ep + 1) % args.save_every == 0
                     or ep + 1 == args.epochs)):
            torch.save(ck_out,
                       os.path.join(args.out_dir, f"epoch_{ep + 1:03d}.pt"))
        if val["val_loss"] < best_val:
            best_val = val["val_loss"]
            torch.save(ck_out, os.path.join(args.out_dir, "best.pt"))
    print("[megahead] done", flush=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
