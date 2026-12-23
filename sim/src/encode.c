/*
 * encode.c — NN 觀測特徵編碼實作（M4-c；佈局契約見 encode.h）
 *
 * 純函式：不更動 BattleState；同輸入（含 schema 參數）同輸出——
 * 批次與單發結果逐 byte 一致（test_encode 鎖定）。
 * 全域依賴：僅經 sim_db() 讀取 api.c 之 init handle（CTS 種族值查詢），
 * 不新增任何可變全域（OpenMP 各執行緒平行安全）。
 */
#include "encode.h"

#include <string.h>

#include "turn.h"

/* ------------------------------------------------------------------------- */
/* 內部工具                                                                    */
/* ------------------------------------------------------------------------- */

/* status 位元組 → SECONDARY_STATUS_* 碼＋計數（ids.h：bits3..7 互斥旗標、
 * bits0..3 共用計數）。**判斷序有關**（複驗 M4-c B1）：tox 計數於
 * M3d-2 N2 拓寬為 0x0F 後，stage 8..15 之計數 bits 與 STATUS_BRN（bit3）
 * 重疊——使用計數之狀態（tox bit6／frz bit7）必須先於 brn 判；brn/par/psn
 * 為純旗標無計數。slp 無旗標＝純計數（1..3，不觸 bit3）。
 * 引擎執行層之同源碰撞（B3）另立批次修復。 */
static void decode_status(uint8_t status, int32_t* code, int32_t* counter) {
    if (status & STATUS_TOX) {
        *code = SECONDARY_STATUS_TOX;
        *counter = (int32_t)(status & 0x0Fu);
    } else if (status & STATUS_FRZ) {
        *code = SECONDARY_STATUS_FRZ;
        *counter = (int32_t)(status & 0x0Fu);
    } else if (status & STATUS_BRN) {
        *code = SECONDARY_STATUS_BRN;
        *counter = 0;
    } else if (status & STATUS_PAR) {
        *code = SECONDARY_STATUS_PAR;
        *counter = 0;
    } else if (status & STATUS_PSN) {
        *code = SECONDARY_STATUS_PSN;
        *counter = 0;
    } else if ((status & 0x0Fu) != 0u) {
        *code = SECONDARY_STATUS_SLP;
        *counter = (int32_t)(status & 0x0Fu);
    } else {
        *code = SECONDARY_STATUS_NONE;
        *counter = 0;
    }
}

/* CTS 對手可見性（encode.h 檔註之判定）：現任／已擊倒（faint 必在場上）／
 * 任一 reveal 位元。 */
static int cts_mon_visible(const BattleState* s, int side, int team_idx,
                           const MonState* mon) {
    if ((mon->volatile_flags & MON_PERM_FAINTED) != 0u) return 1;
    if (s->active_slots[side][0] == (int8_t)team_idx ||
        s->active_slots[side][1] == (int8_t)team_idx) return 1;
    return s->revealed_moves[side][team_idx] != 0u;
}

/* 單隻編碼：ids/fl 各指向該個體之 17/28 欄位塊。
 * is_ally＝perspective 己方（pp/maxpp 私有可知）；foe_cts＝對手＋CTS 遮蔽。
 * 兩軸分離：OTS 對手（is_ally=0, foe_cts=0）照實但不寫 pp；CTS 對手
 * （0,1）遮蔽。 */
static void encode_mon(const BattleState* s, const StaticDB* db,
                       int side, int team_idx, int is_ally, int foe_cts,
                       int32_t* ids, float* fl) {
    const MonState* mon = &s->mons[side][team_idx];
    const int configured = (mon->cfg.species_id != SPECIES_NONE);
    int visible = 1;
    if (foe_cts) visible = configured && cts_mon_visible(s, side, team_idx, mon);

    if (!configured || (foe_cts && !visible)) {
        /* 未配置（小隊伍空位）或 CTS 未見：全塊保持零（僅 active_pos=-1、
         * fainted 對已死者仍公開——擊倒即已見）。 */
        ids[12] = -1;
        if (configured && (mon->volatile_flags & MON_PERM_FAINTED) != 0u) {
            ids[13] = 1;
        }
        return;
    }

    /* C3 Illusion：對手視角（非 ally）在破功前顯示假冒目標 species/forme/
     * types/ability；state 實際物種/屬性/特性不變（mechanics 用真值）。 */
    int ill_ti = -1;
    if (!is_ally) ill_ti = mon_illusion_target(s, side, mon);
    const MonState* ill_mon = (ill_ti >= 0) ? &s->mons[side][ill_ti] : NULL;
    ids[0] = (int32_t)(ill_mon ? ill_mon->current_species_id
                               : mon->current_species_id);
    ids[1] = (int32_t)(ill_mon ? ill_mon->current_forme_id
                               : mon->current_forme_id);
    /* 招式/道具/特性/太晶：ally 照實；OTS 對手照實；CTS 對手依位元閘控
     * （bits0..3 招式槽、bit4 道具、bit5 特性、bit6 太晶——引擎未寫入、
     * 呼叫端自設，見 encode.h 現況註）。 */
    const uint8_t reveal = s->revealed_moves[side][team_idx];
    ids[2] = (foe_cts && (reveal & 0x20u) == 0u)
                 ? 0 : (int32_t)(ill_mon ? ill_mon->current_ability_id
                                         : mon->current_ability_id);
    ids[3] = (foe_cts && (reveal & 0x10u) == 0u)
                 ? 0 : (int32_t)mon->current_item_id;
    ids[4] = (foe_cts && (reveal & 0x40u) == 0u &&
              (mon->volatile_flags & MON_PERM_TERA) == 0u)
                 ? OBS_TERA_HIDDEN : (int32_t)mon->cfg.tera_type;
    for (int i = 0; i < MOVE_SLOTS; i++) {
        ids[5 + i] = (foe_cts && (reveal & (uint8_t)(1u << i)) == 0u)
                         ? 0 : (int32_t)mon_move_id(mon, i);
    }
    ids[9] = (int32_t)mon->cfg.level;
    decode_status(mon->status, &ids[10], &ids[11]);
    ids[12] = (s->active_slots[side][0] == (int8_t)team_idx)
                  ? 0
                  : ((s->active_slots[side][1] == (int8_t)team_idx) ? 1 : -1);
    ids[13] = ((mon->volatile_flags & MON_PERM_FAINTED) != 0u) ? 1 : 0;
    ids[14] = (int32_t)mon->vol.last_move_id;
    ids[15] = (int32_t)(ill_mon ? ill_mon->current_types[0]
                                : mon->current_types[0]);
    ids[16] = (int32_t)(ill_mon ? ill_mon->current_types[1]
                                : mon->current_types[1]);

    /* floats：hp/能力值——OTS/ally 精確；CTS 已見＝種族值＋max_hp 下界。 */
    fl[0] = (mon->max_hp > 0u) ? (float)mon->hp / (float)mon->max_hp : 0.0f;
    if (foe_cts) {
        const SpeciesEntry* sp =
            staticdb_get_species(db, mon->current_species_id,
                                 mon->current_forme_id);
        if (sp != NULL) {
            fl[1] = (float)(sp->base_stats[STAT_HP] + 75u);
            for (int st = 0; st < STAT_COUNT; st++) {
                fl[2 + st] = (float)sp->base_stats[st];
            }
        }
    } else {
        fl[1] = (float)mon->max_hp;
        for (int st = 0; st < STAT_COUNT; st++) {
            fl[2 + st] = (float)mon->stats[st];
        }
    }
    for (int b = 0; b < BOOST_STAT_COUNT; b++) {
        fl[8 + b] = (float)mon->boosts[b];   /* 場上能力階級公開；板凳恆 0 */
    }
    /* pp/maxpp：**僅己方**可知（Showdown 不顯示對手 PP——OTS 亦然；
     * is_ally 與 foe_cts 兩軸分離：OTS 對手照實其餘欄位、但 pp 恆 0）。 */
    if (is_ally) {
        for (int i = 0; i < MOVE_SLOTS; i++) {
            fl[15 + i] = (float)mon->pp[i];
            fl[19 + i] = (float)mon->maxpp[i];
        }
    }
    fl[23] = is_ally ? (float)mon->vol.substitute_hp
                     : ((mon->vol.substitute_hp > 0u) ? 1.0f : 0.0f);
    /* 複驗 N2：對手替身僅見存在不見 HP——壓縮 0/1；其餘 vol 計數
     * （active_turns/protect_streak/confusion/taunt）為 log 可推之公開量
     * （入場回合與持續期皆可數），照實輸出。 */
    fl[24] = (float)mon->vol.active_turns;
    fl[25] = (float)(mon->vol.protect_streak & 0x07u);
    fl[26] = (float)mon->vol.confusion_turns;
    fl[27] = (float)mon->vol.taunt_turns;
}

/* 側/場地/全局塊（公開資訊，無遮蔽）。 */
static void encode_globals(const BattleState* s, uint8_t perspective_side,
                           const CrossGameContext* bo3_ctx, int32_t* g) {
    for (int p = 0; p < SIDE_COUNT; p++) {
        const int side = (p == 0) ? (int)perspective_side : (1 - (int)perspective_side);
        const SideState* sd = &s->sides[side];
        g[0] = (int32_t)sd->tailwind_turns;
        g[1] = (int32_t)sd->reflect_turns;
        g[2] = (int32_t)sd->light_screen_turns;
        g[3] = (int32_t)sd->aurora_veil_turns;
        g[4] = (int32_t)sd->safeguard_turns;
        g[5] = (int32_t)sd->mist_turns;
        g[6] = (int32_t)sd->hazard_flags;
        g[7] = (int32_t)sd->side_turn_flags;
        g[8] = (int32_t)sd->team_mechanic_flags;
        g += OBS_SIDE_IDS;
    }
    g[0] = (int32_t)s->field.weather;
    g[1] = (int32_t)s->field.weather_turns;
    g[2] = (int32_t)s->field.terrain;
    g[3] = (int32_t)s->field.terrain_turns;
    g[4] = (int32_t)s->field.trick_room_turns;
    g[5] = (int32_t)s->field.gravity_turns;
    g[6] = (int32_t)s->field.magic_room_turns;
    g[7] = (int32_t)s->field.wonder_room_turns;
    g[8] = (int32_t)s->turn;
    /* bo3：絕對側 → perspective-relative。 */
    g[9] = (bo3_ctx != NULL) ? (int32_t)bo3_ctx->wins[perspective_side] : 0;
    g[10] = (bo3_ctx != NULL)
                ? (int32_t)bo3_ctx->wins[1u - perspective_side] : 0;
    g[11] = (bo3_ctx != NULL) ? (int32_t)bo3_ctx->game_index : 0;
}

/* 編碼核心（參數已驗證；encode_observation 與 encode_batch 共用）。 */
static void encode_core(const BattleState* s, const StaticDB* db,
                        uint8_t perspective_side, uint8_t is_ots,
                        const CrossGameContext* bo3_ctx,
                        EncodedObservation* out) {
    /* 複驗 B1 教訓（M4-a）：寫欄位前全清零——padding/reserved 不外洩。 */
    memset(out, 0, sizeof(*out));
    const int ally = (int)perspective_side;
    const int foe = 1 - (int)perspective_side;
    for (int t = 0; t < TEAM_SIZE; t++) {
        encode_mon(s, db, ally, t, 1, 0, &out->ids[OBS_MON_IDS * t],
                   &out->floats[OBS_MON_FLOATS * t]);
        encode_mon(s, db, foe, t, 0, (is_ots == 0),
                   &out->ids[OBS_MON_IDS * (TEAM_SIZE + t)],
                   &out->floats[OBS_MON_FLOATS * (TEAM_SIZE + t)]);
    }
    encode_globals(s, perspective_side, bo3_ctx,
                   &out->ids[OBS_MON_IDS * 2 * TEAM_SIZE]);
}

/* ------------------------------------------------------------------------- */
/* 公共 API                                                                    */
/* ------------------------------------------------------------------------- */

int sim_encode_observation(const BattleState* s, uint8_t perspective_side,
                           uint8_t is_ots, const CrossGameContext* bo3_ctx,
                           EncodedObservation* out) {
    const StaticDB* db = sim_db();
    if (db == NULL) return SIM_ERR_NOT_INIT;
    if (s == NULL || out == NULL || perspective_side >= SIDE_COUNT ||
        is_ots > 1u) {
        return SIM_ERR_ARGS;
    }
    encode_core(s, db, perspective_side, is_ots, bo3_ctx, out);
    return SIM_OK;
}

int sim_encode_batch(const BattleState* states,
                     const uint8_t* perspective_sides,
                     uint8_t is_ots, int n,
                     const CrossGameContext* bo3_ctx,
                     EncodedObservation* out_batch) {
    const StaticDB* db = sim_db();
    if (db == NULL) return SIM_ERR_NOT_INIT;
    if (states == NULL || perspective_sides == NULL || out_batch == NULL ||
        n <= 0 || is_ots > 1u) {
        return SIM_ERR_ARGS;
    }
    for (int i = 0; i < n; i++) {
        if (perspective_sides[i] >= SIDE_COUNT) return SIM_ERR_ARGS;
    }
#ifdef _OPENMP
    #pragma omp parallel for schedule(static)
#endif
    for (int i = 0; i < n; i++) {
        encode_core(&states[i], db, perspective_sides[i], is_ots, bo3_ctx,
                    &out_batch[i]);
    }
    return SIM_OK;
}
