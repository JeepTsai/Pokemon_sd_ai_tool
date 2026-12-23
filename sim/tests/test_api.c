/*
 * test_api.c — M4-a API 層測試（api.h 契約鎖定）
 *
 * 覆蓋：
 *   1. sim_init/shutdown 生命週期與錯誤路徑（壞路徑、重複 init、ruleset 尺寸）。
 *   2. sim_reset 驗證：leads 錯誤碼、species 不在 staticdb、ruleset 合法性
 *      （Chi-Yu 非法種／mask off 放行）、開局狀態欄位（active_turns=1 等）。
 *   3. façade 等價：sim_step/sim_replace 與 turn_step/battle_replace 引擎直呼
 *      逐回合全狀態 memcmp（60 回合或終局）；-3/-2 直通與「狀態完全不動」。
 *   4. sim_rollout_batch：1T vs 4T 結果逐 byte 一致（OpenMP 確定性）、
 *      重跑一致、異 seed 相異、choice_retries 恆 0（合法過濾器完備）、
 *      終局統計（雙方勝場>0、回合數界內）、參數驗證錯誤碼。
 *   5. sim_legal_actions：開局/手術態遮罩位元（pp/fakeout/死者板凳/
 *      tera side 旗標/mega 石）、遮罩⇔-3 逐一等價窮舉、隨機策略重構
 *      不變性（256 場聚合指紋釘死）、錯誤碼。
 *   6. shutdown 後 API 拒用（SIM_ERR_NOT_INIT）與再 init 可用。
 *   7b. C0 sim_step_forced_rolls：forced roll 0/15 對 preview min/max、
 *       spread nibble 順序、count=0 parity、count>16 保狀態、override 清除、
 *       forced 與 natural 的 PRNG 消耗 parity。
 *   7c. C1a Steam Engine（Water/Fire +6 Spe）、Weather Ball（四天氣動態
 *       type/BP×2）、Terrain Pulse（接地者地形 type/BP×2、飛行者不變）、
 *       Gastro Acid 抑制 Levitate 接地、Eelevate 不接地（共 8 checks）。
 *   7d. C1b grounding：Gravity/Smack Down/Roost/Iron Ball/Ingrain 接地預覽、
 *       Gravity move field、Smack Down/Gastro Acid/Ingrain volatile、Roost heal、
 *       Roost Ice weakness、Gravity accuracy、Smack Down skips Roost target（13 checks）。
 *
 * 用法：test_api [static_dir]（預設 ../data/static——載入 staticdb.bin 與
 * ruleset_reg_md.bin）。
 */
#include "api.h"
#include "api_teams.h"

#include <stdarg.h>
#include <stdio.h>
#include <string.h>

#include "registry_ids.h"
#include "rng.h"
#include "encode.h"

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

/* ------------------------------------------------------------------------- */
/* §3 輔助：引擎直呼參考構建與驅動（鏡像 test_turn.c case_build_and_run）        */
/* ------------------------------------------------------------------------- */

static void build_ref_state(BattleState* ref, const uint32_t words[4]) {
    memset(ref, 0, sizeof(*ref));
    for (int s = 0; s < SIDE_COUNT; s++) {
        const MonConfig* team = (s == 0) ? API_TEAM_A : API_TEAM_B;
        for (int t = 0; t < TEAM_SIZE; t++) {
            ref->mons[s][t].cfg = team[t];
            mon_init_from_config(&ref->mons[s][t], sim_db());
        }
        ref->active_slots[s][0] = 0;
        ref->active_slots[s][1] = 1;
    }
    ref->turn = 1;
    ref->phase = PHASE_TURN_ACTION;
    ref->winner = -1;
    gen5_seed(&ref->rng.gen5, words[0], words[1], words[2], words[3]);
}

static int needs_foe_target(uint8_t target) {
    return target == TARGET_NORMAL || target == TARGET_ANY ||
           target == TARGET_ADJACENT_FOE;
}

/* 固定模式 choice：第一合法招（否則第一合法換入），目標隨機活敵。
 * 合法性鏡像 = api.c random_choice 之過濾條件（pp>0、fakeout 禁用、
 * 需活敵者有活敵）——本測試之目的是 façade 等價，兩路徑收到位元組相同之
 * choice 即可比對；過濾器完備性由 §4 之 choice_retries==0 鎖定。 */
static void pattern_choice(const BattleState* s, PCG32_Rng* pr,
                            JointChoice* out) {
    memset(out, 0, sizeof(*out));
    for (int side = 0; side < SIDE_COUNT; side++) {
        for (int slot = 0; slot < 2; slot++) {
            JointAction* ja = &out->act[side][slot];
            ja->target_side = 0xFFu;
            const int8_t ti = s->active_slots[side][slot];
            if (ti < 0) continue;
            const MonState* mon = &s->mons[side][ti];
            if (mon->hp == 0u) continue;

            int live_foes = 0;
            for (int k = 0; k < 2; k++) {
                const int8_t fti = s->active_slots[1 - side][k];
                if (fti >= 0 && s->mons[1 - side][fti].hp > 0) live_foes++;
            }
            int pick = -1;
            for (int ms = 0; ms < MOVE_SLOTS; ms++) {
                const uint16_t mv_id = mon->cfg.moves[ms];
                if (mv_id == MOVE_NONE || mon->pp[ms] == 0u) continue;
                if (mv_id == MOVE_FAKEOUT &&
                    mon->vol.active_move_actions != 0u) continue;
                const MoveEntry* mv = staticdb_get_move(sim_db(), mv_id);
                if (mv == NULL) continue;
                if (needs_foe_target(mv->target) && live_foes == 0) continue;
                pick = ms;
                break;
            }
            if (pick >= 0) {
                ja->kind = (uint8_t)JOINT_MOVE;
                ja->move_slot = (uint8_t)pick;
                const MoveEntry* mv =
                    staticdb_get_move(sim_db(), mon->cfg.moves[pick]);
                if (needs_foe_target(mv->target)) {
                    uint8_t foes[2];
                    int nf = 0;
                    for (int k = 0; k < 2; k++) {
                        const int8_t fti = s->active_slots[1 - side][k];
                        if (fti >= 0 && s->mons[1 - side][fti].hp > 0) {
                            foes[nf++] = (uint8_t)k;
                        }
                    }
                    if (nf > 0) {
                        ja->target_side = (uint8_t)(1 - side);
                        ja->target_slot =
                            foes[pcg32_bounded(pr, (uint32_t)nf)];
                    }
                }
            } else {
                for (int t = 0; t < TEAM_SIZE; t++) {
                    if (t == (int)s->active_slots[side][0] ||
                        t == (int)s->active_slots[side][1]) continue;
                    const MonState* m = &s->mons[side][t];
                    if (m->cfg.species_id == SPECIES_NONE || m->hp == 0u) {
                        continue;
                    }
                    ja->kind = (uint8_t)JOINT_SWITCH;
                    ja->switch_team_idx = (uint8_t)t;
                    break;
                }
            }
        }
    }
}

/* 擊倒替換（確定性：第一活體備援）——兩路徑各自呼叫（狀態相同 → 選擇相同）。 */
static void drive_replace_first(BattleState* st, int use_api) {
    int applied = 0;
    for (int side = 0; side < SIDE_COUNT; side++) {
        for (int slot = 0; slot < 2; slot++) {
            const int8_t ti = st->active_slots[side][slot];
            if (ti < 0) continue;
            const MonState* cur = &st->mons[side][ti];
            if (cur->hp != 0u ||
                (cur->volatile_flags & MON_PERM_FAINTED) == 0u) continue;
            for (int t = 0; t < TEAM_SIZE; t++) {
                if (t == (int)st->active_slots[side][0] ||
                    t == (int)st->active_slots[side][1]) continue;
                const MonState* m = &st->mons[side][t];
                if (m->cfg.species_id == SPECIES_NONE || m->hp == 0u) continue;
                if (use_api) {
                    sim_replace_apply(st, side, slot, t);
                } else {
                    battle_replace_apply(st, side, slot, t);
                }
                applied = 1;
                break;
            }
        }
    }
    if (applied) {
        if (use_api) sim_replace_commit(st);
        else battle_replace_commit(st, sim_db());
    }
}

/* ------------------------------------------------------------------------- */
/* 主測試                                                                      */
/* ------------------------------------------------------------------------- */

int main(int argc, char** argv) {
    const char* static_dir = (argc >= 2) ? argv[1] : "../data/static";
    char db_path[512];
    char ruleset_path[512];
    snprintf(db_path, sizeof(db_path), "%s/staticdb.bin", static_dir);
    snprintf(ruleset_path, sizeof(ruleset_path),
             "%s/ruleset_reg_md.bin", static_dir);

    /* ------------------------------------------------------------------ */
    section("1. sim_init 生命週期與錯誤路徑");
    /* ------------------------------------------------------------------ */
    int rc = sim_init("no_such_staticdb_file.bin", NULL);
    check(rc == STATICDB_ERR_IO, "壞路徑 init → STATICDB_ERR_IO(-1)，實得 %d", rc);
    rc = sim_init(db_path, ruleset_path);
    check(rc == SIM_OK, "sim_init(db+ruleset_reg_md) == 0，實得 %d", rc);
    check(sim_db() != NULL, "sim_db() 非 NULL");
    check(sim_ruleset_active() == 1, "ruleset 驗證層作用中");
    rc = sim_init(db_path, NULL);
    check(rc == SIM_ERR_ALREADY, "重複 init → SIM_ERR_ALREADY(-101)，實得 %d", rc);
    sim_shutdown();
    rc = sim_init(db_path, "no_such_ruleset.bin");
    check(rc == SIM_ERR_RULESET, "ruleset 壞路徑（shutdown 後重試）→ -102，實得 %d",
          rc);
    check(sim_db() == NULL, "ruleset 失敗即 shutdown：handle 已清");
    rc = sim_init(db_path, ruleset_path);
    check(rc == SIM_OK, "ruleset 失敗後重新 init == 0，實得 %d", rc);

    /* ------------------------------------------------------------------ */
    section("2. sim_reset 驗證與開局狀態構建");
    /* ------------------------------------------------------------------ */
    BattleState st;
    rc = sim_reset(API_TEAM_A, API_TEAM_B, API_LEADS, 0x1234u, &st);
    check(rc == SIM_OK, "合法隊伍 reset == 0，實得 %d", rc);
    check(st.active_slots[0][0] == 0 && st.active_slots[0][1] == 1 &&
              st.active_slots[1][0] == 0 && st.active_slots[1][1] == 1,
          "active_slots = leads");
    check(st.phase == PHASE_TURN_ACTION && st.turn == 1 && st.winner == -1 &&
              st.game_over == 0,
          "phase/turn/winner/game_over 開局值");
    check(st.mons[0][0].hp == st.mons[0][0].max_hp && st.mons[0][0].max_hp > 0,
          "lead 滿血（max_hp=%u）", (unsigned)st.mons[0][0].max_hp);
    check(st.mons[0][0].vol.active_turns == 1,
          "開局 lead active_turns=1（Showdown ctor 口徑）");
    check(st.mons[0][0].pp[0] == st.mons[0][0].maxpp[0] &&
              st.mons[0][0].pp[0] > 0,
          "pp = maxpp = calculatePP（Earthquake pp=%u）",
          (unsigned)st.mons[0][0].pp[0]);
    /* 複驗 B3：splitmix64 雪崩向量硬編碼釘死（原「reset 灌字 vs gen5 回吐」
     * 比對兩側同用 sim_seed_words，為套套邏輯——突變 c 存活）。向量已以
     * 參考實現獨立複算核實。 */
    uint32_t w[4];
    sim_seed_words(0x1234u, w);
    check(w[0] == 0x3888u && w[1] == 0xd5e2u && w[2] == 0x2f87u &&
              w[3] == 0x5f64u,
          "sim_seed_words(0x1234) 雪崩向量釘死（%04x %04x %04x %04x）",
          (unsigned)w[0], (unsigned)w[1], (unsigned)w[2], (unsigned)w[3]);
    sim_seed_words(0u, w);
    check(w[0] == 0xcdafu && w[1] == 0x7b1du && w[2] == 0xa839u &&
              w[3] == 0xe220u,
          "sim_seed_words(0) 雪崩向量釘死（%04x %04x %04x %04x）",
          (unsigned)w[0], (unsigned)w[1], (unsigned)w[2], (unsigned)w[3]);
    /* 管線接線（非雪崩斷言）：reset 之 gen5 種子確為 sim_seed_words 展開 */
    sim_seed_words(0x1234u, w);
    uint32_t wchk[4];
    gen5_get_words(&st.rng.gen5, wchk);
    check(wchk[0] == w[0] && wchk[1] == w[1] && wchk[2] == w[2] && wchk[3] == w[3],
          "reset 之 gen5 種子 = sim_seed_words 展開");

    const int bad_range[4] = {0, 6, 0, 1};
    rc = sim_reset(API_TEAM_A, API_TEAM_B, bad_range, 1u, &st);
    check(rc == SIM_ERR_LEAD_RANGE, "lead 界外 → -2，實得 %d", rc);
    const int bad_dup[4] = {3, 3, 0, 1};
    rc = sim_reset(API_TEAM_A, API_TEAM_B, bad_dup, 1u, &st);
    check(rc == SIM_ERR_LEAD_DUP, "同側 lead 重複 → -4，實得 %d", rc);

    MonConfig ta[TEAM_SIZE];
    memcpy(ta, API_TEAM_A, sizeof(ta));
    memset(&ta[2], 0, sizeof(ta[2]));   /* slot2 挖空 */
    const int bad_empty[4] = {2, 1, 0, 1};
    rc = sim_reset(ta, API_TEAM_B, bad_empty, 1u, &st);
    check(rc == SIM_ERR_LEAD_EMPTY, "lead 指向未配置成員 → -3，實得 %d", rc);

    /* Chi-Yu（1004）：Reg M-D 非法種——mask on 應拒 */
    MonConfig ta_illegal[TEAM_SIZE];
    memcpy(ta_illegal, API_TEAM_A, sizeof(ta_illegal));
    ta_illegal[5] = (MonConfig)API_MON(1004u, 284u, 53u, 58u, 85u, 182u);
    rc = sim_reset(ta_illegal, API_TEAM_B, API_LEADS, 1u, &st);
    check(rc == SIM_ERR_ILLEGAL, "Chi-Yu + mask on → -5，實得 %d", rc);
    /* species 不在 staticdb（mon_init 會靜默跳過 → hp=0 隱炸彈）：無 mask 亦拒 */
    MonConfig ta_unknown[TEAM_SIZE];
    memcpy(ta_unknown, API_TEAM_A, sizeof(ta_unknown));
    ta_unknown[5].species_id = 9999u;
    rc = sim_reset(ta_unknown, API_TEAM_B, API_LEADS, 1u, &st);
    check(rc == SIM_ERR_ILLEGAL, "未知 species（9999）→ -5，實得 %d", rc);
    /* mask off：Chi-Yu 放行（驗證層不作用） */
    sim_shutdown();
    rc = sim_init(db_path, NULL);
    check(rc == SIM_OK && sim_ruleset_active() == 0, "mask off 重新 init");
    rc = sim_reset(ta_illegal, API_TEAM_B, API_LEADS, 1u, &st);
    check(rc == SIM_OK, "Chi-Yu + mask off → 放行（0），實得 %d", rc);
    /* 複驗 B2：未知 species 守衛之隔離測試——mask off 下 ruleset 層不再
     * 兜底（其 species>=SPECIES_MAX 攔截），唯 staticdb 存在性守衛把關；
     * 突變 b（移除守衛）於此必爆。 */
    rc = sim_reset(ta_unknown, API_TEAM_B, API_LEADS, 1u, &st);
    check(rc == SIM_ERR_ILLEGAL, "未知 species（9999）+ mask off → -5，實得 %d", rc);
    /* 還原正式組態（mask on）供後續段落 */
    sim_shutdown();
    rc = sim_init(db_path, ruleset_path);
    check(rc == SIM_OK, "正式組態 restore（db + ruleset）");

    /* ------------------------------------------------------------------ */
    section("3. sim_step/sim_replace 與引擎直呼等價");
    /* ------------------------------------------------------------------ */
    BattleState api_st;
    rc = sim_reset(API_TEAM_A, API_TEAM_B, API_LEADS, 0xABCDu, &api_st);
    check(rc == SIM_OK, "api 路徑 reset");
    uint32_t ref_words[4];
    sim_seed_words(0xABCDu, ref_words);
    BattleState ref_st;
    build_ref_state(&ref_st, ref_words);
    check(memcmp(&api_st, &ref_st, sizeof(api_st)) == 0,
          "reset 後兩路徑全狀態一致（api.reset vs 引擎直呼構建）");

    PCG32_Rng pr;
    pcg32_seed(&pr, 0x5EEDu, 1u);
    int turns_run = 0;
    int rc_mismatch = 0;
    int memcmp_fail = 0;
    while (!api_st.game_over && turns_run < 60) {
        JointChoice ch;
        pattern_choice(&api_st, &pr, &ch);
        JointChoice ch_ref = ch;
        const int rc_api = sim_step(&api_st, &ch, NULL);
        const int rc_ref = turn_step(&ref_st, &ch_ref, sim_db(), NULL);
        if (rc_api != rc_ref) rc_mismatch++;
        drive_replace_first(&api_st, 1);
        drive_replace_first(&ref_st, 0);
        if (memcmp(&api_st, &ref_st, sizeof(api_st)) != 0) memcmp_fail++;
        turns_run++;
    }
    check(rc_mismatch == 0, "60 回合內回傳碼全一致（mismatch=%d）", rc_mismatch);
    check(memcmp_fail == 0, "逐回合全狀態 memcmp（fail=%d，共 %d 回合）",
          memcmp_fail, turns_run);
    check(api_st.game_over == ref_st.game_over && api_st.winner == ref_st.winner,
          "終局判定一致（game_over=%d winner=%d）", api_st.game_over,
          api_st.winner);

    /* -3 直通：pp=0 之招硬送（狀態完全不動） */
    rc = sim_reset(API_TEAM_A, API_TEAM_B, API_LEADS, 7u, &api_st);
    check(rc == SIM_OK, "-3 案例前置 reset");
    api_st.mons[0][0].pp[0] = 0u;
    JointChoice ch;
    memset(&ch, 0, sizeof(ch));
    for (int s = 0; s < SIDE_COUNT; s++)
        for (int k = 0; k < 2; k++) ch.act[s][k].target_side = 0xFFu;
    ch.act[0][0].kind = (uint8_t)JOINT_MOVE;
    ch.act[0][0].move_slot = 0u;
    BattleState snap = api_st;
    check(sim_step(&api_st, &ch, NULL) == -3, "pp=0 硬送 → -3");
    check(memcmp(&api_st, &snap, sizeof(api_st)) == 0, "-3 契約：狀態完全不動");
    /* -3 直通：fakeout + active_move_actions!=0 */
    rc = sim_reset(API_TEAM_A, API_TEAM_B, API_LEADS, 7u, &api_st);
    check(rc == SIM_OK, "fakeout 案例前置 reset");
    api_st.mons[0][0].cfg.moves[0] = MOVE_FAKEOUT;
    api_st.mons[0][0].vol.active_move_actions = 1u;
    snap = api_st;
    check(sim_step(&api_st, &ch, NULL) == -3, "fakeout 禁用硬送 → -3");
    check(memcmp(&api_st, &snap, sizeof(api_st)) == 0,
          "-3 契約（fakeout）：狀態完全不動");
    /* -2 直通：game_over 後 step */
    api_st.game_over = 1u;
    check(sim_step(&api_st, &ch, NULL) == -2, "game_over → -2");
    /* 複驗 N1：move_slot 越界 → 清洗為 JOINT_NONE（界檢先於 -3 索引讀取；
     * 修前為 OOB 讀 UB）。回合正常推進。 */
    rc = sim_reset(API_TEAM_A, API_TEAM_B, API_LEADS, 7u, &api_st);
    check(rc == SIM_OK, "move_slot 越界前置 reset");
    memset(&ch, 0, sizeof(ch));
    for (int s = 0; s < SIDE_COUNT; s++)
        for (int k = 0; k < 2; k++) ch.act[s][k].target_side = 0xFFu;
    ch.act[0][0].kind = (uint8_t)JOINT_MOVE;
    ch.act[0][0].move_slot = 200u;
    snap = api_st;
    check(sim_step(&api_st, &ch, NULL) == 0,
          "move_slot=200 → 清洗後正常回合（0）");
    check(memcmp(&api_st, &snap, sizeof(api_st)) != 0, "回合已推進（狀態變動）");

    /* ------------------------------------------------------------------ */
    section("4. sim_rollout_batch：OpenMP 確定性與統計");
    /* ------------------------------------------------------------------ */
    enum { N_DET = 256 };
    static RolloutResult r1[N_DET];
    static RolloutResult r4[N_DET];
    static RolloutResult r1b[N_DET];

#ifdef _OPENMP
    omp_set_num_threads(1);
#endif
    rc = sim_rollout_batch(API_TEAM_A, API_TEAM_B, API_LEADS, 0xC0FFEE42u,
                           N_DET, 300, r1);
    check(rc == SIM_OK, "rollout 1T == 0，實得 %d", rc);
#ifdef _OPENMP
    omp_set_num_threads(4);
#endif
    memset(r4, 0xAA, sizeof(r4));   /* 複驗 B1 回歸鎖：padding 清零契約 */
    rc = sim_rollout_batch(API_TEAM_A, API_TEAM_B, API_LEADS, 0xC0FFEE42u,
                           N_DET, 300, r4);
    check(rc == SIM_OK, "rollout 4T == 0，實得 %d", rc);
    check(memcmp(r1, r4, sizeof(r1)) == 0,
          "1T vs 4T 結果逐 byte 一致（0xAA 預填後 padding 契約成立）");
#ifdef _OPENMP
    omp_set_num_threads(1);
#endif
    memset(r1b, 0xAA, sizeof(r1b));
    rc = sim_rollout_batch(API_TEAM_A, API_TEAM_B, API_LEADS, 0xC0FFEE42u,
                           N_DET, 300, r1b);
    check(rc == SIM_OK, "rollout 1T 重跑 == 0");
    check(memcmp(r1, r1b, sizeof(r1)) == 0, "同 seed 重跑逐 byte 一致");
    rc = sim_rollout_batch(API_TEAM_A, API_TEAM_B, API_LEADS, 0xC0FFEE42u + 1u,
                           N_DET, 300, r4);
    int n_diff = 0;
    for (int i = 0; i < N_DET; i++) {
        if (r1[i].checksum != r4[i].checksum) n_diff++;
    }
    check(rc == SIM_OK && n_diff > 0, "異 seed → 指紋相異（差 %d/%d 場）", n_diff,
          N_DET);

    int wins[2] = {0, 0};
    int draws = 0;
    long turns_sum = 0;
    unsigned retries_total = 0;
    int ended = 0;
    int turns_bad = 0;
    for (int i = 0; i < N_DET; i++) {
        const int8_t wnr = r1[i].winner;
        if (wnr == 0) { wins[0]++; ended++; }
        else if (wnr == 1) { wins[1]++; ended++; }
        else draws++;
        turns_sum += r1[i].turns;
        retries_total += r1[i].choice_retries;
        if (r1[i].turns < 1 || r1[i].turns > 300) turns_bad++;
    }
    check(retries_total == 0,
          "合法過濾器完備：全批 choice_retries==0（實得 %u）", retries_total);
    check(turns_bad == 0, "回合數界內 1..300（bad=%d）", turns_bad);
    check(ended >= N_DET / 2, "自然終局率 ≥ 50%%（實得 %d/%d）", ended, N_DET);
    check(wins[0] > 0 && wins[1] > 0, "雙方皆有勝場（A=%d B=%d draw=%d）",
          wins[0], wins[1], draws);
    printf("  [STAT] 平均回合 %.1f、A 勝 %d、B 勝 %d、上限平手 %d\n",
           (double)turns_sum / (double)N_DET, wins[0], wins[1], draws);

    rc = sim_rollout_batch(API_TEAM_A, API_TEAM_B, API_LEADS, 1u, 0, 300, r4);
    check(rc == SIM_ERR_ARGS, "n_games=0 → -6，實得 %d", rc);
    rc = sim_rollout_batch(API_TEAM_A, API_TEAM_B, bad_dup, 1u, 8, 300, r4);
    check(rc == SIM_ERR_LEAD_DUP, "rollout leads 重複 → -4，實得 %d", rc);
    rc = sim_rollout_batch(ta_illegal, API_TEAM_B, API_LEADS, 1u, 8, 300, r4);
    check(rc == SIM_ERR_ILLEGAL, "rollout 非法種 → -5，實得 %d", rc);

    /* ------------------------------------------------------------------ */
    section("5. sim_legal_actions：遮罩語意與 -3 等價");
    /* ------------------------------------------------------------------ */
    rc = sim_reset(API_TEAM_A, API_TEAM_B, API_LEADS, 42u, &st);
    check(rc == SIM_OK, "遮罩前置 reset");
    SideActionMask ma;
    rc = sim_legal_actions(&st, 0, &ma);
    check(rc == SIM_OK, "sim_legal_actions == 0，實得 %d", rc);
    check(ma.move_mask[0] == 0x0Fu && ma.move_mask[1] == 0x0Fu,
          "開局雙 slot 全 4 招合法（%02x %02x）", (unsigned)ma.move_mask[0],
          (unsigned)ma.move_mask[1]);
    check(ma.switch_mask[0] == 0x3Cu && ma.switch_mask[1] == 0x3Cu,
          "開局換入＝備援 4 隻 bit2..5（%02x）",
          (unsigned)ma.switch_mask[0]);
    check(ma.mega_mask == 0x00u, "無 Mega 石 → mega_mask 0");
    check(ma.tera_mask == 0x03u, "未太晶 → 雙 slot 可宣告（%02x）",
          (unsigned)ma.tera_mask);

    /* 手術態：pp 耗盡 / fakeout 禁用 / 板凳擊倒 / side 已太晶 / 帶 Mega 石 */
    st.mons[0][0].pp[0] = 0u;                    /* Garchomp 招 0 pp 盡 */
    st.mons[0][0].cfg.moves[1] = MOVE_FAKEOUT;   /* 招 1 換成 fakeout */
    st.mons[0][0].vol.active_move_actions = 1u;  /* 同回合已行動 → 禁用 */
    st.mons[0][2].hp = 0u;                       /* 板凳 Gyarados 標死 */
    st.sides[0].team_mechanic_flags |= 1u;       /* 本側已太晶 */
    st.mons[0][0].current_item_id = 301u;        /* Garchompite */
    /* 複驗 B1：slot1 帶同石（不匹配之 Mega 石）——species 對應守衛之
     * 隔離案例：外柵（item!=0）已通、唯內柵（mega_species==cfg.species）
     * 把關；移除該守衛則 mega_mask 誤亮 bit1（0x01→0x03）。 */
    st.mons[0][1].current_item_id = 301u;
    rc = sim_legal_actions(&st, 0, &ma);
    check(rc == SIM_OK, "手術態遮罩 == 0");
    check(ma.move_mask[0] == 0x0Cu,
          "pp 盡清 bit0＋fakeout 禁用清 bit1 → 0x0C（實得 %02x）",
          (unsigned)ma.move_mask[0]);
    check(ma.switch_mask[0] == 0x38u,
          "死者板凳清 bit2 → 0x38（實得 %02x）",
          (unsigned)ma.switch_mask[0]);
    check(ma.tera_mask == 0x00u, "本側已太晶 → tera_mask 0（實得 %02x）",
          (unsigned)ma.tera_mask);
    check(ma.mega_mask == 0x01u,
          "Garchompite×Garchomp 僅 slot0 亮；Dragonite 持同石不得 Mega"
          "（實得 %02x）",
          (unsigned)ma.mega_mask);

    /* 遮罩 ⇔ -3 逐一等價：單招硬送（其餘 pass）於狀態副本——
     * mask bit set → rc==0；bit clear → rc==-3（M4-b 契約之窮舉證）。
     * 等價範圍＝存活 active slot（手術態雙 slot 皆活）；死者 slot 見
     * 下方 N1 語意鎖（遮罩從嚴全 0、引擎早退回 0 非 -3）。 */
    int prop_fail = 0;
    for (int slot = 0; slot < 2; slot++) {
        for (int ms = 0; ms < MOVE_SLOTS; ms++) {
            JointChoice probe_ch;
            memset(&probe_ch, 0, sizeof(probe_ch));
            for (int s2 = 0; s2 < SIDE_COUNT; s2++)
                for (int k2 = 0; k2 < 2; k2++)
                    probe_ch.act[s2][k2].target_side = 0xFFu;
            probe_ch.act[0][slot].kind = (uint8_t)JOINT_MOVE;
            probe_ch.act[0][slot].move_slot = (uint8_t)ms;
            BattleState probe_st = st;
            const int rc_p = sim_step(&probe_st, &probe_ch, NULL);
            const int bit_set =
                (ma.move_mask[slot] & (uint8_t)(1u << ms)) != 0;
            if (bit_set && rc_p == -3) prop_fail++;
            if (!bit_set && rc_p != -3) prop_fail++;
        }
    }
    check(prop_fail == 0, "8 招位遮罩⇔-3 逐一等價（fail=%d）", prop_fail);

    /* N1 語意鎖（複驗員獨立探針實錄）：未替換之死者 active slot——
     * 遮罩從嚴全 bit 0；引擎對其硬送回 0（TA_MOVE fainted 早退，
     * turn.c 約 2244）而非 -3。即遮罩⇔-3 等價以「存活 slot」為界。 */
    {
        BattleState dead_st = st;
        dead_st.mons[0][1].hp = 0u;   /* slot1 死者（driver 不應產生之瞬態） */
        SideActionMask dma;
        rc = sim_legal_actions(&dead_st, 0, &dma);
        check(rc == SIM_OK && dma.move_mask[1] == 0x00u &&
                  dma.switch_mask[1] == 0x00u &&
                  (dma.tera_mask & 0x02u) == 0u && (dma.mega_mask & 0x02u) == 0u,
              "死者 slot 遮罩全 bit 0（move=%02x）",
              (unsigned)dma.move_mask[1]);
        JointChoice dead_ch;
        memset(&dead_ch, 0, sizeof(dead_ch));
        for (int s2 = 0; s2 < SIDE_COUNT; s2++)
            for (int k2 = 0; k2 < 2; k2++)
                dead_ch.act[s2][k2].target_side = 0xFFu;
        dead_ch.act[0][1].kind = (uint8_t)JOINT_MOVE;
        dead_ch.act[0][1].move_slot = 0u;   /* Dragonite Waterfall（pp>0）*/
        check(sim_step(&dead_st, &dead_ch, NULL) == 0,
              "死者 slot 硬送 → 引擎 0（早退非 -3；遮罩從嚴不影響引擎）");
    }

    /* 遮罩重構不變性：random_choice 改為消費遮罩（M4-b），候選枚舉序
     * 不變 → 同 seed 同對局。256 場聚合指紋釘死；日後意圖變更策略時
     * 重釘並記 WORKLOG（同案例檔 sha 基準慣例）。
     * M3e batch 2 二次重釘：0xF3774C52 → 0x6B9D425E（secondary.self boosts
     * 接上：Glimmora Ancient Power 自升五項能力改變後續 HP/PRNG 流）；
     * 一次重釘：0xE1830608 → 0xF3774C52——rollout 中 Garchomp
     * （Rough Skin）接觸招式反傷、Weakness Policy/抗性果/特性觸發等新效果層
     * 改變 PRNG 與 HP 流；策略未變。
     * 舊 M3e 重釘：0x719B49F0 → 0xE1830608——rollout 中 Gyarados 換入/
     * 擊倒替補 Intimidate 觸發（API_TEAM_A 板凳）＋ switch-in 事件層與
     * 擊倒替補 instaswitch/runSwitch 流程修正；策略未變（同 seed 同
     * choice 序列，僅引擎新機制改變狀態）。
     * M3f 重釘：0x6B9D425E → 0x6A1B5E42——BattleState 尾端新增 Transform
     * 狀態欄（MonState 112→128B、BattleState 1440→1632B）；rollout 行為
     * 與 choice 序列不變，僅終局 FNV-1a32 涵蓋新佈局。 */
    uint32_t agg256 = 0x811C9DC5u;
    {
        const uint8_t* p = (const uint8_t*)r1;
        for (size_t i = 0; i < sizeof(r1); i++) {
            agg256 ^= (uint32_t)p[i];
            agg256 *= 0x01000193u;
        }
    }
    printf("  [FINGERPRINT] rollout 256 場聚合指紋 = %08x\n", agg256);
    check(agg256 == 0x6A1B5E42u,
          "rollout 256 場聚合指紋釘死（M3f 重釘；實得 %08x）", agg256);

    rc = sim_legal_actions(&st, 2, &ma);
    check(rc == SIM_ERR_ARGS, "side 界外 → -6，實得 %d", rc);
    rc = sim_legal_actions(NULL, 0, &ma);
    check(rc == SIM_ERR_ARGS, "state NULL → -6，實得 %d", rc);

    /* ------------------------------------------------------------------ */
    section("6. Transform / Imposter（M3f；vendor pokemon.js:890-977）");
    /* ------------------------------------------------------------------ */
    {
        /* 自訂隊伍：Ditto（Imposter + Choice Scarf）/ Snorlax / Aerodactyl vs
         * Garchomp / Dragonite。Imposter.onSwitchIn（abilities.js:2104-2110）
         * 目標 = foe.active[foe.active.length - 1 - position]（雙打交叉槽）。
         * 對照 dist：transformInto 複製/失敗條件 pokemon.js:890-977；Transform
         * onHit data/moves.js:19862-19878；setAbility(...,true,true)
         * pokemon.js:1427-1461；clearVolatile baseMoveSlots/baseSpecies
         * data/mods/champions/scripts.js:260-307（與 sim/pokemon.js:1082-1128）。 */
        MonConfig ta_d[TEAM_SIZE];
        MonConfig tb_d[TEAM_SIZE];
        memset(ta_d, 0, sizeof(ta_d));
        memset(tb_d, 0, sizeof(tb_d));
        ta_d[0] = (MonConfig)API_MON(132u, 150u, 144u, 182u, 0u, 0u); /* Ditto/Imposter */
        ta_d[0].item_id = 183u;                                     /* Choice Scarf */
        ta_d[1] = API_TEAM_A[3];                                    /* Snorlax */
        ta_d[2] = API_TEAM_A[5];                                    /* Aerodactyl */
        tb_d[0] = API_TEAM_A[0];                                    /* Garchomp */
        tb_d[1] = API_TEAM_A[1];                                    /* Dragonite */
        const int leads_d[4] = {0, 1, 0, 1};

        BattleState td;
        rc = sim_reset(ta_d, tb_d, leads_d, 0xD1770u, &td);
        check(rc == SIM_OK, "Ditto(Imposter) reset == 0，實得 %d", rc);
        MonState* ditto = &td.mons[0][0];
        const MonState* dnit = &td.mons[1][1];
        /* (b) Imposter 進場自動變身：slot0 → 敵 slot1 Dragonite */
        check(ditto->transformed == 1u &&
                  ditto->current_species_id == 149u &&
                  ditto->current_forme_id == 0u,
              "Imposter：進場即 transformed=1 → 敵對位槽 Dragonite(149)");
        check(ditto->current_types[0] == TYPE_DRAGON &&
                  ditto->current_types[1] == TYPE_FLYING &&
                  ditto->current_ability_id == 39u,
              "Imposter：複製屬性 Dragon/Flying 與特性 Inner Focus(39)");
        int stats_ok = (ditto->stats[STAT_HP] == ditto->max_hp);
        for (int st = STAT_ATK; st <= STAT_SPE; st++) {
            if (ditto->stats[st] != dnit->stats[st]) stats_ok = 0;
        }
        check(stats_ok, "(c) 複製 Atk..Spe 能力值；HP（stats[HP]/max_hp）不變");
        check(ditto->max_hp == 139u && ditto->hp == 139u,
              "HP 不變：Ditto max_hp/hp 維持 139（不吃 Dragonite maxHP）");
        int mv_ok = 1;
        for (int i = 0; i < MOVE_SLOTS; i++) {
            if (mon_move_id(ditto, i) != tb_d[1].moves[i] ||
                ditto->pp[i] != 5u || ditto->maxpp[i] != 5u) {
                mv_ok = 0;
            }
        }
        check(mv_ok, "複製 4 招（Dragonite moves）＋ pp=maxpp=min(5,move.pp)=5");
        check(ditto->cfg.species_id == 132u && ditto->cfg.moves[0] == 144u &&
                  ditto->cfg.moves[1] == 182u,
              "MonConfig.cfg 原 cfg 未被覆寫（species 132 / moves 144,182）");
        check(ditto->current_item_id == 183u &&
                  ditto->pre_species_id == 132u &&
                  ditto->pre_ability_id == 150u,
              "道具 Choice Scarf(183) 保留；pre_species/pre_ability 存原值");
        /* (f) legal_actions 與 turn_step 取變身招式（cfg 只有 2 招，應亮 0x0F） */
        SideActionMask dm;
        rc = sim_legal_actions(&td, 0, &dm);
        check(rc == SIM_OK && dm.move_mask[0] == 0x0Fu,
              "legal_actions：變身後 4 招全可選（move_mask[0]=%02x，實得 %02x）",
              0x0Fu, (unsigned)dm.move_mask[0]);
        {
            BattleState td2 = td;
            JointChoice cj;
            memset(&cj, 0, sizeof(cj));
            for (int s2 = 0; s2 < SIDE_COUNT; s2++)
                for (int k2 = 0; k2 < 2; k2++)
                    cj.act[s2][k2].target_side = 0xFFu;
            cj.act[0][0].kind = (uint8_t)JOINT_MOVE;
            cj.act[0][0].move_slot = 0u;   /* 變身招槽 0 = Waterfall(127) */
            cj.act[0][0].target_side = 1u;
            cj.act[0][0].target_slot = 0u;
            cj.act[0][1].kind = (uint8_t)JOINT_NONE;
            cj.act[1][0].kind = (uint8_t)JOINT_NONE;
            cj.act[1][1].kind = (uint8_t)JOINT_NONE;
            rc = sim_step(&td2, &cj, NULL);
            check(rc == 0 && mon_move_id(&td2.mons[0][0], 0) == 127u &&
                      td2.mons[0][0].pp[0] == 4u,
                  "turn_step 接受變身招式槽 0（Waterfall）：rc=%d pp=%u", rc,
                  (unsigned)td2.mons[0][0].pp[0]);
        }

        /* 敵 slot1 Ditto → 交叉槽敵 slot0 Garchomp */
        MonConfig ta_d1[TEAM_SIZE];
        memcpy(ta_d1, ta_d, sizeof(ta_d1));
        ta_d1[1] = ta_d[0];                       /* Ditto 放 slot1 */
        ta_d1[0] = API_TEAM_A[3];                 /* Snorlax slot0 */
        BattleState td_b;
        rc = sim_reset(ta_d1, tb_d, leads_d, 0xD1771u, &td_b);
        check(rc == SIM_OK && td_b.mons[0][1].transformed == 1u &&
                  td_b.mons[0][1].current_species_id == 445u,
              "Imposter slot1 → 交叉槽敵 slot0 Garchomp(445)（rc=%d sp=%u）",
              rc, (unsigned)td_b.mons[0][1].current_species_id);

        /* (a)/(c) Transform 招式：Ditto 改 Limber(7)（不自動變身），對 Garchomp */
        MonConfig ta_mv[TEAM_SIZE];
        memcpy(ta_mv, ta_d, sizeof(ta_mv));
        ta_mv[0].ability_id = 7u;                 /* Limber：禁用 Imposter */
        ta_mv[0].item_id = 0u;
        BattleState tm;
        rc = sim_reset(ta_mv, tb_d, leads_d, 0xD1772u, &tm);
        check(rc == SIM_OK && tm.mons[0][0].transformed == 0u &&
                  tm.mons[0][0].current_species_id == 132u,
              "Limber Ditto reset：未變身（species 132）");
        MonState* md = &tm.mons[0][0];
        MonState* tg = &tm.mons[1][0];            /* Garchomp */
        md->hp = 50u;
        md->boosts[0] = -3;                       /* 應被目標 boosts 覆蓋 */
        tg->boosts[0] = 2;
        tg->boosts[4] = -1;
        tg->boosts[5] = 3;
        tg->volatile_flags |= VOL_FOCUS_ENERGY;
        const uint16_t pre_stats[STAT_COUNT] = {
            md->stats[0], md->stats[1], md->stats[2],
            md->stats[3], md->stats[4], md->stats[5]
        };
        const uint8_t pre_pp[MOVE_SLOTS] = {
            md->pp[0], md->pp[1], md->pp[2], md->pp[3]
        };
        const uint8_t pre_maxpp[MOVE_SLOTS] = {
            md->maxpp[0], md->maxpp[1], md->maxpp[2], md->maxpp[3]
        };
        const uint8_t pre_ability = md->current_ability_id;
        {
            JointChoice cj;
            memset(&cj, 0, sizeof(cj));
            for (int s2 = 0; s2 < SIDE_COUNT; s2++)
                for (int k2 = 0; k2 < 2; k2++)
                    cj.act[s2][k2].target_side = 0xFFu;
            cj.act[0][0].kind = (uint8_t)JOINT_MOVE;
            cj.act[0][0].move_slot = 0u;          /* Transform */
            cj.act[0][0].target_side = 1u;
            cj.act[0][0].target_slot = 0u;
            rc = sim_step(&tm, &cj, NULL);
        }
        check(rc == 0 && md->transformed == 1u &&
                  md->current_species_id == 445u &&
                  md->current_forme_id == 0u,
              "(a) Transform 招式成功：species 445 Garchomp，rc=%d", rc);
        check(md->current_types[0] == TYPE_DRAGON &&
                  md->current_types[1] == TYPE_GROUND &&
                  md->current_ability_id == 24u,
              "(c) Transform 複製屬性 Dragon/Ground 與特性 Rough Skin(24)");
        int tst_ok = (md->max_hp == pre_stats[STAT_HP] && md->hp == 50u &&
                      md->stats[STAT_HP] == pre_stats[STAT_HP]);
        for (int st = STAT_ATK; st <= STAT_SPE; st++) {
            if (md->stats[st] != tg->stats[st]) tst_ok = 0;
        }
        check(tst_ok, "Transform 複製 Atk..Spe；HP 50/max_hp 不變");
        int bst_ok = 1;
        for (int b = 0; b < BOOST_STAT_COUNT; b++) {
            if (md->boosts[b] != tg->boosts[b]) bst_ok = 0;
        }
        check(bst_ok && (md->volatile_flags & VOL_FOCUS_ENERGY) != 0u,
              "Transform 複製 boosts[7]（含 acc+3）與 Focus Energy volatile");
        int tmv_ok = 1;
        for (int i = 0; i < MOVE_SLOTS; i++) {
            if (mon_move_id(md, i) != tb_d[0].moves[i] ||
                md->pp[i] != 5u || md->maxpp[i] != 5u) {
                tmv_ok = 0;
            }
        }
        check(tmv_ok, "Transform 複製招式序列與 pp=maxpp=5");
        check(md->vol.last_move_id == MOVE_TRANSFORM &&
                  md->cfg.species_id == 132u &&
                  md->cfg.moves[0] == 144u &&
                  md->pre_species_id == 132u &&
                  md->pre_ability_id == pre_ability,
              "lastMove=Transform；cfg 保留；pre_* 還原資訊已存");

        /* (d) 換下場清除變身：slot0 switch → team2 Aerodactyl */
        {
            JointChoice cj;
            memset(&cj, 0, sizeof(cj));
            for (int s2 = 0; s2 < SIDE_COUNT; s2++)
                for (int k2 = 0; k2 < 2; k2++)
                    cj.act[s2][k2].target_side = 0xFFu;
            cj.act[0][0].kind = (uint8_t)JOINT_SWITCH;
            cj.act[0][0].switch_team_idx = 2u;
            rc = sim_step(&tm, &cj, NULL);
        }
        int rest_ok = (rc == 0 && md->transformed == 0u &&
                       md->current_species_id == 132u &&
                       md->current_forme_id == 0u &&
                       md->current_types[0] == TYPE_NORMAL &&
                       md->current_types[1] == TYPE_NONE &&
                       md->current_ability_id == pre_ability &&
                       md->cfg.moves[0] == 144u);
        for (int i = 0; i < MOVE_SLOTS; i++) {
            /* Transform 已扣 1 PP 才進 onHit；baseMoveSlots 還原為扣後值 */
            const uint8_t want_pp = (i == 0) ? (uint8_t)(pre_pp[0] - 1u)
                                             : pre_pp[i];
            if (mon_move_id(md, i) != md->cfg.moves[i] ||
                md->pp[i] != want_pp || md->maxpp[i] != pre_maxpp[i] ||
                md->trans_moves[i] != 0u) {
                rest_ok = 0;
            }
        }
        for (int st = 0; st < STAT_COUNT; st++) {
            if (md->stats[st] != pre_stats[st]) rest_ok = 0;
        }
        for (int b = 0; b < BOOST_STAT_COUNT; b++) {
            if (md->boosts[b] != 0) rest_ok = 0;
        }
        check(rest_ok, "換下場 clearVolatile：species/types/ability/stats/moves/pp/boosts 還原");

        /* 複製 Intimidate 之 Start 事件（pokemon.js:957；abilities.js:2104） */
        MonConfig ta_i[TEAM_SIZE];
        memcpy(ta_i, ta_mv, sizeof(ta_i));
        MonConfig tb_i[TEAM_SIZE];
        memcpy(tb_i, tb_d, sizeof(tb_i));
        tb_i[0].ability_id = 22u;                 /* Garchomp / Intimidate */
        BattleState ti;
        rc = sim_reset(ta_i, tb_i, leads_d, 0xD1773u, &ti);
        check(rc == SIM_OK, "Intimidate 複製測試 reset == 0");
        ti.mons[0][0].boosts[0] = 0;
        ti.mons[0][1].boosts[0] = 0;
        ti.mons[1][0].boosts[0] = 0;
        ti.mons[1][1].boosts[0] = 0;
        ti.mons[1][0].boosts[0] = 2;              /* 被複製之 boosts */
        {
            JointChoice cj;
            memset(&cj, 0, sizeof(cj));
            for (int s2 = 0; s2 < SIDE_COUNT; s2++)
                for (int k2 = 0; k2 < 2; k2++)
                    cj.act[s2][k2].target_side = 0xFFu;
            cj.act[0][0].kind = (uint8_t)JOINT_MOVE;
            cj.act[0][0].move_slot = 0u;
            cj.act[0][0].target_side = 1u;
            cj.act[0][0].target_slot = 0u;
            rc = sim_step(&ti, &cj, NULL);
        }
        check(rc == 0 && ti.mons[0][0].current_ability_id == 22u &&
                  ti.mons[0][0].boosts[0] == 2 &&
                  ti.mons[1][0].boosts[0] == 1 &&
                  ti.mons[1][1].boosts[0] == 0,
              "Transform 複製 Intimidate → Start 降 Garchomp atk（Dragonite Inner Focus 免疫）"
              "（rc=%d own=%d tgt=%d dn=%d）",
              rc, (int)ti.mons[0][0].boosts[0],
              (int)ti.mons[1][0].boosts[0], (int)ti.mons[1][1].boosts[0]);

        /* Transform 失敗條件：目標替身（pokemon.js:892 gen>=5）→ -fail 但 PP 已扣 */
        BattleState tf;
        rc = sim_reset(ta_mv, tb_d, leads_d, 0xD1774u, &tf);
        check(rc == SIM_OK, "Transform 失敗測試 reset == 0");
        tf.mons[1][0].volatile_flags |= VOL_SUBSTITUTE;
        tf.mons[1][0].vol.substitute_hp = 10u;
        const uint8_t before_pp0 = tf.mons[0][0].pp[0];
        {
            JointChoice cj;
            memset(&cj, 0, sizeof(cj));
            for (int s2 = 0; s2 < SIDE_COUNT; s2++)
                for (int k2 = 0; k2 < 2; k2++)
                    cj.act[s2][k2].target_side = 0xFFu;
            cj.act[0][0].kind = (uint8_t)JOINT_MOVE;
            cj.act[0][0].move_slot = 0u;
            cj.act[0][0].target_side = 1u;
            cj.act[0][0].target_slot = 0u;
            rc = sim_step(&tf, &cj, NULL);
        }
        check(rc == 0 && tf.mons[0][0].transformed == 0u &&
                  tf.mons[0][0].current_species_id == 132u &&
                  tf.mons[0][0].pp[0] == (uint8_t)(before_pp0 - 1u) &&
                  tf.mons[0][0].vol.last_move_id == MOVE_TRANSFORM,
              "Transform 對替身目標失敗（PP 已扣、不變身、lastMove=Transform）");

        /* Transform 失敗條件：目標已 transformed（pokemon.js:892） */
        rc = sim_reset(ta_mv, tb_d, leads_d, 0xD1775u, &tf);
        check(rc == SIM_OK, "Transform 目標已變身測試 reset == 0");
        tf.mons[1][0].transformed = 1u;
        {
            JointChoice cj;
            memset(&cj, 0, sizeof(cj));
            for (int s2 = 0; s2 < SIDE_COUNT; s2++)
                for (int k2 = 0; k2 < 2; k2++)
                    cj.act[s2][k2].target_side = 0xFFu;
            cj.act[0][0].kind = (uint8_t)JOINT_MOVE;
            cj.act[0][0].move_slot = 0u;
            cj.act[0][0].target_side = 1u;
            cj.act[0][0].target_slot = 0u;
            rc = sim_step(&tf, &cj, NULL);
        }
        check(rc == 0 && tf.mons[0][0].transformed == 0u &&
                  tf.mons[0][0].current_species_id == 132u,
              "Transform 對已 transformed 目標失敗（不變身）");
    }

    /* ------------------------------------------------------------------ */
    section("7. Wide Guard / Quick Guard（M3g；vendor moves.ts condition）");
    /* ------------------------------------------------------------------ */
    {
        /* custom teams：
         * A: Garchomp（Wide Guard, Quick Guard, Protect, Earthquake）
         *    Snorlax（Wide Guard, Body Slam, Protect, Earthquake）
         * B: Archaludon（Surf, Feint, Crunch, Protect）
         *    Snorlax（Fake Out, Body Slam, Protect, Earthquake） */
        MonConfig ga_g[TEAM_SIZE];
        MonConfig gb_g[TEAM_SIZE];
        memset(ga_g, 0, sizeof(ga_g));
        memset(gb_g, 0, sizeof(gb_g));
        ga_g[0] = (MonConfig)API_MON(445u, 24u, 485u, 517u, 182u, 89u);
        ga_g[1] = (MonConfig)API_MON(143u, 47u, 485u, 34u, 182u, 89u);
        gb_g[0] = (MonConfig)API_MON(1018u, 5u, 57u, 380u, 258u, 182u);
        gb_g[1] = (MonConfig)API_MON(143u, 47u, 268u, 34u, 182u, 89u);
        const int leads_g[4] = {0, 1, 0, 1};

        /* (1) Wide Guard：Surf（allAdjacent spread）打 A 側應全擋、打到自己
         * 隊友仍有效；side_turn_flags 回合末清除；成功後 stall 計數 +1。 */
        BattleState gs;
        rc = sim_reset(ga_g, gb_g, leads_g, 0x6A6D1u, &gs);
        check(rc == SIM_OK, "Wide Guard reset == 0，實得 %d", rc);
        uint16_t a0_hp = gs.mons[0][0].hp;
        uint16_t a1_hp = gs.mons[0][1].hp;
        uint16_t b1_hp = gs.mons[1][1].hp;
        {
            JointChoice cj;
            memset(&cj, 0, sizeof(cj));
            for (int s2 = 0; s2 < SIDE_COUNT; s2++)
                for (int k2 = 0; k2 < 2; k2++)
                    cj.act[s2][k2].target_side = 0xFFu;
            cj.act[0][0].kind = (uint8_t)JOINT_MOVE;
            cj.act[0][0].move_slot = 0u;    /* Wide Guard */
            cj.act[1][0].kind = (uint8_t)JOINT_MOVE;
            cj.act[1][0].move_slot = 0u;    /* Surf (allAdjacent) */
            rc = sim_step(&gs, &cj, NULL);
        }
        check(rc == 0 && gs.mons[0][0].hp == a0_hp &&
                  gs.mons[0][1].hp == a1_hp,
              "Wide Guard 擋下 Surf 對 A 側雙目標（A hp %u/%u -> %u/%u）",
              (unsigned)a0_hp, (unsigned)a1_hp,
              (unsigned)gs.mons[0][0].hp, (unsigned)gs.mons[0][1].hp);
        check(gs.mons[1][1].hp < b1_hp,
              "Surf 仍對自己隊友 B1 造成傷害（hp %u -> %u）",
              (unsigned)b1_hp, (unsigned)gs.mons[1][1].hp);
        check(gs.sides[0].side_turn_flags == 0u &&
                  (gs.mons[0][0].vol.protect_streak & 0x07u) == 1u,
              "side_turn_flags 回合末清除=0、Wide Guard stall 計數=1"
              "（flags=%u streak=%u）",
              (unsigned)gs.sides[0].side_turn_flags,
              (unsigned)(gs.mons[0][0].vol.protect_streak & 0x07u));

        /* (2) Quick Guard：Fake Out（priority +3）被 A 側 Quick Guard 擋下 */
        rc = sim_reset(ga_g, gb_g, leads_g, 0x6A6D2u, &gs);
        check(rc == SIM_OK, "Quick Guard reset == 0，實得 %d", rc);
        uint16_t qt_a1_hp = gs.mons[0][1].hp;
        {
            JointChoice cj;
            memset(&cj, 0, sizeof(cj));
            for (int s2 = 0; s2 < SIDE_COUNT; s2++)
                for (int k2 = 0; k2 < 2; k2++)
                    cj.act[s2][k2].target_side = 0xFFu;
            cj.act[0][0].kind = (uint8_t)JOINT_MOVE;
            cj.act[0][0].move_slot = 1u;    /* Quick Guard */
            cj.act[1][1].kind = (uint8_t)JOINT_MOVE;
            cj.act[1][1].move_slot = 0u;    /* Fake Out */
            cj.act[1][1].target_side = 0u;
            cj.act[1][1].target_slot = 1u;
            rc = sim_step(&gs, &cj, NULL);
        }
        check(rc == 0 && gs.mons[0][1].hp == qt_a1_hp,
              "Quick Guard 擋下 Fake Out（A1 hp %u -> %u）",
              (unsigned)qt_a1_hp, (unsigned)gs.mons[0][1].hp);

        /* (3) Wide Guard 不擋單體招（Tackle 仍應造成傷害） */
        rc = sim_reset(ga_g, gb_g, leads_g, 0x6A6D3u, &gs);
        check(rc == SIM_OK, "Wide Guard single-target reset == 0，實得 %d",
              rc);
        uint16_t st_a0_hp = gs.mons[0][0].hp;
        {
            JointChoice cj;
            memset(&cj, 0, sizeof(cj));
            for (int s2 = 0; s2 < SIDE_COUNT; s2++)
                for (int k2 = 0; k2 < 2; k2++)
                    cj.act[s2][k2].target_side = 0xFFu;
            cj.act[0][0].kind = (uint8_t)JOINT_MOVE;
            cj.act[0][0].move_slot = 0u;    /* Wide Guard */
            cj.act[1][1].kind = (uint8_t)JOINT_MOVE;
            cj.act[1][1].move_slot = 1u;    /* Body Slam */
            cj.act[1][1].target_side = 0u;
            cj.act[1][1].target_slot = 0u;
            rc = sim_step(&gs, &cj, NULL);
        }
        check(rc == 0 && gs.mons[0][0].hp < st_a0_hp,
              "Wide Guard 不擋單體 Body Slam（A0 hp %u -> %u）",
              (unsigned)st_a0_hp, (unsigned)gs.mons[0][0].hp);

        /* (4) Quick Guard 不擋 priority 0 單體招（Body Slam 應受傷） */
        rc = sim_reset(ga_g, gb_g, leads_g, 0x6A6D4u, &gs);
        check(rc == SIM_OK, "Quick Guard single-target reset == 0，實得 %d",
              rc);
        uint16_t qs_a0_hp = gs.mons[0][0].hp;
        {
            JointChoice cj;
            memset(&cj, 0, sizeof(cj));
            for (int s2 = 0; s2 < SIDE_COUNT; s2++)
                for (int k2 = 0; k2 < 2; k2++)
                    cj.act[s2][k2].target_side = 0xFFu;
            cj.act[0][0].kind = (uint8_t)JOINT_MOVE;
            cj.act[0][0].move_slot = 1u;    /* Quick Guard */
            cj.act[1][1].kind = (uint8_t)JOINT_MOVE;
            cj.act[1][1].move_slot = 1u;    /* Body Slam (priority 0) */
            cj.act[1][1].target_side = 0u;
            cj.act[1][1].target_slot = 0u;
            rc = sim_step(&gs, &cj, NULL);
        }
        check(rc == 0 && gs.mons[0][0].hp < qs_a0_hp,
              "Quick Guard 不擋 priority 0 的 Body Slam（A0 hp %u -> %u）",
              (unsigned)qs_a0_hp, (unsigned)gs.mons[0][0].hp);

        /* (5) 複驗 B1：同側兩隻同回合 Wide Guard → 兩隻都取得 stall
         * （第二發 addSideCondition=false 但 onHitSide 仍 addVolatile）；
         * 不可把第二發當失敗、也不可跳過第二隻 protect_streak。 */
        rc = sim_reset(ga_g, gb_g, leads_g, 0x6A6D5u, &gs);
        check(rc == SIM_OK, "duplicate Wide Guard reset == 0，實得 %d", rc);
        {
            JointChoice cj;
            memset(&cj, 0, sizeof(cj));
            for (int s2 = 0; s2 < SIDE_COUNT; s2++)
                for (int k2 = 0; k2 < 2; k2++)
                    cj.act[s2][k2].target_side = 0xFFu;
            cj.act[0][0].kind = (uint8_t)JOINT_MOVE;
            cj.act[0][0].move_slot = 0u;    /* Wide Guard */
            cj.act[0][1].kind = (uint8_t)JOINT_MOVE;
            cj.act[0][1].move_slot = 0u;    /* Wide Guard */
            /* 需要後面還有 action，否則第二發 guard 的 queue.willAct()=null
             * 會依 Showdown 規則直接失敗（不進 onHitSide）。 */
            cj.act[1][0].kind = (uint8_t)JOINT_MOVE;
            cj.act[1][0].move_slot = 2u;    /* Crunch（priority 0） */
            cj.act[1][0].target_side = 0u;
            cj.act[1][0].target_slot = 0u;
            rc = sim_step(&gs, &cj, NULL);
        }
        check(rc == 0 &&
                  (gs.mons[0][0].vol.protect_streak & 0x07u) == 1u &&
                  (gs.mons[0][1].vol.protect_streak & 0x07u) == 1u &&
                  gs.sides[0].side_turn_flags == 0u,
              "同側重複 Wide Guard：兩隻都計 stall=1、不失敗（streak %u/%u flags=%u）",
              (unsigned)(gs.mons[0][0].vol.protect_streak & 0x07u),
              (unsigned)(gs.mons[0][1].vol.protect_streak & 0x07u),
              (unsigned)gs.sides[0].side_turn_flags);

        /* (6)(7) N2：Unseen Fist(260) / Piercing Drill(311) 的 contact 招
         * （Crunch）透過 HitProtect handler 繞過 Protect。 */
        const uint16_t hit_prot_ab[2] = {260u, 311u};
        for (int abi = 0; abi < 2; abi++) {
            MonConfig gb_h[TEAM_SIZE];
            memcpy(gb_h, gb_g, sizeof(gb_h));
            gb_h[0].ability_id = hit_prot_ab[abi];
            /* (6a) 有 Protect：HitProtect bypass、傷害 ×0.25、stall 仍在 */
            rc = sim_reset(ga_g, gb_h, leads_g,
                           0x6A6D6u + (unsigned)abi, &gs);
            uint16_t hp0 = gs.mons[0][0].hp;
            {
                JointChoice cj;
                memset(&cj, 0, sizeof(cj));
                for (int s2 = 0; s2 < SIDE_COUNT; s2++)
                    for (int k2 = 0; k2 < 2; k2++)
                        cj.act[s2][k2].target_side = 0xFFu;
                cj.act[0][0].kind = (uint8_t)JOINT_MOVE;
                cj.act[0][0].move_slot = 2u;    /* Protect */
                cj.act[1][0].kind = (uint8_t)JOINT_MOVE;
                cj.act[1][0].move_slot = 2u;    /* Crunch (contact) */
                cj.act[1][0].target_side = 0u;
                cj.act[1][0].target_slot = 0u;
                rc = sim_step(&gs, &cj, NULL);
            }
            const int dmg_prot = (int)hp0 - (int)gs.mons[0][0].hp;
            const uint8_t streak_prot =
                (uint8_t)(gs.mons[0][0].vol.protect_streak & 0x07u);
            /* (6b) 無 Protect 對照（同 seed；A0 pass，無 PRNG 差異）→ 全額傷害 */
            rc = sim_reset(ga_g, gb_h, leads_g,
                           0x6A6D6u + (unsigned)abi, &gs);
            uint16_t hp1 = gs.mons[0][0].hp;
            {
                JointChoice cj;
                memset(&cj, 0, sizeof(cj));
                for (int s2 = 0; s2 < SIDE_COUNT; s2++)
                    for (int k2 = 0; k2 < 2; k2++)
                        cj.act[s2][k2].target_side = 0xFFu;
                cj.act[1][0].kind = (uint8_t)JOINT_MOVE;
                cj.act[1][0].move_slot = 2u;    /* Crunch (contact) */
                cj.act[1][0].target_side = 0u;
                cj.act[1][0].target_slot = 0u;
                rc = sim_step(&gs, &cj, NULL);
            }
            const int dmg_free = (int)hp1 - (int)gs.mons[0][0].hp;
            check(rc == 0 && dmg_prot > 0 && dmg_free > 0 &&
                      dmg_prot * 3 <= dmg_free &&
                      dmg_prot * 5 >= dmg_free && streak_prot == 1u,
                  "ability %u contact Crunch 繞過 Protect：×0.25 傷害"
                  "（prot=%d free=%d，ratio=%.2f，stall 仍在 streak=%u）",
                  (unsigned)hit_prot_ab[abi], dmg_prot, dmg_free,
                  (double)dmg_prot / (double)(dmg_free ? dmg_free : 1),
                  (unsigned)streak_prot);
        }

        /* (8) N2：Feint（breaksProtect）打穿 Protect、移除 volatile 並清
         * target stall。 */
        rc = sim_reset(ga_g, gb_g, leads_g, 0x6A6D8u, &gs);
        uint16_t ft_hp0 = gs.mons[0][0].hp;
        {
            JointChoice cj;
            memset(&cj, 0, sizeof(cj));
            for (int s2 = 0; s2 < SIDE_COUNT; s2++)
                for (int k2 = 0; k2 < 2; k2++)
                    cj.act[s2][k2].target_side = 0xFFu;
            cj.act[0][0].kind = (uint8_t)JOINT_MOVE;
            cj.act[0][0].move_slot = 2u;        /* Protect */
            cj.act[1][0].kind = (uint8_t)JOINT_MOVE;
            cj.act[1][0].move_slot = 1u;        /* Feint */
            cj.act[1][0].target_side = 0u;
            cj.act[1][0].target_slot = 0u;
            rc = sim_step(&gs, &cj, NULL);
        }
        const uint64_t prot_mask = VOL_PROTECT | VOL_SPIKY_SHIELD |
                                   VOL_BANEFUL_BUNKER | VOL_BURNING_BULWARK |
                                   VOL_SILK_TRAP | VOL_KINGSSHIELD;
        check(rc == 0 && gs.mons[0][0].hp < ft_hp0 &&
                  gs.mons[0][0].vol.protect_streak == 0u &&
                  (gs.mons[0][0].volatile_flags & prot_mask) == 0u,
              "Feint breaks Protect：A0 hp %u -> %u、Protect volatile/stall 清除"
              "（streak=%u flags=%x）",
              (unsigned)ft_hp0, (unsigned)gs.mons[0][0].hp,
              (unsigned)gs.mons[0][0].vol.protect_streak,
              (unsigned)(gs.mons[0][0].volatile_flags & prot_mask));

        /* (9) Liquid Voice：Hyper Voice（sound）視同 Water（vs Garchomp
         * Water 2x / Normal 1x + STAB）；非 sound 招不受影響。
         * (10) Last Respects：base power 50 + 50 * fainted allies。 */
        MonConfig ta_lv[TEAM_SIZE];
        MonConfig tb_lv[TEAM_SIZE];
        memset(ta_lv, 0, sizeof(ta_lv));
        memset(tb_lv, 0, sizeof(tb_lv));
        ta_lv[0] = (MonConfig)API_MON(730u, 204u, 320u, 852u, 57u, 182u);
        /* Primarina Liquid Voice: Hyper Voice, Last Respects, Surf, Protect */
        ta_lv[1] = API_TEAM_A[1];
        ta_lv[2] = API_TEAM_A[2];
        ta_lv[3] = API_TEAM_A[3];
        tb_lv[0] = (MonConfig)API_MON(6u, 66u, 182u, 89u, 258u, 157u);
        /* Charizard (Fire/Flying)：Water 2x vs Normal 1x + Primarina STAB */
        tb_lv[1] = API_TEAM_A[1];
        BattleState lvst;
        rc = sim_reset(ta_lv, tb_lv, leads_g, 0x6A6D9u, &lvst);
        DamagePreview pv_lv, pv_norm;
        int prc1 = (rc == SIM_OK)
            ? sim_damage_preview(&lvst, 0, 0, 0, 1, 0, &pv_lv) : rc;
        MonConfig ta_lv2[TEAM_SIZE];
        memcpy(ta_lv2, ta_lv, sizeof(ta_lv2));
        ta_lv2[0].ability_id = 67u;  /* Torrent：非 Liquid Voice 對照 */
        BattleState lvst2;
        int rc2 = sim_reset(ta_lv2, tb_lv, leads_g, 0x6A6D9u, &lvst2);
        int prc2 = (rc2 == SIM_OK)
            ? sim_damage_preview(&lvst2, 0, 0, 0, 1, 0, &pv_norm) : rc2;
        check(prc1 == SIM_OK && prc2 == SIM_OK &&
                  pv_lv.dmg_mean > pv_norm.dmg_mean * 2u,
              "Liquid Voice Hyper Voice → Water（mean %u vs Torrent Normal %u）",
              (unsigned)pv_lv.dmg_mean, (unsigned)pv_norm.dmg_mean);

        /* Last Respects：0 fainted vs 2 fainted allies */
        DamagePreview pv_lr0, pv_lr2;
        int lrrc1 = sim_damage_preview(&lvst, 0, 0, 1, 1, 0, &pv_lr0);
        lvst.mons[0][2].hp = 0u;
        lvst.mons[0][2].volatile_flags |= MON_PERM_FAINTED;
        lvst.mons[0][3].hp = 0u;
        lvst.mons[0][3].volatile_flags |= MON_PERM_FAINTED;
        int lrrc2 = sim_damage_preview(&lvst, 0, 0, 1, 1, 0, &pv_lr2);
        check(lrrc1 == SIM_OK && lrrc2 == SIM_OK &&
                  pv_lr2.dmg_mean > pv_lr0.dmg_mean * 2u,
              "Last Respects 2 fainted allies → BP 150（mean %u vs %u）",
              (unsigned)pv_lr2.dmg_mean, (unsigned)pv_lr0.dmg_mean);

        /* (11) Armor Tail：對手 Fake Out（priority +3）打 Farigiraf 側 →
         * cant（無傷害、無 flinch）；priority 0 Body Slam 仍正常命中。 */
        MonConfig ta_at[TEAM_SIZE];
        MonConfig tb_at[TEAM_SIZE];
        memset(ta_at, 0, sizeof(ta_at));
        memset(tb_at, 0, sizeof(tb_at));
        ta_at[0] = (MonConfig)API_MON(981u, 296u, 182u, 89u, 258u, 157u);
        ta_at[1] = API_TEAM_A[1];
        tb_at[0] = API_TEAM_A[4];   /* Kangaskhan Fake Out / Sucker Punch / ... */
        tb_at[1] = API_TEAM_A[1];
        const int leads_at[4] = {0, 1, 0, 1};
        BattleState ats;
        rc = sim_reset(ta_at, tb_at, leads_at, 0x6A6DAu, &ats);
        uint16_t at_hp = ats.mons[0][0].hp;
        {
            JointChoice cj;
            memset(&cj, 0, sizeof(cj));
            for (int s2 = 0; s2 < SIDE_COUNT; s2++)
                for (int k2 = 0; k2 < 2; k2++)
                    cj.act[s2][k2].target_side = 0xFFu;
            cj.act[1][0].kind = (uint8_t)JOINT_MOVE;
            cj.act[1][0].move_slot = 0u;    /* Fake Out */
            cj.act[1][0].target_side = 0u;
            cj.act[1][0].target_slot = 0u;
            rc = sim_step(&ats, &cj, NULL);
        }
        check(rc == 0 && ats.mons[0][0].hp == at_hp,
              "Armor Tail：opponent Fake Out 被 cant（Farigiraf hp %u -> %u）",
              (unsigned)at_hp, (unsigned)ats.mons[0][0].hp);
        rc = sim_reset(ta_at, tb_at, leads_at, 0x6A6DBu, &ats);
        uint16_t at_hp2 = ats.mons[0][0].hp;
        {
            JointChoice cj;
            memset(&cj, 0, sizeof(cj));
            for (int s2 = 0; s2 < SIDE_COUNT; s2++)
                for (int k2 = 0; k2 < 2; k2++)
                    cj.act[s2][k2].target_side = 0xFFu;
            cj.act[1][0].kind = (uint8_t)JOINT_MOVE;
            cj.act[1][0].move_slot = 2u;    /* Body Slam (priority 0) */
            cj.act[1][0].target_side = 0u;
            cj.act[1][0].target_slot = 0u;
            rc = sim_step(&ats, &cj, NULL);
        }
        check(rc == 0 && ats.mons[0][0].hp < at_hp2,
              "Armor Tail 不擋 priority 0 Body Slam（hp %u -> %u）",
              (unsigned)at_hp2, (unsigned)ats.mons[0][0].hp);

        /* (12) Liquid Voice turn.c consumers (effective Water type after
         * ModifyType): Water Absorb heal, Water Compaction Def+2,
         * Weakness Policy consume/boost, Storm Drain redirect + SpA+1. */
        MonConfig ta_lvc[TEAM_SIZE];
        MonConfig tb_lvc[TEAM_SIZE];
        memset(ta_lvc, 0, sizeof(ta_lvc));
        memset(tb_lvc, 0, sizeof(tb_lvc));
        /* Primarina LV: Hyper Voice, Alluring Voice, Surf, Protect */
        ta_lvc[0] = (MonConfig)API_MON(730u, 204u, 320u, 912u, 57u, 182u);
        ta_lvc[1] = API_TEAM_A[1];
        ta_lvc[2] = API_TEAM_A[2];
        ta_lvc[3] = API_TEAM_A[3];
        /* Vaporeon Water Absorb (11) */
        tb_lvc[0] = (MonConfig)API_MON(134u, 11u, 182u, 0u, 0u, 0u);
        tb_lvc[1] = API_TEAM_A[1];
        BattleState lvc;
        rc = sim_reset(ta_lvc, tb_lvc, leads_g, 0x6A6DCu, &lvc);
        lvc.mons[1][0].hp = (uint16_t)(lvc.mons[1][0].max_hp / 2u);
        uint16_t lvc_hp0 = lvc.mons[1][0].hp;
        {
            JointChoice cj;
            memset(&cj, 0, sizeof(cj));
            for (int s2 = 0; s2 < SIDE_COUNT; s2++)
                for (int k2 = 0; k2 < 2; k2++)
                    cj.act[s2][k2].target_side = 0xFFu;
            cj.act[0][0].kind = (uint8_t)JOINT_MOVE;
            cj.act[0][0].move_slot = 0u;    /* Hyper Voice (sound) */
            cj.act[0][0].target_side = 1u;
            cj.act[0][0].target_slot = 0u;
            rc = sim_step(&lvc, &cj, NULL);
        }
        check(rc == 0 && lvc.mons[1][0].hp > lvc_hp0,
              "Liquid Voice Hyper Voice vs Water Absorb -> heal (%u -> %u)",
              (unsigned)lvc_hp0, (unsigned)lvc.mons[1][0].hp);

        /* Water Compaction holder (ability 195) on Vaporeon */
        tb_lvc[0].ability_id = 195u;
        rc = sim_reset(ta_lvc, tb_lvc, leads_g, 0x6A6DDu, &lvc);
        {
            JointChoice cj;
            memset(&cj, 0, sizeof(cj));
            for (int s2 = 0; s2 < SIDE_COUNT; s2++)
                for (int k2 = 0; k2 < 2; k2++)
                    cj.act[s2][k2].target_side = 0xFFu;
            cj.act[0][0].kind = (uint8_t)JOINT_MOVE;
            cj.act[0][0].move_slot = 0u;
            cj.act[0][0].target_side = 1u;
            cj.act[0][0].target_slot = 0u;
            rc = sim_step(&lvc, &cj, NULL);
        }
        check(rc == 0 && lvc.mons[1][0].boosts[1] == 2,
              "Liquid Voice Hyper Voice -> Water Compaction Def+2 (got %d)",
              (int)lvc.mons[1][0].boosts[1]);

        /* Weakness Policy Heatran (Fire/Steel, Water 2x) */
        tb_lvc[0] = (MonConfig)API_MON(485u, 18u, 182u, 157u, 258u, 89u);
        tb_lvc[0].item_id = 266u;   /* Weakness Policy */
        rc = sim_reset(ta_lvc, tb_lvc, leads_g, 0x6A6DEu, &lvc);
        {
            JointChoice cj;
            memset(&cj, 0, sizeof(cj));
            for (int s2 = 0; s2 < SIDE_COUNT; s2++)
                for (int k2 = 0; k2 < 2; k2++)
                    cj.act[s2][k2].target_side = 0xFFu;
            cj.act[0][0].kind = (uint8_t)JOINT_MOVE;
            cj.act[0][0].move_slot = 0u;
            cj.act[0][0].target_side = 1u;
            cj.act[0][0].target_slot = 0u;
            rc = sim_step(&lvc, &cj, NULL);
        }
        check(rc == 0 && lvc.mons[1][0].current_item_id == 0u &&
                  lvc.mons[1][0].boosts[0] == 2 &&
                  lvc.mons[1][0].boosts[2] == 2,
              "Liquid Voice Hyper Voice -> Weakness Policy consumed (item=%u "
              "atk=%d spa=%d)",
              (unsigned)lvc.mons[1][0].current_item_id,
              (int)lvc.mons[1][0].boosts[0],
              (int)lvc.mons[1][0].boosts[2]);

        /* Storm Drain redirect (Gastrodon ability 114) for single-target
         * Alluring Voice (sound -> Water). */
        tb_lvc[0] = (MonConfig)API_MON(485u, 18u, 182u, 157u, 258u, 89u);
        tb_lvc[1] = (MonConfig)API_MON(978u, 114u, 57u, 182u, 0u, 0u);
        rc = sim_reset(ta_lvc, tb_lvc, leads_g, 0x6A6DFu, &lvc);
        uint16_t sd_hp0 = lvc.mons[1][0].hp;
        {
            JointChoice cj;
            memset(&cj, 0, sizeof(cj));
            for (int s2 = 0; s2 < SIDE_COUNT; s2++)
                for (int k2 = 0; k2 < 2; k2++)
                    cj.act[s2][k2].target_side = 0xFFu;
            cj.act[0][0].kind = (uint8_t)JOINT_MOVE;
            cj.act[0][0].move_slot = 1u;    /* Alluring Voice (single target) */
            cj.act[0][0].target_side = 1u;
            cj.act[0][0].target_slot = 0u;
            rc = sim_step(&lvc, &cj, NULL);
        }
        check(rc == 0 && lvc.mons[1][0].hp == sd_hp0 &&
                  lvc.mons[1][1].boosts[2] == 1,
              "Liquid Voice Alluring Voice redirected by Storm Drain "
              "(t0 hp %u -> %u, stormdrain spa=%d)",
              (unsigned)sd_hp0, (unsigned)lvc.mons[1][0].hp,
              (int)lvc.mons[1][1].boosts[2]);

        /* (13) Ally Switch: priority +2 立即 swap active_slots；佇列後續
         * action 仍以 team_idx 執行（Dragonite Swords Dance 換槽後成功）；
         * 對手目標 slot 依 swap 後站位命中（Shadow Ball slot a -> Dragonite）；
         * volatile duration 2：使用回合末清 fresh、次回合末清 active。 */
        MonConfig ta_as[TEAM_SIZE];
        MonConfig tb_as[TEAM_SIZE];
        memcpy(ta_as, API_TEAM_A, sizeof(ta_as));
        memcpy(tb_as, API_TEAM_B, sizeof(tb_as));
        ta_as[0] = (MonConfig)API_MON(445u, 24u, MOVE_ALLYSWITCH,
                                      MOVE_SWORDSDANCE, 182u, 0u);
        ta_as[1] = (MonConfig)API_MON(149u, 39u, MOVE_SWORDSDANCE, 182u, 0u, 0u);
        tb_as[0] = (MonConfig)API_MON(1000u, 283u, 263u, 94u, 202u, 182u);
        BattleState as;
        rc = sim_reset(ta_as, tb_as, leads_g, 0x6A6E0u, &as);
        uint16_t as_drag_hp0 = as.mons[0][1].hp;
        uint16_t as_garch_hp0 = as.mons[0][0].hp;
        {
            JointChoice cj;
            memset(&cj, 0, sizeof(cj));
            for (int s2 = 0; s2 < SIDE_COUNT; s2++)
                for (int k2 = 0; k2 < 2; k2++)
                    cj.act[s2][k2].target_side = 0xFFu;
            cj.act[0][0].kind = (uint8_t)JOINT_MOVE;
            cj.act[0][0].move_slot = 0u;   /* Ally Switch */
            cj.act[0][1].kind = (uint8_t)JOINT_MOVE;
            cj.act[0][1].move_slot = 0u;   /* Swords Dance */
            cj.act[1][0].kind = (uint8_t)JOINT_MOVE;
            cj.act[1][0].move_slot = 0u;   /* Shadow Ball */
            cj.act[1][0].target_side = 0u;
            cj.act[1][0].target_slot = 0u;
            rc = sim_step(&as, &cj, NULL);
        }
        check(rc == 0 && as.active_slots[0][0] == 1 &&
                  as.active_slots[0][1] == 0 &&
                  as.mons[0][1].boosts[0] == 2 &&
                  as.mons[0][1].hp < as_drag_hp0 &&
                  as.mons[0][0].hp == as_garch_hp0 &&
                  (as.mons[0][0].volatile_flags & VOL_ALLY_SWITCH) != 0u &&
                  (as.mons[0][0].volatile_flags & VOL_ALLY_SWITCH_FRESH) == 0u,
              "Ally Switch swaps active slots, queued partner acts, target slot "
              "hits swapped-in mon (slots %d/%d, drag boost=%d hp %u->%u, "
              "garch hp %u)",
              (int)as.active_slots[0][0], (int)as.active_slots[0][1],
              (int)as.mons[0][1].boosts[0], (unsigned)as_drag_hp0,
              (unsigned)as.mons[0][1].hp, (unsigned)as_garch_hp0);

        /* Turn 2 pass → residual 倒數結束：VOL_ALLY_SWITCH 清除。 */
        {
            JointChoice cj;
            memset(&cj, 0, sizeof(cj));
            for (int s2 = 0; s2 < SIDE_COUNT; s2++)
                for (int k2 = 0; k2 < 2; k2++)
                    cj.act[s2][k2].target_side = 0xFFu;
            rc = sim_step(&as, &cj, NULL);
        }
        check(rc == 0 &&
                  (as.mons[0][0].volatile_flags & VOL_ALLY_SWITCH) == 0u,
              "Ally Switch volatile duration 2 到期清除（flags=%llx）",
              (unsigned long long)as.mons[0][0].volatile_flags);

        /* (14) replay override SideState.reserved[0] bits0..1：
         * mode2 強制成功（免 1/3 roll）、mode1 強制失敗（不換槽並清 volatile）、
         * mode3 強制成功但 onHit 失敗（NOT_FAIL：不換槽、保留 volatile）。 */
        rc = sim_reset(ta_as, tb_as, leads_g, 0x6A6E1u, &as);
        as.sides[0].reserved[0] = (uint8_t)(
            (as.sides[0].reserved[0] & ~0x03u) | 2u);
        {
            JointChoice cj;
            memset(&cj, 0, sizeof(cj));
            for (int s2 = 0; s2 < SIDE_COUNT; s2++)
                for (int k2 = 0; k2 < 2; k2++)
                    cj.act[s2][k2].target_side = 0xFFu;
            cj.act[0][0].kind = (uint8_t)JOINT_MOVE;
            cj.act[0][0].move_slot = 0u;   /* Ally Switch */
            rc = sim_step(&as, &cj, NULL);
        }
        check(rc == 0 && as.active_slots[0][0] == 1 &&
                  as.active_slots[0][1] == 0 &&
                  (as.sides[0].reserved[0] & 0x03u) == 0u,
              "Ally Switch force-success override swaps once and clears bits "
              "(slots %d/%d reserved=%u)",
              (int)as.active_slots[0][0], (int)as.active_slots[0][1],
              (unsigned)as.sides[0].reserved[0]);
        rc = sim_reset(ta_as, tb_as, leads_g, 0x6A6E2u, &as);
        {
            JointChoice cj;
            memset(&cj, 0, sizeof(cj));
            for (int s2 = 0; s2 < SIDE_COUNT; s2++)
                for (int k2 = 0; k2 < 2; k2++)
                    cj.act[s2][k2].target_side = 0xFFu;
            cj.act[0][0].kind = (uint8_t)JOINT_MOVE;
            cj.act[0][0].move_slot = 0u;   /* Ally Switch turn1 (normal) */
            rc = sim_step(&as, &cj, NULL);
        }
        check(rc == 0 && as.active_slots[0][0] == 1 &&
                  as.active_slots[0][1] == 0,
              "Ally Switch turn1 normal swap (slots %d/%d)",
              (int)as.active_slots[0][0], (int)as.active_slots[0][1]);
        as.sides[0].reserved[0] = (uint8_t)(
            (as.sides[0].reserved[0] & ~0x03u) | 1u);
        {
            JointChoice cj;
            memset(&cj, 0, sizeof(cj));
            for (int s2 = 0; s2 < SIDE_COUNT; s2++)
                for (int k2 = 0; k2 < 2; k2++)
                    cj.act[s2][k2].target_side = 0xFFu;
            cj.act[0][1].kind = (uint8_t)JOINT_MOVE;
            cj.act[0][1].move_slot = 0u;   /* Ally Switch turn2 (force fail) */
            rc = sim_step(&as, &cj, NULL);
        }
        check(rc == 0 && as.active_slots[0][0] == 1 &&
                  as.active_slots[0][1] == 0 &&
                  (as.mons[0][0].volatile_flags & VOL_ALLY_SWITCH) == 0u &&
                  (as.sides[0].reserved[0] & 0x03u) == 0u,
              "Ally Switch force-fail override keeps slots and clears volatile "
              "(slots %d/%d flags=%llx reserved=%u)",
              (int)as.active_slots[0][0], (int)as.active_slots[0][1],
              (unsigned long long)as.mons[0][0].volatile_flags,
              (unsigned)as.sides[0].reserved[0]);

        /* (15) B1：onHit 無效（隊友已倒）回 NOT_FAIL——不換槽、保留 volatile、
         * 不落入 eff_fail 早退；另有 mode3 覆寫 onHit 失敗。 */
        rc = sim_reset(ta_as, tb_as, leads_g, 0x6A6E3u, &as);
        as.sides[0].reserved[0] = (uint8_t)(
            (as.sides[0].reserved[0] & ~0x03u) | 3u);
        {
            JointChoice cj;
            memset(&cj, 0, sizeof(cj));
            for (int s2 = 0; s2 < SIDE_COUNT; s2++)
                for (int k2 = 0; k2 < 2; k2++)
                    cj.act[s2][k2].target_side = 0xFFu;
            cj.act[0][0].kind = (uint8_t)JOINT_MOVE;
            cj.act[0][0].move_slot = 0u;   /* Ally Switch mode3 */
            rc = sim_step(&as, &cj, NULL);
        }
        check(rc == 0 && as.active_slots[0][0] == 0 &&
                  as.active_slots[0][1] == 1 &&
                  (as.mons[0][0].volatile_flags & VOL_ALLY_SWITCH) != 0u &&
                  (as.sides[0].reserved[0] & 0x03u) == 0u,
              "Ally Switch mode3 NOT_FAIL keeps slots/volatile and clears override "
              "(slots %d/%d flags=%llx)",
              (int)as.active_slots[0][0], (int)as.active_slots[0][1],
              (unsigned long long)as.mons[0][0].volatile_flags);

        MonConfig tb_fo[TEAM_SIZE];
        memcpy(tb_fo, tb_as, sizeof(tb_fo));
        tb_fo[0] = API_TEAM_A[4];   /* Kangaskhan Fake Out (+3) */
        rc = sim_reset(ta_as, tb_fo, leads_g, 0x6A6E4u, &as);
        as.mons[0][1].hp = 1u;      /* Dragonite 1 HP：Fake Out 先擊倒 */
        {
            JointChoice cj;
            memset(&cj, 0, sizeof(cj));
            for (int s2 = 0; s2 < SIDE_COUNT; s2++)
                for (int k2 = 0; k2 < 2; k2++)
                    cj.act[s2][k2].target_side = 0xFFu;
            cj.act[0][0].kind = (uint8_t)JOINT_MOVE;
            cj.act[0][0].move_slot = 0u;   /* Ally Switch (+2) after ally KO */
            cj.act[1][0].kind = (uint8_t)JOINT_MOVE;
            cj.act[1][0].move_slot = 0u;   /* Fake Out (+3) */
            cj.act[1][0].target_side = 0u;
            cj.act[1][0].target_slot = 1u;
            rc = sim_step(&as, &cj, NULL);
        }
        check(rc == 0 && as.active_slots[0][0] == 0 &&
                  as.active_slots[0][1] == 1 &&
                  as.mons[0][1].hp == 0u &&
                  (as.mons[0][0].volatile_flags & VOL_ALLY_SWITCH) != 0u,
              "Ally Switch onHit ally KO uses NOT_FAIL path (slots %d/%d ally_hp=%u "
              "flags=%llx)",
              (int)as.active_slots[0][0], (int)as.active_slots[0][1],
              (unsigned)as.mons[0][1].hp,
              (unsigned long long)as.mons[0][0].volatile_flags);

        /* (16) B1/B2 oracle PRNG regression（Showdown seed [1,2,3,4]、同速 122）：
         * 起始 post-start words 43514,9542,40559,8561；p1 Garchomp(Ally Switch/
         * Bulk Up)+Dragonite(Bulk Up, Spe ev22, HP=100/1)，p2 Kangaskhan(Fake Out/
         * Bulk Up)+Snorlax(Bulk Up)。HP=100 驗 B2（flinch+swap residual tie），
         * HP=1 驗 B1（Fake Out KO 後 onHit NOT_FAIL）。 */
        MonConfig ta_o[TEAM_SIZE];
        MonConfig tb_o[TEAM_SIZE];
        memcpy(ta_o, API_TEAM_A, sizeof(ta_o));
        memcpy(tb_o, API_TEAM_B, sizeof(tb_o));
        memset(&ta_o[0], 0, sizeof(ta_o[0]));
        ta_o[0].species_id = 445u; ta_o[0].ability_id = 46u;
        ta_o[0].moves[0] = MOVE_ALLYSWITCH; ta_o[0].moves[1] = MOVE_BULKUP;
        ta_o[0].level = 50u; ta_o[0].nature_id = 23u;
        for (int i = 0; i < 6; i++) ta_o[0].ivs[i] = 31u;
        memset(&ta_o[1], 0, sizeof(ta_o[1]));
        ta_o[1].species_id = 149u; ta_o[1].ability_id = 46u;
        ta_o[1].moves[0] = MOVE_BULKUP;
        ta_o[1].level = 50u; ta_o[1].nature_id = 23u;
        for (int i = 0; i < 6; i++) ta_o[1].ivs[i] = 31u;
        ta_o[1].evs[5] = 22u;
        memset(&tb_o[0], 0, sizeof(tb_o[0]));
        tb_o[0].species_id = 115u; tb_o[0].ability_id = 46u;
        tb_o[0].moves[0] = MOVE_FAKEOUT; tb_o[0].moves[1] = MOVE_BULKUP;
        tb_o[0].level = 50u; tb_o[0].nature_id = 23u;
        for (int i = 0; i < 6; i++) tb_o[0].ivs[i] = 31u;
        memset(&tb_o[1], 0, sizeof(tb_o[1]));
        tb_o[1].species_id = 143u; tb_o[1].ability_id = 46u;
        tb_o[1].moves[0] = MOVE_BULKUP;
        tb_o[1].level = 50u; tb_o[1].nature_id = 23u;
        for (int i = 0; i < 6; i++) tb_o[1].ivs[i] = 31u;
        const int leads_o[4] = {0, 1, 0, 1};
        for (int pass2 = 0; pass2 < 2; pass2++) {
            BattleState os;
            const uint16_t ally_hp = (pass2 == 0) ? 100u : 1u;
            rc = sim_reset(ta_o, tb_o, leads_o, 1u, &os);
            gen5_seed(&os.rng.gen5, 43514u, 9542u, 40559u, 8561u);
            os.mons[0][1].hp = ally_hp;
            {
                JointChoice cj;
                memset(&cj, 0, sizeof(cj));
                for (int s2 = 0; s2 < SIDE_COUNT; s2++)
                    for (int k2 = 0; k2 < 2; k2++) {
                        cj.act[s2][k2].target_side = 0xFFu;
                        cj.act[s2][k2].target_slot = 0xFFu;
                    }
                cj.act[0][0].kind = (uint8_t)JOINT_MOVE;
                cj.act[0][0].move_slot = 0u;   /* Ally Switch */
                cj.act[0][1].kind = (uint8_t)JOINT_MOVE;
                cj.act[0][1].move_slot = 0u;   /* Bulk Up */
                cj.act[1][0].kind = (uint8_t)JOINT_MOVE;
                cj.act[1][0].move_slot = 0u;   /* Fake Out */
                cj.act[1][0].target_side = 0u;
                cj.act[1][0].target_slot = 1u;
                cj.act[1][1].kind = (uint8_t)JOINT_MOVE;
                cj.act[1][1].move_slot = 0u;   /* Bulk Up */
                rc = sim_step(&os, &cj, NULL);
            }
            uint32_t ow[4];
            gen5_get_words(&os.rng.gen5, ow);
            if (pass2 == 0) {
                check(rc == 0 && ow[0] == 30954u && ow[1] == 58228u &&
                          ow[2] == 1566u && ow[3] == 4235u &&
                          os.active_slots[0][0] == 1u &&
                          os.active_slots[0][1] == 0u &&
                          (os.mons[0][0].volatile_flags & VOL_ALLY_SWITCH) != 0u,
                      "B2 oracle PRNG flinch+Ally Switch same-speed residual tie "
                      "(%u,%u,%u,%u)",
                      (unsigned)ow[0], (unsigned)ow[1],
                      (unsigned)ow[2], (unsigned)ow[3]);
            } else {
                check(rc == 0 && ow[0] == 54274u && ow[1] == 43667u &&
                          ow[2] == 37867u && ow[3] == 24894u &&
                          os.active_slots[0][0] == 0u &&
                          os.active_slots[0][1] == 1u &&
                          os.mons[0][1].hp == 0u &&
                          (os.mons[0][0].volatile_flags & VOL_ALLY_SWITCH) != 0u,
                      "B1 oracle PRNG onHit NOT_FAIL same-speed updates "
                      "(%u,%u,%u,%u)",
                      (unsigned)ow[0], (unsigned)ow[1],
                      (unsigned)ow[2], (unsigned)ow[3]);
            }
        }

        /* (17) Psychic Terrain (vendor moves.js psychicterrain.onTryHitPriority 4):
         * Fake Out (priority +3) vs grounded target is blocked (no damage, no
         * flinch, PP deducted, target still acts); vs Flying target it is not. */
        {
            MonConfig ta_pt[TEAM_SIZE];
            MonConfig tb_pt[TEAM_SIZE];
            memcpy(ta_pt, ga_g, sizeof(ta_pt));
            memcpy(tb_pt, gb_g, sizeof(tb_pt));
            BattleState pts;
            rc = sim_reset(ta_pt, tb_pt, leads_g, 0x6A6F0u, &pts);
            check(rc == SIM_OK, "Psychic Terrain reset == 0, got %d", rc);
            pts.field.terrain = (uint8_t)TERRAIN_PSYCHIC;
            pts.field.terrain_turns = 5u;
            const uint16_t pt_ground_hp0 = pts.mons[0][1].hp;
            const uint16_t pt_atk_hp0 = pts.mons[1][1].hp;
            const uint8_t pt_pp0 = pts.mons[1][1].pp[0];
            {
                JointChoice cj;
                memset(&cj, 0, sizeof(cj));
                for (int s2 = 0; s2 < SIDE_COUNT; s2++)
                    for (int k2 = 0; k2 < 2; k2++)
                        cj.act[s2][k2].target_side = 0xFFu;
                cj.act[1][1].kind = (uint8_t)JOINT_MOVE;
                cj.act[1][1].move_slot = 0u;    /* Fake Out (+3) */
                cj.act[1][1].target_side = 0u;
                cj.act[1][1].target_slot = 1u;
                cj.act[0][1].kind = (uint8_t)JOINT_MOVE;
                cj.act[0][1].move_slot = 1u;    /* Body Slam (target acts if not flinched) */
                cj.act[0][1].target_side = 1u;
                cj.act[0][1].target_slot = 1u;
                rc = sim_step(&pts, &cj, NULL);
            }
            check(rc == 0 &&
                      pts.mons[0][1].hp == pt_ground_hp0 &&
                      pts.mons[1][1].hp < pt_atk_hp0 &&
                      pts.mons[1][1].pp[0] == (uint8_t)(pt_pp0 - 1u),
                  "Psychic Terrain: grounded Fake Out blocked (target hp %u->%u, "
                  "user hp %u->%u, pp %u->%u)",
                  (unsigned)pt_ground_hp0, (unsigned)pts.mons[0][1].hp,
                  (unsigned)pt_atk_hp0, (unsigned)pts.mons[1][1].hp,
                  (unsigned)pt_pp0, (unsigned)pts.mons[1][1].pp[0]);
        }
        {
            MonConfig ta_ptu[TEAM_SIZE];
            MonConfig tb_ptu[TEAM_SIZE];
            memcpy(ta_ptu, ga_g, sizeof(ta_ptu));
            memcpy(tb_ptu, gb_g, sizeof(tb_ptu));
            ta_ptu[1] = (MonConfig)API_MON(130u, 22u, 127u, 258u, 439u, 182u);
            BattleState ptu;
            rc = sim_reset(ta_ptu, tb_ptu, leads_g, 0x6A6F1u, &ptu);
            check(rc == SIM_OK, "Psychic Terrain Flying reset == 0, got %d", rc);
            ptu.field.terrain = (uint8_t)TERRAIN_PSYCHIC;
            ptu.field.terrain_turns = 5u;
            const uint16_t ptu_gy_hp0 = ptu.mons[0][1].hp;
            const uint16_t ptu_atk_hp0 = ptu.mons[1][1].hp;
            {
                JointChoice cj;
                memset(&cj, 0, sizeof(cj));
                for (int s2 = 0; s2 < SIDE_COUNT; s2++)
                    for (int k2 = 0; k2 < 2; k2++)
                        cj.act[s2][k2].target_side = 0xFFu;
                cj.act[1][1].kind = (uint8_t)JOINT_MOVE;
                cj.act[1][1].move_slot = 0u;    /* Fake Out (+3) */
                cj.act[1][1].target_side = 0u;
                cj.act[1][1].target_slot = 1u;
                cj.act[0][1].kind = (uint8_t)JOINT_MOVE;
                cj.act[0][1].move_slot = 0u;    /* Waterfall (if not flinched) */
                cj.act[0][1].target_side = 1u;
                cj.act[0][1].target_slot = 1u;
                rc = sim_step(&ptu, &cj, NULL);
            }
            check(rc == 0 &&
                      ptu.mons[0][1].hp < ptu_gy_hp0 &&
                      ptu.mons[1][1].hp == ptu_atk_hp0,
                  "Psychic Terrain: Flying target not blocked (Gyarados hp %u->%u, "
                  "attacker hp %u->%u)",
                  (unsigned)ptu_gy_hp0, (unsigned)ptu.mons[0][1].hp,
                  (unsigned)ptu_atk_hp0, (unsigned)ptu.mons[1][1].hp);
        }
        /* (18) Queenly Majesty / Dazzling: same onFoeTryMove semantics as Armor
         * Tail (side-wide, effective priority > 0.1; Prankster status included). */
        {
            MonConfig ta_qm[TEAM_SIZE];
            MonConfig tb_qm[TEAM_SIZE];
            memcpy(ta_qm, ga_g, sizeof(ta_qm));
            memcpy(tb_qm, gb_g, sizeof(tb_qm));
            ta_qm[0] = (MonConfig)API_MON(763u, 214u, 34u, 182u, 0u, 0u); /* Tsareena Queenly Majesty */
            BattleState qms;
            rc = sim_reset(ta_qm, tb_qm, leads_g, 0x6A6F2u, &qms);
            check(rc == SIM_OK, "Queenly Majesty reset == 0, got %d", rc);
            const uint16_t qm_tgt_hp0 = qms.mons[0][0].hp;
            const uint16_t qm_atk_hp0 = qms.mons[1][1].hp;
            const uint8_t qm_pp0 = qms.mons[1][1].pp[0];
            {
                JointChoice cj;
                memset(&cj, 0, sizeof(cj));
                for (int s2 = 0; s2 < SIDE_COUNT; s2++)
                    for (int k2 = 0; k2 < 2; k2++)
                        cj.act[s2][k2].target_side = 0xFFu;
                cj.act[1][1].kind = (uint8_t)JOINT_MOVE;
                cj.act[1][1].move_slot = 0u;    /* Fake Out (+3) */
                cj.act[1][1].target_side = 0u;
                cj.act[1][1].target_slot = 0u;
                cj.act[0][0].kind = (uint8_t)JOINT_MOVE;
                cj.act[0][0].move_slot = 0u;    /* Body Slam */
                cj.act[0][0].target_side = 1u;
                cj.act[0][0].target_slot = 1u;
                rc = sim_step(&qms, &cj, NULL);
            }
            check(rc == 0 &&
                      qms.mons[0][0].hp == qm_tgt_hp0 &&
                      qms.mons[1][1].hp < qm_atk_hp0 &&
                      qms.mons[1][1].pp[0] == (uint8_t)(qm_pp0 - 1u),
                  "Queenly Majesty: Fake Out cant (target hp %u->%u, user hp %u->%u, pp %u->%u)",
                  (unsigned)qm_tgt_hp0, (unsigned)qms.mons[0][0].hp,
                  (unsigned)qm_atk_hp0, (unsigned)qms.mons[1][1].hp,
                  (unsigned)qm_pp0, (unsigned)qms.mons[1][1].pp[0]);
        }
        {
            MonConfig ta_qs[TEAM_SIZE];
            MonConfig tb_qs[TEAM_SIZE];
            memcpy(ta_qs, ga_g, sizeof(ta_qs));
            memcpy(tb_qs, gb_g, sizeof(tb_qs));
            ta_qs[0] = (MonConfig)API_MON(981u, 214u, 34u, 182u, 0u, 0u); /* Farigiraf Queenly Majesty */
            tb_qs[1] = (MonConfig)API_MON(115u, 158u, 147u, 34u, 0u, 0u); /* Kangaskhan Prankster Spore */
            BattleState qss;
            rc = sim_reset(ta_qs, tb_qs, leads_g, 0x6A6F3u, &qss);
            check(rc == SIM_OK, "Queenly Majesty Prankster reset == 0, got %d", rc);
            const uint16_t qs_atk_hp0 = qss.mons[1][1].hp;
            const uint8_t qs_pp0 = qss.mons[1][1].pp[0];
            {
                JointChoice cj;
                memset(&cj, 0, sizeof(cj));
                for (int s2 = 0; s2 < SIDE_COUNT; s2++)
                    for (int k2 = 0; k2 < 2; k2++)
                        cj.act[s2][k2].target_side = 0xFFu;
                cj.act[1][1].kind = (uint8_t)JOINT_MOVE;
                cj.act[1][1].move_slot = 0u;    /* Spore (base 0 + Prankster = +1) */
                cj.act[1][1].target_side = 0u;
                cj.act[1][1].target_slot = 0u;
                cj.act[0][0].kind = (uint8_t)JOINT_MOVE;
                cj.act[0][0].move_slot = 0u;    /* Body Slam */
                cj.act[0][0].target_side = 1u;
                cj.act[0][0].target_slot = 1u;
                rc = sim_step(&qss, &cj, NULL);
            }
            check(rc == 0 &&
                      qss.mons[0][0].status == 0u &&
                      qss.mons[1][1].hp < qs_atk_hp0 &&
                      qss.mons[1][1].pp[0] == (uint8_t)(qs_pp0 - 1u),
                  "Queenly Majesty: Prankster Spore blocked (status=%u, user hp %u->%u, pp %u->%u)",
                  (unsigned)qss.mons[0][0].status,
                  (unsigned)qs_atk_hp0, (unsigned)qss.mons[1][1].hp,
                  (unsigned)qs_pp0, (unsigned)qss.mons[1][1].pp[0]);
        }
        {
            /* Dazzling (219) is not in the Reg M-D ruleset mask; override the
             * runtime ability after a legal reset to exercise the new branch. */
            MonConfig ta_dz[TEAM_SIZE];
            MonConfig tb_dz[TEAM_SIZE];
            memcpy(ta_dz, ga_g, sizeof(ta_dz));
            memcpy(tb_dz, gb_g, sizeof(tb_dz));
            ta_dz[0] = (MonConfig)API_MON(981u, 296u, 34u, 182u, 0u, 0u); /* Farigiraf (legal Armor Tail) */
            BattleState dzs;
            rc = sim_reset(ta_dz, tb_dz, leads_g, 0x6A6F4u, &dzs);
            check(rc == SIM_OK, "Dazzling override reset == 0, got %d", rc);
            dzs.mons[0][0].current_ability_id = ABILITY_DAZZLING;
            const uint16_t dz_tgt_hp0 = dzs.mons[0][0].hp;
            const uint16_t dz_atk_hp0 = dzs.mons[1][1].hp;
            {
                JointChoice cj;
                memset(&cj, 0, sizeof(cj));
                for (int s2 = 0; s2 < SIDE_COUNT; s2++)
                    for (int k2 = 0; k2 < 2; k2++)
                        cj.act[s2][k2].target_side = 0xFFu;
                cj.act[1][1].kind = (uint8_t)JOINT_MOVE;
                cj.act[1][1].move_slot = 0u;    /* Fake Out (+3) */
                cj.act[1][1].target_side = 0u;
                cj.act[1][1].target_slot = 0u;
                cj.act[0][0].kind = (uint8_t)JOINT_MOVE;
                cj.act[0][0].move_slot = 0u;    /* Body Slam */
                cj.act[0][0].target_side = 1u;
                cj.act[0][0].target_slot = 1u;
                rc = sim_step(&dzs, &cj, NULL);
            }
            check(rc == 0 &&
                      dzs.mons[0][0].hp == dz_tgt_hp0 &&
                      dzs.mons[1][1].hp < dz_atk_hp0,
                  "Dazzling: Fake Out cant (target hp %u->%u, user hp %u->%u)",
                  (unsigned)dz_tgt_hp0, (unsigned)dzs.mons[0][0].hp,
                  (unsigned)dz_atk_hp0, (unsigned)dzs.mons[1][1].hp);
        }

    }

    /* ------------------------------------------------------------------ */
    section("7b. C0 forced damage-roll override");
    /* ------------------------------------------------------------------ */
    {
        BattleState f0, f15, fsp, fsp2, fpa, fpb, ferr, fnat;
        JointChoice c0, c15, csp, csp2, cpa, cpb, cerr, cnat;
        memset(&c0, 0, sizeof(c0));
        for (int s2 = 0; s2 < SIDE_COUNT; s2++)
            for (int k2 = 0; k2 < 2; k2++)
                c0.act[s2][k2].target_side = 0xFFu;
        c0.act[0][0].kind = (uint8_t)JOINT_MOVE;
        c0.act[0][0].move_slot = 2u;   /* Garchomp Crunch -> Gholdengo */
        c0.act[0][0].target_side = 1u;
        c0.act[0][0].target_slot = 0u;
        c15 = c0;

        rc = sim_reset(API_TEAM_A, API_TEAM_B, API_LEADS, 1234u, &f0);
        check(rc == SIM_OK, "forced-roll reset == 0, got %d", rc);
        DamagePreview fdp;
        rc = sim_damage_preview(&f0, 0, 0, 2, 1, 0, &fdp);
        check(rc == SIM_OK && fdp.dmg_min > 0 &&
                  fdp.dmg_max > fdp.dmg_min,
              "forced-roll preview min/max valid (%u/%u), got rc %d",
              (unsigned)fdp.dmg_min, (unsigned)fdp.dmg_max, rc);
        const uint16_t f_init_hp = f0.mons[1][0].hp;
        rc = sim_step_forced_rolls(&f0, &c0, 0u, 1u);
        const uint16_t f_dmg0 = (uint16_t)(f_init_hp - f0.mons[1][0].hp);
        rc = sim_reset(API_TEAM_A, API_TEAM_B, API_LEADS, 1234u, &f15);
        int rc15 = sim_step_forced_rolls(&f15, &c15, 15u, 1u);
        const uint16_t f_dmg15 = (uint16_t)(f_init_hp - f15.mons[1][0].hp);
        check(rc == 0 && rc15 == 0 && f_dmg0 == fdp.dmg_min &&
                  f_dmg15 == fdp.dmg_max,
              "forced roll 0/15 == preview min/max (%u/%u vs %u/%u)",
              (unsigned)f_dmg0, (unsigned)f_dmg15,
              (unsigned)fdp.dmg_min, (unsigned)fdp.dmg_max);

        /* Forced roll must consume the same natural PRNG draw per roll. */
        cnat = c0;
        rc = sim_reset(API_TEAM_A, API_TEAM_B, API_LEADS, 1234u, &fnat);
        int rc_nat = sim_step(&fnat, &cnat, NULL);
        check(rc_nat == 0 &&
                  fnat.rng.raw[0] == f0.rng.raw[0] &&
                  fnat.rng.raw[1] == f0.rng.raw[1],
              "forced vs natural PRNG draw parity (raw0 %llu vs %llu)",
              (unsigned long long)fnat.rng.raw[0],
              (unsigned long long)f0.rng.raw[0]);

        /* Spread Earthquake consumes nibbles in target order. */
        memset(&csp, 0, sizeof(csp));
        for (int s2 = 0; s2 < SIDE_COUNT; s2++)
            for (int k2 = 0; k2 < 2; k2++)
                csp.act[s2][k2].target_side = 0xFFu;
        csp.act[0][0].kind = (uint8_t)JOINT_MOVE;
        csp.act[0][0].move_slot = 0u;   /* Earthquake */
        csp.act[0][0].target_side = 1u;
        csp.act[0][0].target_slot = 0u;
        csp2 = csp;
        rc = sim_reset(API_TEAM_A, API_TEAM_B, API_LEADS, 1234u, &fsp);
        DamagePreview sp0, sp1;
        sim_damage_preview(&fsp, 0, 0, 0, 1, 0, &sp0);
        sim_damage_preview(&fsp, 0, 0, 0, 1, 1, &sp1);
        const uint16_t sp_f0 = fsp.mons[1][0].hp, sp_f1 = fsp.mons[1][1].hp;
        rc = sim_step_forced_rolls(&fsp, &csp, 0xF0u, 2u);  /* rolls 0,15 */
        const uint16_t sp_d0 = (uint16_t)(sp_f0 - fsp.mons[1][0].hp);
        const uint16_t sp_d1 = (uint16_t)(sp_f1 - fsp.mons[1][1].hp);
        rc = sim_reset(API_TEAM_A, API_TEAM_B, API_LEADS, 1234u, &fsp2);
        int rc_sp2 = sim_step_forced_rolls(&fsp2, &csp2, 0x0Fu, 2u); /* 15,0 */
        const uint16_t sp2_d0 = (uint16_t)(sp_f0 - fsp2.mons[1][0].hp);
        const uint16_t sp2_d1 = (uint16_t)(sp_f1 - fsp2.mons[1][1].hp);
        check(rc == 0 && rc_sp2 == 0 &&
                  sp_d0 == sp0.dmg_min && sp_d1 == sp1.dmg_max &&
                  sp2_d0 == sp0.dmg_max && sp2_d1 == sp1.dmg_min,
              "spread roll sequence order (%u/%u, %u/%u; preview %u-%u, %u-%u)",
              (unsigned)sp_d0, (unsigned)sp_d1,
              (unsigned)sp2_d0, (unsigned)sp2_d1,
              (unsigned)sp0.dmg_min, (unsigned)sp0.dmg_max,
              (unsigned)sp1.dmg_min, (unsigned)sp1.dmg_max);

        /* count=0 must be byte-identical to sim_step. */
        cpa = c0; cpb = c0;
        rc = sim_reset(API_TEAM_A, API_TEAM_B, API_LEADS, 1234u, &fpa);
        int rcb = sim_reset(API_TEAM_A, API_TEAM_B, API_LEADS, 1234u, &fpb);
        int rca = sim_step(&fpa, &cpa, NULL);
        rcb = sim_step_forced_rolls(&fpb, &cpb, 0u, 0u);
        check(rca == 0 && rcb == 0 &&
                  memcmp(&fpa, &fpb, sizeof(fpa)) == 0,
              "forced count=0 == sim_step bytewise (rc %d/%d)", rca, rcb);

        /* count > 16 rejects without touching state. */
        cerr = c0;
        rc = sim_reset(API_TEAM_A, API_TEAM_B, API_LEADS, 1234u, &ferr);
        BattleState ferr_before = ferr;
        int rce = sim_step_forced_rolls(&ferr, &cerr, 0u, 17u);
        check(rce == SIM_ERR_ARGS &&
                  memcmp(&ferr, &ferr_before, sizeof(ferr)) == 0,
              "forced count=17 -> SIM_ERR_ARGS and state unchanged (%d)", rce);

        /* override is cleared after a forced call (normal next step parity).
         * Use count=16 with leftover nibbles so a missing clear() would force
         * roll 15 on the following normal step and fail this bytewise check. */
        cpa = c0; cpb = c0;
        rc = sim_reset(API_TEAM_A, API_TEAM_B, API_LEADS, 1234u, &fpa);
        sim_step_forced_rolls(&fpa, &cpa, 0xFFFFFFFFFFFFFFFFULL, 16u);
        rc = sim_reset(API_TEAM_A, API_TEAM_B, API_LEADS, 1234u, &fpa);
        rcb = sim_reset(API_TEAM_A, API_TEAM_B, API_LEADS, 1234u, &fpb);
        cpa = c0; cpb = c0;
        rca = sim_step(&fpa, &cpa, NULL);
        rcb = sim_step(&fpb, &cpb, NULL);
        check(rca == 0 && rcb == 0 &&
                  memcmp(&fpa, &fpb, sizeof(fpa)) == 0,
              "forced override cleared after call (rc %d/%d)", rca, rcb);
    }

    /* ------------------------------------------------------------------ */
    section("7c. C1a Steam Engine / Weather Ball / Terrain Pulse");
    /* ------------------------------------------------------------------ */
    {
        MonConfig ta_wb[TEAM_SIZE], tb_wb[TEAM_SIZE];
        memcpy(ta_wb, API_TEAM_A, sizeof(ta_wb));
        memcpy(tb_wb, API_TEAM_B, sizeof(tb_wb));
        ta_wb[0] = (MonConfig)API_MON(445u, 24u, MOVE_WEATHERBALL, 0u, 0u, 0u);
        BattleState wb;
        rc = sim_reset(ta_wb, tb_wb, API_LEADS, 0x6A701u, &wb);
        check(rc == SIM_OK, "Weather Ball reset == 0, got %d", rc);
        DamagePreview wb_none, wb_sun, wb_rain, wb_sand, wb_ice;
        rc = sim_damage_preview(&wb, 0, 0, 0, 1, 0, &wb_none);
        wb.field.weather = WEATHER_SUNNY;
        rc = sim_damage_preview(&wb, 0, 0, 0, 1, 0, &wb_sun);
        wb.field.weather = WEATHER_RAIN;
        rc = sim_damage_preview(&wb, 0, 0, 0, 1, 0, &wb_rain);
        wb.field.weather = WEATHER_SANDSTORM;
        rc = sim_damage_preview(&wb, 0, 0, 0, 1, 0, &wb_sand);
        wb.field.weather = WEATHER_SNOW;
        rc = sim_damage_preview(&wb, 0, 0, 0, 1, 0, &wb_ice);
        check(rc == SIM_OK && wb_none.dmg_mean == 0u &&
                  wb_sun.dmg_mean > wb_rain.dmg_mean &&
                  wb_rain.dmg_mean > wb_sand.dmg_mean &&
                  wb_sand.dmg_mean > 0u && wb_ice.dmg_mean > 0u,
              "Weather Ball type map (none %u, sun %u, rain %u, sand %u, ice %u)",
              (unsigned)wb_none.dmg_mean, (unsigned)wb_sun.dmg_mean,
              (unsigned)wb_rain.dmg_mean, (unsigned)wb_sand.dmg_mean,
              (unsigned)wb_ice.dmg_mean);

        /* Base power doubles under weather (Snorlax neutral: Normal50 vs Rock100;
         * use sand to avoid rain/sun 1.5x matching-type damage modifier). */
        MonConfig tb_sn[TEAM_SIZE];
        memcpy(tb_sn, API_TEAM_B, sizeof(tb_sn));
        tb_sn[0] = (MonConfig)API_MON(143u, 47u, 0u, 0u, 0u, 0u);
        BattleState wbs;
        rc = sim_reset(ta_wb, tb_sn, API_LEADS, 0x6A702u, &wbs);
        DamagePreview sn_none, sn_sand;
        rc = sim_damage_preview(&wbs, 0, 0, 0, 1, 0, &sn_none);
        wbs.field.weather = WEATHER_SANDSTORM;
        rc = sim_damage_preview(&wbs, 0, 0, 0, 1, 0, &sn_sand);
        check(rc == SIM_OK && sn_none.dmg_mean > 0u &&
                  sn_sand.dmg_mean * 10u >= sn_none.dmg_mean * 19u &&
                  sn_sand.dmg_mean * 10u <= sn_none.dmg_mean * 21u,
              "Weather Ball BP double (none %u -> sand %u)",
              (unsigned)sn_none.dmg_mean, (unsigned)sn_sand.dmg_mean);

        /* Rain Weather Ball (Water) triggers Steam Engine Spe+6 in turn.c. */
        BattleState wbt;
        rc = sim_reset(ta_wb, tb_wb, API_LEADS, 0x6A703u, &wbt);
        wbt.mons[1][0].current_ability_id = ABILITY_STEAMENGINE;
        wbt.field.weather = WEATHER_RAIN;
        wbt.field.weather_turns = 5u;
        JointChoice cw;
        memset(&cw, 0, sizeof(cw));
        for (int s2 = 0; s2 < SIDE_COUNT; s2++)
            for (int k2 = 0; k2 < 2; k2++)
                cw.act[s2][k2].target_side = 0xFFu;
        cw.act[0][0].kind = (uint8_t)JOINT_MOVE;
        cw.act[0][0].move_slot = 0u;
        cw.act[0][0].target_side = 1u;
        cw.act[0][0].target_slot = 0u;
        rc = sim_step(&wbt, &cw, NULL);
        check(rc == 0 && wbt.mons[1][0].boosts[4] == 6,
              "Rain Weather Ball -> Steam Engine Spe+6 (rc=%d spe=%d)",
              rc, (int)wbt.mons[1][0].boosts[4]);

        /* Non-Fire/Water Ice Beam does not trigger Steam Engine. */
        BattleState sei;
        rc = sim_reset(API_TEAM_A, API_TEAM_B, API_LEADS, 0x6A704u, &sei);
        sei.mons[1][0].current_ability_id = ABILITY_STEAMENGINE;
        memset(&cw, 0, sizeof(cw));
        for (int s2 = 0; s2 < SIDE_COUNT; s2++)
            for (int k2 = 0; k2 < 2; k2++)
                cw.act[s2][k2].target_side = 0xFFu;
        cw.act[0][1].kind = (uint8_t)JOINT_MOVE;
        cw.act[0][1].move_slot = 1u;   /* Dragonite Ice Beam */
        cw.act[0][1].target_side = 1u;
        cw.act[0][1].target_slot = 0u;
        rc = sim_step(&sei, &cw, NULL);
        check(rc == 0 && sei.mons[1][0].boosts[4] == 0,
              "Ice Beam does not trigger Steam Engine (rc=%d spe=%d)",
              rc, (int)sei.mons[1][0].boosts[4]);

        /* Terrain Pulse: grounded Garchomp gets Psychic type+BP; Flying Dragonite stays Normal. */
        MonConfig ta_tp[TEAM_SIZE], tb_tp[TEAM_SIZE];
        memcpy(ta_tp, API_TEAM_A, sizeof(ta_tp));
        memcpy(tb_tp, API_TEAM_B, sizeof(tb_tp));
        ta_tp[0] = (MonConfig)API_MON(445u, 24u, MOVE_TERRAINPULSE, 0u, 0u, 0u);
        ta_tp[1] = (MonConfig)API_MON(149u, 39u, MOVE_TERRAINPULSE, 0u, 0u, 0u);
        BattleState tp;
        rc = sim_reset(ta_tp, tb_tp, API_LEADS, 0x6A705u, &tp);
        DamagePreview tp_none, tp_psy0, tp_psy1;
        rc = sim_damage_preview(&tp, 0, 0, 0, 1, 0, &tp_none);
        tp.field.terrain = TERRAIN_PSYCHIC;
        tp.field.terrain_turns = 5u;
        rc = sim_damage_preview(&tp, 0, 0, 0, 1, 0, &tp_psy0);
        rc = sim_damage_preview(&tp, 0, 1, 0, 1, 0, &tp_psy1);
        check(rc == SIM_OK && tp_none.dmg_mean == 0u &&
                  tp_psy0.dmg_mean > 0u && tp_psy1.dmg_mean == 0u,
              "Terrain Pulse grounded=%u flying=%u none=%u (rc=%d)",
              (unsigned)tp_psy0.dmg_mean, (unsigned)tp_psy1.dmg_mean,
              (unsigned)tp_none.dmg_mean, rc);

        /* N1/N2 regression: Gastro Acid suppresses Levitate grounding, and
         * Eelevate is a non-grounded ability like Levitate. */
        BattleState tpg;
        rc = sim_reset(ta_tp, tb_tp, API_LEADS, 0x6A706u, &tpg);
        tpg.mons[0][0].current_ability_id = ABILITY_LEVITATE;
        tpg.mons[0][0].volatile_flags |= VOL_GASTRO_ACID;
        tpg.field.terrain = TERRAIN_PSYCHIC;
        tpg.field.terrain_turns = 5u;
        DamagePreview tp_gastro;
        rc = sim_damage_preview(&tpg, 0, 0, 0, 1, 0, &tp_gastro);
        check(rc == SIM_OK && tp_gastro.dmg_mean > 0u,
              "Gastro Acid suppresses Levitate grounding (mean=%u)",
              (unsigned)tp_gastro.dmg_mean);
        tpg.mons[0][0].current_ability_id = ABILITY_EELEVATE;
        tpg.mons[0][0].volatile_flags &= ~VOL_GASTRO_ACID;
        rc = sim_damage_preview(&tpg, 0, 0, 0, 1, 0, &tp_gastro);
        check(rc == SIM_OK && tp_gastro.dmg_mean == 0u,
              "Eelevate not grounded (mean=%u)", (unsigned)tp_gastro.dmg_mean);
    }

    /* ------------------------------------------------------------------ */
    section("7d. C1b grounding: Gravity/Smack Down/Ingrain/Roost/Iron Ball/Gastro Acid");
    /* ------------------------------------------------------------------ */
    {
        MonConfig ta_g[TEAM_SIZE], tb_g[TEAM_SIZE];
        memcpy(ta_g, API_TEAM_A, sizeof(ta_g));
        memcpy(tb_g, API_TEAM_B, sizeof(tb_g));
        ta_g[1] = (MonConfig)API_MON(149u, 39u, MOVE_TERRAINPULSE, 0u, 0u, 0u);
        BattleState gp;
        rc = sim_reset(ta_g, tb_g, API_LEADS, 0x6A710u, &gp);
        gp.field.terrain = TERRAIN_PSYCHIC;
        gp.field.terrain_turns = 5u;
        DamagePreview gbase, ggrav, gother;
        rc = sim_damage_preview(&gp, 0, 1, 0, 1, 0, &gbase);
        gp.field.gravity_turns = 5u;
        rc = sim_damage_preview(&gp, 0, 1, 0, 1, 0, &ggrav);
        check(rc == SIM_OK && gbase.dmg_mean == 0u && ggrav.dmg_mean > 0u,
              "Gravity grounds Flying (base %u -> gravity %u)",
              (unsigned)gbase.dmg_mean, (unsigned)ggrav.dmg_mean);
        gp.field.gravity_turns = 0u;
        gp.mons[0][1].volatile_flags |= VOL_SMACK_DOWN;
        rc = sim_damage_preview(&gp, 0, 1, 0, 1, 0, &gother);
        check(rc == SIM_OK && gother.dmg_mean > 0u,
              "Smack Down grounds Flying (mean=%u)", (unsigned)gother.dmg_mean);
        gp.mons[0][1].volatile_flags &= ~VOL_SMACK_DOWN;
        gp.mons[0][1].volatile_flags |= VOL_ROOST;
        rc = sim_damage_preview(&gp, 0, 1, 0, 1, 0, &gother);
        check(rc == SIM_OK && gother.dmg_mean > 0u,
              "Roost grounds Flying this turn (mean=%u)", (unsigned)gother.dmg_mean);
        gp.mons[0][1].volatile_flags &= ~VOL_ROOST;
        gp.mons[0][1].current_item_id = ITEM_IRONBALL;
        rc = sim_damage_preview(&gp, 0, 1, 0, 1, 0, &gother);
        check(rc == SIM_OK && gother.dmg_mean > 0u,
              "Iron Ball grounds Flying (mean=%u)", (unsigned)gother.dmg_mean);
        gp.mons[0][1].current_item_id = ITEM_AIRBALLOON;
        gp.mons[0][1].volatile_flags |= VOL_INGRAIN;
        rc = sim_damage_preview(&gp, 0, 1, 0, 1, 0, &gother);
        check(rc == SIM_OK && gother.dmg_mean > 0u,
              "Ingrain grounds Flying (mean=%u)", (unsigned)gother.dmg_mean);

        /* Gravity move sets field pseudo-weather (duration 5, residual->4). */
        MonConfig ta_gm[TEAM_SIZE], tb_gm[TEAM_SIZE];
        memcpy(ta_gm, API_TEAM_A, sizeof(ta_gm));
        memcpy(tb_gm, API_TEAM_B, sizeof(tb_gm));
        ta_gm[0] = (MonConfig)API_MON(445u, 24u, MOVE_GRAVITY, 0u, 0u, 0u);
        BattleState gm;
        rc = sim_reset(ta_gm, tb_gm, API_LEADS, 0x6A711u, &gm);
        JointChoice c1;
        memset(&c1, 0, sizeof(c1));
        for (int s2 = 0; s2 < SIDE_COUNT; s2++)
            for (int k2 = 0; k2 < 2; k2++)
                c1.act[s2][k2].target_side = 0xFFu;
        c1.act[0][0].kind = (uint8_t)JOINT_MOVE;
        c1.act[0][0].move_slot = 0u;
        rc = sim_step(&gm, &c1, NULL);
        check(rc == 0 && gm.field.gravity_turns == 4u,
              "Gravity move sets field (rc=%d turns=%u)", rc,
              (unsigned)gm.field.gravity_turns);

        /* Smack Down move applies VOL_SMACK_DOWN to Flying target. */
        MonConfig ta_sd[TEAM_SIZE], tb_sd[TEAM_SIZE];
        memcpy(ta_sd, API_TEAM_A, sizeof(ta_sd));
        memcpy(tb_sd, API_TEAM_B, sizeof(tb_sd));
        ta_sd[0] = (MonConfig)API_MON(445u, 24u, MOVE_SMACKDOWN, 0u, 0u, 0u);
        tb_sd[0] = (MonConfig)API_MON(149u, 39u, 0u, 0u, 0u, 0u);
        BattleState sd;
        rc = sim_reset(ta_sd, tb_sd, API_LEADS, 0x6A712u, &sd);
        memset(&c1, 0, sizeof(c1));
        for (int s2 = 0; s2 < SIDE_COUNT; s2++)
            for (int k2 = 0; k2 < 2; k2++)
                c1.act[s2][k2].target_side = 0xFFu;
        c1.act[0][0].kind = (uint8_t)JOINT_MOVE;
        c1.act[0][0].move_slot = 0u;
        c1.act[0][0].target_side = 1u;
        c1.act[0][0].target_slot = 0u;
        rc = sim_step(&sd, &c1, NULL);
        check(rc == 0 &&
                  (sd.mons[1][0].volatile_flags & VOL_SMACK_DOWN) != 0u,
              "Smack Down move sets volatile (rc=%d)", rc);

        /* Gastro Acid move sets VOL_GASTRO_ACID on target. */
        MonConfig ta_ga[TEAM_SIZE], tb_ga[TEAM_SIZE];
        memcpy(ta_ga, API_TEAM_A, sizeof(ta_ga));
        memcpy(tb_ga, API_TEAM_B, sizeof(tb_ga));
        ta_ga[0] = (MonConfig)API_MON(445u, 24u, MOVE_GASTROACID, 0u, 0u, 0u);
        tb_ga[0] = (MonConfig)API_MON(143u, 47u, 0u, 0u, 0u, 0u); /* Thick Fat */
        BattleState ga;
        rc = sim_reset(ta_ga, tb_ga, API_LEADS, 0x6A713u, &ga);
        memset(&c1, 0, sizeof(c1));
        for (int s2 = 0; s2 < SIDE_COUNT; s2++)
            for (int k2 = 0; k2 < 2; k2++)
                c1.act[s2][k2].target_side = 0xFFu;
        c1.act[0][0].kind = (uint8_t)JOINT_MOVE;
        c1.act[0][0].move_slot = 0u;
        c1.act[0][0].target_side = 1u;
        c1.act[0][0].target_slot = 0u;
        rc = sim_step(&ga, &c1, NULL);
        check(rc == 0 &&
                  (ga.mons[1][0].volatile_flags & VOL_GASTRO_ACID) != 0u,
              "Gastro Acid move sets volatile (rc=%d)", rc);

        /* Ingrain move sets VOL_INGRAIN; Roost heals 50% max HP. */
        MonConfig ta_in[TEAM_SIZE], tb_in[TEAM_SIZE];
        memcpy(ta_in, API_TEAM_A, sizeof(ta_in));
        memcpy(tb_in, API_TEAM_B, sizeof(tb_in));
        ta_in[0] = (MonConfig)API_MON(445u, 24u, MOVE_INGRAIN, 0u, 0u, 0u);
        BattleState in;
        rc = sim_reset(ta_in, tb_in, API_LEADS, 0x6A714u, &in);
        memset(&c1, 0, sizeof(c1));
        for (int s2 = 0; s2 < SIDE_COUNT; s2++)
            for (int k2 = 0; k2 < 2; k2++)
                c1.act[s2][k2].target_side = 0xFFu;
        c1.act[0][0].kind = (uint8_t)JOINT_MOVE;
        c1.act[0][0].move_slot = 0u;
        rc = sim_step(&in, &c1, NULL);
        check(rc == 0 && (in.mons[0][0].volatile_flags & VOL_INGRAIN) != 0u,
              "Ingrain move sets volatile (rc=%d)", rc);

        MonConfig ta_ro[TEAM_SIZE], tb_ro[TEAM_SIZE];
        memcpy(ta_ro, API_TEAM_A, sizeof(ta_ro));
        memcpy(tb_ro, API_TEAM_B, sizeof(tb_ro));
        ta_ro[0] = (MonConfig)API_MON(149u, 39u, MOVE_ROOST, 0u, 0u, 0u);
        BattleState ro;
        rc = sim_reset(ta_ro, tb_ro, API_LEADS, 0x6A715u, &ro);
        const uint16_t ro_max = ro.mons[0][0].max_hp;
        ro.mons[0][0].hp = (uint16_t)(ro_max / 4u);
        const uint16_t ro_hp0 = ro.mons[0][0].hp;
        memset(&c1, 0, sizeof(c1));
        for (int s2 = 0; s2 < SIDE_COUNT; s2++)
            for (int k2 = 0; k2 < 2; k2++)
                c1.act[s2][k2].target_side = 0xFFu;
        c1.act[0][0].kind = (uint8_t)JOINT_MOVE;
        c1.act[0][0].move_slot = 0u;
        rc = sim_step(&ro, &c1, NULL);
        check(rc == 0 && ro.mons[0][0].hp > ro_hp0 &&
                  ro.mons[0][0].hp == (uint16_t)(ro_hp0 + (ro_max / 2u)
                                                  > ro_max ? ro_max
                                                  : ro_hp0 + (ro_max / 2u)),
              "Roost heals 50%% max HP (hp %u -> %u, max %u, rc=%d)",
              (unsigned)ro_hp0, (unsigned)ro.mons[0][0].hp,
              (unsigned)ro_max, rc);

        /* C1b B2: Roost removes Flying from damage calc (Ice 4x -> 2x). */
        MonConfig ta_rt[TEAM_SIZE], tb_rt[TEAM_SIZE];
        memcpy(ta_rt, API_TEAM_A, sizeof(ta_rt));
        memcpy(tb_rt, API_TEAM_B, sizeof(tb_rt));
        tb_rt[0] = (MonConfig)API_MON(149u, 39u, 0u, 0u, 0u, 0u);
        BattleState rt;
        rc = sim_reset(ta_rt, tb_rt, API_LEADS, 0x6A716u, &rt);
        DamagePreview rt_base, rt_roost;
        rc = sim_damage_preview(&rt, 0, 1, 1, 1, 0, &rt_base); /* Dragonite Ice Beam */
        rt.mons[1][0].volatile_flags |= VOL_ROOST;
        rc = sim_damage_preview(&rt, 0, 1, 1, 1, 0, &rt_roost);
        check(rc == SIM_OK && rt_base.dmg_mean > 0u &&
                  rt_roost.dmg_mean > 0u &&
                  rt_roost.dmg_mean < rt_base.dmg_mean,
              "Roost removes Flying weakness (Ice mean %u -> %u)",
              (unsigned)rt_base.dmg_mean, (unsigned)rt_roost.dmg_mean);

        /* C1b B3: Gravity accuracy modifier on preview (Zap Cannon acc 50). */
        MonConfig ta_za[TEAM_SIZE], tb_za[TEAM_SIZE];
        memcpy(ta_za, API_TEAM_A, sizeof(ta_za));
        memcpy(tb_za, API_TEAM_B, sizeof(tb_za));
        ta_za[0] = (MonConfig)API_MON(445u, 24u, MOVE_ZAPCANNON, 0u, 0u, 0u);
        BattleState za;
        rc = sim_reset(ta_za, tb_za, API_LEADS, 0x6A717u, &za);
        DamagePreview za0, za1;
        rc = sim_damage_preview(&za, 0, 0, 0, 1, 0, &za0);
        za.field.gravity_turns = 5u;
        rc = sim_damage_preview(&za, 0, 0, 0, 1, 0, &za1);
        check(rc == SIM_OK && za0.hit_pct < za1.hit_pct &&
                  za1.hit_pct <= 100u,
              "Gravity boosts accuracy preview (%u -> %u)",
              (unsigned)za0.hit_pct, (unsigned)za1.hit_pct);

        /* C1b B1 regression: Smack Down must not add volatile to a Roost'ed
         * Flying target (Roost removed Flying this turn). */
        MonConfig ta_sr[TEAM_SIZE], tb_sr[TEAM_SIZE];
        memcpy(ta_sr, API_TEAM_A, sizeof(ta_sr));
        memcpy(tb_sr, API_TEAM_B, sizeof(tb_sr));
        ta_sr[0] = (MonConfig)API_MON(445u, 24u, MOVE_SMACKDOWN, 0u, 0u, 0u);
        tb_sr[0] = (MonConfig)API_MON(149u, 39u, 0u, 0u, 0u, 0u);
        BattleState sr;
        rc = sim_reset(ta_sr, tb_sr, API_LEADS, 0x6A718u, &sr);
        sr.mons[1][0].volatile_flags |= VOL_ROOST;
        memset(&c1, 0, sizeof(c1));
        for (int s2 = 0; s2 < SIDE_COUNT; s2++)
            for (int k2 = 0; k2 < 2; k2++)
                c1.act[s2][k2].target_side = 0xFFu;
        c1.act[0][0].kind = (uint8_t)JOINT_MOVE;
        c1.act[0][0].move_slot = 0u;
        c1.act[0][0].target_side = 1u;
        c1.act[0][0].target_slot = 0u;
        rc = sim_step(&sr, &c1, NULL);
        check(rc == 0 &&
                  (sr.mons[1][0].volatile_flags & VOL_SMACK_DOWN) == 0u,
              "Smack Down skips Roost'ed Flying target (rc=%d flags=%llx)",
              rc, (unsigned long long)sr.mons[1][0].volatile_flags);
    }

    /* ------------------------------------------------------------------ */
    section("7e. C1c weather suppression + gravity flag + onFoeTryMove + Roost types");
    /* ------------------------------------------------------------------ */
    {
        MonConfig ta_ws[TEAM_SIZE], tb_ws[TEAM_SIZE];
        memcpy(ta_ws, API_TEAM_A, sizeof(ta_ws));
        memcpy(tb_ws, API_TEAM_B, sizeof(tb_ws));
        ta_ws[0] = (MonConfig)API_MON(445u, 24u, MOVE_WEATHERBALL, 0u, 0u, 0u);
        tb_ws[0] = (MonConfig)API_MON(143u, 47u, 0u, 0u, 0u, 0u); /* Thick Fat */
        BattleState ws;
        rc = sim_reset(ta_ws, tb_ws, API_LEADS, 0x6A71Au, &ws);
        DamagePreview wsn, wss, wsc9, wsms, wsau, wsdu;
        rc = sim_damage_preview(&ws, 0, 0, 0, 1, 0, &wsn);
        ws.field.weather = WEATHER_SUNNY;
        ws.field.weather_turns = 5u;
        rc = sim_damage_preview(&ws, 0, 0, 0, 1, 0, &wss);
        ws.mons[1][0].current_ability_id = ABILITY_CLOUDNINE;
        rc = sim_damage_preview(&ws, 0, 0, 0, 1, 0, &wsc9);
        check(rc == SIM_OK && wsn.dmg_mean > 0u && wss.dmg_mean > wsn.dmg_mean &&
                  wsc9.dmg_mean == wsn.dmg_mean,
              "Cloud Nine suppresses sun Weather Ball (none %u sun %u c9 %u)",
              (unsigned)wsn.dmg_mean, (unsigned)wss.dmg_mean,
              (unsigned)wsc9.dmg_mean);

        ws.field.weather = WEATHER_NONE;
        ws.mons[1][0].current_ability_id = 47u;
        ws.mons[0][0].current_ability_id = ABILITY_MEGASOL;
        rc = sim_damage_preview(&ws, 0, 0, 0, 1, 0, &wsms);
        check(rc == SIM_OK && wsms.dmg_mean > wsn.dmg_mean,
              "Mega Sol forces sunny Weather Ball (none %u ms %u)",
              (unsigned)wsn.dmg_mean, (unsigned)wsms.dmg_mean);

        ws.field.weather = WEATHER_SUNNY;
        ws.field.weather_turns = 5u;
        DamagePreview wsms_sun;
        rc = sim_damage_preview(&ws, 0, 0, 0, 1, 0, &wsms_sun);
        check(rc == SIM_OK && wsms_sun.dmg_mean == wsms.dmg_mean,
              "Mega Sol fastExit ignores sunny handler (ms %u, ms+sun %u)",
              (unsigned)wsms.dmg_mean, (unsigned)wsms_sun.dmg_mean);

        ws.field.weather = WEATHER_SUNNY;
        ws.mons[0][0].current_ability_id = 24u;
        ws.mons[0][0].current_item_id = ITEM_UTILITYUMBRELLA;
        rc = sim_damage_preview(&ws, 0, 0, 0, 1, 0, &wsau);
        check(rc == SIM_OK && wsau.dmg_mean == wsn.dmg_mean,
              "Attacker Utility Umbrella suppresses Weather Ball (mean %u)",
              (unsigned)wsau.dmg_mean);

        ws.mons[0][0].current_item_id = ITEM_NONE;
        ws.mons[1][0].current_item_id = ITEM_UTILITYUMBRELLA;
        rc = sim_damage_preview(&ws, 0, 0, 0, 1, 0, &wsdu);
        check(rc == SIM_OK && wsdu.dmg_mean < wss.dmg_mean &&
                  wsdu.dmg_mean > 0u,
              "Defender Utility Umbrella removes sun Fire boost (sun %u -> %u)",
              (unsigned)wss.dmg_mean, (unsigned)wsdu.dmg_mean);

        /* Cloud Nine switch-in runs WeatherChange -> Protosynthesis removed. */
        MonConfig ta_c9[TEAM_SIZE], tb_c9[TEAM_SIZE];
        memcpy(ta_c9, API_TEAM_A, sizeof(ta_c9));
        memcpy(tb_c9, API_TEAM_B, sizeof(tb_c9));
        ta_c9[0] = (MonConfig)API_MON(445u, 24u, MOVE_PROTECT, 0u, 0u, 0u);
        tb_c9[2] = (MonConfig)API_MON(334u, ABILITY_CLOUDNINE, 0u, 0u, 0u, 0u);
        BattleState c9s;
        rc = sim_reset(ta_c9, tb_c9, API_LEADS, 0x6A71Bu, &c9s);
        check(rc == SIM_OK, "Cloud Nine team reset OK (rc=%d)", rc);
        c9s.mons[0][0].current_ability_id = ABILITY_PROTOSYNTHESIS;
        c9s.field.weather = WEATHER_SUNNY;
        c9s.field.weather_turns = 5u;
        c9s.mons[0][0].volatile_flags |= VOL_PROTOSYNTHESIS;
        JointChoice cc9;
        memset(&cc9, 0, sizeof(cc9));
        for (int s2 = 0; s2 < SIDE_COUNT; s2++)
            for (int k2 = 0; k2 < 2; k2++)
                cc9.act[s2][k2].target_side = 0xFFu;
        cc9.act[1][1].kind = (uint8_t)JOINT_SWITCH;
        cc9.act[1][1].switch_team_idx = 2u;
        rc = sim_step(&c9s, &cc9, NULL);
        check(rc == 0 && (c9s.mons[0][0].volatile_flags & VOL_PROTOSYNTHESIS) == 0u &&
                  c9s.field.weather == WEATHER_SUNNY,
              "Cloud Nine switch-in suppresses weather (rc=%d flags=%llx weather=%u)",
              rc, (unsigned long long)c9s.mons[0][0].volatile_flags,
              (unsigned)c9s.field.weather);

        /* Gastric Acid on Cloud Nine runs onEnd WeatherChange -> Protosynthesis
         * becomes active in sun; Gastro on Protosynthesis removes volatile. */
        MonConfig ta_g2[TEAM_SIZE], tb_g2[TEAM_SIZE];
        memcpy(ta_g2, API_TEAM_A, sizeof(ta_g2));
        memcpy(tb_g2, API_TEAM_B, sizeof(tb_g2));
        ta_g2[0] = (MonConfig)API_MON(445u, 24u, MOVE_GASTROACID, 0u, 0u, 0u);
        ta_g2[1] = (MonConfig)API_MON(149u, 39u, 0u, 0u, 0u, 0u);
        tb_g2[0] = (MonConfig)API_MON(334u, ABILITY_CLOUDNINE, 0u, 0u, 0u, 0u);
        BattleState g2;
        rc = sim_reset(ta_g2, tb_g2, API_LEADS, 0x6A720u, &g2);
        check(rc == SIM_OK, "Gastro Cloud Nine team reset OK (rc=%d)", rc);
        g2.mons[0][1].current_ability_id = ABILITY_PROTOSYNTHESIS;
        g2.field.weather = WEATHER_SUNNY;
        g2.field.weather_turns = 5u;
        JointChoice cg2;
        memset(&cg2, 0, sizeof(cg2));
        for (int s2 = 0; s2 < SIDE_COUNT; s2++)
            for (int k2 = 0; k2 < 2; k2++)
                cg2.act[s2][k2].target_side = 0xFFu;
        cg2.act[0][0].kind = (uint8_t)JOINT_MOVE;
        cg2.act[0][0].move_slot = 0u;
        cg2.act[0][0].target_side = 1u;
        cg2.act[0][0].target_slot = 0u;
        rc = sim_step(&g2, &cg2, NULL);
        check(rc == 0 && (g2.mons[1][0].volatile_flags & VOL_GASTRO_ACID) != 0u &&
                  (g2.mons[0][1].volatile_flags & VOL_PROTOSYNTHESIS) != 0u,
              "Gastro Acid Cloud Nine onEnd WeatherChange (rc=%d flags=%llx/%llx)",
              rc, (unsigned long long)g2.mons[1][0].volatile_flags,
              (unsigned long long)g2.mons[0][1].volatile_flags);

        BattleState g3;
        rc = sim_reset(ta_g2, tb_g2, API_LEADS, 0x6A721u, &g3);
        g3.mons[1][0].current_ability_id = ABILITY_PROTOSYNTHESIS;
        g3.mons[1][0].volatile_flags |= VOL_PROTOSYNTHESIS;
        memset(&cg2, 0, sizeof(cg2));
        for (int s2 = 0; s2 < SIDE_COUNT; s2++)
            for (int k2 = 0; k2 < 2; k2++)
                cg2.act[s2][k2].target_side = 0xFFu;
        cg2.act[0][0].kind = (uint8_t)JOINT_MOVE;
        cg2.act[0][0].move_slot = 0u;
        cg2.act[0][0].target_side = 1u;
        cg2.act[0][0].target_slot = 0u;
        rc = sim_step(&g3, &cg2, NULL);
        check(rc == 0 && (g3.mons[1][0].volatile_flags & VOL_GASTRO_ACID) != 0u &&
                  (g3.mons[1][0].volatile_flags & VOL_PROTOSYNTHESIS) == 0u,
              "Gastro Acid runs Protosynthesis onEnd (flags=%llx)",
              (unsigned long long)g3.mons[1][0].volatile_flags);

        /* Cloud Nine + sandstorm residual skips Weather speedSort/Update (PRNG
         * draw parity with no-weather pass turn). */
        MonConfig ta_cs[TEAM_SIZE], tb_cs[TEAM_SIZE];
        for (int t2 = 0; t2 < TEAM_SIZE; t2++) {
            ta_cs[t2] = (MonConfig)API_MON(445u, 24u, 0u, 0u, 0u, 0u);
            tb_cs[t2] = (MonConfig)API_MON(445u, 24u, 0u, 0u, 0u, 0u);
        }
        const int leads4[4] = {0, 1, 0, 1};
        BattleState csA, csB;
        rc = sim_reset(ta_cs, tb_cs, leads4, 0x6A722u, &csA);
        sim_reset(ta_cs, tb_cs, leads4, 0x6A722u, &csB);
        csA.field.weather = WEATHER_SANDSTORM;
        csA.field.weather_turns = 5u;
        csA.mons[1][0].current_ability_id = ABILITY_CLOUDNINE;
        JointChoice cpass;
        memset(&cpass, 0, sizeof(cpass));
        for (int s2 = 0; s2 < SIDE_COUNT; s2++)
            for (int k2 = 0; k2 < 2; k2++)
                cpass.act[s2][k2].target_side = 0xFFu;
        rc = sim_step(&csA, &cpass, NULL);
        sim_step(&csB, &cpass, NULL);
        check(rc == 0 && csA.rng.gen5.x == csB.rng.gen5.x &&
                  csA.field.weather == WEATHER_SANDSTORM &&
                  csA.field.weather_turns == 4u,
              "Cloud Nine sand residual skips Weather/Update speedSorts (rng=%llx/%llx)",
              (unsigned long long)csA.rng.gen5.x,
              (unsigned long long)csB.rng.gen5.x);

        /* Gravity disables gravity-flag moves (legal mask + -3 + before-move). */
        MonConfig ta_gr[TEAM_SIZE], tb_gr[TEAM_SIZE];
        memcpy(ta_gr, API_TEAM_A, sizeof(ta_gr));
        memcpy(tb_gr, API_TEAM_B, sizeof(tb_gr));
        ta_gr[0] = (MonConfig)API_MON(445u, 24u, MOVE_HIGHJUMPKICK, MOVE_EARTHQUAKE, 0u, 0u);
        BattleState gr;
        rc = sim_reset(ta_gr, tb_gr, API_LEADS, 0x6A71Cu, &gr);
        SideActionMask gmask0, gmask1;
        rc = sim_legal_actions(&gr, 0, &gmask0);
        gr.field.gravity_turns = 5u;
        rc = sim_legal_actions(&gr, 0, &gmask1);
        check(rc == SIM_OK &&
                  (gmask0.move_mask[0] & 0x03u) == 0x03u &&
                  (gmask1.move_mask[0] & 0x03u) == 0x02u,
              "Gravity masks gravity-flag move (mask %x -> %x)",
              (unsigned)gmask0.move_mask[0], (unsigned)gmask1.move_mask[0]);
        JointChoice cgr;
        memset(&cgr, 0, sizeof(cgr));
        for (int s2 = 0; s2 < SIDE_COUNT; s2++)
            for (int k2 = 0; k2 < 2; k2++)
                cgr.act[s2][k2].target_side = 0xFFu;
        cgr.act[0][0].kind = (uint8_t)JOINT_MOVE;
        cgr.act[0][0].move_slot = 0u;
        cgr.act[0][0].target_side = 1u;
        cgr.act[0][0].target_slot = 0u;
        const BattleState gr_before = gr;
        rc = sim_step(&gr, &cgr, NULL);
        check(rc == -3 && memcmp(&gr, &gr_before, sizeof(gr)) == 0,
              "Gravity flag choice rejected (-3 rc=%d)", rc);

        /* Mid-turn Gravity used first aborts slower gravity-flag move before PP. */
        MonConfig ta_gm[TEAM_SIZE], tb_gm[TEAM_SIZE];
        memcpy(ta_gm, API_TEAM_A, sizeof(ta_gm));
        memcpy(tb_gm, API_TEAM_B, sizeof(tb_gm));
        ta_gm[0] = (MonConfig)API_MON(445u, 24u, MOVE_GRAVITY, 0u, 0u, 0u);
        ta_gm[1] = (MonConfig)API_MON(149u, 39u, MOVE_HIGHJUMPKICK, 0u, 0u, 0u);
        BattleState gm2;
        rc = sim_reset(ta_gm, tb_gm, API_LEADS, 0x6A71Du, &gm2);
        const uint8_t dpp0 = gm2.mons[0][1].pp[0];
        memset(&cgr, 0, sizeof(cgr));
        for (int s2 = 0; s2 < SIDE_COUNT; s2++)
            for (int k2 = 0; k2 < 2; k2++)
                cgr.act[s2][k2].target_side = 0xFFu;
        cgr.act[0][0].kind = (uint8_t)JOINT_MOVE;
        cgr.act[0][0].move_slot = 0u;
        cgr.act[0][1].kind = (uint8_t)JOINT_MOVE;
        cgr.act[0][1].move_slot = 0u;
        cgr.act[0][1].target_side = 1u;
        cgr.act[0][1].target_slot = 0u;
        rc = sim_step(&gm2, &cgr, NULL);
        check(rc == 0 && gm2.field.gravity_turns == 4u &&
                  gm2.mons[0][1].pp[0] == dpp0,
              "Mid-turn Gravity aborts gravity-flag move before PP (rc=%d g=%u pp %u->%u)",
              rc, (unsigned)gm2.field.gravity_turns, (unsigned)dpp0,
              (unsigned)gm2.mons[0][1].pp[0]);

        /* Pure Flying + Roost becomes Normal (Fighting 0.5x -> 2x). */
        MonConfig ta_pf[TEAM_SIZE], tb_pf[TEAM_SIZE];
        memcpy(ta_pf, API_TEAM_A, sizeof(ta_pf));
        memcpy(tb_pf, API_TEAM_B, sizeof(tb_pf));
        ta_pf[0] = (MonConfig)API_MON(445u, 24u, MOVE_CLOSECOMBAT, 0u, 0u, 0u);
        tb_pf[0] = (MonConfig)API_MON(143u, 47u, 0u, 0u, 0u, 0u);
        BattleState pf;
        rc = sim_reset(ta_pf, tb_pf, API_LEADS, 0x6A71Eu, &pf);
        check(rc == SIM_OK, "Pure Flying Roost team reset OK (rc=%d)", rc);
        pf.mons[1][0].current_types[0] = TYPE_FLYING;
        pf.mons[1][0].current_types[1] = TYPE_NONE;
        DamagePreview pfb, pfr;
        rc = sim_damage_preview(&pf, 0, 0, 0, 1, 0, &pfb);
        pf.mons[1][0].volatile_flags |= VOL_ROOST;
        rc = sim_damage_preview(&pf, 0, 0, 0, 1, 0, &pfr);
        check(rc == SIM_OK && pfb.dmg_mean > 0u && pfr.dmg_mean > 0u &&
                  pfr.dmg_mean >= pfb.dmg_mean * 2u,
              "Pure Flying Roost treated as Normal (Fighting %u -> %u)",
              (unsigned)pfb.dmg_mean, (unsigned)pfr.dmg_mean);

        /* onFoeTryMove: target-all non-exception move (Sunny Day) not blocked
         * by Armor Tail even with Prankster priority +1. */
        MonConfig ta_ar[TEAM_SIZE], tb_ar[TEAM_SIZE];
        memcpy(ta_ar, API_TEAM_A, sizeof(ta_ar));
        memcpy(tb_ar, API_TEAM_B, sizeof(tb_ar));
        ta_ar[0] = (MonConfig)API_MON(445u, 24u, MOVE_SUNNYDAY, 0u, 0u, 0u);
        tb_ar[0] = (MonConfig)API_MON(143u, 47u, 0u, 0u, 0u, 0u);
        BattleState ar;
        rc = sim_reset(ta_ar, tb_ar, API_LEADS, 0x6A71Fu, &ar);
        check(rc == SIM_OK, "Armor Tail team reset OK (rc=%d)", rc);
        ar.mons[0][0].current_ability_id = ABILITY_PRANKSTER;
        ar.mons[1][0].current_ability_id = ABILITY_ARMORTAIL;
        memset(&cgr, 0, sizeof(cgr));
        for (int s2 = 0; s2 < SIDE_COUNT; s2++)
            for (int k2 = 0; k2 < 2; k2++)
                cgr.act[s2][k2].target_side = 0xFFu;
        cgr.act[0][0].kind = (uint8_t)JOINT_MOVE;
        cgr.act[0][0].move_slot = 0u;
        rc = sim_step(&ar, &cgr, NULL);
        check(rc == 0 && ar.field.weather == WEATHER_SUNNY,
              "Armor Tail allows target-all non-exception Sunny Day (rc=%d weather=%u)",
              rc, (unsigned)ar.field.weather);
    }

    /* ------------------------------------------------------------------ */
    section("7f. C2 Encore / Disable / Taunt");
    /* ------------------------------------------------------------------ */
    {
        MonConfig ta_c2[TEAM_SIZE], tb_c2[TEAM_SIZE];
        memcpy(ta_c2, API_TEAM_A, sizeof(ta_c2));
        memcpy(tb_c2, API_TEAM_B, sizeof(tb_c2));
        ta_c2[0] = (MonConfig)API_MON(445u, 24u, MOVE_TAUNT, MOVE_DISABLE, 0u, 0u);
        ta_c2[1] = (MonConfig)API_MON(149u, 39u, 0u, 0u, 0u, 0u);
        tb_c2[0] = (MonConfig)API_MON(143u, 47u, MOVE_SWORDSDANCE, MOVE_BODYSLAM, 0u, 0u);
        JointChoice c2c;
        /* Taunt: faster Garchomp taunts Protect-choosing Snorlax; Protect aborts
         * before PP, mask disables status, expires after 2 residual ticks. */
        BattleState tn;
        rc = sim_reset(ta_c2, tb_c2, API_LEADS, 0x6A730u, &tn);
        check(rc == SIM_OK, "C2 Taunt team reset OK (rc=%d)", rc);
        const uint8_t tn_pp0 = tn.mons[1][0].pp[0];
        memset(&c2c, 0, sizeof(c2c));
        for (int s2 = 0; s2 < SIDE_COUNT; s2++)
            for (int k2 = 0; k2 < 2; k2++)
                c2c.act[s2][k2].target_side = 0xFFu;
        c2c.act[0][0].kind = (uint8_t)JOINT_MOVE;
        c2c.act[0][0].move_slot = 0u;
        c2c.act[0][0].target_side = 1u;
        c2c.act[0][0].target_slot = 0u;
        c2c.act[1][0].kind = (uint8_t)JOINT_MOVE;
        c2c.act[1][0].move_slot = 0u; /* Swords Dance (status, prio 0) */
        rc = sim_step(&tn, &c2c, NULL);
        check(rc == 0 && (tn.mons[1][0].volatile_flags & VOL_TAUNT) != 0u &&
                  tn.mons[1][0].vol.taunt_turns == 2u &&
                  tn.mons[1][0].pp[0] == tn_pp0 &&
                  tn.mons[1][0].boosts[0] == 0,
              "Taunt aborts status move before PP (rc=%d taunt=%u pp %u->%u atk=%d)",
              rc, (unsigned)tn.mons[1][0].vol.taunt_turns, (unsigned)tn_pp0,
              (unsigned)tn.mons[1][0].pp[0], (int)tn.mons[1][0].boosts[0]);
        SideActionMask tnm;
        rc = sim_legal_actions(&tn, 1, &tnm);
        check(rc == SIM_OK && (tnm.move_mask[0] & 0x03u) == 0x02u,
              "Taunt masks status move (mask=%x)", (unsigned)tnm.move_mask[0]);
        memset(&c2c, 0, sizeof(c2c));
        for (int s2 = 0; s2 < SIDE_COUNT; s2++)
            for (int k2 = 0; k2 < 2; k2++)
                c2c.act[s2][k2].target_side = 0xFFu;
        c2c.act[1][0].kind = (uint8_t)JOINT_MOVE;
        c2c.act[1][0].move_slot = 0u; /* Protect */
        const BattleState tn_before = tn;
        rc = sim_step(&tn, &c2c, NULL);
        check(rc == -3 && memcmp(&tn, &tn_before, sizeof(tn)) == 0,
              "Taunt hard-sent status rejected (-3 rc=%d)", rc);
        memset(&c2c, 0, sizeof(c2c));
        for (int s2 = 0; s2 < SIDE_COUNT; s2++)
            for (int k2 = 0; k2 < 2; k2++)
                c2c.act[s2][k2].target_side = 0xFFu;
        rc = sim_step(&tn, &c2c, NULL);
        check(rc == 0 && tn.mons[1][0].vol.taunt_turns == 1u, "Taunt ticks 2->1");
        rc = sim_step(&tn, &c2c, NULL);
        rc = sim_legal_actions(&tn, 1, &tnm);
        check(rc == SIM_OK && (tn.mons[1][0].volatile_flags & VOL_TAUNT) == 0u &&
                  (tnm.move_mask[0] & 0x03u) == 0x03u,
              "Taunt expires (flags=%llx mask=%x)",
              (unsigned long long)tn.mons[1][0].volatile_flags,
              (unsigned)tnm.move_mask[0]);

        /* Disable: T1 Snorlax uses Body Slam; T2 Garchomp disables it while
         * Snorlax queued Body Slam -> before-move abort (no PP, no damage). */
        BattleState ds;
        rc = sim_reset(ta_c2, tb_c2, API_LEADS, 0x6A731u, &ds);
        memset(&c2c, 0, sizeof(c2c));
        for (int s2 = 0; s2 < SIDE_COUNT; s2++)
            for (int k2 = 0; k2 < 2; k2++)
                c2c.act[s2][k2].target_side = 0xFFu;
        c2c.act[1][0].kind = (uint8_t)JOINT_MOVE;
        c2c.act[1][0].move_slot = 1u; /* Body Slam */
        c2c.act[1][0].target_side = 0u;
        c2c.act[1][0].target_slot = 0u;
        rc = sim_step(&ds, &c2c, NULL);
        const uint16_t ghp0 = ds.mons[0][0].hp;
        const uint8_t bspp0 = ds.mons[1][0].pp[1];
        memset(&c2c, 0, sizeof(c2c));
        for (int s2 = 0; s2 < SIDE_COUNT; s2++)
            for (int k2 = 0; k2 < 2; k2++)
                c2c.act[s2][k2].target_side = 0xFFu;
        c2c.act[0][0].kind = (uint8_t)JOINT_MOVE;
        c2c.act[0][0].move_slot = 1u; /* Disable */
        c2c.act[0][0].target_side = 1u;
        c2c.act[0][0].target_slot = 0u;
        c2c.act[1][0].kind = (uint8_t)JOINT_MOVE;
        c2c.act[1][0].move_slot = 1u; /* Body Slam */
        c2c.act[1][0].target_side = 0u;
        c2c.act[1][0].target_slot = 0u;
        rc = sim_step(&ds, &c2c, NULL);
        check(rc == 0 && (ds.mons[1][0].volatile_flags & VOL_DISABLE) != 0u &&
                  ((ds.mons[1][0].vol.disable_info >> 4) & 3u) == 1u &&
                  (ds.mons[1][0].vol.disable_info & 7u) == 3u &&
                  ds.mons[1][0].pp[1] == bspp0 && ds.mons[0][0].hp == ghp0,
              "Disable aborts queued move before PP (rc=%d info=%x pp %u->%u hp %u/%u)",
              rc, (unsigned)ds.mons[1][0].vol.disable_info, (unsigned)bspp0,
              (unsigned)ds.mons[1][0].pp[1], (unsigned)ghp0,
              (unsigned)ds.mons[0][0].hp);
        SideActionMask dsm;
        rc = sim_legal_actions(&ds, 1, &dsm);
        check(rc == SIM_OK && (dsm.move_mask[0] & 0x03u) == 0x01u,
              "Disable masks Body Slam slot (mask=%x)", (unsigned)dsm.move_mask[0]);
        memset(&c2c, 0, sizeof(c2c));
        for (int s2 = 0; s2 < SIDE_COUNT; s2++)
            for (int k2 = 0; k2 < 2; k2++)
                c2c.act[s2][k2].target_side = 0xFFu;
        c2c.act[1][0].kind = (uint8_t)JOINT_MOVE;
        c2c.act[1][0].move_slot = 1u; /* disabled Body Slam */
        c2c.act[1][0].target_side = 0u;
        c2c.act[1][0].target_slot = 0u;
        const BattleState ds_before = ds;
        rc = sim_step(&ds, &c2c, NULL);
        check(rc == -3 && memcmp(&ds, &ds_before, sizeof(ds)) == 0,
              "Disable hard-sent move rejected (-3 rc=%d)", rc);
        memset(&c2c, 0, sizeof(c2c));
        for (int s2 = 0; s2 < SIDE_COUNT; s2++)
            for (int k2 = 0; k2 < 2; k2++)
                c2c.act[s2][k2].target_side = 0xFFu;
        for (int k2 = 0; k2 < 3; k2++) rc = sim_step(&ds, &c2c, NULL);
        rc = sim_legal_actions(&ds, 1, &dsm);
        check(rc == SIM_OK && (ds.mons[1][0].volatile_flags & VOL_DISABLE) == 0u &&
                  (dsm.move_mask[0] & 0x03u) == 0x03u,
              "Disable expires (flags=%llx mask=%x)",
              (unsigned long long)ds.mons[1][0].volatile_flags,
              (unsigned)dsm.move_mask[0]);

        /* Encore: T1 Snorlax Body Slam; T2 Garchomp Encores while Snorlax
         * chose Protect -> OverrideAction executes Body Slam (PP on body slam,
         * not Protect; last_move stays Body Slam); mask forces Body Slam. */
        MonConfig ta_en[TEAM_SIZE];
        memcpy(ta_en, ta_c2, sizeof(ta_en));
        ta_en[0] = (MonConfig)API_MON(445u, 24u, MOVE_ENCORE, MOVE_DISABLE, 0u, 0u);
        BattleState en;
        rc = sim_reset(ta_en, tb_c2, API_LEADS, 0x6A732u, &en);
        check(rc == SIM_OK, "C2 Encore team reset OK (rc=%d)", rc);
        memset(&c2c, 0, sizeof(c2c));
        for (int s2 = 0; s2 < SIDE_COUNT; s2++)
            for (int k2 = 0; k2 < 2; k2++)
                c2c.act[s2][k2].target_side = 0xFFu;
        c2c.act[1][0].kind = (uint8_t)JOINT_MOVE;
        c2c.act[1][0].move_slot = 1u; /* Body Slam */
        c2c.act[1][0].target_side = 0u;
        c2c.act[1][0].target_slot = 0u;
        rc = sim_step(&en, &c2c, NULL);
        const uint8_t en_prot_pp = en.mons[1][0].pp[0];
        const uint8_t en_bs_pp = en.mons[1][0].pp[1];
        memset(&c2c, 0, sizeof(c2c));
        for (int s2 = 0; s2 < SIDE_COUNT; s2++)
            for (int k2 = 0; k2 < 2; k2++)
                c2c.act[s2][k2].target_side = 0xFFu;
        c2c.act[0][0].kind = (uint8_t)JOINT_MOVE;
        c2c.act[0][0].move_slot = 0u; /* Encore */
        c2c.act[0][0].target_side = 1u;
        c2c.act[0][0].target_slot = 0u;
        c2c.act[1][0].kind = (uint8_t)JOINT_MOVE;
        c2c.act[1][0].move_slot = 0u; /* Swords Dance (overridden) */
        rc = sim_step(&en, &c2c, NULL);
        check(rc == 0 && (en.mons[1][0].volatile_flags & VOL_ENCORE) != 0u &&
                  ((en.mons[1][0].vol.encore_info >> 4) & 3u) == 1u &&
                  (en.mons[1][0].vol.encore_info & 7u) == 2u &&
                  en.mons[1][0].vol.last_move_id == MOVE_BODYSLAM &&
                  en.mons[1][0].pp[0] == en_prot_pp &&
                  en.mons[1][0].pp[1] == (uint8_t)(en_bs_pp - 1u),
              "Encore overrides action to last move (rc=%d info=%x lm=%u pp %u/%u -> %u/%u)",
              rc, (unsigned)en.mons[1][0].vol.encore_info,
              (unsigned)en.mons[1][0].vol.last_move_id,
              (unsigned)en_prot_pp, (unsigned)en_bs_pp,
              (unsigned)en.mons[1][0].pp[0], (unsigned)en.mons[1][0].pp[1]);
        SideActionMask enm;
        rc = sim_legal_actions(&en, 1, &enm);
        check(rc == SIM_OK && (enm.move_mask[0] & 0x03u) == 0x02u,
              "Encore masks other moves (mask=%x)", (unsigned)enm.move_mask[0]);
        memset(&c2c, 0, sizeof(c2c));
        for (int s2 = 0; s2 < SIDE_COUNT; s2++)
            for (int k2 = 0; k2 < 2; k2++)
                c2c.act[s2][k2].target_side = 0xFFu;
        c2c.act[1][0].kind = (uint8_t)JOINT_MOVE;
        c2c.act[1][0].move_slot = 0u; /* Protect blocked by Encore request */
        const BattleState en_before = en;
        rc = sim_step(&en, &c2c, NULL);
        check(rc == -3 && memcmp(&en, &en_before, sizeof(en)) == 0,
              "Encore hard-sent other move rejected (-3 rc=%d)", rc);
        memset(&c2c, 0, sizeof(c2c));
        for (int s2 = 0; s2 < SIDE_COUNT; s2++)
            for (int k2 = 0; k2 < 2; k2++)
                c2c.act[s2][k2].target_side = 0xFFu;
        rc = sim_step(&en, &c2c, NULL);
        rc = sim_step(&en, &c2c, NULL);
        rc = sim_legal_actions(&en, 1, &enm);
        check(rc == SIM_OK && (en.mons[1][0].volatile_flags & VOL_ENCORE) == 0u &&
                  (enm.move_mask[0] & 0x03u) == 0x03u,
              "Encore expires (flags=%llx mask=%x)",
              (unsigned long long)en.mons[1][0].volatile_flags,
              (unsigned)enm.move_mask[0]);

        /* B2 Mental Herb: Taunt/Disable/Encore cleared & item consumed on Update. */
        MonConfig tb_mh[TEAM_SIZE];
        memcpy(tb_mh, tb_c2, sizeof(tb_mh));
        tb_mh[0] = (MonConfig)API_MON(143u, 47u, MOVE_SWORDSDANCE, MOVE_BODYSLAM, 0u, 0u);
        tb_mh[0].item_id = ITEM_MENTALHERB;
        BattleState mh1;
        rc = sim_reset(ta_c2, tb_mh, API_LEADS, 0x6A733u, &mh1);
        memset(&c2c, 0, sizeof(c2c));
        for (int s2 = 0; s2 < SIDE_COUNT; s2++)
            for (int k2 = 0; k2 < 2; k2++)
                c2c.act[s2][k2].target_side = 0xFFu;
        c2c.act[0][0].kind = (uint8_t)JOINT_MOVE;
        c2c.act[0][0].move_slot = 0u; /* Taunt */
        c2c.act[0][0].target_side = 1u;
        c2c.act[0][0].target_slot = 0u;
        c2c.act[1][0].kind = (uint8_t)JOINT_MOVE;
        c2c.act[1][0].move_slot = 0u; /* Swords Dance */
        rc = sim_step(&mh1, &c2c, NULL);
        check(rc == 0 && mh1.mons[1][0].current_item_id == ITEM_NONE &&
                  (mh1.mons[1][0].volatile_flags & VOL_TAUNT) == 0u &&
                  mh1.mons[1][0].vol.taunt_turns == 0u &&
                  mh1.mons[1][0].boosts[0] == 2,
              "Mental Herb clears Taunt and lets status move act (rc=%d item=%u atk=%d)",
              rc, (unsigned)mh1.mons[1][0].current_item_id,
              (int)mh1.mons[1][0].boosts[0]);

        BattleState mh2;
        rc = sim_reset(ta_c2, tb_mh, API_LEADS, 0x6A734u, &mh2);
        memset(&c2c, 0, sizeof(c2c));
        for (int s2 = 0; s2 < SIDE_COUNT; s2++)
            for (int k2 = 0; k2 < 2; k2++)
                c2c.act[s2][k2].target_side = 0xFFu;
        c2c.act[1][0].kind = (uint8_t)JOINT_MOVE;
        c2c.act[1][0].move_slot = 1u; /* Body Slam */
        c2c.act[1][0].target_side = 0u;
        c2c.act[1][0].target_slot = 0u;
        sim_step(&mh2, &c2c, NULL);
        memset(&c2c, 0, sizeof(c2c));
        for (int s2 = 0; s2 < SIDE_COUNT; s2++)
            for (int k2 = 0; k2 < 2; k2++)
                c2c.act[s2][k2].target_side = 0xFFu;
        c2c.act[0][0].kind = (uint8_t)JOINT_MOVE;
        c2c.act[0][0].move_slot = 1u; /* Disable */
        c2c.act[0][0].target_side = 1u;
        c2c.act[0][0].target_slot = 0u;
        c2c.act[1][0].kind = (uint8_t)JOINT_MOVE;
        c2c.act[1][0].move_slot = 0u; /* Swords Dance */
        rc = sim_step(&mh2, &c2c, NULL);
        check(rc == 0 && mh2.mons[1][0].current_item_id == ITEM_NONE &&
                  (mh2.mons[1][0].volatile_flags & VOL_DISABLE) == 0u &&
                  mh2.mons[1][0].vol.disable_info == 0u &&
                  mh2.mons[1][0].boosts[0] == 2,
              "Mental Herb clears Disable and lets status move act (rc=%d item=%u atk=%d)",
              rc, (unsigned)mh2.mons[1][0].current_item_id,
              (int)mh2.mons[1][0].boosts[0]);

        MonConfig ta_eh[TEAM_SIZE];
        memcpy(ta_eh, ta_en, sizeof(ta_eh));
        BattleState mh3;
        rc = sim_reset(ta_eh, tb_mh, API_LEADS, 0x6A735u, &mh3);
        memset(&c2c, 0, sizeof(c2c));
        for (int s2 = 0; s2 < SIDE_COUNT; s2++)
            for (int k2 = 0; k2 < 2; k2++)
                c2c.act[s2][k2].target_side = 0xFFu;
        c2c.act[1][0].kind = (uint8_t)JOINT_MOVE;
        c2c.act[1][0].move_slot = 1u; /* Body Slam */
        c2c.act[1][0].target_side = 0u;
        c2c.act[1][0].target_slot = 0u;
        sim_step(&mh3, &c2c, NULL);
        const uint8_t mh3_bs = mh3.mons[1][0].pp[1];
        memset(&c2c, 0, sizeof(c2c));
        for (int s2 = 0; s2 < SIDE_COUNT; s2++)
            for (int k2 = 0; k2 < 2; k2++)
                c2c.act[s2][k2].target_side = 0xFFu;
        c2c.act[0][0].kind = (uint8_t)JOINT_MOVE;
        c2c.act[0][0].move_slot = 0u; /* Encore */
        c2c.act[0][0].target_side = 1u;
        c2c.act[0][0].target_slot = 0u;
        c2c.act[1][0].kind = (uint8_t)JOINT_MOVE;
        c2c.act[1][0].move_slot = 0u; /* Swords Dance */
        rc = sim_step(&mh3, &c2c, NULL);
        check(rc == 0 && mh3.mons[1][0].current_item_id == ITEM_NONE &&
                  (mh3.mons[1][0].volatile_flags & VOL_ENCORE) == 0u &&
                  mh3.mons[1][0].boosts[0] == 2 &&
                  mh3.mons[1][0].pp[1] == mh3_bs,
              "Mental Herb skips Encore changeAction and clears Encore (rc=%d item=%u atk=%d pp=%u)",
              rc, (unsigned)mh3.mons[1][0].current_item_id,
              (int)mh3.mons[1][0].boosts[0], (unsigned)mh3.mons[1][0].pp[1]);

        /* B1 Champions Encore changeAction reorders queued action by new move
         * priority: Snorlax queued Swords Dance is changed to Quick Attack (+1)
         * so it strikes before slower-but-faster-than-Snorlax Dragonite KOs it. */
        MonConfig ta_cq[TEAM_SIZE], tb_cq[TEAM_SIZE];
        memcpy(ta_cq, API_TEAM_A, sizeof(ta_cq));
        memcpy(tb_cq, API_TEAM_B, sizeof(tb_cq));
        ta_cq[0] = (MonConfig)API_MON(445u, 24u, MOVE_ENCORE, 0u, 0u, 0u);
        ta_cq[1] = (MonConfig)API_MON(149u, 39u, MOVE_BODYSLAM, 0u, 0u, 0u);
        tb_cq[0] = (MonConfig)API_MON(143u, 47u, MOVE_SWORDSDANCE, MOVE_QUICKATTACK, 0u, 0u);
        BattleState cq;
        rc = sim_reset(ta_cq, tb_cq, API_LEADS, 0x6A736u, &cq);
        check(rc == SIM_OK, "C2 Encore changeAction team reset OK (rc=%d)", rc);
        memset(&c2c, 0, sizeof(c2c));
        for (int s2 = 0; s2 < SIDE_COUNT; s2++)
            for (int k2 = 0; k2 < 2; k2++)
                c2c.act[s2][k2].target_side = 0xFFu;
        c2c.act[1][0].kind = (uint8_t)JOINT_MOVE;
        c2c.act[1][0].move_slot = 1u; /* Quick Attack */
        c2c.act[1][0].target_side = 0u;
        c2c.act[1][0].target_slot = 0u;
        rc = sim_step(&cq, &c2c, NULL);
        const uint8_t cq_qa_pp = cq.mons[1][0].pp[1];
        const uint8_t cq_sd_pp = cq.mons[1][0].pp[0];
        cq.mons[1][0].hp = 1u;
        memset(&c2c, 0, sizeof(c2c));
        for (int s2 = 0; s2 < SIDE_COUNT; s2++)
            for (int k2 = 0; k2 < 2; k2++)
                c2c.act[s2][k2].target_side = 0xFFu;
        c2c.act[0][0].kind = (uint8_t)JOINT_MOVE;
        c2c.act[0][0].move_slot = 0u; /* Encore */
        c2c.act[0][0].target_side = 1u;
        c2c.act[0][0].target_slot = 0u;
        c2c.act[1][0].kind = (uint8_t)JOINT_MOVE;
        c2c.act[1][0].move_slot = 0u; /* Swords Dance -> changed Quick Attack */
        c2c.act[0][1].kind = (uint8_t)JOINT_MOVE;
        c2c.act[0][1].move_slot = 0u; /* Dragonite Body Slam */
        c2c.act[0][1].target_side = 1u;
        c2c.act[0][1].target_slot = 0u;
        rc = sim_step(&cq, &c2c, NULL);
        check(rc == 0 &&
                  (cq.mons[1][0].volatile_flags & MON_PERM_FAINTED) != 0u &&
                  cq.mons[1][0].pp[1] == (uint8_t)(cq_qa_pp - 1u) &&
                  cq.mons[1][0].pp[0] == cq_sd_pp,
              "Encore changeAction uses encored move priority + PP (rc=%d pp %u/%u -> %u/%u faint=%d)",
              rc, (unsigned)cq_qa_pp, (unsigned)cq_sd_pp,
              (unsigned)cq.mons[1][0].pp[1], (unsigned)cq.mons[1][0].pp[0],
              (cq.mons[1][0].volatile_flags & MON_PERM_FAINTED) != 0u);
    }

    /* ------------------------------------------------------------------ */
    section("7g. C3 Illusion");
    /* ------------------------------------------------------------------ */
    {
        MonConfig ta_i[TEAM_SIZE], tb_i[TEAM_SIZE];
        memcpy(ta_i, API_TEAM_A, sizeof(ta_i));
        memcpy(tb_i, API_TEAM_B, sizeof(tb_i));
        ta_i[0] = (MonConfig)API_MON(571u, ABILITY_ILLUSION, MOVE_PROTECT, 0u, 0u, 0u);
        tb_i[0] = (MonConfig)API_MON(143u, 47u, MOVE_BODYSLAM, 0u, 0u, 0u);
        BattleState il;
        rc = sim_reset(ta_i, tb_i, API_LEADS, 0x6A740u, &il);
        check(rc == SIM_OK, "C3 Illusion team reset OK (rc=%d)", rc);
        check(mon_illusion_target(&il, 0, &il.mons[0][0]) == 5,
              "Illusion copies last non-fainted teammate (t=%d)",
              mon_illusion_target(&il, 0, &il.mons[0][0]));
        EncodedObservation o_foe, o_ally;
        rc = sim_encode_observation(&il, 1u, 1u, NULL, &o_foe);
        rc = sim_encode_observation(&il, 0u, 1u, NULL, &o_ally);
        const int32_t* f0 = &o_foe.ids[OBS_MON_IDS * TEAM_SIZE];
        const int32_t* a0 = &o_ally.ids[0];
        check(rc == SIM_OK && f0[0] == 142 && f0[2] == 46 &&
                  f0[15] == (int32_t)il.mons[0][5].current_types[0] &&
                  f0[16] == (int32_t)il.mons[0][5].current_types[1] &&
                  a0[0] == 571 && a0[2] == 149,
              "Illusion encode: foe sees fake species/type/ability, ally true (foe %d/%d ally %d/%d)",
              (int)f0[0], (int)f0[2], (int)a0[0], (int)a0[2]);

        JointChoice cil;
        memset(&cil, 0, sizeof(cil));
        for (int s2 = 0; s2 < SIDE_COUNT; s2++)
            for (int k2 = 0; k2 < 2; k2++)
                cil.act[s2][k2].target_side = 0xFFu;
        cil.act[1][0].kind = (uint8_t)JOINT_MOVE;
        cil.act[1][0].move_slot = 0u; /* Body Slam */
        cil.act[1][0].target_side = 0u;
        cil.act[1][0].target_slot = 0u;
        rc = sim_step(&il, &cil, NULL);
        rc = sim_encode_observation(&il, 1u, 1u, NULL, &o_foe);
        f0 = &o_foe.ids[OBS_MON_IDS * TEAM_SIZE];
        check(rc == SIM_OK &&
                  (il.mons[0][0].volatile_flags & MON_PERM_ILLUSION_BROKEN) != 0u &&
                  il.mons[0][0].vol.locked_move_slot == 0xFFu &&
                  f0[0] == 571 && f0[2] == 149 &&
                  f0[15] == (int32_t)TYPE_DARK,
              "Damaging hit breaks Illusion -> true species (flags=%llx ids %d/%d/%d)",
              (unsigned long long)il.mons[0][0].volatile_flags,
              (int)f0[0], (int)f0[2], (int)f0[15]);

        /* Transform fails when target has active Illusion. */
        MonConfig ta_tr[TEAM_SIZE], tb_tr[TEAM_SIZE];
        memcpy(ta_tr, API_TEAM_A, sizeof(ta_tr));
        memcpy(tb_tr, API_TEAM_B, sizeof(tb_tr));
        ta_tr[0] = (MonConfig)API_MON(132u, 7u, MOVE_TRANSFORM, 0u, 0u, 0u);
        tb_tr[0] = (MonConfig)API_MON(571u, ABILITY_ILLUSION, 0u, 0u, 0u, 0u);
        BattleState tr;
        rc = sim_reset(ta_tr, tb_tr, API_LEADS, 0x6A741u, &tr);
        check(rc == SIM_OK && mon_illusion_target(&tr, 1, &tr.mons[1][0]) == 5,
              "Illusion Transform setup OK (rc=%d target=%d)", rc,
              mon_illusion_target(&tr, 1, &tr.mons[1][0]));
        memset(&cil, 0, sizeof(cil));
        for (int s2 = 0; s2 < SIDE_COUNT; s2++)
            for (int k2 = 0; k2 < 2; k2++)
                cil.act[s2][k2].target_side = 0xFFu;
        cil.act[0][0].kind = (uint8_t)JOINT_MOVE;
        cil.act[0][0].move_slot = 0u; /* Transform */
        cil.act[0][0].target_side = 1u;
        cil.act[0][0].target_slot = 0u;
        rc = sim_step(&tr, &cil, NULL);
        check(rc == 0 && tr.mons[0][0].transformed == 0u,
              "Transform rejected vs Illusion target (rc=%d transformed=%u)",
              rc, (unsigned)tr.mons[0][0].transformed);

        /* Gastro Acid ends Illusion (ability onEnd). */
        MonConfig ta_g[TEAM_SIZE], tb_g[TEAM_SIZE];
        memcpy(ta_g, API_TEAM_A, sizeof(ta_g));
        memcpy(tb_g, API_TEAM_B, sizeof(tb_g));
        ta_g[0] = (MonConfig)API_MON(445u, 24u, MOVE_GASTROACID, 0u, 0u, 0u);
        tb_g[0] = (MonConfig)API_MON(571u, ABILITY_ILLUSION, 0u, 0u, 0u, 0u);
        BattleState ga3;
        rc = sim_reset(ta_g, tb_g, API_LEADS, 0x6A742u, &ga3);
        memset(&cil, 0, sizeof(cil));
        for (int s2 = 0; s2 < SIDE_COUNT; s2++)
            for (int k2 = 0; k2 < 2; k2++)
                cil.act[s2][k2].target_side = 0xFFu;
        cil.act[0][0].kind = (uint8_t)JOINT_MOVE;
        cil.act[0][0].move_slot = 0u; /* Gastro Acid */
        cil.act[0][0].target_side = 1u;
        cil.act[0][0].target_slot = 0u;
        rc = sim_step(&ga3, &cil, NULL);
        check(rc == 0 && (ga3.mons[1][0].volatile_flags & VOL_GASTRO_ACID) != 0u &&
                  (ga3.mons[1][0].volatile_flags & MON_PERM_ILLUSION_BROKEN) != 0u &&
                  ga3.mons[1][0].vol.locked_move_slot == 0xFFu,
              "Gastro Acid ends Illusion (flags=%llx)",
              (unsigned long long)ga3.mons[1][0].volatile_flags);

        /* Switch out clears Illusion state. */
        BattleState il2;
        rc = sim_reset(ta_i, tb_i, API_LEADS, 0x6A743u, &il2);
        memset(&cil, 0, sizeof(cil));
        for (int s2 = 0; s2 < SIDE_COUNT; s2++)
            for (int k2 = 0; k2 < 2; k2++)
                cil.act[s2][k2].target_side = 0xFFu;
        cil.act[0][0].kind = (uint8_t)JOINT_SWITCH;
        cil.act[0][0].switch_team_idx = 2u;
        rc = sim_step(&il2, &cil, NULL);
        check(rc == 0 && il2.mons[0][0].vol.locked_move_slot == 0xFFu &&
                  mon_illusion_target(&il2, 0, &il2.mons[0][0]) == -1,
              "Switch out clears Illusion (rc=%d slot=%u)", rc,
              (unsigned)il2.mons[0][0].vol.locked_move_slot);

        /* B1: never-switched-in bench Zoroark encodes true species, not target 0. */
        MonConfig ta_bz[TEAM_SIZE];
        memcpy(ta_bz, API_TEAM_A, sizeof(ta_bz));
        ta_bz[2] = (MonConfig)API_MON(571u, ABILITY_ILLUSION, 0u, 0u, 0u, 0u);
        BattleState bz;
        rc = sim_reset(ta_bz, API_TEAM_B, API_LEADS, 0x6A744u, &bz);
        EncodedObservation o_bz;
        sim_encode_observation(&bz, 1u, 1u, NULL, &o_bz);
        const int32_t* bz2 = &o_bz.ids[OBS_MON_IDS * (TEAM_SIZE + 2)];
        check(rc == SIM_OK && mon_illusion_target(&bz, 0, &bz.mons[0][2]) == -1 &&
                  bz2[0] == 571 && bz2[2] == 149 &&
                  bz2[15] == (int32_t)TYPE_DARK,
              "Bench Illusion mon encodes true species (ids %d/%d/%d)",
              (int)bz2[0], (int)bz2[2], (int)bz2[15]);

        /* B1: Transform copies broken Illusion ability without creating illusion. */
        MonConfig ta_tb[TEAM_SIZE], tb_tb[TEAM_SIZE];
        memcpy(ta_tb, API_TEAM_A, sizeof(ta_tb));
        memcpy(tb_tb, API_TEAM_B, sizeof(tb_tb));
        ta_tb[0] = (MonConfig)API_MON(132u, 7u, MOVE_TRANSFORM, 0u, 0u, 0u);
        ta_tb[1] = (MonConfig)API_MON(445u, 24u, MOVE_BODYSLAM, 0u, 0u, 0u);
        tb_tb[0] = (MonConfig)API_MON(571u, ABILITY_ILLUSION, 0u, 0u, 0u, 0u);
        BattleState tbx;
        rc = sim_reset(ta_tb, tb_tb, API_LEADS, 0x6A745u, &tbx);
        check(rc == SIM_OK, "Transform-copy Illusion reset OK (rc=%d)", rc);
        memset(&cil, 0, sizeof(cil));
        for (int s2 = 0; s2 < SIDE_COUNT; s2++)
            for (int k2 = 0; k2 < 2; k2++)
                cil.act[s2][k2].target_side = 0xFFu;
        cil.act[0][0].kind = (uint8_t)JOINT_MOVE;
        cil.act[0][0].move_slot = 0u; /* Transform */
        cil.act[0][0].target_side = 1u;
        cil.act[0][0].target_slot = 0u;
        cil.act[0][1].kind = (uint8_t)JOINT_MOVE;
        cil.act[0][1].move_slot = 0u; /* Body Slam breaks Illusion */
        cil.act[0][1].target_side = 1u;
        cil.act[0][1].target_slot = 0u;
        rc = sim_step(&tbx, &cil, NULL);
        EncodedObservation o_tb;
        sim_encode_observation(&tbx, 1u, 1u, NULL, &o_tb);
        const int32_t* tb0 = &o_tb.ids[OBS_MON_IDS * TEAM_SIZE];
        check(rc == 0 && tbx.mons[0][0].transformed == 1u &&
                  tbx.mons[0][0].current_ability_id == ABILITY_ILLUSION &&
                  tbx.mons[0][0].vol.locked_move_slot == 0xFFu &&
                  mon_illusion_target(&tbx, 0, &tbx.mons[0][0]) == -1 &&
                  tb0[0] == 571 && tb0[2] == 149 &&
                  tb0[15] == (int32_t)TYPE_DARK,
              "Transform copies Illusion ability without illusion (rc=%d tr=%u ab=%u slot=%u ids %d/%d/%d)",
              rc, (unsigned)tbx.mons[0][0].transformed,
              (unsigned)tbx.mons[0][0].current_ability_id,
              (unsigned)tbx.mons[0][0].vol.locked_move_slot,
              (int)tb0[0], (int)tb0[2], (int)tb0[15]);
    }

    /* ------------------------------------------------------------------ */
    section("7h. C4 Commander");
    /* ------------------------------------------------------------------ */
    {
        MonConfig ta_cm[TEAM_SIZE], tb_cm[TEAM_SIZE];
        memcpy(ta_cm, API_TEAM_A, sizeof(ta_cm));
        memcpy(tb_cm, API_TEAM_B, sizeof(tb_cm));
        ta_cm[0] = (MonConfig)API_MON(978u, ABILITY_COMMANDER, MOVE_PROTECT, 0u, 0u, 0u);
        ta_cm[1] = (MonConfig)API_MON(977u, 109u, MOVE_BODYSLAM, MOVE_PROTECT, 0u, 0u);
        tb_cm[0] = (MonConfig)API_MON(445u, 24u, MOVE_EARTHQUAKE, MOVE_BODYSLAM, 0u, 0u);
        BattleState cm;
        rc = sim_reset(ta_cm, tb_cm, API_LEADS, 0x6A750u, &cm);
        check(rc == SIM_OK, "C4 Commander team reset OK (rc=%d)", rc);
        const MonState* tsu = &cm.mons[0][0];
        const MonState* ddz = &cm.mons[0][1];
        check((tsu->volatile_flags & VOL_COMMANDER_ACTIVE) != 0u &&
                  (tsu->volatile_flags & VOL_TRAPPED) != 0u &&
                  (ddz->vol.cud_chew_berry_arg & 0x01u) != 0u &&
                  (ddz->volatile_flags & VOL_TRAPPED) != 0u &&
                  ddz->boosts[0] == 2 && ddz->boosts[2] == 2 &&
                  ddz->boosts[4] == 2 && ddz->boosts[1] == 2 &&
                  ddz->boosts[3] == 2,
              "Commander pair +2 boosts/trapped at start (tsu=%llx ddz=%llx b=%d,%d,%d,%d,%d)",
              (unsigned long long)tsu->volatile_flags,
              (unsigned long long)ddz->volatile_flags,
              (int)ddz->boosts[0], (int)ddz->boosts[2],
              (int)ddz->boosts[4], (int)ddz->boosts[1], (int)ddz->boosts[3]);

        SideActionMask cmm;
        rc = sim_legal_actions(&cm, 0, &cmm);
        check(rc == SIM_OK &&
                  cmm.move_mask[0] == 0u && cmm.switch_mask[0] == 0u &&
                  (cmm.tera_mask & 0x01u) == 0u &&
                  cmm.move_mask[1] == 0x03u && cmm.switch_mask[1] == 0u,
              "Commander request: commanding pass-only, commanded trapped (m0=%x/m1=%x s0=%x/s1=%x tera=%x)",
              (unsigned)cmm.move_mask[0], (unsigned)cmm.move_mask[1],
              (unsigned)cmm.switch_mask[0], (unsigned)cmm.switch_mask[1],
              (unsigned)cmm.tera_mask);

        /* Targeted Body Slam into commanding Tatsugiri retargets to Dondozo. */
        const uint16_t tsu_hp0 = cm.mons[0][0].hp;
        const uint16_t ddz_bs0 = cm.mons[0][1].hp;
        JointChoice cmc;
        memset(&cmc, 0, sizeof(cmc));
        for (int s2 = 0; s2 < SIDE_COUNT; s2++)
            for (int k2 = 0; k2 < 2; k2++)
                cmc.act[s2][k2].target_side = 0xFFu;
        cmc.act[1][0].kind = (uint8_t)JOINT_MOVE;
        cmc.act[1][0].move_slot = 1u; /* Body Slam */
        cmc.act[1][0].target_side = 0u;
        cmc.act[1][0].target_slot = 0u;
        rc = sim_step(&cm, &cmc, NULL);
        check(rc == 0 && cm.mons[0][0].hp == tsu_hp0 &&
                  cm.mons[0][1].hp < ddz_bs0,
              "Body Slam targeting commanding retargets Dondozo (tsu %u->%u ddz %u->%u rc=%d)",
              (unsigned)tsu_hp0, (unsigned)cm.mons[0][0].hp,
              (unsigned)ddz_bs0, (unsigned)cm.mons[0][1].hp, rc);

        /* Spread Earthquake hits commanded Dondozo but not commanding Tatsugiri. */
        const uint16_t tsu_hp1 = cm.mons[0][0].hp;
        const uint16_t ddz_hp0 = cm.mons[0][1].hp;
        memset(&cmc, 0, sizeof(cmc));
        for (int s2 = 0; s2 < SIDE_COUNT; s2++)
            for (int k2 = 0; k2 < 2; k2++)
                cmc.act[s2][k2].target_side = 0xFFu;
        cmc.act[1][0].kind = (uint8_t)JOINT_MOVE;
        cmc.act[1][0].move_slot = 0u; /* Earthquake */
        rc = sim_step(&cm, &cmc, NULL);
        check(rc == 0 && cm.mons[0][0].hp == tsu_hp1 &&
                  cm.mons[0][1].hp < ddz_hp0,
              "Spread EQ hits Dondozo not commanding (tsu %u/%u ddz %u->%u rc=%d)",
              (unsigned)tsu_hp1, (unsigned)cm.mons[0][0].hp,
              (unsigned)ddz_hp0, (unsigned)cm.mons[0][1].hp, rc);

        /* Dondozo fainted -> next Update removes Tatsugiri commanding. */
        cm.mons[0][1].hp = 1u;
        memset(&cmc, 0, sizeof(cmc));
        for (int s2 = 0; s2 < SIDE_COUNT; s2++)
            for (int k2 = 0; k2 < 2; k2++)
                cmc.act[s2][k2].target_side = 0xFFu;
        cmc.act[1][0].kind = (uint8_t)JOINT_MOVE;
        cmc.act[1][0].move_slot = 0u; /* Earthquake */
        rc = sim_step(&cm, &cmc, NULL);
        SideActionMask cmm2;
        sim_legal_actions(&cm, 0, &cmm2);
        check(rc == 0 &&
                  (cm.mons[0][1].volatile_flags & MON_PERM_FAINTED) != 0u &&
                  (cm.mons[0][0].volatile_flags & VOL_COMMANDER_ACTIVE) == 0u &&
                  (cm.mons[0][0].volatile_flags & VOL_TRAPPED) == 0u &&
                  (cmm2.move_mask[0] & 0x01u) != 0u,
              "Dondozo faint ends Tatsugiri commanding (flags=%llx mask0=%x rc=%d)",
              (unsigned long long)cm.mons[0][0].volatile_flags,
              (unsigned)cmm2.move_mask[0], rc);

        /* Mid-turn Dondozo switch-in pairs, boosts, and cancels Tatsugiri move. */
        MonConfig ta_sw[TEAM_SIZE], tb_sw[TEAM_SIZE];
        memcpy(ta_sw, API_TEAM_A, sizeof(ta_sw));
        memcpy(tb_sw, API_TEAM_B, sizeof(tb_sw));
        ta_sw[0] = (MonConfig)API_MON(978u, ABILITY_COMMANDER, MOVE_PROTECT, 0u, 0u, 0u);
        ta_sw[1] = (MonConfig)API_MON(149u, 39u, 0u, 0u, 0u, 0u);
        ta_sw[2] = (MonConfig)API_MON(977u, 109u, MOVE_BODYSLAM, 0u, 0u, 0u);
        BattleState sw;
        rc = sim_reset(ta_sw, tb_sw, API_LEADS, 0x6A751u, &sw);
        const uint8_t sw_pp = sw.mons[0][0].pp[0];
        memset(&cmc, 0, sizeof(cmc));
        for (int s2 = 0; s2 < SIDE_COUNT; s2++)
            for (int k2 = 0; k2 < 2; k2++)
                cmc.act[s2][k2].target_side = 0xFFu;
        cmc.act[0][0].kind = (uint8_t)JOINT_MOVE;
        cmc.act[0][0].move_slot = 0u; /* Protect chosen before commanding */
        cmc.act[0][1].kind = (uint8_t)JOINT_SWITCH;
        cmc.act[0][1].switch_team_idx = 2u;
        rc = sim_step(&sw, &cmc, NULL);
        check(rc == 0 &&
                  (sw.mons[0][0].volatile_flags & VOL_COMMANDER_ACTIVE) != 0u &&
                  sw.mons[0][0].pp[0] == sw_pp &&
                  (sw.mons[0][0].volatile_flags & VOL_PROTECT) == 0u &&
                  sw.mons[0][2].boosts[0] == 2,
              "Mid-turn Dondozo switch-in pairs and cancels Tatsugiri action (rc=%d pp %u->%u atk=%d)",
              rc, (unsigned)sw_pp, (unsigned)sw.mons[0][0].pp[0],
              (int)sw.mons[0][2].boosts[0]);

        /* B3: Imposter Ditto copying Tatsugiri does not pair with own Dondozo. */
        MonConfig ta_im[TEAM_SIZE], tb_im[TEAM_SIZE];
        memcpy(ta_im, API_TEAM_A, sizeof(ta_im));
        memcpy(tb_im, API_TEAM_B, sizeof(tb_im));
        ta_im[0] = (MonConfig)API_MON(132u, ABILITY_IMPOSTER, 0u, 0u, 0u, 0u);
        ta_im[1] = (MonConfig)API_MON(977u, 109u, MOVE_BODYSLAM, 0u, 0u, 0u);
        tb_im[0] = (MonConfig)API_MON(445u, 24u, 0u, 0u, 0u, 0u);
        tb_im[1] = (MonConfig)API_MON(978u, ABILITY_COMMANDER, 0u, 0u, 0u, 0u);
        BattleState im;
        rc = sim_reset(ta_im, tb_im, API_LEADS, 0x6A752u, &im);
        check(rc == SIM_OK && im.mons[0][0].transformed == 1u &&
                  (im.mons[0][0].volatile_flags & VOL_COMMANDER_ACTIVE) == 0u &&
                  (im.mons[0][1].volatile_flags &
                   (VOL_COMMANDER_ACTIVE | VOL_TRAPPED)) == 0u &&
                  (im.mons[0][1].vol.cud_chew_berry_arg & 0x01u) == 0u &&
                  im.mons[0][1].boosts[0] == 0,
              "Imposter-copied Tatsugiri does not command own Dondozo (rc=%d tr=%u tsu=%llx ddz=%llx b=%d)",
              rc, (unsigned)im.mons[0][0].transformed,
              (unsigned long long)im.mons[0][0].volatile_flags,
              (unsigned long long)im.mons[0][1].volatile_flags,
              (int)im.mons[0][1].boosts[0]);
    }

    /* ------------------------------------------------------------------ */
    section("7i. C5 Neutralizing Gas");
    /* ------------------------------------------------------------------ */
    {
        MonConfig ta_ng[TEAM_SIZE], tb_ng[TEAM_SIZE];
        memcpy(ta_ng, API_TEAM_A, sizeof(ta_ng));
        memcpy(tb_ng, API_TEAM_B, sizeof(tb_ng));
        ta_ng[0] = (MonConfig)API_MON(445u, 24u, MOVE_ICEBEAM, 0u, 0u, 0u);
        ta_ng[1] = (MonConfig)API_MON(149u, 39u, 0u, 0u, 0u, 0u);
        tb_ng[0] = (MonConfig)API_MON(143u, 47u, 0u, 0u, 0u, 0u);
        BattleState ng;
        rc = sim_reset(ta_ng, tb_ng, API_LEADS, 0x6A760u, &ng);
        check(rc == SIM_OK, "C5 NG team reset OK (rc=%d)", rc);
        DamagePreview ng_base, ng_on, ng_shield;
        rc = sim_damage_preview(&ng, 0, 0, 0, 1, 0, &ng_base);
        ng.mons[0][1].current_ability_id = ABILITY_NEUTRALIZINGGAS;
        rc = sim_damage_preview(&ng, 0, 0, 0, 1, 0, &ng_on);
        ng.mons[1][0].current_item_id = ITEM_ABILITYSHIELD;
        rc = sim_damage_preview(&ng, 0, 0, 0, 1, 0, &ng_shield);
        check(rc == SIM_OK && ng_base.dmg_mean > 0u &&
                  ng_on.dmg_mean >= ng_base.dmg_mean * 3u / 2u &&
                  ng_shield.dmg_mean == ng_base.dmg_mean,
              "NG suppresses Thick Fat; Ability Shield blocks suppression (base %u ng %u shield %u)",
              (unsigned)ng_base.dmg_mean, (unsigned)ng_on.dmg_mean,
              (unsigned)ng_shield.dmg_mean);

        /* NG switch-in (priority 2) suppresses later Intimidate; NG switch-out
         * onEnd restarts active Intimidate sorted by speed. */
        MonConfig ta_s[TEAM_SIZE], tb_s[TEAM_SIZE];
        memcpy(ta_s, API_TEAM_A, sizeof(ta_s));
        memcpy(tb_s, API_TEAM_B, sizeof(tb_s));
        ta_s[1] = (MonConfig)API_MON(149u, 39u, 0u, 0u, 0u, 0u);
        ta_s[2] = (MonConfig)API_MON(143u, 47u, 0u, 0u, 0u, 0u);
        tb_s[2] = (MonConfig)API_MON(130u, 22u, 0u, 0u, 0u, 0u); /* Intimidate */
        BattleState ngs;
        rc = sim_reset(ta_s, tb_s, API_LEADS, 0x6A761u, &ngs);
        check(rc == SIM_OK, "C5 NG restart team reset OK (rc=%d)", rc);
        ngs.mons[0][2].current_ability_id = ABILITY_NEUTRALIZINGGAS;
        JointChoice cng;
        memset(&cng, 0, sizeof(cng));
        for (int s2 = 0; s2 < SIDE_COUNT; s2++)
            for (int k2 = 0; k2 < 2; k2++)
                cng.act[s2][k2].target_side = 0xFFu;
        cng.act[0][1].kind = (uint8_t)JOINT_SWITCH;
        cng.act[0][1].switch_team_idx = 2u;
        rc = sim_step(&ngs, &cng, NULL);
        memset(&cng, 0, sizeof(cng));
        for (int s2 = 0; s2 < SIDE_COUNT; s2++)
            for (int k2 = 0; k2 < 2; k2++)
                cng.act[s2][k2].target_side = 0xFFu;
        cng.act[1][1].kind = (uint8_t)JOINT_SWITCH;
        cng.act[1][1].switch_team_idx = 2u;
        rc = sim_step(&ngs, &cng, NULL);
        check(rc == 0 &&
                  (ngs.mons[0][0].volatile_flags & VOL_COMMANDER_ACTIVE) == 0u &&
                  ngs.mons[0][0].boosts[0] == 0,
              "NG active suppresses Gyarados Intimidate (rc=%d atk=%d)",
              rc, (int)ngs.mons[0][0].boosts[0]);
        memset(&cng, 0, sizeof(cng));
        for (int s2 = 0; s2 < SIDE_COUNT; s2++)
            for (int k2 = 0; k2 < 2; k2++)
                cng.act[s2][k2].target_side = 0xFFu;
        cng.act[0][1].kind = (uint8_t)JOINT_SWITCH;
        cng.act[0][1].switch_team_idx = 1u;
        rc = sim_step(&ngs, &cng, NULL);
        check(rc == 0 && ngs.mons[0][0].boosts[0] == -1 &&
                  ngs.mons[0][1].boosts[0] == 0,
              "NG onEnd restarts Intimidate (rc=%d garchomp_atk=%d new_atk=%d)",
              rc, (int)ngs.mons[0][0].boosts[0],
              (int)ngs.mons[0][1].boosts[0]);

        /* NG switch-in ends active Illusion. */
        MonConfig ta_il[TEAM_SIZE], tb_il[TEAM_SIZE];
        memcpy(ta_il, API_TEAM_A, sizeof(ta_il));
        memcpy(tb_il, API_TEAM_B, sizeof(tb_il));
        ta_il[1] = (MonConfig)API_MON(149u, 39u, 0u, 0u, 0u, 0u);
        ta_il[2] = (MonConfig)API_MON(143u, 47u, 0u, 0u, 0u, 0u);
        tb_il[0] = (MonConfig)API_MON(571u, ABILITY_ILLUSION, 0u, 0u, 0u, 0u);
        BattleState ngi;
        rc = sim_reset(ta_il, tb_il, API_LEADS, 0x6A762u, &ngi);
        ngi.mons[0][2].current_ability_id = ABILITY_NEUTRALIZINGGAS;
        const int pre_ill = mon_illusion_target(&ngi, 1, &ngi.mons[1][0]);
        memset(&cng, 0, sizeof(cng));
        for (int s2 = 0; s2 < SIDE_COUNT; s2++)
            for (int k2 = 0; k2 < 2; k2++)
                cng.act[s2][k2].target_side = 0xFFu;
        cng.act[0][1].kind = (uint8_t)JOINT_SWITCH;
        cng.act[0][1].switch_team_idx = 2u;
        rc = sim_step(&ngi, &cng, NULL);
        check(rc == 0 && pre_ill == 5 &&
                  (ngi.mons[1][0].volatile_flags & MON_PERM_ILLUSION_BROKEN) != 0u &&
                  ngi.mons[1][0].vol.locked_move_slot == 0xFFu &&
                  mon_illusion_target(&ngi, 1, &ngi.mons[1][0]) == -1,
              "NG switch-in ends Illusion (rc=%d pre=%d flags=%llx)",
              rc, pre_ill,
              (unsigned long long)ngi.mons[1][0].volatile_flags);

        /* C5 B4：同回合 EQ 擊倒 NG 時，pending-faint NG 仍抑制 Weak Armor
         * （hp 已 0 但尚未 resolveFaints，不得提前解除 NG）。 */
        {
            MonConfig ta[TEAM_SIZE], tb[TEAM_SIZE];
            memcpy(ta, API_TEAM_A, sizeof(ta));
            memcpy(tb, API_TEAM_B, sizeof(tb));
            ta[0] = (MonConfig)API_MON(445u, 24u, 89u, 0u, 0u, 0u);  /* EQ */
            ta[1] = (MonConfig)API_MON(149u, 39u, 0u, 0u, 0u, 0u);
            tb[0] = (MonConfig)API_MON(143u, 0u, 0u, 0u, 0u, 0u);
            tb[1] = (MonConfig)API_MON(143u, 0u, 0u, 0u, 0u, 0u);
            BattleState stb4;
            rc = sim_reset(ta, tb, API_LEADS, 0x6A763u, &stb4);
            stb4.mons[1][0].current_ability_id = ABILITY_NEUTRALIZINGGAS;
            stb4.mons[1][1].current_ability_id = ABILITY_WEAKARMOR;
            stb4.mons[1][0].hp = 1u;
            JointChoice cb4;
            memset(&cb4, 0, sizeof(cb4));
            for (int s2 = 0; s2 < SIDE_COUNT; s2++)
                for (int k2 = 0; k2 < 2; k2++)
                    cb4.act[s2][k2].target_side = 0xFFu;
            cb4.act[0][0].kind = (uint8_t)JOINT_MOVE;
            cb4.act[0][0].move_slot = 0u;
            rc = sim_step(&stb4, &cb4, NULL);
            check(rc == 0 &&
                      (stb4.mons[1][0].volatile_flags & MON_PERM_FAINTED) != 0u &&
                      stb4.mons[1][1].boosts[1] == 0 &&
                      stb4.mons[1][1].boosts[4] == 0,
                  "NG pending-faint still suppresses Weak Armor on same spread hit (rc=%d weak_flags=%llx def=%d spe=%d)",
                  rc,
                  (unsigned long long)stb4.mons[1][1].volatile_flags,
                  (int)stb4.mons[1][1].boosts[1],
                  (int)stb4.mons[1][1].boosts[4]);
        }

        /* C5 B3：EQ 同回合擊倒 NG 與 Intimidate 持有者，pending-faint teammate
         * 仍參與 NG onEnd 的 Start 重啟（Showdown getAllActive 只排除 fainted）。 */
        {
            MonConfig ta[TEAM_SIZE], tb[TEAM_SIZE];
            memcpy(ta, API_TEAM_A, sizeof(ta));
            memcpy(tb, API_TEAM_B, sizeof(tb));
            ta[0] = (MonConfig)API_MON(445u, 24u, 89u, 0u, 0u, 0u);
            ta[1] = (MonConfig)API_MON(142u, 46u, 0u, 0u, 0u, 0u);  /* Flying, Pressure */
            tb[0] = (MonConfig)API_MON(143u, 0u, 0u, 0u, 0u, 0u);
            tb[1] = (MonConfig)API_MON(143u, 0u, 0u, 0u, 0u, 0u);
            BattleState stb3;
            rc = sim_reset(ta, tb, API_LEADS, 0x6A764u, &stb3);
            stb3.mons[1][0].current_ability_id = ABILITY_NEUTRALIZINGGAS;
            stb3.mons[1][1].current_ability_id = 22u;   /* Intimidate */
            stb3.mons[1][0].hp = 1u;
            stb3.mons[1][1].hp = 1u;
            JointChoice cb3;
            memset(&cb3, 0, sizeof(cb3));
            for (int s2 = 0; s2 < SIDE_COUNT; s2++)
                for (int k2 = 0; k2 < 2; k2++)
                    cb3.act[s2][k2].target_side = 0xFFu;
            cb3.act[0][0].kind = (uint8_t)JOINT_MOVE;
            cb3.act[0][0].move_slot = 0u;
            rc = sim_step(&stb3, &cb3, NULL);
            check(rc == 0 &&
                      (stb3.mons[1][0].volatile_flags & MON_PERM_FAINTED) != 0u &&
                      (stb3.mons[1][1].volatile_flags & MON_PERM_FAINTED) != 0u &&
                      stb3.mons[0][0].boosts[0] == -1 &&
                      stb3.mons[0][1].boosts[0] == -1,
                  "NG onEnd restarts pending-faint Intimidate (rc=%d boosts=%d/%d)",
                  rc, (int)stb3.mons[0][0].boosts[0],
                  (int)stb3.mons[0][1].boosts[0]);
        }

        /* C5 B1：NG onEnd 重啟 Commander 時傳入佇列 → 取消 Tatsugiri 當回合
         * 已排定招式（Protec PP 不扣；Dondozo 照常行動）。 */
        {
            MonConfig ta[TEAM_SIZE], tb[TEAM_SIZE];
            memcpy(ta, API_TEAM_A, sizeof(ta));
            memcpy(tb, API_TEAM_B, sizeof(tb));
            ta[0] = (MonConfig)API_MON(977u, 0u, MOVE_PROTECT, 0u, 0u, 0u);
            ta[1] = (MonConfig)API_MON(978u, 0u, MOVE_PROTECT, 0u, 0u, 0u);
            tb[0] = (MonConfig)API_MON(1000u, 283u, MOVE_PROTECT, 0u, 0u, 0u);
            tb[1] = (MonConfig)API_MON(143u, 0u, MOVE_PROTECT, 0u, 0u, 0u);
            tb[2] = (MonConfig)API_MON(1019u, 0u, MOVE_PROTECT, 0u, 0u, 0u);
            BattleState stb1;
            rc = sim_reset(ta, tb, API_LEADS, 0x6A765u, &stb1);
            stb1.mons[0][1].current_ability_id = ABILITY_COMMANDER;
            stb1.mons[1][1].current_ability_id = ABILITY_NEUTRALIZINGGAS;
            const uint8_t tpp_before = stb1.mons[0][1].pp[0];
            const uint8_t dpp_before = stb1.mons[0][0].pp[0];
            JointChoice cb1;
            memset(&cb1, 0, sizeof(cb1));
            for (int s2 = 0; s2 < SIDE_COUNT; s2++)
                for (int k2 = 0; k2 < 2; k2++)
                    cb1.act[s2][k2].target_side = 0xFFu;
            cb1.act[0][0].kind = (uint8_t)JOINT_MOVE;
            cb1.act[0][0].move_slot = 0u;
            cb1.act[0][1].kind = (uint8_t)JOINT_MOVE;
            cb1.act[0][1].move_slot = 0u;
            cb1.act[1][0].kind = (uint8_t)JOINT_MOVE;
            cb1.act[1][0].move_slot = 0u;
            cb1.act[1][1].kind = (uint8_t)JOINT_SWITCH;
            cb1.act[1][1].switch_team_idx = 2u;
            rc = sim_step(&stb1, &cb1, NULL);
            check(rc == 0 &&
                      (stb1.mons[0][1].volatile_flags & VOL_COMMANDER_ACTIVE) != 0u &&
                      stb1.mons[0][0].boosts[0] == 2 &&
                      stb1.mons[0][1].pp[0] == tpp_before &&
                      stb1.mons[0][0].pp[0] + 1u == dpp_before,
                  "NG onEnd restart Commander cancels queued Tatsugiri move (rc=%d cmd=%llx ddz_atk=%d tpp=%u/%u dpp=%u/%u)",
                  rc,
                  (unsigned long long)stb1.mons[0][1].volatile_flags,
                  (int)stb1.mons[0][0].boosts[0],
                  (unsigned)stb1.mons[0][1].pp[0], (unsigned)tpp_before,
                  (unsigned)stb1.mons[0][0].pp[0], (unsigned)dpp_before);
        }

        /* C5 B2：Trace 以原始 ability 篩選/複製（Gastro Acid 抑制的 Intimidate
         * 仍可被複製）；另一對手 Commander(notrace) 排除。 */
        {
            MonConfig ta[TEAM_SIZE], tb[TEAM_SIZE];
            memcpy(ta, API_TEAM_A, sizeof(ta));
            memcpy(tb, API_TEAM_B, sizeof(tb));
            ta[0] = (MonConfig)API_MON(445u, ABILITY_COMMANDER, 0u, 0u, 0u, 0u);
            ta[1] = (MonConfig)API_MON(130u, 22u, 0u, 0u, 0u, 0u);
            tb[0] = (MonConfig)API_MON(143u, 47u, 0u, 0u, 0u, 0u);
            tb[1] = (MonConfig)API_MON(143u, 47u, 0u, 0u, 0u, 0u);
            tb[2] = (MonConfig)API_MON(1000u, ABILITY_TRACE, 0u, 0u, 0u, 0u);
            BattleState stb2;
            rc = sim_reset(ta, tb, API_LEADS, 0x6A766u, &stb2);
            stb2.mons[0][1].volatile_flags |= VOL_GASTRO_ACID;
            JointChoice cb2;
            memset(&cb2, 0, sizeof(cb2));
            for (int s2 = 0; s2 < SIDE_COUNT; s2++)
                for (int k2 = 0; k2 < 2; k2++)
                    cb2.act[s2][k2].target_side = 0xFFu;
            cb2.act[1][1].kind = (uint8_t)JOINT_SWITCH;
            cb2.act[1][1].switch_team_idx = 2u;
            rc = sim_step(&stb2, &cb2, NULL);
            check(rc == 0 &&
                      stb2.mons[1][2].current_ability_id == 22u &&
                      stb2.mons[0][0].boosts[0] == -1 &&
                      stb2.mons[0][1].boosts[0] == -1,
                  "Trace copies raw Gastro-suppressed Intimidate (rc=%d ab=%u boosts=%d/%d)",
                  rc, (unsigned)stb2.mons[1][2].current_ability_id,
                  (int)stb2.mons[0][0].boosts[0],
                  (int)stb2.mons[0][1].boosts[0]);
        }

        /* C5 B5：Trace 無初始候選時 seek 保留，Update 重試成功（raw 篩選）。 */
        {
            MonConfig ta[TEAM_SIZE], tb[TEAM_SIZE];
            memcpy(ta, API_TEAM_A, sizeof(ta));
            memcpy(tb, API_TEAM_B, sizeof(tb));
            ta[0] = (MonConfig)API_MON(1000u, ABILITY_TRACE, 0u, 0u, 0u, 0u);
            ta[1] = (MonConfig)API_MON(1019u, 0u, 0u, 0u, 0u, 0u);
            tb[0] = (MonConfig)API_MON(143u, ABILITY_COMMANDER, 0u, 0u, 0u, 0u);
            tb[1] = (MonConfig)API_MON(130u, ABILITY_COMMANDER, 0u, 0u, 0u, 0u);
            tb[2] = (MonConfig)API_MON(445u, ABILITY_ROUGHSKIN, 0u, 0u, 0u, 0u);
            BattleState stb5;
            rc = sim_reset(ta, tb, API_LEADS, 0x6A767u, &stb5);
            const uint16_t pre_ab = stb5.mons[0][0].current_ability_id;
            JointChoice cb5;
            memset(&cb5, 0, sizeof(cb5));
            for (int s2 = 0; s2 < SIDE_COUNT; s2++)
                for (int k2 = 0; k2 < 2; k2++)
                    cb5.act[s2][k2].target_side = 0xFFu;
            cb5.act[1][1].kind = (uint8_t)JOINT_SWITCH;
            cb5.act[1][1].switch_team_idx = 2u;
            rc = sim_step(&stb5, &cb5, NULL);
            check(rc == 0 && pre_ab == ABILITY_TRACE &&
                      stb5.mons[0][0].current_ability_id == ABILITY_ROUGHSKIN,
                  "Trace onUpdate retry picks new foe Rough Skin (rc=%d ab=%u->%u)",
                  rc, (unsigned)pre_ab,
                  (unsigned)stb5.mons[0][0].current_ability_id);
        }
    }

    /* ------------------------------------------------------------------ */
    section("8. shutdown 後拒用與可重 init");
    /* ------------------------------------------------------------------ */
    sim_shutdown();
    check(sim_db() == NULL && sim_ruleset_active() == 0, "shutdown 清空 handle");
    rc = sim_reset(API_TEAM_A, API_TEAM_B, API_LEADS, 1u, &st);
    check(rc == SIM_ERR_NOT_INIT, "shutdown 後 reset → -100，實得 %d", rc);
    check(sim_step(&st, &ch, NULL) == SIM_ERR_NOT_INIT,
          "shutdown 後 step → -100");
    check(sim_legal_actions(&st, 0, &ma) == SIM_ERR_NOT_INIT,
          "shutdown 後 legal_actions → -100");
    rc = sim_rollout_batch(API_TEAM_A, API_TEAM_B, API_LEADS, 1u, 8, 300, r4);
    check(rc == SIM_ERR_NOT_INIT, "shutdown 後 rollout → -100，實得 %d", rc);
    rc = sim_init(db_path, ruleset_path);
    check(rc == SIM_OK, "再 init 可用（0）");
    rc = sim_reset(API_TEAM_A, API_TEAM_B, API_LEADS, 1u, &st);
    check(rc == SIM_OK, "再 init 後 reset 可用（0）");
    sim_shutdown();

    printf("\n結果：PASS=%d FAIL=%d\n", g_pass, g_fail);
    return (g_fail == 0) ? 0 : 1;
}
