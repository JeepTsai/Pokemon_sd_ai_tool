# map-sim-engine — C 引擎功能樹（sim/）

> 對象：任何要動 `sim/` 的任務。先看懂這棵樹，再改代碼。
> 「改這個檔 → 必跑什麼 → 會影響誰」全在本檔。歷史錯誤教訓見
> lessons-coding-c.md；Showdown 行為事實見 oracle-notes.md。

## §1 翻譯單元職責表

| 檔案 | 職責 | 上下游關鍵契約 |
|---|---|---|
| `src/rng.c` | Gen5 LCG（Showdown 1:1）＋PCG32（生產） | `SimRng` union 16B；**校準一律走 gen5**；M3d-OPEN-1 已關閉（不移植 sodium） |
| `src/staticdb.c` | `staticdb.bin` 載入器 | 只讀不寫；schema 版本檢查（現 = 2）；CRC32 自檢 |
| `src/statcalc.c` | 能力值實算、`mon_is_grounded`、速度 | CL stat points 制（非 EV/IV 公式）；`mon_calc_speed` = champions 覆寫（TR 取負） |
| `src/damage.c` | 傷害公式（getDamage/modifyModify 1:1） | **純函式**：不得改動任何輸入狀態；4096 定點；roll_idx = 15 - random(16) 鏡像 |
| `src/effects.c` | 傷害相關 hook（特性/道具/場地倍率） | 依 staticdb `event_mask` 快速跳過；**fast-path 修改 = B11 事故區** |
| `src/turn.c` | 回合引擎（佇列/排序/執行/residual）＋M3e 入場事件/道具觸發＋M3f Transform/Imposter＋M3g Wide Guard/Quick Guard | 全專案最大檔；PRNG 每一骰對齊 dist（B4/B7 事故區）；`battle_start()` = Showdown `start` 開局（lead SwitchIn/特性/場地/Update/endTurn），`sim_reset` 已呼叫；M3f `mon_transform_into/mon_clear_transform` 複製/還原 species/types/ability/stats/boosts/moves/pp（HP 不動），招式消費端統一讀 `mon_move_id()`（`trans_moves` 或 `cfg.moves`）；M3g `side_turn_flags`（WideGuard 擋 allAdjacent/allAdjacentFoes、QuickGuard 擋 effective priority>0.1，priority 3/allySide、onTry willAct、onHitSide stall 無條件計數、residual 清除；`SIDE_COND_VARIANTS` 6/7；N2：Unseen Fist/Piercing Drill contact HitProtect bypass、breaksProtect 於 accuracy 後移除 Protect volatile/guard side flag/target stall，`MOVE_SPARE_BREAKSPROTECT` spare[0] bit 0x10） |
| `src/api.c` | C API 邊界：`sim_reset`/`sim_step`/`sim_legal_actions`/`replace_apply/commit`/`sim_rollout_batch`/`sim_encode*`/`sim_damage_preview`（唯讀傷害/命中預覽；含參數界檢、執行緒私有狀態） | `api.h` 是 `bindings/sim.py` ctypes 鏡像契約；`sim_rollout_batch` 指紋 = `test_api` 釘死值；改 API/結構佈局必同步 bindings `_assert_abis()`＋指紋；`DamagePreview` 12B 已入 ABI 鎖 |
| `src/encode.c`（`include/encode.h`） | 觀測編碼 schema 1：ids[234]／floats[336]（M4） | **OTS vs CTS 唯一遮罩真相源**：`is_ots=1` 照實（對手不寫 pp）；`is_ots=0` 對 `foe_cts` 依 `revealed_moves` bits0..3 招式/bit4 道具/bit5 特性/bit6 太晶閘控；`cts_mon_visible` = active／fainted／reveal!=0；己方不遮罩（`is_ally`）。schema 變更 → `OBS_SCHEMA_VERSION`＋訓練端 `MON_ID_SPECS`/維度＋重產資料集 |

## §2 依賴方向（改動傳播）

```
ids.h ──→ state.h ──→ staticdb.h ──→ damage.h ──→ effects.h ──→ turn.h
   │                                                      ↑            │
   └── registry_ids.h（生成物）          damage.c/effects.c ─┘     turn.c
```
- `ids.h` / `state.h` 是**根**：動了 = 全樓重新編譯 + ABI 審查（§3）。
- `damage.c` 純函式契約：turn.c 負責把 MonState「解析」成 DamageInput
  並在事後回寫（Stellar 首增幅、boosts 變化）——**damage.c 內部回寫狀態 = bug**。
- `effects.c` 讀 `staticdb` 的 `event_mask`；新增效果時須同步
  `build_static_db.py` 的 hook 提取編碼（map-data-pipeline §3）。

## §3 ABI 契約（state.h / staticdb.h）

- `_Static_assert` 鎖定的尺寸：`VolatileCounters 18`（17 資料 + 1 pad
  ——2026-12-18 M3d-2 批六二 last_move_target 吸收原 pad byte，尺寸不變）、
  `MonConfig 32`、`MonState 128`（M3f Transform 尾端 +16B：transformed/pre_*/saved_pp/saved_maxpp/trans_moves；原 112）、`SideState 16`、`FieldState 8`、
  `BattleState 1632 ≤2048`（M3f 隨 MonState×12 增大；原 1440）、`SpeciesEntry 28`、`MoveEntry 28`（schema 2）。
- 尾部擴充允許；**改既有欄位語意/位移 = 推翻 = 禁止**。M3f ABI 變更同步：
  `bindings/sim.py` `_assert_abis()`、`sim/tests/api_teams.h`/`test_api.c`、`bindings/test_bindings.py`；rollout 指紋因 BattleState FNV 佈局改為 `0x6A1B5E42`（原 `0x6B9D425E`）。
- `staticdb.bin` 佈局 = `build_static_db.py` 的 `struct.pack` 逐欄位鏡像：
  改任一端必須同時改另一端 + `STATICDB_SCHEMA` 遞增 + 重跑 build +
  `test_staticdb` 過。
- 案例格式（cases/*.txt）= 產生器與 test 解析器的三方契約
  （map-data-pipeline §4）。

## §4 修改影響矩陣（動手前查這張表）

| 你改了… | 必跑 | 會影響的案例群 |
|---|---|---|
| `rng.c` gen5 任何行為 | `make test` 全套 | **全部**（PRNG 串流 = 校準根基） |
| `staticdb.h`/`build_static_db.py` 結構 | 重跑 build → `test_staticdb` → 全套 | staticdb 189 斷言 + damage 409 案例 |
| `damage.c` 公式 | `test_damage`（409/13056）→ `test_turn` | damage 409 + turn 全部含傷害案例 |
| `effects.c` hook | `test_damage` + `test_turn` | 對應 hook 的 abs_*/wx_*/ter_* 案例 |
| `turn.c` 佇列/排序 | `test_turn`（turn checks=12558） | **全部**（順序 = PRNG 消耗序） |
| `turn.c` residual | `test_turn` | Stt/Sld/Fld 差分全部 + b4/b5/b6 群 |
| `turn.c` 入場/道具觸發（M3e） | `test_turn` multiturn（43 案 / 11736 checks）＋ `test_api`（rollout 指紋 E1830608） | 案例 25–43；`S0`/`Itm` 行＋generator remap；擊倒替補 commit 走完整 instaswitch/runSwitch 流程 |
| `turn.c` 效果層 batch 2（M3e-b2） | `test_turn` multiturn（85 案 / 19678 checks）＋ `test_api`（rollout 指紋隨 M3f ABI 改 `6A1B5E42`）＋ `test-bindings` | 案例 `mt_b2_*`（42 案）：樹果/抗性果/Weakness Policy/Adrenaline Orb/Rocky Helmet/Rough Skin/Iron Barbs/Focus Band/King's Rock/Scope Lens/Wide Lens/Bright Powder/Zoom Lens/Compound Eyes/Hustle/No Guard/Eviolite/Air Balloon/Sheer Force+Life Orb/Booster Energy(lead+晴天延遲)/Shield Dust+Covert Cloak/Inner Focus+Steadfast；Static/Poison Touch(Pads+fainted source)/Effect Spore+Safety Goggles/Stamina/Weak Armor/Berserk/Moxie/Mold Breaker/Regenerator/Natural Cure/Trace/Download/Protosynthesis/Quark Drive/Swift Swim/狀態免疫/多目標 DamagingHit order、secondary.self vs Covert Cloak/Shield Dust；`SpeciesEntry.species_flags` bit4 NFE、`AbilityEntry.effect_flags` bits3/4 notrace/failskillswap、`MoveEntry.spare[0]` MOVE_SPARE_*（含 SECONDARY_SELF）/`spare[1]` self boosts（build 格式 `<...IIBBBB` 明確寫 spare） |
| M3f Transform/Imposter（`turn.c`/`state.h`/`encode.c`） | `make test`（api 103/encode 63）＋`sanitize-trap`＋`test-bindings`；資料管線 `test_replay_to_sim.py` 18＋`test_build_bc_dataset.py` 6 | 複製/失敗條件對照 `pokemon.js:890-977`；`mon_move_id()` 全消費端；pipeline 端 `-transform` reveal 歸戶目標物種（side+species）、`RevealTracker` 變身招式位元保守清 0、pivot 換人 `_clear_transform_mon()` 還原；已知未建模：Illusion 失敗條件、`notransform` ignoringAbility、preAbility vs baseAbility（見 WORKLOG 2026-12-21 複驗） |
| `state.h` 欄位 | 全套 + sanitize-trap | 全部；需同步：產生器 dump 欄位、test 解析器、`bindings/sim.py` 鏡像與 `_assert_abis()` |
| 案例格式行 | 產生器 + C 解析器**同一次交付** | 對應案例檔全部重生成 |

## §5 volatile_flags 位元表（ids.h §5）——動 bit 前先查佔用

- 分區 A（bit0..23）回合性易變：protect 家族 0..4、endure 5、flinch 6、
  followme 7、ragepowder 8…
- 分區 B（bit24..42）狀態性：confusion 24…
- 分區 C（bit43..51）持久：protosynthesis 43、quarkdrive 44、flashfire 45…
- **PERM 旗標區**（fainted/tera…）：Stt dump 以遮罩排除比對——新增 PERM bit
  需同步 test_turn.c 的遮罩。
- 產生器 `VOLBITS` 映射表（gen_turn_cases.mjs / gen_multiturn_cases.mjs）
  必須與 C 位元表同步；未映射 volatile 在產生器直接 throw（防呆已有）。

## §6 命名與結構慣例（新代碼遵循）

- 常數前綴：`TA_`（action）、`VOL_`（volatile bit）、`STATUS_`、
  `MOVE_FLAG_`、`ABILITY_`（registry_ids.h 生成）、`TARGET_`。
- 函式：`mon_*`（個體級）、`turn_*`（回合級）、`residual_*`、
  `build_damage_input`/`mon_build_damage_input`（解析層）。
- 實作註解必帶：dist 函式+行號、複驗員編號（「複驗員 B4」）、
  champions 覆寫說明。無註解的行為改動會被複驗員要求補。

## §7 Python bindings 與 encode/API 快速定位（2026-12-21 補）

| 項目 | 檔案 | 契約／測試 |
|---|---|---|
| Python ↔ C 綁定 | `bindings/sim.py`（`Sim`/`MonConfig`/`JointChoice`/`encode`/`legal_actions`/`rollout_batch`） | import 即 `_assert_abis()`：13 結構 size 鎖（MonConfig 32B、MonState 128B、BattleState 1632B、EncodedObservation 2280B）；`bindings/test_bindings.py`（`make test-bindings`） |
| 綁定說明 | `bindings/README.md` | ctypes 零拷貝 structured dtype；`Teams.A/B` 與 `sim/tests/api_teams.h` 逐 byte 相同；256 場 rollout 聚合指紋 `0x6A1B5E42`（M3f ABI 佈局更新） |
| C API／rollout | `sim/include/api.h`、`sim/src/api.c`、`sim/tests/test_api.c` | 無狀態 step；`replace_apply/commit`；批次 OpenMP rollout |
| 觀測編碼 | `sim/include/encode.h`、`sim/src/encode.c`、`sim/tests/test_encode.c` | schema 1；訓練端 `training/bc/train_bc.py` 的 `OBS_ID_DIM=234`/`OBS_FLOAT_DIM=336`/`MON_ID_SPECS` 必須同步 |
| 觀測遮蔽管線（暫代） | `data/scripts/replay_to_sim.py`（`RevealTracker` 逐回合寫 `state.revealed_moves`）、`data/scripts/build_bc_dataset.py`（`is_ots`） | C 引擎尚未事件驅動寫入 `revealed_moves`；變更 encode 遮罩契約需同步兩端並重跑 `test_encode`/`test_build_bc_dataset` |
| 編譯入口 | `sim/Makefile`（`dll`/`test`/`test-bindings`/`sanitize-trap`）、`sim/bench/bench_throughput.c` | 改 `sim/` 後依 AGENTS 跑 c-sim-verifier（minitest/校準/吞吐） |


## M3g N2b（2026-12-21）：Liquid Voice／Last Respects／Armor Tail

- sim/src/statcalc.c::build_damage_input：
  - Liquid Voice(204)+MOVE_FLAG_SOUND → DamageMove.type_override=TYPE_WATER。
  - Last Respects(852) → ase_power_override = 50 + 50 * fainted allies
    （attacker side species_id != 0 且 hp==0 或 MON_PERM_FAINTED）。
- sim/src/turn.c：
  - effective_move_type() 集中 ModifyType 後型別，覆蓋 redirect/TryHit
    absorb/onDamagingHit/Levitate/Weakness Policy（Gale Wings priority 保持
    raw type）。
  - Armor Tail(296) TryMove gate：對手有效 Armor Tail 且 effective
    priority>0.1、目標在其側 → cant（PP 已扣、FakeOut onTry 前）。
- 測試：sim/tests/test_api.c §7 共 126 PASS；rollout 指紋 6a1b5e42；
  sanitize-trap/dll/bindings 26 PASS。

## M3g N2c（2026-12-23）：priority-block parity（Psychic Terrain / Queenly Majesty / Dazzling）

- `sim/src/turn.c` Armor Tail `onFoeTryMove` gate（約 2677 行）擴充為 `ABILITY_ARMORTAIL || ABILITY_QUEENLYMAJESTY || ABILITY_DAZZLING`（side-wide、resolve_priority_x10 > 1、ignored/mold 檢查同前）；Dazzling 不在 Reg M-D mask，但引擎支援。
- `turn.c` `hitStepTryHitEvent` 階段 1（priority-4 Wide/Quick Guard 後、priority-3 Protect 家族前）新增 Psychic Terrain `onTryHit`: `field.terrain==TERRAIN_PSYCHIC && resolve_priority_x10>1 && mv->target!=TARGET_SELF && tgts[i].side!=act->side && !(volatile_flags & VOL_SEMI_INVULNERABLE) && mon_grounded(target)` → blocked（alive=0；PP 已扣、無傷/無 secondary、無 PRNG）；foeSide 由外圈 `foe_side_move` 排除。
- `sim/tests/test_api.c` §7 新增 10 checks（grounded Fake Out 擋、Flying target 不擋、Queenly Fake Out/Prankster Spore、Dazzling override）；test_api **145 PASS**；全套 staticdb 189、damage 409/13056、turn 12558、multiturn 19678、api 145、encode 63；sanitize-trap PASS；bench 1T/4T/8T 11744/33333/57803 g/s、agg_fnv c192ac2 不變。
- 已知未建模（沿用原註）：`mon_grounded` 未含 Gastro Acid/Mold/重力/Ingrain/Smack Down/Iron Ball/Roost；onFoeTryMove 對 perishsong/flowershield/rototiller target-all 例外未細分；Windows 無 ASAN runtime（僅 trap）。


## §8 C0 forced damage-roll API（2026-12-23，c-sim-verifier PASS）

- `sim/include/api.h`：`sim_step_forced_rolls(BattleState*, const JointChoice*, uint64_t packed_rolls, uint32_t count)`；nibble i = 第 i 個傷害 roll_idx（0..15），最多 16 個；`count=0` 等價 `sim_step`，`count>16` 回 `SIM_ERR_ARGS` 且不得動 state。
- `sim/src/turn.c`：兩個 roll 消費點（一般傷害 step、混亂自傷）先消耗自然 `gen5_random(&s->rng.gen5, 16u)`，再取 `_Thread_local` override；setter 防禦性 clamp `count<=16`；`api.c` 呼叫前 set、返回前無條件 clear。不改 BattleState layout/尺寸（1632B）、不改未啟用時行為與 rollout 指紋 `0x6A1B5E42`。
- 注意語意：PRNG draw parity 只在控制流不變時成立（若強制 roll 改變 KO/樹果/Sturdy 分支，後續事件抽數自然不同）。
- 測試：`test_api` §7b（PASS=153 總計；含 preview min/max、spread nibble 順序、count=0 parity、count>16 保狀態、count=16 殘留 nibble 清除、natural vs forced RNG raw parity）；`test_bindings.py` 28 PASS（wrapper forced 0/15、invalid roll 16）；`sanitize-trap` 全 PASS；bench 1T 11.3k / 4T 33.6k / 8T 57.5k games/s（無顯著退化）。
- 未做：無人呼叫端（`deploy/expectimax/shallow_search.py` 尚未切到精確列舉，仍為 RNG branches fallback）；C1+ 機制見 `.opencode/plans/009-c-sim-deferred-mechanics-and-roll-api.md`。


## §9 C1a Steam Engine / Weather Ball / Terrain Pulse（2026-12-23，c-sim-verifier PASS）

- `turn.c run_damaging_hit_handlers` default ability 新增 `ABILITY_STEAMENGINE`（abilities.ts:4568）：Fire/Water 命中 → Spe +6（`mon_change_boost(..., idx4, 6)`；受既有 Gastro Acid/Mold Breaker target guard 管）。
- `effective_move_type(const BattleState*, const MonState*, const MoveEntry*)`：Weather Ball（moves.ts:20699；sunny/harsh→Fire、rain/heavy→Water、sand→Rock、snow→Ice）與 Terrain Pulse（moves.ts:19272；terrain!=NONE 且有效 grounded→Electric/Grassy/Psychic/Misty）typed；5 個 turn.c 呼叫點傳 state；Liquid Voice 保留。`statcalc.c build_damage_input` 同步設 `type_override` 與 `base_power_override=100`（天氣/地形存在時；無則 Normal 50）。
- C1a N1/N2 修正：`statcalc.c mon_is_grounded_ab` 加 `ABILITY_EELEVATE`；`turn.c mon_grounded` 對 Gastro Acid 抑制 Levitate/Eelevate 做 grounded consistent；Ground TryHit Levitate 免疫含 Eelevate。
- 未建模（列 C1b）：`effectiveWeather` 天氣抑制（Cloud Nine/13、Mega Sol/314、Utility Umbrella/410）；Gravity/Smack Down/Ingrain/Roost/Iron Ball/Gastro Acid 全量 grounding 缺口（`field.gravity_turns`/`VOL_SMACK_DOWN`/`VOL_ROOST` 已有欄位未消費）；onFoeTryMove target-all 例外。
- 測試：`test_api` §7c 8 checks（Weather Ball 四天氣 type map + BP×2 + rain Weather Ball→Steam Engine、Ice Beam 不觸發、Terrain Pulse grounded/flying/none、Gastro Acid Levitate grounded、Eelevate not grounded）；total PASS=161；`test_bindings` 28 PASS、trap PASS、bench ~11.1k/34.2k/56.3k g/s（無顯著退化）、rollout 指紋不變。


## §10 C1b grounding：Gravity / Smack Down / Ingrain / Roost / Iron Ball / Gastro Acid（2026-12-23，c-sim-verifier 複驗）

- `sim/include/ids.h`：bit55 原未使用 `VOL_TYPELESS_LOST` 改為 `VOL_INGRAIN`（section B 換場清除，無其他引用）。
- `sim/src/statcalc.c mon_is_grounded_ctx(s, mon, ab_id)`（原型在 `turn.h`）：`s->field.gravity_turns>0`、`VOL_INGRAIN`、`VOL_SMACK_DOWN`、`ITEM_IRONBALL` 強制接地；Flying type（無 `VOL_ROOST`）、有效 `ABILITY_LEVITATE/EELEVATE`、`ITEM_AIRBALLOON` 不接地；`s` 可 NULL（wrapper 仍判非 field 條件）。`build_damage_input` Terrain Pulse/grounded 欄位使用 ctx。
- `mon_build_damage_input` Roost：移除 Flying 型別（types/base_types compact filter；純 Flying→Normal）；覆蓋一般/STAB/Weakness Policy（turn.c `move_type_mod_vs` 同步跳 Roost Flying）；Smack Down `flying_like` 排除 `VOL_ROOST`（B1）。
- `turn.c` 移動效果（specials in phase C）：`MOVE_GRAVITY`（gravity_turns=5，Persistent=7，重施 fail；residual field kind5 scond3 order27/sub2 倒數）、`MOVE_GASTROACID`（cantsuppress/Ability Shield/已存在 fail，否則 VOL_GASTRO_ACID）、`MOVE_INGRAIN`（已存在 fail，否則 VOL_INGRAIN；residual kind6 heal order7/sub2）、`MOVE_SMACKDOWN`（命中 Flying/active Levitate/Eelevate 且非 Iron Ball/Ingrain/Gravity → VOL_SMACK_DOWN）、`MOVE_ROOST`（heal 成功且非 MON_PERM_TERA → VOL_ROOST）。
- Residual：Roost 專屬 kind3 handler `order=25/sub_order=2`（不可與 order0 volatile 併組——verifier B1 PRNG 多 1 draw）；Ingrain `order7/sub2`。
- Gravity accuracy：`turn.c hitStepAccuracy` 與 `api.c preview_hit_pct(s,...)` 在 ability modifier 前加 `6840/4096` chain。
- 測試：test_api §7d 13 checks（grounding previews Gravity/Smack/Roost/Iron Ball/Ingrain 0→26；Gravity move turns=4；Smack/Gastro/Ingrain volatile；Roost heal 45→136/182；Roost Ice weakness 135→68；Gravity Zap Cannon acc50→83；Smack Down skips Roost target）；total PASS=174 FAIL=0；test_bindings 28 PASS、trap PASS、rollout 指紋不變。
- 已知殘留（N/後續）：Gravity-flag 招式禁用/onBeforeMove/onFieldStart 取消 volatiles/onFieldEnd；Ingrain trapped/onDragOut/onCopy；Smack Down fly/bounce/magnetrise 取消/onRestart；Roost/Wonder Guard raw `current_types` 少數消費端（N2，Shedinja 等非 M-D legal）；Weather suppression（Cloud Nine/Mega Sol/Utility Umbrella）另案。


## §11 C1c weather suppression / Gravity flag / onFoeTryMove / Roost type boundaries（2026-12-23，c-sim-verifier PASS）

- `DamageField` 尾端新增 4 bytes：`weather_suppressed`、`attacker_megasol`、`attacker_umbrella`、`defender_umbrella`（zero default 保持舊 test_damage 語意）。
- `statcalc.c` 公開：`mon_weather_suppressing`（Cloud Nine 13/Air Lock 76，非 fainted/Gastro）、`field_effective_weather`、`mon_effective_weather(s,mon,mega_sol)`（Mega Sol→sunnyday；Utility Umbrella 忽略 sun/rain/harsh/heavy）。速度技能/Weather Ball/Terrain Pulse/Protosynthesis/Booster Energy 全走 effective weather。`build_damage_input` 亦填入 attacker/defender ally ability（Gastro 有效特性）與 ally speed（Flower Gift/Friend Guard wiring）。
- `effects.c`：Mega Sol `onWeatherModifyDamagePriority 1` 為 fastExit（只套 sunnyday 一次，不再套 raw weather condition）；sunny/rain/desolateland/primordialsea 的 damage modifier 依 attacker/defender effectiveWeather；Snow Def/Sand SpD/Flower Gift Atk/SpD、Orichalcum/Solar Power/Sand Force 全部改 effective weather。
- `turn.c`：Cloud Nine/Air Lock switch-in Start 與 switch-out/faint End 跑 `run_weather_change_event`（Gastro Acid onStart 也呼叫 `mon_ability_end_volatiles` + WeatherChange；Gastro 清 Protosynthesis/Quark/FlashFire/Unburden volatile）。Residual weather：sand/snow 在 Cloud Nine/Air Lock 抑制時跳過整個 eachEvent('Weather') speedSort＋Update；sun/rain 保持無條件。
- Gravity：`fill_action_mask` 與 `turn_step` 驗證排除 `MOVE_FLAG_GRAVITY`（-3），TA_MOVE BeforeMove priority 6 中止且不扣 PP；Ingrain 加 `VOL_TRAPPED`，mask 排除 switch、硬送 switch -3。
- onFoeTryMove Armor Tail/Queenly Majesty/Dazzling：target==all 除 perishsong/flowershield/rototiller 外不處理；例外且 priority>0.1 一律 blocked。
- Roost: `move_type_mod_vs` 與 Wonder Guard 對純 Flying+Roost 補 TYPE_NORMAL。
- 測試：§7e 18 checks（total test_api PASS=192）；trap/bindings/bench PASS；rollout 指紋 0x6A1B5E42 不變。
- 殘留 N：Gravity/Smack Down 取消 semi-invulnerable（Fly/Bounce/Magnet Rise/Telekinesis，C 未建模）、Ingrain onCopy/drag-out、weather residual per-mon handlers（Rain Dish/Ice Body/Solar Power）、WeatherChange Forecast/Flower Gift forme、sun/sand frz 免疫與 Solar Beam/Blade onBasePower、faint_mon speedCache 快取值（N1）、Gastro 後 Cloud Nine 換下/倒下 End 仍跑 WeatherChange（N3）。


## §12 C2 Encore / Disable / Taunt（Champions 語意）＋Mental Herb＋Aroma Veil（2026-12-23，c-sim-verifier PASS）

- `turn.c` 新增 `mon_move_slot_of`、`will_move_remaining`、`random_target_for_move`、`aroma_veil_blocks`；phase C 三招 volatile 狀態：
  - Taunt：VOL_TAUNT + taunt_turns（3；target.active_turns!=0 且 !willMove → 4）；Aroma Veil/已存在 fail。
  - Disable：VOL_DISABLE + disable_info（turns 5；willMove(target) 或 target==attacker → -1；slot 取 lastMove 對應槽）；lastMove null/Struggle/PP0/Aroma Veil fail。
  - Encore：VOL_ENCORE + encore_info（turns 3；!willMove → +1；failencore/PP0/無 lastMove fail）。**Champions `queue.changeAction`**：若目標佇列有 TA_MOVE 且 move_id 不同且非 Mental Herb → 移除舊 TA_MOVE、更新 speed_cache、依序 `resolve_fractional_x10`（FractionalPriority RNG）→ `random_target_for_move`（getRandomTarget PRNG）→ spread/foeSide 額外一次 `gen5_random(alive_foes)`（getActionSpeed→getTarget）→ `resolve_priority_x10` → `queue_insert_window`（含平手窗口 random）；**無 base onOverrideAction** 路徑。
- Residual：order 15/16/17 sub2 kind 10/11/12（Taunt/Encore/Disable）duration--，Encore 非 0 時 PP/槽存在檢查提前清；換場/起身清 counter。
- TA_MOVE BeforeMove：Disable prio7、Taunt prio5（status 除 Mefirst）abort 不扣 PP；turn_step 驗證與 `fill_action_mask` 同 request 禁用（Encore 僅 enc move id、Disable 禁 dis move id、Taunt 禁 status）；硬送 -3。
- Mental Herb：`run_update_event` `ITEM_MENTALHERB` onUpdate 若有 taunt/disable/encore volatile 或 counter → `mon_use_item` 消耗並清 flag/counter；Encore changeAction 對 Mental Herb 目標跳過（同回合後續動作正常）。
- `mon_ability_blocked_by_mold` 加 Ability Shield 豁免（suppressingAbility 檢查）。
- 測試：test_api §7f 20 checks（Taunt/Disable/Encore abort/mask/-3/expire、Mental Herb 三招、Encore changeAction priority/PP；total api 212）；Showdown champions oracle probes（P1/P2/SELF/TIE/QuickClaw/SPREAD/AFOES/FOESIDE/MH1-3/AV1-3）seed/HP/PP 全一致。sanitize-trap/bindings 28 PASS/rollout 0x6A1B5E42 不變/bench 9.3k/22.8k/42.9k g/s。
- 殘留 N：cantusetwice（Blood Moon/Gigaton Hammer）request/Disable 例外、Magic Bounce/reflectable、Transform 邊界、Instruct/Dancer 互動、Aroma Veil 僅三招、adjacentAlly 無存活隊友 target null、turn/multiturn golden 未補。


## §13 C3 Illusion（2026-12-23，c-sim-verifier PASS）

- `turn.c`：`mon_illusion_target(s, side, mon)`（公開 turn.h）：需 ability ILLUSION、非 BROKEN、非 ignored、必須在 active_slots、`vol.locked_move_slot` 為有效 team_idx（0..5）且目標 species 已配置 → 回傳 target idx 或 -1。`vol.locked_move_slot` 作為 illusion target idx 儲存；`mon_init_from_config` 對 Illusion 能力初始化 0xFF（不影響無 Illusion 隊伍 rollout 指紋）；`switch_in` 對舊 Illusion 個體清 0xFF、新個體呼叫 `mon_illusion_on_switch_in`（選最高 team_idx 未瀕死隊友，slot1 排除 slot0 active，排除自己）；`battle_replace_apply` 亦呼叫。
- 破功：`run_damaging_hit_handlers` 開頭命中 alive 目標即設 `MON_PERM_ILLUSION_BROKEN` + locked=0xFF（含 0 傷害 Endure 場合同因命中事件破功）；`mon_ability_end_volatiles` old_ab==ILLUSION 亦清；Gastro Acid/Mummy/Wandering Spirit 走 End/清；`faint_mon` 清 locked=0xFF；switch out 清 locked。
- `mon_transform_into`：雙方任一 active illusion → 失敗；成功複製到 t_ability==ILLUSION 時 locked=0xFF（不建立 illusion）。
- `encode.c`：非 ally（對手 OTS/CTS）active illusion 時 ids[0]/[1]/[2]/[15]/[16] 顯示假冒目標 species/forme/ability/types（CTS ability 仍依 reveal bit5）；ally 視角真實；stats/moves/item 保持真實（plan 允許部分顯示）。`Makefile` API_BIN/API_SAN/API_TRAP 連結 src/encode.c。
- 測試：test_api §7g 11 checks（lead target=5、encode 對手假冒/ally 真、damaging hit 破功、Transform 拒绝、Gastro onEnd、switch out、bench Zoroark 真 species、Transform 複製 broken Illusion 不假冒）；total api PASS=223。Showdown champions oracle probes PASS（初始/S1/S2 目標、0 傷害破功、Protect/Taunt 不破、Gastro/Mummy/Wandering/Transform/Imposter/換場/倒下）。
- 殘留 N：side.pokemon 換位順序近似（S3 probe 造成 target 不同，僅顯示）、Ogerpon/Terapagos Tera 例外、stats/moves/item 未遮蔽、revealed_moves/RevealTracker 事件驅動寫入未做、turn/multiturn golden 未補。


## §14 C4 Commander（2026-12-23，c-sim-verifier PASS）

- 狀態：`VOL_COMMANDER_ACTIVE`(bit54)+`VOL_TRAPPED` on Tatsugiri(978)；`vol.cud_chew_berry_arg` bit0 + `VOL_TRAPPED` on Dondozo(977)；不新增 ABI（非 Commander 隊伍 rollout 指紋不變）。
- `turn.c`：`commander_update(s,mon,side,slot,q)`（base species 判定 `transformed ? pre_species_id : current_species_id`；配對時 cancelAction、設 flags/trapped、Dondozo 依 atk/spa/spe/def/spd +2）；`commander_cancel_action`；呼叫於 ability_start_event Commander onStart、run_switch_in_events 的 onAnySwitchInPriority -2 handler（is_item=3、subOrder7、帶 q）、run_update_event（新增 q 參數；vendor `queue.peek().choice==='runSwitch'` guard 防 switch action 尾 Update 提前配對/漏 cancel）、TA_BEFORE_TURN（collect_sort_actives + cancelAction）；`commander_update` 在 run_update_event 中帶 q。
- champions target 規則：queue build getActionSpeed、TA_MOVE runMove、tail_resort dynamic resort 對顯式敵方 commanding target 各消耗 filtered foes sample（不改 target 於 build/resort；runMove 更新 target）；getRandomTarget 類取樣（queue build/TA_MOVE/Encore changeAction/tail_resort）全過濾 commanding；無 filter foes fallback foe.active[0]；exec_move_damage spread 目標表（allAdjacentFoes/allAdjacent）先排除 commanding，spread_hit 以過濾後 n_tgts 判定；stage0 alive 過濾所有招式 commanding 目標（helpinghand 也排除）。
- `api.c`：fill_action_mask commanding slot 全 bit0（pass only）；sim_damage_preview spread target 計數排除 commanding。
- 測試：test_api §7h 8 checks（配對 boosts/trapped、request mask、Body Slam retarget Dondozo、spread EQ、Dondozo faint 解除、mid-turn switch-in 配對+cancel、Imposter Ditto 不配對）；total api PASS=231。Showdown champions oracle probes S1/S2/S3/S9a/S9b PASS（精確 HP/PP/RNG：S1 Dondozo 241→221 RNG [59286,33957,2817,54109]、S2 [34942,6073,64421,41952]、S3 full dmg 241→199、RNG 一致）。
- 殘留 N：§7h 精確 HP/RNG 斷言待補、Unaware ModifyBoost PRNG 既存差異、Helping Hand log、onDragOut/U-turn self-switch、encode 無 commanding 欄位、既有 tera mask 與 champions 差異。


## §15 C5 Neutralizing Gas（2026-12-23，c-sim-verifier PASS）

- 有效特性單一入口（`statcalc.c`，`turn.h` 公開）：`battle_ng_active(s)`、`mon_ability_ignored_ctx(s,mon)`、`mon_effective_ability(s,mon)`；cantsuppress ID 表、Gastro Acid、Ability Shield、commanding、transformed NG notransform 例外；`mon_weather_suppressing(s,mon)`、`mon_calc_speed`/`mon_build_damage_input`/preview/all turn ability 判定改讀 effective ability。
- NG 事件（`turn.c`）：`ng_on_switch_in`（onSwitchInPriority=2；包含破除 active Illusion、Ability Shield/commanding 例外）、`ng_on_end`（transformed/其他 active NG/ending guard；speedSort 後對 active 非 source/非 Ability Shield/非 cantsuppress 呼叫 ability Start，支援 pending-faint；重啟 Commander 經 `TurnQueue* q` cancelAction、Trace 經 seek/onUpdate）。觸發：SwitchIn NG priority 2、switch_out、faint、Gastro Acid、Mummy、NG 自身 onEnd。
- B 修正：`battle_ng_active`/`ng_other_active`/`ng_on_switch_in`/`ng_on_end` 改排除 `MON_PERM_FAINTED` 而非 hp==0（pending-faint NG 仍抑制同招式其他目標、仍參與 onEnd Start 重啟）；`resolve_faints`/`faint_mon`/`residual_direct_damage`/`residual_step` threading `speed_cache`＋`TurnQueue* q`（NG onEnd 用既有速度快取，保留 speedSort PRNG）；Trace raw ability 篩選/複製＋`vol.cud_chew_berry_arg` bit1 seek＋`run_update_event` onUpdate 重試（sample 含 n=1、hp=0 setAbility fail 仍 sample）；`mon_ability_end_volatiles`/Transform/Mega/setAbility 路徑清 seek 與 `MON_NG_ENDING_BIT`（N2）。
- 測試：test_api §7i 共 11 checks（NG 抑制 Thick Fat/Ability Shield、NG switch-in 抑制 Intimidate、NG onEnd restart、Illusion break、pending-faint NG/Weak Armor、pending-faint Intimidate、Commander cancel、Trace raw/onUpdate）；total api **PASS=242 FAIL=0**；trap/bindings/bench PASS；rollout 0x6A1B5E42 不變、sizeof=1632、agg_fnv=c192ac2。
- Showdown oracle probes：G0/G0b/G1–G5、B1–B6（PRNG 串流含 B6 +25 抽）、NG+Cloud Nine/Weather Ball、NG+Commander、NG+Wandering Spirit、Illusion/Ability Shield、Imposter NG、Trace Ability Shield/兩候選 sample 全 PASS。
- 殘留 N：Slow Start volatile/strong weathers 未建模（N1）、cantsuppress 硬列 ID/notransform 未全由 StaticDB flag 驅動（N3）、encode 未反映被抑制 ability（N4）、faintQueue FIFO 未精確（N5）。
