# 011 — rollout4 淺層搜尋推廣預註冊（inference-layer promotion）

> 日期：2026-12-24
> 狀態：**G1–G5/G7 通過、G6 延遲/health 通過但 tactic `rollout_unfinished` 門檻經使用者 waiver（2026-12-24）；使用者決議採用 rollout4_sampled 為 official OTS 部署設定；code-reviewer 最終複審 PASS（2026-12-24，無新增阻斷）**：G1 confirmatory fresh seeds 246810/135791 合併 2,465-1,631-0、wr **.6018**、95% CI **[.5867,.6167]**（兩 seed CI 下界皆 >.5）；G2 tactic matrix OTS 20/27、search_harm 0；G3 OTS ≥1300 人類 replay 31 場／683 slots，search 相對 pure action −0.15pp、target 0.00pp（non-inferiority 2pp 內）；G4 recall pure 20/any 21/search 20、search_harm 0；G5 audit step_fail/retry 0、switch rate 0.72%；G6 診斷 p95 495.4ms、tactic p95 1,140.8ms/max 1,279.9ms、0 timeout，但 tactic 量測集 `rollout_unfinished` 8/216=3.70% 超過原門檻 0.1%（全部來自 `last_respects` 情境的 30 回合 horizon cutoff；正式 G1 eval 0/226,480=0%、G3 0/3,440）；使用者明示**接受 waiver**（不改預註冊門檻）；G7 live parity 已實作並依 code-reviewer 複審補強（allowed_by_slot/allowed_team_indices/mega_allowed_by_slot/base_acts、partial timeout 回 plain、candidate validation、per-battle search_health delta、safe getter、config loader 測試；`test_shallow_search.py` 17 OK、`test_showdown_client.py` 33 OK）。**Official OTS 部署設定：`deploy/expectimax/search_configs/rollout4_sampled.json`；official ONNX 維持 `v49a_e2`、程式庫預設 `shallow_search=False` 保留、live ranked 仍凍結待另行同意。** code-reviewer 推廣審查初次 FAIL（B1 G6 waiver、B2 timeout、B3 tests）及 N1–N7 已修正，見 §9。**2026-12-24 後續 live 小批次（使用者同意 10 場）：5W-5L，OTS 4 場 search 29/29 clean；發現並修正 Helping Hand self-target bug（tests 18/34 OK、tactic 20/27）；live 重新凍結、不主張 Top-500；見 `docs/DIAGNOSTICS.md` §7.63。**
> 前一份計畫：`.opencode/plans/010-shallow-search-rebaseline-and-rollout-payoff.md`（步驟 1–4 已完成；步驟 4 主設定通過預註冊 gate，code-reviewer 複驗 PASS）。
> 權威：行為以 `sim/`、`deploy/expectimax/shallow_search.py` 與 `.okf/oracle-notes.md` 為準；結果記入 `docs/DIAGNOSTICS.md`、`docs/WORKLOG.md`。

## 0. 背景與為何需要獨立的推廣 gate

- plan 010 步驟 4 已量測：`v49a_e2.onnx` + `rollout4_sampled.json`（payoff=rollout、rollout_count=4、opp_first_action=sampled、prior_weight=0.15、time_limit_ms=1500、SearchConfig 其餘預設）對同一個 `v49a_e2` 純 BC，在 OTS 4v4（seeds 4242/9001 各 2,048 場、合計 4,096 場）得到 **2,616-1,480-0、wr .6387、95% CI [.6238,.6532]**；tactic matrix OTS 20/27、`search_harm=0`、switch rate 0.542%、延遲診斷 p95 495ms、fallback/timeout 全 0（`docs/DIAGNOSTICS.md` §7.61）。
- 這是**推論層候選**，不是新的 ONNX 模型：CTS 下搜尋關閉，兩側都是同一個純 BC；protocol v3 的標準模型 gate（OTS+CTS 2×1,024 vs official）不能直接套用，否則 CTS 會被無資訊量的 0.5 稀釋。
- 同時，step 4 的證據仍是**同模型確定性自對弈**：1-ply best-response 對「精確 greedy baseline」的增益可能高於對人類或異質對手；推廣前必須補 AGENTS 要求的泛化證據（fresh human replay、rare/tactic、decision audit、client health），不能只憑 self-play 升版或解凍 live。

## 1. 目的與範圍

**目的**：事前固定「`v49a_e2` + rollout4 淺層搜尋」是否可成為 official 推論堆疊的判定準則，並補齊推廣所需的可重現證據與 live parity。

**候選定義（凍結）**：
- ONNX：`%LOCALAPPDATA%\Temp\opencode\kaggle_export\output_v49\v49a_e2.onnx`（sha256 `6e64b191d1b17d237a084c85e877f13fb1ceebcbb761bdf3ec57bcd2908a3a71`）。
- 搜尋設定：`deploy/expectimax/search_configs/rollout4_sampled.json`（與 step 4 正式評估使用的 temp config 內容相等；`config_match=True`）。
- 程式碼：`deploy/expectimax/shallow_search.py`＋`test_shallow_search.py` 13 tests OK；code-reviewer 複驗 PASS（B=0）。
- 行為：只在 OTS 啟用；CTS、非 greedy、`allowed_team_indices` 衝突或逾時時回退純 policy並記 health。

**非目標**：不重新訓練、不改 `sim/`、不改 gate 門檻、不凍結新的 holdout、不在本計畫內直接解凍 live 或送 ranked games（G7 只做 live parity/health 準備；解凍另由使用者決定）。

## 2. 已確認的三個決策（2026-12-24）

1. **Confirmatory seeds**：使用從未用於本候選的 `246810`、`135791`（各 2,048 場 OTS；合計 4,096 場）。
2. **人類 OTS 泛化資料**：OTS 門檻為 **rating ≥1300**（1500 是 CTS 門檻，OTS 不適用）。以現有 `bc_v2_ots_holdout_v5_fresh_aux_sp.npz`（19 場／260 rows、1300+）為起點；若 model-decision states 不足（建議 ≥50 場／≥500 states），再補抓未見 OTS ≥1300 並凍結 manifest。所有 replay_ids 必須與訓練/其他 holdout npz 交集為 0。
3. **Live 範圍**：離線 gate 通過後，在本計畫內完成 live parity/health 實作（G7），但仍不送 ranked games；是否解凍 live 做 Top-500 分數線驗證由使用者另行決定。

## 3. 推廣 gate（事前固定；任一未過即不升版）

### G0. Artifact 與回歸防呆
- `python deploy/expectimax/test_shallow_search.py` → 13 tests OK；`test_diag_candidate_recall.py` 2 OK；`test_eval_cross_team.py` 7 OK；`test_mech.py` 8 OK；`py_compile` OK。
- 確認 ONNX sha256 與 §1 相同；`deploy/expectimax/search_configs/rollout4_sampled.json` 可載入且欄位與 step 4 正式評估一致。
- 記錄 git commit、Python 版本、`sim` 指紋（rollout 指紋 `0x6A1B5E42`、`sizeof(BattleState)=1632` 不變；本計畫不動 `sim/`）。

### G1. Confirmatory 4v4 OTS（主要指標）
- 設定：同一 `v49a_e2.onnx`（candidate=search vs baseline=純 BC）、`--bring4 --cand-preview heur --base-preview heur --teams 32 --opponents 2 --seeds 16 --modes ots --shallow-search --search-config deploy/expectimax/search_configs/rollout4_sampled.json`。
- seeds：`246810`、`135791` 各 2,048 場（合計 4,096 場 OTS）；不可用 4242/9001（已用於 step 3/4）或任何調參 seed。
- 通過條件：合併 paired 勝率 **> .50 且 Wilson 95% CI 下界 > .50**；各 seed 分開報告（不取代主要指標）；per-team/per-archetype 分項必報。
- 若合併通過但任一 seed < .48，列為警告並在報告中說明，不自動否決（除非使用者要求更嚴格）。

### G2. Tactic matrix 與候選召回
- `python data/scripts/tactic_matrix.py --onnx <v49a_e2.onnx> --shallow-search --search-config deploy/expectimax/search_configs/rollout4_sampled.json --json <out>`：OTS **≥20/27**，且 27 情境分項（含 category、失敗清單）寫入 `docs/DIAGNOSTICS.md`。
- `python deploy/expectimax/diag_candidate_recall.py --onnx <v49a_e2.onnx> --search-config deploy/expectimax/search_configs/rollout4_sampled.json --json <out>`：`search_harm=0`（無「純 policy pass 但搜尋選別的動作 fail」）；pure/any/search chosen 分項必報。
- CTS：搜尋關閉，報告純 BC 的 16/27 作對照，不列為 search gate。

### G3. 人類 OTS replay 泛化（AGENTS `fresh_human_replay_acc`）
- 工具：擴充 `data/scripts/audit_replays.py`（或新增 `audit_search_human.py`）以 `replay_to_sim`/mirror 重建每個決策的 C 狀態，對同一狀態跑：
  - pure BC：`policy.choose_actions(..., _skip_search=True)`；
  - search：`ShallowSearcher(policy, rollout4_sampled).choose_actions(...)`；
  - 比較兩者與人類實際 choice 的 action class、target、switch/protect 類別。
- 資料：未見過 OTS replay（**rating ≥1300**；1500 是 CTS 門檻）。優先使用現有 `bc_v2_ots_holdout_v5_fresh_aux_sp.npz`（19 場／260 rows、1300+）；若決策 states 不足，補抓未見 OTS ≥1300 至建議 ≥50 場／≥500 states。replay_ids 必須與所有訓練/holdout npz 交集為 0，manifest 版本控制。
- 通過條件（草案，待確認 margin）：search 的 action top1 與 target 決策一致率相對 pure BC **不低于 -2.0pp**（non-inferiority），且 switch/protect/ally-target 各類別無崩塌（任一類別相對下降 >5pp 需列出並解釋）；同時回報 overall/OTS/rating bucket 與 `fresh_human_replay_acc`。
- 若人類樣本不足 ≥1300，不得以本項宣稱通過；只能作 diagnostic，並在升版決議中明列限制。

### G4. Rare tactic / 戰術類別
- 以 `diag_candidate_recall.py` 的 `search_chosen_pass` 與 tactic matrix 27 情境作為 state-based rare/tactic 指標；`rare_tactic_eval.py` 的 raw BC 指標因 ONNX 未變可直接沿用並註明「非 search 決策」。
- 通過條件：ally_trigger/ally_sacrifice/protect_switch 等類別不低於 pure BC（20/27、search_harm 0 已滿足）；若未來新增 state-based rare 工具，需補 `rare_tactic_recall` 數字與失敗 case。

### G5. Cross-team / decision audit
- G1 的 confirmatory 4,096 場即 cross-team 評估；另保留 step 4 的 4,096 場作為先前證據（不重複計入 primary）。
- `eval_cross_team.py` audit：`step_fail=0`、`step_retry=0`；`friendly_fire_dmg`、`ally_target`、`switch`、`protect`、`guard`、`fake_out` 分項必報；switch rate ≤1.5×人類（≤15.78%）。
- `decision_audit_categories`：以 `audit_replays.py`（live/replay）或 G3 工具輸出 action_diff/target_suboptimal/friendly_fire 等分類；search 相對 pure 的差異需列代表 case。

### G6. 延遲與 health
- 量測集：200 個 seed 31337 診斷狀態＋27 個 tactic 情境；正式 SearchConfig `rollout4_sampled.json`。
- 通過條件：p50/p95/max 均在 1–2 秒內（建議 p95 <1.5s、max <2s）；`fallback_unsupported=0`、`fallback_error=0`、`rollout_timeouts=0`；`rollout_unfinished` rate ≤0.1%；eval `step_fail/retry=0`。
- 正式 4v4 的 `search_health` 只有 total_ms/calls，需在報告中註明 p50/p95/max 的量測集，不可把 avg 當分布。

### G7. Live readiness（離線 gate 通過後才做）
- `deploy/showdown/agent.py` 需支援 request 合法性：`ShallowSearcher.generate_candidates`/`choose_actions` 加上 `allowed_by_slot`、`allowed_team_indices`、`base_acts` 參數；live 先算 plain acts，再以搜尋 rerank，候選不得超出 Showdown request 合法 class/target。
- `play.py` 新增 `--shallow-search-config`（預設 off）；client 記錄 `search_health`（calls/searched/fallback_unsupported/error/timeout、rollout_total/unfinished/timeouts）到 live JSONL；`client_health` 正式 live 必須 fallback_unsupported/error/timeout=0（timeout 若發生需列原因）。
- Parity tests：`test_showdown_client.py` 新增「live path 呼叫 search、request 過濾生效、search fallback 回 plain、CTS 不啟用」；`test_shallow_search.py` 補 `allowed_by_slot` 與 `base_acts` 測試。
- Live 解凍與 Top-500 分數線驗證依 `docs/DIAGNOSTICS.md` §7.23/§7.25 規則，需使用者另行同意；本計畫不自動送 ranked games。

## 4. 執行順序與指令

1. **G0**：跑測試、確認 artifact sha256、記錄 commit。
2. **G1**：兩個 confirmatory seeds 平行執行（各約 1 小時）：
   ```
   python deploy/eval/eval_cross_team.py --onnx <v49a_e2.onnx> --baseline <v49a_e2.onnx> --bring4 --cand-preview heur --base-preview heur --teams 32 --opponents 2 --seeds 16 --seed 246810 --modes ots --shallow-search --search-config deploy/expectimax/search_configs/rollout4_sampled.json --out <tmp>/A_246810.json
   python deploy/eval/eval_cross_team.py --onnx <v49a_e2.onnx> --baseline <v49a_e2.onnx> --bring4 --cand-preview heur --base-preview heur --teams 32 --opponents 2 --seeds 16 --seed 135791 --modes ots --shallow-search --search-config deploy/expectimax/search_configs/rollout4_sampled.json --out <tmp>/B_135791.json
   python deploy/eval/summarize_cross_team.py <tmp>/A_246810.json <tmp>/B_135791.json
   ```
3. **G2/G4**：tactic matrix、diag_candidate_recall；把 27 情境分項寫入 DIAGNOSTICS。
4. **G3**：使用現有 v5_fresh（1300+）或補抓未見 OTS ≥1300，凍結 manifest 並做 replay_id 交集稽核後，跑 search-vs-pure 人類一致率。
5. **G5/G6**：整理 confirmatory audit、延遲分布、health；若 G1–G6 全過，撰寫升版候選報告並交 code-reviewer（推廣審查）。
6. **G7**：live parity 實作與測試；是否解凍 live 由使用者決定。

## 5. 通過、回滾與紀錄

- **通過**：G1–G6 全過（G3 若資料不足則只能「有條件通過」，需使用者明確接受限制）→ 成為 official 推論堆疊候選；先交 code-reviewer，再由使用者決定是否將 `rollout4_sampled.json` 指定為正式部署設定。程式庫預設 `shallow_search=False` 建議維持，改由部署/eval 明確傳入 config，避免破壞舊 baseline 再現性。
- **未通過**：維持 official `v49a_e2`、live 凍結、`shallow_search=False`；記錄失敗項目與原因，回到 plan 010 §8 分歧點（自打對弈訓練／live 回饋／檢討與組隊工具）或 Stage 2/3 研究。
- **不可事後改 gate**：seeds、margin、資料集、thresholds 於執行前寫入本文件與 WORKLOG；執行後只能往前修訂並保留原紀錄。

## 6. 風險與緩解

| 風險 | 嚴重度 | 緩解 | 回滾 |
|---|---|---|---|
| 同模型 self-play 高估增益 | 高 | G3 人類 replay＋多隊/archetype＋live 前 parity；報告限制 | 不升版、不解凍 live |
| confirmatory seeds 偶然失敗 | 中 | 兩個 fresh seeds、合併 CI、各 seed 分報 | 不升版 |
| 人類 OTS ≥1500 樣本不足 | 高 | 新抓並凍結 manifest；不足時只作 diagnostic | 不得宣稱通過 G3 |
| live request 合法性/parity bug | 高 | G7 allowed_by_slot/base_acts 測試、client health | 停用 live search、回純 BC |
| 延遲/timeout 在 live 發生 | 中 | 量 tactic/診斷狀態 p95/max、time_limit fallback、health 必報 | 降低 rollout_count（需新預註冊）或停用 |
| search 傷害特定戰術 | 中 | tactic matrix 27 分項、search_harm、rare 類別 | 不升版 |

## 7. 完成定義

- G0–G6 的數據與指令寫入 `docs/DIAGNOSTICS.md` 新節與 WORKLOG；G3 資料 manifest/sha256 與 replay_id 交集稽核有紀錄。
- 27 情境 tactic 分項、per-team/per-archetype、audit 分類、延遲分布、health 全部必報。
- code-reviewer 推廣審查 PASS；official/live 的最終變更由使用者決定，不自動升版。
- 若未通過，失敗原因與下一步選項寫入 WORKLOG，plan 010/011 狀態行更新。

- **補記（2026-12-24）**：使用者決議採用 `rollout4_sampled.json` 為 official OTS 部署設定（見 plan 011 狀態、`deploy/expectimax/search_configs/README.md`、`docs/DIAGNOSTICS.md` §7.62）；程式庫預設 `shallow_search=False` 保留，live ranked 仍凍結。

## 8. 執行結果（2026-12-24）

- **G1**：seeds 246810/135791 各 2,048 場 OTS，候選 `v49a_e2 + rollout4_sampled` vs 純 BC：
  - 246810：1,230-818-0，wr .6006，CI [.5792,.6216]；search calls 14,524、rollout_total 116,192、unfinished 0、timeouts 0、fallback 0/0/0、avg 267.1ms。
  - 135791：1,235-813-0，wr .6030，CI [.5817,.6240]；calls 13,786、rollout_total 110,288、unfinished 0、timeouts 0、fallback 0/0/0、avg 259.3ms。
  - **合併 2,465-1,631-0，wr .6018，95% CI [.5867,.6167]** → 主要指標通過。Per-archetype：balance .6661（n=1,728）、rain .5625（n=320）、sand .6680（n=256）、snow .6042（n=192）、sun .6719（n=128）、trick_room .5170（n=1,472；CI [.4915,.5424]）。
- **G2/G4**：tactic matrix OTS **20/27**（category：ally_immune 1/1、ally_sacrifice 2/2、ally_support 3/4、ally_trigger 5/7、fake_out 3/3、field_tempo 1/3、opponent_prediction 2/2、protect_switch 3/5；失敗 7 項清單見 `docs/DIAGNOSTICS.md` §7.61/§7.62）；`diag_candidate_recall` pure 20/any 21/search chosen 20、**search_harm 0**；search_health calls 27/searched 27、fallback 0、rollout_total 216、unfinished 8（全部 `last_respects`、30 回合 horizon 截斷，見 §9 B1 waiver）、timeouts 0。
- **G3**：`audit_search_human_replay.py` 在 OTS ≥1300 的 31 場（18 場 v5_fresh + 11 場 v4_hi + 2 場 raw 未入 npz；manifest `data/datasets/holdout_manifests/ots_search_human_plan011.json`）／215 decisions／683 slots 上：pure action .4231、search action **.4217**（−0.15pp）、target 兩者 **.5591**（0.00pp）、search_changed 3.37%、switch rate pure/search 6.88% 同、human 8.35%；protect rate pure .1654/search .1552/human .1713（−1.02pp）、ally-target pure .0161/search .0220/human .0073（無 >5pp 崩塌）；各 rating bucket 差異均在 2pp non-inferiority 內（1300–1329 action +0.48pp、1330–1499 −1.39pp、≥1500 0.00pp）。search health calls 430、fallback 0、rollout_total 3,440、unfinished 0、timeouts 0。樣本 31 場低於建議 50 場但 683 slots 高於 500 states，列為小樣本限制。
- **G5**：G1 audit pooled move 51,155／switch 405／none 5,060（slot 56,620）→ switch rate **0.72%** ≤15.78%；protect 6,768、guard 105、fake_out 2,721、ally_target 1,905、friendly_fire_dmg 529、foe_target 28,784（候選行為計數）；step_fail/step_retry **0/0**。Decision audit 以 G3 的 search_changed/action/target 分項與 tactic `search_harm=0` 覆蓋。
- **G6**：200 個 seed 31337 診斷狀態 mean 262.51ms/p50 256.84ms/p95 495.38ms/max 633.93ms；27 個 tactic 情境 mean 811.7ms/p50 736.98ms/p95 1,140.75ms/max 1,279.90ms（0 timeout）；G1 eval avg 259.3–267.1ms → 全部在 1–2 秒內，health timeout/fallback 0。**`rollout_unfinished` 例外**：27 個 tactic 情境為 8/216=3.70%（全數 `last_respects`，8 個 rollout 各跑滿 30 回合上限、steps 248=8×31；非步進錯誤），超過原門檻 ≤0.1%。正式 G1 4v4 0/226,480=0%、G3 0/3,440；使用者 2026-12-24 明示 waiver（不改預註冊門檻、不改 config），見 §9。
- **G7**：`ShallowSearcher.generate_candidates/choose_actions` 新增 `allowed_by_slot`、`allowed_team_indices`、`base_acts`、`mega_allowed_by_slot`；非 greedy 回退；非 value payoff 於任何 deadline timeout 回 `None` 並記 `rollout_timeouts`/`fallback_timeout`；`LiveAgent` 可由 `shallow_search_config` 建立 searcher；`play.py --shallow-search-config`（`_load_search_config`）與 `choose_move_choice` 以 plain actions 為 base、request 合法 class + brought team + Mega eligibility 過濾、驗證回傳候選（active slot 不得 NONE/非法 class）、重設 Mega/tera 後沿用既有 mega 選擇；live 任何 `rollout_timeouts` 增量或 `timed_out` 回 plain；client 以 `_safe_search_health` 安全取得 health、`BattleSession.make_record` 記 per-battle delta `search_health`、decision 記 `search_stats`/`search_error`。測試：`test_shallow_search.py` **17 OK**、`test_showdown_client.py` **33 OK**（含 exception/None/timeout/illegal fallback、request legality、CTS 不啟用、make_record delta/safe、play config loading）。
- **判定（2026-12-24）**：G1–G5/G7 通過；G6 延遲/health 通過，惟 tactic 量測集 `rollout_unfinished` 8/216=3.70% 超過原門檻，經使用者明示**接受 waiver**（全部 `last_respects` 30 回合 horizon cutoff；正式 G1 eval 0/226,480、G3 0/3,440；不改門檻/config）。使用者決議**採用 rollout4 為 official OTS 部署設定**：`v49a_e2.onnx` + `deploy/expectimax/search_configs/rollout4_sampled.json`（config sha256 `d8074d8e4e7d3242418756a98fe54b4ec7756291aa01cf11f4ea86172cfda9a1`），見 `deploy/expectimax/search_configs/README.md`、`deploy/README.md`、`deploy/showdown/README.md`。部署/eval 必須明確傳入 config；程式庫 `OnnxPolicy` 預設 `shallow_search=False` 保留以維持舊 baseline 再現性；official ONNX 仍為 `v49a_e2`；**live ranked 仍凍結，未經另行同意不送場**。G3 小樣本（31 場/683 slots）與 G6 tactic unfinished waiver 限制已記錄；不宣稱 Top-500 天梯強度。

## 9. code-reviewer 推廣審查與修正（2026-12-24）

- 初次審查判定 **FAIL**（代碼主路徑成立；阻斷 B1–B3、非阻斷 N1–N7）。修正如下：
  - **B1（G6）**：27 個 tactic 情境 `rollout_unfinished 8/216 = 3.70% > 0.1%`；診斷確認 8 次全在 `last_respects`，8 個 rollout 各跑滿 30 回合上限（steps 248=8×31），屬 horizon cutoff 非步進錯誤；正式 G1 eval 0/226,480=0%、G3 0/3,440。**不改預註冊門檻、不改 config；使用者明示接受 waiver（2026-12-24）**，保留此限制於 plan/DIAGNOSTICS/WORKLOG/README。
  - **B2（timeout）**：`_search` 對非 value payoff 任何 deadline 逾期（含 candidate 0 之後的 partial timeout）一律 `return None`、記 `rollout_timeouts`/`fallback_timeout`；live `choose_move_choice` 並偵測 `rollout_timeouts` 增量或 `timed_out`/fallback，將非 None 搜尋結果改回 plain actions（`timeout_fallback_plain`）。補 Stage 1 partial deadline 測試。
  - **B3（tests）**：補 `base_acts`、`allowed_team_indices`、`mega_allowed_by_slot`、non-greedy fallback、live exception/None/timeout/illegal candidate fallback、`make_record` per-battle delta/safe getter、`play._load_search_config` 測試；`test_shallow_search.py` **17 OK**、`test_showdown_client.py` **33 OK**。
  - **N1–N7**：live 傳 `allowed_team_indices=brought`＋`mega_allowed_by_slot`；`ShallowSearcher` 非 greedy 回退；candidate validation 拒絕 active slot NONE/非法 class/非法 switch；`client._safe_search_health` 對 mock/legacy agent 防呆；`search_health` 改為 per-battle delta；None fallback 記 `search_stats`/`search_error`；G3 script 補 protect/ally-target 並重跑（pure/search/human 如上）＋manifest `data/datasets/holdout_manifests/ots_search_human_plan011.json`；G3 來源拆解 31=18+11+2；G5 補 protect/guard/fake_out 分項；README 加註小樣本與 G6 waiver。follow-up 複審確認程式/測試 PASS，惟要求 WORKLOG 補記與 manifest key 驅動重現；已補 WORKLOG 條目、讓 `audit_search_human_replay.py` 接受 manifest 的 `audited_replay_ids`、新增 `data/scripts/test_audit_search_human_replay.py` 2 OK，並以 manifest 單獨驅動重跑 G3（31 場/215 decisions/683 slots 與完整版一致，僅 total_ms 不同）。
- **最終審查結果**：最後一次 code-reviewer 複審於 2026-12-24 判定 **PASS**（兩項剩餘阻斷 WORKLOG 條目與 G3 manifest/audit key 相容性均已確認解除，無新增阻斷；`check_worklog.py` PASS、manifest 31 IDs、`test_audit_search_human_replay.py` 2 OK、工作樹僅 `.opencode/opencode.json` 使用者修改）。相關 commits：`27255c3`（B1–B3/N1–N7 修正與 waiver 文件）、`78fb3ca`（WORKLOG hash 回填）。非阻斷備註：`_is_protect` 目前只計 `protect` 本身，未來可另開需求擴充 Protect-family。
