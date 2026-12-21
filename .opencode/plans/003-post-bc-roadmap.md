# 003 — Post-BC 計畫：合理算力下的高勝率、檢討與組隊／配點工具

> 狀態：2026-12-21 規劃（BC baseline 已上 Kaggle；本檔為條件式路線圖，交付後更新狀態行）
> 權威：本檔管「接下來做什麼、為什麼、何時停」；行為真相在程式碼與 Showdown Oracle，
> 進度真相在 `docs/WORKLOG.md`，C 引擎契約見 `.okf/map-sim-engine.md`。

## 0. 產品目標與設計原則

**唯一產品目標（使用者要求）**：
1. 在**合理算力**下達到足夠高的對戰勝率（本地推理／分析不吃 GPU，訓練用免費 Kaggle；Phase 3 才評估小額 Vast.ai）。
2. 能**協助檢討**：給定 replay 或對局，指出關鍵回合、失誤、替代動作與勝率／傷害／速度線原因。
3. 能**協助組隊與配點**：依核心寶可夢、環境隊伍池與使用者偏好，產出隊友組合、EV／性格（配點）建議與對局 matchup 報告。

**優先序（2026-12-21 使用者確認）**：
- **先全力完善模型**（資料擴增、BC 訓練／正則化／模式差異與評估），不先做使用者工具。
- **工具延後**：ONNX 匯出／本地推理、Replay 檢討、組隊／配點工具只在中間「等資料爬取或等 GPU 執行」的空檔再開發；除非模型需要，不先花主線時間。
- **模型完善 gate**：OTS/CTS 分模式表現穩定大幅提升（不再只有 CTS 高、OTS 0.27），有可重現胜率評估且不明顯過擬合後，才進工具與進階搜尋。

**設計原則（避免過度工程）**：
- **精確規則先行**：合法性／傷害／速度線／狀態一律由 C 模擬器精確算；不用蒙地卡羅做「動作前過濾」。
- **先度量再加演算法**：每個新演算法（搜尋、belief、自我對弈）都必須有可量化胜率或檢討品質增益；無增益就不加入主線。
- **合理算力預算**（初始目標，之後依實測調整）：
  - 本地單回合推理：CPU 單核 < 1–2 秒（含可選淺層搜尋）；
  - 單場 replay 檢討報告：< 5–10 秒；
  - 單一隊伍評估（vs meta pool 數千場 C rollout）：數分鐘內（OpenMP 多核）；
  - 訓練：Kaggle 免費 GPU 單次 < 2–4 小時；不做本機訓練（鐵則 #2）。
- **不做沒有必要的東西**：見 §7「明確暫緩」；先完成 BC＋工具閉環，再視證據加搜尋／自我對弈。

## 1. 現況 Baseline（2026-12-21 更新）

- C 模擬器：M3e 效果層＋M3f Transform／Imposter＋M4 ABI／bindings／encode（obs schema 1）；
  `sim.legal_actions` 精確遮罩；c-sim-verifier 複驗通過（MonState 128B／BattleState 1632B、
  rollout 指紋 `0x6A1B5E42`）。
- 資料：第四批 crawl 後 **1,600 場可解析（1,197 CTS + 403 OTS、10,941 回合）** →
  `bc_npz_v1` **21,404 樣本（CTS 15,920／OTS 5,484）**，accepted 1,588、
  turns 10,702/10,941（97.8%）、合法動作 34,337/34,341。
- BC 實驗（18,648 樣本 canonical＋分層 val）：fixed-slot baseline v5 val loss 1.9231／
  acc 0.5023（CTS 0.5408／OTS 0.2796）；`--mode-embed --ots-repeat 2` v6 無改善；
  `--pointer-head` v7 val loss 1.8750、acc 0.5334（CTS 0.5732／OTS 0.3033）有效。
- BC 實驗（21,404 樣本）：v8 pointer val loss 1.9261／acc 0.5089（CTS 0.5818／OTS 0.3175）；
  v9 pointer+mode-embed+OTS×2 val loss 1.9029／acc 0.5187（CTS 0.5888／OTS 0.3348）；
  v10 v9+dropout0.2+wd0.03 val loss **1.8921**／acc 0.5119（CTS 0.5781／OTS **0.3380**），
  後期 val loss 1.967（正則化減緩過擬合）。目前最佳 baseline＝v10 設定。
- 最新資料（2026-12-21 第五批）：raw **1,900 場（1,485 CTS + 415 OTS）** → 25,262 樣本
  （CTS 19,610／OTS 5,652），accepted 1,886、turns 12,631/12,891（98.0%）。
  v11（pointer+mode+OTS×2+dropout0.2+wd0.03，d128/3L）best epoch5 val loss 1.9129、
  acc 0.5169（CTS 0.5702／OTS **0.3423**）、value_acc 0.5879；v12 加大模型未優於 v11。
- 最小胜率評估已打通（ONNX 匯出＋本機 C sim/onnxruntime）：v11 vs 合法隨機 baseline
  60/60 全勝（sanity）；h2h 小樣本 v11 對 v10 55%（33–27）、對 v12 60%（36–24），
  與 val 方向一致。錯誤分析顯示 switch_acc 極低（v11 OTS 0.8%／CTS 12.5%）、
  預測 switch 僅 2%；v13 改 pointer switch 用 encoder 後 ally tokens（val loss 1.9112／
  OTS acc 0.3444、switch OTS acc 0.074，h2h vs v11 持平）；v14 switch MLP＋
  switch_weight 2.0 反而變差（val loss 2.0043、acc 0.4988），不採用。
- **有效模式（2026-12-21）：pointer head 加入靜態招式特徵＋複合攻擊力**：
  v16（move type/power/priority/category/accuracy＋屬性相剋）val loss 1.8737、
  acc 0.5426（CTS 0.5996／OTS 0.3557）；v17 加 `base_power×STAB×天氣/場地×相剋`
  proxy → val loss **1.8497**、acc **0.5481**（CTS 0.5964／OTS **0.3899**）、
  value_acc 0.6229；v18 目標感知傷害/HP/overkill/命中率特徵未再提升（val loss
  1.8454、acc 0.5467，已回退）；v19 move semantics 73 維亦未提升（val loss
  1.8677，已移除）。
- **資料擴增（2026-12-21 第六批）**：raw **2,400 場（1,950 CTS + 450 OTS）** →
  `bc_npz_v1` **32,038 樣本（CTS 25,892／OTS 6,146）**，accepted 2,386、
  turns 16,019/16,334（98.1%）、reveal unknown 0／conflicts 2／overflow 6。
  **v20（v17 設定＋新資料集）**：best epoch3 val loss **1.8240**、acc **0.5581**
  （CTS 0.5946／OTS 0.3856）、value_acc 0.6141；後期 acc 0.581（CTS 0.618／
  OTS 0.406）但 val loss 回升（overfit）。
  **v21（v20＋`--factorized-head --switch-features`）**：best epoch9 action_loss
  1.0845、action_acc **0.5662**（CTS **0.6015**／OTS **0.3991**）、target_acc
  0.4941、value_acc **0.6232**；switch recall **0.231**／precision **0.566**
  （OTS recall 0.180／CTS 0.241；v20 幾乎不輸出 switch），後期 epoch13 acc
  0.571／recall 0.278。目前最佳 checkpoint＝v21；專案 val loss 含 gate/aux
  項不能與 v20 直接比。v21 ONNX val：OTS switch acc 0.146（v17 0.066）、
  CTS 0.185（v17 0.159），預測 switch 4.6%（真實 11.6%）；h2h v21 vs v17
  固定兩隊 greedy 各 40 場皆 20–20（尚分不出強度差異）。消融：v22 僅
  switch-features 最佳 acc 0.5605（OTS 0.3968）／switch recall 0.134、
  precision 0.856；v23 僅 factorized 最佳 acc 0.5587／switch recall 0.219、
  precision 0.508；兩者合用 v21 最佳（acc 0.5662／recall 0.231）。下一輪：
  switch 召回率仍低（預測 4.7% vs 真實 11.6%）；meta 池評估（446 隊 OTS
  showteam）v21 vs v17：OTS 60%／CTS 51%，bias 消融無顯著效果。
- **第七批資料（2026-12-21 bo3 crawl）**：raw **2,548 場（1,950 CTS＋598 OTS）**
  → `bc_npz_v1` **33,948 樣本（CTS 25,892／OTS 8,056）**；`--obs-mode both`
  增廣版 42,004 樣本（CTS 33,948／OTS 8,056）。**v24（`--ots-repeat 3`）**：
  best epoch11 acc 0.5589（OTS 0.3574）、action_loss 1.1079 → 負結果，維持
  repeat 2。v25（v21 設定＋33,948 新資料集）：best epoch7 acc 0.5516（新 val
  OTS 0.3959），乾淨 held-out 新 OTS 15 場 v21 0.4221→v25 0.4545，但 meta
  池 h2h v25 vs v21 OTS 52%／CTS 43% → 未優於 v21，不更換。v26（`both`
  42,004 增廣）：acc 0.5176 → 有害，不採用。
- **精確傷害/命中特徵（C `sim_damage_preview`，v27）**：新增唯讀 C API
  （16 段傷害/多擊期望/有效命中率；c-sim-verifier PASS，吞吐 8T 58,824 場/秒）
  + bindings `move_damage_features` + dataset `move_damage[N,2,4,2,5]`
  （OTS 計算、CTS 全 0）+ `--damage-features`。v27（33,948 樣本）：best epoch5
  acc 0.5555（CTS 0.5958／**OTS 0.4165**，v25 同 val OTS 0.3959）、action_loss
  1.1110（v25 1.1166）；meta 池 50 matchups v27 vs v21：**OTS 56.5%（113–87）**、
  CTS 50.5%（101–99）；v27 vs v25：OTS 51%／CTS 60%。**目前最佳 checkpoint＝
  v27**。
- **Phase 3 淺層搜尋首個有效模式（2026-12-21）**：1-ply 目標重排（OTS）——
  以 C `sim_damage_preview` 算每個顯式目標招候選的 `hit×min(dmg/hp,1)
  +0.25×guaranteed_KO −0.10×overkill 飽和`，與模型 `target_logits` 混合
  （`target_logit + W×damage_score`）重排目標。同模型 v27 對照（OTS meta 池
  50 matchups＝200 場）：W=0.25→63.0%、W=0.5→58.5%、W=1.0→**66.5%**
  （seed 401；seed 402 另驗 59.5%，兩 seed 合計 252/400＝**63.0%**）；
  純 damage 僅 22%（棄用）。推薦 blend W=1.0，已加入 `deploy/eval/eval_meta.py`
  （`--a-target-mode blend --a-damage-weight 1.0`）；待移植到正式推論端。
  move 候選重排 ablation（`--a-action-weight` 0.05/0.1/0.2/0.5）：51/47/53/49%
  → 無增益（v27 damage features 已涵蓋），維持 action weight 0。
  **統一 obs_blend（只依 encode 可見觀測，OTS/CTS 通用）**：`--target-mode
  obs_blend --damage-weight 1.0`，同模型 v27 對照 50 matchups（200 場）：
  **CTS 61.0%（122–78）**、**OTS 65.0%（130–70）**；25 matchups 初測 CTS 59%／
  OTS 66% → 推薦 OTS/CTS 統一目標重排，無洩漏、不依賴 C state。下一輪：
  正式推論模組移植（deploy/inference）、聯合動作搜尋、檢討／組隊工具；
  Phase 2.6 工具延後。
- **CTS 團隊條件招式先驗實驗（v28/v29，負結果，2026-12-21）**：依使用者
  指出的 CTS tech 現象（OTS 公開隊伍表下 Weakness Policy/Aqua Jet 等資訊差
  套路較少；現有 CTS 統計 Primarina Aqua Jet 與 Armarouge 同隊 reveal 率
  16.1% vs 整體 1.4%），建 `cts_move_prior_v1.json`（CTS reveal + 低權重
  OTS fallback）並加 `foe_prior [2,28]` 特徵。v28 val acc 0.5531，但 meta
  池 CTS 44.5%／OTS 46.5%；v29（CTS-only mask＋小初始化）CTS 41.0%／OTS
  50.5% → 皆未勝 v27，**不採用**。教訓：censored reveal 統計＋13k pair
  delta 噪音大；未來若重試 CTS belief，應做 PU auxiliary target／在搜尋層
  用粒子 belief，並建立含 tech 的 CTS 專屬評估池，不再把先驗直接注入 token。
  **目前 checkpoint＝v30 + obs_blend W=1.0**（v30 細節見下）。
- **CTS 評估＋belief＋搜尋循環（2026-12-21，1~3）**：
  1. CTS tech 評估池 `data/static/cts_tech_teams_v1.json`（tech_wp_aj／
     control_no_aj／tech_wp_aj_av）＋ `deploy/eval/eval_cts_tech.py`（每
     scenario 胜率與 Aqua Jet 使用計數）。
  2. PU auxiliary move head（`--aux-move-head`，128 詞彙
     `cts_move_vocab_v1.json`；OTS showteam 完整標籤、CTS reveal 正例 +
     neg weight 0.05）：v30 best epoch5 acc **0.5579**（CTS 0.5977／OTS
     0.4206）、target 0.4959、value 0.5991、aux top5 hit **0.840**（CTS
     0.803；後期 0.898）；針對性 Primarina active＋Armarouge 同隊的 Aqua Jet
     預測機率 0.1625 vs 無 Armarouge 0.1047（+0.058，訊號弱但存在；top5 0/16）。
     meta 池 50 matchups（200 場/模式）v30 vs v27：CTS 50.5%、OTS 50.5% →
     持平。**adopt v30 為 checkpoint**（val 小升＋aux 診斷輸出，預設仍用
     obs_blend；ONNX 第 6 輸出 `foe_move` 僅診斷／未來 belief 用）。
  3. 1-ply 聯合動作＋C sim step＋value head 搜尋（`eval_joint_search.py`）：
     無正則化 33–41% 明顯有害；prior-weight 0.15 三 seed 合計 53%（無增益）
     → 不採用，維持 obs_blend。
- 尚未有：ONNX 匯出正式化、檢討工具、組隊／配點工具、搜尋層、自我對弈。

## 2. Phase 2.5：模型完善（最高優先；全力進行）

**目的**：先讓 BC 模型有足夠覆蓋、正則化與可重現胜率評估；沒有好的先驗，搜尋只會放大錯誤。
**現況（2026-12-21）**：902 場／12176 樣本，best epoch 4 val loss 1.8642、val action_acc 0.5943
（CTS 0.6734／OTS 0.2680），後期過擬合；OTS 明顯落後、仍缺胜率評估。

- **資料擴增與品質**：
  - 以 `crawl_replays.py` 增量抓 Reg M-D／bo3；目標累積 **1500+ 場**有效軌跡（優先提高 OTS
    場次與高分段 replay 覆蓋）。
  - 每次重建記錄 games/accepted/turns/reveal stats/legal action rate/重複去重/模式分布；
    針對 new-data stop reasons（Illusion、Encore、Struggle、replace_apply rc）優先修可修者。
  - Ditto／Transform 已整合（M3f）；持續注意 C 引擎未支援機制對軌跡品質影響。
- **模型診斷與實驗（依序做最小 ablations，以分模式 val 指標＋胜率評估為準）**：
  1. **OTS/CTS 差距診斷**：統計兩模式 action 分布、合法遮罩大小、turn 長度與模型混淆；
     檢查是否因模式樣本不平衡（OTS ~21%）、觀測分布差異（OTS 對手全透明 vs CTS 遮罩）
     或驗證集抽樣造成。候選修法：模式條件輸入（不變更 obs schema，可將 is_ots 作額外
     global token 輸入或 mode embedding；需更新資料集/checkpoint 版本）、OTS 過採樣/
     分模式 loss 加權、或分模式 adapter（LoRA 後置）。
  2. **驗證集分層**：train/val 依模式分層切分，確保兩模式 val 有足夠樣本與穩定指標。
  3. **正則化／超參數**：dropout 0.1→0.15–0.2、weight_decay 0.01→0.03–0.05、
     epochs 6–10（或 early stop）避免後期過擬合；label smoothing 小範圍 ablation；
     batch/lr 微調；模型容量是否過大（0.9M 對 12k 樣本）。
  4. **輔助任務（有增益才加）**：隱藏對手配置（道具/特性/太保/招式）或速度線/擊殺線輔助預測、
     mega/tera 稀疏正例 pos_weight、value 校準（win log loss）。
  5. **胜率評估**：建立可重現的輕量評估（C 模擬器 vs 基準 policy：合法隨機／啟發式／
     目前 BC；必要時才做最小 ONNX/PyTorch 本地推理）——不能只看 action_acc。
- **驗收 gate**：資料量達標、OTS/CTS val 都穩定改善、無明顯過擬合、可重現胜率評估流程。
  **未達 gate 不進 Phase 3 自我對弈，也不先做完整使用者工具。**

## 3. Phase 2.6：使用者工具（延後；只在等資料／等 GPU 的空檔開發）

> 依 2026-12-21 使用者指示：模型完善優先；本節為空檔填充工作，不佔主線。
> 先做最小可用 CLI，等功能與模型穩定後再擴充。

### 3.1 本地推理與 ONNX 匯出
- 將 `best.pt` 匯出 ONNX（`deploy/onnx/`），固定 obs schema 1（ids 234／floats 336）與
  `OBS_SCHEMA_VERSION` custom metadata；`sim.encode` 為特徵唯一來源，避免訓練／部署漂移。
- 本地推理端先做 Python（onnxruntime CPU）CLI，之後需要更低延遲再包 C／C++；
  輸出每槽 action/target/mega/tera 機率與 value（勝率），全程套 `sim.legal_actions` 遮罩。
- 單位測試：同一 `BattleState` 經 C encode → PyTorch 模型與 ONNX 推論輸出在容差內一致。
- ⚠️ 例外：若模型完善階段需要本地推論來量測胜率，可先做**評估用最小載入器**；完整使用端
  工具仍等模型穩定後再做。

### 3.2 對局檢討工具（Replay Review，`deploy/analyze/`）
- 輸入：Showdown replay log（或使用者存檔）→ `parse_replay` → `replay_to_sim(resync=True)` 取得
  每回合 `state_before` → 模型輸出與實際動作比對。
- 每回合指標：
  - 模型對實際動作的 log-prob／排名、前 k 個替代動作與其機率差；
  - value 變化（實際動作後模擬 value vs 模型預期）、明顯失誤（低機率＋高價差）標記；
  - Exact 計算輔助：C 模擬器算傷害區間（16 段）、擊倒線、速度線（含天氣／場地／優先度／
    Trick Room）、狀態與道具影響；不靠神經網路猜數字。
  - CTS 模式額外標注「未揭露欄位為近似」，避免把資訊不足誤判成失誤。
- 輸出：Markdown／JSON 報告（每回合摘要、關鍵回合 top-N、可行替代動作、數值原因），
  先 CLI 後再做前端；用於玩家檢討與我們 debug 模型。
- 驗收：能對真實高分段 replay 產生可讀報告，且能穩定標出設定好的已知失誤案例。

### 3.3 組隊與配點建議（Team Builder，`deploy/teambuilder/`）
- 資料：高分段 OTS showteam 隊伍池（CTS 只取已揭露近似，不當精確配置）；使用者指定 1–2 隻核心。
- 功能分層（由便宜到貴）：
  1. **Meta 統計與覆蓋檢查**：屬性弱點／抗性矩陣、速度線分布、常見道具／招式；輸出組隊缺口。
  2. **候選隊伍評估**：以 C 模擬器對 benchmark meta 隊伍池跑數千場 rollout，估勝率與單場 matchup
     矩陣（OpenMP 並行，固定 seed 可重現）。
  3. **配點／性格建議**：以使用者隊友配置為基礎，對 EV／性格做座標下降或小規模基因演算法搜索，
     目標函數＝對 meta pool 勝率＋關鍵傷害／耐久門檻（例如確一、確耐、快過特定速度線），用 C
     精確傷害與能力值實算評估；輸出前 3–5 組差異化的合法配點（總點數上限 66／單項 32）。
- 算力：單隊評估先跑 1000–3000 場／候選，限制搜索評估次數與時間上限；不使用 GPU。
- 驗收：能針對指定核心產出可讀的隊伍報告（弱點、推薦隊友、配點與理由），並由 C 模擬器重現勝率。

## 4. Phase 3：搜尋與自我對弈（條件式；有量測增益才加）

- **淺層精確搜尋（先做，成本低）**：
  - 模型輸出 top-k 聯合動作候選，C 模擬器精算 1 回合（必要時 2 回合）結果；
  - 傷害亂數 16 段直接列舉（比蒙地卡羅更準、零抽樣變異）；同時動作猜拳以小型矩陣賽局求解
    （fictitious play／regret matching）得近似混合策略，避免被剝削；
  - 以 ablation 比較「純 BC」vs「BC＋1-ply 搜尋」胜率與單回合延遲，有明確增益才列為預設。
- **CTS 信念推理（條件式）**：若 CTS 與 OTS 胜率差距大，才加 belief particle filter（從 meta
  配置池抽 K 個一致世界平均）；不做動作前蒙地卡羅剪枝。
- **NFSP／PSRO 自我對弈（Phase 3 後段）**：等 BC＋工具穩定、資料／模擬吞吐可支撐，再用 Vast.ai
  小額 5–10 USD、限額 API Key、任務後 destroy instance；產出更強策略與混合均衡。LoRA 等換賽季
  或需要分模式特化時再啟用，不先做。

## 5. 評估與顯示指標（所有階段共用）

- BC／RL 模型：val loss、action/target/mega/tera/value 指標、分 OTS/CTS 指標。
- 對戰強度：本地自訂 benchmark pool 勝率＋模擬延遲；之後 Showdown 天梯實測 rating（先求穩定
  高於 baseline，再衝 Top 500；每次改動記錄前後差異）。
- 檢討工具：報告可讀性、關鍵失誤命中率、使用者檢查時間。
- 組隊工具：建議隊伍對 meta pool 勝率、配點門檻達成率、計算時間。
- 每個里程碑更新 `docs/WORKLOG.md` 與必要 OKF map；本計畫狀態行同步。

## 6. 檔案／模組地圖（預計）

| 區域 | 檔案（新增/既有） | 用途 |
|---|---|---|
| C 模擬器 | `sim/`（Ditto 實作中） | 精確規則、傷害、速度、搜尋 rollout |
| 資料 | `data/scripts/crawl_replays.py`、`parse_replay.py`、`replay_to_sim.py`、`build_bc_dataset.py` | 擴增、重建、品質檢查 |
| 訓練 | `training/bc/train_bc.py`、`training/bc/README.md` | BC 續訓、checkpoint、分模式指標 |
| ONNX／推理 | `deploy/onnx/`、`deploy/inference/`（新） | 匯出、本地推論、top-k 策略 |
| 檢討工具 | `deploy/analyze/`（新） | replay 檢討 Markdown/JSON 報告 |
| 組隊工具 | `deploy/teambuilder/`（新） | meta 池、matchup、EV/性格搜索 |
| 搜尋層 | `deploy/expectimax/`（Phase 3 條件式） | 1–2 ply Expectimax／矩陣賽局 |

## 7. 明確暫緩／不做（避免無謂複雜度）

- ❌ 模型前用蒙地卡羅過濾合法動作（規則合法性用 `sim.legal_actions` 精確遮罩即可）。
- ❌ 一開始就做深層 MCTS／完整 belief-state POMDP（先驗 BC＋淺層精確搜尋，無增益就不加）。
- ❌ 在 BC 資料量不足時投入大量 Vast.ai 自我對弈燒錢（先 Kaggle 免費資料／BC）。
- ❌ 先做網頁 UI、LoRA、完整 ONNX 量化到 INT8（等 CLI 工具與模型有效益再做）。
- ❌ 為少數未支援機制硬造假資料；不支援者明確標記並在 C 引擎補齊或略過。

## 8. 待決策／開放問題

- OTS 高分段配置池來源：bo3／OTS replay 不足時，是否額外接入公開賽事隊伍表或手動匯入。
- 檢討工具的「失誤」門檻與可讀性格式，先以自身 replay 試用再迭代。
- 配點搜索的目標函數權重（勝率 vs 傷害門檻）與計算上限，依實際 CPU 吞吐校正。
