/*
 * api.c — 對外 C API 實作（M4-a）
 *
 * 職責：
 *   1. staticdb / ruleset 全域 handle 生命週期（唯一持有可變全域之翻譯單元；
 *      init 後唯讀共享，OpenMP 各執行緒安全平行讀取）。
 *   2. sim_reset：開局構建（test_turn.c case_build_and_run 構建法之正式化——
 *      cfg 複製 + mon_init_from_config + active_slots + gen5_seed →
 *      battle_start（lead SwitchIn 事件/特性/場地道具/Update/endTurn）；
 *      Showdown battle ctor 實測口徑，M3d-1/M3e）。入口全面驗證（lessons-coding-c §5）：
 *      species 不在 staticdb 之成員直接拒絕（mon_init 對未知 species 靜默
 *      return，stats/hp 全零——放行即隱炸彈）。
 *   3. sim_step / sim_replace_*：turn.h 引擎直通 façade。
 *   4. sim_rollout_batch：OpenMP 平行隨機合法對局。確定性三柱：
 *      場 i 之 gen5 種子 = splitmix64(base_seed ^ GOLDEN*(i+1))；策略骰用
 *      獨立 PCG32（gen5 串流不被策略污染）；每場私有 BattleState（純值、
 *      無內部指標，state.h 設計要點）。1T 與 NT 結果逐 byte 一致。
 *
 * 編譯注意：本檔必須以 -fopenmp 編譯（make test / dll）； sanitize-trap 模式
 * 無 -fopenmp —— #pragma omp 以 _OPENMP 守衛（-Wall 下未知 pragma 即 -Werror
 * 錯誤），該模式序列執行、邏輯等價。
 */
#include "api.h"

#include <stdio.h>
#include <stdlib.h>
#include <string.h>

#include "registry_ids.h"
#include "effects.h"

/* ------------------------------------------------------------------------- */
/* 全域 handle（init 後唯讀）                                                   */
/* ------------------------------------------------------------------------- */

static StaticDB    g_db;
static int         g_inited  = 0;
static RulesetMask g_mask;
static int         g_mask_on = 0;

/* ------------------------------------------------------------------------- */
/* 種子衍生（splitmix64；決定性）                                              */
/* ------------------------------------------------------------------------- */

static uint64_t splitmix64(uint64_t* state) {
    uint64_t z = (*state += 0x9E3779B97F4A7C15ULL);
    z = (z ^ (z >> 30)) * 0xBF58476D1CE4E5B9ULL;
    z = (z ^ (z >> 27)) * 0x94D049BB133111EBULL;
    return z ^ (z >> 31);
}

void sim_seed_words(uint64_t seed, uint32_t out_words[4]) {
    if (out_words == NULL) return;   /* 複驗 N2：與其他公共入口同級防禦 */
    uint64_t s = seed;
    const uint64_t a = splitmix64(&s);
    out_words[0] = (uint32_t)(a & 0xFFFFu);
    out_words[1] = (uint32_t)((a >> 16) & 0xFFFFu);
    out_words[2] = (uint32_t)((a >> 32) & 0xFFFFu);
    out_words[3] = (uint32_t)((a >> 48) & 0xFFFFu);
}

/* FNV-1a 32（終局全狀態指紋；memset 建構 → padding bytes 恆零，跨平台一致）。 */
static uint32_t fnv1a32(const void* data, size_t len) {
    const uint8_t* p = (const uint8_t*)data;
    uint32_t h = 0x811C9DC5u;
    for (size_t i = 0; i < len; i++) {
        h ^= (uint32_t)p[i];
        h *= 0x01000193u;
    }
    return h;
}

/* ------------------------------------------------------------------------- */
/* 生命週期                                                                    */
/* ------------------------------------------------------------------------- */

int sim_init(const char* static_db_path, const char* ruleset_bin_path) {
    if (g_inited) return SIM_ERR_ALREADY;
    if (static_db_path == NULL) return SIM_ERR_ARGS;
    memset(&g_db, 0, sizeof(g_db));
    const int rc = staticdb_load(static_db_path, &g_db);
    if (rc != STATICDB_OK) return rc;   /* STATICDB_ERR_* 直通（-1..-6） */
    g_inited = 1;
    g_mask_on = 0;
    if (ruleset_bin_path != NULL) {
        FILE* f = fopen(ruleset_bin_path, "rb");
        if (f == NULL) {
            sim_shutdown();
            return SIM_ERR_RULESET;
        }
        RulesetMask mask;
        memset(&mask, 0, sizeof(mask));
        const size_t got = fread(&mask, 1, sizeof(mask), f);
        fclose(f);
        if (got != sizeof(mask)) {
            sim_shutdown();
            return SIM_ERR_RULESET;
        }
        g_mask = mask;
        g_mask_on = 1;
    }
    return SIM_OK;
}

void sim_shutdown(void) {
    if (g_inited) staticdb_free(&g_db);
    memset(&g_db, 0, sizeof(g_db));
    memset(&g_mask, 0, sizeof(g_mask));
    g_inited = 0;
    g_mask_on = 0;
}

const StaticDB* sim_db(void) {
    return g_inited ? &g_db : NULL;
}

int sim_ruleset_active(void) {
    return g_mask_on;
}

/* ------------------------------------------------------------------------- */
/* 構建與驗證                                                                  */
/* ------------------------------------------------------------------------- */

/* 全隊驗證：species 存在於 staticdb +（mask 載入時）ruleset_is_legal_mon。 */
static int validate_team(const MonConfig team[TEAM_SIZE]) {
    for (int t = 0; t < TEAM_SIZE; t++) {
        const MonConfig* cfg = &team[t];
        if (cfg->species_id == SPECIES_NONE) continue;
        if (staticdb_get_species(&g_db, cfg->species_id, cfg->forme_id) == NULL) {
            return SIM_ERR_ILLEGAL;
        }
        if (g_mask_on && !ruleset_is_legal_mon(&g_mask, cfg)) {
            return SIM_ERR_ILLEGAL;
        }
    }
    return SIM_OK;
}

/* leads 驗證（sim_reset 與 rollout 共用）。 */
static int validate_leads(const MonConfig team_a[TEAM_SIZE],
                          const MonConfig team_b[TEAM_SIZE],
                          const int leads[4]) {
    for (int i = 0; i < 4; i++) {
        const int li = leads[i];
        if (li < 0 || li >= TEAM_SIZE) return SIM_ERR_LEAD_RANGE;
        const MonConfig* team = (i < 2) ? team_a : team_b;
        if (team[li].species_id == SPECIES_NONE) return SIM_ERR_LEAD_EMPTY;
    }
    if (leads[0] == leads[1] || leads[2] == leads[3]) return SIM_ERR_LEAD_DUP;
    return SIM_OK;
}

/* 構建核心（參數已驗證）：case_build_and_run 構建法之正式化。 */
static int reset_core(const MonConfig team_a[TEAM_SIZE],
                      const MonConfig team_b[TEAM_SIZE],
                      const int leads[4], const uint32_t words[4],
                      BattleState* out) {
    memset(out, 0, sizeof(*out));
    for (int side = 0; side < SIDE_COUNT; side++) {
        const MonConfig* team = (side == 0) ? team_a : team_b;
        for (int t = 0; t < TEAM_SIZE; t++) {
            if (team[t].species_id == SPECIES_NONE) continue;
            out->mons[side][t].cfg = team[t];
            mon_init_from_config(&out->mons[side][t], &g_db);
        }
    }
    out->active_slots[0][0] = (int8_t)leads[0];
    out->active_slots[0][1] = (int8_t)leads[1];
    out->active_slots[1][0] = (int8_t)leads[2];
    out->active_slots[1][1] = (int8_t)leads[3];
    out->winner = -1;
    gen5_seed(&out->rng.gen5, words[0], words[1], words[2], words[3]);
    /* 開局 lead 入場事件（Showdown battle.start → switchIn×4 → runSwitch
     * SwitchIn 特性/道具、WeatherChange/TerrainChange、Update、endTurn） */
    battle_start(out, &g_db);
    return SIM_OK;
}

int sim_reset(const MonConfig team_a[TEAM_SIZE],
              const MonConfig team_b[TEAM_SIZE],
              const int leads[4], uint64_t seed, BattleState* out) {
    if (!g_inited) return SIM_ERR_NOT_INIT;
    if (team_a == NULL || team_b == NULL || leads == NULL || out == NULL) {
        return SIM_ERR_ARGS;
    }
    int rc = validate_leads(team_a, team_b, leads);
    if (rc != SIM_OK) return rc;
    rc = validate_team(team_a);
    if (rc != SIM_OK) return rc;
    rc = validate_team(team_b);
    if (rc != SIM_OK) return rc;
    uint32_t words[4];
    sim_seed_words(seed, words);
    return reset_core(team_a, team_b, leads, words, out);
}

/* ------------------------------------------------------------------------- */
/* step façade                                                                 */
/* ------------------------------------------------------------------------- */

int sim_step(BattleState* s, const JointChoice* choice, TurnTrace* trace) {
    if (!g_inited) return SIM_ERR_NOT_INIT;
    if (s == NULL || choice == NULL) return SIM_ERR_ARGS;
    return turn_step(s, choice, &g_db, trace);
}

int sim_step_forced_rolls(BattleState* s, const JointChoice* choice,
                          uint64_t packed_rolls, uint32_t count) {
    if (!g_inited) return SIM_ERR_NOT_INIT;
    if (s == NULL || choice == NULL) return SIM_ERR_ARGS;
    if (count > 16u) return SIM_ERR_ARGS;
    turn_forced_damage_rolls_set(packed_rolls, (uint8_t)count);
    int rc = turn_step(s, choice, &g_db, NULL);
    turn_forced_damage_rolls_clear();
    return rc;
}

int sim_replace_apply(BattleState* s, int side, int slot, int team_idx) {
    if (!g_inited) return SIM_ERR_NOT_INIT;
    if (s == NULL) return SIM_ERR_ARGS;
    return battle_replace_apply(s, side, slot, team_idx);
}

int sim_replace_commit(BattleState* s) {
    if (!g_inited) return SIM_ERR_NOT_INIT;
    if (s == NULL) return SIM_ERR_ARGS;
    return battle_replace_commit(s, &g_db);
}

/* ------------------------------------------------------------------------- */
/* 合法行動遮罩（M4-b：policy logit masking 之單一合法性真相來源）              */
/* ------------------------------------------------------------------------- */

/* 遮罩核心（sim_legal_actions 與 random_choice 同源消費）。
 * 語意與 engine/server 差距之完整清單見 api.h SideActionMask 註解。 */
static void fill_action_mask(const BattleState* s, int side,
                              SideActionMask* out) {
    memset(out, 0, sizeof(*out));
    for (int slot = 0; slot < 2; slot++) {
        const int8_t ti = s->active_slots[side][slot];
        if (ti < 0) continue;                    /* 空位 → 全 bit 0 */
        const MonState* mon = &s->mons[side][ti];
        if (mon->hp == 0u) continue;             /* 未替換之死者 → 全 bit 0 */
        /* C4：Commander commanding（Tatsugiri）在 request 端 auto-pass。 */
        if ((mon->volatile_flags & VOL_COMMANDER_ACTIVE) != 0u) continue;

        /* 出招：turn_step -3 條件之鏡像（turn.c 約 2053-2066）＋存在性＋
         * C2 Encore/Disable/Taunt request 層禁用。 */
        const int enc_on = (mon->volatile_flags & VOL_ENCORE) != 0u;
        const uint16_t enc_id = enc_on
            ? mon_move_id(mon, (int)((mon->vol.encore_info >> 4) & 0x03u))
            : 0u;
        const int dis_on = (mon->volatile_flags & VOL_DISABLE) != 0u;
        const uint16_t dis_id = dis_on
            ? mon_move_id(mon, (int)((mon->vol.disable_info >> 4) & 0x03u))
            : 0u;
        const int taunt_on = ((mon->volatile_flags & VOL_TAUNT) != 0u ||
                              mon->vol.taunt_turns != 0u);
        for (int ms = 0; ms < MOVE_SLOTS; ms++) {
            const uint16_t mv_id = mon_move_id(mon, ms);
            if (mv_id == MOVE_NONE) continue;
            if (mon->pp[ms] == 0u) continue;
            if (mv_id == MOVE_FAKEOUT && mon->vol.active_move_actions != 0u) {
                continue;
            }
            {
                const MoveEntry* mve = staticdb_get_move(&g_db, mv_id);
                if (mve == NULL) continue;
                if (s->field.gravity_turns > 0u &&
                    (mve->effect_flags & MOVE_FLAG_GRAVITY) != 0u) {
                    continue;
                }
                if (enc_on && enc_id != 0u && mv_id != enc_id) continue;
                if (dis_on && dis_id != 0u && mv_id == dis_id) continue;
                if (taunt_on && mve->category == CATEGORY_STATUS &&
                    mv_id != MOVE_MEFIRST) {
                    continue;
                }
            }
            out->move_mask[slot] |= (uint8_t)(1u << ms);
        }
        /* 換入：已配置、hp>0、非本側現任雙槽（Showdown server 語意）；
         * Ingrain 等 VOL_TRAPPED → 不可主動換人。 */
        if ((mon->volatile_flags & VOL_TRAPPED) == 0u) {
            for (int t = 0; t < TEAM_SIZE; t++) {
                if (t == (int)s->active_slots[side][0] ||
                    t == (int)s->active_slots[side][1]) continue;
                const MonState* m = &s->mons[side][t];
                if (m->cfg.species_id == SPECIES_NONE || m->hp == 0u) continue;
                out->switch_mask[slot] |= (uint8_t)(1u << t);
            }
        }
        /* Mega：exec_mega（turn.c 約 386-408）之同柵——item 取 current（拍落
         * /戲法後 cfg 與 current 可能分歧，以執行層讀取之欄位為準）。 */
        if (mon->current_item_id != ITEM_NONE &&
            (mon->volatile_flags & MON_PERM_MEGA) == 0u &&
            (s->sides[side].team_mechanic_flags & 2u) == 0u) {
            const ItemEntry* it =
                staticdb_get_item(&g_db, mon->current_item_id);
            if (it != NULL && it->mega_species_id != 0u &&
                it->mega_species_id == mon->cfg.species_id &&
                staticdb_get_species(&g_db, it->mega_species_id,
                                     it->mega_forme_id) != NULL) {
                out->mega_mask |= (uint8_t)(1u << slot);
            }
        }
        /* 太晶：per-mon 未太晶＋**本側每場限一次（Showdown server 語意；
         * 引擎執行層僅攔 per-mon——遮罩從嚴，差異見 api.h 註）**＋
         * tera_type 界內（0xFF 等雜值防禦）。 */
        if ((mon->volatile_flags & MON_PERM_TERA) == 0u &&
            (s->sides[side].team_mechanic_flags & 1u) == 0u &&
            mon->cfg.tera_type <= TYPE_STELLAR) {
            out->tera_mask |= (uint8_t)(1u << slot);
        }
    }
}

int sim_legal_actions(const BattleState* s, uint8_t side,
                      SideActionMask* out) {
    if (!g_inited) return SIM_ERR_NOT_INIT;
    if (s == NULL || out == NULL || side >= SIDE_COUNT) return SIM_ERR_ARGS;
    fill_action_mask(s, (int)side, out);
    return SIM_OK;
}

/* ------------------------------------------------------------------------- */
/* 隨機合法策略                                                                 */
/* ------------------------------------------------------------------------- */

/* 需顯式敵方目標之招式目標類（真實玩家必帶 @slot；其餘 0xFF 交引擎自解）。 */
static int move_needs_foe_target(uint8_t target) {
    return target == TARGET_NORMAL || target == TARGET_ANY ||
           target == TARGET_ADJACENT_FOE;
}

/* 隨機合法 JointChoice：候選集直取 SideActionMask（M4-b 重構——唯一合法
 * 性實作點；重構前後之候選枚舉序/計數完全一致 → 同 seed 同對局）。
 * 遮罩完備 → turn_step 恆不回 -3（choice_retries 為回歸指標，
 * test_api §4 鎖定恆 0）。 */
static void random_choice(const BattleState* s, PCG32_Rng* pr,
                          JointChoice* out) {
    memset(out, 0, sizeof(*out));
    for (int side = 0; side < SIDE_COUNT; side++) {
        SideActionMask mask;
        fill_action_mask(s, side, &mask);
        for (int slot = 0; slot < 2; slot++) {
            JointAction* ja = &out->act[side][slot];
            ja->target_side = 0xFFu;   /* 案例慣例：無顯式目標哨兵 */
            if (s->active_slots[side][slot] < 0) continue;   /* 空位 → pass */
            const int8_t ti = s->active_slots[side][slot];
            const MonState* mon = &s->mons[side][ti];
            if (mon->hp == 0u) continue;   /* 防禦：未替換之死者 → pass */

            uint8_t mv_cand[MOVE_SLOTS];
            int n_mv = 0;
            for (int ms = 0; ms < MOVE_SLOTS; ms++) {
                if ((mask.move_mask[slot] & (uint8_t)(1u << ms)) != 0u) {
                    mv_cand[n_mv++] = (uint8_t)ms;
                }
            }
            uint8_t sw[TEAM_SIZE];
            int n_sw = 0;
            for (int t = 0; t < TEAM_SIZE; t++) {
                if ((mask.switch_mask[slot] & (uint8_t)(1u << t)) != 0u) {
                    sw[n_sw++] = (uint8_t)t;
                }
            }
            if (n_mv == 0 && n_sw == 0) continue;  /* 無合法行動 → pass */

            const int prefer_move = (n_mv > 0) &&
                                   (n_sw == 0 || pcg32_bounded(pr, 100u) < 70u);
            if (prefer_move) {
                const uint8_t ms = mv_cand[pcg32_bounded(pr, (uint32_t)n_mv)];
                const MoveEntry* mv =
                    staticdb_get_move(&g_db, mon_move_id(mon, ms));
                ja->kind = (uint8_t)JOINT_MOVE;
                ja->move_slot = ms;
                if (move_needs_foe_target(mv->target)) {
                    uint8_t foes[2];
                    int nf = 0;
                    for (int k = 0; k < 2; k++) {
                        const int8_t fti = s->active_slots[1 - side][k];
                        if (fti >= 0 && s->mons[1 - side][fti].hp > 0) {
                            foes[nf++] = (uint8_t)k;
                        }
                    }
                    if (nf > 0) {
                        /* 0 活敵屬不可達瞬態（無備援即 game_over）；
                         * 防禦下留 0xFF 交引擎 nominal 解。 */
                        ja->target_side = (uint8_t)(1 - side);
                        ja->target_slot = foes[pcg32_bounded(pr, (uint32_t)nf)];
                    }
                } else if (mv->target == TARGET_ADJACENT_ALLY) {
                    /* adjacentAlly（Helping Hand 等）：Showdown 選招端必須
                     * 顯式指定隊友槽（同側另一槽存活者）；不消耗策略骰。 */
                    const int other = 1 - slot;
                    const int8_t ati = s->active_slots[side][other];
                    if (ati >= 0 && s->mons[side][ati].hp > 0) {
                        ja->target_side = (uint8_t)side;
                        ja->target_slot = (uint8_t)other;
                    }
                }
            } else {
                ja->kind = (uint8_t)JOINT_SWITCH;
                ja->switch_team_idx = sw[pcg32_bounded(pr, (uint32_t)n_sw)];
            }
        }
    }
}

/* 擊倒替換驅動（M3d-2 契約：apply×N + commit×1；apply 即覆寫 active_slots，
 * 後續 collect 自然排除已用之換入者）。回傳 1 表本回合有 apply。 */
static int drive_replaces(BattleState* st, PCG32_Rng* pr) {
    int applied = 0;
    for (int side = 0; side < SIDE_COUNT; side++) {
        for (int slot = 0; slot < 2; slot++) {
            const int8_t ti = st->active_slots[side][slot];
            if (ti < 0) continue;
            const MonState* cur = &st->mons[side][ti];
            if (cur->hp != 0u || (cur->volatile_flags & MON_PERM_FAINTED) == 0u) {
                continue;
            }
            uint8_t bench[TEAM_SIZE];
            int nb = 0;
            for (int t = 0; t < TEAM_SIZE; t++) {
                if (t == (int)st->active_slots[side][0] ||
                    t == (int)st->active_slots[side][1]) continue;
                const MonState* m = &st->mons[side][t];
                if (m->cfg.species_id == SPECIES_NONE || m->hp == 0u) continue;
                bench[nb++] = (uint8_t)t;
            }
            if (nb == 0) continue;   /* 無備援：resolve_faints 應已 game_over */
            const int rc = battle_replace_apply(
                st, side, slot, (int)bench[pcg32_bounded(pr, (uint32_t)nb)]);
            if (rc == 0) applied = 1;   /* 防禦：失敗（-3/-4）不計 apply */
        }
    }
    if (applied) battle_replace_commit(st, &g_db);
    return applied;
}

/* ------------------------------------------------------------------------- */
/* 傷害預覽（M4-b 附加：唯讀；不消耗 PRNG、不改狀態）                              */
/* ------------------------------------------------------------------------- */

static int preview_ability_on(const MonState* mon, uint16_t ability) {
    if (mon->current_ability_id != ability) return 0;
    if ((mon->volatile_flags & VOL_GASTRO_ACID) != 0u) {
        const AbilityEntry* ab = staticdb_get_ability(&g_db, ability);
        if (!ab || (ab->effect_flags & ABILITY_FLAG_CANTSUPPRESS) == 0u) {
            return 0;
        }
    }
    return 1;
}

static uint16_t preview_clamp_u16(uint32_t v) {
    return v > 65535u ? 65535u : (uint16_t)v;
}

static uint8_t preview_hit_pct(const BattleState* s, const MonState* att,
                               const MonState* def, const MoveEntry* mv) {
    if (mv->accuracy == 0u || mv->target == TARGET_SELF) return 100u;
    if (preview_ability_on(att, ABILITY_NOGUARD) ||
        preview_ability_on(def, ABILITY_NOGUARD)) return 100u;
    int accuracy = (int)mv->accuracy;
    if (mv->effect_id == 2u) {   /* OHKO */
        int diff = (int)att->cfg.level - (int)def->cfg.level;
        if (diff < 0) return 0u;
        accuracy = 30 + diff;
        if (accuracy > 100) accuracy = 100;
    } else {
        int32_t accmod = 4096;
        if (s->field.gravity_turns > 0u) {
            accmod = effect_chain(accmod, 6840, 4096);
        }
        if (preview_ability_on(att, ABILITY_COMPOUNDEYES)) {
            accmod = effect_chain(accmod, 5325, 4096);
        }
        if (preview_ability_on(att, ABILITY_HUSTLE) &&
            mv->category == CATEGORY_PHYSICAL) {
            accmod = effect_chain(accmod, 3277, 4096);
        }
        if (att->current_item_id == ITEM_WIDELENS) {
            accmod = effect_chain(accmod, 4505, 4096);
        }
        if (def->current_item_id == ITEM_BRIGHTPOWDER) {
            accmod = effect_chain(accmod, 3686, 4096);
        }
        if (accmod != 4096) {
            accuracy = (int)effect_final((uint32_t)accuracy, accmod);
        }
        int boost = (int)att->boosts[5] - (int)def->boosts[6];
        if (boost > 6) boost = 6;
        if (boost < -6) boost = -6;
        if (boost > 0) {
            accuracy = (int)((uint32_t)accuracy * (uint32_t)(3 + boost) / 3u);
        } else if (boost < 0) {
            accuracy = (int)((uint32_t)accuracy * 3u /
                             (uint32_t)(3 - boost));
        }
    }
    if (accuracy < 0) accuracy = 0;
    if (accuracy > 100) accuracy = 100;
    return (uint8_t)accuracy;
}

int sim_damage_preview(const BattleState* s, uint8_t attacker_side,
                       uint8_t attacker_slot, uint8_t move_slot,
                       uint8_t defender_side, uint8_t defender_slot,
                       DamagePreview* out) {
    if (!g_inited) return SIM_ERR_NOT_INIT;
    if (s == NULL || out == NULL) return SIM_ERR_ARGS;
    memset(out, 0, sizeof(*out));
    if (attacker_side > 1u || defender_side > 1u ||
        attacker_slot > 1u || defender_slot > 1u ||
        move_slot >= MOVE_SLOTS) {
        return SIM_ERR_ARGS;
    }
    int ai = s->active_slots[attacker_side][attacker_slot];
    int di = s->active_slots[defender_side][defender_slot];
    /* ??????????lessons-coding-c ?5???????? OOB ?? */
    if (ai < 0 || di < 0 || ai >= TEAM_SIZE || di >= TEAM_SIZE) {
        return SIM_ERR_ARGS;
    }
    const MonState* att = &s->mons[attacker_side][ai];
    const MonState* def = &s->mons[defender_side][di];
    if (att->hp == 0u || def->hp == 0u) return SIM_ERR_ARGS;
    uint16_t mid = mon_move_id(att, (int)move_slot);
    if (mid == 0u) return SIM_ERR_ARGS;
    const MoveEntry* mv = staticdb_get_move(&g_db, mid);
    if (mv == NULL) return SIM_ERR_ARGS;

    out->category = mv->category;
    out->hit_pct = preview_hit_pct(s, att, def, mv);

    /* spread 判定：allAdjacent 計算場上其他存活者；allAdjacentFoes 計算敵方 */
    int n_targets = 0;
    if (mv->target == TARGET_ALL_ADJACENT ||
        mv->target == TARGET_ALL_ADJACENT_FOES) {
        for (int side = 0; side < 2; side++) {
            if (mv->target == TARGET_ALL_ADJACENT_FOES &&
                side == (int)attacker_side) {
                continue;
            }
            for (int slot = 0; slot < 2; slot++) {
                if (side == (int)attacker_side &&
                    slot == (int)attacker_slot) {
                    continue;
                }
                int ti = s->active_slots[side][slot];
                if (ti >= 0 && s->mons[side][ti].hp > 0u &&
                    (s->mons[side][ti].volatile_flags &
                     VOL_COMMANDER_ACTIVE) == 0u) {
                    n_targets++;
                }
            }
        }
    }
    int spread = n_targets > 1;
    if (spread) out->flags |= PREVIEW_FLAG_SPREAD;

    int damaging = (mv->category != CATEGORY_STATUS) || mv->base_power > 0u;
    if (!damaging) {
        out->flags |= PREVIEW_FLAG_STATUS;
        return SIM_OK;
    }
    out->flags |= PREVIEW_FLAG_DAMAGING;

    DamageInput din;
    build_damage_input(s, att, (int)attacker_side, def,
                       (int)defender_side, mv, 0u, &g_db, &din);
    din.move.spread_hit = (uint8_t)spread;
    {
        int sf_move = (mv->spare[0] & MOVE_SPARE_HAS_SECONDARY) != 0u;
        int sf_boostflag =
            (mv->spare[0] & MOVE_SPARE_SHEER_FORCE_BOOST) != 0u;
        int sf_holder = preview_ability_on(att, ABILITY_SHEERFORCE);
        din.move.sheer_force_boosted =
            (uint8_t)(sf_holder && (sf_move || sf_boostflag));
    }
    if (damage_is_immune(&din)) {
        out->flags |= PREVIEW_FLAG_IMMUNE;
        return SIM_OK;
    }
    /* damageCallback ??turn.c cb_mode?effect_id 60..62?base_power==0?
     * ?? damage_calc_all_rolls??? 0???? turn.c ????????
     * superfang/ruination(60/61) = clamp(trunc(def.hp/2),1)?
     * endeavor(62) = clamp(def.hp - att.hp, 1)???????? */
    if (mv->effect_id >= 60u && mv->effect_id <= 62u) {
        int cbd = (mv->effect_id == 62u)
            ? ((int)def->hp - (int)att->hp)
            : ((int)def->hp / 2);
        if (cbd < 1) cbd = 1;
        out->dmg_min = out->dmg_max = out->dmg_mean =
            preview_clamp_u16((uint32_t)cbd);
        return SIM_OK;
    }
    uint16_t rolls[16];
    damage_calc_all_rolls(&din, rolls);
    uint32_t sum = 0u;
    uint16_t rmin = 65535u;
    uint16_t rmax = 0u;
    for (int r = 0; r < 16; r++) {
        sum += rolls[r];
        if (rolls[r] < rmin) rmin = rolls[r];
        if (rolls[r] > rmax) rmax = rolls[r];
    }
    if (rmin == 65535u) rmin = 0u;
    uint32_t mean_roll = (sum + 8u) / 16u;

    int mh = (mv->crit_multihit >> 4) & 0x0Fu;
    uint32_t hmin = 1u, hmax = 1u, hmean_num = 1u, hmean_den = 1u;
    if (mh >= 1 && mh <= 4) {
        hmin = hmax = hmean_num = (uint32_t)(mh + 1);
    } else if (mh == 6) {
        if (preview_ability_on(att, ABILITY_SKILLLINK)) {
            hmin = hmax = hmean_num = 5u;
        } else {
            /* [2,5] ?? = turn.c MH_TABLE?20 ??2?7?3?7?4?3?5?3?
             * ???? = 62/20 = 31/10????? 19/6 ? MH_TABLE ??? */
            hmin = 2u;
            hmax = 5u;
            hmean_num = 31u;
            hmean_den = 10u;
        }
    }
    if (hmax > 1u) out->flags |= PREVIEW_FLAG_MULTIHIT;
    out->dmg_min = preview_clamp_u16((uint32_t)rmin * hmin);
    out->dmg_max = preview_clamp_u16((uint32_t)rmax * hmax);
    out->dmg_mean = preview_clamp_u16(
        (mean_roll * hmean_num + hmean_den / 2u) / hmean_den);
    return SIM_OK;
}

/* ------------------------------------------------------------------------- */
/* rollout                                                                     */
/* ------------------------------------------------------------------------- */

static void rollout_one(const MonConfig team_a[TEAM_SIZE],
                         const MonConfig team_b[TEAM_SIZE],
                         const int leads[4], const uint32_t words[4],
                         int max_turns, RolloutResult* out) {
    /* 複驗 B1：全清零後才寫欄位——RolloutResult 有 3 bytes padding
     * （offset 1、6、7），不清零則外洩呼叫端緩衝殘值（DLL 邊界外洩堆積
     * 記憶體）且 FNV 聚合指紋跨行程不可重現（test_api 以 0xAA 預填鎖定）。 */
    memset(out, 0, sizeof(*out));
    BattleState st;   /* 純值、執行緒私有（state.h：無內部指標） */
    reset_core(team_a, team_b, leads, words, &st);

    /* 策略骰：獨立 PCG32（與 gen5 對局串流分離——確定性契約見 api.h）。 */
    PCG32_Rng pr;
    pcg32_seed(&pr, ((uint64_t)words[0] << 32) | (uint64_t)words[3],
               0xD1CEC0DE5EEDULL);

    out->winner = -1;
    out->turns = 0;
    out->choice_retries = 0;
    for (;;) {
        if (st.game_over) {
            out->winner = st.winner;
            break;
        }
        if ((int)st.turn > max_turns) break;   /* 回合上限 → winner 維持 -1 */

        JointChoice ch;
        random_choice(&st, &pr, &ch);
        int rc = turn_step(&st, &ch, &g_db, NULL);
        if (rc == -3) {
            /* 防禦路徑（過濾器完備時不可達）：-3 契約 = 狀態完全不動 →
             * pass-all 重送推進回合（殘餘佇列仍執行），並計數供回歸監測。 */
            JointChoice pass;
            memset(&pass, 0, sizeof(pass));
            pass.act[0][0].target_side = 0xFFu;
            pass.act[0][1].target_side = 0xFFu;
            pass.act[1][0].target_side = 0xFFu;
            pass.act[1][1].target_side = 0xFFu;
            rc = turn_step(&st, &pass, &g_db, NULL);
            out->choice_retries++;
        }
        if (rc != 0) break;   /* -1/-2 防禦（迴圈頭已閘 game_over，不可達） */
        out->turns++;
        drive_replaces(&st, &pr);
    }
    out->checksum = fnv1a32(&st, sizeof(st));
}

int sim_rollout_batch(const MonConfig* teams_a, const MonConfig* teams_b,
                       const int leads[4], uint64_t base_seed,
                       int n_games, int max_turns, RolloutResult* out) {
    if (!g_inited) return SIM_ERR_NOT_INIT;
    if (teams_a == NULL || teams_b == NULL || leads == NULL || out == NULL ||
        n_games <= 0 || max_turns <= 0) {
        return SIM_ERR_ARGS;
    }
    int rc = validate_leads(teams_a, teams_b, leads);
    if (rc != SIM_OK) return rc;
    rc = validate_team(teams_a);
    if (rc != SIM_OK) return rc;
    rc = validate_team(teams_b);
    if (rc != SIM_OK) return rc;

#ifdef _OPENMP
    #pragma omp parallel for schedule(dynamic, 16)
#endif
    for (int i = 0; i < n_games; i++) {
        /* 場 i 種子：黃金比例混入 + splitmix64 雪崩（api.h 確定性契約）。 */
        const uint64_t s = base_seed ^
                           0x9E3779B97F4A7C15ULL * (uint64_t)(i + 1);
        uint32_t words[4];
        sim_seed_words(s, words);
        rollout_one(teams_a, teams_b, leads, words, max_turns, &out[i]);
    }
    return SIM_OK;
}
