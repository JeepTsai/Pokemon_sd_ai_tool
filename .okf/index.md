# OKF — 組織知識檔（Organizational Knowledge File）

> **目的**：把「我們重複犯的錯」收斂成「任何人開工前 5 分鐘就能避開的清單」。
> 這裡的每一條都對應一個**實際發生過**的 bug 或事故（見各條目引用的 B/N 編號與
> commit），不是理論建議。

## 開工前必讀順序（新 session / agent / subagent 一律遵守）

1. `AGENTS.md` —— 硬性鐵則（違反即 bug）
2. **本檔 `index.md`** —— 依你的任務類型跳讀對應知識檔
3. `docs/WORKLOG.md` 最新 1–2 則條目 —— 目前進度與未提交變更
4. 開始動手前：若你的任務命中下方「任務 → 知識檔」任一列，先讀完該檔再寫第一行代碼

## 任務 → 知識檔速查（按需路由；禁止全讀）

> **路由紀律**：只讀你本次任務對應的 1–2 個檔；不確定歸類才回來查本表。
> 每檔行數標注供你預估上下文成本。**全讀 .okf = 把模組化浪費掉**。

| 你要做的事 | 只讀這些（行數） |
|---|---|
| 動 C 引擎（`sim/src/*.c`、`include/*.h`） | `lessons-coding-c.md`（~70）＋ `map-sim-engine.md`（~110；§1 翻譯單元含 api/encode、§7 bindings/encode 定位） |
| 動 Python bindings / encode 觀測遮蔽 / C API | `map-sim-engine.md` §1/§3/§7（~110）＋ `bindings/README.md`（~40） |
| 寫校準案例 / 動案例產生器 | `lessons-calibration.md`（~70）（格式契約另查 `map-data-pipeline.md` §4） |
| 動 `data/static/`、`data/raw/`、生成鏈 | `map-data-pipeline.md` §1–§6（~95） |
| 動 Replay／BC 資料管線（`parse_replay`、`replay_to_sim`、`build_bc_dataset`、`crawl_replays`） | `map-data-pipeline.md` §7–§8（~140；檔案快速定位表）＋ `data/README.md` 對應章節 |
| 動雲端訓練／checkpoint／Kaggle（`training/bc/`） | `map-data-pipeline.md` §7（~140）＋ `training/bc/README.md`（~120）；上雲前必過 code-reviewer |
| 查 Showdown 引擎行為 / 對照 Oracle | `oracle-notes.md`（~100） |
| 有背景 agent 正在跑 / 交接 subagent | `lessons-process.md`（~90） |
| 寫文件、兩處說法不一致 | `map-docs-authority.md`（~75） |
| 動 `deploy/`／ONNX／Showdown 客戶端（目前僅 README 藍圖） | `map-docs-authority.md` §5（~75）＋ `deploy/README.md` |
| 任何任務的進度確認 | `docs/WORKLOG.md` 最新 1–2 則 |

> 用法口訣：**lessons-\* = 別再犯（歷史錯誤）；map-\* = 別改錯（功能樹契約）；
> oracle-notes = 別猜（實測事實）。**

## 高頻錯誤 Top 8 —— 全部真的發生過

1. **空測案例**：案例「通過」但什麼都沒測到（B10：9/10 案例忘了指定 ability，
   特性從未觸發；M3c-2 N1：重導向目標指向重導向者本身）。
   → 產生器必須內建自檢 `assert`；見 lessons-calibration §1。
2. **重構 = 刪丟行為**：重寫區塊時舊案例/行為沒有遷移進新字串
   （B1：abs_* 三案例消失；B11：fast-path 跳過 Flash Fire ×1.5）。
   → 重構前先盤點依賴；見 lessons-coding-c §1。
3. **檔案編碼 / 行尾損毀**：WORKLOG 亂碼兩次（N1，0080e77 重建）；
   **AGENTS.md 亦於 2026-12-18 編輯時產生 U+FFFD**（第三次同類事故，
   byte 級修復）；案例檔行尾被工具改寫（N2/N9）。
   → `check_worklog.py` 已掛 `make test`；見 lessons-process §1。
4. **PRNG 消耗序想當然**：事件 gate 與骰序分歧（B4：天氣/場地事件排序；
   B7：spread 中止漏骰）。任何新事件路徑必須逐行對 dist。
   → 見 lessons-coding-c §4。
5. **「我以為 vendor 是這樣跑的」**：champions mod 有大量覆寫
   （getActionSpeed、par 1/8、fakeout onDisableMove…），看主線 TS 會錯。
   → 見 oracle-notes §1。
6. **並行互踩**：複驗員正在重跑產生器做確定性比對時，同時間改那個檔案
   = 自我污染比對結果（2026-12-18 教訓： multiturn 產生器被迫自包含）。
   → 見 lessons-process §2。
7. **單回合測不到的欄位 = 從未對齊**：active_turns / PP / last_move 在 135 個
   單回合案例中**一次都沒比對過**（格式沒有這些欄位）——「全綠」≠「全對」。
   → 見 lessons-calibration §5。
8. **文檔漂移**：build_static_db.py docstring 仍寫 MoveEntry「24B」，實際
   schema 2 = 28B（MOVE_FMT 為準）——「說明」與「執行面」脫節，下個
   agent 讀 docstring 會改錯。
   → 查契約以 `_Static_assert`/`struct.pack` 為準；見 map-data-pipeline §3。

## 維護規則

- **只新增、不改寫歷史**：新教訓 append 到對應知識檔尾端（或插入對應小節，
  保留原條目語意）。重大錯誤修訂需附修訂註記與日期。
- 每次收到複驗員 B/N 級報告、或自己抓到 bug 時，**當下**收斂一條進來——
  「之後再補」等於沒有 OKF。
- 條目格式：`編號/日期`、一句話教訓、發生過什麼、防呆機制、驗證指令。
- 本資料夾不得記錄密鑰、token、個資（同 WORKLOG 規則）。
