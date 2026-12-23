"""sim.py — sim.dll 之 ctypes 綁定（M4-d）

佈局唯一契約 = sim/include/*.h（state.h / turn.h / api.h / encode.h）；
本檔之 ctypes 鏡像以 _size assert 鎖死——C 端 ABI 任何漂移在 import
當下即炸（map-sim-engine §3）。零拷貝原則：所有批次輸出以
numpy.frombuffer 直接共享 C 端緩衝（structured dtype 單欄位索引為
strided view，非 copy）。

用法：
    from bindings import Sim, Teams
    with Sim() as sim:                      # 預設載入 <repo>/sim/sim.dll
        st = sim.reset(Teams.A, Teams.B, (0, 1, 0, 1), seed=42)
        rc = sim.step(st, sim.default_choice())      # 0 / -3 契約同 turn.h
        ids, floats = sim.encode(st, perspective=0)  # int32[234] / float32[336]
        results = sim.rollout_batch(Teams.A, Teams.B, (0, 1, 0, 1),
                                    base_seed=0xC0FFEE42, n_games=256)
"""
from __future__ import annotations

import ctypes
import os
from pathlib import Path

import numpy as np

# ---- 維度常數（encode.h / state.h 契約） ---------------------------------
TEAM_SIZE = 6
MOVE_SLOTS = 4
OBS_ID_DIM = 234
OBS_FLOAT_DIM = 336
ENC_OBS_BYTES = (OBS_ID_DIM + OBS_FLOAT_DIM) * 4   # 2280

_REPO_ROOT = Path(__file__).resolve().parent.parent

# ---- 結構體鏡像（欄位序/型別 = C 標頭逐一對應；size assert 鎖 ABI）--------


class MonConfig(ctypes.Structure):
    _fields_ = [
        ("species_id", ctypes.c_uint16),
        ("item_id", ctypes.c_uint16),
        ("ability_id", ctypes.c_uint16),
        ("moves", ctypes.c_uint16 * MOVE_SLOTS),
        ("forme_id", ctypes.c_uint8),
        ("level", ctypes.c_uint8),
        ("evs", ctypes.c_uint8 * 6),
        ("ivs", ctypes.c_uint8 * 6),
        ("nature_id", ctypes.c_uint8),
        ("tera_type", ctypes.c_uint8),
        ("happiness", ctypes.c_uint8),
        ("gender", ctypes.c_uint8),
    ]


class VolatileCounters(ctypes.Structure):
    _fields_ = [
        ("substitute_hp", ctypes.c_uint16),
        ("last_move_id", ctypes.c_uint16),
        ("active_turns", ctypes.c_uint8),
        ("protect_streak", ctypes.c_uint8),
        ("locked_move_slot", ctypes.c_uint8),
        ("boosted_stat_info", ctypes.c_uint8),
        ("confusion_turns", ctypes.c_uint8),
        ("taunt_turns", ctypes.c_uint8),
        ("encore_info", ctypes.c_uint8),
        ("disable_info", ctypes.c_uint8),
        ("perish_yawn", ctypes.c_uint8),
        ("trap_throat_syrup", ctypes.c_uint8),
        ("thrash_charge_info", ctypes.c_uint8),
        ("cud_chew_berry_arg", ctypes.c_uint8),
        ("active_move_actions", ctypes.c_uint8),
        ("last_move_target", ctypes.c_uint8),
    ]


class MonState(ctypes.Structure):
    _fields_ = [
        ("cfg", MonConfig),
        ("current_species_id", ctypes.c_uint16),
        ("current_forme_id", ctypes.c_uint8),
        ("current_types", ctypes.c_uint8 * 2),
        ("current_ability_id", ctypes.c_uint16),
        ("current_item_id", ctypes.c_uint16),
        ("max_hp", ctypes.c_uint16),
        ("hp", ctypes.c_uint16),
        ("stats", ctypes.c_uint16 * 6),
        ("boosts", ctypes.c_int8 * 7),
        ("status", ctypes.c_uint8),
        ("pp", ctypes.c_uint8 * MOVE_SLOTS),
        ("maxpp", ctypes.c_uint8 * MOVE_SLOTS),
        ("stellar_boosted_mask", ctypes.c_uint32),
        ("volatile_flags", ctypes.c_uint64),
        ("vol", VolatileCounters),
        # M3f Transform／Imposter（state.h 尾端擴充：112B → 128B）
        ("transformed", ctypes.c_uint8),
        ("pre_forme_id", ctypes.c_uint8),
        ("pre_species_id", ctypes.c_uint16),
        ("pre_ability_id", ctypes.c_uint16),
        ("saved_pp", ctypes.c_uint8 * MOVE_SLOTS),
        ("saved_maxpp", ctypes.c_uint8 * MOVE_SLOTS),
        ("trans_moves", ctypes.c_uint16 * MOVE_SLOTS),
    ]


class SideState(ctypes.Structure):
    _fields_ = [
        ("tailwind_turns", ctypes.c_uint8),
        ("reflect_turns", ctypes.c_uint8),
        ("light_screen_turns", ctypes.c_uint8),
        ("aurora_veil_turns", ctypes.c_uint8),
        ("safeguard_turns", ctypes.c_uint8),
        ("mist_turns", ctypes.c_uint8),
        ("hazard_flags", ctypes.c_uint8),
        ("side_turn_flags", ctypes.c_uint8),
        ("team_mechanic_flags", ctypes.c_uint8),
        ("selected_order", ctypes.c_uint8 * 4),
        ("reserved", ctypes.c_uint8 * 3),
    ]


class FieldState(ctypes.Structure):
    _fields_ = [
        ("weather", ctypes.c_uint8),
        ("weather_turns", ctypes.c_uint8),
        ("terrain", ctypes.c_uint8),
        ("terrain_turns", ctypes.c_uint8),
        ("trick_room_turns", ctypes.c_uint8),
        ("gravity_turns", ctypes.c_uint8),
        ("magic_room_turns", ctypes.c_uint8),
        ("wonder_room_turns", ctypes.c_uint8),
    ]


class SimRng(ctypes.Union):
    _fields_ = [("raw", ctypes.c_uint64 * 2)]


class BattleState(ctypes.Structure):
    _fields_ = [
        ("mons", (MonState * TEAM_SIZE) * 2),
        ("active_slots", (ctypes.c_int8 * 2) * 2),
        ("sides", SideState * 2),
        ("field", FieldState),
        ("turn", ctypes.c_uint16),
        ("revealed_moves", (ctypes.c_uint16 * TEAM_SIZE) * 2),
        ("rng", SimRng),
        ("phase", ctypes.c_uint8),
        ("game_over", ctypes.c_uint8),
        ("winner", ctypes.c_int8),
        ("reserved", ctypes.c_uint8),
    ]


class JointAction(ctypes.Structure):
    _fields_ = [
        ("kind", ctypes.c_uint8),
        ("move_slot", ctypes.c_uint8),
        ("target_side", ctypes.c_uint8),
        ("target_slot", ctypes.c_uint8),
        ("mega", ctypes.c_uint8),
        ("tera", ctypes.c_uint8),
        ("switch_team_idx", ctypes.c_uint8),
        ("reserved", ctypes.c_uint8),
    ]


class JointChoice(ctypes.Structure):
    _fields_ = [("act", (JointAction * 2) * 2)]


class SideActionMask(ctypes.Structure):
    _fields_ = [
        ("move_mask", ctypes.c_uint8 * 2),
        ("switch_mask", ctypes.c_uint8 * 2),
        ("mega_mask", ctypes.c_uint8),
        ("tera_mask", ctypes.c_uint8),
        ("reserved", ctypes.c_uint8 * 2),
    ]


class DamagePreview(ctypes.Structure):
    """sim_damage_preview 輸出（api.h DamagePreview，12 bytes）。"""
    _fields_ = [
        ("dmg_min", ctypes.c_uint16),
        ("dmg_max", ctypes.c_uint16),
        ("dmg_mean", ctypes.c_uint16),
        ("hit_pct", ctypes.c_uint8),
        ("flags", ctypes.c_uint8),
        ("category", ctypes.c_uint8),
        ("reserved", ctypes.c_uint8 * 3),
    ]


PREVIEW_FLAG_IMMUNE = 0x01
PREVIEW_FLAG_SPREAD = 0x02
PREVIEW_FLAG_DAMAGING = 0x04
PREVIEW_FLAG_STATUS = 0x08
PREVIEW_FLAG_MULTIHIT = 0x10


class RolloutResult(ctypes.Structure):
    _fields_ = [
        ("winner", ctypes.c_int8),
        ("turns", ctypes.c_uint16),
        ("choice_retries", ctypes.c_uint16),
        ("checksum", ctypes.c_uint32),
    ]


class CrossGameContext(ctypes.Structure):
    _fields_ = [
        ("wins", ctypes.c_uint8 * 2),
        ("game_index", ctypes.c_uint8),
        ("reserved", ctypes.c_uint8 * 5),
    ]


class EncodedObservation(ctypes.Structure):
    _fields_ = [
        ("ids", ctypes.c_int32 * OBS_ID_DIM),
        ("floats", ctypes.c_float * OBS_FLOAT_DIM),
    ]


def _assert_abis() -> None:
    """ABI 鎖：兩層——
    (1) sizeof 與 C 端 _Static_assert 同值；
    (2) **逐欄位 offset 期望表**（複驗 N1：sizeof 對同尺寸欄序對調盲
        ——M4-d 突變實測 5 類對調存活，offset 表全欄鎖後任一對調必炸）。
    期望值 = C 端 offsetof（複驗員以真實標頭 probe 逐一實測核對）。
    任何一條失敗 = sim/include/*.h 變更未同步本鏡像。"""
    sizes = [
        (MonConfig, 32), (VolatileCounters, 18), (MonState, 128),
        (SideState, 16), (FieldState, 8), (SimRng, 16),
        (BattleState, 1632), (JointAction, 8), (JointChoice, 32),
        (SideActionMask, 8), (DamagePreview, 12), (RolloutResult, 12),
        (CrossGameContext, 8), (EncodedObservation, ENC_OBS_BYTES),
    ]
    for cls, size in sizes:
        got = ctypes.sizeof(cls)
        if got != size:
            raise AssertionError(
                f"ABI 漂移：{cls.__name__} C 端 {size}B vs ctypes {got}B"
                "——sim/include/*.h 已變更，須同步 bindings/sim.py 鏡像")
    offsets = {
        MonConfig: {
            "species_id": 0, "item_id": 2, "ability_id": 4, "moves": 6,
            "forme_id": 14, "level": 15, "evs": 16, "ivs": 22,
            "nature_id": 28, "tera_type": 29, "happiness": 30, "gender": 31,
        },
        VolatileCounters: {
            "substitute_hp": 0, "last_move_id": 2, "active_turns": 4,
            "protect_streak": 5, "locked_move_slot": 6,
            "boosted_stat_info": 7, "confusion_turns": 8, "taunt_turns": 9,
            "encore_info": 10, "disable_info": 11, "perish_yawn": 12,
            "trap_throat_syrup": 13, "thrash_charge_info": 14,
            "cud_chew_berry_arg": 15, "active_move_actions": 16,
            "last_move_target": 17,
        },
        MonState: {
            "cfg": 0, "current_species_id": 32, "current_forme_id": 34,
            "current_types": 35, "current_ability_id": 38,
            "current_item_id": 40, "max_hp": 42, "hp": 44, "stats": 46,
            "boosts": 58, "status": 65, "pp": 66, "maxpp": 70,
            "stellar_boosted_mask": 76, "volatile_flags": 80, "vol": 88,
            # M3f Transform tail（C offsetof probe 實測）
            "transformed": 106, "pre_forme_id": 107,
            "pre_species_id": 108, "pre_ability_id": 110,
            "saved_pp": 112, "saved_maxpp": 116, "trans_moves": 120,
        },
        SideState: {
            "tailwind_turns": 0, "reflect_turns": 1, "light_screen_turns": 2,
            "aurora_veil_turns": 3, "safeguard_turns": 4, "mist_turns": 5,
            "hazard_flags": 6, "side_turn_flags": 7,
            "team_mechanic_flags": 8, "selected_order": 9, "reserved": 13,
        },
        FieldState: {
            "weather": 0, "weather_turns": 1, "terrain": 2,
            "terrain_turns": 3, "trick_room_turns": 4, "gravity_turns": 5,
            "magic_room_turns": 6, "wonder_room_turns": 7,
        },
        BattleState: {
            "mons": 0, "active_slots": 1536, "sides": 1540, "field": 1572,
            "turn": 1580, "revealed_moves": 1582, "rng": 1608,
            "phase": 1624, "game_over": 1625, "winner": 1626,
            "reserved": 1627,
        },
        JointAction: {
            "kind": 0, "move_slot": 1, "target_side": 2, "target_slot": 3,
            "mega": 4, "tera": 5, "switch_team_idx": 6, "reserved": 7,
        },
        JointChoice: {"act": 0},
        SideActionMask: {
            "move_mask": 0, "switch_mask": 2, "mega_mask": 4,
            "tera_mask": 5, "reserved": 6,
        },
        # C offsetof probe 實測（DamagePreview 12B）
        DamagePreview: {
            "dmg_min": 0, "dmg_max": 2, "dmg_mean": 4, "hit_pct": 6,
            "flags": 7, "category": 8, "reserved": 9,
        },
        RolloutResult: {
            "winner": 0, "turns": 2, "choice_retries": 4, "checksum": 8,
        },
        CrossGameContext: {"wins": 0, "game_index": 2, "reserved": 3},
        EncodedObservation: {"ids": 0, "floats": 936},
    }
    for cls, fields in offsets.items():
        for name, off in fields.items():
            got = getattr(cls, name).offset
            if got != off:
                raise AssertionError(
                    f"ABI offset 漂移：{cls.__name__}.{name}"
                    f" C 端 {off} vs ctypes {got}"
                    "——sim/include/*.h 已變更，須同步 bindings/sim.py 鏡像")


_assert_abis()

# ---- numpy dtypes（零拷貝視圖；offsets 由 ctypes 鏡像導出——與欄序
# 機械耦合，杜绝手抄常數漂移（複驗 N1））------------------------------------
ROLLOUT_DTYPE = np.dtype({
    "names": ["winner", "turns", "choice_retries", "checksum"],
    "formats": ["i1", "u2", "u2", "u4"],
    "offsets": [RolloutResult.winner.offset, RolloutResult.turns.offset,
                RolloutResult.choice_retries.offset,
                RolloutResult.checksum.offset],
    "itemsize": ctypes.sizeof(RolloutResult),   # 12（含 padding——B1 教訓）
})
ENC_DTYPE = np.dtype({
    "names": ["ids", "floats"],
    "formats": [(np.int32, (OBS_ID_DIM,)), (np.float32, (OBS_FLOAT_DIM,))],
    "offsets": [EncodedObservation.ids.offset,
                EncodedObservation.floats.offset],
    "itemsize": ENC_OBS_BYTES,
})

JOINT_NONE, JOINT_MOVE, JOINT_SWITCH = 0, 1, 2


def _make_mon(species: int, ability: int, moves: tuple) -> MonConfig:
    """api_teams.h 之 API_MON 便捷建構鏡像（CL 點數 16/16/10/10/10/4）。"""
    c = MonConfig()
    c.species_id, c.item_id, c.ability_id = species, 0, ability
    for i, mv in enumerate(moves):
        c.moves[i] = mv
    c.forme_id, c.level = 0, 50
    c.evs[0], c.evs[1] = 16, 16
    c.evs[2], c.evs[3], c.evs[4] = 10, 10, 10
    c.evs[5] = 4
    return c


class Teams:
    """與 sim/tests/api_teams.h 逐 byte 相同之 Reg M-D 雙隊（rollout 指紋
    之跨語言鎖依賴此一致性——物種/招式/能力值點數全同）。"""

    A = (
        _make_mon(445, 24, (89, 157, 258, 182)),    # Garchomp / Rough Skin
        _make_mon(149, 39, (127, 58, 261, 182)),    # Dragonite / Inner Focus
        _make_mon(130, 22, (127, 258, 439, 182)),   # Gyarados / Intimidate
        _make_mon(143, 47, (34, 89, 258, 182)),     # Snorlax / Thick Fat
        _make_mon(115, 48, (268, 405, 34, 258)),    # Kangaskhan / Early Bird
        _make_mon(142, 46, (157, 258, 89, 182)),    # Aerodactyl / Pressure
    )
    B = (
        _make_mon(1000, 283, (263, 94, 202, 182)),  # Gholdengo
        _make_mon(1018, 5, (57, 85, 258, 182)),      # Archaludon / Sturdy
        _make_mon(1019, 306, (202, 188, 58, 182)),  # Hydrapple
        _make_mon(1013, 299, (202, 263, 53, 182)),  # Sinistcha / Hospitality
        _make_mon(970, 295, (188, 262, 94, 182)),   # Glimmora / Toxic Debris
        _make_mon(121, 30, (57, 58, 85, 94)),       # Starmie / Natural Cure
    )

    @classmethod
    def array(cls, team) -> "MonConfig * TEAM_SIZE":
        arr = (MonConfig * TEAM_SIZE)()
        for i, m in enumerate(team):
            arr[i] = m
        return arr


class Sim:
    """sim.dll 之 Python 門面。生命週期：open→init 一次（平行區外）、
    close→shutdown；with 陳述式保證釋放。"""

    def __init__(self, static_dir: str | os.PathLike | None = None,
                 ruleset: bool = True,
                 dll_path: str | os.PathLike | None = None) -> None:
        dll_path = Path(dll_path) if dll_path else _REPO_ROOT / "sim" / "sim.dll"
        if not dll_path.exists():
            raise FileNotFoundError(
                f"{dll_path} 不存在——先 `mingw32-make dll`（sim/Makefile）")
        self._lib = ctypes.CDLL(str(dll_path))
        self._static_dir = (Path(static_dir) if static_dir
                            else _REPO_ROOT / "data" / "static")
        L = self._lib
        u8, u64 = ctypes.c_uint8, ctypes.c_uint64
        L.sim_init.argtypes = [ctypes.c_char_p, ctypes.c_char_p]
        L.sim_init.restype = ctypes.c_int
        L.sim_shutdown.argtypes = []
        L.sim_db.argtypes = []
        L.sim_ruleset_active.argtypes = []
        L.sim_ruleset_active.restype = ctypes.c_int
        L.sim_db.argtypes = []
        L.sim_db.restype = ctypes.c_void_p   # 複驗 N4：防 c_int 截斷指標
        L.sim_seed_words.argtypes = [u64, ctypes.POINTER(ctypes.c_uint32)]
        L.sim_reset.argtypes = [
            ctypes.POINTER(MonConfig * TEAM_SIZE),
            ctypes.POINTER(MonConfig * TEAM_SIZE),
            ctypes.POINTER(ctypes.c_int), u64,
            ctypes.POINTER(BattleState)]
        L.sim_reset.restype = ctypes.c_int
        L.sim_step.argtypes = [ctypes.POINTER(BattleState),
                               ctypes.POINTER(JointChoice), ctypes.c_void_p]
        L.sim_step.restype = ctypes.c_int
        L.sim_step_forced_rolls.argtypes = [
            ctypes.POINTER(BattleState), ctypes.POINTER(JointChoice),
            ctypes.c_uint64, ctypes.c_uint32]
        L.sim_step_forced_rolls.restype = ctypes.c_int
        L.sim_replace_apply.argtypes = [ctypes.POINTER(BattleState),
                                        ctypes.c_int, ctypes.c_int,
                                        ctypes.c_int]
        L.sim_replace_apply.restype = ctypes.c_int
        L.sim_replace_commit.argtypes = [ctypes.POINTER(BattleState)]
        L.sim_replace_commit.restype = ctypes.c_int
        L.sim_legal_actions.argtypes = [ctypes.POINTER(BattleState), u8,
                                        ctypes.POINTER(SideActionMask)]
        L.sim_legal_actions.restype = ctypes.c_int
        L.sim_damage_preview.argtypes = [
            ctypes.POINTER(BattleState), u8, u8, u8, u8, u8,
            ctypes.POINTER(DamagePreview)]
        L.sim_damage_preview.restype = ctypes.c_int
        L.sim_rollout_batch.argtypes = [
            ctypes.POINTER(MonConfig * TEAM_SIZE),
            ctypes.POINTER(MonConfig * TEAM_SIZE),
            ctypes.POINTER(ctypes.c_int), u64,
            ctypes.c_int, ctypes.c_int,
            ctypes.POINTER(RolloutResult)]
        L.sim_rollout_batch.restype = ctypes.c_int
        L.sim_encode_observation.argtypes = [
            ctypes.POINTER(BattleState), u8, u8,
            ctypes.POINTER(CrossGameContext),
            ctypes.POINTER(EncodedObservation)]
        L.sim_encode_observation.restype = ctypes.c_int
        L.sim_encode_batch.argtypes = [
            ctypes.POINTER(BattleState), ctypes.POINTER(u8), u8, ctypes.c_int,
            ctypes.POINTER(CrossGameContext),
            ctypes.POINTER(EncodedObservation)]
        L.sim_encode_batch.restype = ctypes.c_int

        ruleset_path = (str(self._static_dir / "ruleset_reg_md.bin")
                        if ruleset else None)
        rc = L.sim_init(str(self._static_dir / "staticdb.bin").encode(),
                        ruleset_path.encode() if ruleset_path else None)
        if rc != 0:
            raise RuntimeError(f"sim_init 失敗：{rc}（static_dir={self._static_dir}）")

    # -- 生命週期 ----------------------------------------------------------
    def shutdown(self) -> None:
        self._lib.sim_shutdown()

    def ruleset_active(self) -> bool:
        return self._lib.sim_ruleset_active() != 0

    def db_handle(self) -> int:
        """C 端 staticdb handle 之原生位址（api.h：供 bindings 查表；
        0 = 未 init）。StaticDB 內部為指標結構（跨邊界 ABI 不入平坦
        契約）——查表以 ctypes.cast 自行定義唯讀視圖。"""
        return self._lib.sim_db() or 0

    def __enter__(self) -> "Sim":
        return self

    def __exit__(self, *_exc) -> None:
        self.shutdown()

    # -- step 面 -----------------------------------------------------------
    def reset(self, teams_a, teams_b, leads=(0, 1, 0, 1), seed: int = 0
              ) -> BattleState:
        if len(leads) != 4:
            raise ValueError(f"leads 須 4 元素 [a0,a1,b0,b1]，實得 {leads!r}")
        ta = Teams.array(teams_a) if not isinstance(
            teams_a, (MonConfig * TEAM_SIZE)) else teams_a
        tb = Teams.array(teams_b) if not isinstance(
            teams_b, (MonConfig * TEAM_SIZE)) else teams_b
        leads_arr = (ctypes.c_int * 4)(*leads)
        st = BattleState()
        rc = self._lib.sim_reset(ta, tb, leads_arr, u64_seed(seed),
                                 ctypes.byref(st))
        if rc != 0:
            raise ValueError(f"sim_reset 失敗：{rc}（leads={leads}）")
        return st

    def step(self, state: BattleState, choice: JointChoice) -> int:
        """回傳碼同 turn.h：0 成功；-3 choice 無效（狀態不動、可重送）。
        注意（api.h 契約）：C 端對非法 action 欄位**就地清零**（const
        轉型防禦）——傳入的 choice 於 -3 路徑可能被改寫，重送前應重建。"""
        return self._lib.sim_step(ctypes.byref(state), ctypes.byref(choice),
                                  None)

    def step_forced_rolls(self, state: BattleState, choice: JointChoice,
                          rolls) -> int:
        """C0: like step() but force the i-th damage roll_idx (0..15) in
        order from `rolls` (list/tuple of 0..15, max 16); remaining rolls use
        natural PRNG. Natural random() draws stay unchanged when control flow
        is unchanged (no extra KO/berry/Sturdy branch from forced damage)."""
        rolls = list(rolls)
        if len(rolls) > 16:
            raise ValueError("rolls length must be <= 16")
        packed = 0
        for i, r in enumerate(rolls):
            r = int(r)
            if not (0 <= r <= 15):
                raise ValueError(f"roll[{i}] must be 0..15, got {r}")
            packed |= (r & 0xF) << (4 * i)
        return self._lib.sim_step_forced_rolls(
            ctypes.byref(state), ctypes.byref(choice),
            ctypes.c_uint64(packed), ctypes.c_uint32(len(rolls)))

    def replace_apply(self, state: BattleState, side: int, slot: int,
                      team_idx: int) -> int:
        return self._lib.sim_replace_apply(ctypes.byref(state), side, slot,
                                           team_idx)

    def replace_commit(self, state: BattleState) -> int:
        return self._lib.sim_replace_commit(ctypes.byref(state))

    def legal_actions(self, state: BattleState, side: int) -> SideActionMask:
        mask = SideActionMask()
        rc = self._lib.sim_legal_actions(ctypes.byref(state), side,
                                          ctypes.byref(mask))
        if rc != 0:
            raise ValueError(f"sim_legal_actions 失敗：{rc}")
        return mask

    def damage_preview(self, state: BattleState, attacker_side: int,
                       attacker_slot: int, move_slot: int,
                       defender_side: int, defender_slot: int
                       ) -> "DamagePreview | None":
        """當前狀態下 attacker 以 move_slot 打 defender 之傷害/命中預覽。

        唯讀、不消耗 PRNG；非法參數或空槽回傳 None（C 回 SIM_ERR_ARGS）。"""
        out = DamagePreview()
        rc = self._lib.sim_damage_preview(
            ctypes.byref(state), int(attacker_side), int(attacker_slot),
            int(move_slot), int(defender_side), int(defender_slot),
            ctypes.byref(out))
        if rc != 0:
            return None
        return out

    def move_damage_features(self, state: BattleState, perspective: int,
                             is_ots: bool = True) -> np.ndarray:
        """[2,4,2,5] 傷害/命中特徵（供 model/ONNX move_damage 輸入）。

        槽位/招式維度與 obs 視角一致：slot=ally active 0/1、move=招式槽
        0..3、foe=敵方 active 0/1；通道 = [mean_dmg/hp, min_dmg/hp,
        max_dmg/hp, hit_pct/100, flags/31]（clamp 上限 10）。
        is_ots=False（CTS）時回傳全 0：避免經由傷害預覽洩漏對手未揭示配置。
        """
        out = np.zeros((2, 4, 2, 5), dtype=np.float32)
        if not is_ots:
            return out
        enemy = 1 - int(perspective)
        for slot in range(2):
            ai = int(state.active_slots[int(perspective)][slot])
            if ai < 0 or int(state.mons[int(perspective)][ai].hp) == 0:
                continue
            for ms in range(4):
                for d in range(2):
                    di = int(state.active_slots[enemy][d])
                    if di < 0 or int(state.mons[enemy][di].hp) == 0:
                        continue
                    p = self.damage_preview(state, int(perspective), slot,
                                            ms, enemy, d)
                    if p is None:
                        continue
                    hp = max(1, int(state.mons[enemy][di].hp))
                    out[slot, ms, d, 0] = min(p.dmg_mean / hp, 10.0)
                    out[slot, ms, d, 1] = min(p.dmg_min / hp, 10.0)
                    out[slot, ms, d, 2] = min(p.dmg_max / hp, 10.0)
                    out[slot, ms, d, 3] = p.hit_pct / 100.0
                    out[slot, ms, d, 4] = p.flags / 31.0
        return out

    # -- 批次面（零拷貝）---------------------------------------------------
    def rollout_batch(self, teams_a, teams_b, leads=(0, 1, 0, 1),
                      base_seed: int = 0, n_games: int = 256,
                      max_turns: int = 300) -> np.ndarray:
        """同 seed 同對局（與 C 端逐 byte 一致）；回傳 structured
        ndarray（winner/turns/choice_retries/checksum）——零拷貝**共享
        本次呼叫之 C 緩衝**（每次呼叫新建緩衝、互不影響；回傳陣列與其
        base 別名同一記憶體——寫入即改動共享緩衝，消費端應視為唯讀或
        自行 .copy()）。"""
        if not isinstance(n_games, int) or n_games <= 0:
            raise ValueError(f"n_games 須正整數，實得 {n_games!r}")
        if len(leads) != 4:
            raise ValueError(f"leads 須 4 元素，實得 {leads!r}")
        ta = Teams.array(teams_a) if not isinstance(
            teams_a, (MonConfig * TEAM_SIZE)) else teams_a
        tb = Teams.array(teams_b) if not isinstance(
            teams_b, (MonConfig * TEAM_SIZE)) else teams_b
        leads_arr = (ctypes.c_int * 4)(*leads)
        out = (RolloutResult * n_games)()
        rc = self._lib.sim_rollout_batch(ta, tb, leads_arr,
                                         u64_seed(base_seed), n_games,
                                         max_turns, out)
        if rc != 0:
            raise ValueError(f"sim_rollout_batch 失敗：{rc}")
        return np.frombuffer(out, dtype=ROLLOUT_DTYPE, count=n_games)

    def encode(self, state: BattleState, perspective: int = 0,
               is_ots: bool = True,
               bo3: CrossGameContext | None = None
               ) -> tuple[np.ndarray, np.ndarray]:
        """單一觀測 → (int32[234], float32[336])——strided 零拷貝視圖。"""
        obs = EncodedObservation()
        rc = self._lib.sim_encode_observation(
            ctypes.byref(state), perspective, 1 if is_ots else 0,
            ctypes.byref(bo3) if bo3 is not None else None,
            ctypes.byref(obs))
        if rc != 0:
            raise ValueError(f"sim_encode_observation 失敗：{rc}")
        arr = np.frombuffer(obs, dtype=ENC_DTYPE, count=1)
        return arr["ids"][0], arr["floats"][0]

    def encode_batch(self, states, perspectives, is_ots: bool = True,
                     bo3: CrossGameContext | None = None) -> np.ndarray:
        """批次 → structured ndarray（單欄位索引為 strided view：
        arr["ids"] (N,234) int32、arr["floats"] (N,336) float32）。
        states 為 BattleState 陣列（ctypes 連續）；perspectives 長度 N。"""
        n = len(perspectives)
        persp = (ctypes.c_uint8 * n)(*perspectives)
        out = (EncodedObservation * n)()
        rc = self._lib.sim_encode_batch(states, persp,
                                        1 if is_ots else 0, n,
                                        ctypes.byref(bo3) if bo3 is not None
                                        else None, out)
        if rc != 0:
            raise ValueError(f"sim_encode_batch 失敗：{rc}")
        return np.frombuffer(out, dtype=ENC_DTYPE, count=n)

    # -- 便捷 ---------------------------------------------------------------
    def default_choice(self, kind: int = JOINT_NONE) -> JointChoice:
        ch = JointChoice()
        for s in range(2):
            for k in range(2):
                ch.act[s][k].kind = kind
                ch.act[s][k].target_side = 0xFF
        return ch


def u64_seed(seed: int) -> ctypes.c_uint64:
    return ctypes.c_uint64(seed & 0xFFFFFFFFFFFFFFFF)
