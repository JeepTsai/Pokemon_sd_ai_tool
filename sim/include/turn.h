/*
 * turn.h — 回合引擎（M3a）：行動佇列與速度線
 *
 * 行為基準（Oracle）：data/vendor/pokemon-showdown/sim/battle-queue.ts（resolveAction /
 * comparePriority / insertChoice）+ battle.ts（speedSort / getActionSpeed / runAction /
 * commitChoices / turnLoop）+ prng.ts（Gen5RNG 平局洗牌）。
 * 全部 1:1 轉譯，鐵則 #5：與 Oracle 行為整數零誤差。
 *
 * M3a 範圍：
 *   - 佇列建構（beforeTurn → 4 行動 → residual）、五鍵排序、平局 Fischer-Yates 洗牌
 *   - 實算速度（boosts + ModifySpe 事件鏈 + Trick Room 取負——champions
 *     getActionSpeed 覆寫：Trick Room = -speed、無 trunc13，速度一律有號）
 *   - 招式 priority（基礎表值 + ModifyPriority）+ FractionalPriority
 *   - switch / Mega / 太晶宣告之基礎執行（型態/屬性/能力值重算）
 *   - Gen 8+ 每 action 後之動態速度重排（Mega 後速度用於本回合的機制）
 *   - move 執行為 no-op 佔位（傷害/命中/狀態屬 M3b/M3c）；PRNG 消耗序列與 Showdown 一致
 */
#ifndef SIM_TURN_H
#define SIM_TURN_H

#include <stdint.h>
#include "state.h"
#include "staticdb.h"
#include "damage.h"

#ifdef __cplusplus
extern "C" {
#endif

/* ------------------------------------------------------------------------- */
/* 佇列常數（battle-queue.ts resolveAction orders 表，1:1）                     */
/* ------------------------------------------------------------------------- */

#define TA_ORDER_TEAM             1u
#define TA_ORDER_START            2u
#define TA_ORDER_INSTASWITCH      3u
#define TA_ORDER_BEFORE_TURN      4u
#define TA_ORDER_BEFORE_TURN_MOVE 5u
#define TA_ORDER_REVIVAL          6u
#define TA_ORDER_RUN_SWITCH       101u
#define TA_ORDER_SWITCH           103u
#define TA_ORDER_MEGA             104u
#define TA_ORDER_DYNAMAX          105u
#define TA_ORDER_TERA             106u
#define TA_ORDER_PRIORITY_CHARGE  107u
#define TA_ORDER_SHIFT            200u
#define TA_ORDER_MOVE             200u
#define TA_ORDER_RESIDUAL         300u

/* action kind（C 端合併輸出；side = -1 表示全場 action） */
enum {
    TA_BEFORE_TURN = 0,
    TA_BEFORE_TURN_MOVE,
    TA_RUN_SWITCH,
    TA_SWITCH,
    TA_MEGA,
    TA_TERA,
    TA_MOVE,
    TA_RESIDUAL
};

#define TA_FLAG_MEGA (1u << 0)   /* move action 帶 Mega 宣告（resolveAction 於建構時拆出） */
#define TA_FLAG_TERA (1u << 1)

#define TURN_QUEUE_MAX     24
#define TURN_SNAPSHOT_MAX  24

/* ------------------------------------------------------------------------- */
/* 佇列 action（Showdown Action 的 C 端扁平化）                                */
/* ------------------------------------------------------------------------- */
typedef struct {
    uint8_t  kind;             /* TA_* */
    uint16_t order;            /* TA_ORDER_* */
    int16_t  priority_x10;     /* priority + fractionalPriority（0.1 步） */
    int16_t  frac_x10;         /* fractionalPriority（重算 priority 時保留） */
    /* champions getActionSpeed 覆寫：Trick Room = -speed（取負號，非 10000 反轉）、
     * 無 trunc13 —— 一般為正、TR 下為負；排序與比較一律有號。 */
    int32_t  speed;
    int8_t   side;             /* 0..1；-1 = 全場 action（beforeTurn/residual） */
    int8_t   slot;             /* active slot 0..1（switch = 換出槽位；runSwitch = 換入槽位） */
    int8_t   team_idx;         /* switch：換入之 team_idx；其餘 = 該 action 個體 */
    uint16_t move_id;          /* TA_MOVE 專用 */
    uint8_t  move_slot;
    uint8_t  target_side;      /* 0..1；0xFF = 無（self/targeted 全體） */
    uint8_t  target_slot;      /* 0..1；0xFF = 無 */
} TurnAction;

typedef struct {
    TurnAction list[TURN_QUEUE_MAX];
    int        count;
} TurnQueue;

/* 校準快照：快照內容 + 快照當下之 PRNG 狀態（4 個 16-bit 亂數字） */
typedef struct {
    TurnAction list[TURN_QUEUE_MAX];
    int        count;
    uint32_t   rng_words[4];
} TurnSnapshot;

typedef struct {
    TurnSnapshot snap[TURN_SNAPSHOT_MAX];
    int          count;
} TurnTrace;

/* ------------------------------------------------------------------------- */
/* 玩家回合指令（doubles：每邊 2 個場上位置各一行動）                           */
/* ------------------------------------------------------------------------- */
enum {
    JOINT_NONE = 0,   /* pass */
    JOINT_MOVE,
    JOINT_SWITCH
};

typedef struct {
    uint8_t kind;             /* JOINT_* */
    uint8_t move_slot;        /* JOINT_MOVE */
    uint8_t target_side;      /* 0..1；0xFF = 無指定（self 類招式） */
    uint8_t target_slot;
    uint8_t mega;             /* 1 = 選單帶 Mega 宣告 */
    uint8_t tera;             /* 1 = 選單帶太晶宣告 */
    uint8_t switch_team_idx;  /* JOINT_SWITCH：換入之 team_idx */
    uint8_t reserved;
} JointAction;

typedef struct {
    JointAction act[SIDE_COUNT][2]; /* [side][active_slot] */
} JointChoice;

/* ------------------------------------------------------------------------- */
/* API                                                                        */
/* ------------------------------------------------------------------------- */

/* 五鍵比較（battle.ts comparePriority）：order asc → priority desc → speed desc
 * → subOrder asc（M3a 全部為 0）→ effectOrder asc。回傳 <0 表 a 在前。 */
int turn_compare(const TurnAction* a, const TurnAction* b);

/* battle.ts speedSort：Selection Sort + 同鍵值組 PRNG Fischer-Yates 洗牌。
 * 洗牌消耗 s->rng.gen5 串流（呼叫序列與 Showdown 一致）。 */
void turn_speed_sort(TurnQueue* q, BattleState* s);

/* 實算速度核心（champions getActionSpeed 覆寫版）：
 * stats[SPE] → boosts 階級表 → ModifySpe 事件鏈（4096 定點）→
 * Trick Room: speed = -speed（取負號；非主線 10000 反轉，且無 trunc13）。
 * side 僅用於該個體所屬陣營之 side condition（Tailwind）；個體可以已換出場。 */
int32_t mon_calc_speed(const BattleState* s, const MonState* mon, int side, const StaticDB* db);

/* isGrounded()（M3c-5 全量）：非飛行系、非 Levitate、非 Air Balloon。
 * turn.c 之 mon_grounded 委派至此（單一判定點——複驗員 B3）。 */
int mon_is_grounded(const MonState* mon);

/* 便捷包裝：取 (side, slot) 之現場個體。 */
int32_t mon_effective_speed(const BattleState* s, int side, int slot, const StaticDB* db);

/* isGrounded()（C1b）：見 statcalc.c mon_is_grounded_ctx。 */
int mon_is_grounded_ctx(const BattleState* s, const MonState* mon,
                        uint16_t ab_id);

/* C1c 天氣抑制（見 statcalc.c）。 */
int mon_weather_suppressing(const BattleState* s, const MonState* mon);
uint8_t field_effective_weather(const BattleState* s);
uint8_t mon_effective_weather(const BattleState* s, const MonState* mon,
                              int mega_sol_active);

/* C5 Neutralizing Gas：有效特性判定單一入口。 */
#define MON_NG_ENDING_BIT MON_PERM_CUD_CHEW_PENDING
int battle_ng_active(const BattleState* s);
int mon_ability_ignored_ctx(const BattleState* s, const MonState* mon);
uint16_t mon_effective_ability(const BattleState* s, const MonState* mon);

/* C3 Illusion：回傳假冒目標 team_idx（0..5），無 active illusion → -1。 */
int mon_illusion_target(const BattleState* s, int side, const MonState* mon);

/* 有效招式 ID（M3f Transform）：變身狀態讀 trans_moves，否則讀 MonConfig.cfg.moves
 * （cfg 原樣保留——Showdown moveSlots vs baseMoveSlots）。slot 界外回 MOVE_NONE。 */
static inline uint16_t mon_move_id(const MonState* mon, int slot) {
    if (mon == NULL || slot < 0 || slot >= MOVE_SLOTS) return MOVE_NONE;
    return mon->transformed ? mon->trans_moves[slot] : mon->cfg.moves[slot];
}

/* 擊倒後替換（M3d-2；Showdown 回合間 switch request 階段之 1:1）。
 * 時機：上一回合 turn_step 結束（resolve_faints 已標 PERM）之後、下一回合
 * turn_step 之前。Oracle 實測（2026-12-18 dbg_faint/複驗 N1）：
 *   - PRNG 零消耗（request/switchIn 全程無骰）；
 *   - 換入者 active_turns = 0 → **替換 commit 補跑 endTurn**（++ → 1；
 *     與開局 lead 同構——ctor 期 commit 跑 endTurn）；
 *   - 死者無 SwitchOut/Update 事件、無清理（僅 active_slots 覆寫）；
 *   - 換入者於下一回合正常行動（與主動 switch「當回合不行動」不同）。
 * API（複驗 N1：同回合雙替換之 endTurn 僅補跑一次）：
 *   battle_replace_apply()  ×N（逐死槽；多次呼叫安全）
 *   battle_replace_commit() ×1（補跑 endTurn；整批僅一次）
 *   battle_replace()        = apply + commit（單次便捷）
 * 返回 0 成功；-1/-2 = 參數界外；-3 = 現任個體未 faint；-4 = 換入者不可用
 * （已 faint / hp 0）；-5（commit）= 無 apply 記錄。*/
int battle_replace_apply(BattleState* s, int side, int slot, int team_idx);
int battle_replace_commit(BattleState* s, const StaticDB* db);
int battle_replace(BattleState* s, int side, int slot, int team_idx,
                   const StaticDB* db);

/* champions statModify：由 MonConfig + SpeciesEntry 重算 MonState 實算能力值
 * （HP = base + 點數 + 75、其他 = base + 點數 + 20、性格 16-bit 截斷 ×110/90）。
 * 不更動 hp / boosts / 狀態。 */
void mon_recalc_stats(MonState* mon, const SpeciesEntry* entry);

/* 開場個體初始化（battle 'start' 前之靜態部分）：由 cfg 查 SpeciesEntry、
 * 重算 stats、hp = max_hp、current_types/ability/item、pp 上限
 * （champions calculatePP：(pp/5+1)*4；noPPBoosts 判斷欄位待 M3b 補——
 * MoveEntry 目前無 noPPBoosts，本函式一律套用 calculatePP 公式）。 */
void mon_init_from_config(MonState* mon, const StaticDB* db);

/* DamageInput 建構（M3b）：由 BattleState 解析 DamageMon/DamageField，
 * 供 move 管線呼叫 M2 damage_calc_roll / damage_is_immune。 */
void mon_build_damage_input(const BattleState* s, const MonState* mon, int side,
                            const StaticDB* db, DamageMon* out);
void build_damage_input(const BattleState* s,
                        const MonState* attacker, int attacker_side,
                        const MonState* defender, int defender_side,
                        const MoveEntry* mv, uint8_t crit, const StaticDB* db,
                        DamageInput* out);

/* battle.start() 開局：由 rng 當前狀態執行四隻 lead 之 switchIn → runSwitch
 * （speedSort(allActive)＋fieldEvent('SwitchIn')：Intimidate / 天氣 / 場地特性、
 * 場地種子等）→ eachEvent('Update') → endTurn（turn=1、lead active_turns=1）。
 * 呼叫前 active_slots 須填入指定 lead（team_idx）、mons 已 mon_init、rng 已
 * gen5_seed；回傳後 phase=PHASE_TURN_ACTION。 */
int battle_start(BattleState* s, const StaticDB* db);

/* 回合執行（battle.ts commitChoices + turnLoop）：
 *   - 建構佇列（beforeTurn → 各邊行動 → residual）並 speedSort
 *   - 逐 action 執行；每 action 後 Gen 8+ 動態重排（下一個 action 為 move 時）
 *   - 回合結束：turn++、場上 active_turns++
 * trace 非 NULL 時輸出每個 action 執行前之佇列快照（校準用）。
 * 回傳 0 成功；負值 = 錯誤碼：
 *   -1  phase 非 PHASE_TURN_ACTION（呼叫序錯誤）
 *   -2  game_over（終局，不可再 step）
 *   -3  choice 無效（M3d-1：如 champions fakeout 已 disable 仍被選）——
 *       **非終局、可重送**：狀態完全不動（PRNG/turn/PP 零變動），呼叫端
 *       重組合法 JointChoice 後再 step 即可。Showdown 對應：server 驗證層
 *       拒該 side 之 choice（actions:[]、choice.error），turnLoop 不啟動。
 *       注意真實 server 為「僅該 side 未提交、對方提交可沿用」；本無狀態
 *       API 要求呼叫端整組重送。policy 之 action mask 不應產生 -3 輸入。 */
int turn_step(BattleState* s, const JointChoice* choice, const StaticDB* db, TurnTrace* trace);

/* C0 forced damage-roll override for sim_step_forced_rolls (thread-local).
 * Set before one turn_step / clear after; natural PRNG roll is still consumed
 * so PRNG draws match an unforced step when control flow is unchanged. */
void turn_forced_damage_rolls_set(uint64_t packed, uint8_t count);
void turn_forced_damage_rolls_clear(void);

#ifdef __cplusplus
}
#endif

#endif /* SIM_TURN_H */
