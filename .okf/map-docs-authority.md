# map-docs-authority — 文件與知識體系（誰管什麼、真相以誰為準）

> 對象：任何「要寫/更新文件」或「兩處說法不一致」的時刻。
> 一句話：**行為真相在代碼與 Oracle；進度真相在 WORKLOG；規則真相在
> AGENTS；教訓真相在 OKF；設計意圖在 plans。**

## §1 權威矩陣

| 檔案 | 權威範圍 | 更新時機 | 誰讀 |
|---|---|---|---|
| `AGENTS.md` | 硬性鐵則、目錄結構、流程規定 | 鐵則變更時（少動） | 所有人開工前 |
| `docs/PLAN.md` | 專案總藍圖（願景層，非實作細節） | Phase 交付後同步狀態 | 規劃時 |
| `docs/WORKLOG.md` | **進度唯一真相**：做了什麼/驗證數字/commit hash/待辦 | 每次交付、修復、交接前 | 開工前最新 1-2 則 |
| `.opencode/plans/001/002…` | 架構設計與 Phase 規格（結構體/演算法/格式） | Phase 開工前規劃；交付/複驗後更新狀態行 | 實作前 |
| `.okf/*` | 歷史教訓 + 功能樹地圖 + Oracle 事實 | 收到 B/N 報告或抓到 bug **當下** | 對應任務前 |
| `data/vendor/…` | Showdown 行為唯一 Oracle | 永不手改 | 查行為時 |
| 代碼 docstring/註解 | 單檔細節意圖 + dist 行號引用 | 隨代碼 | 維護該檔時 |

## §2 衝突仲裁規則

- docstring vs `_Static_assert`/`struct.pack` → **以程式執行面為準**
  （先例：build_static_db.py docstring「24B」vs MOVE_FMT 28B——漂移的是 docstring）。
- plans 設計 vs 已通過校準的實作 → 以實作為準，回頭修 plans 狀態行。
- OKF vs WORKLOG → WORKLOG 記「發生了什麼」，OKF 記「規則化了什麼」；
  OKF 條目必須引用 WORKLOG 事件（B/N 編號 + commit）。
- WORKLOG 不可刪改歷史；發現舊條目錯 → 在**新條目**補正（先例：M3c-3 條目
  之空測描述由後續 N-e 補正）。

## §3 各知識檔分工（.okf 內部）

| 檔案 | 回答的問題 |
|---|---|
| `index.md` | 我該讀哪個檔？（速查表） |
| `lessons-calibration.md` | 寫案例/產生器怎麼不重蹈覆轍？ |
| `lessons-coding-c.md` | 動 C 引擎怎麼不重蹈覆轍？ |
| `lessons-process.md` | 並行/編碼/日誌/commit 怎麼不重蹈覆轍？ |
| `oracle-notes.md` | Showdown 實際上怎麼跑？（實測事實） |
| `map-sim-engine.md` | sim/ 這棵樹誰依賴誰？改哪炸哪？ |
| `map-data-pipeline.md` | 生成鏈誰生成誰？哪些禁手改？ |
| `map-docs-authority.md`（本檔） | 說法打架聽誰的？ |

新增知識檔 → 同步 index.md 速查表與本表。

## §4 更新 SOP（各場景）

- **收到複驗報告**：修復 → WORKLOG 條目（含數字）→ 新教訓 append 進
  lessons-* → 對應 map-* 如有結構變更一併更新 → commit。
- **開工新 Phase/Milestone**：plans 開新章節（唯讀規劃）→ 實作 →
  WORKLOG 交付條目 → plans 狀態行打勾。
- **發現文檔漂移**：立即在對應 map/lessons 記「⚠️ 已知漂移 + 以什麼為準」，
  修正動作可排隊但**記錄不得等**（漂移不記 = 下個 agent 踩坑）。
- **交接/中斷**：WORKLOG 條目寫清「做到哪、下一步、未提交變更」。

## §5 區域現況與邊界（2026-12-21 修訂；原「未開工區域」表已隨 Phase 2 實作更新）

| 區域 | 狀態（2026-12-21） | 邊界規則 |
|---|---|---|
| `bindings/` | **已建（M4-d；M3f ABI 已同步）**：`sim.py`（13 結構 ctypes 鏡像＋`_assert_abis()`）、`test_bindings.py`、`README.md` | C ABI 尺寸/欄位變更必同步 `bindings/sim.py` `_assert_abis()`、`sim/tests/api_teams.h` 與 rollout 指紋（M3f＝`0x6A1B5E42`，原 `0x6B9D425E`）；詳 `map-sim-engine.md` §7。2026-12-21 前原表「未建」為過期狀態 |
| `training/` | **部分已建**：`training/bc/train_bc.py`（Entity-Transformer BC，checkpoint/resume）＋`training/bc/README.md`＋`requirements-cloud.txt`；`selfplay/`、`lora/` 仍規劃中 | 鐵則 #2 本機禁訓練（只准 `py_compile`）；上雲前 code-reviewer 審（鐵則 #6）；checkpoint 續訓必備（鐵則 #3）；雲端流程見 `training/bc/README.md` 與 `map-data-pipeline.md` §7 |
| `deploy/` | **已建**：`inference/`（`policy.py`/`mech.py`）、`eval/`（cross-team/tactic）、`expectimax/shallow_search.py`（Stage 0/1/2 opt-in，pilot neutral、預設關閉）、`showdown/`、`analyze/`、`teambuilder/`；詳 `deploy/README.md` | 推論/搜尋改動必跑相關 Python tests 與 tactic matrix/4v4 ablation；不得未預註冊改 gate/live |
| Reg M-D 賽季資料 | 靜態層已含 ruleset_reg_md | 全圖鑑預留制（鐵則 #1）：任何「賽季限定編號」改動 = 禁止 |
| Replay/BC 資料管線 | **已建（Phase 2）**：`parse_replay.py`、`replay_to_sim.py`、`build_bc_dataset.py`、`crawl_replays.py` 及各自測試 | 檔案定位見 `map-data-pipeline.md` §8；近似軌跡必記 `meta_json.approximations`；reveal 陷阱見 §7 |

## §6 文件衛生鐵則（事故驅動，全部真實發生）

- UTF-8 無 BOM、LF；Windows PowerShell 顯示亂碼 ≠ 檔案壞（先驗位元組）。
- U+FFFD/PUA 進檔 = 編碼事故（WORKLOG ×2、AGENTS ×1）——`check_worklog.py`
  已自動攔 WORKLOG；編輯工具產生的字元損毀要當下 byte 級修復，不重寫整檔。
- `make test` 先跑 check-worklog：日誌壞 → 測試紅（防呆已掛）。
