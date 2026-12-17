# sim/ — C 無頭雙打對戰模擬器

Phase 1 核心。C11 + OpenMP，編譯為 `.dll`（Windows）/ `.so`（Linux 雲端）。

## 預定結構

```
include/     公開標頭（型別定義、C API）
src/         實作（damage.c、turn.c、effects.c、rng.c、...）
tests/       Showdown 傷害校準案例與單元測試
bench/       吞吐量基準測試（每秒模擬場數）
```

## 驗收里程碑

- M1：全圖鑑 ID 映射 + 靜態資料結構體
- M2：傷害計算通過 Showdown 校準（整數完全一致）
- M3：雙打回合完整流程（速度線、優先度、守住、太晶化、Mega）
- M4：OpenMP 平行 + Python 綁定，吞吐量達標

設計文件：`.opencode/plans/001-c-sim-architecture.md`
每次修改後由 c-sim-verifier subagent 驗證。

## 建置與測試

```
mingw32-make test            # -std=c11 -O3 -fopenmp -Wall -Wextra -Werror
mingw32-make sanitize        # -fsanitize=address,undefined（需 ASAN/UBSAN runtime）
mingw32-make sanitize-trap   # UBSAN trap 模式（無需 runtime，本機替代）
mingw32-make clean
```

- 測試預設讀取 `../data/static/staticdb.bin` 與 `manifest.json`，須在 `sim/` 目錄執行。
- Windows 本機 MinGW-w64 GCC 未內建 `libasan`/`libubsan`，`make sanitize` 會在連結階段失敗；
  完整 ASAN+UBSAN 請在 Linux CI 或帶 runtime 的 Clang 環境執行，本機以 `make sanitize-trap` 替代。
