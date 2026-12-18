# 002 — M3 回合引擎拆分設計（M3a / M3b / M3c / M3d）

狀態：M3a **已完成交付**（2026-12-18；22 案例 / 499 檢查零誤差，見 WORKLOG）；
M3b/M3c/M3d 待開工 ｜ 上游依據：`docs/PLAN.md`、`001-c-sim-architecture.md` §3/§4/§6.1、
`docs/WORKLOG.md`（M2 於 `1a48996` 完成）。
行為基準（Oracle）：`data/vendor/pokemon-showdown/sim/`（**以 dist/ 實際執行版為準**，
`sim/*.ts` 與 dist 有版本差異——champions mod 覆寫 getActionSpeed / hitStepMoveHitLoop）。
一律 1:1 轉譯、禁止自行發明。

## 0. 拆分理由與執行狀態

| 段 | 名稱 | 狀態 | 主要交付 |
|---|---|---|---|
| M3a | 行動佇列與速度線 | **✅ 完成** | `turn.h/turn.c/statcalc.c` + Gen5 PRNG + `test_turn.c`（22 案例） |
| M3b | 命中與免疫管線 | **✅ 結案**（驗證員宣告無剩餘阻斷，38 案例/995 檢查 + 38/38 獨立 Oracle 比對）| move 執行主幹（目標/命中/免疫/多擊/反傷/固定傷害/瀕死標記）+ effect_id 編碼 + HPe 比對（案例擴至 36） |
| M3c | 異常/易變狀態與守住 | 🚧 M3c-1/2/3/4 ✅（`e509e56`/`4ac5f87`/`d946869`/`a58fd2e`）＋ 複驗 B1–B12 全修（`d2e06c1`/`19e2243`；116 案例/10485 檢查）；M3c-5 收尾待開工（Wonder Guard/Simple/Contrary/selfDrops/Fake Out activeMoveActions）＋ M3c-3/4 修復後複驗 | 異常/易變狀態、守住家族、回合末 residual |
| M3d | 同種子多回合校準 | 待開工 | Showdown PRNG C 移植 ✅（Gen5 已移植）+ 多回合狀態逐位元比對 |

---

## 1. M3a — 行動佇列與速度線（範圍細節）

### 1.1 Oracle 依據（已逐行確認之關鍵事實）

1. **排序五鍵**（`battle.ts` `comparePriority`，行 419–426）：
   `order` 小者先 → `priority` 大者先 → `speed` 大者先 → `subOrder` 小者先 → `effectOrder` 小者先。
2. **order 常數表**（`battle-queue.ts` `resolveAction`，行 173–204）：
   `team:1, start:2, instaswitch:3, beforeTurn:4, beforeTurnMove:5, revivalblessing:6,
   runSwitch:101, switch:103, megaEvo/X/Y:104, runDynamax:105, terastallize:106,
   priorityChargeMove:107, shift:200, move:200（預設）, residual:300`。
   → 玩家 switch（order 103）永遠先於 move（order 200）執行，與速度無關；
     Mega/太晶 action 以 `unshift` 掛在該 pokemon 的 move 之前（order 104/106 仍皆 < 200）。
3. **平局處理**（`battle.ts` `speedSort`，行 444–475）：
   Selection Sort，同鍵值組以 PRNG `shuffle`（Fischer–Yates，`prng.ts` 行 150：
   `nextIndex = random(start, end)`）重排——**平局洗牌消耗 PRNG 串流**，M3a 即須
   以與 Showdown 完全相同的方式消耗亂數（見 §4 M3d PRNG 平行約束）。
4. **招式 priority**（`battle.ts` `getActionSpeed`，行 2689–2733）：
   - `priority = move.priority`（**取基礎招式表值**，註解明言避免 Prankster 等重複疊加）
     → 經 `ModifyPriority` 事件鏈（特性：Prankster/Gale Wings/Stall/Mycelium Ability/
     Quick Draw 之 FractionalPriority…——實作時逐項對照 dex-abilities/dex-items）。
   - `action.priority = priority + fractionalPriority`；`fractionalPriority` 來自
     `FractionalPriority` 事件（道具如 Lagging Tail/Quick Claw/Custap Berry）。
5. **實算速度**（`pokemon.ts` `getActionSpeed` 行 662–670 + `getStat` 行 617–660）：
   `stats[SPE]`（基礎實算值）→ `ModifyBoost` 事件 → boostTable floor → `ModifySpe`
   事件鏈（順風 2x、麻痹 0.5x、講究圍巾 1.5x、負擔 2x、慢啟動 0.5x、古代活性/夸克充能…
   皆為該事件 handler）→ **Trick Room：`speed = 10000 - speed`** → `trunc(speed, 13)`。
6. **Mega 與本回合速度**：Gen 7 有 `deferPriority` 特殊路徑（`battle-queue.ts` 行 258、
   `battle.ts` 行 2928）；Gen 9 路徑下 Mega 後速度用於本回合行動順序之確切機制，
   實作時須以 `runAction('move')` / `runMegaEvo` 逐行確認並寫回本文件（**M3a-OPEN-1**）。

### 1.2 C 端交付

- `sim/include/turn.h`：`TurnAction`（order/priority/fractional_priority/speed/sub_order/
  effect_order/actor/team_idx/slot/move_id/target_loc）、`turn_queue_sort()`、
  `turn_step()` 無狀態 API 骨架（`battle_state + joint_action → next_battle_state`）。
- `sim/src/queue.c`：order 常數表、`resolve_action()`、`compare_priority()`、
  `speed_sort()`（Selection Sort + 平局 shuffle，PRNG 呼叫序列與 Showdown 一致）。
- `sim/src/statcalc.c`：`MonConfig → MonState.stats`——Reg M-A+ 為 CL stat points 制
  （單項 0..32、總計 <=66，battle init 驗證）：HP = base + 點數 + 75、其他 =
  base + 點數 + 20、性格 `tr(tr(stat*110,16)/100)`（減攻 /90）；IV 不進公式。
  經引擎實測驗證（Charizard Modest SpA32 → 177、Garchomp Jolly Atk32 → 182）。
  `mon_effective_speed()`（boosts + ModifySpe 事件鏈 + Trick Room 10000 反轉 + trunc13）。
- M3a 內 move 執行為 **no-op 佔位**（只佔排序位置、不擲傷害骰）；switch/mega/太晶執行
  基礎版（型態/屬性/能力值重算），switch-in 事件（入場釘刺/特性觸發）完整版留 M3c。
- `sim/tests/test_turn.c` + `data/scripts/gen_turn_cases.mjs`：
  Oracle 用固定 seed Showdown Battle 跑雙打回合，匯出**行動順序序列**（choice:pokemon:move
  之先後）為黃金基準；案例維度：速度同點/Trick Room/順風/麻痹/圍巾/負擔/Prankster/
  Stall/Gale Wings/Lagging Tail/Custap/Quick Draw/併用/平局洗牌/switch 先於 move/
  mega 後速度/Mega 石+圍巾組合。誤差容忍 = 0（順序完全一致）。

### 1.3 M3a 驗收

- `mingw32-make test` 0 警告；test_turn 順序案例全 PASS；sanitize(-trap) PASS。
- c-sim-verifier 複驗：抽查 ≥ 5 案例以 Showdown 引擎獨立重算，順序 MATCH。

---

## 2. M3b — 命中與免疫管線

- move 執行主幹（`battle-actions.ts` `runMove`/`useMove`/`tryMoveHit` 1:1）：
  目標重導向（Follow Me/Rage Powder/重導向事件）→ 守住/替身攔截前置 →
  命中判定（accuracy + evasion + Ohko 特例 + no-defense 階級）→
  免疫管線（能力型免疫：Levitate/Flash Fire/Water Absorb 等，含 `ignoreImmunity`）→
  呼叫 M2 `damage_calc_roll` 套用 HP → 多段命中（--minhits/--maxhits 亂數）→
  反傷/吸取/固定傷害路徑收尾。
- M2 已知待併入：能力型免疫、多段命中、`psywave` 亂數、`endeavor` 負值防護
  （WORKLOG M2c 待辦清單）。
- 校準：`gen_hit_cases.mjs` 匯出「命中與否 + 每擊傷害 16 段」黃金案例。

## 3. M3c — 異常/易變狀態與守住

- 異常狀態：施加（機率/繼承免疫）、灼傷/麻痹行動影響、睡眠倒數、回合末 residual
  （毒/灼/束縛/詛咒/鹽醃/寄生種子…）。
- 易變狀態：替身、混亂、挑釁、再來一次、定身法、聚氣、鳥嘴蓄力…（§4.1 位元表全表）。
- 守住家族：Protect/Spiky Shield/Baneful Bunker/Burning Bulwark/Silk Trap/King's Shield
  + `protect_streak` 1/3^n 衰減 + side 版（廣域/快速/戲法防守）。
- 擊掌奇襲/迎頭一擊之 `active_turns` 判定、換手清掃（`VOL_MASK_SWITCH` 一鍵清除）。
- 校準：同種子單回合「狀態差分」案例（施放前後完整 BattleState dump 對比）。

## 4. M3d — 同種子多回合校準（含 PRNG 平行約束）

- **Showdown PRNG C 移植**：`prng.ts` 預設 seed 前綴 `sodium`（SodiumRNG，32-byte seed
  buffer）；校準模式必須 1:1 移植（`random(n)`/`chance`/`shuffle` 全同序）。
  生產路徑可保留 PCG32，但校準走 sodium 分支；是否以 sodium 全面取代 PCG32
  待 M3d 開工時決策（**M3d-OPEN-1**；若取代屬 ABI 變更，僅動 `BattleState.rng` 欄位）。
- **PRNG 呼叫序列一致**：M3a 起所有擲骰/洗牌即按 Showdown 順序呼叫；M3d 之比對本質是
  「同 seed + 同指令序列 → 逐回合 HP/階級/計數/順序 全同」，任何提前偏離都會在 M3d 爆掉。
- `data/scripts/gen_multiturn_cases.mjs`：BattleStream 固定 seed + 指令 log，
  產生多回合黃金狀態序列；`test_turn.c` 多回合模式逐位元比對。

## 5. 風險與既有債務連結

- WORKLOG M2c 複驗之非阻斷建議（`psywave` 亂數、`endeavor` uint16 回繞、混亂 target）
  依賴 M3 執行環境，於 M3b 併入。
- 吞吐量基準（M4 前置）需 turn engine，M3a 完成後即可搭 bench 骨架（M4 交付）。
