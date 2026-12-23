/*
 * damage.h — 傷害計算核心（M2a）
 *
 * 設計原則（.opencode/plans/001-c-sim-architecture.md §5）：
 *   - 公式 1:1 轉譯自 Pokémon Showdown 引擎（data/vendor/pokemon-showdown/sim/battle-actions.ts
 *     的 getDamage / modifyDamage），全部使用 4096 定點數 + 逐步整數截斷，
 *     鐵則 #5：與 Oracle 對全部 16 段亂數整數誤差 = 0。
 *   - 本 API 為「純函式」：不改動任何輸入狀態（Stellar 首次增幅等由呼叫端
 *     於取得結果後自行更新 MonState.stellar_boosted_mask / volatile_flags）。
 *   - DamageInput 為「已解析」輸入：能力值、屬性、太晶狀態、隊伍/場地旗標
 *     皆由呼叫端（M3 turn.c 或校準測試）從 MonState/SideState/FieldState 解析後填入，
 *     不在此重新由 EV/IV 推導（champions 規則 statModify 使用直加法 stat points，
 *     見 docs/WORKLOG.md 2026-12-17 條目）。
 *
 * 亂數 roll 約定：
 *   roll_idx 0..15 ↔ Showdown battle.randomizer 之亂數 r = random(16) 的**鏡像**：
 *   randomizer 係數 = (100 - r)，本 API 以「85 + roll_idx」升冪排列，
 *   故 roll_idx = 15 - r（roll_idx 0 → 85%，roll_idx 15 → 100%）；
 *   呼叫端（M3b move 管線）須以 `roll_idx = 15 - random(16)` 換算後傳入。
 */
#ifndef SIM_DAMAGE_H
#define SIM_DAMAGE_H

#include <stdint.h>
#include "ids.h"
#include "staticdb.h"

#ifdef __cplusplus
extern "C" {
#endif

/* ------------------------------------------------------------------ */
/* 太晶化狀態                                                          */
/* ------------------------------------------------------------------ */
#define TERA_STATE_NONE    0   /* 未太晶化（tera_type 僅為預設屬性） */
#define TERA_STATE_ACTIVE  1   /* 已太晶化為 tera_type（0..17）      */
#define TERA_STATE_STELLAR 2   /* 已星晶太晶化（tera_type 恆為 TYPE_STELLAR） */

/* 性別（Rivalry 用；Showdown gender 'M'/'F'/'N'） */
#define GENDER_NONE        0
#define GENDER_MALE        1
#define GENDER_FEMALE      2

/* DamageMon.battle_volatile_flags（MonState.volatile_flags 之子集） */
#define DMON_VOL_FLAG_FLASHFIRE  0x01u   /* Flash Fire volatile：火招 1.5x */
#define DMON_VOL_FLAG_HELPINGHAND  0x02u /* Helping Hand volatile：BasePower ×1.5（prio 10） */
#define DMON_VOL_FLAG_HELPINGHAND2 0x04u /* Helping Hand onRestart：multiplier ×1.5 → ×2.25 */
#define DMON_VOL_FLAG_PROTOSYNTHESIS 0x08u /* Protosynthesis volatile（晴天/Booster） */
#define DMON_VOL_FLAG_QUARKDRIVE     0x10u /* Quark Drive volatile（電場/Booster） */
#define DMON_VOL_FLAG_FOCUSENERGY    0x20u /* Focus Energy volatile：critRatio +2 */
#define DMON_VOL_FLAG_UNBURDEN       0x40u /* Unburden volatile（僅速度端使用；傷害端佔位） */

/* 防守側反牆（SideState 反射壁/光牆/極光幕）位元 */
#define SCREEN_REFLECT      (1u << 0)
#define SCREEN_LIGHT_SCREEN (1u << 1)
#define SCREEN_AURORA_VEIL  (1u << 2)

/* ------------------------------------------------------------------ */
/* 單隻寶可夢之已解析傷害輸入                                          */
/* ------------------------------------------------------------------ */
typedef struct {
    uint8_t  level;             /* VGC 標準 50 */

    /* 屬性：types = getTypes()（太晶化後生效屬性；Stellar 時保留原屬性），
     * base_types = getTypes(false, true)（太晶化前原屬性，含 Forest's Curse 追加）。
     * 未使用槽位以 TYPE_NONE (0xFF) 結尾。 */
    uint8_t  types[2];
    uint8_t  base_types[2];

    uint8_t  tera_state;        /* TERA_STATE_* */
    uint8_t  tera_type;         /* 0..17（TERA_STATE_ACTIVE 時有意義） */

    uint16_t ability_id;        /* current_ability_id（0 = 無） */
    uint16_t item_id;           /* current_item_id（0 = 無道具） */
    uint16_t species_id;        /* 全國圖鑑編號（道具/特性物種限定條件判斷） */
    uint16_t hp;                /* 當前 HP（Multiscale / Defeatist / 蔓藤怪等條件） */
    uint16_t max_hp;

    /* 實算能力值（champions statModify 直加法結果；索引 STAT_*） */
    uint16_t stats[STAT_COUNT];

    /* 能力階級 Atk/Def/SpA/SpD/Spe/Acc/Eva，-6..+6 */
    int8_t   boosts[BOOST_STAT_COUNT];

    uint8_t  status;            /* STATUS_* 旗標（灼傷減半 / Guts / 毒性激勵） */
    uint8_t  gender;            /* GENDER_*（Rivalry） */

    /* 事件 handler 排序用：Showdown speedSort 以（priority, 速度, subOrder）排序。
     * 僅在多個修正同時掛上同一事件時影響 4096 定點鏈式進位順序。
     * （uint16_t：圍巾/順風下速度可超過 255。） */
    uint16_t speed;

    /* 在場回合數（0 = 本回剛上場）：Stakeout（對方 active_turns==0 → 2x）、
     * Slow Start（本體 active_turns < 5 → 0.5x） */
    uint8_t  active_turns;

    uint8_t  fallen;            /* 0..5：隊伍已倒下隻數（Supreme Overlord） */

    uint8_t  is_nfe;            /* 未進化最終型態（Eviolite 2x 條件） */
    uint8_t  is_terapagos_stellar; /* Terapagos-Stellar 不寫入 stellar_boosted_mask */

    /* 星晶太晶化已消耗之「首次增幅」屬性遮罩（bits 0..18 對應 TypeID）。
     * 呼叫端於結果出來後自行把本回合用過之屬性 bit 設起來。 */
    uint32_t stellar_boosted_mask;

    /* 屬性寶石 volatile（gem）當回合已掛上：BasePower [5325,4096]（M2b） */
    uint8_t  gem_active;

    /* 戰鬥易變旗標（MonState.volatile_flags 之子集，DMON_VOL_FLAG_*）：
     * Flash Fire（火招 1.5x）等。build_damage_input 由 MonState 填入。 */
    uint8_t  battle_volatile_flags;

    /* Protosynthesis / Quark Drive 最高能力索引（StatIndex：STAT_ATK=1..STAT_SPE=5；
     * 0 = 無）。build_damage_input 由 MonState.vol.boosted_stat_info bits0..2 填入。 */
    uint8_t  boosted_stat;
} DamageMon;

/* ------------------------------------------------------------------ */
/* 招式之已解析傷害輸入                                                */
/* ------------------------------------------------------------------ */
typedef struct {
    uint16_t move_id;                /* 全域穩定 MoveID（查 staticdb MoveEntry） */

    /* 動態覆寫（0 / TYPE_NONE / 0xFF = 使用 staticdb MoveEntry 欄位）。
     * 供 Tera Blast（太晶屬性 / 物理轉換 / 星晶威力 100）、
     * 屬性變化特性（Pixilate 等；M2a 由呼叫端預先解析）、
     * 拍落等動態威力招式（M2b）使用。 */
    uint16_t base_power_override;
    uint8_t  type_override;          /* TypeID 或 TYPE_NONE */
    uint8_t  category_override;      /* MoveCategory 或 0xFF */

    /* 本擊 runtime 旗標（由 turn.c / 校準 Oracle 設定） */
    uint8_t  crit;                   /* moveHit.crit（willCrit 或擲骰後的結果） */
    uint8_t  raw_crit;               /* 原始要害判定（未受 Battle Armor 等取消；Anger Point 用） */
    uint8_t  spread_hit;             /* move.spreadHit：雙打分散命中 → 0.75x */
    uint8_t  parental_bond_hit;      /* Parental Bond 第 2 擊 → 0.25x */
    uint8_t  stellar_boosted;        /* move.stellarBoosted（本擊已消耗星晶增幅） */
    uint8_t  force_stab;             /* move.forceSTAB */
    uint8_t  ignore_immunity;        /* move.ignoreImmunity === true */
    uint8_t  ignore_neg_offensive;   /* move.ignoreNegativeOffensive */
    uint8_t  ignore_pos_defensive;   /* move.ignorePositiveDefensive */
    uint8_t  ignore_offensive;       /* move.ignoreOffensive */
    uint8_t  ignore_defensive;       /* move.ignoreDefensive */
    uint8_t  override_offensive_stat;   /* STAT_* 或 0xFF（Body Press → STAT_DEF） */
    uint8_t  override_defensive_stat;   /* STAT_* 或 0xFF（Psyshock → STAT_DEF） */
    uint8_t  infiltrates;            /* move.infiltrates（穿透反牆/替身） */
    uint8_t  analytic_active;        /* Analytic：無其他行動者將先行動 → 1.3x */
    uint8_t  sheer_force_boosted;    /* Sheer Force 條件成立（move 有 secondary） */
    uint8_t  bypass_protect;         /* HitProtect bypass（Unseen Fist/Piercing Drill）→ 傷害 ×0.25 */
    uint8_t  offensive_from_target;  /* Foul Play：overrideOffensivePokemon='target' →
                                          進攻端階級/能力值改用 defender（ModifyAtk
                                          事件 hook 仍掛攻方；Unaware 不作用） */

    /* 招式旗標覆寫（0 = 使用 staticdb MoveEntry.effect_flags；
     * 供 Punching Glove 移除 contact 等預套用之旗標變更） */
    uint32_t effect_flags_override;

    /* 本回合作戰夥伴招式已先命中（Fusion Flare/Bolt 互為條件 → onBasePower 2x） */
    uint8_t  companion_used;

    /* 固定傷害招式（Showdown move.damage / ohko / damageCallback；
     * 免疫檢查後直接回傳，不走威力/STAB/相剋/亂數公式）：
     *   DMG_FIXED_NONE  = 0       無（一般公式）
     *   DMG_FIXED_OHKO  = 0xFFFE  OHKO → defender.max_hp
     *   DMG_FIXED_LEVEL = 0xFFFF  'level'（震地圖痕/暗影偷襲）→ attacker.level
     *   其他值          = 固定常數（憤怒之牙/低音爆/龍之怒/damageCallback 結果） */
    uint16_t fixed_damage;
} DamageMove;

#define DMG_FIXED_NONE  0u
#define DMG_FIXED_OHKO  0xFFFEu
#define DMG_FIXED_LEVEL 0xFFFFu

/* ------------------------------------------------------------------ */
/* 場地之已解析傷害輸入                                                */
/* ------------------------------------------------------------------ */
typedef struct {
    uint8_t  weather;                /* WeatherID（HARSH_SUNSHINE/HEAVY_RAIN 同 SUN/RAIN 倍率） */
    uint8_t  terrain;                /* TerrainID */
    uint8_t  doubles;                /* activePerHalf > 1（雙打分散反牆 2732/4096） */

    uint8_t  defender_screens;       /* SCREEN_*：防守側反牆（Reflect/光牆/極光幕） */
    uint8_t  attacker_grounded;      /* isGrounded()（電場/草場威力修正用） */
    uint8_t  defender_grounded;      /* isGrounded()（Ground 免疫判定） */

    /* 隊友支援類修正（M2b：Friend Guard / Flower Gift） */
    uint16_t attacker_ally_ability_id;
    uint16_t defender_ally_ability_id;
    /* 隊友 / Ruin 持有者速度（uint16_t：圍巾/順風可超過 255；0 = 無） */
    uint16_t attacker_ally_speed;    /* 隊友速度（事件 handler speedSort） */
    uint16_t defender_ally_speed;

    /* 災禍四神獸（Ruin 系；onAnyModify*，prio 0）：
     * 「持有者速度」（0 = 場上無持有者，或持有者即為該事件的 stat owner —
     *   Ruin 不降低持有者自身對應能力值）。
     *   ruin_def_speed  = Sword of Ruin 持有者（≠ defender）→ defender Def 0.75x
     *   ruin_spd_speed  = Beads of Ruin 持有者（≠ defender）→ defender SpD 0.75x
     *   ruin_atk_speed  = Tablets of Ruin 持有者（≠ attacker）→ attacker Atk 0.75x
     *   ruin_spa_speed  = Vessel of Ruin 持有者（≠ attacker）→ attacker SpA 0.75x */
    uint16_t ruin_def_speed;
    uint16_t ruin_spd_speed;
    uint16_t ruin_atk_speed;
    uint16_t ruin_spa_speed;

    /* C1c weather suppression (all default 0 → legacy test_damage semantics):
     * weather_suppressed = Cloud Nine/Air Lock active (field.effectiveWeather='')
     * attacker_megasol   = attacking ability is Mega Sol (activePokemon override)
     * attacker_umbrella / defender_umbrella = Utility Umbrella holder */
    uint8_t  weather_suppressed;
    uint8_t  attacker_megasol;
    uint8_t  attacker_umbrella;
    uint8_t  defender_umbrella;
} DamageField;

/* ------------------------------------------------------------------ */
/* 完整傷害計算輸入                                                    */
/* ------------------------------------------------------------------ */
typedef struct {
    const StaticDB* db;          /* 屬性相剋表 / MoveEntry 查詢（不得為 NULL） */
    DamageMove      move;
    DamageMon       attacker;
    DamageMon       defender;
    DamageField     field;
} DamageInput;

#define DMG_STAT_OVERRIDE_NONE 0xFFu

/* ------------------------------------------------------------------ */
/* API                                                                 */
/* ------------------------------------------------------------------ */

/* 介面 A — 一次展開全部 16 段亂數（升冪 85%..100%；供 Expectimax/斬殺線精算）。
 * 免疫 / 0 威力等情形全部輸出 0。 */
void damage_calc_all_rolls(const DamageInput* in, uint16_t out_damage[16]);

/* 介面 B — 單一亂數 roll_idx（0..15；一般 sim_step 由 PCG32 骰出）。
 * roll_idx 越界時飽和至 0（85%）。 */
uint16_t damage_calc_roll(const DamageInput* in, uint8_t roll_idx);

/* 供 test_damage 使用：判斷是否免疫（不輸出傷害明細）。
 * 回傳 1 = 免疫（Showdown getDamage 回傳 false / 0 威力）。 */
int damage_is_immune(const DamageInput* in);

/* 混亂自傷（getConfusionDamage）：以 attacker 自身 Atk/Def（含階級、無 ModifyAtk
 * 事件、無 Unaware 自扣）、BP 40、主幹公式後先做 16-bit 截斷再亂數，保底 1。
 * in->attacker 為施招個體；in->defender 欄位不使用。 */
uint16_t damage_calc_confusion_roll(const DamageInput* in, uint8_t roll_idx);

#ifdef __cplusplus
}
#endif

#endif /* SIM_DAMAGE_H */
