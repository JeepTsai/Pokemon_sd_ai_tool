/*
 * effects.h — 傷害相關效果 Hook（M2a 基本集；M2b 擴充完整 Hook 表）
 *
 * 設計（.opencode/plans/001-c-sim-architecture.md §3）：
 *   - 最終目標為 .rodata 唯讀函式指標表 g_move_effects/g_ability_effects/g_item_effects
 *     + event_mask 位元遮罩快速跳過；M2a 階段 staticdb 尚未回填 effect_id/event_mask，
 *     故先以「依 registry ID 條件判斷的循序 Hook」實作，介面以 EffectCtx 抽象，
 *     M2b 回填靜態表時僅改內部分派、不動 DamageInput ABI。
 *   - 每個事件內部依 Showdown speedSort 順序（priority 降冪 → 持有者速度降冪 →
 *     subOrder 升冪）套用；倍率以 4096 定點「鏈式」累積（chainModify 語意），
 *     直接修改值之 Hook（如 Hustle / 雪天物防）在套用當下取整。
 */
#ifndef SIM_EFFECTS_H
#define SIM_EFFECTS_H

#include <stdint.h>
#include "ids.h"
#include "staticdb.h"
#include "damage.h"

#ifdef __cplusplus
extern "C" {
#endif

/* ------------------------------------------------------------------ */
/* 事件執行環境（damage.c 組裝，Hook 唯讀使用）                          */
/* ------------------------------------------------------------------ */
typedef struct {
    const DamageInput* in;        /* 完整輸入 */
    const MoveEntry*   move_entry;/* staticdb MoveEntry（可為 NULL：無 DB 招式） */

    uint8_t  move_type;           /* 解析後實際屬性（含覆寫 / 特性屬性變化） */
    uint8_t  move_category;       /* 解析後分類 */
    uint16_t move_bp;             /* 解析後基礎威力（BasePower 事件前） */
    uint8_t  crit;                /* 實際要害旗標（Battle Armor 等已扣除） */
    int32_t  type_mod;            /* 屬性相剋位移 -6..+6（ModifyDamage 條件用） */
    uint8_t  infiltrates;         /* 實際穿透旗標（Infiltrator 特性已併入） */
} EffectCtx;

/* ------------------------------------------------------------------ */
/* 4096 定點數工具（damage.c 與 effects.c 共用；與 Showdown Battle 完全一致） */
/* ------------------------------------------------------------------ */

/* Showdown Battle.modify(value, num, den)：result = tr((tr(value*m) + 2047)/4096)，
 * 其中 m = tr(num*4096/den)。+2047（非 +2048）為 Showdown 實際常數。 */
uint32_t effect_modify_frac(uint32_t value, int32_t num, int32_t den);

/* 以已備妥之 4096 定點倍率套用（m 已含 tr(num*4096/den) 結果）。 */
uint32_t effect_modify(uint32_t value, uint32_t mod_4096);

/* Showdown chainModify：acc' = (acc * next + 2048) >> 12（4096 定點鏈式累積）。
 * num/den 為倍率分數；回傳更新後之 acc。 */
int32_t effect_chain(int32_t acc, int32_t num, int32_t den);

/* 事件鏈結束後之 finalModify：value = modify(value, acc)。 */
uint32_t effect_final(uint32_t value, int32_t acc);

/* ------------------------------------------------------------------ */
/* Hook 進入點（皆由 damage.c 於對應階段呼叫）                          */
/* ------------------------------------------------------------------ */

/* BasePower 事件：套用特性/道具/場地威力修正（鏈式），並可就地改寫
 * ctx->move_type（屬性變化特性：Pixilate/Aerilate/Refrigerate/Galvanize/Normalize）。
 * 回傳最終基礎威力（未含太晶化 BP<60→60 規則，該規則在 damage.c 事件後套用）。 */
uint32_t effects_base_power(EffectCtx* ctx, uint32_t base_power);

/* 進攻端能力值修正：ModifyAtk / ModifySpA（攻方自身特性、道具）
 * + onSourceModifyAtk / onSourceModifySpA（守方特性）。
 * is_special：0 = atk 事件，1 = spa 事件。回傳修正後能力值。 */
int32_t effects_modify_attack(const EffectCtx* ctx, int32_t atk, int is_special);

/* 防守端能力值修正：ModifyDef / ModifySpD（守方自身特性、道具）+ 天氣加成
 * （雪天冰系 Def 1.5x、沙暴岩系 SpD 1.5x，priority 10 直改）。
 * is_special：0 = def 事件，1 = spd 事件。 */
int32_t effects_modify_defense(const EffectCtx* ctx, int32_t def, int is_special);

/* WeatherModifyDamage（priorityEvent）：晴天花招 1.5x / 水招 0.5x、
 * 雨天水招 1.5x / 火招 0.5x、大日照/大驟雨同倍率。 */
uint32_t effects_weather_modify_damage(const EffectCtx* ctx, uint32_t damage);

/* ModifyDamage（最終修正事件）：攻方（生命寶珠/達人帶/眼鏡/狙擊手等）
 * + 守方（多重鱗片/冰鱗粉/蓬鬆毛/濾鏡等）→ 4096 定點鏈式。 */
uint32_t effects_modify_damage(const EffectCtx* ctx, uint32_t damage);

/* 防守側反牆（Reflect / 光牆 / 極光幕；onAnyModifyDamage 側鏈）。
 * 雙打 2732/4096、單打 2048/4096；要害與穿透無效。回傳鏈式 acc。 */
int32_t effects_screen_modify(const EffectCtx* ctx, int32_t acc);

/* Ripen（守方抗性莓果二次減半；priority -1，事件最後）。回傳鏈式 acc。 */
int32_t effects_ripen_modify(const EffectCtx* ctx, int32_t acc);

/* 要害封鎖：守方特性戰鬥盔甲/貝殼盔甲/冰假面取消要害。 */
int effects_crit_blocked(const EffectCtx* ctx);

/* 免疫判定（Showdown runImmunity 語意；typeMod 已由 damage.c 計算）：
 * 回傳 1 = 免疫（getDamage → false → 傷害 0）。 */
int effects_immune(const EffectCtx* ctx);

/* M3e batch 2：守方抗性莓果是否於此擊發動（onSourceModifyDamage 條件）。
 * 回傳 1 = 發動 → 呼叫端於傷害套用時消耗樹果（AfterUseItem/Unburden）。 */
int effects_resist_berry_applies(const DamageInput* in);

#ifdef __cplusplus
}
#endif

#endif /* SIM_EFFECTS_H */
