# oracle-notes — Showdown Oracle 硬知識（實測確認的事實）

> 對象：任何需要「查 Showdown 引擎行為」的任務。
> 本檔記錄**實測/逐行確認過**的事實。未標注「未考古」的條目都有 dist 行號
> 或實驗佐證。新確認的事實 append 到對應小節。

## §1 dist 是唯一真理；champions mod 有大量覆寫

- 校準基準 = `data/vendor/pokemon-showdown/dist/sim`（編譯後 JS）。
  `sim/*.ts`（源碼）與 dist **可能不一致**（champions mod 重寫）。
- 已知 champions 覆寫（讀主線會錯的點）：
  - `getActionSpeed`：Trick Room = **-speed**（取負），非主線 `10000-speed`；
    無 trunc13。
  - 完全麻痹 = **1/8**（主線 1/4）。
  - `hitStepMoveHitLoop`、`getActionSpeed`、`par` 皆為 mod 重寫
    （WORKLOG M3a 起）。
- **Fake Out 雙語意**（moves.js champions mod；2026-12-18 四層實測）：
  - base `onTry`：`activeMoveActions > 1` → fail（同回合第二次行動）；
  - champions `onDisableMove`：`activeMoveActions ≠ 0` → `disableMove`（endTurn 標記）。
  - **作用層＝request 端**：R2 的 `getMoveRequestData().moves` 中 fakeout
    `disabled:true` → 正規玩家**選不了**（客戶端不送）。硬送非法 choice 時
    server 驗證層拒絕：`choose()` 回 false、`side.choice.error = "Can't
    move: Garchomp's Fake Out is disabled"`、`actions:[]` → p1 未提交 →
    turnLoop 不啟動 → **整場 no-op（PRNG/turn/PP 全不動）**。
    —— C 端 `turn_step` 回 `-3` 之語意＝此防呆，非真實戰鬥路徑
    （policy 的 action mask 不應產生此輸入）。
  - format：`gen9championsdoublescustomgame@@@!Team Preview`。
- 查 mod 覆寫：`dist/data/mods/champions/{moves,abilities,items,conditions,
  scripts}.js`；查不到再回 `dist/data/*.js`（base）。

- **OTS `|showteam|` 不含 EV/IV（2026-12-19 實測＋源碼）**：replay log 之
  `|showteam|p1|<packed>` 由 `sim/battle.ts` 產生，刻意設
  `evs: null!, ivs: null!`（VGC 隊伍表不公開努力值）——packed 欄序
  `name|species|item|ability|moves|nature|evs|gender|ivs|shiny|level|happiness|misc(hpType,pokeball,gigantamax,dynamaxLevel,teraType)`
  （`sim/teams.ts pack()`）。champions `scripts.ts statModify` 把
  `set.evs[stat]` 直接當能力點數用（HP=base+evs+75、其餘=base+evs+20），
  故 replay 無法還原精確能力值——replay→C 狀態重建必須處理此不確定性。
- **Replay API（2026-12-19 實測）**：format id = `gen9championsvgc2026regmd`
  / `gen9championsvgc2026regmdbo3`；天梯名單
  `https://pokemonshowdown.com/ladder/{基礎format}.json`（bo3 去後綴）；
  `search.json?user=&format=&page=`（page 1 起、空陣列=完）；
  `https://replay.pokemonshowdown.com/{id}.json`。無 User-Agent 標頭會
  403，帶一般 UA 即可。
- **Replay log 換人分類（2026-12-19 解析器實作）**：回合內 `upkeep` 前
  且尚無 `|move|` 的 `|switch|` = 主動換人（switch action order 103 <
  move 200）；`upkeep` 後或已有 move 後的 switch = 擊倒強制替換；
  `|turn|1` 前的 switch = leads。`|showteam|` 行因 packed team 自身含
  `|`，解析須只切前 3 個分隔符。
- **Champions HP 百分比 = floor（2026-12-19 源碼 `sim/pokemon.ts getHealth`）**：
  `Math.floor(100 * hp / maxhp)`、最小 1（`hp > 0`），20% 起加 `y`、
  50% 起加 `g` 後綴（`|44/100` 非 44.x）；與 gen7+ ceil 不同。重播
  交叉驗證 HP 百分比須用 floor。
- **Mega 形態換下再上場不退化**：log 的 `|switch|` details 會是 Mega 名
  （`Raichu-Mega-Y`、`Garchomp-Mega-Z`、`Tyranitar-Mega`），但
  `species_id` 不變——以 showteam 隊伍回查索引時須用 `species_id` fallback。
- **蓄力招（Solar Beam 等）log 格式**：首回合 `|move|actor|Solar Beam||[still]`
  無 target，目標記於隨後 `|-anim|actor|Solar Beam|target`；parser 已把
  `-anim` 補回該 action 的 target（2026-12-19）。
- **C 引擎無 PHASE_FORCE_SWITCH**：`state.phase` 除 game_over 外恆為 1；
  擊倒待替換的判定 = 場上 active 帶 `MON_PERM_FAINTED`（volatile_flags
  bit 63）且 `state.turn` 凍結；之後逐隻 `sim.replace_apply` +
  `sim.replace_commit`（turn++）。`replace_apply` 未 faint 回 `-3`、
  已在場/不可用回 `-4`；`replace_commit` 無 pending 回 `-5`。
- **OTS showteam 能力點數未公開的後果（2026-12-19 實測 5 場 OTS）**：
  以全 0 點（`assume_evs`）重建時，HP% 與 replay 幾乎每回合都有偏差
  （例如 sim=34 vs log=38、sim=100 vs log=90、sim=55 vs log=5），
  且模擬器部分機制未完整（Helping Hand 增傷、Grassy Seed、Commander 等）
  亦造成分歧——重播必須以 log HP% 交叉驗證即時停損，不可讓漂移狀態
  繼續產生訓練標籤。

## §2 回合生命週期計數器（實測 2026-12-18）

| 計數器 | init | 換入(switchIn) | runMove | endTurn | 備註 |
|---|---|---|---|---|---|
| `activeTurns` | 0 | **0** | — | **+1**（fainted skip） | **開局 lead：battle ctor 完成後 = 1**（dist sim 3 個寫入點皆非其源，開局 +1 之確切行未考古——校準事實即可） |
| `activeMoveActions` | 0 | **0** | **+1（進入即加，含中止）** | 不歸零 | endTurn 之 `runEvent('DisableMove')` 每回合重判 |
| PP | maxpp | — | -1（nopp 早退不扣；雙扣路徑見 turn.c 693-703） | — | maxpp = (pp/5+1)*4 |

- **champions mod scripts.init()：全招式表 pp>20 一律夾 20**（資料層，
  dist data/mods/champions/scripts.js init()；build_static_db.py:803
  同步夾制——splash 40→20 → maxpp 20，非 36。查 pp 值以 staticdb.bin
  為準，勿用 base dex 原始 pp 推算）。

## §3 endTurn 順序（battle.ts 1656–1835）

1. `turn++` → dynamax 移除（Gen9 VGC 不觸發）
2. per-side per-mon：`moveThisTurn=''`、`newlySwitched=false`、
   `usedItemThisTurn` 等清旗（turn≠1 條件）
3. 所有 moveSlot `disabled=false` → `runEvent('DisableMove')` →
   逐 move `singleEvent('DisableMove')`（**fakeout disable 在此**）→
   `cantusetwice` lastMove 檢查
4. TrapPokemon / MaybeTrapPokemon 事件
5. fainted skip → `activeTurns++`
6. `add('turn', turn)` → makeRequest('move')

C 端對齊點：`turn_step` 尾段（turn++ → active_turns++，fainted skip）；
回合末差分取樣點 = `turn_step` 返回後（與 `battle.choose()` 返回同點）。

## §3b 擊倒與替換（M3d-2 三回合鐵證 mt_faint_replace，2026-12-18 實測）

- **擊倒回合之 endTurn**：死者側**有活備援** → requestState='switch' →
  turnLoop 提前返回 → **endTurn 不跑**（turn/active_turns 凍結）；
  **無備援** → 無 request → turnLoop 正常收尾 → **endTurn 照跑**。
- **替換是回合間 request 子階段**：`choose(side,'pass, switch N')` 一送即
  生效（PRNG 零耗；內部 instaswitch+runSwitch 兩 action 屬回合間語意、
  不入回合快照）；**替換 commit 補跑 endTurn**（turn++、場上含剛換入者
  active_turns++）。
- **開局 lead activeTurns=1 之謎的最終統一解**：ctor 期 commit 跑
  endTurn——與替換 commit 同構；換入當下=0（switchIn），補跑 ++ → 1。
  「經 request 階段的換入，值=1；回合內 switch action 換入=0」。
- 換入者**當回合即可行動**（與主動 switch action「當回合不行動」不同）；
  active_move_actions=0（換入回合 Fake Out 可用）。
- `faint` 不清 `activeTurns`（死者 Stx 比對維持 init 值）。
- **Showdown side.pokemon 有 position swap**（替換後陣列序變）——
  dump 的 team 一律 remap 回 M 行原始編號（C 端 mons 索引為 ABI 基礎）。
- **雙死替換時序（2026-12-18 複驗 B1 更正——先前「p1 延至 R2」為 dbg
  印表不足之誤判）**：雙死僅是「兩側同時 pending → **第一側 choice 不
  commit**」；第二側提交之 commit **同批執行兩側 instaswitch、endTurn
  一次**——到達狀態與 C 之 apply×N+commit×1 完全一致（探針 5124 檢查
  全綠）。choice 編號皆在 identity 期送出；remap 須**批次後雙側重建**
  （逐側重建會 stale）。**全滅**（無活成員）→ checkWin → game over
  → runAction 即 return（後續 move/residual/endTurn 全不跑——小隊伍
  以 cfg.species_id≠0 界定成員，板凳不算活）。「僅 1 活體」之 choice
  為**單 token**（雙 choice 會被拒 "more choices than unfainted"）。

## §4 行動順序與佇列（battle-queue.ts / battle.ts）

- resolveAction orders：team 1 / start 2 / instaswitch 3 / beforeTurn 4 /
  beforeTurnMove 5 / revival 6 / runSwitch 101 / switch 103 / mega 104 /
  dynamax 105 / tera 106 / priorityCharge 107 / shift & move 200 / residual 300
- comparePriority：order asc → priority desc → speed desc →
  subOrder asc → effectOrder asc
- speedSort = Selection Sort；**同鍵組 Fischer-Yates 洗牌消耗 PRNG**
  （`nextIndex = random(start, end)`）。
- Gen8+ 每 action 後動態重排：僅當下一個 action 是 move
  （turn.c tail_resort）。
- spread 招式（TARGET_ALL_ADJACENT/FOES）：resolveAction 的 getTarget
  恆擲 1 骰；TARGET_ALL/FOE_SIDE/ALLY_SIDE/ALLY_TEAM **不走**
  hitStepMoveHitLoop → champions 2× Update 不觸發（B4 gate）。
- **Instruct 佇列插入（M3d-2 批六二，dist 逐行釘清 2026-12-18）**：
  - `instruct.onHit` 成功 → `queue.prioritizeAction(resolveAction(
    {choice:'move', pokemon:target, moveid, targetLoc})[0])`——新
    action **不在 list** → splice 不命中 → `order=3`、`list.unshift`
    最前（跳過速度序）。instructed action 走**完整 runMove**
    （battle-actions.js:372 註解：僅 Instruct/Pursuit/Dancer 用
    runMove）：activeMoveActions++、deductPP（含 Pressure）、
    moveUsed（lastMove 覆寫）、base fakeout onTry。
  - 失敗條件（onHit return false）：無 lastMove、lastMove.flags
    failinstruct/charge/recharge、moveSlot.pp<=0；`-fail` 由
    runMoveEffects 之 didAnything=false 路徑印出
    （battle-actions.js:1155-1161，非 hitStepMoveHitLoop）。
  - **base fakeout onTry（activeMoveActions>1）分派點＝
    battle-actions.js:551 `singleEvent('Try')`**——在 deductPP
    之後、全部 hitStep 之前：失敗＝-fail 且零骰、PP 已扣
    （instructed Fake Out 實測 pp 12→8）。
  - `lastMove`/`lastMoveTargetLoc`：moveUsed 寫入（目標loc＝玩家
    選擇、非重導向後）、clearVolatile（switch-out）清 null、
    **跨回合持久**（R2 instruct 重播 R1 之招實證）。
  - **instructed action 不入任何 P/Q 快照**（插入於某 action 執行
    中、下一快照前已 shift）——可觀察特徵＝快照數 +1＋「instruct
    執行前後兩快照佇列逐字相同」。
  - resolveAction 對 instructed action 跑**完整解析**（!midTurn）：
    FractionalPriority 事件（Quick Claw 骰）＋ getActionSpeed。
- **foeSide 招之 getTarget 骰位（批六三 probe 猴補丁釘清；PRNG 對齊
  關鍵）**：champions getTarget（scripts.js:95）對 foeSide/spread 之
  validTargetLoc 恆 false → getRandomTarget → randomFoe 必擲 1 骰
  （self/all/allySide/allyTeam 類回自身無骰）。**三個骰位**：
  1. 佇列建構 resolveAction（battle-queue.js:167 目標 pick ＋ :173
     getActionSpeed→getTarget）＝2 骰；
  2. **每次 Gen8+ tail resort 之 getActionSpeed**（battle.js:2446 對
     佇列中每個 move action）——foeSide action 在佇列中即各擲 1 骰
     （含它尚未執行時的每次重排）；
  3. 執行期 runMove getTarget（battle-actions.js:260）＝1 骰。
  C 端對應：turn_step 建構（2 骰既有）＋ tail_resort/TA_MOVE 執行段
  之 spread 條件擴及 TARGET_FOE_SIDE。

## §5 狀態與 volatile 語意快查

- slp：statusState.time 計數（每回合 BeforeMove `time--`；<=0 痊癒續行）。
  **注入不支援**（有骰）。
- frz：time 倒數 + 每回合 1/4 解凍骰（命中痊癒續行）；注入 128+time 無骰。
- confusion：time--（歸零痊癒）；33% 自傷（getConfusionDamage =
  random(16) 鏡像 40-power typeless）；volatile 'confusion' duration 由
  施放時骰定。
- 守住家族：首用無骰必成 → `stall.counter *= 3`（n 次成功率 1/3^n，
  上限 6=729）；失敗 → stall 刪除（streak 歸零）；duration 2；
  residual 倒數至 0 時 counter 一併歸零。
- tox：residual `stage++`（上限 7）→ 傷害 = max(maxhp/16,1) × stage。
- **Magic Guard**（複驗 B7，2026-12-18 實測）：onDamage 攔**所有非直接
  傷害**——沙暴 ✓、brn/psn 回合末 ✓、tox 回合末（**stage++ 前置照做**、
  僅傷害被攔，Clefable tox 回合末 HP 不動 + stage=1 實測）。
  反例：direct damage（招式傷害）不受 Magic Guard 影響。
- **frz 雙路徑（2026-12-18 複驗更正）**：`setStatus('frz')` **有**跑
  champions onStart（`startTime=time=3`）——此前「注入繞過 onStart →
  time undefined → NaN」之記載**有誤**（128 之真因＝U 行 dump 組於全部
  回合後、痊癒使 time 讀空——已由注入當下快取修復）。正常路：每回合
  BeforeMove `time--`（歸零痊癒無骰）＋擲 1/4（time>0 時）。C 端
  status bits time==0 之「純 1/4 骰」分支為 **defensive-only**（Showdown
  正常 API 到不了——真實 time 0 不存在），無案例錨定、勿當已測行為。
- **Pressure × 全場招**（getMoveTargets）：`pressureTargets = targets`；
  `all` 類招（sandstorm/grassyterrain）targets = **敵方全體** → 一次
  行動 PP 扣 1+敵方 Pressure 數；`foeSide` 例外=空、`mustpressure`
  flag = 全 foes（批六三已落地——完整語意見下則）。
- **Pressure pressureTargets 完整語意＋foeSide hazard 路徑（批六三，2026-12-18
  probe 實測）**：
  - pokemon.js:526-533 順序：`pressureTargets = targets` → foeSide 且無
    mustpressure → **空**（stickyweb：敵方雙 Pressure 仍僅 -1/用）→
    flags.mustpressure → **全活躍敵方**（foes()——**覆蓋 foeSide 例外**）。
    spikes/stealthrock/toxicspikes/terablast 帶 mustpressure：probe 實測
    Spikes 20→17、Tera Blast 12→9（敵方雙 Pressure）。champions
    getMoveTargets 覆寫僅多 commanding 過濾（Tatsugiri 場景）。
  - 消費端 battle-actions.js:458-470：每 pressureTarget 跑 DeductPP 事件
    → Pressure handler（isAlly 豁免）各 +1 → deductPP(extraPP)。
  - foeSide 效果＝spreadMoveHit targets[0].side 單次 addSideCondition；
    **tryPrimaryHitEvent 全段跳過**（battle-actions.js:961-964）→
    守住（hazard 無 protect flag 本就不攔）與 **Good As Gold 皆不攔
    hazard**（mt_hazard_goodasgold 鐵證）。層數：spikes 1..3（滿 3
    onSideRestart false）、toxicspikes 1..2、stealthrock/stickyweb 無層數
    （重複施加 fail）。
- 天氣/場地：duration 倒數於 residual；清除（歸零）→ eachEvent 1 sort
  無 callback；殘留 callback 對**所有天氣** speedSort（B4）。
  道具延長：Heat/Damp/Smooth/Icy Rock → 8 回合；Terrain Extender → 8。

## §6 產生器可驅動性（實測）

- `new BattleCtor({formatid, seed:[w0..w3], p1:{team}, p2:{team}})`：
  ctor 完成即開局（turn=1、lead 已 active）。
- 逐回合：`battle.choose('p1', 'move 1, move 1')` + `battle.choose('p2', ...)`
  = 同步跑完一回合；回合末讀 `battle.prng.rng.seed`（4×16-bit 字，
  = C `gen5_get_words` 鏡像）。
- 快照：monkey-patch `battle.runAction`（每個 action 執行前取
  `battle.queue.list` + PRNG words）。
- 擊倒會觸發強制換人 request → choose 語意改變：
  **M3d-1 案例避免擊倒**（備援換人屬 M3d-2）。

## §8 M3e 效果／觸發層（2026-12-19 逐行＋案例 25–35 校準）

- **開局流程**：`new BattleCtor` 建構即跑 `start` action（無 Team Preview
  時）：4 隻 lead 依次 `switchIn`（side0 slot0/1 → side1 slot0/1）各
  `queue.insertChoice({choice:'runSwitch'})`（同速窗口 PRNG），接著
  `runSwitch` 吸收佇列頭部 runSwitch → `speedSort(allActive)`（同速
  PRNG shuffle，`speedOrder` 記錄 fieldPos 序）→ `fieldEvent('SwitchIn',
  switchersIn)` → `runAction` 尾段 `eachEvent('Update')` → `endTurn`
  （turn=1、activeTurns=1）。建構前 PRNG seed = 傳入 seed（可用 `S0`
  行校準；ctor 後種子 = `S` 行）。
- **SwitchIn handler 排序**：`resolvePriority(callbackName 'onSwitchIn')`：
  order asc（無→2^32 最後）→ priority desc（seeds `onSwitchInPriority -1`、
  Booster Energy -2）→ speed desc 其中 **speed = pokemon.speed -
  speedOrder.indexOf(fieldPos)/4**（整數速度下不同個體不產生 exact tie）
  → subOrder asc（Ability 7 / Item 8）→ effectOrder asc。`getCallback`
  把無 `onSwitchIn` 的 Ability/Item 映射到 `onStart`；`onAnySwitchIn`
  （Commander）對所有 active 收集、不受 targets 限制。
- **`switchIn` swap 位置**：`battle-actions.js` switchIn 會 swap
  `side.pokemon[oldActive.position]` 與 `[pokemon.position]`（主動換人亦
  然）→ 快照 team 欄需 remap；Mega/形態以 `species.baseSpecies` 回查。
- **field.setWeather / setTerrain**：同天氣（ability）或同場地 → return
  false（無 event、無 PRNG）；成功 → `eachEvent('WeatherChange' /
  'TerrainChange')`：`speedSort(actives, (a,b)=>b.speed-a.speed)` 平局
  shuffle 耗 PRNG，再對每個 active（排序後）跑自身 onWeatherChange /
  onTerrainChange（種子 item 於此 `useItem`）。四種 Surge 特性 onStart
  用 `setTerrain`；Drought/Drizzle/Sand Stream/Snow Warning 用
  `setWeather`（gen>5 同天氣直接 fail）。Snow Warning 的 field.weather
  id 是 `'snowscape'`（非 `'snow'`）。
- **道具消耗 `useItem` 順序**：UseItem 事件 → `boost(item.boosts, this,
  source, item)`（此時 item 仍在）→ singleEvent Use → `item=''` → 
  AfterUseItem（Unburden onAfterUseItem 加 volatile；statcalc 已在
  volatile+item==0 時 ×2）→ 四種場地種子：Grassy/Electric def+1、
  Psychic/Misty spd+1。`onUpdate`（Sitrus）在 `hitStepMoveHitLoop` 每擊
  Update 與 loop-end Update 皆可能觸發（hp <= maxhp/2 為 float 比較，
  等價 hp*2 <= maxhp；heal baseMaxhp/4 trunc）。
- **Life Orb**：`onAfterMoveSecondarySelf` 於 useMoveInner 成功（moveResult
  truthy = hitStep 後仍有目標；全 protect/immune/miss 為 false 不反傷）
  → damage(baseMaxhp/10, source, source, item)，走 Damage 事件
  （Magic Guard 擋非 Move 效果）；Sheer Force 的
  `suppressingSecondaries` 會跳過整個 AfterMoveSecondarySelf。
- **Focus Sash**：onDamagePriority -40，條件 hp===maxhp && damage>=hp &&
  effect.effectType==='Move' → useItem 成功回 hp-1；Endure（-10）優先於
  Sash，故 Endure 觸發時 Sash 不消耗。
- **Leftovers**：onResidualOrder 5 / onResidualSubOrder 4；heal
  baseMaxhp/16 trunc（d<=0 false）；grassy terrain heal order5/sub2。
- **Helping Hand**：優先度 +5、target adjacentAlly；`onTryHit(target)`：
  `!target.newlySwitched && !queue.willMove(target)` → fail（C 以
  active_turns==0 表 newlySwitched）；成功 addVolatile('helpinghand',
  source)：duration 1、onStart multiplier=1.5、onRestart *=1.5；
  onBasePowerPriority **10** chainModify(multiplier)；residual
  duration 1 清除（無 onResidualOrder → 排序最後）。
- **Aurora Veil**：`onTry` 需 field.isWeather(['hail','snowscape']) 否則
  fail（PP 已扣）；Light Clay 延長 reflect/lightscreen/auroraveil 至 8
  回合（tailwind/safeguard/mist 不受影響）。
- **M3e-fix（複驗員第一輪阻斷修復，2026-12-19）**：
  - **Helping Hand targetless（0xFF）**：Showdown `getRandomTarget('adjacentAlly')`
    取 `adjacentAllies()`（doubles=另一槽存活隊友）→ `sample` 即使 n=1
    也消耗 1 顆 `random(1)`；取得合法 targetLoc 後 `getActionSpeed → getTarget`
    不再擲骰。C turn_step 單獨處理 TARGET_ADJACENT_ALLY、API random_choice
    顯式填隊友目標；test_turn 以「advance 1 顆＋顯式目標」對照驗證全狀態相同。
  - **擊倒替補（requestState switch）**：`side.chooseSwitch` 產生
    `instaswitch` actions；`commitChoices` 依**舊** active `getActionSpeed`
    `queue.sort()`（同速 PRNG shuffle）→ 逐 `instaswitch`：`switchIn`
    將 `runSwitch` 經 insertChoice 窗口插入（新個體速度排序/同速 PRNG）→
    非最後一個 instaswitch 跳過 gen>=5 `eachEvent('Update')`（nextAction
    仍為 instaswitch）→ 最後一個跑 Update → `runSwitch` 批次
    `fieldEvent('SwitchIn')`（Intimidate/Drought/Surge/種子/White Herb 等）
    → Update → `endTurn`（turn++、activeTurns++）。C `battle_replace_commit`
    已按此序列執行（`battle_replace_apply` 以新個體 last_move_target 暫存
    舊 team idx 供 commit 排序後復原）。
  - **Intimidate TryBoost 補完**：擋降還含 Oblivious/Own Tempo/Scrappy
    （僅 Intimidate atk）、Hyper Cutter（任意負 atk）、Mist（allySide
    condition，source && target!==source）。TryBoost 排序 priority desc
    → holder speed desc（Mist side handler speed=0 vs 能力 pokemon.speed）
    → subOrder：非 TR 時 Mirror Armor 先於 Mist 反彈；TR（速度負）時
    Mist 先擋。White Herb **只有** `onAnySwitchInPriority -2`
    （getCallback：effect 已定義 onAnySwitchIn 時不 fallback onSwitchIn→
    onStart）：任一負向 boost → 全數歸零、useItem 消耗
    （AfterUseItem→Unburden）。
  - **Sturdy**：onDamagePriority -30（Endure -10 之後、Focus Sash -40
    之前），滿血受 Move 致命傷回 hp-1、不消耗道具。
  - **各類 eachEvent 排序**：除 runSwitch/fieldEvent SwitchIn 用
    getAllActive(true) 外，Update/WeatherChange/TerrainChange/BeforeTurn
    與 residual 之 eachEvent('Weather') 皆排除 fainted。
  - **eachEvent 排序**：`getAllActive()` 預設排除 `fainted`；只有
    `runSwitch`（speedSort/speedOrder/fieldEvent SwitchIn）用
    `getAllActive(true)`（含 fainted；handler 執行時才 skip）。C
    `collect_sort_actives(include_fainted)` 已分離。
  - **battle.heal 邊界**：`if (damage && damage <= 1) damage = 1` →
    Sitrus/Leftovers 在極小 max_hp 仍至少回 1 HP。
  - **rollout 指紋**：M3e 重釘 `0x719B49F0 → 0xE1830608`（rollout 中
    Gyarados 換入/擊倒替補 Intimidate 觸發＋替補事件流程修正）。

### §8b M3e batch 2（2026-12-19，32 案例／multiturn 75 案 17951 checks 校準）

- **樹果/道具時序**：
  - 抗性果 `onSourceModifyDamage` 於 `getDamage → modifyDamage → ModifyDamage`
    事件內 `target.eatItem()`（先於 spreadDamage HP 套用；即使此擊昏厥亦已
    消耗）；`hitSub = target.volatiles['substitute'] && !move.flags.bypasssub
    && !infiltrates` → 打替身不發動；Chilan 不要求 typeMod>0，其餘要求 >0。
  - 固定傷害/damageCallback 在 getDamage 早退（不跑 ModifyDamage → 不觸發
    抗性果）。
  - `eatItem` 設 ateBerry、消耗後跑 `AfterUseItem`（Unburden 進 volatile）；
    `useItem` 不設 ateBerry（Weakness Policy/Adrenaline Orb/Focus Sash 等）。
  - Lum Berry 有 `onAfterSetStatusPriority -1`（setStatus 結尾立即吃＋治癒
    status/confusion）與 `onUpdate`（confusion 或漏網 status）；Rest 等
    睡眠果（Chesto）只有 `onUpdate`。
  - Ripen：heal 走 `TryHeal` chainModify(2)（Sitrus 1/4→1/2、Oran 10→20）；
    Leppa 直接 +20；抗性果經 onEatItem 設 berryWeaken → priority -1
    onSourceModifyDamage 再 0.5x。
  - Weakness Policy：`onDamagingHit`（secondaries/forceSwitch 之後）；條件
    `!move.damage && !move.damageCallback && typeMod>0`；`useItem` 在 hp==0
    時回 false（昏厥不發動）；`boosts {atk:2,spa:2}` 插入序。
  - Adrenaline Orb：`onAfterBoost` 需 `effect.name==='Intimidate'`、spe!=6、
    `boost.atk !== 0`。實測 Showdown：Intimidate 被 Clear Body/Inner Focus/
    Guard Dog 阻擋（boost.atk 被 delete → undefined）時 **仍會觸發** Orb
    （undefined !== 0）；Rattled 的 `onAfterBoost` 只在 `boost.atk` truthy
    時 spe+1，且 ability subOrder 7 先於 item 8（先 Rattled 再 Orb；若
    Rattled 使 spe 到 6 則 Orb 不發動）。
  - Focus Band：`onDamagePriority -40`，`if (randomChance(1,10) && damage>=hp
    && effect.effectType==='Move')` → random(10) **先於**條件求值，故任何
    Damage 事件（含 Endure 已改寫 relayVar 後）都消耗骰；Magic Guard（prio 0）
    先短路才不消耗。不消耗道具。
  - King's Rock：`onModifyMovePriority -1` 對非 Status 且無 flinch secondary
    之招 push `{chance:10, volatileStatus:'flinch'}`（追加在原 secondaries
    之後 → 每目標原 secondary roll 後再 roll 一次 10%）；已在 secondaries
    含 flinch 的招不重複加。Sheer Force（onModifyMove 無 priority → 先刪
    secondaries 再被 KR 加回）之交互本批未建模，案例避開。
  - Air Balloon：onDamagingHit 直接清 item 並手動跑 `AfterUseItem`（可觸發
    Unburden）；替身受傷走 `AfterSubDamage` 亦破裂（下批）。
  - Eye/Lens：Wide Lens `[4505,4096]`、Bright Powder `[3686,4096]`、Zoom
    Lens `[4915,4096]`（條件 `!queue.willMove(target)`），priority -2；
    Compound Eyes `onSourceModifyAccuracyPriority -1` `[5325,4096]`；
    ModifyAccuracy 先於命中/閃避階級、皆 chainModify 最後一次 modify；
    No Guard 在 Accuracy 事件回 true（不消耗命中骰）。
  - 命中率 100 仍會擲 `randomChance(accuracy,100)`（random(100) 消耗）。
- **特性**：
  - 接觸事件：`runEvent('DamagingHit')` 係 `compareLeftToRightOrder`（order
    asc → priority → index；**非** speedSort）：order1 Rough Skin/Iron Barbs
    (1/8)、Aftermath（倒下且接觸 → 1/4）；order2 Rocky Helmet (1/6)；其餘
    （Stamina/Weak Armor/Justified/Water Compaction/Thermal Exchange/
    Rattled/Static/Flame Body/Poison Point/Effect Spore/Mummy/Wandering
    Spirit/Gooey/Toxic Debris/Seed Sower 等）預設 order 最後；同目標
    ability（collection 先於 item）→ item（Weakness Policy/Air Balloon）；
    最後 source 的 onSourceDamagingHit（Poison Touch，subOrder 6 但此事件
    不看 subOrder）。此事件在 secondaries/forceSwitch 之後才跑；替身命中
    不進 DamagingHit。
  - Punching Glove `onModifyMovePriority 1` 刪 punch 招的 contact flag；
    Protective Pads 在 checkMoveMakesContact 回 false。
  - Berserk（champions mod）：`onDamage` 以 `checkedBerserk = !(effectType
    ==='Move' && !effect.multihit)` 擋/放行治癒樹果 onTryEatItem；本批 C 只
    實作 onAfterMoveSecondary 的跨半血 spa+1（multihit 用 totalDamage，單
    擊用 lastAttackedBy.damage），Sitrus+berserk 縮時序待補。
  - Moxie：`AfterFaint` 於 resolveFaints 尾端（faintData=最後倒下者、
    length=本批倒下數）；effect=Move 才 boost({atk:length}, source)。
  - Regenerator/Natural Cure（champions 覆寫）於 SwitchOut 事件（runSwitch
    update 之後、clearVolatile 之前）：回 baseMaxhp/3 / clearStatus。
  - Trace：adjacentFoes 過濾 `!flags.notrace && ability!=='noability'`，
    `sample` 恆消耗 random(n)（即使 n=1），成功 calls setAbility（cantsuppress
    兩端檢查）→ 立即 singleEvent Start(新特性)（可連鎖 Intimidate 等）。
  - Download：foes()（活體）`getStat('def', false, true)`＋spd 總和；totaldef
    && def>=spd → spa+1，else if totalspd → atk+1。
  - Protosynthesis/Quark Drive：onSwitchInPriority -2 → onStart singleEvent
    WeatherChange/TerrainChange；晴天（WEATHER_SUNNY）/電氣場地 → addVolatile
    + bestStat（getBestStat(false,true)：atk→def→spa→spd→spe 嚴格大於）；
    Weather/TerrainChange 即時加減 volatile（非 Booster Energy 來源）。
    能力值 ×1.3（atk/spa prio5、def/spd prio6）、spe ×1.5。
  - Mold Breaker/Teravolt/Turboblaze：onModifyMove `move.ignoreAbility=true`；
    runEvent 對 holder 特性 `flags.breakable` 之 handler 一律跳過（含 onTryHit
    免疫/Levitate/Grounded/Sturdy/DamagingHit 特性/ModifiedDamage 等）。
  - 天氣速度：Chlorophyll(晴)/Swift Swim(雨)/Sand Rush(沙)/Slush Rush(雪)/
    Surge Surfer(電場) 皆 onModifySpe chainModify(2)；Sand Force 沙暴免疫。
  - Speed Boost onResidualOrder 28/subOrder 2（activeTurns!=0 → spe+1）。
- **其他**：Eviolite 用 Showdown `species.nfe`；C 以 `natDexTier_champions
  ∈ {LC,NFE}` 推導並寫入 `SpeciesEntry.species_flags` bit4（非 CAP 物種與
  `nfe` 完全等價，node 對照 0 差異）。顯示招式 critRatio 由
  ModifyCritRatio（Super Luck/Scope Lens/Leek/Focus Energy）先加再 clamp 4
  → `critMult=[0,24,8,2,1]`。Sheer Force：有 secondaries 且非
  hasSheerForceBoost → 刪 secondaries/self、標 hasSheerForce（base power
  ×1.3；suppressingSecondaries 跳過 afterMoveSecondaryEvent 與
  AfterMoveSecondarySelf 的 Life Orb 反傷）；無 secondary 招式不觸發。
  - **rollout 指紋**：M3e batch 2 重釘 `0xE1830608 → 0xF3774C52`（rollout
    隊伍 Garchomp 為 Rough Skin：接觸招反傷改變 HP/PRNG 流）。

### §8c batch 2 複驗修正（2026-12-19，84 案 19448 checks）

- **Booster Energy**（champions 為 Past 但 id 524 存在）：`onSwitchInPriority -2`
  （Item subOrder 8；同 -2 時 ability Proto/Quark 7 先跑）→ onStart sets
  started=true → onUpdate：`hasAbility('protosynthesis') && !isWeather('sunnyday')`
  或 `hasAbility('quarkdrive') && !isTerrain('electricterrain')` → `useItem()` +
  `addVolatile('protosynthesis'/'quarkdrive')`（effect=Booster Energy →
  condition fromBooster=true → 之後天氣/場地變化不 removeVolatile；C 以
  `boosted_stat_info` bit3 表 fromBooster）。晴天/電場中不消耗，待 Update 於
  天氣/場地消失後才消耗。`onTakeItem` 對 Paradox 物種（species_flags bit2）
  回 false（拍落/戲法不可移除；待拍落實作時接）。
- **DamagingHit array target 排序**：`findEventHandlers` 對 array 逐目標收集
  並把 source 的 `onSourceDamagingHit` 併入該目標 curHandlers（同 index），
  `runEvent` 以 compareLeftToRightOrder 排序 → **全體 order1**（Rough Skin/
  Iron Barbs/Aftermath，index asc）→ **全體 order2**（Rocky Helmet）→ 逐目標
  預設 order（ability→item→該目標之 source Poison Touch）。C 已改三段式。
- **Poison Touch**：`checkMoveMakesContact(move, target, source)` 的
  attacker 參數傳 defender → **目標**持 Protective Pads 才擋；攻擊者持 Pads
  不擋；Punching Glove/Long Reach 已由 move.flags.contact 移除模擬；handler
  不檢查 source.hp（攻擊者被反傷打死仍擲 random(10)，trySetStatus 對 hp0
  source? target=defender 可中毒）。
- **Effect Spore**：`source.runStatusImmunity('powder')` 含草系/Overcoat/
  **Safety Goggles** → 護目鏡攻擊者不擲 random(100) 且不中狀態。
- **`pokemon.faint()`**：只設 faintQueued；`fainted` 布林與 clearVolatile 要等
  `resolveFaints` → DamagingHit 反傷打倒攻擊者後，同擊後續 handler 與其後
  Update 排序仍包含該個體（C `mon_apply_damage_event` 不再即時 faint_mon）。
- **ModifyAccuracy 平手**：Wide Lens/Zoom Lens（source item）與 Bright Powder
  （target item）皆 priority -2 且等速時 speedSort 平手 PRNG Fischer-Yates
  消耗 randomFrom(0,2)（順序影響 chain 取整）；Hustle `onSourceModifyAccuracy
  Priority -1` 物理招 `[3277,4096]`。
- **ModifySecondaries**：Shield Dust（可破特性，Mold Breaker 可抑制）/Covert
  Cloak 濾除非 self secondary → 原 secondary 與 King's Rock 追加 flinch 皆不
  擲 random(100)。Inner Focus `onTryAddVolatile flinch` 擋 flinch；Steadfast 於
  flinch 導致 cant 的 onBeforeMove（runEvent Flinch）boost spe+1。
- **Adrenaline Orb at -6**：Intimidate 的 getCappedBoost 產生 `{atk:0}`，TryBoost
  各 handler 不刪 0 key，AfterBoost 見 boost.atk===0 → Orb 不發動（C eff==0
  分支改 key_present=1,val=0）。
- **狀態免疫**：Purifying Salt 全狀態；Water Veil/Thermal Exchange brn；
  Limber par；Immunity psn/tox；Insomnia/Vital Spirit slp；Magma Armor frz；
  Sweet Veil 同側（含自身）slp（onAllySetStatus）。onUpdate 對應治癒。
- **secondary.self（複驗 B5）**：ModifySecondaries（Covert Cloak/Shield Dust）
  只濾非 self secondary；self secondary（Flame Charge/Rapid Spin/Trailblaze/
  Torch Song/Ancient Power 等）保留 → 仍逐目標擲 random(100)，命中套用
  self boosts（moveHit(source, source, move, secondary.self, isSecondary=true,
  isSelf=true)；source=target self，Clear Amulet 豁免；Simple/Contrary 生效）。
  C 以 `MoveEntry.spare[0]` bit 0x08 = `MOVE_SPARE_SECONDARY_SELF` +
  `spare[1]` 編碼（0xFF = 五主能力全+1，其餘 boost_arg）。
  ModifyAccuracy 同速平手初始序為 [target Bright Powder, source Wide Lens]：
  shuffle nx==0 不交換（target 先）、nx==1 交換（source 先）。

## §6b Wide Guard／Quick Guard（M3g；2026-12-21 vendor 對照＋Node oracle）

- **基本**（`dist/data/moves.js` wideguard/quickguard）：priority **3**、
  target **allySide**、sideCondition duration **1**（回合末清除）、
  `onTry() { return !!this.queue.willAct(); }`（若為本回合最後一個 action
  → 失敗）、`onHitSide(source)` 無條件 `source.addVolatile('stall')`
  （counter=3；onRestart ×3；guard 本身不受 StallMove 機率檢定，連續使用
  仍成功；但會讓之後 Protect/guard 的 stall 計數增加）。
- **同側同回合兩隻都 Wide/Quick Guard（複驗 B1）**：`addSideCondition`
  對已存在且無 onSideRestart 的 condition 回 false，但 `onHitSide` 仍執行
  且 `addVolatile('stall')` 成功 → `combineResults(false, true)=true`：
  **不 `-fail`、兩隻使用者都得到 stall**；C 必須保留原 flag、不設
  eff_ok=0、且照樣更新 protect_streak。
- **Wide Guard 擋招**：只擋 `move.target === 'allAdjacent'` 或
  `'allAdjacentFoes'` 的招式；`checkMoveBypassesProtect(..., blockStatus=true)`
  需 `move.flags.protect`。己方 Wide Guard 也會擋己方散開招打自己人；guard
  檢查（onTryHitPriority 4）先於 Protect family（3），故不會觸發 Spiky
  Shield 等接觸反傷。
- **HitProtect bypass（M3g N2）**：Champions 的 **Unseen Fist(260)／
  Piercing Drill(311)** 都以 `onHitProtect` 實作：`move.flags.contact` 時
  回 false → `checkMoveBypassesProtect` 回 true，繞過所有 Protect 家族與
  Wide/Quick Guard；**不會移除保護 volatile／side condition 本身**。
  `target.getMoveHitData(move).bypassProtect` 被設為 ability effect →
  `getDamage` 在 ModifyDamage 後、保底 1/tr16 前把傷害 **×0.25**
  （`battle-actions.js:1565-1572`，per-target；被擋的 guard/protect 條件
  必須原本適用才設，不可對單體招打只有 Wide Guard 的側邊誤套）。
  `Punching Glove` 對 punch 招刪除 `move.flags.contact` → 不觸發 bypass
  （仍被 Protect 擋）。
- **breaksProtect 招式（M3g N2）**：Feint／Phantom Force／Shadow Force／
  Hyperspace Fury／Hyperspace Hole（vendor `move.breaksProtect`）通常在
  `hitStepAccuracy` 之後進 `hitStepBreakProtect`（battle-actions.js:703）：
  對存活目標移除 Protect 家族 volatile 與目標側 craftyshield/matblock/
  quickguard/wideguard side condition；有 break 時 gen>=6 **移除 target 的
  stall**（不是 attacker；C protect_streak=0）。C 在 staticdb
  `MoveEntry.spare[0]` bit 0x10 標記 `MOVE_SPARE_BREAKSPROTECT`，於 accuracy
  後執行、無 PRNG。Phantom Force/Shadow Force 的 charge/semi-invulnerable
  回合仍屬未建模的兩回合招路徑。
- **Quick Guard 擋招**：條件 `move.priority > 0.1`，使用 **effective
  priority**（含 Prankster/Gale Wings/Triage/Grassy Glide 在 Grassy Terrain
  的 onModifyPriority 加成；不含 Quick Claw/Custap 等 fractional priority）；
  不擋 priority 0 的單體招，也不擋 Prankster 的 allySide 招（無 protect flag）。
- **PRNG**：被 guard 擋下的目標在 `hitStepTryHitEvent` 就 filtered，後續
  accuracy/多擊骰不消耗；guard 成功或失敗本身亦不擲骰。C side_turn_flags
  由 `residual_step` 尾端清除。

## §6c 高頻 meta 機制補齊（M3g N2b；2026-12-21）

- **Liquid Voice（Primarina；99 meta 隊）**：`onModifyType` 將
  `move.flags.sound` 招式改為 Water（champions 無 dynamax；Gastro Acid 等
  令特性無效時不變）。C 在 `build_damage_input` 設 `type_override=WATER`
  （涵蓋傷害、preview、move_damage_features）；STAB/type chart 以 override
  後屬性計算，免疫檢查亦然。
- **Last Respects（Basculegion；107 meta 隊）**：
  `basePowerCallback = 50 + 50 * side.totalFainted`；C 於
  `build_damage_input` 設 base_power_override，數 attacker side 的
  `species_id != 0` 且（hp==0 或 PERM_FAINTED）的槽（空槽不計）。
- **Armor Tail／Queenly Majesty／Dazzling（Farigiraf 71 隊）**：
  `onFoeTryMove` 在 TryMove（DeductPP/Pressure 後、move Try/PrepareHit
  前）：若對手 active 有有效特性、`move.priority > 0.1`（effective
  priority，含 Prankster/Gale Wings/Triage/Grassy Glide）、招式目標在
  特性持有者側（holder 或其隊友；perishsong/flowershield/rototiller 與
  foeSide/all 例外）→ `cant`、整招取消（無 hitStep/骰）；特性
  `flags.breakable` → Mold Breaker 系可無視。C 目前實作 Armor Tail
  （其他兩特性同邏輯未另列）。
- 尚未建模（todo，依 usage 排序）：Commander（Dondozo/Tatsugiri）、
  Cursed Body、Flower Veil、Hospitality、Emergency Exit、Snow Cloak、
  Electro Shot/Phantom Force/Shadow Force 的 charge 兩回合、
  Population Bomb 多重命中、Rage Fist 動態威力、Neutralizing Gas。

## §7 工具陷阱（Windows）

- PowerShell 管道讀中文檔 → 亂碼，**不可**據此判斷檔案損毀
  （lessons-process §1）。
- `node -e` 查 dex：`Dex.mod('gen9champions...')` mod 名不對會炸——
  直接 `require('.../dist/sim/index.js').Dex`（base）或讀
  `dist/data/mods/champions/*.js` 原文（getter 物件，用 fs 讀字串比 node require 安全）。


## §6d Showdown 實戰協定／規則注意（2026-12-21）

- **每場只能 Mega 一次**：request 的 active 兩槽可能同時有 `canMegaEvo` /
  `canMegaEvoY`，但 choice 同時兩個 mega 會被 Showdown 判
  `[Invalid choice] Can't move: You can only mega-evolve once per battle`；
  client 必須自行選單一槽（selector 見 `policy.select_mega_slots`）。
- **OTS Showteam 不公開 Stat Points**：`|showteam|` 的 EV/IV 欄位為空；
  自方 packed team 必須自帶合法配點（每項 ≤32、總 66）。配點攻擊項要看
  實際招式物理/特殊（Timid 特攻 Mega Salamence 曾把 32 點配到 Atk）。
- **Grassy Surge + Grassy Seed + Unburden**：開場 Grassy Terrain 立即觸發
  Grassy Seed（Def+1、消耗道具）並啟動 Unburden（速度 ×2）；C 引擎已正確
  模擬（test probe：Sneasler item 0、Def+1、VOL_UNBURDEN）。
- **Fake Out 目標價值**：Fake Out 的價值主要是阻止目標行動，不是 40 BP
  傷害；目標評分應以「目標對我方 active 的最大威脅傷害」為主（外加
  Ghost 免疫、Inner Focus/Covert Cloak 不 flinch），不是只看 Fake Out
  自身傷害分數（否則會打在無威脅的 Incineroar 上）。
- **`|error|An opponent has already rejected open team sheets.`** 不是
  choice 錯誤，不可送 `default`；`too late to make a different move` 也不可
  再重送。


## §6e 使用回饋：Live 推論修正（2026-12-22）

- **連續 Protect**：Showdown 連續保護成功率為前一次 1/3；1/3 若仍是最高
  期望值可以選，不可寫死過濾 protect_streak>0（模型已有 streak 特徵）。
- **雙 Mega 手**：隊伍可帶兩隻 Mega 石持有者，只是一場只能 Mega 一次；
  client 以 |-mega| 記錄 mega_used 與已 Mega species，之後即使 request
  仍廣告 canMegaEvo 也不得再輸出 mega。
- **對手 Mega 特性**：OTS showteam 只列基礎特性；Salamence-Mega 的 Aerilate
  會把 Hyper Voice (Normal 90) 轉 Flying 1.2x，對 Sneasler/Rillaboom 都是
  2x 強力 spread；team preview 必須用 mega stone→mega form ability 換算。
- **換人預測**：不可只以 worst-case 4x 弱點排除換入；應看對手對我方能站場
  active 的 likely move（若被後備抵抗）＋換入後速度差與攻防，混合少量
  worst-case。forceSwitch 用 encoded obs（OTS/CTS 安全）估這三項。
