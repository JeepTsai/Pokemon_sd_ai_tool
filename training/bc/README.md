# training/bc/ — Phase 2 行為克隆（Behavior Cloning）

⚠ **嚴禁在本機執行訓練**（AGENTS.md 鐵則 #2）：本機無獨顯，torch 只存在於
`training/requirements-cloud.txt`，於 Kaggle / Colab / Vast.ai 安裝後執行。
任何送上雲端的訓練任務送出前必過 `code-reviewer` subagent 審查（鐵則 #6）。

## 資料集（`data/datasets/bc_v1.npz`）

由 `data/scripts/build_bc_dataset.py` 自 OTS/CTS replay 產生（`bc_npz_v1`，
obs schema 1）。每個樣本 = 一回合中單一視角的決策點：

| 欄位 | dtype / shape | 說明 |
|---|---|---|
| `ids` / `floats` | int32[N,234] / float32[N,336] | C 層 `sim.encode`（encode.h 唯一真相源） |
| `perspective` | uint8[N] | 視角（0/1；觀測與動作標籤皆已相對化） |
| `turn` | uint16[N] | 回合 |
| `action_kind` | uint8[N,2] | 0=NONE 1=MOVE 2=SWITCH（`JointAction.kind`） |
| `action_move_slot` | uint8[N,2] | 0..3；非 MOVE=255 |
| `action_switch_idx` | uint8[N,2] | team idx 0..5；非 SWITCH=255 |
| `action_target_side/slot` | uint8[N,2] | 視角相對（0=己方 1=對手）、slot 0/1；非顯式目標招=255 |
| `action_mega` / `action_tera` | uint8[N,2] | 0/1 |
| `legal_move_mask` / `legal_switch_mask` | uint8[N,2] | `sim.legal_actions` 遮罩（bits 0..3 / 0..5） |
| `legal_mega_mask` / `legal_tera_mask` | uint8[N] | 側層級合法旗標 |
| `win` | int8[N] | 1 勝 / 0 負 / -1 未知（視角相對，取 log winner） |
| `is_ots` | uint8[N] | 1=OTS 0=CTS（C 層 encode 遮罩模式；僅分模式指標，不輸入網路；舊資料集缺省由 meta.is_ots 推斷） |
| `replay_idx` | int32[N] | 指到 `replay_ids` |
| `replay_ids` / `replay_turns` | str[R] / int32[R] | 來源 replay 與重播回合數 |
| `meta_json` | json | format、obs_schema_version=1、近似標記 `approximations` 等 |

近似軌跡（不可當精確還原）：OTS EV 全 0、CTS 性格中性／未揭示欄位 0／
己方視角以全場 reveal 近似、PRNG seed=crc32(replay_id)、resync
以 log HP% 對齊 active、pivot 換人近似、模擬器未支援機制。`meta_json`
必含 `approximations` 供下游標註。

混合模式：`build_bc_dataset.py --obs-mode auto` 依 replay 有無 showteam
決定 `is_ots`（目前 Reg M-D 以 CTS 為主）；`both` 對 OTS 場次額外產生
CTS 遮罩視角（增廣，預設關閉）。訓練端驗證除整體外另輸出 `ots_*` /
`cts_*` 指標（`metrics.jsonl` 與 log 皆含），用來確認網路在兩種觀測模式
都能決策。

## 模型（Entity-Transformer）

- 12 個寶可夢 Entity Token（ally 6 + foe 6）：全圖鑑 ID 逐欄位 embedding
  ＋28 維數值特徵（固定縮放）投影。
- 1 個 Global Token（30 個側/場地/turn/bo3 ids embedding）。
- 2 個 Slot Query Token → 每槽輸出因子化策略：
  `action logits[10]`（move 0..3 / switch team 0..5，以合法遮罩屏蔽非法
  項）、`target logits[4]`（視角相對 ally0/ally1/foe0/foe1）、
  `mega logit`、`tera logit`。
- Global Token 輸出 value logit（win BCE）。
- 損失：action CE（label smoothing 0.02）＋0.5×target CE＋0.2×mega BCE
  ＋0.2×tera BCE＋0.5×value BCE。log 中未出現動作的槽（action_kind=0，
  例如出手前已倒地）不計 action 損失——這不是真實的 no-op 標籤。
- 訓練/驗證以 `replay_idx` 分組切分（`--val-frac`，預設 0.1），避免同一場
  對局同時落入兩邊。
- label smoothing 僅在**合法動作子集**上平滑（手動 log-softmax 遮罩，
  不使用 `F.cross_entropy(label_smoothing=...)`——記者複驗 B1：後者會把
  平滑質量分給被遮成 -1e4 的非法類，令 action loss 被放大約 100 倍）。
- warmup 步數上限為總步數 10%（小資料集避免長時間停在 warmup）；
  AdamW weight decay 僅套用 2D+ 權重（embedding / LayerNorm / bias 為 0）。
- resume 時比對資料集切分（replay 集合、seed/val_frac/batch_size）與模型
  架構，不一致直接報錯；scheduler total_steps 或損失權重變更會警告。

## Checkpoint / 斷點續訓

- 每 `--save-every-steps`（預設 500）步與每 epoch 結束原子寫出
  `latest.pt`（tmp + `os.replace`），另存週期 `ckpt_epoch*_step*.pt`
  （`--keep-periodic` 保留最近 2 個）與 `best.pt`。
- checkpoint 內容：model / optimizer / scheduler / GradScaler state、
  python/numpy/torch/cuda RNG state、epoch、batches_done、global_step、
  best_val、model_config、train_config、data_meta、args。
- `--resume latest`（或指定路徑）還原全部狀態；同 epoch 資料排列由
  `(seed, epoch)` 決定性生成並依 `batches_done` 跳過已訓練批次。中斷後
  重跑同一指令即可續訓。
- `metrics.jsonl` 逐 epoch 追加 train/val 指標。

## 雲端用法（Kaggle / Colab / Vast.ai）

```bash
pip install -r training/requirements-cloud.txt
# 1) 先在本機產生資料集（不需 torch）：
#    python data/scripts/build_bc_dataset.py data/raw/replays/*.gz \
#        --out data/datasets/bc_v1_mixed.npz --include-partial
# 2) 上傳 repo + npz 後於雲端啟動：
python training/bc/train_bc.py \
    --data data/datasets/bc_v1_mixed.npz \
    --out-dir checkpoints/bc_v1 \
    --epochs 20 --batch-size 256 --lr 3e-4 --warmup-steps 500
# 斷點續訓：
python training/bc/train_bc.py \
    --data data/datasets/bc_v1_mixed.npz \
    --out-dir checkpoints/bc_v1 --resume latest
```

資源 / OOM 注意：
- 模型約 0.9M 參數、序列長度 15、batch 256 → 單張 8GB GPU 綽綽有餘；
  CUDA 上用 FP16 AMP（`--amp` 預設開，`--no-amp` 可關）。
- `BcDataset` 把整個 npz 常駐 CPU 記憶體（約 2.3 KB/樣本；100 萬樣本
  ≈ 2.3 GB RAM）＋初始化時 npz→tensor 拷貝的短暫峰值，Kaggle/Colab
  RAM 不足時請先分批/縮減資料集。
- 本機僅做 `python -m py_compile training/bc/train_bc.py` 語法檢查，不執行
  訓練；雲端煙霧測試可用 `--max-steps 20`。
- 訓練完下載 `best.pt` / `latest.pt` 與 `metrics.jsonl`；Vast.ai 任務結束
  後務必 `destroy instance`（AGENTS.md 鐵則 #4）。
