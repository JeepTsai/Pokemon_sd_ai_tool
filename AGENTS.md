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
