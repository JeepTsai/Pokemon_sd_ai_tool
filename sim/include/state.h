/*
 * state.h — 對戰狀態結構體：MonConfig / VolatileCounters / MonState / SideState /
 *           FieldState / BattleState（M1 骨架，M2/M3 不得推翻 ABI）
 *
 * 設計要點：
 *   - BattleState 純值語意、無任何內部指標，可直接 memcpy、無狀態 step 展開與 OpenMP
 *     執行緒私有堆疊配置。
 *   - volatile_flags 64-bit 三分區位元表（見 ids.h §5），換手/回合末以單一 & 遮罩清除。
 *   - VolatileCounters 18 bytes（sizeof 由 _Static_assert 鎖定；多位元易變計數器，
 *     換下場一鍵 memset 清零——複驗批六二 N3：歷史註解之「16 bytes」已漂移）。
 */
#ifndef SIM_STATE_H
#define SIM_STATE_H

#include <stdint.h>
#include <stddef.h>
#include "ids.h"
#include "rng.h"

#ifdef __cplusplus
extern "C" {
#endif

/* ------------------------------------------------------------------------- */
/* 對戰 RNG（16 bytes，與原 PCG32_Rng 欄位同寬度，ABI 尺寸不變）                */
/*   M3+ 生產/校準路徑使用 Gen5 LCG（Showdown seed "n,n,n,n" 1:1 移植）；        */
/*   PCG32 保留供 M1 自檢與未來用途。                                         */
/* ------------------------------------------------------------------------- */
typedef union {
    PCG32_Rng pcg;
    Gen5Rng   gen5;
    uint64_t  raw[2];
} SimRng;

/* ------------------------------------------------------------------------- */
/* 多位元易變計數器（sizeof 由 _Static_assert 鎖定；換下場清零）                    */
/* ------------------------------------------------------------------------- */
typedef struct {
    uint16_t substitute_hp;       /* 0=無替身；>0 為替身剩餘 HP */
    uint16_t last_move_id;        /* 上次施放招式 ID（再來一次/定身法/血月/巨力錘/無理取鬧） */
    uint8_t  active_turns;        /* 在場經過回合數（0=本回剛上場；擊掌奇襲/迎頭一擊判定） */
    uint8_t  protect_streak;      /* bits0..2:連續守住 n（成功率 1/3^n，上限 6=counter 729）；
                                     bits4..5:stall volatile 剩餘回合（2=本回施放守住） */
    uint8_t  locked_move_slot;    /* 講究道具/一猩一意/逆鱗鎖定招式槽（0..3, 0xFF=未鎖定）；
                                      現行無消費端；初始 memset 0 之等價見 last_move_target 註 */
    uint8_t  boosted_stat_info;   /* bits0..2:古代活性/夸克充能能力索引；bit3:驅勁能量；bits4..5:寄生種子吸取槽 */
    uint8_t  confusion_turns;     /* 混亂剩餘回合 (0..5) */
    uint8_t  taunt_turns;         /* 挑釁剩餘回合 (0..4) */
    uint8_t  encore_info;         /* bits0..2:剩餘回合；bits4..5:鎖定招式槽 */
    uint8_t  disable_info;        /* bits0..2:剩餘回合；bits4..5:禁用招式槽 */
    uint8_t  perish_yawn;         /* bits0..2:滅歌倒數；bits4..5:哈欠倒數 */
    uint8_t  trap_throat_syrup;   /* bits0..2:束縛回合；bits3..4:地獄突刺回合；bits5..7:糖漿炸彈回合 */
    uint8_t  thrash_charge_info;  /* bits0..1:逆鱗類剩餘回合；bits2..4:蓄力目標槽位；
                                     bits5..7:Ally Switch counter exponent（1..6 → 3^e；
                                     未來逆鱗/蓄力寫入須保留 0x1F 高位遮罩） */
    uint8_t  cud_chew_berry_arg;  /* 反芻待重播之樹果參數 */
    uint8_t  active_move_actions; /* 本回合內行動次數（M3d-1）：runMove 進入即 ++（含中止）、
                                      switchIn 歸 0、endTurn 不歸零——champions fakeout
                                      onDisableMove（≠0 → 禁用）與 base onTry（>1 同回合
                                      二次行動 fail）之判定基準。值域 0..3 足夠。 */
    uint8_t  last_move_target;    /* moveUsed 之 lastMoveTargetLoc（M3d-2 批六二）：
                                      bits0 = side、bit1 = slot；0xFF = 無明確目標
                                      （self/allySide/all 類——instructed action 由
                                      目標語意自解）。moveUsed 寫入（exec_move_damage
                                      PP 段）、clearVolatile（switch-out memset）清空；
                                      與 last_move_id 同生命週期（Showdown pokemon.js
                                      moveUsed/clearVolatile 1:1）。
                                      初始/清場為 memset 0（非 0xFF）——唯一消費端
                                      （instruct）以 last_move_id 閘後始讀，0 與 0xFF
                                      同為不可達等價（M4-d 複驗 N2 註）；新增消費端
                                      時須先顯式設哨兵（lessons-coding-c §8 條 1）。 */
} VolatileCounters;

_Static_assert(sizeof(VolatileCounters) == 18, "VolatileCounters must be 18 bytes (17 data + last_move_target absorbed the old align pad byte)");

/* ------------------------------------------------------------------------- */
/* 開賽前固定配置（32 bytes）                                                  */
/* ------------------------------------------------------------------------- */
typedef struct {
    uint16_t species_id;
    uint16_t item_id;
    uint16_t ability_id;
    uint16_t moves[MOVE_SLOTS];
    uint8_t  forme_id;
    uint8_t  level;               /* VGC 標準為 50 */
    /* Reg M-A+（champions 引擎）為 CL stat points 制：
     * 單項 0..32、全隻總計 <=66，直加法 statModify（HP=base+點數+75，其他=base+點數+20，
     * IV 不進公式）。battle init / ruleset 負責 32/66 上限驗證。 */
    uint8_t  evs[STAT_COUNT];     /* CL stat points（0..32/項，總計 <=66） */
    uint8_t  ivs[STAT_COUNT];     /* 0..31（champions statModify 不使用；保留供舊世代/其他規則集） */
    uint8_t  nature_id;           /* 0..24 */
    uint8_t  tera_type;           /* 0..18（含 TYPE_STELLAR = 18） */
    uint8_t  happiness;
    uint8_t  gender;
} MonConfig;

_Static_assert(sizeof(MonConfig) == 32, "MonConfig must be 32 bytes");

/* ------------------------------------------------------------------------- */
/* 個體對戰狀態                                                                */
/* ------------------------------------------------------------------------- */
typedef struct {
    MonConfig        cfg;
    uint16_t         current_species_id;   /* 支援 Mega 進化 / 海豚俠 / 太樂巴戈斯變身 */
    uint8_t          current_forme_id;
    uint8_t          current_types[2];     /* 支援森林詛咒/浸水/太晶/燃盡動態屬性 */
    uint16_t         current_ability_id;   /* 支援特性互換/化學變化氣體/木乃伊 */
    uint16_t         current_item_id;      /* 支援拍落/戲法/消耗道具（0=無道具） */
    uint16_t         max_hp;
    uint16_t         hp;
    uint16_t         stats[STAT_COUNT];    /* 當前型態基礎實算能力值（HP/Atk/Def/SpA/SpD/Spe） */
    int8_t           boosts[BOOST_STAT_COUNT]; /* Atk/Def/SpA/SpD/Spe/Acc/Eva (-6..+6) */
    uint8_t          status;               /* 異常狀態旗標 + 睡眠計數（見 ids.h STATUS_*） */
    uint8_t          pp[MOVE_SLOTS];       /* 4 招剩餘 PP */
    uint8_t          maxpp[MOVE_SLOTS];    /* 4 招 PP 上限（champions calculatePP：
                                              (pp/5+1)*4；M3d-2 N4 持久化——Stx
                                              比對鎖定 runtime 值，原測試端重算
                                              無法抓 init 錯誤） */
    uint32_t         stellar_boosted_mask; /* 星晶太晶已消耗首次增幅之屬性遮罩 (bits 0..18) */
    uint64_t         volatile_flags;       /* 64-bit 三分區狀態旗標（見 ids.h §5） */
    VolatileCounters vol;                  /* 多位元易變計數器（sizeof 見 _Static_assert） */
    /* --- M3f：Transform／Imposter 覆寫狀態（2026-12-21；ABI 尾端擴充）---
     * Showdown pokemon.js transformInto:890-977（champions clearVolatile
     * data/mods/champions/scripts.js:260-307）。MonConfig.cfg 永不覆寫；
     * 變身後之招式 ID 存 trans_moves（mon_move_id() 讀取）、pp/maxpp 覆寫為
     * min(5, MoveEntry.pp)；變身前 current_* 與 pp/maxpp 存 pre_* / saved_*，
     * 換下場或倒下時 mon_clear_transform() 完整還原（setSpecies(baseSpecies)
     * + baseMoveSlots + baseAbility）。transformed 不屬 volatile_flags 三分區
     * （區段 A 回合末清除、區段 B 換場清除皆非其生命週期；Showdown 僅在
     * clearVolatile 重置）。 */
    uint8_t          transformed;          /* 0/1：目前是否處於變身狀態 */
    uint8_t          pre_forme_id;         /* 變身前 current_forme_id */
    uint16_t         pre_species_id;       /* 變身前 current_species_id */
    uint16_t         pre_ability_id;       /* 變身前 current_ability_id（還原目標） */
    uint8_t          saved_pp[MOVE_SLOTS];     /* 變身前 pp[4] */
    uint8_t          saved_maxpp[MOVE_SLOTS];  /* 變身前 maxpp[4] */
    uint16_t         trans_moves[MOVE_SLOTS];  /* 變身後招式 ID（0=空槽） */
} MonState;

_Static_assert(sizeof(MonState) == 128, "MonState must be 128 bytes (M3f Transform tail fields +16B; pre-layout 112B)");

/* ------------------------------------------------------------------------- */
/* 單側陣營狀態（16 bytes）                                                    */
/* ------------------------------------------------------------------------- */
typedef struct {
    uint8_t  tailwind_turns;
    uint8_t  reflect_turns;
    uint8_t  light_screen_turns;
    uint8_t  aurora_veil_turns;
    uint8_t  safeguard_turns;
    uint8_t  mist_turns;
    uint8_t  hazard_flags;        /* 隱形岩 / 撒菱層數(2b) / 毒菱層數(2b) / 黏黏網 */
    uint8_t  side_turn_flags;     /* 單回合陣營狀態：廣域防守 / 快速防守 / 戲法防守等 */
    uint8_t  team_mechanic_flags; /* bit0:本隊已使用太晶化, bit1:本隊已使用 Mega 進化 */
    uint8_t  selected_order[4];   /* Team Preview 6 選 4 帶出之隊伍索引 (0..5) */
    uint8_t  reserved[3];         /* 湊滿 16 bytes；reserved[0] bits0..1:
                                     replay resync Ally Switch 覆寫（1=強制
                                     PrepareHit 失敗、2=強制成功、3=強制成功但
                                     onHit 失敗/NOT_FAIL；live/RL 永遠 0） */
} SideState;

_Static_assert(sizeof(SideState) == 16, "SideState must be 16 bytes");

/* ------------------------------------------------------------------------- */
/* 全場狀態（8 bytes）                                                        */
/* ------------------------------------------------------------------------- */
typedef struct {
    uint8_t  weather;             /* WeatherID */
    uint8_t  weather_turns;
    uint8_t  terrain;             /* TerrainID */
    uint8_t  terrain_turns;
    uint8_t  trick_room_turns;
    uint8_t  gravity_turns;
    uint8_t  magic_room_turns;
    uint8_t  wonder_room_turns;
} FieldState;

_Static_assert(sizeof(FieldState) == 8, "FieldState must be 8 bytes");

/* ------------------------------------------------------------------------- */
/* 整場對戰狀態                                                                */
/* ------------------------------------------------------------------------- */
typedef struct {
    MonState   mons[SIDE_COUNT][TEAM_SIZE]; /* [side][team_idx 0..5] */
    int8_t     active_slots[SIDE_COUNT][2]; /* 場上左右位置 → team_idx (0..5, -1=空位) */
    SideState  sides[SIDE_COUNT];
    FieldState field;
    uint16_t   turn;
    uint16_t   revealed_moves[SIDE_COUNT][TEAM_SIZE]; /* 每隻揭露位元：bits0..3 招式，4..7 道具/特性/太晶等 */
    SimRng     rng;
    uint8_t    phase;             /* BattlePhase */
    uint8_t    game_over;
    int8_t     winner;            /* -1=未分勝負/平手, 0=Side A, 1=Side B */
    uint8_t    reserved;           /* bit0: replace_pending（M3d-2 複驗 N1——
                                      battle_replace_apply 成功時設位、commit
                                      消耗清除；commit 無 pending → -5 不動狀態）；
                                      bits1..4: battle_replace_apply 已套用替換槽
                                      mask（side*2+slot；commit 清除）；其餘保留 */
} BattleState;

_Static_assert(sizeof(BattleState) <= 2048, "BattleState must stay cache-friendly (<= 2 KB)");

#ifdef __cplusplus
}
#endif

#endif /* SIM_STATE_H */
