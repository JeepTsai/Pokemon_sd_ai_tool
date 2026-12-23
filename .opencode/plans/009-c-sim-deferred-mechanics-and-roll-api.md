# 009 — C 模擬器 deferred 機制與精確 roll API 實作規劃

> 日期：2026-12-23
> 狀態：**C0、C1a、C1b、C1c、C2、C3、C4、C5、C6 已全部實作完成（2026-12-23）**：C0 `sim_step_forced_rolls` flat ABI＋thread-local override＋bindings wrapper＋C/Python 測試；C1a Steam Engine＋Weather Ball／Terrain Pulse 動態 type/BP；C1b Gravity／Smack Down／Ingrain／Roost／Iron Ball／Gastro Acid grounding＋accuracy；C1c weather suppression（Cloud Nine/Air Lock/Mega Sol/Utility Umbrella）＋Gravity flag 禁用＋Ingrain trapping＋onFoeTryMove target-all 例外＋Roost 純飛行邊界＋ally ability/speed wiring（test_api PASS=192）；C2 Encore/Disable/Taunt＋Mental Herb＋Aroma Veil＋request mask（test_api PASS=212）；C3 Illusion 狀態/破功/Transform 互斥/encode 對手假冒（test_api PASS=223）；C4 Commander＋champions target/retarget＋base species（test_api PASS=231）；C5 Neutralizing Gas 有效特性單一入口＋onSwitchIn/onEnd 重啟＋pending-faint/cached speedSort/Trace raw+onUpdate/Commander cancel 修正（test_api PASS=242、verifier B1–B6 全 PASS）；C6 shallow_search 接 C0 精確 roll（單一 roll 列舉 16、無 roll 單步、多 roll fallback）、移除 C2–C5 unsupported 集合、replay_to_sim 移除無目標 pass 近似、資料 README/BC meta 近似清理與測試更新（未重訓、未改 gate）。Gravity/Smack Down semi-invulnerable 取消與部分 weather residual per-mon handlers 等少數邊緣未建模（已列 N）。
> 其餘為規劃；對應 `.opencode/plans/008-shallow-search.md` 的前提缺口，以及 2026-12-23 淺層搜尋 fallback 清單。
> 權威：Showdown 行為以 `data/vendor/pokemon-showdown/data/{abilities,moves,conditions}.ts`、`data/vendor/pokemon-showdown/sim/{pokemon,battle}.ts` 為準；C 契約見 `.okf/map-sim-engine.md`、實作紀律見 `.okf/lessons-coding-c.md`。
> 每個 batch 實作後必須交 `c-sim-verifier`（編譯/校準/sanitize-trap/吞吐/指紋），並更新 `docs/WORKLOG.md`、`.okf/map-sim-engine.md`、`.okf/lessons-coding-c.md`。

## 0. 範圍與現況

2026-12-23 的 `deploy/expectimax/shallow_search.py` 已實作，但 pilot（n=256 4v4 OTS）無顯著增益；其中兩類缺口必須先由 C 端補齊：

1. **精確 damage-roll 列舉**：目前 `_shallow_search._pair_value` 只能用 deterministic Gen5 RNG branch 平均（`roll_branches`）近似 16 段傷害亂數，非精確列舉。
2. **被略過的 C 模擬器機制**：`shallow_search.unsupported_reason` 目前遇 active Illusion / Neutralizing Gas / Steam Engine / Commander、或記有 Encore/Disable 招式就 fallback 回 plain policy；另有已知 grounded/Weather Ball 近似。實測 4v4 pilot fallback_unsupported 144/1836（7.8%）。

本計畫只做**規劃**；實作依 Tier C0→C5 分批、每批獨立審查，不與 BC 訓練/gate 改動混在同一 commit。

## 1. 現有 C 狀態（以代碼為準）

| 項目 | 現況證據 | 影響 |
|---|---|---|
| damage roll | `sim/src/turn.c:3223-3253`：`roll_idx = 15 - gen5_random(&s->rng.gen5, 16u)` 後 `damage_calc_roll`；`damage.h:227` 有 `damage_calc_roll(in, roll_idx)` | 無法從外部指定每一步的 roll；搜尋只能分支平均 |
| Illusion | `ids.h:392` 有 `MON_PERM_ILLUSION_BROKEN (1ULL<<62)`；`turn.c`/`effects.c` 無 `ABILITY_ILLUSION` 邏輯；`abil 149` 在 Reg M-D legal（Zoroark/Hisui） | live/parse 的 Illusion 場次近似；搜尋 fallback |
| Commander | `ids.h:382` 有 `VOL_COMMANDER_ACTIVE (1ULL<<54)`；`turn.c`/`effects.c` 無 `ABILITY_COMMANDER` 邏輯；`abil 279` Reg M-D legal（Tatsugiri） | doubles 的 Tatsugiri/Dondozo 隊伍近似；搜尋 fallback |
| Neutralizing Gas | `abil 256`（`regmd_legal=False`）；`ids.h` 無對應欄位/flag；`turn.c` 無處理 | 未來賽季/全圖鑑預留；目前非 M-D legal |
| Steam Engine | `abil 243`（`regmd_legal=False`）；`turn.c`/`effects.c` 無處理 | 同上；同類 hook 可照 Water Compaction/Thermal Exchange（`turn.c:2258-2267`）實作 |
| Encore/Disable | `ids.h:353-355` 有 `VOL_TAUNT/VOL_ENCORE/VOL_DISABLE`、`MOVE_FLAG_FAILENCORE`；`state.h:49-50` 有 `encore_info/disable_info/taunt_turns`；但 `turn.c` 無任何消費；`abil?` no；moves 50/227 Reg M-D legal | 選招限制/PP/回合倒數未模擬；目前 replay_to_sim 對 Encore 強制招以 pass 近似 |
| mon_grounded | `statcalc.c:258-267` 只檢查 Flying type / Levitate / Air Balloon；`FieldState.gravity_turns`（`state.h:173`）已存在但未用；`VOL_GASTRO_ACID`、`VOL_SMACK_DOWN`、`VOL_ROOST` 已有 bit（`ids.h` 377/378/334），`MON_VOL` Ingrain/ Iron Ball 未處理 | Gravity/Smack Down/Ingrain/Roost/Iron Ball/Gastro Acid 的接地判定缺漏 |
| onFoeTryMove target-all | `turn.c` Armor Tail/Queenly/Dazzling gate；perishsong/flowershield/rototiller 例外未細分 | 少數 target-all/no-sky 邊界 |
| Weather Ball / Terrain Pulse | `effects.c:95-104` 只把 `MOVE_WEATHERBALL/TERRAINPULSE` 列入 typechanger exception；未實作動態 type/basePower（`moves.ts:20699-20760`, `19272-19315`） | 這兩個 Reg M-D legal 招式的傷害/屬性判斷近似 |
| 資料管線近似 | `data/README.md:102-106`：pivot 換人、revive/resync、empty slot、PRNG seed、Commander/Illusion/Encore-Disable/Weather Ball 近似 | C 修好後可逐步移除；移除需重跑 build 測試 |

## 2. Tier C0：精確 damage-roll API（搜尋前置，最高優先）

### 2.1 需求

- 搜尋對同一 `BattleState + JointChoice` 需要列舉 16 個傷害 roll（`roll_idx 0..15` 對應 85..100%）的結果，且**不能改變其他 PRNG 消耗序**。
- 需要支援單體/多體 spread/多擊招式；一次 step 內可能有多個 damage roll。未提供的 roll 沿用原本 PRNG。

### 2.2 設計（不改 BattleState layout）

1. `sim/src/turn.c`：
   - 新增檔內/共用 helper（thread-local 避免 OpenMP/多執行緒污染）：
     ```c
     int sim_forced_damage_roll_next(void);  // -1 = 無 override；0..15 = 強制 roll_idx
     void sim_forced_damage_roll_set(uint64_t packed, uint8_t count);
     void sim_forced_damage_roll_clear(void);
     ```
   - `turn.c:3223` 保持**先呼叫** `gen5_random(&s->rng.gen5, 16u)`（PRNG 串流不變），再 `forced = sim_forced_damage_roll_next(); if (forced >= 0) roll_idx = forced;`。
   - 每次 `turn_step` 開始/結束由 `api.c` 設定/清除；API 直接呼叫 `turn_step` 的測試不設 override → 行為與現況完全一致。
2. `sim/include/api.h` + `sim/src/api.c`：
   - 新增無指標平坦 ABI：
     ```c
     int sim_step_forced_rolls(BattleState* st, const JointChoice* ch,
                               uint64_t packed_rolls, uint32_t count);
     ```
     `packed_rolls` 每個 nibble 存一個 0..15 roll（最多 16 個）；`count=0` 等同 `sim_step`。回傳碼與 `sim_step` 相同；非法 count>16 回 `SIM_ERR_ARGS`。
   - 設定 `_Thread_local` override、呼叫 `turn_step`、無條件清除（含錯誤路徑）；不新增結構欄位、不改 BattleState 尺寸/指紋（未啟用時）。
3. `bindings/sim.py`：
   - `Sim.step_forced_rolls(state, choice, rolls)` 接受 list/tuple[int]（0..15），pack 成 uint64 後呼叫；`rolls=[]` 等於 `step`。
   - 更新 `bindings/README.md` 與 ctypes argtypes。
4. `deploy/expectimax/shallow_search.py`（C0 完成後另案）：
   - 以 roll 向量呼叫 `sim_step_forced_rolls` 列舉（先單體/單次 damage 的 candidate；多 target/多擊用組合或 fallback 分支），`roll_branches` 僅留作 fallback。
   - 快取候選 pair 的 16-roll 期望值；報告改以精確期望而非分支平均。

### 2.3 驗收測試（C0）

- `sim/tests/test_api.c`：
  - forced roll=0/15 對單體 damaging move 的最終 HP 差分別等於 `sim_damage_preview` 的 `dmg_min/dmg_max`（需選招/能力使無其他變動或固定 PRNG 其餘事件；用既有校準隊伍）。
  - 同 seed + forced roll 序列重跑兩次，HP/state 逐 byte 相同。
  - `count=0` / `rolls=[]` 與原 `sim_step` 同 seed 完全一致（state + rollout 指紋不變）。
  - 多目標 spread（兩目標）依執行順序消耗 nibble 0、1；多擊招式依 hit 序消耗。
  - 執行緒安全：`rollout_batch` 並行使用不同 forced 序列時互不污染（OpenMP 下）；錯誤 count 不改變 state/PRNG。
- `bindings/test_bindings.py`：Python wrapper pack/unpack 與 forced=0/15 結果；`make test`、`make test-bindings`、`make sanitize-trap`、bench 吞吐無退化。
- c-sim-verifier 複驗後記錄；不改既有 `test_damage`/`test_turn` 期待數。

## 3. Tier C1：小型／低耦合機制（建議先做）

### 3.1 Steam Engine（abil 243，`regmd_legal=False`）

- Oracle：`data/vendor/pokemon-showdown/data/abilities.ts:4568-4573`（onDamagingHit Fire/Water → Spe +6）。
- 實作：`turn.c` `mon_apply_damage_event` 的 `default ability` switch 內、Water Compaction/Thermal Exchange 附近新增 `ABILITY_STEAMENGINE`：`mtype == TYPE_FIRE || TYPE_WATER` → `mon_change_boost(..., 4, 6)`（Spe index 4；cap +6 由 `mon_change_boost` 管）。
- 測試：新 OTS 校準案例（Fire/Water 命中 +6 Spe；其他屬性不觸發；Mold Breaker/ignore ability 不觸發）；法規上非 M-D legal 也要測試（full dex 鐵則）。
- 註：`shallow_search.unsupported_reason` 目前把 Steam Engine 當 unsupported；C1 通過後可移除（但 M-D 不會出現）。

### 3.2 Weather Ball / Terrain Pulse 動態 type/basePower（moves 311/805；Reg M-D legal）

- Oracle：`moves.ts:20699-20760`（Weather Ball：sunnydesolateland→Fire、rainprimordialsea→Water、sand→Rock、snow/hail→Ice；且有天氣時 basePower ×2）、`moves.ts:19272-19315`（Terrain Pulse：grounded 才有地形 type；Electric/Grassy/Misty/Psychic；有地形時 basePower ×2）。
- 實作位置：
  - `statcalc.c build_damage_input` 計算 `DamageInput.move.type_override`（或 `effects.c` 的 Type 事件，比照 Liquid Voice 集中路線）與 `base_power_override`（BasePower 事件）。
  - `turn.c effective_move_type()` 必須同步支援這些 override，確保所有 raw-type 消費端（Weakness Policy/absorb/redirect/onDamagingHit/節錄）一致（見 `lessons-coding-c §10` 的 Liquid Voice 教訓）。
  - `sed`/typechanger_exception：Weather Ball/Terrain Pulse 不被 Normalize/Aerilate 改型（已列 exception，保留）。
- 測試：四種天氣/四種地形 + 無天氣/無地形（Normal + 50）各自 damage oracle；grounded（Flying/Levitate/Air Balloon/Gravity/Roost）對 Terrain Pulse 影響；`test_damage` 案例數增加且 0 容忍；更新 `data/README.md` 近似清單（只改已修項目）。

### 3.3 Grounding 缺口（Gravity / Smack Down / Ingrain / Roost / Iron Ball / Gastro Acid）

- Oracle：
  - `sim/pokemon.ts`/`battle.ts` 的 `isGrounded()`（查詢 vendor grep `isGrounded`；實作前以現有 dist 對照），`moves.ts:7760` Gravity pseudo-weather duration 5（Persistent 7）、`moves.ts:16958` Smack Down、`moves.ts:9614` Ingrain、`moves.ts:15432` Roost、`moves.ts:6432` Gastro Acid。
  - 現有欄位：`FieldState.gravity_turns`（settings/state.h:173）已預留但 `turn.c` 未用；`VOL_GASTRO_ACID`(bit49)/`VOL_SMACK_DOWN`(bit50)/`VOL_ROOST`(bit11) 已存在；Ingrain 需新增 volatile bit（先查 ids.h §5 空位，不得碰已用 bit）。
- 實作：
  - `mon_is_grounded_ab()` 改接受 `(const BattleState* s, const MonState* mon, uint16_t ab_id)`（或新增 helper）：Flying type 在 `VOL_ROOST` 當回合失效？Showdown Roost 只移除 Flying type 的 grounded 判定（實際 grounding 在 `isGrounded` 檢查 `volatiles.roost`）；Gravity 使所有非 semi-invulnerable 的 active 視為 grounded？以 oracle `isGrounded` 為準（Gravity 會讓 Flying/Levitate/Air Balloon 接地；Smack Down/Ingrain/Iron Ball 接地；Gastro Acid 讓 Levitate 無效；Mold Breaker 由 damage input ability_id=0 處理）。
  - `Gastro Acid`：`state.h` 已有 `VOL_GASTRO_ACID`，但 `statcalc.c:249-253` 的 ability 抑制是 `mon_build_damage_input`；`mon_is_grounded_ab` 需用實際有效 ability（`ab_id`）而非 raw `current_ability_id`。
  - `Gravity`：填入 `field.gravity_turns=5/7`、onFieldStart 取消 Fly/Bounce/Skydrop/Telekinesis/Magnet Rise（依 oracle 逐項）；residual 倒數/清除與 Weather 事件排序（PRNG speedSort）照 dist；`mon_grounded` 讀 `gravity_turns>0`。
  - `Smack Down`：命中後加 `VOL_SMACK_DOWN` volatile 期間接地；清除/換場生命週期；`Ingrain` 新增 flag + residual heal 1/16 + grounded；`Iron Ball` 道具令 holder grounded；`Roost` 當回合 grounded（type 顯示仍 Flying？依 oracle）。
- 測試：grounded matrix（type/ability/item/weather? terrain? gravity/smack/ingrain/roost）；Gravity 對速度排序/PRNG 消耗案例（若 dist 有事件排序，需新增 multiturn oracle 案例）；`test_damage`/`test_turn`/`test_api` 加 checks；更新 `mon_grounded` 呼叫端（`statcalc.c:336-339`、`turn.c` 等）。

### 3.4 onFoeTryMove target-all 例外

- 盤點 `turn.c` Armor Tail/Queenly/Dazzling gate（`sim/src/turn.c` 附近）與 vendor `abilities.ts`/`moves.ts` 的 `onFoeTryMove`/`target === 'all'` 例外（perishsong/flowershield/rototiller 等），逐一依 oracle 補 conditioning；新增 oracle turn/api 案例。低風險、可與 C1 同批。

## 4. Tier C2：Encore / Disable / Taunt（選招限制，Reg M-D legal）

- Oracle：
  - `moves.ts:3651-3730` Disable：`onTryHit` 需 lastMove 存在、非 Z/Max/Struggle；volatile `disable` duration 5（若 target 尚未行動/來源非外部 active move 時 duration--）；禁用 `lastMove.id` 的 moveSlot；PP 用盡/換場清除。
  - `moves.ts:4730-4800` Encore：duration 3（若 !willMove 時 duration++）、需 lastMove 存在、非 failencore flag、對應 PP>0；`onOverrideAction` 將選擇覆寫為 encore move；residual PP<=0 提早移除。
  - `ids.h:353-355` 已有 `VOL_TAUNT/VOL_ENCORE/VOL_DISABLE`；`state.h:48-50` 已有 `taunt_turns/encore_info/disable_info`（bits 定義：剩餘回合/招式槽）；`MOVE_FLAG_FAILENCORE`（ids.h:176）已存在；`locked_move_slot`（state.h:44）目前無消費端（choice lock）。
- 實作：
  - status move dispatch（turn.c `MOVE_DISABLE/MOVE_ENCORE/MOVE_TAUNT` 分支）建立 volatile/counter、onTryHit 條件、onResidual 倒數與 PP 檢查、clearVolatile/switch out/transform 重置；與 `MOVE_FLAG_FAILENCORE` 互動。
  - 動作合法性：`sim_legal_actions` 與 `turn_step` 驗證需反映 Encore/Disable/Taunt 效果：Encore 時只允許 encore move（或 onOverrideAction 自動改寫？依 Showdown request `disabled` 與 override 語意）；Disable 遮罩被禁 moveSlot；Taunt 遮罩 status category moves；不硬禁一般合法招式（機制性限制）。
  - `effective_move_type`/PP 消耗/`last_move_id` 記錄不變；注意 `last_move_id` 目前僅在 `mon_move_id` 等消費，需確認 `moveUsed` 寫入點與 Transform/Encore 互動（`lessons-coding-c §11`）。
  - 資料管線：`replay_to_sim.py` 目前對 Encore 無目標 move 以 `JOINT_NONE` pass 近似（見 map-data-pipeline §7）；C 完成後需保留 parser 讀 `|move|`/`|cant|`/`-start`/`-end` 的 volatile 狀態，移除 meta approximations 並加測試；重建資料需另案（不得未預註冊改訓練資料）。
- 測試：api `legal_actions` mask 驗證（Encore 只出該招；Disable 排除該格；Taunt 排除 status；PP=0 自動清；換場/Transform 清）；turn/multiturn oracle 案例（含 duration 與 `willMove` 時序、PRNG 消耗）；`test_replay_to_sim`/`test_parse_replay` 更新；`shallow_search.unsupported_reason` 移除 Encore/Disable move 檢查（能力仍保留清單）。

## 5. Tier C3：Illusion（abil 149，Reg M-D legal）

- Oracle：`abilities.ts:2056-2094`（onBeforeSwitchIn 找隊伍最後一隻非 fainted 的隊友、複製 species/details；onDamagingHit 破功；onEnd 若 !beingCalledBack 以 `|replace|` 恢復；onFaint 清除）；`sim/pokemon.ts` 的 `illusion`/`getUpdatedDetails`/`getSpecies` 查詢（實作前 grep `illusion` 全部消費端）；`data/vendor/.../battle.ts` 的 details/species 顯示。
- 狀態設計（ABI 需審慎）：
  - `MonState` 尾部新增欄位（如同 M3f Transform）：`uint8_t illusion_active`、`uint8_t illusion_team_idx`（指向同側隊伍最後被冒充者 team idx；0..5 或 0xFF）——不改變既有欄位位移，BattleState 尾端變大 → 需同步 `_Static_assert`、`sim/tests/api_teams.h`、`bindings/sim.py _assert_abis()`、rollout 指紋（`0x6A1B5E42` 起算新值）。
  - 或先評估是否可把 `illusion_team_idx` 塞進 `MonState` 尾部現有 padding/bitfield；請依 `lessons-coding-c §3` 實測 offset 再定。
- 實作：
  - `turn.c` switch-in / battle_start 時設定 illusion；damaging hit（含非致命、需大於 0 傷害）清除並設 `MON_PERM_ILLUSION_BROKEN`（bit62 已有）；換場/faint/clearVolatile 清除。
  - `encode.c`：OTS/CTS 輸出都必須讓對手看到假冒 species/forme/type? 依 Showdown details/getSpecies 實際行為（先查 `pokemon.ts` `getSpecies()`/`getUpdatedDetails`；避免猜測）。若只改顯示 species/forme 而不改實際 stats/moves，需在 encode 層與 turn 層一致，保持 `OBS_ID_DIM=234`/`OBS_FLOAT_DIM=336` 不變（鐵則 #1）；`revealed_moves`/RevealTracker 行為同步測試。
  - `shallow_search` 的 `unsupported_reason` 移除 Illusion 需在 encode/模型 parity 驗證後。
- 測試：turn/api case（Hit 前後 species/type/ability 顯示與破功；switch out/onFaint；與 Transform/Imposter 互動）；encode OTS/CTS snapshot；replay_to_sim/replace 歸戶既有測試維持；c-sim-verifier 全套 + 指紋更新。

## 6. Tier C4：Commander（abil 279，Reg M-D legal）

- Oracle：`abilities.ts:604-643`（onAnySwitchInPriority -2 / onStart/onUpdate；doubles、Tatsugiri + Dondozo；queue.cancelAction；addVolatile commanding/commanded）；`conditions.ts:813-847`（commanded: Dondozo +2 Atk/SpA/Spe/Def/SpD、trapped、onDragOut false；commanding: Tatsugiri onBeforeTurn cancelAction、onInvulnerability false、trapped、onDragOut false）。
- 狀態/行為：
  - 需要表達「Tatsugiri 在場但 commanding（不能被選為目標、不能行動、雙打佔位仍存在？）」或 Showdown 是否把其 active slot 視為隱藏？實作前以 oracle 實測：`getAllActive`/`hitStepInvulnerabilityEvent`/`isGrounded` 對 commanding 的處理；C `active_slots` 保持兩個 slot（Tatsugiri 仍 active）但 `turn.c` 目標選擇/filter 排除 commanding 並 `legal_actions` 使其 pass/cancel、`encode` 與 replay resync 對齊。
  - 用 `VOL_COMMANDER_ACTIVE` bit54 或新增 bits 追蹤 Dondozo commanded 與 Tatsugiri commanding 的配對；onSwitchIn 設定、onUpdate 解除（Dondozo fainted/switch out）；`mon_apply_damage_event` / action target loop 跳過 commanding；`mon_change_boost` +2 all stats at start。
  - 實作順序先做 `onStart` 與基本 immune/不動作/boost；再處理 switch/drag/transform/faint 邊界；資料管線 `replay_to_sim`/`parse_replay` 對 Commander event 對齊（`-activate ... Commander` / `|cant|` 等），更新 `meta_json.approximations`。
- 測試：oracle turn case（Dondozo+Tatsugiri 首發/換入、boost、被 target 跳過、換場/擊倒解除）；VGC 真實 replay smoke；`shallow_search.unsupported_reason` 移除 Commander。

## 7. Tier C5：Neutralizing Gas（abil 256，非 Reg M-D legal；全圖鑑預留）

- Oracle：`abilities.ts:2905-2969`；`sim/pokemon.ts:879-898` `ignoringAbility()`：active 時除 Ability Shield、無 Ability Shield 的 Gastro Acid/cantsuppress/Transform notransform/commanding 例外外全部抑制；onEnd 時 speedSort 重新啟動 abilities（PRNG 洗牌！）。
- 實作策略（最跨切，最後做）：
  1. 先建立**單一有效特性判定入口**，取代散落的 `mon_ability_ignored`/`mon_ability_active`/`current_ability_id` 直讀；納入 Gastro Acid、Neutralizing Gas、Ability Shield、Mold Breaker 例外、`cantsuppress`、Transform、commanding。
  2. 在 `statcalc.c mon_build_damage_input`、`effects.c`、`turn.c` 所有 ability hook/check 改讀有效 ability；`encode.c` OTS/CTS 對對手特性是否顯示仍抑制中（依 oracle）。
  3. `turn.c` switch-in 建立/結束 Neutralizing Gas：onSwitchIn 事件；onEnd 依 speedSort 排序（PRNG 消耗）重新啟動；新增/使用 BattleState reserve bit 或 tail flag 標記 `ng_active`（評估不改 ABI vs tail extend；若 tail extend 同步指紋/bindings）。
  4. 測試：Gastro Acid/Ability Shield/Transform/commanding/Weather ability 重新觸發與 PRNG 消耗、sanitize/trap、rollout 指紋；因非 M-D legal，可先跳過 live 校準但必須全圖鑑合法測試（鐵則 #1）。
- 風險：容易改變現有 PRNG 串流（onEnd speedSort）；必須獨立 batch、完整 oracle case 與 c-sim-verifier；未完成前維持 `shallow_search.unsupported_reason` 保留 Neutralizing Gas。

## 8. Tier C6：資料管線與搜尋清理（各 C batch 通過後）

- `data/scripts/replay_to_sim.py` / `parse_replay.py`：
  - C2 Encore/Disable 完成後移除 `Encore` 強制無目標 pass 近似與相關 warning；補 `|cant|`/volatile tracking 測試。
  - C3 Illusion / C4 Commander 完成後，移除 `data/README.md:102-106` 對應近似註記與 `meta_json.approximations` 條目；重跑 `test_parse_replay.py`、`test_replay_to_sim.py`、`test_build_bc_dataset.py`。
  - 不自動重訓或改訓練資料/gate；任何資料重建需另案預註冊。
- `deploy/expectimax/shallow_search.py`：
  - C0 完成後把 `roll_branches` 分支平均替換為精確 roll 列舉（保留 fallback）；C2/C3/C4 完成後逐步縮小 `unsupported_reason` 集合；更新測試與 `deploy/README.md`。
  - 保留 value 校準診斷（`diag_search_value.py`）作每次 ablation 前置；未達 gain gate 不設 `shallow_search=True` 預設。
- **C6 完成狀態（2026-12-23）**：`deploy/expectimax/shallow_search.py` 單一 damaging roll 以 `step_forced_rolls` 精確列舉 0..15（無 roll 單步；多目標/多擊/未知 roll 數保守 fallback `roll_branches`）；`_UNSUPPORTED_ABILITY_NAMES`/`_UNSUPPORTED_MOVE_NAMES` 清空；`replay_to_sim.build_choice` 對 log 無目標 explicit-target 招式補合法預設目標（不再 pass 近似/警告）；`data/README.md` 與 `build_bc_dataset.py` meta/README 移除 C2–C5 已修近似；測試 shallow 7 / replay_to_sim 21 / parse_replay 14 / build_bc 6 / eval_cross_team 7 全 PASS，未重訓/未改 gate。

## 9. 驗證與交付規則（每批）

1. 先讀對應 oracle 行號與 `.okf/lessons-coding-c.md`；更新 `map-sim-engine.md` 的職責/影響矩陣（新欄位/flag/API）。
2. 實作最小 batch（一個機制或一組同源機制），不得與 BC 訓練、gate、live 混 commit。
3. 加 C 測試：`sim/tests/test_api.c`/`test_turn.c`/`test_damage.c` 或 `tests/cases/*`；若改結構體 → 同步 `_Static_assert`、`bindings/sim.py _assert_abis()`、`sim/tests/api_teams.h`、`test_bindings.py`、rollout 指紋；若改 encode → `test_encode.c` 與 `OBS_SCHEMA_VERSION`/維度檢查。
4. 本機：`cd sim && mingw32-make test && mingw32-make sanitize-trap && mingw32-make test-bindings`（Windows 無 ASAN runtime，Linux/CI 才跑 sanitize）；bench 1T/4T/8T 無顯著退化。
5. 交 `c-sim-verifier` 複驗 PASS；回寫 `.okf` 教訓 + `docs/WORKLOG.md`（用 `worklog_prepend.py`）。
6. 回滾：每批獨立 commit；若 PRNG/校準失敗撤回該批，不影響其他機制。

## 10. 建議順序與里程碑

| 順序 | 內容 | 風險 | 阻塞 |
|---|---|---|---|
| C0 | forced damage-roll API + bindings + tests | 低（不改 layout，預設路徑不變） | 淺層搜尋精確 roll 列舉 |
| C1a | Steam Engine + Weather Ball/Terrain Pulse + onFoeTryMove 例外 | 低-中 | 搜尋 fallback、資料近似 |
| C1b | grounded 缺口（Gravity/Smack Down/Ingrain/Roost/Iron Ball/Gastro Acid） | 中（PRNG/事件排序） | terrain/grounded 判定一致 |
| C2 | Encore/Disable/Taunt + legal_actions | 中 | 選招限制、資料管線近似 |
| C3 | Illusion | 中-高（encode/顯示/ABI） | 搜尋 fallback、OTS/CTS parity |
| C4 | Commander | 高（active slot/目標/編碼） | 搜尋 fallback、VGC 真實隊伍 |
| C5 | Neutralizing Gas | 高（全域特性抑制 + PRNG） | 未來賽季全圖鑑 |
| C6 | 資料管線/搜尋清理與重跑 | 中 | 下次資料重建前 |

> 本文件只規劃；實際改 `sim/` 前每個 batch 仍需各自程式碼審查與 c-sim-verifier 驗證。
