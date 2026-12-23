/*
 * turn.c — 回合引擎（M3a）：行動佇列與速度線
 *
 * 行為基準（Oracle）：
 *   - battle.ts commitChoices / turnLoop / runAction / speedSort / getActionSpeed /
 *     comparePriority / updateSpeed / endTurn
 *   - battle-queue.ts resolveAction / insertChoice / orders 表
 *   - battle-actions.ts switchIn / runSwitch / runMegaEvo / terastallize
 *   - prng.ts Gen5RNG（平局洗牌與 random 窗口插入之 PRNG 串流序列 1:1）
 *
 * M3a 已知範圍外（隨 M3b/M3c 補）：
 *   - move 執行為 no-op（傷害/命中/PP 消耗/附加效果）
 *   - beforeTurnMove / priorityChargeMove（beforeTurnCallback / priorityChargeCallback 招式）
 *   - switch-in 事件（釘刺/特性/氣場）、SwitchOut、自然痊癒 CheckShow
 *   - 濒死處理（resolveFaints）、phazing、residual 效果
 *   - Grassy Glide 之 move-level ModifyPriority、Triage
 */
#include "turn.h"
#include "registry_ids.h"
#include "damage.h"
#include "effects.h"
#include <string.h>

/* ------------------------------------------------------------------------- */
/* PRNG（Gen5 LCG；s->rng.gen5）                                              */
/* ------------------------------------------------------------------------- */

static uint32_t pr_random(BattleState* s, uint32_t n) {
    return gen5_random(&s->rng.gen5, n);
}

/* C0 forced damage-roll override (shallow search / 1-ply exact roll enum).
 * Thread-local so OpenMP rollout workers never contaminate each other.
 * Packed nibble sequence: roll i = (pack >> (4*i)) & 0xF (0..15).
 * The natural gen5_random(16) call is still consumed before override, so
 * PRNG draws match an unforced step whenever control flow is unchanged
 * (no extra KO/berry/Sturdy branch caused by the forced damage). */
static _Thread_local uint64_t g_forced_roll_pack = 0u;
static _Thread_local uint8_t g_forced_roll_count = 0u;
static _Thread_local uint8_t g_forced_roll_pos = 0u;

void turn_forced_damage_rolls_set(uint64_t packed, uint8_t count) {
    if (count > 16u) count = 16u;   /* defensive: packed nibbles max 16 */
    g_forced_roll_pack = packed;
    g_forced_roll_count = count;
    g_forced_roll_pos = 0u;
}

void turn_forced_damage_rolls_clear(void) {
    g_forced_roll_pack = 0u;
    g_forced_roll_count = 0u;
    g_forced_roll_pos = 0u;
}

static int forced_damage_roll_next(void) {
    if (g_forced_roll_pos >= g_forced_roll_count) return -1;
    int v = (int)((g_forced_roll_pack >> (4u * g_forced_roll_pos)) & 0xFu);
    g_forced_roll_pos++;
    return v;
}

static uint32_t pr_random_from(BattleState* s, uint32_t from, uint32_t to) {
    return gen5_random_from(&s->rng.gen5, from, to);
}

/* prng.ts shuffle：Fischer-Yates（平局洗牌）。 */
static void pr_shuffle_actions(BattleState* s, TurnAction* list, int start, int end) {
    while (start < end - 1) {
        uint32_t next_index = pr_random_from(s, (uint32_t)start, (uint32_t)end);
        if ((uint32_t)start != next_index) {
            TurnAction tmp = list[start];
            list[start] = list[next_index];
            list[next_index] = tmp;
        }
        start++;
    }
}

/* ------------------------------------------------------------------------- */
/* 佇列基礎                                                                    */
/* ------------------------------------------------------------------------- */

int turn_compare(const TurnAction* a, const TurnAction* b) {
    /* battle.ts comparePriority：order asc → priority desc → speed desc →
     * subOrder asc（M3a 恆 0）→ effectOrder asc（同）。 */
    if (a->order != b->order) return (a->order < b->order) ? -1 : 1;
    if (a->priority_x10 != b->priority_x10) return (a->priority_x10 > b->priority_x10) ? -1 : 1;
    if (a->speed != b->speed) return (a->speed > b->speed) ? -1 : 1;
    return 0;
}

void turn_speed_sort(TurnQueue* q, BattleState* s) {
    /* battle.ts speedSort：Selection Sort；同鍵值組以 Fischer-Yates 洗牌
     * （組內相對順序由 PRNG 決定——消耗串流，呼叫序列與 Showdown 一致）。 */
    int n = q->count;
    int sorted = 0;
    while (sorted + 1 < n) {
        int next_idx[TURN_QUEUE_MAX];
        int nidx = 1;
        next_idx[0] = sorted;
        for (int i = sorted + 1; i < n; i++) {
            int delta = turn_compare(&q->list[next_idx[0]], &q->list[i]);
            if (delta < 0) continue;
            if (delta > 0) {
                nidx = 1;
                next_idx[0] = i;
            } else {
                next_idx[nidx++] = i;
            }
        }
        for (int k = 0; k < nidx; k++) {
            int idx = next_idx[k];
            if (idx != sorted + k) {
                TurnAction tmp = q->list[sorted + k];
                q->list[sorted + k] = q->list[idx];
                q->list[idx] = tmp;
            }
        }
        if (nidx > 1) {
            pr_shuffle_actions(s, q->list, sorted, sorted + nidx);
        }
        sorted += nidx;
    }
}

static void queue_push(TurnQueue* q, const TurnAction* a) {
    q->list[q->count++] = *a;
}

static void queue_shift(TurnQueue* q) {
    if (q->count > 0) {
        memmove(&q->list[0], &q->list[1], (size_t)(q->count - 1) * sizeof(TurnAction));
        q->count--;
    }
}

/* battle-queue.ts insertChoice：以排序窗口插入（含 PRNG 隨機窗口定位）。 */
static void queue_insert_window(BattleState* s, TurnQueue* q, const TurnAction* a) {
    int first_index = -1;
    int last_index = -1;
    for (int i = 0; i < q->count; i++) {
        int compared = turn_compare(a, &q->list[i]);
        if (compared <= 0 && first_index < 0) first_index = i;
        if (compared < 0) {
            last_index = i;
            break;
        }
    }
    if (first_index < 0) {
        queue_push(q, a);
        return;
    }
    if (last_index < 0) last_index = q->count;
    int index = first_index;
    if (first_index != last_index) {
        index = (int)pr_random_from(s, (uint32_t)first_index, (uint32_t)(last_index + 1));
    }
    memmove(&q->list[index + 1], &q->list[index],
            (size_t)(q->count - index) * sizeof(TurnAction));
    q->list[index] = *a;
    q->count++;
}

/* ------------------------------------------------------------------------- */
/* priority / fractional 事件（M3a 子集）                                      */
/* ------------------------------------------------------------------------- */

static int mon_grounded(const BattleState* s, const MonState* mon);

/* ModifyPriority（runEvent 層）：回傳 x10 整數。 */
static int32_t resolve_priority_x10(const BattleState* s, const MonState* mon,
                                    const MoveEntry* mv) {
    /* priority = 基礎招式表值（battle.ts getActionSpeed 註解：取表值避免重複疊加）。 */
    int32_t prio = (int32_t)mv->priority * 10;
    /* ability ModifyPriority（subOrder 7；M3a 子集）：
     * Prankster：變化技 +1；Gale Wings：HP 全滿且飛行系招式 +1；
     * Triage：flags.heal 招式 +3（vendor abilities.ts Triage）。 */
    if (mon_effective_ability(s, mon) == ABILITY_PRANKSTER &&
        mv->category == CATEGORY_STATUS) {
        prio += 10;
    } else if (mon_effective_ability(s, mon) == ABILITY_GALEWINGS &&
               mon->hp == mon->max_hp && mv->type == TYPE_FLYING) {
        prio += 10;
    } else if (mon_effective_ability(s, mon) == ABILITY_TRIAGE &&
               (mv->effect_flags & MOVE_FLAG_HEAL) != 0u) {
        prio += 30;
    }
    /* move-level singleEvent（Grassy Glide：Grassy Terrain + grounded → +1；
     * vendored dist/data/moves.js onModifyPriority）。Quick Guard 以
     * effective priority 判定，故需與排序值一致（複驗 N1）。 */
    if (mv->move_id == MOVE_GRASSYGLIDE &&
        s->field.terrain == TERRAIN_GRASSY && mon_grounded(s, mon)) {
        prio += 10;
    }
    return prio;
}

/* FractionalPriority：runEvent('FractionalPriority', pokemon, null, move, 0)。
 * handler 回傳值為「覆寫」relayVar（非累加——JS 端 if (returnVal !== undefined)
 * relayVar = returnVal）；Quick Claw handler 之 priority 參數即當前 relayVar
 * （初始 0），非招式基礎 priority。
 * handler 順序（priority desc）：prio 0: Stall / Lagging Tail / Full Incense（-0.1
 * 靜態）→ prio -1: Mycelium Might(status -0.1) / Quick Draw(非 status，30% → +0.1；
 * JS && 短路——status 招式不擲骰) → prio -2: Quick Claw。
 * 骰點 handler PRNG 消耗序列 = Showdown（Quick Draw 先於 Quick Claw）。
 * 回傳 x10。 */
static int32_t resolve_fractional_x10(BattleState* s, const MonState* mon,
                                      const MoveEntry* mv) {
    int32_t frac = 0;
    const uint16_t abid = mon_effective_ability(s, mon);
    const uint16_t itid = mon->current_item_id;
    /* priority 0：Stall / Lagging Tail / Full Incense（-0.1 覆寫） */
    if (abid == ABILITY_STALL) frac = -1;
    if (itid == ITEM_LAGGINGTAIL || itid == ITEM_FULLINCENSE) frac = -1;
    /* priority -1：Mycelium Might（status -0.1）、Quick Draw（非 status，30% → +0.1） */
    if (abid == ABILITY_MYCELIUMMIGHT && mv->category == CATEGORY_STATUS) frac = -1;
    if (abid == ABILITY_QUICKDRAW && mv->category != CATEGORY_STATUS &&
        pr_random(s, 10u) < 3u) {
        frac = 1;
    }
    /* priority -2：Quick Claw（條件用「當前 relay <= 0」——非招式 priority；
     * status × Mycelium Might 提前 return 不擲骰；Quick Draw 成功（relay=+0.1）
     * 後條件不成立、不擲骰） */
    if (itid == ITEM_QUICKCLAW &&
        !(mv->category == CATEGORY_STATUS && abid == ABILITY_MYCELIUMMIGHT)) {
        if (frac <= 0 && pr_random(s, 5u) < 1u) {
            frac = 1;
        }
    }
    return frac;
}

/* ------------------------------------------------------------------------- */
/* 個體輔助                                                                    */
/* ------------------------------------------------------------------------- */

static int mon_has_type(const MonState* mon, uint8_t type) {
    return mon->current_types[0] == type || mon->current_types[1] == type;
}

static int mon_ability_ignored(const BattleState* s, const MonState* mon);
static int mon_ability_active(const BattleState* s, const MonState* mon, uint16_t ab);
static int mon_eat_berry(BattleState* s, MonState* mon, uint16_t item_id);
static int booster_energy_try_use(BattleState* s, MonState* mon);
static int mon_illusion_active(const BattleState* s, int side,
                               const MonState* mon);
static void mon_illusion_on_switch_in(BattleState* s, int side, int slot,
                                      MonState* mon, int team_idx);
static void commander_update(BattleState* s, MonState* mon, int side, int slot,
                             TurnQueue* q);
static void commander_cancel_action(TurnQueue* q, int side, int slot,
                                    int team_idx);
static void ng_on_switch_in(BattleState* s, const StaticDB* db,
                            MonState* source, int side, int slot,
                            const int32_t (*speed_cache)[2]);
static void ng_on_end(BattleState* s, const StaticDB* db, MonState* source,
                      const int32_t (*speed_cache)[2], TurnQueue* q);
static int mon_change_boost(BattleState* s, MonState* target, int t_side,
                            MonState* source, int s_side, int idx, int raw_delta);
static void ability_start_event_ex(BattleState* s, const StaticDB* db,
                                   MonState* mon, int side,
                                   const int32_t (*speed_cache)[2],
                                   int depth, TurnQueue* q, int allow_fainted);
static void ability_start_event(BattleState* s, const StaticDB* db, MonState* mon,
                                int side, const int32_t (*speed_cache)[2],
                                TurnQueue* q);
static void trace_update(BattleState* s, const StaticDB* db, MonState* mon,
                         int side, const int32_t (*speed_cache)[2],
                         TurnQueue* q, int depth);
static int set_terrain_ability(BattleState* s, uint8_t t, MonState* source,
                               const int32_t (*speed_cache)[2]);

/* Showdown dex.getImmunity 之型別型異常免疫（typechart damageTaken === 3）：
 * brn→Fire、par→Electric（Gen6+）、psn/tox→Poison 或 Steel、frz→Ice；slp 無型別免疫。
 *（abilities.ts 之 onImmunity / Immunity 事件 handler 屬 M3c-2，案例不得使用） */static int status_type_immune(const MonState* target, uint8_t code) {
    switch (code) {
    case 1: return mon_has_type(target, TYPE_FIRE);
    case 2: return mon_has_type(target, TYPE_ELECTRIC);
    case 3:
    case 4: return mon_has_type(target, TYPE_POISON) || mon_has_type(target, TYPE_STEEL);
    case 6: return mon_has_type(target, TYPE_ICE);
    default: return 0;
    }
}

/* isGrounded()（turn.c 層）：C1b 全量判定（Gravity/Smack Down/Ingrain/
 * Roost/Iron Ball/Gastro Acid）；ab_id 已考慮 Gastro Acid 抑制。 */
static int mon_grounded(const BattleState* s, const MonState* mon) {
    uint16_t ab = mon_ability_ignored(s, mon)
                      ? (uint16_t)0u : mon_effective_ability(s, mon);
    return mon_is_grounded_ctx(s, mon, ab);
}

/* pokemon.trySetStatus（champions 語意）：回傳 1=施加成功、0=失敗（無 PRNG 消耗，
 * slp 施加之 sample([2,3,3]) → random(3) 除外）。
 * src_side：效果來源陣營（Safeguard 豁免我方自身施加）。 */
static int try_set_status(BattleState* s, int t_side, MonState* target,
                          uint8_t code, int src_side) {
    if (target->hp == 0u) return 0;
    if (code < 1u || code > 6u) return 0;
    /* trySetStatus: setStatus(this.status || status) — 已有任何異常（含 slp 計數）
     * → 施加現有異常 → status === status.id → fail。 */
    if (target->status != 0u) return 0;
    /* SetStatus 事件之特性免疫（runEvent SetStatus 回 false 阻斷；無骰）：
     * Purifying Salt 全狀態；Water Veil/Thermal Exchange 擋 brn；Limber 擋 par；
     * Immunity 擋 psn/tox；Insomnia/Vital Spirit 擋 slp；Magma Armor 擋 frz；
     * Sweet Veil（同側任一活體，含自身）擋 slp。 */
    if (!mon_ability_ignored(s, target)) {
        const uint16_t tab = mon_effective_ability(s, target);
        int blocked = 0;
        if (tab == ABILITY_PURIFYINGSALT) blocked = 1;
        else if (code == 1u && (tab == ABILITY_WATERVEIL || tab == ABILITY_THERMALEXCHANGE)) blocked = 1;
        else if (code == 2u && tab == ABILITY_LIMBER) blocked = 1;
        else if ((code == 3u || code == 4u) && tab == ABILITY_IMMUNITY) blocked = 1;
        else if (code == 5u && (tab == ABILITY_INSOMNIA || tab == ABILITY_VITALSPIRIT)) blocked = 1;
        else if (code == 6u && tab == ABILITY_MAGMAARMOR) blocked = 1;
        if (blocked) return 0;
    }
    if (code == 5u) {
        for (int slot = 0; slot < 2; slot++) {
            const int8_t ati = s->active_slots[t_side][slot];
            if (ati < 0) continue;
            const MonState* am = &s->mons[t_side][ati];
            if (am->hp != 0u && mon_ability_active(s, am, ABILITY_SWEETVEIL)) return 0;
        }
    }
    /* 場地守護（terrain condition 之 onSetStatus；受方 grounded）：
     * misty terrain → 一律阻斷；electric terrain → slp 阻斷。無骰。 */
    if (mon_grounded(s, target)) {
        if (s->field.terrain == TERRAIN_MISTY) return 0;
        if (s->field.terrain == TERRAIN_ELECTRIC && code == 5u) return 0;
    }
    if (status_type_immune(target, code)) return 0;
    /* Safeguard：onSetStatus（Move 效果、非穿透、target !== source）→ 阻斷 */
    if (s->sides[t_side].safeguard_turns > 0u && src_side != t_side) return 0;
    if (code == 5u) {
        /* champions slp.onStart：startTime = sample([2,3,3]) = [2,3,3][random(3)]；
         * 計數存 status bits0..2（行動時遞減）。slp 呈現為「bits3..7 全 0 + 計數>0」，
         * 判定點以「無旗標且計數>0」解讀（sleep 與其他異常互斥）。 */
        const uint8_t start_time = (pr_random(s, 3u) == 0u) ? 2u : 3u;
        target->status = (uint8_t)(start_time & STATUS_SLEEP_TURNS_MASK);
    } else {
        uint8_t flag = 0u;
        switch (code) {
        case 1u: flag = STATUS_BRN; break;
        case 2u: flag = STATUS_PAR; break;
        case 3u: flag = STATUS_PSN; break;
        case 4u: flag = STATUS_TOX; break;
        case 6u: flag = STATUS_FRZ; break;
        default: return 0;
        }
        target->status = flag;
        if (code == 6u) {
            /* champions frz.onStart：startTime = 3（無骰）；bits0..2 = 解凍倒數 */
            target->status |= 3u;
        }
    }
    /* AfterSetStatus（priority -1）：Lum Berry onAfterSetStatus → eatItem →
     * onEat cureStatus + removeVolatile(confusion)（setStatus 仍回 true） */
    if (target->current_item_id == ITEM_LUMBERRY &&
        (target->status != 0u ||
         (target->volatile_flags & VOL_CONFUSION) != 0u)) {
        (void)mon_eat_berry(s, target, ITEM_LUMBERRY);
    }
    return 1;
}

/* battle.boost 單項（ChangeBoost + getCappedBoost + boostBy）：
 * 目標特性 Simple（×2）/ Contrary（×-1）於 cap 前套用（M3c-5；zpower 除外）。
 * 回傳實際階數變化（0 = 無變化=fail）。
 * idx 依 BOOST_STAT_COUNT（0..6 = atk/def/spa/spd/spe/acc/eva）。 */
static int apply_boost(const BattleState* s, MonState* mon, int idx, int delta) {
    /* 複驗員 B2：apply_boost 索引保護（arg 解碼出 idx 7 → OOB） */
    if (idx < 0 || idx >= BOOST_STAT_COUNT) return 0;
    if (delta == 0) return 0;
    /* ChangeBoost 事件：Simple（×2）/ Contrary（×-1） */
    const uint16_t eab = mon_effective_ability(s, mon);
    if (eab == ABILITY_SIMPLE) {
        delta *= 2;
    } else if (eab == ABILITY_CONTRARY) {
        delta = -delta;
    }
    int cur = mon->boosts[idx];
    int capped = cur + delta;
    if (capped > 6) capped = 6;
    if (capped < -6) capped = -6;
    const int applied = capped - cur;
    mon->boosts[idx] = (int8_t)capped;
    return applied;
}

/* 保護 arg 解碼（能力階級版面：idx bits0..2 / mag bits4..6 / down bit7） */
static void boost_arg_decode(uint8_t arg, int* idx, int* delta) {
    *idx = (int)(arg & 0x07u);
    *delta = (int)BOOST_ARG_MAG(arg);
    if (BOOST_ARG_DOWN(arg)) *delta = -*delta;
}

/* ------------------------------------------------------------------------- */
/* 效果層觸發（M3e：入場特性/道具、更新事件、輔助道具）                         */
/* ------------------------------------------------------------------------- */

static int mon_ability_ignored(const BattleState* s, const MonState* mon) {
    return mon_ability_ignored_ctx(s, mon);
}

/* C5 Trace seek 狀態（Showdown abilityState.seek）存於 vol.cud_chew_berry_arg
 * bit1（bit0 為 Commander commanded）。任何 setAbility 換特性時清除
 * seek 與 NG abilityState.ending 等能力狀態。 */
#define CUD_CHEW_TRACE_SEEK 0x02u
static int mon_trace_seek(const MonState* mon) {
    return (mon->vol.cud_chew_berry_arg & CUD_CHEW_TRACE_SEEK) != 0u;
}
static void mon_clear_ability_state_bits(MonState* mon) {
    mon->vol.cud_chew_berry_arg &= (uint8_t)~CUD_CHEW_TRACE_SEEK;
    mon->volatile_flags &= ~MON_NG_ENDING_BIT;
}
static void trace_update(BattleState* s, const StaticDB* db, MonState* mon,
                         int side, const int32_t (*speed_cache)[2],
                         TurnQueue* q, int depth) {
    if (s == NULL || db == NULL || mon == NULL) return;
    if (mon->current_ability_id != ABILITY_TRACE) return;
    if (mon_ability_ignored(s, mon)) return;
    if (!mon_trace_seek(mon)) return;
    if (depth > 4) return;
    /* abilities.ts trace.onUpdate：adjacentFoes 以原始 getAbility() 過濾
     * （notrace / noability），與目標是否被 Gastro/NG 抑制無關；sample 恆耗
     * 一顆 random(n)（含 n=1）。 */
    int cand[2];
    int nc = 0;
    for (int slot = 0; slot < 2; slot++) {
        const int8_t ti = s->active_slots[1 - side][slot];
        if (ti < 0) continue;
        const MonState* foe = &s->mons[1 - side][ti];
        if (foe->hp == 0u) continue;
        const uint16_t fab = foe->current_ability_id;
        if (fab == ABILITY_NONE) continue;
        const AbilityEntry* fe = staticdb_get_ability(db, fab);
        if (fe && (fe->effect_flags & ABILITY_FLAG_NOTRACE)) continue;
        cand[nc++] = ti;
    }
    if (nc == 0) return;
    const uint32_t pick = gen5_random(&s->rng.gen5, (uint32_t)nc);
    const uint16_t newab = s->mons[1 - side][cand[pick]].current_ability_id;
    if (mon->hp == 0u) return;   /* setAbility(!this.hp) fails after sample */
    const AbilityEntry* cur = staticdb_get_ability(db, mon->current_ability_id);
    const AbilityEntry* nw = staticdb_get_ability(db, newab);
    if ((nw && (nw->effect_flags & ABILITY_FLAG_CANTSUPPRESS)) ||
        (cur && (cur->effect_flags & ABILITY_FLAG_CANTSUPPRESS))) {
        return;   /* setAbility fail：seek 保持 true */
    }
    mon_clear_ability_state_bits(mon);
    mon->current_ability_id = newab;
    ability_start_event_ex(s, db, mon, side, speed_cache, depth + 1, q, 0);
}

/* Liquid Voice (abilities.ts onModifyType): sound moves become Water while the
 * attacker's ability is active (Gastro Acid suppresses it).  Weather Ball and
 * Terrain Pulse (moves.ts:20699/19272) also modifyType/basePower dynamically.
 * Used by every consumer after ModifyType: damage already uses
 * DamageMove.type_override from statcalc.c; this helper covers hit handlers/
 * redirect/absorb/ability checks. */
static uint8_t effective_move_type(const BattleState* s,
                                   const MonState* attacker,
                                   const MoveEntry* mv) {
    if (mv->move_id == MOVE_WEATHERBALL) {
        if (s != NULL) {
            const int att_megasol = (attacker != NULL) &&
                mon_ability_active(s, attacker, ABILITY_MEGASOL);
            switch (mon_effective_weather(s, attacker, att_megasol)) {
            case WEATHER_SUNNY:
            case WEATHER_HARSH_SUNSHINE: return TYPE_FIRE;
            case WEATHER_RAIN:
            case WEATHER_HEAVY_RAIN: return TYPE_WATER;
            case WEATHER_SANDSTORM: return TYPE_ROCK;
            case WEATHER_SNOW: return TYPE_ICE;
            default: break;
            }
        }
        return mv->type;
    }
    if (mv->move_id == MOVE_TERRAINPULSE) {
        if (s != NULL && attacker != NULL &&
            s->field.terrain != TERRAIN_NONE && mon_grounded(s, attacker)) {
            switch (s->field.terrain) {
            case TERRAIN_ELECTRIC: return TYPE_ELECTRIC;
            case TERRAIN_GRASSY: return TYPE_GRASS;
            case TERRAIN_PSYCHIC: return TYPE_PSYCHIC;
            case TERRAIN_MISTY: return TYPE_FAIRY;
            default: break;
            }
        }
        return mv->type;
    }
    if (attacker != NULL &&
        mon_effective_ability(s, attacker) == ABILITY_LIQUIDVOICE &&
        !mon_ability_ignored(s, attacker) &&
        (mv->effect_flags & MOVE_FLAG_SOUND) != 0u) {
        return TYPE_WATER;
    }
    return mv->type;
}

/* 道具是否為樹果（staticdb ITEM_FLAG_BERRY 的 C 端對照；僅列目前建模者）。 */
static int mon_item_is_known_berry(uint16_t item) {
    switch (item) {
    case ITEM_SITRUSBERRY:
    case ITEM_ORANBERRY:
    case ITEM_LUMBERRY:
    case ITEM_CHESTOBERRY:
    case ITEM_PECHABERRY:
    case ITEM_RAWSTBERRY:
    case ITEM_ASPEARBERRY:
    case ITEM_PERSIMBERRY:
    case ITEM_LEPPABERRY:
    case ITEM_OCCABERRY:
    case ITEM_PASSHOBERRY:
    case ITEM_WACANBERRY:
    case ITEM_RINDOBERRY:
    case ITEM_YACHEBERRY:
    case ITEM_CHOPLEBERRY:
    case ITEM_KEBIABERRY:
    case ITEM_SHUCABERRY:
    case ITEM_COBABERRY:
    case ITEM_PAYAPABERRY:
    case ITEM_TANGABERRY:
    case ITEM_CHARTIBERRY:
    case ITEM_KASIBBERRY:
    case ITEM_HABANBERRY:
    case ITEM_COLBURBERRY:
    case ITEM_BABIRIBERRY:
    case ITEM_CHILANBERRY:
    case ITEM_ROSELIBERRY:
        return 1;
    default:
        return 0;
    }
}

static int mon_ability_active(const BattleState* s, const MonState* mon,
                              uint16_t ab) {
    return mon_effective_ability(s, mon) == ab;
}

/* AfterUseItem（pokemon.useItem / eatItem 尾段）：Unburden 加入 volatile。
 * Air Balloon 破損亦手動跑此事件（Showdown items.ts onDamagingHit）。 */
static void mon_after_use_item(BattleState* s, MonState* mon) {
    (void)s;
    if (mon == NULL) return;
    if (mon_ability_active(s, mon, ABILITY_UNBURDEN)) {
        mon->volatile_flags |= VOL_UNBURDEN;
    }
}

/* 道具消耗（pokemon.useItem；場地種子、Focus Sash、Weakness Policy、
 * Adrenaline Orb、White Herb 等）。
 * Showdown 順序：UseItem 事件 → boost(item.boosts, this, source, item) →
 * singleEvent('Use') → lastItem/item='' → clearEffectState →
 * runEvent('AfterUseItem')（Unburden 於此加入 volatile）。
 * 注意 useItem 不設 ateBerry（唯 eatItem 設）。 */
static int mon_use_item(BattleState* s, MonState* mon, uint16_t item_id) {
    if (mon == NULL) return 0;
    if (mon->current_item_id == 0u || mon->current_item_id != item_id) return 0;
    if (mon->hp == 0u) return 0;
    const uint16_t item = mon->current_item_id;
    switch (item) {
    case ITEM_GRASSYSEED:
    case ITEM_ELECTRICSEED:
        apply_boost(s, mon, 1, 1);   /* def +1 */
        break;
    case ITEM_PSYCHICSEED:
    case ITEM_MISTYSEED:
        apply_boost(s, mon, 3, 1);   /* spd +1 */
        break;
    case ITEM_WEAKNESSPOLICY:
        /* boosts: {atk:2, spa:2}（插入序 atk → spa） */
        (void)apply_boost(s, mon, 0, 2);
        (void)apply_boost(s, mon, 2, 2);
        break;
    case ITEM_ADRENALINEORB:
        (void)apply_boost(s, mon, 4, 1);   /* spe +1 */
        break;
    case ITEM_WHITEHERB:
        /* onUse：負向能力歸零（onStart/onAnySwitchIn/onAnyAfterMove/onResidual 共用） */
        for (int b = 0; b < BOOST_STAT_COUNT; b++) {
            if (mon->boosts[b] < 0) mon->boosts[b] = 0;
        }
        break;
    case ITEM_FOCUSSASH:
    case ITEM_FOCUSBAND:
    case ITEM_AIRBALLOON:
        break;
    default:
        break;
    }
    mon->current_item_id = 0u;
    mon_after_use_item(s, mon);
    return 1;
}

/* 回復（battle.heal）：amount ≤ 1 → 1；TryHeal 事件（Ripen 對樹果 tryHeal
 * chainModify(2)）；滿血不回復；clamp 到 max_hp。回傳實際回復量。 */
static uint32_t mon_heal_clamped(const BattleState* s, MonState* mon,
                                 uint32_t amount, int berry_ripen) {
    if (mon == NULL || mon->hp == 0u) return 0u;
    if (amount <= 1u) amount = 1u;
    if (berry_ripen && mon_ability_active(s, mon, ABILITY_RIPEN)) {
        amount *= 2u;
    }
    if (mon->hp >= mon->max_hp) return 0u;
    uint32_t room = (uint32_t)mon->max_hp - (uint32_t)mon->hp;
    if (amount > room) amount = room;
    mon->hp = (uint16_t)(mon->hp + (uint16_t)amount);
    return amount;
}

/* 樹果進食（pokemon.eatItem）：Sitrus/Oran/Lum/狀態果/Persim/Leppa +
 * 抗性果（onSourceModifyDamage 消耗）。順序：TryEatItem（Ripen 不阻斷）→
 * singleEvent('Eat')（onEat）→ item 清除 → ateBerry=true → AfterUseItem。 */
static int mon_eat_berry(BattleState* s, MonState* mon, uint16_t item_id) {
    if (mon == NULL || mon->hp == 0u) return 0;
    if (mon->current_item_id != item_id) return 0;
    const int berry = mon_item_is_known_berry(item_id);
    if (!berry) return 0;
    const int ripen = mon_ability_active(s, mon, ABILITY_RIPEN);
    /* onTryEatItem（Ripen onTryEatItemPriority -1 只公告、不阻斷） */
    switch (item_id) {
    case ITEM_SITRUSBERRY: {
        uint32_t amt = (uint32_t)mon->max_hp / 4u;
        if (amt < 1u) amt = 1u;
        (void)mon_heal_clamped(s, mon, amt, 1);
        break;
    }
    case ITEM_ORANBERRY:
        (void)mon_heal_clamped(s, mon, 10u, 1);
        break;
    case ITEM_LUMBERRY:
        if (mon->status != 0u) mon->status = 0u;
        mon->volatile_flags &= ~VOL_CONFUSION;
        mon->vol.confusion_turns = 0u;
        break;
    case ITEM_CHESTOBERRY:
        /* slp = 無旗標位且計數 >0 */
        if ((mon->status & 0xF8u) == 0u &&
            (mon->status & STATUS_SLEEP_TURNS_MASK) != 0u) {
            mon->status = 0u;
        }
        break;
    case ITEM_PECHABERRY:
        if ((mon->status & (STATUS_PSN | STATUS_TOX)) != 0u) mon->status = 0u;
        break;
    case ITEM_RAWSTBERRY:
        /* BRN 位元與 tox stage bit3 碰撞：帶 !TOX 謂詞 */
        if ((mon->status & STATUS_BRN) != 0u &&
            (mon->status & STATUS_TOX) == 0u) {
            mon->status = 0u;
        }
        break;
    case ITEM_ASPEARBERRY:
        if ((mon->status & STATUS_FRZ) != 0u) mon->status = 0u;
        break;
    case ITEM_PERSIMBERRY:
        mon->volatile_flags &= ~VOL_CONFUSION;
        mon->vol.confusion_turns = 0u;
        break;
    case ITEM_LEPPABERRY: {
        /* moveSlots.find(pp===0) || find(pp<maxpp)（空槽 maxpp=0 不列入） */
        int slot = -1;
        for (int i = 0; i < MOVE_SLOTS; i++) {
            if (mon->maxpp[i] > 0u && mon->pp[i] == 0u) { slot = i; break; }
        }
        if (slot < 0) {
            for (int i = 0; i < MOVE_SLOTS; i++) {
                if (mon->maxpp[i] > 0u && mon->pp[i] < mon->maxpp[i]) { slot = i; break; }
            }
        }
        if (slot >= 0) {
            uint32_t added = ripen ? 20u : 10u;
            uint32_t nv = (uint32_t)mon->pp[slot] + added;
            if (nv > mon->maxpp[slot]) nv = mon->maxpp[slot];
            mon->pp[slot] = (uint8_t)nv;
        }
        break;
    }
    default:
        /* 抗性果 onEat(){}（減傷已於 damage 管線計算） */
        break;
    }
    mon->current_item_id = 0u;
    mon->volatile_flags |= MON_PERM_ATE_BERRY;
    mon_after_use_item(s, mon);
    return 1;
}

/* Intimidate 之 boost({atk:-1}, target, source, Intimidate, isSecondary=true)。
 * 1:1 對齊 Battle.boost：ChangeBoost(Simple/Contrary) → getCappedBoost →
 * TryBoost（Guard Dog prio2 / Clear Amulet prio1 / Clear Body・White Smoke・
 * Full Metal Body・Inner Focus・Mirror Armor prio0）→ boostBy → AfterEachBoost
 * （Defiant / Competitive：source 為敵方且實際下降）→ AfterBoost
 * （Rattled: boost.atk truthy → spe+1；Adrenaline Orb: spe!=6 且 boost.atk!==0
 *  → useItem；boost.atk 被 TryBoost 刪除（undefined）亦觸發，與 Showdown 實測一致）。 */
static void intimidate_after_boost(BattleState* s, MonState* target, int target_side,
                                   MonState* source, int source_side,
                                   int atk_key_present, int atk_val) {
    if (target->hp == 0u) return;
    /* AfterBoost 事件 target=target, source=source, effect=Intimidate；
     * handler 排序：ability subOrder 7（Rattled）先於 item subOrder 8。 */
    if (atk_key_present && atk_val != 0 &&
        mon_ability_active(s, target, ABILITY_RATTLED)) {
        (void)mon_change_boost(s, target, target_side, source, source_side, 4, 1);
    }
    if (target->current_item_id == ITEM_ADRENALINEORB &&
        target->boosts[4] != 6 &&
        !(atk_key_present && atk_val == 0)) {
        (void)mon_use_item(s, target, ITEM_ADRENALINEORB);
    }
}

static int intimidate_boost_atk(BattleState* s, MonState* target, int target_side,
                                MonState* source, int source_side) {
    if (target->hp == 0u) return 0;
    const uint16_t ab = mon_effective_ability(s, target);
    const int ab_ign = mon_ability_ignored(s, target);
    int delta = -1;
    if (!ab_ign) {
        if (ab == ABILITY_SIMPLE) delta *= 2;
        else if (ab == ABILITY_CONTRARY) delta = -delta;
    }
    const int cur = target->boosts[0];
    int capped = cur + delta;
    if (capped > 6) capped = 6;
    if (capped < -6) capped = -6;
    const int eff = capped - cur;
    if (eff == 0) {
        /* getCappedBoost 轉為 {atk:0}；TryBoost 各 handler 僅刪 <0 或 truthy
         * → key 保留 0；AfterBoost 見 boost.atk===0 → Adrenaline Orb/Rattled
         * 皆不發動（複驗員 batch2 N1）。 */
        intimidate_after_boost(s, target, target_side, source, source_side, 1, 0);
        return 0;
    }
    /* TryBoost（priority desc） */
    if (eff < 0) {
        if (!ab_ign && ab == ABILITY_GUARDDOG) {
            /* delete boost.atk; this.boost({atk:1}, target, target, null, false, true) */
            apply_boost(s, target, 0, 1);
            intimidate_after_boost(s, target, target_side, source, source_side, 0, 0);
            return 0;
        }
        if (!ab_ign &&
            (ab == ABILITY_INNERFOCUS || ab == ABILITY_OBLIVIOUS ||
             ab == ABILITY_OWNTEMPO || ab == ABILITY_SCRAPPY)) {
            intimidate_after_boost(s, target, target_side, source, source_side, 0, 0);
            return 0;
        }
        if (target->current_item_id == ITEM_CLEARAMULET &&
            source != target) {
            intimidate_after_boost(s, target, target_side, source, source_side, 0, 0);
            return 0;
        }
        /* TryBoost 排序：priority desc → holder speed desc → subOrder。
         * Mist 為 side-condition handler（speed=0）；能力 handler speed=
         * pokemon.speed（Trick Room 下為負）。TR 時 Mist 先於能力；非 TR
         * 時能力（含 Mirror Armor 反彈）先於 Mist。Guard Dog prio2 /
         * Clear Amulet prio1 已先處理。 */
        const int mist_blocks = (s->sides[target_side].mist_turns > 0u &&
                                 source != NULL && target != source);
        const int is_tr = (s->field.trick_room_turns > 0u);
        if (is_tr && mist_blocks) {
            intimidate_after_boost(s, target, target_side, source, source_side, 0, 0);
            return 0;
        }
        if (!ab_ign && source != NULL && source != target &&
            (ab == ABILITY_CLEARBODY || ab == ABILITY_WHITESMOKE ||
             ab == ABILITY_FULLMETALBODY || ab == ABILITY_HYPERCUTTER)) {
            intimidate_after_boost(s, target, target_side, source, source_side, 0, 0);
            return 0;
        }
        if (!ab_ign && source != target && ab == ABILITY_MIRRORARMOR) {
            if (source != NULL && source->hp != 0u) {
                /* boost(negativeBoost, source, target, null, true)：走完整
                 * TryBoost（Clear Amulet/Clear Body/Mist/Hyper Cutter 可擋反彈；
                 * Mirror Armor effect.name 防再反彈，由 mon_change_boost 無 source 之
                 * 反彈限制近似） */
                (void)mon_change_boost(s, source, source_side, target, target_side,
                                       0, delta);
            }
            intimidate_after_boost(s, target, target_side, source, source_side, 0, 0);
            return 0;
        }
        if (mist_blocks) {
            intimidate_after_boost(s, target, target_side, source, source_side, 0, 0);
            return 0;
        }
    }
    target->boosts[0] = (int8_t)capped;
    /* AfterEachBoost：runEvent('AfterEachBoost', target, source, effect,
     * {atk: eff})。Defiant / Competitive 僅敵方施加且 statsLowered */
    if (eff < 0 && source != NULL && source_side != target_side && !ab_ign) {
        if (ab == ABILITY_DEFIANT) {
            apply_boost(s, target, 0, 2);
        } else if (ab == ABILITY_COMPETITIVE) {
            apply_boost(s, target, 2, 2);
        }
    }
    intimidate_after_boost(s, target, target_side, source, source_side, 1, eff);
    return eff;
}

void mon_init_from_config(MonState* mon, const StaticDB* db) {    const SpeciesEntry* entry = staticdb_get_species(db, mon->cfg.species_id, mon->cfg.forme_id);
    if (!entry) return;
    mon->current_species_id = mon->cfg.species_id;
    mon->current_forme_id = mon->cfg.forme_id;
    mon->current_types[0] = entry->types[0];
    mon->current_types[1] = entry->types[1];
    mon->current_ability_id = mon->cfg.ability_id;
    mon->current_item_id = mon->cfg.item_id;
    mon_recalc_stats(mon, entry);
    mon->max_hp = mon->stats[STAT_HP];
    mon->hp = mon->max_hp;
    /* pp 上限（champions calculatePP：(pp/5+1)*4）；ID 0（保留槽）pp = 0。
     * maxpp 持久化（M3d-2 N4）——init 計算一次，Stx 比對直讀 state。 */
    for (int i = 0; i < MOVE_SLOTS; i++) {
        const MoveEntry* mv = staticdb_get_move(db, mon->cfg.moves[i]);
        const uint8_t cap = mv ? (uint8_t)(((uint32_t)mv->pp / 5u + 1u) * 4u) : 0u;
        mon->pp[i] = cap;
        mon->maxpp[i] = cap;
    }
    mon->volatile_flags = 0u;
    memset(&mon->vol, 0, sizeof(mon->vol));
    if (mon->current_ability_id == ABILITY_ILLUSION) {
        mon->vol.locked_move_slot = 0xFFu;   /* C3 B1：未建立 illusion */
    }
    /* 開局 lead 語意（M3d-1 實測）：Showdown battle ctor 完成後 activeTurns
     * = 1（換入 switchIn 才是 0；dist 三個寫入點皆非開局 +1 之源——開局事實
     * 以 dump 對齊）；active_move_actions 起始 0（champions fakeout 語意：
     * 開局首回合可用）。 */
    mon->vol.active_turns = 1u;
    mon->vol.active_move_actions = 0u;
    memset(mon->boosts, 0, sizeof(mon->boosts));
    mon->status = 0u;
}

/* ------------------------------------------------------------------------- */
/* 執行（battle-actions.ts 基礎版）                                            */
/* ------------------------------------------------------------------------- */

typedef struct {
    int8_t  side;
    int8_t  slot;
    int32_t speed;
} ActiveRef;

/* battle.ts speedSort(actives, (a,b)=>b.speed-a.speed)：Selection Sort +
 * 同速平局 PRNG Fischer-Yates 洗牌。回傳排序後場上個體清單（含 PRNG 消耗）。
 * include_fainted：Showdown getAllActive(includeFainted) 語意——eachEvent
 * (Update/WeatherChange/TerrainChange/BeforeTurn) 用 false（排除已 faint）；
 * runSwitch/speedOrder 用 true。 */
static int collect_sort_actives(BattleState* s,
                                const int32_t (*speed_cache)[2],
                                int include_fainted,
                                ActiveRef out[SIDE_COUNT * 2]) {
    int n = 0;
    for (int side = 0; side < SIDE_COUNT; side++) {
        for (int slot = 0; slot < 2; slot++) {
            const int8_t ti = s->active_slots[side][slot];
            if (ti < 0) continue;
            if (!include_fainted &&
                (s->mons[side][ti].volatile_flags & MON_PERM_FAINTED) != 0u) {
                continue;
            }
            out[n].speed = speed_cache[side][slot];
            out[n].side = (int8_t)side;
            out[n].slot = (int8_t)slot;
            n++;
        }
    }
    int sorted = 0;
    while (sorted + 1 < n) {
        int next_idx[SIDE_COUNT * 2];
        int nidx = 1;
        next_idx[0] = sorted;
        for (int i = sorted + 1; i < n; i++) {
            const int32_t wa = out[next_idx[0]].speed;
            const int32_t wb = out[i].speed;
            const int delta = (wb > wa) - (wb < wa);
            if (delta < 0) continue;
            if (delta > 0) { nidx = 1; next_idx[0] = i; }
            else next_idx[nidx++] = i;
        }
        for (int k = 0; k < nidx; k++) {
            if (next_idx[k] != sorted + k) {
                ActiveRef tmp = out[sorted + k];
                out[sorted + k] = out[next_idx[k]];
                out[next_idx[k]] = tmp;
            }
        }
        if (nidx > 1) {
            int start = sorted, end = sorted + nidx;
            while (start < end - 1) {
                uint32_t nx = pr_random_from(s, (uint32_t)start, (uint32_t)end);
                if ((uint32_t)start != nx) {
                    ActiveRef tmp = out[start];
                    out[start] = out[nx];
                    out[nx] = tmp;
                }
                start++;
            }
        }
        sorted += nidx;
    }
    return n;
}

/* eachEvent('Update')：排序後逐個體跑 onUpdate handler（本批：Sitrus Berry
 * onUpdate：hp <= maxhp/2 → eatItem → heal 1/4）。 */
static void run_update_event(BattleState* s, const StaticDB* db,
                             const int32_t (*speed_cache)[2],
                             TurnQueue* q) {
    ActiveRef order[SIDE_COUNT * 2];
    const int n = collect_sort_actives(s, speed_cache, 0, order);
    for (int i = 0; i < n; i++) {
        const int8_t ti = s->active_slots[order[i].side][order[i].slot];
        if (ti < 0) continue;
        MonState* mon = &s->mons[order[i].side][ti];
        if (mon->hp == 0u) continue;
        /* onUpdate（pokemon 自身 handlers）：ability（subOrder 7）→ item（8）。
         * 本批：Thermal Exchange 治癒灼傷；Commander onUpdate；Trace 重試；樹果。 */
        /* C4 Commander onUpdate：abilities.ts commander onUpdate 先判
         * `queue.peek()?.choice === 'runSwitch'` → return（避免在 switch
         * action 尾 Update、runSwitch 尚未執行前先行配對/取消）。 */
        if (mon_effective_ability(s, mon) == ABILITY_COMMANDER &&
            !mon_ability_ignored(s, mon)) {
            const int peek_rs = (q != NULL && q->count > 0 &&
                                 q->list[0].kind == TA_RUN_SWITCH);
            if (!peek_rs) {
                commander_update(s, mon, order[i].side, order[i].slot, q);
            }
        }
        /* C5 B5：Trace onUpdate 重試（seek 狀態；NG 結束後 Start 亦設 seek）。 */
        if (mon->current_ability_id == ABILITY_TRACE &&
            !mon_ability_ignored(s, mon) && mon_trace_seek(mon)) {
            trace_update(s, db, mon, order[i].side,
                         (const int32_t (*)[2])speed_cache, q, 0);
        }
        if (mon->status != 0u && !mon_ability_ignored(s, mon)) {
            const uint16_t a = mon_effective_ability(s, mon);
            int cure = 0;
            if (a == ABILITY_IMMUNITY &&
                (mon->status & (STATUS_PSN | STATUS_TOX)) != 0u) cure = 1;
            else if ((a == ABILITY_THERMALEXCHANGE || a == ABILITY_WATERVEIL) &&
                     (mon->status & STATUS_BRN) != 0u &&
                     (mon->status & STATUS_TOX) == 0u) cure = 1;
            else if (a == ABILITY_LIMBER && (mon->status & STATUS_PAR) != 0u) cure = 1;
            else if ((a == ABILITY_INSOMNIA || a == ABILITY_VITALSPIRIT) &&
                     (mon->status & 0xF8u) == 0u &&
                     (mon->status & STATUS_SLEEP_TURNS_MASK) != 0u) cure = 1;
            else if (a == ABILITY_MAGMAARMOR && (mon->status & STATUS_FRZ) != 0u) cure = 1;
            if (cure) mon->status = 0u;
        }
        const uint16_t it = mon->current_item_id;
        if (it == ITEM_NONE) continue;
        switch (it) {
        case ITEM_SITRUSBERRY:
        case ITEM_ORANBERRY:
            if ((uint32_t)mon->hp * 2u <= (uint32_t)mon->max_hp) {
                (void)mon_eat_berry(s, mon, it);
            }
            break;
        case ITEM_LUMBERRY:
            if (mon->status != 0u ||
                (mon->volatile_flags & VOL_CONFUSION) != 0u) {
                (void)mon_eat_berry(s, mon, it);
            }
            break;
        case ITEM_CHESTOBERRY:
            if ((mon->status & 0xF8u) == 0u &&
                (mon->status & STATUS_SLEEP_TURNS_MASK) != 0u) {
                (void)mon_eat_berry(s, mon, it);
            }
            break;
        case ITEM_PECHABERRY:
            if ((mon->status & (STATUS_PSN | STATUS_TOX)) != 0u) {
                (void)mon_eat_berry(s, mon, it);
            }
            break;
        case ITEM_RAWSTBERRY:
            if ((mon->status & STATUS_BRN) != 0u &&
                (mon->status & STATUS_TOX) == 0u) {
                (void)mon_eat_berry(s, mon, it);
            }
            break;
        case ITEM_ASPEARBERRY:
            if ((mon->status & STATUS_FRZ) != 0u) {
                (void)mon_eat_berry(s, mon, it);
            }
            break;
        case ITEM_PERSIMBERRY:
            if ((mon->volatile_flags & VOL_CONFUSION) != 0u) {
                (void)mon_eat_berry(s, mon, it);
            }
            break;
        case ITEM_LEPPABERRY: {
            int any_zero = 0;
            for (int k = 0; k < MOVE_SLOTS; k++) {
                if (mon->maxpp[k] > 0u && mon->pp[k] == 0u) { any_zero = 1; break; }
            }
            if (any_zero) (void)mon_eat_berry(s, mon, it);
            break;
        }
        case ITEM_BOOSTERENERGY:
            /* onUpdate：無晴天/電氣場地時消耗並 addVolatile(fromBooster) */
            (void)booster_energy_try_use(s, mon);
            break;
        case ITEM_MENTALHERB:
            /* items.ts:3929 Mental Herb onUpdate：有 taunt/encore/disable
             * （等）時 useItem 消耗並清除所有條件。 */
            if ((mon->volatile_flags &
                 (VOL_TAUNT | VOL_ENCORE | VOL_DISABLE)) != 0u ||
                mon->vol.taunt_turns != 0u ||
                mon->vol.encore_info != 0u ||
                mon->vol.disable_info != 0u) {
                if (mon_use_item(s, mon, ITEM_MENTALHERB)) {
                    mon->volatile_flags &=
                        ~(VOL_TAUNT | VOL_ENCORE | VOL_DISABLE);
                    mon->vol.taunt_turns = 0u;
                    mon->vol.encore_info = 0u;
                    mon->vol.disable_info = 0u;
                }
            }
            break;
        default:
            break;
        }
    }
}

/* 單一能力值含階級（pokemon.getStat(stat, false, true)：含 boosts、無
 * ModifyStat 特性/道具事件；Protosynthesis/Quark Drive bestStat 與 Download 用） */
static int32_t mon_stat_with_boost(const MonState* mon, int stat_index) {
    static const uint8_t BOOST_MUL[7] = {2, 3, 4, 5, 6, 7, 8};
    int b = mon->boosts[stat_index - 1];
    uint32_t v = mon->stats[stat_index];
    if (b > 6) b = 6;
    if (b < -6) b = -6;
    if (b >= 0) return (int32_t)((uint64_t)v * BOOST_MUL[b] / 2u);
    return (int32_t)((uint64_t)v * 2u / BOOST_MUL[-b]);
}

/* pokemon.getBestStat(false, true)：atk→def→spa→spd→spe，嚴格大於才換 */
static int mon_best_stat_index(const MonState* mon) {
    static const uint8_t ORDER[5] = {STAT_ATK, STAT_DEF, STAT_SPA, STAT_SPD, STAT_SPE};
    int best = ORDER[0];
    int32_t bestv = -1;
    for (int i = 0; i < 5; i++) {
        int32_t v = mon_stat_with_boost(mon, ORDER[i]);
        if (v > bestv) { bestv = v; best = ORDER[i]; }
    }
    return best;
}

/* Protosynthesis / Quark Drive onWeatherChange / onTerrainChange / onStart。
 * 條件成立 → addVolatile（記錄 bestStat 於 vol.boosted_stat_info bits0..2）；
 * 條件消失且非 Booster Energy（bit3）→ removeVolatile。 */
static void mon_update_proto_quark(BattleState* s, MonState* mon) {
    if (mon == NULL || mon->hp == 0u) return;
    if (mon_ability_ignored(s, mon)) return;
    const uint16_t ab = mon_effective_ability(s, mon);
    const int from_booster = (mon->vol.boosted_stat_info & 0x08u) != 0u;
    if (ab == ABILITY_PROTOSYNTHESIS) {
        if (field_effective_weather(s) == WEATHER_SUNNY) {
            if ((mon->volatile_flags & VOL_PROTOSYNTHESIS) == 0u) {
                mon->volatile_flags |= VOL_PROTOSYNTHESIS;
                mon->vol.boosted_stat_info = (uint8_t)(
                    (mon->vol.boosted_stat_info & 0x08u) | mon_best_stat_index(mon));
            }
        } else if (!from_booster) {
            mon->volatile_flags &= ~VOL_PROTOSYNTHESIS;
            mon->vol.boosted_stat_info &= 0x08u;
        }
    } else if (ab == ABILITY_QUARKDRIVE) {
        if (s->field.terrain == TERRAIN_ELECTRIC) {
            if ((mon->volatile_flags & VOL_QUARK_DRIVE) == 0u) {
                mon->volatile_flags |= VOL_QUARK_DRIVE;
                mon->vol.boosted_stat_info = (uint8_t)(
                    (mon->vol.boosted_stat_info & 0x08u) | mon_best_stat_index(mon));
            }
        } else if (!from_booster) {
            mon->volatile_flags &= ~VOL_QUARK_DRIVE;
            mon->vol.boosted_stat_info &= 0x08u;
        }
    }
}

/* Booster Energy addVolatile('protosynthesis'/'quarkdrive')（effect=Booster
 * Energy → condition fromBooster=true，vol.boosted_stat_info bit3=0x08）。 */
static void mon_add_proto_quark_from_booster(const BattleState* s,
                                              MonState* mon) {
    if (mon == NULL || mon->hp == 0u || mon_ability_ignored(s, mon)) return;
    const uint16_t eab = mon_effective_ability(s, mon);
    uint64_t bit = 0u;
    if (eab == ABILITY_PROTOSYNTHESIS) bit = VOL_PROTOSYNTHESIS;
    else if (eab == ABILITY_QUARKDRIVE) bit = VOL_QUARK_DRIVE;
    else return;
    mon->volatile_flags |= bit;
    mon->vol.boosted_stat_info = (uint8_t)(0x08u | (uint8_t)mon_best_stat_index(mon));
}

/* Booster Energy onStart/onUpdate：hasAbility('protosynthesis') && !isWeather
 * ('sunnyday')（或 quarkdrive && !isTerrain('electricterrain')）→ useItem() +
 * addVolatile(fromBooster)。有晴天/電氣場地時不消耗，待 Update 或天氣結束後
 * 再嘗試。 */
static int booster_energy_try_use(BattleState* s, MonState* mon) {
    if (mon == NULL || mon->hp == 0u) return 0;
    if (mon->current_item_id != ITEM_BOOSTERENERGY) return 0;
    int use = 0;
    if (mon_ability_active(s, mon, ABILITY_PROTOSYNTHESIS) &&
        field_effective_weather(s) != WEATHER_SUNNY) {
        use = 1;
    } else if (mon_ability_active(s, mon, ABILITY_QUARKDRIVE) &&
               s->field.terrain != TERRAIN_ELECTRIC) {
        use = 1;
    }
    if (!use) return 0;
    if (!mon_use_item(s, mon, ITEM_BOOSTERENERGY)) return 0;
    mon_add_proto_quark_from_booster(s, mon);
    return 1;
}

/* eachEvent('TerrainChange', sourceEffect)：排序後逐個體跑 onTerrainChange
 * handler（場地種子 item.onTerrainChange → useItem；Quark Drive / Mimicry）。 */
static void run_terrain_change_event(BattleState* s,
                                     const int32_t (*speed_cache)[2]) {
    ActiveRef order[SIDE_COUNT * 2];
    const int n = collect_sort_actives(s, speed_cache, 0, order);
    for (int i = 0; i < n; i++) {
        const int8_t ti = s->active_slots[order[i].side][order[i].slot];
        if (ti < 0) continue;
        MonState* mon = &s->mons[order[i].side][ti];
        if (mon->hp == 0u) continue;
        /* ability onTerrainChange（subOrder 7）先於 item（subOrder 8） */
        if (mon_effective_ability(s, mon) == ABILITY_QUARKDRIVE) {
            mon_update_proto_quark(s, mon);
        }
        uint16_t it = mon->current_item_id;
        int match = 0;
        if (s->field.terrain == TERRAIN_GRASSY && it == ITEM_GRASSYSEED) match = 1;
        else if (s->field.terrain == TERRAIN_ELECTRIC && it == ITEM_ELECTRICSEED) match = 1;
        else if (s->field.terrain == TERRAIN_PSYCHIC && it == ITEM_PSYCHICSEED) match = 1;
        else if (s->field.terrain == TERRAIN_MISTY && it == ITEM_MISTYSEED) match = 1;
        if (match) mon_use_item(s, mon, it);
    }
}

/* eachEvent('WeatherChange', sourceEffect)：排序後逐個體跑 onWeatherChange
 * handler（Protosynthesis；無 handler 時仍消耗 speedSort 平局洗牌 PRNG）。 */
static void run_weather_change_event(BattleState* s,
                                     const int32_t (*speed_cache)[2]) {
    ActiveRef order[SIDE_COUNT * 2];
    const int n = collect_sort_actives(s, speed_cache, 0, order);
    for (int i = 0; i < n; i++) {
        const int8_t ti = s->active_slots[order[i].side][order[i].slot];
        if (ti < 0) continue;
        MonState* mon = &s->mons[order[i].side][ti];
        if (mon->hp == 0u) continue;
        if (mon_effective_ability(s, mon) == ABILITY_PROTOSYNTHESIS) {
            mon_update_proto_quark(s, mon);
        }
    }
}

/* field.setWeather（abilities：Drought / Drizzle / Sand Stream / Snow Warning）。
 * 回傳 1=成功、0=fail（同天氣 ability gen>5 直接 return false、無事件無骰）。
 * 注意：ability 的 durationCallback 亦看 source item（搖滾岩石類 → 8 回合）。 */
static int set_weather_ability(BattleState* s, uint8_t w, MonState* source,
                               const int32_t (*speed_cache)[2]) {
    if (s->field.weather == w) return 0;
    s->field.weather = w;
    s->field.weather_turns = 5u;
    if (source != NULL) {
        const uint16_t it = source->current_item_id;
        if ((w == WEATHER_SUNNY && it == ITEM_HEATROCK) ||
            (w == WEATHER_RAIN && it == ITEM_DAMPROCK) ||
            (w == WEATHER_SANDSTORM && it == ITEM_SMOOTHROCK) ||
            (w == WEATHER_SNOW && it == ITEM_ICYROCK)) {
            s->field.weather_turns = 8u;
        }
    }
    run_weather_change_event(s, speed_cache);
    return 1;
}

/* field.setTerrain（Surge abilities）。同場地 → return false（無事件無骰）。 */
static int set_terrain_ability(BattleState* s, uint8_t t, MonState* source,
                               const int32_t (*speed_cache)[2]) {
    if (s->field.terrain == t) return 0;
    s->field.terrain = t;
    s->field.terrain_turns = 5u;
    if (source != NULL && source->current_item_id == ITEM_TERRAINEXTENDER) {
        s->field.terrain_turns = 8u;
    }
    run_terrain_change_event(s, speed_cache);
    return 1;
}

/* battle.ts singleEvent('Start', ability, ..., pokemon) 的本批實作
 * （SwitchIn 之 onStart 與 Mega 後 setAbility 之 Start 共用）。
 * ex：depth 供 Trace 拷貝並觸發新特性 Start 之遞迴（上限 4 防環）；
 * q 供 Commander onStart 取消佇列行動；allow_fainted 供 NG onEnd 對 pending
 * faint（hp=0 尚未 resolveFaints）的 active 重啟特性。 */
static void ability_start_event(BattleState* s, const StaticDB* db, MonState* mon,
                                int side, const int32_t (*speed_cache)[2],
                                TurnQueue* q) {
    ability_start_event_ex(s, db, mon, side, speed_cache, 0, q, 0);
}

static void ability_start_event_ex(BattleState* s, const StaticDB* db, MonState* mon,
                                   int side, const int32_t (*speed_cache)[2], int depth,
                                   TurnQueue* q, int allow_fainted) {
    if (mon == NULL || mon_ability_ignored(s, mon) || depth > 4) return;
    if (mon->hp == 0u && !allow_fainted) return;
    const uint16_t ab = mon_effective_ability(s, mon);
    switch (ab) {
    case ABILITY_TRACE: {
        /* onStart：effectState.seek=true；任一 adjacentFoe 原始 ability 為
         * noability 或自身持 Ability Shield → seek=false（不 sample）；
         * 否則立即 singleEvent('Update')（trace_update）。 */
        mon->vol.cud_chew_berry_arg |= CUD_CHEW_TRACE_SEEK;
        int noability_adj = 0;
        for (int slot = 0; slot < 2; slot++) {
            const int8_t ti = s->active_slots[1 - side][slot];
            if (ti < 0) continue;
            const MonState* foe = &s->mons[1 - side][ti];
            if (foe->hp == 0u) continue;
            if (foe->current_ability_id == ABILITY_NONE) { noability_adj = 1; break; }
        }
        if (noability_adj || mon->current_item_id == ITEM_ABILITYSHIELD) {
            mon->vol.cud_chew_berry_arg &= (uint8_t)~CUD_CHEW_TRACE_SEEK;
            break;
        }
        trace_update(s, db, mon, side, speed_cache, q, depth);
        break;
    }
    case ABILITY_DOWNLOAD: {
        int32_t totaldef = 0, totalspd = 0;
        for (int slot = 0; slot < 2; slot++) {
            const int8_t ti = s->active_slots[1 - side][slot];
            if (ti < 0) continue;
            const MonState* foe = &s->mons[1 - side][ti];
            if (foe->hp == 0u) continue;
            totaldef += mon_stat_with_boost(foe, STAT_DEF);
            totalspd += mon_stat_with_boost(foe, STAT_SPD);
        }
        if (totaldef && totaldef >= totalspd) {
            (void)apply_boost(s, mon, 2, 1);   /* spa +1 */
        } else if (totalspd) {
            (void)apply_boost(s, mon, 0, 1);   /* atk +1 */
        }
        break;
    }
    case ABILITY_PROTOSYNTHESIS:
    case ABILITY_QUARKDRIVE:
        mon_update_proto_quark(s, mon);
        break;
    case ABILITY_INTIMIDATE: {
        /* pokemon.adjacentFoes()（doubles = side.foes() = 敵 active 槽序，
         * 只含 hp>0 者）；substitute → immune 無 boost */
        for (int slot = 0; slot < 2; slot++) {
            const int8_t ti = s->active_slots[1 - side][slot];
            if (ti < 0) continue;
            MonState* target = &s->mons[1 - side][ti];
            if (target->hp == 0u) continue;
            if ((target->volatile_flags & VOL_SUBSTITUTE) != 0u) continue;
            (void)intimidate_boost_atk(s, target, 1 - side, mon, side);
        }
        break;
    }
    case ABILITY_DROUGHT:
        (void)set_weather_ability(s, WEATHER_SUNNY, mon, speed_cache);
        break;
    case ABILITY_DRIZZLE:
        (void)set_weather_ability(s, WEATHER_RAIN, mon, speed_cache);
        break;
    case ABILITY_SANDSTREAM:
        (void)set_weather_ability(s, WEATHER_SANDSTORM, mon, speed_cache);
        break;
    case ABILITY_SNOWWARNING:
        (void)set_weather_ability(s, WEATHER_SNOW, mon, speed_cache);
        break;
    case ABILITY_CLOUDNINE:
    case ABILITY_AIRLOCK:
        /* abilities.ts:90/543：onStart → eachEvent('WeatherChange', this.effect)
         * （開始抑制場地天氣：Protosynthesis 等 onWeatherChange 重評估；
         * speedSort 平局洗牌耗 PRNG）。 */
        run_weather_change_event(s, speed_cache);
        break;
    case ABILITY_COMMANDER: {
        int cslot = -1;
        for (int sl = 0; sl < 2; sl++) {
            const int8_t cti = s->active_slots[side][sl];
            if (cti >= 0 && &s->mons[side][cti] == mon) {
                cslot = sl;
                break;
            }
        }
        if (cslot >= 0) commander_update(s, mon, side, cslot, q);
        break;
    }
    case ABILITY_NEUTRALIZINGGAS: {
        int nslot = -1;
        for (int sl = 0; sl < 2; sl++) {
            const int8_t nti = s->active_slots[side][sl];
            if (nti >= 0 && &s->mons[side][nti] == mon) {
                nslot = sl;
                break;
            }
        }
        if (nslot >= 0) ng_on_switch_in(s, db, mon, side, nslot, speed_cache);
        break;
    }
    case ABILITY_GRASSYSURGE:
        (void)set_terrain_ability(s, TERRAIN_GRASSY, mon, speed_cache);
        break;
    case ABILITY_PSYCHICSURGE:
        (void)set_terrain_ability(s, TERRAIN_PSYCHIC, mon, speed_cache);
        break;
    case ABILITY_ELECTRICSURGE:
        (void)set_terrain_ability(s, TERRAIN_ELECTRIC, mon, speed_cache);
        break;
    case ABILITY_MISTYSURGE:
        (void)set_terrain_ability(s, TERRAIN_MISTY, mon, speed_cache);
        break;
    default:
        break;
    }
}

/* ------------------------------------------------------------------------- */
/* M3f：Transform／Imposter（dist sim/pokemon.js:890-977 transformInto；      */
/*   data/moves.js:19862-19878 Transform.onHit；                             */
/*   data/abilities.js:2104-2115 Imposter.onSwitchIn；                        */
/*   champions clearVolatile data/mods/champions/scripts.js:260-307）         */
/* ------------------------------------------------------------------------- */

/* setAbility 對舊特性 singleEvent('End') 的副作用子集（abilities.js：
 * Protosynthesis:3469-3472 / Quark Drive:3605-3608 / Flash Fire:1337-1339 /
 * Unburden:5199-5201 移除對應 volatile）。Showdown setAbility 即使新舊特性
 * 相同也先跑 End 再依 isTransform 條件決定是否 Start（pokemon.js:1439-1459）。 */
static void mon_ability_end_volatiles(MonState* mon, uint16_t old_ab) {
    mon_clear_ability_state_bits(mon);
    if (old_ab == ABILITY_PROTOSYNTHESIS) {
        mon->volatile_flags &= ~VOL_PROTOSYNTHESIS;
    } else if (old_ab == ABILITY_QUARKDRIVE) {
        mon->volatile_flags &= ~VOL_QUARK_DRIVE;
    } else if (old_ab == ABILITY_FLASHFIRE) {
        mon->volatile_flags &= ~VOL_FLASH_FIRE;
    } else if (old_ab == ABILITY_UNBURDEN) {
        mon->volatile_flags &= ~VOL_UNBURDEN;
    } else if (old_ab == ABILITY_ILLUSION) {
        /* abilities.ts Illusion onEnd：清除假冒（Gastro Acid 等 End 事件）。 */
        if (mon->vol.locked_move_slot < TEAM_SIZE) {
            mon->vol.locked_move_slot = 0xFFu;
            mon->volatile_flags |= MON_PERM_ILLUSION_BROKEN;
        }
    }
}

/* 還原 Transform（champions clearVolatile scripts.js:270-273,306：
 * moveSlots=baseMoveSlots、transformed=false、ability=baseAbility、
 * setSpecies(baseSpecies) 重算物種/屬性/能力值；HP 不變）。
 * 呼叫端：switch_in 換下場舊個體、faint_mon 倒下個體。 */
static void mon_clear_transform(MonState* mon, const StaticDB* db) {
    if (mon == NULL || !mon->transformed) return;
    const uint16_t sp_id = mon->pre_species_id;
    const uint8_t fm_id = mon->pre_forme_id;
    const uint16_t ab_id = mon->pre_ability_id;
    mon->transformed = 0u;
    mon->current_species_id = sp_id;
    mon->current_forme_id = fm_id;
    mon_clear_ability_state_bits(mon);
    mon->current_ability_id = ab_id;
    const SpeciesEntry* sp = staticdb_get_species(db, sp_id, fm_id);
    if (sp != NULL) {
        mon->current_types[0] = sp->types[0];
        mon->current_types[1] = sp->types[1];
        /* setSpecies(baseSpecies) → spreadModify(baseStats, this.set)；C 端
         * mon_recalc_stats 用 cfg.evs/nature 重算（HP 欄同步等值）。 */
        mon_recalc_stats(mon, sp);
        if ((mon->volatile_flags & MON_PERM_TERA) != 0u) {
            if (mon->cfg.tera_type != TYPE_STELLAR) {
                /* getTypes()：非 Stellar 太晶 → 只用太晶屬性 */
                mon->current_types[0] = mon->cfg.tera_type;
                mon->current_types[1] = TYPE_NONE;
            } else {
                /* Stellar：getTypes 回 this.types（setSpecies 後＝物種基礎屬性） */
                mon->current_types[0] = sp->types[0];
                mon->current_types[1] = sp->types[1];
            }
        }
    }
    for (int i = 0; i < MOVE_SLOTS; i++) {
        mon->pp[i] = mon->saved_pp[i];
        mon->maxpp[i] = mon->saved_maxpp[i];
        mon->trans_moves[i] = 0u;
        mon->saved_pp[i] = 0u;
        mon->saved_maxpp[i] = 0u;
    }
    mon->pre_species_id = 0u;
    mon->pre_forme_id = 0u;
    mon->pre_ability_id = 0u;
}

/* pokemon.transformInto（dist sim/pokemon.js:890-977；champions 無覆寫）。
 * 回傳 1 成功、0 失敗（onHit return false → runMoveEffects didSomething false）。
 * 失敗條件逐條對照 pokemon.js:892：
 *   target.fainted / target.substitute(gen>=5) / target.transformed(gen>=2) /
 *   this.transformed(gen>=5) / target Eternatus-Eternamax /
 *   target Ogerpon|Terapagos 且任一方太晶化 / 變身者 Stellar 太晶。
 * C3：illusion 已建模（mon_illusion_active 檢查雙方 active Illusion → 失敗）。 */
static int mon_transform_into(BattleState* s, const StaticDB* db,
                              MonState* mon, int mon_side, int mon_slot,
                              MonState* target, int target_side,
                              const int32_t (*speed_cache)[2], TurnQueue* q) {
    if (mon == NULL || target == NULL) return 0;
    if (target->hp == 0u || (target->volatile_flags & MON_PERM_FAINTED) != 0u) {
        return 0;
    }
    /* abilities.ts transformInto：this.illusion || pokemon.illusion → 失敗。 */
    if (mon_illusion_active(s, mon_side, mon) ||
        mon_illusion_active(s, target_side, target)) {
        return 0;
    }
    if ((target->volatile_flags & VOL_SUBSTITUTE) != 0u) return 0;
    if (target->transformed) return 0;
    if (mon->transformed) return 0;
    /* Eternatus-Eternamax：species_id 890/forme 1（staticdb species.csv） */
    if (target->current_species_id == 890u && target->current_forme_id == 1u) {
        return 0;
    }
    const int mon_tera = (mon->volatile_flags & MON_PERM_TERA) != 0u;
    const int target_tera = (target->volatile_flags & MON_PERM_TERA) != 0u;
    /* Ogerpon=1017 / Terapagos=1024（baseSpecies 含其所有 forme） */
    if ((target->current_species_id == 1017u ||
         target->current_species_id == 1024u) &&
        (mon_tera || target_tera)) {
        return 0;
    }
    if (mon_tera && mon->cfg.tera_type == TYPE_STELLAR) return 0;

    /* 先快照目標（pokemon.js:891 species = pokemon.species、901-935 複製；
     * 允許 mon==target 之自我目標防禦）。 */
    const uint16_t t_species = target->current_species_id;
    const uint8_t t_forme = target->current_forme_id;
    const uint16_t t_ability = target->current_ability_id;
    uint8_t t_types[2];
    /* getTypes(true, true)：preterastallized（不套太晶）、excludeAdded。
     * 目標非 Stellar 太晶時 C 之 current_types 已是太晶屬性，需退回物種屬性；
     * 其餘（含 Stellar：exec_tera 保留原屬性）直接取 current_types。 */
    if (target_tera && target->cfg.tera_type != TYPE_STELLAR) {
        const SpeciesEntry* tsp =
            staticdb_get_species(db, t_species, t_forme);
        if (tsp != NULL) {
            t_types[0] = tsp->types[0];
            t_types[1] = tsp->types[1];
        } else {
            t_types[0] = target->current_types[0];
            t_types[1] = target->current_types[1];
        }
    } else {
        t_types[0] = target->current_types[0];
        t_types[1] = target->current_types[1];
    }
    uint16_t t_stats[STAT_COUNT];
    memcpy(t_stats, target->stats, sizeof(t_stats));
    int8_t t_boosts[BOOST_STAT_COUNT];
    memcpy(t_boosts, target->boosts, sizeof(t_boosts));
    uint16_t t_moves[MOVE_SLOTS];
    for (int i = 0; i < MOVE_SLOTS; i++) {
        t_moves[i] = mon_move_id(target, i);
    }
    const int t_focus = (target->volatile_flags & VOL_FOCUS_ENERGY) != 0u;

    /* 保存變身前的可還原狀態（cfg 不覆寫） */
    mon->pre_species_id = mon->current_species_id;
    mon->pre_forme_id = mon->current_forme_id;
    mon->pre_ability_id = mon->current_ability_id;
    for (int i = 0; i < MOVE_SLOTS; i++) {
        mon->saved_pp[i] = mon->pp[i];
        mon->saved_maxpp[i] = mon->maxpp[i];
    }

    /* setSpecies(species, effect, true)（isTransform=true）：species/forme/
     * types/stats（HP 除外；maxhp/hp 不動，pokemon.js:993-999）。setSpecies
     * 先以「目標物種 baseStats + 變身者自身 set」重算 storedStats 並把
     * pokemon.speed 暫設其 spe（pokemon.js:992,1009）；隨後 transformInto
     * 才以目標 storedStats 覆寫（907-910），但不再更新 speed 快取。C 依
     * exec_mega 同慣例把 speed_cache 更新為此中間 raw speed（能力升/道具
     * /特性加成待下一次 updateSpeed；行動佇列另用 mon_effective_speed）。 */
    mon->current_species_id = t_species;
    mon->current_forme_id = t_forme;
    mon->current_ability_id = t_ability;
    if (mon_tera && mon->cfg.tera_type != TYPE_STELLAR) {
        /* 變身者已太晶（非 Stellar）：getTypes() 只看太晶屬性 */
        mon->current_types[0] = mon->cfg.tera_type;
        mon->current_types[1] = TYPE_NONE;
    } else {
        mon->current_types[0] = t_types[0];
        mon->current_types[1] = t_types[1];
    }
    int32_t cache_speed = -1;
    const SpeciesEntry* target_sp =
        staticdb_get_species(db, t_species, t_forme);
    if (target_sp != NULL) {
        const uint16_t hp_stat_saved = mon->stats[STAT_HP];
        mon_recalc_stats(mon, target_sp);
        cache_speed = (int32_t)mon->stats[STAT_SPE];
        mon->stats[STAT_HP] = hp_stat_saved;
    }
    for (int st = STAT_ATK; st <= STAT_SPE; st++) {
        mon->stats[st] = t_stats[st];
    }
    if (cache_speed >= 0 && speed_cache != NULL) {
        ((int32_t (*)[2])speed_cache)[mon_side][mon_slot] = cache_speed;
    }
    /* 能力階級全 7 項複製（pokemon.js:933-936） */
    memcpy(mon->boosts, t_boosts, sizeof(mon->boosts));

    /* moveSlots 複製（pokemon.js:911,915-932）：每個招式 pp = maxpp =
     * min(5, dex move.pp)；maxpp 非 calculatePP（gen>=5 分支）。 */
    for (int i = 0; i < MOVE_SLOTS; i++) {
        mon->trans_moves[i] = t_moves[i];
        if (t_moves[i] == MOVE_NONE) {
            mon->pp[i] = 0u;
            mon->maxpp[i] = 0u;
        } else {
            const MoveEntry* mv = staticdb_get_move(db, t_moves[i]);
            uint8_t cap = 0u;
            if (mv != NULL) {
                cap = (mv->pp > 5u) ? 5u : mv->pp;
            }
            mon->pp[i] = cap;
            mon->maxpp[i] = cap;
        }
    }
    /* gen>=6 volatilesToCopy：dragoncheer/focusenergy/gmaxchistrike/laserfocus
     * （pokemon.js:937-947）；C 有建模者僅 focusenergy（VOL_FOCUS_ENERGY）。 */
    if (t_focus) {
        mon->volatile_flags |= VOL_FOCUS_ENERGY;
    } else {
        mon->volatile_flags &= ~VOL_FOCUS_ENERGY;
    }
    mon->transformed = 1u;

    /* setAbility(pokemon.ability, this, null, true, true)（pokemon.js:957,
     * 1427-1461）：End oldAbility；Start 僅當 gen>3 且舊特性 ID 不同
     * （gen9 isTransform）。 */
    const uint16_t old_ab = mon->pre_ability_id;
    mon_ability_end_volatiles(mon, old_ab);
    if (t_ability == ABILITY_ILLUSION) {
        /* C3 B1：Transform/Imposter 複製 Illusion 特性不會執行 onBeforeSwitchIn
         * → 不建立假冒（Showdown .illusion 保持 null）。 */
        mon->vol.locked_move_slot = 0xFFu;
    }
    if (t_ability != ABILITY_NONE && t_ability != old_ab) {
        ability_start_event(s, db, mon, mon_side, speed_cache, q);
    }
    return 1;
}

/* fieldEvent('SwitchIn', switchersIn) handler 排序與派發（本批：
 * ability onStart（onSwitchIn 映射；M3f 含 Imposter）＋ item onStart（場地種子）。
 * 依 resolvePriority：order asc（未定義→2^32 最後）、priority desc、
 * speed desc（speed = pokemon.speed - speedOrder.indexOf(fieldPos)/4）、
 * subOrder asc（Ability=7 / Item=8）、effectOrder asc；平手 PRNG 洗牌。 */
typedef struct {
    int8_t   side;
    int8_t   slot;
    int8_t   team;
    uint8_t  is_item;       /* 0=ability Start, 1=item Start */
    int32_t  priority;
    int32_t  order;
    int32_t  sub_order;
    int32_t  speed4;        /* speed * 4（- speedOrder idx，避免小數） */
    int32_t  effect_order;
    uint16_t id;            /* ability/item id（執行時快照） */
} SwitchInHandler;

static int sw_compare(const SwitchInHandler* a, const SwitchInHandler* b) {
    const uint32_t ao = a->order ? (uint32_t)a->order : 0xFFFFFFFFu;
    const uint32_t bo = b->order ? (uint32_t)b->order : 0xFFFFFFFFu;
    if (ao != bo) return (ao < bo) ? -1 : 1;
    if (a->priority != b->priority) return (a->priority > b->priority) ? -1 : 1;
    if (a->speed4 != b->speed4) return (a->speed4 > b->speed4) ? -1 : 1;
    if (a->sub_order != b->sub_order) return (a->sub_order < b->sub_order) ? -1 : 1;
    if (a->effect_order != b->effect_order) return (a->effect_order < b->effect_order) ? -1 : 1;
    return 0;
}

static void run_switch_in_events(BattleState* s, const StaticDB* db,
                                 TurnQueue* q,
                                 const int8_t tgt_side[4], const int8_t tgt_slot[4],
                                 const int8_t tgt_team[4], int n_tgts,
                                 const int32_t (*speed_cache)[2]) {
    if (n_tgts <= 0) return;
    /* runSwitch：speedSort(allActive(true))（含 fainted；平局 PRNG）→ speedOrder */
    ActiveRef sorted[SIDE_COUNT * 2];
    const int n_act = collect_sort_actives(s, speed_cache, 1, sorted);
    int speed_order_idx[SIDE_COUNT][2];
    for (int side = 0; side < SIDE_COUNT; side++)
        for (int slot = 0; slot < 2; slot++) speed_order_idx[side][slot] = 0;
    for (int i = 0; i < n_act; i++) {
        speed_order_idx[sorted[i].side][sorted[i].slot] = i;
    }
    /* fieldEvent('SwitchIn', switchersIn) 收集序：逐 side/slot 先收
     * onAnySwitchIn（White Herb：priority -2/subOrder Item 8），若為
     * target 再收自身 onSwitchIn（getCallback 映射 ability/item onStart；
     * 收集序 status/volatile/ability/item）。fainted 仍建 handler，執行
     * 時才跳過（對齊 fieldEvent 排序/PRNG）。 */
    SwitchInHandler h[16];
    int nh = 0;
    for (int side = 0; side < SIDE_COUNT; side++) {
        for (int slot = 0; slot < 2; slot++) {
            const int8_t ti = s->active_slots[side][slot];
            if (ti < 0) continue;
            const int team = (int)ti;
            MonState* mon = &s->mons[side][team];
            const int32_t sp4 = speed_cache[side][slot] * 4 -
                                speed_order_idx[side][slot];
            /* onAnySwitchIn：White Herb（onAnySwitchInPriority -2） */
            if (mon->current_item_id == ITEM_WHITEHERB && nh < 16) {
                SwitchInHandler* hh = &h[nh++];
                memset(hh, 0, sizeof(*hh));
                hh->side = (int8_t)side;
                hh->slot = (int8_t)slot;
                hh->team = (int8_t)team;
                hh->is_item = 2;        /* onAnySwitchIn item */
                hh->priority = -2;
                hh->order = 0;
                hh->sub_order = 8;
                hh->speed4 = sp4;
                hh->effect_order = 0;
                hh->id = ITEM_WHITEHERB;
            }
            /* C4 Commander onAnySwitchInPriority -2：任一 active Tatsugiri 的
             * onAnySwitchIn 呼叫其 onUpdate（is_item=3 特殊旗標）。 */
            if (mon_effective_ability(s, mon) == ABILITY_COMMANDER && nh < 16) {
                SwitchInHandler* hh = &h[nh++];
                memset(hh, 0, sizeof(*hh));
                hh->side = (int8_t)side;
                hh->slot = (int8_t)slot;
                hh->team = (int8_t)team;
                hh->is_item = 3;
                hh->priority = -2;
                hh->order = 0;
                hh->sub_order = 7;
                hh->speed4 = sp4;
                hh->effect_order = 0;
                hh->id = ABILITY_COMMANDER;
            }
            /* targets.includes(active)？ */
            int is_tgt = 0;
            for (int t = 0; t < n_tgts; t++) {
                if (tgt_side[t] == side && tgt_slot[t] == slot &&
                    tgt_team[t] == team) { is_tgt = 1; break; }
            }
            if (!is_tgt) continue;
            /* ability onSwitchIn（onStart）：收集序 ability 先於 item */
            const uint16_t ab = mon_effective_ability(s, mon);
            int ab_entry = 0;
            int32_t ab_prio = 0;
            switch (ab) {
            case ABILITY_INTIMIDATE:
            case ABILITY_DROUGHT:
            case ABILITY_DRIZZLE:
            case ABILITY_SANDSTREAM:
            case ABILITY_SNOWWARNING:
            case ABILITY_GRASSYSURGE:
            case ABILITY_PSYCHICSURGE:
            case ABILITY_ELECTRICSURGE:
            case ABILITY_MISTYSURGE:
            case ABILITY_TRACE:
            case ABILITY_DOWNLOAD:
            case ABILITY_IMPOSTER:
            case ABILITY_CLOUDNINE:
            case ABILITY_AIRLOCK:
            case ABILITY_COMMANDER:
                ab_entry = 1;
                break;
            case ABILITY_NEUTRALIZINGGAS:
                ab_entry = 1;
                ab_prio = 2;            /* onSwitchInPriority: 2 */
                break;
            case ABILITY_PROTOSYNTHESIS:
            case ABILITY_QUARKDRIVE:
                ab_entry = 1;
                ab_prio = -2;           /* onSwitchInPriority: -2 */
                break;
            default:
                break;
            }
            if (ab_entry && nh < 16) {
                SwitchInHandler* hh = &h[nh++];
                memset(hh, 0, sizeof(*hh));
                hh->side = (int8_t)side;
                hh->slot = (int8_t)slot;
                hh->team = (int8_t)team;
                hh->is_item = 0;
                hh->priority = ab_prio;
                hh->order = 0;
                hh->sub_order = 7;      /* Ability */
                hh->speed4 = sp4;
                hh->effect_order = 0;
                hh->id = ab;
            }
            const uint16_t it = mon->current_item_id;
            int it_entry = 0;
            int32_t it_prio = 0;
            int32_t it_sub = 8;
            if (it == ITEM_GRASSYSEED || it == ITEM_ELECTRICSEED ||
                it == ITEM_PSYCHICSEED || it == ITEM_MISTYSEED) {
                it_entry = 1;
                it_prio = -1;           /* onSwitchInPriority: -1 */
                it_sub = 8;
            } else if (it == ITEM_BOOSTERENERGY) {
                it_entry = 1;
                it_prio = -2;           /* onSwitchInPriority: -2 */
                it_sub = 8;
            }
            /* 注意：White Herb 定義了 onAnySwitchIn，getCallback 不再把
             * onSwitchIn fallback 到 onStart → 只收上方 onAnySwitchIn
             * priority -2 handler，不另建自身 onSwitchIn handler。 */
            if (it_entry && nh < 16) {
                SwitchInHandler* hh = &h[nh++];
                memset(hh, 0, sizeof(*hh));
                hh->side = (int8_t)side;
                hh->slot = (int8_t)slot;
                hh->team = (int8_t)team;
                hh->is_item = 1;
                hh->priority = it_prio;
                hh->order = 0;
                hh->sub_order = it_sub;
                hh->speed4 = sp4;
                hh->effect_order = 0;
                hh->id = it;
            }
        }
    }
    /* speedSort(handlers)：Selection Sort + 平局 PRNG 洗牌 */
    int sortedh = 0;
    while (sortedh + 1 < nh) {
        int next_idx[16];
        int nidx = 1;
        next_idx[0] = sortedh;
        for (int i = sortedh + 1; i < nh; i++) {
            const int delta = sw_compare(&h[next_idx[0]], &h[i]);
            if (delta < 0) continue;
            if (delta > 0) { nidx = 1; next_idx[0] = i; }
            else next_idx[nidx++] = i;
        }
        for (int k = 0; k < nidx; k++) {
            if (next_idx[k] != sortedh + k) {
                SwitchInHandler tmp = h[sortedh + k];
                h[sortedh + k] = h[next_idx[k]];
                h[next_idx[k]] = tmp;
            }
        }
        if (nidx > 1) {
            int start = sortedh, end = sortedh + nidx;
            while (start < end - 1) {
                uint32_t nx = pr_random_from(s, (uint32_t)start, (uint32_t)end);
                if ((uint32_t)start != nx) {
                    SwitchInHandler tmp = h[start];
                    h[start] = h[nx];
                    h[nx] = tmp;
                }
                start++;
            }
        }
        sortedh += nidx;
    }
    for (int i = 0; i < nh; i++) {
        const int side = h[i].side;
        const int team = h[i].team;
        MonState* mon = &s->mons[side][team];
        if (mon->hp == 0u) continue;
        if (h[i].is_item == 3) {
            if (mon_effective_ability(s, mon) == ABILITY_COMMANDER &&
                !mon_ability_ignored(s, mon)) {
                commander_update(s, mon, side, h[i].slot, q);
            }
            continue;
        }
        if (!h[i].is_item) {
            if (mon_effective_ability(s, mon) == h[i].id) {
                if (h[i].id == ABILITY_IMPOSTER) {
                    /* Imposter.onSwitchIn（abilities.js:2104-2110）：
                     * target = foe.active[foe.active.length - 1 - position]；
                     * 雙打 active 長度 2 → 對位交叉槽（1 - slot）。 */
                    const int foe_slot = 1 - (int)h[i].slot;
                    const int8_t fti = s->active_slots[1 - side][foe_slot];
                    if (fti >= 0) {
                        (void)mon_transform_into(
                            s, db, mon, side, (int)h[i].slot,
                            &s->mons[1 - side][fti], 1 - side,
                            (const int32_t (*)[2])speed_cache, q);
                    }
                } else {
                    ability_start_event(s, db, mon, side, speed_cache, q);
                }
            }
        } else {
            if (mon->current_item_id == h[i].id) {
                const uint16_t it = mon->current_item_id;
                if (it == ITEM_WHITEHERB) {
                    /* White Herb onStart/onAnySwitchIn：任一負向 boost →
                     * 全數歸零、useItem 消耗（並觸發 AfterUseItem/Unburden） */
                    int any_neg = 0;
                    for (int b = 0; b < BOOST_STAT_COUNT; b++) {
                        if (mon->boosts[b] < 0) any_neg = 1;
                    }
                    if (any_neg) {
                        for (int b = 0; b < BOOST_STAT_COUNT; b++) {
                            if (mon->boosts[b] < 0) mon->boosts[b] = 0;
                        }
                        (void)mon_use_item(s, mon, ITEM_WHITEHERB);
                    }
                } else if (it == ITEM_BOOSTERENERGY) {
                    (void)booster_energy_try_use(s, mon);
                } else {
                    int match = 0;
                    if (s->field.terrain == TERRAIN_GRASSY && it == ITEM_GRASSYSEED) match = 1;
                    else if (s->field.terrain == TERRAIN_ELECTRIC && it == ITEM_ELECTRICSEED) match = 1;
                    else if (s->field.terrain == TERRAIN_PSYCHIC && it == ITEM_PSYCHICSEED) match = 1;
                    else if (s->field.terrain == TERRAIN_MISTY && it == ITEM_MISTYSEED) match = 1;
                    if (match) mon_use_item(s, mon, it);
                }
            }
        }
    }
}

static void update_speed_cache(BattleState* s, int32_t speed_cache[SIDE_COUNT][2],
                               const StaticDB* db) {
    for (int side = 0; side < SIDE_COUNT; side++) {
        for (int slot = 0; slot < 2; slot++) {
            const int8_t ti = s->active_slots[side][slot];
            if (ti < 0) continue;
            speed_cache[side][slot] = mon_calc_speed(s, &s->mons[side][ti], side, db);
        }
    }
}

static void exec_mega(BattleState* s, const TurnAction* a, const StaticDB* db,
                      int32_t speed_cache[SIDE_COUNT][2]) {
    /* battle-actions.ts runMegaEvo。 */
    MonState* mon = &s->mons[a->side][a->team_idx];
    const ItemEntry* it = staticdb_get_item(db, mon->current_item_id);
    if (!it || it->mega_species_id == 0u || it->mega_species_id != mon->cfg.species_id) return;
    if ((mon->volatile_flags & MON_PERM_MEGA) != 0u) return;
    if ((s->sides[a->side].team_mechanic_flags & 2u) != 0u) return;  /* 每邊限一次 */
    const SpeciesEntry* mega = staticdb_get_species(db, it->mega_species_id, it->mega_forme_id);
    if (!mega) return;
    /* formeChange(speciesid, sourceItem, true)：型態/屬性/特性/實算能力值重算（HP 不變） */
    mon->current_species_id = it->mega_species_id;
    mon->current_forme_id = it->mega_forme_id;
    mon->current_types[0] = mega->types[0];
    mon->current_types[1] = mega->types[1];
    mon_clear_ability_state_bits(mon);
    mon->current_ability_id = mega->abilities[0];
    mon_recalc_stats(mon, mega);
    mon->volatile_flags |= MON_PERM_MEGA;
    s->sides[a->side].team_mechanic_flags |= 2u;
    /* Showdown formeChange → setAbility(newAbility, ..., isFromFormeChange=true)：
     * singleEvent('Start', newAbility, ..., mon)（gen>3）——Mega 特性
     * （Drought / Sand Stream / Snow Warning / Surge 等）於此觸發。
     * setSpecies 將 pokemon.speed 暫設 storedStats.spe（原始速度）→ 更新快取。 */
    speed_cache[a->side][a->slot] = (int32_t)mon->stats[STAT_SPE];
    ability_start_event(s, db, mon, a->side, (const int32_t (*)[2])speed_cache, NULL);
    for (int i = 0; i < TEAM_SIZE; i++) {
        (void)db; /* 隊伍其餘成員 canMegaEvo = false：由 side 旗標統一管理 */
    }
    /* AfterMega 事件：M3a 無 handler */
}

static void exec_tera(BattleState* s, const TurnAction* a) {
    /* battle-actions.ts terastallize（Ogerpon/Terapagos 型態變化屬 M3b 前範圍）。 */
    MonState* mon = &s->mons[a->side][a->team_idx];
    if ((mon->volatile_flags & MON_PERM_TERA) != 0u) return;
    mon->volatile_flags |= MON_PERM_TERA;
    s->sides[a->side].team_mechanic_flags |= 1u;
    const uint8_t t = mon->cfg.tera_type;
    if (t != TYPE_STELLAR) {
        mon->current_types[0] = t;      /* 太晶化：單一屬性 */
        mon->current_types[1] = TYPE_NONE;
    }
    /* Stellar：防守端保留原屬性（current_types 不變；M2 damage 已依此校準） */
}

static void switch_in(BattleState* s, int side, int pos, int team_idx,
                      const StaticDB* db, TurnQueue* q,
                      int32_t speed_cache[SIDE_COUNT][2]) {
    /* battle-actions.ts switchIn（M3a 基礎版：入場/出場事件 stub）。 */
    const int8_t old_ti = s->active_slots[side][pos];
    MonState* old_mon = (old_ti >= 0) ? &s->mons[side][old_ti] : NULL;
    if (old_mon && old_mon->hp > 0u) {
        /* runPursuitActivation（非 drag 路徑）：BeforeSwitchOut（M3a stub）→
         * gen>=5 eachEvent('Update')（場上個體依快取速度排序，平局洗牌耗 PRNG，
         * 並跑 onUpdate handlers；此時新個體尚未入場——排序用舊配置）。 */
        run_update_event(s, db, (const int32_t (*)[2])speed_cache, q);
        /* SwitchOut 事件（before clearVolatile）：Regenerator onSwitchOut 回復
         * baseMaxhp/3；Natural Cure onSwitchOut 清除異常（champions mod 版本）。 */
        if (!mon_ability_ignored(s, old_mon)) {
            const uint16_t oab = mon_effective_ability(s, old_mon);
            if (oab == ABILITY_REGENERATOR) {
                uint32_t amt = (uint32_t)old_mon->max_hp / 3u;
                if (amt < 1u) amt = 1u;
                (void)mon_heal_clamped(s, old_mon, amt, 0);
            } else if (oab == ABILITY_NATURALCURE) {
                if (old_mon->status != 0u) old_mon->status = 0u;
            }
        }
        /* C1c：abilities.ts Cloud Nine/Air Lock onEnd（切換下場）→
         * eachEvent('WeatherChange')。battle-actions.ts:120 singleEvent('End')
         * 在 active 仍指向舊個體時執行（新個體尚未入場）；ending 旗標使
         * 其 no longer suppress weather。暫時將舊個體特性清 0 模擬 ending。 */
        {
            const uint16_t oab2 = old_mon->current_ability_id;
            if (oab2 == ABILITY_CLOUDNINE || oab2 == ABILITY_AIRLOCK) {
                old_mon->current_ability_id = ABILITY_NONE;
                run_weather_change_event(s, (const int32_t (*)[2])speed_cache);
                old_mon->current_ability_id = oab2;
            } else if (oab2 == ABILITY_NEUTRALIZINGGAS) {
                ng_on_end(s, db, old_mon, speed_cache, q);
            }
        }
        /* End ability/item：M3a stub（Protosynthesis onEnd 等於 clearVolatile 涵蓋） */
        /* M3f：clearVolatile（champions scripts.js:260-307）先還原變身
         * （moveSlots=baseMoveSlots、species/ability/types/stats 回 base）。 */
        mon_clear_transform(old_mon, db);
        /* clearVolatile：boosts 歸零、區段 A+B 旗標清除、計數器清零。 */
        old_mon->volatile_flags &= ~(VOL_MASK_TURN | VOL_MASK_SWITCH);
        memset(&old_mon->vol, 0, sizeof(old_mon->vol));
        if (old_mon->current_ability_id == ABILITY_ILLUSION) {
            old_mon->vol.locked_move_slot = 0xFFu;
        }
        memset(old_mon->boosts, 0, sizeof(old_mon->boosts));
    }
    s->active_slots[side][pos] = (int8_t)team_idx;
    MonState* mon = &s->mons[side][team_idx];
    mon->vol.active_turns = 0u;
    mon->vol.active_move_actions = 0u;   /* switchIn 歸零（battle-actions.js:156） */
    mon_illusion_on_switch_in(s, side, pos, mon, team_idx);
    /* BeforeSwitchIn 事件：stub */
    /* runSwitch action（order 101）：speed = 新上場個體之當下速度；
     * 經排序窗口插入（comparePriority + PRNG 窗口）。 */
    TurnAction rs;
    memset(&rs, 0, sizeof(rs));
    rs.kind = TA_RUN_SWITCH;
    rs.order = TA_ORDER_RUN_SWITCH;
    rs.priority_x10 = 0;
    rs.frac_x10 = 0;
    rs.speed = mon_effective_speed(s, side, pos, db);
    rs.side = (int8_t)side;
    rs.slot = (int8_t)pos;
    rs.team_idx = (int8_t)team_idx;
    queue_insert_window(s, q, &rs);
    /* insertChoice 之 updateSpeed：新上場個體 speed 快取刷新 */
    speed_cache[side][pos] = rs.speed;
}

static void exec_switch(BattleState* s, const TurnAction* a, const StaticDB* db, TurnQueue* q,
                        int32_t speed_cache[SIDE_COUNT][2]) {
    switch_in(s, a->side, a->slot, a->team_idx, db, q, speed_cache);
}

static void exec_run_switch(BattleState* s, const TurnAction* a, const StaticDB* db,
                            TurnQueue* q, const int32_t speed_cache[SIDE_COUNT][2]) {
    /* battle-actions.ts runSwitch：
     * 1) 批次吸收佇列頭部連續 runSwitch actions（含當前 action）；
     * 2) speedSort(allActive)（Pokemon 比較 = 速度 desc；平局洗牌耗 PRNG）；
     * 3) fieldEvent('SwitchIn', switchersIn)（入場特性/道具 handler 排序＋派發）。 */
    (void)db;
    int8_t ts[4], to[4], tt[4];
    int nt = 0;
    if (a != NULL && a->kind == TA_RUN_SWITCH && nt < 4) {
        ts[nt] = a->side;
        to[nt] = a->slot;
        tt[nt] = a->team_idx;
        nt++;
    }
    while (q->count > 0 && q->list[0].kind == TA_RUN_SWITCH) {
        if (nt < 4) {
            ts[nt] = q->list[0].side;
            to[nt] = q->list[0].slot;
            tt[nt] = q->list[0].team_idx;
            nt++;
        }
        queue_shift(q);
    }
    run_switch_in_events(s, db, q, ts, to, tt, nt, speed_cache);
}

static int resolve_faints(BattleState* s, const StaticDB* db,
                          const int32_t (*speed_cache)[2], TurnQueue* q);

/* battle.start() 之開局入場事件（'start' action → 四隻 lead switchIn →
 * runSwitch 批次：speedSort(allActive)＋fieldEvent('SwitchIn') → runAction
 * 尾段 eachEvent('Update') → endTurn 補跑 turn/active_turns）。
 * 呼叫前：mons 已 mon_init、active_slots 放好指定 lead、rng 已種子；
 * 回傳時 turn=1、phase=PHASE_TURN_ACTION、lead active_turns=1。 */
int battle_start(BattleState* s, const StaticDB* db) {
    int8_t want[SIDE_COUNT][2];
    for (int side = 0; side < SIDE_COUNT; side++) {
        for (int slot = 0; slot < 2; slot++) {
            want[side][slot] = s->active_slots[side][slot];
            s->active_slots[side][slot] = -1;
        }
    }
    s->turn = 0;
    s->phase = PHASE_TURN_ACTION;
    s->game_over = 0;
    s->winner = -1;
    TurnQueue q;
    q.count = 0;
    int32_t speed_cache[SIDE_COUNT][2];
    memset(speed_cache, 0, sizeof(speed_cache));
    /* switchIn 順序（start action）：side 0..1、slot 0..1 */
    for (int side = 0; side < SIDE_COUNT; side++) {
        for (int slot = 0; slot < 2; slot++) {
            if (want[side][slot] >= 0) {
                switch_in(s, side, slot, want[side][slot], db, &q, speed_cache);
            }
        }
    }
    if (q.count > 0) {
        TurnAction act = q.list[0];
        queue_shift(&q);
        if (act.kind == TA_RUN_SWITCH) {
            exec_run_switch(s, &act, db, &q, speed_cache);
            resolve_faints(s, db, (const int32_t (*)[2])speed_cache, &q);
            if (!s->game_over) {
                /* runAction('runSwitch') 尾段：gen>=5 eachEvent('Update') */
                run_update_event(s, db, (const int32_t (*)[2])speed_cache, &q);
            }
        }
    }
    if (!s->game_over) {
        /* endTurn：turn++、場上活體 active_turns++ */
        s->turn++;
        for (int side = 0; side < SIDE_COUNT; side++) {
            for (int slot = 0; slot < 2; slot++) {
                const int8_t ti = s->active_slots[side][slot];
                if (ti < 0) continue;
                MonState* mon = &s->mons[side][ti];
                if ((mon->volatile_flags & MON_PERM_FAINTED) != 0u) continue;
                mon->vol.active_turns++;
            }
        }
    }
    s->phase = PHASE_TURN_ACTION;
    return 0;
}

/* ------------------------------------------------------------------------- */
/* 濒死（M3b 基礎版：標記 + 清掃；後備替換屬 M3d/M4 強制換人階段）              */
/* ------------------------------------------------------------------------- */

static void faint_mon(BattleState* s, int side, int team_idx,
                      const StaticDB* db,
                      const int32_t (*speed_cache)[2], TurnQueue* q) {
    MonState* mon = &s->mons[side][team_idx];
    if ((mon->volatile_flags & MON_PERM_FAINTED) != 0u) return;
    /* C1c：faint 前 singleEvent('End')（battle.ts:2622）：Cloud Nine/Air Lock
     * onEnd → eachEvent('WeatherChange')；NG onEnd 重啟其他 active 特性。
     * 此時死者仍為 active（fainted 尚未設定）但 ending → 不抑制天氣/特性，
     * 排序仍含該個體（speedSort 平局洗牌；C5 B6 使用既有 speed 快取）。 */
    if (mon->current_ability_id == ABILITY_CLOUDNINE ||
        mon->current_ability_id == ABILITY_AIRLOCK ||
        mon->current_ability_id == ABILITY_NEUTRALIZINGGAS) {
        const uint16_t f_ab = mon->current_ability_id;
        mon->hp = 0u;
        int32_t sc_local[SIDE_COUNT][2];
        const int32_t (*sc)[2] = speed_cache;
        if (sc == NULL) {
            memset(sc_local, 0, sizeof(sc_local));
            for (int sd = 0; sd < SIDE_COUNT; sd++) {
                for (int sl = 0; sl < 2; sl++) {
                    const int8_t ati = s->active_slots[sd][sl];
                    if (ati < 0) continue;
                    sc_local[sd][sl] = mon_calc_speed(s, &s->mons[sd][ati], sd, db);
                }
            }
            sc = (const int32_t (*)[2])sc_local;
        }
        if (f_ab == ABILITY_CLOUDNINE || f_ab == ABILITY_AIRLOCK) {
            run_weather_change_event(s, sc);
        } else {
            ng_on_end(s, db, mon, sc, q);
        }
    }
    mon->hp = 0u;
    /* resolveFaints → clearVolatile(false)（battle.js:2142）還原變身 */
    mon_clear_transform(mon, db);
    mon->volatile_flags |= MON_PERM_FAINTED;
    mon->volatile_flags &= ~(VOL_MASK_TURN | VOL_MASK_SWITCH);
    /* Oracle：faint 不清 activeTurns（mt_faint_replace 黃金——死者 R1 末
     * Stx active_turns 維持 init 值；其餘計數器/boosts 照清）。 */
    const uint8_t keep_turns = mon->vol.active_turns;
    const int had_illusion_ab = (mon->current_ability_id == ABILITY_ILLUSION);
    memset(&mon->vol, 0, sizeof(mon->vol));
    mon->vol.active_turns = keep_turns;
    if (had_illusion_ab) mon->vol.locked_move_slot = 0xFFu;
    memset(mon->boosts, 0, sizeof(mon->boosts));
    /* Faint 事件：M3c。后備替換：battle_replace（M3d-2）。 */
}

/* 複驗 N1/N2：apply/commit 拆分（同回合雙替換 endTurn 僅補跑一次）＋
 * 防呆加固（換入者不得為已上場個體——同雙佔防護）。 */
int battle_replace_apply(BattleState* s, int side, int slot, int team_idx) {
    if (side < 0 || side >= SIDE_COUNT || slot < 0 || slot >= 2) return -1;
    if (team_idx < 0 || team_idx >= TEAM_SIZE) return -2;
    const int8_t cur = s->active_slots[side][slot];
    if (cur >= 0 && (s->mons[side][cur].volatile_flags & MON_PERM_FAINTED) == 0u) {
        return -3;   /* 現任未 faint：非擊倒替換場景 */
    }
    MonState* mon = &s->mons[side][team_idx];
    if (mon->hp == 0u || (mon->volatile_flags & MON_PERM_FAINTED) != 0u) {
        return -4;   /* 換入者不可用 */
    }
    if (team_idx == s->active_slots[side][0] || team_idx == s->active_slots[side][1]) {
        return -4;   /* 換入者已在場（N2 同雙佔防護） */
    }
    /* 暫存舊 active 索引於新個體 last_move_target（bench/換下時已清零；
     * commit 收集 instaswitch 排序（舊個體速度）後立即復原 0）。 */
    mon->vol.last_move_target = (cur >= 0 && cur < TEAM_SIZE) ? (uint8_t)cur : 0u;
    s->active_slots[side][slot] = (int8_t)team_idx;
    /* 換入語意（Oracle dbg_seq2/dbg_sw 實測）：switchIn 設 active_turns=0
     * （battle-actions:155）；補跑 endTurn 在 commit（++ → 1）。 */
    mon->vol.active_turns = 0u;
    mon->vol.active_move_actions = 0u;
    /* 本批：C3 Illusion onBeforeSwitchIn 等價（instaswitch switchIn）。 */
    mon_illusion_on_switch_in(s, side, slot, mon, team_idx);
    /* bit0 pending；bits1..4 已替換槽位 mask（side*2+slot） */
    s->reserved |= (uint8_t)(0x01u | (uint8_t)(1u << (1 + side * 2 + slot)));
    return 0;
}

int battle_replace_commit(BattleState* s, const StaticDB* db) {
    /* Showdown 擊倒替補（requestState='switch' → side.chooseSwitch 產生
     * instaswitch actions）：commitChoices 依舊 active 速度 speedSort
     * （同速 PRNG shuffle）；每個 instaswitch 執行 switchIn（排入 runSwitch
     * action，經 insertChoice 窗口排序——新個體速度）→ 非最後一個
     * instaswitch 跳過 Update（nextAction?.choice === 'instaswitch'）→ 最後
     * 一個跑 eachEvent('Update') → runSwitch 批次執行 SwitchIn 特性/道具事件
     * → eachEvent('Update') → endTurn（turn++、activeTurns++）。 */
    if ((s->reserved & 0x01u) == 0u) return -5;
    const uint8_t rep_mask = (uint8_t)((s->reserved >> 1) & 0x0Fu);
    s->reserved &= (uint8_t)~(uint8_t)(0x01u | (0x0Fu << 1));

    TurnQueue inst;
    inst.count = 0;
    for (int side = 0; side < SIDE_COUNT; side++) {
        for (int slot = 0; slot < 2; slot++) {
            if ((rep_mask & (uint8_t)(1u << (side * 2 + slot))) == 0u) continue;
            const int new_team = s->active_slots[side][slot];
            if (new_team < 0) continue;
            MonState* nm = &s->mons[side][new_team];
            const int old_team = (int)nm->vol.last_move_target;
            nm->vol.last_move_target = 0u;   /* 復原暫存 */
            TurnAction ia;
            memset(&ia, 0, sizeof(ia));
            ia.kind = TA_SWITCH;
            ia.order = TA_ORDER_INSTASWITCH;
            ia.priority_x10 = 0;
            ia.speed = (old_team >= 0 && old_team < TEAM_SIZE)
                ? mon_calc_speed(s, &s->mons[side][old_team], side, db) : 0;
            ia.side = (int8_t)side;
            ia.slot = (int8_t)slot;
            ia.team_idx = (int8_t)old_team;
            ia.move_slot = (uint8_t)new_team;
            queue_push(&inst, &ia);
        }
    }
    if (inst.count == 0) return -5;
    /* commitChoices queue.sort()：instaswitch order 3，依 action.speed（舊
     * 個體 getActionSpeed）desc；同速平局 PRNG shuffle。 */
    turn_speed_sort(&inst, s);

    int32_t speed_cache[SIDE_COUNT][2];
    memset(speed_cache, 0, sizeof(speed_cache));
    update_speed_cache(s, speed_cache, db);

    TurnQueue q;
    q.count = 0;
    for (int i = 0; i < inst.count; i++) {
        const int side = inst.list[i].side;
        const int slot = inst.list[i].slot;
        const int new_team = s->active_slots[side][slot];
        if (new_team < 0) continue;
        MonState* nm = &s->mons[side][new_team];
        nm->vol.active_turns = 0u;
        nm->vol.active_move_actions = 0u;
        /* switchIn → queue.insertChoice({choice:'runSwitch', pokemon})：
         * insertChoice 先 updateSpeed（新個體），再窗口插入。 */
        TurnAction rs;
        memset(&rs, 0, sizeof(rs));
        rs.kind = TA_RUN_SWITCH;
        rs.order = TA_ORDER_RUN_SWITCH;
        rs.priority_x10 = 0;
        rs.speed = mon_effective_speed(s, side, slot, db);
        rs.side = (int8_t)side;
        rs.slot = (int8_t)slot;
        rs.team_idx = (int8_t)new_team;
        queue_insert_window(s, &q, &rs);
        speed_cache[side][slot] = rs.speed;
        /* runAction 尾段：nextAction 仍為 instaswitch 時跳過 gen>=5 Update */
        if (i + 1 < inst.count) continue;
        (void)resolve_faints(s, db, (const int32_t (*)[2])speed_cache, &q);
        if (s->game_over) return 0;
        run_update_event(s, db, (const int32_t (*)[2])speed_cache, &q);
    }
    /* runSwitch 批次（吸收佇列頭部連續 runSwitch） */
    if (q.count > 0) {
        TurnAction ra = q.list[0];
        queue_shift(&q);
        if (ra.kind == TA_RUN_SWITCH) {
            exec_run_switch(s, &ra, db, &q, speed_cache);
            (void)resolve_faints(s, db, (const int32_t (*)[2])speed_cache, &q);
            if (s->game_over) return 0;
            run_update_event(s, db, (const int32_t (*)[2])speed_cache, &q);
        }
    }
    /* endTurn：turn++、場上活體 active_turns++（含剛換入者 → 1） */
    s->turn++;
    for (int sd = 0; sd < SIDE_COUNT; sd++) {
        for (int sl = 0; sl < 2; sl++) {
            const int8_t ti = s->active_slots[sd][sl];
            if (ti < 0) continue;
            MonState* m = &s->mons[sd][ti];
            if ((m->volatile_flags & MON_PERM_FAINTED) != 0u) continue;
            m->vol.active_turns++;
        }
    }
    return 0;
}

int battle_replace(BattleState* s, int side, int slot, int team_idx,
                   const StaticDB* db) {
    const int rc = battle_replace_apply(s, side, slot, team_idx);
    if (rc != 0) return rc;
    return battle_replace_commit(s, db);
}

static int resolve_faints(BattleState* s, const StaticDB* db,
                          const int32_t (*speed_cache)[2], TurnQueue* q) {
    int new_faints = 0;
    /* 只掃場上（Showdown resolveFaints 處理 faintQueue——由場上傷害觸發）；
     * 板凳個體 hp=0 無 PERM，掃全隊會誤判新擊倒（M3d-2 實測）。 */
    for (int side = 0; side < SIDE_COUNT; side++) {
        for (int slot = 0; slot < 2; slot++) {
            const int8_t ti = s->active_slots[side][slot];
            if (ti < 0) continue;
            MonState* mon = &s->mons[side][ti];
            if (mon->hp == 0u && (mon->volatile_flags & MON_PERM_FAINTED) == 0u) {
                faint_mon(s, side, ti, db, speed_cache, q);
                new_faints++;
            }
        }
    }
    /* checkWin（M3b 基礎版：全隊瀕死 → 結束）——「隊伍成員」以
     * cfg.species_id != 0 界定（未 init 之板凳不算活人；否則小隊伍
     * 全滅永遠判定不出——mt_faint_double_replace R3 黃金）。 */
    for (int side = 0; side < SIDE_COUNT; side++) {
        int any = 0;
        for (int t = 0; t < TEAM_SIZE; t++) {
            if (s->mons[side][t].cfg.species_id != 0u &&
                (s->mons[side][t].volatile_flags & MON_PERM_FAINTED) == 0u) { any = 1; break; }
        }
        if (!any) {
            s->game_over = 1u;
            s->winner = (int8_t)(1 - side);
        }
    }
    return new_faints;
}

/* ------------------------------------------------------------------------- */
/* move 執行（M3b：champions gen 9 命中與傷害管線之子集）                       */
/*   前提（M3b 案例範圍）：無 secondary、無 self-boost、目標非守住/替身、        */
/*   無重導向/semi-invulnerable、無 ability 型吸收免疫、目標無 Pressure。       */
/* ------------------------------------------------------------------------- */

/* 守住家族 volatile 旗標（TryHit 攔截用；VOL_ENDURE/FOLLOW_ME/RAGE_POWDER 不攔截） */
#define VOL_PROTECT_FAMILY (VOL_PROTECT | VOL_SPIKY_SHIELD | VOL_BANEFUL_BUNKER | \
                            VOL_BURNING_BULWARK | VOL_SILK_TRAP | VOL_KINGSSHIELD)

/* battle.checkMoveBypassesProtect（dist battle.js 1084）：
 *   (category !== 'Status' || blockStatus) && move.flags.protect && HitProtect
 * → 不繞過（false）→ 攔截。否則繞過（true）。
 * variant 0..2（protect/spiky/baneful）blockStatus 預設 true；3..5
 * （burning/silk/king's）傳 blockStatus=false（不擋變化技）。 */
static int protect_blocks_move(const MoveEntry* mv, uint8_t variant) {
    const int block_status = (variant <= 2);
    if ((mv->effect_flags & MOVE_FLAG_PROTECT) == 0u) return 0;
    if (mv->category == CATEGORY_STATUS && !block_status) return 0;
    return 1;
}

/* M3g N2：Champions 的 Unseen Fist(260) / Piercing Drill(311) 透過
 * onHitProtect handler 對 contact 招回 false → checkMoveBypassesProtect
 * 回 true（穿過保護；不解除保護狀態）。Punching Glove 對 punch 招
 * onModifyMove 刪除 move.flags.contact（vendor items.js）→ 不算 contact，
 * 會被 Protect 擋下（複驗 N2a）。Protective Pads 不刪 flags.contact，
 * 故不影響本判定。 */
static int hit_protect_bypass_ability(const BattleState* s,
                                       const MonState* attacker,
                                       const MoveEntry* mv) {
    if (attacker == NULL) return 0;
    if ((mv->effect_flags & MOVE_FLAG_CONTACT) == 0u) return 0;
    if (attacker->current_item_id == ITEM_PUNCHINGGLOVE &&
        (mv->effect_flags & MOVE_FLAG_PUNCH) != 0u) {
        return 0;
    }
    return mon_ability_active(s, attacker, ABILITY_UNSEENFIST) ||
           mon_ability_active(s, attacker, ABILITY_PIERCINGDRILL);
}

/* 目標槽位（getMoveTargets 結果；spread 最多 3 個 = 鄰接隊友 + 雙敵） */
typedef struct {
    MonState* mon;
    int8_t    side;
    int8_t    team;
    int8_t    slot;
} MoveTgt;

/* 攻方特性是否無視守方可破特性（Mold Breaker / Teravolt / Turboblaze：
 * Showdown onModifyMove move.ignoreAbility = true；runEvent 對 flags.breakable
 * 之 holder handler 跳过）。 */
static int mon_ability_blocked_by_mold(const BattleState* s, const StaticDB* db,
                                       const MonState* attacker,
                                       const MonState* target) {
    if (mon_ability_ignored(s, attacker)) return 0;
    /* suppressingAbility：target.hasItem('Ability Shield') → 不抑制（C2 N2） */
    if (target->current_item_id == ITEM_ABILITYSHIELD) return 0;
    const uint16_t aab = mon_effective_ability(s, attacker);
    if (aab != ABILITY_MOLDBREAKER && aab != ABILITY_TERAVOLT &&
        aab != ABILITY_TURBOBLAZE) return 0;
    const AbilityEntry* e = staticdb_get_ability(db, target->current_ability_id);
    return (e != NULL && (e->effect_flags & ABILITY_FLAG_BREAKABLE)) ? 1 : 0;
}

/* battle.checkMoveMakesContact（Punching Glove onModifyMove 已刪 punch 招 contact；
 * Long Reach onModifyMove 亦刪 contact；Protective Pads 使 contact 判定為 false）。 */
static int move_makes_contact(const BattleState* s, const MonState* attacker,
                              const MoveEntry* mv) {
    if ((mv->effect_flags & MOVE_FLAG_CONTACT) == 0u) return 0;
    if (attacker->current_item_id == ITEM_PROTECTIVEPADS) return 0;
    if (attacker->current_item_id == ITEM_PUNCHINGGLOVE &&
        (mv->effect_flags & MOVE_FLAG_PUNCH) != 0u) return 0;
    if (mon_ability_active(s, attacker, ABILITY_LONGREACH)) return 0;
    return 1;
}

/* addVolatile('flinch') 之 TryAddVolatile：Inner Focus（可破特性；被 Mold
 * Breaker 抑制時失效）回 null 擋下。 */
static void mon_try_add_flinch(const BattleState* s, const StaticDB* db,
                               const MonState* attacker, MonState* target) {
    if (target == NULL || target->hp == 0u) return;
    if (mon_ability_active(s, target, ABILITY_INNERFOCUS) &&
        !mon_ability_blocked_by_mold(s, db, attacker, target)) {
        return;
    }
    target->volatile_flags |= VOL_FLINCH;
}

/* 招式屬性相剋位移（damage.c calc_type_mod 之輕量複本；Weakness Policy 條件用） */
static int32_t move_type_mod_vs(const StaticDB* db, uint8_t mtype, const MonState* def) {
    int mod = 0;
    if ((def->volatile_flags & MON_PERM_TERA) && mtype == TYPE_STELLAR) return 1;
    int counted = 0;
    for (int i = 0; i < 2; i++) {
        uint8_t dt = def->current_types[i];
        if (dt == TYPE_NONE || dt >= 18u) continue;
        if (dt == TYPE_FLYING && (def->volatile_flags & VOL_ROOST) != 0u) continue;
        counted++;
        uint8_t q2 = staticdb_type_multiplier_q2(db, dt, mtype);
        if (q2 == TYPE_CHART_RESIST) mod -= 1;
        else if (q2 == TYPE_CHART_WEAK) mod += 1;
    }
    /* N1：純 Flying + Roost → Normal（vendor getTypes 空→Normal） */
    if (counted == 0 && (def->volatile_flags & VOL_ROOST) != 0u &&
        mon_has_type(def, TYPE_FLYING)) {
        uint8_t q2 = staticdb_type_multiplier_q2(db, TYPE_NORMAL, mtype);
        if (q2 == TYPE_CHART_RESIST) mod -= 1;
        else if (q2 == TYPE_CHART_WEAK) mod += 1;
    }
    if (mod > 6) mod = 6;
    if (mod < -6) mod = -6;
    return mod;
}

/* ------------------------------------------------------------------------- */
/* C3 Illusion：鎖定目標 team_idx 存於 vol.locked_move_slot（未用槽），
 * 0xFF=無；MON_PERM_ILLUSION_BROKEN 表示已破功（下次換入清除重算）。 */
int mon_illusion_target(const BattleState* s, int side, const MonState* mon) {
    if (s == NULL || mon == NULL || side < 0 || side >= SIDE_COUNT) return -1;
    if (mon_effective_ability(s, mon) != ABILITY_ILLUSION) return -1;
    if ((mon->volatile_flags & MON_PERM_ILLUSION_BROKEN) != 0u) return -1;
    if (mon_ability_ignored(s, mon)) return -1;
    /* C3 verifier B1：只有場上 active 且實際建立過 illusion 者；板凳/未建立
     * （locked_move_slot==0 預設）不得誤判 target 0。 */
    int is_active = 0;
    for (int sl = 0; sl < 2; sl++) {
        const int8_t ati = s->active_slots[side][sl];
        if (ati >= 0 && ati < TEAM_SIZE &&
            &s->mons[side][ati] == mon) {
            is_active = 1;
            break;
        }
    }
    if (!is_active) return -1;
    const int ti = (int)mon->vol.locked_move_slot;
    if (ti < 0 || ti >= TEAM_SIZE) return -1;
    if (s->mons[side][ti].cfg.species_id == 0u) return -1;
    return ti;
}

static int mon_illusion_active(const BattleState* s, int side,
                               const MonState* mon) {
    return mon_illusion_target(s, side, mon) >= 0;
}

/* Illusion ability onBeforeSwitchIn：挑 side 隊伍最後一隻未瀕死成員（排除
 * 自己與對位約束：slot1 不可複製 slot0 active；C team_idx 順序近似
 * side.pokemon 序）。 */
static void mon_illusion_on_switch_in(BattleState* s, int side, int slot,
                                      MonState* mon, int team_idx) {
    if (mon == NULL || side < 0 || side >= SIDE_COUNT) return;
    if (mon_effective_ability(s, mon) != ABILITY_ILLUSION) return;
    mon->vol.locked_move_slot = 0xFFu;
    if (mon_ability_ignored(s, mon) || mon->transformed) return;
    mon->volatile_flags &= ~MON_PERM_ILLUSION_BROKEN;
    int skip_team = -1;
    if (slot == 1) {
        const int8_t s0 = s->active_slots[side][0];
        if (s0 >= 0 && s0 < TEAM_SIZE) skip_team = (int)s0;
    }
    for (int t = TEAM_SIZE - 1; t >= 0; t--) {
        if (t == team_idx || t == skip_team) continue;
        const MonState* c = &s->mons[side][t];
        if (c->cfg.species_id == 0u) continue;
        if (c->hp == 0u || (c->volatile_flags & MON_PERM_FAINTED) != 0u) continue;
        mon->vol.locked_move_slot = (uint8_t)t;
        break;
    }
}

/* C2：Encore / Disable / Taunt 輔助                                           */
/* ------------------------------------------------------------------------- */

static int mon_move_slot_of(const MonState* mon, uint16_t move_id) {
    for (int k = 0; k < MOVE_SLOTS; k++) {
        if (mon_move_id(mon, k) == move_id) return k;
    }
    return -1;
}

/* battle-queue.ts willMove(pokemon)：佇列中仍有該個體之 move action。 */
static int will_move_remaining(const TurnQueue* q, int side, int team) {
    if (q == NULL) return 0;
    for (int qi = 0; qi < q->count; qi++) {
        if (q->list[qi].kind == TA_MOVE &&
            q->list[qi].side == side &&
            q->list[qi].team_idx == team) {
            return 1;
        }
    }
    return 0;
}

/* battle.getRandomTarget（resolveAction 内嵌）：依 move.target class 抽目標並
 * 消耗對應 PRNG sample；輸出 target_side/target_slot（0xFF = self/all 無 loc）。 */
static void random_target_for_move(BattleState* s, int side, int slot,
                                   const MoveEntry* mv,
                                   uint8_t* out_side, uint8_t* out_slot) {
    *out_side = 0xFFu;
    *out_slot = 0xFFu;
    const uint8_t et = mv->target;
    if (et == TARGET_SELF || et == TARGET_ALL || et == TARGET_ALLY_SIDE ||
        et == TARGET_ALLY_TEAM || et == TARGET_ADJACENT_ALLY_OR_SELF) {
        return;
    }
    if (et == TARGET_ADJACENT_ALLY) {
        const int other = 1 - slot;
        const int8_t ati = s->active_slots[side][other];
        const int n_ally = (ati >= 0 && s->mons[side][ati].hp > 0u &&
                            (s->mons[side][ati].volatile_flags &
                             (MON_PERM_FAINTED | VOL_COMMANDER_ACTIVE)) == 0u)
                            ? 1 : 0;
        if (n_ally > 0) {
            (void)gen5_random(&s->rng.gen5, (uint32_t)n_ally);
            *out_side = (uint8_t)side;
            *out_slot = (uint8_t)other;
        }
        return;
    }
    int fslots[2]; int nf = 0;
    for (int fs = 0; fs < 2; fs++) {
        const int8_t fti = s->active_slots[1 - side][fs];
        if (fti >= 0 && s->mons[1 - side][fti].hp > 0u &&
            (s->mons[1 - side][fti].volatile_flags &
             (MON_PERM_FAINTED | VOL_COMMANDER_ACTIVE)) == 0u) {
            fslots[nf++] = fs;
        }
    }
    if (et == TARGET_NORMAL || et == TARGET_ADJACENT_FOE ||
        et == TARGET_RANDOM_NORMAL) {
        if (nf > 0) {
            uint32_t pick = gen5_random(&s->rng.gen5, (uint32_t)nf);
            *out_side = (uint8_t)(1 - side);
            *out_slot = (uint8_t)fslots[pick];
        } else {
            *out_side = (uint8_t)(1 - side);
            *out_slot = 0u;   /* champions getRandomTarget fallback foe.active[0] */
        }
        return;
    }
    /* 其餘（any/spread/foeSide 等）：randomFoe() sample（無 → active[0]） */
    if (nf > 0) {
        uint32_t pick = gen5_random(&s->rng.gen5, (uint32_t)nf);
        *out_side = (uint8_t)(1 - side);
        *out_slot = (uint8_t)fslots[pick];
    } else {
        *out_side = (uint8_t)(1 - side);
        *out_slot = 0u;
    }
}

/* abilities.ts aromaveil onAllyTryAddVolatile：disable/encore/taunt 阻擋
 * （同側任一有效 Aroma Veil；Mold Breaker 可破 breakable）。 */
static int aroma_veil_blocks(const BattleState* s, const StaticDB* db,
                             const MonState* attacker, int t_side) {
    for (int slot = 0; slot < 2; slot++) {
        const int8_t ti = s->active_slots[t_side][slot];
        if (ti < 0) continue;
        const MonState* am = &s->mons[t_side][ti];
        if (am->hp == 0u) continue;
        if (!mon_ability_active(s, am, ABILITY_AROMAVEIL)) continue;
        if (mon_ability_blocked_by_mold(s, db, attacker, am)) continue;
        return 1;
    }
    return 0;
}

/* 單項能力階級變化（battle.boost 的簡化完整版：ChangeBoost Simple/Contrary →
 * cap → TryBoost（Clear Amulet / Clear Body / White Smoke / Full Metal Body /
 * Mirror Armor / Mist）→ boostBy → AfterEachBoost Defiant/Competitive）。
 * source 可為 target（自身效果）或 attacker（敵方效果）；source==target 時
 * TryBoost 的敵方防護不觸發（Clear Amulet 之 `source && target===source` 豁免）。
 * 回傳實際階級增減（0 = 無變化）。 */
static int mon_change_boost(BattleState* s, MonState* target, int t_side,
                            MonState* source, int s_side,
                            int idx, int raw_delta) {
    if (idx < 0 || idx >= BOOST_STAT_COUNT) return 0;
    if (target == NULL || target->hp == 0u) return 0;
    if (raw_delta == 0) return 0;
    int delta = raw_delta;
    if (!mon_ability_ignored(s, target)) {
        if (mon_effective_ability(s, target) == ABILITY_SIMPLE) delta *= 2;
        else if (mon_effective_ability(s, target) == ABILITY_CONTRARY) delta = -delta;
    }
    const int cur = target->boosts[idx];
    int capped = cur + delta;
    if (capped > 6) capped = 6;
    if (capped < -6) capped = -6;
    const int eff = capped - cur;
    if (eff == 0) return 0;
    const int other = (source != NULL && source != target);
    if (eff < 0 && other) {
        if (target->current_item_id == ITEM_CLEARAMULET) return 0;
        if (!mon_ability_ignored(s, target)) {
            const uint16_t tab = mon_effective_ability(s, target);
            if (tab == ABILITY_CLEARBODY || tab == ABILITY_WHITESMOKE ||
                tab == ABILITY_FULLMETALBODY) return 0;
            if (tab == ABILITY_HYPERCUTTER && idx == 0) return 0;
            if (tab == ABILITY_BIGPECKS && idx == 1) return 0;
            if (tab == ABILITY_MIRRORARMOR) {
                /* 反彈再進入時 effect=Mirror Armor（禁止二次反彈） */
                if (source->hp != 0u &&
                    mon_effective_ability(s, source) != ABILITY_MIRRORARMOR) {
                    (void)mon_change_boost(s, source, s_side, target, t_side, idx, eff);
                }
                return 0;
            }
        }
        if (s->sides[t_side].mist_turns > 0u) return 0;
    }
    target->boosts[idx] = (int8_t)capped;
    if (eff < 0 && other && s_side != t_side && !mon_ability_ignored(s, target)) {
        const uint16_t tab = mon_effective_ability(s, target);
        if (tab == ABILITY_DEFIANT) {
            (void)mon_change_boost(s, target, t_side, target, t_side, 0, 2);
        } else if (tab == ABILITY_COMPETITIVE) {
            (void)mon_change_boost(s, target, t_side, target, t_side, 2, 2);
        }
    }
    return eff;
}

/* ------------------------------------------------------------------------- */
/* C4：Commander（Tatsugiri 978／Dondozo 977）                                 */
/*   - Tatsugiri: VOL_COMMANDER_ACTIVE (bit54) = commanding；VOL_TRAPPED     */
/*   - Dondozo: vol.cud_chew_berry_arg bit0 = commanded；VOL_TRAPPED          */
/* ------------------------------------------------------------------------- */

/* C4 verifier B3：Showdown baseSpecies 身分（Transform 不改 baseSpecies；
 * transformed 以 pre_species_id 還原基礎物種）。 */
static uint16_t mon_base_species_id(const MonState* mon) {
    return mon->transformed ? mon->pre_species_id : mon->current_species_id;
}

static int commander_has_commanding(const MonState* mon) {
    return (mon->volatile_flags & VOL_COMMANDER_ACTIVE) != 0u;
}
static int commander_has_commanded(const MonState* mon) {
    return (mon->vol.cud_chew_berry_arg & 0x01u) != 0u;
}

static void commander_cancel_action(TurnQueue* q, int side, int slot,
                                    int team_idx) {
    if (q == NULL) return;
    int w = 0;
    for (int i = 0; i < q->count; i++) {
        const TurnAction* a = &q->list[i];
        int rm = 0;
        if (a->kind == TA_MOVE && a->side == (int8_t)side &&
            a->team_idx == (int8_t)team_idx) {
            rm = 1;
        } else if (a->kind == TA_SWITCH && a->side == (int8_t)side &&
                   a->slot == (int8_t)slot) {
            rm = 1;
        } else if ((a->kind == TA_MEGA || a->kind == TA_TERA) &&
                   a->side == (int8_t)side &&
                   a->team_idx == (int8_t)team_idx) {
            rm = 1;
        }
        if (!rm) q->list[w++] = *a;
    }
    q->count = w;
}

static void commander_update(BattleState* s, MonState* mon, int side, int slot,
                             TurnQueue* q) {
    if (mon == NULL || mon->hp == 0u) return;
    if (mon_ability_ignored(s, mon)) return;
    if (mon_base_species_id(mon) != 978u) return;   /* 非 Tatsugiri base */
    const int8_t ati = s->active_slots[side][1 - slot];
    MonState* ally = NULL;
    if (ati >= 0) {
        MonState* a = &s->mons[side][ati];
        if (a->hp > 0u && (a->volatile_flags & MON_PERM_FAINTED) == 0u) {
            ally = a;
        }
    }
    const int pair_ok = (ally != NULL && mon_base_species_id(ally) == 977u);
    if (!pair_ok) {
        if (commander_has_commanding(mon)) {
            mon->volatile_flags &= ~VOL_COMMANDER_ACTIVE;
            if ((mon->volatile_flags & VOL_INGRAIN) == 0u) {
                mon->volatile_flags &= ~VOL_TRAPPED;
            }
        }
        return;
    }
    if (!commander_has_commanding(mon)) {
        if (commander_has_commanded(ally)) return;
        const int team_idx = (int)s->active_slots[side][slot];
        commander_cancel_action(q, side, slot, team_idx);
        mon->volatile_flags |= (VOL_COMMANDER_ACTIVE | VOL_TRAPPED);
        ally->vol.cud_chew_berry_arg |= 0x01u;
        ally->volatile_flags |= VOL_TRAPPED;
        /* commanded.onStart：boost({atk:2,spa:2,spe:2,def:2,spd:2}) */
        static const int CMD_BOOST_ORDER[5] = {0, 2, 4, 1, 3};
        for (int k = 0; k < 5; k++) {
            (void)mon_change_boost(s, ally, side, NULL, side,
                                   CMD_BOOST_ORDER[k], 2);
        }
    }
}

/* ------------------------------------------------------------------------- */
/* C5：Neutralizing Gas（onSwitchIn suppression / onEnd restart abilities）   */
/* ------------------------------------------------------------------------- */

static int ng_other_active(const BattleState* s, const MonState* source) {
    for (int side = 0; side < SIDE_COUNT; side++) {
        for (int slot = 0; slot < 2; slot++) {
            const int8_t ti = s->active_slots[side][slot];
            if (ti < 0 || ti >= TEAM_SIZE) continue;
            const MonState* m = &s->mons[side][ti];
            if (m == source) continue;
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

static void ng_on_switch_in(BattleState* s, const StaticDB* db,
                            MonState* source, int side, int slot,
                            const int32_t (*speed_cache)[2]) {
    (void)db; (void)side; (void)slot; (void)speed_cache;
    if (source == NULL) return;
    source->volatile_flags &= ~MON_NG_ENDING_BIT;
    if (source->current_ability_id != ABILITY_NEUTRALIZINGGAS) return;
    /* abilities.ts neutralizinggas.onSwitchIn：對所有 active（含自己）：
     * Ability Shield / commanding 跳過；Illusion active → singleEvent End
     * （清除假冒）。Slow Start volatile 本引擎以 active_turns 近似；
     * strong weathers 未建模。 */
    for (int tside = 0; tside < SIDE_COUNT; tside++) {
        for (int tslot = 0; tslot < 2; tslot++) {
            const int8_t ti = s->active_slots[tside][tslot];
            if (ti < 0 || ti >= TEAM_SIZE) continue;
            MonState* t = &s->mons[tside][ti];
            if ((t->volatile_flags & MON_PERM_FAINTED) != 0u) continue;
            if (t->current_item_id == ITEM_ABILITYSHIELD) continue;
            if ((t->volatile_flags & VOL_COMMANDER_ACTIVE) != 0u) continue;
            if (t->current_ability_id == ABILITY_ILLUSION &&
                (t->volatile_flags & MON_PERM_ILLUSION_BROKEN) == 0u &&
                t->vol.locked_move_slot < TEAM_SIZE) {
                t->volatile_flags |= MON_PERM_ILLUSION_BROKEN;
                t->vol.locked_move_slot = 0xFFu;
            }
        }
    }
}

static void ng_on_end(BattleState* s, const StaticDB* db, MonState* source,
                      const int32_t (*speed_cache)[2], TurnQueue* q) {
    if (source == NULL) return;
    if (source->transformed) return;
    if (ng_other_active(s, source)) return;
    if ((source->volatile_flags & MON_NG_ENDING_BIT) != 0u) return;
    source->volatile_flags |= MON_NG_ENDING_BIT;
    int32_t local_sc[SIDE_COUNT][2];
    const int32_t (*sc)[2] = speed_cache;
    if (sc == NULL) {
        memset(local_sc, 0, sizeof(local_sc));
        for (int sd = 0; sd < SIDE_COUNT; sd++) {
            for (int sl = 0; sl < 2; sl++) {
                const int8_t ati = s->active_slots[sd][sl];
                if (ati < 0) continue;
                local_sc[sd][sl] = mon_calc_speed(s, &s->mons[sd][ati], sd, db);
            }
        }
        sc = (const int32_t (*)[2])local_sc;
    }
    ActiveRef sorted[SIDE_COUNT * 2];
    const int n = collect_sort_actives(s, sc, 0, sorted);
    for (int i = 0; i < n; i++) {
        const int tside = sorted[i].side;
        const int tslot = sorted[i].slot;
        const int8_t ti = s->active_slots[tside][tslot];
        if (ti < 0) continue;
        MonState* tm = &s->mons[tside][ti];
        if (tm == source) continue;
        /* C5 B3：hp=0 但尚未 resolveFaints 的 pending-faint active 仍要重啟
         * （Showdown getAllActive 只排除 fainted 布林）。 */
        if ((tm->volatile_flags & MON_PERM_FAINTED) != 0u) continue;
        if (tm->current_item_id == ITEM_ABILITYSHIELD) continue;
        const AbilityEntry* ae = (db != NULL)
            ? staticdb_get_ability(db, tm->current_ability_id) : NULL;
        if (ae != NULL && (ae->effect_flags & ABILITY_FLAG_CANTSUPPRESS)) continue;
        ability_start_event_ex(s, db, tm, tside, sc, 0, q, 1);
    }
}

/* Damage 事件之簡化版（onDamagingHit 反傷／Rocky Helmet 等非 Move 傷害用）：
 * Magic Guard（非 Move 效果）→ 0（且短路後續 handler）；Focus Band 之
 * onDamage 先擲 random(10)（即使非 Move 效果也消耗骰）但僅對 Move 效果保命。 */
static int mon_apply_damage_event(BattleState* s, int side, int team_idx,
                                  uint32_t amount, int is_move_effect) {
    MonState* mon = &s->mons[side][team_idx];
    if (mon->hp == 0u) return 0;
    if (amount == 0u) return 0;
    if (amount < 1u) amount = 1u;
    if (!is_move_effect) {
        if (mon_ability_active(s, mon, ABILITY_MAGICGUARD)) return 0;
    }
    int dmg = (int)amount;
    if (dmg > (int)mon->hp) dmg = (int)mon->hp;
    if (mon->current_item_id == ITEM_FOCUSBAND) {
        const uint32_t roll = gen5_random(&s->rng.gen5, 10u);
        if (is_move_effect && roll == 0u && dmg >= (int)mon->hp) {
            dmg = (int)mon->hp - 1;
            if (dmg < 0) dmg = 0;
        }
    }
    mon->hp = (uint16_t)(mon->hp - (uint16_t)dmg);
    /* 不立即 faint_mon：Showdown pokemon.faint() 只排 faintQueue，fainted 布林
     * 與 clearVolatile 延至 resolveFaints（同擊後續 handler/Update 排序仍含此個體）。
     * 複驗員 batch2 N10。 */
    return dmg;
}

/* onDamagingHit 事件（spreadMoveHit 尾段；secondaries/forceSwitch 之後）：
 * 對每個被傷害目標依 compareLeftToRightOrder（onDamagingHitOrder asc →
 * priority → index；單一目標內 ability → item → source onSource），跑：
 *  - order 1：Rough Skin / Iron Barbs（1/8）、Aftermath（倒下且 contact → 1/4）
 *  - order 2：Rocky Helmet（contact → 1/6）
 *  - default ability：Stamina / Weak Armor / Justified / Water Compaction /
 *    Thermal Exchange / Rattled / Static / Flame Body / Poison Point /
 *    Effect Spore / Mummy / Wandering Spirit / Gooey / Toxic Debris / Seed Sower
 *  - default item：Weakness Policy / Air Balloon
 *  - source onSourceDamagingHit：Poison Touch
 * 順序與 PRNG 消耗 1:1 對齊 Showdown 事件排序。 */
static void run_damaging_hit_handlers(BattleState* s, const StaticDB* db,
                                      const TurnAction* act, MonState* attacker,
                                      const MoveEntry* mv, MoveTgt* tgts,
                                      int n_tgts, const int* alive,
                                      const int* type_mod_i, int fixed_or_cb,
                                      const int32_t (*speed_cache)[2],
                                      TurnQueue* q) {
    const int contact = move_makes_contact(s, attacker, mv);
    const int move_is_physical = (mv->category == CATEGORY_PHYSICAL);
    const uint8_t mtype = effective_move_type(s, attacker, mv);
    /* C3 Illusion onDamagingHit：命中受傷即破功（清除假冒、永久 broken 旗標）。 */
    for (int i = 0; i < n_tgts; i++) {
        if (!alive[i]) continue;
        MonState* target = tgts[i].mon;
        if (mon_illusion_active(s, tgts[i].side, target)) {
            target->volatile_flags |= MON_PERM_ILLUSION_BROKEN;
            target->vol.locked_move_slot = 0xFFu;
        }
    }
    /* compareLeftToRightOrder：order asc → priority desc → index asc（array target
     * 之 handler.index = 目標在 damagedTargets 之次序）。故先跑「全部目標」之
     * order1（Rough Skin/Iron Barbs/Aftermath），再跑全部目標之 order2
     * （Rocky Helmet），最後才逐目標預設 order（ability → item → source
     * Poison Touch；同 index 收集序）。複驗員 batch2 B2。 */
    for (int pass = 1; pass <= 2; pass++) {
        for (int i = 0; i < n_tgts; i++) {
            if (!alive[i]) continue;
            MonState* target = tgts[i].mon;
            const uint16_t tab = mon_effective_ability(s, target);
            const int tab_active = !mon_ability_ignored(s, target) &&
                                   !mon_ability_blocked_by_mold(s, db, attacker, target) &&
                                   (tab != ABILITY_NONE);
            if (pass == 1) {
                if (contact && tab_active) {
                    if ((tab == ABILITY_ROUGHSKIN || tab == ABILITY_IRONBARBS) &&
                        attacker->hp != 0u) {
                        uint32_t amt = (uint32_t)attacker->max_hp / 8u;
                        if (amt < 1u) amt = 1u;
                        (void)mon_apply_damage_event(s, act->side, act->team_idx, amt, 0);
                    } else if (tab == ABILITY_AFTERMATH && target->hp == 0u &&
                               attacker->hp != 0u) {
                        uint32_t amt = (uint32_t)attacker->max_hp / 4u;
                        if (amt < 1u) amt = 1u;
                        (void)mon_apply_damage_event(s, act->side, act->team_idx, amt, 0);
                    }
                }
            } else {
                if (contact && target->current_item_id == ITEM_ROCKYHELMET &&
                    attacker->hp != 0u) {
                    uint32_t amt = (uint32_t)attacker->max_hp / 6u;
                    if (amt < 1u) amt = 1u;
                    (void)mon_apply_damage_event(s, act->side, act->team_idx, amt, 0);
                }
            }
        }
    }
    for (int i = 0; i < n_tgts; i++) {
        if (!alive[i]) continue;
        MonState* target = tgts[i].mon;
        const int t_side = tgts[i].side;
        const uint16_t tab = mon_effective_ability(s, target);
        const int tab_active = !mon_ability_ignored(s, target) &&
                               !mon_ability_blocked_by_mold(s, db, attacker, target) &&
                               !(mon_effective_ability(s, target) == ABILITY_NONE);
        /* --- default ability（order 無定義） --- */
        if (tab_active) {
            switch (tab) {
            case ABILITY_STAMINA:
                (void)mon_change_boost(s, target, t_side, attacker, act->side, 1, 1);
                break;
            case ABILITY_WEAKARMOR:
                if (move_is_physical) {
                    /* boost({def:-1, spe:2}, target, target)（插入序） */
                    (void)mon_change_boost(s, target, t_side, target, t_side, 1, -1);
                    (void)mon_change_boost(s, target, t_side, target, t_side, 4, 2);
                }
                break;
            case ABILITY_JUSTIFIED:
                if (mtype == TYPE_DARK) {
                    (void)mon_change_boost(s, target, t_side, attacker, act->side, 0, 1);
                }
                break;
            case ABILITY_WATERCOMPACTION:
                if (mtype == TYPE_WATER) {
                    (void)mon_change_boost(s, target, t_side, attacker, act->side, 1, 2);
                }
                break;
            case ABILITY_THERMALEXCHANGE:
                if (mtype == TYPE_FIRE) {
                    (void)mon_change_boost(s, target, t_side, attacker, act->side, 0, 1);
                }
                break;
            case ABILITY_STEAMENGINE:
                /* vendor abilities.ts:4568 steamengine onDamagingHit:
                 * Water/Fire -> boost({spe: 6}). */
                if (mtype == TYPE_FIRE || mtype == TYPE_WATER) {
                    (void)mon_change_boost(s, target, t_side, attacker, act->side, 4, 6);
                }
                break;
            case ABILITY_RATTLED:
                if (mtype == TYPE_DARK || mtype == TYPE_BUG || mtype == TYPE_GHOST) {
                    (void)mon_change_boost(s, target, t_side, attacker, act->side, 4, 1);
                }
                break;
            case ABILITY_STATIC:
                if (contact && gen5_random(&s->rng.gen5, 10u) < 3u) {
                    (void)try_set_status(s, act->side, attacker, 2u, t_side); /* par */
                }
                break;
            case ABILITY_FLAMEBODY:
                if (contact && gen5_random(&s->rng.gen5, 10u) < 3u) {
                    (void)try_set_status(s, act->side, attacker, 1u, t_side); /* brn */
                }
                break;
            case ABILITY_POISONPOINT:
                if (contact && gen5_random(&s->rng.gen5, 10u) < 3u) {
                    (void)try_set_status(s, act->side, attacker, 3u, t_side); /* psn */
                }
                break;
            case ABILITY_EFFECTSPORE:
                if (contact &&
                    !mon_has_type(attacker, TYPE_GRASS) &&
                    !mon_ability_active(s, attacker, ABILITY_OVERCOAT) &&
                    attacker->current_item_id != ITEM_SAFETYGOGGLES) {
                    /* source.runStatusImmunity('powder')：草系/Overcoat/Safety
                     * Goggles 免疫（Safety Goggles onImmunity powder；複驗員 B4） */
                    const uint32_t r = gen5_random(&s->rng.gen5, 100u);
                    if (r < 11u) {
                        (void)try_set_status(s, act->side, attacker, 5u, t_side); /* slp */
                    } else if (r < 21u) {
                        (void)try_set_status(s, act->side, attacker, 2u, t_side); /* par */
                    } else if (r < 30u) {
                        (void)try_set_status(s, act->side, attacker, 3u, t_side); /* psn */
                    }
                }
                break;
            case ABILITY_MUMMY:
                if (contact && attacker->hp != 0u &&
                    attacker->current_item_id != ITEM_ABILITYSHIELD) {
                    const AbilityEntry* sab = staticdb_get_ability(db, attacker->current_ability_id);
                    if (attacker->current_ability_id != ABILITY_MUMMY &&
                        !(sab && (sab->effect_flags & ABILITY_FLAG_CANTSUPPRESS))) {
                        /* setAbility('mummy', target)：End old → 換特性 → Start mummy */
                        const uint16_t old_mab = attacker->current_ability_id;
                        mon_ability_end_volatiles(attacker, old_mab);
                        if (old_mab == ABILITY_NEUTRALIZINGGAS) {
                            ng_on_end(s, db, attacker,
                                      (const int32_t (*)[2])speed_cache, q);
                        }
                        mon_clear_ability_state_bits(attacker);
                        attacker->current_ability_id = ABILITY_MUMMY;
                    }
                }
                break;
            case ABILITY_WANDERINGSPIRIT:
                if (contact &&
                    (attacker->volatile_flags & MON_PERM_FAINTED) == 0u &&
                    (target->volatile_flags & MON_PERM_FAINTED) == 0u &&
                    attacker->current_item_id != ITEM_ABILITYSHIELD &&
                    target->current_item_id != ITEM_ABILITYSHIELD) {
                    /* battle.skillSwap(source=attacker, target)：Showdown 檢查
                     * fainted 布林（resolveFaints 前仍 false → 即使 hp=0 亦可換）、
                     * failskillswap flags、Ability Shield（runEvent SetAbility null）；
                     * singleEvent End 兩者 → 交換 → Start（target 得原 attacker，反之）。 */
                    const uint16_t atk_ab = attacker->current_ability_id;
                    const uint16_t tgt_ab = target->current_ability_id;
                    const AbilityEntry* aab = staticdb_get_ability(db, atk_ab);
                    const AbilityEntry* bab = staticdb_get_ability(db, tgt_ab);
                    if (!(aab && (aab->effect_flags & ABILITY_FLAG_FAILSKILLSWAP)) &&
                        !(bab && (bab->effect_flags & ABILITY_FLAG_FAILSKILLSWAP))) {
                        mon_ability_end_volatiles(attacker, atk_ab);
                        mon_ability_end_volatiles(target, tgt_ab);
                        attacker->current_ability_id = tgt_ab;
                        target->current_ability_id = atk_ab;
                        /* Start order：sourceAbility（現於 target）先，再 targetAbility（現於 attacker） */
                        if (speed_cache != NULL) {
                            ability_start_event(s, db, target, t_side,
                                                speed_cache, q);
                            ability_start_event(s, db, attacker, act->side,
                                                speed_cache, q);
                        }
                    }
                }
                break;
            case ABILITY_GOOEY:
                if (contact && attacker->hp != 0u) {
                    /* boost({spe:-1}, source, target, null, true) */
                    (void)mon_change_boost(s, attacker, act->side, target, t_side, 4, -1);
                }
                break;
            case ABILITY_TOXICDEBRIS:
                if (move_is_physical) {
                    /* side = source.isAlly(target) ? source.side.foe : source.side
                     * 雙打：attacker 與 target 同側（我方濺射）→ 我方對側；否則 attacker 側 */
                    const int aff_side = (act->side == t_side) ? (1 - act->side) : act->side;
                    SideState* asd = &s->sides[aff_side];
                    const uint8_t layers = HAZARD_TOXICSPIKES_LAYERS(asd->hazard_flags);
                    if (layers < 2u) {
                        asd->hazard_flags = (uint8_t)(
                            (asd->hazard_flags & ~HAZARD_TOXICSPIKES_MASK) |
                            HAZARD_TOXICSPIKES_SET((uint16_t)layers + 1u));
                    }
                }
                break;
            case ABILITY_SEEDSOWER:
                /* field.setTerrain('grassyterrain')：無 source 參數 → event.target
                 * （能力持有者）為 source → Terrain Extender 可延長至 8。 */
                if (speed_cache != NULL) {
                    (void)set_terrain_ability(s, TERRAIN_GRASSY, target,
                                              (const int32_t (*)[2])speed_cache);
                }
                break;
            default:
                break;
            }
        }
        /* --- default item（ability 之後收集） --- */
        if (target->current_item_id == ITEM_WEAKNESSPOLICY) {
            if (!fixed_or_cb && type_mod_i[i] > 0) {
                (void)mon_use_item(s, target, ITEM_WEAKNESSPOLICY);
            }
        } else if (target->current_item_id == ITEM_AIRBALLOON) {
            /* onDamagingHit：item=''；clearEffectState；runEvent AfterUseItem */
            target->current_item_id = 0u;
            mon_after_use_item(s, target);
        }
        /* --- source onSourceDamagingHit：Poison Touch（每目標一次；handler.index=i
         * 與該目標同組，排在該目標 ability/item 之後）。Showdown 原始碼
         * checkMoveMakesContact(move, target, source) 的 attacker 參數實為
         * **defender** → Protective Pads 看目標；Punching Glove/Long Reach 已由
         * move.flags.contact 模擬；無 source.hp 檢查（攻擊者被反傷打死仍擲骰）。
         * 複驗員 batch2 B3。 --- */
        const int pt_contact =
            ((mv->effect_flags & MOVE_FLAG_CONTACT) != 0u) &&
            !(attacker->current_item_id == ITEM_PUNCHINGGLOVE &&
              (mv->effect_flags & MOVE_FLAG_PUNCH) != 0u) &&
            !(target->current_item_id == ITEM_PROTECTIVEPADS) &&
            !mon_ability_active(s, attacker, ABILITY_LONGREACH);
        if (pt_contact &&
            mon_ability_active(s, attacker, ABILITY_POISONTOUCH) &&
            !mon_ability_active(s, target, ABILITY_SHIELDDUST) &&
            target->current_item_id != ITEM_COVERTCLOAK) {
            if (gen5_random(&s->rng.gen5, 10u) < 3u) {
                (void)try_set_status(s, t_side, target, 3u, act->side); /* psn */
            }
        }
    }
}

static void exec_move_damage(BattleState* s, const TurnAction* act, const StaticDB* db,
                             int32_t speed_cache[][2], int will_act_after,
                             TurnQueue* q) {
    MonState* attacker = &s->mons[act->side][act->team_idx];
    const MoveEntry* mv = staticdb_get_move(db, act->move_id);
    if (!mv) return;

    /* --- getMoveTargets（先於 DeductPP；redirection 於此）---
     * targets 陣列序 = Showdown（allAdjacent：adjacentAllies → adjacentFoes；
     * adjacentFoes = 敵方 slot 0 → 1）。
     * spread 招式之執行期 getTarget 骰已移至 turn_step TA_MOVE
     * （runMove getTarget 於 BeforeMove 之前——複驗員 B7）。 */

    /* --- getMoveTargets（先於 DeductPP；redirection 於此）---
     * targets 陣列序 = Showdown（allAdjacent：adjacentAllies → adjacentFoes；
     * adjacentFoes = 敵方 slot 0 → 1）。 */
    MoveTgt tgts[4];
    int n_tgts = 0;
    const int is_status_move = (mv->category == CATEGORY_STATUS);
    int foe_side_move = 0;   /* TARGET_FOE_SIDE（hazard；M3d-2 批六三） */
    const int tgt = mv->target;
    if (tgt == TARGET_SELF || tgt == TARGET_ALLY_SIDE || tgt == TARGET_ALL ||
        tgt == TARGET_ALLY_TEAM) {
        tgts[0].mon = attacker;
        tgts[0].side = (int8_t)act->side;
        tgts[0].team = (int8_t)act->team_idx;
        tgts[0].slot = (int8_t)act->slot;
        n_tgts = 1;
    } else if (tgt == TARGET_ALL_ADJACENT_FOES) {
        /* adjacentFoes：敵方場上左→右（spreadingHit；不重導向）；
         * allies()/foes() 過濾已瀕死者（複驗員 B9）；C4 filtering commanding */
        for (int slot = 0; slot < 2; slot++) {
            const int8_t ti = s->active_slots[1 - act->side][slot];
            if (ti < 0) continue;
            if (s->mons[1 - act->side][ti].hp == 0u) continue;
            if (commander_has_commanding(&s->mons[1 - act->side][ti])) continue;
            tgts[n_tgts].mon = &s->mons[1 - act->side][ti];
            tgts[n_tgts].side = (int8_t)(1 - act->side);
            tgts[n_tgts].team = ti;
            tgts[n_tgts].slot = (int8_t)slot;
            n_tgts++;
        }
    } else if (tgt == TARGET_ALL_ADJACENT) {
        /* adjacentAllies（不含自身）→ adjacentFoes（地震：雙打 3 目標）；
         * 已瀕死者過濾（複驗員 B9） */
        const int8_t ai = s->active_slots[act->side][1 - act->slot];
        if (ai >= 0 && s->mons[act->side][ai].hp != 0u &&
            !commander_has_commanding(&s->mons[act->side][ai])) {
            tgts[n_tgts].mon = &s->mons[act->side][ai];
            tgts[n_tgts].side = (int8_t)act->side;
            tgts[n_tgts].team = ai;
            tgts[n_tgts].slot = (int8_t)(1 - act->slot);
            n_tgts++;
        }
        for (int slot = 0; slot < 2; slot++) {
            const int8_t ti = s->active_slots[1 - act->side][slot];
            if (ti < 0) continue;
            if (s->mons[1 - act->side][ti].hp == 0u) continue;
            if (commander_has_commanding(&s->mons[1 - act->side][ti])) continue;
            tgts[n_tgts].mon = &s->mons[1 - act->side][ti];
            tgts[n_tgts].side = (int8_t)(1 - act->side);
            tgts[n_tgts].team = ti;
            tgts[n_tgts].slot = (int8_t)slot;
            n_tgts++;
        }
    } else if (tgt == TARGET_FOE_SIDE) {
        /* M3d-2 批六三：foeSide（hazard 招）——getMoveTargets targets =
         * foes(true)（含瀕死；pokemon.js:484-486），效果於 spreadMoveHit
         * targets[0].side 施加（battle-actions.js:984 runMoveEffects
         * addSideCondition——本體 :1097-1098，單次）。nominal 目標＝敵方
         * slot 0（僅供 eff 計帳；重導向/單體攔截皆不適用——
         * tryPrimaryHitEvent 全段跳過，battle-actions.js:961-964）。
         * 複驗 N1：hazard 為 **side 級效果**——slot0 空位（現行雙打
         * 不可達：全滅即 game over；phazing/半場擴展日防）時 nominal
         * 以行動者代位（n_tgts=0 會令 phase C 分派跳過）；hazard
         * 分派讀 s->sides[1-act->side] 不讀 nominal、stage 1/2/4 已由
         * foe_side_move 護欄跳過、phase A 無骰——代位安全。 */
        const int8_t ti = s->active_slots[1 - act->side][0];
        foe_side_move = 1;
        if (ti >= 0) {
            tgts[0].mon = &s->mons[1 - act->side][ti];
            tgts[0].side = (int8_t)(1 - act->side);
            tgts[0].team = ti;
            tgts[0].slot = 0;
        } else {
            tgts[0].mon = attacker;
            tgts[0].side = (int8_t)act->side;
            tgts[0].team = (int8_t)act->team_idx;
            tgts[0].slot = (int8_t)act->slot;
        }
        n_tgts = 1;
    } else {
        /* 單一目標（normal / any / adjacentFoe / randomNormal / scripted） */
        int t_side = act->side, t_slot = act->slot, t_team = act->team_idx;
        if (act->target_side != 0xFFu) {
            t_side = act->target_side;
            t_slot = act->target_slot;
            t_team = s->active_slots[t_side][t_slot];
            if (t_team < 0) return;                       /* notarget */
        }
        /* RedirectTarget（priorityEvent，fastExit）：雙打且非 tracksTarget 之
         * 單一目標招式——攻方敵側之 followme/ragepowder volatile handler
         * （onFoeRedirectTargetPriority 1），比較 = priority desc → speed desc →
         * effectOrder（volatile 建立序；同回合建立時以 slot 次序近似）。
         * followme：validTarget（M3c-2 案例皆為可指向敵方之 normal 目標）；
         * ragepowder：另需攻方 runStatusImmunity('powder')（草系 → 不吸）。
         * 重導向對傷害/變化技皆生效；self/ally 目標不適用。 */
        if (t_side != act->side) {
            int redirected = 0;
            /* compareRedirectOrder：priority(1) desc → speed desc → effectOrder；
             * 以 speed_cache 排序敵方兩槽（同速平局之 effectOrder 近似 = slot 序，
             * 案例範圍單一重導向者不受影響） */
            const int32_t sp0 = speed_cache[1 - act->side][0];
            const int32_t sp1 = speed_cache[1 - act->side][1];
            const int order0 = 0, order1 = 1;
            const int first_slot = (sp1 > sp0) ? order1 : order0;
            for (int pass = 0; pass < 2; pass++) {
                const int slot = (pass == 0) ? first_slot : (1 - first_slot);
                const int8_t ti = s->active_slots[1 - act->side][slot];
                if (ti < 0) continue;
                MonState* r = &s->mons[1 - act->side][ti];
                uint64_t rbit = 0u;
                if ((r->volatile_flags & VOL_FOLLOW_ME) != 0u) rbit = VOL_FOLLOW_ME;
                else if ((r->volatile_flags & VOL_RAGE_POWDER) != 0u) rbit = VOL_RAGE_POWDER;
                if (rbit == 0u) continue;
                if (rbit == VOL_RAGE_POWDER &&
                    mon_has_type(attacker, TYPE_GRASS)) continue;   /* powder 免疫 */
                /* validTarget：normal/any 目標可指向敵方任一存活個體（案例範圍） */
                t_side = 1 - act->side;
                t_slot = slot;
                t_team = ti;
                redirected = 1;
                break;
            }
            /* 特性 onAnyRedirectTarget（priority 0，全場掃描；speed desc）：
             * Lightning Rod（Electric）/ Storm Drain（Water）——
             * priority 低於 followme/ragepowder（1） */
            if (!redirected) {
                int order[4];
                int nord = 0;
                for (int side = 0; side < SIDE_COUNT; side++) {
                    for (int slot = 0; slot < 2; slot++) {
                        if (s->active_slots[side][slot] < 0) continue;
                        order[nord++] = side * 2 + slot;
                    }
                }
                /* speed desc 插入排序（nord ≤ 4） */
                for (int a = 1; a < nord; a++) {
                    int tmp = order[a];
                    int b = a - 1;
                    while (b >= 0 && speed_cache[order[b] / 2][order[b] % 2] <
                                     speed_cache[tmp / 2][tmp % 2]) {
                        order[b + 1] = order[b];
                        b--;
                    }
                    order[b + 1] = tmp;
                }
                for (int oi = 0; oi < nord; oi++) {
                    const int rside = order[oi] / 2, rslot = order[oi] % 2;
                    const int8_t rti = s->active_slots[rside][rslot];
                    const uint16_t rab = mon_effective_ability(
                        s, &s->mons[rside][rti]);
                    const uint8_t eff_type = effective_move_type(s, attacker, mv);
                    int is_rod = 0;
                    if (rab == ABILITY_LIGHTNINGROD && eff_type == TYPE_ELECTRIC) is_rod = 1;
                    if (rab == ABILITY_STORMDRAIN && eff_type == TYPE_WATER) is_rod = 1;
                    if (!is_rod) continue;
                    /* validTarget(redirector, source, redirectTarget)：
                     * normal/any 目標可指向任一存活個體（案例範圍） */
                    t_side = (int8_t)rside;
                    t_slot = (int8_t)rslot;
                    t_team = rti;
                    break;
                }
            }
        }
        tgts[0].mon = &s->mons[t_side][t_team];
        tgts[0].side = (int8_t)t_side;
        tgts[0].team = (int8_t)t_team;
        tgts[0].slot = (int8_t)t_slot;
        n_tgts = 1;
        /* fainted 目標之 retarget（getRandomTarget sample）屬 M3d */
    }

    /* --- DeductPP（useMoveInner；先於 hitStep）---
     * nopp：deductPP false → cant nopp → runMove 早退（無 hitStep、無尾段 Update?）；
     * runMove：nopp 路徑 `return`（moveThisTurnResult=false）→ 尾段照常。
     * Pressure：pressureTargets 語意見下方重構塊（M3d-2 批六三全量
     * 落地——foeSide 例外＋mustpressure 覆寫；mt_weather/grassy 之 ALL
     * 類 targets=foes(true) 黃金不變）。 */
    if (attacker->pp[act->move_slot] == 0u) return;   /* nopp */
    attacker->pp[act->move_slot]--;
    attacker->vol.last_move_id = act->move_id;        /* moveUsed */
    /* moveUsed 之 lastMoveTargetLoc（pokemon.js:569-578）＝action.targetLoc
     * （玩家選擇之 loc，非重導向後目標——battle-actions.js:311 傳 runMove 之
     * targetLoc 參數）。0xFF = self/allySide/all 類無 loc（instructed action
     * 由招式目標語意自解，同 Showdown loc=0 → resolveAction 之 getRandomTarget
     * 走 self/目標類分支——無骰）。M3d-2 批六二。 */
    attacker->vol.last_move_target = (act->target_side == 0xFFu)
        ? 0xFFu
        : (uint8_t)(act->target_side | (uint8_t)(act->target_slot << 1));
    /* --- Pressure（M3d-2 批六三重構：getMoveTargets pressureTargets 1:1）---
     * pokemon.js:526-533：pressureTargets 預設＝targets；
     *   target=='foeSide' 且無 mustpressure → **空**（stickyweb）；
     *   flags.mustpressure → **全活躍敵方**（foes()——覆蓋 foeSide 例外
     *   與一切目標類；spikes/stealthrock/toxicspikes/terablast）。
     * 消費端 battle-actions.js:458-470：對每個 pressureTarget 跑
     * DeductPP 事件 → Pressure handler（abilities.js：isAlly 豁免）
     * 各 +1 → deductPP(extraPP)（基礎 1 之外再扣）。
     * ALL 分支保留原語意（targets = foes(true) 含瀕死——DeductPP 事件
     * 對瀕死活躍個體之發火屬未釘清邊緣，現有案例皆活體）。 */
    {
        int n_pressure = 0;
        if ((mv->effect_flags & MOVE_FLAG_MUSTPRESSURE) != 0u) {
            /* mustpressure：全活躍敵方（foes()＝活體過濾，side.js） */
            for (int slot = 0; slot < 2; slot++) {
                const int8_t ti = s->active_slots[1 - act->side][slot];
                if (ti < 0) continue;
                if (s->mons[1 - act->side][ti].hp == 0u) continue;
                if (mon_effective_ability(s, &s->mons[1 - act->side][ti]) ==
                    ABILITY_PRESSURE) {
                    n_pressure++;
                }
            }
        } else if (mv->target != TARGET_FOE_SIDE) {
            if (mv->target == TARGET_ALL) {
                for (int slot = 0; slot < 2; slot++) {
                    const int8_t ti = s->active_slots[1 - act->side][slot];
                    if (ti < 0) continue;
                    if (mon_effective_ability(s, &s->mons[1 - act->side][ti]) ==
                        ABILITY_PRESSURE) {
                        n_pressure++;
                    }
                }
            } else {
                for (int i = 0; i < n_tgts; i++) {
                    if (tgts[i].side != act->side &&
                        mon_effective_ability(s, tgts[i].mon) == ABILITY_PRESSURE) {
                        n_pressure++;
                    }
                }
            }
        }
        /* foeSide 無 mustpressure（stickyweb）→ n_pressure = 0 */
        for (int k = 0; k < n_pressure; k++) {
            if (attacker->pp[act->move_slot] > 0u) {
                attacker->pp[act->move_slot]--;
            }
        }
    }

    /* --- Armor Tail / Queenly Majesty / Dazzling 系 TryMove（abilities.js:
     * onFoeTryMove）：對手場上有有效特性時 priority > 0.1 招式若目標在其側
     * （含護者本人或隊友）或 target==all（除 perishsong/flowershield/
     * rototiller）→ cant、整招取消（PP 已扣）。 */
    {
        const int tgt_all_exc = (mv->move_id == MOVE_PERISHSONG ||
                                 mv->move_id == MOVE_FLOWERSHIELD ||
                                 mv->move_id == MOVE_ROTOTILLER);
        int armor_tgt_applies = 1;
        if (mv->target == TARGET_FOE_SIDE || mv->target == TARGET_SELF ||
            mv->target == TARGET_ALLY_SIDE || mv->target == TARGET_ALLY_TEAM ||
            (mv->target == TARGET_ALL && !tgt_all_exc)) {
            armor_tgt_applies = 0;
        }
        if (armor_tgt_applies &&
            resolve_priority_x10(s, attacker, mv) > 1) {
            int blocked_by_armor = 0;
            for (int slot = 0; slot < 2 && !blocked_by_armor; slot++) {
                const int8_t hti = s->active_slots[1 - act->side][slot];
                if (hti < 0) continue;
                const MonState* holder = &s->mons[1 - act->side][hti];
                if (holder->hp == 0u) continue;
                if (mon_effective_ability(s, holder) != ABILITY_ARMORTAIL &&
                    mon_effective_ability(s, holder) != ABILITY_QUEENLYMAJESTY &&
                    mon_effective_ability(s, holder) != ABILITY_DAZZLING) continue;
                if (mon_ability_ignored(s, holder)) continue;
                if (mon_ability_blocked_by_mold(s, db, attacker, holder)) continue;
                if (mv->target == TARGET_ALL) {
                    blocked_by_armor = 1;
                    break;
                }
                for (int i = 0; i < n_tgts; i++) {
                    if (tgts[i].side == (int8_t)(1 - act->side)) {
                        blocked_by_armor = 1;
                        break;
                    }
                }
            }
            if (blocked_by_armor) return;
        }
    }

    /* --- singleEvent('Try')（battle-actions.js:551 && 鏈首）---
     * move.onTry 分派於 deductPP 之後、hitSteps（命中/傷害/secondary）之前：
     * base fakeout（dist data/moves.js fakeout.onTry）：
     *   source.activeMoveActions > 1 → hint + return false → -fail →
     *   useMoveInner false（無 hitStep、零骰）。同回合二次行動僅 Instruct 之
     *   instructed action 可達（M3d-2 批六二；Pursuit/Dancer 路徑 M4 前不建）。
     * champions 無 onTry 覆寫（僅 onDisableMove＝request 層 -3，見 turn_step）。 */
    if (act->move_id == MOVE_FAKEOUT &&
        attacker->vol.active_move_actions > 1u) {
        return;   /* move fail（PP 已扣——Oracle 順序：deductPP 先於 onTry） */
    }

    /* --- PrepareHit（protect 家族 / Endure 之 onPrepareHit → willAct + StallMove）---
     * 1) !!queue.willAct()：佇列已無 move/switch/instaswitch/shift → 招式失敗
     *    （短路、不擲 StallMove 骰、不清 streak）；複驗員 B5。
     * 2) stall volatile 存在時：success = randomChance(1, counter)，counter = 3^n
     *    （n = protect_streak bits0..2，上限 6 = counter 729）；失敗 → 刪除 stall
     *    （streak 歸零）→ 招式失敗（-fail，無 hitStep）。首用（無 stall）不擲骰。 */
    if (mv->effect_id == MOVE_EFFECT_PROTECT || mv->effect_id == MOVE_EFFECT_ENDURE) {
        if (!will_act_after) {
            return;   /* willAct() null → 招式失敗（無骰、streak 不動） */
        }
        const int n = attacker->vol.protect_streak & 0x07u;
        if (n > 0) {
            static const uint32_t POW3[7] = {1, 3, 9, 27, 81, 243, 729};
            if (pr_random(s, POW3[n]) != 0u) {
                attacker->vol.protect_streak = 0u;   /* onStallMove fail → delete stall */
                return;   /* PrepareHit false → runMove false（尾段照常） */
            }
        }
    }
    /* Wide Guard / Quick Guard（vendor data/moves.ts: wideguard/quickguard）：
     * onTry = !!queue.willAct()（同 Protect 的 willAct 檢查，但沒有
     * onPrepareHit/StallMove 的機率檢定——連續使用仍成功；成功後 onHitSide
     * 才 addVolatile('stall')）。extra side variant: 6=wideguard 7=quickguard */
    if (mv->effect_id == MOVE_EFFECT_SIDE &&
        ((mv->secondary_arg & 0x07u) == 6u ||
         (mv->secondary_arg & 0x07u) == 7u) &&
        !will_act_after) {
        return;
    }
    /* --- Ally Switch onPrepareHit（vendor data/moves.ts allyswitch）---
     * onPrepareHit: addVolatile('allyswitch')；首次 onStart counter=3；
     * 連續使用（volatile 尚在）onRestart：randomChance(1, counter)，失敗刪除
     * volatile 並使招式失敗（無 hit steps）；成功且 counter<729 → counter*=3、
     * duration 重設 2。counter 以 thrash_charge_info bits5..7 存指數 e（1..6）。 */
    if (mv->move_id == MOVE_ALLYSWITCH) {
        static const uint32_t ALLY_POW3[7] = {1u, 3u, 9u, 27u, 81u, 243u, 729u};
        /* SideState.reserved[0] bits0..1（replay resync 用；live/RL 恆 0）：
         * 0=正常 RNG、1=強制 PrepareHit 失敗（刪 volatile）、2=強制 PrepareHit
         * 成功、3=強制 PrepareHit 成功但 onHit 失敗（NOT_FAIL、保留 volatile）。
         * mode1/2 於此消費清除；mode3 留待 phase C onHit 消費。 */
        uint8_t* sres = &s->sides[act->side].reserved[0];
        const int oc = (int)(*sres & 0x03u);
        if (oc == 1 || oc == 2) {
            *sres = (uint8_t)(*sres & ~0x03u);
        }
        int e = (int)((attacker->vol.thrash_charge_info >> 5) & 0x07u);
        if (oc == 1) {   /* replay 強制失敗：onRestart randomChance fail → 刪 volatile */
            attacker->volatile_flags &= ~(VOL_ALLY_SWITCH |
                                          VOL_ALLY_SWITCH_FRESH);
            attacker->vol.thrash_charge_info &= (uint8_t)0x1Fu;
            return;
        }
        if ((attacker->volatile_flags & VOL_ALLY_SWITCH) != 0u) {
            if (e < 1 || e > 6) e = 1;   /* 正常路徑不可達；fallback counter=3（N7） */
            if (oc != 2 && oc != 3) {
                if (pr_random(s, ALLY_POW3[e]) != 0u) {   /* randomChance(1, counter) 失敗 */
                    attacker->volatile_flags &= ~(VOL_ALLY_SWITCH |
                                                  VOL_ALLY_SWITCH_FRESH);
                    attacker->vol.thrash_charge_info &= (uint8_t)0x1Fu;
                    return;
                }
            }
            if (e < 6) e++;                          /* counter < 729 → *=3 */
        } else {
            e = 1;                                   /* onStart: counter=3 */
            attacker->volatile_flags |= VOL_ALLY_SWITCH;
        }
        attacker->volatile_flags |= VOL_ALLY_SWITCH_FRESH;  /* duration=2 */
        attacker->vol.thrash_charge_info = (uint8_t)(
            (attacker->vol.thrash_charge_info & 0x1Fu) | (uint8_t)(e << 5));
    }

    /* --- hitStepTryHitEvent → hitStepTypeImmunity → hitStepTryImmunity →
     * hitStepAccuracy：四階段逐目標（複驗員 B2：引擎各 step 皆「先跑完全部
     * 目標再過濾」，非逐目標交錯——Flash Fire 之 move.accuracy=true 共享
     * mutation 於 TryHit 階段對全目標生效，accuracy 階段才能跳過命中骰）。 */
    int alive[4];
    int bypass_prot[4];
    for (int i = 0; i < n_tgts; i++) {
        alive[i] = 1;
        bypass_prot[i] = 0;   /* 複驗 B2：HitProtect bypass 時傷害 ×0.25 */
    }
    /* C4 hitStepInvulnerabilityEvent：commanding 目標不能被招式命中
     * （champions getMoveTargets filter；helpinghand 亦不可指定）. */
    for (int i = 0; i < n_tgts; i++) {
        if (commander_has_commanding(tgts[i].mon)) {
            alive[i] = 0;
        }
    }
    int acc_true_all = 0;   /* Flash Fire 之 move.accuracy = true（共享 mutation；
                             * 後續目標之命中骰跳過——複驗員 B12） */

    /* --- 階段 1：hitStepTryHitEvent（守住家族 + 特性 onTryHit）---
     * M3d-2 批六三：foeSide（hazard）不走 tryPrimaryHitEvent
     * （battle-actions.js:961-964）→ 守住/GoodAsGold 等單體攔截全跳過。 */
    for (int i = 0; !foe_side_move && i < n_tgts; i++) {   /* 突變自查 c 還原 */
        if (!alive[i]) continue;
        MonState* target = tgts[i].mon;
        /* Wide Guard / Quick Guard（side_turn_flags；vendor data/moves.ts:
         * wideguard/quickguard condition onTryHitPriority 4，高於守住家族
         * priority 3 → 先於 Protect 檢查）：
         *   Wide Guard：只擋 target allAdjacent / allAdjacentFoes 的散開招；
         *   Quick Guard：擋 effective priority > 0.1（含 Prankster/Gale
         *   Wings 加成；不含 fractional priority/Quick Claw）。
         * 兩者都用 checkMoveBypassesProtect 的預設 blockStatus=true：
         * 需 move.flags.protect；無此 flag 的招式（如 Feint 之外未建模者）
         * 不擋。擋下時 TryHit 回 NOT_FAIL：不進 accuracy/傷害次要效果。 */
        {
            const uint8_t gflags = s->sides[tgts[i].side].side_turn_flags;
            if (gflags != 0u && protect_blocks_move(mv, 0u)) {
                const int wide_blocks =
                    (gflags & SIDE_TURN_WIDEGUARD) != 0u &&
                    (mv->target == TARGET_ALL_ADJACENT ||
                     mv->target == TARGET_ALL_ADJACENT_FOES);
                const int quick_blocks =
                    (gflags & SIDE_TURN_QUICKGUARD) != 0u &&
                    resolve_priority_x10(s, attacker, mv) > 1;
                if (wide_blocks || quick_blocks) {
                    if (hit_protect_bypass_ability(s, attacker, mv)) {
                        /* 複驗 B2：保護本會生效但 HitProtect 放行 →
                         * 後續傷害 ×0.25（per-target），保護 flag 保留。 */
                        bypass_prot[i] = 1;
                    } else {
                        alive[i] = 0;
                        continue;
                    }
                }
            }
        }
        /* Psychic Terrain (vendor data/moves.js psychicterrain condition,
         * onTryHitPriority 4): priority > 0.1 blocks on targets on the foe
         * side that are grounded and not semi-invulnerable (self/ally and
         * foeSide moves excluded; placed after priority-4 guards and before
         * priority-3 Protect family). PP already deducted; no PRNG. */
        if (s->field.terrain == TERRAIN_PSYCHIC &&
            resolve_priority_x10(s, attacker, mv) > 1 &&
            mv->target != TARGET_SELF &&
            tgts[i].side != (int8_t)act->side &&
            (target->volatile_flags & VOL_SEMI_INVULNERABLE) == 0u &&
            mon_grounded(s, target)) {
            alive[i] = 0;
            continue;
        }

        /* TryHit 事件（守住家族攔截；onTryHitPriority 3）——
         * 不分敵我（Showdown onTryHit 不檢查來源陣營——N3）；self 目標之
         * own volatile 於本回合尚未設立（攔截先於 effect dispatch）→ 不自擋。 */
        const uint64_t prot_bits = target->volatile_flags & VOL_PROTECT_FAMILY;
        if (prot_bits != 0u) {
            uint8_t variant = 0xFFu;
            if (prot_bits & VOL_PROTECT) variant = 0u;
            else if (prot_bits & VOL_SPIKY_SHIELD) variant = 1u;
            else if (prot_bits & VOL_BANEFUL_BUNKER) variant = 2u;
            else if (prot_bits & VOL_BURNING_BULWARK) variant = 3u;
            else if (prot_bits & VOL_SILK_TRAP) variant = 4u;
            else if (prot_bits & VOL_KINGSSHIELD) variant = 5u;
            if (protect_blocks_move(mv, variant)) {
                if (hit_protect_bypass_ability(s, attacker, mv)) {
                    bypass_prot[i] = 1;   /* 複驗 B2：×0.25、保護保留 */
                } else if ((mv->effect_flags & MOVE_FLAG_CONTACT) != 0u &&
                    attacker->current_item_id != ITEM_PROTECTIVEPADS) {
                    switch (variant) {
                    case 1u: {  /* Spiky Shield：damage(attacker.baseMaxhp / 8) */
                        int d = (int)(attacker->max_hp / 8u);
                        if (d < 1) d = 1;
                        if (d > (int)attacker->hp) d = (int)attacker->hp;
                        attacker->hp = (uint16_t)(attacker->hp - (uint16_t)d);
                        if (attacker->hp == 0u) {
            faint_mon(s, act->side, act->team_idx, db,
                      (const int32_t (*)[2])speed_cache, q);
        }
                        break;
                    }
                    case 2u: try_set_status(s, act->side, attacker, 3u, tgts[i].side); break;
                    case 3u: try_set_status(s, act->side, attacker, 1u, tgts[i].side); break;
                    case 4u: apply_boost(s, attacker, 5, -1); break;  /* Silk Trap: spe -1 */
                    case 5u: apply_boost(s, attacker, 0, -1); break;  /* King's Shield: atk -1 */
                    default: break;
                    }
                }
                if (!hit_protect_bypass_ability(s, attacker, mv)) {
                    alive[i] = 0;
                    continue;
                }
            }
        }
        /* TryHit 事件：特性 onTryHit（absorb/immune 型；M3c-3）——
         * 條件成立 → 副作用（heal/boost/volatile，無 PRNG）+ 回 null →
         * 目標被過濾（-immune）。target !== source；失敗之 heal/boost 僅
         * 產生 -immune 訊息、仍擋下。
         *（註：Bulletproof/Sturdy 之 Showdown handler 不檢查 target !== source；
         *  本處統一納入 guard——自我目標之 bullet/OHKO 招不存在。） */
        if (target != attacker && target->hp != 0u) {
            /* 特性有效值：Gastro Acid 或 Mold Breaker 系（可破特性）→ 0（不匹配任何 case） */
            const uint16_t ab =
                (!mon_ability_ignored(s, target) &&
                 !mon_ability_blocked_by_mold(s, db, attacker, target))
                    ? mon_effective_ability(s, target) : (uint16_t)0u;
            const uint8_t mt = effective_move_type(s, attacker, mv);
            int blocked = 0;
            if ((ab == ABILITY_WATERABSORB && mt == TYPE_WATER) ||
                (ab == ABILITY_VOLTABSORB && mt == TYPE_ELECTRIC) ||
                (ab == ABILITY_DRYSKIN && mt == TYPE_WATER) ||
                (ab == ABILITY_EARTHEATER && mt == TYPE_GROUND)) {
                /* this.heal(baseMaxhp / 4)：trunc+clamp≥1；滿血 → healed 0 →
                 * -immune 訊息（仍回 null 擋下） */
                if (target->hp < target->max_hp) {
                    uint32_t amt = target->max_hp / 4u;
                    uint32_t healed = target->max_hp - target->hp;
                    if (amt < 1u) amt = 1u;
                    if (healed > amt) healed = amt;
                    target->hp = (uint16_t)(target->hp + (uint16_t)healed);
                }
                blocked = 1;
            } else if (ab == ABILITY_FLASHFIRE && mt == TYPE_FIRE) {
                /* move.accuracy = true（共享 mutation——複驗員 B12）+
                 * addVolatile flashfire */
                acc_true_all = 1;
                target->volatile_flags |= VOL_FLASH_FIRE;
                blocked = 1;
            } else if ((ab == ABILITY_LIGHTNINGROD && mt == TYPE_ELECTRIC) ||
                       (ab == ABILITY_STORMDRAIN && mt == TYPE_WATER)) {
                apply_boost(s, target, 2, 1);   /* boost({spa:1})（失敗 → 訊息，仍擋） */
                blocked = 1;
            } else if (ab == ABILITY_MOTORDRIVE && mt == TYPE_ELECTRIC) {
                apply_boost(s, target, 4, 1);   /* boost({spe:1}) */
                blocked = 1;
            } else if (ab == ABILITY_SAPSIPPER && mt == TYPE_GRASS) {
                apply_boost(s, target, 0, 1);   /* boost({atk:1}) */
                blocked = 1;
            } else if (ab == ABILITY_WELLBAKEDBODY && mt == TYPE_FIRE) {
                apply_boost(s, target, 1, 2);   /* boost({def:2}) */
                blocked = 1;
            } else if (ab == ABILITY_WINDRIDER &&
                       (mv->effect_flags & MOVE_FLAG_WIND) != 0u) {
                apply_boost(s, target, 0, 1);   /* boost({atk:1}, target, target) */
                blocked = 1;
            } else if (ab == ABILITY_BULLETPROOF &&
                       (mv->effect_flags & MOVE_FLAG_BULLET) != 0u) {
                blocked = 1;
            } else if (ab == ABILITY_SOUNDPROOF &&
                       (mv->effect_flags & MOVE_FLAG_SOUND) != 0u) {
                blocked = 1;
            } else if (ab == ABILITY_OVERCOAT &&
                       (mv->effect_flags & MOVE_FLAG_POWDER) != 0u &&
                       !mon_has_type(target, TYPE_GRASS)) {
                /* getImmunity('powder', target)：草系已被天然粉末免疫攔（M3b 路徑） */
                blocked = 1;
            } else if (ab == ABILITY_STURDY && mv->effect_id == 2u) {
                /* OHKO 招式 → 擋下（先於命中骰；accuracy 30 不擲） */
                blocked = 1;
            } else if (ab == ABILITY_GOODASGOLD && is_status_move) {
                /* 變化技（target !== source）→ 擋下 */
                blocked = 1;
            } else if (ab == ABILITY_TELEPATHY &&
                       tgts[i].side == act->side && !is_status_move) {
                /* 隊友之非變化技 → 擋下 */
                blocked = 1;
            } else if (ab == ABILITY_WONDERGUARD && !is_status_move) {
                /* onTryHit：runEffectiveness(move) <= 0 → 擋（typeMod 累計：
                 * 2x +1、0.5x -1、免疫 -2；Roost 移除 Flying、純 Flying→Normal；
                 * struggle 豁免未建模——案例不用） */
                int type_mod = 0;
                int wg_counted = 0;
                for (int t = 0; t < 2; t++) {
                    uint8_t dt = target->current_types[t];
                    if (dt == TYPE_NONE) continue;
                    if (dt == TYPE_FLYING &&
                        (target->volatile_flags & VOL_ROOST) != 0u) continue;
                    wg_counted++;
                    const uint8_t q2 = staticdb_type_multiplier_q2(db, dt, mt);
                    if (q2 == 0u) type_mod -= 2;
                    else if (q2 < 4u) type_mod -= 1;
                    else if (q2 > 4u) type_mod += 1;
                }
                if (wg_counted == 0 &&
                    (target->volatile_flags & VOL_ROOST) != 0u &&
                    mon_has_type(target, TYPE_FLYING)) {
                    const uint8_t q2 = staticdb_type_multiplier_q2(db, TYPE_NORMAL, mt);
                    if (q2 == 0u) type_mod -= 2;
                    else if (q2 < 4u) type_mod -= 1;
                    else if (q2 > 4u) type_mod += 1;
                }
                if (type_mod <= 0) blocked = 1;
            }
            if (blocked) {
                alive[i] = 0;
                continue;
            }
        }
    }

    /* --- 階段 2：hitStepTypeImmunity（foeSide 同跳過——tryPrimaryHitEvent）--- */
    for (int i = 0; !foe_side_move && i < n_tgts; i++) {
        if (!alive[i]) continue;
        MonState* target = tgts[i].mon;
        /* Levitate（isGrounded → null → -immune [from] ability）：
         * Ground 招式 + 非飛行系（飛行系已由 typechart 攔）；
         * Gravity/Smack Down 等接地條件屬 M3d */
        if (effective_move_type(s, attacker, mv) == TYPE_GROUND &&
            (mon_effective_ability(s, target) == ABILITY_LEVITATE ||
             mon_effective_ability(s, target) == ABILITY_EELEVATE) &&
            !mon_ability_ignored(s, target) &&
            !mon_ability_blocked_by_mold(s, db, attacker, target) &&
            !mon_has_type(target, TYPE_FLYING)) {
            alive[i] = 0;
            continue;
        }
        DamageInput din0;
        build_damage_input(s, attacker, act->side, target, tgts[i].side, mv, 0, db, &din0);
        /* status 招式預設 ignoreImmunity=true；例外旗標照走型別免疫 */
        const int immune = (!is_status_move ||
                            (mv->effect_flags & MOVE_FLAG_STATUS_TYPE_IMMUNE) != 0u) &&
                           damage_is_immune(&din0);
        if (immune) {
            alive[i] = 0;   /* -immune：目標被過濾 */
        }
    }

    /* --- 階段 3：hitStepTryImmunity（Endeavor：onTryImmunity）--- */
    if (mv->effect_id == 62u) {
        for (int i = 0; i < n_tgts; i++) {
            if (!alive[i]) continue;
            if (attacker->hp >= tgts[i].mon->hp) {
                alive[i] = 0;
            }
        }
    }

    /* --- 階段 4：hitStepAccuracy（OHKO 特例；每目標一骰；foeSide 跳過）--- */
    for (int i = 0; !foe_side_move && i < n_tgts; i++) {
        if (!alive[i]) continue;
        MonState* target = tgts[i].mon;
        int acc_true = 0;
        if (acc_true_all ||
            mv->target == TARGET_SELF || (mv->target != TARGET_SELF && mv->accuracy == 0u)) {
            acc_true = 1;  /* flashfire mutation / self-target status / accuracy:true */
        }
        if (!acc_true) {
            int accuracy = (int)mv->accuracy;
            if (mv->effect_id == 2u) {   /* OHKO：繞過階級修正（含 ModifyAccuracy） */
                accuracy = 30;
                if (attacker->cfg.level >= target->cfg.level) {
                    accuracy += (int)attacker->cfg.level - (int)target->cfg.level;
                } else {
                    alive[i] = 0;   /* -immune [ohko] */
                    continue;
                }
            } else {
                /* ModifyAccuracy（runEvent，relayVar=accuracy；handler 依
                 * priority desc → 持有者 speed desc 排序，chainModify 累積後
                 * effect_final 一次套用）：Compound Eyes(-1) → Wide Lens /
                 * Bright Powder / Zoom Lens(-2)。 */
                int32_t accmod = 4096;
                /* Gravity 場地（moves.ts:7813）：onModifyAccuracy chain
                 * 6840/4096（priority 高於 ability/item modifier）。 */
                if (s->field.gravity_turns > 0u) {
                    accmod = effect_chain(accmod, 6840, 4096);
                }
                /* priority -1：source ability（Compound Eyes / Hustle 物理招） */
                if (mon_ability_active(s, attacker, ABILITY_COMPOUNDEYES)) {
                    accmod = effect_chain(accmod, 5325, 4096);
                }
                if (mon_ability_active(s, attacker, ABILITY_HUSTLE) &&
                    mv->category == CATEGORY_PHYSICAL) {
                    accmod = effect_chain(accmod, 3277, 4096);
                }
                /* priority -2：source item vs target item；同速依 speedSort 平手
                 * PRNG shuffle（複驗員 batch2 N4）。 */
                {
                    int32_t src_mod = 0;
                    if (attacker->current_item_id == ITEM_WIDELENS) {
                        src_mod = 4505;
                    } else if (attacker->current_item_id == ITEM_ZOOMLENS) {
                        int will_move = 0;
                        if (q != NULL) {
                            for (int qi = 0; qi < q->count; qi++) {
                                if (q->list[qi].kind == TA_MOVE &&
                                    q->list[qi].side == tgts[i].side &&
                                    q->list[qi].team_idx == tgts[i].team) {
                                    will_move = 1;
                                    break;
                                }
                            }
                        }
                        if (!will_move) src_mod = 4915;
                    }
                    const int32_t tgt_mod =
                        (target->current_item_id == ITEM_BRIGHTPOWDER) ? 3686 : 0;
                    if (src_mod != 0 && tgt_mod != 0) {
                        const int32_t src_speed = speed_cache[act->side][act->slot];
                        const int32_t tgt_speed = speed_cache[tgts[i].side][tgts[i].slot];
                        int src_first = (src_speed > tgt_speed) ? 1 :
                                        (src_speed < tgt_speed) ? 0 : 1;
                        if (src_speed == tgt_speed) {
                            /* speedSort 平手：Selection Sort 平手組 Fischer-Yates
                             * （2 筆 → 1 顆 randomFrom(0,2)） */
                            const uint32_t nx = pr_random_from(s, 0u, 2u);
                            src_first = (nx != 0u) ? 1 : 0;
                        }
                        if (src_first) {
                            accmod = effect_chain(accmod, src_mod, 4096);
                            accmod = effect_chain(accmod, tgt_mod, 4096);
                        } else {
                            accmod = effect_chain(accmod, tgt_mod, 4096);
                            accmod = effect_chain(accmod, src_mod, 4096);
                        }
                    } else if (src_mod != 0) {
                        accmod = effect_chain(accmod, src_mod, 4096);
                    } else if (tgt_mod != 0) {
                        accmod = effect_chain(accmod, tgt_mod, 4096);
                    }
                }
                accuracy = (int)effect_final((uint32_t)accuracy, accmod);
                /* ModifyBoost + 命中/閃避階級 */
                int boost = attacker->boosts[5] - target->boosts[6];
                if (boost > 6) boost = 6;
                if (boost < -6) boost = -6;
                if (boost > 0) {
                    accuracy = (int)((uint32_t)accuracy * (3u + (uint32_t)boost) / 3u);
                } else if (boost < 0) {
                    accuracy = (int)((uint32_t)accuracy * 3u / (3u - (uint32_t)boost));
                }
            }
            /* Accuracy 事件：No Guard（任一側）→ accuracy=true（不擲骰） */
            const int no_guard =
                mon_ability_active(s, attacker, ABILITY_NOGUARD) ||
                mon_ability_active(s, target, ABILITY_NOGUARD);
            if (!no_guard &&
                gen5_random(&s->rng.gen5, 100u) >= (uint32_t)accuracy) {
                alive[i] = 0;   /* miss */
                continue;
            }
        }
    }

    /* --- 階段 5：hitStepBreakProtect（battle-actions.js:703-734；M3g N2）---
     * breaksProtect 招式（Feint / Phantom Force / Shadow Force / Hyperspace
     * Fury/Hole）在 accuracy 後、hitStepMoveHitLoop 前：移除該目標的
     * Protect 家族 volatile、目標側的 quickguard/wideguard side condition
     * （craftyshield/matblock 未建模）；有 break 時 gen>=6 移除 target 的
     * stall（protect_streak 歸零）。無 PRNG。 */
    if ((mv->spare[0] & MOVE_SPARE_BREAKSPROTECT) != 0u) {
        for (int i = 0; !foe_side_move && i < n_tgts; i++) {
            if (!alive[i]) continue;
            MonState* target = tgts[i].mon;
            int broke = 0;
            if ((target->volatile_flags & VOL_PROTECT_FAMILY) != 0u) {
                target->volatile_flags &= ~VOL_PROTECT_FAMILY;
                broke = 1;
            }
            const uint8_t gmask = SIDE_TURN_WIDEGUARD | SIDE_TURN_QUICKGUARD;
            if ((s->sides[tgts[i].side].side_turn_flags & gmask) != 0u) {
                s->sides[tgts[i].side].side_turn_flags &= (uint8_t)~gmask;
                broke = 1;
            }
            if (broke) {
                target->vol.protect_streak = 0u;   /* delete target stall */
            }
        }
    }

    /* --- hitStepMoveHitLoop --- */
    /* 多擊骰：MoveEntry.crit_multihit bits4..7
     * 0=1 擊、1..4=固定 2..5、5=固定 ≥6（案例不用）、6=[2,5] sample(20)。
     * 目標全數被過濾（miss/immune/protect）→ steps 迴圈 break 於 step 7 前 →
     * 不擲多擊骰、不進 hit 迴圈。 */
    int target_hits = 1;
    int any_alive = 0;
    for (int i = 0; i < n_tgts; i++) {
        if (alive[i]) { any_alive = 1; break; }
    }
    const int mh_code = (mv->crit_multihit >> 4) & 0x0Fu;
    if (any_alive && mh_code == 6u) {
        if (mon_ability_active(s, attacker, ABILITY_SKILLLINK)) {
            target_hits = 5;   /* Skill Link：連擊招固定 5 擊（不擲骰） */
        } else {
            static const uint8_t MH_TABLE[20] = {2,2,2,2,2,2,2,3,3,3,3,3,3,3,4,4,4,5,5,5};
            target_hits = MH_TABLE[gen5_random(&s->rng.gen5, 20u)];
        }
    } else if (any_alive && mh_code >= 1 && mh_code <= 4) {
        target_hits = (int)mh_code + 1;
    }

    int crit_ratio = (int)(mv->crit_multihit & 0x07u);
    /* ModifyCritRatio 事件：Super Luck(+1)/Scope Lens(+1)/Leek(+2, Farfetch'd/
     * Sirfetch'd)/Focus Energy volatile(+2)（皆無 rng） */
    if (mon_ability_active(s, attacker, ABILITY_SUPERLUCK)) crit_ratio += 1;
    if (attacker->current_item_id == ITEM_SCOPELENS) crit_ratio += 1;
    if (attacker->current_item_id == ITEM_LEEK &&
        (attacker->current_species_id == 83u || attacker->current_species_id == 865u)) {
        crit_ratio += 2;
    }
    if ((attacker->volatile_flags & VOL_FOCUS_ENERGY) != 0u) crit_ratio += 2;
    int crit_ratio_c = crit_ratio > 4 ? 4 : crit_ratio;
    const int fixed_mode = (mv->effect_id == 1u || mv->effect_id == 2u || mv->effect_id >= 100u);
    const int cb_mode = (mv->effect_id >= 60u && mv->effect_id <= 62u);   /* damageCallback 系 */
    const int damaging = fixed_mode || cb_mode || mv->base_power > 0u;
    const int no_roll = fixed_mode || cb_mode;   /* damageCallback/固定傷害不擲骰 */
    const int will_crit = (mv->effect_flags & MOVE_FLAG_WILLCRIT) != 0u;
    const int spread_hit = (n_tgts > 1);
    /* Sheer Force（onModifyMove：有 secondaries 且非 hasSheerForceBoost →
     * 刪 secondaries/self + hasSheerForce；onBasePower 條件 = hasSheerForce ||
     * hasSheerForceBoost；suppressingSecondaries = hasSheerForce && holder sheerforce） */
    const int sf_move = (mv->spare[0] & MOVE_SPARE_HAS_SECONDARY) != 0u;
    const int sf_boostflag = (mv->spare[0] & MOVE_SPARE_SHEER_FORCE_BOOST) != 0u;
    const int sf_holder = mon_ability_active(s, attacker, ABILITY_SHEERFORCE);
    const int sf_suppress = sf_holder && sf_move && !sf_boostflag;
    const int sf_boosted = sf_holder && (sf_move || sf_boostflag);
    /* tryMoveHit（TARGET_ALL/FOE_SIDE/ALLY_SIDE/ALLY_TEAM）不走
     * hitStepMoveHitLoop → champions 2× Update 不觸發（複驗員 B4 之
     * b4_weather_tie_prng 回歸根因）。 */

    int total_damage = 0;
    int hits_executed = 0;
    int any_false = 0;     /* damage.includes(false) → 下一次 hit 前 break */
    int hit_failed = 0;    /* effect 3 失敗（damage[i]=false）→ break */
    int dmg_total_i[4] = {0, 0, 0, 0};
    int last_dmg_i[4] = {0, 0, 0, 0};
    DamageInput din;
    for (int hit = 1; hit <= target_hits; hit++) {
        if (any_false) break;
        /* targets.every(t => !t?.hp) → break（引擎判 hp；resolveFaints 於迴圈後） */
        int all_dead = 1;
        for (int i = 0; i < n_tgts; i++) {
            if (alive[i] && tgts[i].mon->hp != 0u) { all_dead = 0; break; }
        }
        if (all_dead) break;

        /* --- phase A：getSpreadDamage —— 先對全部目標擲 crit/randomizer 並計算傷害
         *     （複驗員 B6：dist spreadMoveHit 為「先全目標傷害、後 secondaries」；
         *     多目標傷害招式之 secondary 骰於所有傷害骰之後）--- */
        int dmg_i[4];
        int berry_i[4];
        int type_mod_i[4];
        int crit_i[4];
        for (int i = 0; i < n_tgts; i++) {
            dmg_i[i] = 0;
            berry_i[i] = 0;
            type_mod_i[i] = 0;
            crit_i[i] = 0;
            if (!alive[i]) continue;
            MonState* target = tgts[i].mon;
            const int t_side = tgts[i].side;

            /* getSpreadDamage → getDamage（每擊每目標重擲）：crit roll 先於 randomizer；
             * 固定傷害/damageCallback 不擲任何骰；status/0 威力招式早退不擲骰。 */
            uint8_t crit = 0;
            uint8_t roll_idx = 0;
            if (damaging && !no_roll && will_crit) {
                crit = 1u;
            } else if (damaging && !no_roll && crit_ratio_c > 0) {
                static const uint16_t CRIT_MULT[5] = {0, 24, 8, 2, 1};
                crit = (gen5_random(&s->rng.gen5, CRIT_MULT[crit_ratio_c]) < 1u) ? 1u : 0u;
            }
            if (damaging && !no_roll) {
                uint8_t natural_roll =
                    (uint8_t)(15u - gen5_random(&s->rng.gen5, 16u));
                int forced = forced_damage_roll_next();
                roll_idx = (forced >= 0) ? (uint8_t)forced : natural_roll;
            }
            int dmg;
            if (cb_mode) {
                /* damageCallback：superfang/ruination = clamp(trunc(target.hp/2),1)；
                 * endeavor = target.hp - attacker.hp（TryImmunity 保證 >0，仍 clamp 1） */
                dmg = (mv->effect_id == 62u)
                    ? ((int)target->hp - (int)attacker->hp)
                    : ((int)target->hp / 2);
                if (dmg < 1) dmg = 1;
            } else {
                build_damage_input(s, attacker, act->side, target, t_side, mv, crit, db, &din);
                din.move.spread_hit = (uint8_t)spread_hit;   /* move.spreadHit：雙打分散 0.75x */
                din.move.sheer_force_boosted = (uint8_t)sf_boosted;
                din.move.bypass_protect = (uint8_t)bypass_prot[i];
                if (damaging && !fixed_mode) {
                    /* 抗性莓果（onSourceModifyDamage 於 getDamage 內發動）：
                     * 條件與 effects.c 同一判定；於 phase B 消耗。 */
                    berry_i[i] = effects_resist_berry_applies(&din);
                    type_mod_i[i] = move_type_mod_vs(
                        db, effective_move_type(s, attacker, mv), target);
                }
                dmg = (damaging || fixed_mode) ? damage_calc_roll(&din, roll_idx) : 0;
            }
            hits_executed++;
            dmg_i[i] = dmg;
            crit_i[i] = (int)crit;
        }

        /* --- phase B：spreadDamage（HP 套用；Endure：damage>=hp → hp-1；
         * Sturdy / Focus Sash / Focus Band onDamagePriority -40；
         * 抗性莓果於 getDamage 已 eatItem → 此處套用消耗 + AfterUseItem/Unburden）--- */
        for (int i = 0; i < n_tgts; i++) {
            if (!alive[i]) continue;
            const int dmg = dmg_i[i];
            MonState* target = tgts[i].mon;
            int applied = 0;
            if (dmg > 0) {
                if (berry_i[i] != 0 &&
                    target->current_item_id != ITEM_NONE &&
                    (target->volatile_flags & VOL_SUBSTITUTE) == 0u) {
                    (void)mon_eat_berry(s, target, target->current_item_id);
                }
                if ((target->volatile_flags & VOL_ENDURE) != 0u && dmg >= (int)target->hp) {
                    /* Endure condition onDamage（priority -10）：回傳 hp-1 */
                    applied = (int)target->hp - 1;
                    if (applied < 0) applied = 0;
                } else if (target->hp == target->max_hp && dmg >= (int)target->hp &&
                           mon_effective_ability(s, target) == ABILITY_STURDY &&
                           !mon_ability_ignored(s, target) &&
                           !mon_ability_blocked_by_mold(s, db, attacker, target)) {
                    /* Sturdy onDamage（priority -30；滿血且 effect=Move）：
                     * return target.hp - 1（不消耗道具） */
                    applied = (int)target->hp - 1;
                    if (applied < 0) applied = 0;
                } else if (target->hp == target->max_hp && dmg >= (int)target->hp &&
                           target->current_item_id == ITEM_FOCUSSASH &&
                           mon_use_item(s, target, ITEM_FOCUSSASH)) {
                    /* Focus Sash onDamage（priority -40；effect=Move）：
                     * useItem 成功 → return target.hp - 1 */
                    applied = (int)target->hp - 1;
                    if (applied < 0) applied = 0;
                } else {
                    applied = (dmg < (int)target->hp) ? dmg : (int)target->hp;
                }
                /* Focus Band onDamage（priority -40；randomChance(1,10) 恆先擲——
                 * 即使 Endure/Sturdy 已降低 relayVar 仍消耗骰；damage>=hp 才保命） */
                if (target->current_item_id == ITEM_FOCUSBAND) {
                    const uint32_t fb_roll = gen5_random(&s->rng.gen5, 10u);
                    if (fb_roll == 0u && applied >= (int)target->hp) {
                        applied = (int)target->hp - 1;
                        if (applied < 0) applied = 0;
                    }
                }
                target->hp = (uint16_t)(target->hp - (uint16_t)applied);
                total_damage += applied;   /* B5：反傷基數為實際扣血 */
                dmg_total_i[i] += applied;
                last_dmg_i[i] = applied;
            }
        }

        /* --- phase C：runMoveEffects（逐目標獨立；M3c 編碼集；僅變化技）---
         * 對齊引擎三態語意：效果「無事發生/被阻斷」→ damage[i]=false。
         * 複驗員 B8：部分目標失敗不 break（damage.some(!==false) 仍 true、
         * Update 照跑）；全部活目標皆失敗才 hit===1 早退。
         * TR 重開（onFieldRestart）視為成功（B4）。 */
        int eff_alive = 0;
        int eff_fail = 0;
        for (int i = 0; i < n_tgts; i++) {
            if (!alive[i]) continue;
            eff_alive++;
            if (damaging) {
                /* Smack Down (moves.ts:16958): on hit, if target is Flying or
                 * has active Levitate/Eelevate and not already Iron Ball/
                 * Ingrain/Gravity, add VOL_SMACK_DOWN (grounded until switch). */
                if (mv->move_id == MOVE_SMACKDOWN && tgts[i].mon->hp != 0u) {
                    MonState* sm = tgts[i].mon;
                    const int flying_like =
                        mon_has_type(sm, TYPE_FLYING) &&
                        (sm->volatile_flags & VOL_ROOST) == 0u;
                    const int lev_like =
                        !mon_ability_ignored(s, sm) &&
                        (mon_effective_ability(s, sm) == ABILITY_LEVITATE ||
                         mon_effective_ability(s, sm) == ABILITY_EELEVATE);
                    const int already_ground =
                        sm->current_item_id == ITEM_IRONBALL ||
                        (sm->volatile_flags & VOL_INGRAIN) != 0u ||
                        s->field.gravity_turns > 0u;
                    if ((flying_like || lev_like) && !already_ground) {
                        sm->volatile_flags |= VOL_SMACK_DOWN;
                    }
                }
                continue;
            }
            MonState* target = tgts[i].mon;
            const int t_side = tgts[i].side;
            const uint8_t eid = mv->effect_id;
            int eff_ok = 1;
            if (mv->move_id == MOVE_TRANSFORM) {
                /* Transform.onHit（dist data/moves.js:19871-19873）：先於
                 * runMoveEffects 其餘效果分派；formally 為 onHit 非 ret 表，
                 * staticdb 未編碼 effect_id（0）→ 以 move_id 特判（同 fakeout
                 * onTry 慣例）。回 false → didSomething=false → eff_fail。 */
                eff_ok = mon_transform_into(
                    s, db, attacker, act->side, (int)act->slot,
                    target, t_side,
                    (const int32_t (*)[2])speed_cache, q);
            } else if (mv->move_id == MOVE_ALLYSWITCH) {
                /* Ally Switch.onHit（vendor data/moves.ts allyswitch）：
                 * 己方另一槽須存在且未瀕死，否則 -fail（NOT_FAIL，不換位）。
                 * 成功 → swapPosition(this, newPosition='[from] move: Ally Switch')：
                 * active_slots[side][0/1] 立即互換；執行後續動作以個體 team_idx
                 * 查位置，故同步更新佇列中同側 TA_MOVE 的 slot；speed_cache
                 * 槽位速度一併交換（重導向/殘留排序以現場位置索引）。 */
                const int a_side = (int)act->side;
                const int other = 1 - (int)act->slot;
                const int8_t oti = s->active_slots[a_side][other];
                uint8_t* sres_hit = &s->sides[a_side].reserved[0];
                const int oc_hit = (int)(*sres_hit & 0x03u);
                if (oc_hit == 3) {
                    *sres_hit = (uint8_t)(*sres_hit & ~0x03u);
                }
                const int ally_invalid =
                    (oti < 0 || s->mons[a_side][oti].hp == 0u ||
                     (s->mons[a_side][oti].volatile_flags & MON_PERM_FAINTED) != 0u);
                if (oc_hit == 3 || ally_invalid) {
                    /* vendor onHit 失敗回 NOT_FAIL（''）→ combineResults 使
                     * damage[i]=0（非 false）：不換位、保留 volatile，但 hit
                     * loop 仍照常跑 inner Update ×2 + AfterMoveSecondary*
                     * （複驗員 B1：不可落入 eff_ok=0／hit_failed 早退）。 */
                } else {
                    const int8_t t0 = s->active_slots[a_side][0];
                    const int8_t t1 = s->active_slots[a_side][1];
                    s->active_slots[a_side][0] = t1;
                    s->active_slots[a_side][1] = t0;
                    if (speed_cache != NULL) {
                        const int32_t sp = speed_cache[a_side][0];
                        speed_cache[a_side][0] = speed_cache[a_side][1];
                        speed_cache[a_side][1] = sp;
                    }
                    if (q != NULL) {
                        for (int qi = 0; qi < q->count; qi++) {
                            TurnAction* qa = &q->list[qi];
                            if (qa->side != (int8_t)a_side ||
                                qa->kind != TA_MOVE) continue;
                            if (qa->team_idx == t0) qa->slot = 1;
                            else if (qa->team_idx == t1) qa->slot = 0;
                        }
                    }
                }
            } else if (mv->move_id == MOVE_GRAVITY) {
                /* Gravity (moves.ts:7760; pseudoWeather duration 5, Persistent
                 * ability -> 7). Field handler order 27/sub 2 in residual. */
                if (s->field.gravity_turns > 0u) {
                    eff_ok = 0;
                } else {
                    uint8_t dur = 5u;
                    if (attacker != NULL && !mon_ability_ignored(s, attacker) &&
                        mon_effective_ability(s, attacker) == ABILITY_PERSISTENT) {
                        dur = 7u;
                    }
                    s->field.gravity_turns = dur;
                }
            } else if (mv->move_id == MOVE_GASTROACID) {
                /* Gastro Acid (moves.ts:6432): volatileStatus gastroacid;
                 * fails on cantsuppress abilities / Ability Shield / already
                 * active. Suppression is consumed by mon_ability_ignored and
                 * statcalc mon_build_damage_input. */
                const AbilityEntry* tab =
                    staticdb_get_ability(db, target->current_ability_id);
                if (target->current_item_id == ITEM_ABILITYSHIELD ||
                    (tab != NULL &&
                     (tab->effect_flags & ABILITY_FLAG_CANTSUPPRESS)) ||
                    (target->volatile_flags & VOL_GASTRO_ACID) != 0u) {
                    eff_ok = 0;
                } else {
                    target->volatile_flags |= VOL_GASTRO_ACID;
                    /* moves.ts:6453 condition.onStart：singleEvent('End',
                     * ability)（End 不受 ignoringAbility 抑制）→ C1c B2：
                     * 執行 onEnd 副作用（Cloud Nine/Air Lock WeatherChange；
                     * Protosynthesis/QuarkDrive/FlashFire/Unburden volatile
                     * 清除）。 */
                    const uint16_t oldab = target->current_ability_id;
                    mon_ability_end_volatiles(target, oldab);
                    if (oldab == ABILITY_CLOUDNINE || oldab == ABILITY_AIRLOCK) {
                        run_weather_change_event(s, (const int32_t (*)[2])speed_cache);
                    } else if (oldab == ABILITY_NEUTRALIZINGGAS) {
                        ng_on_end(s, db, target,
                                  (const int32_t (*)[2])speed_cache, q);
                    }
                }
            } else if (mv->move_id == MOVE_INGRAIN) {
                /* Ingrain (moves.ts:9614): self volatile; blocks switch-out
                 * (not wired yet), grounded, residual heal 1/16. */
                if ((target->volatile_flags & VOL_INGRAIN) != 0u) {
                    eff_ok = 0;
                } else {
                    target->volatile_flags |= (VOL_INGRAIN | VOL_TRAPPED);
                }
            } else if (mv->move_id == MOVE_TAUNT) {
                /* Taunt (moves.ts:18981): duration 3; +1 if target.activeTurns
                 * && !willMove(target). Blocks status moves (BeforeMove prio 5
                 * + request disable). */
                if ((target->volatile_flags & VOL_TAUNT) != 0u ||
                    target->vol.taunt_turns != 0u ||
                    aroma_veil_blocks(s, db, attacker, t_side)) {
                    eff_ok = 0;
                } else {
                    uint8_t turns = 3u;
                    if (target->vol.active_turns != 0u &&
                        !will_move_remaining(q, t_side, tgts[i].team)) {
                        turns = 4u;
                    }
                    target->volatile_flags |= VOL_TAUNT;
                    target->vol.taunt_turns = turns;
                }
            } else if (mv->move_id == MOVE_DISABLE) {
                /* Disable (moves.ts:3651): needs lastMove (not struggle);
                 * duration 5, -1 if willMove(target) or target is current
                 * active attacker (non-external move). */
                const uint16_t lm_id = target->vol.last_move_id;
                const MoveEntry* lm = (lm_id != 0u && lm_id != MOVE_STRUGGLE)
                                          ? staticdb_get_move(db, lm_id) : NULL;
                const int lm_slot = (lm != NULL)
                                        ? mon_move_slot_of(target, lm_id) : -1;
                if ((target->volatile_flags & VOL_DISABLE) != 0u ||
                    lm == NULL || lm_slot < 0 ||
                    target->pp[lm_slot] == 0u ||
                    aroma_veil_blocks(s, db, attacker, t_side)) {
                    eff_ok = 0;
                } else {
                    uint8_t turns = 5u;
                    if (will_move_remaining(q, t_side, tgts[i].team) ||
                        target == attacker) {
                        turns--;
                    }
                    target->volatile_flags |= VOL_DISABLE;
                    target->vol.disable_info =
                        (uint8_t)(turns | (uint8_t)((uint8_t)lm_slot << 4));
                }
            } else if (mv->move_id == MOVE_ENCORE) {
                /* Encore (champions moves.ts:289): lastMove must exist, no
                 * failencore flag, PP>0; duration 3, +1 if !willMove(target).
                 * Champions replaces base onOverrideAction: onStart 若 target
                 * 佇列已有 move action 且 moveid != encore move 且非 Mental
                 * Herb → queue.changeAction（取消舊 action、重算 priority/
                 * fractional、立即 getRandomTarget 抽樣、insertChoice 窗口
                 * 插入隊列）。 */
                const uint16_t lm_id = target->vol.last_move_id;
                const MoveEntry* lm = (lm_id != 0u && lm_id != MOVE_STRUGGLE)
                                          ? staticdb_get_move(db, lm_id) : NULL;
                const int lm_slot = (lm != NULL)
                                        ? mon_move_slot_of(target, lm_id) : -1;
                if ((target->volatile_flags & VOL_ENCORE) != 0u ||
                    lm == NULL || lm_slot < 0 ||
                    (lm->effect_flags & MOVE_FLAG_FAILENCORE) != 0u ||
                    target->pp[lm_slot] == 0u ||
                    aroma_veil_blocks(s, db, attacker, t_side)) {
                    eff_ok = 0;
                } else {
                    uint8_t turns = 3u;
                    const int had_move =
                        will_move_remaining(q, t_side, tgts[i].team);
                    if (!had_move) {
                        turns++;
                    }
                    target->volatile_flags |= VOL_ENCORE;
                    target->vol.encore_info =
                        (uint8_t)(turns | (uint8_t)((uint8_t)lm_slot << 4));
                    if (had_move && q != NULL &&
                        target->current_item_id != ITEM_MENTALHERB) {
                        uint16_t qmid = 0u;
                        for (int qi = 0; qi < q->count; qi++) {
                            if (q->list[qi].kind == TA_MOVE &&
                                q->list[qi].side == t_side &&
                                q->list[qi].team_idx == tgts[i].team) {
                                qmid = q->list[qi].move_id;
                                break;
                            }
                        }
                        if (qmid != 0u && qmid != lm->move_id) {
                            /* cancelAction(target)：移除其 move action */
                            int w = 0;
                            for (int qi = 0; qi < q->count; qi++) {
                                if (q->list[qi].kind == TA_MOVE &&
                                    q->list[qi].side == t_side &&
                                    q->list[qi].team_idx == tgts[i].team) {
                                    continue;
                                }
                                q->list[w++] = q->list[qi];
                            }
                            q->count = w;
                            /* insertChoice：updateSpeed → resolveAction
                             * (FractionalPriority → getRandomTarget →
                             * getActionSpeed) → comparePriority 窗口插入 */
                            const int32_t sp =
                                mon_calc_speed(s, target, t_side, db);
                            if (speed_cache != NULL) {
                                speed_cache[t_side][tgts[i].slot] = sp;
                            }
                            TurnAction na;
                            memset(&na, 0, sizeof(na));
                            na.kind = TA_MOVE;
                            na.order = TA_ORDER_MOVE;
                            na.side = (int8_t)t_side;
                            na.slot = tgts[i].slot;
                            na.team_idx = (int8_t)tgts[i].team;
                            na.move_id = lm->move_id;
                            na.move_slot = (uint8_t)lm_slot;
                            na.frac_x10 = (int16_t)resolve_fractional_x10(s, target, lm);
                            random_target_for_move(s, t_side, (int)tgts[i].slot,
                                                   lm, &na.target_side,
                                                   &na.target_slot);
                            /* C2 verifier B1 殘留：getActionSpeed 內 getTarget
                             * 對 spread/foeSide（validTargetLoc false）會再跑
                             * 一次 getRandomTarget → randomFoe sample。 */
                            if (lm->target == TARGET_ALL_ADJACENT ||
                                lm->target == TARGET_ALL_ADJACENT_FOES ||
                                lm->target == TARGET_FOE_SIDE) {
                                int alive_foes = 0;
                                for (int fs = 0; fs < 2; fs++) {
                                    const int8_t fti =
                                        s->active_slots[1 - t_side][fs];
                                    if (fti >= 0 &&
                                        s->mons[1 - t_side][fti].hp != 0u &&
                                        !commander_has_commanding(
                                            &s->mons[1 - t_side][fti])) {
                                        alive_foes++;
                                    }
                                }
                                if (alive_foes > 0) {
                                    (void)gen5_random(&s->rng.gen5,
                                                      (uint32_t)alive_foes);
                                }
                            }
                            na.priority_x10 = (int16_t)(resolve_priority_x10(
                                s, target, lm) + na.frac_x10);
                            na.speed = sp;
                            queue_insert_window(s, q, &na);
                        }
                    }
                }
            } else if (eid == MOVE_EFFECT_STATUS) {
                eff_ok = try_set_status(s, t_side, target, mv->secondary_arg & 0x07u, act->side);
            } else if (eid == MOVE_EFFECT_BOOSTS || eid == MOVE_EFFECT_SELF_BOOSTS) {
                /* boosts 表逐項套用（Showdown boost(moveData.boosts) 之插入序；
                 * M3c-4 schema 2：arg1 = secondary_arg、arg2/arg3 = effect_arg2/3）*/
                int b_idx = 0, b_delta = 0;
                int applied_d = 0;
                boost_arg_decode(mv->secondary_arg, &b_idx, &b_delta);
                applied_d = (eid == MOVE_EFFECT_BOOSTS)
                    ? apply_boost(s, target, b_idx, b_delta)
                    : apply_boost(s, attacker, b_idx, b_delta);
                boost_arg_decode(mv->effect_arg2, &b_idx, &b_delta);
                if (b_delta != 0) {
                    const int d2 = (eid == MOVE_EFFECT_BOOSTS)
                        ? apply_boost(s, target, b_idx, b_delta)
                        : apply_boost(s, attacker, b_idx, b_delta);
                    if (d2 != 0) applied_d = d2;
                }
                boost_arg_decode(mv->effect_arg3, &b_idx, &b_delta);
                if (b_delta != 0) {
                    const int d3 = (eid == MOVE_EFFECT_BOOSTS)
                        ? apply_boost(s, target, b_idx, b_delta)
                        : apply_boost(s, attacker, b_idx, b_delta);
                    if (d3 != 0) applied_d = d3;
                }
                eff_ok = (applied_d != 0);   /* 全項 boostBy 0 → null → damage[i]=false */
            } else if (eid == MOVE_EFFECT_PROTECT || eid == MOVE_EFFECT_ENDURE) {
                const uint64_t vbit = (eid == MOVE_EFFECT_ENDURE)
                    ? VOL_ENDURE
                    : (mv->secondary_arg & 0x07u) == 0u ? VOL_PROTECT :
                      (mv->secondary_arg & 0x07u) == 1u ? VOL_SPIKY_SHIELD :
                      (mv->secondary_arg & 0x07u) == 2u ? VOL_BANEFUL_BUNKER :
                      (mv->secondary_arg & 0x07u) == 3u ? VOL_BURNING_BULWARK :
                      (mv->secondary_arg & 0x07u) == 4u ? VOL_SILK_TRAP : VOL_KINGSSHIELD;
                if (eid == MOVE_EFFECT_PROTECT) {
                    target->volatile_flags &= ~VOL_PROTECT_FAMILY;
                }
                target->volatile_flags |= vbit;
                /* move.onHit → addVolatile('stall')：onStart(counter=3)/onRestart(*3) */
                {
                    const int n = target->vol.protect_streak & 0x07u;
                    target->vol.protect_streak =
                        (uint8_t)(((n < 6) ? (n + 1) : 6) | (2u << 4));
                }
            } else if (eid == MOVE_EFFECT_FOLLOWME) {
                target->volatile_flags |= VOL_FOLLOW_ME;
            } else if (eid == MOVE_EFFECT_RAGEPOWDER) {
                target->volatile_flags |= VOL_RAGE_POWDER;
            } else if (eid == MOVE_EFFECT_SIDE) {
                SideState* sd = &s->sides[act->side];
                uint8_t* slot_ptr = NULL;
                switch (mv->secondary_arg & 0x07u) {
                case 0u: slot_ptr = &sd->tailwind_turns; break;
                case 1u: slot_ptr = &sd->reflect_turns; break;
                case 2u: slot_ptr = &sd->light_screen_turns; break;
                case 3u: slot_ptr = &sd->aurora_veil_turns; break;
                case 4u: slot_ptr = &sd->safeguard_turns; break;
                case 5u: slot_ptr = &sd->mist_turns; break;
                default: break;
                }
                const uint8_t side_var = mv->secondary_arg & 0x07u;
                if (slot_ptr != NULL) {
                    if (side_var == 3u && s->field.weather != WEATHER_SNOW) {
                        /* Aurora Veil onTry：field.isWeather(['hail','snowscape'])
                         * — 無雪 → Try 失敗（PP 已扣、無效果） */
                        eff_ok = 0;
                    } else if (*slot_ptr > 0u) {
                        eff_ok = 0;   /* addSideCondition 已存在且無 onSideRestart → fail */
                    } else {
                        uint8_t dur = (side_var == 0u) ? 4u : 5u;
                        /* Light Clay：reflect / lightscreen / auroraveil duration 8 */
                        if ((side_var == 1u || side_var == 2u || side_var == 3u) &&
                            attacker->current_item_id == ITEM_LIGHTCLAY) {
                            dur = 8u;
                        }
                        *slot_ptr = dur;
                    }
                } else if (side_var == 6u || side_var == 7u) {
                    /* Wide Guard(6) / Quick Guard(7)：Side.addSideCondition
                     * duration 1；同側已有 → 失敗。成功後 onHitSide
                     * source.addVolatile('stall') → protect_streak 計數 ++
                     * （與 Protect onHit 同編碼：n<6?+1:6 | 2<<4；但 guard
                     * 不在 onPrepareHit 檢定 StallMove，故連續使用仍成功）。 */
                    /* 複驗 B1（2026-12-21）：addSideCondition 失敗（同側已
                     * 有 guard）仍會執行 onHitSide → addVolatile('stall')
                     * 成功；combineResults(false, true)=true → 招式不算失敗。
                     * 因此重複使用時保留原 flag、照樣更新 protect_streak。 */
                    const uint8_t gflag = (side_var == 6u)
                        ? SIDE_TURN_WIDEGUARD : SIDE_TURN_QUICKGUARD;
                    if ((sd->side_turn_flags & gflag) == 0u) {
                        sd->side_turn_flags |= gflag;
                    }
                    const int n = attacker->vol.protect_streak & 0x07u;
                    attacker->vol.protect_streak =
                        (uint8_t)(((n < 6) ? (n + 1) : 6) | (2u << 4));
                }
            } else if (eid == MOVE_EFFECT_FIELD) {
                /* addPseudoWeather：已存在且有 onFieldRestart → 執行 restart
                 *（trickroom：removePseudoWeather，不重加 → turns=0，招式成功）；
                 * 複驗員 B4。 */
                if (s->field.trick_room_turns > 0u) {
                    s->field.trick_room_turns = 0u;
                } else {
                    s->field.trick_room_turns = 5u;
                }
            } else if (eid == MOVE_EFFECT_WEATHER) {
                /* setWeather（field.ts 39-89）：同天氣 → fail（gen>2 無 onFieldRestart）；
                 * 不同天氣 → 取代（duration 5；Smooth Rock 等延長未建模）。無骰。
                 * arg = WeatherID（WEATHER_ID 編碼：sunny1 rain2 sand3 snow4）。 */
                const uint8_t w = mv->secondary_arg;
                if (s->field.weather == w) {
                    eff_ok = 0;
                } else {
                    s->field.weather = w;
                    s->field.weather_turns = 5u;
                    /* Smooth/Damp/Heat/Icy Rock → duration 8（durationCallback）*/
                    if ((w == WEATHER_SUNNY && attacker->current_item_id == ITEM_HEATROCK) ||
                        (w == WEATHER_RAIN && attacker->current_item_id == ITEM_DAMPROCK) ||
                        (w == WEATHER_SANDSTORM && attacker->current_item_id == ITEM_SMOOTHROCK) ||
                        (w == WEATHER_SNOW && attacker->current_item_id == ITEM_ICYROCK)) {
                        s->field.weather_turns = 8u;
                    }
                    /* setWeather 成功 → eachEvent('WeatherChange')（平局洗牌耗
                     * PRNG；無 gen≥7 Update——僅 eachEvent('Weather') 有；
                     * 複驗員 B4） */
                    run_weather_change_event(s, (const int32_t (*)[2])speed_cache);
                }
            } else if (eid == MOVE_EFFECT_TERRAIN) {
                /* setTerrain（field.ts 130-157）：同場地 → return false（無
                 * onFieldRestart）；不同場地 → 取代。無骰。 */
                if (s->field.terrain == mv->secondary_arg) {
                    eff_ok = 0;
                } else {
                    s->field.terrain = mv->secondary_arg;
                    s->field.terrain_turns = 5u;
                    /* Terrain Extender → duration 8（durationCallback）*/
                    if (attacker->current_item_id == ITEM_TERRAINEXTENDER) {
                        s->field.terrain_turns = 8u;
                    }
                    /* setTerrain 成功 → eachEvent('TerrainChange')（平局洗牌耗
                     * PRNG；並跑 onTerrainChange：場地種子消耗） */
                    run_terrain_change_event(s, (const int32_t (*)[2])speed_cache);
                }
            } else if (eid == MOVE_EFFECT_CONFUSION) {
                /* addVolatile：已存在（無 onRestart → fail）、Safeguard
                 * onTryAddVolatile（Move、target !== source）→ fail */
                if ((target->volatile_flags & VOL_CONFUSION) != 0u ||
                    (s->sides[t_side].safeguard_turns > 0u && t_side != act->side)) {
                    eff_ok = 0;
                } else {
                    target->volatile_flags |= VOL_CONFUSION;
                    target->vol.confusion_turns = (uint8_t)gen5_random_from(&s->rng.gen5, 2u, 6u);
                }
            } else if (eid == MOVE_EFFECT_HEAL) {
                /* runMoveEffects heal：hp >= maxhp → -fail（damage[i]=false、
                 * didAnything null）；heal amount = round(baseMaxhp * num/den)
                 * （gen>=5 round），無骰 */
                if (target->hp >= target->max_hp) {
                    eff_ok = 0;
                } else {
                    const int num = (int)(mv->secondary_arg & 0x07u);
                    const int den = (int)((mv->secondary_arg >> 4) & 0x07u);
                    int amount = ((int)target->max_hp * num + den / 2) / den;
                    if (amount < 1) amount = 1;
                    int healed = (int)target->max_hp - (int)target->hp;
                    if (healed > amount) healed = amount;
                    target->hp = (uint16_t)(target->hp + (uint16_t)healed);
                    if (mv->move_id == MOVE_ROOST &&
                        (target->volatile_flags & MON_PERM_TERA) == 0u) {
                        /* Roost (moves.ts:15432): self volatile duration 1;
                         * terastallized targets do not get the roost volatile
                         * (heal itself still succeeds). */
                        target->volatile_flags |= VOL_ROOST;
                    }
                }
            } else if (eid == MOVE_EFFECT_INSTRUCT) {
                /* instruct.onHit（dist data/moves.js instruct；M3d-2 批六二）：
                 * 失敗條件 → return false（-fail；damage[i]=false）：
                 *   !target.lastMove（vol.last_move_id==0）、lastMove.flags
                 *   failinstruct/charge/recharge（複驗 N2 更正：isZ/isMax
                 *   gen9 無、dynamax champions 無；beakblast/focuspunch/
                 *   shelltrap 實測帶 **failinstruct(bit26)** 非 charge——
                 *   flag 檢查涵蓋之，Showdown 之 volatile 前置檢查為同
                 *   條件冗餘）、
                 *   moveSlot.pp <= 0。last_move_id 不在 cfg.moves = 防禦性
                 *   fail（Showdown moveSlot undefined 時 `moveSlot && pp<=0`
                 *   為 false 續行——但 C 之 last_move_id 僅由 moveUsed 寫入
                 *   （恆為自身槽招）→ 該路徑不可達）。
                 * 成功 → queue.prioritizeAction(resolveAction({choice:'move',
                 *   pokemon:target, moveid, targetLoc})[0])（battle-queue.js:
                 *   179-187）：新 action 不在 list → splice 不命中 →
                 *   order=3、list.unshift 最前。 */
                const uint16_t lm_id = target->vol.last_move_id;
                const MoveEntry* lm = (lm_id != 0u) ? staticdb_get_move(db, lm_id) : NULL;
                int lm_slot = -1;
                if (lm != NULL) {
                    for (int k = 0; k < MOVE_SLOTS; k++) {
                        if (mon_move_id(target, k) == lm_id) { lm_slot = k; break; }
                    }
                }
                if (lm == NULL || lm_slot < 0 ||
                    (lm->effect_flags & (MOVE_FLAG_FAILINSTRUCT | MOVE_FLAG_CHARGE |
                                         MOVE_FLAG_RECHARGE)) != 0u ||
                    target->pp[lm_slot] == 0u) {
                    eff_ok = 0;   /* onHit false → -fail（單目標 → hit===1 早退） */
                } else if (q != NULL && q->count < TURN_QUEUE_MAX) {
                    TurnAction ia;
                    memset(&ia, 0, sizeof(ia));
                    /* 複驗 N1：memset 後 target 為 0——「非顯式目標」必須
                     * 以 0xFF 表示（exec_move_damage 以 0xFF 判自解；
                     * 0/0 會誤鎖 side0/slot0）。現行案例不可達（self/
                     * all 類招走 tgts 分支不讀此欄），Acupressure（target
                     * adjacentAllyOrSelf）等未來建模時即為活路徑。 */
                    ia.target_side = 0xFFu;
                    ia.target_slot = 0xFFu;
                    ia.kind = TA_MOVE;
                    ia.order = TA_ORDER_INSTASWITCH;   /* prioritizeAction：order=3 */
                    /* resolveAction(!midTurn)（battle-queue.js:152）：Fractional
                     * Priority 事件（Quick Claw/Quick Draw 道具骰同源；案例
                     * 範圍無該類道具＝0 無骰）。beforeTurnMove/mega/tera/
                     * runDynamax/priorityCharge 拆分（battle-queue.js:107-151）
                     * 對 instructed action 不可達：charge 系屬失敗條件、gen9
                     * champions 無 dynamax、instructed move 無 mega/tera 宣告。 */
                    ia.frac_x10 = (int16_t)resolve_fractional_x10(s, target, lm);
                    /* getActionSpeed（battle-queue.js:173）：priority +
                     * fractional；ModifyPriority 鏈（Prankster 等）同常規。 */
                    ia.priority_x10 = (int16_t)(resolve_priority_x10(s, target, lm) +
                                                ia.frac_x10);
                    ia.speed = mon_calc_speed(s, target, t_side, db);
                    ia.side = (int8_t)t_side;
                    ia.slot = tgts[i].slot;
                    ia.team_idx = (int8_t)tgts[i].team;
                    ia.move_id = lm_id;
                    ia.move_slot = (uint8_t)lm_slot;
                    /* targetLoc = lastMoveTargetLoc（moveUsed 快取，pokemon.js:
                     * 577）；0xFF = self/allySide/all 類無 loc → 單目標分支
                     * 自解（self 類 = 行動者自身，同 Showdown getRandomTarget
                     * self 分支）。 */
                    if (target->vol.last_move_target != 0xFFu) {
                        ia.target_side = (uint8_t)(target->vol.last_move_target & 0x01u);
                        ia.target_slot = (uint8_t)((target->vol.last_move_target >> 1) & 0x01u);
                    }
                    /* list.unshift（order 3 → 恆先於其餘 move/residual——
                     * Showdown「skipping speed order」語意） */
                    memmove(&q->list[1], &q->list[0],
                            (size_t)q->count * sizeof(TurnAction));
                    q->list[0] = ia;
                    q->count++;
                } else {
                    eff_ok = 0;   /* 佇列滿：TURN_QUEUE_MAX 界檢之防禦性 fail */
                }
            } else if (eid == MOVE_EFFECT_HAZARD) {
                /* foeSide hazard：addSideCondition（battle-actions.js:984
                 * runMoveEffects → target.side.addSideCondition——本體
                 * :1097-1098；spreadMoveHit 單目標＝敵方 slot0 → 敵 side，
                 * 與 slot0 狀態無關——複驗 N1：side 級效果）。
                 * 層數語意（dist data/moves.js 各 condition）：
                 *   spikes：onSideStart 層 1；onSideRestart 層 <3 → ++、
                 *            滿 3 → return false（第 4 次施加 -fail）
                 *   toxicspikes：層 1..2（滿 2 → false）
                 *   stealthrock/stickyweb：無 onSideRestart → 已存在即 false
                 * fail → eff_ok=0（runMoveEffects didSomething=false →
                 * damage[i]=false → move fail；PP 已扣於 DeductPP 段）。 */
                SideState* fsd = &s->sides[1 - act->side];
                switch (mv->secondary_arg & 0x07u) {
                case 0u: {   /* spikes */
                    const uint8_t layers = HAZARD_SPIKES_LAYERS(fsd->hazard_flags);
                    if (layers == 0u) {
                        fsd->hazard_flags = (uint8_t)((fsd->hazard_flags & ~HAZARD_SPIKES_MASK) |
                                                      HAZARD_SPIKES_SET(1));
                    } else if (layers >= 3u) {
                        eff_ok = 0;   /* onSideRestart false */
                    } else {
                        fsd->hazard_flags = (uint8_t)((fsd->hazard_flags & ~HAZARD_SPIKES_MASK) |
                                                      HAZARD_SPIKES_SET((uint16_t)layers + 1u));
                    }
                    break;
                }
                case 2u: {   /* toxicspikes */
                    const uint8_t layers = HAZARD_TOXICSPIKES_LAYERS(fsd->hazard_flags);
                    if (layers == 0u) {
                        fsd->hazard_flags = (uint8_t)((fsd->hazard_flags & ~HAZARD_TOXICSPIKES_MASK) |
                                                      HAZARD_TOXICSPIKES_SET(1));
                    } else if (layers >= 2u) {
                        eff_ok = 0;
                    } else {
                        fsd->hazard_flags = (uint8_t)((fsd->hazard_flags & ~HAZARD_TOXICSPIKES_MASK) |
                                                      HAZARD_TOXICSPIKES_SET((uint16_t)layers + 1u));
                    }
                    break;
                }
                case 1u: {   /* stealthrock（無層數） */
                    if ((fsd->hazard_flags & HAZARD_STEALTHROCK) != 0u) {
                        eff_ok = 0;   /* 已存在且無 onSideRestart → false */
                    } else {
                        fsd->hazard_flags |= HAZARD_STEALTHROCK;
                    }
                    break;
                }
                default: {   /* stickyweb（無層數） */
                    if ((fsd->hazard_flags & HAZARD_STICKYWEB) != 0u) {
                        eff_ok = 0;
                    } else {
                        fsd->hazard_flags |= HAZARD_STICKYWEB;
                    }
                    break;
                }
                }
            } else if (eid == MOVE_EFFECT_HELPINGHAND) {
                /* Helping Hand move.onTryHit(target)：
                 *   if (!target.newlySwitched && !this.queue.willMove(target))
                 *     return false;
                 * 成功 → addVolatile('helpinghand', source)：duration 1、
                 *   onStart multiplier=1.5；onRestart *=1.5。C 以 bit9/bit10
                 *   表示首次 / 已重啟（×2.25）。 */
                const int t_slot = tgts[i].slot;
                int will_move = 0;
                if (q != NULL) {
                    for (int qi = 0; qi < q->count; qi++) {
                        if (q->list[qi].kind == TA_MOVE &&
                            q->list[qi].side == t_side &&
                            q->list[qi].team_idx == tgts[i].team) {
                            will_move = 1;
                            break;
                        }
                    }
                }
                (void)t_slot;
                if (target == attacker || target->hp == 0u ||
                    !(target->vol.active_turns == 0u || will_move)) {
                    eff_ok = 0;
                } else if ((target->volatile_flags & VOL_HELPING_HAND) != 0u) {
                    target->volatile_flags |= VOL_HELPING_HAND_2;
                } else {
                    target->volatile_flags |= VOL_HELPING_HAND;
                }
            }
            if (!eff_ok) eff_fail++;
        }

        /* --- Hit 事件（runMoveEffects 內、per target；僅非 self/secondary）：
         * Anger Point（要害命中 → atk +12）。對傷害招式於 phase C 迴圈「continue」
         * 後仍須跑，故於此單獨派發。 --- */
        if (damaging) {
            for (int i = 0; i < n_tgts; i++) {
                if (!alive[i]) continue;
                MonState* target = tgts[i].mon;
                if (target->hp != 0u && crit_i[i] != 0 &&
                    mon_ability_active(s, target, ABILITY_ANGERPOINT)) {
                    (void)mon_change_boost(s, target, tgts[i].side, target,
                                           tgts[i].side, 0, 12);
                }
            }
        }

        /* --- phase C2：selfDrops（damaging 招式之 moveData.self；step 4；
         *     M3c-5）--- selfDrops 逐目標 loop 但 moveHit 以 source 為受方 →
         *     每目標一次（selfDropped 閘門於非多擊時首擊後即 set →
         *     單擊招式實質一次）；random(100) 必擲（chance undefined 恆成立）。
         *     Simple/Contrary 由 apply_boost 之 ChangeBoost 處理。
         *     Sheer Force 已刪 move.self → sf_suppress 時跳過。 */
        if (damaging && !sf_suppress &&
            (mv->effect_flags & MOVE_FLAG_SELF_BOOST) != 0u &&
            hit == 1) {
            /* random(100) 必擲（selfDrops：chance undefined → 恆成立） */
            (void)gen5_random(&s->rng.gen5, 100u);
            int b_idx = 0, b_delta = 0;
            boost_arg_decode(mv->effect_arg2, &b_idx, &b_delta);
            if (b_delta != 0) apply_boost(s, attacker, b_idx, b_delta);
            boost_arg_decode(mv->effect_arg3, &b_idx, &b_delta);
            if (b_delta != 0) apply_boost(s, attacker, b_idx, b_delta);
        }

        /* --- phase D：secondaries（傷害招式；per hit per target；B6：
         *     於全部傷害骰之後）；Sheer Force 刪 secondaries → sf_suppress 跳過；
         *     King's Rock：無 flinch secondary 之傷害招式追加 10% flinch。 --- */
        for (int i = 0; i < n_tgts; i++) {
            if (!alive[i]) continue;
            MonState* target = tgts[i].mon;
            const int t_side = tgts[i].side;
            /* ModifySecondaries：Shield Dust（可破特性，Mold Breaker 可抑制）/
             * Covert Cloak 濾掉**非 self** secondary；self secondary（Flame
             * Charge/Rapid Spin/Trailblaze 等）保留 → 仍擲 random(100) 並套用
             * self boosts；King's Rock 追加 flinch 屬非 self，一律被濾。 */
            const int sec_blocked =
                (mon_ability_active(s, target, ABILITY_SHIELDDUST) &&
                 !mon_ability_blocked_by_mold(s, db, attacker, target)) ||
                target->current_item_id == ITEM_COVERTCLOAK;
            const int has_sec_self =
                (mv->spare[0] & MOVE_SPARE_SECONDARY_SELF) != 0u;
            if (sec_blocked && !(damaging && !sf_suppress && has_sec_self)) continue;
            if (damaging && !sf_suppress && mv->secondary_chance > 0u) {
                const uint32_t roll = gen5_random(&s->rng.gen5, 100u);
                if ((int)roll < (int)mv->secondary_chance) {
                    const uint8_t arg = mv->secondary_arg;
                    if (!sec_blocked) {
                        if ((arg & BOOST_ARG_MARKER) != 0u) {
                            int b_idx = 0, b_delta = 0;
                            boost_arg_decode((uint8_t)(arg & ~BOOST_ARG_MARKER), &b_idx, &b_delta);
                            if (target->hp != 0u) {
                                (void)mon_change_boost(s, target, t_side, attacker,
                                                       act->side, b_idx, b_delta);
                            }
                        } else if ((arg & 0x07u) == 7u) {
                            /* SECONDARY_FLINCH：addVolatile('flinch')（duration 1，無骰；
                             * Inner Focus onTryAddVolatile 擋下） */
                            mon_try_add_flinch(s, db, attacker, target);
                        } else if ((arg & 0x07u) != 0u) {
                            try_set_status(s, t_side, target, (uint8_t)(arg & 0x07u), act->side);
                        }
                    }
                    if (has_sec_self) {
                        const uint8_t sb = mv->spare[1];
                        if (sb == 0xFFu) {
                            for (int bi = 0; bi < 5; bi++) {
                                (void)mon_change_boost(s, attacker, act->side, attacker,
                                                       act->side, bi, 1);
                            }
                        } else {
                            int b_idx = (int)(sb & 0x07u);
                            int b_delta = (int)((sb >> 4) & 0x07u);
                            if ((sb & 0x80u) != 0u) b_delta = -b_delta;
                            if (b_delta != 0) {
                                (void)mon_change_boost(s, attacker, act->side, attacker,
                                                       act->side, b_idx, b_delta);
                            }
                        }
                    }
                    /* arg == 0：unencodable secondary —— 僅消耗骰 */
                }
            }
            if (damaging && !sf_suppress && !sec_blocked &&
                attacker->current_item_id == ITEM_KINGSROCK &&
                (mv->spare[0] & MOVE_SPARE_HAS_FLINCH) == 0u) {
                const uint32_t kroll = gen5_random(&s->rng.gen5, 100u);
                if (kroll < 10u) {
                    mon_try_add_flinch(s, db, attacker, target);
                }
            }
        }

        /* --- DamagingHit 事件（spreadMoveHit 尾段；secondaries 後）：
         * 接觸反傷/道具（Rocky Helmet）與受擊特性/道具（Weakness Policy/
         * Air Balloon/Static 等）＋ Poison Touch。 */
        if (damaging) {
            run_damaging_hit_handlers(s, db, act, attacker, mv, tgts, n_tgts,
                                      alive, type_mod_i, (fixed_mode || cb_mode),
                                      (const int32_t (*)[2])speed_cache, q);
        }

        if (eff_alive > 0 && eff_fail >= eff_alive) {
            /* damage.some(val => val !== false) = false（全部失敗）→ line 1019
             * break → hit===1 早退（無 per-hit/loop-end Update）（B3/B8） */
            hit_failed = 1;
            any_false = 1;
            break;
        }

        /* 每擊：damage.some(val => val !== false)（undefined 亦非 false）
         * → inner eachEvent('Update')；M3b 下每執行之擊必觸發。
         * tryMoveHit 路徑（TARGET_ALL 等）無 hitStepMoveHitLoop → 不觸發
         * （champions 2× Update 之 gate——複驗員 B4 b4_tie 回歸根因）。 */
        if (!(mv->target == TARGET_ALL || mv->target == TARGET_FOE_SIDE ||
              mv->target == TARGET_ALLY_SIDE || mv->target == TARGET_ALLY_TEAM)) {
            run_update_event(s, db, (const int32_t (*)[2])speed_cache, q);
        }
        if (!attacker->hp) break;   /* 攻擊者自斃（hit++ 語意由 hit_failed=false 涵蓋） */
    }
    /* hit===1 早退（line 1037）：無 resolveFaints/反傷/loop-end Update
     * （resolveFaints 由 runAction 尾段照常執行） */
    if (hit_failed) {
        return;
    }
    {
        const int new_faints = resolve_faints(s, db, (const int32_t (*)[2])speed_cache, q);
        /* AfterFaint（resolveFaints 尾段；effect=Move）：Moxie onSourceAfterFaint
         * → boost({atk: length}, source)（length = 本批倒下數） */
        if (new_faints > 0 && mon_ability_active(s, attacker, ABILITY_MOXIE) &&
            attacker->hp != 0u) {
            (void)mon_change_boost(s, attacker, act->side, attacker,
                                   act->side, 0, new_faints);
        }
    }

    /* 反傷（applyRecoilDamage）：clamp(round(totalDamage * pct / 100), 1) */
    if (total_damage > 0 && (mv->recoil_drain_pct & MOVE_RECOIL_FLAG) != 0u) {
        const int pct = (int)(mv->recoil_drain_pct & 0x7Fu);
        int recoil = (total_damage * pct + 50) / 100;
        if (recoil < 1) recoil = 1;
        if (recoil > (int)attacker->hp) recoil = (int)attacker->hp;
        attacker->hp = (uint16_t)(attacker->hp - (uint16_t)recoil);
        resolve_faints(s, db, (const int32_t (*)[2])speed_cache, q);
    }

    /* 迴圈後 eachEvent('Update')：damage.some(!!val || val === 0)
     * —— accounting 後 damage[i] ∈ {0, number}，M3b 下有擊必觸發。
     * tryMoveHit 路徑不觸發（同上——champions gate）。 */
    if (hits_executed > 0 &&
        !(mv->target == TARGET_ALL || mv->target == TARGET_FOE_SIDE ||
          mv->target == TARGET_ALLY_SIDE || mv->target == TARGET_ALLY_TEAM)) {
        run_update_event(s, db, (const int32_t (*)[2])speed_cache, q);
    }
    /* AfterMoveSecondary 事件（loop 後、AfterMoveSecondarySelf 前；
     * suppressingSecondaries = sf_suppress）。本批：Berserk onAfterMoveSecondary
     * （hp 跨過 maxhp/2 → spa+1；multihit 用 totalDamage，單擊用 lastAttackedBy.damage）。 */
    if (!sf_suppress && hits_executed > 0 &&
        !(mv->target == TARGET_ALL || mv->target == TARGET_FOE_SIDE ||
          mv->target == TARGET_ALLY_SIDE || mv->target == TARGET_ALLY_TEAM)) {
        const int is_multi = (mh_code != 0);
        /* runEvent('AfterMoveSecondary', targets, ...) handlers = 各目標
         * onAfterMoveSecondary（Berserk）；runEvent 對非 left-right 事件走
         * speedSort（速度 desc → 平手 PRNG shuffle）。複驗員 batch2 N3。 */
        int ord[4];
        int nord = 0;
        int32_t hspeed[4];
        for (int i = 0; i < n_tgts; i++) {
            if (!alive[i]) continue;
            if (mon_effective_ability(s, tgts[i].mon) != ABILITY_BERSERK) continue;
            ord[nord] = i;
            hspeed[nord] = speed_cache[tgts[i].side][tgts[i].slot];
            nord++;
        }
        {
            int sorted = 0;
            while (sorted + 1 < nord) {
                int next_idx[4];
                int nidx = 1;
                next_idx[0] = sorted;
                for (int k = sorted + 1; k < nord; k++) {
                    const int delta = (hspeed[next_idx[0]] > hspeed[k]) ? -1 :
                                      (hspeed[next_idx[0]] < hspeed[k]) ? 1 : 0;
                    if (delta < 0) continue;
                    if (delta > 0) { nidx = 1; next_idx[0] = k; }
                    else next_idx[nidx++] = k;
                }
                for (int k = 0; k < nidx; k++) {
                    if (next_idx[k] != sorted + k) {
                        const int ti = ord[sorted + k];
                        ord[sorted + k] = ord[next_idx[k]];
                        ord[next_idx[k]] = ti;
                        const int32_t ts = hspeed[sorted + k];
                        hspeed[sorted + k] = hspeed[next_idx[k]];
                        hspeed[next_idx[k]] = ts;
                    }
                }
                if (nidx > 1) {
                    int st = sorted, en = sorted + nidx;
                    while (st < en - 1) {
                        const uint32_t nx = pr_random_from(s, (uint32_t)st, (uint32_t)en);
                        if ((uint32_t)st != nx) {
                            const int ti = ord[st];
                            ord[st] = ord[nx];
                            ord[nx] = ti;
                            const int32_t ts = hspeed[st];
                            hspeed[st] = hspeed[nx];
                            hspeed[nx] = ts;
                        }
                        st++;
                    }
                }
                sorted += nidx;
            }
        }
        for (int k = 0; k < nord; k++) {
            const int i = ord[k];
            MonState* target = tgts[i].mon;
            const int dmg = is_multi ? dmg_total_i[i] : last_dmg_i[i];
            if (target->hp != 0u && attacker != target && dmg != 0 &&
                mon_ability_active(s, target, ABILITY_BERSERK)) {
                if ((int)target->hp * 2 <= (int)target->max_hp &&
                    ((int)target->hp + dmg) * 2 > (int)target->max_hp) {
                    (void)mon_change_boost(s, target, tgts[i].side, target,
                                           tgts[i].side, 2, 1);
                }
            }
        }
    }
    /* AfterMoveSecondarySelf（useMoveInner 成功路徑）：Life Orb 反傷
     * onAfterMoveSecondarySelf(source, target, move)——source && source!==target &&
     * move.category !== Status && !source.forceSwitchFlag → this.damage(
     * source.baseMaxhp/10, source, source, item lifeorb)。damage 走 Damage 事件
     * （Magic Guard onDamage 非 Move 效果 → false 免疫）。
     * Sheer Force suppressingSecondaries 時 useMoveInner 跳過整段 → 無反傷。 */
    if (!sf_suppress && any_alive && mv->category != CATEGORY_STATUS &&
        !(n_tgts == 1 && tgts[0].mon == attacker) &&
        attacker->current_item_id == ITEM_LIFEORB &&
        attacker->hp != 0u &&
        !(mon_effective_ability(s, attacker) == ABILITY_MAGICGUARD &&
          !mon_ability_ignored(s, attacker))) {
        uint32_t lo = (uint32_t)attacker->max_hp / 10u;
        if (lo < 1u) lo = 1u;
        if (lo > attacker->hp) lo = attacker->hp;
        attacker->hp = (uint16_t)(attacker->hp - (uint16_t)lo);
        resolve_faints(s, db, (const int32_t (*)[2])speed_cache, q);
    }
    /* afterMoveSecondaryEvent（thawsTarget 等）：M3c-3 */
}

/* ------------------------------------------------------------------------- */
/* 回合末 residual（case 'residual'：updateSpeed 後 eachEvent('Residual')）      */
/*   handler 收集序（Showdown findEventHandlers）：field → per side（side conds）
 *   → per active（status → volatiles）；排序 = comparePriority（order asc →
 *   speed desc → subOrder asc）＋ 平局 PRNG 洗牌。
 *   每個 handler：先 duration--（0 → 結束並移除），再跑 callback。
 *   M3c-1 callback 集：psn/brn/tox 傷害；其餘（束縛/詛咒/天氣等）屬 M3c-2。      */
/* ------------------------------------------------------------------------- */

typedef struct {
    uint32_t order;      /* onResidualOrder（0 = 未定義 → 比較視為 2^32） */
    int32_t  speed;      /* 持有者速度（side/field handler = 0） */
    uint8_t  sub_order;
    uint8_t  kind;       /* 0=psn 1=brn 2=tox 3=mon volatile 4=side 5=field 6=terrain heal 7=leftovers */
    int8_t   side;
    int8_t   slot;
    uint64_t vbit;       /* kind 3：volatile 位元 */
    uint8_t  scond;      /* kind 4：side variant；kind 5：0=trickroom 1=weather 2=terrain */
} ResHandler;

/* 上限計算：field 3（weather+trickroom+terrain）+ 2 side×6 side cond = 12
 * + 4 mon×(status 1 + volatile 6 + stall 1 + terrain-heal 1) = 36 → 合計 51；
 * 64 留餘裕（複驗員 B1/N4）。 */
#define RES_HANDLER_MAX 96

static int res_compare(const ResHandler* a, const ResHandler* b) {
    /* comparePriority：order asc（0 → 4294967296）→ priority(0) → speed desc →
     * subOrder asc */
    const uint32_t ao = a->order ? a->order : 0xFFFFFFFFu;
    const uint32_t bo = b->order ? b->order : 0xFFFFFFFFu;
    if (ao != bo) return (ao < bo) ? -1 : 1;
    if (a->speed != b->speed) return (a->speed > b->speed) ? -1 : 1;
    if (a->sub_order != b->sub_order) return (a->sub_order < b->sub_order) ? -1 : 1;
    return 0;
}

static void residual_direct_damage(BattleState* s, const StaticDB* db,
                                   int side, int team_idx, uint32_t amount,
                                   const int32_t (*speed_cache)[2], TurnQueue* q) {
    /* battle.damage(amount) → spreadDamage clamp≥1 → pokemon.damage trunc */
    MonState* mon = &s->mons[side][team_idx];
    if (mon->hp == 0u) return;
    uint32_t d = amount;
    if (d < 1u) d = 1u;
    if (d > mon->hp) d = mon->hp;
    mon->hp = (uint16_t)(mon->hp - (uint16_t)d);
    if (mon->hp == 0u) faint_mon(s, side, team_idx, db, speed_cache, q);
}

/* eachEvent('Weather') 之 per-mon handler（holder=mon；speedSort + 平局洗牌） */
typedef struct {
    int8_t  side;
    int8_t  slot;
    int32_t speed;
} WeatherHandler;

static void residual_step(BattleState* s, const StaticDB* db,
                          const int32_t speed_cache[][2], TurnQueue* q) {
    ResHandler h[RES_HANDLER_MAX];
    int n = 0;

    /* field handlers（findFieldEventHandlers onFieldResidual / getKey=duration）：
     * weather（onFieldResidualOrder 1 / sub 5，effectType Weather）、
     * trickroom（27 / 1）、terrain（27 / 7） */
    if (s->field.weather != WEATHER_NONE) {
        memset(&h[n], 0, sizeof(h[n]));
        h[n].order = 1u; h[n].sub_order = 5u; h[n].kind = 5u; h[n].scond = 1u; n++;
    }
    if (s->field.trick_room_turns > 0u) {
        memset(&h[n], 0, sizeof(h[n]));
        h[n].order = 27u; h[n].sub_order = 1u; h[n].kind = 5u; h[n].scond = 0u; n++;
    }
    if (s->field.terrain != TERRAIN_NONE) {
        memset(&h[n], 0, sizeof(h[n]));
        h[n].order = 27u; h[n].sub_order = 7u; h[n].kind = 5u; h[n].scond = 2u; n++;
    }
    if (s->field.gravity_turns > 0u) {
        memset(&h[n], 0, sizeof(h[n]));
        h[n].order = 27u; h[n].sub_order = 2u; h[n].kind = 5u; h[n].scond = 3u; n++;
    }
    for (int side = 0; side < SIDE_COUNT; side++) {
        /* side conditions（onSideResidualOrder 26 / subOrder per condition） */
        static const uint8_t SIDE_SUB[6] = {5u, 1u, 2u, 10u, 3u, 4u};
        const SideState* sd = &s->sides[side];
        if (sd->tailwind_turns > 0u || sd->reflect_turns > 0u || sd->light_screen_turns > 0u ||
            sd->aurora_veil_turns > 0u || sd->safeguard_turns > 0u || sd->mist_turns > 0u) {
            /* 各 condition 為獨立 handler；收集序依 Showdown sideConditions
             * 物件插入序（tailwind/reflect/lightscreen/auroraveil/safeguard/mist） */
            if (sd->tailwind_turns > 0u) {
                memset(&h[n], 0, sizeof(h[n]));
                h[n].order = 26u; h[n].sub_order = SIDE_SUB[0]; h[n].kind = 4u;
                h[n].side = (int8_t)side; h[n].scond = 0u; n++;
            }
            if (sd->reflect_turns > 0u) {
                memset(&h[n], 0, sizeof(h[n]));
                h[n].order = 26u; h[n].sub_order = SIDE_SUB[1]; h[n].kind = 4u;
                h[n].side = (int8_t)side; h[n].scond = 1u; n++;
            }
            if (sd->light_screen_turns > 0u) {
                memset(&h[n], 0, sizeof(h[n]));
                h[n].order = 26u; h[n].sub_order = SIDE_SUB[2]; h[n].kind = 4u;
                h[n].side = (int8_t)side; h[n].scond = 2u; n++;
            }
            if (sd->aurora_veil_turns > 0u) {
                memset(&h[n], 0, sizeof(h[n]));
                h[n].order = 26u; h[n].sub_order = SIDE_SUB[3]; h[n].kind = 4u;
                h[n].side = (int8_t)side; h[n].scond = 3u; n++;
            }
            if (sd->safeguard_turns > 0u) {
                memset(&h[n], 0, sizeof(h[n]));
                h[n].order = 26u; h[n].sub_order = SIDE_SUB[4]; h[n].kind = 4u;
                h[n].side = (int8_t)side; h[n].scond = 4u; n++;
            }
            if (sd->mist_turns > 0u) {
                memset(&h[n], 0, sizeof(h[n]));
                h[n].order = 26u; h[n].sub_order = SIDE_SUB[5]; h[n].kind = 4u;
                h[n].side = (int8_t)side; h[n].scond = 5u; n++;
            }
        }
        for (int slot = 0; slot < 2; slot++) {
            const int8_t ti = s->active_slots[side][slot];
            if (ti < 0) continue;
            if (n + 24 > RES_HANDLER_MAX) continue;   /* 邊界保護（C2：每 slot 最多 19 handler） */
            const MonState* mon = &s->mons[side][ti];
            /* status handler（onResidual callback；order/subOrder 依 conditions.ts；
             * effectType 'Status' 無 effectTypeOrder 預設 → subOrder 0（N4）） */
            if (mon->status & STATUS_PSN) {
                memset(&h[n], 0, sizeof(h[n]));
                h[n].order = 9u; h[n].sub_order = 0u; h[n].kind = 0u;
                h[n].speed = speed_cache[side][slot];
                h[n].side = (int8_t)side; h[n].slot = (int8_t)ti; n++;
            }
            if (mon->status & STATUS_TOX) {
                memset(&h[n], 0, sizeof(h[n]));
                h[n].order = 9u; h[n].sub_order = 0u; h[n].kind = 2u;
                h[n].speed = speed_cache[side][slot];
                h[n].side = (int8_t)side; h[n].slot = (int8_t)ti; n++;
            }
            /* 複驗 B3（M4-c 探針揭露）：tox stage 8..15 之計數位元（bits0..3）
             * 與 STATUS_BRN（bit3）重疊——BRN 讀點一律帶 !TOX 謂詞，
             * 否則劇毒個體回合末多扣 1/16（tox_stage8_burn_collision 錨定）。 */
            if ((mon->status & STATUS_BRN) != 0u &&
                (mon->status & STATUS_TOX) == 0u) {
                memset(&h[n], 0, sizeof(h[n]));
                h[n].order = 10u; h[n].sub_order = 0u; h[n].kind = 1u;
                h[n].speed = speed_cache[side][slot];
                h[n].side = (int8_t)side; h[n].slot = (int8_t)ti; n++;
            }
            /* volatile handlers（duration 存在即收集；守住家族/endure/followme/
             * ragepowder/flinch dur 1、helpinghand dur 1、allyswitch dur 2、
             * stall dur 2；收集序 = volatile 建立序之固定近似：守住家族 →
             * endure → followme → ragepowder → flinch → helpinghand →
             * allyswitch → stall；同持有者多 handler 平局洗牌由排序結構處理） */
            if ((mon->volatile_flags & VOL_PROTECT_FAMILY) != 0u) {
                memset(&h[n], 0, sizeof(h[n]));
                h[n].order = 0u; h[n].sub_order = 2u; h[n].kind = 3u;
                h[n].speed = speed_cache[side][slot];
                h[n].side = (int8_t)side; h[n].slot = (int8_t)ti;
                h[n].vbit = mon->volatile_flags & VOL_PROTECT_FAMILY; n++;
            }
            for (int vb = 0; vb < 4; vb++) {
                static const uint64_t VD_BITS[4] = {VOL_ENDURE, VOL_FOLLOW_ME,
                                                    VOL_RAGE_POWDER, VOL_FLINCH};
                if ((mon->volatile_flags & VD_BITS[vb]) != 0u) {
                    memset(&h[n], 0, sizeof(h[n]));
                    h[n].order = 0u; h[n].sub_order = 2u; h[n].kind = 3u;
                    h[n].speed = speed_cache[side][slot];
                    h[n].side = (int8_t)side; h[n].slot = (int8_t)ti;
                    h[n].vbit = VD_BITS[vb]; n++;
                }
            }
            /* C2：Taunt(15) / Encore(16) / Disable(17) volatile duration
             * handlers（Condition subOrder 2、speed = mon speed）。 */
            if ((mon->volatile_flags & VOL_TAUNT) != 0u &&
                mon->vol.taunt_turns > 0u) {
                memset(&h[n], 0, sizeof(h[n]));
                h[n].order = 15u; h[n].sub_order = 2u; h[n].kind = 10u;
                h[n].speed = speed_cache[side][slot];
                h[n].side = (int8_t)side; h[n].slot = (int8_t)ti;
                h[n].vbit = VOL_TAUNT; n++;
            }
            if ((mon->volatile_flags & VOL_ENCORE) != 0u &&
                (mon->vol.encore_info & 0x07u) != 0u) {
                memset(&h[n], 0, sizeof(h[n]));
                h[n].order = 16u; h[n].sub_order = 2u; h[n].kind = 11u;
                h[n].speed = speed_cache[side][slot];
                h[n].side = (int8_t)side; h[n].slot = (int8_t)ti;
                h[n].vbit = VOL_ENCORE; n++;
            }
            if ((mon->volatile_flags & VOL_DISABLE) != 0u &&
                (mon->vol.disable_info & 0x07u) != 0u) {
                memset(&h[n], 0, sizeof(h[n]));
                h[n].order = 17u; h[n].sub_order = 2u; h[n].kind = 12u;
                h[n].speed = speed_cache[side][slot];
                h[n].side = (int8_t)side; h[n].slot = (int8_t)ti;
                h[n].vbit = VOL_DISABLE; n++;
            }
            /* Roost volatile duration 1（vendor Roost onResidualOrder 25 /
             * Condition subOrder 2；不得與 order0 volatile 併組，否則同速
             * PRNG tie-shuffle 串流與 Showdown 分叉——C1b verifier B1）。 */
            if ((mon->volatile_flags & VOL_ROOST) != 0u) {
                memset(&h[n], 0, sizeof(h[n]));
                h[n].order = 25u; h[n].sub_order = 2u; h[n].kind = 3u;
                h[n].speed = speed_cache[side][slot];
                h[n].side = (int8_t)side; h[n].slot = (int8_t)ti;
                h[n].vbit = VOL_ROOST; n++;
            }
            /* Helping Hand volatile（duration 1；無 onResidualOrder → 排序最後
             * order 0xFFFFFFFF；Condition subOrder 2；同保護家族槽位） */
            if ((mon->volatile_flags & (VOL_HELPING_HAND | VOL_HELPING_HAND_2)) != 0u) {
                memset(&h[n], 0, sizeof(h[n]));
                h[n].order = 0u; h[n].sub_order = 2u; h[n].kind = 3u;
                h[n].speed = speed_cache[side][slot];
                h[n].side = (int8_t)side; h[n].slot = (int8_t)ti;
                h[n].vbit = mon->volatile_flags &
                            (VOL_HELPING_HAND | VOL_HELPING_HAND_2);
                n++;
            }
            if ((mon->vol.protect_streak >> 4) != 0u) {   /* stall 剩餘回合 > 0 */
                memset(&h[n], 0, sizeof(h[n]));
                h[n].order = 0u; h[n].sub_order = 2u; h[n].kind = 3u;
                h[n].speed = speed_cache[side][slot];
                h[n].side = (int8_t)side; h[n].slot = (int8_t)ti; n++;
            }
            /* Ally Switch volatile（condition duration 2；fieldEvent Residual
             * getKey='duration' 會收集 duration handler → 必須參與 speedSort
             * 平局洗牌；否則同速時少 1 次 PRNG draw——複驗員 B2）。 */
            if ((mon->volatile_flags & VOL_ALLY_SWITCH) != 0u) {
                memset(&h[n], 0, sizeof(h[n]));
                h[n].order = 0u; h[n].sub_order = 2u; h[n].kind = 9u;
                h[n].speed = speed_cache[side][slot];
                h[n].side = (int8_t)side; h[n].slot = (int8_t)ti; n++;
            }
            /* item onResidual（本批：Leftovers；onResidualOrder 5 /
             * onResidualSubOrder 4、Item subOrder 8） */
            if (mon->current_item_id == ITEM_LEFTOVERS &&
                (mon->volatile_flags & MON_PERM_FAINTED) == 0u) {
                memset(&h[n], 0, sizeof(h[n]));
                h[n].order = 5u; h[n].sub_order = 4u; h[n].kind = 7u;
                h[n].speed = speed_cache[side][slot];
                h[n].side = (int8_t)side; h[n].slot = (int8_t)ti; n++;
            }
            /* ability onResidual：Speed Boost（onResidualOrder 28 / subOrder 2；
             * activeTurns != 0 → boost spe+1） */
            if (mon_effective_ability(s, mon) == ABILITY_SPEEDBOOST &&
                !mon_ability_ignored(s, mon) &&
                (mon->volatile_flags & MON_PERM_FAINTED) == 0u) {
                memset(&h[n], 0, sizeof(h[n]));
                h[n].order = 28u; h[n].sub_order = 2u; h[n].kind = 8u;
                h[n].speed = speed_cache[side][slot];
                h[n].side = (int8_t)side; h[n].slot = (int8_t)ti; n++;
            }
            if ((mon->volatile_flags & VOL_INGRAIN) != 0u &&
                (mon->volatile_flags & MON_PERM_FAINTED) == 0u) {
                memset(&h[n], 0, sizeof(h[n]));
                h[n].order = 7u; h[n].sub_order = 2u; h[n].kind = 6u;
                h[n].speed = speed_cache[side][slot];
                h[n].side = (int8_t)side; h[n].slot = (int8_t)ti; n++;
            }
            /* terrain 之 per-mon onResidual（bubble handler，end=null → 不倒數）：
             * grassy terrain → grounded 受方 heal(baseMaxhp/16)（order 5 / sub 2） */
            if (s->field.terrain == TERRAIN_GRASSY && mon_grounded(s, &s->mons[side][ti])) {
                memset(&h[n], 0, sizeof(h[n]));
                h[n].order = 5u; h[n].sub_order = 2u; h[n].kind = 6u;
                h[n].speed = speed_cache[side][slot];
                h[n].side = (int8_t)side; h[n].slot = (int8_t)ti; n++;
            }
        }
    }

    /* speedSort(handlers)：comparePriority + 平局洗牌（PRNG 消耗） */
    {
        int sorted = 0;
        while (sorted + 1 < n) {
            int next_idx[RES_HANDLER_MAX];
            int nidx = 1;
            next_idx[0] = sorted;
            for (int i = sorted + 1; i < n; i++) {
                const int delta = res_compare(&h[next_idx[0]], &h[i]);
                if (delta < 0) continue;
                if (delta > 0) { nidx = 1; next_idx[0] = i; }
                else next_idx[nidx++] = i;
            }
            for (int k = 0; k < nidx; k++) {
                if (next_idx[k] != sorted + k) {
                    ResHandler tmp = h[sorted + k];
                    h[sorted + k] = h[next_idx[k]];
                    h[next_idx[k]] = tmp;
                }
            }
            if (nidx > 1) {
                /* Fischer-Yates 洗牌（與 pr_shuffle_actions 相同結構） */
                int start = sorted, end = sorted + nidx;
                while (start < end - 1) {
                    uint32_t next_index = pr_random_from(s, (uint32_t)start, (uint32_t)end);
                    if ((uint32_t)start != next_index) {
                        ResHandler tmp = h[start];
                        h[start] = h[next_index];
                        h[next_index] = tmp;
                    }
                    start++;
                }
            }
            sorted += nidx;
        }
    }

    for (int i = 0; i < n; i++) {
        const ResHandler* rh = &h[i];
        if (rh->kind <= 2u) {
            /* 狀態 handler：holder 瀕死 → skip（無倒數、無傷害） */
            MonState* mon = &s->mons[rh->side][rh->slot];
            if ((mon->volatile_flags & MON_PERM_FAINTED) != 0u) continue;
            /* 複驗員 B7：Magic Guard onDamage 對非直接傷害免疫——brn/psn/tox
             * 回合末傷害一併攔（與沙暴路徑同語意；damage() 內 runEvent('Damage')
             * → onDamage false）。tox 之 stage++ 於 damage 前置，仍照做。 */
            const int mguard = (mon_effective_ability(s, mon) == ABILITY_MAGICGUARD);
            switch (rh->kind) {
            case 0u:   /* psn 1/8 */
                if (!mguard) residual_direct_damage(s, db, rh->side, rh->slot, s->mons[rh->side][rh->slot].max_hp / 8u, (const int32_t (*)[2])speed_cache, q);
                break;
            case 1u:   /* brn 1/16 */
                if (!mguard) residual_direct_damage(s, db, rh->side, rh->slot, s->mons[rh->side][rh->slot].max_hp / 16u, (const int32_t (*)[2])speed_cache, q);
                break;
            case 2u: {   /* tox：stage++ 後 clamp(maxhp/16,1) × stage */
                MonState* tm = &s->mons[rh->side][rh->slot];
                int stage = (int)(tm->status & STATUS_SLEEP_TURNS_MASK);
                if (stage < 15) stage++;   /* conditions.js tox cap 15（複驗 N2） */
                tm->status = (uint8_t)((tm->status & ~STATUS_SLEEP_TURNS_MASK) | (uint8_t)stage);
                if (!mguard) {
                    const uint32_t per = (tm->max_hp / 16u) < 1u ? 1u : (tm->max_hp / 16u);
                    residual_direct_damage(s, db, rh->side, rh->slot, per * (uint32_t)stage, (const int32_t (*)[2])speed_cache, q);
                }
                break;
            }
            default: break;
            }
            continue;
        }
        if (rh->kind == 3u) {
            MonState* mon = &s->mons[rh->side][rh->slot];
            if ((mon->volatile_flags & MON_PERM_FAINTED) != 0u) continue;
            if ((rh->vbit & VOL_PROTECT_FAMILY) != 0u) {
                /* 守住家族 volatile（duration 1）→ 結束移除 */
                mon->volatile_flags &= ~rh->vbit;
            } else if (rh->vbit != 0u) {
                /* endure/followme/ragepowder/flinch（duration 1）→ 結束移除 */
                mon->volatile_flags &= ~rh->vbit;
            } else {
                /* stall（duration 2）：回合末 -1；歸 0 → counter 歸零 */
                uint8_t turns = (uint8_t)(mon->vol.protect_streak >> 4);
                turns--;
                if (turns == 0u) {
                    mon->vol.protect_streak = 0u;
                } else {
                    mon->vol.protect_streak =
                        (uint8_t)((mon->vol.protect_streak & 0x07u) | (turns << 4));
                }
            }
            continue;
        }
        if (rh->kind == 9u) {
            /* Ally Switch volatile duration 2：使用當回合清 FRESH（2→1），
             * 下一回合清 ACTIVE 與 counter（1→0，結束）。 */
            MonState* am = &s->mons[rh->side][rh->slot];
            if ((am->volatile_flags & MON_PERM_FAINTED) != 0u) continue;
            if ((am->volatile_flags & VOL_ALLY_SWITCH) == 0u) continue;
            if ((am->volatile_flags & VOL_ALLY_SWITCH_FRESH) != 0u) {
                am->volatile_flags &= ~VOL_ALLY_SWITCH_FRESH;
            } else {
                am->volatile_flags &= ~VOL_ALLY_SWITCH;
                am->vol.thrash_charge_info &= (uint8_t)0x1Fu;
            }
            continue;
        }
        if (rh->kind == 10u || rh->kind == 11u || rh->kind == 12u) {
            /* C2 volatile durations：先 duration--（0 → onEnd 清除、callback
             * 不跑），Encore 於非 0 時跑 onResidual PP early-termination。 */
            MonState* tm = &s->mons[rh->side][rh->slot];
            if ((tm->volatile_flags & MON_PERM_FAINTED) != 0u) continue;
            if (rh->kind == 10u) {
                if (tm->vol.taunt_turns > 0u) tm->vol.taunt_turns--;
                if (tm->vol.taunt_turns == 0u) tm->volatile_flags &= ~VOL_TAUNT;
            } else if (rh->kind == 11u) {
                uint8_t info = tm->vol.encore_info;
                uint8_t turns = (uint8_t)(info & 0x07u);
                if (turns > 0u) turns--;
                if (turns == 0u) {
                    tm->volatile_flags &= ~VOL_ENCORE;
                    tm->vol.encore_info = 0u;
                } else {
                    tm->vol.encore_info =
                        (uint8_t)(turns | (uint8_t)(info & 0x30u));
                    const int eslot = (int)((info >> 4) & 0x03u);
                    const uint16_t emid = mon_move_id(tm, eslot);
                    if (emid == 0u || tm->pp[eslot] == 0u) {
                        tm->volatile_flags &= ~VOL_ENCORE;
                        tm->vol.encore_info = 0u;
                    }
                }
            } else {
                uint8_t info = tm->vol.disable_info;
                uint8_t turns = (uint8_t)(info & 0x07u);
                if (turns > 0u) turns--;
                if (turns == 0u) {
                    tm->volatile_flags &= ~VOL_DISABLE;
                    tm->vol.disable_info = 0u;
                } else {
                    tm->vol.disable_info =
                        (uint8_t)(turns | (uint8_t)(info & 0x30u));
                }
            }
            continue;
        }
        if (rh->kind == 4u) {
            SideState* sd = &s->sides[rh->side];
            uint8_t* field_ptr = NULL;
            switch (rh->scond) {
            case 0u: field_ptr = &sd->tailwind_turns; break;
            case 1u: field_ptr = &sd->reflect_turns; break;
            case 2u: field_ptr = &sd->light_screen_turns; break;
            case 3u: field_ptr = &sd->aurora_veil_turns; break;
            case 4u: field_ptr = &sd->safeguard_turns; break;
            case 5u: field_ptr = &sd->mist_turns; break;
            default: break;
            }
            if (field_ptr && *field_ptr > 0u) {
                (*field_ptr)--;
            }
            continue;
        }
        if (rh->kind == 5u) {
            /* field handler：duration-- → 0 → 結束（callback 不跑）；否則 callback：
             * weather（scond 1）→ onFieldResidual → eachEvent('Weather')：
             * sandstorm 對非 Rock/Ground/Steel 之場上個體 damage(baseMaxhp/16)
             * （speed desc，平局洗牌；免疫者 spreadDamage 0 傷害、無骰）。 */
            if (rh->scond == 1u) {
                if (s->field.weather_turns > 0u) s->field.weather_turns--;
                if (s->field.weather_turns == 0u) {
                    /* clearWeather → FieldEnd + eachEvent('WeatherChange')
                     * （平局洗牌耗 PRNG；複驗員 B4） */
                    s->field.weather = WEATHER_NONE;
                    run_weather_change_event(s, (const int32_t (*)[2])speed_cache);
                } else if ((s->field.weather == WEATHER_SANDSTORM ||
                            s->field.weather == WEATHER_SNOW) &&
                           field_effective_weather(s) != s->field.weather) {
                    /* C1c verifier B3：conditions.ts sandstorm/snowscape
                     * onFieldResidual 先判 field.isWeather（effectiveWeather）
                     * 才 eachEvent('Weather')；Cloud Nine/Air Lock 下整個
                     * speedSort(Weather) + gen≥7 Update 皆跳過。 */
                } else {
                    /* onFieldResidual：eachEvent('Weather')——speedSort(actives)
                     * （平局洗牌耗 PRNG，所有天氣皆然）→ 逐 active 跑 weather
                     * handler（sandstorm 對非 Rock/Ground/Steel 及非免疫特性
                     * damage(baseMaxhp/16)）→ gen≥7 eachEvent('Update') 再排序
                     * （複驗員 B4）。 */
                    /* eachEvent('Weather') 之 speedSort：handler = 場上個體
                     * （holder=mon），Selection Sort + 平局洗牌 */
                    WeatherHandler wh[SIDE_COUNT * 2];
                    int wn = 0;
                    for (int wside = 0; wside < SIDE_COUNT; wside++) {
                        for (int wslot = 0; wslot < 2; wslot++) {
                            const int8_t ti = s->active_slots[wside][wslot];
                            if (ti < 0) continue;
                            /* eachEvent('Weather') 用 getAllActive() 排除 fainted */
                            if ((s->mons[wside][ti].volatile_flags & MON_PERM_FAINTED) != 0u) continue;
                            wh[wn].side = (int8_t)wside;
                            wh[wn].slot = (int8_t)ti;
                            wh[wn].speed = speed_cache[wside][wslot];
                            wn++;
                        }
                    }
                    /* speedSort(handlers)：Selection Sort + 平局洗牌 */
                    int wsorted = 0;
                    while (wsorted + 1 < wn) {
                        int wnext[SIDE_COUNT * 2];
                        int wnidx = 1;
                        wnext[0] = wsorted;
                        for (int i = wsorted + 1; i < wn; i++) {
                            const int delta = (wh[wnext[0]].speed > wh[i].speed) ? -1 :
                                (wh[wnext[0]].speed < wh[i].speed) ? 1 : 0;
                            if (delta < 0) continue;
                            if (delta > 0) { wnidx = 1; wnext[0] = i; }
                            else wnext[wnidx++] = i;
                        }
                        for (int k = 0; k < wnidx; k++) {
                            if (wnext[k] != wsorted + k) {
                                const WeatherHandler tmp = wh[wsorted + k];
                                wh[wsorted + k] = wh[wnext[k]];
                                wh[wnext[k]] = tmp;
                            }
                        }
                        if (wnidx > 1) {
                            int ws = wsorted, we = wsorted + wnidx;
                            while (ws < we - 1) {
                                uint32_t nx = pr_random_from(s, (uint32_t)ws, (uint32_t)we);
                                if ((uint32_t)ws != nx) {
                                    const WeatherHandler tmp = wh[ws];
                                    wh[ws] = wh[nx];
                                    wh[nx] = tmp;
                                }
                                ws++;
                            }
                        }
                        wsorted += wnidx;
                    }
                    for (int i = 0; i < wn; i++) {
                        MonState* tm = &s->mons[wh[i].side][wh[i].slot];
                        if (tm->hp == 0u) continue;
                        /* sandstorm：runStatusImmunity('sandstorm')——型別
                         * （Rock/Ground/Steel）+ 特性 onImmunity（Sand Rush/
                         * Sand Veil/Overcoat——複驗員 B6）；Magic Guard
                         * onDamage 非直接傷害免疫 */
                        if (s->field.weather == WEATHER_SANDSTORM &&
                            field_effective_weather(s) == WEATHER_SANDSTORM) {
                            if (mon_has_type(tm, TYPE_ROCK) || mon_has_type(tm, TYPE_GROUND) ||
                                mon_has_type(tm, TYPE_STEEL)) {
                                continue;
                            }
                            if (mon_effective_ability(s, tm) == ABILITY_SANDRUSH ||
                                mon_effective_ability(s, tm) == ABILITY_SANDVEIL ||
                                mon_effective_ability(s, tm) == ABILITY_SANDFORCE ||
                                mon_effective_ability(s, tm) == ABILITY_OVERCOAT ||
                                mon_effective_ability(s, tm) == ABILITY_MAGICGUARD) {
                                continue;
                            }
                            residual_direct_damage(s, db, wh[i].side, wh[i].slot, tm->max_hp / 16u, (const int32_t (*)[2])speed_cache, q);
                        }
                    }
                    /* gen≥7：eachEvent('Weather') 後再 eachEvent('Update') 一次
                     * （第二次平局洗牌耗 PRNG＋onUpdate；複驗員 B4） */
                    run_update_event(s, db, (const int32_t (*)[2])speed_cache, NULL);
                }
            } else if (rh->scond == 0u) {
                if (s->field.trick_room_turns > 0u) s->field.trick_room_turns--;
                if (s->field.trick_room_turns == 0u) { /* 已由 turns 歸零代表結束 */ }
            } else if (rh->scond == 2u) {
                if (s->field.terrain_turns > 0u) s->field.terrain_turns--;
                if (s->field.terrain_turns == 0u) {
                    /* clearTerrain → eachEvent('TerrainChange')（平局洗牌耗
                     * PRNG；複驗員 B4） */
                    s->field.terrain = TERRAIN_NONE;
                    run_terrain_change_event(s, (const int32_t (*)[2])speed_cache);
                }
            } else if (rh->scond == 3u) {
                if (s->field.gravity_turns > 0u) s->field.gravity_turns--;
            }
            continue;
        }
        if (rh->kind == 6u) {
            /* grassy terrain per-mon heal：heal(baseMaxhp/16)（trunc、clamp≥1；
             * 滿血 → healed 0）。無骰。 */
            MonState* tm = &s->mons[rh->side][rh->slot];
            if ((tm->volatile_flags & MON_PERM_FAINTED) != 0u) continue;
            if (tm->hp >= tm->max_hp) continue;
            uint32_t amt = tm->max_hp / 16u;
            if (amt < 1u) amt = 1u;
            uint32_t healed = tm->max_hp - tm->hp;
            if (healed > amt) healed = amt;
            tm->hp = (uint16_t)(tm->hp + (uint16_t)healed);
            continue;
        }
        if (rh->kind == 8u) {
            /* Speed Boost onResidual：pokemon.activeTurns 為真 → boost({spe:1}) */
            MonState* tm = &s->mons[rh->side][rh->slot];
            if ((tm->volatile_flags & MON_PERM_FAINTED) != 0u) continue;
            if (tm->vol.active_turns != 0u &&
                mon_effective_ability(s, tm) == ABILITY_SPEEDBOOST &&
                !mon_ability_ignored(s, tm)) {
                (void)mon_change_boost(s, tm, rh->side, NULL, rh->side, 4, 1);
            }
            continue;
        }
        if (rh->kind == 7u) {
            /* Leftovers item.onResidual：this.heal(baseMaxhp / 16)——
             * heal(): trunc、d<=0 false、滿血 false、clamp maxhp。無骰。 */
            MonState* tm = &s->mons[rh->side][rh->slot];
            if ((tm->volatile_flags & MON_PERM_FAINTED) != 0u) continue;
            if (tm->hp == 0u || tm->hp >= tm->max_hp) continue;
            if (tm->current_item_id != ITEM_LEFTOVERS) continue;
            uint32_t amt = tm->max_hp / 16u;
            if (amt < 1u) amt = 1u;   /* battle.heal：0 < damage <= 1 → 1 */
            uint32_t healed = tm->max_hp - tm->hp;
            if (healed > amt) healed = amt;
            tm->hp = (uint16_t)(tm->hp + (uint16_t)healed);
            continue;
        }
    }
    /* Wide Guard / Quick Guard sideCondition duration 1（vendor moves.ts
     * condition duration: 1）：回合末 residual 清除（於所有行動後、下一次
     * 回合決策前；無 PRNG、不改變既有案例）。 */
    s->sides[0].side_turn_flags = 0u;
    s->sides[1].side_turn_flags = 0u;
}

static void trace_snapshot(const BattleState* s, const TurnQueue* q, TurnTrace* trace) {
    if (!trace || trace->count >= TURN_SNAPSHOT_MAX) return;
    TurnSnapshot* snap = &trace->snap[trace->count++];
    snap->count = q->count;
    memcpy(snap->list, q->list, (size_t)q->count * sizeof(TurnAction));
    gen5_get_words(&s->rng.gen5, snap->rng_words);
}

/* Gen 8+ 動態重排（runAction 尾段，battle.ts 2994-3001）：
 * 下一個 action 為 move/runDynamax 時 → updateSpeed（快取刷新）→
 * 全佇列重算 speed（move 另重算 priority）→ 整佇列 speedSort（平局洗牌耗 PRNG）。 */
static void tail_resort(BattleState* s, TurnQueue* q, const StaticDB* db,
                        int32_t speed_cache[SIDE_COUNT][2]) {
    if (q->count == 0) return;
    if (q->list[0].kind != TA_MOVE) return;  /* 'move' / 'runDynamax'（後者 M4 前） */
    /* getActionSpeed 重算：champions getTarget 對 spread 目標之
     * validTargetLoc 恆 false → 每個佇列中 spread move 各擲 1 randomFoe 骰；
     * foeSide 同（M3d-2 批六三——getRandomTarget 落 randomFoe；self/all/
     * allySide/allyTeam 回自身無骰——battle.js:2211→getTarget）。 */
    for (int i = 0; i < q->count; i++) {
        const TurnAction* ra = &q->list[i];
        if (ra->kind != TA_MOVE || ra->side < 0) continue;
        const MoveEntry* rmv = staticdb_get_move(db, ra->move_id);
        if (rmv && (rmv->target == TARGET_ALL_ADJACENT ||
                    rmv->target == TARGET_ALL_ADJACENT_FOES ||
                    rmv->target == TARGET_FOE_SIDE)) {
            int alive_foes = 0;
            for (int fslot = 0; fslot < 2; fslot++) {
                const int8_t fti = s->active_slots[1 - ra->side][fslot];
                if (fti >= 0 && s->mons[1 - ra->side][fti].hp != 0u &&
                    !commander_has_commanding(&s->mons[1 - ra->side][fti])) {
                    alive_foes++;
                }
            }
            if (alive_foes > 0) {
                (void)gen5_random(&s->rng.gen5, (uint32_t)alive_foes);
            }
        } else if (ra->target_side != 0xFFu &&
                   ra->target_side == (uint8_t)(1 - ra->side)) {
            /* C4 B4：顯式敵方目標為 commanding → getActionSpeed getTarget
             * 在動態重排時再抽一次 filtered foes sample（不改 target）。 */
            const int ts = (int)ra->target_slot;
            const int8_t tti = (ts >= 0 && ts < 2)
                ? s->active_slots[1 - ra->side][ts] : -1;
            if (tti >= 0 &&
                commander_has_commanding(&s->mons[1 - ra->side][tti])) {
                int nf = 0;
                for (int fslot = 0; fslot < 2; fslot++) {
                    const int8_t fti = s->active_slots[1 - ra->side][fslot];
                    if (fti >= 0 && s->mons[1 - ra->side][fti].hp != 0u &&
                        !(s->mons[1 - ra->side][fti].volatile_flags &
                          (MON_PERM_FAINTED | VOL_COMMANDER_ACTIVE))) {
                        nf++;
                    }
                }
                if (nf > 0) {
                    (void)gen5_random(&s->rng.gen5, (uint32_t)nf);
                }
            }
        }
    }
    update_speed_cache(s, speed_cache, db);  /* this.updateSpeed() */
    for (int i = 0; i < q->count; i++) {
        TurnAction* a = &q->list[i];
        if (a->side < 0) continue;   /* 全場 action：speed 恆 1 */
        if (a->kind == TA_MOVE) {
            const MonState* mon = &s->mons[a->side][a->team_idx];
            const MoveEntry* mv = staticdb_get_move(db, a->move_id);
            a->priority_x10 = (int16_t)(resolve_priority_x10(s, mon, mv) + a->frac_x10);
        }
        /* getActionSpeed 以個體自身狀態重算（含已換出場之個體）。
         * 註：TA_SWITCH 之 team_idx 為換入者——Showdown 此處重算的是
         * action.pokemon（換出者）之速度；M3a 路徑不可達（switch order 103 恆先
         * 於 move 200 且僅 nextAction 為 move 時重排），M3b 引入 forced switch
         * （phazing/U-turn）時須改存換出者索引。 */
        a->speed = mon_calc_speed(s, &s->mons[a->side][a->team_idx], a->side, db);
    }
    turn_speed_sort(q, s);
}

int turn_step(BattleState* s, const JointChoice* choice, const StaticDB* db, TurnTrace* trace) {
    if (s->phase != PHASE_TURN_ACTION) return -1;
    if (s->game_over) return -2;

    /* champions fakeout / nopp choice 驗證（M3d-1/2；Oracle 四層實測）：
     * 「選不了」作用層＝request 端 moveSlot.disabled——fakeout 由
     * onDisableMove 標記（active_move_actions ≠ 0）、**pp 歸 0 之招亦然**
     * （getMoveRequestData 對 pp=0 之招 disabled:true，實測 choice.error
     * = "Can't move: ... is disabled"、choose 回 false）→ 硬送非法 choice
     * 由 server 驗證層拒 → turnLoop 不啟動 → **整回合 no-op**。
     * exec_move_damage 之 nopp 早退因此為 defensive 路徑（request 擋不到
     * 的繞過輸入），如 frz t==0 分支。 */
    for (int side = 0; side < SIDE_COUNT; side++) {
        for (int slot = 0; slot < 2; slot++) {
            const JointAction* ja = &choice->act[side][slot];
            /* 複驗 N1（M4-a sim_step 對外直通後升級）：界檢須先於索引讀取
             * ——move_slot>=4 於此處先跳過，下方清洗迴圈隨後將其歸零為
             * JOINT_NONE；合法輸入行為完全不變（既有 12467/7217 案例）。 */
            if (ja->kind == JOINT_SWITCH) {
                const int8_t sti = s->active_slots[side][slot];
                if (sti >= 0 && ja->switch_team_idx < TEAM_SIZE &&
                    (s->mons[side][sti].volatile_flags & VOL_TRAPPED) != 0u) {
                    return -3;   /* trapped（Ingrain 等）：request 端無合法換人 */
                }
                continue;
            }
            if (ja->kind != JOINT_MOVE || ja->move_slot >= MOVE_SLOTS) continue;
            const int8_t ti = s->active_slots[side][slot];
            if (ti < 0) continue;
            const MonState* mon = &s->mons[side][ti];
            if ((mon_move_id(mon, ja->move_slot) == MOVE_FAKEOUT &&
                 mon->vol.active_move_actions != 0u) ||
                mon->pp[ja->move_slot] == 0u) {
                return -3;   /* choice 無效：回合不執行（狀態完全不動） */
            }
            const uint16_t jmid = mon_move_id(mon, ja->move_slot);
            const MoveEntry* jmv = staticdb_get_move(db, jmid);
            /* Gravity onDisableMove：gravity flag 招式在 request 端 disabled
             * → 硬送非法 choice 同 no-op。 */
            if (s->field.gravity_turns > 0u) {
                if (jmv && (jmv->effect_flags & MOVE_FLAG_GRAVITY) != 0u) {
                    return -3;
                }
            }
            /* C2 request-level move disabling（Encore/Disable/Taunt onDisableMove）。 */
            if ((mon->volatile_flags & VOL_ENCORE) != 0u) {
                const int es = (int)((mon->vol.encore_info >> 4) & 0x03u);
                const uint16_t eid = mon_move_id(mon, es);
                if (eid != 0u && jmid != eid) return -3;
            }
            if ((mon->volatile_flags & VOL_DISABLE) != 0u) {
                const int ds = (int)((mon->vol.disable_info >> 4) & 0x03u);
                const uint16_t did = mon_move_id(mon, ds);
                if (did != 0u && jmid == did) return -3;
            }
            if (((mon->volatile_flags & VOL_TAUNT) != 0u ||
                 mon->vol.taunt_turns != 0u) && jmv &&
                jmv->category == CATEGORY_STATUS && jmid != MOVE_MEFIRST) {
                return -3;
            }
        }
    }

    /* 複驗員 B2：公共 API 索引參數驗證（move_slot/target/switch_team_idx）；
     * 非法 action 視為 JOINT_NONE（跳過建佇列），不得越界存取。 */
    for (int side = 0; side < SIDE_COUNT; side++) {
        for (int slot = 0; slot < 2; slot++) {
            JointAction* ja = (JointAction*)&choice->act[side][slot];
            if (ja->kind == JOINT_MOVE &&
                (ja->move_slot >= MOVE_SLOTS ||
                 !(ja->target_side == 0xFFu ||
                   (ja->target_side < SIDE_COUNT && ja->target_slot < 2)))) {
                memset(ja, 0, sizeof(*ja));
            } else if (ja->kind == JOINT_SWITCH && ja->switch_team_idx >= TEAM_SIZE) {
                memset(ja, 0, sizeof(*ja));
            }
        }
    }

    TurnQueue q;
    q.count = 0;

    /* --- commitChoices/turnLoop 建構：beforeTurn → 各邊行動 → sort → residual --- */
    TurnAction a;
    memset(&a, 0, sizeof(a));
    a.kind = TA_BEFORE_TURN;
    a.order = TA_ORDER_BEFORE_TURN;
    a.speed = 1;
    a.side = -1;
    a.slot = -1;
    a.team_idx = -1;
    queue_push(&q, &a);

    for (int side = 0; side < SIDE_COUNT; side++) {
        for (int slot = 0; slot < 2; slot++) {
            const JointAction* ja = &choice->act[side][slot];
            const int8_t ti = s->active_slots[side][slot];
            if (ja->kind == JOINT_NONE || ti < 0) continue;
            MonState* mon = &s->mons[side][ti];
            if (ja->kind == JOINT_MOVE) {
                const uint16_t mv_id = mon_move_id(mon, ja->move_slot);
                const MoveEntry* mv = staticdb_get_move(db, mv_id);
                if (!mv) continue;
                if (ja->mega != 0u) {
                    memset(&a, 0, sizeof(a));
                    a.kind = TA_MEGA;
                    a.order = TA_ORDER_MEGA;
                    a.speed = mon_effective_speed(s, side, slot, db);
                    a.side = (int8_t)side;
                    a.slot = (int8_t)slot;
                    a.team_idx = ti;
                    queue_push(&q, &a);
                }
                if (ja->tera != 0u && (mon->volatile_flags & MON_PERM_TERA) == 0u) {
                    memset(&a, 0, sizeof(a));
                    a.kind = TA_TERA;
                    a.order = TA_ORDER_TERA;
                    a.speed = mon_effective_speed(s, side, slot, db);
                    a.side = (int8_t)side;
                    a.slot = (int8_t)slot;
                    a.team_idx = ti;
                    queue_push(&q, &a);
                }
                memset(&a, 0, sizeof(a));
                a.kind = TA_MOVE;
                a.order = TA_ORDER_MOVE;
                a.frac_x10 = (int16_t)resolve_fractional_x10(s, mon, mv);
                a.priority_x10 = (int16_t)(resolve_priority_x10(s, mon, mv) + a.frac_x10);
                a.speed = mon_effective_speed(s, side, slot, db);
                a.side = (int8_t)side;
                a.slot = (int8_t)slot;
                a.team_idx = ti;
                a.move_id = mv_id;
                a.move_slot = ja->move_slot;
                a.target_side = ja->target_side;
                a.target_slot = ja->target_slot;
                /* resolveAction（commit）：getActionSpeed（champions）→ getTarget →
                 * validTargetLoc 對 spread 目標恆 false → getRandomTarget 必擲 1 骰；
                 * targetless（無法在選擇階段指定目標者僅 spread 類）再加 1 骰
                 * （targetLoc pick）。fainted 敵方不列入；全滅 → 無骰。 */
                const int spread_tgt =
                    (mv->target == TARGET_ALL_ADJACENT || mv->target == TARGET_ALL_ADJACENT_FOES);
                if (a.target_side == 0xFFu && mv->target == TARGET_ADJACENT_ALLY) {
                    /* resolveAction getRandomTarget('adjacentAlly')：
                     * adjacentAllies()（doubles = 另一槽存活隊友）→ sample
                     * （長度 n 之 sample **恆消耗** 1 顆 random(n)，即使 n=1）；
                     * 取得合法 targetLoc 後 getActionSpeed 之 getTarget 不再擲骰。 */
                    const int other = 1 - slot;
                    const int8_t ati = s->active_slots[side][other];
                    const int n_adj = (ati >= 0 &&
                        s->mons[side][ati].hp > 0u &&
                        (s->mons[side][ati].volatile_flags &
                         (MON_PERM_FAINTED | VOL_COMMANDER_ACTIVE)) == 0u)
                        ? 1 : 0;
                    if (n_adj > 0) {
                        (void)gen5_random(&s->rng.gen5, (uint32_t)n_adj);
                        a.target_side = (uint8_t)side;
                        a.target_slot = (uint8_t)other;
                    }
                } else if (spread_tgt || (a.target_side == 0xFFu &&
                    mv->target != TARGET_SELF && mv->target != TARGET_ALL &&
                    mv->target != TARGET_ALLY_SIDE && mv->target != TARGET_ALLY_TEAM &&
                    mv->target != TARGET_ADJACENT_ALLY_OR_SELF)) {
                    int foe_slots[2];
                    int alive_foes = 0;
                    for (int fslot = 0; fslot < 2; fslot++) {
                        const int8_t fti = s->active_slots[1 - side][fslot];
                        if (fti < 0) continue;
                        if (s->mons[1 - side][fti].hp == 0u) continue;
                        if (commander_has_commanding(&s->mons[1 - side][fti])) continue;
                        foe_slots[alive_foes++] = fslot;
                    }
                    if (alive_foes > 0) {
                        uint32_t pick;
                        if (a.target_side == 0xFFu) {
                            pick = gen5_random(&s->rng.gen5, (uint32_t)alive_foes);
                            a.target_side = (uint8_t)(1 - side);
                            a.target_slot = (uint8_t)foe_slots[pick];
                        }
                        (void)gen5_random(&s->rng.gen5, (uint32_t)alive_foes);   /* getActionSpeed 之 getTarget */
                    } else if (a.target_side == 0xFFu) {
                        a.target_side = (uint8_t)(1 - side);
                        a.target_slot = 0u;
                    }
                } else if (a.target_side != 0xFFu &&
                           a.target_side == (uint8_t)(1 - side)) {
                    /* C4 B1：champions getTarget 對顯式指向 commanding 敵方目標
                     * → getRandomTarget（filtered foes）；getActionSpeed 於
                     * commit 時先消耗一次 sample；實際 targetLoc 不變（runMove
                     * 會再抽一次並更新目標於 TA_MOVE）。 */
                    const int ts = (int)a.target_slot;
                    const int8_t tti = (ts >= 0 && ts < 2)
                        ? s->active_slots[1 - side][ts] : -1;
                    if (tti >= 0 &&
                        commander_has_commanding(&s->mons[1 - side][tti])) {
                        int nf = 0;
                        for (int fs = 0; fs < 2; fs++) {
                            const int8_t fti = s->active_slots[1 - side][fs];
                            if (fti >= 0 && s->mons[1 - side][fti].hp > 0u &&
                                !(s->mons[1 - side][fti].volatile_flags &
                                  (MON_PERM_FAINTED | VOL_COMMANDER_ACTIVE))) {
                                nf++;
                            }
                        }
                        if (nf > 0) {
                            (void)gen5_random(&s->rng.gen5, (uint32_t)nf);
                        }
                    }
                }
                queue_push(&q, &a);
            } else if (ja->kind == JOINT_SWITCH) {
                memset(&a, 0, sizeof(a));
                a.kind = TA_SWITCH;
                a.order = TA_ORDER_SWITCH;
                a.speed = mon_effective_speed(s, side, slot, db);  /* 換出個體速度 */
                a.side = (int8_t)side;
                a.slot = (int8_t)slot;
                a.team_idx = (int8_t)ja->switch_team_idx;
                queue_push(&q, &a);
            }
        }
    }
    turn_speed_sort(&q, s);

    memset(&a, 0, sizeof(a));
    a.kind = TA_RESIDUAL;
    a.order = TA_ORDER_RESIDUAL;
    a.speed = 1;
    a.side = -1;
    a.slot = -1;
    a.team_idx = -1;
    queue_push(&q, &a);

    /* commitChoices 之 updateSpeed：speed 快取初始化 */
    int32_t speed_cache[SIDE_COUNT][2];
    update_speed_cache(s, speed_cache, db);

    /* 擊倒回合判定（Oracle：擊倒觸發 requestState → turnLoop 提前返回，
     * endTurn 不跑——turn/active_turns 不動；caller battle_replace 換入
     * 後 commit 補跑 endTurn）。以 PERM 旗標總數比對（faint_mon 只增不減；
     * exec_move_damage 內部之 resolve_faints 會先標——計數法會漏）。 */
    int perm_before = 0;
    for (int side = 0; side < SIDE_COUNT; side++) {
        for (int t = 0; t < TEAM_SIZE; t++) {
            if ((s->mons[side][t].volatile_flags & MON_PERM_FAINTED) != 0u) perm_before++;
        }
    }

    /* --- turnLoop 執行迴圈 ---
     * Showdown：while ((action = queue.shift())) runAction(action) —— 快照取
     * 「shift 之後、執行之前」之佇列（校準產生器以 runAction monkey-patch 取樣）。 */
    for (;;) {
        if (q.count == 0) break;
        TurnAction act = q.list[0];
        queue_shift(&q);
        trace_snapshot(s, &q, trace);

        int early_return = 0;
        switch (act.kind) {
        case TA_BEFORE_TURN:
            /* eachEvent('BeforeTurn')：場上個體依（快取）速度排序（平局洗牌耗 PRNG）；
             * C4：commanding.onBeforeTurn → queue.cancelAction(Tatsugiri)。 */
            {
                ActiveRef bt_order[SIDE_COUNT * 2];
                const int btn = collect_sort_actives(s,
                    (const int32_t (*)[2])speed_cache, 0, bt_order);
                for (int bi = 0; bi < btn; bi++) {
                    const int8_t bti =
                        s->active_slots[bt_order[bi].side][bt_order[bi].slot];
                    if (bti < 0) continue;
                    MonState* bmon = &s->mons[bt_order[bi].side][bti];
                    if (commander_has_commanding(bmon)) {
                        commander_cancel_action(&q, bt_order[bi].side,
                                                bt_order[bi].slot, bti);
                    }
                }
            }
            break;
        case TA_MEGA:
            exec_mega(s, &act, db, speed_cache);
            break;
        case TA_TERA:
            exec_tera(s, &act);
            break;
        case TA_SWITCH:
            exec_switch(s, &act, db, &q, speed_cache);
            break;
        case TA_RUN_SWITCH:
            exec_run_switch(s, &act, db, &q, speed_cache);
            break;
        case TA_MOVE: {
            /* case 'move': !isActive / fainted → return false（跳過尾段）。
             * isActive = action 個體仍在原 slot。 */
            const int ti = s->active_slots[act.side][act.slot];
            MonState* mon = &s->mons[act.side][act.team_idx];
            if (ti != act.team_idx || (mon->volatile_flags & MON_PERM_FAINTED) != 0u) {
                early_return = 1;
                break;
            }
            /* runMove 進入即 activeMoveActions++（battle-actions.js:254，含中止）；
             * !isActive/fainted 之路徑不呼叫 runMove → 不 ++（M3d-1）。 */
            if (mon->vol.active_move_actions < 3u) mon->vol.active_move_actions++;
            /* runMove 前段（battle-actions.ts line 312）：runEvent('BeforeMove')
             * 先於 PP 扣除。handler 鏈（priority desc：slp/frz 10 → confusion 3 →
             * par 1；同一持有者多 handler 之平局洗牌於 M3c-1 案例不觸發——
             * slp/frz/par 互斥，confusion×par 併存不入案例）：
             *   - slp（champions）：time--；time<=0 → 痊癒且續行；否則 cant 中止
             *     （sleepUsable 招式 M3c-2）
             *   - frz（champions）：time--；time<=0 → 痊癖續行（無骰）；否則
             *     randomChance(1,4) → 命中痊癒續行、未中 cant 中止
             *   - confusion：time--；time==0 → 移除續行；否則 randomChance(33,100)
             *     → 命中：getConfusionDamage（random(16) 鏡像）自傷後中止；
             *     未中續行
             *   - par（champions 覆寫 1/8）：命中 → cant 中止
             * 中止 = BeforeMove false → MoveAborted → runMove 早退（尾段照常）。 */
            /* runMove 前段（battle-actions.ts）：getTarget（line 260）在 BeforeMove
             * （line 312）之前 —— spread 招式之執行期 getTarget 骰於中止判定前
             * 消耗（複驗員 B7）。 */
            {
                const MoveEntry* mv0 = staticdb_get_move(db, act.move_id);
                if (mv0 == NULL) mv0 = (const MoveEntry*)0;
                /* champions getRandomTarget 過濾 commanding 敵方。 */
                int alive_foes_c = 0;
                int foe_slots_c[2];
                for (int fslot = 0; fslot < 2; fslot++) {
                    const int8_t fti = s->active_slots[1 - act.side][fslot];
                    if (fti >= 0 && s->mons[1 - act.side][fti].hp != 0u &&
                        !commander_has_commanding(&s->mons[1 - act.side][fti])) {
                        foe_slots_c[alive_foes_c++] = fslot;
                    }
                }
                if (mv0 != NULL && (mv0->target == TARGET_ALL_ADJACENT ||
                                    mv0->target == TARGET_ALL_ADJACENT_FOES ||
                                    mv0->target == TARGET_FOE_SIDE)) {
                    /* spread ＋ foeSide：validTargetLoc false → getRandomTarget
                     * 必擲 filtered randomFoe。 */
                    if (alive_foes_c > 0) {
                        (void)gen5_random(&s->rng.gen5, (uint32_t)alive_foes_c);
                    }
                } else if (mv0 != NULL && act.target_side != 0xFFu &&
                           act.target_side == (uint8_t)(1 - act.side)) {
                    /* C4 B1：runMove getTarget 顯式敵方目標為 commanding →
                     * champions retarget getRandomTarget（sample filtered foes）
                     * 並更新目標。 */
                    const int ts = (int)act.target_slot;
                    const int8_t tti = (ts >= 0 && ts < 2)
                        ? s->active_slots[1 - act.side][ts] : -1;
                    if (tti >= 0 &&
                        commander_has_commanding(&s->mons[1 - act.side][tti])) {
                        if (alive_foes_c > 0) {
                            const uint32_t pick = gen5_random(&s->rng.gen5,
                                (uint32_t)alive_foes_c);
                            act.target_side = (uint8_t)(1 - act.side);
                            act.target_slot = (uint8_t)foe_slots_c[pick];
                        } else {
                            act.target_side = (uint8_t)(1 - act.side);
                            act.target_slot = 0u;
                        }
                    }
                }
            }
            /* willAct（battle-queue.ts）：佇列剩餘 move/switch/instaswitch/shift；
             * protect 家族 onPrepareHit 短路用（複驗員 B5）。 */
            int will_act_after = 0;
            for (int qi = 0; qi < q.count; qi++) {
                const uint8_t k = q.list[qi].kind;
                if (k == TA_MOVE || k == TA_SWITCH) { will_act_after = 1; break; }
            }
            {
                int before_move_abort = 0;
                /* replay resync：log 顯示 Ally Switch 成功時，模擬 PRNG 的
                 * sleep/frz/flinch/confusion/par 可能誤判中止；SideState
                 * reserved[0] mode 2/3 僅略過 BeforeMove 中止判定（連帶略過
                 * 回合倒數更新，屬 replay 近似）；PrepareHit 仍消費覆寫。 */
                const int ally_oc =
                    (int)(s->sides[act.side].reserved[0] & 0x03u);
                const int ally_force_ok =
                    (act.move_id == MOVE_ALLYSWITCH) &&
                    (ally_oc == 2 || ally_oc == 3);
                const uint8_t st_bits = mon->status & 0xF8u;
                if (ally_force_ok) {
                    /* skip RNG/status before-move abort checks (replay only) */
                } else if (st_bits == 0u && (mon->status & STATUS_SLEEP_TURNS_MASK) != 0u) {
                    /* slp（無旗標 + 計數>0） */
                    uint8_t t = (uint8_t)(mon->status & STATUS_SLEEP_TURNS_MASK);
                    t--;
                    if (t == 0u) {
                        mon->status = 0u;   /* cureStatus（續行） */
                    } else {
                        mon->status = t;
                        before_move_abort = 1;   /* cant sleep */
                    }
                } else if ((st_bits & STATUS_FRZ) != 0u) {
                    uint8_t t = (uint8_t)(mon->status & STATUS_SLEEP_TURNS_MASK);
                    if (t == 0u) {
                        /* defensive-only（複驗 N1）：status bits 無 time（0x80 純旗標）
                         * ——Showdown 正常 API 到不了（setStatus 必跑 champions
                         * onStart 設 time=3；真實 time 0 不存在）。此分支僅為
                         * 錯誤注入之防禦近似（恆 1/4 骰），**無案例錨定**，
                         * 勿當已測行為宣稱。 */
                        if (pr_random(s, 4u) < 1u) {
                            mon->status = 0u;   /* 1/4 解凍（續行） */
                        } else {
                            before_move_abort = 1;   /* cant freeze */
                        }
                    } else {
                        t--;
                        if (t == 0u) {
                            mon->status = 0u;   /* time 歸零 → 痊癒（無骰） */
                        } else {
                            mon->status = (uint8_t)(STATUS_FRZ | t);
                            if (pr_random(s, 4u) < 1u) {
                                mon->status = 0u;   /* 1/4 解凍（續行） */
                            } else {
                                before_move_abort = 1;   /* cant freeze */
                            }
                        }
                    }
                }
                if (!ally_force_ok) {
                if (!before_move_abort && (mon->volatile_flags & VOL_FLINCH) != 0u) {
                    /* flinch condition onBeforeMove（priority 8）：cant 中止；
                     * volatile 留待 residual 清除（duration 1）；onBeforeMove 內
                     * runEvent('Flinch', pokemon) → Steadfast boost spe+1。 */
                    before_move_abort = 1;
                    if (mon_ability_active(s, mon, ABILITY_STEADFAST)) {
                        (void)mon_change_boost(s, mon, act.side, NULL, act.side, 4, 1);
                    }
                }
                /* C2：Disable onBeforeMove priority 7（move.id == disabled id）。 */
                if (!before_move_abort && (mon->volatile_flags & VOL_DISABLE) != 0u) {
                    const int dslot = (int)((mon->vol.disable_info >> 4) & 0x03u);
                    const uint16_t did = mon_move_id(mon, dslot);
                    if (did != 0u && did == act.move_id) before_move_abort = 1;
                }
                /* Gravity condition onBeforeMove（priority 6；moves.ts:7826）：
                 * flags.gravity 招式不能使用（priority 高於 confusion 3）。 */
                if (!before_move_abort && s->field.gravity_turns > 0u) {
                    const MoveEntry* gmv = staticdb_get_move(db, act.move_id);
                    if (gmv && (gmv->effect_flags & MOVE_FLAG_GRAVITY) != 0u) {
                        before_move_abort = 1;
                    }
                }
                /* C2：Taunt onBeforeMove priority 5（status move，mefirst 除外）。 */
                if (!before_move_abort &&
                    ((mon->volatile_flags & VOL_TAUNT) != 0u ||
                     mon->vol.taunt_turns != 0u)) {
                    const MoveEntry* tmv = staticdb_get_move(db, act.move_id);
                    if (tmv && tmv->category == CATEGORY_STATUS &&
                        tmv->move_id != MOVE_MEFIRST) {
                        before_move_abort = 1;
                    }
                }
                if (!before_move_abort && (mon->volatile_flags & VOL_CONFUSION) != 0u) {
                    uint8_t t = mon->vol.confusion_turns;
                    if (t > 0u) t--;
                    if (t == 0u) {
                        mon->volatile_flags &= ~VOL_CONFUSION;
                        mon->vol.confusion_turns = 0u;
                    } else {
                        mon->vol.confusion_turns = t;
                        if (pr_random(s, 100u) < 33u) {
                            /* 混亂自傷：getConfusionDamage（random(16) 鏡像）+
                             * this.damage(self) 後中止 */
                            DamageInput cdin;
                            build_damage_input(s, mon, act.side, mon, act.side,
                                               staticdb_get_move(db, act.move_id), 0, db, &cdin);
                            uint8_t nat_roll =
                                (uint8_t)(15u - gen5_random(&s->rng.gen5, 16u));
                            int forced_conf = forced_damage_roll_next();
                            const uint16_t cdmg =
                                damage_calc_confusion_roll(
                                    &cdin,
                                    (forced_conf >= 0)
                                        ? (uint8_t)forced_conf : nat_roll);
                            uint32_t cd = cdmg;
                            if (cd < 1u) cd = 1u;
                            if (cd > mon->hp) cd = mon->hp;
                            mon->hp = (uint16_t)(mon->hp - (uint16_t)cd);
                            if (mon->hp == 0u) {
                                faint_mon(s, act.side, act.team_idx, db,
                                          (const int32_t (*)[2])speed_cache, &q);
                            }
                            before_move_abort = 1;
                        }
                    }
                }
                if (!before_move_abort && (mon->status & STATUS_PAR) != 0u) {
                    if (pr_random(s, 8u) < 1u) before_move_abort = 1;   /* 完全麻痹（1/8） */
                }
                }
                if (before_move_abort) break;   /* 中止 → 尾段照常 */
            }
            exec_move_damage(s, &act, db, speed_cache, will_act_after, &q);
            break;
        }
        case TA_RESIDUAL:
            /* case 'residual'：updateSpeed → fieldEvent('Residual')
             * （handler 排序/倒數/殘留傷害；詳細見 residual_step） */
            update_speed_cache(s, speed_cache, db);
            residual_step(s, db, (const int32_t (*)[2])speed_cache, &q);
            break;
        default:
            break;
        }

        if (early_return) continue;  /* 不跑尾段（runAction 直接 return false） */

        /* --- runAction 尾段（Gen 9 路徑）--- */
        /* phazing / switchFlag / EmergencyExit：M3b stub */
        resolve_faints(s, db, (const int32_t (*)[2])speed_cache, &q);   /* 基礎版（擊倒替換＝battle_replace） */
        if (s->game_over) {
            /* battle.js:2377-2379：resolveFaints → checkWin → ended →
             * runAction 直接 return true；turnLoop `if (ended) return`
             * ——後續 action（含已排之 move）/residual/endTurn 全不跑
             * （mt_faint_double_replace R3 黃金：僅 2 快照）。 */
            return 0;
        }
        /* gen >= 5：eachEvent('Update')（場上個體速度排序；平局洗牌耗 PRNG＋
         * onUpdate handlers：Sitrus Berry 等） */
        run_update_event(s, db, (const int32_t (*)[2])speed_cache, &q);
        /* gen >= 8 且下一個 action 為 move：動態重排（含 updateSpeed 快取刷新） */
        tail_resort(s, &q, db, speed_cache);
    }

    /* --- turnLoop 尾段：endTurn + midTurn = false ---
     * 擊倒回合之 endTurn 語意（Oracle mt_faint_replace 三回合鐵證）：
     *   - 死者側「有可用備援」→ requestState='switch' → turnLoop 提前返回
     *     → endTurn 延後至 battle_replace 之 commit 補跑（R1：Chansey 死、
     *     Lucario 備援 → turn/turns 凍結）；
     *   - 死者側「無備援」→ 無 switch request → turnLoop 正常收尾 →
     *     endTurn 照跑（R3：Lucario 死、p1 僅剩 Garchomp → turns 照 ++）。 */
    int perm_after = 0;
    for (int side = 0; side < SIDE_COUNT; side++) {
        for (int t = 0; t < TEAM_SIZE; t++) {
            if ((s->mons[side][t].volatile_flags & MON_PERM_FAINTED) != 0u) perm_after++;
        }
    }
    int needs_replace = 0;
    if (perm_after > perm_before) {
        for (int side = 0; side < SIDE_COUNT && !needs_replace; side++) {
            for (int slot = 0; slot < 2 && !needs_replace; slot++) {
                const int8_t ti = s->active_slots[side][slot];
                if (ti < 0) continue;
                if ((s->mons[side][ti].volatile_flags & MON_PERM_FAINTED) == 0u) continue;
                /* 死者側有活備援（未 PERM、不在場）→ 等待 replace */
                for (int t = 0; t < TEAM_SIZE; t++) {
                    if (t == s->active_slots[side][0] || t == s->active_slots[side][1]) continue;
                    const MonState* bench = &s->mons[side][t];
                    if (bench->hp > 0u && (bench->volatile_flags & MON_PERM_FAINTED) == 0u) {
                        needs_replace = 1;
                        break;
                    }
                }
            }
        }
    }
    if (!needs_replace) {
        s->turn++;
        for (int side = 0; side < SIDE_COUNT; side++) {
            for (int slot = 0; slot < 2; slot++) {
                const int8_t ti = s->active_slots[side][slot];
                if (ti < 0) continue;
                MonState* mon = &s->mons[side][ti];
                if ((mon->volatile_flags & MON_PERM_FAINTED) != 0u) continue;
                mon->vol.active_turns++;
            }
        }
    }
    return 0;
}
