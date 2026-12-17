# bindings/ — Python ↔ C 綁定層

ctypes/cffi 封裝 `sim/` 編譯出的 `.dll` / `.so`。

原則：
- C API 為無狀態 step：`battle_state + joint_action → next_battle_state`
- 結構體以 numpy structured dtype 或 cffi 定義鏡像，避免手工 offset 計算出錯
- 提供批次 rollout 介面，供訓練端（自我對弈）與組隊端（GA 篩選）共用
