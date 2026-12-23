# lessons-coding-c — C 引擎實作知識

> 對象：動 `sim/src/*.c` / `sim/include/*.h` 之前。
> 基準：`data/vendor/pokemon-showdown/dist/sim` 為唯一 Oracle（1:1 轉譯）。

## §1 重構 = 遷移式重寫，不是刪掉重寫

**發生過**：
- B1（c06c17b 修復）：B10 修復重寫 abs_* 案例區塊時，三個既有案例
  （abs_sturdy_ohko/abs_goodasgold/abs_wellbakedbody）**未帶入新字串**，
  案例直接消失，案例數倒退。
- B11：effects fast-path 優化讓 Flash Fire 的 onModifyAtk 事件被靜默跳過
  ——「優化」刪掉了行為。

**規則**：
1. 重寫任何區塊前，先 `grep` 盤點：這段行為被哪些案例/欄位依賴。
2. 重構後 diff 檢查：案例數不得倒退、每個既有案例名仍在檔案中。
3. fast-path / early-return 優化必須列舉「它跳過了哪些事件」，逐一確認
   該路徑真的不可能發生（B11 的教訓：列舉不完整 = 行為消失）。

## §2 邊界：用「理論上限 + 餘裕」計算陣列大小

**發生過**：B1（M3c-1 複驗）：residual handler 陣列 `h[16]`，理論上限 41
→ 溢位。修成 48 後再次統計（M3c-5 複驗 N4）上限達 51 → 現為 `RES_HANDLER_MAX 64`。

**規則**：固定陣列先數**最壞情況**（每 side×slot 的所有 handler 種類、
全部並存），再加餘裕；程式內仍保留收集時的 `>= MAX` 邊界保護（雙保險）。
同類：`TURN_QUEUE_MAX`、`TURN_SNAPSHOT_MAX`、`MAX_QROWS`。

## §3 ABI 紀律

- `state.h` 頭註：「M2/M3 不得推翻 ABI」= 不得改變**既有欄位語意與位移**。
- 允許的擴充：**結構尾部加欄位** + `_Static_assert` 同步改（先例：
  VolatileCounters 16→17B 補 active_move_actions，M3d-1）。
  判準：沒有任何外部 ABI 消費者依賴舊尺寸（bindings/ 尚未建立）。
- 加欄位前先查 `grep` 現有 packed/bitfield 欄位有沒有空的 bits 可用
  ——但**可讀性優先**：塞 bits 到無關欄位會被複驗員唸，寧可尾部擴充。

## §4 PRNG：每一顆骰都要在 dist 找到呼叫點

**發生過**：
- B4：天氣/場地殘留事件以為只有 set 時 1 個 sort——實際 eachEvent('Weather')
  對**所有天氣**都 speedSort+洗牌，gen≥7 還有第二次 Update sort；
  清除另有 1 sort。
- B7：spread 招式的執行期 getTarget 骰在 BeforeMove **之前**（dist
  battle-actions.ts line 260 vs 312），中止時也要消耗。
- B12：Flash Fire 的 `move.accuracy=true` 是**共享 mutation**——
  一個目標成立，後續目標全部跳過命中骰。

**規則**：
1. 實作註解直接引 dist 行號（`battle-actions.ts line 312`），
   複驗才能逐行對。
2. 新增任何事件路徑 → 先在 dist grep 該事件的所有觸發點（含 gate 條件：
  哪些 target 分類不走 hitStepMoveHitLoop）。
3. 平局洗牌 = Fischer-Yates 消耗 PRNG 串流——**何時洗、洗幾次、誰不洗**
  都是校準點，不能「大約」。

## §5 防禦性輸入驗證（公共 API）

**發生過**：B2（M3c-2 複驗）：`turn_step` 的 move_slot/target/switch_team_idx
未驗證 → 越界存取風險。修：非法 action 視為 JOINT_NONE。

**規則**：跨邊界入口（turn_step、apply_boost、任何吃索引的公共函式）
一律界檢；索引語意混淆點（switch 的 team_idx 是換入者、其他 action 是
行動者）加註解。

## §6 註解與可追溯性

- 每個行為區塊註解：對應 dist 函式+行號、複驗員編號（如「複驗員 B4」）、
  語意差異說明（champions 覆寫 vs 主線）。
- TODO 記入 WORKLOG「未處理」清單——不留在代碼裡憑空蒸發
  （先例：N-c selfDrops 未移植 → M3c-5 正式交付）。

## §7 編譯與測試底線（每次動 sim/ 後）

```
cd sim && mingw32-make test        # 0 警告（-Werror）
mingw32-make sanitize-trap          # UBSAN trap 模式
```
任何修改後交 c-sim-verifier 複驗（AGENTS 規定）；staticdb/damage/turn
三套案例數與檢查數記錄在 WORKLOG，不得倒退。

- MinGW-w64（msvcrt printf）**不支援 %zu**——sizeof/size_t 一律顯式
  cast 後 %u（2026-12-18 M4-a：bench_throughput 首編即 -Werror=format；
  test_api 之 uint16_t/uint8_t 參數同理先 cast 再印）。
- `#pragma omp` 於無 -fopenmp 的建置（sanitize-trap）觸發
  -Wunknown-pragmas × -Werror——OpenMP 區域一律 `#ifdef _OPENMP` 守衛
  （api.c 先例：trap 版序列執行、邏輯等價；確定性由 -fopenmp 版鎖定）。

## §8 哨兵值與 memset 預設（M3d-2 批六二複驗 N1-N3，2026-12-18）

**發生過**（複驗 N1，非 B 級——現行路徑不可達，屬未來炸彈）：
- TurnAction 以 memset 歸零建構；`target_side` 的「非顯式目標」語意＝
  **0xFF**，memset 後為 0 → instructed action 若 last_move_target==
  0xFF（self/allySide/all 類）會被 exec_move_damage 誤判為「顯式
  side0/slot0」。現行 self/all 招走 tgts 分支不讀此欄故未爆；
  Acupressure（adjacentAllyOrSelf）建模日即為活路徑。

**規則**：
1. **新欄位消費端有哨兵值（0xFF/-1）時，memset 建構後須立即顯式設
   哨兵**——「全零可用」的欄位與「哨兵語意」欄位混在同一 struct，
   memset 只對前者正確。
2. 註解宣稱的**資料事實要實測**（複驗 N2）：註解寫「focuspunch/
   beakblast 屬 charge flag」——staticdb 實測帶的是 failinstruct(bit26)。
   行為碰巧同被涵蓋，但註解會誤導後續實作（docstring/註解漂移是
   map-data-pipeline 既有教訓——程式碼註解同病）。
3. 結構尺寸變更後，**grep 舊尺寸數字**清殘留註解（複驗 N3：
   state.h 三處「16 bytes」未隨 vol 18B 更新——_Static_assert 對、
   註解錯，正是「以 assert 為準」教訓的又一實例）。

**批六三複驗補充（N1/N2，2026-12-18）**：
4. **side/field 級效果不得掛在 nominal 目標的存在性上**——foeSide
   hazard 分派原走 per-target 迴圈，slot0 空位（不可達但防禦性）會
   n_tgts=0 靜默跳過。修：nominal 以行動者代位（分派讀 side 不讀
   nominal）。判準：新目標類落地時問「效果層級是 mon 還是 side？」
   side 級者分派路徑與個體存在性解耦。
5. **「恆出現」格式行的比對不得有 `> 0` 逃生門**（Haz 行首版
   `if (n_haz > 0)`——缺行時靜默跳過）。契約寫「每回合恆雙行」，
   比對就無條件要求雙行；既有 Sld/Fld 的 `> 0` 閘屬歷史格式寬容，
   新格式行一律從嚴。

**M4-a 複驗補充（B1/N1，2026-12-18）**：
6. **餵 FNV/memcmp/DLL 邊界的 struct 必須全位元組確定**——
   RolloutResult 只寫欄位不寫 padding（3 bytes），bench 聚合指紋
   跨行程漂移（同一 malloc 緩衝重用掩蓋了單趟內一致），DLL 邊界
   外洩堆積殘值。修：寫欄位前 memset 全清零；測試以 **0xAA 預填**
   鎖回歸——**靜態零初值陣列會完全掩蓋此病**（test_api 首版即被
   掩蓋而全綠）。
7. **界檢先於索引讀取**（§5 同病之「排序」變體）：turn_step -3 迴圈
   先以 move_slot 索引 cfg.moves/pp、清洗迴圈在後——OOB 讀 UB。
   對外直通（M4-a sim_step）後由 N 級升級必修。修：界檢併入迴圈
   守衛（OOB 條目跳過 -3 檢查、仍由清洗迴圈歸零），合法輸入行為
   完全不變（12467/7217 恆綠為證）。

**M4-c 複驗補充（B1，2026-12-18）**：
8. **共用計數欄與旗標位重疊時，分解判斷序「有關」**——ids.h 之
   status bits0..3 為 tox/frz/slp 共用計數、bit3 又是 BRN 旗標；
   M3d-2 N2 把 tox mask 0x07 拓寬 0x0F 後 stage 8..15 必撞 BRN。
   decode_status 首版註解宣稱「互斥故判斷序無關」——**對旗標間成立、
   對計數位不成立**，複驗以 STATUS_TOX|8 探針抓爆。規則：任何
   「flag 欄＋共用計數欄」之位元佈局，消費端必須先判使用計數之
   狀態（高位旗標）再判純旗標；邊界值（重疊首位）一律入測試。
   同源引擎級碰撞（turn.c/damage.c/effects.c 之 BRN 讀點）為
   既有缺陷、另立批次（見 WORKLOG 待辦）。

**B3 修復批次補充（2026-12-19）**：
9. **擴寬共用欄位之值域＝掃全部消費端**——M3d-2 N2 把 tox 計數 mask
   0x07 拓寬 0x0F（修 cap 7→15），只改了寫入端與 tox 自身讀點，**未掃
   同欄位之其他旗標讀點**：bit3=STATUS_BRN 於 stage 8..15 被計數位元
   撞上 → 回合末 burn 殘餘多扣 1/16、物攻誤減半、Flare Boost 誤觸
   （M4-c 複驗探針揭露；校準案例未達 stage 8 故潛伏一整個里程碑）。
   規則：改任何「多位共用」之位元欄位值域時，grep 同欄位全部旗標常數
   之讀點逐一審；BRN 家族讀點一律謂詞 `(BRN && !TOX)`（tox_stage8_
   burn_collision 案例錨定，突變 a/b/c 三點全爆）。

**M4-d 複驗補充（N1，2026-12-19）**：
10. **跨語言 struct 鏡像之 ABI 鎖須到 offset 層**——sizeof 鎖對
    **同尺寸欄序對調全盲**（M4-d 突變實測 5 類對調存活 24/0）；
    手抄 numpy dtype offsets 與 ctypes 欄序脫鉤是第二層盲。修：
    (1) 逐欄位 offset 期望表入 _assert_abis（全欄鎖——任一對調必炸）；
    (2) dtype offsets 改由 ctypes 欄位導出（機械耦合）。
    實錄：offset 表首跑即咬住**我自己手抄的期望值錯一排**
    （current_ability_id 誤 37、真值 38——types 止於 37 奇數位、
    u16 對齊補 1；ctypes 鏡像本來就對）。教訓：手抄常數本身即是
    突變源——鎖之期望值須以 C 端 offsetof probe 實測產出，勿心算佈局。

**M4-b 附加 sim_damage_preview 複驗（N 級，2026-12-21）**：
11. **唯讀預覽 API 也有 4 類常見盲點**（c-sim-verifier 實測抓出）：
    (1) 新跨語言 struct（DamagePreview）雖有 C `_Static_assert(sizeof==12)`，
    `bindings/sim.py` 的 `_assert_abis()` 仍漏收 size/offset → 依 #10 補齊，
    並同步測試字串結構數；
    (2) `active_slots` 取 team_idx 後須同時檢查 `<0` **與 `>=TEAM_SIZE`**
    （損壞狀態防 OOB，勿只檢查負值）；
    (3) 不可只看 `base_power==0` 就判無傷害：`damageCallback` 系
    （effect_id 60..62：Super Fang/Ruination/Endeavor）需依 turn.c 同公式
    補定值（hp/2、hp−attacker.hp，clamp ≥1），否則 flag 標 DAMAGING 但值 0；
    (4) 多擊 `[2,5]` sample 期望擊數須用 `turn.c MH_TABLE` 實際分佈實算
    （2×7+3×7+4×3+5×3=62 / 20 = 31/10），勿憑印象寫 19/6——
    已用 Icicle Spear 對 Archaludon 探針錨定（mean 40）。
    另確認唯讀性：呼叫前後 BattleState 1632B 逐 byte 相同、PRNG 零消耗。

## §9 效果失敗語意不等於招式失敗（M3g B1，2026-12-21）

- **發生過（c-sim-verifier B1）**：Wide Guard/Quick Guard 同側同回合第二發，
  C 初版見 `side_turn_flags` 已設就 `eff_ok=0` 並跳過 `protect_streak`
  更新。Showdown oracle：`addSideCondition` 回 false 但 `onHitSide` 仍
  獨立執行 `addVolatile('stall')` 成功 → `combineResults(false, true) = true`
  → **無 `-fail`、招式算成功、第二隻也取得 stall**（影響之後 Protect/guard
  的成功率與 PRNG 串流）。
- **規則**：有 `sideCondition` + `onHitSide`（或任何效果 A 失敗但 B 成功）時，
  不可把其中一個 false 當整招失敗；先逐效果算結果再 combine。另 guard 的
  `onTry = queue.willAct()`：**若為本回合最後一個 action 會合法失敗**
  （不設 condition、不加 stall）——寫測試時要安排後續敵方 action，否則
  會誤測成「重複失敗」。Quick Guard 的 `move.priority > 0.1` 必須用
  effective priority（Prankster/Gale Wings/Triage/Grassy Glide 都要在
  `resolve_priority_x10` 內），不能用排序欄位（含 fractional）或裸 move 值。
- **B2（N2 複驗）**：`checkMoveBypassesProtect` 被 HitProtect ability（Unseen
  Fist/Piercing Drill 的 contact 招）繞過時，不是「全額傷害」——Showdown
  會設 `getMoveHitData(move).bypassProtect`，`getDamage` 在 ModifyDamage 後、
  保底 1/tr16 前把傷害 **×0.25**（per-target；僅保護條件原本適用時）。
  實作時必須拆「保護規則是否會擋」與「HitProtect 是否 bypass」兩件事，否則
  會漏 flag 或對單體招遇 Wide Guard 誤套。Punching Glove 的 punch 招在
  onModifyMove 刪 `flags.contact` → 不觸發 bypass。


## §10 ModifyType 後 raw `move.type` 消費端漂移（Liquid Voice M3g N2b B 級，2026-12-21）

- **c-sim-verifier B 級**：Liquid Voice 只在 `statcalc.c build_damage_input`
  設 `DamageMove.type_override=TYPE_WATER`，但 `turn.c` 多處仍讀 raw
  `mv->type`：onDamagingHit（Water Compaction/Justified/Thermal Exchange）、
  Lightning Rod/Storm Drain redirect、TryHit absorb/immune（Water Absorb/
  Dry Skin/Storm Drain 等）、Weakness Policy `type_mod_vs`、Levitate Ground
  檢查。實戰會出現「傷害對了但吸收/ redirect/道具/boost 全錯」。
- **規則**：Showdown `onModifyType` 之後，任何消費端都必須走 effective
  move type。C 集中在 `turn.c` 靜態 helper `effective_move_type(attacker, mv)`
  （attacker ability == LIQUIDVOICE、非 Gastro Acid、`MOVE_FLAG_SOUND` →
  WATER），所有 raw consumers 均已替換；**Gale Wings 的 priority 判定**
  （`resolve_priority_x10`）維持 raw `mv->type`，因為 Showdown
  `ModifyPriority` 早於 `ModifyType`（不可一併改）。
- **測試**：test_api §7 新增 Water Absorb heal（110→165）、Water Compaction
  Def+2、Weakness Policy consumed（atk/spa+2）、Alluring Voice → Storm
  Drain redirect（原目標 hp 不變、Storm Drain spa+1）；test_api 126 PASS。
  另注意測試物種必須 `regmd_legal=True`（Gastrodon 非法，改用 Tatsugiri 978
  才不會 sim_reset 回 -5 而沿用前一個 state）。
- 殘留 N：Steam Engine 未實作、Neutralizing Gas/Ability Shield 未建模、
  statcalc/turn 雙份 Liquid Voice 判定未來補 Neutralizing Gas 時需統一。

## §11 Ally Switch Swap、NOT_FAIL 與 residual duration handler（2026-12-22；c-sim-verifier B1/B2）

- **實作**：C sim 518 Ally Switch：onPrepareHit volatile/counter（`VOL_ALLY_SWITCH` bit22、`VOL_ALLY_SWITCH_FRESH` bit23、counter exponent 在 `thrash_charge_info` bits5..7；首次 counter=3 不擲骰，連用 `randomChance(1,3^e)` 失敗清 volatile、成功 e++ 至 6）；phase C onHit 確認另一 active 存活後即時 swap `active_slots`/`speed_cache`、以 team_idx 重映射佇列同側 TA_MOVE 的 slot；`parse_replay.py` actor 仍用 pre_slot 回 pre-turn slot、target_pos 保持 raw slot index（targetLoc 為執行當下絕對 slot）；`replay_to_sim.py` 依 swap parity 把回合 HP events 重映射到 final slot。
- **B1（已修）**：Ally Switch onHit 無效（隊友已倒）在 Showdown 回 `NOT_FAIL`（空字串，非 false）→ `combineResults` 令 damage=0，hit loop 仍跑 inner Update ×2 + AfterMoveSecondary*；C 不可落入 `eff_ok=0`/hit_failed 早退，否則同速 Update 平局洗牌少 2 draws。改為保留 volatile、不換位、不計 eff_fail；oracle end seed `54274,43667,37867,24894`（起始 words `43514,9542,40559,8561`、同速 122、Fake Out KO 隊友）。
- **B2（已修）**：duration-only volatile（allyswitch duration 2）必須在 residual_step handler 收集時加入 `kind=9`（order=0/subOrder=2/speed=speed_cache）參與 speedSort 平局洗牌；只在尾部獨立倒數 loop 會漏掉與同速 flinch handler 的 tie-shuffle 1 draw。或 oracle end seed `30954,58228,1566,4235`；test_api (16) 已錨定 B1/B2 seed。
- **N1/N2**：replay resync override 放 `SideState.reserved[0]` bits0..1（不可佔 `BattleState.reserved` bits1..4——那是 battle_replace_apply 槽位 mask）；mode1=PrepareHit fail、2=force success、3=force success + onHit NOT_FAIL。限制：每側 2 bits，同回合多發只記最後一個；pivot 後 swap parity（N4）與 Swap event（Healing Wish/Lunar Dance slotCondition，N3）尚未建模。
- **驗證**：make test（staticdb 189、damage 409/13056、turn 12558、multiturn 19678、api 135、encode 63）、test-bindings 26、sanitize-trap 全綠、rollout fingerprint `0x6A1B5E42`；chunk5 first434 rebuild 434/434、samples 6072、skipped 0（原 387/434、5312、47）；bench 1T 9.4–11.3k / 8T 57–58k games/s、agg_fnv `c192ac2`。

## §12 註解 vs 實作與場地 onTryHit parity（2026-12-23，N2c）

- **發生過**：`turn.c` 註解寫「Armor Tail / Queenly Majesty / Dazzling 系 TryMove」但條件只檢查 `ABILITY_ARMORTAIL`（214/219 被漏）；且 `moves.js` psychicterrain 的 `onTryHitPriority 4`（擋 effective priority >0.1 打 grounded 敵方目標）完全未移植，導致 Fake Out 在 Psychic Terrain 仍造成傷害/flinch（live replay 與 sim 不一致）。
- **規則**：凡註解列出「系/家族」能力、道具、場地時，必須逐 ID 核對條件式，不可用單一 ID 代表；新增 terrain/ability 的 Showdown condition 時要 grep dist 的 `onTryHit`/`onTryMove` 與優先度（priority 4 在 preserve? guard 後、protect priority3 前），並確認不新增 PRNG 消耗。修法後 `test_api.c` 加 10 checks（test_api 145 PASS），全套校準/指紋不變。
- **未建模殘留**：`mon_grounded` 未含 Gastro Acid/Mold/重力/Ingrain/Smack Down/Iron Ball/Roost；onFoeTryMove target-all 例外清單（perishsong/flowershield/rototiller）未細分。


## §13 C0 forced damage-roll override 教訓（2026-12-23，c-sim-verifier PASS + N1–N5）

- **N3 防禦性界檢要放在 setter，不要只放在 façade**：`turn_forced_damage_rolls_set(packed, count)` 若未來有第二呼叫端傳 `count>16`，`pack >> 64` 是 shift UB（UBSAN trap）；ingress setter 立即 `if (count>16) count=16`，facade `sim_step_forced_rolls` 仍回 `SIM_ERR_ARGS`。
- **N1 清除測試不能先重新 reset 掩蓋**：`override clear` 測試若在 forced 後 reset 且 count=1（pos==count 自然失效），即使刪掉 clear 也會綠。必須用「殘留 nibble」：count=16、packed 全 0xF、forced 後 reset，再做 normal step 與 baseline bytewise 比較（缺口會以 roll15 偏離）。
- **N4 文件精確度**：forced API 只保證每次 roll 消耗相同的自然 PRNG；若傷害改變 KO/樹果/Sturdy 等控制流，後續 PRNG 路徑自然不同——註解/README 寫「control flow unchanged when no extra KO/berry branch」。
- **N2 驗收覆蓋**：PRNG draw parity（forced vs natural `rng.raw` 相同）、spread nibble 順序、多擊與混亂自傷 roll 都要有 regression/獨立探針；verifier 外部探針已證 multi-hit/confusion/thread 隔離 PASS，提交測試至少鎖 PRNG parity。
- **N5 文件同步**：sim 改動後 WORKLOG、本檔、`map-sim-engine.md`、`test_api.c` 檔頭覆蓋清單必須同 commit／同批更新；`.opencode/opencode.json` 不混入。


## §14 C1a 實作教訓（2026-12-23，c-sim-verifier PASS + N1–N5）

- **move_id ≠ vendor num**：C 測試務必用 `MOVE_WEATHERBALL`/`MOVE_TERRAINPULSE` 常數或查 `data/static/moves.csv`（Weather Ball move_id=327、Terrain Pulse=803；moves.ts `num` 311/805 不是 staticdb move_id）；用錯 ID 會靜默測試另一招。
- **天氣 test 要分離 1.5× 天氣傷害加成**：Weather Ball BP×2 在 rain/sun 另外乘 1.5× 天氣傷害；驗 BP×2 用 sand（Rock 無天氣傷害加成；注意目標屬性別用會被沙暴 SpD boost 的 Rock），或明確扣除 1.5×。
- **同一 grounded 判定要只有一個有效特性來源**：`statcalc` 用 `out->attacker.ability_id`（已 Gastro Acid/Mold），`turn.c` 曾用 raw `current_ability_id`；Turn Pulse/Absorb 兩端分歧。修正以 `mon_ability_ignored(mon)` 對 Levitate/Eelevate 委派，並在 `statcalc.c mon_is_grounded_ab` 加 `ABILITY_EELEVATE`（vendor pokemon.ts:2179 `['levitate','eelevate']`）。
- **Weather Ball/Terrain Pulse 繼承全域 weather 抑制缺口**：Cloud Nine/Mega Sol/Utility Umbrella 未建模（N3）與 Gravity/Smack/Roost/Ingrain/Iron Ball（N4）列 C1b；未修前不要在文件宣稱完整 Weather Ball 天氣語意。
- **N5 覆蓋**：新增 type map/BP/Steam Engine/terrain/preview 測試後，同步 `test_api.c` 檔頭、`docs/WORKLOG.md`（worklog_prepend）、OKF 與 plan 009 狀態；commit 前跑 c-sim-verifier + trap + bench。


## §15 C1b grounding 實作教訓（2026-12-23，c-sim-verifier FAIL B1–B3 → 修正 PASS）

- **殘留 handler 的 order/subOrder 不是裝飾**：Roost 是 `onResidualOrder:25/SubOrder:2`，不能塞進 order0 通用 volatile 組；同速 Roost+Protect 會多 1 次 tie-shuffle PRNG（B1）。新增狀態 volatile 必須查 vendor `onResidualOrder`/SubOrder 並加入正確組。
- **改 type 的招式要掃全部 damage/type 消費者**：Roost 只改 `isGrounded` 不夠，必須同時更新 `DamageInput.types/base_types`（type chart/STAB）、Weakness Policy `move_type_mod_vs`、Smack Down `flying_like` 判定；純 Flying 移除後是 Normal（vendor `getTypes` 空→Normal）。raw `current_types` 消費者（Wonder Guard 等）仍為邊界，需逐一清點。
- **Gravity accuracy 要同步 preview 與實戰**：`turn.c hitStepAccuracy` 與 `api.c preview_hit_pct` 都要在 ability modifier 前套 `6840/4096`；只改實戰會讓 model feature 與 rollout 分歧。OHKO 分支依 vendor 繞過 ModifyAccuracy。
- **wrapper/公開宣告**：`mon_is_grounded_ctx` 需在 `turn.h` 宣告；`s` 可 NULL 時非 field 條件（Ingrain/Smack/Iron Ball）仍須生效（N2）；reserved bit 重用前 grep 全 repo（bit55 TYPELESS_LOST 未使用→VOL_INGRAIN）。
- **Verifier oracle probe**：B1/B2/B3 全部由獨立 probe（PRNG draws、Ice/STAB/Weakness Policy、accuracy 實際命中率）抓到；修改後補 §7d regression（Roost Ice 135→68、Gravity acc 50→83、Smack Down skips Roost）。


## §16 C1c 天氣抑制／fastExit／Gastro onEnd 教訓（2026-12-23，verifier B1–B3 → 修正 PASS）

- **priorityEvent 的 fastExit**：Mega Sol `onWeatherModifyDamagePriority:1` 回傳 `damage` 使事件立即結束，不能同時再跑天氣 condition handler（否則晴天 Fire/Water 套兩次）；實作時先判 `attacker_megasol` 並跳過 raw weather switch。
- **Gastro Acid 等抑制特性會觸發 ability onEnd**：`singleEvent('End')` 不受 ignoringAbility 抑制；需執行 `mon_ability_end_volatiles` 並對 Cloud Nine/Air Lock 跑 WeatherChange（否則 Protosynthesis volatile 殘留、天氣未恢復）。
- **residual 的 field.isWeather gate**：sand/snow onFieldResidual 只在 `field.isWeather` 成立時才 `eachEvent('Weather')`；Cloud Nine/Air Lock 抑制時兩次 speedSort（Weather + Update）都要整個跳過，否則 PRNG 串流多 6 draws；sun/rain 無條件。
- **天氣 effectiveWeather 分層**：field.isWeather 用 field_effective_weather（Cloud Nine/Air Lock）；pokemon.effectiveWeather 再用 Utility Umbrella 與 activePokemon Mega Sol。傷害 modifier 查 defender.effectiveWeather（Hydro Steam 另查 attacker）；speed/Weather Ball 用 attacker.pokemon effectiveWeather（速度計算無 activePokemon → 不套 Mega Sol）。
- **Ally ability 欄位原本未填**：Flower Gift/Friend Guard 的 DamageField ally 欄位需在 build_damage_input 由 active_slots 補齊（Gastro 有效特性），否則天氣判斷不可達。


## §17 C2 Encore/Disable/Taunt 教訓（2026-12-23，verifier B1/B2 → 修正 PASS）

- **Champions 覆寫 Encore**：不是 base `onOverrideAction`；是 onStart 直接 `queue.changeAction`（取消目標舊 move action → updateSpeed → resolveAction：FractionalPriority → getRandomTarget → getActionSpeed(getTarget 對 spread/foeSide 再抽一次 randomFoe) → insertChoice comparePriority 窗口 random）。任何 rebuild action 都要照 resolveAction/getActionSpeed PRNG 順序，否則後續 RNG 全分叉（verifier SPREAD probe 少 1 draw）。
- **Reg M-D legal Mental Herb**：onUpdate 在行動後 Update 解除 taunt/disable/encore 並 useItem；四招都受影響。Encore changeAction 條件檢查 `!target.hasItem('mentalherb')`。
- **request 層與執行層一致**：volatile 的 onDisableMove（Encore/Disable/Taunt）要同步 `fill_action_mask` 與 `turn_step` -3 驗證；onBeforeMove 中止不扣 PP（priority：flinch 8 > Disable 7 > Gravity 6 > Taunt 5 > confusion 3 > par 1）。
- **Aroma Veil**：onAllyTryAddVolatile 對同側（含自身）擋 disable/encore/taunt；breakable，Mold Breaker 可破，但 Ability Shield 持有者不被 Mold Breaker 無視（suppressingAbility 檢查）。
- **verifier 使用本機 Showdown champions oracle**：API 狀態測試不夠，spread/foeSide/tie window/Quick Claw etc 都要 oracle probe；B1 殘留由 SPREAD probe 抓到。


## §18 C3 Illusion 教訓（2026-12-23，verifier B1 → 修正 PASS）

- **哨兵值 0 與合法 team_idx 0 衝突**：`locked_move_slot` 未初始化為 0 會被當成有效 illusion target 0；板凳未上場 Zoroark、Transform 複製破功 Illusion 特性者都會 encode 成假冒 Garchomp。修法：`mon_illusion_target` 必須驗證該 mon 在某 active slot，且 Illusion mon init/Transform copy Illusion 時 locked=0xFF（不影響無 Illusion 隊伍指紋）。
- **Transform 複製 Illusion 特性不執行 onBeforeSwitchIn**：只複製 ability id，不建立假冒；`mon_transform_into` 成功後若 t_ability==ILLUSION 清 locked=0xFF。
- **Illusion 只改呈現，不改 mechanics**：state current_species/types/ability 保持真值；encode 僅對對手視角（非 ally）做假冒替換；破功須在 onDamagingHit（即使傷害 0）、Gastro/Mummy/Wandering ability End、faint/switch out、Transform 互斥（雙方 active illusion 皆拒絕）各環節一致。
- **顯示與指紋**：避免對非 Illusion 寶可夢寫入新狀態 byte（locked_move_slot 維持 0），否則 rollout checksum 會漂移；只在 Illusion 能力個體寫 0xFF/target。


## §19 C4 Commander / champions target 教訓（2026-12-23，verifier B1–B4 → 修正 PASS）

- **champions getTarget/getRandomTarget/getMoveTargets 全面過濾 commanding**：不只是 hit-step 免疫；顯式敵方 commanding target 每次 getTarget（queue build getActionSpeed、TA_MOVE runMove、tail_resort dynamic resort）都會走 getRandomTarget 消耗 filtered foes sample，且前兩者之外 tail_resort 極易漏算 1 draw；無 filtered foes fallback 是 foe.active[0]（不是 across slot）。
- **spread 目標表先過濾再算 spread_hit**：commanding 若計入 n_tgts 會讓唯一有效目標仍吃 0.75×；allAdjacent 的 ally 端與 foe 端都要排除。
- **Commander baseSpecies**：Transform/Imposter 改 current_species_id 但 Showdown baseSpecies 不變；用 transformed ? pre_species_id : current_species_id，兩側皆需。
- **Update 時序 guard**：Commander onUpdate 必須在 `queue.peek().choice==='runSwitch'` 時 return；switch action tail Update 若提前配對會漏掉 cancelAction(target move)。run_update_event 需要 q 指標。
- **target retarget 與 PRNG**：idle changes 不改 target 的 draw（queue build/tail_resort）與 runMove 改 target 的 draw 分開；精確 oracle probe 用固定 seed 對照 HP/PP/RNG words 才能抓到少 1 draw。


## §20 C5 Neutralizing Gas / pending-faint / Trace 教訓（2026-12-23，verifier B1–B6 → 修正 PASS）

- **hp==0 不等於 fainted**：Showdown `faint()` 只設 hp=0+faintQueued，`fainted` 要到 resolveFaints 逐個處理才設；NG 有效性、`getAllActive`、ng_onEnd 重啟、pending-faint 同招式後續目標的 DamagingHit 特性（Weak Armor 等）都必須用 `MON_PERM_FAINTED` 排除，不可用 hp==0 早退（B3/B4）。
- **ability Start 對 pending-faint 不檢查 hp**：NG onEnd `singleEvent('Start', getAbility(),...)` 可對 hp=0 pending-faint active 重啟 Intimidate 等；`ability_start_event_ex` 需 `allow_fainted`。但 Showdown `setAbility` 開頭 `if (!this.hp) return false;`，Trace 在 hp=0 時會先 sample 再 fail setAbility（B3/B5）。
- **NG onEnd speedSort 用既有 pokemon.speed 快取**：不要在 faint/onEnd 路徑重算速度；C 需把該回合 `speed_cache` threading 到 `resolve_faints`/`faint_mon`/residual（B6；rain Swift Swim 同速平局多洗 1 次 PRNG）。同時 onEnd 必須帶 `TurnQueue* q`，Commander onStart/onUpdate 才能 `cancelAction` 取消同回合已排定 Tatsugiri 行動（B1）。
- **Trace 篩選/複製用 raw ability**：`target.getAbility().flags.notrace` 與 `target.ability !== noability` 不受 Gastro/NG 抑制影響（B2）；只有 Trace 持有者自身是否 ignored 看 effective。`abilityState.seek` 屬於能力狀態，換特性/Transform/clearVolatile 必須清除；`run_update_event` 需重試 seek 並消耗 Showdown `sample` 的 `random(n)`（含 n=1），否則 PRNG 整條偏移（B5）。
- **能力狀態旗標清理**：NG `abilityState.ending` 以 `MON_NG_ENDING_BIT` 暫存時，任何非 NG `setAbility`/Mummy/Skill Swap/Transform/Mega 路徑都要清 `ending` 與 Trace seek（N2）；否則後續再取得 NG 會誤判。
