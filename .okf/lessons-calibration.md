# lessons-calibration — 校準與案例產生知識

> 對象：寫 `sim/tests/cases/*.txt` 案例、動 `data/scripts/gen_*.mjs` 產生器之前。
> 鐵則 #5：與 Showdown 行為整數完全一致，誤差容忍 = 0。

## §1 空測案例（最痛的教訓）

**發生過**：
- B10（19e2243 修復）：M3c-3 的 9/10 個 abs_* 案例忘了指定 `ability`——
  `mon()` helper 預設 `pressure`，特性**從未觸發**，案例全綠但測的是空氣。
- M3c-2 N1：重導向案例的攻擊目標指向重導向者本人——永遠被自己攔截，
  實際路徑（onAnyRedirectTarget）沒跑到。
- M3c-5 複驗 B10 附註：wg_status_pass 的 HP 76 vs 1 差異證明「首測全綠」
  的描述本身源於空測。
- **M3c 全量複驗 B3（2026-12-18）**：b3_terrain_levitate_atk/def 案例
  **斷言了「場地 × Levitate」卻全隊選 slot 0（場地招）**：Thunderbolt/
  Dragon Claw 排在 slot 2 從未被選——突變 mon_is_grounded 恆 1 後 135 案例
  仍全綠（零回歸覆蓋）。根因：**修復者寫了「劇情」忘記寫「choices 到位」**
  ——案例 spec 的 moves 表與 choices 是兩回事，斷言力由 choices 決定。
  修復：重寫為「較快個體先放場地 → 同回合 Levitate 個體出招/受擊」，
  並以**突變自查**（mon_is_grounded 恆 1 → 兩案例 FAIL：atk +1.3x 加成
  11 點 / def 減半）證明非空測。
- **M4-a 複驗 B2/B3（2026-12-18）**：未知 species 測試跑在 mask on 下
  ——ruleset 層之 species>=SPECIES_MAX 先攔，staticdb 存在性守衛從未被
  隔離（突變 b 存活）；gen5 種子「展開」斷言兩側同用 sim_seed_words
  ——套套邏輯恆真（突變 c 存活）。
  **規則**：(1) 守衛類測試必須**隔離到只剩該守衛**把關的組態
  （如 mask off 重 init），否則測到的是上游兜底；(2) 禁止「被測函數
  餵自己」的回環斷言——純函數輸出以**硬編碼向量**釘死
  （sim_seed_words(0x1234)=3888 d5e2 2f87 5f64；向量以參考實現
  獨立複算核實後再釘）。
- **M4-b 複驗 B1（2026-12-18）**：mega 守衛為**多柵串接**
  （item!=0 → mega_species==cfg.species → PERM/side 旗標）——測試
  只在 slot0 放匹配石、slot1 無道具：移除 species 對應柵後 slot1
  仍被外柵（item==0）擋住 → 突變存活、76/76 假綠。
  **規則**：多柵守衛之隔離測試須讓**目標柵以外的所有外柵全通**
  （本例：slot1 帶同石→外柵通、唯 species 對應柵把關→突變即爆
  0x01→0x03）。寫守衛測試時逐柵自問：「這一柵單獨壞掉，案例
  還綠嗎？」綠＝沒測到。
- **M4-c 複驗 B2（2026-12-18，M4-b B1 同型）**：CTS item 閘控
  （bit4）突變存活——手術態 foe lead 之 item 為 0，「未揭露=0」與
  「真值 0」不可判別 → 閘控斷言恆真。**規則**：遮蔽/閘控類斷言必須
  有**非零正例**（被遮蔽之真值 ≠ 遮蔽哨兵 0），且逐位元獨立正例
  （本例 128 mask 窮舉）。「0 vs 0」的遮蔽測試＝空測。

**新規則（升級 §6 案例 checklist）**：**任何新案例在交付前必須跑突變
自查**——把案例聲稱依賴的 C 判定暫時破壞（恆真/恆假），對應案例必須
FAIL；還原後全套回綠。這是「案例非空測」的唯一機械證明，複驗員的
標準動作，自己先做掉。

**防呆（寫每個案例時逐條勾）**：
1. 特性案例 → M 行 ability 必須**顯式**指定正確特性（禁用 helper 預設值）。
2. 重導向/攔截案例 → 攻擊目標指向**另一個**槽位，不是攔截者本身。
3. 產生器端自檢 `assert`：跑完 Oracle 對局後，用 Showdown 側狀態斷言
   「該發生的事真的發生了」（volatile 存在、log 關鍵字、status 改變）。
   `scanSeed` 的述詞本身就是一層自檢。
4. 案例數倒退防呆：案例只增不減（WORKLOG 記錄基準數；
   123→135 各次交付都有明確 +N 清單）。

## §2 種子掃描（分歧路徑釘選）

**模式**（gen_turn_cases.mjs PAR_TIES 先例）：機率性分歧（par 1/8、
守住 1/3、解凍 1/4、混亂 33%）要 pre-pass 掃 seed（k=1..512/2048），
**成功與失敗兩分支各出案例**——只測一邊等於沒測骰序。

**已驗證的掃描寫法**：
```js
const seed = scanSeed(spec, (battle) => 分歧述詞, maxK);
```
述詞必須檢查 **Showdown 側最終狀態/log**（如 `g.volatiles.stall.counter === 9`、
`b.log.some(l => l.includes('flinch'))`），不得只看「沒拋錯」。

**multiturn 掃描六大鐵則（M3d-1 實錄，2026-12-18）**：
1. **述詞必須 round-aware**：volatile 有生命週期——protect volatile
   回合末必清、stall 失敗即刪、flinch 不外溢。在「全部回合跑完後」
   檢查回合中段性質 = 述詞永假 = 掃描 2048 全空。每回合跑完當下檢查
   （`predicate(battle, r)`）。
2. **掃描必須與正式執行同注入**（applyInject 共用）——依賴注入的
   述詞（frz/tox/hp）在無注入的掃描 battle 上恆 false。
3. **frz 的 U 行 dump 引擎實際 time**（setStatus 自設 3）；spec 寫死
   `128+n` 與引擎分歧必爆。
4. **注入 spec 一律字串狀態名**（'tox'）——數字（64）直接把 vendor
   status 設成 number，getByID(...).startsWith 炸 vendor。
5. **100% 命中招仍擲骰**（84% 帶）——Fake Out 這種「以為必中」的
   招式在固定 seed 下會 miss，掃種子釘命中。
6. **屬性免疫先查**：Confuse Ray（Ghost）對 Hydreigon（Dark）免疫，
   混亂永不成立——目標選 Ferrothorn；寫案例前過一遍攻守屬性表。

## §3 場景注入 ≠ 真實路徑

- **slp 不支援注入**（U 行）：setStatus 內部有計數骰，注入會擾動 PRNG 對齊
  → 只能靠**實際招式施放**（Sleep Powder/Hypnosis，命中骰+計數骰都在串流內）。
- **frz 可注入**（128+time，time 無骰）；tox 注入帶 stage 0 起。
- 注入 setStatus 有免疫失敗風險 → 產生器 `throw`（injectState 已內建）。
- **U 行 dump 的時序陷阱（M3d-1 實錄）**：dump 行組於**全部回合跑完後**
  ——frz 案例 R3 已痊癒 → `statusState.time` undefined → dump 128 ≠
  注入態。**注入當下必須快取**（applyInject 記 frzTime，U 行用快取值）。
  任何「快照某時刻狀態」的 dump 都要問：**dump 執行時該狀態還活著嗎？**
- Flash Fire / Quark 等需要 volatile 帶 effectState 的，用 `addVolatile`
  後**手動補 effectState**（gen_turn_cases.mjs quark 先例）。
- 注入只作用於第 1 回合前；多回合案例 R2 起的狀態必須由引擎自推進
  ——這正是多回合校準的價值（gen_multiturn_cases.mjs 設計）。

## §4 產生器確定性

- 案例檔是**生成物**：重跑產生器必須逐位元相同（`--check` 模式 /
  `git diff`）。案例檔**禁止手改**——手改會被下次生成覆蓋，且污染 sha 基準。
- WORKLOG 記錄每次交付的輸出 sha 開頭（如 `3BA110A4…`），複驗重跑比對。
- 產生器重構 = 輸出必須完全不變；若故意變更格式，需同步 C 解析器並在
  WORKLOG 記錄新基準。

## §5 「全綠」的盲區——比對欄位覆蓋率

**發生過**：135 個單回合案例全綠，但 `active_turns`、`pp[]`、`last_move_id`
**一次都沒比對過**（Stt 格式沒這些欄位）。C 端這些欄位有 bug 也全綠。

**規則**：新增機制時，先問「這個狀態欄位有沒有被任何案例比對過？」
沒有 → 新格式欄位（多回合 Stx 就是為此誕生：+active_turns/last_move/
maxpp/pp×4）。比對欄位清單見 test_turn.c 解析器與各格式頭註解。

## §6 案例設計清單（每個新案例過一遍）

- [ ] 斷言非平凡（目標狀態真的會改變）
- [ ] 特性/道具顯式指定，不吃 helper 預設
- [ ] 分歧路徑掃 seed，兩分支都覆蓋
- [ ] 不會擊倒（除非該案例就在測擊倒——強制換人屬 M3d-2）
- [ ] volatile/狀態的**跨回合**生命週期（duration 1 的東西 residual 要清）
- [ ] 產生器 assert 防空測

## §7 產生器 choice 解析陷阱（M3d-2 批六二實錄，2026-12-18）

**發生過**：mt_instruct_repeat 首版全爆——症狀為「快照 0 PRNG 即分歧
＋instruct 無插入」。根因：`choiceLines` 之目標 regex `/^[0-9]+$/`
**不吃負號**——`'move 1 -1'`（指向隊友）被靜默丟成 255/255：
- Oracle 端正常（Showdown choice 字串自己解析 -1）→ 黃金內容正確；
- C 端 A 行失目標 → 建構期多擲 targetless 骰（PRNG 整體位移）＋
  instruct 自瞄（lastMove=0 → fail）。
案例「看起來對」（Oracle assert 全過）但 C 永遠不可能對——**兩側
解析器不對稱**的契約破口。

**規則**：
1. A 行是新欄位值域時，先 grep 產生器 choiceLines 是否解析得出該值域
   （負 loc、mega/tera 旗標等），再寫案例。
2. 「快照 0 PRNG 分歧」＝建構期消耗不對稱的指紋——先查 choice 解析，
   再查引擎。
3. 單回合產生器（gen_turn_cases.mjs:1366）同病已修（regex 加 `-?`），
   其案集無負 loc、輸出逐位元不變（--check 驗證）。

**批六三補充（2026-12-18）：突變先驗「案例行經該路徑」**
- 首版突變 c（拆 stage 護欄）後 mt_spikes_pressure 仍全綠——以為案例
  錨到「守住不攔 hazard」，實際 Spikes **無 protect flag**，本來就不被
  守住攔截：案例行經的是 flag 語意、非護欄。護欄的判別案例是
  **Good As Gold**（onTryHit 層——foeSide 路徑跳過之處）。
- 規則：突變自查前先問「案例的 Oracle 事實依賴哪一層？」——寫案例
  時同步記下其**判別機制**（哪個 C 判定壞掉會爆），突變對準該層。
- 旁證法：PRNG 猴補丁（patch prng.random 印堆疊）是釘「骰位」的最快
  手段——foeSide 三骰位（build×2/resort/執行）全靠它，勿靠心算。
