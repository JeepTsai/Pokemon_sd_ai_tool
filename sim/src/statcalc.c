/*
 * statcalc.c — 實算能力值與實算速度（M3a）
 *
 * 行為基準（Oracle，全部 1:1 轉譯、禁止自行發明）：
 *   - champions mod scripts.ts statModify（Reg M-B rule table 無 levelclausemod →
 *     直加法分支）：HP = base + 點數 + 75；其他 = base + 點數 + 20；
 *     性格 tr(tr(stat*110, 16) / 100)（減攻 /90）。IV 不進公式。
 *   - battle.ts modify / chainModify：4096 定點；modify 取整 (+2047)（半值向下）、
 *     chain 累積 (+2048)（半值向上）——兩者取整方向不同，不可互換。
 *   - pokemon.ts getStat('spe') 階級表 + **champions mod getActionSpeed 覆寫**：
 *     ModifySpe 事件鏈後 Trick Room 為 speed = -speed（取負號；非主線 10000 反轉、
 *     無 trunc13），速度一律有號。
 *   - runEvent handler 排序（resolvePriority + comparePriority）：priority desc →
 *     holder speed desc → subOrder asc。side condition holder 無 speed → 0，
 *     故同 mon 之 ability/item（speed > 0）先於 side condition；par（prio -101）最後。
 *   - ModifySpe handler 清單（M3a 子集；完整清單隨 M3b/M3c 擴充）：
 *       ability: Quick Feet(×1.5 有異常)、Unburden(×2：unburden volatile 存在且無道具)、
 *                Slow Start(×0.5)、Quark Drive / Protosynthesis(×1.5：volatile 存在
 *                且 bestStat=spe)
 *       item:    Choice Scarf(×1.5)
 *       side:    Tailwind(×2)
 *       status:  par（prio -101：finalModify 後 floor(spe*50/100)；Quick Feet 免除）
 */
#include "turn.h"
#include "registry_ids.h"
#include <string.h>

/* ------------------------------------------------------------------------- */
/* 4096 定點輔助（battle.ts modify / chainModify）                             */
/* ------------------------------------------------------------------------- */

/* battle.trunc(num) = ToUint32；本專案數值域（0..2^31）內 = uint32 截斷。 */
static inline uint32_t tr_u32(uint64_t v) {
    return (uint32_t)v;
}

/* modify(value, mod_4096)：
 *   tr((tr(value * mod) + 2048 - 1) / 4096)——+2047，半值向下取整。
 * value * mod 之乘積域 < 2^32（本專案速度/威力域），uint64 安全。 */
static inline uint32_t fx_modify(uint32_t value, uint32_t mod_4096) {
    uint64_t prod = (uint64_t)value * mod_4096;
    return tr_u32((prod + 2047u) / 4096u);
}

/* chainModify(next_4096)：event.modifier = ((prev*next + 2048) >> 12) / 4096。
 * 與 modify 的差異：+2048（半值向上）；累積後仍為 4096 定點。 */
static inline uint32_t fx_chain(uint32_t mod_4096, uint32_t next_4096) {
    return (uint32_t)((((uint64_t)mod_4096 * next_4096) + 2048u) >> 12);
}

/* ------------------------------------------------------------------------- */
/* champions statModify（M3a；Reg M-B = Flat Rules，無 levelclausemod）         */
/* ------------------------------------------------------------------------- */

/* 性格表（順序 = data/raw/showdown_dex.json natures 陣列序，adamant=0..timid=24）。
 * 索引 = MonConfig.nature_id；{STAT_*, -1}。 */
static const int8_t NATURE_PLUS[25] = {
    STAT_ATK, -1, STAT_DEF, STAT_ATK, STAT_SPD, STAT_SPD, -1, STAT_SPD, -1, STAT_SPE,
    STAT_DEF, STAT_SPE, STAT_DEF, STAT_ATK, STAT_SPA, STAT_SPA, STAT_SPE, STAT_ATK,
    STAT_SPA, -1, STAT_SPA, STAT_DEF, STAT_SPD, -1, STAT_SPE
};
static const int8_t NATURE_MINUS[25] = {
    STAT_SPA, -1, STAT_ATK, STAT_SPE, STAT_ATK, STAT_SPA, -1, STAT_DEF, -1, STAT_DEF,
    STAT_SPA, STAT_SPA, STAT_SPD, STAT_DEF, STAT_DEF, STAT_ATK, STAT_SPD, STAT_SPD,
    STAT_SPE, -1, STAT_SPD, STAT_SPE, STAT_SPE, -1, STAT_ATK
};

/* C5 Neutralizing Gas 中樞（before mon_recalc_stats）。 */
static int ability_cantsuppress_id(uint16_t id) {
    switch (id) {
    case 121u: case 161u: case 176u: case 197u:
    case 208u: case 209u: case 210u: case 211u:
    case 213u: case 225u: case 241u: case 248u:
    case 266u: case 267u: case 278u: case 307u:
        return 1;
    default:
        return 0;
    }
}

int battle_ng_active(const BattleState* s) {
    if (s == NULL) return 0;
    for (int side = 0; side < SIDE_COUNT; side++) {
        for (int slot = 0; slot < 2; slot++) {
            const int8_t ti = s->active_slots[side][slot];
            if (ti < 0 || ti >= TEAM_SIZE) continue;
            const MonState* m = &s->mons[side][ti];
            /* C5 B4：pending-faint（hp=0 但尚未 resolveFaints 標 PERM_FAINTED）
             * 仍為 active，NG 持續抑制同回合其他目標的 DamagingHit 特性。 */
            if ((m->volatile_flags & MON_PERM_FAINTED) != 0u) continue;
            if (m->current_ability_id != ABILITY_NEUTRALIZINGGAS) continue;
            if (m->transformed) continue;
            if ((m->volatile_flags & VOL_GASTRO_ACID) != 0u) continue;
            if ((m->volatile_flags & MON_NG_ENDING_BIT) != 0u) continue;
            return 1;
        }
    }
    return 0;
}

int mon_ability_ignored_ctx(const BattleState* s, const MonState* mon) {
    if (mon == NULL) return 0;
    const uint16_t ab = mon->current_ability_id;
    /* notransform flags：NG transformed → ignored（其餘未建模 notransform 能力同） */
    if (mon->transformed && ab == ABILITY_NEUTRALIZINGGAS) return 1;
    if (ability_cantsuppress_id(ab)) return 0;
    if ((mon->volatile_flags & VOL_GASTRO_ACID) != 0u) return 1;
    if ((mon->volatile_flags & VOL_COMMANDER_ACTIVE) != 0u) return 0;
    if (mon->current_item_id == ITEM_ABILITYSHIELD) return 0;
    if (ab == ABILITY_NEUTRALIZINGGAS) return 0;
    if (s != NULL && battle_ng_active(s)) return 1;
    return 0;
}

uint16_t mon_effective_ability(const BattleState* s, const MonState* mon) {
    if (mon == NULL) return 0u;
    if (mon_ability_ignored_ctx(s, mon)) return 0u;
    return mon->current_ability_id;
}

void mon_recalc_stats(MonState* mon, const SpeciesEntry* entry) {
    uint8_t nid = mon->cfg.nature_id;
    int8_t plus = -1, minus = -1;
    if (nid < 25) {
        plus = NATURE_PLUS[nid];
        minus = NATURE_MINUS[nid];
    }
    /* HP：base + 點數 + 75（無性格修正） */
    mon->stats[STAT_HP] = (uint16_t)((uint32_t)entry->base_stats[STAT_HP] +
                                     mon->cfg.evs[STAT_HP] + 75u);
    for (int st = STAT_ATK; st <= STAT_SPE; st++) {
        uint32_t v = (uint32_t)entry->base_stats[st] + mon->cfg.evs[st] + 20u;
        if (st == plus) {
            /* tr(tr(v * 110, 16) / 100)：16-bit 截斷（超大數值繞回，如 Eternamax） */
            v = tr_u32(((uint64_t)v * 110u) % 65536u) / 100u;
        } else if (st == minus) {
            v = tr_u32(((uint64_t)v * 90u) % 65536u) / 100u;
        }
        mon->stats[st] = (uint16_t)v;
    }
    /* 物種固定 HP 覆寫（species.maxHP——Shedinja maxHP=1；M3c-5）：
     * Showdown setSpecies：`if (this.species.maxHP) stats.hp = this.species.maxHP`
     * → stats.hp 與 maxhp 皆為覆寫值。 */
    if (entry->hp_fixed != 0u) {
        mon->stats[STAT_HP] = entry->hp_fixed;
    }
}

/* ------------------------------------------------------------------------- */
/* 實算速度                                                                    */
/* ------------------------------------------------------------------------- */

int32_t mon_calc_speed(const BattleState* s, const MonState* mon, int side, const StaticDB* db) {
    (void)db;
    uint32_t spe = mon->stats[STAT_SPE];

    /* getStat：能力階級（boosts 陣列序 Atk/Def/SpA/SpD/Spe/Acc/Eva → Spe = 4）。
     * M3a 不處理 ModifyBoost 事件（Simple/Contrary 屬 M3b 前補）。 */
    int b = mon->boosts[4];
    static const uint8_t BOOST_MUL[7] = {2, 3, 4, 5, 6, 7, 8}; /* 半值 ×{1,1.5,...,4} */
    if (b > 6) b = 6;
    if (b < -6) b = -6;
    if (b >= 0) {
        spe = tr_u32((uint64_t)spe * BOOST_MUL[b] / 2u);  /* Math.floor(stat * t) */
    } else {
        spe = tr_u32((uint64_t)spe * 2u / BOOST_MUL[-b]); /* Math.floor(stat / t) */
    }

    /* ModifySpe 事件鏈：event.modifier（4096 定點）逐 handler 累積。 */
    uint32_t mod = 4096u;
    const uint16_t itid = mon->current_item_id;
    /* C5：Gastro Acid / Neutralizing Gas / Ability Shield / cantsuppress 統一入口。 */
    const uint16_t abid = mon_effective_ability(s, mon);
    /* C1c：field.isWeather 用 field_effective_weather（Cloud Nine/Air Lock）；
     * pokemon.effectiveWeather（Chlorophyll/Swift Swim）另受 Utility Umbrella；
     * 速度計算時 activePokemon 為 null → 不套 Mega Sol。 */
    const uint8_t fw = field_effective_weather(s);
    const uint8_t mw = mon_effective_weather(s, mon, 0);

    /* --- priority 0、holder speed > 0：ability（subOrder 7）→ item（subOrder 8）--- */
    if (abid != ABILITY_NONE) {
        if (abid == ABILITY_QUICKFEET && mon->status != 0u) {
            mod = fx_chain(mod, 6144u);            /* ×1.5 */
        } else if (abid == ABILITY_UNBURDEN && (mon->volatile_flags & VOL_UNBURDEN) != 0u &&
                   itid == ITEM_NONE) {
            /* Unburden ×2：僅在 unburden volatile 存在（道具被消耗/擊落後
             * onAfterUseItem/onTakeItem 加入）且當前無道具時觸發；
             * 開場即無道具不觸發（引擎實測）。 */
            mod = fx_chain(mod, 8192u);            /* ×2 */
        } else if (abid == ABILITY_SLOWSTART) {
            /* effectState.counter > 0（5 回合；以 active_turns 近似，M3c 精確化） */
            if (mon->vol.active_turns < 5u) {
                mod = fx_chain(mod, 2048u);        /* ×0.5 */
            }
        } else if (abid == ABILITY_QUARKDRIVE || abid == ABILITY_PROTOSYNTHESIS) {
            /* 條件 = booster/場地 volatile 存在（VOL_QUARK_DRIVE / VOL_PROTOSYNTHESIS）
             * 且 bestStat === 'spe'（vol.boosted_stat_info bits0..2 = 能力索引） */
            const uint64_t vol_flag = (abid == ABILITY_QUARKDRIVE)
                ? VOL_QUARK_DRIVE : VOL_PROTOSYNTHESIS;
            if ((mon->volatile_flags & vol_flag) != 0u &&
                (mon->vol.boosted_stat_info & 0x07u) == STAT_SPE) {
                mod = fx_chain(mod, 6144u);
            }
        } else if (abid == ABILITY_CHLOROPHYLL &&
                   (mw == WEATHER_SUNNY || mw == WEATHER_HARSH_SUNSHINE)) {
            mod = fx_chain(mod, 8192u);            /* ×2 */
        } else if (abid == ABILITY_SWIFTSWIM &&
                   (mw == WEATHER_RAIN || mw == WEATHER_HEAVY_RAIN)) {
            mod = fx_chain(mod, 8192u);
        } else if (abid == ABILITY_SANDRUSH && fw == WEATHER_SANDSTORM) {
            mod = fx_chain(mod, 8192u);
        } else if (abid == ABILITY_SLUSHRUSH && fw == WEATHER_SNOW) {
            mod = fx_chain(mod, 8192u);
        } else if (abid == ABILITY_SURGESURFER && s->field.terrain == TERRAIN_ELECTRIC) {
            mod = fx_chain(mod, 8192u);
        }
    }
    if (itid == ITEM_CHOICESCARF) {
        mod = fx_chain(mod, 6144u);                /* ×1.5（dynamax 屬 M4 前範圍外） */
    }

    /* --- priority 0、holder speed = 0：side condition Tailwind（subOrder 4）--- */
    if (s->sides[side].tailwind_turns > 0u) {
        mod = fx_chain(mod, 8192u);                /* ×2 */
    }

    /* --- priority -101：status par（最後執行）--- */
    if (mon->status & STATUS_PAR) {
        /* finalModify：以當前 modifier 取整套用並歸位 modifier=1 */
        spe = fx_modify(spe, mod);
        mod = 4096u;
        if (abid != ABILITY_QUICKFEET) {
            spe = spe * 50u / 100u;                /* Math.floor(spe * 50 / 100) */
        }
    }

    /* 事件收尾：relayVar = modify(relayVar, event.modifier) */
    spe = fx_modify(spe, mod);

    /* Trick Room（champions getActionSpeed 覆寫）：speed = -speed；
     * 無主線之 10000 反轉與 trunc13。 */
    if (s->field.trick_room_turns > 0u) {
        return -(int32_t)spe;
    }
    return (int32_t)spe;
}

int32_t mon_effective_speed(const BattleState* s, int side, int slot, const StaticDB* db) {
    return mon_calc_speed(s, &s->mons[side][s->active_slots[side][slot]], side, db);
}

/* ------------------------------------------------------------------------- */
/* C1c：天氣抑制（Cloud Nine/Air Lock/Mega Sol/Utility Umbrella）              */
/* ------------------------------------------------------------------------- */

/* field.suppressingWeather()：任一場上活體具有效 Cloud Nine(13)/Air Lock(76)。 */
int mon_weather_suppressing(const BattleState* s, const MonState* mon) {
    if (mon == NULL || mon->hp == 0u) return 0;
    if ((mon->volatile_flags & MON_PERM_FAINTED) != 0u) return 0;
    const uint16_t ab = mon_effective_ability(s, mon);
    return ab == ABILITY_CLOUDNINE || ab == ABILITY_AIRLOCK;
}

uint8_t field_effective_weather(const BattleState* s) {
    if (s == NULL) return WEATHER_NONE;
    for (int side = 0; side < SIDE_COUNT; side++) {
        for (int slot = 0; slot < 2; slot++) {
            const int8_t ti = s->active_slots[side][slot];
            if (ti < 0 || ti >= TEAM_SIZE) continue;
            if (mon_weather_suppressing(s, &s->mons[side][ti])) return WEATHER_NONE;
        }
    }
    return s->field.weather;
}

/* pokemon.effectiveWeather()：field.effectiveWeather() → Mega Sol override
 * （activePokemon=attacker 於 Move/Weather context）→ Utility Umbrella 忽略
 * sun/rain/desolateland/primordialsea。 */
uint8_t mon_effective_weather(const BattleState* s, const MonState* mon,
                              int mega_sol_active) {
    if (mega_sol_active) return WEATHER_SUNNY;
    const uint8_t w = field_effective_weather(s);
    if (mon != NULL && mon->current_item_id == ITEM_UTILITYUMBRELLA &&
        (w == WEATHER_SUNNY || w == WEATHER_RAIN ||
         w == WEATHER_HARSH_SUNSHINE || w == WEATHER_HEAVY_RAIN)) {
        return WEATHER_NONE;
    }
    return w;
}

/* ------------------------------------------------------------------------- */
/* DamageInput 建構（M3b：供 move 管線呼叫 M2 傷害核心）                        */
/* ------------------------------------------------------------------------- */

void mon_build_damage_input(const BattleState* s, const MonState* mon, int side,
                            const StaticDB* db, DamageMon* out) {
    const SpeciesEntry* entry = staticdb_get_species(db, mon->current_species_id, mon->current_forme_id);
    memset(out, 0, sizeof(*out));
    out->level = mon->cfg.level;
    out->types[0] = mon->current_types[0];
    out->types[1] = mon->current_types[1];
    /* base_types = 太晶化前原屬性（getTypes(false, true)） */
    if (entry) {
        out->base_types[0] = entry->types[0];
        out->base_types[1] = entry->types[1];
    } else {
        out->base_types[0] = mon->current_types[0];
        out->base_types[1] = mon->current_types[1];
    }
    /* Roost (moves.ts:15432): removes Flying type for the rest of the turn
     * (type effectiveness + STAB). Tera targets never get VOL_ROOST.
     * Pure Flying becomes Normal (pokemon.ts:2166 getTypes empty → Normal). */
    if ((mon->volatile_flags & VOL_ROOST) != 0u) {
        uint8_t keep[2] = {TYPE_NONE, TYPE_NONE};
        int nk = 0;
        for (int ti2 = 0; ti2 < 2; ti2++) {
            uint8_t tt = out->types[ti2];
            if (tt == TYPE_NONE || tt == TYPE_FLYING) continue;
            if (nk < 2) keep[nk++] = tt;
        }
        if (nk == 0) keep[0] = TYPE_NORMAL;
        out->types[0] = keep[0];
        out->types[1] = keep[1];
        nk = 0;
        keep[0] = keep[1] = TYPE_NONE;
        for (int ti2 = 0; ti2 < 2; ti2++) {
            uint8_t tt = out->base_types[ti2];
            if (tt == TYPE_NONE || tt == TYPE_FLYING) continue;
            if (nk < 2) keep[nk++] = tt;
        }
        if (nk == 0 && (mon->current_types[0] == TYPE_FLYING ||
                        mon->current_types[1] == TYPE_FLYING)) {
            keep[0] = TYPE_NORMAL;
        }
        out->base_types[0] = keep[0];
        out->base_types[1] = keep[1];
    }
    if (mon->volatile_flags & MON_PERM_TERA) {
        out->tera_state = (mon->cfg.tera_type == TYPE_STELLAR) ? TERA_STATE_STELLAR : TERA_STATE_ACTIVE;
    } else {
        out->tera_state = TERA_STATE_NONE;
    }
    out->tera_type = mon->cfg.tera_type;
    out->ability_id = mon_effective_ability(s, mon);
    out->item_id = mon->current_item_id;
    out->species_id = mon->current_species_id;
    out->hp = mon->hp;
    out->max_hp = mon->max_hp;
    memcpy(out->stats, mon->stats, sizeof(out->stats));
    memcpy(out->boosts, mon->boosts, sizeof(out->boosts));
    out->status = mon->status;
    out->gender = mon->cfg.gender;
    out->speed = (uint16_t)mon_calc_speed(s, mon, side, db);
    out->active_turns = mon->vol.active_turns;
    out->stellar_boosted_mask = mon->stellar_boosted_mask;
    /* M3e batch 2：Eviolite 條件（SpeciesEntry bit4 = NFE，champions tier 推導） */
    out->is_nfe = (entry && (entry->species_flags & SPECIES_FLAG_NFE) != 0u) ? 1u : 0u;
    /* Protosynthesis / Quark Drive 最高能力索引（STAT_*：1..5；0 = 未啟用） */
    out->boosted_stat = (uint8_t)(mon->vol.boosted_stat_info & 0x07u);
    uint8_t bv = 0u;
    if ((mon->volatile_flags & VOL_FLASH_FIRE) != 0u) bv |= DMON_VOL_FLAG_FLASHFIRE;
    if ((mon->volatile_flags & VOL_HELPING_HAND) != 0u) bv |= DMON_VOL_FLAG_HELPINGHAND;
    if ((mon->volatile_flags & VOL_HELPING_HAND_2) != 0u) bv |= DMON_VOL_FLAG_HELPINGHAND2;
    if ((mon->volatile_flags & VOL_PROTOSYNTHESIS) != 0u) bv |= DMON_VOL_FLAG_PROTOSYNTHESIS;
    if ((mon->volatile_flags & VOL_QUARK_DRIVE) != 0u) bv |= DMON_VOL_FLAG_QUARKDRIVE;
    if ((mon->volatile_flags & VOL_FOCUS_ENERGY) != 0u) bv |= DMON_VOL_FLAG_FOCUSENERGY;
    if ((mon->volatile_flags & VOL_UNBURDEN) != 0u) bv |= DMON_VOL_FLAG_UNBURDEN;
    out->battle_volatile_flags = bv;
    if (mon->current_ability_id != 0u) {
        /* C5：Gastro Acid / NG / Ability Shield / cantsuppress 已於
         * mon_effective_ability 內處理（保留舊 Gastro 例外檢核由 helper 覆蓋）。 */
        const AbilityEntry* ab = staticdb_get_ability(db, mon->current_ability_id);
        if ((mon->volatile_flags & VOL_GASTRO_ACID) != 0u &&
            !(ab && (ab->effect_flags & ABILITY_FLAG_CANTSUPPRESS))) {
            out->ability_id = 0u;   /* Gastro Acid：特性被抑制（非 cantsuppress） */
        }
    }
}

/* isGrounded()（C1b 全量）：Gravity/Ingrain/Smack Down/Iron Ball 強制接地；
 * Flying type（Roost 當回合移除飛行判定）與 Levitate/Eelevate/Air Balloon
 * 不接地；ab_id 為已考慮 Gastro Acid/Mold 抑制後的有效特性。
 * s 可為 NULL（公開 wrapper 僅跳過 gravity 欄位，仍判 Ingrain/Smack/Iron）。 */
int mon_is_grounded_ctx(const BattleState* s, const MonState* mon,
                        uint16_t ab_id) {
    if (s != NULL && s->field.gravity_turns > 0u) return 1;
    if ((mon->volatile_flags & VOL_INGRAIN) != 0u) return 1;
    if ((mon->volatile_flags & VOL_SMACK_DOWN) != 0u) return 1;
    if (mon->current_item_id == ITEM_IRONBALL) return 1;
    if (mon->current_types[0] == TYPE_FLYING ||
        mon->current_types[1] == TYPE_FLYING) {
        if ((mon->volatile_flags & VOL_ROOST) == 0u) return 0;
    }
    if (ab_id == ABILITY_LEVITATE || ab_id == ABILITY_EELEVATE) return 0;
    if (mon->current_item_id == ITEM_AIRBALLOON) return 0;
    return 1;
}

int mon_is_grounded(const MonState* mon) {
    return mon_is_grounded_ctx(NULL, mon, mon_effective_ability(NULL, mon));
}

void build_damage_input(const BattleState* s,
                        const MonState* attacker, int attacker_side,
                        const MonState* defender, int defender_side,
                        const MoveEntry* mv, uint8_t crit, const StaticDB* db,
                        DamageInput* out) {
    memset(out, 0, sizeof(*out));
    out->db = db;
    mon_build_damage_input(s, attacker, attacker_side, db, &out->attacker);
    mon_build_damage_input(s, defender, defender_side, db, &out->defender);
    /* Mold Breaker / Teravolt / Turboblaze：攻方特性未被抑制時，守方可破特性視為無效
     * （Showdown runEvent：effect.flags.breakable && suppressingAbility）。 */
    {
        const uint16_t aab = out->attacker.ability_id;
        if (aab == ABILITY_MOLDBREAKER || aab == ABILITY_TERAVOLT ||
            aab == ABILITY_TURBOBLAZE) {
            const AbilityEntry* dab = staticdb_get_ability(db, out->defender.ability_id);
            if (dab && (dab->effect_flags & ABILITY_FLAG_BREAKABLE)) {
                out->defender.ability_id = 0u;
            }
        }
    }
    out->move.move_id = mv->move_id;
    out->move.crit = crit;
    out->move.raw_crit = crit;
    /* 固定傷害路徑（M3b/B1）：MoveEntry.effect_id 編碼 → DamageMove.fixed_damage
     * （1=damage:'level'、2=OHKO、100+N=固定常數；damageCallback 系未編碼留 M3c） */
    if (mv->effect_id == 1u) {
        out->move.fixed_damage = DMG_FIXED_LEVEL;
    } else if (mv->effect_id == 2u) {
        out->move.fixed_damage = DMG_FIXED_OHKO;
    } else if (mv->effect_id >= 100u) {
        out->move.fixed_damage = (uint16_t)(mv->effect_id - 100u);
    }
    out->move.type_override = TYPE_NONE;
    out->move.category_override = 0xFF;
    /* Liquid Voice (abilities.ts)：sound 招式 by Liquid Voice holder →
     * Water type（champions 無 dynamax；Gastro Acid 已於 mon_build 歸零）。 */
    if (out->attacker.ability_id == ABILITY_LIQUIDVOICE &&
        (mv->effect_flags & MOVE_FLAG_SOUND) != 0u) {
        out->move.type_override = TYPE_WATER;
    }
    /* Weather Ball (moves.ts:20699): type/BP depends on effective weather
     * (C1c: Cloud Nine/Air Lock suppress field weather, Utility Umbrella
     * ignores sun/rain for holder, Mega Sol forces sunnyday). */
    const int att_megasol = (out->attacker.ability_id == ABILITY_MEGASOL);
    out->field.weather_suppressed =
        (uint8_t)(field_effective_weather(s) != s->field.weather ? 1u : 0u);
    out->field.attacker_megasol = (uint8_t)(att_megasol ? 1u : 0u);
    out->field.attacker_umbrella =
        (uint8_t)(attacker->current_item_id == ITEM_UTILITYUMBRELLA ? 1u : 0u);
    out->field.defender_umbrella =
        (uint8_t)(defender->current_item_id == ITEM_UTILITYUMBRELLA ? 1u : 0u);
    if (mv->move_id == MOVE_WEATHERBALL) {
        switch (mon_effective_weather(s, attacker, att_megasol)) {
        case WEATHER_SUNNY:
        case WEATHER_HARSH_SUNSHINE:
            out->move.type_override = TYPE_FIRE;
            out->move.base_power_override = 100u;
            break;
        case WEATHER_RAIN:
        case WEATHER_HEAVY_RAIN:
            out->move.type_override = TYPE_WATER;
            out->move.base_power_override = 100u;
            break;
        case WEATHER_SANDSTORM:
            out->move.type_override = TYPE_ROCK;
            out->move.base_power_override = 100u;
            break;
        case WEATHER_SNOW:
            out->move.type_override = TYPE_ICE;
            out->move.base_power_override = 100u;
            break;
        default:
            break;
        }
    }
    /* Terrain Pulse (moves.ts:19272): grounded attacker gets terrain type and
     * basePower 100 when any terrain is active; Flying/Levitate/Air Balloon
     * stays Normal 50. */
    if (mv->move_id == MOVE_TERRAINPULSE &&
        s->field.terrain != TERRAIN_NONE &&
        mon_is_grounded_ctx(s, attacker, out->attacker.ability_id)) {
        switch (s->field.terrain) {
        case TERRAIN_ELECTRIC: out->move.type_override = TYPE_ELECTRIC; break;
        case TERRAIN_GRASSY: out->move.type_override = TYPE_GRASS; break;
        case TERRAIN_PSYCHIC: out->move.type_override = TYPE_PSYCHIC; break;
        case TERRAIN_MISTY: out->move.type_override = TYPE_FAIRY; break;
        default: break;
        }
        out->move.base_power_override = 100u;
    }
    /* Last Respects（vendor moves.js basePowerCallback）：
     * basePower = 50 + 50 * side.totalFainted（計算時 fainted 含 hp=0/
     * PERM_FAINTED；空 species 槽不計）。 */
    if (mv->move_id == MOVE_LASTRESPECTS) {
        int total_fainted = 0;
        for (int t = 0; t < TEAM_SIZE; t++) {
            const MonState* tm = &s->mons[attacker_side][t];
            if (tm->cfg.species_id == 0u) continue;
            if (tm->hp == 0u ||
                (tm->volatile_flags & MON_PERM_FAINTED) != 0u) {
                total_fainted++;
            }
        }
        out->move.base_power_override =
            (uint16_t)(50 + 50 * total_fainted);
    }
    int att_slot = -1, def_slot = -1;
    for (int sl = 0; sl < 2; sl++) {
        const int8_t ati = s->active_slots[attacker_side][sl];
        if (ati >= 0 && &s->mons[attacker_side][ati] == attacker) att_slot = sl;
        const int8_t dti = s->active_slots[defender_side][sl];
        if (dti >= 0 && &s->mons[defender_side][dti] == defender) def_slot = sl;
    }
    if (att_slot >= 0) {
        const int8_t ai = s->active_slots[attacker_side][1 - att_slot];
        if (ai >= 0 && s->mons[attacker_side][ai].hp > 0u &&
            (s->mons[attacker_side][ai].volatile_flags & MON_PERM_FAINTED) == 0u) {
            const MonState* ally = &s->mons[attacker_side][ai];
            const uint16_t aab = mon_effective_ability(s, ally);
            out->field.attacker_ally_ability_id = aab;
            out->field.attacker_ally_speed =
                (uint16_t)mon_calc_speed(s, ally, attacker_side, db);
        }
    }
    if (def_slot >= 0) {
        const int8_t di = s->active_slots[defender_side][1 - def_slot];
        if (di >= 0 && s->mons[defender_side][di].hp > 0u &&
            (s->mons[defender_side][di].volatile_flags & MON_PERM_FAINTED) == 0u) {
            const MonState* ally = &s->mons[defender_side][di];
            const uint16_t dab = mon_effective_ability(s, ally);
            out->field.defender_ally_ability_id = dab;
            out->field.defender_ally_speed =
                (uint16_t)mon_calc_speed(s, ally, defender_side, db);
        }
    }
    out->move.override_offensive_stat = DMG_STAT_OVERRIDE_NONE;
    out->move.override_defensive_stat = DMG_STAT_OVERRIDE_NONE;
    out->field.weather = s->field.weather;
    out->field.terrain = s->field.terrain;
    out->field.doubles = 1;
    out->field.defender_screens = 0;
    const SideState* def_side = &s->sides[defender_side];
    if (def_side->reflect_turns > 0u) out->field.defender_screens |= SCREEN_REFLECT;
    if (def_side->light_screen_turns > 0u) out->field.defender_screens |= SCREEN_LIGHT_SCREEN;
    if (def_side->aurora_veil_turns > 0u) out->field.defender_screens |= SCREEN_AURORA_VEIL;
    out->field.attacker_grounded =
        (uint8_t)mon_is_grounded_ctx(s, attacker, out->attacker.ability_id);
    out->field.defender_grounded =
        (uint8_t)mon_is_grounded_ctx(s, defender, out->defender.ability_id);
    /* 戰鬥易變旗標子集（DMON_VOL_FLAG_*；M3c-3） */
    if ((attacker->volatile_flags & VOL_FLASH_FIRE) != 0u) {
        out->attacker.battle_volatile_flags |= DMON_VOL_FLAG_FLASHFIRE;
    }
    if ((attacker->volatile_flags & VOL_HELPING_HAND) != 0u) {
        out->attacker.battle_volatile_flags |= DMON_VOL_FLAG_HELPINGHAND;
    }
    if ((attacker->volatile_flags & VOL_HELPING_HAND_2) != 0u) {
        out->attacker.battle_volatile_flags |= DMON_VOL_FLAG_HELPINGHAND2;
    }
    /* M3c 範圍外（恒 0）：ally/ruin 類修正（案例不使用） */
}
