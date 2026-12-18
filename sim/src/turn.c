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
#include <string.h>

/* ------------------------------------------------------------------------- */
/* PRNG（Gen5 LCG；s->rng.gen5）                                              */
/* ------------------------------------------------------------------------- */

static uint32_t pr_random(BattleState* s, uint32_t n) {
    return gen5_random(&s->rng.gen5, n);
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

/* ModifyPriority（runEvent 層）：回傳 x10 整數。 */
static int32_t resolve_priority_x10(const BattleState* s, const MonState* mon,
                                    const MoveEntry* mv) {
    (void)s;
    /* priority = 基礎招式表值（battle.ts getActionSpeed 註解：取表值避免重複疊加）。 */
    int32_t prio = (int32_t)mv->priority * 10;
    /* ability ModifyPriority（subOrder 7；M3a 子集）：
     * Prankster：變化技 +1；Gale Wings：HP 全滿且飛行系招式 +1。 */
    if (mon->current_ability_id == ABILITY_PRANKSTER &&
        mv->category == CATEGORY_STATUS) {
        prio += 10;
    } else if (mon->current_ability_id == ABILITY_GALEWINGS &&
               mon->hp == mon->max_hp && mv->type == TYPE_FLYING) {
        prio += 10;
    }
    /* move-level singleEvent（Grassy Glide 等）：M3b 補。 */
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
    const uint16_t abid = mon->current_ability_id;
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

/* Showdown dex.getImmunity 之型別型異常免疫（typechart damageTaken === 3）：
 * brn→Fire、par→Electric（Gen6+）、psn/tox→Poison 或 Steel、frz→Ice；slp 無型別免疫。
 *（abilities.ts 之 onImmunity / Immunity 事件 handler 屬 M3c-2，案例不得使用） */
static int status_type_immune(const MonState* target, uint8_t code) {
    switch (code) {
    case 1: return mon_has_type(target, TYPE_FIRE);
    case 2: return mon_has_type(target, TYPE_ELECTRIC);
    case 3:
    case 4: return mon_has_type(target, TYPE_POISON) || mon_has_type(target, TYPE_STEEL);
    case 6: return mon_has_type(target, TYPE_ICE);
    default: return 0;
    }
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
    return 1;
}

/* battle.boost 單項（getCappedBoost + boostBy）：回傳實際階數變化（0 = 無變化=fail）。
 * idx 依 BOOST_STAT_COUNT（0..6 = atk/def/spa/spd/spe/acc/eva）。 */
static int apply_boost(MonState* mon, int idx, int delta) {
    if (delta == 0) return 0;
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

void mon_init_from_config(MonState* mon, const StaticDB* db) {
    const SpeciesEntry* entry = staticdb_get_species(db, mon->cfg.species_id, mon->cfg.forme_id);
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
    /* pp 上限（champions calculatePP：(pp/5+1)*4）；ID 0（保留槽）pp = 0 */
    for (int i = 0; i < MOVE_SLOTS; i++) {
        const MoveEntry* mv = staticdb_get_move(db, mon->cfg.moves[i]);
        mon->pp[i] = mv ? (uint8_t)(((uint32_t)mv->pp / 5u + 1u) * 4u) : 0u;
    }
    mon->volatile_flags = 0u;
    memset(&mon->vol, 0, sizeof(mon->vol));
    memset(mon->boosts, 0, sizeof(mon->boosts));
    mon->status = 0u;
}

/* ------------------------------------------------------------------------- */
/* 執行（battle-actions.ts 基礎版）                                            */
/* ------------------------------------------------------------------------- */

/* battle.ts eachEvent（BeforeTurn / Update）：先以（快取）速度排序場上個體
 * （b.speed - a.speed；平局 PRNG 洗牌——即使無 handler 也消耗串流），
 * 再逐個體跑 handler（M3a 無 handler）。
 * speed_cache：battle.ts pokemon.speed 快取之 turn_step 局部複本
 * （commitChoices / re-sort 塊 / residual 之 updateSpeed 時刷新）。 */
static void each_event_actives_sort(BattleState* s,
                                    const int32_t speed_cache[SIDE_COUNT][2]) {
    TurnAction actives[SIDE_COUNT * 2];
    int n = 0;
    for (int side = 0; side < SIDE_COUNT; side++) {
        for (int slot = 0; slot < 2; slot++) {
            if (s->active_slots[side][slot] < 0) continue;
            memset(&actives[n], 0, sizeof(actives[n]));
            actives[n].speed = speed_cache[side][slot];
            actives[n].side = (int8_t)side;
            actives[n].slot = (int8_t)slot;
            n++;
        }
    }
    /* speedSort(actives, (a,b) => b.speed - a.speed)：Selection Sort + 洗牌 */
    int sorted = 0;
    while (sorted + 1 < n) {
        int next_idx[SIDE_COUNT * 2];
        int nidx = 1;
        next_idx[0] = sorted;
        for (int i = sorted + 1; i < n; i++) {
            const int32_t wa = actives[next_idx[0]].speed;
            const int32_t wb = actives[i].speed;
            const int delta = (wb > wa) - (wb < wa);   /* 有號比較（Trick Room 下為負值） */
            if (delta < 0) continue;
            if (delta > 0) { nidx = 1; next_idx[0] = i; }
            else next_idx[nidx++] = i;
        }
        for (int k = 0; k < nidx; k++) {
            if (next_idx[k] != sorted + k) {
                TurnAction tmp = actives[sorted + k];
                actives[sorted + k] = actives[next_idx[k]];
                actives[next_idx[k]] = tmp;
            }
        }
        if (nidx > 1) {
            pr_shuffle_actions(s, actives, sorted, sorted + nidx);
        }
        sorted += nidx;
    }
    /* handler 派發：M3a 無 BeforeTurn / Update handler（M3c 補） */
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

static void exec_mega(BattleState* s, const TurnAction* a, const StaticDB* db) {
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
    mon->current_ability_id = mega->abilities[0];
    mon_recalc_stats(mon, mega);
    mon->volatile_flags |= MON_PERM_MEGA;
    s->sides[a->side].team_mechanic_flags |= 2u;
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
         * gen>=5 eachEvent('Update')（場上個體依快取速度排序，平局洗牌耗 PRNG；
         * 此時新個體尚未入場——排序用舊配置）。 */
        each_event_actives_sort(s, (const int32_t (*)[2])speed_cache);
        /* SwitchOut 事件 / End ability+item：M3a 無 handler（stub） */
        /* clearVolatile：boosts 歸零、區段 A+B 旗標清除、計數器清零。 */
        old_mon->volatile_flags &= ~(VOL_MASK_TURN | VOL_MASK_SWITCH);
        memset(&old_mon->vol, 0, sizeof(old_mon->vol));
        memset(old_mon->boosts, 0, sizeof(old_mon->boosts));
    }
    s->active_slots[side][pos] = (int8_t)team_idx;
    MonState* mon = &s->mons[side][team_idx];
    mon->vol.active_turns = 0u;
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
     * 1) 批次吸收佇列頭部連續 runSwitch actions；
     * 2) speedSort(allActive)（Pokemon 比較 = 速度 desc；平局洗牌耗 PRNG，
     *    使用 pokemon.speed 快取）；
     * 3) fieldEvent('SwitchIn')（入場事件：M3a stub，M3c 補）。 */
    (void)a;
    (void)db;
    while (q->count > 0 && q->list[0].kind == TA_RUN_SWITCH) {
        queue_shift(q);
    }
    each_event_actives_sort(s, speed_cache);
}

/* ------------------------------------------------------------------------- */
/* 濒死（M3b 基礎版：標記 + 清掃；後備替換屬 M3d/M4 強制換人階段）              */
/* ------------------------------------------------------------------------- */

static void faint_mon(BattleState* s, int side, int team_idx) {
    MonState* mon = &s->mons[side][team_idx];
    if ((mon->volatile_flags & MON_PERM_FAINTED) != 0u) return;
    mon->hp = 0u;
    mon->volatile_flags |= MON_PERM_FAINTED;
    mon->volatile_flags &= ~(VOL_MASK_TURN | VOL_MASK_SWITCH);
    memset(&mon->vol, 0, sizeof(mon->vol));
    memset(mon->boosts, 0, sizeof(mon->boosts));
    /* Faint 事件 / 后備替換：M3c / M3d-M4 */
}

static void resolve_faints(BattleState* s) {
    for (int side = 0; side < SIDE_COUNT; side++) {
        for (int t = 0; t < TEAM_SIZE; t++) {
            MonState* mon = &s->mons[side][t];
            if (mon->hp == 0u && (mon->volatile_flags & MON_PERM_FAINTED) == 0u) {
                faint_mon(s, side, t);
            }
        }
    }
    /* checkWin（M3b 基礎版：全隊瀕死 → 結束） */
    for (int side = 0; side < SIDE_COUNT; side++) {
        int any = 0;
        for (int t = 0; t < TEAM_SIZE; t++) {
            if ((s->mons[side][t].volatile_flags & MON_PERM_FAINTED) == 0u) { any = 1; break; }
        }
        if (!any) {
            s->game_over = 1u;
            s->winner = (int8_t)(1 - side);
        }
    }
}

/* ------------------------------------------------------------------------- */
/* move 執行（M3b：champions gen 9 命中與傷害管線之子集）                       */
/*   前提（M3b 案例範圍）：無 secondary、無 self-boost、目標非守住/替身、        */
/*   無重導向/semi-invulnerable、無 ability 型吸收免疫、目標無 Pressure。       */
/* ------------------------------------------------------------------------- */

/* 守住家族 volatile 旗標（TryHit 攔截用；VOL_ENDURE 不在此列——不攔截） */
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
    return 1;   /* HitProtect 事件無 handler（M3c-1 案例範圍）→ 必過 */
}

static void exec_move_damage(BattleState* s, const TurnAction* act, const StaticDB* db,
                             int32_t speed_cache[][2]) {
    MonState* attacker = &s->mons[act->side][act->team_idx];
    const MoveEntry* mv = staticdb_get_move(db, act->move_id);
    if (!mv) return;

    /* --- runMove：PP 檢查與扣除 ---
     * useMoveInner 之 DeductPP 事件：Pressure（每個持壓力之目標多扣 1，無骰）。
     * M3b 簡版：僅處理單一目標之 pressure；多重目標/pressure 夾雜 M3c 補。 */
    if (attacker->pp[act->move_slot] == 0u) return;   /* nopp：不進 hitStep */
    attacker->pp[act->move_slot]--;
    attacker->vol.last_move_id = act->move_id;        /* moveUsed */

    /* --- 目標解析（M3b：單一目標或自身）--- */
    int t_side = act->side, t_slot = act->slot, t_team = act->team_idx;
    if (act->target_side != 0xFFu && mv->target != TARGET_SELF) {
        t_side = act->target_side;
        t_slot = act->target_slot;
        t_team = s->active_slots[t_side][t_slot];
        if (t_team < 0) return;                       /* notarget */
    }
    MonState* target = &s->mons[t_side][t_team];

    /* Pressure（useMoveInner 之 DeductPP）：目標持壓力 → extraPP 1（無骰）。
     * 「非自身」以 side 判定（B6 修復：team_idx 為 side 內索引，不可混用）；
     * 引擎 pressure.onDeductPP 豁免 ally。多重 pressure 目標 M3c 補。 */
    if (t_side != act->side && target->current_ability_id == ABILITY_PRESSURE) {
        if (attacker->pp[act->move_slot] > 0u) {
            attacker->pp[act->move_slot]--;
        }
    }

    /* --- PrepareHit（protect 家族之 onPrepareHit → StallMove 事件）---
     * stall volatile 存在時：success = randomChance(1, counter)，counter = 3^n
     * （n = protect_streak bits0..2，上限 6 = counter 729）；失敗 → 刪除 stall
     * （streak 歸零）→ 招式失敗（-fail，無 hitStep）。首用（無 stall）不擲骰。 */
    if (mv->effect_id == MOVE_EFFECT_PROTECT) {
        const int n = attacker->vol.protect_streak & 0x07u;
        if (n > 0) {
            static const uint32_t POW3[7] = {1, 3, 9, 27, 81, 243, 729};
            if (pr_random(s, POW3[n]) != 0u) {
                attacker->vol.protect_streak = 0u;   /* onStallMove fail → delete stall */
                return;   /* PrepareHit false → runMove false（尾段照常） */
            }
        }
    }

    /* --- hitStepTryHitEvent（step 1，先於型別免疫/命中骰）---
     * 守住家族攔截：目標帶守住家族 volatile 且招式不繞過 → 攔截
     * （實測 dist：攔截發生於 hitStepTryHitEvent，目標被過濾 → 後續步驟全跳過；
     * 接觸反制於攔截內無骰結算）。 */
    const uint64_t prot_bits = target->volatile_flags & VOL_PROTECT_FAMILY;
    if (prot_bits != 0u && t_side != act->side) {
        uint8_t variant = 0xFFu;
        if (prot_bits & VOL_PROTECT) variant = 0u;
        else if (prot_bits & VOL_SPIKY_SHIELD) variant = 1u;
        else if (prot_bits & VOL_BANEFUL_BUNKER) variant = 2u;
        else if (prot_bits & VOL_BURNING_BULWARK) variant = 3u;
        else if (prot_bits & VOL_SILK_TRAP) variant = 4u;
        else if (prot_bits & VOL_KINGSSHIELD) variant = 5u;
        if (protect_blocks_move(mv, variant)) {
            /* -activate（無骰）；lockedmove 重置屬 M3c-2 */
            if ((mv->effect_flags & MOVE_FLAG_CONTACT) != 0u &&
                attacker->current_item_id != ITEM_PROTECTIVEPADS) {
                switch (variant) {
                case 1u: {  /* Spiky Shield：damage(attacker.baseMaxhp / 8) */
                    int d = (int)(attacker->max_hp / 8u);
                    if (d < 1) d = 1;
                    if (d > (int)attacker->hp) d = (int)attacker->hp;
                    attacker->hp = (uint16_t)(attacker->hp - (uint16_t)d);
                    if (attacker->hp == 0u) faint_mon(s, act->side, act->team_idx);
                    break;
                }
                case 2u: try_set_status(s, act->side, attacker, 3u, t_side); break;  /* psn */
                case 3u: try_set_status(s, act->side, attacker, 1u, t_side); break;  /* brn */
                case 4u: apply_boost(attacker, 5, -1); break;  /* Silk Trap: spe -1 */
                case 5u: apply_boost(attacker, 0, -1); break;  /* King's Shield: atk -1 */
                default: break;  /* protect：無反制 */
                }
            }
            resolve_faints(s);
            return;   /* 目標被過濾 → runMove false（尾段由 runAction 處理） */
        }
    }

    /* --- hitStepTypeImmunity（runImmunity；status 招式預設 ignoreImmunity）--- */
    DamageInput din;
    build_damage_input(s, attacker, act->side, target, t_side, mv, 0, db, &din);
    const int is_status_move = (mv->category == CATEGORY_STATUS);
    /* hitStepTypeImmunity：status 招式預設 ignoreImmunity=true（跳過型別免疫）；
     * 例外（MOVE_FLAG_STATUS_TYPE_IMMUNE，如 thunderwave ignoreImmunity:false）
     * → 照樣走型別免疫（雷霆波 vs Ground → -immune、無骰）。 */
    const int immune = (!is_status_move ||
                        (mv->effect_flags & MOVE_FLAG_STATUS_TYPE_IMMUNE) != 0u) &&
                       damage_is_immune(&din);
    if (immune) {
        /* -immune：目標被過濾 → targets 空 → hitStepMoveHitLoop 不執行（0 次 Update）*/
        resolve_faints(s);
        return;
    }

    /* --- hitStepAccuracy（每目標；OHKO 特例）--- */
    int acc_true = 0;
    if (mv->target == TARGET_SELF || (mv->target != TARGET_SELF && mv->accuracy == 0u)) {
        acc_true = 1;  /* self-target status 或 accuracy:true → 必中、不擲骰 */
    }
    if (!acc_true) {
        int accuracy = (int)mv->accuracy;
        if (mv->effect_id == 2u) {   /* OHKO：繞過階級修正 */
            accuracy = 30;
            /* Sheer Cold 對非冰系 → 20（M3b 案例僅用 Fissure；Ice 判斷 M3c 補全） */
            if (attacker->cfg.level >= target->cfg.level) {
                accuracy += (int)attacker->cfg.level - (int)target->cfg.level;
            } else {
                resolve_faints(s);
                return;  /* -immune [ohko] */
            }
        } else {
            /* 階級修正：boost = Acc(攻方) - Eva(守方)；ModifyBoost 事件屬 M3c */
            int boost = attacker->boosts[5] - target->boosts[6];
            if (boost > 6) boost = 6;
            if (boost < -6) boost = -6;
            if (boost > 0) {
                accuracy = (int)((uint32_t)accuracy * (3u + (uint32_t)boost) / 3u);
            } else if (boost < 0) {
                accuracy = (int)((uint32_t)accuracy * 3u / (3u - (uint32_t)boost));
            }
        }
        /* Accuracy 事件（M3c stub）；randomChance(acc, 100) = random(100) */
        if (gen5_random(&s->rng.gen5, 100u) >= (uint32_t)accuracy) {
            resolve_faints(s);
            return;   /* miss：目標被過濾 → 0 次迴圈 Update */
        }
    }

    /* --- hitStepMoveHitLoop --- */
    /* 多擊骰：MoveEntry.crit_multihit bits4..7（M1 編碼）
     * 0=1 擊、1..4=固定 2..5、5=固定 ≥6（M3b 案例不用）、6=[2,5] sample(20) */
    int target_hits = 1;
    const int mh_code = (mv->crit_multihit >> 4) & 0x0Fu;
    if (mh_code == 6u) {
        /* sample：35-35-15-15 out of 100 → random(20) → 2×7/3×7/4×3/5×3 */
        static const uint8_t MH_TABLE[20] = {2,2,2,2,2,2,2,3,3,3,3,3,3,3,4,4,4,5,5,5};
        target_hits = MH_TABLE[gen5_random(&s->rng.gen5, 20u)];
    } else if (mh_code >= 1 && mh_code <= 4) {
        target_hits = (int)mh_code + 1;
    }

    const int crit_ratio = (int)(mv->crit_multihit & 0x07u);
    int crit_ratio_c = crit_ratio > 4 ? 4 : crit_ratio;   /* 引擎 clampIntRange(0..4) */
    /* 是否傷害招式：固定傷害（effect_id）或 basePower > 0（動態 BP 招式屬 M3c，
     * getDamage 於 basePower 0 時早退於 crit 塊之前 → status 招式不擲骰） */
    const int fixed_mode = (mv->effect_id == 1u || mv->effect_id == 2u || mv->effect_id >= 100u);
    const int damaging = fixed_mode || mv->base_power > 0u;
    /* willCrit 招式（必中要害；引擎對 willCrit !== undefined 不擲 crit 骰） */
    const int will_crit = (mv->effect_flags & MOVE_FLAG_WILLCRIT) != 0u;

    int total_damage = 0;
    int hits_executed = 0;
    int hit_failed = 0;   /* effect 3 失敗 → damage[i]=false → break（hit===1 早退路徑） */
    for (int hit = 1; hit <= target_hits; hit++) {
        /* 目標 HP=0 → targets.every(!target.hp) → break（引擎判 hp 而非瀕死旗標，
         * resolveFaints 於迴圈後才標記；B4 修復） */
        if (target->hp == 0u) break;

        /* getSpreadDamage → getDamage（每擊重擲）：
         * crit roll（critRatio>0 且非 willCrit → random(24)）先於 randomizer（random(16)）；
         * 固定傷害不擲任何骰；status/0 威力招式早退不擲骰。 */
        uint8_t crit = 0;
        uint8_t roll_idx = 0;
        if (damaging && !fixed_mode && will_crit) {
            crit = 1u;   /* 必定要害、不擲骰 */
        } else if (damaging && !fixed_mode && crit_ratio_c > 0) {
            /* ModifyCritRatio 事件 stub（聚焦等 M3c）；gen 7+ critMult 表 */
            static const uint16_t CRIT_MULT[5] = {0, 24, 8, 2, 1};
            crit = (gen5_random(&s->rng.gen5, CRIT_MULT[crit_ratio_c]) < 1u) ? 1u : 0u;
        }
        if (damaging && !fixed_mode) {
            /* B3：randomizer = tr(base * (100 - r) / 100)，r = random(16)；
             * damage_calc_roll 之 roll_idx 係數 = 85 + roll_idx → roll_idx = 15 - r */
            roll_idx = (uint8_t)(15 - gen5_random(&s->rng.gen5, 16u));
        }
        build_damage_input(s, attacker, act->side, target, t_side, mv, crit, db, &din);
        const int dmg = (damaging || fixed_mode) ? damage_calc_roll(&din, roll_idx) : 0;
        hits_executed++;

        /* spreadDamage：HP 套用（Endure/替身屬 M3c；dmg>0 clamp ≥1）；
         * 實際傷害 = 截到剩餘 HP（spreadDamage 回傳 target.damage() 之值） */
        int applied = 0;
        if (dmg > 0) {
            applied = (dmg < (int)target->hp) ? dmg : (int)target->hp;
            target->hp = (uint16_t)(target->hp - (uint16_t)applied);
            total_damage += applied;   /* B5：反傷基數為實際扣血 */
        }

        /* --- runMoveEffects 附加效果（M3c-1 編碼集；僅變化技）---
         * 逐效果順序對齊引擎：boosts → status → volatileStatus → side/field。
         * effect 3 失敗（type 免疫/Safeguard/已有異常）→ damage[i]=false → break
         * → hit===1 早退（無 per-hit Update、無 loop-end Update）；
         * 其餘效果失敗（階級已滿/已存在）→ didSomething null → 不 break、續跑 Update。 */
        if (!damaging) {
            const uint8_t eid = mv->effect_id;
            if (eid == MOVE_EFFECT_STATUS) {
                if (!try_set_status(s, t_side, target, mv->secondary_arg & 0x07u, act->side)) {
                    hit_failed = 1;
                    break;
                }
            } else if (eid == MOVE_EFFECT_BOOSTS) {
                int b_idx = 0, b_delta = 0;
                boost_arg_decode(mv->secondary_arg, &b_idx, &b_delta);
                apply_boost(target, b_idx, b_delta);
            } else if (eid == MOVE_EFFECT_SELF_BOOSTS) {
                int b_idx = 0, b_delta = 0;
                boost_arg_decode(mv->secondary_arg, &b_idx, &b_delta);
                apply_boost(attacker, b_idx, b_delta);
            } else if (eid == MOVE_EFFECT_PROTECT) {
                const uint8_t variant = mv->secondary_arg & 0x07u;
                const uint64_t vbit =
                    variant == 0u ? VOL_PROTECT :
                    variant == 1u ? VOL_SPIKY_SHIELD :
                    variant == 2u ? VOL_BANEFUL_BUNKER :
                    variant == 3u ? VOL_BURNING_BULWARK :
                    variant == 4u ? VOL_SILK_TRAP : VOL_KINGSSHIELD;
                /* volatileStatus → addVolatile（同回合重複不可達；Safeguard 不擋自身） */
                target->volatile_flags &= ~VOL_PROTECT_FAMILY;
                target->volatile_flags |= vbit;
                /* move.onHit → addVolatile('stall')：onStart(counter=3)/onRestart(*3) */
                {
                    const int n = target->vol.protect_streak & 0x07u;
                    target->vol.protect_streak =
                        (uint8_t)(((n < 6) ? (n + 1) : 6) | (2u << 4));
                }
            } else if (eid == MOVE_EFFECT_SIDE) {
                /* addSideCondition：已存在且無 onSideRestart → fail（無骰） */
                SideState* sd = &s->sides[act->side];
                uint8_t dur = 0u;
                switch (mv->secondary_arg & 0x07u) {
                case 0u: if (sd->tailwind_turns == 0u) { sd->tailwind_turns = 4u; } break;
                case 1u: if (sd->reflect_turns == 0u) { sd->reflect_turns = 5u; } break;
                case 2u: if (sd->light_screen_turns == 0u) { sd->light_screen_turns = 5u; } break;
                case 3u: if (sd->aurora_veil_turns == 0u) { sd->aurora_veil_turns = 5u; } break;
                case 4u: if (sd->safeguard_turns == 0u) { sd->safeguard_turns = 5u; } break;
                case 5u: if (sd->mist_turns == 0u) { sd->mist_turns = 5u; } break;
                default: break;
                }
                (void)dur;
            } else if (eid == MOVE_EFFECT_FIELD) {
                /* addPseudoWeather（trickroom，duration 5；已存在 → fail 無骰） */
                if (s->field.trick_room_turns == 0u) {
                    s->field.trick_room_turns = 5u;
                }
            } else if (eid == MOVE_EFFECT_CONFUSION) {
                /* addVolatile('confusion')：已存在（無 onRestart → fail）、
                 * Safeguard onTryAddVolatile（Move、target !== source）→ fail；
                 * onStart：time = random(2,6) = 2..5 */
                if ((target->volatile_flags & VOL_CONFUSION) == 0u &&
                    !(s->sides[t_side].safeguard_turns > 0u && t_side != act->side)) {
                    target->volatile_flags |= VOL_CONFUSION;
                    target->vol.confusion_turns = (uint8_t)gen5_random_from(&s->rng.gen5, 2u, 6u);
                }
            }
        }

        /* --- secondaries（傷害招式；per hit per target）---
         * secondaries()：每個 secondary 必擲 random(100)（chance 檢查在骰後）；
         * 失敗不產生 damage[i]=false（didSomething null）→ 不 break。
         * M3c-1 編碼：單一 secondary（status 或單項 boost）。
         * flinch 等 unencodable secondary 僅消耗骰（M3c-2 補狀態）。 */
        if (damaging && mv->secondary_chance > 0u) {
            const uint32_t roll = gen5_random(&s->rng.gen5, 100u);
            if ((int)roll < (int)mv->secondary_chance) {
                const uint8_t arg = mv->secondary_arg;
                if ((arg & BOOST_ARG_MARKER) != 0u) {
                    /* 能力階級類（bit3 標記；次招式固定作用於目標） */
                    int b_idx = 0, b_delta = 0;
                    boost_arg_decode((uint8_t)(arg & ~BOOST_ARG_MARKER), &b_idx, &b_delta);
                    if (target->hp != 0u) apply_boost(target, b_idx, b_delta);
                } else if ((arg & 0x07u) != 0u) {
                    /* 狀態碼類：trySetStatus（失敗 → 無事、不 break） */
                    try_set_status(s, t_side, target, (uint8_t)(arg & 0x07u), act->side);
                }
                /* arg == 0：unencodable secondary（如 flinch）——僅消耗骰（M3c-2 補） */
            }
        }

        /* 每擊：damage.some(val => val !== false)（undefined 亦非 false）
         * → inner eachEvent('Update')；M3b 下每執行之擊必觸發 */
        each_event_actives_sort(s, (const int32_t (*)[2])speed_cache);
        if (!attacker->hp) { hit++; break; }   /* 攻擊者自斃（引擎 hit++ 後 break） */
    }
    /* hit===1 早退（line 1037）：無 resolveFaints/反傷/loop-end Update
     * （resolveFaints 由 runAction 尾段照常執行） */
    if (hit_failed) {
        return;
    }
    resolve_faints(s);

    /* 反傷（applyRecoilDamage）：clamp(round(totalDamage * pct / 100), 1) */
    if (total_damage > 0 && (mv->recoil_drain_pct & MOVE_RECOIL_FLAG) != 0u) {
        const int pct = (int)(mv->recoil_drain_pct & 0x7Fu);
        int recoil = (total_damage * pct + 50) / 100;
        if (recoil < 1) recoil = 1;
        if (recoil > (int)attacker->hp) recoil = (int)attacker->hp;
        attacker->hp = (uint16_t)(attacker->hp - (uint16_t)recoil);
        resolve_faints(s);
    }

    /* 迴圈後 eachEvent('Update')：damage.some(!!val || val === 0)
     * —— accounting 後 damage[i] ∈ {0, number}，M3b 下有擊必觸發；
     * （hit===1 全部提前 break 之路徑已於上方 return） */
    if (hits_executed > 0) {
        each_event_actives_sort(s, (const int32_t (*)[2])speed_cache);
    }
    /* afterMoveSecondaryEvent（thawsTarget 等）：M3c-2 */
}

/* ------------------------------------------------------------------------- */
/* 回合執行                                                                    */
/* ------------------------------------------------------------------------- */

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
    uint8_t  kind;       /* 0=psn 1=brn 2=tox 3=mon volatile 4=side 5=field */
    int8_t   side;
    int8_t   slot;
    uint64_t vbit;       /* kind 3：volatile 位元 */
    uint8_t  scond;      /* kind 4：side variant */
} ResHandler;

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

static void residual_direct_damage(BattleState* s, int side, int team_idx, uint32_t amount) {
    /* battle.damage(amount) → spreadDamage clamp≥1 → pokemon.damage trunc */
    MonState* mon = &s->mons[side][team_idx];
    if (mon->hp == 0u) return;
    uint32_t d = amount;
    if (d < 1u) d = 1u;
    if (d > mon->hp) d = mon->hp;
    mon->hp = (uint16_t)(mon->hp - (uint16_t)d);
    if (mon->hp == 0u) faint_mon(s, side, team_idx);
}

static void residual_step(BattleState* s, const int32_t speed_cache[][2]) {
    ResHandler h[16];
    int n = 0;

    /* field pseudoWeather（onFieldResidualOrder 27 / subOrder 1） */
    if (s->field.trick_room_turns > 0u) {
        memset(&h[n], 0, sizeof(h[n]));
        h[n].order = 27u; h[n].sub_order = 1u; h[n].kind = 5u; n++;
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
            const MonState* mon = &s->mons[side][ti];
            /* status handler（onResidual callback；order/subOrder 依 conditions.ts） */
            if (mon->status & STATUS_PSN) {
                memset(&h[n], 0, sizeof(h[n]));
                h[n].order = 9u; h[n].sub_order = 2u; h[n].kind = 0u;
                h[n].speed = speed_cache[side][slot];
                h[n].side = (int8_t)side; h[n].slot = (int8_t)ti; n++;
            }
            if (mon->status & STATUS_TOX) {
                memset(&h[n], 0, sizeof(h[n]));
                h[n].order = 9u; h[n].sub_order = 2u; h[n].kind = 2u;
                h[n].speed = speed_cache[side][slot];
                h[n].side = (int8_t)side; h[n].slot = (int8_t)ti; n++;
            }
            if (mon->status & STATUS_BRN) {
                memset(&h[n], 0, sizeof(h[n]));
                h[n].order = 10u; h[n].sub_order = 2u; h[n].kind = 1u;
                h[n].speed = speed_cache[side][slot];
                h[n].side = (int8_t)side; h[n].slot = (int8_t)ti; n++;
            }
            /* volatile handlers（duration 存在即收集；守住家族 dur 1、stall dur 2；
             * 收集序：守住家族 volatile 先、stall 後（onHit 於 volatileStatus 之後）） */
            if ((mon->volatile_flags & VOL_PROTECT_FAMILY) != 0u) {
                memset(&h[n], 0, sizeof(h[n]));
                h[n].order = 0u; h[n].sub_order = 2u; h[n].kind = 3u;
                h[n].speed = speed_cache[side][slot];
                h[n].side = (int8_t)side; h[n].slot = (int8_t)ti;
                h[n].vbit = mon->volatile_flags & VOL_PROTECT_FAMILY; n++;
            }
            if ((mon->vol.protect_streak >> 4) != 0u) {   /* stall 剩餘回合 > 0 */
                memset(&h[n], 0, sizeof(h[n]));
                h[n].order = 0u; h[n].sub_order = 2u; h[n].kind = 3u;
                h[n].speed = speed_cache[side][slot];
                h[n].side = (int8_t)side; h[n].slot = (int8_t)ti; n++;
            }
        }
    }

    /* speedSort(handlers)：comparePriority + 平局洗牌（PRNG 消耗） */
    {
        int sorted = 0;
        while (sorted + 1 < n) {
            int next_idx[16];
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
            switch (rh->kind) {
            case 0u: residual_direct_damage(s, rh->side, rh->slot, s->mons[rh->side][rh->slot].max_hp / 8u); break;    /* psn 1/8 */
            case 1u: residual_direct_damage(s, rh->side, rh->slot, s->mons[rh->side][rh->slot].max_hp / 16u); break;   /* brn 1/16 */
            case 2u: {   /* tox：stage++ 後 clamp(maxhp/16,1) × stage */
                MonState* tm = &s->mons[rh->side][rh->slot];
                int stage = (int)(tm->status & STATUS_SLEEP_TURNS_MASK);
                if (stage < 7) stage++;
                tm->status = (uint8_t)((tm->status & ~STATUS_SLEEP_TURNS_MASK) | (uint8_t)stage);
                const uint32_t per = (tm->max_hp / 16u) < 1u ? 1u : (tm->max_hp / 16u);
                residual_direct_damage(s, rh->side, rh->slot, per * (uint32_t)stage);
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
            if (s->field.trick_room_turns > 0u) s->field.trick_room_turns--;
            continue;
        }
    }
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
                const uint16_t mv_id = mon->cfg.moves[ja->move_slot];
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
             * handler M3a 無（M3c 補） */
            each_event_actives_sort(s, (const int32_t (*)[2])speed_cache);
            break;
        case TA_MEGA:
            exec_mega(s, &act, db);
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
            {
                int before_move_abort = 0;
                const uint8_t st_bits = mon->status & 0xF8u;
                if (st_bits == 0u && (mon->status & STATUS_SLEEP_TURNS_MASK) != 0u) {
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
                    if (t > 0u) t--;
                    if (t == 0u) {
                        mon->status = 0u;   /* time<=0 → 痊癒（無骰） */
                    } else {
                        mon->status = (uint8_t)(STATUS_FRZ | t);
                        if (pr_random(s, 4u) < 1u) {
                            mon->status = 0u;   /* 1/4 解凍（續行） */
                        } else {
                            before_move_abort = 1;   /* cant freeze */
                        }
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
                            const uint16_t cdmg =
                                damage_calc_confusion_roll(&cdin,
                                                           (uint8_t)(15u - gen5_random(&s->rng.gen5, 16u)));
                            uint32_t cd = cdmg;
                            if (cd < 1u) cd = 1u;
                            if (cd > mon->hp) cd = mon->hp;
                            mon->hp = (uint16_t)(mon->hp - (uint16_t)cd);
                            if (mon->hp == 0u) faint_mon(s, act.side, act.team_idx);
                            before_move_abort = 1;
                        }
                    }
                }
                if (!before_move_abort && (mon->status & STATUS_PAR) != 0u) {
                    if (pr_random(s, 8u) < 1u) before_move_abort = 1;   /* 完全麻痹（1/8） */
                }
                if (before_move_abort) break;   /* 中止 → 尾段照常 */
            }
            exec_move_damage(s, &act, db, speed_cache);
            break;
        }
        case TA_RESIDUAL:
            /* case 'residual'：updateSpeed → fieldEvent('Residual')
             * （handler 排序/倒數/殘留傷害；詳細見 residual_step） */
            update_speed_cache(s, speed_cache, db);
            residual_step(s, (const int32_t (*)[2])speed_cache);
            break;
        default:
            break;
        }

        if (early_return) continue;  /* 不跑尾段（runAction 直接 return false） */

        /* --- runAction 尾段（Gen 9 路徑）--- */
        /* phazing / switchFlag / EmergencyExit：M3b stub */
        resolve_faints(s);   /* resolveFaints 基礎版（後備替換屬 M3d/M4） */
        /* gen >= 5：eachEvent('Update')（場上個體速度排序；平局洗牌耗 PRNG） */
        each_event_actives_sort(s, (const int32_t (*)[2])speed_cache);
        /* gen >= 8 且下一個 action 為 move：動態重排（含 updateSpeed 快取刷新） */
        tail_resort(s, &q, db, speed_cache);
    }

    /* --- turnLoop 尾段：endTurn + midTurn = false --- */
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
    return 0;
}
