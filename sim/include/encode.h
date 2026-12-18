/*
 * encode.h — NN 觀測特徵編碼（M4-c）：Entity-Transformer 輸入之單一真相來源
 *
 * 設計基準：.opencode/plans/001-c-sim-architecture.md §7.1——
 *   1. 零訓練/部署特徵漂移：BC 資料集轉換、雲端自我對弈、本機演化組隊與
 *      Showdown 實戰 ONNX 推理 100% 呼叫同一套 C 函式。
 *   2. int32 全圖鑑 ID（鐵則 #1：完整官方資料庫 ID 空間、0=HIDDEN 哨兵、
 *      賽季解禁不變維度）＋ float 連續特徵，Python bindings 以
 *      numpy.frombuffer 零拷貝。
 *   3. OTS/CTS 雙模式：is_ots=1（Reg M-D 正式模式——ruleset_reg_md.json
 *      open_team_sheets=true）＝對手全透明；is_ots=0＝CTS 遮蔽。
 *   4. Schema 版本鎖定：SIM_OBS_SCHEMA_VERSION 寫入資料集標頭與
 *      .onnx custom metadata，載入強制驗證。
 *
 * CTS 遮蔽語意（is_ots=0，對 perspective_side 之對手側）：
 *   - 可見性判定 = 現任 active ／ 已擊倒（faint 必然發生於場上，物種已見）
 *     ／ revealed_moves[side][team_idx] 任一位元設置。未見過之對手板凳：
 *     species/level/types/stats/max_hp/hp 全 0（僅 slot 結構與 fainted 公開）。
 *   - 已見過：species/current_types/level 照實；實算能力值以**種族值**
 *     輸出（SpeciesEntry.base_stats——計畫 §7.1「僅輸出種族值與等級推算」）、
 *     max_hp 以種族值下界估計（base+75，CL 點數未知）；招式/道具/特性/
 *     太晶屬性以 reveal 位元閘控。
 *   - 對手替身僅見存在不見 HP：substitute_hp 壓縮為 0/1（M4-c 複驗 N2）；
 *     active_turns/protect_streak/confusion/taunt 為 log 可推之公開量，照實。
 *   - hp_ratio 之分母恆為**真實 max_hp**（Showdown 對手顯示之百分比亦為
 *     真值）——與 CTS 之 max_hp 估計欄（base+75）不可互相還原，屬刻意
 *     設計（M4-c 複驗 N3）：ratio 是可見量、max_hp 是信念量。
 *   - 兩模式共通之私有資訊（依 Showdown 語意）：**對手 pp/maxpp 一律 0**
 *     （OTS 亦不顯示對手 PP）。
 *
 * revealed_moves（CTS 資料源）現況：BattleState.revealed_moves 欄位為
 * M1 骨架保留、**引擎尚未寫入**（turn.c 無任何寫入點）——CTS 位元目前由
 * 呼叫端/測試自設；引擎事件驅動寫入（出招→招式、觸發→道具/特性、宣告→
 * 太晶）屬後續批次（需對 Showdown 揭露語意逐一錨定）。
 *
 * 場地/陣營/全局資訊（天氣、場地、戲法空間、牆、釘、我方與對方側條件、
 * 勝場數）為公開資訊，兩模式皆照實輸出（含對手側——Showdown 場上效果
 * 雙方可見）。
 *
 * 佈局（EncodedObservation，offset 常數見下方 enum——bindings/ONNX
 * 消費端以本檔為唯一佈局契約）：
 *   ids[]   (OBS_ID_DIM=234)：[ally 6 隻 ×17][foe 6 隻 ×17][全局 30]
 *     mon 塊（17）：0 species 1 forme 2 ability 3 item 4 tera_type
 *       （0..18；OBS_TERA_HIDDEN=255）5..8 moves[4]（0=未知/未帶）
 *       9 level 10 status_code（SECONDARY_STATUS_*，0=無）
 *       11 status_counter（slp 剩餘次數/frz 倒數/tox 段數）
 *       12 active_pos（-1 板凳；0/1 場上槽）13 fainted
 *       14 last_move_id 15 type0 16 type1
 *     全局（30）：[ally 側 9] tailwind/reflect/light_screen/aurora_veil/
 *       safeguard/mist/hazard_flags/side_turn_flags/team_mechanic_flags
 *       ＋[foe 側 9 同序]＋[場地 8] weather/weather_turns/terrain/
 *       terrain_turns/trick_room/gravity/magic_room/wonder_room
 *       ＋[1] turn ＋[3] bo3 wins_ally/wins_foe/game_index
 *   floats[](OBS_FLOAT_DIM=336)：mon 塊（28）：
 *     0 hp_ratio 1 max_hp 2..7 stats[6]（CTS 已見＝種族值）8..14 boosts[7]
 *     （場上能力階級公開；板凳由引擎不變量恆 0）15..18 pp[4]（對手恆 0）
 *     19..22 maxpp[4]（對手恆 0）23 substitute_hp（**ally 精確／
 *     非ally 壓縮 0/1**——bindings 勿當精確值讀）24 active_turns
 *     25 protect_streak 26 confusion_turns 27 taunt_turns
 */
#ifndef SIM_ENCODE_H
#define SIM_ENCODE_H

#include <stdint.h>
#include "api.h"

#ifdef __cplusplus
extern "C" {
#endif

#define SIM_OBS_SCHEMA_VERSION 1

/* 太晶屬性之未知哨兵（0..18 為有效屬性、0=Normal——故 255 表未揭露）。 */
#define OBS_TERA_HIDDEN 255

/* bo3 跨場脈絡（8 bytes；NULL = 全零語意）。wins 為**絕對側**索引
 * [side0, side1]；編碼時換位為 perspective-relative（ally 在前）。
 * reserved 為契約保留欄——編碼端**一律忽略**（不驗證、不外洩）。 */
typedef struct {
    uint8_t wins[2];
    uint8_t game_index;   /* bo3 第幾場（1 起；0 = 非 bo3 語境） */
    uint8_t reserved[5];
} CrossGameContext;

_Static_assert(sizeof(CrossGameContext) == 8, "CrossGameContext must be 8 bytes");

/* 佈局維度（bindings 消費端讀取後重排為 [N, C] 張量）。 */
enum {
    OBS_MON_IDS    = 17,
    OBS_MON_FLOATS = 28,
    OBS_SIDE_IDS   = 9,
    OBS_FIELD_IDS  = 8,
    OBS_GLOBAL_IDS = 2 * OBS_SIDE_IDS + OBS_FIELD_IDS + 4,   /* 側×2+場地+turn+bo3×3 */
    OBS_ID_DIM     = 2 * TEAM_SIZE * OBS_MON_IDS + OBS_GLOBAL_IDS,   /* 234 */
    OBS_FLOAT_DIM  = 2 * TEAM_SIZE * OBS_MON_FLOATS                  /* 336 */
};

typedef struct {
    int32_t ids[OBS_ID_DIM];
    float   floats[OBS_FLOAT_DIM];
} EncodedObservation;

_Static_assert(sizeof(EncodedObservation) ==
                   (OBS_ID_DIM + OBS_FLOAT_DIM) * 4,
               "EncodedObservation must be 2280 bytes (schema 1)");

/* 單一狀態編碼（純函式：不更動 s；同輸入同輸出）。
 * perspective_side=0/1 決定 ally/foe 塊次序；is_ots 見檔註。
 * 回傳 SIM_OK／SIM_ERR_NOT_INIT／SIM_ERR_ARGS。 */
int  sim_encode_observation(const BattleState* s, uint8_t perspective_side,
                            uint8_t is_ots, const CrossGameContext* bo3_ctx,
                            EncodedObservation* out);

/* 批次平行編碼（OpenMP；每元素純函式——執行緒數不影響結果）。
 * perspective_sides[i] 對應 states[i]；bo3_ctx 全批共用（NULL=全零）。 */
int  sim_encode_batch(const BattleState* states,
                      const uint8_t* perspective_sides,
                      uint8_t is_ots, int n,
                      const CrossGameContext* bo3_ctx,
                      EncodedObservation* out_batch);

#ifdef __cplusplus
}
#endif

#endif /* SIM_ENCODE_H */
