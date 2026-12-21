/*
 * damage.c — Gen 9 傷害計算核心（M2a）
 *
 * 1:1 轉譯自 Pokémon Showdown（data/vendor/pokemon-showdown/sim/battle-actions.ts
 * 的 getDamage / modifyDamage；champions mod 的 modifyDamage 與主線一致）。
 * 階段順序與取整方式不可對調：
 *
 *   1. 免疫檢查（runImmunity）
 *   2. 基礎威力：DB/覆寫 → BasePower 事件（effects_base_power，鏈式）
 *      → 太晶化 BP<60→60 規則（事件後）
 *   3. 有效攻防：Unaware 扣階 → 階級乘表（floor）→ ModifyAtk/Def/SpA/SpD 事件
 *   4. 主幹：tr(tr(tr(tr(2L/5+2) * BP * Atk) / Def) / 50)
 *   5. modifyDamage：+2 → 分散 0.75x / Parental Bond 0.25x → WeatherModifyDamage
 *      → 要害 1.5x → 亂數 tr(tr(d*f)/100) → STAB/Tera/Stellar → 屬性相剋位移
 *      → 灼傷 0.5x → ModifyDamage + 反牆（鏈式 finalModify）→ 保底 1 → tr16
 *
 * 4096 定點數 + Showdown 常數（modify +2047 / chainModify +2048>>12 / trunc >>>0）
 * 見 effects.c；鐵則 #5：與 Oracle 全 16 段亂數整數誤差 = 0。
 */
#include <stdint.h>
#include <string.h>

#include "damage.h"
#include "effects.h"
#include "registry_ids.h"

/* ------------------------------------------------------------------ */
/* 內部工具                                                             */
/* ------------------------------------------------------------------ */

static inline uint32_t tr32(uint64_t x) { return (uint32_t)x; }

static const MoveEntry* damage_move_entry(const DamageInput* in) {
    if (in->db == NULL) return NULL;
    return staticdb_get_move(in->db, in->move.move_id);
}

static inline int mon_has_type(const uint8_t types[2], uint8_t type) {
    return types[0] == type || types[1] == type;
}

/* 能力階級乘表：boostTable = [1, 1.5, 2, 2.5, 3, 3.5, 4]（分子 2..8 / 2） */
static const uint8_t BOOST_NUM[7] = { 2, 3, 4, 5, 6, 7, 8 };

/* DamageMon.boosts[] 以能力階級順序（Atk/Def/SpA/SpD/Spe/Acc/Eva）編號，
 * 與 STAT_*（HP 起頭）不同軸：stat_index 1..5 對應 boosts 0..4 */
static inline int boost_index(int stat_index) { return stat_index - 1; }

static int32_t stage_stat(const DamageMon* holder,
                          int stat_index, int8_t boost_in, int unaware_zero) {
    int b = boost_in;
    uint32_t stored;
    if (b > 6) b = 6;
    if (b < -6) b = -6;
    /* Showdown ModifyBoost 事件：Unaware 把對應階級視為 0 */
    if (unaware_zero) b = 0;
    stored = holder->stats[stat_index];
    if (b >= 0) {
        return (int32_t)((stored * BOOST_NUM[b]) / 2u);
    }
    return (int32_t)((stored * 2u) / BOOST_NUM[-b]);
}

/* 屬性相剋位移（Showdown runEffectiveness；免疫在相剋表貢獻 0） */
static int32_t calc_type_mod(const DamageInput* in, uint8_t move_type) {
    const DamageMon* def = &in->defender;
    int32_t mod = 0;
    int i;
    if (def->tera_state != TERA_STATE_NONE && move_type == TYPE_STELLAR) {
        return 1;   /* runEffectiveness：已太晶化目標吃星晶招式固定 2x */
    }
    for (i = 0; i < 2; i++) {
        uint8_t dt = def->types[i];
        uint8_t q2;
        if (dt == TYPE_NONE || dt >= 18) continue;
        q2 = staticdb_type_multiplier_q2(in->db, dt, move_type);
        if (q2 == TYPE_CHART_RESIST) mod -= 1;
        else if (q2 == TYPE_CHART_WEAK) mod += 1;
        /* TYPE_CHART_IMMUNE / NEUTRAL → 貢獻 0（免疫由 effects_immune 處理） */
    }
    if (mod > 6) mod = 6;
    if (mod < -6) mod = -6;
    return mod;
}

/* ------------------------------------------------------------------ */
/* 核心流程                                                             */
/* ------------------------------------------------------------------ */

typedef struct {
    EffectCtx ctx;
    uint32_t  base;          /* +2 後、分散/天氣/要害/亂數前之基礎傷害 */
    int32_t   type_mod;
    uint32_t  stab_num;      /* STAB 修改分數（0 = 無 STAB 段） */
    uint32_t  stab_den;
    int       burn_halve;
    int32_t   final_acc;     /* ModifyDamage + 反牆鏈式倍率（4096 定點） */
    uint8_t   bypass_protect; /* battle-actions.js bypassProtect → ×0.25 */
    uint8_t   crit;
    uint16_t  fixed;         /* 固定傷害值（prepare 回 3 時使用） */
} DamagePre;

static int damage_prepare(const DamageInput* in, DamagePre* p) {
    const MoveEntry* entry;
    const DamageMon* atk = &in->attacker;
    const DamageMon* def = &in->defender;
    const DamageMove* mv = &in->move;
    uint32_t bp;
    uint8_t move_type;
    uint8_t move_category;
    int is_physical, is_special;
    int atk_stat, def_stat;
    const DamageMon* atk_owner;
    int8_t atk_boost, def_boost;
    int ignore_neg_off, ignore_pos_def, ignore_off, ignore_def;
    int32_t attack, defense;
    uint32_t level_term;

    memset(p, 0, sizeof(*p));
    if (in->db == NULL) return 2;   /* 無 DB 無法查相剋表：視為 0 傷害 */
    entry = damage_move_entry(in);

    /* --- 解析招式型別 / 分類 --- */
    if (mv->type_override != TYPE_NONE) {
        move_type = mv->type_override;
    } else if (entry != NULL) {
        move_type = entry->type;
    } else {
        move_type = TYPE_TYPELESS;
    }
    if (mv->category_override != 0xFF) {
        move_category = mv->category_override;
    } else if (entry != NULL) {
        move_category = entry->category;
    } else {
        move_category = CATEGORY_PHYSICAL;
    }

    /* --- 要害（守方戰鬥盔甲系取消） --- */
    p->crit = mv->crit;
    p->bypass_protect = mv->bypass_protect;

    p->ctx.in = in;
    p->ctx.move_entry = entry;
    p->ctx.move_type = move_type;
    p->ctx.move_category = move_category;
    p->ctx.crit = p->crit;
    p->ctx.infiltrates = (mv->infiltrates != 0) || (atk->ability_id == ABILITY_INFILTRATOR);

    /* 屬性相剋位移（與 BP 無關；champions Electro Ball 等 onBasePower hook 需要） */
    p->type_mod = calc_type_mod(in, move_type);
    p->ctx.type_mod = p->type_mod;

    /* Battle Armor / Shell Armor：取消要害（Showdown onCriticalHit 回 false） */
    if (p->crit && effects_crit_blocked(&p->ctx)) {
        p->crit = 0;
        p->ctx.crit = 0;
    }

    /* --- 1. 免疫 --- */
    if (effects_immune(&p->ctx)) return 1;

    /* --- 1b. 固定傷害招式（免疫檢查後直接回傳；不走威力/STAB/相剋/亂數） ---
     * Showdown：if (move.ohko) return target.maxhp;（gen 9）
     *           else if (move.damage === 'level') return source.level;
     *           else if (move.damage) return move.damage;            */
    if (mv->fixed_damage != DMG_FIXED_NONE) {
        if (mv->fixed_damage == DMG_FIXED_OHKO) {
            p->fixed = def->max_hp;
        } else if (mv->fixed_damage == DMG_FIXED_LEVEL) {
            p->fixed = atk->level;
        } else {
            p->fixed = mv->fixed_damage;
        }
        return 3;   /* 固定傷害（呼叫端對全部 16 roll 輸出同一值，不再 tr16） */
    }

    /* --- 2. 基礎威力 --- */
    if (mv->base_power_override != 0) {
        bp = mv->base_power_override;
    } else if (entry != NULL) {
        bp = entry->base_power;
    } else {
        bp = 0;
    }
    if (bp == 0) return 2;   /* Showdown：!basePower → undefined / 0（變化技不入此 API） */
    bp = effects_base_power(&p->ctx, bp);
    if (bp == 0) return 2;

    /* 太晶化 BP<60→60（getDamage 內 BasePower 事件之後） */
    if (atk->tera_state != TERA_STATE_NONE) {
        int qualifies;
        if (atk->tera_state == TERA_STATE_STELLAR) {
            qualifies = (atk->stellar_boosted_mask & (1u << move_type)) == 0;
        } else {
            qualifies = mon_has_type(atk->types, move_type);
        }
        if (qualifies && bp < 60 && entry != NULL &&
            entry->priority <= 0 &&
            (entry->crit_multihit >> 4) == 0 &&
            !(entry->base_power == 0u || entry->base_power == 150u)) {
            bp = 60;
        }
    }
    p->ctx.move_bp = (uint16_t)bp;

    /* --- 3. 有效攻防 --- */
    is_physical = (move_category == CATEGORY_PHYSICAL);
    is_special = (move_category == CATEGORY_SPECIAL);

    atk_stat = (mv->override_offensive_stat != DMG_STAT_OVERRIDE_NONE &&
                mv->override_offensive_stat >= STAT_ATK && mv->override_offensive_stat <= STAT_SPE)
                   ? mv->override_offensive_stat
                   : (is_physical ? STAT_ATK : STAT_SPA);
    def_stat = (mv->override_defensive_stat != DMG_STAT_OVERRIDE_NONE &&
                mv->override_defensive_stat >= STAT_ATK && mv->override_defensive_stat <= STAT_SPE)
                   ? mv->override_defensive_stat
                   : (is_physical ? STAT_DEF : STAT_SPD);

    /* Foul Play（overrideOffensivePokemon='target'）：進攻端能力值/階級改用 defender
     * （Showdown：attacker = move.overrideOffensivePokemon === 'target' ? target : source）。
     * ModifyAtk 事件 hook 仍掛原攻方（effects_modify_attack 以 ctx->in->attacker 查表）；
     * Unaware 歸零方向不變（見下方 stage_stat 呼叫處註解）。 */
    atk_owner = mv->offensive_from_target ? def : atk;
    atk_boost = atk_owner->boosts[boost_index(atk_stat)];
    def_boost = def->boosts[boost_index(def_stat)];

    ignore_neg_off = mv->ignore_neg_offensive != 0;
    ignore_pos_def = mv->ignore_pos_defensive != 0;
    if (p->crit) {
        ignore_neg_off = 1;
        ignore_pos_def = 1;
    }
    ignore_off = (mv->ignore_offensive != 0) || (ignore_neg_off && atk_boost < 0);
    ignore_def = (mv->ignore_defensive != 0) || (ignore_pos_def && def_boost > 0);
    if (ignore_off) atk_boost = 0;
    if (ignore_def) def_boost = 0;

    /* Unaware（ModifyBoost 事件；事件 target = statUser）：
     *   守方 Unaware → 攻擊端階級歸零（statUser 為原攻方 = activePokemon，
     *     守方 Unaware 命中第二分支——Foul Play 亦然，因 event target 仍是原攻方）；
     *   攻方 Unaware → 守方防守階級歸零；守方自身 Unaware 不扣自己的防守
     *     （handler 開頭 unawareUser === pokemon early-return，對應 stage_stat 呼叫端）。 */
    attack = stage_stat(atk_owner, atk_stat, atk_boost,
                        def->ability_id == ABILITY_UNAWARE);
    defense = stage_stat(def, def_stat, def_boost,
                         atk->ability_id == ABILITY_UNAWARE);

    attack = effects_modify_attack(&p->ctx, attack, is_special);
    /* 防守事件以「實際使用的防守能力值」決定（Showdown：ModifyDef/ModifySpD
     * 跟隨 defenseStat，而非招式分類——Psyshock 系用 Def 值 → ModifyDef 事件） */
    defense = effects_modify_defense(&p->ctx, defense, def_stat == STAT_SPD);

    /* --- 4. 主幹公式（逐層獨立截斷） --- */
    level_term = (2u * (uint32_t)atk->level) / 5u + 2u;   /* tr(2L/5 + 2) */
    {
        uint64_t product = (uint64_t)level_term * (uint64_t)bp * (uint64_t)attack;
        uint32_t base_dmg = tr32(product);
        base_dmg = base_dmg / (uint32_t)defense;
        base_dmg = base_dmg / 50u;
        p->base = base_dmg;
    }
    p->base += 2;

    /* --- 5. modifyDamage 前段 --- */
    if (mv->spread_hit) {
        p->base = effect_modify_frac(p->base, 3, 4);      /* 0.75x（doubles） */
    } else if (mv->parental_bond_hit) {
        p->base = effect_modify_frac(p->base, 1, 4);      /* 0.25x（gen>6） */
    }

    {
        uint32_t w = effects_weather_modify_damage(&p->ctx, p->base);
        p->base = w;
    }

    if (p->crit) {
        p->base = (uint32_t)((p->base * 3u) / 2u);        /* tr(baseDamage * 1.5) */
    }

    /* 屬性相剋位移（runEffectiveness；已在 BasePower 前計入 ctx） */

    /* STAB / Tera / Stellar（判定一次；倍率隨逐段亂數套用） */
    if (move_type != TYPE_TYPELESS) {
        int is_stab = (mv->force_stab != 0) ||
                      mon_has_type(atk->types, move_type) ||
                      mon_has_type(atk->base_types, move_type);
        p->stab_num = 0;
        p->stab_den = 1;
        if (is_stab) {
            p->stab_num = 3;
            p->stab_den = 2;
        }
        if (atk->tera_state == TERA_STATE_STELLAR) {
            int already = (atk->stellar_boosted_mask & (1u << move_type)) != 0;
            if (!already || mv->stellar_boosted) {
                if (is_stab) {
                    p->stab_num = 2;
                    p->stab_den = 1;
                } else {
                    p->stab_num = 4915;
                    p->stab_den = 4096;
                }
            }
        } else {
            if (atk->tera_state == TERA_STATE_ACTIVE &&
                atk->tera_type == move_type &&
                mon_has_type(atk->base_types, move_type)) {
                p->stab_num = 2;
                p->stab_den = 1;
            }
            /* ModifySTAB 事件：Adaptability */
            if (atk->ability_id == ABILITY_ADAPTABILITY &&
                (mv->force_stab != 0 || mon_has_type(atk->types, move_type))) {
                if (p->stab_num == 2 && p->stab_den == 1) {
                    p->stab_num = 9;
                    p->stab_den = 4;   /* 2.25x */
                } else {
                    p->stab_num = 2;
                    p->stab_den = 1;
                }
            }
        }
    }

    /* --- 灼傷減半（複驗 B3：tox stage≥8 計數位元撞 BRN bit3——
     *     帶 !TOX 謂詞，劇毒物攻不得誤減半）--- */
    p->burn_halve = (atk->status & STATUS_BRN) != 0u &&
                    (atk->status & STATUS_TOX) == 0u && is_physical &&
                    atk->ability_id != ABILITY_GUTS &&
                    !(entry != NULL && entry->move_id == MOVE_FACADE);

    /* --- ModifyDamage 事件鏈 + 反牆 + Ripen（一次計算，套用於每段亂數後） --- */
    p->final_acc = 4096;
    p->final_acc = (int32_t)effects_modify_damage(&p->ctx, (uint32_t)p->final_acc);
    p->final_acc = effects_screen_modify(&p->ctx, p->final_acc);
    p->final_acc = effects_ripen_modify(&p->ctx, p->final_acc);

    return 0;
}

/* 單段亂數的後半流程（Showdown modifyDamage 之亂數後段落） */
static uint16_t damage_from_base(const DamagePre* p, uint8_t roll_idx) {
    uint64_t dmg;
    uint32_t factor = (uint32_t)85 + roll_idx;   /* 升冪 85..100 */

    /* randomizer：tr(tr(baseDamage * factor) / 100) */
    dmg = tr32((uint64_t)p->base * factor);
    dmg = dmg / 100u;

    /* STAB / Tera / Stellar */
    if (p->stab_num != 0) {
        dmg = effect_modify_frac((uint32_t)dmg, (int32_t)p->stab_num, (int32_t)p->stab_den);
    }
    /* 屬性相剋位移 */
    if (p->type_mod > 0) {
        dmg = dmg << p->type_mod;                /* baseDamage *= 2^typeMod（不截斷） */
    } else if (p->type_mod < 0) {
        int i;
        for (i = 0; i < -p->type_mod; i++) {
            dmg = dmg / 2u;                      /* tr(baseDamage / 2) 逐次 */
        }
    }

    /* 灼傷 */
    if (p->burn_halve) {
        dmg = effect_modify_frac((uint32_t)dmg, 1, 2);
    }

    /* ModifyDamage（含反牆）finalModify */
    dmg = effect_final((uint32_t)dmg, p->final_acc);

    /* bypassProtect（dist battle-actions.js:1565-1572）：Unseen Fist／
     * Piercing Drill 的 contact 招穿過 Protect/Guard 時 baseDamage ×0.25，
     * 位置在 ModifyDamage 之後、保底 1/tr16 之前（per-target flag）。 */
    if (p->bypass_protect) {
        dmg = effect_modify_frac((uint32_t)dmg, 1, 4);
    }

    /* 保底 1（gen 9：!baseDamage → 1，於 tr16 之前） */
    if (dmg == 0) dmg = 1;

    /* 16-bit 截斷（tr(baseDamage, 16)） */
    return (uint16_t)(tr32(dmg) & 0xFFFFu);
}

void damage_calc_all_rolls(const DamageInput* in, uint16_t out_damage[16]) {
    DamagePre p;
    uint8_t r;
    int rc;

    memset(out_damage, 0, sizeof(uint16_t) * 16);
    rc = damage_prepare(in, &p);
    if (rc == 3) {
        for (r = 0; r < 16; r++) {
            out_damage[r] = p.fixed;
        }
        return;
    }
    if (rc != 0) return;
    for (r = 0; r < 16; r++) {
        out_damage[r] = damage_from_base(&p, r);
    }
}

uint16_t damage_calc_roll(const DamageInput* in, uint8_t roll_idx) {
    DamagePre p;
    int rc;
    if (roll_idx > 15) roll_idx = 0;
    rc = damage_prepare(in, &p);
    if (rc == 3) return p.fixed;
    if (rc != 0) return 0;
    return damage_from_base(&p, roll_idx);
}

uint16_t damage_calc_confusion_roll(const DamageInput* in, uint8_t roll_idx) {
    /* Showdown getConfusionDamage：attacker 自身 Atk/Def（含階級，無 Modify 事件、
     * 無 Unaware 歸零——self hit）、BP 40、主幹後先 tr16 再亂數、保底 1。 */
    const DamageMon* self = &in->attacker;
    int32_t attack, defense;
    uint32_t level_term, base;
    uint32_t factor;
    uint64_t dmg;
    if (roll_idx > 15) roll_idx = 0;
    factor = (uint32_t)85 + roll_idx;
    if (in->db == NULL) return 0;
    attack = stage_stat(self, STAT_ATK, self->boosts[boost_index(STAT_ATK)], 0);
    defense = stage_stat(self, STAT_DEF, self->boosts[boost_index(STAT_DEF)], 0);
    level_term = (2u * (uint32_t)self->level) / 5u + 2u;
    {
        uint64_t product = (uint64_t)level_term * 40u * (uint64_t)attack;
        uint32_t b = tr32(product);
        b = b / (uint32_t)defense;
        b = b / 50u;
        base = b + 2u;
    }
    dmg = (uint64_t)(base & 0xFFFFu);              /* tr(baseDamage, 16) */
    dmg = tr32(dmg * factor) / 100u;               /* randomizer */
    if (dmg == 0) dmg = 1;                         /* Math.max(1, damage) */
    return (uint16_t)dmg;
}

int damage_is_immune(const DamageInput* in) {
    EffectCtx ctx;
    const MoveEntry* entry = damage_move_entry(in);
    memset(&ctx, 0, sizeof(ctx));
    ctx.in = in;
    ctx.move_entry = entry;
    if (in->move.type_override != TYPE_NONE) {
        ctx.move_type = in->move.type_override;
    } else if (entry != NULL) {
        ctx.move_type = entry->type;
    } else {
        ctx.move_type = TYPE_TYPELESS;
    }
    return effects_immune(&ctx) ? 1 : 0;
}
