# map-data-pipeline — 資料管線與校準生成樹（data/）

> 對象：動 `data/scripts/`、`data/static/`、`data/raw/` 或案例檔之前。
> 核心原則：**生成物禁止手改**；上游真理 = vendor dist。

## §1 生成鏈（誰生成誰）

```
smogon/pokemon-showdown（vendor，唯讀子模組/快照）
  data/{pokedex,moves,abilities,items,natures,typechart,formats-data}.ts   ← gen9 基準
  data/mods/champions/*.ts                                                 ← Reg M-D 權威覆寫
        │
        ▼  extract_showdown_dex.mjs（Node 內建 stripTypeScriptTypes，不裝 tsc）
  data/raw/showdown_dex.json                    【生成物 #1：中間正規化層】
        │
        ▼  build_static_db.py（--rebuild-lock 僅開發期！）
  data/static/registry_lock.json               【生成物 #2：**Append-Only ID 鎖**，
                                                既有 ID 只增不改（跨賽季穩定根基）】
  data/static/staticdb.bin                     【生成物 #3：C 端二進位表 schema 2】
  data/static/ruleset_reg_md.bin / ruleset_all_dex.bin / manifest.json
  data/static/*.csv                            【人類可讀檢視表】
        │
        ▼  gen_registry_header.py
  sim/include/registry_ids.h                    【生成物 #4：C 端以 #include 引用，
                                                禁止 hard-code 數字 ID】
```

## §2 禁止手改清單（改了 = 下一輪生成即覆蓋 + ID 鎖斷裂）

| 檔案 | 生成者 | 手改後果 |
|---|---|---|
| `data/raw/showdown_dex.json` | extract_showdown_dex.mjs | 覆蓋 |
| `data/static/registry_lock.json` | build_static_db.py | **ID 鎖斷裂**（歷史 ID 漂移 = 災難）；修資料要改 vendor 提取邏輯 |
| `data/static/staticdb.bin` + ruleset_*.bin + manifest.json + CSV | build_static_db.py | 覆蓋 + schema 漂移 |
| `sim/include/registry_ids.h` | gen_registry_header.py | 覆蓋 |
| `sim/tests/cases/*.txt`（damage/turn/multiturn） | gen_*.mjs 產生器 | 覆蓋 + sha 基準斷裂 |

上游修 data 的正確路徑：**一律從鏈頭修**（vendor 更新 → extract → build →
header → 重跑校準產生器 → make test）。

## §3 staticdb schema 契約（現 = 2）

- `STATICDB_SCHEMA 2`：MoveEntry 24B → **28B**（M3c-4 加 effect_arg2/arg3）。
  C 端 `staticdb.h` 與 Python 端 `MOVE_FMT`（build_static_db.py:601
  `"<HHHBBBBbBBBBBIIBB2x"`）逐欄位鏡像。
- ⚠️ **已知文檔漂移**：build_static_db.py 頭部 docstring 仍寫「MoveEntry
  24 B each」——以 `MOVE_FMT` 與 `staticdb.h` 為準，docstring 待修（2026-12-18
  記）。**教訓：查 schema 以 `_Static_assert` + struct.pack 為準，docstring
  會漂移。**
- 新欄位流程：`staticdb.h` + `MOVE_FMT` 同步 → `STATICDB_SCHEMA` 遞增 →
  重跑 build → `test_staticdb`（189 斷言）過 → 再動使用方（turn.c/effects.c）。
- hooks 欄位（如 fakeout 的 onTry/onDisableMove）在 extract 時編碼為
  `hooks: {...}` 數字表——**C 端實作新 hook 語意時先確認 dex.json 已編碼**
  （先例：fakeout hooks 存在但 turn.c 未實作 → M3d-1 缺口）。

## §4 校準產生器 ×3（同一模式，各自獨立）

| 產生器 | Oracle 對象 | 輸出 | C 解析器 |
|---|---|---|---|
| `gen_calibration_cases.mjs` | `actions.getDamage()` + 逐段覆寫 randomizer | damage_cases.txt（16 段全亂數） | test_damage.c |
| `gen_turn_cases.mjs` | 直建 BattleCtor + monkey-patch runAction | turn_cases.txt（135 案例） | test_turn.c |
| `gen_multiturn_cases.mjs` | 同上 + 逐回合 choose | multiturn_cases.txt（M3d-1） | test_turn.c 多回合模式（待實作） |

三方契約（**格式 = 產生器 + 案例檔 + C 解析器必須同一次交付**）：
格式行標籤定義在每個產生器頭註解；改任何一方 → 其他兩方同步 → 案例重生成
→ sha 記 WORKLOG。
- multiturn 產生器**自包含**（不 import gen_turn_cases.mjs）——並行複驗期間
  不得污染單回合產生器（lessons-process §2）。
- 所有產生器 `--check` 模式重跑比對；case 檔 diff 進 commit 前必看。

## §5 校準種子與 PRNG 對齊

- 全部校準案例走 Gen5 LCG seed `"w0,w1,w2,w3"`（battle init 後 4×16-bit
  字 = C `gen5_seed`）。
- `S` 行（單回合）/ `W` 行（多回合回合末）= PRNG 狀態字組——比對失敗 = 
  串流分歧，位置用 P/Q/R 快照定位。
- 分歧路徑（1/3、1/4、1/8、33%）→ `scanSeed` pre-pass 兩分支各出案例
  （lessons-calibration §2）。

## §6 vendor dist 的角色

- `dist/sim` = **校準 Oracle**（唯一真理）；`dist/data/mods/champions/*.js`
  = champions 覆寫資料。oracle-notes §1 有覆寫清單。
- vendor **永不手改**；更新 = git pull vendor → 從鏈頭重跑（§2）→ 
  案例重生成 → 全套測試（輸出 sha 必變，WORKLOG 記新基準）。
- 查 mod 行為用 `fs.readFileSync` 讀原文（require 會踩 getter/exports 形狀，
  oracle-notes §7）。

## §7 BC 資料集與訓練（Phase 2）

- `data/scripts/replay_to_sim.py --resync`：近似軌跡重建（log HP% 對齊、
  log 驅動擊倒/替換/空槽、revived 補跑 endTurn、pivot 換人近似），
  `on_turn` 回呼在 `sim.step` **前**快照 `BattleState`/`JointChoice`
  （step 會就地清零非法欄位）→ BC builder 逐回合取 `sim.encode`。
- `data/scripts/build_bc_dataset.py` → `bc_npz_v1`（obs schema 1）：
  每回合雙視角樣本；`action_kind=0`（log 未出手，如出手前倒地）不是真實
  no-op，訓練端必須遮罩該槽損失；`target_side/slot` 已轉為視角相對
  （0=己方 1=對手；非顯式目標招=255）；`win` 取 log winner（模擬 winner
  近似不可靠）。`meta_json.approximations` 必須保留近似標記。
- `training/bc/train_bc.py`：Entity-Transformer（12 mon entity + global +
  2 slot query）、合法遮罩、replay 分組 train/val、定時原子 checkpoint
  含 optimizer/scheduler/scaler/RNG state 與 `--resume latest` 斷點續訓。
  本機只准 `py_compile`；雲端送出前必過 code-reviewer。
- CTS（無 showteam）支援（2026-12-21）：`parse_replay` 收集 `reveal_events`
  （招式/道具/特性/太晶，附當下 active 物種與回合），`replay_to_sim.
  build_cts_sets` 以 `poke` + 全場 reveal 建 6 隻 `MonConfig`（招式槽序與
  OTS 統一按 `move_id` 升冪 canonical 排序；2026-12-21 修正：過去 CTS 首次
  使用順序令 move slot0 占 54%、OTS 均勻，模型學到 slot 偏誤使 OTS acc≈
  多數類 baseline；未知性格 Serious、EV `assume_evs`、未揭示欄位 0），
  `RevealTracker` 每回合決策前依 `turn < t` 寫入 `state_before.
  revealed_moves`（bits0..3 招式、bit4 道具、bit5 特性、bit6 太晶），
  `sim.encode(..., is_ots=False)` 遮蔽 foe。資料集新增 `is_ots` 欄與
  `--obs-mode auto|ots|cts|both`（both = OTS 場次另產 CTS 遮罩增廣，預設
  關）；訓練端驗證另輸出 `ots_*`/`cts_*` 分模式指標。
- CTS reveal 陷阱（修 bug 收斂）：`Protect` 是保護類招式通用 volatile 名
  （Spiky Shield/King's Shield 的 `-singleturn`/`-activate` 也報 Protect）
  → 不可當額外招式揭露；`-singleturn`/`-start` 的 `[of]` 是施加者/擁有者
  （Helping Hand、Yawn），不是 args[0] 目標；Mega 形態特性（dex `isMega`）
  不可當基礎特性（模擬器 `exec_mega` 自表切換）；`|drag|`（強制換人）歸
  pivot 替換；Ditto/Transform/Imposter 已於 M3f 完整實作（C 引擎
  `mon_transform_into/clear`、`mon_move_id()`、`encode` 與資料管線
  `|-transform|` 歸戶／`RevealTracker`／pivot restore，見 map-sim-engine
  §4；非未支援項目）。Illusion/Zoroark 的資料管線 `|replace|` 回溯歸戶
  已修；C 引擎 C3（2026-12-23）已建模 Illusion 本體（破功前假冒
  species/type/ability 顯示、onDamagingHit/onEnd/Transform 互斥，見
  `map-sim-engine.md` §13）。Encore 強制已失效招
  （`|move|...||[still]` 無目標）原本令 C request 驗證回 rc=-3 停場；
  2026-12-21 曾以 pass 近似，2026-12-23 C2/C6 完成後已移除：`build_choice`
  對無目標的 explicit-target move 補合法預設目標（adjacentAlly→存活隊友／
  自身，其餘→第一個存活敵方槽），不再 pass/不再發 missing-target warning
  （`test_missing_target_move_uses_default_target`）；Commander（C4）、
  Neutralizing Gas（C5）、Encore/Disable/Taunt（C2）亦不再列為 C 未支援
  近似。
- 實測 2026-12-21：95 場 CTS `--resync` → ok=92/95、turns=672/683
  （98.4%）；全 102 場（7 OTS + 95 CTS）`--include-partial` →
  samples=1442（OTS 98 + CTS 1344）、合法動作 2345/2345。
- 第二批 crawl（2026-12-21，+250 場含 13 OTS）：全 raw 可解析 352 場
  （332 CTS + 20 OTS）→ `--include-partial` samples=4648（OTS 252 + CTS
  4396）、accepted=351、turns=2324/2354（98.7%）、reveal 0/0/0；嚴格完整
  accepted=346。修 bug 收斂：
  - Illusion `|replace|IDENT|真物種`：把該槽 lead/switch/replacement 來源
    species 改寫為真物種，並把進場以來歸戶假冒者的 reveal 全部回溯改歸戶
    （否則假冒者吃招→Move overflow、真物種招式 not in cfg、道具 conflict）。
  - 招式只從 `|move|`/`|-prepare|` 收；`-activate/-start/-singleturn` 的
    `move:` 是 volatile/場地/效果名（Magma Storm 陷阱、Psychic Terrain
    免疫、通用 Protect、Psychic Noise 的 Heal Block），曾把 Indeedee 的
    Magma Storm / Metagross 的 Psychic Terrain 誤記成招式造成 overflow。
  - Trace 複製特性（課後 `[from] ability: X [of] Gardevoir`）不可覆寫
    Trace 或記 conflict；`-start/-item` 等分支處理專屬欄位後仍須
    fallthrough 通用 `[from] ability/item`（Cursed Body/Frisk 曾漏記）。
  - `--obs-mode both` 只對真正 OTS 場次加產 CTS 視角，CTS 場次不可產假
    OTS 視角；訓練 resume 加資料集指紋/模式樣本檢查、cuda RNG best-effort
    （跨 GPU 數/torch 版本）、numpy RandomState 排列（跨 torch 穩定）、
    `best.pt` 自動補複製、is_ots fallback 警告。詳 WORKLOG 2026-12-21 條目。
  - Ditto/Transform/Imposter：C 引擎 M3f 已實作（`state.h` MonState 112→128B／
    BattleState 1440→1632B、`mon_move_id()`、`mon_transform_into/clear`，
    rollout 指紋 `0x6A1B5E42`；c-sim-verifier 複驗無 C 阻斷）；資料管線已
    移除 unsupported 防呆。`parse_replay` 對 `|-transform|` 記錄 target
    `(side,species)`，變身後 move/ability 揭露歸戶目標物種（item/tera 歸
    Ditto；`[from] ability: Imposter` 在標記前先記為 Ditto 能力），
    `RevealTracker` 對 `state.mons[side][ti].transformed` 的快照清 bits0..3
    （招式槽序與 trans_moves 不同，保守隱藏），`_apply_pivot_switch` 呼叫
    `_clear_transform_mon()` 還原 species/forme/ability/types/stats/pp/
    maxpp/trans_moves（Pivot 近似不經 C switchIn）。
  - 第三批 crawl（2026-12-21，regmd +400／bo3 +150 全 OTS）：全 raw 902 場
    （711 CTS + 191 OTS、6182 回合）→ `--include-partial` samples=12176
    （OTS 2562 + CTS 9614）、accepted=895、turns=6088/6182（98.5%）、
    reveal unknown/conflict 0、move_overflow 4（2 場）；合法動作
    19499/19501（2 筆為 resync pivot/板凳 HP 邊界，訓練端自動排除）。

## §8 檔案快速定位（data/scripts → 職責 → 測試／文件，2026-12-21 補）

| 你要找／要改 | 主要檔案 | 測試／權威文件 |
|---|---|---|
| 靜態表生成鏈（dex→staticdb→registry_ids） | `data/scripts/extract_showdown_dex.mjs`、`build_static_db.py`、`gen_registry_header.py` | §1–§3；`sim/tests/test_staticdb.c`；`data/README.md` |
| 校準案例產生器 | `gen_calibration_cases.mjs`、`gen_turn_cases.mjs`、`gen_multiturn_cases.mjs` | §4–§5；`lessons-calibration.md`；`sim/tests/cases/*.txt` |
| Replay 爬蟲 | `data/scripts/crawl_replays.py` | `data/scripts/test_crawl_replays.py`；`data/README.md` Replay 爬蟲節；索引 `data/raw/replay_index.sqlite`、分塊 `data/raw/replays/*.jsonl.gz` |
| Replay log 解析（actions/reveal/leads/replacements） | `data/scripts/parse_replay.py` | `data/scripts/test_parse_replay.py`；`data/README.md` Replay 解析器節（含 reveal_events 語意） |
| Replay → C 模擬器狀態（OTS/CTS 隊伍、resync、on_turn、revealed_moves 快照） | `data/scripts/replay_to_sim.py` | `data/scripts/test_replay_to_sim.py`；§7；`data/README.md` Replay→C 節 |
| BC 資料集 npz（`bc_npz_v1`、`is_ots`、`--obs-mode`） | `data/scripts/build_bc_dataset.py` | `data/scripts/test_build_bc_dataset.py`；§7；`training/bc/README.md` |
| BC 訓練腳本（Entity-Transformer、checkpoint/resume、分模式驗證） | `training/bc/train_bc.py`、`training/bc/README.md`、`training/requirements-cloud.txt` | 本機只 `py_compile`；上雲前 code-reviewer（鐵則 #6）；`training/README.md` |
| 流程防呆工具 | `data/scripts/worklog_prepend.py`、`check_worklog.py`、`repo_guard.py` | `lessons-process.md`；commit/WORKLOG 紀律（AGENTS） |
| 綁定層／部署（非 data/） | `bindings/sim.py`＋`bindings/test_bindings.py`；`deploy/README.md`（僅藍圖，尚無程式） | `map-sim-engine.md` §7；`map-docs-authority.md` §5 |


## Replay watcher / audit scripts（2026-12-22）

- data/scripts/watch_replays.py：format-wide recent search.json 增量抓新高分
  replay（rating>=1500），寫入既有 data/raw/replay_index.sqlite 與
  data/raw/replays/*.jsonl.gz；現以 shell automation 每小時執行（測量
  format-wide 目前活躍度約 15–25 筆 >=1500 / 50 筆頁，6 頁覆蓋約 70 分鐘）。
- data/scripts/audit_replays.py：live JSONL 逐決策 mirror 重建 + 當前 policy
  對照，分類 fakeout_target/immune_target/target_suboptimal/action_diff/
  mega_diff/repeat_protect；policy.choose_actions 支援 llowed_team_indices
  避免未帶入 4 隻的假建議。
- data/scripts/audit_human_replays.py：高 rating replay NPZ + SQLite rating
  的離線策略對照（action top-1、Protect/switch/Fake Out 行為、Fake Out
  target heuristic mismatch）。新下載資料需先重跑 build_bc_dataset 產生新 NPZ。

- data/scripts/audit_recent_replays.py：抽出最近 N 小時新下載高分 replay →
  build_bc_dataset（infer SP/obs auto/include partial）→ audit_human_replays；
  已掛 6 小時一次 prompt subagent automation ut_29968a52e001wgNjKoWUdK0Rrw。
  每小時 crawl automation 為 ut_2996651340017oZ5F61jNUuTov（首次下載 118 筆
  >=1500，公開 replay showteam=0 全 CTS）。

## Evaluation holdout 完整性鐵則（2026-12-22 自己抓到）
- **事件**：`fresh1/recent_bc.npz`（120 高 rating main replays）被當作 unseen fresh 指標多次回報（.6062），實際 replay_ids **120/120 全在 `bc_v2_synth_v47.npz` 訓練集**——raw main chunk4 後來整批入 v47 training；`chunk6_aux_sp.npz` 179 replays 也全為 holdout_v2 子集（非獨立）。其餘 holdout_v2/OTS v3/OTS v4/CTS v4/template holdout 對 v47 交集為 0。
- **根因**：holdout 以「檔案名稱 / 建立時序」口頭管理，沒有每次訓練前機械核對 `replay_ids` 與當下 train dataset、其他 holdout 的交集；raw chunk 同時被 eval 抽取與後續 training build 使用。
- **新規則（強制）**：
  1. 任何 eval / holdout NPZ 產出與每次訓練資料集更新時，必須跑 replay_ids 交集矩陣：`new_train ∩ 每個 holdout == 0` 且 `holdout_i ∩ holdout_j == 0`；非 0 者該檔不得作 unseen/fresh/gate 證據（只能列 legacy in-sample diagnostic）。
  2. 報告 unseen/fresh 指標前先查該 eval set provenance（哪些 raw chunk、build 日期、training 是否曾納入同 chunk）；同一 raw chunk 入 training 後不可再抽 unseen。
  3. 新 holdout 應即時凍結 manifest（replay_ids 清單+sha256）且不可再從相同來源 chunk 併入 training；下一版 train dataset 若要加新 raw chunk，必須明確排除所有 eval manifest IDs。
  4. 重複子集（如 chunk6⊂holdout_v2）只報母集，不得當第二個獨立驗證集灌指標。
- v51a 起重算 gate 清單移除 fresh1/chunk6；改用 holdout_v2（含 OTS 高 rating 子集）+ CTS holdout v4 + OTS holdout v4 + template holdout + 固定 2×1,024 manifests。

## BC training mask / supervision 陷阱（2026-12-22 v52a code-reviewer B1/B2）
- **Move sentinel OOB**：`moves.csv` 無 move_id=0，`_load_move_feature_tables` 把未知 move 的 `move_type` 設為 19（sentinel），但 `ab_trig`/`it_trig` 只有 19 欄（index 0..18）。任何 loss mask 在索引前必須先算 `valid_move = (mid>0) & (raw_mt < 19)`，並把 `mtype` clamp 到合法範圍，再做 bool-table indexing；非 move 行（switch/NONE、target-only 無 move）不可拿 255 slot 去查表。空 ids（all-zero dummy test）也常落入此路徑，需保證回傳全 false 掩碼而非 crash。
- **Sentinel id 0 碰撞**：CSV 查無名稱（例如 Weakness Policy/Air Balloon）時不可回傳 0 當 ID——0 代表無道具，會讓所有超效攻擊被誤判成 WP。查表缺項一律用 -1。
- **Lethal guard 單位**：`policy._obs_damage_score_generic` 的 `ds` 是「當前 HP 的比例」（frac 以 `hp=hp_ratio*max_hp` 算），不是 max-HP 比例；不可寫 `ds >= hp_r*0.97`（會把已受傷隊友大量誤判 lethal）。正確 lethal 判定用 `hp_r>0` 且 `ds>=0.97`（非免疫）；training mask 與 mech.py/rare_tactic_eval 必須同一語意並排除會 KO 隊友的 ally-target 加權。Weak Armor 只對物理傷害觸發（`move_cat==0`）。
- **Mask/監督實作紀律**：任何 mechanism-gated supervision 必須同時（1）用通用 static table（ability/item/move type/chart），無 species/team whitelist；（2）先以實際 NPZ 計算 mask 覆蓋率與 real/synthetic 分佈、記錄可重現數字；（3）code-reviewer 實測/核對後才上雲；（4）新增測試覆蓋 sentinel/missing move、非觸發、status、WP super-effective、lethal/免疫等分支。
- **Mega 屬性表陷阱（v53a reviewer B1）**：species.csv 單屬性 form 只有一個 type；mega mapping 表若把單屬性第二屬性設成 `t0` 本身，`chart[t0,atk]*chart[t1,atk]` 會把弱點/抗性平方（Steel Fighting 2x→4x）。單屬性/缺項一律用 neutral index 20（chart padding 1.0），只在 len(types)>1 用第二屬性；寫 regression test 用 Aggron/Aggronite vs Fighting (`mega_eff_log==1.0`) 而非只測雙屬性 Mega。
- **ONNX export 陷阱（v53a 第一次 export）**：(1) ONNX 不支援非 bool tensor 的 bitwise `&`（如 `flag & 2`）——用算術等價 `torch.remainder(flag, 4) >= 2`；(2) forward/helper 中勿 `int(ids.shape[0])` 固化 Python int batch（trace 後 Reshape 常數 batch=2，dynamic batch=1 runtime crash）——保留 tensor shape `b = ids.shape[0]`；export 失敗是 silent（kernel COMPLETE 但無 onnx），務必檢查 export log/下載檔案存在與 ORT dynamic-batch inference。
- **Target-candidate features 結果（v53a）**：通用 target-candidate 機制特徵（type eff/trigger/lethal/visible Mega ability+types）令 holdout target accuracy 由 .573 升至 .733-.748、CTS v4 target .585→.720-.731、OTS v4 target .568→.681-.713，但 rare ally trigger target 仍 0/5、e0 主對局 CI 低 .4945 < .5、e0/e1 CTS tactic matrix 14/27 未過；特徵需要與 ally-trigger 監督目標加權或 rare 資料配合，不能只靠特徵。
- **機制式 loss weighting 仍失敗（v54a）**：即使同時開啟 target-candidate 特徵，`--target-mech-weight 3.0`（mask 4,747 total/4,304 train incl visible Mega）仍讓 rare mech_target 0/5、template target 崩 .401→.30、holdout pred_ally_when_foe 上升、tactic matrix CTS 退 14-15/27、主對局 CI 低 .4901<.5。結論：不要再用 loss-level ally weight 解 rare trigger target；改考慮 auxiliary head / synthetic trigger 資料 / 推論期 mechanism target scoring。
- **推論期機制 target scoring（opt-in，v49a_e2 不重訓）**：`mech.py` 統一 mega table + `score_target_candidates` shared by picker/rare eval；`trigger_target_bias`/`mega_trigger_enabled` 預設 0 保持 legacy parity，opt-in 時僅對 benefit>=0.5/ds<=0.30/priority>=1/非 lethal 的 visible ally trigger 加 bounded prior；rare deployed mech target 0→1/5、tactic matrix OTS 20→21、CTS 16→17，但 4-seed cross-team policy ablation 2025-2069-2 (.4946, CI ~.479-.510) 未達 non-inferiority，故維持 opt-in、不 default-on。
- **高層級 bo3 OTS 資料擴充（v55a，2026-12-22）**：在 v47 train 加入 294 未見 targeted bo3 OTS replays（4,188 rows；部分 rating metadata unknown / 對手低分或 bot，需視為 provenance caveat）並沿用 v53a target-candidate 架構，結果 target holdout 顯著改善（holdout_v2 .738-.750、CTS v4 .725-.732、OTS v4 .688-.713、OTS v5 .680-.750）且 OTS v4/v5 action 上升（.4057→.418-.421、.4397→.452-.460），但主 gate 2×1,024 最佳 e2 僅 .5200（CI .4984-.5416，低界差 .0016<.5）、target holdout action 未升（.5940→.5902-.5935、.5981→.5964-.5979）、template action 退（.4795→.4386-.4693）、tactic matrix OTS/CTS 退（18-20/14 vs 20/16）、OTS v4 protect .192→.176-.182、rare_action .4872→.4359。結論：**只增加 OTS 資料量不足以轉成跨隊/action 提升**；不再做純資料擴充，focus 回到 action/policy 泛化（aux action supervision、team preview/value rerank 等）並一次一軸預註冊。
- **eval_cross_team side-swap 與 4v4 gate（2026-12-22，v56a 前抓到）**：舊 6v6 `cand_side=1` 分支仍讓 candidate ONNX 控 side0、卻以 side1（baseline）勝負計 candidate 勝，導致 swap 場抵銷實力差、期望 ≈0.50，且 per_team/per_arch/audit 錯歸屬；**歷史 6v6 cross-team 數字不可作實力證據**（v49a_e2 升版證據需修正後重測）。已修 6v6/4v4 candidate 側 policy 映射與 candidate team/archetype 歸屬，新增 `--bring4` heuristic preview（live 4 帶 2；live `eval_preview_4v4.py` 已證實 heuristic vs fixed 約 .51、value-preview .484 無效）、`deploy/eval/summarize_cross_team.py`（pooled Wilson＋manifest params 相容檢查）、7 tests；4v4 診斷（v55a vs v49 合計 1061-987=.5181）用正確 swap 的 temp script 仍有效。**新規則：eval harness 任何 side/team 映射改動必須有 mock regression test（candidate 必勝需 4-0-0、candidate team attribution 正確）；pool 多張 manifest 前先驗 params 一致。**
- **action 可觀察傷害特徵（v56a，2026-12-23）**：CTS 樣本 `move_damage` 全零（v47 CTS 55,836 rows）；新增 zero-init `action_dmg_head` 用可見 stats/boosts/HP/type 推估 per-foe ds/lethal/immune 10 維特徵，partial init v41_best，不改合法空間。結果所有 guardrails 與 v49 持平/改善（tactic matrix 20/16、holdout_v2 action .5940/target .7477、CTS v4 action .5989/target .7308、OTS v4 action .4076/protect .192/target .7134、OTS v5 .4397、template action .4795/target .4327、rare 不變）；修正 harness 4v4 live-aligned e2 首次達標 1078-970=.5264（CI .5047-.5479），但 legacy 6v6 e2 .5156（CI .4940-.5372）未達 CI低>.5，e0/e1 更弱 → strict dual gate 未全過，official 維持 v49a_e2。教訓：action observable damage 特徵能修回 CTS action 且不傷 guardrails，是有效方向；但 4v4 增幅僅 +2.6pp（rain/sand/sun/TR 仍弱）且 6v6 未過，下一步需 live Top-500 分數線站穩或新 seeds confirmatory 4v4，不可事後改寫 gate。**事後 confirmatory 4v4：** e2 vs v49 加 seeds 7777/8888（530-494、523-501）併前兩 seeds 共 4,096 場 2131-1965=.5203 CI .5050-.5355（OTS .5112/CTS .5293，CTS CI 低 .5077）；4v4 小優勢跨 4 seeds 仍在但僅 +2pp，rain .359/.383、trick_room .447/.406 仍弱；strict gate 維持未過、official 維持 v49a_e2。
- **傻力上調 switch loss weight 失敗（v57a，2026-12-23）**：v56a recipe + `--switch-weight 1.5` 令 holdout switch recall .184→.245-.267 達標，但 precision .537→.401-.446 全低於 .45、holdout action .5940→.583-.589、OTS v4 protect/status 與 action、OTS v5 action、CTS v4 action、template action、CTS tactic matrix 全部退步；過度換人 penalty 大，且 loss-level switch weight 是全域 action 分佈扭曲。結論：**不要再用粗暴動作類別 loss weight**；下一步要 context-aware switch action features/auxiliary decision 或 team preview/陣容選擇，且 offline guardrail 先行。v57a reject、official v49a_e2。
- **switch threat features 無效（v58a，2026-12-23）**：zero-init `switch_threat_head` 加入 incoming/outgoing ds/lethal/safe 10 維 observable 特徵，holdout switch recall 僅 .191/.175/.185（未達 .21）、precision .53-.57，action/target/value 與 v56a 幾乎相同；3 epochs 下新 head 未實質改變 switch 決策。Reject（switch 專項 fail；未跑 4v4/6v6 primary）；official v49a_e2。教訓：只加候選特徵/小零初始化 head 不足以學 voluntary switch；需要更直接的 auxiliary switch 監督/資料或調整 live policy/team preview，並先隔離評估其原因。
- **gate threat features 仍無效（v59a，2026-12-23）**：zero-init `gate_threat_head` 直接加在 factorized gate logit，holdout switch recall .191/.175/.185（未達 .21）、precision .53-.57，輸出幾乎與 v58a 相同；test B1 修正後 reviewer PASS、train/export 完成仍 reject。確認新 residual head 在 zero-init + 低 lr + KL 下輸出移動近乎 0；下一步改最佳化強度（gate BCE weight 2.0）而非再加特徵。
- **gate BCE weight 2.0 仍無效（v60a，2026-12-23）**：gate_weight .5→2.0 後 holdout switch recall 仍 .1907/.1864/.1919（未達 .21），precision .519/.555/.536；e0 action .5906、e1 OTS .3704→.358 亦退。四種 switch 干預（v57 loss weight、v58 candidate threat head、v59 gate threat head、v60 gate weight 2.0 皆未達 recall/precision 雙門檻，**停止 switch 微調方向**；保留 v56a_e2 為最佳離線候選（4v4 primary pass + guardrails clean），下一步轉 team preview/team-selection 或更大結構性 policy 改進。
- **Team preview C-sim rollout search（2026-12-23）**：pilot simsearch vs heuristic 同模型 8 teams：v56a_e2 seeds 4242/9001 合計 186-70=.7265（256 場）、v49a_e2 seed4242 96-32=.75（128 場）、heur-vs-heur sanity .484。repo 新增 `deploy/showdown/preview_search.py`，live `play.py --preview-mode sim`（預設仍 heur）；reviewer 抓到 B1（moves 未 canonical 排序）B2（opponent EV 用 species-only 而非 mirror default spread）已修正，26 tests OK、reviewer PASS。**Live pilot 結果（8 場）2W–6L**：sim preview 只在 2/8 場可用（OTS showteam 可用率低，elapsed 1.58–2.58s），6 場 fallback heuristic；帳號 elo 1071.91→1014.48、W53/L115、距 Top-500 floor elo 1541.05 差 526.6；live 三批皆負向 → **停止 live**，official 維持 v49a_e2。教訓：低天梯 OTS 接受率使 preview search 覆蓋有限；live 失敗主因是 policy 絕對強度/配置 parity，不是單一 preview。後續離線診斷發現 gate `mega_mode=off` vs live `prior`、EV 配點不同，且 C sim 缺 Psychic Terrain 擋 priority（Fake Out）機制。
- **推論期通用機制修正（2026-12-23，§7.31）**：live 8 場 54 決策重播顯示 tactical stack 會產生 7 次 Helping Hand→Protect 浪費，且 Fake Out 未計 Psychic Terrain/Queenly Majesty 擋 priority（game6 t1、game7 t2）。`policy.py` 新增 `choose_slot_classes`（OnnxPolicy 與 live agent 共用，pairwise class 分數：HH 隊友非攻擊招時移除 helping bonus 並 -2，保留合法候選）與 `obs_priority_blocked`；`mech`/`agent`/`_pick_target` 同步。`test_showdown_client.py` 28 OK、`test_mech.py` 8 OK；tactic matrix OTS 20/27 CTS 16/27 不退步；live 54 決策重播 HH→Protect 0、blocked Fake Out 改招、10/54 決策改變；C-sim 對 MaxDmg CTS 39-25=.609（前 35-29=.547，小樣本）。注意 C sim 本身仍未實作該 priority 擋招，rollout/自對弈需另案由 c-sim-verifier 修。
- **v61a 未用高 rating 人類 replay 資料擴充（2026-12-23，§7.32）**：從 index 找出 1,927 筆未進任何既有 npz 的高 rating raw replays（1,310 >=1600、477 1500-1599；多為 CTS），build accepted **1,769 replays / 25,330 rows（CTS 25,318/OTS 12）**；合併 `real_v55` + 新資料 + `synth_v47`（weight .35）得 `bc_v2_synth_v61.npz`（106,314 rows / 12,139 replays / mode ots 25,160 cts 81,154 / sha `8c5a1595…`），與 frozen holdouts 交集 0。**唯一軸資料**：v56a_e2 完整 recipe 不變（3 epochs、lr2.5e-5、batch128、seed52、v41 init/ref、KL .15、所有 v56 flags）。Kaggle data dataset 已建；訓練 kernel `kaggle_v61` 待 code-reviewer preflight PASS 後 push；事前 gate = protocol v2 4v4 2×1,024 vs v49a_e2 + 全部 guardrails + switch recall≥.21/precision≥.45；未過維持 v49a_e2。
- **v61a 結果（2026-12-23，reject）**：reviewer PASS；training COMPLETE（best_val 2.8068、ckpt e0/e1/e2 `d6fe3bbe…`/`cdc17e59…`/`3bf09818…`、ONNX `f3aad9fc…`/`bdf57d67…`/`276f5586…`）。Holdout_v2 action .5949/.5984/.5987、target .746/.752/.754、value .731/.735/.736 改善，但 switch recall .171/.164/.164（<.21 FAIL）；OTS v4 switch recall .103/.107/.107（v49 .188），protect e0 .176/e2 .189（<.192）；tactic matrix OTS 19/27（<20）、CTS 14/27（<16）；template action .434/.468/.465（<.4795）。依事前規則 reject，未跑 primary，official 維持 v49a_e2。教訓：純高 rating main CTS 資料提升平均 action/target/value 與 CTS/OTS action，但使決策偏少換人並拖累 tactic/template/OTS protect；不是單純資料量問題，後續需資料混合/加權同時保住 OTS、switch、tactic 行為，不能只再加 CTS。
- **v62a 單軸預註冊（2026-12-23，§7.34）**：唯一軸 optimization schedule，資料固定 `bc_v2_synth_v47.npz`（sha `046b4140…`）、v56a_e2 全部特徵與 init/ref、seed52 split 不變，只改 `--epochs 8 --lr 4e-5 --warmup-steps 150 --kl-coef 0.10`（原 3/2.5e-5/80/0.15）；Kaggle `pokemon-vgc-v62-bc` data `pokemon-sd-bc-v62-data`，8 epoch-end ckpt 全部匯出 ONNX。事前 gate 同 protocol v2 + 全部 guardrails（含 switch recall≥.21/precision≥.45、template≥.4795、tactic matrix≥20/16、holdout_v2≥.5940 等）；guardrails 全過才跑 primary 4v4；失敗 reject 不 live。若只差 switch，另案 v62b 於 training validation split 校準 switch logit bias（不得用 holdout 調參）再跑完整 gate。
- **C sim priority-block parity（2026-12-23，§7.33）**：`turn.c` Armor Tail gate 補上 Queenly Majesty(214)/Dazzling(219)，hitStepTryHitEvent 新增 Psychic Terrain onTryHitPriority 4（grounded 敵方目標擋 effective priority >0.1；self/ally/foeSide 排除；無 PRNG）；`test_api.c` +10 checks（test_api 145 PASS）；全套 make test 189/409/13056/12558/19678/145/63 全 PASS；sanitize-trap PASS；bench 1T 11744 / 4T 33333 / 8T 57803、agg_fnv c192ac2 不變；Windows 無 ASAN。推論/模型/ONNX/官方 checkpoint 未變（official v49a_e2）。

- **Phase A 診斷：CTS 訓練資料未來洩漏/招式槽缺失（2026-12-23，§7.35）**：`build_cts_sets` 用整場 `reveal_events` 建隊，無 showteam replay 的己方 active 招式槽只含全場曾用招式、未用招式缺、未來招式提前可見；v47 real CTS 67,156 valid slots mean 2.53 moves、75.4% <4（real OTS 3.90/10.4%<4，synth 4.0/0%），且 CTS 占 72.7% rows（v61 76.3%）。這與 live CTS（己方完整 4 招、對手時序揭露）及 offline gate CTS（己方完整、對手全遮）皆不一致，為 live 表現遠低於 offline/gate 的主因假設；v61 增加 leaky CTS 後 raw metrics 升但 switch/tactic/template/OTS protect 退。`--obs-mode both` 對 OTS replays 可產生 clean live-like CTS views（3-replay smoke accepted 2/3、26+26 rows、turn1 ally full4/foe hidden/legal 15）。Real-only val switch 分析：v49/v56 recall .260/prec .491、v61 .223/.571；holdout_v2 v49 .184/.5375、v61 .164/.6036；global bias +.15 可到 .213 但 action 跌破 .5940，閾值校準無法解。下一步需 protocol 同意：clean CTS data (OTS both) + clean CTS holdout/修訂 CTS 評估，再 pre-register v63；v62a kernel 雖 COMPLETE 但 basis 為 leaky data，已作廢不 export/不升版。

- **Protocol 修訂＋v63 clean CTS 預註冊（2026-12-23，§7.36）**：clean CTS holdout hi（OTS v4+v5 111 replays `--obs-mode both`→CTS 1,592 rows，sha `51c01d47…`）baseline v49 action .4115/target .5555/value .6665/switch recall .1774/prec .3561；v56 .4119/.7204/.6665/.1774/.3588；v48 .4107/.6139/.6734/.2189/.3187；v61 .4151/.7084/.6677/.1434/.4000（證實 leaky CTS .60 是高估）。v63 資料 `bc_v2_synth_v63_cleancts.npz`：1,071 OTS replays（v47/v51/v55 union）`both` accepted 1,071/0 skip→29,900 clean rows（OTS/CTS 14,950 each，legal moves mean3.89/<4 11%）；merge synth_v47 .35→55,844 rows/8,021 replays/mode 27,922 each/weight 38,788.9/sha `cf1b1bde…`；與 holdouts replay 交集0。唯一軸：v56a_e2 全 recipe 不變、只改 `--data`；Kaggle `pokemon-vgc-v63-bc`（v63-data 已上傳），3 epoch ckpt 匯出 `v63a_e0..2.onnx`。新增 clean CTS gate：action≥.4115、target≥.7204、value≥.6665、protect≥.2571、status≥.2699、switch recall≥.21 & precision≥.45；並保留 primary/guardrails（protocol v2＋既有 OTS/holdout_v2/legacy CTS/template/rare/audit）。待 reviewer preflight PASS 後 push。
- **v64a 單軸預註冊（2026-12-23，§7.38）**：固定 clean CTS data（sha `cf1b1bde…`）、v63a/v56 flags/init/ref/seed52，只改 schedule 3ep/2.5e-5/warmup80/KL.15 → 8ep/4e-5/warmup150/KL.10；Kaggle `pokemon-vgc-v64-bc`（v63-data），8 epoch 全匯出。Gate 完全沿用 §7.36（primary + 既有 guardrails + clean CTS hi 硬指標）；失敗 reject，不 live。待 reviewer PASS。
- **v64a 結果（2026-12-23，§7.39）**：clean CTS data + 8 epochs/lr4e-5/warmup150/KL.10；8 epoch ckpt/ONNX 全匯出（e0..e7 sha `f8e19372…`/`179bd3d9…`/`df52b7d8…`/`59003010…`/`7b9438a2…`/`6376aafa…`/`2ffb1294…`/`c0b04789…`）。Clean CTS hi：action .427–.4377（e3 最佳 +2.6pp vs v49 pass）、target 最高 .7196（<.7204）、value <.6665、switch recall .079–.143（<.21）、precision .359–.431、protect .195–.221、status .246–.262（皆 FAIL）。Best e3：holdout_v2 action .5871 (<.5940)、sw .1748、protect/status .329/.367 大退；CTS v4 action .5962 (<.5981)；OTS v4 action .4359 pass/protect .1855 fail/status .2558；OTS v5 action .4623 pass/target .7674；template action .5125 pass/target .4542 pass；tactic OTS 18/27 fail、CTS 16/27 pass；rare .4103 fail diag。依 §7.36/§7.38 gate **reject v64a**（8 epochs 全 fail clean gate；未跑 primary），official 維持 v49a_e2。教訓：clean CTS 修復帶來 action/target/OTS v4-v5/template 改善，但 switch 判別仍弱且 Protect/status 大幅退化；下一軸需診斷 OTS/CTS 取樣配比與 switch/protect/status 輔助監督平衡（結構性），不再只調 schedule/閾值。
- **v64 結構診斷（2026-12-23，§7.40）**：v64e3 holdout_v2 預測 Protect 8.85% vs actual 14.15%（v49 14.39%）、switch 3.1% vs actual 9.17%、status 5.95% vs 7.12%，攻擊類別 accuracy 反升；v63/v64 clean real 只有 1,071 OTS replays/29,900 paired rows（real valid slots 47,286 vs v47 79,855），paired CTS 只是 OTS 全資訊標籤的 masked duplicate、非真實 CTS 隱藏資訊人類行為，且 ots_repeat2 令 real OTS 權重≈2×CTS。需結構修改：CTS no-showteam replays 以 meta-prior/cts_move_prior 補全 team cfg + RevealTracker 時序遮罩，保留真實 hidden-info labels；若仍不足再加 protect/status/switch auxiliary/class-balanced supervision（另軸）。不得用 hardcode/leaky/pair relabel 取分。
- **v65a 先前結構修改完成（2026-12-23，§7.41）**：`replay_to_sim.build_cts_sets` 新增 prior-fill（meta_teams_ots prior 補齊 CTS 未用招式/item/ability/nature；opt-in `prior_fill`），`simulate_replay`/`build_bc_dataset --cts-prior-fill` 串接；新增 `CtsPriorFillTest`（test_replay_to_sim 21 OK、test_build_bc_dataset 6 OK）；3-record CTS smoke full4 moves/3.876 mean。新資料 `bc_v2_synth_v65_priorcts.npz` = 3,616 real train replays both+prior-fill（real 64,754 = OTS 14,950 + clean CTS 49,804；CTS mean3.893/<4 10.3%）+ synth_v47 .35 → 90,698 rows/10,566 replays/weight 73,642.9/sha `bffb0a8e…`；v65a 唯一改資料（recipe/8ep/lr4e-5/warmup150/KL.10 同 v64a）。Gate 比照 §7.36/§7.38；等 reviewer PASS 後 push 訓練。
- **v65a prior-filled clean CTS 結果（2026-12-23，§7.42）**：8 epoch ONNX e0..e7（e0 `5f9396fc…`、e1 `ad8c8287…`、e2 `28803932…`、e3 `73d31a5f…`、e4 `b44f9a7d…`、e5 `90cbd9be…`、e6 `d30a28cb…`、e7 `fbecf152…`）。Clean CTS hi：action .4286-.4357 全 pass、target e2/e4-e7 .721-.728 pass（e0/e1 fail）、value .674-.680 全 pass、**switch recall .121-.170 全 < .21 fail**、precision e0-e2 pass/e3+ fail、**protect .154-.247 全 < .257 fail**（e0 最佳 .247）、status e0 .289/e6 .273 pass。無 epoch 全過 clean gate → reject，未跑 primary，official 維持 v49a_e2。下一步：對 v65 data 做 auxiliary/class-balanced protect/switch 監督結構修改（另軸），再跑同 gate。

- **v66a class-balanced protect/status/switch action loss 結果（2026-12-23，§7.44）**：8 epoch ONNX e0..e7（e0-e2 clean 多數過）。Clean CTS hi：action .4163-.4357 全 pass、target e2-e7 .7211-.7279 pass（e0 .7106/e1 .7189 fail）、value .6759-.6803 全 pass、protect e0-e2 .2622-.3625 pass / e3+ .294-.345 多 pass（e0 .3625）、status e0-e2 .298-.371 pass、**switch recall .1472-.1774 全 < .21 FAIL**、precision e0-e2 .4674-.4878 pass / e3+ .395-.409 fail。無 epoch 全過 → reject（未跑 primary）；official 維持 v49a_e2。結構根因：v66 switch_weight 僅作用 10-way action CE，factorized gate BCE 仍 unweighted（gate_weight .5、正例 ~10%），switch 低估。下一軸 v67 對 gate BCE 加 opt-in class-balanced positive weighting（`--gate-pos-weight`，維持 v66 weights）。
- **reviewer v66 B/N 教訓（2026-12-23）**：B1 `batch["ids"]` 是 `[B,234]`（12 mon×17+global 30），任何 mon view 前必先 `[:, :NUM_MONS*OBS_MON_IDS]`；只切前 204 欄再 view。B2 任何 helper 用 `_find_asset` 必傳 `dirname(abspath(__file__))`（Kaggle code dataset 內有 moves.csv，CWD 沒有；本機 fallback repo 會掩蓋錯誤）。B3 任何改 train_bc.py 後必同步重算 script EXPECTED_TRAIN_SHA＋test EXPECTED_TEST_SHA、更新 Kaggle code dataset version 並確認 ready；parser freshness 檢查也要含新 flags。N3 Protect 分類與 policy.load_protect_move_ids 同標準化（King's Shield 歷史一致漏列，屬 pre-existing 但新測試勿假設）。N5 加權 action_loss 與未加權 action_ce 不可與歷史直接比大小；gate/aux 未加權要另開軸。

- **v67a gate-pos-weight 結果＋switch 診斷（2026-12-23，§7.46）**：reviewer PASS；8 ONNX `v67a_e0..e7`（sha `13fc641b…`..`908420ba…`）；clean CTS hi：action .4179-.4345、target .7121-.7279、value .6677-.6840、protect .2622-.3625、status .2980-.3697 多數過，但 **switch recall .1396-.1774 全 < .21 FAIL**、precision e0-e2 .44-.48 pass / e3+ .38-.41 fail；e2 除 recall .166 外全過。與 v66 幾乎同（gate pos weight 2.0 只多 2-3 個 predicted switch）。診斷 v67e2 clean CTS hi：TP44/FP50/FN221；turn1 404 slots act44 **pred0 recall0**；turn2-3 rec .139、turn4-6 .238、turn7+ .346；3 招槽 switch rate .190 vs 4 招 .092；margin threshold 掃描 th0 rec.166 prec.468 / th-0.5 rec.245 prec.301 → 無門檻可同時≥.21/.45，bias 校準不可行。下一步 v68 直接 switch-vs-move decision-margin auxiliary loss（max legal switch logit vs max legal move logit，class-balanced softplus margin BCE，opt-in default off；不動合法遮罩/ONNX/其他 loss）。
- **v67 reviewer PASS 教訓（2026-12-23）**：export script 錯誤文字 typo 不阻斷但要同步修；zero-init 或正例權重小的 auxiliary loss 對 10-way 決策影響可能近 noise，實驗前先算 effective weight；測試補齊後 kernel 先行執行是安全閘門；評估失敗要先做 per-turn/margin/threshold 診斷再定下一軸，不重複盲調權重。

- **v68a switch-vs-move margin loss 結果（2026-12-23，§7.48）**：首次測試分母 bug 修正後訓練 COMPLETE（`1e4fb70` 測試修正，train_bc 不變；`test_switch_margin_loss` pass；best_val 3.6658 含 margin loss 不可比）；8 ONNX sha e0 `0c0f75bc…`..e7 `fe5ed79e…`。Clean CTS hi：action .4147-.4357、target e1-e7 .7204-.7286、value .6683-.6847、protect .2648-.3702、status .3011-.3744、e2 除 recall .1698 外全過、switch recall e0-e7 .1434-.1849（最高 e7 **仍 < .21 FAIL**）、precision e2 .4737 pass / e7 .4224 fail。診斷 v68e7：TP49/FP67/FN216，top3 switch class .430（v67 .347），recall .1849 vs v67 .166，ranking 有改善但 precision/recall 仍無同時達標（threshold sweep 無解）；turn1 仍 pred0。下一步 v69：同軸提高 margin loss 強度（--switch-margin-weight 1.5，pos 維持 1.5；其他資料/flags/gate 不變），未新增代碼（沿用 train_bc.py sha `1cd5d8a9…`），需 reviewer preflight PASS 後 push。
- **v68 測試教訓（2026-12-23）**：手算 weighted loss 時分母必須按「slot 展開後廣播後的元素總數」計（`sw.expand(B,2).sum()`），不能只加總每列 sample_weight；Kaggle kernel 先在測試階段擋下（耗時 ~13s、未開始訓練），正確處理方式是修 test/sha/code dataset 後 reviewer 複核再推，不要改資料或跳過 gate。
- **switch recall 停滯診斷 D1–D3（2026-12-23，§7.50）**：新增 `data/scripts/diag_switch_frontier.py`（分回合、switch-bias 掃描 recall@P≥.45、switch 族 AUC、replay-level bootstrap CI；7 tests OK）並完整重現 `diag_model_errors.py` 既有數字（v49 .1774/.3561、v68e7 .1849/.4224）。D1 配對比較（同 111 場、2,520 槽、265 voluntary switch）：v68e2 OTS recall .1094 vs CTS .1698、v68e7 .1585 vs .1849、v49 .1887 vs .1774；且三模型 OTS 視角整條 bias 掃描都到不了 precision .45 → CTS 遮蔽不是 switch recall 主因，turn 1 recall 兩視角都 ≈0（非資訊缺口）。D2：**clean CTS hi 的 111 場 replay 實際 rating 全在 1200–1427（中位 1246），並非高分族群**（`hi` 僅承自 `ots_holdout_v4_hi` 的 ≥1200；holdout_v2 中位 1603、switch rate 9.17% vs 10.52%）；v49a_e2 本身過不了 clean CTS hi 的 target .7204／switch recall .21／precision .45（.5555/.1774/.3561），也過不了 holdout_v2 switch recall .21（.184）；n=265 下 recall 真值 .21 過關率僅 ≈50%，八成把握需真值 ≈.231。D3 診斷性 4v4（不具升版效力）：v68a_e2 vs v49a_e2 合併 1072-976-0=.5234（CI .5018–.5450；OTS .5127／CTS .5342）→ 現行 switch 專項門檻擋住了 primary 勝率顯著勝任的候選；tactic matrix OTS 16/27、CTS 15/27 未過 guardrail。教訓：新 holdout 命名須反映實際 rating 範圍；switch 專項診斷一律回報 frontier（recall@P≥.45）／AUC／分回合／CI；開新軸前先做配對 OTS/CTS 分解；門檻修訂只能往前適用、不得事後重判舊候選。
- **v69a margin loss 強度 ×3 結果（2026-12-23，§7.52）**：`--switch-margin-weight 0.5→1.5` 在 clean CTS hi：無 epoch 全過（e6 除 switch recall .1849 外全過、precision .4623；e7 recall .1887／precision .4464）；同 epoch 對 v68 recall Δ 在 ±0.4pp 噪聲內、recall@P≥.45 為 .1660／.1849／.1623（vs v68 .1698），AUC 僅 +0.007–0.009且無 recall≥.21 & precision≥.45 掃描點 → loss 權重軸（v57/v60/v66/v67/v68/v69）正式結案，不再開同軸實驗。另註：`pokemon-vgc-v69-bc` 在本段前已同配方跑完（log sha 齊全），reviewer PASS 後未重推，改上傳 ckpts dataset 並推 export kernel v1 COMPLETE；v69 ONNX sha 前 8 碼 e0 `15eee67e`…e7 `218d5353`。


- **Protocol v3 switch 專項（2026-12-23，§7.54）**：絕對改善門檻若連現任模型都達不到，會擋住所有候選（v49a_e2 clean CTS hi switch recall .1774／precision .3561 對門檻 .21／.45，holdout_v2 recall .184＜.21）；switch 專項因此改為相對現任 official 不退步（clean CTS hi 與 holdout_v2 同步）＋預測換人率 ≤ 1.5× 人類實際換人率，並以 `diag_switch_frontier.py` 回報 recall@P≥.45／AUC／分回合／bootstrap CI。只往前適用（v70b 起），不追溯 v66–v69；其他 guardrail 與 primary 不變。


- **擴增真實資料的合成權重守則（2026-12-23，plan 007 步驟 5）**：之後每次擴增真實資料（real rows / replays 增加）時，必須同步調整合成資料 `--synth-scale`，讓「合成有效佔比＝合成 sample_weight 總和／全部 sample_weight 總和」維持約 15%（對照 v49 時期約 15.1%、v65/v68 約 12.3%、v70 0.35 實際 8.14%）；預註冊須記錄調整前後的有效佔比、權重總和與實際 sample_weight 來源（注意 `synth_v47.npz` 為混合權重：25,944 rows 但 base weight sum 25,397.0，不是 rows 數；v70b `--synth-scale 0.68` 得 14.69%）。
- **v70b 結果與教訓（2026-12-23，§7.56）**：真實 CTS 擴增＋合成權重 0.68（合成有效佔比 14.69%）為 protocol v3 首個候選。8 epochs（7,984 steps）ONNX `v70b_e0..e7`（sha 前 8 碼 `15da8743`/`62e2d85a`/`2a8cce73`/`1174e9a2`/`694c3d1d`/`a2f14ff1`/`0f803867`/`c39f4074`）。**tactic matrix** OTS 16–18/27（最高 e0 18）、CTS 14–18/27（最高 e3 18）：所有 epoch 都未達 OTS≥20，e2/e3/e4 才達 CTS≥16；**holdout_v2 switch precision .477–.676**（e2–e7 全 < 現任 .5375）、clean CTS hi switch recall e0–e3/e5 < .1774 → v3 switch 專項亦無 epoch 全過。其餘 clean CTS action/target/value/protect/status、holdout_v2 action/target/OTS、CTS v4、OTS v4/v5、template、rare 多數達標或改善（e0 例外 target .7054；e1 target .720390 邊緣）→ 但依事前順序 tactic matrix 先行即全 epoch reject、未跑 primary；official 維持 `v49a_e2`、live 凍結。教訓：合成有效佔比拉回 ~15% 僅部分回收 tactic（v68a_e2 OTS16/CTS15 → v70b 最佳 18/18），未達 OTS≥20；且擴增真實 CTS 令 switch precision 低於現任，BC 資料與 loss 軸結案，下一步依 `.opencode/plans/008-shallow-search.md` 轉向 inference-only 淺層搜尋（先度量 value 校準與 1-ply 延遲）。
