# 寶可夢 VGC (Reg M-D) AI 開發與訓練完整藍圖

> 本檔為「VGC AI 開發架構與訓練藍圖.docx」之 Markdown 版本，供開發時快速查閱。

## 1. 專案核心目標

- **實戰強度達標：** 具備打上 Pokémon Showdown VGC 開表（OTS）BO3 與關表（CTS）BO1 天梯 Top 500（約 1850–1950+ Elo）的競技水準。
- **抗剝削與防猜拳（Nash Equilibrium）：** 在「守住、太晶化/Mega 進化、集火目標」等高頻率同時行動博弈中，輸出近似納許均衡的混合機率分佈（Mixed Strategy），避免執行單一固定套路而被對手讀穿。
- **自適應組隊與核心構築：** 除能熟練操作各大賽事上位隊伍外，亦能針對使用者指定的特定寶可夢（包含冷門或反主流核心），自動評估環境弱點並產出高勝率完整 6 隻配置與努力值（EVs）分配。
- **跨賽季與多規則熱插拔（Policy LoRA）：** 透過凍結底座模型（Base Model）搭配輕量 LoRA 權重，無痛切換不同賽季規則（如 Reg M-C → Reg M-D）與賽制（BO1 CTS vs. BO3 OTS）。

## 2. 系統雙引擎架構

### 2.1 底層高速模擬引擎（C 語言無頭模擬器）

- **開發語言：** 使用 C 語言撰寫純無頭（Headless）雙打對戰模擬器，編譯為動態連結庫（.so / .dll）供 Python 呼叫，並支援 OpenMP 多執行緒並行，將單機模擬吞吐量拉高至每秒數千至上萬場。
- **狀態編碼（Entity-Transformer + 全圖鑑預留制）：**
  - 採用 Entity-Transformer 架構，將場地狀態作為 Global Token，雙方各 6 隻寶可夢編碼為獨立的 Entity Token 輸入 Attention 層。
  - **跨賽季擴充鐵則：** 絕不使用「當前賽季限定編號」的 One-Hot 編碼。所有寶可夢、招式、特性、道具的 ID 映射表直接涵蓋完整官方資料庫（未開放項目以 Mask 屏蔽），並結合數值屬性特徵（實際能力值、屬性、威力、優先度、效果標籤等），確保未來官方解禁新寶可夢或道具時，神經網路輸入維度完全不變。

### 2.2 引擎一：對戰決策引擎（Battle Engine）

- **訓練演算法（解決猜拳與不完全資訊）：**
  - **冷啟動（Behavior Cloning, BC）：** 爬取當前賽季 Showdown 高分段 Replay 與官方公開配置表（OTS）進行監督式學習，快速掌握主流隊伍操作邏輯。
  - **近似納許均衡訓練：** 採用 NFSP（Neural Fictitious Self-Play）或 PSRO（Policy-Space Response Oracles）搭配自我對弈（Self-Play），讓網路輸出聯合動作（Joint Action）的機率分佈並依機率採樣，防止策略收斂為易被針對的決定性套路。
  - **資訊不對稱遮罩（Information Asymmetry Dropout）：** 訓練時 50% 對局提供完整 OTS，50% 隱藏對手道具與部分招式（模擬 CTS），並強制模型在輔助任務中預測隱藏道具、速度線與努力值區間（結合環境統計先驗機率）。
  - **BO3 跨局記憶：** 在 BO3 第二、三局引入第一局揭露的對手資訊與開局習慣（Cross-game Context Vector），強化選角階段（Team Preview）的 6 選 4 針對性。
- **混合推理（Hybrid Inference）：**
  - 神經網路提供策略先驗機率與局面勝率評估，推理階段掛載 1–2 回合深度受限的 Expectimax / MCTS 搜尋，精算傷害亂數、速度線變化與狀態異常，杜絕斬殺線計算失誤。

### 2.3 引擎二：組隊與環境評估引擎（Teambuilding Engine）

- **演化演算法（Evolutionary Algorithm / GA）：**
  - **鎖定核心與弱點解析：** 固定使用者指定的 1–2 隻核心寶可夢，分析屬性盲點與速度線需求（順風、戲法空間或聯防）。
  - **種群生成與變異：** 從高分段配置池抽樣生成多組剩餘隊友組合（每代約 20–50 支隊伍）。
  - **高強度模擬篩選：** 交由訓練好的對戰引擎在 C 模擬器中與「當前賽季主流 Meta 隊伍測試集（Benchmark Pool）」進行數萬場快速模擬對戰，依據勝率淘汰弱勢組合並進行交叉變異（Crossover & Mutation），輸出最佳 6 隻配置與努力值微調建議。

## 3. 跨賽季與多規則 LoRA 架構（Policy LoRA）

- **掛載位置：** 同時在 Entity-Transformer 的 Self-Attention 層、MLP 前饋層（記憶新環境傷害閾值與抗性判定）以及 Policy/Value 輸出頭掛載低秩適應矩陣（rank = 4 ~ 16）。
- **微調成本優勢：** 換賽季時凍結底座權重，僅需針對新規則（如 Reg M-D 新增的 24 隻寶可夢、新 Mega 進化與解禁道具）在雲端微調數小時，更新 0.5%～5% 參數即可完成適應，且能避免災難性遺忘。
- **零延遲本地部署：** 雲端微調完成後，執行 merge_and_unload() 將 LoRA 權重合併回底座矩陣再匯出為 .onnx 檔案。本地端依據對戰規則直接載入對應的 .onnx（例如 reg_md_ots.onnx、reg_md_cts.onnx），推理計算量與無 LoRA 完全相同，零額外延遲。

## 4. 硬體評估與雲端算力配置

### 4.1 本機終端：Lenovo Yoga Slim 7i Pro（無獨顯版本）

- **定位：** Vibe Coding 開發指揮中心、C 模擬器編譯測試、實戰 Showdown 推理與輕量組隊演算。
- **效能評估：**
  - **實戰推理：** 匯出 ONNX（開啟 INT8/FP16 量化）並透過 C + ONNX Runtime 執行，單次推理約 2～8 毫秒。在每回合 45 秒限制內，可在 1.5 秒內平行模擬 100–200 種猜拳與信念分支，完全勝任 Top 500 強度推理。
  - **本地輕量組隊：** 透過 C + OpenMP 多執行緒，每秒可跑上千場純模擬，約 10–20 分鐘可完成一輪 1 萬場的輕量演化組隊測試。
- **注意事項：** 因輕薄本散熱限制，**嚴禁在本機進行神經網路訓練**。

### 4.2 雲端訓練算力策略

- **前期開發與資料管線（NT$0）：** 使用 Kaggle Notebooks（每週約 30 小時免費 GPU，支援背景執行 Save & Run All）與 Colab 免費額度驗證資料管線與初期行為克隆（BC）。
- **正式連續煉丹（按量計費，約 NT$400～1,200 / 週期）：** 租用 Vast.ai 或 RunPod（選擇「多核心 CPU + 單張 RTX 4090/5090」，約 $0.25–0.70/小時），透過 tmux 背景連續運行 48 小時自我對弈，訓練腳本務必內建定時自動存檔（Checkpoint）機制。
- **Vast.ai 防呆規範：**
  - 僅儲值小額預算（如 5–10 美元）並關閉自動儲值。
  - 使用限制消費上限的子 API Key 供 CLI 自動化使用。
  - 任務結束並下載回 .onnx 與 Checkpoint 後，務必執行 **destroy instance**（而非僅 stop，否則硬碟空間仍會持續計費）。

## 5. OpenCode Vibe Coding 自動化與模型分流配置

為避免 $10/月的 OpenCode Go 方案提早耗盡旗艦模型額度（5 小時與每月上限），採用「架構規劃」與「高頻執行」分離的 Agent 配置：

| Agent 角色 | 類型 | 建議綁定模型 | 職責與自動化任務 |
|---|---|---|---|
| Plan | Primary Agent | Gemini 4 Argon 或 GLM-5.4 | 唯讀架構規劃。負責設計 C 模擬器結構體、全圖鑑狀態編碼與強化學習演算法藍圖（寫入 `.opencode/plans/`）。 |
| Build | Primary Agent | Qwen4 Max / GLM-5.4（日常切換 GLM-5.3-Flash / Qwen3.8 Flash） | 主力程式撰寫。實作 C 模擬器、PyTorch 模型、LoRA 合併匯出腳本與 Showdown 連線介面。 |
| @explore | Subagent | DeepSeek V4.1 Flash 或 Hy4 flash | 唯讀程式碼檢索。快速定位結構體定義與介面，節省主對話上下文與額度。 |
| c-sim-verifier | 自訂 Subagent | DeepSeek V4.1 Flash | 自動執行 gcc/clang 編譯、記憶體安全檢查與基準測試（驗證每秒模擬場數與傷害公式精準度）。 |
| cloud-trainer | 自訂 Subagent | GLM-5.3-Flash | 透過 vastai / kaggle CLI 與 rsync / ssh 自動打包上傳訓練碼、啟動雲端任務、抓回權重並銷毀實例。 |
| code-reviewer | 自訂 Subagent | DeepSeek V4.1 Flash | 唯讀審查員。送出雲端燒錢訓練前，檢查是否存在 OOM 風險、漏寫 Checkpoint 續訓或學習率設定錯誤。 |

## 6. 實作路線圖（Roadmap）

### Phase 1：基礎設施與 C 模擬器骨架
1. 建立專案目錄與 AGENTS.md 開發守則，設定 OpenCode 模型分流與 Subagents。
2. 以 C 語言完成支援全圖鑑 ID 預留與 MD 賽季核心機制（太晶化、Mega 進化、雙打速度線與傷害計算）的無頭模擬器與 Python 綁定。

### Phase 2：資料管線與行為克隆（BC）冷啟動
1. 蒐集 MD 賽季高分段 Replay 與公開隊伍配置（OTS），轉換為 Entity-Transformer 訓練集。
2. 在 Kaggle / Colab 跑通行為克隆訓練，讓 AI 具備操作主流隊伍的基本功（天梯目標 1500+）。

### Phase 3：近似納許均衡與多規則 LoRA 微調
1. 於 Vast.ai 開啟多核 CPU + GPU 實例，執行 NFSP / PSRO 自我對弈與 OTS/CTS 混合遮罩訓練，並加入 Expectimax 搜尋，衝擊 Top 500 強度。
2. 分別微調並匯出 `reg_md_ots.onnx` 與 `reg_md_cts.onnx` 權重檔回本機測試。

### Phase 4：演化組隊系統與實戰部署
1. 串接 C 模擬器、ONNX Runtime 推理引擎與 Showdown WebSocket 用戶端。
2. 實作指定核心寶可夢的演化演算法組隊腳本，完成「對戰 + 組隊」完整閉環。


## 7. 通用化政策方向（2026-12-22）

**核心原則：模型必須對任意合法隊伍都能依據場面做出有邏輯的決策，而不是只會玩特定隊伍。**

1. **team382 只是 debug / smoke 案例**：不得 hardcode 特定隊伍的物種、招式順序或劇本；live 測試不能只圍著單一隊伍調參。
2. **由單場敗因抽象成一般規則**：發現問題時，只能轉成一般狀態特徵／機制（type、ability、move、血量、速度線、場地／天氣、對手 likely move、Protect/Mega/switch 邏輯），並在以下集合回測：
   - 多個 meta 隊伍與隨機隊伍（不同 archetype）
   - OTS 與 CTS
   - 未參與調參的 holdout 隊伍
   只對 team382 有效的改動一律回退。
3. **heuristic 的邊界**：只用於機制性防呆與明確 bug（非法 choice、Armor Tail、Protect 次數、雙 Mega 等）；不再用 team-specific heuristic 堆 live 勝率。勝率主線是 Entity-Transformer policy 的通用決策能力。
4. **訓練多樣性**：BC/RL 訓練資料需覆蓋多樣隊伍、OTS/CTS 與不同 rating；self-play 對手隊伍也要多樣。Entity-Transformer 的 ID/特徵設計維持全圖鑑 team-agnostic，不加入隊伍專屬特徵。
5. **評估方式**：以跨隊伍／分 archetype 統計（策略決策偏差、失誤類別、跨隊勝率）為主；單隊 live 只作 sanity check；replay audit 需關注通用決策邏輯，而非單場結果。


### 7.1 強制驗收指標（詳細條款見 AGENTS.md「通用決策與戰術泛化驗收指標」）

- **禁止單隊／特例過擬合**：team382 僅 debug；任何改動需在多支隨機 meta 隊伍、holdout、OTS/CTS 回測並分隊回報，只提升單隊不保留。
- **禁止枚舉特例取代邏輯**：heuristic 限機制防呆；所有合法目標/動作（含 ally-target 點火、Weakness Policy、Justified、卡場擊殺換更快後排、Last Respects 等）保留在候選空間，由 model target/action/value 或一般搜尋決定。
- **每版 policy 必報指標**：
  1. resh_human_replay_acc（未見過 rating≥1500 replay；overall/OTS/CTS/bucket）
  2. cross_team_eval（多隊／holdout / archetype，OTS+CTS，分隊勝率與 audit）
  3. 	actic_matrix_pass_rate（隊友互打、主動犧牲、對手 Protect/switch 預測、輔助、速度/天氣/道具連鎖等 scenario）
  4. client_health（invalid choice/error_retry/default/mirror fail 應為 0）
  5. decision_audit_categories（friendly fire/fakeout/target/protect/switch/mega 偏差）
- **自檢**：commit 前按 AGENTS.md Generalization Checklist；收到回饋或 bug 時自行抽象成 scenario/OKF/training data，不等使用者再提醒。


### 7.2 Top 500 稀有戰術標準

- 低頻但高手會用的戰術（點火/WP、主動犧牲換位、雙守住/Wide Guard 破局、Last Respects、Protect/switch 預測等）不得忽略；必須有 scenario 測試、訓練資料與 
are_tactic_recall 指標，不得被整體 action_acc 平均掩蓋。
- 不得用省事 fallback／枚舉 whitelist 省略；由一般狀態特徵、模型 target/action/value 學習與 value/1-ply/expectimax 搜尋覆蓋。
