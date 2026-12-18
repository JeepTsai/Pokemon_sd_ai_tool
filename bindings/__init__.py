"""bindings — Python ↔ C 綁定層（M4-d；ctypes + numpy 零拷貝）

原則（bindings/README.md）：
- C API 為無狀態 step：battle_state + joint_action → next_battle_state
- 結構體鏡像以 ctypes 定義並以 size assert 鎖定（ABI 漂移即時炸，
  避免手工 offset 計算出錯——佈局唯一契約 = sim/include/*.h）
- 批次 rollout 供訓練端（自我對弈）與組隊端（GA 篩選）共用

依賴：numpy（requirements.txt——本機執行期依賴；訓練依賴一律在
training/requirements-cloud.txt）。
"""
from .sim import Sim, Teams  # noqa: F401
from .sim import (  # noqa: F401
    BattleState, CrossGameContext, EncodedObservation, JointAction,
    JointChoice, MonConfig, RolloutResult, SideActionMask,
    OBS_ID_DIM, OBS_FLOAT_DIM, TEAM_SIZE, MOVE_SLOTS,
)
