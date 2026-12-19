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
     * choice 序列，僅引擎新機制改變狀態）。 */
    uint32_t agg256 = 0x811C9DC5u;
    {
        const uint8_t* p = (const uint8_t*)r1;
        for (size_t i = 0; i < sizeof(r1); i++) {
            agg256 ^= (uint32_t)p[i];
            agg256 *= 0x01000193u;
        }
    }
    printf("  [FINGERPRINT] rollout 256 場聚合指紋 = %08x\n", agg256);
    check(agg256 == 0x6B9D425Eu,
          "rollout 256 場聚合指紋釘死（M3e batch 2 重釘；實得 %08x）", agg256);

    rc = sim_legal_actions(&st, 2, &ma);
    check(rc == SIM_ERR_ARGS, "side 界外 → -6，實得 %d", rc);
    rc = sim_legal_actions(NULL, 0, &ma);
    check(rc == SIM_ERR_ARGS, "state NULL → -6，實得 %d", rc);

    /* ------------------------------------------------------------------ */
    section("6. shutdown 後拒用與可重 init");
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
