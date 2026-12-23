/*
 * ids.h — 全圖鑑 ID 空間、屬性/狀態/事件/易變狀態常數（M1）
 *
 * 鐵則 #1（全圖鑑 ID 預留制）：
 *   - 所有 ID 皆為全域穩定編號，非賽季序號；新賽季只換 RulesetMask，不改任何列舉或維度。
 *   - ID 0 永久保留為 NONE / UNKNOWN / HIDDEN 哨兵值（同時作為 NN Embedding padding_idx = 0
 *     與 CTS 未揭露資訊遮罩）。
 *   - 本檔常數必須與 data/scripts/build_static_db.py 及 data/static/registry_lock.json 嚴格同步。
 *
 * 本檔為純常數/型別定義，不得引入任何外部執行期依賴。
 */
#ifndef SIM_IDS_H
#define SIM_IDS_H

#include <stdint.h>
#include <stdbool.h>

#ifdef __cplusplus
extern "C" {
#endif

/* ------------------------------------------------------------------------- */
/* 1. ID 空間上限（預留制；雙邊同步 data/scripts/build_static_db.py）          */
/* ------------------------------------------------------------------------- */

#define SPECIES_MAX      4096   /* 全國圖鑑編號 1..1025+ 直接作 species_id */
#define FORME_MAX        64     /* 每物種型態上限（含 Mega / 地區型態 / 戰鬥型態） */
#define DEX_ENTRY_MAX    4096   /* 緊湊 SpeciesEntry 陣列上限 */
#define MOVE_MAX         4096
#define ABILITY_MAX      1024
#define ITEM_MAX         2048
#define TYPE_MAX         32     /* 屬性維度上限（實際使用 0..19） */
#define TYPE_CHART_DIM   20     /* 20x20：0..17 標準 + 18 Stellar + 19 Typeless */
#define STAT_COUNT       6
#define BOOST_STAT_COUNT 7      /* Atk/Def/SpA/SpD/Spe/Acc/Eva */
#define MOVE_SLOTS       4
#define TEAM_SIZE        6
#define SIDE_COUNT       2

/* 哨兵值（ID 0 = NONE / UNKNOWN / HIDDEN） */
#define ID_NONE          0
#define SPECIES_NONE     0
#define MOVE_NONE        0
#define ABILITY_NONE     0
#define ITEM_NONE        0
#define DEX_ENTRY_NONE   0xFFFFu
#define FORM_OFFSET_NONE 0xFFFFu
#define TYPE_NONE        0xFFu
#define FORME_NONE       0xFFu

/* 能力值索引（對齊 SpeciesEntry.base_stats / MonState.stats） */
enum {
    STAT_HP  = 0,
    STAT_ATK = 1,
    STAT_DEF = 2,
    STAT_SPA = 3,
    STAT_SPD = 4,
    STAT_SPE = 5
};

/* ------------------------------------------------------------------------- */
/* 2. TypeID — 19 屬性統一空間（含 Stellar / Typeless）                        */
/*   順序必須等於 showdown_dex.json 的 type_order（extract 腳本輸出的權威序）     */
/* ------------------------------------------------------------------------- */

typedef enum {
    TYPE_NORMAL = 0,
    TYPE_FIRE,
    TYPE_WATER,
    TYPE_ELECTRIC,
    TYPE_GRASS,
    TYPE_ICE,
    TYPE_FIGHTING,
    TYPE_POISON,
    TYPE_GROUND,
    TYPE_FLYING,
    TYPE_PSYCHIC,
    TYPE_BUG,
    TYPE_ROCK,
    TYPE_GHOST,
    TYPE_DRAGON,
    TYPE_DARK,
    TYPE_STEEL,
    TYPE_FAIRY,
    /* --- 特殊屬性（非 18 標準屬性；見 ids.h 註解與 design doc §2.2） --- */
    TYPE_STELLAR = 18,   /* 星晶：防守端保留原屬性；進攻端僅太晶爆發/晶光星群動態轉為此值 */
    TYPE_TYPELESS = 19,  /* ???：掙扎 Struggle / 燃盡 / 雙重電擊失去屬性 */
} TypeID;

/*
 * Stellar 屬性規則（鐵則 #5 校準依據，M2 damage.c 必須遵守）：
 *   - SpeciesEntry.types[] 只允許 0..17（及 TYPE_NONE）；任何物種基礎屬性不得為 TYPE_STELLAR。
 *   - MonConfig.tera_type 允許 0..18。
 *   - 防守端：以 Stellar 太晶化時保留原屬性，type_chart 18/19 列恆為 4 (1.0x)。
 *   - 進攻端：招式屬性為 TYPE_STELLAR 時，命中已太晶化目標固定 2.0x，否則固定 1.0x
 *     （由 M2 damage.c 特判，不走 type_chart_q2）。
 *   - 首次增幅：MonState.stellar_boosted_mask 追蹤各屬性是否已消耗首次威力增益。
 */

/* type_chart_q2 編碼：value = multiplier * 4（Q2 定點） */
enum {
    TYPE_CHART_IMMUNE = 0,  /* 0.0x */
    TYPE_CHART_RESIST = 2,  /* 0.5x */
    TYPE_CHART_NEUTRAL = 4, /* 1.0x */
    TYPE_CHART_WEAK = 8     /* 2.0x */
};

/* ------------------------------------------------------------------------- */
/* 3. 招式 / 特性 / 道具 / 物種 旗標                                          */
/* ------------------------------------------------------------------------- */

/* 對應介面型別別名（純 typedef，無執行期成本） */
typedef uint8_t  StatusFlags;
typedef uint32_t MoveEffectFlags;
typedef uint32_t AbilityEffectFlags;
typedef uint32_t ItemEffectFlags;
typedef uint32_t EventMask;
typedef uint64_t VolatileFlags;

typedef enum {
    CATEGORY_PHYSICAL = 0,
    CATEGORY_SPECIAL  = 1,
    CATEGORY_STATUS   = 2
} MoveCategory;

/* 對齊 build_static_db.py 的 MOVE_TARGETS（順序固定不可重排） */
typedef enum {
    TARGET_NORMAL = 0,
    TARGET_ALL_ADJACENT_FOES = 1,
    TARGET_ALL_ADJACENT = 2,
    TARGET_ANY = 3,
    TARGET_SELF = 4,
    TARGET_ALLY_SIDE = 5,
    TARGET_FOE_SIDE = 6,
    TARGET_RANDOM_NORMAL = 7,
    TARGET_ALL = 8,
    TARGET_ALLY_TEAM = 9,
    TARGET_ADJACENT_ALLY = 10,
    TARGET_ADJACENT_ALLY_OR_SELF = 11,
    TARGET_ADJACENT_FOE = 12,
    TARGET_SCRIPTED = 13,
    TARGET_COUNT = 14
} MoveTarget;

/* 異常狀態位元（MonState.status）：bits 3..7 = 互斥異常旗標；
 * bits 0..3 為計數欄（互斥狀態共用）：slp = 剩餘行動次數（sample([2,3,3])，
 * 1..3）、frz = 解凍倒數（champions 固定 3，每次嘗試遞減）、
 * tox = 段數 stage（0..15，conditions.js cap 15——複驗 N2：原 3-bit mask
 * 0x07 上限 7 與 Showdown 不符，擴為 0x0F）；其餘異常不用 bits0..3 */
#define STATUS_SLEEP_TURNS_MASK  0x0Fu
#define STATUS_BRN               (1u << 3)
#define STATUS_PAR               (1u << 4)
#define STATUS_PSN               (1u << 5)
#define STATUS_TOX               (1u << 6)
#define STATUS_FRZ               (1u << 7)

/* 招式 effect_flags（對齊 build_static_db.py 的 MOVE_FLAG_BITS） */
#define MOVE_FLAG_PROTECT     (1u << 0)
#define MOVE_FLAG_MIRROR      (1u << 1)
#define MOVE_FLAG_CONTACT     (1u << 2)
#define MOVE_FLAG_SOUND       (1u << 3)
#define MOVE_FLAG_PUNCH       (1u << 4)
#define MOVE_FLAG_BITE        (1u << 5)
#define MOVE_FLAG_PULSE       (1u << 6)
#define MOVE_FLAG_BULLET      (1u << 7)
#define MOVE_FLAG_WIND        (1u << 8)
#define MOVE_FLAG_SLICING     (1u << 9)
#define MOVE_FLAG_POWDER      (1u << 10)
#define MOVE_FLAG_HEAL        (1u << 11)
#define MOVE_FLAG_BYPASSSUB   (1u << 12)
#define MOVE_FLAG_ALLYANIM    (1u << 13)
#define MOVE_FLAG_METRONOME   (1u << 14)
#define MOVE_FLAG_GRAVITY     (1u << 15)
#define MOVE_FLAG_CHARGE      (1u << 16)
#define MOVE_FLAG_RECHARGE    (1u << 17)
#define MOVE_FLAG_FAILENCORE  (1u << 18)
#define MOVE_FLAG_NONSKY      (1u << 19)
#define MOVE_FLAG_DISTANCE    (1u << 20)
#define MOVE_FLAG_NOASSIST    (1u << 21)
#define MOVE_FLAG_FUTUREMOVE  (1u << 22)
#define MOVE_FLAG_WILLCRIT    (1u << 23)  /* 必定要害（引擎不擲 crit 骰） */
#define MOVE_FLAG_STATUS_TYPE_IMMUNE (1u << 24)  /* 變化技仍受型別免疫（thunderwave ignoreImmunity:false） */
#define MOVE_FLAG_SELF_BOOST   (1u << 25)  /* 傷害招式之 move.self.boosts（effect_arg2/arg3 編碼） */
#define MOVE_FLAG_FAILINSTRUCT (1u << 26)  /* instruct.onHit 失敗條件（M3d-2 批六二；
                                              move.flags.failinstruct——列於 build_static_db
                                              MOVE_FLAG_BITS，與本表同步） */
#define MOVE_FLAG_MUSTPRESSURE (1u << 27)  /* getMoveTargets pressureTargets 覆寫＝
                                              全活躍敵方（M3d-2 批六三；spikes/
                                              stealthrock/toxicspikes/terablast 等——
                                              覆蓋 foeSide 壓力例外） */

/* 招式 recoil_drain_pct：bit7 = 1 表 recoil，bit7 = 0 表 drain；低 7 bits 為百分比 */
#define MOVE_RECOIL_FLAG      0x80u
#define MOVE_RECOIL_DRAIN_PCT(v) ((v) & 0x7Fu)
#define MOVE_IS_RECOIL(v)       (((v) & MOVE_RECOIL_FLAG) != 0)

/* 招式 secondary_arg / 狀態技效果 arg 編碼（M3c 統一）：
 *   狀態類：bits0..2 = 狀態碼（0=無）
 *   能力階級類：bits0..2 = 能力索引(0..6)，bits4..6 = 階數(1..3)，bit7 = 下降
 *   傷害招式之 secondary：另以 bit3 = 1 標記能力階級類（狀態碼不使用 bit3）；
 *   變化技 effect_id 4/5 之 arg 直接為能力階級類（無 bit3 標記）
 * 兩者以 effect_id / secondary_chance 區分。 */
#define SECONDARY_STATUS_NONE 0
#define SECONDARY_STATUS_BRN  1
#define SECONDARY_STATUS_PAR  2
#define SECONDARY_STATUS_PSN  3
#define SECONDARY_STATUS_TOX  4
#define SECONDARY_STATUS_SLP  5
#define SECONDARY_STATUS_FRZ  6

/* 招式 effect_id（M3b/M3c 編碼，build_static_db.py encode_move_effect 同步）：
 * 傷害招式：0=標準威力、1=damage:'level'、2=OHKO、100+N=固定常數。
 * 變化技（category==Status）：3=trySetStatus(arg 狀態碼)、4=boosts(target)、
 * 5=self.boosts、6=守住家族(arg variant)、7=sideCondition(arg variant)、
 * 8=pseudoWeather(arg variant)、9=volatileStatus confusion。
 * 守住 variant：0=protect 1=spikyshield 2=banefulbunker 3=burningbulwark 4=silktrap 5=kingsshield
 * 場地 variant：0=tailwind 1=reflect 2=lightscreen 3=auroraveil 4=safeguard 5=mist
 * pseudoWeather variant：0=trickroom
 * M3c-2+：10=endure、11=followme、12=ragepowder、13=heal、14=weather、15=terrain；
 * M3d-2 批六二：16=instruct.onHit（佇列插入重複 action——turn.c 特製分派）。 */
#define MOVE_EFFECT_STATUS       3
#define MOVE_EFFECT_BOOSTS       4
#define MOVE_EFFECT_SELF_BOOSTS  5
#define MOVE_EFFECT_PROTECT      6
#define MOVE_EFFECT_SIDE         7
#define MOVE_EFFECT_FIELD        8
#define MOVE_EFFECT_CONFUSION    9
#define MOVE_EFFECT_ENDURE      10
#define MOVE_EFFECT_FOLLOWME    11
#define MOVE_EFFECT_RAGEPOWDER  12
#define MOVE_EFFECT_HEAL        13   /* arg = num | den<<4 */
#define MOVE_EFFECT_WEATHER     14   /* arg = WeatherID（sunny/rain/sandstorm/snow） */
#define MOVE_EFFECT_TERRAIN     15   /* arg = TerrainID */
#define MOVE_EFFECT_INSTRUCT    16   /* instruct.onHit：lastMove 之佇列插入（order=3 unshift） */
#define MOVE_EFFECT_HAZARD      17   /* foeSide hazard：addSideCondition（arg = 種類）；
                                        層數語意＝SideState.hazard_flags（M3d-2 批六三） */
#define MOVE_EFFECT_HELPINGHAND 18   /* Helping Hand：adjacentAlly volatile helpinghand
                                        （duration 1、BasePower ×1.5；M3e） */

/* SideState.hazard_flags 位元（M3d-2 批六三；與 gen 產生器 Haz 行同編碼）：
 *   bit0      隱形岩（布爾；重複施加 fail——無 onSideRestart）
 *   bits1..2  撒菱層數 1..3（onSideRestart 滿 3 → fail）
 *   bits3..4  毒菱層數 1..2（滿 2 → fail）
 *   bit5      黏黏網（布爾；重複施加 fail） */
#define HAZARD_STEALTHROCK          0x01u
#define HAZARD_SPIKES_MASK          0x06u
#define HAZARD_SPIKES_LAYERS(f)     ((uint8_t)(((f) & HAZARD_SPIKES_MASK) >> 1))
#define HAZARD_SPIKES_SET(n)        ((uint8_t)((n) << 1))
#define HAZARD_TOXICSPIKES_MASK     0x18u
#define HAZARD_TOXICSPIKES_LAYERS(f) ((uint8_t)(((f) & HAZARD_TOXICSPIKES_MASK) >> 3))
#define HAZARD_TOXICSPIKES_SET(n)   ((uint8_t)((n) << 3))
#define HAZARD_STICKYWEB            0x20u

/* SideState.side_turn_flags 位元（單回合陣營狀態；回合末由 residual 清除） */
#define SIDE_TURN_WIDEGUARD         0x01u
#define SIDE_TURN_QUICKGUARD        0x02u
/* SECONDARY 狀態碼 7 = flinch（secondary_arg bits0..2） */

/* 能力階級 arg 編碼（secondary_arg 與狀態技 boost 同版面） */
#define BOOST_ARG_IDX(v)   ((v) & 0x07)
#define BOOST_ARG_MAG(v)   (((v) >> 4) & 0x07)
#define BOOST_ARG_DOWN(v)  (((v) >> 7) & 0x01)
#define BOOST_ARG_MARKER   0x08u   /* secondary 用：bit3 = 能力階級類 */

/* 特性 effect_flags */
#define ABILITY_FLAG_BREAKABLE    (1u << 0)  /* 可被破格無視 */
#define ABILITY_FLAG_CANTSUPPRESS (1u << 1)  /* 不可被胃液消除 */
#define ABILITY_FLAG_NOENTRAIN    (1u << 2)  /* 不可交換 */
#define ABILITY_FLAG_NOTRACE      (1u << 3)  /* Trace 不可拷貝（flags.notrace） */
#define ABILITY_FLAG_FAILSKILLSWAP (1u << 4) /* 特性互換失敗（flags.failskillswap） */

/* 道具 effect_flags */
#define ITEM_FLAG_BERRY     (1u << 0)
#define ITEM_FLAG_CHOICE    (1u << 1)
#define ITEM_FLAG_GEM       (1u << 2)
#define ITEM_FLAG_MEGA_STONE (1u << 3)
#define ITEM_FLAG_POKEBALL  (1u << 4)

/* 物種 species_flags（對齊 design doc §2.4） */
#define SPECIES_FLAG_RESTRICTED_LEGENDARY (1u << 0)
#define SPECIES_FLAG_MYTHICAL             (1u << 1)
#define SPECIES_FLAG_PARADOX              (1u << 2)
#define SPECIES_FLAG_BATTLE_ONLY          (1u << 3)
#define SPECIES_FLAG_NFE                  (1u << 4)  /* 未進化型態（Eviolite 條件；Showdown species.nfe） */

/* RulesetMask.ruleset_flags */
#define RULESET_ALLOW_TERA     (1u << 0)
#define RULESET_ALLOW_MEGA     (1u << 1)
#define RULESET_OTS            (1u << 2)
#define RULESET_SPECIES_CLAUSE (1u << 3)
#define RULESET_ITEM_CLAUSE    (1u << 4)

/* ------------------------------------------------------------------------- */
/* 4. 事件遮罩（M2/M3 效果系統 Fast-Path Skip；對齊 design doc §3）             */
/* ------------------------------------------------------------------------- */

enum {
    EVT_ON_BASE_POWER      = 1u << 0,
    EVT_ON_MODIFY_ATK      = 1u << 1,
    EVT_ON_MODIFY_DEF      = 1u << 2,
    EVT_ON_MODIFY_SPA      = 1u << 3,
    EVT_ON_MODIFY_SPD      = 1u << 4,
    EVT_ON_MODIFY_SPE      = 1u << 5,
    EVT_ON_MODIFY_PRIORITY = 1u << 6,
    EVT_ON_MODIFY_DAMAGE   = 1u << 7,
    EVT_ON_TRY_HIT         = 1u << 8,
    EVT_ON_HIT             = 1u << 9,
    EVT_ON_AFTER_MOVE      = 1u << 10,
    EVT_ON_SWITCH_IN       = 1u << 11,
    EVT_ON_SWITCH_OUT      = 1u << 12,
    EVT_ON_RESIDUAL        = 1u << 13,
    EVT_ON_DAMAGING_HIT    = 1u << 14,
    EVT_ON_ALLY_TRY_HIT    = 1u << 15,
    EVT_ON_WEATHER_MODIFY_DAMAGE = 1u << 16,  /* 天氣傷害段（WeatherModifyDamage priorityEvent） */
    EVT_ON_MODIFY_STAB     = 1u << 17   /* STAB 修正（ModifySTAB，如 Adaptability） */
};

/* ------------------------------------------------------------------------- */
/* 5. 易變狀態 64-bit 三分區位元表（對齊 design doc §4.1）                      */
/* ------------------------------------------------------------------------- */

/* --- 區段 A：回合末自動清除（bits 0..23） --- */
#define VOL_PROTECT              (1ULL << 0)
#define VOL_SPIKY_SHIELD         (1ULL << 1)
#define VOL_BANEFUL_BUNKER       (1ULL << 2)
#define VOL_BURNING_BULWARK      (1ULL << 3)
#define VOL_SILK_TRAP            (1ULL << 4)
#define VOL_ENDURE               (1ULL << 5)
#define VOL_FLINCH               (1ULL << 6)
#define VOL_FOLLOW_ME            (1ULL << 7)
#define VOL_RAGE_POWDER          (1ULL << 8)
#define VOL_HELPING_HAND         (1ULL << 9)
#define VOL_HELPING_HAND_2       (1ULL << 10)
#define VOL_ROOST                (1ULL << 11)
#define VOL_MOVED_THIS_TURN      (1ULL << 12)
#define VOL_DAMAGED_THIS_TURN    (1ULL << 13)
#define VOL_INSTRUCTED           (1ULL << 14)
#define VOL_QUASHED              (1ULL << 15)
#define VOL_AFTER_YOU            (1ULL << 16)
#define VOL_MAGIC_COAT           (1ULL << 17)
#define VOL_POWDER               (1ULL << 18)
#define VOL_BEAK_BLAST_CHARGE    (1ULL << 19)
#define VOL_FOCUS_PUNCH_CHARGE   (1ULL << 20)
#define VOL_KINGSSHIELD          (1ULL << 21)
/* Ally Switch volatile（condition duration 2；bit22=active, bit23=fresh/used
 * this turn：residual 第一次清 fresh（duration 2→1），下一回合 residual 清
 * active（duration 1→0）；counter bits 存於 vol.thrash_charge_info bits5..7） */
#define VOL_ALLY_SWITCH          (1ULL << 22)
#define VOL_ALLY_SWITCH_FRESH    (1ULL << 23)

/* --- 區段 B：換下場自動清除（bits 24..55） --- */
#define VOL_CONFUSION            (1ULL << 24)
#define VOL_TAUNT                (1ULL << 25)
#define VOL_ENCORE               (1ULL << 26)
#define VOL_DISABLE              (1ULL << 27)
#define VOL_SUBSTITUTE           (1ULL << 28)
#define VOL_LEECH_SEED           (1ULL << 29)
#define VOL_PERISH_SONG          (1ULL << 30)
#define VOL_YAWN                 (1ULL << 31)
#define VOL_PARTIAL_TRAP         (1ULL << 32)
#define VOL_TRAPPED              (1ULL << 33)
#define VOL_SALT_CURE            (1ULL << 34)
#define VOL_CURSE                (1ULL << 35)
#define VOL_SYRUP_BOMB           (1ULL << 36)
#define VOL_THROAT_CHOP          (1ULL << 37)
#define VOL_TORMENT              (1ULL << 38)
#define VOL_IMPRISON             (1ULL << 39)
#define VOL_DESTINY_BOND         (1ULL << 40)
#define VOL_DESTINY_BOND_STALE   (1ULL << 41)
#define VOL_GLAIVE_RUSH          (1ULL << 42)
#define VOL_PROTOSYNTHESIS       (1ULL << 43)
#define VOL_QUARK_DRIVE          (1ULL << 44)
#define VOL_FLASH_FIRE           (1ULL << 45)
#define VOL_UNBURDEN             (1ULL << 46)
#define VOL_FOCUS_ENERGY         (1ULL << 47)
#define VOL_CHARGED              (1ULL << 48)
#define VOL_GASTRO_ACID          (1ULL << 49)
#define VOL_SMACK_DOWN           (1ULL << 50)
#define VOL_MUST_RECHARGE        (1ULL << 51)
#define VOL_SEMI_INVULNERABLE    (1ULL << 52)
#define VOL_TANTRUM_BOOST        (1ULL << 53)
#define VOL_COMMANDER_ACTIVE     (1ULL << 54)
#define VOL_INGRAIN              (1ULL << 55)   /* C1b: Ingrain (was unused TYPELESS_LOST slot; section B clear on switch) */

/* --- 區段 C：整場對局個體永久旗標（bits 56..63，換下場不清除） --- */
#define MON_PERM_TERA              (1ULL << 56)
#define MON_PERM_MEGA              (1ULL << 57)
#define MON_PERM_ATE_BERRY         (1ULL << 58)
#define MON_PERM_CUD_CHEW_PENDING  (1ULL << 59)
#define MON_PERM_ONCE_ABILITY_USED (1ULL << 60)
#define MON_PERM_BOOSTER_USED      (1ULL << 61)
#define MON_PERM_ILLUSION_BROKEN   (1ULL << 62)
#define MON_PERM_FAINTED           (1ULL << 63)

/* 三分區批次清除遮罩 */
#define VOL_MASK_TURN     0x0000000000FFFFFFULL  /* bits 0..23  : 回合末 &= ~VOL_MASK_TURN */
#define VOL_MASK_SWITCH   0x00FFFFFFFF000000ULL  /* bits 24..55 : 換下場 &= ~VOL_MASK_SWITCH */
#define VOL_MASK_PERSIST  0xFF00000000000000ULL  /* bits 56..63 : 永久保留 */

/* ------------------------------------------------------------------------- */
/* 6. 天氣 / 場地 / 階段                                                       */
/* ------------------------------------------------------------------------- */

typedef enum {
    WEATHER_NONE = 0,
    WEATHER_SUNNY,
    WEATHER_RAIN,
    WEATHER_SANDSTORM,
    WEATHER_SNOW,
    WEATHER_HARSH_SUNSHINE,
    WEATHER_HEAVY_RAIN,
    WEATHER_STRONG_WINDS,
    WEATHER_COUNT
} WeatherID;

typedef enum {
    TERRAIN_NONE = 0,
    TERRAIN_ELECTRIC,
    TERRAIN_GRASSY,
    TERRAIN_PSYCHIC,
    TERRAIN_MISTY,
    TERRAIN_COUNT
} TerrainID;

typedef enum {
    PHASE_TEAM_PREVIEW = 0,
    PHASE_TURN_ACTION  = 1,
    PHASE_FORCE_SWITCH = 2,
    PHASE_GAME_OVER    = 3
} BattlePhase;

#ifdef __cplusplus
}
#endif

#endif /* SIM_IDS_H */
