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
| `move_damage` | float32[N,2,4,2,5] | 選填：C 層傷害/命中預覽（channel=mean/hp, min/hp, max/hp, hit_pct, flags；OTS 計算、CTS 全 0）；meta `move_damage=v1_ots_only_c_preview` |
| `meta_json` | json | format、obs_schema_version=1、近似標記 `approximations` 等 |

近似軌跡（不可當精確還原）：OTS EV 全 0、CTS 性格中性／未揭示欄位 0／
己方視角以全場 reveal 近似、PRNG seed=crc32(replay_id)、resync
以 log HP% 對齊 active、pivot 換人近似、模擬器未支援機制。`meta_json`
必含 `approximations` 供下游標註。

混合模式：`build_bc_dataset.py --obs-mode auto` 依雙方是否都有 showteam
決定 `is_ots`（目前 Reg M-D 以 CTS 為主）；`both` 只對真正 OTS 場次額外
產生 CTS 遮罩視角（增廣，預設關閉；CTS 場次不會反向產生假 OTS 視角）。
訓練端驗證除整體外另輸出 `ots_*` / `cts_*` 指標與 `val_ots_n`/`val_cts_n`
（`metrics.jsonl` 與 log 皆含），用來確認網路在兩種觀測模式都能決策。

## 模型（Entity-Transformer）

- 12 個寶可夢 Entity Token（ally 6 + foe 6）：全圖鑑 ID 逐欄位 embedding
  ＋28 維數值特徵（固定縮放）投影。type0/type1 vocab = 256（C 端
  `TYPE_NONE = 0xFF` 單屬性哨兵；Kaggle 首次執行曾因 vocab 32 擋下，已修）。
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
  對局同時落入兩邊；並依 `is_ots` 模式分層切分（每模式至少 1 場 val），
  確保 OTS/CTS 分模式指標穩定，`data_meta` 記 `split_strategy` 與
  `val_ots_replays`/`val_cts_replays`。
- 特徵一致性：資料集建構端已將 OTS/CTS 招式槽統一按 `move_id` 升冪排序
  （canonical），避免 CTS 首次使用順序造成的 slot 偏誤；重建資料集後才可
  用新槽序訓練。
- 模型改善開關（預設關，ablation 用）：
  - `--mode-embed`：把 `is_ots` embedding 加到 global token；
  - `--ots-repeat N`：訓練集 OTS 樣本重複 N 倍（不改 val）；
  - `--pointer-head`：動作頭改候選打分（招式槽用實際 move ID embedding、
    換人槽用 ally 6 隻 mon token 打分），移除固定的 10-class slot 線性輸出。
    在 18,648 樣本上 pointer head 明顯優於 fixed-slot（見下）。
  - `--move-features`：pointer head 招式候選加入靜態特徵（屬性 embedding、
    威力/優先度/物理特殊變化/命中率、對敵方 active 的屬性相剋 log2、以及
    `base_power×STAB×天氣×場地×相剋` 複合攻擊力 proxy）；需 `moves.csv` 與
    `type_chart.json`。v16/v17 證實有效（見下）。
  - `--damage-features`：需資料集含 `move_damage [N,2,4,2,5]`（C 層唯讀
    `sim_damage_preview` 算 16 段傷害/多擊期望/命中率，OTS 計算、CTS 全 0
    避免洩漏未揭示配置）；forward 新增選填 `move_damage` 輸入，衍生
    expected capped damage、overkill 飽和、KO 機率、log mean 傷害與 hit_pct
    （每敵方 active 5 項）餵入 move pointer head。v27 證實提升 OTS（見下）。
  - `--prior-features`：需資料集含 `foe_prior [N,2,28]`（由
    `data/scripts/build_cts_move_prior.py` 從 CTS reveal events 建團隊條件
    招式先驗，OTS fallback 低權重）；forward 將 28 維特徵投影後加到敵方
    active mon token（v29 起僅 CTS 啟用、小初始化）。v28/v29 實測未能提升
    meta 池勝率（見下），預設關閉。
  - `--aux-move-head`：需資料集含 `foe_move_label [N,2,128]`（詞彙
    `data/static/cts_move_vocab_v1.json`，出現頻率最高 128 招）；輸出每敵方
    active slot 的 128 維 multi-label logits（ONNX 匯出為第 6 輸出
    `foe_move`，僅診斷／未來 belief 用）；損失 weighted BCE：OTS 為 showteam
    完整標籤（neg weight 1）、CTS 為 reveal 正例＋未標記 neg weight 0.05
    （PU 學習）；`--aux-move-weight` 0.2、`--aux-neg-weight` 0.05。
  - `--factorized-head`：動作頭加獨立 switch gate（`gate_head`，其 logit 作為
    switch 族在 10-way softmax 的偏移量），損失除原 10-way action CE 外另加
    move 族內 CE、switch 族內 CE、switch gate BCE（權重 `--move-aux-weight`/
    `--switch-aux-weight`/`--gate-weight`，預設各 0.5），緩解 switch 類別
    在 10-way softmax 中被 move 壓過與族內排序耦合的問題。
  - `--switch-features`：換人候選加入 23 維候選特徵（HP、板凳/瀕死/異常、
    能力值、能力階級、對敵方 active 速度差、最佳攻擊招複合威力/屬性相剋、
    自身屬性防禦面最差弱點與最佳抗性），與 move 候選靜態特徵對稱。
  - `--target-cand-features`（預設 False，需 `--pointer-head --move-target-head`）：
    target head 加入通用 target-candidate 機制特徵 [B,2,4move,4target,21]：
    目標存在/血量/是否 ally/是否 self、招式對當前目標屬性的 type eff/super-effective/
    immune、估計傷害 frac 與 lethal、可見觸發 ability/item benefit（Storm Drain/
    Water Absorb/Justified/Stamina/Weak Armor physical only/Weakness Policy+SE/
    吸收道具等），以及 **可見 Mega 進化潛力**：以 obs 內 species/forme/item
    （mega stone）+ 側 team_mechanic_flags bit1（未使用 Mega）查 static
    species/items 表，帶入 Mega form 的 ability 與 types 計算 mega trigger
    benefit/type eff/immune/lethal 特徵（含 Lightning Rod/Water Compaction/
    Thermal Exchange/Volt Absorb 等 Mega ability 改變）。新 residual head
    `target_cand_head` 初始輸出層 zero-init（partial init 舊 checkpoint 時
    等價原模型），需 code dataset 同目錄含 `species.csv`（與 abilities/items/
    moves/type_chart 同）；不改合法 target 空間、無 species/team whitelist。
  - `--action-dmg-features`（預設 False，需 `--pointer-head --move-features`）：
    action pointer head 加 zero-init residual head `action_dmg_head`，輸入
    `[slot_out, move_key, 10 維 observable 傷害特徵]`，特徵由可見
    ids/floats 的 attacker/defender stats、能力階級、HP、type chart 即時估算
    (per foe ds/lethal/immune、best_ds、ds_sum、lethal_cnt、is_dmg)。重點是
    CTS 訓練資料 `move_damage` 全為 0，原本 action head 在 CTS 沒有任何傷害/KO
    訊號；此 head 讓 OTS/CTS 都有通用的 stat-based damage/KO 特徵，partial
    init 舊 checkpoint 時新 head 零初始化，不改合法動作空間或推論介面。
  - `--switch-threat-features`（預設 False，需 `--pointer-head`）：
    switch head 加 zero-init residual head `switch_threat_head`，輸入
    `[slot_out, ally_token, 10 維 observable threat 特徵]`；特徵由可見
    ids/floats + 靜態 move/type 表估算每個 (含板凳) 隊員對 active foe 的
    incoming ds/lethal（foe 可見攻擊招）與 outgoing best ds/lethal、matchup
    差、safe_incoming (in_max<=.25)；OTS 全招、CTS 只計 revealed/visible 招。
    不改合法動作、不用 class-loss weighting；partial init 舊 checkpoint
    時新 head 零初始化，推論介面不變。
  - `--gate-threat-features`（預設 False，需 `--pointer-head --factorized-head`）：
    factorized `gate_head` 加 zero-init `gate_threat_head`（輸入
    `[slot_out, 10 維 slot-level context]`）：current active 的 incoming/
    outgoing ds/lethal/diff/hp + bench 最安全 incoming 與最佳 matchup diff，
    直接調整 switch-vs-move gate logit；用來解 voluntary switch 決策，
    不改 gate/action/target 合法空間或推論介面，partial init 零初始化。
  - `--target-ally-weight`（預設 1.0）：target CE 對 ally target
    （`action_target_side=0`）乘上權重（建議 2.0~3.0 做單軸 ablation）；
    只用於強化隊友目標監督，不移除任何合法 action/target、不對 species/team 特判。
  - `--target-mech-weight`（預設 1.0）：機制式 ally-trigger 監督；只對
    「傷害招 + 目標 ally 在 obs 可見對應觸發特性/道具（Storm Drain/
    Lightning Rod/Justified/Stamina/Weak Armor/Weakness Policy/吸收道具等，
    由 `abilities.csv`/`items.csv`/`moves.csv`/type chart 通用表判定；亦含
    **visible Mega potential**：target 持 mega stone + 未用 Mega flag +
    Mega ability 觸發，與 target-candidate features 同表）」
    的合法 ally target 標籤乘上權重；不改變任何合法 action/target，也不對
    一般 ally status/非觸發 ally target 加權。訓練需在 code dataset 同目錄
    放 `abilities.csv`/`items.csv`/`species.csv`（與 `moves.csv`/`type_chart.json` 同）。
  指標新增 `switch_recall`/`switch_precision`（依 overall action argmax 計算）
  與 `gate_acc`/`gate_loss`/`move_aux_loss`/`switch_aux_loss`。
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
  best_val、model_config / train_config / data_meta（含
  `dataset_fingerprint`、`mode_samples`、`obs_mode`）/ args。
- `--resume latest`（或指定路徑）還原全部狀態；同 epoch 資料排列由
  `(seed, epoch)` 以 numpy RandomState 決定性生成（跨 torch 版本穩定），
  依 `batches_done` 跳過已訓練批次。中斷後重跑同一指令即可續訓。
- Resume 保護：資料集指紋、切分（replay 集合/seed/val_frac/batch_size）、
  模式樣本數、模型架構不符即報錯；`train_config`/`total_steps` 變更警告。
  CUDA RNG 還原因 GPU 數或 torch 版本不同失敗時只警告不中斷；resume
  來源目錄有 `best.pt` 而 out-dir 沒有時會自動補複製。
- `metrics.jsonl` 逐 epoch 追加 train/val 指標（含分模式 `ots_*`/`cts_*`）。
- 跨 Kaggle session 續訓：保留 `/kaggle/working/checkpoints/...` 的
  `latest.pt`、`best.pt`、`metrics.jsonl`（可用 `kaggle kernels output`
  下載或存版本輸出），上傳成私有 Kaggle Dataset 掛到 `/kaggle/input/`；
  下次啟動把三者複製進新的 out-dir 再 `--resume latest`。必須使用同一份
  資料集 npz 與相同 `--seed/--val-frac/--batch-size`，並盡量選同款加速器。

## 雲端用法（Kaggle / Colab / Vast.ai）

```bash
pip install -r training/requirements-cloud.txt
# 1) 先在本機產生資料集（不需 torch）：
#    python data/scripts/build_bc_dataset.py data/raw/replays/*.gz \
#        --out data/datasets/bc_v1_mixed.npz --include-partial
# 2) 上傳 repo + npz 後於雲端啟動（煙霧測試：存檔間隔 10 步、先跑 20 步）：
python training/bc/train_bc.py \
    --data data/datasets/bc_v1_mixed.npz \
    --out-dir checkpoints/bc_v1 \
    --epochs 20 --batch-size 128 --lr 3e-4 --warmup-steps 50 \
    --val-frac 0.1 --save-every-steps 10 --max-steps 20
# 3) 斷點續訓（相同超參與 split；max-steps 可逐步加，如 20 -> 60）：
python training/bc/train_bc.py \
    --data data/datasets/bc_v1_mixed.npz \
    --out-dir checkpoints/bc_v1 --epochs 20 --batch-size 128 --lr 3e-4 \
    --warmup-steps 50 --val-frac 0.1 --save-every-steps 10 --max-steps 60 \
    --resume latest
# 4) 正式訓練可拿掉 --max-steps（同組超參數直接續訓）；若要改超參/資料集，
#    請換新的 --out-dir（resume 會擋不一致的 split/資料集）。
```

小資料集（約 1.4k–4.5k 樣本）學習率/步數建議：batch 64–128、epochs 20–40
（330–880 optimizer steps）、lr 3e-4、warmup 由程式自動上限 total_steps
10%；batch 256 需把 epochs 拉到 40–60 才有足夠更新步數。驗證集有
`val_ots_n`/`val_cts_n`，若某模式樣本為 0 該模式指標會缺席。

### 已驗證 Kaggle GPU 執行（2026-12-21）

- 環境：Kaggle Python 3.13、torch 2.11.0+cu130、Tesla T4。
- **最新（902 場／12176 樣本，train 11012 / val 1164；replay 分組 805/90；
  87 batches/epoch、20 epochs＝1740 steps）**：
  - 流程：`--max-steps 20 --save-every-steps 10` → `--resume latest --max-steps 60`
    → 無 `--max-steps` 跑滿 1740 步，三次續訓成功。
  - 最佳 **epoch 4（step 435）**：val loss **1.8642**、val action_acc **0.5943**
    （CTS **0.6734**／OTS **0.2680**；val_n OTS 224／CTS 940；target_acc 0.4715、
    value_acc 0.6143、mega_loss 0.2279、tera_loss 0.0048）；後期 val loss
    回升至 epoch 19 約 2.065（仍過擬合，以 `best.pt` 為準）。
  - 與舊 4648 樣本 run 相比（val 集不同、非嚴格可比）：CTS action_acc
    0.6386→0.6734、value_acc 0.5157→0.6143；OTS 仍低（0.268）；後續需更多
    OTS 資料／regularization 與 Phase 2.6 檢討工具分析錯誤型態。
- 舊（4648 樣本）驗證紀錄：最佳 epoch 4（step 165）val loss 1.8101、val action_acc
  0.5913（CTS 0.6386／OTS 0.2500；val_n 52/394）。`illegal_slot_rate`
  訓練/驗證約 0.0001/0，分模式指標與 `val_ots_n`/`val_cts_n` 寫入 `metrics.jsonl`。
- **ablation（2026-12-21，18,648 樣本 canonical＋分層 val：139 replays，val 1,820）**：
  - fixed-slot baseline（v5）：best epoch5 val loss 1.9231、acc 0.5023
    （CTS 0.5408／OTS 0.2796）、value_acc 0.6566。
  - `--mode-embed --ots-repeat 2`（v6）：best val loss 1.9525、acc 0.4904
    （CTS 0.5289／OTS 0.2678）→ 無改善，暫不採用。
  - `--pointer-head`（v7）：best epoch6 val loss **1.8750**、acc **0.5334**
    （CTS 0.5732／OTS **0.3033**）、target_acc 0.5044、value_acc 0.6445；
    後期 CTS/OTS acc 最高 0.59/0.34 但 val loss 回升（過擬合），取 `best.pt`。
    結論：pointer head 有效，下一輪搭配 1,600 場／21,404 樣本（OTS 5,484）重訓。
- **ablation（2026-12-21，21,404 樣本；val 159 replays／2,140 樣本：
  val_ots_n 586／val_cts_n 1554）**：
  - v8 `--pointer-head`：best epoch6 val loss 1.9261、acc 0.5089
    （CTS 0.5818／OTS 0.3175）、target_acc 0.5017、value_acc 0.6407。
  - v9 `--pointer-head --mode-embed --ots-repeat 2`：best epoch6 val loss **1.9029**、
    acc **0.5187**（CTS **0.5888**／OTS **0.3348**）、target_acc 0.5209、value_acc 0.6079。
  - v10 v9＋`--dropout 0.2 --weight-decay 0.03`：best epoch6 val loss **1.8921**、
    acc **0.5119**（CTS 0.5781／OTS **0.3380**）、target_acc 0.5288、value_acc 0.5986；
    後期 val loss 維持較低（epoch19 約 1.967）→ 正則化有效、過擬合減緩。
- **ablation（2026-12-21，25,262 樣本／1,900 場：CTS 19,610／OTS 5,652；
  val 189 replays／2,572 樣本，val_ots_n 582／val_cts_n 1990）**：
  - v11 v10 設定（d128/3L）：best epoch5 val loss 1.9129、action_acc **0.5169**
    （CTS 0.5702／OTS **0.3423**）、target_acc 0.4954、value_acc 0.5879；
    目前採用此為最佳 baseline（`checkpoints/bc_v1_mixed/best.pt`）。
  - v12 加大模型（d192/4L/6H/ff384/lr2e-4，其餘同 v11）：best epoch4 val loss 1.9101、
    acc 0.5085（CTS 0.5677／OTS 0.3144）→ 未優於 v11，容量非瓶頸，暫維持 d128/3L。
- **最小胜率評估（2026-12-21）**：v11 `best.pt` 經 Kaggle ONNX 匯出（輸入 ids/floats/
  is_ots，輸出 action/target/mega/tera/value），本機以 `bindings.Sim`＋onnxruntime CPU
  跑完整雙打對局（Teams.A/B 固定隊、處理擊倒替換、套合法遮罩）：
  - vs 合法隨機 baseline（OTS/CTS、先後手各 30 場）：**60/60 全勝**（sanity check）。
  - head-to-head（每組 30 場、雙方各當 A/B）：v11 vs v10 → OTS 18–12、CTS 15–15
    （合計 33–27，55%）；v11 vs v12 → OTS 17–13、CTS 19–11（合計 36–24，60%）。
    小樣本且僅固定兩隊，但方向與 val 一致（v11 優於 v10/v12）。
  - ONNX 由 Kaggle export kernel 產生，本機評估腳本為暫存（正式化列入 Phase 2.5）。
- **錯誤型態分析（v11 ONNX on val，n slots=4136）**：整體 action_acc 0.5169
  （top2 0.774／top3 0.898／top5 0.983）；move_acc OTS 0.391／CTS 0.627，
  但 **switch_acc 僅 OTS 0.008／CTS 0.125**（模型預測 switch 僅 2%）；target_acc
  OTS 0.515／CTS 0.490，value_acc OTS 0.466／CTS 0.624。
- **v13 修正**：pointer head 換人候選改用 encoder 後的 ally mon tokens（原用 raw
  tokens 與 query 不對稱）。Kaggle v13：best epoch4 val loss **1.9112**、acc 0.5077
  （CTS 0.5576／OTS **0.3444**）、target_acc 0.5191、value_acc 0.5980；
  ONNX 驗證 switch_acc OTS 0.008→0.074（CTS 0.125→0.123）；h2h v13 vs v11 兩模式
  各 15–15（30 場）持平。v11 仍保留為目前 checkpoint（action_acc 最高），
  後續重訓沿用 switch token 修正。
- **v14（switch MLP scorer＋switch_weight 2.0，25,262 樣本）**：best epoch4
  val loss 2.0043、acc 0.4988（CTS 0.5525／OTS 0.3226）、target_acc 0.4868、
  value_acc 0.6011 → 明顯劣於 v11，不採用；兩個開關保留但預設關閉。
- **有效模式：pointer head 靜態招式特徵（`--move-features`）**（25,262 樣本，
  其餘同 v11；需 `moves.csv`＋`type_chart.json` 或 repo dex）：
  - v16 基礎版（move type embedding、威力、優先度、物理/特殊/變化、命中率、
    對敵方兩個 active 的屬性相剋 log2）：best epoch4 val loss **1.8737**、
    acc **0.5426**（CTS **0.5996**／OTS **0.3557**）、target_acc 0.5196、value_acc 0.5991。
  - v17 複合攻擊力 proxy（v16＋`base_power×STAB×天氣(晴/雨)×場地(電/草/超能)×相剋`
    log 特徵，對應使用者指出「相剋不等於實際威力」）：best epoch6 val loss
    **1.8497**、acc **0.5481**（CTS 0.5964／OTS **0.3899**）、value_acc **0.6229**；
    後期 epoch14 到 acc 0.561（CTS 0.613／OTS 0.390）。**目前最佳 checkpoint＝v17**。
  - v18 再加目標感知（估計傷害/敵 HP、overkill、命中率加權、KO 機率）：best epoch5
    val loss 1.8454（略低）但 acc 0.5467（CTS 0.5989／OTS 0.3754）、value_acc 0.6038
    未優於 v17 → 已回退程式至 v17 版本；目標感知特徵待更精確傷害估計後再試。
  - v19 move semantics（73 維 flags/status/volatile/boosts/drain/recoil/
    multihit/target 靜態語意特徵）：best val loss 1.8677（劣於 v17 1.8497）
    → 不採用，已移除該選項與產生腳本。
  - v17 onnx 驗證：OTS move acc 0.437／switch acc 0.066、CTS move acc 0.652／
    switch acc 0.159 → 換人預測仍是最大弱點，v21 起改因子化 switch head＋
    換人候選特徵（見下）。
- **資料擴增＋v20（2026-12-21 第六批 crawl）**：raw **2,400 場（1,950 CTS +
  450 OTS）** → `bc_npz_v1` **32,038 樣本（CTS 25,892／OTS 6,146）**，accepted
  2,386、turns 16,019/16,334（98.1%）、reveal unknown 0／conflicts 2／overflow 6。
  v20（v17 設定＋新資料集）：best epoch3 val loss **1.8240**、action_acc
  **0.5581**（CTS 0.5946／OTS 0.3856）、value_acc 0.6141；後期 epoch18–19
  acc 0.581（CTS 0.618／OTS 0.406）但 val loss 回升（過擬合，取 best）。
- **v21（`--factorized-head --switch-features`，同 32,038 樣本）**：best epoch9
  val action_loss 1.0845、action_acc **0.5662**（CTS **0.6015**／OTS
  **0.3991**）、target_acc **0.4941**、value_acc **0.6232**；switch recall
  **0.231**、precision **0.566**（OTS recall 0.180／CTS 0.241），後期 epoch13
  acc 0.571／recall 0.278（precision 0.51）。對比 v20：action acc、CTS/OTS、
  target/value 全升且 switch 從幾乎不輸出變成可預測；`loss` 含 gate/aux 項
  不可與 v20 直接比。**目前最佳 checkpoint＝v21**（詳細 h2h 見 WORKLOG）。
  ONNX val 推論分析（n slots 5085）：OTS action_acc 0.3991（move 0.4273／
  switch **0.1461**，v17 switch 0.0656）、CTS 0.6017（move 0.6563／switch
  **0.1852**，v17 0.1588）；overall top2 0.817／top3 0.926／top5 0.990；
  預測 switch 佔 4.6%（235/5085，真實 11.6%），較 v17 的 ~2% 大幅提高。
  h2h v21 vs v17（Teams.A/B、greedy）：OTS 20–20、CTS 20–20（各 40 場）
  → 固定兩隊的 h2h 尚分不出差異，但 val 與錯誤分析明確改善。
  - **消融（同資料集／val）**：v22 僅 `--switch-features`：best epoch3 acc
    0.5605（CTS 0.5950／OTS **0.3968**）、switch recall 0.134／precision 0.856
    （後期 epoch16 acc 0.577、recall 0.242）；v23 僅 `--factorized-head`：
    best epoch7 acc 0.5587（CTS 0.5946／OTS 0.3890）、switch recall **0.219**／
    precision 0.508、value_acc 0.6014。結論：factorized head 主要拉高 switch
    recall（0.219 vs 0.134），switch features 主要提升 OTS 與精度／後期 CTS
    上限，兩者合用（v21）整體最佳，保留 v21 為 checkpoint。
- **資料擴增（2026-12-21 第七批 bo3 crawl）**：raw **2,548 場（1,950 CTS +
  598 OTS；bo3 全 OTS 498 場）** → `bc_npz_v1` **33,948 樣本（CTS 25,892／
  OTS 8,056）**，accepted 2,533、turns 16,974/17,314（98.0%）、reveal unknown 0
  ／conflicts 2／overflow 6。另 `--obs-mode both` 增廣版 `bc_v1_mixed_both.npz`：
  **42,004 樣本（CTS 33,948／OTS 8,056；598 場 OTS 加產 CTS 遮罩視角）**。
- **v24 負結果**（v21 設定＋`--ots-repeat 3`，32,038 舊資料集）：best epoch11
  action_loss 1.1079、acc 0.5589（CTS 0.6015／OTS 0.3574）、value 0.6282；
  OTS 過度重複反而變差（v21 OTS 0.3991）→ 維持 `--ots-repeat 2`。
- **v25／v26（第七批新資料集測試）**：
  - v25（v21 設定＋`bc_v1_mixed.npz` 33,948 樣本）：best epoch7 action_loss
    1.1166、acc 0.5516（CTS 0.5967／OTS 0.3959，新 val 253 replays／3,372
    樣本：OTS 744／CTS 2,628）；後期 epoch19 acc 0.5594（CTS 0.6060／OTS
    0.3984）。乾淨 held-out（只用新 crawl 148 場 bo3 中落在 val 的 15 場／
    180 樣本）：v21 acc 0.4221 vs **v25 0.4545**（move 0.5131）；但 meta 池
    h2h v25 vs v21：OTS 52%、**CTS 43%** → 整體未優於 v21，不更換 checkpoint。
  - v26（`--obs-mode both` 42,004 增廣）：best epoch4 acc 0.5176（CTS 0.5477／
    OTS 0.3879）、action_loss 1.2078 → 增廣有害，不採用。
- **v27（`--damage-features`＋v21 設定，33,948 樣本含 `move_damage`）**：
  - best epoch5 action_loss **1.1110**、action_acc **0.5555**（CTS 0.5958／OTS
    **0.4165**）、target 0.4919、value 0.5991、switch recall 0.179／precision
    0.647；後期 epoch9 acc 0.5622（CTS 0.6043／OTS 0.4165）、value 0.6074。
    同資料集同 val 對照 v25（無傷害特徵）：acc 0.5516（OTS 0.3959）、
    action_loss 1.1166 → OTS **+2.06%**、action_loss 改善。
  - 乾淨 held-out 新 OTS（15 場／308 slots）：v21 0.4221、v25 0.4545、v27
    0.4448（move 0.5056）。
  - ONNX 匯出新增第 4 輸入 `move_damage [batch,2,4,2,5]`（輸出仍
    action/target/mega/tera/value）；`deploy/eval/eval_meta.py` 自動偵測並以
    `sim.move_damage_features` 餵入。
  - meta 池（437 隊、ONNX greedy）：25 matchups 100 場 v27 vs v21 OTS 53%／
    CTS 50%、v27 vs v25 OTS 51%／CTS **60%**；50 matchups 200 場 v27 vs v21
    **OTS 56.5%（113–87）**、**CTS 50.5%（101–99）** → OTS 穩定提升、CTS
    持平。**目前最佳 checkpoint＝v27**（`checkpoints/bc_v1_mixed/` 已更新）。
- **CTS 團隊條件招式先驗實驗（v28/v29，負結果）**：
  - `data/scripts/build_cts_move_prior.py` → `data/static/cts_move_prior_v1.json`
    （1,950 場 CTS、3,900 側隊伍的 reveal events，179 物種、2,349 pair 增量；
    例 Primarina Aqua Jet base 0.018、與 Armarouge 同隊 pair 增量 **+0.131**）。
  - 特徵 `foe_prior [2,28]`（18 屬性覆蓋＋phys/spec/status＋priority/Protect/
    spread/setup/pivot/heal＋平均威力）。
  - **v28**（直接套 OTS/CTS）：best epoch5 acc 0.5531（CTS 0.5946／OTS 0.4099）、
    action_loss 1.1085；目標子集 val 小升（對手含 Primarina 0.5563 vs v27
    0.5504；Primarina+Armarouge 33 筆 0.5690 vs 0.5517），但 meta 池 50
    matchups（200 場/模式）**CTS 44.5%、OTS 46.5%** → 劣於 v27。
  - **v29**（prior 僅 CTS 啟用＋小初始化 std 0.01）：best epoch8 acc 0.5513
    （CTS 0.5934／OTS 0.4058）；meta 池 **CTS 41.0%（82–116–2）、OTS
    50.5%（101–99）** → 仍未改善。**不採用，checkpoint 維持 v27**；推測
    censored reveal 統計＋噪音 pair delta 注入 token 反而干擾已學到的隱性
    先驗，且現有 meta 池是 OTS 隊伍對 CTS tech 覆蓋不足。
- **PU auxiliary move-set prediction（v30，2026-12-21）**：
  - 資料集 `bc_v1_mixed_aux.npz`（33,948 樣本）新增 `foe_move_label [N,2,128]`：OTS 為 showteam 完整 moves（平均 3.69 正例/active slot）、CTS 為 replay 全場 reveal moves（PU 正例，平均 1.98 正例）；Vocab `cts_move_vocab_v1.json`（Aqua Jet rank 38，含在內）。
  - v30（v27 設定＋`--aux-move-head`）：best epoch5 action_loss 1.1103、action_acc **0.5579**（CTS **0.5977**／OTS **0.4206**）、target 0.4959、value 0.5991；aux top5 hit rate **0.840**（CTS 0.803；後期 epoch19 0.898／CTS 0.873）。整體略優於 v27（0.5555）且 meta 池幾乎持平（見下）。
  - 針對性：CTS val 中 Primarina active 且對手同隊有 Armarouge 的 16 列，aux 預測 Aqua Jet 平均機率 **0.1625** vs 無 Armarouge 的 181 列 **0.1047**（+0.058，顯示 partial team-conditional 學習；但 top5 命中仍 0/16，訊號有限）。
  - meta 池（50 matchups＝200 場/模式，雙側 obs_blend）v30 vs v27：**CTS 50.5%（101–99）、OTS 50.5%（101–98–1）** → 持平；**決策：adopt v30 作為 checkpoint**（val 全部小升＋aux 診斷輸出；預設推理仍用 obs_blend，不啟用 joint search）。
- **Stage 3.1 AWR v1（v31，2026-12-21）**：以 v30 為初始/參考模型，50,353 樣本
  （human aux 33,948＋v30 self-play 勝方 16,405；自對戰 `aux_mask=0`），
  lr 1e-4、4 epochs、KL coef 0.5。`train_bc.py` 新增 `--init-from`、
  `--ref-ckpt`、`--kl-coef` 與 `aux_mask` 支援。Human val：action_acc **0.5622**
  （CTS **0.6003**／OTS **0.4305**）、value_acc **0.6302**（v30：0.5577／
  0.5974／0.4206、0.5991）。Meta 池 50 matchups vs v30：OTS **55.5%**、
  CTS **56.0%**；CTS tech 池 300 場合計 ~48%（關鍵 tech_wp_aj 55%，其餘
  略低，未達統計顯著劣化）。**目前 checkpoint＝AWR1（v31）**。
  - AWR v2（v31 tech40 自對戰勝方 13,130＋human 33,948；KL-to-v31 0.5）：
    human val 再升（0.5648／OTS 0.4436／target 0.5088／value 0.6462），
    但 meta 池 CTS 46.5%、OTS 51.0%、CTS tech 43.0% → 未過 gate，不採用；
    維持 v31。
- **meta 隊伍池胜率評估（2026-12-21）**：`data/scripts/build_meta_team_pool.py`
  從 OTS showteam 建 pool（最新 **446 隊**，`data/static/meta_teams_ots.json`），
  `deploy/eval/eval_meta.py` 用隊伍×側別 2×2 對稱 ONNX greedy 對戰：
  - v21 vs v17（25 matchups＝100 games/模式）：OTS **60%**（60–40）、CTS 51%
    （51–49）；v21 vs 合法隨機 20/20 全勝（sanity）。
  - v21 同模型 switch logit bias（-0.5/-1.0/+0.5 vs 0）戰績 46%／51%／53%
    → 無顯著效果，維持 bias 0。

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
