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
/* 回合執行                                                                    */
/* ------------------------------------------------------------------------- */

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
            /* runMove（M3a 子集，PRNG 消耗序列與 Showdown 一致）：
             * 1) 異常狀態 onBeforeMove：par → randomChance(1,8)
             *    （champions conditions.ts 覆寫 par：1/8，非主線 1/4；
             *    random(8)），命中則完全麻痹、招式中止（僅尾段 Update）；
             *    slp/frz 屬 M3b/M3c。
             * 2) champions hitStepMoveHitLoop 之 eachEvent('Update') ×2
             *    （場上個體速度排序，平局洗牌耗 PRNG；單擊招式固定 2 次，
             *    多段招式屬 M3b）。 */
            if (mon->status & STATUS_PAR) {
                if (pr_random(s, 8u) < 1u) break;   /* 完全麻痹（1/8） */
            }
            each_event_actives_sort(s, (const int32_t (*)[2])speed_cache);
            each_event_actives_sort(s, (const int32_t (*)[2])speed_cache);
            /* 傷害/命中/PP 消耗/附加效果：M3b/M3c */
            break;
        }
        case TA_RESIDUAL:
            /* case 'residual'：updateSpeed（快取刷新，無 PRNG）；效果 M3c */
            update_speed_cache(s, speed_cache, db);
            break;
        default:
            break;
        }

        if (early_return) continue;  /* 不跑尾段（runAction 直接 return false） */

        /* --- runAction 尾段（Gen 9 路徑）--- */
        /* phazing / resolveFaints / switchFlag / EmergencyExit：M3a stub */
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
