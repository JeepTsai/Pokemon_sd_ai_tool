# AGENTS.md — 專案開發守則

本專案目標：開發可打入 Pokémon Showdown VGC (Reg M-D) 天梯 Top 500 的 AI，
包含 C 無頭對戰模擬器、Entity-Transformer 決策引擎、演化組隊引擎與 Policy LoRA 跨賽季架構。
完整藍圖見 `docs/PLAN.md`，架構設計文件見 `.opencode/plans/`。

## 目錄結構

```
sim/        C 無頭雙打對戰模擬器（核心，編譯為 .dll/.so）
bindings/   Python ↔ C 綁定層（ctypes/cffi）
data/       Replay / OTS 爬蟲、靜態資料庫（圖鑑/招式/特性/道具）產出與轉換管線
training/   訓練腳本（BC、NFSP/PSRO、LoRA 微調）— 只在雲端跑
deploy/     ONNX 匯出、量化、Showdown WebSocket 客戶端、本地推理引擎
docs/       專案文件（PLAN.md 為總藍圖，WORKLOG.md 為工作日誌）
.opencode/plans/   架構設計文件（Phase 設計、結構體定義、演算法藍圖）
.okf/       組織知識檔（Organizational Knowledge File）— 歷史犯錯教訓收斂的
            必讀知識庫；index.md 為入口，任務對應知識檔見其速查表
```

## 組織知識檔 OKF（強制；按需路由，禁止全讀）

- **開工前按任務路由**：任何 session / agent / subagent 動手前，依下表
  **只讀本次任務對應的知識檔（通常 1–2 個）**；`.okf/index.md` 僅在不確定
  歸類時查一次路由表。**禁止無差別全讀 .okf**——那等於把模組化浪費掉。
  | 任務 | 只讀這些 |
  |---|---|
  | 動 `sim/` C 引擎 | `lessons-coding-c.md` ＋ `map-sim-engine.md` |
  | 寫校準案例／動產生器 | `lessons-calibration.md`（＋ `map-data-pipeline.md` §4） |
  | 動 `data/` 生成鏈 | `map-data-pipeline.md` |
  | 查 Showdown 行為 | `oracle-notes.md` |
  | 有背景 agent 在跑／交接 subagent | `lessons-process.md` |
  | 寫文件／說法衝突仲裁 | `map-docs-authority.md` |
- **subagent prompt 紀律**：給背景 agent 的 prompt 必須**精確指名**其任務
  所需檔案（如「讀 lessons-calibration.md §1/§2」），不得寫「先讀 .okf
  全部」。多指定無關檔案 = 燒 prompt 額度。
- **必須回寫**：每次收到複驗員 B/N 級報告、或自己抓到 bug 時，當下把
  教訓收斂成條目寫入對應知識檔（只新增、不改寫歷史語意）。修復 commit
  未回寫 OKF 者，視同任務未完成。

## 工作日誌（強制）

- **開工前必讀**：任何新 session、新 agent 或 subagent 開始工作前，必須先讀取
  `docs/WORKLOG.md` 最新條目（至少最上方數則與當前任務相關條目），確認目前進度、
  未提交變更、已知問題與下一步，再開始行動。
- **必須記錄**：每次完成任務、里程碑、重大修改、設定變更或交接/中斷前，必須更新
  `docs/WORKLOG.md`（最新條目置於最上方，只新增/補充、不刪除歷史），內容包含：
  日期、摘要、變更檔案、驗證結果（指令與數據）、commit hash、待辦與風險。
  **新條目一律經 `python data/scripts/worklog_prepend.py <entry.md>` 插入**
  （自帶格式檢查＋插入後 check_worklog 原子回滾）——**禁止以 edit 工具對
  WORKLOG 做「插入式」修改**：插入式 append 已吞掉歷史條目標題 5 次，
  根因是構造 edit 時 oldString 邊界行（舊標題）不在輸出注意力內，屬
  生成機制層錯誤、OKF 知識擋不住（.okf/lessons-process §7/§8）。
  例外：commit hash 回填等就地單行小修可用 edit。
- **Commit 前檢查**：提交程式或設定變更前，確認同日誌已反映本次變更；未更新日誌
  不得宣稱任務完成。
- 日誌不得記錄密鑰、token 或個資。

## 硬性鐵則（違反即為 bug）

1. **全圖鑑 ID 預留制**：所有寶可夢、招式、特性、道具的 ID 映射必須涵蓋完整官方資料庫，
   未開放項目以 Mask 屏蔽。**絕對禁止**使用「當前賽季限定編號」的 One-Hot 編碼。
   新賽季解禁項目時，神經網路輸入維度必須完全不變。
2. **嚴禁在本機訓練神經網路**：本機為無獨顯輕薄本（Lenovo Yoga Slim 7i Pro），
   只允許編譯/測試 C 模擬器、跑資料管線與 ONNX 推理。任何 PyTorch 訓練一律在
   Kaggle / Colab / Vast.ai 上執行。
3. **Checkpoint 必寫**：所有雲端訓練腳本必須內建定時自動存檔與斷點續訓機制，
   沒有 Checkpoint 邏輯的訓練腳本不准上傳。
4. **Vast.ai 防呆**：只儲值小額（5–10 美元）、關閉自動儲值、用限額子 API Key；
   任務結束下載 .onnx 與 Checkpoint 後必須 `destroy instance`（不是 stop）。
5. **傷害計算以 Showdown 為準**：模擬器的傷害公式、亂數範圍（85–100%）、
   修正套用順序必須與 Pokémon Showdown 實機行為逐一比對校準，
   測試基準以 `sim/tests/` 中的校準案例為準，誤差容忍 = 0（整數完全一致）。
6. **燒錢前先審查**：任何送上雲端的訓練任務，先通過 code-reviewer subagent
   審查（OOM 風險、Checkpoint、學習率設定）。
7. **通用決策與戰術泛化（強制指標）**：模型必須能對**任意合法隊伍**與**任意
   合法戰術**做出有邏輯的決策，不可針對單一隊伍或單一例子硬编码；此為每次
   交付的必檢指標，詳見下節「通用決策與戰術泛化驗收指標」。
8. **先診斷、再調整（方向未定不亂動）**：方向不確定時，先復盤上一版問題根因並用
   現有數據／隔離 ablation／error case 驗證，寫清楚假設、主要指標、guardrail 與
   回滾條件，再改資料、超參或推論策略；重大訓練／架構／資料變更仍須先過
   `code-reviewer`（OOM、checkpoint、lr、資料洩漏、假設合理性），不可只因單一
   指標好看就改方向。復盤與實驗結果須寫入 WORKLOG/OKF。

## 通用決策與戰術泛化驗收指標（強制；違反視同未達標）

> 使用者不應再需要逐一提醒戰術；每次修 bug、收到回饋或改 policy，必須自行
> 抽象成通用類別並通過以下指標，而不是補單一特例。

1. **禁止單隊／特例過擬合**
   - team382 等固定隊伍只作 debug / smoke case，不作唯一優化目標；禁止 hardcode
     特定隊伍的物種、招式順序、預設先發或劇本。
   - 任何改動若只在單一隊伍或單一局面改善，不得保留；必須在**多支隨機 meta
     隊伍、holdout 隊伍、OTS 與 CTS** 上回測，且回報分隊伍／分 archetype 結果，
     不能只看單一平均值或單隊 live 勝率。

2. **禁止用枚舉特例取代通用邏輯**
   - heuristic 只用於機制性防呆／非法動作防護（例如雙 Mega、trapped switch、
     Armor Tail 判定、Protect 次數等）與明確 bug；**不得**用「if 這隻寶可夢／
     這個道具／這個特性才允許」的 whitelist 取代戰術決策。
   - 所有合法目標（包含 damaging move 的 ally target）必須保留在候選空間；
     是否打隊友、打自己、守住、換人、Mega、太晶化，交由 model action/target/value
     或一般搜尋評分決定；不可因為 heuristic 而把合法戰術硬禁用。
   - 禁止用 friendly-fire damage score 鼓勵打隊友；也不可把「禁止打隊友」寫成
     絕對規則（會破壞點火、WP、Justified、擊殺卡場隊友換更快後排、Last Respects
     等所有可能戰術）。

3. **必須覆蓋的戰術類別矩陣（每版 policy 都要有 scenario 測試或等價評估）**
   - 隊友互打／自我觸發：Weakness Policy、Justified、Rattled、Stamina、Weak Armor、
     Anger Point、Flash Fire、Well-Baked Body、Thermal Exchange、Water Absorb、
     Storm Drain、Dry Skin、Water Compaction、Steam Engine、Volt Absorb、
     Lightning Rod、Motor Drive、Sap Sipper、Rage Fist、Berserk/Anger Shell、
     以及任何新出現的合理互動。
   - 主動犧牲／卡場破局：擊殺較慢隊友換更快／priority／天氣或場地後排、重置
     負面能力階級、避免被雙守住／Wide Guard 拖過順風或 Trick Room 回合、
     Last Respects 等靠隊友倒下增幅、製造 2v1、讓替補安全進場。
   - 對手預測：雙守住、Wide Guard／Quick Guard、Fake Out／priority 阻擋、
     換人／pivot／trapper、紅線／吸引、Trick Room／Tailwind 結束時機、對手
     鎖招／last move／可能 Protect 的分布。
   - 隊友輔助與站位：Helping Hand／Instruct／Decorate／Coaching／Heal Pulse／
     Life Dew／換特性換道具、範圍技與隊友免疫或吸收互動（地震＋飛行/Levitate、
     Surf/Discharge＋吸收、Follow Me/Rage Powder 掩護）。
   - 其他：速度線、優先度、天氣／場地、道具／特性連鎖、Mega/太晶時機、尾盤
     1v1/2v1、PP stall、狀態與能力階級交換。
   - **稀有不等於可忽略**：上述戰術即使低頻，只要人類高手會用就必須列入
     scenario 測試、訓練資料與 rare-tactic recall 指標；不得以「很少遇到」或
     「省事 fallback」省略。Top 500 標準是所有高手級合理操作都要能想到，
     不能只覆蓋常見 meta 平均值。

4. **每版 policy 必須回報的量化指標（寫入 WORKLOG／gate／audit 報告）**
   - `fresh_human_replay_acc`：未見過的 rating ≥1500 公開 replay，overall／OTS／CTS／
     rating bucket 的 action top-1 與 target 決策類別統計。
   - `cross_team_eval`：多支隨機／holdout 隊伍（不重複同一隊），OTS 與 CTS 的
     winrate 與決策 audit；需列出各隊／archetype，不接受只報平均或只測一隊。
   - `tactic_matrix_pass_rate`：上述戰術矩陣 scenario 測試通過率；新增例子要
     抽象成 scenario 並加入測試或訓練資料，而不是 hardcode。
   - `rare_tactic_recall`：低頻但合理戰術（點火／WP、主動犧牲換位、雙守住/
     Wide Guard 破局、Last Respects、保護/換人預測等）的辨識與選招通過率；
     不得被整體 action_acc 平均值掩蓋，低分需列出具體 case 與修正計畫。
   - `client_health`：invalid choice／error_retry／default fallback／mirror fail 次數
     （正式 live 應為 0，fallback 僅作最後防線且需列原因）。
   - `decision_audit_categories`：friendly fire、fakeout target、target suboptimal、
     protect/switch/mega 決策偏差等分類次數與代表案例。
   - 任一項退步需在 WORKLOG 說明原因與是否回退；只提升單隊 live 不視為有效提升。

5. **模型／訓練／搜尋的責任**
   - 觀測特徵需完整包含 ability/item/volatile/field/move history/速度線等；
     透過多樣隊伍與 OTS/CTS 的人類 replay、selfplay、合成戰術場景訓練
     action/target/value head（及需要時的輔助預測頭）；稀有但合理的戰術要用
     scenario 資料或 value/1-ply/expectimax 評估，而不是 whitelist。
   - 每次收到使用者糾正或抓到 bug：當下寫入對應 OKF、抽象成通用 scenario、
     補 regression test／訓練資料，並在 WORKLOG 記錄已覆蓋的 broader cases；
     **不得只修使用者舉的那一個例子，也不要等使用者再次提醒**。

6. **Commit 前強制自檢（Generalization Checklist）**
   - [ ] 沒有新增 team/species-specific 例外或 tactic whitelist？
   - [ ] 所有合法目標／動作仍在候選空間，沒有硬禁用合理戰術？
   - [ ] 已在多隊／holdout／OTS+CTS 與 tactic matrix 回報指標上驗證？
   - [ ] 新增/修改的 heuristic 僅為機制防呆且有 cross-team 證據？
   - [ ] WORKLOG／OKF／scenario test／audit 已更新？
   任一項未滿足，不得宣稱完成或提交為正式 checkpoint。

## C 模擬器開發規範

- 語言標準：C11，無外部執行期依賴（OpenMP 除外）。
- 編譯：Windows 用 gcc (MinGW-w64) 或 clang，`-O3 -march=native -fopenmp`；
  交付 Python 的 ABI 一律 `extern "C"` + 平坦結構體（無指標成员跨邊界）。
- 確定性：所有隨機行為由明確 seed 驅動（xorshift/PCG），同 seed 必須可重現同對局。
- 無狀態 step API：`battle_state + joint_action → next_battle_state`，
  方便 OpenMP 大量平行 rollout 與 Python 端序列化。
- 每次修改 `sim/` 後，用 c-sim-verifier subagent 跑編譯 + 校準測試 + 吞吐量基準。

## Python 規範

- Python 3.11+，訓練相關依賴（PyTorch、peft）只出現在 `training/requirements-cloud.txt`，
  本機依賴（numpy、onnxruntime、websockets 等）放 `requirements.txt`。
- 資料管線產出的靜態表（ID 映射、種族值表）以 CSV/JSON 存於 `data/static/`，
  由腳本自動產生，不准手刻。

## OpenCode 模型分流策略

- **Plan agent**（Gemini 4 Argon / GLM-5.4）：唯讀架構規劃，設計文件寫入 `.opencode/plans/`。
- **Build agent**（Qwen4 Max，日常切 GLM-5.3-Flash / Qwen3.8 Flash）：主力寫程式。
- **explore**（DeepSeek V4.1 Flash）：程式碼檢索優先用 subagent，省主對話上下文。
- **c-sim-verifier / cloud-trainer / code-reviewer**：見 `.opencode/agents/*.md`。
- 旗艦模型額度有限（5 小時/月上限），高頻、機械性任務一律導向 Flash 級模型。

## 驗收里程碑（Phase 1）

- **M1**：全圖鑑 ID 映射表 + 靜態資料結構體定義 + 資料產生腳本。
- **M2**：傷害計算公式通過 Showdown 校準（含屬性相剋、能力階級、道具、亂數）。
- **M3**：雙打回合完整流程（速度線、優先度、守住、太晶化、Mega 進化、狀態異常）。
- **M4**：OpenMP 平行 + Python 綁定，吞吐量 ≥ 每秒數千場，並通過 c-sim-verifier 基準測試。
