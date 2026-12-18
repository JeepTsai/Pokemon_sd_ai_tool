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
| M3c | 異常/易變狀態與守住 | 🚧 M3c-1/2/3/4/5 ✅（`e509e56`/`4ac5f87`/`d946869`/`a58fd2e`/`7909d67`）＋ 複驗 B1–B18 全修（`d2e06c1`/`19e2243`/`c06c17b`；135 案例/12195 檢查）；剩餘屬 M3d（同種子多回合校準）＋ M3c 全量複驗 | 異常/易變狀態、守住家族、回合末 residual |
| M3d | 同種子多回合校準 | 🚧 **M3d-1 ✅**（`9645b89` 產生器+黃金、`bb0c453` 引擎+13 案例/4142 檢查零誤差、複驗 PASS＋N1 更正 `c6631ae` 後續）→ **M3d-2**：擊倒後強制換人（批二至五全閉環）＋批六一 maxpp[] 持久化＋批六二 Instruct 同回合二次行動＋批六三 foeSide Pressure+mustpressure（hazard 路徑）皆 ✅；剩餘：N-b 正式 bench（M4） | 多回合狀態逐位元比對（W 回合末 PRNG＋Stx 22 欄） |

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

### 4.1 M3d 開工設計（2026-12-18 記錄，M3c 全量複驗通過前僅設計不動工）

- **M3d-OPEN-1 決策（關閉）**：**不移植 sodium、不取代 PCG32**。理由：(a) 校準只需一種
  確定性 PRNG——Gen5 LCG 已 1:1 對齊（135 案例），全部校準案例走 seed "n,n,n,n"；
  (b) SodiumRNG 屬 Showdown 線上對局之 seed 來源分佈，模擬器無需重現「線上 seed 生成」；
  (c) PCG32 保留生產路徑（M4 OpenMP 每執行緒獨立 stream 正適合）；(d) ABI 不動
  （`SimRng` union 16B 不變）。
- **產生器**：重用 gen_turn_cases.mjs 之戰場建構（`newBattle` 直建 BattleCtor、
  format `gen9championsdoublescustomgame@@@!Team Preview`）與注入/序列化函式；
  多回合 = 對同一 battle **逐回合 `battle.choose()`**，每回合末 dump 黃金狀態。
  擊倒/強制換人屬 M3d-2（M3d-1 案例以高 HP/低威力避免之）。
- **多回合案例格式**（`sim/tests/cases/multiturn_cases.txt`；沿用單回合行標籤＋擴充）：
  `T/S/M/L/X/Y/B/H/U/F` 同單回合（注入僅作用於第 1 回合前）；
  每回合 = `A`×4（指令）→ `P/Q/R` per-action 快照（保留——分歧點定位）→
  `W <w0..w3>`（**回合末** PRNG words，回合結束觸發比對）→ `HPe`×4 →
  `Stx`×4 → `Sld`×2 → `Fld`。
  `Stx` = Stt 12 欄（status/vol_lo32/vol_hi24/boost×7/streak_n/stall_turns）
  ＋跨回合新欄 `active_turns`/`last_move_id`/`pp×4`（共 16 值）——
  此三欄單回合案例從未比對（M3d 主要獵場）。
- **M3d-1 案例集**（~12 案例×2–4 回合）：mt_protect_streak2/3（1/3、1/9 骰，
  掃 seed 得成功/失敗兩路徑）、mt_sleep_wake、mt_freeze_thaw（注入 frz+count 跨回合）、
  mt_fakeout_first_only、mt_flinch_cleared、mt_tailwind_speed_expire（Q 快照速度線）、
  mt_tox_escalate（stage 跨回合累積）、mt_weather_sandstorm_expire、mt_grassy_heal、
  mt_confusion_snap_out（33% 自傷/痊癒）、mt_trickroom_expire、mt_protect_then_attack
  （streak 重置）。
- **已確認 C 端缺口（實作時補）**：
  - **Fake Out「僅換入後首回合可用」**：champions mod 以 `onDisableMove` 實現
    （`activeMoveActions ≠ 0` → `disableMove('fakeout')`；base `onTry` 另判
    `activeMoveActions > 1` = 同回合重複行動）；`runMove` 進入即 `++`、`switchIn` 歸零、
    endTurn **不歸零**（每回合末重判）。C 端 `VolatileCounters` **無此欄位**、
    sim/src 無 fakeout 判定（單回合案例第 1 回合恆通過——空測盲區）。
    補法：VolatileCounters 尾部擴 `active_move_actions`（1B；值域 0..3 足夠——
    僅需判 0/1/≥2）＋ endTurn 重判 disabled。**ABI 註記**：結構尾部擴充
    （VolatileCounters 16→17B、MonState 104→105B、_Static_assert 同步），
    既有欄位語意/位移不變；bindings 未建（M4）、唯一 ABI 消費者為測試執行檔，
    屬計畫內擴充（非推翻）。
  - slp 注入不支援（需攤平計數骰）→ mt_sleep_wake 以實際招式施放
    （Hypnosis/Sleep Powder——M3c st_sleeppowder 已通過命中+計數骰路徑）。
  - tox stage 上限 7（M3c 遺留註記）於 mt_tox_escalate 一併驗。
- **驗收**：`make test` 同時跑 turn_cases.txt（135）與 multiturn_cases.txt
  （`test_turn` 依案例內 `N <rounds>` 行自動切換多回合路徑）；全案例每回合
  PRNG words + Stx 16 欄 + HPe/Sld/Fld 逐位元零誤差；sanitize-trap PASS；
  產生器重跑逐位元相同。
- **M3d-2 進度（批二後，2026-12-18）**：
  - ✅ nopp＝choice 層事件（`PPi` 注入行 + `mt_nopp_exhaust`）；
  - ✅ 擊倒後強制替換（`battle_replace_apply/commit` API、`Rp` 案例行、
    `mt_faint_replace` 三回合、擊倒回合 endTurn 雙分支（有備援凍結待
    commit 補跑／無備援照跑）、開局 turns=1 之謎統一解、position-swap
    remap、複驗 N1-N3 加固（apply/commit 拆分、同雙佔防護、choice 編號
    remap 反查）；
  - 批三候選：Instruct 同回合二次行動（base fakeout onTry>1）、
    MonState maxpp[]（N4）、多替換（雙側同回合擊倒）案例、
    foeSide Pressure 例外+mustpressure（需 hazard 路徑）。
  - ✅ Instruct 同回合二次行動（批六二，2026-12-18）：effect_id 16 +
    MOVE_FLAG_FAILINSTRUCT(bit26) 編碼；turn.c instruct 分派（失敗條件
    lastMove/flags/pp、prioritizeAction order=3 unshift、resolveAction
    完整解析含 FractionalPriority）；base fakeout onTry（>1 → -fail，
    deductPP 之後、hitStep 之前）；VolatileCounters.last_move_target
    （moveUsed/clearVolatile 生命週期，尺寸 18 不變——吸收 pad byte）；
    4 案例（repeat/fakeout onTry fail/nopp fail/cross-turn）＋突變
    a-d 自查；產生器 choiceLines 負 loc regex 修（單回合同修、輸出
    byte 不變）。剩餘：foeSide Pressure+mustpressure、N-b 正式 bench。
  - ✅ foeSide Pressure+mustpressure＋hazard 路徑（批六三，2026-12-18）：
    effect_id 17（HAZARD：spikes/stealthrock/toxicspikes/stickyweb，
    層數入 SideState.hazard_flags）＋MOVE_FLAG_MUSTPRESSURE(bit27)；
    getMoveTargets pressureTargets 1:1（foeSide 例外/mustpressure 覆寫
    全活敵方）；TARGET_FOE_SIDE 分支（tryPrimaryHitEvent 跳過——GAG/
    守住不攔 hazard；spreadMoveHit targets[0].side 單次施加）；foeSide
    getTarget 三骰位（build×2/tail resort/執行——PRNG 猴補丁釘清）；
    **Haz 行格式**（hazard_flags 逐回合比對，三方同步交付）；4 案例
    （spikes mustpressure／stickyweb 例外+重複 fail／terablast normal
    覆寫／goodasgold 繞過）＋突變 a-d 全爆。M3d-2 至此全閉環；剩
    N-b 正式 bench（M4）。

## 5. 風險與既有債務連結

- WORKLOG M2c 複驗之非阻斷建議（`psywave` 亂數、`endeavor` uint16 回繞、混亂 target）
  依賴 M3 執行環境，於 M3b 併入。
- 吞吐量基準（M4 前置）需 turn engine，M3a 完成後即可搭 bench 骨架（M4 交付）。
