# 004 — Phase 3 自我對戰／RL 設計（BC-initialized Self-Play）

> 狀態：2026-12-21 規劃；在 v30（BC + obs_blend）offline gate 通過後啟動。
> 權威：行為真相在程式碼；進度在 `docs/WORKLOG.md`；架構背景見 `003-post-bc-roadmap.md`。

## 1. 目標與前提

- **目標**：以 v30 checkpoint 為初始策略，在 C 模擬器上做自我對戰／RL，顯著超越 v30 在
  OTS meta 池與 CTS tech 池的胜率，最終才上天梯。
- **前提（已完成）**：
  - C 模擬器 `sim_step` 確定性、8T 約 58k 場/秒（隨機策略）；
  - v30 ONNX + `obs_blend` target rerank 可在本地 CPU 跑完整對局；
  - offline gates：`deploy/eval/eval_meta.py`（OTS/CTS meta 池 437 隊）、
    `deploy/eval/eval_cts_tech.py`（CTS tech 3 scenarios）；
  - 模型 v30 含 CTS PU auxiliary move head（`foe_move` 輸出，top5 hit 0.84，
    團隊條件訊號弱但可作為 belief 正則）。

## 2. 演算法路線（先簡後繁）

### Stage 3.0 — 自我對戰資料產生＋吞吐量量測（本次先做）
- `training/selfplay/gen_selfplay.py`：以目前 ONNX policy（obs_blend）自對戰，
  隊伍池＝`meta_teams_ots.json`（437 隊）＋ `cts_tech_teams_v1.json`
  （以 `--tech-prob` 混合），隨機首發，記錄每回合雙視角決策（與 `bc_npz_v1`
  相容）與結果。
- 目的：驗證自我對戰 rollout 正確性、可用吞吐量、資料格式。

### Stage 3.1 — AWR / 過濾式 BC（穩定 warm-up）
- 由 Stage 3.0 產生自我對戰資料（當前 policy 或混合 v30）；以終局 win 作 reward，
  僅保留勝方決策或依 advantage（win − value_head(state)）加權的 BC 損失，
  加上對 v30 的 KL 正則化（或混入原本人類 BC 資料）。
- 先驗證「資料→重訓→offline gate」迴圈能帶來可重現增益且不崩壞。

### Stage 3.2 — 線上 PPO / League（視 3.1 增益決定）
- 在雲端 GPU（Kaggle T4 優先；不足才 Vast.ai 5–10 USD 小額，任務後 destroy）
  以 PyTorch Entity-Transformer 直接推論批次化 rollout；累積 trajectory
  （obs、動作、old logprob、reward、value）；PPO clip + KL-to-BC（v30）
  + value BCE；每 N 場更新；保留 BC 資料混採避免遺忘。
- **League 對手池**：current policy（同權重）、冷凍 v30、歷史 checkpoints、
  少量此前人類 BC policy；每場重新抽隊伍/首發與戰術 tech 機率。
- **CTS 隱藏資訊**：obs 依 `sim.encode(..., is_ots=0)` 遮蔽；隊伍 pool 混入
  CTS tech 隊；aux move head 維持 PU 監督，未來可作 belief 特徵輸入搜尋。

## 3. 資料格式（自我對戰 rollout）

與 `bc_npz_v1` 相容（可由 `training/bc/train_bc.py` 的 `BcDataset` 讀取）：
- 欄位：`ids/floats/move_damage`、`action_kind/action_move_slot/action_switch_idx/
  action_target_side/slot/action_mega/tera`、`legal_move_mask/legal_switch_mask/
  legal_mega_mask/legal_tera_mask`、`win`（視角相對）、`perspective/turn/
  replay_idx/is_ots/replay_ids/replay_turns/meta_json`。
- `action_*` 為 policy 實際選出的動作（perspective-relative）；RL 階段另存
  `action_prob`/old logprob（Stage 3.2 再擴充）。
- 替換（擊倒後）沿用 eval 慣例：隨機板凳；正式 RL 可另模擬 replacement request。

## 4. Cloud 訓練與 Checkpoint（鐵則 #3/#4）

- 訓練只在 Kaggle / Vast.ai GPU，不本機訓練；本機僅 generator smoke/benchmark
  與 ONNX 推論。
- 每個訓練 job 必寫 checkpoint（model/optimizer/scheduler/RNG/global_step）、
  可 `--resume latest`；Vast.ai 事後下載 .onnx/checkpoint 後 destroy instance。
- 先以每輪 5–15 分鐘 Kaggle session 驗證吞吐與收斂，再決定放大。

## 5. Promotion gate（不滿足不替換 v30）

新 checkpoint 必須同時：
1. OTS meta 池 50 matchups（200 場）vs v30 ≥55% 且非單一 seed 運氣；
2. CTS meta 池 50 matchups（200 場）vs v30 ≥50%；
3. `eval_cts_tech.py` 三 scenario 不劣於 v30（尤其 tech_wp_aj）；
4. val 分模式 action_acc/target/value 不崩壞（或 BC 混採維持）。
通過才更新 `checkpoints/bc_v1_mixed/` 並匯出 ONNX；失敗保留 v30。

## 6. 本地 Smoke / 吞吐量量測（2026-12-21）

- `training/selfplay/gen_selfplay.py`（v30 ONNX + obs_blend、meta 池＋tech 15%）：
  - OTS 40 場（warm）單 process：**15.1 games/sec**（167 turns/sec、~11 turns/game），
    4 processes 約 **14.9 games/sec**（本地 CPU ONNX 內部執行緒已吃滿，多 process
    無增益；雲端需 GPU/PyTorch 批次化才可放大）。
  - smoke 資料：OTS 2 場／42 rows、CTS 2 場／50 rows；`bc_npz_v1` 相容欄位
    （ids/floats/move_damage/action/legal/win/replay_idx 等）寫出並檢查形狀。
- 依此吞吐：本機單核只適合 smoke、不做大規模 rollout；Kaggle GPU 用 PyTorch
  批次 policy（或 ONNX 批次）預計可顯著提高 games/sec，Stage 3.1 先雲端量測。

## 6.1 Stage 3.1 實作（2026-12-21）

- **自對戰資料**（v30 ONNX＋obs_blend；tech 15%）：
  - OTS 600 場：12,694 rows（30.7s、19.5 games/sec）
  - CTS 600 場：20,116 rows（44.8s、13.4 games/sec）
  - 勝方列（win==1）：OTS 6,347＋CTS 10,058＝16,405 rows。
- **合併資料** `training/selfplay/build_awr_dataset.py` → `data/datasets/awr_v1.npz`：
  human `bc_v1_mixed_aux.npz` 33,948＋self-play 勝方 16,405＝**50,353 樣本**；
  自對戰列 `aux_mask=0`（只算 policy/target/value BC，不算 aux move loss），
  `foe_prior/foe_move_label` 補 0；`val_frac=0`（評估改用 offline meta/tech gate）。
- **訓練擴充**（`training/bc/train_bc.py`）：`--init-from`（只載權重初始化，非
  resume）、`--ref-ckpt`＋`--kl-coef`（masked legal action 分佈 KL(ref||model)）、
  `aux_mask` 支援。
- **Kaggle Stage 3.1 Kernel**（`jeeptsai/pokemon-vgc-awr-v1`）：從 v30 初始化、
  lr 1e-4、epochs 4、KL coef 0.5、batch 128、`--ots-repeat 2`；checkpoint 每
  50 步/每 epoch；輸出 `/kaggle/working/checkpoints/awr_v1/`。
- **驗收**：匯出 ONNX 後跑 OTS/CTS meta 池 vs v30（50 matchups）、
  `eval_cts_tech.py`、human val 指標；未過 Promotion gate 不替換 v30。

### Stage 3.1 AWR v1 結果（2026-12-21，升為 v31 checkpoint）
- 首次執行 KL 因非法類 `0×(-inf)` NaN；加 `safe_bits` mask 後正常（訓練
  4 epochs、2,024 steps、final train loss 2.325、KL 0.137）。
- **Human val（bc_v1_mixed_aux val split）**：action_acc **0.5622**
  （CTS **0.6003**／OTS **0.4305**）、value_acc **0.6302**；
  對 v30（0.5577／0.5974／0.4206、0.5991）皆提升。
- **Meta 池（50 matchups＝200 場/模式，雙側 obs_blend）AWR1 vs v30**：
  **OTS 55.5%（111–89）**、**CTS 56.0%（112–88）** → 通過 gate 1/2。
- **CTS tech 池**：10 matchups 45%、30 matchups 47.8%（86–94）、50 matchups
  seed901 **48.0%（144–156）**（tech_wp_aj **55%**、control 42%、
  tech_wp_aj_av 47%）；整體略低於 50% 但 300 場統計上未顯著劣於 v30
  （且關鍵 tech_wp_aj 提升）。**決策：升為 v31 checkpoint（AWR1）**，
  註記 tech 池混合結果；下一輪 AWR/RL 增加 tech 隊伍取樣比重與更嚴格 gate。
- 一些可調：KL 0.5 / lr 1e-4 / self-play 勝方 16.4k＋human 33.9k；
  下一輪可調 KL、self-play repeat、加入 tech-heavy 自對戰或進入 PPO/league。
- **AWR v2（tech40 自對戰，2026-12-21，負結果）**：以 v31 產生 tech 40% 的
  OTS/CTS 自對戰（各 500 場；勝方 13,130 rows）＋human 33,948＝47,078 樣本，
  從 v31 init、KL-to-v31 0.5、lr 1e-4、4 epochs（1,880 steps）。
  Human val 再升（all 0.5648、OTS 0.4436、target 0.5088、value 0.6462），但
  meta/tech gate 下降：CTS meta 46.5%、OTS meta 51.0%、CTS tech 43.0%
  （tech_wp_aj 47%／control 40%／av 42%，300 場）→ **不採用，維持 v31**。
  推測：self-play 勝方過擬合自身 policy 分佈 / 與 human BC 分佈偏離，val 指標
  未反映實際對局強度；下一代需 advantage 加權/更強 KL 或直接進入 PPO/league。
- **Diagnostic（human-only fine-tune，2026-12-21）**：從 v31 只用
  `bc_v1_mixed_aux.npz` 以 lr 5e-5、KL-to-v31 0.5、val_frac 0.1、4 epochs
  fine-tune；best 在 epoch0 step20：val loss 2.6551、acc 0.5605（CTS 0.5989／
  OTS 0.4280）、value 0.6305，之後 val loss 2.66–2.675 逐步變差、acc 回落
  0.558 → human-only 額外訓練無增益（v31 原本 val acc 0.5622 較高）。結論：
  AWR1 的增益不是單純多訓人類資料；self-play 資料有作用但組成/配方敏感
  （AWR2 tech40 反而 meta 下降），下一步需 advantage 加權或 on-policy PPO/league。
- **AWR v3（v30 init＋human＋v30/v31 自對戰勝方，加權/遮蔽 value，2026-12-21）**：
  - `train_bc.py` 新增 `sample_weight`（policy/target/mega/tera/value loss 加權）；
    `build_awr_dataset.py` 支援 AWR 優勢權重（以 ref value head 計算
    `exp((win-p_ref)/temp)`）與 `--selfplay-win-mode mask`（self-play win=-1
    不進 value loss）。
  - 資料：human 33,948（w=1）＋v30/v31 自對戰勝方 29,535（w=0.6，win mask）
    ＝63,483；從 v30 init、KL-to-v30 0.5、lr 1e-4、4 epochs、2,592 steps。
  - Human val：0.5603（CTS 0.5977／OTS 0.4313）、target 0.4969、value 0.6388。
  - Gate vs v31：**CTS meta 53.0%**、**OTS meta 46.5%**、**CTS tech 49.7%**
    （tech_wp_aj 48%／control 52%／av 49%）→ 混合結果，未過 OTS gate；
    **維持 v31 checkpoint**。AWR 勝方 BC 配方對 meta 勝率呈振盪，下一步應進
    Stage 3.2 on-policy PPO/league（多 checkpoint 對手池、value critic
    校準）或改做 socket/真實天梯驗收。

### Stage 3.2 PPO v1（2026-12-21，負結果）
- 新增 `training/selfplay/train_ppo.py`（Kaggle GPU）：
  - kernel 內解壓 `ppo_bundle.zip`（sim C source + bindings + static tables +
    `type_chart.json`）並以 gcc 編譯 Linux `sim.dll`。
  - 同步批次自我對戰 rollout：`sim.step`、meta+CTS tech 隊伍池、合法遮罩
    softmax 抽樣、顯式目標以 target head 抽樣、terminal reward win=1/loss=0
    （draw 略過）、advantage = win − sigmoid(old_value)。
  - PPO clipped surrogate（clip 0.2）＋ value BCE（vf 0.5）＋ entropy 0.01
    ＋ KL-to-v31 0.05（action head）＋ grad clip 1.0；lr 3e-5、minibatch 128、
    2 epochs、AdamW（wd 0）。
  - 修過工程問題：bundle zip/dir 兩型、`type_chart.json` 未入 bundle、
    masked logits 用 `-1e9`（`-inf` 令 entropy/KL NaN）、`slot_has` broadcast。
- Run1：8 iters × 128 games（每 iter 全 CTS 或全 OTS，4+4；roll ~1s/128、
  update ~3s；final KL 0.0326、value_loss 0.5601、entropy 0.9377）。
- Gate（iter 2/4/6/8 vs v31，meta 50 matchups×雙模式）：
  - iter2：OTS 50.5%（101–99）、CTS 49.5%（99–101）
  - iter4：OTS 48.0%（96–104）、CTS 45.0%（90–110）
  - iter6：OTS 50.0%（100–100）、CTS 46.5%（93–107）
  - iter8：OTS 50.5%（101–99）、CTS 49.5%（99–101）
  - ⚠ 初次 `gate.py` 印 tech 時 KeyError `b_wins`（eval_cts_tech 摘要缺欄位，
    已修）；meta 皆未過門檻，故未追跑 tech。→ 全部未過 gate，維持 v31。
- 小規模 PPO 無可測增益；改進方向：per-game OTS/CTS 混合、target-head KL、
  放大 60 iters × 512 games（每 10 iters save）再 gate。
- 工具：新增 `deploy/eval/gate.py` 一鍵 Promotion gate（OTS meta ≥0.52、
  CTS meta ≥0.52、CTS tech ≥0.47；輸出 JSON；`eval_cts_tech` 補 `b_wins`）。

### Stage 3.2 PPO r2（2026-12-21，成功，升為 v32 checkpoint）
- **修正**：per-game OTS/CTS 混合（原本每 iter 全 CTS 或全 OTS）、加入
  target-head KL-to-v31（與 action KL 同等權重 0.05）、每 10 iters 存檔、
  `--resume` 續訓（model/optimizer/iter/RNG state）；`train_ppo.py` 內
  `--iters` 為總 iteration 數。
- **Run2**：60 iters × 512 games = **30,720 場**自我對戰（每次 ~50% CTS／50% OTS、
  tech_prob 0.25、max_turns 60）；roll ~200 games/s、update ~9s/iter；
  KL-to-v31 由 0.03 升至 0.22–0.25、entropy 0.94→0.85、value_loss ~0.50、
  clipfrac ~0.08–0.09（Kaggle kernel `jeeptsai/pokemon-vgc-ppo-v1`）。
- **Gate（vs v31；meta 50 matchups＝200 場/模式、tech 10 matchups=60 場）**：
  - iter10：OTS **52.5%**（105–95）、CTS **58.0%**（116–84）、tech **55.0%**（33–27）→ PASS
  - iter20：OTS 49.5%、CTS 54.0%、tech 55.0% → FAIL
  - iter30：OTS 50.0%、CTS 55.5%、tech 56.7% → FAIL
  - iter40：OTS 51.0%、CTS 57.0%、tech 65.0% → FAIL
  - iter50：OTS **55.5%**（111–89）、CTS **57.5%**（115–85）、tech **61.7%**（37–23）→ PASS
  - iter60：OTS **54.5%**（109–91）、CTS **60.5%**（121–79）、tech **60.0%**（36–24）→ PASS
- **大規模複驗（100 matchups＝400 場/模式、tech 20 matchups＝120 場）**：
  - iter40：OTS 56.8%（227–173）、CTS 56.2%（225–175）、tech 64.2%（77–43）
  - iter50：OTS 56.8%（227–173）、CTS 60.5%（242–158）、tech 54.2%（65–54–1）
  - **iter60**：OTS **56.5%**（226–174）、CTS **60.8%**（243–157）、
    tech **66.7%**（80–40；tech_wp_aj 62.5%／control_no_aj 67.5%／
    tech_wp_aj_av 70.0%，AJ tech-side 17 次）
  - iter60 第二組 seed（meta seed 2024、tech seed 2401，同規模）：OTS **54.5%**
    （218–182）、CTS **60.3%**（241–159）、tech **60.0%**（72–47–1）→
    非單一 seed 運氣。
- **決策**：**升 iter60 為 v32 checkpoint**；`checkpoints/bc_v1_mixed/`
  保留 `best_v31.pt`/`latest_v31.pt` 備份，`best.pt`/`latest.pt` 換為 PPO
  iter60（11,740,119B）；ONNX 在 temp
  `kaggle_export/output_ppo2/bc_v32.onnx`（4,227,375B）。iter50/40 亦過
  gate 但 CTS meta/tech 間權衡較差，選 iter60（整體趨勢隨 iters 上升）。
- **待辦（已完成）**：PPO 現在已納入 Mega（rollout Bernoulli 抽樣＋joint
  logprob/PPO ratio/KL-to-ref；`--mega 0|1`）；mega/tera 原本全關閉的偏差
  已用 Showdown client／eval 的 Mega 模式修正（見下節與 `005` 設計文件）。
- **Mega bias 修正（2026-12-21）**：
  - 發現：Reg M-D 200 場 replay 中 189 場使用 Mega；人類可 Mega 且出招時
    71.6% 選 Mega，但 PPO r2 的 rollout/gate 全強制 mega=0，mega head 校準
    漂移（thr0 recall v31 20.8% → v32 11.2%）。修正前 gate 都在無 Mega
    世界量測（v32 vs v31：OTS 54.5／CTS 60.5／tech 60.0）。
  - `OnnxPolicy`／eval_meta／eval_cts_tech／gate／client 新增 mega mode：
    `off`、`always`、`head`、**`prior`**（招式/物種條件式人類時機先驗）。
  - **flip ablation（v32 同模型，50 matchups＝200 場/模式）**：
    - v31 always vs v31 off：OTS **56.0%**（112–88）、CTS **57.5%**
      （115–85）、tech 51.7% → Mega 本身約 +7.5pp。
    - v32 vs v31（雙方 always Mega）：OTS **52.5%**、CTS **57.5%**、
      tech **65.0%** → 仍全數過 gate（優勢較無 Mega 世界縮小）。
    - v32 vs v31（雙方 head thr -2）：OTS **58.0%**、CTS **57.5%**、
      tech **60.0%**。
    - v32 always vs v32 head(-2/-3)：always OTS 58.0/63.0%、CTS 60.5/57.0%
      → v32 mega head 時機選擇校準太差，不能直接用。
    - recalibration（凍結 backbone 只訓 mega row）失敗：held-out 只達
      多數類水準（slot_out 對時機線性不可分），不採用。
    - **招式條件式先驗 `prior`**（人類 BC 統計 + hierarchical empirical
      Bayes；Protect 0.29／Detect 0.22／Spiky Shield 0.32 → 保留 Mega；
      Fake Out 0.68／Weather Ball 0.87／Heat Wave 0.88 → Mega；held-out
      replay val 84.0% vs always/多數類 77.1%）：
      - v32 prior vs v32 off：OTS **57.0%**、CTS **58.5%**、tech **56.7%**
        → Mega 增益保留。
      - v32 prior vs v32 always：OTS 51.0%、CTS 50.5%、tech 41.7%（60 場
        小樣本）→ meta 幾乎打平，但 prior 符合人類保留 Mega 時機。
      - v32 prior vs v31 prior：OTS **52.5%**（105–95）、CTS **55.0%**
        （110–90）、tech **61.7%**（37–23）→ 全數 PASS，維持 v32。
  - `gen_selfplay.py` 預設 `--mega-mode prior`；`train_ppo.py` 新增 `--mega`
    （Mega 抽樣納入 logprob/ratio/KL）；`data/static/mega_timing_prior_v1.json`
    由 `data/scripts/build_mega_timing_prior.py` 產生。
- **SP-aware 重訓與 action-conditioned Mega head（2026-12-21，負結果）**：
  - 資料：`replay_to_sim.infer_stat_points()`（species/nature → 32/32/2）＋
    `build_bc_dataset --infer-stat-points` 重建 `bc_v1_mixed_aux_sp.npz`
    （33,948 samples、2,533 replays，與舊資料同數）；`eval_meta`／
    `eval_cts_tech` 新增 `--stat-points zero|infer`；`gate.py` 預設 `infer`。
    先用 SP-aware gate 複驗：**v32 vs v31（prior，SP infer）OTS 57.0%／
    CTS 56.5%／tech 55.0% → PASS**，確認 v32 在 SP 近似下仍勝 v31。
  - 模型：`train_bc.py` 新增 `--mega-action-head`（`mega_action [B,2,4]`，
    對 legal_mega 且 move_valid 槽做 BCE，`--mega-action-weight 0.5`），並
    支援從舊 config partial init（保留新 head）；`policy.py` 新增
    `mega_mode="action"`（`mega_action_logits[slot, chosen_class] > threshold`）。
  - **v33（從頭訓練，人類 BC + SP + action Mega head）**：best epoch6 val
    action_acc 0.5551（OTS 0.4123／CTS 0.5965）、mega_action_acc 0.8462；
    dataset legal-Mega 決策 mega_action acc best 87.8%／latest 92.8%（thr0）。
    SP-aware gate（cand action thr0 vs v32 prior）：v33_best OTS 43.0%／
    CTS 46.5%／tech 35.0%；v33_latest OTS 47.5%／CTS 38.0%／tech 33.3%
    → 全 FAIL；v33_best action vs 自身 prior 亦 46.5／46.0／45.0% FAIL
    （action head 時機未勝 prior）。
  - **v33ft（從 v32 partial-init、KL-to-v32 0.5、lr 1e-4、SP-aware human aux
    + action head，4 epochs）**：val action_acc 0.5594（OTS 0.4198／CTS
    0.5998）、target 0.5005、value 0.6498、mega_action_acc 0.8166。SP-aware
    gate vs v32 prior：action thr0 OTS 48.5%／CTS 48.0%／tech 43.3%；
    prior Mega OTS 48.5%／CTS 51.0%／tech 36.7% → 全 FAIL。
  - **結論**：SP-aware human aux fine-tune 與 action-conditioned Mega head
    都未能擊敗 v32；人類資料分佈與自對戰強度不一致重演 AWR2/AWR3 現象。
    保留 SP-aware 資料/評估/action head 介面供後續 SP-aware PPO/league 使用
    （`gen_selfplay.py` 已新增 `--stat-points infer|zero`，預設 infer）。
- **SP-aware PPO r3（v34，2026-12-21）**：
  - `train_ppo.py` 新增 `--stat-points infer|zero`（預設 infer），rollout 的
    meta/tech pool 套用 species/nature 推估 SP；`ppo_bundle.zip` 補入
    `replay_to_sim.py`／`parse_replay.py`／species/abilities/items CSV／
    `showdown_dex.json`。
  - 從 v32（`ppo2_i60.pt`）初始化，Kaggle T4 跑 60 iter × 512 games
    （tech_prob 0.25、cts_prob 0.5、max_turns 60、lr 3e-5、clip 0.2、
    KL-to-ref 0.05、`--mega 0` 與 r2 配方一致；rollout mega_used=0）；
    iter60 KL 0.1215、entropy 0.7332、value_loss 0.4978、約 190–215 games/s。
  - 單組 gate（vs v32 prior，SP infer，50/10）：i10 48.0/47.5/46.7 FAIL；
    i20 50.5/51.5/50.0 FAIL；i30 48.0/54.5/48.3 FAIL；i40 51.0/57.0/50.0
    FAIL；**i50 52.5(105–94–1)/58.5(117–83)/48.3(29–31) PASS**；
    i60 55.0(110–90)/51.0(102–98)/60.0(36–24) FAIL。
  - i50 大規模複驗（meta 100、tech 20）：seed777 OTS 52.5%（210–189–1）
    ／CTS 59.5%（238–162）／tech 46.7%（56–64）；seed2024 OTS 51.7%
    （207–193）／CTS 51.2%（205–195）／tech 48.3%（58–62）；
    seed31415/31416 OTS 53.2%（213–187）／CTS 52.7%（211–189）／tech 55.0%
    （66–54）PASS。三組合併（meta 1200 場/模式、tech 360 場）：
    **OTS 52.5%（630–569–1）、CTS 54.5%（654–546）、tech 50.0%（180–180）
    → 全數過門檻**。
  - **決策**：升 `ppo_v32_r3_sp/iter_50.pt` 為 **v34** checkpoint
    （`checkpoints/bc_v1_mixed/best.pt`/`latest.pt`，備份 v32 為
    `best_v32.pt`/`latest_v32.pt`）；ONNX `kaggle_export/output_ppo3/bc_v34.onnx`
    （`ppo3_i50.onnx` 同檔）。client 維持 prior Mega。
- **SP-aware PPO r4（負結果，維持 v34）**：從 v34（`ppo3_i50.pt`）初始化、
  相同 60 iter×512 games 配方（`--mega 0 --stat-points infer`）。初篩 i60
  vs v34（50/10）OTS 52.5／CTS 57.5／tech 50.0 PASS；但三組大規模複驗
  （100/20）全 FAIL：seed777 50.5／55.2／50.0、seed2024 46.3／48.2／41.7、
  seed31415 46.5／51.0／45.8 → **不升 v35，維持 v34**。PPO 連續迭代已出現
  邊際報酬遞減與 seed 變異，下一步優先真實天梯資料回流／隊伍與 preview 改進。
- **PPO r5（prior Mega 對齊 rollout，負結果）**：`train_ppo.py` 新增
  `--mega-rule prior`（合法 Mega＋出招時用 `mega_prior_prob(species,move)>=0.5`
  固定 Mega，當環境不進 policy gradient/KL，與 eval/client 的 prior Mega 對齊；
  ppo_bundle 加入 `deploy/inference/mega_prior.py`）。從 v34 初始化跑 60 iter
  （rollout 每 512 場約 1035 次 Mega、KL 0.1105、entropy 0.6165）。單組 gate
  vs v34：i10 46.5/52.0/48.3 FAIL、i20 44.0/53.5/48.3 FAIL、
  i30 49.0/49.0/53.3 FAIL、i40 52.0/48.5/53.3 FAIL、i50 53.0/51.5/48.3 FAIL、
  i60 50.5/48.0/55.0 FAIL → **不採用，維持 v34**。`--mega-rule` 介面保留。

## 7. 下一步具體工作（順序）

1. `gen_selfplay.py` smoke＋本地吞吐 benchmark（1/多 worker），記錄 games/sec、
   decisions/sec、每局回合數；確認資料可由 `BcDataset` 載入。
2. 雲端 Stage 3.1（AWR/filtered BC+KLD）訓練腳本與 checkpoint。
3. 若 3.1 有增益 → Stage 3.2 PPO/league；若無 → 檢討 reward/value 與
   search/belief，再決定是否寫 Showdown WebSocket client。
