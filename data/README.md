# data/ — 資料管線

```
static/      自動產生的靜態表：全圖鑑 ID 映射、種族值、招式、特性、道具（CSV/JSON）
raw/         爬取的原始 Replay（Showdown）與 OTS 公開配置表
processed/   轉換後的 Entity-Transformer 訓練集
scripts/     爬蟲與轉換腳本
```

鐵則：
- 靜態表由腳本自動產生，不准手刻
- ID 映射涵蓋完整官方資料庫（全圖鑑預留制），未開放項目以 Mask 欄位標記
- 資料來源建議：Showdown 官方 GitHub（smogon/pokemon-showdown）的 `data/` 目錄
  （pokedex.ts、moves.ts、abilities.ts、items.ts、formats-data.ts）

## Replay 爬蟲（Phase 2 前置，`scripts/crawl_replays.py`）

規格 = `.opencode/plans/001-c-sim-architecture.md` §6.1 軌道 B。單執行緒
禮貌限流（每請求 1.0–1.4s）、SQLite 去重索引與續抓游標、429/5xx 退避
（Retry-After 優先，否則 5/15/45/120s，最多 5 次；連續 429 安全退出
exit 2）、gzip JSONL 分塊（預設 500 筆/塊）。

```
python data/scripts/crawl_replays.py --format gen9championsvgc2026regmdbo3 \
    --max-users 50 --max-replays-per-user 20 --max-replays 200
python data/scripts/crawl_replays.py --format gen9championsvgc2026regmd \
    --users alice,bob --max-replays-per-user 5
python data/scripts/test_crawl_replays.py     # 離線單元測試（無網路）
```

## Replay 解析器（`scripts/parse_replay.py`）

把原始 replay record 轉為結構化遊戲紀錄（dict/JSON）：players、poke、
showteam（OTS packed team 解包）、leads、每回合 actions
（move/switch/mega/tera/cant）＋原始 events、replacements、winner、
reveal_events（CTS 揭露：招式/道具/特性/太晶，附當下 active 物種與
回合；見下）。
判定：回合內 upkeep 前且尚無 move 之 switch = 主動換人；upkeep 後或
move 後之 switch = 擊倒替換；`|turn|1` 前之 switch = leads；`|drag|`
（Dragon Tail/Roar 等強制換人）歸 pivot 替換。
bo1 Reg M-D 為 CTS（多數無 showteam）、bo3 為 OTS。

CTS reveal 收集語意（`reveal_events`，BC 管線用）：
- 招式：只從 `|move|`、`|-prepare|`（蓄力）收集。`-activate`／`-start`／
  `-singleturn` 的 `move: X` 是 volatile／場地／效果名（Magma Storm 陷阱、
  Psychic Terrain 免疫、通用的 Protect、Psychic Noise 的 Heal Block），
  常不屬於 args[0] 也不一定是招式，一律不當招式揭露。
- 特性：`|-ability|IDENT|X`（Trace 取 `[from] ability: Trace`；Worry Seed
  型 `[from] move:` 取 args[2] 原特性）、`|-activate|...|ability: X`、
  `|-start|...|ability: X`、`cant`/`-block`、通用 `[from] ability: X`
  （owner = `[of]` IDENT，無 `[of]` 則事件目標；`-start`/`cant`/`-block`
  /`-item` 等分支處理專屬欄位後仍會 fallthrough 掃 `[from]`）。Mega 形態
  特性（dex `isMega`）不可當基礎特性（模擬器 exec_mega 自靜態表切換）；
  Trace 複製到的特性（後續場地/事件再以 `[from] ability:` 出現）不覆寫
  Trace 也不記 conflict。
- 道具：`[from] item: X`（owner `[of]`／事件目標）、`|-enditem|`、
  `|-item|`、`|-mega|IDENT|Species|Item`（石頭）、
  `|-activate|...|item: X`。
- 太晶：`|-terastallize|IDENT|Type`。
- active slot 物種由 `switch`/`drag`/`replace`/`detailschange` 維護；
  Mega 形態以 species_id 回查基礎形態。Illusion（Zoroark）破功的
  `|replace|IDENT|真物種` 會把該槽來源（lead/switch/replacement）species
  改寫為真物種，並把進場以來歸戶到假冒者的 reveal 全部改歸戶真物種。

```
python data/scripts/test_parse_replay.py      # 離線單元測試
python data/scripts/parse_replay.py data/raw/replays/*.gz   # 統計
python data/scripts/parse_replay.py data/raw/replays/*.gz --dump-id <id>
```

產出：`raw/replay_index.sqlite`（replays/cursors/chunks 表）＋
`raw/replays/replays-{format}-{seq}.jsonl.gz`（每行一筆原始 replay JSON，
含 id/format/players/rating/log/seed_userid）。已入索引之 replay_id
絕不重複請求；中斷重跑無縫續抓。

已知資料限制（供後續 parser/dataset 設計）：OTS `|showteam|` 由
Showdown battle.ts 刻意把 evs/ivs 設為 null（見 .okf/oracle-notes），
replay 不含 Champions 能力點數分配與精確能力值——replay→C 模擬狀態
重建需處理此不確定性。

## Replay → C 模擬器重播（`scripts/replay_to_sim.py`）

把 parser 產出的結構化紀錄餵入 C 模擬器（`bindings.Sim`）逐回合重播：
showteam → `MonConfig`（OTS 能力點數 null 時用 `assume_evs` 全 0，
可調）、leads → `sim.reset(..., seed=crc32(replay_id))`、每回合 actions
→ `JointChoice`（move/switch/mega/tera；招式目標依 `data/static/moves.csv`
的 target 類別顯式填 target_side/slot，其餘由 C 引擎自解）、擊倒替換 →
`replace_apply` + `replace_commit`。每回合後以 replay log 的 HP 百分比
（Champions floor 語意）交叉驗證模擬 active HP，不一致即停止該場並記
reason（避免 EV 未知或引擎機制缺口污染後續狀態）。

**CTS 隊伍重建（2026-12-21）**：無 showteam 時以 `|poke|` 建 6 隻
`MonConfig`（`build_cts_sets`），招式/道具/特性/太晶由 `reveal_events`
全場重建：招式槽序與 OTS 統一按 `move_id` 升冪 canonical 排序（最多 4；
避免過去 CTS 首次使用順序造成 slot0 標籤偏誤、OTS 驗證崩潰）、未知性格＝中性 Serious、
EV 用 `assume_evs`、IV 31、未知欄位維持 0。`RevealTracker` 在每回合
決策前依 `turn < t` 的 reveal 位元寫入 `state_before.revealed_moves`
（bits0..3 招式、bit4 道具、bit5 特性、bit6 太晶；C 引擎尚未事件驅動
寫入），供 `sim.encode(..., is_ots=False)` 遮蔽對手。無 poke/showteam
回 `status="no_team"`。

已知近似：能力點數全 0、CTS 性格中性、CTS 未揭示欄位為 0、CTS 己方
視角以全場 reveal 近似（log 未必揭露玩家全部配置）、PRNG seed 由
replay_id 衍生、模擬器尚未完整建模的邊緣機制（Gravity/Smack Down 的
semi-invulnerable 取消與部分 weather residual per-mon handlers（Rain
Dish/Ice Body/Solar Power）等）→ 嚴格 `--hp-tolerance 0`
下 OTS 早期 hp mismatch 主要由 EV 全 0 近似主導。
C1–C5 已補齊：Weather Ball/Terrain Pulse/Steam Engine、grounded/weather、
Encore/Disable/Taunt、Illusion、Commander、Neutralizing Gas 不再列為
模擬器未支援近似；歷史統計條目保留原樣，未自動重建資料或重訓。

**BC 資料集重建模式（`--resync` + `on_turn`，2026-12-20）**：
- `resync=True` 以 replay log 的 HP 百分比逐回合對齊模擬 active hp，並依
  log 驅動擊倒/替換：log 0% 而模擬活 → 強制擊倒後 `replace_apply/commit`；
  log >0% 而模擬已擊倒 → 還原 hp、清 `MON_PERM_FAINTED`、補跑被跳過的
  endTurn；無 log 替換的擊倒槽若該側已無板凳（以 brought/log_fainted
  追蹤，VGC 只帶 4 隻）→ active slot 設 -1（Showdown 單隻在場留空）；
  重播最後一回合擊倒不換人屬正常終局。
- 樞紐換人（Flip Turn/U-turn/Parting Shot 等）：`parse_replay` 對本回合
  已有 move 後且未 upkeep 的 switch 標記 `pivot=True`（及 `from` 原始
  欄），`replay_to_sim` 近似直接換 active（不經引擎 switchIn、原 active
  不擊倒；換下清 volatile/boosts、hp 由 log 對齊）。
- `on_turn(rec)` 每回合 step 前快照 `state_before`/`choice`，step 後回呼
  （turn、state_before 副本、choice 副本、actions 純量、rc），供 BC
  builder 逐回合 `sim.encode` 取觀測＋動作標籤。
- 實測 102 場（7 OTS）：`--hp-tolerance 100 --resync` → **ok=7/7、
  turns_simulated=49/49**（空槽警告與 pivot/revive 警告記於 report
  warnings；winner_sim 近似不可靠，訓練標籤以 log winner 為準）。
- 實測 95 場 CTS（2026-12-21）：`--hp-tolerance 100 --resync` →
  **ok=92/95、turns_simulated=672/683（98.4%）**、reveal
  unknown/overflow/conflict 全 0。3 場停損：1 場開局前棄權（0 回合）、
  1 場 Illusion/Zoroark（模擬器不支援，turn 1 停）、1 場 Encore 強制
  Fake Out 第二回合（舊版因目標缺失回 rc=-3 停損；2026-12-21 已改為
  `JOINT_NONE` pass 近似並加 regression test，不再中止重建）。
- 第二批 crawl 後（2026-12-21，共 352 場可解析＝332 CTS + 20 OTS）：
  修正 Illusion `|replace|` 回溯歸戶、招式只收 `|move|`/`|-prepare|`、
  Trace 複製特性不覆寫後，reveal unknown/overflow/conflict 全 0；
  `--resync` 全量 **ok=346/352、turns_simulated=2324/2354（98.7%）**，
  5 場 stopped（各保留部分回合）＋1 場開局前棄權（0 回合）。
- Ditto／Transform／Imposter（M3f，2026-12-21）：C 模擬器已實作
  Transform／Imposter（見 `sim/` 與 `map-sim-engine.md` §4），資料管線
  移除 unsupported 防呆；`parse_replay` 對 `|-transform|` 把變身後招式/
  特性揭露歸戶目標物種（`[from] ability: Imposter` 保留為 Ditto 基礎
  特性），`RevealTracker` 變身中招式位元保守清 0，pivot 換人近似會
  還原變身狀態。
- 第三批 crawl 後（2026-12-21，共 902 場可解析＝711 CTS + 191 OTS、
  6182 回合）：`--include-partial` → `samples=12176`（OTS 2562 + CTS
  9614）、`accepted_replays=895`、`turns_simulated=6088/6182（98.5%）`、
  `reveal` unknown/conflict 0、move_overflow 4（2 場，屬近似揭露邊界）。
- 第四批 crawl 後（2026-12-21，共 **1,600 場可解析＝1,197 CTS + 403 OTS、
  10,941 回合**）：`--include-partial` → `samples=21404`（OTS 5484 + CTS
  15920）、`accepted_replays=1588`、`turns_simulated=10702/10941（97.8%）`、
  reveal unknown 0／conflicts 2／move_overflow 4；合法動作 34337/34341。
  招式槽已改 OTS/CTS 共用 `move_id` canonical 排序。

## BC 資料集（`scripts/build_bc_dataset.py`，Phase 2）

把 OTS/CTS replay 經 `parse_replay` → `replay_to_sim.simulate_replay(..., resync=True,
on_turn=...)` 重建為訓練集 `bc_npz_v1`：每回合每視角一列，觀測 = C 層
`sim.encode`（`ids` int32[234] / `floats` float32[336]，schema 1），
標籤 = log 實際動作（雙槽 kind/move_slot/switch_idx/視角相對
target/mega/tera）＋ `sim.legal_actions` 合法遮罩＋log winner（視角相對
win）＋ `is_ots`（1=OTS 0=CTS，僅後設供分模式指標，不輸入網路）。
`--obs-mode auto|ots|cts|both`：auto 依 replay 有無 showteam 判模式；
`both` 每決策點同時產出 OTS 與 CTS 遮罩視角（對 OTS 場次為增廣，預設
關閉）。欄位契約與訓練端見 `training/bc/README.md`。

近似軌跡（`meta_json.approximations` 必註明）：OTS EV 全 0、CTS 性格
中性/未揭示欄位 0/己方全場 reveal 近似、PRNG seed = crc32(replay_id)、
resync 以 log HP% 對齊 active、pivot 換人近似、模擬器未支援機制。預設
只收 `status=="ok"` 的完整重播；`--include-partial` 容許 stopped 場次
已成功 step 的回合。`--val-frac` 切分在訓練端以 replay 為單位。

```
python data/scripts/build_bc_dataset.py data/raw/replays/*.gz \
    --out data/datasets/bc_v1.npz --hp-tolerance 100
python data/scripts/build_bc_dataset.py data/raw/replays/*.gz \
    --out data/datasets/bc_v1_mixed.npz --include-partial
python data/scripts/test_build_bc_dataset.py     # 5 tests 離線單元測試
```

實測 102 場（7 OTS + 95 CTS，2026-12-21）：`--include-partial` →
`samples=1442`（OTS 98 + CTS 1344）、`accepted_replays=100`、`turns_simulated=721/732`
（OTS 49/49、CTS 672/683）、`skipped=2`（棄權 0 回合、Illusion turn 1 停）、
reveal unknown/overflow/conflict 全 0；玩家動作 2345/2345 落於合法遮罩。

實測 352 場（20 OTS + 332 CTS，2026-12-21 第二批 crawl）：`--include-partial` →
`samples=4648`（OTS 252 + CTS 4396）、`accepted_replays=351`、
`turns_simulated=2324/2354`（98.7%）、`skipped=1`（開局前棄權）；嚴格完整
（不含 partial）accepted=346。reveal unknown/overflow/conflict 全 0；玩家動作
7405/7406 落於合法遮罩（1 筆為 resync pivot/板凳 HP 邊界，訓練端 `in_legal`
自動排除該槽損失）。

## 效果層校準案例（`scripts/gen_multiturn_cases.mjs`，M3e）

M3d 多回合產生器現同時覆蓋效果層觸發（案例 25–43）：新增 `S0` 行
（lead 事件前種子）與 `Itm` 行（每回合場上道具 ID）——含 `S0` 的案例
由 C `battle_start` 以 S0 執行開局入場事件後，必須回到 `S`（Showdown
ctor 後種子）並符合全部 W/HPe/Stx/Itm/Fld 比對。主動換人回合後
generator 會重建 team remap（Showdown `switchIn` 會 swap
`side.pokemon` 位置），Mega 形態以 `baseSpecies` 回查原 team 編號。
校準範圍：lead/換入 Intimidate（TryBoost：Clear Body/Guard Dog/Clear
Amulet/Defiant/Oblivious/Own Tempo/Scrappy/Hyper Cutter/Mist/White
Herb）、Drought/Drizzle/Sand Stream/Snow Warning、四種 Surge 場地、
Mega Drought、Grassy Seed+Unburden、Life Orb 反傷/Magic Guard、Focus
Sash、Sitrus Berry、Leftovers、Aurora Veil（雪天+Light Clay/無雪
失敗）、Helping Hand（含 targetless 單元測試）、擊倒替補
Intimidate/Surge+Seed/Drought（instaswitch→runSwitch 事件流程）、
lead 同批雙 Intimidate＋White Herb 持有者自身換入（onAnySwitchIn 單一
handler 驗證）。

M3e batch 2 追加 42 案（`mt_b2_*`，共 85 案 / 19678 checks）覆蓋：Ripen
Sitrus/Oran、Lum（AfterSetStatus/Update）、Rawst/Pecha/Persim/Aspear/Leppa、
Occa 抗性果消耗+Unburden、Weakness Policy、Rough Skin+Rocky Helmet/Iron
Barbs、Protective Pads/Punching Glove、Static/Poison Touch（Pads/fainted
source）、Effect Spore+Safety Goggles、Stamina/Weak Armor、Berserk、Moxie、
Mold Breaker（Levitate）、Sheer Force+Life Orb、Wide Lens/Bright Powder/
Zoom Lens/Compound Eyes/Hustle/No Guard、Scope Lens、Focus Band、King's
Rock、Shield Dust/Covert Cloak、Inner Focus/Steadfast、Regenerator/Natural
Cure、Trace/Download、Protosynthesis/Quark Drive 天氣場地加減、Booster
Energy（無天氣 lead／晴天延遲消耗+fromBooster 保留）、Swift Swim、Eviolite、
Air Balloon、Intimidate→Adrenaline Orb+Rattled、多目標 DamagingHit order、
secondary.self（Trailblaze/Flame Charge）對 Covert Cloak/Shield Dust 仍升速。產生器：
- `choiceLines` 之 switch 選擇以該回合開始時 remap 轉回 M 行原始 team 編號
  （多回合雙換人來回必需；C team_idx 固定原始編號）。
- 新增 `scanSeedPair`：同 seed 跑受測/對照兩份規格，證明命中率修正確實改變
  命中結果（Wide Lens/Bright Powder/Zoom Lens/Compound Eyes）。
- staticdb 欄位語意擴充（schema 仍 2）：`SpeciesEntry.species_flags` bit4 =
  NFE（champions natDexTier LC/NFE 推導，Eviolite 條件）；`AbilityEntry.
  effect_flags` bit3/4 = notrace/failskillswap；`MoveEntry.spare[0]` =
  `MOVE_SPARE_HAS_SECONDARY / HAS_FLINCH / SHEER_FORCE_BOOST`（`MOVE_FMT`
  改 `<HHHBBBBbBBBBBIIBBBB`，spare 明確寫入）；`spare[0]` bit 0x08 =
  `MOVE_SPARE_SECONDARY_SELF`、`spare[1]` = secondary.self boosts 編碼
  （0xFF=五主能力全+1，其餘 boost_arg）。

```
node data/scripts/gen_multiturn_cases.mjs          # 覆寫 multiturn_cases.txt
node data/scripts/gen_multiturn_cases.mjs --check  # 確定性比對
```

```
python data/scripts/test_replay_to_sim.py        # 離線單元測試（合成 OTS fixture）
python data/scripts/replay_to_sim.py data/raw/replays/*.gz
python data/scripts/replay_to_sim.py data/raw/replays/*.gz --hp-tolerance 5
python data/scripts/replay_to_sim.py data/raw/replays/*.gz --dump-id <id>
```
