"""test_bindings.py — M4-d 綁定層 e2e 驗證

核心鎖：**跨語言確定性**——經 ctypes 的 256 場 rollout 聚合指紋必須
等於 C 端 test_api 釘死值 0x6A1B5E42（同隊/同 leads/同 seed；M3f 重釘）——FFI
結構鏡像、PRNG 路徑、批次語意任一錯誤即爆。另以 OMP_NUM_THREADS=1
子行程重跑同值（執行緒數無關之 OpenMP 確定性）。

用法：python bindings/test_bindings.py（需先 `mingw32-make dll`）。
"""
from __future__ import annotations

import hashlib
import subprocess
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import numpy as np  # noqa: E402

from bindings import Sim, Teams  # noqa: E402
from bindings.sim import (  # noqa: E402
    ENC_DTYPE, JOINT_MOVE, OBS_FLOAT_DIM, OBS_ID_DIM,
)

PASS = 0
FAIL = 0


def check(cond: bool, msg: str) -> None:
    global PASS, FAIL
    if cond:
        PASS += 1
        print(f"  [PASS] {msg}")
    else:
        FAIL += 1
        print(f"  [FAIL] {msg}")


def fnv1a(data: bytes) -> int:
    h = 0x811C9DC5
    for b in data:
        h = ((h ^ b) * 0x01000193) & 0xFFFFFFFF
    return h


def fingerprint_only() -> int:
    with Sim() as sim:
        arr = sim.rollout_batch(Teams.A, Teams.B, (0, 1, 0, 1),
                                 base_seed=0xC0FFEE42, n_games=256,
                                 max_turns=300)
        return fnv1a(arr.tobytes())


def main() -> int:
    print("=== 1. ABI 鏡像（import 即驗；size assert 佈局鎖） ===")
    check(True, "bindings 匯入即過 _assert_abis（14 結構 size 鎖）")

    with Sim() as sim:
        print("=== 2. reset / legal_actions / step ===")
        st = sim.reset(Teams.A, Teams.B, (0, 1, 0, 1), seed=0x1234)
        check(st.mons[0][0].hp == st.mons[0][0].max_hp > 0,
              f"lead 滿血（max_hp={st.mons[0][0].max_hp}）")
        check(st.turn == 1 and st.phase == 1 and st.winner == -1,
              "turn=1 phase=TURN_ACTION winner=-1")
        check(st.active_slots[0][0] == 0 and st.active_slots[1][1] == 1,
              "active_slots=leads")
        check(st.mons[0][0].vol.active_turns == 1,
              "開局 lead active_turns=1（Showdown ctor 口徑）")
        mask = sim.legal_actions(st, 0)
        check(mask.move_mask[0] == 0x0F and mask.switch_mask[0] == 0x3C
              and mask.mega_mask == 0x00 and mask.tera_mask == 0x03,
              f"開局遮罩 move=0x0F switch=0x3C mega=0 tera=0x03")
        ch = sim.default_choice()
        rc = sim.step(st, ch)
        check(rc == 0 and st.turn == 2, "pass-all step → rc 0、turn→2")
        mv = sim.default_choice()
        mv.act[0][0].kind = JOINT_MOVE
        mv.act[0][0].move_slot = 0
        mv.act[0][0].target_side = 1
        mv.act[0][0].target_slot = 0
        rc = sim.step(st, mv)
        check(rc == 0 and st.turn == 3 and st.mons[0][0].pp[0] < 12,
              "出招 step → rc 0、turn→3、pp 扣減")
        # 複驗 N1：非對稱欄抽查（同尺寸欄序對調必爆）——
        # hp<max_hp（M2 hp↔max_hp 對調即反）、species/types/ability 逐欄
        check(st.mons[1][0].hp < st.mons[1][0].max_hp,
              "受擊後 hp<max_hp（非對稱欄抽查）")
        check(st.mons[0][0].current_species_id == 445
              and st.mons[0][0].current_types[0] == 14
              and st.mons[0][0].current_ability_id == 24,
              "species/types/ability 逐欄抽查")

        print("=== 2b. C0 forced damage-roll wrapper ===")

        def _forced_choice():
            c = sim.default_choice()
            c.act[0][0].kind = JOINT_MOVE
            c.act[0][0].move_slot = 2
            c.act[0][0].target_side = 1
            c.act[0][0].target_slot = 0
            return c

        st_p = sim.reset(Teams.A, Teams.B, (0, 1, 0, 1), seed=1234)
        dp = sim.damage_preview(st_p, 0, 0, 2, 1, 0)
        hp0 = st_p.mons[1][0].hp
        sc0 = sim.reset(Teams.A, Teams.B, (0, 1, 0, 1), seed=1234)
        rc0 = sim.step_forced_rolls(sc0, _forced_choice(), [0])
        sc15 = sim.reset(Teams.A, Teams.B, (0, 1, 0, 1), seed=1234)
        rc15 = sim.step_forced_rolls(sc15, _forced_choice(), [15])
        dmg0 = hp0 - sc0.mons[1][0].hp
        dmg15 = hp0 - sc15.mons[1][0].hp
        check(rc0 == 0 and rc15 == 0 and dp is not None
              and dmg0 == dp.dmg_min and dmg15 == dp.dmg_max,
              f"step_forced_rolls 0/15 == preview min/max "
              f"({dmg0}/{dmg15} vs {dp.dmg_min}/{dp.dmg_max})")
        try:
            sim.step_forced_rolls(sc15, _forced_choice(), [16])
            check(False, "roll=16 應 ValueError")
        except ValueError:
            check(True, "roll=16 → ValueError")

        print("=== 3. rollout：跨語言確定性指紋（C 釘死值） ===")
        arr = sim.rollout_batch(Teams.A, Teams.B, (0, 1, 0, 1),
                                base_seed=0xC0FFEE42, n_games=256,
                                max_turns=300)
        fp = fnv1a(arr.tobytes())
        check(fp == 0x6A1B5E42,
              f"256 場聚合指紋 == 0x6A1B5E42（實得 {fp:08x}）")
        check(int(arr["choice_retries"].sum()) == 0, "choice_retries 全 0")
        w = arr["winner"]
        check((w == 0).sum() > 0 and (w == 1).sum() > 0,
              f"雙方皆有勝場（A={(w == 0).sum()} B={(w == 1).sum()}）")
        check(((arr["turns"] >= 1) & (arr["turns"] <= 300)).all(),
              "回合數界內 1..300")

        print("=== 4. encode：OTS/CTS + 批次零拷貝 ===")
        st = sim.reset(Teams.A, Teams.B, (0, 1, 0, 1), seed=42)
        ids, floats = sim.encode(st, perspective=0, is_ots=True)
        check(ids.dtype == np.int32 and ids.shape == (OBS_ID_DIM,)
              and floats.dtype == np.float32
              and floats.shape == (OBS_FLOAT_DIM,),
              f"維度/dtype（ids {ids.shape}/{ids.dtype}、"
              f"floats {floats.shape}/{floats.dtype}）")
        check(ids[0] == 445 and ids[17 * 6] == 1000,
              "ally/foe lead species（foe 塊基 = 17*6）")
        check(floats[0] == 1.0, "滿血 hp_ratio=1.0")
        check(floats[15] > 0 and floats[19] > 0, "ally pp/maxpp 精確")
        ids1, floats1 = sim.encode(st, perspective=1, is_ots=True)
        check(ids1[0] == 1000 and floats1[15] > 0
              and floats1[28 * 6 + 15] == 0.0,
              "視角換位：ally 塊=team B（pp 精確）、foe pp 私有=0")
        # CTS：foe 板凳 idx2 揭露招式槽 0；idx3 全零
        st.revealed_moves[1][2] = 0x0001
        ids2, fl2 = sim.encode(st, perspective=0, is_ots=False)
        foe2 = ids2[17 * (6 + 2):17 * (6 + 2) + 17]  # foe idx2 之 mon 塊
        foe3 = ids2[17 * (6 + 3):17 * (6 + 3) + 17]
        check(foe2[0] == 1019 and foe2[5] == 202 and foe2[6] == 0,
              "CTS 已見：species=1019、僅招 0=202 揭露")
        check(foe3[0] == 0, "CTS 未見板凳：species=0 全遮")
        # 批次：16 狀態 batch == 單發逐一
        n = 16
        states = (type(st) * n)()
        for i in range(n):
            states[i] = sim.reset(Teams.A, Teams.B, (0, 1, 0, 1),
                                  seed=0x100 + i)
        persp = [i & 1 for i in range(n)]
        batch = sim.encode_batch(states, persp, is_ots=True)
        ok = True
        for i in range(n):
            si, sf = sim.encode(states[i], perspective=persp[i],
                                is_ots=True)
            if not (np.array_equal(batch["ids"][i], si)
                    and np.array_equal(batch["floats"][i], sf)):
                ok = False
        check(ok, f"batch[i] == 單發 [i]（{n}/{n}）")
        check(batch["ids"].base is not None
              and ENC_DTYPE.itemsize == 2280,
              "structured 零拷貝（frombuffer 共享 C 緩衝；itemsize 2280）")

        print("=== 5. 錯誤路徑 ===")
        try:
            sim.reset(Teams.A, Teams.B, (0, 9, 0, 1), seed=1)
            check(False, "leads 界外應 ValueError")
        except ValueError:
            check(True, "leads 界外 → ValueError")
        try:
            sim.legal_actions(st, 2)
            check(False, "side 界外應 ValueError")
        except ValueError:
            check(True, "side 界外 → ValueError")

    print("=== 6. OpenMP 確定性（OMP_NUM_THREADS=1 子行程） ===")
    env = dict(os_env := __import__("os").environ)
    env["OMP_NUM_THREADS"] = "1"
    out = subprocess.run(
        [sys.executable, str(Path(__file__)), "--fingerprint"],
        capture_output=True, text=True, env=env, check=True)
    fp1 = int(out.stdout.strip(), 16)
    check(fp1 == 0x6A1B5E42,
          f"1 執行緒子行程指紋 == 0x6A1B5E42（實得 {fp1:08x}）")

    print(f"\n結果：PASS={PASS} FAIL={FAIL}")
    return 0 if FAIL == 0 else 1


if __name__ == "__main__":
    if "--fingerprint" in sys.argv:
        print(f"{fingerprint_only():08x}")
    else:
        sys.exit(main())
