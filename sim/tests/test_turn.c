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
static char g_case_name_buf[64];
static const char* g_case_name = "(none)";

#define MAX_QROWS 24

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
} CaseData;

static void case_reset(CaseData* c) {
    memset(c, 0, sizeof(*c));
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
                cd.hp_expect[s][slot] = v[2];
                cd.n_hp_expect++;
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
                for (int k = 0; k < 6; k++) cd.sld_expect[s][k] = v[1 + k];
                cd.n_sld++;
            }
        } else if (strcmp(tag, "Fld") == 0 && n >= 1) {
            cd.fld_expect = v[0];
            cd.n_fld++;
            if (n >= 5) {
                cd.fld_weather = (uint8_t)v[1];
                cd.fld_weather_turns = (uint8_t)v[2];
                cd.fld_terrain = (uint8_t)v[3];
                cd.fld_terrain_turns = (uint8_t)v[4];
                cd.n_fld_ext++;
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
        } else if (strcmp(tag, "A") == 0 && n >= 9) {
            const int s = (int)v[0], slot = (int)v[1];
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
        } else if (strcmp(tag, "END") == 0) {
            if (cd.has_seed) {
                g_case_fail = 0;
                case_build_and_run(&cd, &db);
                case_reset(&cd);
                cd.has_seed = 0;
            }
        }
    }
    fclose(fp);
    staticdb_free(&db);

    printf("turn cases: %s (PASS checks=%d FAIL=%d)\n", g_fail == 0 ? "PASS" : "FAIL", g_pass, g_fail);
    return (g_fail == 0) ? 0 : 1;
}
