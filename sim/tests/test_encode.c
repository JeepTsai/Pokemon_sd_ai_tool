/*
 * test_encode.c — M4-c 觀測編碼測試（encode.h 佈局契約＋OTS/CTS 語意鎖定）
 *
 * 覆蓋：
 *   1. OTS 乾淨開局：ally/foe 關鍵欄位（species/stats/hp/active_pos/
 *      tera/status），**對手 pp/maxpp 恆 0**（Showdown 私有語意），
 *      bo3 脈絡換位。
 *   2. 視角交換：encode(s,1) 之 ally 塊 = encode(s,0) 之 foe 塊（逐欄位）。
 *   3. CTS 遮蔽：手設 reveal 位元——可見者種族值/下界 max_hp、未見板凳
 *      全零、已擊倒者仍公開、per-位元閘控（招式/道具/特性/太晶）。
 *   4. status 位元組分解（tox 段數／slp 純計數）。
 *   5. 純函式與確定性：編碼不動 s、重跑逐 byte 一致。
 *   6. 批次：batch[i] == 單發 [i]；1T vs 4T 逐 byte 一致；參數錯誤碼。
 *
 * 用法：test_encode [static_dir]（預設 ../data/static）。
 */
#include "api.h"
#include "api_teams.h"
#include "encode.h"
#include "registry_ids.h"

#include <stdarg.h>
#include <stdio.h>
#include <string.h>

#ifdef _OPENMP
#include <omp.h>
#endif

static int g_pass = 0;
static int g_fail = 0;

static void section(const char* title) {
    printf("\n=== %s ===\n", title);
}

static void check(int cond, const char* fmt, ...) {
    va_list ap;
    va_start(ap, fmt);
    if (cond) {
        g_pass++;
        printf("  [PASS] ");
    } else {
        g_fail++;
        printf("  [FAIL] ");
    }
    vprintf(fmt, ap);
    printf("\n");
    va_end(ap);
}

/* ids 塊偏移：[ally/foe][team_idx] → 基址；欄位見 encode.h。 */
static const int32_t* mon_ids(const EncodedObservation* o, int blk, int t) {
    return &o->ids[OBS_MON_IDS * (blk * TEAM_SIZE + t)];
}
static const float* mon_fl(const EncodedObservation* o, int blk, int t) {
    return &o->floats[OBS_MON_FLOATS * (blk * TEAM_SIZE + t)];
}
/* 全局 ids 基址（OBS_GLOBAL_IDS 起：ally 側 0..8、foe 側 9..17、場地 18..25、
 * turn 26、bo3 27..29）。 */
static const int32_t* glob_ids(const EncodedObservation* o) {
    return &o->ids[OBS_MON_IDS * 2 * TEAM_SIZE];
}

int main(int argc, char** argv) {
    const char* static_dir = (argc >= 2) ? argv[1] : "../data/static";
    char db_path[512];
    char ruleset_path[512];
    snprintf(db_path, sizeof(db_path), "%s/staticdb.bin", static_dir);
    snprintf(ruleset_path, sizeof(ruleset_path), "%s/ruleset_reg_md.bin",
             static_dir);

    int rc = sim_init(db_path, ruleset_path);
    check(rc == SIM_OK, "sim_init == 0，實得 %d", rc);
    if (rc != SIM_OK) {
        printf("\n結果：PASS=%d FAIL=%d\n", g_pass, g_fail);
        return 1;
    }

    BattleState st;
    rc = sim_reset(API_TEAM_A, API_TEAM_B, API_LEADS, 42u, &st);
    check(rc == SIM_OK, "sim_reset == 0，實得 %d", rc);

    /* ------------------------------------------------------------------ */
    section("1. OTS 乾淨開局");
    /* ------------------------------------------------------------------ */
    CrossGameContext bo3 = {{1u, 2u}, 2u, {0, 0, 0, 0, 0}};
    EncodedObservation obs;
    rc = sim_encode_observation(&st, 0, 1, &bo3, &obs);
    check(rc == SIM_OK, "encode(OTS) == 0，實得 %d", rc);
    check(obs.ids[0] == 445 && obs.ids[1 * OBS_MON_IDS] == 149,
          "ally lead species（445/149）");
    check(mon_ids(&obs, 1, 0)[0] == 1000 && mon_ids(&obs, 1, 1)[0] == 1018,
          "foe lead species（1000/1018）");
    check(mon_ids(&obs, 0, 0)[12] == 0 && mon_ids(&obs, 0, 1)[12] == 1 &&
              mon_ids(&obs, 0, 2)[12] == -1,
          "active_pos：lead0=0 lead1=1 板凳=-1");
    check(mon_ids(&obs, 0, 0)[4] == 0 && mon_ids(&obs, 1, 0)[4] == 0,
          "tera_type=0（Normal，OTS 全知）");
    check(mon_ids(&obs, 0, 0)[5] == 89 && mon_ids(&obs, 0, 0)[8] == 182,
          "ally moves[0]=89 moves[3]=182");
    check(mon_ids(&obs, 1, 0)[5] == 263 && mon_ids(&obs, 1, 0)[8] == 182,
          "foe（OTS）moves 照實＝263/182");
    check(mon_fl(&obs, 0, 0)[0] == 1.0f && mon_fl(&obs, 1, 0)[0] == 1.0f,
          "滿血 hp_ratio=1.0");
    check(mon_fl(&obs, 0, 0)[1] == (float)st.mons[0][0].max_hp &&
              mon_fl(&obs, 1, 0)[1] == (float)st.mons[1][0].max_hp,
          "max_hp 精確（OTS）");
    int stats_ok = 1;
    for (int k = 0; k < STAT_COUNT; k++) {
        if (mon_fl(&obs, 1, 0)[2 + k] != (float)st.mons[1][0].stats[k]) {
            stats_ok = 0;
        }
    }
    check(stats_ok, "foe（OTS）實算能力值照實");
    int foe_pp_zero = 1;
    for (int i = 0; i < MOVE_SLOTS; i++) {
        if (mon_fl(&obs, 1, 0)[15 + i] != 0.0f ||
            mon_fl(&obs, 1, 0)[19 + i] != 0.0f) {
            foe_pp_zero = 0;
        }
    }
    check(foe_pp_zero, "對手 pp/maxpp 恆 0（Showdown 私有，OTS 亦然）");
    check(mon_fl(&obs, 0, 0)[15] == (float)st.mons[0][0].pp[0] &&
              mon_fl(&obs, 0, 0)[19] == (float)st.mons[0][0].maxpp[0],
          "ally pp/maxpp 精確");
    check(glob_ids(&obs)[26] == 1, "turn=1");
    check(glob_ids(&obs)[27] == 1 && glob_ids(&obs)[28] == 2 &&
              glob_ids(&obs)[29] == 2,
          "bo3 換位：wins ally=1 foe=2 game=2");

    /* ------------------------------------------------------------------ */
    section("2. 視角交換對稱");
    /* ------------------------------------------------------------------ */
    EncodedObservation obs1;
    rc = sim_encode_observation(&st, 1, 1, &bo3, &obs1);
    check(rc == SIM_OK, "encode(perspective=1) == 0");
    int swap_ok = 1;
    for (int t = 0; t < TEAM_SIZE && swap_ok; t++) {
        for (int f = 0; f < OBS_MON_IDS; f++) {
            if (mon_ids(&obs1, 0, t)[f] != mon_ids(&obs, 1, t)[f] ||
                mon_ids(&obs1, 1, t)[f] != mon_ids(&obs, 0, t)[f]) {
                swap_ok = 0;
                break;
            }
        }
    }
    check(swap_ok, "視角交換＝ally/foe 塊逐欄位互換（ids）");
    int swap_fl = 1;
    for (int t = 0; t < TEAM_SIZE && swap_fl; t++) {
        for (int f = 0; f < OBS_MON_FLOATS; f++) {
            if (f >= 15 && f <= 23) continue;   /* pp/maxpp 為視角私有資訊、
                                                    sub_hp 為視角非對稱
                                                    （ally 精確/foe 0/1）——
                                                    交換對稱**不含**此列；
                                                    開局態 sub_hp=0 故本
                                                    測試不受影響（複驗
                                                    N-r3 之預防性排除） */
            if (mon_fl(&obs1, 0, t)[f] != mon_fl(&obs, 1, t)[f] ||
                mon_fl(&obs1, 1, t)[f] != mon_fl(&obs, 0, t)[f]) {
                swap_fl = 0;
                break;
            }
        }
    }
    check(swap_fl, "視角交換＝ally/foe 塊逐欄位互換（floats，pp/maxpp 私有列除外）");
    check(glob_ids(&obs1)[27] == 2 && glob_ids(&obs1)[28] == 1,
          "bo3 wins 隨視角換位");
    /* 視角私有語意之正面釘死：從 side1 看，team B 為己方 → pp 可知。 */
    check(mon_fl(&obs1, 0, 0)[15] == (float)st.mons[1][0].pp[0] &&
              mon_fl(&obs1, 0, 0)[19] == (float)st.mons[1][0].maxpp[0] &&
              mon_fl(&obs1, 1, 0)[15] == 0.0f,
          "pp/maxpp 隨視角：己方塊精確、對手塊恆 0");

    /* ------------------------------------------------------------------ */
    section("3. CTS 遮蔽語意");
    /* ------------------------------------------------------------------ */
    /* 手設 reveal（引擎未寫入——encode.h 現況註；呼叫端自設）：
     * foe lead0 僅招式槽 0 揭露；foe idx3 已擊倒（未見板凳擊倒前理論不可
     * 達——此處手術態驗證 faint 公開語意）。
     * 複驗 B2：foe lead 之 current_item_id 必須非零——否則「未揭露 item=0」
     * 恆真，bit4 閘控屬空測（突變 f/g 存活根因）。 */
    st.mons[1][0].current_item_id = 234u;
    st.revealed_moves[1][0] = 0x01u;
    st.mons[1][3].hp = 0u;
    st.mons[1][3].volatile_flags |= MON_PERM_FAINTED;
    EncodedObservation cts;
    rc = sim_encode_observation(&st, 0, 0, &bo3, &cts);
    check(rc == SIM_OK, "encode(CTS) == 0，實得 %d", rc);
    check(mon_ids(&cts, 1, 0)[0] == 1000,
          "foe lead0（active）species 公開");
    check(mon_ids(&cts, 1, 0)[5] == 263 && mon_ids(&cts, 1, 0)[6] == 0 &&
              mon_ids(&cts, 1, 0)[7] == 0 && mon_ids(&cts, 1, 0)[8] == 0,
          "僅招式槽 0 揭露（263），其餘 0");
    check(mon_ids(&cts, 1, 0)[2] == 0 && mon_ids(&cts, 1, 0)[3] == 0 &&
              mon_ids(&cts, 1, 0)[4] == OBS_TERA_HIDDEN,
          "CTS 未揭露：ability=0 item=0 tera=255");
    int base_ok = 1;
    {
        const SpeciesEntry* sp =
            staticdb_get_species(sim_db(), 1000u, 0u);
        for (int k = 0; k < STAT_COUNT && sp != NULL; k++) {
            if (mon_fl(&cts, 1, 0)[2 + k] != (float)sp->base_stats[k]) {
                base_ok = 0;
            }
        }
        check(sp != NULL && mon_fl(&cts, 1, 0)[1] ==
                  (float)(sp->base_stats[STAT_HP] + 75u),
              "CTS max_hp＝種族值下界（base+75）");
    }
    check(base_ok, "CTS 能力值＝種族值（非實算）");
    check(mon_ids(&cts, 1, 2)[0] == 0 && mon_ids(&cts, 1, 2)[9] == 0 &&
              mon_fl(&cts, 1, 2)[0] == 0.0f && mon_fl(&cts, 1, 2)[1] == 0.0f,
          "未見板凳（Hydrapple）全零");
    check(mon_ids(&cts, 1, 3)[0] == 1013 && mon_ids(&cts, 1, 3)[13] == 1,
          "已擊倒者：species 公開＋fainted=1（faint 必在場上；Sinistcha=1013）");
    check(mon_ids(&cts, 0, 0)[2] == (int32_t)st.mons[0][0].current_ability_id,
          "ally 恆精確（CTS 不影響己方）");
    /* tera 揭露位元與 PERM_TERA 公開路徑 */
    st.revealed_moves[1][1] = 0x40u;   /* foe lead1 太晶揭露 */
    rc = sim_encode_observation(&st, 0, 0, &bo3, &cts);
    check(mon_ids(&cts, 1, 1)[4] == (int32_t)st.mons[1][1].cfg.tera_type,
          "bit6 → tera_type 揭露");
    /* 複驗 B2 之 128 mask 窮舉（bits0..3 招、bit4 道具（非零正例 234）、
     * bit5 特性、bit6 太晶）——突變 f（移除 item 閘）與 g（bit4/5 對調）
     * 於此必爆。 */
    int mask_fail = 0;
    for (int m = 0; m < 128; m++) {
        st.revealed_moves[1][0] = (uint8_t)m;
        rc = sim_encode_observation(&st, 0, 0, &bo3, &cts);
        if (rc != SIM_OK) { mask_fail++; continue; }
        const int32_t* fi = mon_ids(&cts, 1, 0);
        for (int b = 0; b < MOVE_SLOTS; b++) {
            const int32_t want =
                (m & (1 << b)) ? (int32_t)st.mons[1][0].cfg.moves[b] : 0;
            if (fi[5 + b] != want) mask_fail++;
        }
        if (fi[3] != (((m & 0x10) != 0) ? 234 : 0)) mask_fail++;
        if (fi[2] != (((m & 0x20) != 0)
                          ? (int32_t)st.mons[1][0].current_ability_id
                          : 0)) mask_fail++;
        if (fi[4] != (((m & 0x40) != 0)
                          ? (int32_t)st.mons[1][0].cfg.tera_type
                          : OBS_TERA_HIDDEN)) mask_fail++;
    }
    st.revealed_moves[1][0] = 0x01u;   /* 還原 */
    check(mask_fail == 0,
          "CTS reveal mask 0..127 窮舉（bits0..3 招／bit4 道具／bit5 特性／bit6 太晶）");
    /* 替身語意（複驗 N2）：ally 精確 HP、foe 壓縮 0/1 */
    st.mons[1][0].vol.substitute_hp = 42u;
    st.mons[0][1].vol.substitute_hp = 99u;
    rc = sim_encode_observation(&st, 0, 0, &bo3, &cts);
    check(mon_fl(&cts, 1, 0)[23] == 1.0f && mon_fl(&cts, 0, 1)[23] == 99.0f,
          "替身：ally 精確、foe 壓縮 0/1（Showdown 不顯對手替身 HP）");

    /* ------------------------------------------------------------------ */
    section("4. status 位元組分解");
    /* ------------------------------------------------------------------ */
    st.mons[0][0].status = (uint8_t)(STATUS_TOX | 5u);
    st.mons[0][1].status = 2u;   /* 純計數＝slp */
    rc = sim_encode_observation(&st, 0, 1, NULL, &obs);
    check(rc == SIM_OK, "encode（status 分解前置）== 0");
    check(mon_ids(&obs, 0, 0)[10] == SECONDARY_STATUS_TOX &&
              mon_ids(&obs, 0, 0)[11] == 5,
          "tox：code=4 counter=5");
    check(mon_ids(&obs, 0, 1)[10] == SECONDARY_STATUS_SLP &&
              mon_ids(&obs, 0, 1)[11] == 2,
          "slp（無旗標純計數）：code=5 counter=2");
    /* 複驗 B1 之邊界鎖＋N5 掃描：tox 計數位（bits0..3）與 STATUS_BRN
     * （bit3）重疊——stage 8..15 必須先判 TOX；窮舉 12 例。 */
    {
        struct { uint8_t raw; int code; int cnt; } sc[] = {
            {STATUS_BRN, SECONDARY_STATUS_BRN, 0},
            {STATUS_PAR, SECONDARY_STATUS_PAR, 0},
            {STATUS_PSN, SECONDARY_STATUS_PSN, 0},
            {(uint8_t)(STATUS_TOX | 0u), SECONDARY_STATUS_TOX, 0},
            {(uint8_t)(STATUS_TOX | 5u), SECONDARY_STATUS_TOX, 5},
            {(uint8_t)(STATUS_TOX | 7u), SECONDARY_STATUS_TOX, 7},
            {(uint8_t)(STATUS_TOX | 8u), SECONDARY_STATUS_TOX, 8},
            {(uint8_t)(STATUS_TOX | 15u), SECONDARY_STATUS_TOX, 15},
            {(uint8_t)(STATUS_FRZ | 3u), SECONDARY_STATUS_FRZ, 3},
            {1u, SECONDARY_STATUS_SLP, 1},
            {2u, SECONDARY_STATUS_SLP, 2},
            {0u, SECONDARY_STATUS_NONE, 0},
        };
        int sweep_fail = 0;
        for (int i = 0; i < 12; i++) {
            st.mons[0][0].status = sc[i].raw;
            sim_encode_observation(&st, 0, 1, NULL, &obs);
            const int32_t* ai = mon_ids(&obs, 0, 0);
            if (ai[10] != sc[i].code || ai[11] != sc[i].cnt) sweep_fail++;
        }
        check(sweep_fail == 0,
              "status 分解掃描 12 例（含 tox 5/7/8/15 邊界——bit3 重疊鎖）");
    }

    /* ------------------------------------------------------------------ */
    section("5. 純函式與確定性");
    /* ------------------------------------------------------------------ */
    BattleState snap = st;
    EncodedObservation obs_a, obs_b;
    sim_encode_observation(&st, 0, 1, NULL, &obs_a);
    sim_encode_observation(&st, 0, 1, NULL, &obs_b);
    check(memcmp(&obs_a, &obs_b, sizeof(obs_a)) == 0, "重跑逐 byte 一致");
    check(memcmp(&st, &snap, sizeof(st)) == 0, "編碼不更動 BattleState");

    /* ------------------------------------------------------------------ */
    section("6. 批次與錯誤碼");
    /* ------------------------------------------------------------------ */
    enum { N_B = 16 };
    static BattleState batch_st[N_B];
    static uint8_t persp[N_B];
    static EncodedObservation batch_out[N_B];
    static EncodedObservation batch_out4[N_B];
    for (int i = 0; i < N_B; i++) {
        rc = sim_reset(API_TEAM_A, API_TEAM_B, API_LEADS,
                       (uint64_t)(0x100u + i), &batch_st[i]);
        if (rc != SIM_OK) break;
        persp[i] = (uint8_t)(i & 1);
    }
    check(rc == SIM_OK, "批次狀態構建 ×16");
#ifdef _OPENMP
    omp_set_num_threads(1);
#endif
    rc = sim_encode_batch(batch_st, persp, 1, N_B, &bo3, batch_out);
    check(rc == SIM_OK, "encode_batch 1T == 0");
#ifdef _OPENMP
    omp_set_num_threads(4);
#endif
    rc = sim_encode_batch(batch_st, persp, 1, N_B, &bo3, batch_out4);
    check(rc == SIM_OK, "encode_batch 4T == 0");
    check(memcmp(batch_out, batch_out4, sizeof(batch_out)) == 0,
          "1T vs 4T 批次逐 byte 一致");
    int single_ok = 1;
    for (int i = 0; i < N_B; i++) {
        EncodedObservation single;
        sim_encode_observation(&batch_st[i], persp[i], 1, &bo3, &single);
        if (memcmp(&single, &batch_out[i], sizeof(single)) != 0) single_ok = 0;
    }
    check(single_ok, "batch[i] == 單發 [i]（16/16）");

    rc = sim_encode_observation(&st, 2, 1, NULL, &obs);
    check(rc == SIM_ERR_ARGS, "side 界外 → -6，實得 %d", rc);
    rc = sim_encode_observation(&st, 0, 2, NULL, &obs);
    check(rc == SIM_ERR_ARGS, "is_ots=2 → -6，實得 %d", rc);
    rc = sim_encode_batch(NULL, persp, 1, N_B, &bo3, batch_out);
    check(rc == SIM_ERR_ARGS, "states NULL → -6，實得 %d", rc);
    uint8_t bad_persp[N_B];
    memset(bad_persp, 2, sizeof(bad_persp));
    rc = sim_encode_batch(batch_st, bad_persp, 1, N_B, &bo3, batch_out);
    check(rc == SIM_ERR_ARGS, "perspective 界外 → -6，實得 %d", rc);
    rc = sim_encode_batch(batch_st, persp, 1, 0, &bo3, batch_out);
    check(rc == SIM_ERR_ARGS, "n=0 → -6，實得 %d", rc);
    rc = sim_encode_batch(batch_st, NULL, 1, N_B, &bo3, batch_out);
    check(rc == SIM_ERR_ARGS, "perspective_sides NULL → -6，實得 %d", rc);
    rc = sim_encode_batch(batch_st, persp, 1, N_B, &bo3, NULL);
    check(rc == SIM_ERR_ARGS, "out_batch NULL → -6，實得 %d", rc);

    /* ------------------------------------------------------------------ */
    section("7. Transform 觀測編碼（M3f）");
    /* ------------------------------------------------------------------ */
    {
        MonConfig ta_t[TEAM_SIZE];
        MonConfig tb_t[TEAM_SIZE];
        memset(ta_t, 0, sizeof(ta_t));
        memset(tb_t, 0, sizeof(tb_t));
        ta_t[0] = (MonConfig)API_MON(132u, 150u, 144u, 182u, 0u, 0u); /* Ditto/Imposter */
        ta_t[0].item_id = 183u;                                     /* Choice Scarf */
        ta_t[1] = API_TEAM_A[3];
        tb_t[0] = API_TEAM_A[0];                                    /* Garchomp */
        tb_t[1] = API_TEAM_A[1];                                    /* Dragonite */
        const int leads_t[4] = {0, 1, 0, 1};
        BattleState ts;
        rc = sim_reset(ta_t, tb_t, leads_t, 0xE0C0DEu, &ts);
        check(rc == SIM_OK, "Transform encode reset == 0，實得 %d", rc);
        const MonState* d = &ts.mons[0][0];
        const MonState* tgt = &ts.mons[1][1];
        EncodedObservation ot;
        rc = sim_encode_observation(&ts, 0, 1, NULL, &ot);
        check(rc == SIM_OK, "encode(OTS, ally 視角) == 0，實得 %d", rc);
        const int32_t* ai = mon_ids(&ot, 0, 0);
        const float* af = mon_fl(&ot, 0, 0);
        check(ai[0] == 149 && ai[1] == 0 && ai[2] == 39 && ai[3] == 183,
              "Obs：species=149 Dragonite／forme=0／ability=39／item=183");
        check(ai[5] == (int32_t)tb_t[1].moves[0] &&
                  ai[6] == (int32_t)tb_t[1].moves[1] &&
                  ai[7] == (int32_t)tb_t[1].moves[2] &&
                  ai[8] == (int32_t)tb_t[1].moves[3],
              "Obs：moves 取變身後招式（%d,%d,%d,%d）",
              ai[5], ai[6], ai[7], ai[8]);
        check(ai[15] == TYPE_DRAGON && ai[16] == TYPE_FLYING,
              "Obs：types 取變身後屬性 Dragon/Flying（%d/%d）",
              ai[15], ai[16]);
        check(af[0] == 1.0f && af[1] == 139.0f &&
                  af[2] == 139.0f && af[3] == (float)tgt->stats[STAT_ATK],
              "Obs：hp_ratio/max_hp=139 不變；實算 Atk 取目標 Dragonite");
        int pp_ok = 1;
        for (int i = 0; i < MOVE_SLOTS; i++) {
            if (af[15 + i] != 5.0f || af[19 + i] != 5.0f) pp_ok = 0;
        }
        check(pp_ok, "Obs：變身後 ally pp/maxpp = 5");
        /* CTS 對手視角：species 公開，能力/道具/招式依 reveal 位元閘控 */
        EncodedObservation oc;
        rc = sim_encode_observation(&ts, 1, 0, NULL, &oc);
        check(rc == SIM_OK, "encode(CTS, foe 視角) == 0");
        const int32_t* fi = mon_ids(&oc, 1, 0);
        check(fi[0] == 149 && fi[2] == 0 && fi[3] == 0 &&
                  fi[5] == 0 && fi[6] == 0 && fi[7] == 0 && fi[8] == 0,
              "CTS 未揭露：species=149 公開、ability/item/moves 遮罩為 0");
        ts.revealed_moves[0][0] = 0x3Fu;   /* 招式 0..3 + 道具 bit4 + 特性 bit5 */
        rc = sim_encode_observation(&ts, 1, 0, NULL, &oc);
        fi = mon_ids(&oc, 1, 0);
        check(rc == SIM_OK && fi[2] == 39 && fi[3] == 183 &&
                  fi[5] == (int32_t)tb_t[1].moves[0] &&
                  fi[8] == (int32_t)tb_t[1].moves[3],
              "CTS 揭露後：變身後的 ability/item/moves 輸出");
        check(d->cfg.species_id == 132u && d->cfg.moves[0] == 144u &&
                  mon_move_id(d, 0) == 127u,
              "encode 不改 cfg（species 132/moves[0] 144）；mon_move_id=127");
    }

    sim_shutdown();
    check(sim_encode_observation(&st, 0, 1, NULL, &obs) == SIM_ERR_NOT_INIT,
          "shutdown 後 encode → -100");

    printf("\n結果：PASS=%d FAIL=%d\n", g_pass, g_fail);
    return (g_fail == 0) ? 0 : 1;
}
