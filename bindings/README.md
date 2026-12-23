# bindings/ — Python ↔ C 綁定層

ctypes/cffi 封裝 `sim/` 編譯出的 `.dll` / `.so`。

原則：
- C API 為無狀態 step：`battle_state + joint_action → next_battle_state`
- 結構體以 numpy structured dtype 或 cffi 定義鏡像，避免手工 offset 計算出錯
- 提供批次 rollout 介面，供訓練端（自我對弈）與組隊端（GA 篩選）共用

## 實作（M4-d，`bindings/sim.py`）

- **ctypes 鏡像 13 結構**：欄位序/型別逐一面射 `sim/include/*.h`，
  匯入即跑 `_assert_abis()` size 鎖（MonConfig 32B … BattleState
  1632B（M3f Transform 尾端擴充：MonState 112→128B） … EncodedObservation 2280B）——C 端 ABI 漂移在 import 當下炸。
- **零拷貝**：`rollout_batch`/`encode_batch` 以 `numpy.frombuffer`
  structured dtype（offsets 逐一＝C 佈局、itemsize 含 padding——M4-a
  B1 教訓）直接共享 C 緩衝；單欄位索引為 strided view 非 copy。
- **跨語言確定性鎖**：`Teams.A/B` 與 `sim/tests/api_teams.h` 逐 byte
  相同——經 ctypes 之 256 場 rollout（seed 0xC0FFEE42）聚合指紋必等於
  C 端 test_api 釘死值 `0x6A1B5E42`（M3f 重釘；`make test-bindings` 驗證，
  含 OMP_NUM_THREADS=1 子行程）。

## 用法

```
mingw32-make dll          # sim/（-static 自包含 DLL）
python bindings/test_bindings.py     # e2e（或 make test-bindings）
```

```python
from bindings import Sim, Teams
with Sim() as sim:                       # 載入 sim/sim.dll + Reg M-D ruleset
    st = sim.reset(Teams.A, Teams.B, (0, 1, 0, 1), seed=42)
    rc = sim.step(st, sim.default_choice())        # 0 / -3 契約同 turn.h
    mask = sim.legal_actions(st, 0)                # SideActionMask（M4-b）
    ids, floats = sim.encode(st, 0)                # int32[234] / float32[336]
    res = sim.rollout_batch(Teams.A, Teams.B, n_games=256)
```

## C0 forced damage-roll API（2026-12-23）

```python
rc = sim.step_forced_rolls(state, choice, [0, 15])  # rolls 0..15, max 16
```

- `sim_step_forced_rolls(st, ch, packed_rolls, count)`（api.h）：第 i 個 nibble
  （`packed >> 4*i & 0xF`）覆寫本次 step 第 i 個傷害 roll_idx（0..15）；自然
  `gen5_random(16)` 仍照常消耗，所以控制流未變（無額外 KO/樹果/Sturdy 分支）時
  其餘 PRNG 串流與 `sim_step` 相同。`count=0` 等價 `sim_step`；`count>16` 回
  `SIM_ERR_ARGS` 且不得改動 state；override 以 `_Thread_local` 儲存並於每次
  呼叫結束清除（OpenMP 安全）；setter 內部另 clamp count<=16。
- 測試：C `test_api` §7b（8 checks：preview min/max 90/106、spread nibble
  順序、count=0 parity、count=17 保狀態、count=16 殘留 nibble 清除、
  natural vs forced `rng.raw` parity；test_api 總計 PASS=153）；Python
  `test_bindings.py` §2b（wrapper 與 invalid roll；28 PASS）。多擊/混亂自傷/
  16-thread 隔離由 verifier 獨立探針確認（後續可補 regression）。

