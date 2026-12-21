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

