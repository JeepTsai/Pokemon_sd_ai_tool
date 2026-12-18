/*
 * test_damage.c — M2a 傷害校準測試
 *
 * 執行（工作目錄 = sim/）：
 *   ./test_damage [cases_path] [static_dir]
 *   預設 cases_path = tests/cases/damage_cases.txt、static_dir = ../data/static
 *
 * 案例檔由 data/scripts/gen_calibration_cases.mjs 以本機 Showdown 引擎產生
 * （Oracle 期望值 = actions.getDamage() 全 16 段亂數，升冪 85%..100%）。
 * 鐵則 #5：actual[r] == expected[r]，誤差容忍 = 0。
 */
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <stdint.h>
#include <stdbool.h>

#include "ids.h"
#include "staticdb.h"
#include "damage.h"
#include "effects.h"

static int g_pass = 0;
static int g_fail = 0;
static int g_case_fail = 0;
static int g_immune_cases = 0;

/* ------------------------------------------------------------------ */
/* 逐行整數解析（strtol walk；空行 / '#' 註解略過）                       */
/* ------------------------------------------------------------------ */

static bool next_int(const char** cursor, long* out) {
    const char* p = *cursor;
    char* end;
    while (*p == ' ' || *p == '\t' || *p == '\r' || *p == '\n') p++;
    if (*p == '\0' || *p == '#') return false;
    *out = strtol(p, &end, 10);
    if (end == p) return false;
    *cursor = end;
    return true;
}

static bool expect_ints(const char* cursor, long* vals, int n) {
    int i;
    for (i = 0; i < n; i++) {
        if (!next_int(&cursor, &vals[i])) return false;
    }
    return true;
}

/* ------------------------------------------------------------------ */
/* 案例欄位組裝                                                         */
/* ------------------------------------------------------------------ */

/* MON 欄位（34 個整數）：
 *   level t1 t2 bt1 bt2 terastate teratype ability item species hp maxhp
 *   stats[6] boosts[7] status gender speed active_turns fallen nfe
 *   terapagos_stellar stellar_mask gem_active */
#define MON_FIELDS 34

static bool fill_mon(const char* cursor, DamageMon* m) {
    long v[MON_FIELDS];
    int i;
    memset(m, 0, sizeof(*m));
    if (!expect_ints(cursor, v, MON_FIELDS)) return false;
    m->level = (uint8_t)v[0];
    m->types[0] = (uint8_t)v[1];
    m->types[1] = (uint8_t)v[2];
    m->base_types[0] = (uint8_t)v[3];
    m->base_types[1] = (uint8_t)v[4];
    m->tera_state = (uint8_t)v[5];
    m->tera_type = (uint8_t)v[6];
    m->ability_id = (uint16_t)v[7];
    m->item_id = (uint16_t)v[8];
    m->species_id = (uint16_t)v[9];
    m->hp = (uint16_t)v[10];
    m->max_hp = (uint16_t)v[11];
    for (i = 0; i < STAT_COUNT; i++) m->stats[i] = (uint16_t)v[12 + i];
    for (i = 0; i < BOOST_STAT_COUNT; i++) m->boosts[i] = (int8_t)v[18 + i];
    m->status = (uint8_t)v[25];
    m->gender = (uint8_t)v[26];
    m->speed = (uint16_t)v[27];
    m->active_turns = (uint8_t)v[28];
    m->fallen = (uint8_t)v[29];
    m->is_nfe = (uint8_t)v[30];
    m->is_terapagos_stellar = (uint8_t)v[31];
    m->stellar_boosted_mask = (uint32_t)v[32];
    m->gem_active = (uint8_t)v[33];
    return true;
}

static void run_case(const char* name, const DamageInput* in,
                     const long expected[16], int confusion) {
    uint16_t actual[16];
    bool all_zero = true;
    int r;
    bool ok = true;

    if (confusion) {
        for (r = 0; r < 16; r++) {
            actual[r] = damage_calc_confusion_roll(in, (uint8_t)r);
        }
    } else {
        damage_calc_all_rolls(in, actual);
        /* 介面 B（單 roll）與介面 A（全 16 roll 展開）必須完全一致 */
        for (r = 0; r < 16; r++) {
            uint16_t single = damage_calc_roll(in, (uint8_t)r);
            if (single != actual[r]) {
                if (ok) {
                    printf("[FAIL] %s roll-API mismatch move_id=%u\n", name, in->move.move_id);
                    ok = false;
                }
                printf("       roll %2d: single=%u all_rolls=%u\n", r, single, actual[r]);
                g_fail++;
            } else {
                g_pass++;
            }
        }
    }
    for (r = 0; r < 16; r++) {
        if (expected[r] != 0) all_zero = false;
        if ((long)actual[r] != expected[r]) {
            if (ok) {
                printf("[FAIL] %s move_id=%u\n", name, in->move.move_id);
                ok = false;
            }
            printf("       roll %2d (factor %d%%): actual=%u expected=%ld\n",
                   r, 85 + r, actual[r], expected[r]);
            g_fail++;
        } else {
            g_pass++;
        }
    }
    if (!ok) g_case_fail++;
    if (all_zero) g_immune_cases++;
}

/* MinGW 無 POSIX getline：fgets + 自動成長緩衝 */
static bool read_line(FILE* fp, char** buf, size_t* cap) {
    size_t used = 0;
    if (*buf == NULL) {
        *cap = 1024;
        *buf = (char*)malloc(*cap);
        if (*buf == NULL) return false;
    }
    (*buf)[0] = '\0';
    for (;;) {
        if (fgets(*buf + used, (int)(*cap - used), fp) == NULL) {
            return used > 0;
        }
        used += strlen(*buf + used);
        if (used > 0 && (*buf)[used - 1] == '\n') return true;
        if (used + 1 < *cap) return true;   /* EOF 無換行 */
        {
            size_t new_cap = *cap * 2;
            char* tmp = (char*)realloc(*buf, new_cap);
            if (tmp == NULL) return false;
            *buf = tmp;
            *cap = new_cap;
        }
    }
}

/* ------------------------------------------------------------------ */
/* 主流程                                                               */
/* ------------------------------------------------------------------ */

int main(int argc, char** argv) {
    const char* cases_path = (argc >= 2) ? argv[1] : "tests/cases/damage_cases.txt";
    const char* static_dir = (argc >= 3) ? argv[2] : "../data/static";
    char db_path[512];
    StaticDB db;
    FILE* fp;
    char* line = NULL;
    size_t line_cap = 0;
    int cases = 0;
    int field_errors = 0;
    char cur_name[128] = "";
    DamageInput in;
    int have_case = 0;
    int have_expected = 0;
    int in_move_confusion = 0;
    long expected[16];

    snprintf(db_path, sizeof(db_path), "%s/staticdb.bin", static_dir);
    if (staticdb_load(db_path, &db) != STATICDB_OK) {
        fprintf(stderr, "[FAIL] staticdb_load(%s)\n", db_path);
        return 1;
    }

    fp = fopen(cases_path, "rb");
    if (fp == NULL) {
        fprintf(stderr, "[FAIL] cannot open cases file %s\n", cases_path);
        staticdb_free(&db);
        return 1;
    }

    while (read_line(fp, &line, &line_cap)) {
        const char* p;
        char key[16];
        long vals[64];

        p = line;
        while (*p == ' ' || *p == '\t' || *p == '\r') p++;
        if (*p == '\0' || *p == '\n' || *p == '#') continue;
        if (sscanf(p, "%15s", key) != 1) continue;

        if (strcmp(key, "CASE") == 0) {
            if (have_case && have_expected) {
                run_case(cur_name, &in, expected, in_move_confusion);
            }
            if (sscanf(p, "CASE %127s", cur_name) != 1) cur_name[0] = '\0';
            memset(&in, 0, sizeof(in));
            in.db = &db;
            have_case = 1;
            in_move_confusion = 0;
            have_expected = 0;
            cases++;
            continue;
        }
        if (!have_case) continue;

        if (strcmp(key, "MOVE") == 0) {
            if (!expect_ints(p + 4, vals, 24)) {
                fprintf(stderr, "[FAIL] MOVE field count: %s\n", cur_name);
                field_errors++;
                continue;
            }
            in.move.move_id = (uint16_t)vals[0];
            in.move.base_power_override = (uint16_t)vals[1];
            in.move.type_override = (uint8_t)vals[2];
            in.move.category_override = (uint8_t)vals[3];
            in.move.crit = (uint8_t)vals[4];
            in.move.spread_hit = (uint8_t)vals[5];
            in.move.parental_bond_hit = (uint8_t)vals[6];
            in.move.stellar_boosted = (uint8_t)vals[7];
            in.move.force_stab = (uint8_t)vals[8];
            in.move.ignore_immunity = (uint8_t)vals[9];
            in.move.ignore_neg_offensive = (uint8_t)vals[10];
            in.move.ignore_pos_defensive = (uint8_t)vals[11];
            in.move.ignore_offensive = (uint8_t)vals[12];
            in.move.ignore_defensive = (uint8_t)vals[13];
            in.move.override_offensive_stat = (uint8_t)vals[14];
            in.move.override_defensive_stat = (uint8_t)vals[15];
            in.move.infiltrates = (uint8_t)vals[16];
            in.move.analytic_active = (uint8_t)vals[17];
            in.move.sheer_force_boosted = (uint8_t)vals[18];
            in.move.effect_flags_override = (uint32_t)vals[19];
            in.move.companion_used = (uint8_t)vals[20];
            in.move.fixed_damage = (uint16_t)vals[21];
            in.move.offensive_from_target = (uint8_t)vals[22];
            in_move_confusion = (uint8_t)vals[23];
        } else if (strcmp(key, "A") == 0) {
            if (!fill_mon(p + 1, &in.attacker)) {
                fprintf(stderr, "[FAIL] A field count: %s\n", cur_name);
                field_errors++;
            }
        } else if (strcmp(key, "D") == 0) {
            if (!fill_mon(p + 1, &in.defender)) {
                fprintf(stderr, "[FAIL] D field count: %s\n", cur_name);
                field_errors++;
            }
        } else if (strcmp(key, "F") == 0) {
            if (!expect_ints(p + 1, vals, 14)) {
                fprintf(stderr, "[FAIL] F field count: %s\n", cur_name);
                field_errors++;
                continue;
            }
            in.field.weather = (uint8_t)vals[0];
            in.field.terrain = (uint8_t)vals[1];
            in.field.doubles = (uint8_t)vals[2];
            in.field.defender_screens = (uint8_t)vals[3];
            in.field.attacker_grounded = (uint8_t)vals[4];
            in.field.defender_grounded = (uint8_t)vals[5];
            in.field.attacker_ally_ability_id = (uint16_t)vals[6];
            in.field.defender_ally_ability_id = (uint16_t)vals[7];
            in.field.attacker_ally_speed = (uint16_t)vals[8];
            in.field.defender_ally_speed = (uint16_t)vals[9];
            in.field.ruin_def_speed = (uint16_t)vals[10];
            in.field.ruin_spd_speed = (uint16_t)vals[11];
            in.field.ruin_atk_speed = (uint16_t)vals[12];
            in.field.ruin_spa_speed = (uint16_t)vals[13];
        } else if (strcmp(key, "E") == 0) {
            if (!expect_ints(p + 1, vals, 16)) {
                fprintf(stderr, "[FAIL] E field count: %s\n", cur_name);
                field_errors++;
                continue;
            }
            memcpy(expected, vals, sizeof(expected));
            have_expected = 1;
        } else if (strcmp(key, "END") == 0) {
            if (have_case && have_expected) {
                run_case(cur_name, &in, expected, in_move_confusion);
            }
            have_case = 0;
            have_expected = 0;
        }
    }
    if (have_case && have_expected) {
        run_case(cur_name, &in, expected, in_move_confusion);
    }

    free(line);
    fclose(fp);
    staticdb_free(&db);

    printf("\n== damage cases ==\n");
    printf("cases=%d roll-checks pass=%d fail=%d\n", cases, g_pass, g_fail);
    printf("mismatched-cases=%d field-errors=%d immune-cases=%d\n",
           g_case_fail, field_errors, g_immune_cases);
    if (g_fail > 0 || field_errors > 0) {
        printf("RESULT: FAIL\n");
        return 1;
    }
    printf("RESULT: PASS\n");
    return 0;
}
