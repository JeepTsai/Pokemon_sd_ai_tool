/*
 * effects.c — 傷害相關效果 Hook（M2a 基本集）
 *
 * 全部 Hook 之條件與套用順序 1:1 對照 data/vendor/pokemon-showdown 的
 * data/abilities.ts / data/items.ts / data/conditions.ts（champions mod 後），
 * 事件 handler 排序遵循 Battle.runEvent → speedSort：
 *   priority 降冪 → 持有者 speed 降冪 → subOrder 升冪（Condition 2 / Side 4 /
 *   Weather 5 / Ability 7 / Item 8），同 holder 內 ability 先於 item。
 * 4096 定點鏈式語意與 Battle.chainModify / finalModify 完全一致。
 *
 * M2a 尚未回填 staticdb effect_id/event_mask；此檔以 registry ID 條件判斷，
 * M2b 接上 .rodata 分發表時僅重寫內部、不動 damage.h ABI。
 */
#include <stdint.h>
#include <string.h>

#include "effects.h"
#include "registry_ids.h"

/* ------------------------------------------------------------------ */
/* 4096 定點數工具                                                      */
/* ------------------------------------------------------------------ */

static inline uint32_t tr32(uint64_t x) {
    /* Showdown Utils.trunc：num >>> 0（正值時 = floor；溢位時 mod 2^32） */
    return (uint32_t)x;
}

uint32_t effect_modify_frac(uint32_t value, int32_t num, int32_t den) {
    /* Showdown Battle.modify(value, num, den)：
     *   modifier = tr(num * 4096 / den)
     *   return tr((tr(value * modifier) + 2048 - 1) / 4096)   ← 常數 +2047 */
    uint64_t modifier = (uint64_t)(uint32_t)num * 4096u / (uint64_t)(uint32_t)den;
    uint64_t product = (uint64_t)value * modifier;
    return (uint32_t)((tr32(product) + 2047u) / 4096u);
}

uint32_t effect_modify(uint32_t value, uint32_t mod_4096) {
    uint64_t product = (uint64_t)value * mod_4096;
    return (uint32_t)((tr32(product) + 2047u) / 4096u);
}

int32_t effect_chain(int32_t acc, int32_t num, int32_t den) {
    /* Showdown Battle.chainModify：
     *   nextMod = tr(num * 4096 / den)
     *   event.modifier = ((previousMod * nextMod + 2048) >> 12) / 4096
     * previousMod/nextMod 均為 4096 定點整數，故 acc 即 ((acc*next + 2048) >> 12)。 */
    uint64_t next = (uint64_t)(uint32_t)num * 4096u / (uint64_t)(uint32_t)den;
    uint64_t prev = (uint64_t)(uint32_t)acc;
    return (int32_t)((prev * next + 2048u) >> 12);
}

uint32_t effect_final(uint32_t value, int32_t acc) {
    if (acc == 4096) return value;   /* modify(value, 1) 恆等（tr(value*4096)+2047)/4096 = value） */
    return effect_modify(value, (uint32_t)acc);
}

/* ------------------------------------------------------------------ */
/* 小工具                                                               */
/* ------------------------------------------------------------------ */

static inline const DamageMon* attacker_mon(const EffectCtx* ctx) { return &ctx->in->attacker; }
static inline const DamageMon* defender_mon(const EffectCtx* ctx) { return &ctx->in->defender; }

static inline int has_type(const uint8_t types[2], uint8_t type) {
    return types[0] == type || types[1] == type;
}

static inline int has_flag(const EffectCtx* ctx, uint32_t flag) {
    uint32_t flags = ctx->in->move.effect_flags_override;
    if (flags == 0 && ctx->move_entry != NULL) flags = ctx->move_entry->effect_flags;
    return (flags & flag) != 0;
}

/* --- M2b-5 event_mask Fast-Path Skip：查 staticdb 之 EVT_* 位元遮罩 --- */

static uint32_t ability_evt_mask(const DamageInput* in, const DamageMon* mon) {
    const AbilityEntry* e = (in->db != NULL) ? staticdb_get_ability(in->db, mon->ability_id) : NULL;
    return e ? e->event_mask : 0;
}

static uint32_t item_evt_mask(const DamageInput* in, const DamageMon* mon) {
    const ItemEntry* e = (in->db != NULL) ? staticdb_get_item(in->db, mon->item_id) : NULL;
    return e ? e->event_mask : 0;
}

static inline uint8_t move_type(const EffectCtx* ctx) { return ctx->move_type; }
static inline uint8_t move_category(const EffectCtx* ctx) { return ctx->move_category; }

/* C1c 天氣抑制：field.isWeather（field.effectiveWeather）與
 * pokemon.effectiveWeather（Mega Sol/Utility Umbrella）之分。 */
static inline uint8_t dmg_field_weather_eff(const DamageInput* in) {
    return in->field.weather_suppressed ? (uint8_t)WEATHER_NONE : in->field.weather;
}
static inline uint8_t dmg_mon_weather_eff(const DamageInput* in, int for_attacker) {
    if (in->field.attacker_megasol) return (uint8_t)WEATHER_SUNNY;
    uint8_t w = dmg_field_weather_eff(in);
    const uint8_t umb = for_attacker ? in->field.attacker_umbrella
                                     : in->field.defender_umbrella;
    if (umb && (w == WEATHER_SUNNY || w == WEATHER_RAIN ||
                w == WEATHER_HARSH_SUNSHINE || w == WEATHER_HEAVY_RAIN)) {
        return (uint8_t)WEATHER_NONE;
    }
    return w;
}

/* ------------------------------------------------------------------ */
/* BasePower 事件                                                       */
/* ------------------------------------------------------------------ */

/* 屬性變化特性例外清單（onModifyType noModifyType，除 Normalize 額外含 hiddenpower） */
static int typechanger_exception(uint16_t move_id, int is_normalize) {
    switch (move_id) {
    case MOVE_JUDGMENT:
    case MOVE_MULTIATTACK:
    case MOVE_NATURALGIFT:
    case MOVE_REVELATIONDANCE:
    case MOVE_TECHNOBLAST:
    case MOVE_TERRAINPULSE:
    case MOVE_WEATHERBALL:
        return 1;
    case MOVE_HIDDENPOWER:
        return is_normalize;
    default:
        return 0;
    }
}

/* 屬性強化道具表（onBasePowerPriority 15，[4915,4096]；species 限定者另標） */
typedef struct {
    uint16_t item_id;
    uint8_t  type;
    uint16_t species_a;   /* 0 = 不限物種 */
    uint16_t species_b;
} TypeBoostItem;

static const TypeBoostItem TYPE_BOOST_ITEMS[] = {
    { ITEM_CHARCOAL,     TYPE_FIRE,     0, 0 },
    { ITEM_MYSTICWATER,  TYPE_WATER,    0, 0 },
    { ITEM_NEVERMELTICE, TYPE_ICE,      0, 0 },
    { ITEM_MAGNET,       TYPE_ELECTRIC, 0, 0 },
    { ITEM_MIRACLESEED,  TYPE_GRASS,    0, 0 },
    { ITEM_BLACKBELT,    TYPE_FIGHTING, 0, 0 },
    { ITEM_BLACKGLASSES, TYPE_DARK,     0, 0 },
    { ITEM_SHARPBEAK,    TYPE_FLYING,   0, 0 },
    { ITEM_SILVERPOWDER, TYPE_BUG,      0, 0 },
    { ITEM_HARDSTONE,    TYPE_ROCK,     0, 0 },
    { ITEM_SOFTSAND,     TYPE_GROUND,   0, 0 },
    { ITEM_POISONBARB,   TYPE_POISON,   0, 0 },
    { ITEM_SPELLTAG,     TYPE_GHOST,    0, 0 },
    { ITEM_TWISTEDSPOON, TYPE_PSYCHIC,  0, 0 },
    { ITEM_DRAGONFANG,   TYPE_DRAGON,   0, 0 },
    { ITEM_METALCOAT,    TYPE_STEEL,    0, 0 },
    { ITEM_SILKSCARF,    TYPE_NORMAL,   0, 0 },
    { ITEM_FAIRYFEATHER, TYPE_FAIRY,    0, 0 },
    { ITEM_ODDINCENSE,   TYPE_PSYCHIC,  0, 0 },
    { ITEM_ROCKINCENSE,  TYPE_ROCK,     0, 0 },
    { ITEM_ROSEINCENSE,  TYPE_GRASS,    0, 0 },
    { ITEM_SEAINCENSE,   TYPE_WATER,    0, 0 },
    { ITEM_WAVEINCENSE,  TYPE_WATER,    0, 0 },
    { ITEM_FLAMEPLATE,   TYPE_FIRE,     0, 0 },
    { ITEM_SPLASHPLATE,  TYPE_WATER,    0, 0 },
    { ITEM_ZAPPLATE,     TYPE_ELECTRIC, 0, 0 },
    { ITEM_MEADOWPLATE,  TYPE_GRASS,    0, 0 },
    { ITEM_ICICLEPLATE,  TYPE_ICE,      0, 0 },
    { ITEM_FISTPLATE,    TYPE_FIGHTING, 0, 0 },
    { ITEM_TOXICPLATE,   TYPE_POISON,   0, 0 },
    { ITEM_EARTHPLATE,   TYPE_GROUND,   0, 0 },
    { ITEM_SKYPLATE,     TYPE_FLYING,   0, 0 },
    { ITEM_MINDPLATE,    TYPE_PSYCHIC,  0, 0 },
    { ITEM_INSECTPLATE,  TYPE_BUG,      0, 0 },
    { ITEM_STONEPLATE,   TYPE_ROCK,     0, 0 },
    { ITEM_SPOOKYPLATE,  TYPE_GHOST,    0, 0 },
    { ITEM_DRACOPLATE,   TYPE_DRAGON,   0, 0 },
    { ITEM_DREADPLATE,   TYPE_DARK,     0, 0 },
    { ITEM_IRONPLATE,    TYPE_STEEL,    0, 0 },
    { ITEM_PIXIEPLATE,   TYPE_FAIRY,    0, 0 },
    /* 神獸限定寶珠（species 條件；同 item 支援兩屬性 → 多筆） */
    { ITEM_ADAMANTORB,   TYPE_STEEL,    483, 0 },
    { ITEM_ADAMANTORB,   TYPE_DRAGON,   483, 0 },
    { ITEM_LUSTROUSORB,  TYPE_WATER,    484, 0 },
    { ITEM_LUSTROUSORB,  TYPE_DRAGON,   484, 0 },
    { ITEM_GRISEOUSORB,  TYPE_GHOST,    487, 0 },
    { ITEM_GRISEOUSORB,  TYPE_DRAGON,   487, 0 },
    { ITEM_SOULDEW,      TYPE_PSYCHIC,  380, 381 },
    { ITEM_SOULDEW,      TYPE_DRAGON,   380, 381 },
};

static int type_boost_item_match(const DamageMon* holder, uint8_t move_type) {
    size_t i;
    for (i = 0; i < sizeof(TYPE_BOOST_ITEMS) / sizeof(TYPE_BOOST_ITEMS[0]); i++) {
        const TypeBoostItem* e = &TYPE_BOOST_ITEMS[i];
        if (e->item_id != holder->item_id) continue;
        if (e->type != move_type) continue;
        if (e->species_a != 0 && holder->species_id != e->species_a &&
            holder->species_id != e->species_b) continue;
        return 1;
    }
    return 0;
}

/* 屬性變化特性 → 目標屬性；回傳 1 = 該特性存在 */
static int typechanger_type(uint16_t ability_id, uint8_t* out) {
    switch (ability_id) {
    case ABILITY_PIXILATE:    *out = TYPE_FAIRY;    return 1;
    case ABILITY_AERILATE:    *out = TYPE_FLYING;   return 1;
    case ABILITY_REFRIGERATE: *out = TYPE_ICE;      return 1;
    case ABILITY_GALVANIZE:   *out = TYPE_ELECTRIC; return 1;
    case ABILITY_NORMALIZE:   *out = TYPE_NORMAL;   return 1;
    default: return 0;
    }
}

uint32_t effects_base_power(EffectCtx* ctx, uint32_t base_power) {
    const DamageMon* atk = attacker_mon(ctx);
    const DamageMon* def = defender_mon(ctx);
    const MoveEntry* entry = ctx->move_entry;
    uint32_t bp = base_power;
    int32_t acc = 4096;

    /* Fast-Path Skip：招式/攻方特性/攻方道具皆無 BasePower 類 hook 且無場地與寶石 volatile → 直接回傳 */
    {
        uint32_t mask = (entry != NULL) ? entry->event_mask : 0;
        mask |= ability_evt_mask(ctx->in, atk);
        mask |= item_evt_mask(ctx->in, atk);
        if (ctx->in->field.terrain == TERRAIN_NONE &&
            !atk->gem_active &&
            (atk->battle_volatile_flags &
             (DMON_VOL_FLAG_HELPINGHAND | DMON_VOL_FLAG_HELPINGHAND2)) == 0u &&
            !(mask & EVT_ON_BASE_POWER)) {
            return bp;
        }
    }

    /* --- priority 30：Technician（檢查用 bp = modify(bp, 目前 acc)；首位時 = bp 本身） --- */
    if (atk->ability_id == ABILITY_TECHNICIAN) {
        if (effect_modify(bp, (uint32_t)acc) <= 60) {
            acc = effect_chain(acc, 3, 2);
        }
    }

    /* --- priority 24：Rivalry（雙方皆有性別；同 → 1.25x，異 → 0.75x） --- */
    if (atk->ability_id == ABILITY_RIVALRY &&
        atk->gender != GENDER_NONE && def->gender != GENDER_NONE) {
        if (atk->gender == def->gender) {
            acc = effect_chain(acc, 5, 4);
        } else {
            acc = effect_chain(acc, 3, 4);
        }
    }

    /* --- priority 23：屬性變化特性 / Iron Fist / Reckless --- */
    if (entry != NULL && entry->type == TYPE_NORMAL) {
        uint8_t changed = 0;
        if (typechanger_type(atk->ability_id, &changed) &&
            ctx->move_type == changed &&
            !typechanger_exception(entry->move_id, atk->ability_id == ABILITY_NORMALIZE) &&
            !(entry->move_id == MOVE_TERABLAST && atk->tera_state != TERA_STATE_NONE)) {
            /* Showdown onModifyMove 已將 move.type 改為能力屬性；
             * 本函式不重複改型（ctx->move_type 由輸入解析決定），僅補 1.2x 威力。 */
            acc = effect_chain(acc, 4915, 4096);
        }
    }
    if (atk->ability_id == ABILITY_IRONFIST && has_flag(ctx, MOVE_FLAG_PUNCH)) {
        acc = effect_chain(acc, 4915, 4096);
    }
    if (atk->ability_id == ABILITY_RECKLESS && entry != NULL &&
        ((entry->recoil_drain_pct & MOVE_RECOIL_FLAG) || (entry->crit_multihit & 0x08))) {
        /* hasCrashDamage（飛膝踢/HJK/超級電擊砲）由 staticdb crit_multihit bit3 編碼 */
        acc = effect_chain(acc, 4915, 4096);
    }
    /* priority 23（item）：Punching Glove（punch [4506,4096]；onModifyMove 已移除 contact）
     * 同 priority 時 Showdown 同 holder 為 ability(subOrder 7) 先於 item(subOrder 8) */
    if (atk->item_id == ITEM_PUNCHINGGLOVE && has_flag(ctx, MOVE_FLAG_PUNCH)) {
        acc = effect_chain(acc, 4506, 4096);
    }

    /* --- priority 21：Tough Claws / Analytic / Sheer Force / Sand Force / Supreme Overlord --- */
    if (atk->ability_id == ABILITY_TOUGHCLAWS && has_flag(ctx, MOVE_FLAG_CONTACT)) {
        acc = effect_chain(acc, 5325, 4096);
    }
    if (atk->ability_id == ABILITY_ANALYTIC && ctx->in->move.analytic_active) {
        acc = effect_chain(acc, 5325, 4096);
    }
    if (atk->ability_id == ABILITY_SHEERFORCE && ctx->in->move.sheer_force_boosted) {
        acc = effect_chain(acc, 5325, 4096);
    }
    if (atk->ability_id == ABILITY_SANDFORCE &&
        dmg_field_weather_eff(ctx->in) == WEATHER_SANDSTORM &&
        (move_type(ctx) == TYPE_ROCK || move_type(ctx) == TYPE_GROUND || move_type(ctx) == TYPE_STEEL)) {
        acc = effect_chain(acc, 5325, 4096);
    }
    if (atk->ability_id == ABILITY_SUPREMEOVERLORD && atk->fallen >= 1 && atk->fallen <= 5) {
        static const uint16_t POW_MOD[6] = { 4096, 4506, 4915, 5325, 5734, 6144 };
        acc = effect_chain(acc, POW_MOD[atk->fallen], 4096);
    }

    /* --- priority 19：Strong Jaw / Mega Launcher / Sharpness / Toxic Boost / Flare Boost --- */
    if (atk->ability_id == ABILITY_STRONGJAW && has_flag(ctx, MOVE_FLAG_BITE)) {
        acc = effect_chain(acc, 3, 2);
    }
    if (atk->ability_id == ABILITY_MEGALAUNCHER && has_flag(ctx, MOVE_FLAG_PULSE)) {
        acc = effect_chain(acc, 3, 2);
    }
    if (atk->ability_id == ABILITY_SHARPNESS && has_flag(ctx, MOVE_FLAG_SLICING)) {
        acc = effect_chain(acc, 3, 2);
    }
    if (atk->ability_id == ABILITY_TOXICBOOST && move_category(ctx) == CATEGORY_PHYSICAL &&
        (atk->status & (STATUS_PSN | STATUS_TOX))) {
        /* champions mod：Toxic Boost 為 chainModify(2)（主線為 1.5x） */
        acc = effect_chain(acc, 2, 1);
    }
    /* 複驗 B3：BRN 位元在 tox stage≥8 被計數位元撞上——帶 !TOX 謂詞。 */
    if (atk->ability_id == ABILITY_FLAREBOOST && move_category(ctx) == CATEGORY_SPECIAL &&
        (atk->status & STATUS_BRN) != 0u && (atk->status & STATUS_TOX) == 0u) {
        acc = effect_chain(acc, 3, 2);
    }

    /* --- priority 16：Muscle Band（物理）/ Wise Glasses（特殊）→ [4505,4096] --- */
    if (atk->item_id == ITEM_MUSCLEBAND && move_category(ctx) == CATEGORY_PHYSICAL) {
        acc = effect_chain(acc, 4505, 4096);
    }
    if (atk->item_id == ITEM_WISEGLASSES && move_category(ctx) == CATEGORY_SPECIAL) {
        acc = effect_chain(acc, 4505, 4096);
    }

    /* --- priority 15：屬性強化道具 → [4915,4096] --- */
    if (type_boost_item_match(atk, move_type(ctx))) {
        acc = effect_chain(acc, 4915, 4096);
    }

    /* --- priority 14：屬性寶石 volatile（gem）→ [5325,4096] --- */
    if (atk->gem_active) {
        acc = effect_chain(acc, 5325, 4096);
    }

    /* --- priority 10：Helping Hand volatile condition onBasePower ---
     * onStart multiplier=1.5；onRestart multiplier*=1.5 → 2.25
     * （chainModify(this.effectState.multiplier)）。 */
    if (atk->battle_volatile_flags & DMON_VOL_FLAG_HELPINGHAND) {
        if (atk->battle_volatile_flags & DMON_VOL_FLAG_HELPINGHAND2) {
            acc = effect_chain(acc, 9216, 4096);
        } else {
            acc = effect_chain(acc, 6144, 4096);
        }
    }

    /* --- priority 7：Punk Rock（sound）→ [5325,4096] --- */
    if (atk->ability_id == ABILITY_PUNKROCK && has_flag(ctx, MOVE_FLAG_SOUND)) {
        acc = effect_chain(acc, 5325, 4096);
    }

    /* --- priority 6：場地（Terrain condition onBasePowerPriority 6） --- */
    switch (ctx->in->field.terrain) {
    case TERRAIN_ELECTRIC:
        if (move_type(ctx) == TYPE_ELECTRIC && ctx->in->field.attacker_grounded) {
            acc = effect_chain(acc, 5325, 4096);
        }
        break;
    case TERRAIN_GRASSY:
        /* weakenedMoves 先判斷（earthquake/bulldoze/magnitude 且守方接地 → 0.5x） */
        if ((entry != NULL && (entry->move_id == MOVE_EARTHQUAKE ||
                               entry->move_id == MOVE_BULLDOZE ||
                               entry->move_id == MOVE_MAGNITUDE)) &&
            ctx->in->field.defender_grounded) {
            acc = effect_chain(acc, 1, 2);
        } else if (move_type(ctx) == TYPE_GRASS && ctx->in->field.attacker_grounded) {
            acc = effect_chain(acc, 5325, 4096);
        }
        break;
    case TERRAIN_PSYCHIC:
        if (move_type(ctx) == TYPE_PSYCHIC && ctx->in->field.attacker_grounded) {
            acc = effect_chain(acc, 5325, 4096);
        }
        break;
    case TERRAIN_MISTY:
        if (move_type(ctx) == TYPE_DRAGON && ctx->in->field.defender_grounded) {
            acc = effect_chain(acc, 1, 2);
        }
        break;
    default:
        break;
    }

    /* --- priority 0：招式自身 onBasePower（subOrder 0，最後套用） ---
     * Facade（champions mod）：攻方帶異常（非睡眠）→ chainModify(2)
     * Brine：守方 HP ≤ 半 → chainModify(2)
     * Electro Ball（champions mod）：命中超倍 → chainModify([5461,4096]) */
    /* Facade（champions mod）：攻方 brn/par/psn/tox → chainModify(2)。
     * 精確旗標判定：frz 不加成（Showdown facade 條件不含 frz）；slp 不行動
     * 不觸發。原 `!(status & MASK)` 寫法對 tox（帶 stage 計數位）誤判為
     * 「無異常」→ 漏加成（M3d-1 修復）。 */
    if (entry != NULL && entry->move_id == MOVE_FACADE &&
        (atk->status & (STATUS_BRN | STATUS_PAR | STATUS_PSN | STATUS_TOX)) != 0u) {
        acc = effect_chain(acc, 2, 1);
    }
    if (entry != NULL && entry->move_id == MOVE_BRINE &&
        (uint32_t)def->hp * 2u <= (uint32_t)def->max_hp) {
        acc = effect_chain(acc, 2, 1);
    }
    if (entry != NULL && entry->move_id == MOVE_ELECTROBALL && ctx->type_mod > 0) {
        acc = effect_chain(acc, 5461, 4096);
    }
    if (entry != NULL && entry->move_id == MOVE_KNOCKOFF &&
        def->item_id != 0) {
        /* TakeItem 否決（黏著 etc.）由 M3 命中管線處理；此處僅看守方持物 */
        acc = effect_chain(acc, 3, 2);
    }
    if (entry != NULL && (entry->move_id == MOVE_FUSIONFLARE ||
                          entry->move_id == MOVE_FUSIONBOLT) &&
        ctx->in->move.companion_used) {
        acc = effect_chain(acc, 2, 1);
    }

    bp = effect_final(bp, acc);
    if (bp == 0) return 0;
    if (bp < 1) bp = 1;
    return bp;
}

/* ------------------------------------------------------------------ */
/* 進攻端能力值修正：ModifyAtk / ModifySpA + onSourceModifyAtk / SpA      */
/* ------------------------------------------------------------------ */

int32_t effects_modify_attack(const EffectCtx* ctx, int32_t atk_in, int is_special) {
    const DamageMon* atk = attacker_mon(ctx);
    const DamageMon* def = defender_mon(ctx);
    int32_t stat = atk_in;
    int32_t acc = 4096;
    uint32_t evt = ability_evt_mask(ctx->in, atk) | item_evt_mask(ctx->in, atk) |
                   ability_evt_mask(ctx->in, def);
    /* Fast-Path Skip：三方皆無進攻端能力修正 hook（含場地級 Ruin 除外）→ 僅 Hustle 系
     * 直改與 Weather 進攻修正不存在於此事件；直接回傳。
     * 例外：Flash Fire volatile（condition 子物件之 onModifyAtk/SpA——複驗員 B11） */
    if (!(evt & (EVT_ON_MODIFY_ATK | EVT_ON_MODIFY_SPA)) &&
        ctx->in->field.ruin_atk_speed == 0 && ctx->in->field.ruin_spa_speed == 0 &&
        ctx->in->field.attacker_ally_ability_id != ABILITY_FLOWERGIFT &&
        (atk->battle_volatile_flags &
         (DMON_VOL_FLAG_PROTOSYNTHESIS | DMON_VOL_FLAG_QUARKDRIVE)) == 0u &&
        !(atk->ability_id == ABILITY_FLASHFIRE &&
          (atk->battle_volatile_flags & DMON_VOL_FLAG_FLASHFIRE) != 0u)) {
        return atk_in;
    }

    /* ---- onSourceModifyAtk（priority 6，僅物理）／onSourceModifySpA（priority 5）----
     *   Thick Fat（Ice/Fire 0.5x）、Heatproof（Fire 0.5x）、Purifying Salt（Ghost 0.5x） */
    if (def->ability_id == ABILITY_THICKFAT &&
        (move_type(ctx) == TYPE_ICE || move_type(ctx) == TYPE_FIRE)) {
        acc = effect_chain(acc, 1, 2);
    }
    if (def->ability_id == ABILITY_HEATPROOF && move_type(ctx) == TYPE_FIRE) {
        acc = effect_chain(acc, 1, 2);
    }
    if (def->ability_id == ABILITY_PURIFYINGSALT && move_type(ctx) == TYPE_GHOST) {
        acc = effect_chain(acc, 1, 2);
    }

    /* ---- priority 5：攻方特性 / 守方 Water Bubble（Fire 0.5x）---- */
    if (def->ability_id == ABILITY_WATERBUBBLE && move_type(ctx) == TYPE_FIRE) {
        acc = effect_chain(acc, 1, 2);
    }
        /* 攻方 onModifyAtk/SpA prio 5 */
        if (atk->ability_id == ABILITY_HUGEPOWER || atk->ability_id == ABILITY_PUREPOWER) {
            acc = effect_chain(acc, 2, 1);
        }
        if (atk->ability_id == ABILITY_GUTS && atk->status != 0) {
            acc = effect_chain(acc, 3, 2);
        }
        if ((atk->ability_id == ABILITY_BLAZE   && move_type(ctx) == TYPE_FIRE) ||
            (atk->ability_id == ABILITY_TORRENT && move_type(ctx) == TYPE_WATER) ||
            (atk->ability_id == ABILITY_OVERGROW && move_type(ctx) == TYPE_GRASS) ||
            (atk->ability_id == ABILITY_SWARM   && move_type(ctx) == TYPE_BUG)) {
            if ((uint32_t)atk->hp * 3u <= (uint32_t)atk->max_hp) {
                acc = effect_chain(acc, 3, 2);
            }
        }
        if (atk->ability_id == ABILITY_DEFEATIST &&
            (uint32_t)atk->hp * 2u <= (uint32_t)atk->max_hp) {
            acc = effect_chain(acc, 1, 2);
        }
        if (atk->ability_id == ABILITY_HUSTLE) {
            /* Showdown：return this.modify(atk, 1.5)（直接取整，非鏈式） */
            stat = (int32_t)effect_modify_frac((uint32_t)stat, 3, 2);
        }
        if (atk->ability_id == ABILITY_STAKEOUT && def->active_turns == 0) {
            acc = effect_chain(acc, 2, 1);
        }
        if (atk->ability_id == ABILITY_SLOWSTART && atk->active_turns < 5) {
            acc = effect_chain(acc, 1, 2);
        }
        if ((atk->ability_id == ABILITY_DRAGONSMAW && move_type(ctx) == TYPE_DRAGON) ||
            (atk->ability_id == ABILITY_ROCKYPAYLOAD && move_type(ctx) == TYPE_ROCK) ||
            (atk->ability_id == ABILITY_STEELWORKER  && move_type(ctx) == TYPE_STEEL)) {
            acc = effect_chain(acc, 3, 2);
        }
        if (atk->ability_id == ABILITY_TRANSISTOR && move_type(ctx) == TYPE_ELECTRIC) {
            acc = effect_chain(acc, 5325, 4096);
        }
        /* Flash Fire volatile（被火招命中後；onModifyAtk/SpAPriority 5）：
         * 持有者攻擊 Fire 招 → chainModify 1.5 */
        if (atk->ability_id == ABILITY_FLASHFIRE &&
            (atk->battle_volatile_flags & DMON_VOL_FLAG_FLASHFIRE) != 0u &&
            move_type(ctx) == TYPE_FIRE) {
            acc = effect_chain(acc, 3, 2);
        }
        if (atk->ability_id == ABILITY_ORICHALCUMPULSE &&
            (dmg_mon_weather_eff(ctx->in, 1) == WEATHER_SUNNY ||
             dmg_mon_weather_eff(ctx->in, 1) == WEATHER_HARSH_SUNSHINE)) {
            acc = effect_chain(acc, 5461, 4096);
        }
        /* Protosynthesis / Quark Drive condition（onModifyAtk/SpAPriority 5；
         * 需持有者未 ignoringAbility → DamageMon.ability_id 已被 Gastro 歸零時視為忽略） */
        if (atk->ability_id != 0u &&
            (atk->battle_volatile_flags &
             (DMON_VOL_FLAG_PROTOSYNTHESIS | DMON_VOL_FLAG_QUARKDRIVE)) != 0u) {
            if ((!is_special && atk->boosted_stat == STAT_ATK) ||
                (is_special && atk->boosted_stat == STAT_SPA)) {
                acc = effect_chain(acc, 5325, 4096);
            }
        }
        if (is_special) {
            if (atk->ability_id == ABILITY_SOLARPOWER &&
                (dmg_mon_weather_eff(ctx->in, 1) == WEATHER_SUNNY ||
                 dmg_mon_weather_eff(ctx->in, 1) == WEATHER_HARSH_SUNSHINE)) {
                acc = effect_chain(acc, 3, 2);
            }
            if (atk->ability_id == ABILITY_HADRONENGINE &&
                ctx->in->field.terrain == TERRAIN_ELECTRIC) {
                acc = effect_chain(acc, 5461, 4096);
            }
        }

    /* priority 3：Flower Gift（隊友 Cherrim 晴天 → 僅 Atk 1.5x；onAllyModifyAtkPriority 3） */
    if (!is_special &&
        ctx->in->field.attacker_ally_ability_id == ABILITY_FLOWERGIFT &&
        (dmg_mon_weather_eff(ctx->in, 1) == WEATHER_SUNNY ||
         dmg_mon_weather_eff(ctx->in, 1) == WEATHER_HARSH_SUNSHINE)) {
        acc = effect_chain(acc, 3, 2);
    }

    /* priority 1：攻方道具 / Gorilla Tactics
     * （僅 onModifyAtk 的 hook 不作用於特殊招式：Gorilla Tactics / Thick Club） */
    if (!is_special) {
        if (atk->item_id == ITEM_CHOICEBAND) acc = effect_chain(acc, 3, 2);
    } else {
        if (atk->item_id == ITEM_CHOICESPECS) acc = effect_chain(acc, 3, 2);
    }
    if (atk->item_id == ITEM_LIGHTBALL && atk->species_id == 25) {
        acc = effect_chain(acc, 2, 1);
    }
    if (!is_special && atk->item_id == ITEM_THICKCLUB &&
        (atk->species_id == 104 || atk->species_id == 105)) {
        acc = effect_chain(acc, 2, 1);
    }
    if (is_special && atk->item_id == ITEM_DEEPSEATOOTH && atk->species_id == 366) {
        acc = effect_chain(acc, 2, 1);
    }
    if (!is_special && atk->ability_id == ABILITY_GORILLATACTICS) {
        acc = effect_chain(acc, 3, 2);
    }

    /* priority 0：Water Bubble（Water 2x；onModifyAtk/SpA 無 priority） */
    if (atk->ability_id == ABILITY_WATERBUBBLE && move_type(ctx) == TYPE_WATER) {
        acc = effect_chain(acc, 2, 1);
    }

    /* priority 0（onAny，場上持有者 ≠ stat owner）：Tablets / Vessel of Ruin */
    if (!is_special && ctx->in->field.ruin_atk_speed != 0) {
        acc = effect_chain(acc, 3, 4);
    }
    if (is_special && ctx->in->field.ruin_spa_speed != 0) {
        acc = effect_chain(acc, 3, 4);
    }

    stat = (int32_t)effect_final((uint32_t)stat, acc);
    if (stat < 1) stat = 1;
    return stat;
}

/* ------------------------------------------------------------------ */
/* 防守端能力值修正：ModifyDef / ModifySpD（+ 天氣 priority 10 直改）      */
/* ------------------------------------------------------------------ */

int32_t effects_modify_defense(const EffectCtx* ctx, int32_t def_in, int is_special) {
    const DamageMon* def = defender_mon(ctx);
    int32_t stat = def_in;
    int32_t acc = 4096;
    uint32_t evt = ability_evt_mask(ctx->in, def) | item_evt_mask(ctx->in, def);
    /* C1c：defender.effectiveWeather()（雪天 Def/沙暴 SpD/Flower Gift SpD；
     * Cloud Nine/Air Lock 與 Mega Sol/Utility Umbrella 一併納入）。 */
    const uint8_t dw = dmg_mon_weather_eff(ctx->in, 0);

    /* Fast-Path Skip：守方特性/道具無防守端 hook 且無天氣加成、場地級 Ruin
     * 與隊友 Flower Gift → 直接回傳 */
    if (!(evt & (EVT_ON_MODIFY_DEF | EVT_ON_MODIFY_SPD)) &&
        dw != WEATHER_SNOW &&
        dw != WEATHER_SANDSTORM &&
        ctx->in->field.ruin_def_speed == 0 && ctx->in->field.ruin_spd_speed == 0 &&
        ctx->in->field.defender_ally_ability_id != ABILITY_FLOWERGIFT &&
        (def->battle_volatile_flags &
         (DMON_VOL_FLAG_PROTOSYNTHESIS | DMON_VOL_FLAG_QUARKDRIVE)) == 0u) {
        return def_in;
    }

    /* priority 10：天氣直改（this.modify(...) 非 chainModify）
     *   雪天（snowscape）冰系 Def 1.5x；沙暴岩系 SpD 1.5x */
    if (dw == WEATHER_SNOW && !is_special &&
        has_type(def->types, TYPE_ICE)) {
        stat = (int32_t)effect_modify_frac((uint32_t)stat, 3, 2);
    }
    if (dw == WEATHER_SANDSTORM && is_special &&
        has_type(def->types, TYPE_ROCK)) {
        stat = (int32_t)effect_modify_frac((uint32_t)stat, 3, 2);
    }

    /* priority 6：Fur Coat / Marvel Scale / Grass Pelt */
    if (!is_special) {
        if (def->ability_id == ABILITY_FURCOAT) {
            acc = effect_chain(acc, 2, 1);
        }
        if (def->ability_id == ABILITY_MARVELSCALE && def->status != 0) {
            acc = effect_chain(acc, 3, 2);
        }
        if (def->ability_id == ABILITY_GRASSPELT &&
            ctx->in->field.terrain == TERRAIN_GRASSY) {
            acc = effect_chain(acc, 3, 2);
        }
    }
    /* Protosynthesis / Quark Drive condition（onModifyDef/SpDPriority 6；×1.3） */
    if (def->ability_id != 0u &&
        (def->battle_volatile_flags &
         (DMON_VOL_FLAG_PROTOSYNTHESIS | DMON_VOL_FLAG_QUARKDRIVE)) != 0u) {
        if ((!is_special && def->boosted_stat == STAT_DEF) ||
            (is_special && def->boosted_stat == STAT_SPD)) {
            acc = effect_chain(acc, 5325, 4096);
        }
    }

    /* priority 4：Flower Gift（守方隊友 Cherrim 晴天 → 僅 SpD 1.5x） */
    if (is_special &&
        ctx->in->field.defender_ally_ability_id == ABILITY_FLOWERGIFT &&
        (dw == WEATHER_SUNNY || dw == WEATHER_HARSH_SUNSHINE)) {
        acc = effect_chain(acc, 3, 2);
    }

    /* priority 2：Eviolite（NFE）/ Deep Sea Scale / Metal Powder */
    if (def->item_id == ITEM_EVIOLITE && def->is_nfe) {
        acc = effect_chain(acc, 3, 2);
    }
    if (is_special) {
        if (def->item_id == ITEM_DEEPSEASCALE && def->species_id == 366) {
            acc = effect_chain(acc, 2, 1);
        }
    } else {
        if (def->item_id == ITEM_METALPOWDER && def->species_id == 132) {
            acc = effect_chain(acc, 2, 1);
        }
    }

    /* priority 1：Assault Vest（SpD 1.5x） */
    if (is_special && def->item_id == ITEM_ASSAULTVEST) {
        acc = effect_chain(acc, 3, 2);
    }

    /* priority 0（onAny，場上持有者 ≠ defender）：Sword / Beads of Ruin */
    if (!is_special && ctx->in->field.ruin_def_speed != 0) {
        acc = effect_chain(acc, 3, 4);
    }
    if (is_special && ctx->in->field.ruin_spd_speed != 0) {
        acc = effect_chain(acc, 3, 4);
    }

    stat = (int32_t)effect_final((uint32_t)stat, acc);
    if (stat < 1) stat = 1;
    return stat;
}

/* ------------------------------------------------------------------ */
/* WeatherModifyDamage（priorityEvent）                                 */
/* ------------------------------------------------------------------ */

uint32_t effects_weather_modify_damage(const EffectCtx* ctx, uint32_t damage) {
    const DamageInput* in = ctx->in;
    uint8_t weather = in->field.weather;
    uint8_t type = ctx->move_type;
    int32_t acc = 4096;

    /* C1c：priority 1 Mega Sol 特性 handler（abilities.ts:2558）：
     * attacker.activePokemon 具 Mega Sol 時，呼叫 sunnyday.onWeatherModifyDamage
     * （activePokemon=Mega Sol → attacker/defender.effectiveWeather() 皆 sunnyday）。 */
    if (in->field.attacker_megasol) {
        if (in->move.move_id == MOVE_HYDROSTEAM) {
            acc = effect_chain(acc, 3, 2);
        } else if (type == TYPE_FIRE) {
            acc = effect_chain(acc, 3, 2);
        } else if (type == TYPE_WATER) {
            acc = effect_chain(acc, 1, 2);
        }
    }
    /* 天氣 condition handler：Cloud Nine/Air Lock 時整個 handler 被抑制；
     * 攻方 Mega Sol 時 priorityEvent 為 fastExit（abilities.ts:2560 回傳
     * damage → 不再執行天氣 condition handler——C1c verifier B1）。 */
    if (!in->field.attacker_megasol && !in->field.weather_suppressed) {
        const uint8_t aw = dmg_mon_weather_eff(in, 1);
        const uint8_t dw = dmg_mon_weather_eff(in, 0);
        switch (weather) {
        case WEATHER_SUNNY:
            /* sunnyday handler：hydrosteam 先判斷（attacker 視角 sunny），再守方視角 */
            if (in->move.move_id == MOVE_HYDROSTEAM && aw == WEATHER_SUNNY) {
                acc = effect_chain(acc, 3, 2);
                break;
            }
            if (dw != WEATHER_SUNNY) break;
            if (type == TYPE_FIRE) {
                acc = effect_chain(acc, 3, 2);
            } else if (type == TYPE_WATER) {
                acc = effect_chain(acc, 1, 2);
            }
            break;
        case WEATHER_HARSH_SUNSHINE:
            if (dw != WEATHER_HARSH_SUNSHINE) break;
            if (type == TYPE_FIRE) acc = effect_chain(acc, 3, 2);
            break;
        case WEATHER_RAIN:
            if (dw != WEATHER_RAIN) break;
            if (type == TYPE_WATER) {
                acc = effect_chain(acc, 3, 2);
            } else if (type == TYPE_FIRE) {
                acc = effect_chain(acc, 1, 2);
            }
            break;
        case WEATHER_HEAVY_RAIN:
            if (dw != WEATHER_HEAVY_RAIN) break;
            if (type == TYPE_WATER) acc = effect_chain(acc, 3, 2);
            break;
        default:
            break;
        }
    }
    return effect_final(damage, acc);
}

/* ------------------------------------------------------------------ */
/* ModifyDamage（最終修正事件；鏈式 acc 由呼叫端併入反牆後一次套用）        */
/* ------------------------------------------------------------------ */

/* 防守側抗性莓果表（onSourceModifyDamage：type 相符 → 0.5x）。
 * Chilan Berry 針對 Normal 招式、不要求 typeMod > 0；其餘要求超倍。 */
typedef struct {
    uint16_t item_id;
    uint8_t  type;
    uint8_t  require_se;
} ResistBerry;

static const ResistBerry RESIST_BERRIES[] = {
    { ITEM_OCCABERRY,   TYPE_FIRE,     1 },
    { ITEM_CHARTIBERRY, TYPE_ROCK,     1 },
    { ITEM_CHILANBERRY, TYPE_NORMAL,   0 },
    { ITEM_CHOPLEBERRY, TYPE_FIGHTING, 1 },
    { ITEM_COBABERRY,   TYPE_FLYING,   1 },
    { ITEM_COLBURBERRY, TYPE_DARK,     1 },
    { ITEM_HABANBERRY,  TYPE_DRAGON,   1 },
    { ITEM_KASIBBERRY,  TYPE_GHOST,    1 },
    { ITEM_KEBIABERRY,  TYPE_POISON,   1 },
    { ITEM_PASSHOBERRY, TYPE_WATER,    1 },
    { ITEM_PAYAPABERRY, TYPE_PSYCHIC,  1 },
    { ITEM_RINDOBERRY,  TYPE_GRASS,    1 },
    { ITEM_ROSELIBERRY, TYPE_FAIRY,    1 },
    { ITEM_SHUCABERRY,  TYPE_GROUND,   1 },
    { ITEM_TANGABERRY,  TYPE_BUG,      1 },
    { ITEM_WACANBERRY,  TYPE_ELECTRIC, 1 },
    { ITEM_YACHEBERRY,  TYPE_ICE,      1 },
    { ITEM_BABIRIBERRY, TYPE_STEEL,    1 },
};

static int resist_berry_match(const DamageMon* def, uint8_t move_type, int32_t type_mod) {
    size_t i;
    for (i = 0; i < sizeof(RESIST_BERRIES) / sizeof(RESIST_BERRIES[0]); i++) {
        const ResistBerry* b = &RESIST_BERRIES[i];
        if (b->item_id != def->item_id || b->type != move_type) continue;
        if (b->require_se && type_mod <= 0) continue;
        return 1;
    }
    return 0;
}

/* 攻方 / 守方 / 守方隊友群組依 speed 降冪排序（priority 皆 0）；
 * 同群組內 ability（subOrder 7）先於 item（subOrder 8）；
 * 同 speed 平手時 Showdown 以 PRNG 洗牌（非確定），本引擎固定攻方先 —
 * 校準案例避免此平手組合。反牆（side condition，speed 0）最後；
 * Ripen（priority -1）再最後。 */
uint32_t effects_modify_damage(const EffectCtx* ctx, uint32_t damage) {
    const DamageInput* in = ctx->in;
    const DamageMon* atk = attacker_mon(ctx);
    const DamageMon* def = defender_mon(ctx);
    uint32_t dmg = damage;
    int32_t acc = 4096;
    int ally_speed = in->field.defender_ally_speed;
    int has_ally = in->field.defender_ally_ability_id == ABILITY_FRIENDGUARD;

    /* Fast-Path Skip：攻/守特性與道具、守方隊友皆無傷害修正 hook 且無反牆 → 直接回傳 */
    {
        uint32_t evt = ability_evt_mask(in, atk) | item_evt_mask(in, atk) |
                       ability_evt_mask(in, def) | item_evt_mask(in, def);
        if (has_ally) {
            const AbilityEntry* ae = (in->db != NULL)
                ? staticdb_get_ability(in->db, in->field.defender_ally_ability_id) : NULL;
            if (ae != NULL) evt |= ae->event_mask;
        }
        if (!(evt & EVT_ON_MODIFY_DAMAGE) && in->field.defender_screens == 0) {
            return damage;
        }
    }
    /* 三群組速度降冪；平手時固定 atk → def → ally 順序 */
    int speeds[3] = { atk->speed, def->speed, has_ally ? ally_speed : -1 };
    int applied[3] = { 0, 0, 0 };
    int pick;

    for (pick = 0; pick < 3; pick++) {
        int best = -1;
        int best_speed = -1;
        int g;
        for (g = 0; g < 3; g++) {
            if (applied[g]) continue;
            if (best == -1 || speeds[g] > best_speed) {
                best = g;
                best_speed = speeds[g];
            }
        }
        applied[best] = 1;
        if (best == 0) {
            /* --- 攻方 --- */
            if (ctx->crit && atk->ability_id == ABILITY_SNIPER) {
                acc = effect_chain(acc, 3, 2);
            }
            if (ctx->type_mod < 0 && atk->ability_id == ABILITY_TINTEDLENS) {
                acc = effect_chain(acc, 2, 1);
            }
            if (ctx->type_mod > 0 && atk->ability_id == ABILITY_NEUROFORCE) {
                acc = effect_chain(acc, 5120, 4096);
            }
            if (atk->item_id == ITEM_LIFEORB) {
                acc = effect_chain(acc, 5324, 4096);
            }
            if (atk->item_id == ITEM_EXPERTBELT && ctx->type_mod > 0) {
                acc = effect_chain(acc, 4915, 4096);
            }
        } else if (best == 1) {
            /* --- 守方（ability → item 莓果） --- */
            if (ctx->type_mod > 0 &&
                (def->ability_id == ABILITY_FILTER ||
                 def->ability_id == ABILITY_SOLIDROCK ||
                 def->ability_id == ABILITY_PRISMARMOR)) {
                acc = effect_chain(acc, 3, 4);
            }
            if ((uint32_t)def->hp >= (uint32_t)def->max_hp &&
                (def->ability_id == ABILITY_MULTISCALE ||
                 def->ability_id == ABILITY_SHADOWSHIELD)) {
                acc = effect_chain(acc, 1, 2);
            }
            if (def->ability_id == ABILITY_ICESCALES && move_category(ctx) == CATEGORY_SPECIAL) {
                acc = effect_chain(acc, 1, 2);
            }
            if (def->ability_id == ABILITY_FLUFFY) {
                /* mod = 1; Fire → *2; contact → /2（單一 chainModify） */
                if (move_type(ctx) == TYPE_FIRE) {
                    if (!has_flag(ctx, MOVE_FLAG_CONTACT)) {
                        acc = effect_chain(acc, 2, 1);
                    }
                } else if (has_flag(ctx, MOVE_FLAG_CONTACT)) {
                    acc = effect_chain(acc, 1, 2);
                }
            }
            if (def->ability_id == ABILITY_PUNKROCK && has_flag(ctx, MOVE_FLAG_SOUND)) {
                acc = effect_chain(acc, 1, 2);
            }
            if (def->ability_id == ABILITY_AURAGUARD && has_flag(ctx, MOVE_FLAG_CONTACT)) {
                acc = effect_chain(acc, 1, 2);
            }
            if (resist_berry_match(def, move_type(ctx), ctx->type_mod)) {
                acc = effect_chain(acc, 1, 2);
            }
        } else {
            /* --- 守方隊友：Friend Guard（0.75x） --- */
            if (has_ally) {
                acc = effect_chain(acc, 3, 4);
            }
        }
    }

    dmg = effect_final(dmg, acc);
    return dmg;
}

/* Ripen（priority -1，整個 ModifyDamage 事件最後）：
 * 守方 Ripen 持有抗性莓果且莓果本擊已發動 → 追加 0.5x（總計 0.25x）。
 * 呼叫端於反牆之後、finalModify 之前鏈入。 */
int32_t effects_ripen_modify(const EffectCtx* ctx, int32_t acc) {
    const DamageMon* def = defender_mon(ctx);
    if (def->ability_id == ABILITY_RIPEN &&
        resist_berry_match(def, move_type(ctx), ctx->type_mod)) {
        return effect_chain(acc, 1, 2);
    }
    return acc;
}

/* ------------------------------------------------------------------ */
/* 反牆（防守側 Reflect / 光牆 / 極光幕；onAnyModifyDamage，speed 0 最後） */
/* ------------------------------------------------------------------ */

int32_t effects_screen_modify(const EffectCtx* ctx, int32_t acc) {
    const DamageInput* in = ctx->in;
    uint8_t screens = in->field.defender_screens;
    int doubles = in->field.doubles != 0;
    int blocked = ctx->crit || ctx->infiltrates;
    int is_physical = move_category(ctx) == CATEGORY_PHYSICAL;
    int is_special = move_category(ctx) == CATEGORY_SPECIAL;

    if (screens == 0 || blocked) return acc;

    /* Aurora Veil：符合 Reflect/光牆之該類招式讓位（onAnyModifyDamage 開頭 return） */
    if ((screens & SCREEN_REFLECT) && is_physical) {
        return effect_chain(acc, doubles ? 2732 : 2048, 4096);
    }
    if ((screens & SCREEN_LIGHT_SCREEN) && is_special) {
        return effect_chain(acc, doubles ? 2732 : 2048, 4096);
    }
    if ((screens & SCREEN_AURORA_VEIL)) {
        return effect_chain(acc, doubles ? 2732 : 2048, 4096);
    }
    return acc;
}

/* ------------------------------------------------------------------ */
/* 要害封鎖 / 免疫                                                      */
/* ------------------------------------------------------------------ */

int effects_crit_blocked(const EffectCtx* ctx) {
    const DamageMon* def = defender_mon(ctx);
    return def->ability_id == ABILITY_BATTLEARMOR ||
           def->ability_id == ABILITY_SHELLARMOR;
}

int effects_resist_berry_applies(const DamageInput* in) {
    const MoveEntry* entry;
    uint8_t move_type;
    int32_t type_mod = 0;
    if (in == NULL || in->db == NULL) return 0;
    entry = staticdb_get_move(in->db, in->move.move_id);
    if (in->move.type_override != TYPE_NONE) {
        move_type = in->move.type_override;
    } else if (entry != NULL) {
        move_type = entry->type;
    } else {
        return 0;
    }
    if (in->defender.item_id == 0u) return 0;
    if (in->defender.tera_state != TERA_STATE_NONE && move_type == TYPE_STELLAR) {
        type_mod = 1;
    } else {
        for (int i = 0; i < 2; i++) {
            uint8_t dt = in->defender.types[i];
            uint8_t q2;
            if (dt == TYPE_NONE || dt >= 18) continue;
            q2 = staticdb_type_multiplier_q2(in->db, dt, move_type);
            if (q2 == TYPE_CHART_RESIST) type_mod -= 1;
            else if (q2 == TYPE_CHART_WEAK) type_mod += 1;
        }
    }
    if (type_mod > 6) type_mod = 6;
    if (type_mod < -6) type_mod = -6;
    return resist_berry_match(&in->defender, move_type, type_mod);
}

int effects_immune(const EffectCtx* ctx) {
    const DamageInput* in = ctx->in;
    const DamageMon* def = defender_mon(ctx);
    uint8_t type = ctx->move_type;
    uint8_t d0 = def->types[0];
    uint8_t d1 = def->types[1];

    if (in->move.ignore_immunity) return 0;
    if (type == TYPE_TYPELESS) return 0;   /* '???' 永不免疫 */

    if (type == TYPE_GROUND) {
        /* Ground：isGrounded() 完全取代相剋表（鐵球/重力下飛行系照吃） */
        return in->field.defender_grounded ? 0 : 1;
    }
    if (d0 != TYPE_NONE && d0 < TYPE_CHART_DIM &&
        staticdb_type_multiplier_q2(in->db, d0, type) == TYPE_CHART_IMMUNE) {
        return 1;
    }
    if (d1 != TYPE_NONE && d1 < TYPE_CHART_DIM &&
        staticdb_type_multiplier_q2(in->db, d1, type) == TYPE_CHART_IMMUNE) {
        return 1;
    }
    return 0;
}
