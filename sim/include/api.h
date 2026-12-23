/*
 * api.h — 對外 C API（M4-a）：DLL 邊界之無狀態 step façade 與 OpenMP 批次 rollout
 *
 * 行為基準：.opencode/plans/001-c-sim-architecture.md §7.2（M4 藍圖）。
 * 與藍圖簽名之已定案偏差（藍圖為 M3 前草擬，以 M3 實作 ABI 為準）：
 *   - sim_step 輸入為 JointChoice（雙打每邊 2 行動；藍圖之 uint16 action_a/b
 *     已被 M3 之 JointChoice ABI 取代——見 turn.h）。
 *   - sim_init 之 RulesetMask 為「可選驗證層」（ruleset_reg_md.bin / all_dex）：
 *     目前引擎執行期不消費 mask，僅 sim_reset / rollout 入口驗證隊伍合法性
 *     （ruleset_is_legal_mon）。傳 NULL = 不驗證。
 *   - encode 觀測編碼 API（sim_encode_*）屬 M4-c，本檔暫不提供。
 *
 * 確定性契約（鐵則：同 seed 同對局）：
 *   - 對局 PRNG = BattleState.rng.gen5（Showdown 口徑），由 seed 衍生 4 個
 *     16-bit 亂數字（sim_seed_words：splitmix64 單次雪崩展開）。
 *   - rollout 之隨機策略使用獨立 PCG32（策略骰與對局骰完全分離），故
 *     gen5 串流保持 Showdown 校準口徑不被策略消耗污染。
 *   - sim_rollout_batch：第 i 場 seed = splitmix64(base_seed ^ GOLDEN*(i+1))，
 *     與 OpenMP 執行緒數/排程無關——1T 與 NT 之結果陣列逐 byte 一致
 *     （test_api §4 鎖定；RolloutResult.checksum = 終局全狀態 FNV-1a32）。
 *
 * 執行緒模型：sim_init / sim_shutdown 由主執行緒於平行區外各呼叫一次；
 * 初始化後 g_db / g_mask 為唯讀共享，sim_step / rollout 各執行緒可並行呼叫。
 * sim/ 內部無任何可變全域（rng.h 契約），api.c 爲唯一持有全域之翻譯單元。
 */
#ifndef SIM_API_H
#define SIM_API_H

#include <stdint.h>
#include "turn.h"

#ifdef __cplusplus
extern "C" {
#endif

/* ------------------------------------------------------------------------- */
/* 錯誤碼（api 層自有命名空間；sim_step/sim_replace 額外直通 turn_step 之 0/-1/-2/-3） */
/* ------------------------------------------------------------------------- */
enum {
    SIM_OK = 0,
    /* -1..-6：staticdb_load 錯誤碼直通（SIM_ERR_IO..OOM），見 staticdb.h */
    SIM_ERR_LEAD_RANGE = -2,   /* leads 界外（0..TEAM_SIZE-1） */
    SIM_ERR_LEAD_EMPTY = -3,   /* lead 指向未配置成員（species_id == 0） */
    SIM_ERR_LEAD_DUP   = -4,   /* 同側雙 lead 指向同一隻 */
    SIM_ERR_ILLEGAL    = -5,   /* species 不在 staticdb（mon_init 會靜默跳過 → 拒絕）
                                  或 ruleset 驗證失敗（ruleset_is_legal_mon） */
    SIM_ERR_ARGS       = -6,   /* NULL 參數 / n_games<=0 / max_turns<=0 */
    SIM_ERR_NOT_INIT   = -100, /* sim_init 未呼叫（或已 shutdown） */
    SIM_ERR_ALREADY    = -101, /* sim_init 重複呼叫 */
    SIM_ERR_RULESET    = -102  /* ruleset 檔讀取失敗（大小不符 / IO） */
};

/* ------------------------------------------------------------------------- */
/* 生命週期                                                                    */
/* ------------------------------------------------------------------------- */

/* 載入 staticdb.bin 至全域 handle；ruleset_bin_path 可 NULL（不驗證合法性）。
 * 回傳 SIM_OK；失敗回傳 staticdb_load 錯誤碼（-1..-6，狀態保證未初始化）或
 * SIM_ERR_ALREADY / SIM_ERR_RULESET。ruleset 檔必須恰為 sizeof(RulesetMask)
 * bytes（ruleset_reg_md.bin / ruleset_all_dex.bin）。 */
int  sim_init(const char* static_db_path, const char* ruleset_bin_path);
void sim_shutdown(void);

/* 內部 handle 之唯讀存取（未 init 回傳 NULL）。供 bindings / 測試直接查表。 */
const StaticDB* sim_db(void);
/* ruleset 驗證層是否作用中（0 = mask 未載入）。 */
int  sim_ruleset_active(void);

/* uint64 → Showdown gen5 4×16-bit 亂數字（splitmix64 雪崩；決定性）。 */
void sim_seed_words(uint64_t seed, uint32_t out_words[4]);

/* ------------------------------------------------------------------------- */
/* 無狀態 step（turn_step 之 façade；db 用 sim_init 載入者）                      */
/* ------------------------------------------------------------------------- */

/* 構建開局狀態：teams = [TEAM_SIZE]（species_id==0 之成員不初始化，允許小隊伍）；
 * leads = [a_slot0, a_slot1, b_slot0, b_slot1] 之 team_idx。
 * 開局 lead 語意 = mon_init_from_config（active_turns=1，Showdown battle ctor
 * 實測口徑，M3d-1）；phase = PHASE_TURN_ACTION、turn = 1、winner = -1。
 * 驗證：leads 界內/指向已配置成員/同側不重複；species 存在於 staticdb；
 * ruleset 載入時全隊 ruleset_is_legal_mon（SIM_ERR_ILLEGAL）。 */
int  sim_reset(const MonConfig team_a[TEAM_SIZE], const MonConfig team_b[TEAM_SIZE],
              const int leads[4], uint64_t seed, BattleState* out);

/* turn_step 直通（回傳碼 0/-1/-2/-3 同 turn.h；未 init → SIM_ERR_NOT_INIT）。
 * 注意：turn_step 對非法 action 欄位就地清零（const 轉型防禦，turn.c B2）——
 * 呼叫端傳值複製之 JointChoice，勿假設 choice 保持原樣。trace 可 NULL。 */
int  sim_step(BattleState* s, const JointChoice* choice, TurnTrace* trace);

/* C0: sim_step with forced damage-roll sequence (nibble i = roll_idx 0..15
 * for the i-th damage roll consumed in this step; max 16 rolls). Natural
 * PRNG calls (including random(16)) are still consumed in order; so once
 * the damage roll is overridden, any subsequent event path that is unchanged
 * (no extra KO/berry/Sturdy branch) sees the same PRNG stream as sim_step.
 * count=0 / packed=0 is exactly sim_step. Thread-local override is cleared
 * before returning (all paths). */
int  sim_step_forced_rolls(BattleState* s, const JointChoice* choice,
                           uint64_t packed_rolls, uint32_t count);

/* 擊倒替換 façade（M3d-2 apply×N + commit×1 契約；battle_replace_* 直通）。 */
int  sim_replace_apply(BattleState* s, int side, int slot, int team_idx);
int  sim_replace_commit(BattleState* s);

/* ------------------------------------------------------------------------- */
/* 合法行動遮罩（M4-b：policy logit masking 之單一合法性真相來源）              */
/* ------------------------------------------------------------------------- */

/* 單側合法行動（8 bytes）。move_mask/switch_mask 之 bit：
 *   move_mask[slot]   bit i（0..3）＝ active slot 之 move_slot i 可選——
 *     引擎 -3 條件之鏡像（turn.c：pp>0、fakeout×active_move_actions!=0 排除）
 *     ＋招式存在於 staticdb（move_id==0/查無 → 不可選）。
 *   switch_mask[slot] bit t（0..5）＝ 換入 team_idx t 可選——已配置
 *     （species_id!=0）、hp>0、非本側現任雙槽。引擎對死目標換入不設防
 *     （exec_switch 照跑），遮罩依 Showdown server 語意從嚴。
 *   mega_mask bit0/1 ＝ slot0/slot1 可宣告 Mega——持有對應 Mega 石
 *     （ItemEntry.mega_species_id==cfg.species_id）、未 MON_PERM_MEGA、
 *     本側 team_mechanic_flags bit1 未用、Mega 型態存在（exec_mega 同柵）。
 *   tera_mask bit0/1 ＝ slot0/slot1 可宣告太晶——未 MON_PERM_TERA、
 *     cfg.tera_type 界內（<=TYPE_STELLAR）、**本側 bit0 未用（Showdown
 *     每邊每場限一次）**。注意：引擎執行層僅攔 per-mon 重複太晶，未攔
 *     本側二次太晶（硬送仍會執行）——遮罩為 server 語意，呼叫端不應產生
 *     遮罩外宣告（同 turn.h「policy 之 action mask 不應產生 -3 輸入」契約）。
 * 空位（active_slots<0）或未替換之死者：該 slot 全 bit 0（僅 pass）。
 * 遮罩⇔-3 等價之範圍＝**存活 active slot 且招式在 staticdb 內**：
 * 查無之招式與死者 slot 屬遮罩從嚴——引擎對前者靜默跳過建佇列
 * （turn.c `if (!mv) continue`）、對後者 TA_MOVE fainted 早退，皆回 0
 * 而非 -3（M4-b 複驗 N1/N2 獨立探針實錄）。
 * 已知未建模之 server 端合法層（引擎選擇層不攔、遮罩 v1 不含）：
 *   挑釁（taunt_turns）禁變化技、encore/disable 鎖招、choice 道具鎖招、
 *   slp/frz 之強制行動——vol 欄位已在 state.h，待其 request 層建模後併入。
 */
typedef struct {
    uint8_t move_mask[2];
    uint8_t switch_mask[2];
    uint8_t mega_mask;
    uint8_t tera_mask;
    uint8_t reserved[2];
} SideActionMask;

_Static_assert(sizeof(SideActionMask) == 8, "SideActionMask must be 8 bytes");

/* 填 side（0/1）之合法行動遮罩。隨機策略 random_choice 內部同源消費
 * （重構後唯一合法性實作點）。回傳 SIM_OK；SIM_ERR_NOT_INIT／SIM_ERR_ARGS。 */
int  sim_legal_actions(const BattleState* s, uint8_t side, SideActionMask* out);

/* ------------------------------------------------------------------------- */
/* 傷害預覽（policy 特徵用；唯讀、不改狀態、不消耗 PRNG）                         */
/* ------------------------------------------------------------------------- */

/* flags 位元 */
#define PREVIEW_FLAG_IMMUNE   0x01u
#define PREVIEW_FLAG_SPREAD   0x02u
#define PREVIEW_FLAG_DAMAGING 0x04u
#define PREVIEW_FLAG_STATUS   0x08u
#define PREVIEW_FLAG_MULTIHIT 0x10u

/* 以當前 BattleState 估算 attacker(side/slot) 用 move_slot 打
 * defender(side/slot) 之傷害與命中率（不含要害、保護、替身吸收）。
 * dmg_min/dmg_max/dmg_mean 為 16 段亂數區間（已含多擊期望擊數：
 * 固定多擊 min/max×擊數；[2,5] 連擊 mean×31/10、min×2、max×5）。
 * hit_pct 為 0..100 之估計命中率（含 Accuracy/Evasion 階級、Compound
 * Eyes/Hustle/Wide Lens/Bright Powder/No Guard；必中招=100）。
 * 回傳 SIM_OK；SIM_ERR_NOT_INIT／SIM_ERR_ARGS（參數界外、空槽、無效招）。 */
typedef struct {
    uint16_t dmg_min;
    uint16_t dmg_max;
    uint16_t dmg_mean;
    uint8_t  hit_pct;
    uint8_t  flags;
    uint8_t  category;     /* MoveCategory：0=Physical 1=Special 2=Status */
    uint8_t  reserved[3];
} DamagePreview;

_Static_assert(sizeof(DamagePreview) == 12, "DamagePreview must be 12 bytes");

int  sim_damage_preview(const BattleState* s, uint8_t attacker_side,
                        uint8_t attacker_slot, uint8_t move_slot,
                        uint8_t defender_side, uint8_t defender_slot,
                        DamagePreview* out);

/* ------------------------------------------------------------------------- */
/* OpenMP 批次 rollout（內建合法隨機策略）                                      */
/* ------------------------------------------------------------------------- */

typedef struct {
    int8_t   winner;           /* 0=Side A、1=Side B；-1 = 回合上限未分勝負 */
    uint16_t turns;            /* 實際執行回合數（>=1） */
    uint16_t choice_retries;   /* -3 重送次數：合法過濾器應與 turn_step -3 條件
                                   完全鏡像 → 恆 0；非 0 = 過濾器漏判（回歸指標） */
    uint32_t checksum;         /* 終局 BattleState 全狀態 FNV-1a32（含 PRNG） */
} RolloutResult;

_Static_assert(sizeof(RolloutResult) == 12, "RolloutResult must be 12 bytes");

/* 同一對隊伍、n_games 場獨立 seed 之隨機合法對局（OpenMP 平行；每場私有
 * BattleState/PCG32，無共享可變狀態）。隨機策略口徑：
 *   - 出招候選 = turn_step -3 條件之鏡像過濾（pp>0、fakeout 且
 *     active_move_actions!=0 排除、招式存在於 staticdb、目標類需活敵時有活敵）
 *     ；目標類 NORMAL/ANY/ADJACENT_FOE 隨機指明活敵（真實玩家口徑），其餘
 *     0xFF 交引擎自解。
 *   - 70% 出招 / 30% 換入（無出招候選時必換）。
 *   - 擊倒後自動 battle_replace（隨機活體備援；apply×N + commit×1）。
 *   - 回合數超過 max_turns → 終止，winner = -1（平手口徑；Struggle 未建模，
 *     全隊 PP 耗盡之極端對局以此收束）。
 * 回傳 SIM_OK 或驗證錯誤碼（同 sim_reset + SIM_ERR_ARGS）。 */
int  sim_rollout_batch(const MonConfig* teams_a, const MonConfig* teams_b,
                       const int leads[4], uint64_t base_seed,
                       int n_games, int max_turns, RolloutResult* out);

#ifdef __cplusplus
}
#endif

#endif /* SIM_API_H */
