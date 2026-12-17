# 工作日誌（WORKLOG）

> 規則：最新條目在最上方；只新增或補充，不刪除歷史。
> 新 session / 新 agent 開工前必須先讀本檔最新條目，確認進度、未提交變更與下一步。
> 每則記錄：日期、摘要、變更檔案、驗證結果、Commit、待辦 / 風險。

---

## 2026-12-17｜建立工作日誌制度，準備 M2a

- **摘要**：整理 M1 至目前的專案狀態；在 `AGENTS.md` 加入強制工作日誌規範（新 agent 先讀日誌、任務完成/交接必寫日誌、commit 前確認日誌已更新）。
- **變更檔案**：`docs/WORKLOG.md`（新增）、`AGENTS.md`
- **驗證**：文件變更，無程式碼修改。
- **Commit**：見本檔案同次提交 `docs: add work log and require reading/updating it`。
- **待辦**：進行 M2a（Oracle 產生器 + `damage.h/.c` 核心公式 + 基本 `test_damage.c` 校準）。
- **備註**：免費模型配額無 CLI 可查剩餘量；今日免費 DeepSeek V4.1 Flash 用量約 15m tokens / 157 steps（M1 量級）。M2 估計需拆成 M2a/2b/2c 分段提交，M2a 估 8–12m tokens / 80–130 steps。

## 2026-12-17｜M1 驗收、文件修正與清理（f8aefba）

- **摘要**：`c-sim-verifier`（免費 DeepSeek V4.1 Flash）完成 M1 驗收；依非阻斷建議修正註解與 README。
- **驗收結果**：
  - 編譯 `gcc 8.1.0 -std=c11 -O3 -fopenmp -Wall -Wextra -Werror`：0 警告。
  - `test_staticdb`：**PASS=187 / FAIL=0**。
  - `sanitize-trap`（UBSAN trap 模式）：PASS=187 / FAIL=0。
  - 第二編譯器 Android NDK clang 17：0 警告，PASS=187 / FAIL=0。
  - `make sanitize`（ASAN+UBSAN）：**FAIL — 工具鏈限制**；本機 MinGW-w64 GCC 8.1.0（及另行測試的 WinLibs GCC 16.2）皆無 `libasan`/`libubsan`，NDK clang 亦缺 Windows ASAN runtime。Makefile 保留原 target，新增 `sanitize-trap` 作為本機替代；完整 ASAN 需 Linux CI。
  - 獨立覆核：`staticdb.bin` 89948B、header CRC `0x5DADD51A`、manifest 筆數 1380/955/323/588、相剋表 324/324 與 `typechart.ts` 一致、13 條 `_Static_assert` 成立、`registry_lock.json` sha256 與 manifest 一致。
  - M2 傷害校準 / M4 吞吐量基準：本次 N/A（尚未開工）。
- **變更檔案**：
  - `sim/include/state.h`：`MonConfig.evs[]` 註明單位 `EV/4 (0..63)`、`ivs[]` 0..31。
  - `.opencode/plans/001-c-sim-architecture.md` §4 同步註解、修正武道熊師連擊流為 `(892, 2)`（`(892, 1)` 為超極巨化）。
  - `sim/README.md`：新增建置/測試指令與 ASAN 工具鏈限制說明。
- **Commit**：`f8aefba docs(sim): clarify EV/4 encoding and local sanitizer usage`
- **備註**：驗證員提及 `ruleset_all_dex.bin` 無對應 `.json` 摘要，屬可讀性建議，暫不處理。

## 2026-12-17｜OpenCode 模型設定調整

- **摘要**：依額度策略調整各 agent 模型，全程已 commit。
- **最終設定**：
  - `plan`：`opencode-go/gemini-4-argon`（維持）
  - `build`（default_agent）：`opencode-go/glm-5.3-flash`
  - `cloud-trainer`：`opencode-go/glm-5.3-flash`
  - `explore`、`c-sim-verifier`、`code-reviewer`：`opencode/deepseek-v4.1-flash-free`
- **Commits**：`a5211d0` → `0a88477` → `9cdf653` → `58848f4` → `2fa43e2`

## 2026-12-17｜初始化 Git 與 M1 交付（9110477）

- **摘要**：建立本地 Git repo（`main` 分支），完成 Phase 1 M1 里程碑：全圖鑑 ID 鎖定 + 靜態資料庫 + C 模擬器骨架 + 測試。
- **資料管線**：
  - 上游 `smogon/pokemon-showdown` shallow clone 固定 commit `71f3f3178ae50583272f9686a29c6c3a877f3e6f`（置於 `data/vendor/`，已 gitignore）。
  - `data/scripts/extract_showdown_dex.mjs` → `data/raw/showdown_dex.json`（2.96 MB，sha256 `f0dab28a…`）：1482 species（排除 missingno 與 101 CAP → 1380 dex entries / 1025 物種）、954 moves、322 abilities、587 items、25 natures。
  - `data/scripts/build_static_db.py` → `data/static/`：`staticdb.bin` 89948B、`payload_crc32=0x5DADD51A`、header 筆數 1380/955/323/588；`registry_lock.json` Append-Only（重跑 sha256 不變 `044628C7…48FA1`）；`ruleset_reg_md.bin` 合法數 390 dex entries / 254 species / 525 moves / 229 abilities / 178 items；`ruleset_all_dex.bin` 全開放；另有 CSV、`manifest.json`、`ruleset_reg_md.json`。
- **C 模擬器骨架**：
  - `sim/include/ids.h`、`sim/include/rng.h`、`sim/src/rng.c`（PCG32 無全域狀態）、`sim/include/staticdb.h`、`sim/src/staticdb.c`（magic/schema/size/CRC32 驗證、查詢、`ruleset_is_legal_mon`）、`sim/include/state.h`（`VolatileCounters`/`MonConfig`/`MonState`/`SideState`/`FieldState`/`BattleState`，全部 `_Static_assert`）。
  - `sim/Makefile`：`test`、`sanitize`、`sanitize-trap`、`clean`。
  - `sim/tests/test_staticdb.c`：187 項斷言（載入/損毀/manifest/物種型態/招式/道具/特性/相剋表/PCG32/ruleset 合法性）。
- **驗證**：`mingw32-make test` 與 `mingw32-make sanitize-trap` 皆 0 警告、PASS=187 / FAIL=0；NDK clang 17 交叉編譯同樣通過。
- **Commit**：`9110477 chore: initialize repository and deliver M1 simulator skeleton`
- **Commit 規範**：`.gitignore` 排除 `data/vendor/` 與建置產物；`.gitattributes` 將 `*.bin`/`*.docx`/`*.exe` 等標為 binary。
