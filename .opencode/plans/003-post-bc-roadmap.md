# 003 — Post-BC 計畫：合理算力下的高勝率、檢討與組隊／配點工具

> 狀態：2026-12-21 規劃（BC baseline 已上 Kaggle；本檔為條件式路線圖，交付後更新狀態行）
> 權威：本檔管「接下來做什麼、為什麼、何時停」；行為真相在程式碼與 Showdown Oracle，
> 進度真相在 `docs/WORKLOG.md`，C 引擎契約見 `.okf/map-sim-engine.md`。

## 0. 產品目標與設計原則

**唯一產品目標（使用者要求）**：
1. 在**合理算力**下達到足夠高的對戰勝率（本地推理／分析不吃 GPU，訓練用免費 Kaggle；Phase 3 才評估小額 Vast.ai）。
2. 能**協助檢討**：給定 replay 或對局，指出關鍵回合、失誤、替代動作與勝率／傷害／速度線原因。
3. 能**協助組隊與配點**：依核心寶可夢、環境隊伍池與使用者偏好，產出隊友組合、EV／性格（配點）建議與對局 matchup 報告。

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
- 資料：第三批 crawl 後 902 場可解析（711 CTS + 191 OTS、6182 回合）→ `bc_npz_v1`
  12176 樣本（OTS 2562／CTS 9614），accepted 895、turns 6088/6182（98.5%）。
- BC：Entity-Transformer 0.91M 參數，Kaggle T4 跑通 smoke→resume→1740 steps（902 場／12176 樣本）；
  最佳 epoch 4：val loss 1.8642、val action_acc 0.5943（CTS 0.6734／OTS 0.2680，val_n 224/940、value_acc 0.6143）；
  後期 val loss 回升（2.065）仍過擬合，以 `best.pt` 為準。
- 進行中：Phase 2.5 資料已達 902 場 gate；下一步 Phase 2.6 ONNX 匯出／檢討／組隊工具（可再視需要擴資料與 regularize）。
- 尚未有：ONNX 匯出／推理端、檢討工具、組隊／配點工具、搜尋層、自我對弈。

## 2. Phase 2.5：資料擴增與 BC 穩定化（最高優先）

**目的**：先讓 BC 模型有足夠覆蓋與穩定胜率；沒有好的先驗，搜尋只會放大錯誤。

- 資料擴增：
  - 以 `crawl_replays.py` 增量抓 Reg M-D（CTS 為主）與 bo3／OTS 少量；目標累積 **800–1500 場**
    有效軌跡（優先提高 OTS 場次，讓 OTS 驗證不只有 52 樣本）。
  - 每次重建資料集記錄：games / accepted / turns / reveal stats / unsupported / 近似清單。
  - 新增資料品質檢查腳本（或現有 builder stats）：合法動作率、每場回合覆蓋率、模式分布、
    team/species 覆蓋、重複 replay 去重。
  - Ditto／Transform 子代理完成 → c-sim-verifier 複驗 → 移除 `replay_to_sim` 的 unsupported
    防呆並補 CTS/OTS 測試；若 C 實作暫不完整則維持防呆。
- 訓練與模型（不先加複雜架構）：
  - 用同一超參數（batch 128、epochs 20–40、lr 3e-4、warmup 上限 10%、cosine 5% floor）
    以 `best.pt` 早停；視 val loss 再調 dropout / weight decay。
  - 持續輸出整體與 `ots_*`/`cts_*` 分模式指標；必要時改 replay 分層切分（至少各留 OTS 場次）。
  - 監控 overfitting、value 校準（win log loss）、mega/tera 稀疏正例（必要時 pos_weight）。
- 驗收 gate：資料量達標、BC 在 OTS/CTS val 都穩定、以本地推理對簡單基準（隨機／啟發式／自我）
  可重現評測流程。**未達 gate 不進 Phase 3 自我對弈。**

## 3. Phase 2.6：可用的檢討與組隊／配點工具（與 Phase 2.5 並行，優先交付使用者價值）

### 3.1 本地推理與 ONNX 匯出
- 將 `best.pt` 匯出 ONNX（`deploy/onnx/`），固定 obs schema 1（ids 234／floats 336）與
  `OBS_SCHEMA_VERSION` custom metadata；`sim.encode` 為特徵唯一來源，避免訓練／部署漂移。
- 本地推理端先做 Python（onnxruntime CPU）CLI，之後需要更低延遲再包 C／C++；
  輸出每槽 action/target/mega/tera 機率與 value（勝率），全程套 `sim.legal_actions` 遮罩。
- 單位測試：同一 `BattleState` 經 C encode → PyTorch 模型與 ONNX 推論輸出在容差內一致。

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
