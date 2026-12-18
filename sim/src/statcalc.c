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
}

/* ------------------------------------------------------------------------- */
/* 實算速度                                                                    */
/* ------------------------------------------------------------------------- */

int32_t mon_calc_speed(const BattleState* s, const MonState* mon, int side, const StaticDB* db) {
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
    const uint16_t abid = mon->current_ability_id;
    const uint16_t itid = mon->current_item_id;
    const AbilityEntry* ab = staticdb_get_ability(db, abid);
    const int ignored = (mon->volatile_flags & VOL_GASTRO_ACID) != 0 &&
                        !(ab && (ab->effect_flags & ABILITY_FLAG_CANTSUPPRESS));

    /* --- priority 0、holder speed > 0：ability（subOrder 7）→ item（subOrder 8）--- */
    if (!ignored && abid != ABILITY_NONE) {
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
