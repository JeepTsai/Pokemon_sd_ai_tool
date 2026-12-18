/*
 * test_turn.c — M3a 行動順序校準測試
 *
 * 讀取 tests/cases/turn_cases.txt（由 data/scripts/gen_turn_cases.mjs 以本機
 * Showdown 引擎產生），逐案例：
 *   1) 由 M/L/X/Y/B/H/U 行建構 BattleState（champions statModify / 注入狀態）
 *   2) 以 S 行之 PRNG 字組種子 gen5_seed（= Showdown 戰場 init 後之串流狀態）
 *   3) turn_step(choice, db, &trace)
 *   4) trace 各快照與 P/Q/R 行比對：
 *      - 每 action 之 order / priority_x10 / speed / kind / side / slot /
 *        team_idx / move_id（順序鍵全同）
 *      - 快照當下之 PRNG 4 字組（平局洗牌 / 骰點串流序列全同）
 *
 * 用法：./test_turn [cases_path] [static_dir]
 *   預設 cases_path = tests/cases/turn_cases.txt、static_dir = ../data/static
 */
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <stdarg.h>
#include "turn.h"
#include "staticdb.h"

static int g_pass = 0;
static int g_fail = 0;
static int g_case_fail = 0;
static int g_mt_after_w = 0;   /* M3d-1：已見 W 行，回合末期望累積中 */
static char g_case_name_buf[64];
static const char* g_case_name = "(none)";

#define MAX_QROWS 24
#define MT_MAX_ROUNDS 8
#define MT_STX_VALS 22   /* status/vol_lo/vol_hi/boost×7/streak/stall/turns/last_move/maxpp×4/pp×4 */

typedef struct {
    uint16_t order;
    int16_t  prio_x10;
    int32_t  speed;
    uint8_t  kind;
    int8_t   side;
    int8_t   slot;
    int8_t   team;
    uint16_t move_id;
} QRow;

/* 多回合（M3d-1）：每回合 = 指令 + per-action 快照期望 + 回合末期望 */
typedef struct {
    JointChoice choice;
    QRow rows[TURN_SNAPSHOT_MAX][MAX_QROWS];
    int qrow_i[TURN_SNAPSHOT_MAX];
    int snap_count[TURN_SNAPSHOT_MAX];
    uint32_t snap_words[TURN_SNAPSHOT_MAX][4];
    int n_snaps;
    long w_words[4];
    long hp_expect[SIDE_COUNT][2];
    int n_hp;
    long stx_expect[SIDE_COUNT][2][MT_STX_VALS];
    int n_stx;
    long sld_expect[SIDE_COUNT][6];
    int n_sld;
    long haz_expect[SIDE_COUNT];   /* M3d-2 批六三：hazard_flags（Haz 行） */
    int n_haz;
    long itm_expect[SIDE_COUNT][2];   /* M3e：道具 ID（Itm 行） */
    int n_itm;
    long fld_expect[5];
    int n_fld;
    int no_op;   /* 期望 turn_step 回 -3（choice 無效：fakeout disable 路徑） */
    long rp_expect[4][3];   /* Rp：回合末擊倒替換 <side> <slot> <team>（M3d-2） */
    int n_rp;
} MTRound;

static void failf(const char* fmt, ...) {
    va_list ap;
    va_start(ap, fmt);
    printf("[FAIL] %s: ", g_case_name);
    vprintf(fmt, ap);
    printf("\n");
    g_fail++;
    g_case_fail++;
    va_end(ap);
}

/* 簡易 token 解析 */
static int next_int(char** cursor, long* out) {
    while (**cursor == ' ' || **cursor == '\t' || **cursor == '\r' || **cursor == '\n') (*cursor)++;
    if (**cursor == '\0') return 0;
    char* end = NULL;
    *out = strtol(*cursor, &end, 10);
    if (end == *cursor) return 0;
    *cursor = end;
    return 1;
}

static int parse_line(const char* line, long* vals, int max_vals) {
    char buf[512];
    strncpy(buf, line, sizeof(buf) - 1);
    buf[sizeof(buf) - 1] = '\0';
    char* cur = buf;
    int n = 0;
    long v;
    while (n < max_vals && next_int(&cur, &v)) vals[n++] = v;
    return n;
}

typedef struct {
    /* 個體配置 */
    MonConfig cfg[SIDE_COUNT][TEAM_SIZE];
    int mon_lines[SIDE_COUNT][TEAM_SIZE];
    int8_t active_slots[SIDE_COUNT][2];
    uint8_t tailwind_turns[SIDE_COUNT];
    uint8_t trick_room_turns;
    /* 注入 */
    long boost_inj[16][4]; int n_boost;
    long hp_inj[8][3]; int n_hp;
    long status_inj[8][3]; int n_status;
    long pp_inj[8][4]; int n_pp;   /* PPi：<side> <slot> <move_slot> <pp>（M3d-2 N2） */
    uint8_t quark_inj[SIDE_COUNT][2];
    uint8_t flashfire_inj[SIDE_COUNT][2];   /* F 行：Flash Fire volatile 注入 */
    /* HPe：回合末場上 HP 期望 */
    long hp_expect[SIDE_COUNT][2];
    int n_hp_expect;
    /* Stt：回合末個體狀態差分（status/vol_lo/vol_hi/boost×7/streak_n/stall_turns） */
    long stt_expect[SIDE_COUNT][2][12];
    int n_stt;
    /* Sld / Fld */
    long sld_expect[SIDE_COUNT][6];
    int n_sld;
    long fld_expect;
    int n_fld;
    /* Fld 擴充（M3c-4）：weather/terrain ID 與剩餘回合 */
    uint8_t fld_weather, fld_weather_turns, fld_terrain, fld_terrain_turns;
    int n_fld_ext;
    /* 選擇 */
    JointChoice choice;
    /* 快照 */
    QRow rows[TURN_SNAPSHOT_MAX][MAX_QROWS];
    int qrow_i[TURN_SNAPSHOT_MAX];
    int snap_count[TURN_SNAPSHOT_MAX];
    uint32_t snap_words[TURN_SNAPSHOT_MAX][4];
    int n_snaps;
    int has_seed;
    uint32_t seed_words[4];
    int has_s0;                     /* M3e：S0 行＝lead 事件前種子（battle_start） */
    uint32_t seed0_words[4];
    /* 多回合（M3d-1）：A/P/Q/R 累積於上方單回合欄位，遇 W 行封裝進 mt[] */
    int is_mt;
    MTRound mt[MT_MAX_ROUNDS];
    int mt_n;   /* 已封裝回合數；當前累積回合 = mt[mt_n] */
} CaseData;

static void case_reset(CaseData* c) {
    memset(c, 0, sizeof(*c));
    g_mt_after_w = 0;
    for (int s = 0; s < SIDE_COUNT; s++)
        for (int k = 0; k < 2; k++)
            c->active_slots[s][k] = -1;
    c->choice.act[0][0].target_side = 0xFF;
    c->choice.act[0][1].target_side = 0xFF;
    c->choice.act[1][0].target_side = 0xFF;
    c->choice.act[1][1].target_side = 0xFF;
}

static void case_build_and_run(CaseData* c, const StaticDB* db) {
    BattleState st;
    memset(&st, 0, sizeof(st));
    for (int s = 0; s < SIDE_COUNT; s++) {
        for (int t = 0; t < TEAM_SIZE; t++) {
            if (c->mon_lines[s][t]) {
                st.mons[s][t].cfg = c->cfg[s][t];
                mon_init_from_config(&st.mons[s][t], db);
            }
        }
        for (int k = 0; k < 2; k++) st.active_slots[s][k] = c->active_slots[s][k];
        st.sides[s].tailwind_turns = c->tailwind_turns[s];
    }
    st.field.trick_room_turns = c->trick_room_turns;
    /* 注入 */
    for (int i = 0; i < c->n_boost; i++) {
        const int s = (int)c->boost_inj[i][0], slot = (int)c->boost_inj[i][1];
        const int idx = (int)c->boost_inj[i][2];
        const int ti = st.active_slots[s][slot];
        if (ti >= 0) st.mons[s][ti].boosts[idx] = (int8_t)c->boost_inj[i][3];
    }
    for (int i = 0; i < c->n_hp; i++) {
        const int s = (int)c->hp_inj[i][0], slot = (int)c->hp_inj[i][1];
        const int ti = st.active_slots[s][slot];
        if (ti >= 0 && (uint32_t)c->hp_inj[i][2] <= st.mons[s][ti].max_hp) {
            st.mons[s][ti].hp = (uint16_t)c->hp_inj[i][2];
        }
    }
    for (int i = 0; i < c->n_status; i++) {
        const int s = (int)c->status_inj[i][0], slot = (int)c->status_inj[i][1];
        const int ti = st.active_slots[s][slot];
        if (ti >= 0) st.mons[s][ti].status = (uint8_t)c->status_inj[i][2];
    }
    for (int i = 0; i < c->n_pp; i++) {
        const int s = (int)c->pp_inj[i][0], slot = (int)c->pp_inj[i][1];
        const int ms = (int)c->pp_inj[i][2];
        const int ti = st.active_slots[s][slot];
        if (ti >= 0 && ms < MOVE_SLOTS) st.mons[s][ti].pp[ms] = (uint8_t)c->pp_inj[i][3];
    }
    for (int s = 0; s < SIDE_COUNT; s++) {
        for (int slot = 0; slot < 2; slot++) {
            const int ti = st.active_slots[s][slot];
            if (ti >= 0 && c->quark_inj[s][slot] != 0u) {
                st.mons[s][ti].vol.boosted_stat_info |= (c->quark_inj[s][slot] & 0x07u);
                st.mons[s][ti].volatile_flags |= VOL_QUARK_DRIVE;
            }
            if (ti >= 0 && c->flashfire_inj[s][slot] != 0u) {
                st.mons[s][ti].volatile_flags |= VOL_FLASH_FIRE;
            }
        }
    }
    st.turn = 1;
    st.phase = PHASE_TURN_ACTION;
    st.game_over = 0;
    st.winner = -1;
    gen5_seed(&st.rng.gen5, c->seed_words[0], c->seed_words[1], c->seed_words[2], c->seed_words[3]);

    TurnTrace trace;
    memset(&trace, 0, sizeof(trace));
    turn_step(&st, &c->choice, db, &trace);

    /* 比對 */
    if (trace.count != c->n_snaps) {
        failf("快照數不符：C=%d expected=%d", trace.count, c->n_snaps);
        return;
    }
    for (int k = 0; k < trace.count; k++) {
        const TurnSnapshot* snap = &trace.snap[k];
        if (snap->count != c->snap_count[k]) {
            failf("快照 %d 佇列數不符：C=%d expected=%d", k, snap->count, c->snap_count[k]);
            continue;
        }
        for (int i = 0; i < snap->count; i++) {
            const TurnAction* a = &snap->list[i];
            const QRow* r = &c->rows[k][i];
            if (a->order != r->order || a->priority_x10 != r->prio_x10 ||
                a->speed != r->speed || a->kind != r->kind ||
                a->side != r->side || a->slot != r->slot ||
                a->team_idx != r->team || a->move_id != r->move_id) {
                failf("快照 %d action %d 不符：C=(o%u p%d sp%u k%d s%d l%d t%d m%u) "
                      "exp=(o%u p%d sp%u k%d s%d l%d t%d m%u)",
                      k, i, a->order, a->priority_x10, a->speed, a->kind,
                      a->side, a->slot, a->team_idx, a->move_id,
                      r->order, r->prio_x10, r->speed, r->kind,
                      r->side, r->slot, r->team, r->move_id);
            }
        }
        for (int w = 0; w < 4; w++) {
            if (snap->rng_words[w] != c->snap_words[k][w]) {
                failf("快照 %d PRNG 不符：C=%u,%u,%u,%u exp=%u,%u,%u,%u",
                      k, snap->rng_words[0], snap->rng_words[1],
                      snap->rng_words[2], snap->rng_words[3],
                      c->snap_words[k][0], c->snap_words[k][1],
                      c->snap_words[k][2], c->snap_words[k][3]);
                break;
            }
        }
    }
    /* HPe：回合末 HP（M3b 傷害套用校準；每案例必須有 4 行 HPe） */
    if (c->n_hp_expect != 4) {
        failf("HPe 行數不符：C=%d expected=4", c->n_hp_expect);
    }
    for (int s = 0; s < SIDE_COUNT && g_case_fail == 0; s++) {
        for (int slot = 0; slot < 2 && g_case_fail == 0; slot++) {
            const int ti = st.active_slots[s][slot];
            if (ti < 0) continue;
            const long exp = c->hp_expect[s][slot];
            const long got = st.mons[s][ti].hp;
            if (got != exp) {
                failf("HPe s%d slot%d 不符：C=%ld expected=%ld", s, slot, got, exp);
            } else {
                g_pass++;
            }
        }
    }
    /* Stt：回合末個體狀態差分（status/volatiles/boosts/守住 streak） */
    if (c->n_stt > 0) {
        if (c->n_stt != 4) failf("Stt 行數不符：C=%d expected=4", c->n_stt);
        for (int s = 0; s < SIDE_COUNT && g_case_fail == 0; s++) {
            for (int slot = 0; slot < 2 && g_case_fail == 0; slot++) {
                const int ti = st.active_slots[s][slot];
                if (ti < 0) continue;
                const MonState* m = &st.mons[s][ti];
                const long* e = c->stt_expect[s][slot];
                const long got[12] = {
                    m->status,
                    (long)(m->volatile_flags & 0xFFFFFFFFu),
                    (long)((m->volatile_flags >> 32) & 0x00FFFFFFu),  /* 遮罩區段 C（PERM 旗標不比對） */
                    m->boosts[0], m->boosts[1], m->boosts[2], m->boosts[3],
                    m->boosts[4], m->boosts[5], m->boosts[6],
                    (long)(m->vol.protect_streak & 0x07u),
                    (long)((m->vol.protect_streak >> 4) & 0x03u),
                };
                for (int k = 0; k < 12; k++) {
                    if (got[k] != e[k]) {
                        failf("Stt s%d slot%d 欄 %d 不符：C=%ld expected=%ld", s, slot, k, got[k], e[k]);
                    } else {
                        g_pass++;
                    }
                }
            }
        }
    }
    /* Sld / Fld：回合末 side condition 與 pseudoWeather 剩餘回合 */
    if (c->n_sld > 0) {
        if (c->n_sld != 2) failf("Sld 行數不符：C=%d expected=2", c->n_sld);
        for (int s = 0; s < SIDE_COUNT && g_case_fail == 0; s++) {
            const SideState* sd = &st.sides[s];
            const long got[6] = {
                sd->tailwind_turns, sd->reflect_turns, sd->light_screen_turns,
                sd->aurora_veil_turns, sd->safeguard_turns, sd->mist_turns,
            };
            for (int k = 0; k < 6; k++) {
                if (got[k] != c->sld_expect[s][k]) {
                    failf("Sld s%d 欄 %d 不符：C=%ld expected=%ld", s, k, got[k], c->sld_expect[s][k]);
                } else {
                    g_pass++;
                }
            }
        }
    }
    if (c->n_fld > 0) {
        if (st.field.trick_room_turns != c->fld_expect) {
            failf("Fld trickroom 不符：C=%d expected=%ld", st.field.trick_room_turns, c->fld_expect);
        } else {
            g_pass++;
        }
        if (c->n_fld_ext > 0) {
            const long got[4] = { st.field.weather, st.field.weather_turns,
                                  st.field.terrain, st.field.terrain_turns };
            const long exp[4] = { c->fld_weather, c->fld_weather_turns,
                                  c->fld_terrain, c->fld_terrain_turns };
            for (int k = 0; k < 4; k++) {
                if (got[k] != exp[k]) {
                    failf("Fld 擴充欄 %d 不符：C=%ld expected=%ld", k, got[k], exp[k]);
                } else {
                    g_pass++;
                }
            }
        }
    }
    if (g_case_fail == 0) {
        int checks = 0;
        for (int k = 0; k < trace.count; k++) checks += trace.snap[k].count + 1;
        g_pass += checks;
        printf("[PASS] %s (%d snapshots)\n", g_case_name, trace.count);
    }
}

/* ------------------------------------------------------------------------- */
/* M3d-1 多回合執行：同 seed + 逐回合 choice → turn_step → W/HPe/Stx/Sld/Fld  */
/* 逐位元比對；回合快照數 0 = 期望 choice 無效（-3：fakeout disable 路徑），  */
/* 整回合 no-op（PRNG/turn/active_turns 全不動）。                            */
/* ------------------------------------------------------------------------- */
static void mt_run_case(CaseData* c, const StaticDB* db) {
    BattleState st;
    memset(&st, 0, sizeof(st));
    for (int s = 0; s < SIDE_COUNT; s++) {
        for (int t = 0; t < TEAM_SIZE; t++) {
            if (c->mon_lines[s][t]) {
                st.mons[s][t].cfg = c->cfg[s][t];
                mon_init_from_config(&st.mons[s][t], db);
            }
        }
        for (int k = 0; k < 2; k++) st.active_slots[s][k] = c->active_slots[s][k];
    }
    st.winner = -1;
    if (c->has_s0) {
        /* M3e：lead 入場事件校準——以事件前種子執行 battle_start，之後比對
         * PRNG 是否等於 S 行（Showdown ctor 後種子）與注入後狀態。 */
        gen5_seed(&st.rng.gen5, c->seed0_words[0], c->seed0_words[1],
                  c->seed0_words[2], c->seed0_words[3]);
        battle_start(&st, db);
    } else {
        st.turn = 1;
        st.phase = PHASE_TURN_ACTION;
        st.game_over = 0;
        st.winner = -1;
        gen5_seed(&st.rng.gen5, c->seed_words[0], c->seed_words[1],
                  c->seed_words[2], c->seed_words[3]);
    }
    for (int s = 0; s < SIDE_COUNT; s++) st.sides[s].tailwind_turns = c->tailwind_turns[s];
    st.field.trick_room_turns = c->trick_room_turns;
    for (int i = 0; i < c->n_boost; i++) {
        const int s = (int)c->boost_inj[i][0], slot = (int)c->boost_inj[i][1];
        const int idx = (int)c->boost_inj[i][2];
        const int ti = st.active_slots[s][slot];
        if (ti >= 0) st.mons[s][ti].boosts[idx] = (int8_t)c->boost_inj[i][3];
    }
    for (int i = 0; i < c->n_hp; i++) {
        const int s = (int)c->hp_inj[i][0], slot = (int)c->hp_inj[i][1];
        const int ti = st.active_slots[s][slot];
        if (ti >= 0 && (uint32_t)c->hp_inj[i][2] <= st.mons[s][ti].max_hp) {
            st.mons[s][ti].hp = (uint16_t)c->hp_inj[i][2];
        }
    }
    for (int i = 0; i < c->n_status; i++) {
        const int s = (int)c->status_inj[i][0], slot = (int)c->status_inj[i][1];
        const int ti = st.active_slots[s][slot];
        if (ti >= 0) st.mons[s][ti].status = (uint8_t)c->status_inj[i][2];
    }
    for (int i = 0; i < c->n_pp; i++) {
        const int s = (int)c->pp_inj[i][0], slot = (int)c->pp_inj[i][1];
        const int ms = (int)c->pp_inj[i][2];
        const int ti = st.active_slots[s][slot];
        if (ti >= 0 && ms < MOVE_SLOTS) st.mons[s][ti].pp[ms] = (uint8_t)c->pp_inj[i][3];
    }
    for (int s = 0; s < SIDE_COUNT; s++) {
        for (int slot = 0; slot < 2; slot++) {
            const int ti = st.active_slots[s][slot];
            if (ti >= 0 && c->quark_inj[s][slot] != 0u) {
                st.mons[s][ti].vol.boosted_stat_info |= (c->quark_inj[s][slot] & 0x07u);
                st.mons[s][ti].volatile_flags |= VOL_QUARK_DRIVE;
            }
            if (ti >= 0 && c->flashfire_inj[s][slot] != 0u) {
                st.mons[s][ti].volatile_flags |= VOL_FLASH_FIRE;
            }
        }
    }
    if (c->has_s0) {
        uint32_t wv0[4];
        gen5_get_words(&st.rng.gen5, wv0);
        for (int w = 0; w < 4; w++) {
            if (wv0[w] != c->seed_words[w]) {
                failf("開局事件後 PRNG w%d 不符：C=%u expected=%u",
                      w, wv0[w], c->seed_words[w]);
                return;
            }
        }
        g_pass++;
    }

    const int n_rounds = c->mt_n + 1;
    for (int r = 0; r < n_rounds; r++) {
        MTRound* mr = &c->mt[r];
        TurnTrace trace;
        memset(&trace, 0, sizeof(trace));
        const int rc = turn_step(&st, &mr->choice, db, &trace);
        if (mr->n_snaps == 0) {
            if (rc != -3) {
                failf("回合 %d 應為 choice 無效 no-op（rc=%d，期望 -3）", r + 1, rc);
            }
        } else if (rc != 0) {
            failf("回合 %d turn_step 失敗（rc=%d）", r + 1, rc);
        } else {
            /* per-action 快照比對（同單回合邏輯，期望取自 mr） */
            if (trace.count != mr->n_snaps) {
                failf("回合 %d 快照數不符：C=%d expected=%d", r + 1, trace.count, mr->n_snaps);
            }
            for (int k = 0; k < trace.count && k < mr->n_snaps; k++) {
                const TurnSnapshot* snap = &trace.snap[k];
                if (snap->count != mr->snap_count[k]) {
                    failf("回合 %d 快照 %d 佇列數不符：C=%d expected=%d",
                          r + 1, k, snap->count, mr->snap_count[k]);
                    continue;
                }
                for (int i = 0; i < snap->count; i++) {
                    const TurnAction* a = &snap->list[i];
                    const QRow* row = &mr->rows[k][i];
                    if (a->order != row->order || a->priority_x10 != row->prio_x10 ||
                        a->speed != row->speed || a->kind != row->kind ||
                        a->side != row->side || a->slot != row->slot ||
                        a->team_idx != row->team || a->move_id != row->move_id) {
                        failf("回合 %d 快照 %d action %d 不符", r + 1, k, i);
                    }
                }
                for (int w = 0; w < 4; w++) {
                    if (snap->rng_words[w] != mr->snap_words[k][w]) {
                        failf("回合 %d 快照 %d PRNG 不符", r + 1, k);
                        break;
                    }
                }
            }
        }
        /* 回合末 PRNG */
        uint32_t wv[4];
        gen5_get_words(&st.rng.gen5, wv);
        if (getenv("MT_DEBUG")) {
            int perm = 0;
            for (int sd = 0; sd < SIDE_COUNT; sd++)
                for (int t = 0; t < TEAM_SIZE; t++)
                    if ((st.mons[sd][t].volatile_flags & MON_PERM_FAINTED) != 0u) perm++;
            const int8_t dbg_ti = st.active_slots[0][0];
            fprintf(stderr, "[mt %s] R%d: perm=%d turn=%u p1a_turns=%d rc=%d\n",
                    g_case_name, r + 1, perm, st.turn,
                    dbg_ti >= 0 ? (int)st.mons[0][dbg_ti].vol.active_turns : -1, rc);
        }
        for (int w = 0; w < 4; w++) {
            if ((long)wv[w] != mr->w_words[w]) {
                failf("回合 %d 末 PRNG w%d 不符：C=%u expected=%ld",
                      r + 1, w, wv[w], mr->w_words[w]);
            }
        }
        /* HPe */
        if (mr->n_hp > 0 && mr->n_hp != 4) failf("回合 %d HPe 行數 %d", r + 1, mr->n_hp);
        for (int s = 0; s < SIDE_COUNT && g_case_fail == 0; s++) {
            for (int slot = 0; slot < 2 && g_case_fail == 0; slot++) {
                const int ti = st.active_slots[s][slot];
                if (ti < 0) continue;
                if ((long)st.mons[s][ti].hp != mr->hp_expect[s][slot]) {
                    failf("回合 %d HPe s%d slot%d 不符：C=%u expected=%ld",
                          r + 1, s, slot, st.mons[s][ti].hp, mr->hp_expect[s][slot]);
                } else g_pass++;
            }
        }
        /* Stx：22 值逐欄比對 */
        if (mr->n_stx > 0) {
            if (mr->n_stx != 4) failf("回合 %d Stx 行數 %d", r + 1, mr->n_stx);
            for (int s = 0; s < SIDE_COUNT && g_case_fail == 0; s++) {
                for (int slot = 0; slot < 2 && g_case_fail == 0; slot++) {
                    const int ti = st.active_slots[s][slot];
                    if (ti < 0) continue;
                    const MonState* m = &st.mons[s][ti];
                    long got[MT_STX_VALS];
                    got[0] = m->status;
                    got[1] = (long)(m->volatile_flags & 0xFFFFFFFFu);
                    got[2] = (long)((m->volatile_flags >> 32) & 0x00FFFFFFu);
                    for (int k = 0; k < 7; k++) got[3 + k] = m->boosts[k];
                    got[10] = (long)(m->vol.protect_streak & 0x07u);
                    got[11] = (long)((m->vol.protect_streak >> 4) & 0x03u);
                    got[12] = m->vol.active_turns;
                    got[13] = m->vol.last_move_id;
                    for (int i = 0; i < MOVE_SLOTS; i++) {
                        got[14 + i] = m->maxpp[i];   /* N4：直讀 state（鎖定 runtime） */
                        got[18 + i] = m->pp[i];
                    }
                    for (int k = 0; k < MT_STX_VALS; k++) {
                        if (got[k] != mr->stx_expect[s][slot][k]) {
                            failf("回合 %d Stx s%d slot%d 欄 %d 不符：C=%ld expected=%ld",
                                  r + 1, s, slot, k, got[k], mr->stx_expect[s][slot][k]);
                        } else g_pass++;
                    }
                }
            }
        }
        /* Itm：道具 ID（M3e；產生器每回合恆雙行×2 槽＝4 行） */
        if (mr->n_itm != 4) {
            failf("回合 %d Itm 行數 %d（恆 4 行）", r + 1, mr->n_itm);
        }
        for (int s = 0; s < SIDE_COUNT && g_case_fail == 0; s++) {
            for (int slot = 0; slot < 2 && g_case_fail == 0; slot++) {
                const int ti = st.active_slots[s][slot];
                if (ti < 0) continue;
                const long got = (long)st.mons[s][ti].current_item_id;
                if (got != mr->itm_expect[s][slot]) {
                    failf("回合 %d Itm s%d slot%d 不符：C=%ld expected=%ld",
                          r + 1, s, slot, got, mr->itm_expect[s][slot]);
                } else g_pass++;
            }
        }
        /* Sld / Fld */
        if (mr->n_sld > 0) {
            if (mr->n_sld != 2) failf("回合 %d Sld 行數 %d", r + 1, mr->n_sld);
            for (int s = 0; s < SIDE_COUNT && g_case_fail == 0; s++) {
                const SideState* sd = &st.sides[s];
                const long got[6] = {
                    sd->tailwind_turns, sd->reflect_turns, sd->light_screen_turns,
                    sd->aurora_veil_turns, sd->safeguard_turns, sd->mist_turns,
                };
                for (int k = 0; k < 6; k++) {
                    if (got[k] != mr->sld_expect[s][k]) {
                        failf("回合 %d Sld s%d 欄 %d 不符：C=%ld expected=%ld",
                              r + 1, s, k, got[k], mr->sld_expect[s][k]);
                    } else g_pass++;
                }
            }
        }
        if (mr->n_fld > 0) {
            const long got[5] = { st.field.trick_room_turns, st.field.weather,
                                  st.field.weather_turns, st.field.terrain,
                                  st.field.terrain_turns };
            for (int k = 0; k < 5; k++) {
                if (got[k] != mr->fld_expect[k]) {
                    failf("回合 %d Fld 欄 %d 不符：C=%ld expected=%ld",
                          r + 1, k, got[k], mr->fld_expect[k]);
                } else g_pass++;
            }
        }
        /* Haz：foeSide hazard 狀態（M3d-2 批六三；產生器每回合恆雙行——
         * 複驗 N2：無條件要求 2 行，缺行不得靜默跳過比對） */
        if (mr->n_haz != 2) {
            failf("回合 %d Haz 行數 %d（恆雙行）", r + 1, mr->n_haz);
        }
        for (int s = 0; s < SIDE_COUNT && g_case_fail == 0; s++) {
            const long got = st.sides[s].hazard_flags;
            if (got != mr->haz_expect[s]) {
                failf("回合 %d Haz s%d 不符：C=%ld expected=%ld",
                      r + 1, s, got, mr->haz_expect[s]);
            } else g_pass++;
        }
        if (mr->n_rp > 0) {
            /* 擊倒替換（回合邊界）：比對完回合末後執行，再進下一回合。
             * 複驗 N1：apply ×N + commit ×1（endTurn 整批補跑一次）。 */
            for (int i = 0; i < mr->n_rp && g_case_fail == 0; i++) {
                const int rc2 = battle_replace_apply(&st, (int)mr->rp_expect[i][0],
                                                    (int)mr->rp_expect[i][1],
                                                    (int)mr->rp_expect[i][2]);
                if (rc2 != 0) {
                    failf("回合 %d 後替換失敗：side=%ld slot=%ld team=%ld rc=%d",
                          r + 1, mr->rp_expect[i][0], mr->rp_expect[i][1],
                          mr->rp_expect[i][2], rc2);
                }
            }
            if (g_case_fail == 0) {
                const int rc3 = battle_replace_commit(&st, db);
                if (rc3 != 0) {
                    failf("回合 %d 後替換 commit 失敗：rc=%d", r + 1, rc3);
                }
            }
        }
        if (g_case_fail != 0) return;   /* 首敗即止：後續回合比對無意義 */
    }
    if (g_case_fail == 0) {
        printf("[PASS] %s (%d rounds multiturn)\n", g_case_name, n_rounds);
    }
}

int main(int argc, char** argv) {
    setvbuf(stdout, NULL, _IONBF, 0);
    const char* cases_path = (argc >= 2) ? argv[1] : "tests/cases/turn_cases.txt";
    const char* static_dir = (argc >= 3) ? argv[2] : "../data/static";
    char db_path[512];
    snprintf(db_path, sizeof(db_path), "%s/staticdb.bin", static_dir);

    StaticDB db;
    if (staticdb_load(db_path, &db) != STATICDB_OK) {
        fprintf(stderr, "[FAIL] staticdb_load(%s)\n", db_path);
        return 1;
    }

    FILE* fp = fopen(cases_path, "rb");
    if (!fp) {
        fprintf(stderr, "[FAIL] cannot open cases file %s\n", cases_path);
        staticdb_free(&db);
        return 1;
    }

    CaseData cd;
    case_reset(&cd);
    char line[512];
    while (fgets(line, sizeof(line), fp)) {
        char tag[8];
        if (sscanf(line, "%7s", tag) != 1) continue;
        long v[24];
        /* B2 修復：由 tag 結束處開始解析（HPe 為 3 字元 tag，line+1 會吃到 'e'） */
        const int n = parse_line(line + strlen(tag), v, 24);
        if (strcmp(tag, "T") == 0) {
            /* 新案例：先跑前一個 */
            if (cd.has_seed) {
                g_case_fail = 0;
                case_build_and_run(&cd, &db);
            }
            case_reset(&cd);
            /* 案例名：T 後的第一個 token */
            if (sscanf(line + 1, "%63s", g_case_name_buf) == 1) g_case_name = g_case_name_buf;
            continue;
        }
        if (strcmp(tag, "S") == 0 && n >= 4) {
            for (int w = 0; w < 4; w++) cd.seed_words[w] = (uint32_t)v[w];
            cd.has_seed = 1;
        } else if (strcmp(tag, "S0") == 0 && n >= 4) {
            for (int w = 0; w < 4; w++) cd.seed0_words[w] = (uint32_t)v[w];
            cd.has_s0 = 1;
        } else if (strcmp(tag, "M") == 0 && n >= 19) {
            const int s = (int)v[0], t = (int)v[1];
            MonConfig* cfg = &cd.cfg[s][t];
            memset(cfg, 0, sizeof(*cfg));
            cfg->species_id = (uint16_t)v[2];
            cfg->forme_id = (uint8_t)v[3];
            cfg->ability_id = (uint16_t)v[4];
            cfg->item_id = (uint16_t)v[5];
            for (int m = 0; m < 4; m++) cfg->moves[m] = (uint16_t)v[6 + m];
            for (int e = 0; e < 6; e++) cfg->evs[e] = (uint8_t)v[10 + e];
            cfg->nature_id = (uint8_t)v[16];
            cfg->tera_type = (uint8_t)v[17];
            cfg->level = (uint8_t)v[18];
            cfg->gender = 0;
            cd.mon_lines[s][t] = 1;
        } else if (strcmp(tag, "HPe") == 0 && n >= 3) {
            const int s = (int)v[0], slot = (int)v[1];
            if (s < SIDE_COUNT && slot < 2) {
                if (cd.is_mt) {
                    cd.mt[cd.mt_n].hp_expect[s][slot] = v[2];
                    cd.mt[cd.mt_n].n_hp++;
                } else {
                    cd.hp_expect[s][slot] = v[2];
                    cd.n_hp_expect++;
                }
            }
        } else if (strcmp(tag, "Stt") == 0 && n >= 14) {
            const int s = (int)v[0], slot = (int)v[1];
            if (s < SIDE_COUNT && slot < 2) {
                for (int k = 0; k < 12; k++) cd.stt_expect[s][slot][k] = v[2 + k];
                cd.n_stt++;
            }
        } else if (strcmp(tag, "Sld") == 0 && n >= 7) {
            const int s = (int)v[0];
            if (s < SIDE_COUNT) {
                if (cd.is_mt) {
                    for (int k = 0; k < 6; k++) cd.mt[cd.mt_n].sld_expect[s][k] = v[1 + k];
                    cd.mt[cd.mt_n].n_sld++;
                } else {
                    for (int k = 0; k < 6; k++) cd.sld_expect[s][k] = v[1 + k];
                    cd.n_sld++;
                }
            }
        } else if (strcmp(tag, "Haz") == 0 && n >= 2) {
            /* M3d-2 批六三：foeSide hazard 狀態（SideState.hazard_flags；
             * 編碼同 ids.h HAZARD_*——多回合專用行）。 */
            const int s = (int)v[0];
            if (cd.is_mt && s >= 0 && s < SIDE_COUNT) {
                cd.mt[cd.mt_n].haz_expect[s] = v[1];
                cd.mt[cd.mt_n].n_haz++;
            }
        } else if (strcmp(tag, "Itm") == 0 && n >= 3) {
            /* M3e：道具 ID（多回合專用；W 後歸屬當前回合） */
            const int s = (int)v[0], slot = (int)v[1];
            if (cd.is_mt && s >= 0 && s < SIDE_COUNT && slot >= 0 && slot < 2) {
                cd.mt[cd.mt_n].itm_expect[s][slot] = v[2];
                cd.mt[cd.mt_n].n_itm++;
            }
        } else if (strcmp(tag, "Fld") == 0 && n >= 1) {
            if (cd.is_mt) {
                /* 多回合 Fld 恒 5 值（tr wx wxt ter tert） */
                for (int k = 0; k < 5 && k < n; k++) cd.mt[cd.mt_n].fld_expect[k] = v[k];
                cd.mt[cd.mt_n].n_fld++;
            } else {
                cd.fld_expect = v[0];
                cd.n_fld++;
                if (n >= 5) {
                    cd.fld_weather = (uint8_t)v[1];
                    cd.fld_weather_turns = (uint8_t)v[2];
                    cd.fld_terrain = (uint8_t)v[3];
                    cd.fld_terrain_turns = (uint8_t)v[4];
                    cd.n_fld_ext++;
                }
            }
        } else if (strcmp(tag, "L") == 0 && n >= 3) {
            cd.active_slots[v[0]][v[1]] = (int8_t)v[2];
        } else if (strcmp(tag, "X") == 0 && n >= 2) {
            cd.tailwind_turns[v[0]] = (uint8_t)v[1];
        } else if (strcmp(tag, "Y") == 0 && n >= 1) {
            cd.trick_room_turns = (uint8_t)v[0];
        } else if (strcmp(tag, "B") == 0 && n >= 4) {
            cd.boost_inj[cd.n_boost][0] = v[0];
            cd.boost_inj[cd.n_boost][1] = v[1];
            cd.boost_inj[cd.n_boost][2] = v[2];
            cd.boost_inj[cd.n_boost][3] = v[3];
            cd.n_boost++;
        } else if (strcmp(tag, "H") == 0 && n >= 3) {
            cd.hp_inj[cd.n_hp][0] = v[0];
            cd.hp_inj[cd.n_hp][1] = v[1];
            cd.hp_inj[cd.n_hp][2] = v[2];
            cd.n_hp++;
        } else if (strcmp(tag, "V") == 0 && n >= 3) {
            /* Quark/Proto volatile 注入：boosted_stat_info bits0..2 = 能力索引
             * （stat 0..5）；旗標由 C 端依能力/道具推導（此處只設索引）。 */
            const int s = (int)v[0], slot = (int)v[1];
            const int ti = cd.active_slots[s][slot];
            if (ti >= 0) cd.quark_inj[s][slot] = (uint8_t)v[2];
        } else if (strcmp(tag, "F") == 0 && n >= 2) {
            /* Flash Fire volatile 注入（複驗員 B11） */
            const int s = (int)v[0], slot = (int)v[1];
            const int ti = cd.active_slots[s][slot];
            if (ti >= 0) cd.flashfire_inj[s][slot] = 1;
        } else if (strcmp(tag, "U") == 0 && n >= 3) {
            cd.status_inj[cd.n_status][0] = v[0];
            cd.status_inj[cd.n_status][1] = v[1];
            cd.status_inj[cd.n_status][2] = v[2];
            cd.n_status++;
        } else if (strcmp(tag, "PPi") == 0 && n >= 4) {
            cd.pp_inj[cd.n_pp][0] = v[0];
            cd.pp_inj[cd.n_pp][1] = v[1];
            cd.pp_inj[cd.n_pp][2] = v[2];
            cd.pp_inj[cd.n_pp][3] = v[3];
            cd.n_pp++;
        } else if (strcmp(tag, "A") == 0 && n >= 9) {
            const int s = (int)v[0], slot = (int)v[1];
            if (cd.is_mt && g_mt_after_w) {
                /* 新一輪指令：回合期望指標前移；清上輪 choice 殘留
                 * （單 choice 格式——僅 1 活體——之未覆寫 slot 須回 NONE，
                 * 否則死者槽會被建入 queue）。 */
                if (cd.mt_n + 1 < MT_MAX_ROUNDS) cd.mt_n++;
                g_mt_after_w = 0;
                memset(&cd.choice, 0, sizeof(cd.choice));
            }
            JointAction* ja = &cd.choice.act[s][slot];
            memset(ja, 0, sizeof(*ja));
            ja->kind = (uint8_t)v[2];
            ja->move_slot = (uint8_t)v[3];
            ja->target_side = (uint8_t)v[4];
            ja->target_slot = (uint8_t)v[5];
            ja->mega = (uint8_t)v[6];
            ja->tera = (uint8_t)v[7];
            ja->switch_team_idx = (uint8_t)v[8];
        } else if (strcmp(tag, "P") == 0 && n >= 1) {
            const int k = cd.n_snaps;  /* 尚未封口之快照索引（R 行封口） */
            if (k < TURN_SNAPSHOT_MAX) {
                cd.snap_count[k] = (int)v[0];
                cd.qrow_i[k] = 0;
            }
        } else if (strcmp(tag, "Q") == 0 && n >= 8) {
            const int k = cd.n_snaps;
            if (k < TURN_SNAPSHOT_MAX && cd.qrow_i[k] < MAX_QROWS) {
                QRow* r = &cd.rows[k][cd.qrow_i[k]++];
                r->order = (uint16_t)v[0];
                r->prio_x10 = (int16_t)v[1];
                r->speed = (int32_t)v[2];
                r->kind = (uint8_t)v[3];
                r->side = (int8_t)v[4];
                r->slot = (int8_t)v[5];
                r->team = (int8_t)v[6];
                r->move_id = (uint16_t)v[7];
            }
        } else if (strcmp(tag, "R") == 0 && n >= 4) {
            const int k = cd.n_snaps;
            if (k < TURN_SNAPSHOT_MAX) {
                for (int w = 0; w < 4; w++) cd.snap_words[k][w] = (uint32_t)v[w];
            }
            cd.n_snaps++;
        } else if (strcmp(tag, "W") == 0 && n >= 4) {
            /* M3d-1 多回合：封裝當前累積（choice/快照）進 mt[mt_n]，
             * 之後的 HPe/Stx/Sld/Fld 歸屬本回合末。 */
            cd.is_mt = 1;
            MTRound* mr = &cd.mt[cd.mt_n];
            mr->choice = cd.choice;
            memcpy(mr->rows, cd.rows, sizeof(cd.rows));
            memcpy(mr->qrow_i, cd.qrow_i, sizeof(cd.qrow_i));
            memcpy(mr->snap_count, cd.snap_count, sizeof(cd.snap_count));
            memcpy(mr->snap_words, cd.snap_words, sizeof(cd.snap_words));
            mr->n_snaps = cd.n_snaps;
            for (int w = 0; w < 4; w++) mr->w_words[w] = v[w];
            cd.n_snaps = 0;   /* 清累積區供下一輪 */
            memset(cd.qrow_i, 0, sizeof(cd.qrow_i));
            g_mt_after_w = 1;
        } else if (strcmp(tag, "Stx") == 0 && n >= 2 + MT_STX_VALS) {
            const int s = (int)v[0], slot = (int)v[1];
            if (cd.is_mt && s < SIDE_COUNT && slot < 2) {
                for (int k = 0; k < MT_STX_VALS; k++)
                    cd.mt[cd.mt_n].stx_expect[s][slot][k] = v[2 + k];
                cd.mt[cd.mt_n].n_stx++;
            }
        } else if (strcmp(tag, "Rp") == 0 && n >= 3) {
            /* M3d-2 擊倒替換：歸屬「剛封裝之回合」的邊界操作 */
            if (cd.is_mt) {
                const int k = cd.mt[cd.mt_n].n_rp;
                if (k < 4) {
                    cd.mt[cd.mt_n].rp_expect[k][0] = v[0];
                    cd.mt[cd.mt_n].rp_expect[k][1] = v[1];
                    cd.mt[cd.mt_n].rp_expect[k][2] = v[2];
                    cd.mt[cd.mt_n].n_rp++;
                }
            }
        } else if (strcmp(tag, "END") == 0) {
            if (cd.has_seed) {
                g_case_fail = 0;
                if (cd.is_mt) mt_run_case(&cd, &db);
                else case_build_and_run(&cd, &db);
                case_reset(&cd);
                cd.has_seed = 0;
            }
        }
    }
    fclose(fp);

    /* battle_replace 單元負測（複驗 N1）：commit 無 pending → -5 不動狀態；
     * game over 後 turn_step → -2（複驗 N-c）。 */
    {
        BattleState st;
        memset(&st, 0, sizeof(st));
        st.reserved = 0u;
        const uint16_t turn_before = st.turn;
        if (battle_replace_commit(&st, &db) != -5 || st.turn != turn_before) {
            printf("[FAIL] battle_replace_commit 無 pending 應回 -5 且不動狀態\n");
            g_fail++;
        } else {
            g_pass++;
        }
        st.game_over = 1u;
        st.phase = PHASE_TURN_ACTION;
        if (turn_step(&st, NULL, &db, NULL) != -2) {
            printf("[FAIL] game over 後 turn_step 應回 -2\n");
            g_fail++;
        } else {
            g_pass++;
        }
    }

    /* M3e-fix 單元：Helping Hand target_side=0xFF（adjacentAlly）——
     * resolveAction getRandomTarget：取同側另一槽存活隊友並消耗 1 顆
     * random(1)（sample 長度 1 仍推進 PRNG）；getActionSpeed 不再擲骰。
     * 對照組：種子先 advance 1 顆 + 顯式隊友目標 → 執行後全狀態逐位元同。 */
    {
        BattleState st1, st2;
        MonConfig ca[TEAM_SIZE], cb[TEAM_SIZE];
        memset(ca, 0, sizeof(ca));
        memset(cb, 0, sizeof(cb));
        /* P1a Chansey：Helping Hand / Splash；P1b Garchomp：Splash */
        ca[0].species_id = 113u; ca[0].ability_id = 46u; ca[0].item_id = 0u;
        ca[0].moves[0] = 286u; ca[0].moves[1] = 150u;
        ca[0].level = 50u; ca[0].nature_id = 23u; ca[0].tera_type = 255u;
        ca[1].species_id = 445u; ca[1].ability_id = 46u; ca[1].item_id = 0u;
        ca[1].moves[0] = 150u;
        ca[1].level = 50u; ca[1].nature_id = 23u; ca[1].tera_type = 255u;
        cb[0].species_id = 113u; cb[0].ability_id = 46u; cb[0].item_id = 0u;
        cb[0].moves[0] = 150u;
        cb[0].level = 50u; cb[0].nature_id = 23u; cb[0].tera_type = 255u;
        cb[1].species_id = 598u; cb[1].ability_id = 46u; cb[1].item_id = 0u;
        cb[1].moves[0] = 150u;
        cb[1].level = 50u; cb[1].nature_id = 23u; cb[1].tera_type = 255u;
        for (int pass = 0; pass < 2; pass++) {
            BattleState* st = (pass == 0) ? &st1 : &st2;
            memset(st, 0, sizeof(*st));
            for (int t = 0; t < 4; t++) {
                st->mons[0][t].cfg = ca[t];
                st->mons[1][t].cfg = cb[t];
                mon_init_from_config(&st->mons[0][t], &db);
                mon_init_from_config(&st->mons[1][t], &db);
            }
            st->active_slots[0][0] = 0; st->active_slots[0][1] = 1;
            st->active_slots[1][0] = 0; st->active_slots[1][1] = 1;
            st->turn = 1;
            st->phase = PHASE_TURN_ACTION;
            st->winner = -1;
            gen5_seed(&st->rng.gen5, 9u, 9u, 9u, 9u);
            if (pass == 1) (void)gen5_random(&st->rng.gen5, 1u);
        }
        JointChoice ch;
        memset(&ch, 0, sizeof(ch));
        for (int s = 0; s < SIDE_COUNT; s++)
            for (int k = 0; k < 2; k++) ch.act[s][k].target_side = 0xFFu;
        ch.act[0][0].kind = JOINT_MOVE;   /* Helping Hand（target_side 0xFF） */
        ch.act[0][0].move_slot = 0u;
        ch.act[0][1].kind = JOINT_MOVE;
        ch.act[0][1].move_slot = 0u;      /* Splash */
        ch.act[1][0].kind = JOINT_MOVE;
        ch.act[1][0].move_slot = 0u;
        ch.act[1][1].kind = JOINT_MOVE;
        ch.act[1][1].move_slot = 0u;
        JointChoice ch_exp = ch;
        ch_exp.act[0][0].target_side = 0u;
        ch_exp.act[0][0].target_slot = 1u;
        const int rc1 = turn_step(&st1, &ch, &db, NULL);
        const int rc2 = turn_step(&st2, &ch_exp, &db, NULL);
        if (rc1 != 0 || rc2 != 0 || memcmp(&st1, &st2, sizeof(st1)) != 0) {
            printf("[FAIL] Helping Hand targetless(0xFF) 與 1-advance+顯式目標不一致（rc=%d,%d）\n",
                   rc1, rc2);
            g_fail++;
        } else {
            g_pass++;
        }
    }

    staticdb_free(&db);

    printf("turn cases: %s (PASS checks=%d FAIL=%d)\n", g_fail == 0 ? "PASS" : "FAIL", g_pass, g_fail);
    return (g_fail == 0) ? 0 : 1;
}
