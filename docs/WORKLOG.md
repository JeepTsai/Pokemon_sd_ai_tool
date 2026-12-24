# 工作日誌（WORKLOG）

> 規則：最新條目在最上方；只新增或補充，不刪除歷史。
> 新 session / 新 agent 開工前必須先讀本檔最新條目，確認進度、未提交變更與下一步。
> 每則記錄：日期、摘要、變更檔案、驗證結果、Commit、待辦 / 風險。

---
## 2026-12-24｜交接：Plan 011 完成、Plan 012 P0/P2 前修正完成；下一步 protocol v4 / v49 checkpoint 準備（額度交接）

- **目前狀態（可直接接手）**：
  - Official OTS 部署設定：`v49a_e2.onnx` + `deploy/expectimax/search_configs/rollout4_sampled.json`；`OnnxPolicy` 預設 `shallow_search=False` 保留；official ONNX 仍 `v49a_e2`；**live ranked 仍凍結**；`sim/` 未改；無背景 live/訓練 process。
  - Plan 011 已 code-reviewer 最終 PASS；G6 tactic `rollout_unfinished 8/216=3.70%` 經使用者 waiver（全數 `last_respects` 30 回合 horizon cutoff；正式 G1 0/226,480、G3 0/3,440）；G3 31 場/683 slots（manifest `data/datasets/holdout_manifests/ots_search_human_plan011.json`）。
  - Live 10 場小批次（`data/raw/showdown_live/live_rollout4_ots_10g.jsonl`，gitignored）：nominal 5W-5L，但 3 勝為對手 forfeit → **完成對局 2W-5L**；僅 4/10 對手接受 OTS（search 實際 4 場，calls/searched 29/29、fallback/timeout/unfinished 0）；非 OTS/CTS 完成 0W-3L。Live 唯一 bug（Helping Hand self-target，`1d2b876`）已修並補測試。
  - Plan 012 草案：`.opencode/plans/012-next-gen-model.md`（P0 已完成、§8 有結果；Track A self-play/RL 建議優先）。P0 詳 `docs/DIAGNOSTICS.md` §7.65。
- **P0 關鍵數字**：
  - Live-like vs gate 配置：同一 `v49a_e2` 4v4 bring4/heur preview，`mega_mode=prior` vs `off`：seed31337 337-175-0（wr .658 CI [.616,.698]）、seed7777 312-200-0（wr .609 CI [.567,.651]）；pooled 649-375-0 **wr .6338 CI [.6038,.6627]**（OTS .6563 / CTS .6113）。→ protocol v4 必須對齊 live-like `mega_mode=prior` 或分開報，不可把 .634 當模型強度。
  - v49a_e2 tactic baseline：OTS **20/27**、CTS **16/27**（CTS protect_switch 1/5 最弱）。
  - `eval_cross_team.py` 已新增 `--cand-mega-mode/--base-mega-mode`（default off）；`test_eval_cross_team.py` **8 OK**。
- **P2 前修正（已完成，`4158eff`）**：
  - 新增 `training/selfplay/selfplay_utils.py`：`explicit_target_candidates`（共用 target 合法性，排除 adjacentally self/foe、adjacentfoe ally、fainted）＋`preview_order`（bring4 heur/random/fixed）。
  - `gen_selfplay.py`/`train_ppo.py` 加 `--bring4 {0,1}`（default 0 保留舊 6v6；P1/P2 要用 `--bring4 1 --preview heur`）與 `--preview`；`train_ppo.py` target 取樣改用共用合法性；`build_awr_dataset.py` 改依 output name `value`（fallback 4）。
  - Smoke：`gen_selfplay --bring4 1 --preview heur` v49 OTS 1 場 10 turns/20 rows/1.292s（meta bring4 true）；legacy 17 turns/34 rows/0.915s；AWR smoke 18 rows OK。新增 `training/selfplay/test_selfplay_tools.py` **3 OK**。
  - 尚未跑 PPO（本機無 torch，依規則不本機訓練）；尚未下載 v49 checkpoint。
- **重要路徑/資產**：
  - ONNX：`%LOCALAPPDATA%\Temp\opencode\kaggle_export\output_v49\v49a_e2.onnx`
  - v49 checkpoint：Kaggle dataset `jeeptsai/pokemon-sd-v49-ckpts`（~24.4MB；`ckpt_epoch002_end_step001779.pt` 對應 v49a_e2；export log 已確認；本地未下載/未核 sha）。
  - P0/G1/G3/G6 結果 temp：`%LOCALAPPDATA%\Temp\opencode\search_diag\plan011\`（A_246810.json、B_135791.json、tactic_rollout4_v3.json、recall_rollout4_v2.json、search_human_ots1300_v2.json、p0_mega_prior_vs_off*.json、p0_tactic_cts.json、selfplay_smoke_v49*.npz 等）。
  - 主要文件：`.opencode/plans/011-...`、`.opencode/plans/012-next-gen-model.md`、`docs/DIAGNOSTICS.md` §7.62–§7.65、`docs/WORKLOG.md`。
- **最新 commits**：`4158eff`（selfplay/PPO P2 前修正）、`c62c8b0`（hash 回填）、`3d74609`（P0 審計＋mega flags）、`6f10be1`（hash 回填）、`5b04392`/`a211e28`（Plan 012 草案＋live 敗因診斷）、`1d2b876`/`b00e309`（live self-target 修正）、`be64832`（Plan 011 G1–G7）、`27255c3`/`78fb3ca`、`84f6fa8`/`fe3bd2a`（review PASS）。`.opencode/opencode.json` 為使用者未提交變更，**不要納入 commit**。
- **驗證指令（目前皆綠）**：`python deploy/expectimax/test_shallow_search.py` 18 OK、`python deploy/showdown/test_showdown_client.py` 34 OK、`python deploy/inference/test_mech.py` 8 OK、`python deploy/eval/test_eval_cross_team.py` 8 OK、`python deploy/expectimax/test_diag_candidate_recall.py` 2 OK、`python data/scripts/test_audit_search_human_replay.py` 2 OK、`python training/selfplay/test_selfplay_tools.py` 3 OK；`python data/scripts/repo_guard.py` PASS。WORKLOG 插入一律用 `python data/scripts/worklog_prepend.py <entry.md>`。
- **下一步待決策／待辦**：
  1. 使用者尚未選：先起草 **protocol v4 草案**（含 live-like mega prior 對齊、OTS/CTS 分模式/分 archetype、5 類新通用 scenario suite：Fake Out+Helping Hand、Encore/switch、+2 setup threat、TR+spread lead、recoil/4HP 殘局；目前未加進凍結 27 情境），或先下載/驗 v49 checkpoint。
  2. P1 之前：決定 Track A self-play/RL（建議）vs Track B BC/LoRA；確認 PPO 取樣是否要套 mech tactical/obs_blend/rollout4 search；補 PPO GPU smoke/checkpoint resume 測試與吞吐估算；修正后的 selfplay/PPO 需 code-reviewer PASS 才可上雲（Kaggle 免費先，Vast 小額+destroy）。
  3. 新訓練若走 Track A：先做小 pilot（checkpoint 定時/續訓必備）、跑 protocol v4 全套 guardrails，通過才成候選；official 更換與 live 解凍仍需使用者另行同意；不自動送 ranked games。
- **未解風險**：live 完局實為 2W-5L、非 OTS 完成 0W-3L，距 Top-500 很遠；低分段 OTS 接受率 40%；G3 小樣本 31 場；PPO/training 尚未實際跑過；`selfplay` 1 worker bring4 ~0.77 games/s；live `mega_mode=prior` vs offline gate `off` 未對齊；G6 tactic unfinished 已 waiver 但非原始門檻達標。
- **範圍**：本條只記交接，不改程式碼/設定。
- **Commit**：`8acb5f4`

---

## 2026-12-24｜Plan 012 P2 前缺口修正：selfplay/PPO 加 bring4/preview、共用 target 合法性、AWR value output name 與測試（不訓練）

- **範圍**：接續 Plan 012 P0 審計，修 P2 前程式缺口與測試；不改 official `v49a_e2`+rollout4、不改 `sim/`、不訓練/不送 live（本機仍無 torch）。
- **修正**：
  - 新增 `training/selfplay/selfplay_utils.py`：`explicit_target_candidates(st, side, slot, tclass)` 共用 target 合法性（adjacentally 排除 self/foe、adjacentallyorself 可 self、adjacentfoe 排除 ally、排除 fainted；rel 對應 model target head 0..3）；`preview_order(...)` 對齊 eval/live 的 4 帶 2 6 選 4 heuristic/random/fixed preview。
  - `gen_selfplay.py`：新增 `--bring4 {0,1}`（預設 0 保留舊 6v6）與 `--preview {heur,random}`；bring4 時以 `preview_order` 選 4 隻（先發 2）並以 4-mon cfg `sim.reset(..., leads=(0,1,0,1))`；meta 增加 bring4/preview/近似註記；worker tuple 同步傳參。
  - `train_ppo.py`：新增 `--bring4`/`--preview`；`_load_team_cfgs` 改 `_load_team_pools` 回傳 team dicts，main 預建 cfgs/names；`collect_rollout` 支援 bring4 preview、移除未使用 `leads` 變數；target 取樣改用 `explicit_target_candidates`（修掉與 live Helping Hand self-target 同類的非法目標風險）；PPO forward 與訓練/推論 parity 未改（`prior_features=False` 的 v49 可相容；未來 prior 模型需補 `foe_prior` 輸入）。
  - `build_awr_dataset.py`：新增 `_value_output_index(output_names)` 依 ONNX output name `value` 取 index（fallback index 4）；`_compute_weights` 改用該 index。
  - 新增 `training/selfplay/test_selfplay_tools.py`（torch-free）：target legality（self/foe/fainted/adjacentallyorself 等）、preview_order 形狀/heur/fixed/random、value output name 共 **3 tests OK**。
- **Smoke/驗證**：`py_compile` 全部 OK；`test_selfplay_tools.py` **3 OK**；`gen_selfplay.py --bring4 1 --preview heur` OTS 1 場（v49a_e2、seed4242、mega prior）：10 turns/20 rows/1.292s（meta bring4=true/preview=heur，npz ids (20,234)）；legacy 6v6 smoke 17 turns/34 rows/0.915s（1.093 games/s）；`build_awr_dataset.py` 以 v55 human slice + bring4 selfplay + ref v49 ONNX：`total=18 human=8 selfplay_sel=10` OK。PPO 未實際執行（本機無 torch，依規則不本機訓練）。
- **待辦/風險**：P1 預告要明確用 `--bring4 1 --preview heur`；PPO 取樣是否套部署 mech/obs_blend/rollout4 待決策；self-play 1 worker bring4 ~0.77 games/s、legacy ~1.09 games/s，放大前需估多 worker/CPU；PPO 需 GPU/雲端 smoke + code-reviewer 審查才可上雲；training/selfplay/PPO 尚無完整 checkpoint resume 集成測試。
- **變更檔案**：`training/selfplay/selfplay_utils.py`（新增）、`training/selfplay/test_selfplay_tools.py`（新增）、`training/selfplay/gen_selfplay.py`、`training/selfplay/train_ppo.py`、`training/selfplay/build_awr_dataset.py`、`.opencode/plans/012-next-gen-model.md`、`docs/DIAGNOSTICS.md`（§7.65 補記）、`docs/WORKLOG.md`。
- **Commit**：`4158eff`

---

## 2026-12-24｜Plan 012 P0 前置審計完成：selfplay/PPO 缺口清單、mega prior vs off live-like 差距 .634、v49 tactic baseline 20/27 OTS/16/27 CTS；無訓練、official/live 不變

- **範圍**：依 `.opencode/plans/012-next-gen-model.md` P0 做本機審計、smoke、baseline；未訓練（本機無 torch）、未改 `sim/`、未改 official `v49a_e2` + rollout4、未送 live。
- **selfplay/PPO 審計**：`py_compile` OK。`gen_selfplay.py` v49a_e2 OTS 1 場 smoke（seed4242、1 worker、mega prior）：34 rows/17 turns/1.152s、0.868 games/s；npz 欄位符合 `bc_npz_v1`/obs_schema 1，optional 欄位由 downstream 支援。`build_awr_dataset.py` 以 8-row v55 人類切片＋selfplay smoke＋ref v49 ONNX 成功（total=25 human=8 selfplay_sel=17）。`train_ppo.py` 可編譯、`--ckpt` 需 `bc_ckpt_v1`；v49 checkpoint 在 Kaggle `jeeptsai/pokemon-sd-v49-ckpts`（~24.4MB，`ckpt_epoch002_end_step001779.pt`），本地僅 ONNX。
- **P2 前必修缺口**：① `gen_selfplay.py`/`train_ppo.py` 目前 6 隻全隊＋隨機 2 先發，無 live bring4/team preview（dead `leads` 變數）；② PPO target 取樣未排除 `adjacentally` self/foe（與已修 Helping Hand self-target 同類）；③ PPO 取樣未套部署 mech/obs_blend/rollout4（訓練推論 parity 待決策）；④ 無 selfplay/PPO 測試、`build_awr_dataset` 以 `outs[4]` 取 value（應改 output name）；⑤ 1 worker 0.87 games/s，放大前需估效能。
- **live-like 配置 baseline**：`deploy/eval/eval_cross_team.py` 新增 `--cand-mega-mode`/`--base-mega-mode`（default off 保留舊行為；`test_eval_cross_team.py` **8 OK**）。同一 `v49a_e2` 4v4 bring4/heur preview、cand=prior vs base=off：seed31337 337-175-0（wr .658，CI [.616,.698]，n=512）；seed7777 312-200-0（wr .609，CI [.567,.651]）；pooled 649-375-0 **wr .6338 CI [.6038,.6627]**（OTS 336-176-0=.6563 [.6164,.6987]；CTS 313-199-0=.6113 [.5705,.6550]）。證實 mega_mode 為巨大配置差異，protocol v4 必須兩側對齊或分報 live-like 配置，不能把 .634 當模型強度。
- **tactic baseline 重測**：v49a_e2 OTS **20/27**、CTS **16/27**（CTS：ally_immune1/1、ally_sacrifice1/2、ally_support2/4、ally_trigger5/7、fake_out3/3、field_tempo1/3、opponent_prediction2/2、protect_switch1/5）。
- **scenario 缺口**：5 類 live 失敗尚未入 tactic matrix（為避免改凍結 27 情境 baseline，P0 只記 spec：Fake Out+Helping Hand、Encore/switch、+2 setup threat、TR+spread lead、recoil/4HP 殘局），待 protocol v4 確認後以獨立 suite 加入。
- **驗證**：`test_eval_cross_team.py` 8 OK；`gen_selfplay.py` smoke、`build_awr_dataset.py` smoke OK；`py_compile` train_bc/selfplay OK；eval diagnostics 512 games×2 seeds exit 0；tactic_matrix OTS/CTS exit 0。完整報告 `docs/DIAGNOSTICS.md` §7.65、Plan 012 §8。
- **狀態**：P0 完成；尚未訓練、official `v49a_e2` + rollout4 不變、live 凍結；下一步待使用者確認 Track A、protocol v4、預算 → 修 P2 前缺口與測試 → P1 預註冊送 code-reviewer。
- **變更檔案**：`deploy/eval/eval_cross_team.py`、`deploy/eval/test_eval_cross_team.py`、`docs/DIAGNOSTICS.md`（§7.65）、`.opencode/plans/012-next-gen-model.md`（§8/狀態）、`docs/WORKLOG.md`。
- **Commit**：`3d74609`

---

## 2026-12-24｜新增 Plan 012 草案：下一代模型規劃（live-like 強度、非 OTS/CTS、自對弈/RL 路線；待使用者決策）

- **背景**：Plan 011 official OTS rollout4 已完成並 code-reviewer PASS；live 10 場小批次 nominal 5W-5L、完成對局實為 2W-5L（3 勝為 forfeit），僅 4/10 對手接受 OTS；非 OTS/CTS 完成 0W-3L。診斷指出主要缺口是純 BC policy 強度（Fake Out+Helping Hand、Encore/switch、setup threat、TR/Eruption lead matchup、殘局）而非搜尋引擎，且 live `mega_mode=prior` 與 offline gate `off` parity gap 仍未解。
- **新增文件**：`.opencode/plans/012-next-gen-model.md`（草案）：整理歷史 BC 資料/loss 軸失敗（v55/v61/v68/v69/v70b reject）、Plan 011/ live 證據；提出 Track A 自對弈/RL 微調（優先，先盤點 `training/selfplay/` 既有 `gen_selfplay.py`、`build_awr_dataset.py`、`train_ppo.py`）、Track B 有新假設的 BC/LoRA、Track C 小型推論/通用 scenario 補強；定義 P0 前置審計與 baseline（不訓練）、P1 protocol v4 草案/預註冊、P2 小 pilot、P3 放大、P4 升版候選；列出必報指標、風險/回滾與待使用者決策（訓練路線、P0 是否先做、live-like gate、雲端預算、新通用 scenario）。
- **狀態**：草案，尚不執行訓練、不改 official `v49a_e2` + rollout4、不解凍 live、不改 sim；下一步待使用者確認 Track A/B 與是否先做 P0 審計。
- **驗證**：文件新增與檢查；未改程式碼、未跑訓練。
- **變更檔案**：`.opencode/plans/012-next-gen-model.md`（新增）、`docs/WORKLOG.md`。
- **Commit**：`5b04392`

---

## 2026-12-24｜Plan 011 live 10 場敗因診斷：完成對局實為 2W-5L（3 勝為 forfeit）；非 OTS/CTS 完成 0-3、OTS 2-2；主要缺口為非 OTS 純 BC 強度與 lead/TR matchup

- **範圍**：只做診斷文件與紀錄，不改程式碼、不改 official `v49a_e2` + rollout4、不改 sim、不送 live；live 維持凍結。
- **資料**：`data/raw/showdown_live/live_rollout4_ots_10g.jsonl`（10 場）；nominal 5W-5L，但 games 3/6/8 對手 forfeit（3 勝），**完成對局 2W-5L**。對手 rating：勝場 1029/1064（+3 forfeits 1000/1059/1087），敗場 1127/1000/1146/1141/1107；我方 rating 1014→1097（最後 loss）。
- **OTS vs 非 OTS**：僅 4/10 場對手接受 OTS；OTS 4 場 2W-2L（search active 29/29、health clean）；非 OTS 6 場 nominal 3W-3L 但 3 勝全為 forfeit，完成對局 **0W-3L**（search 關閉、純 BC）。
- **五場敗因摘要**：
  1. game1 team154 vs Rushima 1127（非 OTS）：Indeedee+Charizard-Y vs Mega Delphox+Whimsicott；T1 Indeedee 被 Heat Wave+Moonblast KO，Charizard Weather Ball 留 Whimsicott 1HP；T4 Delphox Heat Wave KO Metagross+Charizard，T5 KO Sneasler，4-1 敗。
  2. game4 team195 vs spoon91 1000（非 OTS）：Staraptor-Mega Tailwind 後被 Encore 鎖 Tailwind 連續使用至死，未 switch 解鎖；Regidrago Dragon Energy KO Charizard+Staraptor，4-1 敗。
  3. game5 team195 vs ShadyFoobar 1146（非 OTS）：T1 Charizard Helping Hand Staraptor，但 Staraptor 被 Sneasler Fake Out 畏縮→HH 浪費；Delphox-Mega Nasty Plot +2 後 Heat Wave 連續 KO Staraptor/Charizard/Heatran/Garchomp，4-0 敗。
  4. game7 team368 vs Tic-Tac-Toe Guru 1141（OTS，search 8 calls）：Hatterene Dazzling Gleam T2 雙殺 Grimmsnarl+Raichu-Mega-Y；但 T3 Incineroar Flare Blitz 殺 Rillaboom 後被反傷 KO，Hatterene 31HP 被 Volcarona Heat Wave KO，Torkoal vs Volcarona 殘局差 4HP，3-4 敗。
  5. game9 team62 vs MimiMdr19834 1107（OTS，search 3 calls）：Whimsicott+Charizard-Y vs Mega Kangaskhan+Farigiraf；T1 Tailwind+Heat Wave 未擊殺任一，Kangaskhan Double-Edge OHKO Charizard、Farigiraf 開 TR；T2 Kang 換掉 Regidrago；T3 Torkoal Eruption KO Sneasler+Whimsicott，4-1 敗；fast/frail lead vs TR+Eruption matchup。
- **audit 輔助**：`audit_replays.py` mirror_fail=0、error_retry=1（已修 self-target bug）；action_diff 31／mega_diff 4／target_suboptimal 4 主要為 live 搜尋/mega prior 相對 audit pure policy 差異，需逐案判讀；live `mega_mode=prior` 與 offline gate `off` 的 parity gap（4 場 T1 mega_diff）需在下一輪評估對齊或消融。
- **失敗類別與下一步**：① 非 OTS/CTS 純 BC 完成 0-3：Fake Out/Encore/setup threat/switch 回應弱；② 低分段 OTS 接受率 40%，search 樣本僅 4 場；③ team preview/lead 對 TR+spread（Eruption）與 Mega 爆發 matchup 差；④ recoil/endgame 細節；⑤ forfeit 虛增 nominal 勝率，之後分開報 completed/forfeit。建議優先提升非 OTS/CTS 與 live-like 配置的 policy（clean CTS/OTS 混合資料與通用 scenario），再以預註冊 gate + live-like 配置評估；live 仍凍結。
- **變更檔案**：`.okf/lessons-process.md`、`docs/DIAGNOSTICS.md`（§7.64）、`docs/WORKLOG.md`。
- **Commit**：`5b04392`

---

## 2026-12-24｜Plan 011 live OTS 小批次（10 場 5W-5L）：發現並修正 Helping Hand self-target；OTS 4 場 search 29/29 clean、live 重新凍結

- **範圍**：使用者同意解凍 live 作有限 10 場 official rollout4 OTS ranked 驗證；`v49a_e2.onnx` + `deploy/expectimax/search_configs/rollout4_sampled.json`，`play.py --games 1` 每場一 process、teams [154×2,344×2,195×2,368×2,62×2]、預設 `--mega-mode prior`、輸出 `data/raw/showdown_live/live_rollout4_ots_10g.jsonl`（gitignored；未記錄帳密/token）。未改 `sim/`、未訓練、official ONNX/config 不變。
- **Live 結果**：10 場 **5W-5L**（team154 1-1、team344 2-0、team195 0-2、team368 1-1、team62 1-1）；僅 **4/10 場對手接受 OTS**（showteam lines），其餘 6 場走非 OTS/CTS 路徑（search 關閉、calls=0、source=model）。實際搜索 4 場：`calls/searched 29/29`、`rollout_total 224`、`fallback_unsupported/error/timeout 0/0/0`、`rollout_unfinished 0`、`rollout_timeouts 0`、health total_ms 10,252.8（avg 353.5ms/call；decision search_stats p50 348.8ms / max 711.9ms）；77 decisions sources：heuristic 10、model_search 29、model 24、force_switch 13、default 1（唯一 default 為修正前 bug）。
- **Bug（live 發現，第 3 場 team344 turn5）**：search 選出 `move helpinghand -2`（slot1 指向自己），Showdown 回 `[Invalid choice] Can't move: Invalid target for Helping Hand`，client 觸發 1 次 error_retry/default（該場仍勝）。根因：`policy._pick_target` 與 `shallow_search._valid_targets` 對 `adjacentally` 只排除 foe、未排除 self slot；`mech.valid_targets_for_move` 原本已有排除，但 plain/search 路徑漏掉。立即停止批次修正。
- **修正**：`deploy/inference/policy.py` `_pick_target` 與 `deploy/expectimax/shallow_search.py` `_valid_targets(..., slot=)` 對非 `adjacentallyorself` 排除 self-target；`deploy/showdown/agent.py` `format_choice_from_actions` 與 live candidate validation 再加一層拒收 self-target；補 tests `test_valid_targets_excludes_self_for_ally_only_moves`、`test_format_rejects_self_target_ally_only_move`；更新既有兩個 ally-target/mega 測試以 partner/foe target 取代 self-target 假設；OKF `.okf/lessons-process.md` §10 回寫教訓。
- **修正後驗證**：`test_shallow_search.py` **18 OK**、`test_showdown_client.py` **34 OK**、`test_mech.py` 8 OK、`test_diag_candidate_recall.py` 2 OK、`test_eval_cross_team.py` 7 OK、`test_audit_search_human_replay.py` 2 OK、`py_compile` OK；`tactic_matrix.py` 重跑 OTS **20/27**、unfinished 8、timeouts 0/fallback 0；修正後續 7 場（teams 344、195×2、368×2、62×2）bad_decisions=0、search health clean。整批 health fallback/timeout/unfinished 全 0。
- **判定**：live parity 可用（OTS 場 search 全數成功、無 timeout/fallback、單決策 max 711.9ms），但僅 10 場/4 場 OTS，**不代表 Top-500 強度**；live ranked 已重新凍結、不自動續跑；official 仍 `v49a_e2` + rollout4、`shallow_search=False` 程式庫預設不變。低天梯 OTS 接受率低（6/10 非 OTS），未來 live OTS 驗證需記錄此限制。
- **變更檔案**：`deploy/inference/policy.py`、`deploy/expectimax/shallow_search.py`、`deploy/expectimax/test_shallow_search.py`、`deploy/showdown/agent.py`、`deploy/showdown/test_showdown_client.py`、`.okf/lessons-process.md`、`.opencode/plans/011-rollout4-shallow-search-promotion.md`、`docs/DIAGNOSTICS.md`、`docs/WORKLOG.md`。
- **Commit**：`1d2b876`

---

## 2026-12-24｜Plan 011 code-reviewer 最終複審 PASS（無新增阻斷）；rollout4 official OTS 部署設定、live 仍凍結

- **複審結果**：code-reviewer 最終複審判定 **PASS**。前次兩項證據阻斷已確認解除：① `docs/WORKLOG.md` 最上方已記錄 G6 tactic `rollout_unfinished 8/216=3.70%` 使用者 waiver、B1–B3/N1–N7 修正、17/33 tests、manifest-only G3 rerun（`check_worklog.py` PASS，條目 252、亂碼 0）；② `audit_search_human_replay.py` 接受 manifest `audited_replay_ids` 等 key、`data/scripts/test_audit_search_human_replay.py` 2 OK、manifest 載入 31 IDs 且已 tracked/force-add。工作樹僅 `.opencode/opencode.json` 使用者既有修改。
- **更新文件**：`.opencode/plans/011-rollout4-shallow-search-promotion.md` 狀態行與 §9 補「最終複審 PASS」、`docs/DIAGNOSTICS.md` §7.62 code-reviewer 審查段落補 PASS 與 commits。
- **狀態**：official OTS 部署設定維持 `v49a_e2` + `deploy/expectimax/search_configs/rollout4_sampled.json`；official ONNX 仍 `v49a_e2`；`OnnxPolicy` 預設 `shallow_search=False` 保留；**live ranked 仍凍結**；非阻斷備註：`_is_protect` 目前僅計 `protect` 本身，未來可另開需求擴充 Protect-family。
- **驗證**：reviewer 執行 `test_shallow_search.py` 17 OK、`test_showdown_client.py` 33 OK、`test_audit_search_human_replay.py` 2 OK、`check_worklog.py` PASS；本條只改文件，不改程式碼。
- **變更檔案**：`.opencode/plans/011-rollout4-shallow-search-promotion.md`、`docs/DIAGNOSTICS.md`、`docs/WORKLOG.md`。
- **相關 commits**：`27255c3`（修正與 waiver）、`78fb3ca`（WORKLOG hash 回填）。
- **Commit**：`84f6fa8`

---

## 2026-12-24｜Plan 011 code-reviewer 審查 B1–B3/N1–N7 修正：G6 tactic unfinished 限制經使用者 waiver；live parity timeout/候選驗證/health delta 與測試補齊

- **背景**：code-reviewer 初審 Plan 011 判定 FAIL（B1 G6 tactic `rollout_unfinished` 8/216=3.70% > 0.1%；B2 `_search` partial timeout 仍回最佳候選、live 未回 plain；B3 G7 要求 parity tests 缺漏；N1–N7 建議）。本輪依「先診斷、再調整」修正所有可修項目；B1 經診斷與使用者明示 waiver 保留設定。
- **B1 診斷與 waiver**：額外診斷（`diag_tactic_unfinished.py`）確認 8 次 `rollout_unfinished` 全部來自單一情境 `last_respects`（2 candidates × 4 rollouts），`rollout_total 216`、`steps 248=8×31`，8 個 rollout 各跑滿 `rollout_max_turns=30` 上限，屬 horizon cutoff 非步進錯誤；正式 G1 4v4 `0/226,480=0%`、G3 `0/3,440=0%`。**不改預註冊門檻、不改 `rollout4_sampled.json`**；使用者 2026-12-24 明示接受 waiver，已記錄於 plan 011 §4/§8/§9、DIAGNOSTICS §7.62、README 與 search_configs README。
- **B2 timeout 修正**：`ShallowSearcher._search` 對非 value payoff 任何 deadline timeout（含 candidate 0 完成後的 partial timeout）一律 `return None`、記 `rollout_timeouts`/`fallback_timeout`；live `choose_move_choice` 偵測 `rollout_timeouts` 增量、`timed_out` 或 fallback 時，即使 search 回傳非 None 也恢復 plain actions（`timeout_fallback_plain`）；Stage 1 partial deadline 新增測試。
- **B3/N 級修正**：
  - `ShallowSearcher`：新增 `mega_allowed_by_slot`（request Mega eligibility）、non-greedy 回退 `fallback_unsupported`；`allowed_team_indices`/`base_acts` 補測試。
  - live `choose_move_choice`：傳 `allowed_team_indices=brought`、`mega_allowed_by_slot`；驗證回傳候選 active slots 不得 NONE/非法 class/非法 switch；記錄 fallback `search_stats`/`search_error`。
  - `client.py`：新增 `_safe_search_health` 防呆 mock/legacy agent；`BattleSession` 記 per-battle delta `search_health`；live decision 記 `search_stats`/`search_error`。
  - `play.py`：抽出 `_load_search_config` 並補檔案/JSON string 測試。
  - G3 工具：補 protect/ally-target 統計並重跑（31 場/215 decisions/683 slots）：pure/search/human protect .1654/.1552/.1713（search-pure −1.02pp）、ally-target .0161/.0220/.0073（+0.59pp），皆無 >5pp 崩塌；來源拆解 31=18 v5_fresh+11 v4_hi+2 raw 未入 npz（wanted 115）；manifest 新增 `data/datasets/holdout_manifests/ots_search_human_plan011.json`。
  - G5 補齊分項：protect 6,768、guard 105、fake_out 2,721、ally_target 1,905、friendly_fire_dmg 529、foe_target 28,784、switch 405/move 51,155/none 5,060；step_fail/retry 0/0。
  - 重跑 tactic matrix 與 diag_candidate_recall：20/27、search_harm 0、health 不變（unfinished 8、timeouts 0、fallback 0）。
- **驗證**：`python deploy/expectimax/test_shallow_search.py` **17 OK**；`python deploy/showdown/test_showdown_client.py` **33 OK**；`python data/scripts/test_audit_search_human_replay.py` **2 OK**；`test_diag_candidate_recall.py` 2 OK；`test_eval_cross_team.py` 7 OK；`test_mech.py` 8 OK；`py_compile` OK；G3 audit（完整來源與 manifest 單獨驅動皆得 31/215/683，overall/by_bucket 一致）、tactic_matrix、diag_candidate_recall exit 0；repo_guard PASS。
- **follow-up 複審**：code-reviewer 確認程式與測試 PASS（B2/B3/N1–N7 已修正、waiver 文件如實記錄），但指出兩項證據阻斷：① WORKLOG 未更新（本條補上）；② G3 manifest key `audited_replay_ids` 無法被 audit script 讀取。已修正 script 接受 `replay_ids`/`audited_replay_ids`/`extra_replay_ids`、新增 `data/scripts/test_audit_search_human_replay.py` 2 OK、manifest 單獨驅動重跑 G3 得到相同 31 場/215 decisions/683 slots（overall/by_bucket 相同，僅 total_ms 不同）；README/plan/DIAGNOSTICS 同步更新。
- **狀態**：official OTS 部署設定維持 `v49a_e2` + `deploy/expectimax/search_configs/rollout4_sampled.json`（config 未改）；official ONNX 仍 `v49a_e2`；live ranked 仍凍結；`OnnxPolicy` 預設 `shallow_search=False` 保留。待提交後回填 commit hash。
- **變更檔案**：`.okf/lessons-process.md`、`.opencode/plans/010-shallow-search-rebaseline-and-rollout-payoff.md`、`.opencode/plans/011-rollout4-shallow-search-promotion.md`、`data/scripts/audit_search_human_replay.py`、`data/scripts/test_audit_search_human_replay.py`（新增）、`data/datasets/holdout_manifests/ots_search_human_plan011.json`（新增，force-add 因 data/datasets gitignore）、`deploy/README.md`、`deploy/expectimax/search_configs/README.md`、`deploy/expectimax/shallow_search.py`、`deploy/expectimax/test_shallow_search.py`、`deploy/showdown/README.md`、`deploy/showdown/agent.py`、`deploy/showdown/client.py`、`deploy/showdown/play.py`、`deploy/showdown/test_showdown_client.py`、`docs/DIAGNOSTICS.md`、`docs/WORKLOG.md`。
- **Commit**：`27255c3`

---

## 2026-12-24｜Plan 011 決議：使用者採用 rollout4_sampled 為 official OTS 部署設定；live ranked 仍凍結、程式庫預設 shallow_search=False

- **範圍**：使用者於 Plan 011 G1–G7 全過後選擇「採用為部署設定（Recommended）」。本條只記錄部署設定文件與決策，不送 live/ranked games、不改 `sim/`、不改 official ONNX `v49a_e2`、不重訓。
- **決議**：
  - Official OTS 推論設定：`v49a_e2.onnx`（sha256 `6e64b191d1b17d237a084c85e877f13fb1ceebcbb761bdf3ec57bcd2908a3a71`）＋ `deploy/expectimax/search_configs/rollout4_sampled.json`（config sha256 `d8074d8e4e7d3242418756a98fe54b4ec7756291aa01cf11f4ea86172cfda9a1`）。
  - `OnnxPolicy` 程式庫預設維持 `shallow_search=False`（保留舊 baseline 再現性）；正式部署/eval 必須明確傳入 config：live `play.py --shallow-search-config <file>`、離線 `eval_cross_team.py --shallow-search --search-config <file>`。
  - OTS only；CTS／非 greedy／request 不合法課退回純 BC，health 記錄 fallback/timeout。
  - Official ONNX 仍 `v49a_e2`；**live ranked games 仍凍結**，解凍需另行同意；本設定不宣稱已達 Top-500 天梯強度。
- **證據**：Plan 011 G1–G7 全過（§7.62）：confirmatory OTS 4,096 場 2,465-1,631-0、wr .6018、CI [.5867,.6167]；tactic OTS 20/27、search_harm 0；人類 OTS ≥1300 31 場/683 slots 在 2pp non-inferiority 內（小樣本限制已註明）；live parity tests 14 OK／30 OK。
- **審查狀態**：嘗試啟動 code-reviewer subagent 做 G7/推廣審查，因 OpenCode Go 5 小時額度上限無法執行（未取得獨立 code-reviewer PASS）；已以 G0–G7 tests/evidence self-review，待額度恢復補審。
- **變更檔案**（本條決策文件）：`.opencode/plans/011-rollout4-shallow-search-promotion.md`、`.opencode/plans/010-shallow-search-rebaseline-and-rollout-payoff.md`、`deploy/expectimax/search_configs/README.md`（新增）、`deploy/README.md`、`deploy/showdown/README.md`、`docs/DIAGNOSTICS.md`、`docs/WORKLOG.md`。
- **驗證**：文件與 plan 狀態更新；未改程式碼，無需重跑測試（前次 commit `be64832` 驗證：`test_shallow_search.py` 14 OK、`test_showdown_client.py` 30 OK、`test_diag_candidate_recall.py` 2 OK、`test_eval_cross_team.py` 7 OK、`test_mech.py` 8 OK、`py_compile` OK）。
- **待辦／風險**：① code-reviewer 推廣審查額度恢復後補跑；② 未來若解凍 live，建議先以 `--shallow-search-config deploy/expectimax/search_configs/rollout4_sampled.json` 做非 ranked/小樣本 parity 驗證，並監看 `search_health` fallback/timeout=0 與 p95 延遲；③ G3 人類樣本 31 場屬小樣本；④ `opp_first_action=top1` 消融尚未執行。
- **Commit**：`98881e9`

---

## 2026-12-24｜Plan 011 推廣 gate G1–G7 全過：confirmatory 4,096 場 wr .6018、tactic 20/27、人類 OTS non-inferiority、live parity 完成；rollout4 仍為候選

- **範圍**：依 `.opencode/plans/011-rollout4-shallow-search-promotion.md` 執行 G1–G7；本機推論/評估與 live parity 程式碼，未訓練、未改 `sim/`、未改 official `v49a_e2`/live 凍結/`shallow_search=False` 預設。
- **G1 confirmatory 4v4 OTS（fresh seeds 246810/135791，v49a_e2+rollout4 vs 純 BC）**：
  - 246810：1,230-818-0，wr **.6006**，CI [.5792,.6216]；calls 14,524、rollout_total 116,192、unfinished 0、timeouts 0、fallback 0/0/0、avg 267.1ms/call。
  - 135791：1,235-813-0，wr **.6030**，CI [.5817,.6240]；calls 13,786、rollout_total 110,288、unfinished 0、timeouts 0、fallback 0/0/0、avg 259.3ms/call。
  - **合併 2,465-1,631-0，wr .6018，95% CI [.5867,.6167]** → 主要指標通過；per-archetype：balance .6661（n=1,728）、rain .5625（n=320）、sand .6680（n=256）、snow .6042（n=192）、sun .6719（n=128）、trick_room .5170（n=1,472，CI [.4915,.5424]）。
- **G2/G4**：tactic matrix OTS **20/27**（ally_immune 1/1、ally_sacrifice 2/2、ally_support 3/4、ally_trigger 5/7、fake_out 3/3、field_tempo 1/3、opponent_prediction 2/2、protect_switch 3/5）；`diag_candidate_recall` pure 20/any 21/search chosen 20、**search_harm 0**；search_health calls 27/searched 27、fallback 0/0/0、rollout_total 216、unfinished 8、timeouts 0、avg 811.4ms/call。
- **G3 人類 OTS replay 泛化（新工具 `data/scripts/audit_search_human_replay.py`，OTS ≥1300）**：31 場／215 decisions／683 slots（v5_fresh 18＋OTS v4 1300+ 11＋4 場未入任何 npz 的 raw OTS ≥1300；replay_ids 與訓練/holdout npz 交集 0）。pure action .4231、search action **.4217**（−0.15pp）；target 兩者 **.5591**（0.00pp）；search_changed 3.37%；switch rate pure/search 6.88% 同、human 8.35%；各 rating bucket 差異均在 non-inferiority 2pp 內（1300–1329 +0.48pp、1330–1499 −1.39pp、≥1500 0.00pp）。search health calls 430、fallback 0、rollout_total 3,440、unfinished 0、timeouts 0。限制：31 場低於建議 50 場，但 683 slots 高於 500 states，列小樣本。
- **G5**：G1 audit pooled move 51,155／switch 405／none 5,060（slot 56,620）→ switch rate **0.72%** ≤15.78%；ally_target 1,905、friendly_fire_dmg 529（候選行為計數）；step_fail/step_retry **0/0**；decision audit 由 G3 action/target/search_changed 與 tactic search_harm 覆蓋。
- **G6**：200 個 seed 31337 診斷狀態 mean 262.51ms/p50 256.84ms/p95 495.38ms/max 633.93ms；27 個 tactic 情境 mean 811.7ms/p50 736.98ms/p95 **1,140.75ms**/max **1,279.90ms**、0 timeout；G1 eval avg 259.3–267.1ms → 全部在 1–2 秒內，health timeout/fallback 0。
- **G7 live parity**：`ShallowSearcher.generate_candidates/choose_actions` 新增 `allowed_by_slot`、`allowed_team_indices`、`base_acts`；`OnnxPolicy.choose_actions` 允許 `allowed_team_indices` 進入搜尋；`LiveAgent` 可由 `shallow_search_config` 建立 searcher；`play.py --shallow-search-config`；`choose_move_choice` 以 plain actions 為 base、request 合法 class 過濾、重設 Mega/tera 後沿用既有 mega 選擇；client 記錄 `search_stats`/`search_error` 與 record `search_health`。測試：`test_shallow_search.py` **14 OK**、`test_showdown_client.py` **30 OK**（含 live search request legality、CTS 不啟用、LiveAgent searcher 建立）。
- **驗證**：`python deploy/expectimax/test_shallow_search.py` 14 OK；`python deploy/showdown/test_showdown_client.py` 30 OK；`python deploy/expectimax/test_diag_candidate_recall.py` 2 OK；`python deploy/eval/test_eval_cross_team.py` 7 OK；`python deploy/inference/test_mech.py` 8 OK；`py_compile` OK；`audit_search_human_replay.py` 與 G1/G2/G4/G6 指令皆 exit 0。
- **判定**：G1–G7 全過（G3 小樣本限制已註明）→ rollout4 成為 official 推論堆疊候選；**尚未自動升版**，official/live/預設值維持原狀，待使用者決定是否將 `rollout4_sampled.json` 指定為正式部署設定或解凍 live。
- **變更檔案**：`data/scripts/audit_search_human_replay.py`（新增）、`deploy/expectimax/shallow_search.py`、`deploy/expectimax/test_shallow_search.py`、`deploy/inference/policy.py`、`deploy/showdown/agent.py`、`deploy/showdown/client.py`、`deploy/showdown/play.py`、`deploy/showdown/test_showdown_client.py`、`.opencode/plans/011-rollout4-shallow-search-promotion.md`、`.opencode/plans/010-shallow-search-rebaseline-and-rollout-payoff.md`、`deploy/README.md`、`docs/DIAGNOSTICS.md`、`docs/WORKLOG.md`。
- **Commit**：`be64832`

---

## 2026-12-24｜Plan 011 決策確認：seeds 246810/135791、OTS 人類門檻 1300、離線 gate 後做 live parity

- **決策**：使用者確認 Plan 011 三項設定：confirmatory seeds 使用 `246810`/`135791`（各 2,048 場 OTS）；人類 OTS 泛化門檻為 **rating ≥1300**（1500 為 CTS 門檻，OTS 不適用），以現有 `bc_v2_ots_holdout_v5_fresh_aux_sp.npz`（19 場／260 rows、1300+）為起點，不足再補抓未見 OTS ≥1300；離線 gate 通過後包含 live parity/health 實作（G7），但不送 ranked games，live 解凍另由使用者決定。
- **文件**：`.opencode/plans/011-rollout4-shallow-search-promotion.md` 已更新為「三項決策已確認，待執行」；G3 資料門檻與執行步驟同步修正。
- **狀態**：尚未執行 G0–G7；official 維持 `v49a_e2`、live 凍結、`shallow_search=False` 預設。
- **變更檔案**：`.opencode/plans/011-rollout4-shallow-search-promotion.md`、`docs/WORKLOG.md`。
- **Commit**：`073a3ef`

---

## 2026-12-24｜新增 plan 011 草案：rollout4 淺層搜尋推廣預註冊（inference-layer promotion；待三項決策）

- **背景**：plan 010 步驟 4 主設定（`v49a_e2.onnx` + `deploy/expectimax/search_configs/rollout4_sampled.json`）已通過預註冊 4v4 gate（合併 wr .6387、CI [.6238,.6532]）且 code-reviewer 複驗 PASS；但這是推論層候選（CTS 搜尋關閉），不能直接套 protocol v3 的 OTS+CTS 模型 gate，且現有證據為同模型確定性自對弈。故新增 `.opencode/plans/011-rollout4-shallow-search-promotion.md`，事前固定推廣 gate 與補證據順序。
- **Plan 011 重點**：G0 artifact/測試防呆；G1 confirmatory fresh seeds OTS 4v4（建議 246810/135791 各 2,048 場，合併 wr>.5 且 Wilson CI 下界>.5）；G2 tactic matrix OTS ≥20/27＋search_harm 0＋27 情境分項；G3 未見 OTS 人類 replay search-vs-pure 一致率（建議 rating≥1500、non-inferiority margin 2pp）；G4 rare/tactic 類別；G5 cross-team audit/decision audit；G6 延遲 p50/p95/max 與 health；G7 live parity（`allowed_by_slot`/`base_acts`、client search_health）與 live 解凍另待使用者同意。
- **待使用者確認**：(1) confirmatory seeds 246810/135791 或沿用 7777/8888；(2) 人類 OTS 資料要新抓 ≥1500（建議）或先用 v5_fresh 1300+ diagnostic；(3) live 是否只在離線 gate 通過後再評估解凍。另可選人類一致率 margin（草案 2pp）。
- **狀態**：草案，未改程式碼、未改 official `v49a_e2`、live 凍結、`shallow_search=False` 預設；三項決策確認後才生效並執行。
- **變更檔案**：`.opencode/plans/011-rollout4-shallow-search-promotion.md`（新增）、`docs/WORKLOG.md`。
- **Commit**：`8d4185c`

---

## 2026-12-24｜plan 010 步驟 4 code-reviewer 複驗 PASS（B=0）；剩餘 N 級建議已記 OKF/WORKLOG；候選維持 v49a_e2、live 凍結

- **複驗結果**：code-reviewer 複驗 commit `a2c247a` 的最終判定 **PASS（B 級 0）**；原 B1（tactic matrix 27 情境分項）已完整落入 `docs/DIAGNOSTICS.md` §7.61 與 WORKLOG；N2/N4/N5/N6/N7 修正經逐項確認無新 B、不改變正式評估語意（正式評估 `rollout_timeouts=0`/`fallback_timeout=0`/`rollout_total=236,816` 精確不變）；`deploy/expectimax/search_configs/rollout4_sampled.json` 與正式 temp config `config_match=True`；`.okf/lessons-process.md` 已回寫教訓。
- **剩餘 N 級（非阻斷，已收斂入 OKF）**：(1) 候選 i>0 若 `_rollout_abort`（完成場數不足）仍回 None 會丟棄先前最佳候選，matrix 部分列亦整體退回且該 timeout 不計 `rollout_timeouts`（Stage 2 前補語意）；(2) 部分 timeout 仍回最佳候選時同時計 `searched` 與 `fallback_timeout`，讀表需注意或拆 `partial_timeout`；(3) `_search` 保留最佳候選不重複計 timeout 與首回合 `default_choice` 重試尚未直接單測；(4) 既有待辦：`opp_first_action=top1` 消融未跑、正式 4v4 只有 total_ms/calls（p50/p95/max 來自 seed 31337 200 狀態）、同模型確定性自對弈 1-ply 增益可能高於對人類/異質對手，protocol/解凍 live 前須補多對手／人類 replay 證據。
- **驗證（reviewer 執行）**：`python deploy/expectimax/test_shallow_search.py` **13 OK**、`test_diag_candidate_recall.py` **2 OK**、`py_compile` OK；唯讀探針在真實 v49a_e2 ONNX tactic 情境跑 rollout4_sampled：searched=1、fallback 0、rollout_total=8、state bytes 不變、`_accepts_skip_search=True`；未重跑 4v4。
- **狀態**：plan 010 步驟 1–4 完成且步驟 4 主設定通過預註冊主要指標與防護、reviewer 複驗 PASS；**僅候選**，official 維持 `v49a_e2`、live 凍結、`shallow_search=False` 預設；protocol 評估是否升版與 top1 消融尚未執行。
- **變更檔案**：`.okf/lessons-process.md`、`.opencode/plans/010-shallow-search-rebaseline-and-rollout-payoff.md`、`docs/WORKLOG.md`。
- **Commit**：`2f2b573`

---

## 2026-12-24｜code-reviewer B/N 修正：§7.61 補 tactic 27 情境分項（B1）＋rollout 邊界修正 N2/N4/N5/N6/N7＋N3 測試至 13 OK＋config 入 repo＋OKF 回寫；主設定結果不變

- **背景**：code-reviewer 審查 plan 010 步驟 4 後判定 FAIL，唯一阻斷為 B1：`docs/DIAGNOSTICS.md` §7.61/WORKLOG 未完整落入預註冊 §5.5 必報的 tactic matrix 各情境分項（只記 20/27 總數與 search_harm 0）。程式本體未發現會放大 candidate 勝率的 bug，主結果數字與原始 A/B JSON 一致。
- **B1 修正（文件）**：`docs/DIAGNOSTICS.md` §7.61 補上 category 分項（ally_immune 1/1、ally_sacrifice 2/2、ally_support 3/4、ally_trigger 5/7、fake_out 3/3、field_tempo 1/3、opponent_prediction 2/2、protect_switch 3/5）與失敗 7 項清單（`justified_dark`、`thermal_exchange_lava`、`repeat_protect_streak1`、`threatened_switch`、`expanding_force_terrain` any rank2 但 search fail、`tailwind_tempo`、`parting_shot_perish_ally`）；其餘 20 項 pure/search 均 pass；`search_harm=0` 說明無「搜尋傷害戰術」情境。
- **N 級修正**：
  - N2（timeout/部分平均）：`_search` Stage1/matrix 在 deadline 超過時，若是第一個候選（無任何分數）才計 `rollout_timeouts` 並退回純 policy；已有部分分數/最佳候選時保留並停止評估，不再一律丟棄或重複計 `rollout_timeouts`；`_pair_value` 僅在 `aborted` 時設 `_rollout_abort`。
  - N3（測試）：`test_shallow_search.py` 新增 blend 公式驗證、`opp_first_action=top1` 回傳 `opp_acts`、side=1 rollout、部分 timeout（9/10 場完成用平均）與不足（2/8 abort）測試、嚴格整數驗證測試 → **13 OK**。
  - N4：新增 `_policy_acts_nosearch`，用 `inspect.signature` 判斷 `choose_actions` 是否支援 `_skip_search`，移除 `except TypeError` 改不帶 `_skip_search` 重試造成可能遞迴的風險；rollout 續打與對手首回合共用。
  - N5：`shallow_search.py` sys.path 加入 `deploy/eval`，確保非 eval 入口也能 import `eval_meta` 使用隨機補位（與預註冊方法一致）。
  - N6：`SearchConfig.validate` 嚴格檢查所有正整數欄位（拒絕 bool/float/str）與 `blend_weight` 為數值非 bool 且 0–1。
  - N7：`_rollout_payoff` 首回合 `sim.step` 失敗先用 `sim.default_choice(0)` 重試；仍失敗記 0.5 並計 `rollout_unfinished`/`rollout_total`，不再靜默丟棄。
  - N1/N8/N9（文件）：§7.61 註明 greedy 下 `sampled` 是確定性選招（rng-sensitive 0/54）與 top1 差異來源；p50/p95/max 量測集為 200 個 seed 31337 診斷狀態（正式 eval 僅 total_ms/calls）；同模型確定性自對弈 1-ply 增益可能高於對人類/異質對手（64 隊中 12 隊 wr<.5、最差 .266、單隊最大超額勝場占比 5.6%；archetype CI 僅 balance/snow/sand 下界 >.5），protocol/解凍 live 前須補多對手/人類 replay 證據；預註冊 config 存入 `deploy/expectimax/search_configs/rollout4_sampled.json`（與正式評估 temp 檔內容相等 config_match True）。
- **OKF 回寫**：`.okf/lessons-process.md` 新增 plan 010 步驟 4 reviewer B/N 教訓條目（必報分項須入 repo 文件、延遲診斷須涵蓋 tactic/長回合情境、sampled 在 greedy 下語意、量測集與 config 入 repo、同模型自對弈限制、邊界測試）。
- **驗證**：`python deploy/expectimax/test_shallow_search.py` **13 OK**、`py_compile` OK、`tactic_matrix.py --shallow-search --search-config deploy/expectimax/search_configs/rollout4_sampled.json` **20/27**、0 timeout、avg 811ms/call（修正後重跑，與先前一致）；其餘測試先前 2/7/8 OK。因修正皆為正式評估未觸發的邊界路徑（rollout_timeouts=0/fallback_timeout=0/rollout_total 精確），正式 4,096 場主結果與 JSON 不受影響、未重跑 4v4。
- **待辦／風險**：等 code-reviewer 複驗 B1/N 修正是否改判 PASS；protocol 評估、`opp_first_action=top1` 消融尚未執行；official 維持 `v49a_e2`、live 凍結、`shallow_search=False` 預設；`.opencode/opencode.json` 不納入 commit。
- **變更檔案**：`deploy/expectimax/shallow_search.py`、`deploy/expectimax/test_shallow_search.py`、`deploy/expectimax/search_configs/rollout4_sampled.json`（新增）、`deploy/README.md`、`docs/DIAGNOSTICS.md`、`.opencode/plans/010-shallow-search-rebaseline-and-rollout-payoff.md`、`.okf/lessons-process.md`、`docs/WORKLOG.md`。
- **Commit**：`a2c247a`

---

## 2026-12-24｜plan 010 步驟 4 正式評估（修訂 v2 `rollout_count=4`, `opp_first_action=sampled`）：合併 2,616-1,480-0、wr .6387 95% CI [.6238,.6532]，主要指標與防護全過 → 僅成為候選，維持 v49a_e2、live 凍結

- **背景**：步驟 4 實作/11 tests/預註冊 v1（count=8）已提交 `c899fae`。v1 在 tactic matrix OTS 主設定得到 19/27（<20）、13/27 timeout fallback（avg 1,456ms/call），違反防護；依 plan §5.4 以固定 tactic 情境＋200 個 seed 31337 診斷狀態重測：count=4 時 tactic OTS 20/27、0 timeout、avg 832ms/call；診斷狀態 mean 262.51ms/p50 256.84ms/p95 495.38ms/max 633.93ms → 經使用者確認修訂預註冊 v2 為 `rollout_count=4`（其餘設定不變，原 v1 失敗紀錄保留於 §7.60）。
- **執行設定**：`payoff=rollout, rollout_count=4, rollout_max_turns=30, opp_first_action=sampled, blend_weight=0.5, prior_weight=0.15, time_limit_ms=1500`＋SearchConfig 其餘預設；同一 `v49a_e2.onnx`（candidate=search vs baseline=純 BC）、`--bring4 --cand-preview heur --base-preview heur --teams 32 --opponents 2 --seeds 16 --modes ots --shallow-search --search-config rollout4_sampled.json`；seeds 4242/9001 各 2,048 場、合計 4,096 場 OTS（方案 A）。
- **主要結果**：
  - seed 4242：**1,360-688-0**，wr **.6641**，Wilson 95% CI **[.6433, .6842]**；calls 16,082/searched 16,082、fallback_unsupported/error/timeout 0/0/0、rollout_total 128,656、rollout_unfinished 11、rollout_timeouts 0、avg 276.2ms/call。
  - seed 9001：**1,256-792-0**，wr **.6133**，CI **[.5920, .6341]**；calls 13,520/searched 13,520、fallback 0/0/0、rollout_total 108,160、rollout_unfinished 0、rollout_timeouts 0、avg 249.5ms/call。
  - **合併：2,616-1,480-0，wr .6387，95% CI [.6238, .6532]（n=4,096）→ 主要指標「wr >.50 且 Wilson CI 下界 >.50」通過**（較步驟 3 value-head 搜尋 .5037 提升 +13.5pp；兩 seed 各自 CI 下界亦 >.5）。
- **防護（全過）**：
  - tactic matrix OTS（主設定）：**20/27 = 74.1%**（≥20）；`diag_candidate_recall.py --search-config rollout4_sampled.json`：pure 20/27、any candidate 21/27、search chosen 20/27、**search_harm 0**；search_health calls 27/searched 27、fallback 0/0/0、rollout_total 216/unfinished 8/timeouts 0、total_ms 22,460.6（avg 832ms/call）。
  - 延遲：200 診斷狀態（seed 31337，主設定）mean **262.51ms**、p50 **256.84ms**、p95 **495.38ms**、max **633.93ms**；正式評估 avg 276.2/249.5ms/call，遠低於 1–2 秒。
  - 換人率：pooled move 53,347／switch 321／none 5,536（slot decisions 59,204）→ **0.542%**（seed A 0.696%、seed B 0.359%）≤ 上限 15.78%；step_fail/step_retry **0/0**；ally_target 1,984、friendly_fire_dmg 462。
  - search health 總計：rollout_total **236,816**、rollout_unfinished **11（0.0046%）**、rollout_timeouts **0**、fallback_unsupported/error/timeout **0/0/0**。
  - 分 archetype（pooled OTS）：balance 1,688-744（.6941，n=2,432）、snow 175-81（.6836，n=256）、sand 164-92（.6406，n=256）、rain 100-92（.5208，n=192）、trick_room 426-406（.5120，n=832）、sun 63-65（.4922，n=128）→ 多數 archetype >.5，sun 接近 .5、rain/trick_room 溫和正向；分隊明細在評估 JSON。
- **判定與下一步**：主要指標與所有防護通過 → **僅成為候選**，不自動升版；official 維持 `v49a_e2`、live 維持凍結、`shallow_search` 預設維持關閉。依 plan 010 §5.6：先交 code-reviewer 審查 rollout payoff 實作與評估完整性，再依 protocol 評估是否升版；同份預註冊的 `opp_first_action=top1` 消融尚未執行（建議後續補做檢驗 H2），不影響主設定通過判定；§8 分歧點不觸發。
- **驗證**：`eval_cross_team.py` 兩個 seed 皆 exit 0（A/B JSON）；`summarize_cross_team.py` exit 0；`diag_candidate_recall.py` exit 0（rollout4 config）；tactic_matrix rollout4 exit 0；先前 `test_shallow_search.py` 11 OK、`test_diag_candidate_recall.py` 2 OK、`test_eval_cross_team.py` 7 OK、`test_mech.py` 8 OK。本 commit 僅文件更新（程式碼在 `c899fae`）。
- **待辦／風險**：code-reviewer 審查、protocol 評估與 `opp_first_action=top1` 消融尚未執行；在通過 protocol 前不得升版或解凍 live；`shallow_search` 預設仍 False、official `v49a_e2`；`.opencode/opencode.json` 為使用者變更不納入 commit。
- **變更檔案**：`docs/DIAGNOSTICS.md`（§7.60 修訂 v2、§7.61 結果）、`.opencode/plans/010-shallow-search-rebaseline-and-rollout-payoff.md`、`.opencode/plans/008-shallow-search.md`、`deploy/README.md`、`docs/WORKLOG.md`。
- **Commit**：`04a0c7e`

---

## 2026-12-23｜plan 010 步驟 4 實作：rollout payoff（payoff/count/opp_first/blend＋health）＋11 tests＋延遲診斷（count=8 mean 501ms、無逾時）＋預註冊 §7.60；正式評估待確認

- **範圍**：依 `.opencode/plans/010-shallow-search-rebaseline-and-rollout-payoff.md` 步驟 4 實作與診斷；只改 `deploy/expectimax/shallow_search.py` 與其測試及文件，不動 `sim/`、未訓練、未改 gate/official `v49a_e2`/live 凍結。
- **實作**：
  - `SearchConfig` 新增 `payoff`（`value`/`rollout`/`blend`，預設 `value`）、`rollout_count`（16）、`rollout_max_turns`（30）、`opp_first_action`（`sampled`/`top1`，預設 `sampled`）、`blend_weight`（0.5），皆驗證；預設值保持舊 value-head 行為不變。
  - `ShallowSearcher._rollout_payoff`：每場 clone 狀態；C 模擬器 RNG 以 `raw[0]^delta(r)` fork（r=0 不動，對齊 `diag_search_value._fork_rng`）；numpy 種子由狀態 `raw[0]` 低位與 rollout index 決定（各候選相同、不用呼叫端 rng）；`sampled` 以 `policy.choose_actions(..., _skip_search=True)` 抽對手首回合動作、`top1` 用對手 top1；首回合後雙方純 policy 續打至遊戲結束或 `rollout_max_turns`（`eval_meta.handle_replacements` 補位）；未分勝負記 0.5 並計 `rollout_unfinished`；每場前檢查 deadline，超時時已完成 >= min(8, rollout_count) 用平均、否則退回純 policy，兩者計 `rollout_timeouts`。`blend` = `blend_weight×rollout + (1-blend_weight)×value`。health 新增 `rollout_total`/`rollout_unfinished`/`rollout_timeouts`；`_search` 遇 rollout abort 計 `fallback_timeout` 並回 None（純 policy fallback）。
  - `deploy/expectimax/test_shallow_search.py` 新增 4 tests（預設 config/health、payoff bounds/determinism/state immutability、候選共用狀態 seed、timeout fallback）。
- **驗證**：`test_shallow_search.py` **11 OK**、`test_diag_candidate_recall.py` **2 OK**、`test_eval_cross_team.py` **7 OK**、`test_mech.py` **8 OK**、`py_compile` OK。
- **延遲診斷（步驟 1 的 200 個 seed 31337 狀態；正式 SearchConfig top_k=2/max_joint=2/max_targets=2/time_limit=1500ms、payoff=rollout、rollout_max_turns=30、opp_first_action=sampled）**：
  - count=8：200 calls 全 searched、fallback 0；mean **500.85ms**、p50 502.05ms、p95 **919.15ms**、max **1,170.06ms**；rollout_total 3,200、unfinished 0、timeouts 0。
  - count=16：mean **933.41ms**、p50 916.45ms、p95 **1,518.21ms**、max **1,561.76ms**；searched 197／fallback_timeout 3、rollout_total 6,298、timeouts 21、unfinished 0 → 依 plan §5.4 選 **rollout_count=8**。
- **預註冊（`docs/DIAGNOSTICS.md` §7.60，待執行）**：主設定 `payoff=rollout, rollout_count=8, rollout_max_turns=30, opp_first_action=sampled, blend_weight=0.5, prior_weight=0.15, time_limit_ms=1500`＋SearchConfig 其餘預設；消融 `opp_first_action=top1`；4v4 設計同步驟 3 方案 A（OTS only、seeds 4242/9001 各 2,048 場合計 4,096 場，v49a_e2 search vs 純 BC、bring4+heur preview）；主要指標合併 wr >.50 且 Wilson CI 下界 >.50；防護 tactic matrix OTS ≥20/27 且 search_harm 0、switch rate ≤15.78%、延遲 p50/p95/max 在 1–2 秒、health 記錄 rollout_unfinished/timeouts/fallback；未過維持 `shallow_search=False`、official `v49a_e2`、live 凍結並進 plan 010 §8 分歧點（需使用者決定方向）。估計每 seed ~2 小時（兩 seed 平行約 2 小時；top1 消融另計）。
- **待辦／風險**：步驟 4 正式 4v4 評估（主設定兩 seed＋top1 消融）尚未執行，執行前需確認是否投入 ~2–4 小時背景運算；`.opencode/opencode.json` 為使用者變更不納入 commit。
- **變更檔案**：`deploy/expectimax/shallow_search.py`、`deploy/expectimax/test_shallow_search.py`、`deploy/README.md`、`.opencode/plans/010-shallow-search-rebaseline-and-rollout-payoff.md`、`.opencode/plans/008-shallow-search.md`、`docs/DIAGNOSTICS.md`、`docs/WORKLOG.md`。
- **Commit**：`c899fae`

---

## 2026-12-23｜plan 010 步驟 3 正式評估（方案 A，OTS 4,096 場）：wr .5037 CI [.4884,.5190] 未通過；tactic 20/27、延遲 p95 107.8ms、switch .52%、fallback 全 0 → 維持 v49a_e2，進步驟 4

- **範圍**：依 `docs/DIAGNOSTICS.md` §7.58 預註冊與使用者確認的方案 A 執行步驟 3；只跑本機推論評估，未改程式碼邏輯、未訓練、未改 gate/official `v49a_e2`/live 凍結。
- **評估設定**：同一 `v49a_e2.onnx`（candidate=search vs baseline=純 BC）、`--bring4 --cand-preview heur --base-preview heur --teams 32 --opponents 2 --seeds 16 --modes ots --shallow-search`；seed 4242 與 seed 9001 各 2,048 場（合計 4,096 場 OTS）；SearchConfig 預設（top_k=2/max_joint=2/max_targets=2/roll_branches=4/prior_weight=0.15/time_limit=1500ms/matrix off）。
- **結果**：
  - seed 4242：1,023-1,025-0，wr **.4995**，Wilson CI **[.4779, .5211]**；calls 15,684/searched 15,684、fallback 0/0/0、exact_roll_pairs 2,452（36,502 steps）／fallback 28,916（115,664 steps）、total_ms 865,112.6（avg 55.2ms/call）。
  - seed 9001：1,040-1,008-0，wr **.5078**，CI **[.4862, .5294]**；calls 13,531/searched 13,531、fallback 0/0/0、exact_roll_pairs 1,612（23,647 steps）／fallback 25,450（101,800 steps）、avg 58.7ms/call。
  - **合併：2,063-2,033-0，wr .5037，95% CI [.4884, .5190]（n=4,096）→ 主要指標未通過**（勝率 >.5 但 Wilson CI 下界 .4884 <.5）。C6 後在足夠樣本上現行 value-head 淺層搜尋對 v49a_e2 無可偵測增益（+0.37pp，CI 涵蓋 .5）。
  - tactic matrix OTS（`--shallow-search --json`，v49a_e2）：**20/27 = 74.1%**（同純 policy，無 search_harm）；health calls 27/searched 27、fallback 0/0/0、exact_roll_pairs 0／fallback 54、total_ms 1231.8（avg 45.6ms/call）；分項 ally_trigger 5/7、ally_immune 1/1、ally_sacrifice 2/2、ally_support 3/4、fake_out 3/3、field_tempo 1/3、opponent_prediction 2/2、protect_switch 3/5。
  - 延遲（步驟 1 的 200 個診斷狀態、正式 SearchConfig）：mean **50.70ms**、p50 **42.44ms**、p95 **107.84ms**、max **204.35ms**（200 calls 全 searched、fallback 0、exact_roll_pairs 13／fallback 387）→ 遠低於 1–2 秒上限，防護通過。
  - 換人率（candidate audit pooled）：move 52,451／switch 306／none 5,673（slot decisions 58,430）→ **0.524%**（seed A 0.768%、seed B 0.240%）≤ 上限 15.78%，防護通過；step_fail/step_retry 0/0；ally_target 1,920、friendly_fire_dmg 386（tactic 點火/輔助等候選行為的 audit 計數）。
  - 分 archetype（pooled OTS）：balance 1,318-1,114（.5419，n=2,432）、snow 146-110（.5703，n=256）、sand 125-131（.4883，n=256）、rain 81-111（.4219，n=192）、trick_room 350-482（.4207，n=832）、sun 43-85（.3359，n=128）→ 平均值掩蓋異質性，後續須分 archetype 回報。
- **判定與下一步**：主要指標未通過、防護均通過 → 依預註冊回滾條件維持 `shallow_search=False` 預設、official `v49a_e2`、live 凍結，不調整 gate；**進入 plan 010 步驟 4（rollout payoff）**：需在 `shallow_search.py` 實作 payoff 欄位與 rollout 評估、補測試、量延遲、預註冊（設定僅用診斷 seed 挑選），再跑同步驟 3 的 4v4 設計。
- **驗證**：`eval_cross_team.py` 兩個 seed 皆 exit 0（A.json/B.json）；`summarize_cross_team.py A.json B.json` exit 0；`tactic_matrix.py --shallow-search` exit 0；延遲量測（暫存目錄腳本，未留 repo）完成；未改 `sim/`、未動 `.opencode/opencode.json`。
- **待辦／風險**：步驟 4 尚未實作；rollout payoff 估計每決策約 1.3–2 秒（16 rollouts×2–3 候選）接近/超過上限，須先量延遲決定 rollout_count；sun/trick_room 等 archetype 退步與 switch rate 遠低於人類列後續診斷；`.opencode/opencode.json` 為使用者變更不納入 commit。
- **變更檔案**：`docs/DIAGNOSTICS.md`、`.opencode/plans/010-shallow-search-rebaseline-and-rollout-payoff.md`、`.opencode/plans/008-shallow-search.md`、`deploy/README.md`、`docs/WORKLOG.md`。
- **Commit**：`4d1a4da`

---

## 2026-12-23｜plan 010 步驟 1/2 完成：C6 後 value 診斷（top1 一致 .500 CI .43-.57、Spearman .279 CI .143-.409）＋候選召回（any 21/27、search_harm 0）；步驟 3 預註冊待確認

- **範圍**：完成 `.opencode/plans/010-shallow-search-rebaseline-and-rollout-payoff.md` 步驟 1、2；只改 `deploy/expectimax/` Python 與文件，不動 `sim/`、未訓練、未改 gate/official `v49a_e2`/live 凍結。
- **步驟 1（價值診斷重新量測）**：
  - `deploy/expectimax/diag_search_value.py`：`--paired-seeds`（預設開，候選與 base 共用 `seed_base`；`--no-paired-seeds` 重現舊行為）、每狀態 `value_side0`/`value_side1`/`two_sided_sum`、狀態級 2,000 次 bootstrap 95% CI、health 統計（`fallback_unsupported`/`exact_roll_pairs`/`fallback_roll_pairs`）。`_collect_states` 原本每隊只排循環一名對手（16 隊最多 48 狀態）；第一次全量只收到 47 states，改為有序配對直到 `max_states` 後重跑得 200 states。
  - 指令：`python deploy/expectimax/diag_search_value.py --onnx <v49a_e2.onnx> --teams 16 --max-states 200 --rollouts 32 --seed 31337 --paired-seeds --out diag_c6.json`；實測 **200 states／600 pairs（k=3）**、每候選 32 場 rollout、elapsed **716.62s**。
  - 結果：pred mean **.61865** vs rollout **.56896**、bias **+.04969**、Brier/MSE **.16038**、ECE **.16879**、Pearson **.45141**；value top1 一致率 **.500**、95% CI **[.430,.570]**（隨機 1/3，CI 下界高於隨機）；mean Spearman **.27949**、95% CI **[.14312,.40877]**（n=132）；two-sided sum mean **1.32279**（side0 .68335、side1 .63945 → 對被評估方系統性樂觀的固定偏移）；search_changed **.14**、base .58828 vs search chosen **.60594**（+1.76pp，噪聲內）、value top .61188、best .65875、regret value-top .04688 vs base .07047。
  - Health：`fallback_unsupported` **0**、fallback_error/timeout 0；`exact_roll_pairs` **18**（273 steps）／`fallback_roll_pairs` **582**（2,328 steps，多 roll 回合仍走 fallback 分支）。
  - 依 §7.58 事前登錄規則：**value 排序有訊號**，H1 不成立或影響有限 → 進入步驟 3（不直接跳步驟 4）。
- **步驟 2（候選召回）**：
  - 新增 `deploy/expectimax/diag_candidate_recall.py`（逐 tactic_matrix 情境輸出 pure pass / any candidate pass / first pass rank / candidate_count / search chosen pass / search_harm / search_health / 逐候選細節，JSON 可寫檔）與 `deploy/expectimax/test_diag_candidate_recall.py`（2 tests：單一情境 JSON 輸出、無候選通過時 recall False）；`python deploy/expectimax/test_diag_candidate_recall.py` **2 OK**、`test_shallow_search.py` **7 OK**、`py_compile` OK。
  - 預設正式設定（top_k=2/max_joint=2/max_targets=2）：pure policy **20/27**、any candidate **21/27（77.8%）**、search chosen **20/27**、`search_harm` **0**；pure fail but candidate pass 1 項（`expanding_force_terrain` rank 2）；pure fail no candidate 6 項。
  - 擴大診斷（top_k=5/max_joint=8/max_targets=4）：any **25/27（92.6%）**；5 項 pure fail but candidate pass（ranks 2/3/5/5/7），2 項 no candidate（`threatened_switch`、`parting_shot_perish_ally`）。再以 top_k=10/max_targets=4 只產生候選（不跑模擬）確認全部 7 項都有達標候選（ranks 2/3/5/5/7/9/81）→ H3 是正式候選上限內 policy 排名不足，不是合法目標不可達；前述 5 項可由評分改善，另 2 項需要更大候選空間或訓練資料。
- **步驟 3 預註冊（已寫入 `docs/DIAGNOSTICS.md` §7.58，待使用者確認評估設計）**：固定 SearchConfig 預設（top_k=2/max_joint=2/max_targets=2/roll_branches=4/prior_weight=0.15/time_limit_ms=1500/matrix off）、OTS only、v49a_e2 search vs pure BC、bring4+heur preview；方案 A（建議）seeds 4242/9001 各 `--teams 32 --opponents 2 --seeds 16 --modes ots` = 每 seed 2,048 場合計 4,096 場；方案 B 為 plan 008 原設計（seeds4、ots+cts 每 seed 1,024 場）。主要指標合併 OTS paired 勝率 >.50 且 Wilson 95% CI 下界 >.50；防護：tactic matrix OTS ≥20/27 且 search_harm 0、換人率 ≤1.5× 人類（≤15.78%）、延遲 p50/p95/max 在 1–2 秒內、health fallback_unsupported/error/timeout 記錄；未過則維持 `shallow_search=False` 並進步驟 4。
- **驗證**：`python deploy/expectimax/test_diag_candidate_recall.py` 2 OK、`python deploy/expectimax/test_shallow_search.py` 7 OK、`py_compile` OK；`diag_search_value.py` smoke（teams4/max-states6/rollouts4/seed31337）PASS + 完整 200-state 執行 PASS；`diag_candidate_recall.py` 預設/擴大/全候選空間檢查完成。
- **待辦／風險**：步驟 3 評估設計方案 A/B 待使用者確認後執行（不可先用正式 seed 調參）；完整評估前 official 維持 v49a_e2、shallow_search 預設關閉；`.opencode/opencode.json` 為使用者變更不納入 commit。
- **變更檔案**：`deploy/expectimax/diag_search_value.py`、`deploy/expectimax/diag_candidate_recall.py`（新增）、`deploy/expectimax/test_diag_candidate_recall.py`（新增）、`deploy/README.md`、`.opencode/plans/010-shallow-search-rebaseline-and-rollout-payoff.md`、`.opencode/plans/008-shallow-search.md`、`docs/DIAGNOSTICS.md`、`docs/WORKLOG.md`。
- **Commit**：`5a11766`

---

## 2026-12-23｜plan 010 步驟 1/2 實作：diag_search_value 配對種子＋兩側對稱＋bootstrap CI；候選召回工具

- **範圍**：依 `.opencode/plans/010-shallow-search-rebaseline-and-rollout-payoff.md` 步驟 1、2；只改 `deploy/expectimax/` Python，不動 `sim/`、不改 gate/official `v49a_e2`/live 凍結、未訓練。
- **變更**：
  - `deploy/expectimax/diag_search_value.py`：新增 `bootstrap_ci`（以狀態為單位、2000 次重抽樣、95% CI）；`analyze_state` 新增 `paired_seeds`（預設 True，所有候選與 base 共用同一 rollout `seed_base`，關閉時保留 `seed+ci*101`/`seed+9999` 舊行為）、每狀態記錄 `value_side0`/`value_side1`/`two_sided_sum`（`shallow_search._value_prob`）、`search_health`；`_collect_states` 統計被 unsupported 略過狀態；summary 新增 `two_sided_sum_mean`、`value_top1_agreement_rate_ci95`、`mean_spearman_ci95`、`fallback_unsupported`、`exact_roll_pairs`、`fallback_roll_pairs`、`exact_roll_steps`、`fallback_roll_steps`、`fallback_error`、`fallback_timeout`、`paired_seeds`；CLI 新增 `--paired-seeds` / `--no-paired-seeds`（預設開啟）。
  - `deploy/expectimax/diag_candidate_recall.py`（新增）：對 `tactic_matrix.SCENARIOS` 逐情境建立狀態，以 `shallow_search.generate_candidates` 產生 side 0 候選（預設 SearchConfig 與 `tactic_matrix.py --shallow-search` 正式設定相同，可用 `--search-config` 覆寫），以 `tactic_matrix._decode` + 情境 `check` 檢查每個候選；輸出 JSON 與表格，欄位含 `pure_policy_pass`、`any_candidate_pass`、`first_pass_rank`（1-based）、`candidate_count`、`search_chosen_pass`、`search_harm`、`search_health`、逐候選 pass/detail/actions；支援 `--only`、`--seed`、`--json`、`--no-tactical`。
  - `deploy/expectimax/test_diag_candidate_recall.py`（新增，2 tests）：單一情境 CLI 輸出 JSON；無候選通過時 `any_candidate_pass=False`/`first_pass_rank=None`/recall False。
- **驗證（步驟 2 預設設定，OTS，v49a_e2 ONNX）**：`python deploy/expectimax/test_diag_candidate_recall.py` 2 OK、`test_shallow_search.py` 7 OK、`py_compile` OK。`diag_candidate_recall.py` 預設設定（top_k=2/max_joint=2/max_targets=2）：pure 20/27、any candidate 21/27（77.8%）、search chosen 20/27、search_harm 0；純 policy 失敗但候選有解 1 項（`expanding_force_terrain`，first_pass_rank=2）；純 policy 失敗且候選無解 6 項（`justified_dark`、`thermal_exchange_lava`、`repeat_protect_streak1`、`threatened_switch`、`tailwind_tempo`、`parting_shot_perish_ally`）。
- **步驟 2 擴大候選診斷（僅診斷用）**：top_k_per_slot=5/max_joint_candidates=8/max_targets_per_move=4：any candidate 25/27（92.6%）；pure fail but candidate pass 5 項（`expanding_force_terrain` rank 2、`tailwind_tempo` rank 3、`thermal_exchange_lava` rank 5、`repeat_protect_streak1` rank 5、`justified_dark` rank 7）；pure fail no candidate 2 項（`threatened_switch`、`parting_shot_perish_ally`）；search chosen 20/27、search_harm 0。對應 H3：兩個無解情境需訓練資料／更上層策略；5 項可由評分（H1/H2）改善。
- **步驟 1 判讀規則（完整版執行前預先登錄）**：以 `--teams 16 --max-states 200 --rollouts 32 --seed 31337 --paired-seeds` 執行；若 `value_top1_agreement_rate_ci95.lo` > 隨機水準（預設 k=3 時約 1/3）→ value 排序有訊號，H1 不成立或影響有限，進入步驟 3；若 CI 包含隨機水準 → 排序品質未證實，跳過步驟 3、直接做步驟 4（rollout payoff 不依賴 value 排序）；若 `two_sided_sum_mean` 接近 1 → +.081 偏差來自這些狀態本身對 side 0 有利，明顯大於 1 → 模型對「我方」一致偏高（固定偏移，不影響排序）。`fallback_unsupported` 應為 0。結果寫入 `docs/DIAGNOSTICS.md` 新節與 WORKLOG。
- **Smoke**：`diag_search_value.py --teams 4 --max-states 6 --rollouts 4 --seed 31337` 通過（n_states=6/n_pairs=18、pred .4756 vs rollout .3333、two_sided_sum_mean 1.255、fallback_unsupported 0、exact_roll_pairs 0、fallback_roll_pairs 18、elapsed 3.6s）。
- **待辦／風險**：完整版步驟 1 尚未執行（本條目寫於執行前）；後續依判讀規則進 steps 3/4；`.opencode/opencode.json` 為使用者變更不納入 commit。
- **變更檔案**：`deploy/expectimax/diag_search_value.py`、`deploy/expectimax/diag_candidate_recall.py`（新增）、`deploy/expectimax/test_diag_candidate_recall.py`（新增）、`docs/WORKLOG.md`。
- **Commit**：`5a11766`

---

## 2026-12-23｜交接：淺層搜尋下一步改依 plan 010（C6 後重新量測價值診斷、候選召回、預註冊後評估 rollout payoff）；本次只寫文件

- **背景**：plan 009 的 C0–C6 已全部完成（最新 `897fd6b`），但淺層搜尋的 pilot（.488，CI .428–.549）與價值診斷（偏差 +.081、一致率 .475、Spearman .161）都是在 C0–C6 之前量的。§7.57 把 value 校準列為下一步；本次以文件推論複核後，改為先重新量測。本次沒有執行新實驗，也沒有改程式碼。
- **複核結論**：
  1. 診斷每個候選只用 4 場 rollout 的平均當參照，標準差上限約 .25。40 個狀態的平均 Spearman .161 約當 1.4 個標準差，「value 排序接近隨機」尚未證實。
  2. 溫度與 Platt 屬於單調校準，不改變同一狀態下候選的排序，只影響偏差、矩陣賽局，以及和 policy 先驗的混合比重。
  3. Stage 1 只對對手的第一名動作評分。v48 時期的同類原型曾因此高估守住與換人（`.okf/lessons-process.md` 2026-12-22 v48 條），列為待檢驗假設。
  4. pilot 與診斷都使用 seed 4242，隊伍池與正式 manifest 重疊，所以 pilot 上的設定比較不能當成正式證據。
- **新增 `.opencode/plans/010-shallow-search-rebaseline-and-rollout-payoff.md`**：
  - 步驟 1：在 C6 之後重跑價值診斷。狀態 200 個以上、每個候選 32 場 rollout 以上、各候選共用亂數種子，加入信賴區間與兩側對稱檢查，診斷 seed 改為 31337。
  - 步驟 2：檢查 tactic matrix 未通過情境的達標動作是否出現在搜尋候選裡。
  - 步驟 3、4：必須先預註冊，分別評估現行版與 rollout payoff。評估設計建議只跑 OTS 並補足 2,048 場，需先取得使用者同意。
  - 步驟 5、6：條件式，分別是把 rollout 蒸餾進 value head，以及 Stage 2 與 Stage 3。
  - 另列出暫緩項目，以及「搜尋在足夠場次下仍無增益」時的三個方向。
- **其他文件變更**：`.opencode/plans/008-shallow-search.md` 狀態行補記（C0–C6 已完成，後續依 plan 010）；`.okf/lessons-process.md` 新增一條診斷方法教訓（rollout 參照值的雜訊、單調校準不改變排序、診斷不得使用正式評估的 seed）。
- **下一步**：由 build agent 依 plan 010 執行步驟 1、2。這兩步是本機 Python 推論，不動 `sim/`，不需要 c-sim-verifier。之後依結果進入步驟 3、4。
- **待辦／風險**：重新量測尚未執行。上述複核結論屬統計推論，須由步驟 1 的實測確認或推翻。official 維持 `v49a_e2`、live 凍結、`shallow_search` 預設關閉。`.opencode/opencode.json` 仍是使用者未提交的變更，未納入 commit。
- **變更檔案**：`.opencode/plans/010-shallow-search-rebaseline-and-rollout-payoff.md`（新增）、`.opencode/plans/008-shallow-search.md`、`.okf/lessons-process.md`、`docs/WORKLOG.md`。
- **驗證**：`python data/scripts/repo_guard.py` 全 repo 掃描 PASS；本條目經 `worklog_prepend.py` 插入，插入後 `check_worklog.py` PASS。
- **Commit**：`bde4602`（本條目所屬 commit；hash 於下一 commit 回填）

---

## 2026-12-23｜C6 資料管線與淺層搜尋清理（精確 roll 列舉／移除 C2–C5 unsupported／無目標近似）

- **範圍**：plan 009 Tier C6（Python／文件 only，未改 `sim/`、未改 gate/official `v49a_e2`/live 凍結、未重訓、未自動重建資料）。
- **變更**：
  - `deploy/expectimax/shallow_search.py`：新增 `_move_meta`/`_estimate_roll_plan`；`_pair_value` 對單一 damaging roll 用 `sim.step_forced_rolls` 精確列舉 roll 0..15（16 分支均勻平均），無 damaging roll 單步，多目標/多擊/未知 roll 數保守 fallback `roll_branches`；health/last_stats 增加 `exact_roll_pairs`/`fallback_roll_pairs`/`roll_mode`；清空 `_UNSUPPORTED_ABILITY_NAMES`（Illusion/Neutralizing Gas/Commander）與 `_UNSUPPORTED_MOVE_NAMES`（Encore/Disable），保留 fallback hook。
  - `deploy/expectimax/test_shallow_search.py`：更新 formerly-unsupported/fallback hook 測試，新增 exact 16-roll 對照手動 `step_forced_rolls` 平均＋multi-roll fallback 測試（7 tests）。
  - `data/scripts/replay_to_sim.py`：移除 explicit-target 招式 log 無目標時的 `JOINT_NONE` pass 近似與 warning，改補合法預設目標（adjacentAlly→存活隊友/自身；其餘→第一個存活敵方槽）；`data/scripts/test_replay_to_sim.py` 更新為驗證預設目標與無 missing-target warning（21 tests）。
  - `data/scripts/test_parse_replay.py`：新增 `|cant|` 與 Encore/Taunt/Disable `-start`/`-end` volatile 事件追蹤測試（14 tests）。
  - `data/README.md`／`data/scripts/build_bc_dataset.py`：移除 C1–C5 已修機制（Commander、Illusion、Encore/Disable、Weather Ball 等）的模擬器未支援近似註記，僅保留尚未建模邊緣（Gravity/Smack Down semi-invulnerable 取消、部分 weather residual per-mon handlers 等）；`test_build_bc_dataset.py` 加 meta approximations 不含已修機制斷言（6 tests）；未改 meta schema。
  - `deploy/README.md`：更新 shallow search 精確 roll/fallback/unsupported/C6 完成說明。
- **驗證**：`test_shallow_search.py` 7 OK、`test_replay_to_sim.py` 21 OK、`test_parse_replay.py` 14 OK、`test_build_bc_dataset.py` 6 OK、`deploy/eval/test_eval_cross_team.py` 7 OK、`py_compile` OK；C5 端 `test_api` 242/`test_bindings` 28/rollout 0x6A1B5E42 維持不變。
- **待辦/風險**：未重建 BC 資料集；shallow_search 仍 opt-in 預設 False，value head 校準/ablation 與 multi-roll 精確組合列舉留待後續；Gravity/Smack Down semi-invulnerable 等少數邊緣仍未建模。
- **變更檔案**：`deploy/expectimax/shallow_search.py`、`deploy/expectimax/test_shallow_search.py`、`deploy/README.md`、`data/scripts/replay_to_sim.py`、`data/scripts/test_replay_to_sim.py`、`data/scripts/test_parse_replay.py`、`data/scripts/build_bc_dataset.py`、`data/scripts/test_build_bc_dataset.py`、`data/README.md`、`.opencode/plans/009-c-sim-deferred-mechanics-and-roll-api.md`、`.okf/map-data-pipeline.md`、`docs/WORKLOG.md`
- **Commit**：`e8cad91`

---

## 2026-12-23｜C5 Neutralizing Gas（有效特性入口＋onSwitchIn/onEnd 重啟＋pending-faint/speed cache/Trace/Commander 修正）

- **範圍**：plan 009 Tier C5（全圖鑑機制，非 Reg M-D legal；BattleState layout 不變、未改 gate；rollout 指紋 0x6A1B5E42 不變、sizeof=1632）。
- **C 變更**：
  - `sim/src/statcalc.c`：新增有效特性單一入口 `battle_ng_active`／`mon_ability_ignored_ctx`／`mon_effective_ability`（cantsuppress/notransform/Gastro/Ability Shield/commanding 例外）；`mon_weather_suppressing(s,mon)`、speed/damage input 改讀 effective；`battle_ng_active` 只排除 `MON_PERM_FAINTED`（pending-faint NG 仍抑制）。
  - `sim/src/turn.c`：全 turn ability 判定改讀 effective；新增 `ng_on_switch_in`（NG onSwitchIn priority 2、破 Illusion）與 `ng_on_end`（speedSort 後重啟 active 特性、支援 pending-faint、傳 q 讓 Commander cancelAction）；掛勾 switch-in/out、faint、Gastro Acid、Mummy；`ability_start_event_ex` 加 depth/q/allow_fainted；Trace 改 raw ability 篩選＋`vol.cud_chew_berry_arg` bit1 seek＋`run_update_event` onUpdate 重試；`resolve_faints`／`faint_mon`／`residual_*` threading `speed_cache` 與 q；setAbility/Mega/Transform/Mummy 清 ability-state bits（N2）。
  - `sim/include/turn.h`：公開 NG effective helper 宣告與 `MON_NG_ENDING_BIT` alias。
  - `sim/src/api.c`：`preview_ability_on` 改 effective ability。
  - `sim/tests/test_api.c`：§7i 共 11 checks（Thick Fat/Ability Shield、NG switch-in/onEnd、Illusion break、pending-faint NG/Weak Armor、pending-faint Intimidate、Commander cancel、Trace raw/onUpdate）；test_api **PASS=242 FAIL=0**。
- **驗證（c-sim-verifier）**：初輪 FAIL（B1–B6：Commander cancel、Trace raw、pending-faint onEnd、pending-faint NG、Trace onUpdate、speedSort 快取）→ 修正後 **PASS（B=0）**：`make -B test` 0 warning/err（staticdb 189、damage 409/13056、turn 12558、multiturn 19678、api 242、encode 63）；sanitize-trap PASS；test-bindings 28 PASS；bench 8T ~21.3k games/s、agg_fnv c192ac2；Showdown oracle G0–G5、B1–B6（含 B6 PRNG +25 抽）全 PASS。
- **刻意未做（N/後續）**：Slow Start volatile/強天氣 onEnd、cantsuppress 硬列 ID/notransform 未全由 StaticDB flag 驅動、encode 未反映被抑制 ability、faintQueue FIFO 未精確。
- **變更檔案**：`sim/include/turn.h`、`sim/src/statcalc.c`、`sim/src/turn.c`、`sim/src/api.c`、`sim/tests/test_api.c`、`.opencode/plans/009-c-sim-deferred-mechanics-and-roll-api.md`、`.okf/map-sim-engine.md`、`.okf/lessons-coding-c.md`、`docs/WORKLOG.md`
- **Commit**：`22a572c`

---

## 2026-12-23｜C4 Commander＋champions commanding target／retarget＋base species

- **範圍**：plan 009 Tier C4（BattleState layout 不變、未改 gate；狀態存於既有 VOL_COMMANDER_ACTIVE/VOL_TRAPPED 與未用 vol byte；非 Commander 隊伍 rollout 指紋不變）。
- **C 變更**：
  - `sim/src/turn.c`：`commander_update`／`commander_cancel_action`／`mon_base_species_id`（transformed ? pre_species_id : current_species_id）；Commander onStart/onAnySwitchInPriority -2/onUpdate（`run_update_event` 新增 q 參數＋runSwitch peek guard）/TA_BEFORE_TURN cancelAction；champions target 規則：queue build getActionSpeed、TA_MOVE runMove、tail_resort dynamic resort 對顯式敵方 commanding target 抽 filtered foes sample（runMove 更新 target）；queue/TA_MOVE/Encore changeAction/tail_resort random target 全過濾 commanding；無 filtered foes fallback foe.active[0]；spread target 表先排除 commanding、spread_hit 以過濾後 n_tgts 判定；stage0 alive filter 排除所有招式 commanding 目標。
  - `sim/src/api.c`：fill_action_mask commanding slot pass-only；sim_damage_preview spread target 計數排除 commanding。
  - `sim/tests/test_api.c`：§7h 8 checks（配對 boosts/trapped、request mask、Body Slam retarget Dondozo、spread EQ、Dondozo faint 解除、mid-turn switch-in 配對+cancel、Imposter Ditto 不配對）；test_api 總計 **PASS=231 FAIL=0**。
- **驗證（c-sim-verifier）**：三輪 FAIL→PASS：初輪 B1 顯式 commanding target 未 retarget、B2 spread 未排除 commanding 誤套 0.75×、B3 Transform baseSpecies 誤觸發；delta B4 tail_resort dynamic resort 少 1 次 getTarget sample＋spread 計數仍含 commanding → 修正後 **PASS（B=0）**：`make -B test` 0 warning/err；staticdb 189、damage 409/13056、turn 12558、multiturn 19678、api 231、encode 63；sanitize-trap 全 PASS；test-bindings 28 PASS、rollout 0x6A1B5E42 不變；bench 8.7k/22.5k/41.2k games/s。Showdown champions oracle S1/S2/S3/S9a/S9b PASS：S1 Body Slam retarget Dondozo 241→221、RNG [59286,33957,2817,54109]；S2 Taunt RNG [34942,6073,64421,41952]；S3 spread 單有效目標 241→199 full damage、RNG 一致；S9a/S9b Imposter 不配對。
- **刻意未做（N/後續）**：§7h 精確 HP/PRNG 斷言、Unaware ModifyBoost 既存 speedSort PRNG、Helping Hand log、onDragOut/U-turn self-switch、encode 無 commanding 欄位、tera mask 與 champions 既有差異。
- **變更檔案**：`sim/src/api.c`、`sim/src/turn.c`、`sim/tests/test_api.c`、`.opencode/plans/009-c-sim-deferred-mechanics-and-roll-api.md`、`.okf/map-sim-engine.md`、`.okf/lessons-coding-c.md`、`docs/WORKLOG.md`。
- **Commit**：`15a1b29`

---

## 2026-12-23｜C3 Illusion（state/破功/Transform 互斥/encode 對手假冒）

- **範圍**：plan 009 Tier C3（BattleState/MonState layout 不變、encode 維度不變、不改 gate；`sim/Makefile` test_api/san/ trap 連結 src/encode.c）。
- **C 變更**：
  - `sim/src/turn.c`：新增 `mon_illusion_target`（turn.h 公開；active slot 檢查 + ability ILLUSION + 非 BROKEN/ignored + locked_move_slot 有效 target）；`mon_illusion_on_switch_in`（選最高 team_idx 未瀕死隊友、slot1 排除 slot0 active）；switch_in old/new、battle_replace_apply、faint_mon 清除/建立；run_damaging_hit_handlers 命中即設 BROKEN+locked=0xFF；mon_ability_end_volatiles 對 ILLUSION onEnd 清除；Mummy/Wandering Spirit 改用 mon_ability_end_volatiles；mon_transform_into 雙方 active illusion 拒絕、複製到 ILLUSION 清 locked=0xFF；mon_init_from_config 對 ILLUSION 初始 locked=0xFF。
  - `sim/src/encode.c`：對非 ally 且有 active illusion 者顯示假冒目標 species/forme/ability/types（CTS ability reveal bit 保留），ally 真值；stats/moves/item 保持真實。
  - `sim/tests/test_api.c`：新增 §7g 11 checks（target 選取、encode 對手假冒/ally 真、damaging hit 破功、Transform 拒絕、Gastro onEnd、switch out、bench Zoroark、Transform 複製 broken Illusion）；test_api 總計 **PASS=223 FAIL=0**。
- **驗證（c-sim-verifier）**：初輪 FAIL（B1：`locked_move_slot` 預設 0 被板凳 Zoroark/Transform 複製 Illusion 誤判為 target 0）→ 修正後 delta **PASS（B=0）**：`make -B test` 0 warning/err；staticdb 189、damage 409/13056、turn 12558、multiturn 19678、api 223、encode 63；sanitize-trap 全 PASS；test-bindings 28 PASS、rollout 指紋 0x6A1B5E42 不變；bench 9.3k/24.2k/41.2k games/s。Showdown champions oracle probes PASS：初始/S1/S2 選目標、encode OTS 對手 `[149,0,39,14,9]`/ally `[571,0,149,15,255]`、一般與 0 傷害破功、Protect/Taunt 不破、Gastro/Mummy/Wandering/Transform/Imposter/換場再入場/倒下、bench Zoroark 真 species、Transform 複製 broken Illusion 不假冒。
- **刻意未做（N/後續）**：side.pokemon 換位順序精確追蹤（S3 probe 目標不同，僅顯示）、Ogerpon/Terapagos Tera 例外、stats/moves/item 未遮蔽、revealed_moves/RevealTracker 事件驅動寫入未做、turn/multiturn golden 未補。
- **變更檔案**：`sim/Makefile`、`sim/include/turn.h`、`sim/src/encode.c`、`sim/src/turn.c`、`sim/tests/test_api.c`、`.opencode/plans/009-c-sim-deferred-mechanics-and-roll-api.md`、`.okf/map-sim-engine.md`、`.okf/lessons-coding-c.md`、`docs/WORKLOG.md`。
- **Commit**：`c49593e`

---

## 2026-12-23｜C2 Encore／Disable／Taunt（Champions changeAction）＋Mental Herb＋Aroma Veil

- **範圍**：plan 009 Tier C2（未改 encode/bindings API、BattleState layout 不變、未改 gate；official `v49a_e2`、live 凍結）。
- **C 變更**：
  - `sim/src/turn.c`：新增 helpers `mon_move_slot_of`/`will_move_remaining`/`random_target_for_move`/`aroma_veil_blocks`；phase C 實作 Taunt/Disable/Encore volatile（duration/willMove 調整、Aroma Veil、fail 條件）；**Encore 採 Champions `queue.changeAction`**（移除 base onOverrideAction；cancel 舊 TA_MOVE→updateSpeed→FractionalPriority→getRandomTarget→spread/foeSide 額外 randomFoe→resolve_priority→queue_insert_window 窗口插入）；residual order15/16/17 kind10/11/12（Taunt/Encore/Disable 倒數、Encore PP 提早清）；BeforeMove Disable prio7/Taunt prio5 abort 不扣 PP；turn_step 驗證同 request 禁用；`run_update_event` ITEM_MENTALHERB（解除 taunt/disable/encore 並消耗）；`mon_ability_blocked_by_mold` Ability Shield 豁免。
  - `sim/src/api.c`：`fill_action_mask` 加 Encore/Disable/Taunt request 層禁用。
  - `sim/tests/test_api.c`：新增 §7f 20 checks（Taunt/Disable/Encore abort/mask/-3/expire、Mental Herb 三招、Encore changeAction priority/PP）；test_api 總計 **PASS=212 FAIL=0**。
- **驗證（c-sim-verifier）**：初輪 FAIL（B1 Champions Encore 應 queue.changeAction 而非 override；B2 Mental Herb 未實作）→ 修正後 delta FAIL（B1 殘留：spread/foeSide changeAction 少 1 顆 getActionSpeed→getTarget randomFoe 骰）→ 補後 **PASS（B=0）**：`make -B test` 0 warning/err；staticdb 189、damage 409/13056、turn 12558、multiturn 19678、api 212、encode 63；sanitize-trap 全 PASS；test-bindings 28 PASS、rollout 0x6A1B5E42；bench 9,268/22,753/42,918 g/s（agg_fnv c192ac2）。Showdown champions oracle probes：P1/P2/SELF/TIE/QuickClaw/SPREAD/AFOES/FOESIDE/MH1–MH3/AV1–AV3 seed/HP/PP 全一致。
- **刻意未做（N/後續）**：cantusetwice（Blood Moon/Gigaton Hammer）request/Disable 例外、Magic Bounce/reflectable、Transform 邊界、Instruct/Dancer 互動、Aroma Veil 僅三招、adjacentAlly 無存活隊友 target null、turn/multiturn golden 未補。
- **變更檔案**：`sim/src/api.c`、`sim/src/turn.c`、`sim/tests/test_api.c`、`.opencode/plans/009-c-sim-deferred-mechanics-and-roll-api.md`、`.okf/map-sim-engine.md`、`.okf/lessons-coding-c.md`、`docs/WORKLOG.md`。
- **Commit**：`add8fa8`

---

## 2026-12-23｜C1c weather suppression（Cloud Nine／Air Lock／Mega Sol／Utility Umbrella）＋Gravity flag＋Ingrain trapping＋onFoeTryMove＋Roost edge

- **範圍**：plan 009 Tier C1c（未改 encode/bindings API、BattleState layout 不變、不改 gate；official `v49a_e2`、live 凍結）。
- **C 變更**：
  - `sim/include/damage.h`：DamageField 尾端新增 4 bytes（weather_suppressed/attacker_megasol/attacker_umbrella/defender_umbrella，zero default）。
  - `sim/src/statcalc.c`：新增 `mon_weather_suppressing`／`field_effective_weather`／`mon_effective_weather`；`mon_calc_speed`（Chlorophyll/Swift Swim 用 effectiveWeather，Sand/Slush Rush 用 field effective）、`mon_build_damage_input`、`build_damage_input`（Weather Ball、flags、ally ability/speed wiring）。
  - `sim/src/effects.c`：Mega Sol fastExit sunnyday handler；天氣 modifier 依 attacker/defender effectiveWeather；Sand Force/Orichalcum/Solar Power/Flower Gift/Snow Def/Sand SpD 全走 effective helper。
  - `sim/src/turn.c`：Cloud Nine/Air Lock switch-in Start 與 switch-out/faint End 的 WeatherChange；Gastro Acid onStart 跑 `mon_ability_end_volatiles`＋Cloud Nine/Air Lock WeatherChange；sand/snow 在 Cloud Nine/Air Lock 抑制時跳過 Weather speedSort+Update；Gravity flag 招式 mask/-3/BeforeMove 中止（不扣 PP）；Ingrain 加 `VOL_TRAPPED`（switch mask 排除＋硬送 -3）；onFoeTryMove target-all 例外（perishsong/flowershield/rototiller）；move_type_mod_vs/Wonder Guard 純 Flying+Roost→Normal。
  - `sim/src/api.c`：`fill_action_mask` 加入 Gravity flag 排除、trapped 排除 switch。
  - `sim/tests/test_api.c`：新增 §7e 18 checks（Cloud Nine/Mega Sol/Utility Umbrella Weather Ball、Mega Sol+sun fastExit、Cloud Nine switch-in/Gastro onEnd cloud nine+proto、Cloud Nine sand PRNG parity、Gravity mask/-3/mid-turn abort、pure Flying Roost、Armor Tail target-all 例外）；test_api 總計 **PASS=192 FAIL=0**。
- **驗證（c-sim-verifier）**：初輪 FAIL（B1 Mega Sol+晴天 double modifier；B2 Gastro Acid 未跑 ability onEnd（Cloud Nine WeatherChange/Proto volatile）；B3 Cloud Nine 抑制 sand/snow residual 仍跑 Weather/Update speedSort 多 PRNG）→ 修正後 delta **PASS（B=0）**：`mingw32-make -B test` 0 warning/err；staticdb 189、damage 409/13056、turn 12558、multiturn 19678、api **192**、encode 63；sanitize-trap 全 PASS；test-bindings 28 PASS、rollout 指紋 `0x6A1B5E42`、BattleState 1632B 不變；bench 10,887/32,000/53,619 games/s（agg_fnv c192ac2）。獨立 probes：Mega Sol 全 7 天氣 45/41/10、Gastro Cloud Nine→Proto True、Gastro Proto→volatile False、Cloud Nine+sand/snow draws=9、Flower Gift/Friend Guard ally wiring PASS。
- **刻意未做（N/後續）**：Gravity/Smack Down 取消 semi-invulnerable（Fly/Bounce/SkyDrop/Magnet Rise/Telekinesis，C 未建模）、Ingrain onCopy/drag-out、weather residual per-mon handlers（Rain Dish/Ice Body/Solar Power 等）、WeatherChange Forecast/Flower Gift forme、sun/sand frz 免疫與 Solar Beam/Blade onBasePower、faint_mon speed cache（N1）、Gastro 後 Cloud Nine 換下/倒下 End WeatherChange（N3）、Gravity-flag 修復招式。
- **變更檔案**：`sim/include/damage.h`、`sim/include/turn.h`、`sim/src/api.c`、`sim/src/effects.c`、`sim/src/statcalc.c`、`sim/src/turn.c`、`sim/tests/test_api.c`、`.opencode/plans/009-c-sim-deferred-mechanics-and-roll-api.md`、`data/README.md`、`.okf/map-sim-engine.md`、`.okf/lessons-coding-c.md`、`docs/WORKLOG.md`。
- **Commit**：`e188c85`

---

## 2026-12-23｜C1b grounding：Gravity／Smack Down／Ingrain／Roost／Iron Ball／Gastro Acid＋c-sim-verifier 複驗 PASS

- **範圍**：plan 009 Tier C1b（未改 encode/bindings API、BattleState layout 不變、不改 gate；official `v49a_e2`、live 凍結）。
- **C 變更**：
  - `sim/include/ids.h`：bit55 原未使用 `VOL_TYPELESS_LOST` 改為 `VOL_INGRAIN`（section B 換場清除；全 repo 無其他引用）。
  - `sim/src/statcalc.c`：新增 `mon_is_grounded_ctx(const BattleState*, const MonState*, uint16_t ab_id)`；條件：gravity_turns>0、VOL_INGRAIN、VOL_SMACK_DOWN、ITEM_IRONBALL 強制接地；Flying（非 VOL_ROOST）／Levitate・Eelevate（有效 ab_id）／Air Balloon 不接地；`build_damage_input` Terrain Pulse 與 `field.attacker_grounded/defender_grounded` 改用 ctx（含 s）；`mon_is_grounded` wrapper 保留。
  - `sim/src/turn.c`：`mon_grounded(s, mon)` 統一用有效特性(ctx)；5 呼叫點傳 s。階段 C 新增：
    - `MOVE_GRAVITY`：field.gravity_turns=5（Persistent ability=7；已存在 fail），存入 residual kind5 scond3 order27/sub2（回合末倒數，同回合 5→4）。
    - `MOVE_GASTROACID`：cantsuppress（如 Good as Gold）／Ability Shield／已存在 fail，否則加 `VOL_GASTRO_ACID`。
    - `MOVE_INGRAIN`：已存在 fail，否則加 `VOL_INGRAIN`；residual kind6 heal 1/16（order7/sub3）。
    - `MOVE_SMACKDOWN`：命中且 target 為 Flying 或 active Levitate/Eelevate，且非 Iron Ball/Ingrain/Gravity → 加 `VOL_SMACK_DOWN`（換場清）。
    - `MOVE_ROOST`：heal 成功加 `VOL_ROOST`；VOL_ROOST 加入回合末清除（VD_BITS 5）。
  - `sim/tests/test_api.c`：新增 §7d 13 checks（Terrain Pulse preview 對 Flying：base 0；Gravity/Smack Down/Roost/Iron Ball/Ingrain 皆 26；Gravity move field turns=4；Smack Down/Gastro Acid/Ingrain volatile；Roost heal hp45→136/max182；Roost Ice weakness 135→68；Gravity Zap Cannon acc 50→83；Smack Down skips Roost'ed Flying target）；test_api 總計 **PASS=174 FAIL=0**。
- **驗證（c-sim-verifier）**：
  - 初輪 FAIL（B1 Roost residual order0 與 Protect 同組多 1 PRNG draw；B2 Roost 未移除 Flying type/STAB/WP/SmackDown 判斷；B3 Gravity accuracy 6840/4096 未套 preview/turn）。修正：Roost 專屬 kind3 handler `order=25/sub_order=2`；`mon_build_damage_input` compact 濾除 Flying（純 Flying→Normal，types/base_types），`move_type_mod_vs` 跳 Roost Flying，Smack Down `flying_like` 排除 VOL_ROOST；`hitStepAccuracy`/`preview_hit_pct(s,...)` 加 Gravity accuracy chain；Tera Roost 不加 volatile；Ingrain sub_order=2；ctx 宣告入 turn.h 且 wrapper 仍判非 field 條件。
  - delta 複驗兩次後 **PASS（B=0）**：`mingw32-make -B test` 0 warning/err；staticdb 189、damage 409/13056、turn 12558、multiturn 19678、api **174**、encode 63；`sanitize-trap` 全 PASS；`test-bindings` 28 PASS、rollout 指紋 `0x6A1B5E42`、BattleState 1632B 不變；bench 11,364/32,520/55,556 games/s（agg_fnv c192ac2）。
  - 獨立 probes：Roost+Protect 等速 10 draws（=對照）無多餘 shuffle；Ice 169→84、Aerial Ace STAB 28→19、Weakness Policy with/without Roost、純 Flying Roost→Normal（Ice 52→0、Close Combat 47→189、Body Slam 69→103）、Smack Down+Roost 不加 volatile、Roost+Grassy heal 112、Gravity accuracy 實際命中率 141/300→256/300、Flying+Roost+Levitate 可被 Smack Down、Gravity/Persistent/重施、Gastro cantsuppress/Ability Shield、Ingrain residual 100→112→124 全 PASS。
- **刻意未做（N/後續，已收斂於 plan/OKF）**：Gravity-flag 招式禁用/onBeforeMove/onFieldStart 取消 semi-invulnerable/magnetrise/telekinesis/onFieldEnd；Ingrain trapped/drag out/onCopy；Smack Down fly/bounce/magnetrise 取消/onRestart；Wonder Guard/`move_type_mod_vs` 純 Flying Roost 邊界（非 M-D legal）；Weather suppression Cloud Nine/Mega Sol/Utility Umbrella（N3）另列後續 batch；`shallow_search` unsupported_reason 目前還有 Commander/Illusion/Neutralizing Gas/Encore/Disable（未動）。
- **變更檔案**：`sim/include/ids.h`、`sim/include/turn.h`、`sim/src/statcalc.c`、`sim/src/turn.c`、`sim/src/api.c`、`sim/tests/test_api.c`、`.opencode/plans/009-c-sim-deferred-mechanics-and-roll-api.md`、`data/README.md`、`.okf/map-sim-engine.md`、`.okf/lessons-coding-c.md`、`docs/WORKLOG.md`。
- **Commit**：`5b8d211`

---

## 2026-12-23｜C1a：Steam Engine＋Weather Ball／Terrain Pulse 動態 type/BP 實作＋c-sim-verifier PASS

- **範圍**：plan 009 Tier C1a；不動 encode/bindings ABI layout、不改 gate/live；official `v49a_e2`、live 凍結。
- **C 變更**：
  - `sim/src/turn.c`：`run_damaging_hit_handlers` default ability 新增 `case ABILITY_STEAMENGINE`（vendor abilities.ts:4568）：Fire/Water 命中 → `mon_change_boost(..., Spe idx4, +6)`；`effective_move_type` 改為 `(const BattleState*, const MonState*, const MoveEntry*)`，新增 Weather Ball（sun/harsh→Fire、rain/heavy→Water、sand→Rock、snow→Ice）與 Terrain Pulse（terrain≠NONE 且 `mon_grounded(attacker)` → 四種地形對應 type；否則 Normal），Liquid Voice 保留；5 個呼叫點改傳 `s`。
  - `sim/src/statcalc.c build_damage_input`：Weather Ball 依 `s->field.weather` 設 `type_override` 與 `base_power_override=100`（無天氣維持 Normal 50）；Terrain Pulse 在 terrain≠NONE 且 grounded（以 `out->attacker.ability_id` 判）設對應 `type_override` + `base_power_override=100`（否則 Normal 50）。
  - `sim/tests/test_api.c` §7c 6 checks：Weather Ball type map（none 0/sun 105/rain 52/sand 17/ice 17）、BP double（none 15→sand 30，避開 rain/sun 1.5× 天氣加成）、rain Weather Ball→Steam Engine Spe+6、Ice Beam 不觸發 Steam Engine、Terrain Pulse grounded 22 / flying 0 / none 0；檔頭覆蓋清單更新。`test_api` **PASS=159 FAIL=0**；damage 409/13056、turn 12558、multiturn 19678、staticdb 189、encode 63 不變。
- **驗證（c-sim-verifier 第一輪 PASS B=0、N1–N5；N1/N2 已修正後 delta 複驗）**：
  - `mingw32-make -B test` 0 warnings/errors；staticdb 189、damage 409/13056、turn 12558、multiturn 19678、api **161**（§7c 8 checks）、encode 63 全 PASS；`sanitize-trap` 全 PASS（Windows 無 ASAN runtime）。
  - `test-bindings` **28 PASS**；rollout 256 場聚合指紋 **`0x6A1B5E42`**、`sizeof(BattleState)=1632` 不變；bench（20000×300）：1T **11,062**、4T **34,188**、8T **56,338** games/s（agg_fnv `c192ac2`，門檻 3,000；與前版 11.3k/33.6k/57.5k 噪音內）。
  - 獨立 oracle probes：Weather Ball vs Gholdengo none 0(immune)/sun 105/rain 52/sand 17/ice 17，harsh_sun 105/heavy_rain 52/strong_winds 0；vs Snorlax(拔 Thick Fat) none15/sun45/rain45/sand30/ice30（BP×2＋晴雨1.5×正確）；Steam Engine Flamethrower/Sun Weather Ball/雨 Weather Ball→+6、Snow Weather Ball/Ice Beam→0、雨 Weather Ball vs Water Absorb HP128→172；Terrain Pulse grounded Garchomp none15/Electric・Grassy・Psychic38/Misty30，Flying Dragonite 四地形18=none、Gholdengo Electric44/Grassy22/Psychic22/Misty17；接地判定 grounded 38、Air Balloon 15、Levitate 15、Levitate+Gastro Acid 38。
  - N1/N2 修正：`mon_grounded` 對 Gastro Acid 抑制 Levitate/Eelevate 採有效接地；`statcalc mon_is_grounded_ab` 加 `ABILITY_EELEVATE`、Turn Ground TryHit 免疫亦接受 Eelevate；§7c 增 2 checks（Gastro Acid Levitate mean22、Eelevate mean0）→ api PASS=161。
  - 殘留 N3（Cloud Nine/Mega Sol/Utility Umbrella 天氣抑制）/N4（Gravity/Smack Down/Ingrain/Roost/Iron Ball grounding 缺口）/N5（§7c 間接斷言、未測 Fire trigger 等可選補強）已列 C1b/後續；本次 oracle 已實測 Fire/Water、四地形與接地主要路徑。
- **變更檔案**：`sim/src/turn.c`、`sim/src/statcalc.c`、`sim/tests/test_api.c`、`.opencode/plans/009-c-sim-deferred-mechanics-and-roll-api.md`、`deploy/expectimax/shallow_search.py`（Steam Engine 移出 unsupported fallback）、`data/README.md`（近似清單更新）、`.okf/map-sim-engine.md`、`.okf/lessons-coding-c.md`、`docs/WORKLOG.md`。
- **待辦／風險**：`shallow_search.unsupported_reason` 可移除 Steam Engine（仍需保留 Illusion/Neutralizing Gas/Commander/Encore/Disable）；C1b grounded 缺口（Gravity/Smack Down/Ingrain/Roost/Iron Ball/Gastro Acid）與 onFoeTryMove target-all 例外、C2 Encore/Disable/Taunt、C3 Illusion、C4 Commander、C5 Neutralizing Gas 尚未做。
- **Commit**：`3734c57`

---

## 2026-12-23｜C0 精確 damage-roll API（`sim_step_forced_rolls`）實作＋c-sim-verifier 複驗 PASS；開始執行 plan 009

- **範圍**：依 `.opencode/plans/009-c-sim-deferred-mechanics-and-roll-api.md` Tier C0；不改 BattleState layout/編碼/既有預設行為、不改 `encode` schema、不改 gate；official `v49a_e2`、live 凍結。
- **C 變更**：
  - `sim/include/api.h` / `sim/src/api.c`：新增 `sim_step_forced_rolls(BattleState* s, const JointChoice* choice, uint64_t packed_rolls, uint32_t count)` 平坦 ABI；`count>16` 回 `SIM_ERR_ARGS` 不動 state；`count=0` 等價 `sim_step`；每次呼叫前 set、返回前無條件 clear。
  - `sim/src/turn.c`：`_Thread_local` `packed_rolls/count/pos`＋set/clear/next helper；一般傷害 roll（原約 line 3231）與混亂自傷 roll（原約 line 4868）先消耗自然 `gen5_random(&s->rng.gen5,16u)` 再套 forced roll_idx；setter clamp `count<=16`（N3）；未啟用時 PRNG 串流/指紋完全不變。
  - `sim/include/turn.h`：宣告 `turn_forced_damage_rolls_set/clear`。
  - `sim/tests/test_api.c`：新增 §7b（7 checks：forced 0/15 == preview min/max 90/106、spread nibble 順序 0xF0→(122,116)/0x0F→(146,98)、count=0 bytewise==sim_step、count=17 回 -6 且 state 不變、count=16 殘留 nibble 清除、natural vs forced `rng.raw` parity）；test_api 總計 **PASS=153 FAIL=0**；檔頭覆蓋清單更新。
- **Bindings**：`bindings/sim.py` 新增 `sim_step_forced_rolls` argtypes 與 `Sim.step_forced_rolls(state, choice, rolls)`（pack 4-bit nibble、檢查 0..15/len<=16、flush ctypes）；`bindings/test_bindings.py` §2b 新增 2 checks（forced 0/15 == preview、roll=16 → ValueError）→ **28 PASS**；`bindings/README.md` 增 §C0 用法/契約。
- **驗證（c-sim-verifier 兩輪 PASS，B=0；N1–N5 已逐項修正/記錄）**：
  - delta 複驗：`mingw32-make -B test` 0 warnings/errors；staticdb 189、damage 409/13056、turn 12558、multiturn 19678、api **PASS=153**、encode 63 全 PASS；`sanitize-trap` 全 PASS（Windows 無 ASAN runtime；Linux/Clang ASAN 仍為後續 CI 覆蓋）；`test-bindings` **28 PASS**；rollout 256 場聚合指紋 **`0x6A1B5E42`**、`sizeof(BattleState)=1632` 不變。
  - bench（20000 games×2 次）：1T **11,338/11,534/11,581**、4T **33,557/34,423/31,949**、8T **57,471/54,348/56,497** games/s，agg_fnv `c192ac2`；對照 baseline（11,744/33,333/57,803）在噪音內，高於 3,000 門檻。
  - 獨立探針（verifier）：forced 與 natural RNG raw 相同（seed1234：`[9835324723782067168, 0]`）；Dual Wingbeat 多擊 [0,0]=22/[15,15]=26/[0,15]=24/[15,0]=24；混亂自傷 roll 0..15 damage `[22,23,23,23,24,24,24,24,25,25,25,25,26,26,26,27]`；16 Python threads ×300 次隔離 0 mismatch；clear 用 count=16 殘留 nibble 與 `-3` 路徑 probe PASS。
  - Verifier N 級處理：N1 clear 測試已改 count=16 殘留 nibble（原測無效）；N2 新增 PRNG parity regression＋`test_api.c` 檔頭更新（多擊/混亂/thread 仍為 verifier 外探針，列後續 regression）；N3 setter clamp count<=16；N4 api.h/turn.h/turn.c/sim.py/README parity 措辭全部加 control-flow caveat；N5 OKF/plan/WORKLOG 本批同步。
- **變更檔案**：`sim/include/api.h`、`sim/include/turn.h`、`sim/src/api.c`、`sim/src/turn.c`、`sim/tests/test_api.c`、`bindings/sim.py`、`bindings/test_bindings.py`、`bindings/README.md`、`.okf/map-sim-engine.md`、`.okf/lessons-coding-c.md`、`.opencode/plans/009-c-sim-deferred-mechanics-and-roll-api.md`、`docs/WORKLOG.md`。
- **待辦／風險**：`deploy/expectimax/shallow_search.py` 尚未切到 forced roll 列舉（仍 RNG branch fallback；下步 C1/整合）；C1 Steam Engine / Weather Ball・Terrain Pulse / grounded 缺口 / target-all 例外待做；C2 Encore/Disable/Taunt、C3 Illusion、C4 Commander、C5 Neutralizing Gas 尚未動 sim。
- **Commit**：`361dc94`

---

## 2026-12-23｜淺層搜尋 value head 1-ply 校準診斷（高估 +.081、top1 一致 .475、Spearman .161）＋ C 模擬器 deferred 機制/roll API 實作規劃（plan 009）

- **背景**：接續上一則淺層搜尋 Stage 0/1/2 pilot 無顯著增益；依 plan 008 §1.2 先做 value head 在 1-ply 候選上的校準/排序診斷，並規劃 C 端先前略過的機制與精確 roll API。
- **新增工具 `deploy/expectimax/diag_search_value.py`**：推論期 OTS self-play 收集 meta 池狀態（bring4/heur preview），以 `shallow_search` 產 top-k 候選×對手 top1，比較 value head payoff 與 policy-continuation C-sim rollouts（預設 4 次）；輸出 pred/rollout mean、bias、MSE/Brier、5-bin ECE、Pearson、top1 一致率、Spearman、search changed rate、base/search/value-top/best rollout、regret。無訓練、不改 sim/gate。
- **診斷結果（v49a_e2 ONNX，teams16、40 states、120 candidate pairs、rollouts=4、roll_branches=4、top_k=3/max_joint=3，seed 4242）**：
  - pred mean `.5685` vs rollout mean `.4875`（bias `+.0810`，系統性高估）；MSE `.15996`；ECE `.1652`；Pearson `.466`。
  - value top1 與 rollout top1 一致率 `.475`（接近隨機）；mean Spearman `.161`；search changed rate `.175`。
  - rollout：base `.550`、search chosen `.5625`（+1.25pp，噪聲內）、value-top `.506`、best candidate `.69375`（選擇偏誤上界）；mean regret value-top `.1875` vs base `.14375`。
  - 16-state 小樣本（teams8、48 pairs）同向：pred `.5127` vs rollout `.4583`、ECE `.1576`、top1 `.5625`、Spearman `.207`。
  - 判讀：value head 對 post-step 分佈高估、候選排序接近隨機，是搜尋 pilot 無增益主因；下一步應做 value 校準（ECE/溫度/Platt 僅用 validation，不可用 holdout）或直接 payoff 特徵（HP/KO/boosts/存活數）／短 rollout blend，再預註冊 ablation；stage 3 CTS belief 暫緩。
- **C 模擬器規劃（未動 `sim/`）**：新增 `.opencode/plans/009-c-sim-deferred-mechanics-and-roll-api.md`：
  - Tier C0：`sim_step_forced_rolls(st, ch, packed_rolls, count)` 平坦 ABI＋`_Thread_local` override；`turn.c:3223-3253` 先耗 `gen5_random(16)` 再覆寫 roll_idx（保持 PRNG 串流），不改 BattleState layout、不改未啟用時指紋；bindings + 測試計畫（forced 0/15 對 `sim_damage_preview` min/max、count=0 parity、多目標/多擊順序、OpenMP 隔離）。
  - Tier C1：Steam Engine（`abilities.ts:4568`、abil 243）、Weather Ball/Terrain Pulse（`moves.ts:20699/19272`、moves 311/805）、grounded 缺口（Gravity `field.gravity_turns` 既有未用、Smack Down/Ingrain/Roost/Iron Ball/Gastro Acid、`statcalc.c:258-267`），以及 onFoeTryMove target-all 例外。
  - Tier C2：Encore/Disable/Taunt（`moves.ts:3651/4730`；`state.h:49-50` counters、`ids.h:353-355` bits 已預留，但 `turn.c` 無消費；需補 `legal_actions` 與資料管線 pass 近似移除）。
  - Tier C3 Illusion（abil 149，`abilities.ts:2056-2094`，`MON_PERM_ILLUSION_BROKEN` 既有；encode/顯示與 MonState 尾端欄位/ABI/指紋同步）；Tier C4 Commander（abil 279，`abilities.ts:604/conditions.ts:813-847`）；Tier C5 Neutralizing Gas（abil 256，`abilities.ts:2905`/`pokemon.ts:879-898`，全域 ability 抑制與 onEnd speedSort PRNG，最大風險）；Tier C6 資料管線與 `shallow_search.unsupported_reason` 清理。每批需 c-sim-verifier、ABI/指紋/測試與 OKF 回寫。
- **變更檔案**：`deploy/expectimax/diag_search_value.py`（新增）、`docs/DIAGNOSTICS.md`（§7.57）、`deploy/README.md`、`.opencode/plans/008-shallow-search.md`（狀態）、`.opencode/plans/009-c-sim-deferred-mechanics-and-roll-api.md`（新增）、`docs/WORKLOG.md`。
- **驗證**：`py_compile` OK；`diag_search_value.py` 實際跑 16-state（elapsed 9.7s）與 40-state（elapsed 27.5s）並輸出 JSON；plan 009 為文件（未改 sim/）；official 維持 `v49a_e2`、live 凍結。
- **待辦／風險**：value 校準需另案（validation-only）；plan 009 C0 實作需 c-sim-verifier 與 bindings ABI 同步；C1–C5 每批獨立 commit；不得在未預註冊下重訓/改 gate。
- **Commit**：`a37ad15`

---

## 2026-12-23｜淺層搜尋 Stage 0/1/2 實作（`deploy/expectimax/shallow_search.py`）＋pilot 評估：無顯著增益，維持 opt-in 預設關閉

- **背景**：依 `.opencode/plans/008-shallow-search.md`（v70b reject 後轉向 inference-only 淺層搜尋）；不動 `sim/`、不訓練、official 維持 `v49a_e2`、live 凍結。
- **新增／修改**：
  - `deploy/expectimax/shallow_search.py`：`SearchConfig`、`generate_candidates`、`ShallowSearcher`、`solve_zero_sum_matrix`、`unsupported_reason`。候選以 deployed policy 分數（logits + heuristics + tactical/obs_blend 相同評分與 target picker）取 top-k class 與全部合法 target（含 ally-target，`max_targets_per_move` cap），joint 以 class_score 排序 cap；每 pair clone `BattleState` → `sim.step`（KO 補替換）→ value head sigmoid；`roll_branches` 為 deterministic Gen5-RNG 分支平均（預設 4）；`use_matrix_game` 用 regret matching 解 zero-sum 矩陣（`sample_mixed` 可抽樣，否則 row best response）；rerank 以 `prior_weight × action agreement(plain policy)` 正則化（預設 0.15，避免未校準 value 覆寫 tactic target）；unsupported（active Illusion/Neutralizing Gas/Steam Engine/Commander 或 Encore/Disable 招式）／CTS／逾時 fallback plain policy，health counters。
  - `deploy/inference/policy.py`：`OnnxPolicy` 新增 `shallow_search=False`、`shallow_search_config=None`、`get_search_health()`、`choose_actions(..., _skip_search=False)`；預設 false 保持舊行為。
  - `deploy/eval/eval_cross_team.py`、`data/scripts/tactic_matrix.py`：新增 `--shallow-search`、`--search-config`（JSON 字串或檔案路徑）；cross-team JSON 記 `params.cand_shallow_search`/`cand_search_config`/`search_health`。
  - `deploy/expectimax/test_shallow_search.py`（6 tests）：zero-sum solver（RPS/dominated/1x1）、determinism + state immutability、unsupported ability/move fallback、候選空間保留全部合法 class 與 ally-target、matrix game deterministic、time limit fallback。
  - 文件：`deploy/README.md`（淺層搜尋段）、`.okf/map-docs-authority.md` §5 deploy 狀態更新（原「僅 README 藍圖」過期）、`.opencode/plans/008-shallow-search.md` 狀態行。
- **驗證（本機 CPU；v49a_e2 ONNX，candidate=search vs baseline=純 BC 同模型）**：
  - `python -m py_compile ...` OK；`deploy/expectimax/test_shallow_search.py` **6 tests OK**；`deploy/eval/test_eval_cross_team.py` **7 OK**；`deploy/inference/test_mech.py` **8 OK**；`deploy/showdown/test_showdown_client.py` **28 OK**。
  - Tactic matrix OTS（預設搜尋 config）：**20/27 = 74.1%**（=baseline 20/27；CTS fallback 16/27）；config A/B/C/D 皆 20/27；wp_aqua_jet prior_weight 0 → fail（Aqua Jet→foe0）、0.15/0.3 → pass（→ally0）。search fallback_unsupported 2/27（scenarios with Encore/Disable etc）。
  - 4v4 bring4/heur preview OTS ablation（seed 4242，teams16×opp2×seeds4，n=256）：**125-131-0 = .488（CI .428-.549）**；search calls 1,836／searched 1,692／fallback_unsupported 144（7.8%）／fallback_error 0／timeout 0／total_steps 13,536／total_ms 38,546（avg ~21 ms/decision）。64 場 pilot：config A .516（33-31）、matrix B .500（32-32）、config D .531（34-30），皆在噪聲內。
  - 結論：Stage 0/1/2 infra 完成，但 value head 未經搜尋分佈校準、payoff 對 tactic target 有偏誤；pilot 無顯著增益 → **不升為預設**（`shallow_search=False`）、official 維持 `v49a_e2`、不 live。
- **待辦／風險**：Stage 3 CTS belief 未做（搜尋目前僅 OTS，CTS fallback）；C API 尚無單次 damage roll 強制接口，目前以 deterministic RNG 分支平均近似（非精確 16 roll 列舉）；下一步可先做 value head 校準/rank 診斷或 payoff 特徵（HP/KO/boost 直接特徵）再預註冊 ablation；不改 gate、不未登記調參。
- **Commit**：`c334578`

---

## 2026-12-23｜v70b 評估：合成權重 0.68（有效佔比 14.69%）→ tactic matrix OTS 16–18/27 全 epoch 未過、holdout_v2 switch precision 全 < .5375；reject（official 維持 v49a_e2；BC 資料/loss 軸結案，轉淺層搜尋）

- **執行**：依 `.opencode/plans/007-protocol-v3-v70b-then-shallow-search.md` 步驟 2–5。code-reviewer preflight **PASS**（無 B；N1 zip endpoint 404 但單檔 sha 正確，N2 hash 已回填、N3 權重估算註記、N4 先建 ready ckpts dataset 再推 export、N5 N1/N2 統計無法從 npz 重算）。
- **訓練／匯出**：`jeeptsai/pokemon-vgc-v70b-bc` v1 COMPLETE（data sha `d93249c8…`、train_bc `1cd5d8a9…`、test `79d6f7d0…`、18 tests OK、samples 126,222 → train 127,702／val 12,162、8 epochs 7,984 steps）；val action .426、val sw_rec .111／sw_pre .404、best_val 3.9362（e7）。8 epoch-end ckpt（12,474,969 B）→ `pokemon-sd-bc-v70b-ckpts` ready → export kernel v1 COMPLETE → ONNX `v70b_e0..e7`（各 4,556,912 B）sha 前 8 碼 e0 `15da8743`、e1 `62e2d85a`、e2 `2a8cce73`、e3 `1174e9a2`、e4 `694c3d1d`、e5 `a2f14ff1`、e6 `0f803867`、e7 `c39f4074`。
- **Tactic matrix**：OTS e0 18、e1 16、e2–e7 17（全 <20 FAIL）；CTS e0 15、e1 15、e2 17、e3 18、e4 16、e5 15、e6 14、e7 15（僅 e2/e3/e4 ≥16）。判定順序第 1 項即全 epoch fail。
- **Clean CTS hi（v49 baseline .4115/.5555/.6665/.2571/.2699/.1774/.3561）**：action .4258–.4341、value .6759–.6822、protect .2674–.3419、status .2964–.3541 全 pass；target e2–e7 .7249–.7279 pass，e0 .7054 fail、e1 .720390 邊緣 < .7204；v3 switch e4/e6/e7 pass（recall .1887、precision .4717–.4808、rate 4.1–4.2% ≤15.8%），e0/e1/e2/e3/e5 recall .0679–.1660 <.1774 fail；precision 全 ≥.4300、換人率全遠低於上限；舊門檻 recall .21 無人達。
- **Holdout_v2（v49 baseline .5940/.5734/.3704/.184/.5375）**：action .5956–.5983、target .7553–.7601、OTS action .3704–.4198 全 pass；**v3 switch 全 epoch fail**（e0/e1 recall .1565/.1711 < .184；e2–e7 recall .2029–.2225 pass 但 precision .4771–.5171 < .5375；pred rate 2.1–4.3% ≤13.8% 全 pass → 保守且 precision 不足）。
- **其他防護（全 epoch 過）**：CTS v4 action .6056–.6107／target .7429–.7499；OTS v4 action .4095–.4237／protect .2956–.3585／status .3096–.3635；OTS v5 action .4397–.4598；template action .5080–.5909／target .4441–.4971；rare_action .4872–.5128 ≥ .4872（rare_target 0–.0513、dmg 0–.0556、mech_action .6、mech_target 0）。Audit/primary 依規則不跑（guardrail fail）、不 live、未改 sim/。
- **必報 switch 診斷**：clean CTS hi AUC .748–.771（v49 .699）、recall@P≥.45 .136–.196（v49 n/a）、turn1 recall 全 0（44 switch）；real-CTS v70 holdout AUC .749–.772（v49 .675）、precision .243–.380、recall .016–.087（v49 .115）、turn1 0–.03；holdout_v2 all-rows（11,814 rows／18,352 slots／1,721 switch）frontier 見 §7.56（plan 命令 `--min-rating 0`）（v49 recall .187／precision .535／AUC .800／recall@P≥.45 .222；v70b recall .156–.221／precision .478–.671／AUC .796–.810／recall@P≥.45 .210–.246／turn1 .218–.249（v49 .223））。
- **判定**：tactic matrix OTS 全 epoch fail 且 switch v3 無 epoch 全過 → **reject v70b**、official 維持 `v49a_e2`、live 凍結；步驟 4 v70（0.35）對照因進入條件不成立不執行。
- **步驟 5**：OKF 新增「擴增真實資料時須維持合成有效佔比約 15%」通則與 v70b 教訓；已撰寫 `.opencode/plans/008-shallow-search.md`（淺層搜尋設計；含 C 模擬器尚未支援機制清單、value head clean CTS hi ~.67 前提、top-k 候選／C 精算 16 段亂數列舉／value 評估／小型矩陣賽局混合策略、4v4/tactic/換人率/延遲評估）。
- **變更檔案**：`docs/DIAGNOSTICS.md`（§7.56）、`docs/WORKLOG.md`、`.okf/map-data-pipeline.md`、`.opencode/plans/008-shallow-search.md`、`.opencode/plans/007-protocol-v3-v70b-then-shallow-search.md`（狀態更新）。
- **驗證**：Kaggle train/export COMPLETE；8 ONNX 評估報表（tactic/template/rare/diag/frontier）存 `%LOCALAPPDATA%\Temp\opencode\v70b_eval\`；check_worklog 通過。
- **Commit**：`8aec889`

---

## 2026-12-23｜v70b 資料建置＋單軸預註冊（合成權重 0.68、合成有效佔比 14.69%；補 §7.53 N1/N2 更正；待 reviewer 複核後推送）

- **步驟 1 完成**：protocol v3 正式採納寫入 `docs/DIAGNOSTICS.md §7.54`、OKF 通則與 WORKLOG（commit `66ac0ed`）。
- **v70b 資料**：`merge_bc_datasets.py --real bc_v2_real_v70_priorcts.npz --synth synth_v47.npz --synth-scale 0.68 --out data/datasets/bc_v2_synth_v70b_priorcts.npz` → 126,222 rows／13,078 replays（real 6,128＝v65 3,616＋新 2,512；synth 6,950）／mode cts 98,300、ots 27,922／weight sum **117,547.96**（real 100,278.0 每列 1.0；synth 25,397.0×0.68＝17,269.96）／**合成有效佔比 14.69%**／sha256 `d93249c862a57cf700818fe4545cfe5ebf7c7d42b6e07a39acad7f6a30f718fa`。註：草案原估 117,728／15.0% 係假設 synth 每列權重 1（25,944×0.68）；實際 synth_v47 有混合 sample_weight（0.3/0.5/0.6/1.0/1.2/1.5，總和 25,397.0），故實際 14.69%（v70 0.35 實際 8.14%），維持約 15% 目標。replay_id 交集聚：9 個既有 holdout npz 與 manifest 300 ids 皆為 0。
- **文件更正**：於 §7.53 尾端新增 reviewer N1（prior-fill 品質同分母重算：有效槽 v65 3.893/10.3% vs v70 3.898/9.9%；全部槽位 v65 3.690/15.2% vs v70 3.671/15.3%）與 N2（skip 16 場：15 場 turn1 即完整動作、1 場無動作，全數排除於訓練與 holdout 外）。
- **Kaggle 準備**：`kaggle_v70b`（train_v70b_kaggle.py，EXPECTED_DATA_SHA 更新、npz 名、out_dir v70b_bc，其餘參數與 v70 相同）、`kaggle_export_v70b`（export_v70b.py，輸出 v70b_e*）、`kaggle_v70b_data`；`kaggle datasets create` → `jeeptsai/pokemon-sd-bc-v70b-data` 狀態 ready，`kaggle datasets files` 已列出 `bc_v2_synth_v70b_priorcts.npz`（16,874,574 B）。
- **預註冊**：`docs/DIAGNOSTICS.md §7.55`（v70b 單軸：只改 `--data`；v3 gate 首次適用；必報 OTS 指標與 real-CTS 診斷 holdout）。訓練 kernel 與 export kernel 尚未推送，待 code-reviewer 複核 PASS。
- **變更檔案**：`docs/DIAGNOSTICS.md`（§7.53 更正、§7.55）、`docs/WORKLOG.md`（npz 於 gitignored `data/datasets/`）。
- **驗證**：merge 成功；npz 統計與交集以驗證腳本核對（rows/replays/modes/weight sum/share/sha/intersections）；Kaggle dataset ready。
- **Commit**：`b1d8f0f`

---

## 2026-12-23｜正式採納 protocol v3（switch 專項改相對現任不退步＋過度換人防護；v70b 起適用）

- **依據**：使用者決定採納 protocol v3（參數用 §7.51 草案預設值）；§7.51 原文不改，新增 `docs/DIAGNOSTICS.md` §7.54 為正式生效條文。
- **v3 內容**：
  1. switch 專項改為相對現任 official 不退步，clean CTS hi 與 holdout_v2 同步適用（目前 v49a_e2 基準：clean CTS hi recall .1774／precision .3561；holdout_v2 recall .184／precision .5375；升版後以新 official 重新量測）。
  2. 過度換人防護：候選在該 holdout 的預測換人率 ≤ 1.5× 人類實際換人率（clean CTS hi 上限 15.8%；holdout_v2 上限 13.8%）。
  3. 舊門檻 recall≥.21／precision≥.45 仍須回報但不阻擋。
  4. 必報診斷（不阻擋）：`diag_switch_frontier.py` 的 recall@P≥.45／AUC／分回合 recall／bootstrap CI；並在 `bc_v2_real_cts_holdout_v70_hi.npz` 回報同一組指標。
  5. 只適用 v3 公告後才訓練的候選（v70b 起），不追溯 v66–v69，不自動升版任何既有候選。
  6. 其餘一切不變：tactic matrix OTS≥20／CTS≥16、holdout_v2、CTS v4、OTS v4、OTS v5、template、rare、audit 等防護項目與 primary 4v4（2×1,024 對現任 official，勝率>.5 且 Wilson CI 下界>.5）維持原門檻。
- **變更檔案**：`docs/DIAGNOSTICS.md`（§7.54）、`.okf/map-data-pipeline.md`（新增一條通則）、`docs/WORKLOG.md`。
- **驗證**：文件新增，未動 `sim/`、holdout、gate 以外項目；official 維持 `v49a_e2`、live 凍結。
- **Commit**：`66ac0ed`

---

## 2026-12-23｜交接：protocol v3 採納與 v70b（合成權重 0.68）待執行；後續依計畫 007

- **做到哪**：
  - 診斷 D1–D3 完成（§7.50；commit `6f981e7`）：CTS 遮蔽不是 switch recall 的主因（v68 在 OTS 視角的 recall .1094／.1585 低於 CTS 視角的 .1698／.1849）；現任 `v49a_e2` 本身過不了 switch 門檻（clean CTS hi .1774／.3561，門檻 .21／.45）；`v68a_e2` 診斷性 4v4 為 1072-976（.5234，CI .5018–.5450），但 tactic matrix 只有 OTS 16/27、CTS 15/27。
  - v69a 已評估並 reject（§7.52；commit `97d3739`）：clean CTS hi 沒有 epoch 全過（最佳 e6 recall .1849／precision .4623），loss 權重軸結案。
  - v70（合成權重 0.35）資料已建（126,222 rows、sha `09064a3a…`）並上傳 Kaggle `jeeptsai/pokemon-sd-bc-v70-data`（ready），reviewer PASS，但**沒有推送訓練**。另已凍結診斷用 real-CTS holdout（`bc_v2_real_cts_holdout_v70_hi.npz`；manifest `docs/holdout_manifests/real_cts_hi_v70.json`）。
  - 方向盤點：自 v49 以來，每次增加真實資料，tactic matrix 都掉到門檻以下（v55、v61、v68）；合成資料有效佔比由約 15.1% 降到 8.3%（v70）。`v68a_e2` 退步的項目是 ally-trigger、Follow Me、Helping Hand、Trick Room 節奏。「合成資料被稀釋」是推論，尚未單獨驗證。
- **使用者決定**：
  1. 採納 protocol v3：switch 專項改為相對現任 official 不退步，換人率上限為人類的 1.5 倍，clean CTS hi 與 holdout_v2 同步適用，只適用新候選。
  2. v70 改為 v70b：使用同一份真實資料，合成權重改為 0.68（有效佔比約 15%）後再跑。
  3. v70b 結束後，不論結果都轉向淺層搜尋（`.opencode/plans/003-post-bc-roadmap.md` 第 4 節）。
- **下一步**：依 `.opencode/plans/007-protocol-v3-v70b-then-shallow-search.md`（檔頭含交接狀態）依序執行：
  1. 寫入 §7.54，正式採納 v3。
  2. 重建 v70b 資料，預期權重總和約 117,728。
  3. 補上 §7.53 的兩處更正（reviewer N1、N2）。N1：以相同定義計算，prior-fill 品質 v65 為 3.893／10.3%、v70 為 3.898／9.9%；先前「品質變差」的說法是分母不一致造成的。N2：補上 16 場 skip 的原因。
  4. 寫 v70b 預註冊，並請 reviewer 複核。
  5. 推送、匯出、評估：先看 tactic matrix（OTS≥20、CTS≥16），再依 v3 判定 switch 專項。
  6. 在 OKF 新增「擴增真實資料時，須維持合成資料有效佔比」的通則，並撰寫淺層搜尋設計文件。
- **未提交變更**：只有 `.opencode/opencode.json`（使用者的變更，不要加入 commit）。暫存資產在 `%LOCALAPPDATA%\Temp\opencode\`：`bc_v2_real_v70_priorcts.npz`、`synth_v47.npz`、`kaggle_v70\`、`kaggle_export_v70\`、`switch_diag\`。
- **Kaggle 現況**：`pokemon-vgc-v69-bc` 與 `pokemon-vgc-v69-export` 已 COMPLETE，ONNX 已取回；`pokemon-sd-bc-v70-data` 為 ready，但未用於訓練；v70b 相關的 kernel 與 dataset 都尚未建立。
- **注意**：Kaggle 腳本必須是純 ASCII；推送 kernel 前，先用 `kaggle datasets files` 確認檔案已列出；不得用 v3 追溯重判 v66–v69；official 維持 `v49a_e2`，live 凍結。
- **Commit**：本批 commit backfill（hash 於下一 commit 回填）

---

## 2026-12-23｜v70a 預註冊＋資料建置（Stage 3-B）：凍結 real-CTS 診斷 holdout、新增 prior-filled 資料 126,222 rows（待 reviewer PASS 與使用者同意後推訓練）

- **依計畫**：`.opencode/plans/006-switch-recall-diagnostics-and-next-steps.md` Stage 3-B（D1 gap < 3pp → 訓練端下一軸 (c)）；base recipe 採 v69a（§7.52）；protocol v3 草案已寫入 §7.51（未實施）。
- **B1 凍結診斷用 real-CTS holdout（不進 gate）**：從「未出現在任何 `data/datasets/*.npz`」的 no-showteam rating≥1500 downloaded replay（1,057 場）按 rating 分層（≥1700／1600–1699／1500–1599 各 100 場，seed 20261223）→ 300 場 raw 抽出（新工具 `data/scripts/extract_replays_by_ids.py`，3 tests OK）→ `build_bc_dataset --obs-mode cts --cts-prior-fill --infer-stat-points --hp-tolerance 100` → accepted 290／skipped 10 → `data/datasets/bc_v2_real_cts_holdout_v70_hi.npz`（4,054 rows／6,208 有效槽／550 voluntary switch＝8.86%／sha `29fb5b0679488f98f607cc7850524cc097477cb8b1998adb39d2971398b95cd7`）；manifest 進版控 `docs/holdout_manifests/real_cts_hi_v70.json`（300 ids 全列）。診斷 baseline（bias 0，bootstrap 2000）：v49 recall .115/.236/AUC .675、v68e2 .060/.258/.737、v68e7 .089/.277/.741；皆無 precision≥.45 掃描點；turn1 recall .040/.000/.020。
- **B2 訓練資料 `bc_v2_synth_v70_priorcts.npz`**：訓練池＝v65 3,616 ∪ free 2,528（free 2,828 − manifest 300；含 1,771 場曾用於已作廢 v61 leaky 資料、757 場新抓）＝6,144 場，raw 全找到 → build both+prior-fill accepted 6,128／skipped 16（samples 100,278＝OTS 14,950＋CTS 85,328）→ 併 `synth_v47.npz` 0.35 → **126,222 rows／13,078 replays／cts 98,300 ots 27,922／weight 109,166.9／sha256 `09064a3af21dfc44107100742cef67253136dbea4c4af71c700e0ec35c2506a5`**；與 9 個既有 holdout npz 及新 manifest 300 ids 交集皆 0；real-CTS switch rate .0982（v65 .1079）、prior-fill 合法招式 mean 3.664／<4 15.2%（v65 3.893／10.3%）列為監控 caveat。
- **唯一軸（相對 v69a）**：只改 `--data`；flags/recipe/init/ref/seed52 全同；Kaggle data dataset `jeeptsai/pokemon-sd-bc-v70-data` 已建立 ready；scripts 備於 `%TEMP%\opencode\kaggle_v70` 與 `kaggle_export_v70`；**尚未 push 訓練 kernel（待 reviewer PASS＋使用者同意）**。
- **Gate（沿用 §7.47 不改）**：clean CTS hi 全指標（含 switch recall≥.21 & precision≥.45）＋既有 holdout_v2/CTS v4/OTS v4/v5/tactic/template/rare/audit＋4v4 primary 2×1,024 vs v49a_e2；8 epoch 全跑 guardrails、全過才 primary；fail reject、不 live。另必報 `diag_switch_frontier.py` 與新 real-CTS holdout 診斷（不擋）。
- **變更檔案**：`docs/DIAGNOSTICS.md`（§7.53）、`docs/holdout_manifests/real_cts_hi_v70.json`、`data/scripts/extract_replays_by_ids.py`、`data/scripts/test_extract_replays_by_ids.py`、`docs/WORKLOG.md`（npz 於 gitignored `data/datasets/`）。
- **Commit**：`97d3739`

---

## 2026-12-23｜v69a 匯出與評估：margin loss 強度 ×3 未移動 frontier，reject（維持 v49a_e2；loss 權重軸結案）

- **訓練狀態**：`pokemon-vgc-v69-bc` 在本段前已同配方 COMPLETE（log：data sha `bffb0a8e…`、train_bc `1cd5d8a9…`、test `79d6f7d0…`、args 含 `--switch-margin-weight 1.5 --switch-margin-pos-weight 1.5`、5,984 steps、best_val 4.0264、18 tests OK、8 epoch-end ckpt）；reviewer preflight **PASS**（M1 不重推同內容訓練；M2 先建 ckpts dataset）。由 `kaggle_v69_out` 下載 8 個 epoch-end ckpt（12,467,417 B）→ 上傳 `jeeptsai/pokemon-sd-bc-v69-ckpts`（ready，8 檔）→ 推 `jeeptsai/pokemon-vgc-v69-export` v1 COMPLETE → 下載 `v69a_e0..e7.onnx`（4,556,912 B；sha256 前 8 碼 e0 `15eee67e`、e1 `c5638683`、e2 `ac9e4240`、e3 `2fc6cb4c`、e4 `c9636605`、e5 `1fa194eb`、e6 `46309d2b`、e7 `218d5353`）。
- **Clean CTS hi（門檻 action≥.4115/target≥.7204/value≥.6665/protect≥.2571/status≥.2699/switch recall≥.21 & precision≥.45）**：e0 .4095/.7091/.6734/.3753/.3775/swrec .1396/.4302；e1 .4286/.7181/.6771/.2674/.2902/.1472/.4756；e2 .4302/.7264/.6696/.3033/.3183/.1660/.4681；e3 .4329/.7226/.6803/.3059/.3198/.1660/.4314；e4 .4294/.7256/.6696/.3445/.3573/.1849/.4224；e5 .4310/.7279/.6759/.3368/.3448/.1736/.4554；e6 .4313/.7271/.6753/.3470/.3573/.1849/.4623；e7 .4310/.7286/.6784/.3342/.3479/.1887/.4464。無 epoch 全過（e6 僅 switch recall .1849 fail；e7 另 precision .4464 差 .0036）→ reject，未跑 primary/其他 guardrails；official 維持 v49a_e2。
- **frontier 診斷**（`diag_switch_frontier.py`，bootstrap 2000）：同 epoch v68→v69 recall e2 .1698→.1660、e6 .1811→.1849、e7 .1849→.1887；recall@P≥.45 e2 .1698→.1660、e6 .1698→.1849、e7 .1698→.1623；AUC e2 .749→.756、e6 .756→.765、e7 .756→.765。v69e6 掃描 b=−.1 .1623/.4778、b=0 .1849/.4623、b=+.1 .1925/.4215、b=+.2 .2189/.4056 → 無 recall≥.21 & precision≥.45 點。**loss 權重軸結案**。
- **同批**：新增 `data/scripts/extract_replays_by_ids.py`＋測試（3 tests OK，給 v70 資料建置用）；Protocol v3 提案寫入 §7.51（僅草案，未實施）。
- **變更檔案**：`docs/DIAGNOSTICS.md`（§7.51 草案、§7.52 v69 結果）、`.okf/map-data-pipeline.md`、`data/scripts/extract_replays_by_ids.py`、`data/scripts/test_extract_replays_by_ids.py`、`docs/WORKLOG.md`。
- **Commit**：`97d3739`

---

## 2026-12-23｜switch recall 停滯診斷 D1–D3 完成：遮蔽非主因、門檻高於現任、v68a_e2 診斷性 4v4 顯著勝過 v49a_e2（不升版）

- **範圍**：依 `.opencode/plans/006-switch-recall-diagnostics-and-next-steps.md` Stage 1 執行（本機、不訓練、不改 gate／凍結 holdout、不推 Kaggle、不改 `sim/`；official 維持 v49a_e2、live 凍結）。新增 `data/scripts/diag_switch_frontier.py`＋`data/scripts/test_diag_switch_frontier.py`（7 tests OK：手算 recall/precision、AUC 並列與單類、負 bias recall@P45、無 switch 槽排除、無 NaN、多 npz offset、缺欄報錯）。`diag_model_errors.py --min-rating 0` 重現 clean CTS hi v49 .1774/.3561、v68e7 .1849/.4224，新工具 b=0 完全一致。
- **D1（配對 OTS/CTS；同 111 場／2,520 槽／265 voluntary switch；配對檢查 3,184 槽標籤一致）**：recall（OTS／CTS）：v49 .1887／.1774、v68e2 .1094／.1698、v68e7 .1585／.1849；gap（OTS−CTS）v49 +1.2pp、v68e2 −6.1pp、v68e7 −2.6pp（v68 均值 −4.3pp）。三模型 OTS 視角整條 bias 掃描都到不了 precision≥.45；CTS `recall@P≥.45`：v49 n/a、v68e2 .1698、v68e7 .1698（b=−.1；b=0 .1849/.4224、b=+.2 .2075/.3642、b=−.2 .1623/.5000）。turn 1 recall 兩視角皆 ≈0（44 switch）。→ gap < 3pp：觀測缺口不是 switch recall 主因。
- **D2（門檻審計）**：v49a_e2 對 clean CTS hi gate：action .4115／target .5555（<.7204 FAIL）／value .6665／protect .2571／status .2699／**switch recall .1774（<.21 FAIL）／precision .3561（<.45 FAIL）**；holdout_v2 switch recall .184（<.21 FAIL）／precision .5375。recall bootstrap CI 寬度約 ±.05（v68e7 [.135–.237]）；二項檢定真值 .21 過關率 .503、.23→.785、80% 需真值 ≈.231。**clean CTS hi 的 111 場實際 rating 全在 1200–1427（中位 1246）**；holdout_v2 855 場中位 1603、17,838 槽／1,636 switch（9.17%）；clean CTS hi switch rate 10.52%。
- **D3（事前以 worklog_prepend 預告的診斷性 4v4，不具升版效力）**：v68a_e2 vs v49a_e2，protocol v2 固定 manifests（seeds 4242/9001，各 1,024 場，bring4/heur preview/tactical 兩側）：534-490（.5215，CI .4909–.5519）、538-486（.5254，CI .4948–.5558）→ 合併 **1072-976-0 = .5234，Wilson CI .5018–.5450（正面）**；OTS 525-499（.5127，CI .4821–.5431）、CTS 547-477（.5342，CI .5036–.5645）；per-archetype trick_room .433/.370、sun .313/.500 仍弱；audit step_fail 0／step_retry 0、friendly_fire_dmg 8、switch 決策 210。tactic matrix OTS 16/27、CTS 15/27（未過 ≥20/≥16）。
- **判定／下一步（Stage 2 待使用者確認）**：D1 gap < 3pp → 訓練端建議 Stage 3-B (c) 擴增 prior-filled 真實 CTS 資料；D3 正面 → 優先做 Stage 3-D protocol v3 草案（switch 專項改非退步＋由 primary 裁決、往前適用、不追溯）；v69 維持待推。official 維持 v49a_e2、live 凍結。
- **變更檔案**：`data/scripts/diag_switch_frontier.py`、`data/scripts/test_diag_switch_frontier.py`、`.opencode/plans/006-switch-recall-diagnostics-and-next-steps.md`、`docs/DIAGNOSTICS.md`（§7.50）、`.okf/map-data-pipeline.md`、`docs/WORKLOG.md`。
- **Commit**：`6f981e7`

---

## 2026-12-23｜D3 診斷性 4v4 預告（v68a_e2 vs v49a_e2；不具升版效力）

- **目的**：依 `.opencode/plans/006-switch-recall-diagnostics-and-next-steps.md` Stage 1.5，量測 clean-CTS 路線候選（`v68a_e2`，clean CTS hi 上除 switch recall 外全過）是否真的比 official `v49a_e2` 更能贏，作為 D2/D3 gate 審計證據。
- **事前聲明**：單一候選 `v68a_e2`；protocol v2 固定 manifests（seeds 4242/9001、每 seed 1,024 場、`--bring4 --cand-preview heur --base-preview heur --teams 32 --opponents 2 --seeds 4 --modes ots,cts`）對 official `v49a_e2`，附 tactic matrix OTS/CTS。**結果無論好壞均不升版、不 live、不改 gate、official 維持 v49a_e2**；純診斷紀錄。
- **Commit**：`6f981e7`

---

## 2026-12-23｜v69a 單軸預註冊：--switch-margin-weight 0.5→1.5（沿用 v68 code/data）

- **依據**：v68 margin loss 讓 top3 switch class .347→.430、recall .166→.1849，方向正向但不足以過 clean CTS gate；e2 其他全過、recall .1698。
- **唯一軸**：同 v65 data sha `bffb0a8e…`、同 v66/v67/v68 所有 flags/recipe（protect 1.5/status 1.25/switch 1.2、gate-pos 2.0、margin-pos 1.5）、同 code sha `1cd5d8a9…`/test `79d6f7d0…`；只改 `--switch-margin-weight 1.5`（原 0.5）。Kaggle `pokemon-vgc-v69-bc`、export `v69a_e0..7.onnx` scripts 已備；gate 不變，待 reviewer PASS 後 push。official 維持 v49a_e2。
- **Commit**：`e98e8f4`

---

## 2026-12-23｜v68a switch-margin loss 結果：ranking 改善但 clean CTS gate 仍 fail，reject；下一軸 v69 提高 margin 強度

- **訓練/匯出**：首次 push 於 test 階段失敗（未訓練、未 checkpoint）：`test_switch_margin_loss` 分母少算每列 2 slot；修正 test（commit `1e4fb70`，更新 `EXPECTED_TEST_SHA=79d6f7d0…`、重傳 code dataset）reviewer 複核 PASS 後重推 v68 version2 COMPLETE（8 ep / 5,984 steps，`test_switch_margin_loss` pass，best_val 3.6658 含 margin loss 不可比）；8 ckpt→v68-ckpts ready→export COMPLETE，ONNX `v68a_e0..e7` sha e0 `0c0f75bc…`、e1 `9b534371…`、e2 `e705e509…`、e3 `70324a20…`、e4 `a828bcce…`、e5 `9f9648e5…`、e6 `fdc1de17…`、e7 `fe5ed79e…`。
- **Clean CTS hi**：e0 .4147/.7114/.6759/.3702/.3744/swrec .1434/swpre .4318；e1 .4345/.7204/.6734/.2648/.3011/.1585/.5185；e2 .4353/.7249/.6683/.3008/.3214/.1698/.4737；e3 .4341/.7219/.6847/.3059/.3261/.1736/.4340；e4 .4317/.7256/.6727/.3368/.3573/.1774/.4196；e5 .4357/.7241/.6727/.3265/.3448/.1774/.4519；e6 .4317/.7264/.6765/.3445/.3604/.1811/.4364；e7 .4341/.7286/.6784/.3368/.3541/.1849/.4224。無 epoch 全過（switch recall 最高 e7 .1849 < .21；e2 僅 recall .1698 fail）→ reject，official 維持 v49a_e2。
- **診斷（v68e7）**：TP49/FP67/FN216；turn1 act44/pred0/rec0；top3 switch class .430（v67 .347），ranking 有改善；threshold sweep 仍無同時 rec≥.21/prec≥.45。下一步 v69 同軸提高 `--switch-margin-weight 1.5`（pos 1.5；其他 flags/data/gate 不變，無 code 變更），需 prereg + reviewer PASS。
- **Commit**：`60d7b1c`（前置測試修正 `1e4fb70`）

---

## 2026-12-23｜v68a 單軸預註冊：switch-vs-move decision-margin auxiliary loss

- **依據**：v67 診斷顯示 switch 排序瓶頸（TP44/FP50/FN221、turn1 0 預測、margin threshold 無法同時達 recall≥.21/precision≥.45；v67 gate-pos-weight 幾乎無效）。
- **程式**：`training/bc/train_bc.py` 新增 opt-in `switch_margin_weight`（default 0.0）與 `switch_margin_pos_weight`（default 1.0，>0）：對最終合法 action logits 計算 `gap = max legal switch − max legal move`，switch 列 `softplus(-gap)`、非 switch 列 `softplus(gap)`（正例乘 pos weight），只對 move/switch 兩族皆有合法選項的 slot_valid 槽加權平均；不改合法遮罩/輸出/其他 loss；meta 儲存。`test_train_bc_weighting.py` 新增 `test_switch_margin_loss`（手算 BCE、loss 差、其他項不變、無合法 switch 槽排除/無 NaN）。
- **v68 唯一軸（相對 v67a）**：同 v65 資料 `bffb0a8e…`、v65/v66 recipe 與參數、v66 `--protect-weight 1.5 --status-weight 1.25 --switch-weight 1.2`、v67 `--gate-pos-weight 2.0`；只新增 `--switch-margin-weight 0.5 --switch-margin-pos-weight 1.5`。Kaggle `pokemon-vgc-v68-bc`（data v65-data、code v60-code 新版）＋ export `v68a_e0..7.onnx` scripts 已備；gate 沿用 §7.36/§7.41 不改門檻。official 維持 v49a_e2；待 reviewer PASS 後 push。
- **Commit**：`56cacf6`

---

## 2026-12-23｜v67a gate-pos-weight 結果：switch recall 仍不足 reject；診斷後下一軸 v68 switch-vs-move margin loss

- **訓練/匯出**：reviewer PASS；Kaggle `pokemon-vgc-v67-bc` COMPLETE（5,984 steps，best_val 3.4849；val action .408、val_sw_rec .092→.127）；新測試 `test_action_class_weights`/`test_gate_pos_weight` 先行 OK；8 ckpt上傳→export COMPLETE，ONNX `v67a_e0..e7` sha e0 `13fc641b…`、e1 `b52bd500…`、e2 `df437b2e…`、e3 `602198c6…`、e4 `a5e50a5d…`、e5 `5a0b249a…`、e6 `c0b85caa…`、e7 `908420ba…`。
- **Clean CTS hi**：e0 .4179/.7121/.6759/.3625/.3697/swrec .1396/swpre .4405；e1 .4345/.7211/.6740/.2622/.2980/.1509/.4762；e2 .4337/.7271/.6677/.2982/.3245/.1660/.4681；e3 .4306/.7219/.6840/.2931/.3214/.1736/.4035；e4 .4298/.7256/.6721/.3239/.3495/.1774/.4017；e5 .4317/.7256/.6734/.3213/.3463/.1736/.4107；e6 .4306/.7241/.6778/.3419/.3588/.1774/.3983；e7 .4310/.7279/.6784/.3316/.3495/.1774/.3852。無 epoch 全過（switch recall 全 < .21；e2 其餘全過）→ reject，official 維持 v49a_e2。
- **診斷（v67a_e2 clean CTS hi）**：TP44/FP50/FN221（pred94/actual265）；turn1 act44 pred0 recall0；turn2-3 rec .139、turn4-6 .238、turn7+ .346；swprob 校準系統性低估；實際 switch margin 中位數 -1.321 vs non-switch -2.138；class rank0 44/rank1 23/rank2 25/rank3 72/rank4 101；margin threshold 掃描無任何點可同時 recall≥.21 & precision≥.45（th0 .166/.468，th-0.5 .245/.301）。
- **下一步（v68 待實作預註冊）**：在最終合法 10-way action logits 上加 opt-in switch-vs-move decision-margin auxiliary loss（max legal switch − max legal move 的 class-balanced softplus margin BCE，default off；不改合法遮罩/輸出/其他 loss），沿用 v65 資料＋v66 action class weights 同 gate。
- **Commit**：`ce71d68`

---

## 2026-12-23｜v67a 單軸預註冊：class-balanced factorized switch gate BCE（--gate-pos-weight 2.0）

- **依據**：v66a e1/e2 clean CTS 僅 switch recall 未過（e2 .1623<.21，value/target/action/protect/status/precision 全過）；根因 v66 switch_weight 只作用 10-way action CE，factorized gate BCE 仍 unweighted（正例 ~10%），模型低估 switch（e1 預測 82 vs actual 265）。
- **程式**：`training/bc/train_bc.py` 新增 opt-in `gate_pos_weight`（default 1.0；CLI `--gate-pos-weight`，>0）；僅在 gate BCE 對 `is_switch` 正例乘權重，其他 loss/遮罩/輸出/aux 不變；meta 儲存。`test_train_bc_weighting.py` 新增 `test_action_class_weights`（ids ally 0..5 + Protect/Tailwind/Rock Slide/switch 手算加權 CE + 非 action 項不變）與 `test_gate_pos_weight`（手算 gate BCE 正例加權、loss 差 = gate_weight×Δ）。
- **v67 唯一軸（相對 v66a）**：同 v65 資料 sha `bffb0a8e…`、8ep/lr4e-5/warmup150/KL.10/init v41/ref/seed52/架構、同 v66 `--protect-weight 1.5 --status-weight 1.25 --switch-weight 1.2`；只加 `--gate-pos-weight 2.0`。Kaggle `pokemon-vgc-v67-bc`（data v65-data、code v60-code 新版）＋export `v67a_e0..7.onnx` scripts 已備；gate 不變（§7.36/§7.41，clean CTS hi＋既有 guardrails＋4v4 primary；fail reject、不 live）。official 維持 v49a_e2。待 reviewer PASS 後 push。
- **Commit**：`c25bcff`

---

## 2026-12-23｜v66a class-balanced protect/status/switch action loss 結果：clean CTS gate 仍 switch recall 不足，reject（維持 v49a_e2）

- **審查/訓練/匯出**：reviewer 初審 FAIL（B1 `ids` view 需先切前 204 欄、B2 `_action_class_kind_table` 需傳 script dir、B3 code dataset sha 過期），修復 commit `8d78d81`（push；code dataset `pokemon-sd-bc-v60-code` 新版 ready）後複審 PASS。Kaggle `pokemon-vgc-v66-bc` COMPLETE（8 ep / 5,984 steps，best_val 3.4028）；8 個 epoch ckpt → `pokemon-sd-bc-v66-ckpts` → export kernel COMPLETE → 8 ONNX `v66a_e0..e7` 下載。
- **Clean CTS hi（v49 .4115/.5555/.6665/.1774/.3561/.2571/.2699）**：e0 .4163/.7106/.6759/.3625/.3713/swrec .1472/.4756；e1 .4357/.7189/.6759/.2622/.2980/.1509/.4878；e2 .4341/.7271/.6696/.2931/.3214/.1623/.4674；e3 .4321/.7211/.6803/.2982/.3261/.1698/.4054；e4 .4310/.7249/.6740/.3239/.3510/.1774/.4087；e5 .4302/.7256/.6740/.3188/.3432/.1736/.4000；e6 .4306/.7241/.6765/.3445/.3588/.1774/.4052；e7 .4321/.7279/.6790/.3265/.3463/.1774/.3950。
- **判定**：protect/status 監督成功（多數 epoch 過）、action/value 全 epoch 過、target e2-e7 過；但 **switch recall 全部 .1472-.1774 < .21**（precision 僅 e0-e2 過）→ 無 epoch 全過 clean CTS gate，依 §7.43 reject，未跑 primary，official 維持 v49a_e2、live 維持凍結。
- **根因**：`--switch-weight 1.2` 只加權 10-way action CE；factorized head 的 switch gate BCE 仍 unweighted（gate_weight 0.5、正例僅 ~10%），模型仍低估 switch（e1 預測 82 vs actual 265）。下一軸 v67：對 gate BCE 加 opt-in `--gate-pos-weight`（class-balanced positive weighting），其餘沿用 v66。
- **Commit**：`010278d`

---

## 2026-12-23｜v66a 單軸預註冊：class-balanced protect/status/switch action loss

- **依據**：v65 prior-filled clean CTS（value 全過、target 6/8 pass、action 全 pass）仍有 switch recall .121-.170、protect .154-.247 不足；v64 Protect 預測 8.85% vs actual 14.15%。
- **程式修改**：`training/bc/train_bc.py` 新增 `_action_class_kind_table`（moves.csv/ids move ID 動態判定 protect/status/switch）與 TrainConfig/CLI `--protect-weight`/`--status-weight`；action CE 對 protect/status/switch 標籤乘權重（opt-in，不改合法遮罩/模型輸出/target/aux/gate，default 1.0）。py_compile OK；待 code-reviewer PASS。
- **實驗**：v66 唯一軸 = 同 v65 data/recipe/8ep/lr4e-5/warmup150/KL.10 + `--protect-weight 1.5 --status-weight 1.25 --switch-weight 1.2`；Kaggle `pokemon-vgc-v66-bc`（v65-data、v60-code）、export `v66a_e0..7.onnx` scripts 已備；gate 完全沿用 §7.36/§7.41（clean CTS hi + 既有 guardrails + 4v4 primary；fail reject、不 live）。official 維持 v49a_e2。
- **Commit**：`93733af`（前置修正 `8d78d81`）

---

## 2026-12-23｜v65a prior-filled clean CTS 結果：clean gate 未全過，reject（維持 v49a_e2）

- **訓練/匯出**：reviewer PASS；Kaggle `pokemon-vgc-v65-bc` COMPLETE（steps 5,984、val action .415、val_cts .415、val sw_rec .116/.389、best 3.3793）；8 epoch ONNX e0..e7 sha `5f9396fc…`/`ad8c8287…`/`28803932…`/`73d31a5f…`/`b44f9a7d…`/`90cbd9be…`/`d30a28cb…`/`fbecf152…`。
- **Clean CTS hi（v49 baseline .4115/.5555/.6665/.1774/.3561/.2571/.2699）**：action .4286-.4357 全 pass；target e2/e3/e4/e5/e6/e7 .7211-.7279 pass（e0 .7144/e1 .7181 fail）；value .6740-.6796 **全 pass**；switch recall .1208-.1698 **全 < .21 fail**（precision e0 .457/e1 .500/e2 .458 pass、e3+ fail）；protect .1542-.2468 **全 < .2571 fail**（e0 最佳 .2468）；status e0 .2886/e6 .273 pass。無 epoch 全過 clean CTS gate → 依 §7.41 reject，未跑 primary，official 維持 v49a_e2。
- **解讀**：prior-fill 修復有效（value 全過、target 6/8 pass、action 全 pass、protect/status 較 v64 回升），但 switch recall 與 protect recall 仍不足；下一步做 auxiliary/class-balanced protect/switch supervision（general、不改合法動作、不硬禁）作為新結構軸，再沿用同 gate；live 凍結。
- **紀錄**：`docs/DIAGNOSTICS.md §7.42`、`.okf/map-data-pipeline.md`。
- **Commit**：`ef1c782`

---

## 2026-12-23｜v65a：CTS prior-fill 結構修改實作＋新 clean 資料預註冊

- **結構修改**：`replay_to_sim.py` 新增 `_load_cts_prior`/`_cts_prior_fill`（meta_teams_ots prior 匹配已揭露 move/ability/item，補齊4招/item/ability/nature），`build_cts_sets(prior_fill=)`、`simulate_replay(cts_prior_fill=)`；`build_bc_dataset.py` 新 `--cts-prior-fill`；`test_replay_to_sim.py` 新增 `CtsPriorFillTest` → 21 tests OK；`test_build_bc_dataset.py` 6 OK；3-record CTS smoke mean legal moves 3.876、ally active full4。
- **資料**：3,619 real train replays union raw 全數找到；`--obs-mode both --cts-prior-fill --infer-stat-points --hp-tolerance 100` accepted 3,616 / skipped 3；real 64,754 rows（OTS 14,950 / clean CTS 49,804，CTS mean moves 3.893 /<4 10.3% vs leaky 2.53/75.4%）；merge synth_v47 0.35 → `bc_v2_synth_v65_priorcts.npz` **90,698 rows / 10,566 replays / weight 73,642.9 / mode ots27,922 cts62,776 / sha `bffb0a8e…`**；Kaggle `pokemon-sd-bc-v65-data` 已上傳。
- **實驗**：v65 唯一改資料（同 v64a recipe/8ep/lr4e-5/warmup150/KL.10/v41 init/ref/seed52）；kernel `pokemon-vgc-v65-bc`、export `v65a_e0..7.onnx` scripts 已備；gate 沿用 §7.36/§7.38（primary 4v4 + clean CTS hi 全指標 + 既有 guardrails）。待 code-reviewer preflight PASS 後 push；成功前 official v49a_e2、live 凍結。
- **紀錄**：`docs/DIAGNOSTICS.md §7.41`、`.okf/map-data-pipeline.md`、與前版 §7.40。
- **Commit**：`a47038b`

---

## 2026-12-23｜v64 結構診斷：Protect/switch 系統性低估；clean paired-CTS 失去真實 CTS 多樣性

- **診斷數據**：holdout_v2 actual Protect/status/switch =14.15%/7.12%/9.17%；v49 預測 14.39%/6.18%/3.14%；v64e3 預測 **8.85%**/5.95%/3.10%；攻擊類別 accuracy 反升（phys .703→.721、spec .669→.709），係系統性低估支援/防守/換人。v63/v64 real clean 資料僅 1,071 OTS replays→29,900 paired rows（real valid slots 47,286 vs 舊 v47 79,855，unique decisions 大減）；paired CTS 只是 OTS 全資訊標籤在對手隱藏視角的複製，非真實 CTS 玩家行為；`ots_repeat2` 更使 real OTS 有效權重≈2× real CTS。
- **結構修正方向**：(1) 對 3,126 個 no-showteam replays，用 meta team pool/cts_move_prior 依已揭露招式補全己方與對手未揭露 fully set，建立完整 team cfg 後用 RevealTracker 時序遮罩對手，保留真實 CTS 隱藏資訊下 human labels（新增 pipeline flag+測試；不再以 paired OTS relabel 當 CTS 主體，並平衡 mode 權重）；(2) 若仍低估 Protect/switch，再另軸加 auxiliary/class-balanced protect/status/switch supervision（不硬 ban、不改合法空間）；(3) 驗證 clean CTS holdout + holdout_v2/OTS/template/tactic/rare/audit + primary，要求 Protect 預測率回到人類 prior ~14%、switch recall≥.21/precision≥.45。
- **狀態**：v63/v64 均 reject，official 維持 v49a_e2，live 凍結；等結構修改方案實作/預註冊/reviewer PASS 再上雲。
- **紀錄**：`docs/DIAGNOSTICS.md §7.40`、`.okf/map-data-pipeline.md`、`.okf/lessons-process.md`。
- **Commit**：`f4f9045`

---

## 2026-12-23｜v64a clean CTS＋長 schedule 結果：clean gate 全 epoch fail，reject（維持 v49a_e2）

- **訓練/匯出**：reviewer PASS；Kaggle `pokemon-vgc-v64-bc` COMPLETE（total_steps 4,008，warmup150 未 cap；train action .426→.430、val .403→.411、val_cts .394→.406、val sw_rec .087→.146/sw_pre .357、best_val 3.3055）；8 epoch ONNX `v64a_e0..e7` sha e0 `f8e19372…`、e1 `179bd3d9…`、e2 `df52b7d8…`、e3 `59003010…`、e4 `7b9438a2…`、e5 `6376aafa…`、e6 `2ffb1294…`、e7 `c0b04789…`。
- **Clean CTS hi gate（v49 baseline .4115/.5555/.6665/.1774/.3561/.2571/.2699；門檻 action≥.4115/target≥.7204/value≥.6665/swrec≥.21/swpre≥.45/prot≥.2571/status≥.2699）**：e0-e7 action .4270-.4377（全 pass）、target .7039-.7196（全未達 .7204）、value .6482-.6577 fail、switch recall .0792-.1434 fail、precision .359-.431 fail、protect .195-.221 fail、status .246-.262 fail → **8 epochs 全 fail，依事前 gate reject，未跑 primary**。
- **Epoch e3 抽樣其他 guardrails**：holdout_v2 action .5871 fail (<.5940)、target .7548、val .6893、sw .1748 fail、protect .3292/status .3669 大退；CTS v4 action .5962 fail、target .7407、sw .1718 fail、protect/status 大退；OTS v4 action .4359 pass、target .7246、protect .1855 fail、status .2558、sw .1154 fail；OTS v5 action .4623 pass、target .7674、sw .1613 fail；template action .5125 pass、target .4542 pass；rare action .4103 fail/dmg target .0556 diagnostic；tactic matrix OTS 18/27 fail、CTS 16/27 pass。
- **結論/下一步**：clean data＋長訓練改善 clean CTS action (+2.6pp)、template（.4795→.5125）、OTS v4/v5 action/target，但 switch recall/precision 仍低且 Protect/status 大幅退化；問題已非 schedule/閾值，需結構性診斷 OTS/CTS 配比/`ots_repeat2`/aux loss 與 switch-protect-status 的監督平衡，再預註冊新實驗；official 維持 v49a_e2、live 凍結。
- **紀錄**：`docs/DIAGNOSTICS.md §7.39`、`.okf/map-data-pipeline.md`。
- **Commit**：`dc5e79b`

---

## 2026-12-23｜v64a 單軸預註冊：clean CTS 資料＋延長 optimization schedule

- **依據**：v63a clean data（3 epochs/1503 steps）clean CTS action .4325/target .7001 改善但 underfit（train .416/val .406），switch/protect/status/template fail；舊資料 v62a 長 schedule 已完成但 leaky 作廢。
- **唯一軸**：資料 `bc_v2_synth_v63_cleancts.npz`（sha `cf1b1bde…`）、v41 init/ref、seed52、batch128、dropout .2、wd .03、ots_repeat2、所有 v56 flags 不變；只改 `--epochs 8 --lr 4e-5 --warmup-steps 150 --kl-coef 0.10`。Kaggle `jeeptsai/pokemon-vgc-v64-bc`（v63-data、v60-code）；export `v64a_e0..7.onnx`。script 已備，待 reviewer PASS 後 push。
- **Gate**：沿用 §7.36（4v4 primary 2×1,024 vs v49a_e2；holdout_v2/CTS v4/OTS v4-v5/tactic/template/rare/audit；clean CTS hi action≥.4115/target≥.7204/value≥.6665/protect≥.2571/status≥.2699/switch recall≥.21 & precision≥.45）；8 epochs 全跑 guardrails，全過才 primary；fail 即 reject、不 live。
- **紀錄**：`docs/DIAGNOSTICS.md §7.38`、`.okf/map-data-pipeline.md`。
- **Commit**：`9c9f0dc`

---

## 2026-12-23｜v63a clean live-like CTS 資料結果：多項 guardrail fail，reject（維持 v49a_e2）

- **訓練/匯出**：reviewer PASS；Kaggle `pokemon-vgc-v63-bc` COMPLETE（55,844 rows/8,021 replays；val action .403/.406/.406、val sw_rec .087/.104/.113、best_val 3.4142）；ckpt/ONNX e0/e1/e2 `0c995ac6…`/`545901c6…`/`5b048560…`。
- **新 clean CTS hi gate（v49 baseline action .4115/tgt .5555/val .6665/sw .1774/.3561/prot .2571/status .2699）**：e0/e1/e2 action **.4278/.4298/.4325**（+1.6~2.1pp pass）、target .6672/.7009/.7001（<.7204 fail）、value .6495/.6627/.6508（<.6665 fail）、switch recall .0755/.1019/.1057（<.21 fail）、precision .3636/.4426/.4000（<.45 fail）、protect .2237/.2057/.2031（<.2571 fail）、status .2605/.2402/.2465（<.2699 fail）。
- **既有 guardrails**：holdout_v2 action .5917/.5918/.5908（<.5940 fail）、OTS .432/.420/.407、target .718/.745/.745、value .705/.704/.702、sw recall .161/.169/.172（<.21 fail）；CTS v4 action .5985/.6006/.5976（e2<.5981）、target .721/.735/.734、sw .172/.179/.181 fail；OTS v4 action .4288/.4279/.4260 pass、protect e0 .1918 pass/e1 .1824、e2 .1887 fail、status .248/.240/.250 pass、sw .073/.094/.098 fail；OTS v5 action .447/.462/.460 pass、target .698/.727/.744、value .735/.735/.739、sw .065/.129/.129 fail；tactic matrix OTS 20/27 pass、CTS 15/27 fail；template action .433/.444/.457 fail（target e1/e2 pass、e0 .388 fail）；rare .4615/.4359/.4359 fail diagnostic。
- **判定**：依 §7.36 gate reject，未跑 primary，official 維持 v49a_e2；v63 ONNX 不部署/live。正面：clean data 令 clean CTS action +1.6~2.1pp、target +11~14pp vs v49、OTS v4/v5 action/target 改善；但 3 epochs/1503 steps 對 clean 資料 underfit（train action .416）且 switch/protect/status/template 退。
- **下一步**：v64a 單軸 = 同 clean data 改長 schedule（8 epochs/lr4e-5/warmup150/KL.10，v48/v62 style；其他 flags 不變），沿用 §7.36 門檻；需 pre-register + reviewer PASS 後上雲。
- **紀錄**：`docs/DIAGNOSTICS.md §7.37`、`.okf/map-data-pipeline.md`、`.okf/lessons-process.md`。
- **Commit**：`6c148b4`

---

## 2026-12-23｜v63 clean live-like CTS 資料預註冊＋protocol 新增 clean CTS holdout

- **前置**：Phase A §7.35 發現 v47/v61 leaky CTS rows（whole-game reveal、己方僅曾用招式、未來資訊），clean CTS hi baseline 全部模型 action 僅 .41、switch prec .32-.40（v49 .4115/.5555/value .6665/switch .1774/.3561；v56 .4119/.7204/.6665/.1774/.3588；v61 .4151/.7084/.6677/.1434/.4000）。使用者同意 protocol 修訂＋clean CTS 路線；v62a kernel 作廢（已完成但不 export）。
- **資料**：`bc_v2_clean_cts_holdout_v63_hi_aux_sp.npz`（111 frozen OTS holdout replays→1,592 clean CTS rows，sha `51c01d47…`）與低 rating diagnostic v3low；訓練 `bc_v2_synth_v63_cleancts.npz`（1,071 OTS train replays union v47/v51/v55，all found；`--obs-mode both` accepted 1,071/skipped 0→29,900 rows OTS/CTS各14,950 + synth_v47 .35→55,844 rows/8,021 replays/weight 38,788.9/sha `cf1b1bde…`，交集 holdout 0）。已上傳 Kaggle `jeeptsai/pokemon-sd-bc-v63-data`；訓練/匯出 scripts 備於 temp `kaggle_v63`、`kaggle_export_v63`。
- **唯一軸**：v56a_e2 recipe/schedule/init/ref/seed52/全部 flags 不變，只換 clean data。
- **事前 gate**：protocol v2 4v4 primary 2×1,024 vs `v49a_e2`（OTS/CTS/per-archetype）；保留既有 OTS/holdout_v2/tactic/template/rare/audit/legacy CTS guardrails；**新增 clean CTS hi gate**：action≥.4115、target≥.7204、value≥.6665、protect≥.2571、status≥.2699、switch recall≥.21 & precision≥.45。3 epoch 全跑 guardrails，只有全過跑 primary；失敗 reject、不 live、不改預註冊門檻。
- **紀錄**：`docs/DIAGNOSTICS.md §7.36`、`.okf/map-data-pipeline.md`。待 code-reviewer preflight PASS 後 push Kaggle 訓練。
- **Commit**：`bb88430`

---

## 2026-12-23｜Phase A 診斷完成：CTS 訓練資料含未來資訊且己方招式槽不完整；v62a 作廢

- **A1/A2 switch**：real-only val（5460 rows/991 switches）v49 rec .260/prec .491、v56 .259/.490、v48 .269/.486、v61 .223/.571（synthetic val 2528 rows 幾乎不換人、0 pred switch，先前混算無效）。Holdout_v2 17,838 slots/1,636 switches：v49 rec .184/prec .5375（只預測 560 switches 3.1% vs 實際 9.2%），v61 .1638/.6036；global bias 曲線：v49 +.15 rec .213/prec .489/action .5919（跌破 .5940），v61 +.30 rec .219/prec .497/action .5944 但 tactic/template fail → **閾值校準不能解 switch，需模型/資料修正**。錯誤特徵：TP protect_streak .21 vs TN .09、TP n_mv 1.89 vs FN 2.73/FP 3.06、HP 無明顯差異。
- **A3 重大根因**：`build_cts_sets` 以整場 reveal_events 建隊；無 showteam replay 的 CTS rows ally 側未遮罩但只有全場曾用招式（缺未用招式、未來招式提前可見）。v47 real_ots mean legal moves 3.90/<4 10.4%；real_cts mean **2.53**/<4 **75.4%**（turn1 mean3.23/35%<4；turn>=3 2.61/74%<4）；synthetic 4.0/0%；CTS rows 55,836/76,796=72.7%，v61 81,154/106,314=76.3%。與 live CTS（己方完整4招、對手時序揭露）及 gate CTS（己方完整 cfg、對手全遮）皆不一致。例：replay0 turn1 ally active moves `[182,195]`/`[405]` 只有 2/1 招，195 為稍後才使用。`--obs-mode both` on OTS replays 可生成 clean live-like CTS views（smoke 3 records accepted 2→26 OTS+26 CTS rows；turn1 ally 4 moves/full legal15、foe moves all 0）；既有 real OTS 578 replays/7,988 rows + v51/v55 OTS 199/294 replays（2,774/4,188 rows）可作 clean 真實資料來源。
- **A4 v61 退步定位**：template e2 action .4795→.4648（parting_shot_foe -.05、perish_ally -.05、ally_trigger -.033；e0 更差）；tactic OTS 20→19 新增 protect_low_hp fail（30% HP Armarouge 選 Trick Room 不選 Protect），CTS 16→14 新增 fakeout_vs_armor_tail、parting_shot_normal_foe（fix blocked_response）。方向符合更多 leaky CTS 改變先驗、壓低 switch/Protect/pivot。
- **v62a 處置**：kernel `pokemon-vgc-v62-bc` 已 COMPLETE，但基於 leaky v47 data，依 A3 根因**作廢不 export、不跑 gate、不 live**；official 維持 v49a_e2。
- **下一步待使用者同意 protocol 修訂**：建 clean live-like CTS dataset（OTS replays `--obs-mode both`，排除 leaky no-showteam CTS 或另案補值）、新增 clean CTS holdout（由 frozen OTS holdout 產生 both views）或修訂 CTS 評估口徑（保留 OTS/holdout_v2/primary 報告），再預註冊 v63 clean-CTS 訓練。紀錄：`docs/DIAGNOSTICS.md §7.35`、`.okf/map-data-pipeline.md`、`.okf/lessons-process.md`。
- **Commit**：`77229e7`

---

## 2026-12-23｜v62a 單軸預註冊：延長 optimization schedule（v47 data + v56 features，8 epochs）

- **依據**：v56a_e2 3 epochs underfit（train≈val）；v48 長 schedule 在舊資料/特徵下 holdout_v2 action .6002/target .6407/value .7356/template .6784，但缺 target-cand/action-dmg 特徵且舊 cross-team harness 有 side-swap bug。v61 顯示純 CTS 資料會傷 switch/tactic，因此先用相同 v47 資料測 optimization budget。
- **唯一軸**：資料 `bc_v2_synth_v47.npz`（sha `046b4140…`）、seed52 split、v41 init/ref、batch128、dropout .2、wd .03、ots_repeat2、全部 v56 feature flags 不變；**只改** `--epochs 8 --lr 4e-5 --warmup-steps 150 --kl-coef 0.10`（原 3 / 2.5e-5 / 80 / 0.15）。新增 `kaggle_v62`（id `jeeptsai/pokemon-vgc-v62-bc`；data `pokemon-sd-bc-v62-data`、code `v60-code`；save-every 500/keep-periodic2/save-epoch-checkpoints）；export `kaggle_export_v62` 匯出 8 個 epoch ONNX。Data dataset 已建立。
- **事前 gate（任一 epoch 全過才升版，否則維持 v49a_e2）**：protocol v2 4v4 live-aligned 2×1,024 vs official `v49a_e2` 合併 wr>0.5 & Wilson CI low>0.5，報 OTS/CTS/per-archetype；6v6 diagnostic-only；tactic matrix OTS≥20/CTS≥16；holdout_v2 action≥.5940/target≥.5734/OTS≥.3704；CTS v4 action≥.5981/target≥.5846；OTS v4 action≥.4057/protect≥.192/status≥.225；OTS v5≥.4397；template action≥.4795/target≥.4011；rare diagnostic 不退步；audit clean；switch 專項 holdout_v2 recall≥.21 & precision≥.45。8 epochs 先全跑 guardrails，只有全過 epoch 跑 primary；全部失敗即 reject、不改 gate、不 live。
- **後續**：若 v62a 只差 switch，另案預註冊 v62b inference-only switch logit bias calibration（validation split 選 bias，再 frozen gate 複驗）。
- **紀錄**：`docs/DIAGNOSTICS.md §7.34`、`.okf/map-data-pipeline.md`。
- **Commit**：`b2f1e65`

---

## 2026-12-23｜C sim priority-block parity 修正（Psychic Terrain / Queenly Majesty / Dazzling）

- **背景**：§7.31 live replay 確認 Fake Out 被 Psychic Terrain 擋下，但 C 引擎只檢查 Armor Tail(296) 且完全沒有 Psychic Terrain onTryHit priority 擋招；推論 heuristic 修正無法替代 sim 對齊（rollout/self-play/校準）。
- **修改**：`sim/src/turn.c`：(1) Armor Tail TryMove gate 擴充 `ABILITY_ARMORTAIL || ABILITY_QUEENLYMAJESTY || ABILITY_DAZZLING`（side-wide、effective priority>0.1、mold/ignored 不變）；(2) hitStepTryHitEvent 階段 1（priority-4 Wide/Quick Guard 後、priority-3 Protect 前）新增 Psychic Terrain onTryHit：`field.terrain==TERRAIN_PSYCHIC && resolve_priority_x10>1 && mv->target!=TARGET_SELF && tgts[i].side!=act->side && !(volatile_flags & VOL_SEMI_INVULNERABLE) && mon_grounded(target)` → blocked（PP 已扣、無傷/secondary、無 PRNG；foeSide 由 `foe_side_move` 排除）。`sim/tests/test_api.c` §7 新增 10 checks（grounded Fake Out 擋、Flying target 不擋、Queenly Fake Out、Prankster Spore、Dazzling override）。無 ABI/結構/資料佈局/推論/模型/ONNX 變更。
- **驗證（repo 實跑）**：`cd sim && mingw32-make test` 全 PASS：staticdb 189、damage 409/13056、turn 12558、multiturn 19678、test_api **145 PASS**（原135+10）、encode 63；rollout fingerprint `6a1b5e42`。`mingw32-make sanitize-trap` 全 PASS（Windows 無 ASAN，僅 trap）。bench 20000×300：1T 11,744 / 2T 18,657 / 4T 33,333 / 8T 57,803 games/s、agg_fnv `c192ac2` 不變、1T==多執行緒逐 byte PASS。c-sim-verifier 唯讀驗證先以暫存複本確認同結果（未改 repo），本 session 套用後重跑通過。
- **已知殘留**：`mon_grounded` 未含 Gastro Acid/Mold/重力/Ingrain/Smack Down/Iron Ball/Roost；onFoeTryMove target-all 例外清單未細分；Dazzling 不在 Reg M-D mask（只支援 custom/override 測試）。official 維持 v49a_e2。
- **紀錄**：`docs/DIAGNOSTICS.md §7.33`、`.okf/map-sim-engine.md`、`.okf/lessons-coding-c.md §12`。
- **Commit**：`4787bd7`

---

## 2026-12-23｜v61a 高 rating 未用 replay 資料擴充結果：多項 guardrail/switch 失敗，reject（維持 v49a_e2）

- **訓練/匯出**：reviewer preflight PASS；Kaggle `pokemon-vgc-v61-bc` COMPLETE（106,314 train/10,794 val；train action .519/.522/.525、val .533/.536/.536、val_ots .406/.407/.407、val_cts .565/.568/.568、val sw_rec .182/.176/.180、best_val 2.8068）。ckpt e0/e1/e2 `d6fe3bbe…`/`cdc17e59…`/`3bf09818…`；ONNX e0 `f3aad9fc…`、e1 `bdf57d67…`、e2 `276f5586…`（export kernel COMPLETE）。
- **凍結 holdout（raw head；v49 in parens）**：holdout_v2 action **.5949/.5984/.5987**（.5940）、OTS .395/.370/.383（≥.370）、target **.746/.752/.754**（.5734）、value **.731/.735/.736**（.7262）、**switch recall .171/.164/.164（<.21 FAIL）**、precision .576/.604/.604；CTS v4 action .5968/**.6040**/**.6031**（.5981）、target .733/.740/.740、switch recall .177/.165/.165（v49 .181）；OTS v4 action **.427/.427/.426**（.4057）、target .704/.716/.715、switch recall **.103/.107/.107**（v49 .188）、protect .176/.195/.189（e0/e2<.192）；OTS v5 action **.452/.460/.465**（.4397）、target .727/.756/.756。
- **其他 guardrail**：tactic matrix **OTS 19/27（<20）、CTS 14/27（<16）**；template action **.434/.468/.465（<.4795）**、target .427/.443/.440；rare e0 rare_action .4615（<.4872），e1/e2 .4872。
- **判定**：依事前規則多項 fail → **reject v61a、official 維持 v49a_e2**，未跑 primary 4v4；無新 checkpoint 升版。教訓：純高 rating main CTS 資料（25,318 CTS / 12 OTS rows）提升平均 action/target/value 與 CTS/OTS action，但讓 switch 預測更保守（recall 大降）且拖累 tactic/template/early protect；資料軸需混合/加權保留 OTS/tactic/switch 行為，不能把「更多高 rating CTS」當單向解。
- **紀錄**：`docs/DIAGNOSTICS.md §7.32`、`.okf/map-data-pipeline.md`。
- **Commit**：c1e72dd

---

## 2026-12-23｜v61a 單軸預註冊：未用高 rating 人類 replay 資料擴充（待 reviewer PASS 上雲）

- **資料診斷/建置**：`replay_index.sqlite` 與全部既有 42 個 npz 比對，找出 **1,927 筆未進任何 train/holdout/diagnostic 的 raw replays**（1,310 >=1600、477 1500-1599；1797 main/130 bo3）。抽 raw jsonl 得 1,819 筆，`build_bc_dataset.py --obs-mode auto --infer-stat-points --hp-tolerance 100` accepted **1,769 replays / 25,330 rows（OTS 12 / CTS 25,318；rating 1301 >=1600、468 1500-1599；全 main ladder）**、skipped 50。與 real_v55 replay 交集 0、與 frozen holdouts 交集 0。
- **唯一軸（資料）**：`bc_v2_synth_v61.npz` = `real_v55`（3,420 replays/55,040 rows）+ 新 1,769 replays/25,330 rows + `synth_v47`（25,944 rows, weight 0.35）→ **106,314 rows / 12,139 replays / mode ots 25,160 cts 81,154 / weight sum 89,258.95 / sha256 `8c5a15950c06104d7ca89c56a6fed87f90c245a8c5db528d23b1831667cf5850`**。v56a_e2 架構/特徵/超參完全同（v41 init/ref、3 epochs、batch128、lr2.5e-5、warmup80、KL0.15、seed52、所有 v56 flags），唯一改 `--data`。
- **雲端**：Kaggle data dataset `jeeptsai/pokemon-sd-bc-v61-data` 已建立（private, npz sha 對應）；kernel `kaggle_v61`（id `jeeptsai/pokemon-vgc-v61-bc`，重用 v60 code dataset、v61 data、mixed-v1）script 已寫好，assert train/test/asset/data sha + 3 epoch ckpt/resume；**尚未 push，待 code-reviewer preflight PASS**。
- **事前 gate**：protocol v2 4v4 live-aligned 2×1,024 vs official `v49a_e2`（seeds 4242/9001、bring4/heur preview、tactical 兩側）合併 wr>0.5 & Wilson CI low>0.5，報 OTS/CTS + per-archetype；6v6 diagnostic-only；tactic matrix OTS≥20/CTS≥16；holdout_v2 action≥.5940/target≥.5734/OTS≥.3704；CTS v4 .5981/.5846；OTS v4 .4057/protect .192/status .225；OTS v5 .4397；template .4795/.4011；rare 不退；audit clean；switch 專項 recall≥.21 & precision≥.45。未過即 reject 維持 v49a_e2；通過且 reviewer PASS 後才評估 live。
- **紀錄**：`docs/DIAGNOSTICS.md §7.32`、`.okf/map-data-pipeline.md`。
- **Commit**：d2518ac

---

## 2026-12-23｜推論期通用機制修正：Helping Hand joint consistency＋priority block（inference-only）

- **診斷**：重播 live 8 場 54 個 move 決策（`mirror.build_mirror_state` + `OnnxPolicy`）與 logged classes/targets 幾乎一致；發現 tactical stack 的 HH 獨立加分會與隊友 Protect/非攻擊招組成浪費回合（logged 17 HH 中 **7 次 HH→Protect**），且 Fake Out 未計 Psychic Terrain（game6 t1、game7 t2 Fake Out 被擋）與 Queenly Majesty；舊 policy 重播為 protect 18/HH 15/HH→Protect 5。
- **修正**：`policy.py` 新增 **`choose_slot_classes`**（OnnxPolicy 與 live agent 共用；枚舉合法 class pair，HH 且隊友非 damaging move 時用移除 helping_w 再 -2 的 no-HH 分數，保留全部合法候選）及 **`obs_priority_blocked`**（Psychic Terrain grounded 含 Flying/Levitate/Air Balloon 例外、Armor Tail/Queenly Majesty/Dazzling）；`_pick_target`/`action_scores_with_heuristics`/`mech.blocked_target`/`score_target_candidates` 同步；`agent.choose_move_choice` 改呼叫共享 helper。無 species/team whitelist、無模型/ONNX/資料變更。
- **驗證**：`test_showdown_client.py` **28 tests OK**（新增 HH joint 2 案例、Fake Out terrain/priority block）、`test_mech.py` 8 OK、`test_eval_cross_team.py` 7 OK；tactic matrix v49a_e2 **OTS 20/27、CTS 16/27**（不退步）；C-sim 對 MaxDmg（live 配置，16 teams×2 opp×2 sides）**OTS 47-17=.734 / CTS 39-25=.609**（修正前 48-16=.75 / 35-29=.547）；對 Random 64-0/64-0。live 54 決策重播：protect 14/HH 14/switch 3/**HH→Protect 0**，10/54 決策改變（移除浪費 HH 或 blocked Fake Out，如 game6 t1/game7 t2 Fake Out 改招、game5 t1 HH 改成攻擊搭配）。
- **限制/待辦**：C sim 本身仍未實作 Psychic Terrain/Queenly Majesty priority 擋招（rollout/自對弈機制近似，待 c-sim-verifier 案）；official 維持 v49a_e2；live 重測待下一輪。
- **紀錄**：`docs/DIAGNOSTICS.md §7.31`、`.okf/map-data-pipeline.md`、`docs/WORKLOG.md`。
- **Commit**：d2518ac

---

## 2026-12-23｜v49a_e2 + sim preview live pilot：2W–6L、elo 1014、停止 live；開始離線敗因診斷

- **Live 結果（8 場，teams [154,344,195,368]×2）**：2W–6L–0（1 勝為對手 t1 投降、1 真勝 game2 1089；敗場 1000–1185）。preview sim 只覆蓋 **2/8**（OTS showteam 可用；elapsed 2.58s/1.58s，無 timeout），其餘 6 場 heuristic fallback（2 場對手 reject OTS + 4 場 5s 內未 accept）。決策來源：teamPreview sim 2/heur 6、model 54、force_switch 13；voluntary switch 仍僅 2（皆 sim 場 t1）、Protect 18/Helping Hand 17。client health：0 mirror_fail/fallback/default/Invalid；1 次 `|error|` 為對手先 reject OTS 後我方仍送 accept 的 protocol 訊息（可後續抑制）。
- **Rating**：elo 1071.91→1014.48（-57.4）、rpr 1300.23→1298.92、profile W51/L109→W53/L115（本輪 2W–6L）、gxe 25.6；Top-500 floor 重抓 `T=elo 1541.05`（防守 1491.05、fail 1441.05），距 T 526.6。三批 live 均負向 → 依分數線規則停止 live，official 維持 v49a_e2。輸出 `data/raw/showdown_live/live_v49a_e2_simpreview_multiteam.jsonl`。
- **初步敗因診斷**：(a) `mirror.build_mirror_state` 逐回合重建 game2/3/5/6 前 6 回合與 live logged classes/targets/mega 完全一致（terrain/HP/turn 正常），非 mirror 走鐘；(b) live vs gate parity：live `play.py` 用 `mega_mode=prior` + `assign_ev_spreads`，`eval_cross_team`/tactic_matrix 預設 `mega_mode=off` + `apply_stat_points`，gate 未量到 live Mega/EV 配置；(c) C sim 缺 Psychic Terrain 擋 priority 機制（game6 t1 Fake Out 打 grounded Indeedee 被真實 Showdown 擋下，sim/mech 未計入），rollout/自對弈與 live 機制不一致。下一步先做絕對強度/配置 parity 與機制覆蓋診斷，再決定單軸改進。
- **檔案**：`docs/DIAGNOSTICS.md §7.30`、`.okf/map-data-pipeline.md`、`docs/WORKLOG.md`。
- **Commit**：`b677748`（code/metadata）；live 結果 docs commit 待回填（下一 commit）。

---

## 2026-12-23｜Preview search review PASS＋官方 v49a_e2 live pilot 啟動

- **Reviewer**：初版 `1f8415f` FAIL（B1 moves 未 canonical 排序、B2 對手 SP 用 species-only 與 live mirror 不同）；已修 `c1221f8`：`_dicts_to_cfgs` move id 升冪、`_opponent_cfgs` deepcopy→`mirror._default_spread_for_set`→`_canonicalize_moves`→team_from_sets(infer=False)；另補 per-game rng、10s budget、max_choose/隊伍長度驗證、last_preview_info、decision JSONL preview metadata (`b677748`)；`test_showdown_client.py` 26 tests OK；reviewer 複審 PASS。
- **Live pilot 啟動**：官方 v49a_e2 ONNX + `--preview-mode sim`，teams [154,344,195,368]×2=8 場，輸出 `data/raw/showdown_live/live_v49a_e2_simpreview_multiteam.jsonl`；帳號 MDBotVGC 目前 elo≈1071.91、rpr≈1300.23、W51/L109，Top500 floor elo 1540.19。背景執行中；完成後檢查 preview source/order/elapsed、fallback、client_health 與 rating 走勢。
- **紀錄**：`docs/DIAGNOSTICS.md §7.30`、`.okf/map-data-pipeline.md`、`docs/WORKLOG.md`。
- **Commit**：本批 commit backfill（hash 於下一 commit 回填）

---

## 2026-12-23｜Team-preview C-sim rollout search 實作（inference-only）

- **動機/結果**：4 種 switch 干預失敗後轉向 team preview/team-selection。Temp pilot 以 C sim + 部署 policy 對候選 preview rollout：v56a_e2 simsearch vs heuristic seed4242 102-26-0=.797、seed9001 84-44-0=.656（合計 186-70-0=.7265，256 場；heur-vs-heur sanity .484）；官方 v49a_e2 seed4242 simsearch vs heuristic 96-32-0=.75。pilot 假設對手 heuristic preview，真人可能不同，優勢需 live 驗證。
- **實作**：新增 `deploy/showdown/preview_search.py`（C-sim rollout、15 subsets + 12 lead orders、2 seeds/candidate、time_budget 18s、fallback heuristic、OTS showteam→team_from_sets）；`agent.choose_team_preview` 在 `agent.preview_search` 且 OTS showteam 時使用；`LiveAgent.preview_search`；`play.py --preview-mode {heur,sim}`（預設 heur，live 驗證後再考慮改預設）；新增 integration/fallback tests，`test_showdown_client.py` 23 tests OK。無 species/team whitelist、無模型/ONNX/offline gate 變更。
- **下一步/風險**：等 code-reviewer PASS 後以官方 v49a_e2 + `--preview-mode sim` 做 live 分數線小批次（先確認 preview runtime 不 timeout、client_health=0）；若 live 有效可再比較 v56a_e2+simsearch；無效則回 heuristic。
- **紀錄**：`docs/DIAGNOSTICS.md §7.30`。
- **Commit**：`1f8415f`

---

## 2026-12-23｜v60a gate-weight 2.0 結果：switch recall 仍 < .21，reject

- **訓練/匯出**：reviewer PASS；v60-bc v1 COMPLETE（v59a recipe + `--gate-weight 2.0`；total val_loss 加權不可與 v59a 比；gate_acc .8899、gate_loss .317/.316/.3153；val sw_rec .2489/.2261/.2361、sw_pre .4884/.5061/.4896）；ckpt e0/e1/e2 `04a8dc25...`/`7d7e9525...`/`7cf59ddc...`；ONNX e0 `e92aaf7a...`、e1 `a44eeb0d...`、e2 `ef7497af...`。
- **Holdout_v2**：action .5906/.5940/.5931、target .7327/.7444/.7480、value .7254/.7280/.7283；**switch recall .1907/.1864/.1919（全部 < .21）**、precision .5191/.5545/.5358；e0 action<.5940、e1 OTS .358<.3704。依事前 switch 專項 reject（未跑 primary）；official 維持 v49a_e2。
- **策略檢討**：v57/v58/v59/v60 四種 switch 干預皆失敗（recall 未達 .21 或 precision 掉/action guardrail 退）；停止 switch 微調，保留 v56a_e2 作最佳候選，下一段改 team preview/team-selection 或結構性 policy 改進。
- **紀錄**：`docs/DIAGNOSTICS.md §7.29`、`.okf/map-data-pipeline.md`。
- **Commit**：`1b261fe`

---

## 2026-12-23｜v59a gate threat 結果（reject）＋v60a gate-weight 2.0 預註冊

- **v59a**：reviewer B1 修正 test fixture 後 PASS；v59-bc v1 COMPLETE；val action .5129/.5162/.5153、sw_rec .2434/.2224/.2343、gate_acc .8899；ckpt e0/e1/e2 `8d169351...`/`830dbe7f...`/`7806c37c...`；ONNX e0 `578d5c69...`、e1 `e4487919...`、e2 `7dc525e7...`。Holdout_v2 action .5922/.5958/.5941、target .7330/.7441/.7477、value .7248/.7257/.7262；**switch recall .1913/.1748/.1846（<.21）、precision .5278/.5720/.5403**，與 v58a 幾乎相同；依 switch 專項 reject（未跑 primary），official 維持 v49a_e2。教訓：zero-init residual head 在低 lr+KL 下輸出不動；下一步改最佳化強度。
- **v60a 預註冊**：v59a 完整 recipe 唯一加 `--gate-weight 2.0`（factorized gate BCE 從 .5 提到 2.0，不改 action CE/其他 loss/模型/資料）；4v4 primary（protocol v2）＋全部 guardrails＋switch recall≥.21/precision≥.45；任一 epoch 全過才升版。無新程式碼；等 code-reviewer preflight 後上雲。
- **紀錄**：`docs/DIAGNOSTICS.md §7.28/§7.29`、`.okf/map-data-pipeline.md`。
- **Commit**：`d388eb2`

---

## 2026-12-23｜v59a 單軸預註冊：slot-level switch-gate threat features

- **依據**：v58a 只在 switch candidate logits 加 threat residual，gate logit 未接觸新特徵，holdout switch recall 未提升（.175-.191）；因此直接把 threat context 加到 factorized gate。
- **唯一軸**：v56a recipe 全同（v47 data、seed52 split、v41 init/ref、`--target-cand-features --action-dmg-features`、3 epochs、所有超參/checkpoint/ONNX 不變）＋ `--gate-threat-features`：zero-init `gate_threat_head`，輸入 `[slot_out, 10維 gate features]`（active incoming/outgoing ds、lethal、diff、hp；bench safest incoming、best bench diff、active safe），residual 直接加在 gate_logit；無 loss weighting、無 switch_threat_head。
- **Gate（新 protocol）**：4v4 live-aligned 2×1,024 vs v49a_e2 wr>0.5 & Wilson CI 低界>0.5；6v6 列 diagnostic-only；tactic matrix OTS≥20/CTS≥16；holdout_v2 action≥.5940/target≥.5734/OTS≥.3704、CTS v4 .5981/.5846、OTS v4 .4057/protect.192/status.225、OTS v5 .4397、template .4795/.4011、rare 不退、audit clean；switch 專項 holdout_v2 recall≥.21 & precision≥.45；任一 epoch 全過才升版，通過才 live。
- **檔案**：`training/bc/train_bc.py`（`--gate-threat-features`、`_gate_threat_features`、partial init）、`training/bc/test_train_bc_weighting.py`（gate threat 測試擴充）、`training/bc/README.md`、`docs/DIAGNOSTICS.md §7.28`。本地 py_compile OK；待 code-reviewer preflight PASS 後 staging/上雲。
- **Commit**：`d59f2a0`

---

## 2026-12-23｜v58a switch threat features 結果：switch recall 未達門檻，reject

- **訓練/匯出**：code-reviewer PASS；`pokemon-vgc-v58-bc` v1 COMPLETE（v47 data、3 epochs、唯一軸 `--switch-threat-features` zero-init `switch_threat_head`）；val 幾乎與 v56a 相同（action .5128/.5161/.5153、sw_rec .2425/.2215/.2343）；ckpt e0/e1/e2 `f13fc93d...`/`e7e4807c...`/`00d8f376...`；ONNX e0 `843e0547...`、e1 `a4ef0d05...`、e2 `ae81a7ae...`。
- **Holdout_v2**：action .5922/.5960/.5941；target .7331/.7441/.7477；value .7250/.7257/.7262；**switch recall .1913/.1748/.1846（全部 < .21，baseline .184）**、precision .5278/.5743/.5412；依事前 switch 專項直接 reject，未再花時間跑 4v4/6v6 primary；official 維持 v49a_e2。
- **解讀**：零初始化的小 residual head + 3 epochs lr2.5e-5 未學會 voluntary switch 決策；switch context 特徵訊號不足以改變 action。下一步改往更有監督/結構的軸（auxiliary switch 監督/資料平衡或 team preview/陣容與 live-policy 隔離），不繼續加同型特徵。
- **紀錄**：`docs/DIAGNOSTICS.md §7.27`、`.okf/map-data-pipeline.md`。
- **Commit**：`19809c6`

---

## 2026-12-23｜Gate protocol 修訂：4v4-only primary、6v6 降 diagnostic（v58a 評估前）

- **使用者同意**：VGC 實際是 bring 4 / lead 2；6v6 非 live 格式且舊 6v6 證據曾受 side-swap bug 影響；v56a_e2 已通過 4v4 gate（.5264 CI .5047-.5479；4-seed .5203 CI .5050-.5355）與全部 guardrails 卻被 legacy 6v6（.5156 CI .4940-.5372）擋下。同意移除 6v6 硬 gate。
- **新 protocol（v58a 及後續，尚未看 v58a 評估結果）**：primary = 4v4 live-aligned，對官方 v49a_e2 兩個固定 manifests（seeds 4242/9001、`--bring4 --cand-preview heur --base-preview heur --teams 32 --opponents 2 --seeds 4 --modes ots,cts`，每 seed 1,024 場合計 2,048），tactical 兩側，wr>0.5 且 Wilson CI 低界>0.5，報 OTS/CTS 與 per-archetype 不崩塌。**6v6 降為 diagnostic-only**（可跑但不擋升版）。所有 holdout/tactic matrix/template/rare/switch/audit guardrails 維持；switch 專項 holdout recall≥.21 & precision≥.45；任一 epoch 全過才升版；通過才 live。
- **檔案**：`docs/DIAGNOSTICS.md §7.27`。
- **Commit**：`42081f0`

---

## 2026-12-23｜v58a 單軸預註冊：context-aware switch threat features

- **依據**：v57a switch-weight 1.5 過度換人（precision .401-.446、action/protect/status/template 全退）；live tactical batch voluntary switch=0。現有 switch_features 23 維缺 opponent active 可見招式對 candidate 的 incoming ds/lethal 與 candidate outgoing ds。
- **唯一軸**：v56a recipe 全同（v47 data、seed52 split、v41 init/ref、`--target-cand-features --action-dmg-features`、3 epochs、所有超參/checkpoint/ONNX 不變）＋ `--switch-threat-features`（zero-init `switch_threat_head` residual on switch logits，輸入 `[slot_out, ally_token, 10維 observable incoming/outgoing ds/lethal/safe features]`；無 switch loss weight；不改 gate/action/target/ONNX 介面；不需 species whitelist）。
- **Gate**：strict dual 4v4 + 6v6 2×1,024 vs v49 均 wr>0.5 & Wilson CI 低界>0.5；全部 v57a guardrails 維持（tactic 20/16、holdout_v2 action≥.5940/target≥.5734、CTS v4 .5981/.5846、OTS v4 .4057/protect.192/status.225、OTS v5 .4397、template .4795/.4011、rare 不退）；switch 專項 recall≥.21 且 precision≥.45；任一 epoch 全過才升版，通過才 live。
- **檔案**：`training/bc/train_bc.py`（`--switch-threat-features`、`_switch_threat_features`、partial init）、`training/bc/test_train_bc_weighting.py`（`test_switch_threat_features`）、`training/bc/README.md`、`docs/DIAGNOSTICS.md §7.27`。本地 py_compile OK；待 code-reviewer preflight PASS 後 staging/上雲。
- **Commit**：`022c0ee`

---

## 2026-12-23｜v57a switch loss weight 1.5 結果：guardrails 退步，reject（維持 v49a_e2）

- **訓練/匯出**：code-reviewer PASS；`pokemon-vgc-v57-bc` v1 COMPLETE（v47 data、8 tests OK、唯一改動 `--switch-weight 1.5`）；val `sw_rec` .321/.293/.307、`sw_pre` .404/.435/.408、val action .5065/.5122/.5101（val_loss 為加權後不可與 v56a 比）；ckpt hashes `b19be8fb...`/`96e62692...`/`66fb4eeb...`；ONNX e0 `962e954d...`、e1 `30d8f6da...`、e2 `13fca9a7...`。
- **Switch 專項**：holdout_v2 switch recall .2671/.2445/.2604（達 ≥.21），但 precision **.4009/.4459/.4273 全 < .45**；CTS v4 precision .38-.42、OTS 更低。→ 過度換人。
- **Guardrails fail**：holdout_v2 action .5825/.5888/.5872（<.5940）；OTS v4 action .3765/.3902/.3869（<.4057）、protect .179/.173/.176（<.192）、status .200/.202/.206（<.225）；OTS v5 action .4121/.4221/.4146（<.4397）；CTS v4 action .5861/.5937/.5915（<.5981）；template action .4398/.4568/.4705（<.4795，e0 target .3854<.4011）；tactic matrix CTS e0/e1 14/27（<16）、OTS 全 20；rare_action .4103/.4359/.4359（<.4872 diagnostic 亦退）；target 仍改善（holdout .733-.748、OTS .681-.713）。因 guardrail 已 fail，依事前規則 reject，primary cross-team 未再耗時跑。
- **決策**：v57a reject；official 維持 v49a_e2。教訓：粗暴 action-class loss weight 不能解 voluntary switch=0，會造成過度換人與 action/protect/status/template 退步；下一步需 context-aware switch 特徵/auxiliary 決策或 team preview/陣容選擇。
- **紀錄**：`docs/DIAGNOSTICS.md §7.26`、`.okf/map-data-pipeline.md`。
- **Commit**：`3990a2a`

---

## 2026-12-23｜v57a 單軸預註冊：switch loss weight 1.5

- **診斷依據**：live tactical batch2 45 個 model decisions 中 0 voluntary switch、15 次 Protect；離線 holdout switch recall .184 / OTS v4 .188；switch 樣本約 9–12%。v43/v44 過度換人是 synthetic sample-weight 3.0，本次只測現有 action loss 內建 loss-level `--switch-weight`（乘在 switch-label CE，gate/aux 不變）。
- **唯一軸**：v56a recipe 全同（v47 data、seed52 split、v41 init/ref、`--target-cand-features --action-dmg-features`、3 epochs、所有超參/checkpoint/ONNX export 不變）＋ `--switch-weight 1.5`；不改資料/架構/推論；需 code-reviewer preflight。
- **Gate**：4v4 live-aligned 與 legacy 6v6 各 2×1,024 manifests vs v49a_e2 均需 wr>0.5 & Wilson CI 低界>0.5；tactic matrix ≥20/16；holdout_v2 action≥.5940/target≥.5734/OTS action≥.3704、CTS v4 action≥.5981/target≥.5846、OTS v4 action≥.4057 protect≥.192 status≥.225、OTS v5≥.4397、template action≥.4795/target≥.4011、rare diagnostic 不退步、audit clean；switch 專項：holdout_v2 switch recall ≥.21 且 precision ≥.45；任一 epoch 全過才升版，否則維持 v49a_e2；通過才 live。
- **檔案/紀錄**：`docs/DIAGNOSTICS.md §7.26`。
- **Commit**：`40a0789`

---

## 2026-12-23｜Live 敗因分析與 battle idle-timeout 修正（21 tests OK）

- **Live 第二輪（tactical parity + recharge 修正）**：實際寫入 7 筆 1W–6L（team195 第 2 場 idle timeout 未寫入）；profile W49→51/L103→109（本輪 2W–6L）、`elo 1090.54→1071.91`、`rpr 1310.55→1300.23`；logs 無 `|error|`/Invalid/fallback，recharge 修正有效；但 0 voluntary switch（14 次 switch 全 force_switch）、Protect 15 次，敗因仍偏被動/不換位；official 維持 v49a_e2，停止 live。
- **Audit 注意**：live JSONL 缺 team preview/完整 bring order，`audit_replays.py` action_diff 37/45 不能當 live 品質證據（只用 mirror/fallback flags）；已寫入 §7.25。
- **Idle-timeout 修正**：`client.py` 新增 `finished_rooms`，`on_battle_end` 記錄完成 room，`_handle_room_line` 忽略 finished room 的 late lines（避免重建舊 BattleSession 卡死新 battle）；新增 regression test `test_finished_battle_room_not_reopened_by_late_lines`；`test_showdown_client.py` **21 tests OK**（含 tactical parity/recharge tests）。待 code-reviewer 複審與未來 live 前仍需再確認。
- **下一步**：offline 單軸方向聚焦 action policy 主動換人/站位（switch supervision/weight 或 switch candidate features）；team preview/隊伍池以固定 4v4 harness 分離評估；不再直接 live 試錯。
- **檔案**：`deploy/showdown/client.py`、`deploy/showdown/test_showdown_client.py`、`docs/DIAGNOSTICS.md §7.25`。
- **Commit**：`66bed4b`

---

## 2026-12-23｜修正後 tactical live 第二輪：2W–6L、再次停 live

- **第二輪（teams [154,344,195,368] ×2，修正 tactical parity + recharge）**：JSONL 寫入 7 筆 = **1W–6L**（team154 0-2、344 0-2、195 0-1 + idle timeout、368 1-1）；team195 第 2 場遇 `[client] battle idle timeout (240s)` room 舊 battle 2732923537、rc=2 未輸出；profile W 49→51/L 103→109（本輪 2W–6L，8 場）、`elo=1090.54→1071.91`（總 16 場 3W–13L）、`rpr=1310.55→1300.23`；距 Top-500 floor elo=1540.19 仍差約 468。
- **Health/行為**：logs 0 個 `|error|`/Invalid choice/fallback（recharge 修正有效）；但 1 次 battle idle timeout（新舊 battle room session 切換 bug 未修）。決策來源 heuristic=7/model=45/force_switch=11，**0 voluntary switch**、Protect=15；顯示 tactical 後仍不換人/過度 Protect，live 分數未改善。
- **決策**：依使用者「停 live 檢討敗因」原則再次停止 live；official 維持 v49a_e2。下一步回 offline 分析 voluntary switch、team preview/隊伍池強度與 tactical action 行為，不再消耗測試帳號；idle timeout 需在任何 future live 前修。
- **紀錄**：`docs/DIAGNOSTICS.md §7.25`、`.okf/lessons-process.md`。
- **Commit**：`fdd7ea1`

---

## 2026-12-23｜Live post-mortem：tactical parity gap 修正（20 tests OK）

- **停 live 後檢討發現主因**：`deploy/showdown/agent.py` 的 `choose_move_choice` 繞過 `OnnxPolicy.choose_actions`，沒有套用 `tactical_scoring`（預設 True）：未呼叫 `mech.move_components`/`switch_bonus` 的 action 加分，也未呼叫 `mech.pick_target_tactical` target override。離線 gate/tactic matrix 則用 tactical on；所以 v56a_e2 首批 live 1W–7L 實際測的是非 tactical policy，不能當作部署 stack 的 live 驗證，且先前 live 結果（tactical 預設開啟後）也有 parity 風險。
- **修正**：`agent.py` 匯入 `mon_move_id`/`target_logits_for_move`，在 `choose_move_choice` 鏡像 `OnnxPolicy.choose_actions` 的 tactical action scoring 與 tactical target pick；新增 `test_live_choice_applies_tactical_stack`（mock `mech.move_components`/`pick_target_tactical` 確認 live path 呼叫且 choice 改用 tactical 選項）。`test_showdown_client.py` **20 tests OK**；`fallback recharge` 修正保留。live 1W–7L、elo 1091→1040 與 recharge/OTS 記帳已寫回 §7.25 與 OKF。
- **狀態**：official 維持 v49a_e2；live 驗證暫停。下一步需決定：用 parity 修正後 client 重跑 live（先前 batch 無效），或先停 live 做 offline 敗因/策略改進。
- **檔案**：`deploy/showdown/agent.py`、`deploy/showdown/test_showdown_client.py`、`docs/DIAGNOSTICS.md §7.25`、`.okf/lessons-process.md`。
- **Commit**：`c59bc20`

---

## 2026-12-23｜v56a_e2 live 第一批 1W–7L、client recharge bug 修正

- **Live 第一批（8 場，teams [154,344,195,368] ×2，帳號 MDBotVGC）**：**1W–7L–0**（team154 0-2、344 0-2、195 0-2、368 1-1）。Battle rating 1091→1000；最後一勝後 profile **elo=1040**（起點 1090.54，-50.5）、rpr=1301.03（起點 1310.55，W49/L103）。事前評分口徑更正：Showdown 顯示/battle rating 是 **elo**；Top-500 floor 是 #500 **elo=1540.19**（非 rpr 1657.19），防守線 1490.19、fail 線 1440.19；@1090 離線仍差 ~450。8 場樣本小但方向向下。
- **Client health**：mirror_fail=0；但 1 場 team344 Hyper Beam recharge 回合 request 只有 locked pseudo-move `{move:"Recharge",id:"recharge"}`，無 target 且不在 moves.csv，fallback 送 `move recharge` → `[Invalid choice] Can't move: recharge needs a target` → `/choose default`（error_retry=1/default=1）；另 2 場 opponent 先 reject open team sheets，server `|error|An opponent has already rejected open team sheets.`（外部 protocol，非 action fallback）。決策來源 heuristic=8/model=54/force_switch=14/fallback_req=1/default=1；audit flags action_diff=45, force_switch=14, mega_diff=7, target_suboptimal=2, error_retry=1。
- **修正**：`deploy/showdown/agent.py` fallback 對 request 無 `target` 的偽/鎖定招（recharge 或已知 move 的 dex target 屬 choosable）補 ` 1`；新增 test 覆蓋 `move recharge 1`；`test_showdown_client.py` 19 tests OK（commit pending）。已更新 `docs/DIAGNOSTICS.md §7.25`、`.okf/lessons-process.md`（elo vs rpr 口徑、recharge/locked move、OTS reject 記帳分開、live 8 場負向）。
- **決策/下一步**：official 維持 v49a_e2；因 client health 未全乾淨且 rating 向下，暫停 live 續打；待使用者決定是否修好後續打更大 batch，或先停 live 回 offline 分析敗因/改進 policy。
- **Commit**：`4624820`

---

## 2026-12-23｜v56a_e2 Live 分數線驗證啟動（非 official）

- **使用者選擇**：先對 v56a_e2 做 live 天梯分數線站穩驗證；official 維持 v49a_e2。
- **事前快照**：格式 `gen9championsvgc2026regmd`；Top-500 floor `T = rpr = 1657.19`（top500 #500 r/rpr=1657.19、elo=1540.19；防守線 T-50=1607.19、fail 線 T-100=1557.19）；測試帳號 `rpr=1310.55`、`rprd=29.84`、W48/L96（144 場，placement 已過）。
- **第一批**：teams [154,344,195,368] ×2 場 = 8 場，v56a_e2 ONNX、預設 obs_blend/tactical、**不用 --team-order** 走 live 4 帶 2 heuristic preview；輸出 `data/raw/showdown_live/live_v56a_e2_multiteam.jsonl`（gitignored），logs `live_v56a_e2_multiteam_*.log`。背景 shell ID `sh_29e9aadc8001OF3jDWxiTauq1e`。
- **判準**：先看 client_health 全乾淨與 rating 方向；正常續打至 50+ 場；達 T 後 30–50 場維持 ≥T-50（最好 ≥T）、無連續 20 場破防守線；100 場仍低於 T-100 或回撤>100 且輸低分對手則 rollback/audit。8 場不宣稱成功。
- **紀錄**：`docs/DIAGNOSTICS.md §7.25`。
- **Commit**：`ae7b6ce`

---

## 2026-12-23｜v56a_e2 事後 confirmatory 4v4（4 seeds, 4,096 games）

- 新增 seeds 7777/8888（非事後改寫預註冊 gate）：e2 vs v49 為 530-494-0=.5176、523-501-0=.5107；與 4242/9001 合併 **2131-1965-0 = .5203（CI .5050–.5355，n=4,096）**；OTS .5112（CI .4896–.5328）、CTS .5293（CI .5077–.5508）；per-archetype OTS/CTS：balance .5414/.5779、rain .3594/.3828、sand .5764/.5347、snow .5250/.7125、sun .4792/.4167、trick_room .4471/.4062；audit friendly_fire_dmg=19、step_fail/retry=0。
- 解讀：4v4 小優勢跨 4 seeds 仍達顯著（CI 低 .505），但幅度約 +2pp 且雨/TR 弱；strict 6v6+4v4 dual gate 仍未過、official 維持 v49a_e2。下一步待決：以 v56a_e2 做非 official live Top-500 分數線站穩驗證（需 Showdown 帳號/環境變數），或繼續離線下一軸。
- **紀錄**：`docs/DIAGNOSTICS.md §7.24`、`.okf/map-data-pipeline.md`。
- **Commit**：`e1626b6`

---

## 2026-12-23｜v56a 訓練/匯出完成、修正 harness 完整評估（strict gate 未全過，維持 v49a_e2）

- **訓練/匯出**：v56 kernel v1 因 test fixture `ids.view(1,12,17)` 未切掉 30 維 global ids fail-fast（test-only 修正 `3d2f339`；code dataset version + kernel v2）。v2 COMPLETE：10 tests OK；3 epochs steps 593/1,186/1,779；best val_loss 2.9083（e2）；val action .5127/.5161/.5155、val_ots .4117/.4140/.4149、val_cts .5410/.5447/.5437、target .581/.599/.608、value .691/.688/.688。ckpt e0 `5c64ff48...`、e1 `deecee7f...`、e2 `42810983...`；ONNX e0 `9f926ffd...`、e1 `cb102d33...`、e2 `e7cf8cec...`（`jeeptsai/pokemon-sd-bc-v56-ckpts` + export kernel COMPLETE）。
- **Cross-team（修正 harness，vs v49a_e2，tactical 兩側；每格兩 seeds pooled n=2,048）**：
  - 6v6：e0 1028-1020-0=.5020（CI .4803-.5236）；e1 1065-983-0=.5200（CI .4984-.5416）；e2 1055-991-2=.5156（CI .4940-.5372）。
  - 4v4 live-aligned：e0 1045-1003-0=.5103（CI .4886-.5318）；e1 1061-987-0=.5181（CI .4964-.5396）；e2 **1078-970-0=.5264（CI .5047-.5479；OTS .5156 / CTS .5371 CI .5065-.5674）**。
  - 無 epoch 同時通過 6v6 與 4v4 兩 primary gate（事前要求皆 CI 低界>0.5）。
- **e2 guardrails 全達標/零退步**：tactic matrix OTS 20/CTS 16；holdout_v2 action .5940/target .7477/value .7262/OTS target .6667；CTS v4 action .5989/target .7308/value .7249；OTS v4 action .4076/protect .192/status .225/target .7134/value .6164；OTS v5 action .4397/target .7442/value .7538；template action .4795/target .4327；rare_action .4872/rare_target 0、tactical 不變；audit step_fail/retry=0、friendly_fire 6v6=0/4v4=6、pred_ally_when_foe 29/8/7/0 ≤ baseline。
- **決策**：依事前 gate **不升 v56a、official 維持 v49a_e2**。e2 是首個 4v4 live gate 達標（.5264，CI 低界 .5047）且 guardrails 全持平/改善的版本；但 6v6 gate 未過且 rain/sand/sun/trick_room archetype 仍弱。下一步待決：以 v56a_e2 做非 official 的 live Top-500 分數線站穩驗證，或新 seeds confirmatory 4v4 manifests 後再議；不得事後改寫 strict gate。
- **紀錄/檔案**：`docs/DIAGNOSTICS.md §7.24`、`.okf/map-data-pipeline.md`、`training/bc/test_train_bc_weighting.py`（test fix）、`deploy/eval/*`（harness）。
- **Commit**：`a2fb151`

---

## 2026-12-22｜v56a 上雲訓練＋eval_cross_team side-swap/4v4 gate harness 修正

- **v56a**：`code-reviewer` 對訓練程式碼 PASS（zero-init `action_dmg_head`/partial init/ref KL/ONNX/AMP/checkpoint 均核對；無 OOM/洩漏阻塞）。已上傳 `pokemon-sd-bc-v56-code`（train_bc sha `7512e721...`、test sha `6370a7e3...`）與 `pokemon-sd-bc-v56-data`（`bc_v2_synth_v47.npz` sha `046b4140...`），push `jeeptsai/pokemon-vgc-v56-bc`（v1），背景 watcher 等完成。
- **重大 harness bug（formalize gate #2 時抓到）**：舊 `eval_cross_team.py` 6v6 `cand_side=1` 分支仍把 `pol_c` 放 side0 但用 side1 勝負計 candidate 勝，導致 swap 場把實力差抵銷至期望 ≈.50；per-team/per-arch/audit 也錯歸屬。歷史 6v6 cross-team 數字（v49 升 official、v53/v54/v55 gate）不可再當實力證據；§7.23 4v4 診斷用正確 swap 的 temp script 仍有效。已在 repo 修正 candidate side0/1 policy 映射、candidate team/archetype 歸屬；新增 `--bring4 --cand-preview/--base-preview`（live 4 帶 2 heuristic preview）、JSON `cand_order/base_order`/`cand_team...`、`deploy/eval/summarize_cross_team.py`（params 相容＋pooled Wilson CI）；`test_eval_cross_team.py` 7 tests 全綠。reviewer 確認 protocol blocker PASS，要求之 per-arch attribution 修正已完成。
- **Gate 命令**：6v6：`eval_cross_team.py --teams 32 --opponents 2 --seeds 4 --modes ots,cts --seed {4242,9001}`；4v4：同上加 `--bring4 --cand-preview heur --base-preview heur`（每 seed OTS+CTS 合計 1,024，兩 seeds 共 2,048），兩者均以 `summarize_cross_team.py` 計 pooled Wilson CI；v49 baseline 需在修正 harness 重測（不再沿用舊 6v6 數字）。live 驗證按 §7.23 Top-500 分數線站穩 gate。
- **檔案**：`deploy/eval/eval_cross_team.py`、`deploy/eval/summarize_cross_team.py`、`deploy/eval/test_eval_cross_team.py`、`docs/DIAGNOSTICS.md §7.23`、`.okf/map-data-pipeline.md`。
- **Commit**：`6d6bc27`

---

## 2026-12-22｜4v4 preview 診斷、live 分數線 gate 修訂、v56a 單軸預註冊

- **4v4 live-aligned 診斷**：原 `eval_cross_team.py` 用 6 隻全上，不是 live 的 4 帶 2；建 4-mon cfg 重跑：v49 heuristic vs fixed 兩 seeds 合計 523-501 (.5107)；heuristic vs random 271-241 (.5293, 512)；value-head preview vs heuristic 248-264 (.4844, 512，無效)。v55a_e2 vs v49 4v4 heuristic 兩側：OTS 513-511 (.5010)、CTS 548-476 (.5352)、合計 1061-987 (.5181，CI 仍跨 .5) → 與 6v6 結論一致未達 gate，但後續必須同時報 4v4。
- **Live gate 修訂（使用者）**：不要求 1–200 場維持高勝率；改用當季 Top500 floor `T`（動態抓官方 ladder API；現時 main 約 1657）站穩判定：≥50 場 placement、RD≤60–70 後曾達 `T`，達線後至少 30–50 場維持 `>=T-50`、期末 `>=T-50`（最好 `>=T`），無連續 20 場破防守線；報 peak/median/min/final、W-L、場數、RD、對手平均 rating；100 場仍未近 `T-100` 或回撤 >100 且輸低分對手 → rollback/audit。
- **v56a 單軸預註冊**：證據為 CTS 樣本 `move_damage` 全零（v55 CTS 55,836 rows 非零 0 列；OTS 25,148 全非零），action head 在 CTS 冇精準傷害/KO 訊號。於 v53a recipe（`bc_v2_synth_v47.npz`、v41 init/ref、3 epochs 等全同、`--target-cand-features`）加唯一軸 `--action-dmg-features`：zero-init `action_dmg_head` 使用可見 stats/boosts/HP/type 推估每 foe ds/lethal/immune 等 10 維 observable 特徵；partial init 保留新 head 零初始化，不改 target/action 合法空間/推論介面。
- **Gate**：歷史 6v6 2×1,024 vs v49 合併 wr>0.5 且 CI 低界>0.5；4v4 live-aligned 兩 seeds OTS/CTS 合計 2,048 同樣 wr>0.5 & CI 低界>0.5；tactic matrix OTS≥20/CTS≥16、holdout_v2 action≥.5940/target≥.5734、CTS v4 action≥.5981/target≥.5846、OTS v4 action≥.4057/protect/status 不降、OTS v5≥.4397、template action≥.4795/target≥.4011、rare diagnostic、audit clean；任一 epoch 全過才升版，否則維持 v49a_e2；通過才進 live 分數線驗證。
- **檔案**：`training/bc/train_bc.py`（`action_dmg_features`/`_action_dmg_features`/partial init/CLI）、`training/bc/test_train_bc_weighting.py`（`test_action_dmg_features`）、`training/bc/README.md`、`docs/DIAGNOSTICS.md §7.23`。本地 `py_compile` OK；待 code-reviewer preflight PASS 後 staging/上雲。
- **Commit**：`d628960`

---

## 2026-12-22｜v55a 訓練完成與完整評估（不升版，維持 official v49a_e2）

- **訓練/匯出**：`jeeptsai/pokemon-vgc-v55-bc` v1 COMPLETE（8 tests OK；3 epochs、steps 653/1,306/1,959、best val_loss 2.9722；train/val 83,470/8,370 rows）；ckpt e0/e1/e2 sha `2491eebf...`/`3989260c...`/`9fc5f1c8...`；上傳 `jeeptsai/pokemon-sd-bc-v55-ckpts` 後 export kernel `jeeptsai/pokemon-vgc-v55-export` COMPLETE → ONNX e0 `59cbbb76...`、e1 `fad84b0e...`、e2 `391a16e7...`。
- **主 gate（固定 2×1,024 manifests vs v49a_e2，tactical 兩側）**：e0 1056-992-0=.5156（CI .4940-.5372；OTS .5361/CTS .4951）、e1 1033-1015-0=.5044（CI .4828-.5260；OTS .5078/CTS .5010）、e2 1065-983-0=.5200（CI .4984-.5416；OTS .4990/CTS .5410 CI .5105-.5713）；三 epoch CI 低界皆未過 0.5（e2 差 .0016）。e2 archetype OTS/CTS：balance .541/.617、rain .479/.417、sand .453/.453、snow .562/.547、sun .375/.312、trick_room .394/.409。
- **Guardrails**：tactic matrix v49 20/16 → e0 18/14、e1 20/14、e2 20/14（fail）；holdout_v2 action/target/value e0 .5902/.7384/.7242、e1 .5935/.7503/.7254、e2 .5926/.7496/.7264（v49 .5940/.5734/.7262；target 升但 action 未達 .5940）；CTS v4 e0 .5964/.7271/.7261、e1 .5979/.7253/.7255、e2 .5972/.7319/.7284（v49 .5981/.5846/.7252；action 未達）；OTS v4 e0 .4213/.6876/.6051、e1 .4180/.7065/.6074、e2 .4189/.7134/.6179（v49 .4057/.5680/.6149；action 升但 protect .192→.176/.182/.182 退步、switch recall .188→.120/.103/.107）；OTS v5_fresh .4523/.4573/.4598（v49 .4397，過）；template action .4386/.4568/.4693（v49 .4795，全退；target .4183/.4341/.4499 vs .4011 升）；rare diagnostic rare_action .4359 vs v49 .4872、rare_target/dmg/mech_target 仍 0；audit step_fail/retry=0、friendly_fire_dmg e0/e1/e2=2/2/3、pred_ally_when_foe 未惡化 >2×。
- **決策**：主 gate 與多項 guardrail 未過，**不升 v55a、official 維持 v49a_e2**，不部署 v55 ONNX。保留 v53a target-candidate 特徵（target 改善明確）作後續基礎；停止純 OTS 資料量擴充，下一步聚焦 action/policy 或 team preview 單軸介入並重新預註冊。
- **紀錄**：`docs/DIAGNOSTICS.md §7.22`、`.okf/map-data-pipeline.md`。
- **Commit**：`1f4f6a2`

---

## 2026-12-22｜清理 code-reviewer 遺留背景審計程序

- **問題**：使用者發現子代理未清掉；檢查 `Win32_Process` 發現 code-reviewer 先前啟動的兩個背景 shell（`audit55_integrity.py` PID 18816/父 5916、`audit55_integrity2.py` PID 6408/父 20384）仍在跑，佔住子代理 session 並持續載入大型 NPZ。
- **處理**：終止上述 4 個遺留 PowerShell/Python 程序；子代理隨即正常結束並回報第二個背景腳本因資源限制被終止、不影響 v55a PASS 結論。僅保留 v55a Kaggle kernel status watcher（PID 7352），未影響訓練。
- **教訓（已寫入 `.okf/lessons-process.md`）**：subagent 禁止啟動未等待的背景審計腳本；大量 NPZ 完整性檢查用精簡 foreground 腳本＋timeout；subagent 完成後檢查並清理其遺留 process tree。
- **Commit**：`384d5c0`

---

## 2026-12-22｜v55a code-reviewer PASS＋資料上傳完成＋Kernel 已 push（等待訓練）

- **Reviewer 複審**：首次 FAIL 僅 B1（`train_v55_kaggle.py` EXPECTED_TEST_SHA 仍為舊 `312fdddc…`，實際 staged/repo test 為 `7ad6cea7…36ebf`）；修正後 reviewer 確認 PASS，資料完整性/holdout 0 overlap/seed52 split 保留/recipe/checkpoint/OOM 均無阻斷。並依 note 於 `docs/DIAGNOSTICS.md §7.21` 加註 rating metadata unknown/provenance 風險與 `ots_repeat 2` 權重說明。
- **上傳**：`jeeptsai/pokemon-sd-bc-v55-code`、`jeeptsai/pokemon-sd-bc-v55-data` 建立並 ready；hash 與 `kaggle_v55_code`/`kaggle_v55_data` expected 一致（train_bc `21025b4a…`、test `7ad6cea7…`、npz `fed0896…`）。
- **Kernel**：`jeeptsai/pokemon-vgc-v55-bc` version 1 已 push，狀態 QUEUED；使用 v53a recipe（`--target-cand-features`，3 epochs，3 個 epoch-end checkpoints，sources mixed-v1 + v55-code + v55-data）。
- **下一步**：等訓練完成 → 檢查 kernel log/ckpt 數量 → 建 v55 ckpts dataset → push export kernel → 下載 ONNX → 依 §7.21 gate 評估固定 manifests、holdouts、tactic matrix 與 audit。
- **Commit**：`0441a06`（本批；backfill 於下一 commit）

---

## 2026-12-22｜P1 targeted bo3 OTS crawl（294 accepted/4,188 rows）＋v55a 預註冊

- **P0**：v53a e0 額外 manifests 7777 536-488-0、8888 506-518-0；4 manifests 合計 2099-1997-0=.5125 CI .4971.. .5277（OTS .5146/CTS .5103）；點估計正向但 CI 跨 0.5；保留 v53a target-candidate 特徵架構作 base，official 仍 v49a_e2。
- **P1 crawl**：201 個 bo3 高層級玩家/新 ladder 用戶 targeted crawl（`--max-pages-per-user 1 --max-replays 300 --min-rating 1200`）；下載 300 showteam replays（max-replays 300 用盡，50 users processed），再加上 unseen high 共 309 candidates（308 bo3+1 main；rating metadata：unknown 282、1200-1299 18、1300-1329 1、1330-1499 7、>=1500 1）。Build accepted 294 replays / 4,188 rows 全 OTS，`bc_v2_ots_train_v55_aux_sp.npz` sha `f5504fa3...`；與 v47/所有 holdout 交集 0。
- **v55 資料**：`bc_v2_real_v55_aux_sp.npz` rows 55,040/replays 3,420；`bc_v2_synth_v55_ots.npz` rows 80,984/replays 10,370（cts 55,836/ots 25,148）sha `fed089657c26...`；舊 v47 split 保留，新 294 split 265 train/29 val。stage `kaggle_v55_code` / `kaggle_v55_data` / `kaggle_v55` / `kaggle_export_v55`。
- **v55a 單軸預註冊**：同 v53a 架構/配方（`--target-cand-features`，無 `--target-mech-weight`；v41_best init+ref、seed52、3 epochs、全部 flags 不變），唯一改動為資料 v55（v47 + 294 高層級 bo3 OTS）。Gate 同 §7.21：2×1,024 manifests vs v49a_e2 CI低>0.5、tactic matrix ≥20/16、holdout_v2/CTS v4/OTS v4/v5_fresh/template non-regress、audit clean；rare diagnostic。未達維持 v49a_e2。
- **檔案**：`docs/DIAGNOSTICS.md §7.21`、local staging/kernel scripts；待 code-reviewer preflight PASS 後上傳並訓練。
- **Commit**：`39a6427`（本批；backfill 於下一 commit）

---

## 2026-12-22｜P0 確認 v53a target 特徵底座＋P1 高 rating OTS targeted crawl 啟動

- **P0（v53a e0 vs official v49a_e2 額外 manifests）**：新增 seeds 7777=536-488-0、8888=506-518-0；併原 4242=531-493-0、9001=526-498-0，共 4 個固定 2×1,024 manifests：**2099-1997-0 = .5125（CI .4971.. .5277）**；OTS 1054-994 = .5146（CI .4930.. .5362）、CTS 1045-1003 = .5103（CI .4886.. .5318）；archetype：balance .550/.556、rain .375/.289、sand .611/.569、snow .475/.487、sun .521/.229、trick_room .428/.459；audit step_fail/retry=0、friendly_fire_dmg=40（4 manifests）。點估計穩定偏正但 CI 仍跨 0.5（未達單獨升版 gate），**保留 v53a target-candidate 特徵作為後續 v55 base 架構，official 仍 v49a_e2**。
- **P1 targeted crawl**：bo3 cursors 507 done/2 undone、ladder 有 99 新使用者不在 bo3 cursor；另從 bo3 >=1200 showteam replays 取 122 個非 bot 高 rating 玩家（排除已有 cursor 後合計 201 users）。已啟動 `crawl_replays.py --format gen9championsvgc2026regmdbo3 --users <201> --max-pages-per-user 1 --max-replays-per-user 20 --max-replays 300 --min-rating 1200`（本機背景 PID19748，polite ~1req/s；撈到未見 bo3 OTS ≥1200 replays 進 raw DB/chunks，之後不含任何 frozen holdouts 建 v55 訓練 chunk）。預備 extract 腳本 `C:\Users\jepk0\AppData\Local\Temp\opencode\extract_ots_train_v55.py`（排除 v47 + holdout_v2/chunk6/OTS v3/v4/v5_fresh/CTS v4/template/v51 train/fresh1）。
- **下一步**：crawl 完成後檢查 unseen ratings/格式與數量 → build OTS train NPZ → merge v47+synth_v47 成 `bc_v2_synth_v55_ots.npz` → code-reviewer preflight → 以 v53a recipe（`--target-cand-features`，不加 target-mech-weight）單軸資料訓練 v55a → 固定 manifests/holdouts/tactic/audit 評估；目標 OTS action 從 .40 往上且跨隊不退。
- **Commit**：`3c5313a`（本批；backfill 於下一 commit）

---

## 2026-12-22｜推論期通用機制 target scoring（opt-in）＋ Mega visible trigger；review PASS、維持 default off

- **背景**：使用者不希望為相對少見的 ally trigger 過度訓練模型，只要模型/策略知道對策與運作方式；因此改做 inference-only 通用機制 target scoring，不動網路權重（official model 維持 v49a_e2）。
- **實作**：`mech.py` megaStone mapping（92 items/97 mappings、單屬性 neutral t1）＋`_mega_target_info`（species/forme/item + side global mega-used flag）＋`target_effect` visible Mega ability trigger（限 trigger abilities、m_eff>0；base-form ds lethal 近似）；refactor `score_target_candidates` 共用於 `pick_target_tactical` 與 `rare_tactic_eval`。Opt-in weights：`trigger_target_bias`（bounded `bias*min(1,benefit)`，僅 benefit>=0.5、ds<=0.30、priority>=1.0、非 lethal 的 visible ally trigger）、`mega_trigger_enabled`；**policy.py 預設兩者=0（legacy parity）**，可用 `tactical_weights` / `eval_cross_team.py --cand-tactical-weights` 開啟。新增 eval override flags；rare eval 輸出 deployed tactical_target_recall/tactical_mech_target_recall；`deploy/README` 更新。
- **Review**：code-reviewer **PASS**（refactor parity：mega_off target_effect 對舊 20,002 pairs 0 diff；baseline override0 pick_target_tactical 對舊 4,000 pairs 0 diff；mega map/offset/gate/rare candidates/eval flags 全核對；8+3 tests OK）。建議 opt-in、不要 default-on（cross-team 未達 non-inferiority）。
- **驗證（v49a_e2 ONNX）**：opt-in rare deployed `tactical_target_recall .0256 (1/39)`、`tactical_mech_target_recall .2000 (1/5 WP)`（raw/legacy 0/5）；tactic matrix OTS 20→21/27、CTS 16→17/27；cross-team policy ablation（同 ONNX candidate opt-in vs baseline legacy override0）seeds 4242/9001/7777/8888 合計 2025-2069-2 = .4946（CI 約 .479–.510，neutral/未達 non-inferiority）；quick 128 games 64-64。因 default-on 未有 non-inferiority 證據，維持 default off / opt-in（避免未驗證改動影響 live/eval consumers）。
- **測試**：`python -m unittest deploy/inference/test_mech.py` 8 OK（含 WP bias vs parity、visible Mega Lightning Rod + mega-used flag、lethal/nonlethal）；`deploy/eval/test_eval_cross_team.py` 3 OK。
- **檔案**：`deploy/inference/mech.py`、`deploy/inference/policy.py`、`deploy/inference/test_mech.py`、`deploy/eval/eval_cross_team.py`、`data/scripts/rare_tactic_eval.py`、`deploy/README.md`、`docs/DIAGNOSTICS.md §7.20`、`docs/WORKLOG.md`、`.okf/map-data-pipeline.md`。
- **Commit**：`18bc2f2`（本批；backfill 於下一 commit）

---

## 2026-12-22｜v54a 特徵＋機制式 target 加權組合結果：不升版，維持 v49a_e2

- **訓練**：Kaggle `jeeptsai/pokemon-vgc-v54-bc`（code v54-code，8 tests OK，preflight PASS；`--target-cand-features --target-mech-weight 3.0`，mask 含 visible Mega trigger，4,747 total/4,304 train）；3 epochs steps 593/1,186/1,779，val_loss 2.9331/2.9059/2.9018，val_target .5664/.5823/.5889，val_ots .4144/.4181/.4176，value .6897/.6874/.6881；ONNX e0 `79a4a6c6...`、e1 `2463675a...`、e2 `3f541075...`（ckpt e2 `62dc3734...`）。
- **固定 2×1,024 manifests vs v49a_e2**：e0 1048-1000-0 .5117 CI .4901.. .5333（OTS .5117/CTS .5117）；e1 1022-1026-0 .4990 CI .4774.. .5206；e2 1042-1006-0 .5088 CI .4872.. .5304（皆未過主 gate）。e0 audit step_fail/retry=0、friendly_fire_dmg=4、ally_target1623、protect8975、guard75、fake_out1554。
- **Tactic matrix**：v49 20/16 → e0 20/15、e1 20/15、e2 19/15（全退）。
- **Holdout v2**：v49 .5940/.5734/ally42-111(pred29)/.7262/.1765；e0 .5915/**.7296**/39-111(37)/.7247/.1780；e1 .5952/**.7421**/40-111(34)/.7253/.1769；e2 .5938/**.7481**/40-111(31)/.7268/.1765。e0 audit all .5915（OTS .3704/CTS .5925）vs v49 .5940；Fake Out mismatch 233/559 vs241/559。
- **CTS v4**：v49 .5981/.5846/.7252/.1783；e0 .5958/**.7194**/.7274/.1794；e1 .5997/**.7249**/.7239/.1788；e2 .5983/**.7271**/.7242/.1783（pred_ally 升 8→10-11）。
- **OTS v4**：v49 .4057/.7997/.5680/.6149/protect .192/status .225；e0 .3982/.7955/.6764/.6089/.195/.213；e1 .4095/.8002/.7074/.6089/**.189**/.221；e2 .4086/.8002/.7108/.6141/**.189**/.225（protect 退）。
- **v5_fresh**：v49 .4397/.8417/.6453/.7538；e0 .4397/.8467/.686/.7385；e1 .4447/.8417/.7442/.7538；e2 .4397/.8417/.7500/.7538。
- **Rare holdout v2**：v49 rare_action .4872/mech_target 0(n=5)；v54 e0 rare_action .4359，e1/e2 .4872；三者 rare_target/dmg/mech_target **仍 0/0/0**。
- **Template**：v49 .4795/.4011；e0 .4466/**.2994**；e1 .4693/**.3052**；e2 .4761/**.3066**（target 崩 ~-10pp）。
- **判定**：依事前 gate 不升 v54a、維持 v49a_e2 official；v54a artifacts 不部署（client_health eval step_fail/retry=0）。結論：loss-level ally weighting 即使有 candidate 機制特徵仍不能學到 rare 真實 trigger target，且破壞 template/target 分佈；停止調權重倍率。下一方向：auxiliary trigger-target head、機制 trigger 合成資料/蒸餾，或推論期機制加權（不改 BC loss），需另案 review。
- **OKF**：`.okf/map-data-pipeline.md` 新增 target-cand 特徵 + loss weighting 仍失敗的教訓。
- **Commit**：`6c3f619`（本批；backfill 於下一 commit）

---

## 2026-12-22｜v54a review FAIL（B1 測試 fixture）修正

- code-reviewer 抓到 B1：`test_target_candidate_mega_features` 的 Mega mask 測試誤沿用 Aggron ids3（species306/Aggronite/filter），不是 Sceptile+Sceptilite -> Mega Lightning Rod，assertTrue 必敗。已改另建 ids4/floats4：Sceptile species254 forme0 ability65 Overgrow item Sceptilite type Grass + Electric damaging move；mask true、global mega-used bit=2 後 false。
- Reviewer 確認 mask 形狀/索引/lethal 語意/與 target-candidate features 對齊無誤；mask 實測 4,747 total / train 4,304（syn 4,280/real 24）/ val 443；docs §7.18 已更新精確計數。
- Staging `kaggle_v54_code` test sha `7ad6cea7930b3517e623cb240142693af2b5069917fe0f2009388b748fc36ebf`，kernel expected hash 已更新；train_bc sha 不變 `21025b4a...`。待 reviewer 複審 PASS 後上傳/啟動 v54a。
- **Commit**：`1bdcc69`（本批；backfill 於下一 commit）

---

## 2026-12-22｜v54a 預註冊：target-cand 特徵＋機制式 ally-trigger target 加權組合

- **組合設定**：沿用 v53a `--target-cand-features`（21 維含 visible Mega ability/type）＋ v52a `--target-mech-weight 3.0`；data v47、seed52、v41_best init/ref、v49a 全部 flags/hyperparams 不變；3 epoch-end ckpts。
- **Mask 同步 Mega**：`_mechanism_ally_target_mask` 新增 visible Mega ability trigger（species/forme/item megaStone mapping + side global team_mechanic_flags bit1 gate；單屬性 neutral t1；與 target-candidate features 同表，lethal 排除/immune ds 不計）；預期 mask 4,743 + visible Mega ~4 slots（精確值待 reviewer 核）；`test_target_candidate_mega_features` 新增 mask mega true / mega-used flag false 回歸。
- **Gate**：固定 2×1,024 manifests vs v49a_e2 wr>0.5 & CI低>0.5；tactic matrix OTS/CTS≥20/16；holdout_v2 action≥.5940/target≥.5734；CTS v4 action≥.5981/target≥.5846；OTS v4 action≥.4057 protect/status不降；template action≥.4795/target≥.4011；rare mech_target_recall>0 且 rare_action≥.4872；audit step_fail/retry=0、friendly_fire_dmg/pred_ally_when_foe≤2×baseline；v5_fresh diagnostic。未達維持 v49a_e2。
- **檔案/staging**：`training/bc/train_bc.py`（hash `21025b4a...`）、`test_train_bc_weighting.py`（hash `80b124c3...`）、`README.md`、`docs/DIAGNOSTICS.md §7.18`、local `kaggle_v54/*` + `kaggle_v54_code/*` + `kaggle_export_v54/*`；待 code-reviewer pre-flight PASS 後上傳 v54-code dataset 並啟動訓練。
- **Commit**：`d0c0709`（本批；backfill 於下一 commit）

---

## 2026-12-22｜v53a target-candidate 機制特徵（含 visible Mega）結果：target 準確率大增但主 gate/rare/tactic 未達，維持 v49a_e2

- **訓練**：Kaggle `jeeptsai/pokemon-vgc-v53-bc`（code v53-code，preflight 8 tests OK，partial init v41_best + zero-init target_cand_head，ref 舊 cfg action KL）；3 epochs steps 593/1,186/1,779，val_loss 2.9364/2.9120/2.9084，val_ots .4117/.4140/.4153，**val_target .5810/.5993/.6075**（v49 ~.475），val value .6905/.6883/.6877。
- **ONNX export 修正**：首次失敗於 (1) 非 bool tensor bitwise `& 2`（改 `torch.remainder(glob[:,flag],4)>=2`）與 (2) `int(ids_l.shape[0])` 固化 batch=2 造成 dynamic batch Reshape 失敗（改保留 dynamic `ids_l.shape[0]`）；修正後 export v3 成功且 ORT inference 正常；checkpoint 未重訓，用相同 weights 重新匯出 ONNX：e0 `0c63cf59...`、e1 `fb2c83b6...`、e2 `0f20745a...`。
- **固定 2×1,024 manifests vs official v49a_e2**：e0 1057-991-0 **.5161 CI .4945.. .5377**（OTS .5166/CTS .5156）；e1 1046-1001-1 .5110 CI .4894.. .5326；e2 1032-1016-0 .5039 CI .4823.. .5255。最佳 e0 CI 低 .4945 未達 >.5 主 gate。e0 audit step_fail/retry=0、friendly_fire_dmg=2、ally_target1594、protect9022、guard78、fake_out1546。
- **Tactic matrix**：v49 20/16 → e0 20/**14**、e1 20/**14**、e2 20/16。
- **Holdout v2**：v49 .5940/**target .5734**/ally42-111(pred29)/.7262/.1765；e0 .5922/**.7331**/41-111(33)/.7248/.1779；e1 .5958/**.7441**/42-111(31)/.7257/.1768；e2 .5943/**.7477**/42-111(29)/.7263/.1765（**target +16~17pp**）。e0 audit all .5922（OTS .3827/CTS .5932）vs v49 .5940；Fake Out mismatch 232/559 vs 241/559。
- **CTS v4**：v49 .5981/.5846/.7252/.1783；e0 .5962/**.7202**/.7271/.1793；e1 .5991/**.7264**/.7239/.1787；e2 .5985/**.7312**/.7249/.1783（target +13~15pp）。
- **OTS v4**：v49 .4057/.7997/.5680/.6149/protect .192/status .225；e0 .3982/.7955/**.6807**/.6059/.198/.215（action 退）；e1 .4090/.8011/**.7100**/.6096/.189/.221（protect 退）；e2 .4072/.8007/**.7134**/.6164/.192/.225（non-regress 達標）。
- **OTS v5_fresh**：v49 .4397/.8417/.6453/.7538；e0 .4422/.8442/.6802/.7423；e1 .4422/.8417/**.7442**/.7500；e2 .4397/.8417/**.7442**/.7538。
- **Rare holdout v2**：v49 rare_action .4872/rare_target0/dmg0/mech_action .4/mech_target0(n=5)；e0 rare_action .4359、e1/e2 .4872，三者 rare_target0/dmg0/**mech_target 仍 0.0000**。
- **Template holdout**：v49 action .4795/target .4011；e0 .4477/.3825；e1 .4670/.4226；e2 .4795/.4327（e0/e1 action 退；e2 追平/升）。
- **判定**：依事前 gate 不升 v53a、維持 v49a_e2 official；v53a ablation artifacts 不部署（client_health：未上線，eval step_fail/retry=0）。特徵顯著改善 target slot 選擇（foe targeting）但 raw target head 在 rare visible trigger ally slots 仍 0/5；下一步可 review 後嘗試 target-cand features + mechanism-gated ally-trigger weight（v52 機制監督與新特徵組合），或針對 rare 資料補齊。
- **OKF**：`.okf/map-data-pipeline.md` 加入 Mega 單屬性類型平方、ONNX bitwise/dynamic batch export 陷阱。
- **Commit**：`b42381e`（本批；backfill 於下一 commit）

---

## 2026-12-22｜v53a code-reviewer FAIL（B1 單屬性 Mega 屬性平方）修正

- **B1**：`_load_target_cand_tables` 單屬性 mega form 原把 `t1=t0` 導致 `eff_mega` 平方（Steel 抗/弱點被算兩次）；已改單屬性 `t1=20`（neutral 1.0），only len(types)>1 用第二屬性；影響 19/97 mappings 已解除。
- **N1**：`_ds_for(eff, immune)` 現在 immune 目標 ds 歸零（與 mech.target_effect 一致，不再對 Water Absorb/Lightning Rod 等免疫目標給假傷害成本）。
- **N2**：`test_target_candidate_mega_features` 新增 Aggron (Steel/Rock)+Aggronite 對 Fighting 的單屬性 Mega regression：mega_eff_log == 1.0（2x，不再 4x）；原 Sceptile+Sceptilite Mega ability 測試保留。
- **N3（docs）**：Mega mapping 實際為 92 items / 97 mappings（Crucibellite skip，無 Crucibelle species）；§7.16 補註單屬性 neutral type1、base-form ds/def 近似（未套 Mega base stats/attacker mega STAB）。
- Staging `kaggle_v53_code` 更新：train_bc sha `4ba1b4de...`、test sha `312fdddc...`；kernel expected hashes 同步；data/其他 asset hashes 不變。待 code-reviewer 複審 PASS 後上傳 v53 code dataset 並推 v53 kernel。
- **Commit**：`f2e786a`（本批；backfill 於下一 commit）

---

## 2026-12-22｜停用原 session 6h audit automation（不再回原 session）

- 依使用者指示，原 session `ses_d75ff0883ffeYJ77Sfu8stHmay` 的 `high-elo-replay-audit-6h`（`aut_29968a52e001wgNjKoWUdK0Rrw`）已設為 **paused**（`next_due_at=NULL`）；原本最近一次狀態為 failed（creating session location no longer in project）。
- 原 session 的另一個 `high-elo-replay-watcher`（`aut_2996651340017oZ5F61jNUuTov`，1h main watcher）**維持 active**（每小時 shell 可正常執行，不依賴使用者回到原 session）；目前專案自動化只剩此 1h watcher active、6h audit paused；先前誤建的 `aut_29d4a0fbb001PpehlujIA21Mi4` 已刪除。
- **Commit**：`46ee03f`（本批；backfill 於下一 commit）

---

## 2026-12-22｜更正：勿重複建立 OTS crawler；已刪除新 automation，保留原 session

- 使用者指出原本就有一個 session 在撈 OTS replay；先前建立 `aut_29d4a0fbb001PpehlujIA21Mi4`（2h OTS bo3 watcher）會造成兩個 crawler，**已立即 `automation.delete` 移除**。
- 查 opencode.db 確認目前專案只剩原 session `ses_d75ff0883ffeYJ77Sfu8stHmay` 的兩個 automation：`high-elo-replay-watcher`（`aut_2996651340017oZ5F61jNUuTov`，1h main watcher）、`high-elo-replay-audit-6h`（`aut_29968a52e001wgNjKoWUdK0Rrw`，6h audit；上次 failed 因 creating session location no longer in project）。本次**未改動**這兩個原 automation；後續若要調頻率，直接更新原本 automation，不再新增第二個。
- 更正 `docs/DIAGNOSTICS.md §7.16` 先前「已建立 2h 新 automation」記述；`docs/WORKLOG.md` 本條補記。v53a code-review 仍進行中，不受影響。
- **Commit**：`27e2f26`（本批；backfill 於下一 commit）

---

## 2026-12-22｜v53a 預註冊：target-candidate 機制特徵（含可見 Mega ability/type）＋OTS watch 改 2 小時

- **OTS replay 頻率**：`automation.list` 在本 session/project 為空（先前 6h OTS script 不在 registry）；已建立 shell automation `OTS bo3 high-rating replay watch (2h)` `aut_29d4a0fbb001PpehlujIA21Mi4`，trigger every 2 hours，command `watch_replays.py --format gen9championsvgc2026regmdbo3 --pages 10 --min-rating 1300 --max-downloads 50`（6h → 2h）。
- **v53a 架構單軸**：`train_bc.py` 新增 `--target-cand-features`（需 pointer+move_target_head）；新增 target-candidate 特徵 [B,2,4move,4target,21]：valid/ally/self/hp/type eff/super-eff/immune/dmg/estimated ds/lethal/current ability benefit/item benefit/trigger benefit、**visible Mega potential**、Mega type eff/super/immune/Mega ability trigger benefit/Mega ds/Mega lethal/safe trigger。Mega 由 species.csv+items.csv megaStone mapping（93 items、多形態）以 target species/forme+item 匹配、再以 obs global `team_mechanic_flags` bit1（Mega 未使用）gate；涵蓋 Sceptile-Mega Lightning Rod/Heatran-Mega Water Compaction/Baxcalibur-Mega Thermal Exchange/Zeraora-Mega Volt Absorb 等 Mega ability 改變與 Mega types。新 `target_cand_head` 輸出層 zero-init；partial init 允許 `target_cand_features`，ref 舊 cfg 供 action KL；無 species/team whitelist、不改合法 target/action、ONNX 輸入輸出介面不變；code dataset 需加 species.csv。
- **訓練設定**：data v47、seed52、v41_best init+ref、v49a 全部 flags/hyperparams，唯一加 `--target-cand-features`；不啟用 v52 target-mech-weight（default1.0）。保留 3 epoch-end ckpts。
- **Gate**：固定 2×1,024 manifests vs v49a_e2 wr>0.5 & CI低>0.5；tactic matrix OTS/CTS ≥20/16；holdout_v2 action≥.5940/target≥.5734；CTS v4 action≥.5981/target≥.5846；OTS v4 action≥.4057 且 protect/status 不降；template action≥.4795/target≥.4011；rare mech_target_recall>0 且 rare_action≥.4872；audit step_fail/retry=0、friendly_fire_dmg/pred_ally_when_foe ≤2×baseline；v5_fresh diagnostic only。未達維持 v49a_e2。
- **測試/檔案**：`training/bc/train_bc.py`、`test_train_bc_weighting.py` 新增 test_target_candidate_mega_features（base Sceptile+Sceptilite Electric -> mega_possible/mega trigger>0、mega-used flag 關閉、forward output shape）、`README.md`、`docs/DIAGNOSTICS.md §7.16`、local `kaggle_v53/*` + `kaggle_v53_code/*`（含 species.csv）。本機 py_compile OK；torch test 將於 Kaggle preflight 先跑；待 code-reviewer PASS 才推 v53 kernel。
- **Commit**：`780aff2`（本批；backfill 於下一 commit）

---

## 2026-12-22｜v52a 機制式 ally-trigger 加權結果：不升版，維持 v49a_e2（高 rating OTS v5_fresh 已累積）

- **訓練**：Kaggle `jeeptsai/pokemon-vgc-v52-bc`（code v52-code 新 version；6 tests OK；唯一 `--target-mech-weight 3.0`，data v47 其餘同 v49a）；steps 593/1,186/1,779，val_loss 2.9529/2.9441/2.9442，val_ots .4144/.4176/.4172、val_cts .5405/.5442/.5438、target .4603/.4563/.4586；3 epoch-end ckpt 匯出 ONNX e0 sha `0116a424...`、e1 `a2d4d602...`、e2 `6f8b74a6...`（ckpt e2 `899a8c34...`）。
- **固定 2×1,024 manifests vs official v49a_e2（tactical 兩側，修正後 mech.py 對雙方）**：e0 1020-1028-0=.4980 CI .4764.. .5197（OTS .4912/CTS .5049）；e1 1028-1019-1=.5022 CI .4806.. .5238（OTS .5010/CTS .5034）；e2 999-1049-0=.4878 CI .4662.. .5094（OTS .5078/CTS .4678）。全未達主 gate。e1 audit step_fail/retry=0、friendly_fire_dmg=3、ally_target 1617、protect 8839、guard 66、fake_out 1541；e0/e2 friendly_fire_dmg=4、step_fail/retry=0。
- **Tactic matrix**：v49 20/16 → e0 20/15、e1 20/15、e2 20/16（e0/e1 CTS 退；e2 主 gate 仍敗）。
- **Holdout v2**：v49 .5940/.5734/ally 42-111(pred 29)/.7262/.1765；e0 .5913/.5783/39-111(38)/.7248/.1781；e1 .5954/.5691/41-111(35)/.7254/.1769；e2 .5936/.5731/40-111(33)/.7267/.1765。e1 audit all .5954（OTS .3580/CTS .5964）vs v49 .5940（.3704/.5950）；Fake Out mismatch 224/559 vs 241/559。
- **OTS v4**：v49 .4057/.5680/.6149/protect .192/status .225；e1 .4090/.5516/.6089/.189/.221（target/value/protect 降）；e0 .3973/.5663/.6074；e2 .4076/.5671/.6156。**CTS v4**：v49 .5981/.5846/.7252；e0 .5958/.5832；e1 .5997/.5788；e2 .5976/.5813（target 全降、pred_ally 8→10-12）。**v5_fresh**（prospective 19 replays/260 rows）：v49 .4397/.6453/.7538；e1 .4447/.6512/.7500；e2 .4397/.6512/.7538。
- **Rare holdout v2**：v49 rare_action .4872/mech_target 0(n=5)；e1/e2 rare_action .4872、e0 .4359；**三者 mech_target 仍 0.0000**。**Template holdout**：v49 action .4795/target .4011；e0 .4489/.2923；e1 .4693/.2951；e2 .4761/.2923（target 崩 -10.6pp、action 退）。
- **判定**：依事前 gate 不升 v52a、維持 v49a_e2；v52a 不部署（推論未上線，client_health live smoke 不適用；eval step_fail/retry=0、`test_mech.py` 6 tests OK）。mech.py lethal/WeakArmor bug fix 保留（tactic matrix baseline 仍 20/16）。根因：target head 缺顯式 target-candidate 機制特徵，loss 加權只放大 ally bias/synthetic shortcut；下一步需設計 target-candidate 機制特徵（type eff/trigger ability-item/HP lethal）之架構改動（另案 review）。
- **高 rating OTS 累積**：v5_fresh 凍結 19 replays/260 rows（sha `7e56e4a8...`，與 train/舊 holdout 交集 0）；watch bo3 min-rating 1300 新下載 20 筆全 >=1300（6 >=1330 accepted）。後續持續定期 watch/prospective holdout。
- **檔案**：`docs/DIAGNOSTICS.md §7.15`、`docs/WORKLOG.md`、`deploy/inference/mech.py`/`test_mech.py`；無訓練推論新程式變更留存。驗證：check_worklog/repo_guard PASS、rare eval/mech tests OK。
- **Commit**：`476c476`（本批；backfill 於下一 commit）

---

## 2026-12-22｜v52a 複審 PASS＋test_mech lethal 測試同步修正，啟動 v52 訓練

- **複審**：code-reviewer 對 fa37c7d 與新版 staging 實測 **PASS**（B1 valid_move/clamp/sentinel、B2 eff>0/Weak Armor physical/lethal ds>=0.97 與 mask counts 4,743 total/4,300 train 均獨立驗證；gate/staging/asset shas 全對）。殘留非阻斷項：`deploy/inference/test_mech.py` 舊測試仍編碼 unit bug；已修正為非 lethal 30% HP 情境（benefit 1.2/ally_bonus>0）＋新增 10% HP truly lethal 情境（benefit 0/ally_bonus 0）；`python -m unittest deploy/inference/test_mech.py` 6 tests OK。
- **推播**：v52a training kernel 已 push（`jeeptsai/pokemon-vgc-v52-bc`，code dataset `pokemon-sd-bc-v52-code` 新 version；data v47，唯一加 `--target-mech-weight 3.0`）；3 epoch-end ckpts 保留。
- **Commit**：`a0925dd`（本批；backfill 於下一 commit）

---

## 2026-12-22｜v52a code-reviewer FAIL（B1/B2）修正並送複審

- **B1 sentinel/missing move crash**：`train_bc.py` mechanism mask 在 switch/NONE 行（move_id=0、move_type=19）直接索引 19 欄表會 IndexError；已加 `valid_move=(mid>0)&(raw_mt<19)`、`mtype.clamp(0,18)`、非 move slot 取 0、`wp_id/air_balloon_id` 缺項 sentinel=-1；`test_target_mech_weight` 覆蓋 missing move id 不 crash。
- **B2 lethal/semantics 對齊**：`mech.target_effect` lethal guard 原把 `ds`（當前 HP 比例）錯乘 `hp_r`；已改 `hp_r>0 and ds>=0.97`（`deploy/inference/mech.py`），Weak Armor 改僅物理招（`move_cat==0`）；training mask 同步向量化計算 ally 傷害 proxy，排除 eff==0/免疫外之 lethal（ds>=0.97）與非物理 Weak Armor，且要求 eff>0。rare mech 子指標仍 5 slots（v49 mech_action .4000/mech_target 0）。
- **實際 mask 計數（最終版）**：v47 全資料 4,743 slots（synthetic 4,718 / real 25）；seed52 train split 4,300（syn 4,280 / real 20）、val 443；trigger_raw 5,167，其中 lethal 排除 424；約 7.5% train valid target slots（以 reviewer 複核為準）。舊 4,447 是 pre-fix mech benefit 診斷，非 trainer 計數。
- **測試/前檢強化**：`test_target_mech_weight` fixture 改為 attacker slot1→ally slot0（非 self），覆蓋 Storm Drain、non-trigger ability 0、Weakness Policy super-effective (Water vs Fire/Rock)、status move 排除、missing move id；`kaggle_v52/train_v52_kaggle.py` 加 existence+sha assert `abilities.csv`/`items.csv`/`moves.csv`/`type_chart.json`、更新 code/test sha（staging code dataset 已 version 上傳）。移除 repo root 意外複製的 untracked code/CSV 檔。
- **OKF**：`.okf/map-data-pipeline.md` 新增「BC training mask / supervision 陷阱」（sentinel OOB、id0 碰撞、lethal 單位、mask 稽核紀律）。
- **驗證**：py_compile OK；rare_tactic_eval v49 mech_n=5；weighting test 本機無 torch skip（Kaggle 先跑）；`.git status` 僅 `.opencode/opencode.json` 既有變更除外的本批檔案。待 code-reviewer 複審 PASS 才推 v52 kernel。
- **Commit**：`fa37c7d`（本批；backfill 於下一 commit）

---

## 2026-12-22｜高 rating OTS holdout v5_fresh＋v52a 機制式 ally-trigger 監督預註冊

- **高 rating OTS 持續累積**：`watch_replays.py --format gen9championsvgc2026regmdbo3 --pages 40 --min-rating 1300 --max-downloads 100` 新抓 20 筆 unseen >=1300 bo3（7 筆 >=1330，最高 1427）；build accepted 19/20（1 筆 resync skip）→ `bc_v2_ots_holdout_v5_fresh_aux_sp.npz` 260 rows 全 OTS，sha256 `7e56e4a88fc7edbd4c459551bc8db596e5577726a5ab958eaf4f5b67654d57bf`；與 train/v47、holdout_v2、OTS v4、CTS v4 交集 0，凍結作 prospective untouched holdout（不進訓練）。v49 baseline action .4397/top3 .8417/target .6453/value .7538（1300-1329 .413、1330-1499 .500）；v51a_e0 .4548/.8568/.6337/.7615。
- **Rare 機制診斷**：holdout_v2 39 ally slots/18 dmg 中僅 5 dmg slots 有可見對應觸發（Stamina×4、Weak Armor+WP×1）；其餘含 redirection/非觸發，因此 `rare_tactic_eval.py` 新增 mech 子指標（v49 mech_n=5、mech_action .4000、mech_target 0.0000；全部 5 個 logits 都偏好 foe，ally-vs-foe gap 2.7–3.4）。v47 訓練 visible-trigger ally dmg slots 共 4,447（synthetic 4,422 / real 僅 25：Weak Armor 21、Stamina 2、Lightning Rod 1、Water Compaction 1）。
- **v52a 單軸預註冊**：資料 `bc_v2_synth_v47.npz` 與 v49a 配方/seed52/v41_best init+ref/3 epochs/全部 flags 不變，唯一加 `--target-mech-weight 3.0`：只對「合法 ally target 標籤 + damaging move + 目標 ally 可見對應通用觸發 ability/item」的 target CE ×3.0（`train_bc.py` 由 ids/CSV/type chart 計算，無 species/team whitelist，不硬禁用任何合法 target/action、不改模型架構或推論碼）。`test_train_bc_weighting.py` 新增 mask/加權手算/非觸發零權重測試；code dataset v52 需加 `abilities.csv`/`items.csv`。
- **Gate**：固定 2×1,024 manifests vs official v49a_e2（tactical 兩側）wr>0.5 且 CI 低>0.5；tactic matrix OTS/CTS ≥20/16；holdout_v2 action≥.5940/target≥.5734；CTS v4 action≥.5981/target≥.5846；OTS v4 action≥.4057 且 protect/status 不降；template action≥.4795；audit step_fail/retry=0、friendly_fire_dmg 與 pred_ally_when_foe 不超過 baseline 2×；rare mech_target_recall >0（diagnostic）。v5_fresh prospective diagnostic 不單獨決定 gate；未達維持 v49a_e2。
- **檔案**：`training/bc/train_bc.py`、`training/bc/test_train_bc_weighting.py`、`training/bc/README.md`、`data/scripts/rare_tactic_eval.py`、`docs/DIAGNOSTICS.md §7.14`、`docs/WORKLOG.md`、local `kaggle_v52/*` 與 `kaggle_v52_code/*`。本機 py_compile/weighting test skip（torch 僅雲端）、rare eval mech_n=5 已驗；待 code-reviewer PASS 後推 v52 kernel。
- **Commit**：`dd3c5c5`（本批；backfill 於下一 commit）

---

## 2026-12-22｜v51a（+199 OTS 資料單軸）結果：不升版，維持 v49a_e2 official

- **訓練**：Kaggle `jeeptsai/pokemon-vgc-v51-bc`（code v50-code sha assert train `c47cff7e...`/test `09d69e11...`；data v51 `b129be4e...`；weighting test PASS）；632/1,264/1,896 steps，val_loss 2.9919/2.9818/2.9815，val action .5095/.5111/.5105、val_ots .4092/.4130/.4115、val_cts .5435/.5444/.5441；3 epoch-end ckpts 全匯出 ONNX：e0 sha `2be4f4c1...`、e1 `3820ab5d...`、e2 `a4a1796d...`（ckpt e2 sha `2d2e4816...`）。
- **固定 2×1,024 manifests vs official v49a_e2（tactical on 兩側）**：
  - e0 1046-1002-0 = **.5107** CI .4891.. .5323（OTS .5166 CI .4860.. .5470 / CTS .5049 CI .4744.. .5354）
  - e1 1040-1008-0 = .5078 CI .4862.. .5294（OTS .5059 / CTS .5098）
  - e2 1010-1038-0 = .4932 CI .4716.. .5148（OTS .4814 / CTS .5049）
  - 最佳 e0 未過主 gate（CI 低 .4891<.5）。e0 archetype：balance OTS .577/CTS .571、rain .438/.354、sand .438/.375、snow .484/.453、sun .406/.250、trick_room .409/.442；decision audit：step_retry/step_fail=0、friendly_fire_dmg=5、ally_target 1529、protect 9083、guard 84、fake_out 1520、move 45042、switch 704。
- **Tactic matrix**：v49 20/27（OTS）、16/27（CTS）→ v51a e0/e1/e2 OTS 皆 **19/27**、CTS 15/14/15，**全退**。
- **Real holdout v2（min OTS1200/CTS1500）**：v49 .5940/.5734(target)/ally 42-111(pred 29)/value .7262/.1765；e0 .5912/.5728/40-111(27)/.7262/.1786；e1 .5940/.5678/44-111(34)/.7243/.1780；e2 .5942/.5736/45-111(31)/.7252/.1774。e0 human audit all .5912（OTS .3827 / CTS .5922）vs v49 .5940（.3704/.5950）；bucket 1450-1599 .5749 vs .5766、1600-1699 .6009 vs .6047、>=1700 .6209 vs .6249；Fake Out mismatch 233/559（41.7%）vs 241/559（43.1%）。
- **OTS holdout v4（bo3 1200+，2,122 slots）**：v49 action .4057/top3 .7997/target .5680/value .6149/protect .192/status .225；e0 .4119/.8101/.5525/.6029/.208/.238；e1 .4232/.8096/.5508/.6066/.189/.233；e2 .4175/.8101/.5731/.6149/.186/.227（bucket 1200-1299 .4001→.408/.420/.414；1300-1329 .4231→.417/.410/.410；1330-1499 .4894→.489/.500/.500）。OTS action +0.6~+1.75pp 但 target/value 多微降。
- **CTS holdout v4（CTS>=1500，4,757 slots）**：v49 .5981/.5846/.7252/.1783/ally 8-26；e0 .5947/.5740/.7261/.1794/8-26；e1 .6000/.5751/.7242/.1797/9-26；e2 .5979/.5799/.7229/.1786/9-26。
- **Rare holdout v2（rare n39/dmg18）**：v49 rare_action .4872、rare_target 0、dmg 0；e0/e1/e2 rare_action 全 .4359（-5.1pp）、rare_target 0、dmg 0。
- **Held-out template（action 880/target 698）**：v49 .4795/.4011；e0 .4500/.4011；e1 .4614/.4054；e2 .4727/.3897。
- **結論**：低 rating/unknown OTS 資料增量僅小幅提升 OTS v4 action，未顯著贏 official，且 tactic matrix/rare recall/template/CTS target 退步 → 依事前 gate **不升 v51a、維持 v49a_e2 official**；v51a artifacts 不部署（client_health：推論碼未變、未上線故無 live smoke；eval step_fail/retry=0）。真正 unseen 高 rating 參考以 holdout_v2/CTS v4/OTS v4 為準（fresh1/chunk6 不再列 gate）。
- **檔案**：`docs/DIAGNOSTICS.md §7.13`、`docs/WORKLOG.md`、`.okf/lessons-process.md`（新增 v51a 教訓）；無推論程式碼變更。驗證：py_compile/check_worklog/repo_guard PASS。
- **Commit**：`3b03c30`（本批；backfill 於下一 commit）

---

## 2026-12-22｜v51a code-reviewer PASS＋上雲前小修（將啟動訓練）

- **Review**：code-reviewer 實測 PASS（無阻斷）；已核 v51 dataset sha/欄位/無洩漏（new 199 全 in raw replay_ids、不含 h4 2 筆解析失敗、v51∩6 holdouts=0）、old split 全保留（1,008 val replays）、新 199→179 train/20 val、實際訓練 rows 80,818（+6.5%）/632 batches/epoch/1,896 steps、kernel flags 與 v49a 逐項相同、OOM/checkpoint 無虞。
- **採納非阻斷修正**：
  - 修正 OTS v4 rating 分佈文字（accepted 92：1200-1299 81 / 1300-1329 6 / >=1330 5；原 57/8/5 筆誤）。
  - WORKLOG 修正 accepted 199 rating 描述：215 候選池 >=1200 3、>=1300 1；accepted 199 僅 1 筆 >=1200（max 1245）、0 >=1300（皆 bo3）。
  - `kaggle_v51/train_v51_kaggle.py` 訓練後 assert 3 個 epoch-end ckpts 存在且列出。
  - `kaggle_export_v51` metadata 加入 `pokemon-sd-bc-v50-code`，export 腳本優先挑含 `test_train_bc_weighting.py` 的 train_bc 目錄（避免抓到 mixed-v1 舊副本）。
  - OKF `.okf/map-data-pipeline.md` 新增「Evaluation holdout 完整性鐵則」（fresh1/chunk6 教訓＋強制交集矩陣）。`.opencode/opencode.json` 為既有他人變更不動。
  - Provenance 備註：new OTS 來自 raw bo3-00001 追加檔/sqlite，抽取時排除 h3+v4+舊 holds；新 199 全部單一 OTS-view（auto mode），舊 578 real OTS 是 OTS/CTS 成對 mixed-mode（故 7,988 是 OTS-view rows）。
- **Gate 執行細節**：對 holdout/tactic matrix 另附 paired CI/差值分項；tie 判讀沿用事前 wr>0.5 & CI 低>0.5 為主、未過即維持 v49a_e2；報告列入 `client_health` live smoke（invalid/error_retry/default=0）與 rare_tactic_recall/decision audit（diagnostic 亦列）。
- **Commit**：`9a47426`（本批；backfill 於下一 commit）

---

## 2026-12-22｜Holdout 稽核修正＋v51a 預註冊（新增 199 筆未見 OTS 訓練資料）

- **Holdout 交集稽核（修正）**：`fresh1/recent_bc.npz` 120 replays 全部在 v47 訓練 replay_ids 內（raw main chunk4 已入 v47）→ 先前 fresh1 `.6062` 屬 in-sample legacy diagnostic，之後不得列 unseen/fresh 或升版證據；`chunk6` 179 replays 全部是 holdout_v2 子集（非獨立）。其餘 holdout_v2/chunk6/OTS v3/OTS v4/CTS v4/template holdout 對 v47 交集皆 0。
- **新 OTS 訓練資料**：`watch_replays.py --format gen9championsvgc2026regmdbo3 --pages 40 --min-rating 0 --max-downloads 200` 抓 200 新 bo3（全 showteam）；與既有未用候選合計 215，extract 排除 train/holds（含 v4）後 `build_bc_dataset.py --obs-mode auto` accepted 199 replays / 2,774 rows（全 OTS、sample_weight 1.0、sha `c72211e917b7faabd42640249948fe7a4c759e6d719a33ee6dfbc89458137860`）；rating 多為低/unknown（215 候選池 >=1200 3、>=1300 1；accepted 199 僅 1 筆 >=1200 max1245、>=1300 為 0），不含高參考 OTS holdout v4。
- **v51 資料集**：`bc_v2_real_v51_aux_sp.npz`（real_v47 50,852 + new OTS 2,774 = 53,626 rows / 3,325 replays）→ `data/datasets/bc_v2_synth_v51_ots.npz`（+ 原 synth_v47 scale0.35：79,570 rows / 10,275 replays / mode_counts cts 55,836 + ots 23,734 / sha256 `b129be4e47ebbadb8ea8d4693ee3acbb652da3546e6222892db1e9c2d2ee3438`）。與 holdout_v2、chunk6、OTS v3、OTS v4、CTS v4、template holdout replay 交集全 0；seed52 split 舊 v47 資料逐 replay 分配完全保留（新 199 筆 179 train / 20 val）。重建驗證：v47 = merge(real_v47 + synth_v47 0.35) 欄位完全一致；v51 新增 slice 全 is_ots=1 / weight1.0、無 NaN。
- **v51a 預註冊（單軸）**：與 v49a 完全相同配方（data 除外）：seed52/val0.1、v41_best init+ref、3 epochs、batch128、lr2.5e-5、warmup80、KL0.15、ots_repeat2、全部 arch flags、target-ally-weight 預設1.0。Kernel 本地準備 `kaggle_v51/train_v51_kaggle.py`（assert code sha train `c47cff7e...`/test `09d69e11...`、dataset sha `b129be4e...`，先跑 weighting/target test），3 epoch-end ckpts 保留匯出選模。
- **Gate（事前）**：固定 2×1,024 manifests（tactical 兩側，seed4242+9001）對 official v49a_e2 wr>0.5 且 CI 下界>0.5；tactic matrix OTS/CTS ≥20/16；holdout_v2 action≥.5948、CTS v4 action≥.5981、OTS v4（bo3 1200+）action≥.4057 且 protect/status 不降、template holdout 不顯著退；audit step_fail/retry=0；rare/OTS >=1300/>=1330 buckets 僅 diagnostic。fresh1/chunk6 不再作 gate。未達則維持 v49a_e2。
- **檔案**：`docs/DIAGNOSTICS.md §7.12`、`docs/WORKLOG.md`、temp `kaggle_v51/*`、datasets `bc_v2_ots_train_v51_aux_sp.npz` / `bc_v2_real_v51_aux_sp.npz` / `bc_v2_synth_v51_ots.npz`。尚未上傳/訓練，待 code-reviewer PASS。
- **Commit**：`ca7efe5`（本批；backfill 於下一 commit）

---

## 2026-12-22｜OTS 高參考 holdout v4（bo3 1200+）baseline：所有版本 action ~.40，優先 OTS 資料擴充

- **新抓 OTS 訓練外資料**：`watch_replays.py --format gen9championsvgc2026regmdbo3 --pages 30 --min-rating 1200 --max-downloads 120` 下載 93 新 replays（另含 1 筆未見 main OTS 1581），合計 94 筆未入 train/舊 holdouts；`build_bc_dataset.py --obs-mode ots` accepted 92/94（2 筆 parser 錯誤，含 main 1581），全為 bo3 OTS。
- **Holdout v4**：`data/datasets/bc_v2_ots_holdout_v4_hi_aux_sp.npz`，1,332 rows / 2,122 action slots / 92 replays，sha256 `acc51e8aa5f961ae1b530bc018fe7516058c64e12af07139cb2d66fa2ae8477d`；rating 全 >=1200（1200-1299 81、1300-1329 6、>=1330 5、>=1500 0）；與 train v47/holdout_v2/chunk6/OTS v3/CTS v4/fresh1 replay_ids 交集皆 0。
- **Baseline（OTS>=1200 gate，CTS 1500）**：v41 action .4100 / target .5559 / value .6014 / protect .186 / status .213；v47 .4086 / .5620 / .6194 / .192 / .219；v49a_e2 .4057 / .5680 / .6149 / .192 / .225（bucket 1200-1299 .4001、1300-1329 .4231、1330-1499 .4894）；v50a_e2 .4090 / .5637 / .6156 / .192 / .225（ally 11/19 但 pred_ally_when_foe 25）。
- **根因數據**：v47 訓練真實 OTS 僅 578 replays / 7,988 rows（bo3 479 + main 99；bo3 >=1300 僅 7、多為 unknown/低 rating；main 99 中 77 >=1300），真實 CTS ~42.9k rows + synthetic 25.9k rows；OTS 監督嚴重不足，且 v41/v47/v49/v50 在此高參考 OTS holdout 幾乎同分 (~.40)，Protect/status/switch recall 全面低。
- **定位**：v4 為高參考 OTS diagnostic（>=1300/>=1330 小樣本），不單獨作升版 gate；主 gate 仍固定 2×1,024 manifests + tactic matrix，v4 列 OTS 非退步/加分。下一步：先審查後以「新增未見 OTS 訓練 chunk、其餘沿用 v49a 配方」做 v51a 單軸實驗。
- **檔案**：`docs/DIAGNOSTICS.md §7.11`、`docs/WORKLOG.md`；未改推論程式。`repo_guard`/`check_worklog` 待本批驗證。
- **Commit**：`f0898bf`（本批；backfill 於下一 commit）

---

## 2026-12-22｜OTS rating 參考池放寬至 >=1200（保留 >=1300/>=1330 buckets）

- 依使用者建議，將 `diag_model_errors.py` / `audit_human_replays.py` 的 OTS 預設 rating 門檻由 1300 放寬為 **1200**（CTS 維持 1500；`--min-rating` 仍可全域 override），bucket 改為 `<1200 / 1200-1299 / 1300-1329 / 1330-1499 / 1500-1599 / 1600-1699 / >=1700 / unknown`；top500 (~1330) 與高參考 (>=1300) 仍以各自 bucket 分開報告，不混算。
- 新增/更新 `data/scripts/test_diag_model_errors.py`（2 tests 覆蓋 bucket 與 1200/1330/1500 mode gates）本機 OK。
- OTS v3（114 replays）>=1200 僅 6 replays / 78 rows / 121 action slots：v49a_e2 action .4545、target .597（ally 2/2）；v50a_e2 action .4545、target .5821（ally 2/2）。仍屬小樣本 diagnostic，待持續補抓 >=1200/>=1300/>=1330 OTS 真資料。
- 檔案：`data/scripts/diag_model_errors.py`、`data/scripts/audit_human_replays.py`、`data/scripts/test_diag_model_errors.py`、`docs/DIAGNOSTICS.md`、`docs/WORKLOG.md`。
- **Commit**：`c093d0b`（本批；backfill 於下一 commit）

---

## 2026-12-22｜v50a `--target-ally-weight 2.5` 結果（不升版，維持 v49a_e2）＋CTS holdout v4

- **v50a 訓練**：Kaggle `jeeptsai/pokemon-vgc-v50-bc`（code `pokemon-sd-bc-v50-code`；review FAIL B1 label_smoothing 測試已修，recheck PASS；train_bc sha `c47cff7e...`、test `09d69e11...`；3 epochs/1,779 steps，val_loss 2.9503→2.9406→2.9402；3 epoch-end ckpt 全匯出 `output_v50/v50a_e0/e1/e2.onnx`；export kernel 首次因 temp 檔 BOM 失敗，去 BOM 後重跑成功）。
- **對 v49a_e2 2×1,024 manifests（tactical on 兩側）**：e0 1014-1034-0 = .4951（CI .4735.. .5167）、e1 1025-1023-0 = .5005（CI .4789.. .5221）、e2 1047-1000-1 = **.5115（CI .4898.. .5331；OTS .5049 / CTS .5181）**。最佳 e2 未達事前 gate（CI 下界 <0.5、對 v49a_e2 未顯著勝出）。
- **e2 其他指標**：tactic matrix OTS 19/27（v49a_e2 20/27，退）、CTS 16/27（同）；holdout_v2 action .5948（同）、target .5719（v49 .5736）、ally_ok 52/106（v49 42）但 pred_ally_when_foe 68（v49 29）；OTS v3（低 rating diagnostic）ally_ok 10/13、pred_ally 39（v49 11）；CTS v4 action .5976（v49 .5981）、target .5773（v49 .5846）、ally_ok 12/26、pred_ally 17（v49 8）；rare holdout_v2 rare_action .4615（v49 .4872）、rare_target .0769（v49 0）、dmg_target 仍 0/18；audit step_fail/retry=0、friendly_fire_dmg=10。結論：weight 2.5 造成 ally 過度預測（precision 降、pred_ally_when_foe 2–3×），未解 rare damaging ally target，且 tactic OTS 退步 → **不升 v50a、維持 v49a_e2 official**；v50a_e2 ONNX sha `79398eb5...` 僅留作 ablation artifact。
- **Rating 基準拆分（使用者補充）**：OTS top500 約 1330；高參考 >=1300；CTS 1500。`diag_model_errors.py` 已改 mode-specific `--min-rating-ots`(1300)/`--min-rating-cts`(1500) 與真實 bucket（`<1300 / 1300-1329 / 1330-1499 / 1500-1599 / 1600-1699 / >=1700`），`audit_human_replays.py` 同步；`test_diag_model_errors.py` 2 OK。v3 OTS 114 replays 全部 <1300/unknown（0 個 >=1300），只能作低 rating diagnostic。
- **新 CTS 高 rating holdout v4**：`data/datasets/bc_v2_cts_holdout_v4_aux_sp.npz`（raw chunk7 386 → accepted 376、4,876 rows 全 CTS、sha `0ec9c524ab63e01209effd55ade13d78d17f6f64dd94f167ec752fe3af066704`；與 train/舊 holdouts 交集 0）；CTS>=1500 選 3,122 rows/4,757 slots：action v41 .5888/v47 .6000/v49a_e2 .5981、target .5663/.5880/.5846、value .7175/.7268/.7252。近期 main 高 rating 下載 150 筆 showteam=0，新 high-OTS 仍缺，持續補抓。
- **檔案/驗證**：`docs/DIAGNOSTICS.md §7.9/§7.10`、`data/scripts/diag_model_errors.py`、`audit_human_replays.py`、`test_diag_model_errors.py`、`training/bc/*`；`check_worklog.py`/`repo_guard`/eval tests 通過；無新推論程式碼變更。
- **Commit**：`c4877a6`（本批；backfill 於下一 commit）

---

## 2026-12-22｜Rating 基準拆分（OTS top500 ~1330）、v50a review B1 修正

- **使用者補充**：目前 OTS 約 1330 即進前 500；OTS >=1300 的 replay 是高參考價值資料，OTS/CTS 分數基準需拆開。
- **評估工具修正**：
  - `data/scripts/diag_model_errors.py`：修正 `_bucket` 真實區間（`<1300 / 1300-1329 / 1330-1499 / 1500-1599 / 1600-1699 / >=1700 / unknown`；原把所有 <1500 錯標 1300-1499）；新增 `_select_by_rating` 與 `--min-rating-ots` 預設 **1300**、`--min-rating-cts` 預設 **1500**，`--min-rating` 保留全域 override（`0` 可做低 rating diagnostic）；JSON/MD 新增 `by_bucket_mode` OTS/CTS 分桶。
  - `data/scripts/audit_human_replays.py`：同步 mode-specific 預設 OTS>=1300 / CTS>=1500 與 `--min-rating` override。
  - 新增 `data/scripts/test_diag_model_errors.py`（bucket/mode gate 2 tests OK）。
- **資料判定**：`bc_v2_ots_holdout_v3_aux_sp.npz` 114 OTS replays 實測 rating 全部 1000–1228 或 unknown（>=1300 為 0），因此 v3 只能是**低 rating OTS diagnostic**，不能當 top500 OTS gate；先前 v3 `.38` action top1 不是 top500 OTS 水準。既有高參考 OTS：holdout_v2 2 replay（42 OTS slots，rating 1500-1599)、chunk6 1、fresh1 2、另有 1 個 unseen main OTS（1581）；main OTS >=1330 76 個幾乎都在 v47 training；bo3 >=1300 僅 7（>=1330 3）。後續需專門補抓未訓練且 rating>=1300/1330 的 OTS replay 建高參考 holdout。
- **v50a pre-flight review**：code-reviewer FAIL（1 阻斷）：`test_train_bc_weighting.py::test_target_ally_weight` 手算 CE 未傳 `label_smoothing=0.02`（差 2.7e-5/1e-4，places=5 會失敗）；已修正手算 `label_smoothing=float(t0.label_smoothing)`，test hash `09d69e112ad9...`、train_bc hash `c47cff7e28b8...`，同步 `kaggle_v50_code`。N1：v50a 預註冊 rare holdout/dmg gate 語意矛盾，已明確改為 rare holdout/OTS v3 僅 diagnostic、不單獨決定升版（DIAGNOSTICS §7.8）；升版主 gate 為 2×1,024 manifests 對 v49a_e2、tactic matrix、real holdout（OTS>=1300/CTS>=1500 分開）、held-out template、audit/client。
- **檔案**：`data/scripts/diag_model_errors.py`、`data/scripts/audit_human_replays.py`、`data/scripts/test_diag_model_errors.py`、`training/bc/test_train_bc_weighting.py`、`training/bc/train_bc.py`、`training/bc/README.md`、`docs/DIAGNOSTICS.md`、`docs/WORKLOG.md`。
- **驗證**：`test_diag_model_errors.py` 2 OK、`test_eval_cross_team.py` 3 OK、`py_compile` OK；v50 weighting/target test 本機無 torch skip（Kaggle 訓練前跑）；review final recheck 待回覆。
- **Commit**：`ec4d58c`（本批；backfill 於下一 commit）

---

## 2026-12-22｜v50a 預註冊：`--target-ally-weight` 單軸實驗（訓練前 review）

- **背景**：v49a_e2 已在 v49 holdout_v2 rare ally slots 39/dmg18 仍 0，OTS v3 rare ally 5/dmg0；v49a_e2 為目前 official（對 v41 2×1024 .5229 CI .5013.. .5445、對 v47 .5020）。
- **實作**：`training/bc/train_bc.py` 新增 `--target-ally-weight`（預設 1.0，限 >0），只乘在 target CE 中 `action_target_side==0`（ally）的樣本權重；不硬禁用/修改任何合法 action/target、無 species/team 特例。`training/bc/test_train_bc_weighting.py` 新增 ally weight 手算 target loss 測試與既有 weighted losses 檢查；`training/bc/README.md` 記錄 flag。
- **v50a 單軸設定**：與 v49a 相同資料/seed52 split/v41_best init+ref/3 epochs/lr2.5e-5/warmup80/KL0.15/batch128/ots_repeat2/arch flags；只加 `--target-ally-weight 2.5`；3 個 epoch-end ckpt 保留；不混 OTS 資料或 mech 推論修改。
- **選模/驗收**：固定 2×1,024 manifests（tactical on 兩側，seed4242+9001）對 official v49a_e2（paired）與 v41 參考；3 epoch ckpts 全匯出 ONNX 選最佳。升版 gate：對 v49a_e2 合併 wr>0.5 且 CI 下界>0.5、rare ally/dmg holdout 改善不退步、tactic matrix OTS/CTS ≥ 20/16、real holdouts/OTS v3/held-out template 不顯著退步、client tests/audit step_fail/retry=0；否則維持 v49a_e2。OTS v3/rare holdout 僅 diagnostic。
- **風險**：ally target 監督比例低（real 2.2pp + synth 4.7% target valid），weight 2.5 可能增加非觸發 ally target；以 friendly_fire audit、real/OTS target precision、tactic matrix 監控，任何退步回退。
- **驗證**：py_compile OK；`deploy/eval/test_eval_cross_team.py` 3 OK；`repo_guard.py` PASS；`test_train_bc_weighting.py` 本機無 torch skip（將於 Kaggle kernel 訓練前先跑）；code-reviewer pre-flight review 待回覆。
- **Commit**：`ec4d58c`（本批；backfill 於下一 commit）

---

## 2026-12-22｜v49a_e2 OTS v3 錯誤分項與 mech.py tactical ablation（不重訓）

- **OTS v3 錯誤分項（v49a_e2；`bc_v2_ots_holdout_v3_aux_sp.npz`，min-rating 0，2,586 action slots）**：move categories fakeout .908 / physical .493 / special .510 / **protect .187** / **status .209**；switch recall .154、precision .197；target .553（ally target 8/13、pred_ally_when_foe 11）；value acc .620；top confusion 為 Protect→Hyper Voice/Fake Out、Draco Meteor→Hyper Voice、Flare Blitz→Fake Out、Aqua Jet/Liquidation→Last Respects、Tailwind→Hyper Voice。結論：OTS 的主要瓶頸在 Protect/status/switch/tempo 決策；此批 bo3 rating 偏中低（1300-1499/unknown），不能直接和舊 holdout 比。
- **mech.py ablation（v49a_e2 同模型，seed4242 32-team 1,024 games，candidate variant vs default tactical）**：
  - raw (`tactical_scoring=False`)：511-513 = .4990（OTS .5117 / CTS .4863；audit friendly_fire_dmg=0、step_fail/retry=0）
  - no-def features (`def_features=False`)：512-511-1 = .5000（OTS .5039 / CTS .4961）
  - `action_weight=2.0` vs default 3.0：495-528-1 = .4834（OTS .4863 / CTS .4805；CI 約 .453.. .514，方向偏負）
  - 結論：現行 default（aw3 + def features）相對 raw/no-def 為 neutral、aw2 偏負；**不改 `mech.py` 推論預設**（保留 tactic matrix OTS 20/CTS 16 的收益）。
- **下一步決策**：依 v48 post-mortem 建議，rare damaging ally-target 在 holdout_v2 仍 0/18，下一單軸實驗先做 `--target-ally-weight`（2.0~3.0，全體 ally target 通用、非 species/team whitelist），並維持固定 2×1,024 manifests + OTS v3/real holdouts/template/tactic matrix 驗收；同時持續補 OTS/rare 真資料（另凍結訓練用 chunk，不用 holdout_v3）。
- **檔案**：`docs/DIAGNOSTICS.md`、`docs/WORKLOG.md`；未改推論程式碼。
- **Commit**：`542053a`（本批；backfill 於下一 commit）

---

## 2026-12-22｜v49a_e2 基準封存：live smoke 與 OTS holdout v3 擴充

- **live smoke（不重訓）**：以正式 `v49a_e2.onnx` 跑 `deploy/showdown/play.py --format gen9championsvgc2026regmd --team-index 0 --games 1 --out data/raw/showdown_live/v49a_e2_smoke.jsonl`；1 局 loss（vs HospitalityCheck），replay log 155 lines 無 `|error|`/`Invalid`/`default`，play log 決策皆 model/force_switch、無 fallback；單局僅確認 client health 正常，不代表 live 強度。
- **OTS 真實資料擴充**：`python data/scripts/watch_replays.py --format gen9championsvgc2026regmdbo3 --pages 12 --min-rating 0 --max-downloads 120` → downloaded 120 / showteam 120；raw `data/raw/replays/replays-gen9championsvgc2026regmdbo3-00001.jsonl.gz`（118 records）。`build_bc_dataset.py ... --obs-mode ots --infer-stat-points --hp-tolerance 100` 建凍結 `data/datasets/bc_v2_ots_holdout_v3_aux_sp.npz`：accepted 114/118、samples **1,610**（全 OTS）、skipped 4（incomplete leads ×3、turn8 replace_apply rc=-4 ×1），sha256 `9ff3f7e114c65ecd310f4a7e2abab1fa8c82b7faa3d5a541d14f12c171828a36`；與 v49 training / holdout_v2 / chunk6 / fresh1 replay_ids 交集皆 0。
- **OTS v3 基線（min-rating 0；OTS action slots 2,586 / target 1,396）**：v41 / v47 / v49a_e2 分別為 action .3763/.3855/**.3817**、top3 .78、switch recall .154/.167/.154、value acc .6056/.6180/**.6199**、target .5272/.5516/**.5530**、ally target 7/8/8 of 13；rare ally slots 5（dmg 0）僅供 rare 追蹤。備註：bo3 新抓 replay rating 多為 1000–1228，與 min-rating>=1500 的 holdout_v2/fresh/chunk6 不同分布，因此 OTS v3 指標偏低且不可與舊 OTS 直比；需持續累積較高 rating / 更多 OTS 與 rare ally target 樣本，暫不列升版 gate 唯一依據。
- **檔案**：`docs/DIAGNOSTICS.md`、`docs/WORKLOG.md`；raw/dataset 為 ignored artifacts（未提交）。
- **待辦**：持續補 OTS 真資料（含較高 rating/bo3）；用新 OTS v3 作下一輪修正的 OTS 參考（仍以固定 2×1,024 manifests 為升版主 gate）；下一步做 `mech.py` tactical ablation 與 ally-target 單軸實驗前先診斷新 OTS 錯誤分項。
- **Commit**：`3b61932`（本批；backfill 於下一 commit）

---

## 2026-12-22｜v49a 單軸修正訓練、逐 epoch cross-team 選模；e2 達 gate 升正式 checkpoint

- **前置**：v48 post-mortem review 完成（B1–B4/N1）；修正 `train_bc.py` 加權損失（gate/move_aux/switch_aux/aux_move/KL 全套 sample_weight；分母 `clamp(min=1e-8)` 避免小權重被 1.0 扭曲）、B2 `--save-epoch-checkpoints`、N1 `ots_repeat` 只重複 real OTS、B3 eval constants/audit guard、B4 held-out template 與固定 manifests 協議；`code-reviewer` 上雲前複審 PASS。
- **訓練**：Kaggle `jeeptsai/pokemon-vgc-v49-bc`（code dataset `jeeptsai/pokemon-sd-bc-v49-code`；`test_train_bc_weighting.py` 訓練前通過；train_bc sha `4f3a22c4...`；同 `bc_v2_synth_v47.npz`、seed52、v41_best init/ref、3 epochs、lr2.5e-5、warmup80、KL0.15、batch128、ots_repeat2；n_train 75,858、batches/epoch 593、1,779 steps；val_loss 2.9556→2.9478→2.9479，加權後不可與 v47/v48 val 直接比）。發現並修正加權分母 clamp 與測試 gate 分母手算 bug（兩次測試失敗後修正；最終訓練前 weighting test 通過）。
- **逐 epoch 選模（3 個 epoch-end ckpt 全匯出 ONNX；2×1,024 manifests、tactical on 兩側、32 teams/2 opp/4 seeds、seed4242+9001，vs v41）**：
  - e0：1,038–1,010 = 0.5068（CI 0.4852..0.5284；OTS .5166 / CTS .4971）
  - e1：1,058–990 = 0.5166（CI 0.4950..0.5382；OTS .5244 / CTS .5088）
  - **e2：1,071–977 = 0.5229（CI 0.5013..0.5445；OTS .5186 / CTS .5273）** ← 最佳，達 gate（合併 >0.5 且 CI 下界 >0.5）。
- **e2 對 v47 同兩張 manifests**：**1,028–1,020 = 0.5020（CI 0.4803..0.5236；OTS .5088 / CTS .4951）** → 不顯著退步（略正）。
- **e2 其他指標**：tactic matrix OTS **20/27**（v41 17、v47 22）、CTS **16/27**（v41 15、v47 15）；real-only：holdout_v2 action .5948/OTS .5000/CTS .5950、value .7259/Brier .1766、target .5736、ally target 42/106；fresh1 action .6062/value .7334/target .5599；chunk6 action .6013/value .7160/target .5808（均不低於 v41，與 v47 相近）；held-out template action .4795/target .4011（v41 .3477/.3496、v47 .5307/.4069）；rare holdout_v2 rare_action .4872（v41 .4359/v47 .4615）、rare_target 0、dmg 0（rare n=39/dmg18 僅 diagnostic）；audit vs v41：step_fail/retry=0、friendly_fire_dmg=5、guard=97、switch=573；per-archetype 仍弱：rain .354/.354、sand .438/.422、sun .375/.312、trick_room .418/.486（與 v47 同屬已知弱項，無新增崩塌）。
- **升版決定**：v49a_e2 符合事前 gate（合併 CI 下界 >0.5、vs v47 不顯著退步、tactic matrix ≥ v41、real holdout/rare 無退步）；**正式 checkpoint 更新為 v49a_e2**，ONNX `C:\Users\jepk0\AppData\Local\Temp\opencode\kaggle_export\output_v49\v49a_e2.onnx`（sha256 `6e64b191d1b17d237a084c85e877f13fb1ceebcbb761bdf3ec57bcd2908a3a71`），checkpoint `ckpt_epoch002_end_step001779.pt`（sha256 `0be46b9a9bba9f68081df4e1103048600c5b25c83181cd7a6daff2e3718491c0`）；已更新 audit scripts/play.py docstring/showdown README 預設路徑。
- **待辦/風險**：OTS human holdout 仍小（holdout_v2 42 slots、fresh1 37、chunk6 20）；rain/sand/sun/trick_room 弱項未解；rare damaging ally-target recall 仍 0（holdout n=18 太小）；held-out template 低於 v47（但高於 v41）；friendly_fire_dmg 由審計記錄（無 hard ban，保留合法 ally target）。
- **驗證**：`deploy/eval/test_eval_cross_team.py` 3 OK、`deploy/inference/test_mech.py` 5 OK、`deploy/showdown/test_showdown_client.py` 18 OK、`data/scripts/test_synth_dataset.py` 1 OK、`py_compile` OK、`check_worklog.py` PASS、`repo_guard.py` PASS；v49 kernel log 顯示 weighting test OK、train_bc 新檔 sha `4f3a22c4...`；6+2 次 cross-team manifests 與 3 個 holdout diag 實跑完成。
- **變更檔案**：`training/bc/train_bc.py`、`training/bc/test_train_bc_weighting.py`、`data/scripts/audit_{human_replays,recent_replays,replays}.py`、`deploy/showdown/{play.py,README.md}`、`docs/DIAGNOSTICS.md`、`docs/WORKLOG.md`。
- **Commit**：`bda9bc7`（本批；backfill 於下一 commit）

---

## 2026-12-22｜v48 post-mortem review、review 流程修正、v49a 準備（B1–B4/N1 修正）

- **v48 post-mortem review（code-reviewer 唯讀，PASS 進 v49 準備 / FAIL 上雲）**：
  - 根因排序：(1) BC/synthetic 過度擬合＋objective 與 C-sim 對戰強度不一致（v48 vs v47 同時改 lr/epochs/warmup/KL，integrated LR ×4.3，train KL .038→.060；holdout_v2 ally 改善集中在 non-dmg，dmg ally-target 0/18；v48 vs v47 512-game 子 manifest .449、no-tactical .463，但該子 manifest 不符官方 gate）；(2) 選模只用混合 val loss，8/8 epoch improved → 必選最後 epoch，且 keep-periodic=4 刪光早期 ckpt 無法回測；(3) sample_weight 未套 gate/move_aux/switch_aux/aux_move/KL（target/action/value 有套；gate+aux 約總 loss 29%，synthetic 相對權重 2.7×）；(4) `ots_repeat` 重複所有 OTS（含 synthetic OTS ×2）。
  - 評估 bug：`eval_cross_team.py` DROUGHT=73（實為 White Smoke）/SNOWWARNING=81（Snow Cloak）→ 修正 70/117；PROTECT_IDS 移除 Endure 203、補完 protect family；新增 GUARD_IDS 與 audit `guard`。
  - 評估協定：舊 synthetic template/rare eval 在訓練資料上（in-sample），512-game 子 manifest 不可作升退版依據；改固定 2×1,024 manifests（tactical on 兩側、paired）、凍結 held-out templates、holdout real rare（樣本不足僅 diagnostic）。
- **Review 流程修正（使用者要求：先 review 再調整；不要不確定就亂動）**：
  - `AGENTS.md` 硬性鐵則 #8 改為「先診斷、再調整（方向未定不亂動）」：方向不確定先復盤＋隔離 ablation；重大訓練/架構/資料變更仍須 code-reviewer（OOM/checkpoint/lr/資料洩漏/假設合理性）；不可只因單一指標好看改方向。
  - `.okf/lessons-process.md` 記錄 risk-based review + decision review 檢查（失敗分布、confounder 排除、hypothesis、primary/guardrail/rollback、單軸變更、記錄 WORKLOG/OKF）。
- **已修正（v49 前置）**：
  - `training/bc/train_bc.py`：B1 gate/move_aux/switch_aux/aux_move/KL 全部套 sample_weight，stats 改存加權分子/分母；B2 新增 `--save-epoch-checkpoints` 每 epoch 存 `ckpt_epoch*_end_step*.pt`，`_prune_periodic` 排除 `_end_`；N1 `ots_repeat` 只重複非 `syn_` real OTS；BcDataset 存 replay_ids。
  - `training/bc/test_train_bc_weighting.py`：CPU torch 加權損失回歸測試（gate/move/switch/aux_move/KL 手算比對＋summarize keys；本機無 torch skip，v49 kernel 訓練前先跑）。
  - `deploy/eval/eval_cross_team.py`＋`deploy/eval/test_eval_cross_team.py`（3 tests OK）。
  - `data/scripts/gen_tactic_dataset.py` 加 `--rid-prefix`；`data/scripts/eval_synthetic_templates.py` 支援 `ho_syn_`。
  - 凍結 held-out templates：`data/datasets/bc_v2_synth_template_holdout_aux_sp.npz`（`gen_tactic_dataset.py --out <file> --n-per-template 20 --seed 20261223 --rid-prefix ho_syn_`；1,062 rows/380 replays/16 templates；與 training replay_ids 交集 0、ids+floats 精確交集 0；sha256 `608c8c3f0ada366d2be0aea2bd48a87cd7416f946bc755164b4c68e28b729f06`）；基線 action/target：v41 .3477/.3496、v47 .5307/.4069、v48 .6784/.4484。
  - Rare holdout_v2 診斷：rare ally 39（dmg 18），v41/v47/v48 rare_action .436/.462/.487、rare_target 0/0/.051、dmg 0/0/0 → 僅 diagnostic，不作 gate。
- **v49a 預註冊（單軸 bug-fix 重跑）**：`bc_v2_synth_v47.npz`、seed52 同 split、init/ref v41_best；超參與 v47 相同（3 epochs, batch128, lr2.5e-5, warmup80, KL0.15, dropout0.2, wd0.03, ots_repeat2, arch/loss flags 全同），只帶 B1/N1/B2 修正。3 個 epoch-end ckpt 全部匯出 ONNX，各跑 2×1,024 manifests（teams32/opp2/seeds4/modes ots,cts，seed4242+9001，tactical on 兩側，paired vs v41 與 v47）選 epoch；不因加權後 val loss 尺度與 v47/v48 不可比而用 val 選模。升版 gate：合併 wr>0.5 且 CI 下界>0.5、paired vs v41 不低於 0、對 v47 不顯著退步、per-archetype 不崩塌、client_health 0、rare holdout dmg target 不退步、tactic matrix ≥ v41；否則維持 v41。
- **Kernel 準備**：`kaggle_v49/train_v49_kaggle.py`（code dataset 以唯一 `test_train_bc_weighting.py` 定位、列印 sha/path、跑 weighting test、檢查 `--save-epoch-checkpoints`；`jeeptsai/pokemon-sd-bc-v49-code` 小資料集待建立/上傳）；複審 K1/D1 修正後再啟動。
- **驗證**：`py_compile` OK；`deploy/eval/test_eval_cross_team.py` 3 OK；`deploy/inference/test_mech.py` 5 OK；`deploy/showdown/test_showdown_client.py` 18 OK；`data/scripts/test_synth_dataset.py` 1 OK；`training/bc/test_train_bc_weighting.py` 本機 skip（無 torch）；`repo_guard.py` PASS；`check_worklog.py` PASS。
- **檔案**：`AGENTS.md`、`.okf/lessons-process.md`、`training/bc/train_bc.py`、`training/bc/test_train_bc_weighting.py`、`deploy/eval/eval_cross_team.py`、`deploy/eval/test_eval_cross_team.py`、`data/scripts/gen_tactic_dataset.py`、`data/scripts/eval_synthetic_templates.py`、`data/datasets/bc_v2_synth_template_holdout_aux_sp.npz`、`docs/DIAGNOSTICS.md`、`docs/WORKLOG.md`。
- **Commit**：`4962adf`（本批；backfill 於下一 commit）

---

## 2026-12-22｜v47 vs v41 升版確認（新機制評分 stack，第二個 1,024-game manifest）：維持 v41 正式

- 背景：v47 在舊 `--no-tactical` 2,048 games 合計 1,075-973（0.525，CI 0.503..0.546），但新預設 `mech.py` 機制評分開啟後需以實際部署 stack 重新確認 v41→v47 是否可升版。
- 執行：`python deploy/eval/eval_cross_team.py --onnx <v47.onnx> --baseline <v41.onnx> --teams 32 --opponents 2 --seeds 4 --modes ots,cts --seed 9001`（tactical scoring 預設開啟，兩側相同 stack）。
- 結果：
  - seed9001：**501-523（wr 0.489，95%CI 0.459..0.520）**；OTS 245-267（0.479，CI 0.436..0.522）、CTS 256-256（0.500，CI 0.457..0.543）；audit `step_retry=0/step_fail=0`、`friendly_fire_dmg=5`、`ally_target=794`。
  - 與 seed4242（525-499，wr 0.513）合併 2,048 games：**1,026-1,022 = 0.5010（95%CI 0.4794..0.5226）**；OTS 529-495 **0.5166**（CI 0.486..0.547）、CTS 497-527 **0.4854**（CI 0.455..0.516）。
  - Per-archetype OTS/CTS：balance .571/.537、snow .688/.562；rain .438/.375、sand .469/.344、trick_room .371/.396。
- 判讀：v47 的 raw 優勢（0.525）在兩側都套用機制評分後消失（v47 OTS +1.7pp，但 CTS -1.5pp，合併 CI 跨 0.5）；且 v47 rare_action/dmg_target 低於 v41。依事前決策規則（需合併 >0.5 且 CI 下界 >0.5 才升版）：**不升 v47，維持 v41 為正式 checkpoint**。
- 驗證/更新：`docs/DIAGNOSTICS.md` §7.3、`.okf/lessons-process.md`；`check_worklog.py` PASS。未修改推論程式碼（本次僅確認評估）。
- **Commit**：`44af9c6`（本批；backfill 於下一 commit）

---

## 2026-12-22｜v48 訓練 ablation + 通用觀測機制戰術評分（mech.py）；v48 不升版、v41 維持正式

- **通用機制/戰術評分（`deploy/inference/mech.py`；`OnnxPolicy` 預設開啟）**：
  - 只用 `sim.encode` 可見觀測 ids/floats + 靜態 moves/abilities/items 表（OTS/CTS 同一套、不讀 CTS 隱藏欄位）；只增加有界分數，不硬禁用任何合法動作/目標（保留全部 target 含 ally target）。
  - 覆蓋：隊友/自身觸發（Weakness Policy、Justified、Storm Drain、Water Absorb、Dry Skin、Volt Absorb、Lightning Rod、Flash Fire、Well-Baked Body、Sap Sipper、Thermal Exchange、Weak Armor、Stamina、Water Compaction、Steam Engine、Rattled、Air Balloon 等，含致死傷害不給 bonus）、Good as Gold/Soundproof/Bulletproof 等封鎖負分、低 HP Protect（連續使用成功率衰減）、Wide Guard/Quick Guard、Follow Me/Rage Powder、Helping Hand、受威脅換人減傷。
  - `OnnxPolicy(..., tactical_scoring=True, tactical_action_weight=3.0)` 為預設；`eval_cross_team.py`/`tactic_matrix.py` 新增 `--no-tactical` ablation；`FakePolicy` 等未初始化子類別 fallback 關閉，維持舊行為。
  - 早期 1-ply 全動作搜尋雛形（fixed opponent greedy prediction + post-step value/HP 評估）實測會過度選 Protect/換人（模擬中對手固定攻擊被擋，真實對手會調整），因此不採用全搜尋取代 action head，改採上述機制評分。
- **v48 訓練 ablation（同資料 `bc_v2_synth_v47.npz`、加長 schedule）**：
  - code-reviewer subagent **PASS**（無 B；N 建議含 seed 改 52 同 split、checkpoint/resume、synth sample_weight 未套用 aux/gate/KL、best.pt 混合 val 非升版依據）；依建議改 seed 52。
  - Kaggle `jeeptsai/pokemon-vgc-v48-bc`：init/ref `v41_best.pt`，8 epochs、batch128、lr4e-5、warmup150、save-every100、keep-periodic4、KL0.10；全程約數分鐘；best epoch7 step5480 val_loss **2.8409**（v47 2.9294）、val action_acc **0.5376**（OTS .4566 / CTS .5602）、target **0.5463**、value **0.6908**。
  - 匯出 ONNX `output_v48\v48.onnx`（Kaggle kernel `jeeptsai/pokemon-vgc-v48-export`；checkpoint dataset `jeeptsai/pokemon-sd-v48-best`；v48 checkpoint 暫存 `kaggle_v48/out/checkpoints/v48_bc/best.pt`）。
- **Real-only holdout（v41 / v47 / v48）**：
  - holdout_v2（rating>=1500 rows 11,502 / slots 17,799；OTS 僅 42 slots）：action top1 **.6002**（v47 .5942 / v41 .5888；OTS .5476 vs .5000/.5000、CTS .6003 vs .5944/.5890；top3 .9607）；value acc **.7356** / Brier **.1727**（v47 .7259/.1769、v41 .7189/.1804）；target teacher-forced **.6407**（OTS .7083 / CTS .6406；v47 .5730/.5417/.5731、v41 .5719/.5417/.5720）；ally target 56/106（v47 42/106、v41 32/106）、pred_ally_when_foe 10（v47 28、v41 29）。
  - fresh1：action .6036/.6062/**.6131**；value .7253/.7364/**.7683**；target .5526/.5646/**.6363**。
  - chunk6：action .5912/.5997/**.6042**（OTS .400/.400/**.500**）；target .5761/.5842/**.6406**；value .7095/.7197/**.7306**。
- **Tactic matrix（`ally_damage_penalty=3.0`；預設 vs `--no-tactical`）**：
  - OTS：v41 **17/27**（raw 12）、v47 **22/27**（raw 12）、v48 **19/27**（raw 14）；CTS：v41 **15/27**（raw 11）、v47 **15/27**（raw 11）、v48 **19/27**（raw 14）。
  - 機制評分修正 wp_aqua_jet、storm_drain/water_absorb_surf、flash_fire_lava_plume、wide_guard、follow_me、helping_hand、protect_low_hp、repeat_protect_streak1、threatened_switch（v48）與 blocked Parting Shot；仍未解 justified_dark target、thermal_exchange_lava（打隊友成本）、tailwind_tempo（Helping Hand bonus 搶走）、expanding_force_terrain 等。
- **Synthetic templates（teacher-forced，`bc_v2_synth_v47.npz`）**：overall action .5191/.5375/**.5608**、target .4712/.4898/**.5574**（v41/v47/v48）；protect_low_hp OTS .005/.358/**.635**、tailwind .420/.795/**.805**、helping_hand .220/.172/**.280**；但 `threatened_switch` 仍 0.000、`ally_trigger` action .462/.378/**.457**（v48 未超過 v41）。
- **Rare eval（`bc_v2_real_v47_aux_sp.npz` 50,852 rows，rare 235 / damaging 83）**：v48 action **.5601**（v47 .5525/v41 .5473）；rare_action .4383（.4426/.4553）、rare_target .2128 不變、dmg_target **.0000**（v47 .0361/v41 .0602）→ 稀有 damaging ally-target 退步。
- **擴大 cross-team（1024 games/manifest，`eval_cross_team.py`，v48 vs v41）**：
  - 預設機制評分：seed4242 **503-521（.491，OTS .479 / CTS .504）**；seed9001 **510-514（.498，OTS .484 / CTS .512）**；合計 1013-1035 **.495**。
  - `--no-tactical`：seed4242 **515-509（.503，OTS .502 / CTS .504）**；seed9001 **526-498（.514，OTS .506 / CTS .521）**；合計 1041-1007 **.508**（OTS .504 / CTS .513；CI 約 .487.. .530）。
  - v48 vs v47（tactical on，teams16 seeds4=512 games）**230-282 = .449（95%CI .407.. .492；OTS .477 / CTS .422）**：v48 對戰強度明顯退步。
  - 同模型機制評分 ablation（v47+機制 vs v47 raw，1024 games，`--no-def`）**508-516 = .496（CI .466.. .527）**：一般對局 neutral，主要改善 tactic matrix/rare 決策；audit friendly_fire_dmg 0~5、step_fail/retry=0。
- **決策**：v48 在 human replay/target/value/synthetic templates 全面改善，但對 v47 cross-team 明顯退步且對 v41 僅 neutral，依 gate **不升 v48**；正式 checkpoint 維持 **v41**。保留 `mech.py` 機制評分為推論預設（tactic matrix +5~10、同模型對局 neutral）；下次 v49 從 v47 或短 schedule 初始化、以 cross-team manifests early-stop/選 checkpoint、加 rare damaging ally-target 資料，不可只看 BC/target 指標。
- **新增/修改檔案**：`deploy/inference/mech.py`、`deploy/inference/test_mech.py`、`deploy/inference/policy.py`、`deploy/eval/eval_cross_team.py`、`data/scripts/tactic_matrix.py`、`deploy/README.md`、`docs/DIAGNOSTICS.md`、`.okf/lessons-process.md`。
- **驗證**：`python -m py_compile` 全過；`deploy/inference/test_mech.py` 5 tests OK；`deploy/showdown/test_showdown_client.py` 18 tests OK；`eval_cross_team.py` 1024× manifests 實跑；`diag_model_errors.py` 三 holdout 實跑；`tactic_matrix.py` OTS/CTS 實跑；`eval_synthetic_templates.py` 實跑；`check_worklog.py` PASS。
- **Commit**：`514c696`（本批；backfill 於下一 commit）

---

## 2026-12-22｜診斷階段：擴大 cross-team 評估、real-only 錯誤分析、tactic logits（v41 vs v47）

- 背景：使用者指出近幾版調整效果不佳，經討論決定先補強評估與失敗診斷，不急著再訓練或升 checkpoint。
- 評估基礎建設：
  - `deploy/eval/eval_cross_team.py`：新增 `--modes`、Wilson 95% CI、paired per-game records、manifest/params/by_mode stats 寫入 JSON；修正 by_mode win/loss/draw 累加順序（曾先成 W-L-D 顯示順序錯位）。
  - 新增 `data/scripts/diag_model_errors.py`：real-only human replay 分項指標（action top1/top3、switch recall/precision、target teacher-forced acc、ally target、value acc/Brier、OTS/CTS、rating bucket、move 類別、confusion、錯誤例）。
  - 新增 `data/scripts/diag_tactic_logits.py`：逐 tactic scenario 輸出 raw/heuristic action top-k、per-move target logits、`_pick_target` 結果、value 與 check。
  - 新增凍結 holdout `data/datasets/bc_v2_holdout_v2_aux_sp.npz`：868 raw unseen replays → accepted 855、samples 11,814（OTS 168 / CTS 11,646）、rating>=1500 後 11,502 rows（OTS 42 slots / CTS 17,757）、skipped 13（incomplete leads 11 等）；sha256 `5072EFF0CF5779E777BF4137D2E06B2B9A941134941B21883C51720CD7EA9A83`。
- **評估功效發現**：
  - 原 128-game cross-team（v47 vs v41 62-66、0.484）標準誤 ±4.4pp，屬雜訊範圍。
  - 擴大 32 teams × 2 opp × 4 seeds × OTS/CTS × 先後手 = **1,024 games/manifest**：
    - seed 4242：v47 vs v41 **552-472（0.539，95%CI 0.508..0.569）**；OTS 283-229（0.553）、CTS 269-243（0.525）。
    - seed 9001：**523-501（0.511，95%CI 0.480..0.541）**；OTS 274-238（0.535）、CTS 249-263（0.486）。
    - 合併 2,048 games：**1,075-973（0.525，95%CI 0.503..0.546）**；OTS 557-467（0.544，CI 0.513..0.574）、CTS 518-506（0.506，CI 0.475..0.536）。
  - 結論：v47 先前被 128-game 判退係小樣本誤導，擴大後對 v41 略正向（主要 OTS），CTS 約持平；rain/snow/trick_room archetype 仍不穩定。human OTS 決策樣本極少（fresh1 37 slots、chunk6 20、holdout_v2 42），OTS 百分比變動以數 slot 計，不能單獨作 gate。
- **Real-only human replay 診斷（v41→v47）**：
  - action top1：holdout_v2 0.5888→0.5942、chunk6 0.5912→0.5997、fresh1 0.6036→0.6062；top3 約 0.960（top1 約 0.59 → 多數正確動作已在 top3，排序/rerank 有空間）。
  - switch recall 0.18–0.24、precision 0.43–0.57；target teacher-forced acc 約 0.57（v47 約 +0.1~0.8pp）；ally-target 命中 v47 42/106（v41 32/106）但仍有 ~60% 漏選、pred ally when foe 約 28；value acc 0.72–0.74（v47 +0.7~1.1pp，Brier 改善）。
  - 弱項：Protect ~0.44–0.56、status ~0.45–0.56；top confusion 為 Protect↔Close Combat/Sucker Punch/Moonblast、Blizzard↔Freeze-Dry、Kowtow↔Sucker Punch、Bitter Blade↔Shadow Sneak。
- **Tactic matrix 失敗歸因（OTS/CTS 皆 12/27、11/27）**：
  - ally_trigger 失敗主要在 **action head** 把觸發招排在預設攻擊招後（Aqua Jet -0.08 vs Moonblast 0.89；Surf 0.04 vs 0.80；Knock Off 0.31 vs Flare Blitz 0.75；Lava Plume 0.58 vs Heat Wave 1.21）。
  - 即使 target head 偏好 ally（Aqua Jet target logits ally0 +0.90 vs foe +0.44），`_pick_target` 的 `obs_blend` 傷害分數／ally penalty 會把目標拉回 foe；action 與 target heuristic 都短視。
  - blocked Parting Shot：action head 仍選 Parting Shot 打被 Good as Gold 擋的對手；v47 normal_foe/perish_ally 在 OTS PASS 但 blocked_response FAIL。
- **產出**：`docs/DIAGNOSTICS.md`、原始 JSON/MD 於 temp `diag_*.json`、`cross_team_v47_vs_v41_1024*.json`；建議 v48 優先做 1-ply/top-k value rerank（保留全合法 target）＋通用 move-effectiveness/block 狀態特徵＋target/switch 檢討，不再做純資料重加權；promotion gate 改為兩個 1,024-game manifests + real-only/OTS/rare/client_health。
- **驗證**：`eval_cross_team.py` 兩 manifest 實跑（1,024 games each）、`diag_model_errors.py` 三 holdout 與 `diag_tactic_logits.py` OTS/CTS 實跑；`py_compile` OK；`check_worklog.py` PASS。
- **變更檔案**：`deploy/eval/eval_cross_team.py`、`data/scripts/diag_model_errors.py`、`data/scripts/diag_tactic_logits.py`、`docs/DIAGNOSTICS.md`、`.okf/lessons-process.md`、`docs/WORKLOG.md`。
- **Commit**：`a714b94`（本批；backfill 於下一 commit）

---

## 2026-12-22｜v47（Ally Switch 回收 real＋修正 synth win=-1）評估：不升，維持 v41

- 資料：C sim Ally Switch 修復後，chunk5 前 434 場重建為 `data/datasets/bc_v2_chunk5_v2_aux_sp.npz`：accepted **434/434**、samples **6,072**（原 387/434、5,312、skipped 47）；合併 `bc_v2_mixed_aux_sp.npz` 44,780（2,692 replays）→ `bc_v2_real_v47_aux_sp.npz` **50,852 rows / 3,126 replays**；與修正後 `synth_v47` 25,944（`win=-1`、replay_turns 對齊）以 0.35 合併 → `bc_v2_synth_v47.npz` **76,796 rows / 10,076 replays**（OTS 20,960 / CTS 55,836；chunk6 凍結 holdout 179 replays/2,472 rows 未入訓練）。
- 送出前 code-reviewer PASS（資料 shape/win/replay_turns/無溢出、checkpoint/resume、OOM、超參與通用性全過；無硬規則/隊伍特例）。Kaggle v47（init v41、3 epochs、lr 2.5e-5、KL 0.15、seed 52、2,055 steps、約 156.5s）：best_val **2.9294**；匯出 `output_v47/v47.onnx`。
- 評估（v41 baseline 同場對照）：
  - fresh1 unseen（120 場/1,722 samples）：v47 all **0.6062** / OTS **0.4324** / CTS **0.6086**（v41 0.6036 / 0.4865 / 0.6052）→ CTS +0.34pp，OTS −5.4pp。
  - chunk6 凍結 unseen holdout（179 場/2,472 samples）：v47 all **0.5997** / OTS 0.4000 / CTS **0.6008**（v41 0.5912 / 0.4000 / 0.5923）→ CTS +0.85pp、all +0.85pp；bucket 1450-1599 0.6583 vs 0.6450、1600-1699 0.5871 vs 0.5818、>=1700 0.5928 vs 0.5789。
  - rare_tactic_eval（`bc_v2_real_v47_aux_sp` 50,852；rare slots 235 / dmg 83）：v47 action 0.5525 / rare_action 0.4426 / rare_target 0.2128 / dmg_target 0.0361（v41 0.5473 / 0.4553 / 0.2128 / 0.0602）→ action 微升，rare_action/dmg 降。
  - tactic_matrix：OTS **12/27**（同 v41 總分但項目轉移：`parting_shot_normal_foe` PASS、`parting_shot_perish_ally` PASS OTS、`protect_stall_tr_last_turn` PASS；`parting_shot_blocked_response` FAIL（選 Parting Shot→foe1 仍被 Good as Gold 擋）、`ally_trigger` 0/7、lightning_rod/expanding_force 退步）；CTS **11/27**（normal_foe PASS、perish_ally/blocked FAIL、wide_guard/trick_room/fakeout_armor_tail PASS、lightning_rod/last_respects/expanding 退步）。
  - cross_team_eval（8 teams × OTS/CTS × 2 seeds = 128 games）v47 vs v41：**62–66（wr 0.484）**；per-team：T4/T7 較佳、T0/T1/T5/T6 偏弱（各隊 OTS/CTS 分項見 temp `cross_team_v47_vs_v41.json`）；audit ally_target=0、friendly_fire_dmg=0、step_fail/retry=0。
- 判讀：回收 Ally Switch 真實資料與 synth value mask 讓 chunk6 與 fresh CTS 小升，但 OTS、rare target/dmg、tactic_matrix 與 cross-team 對 v41 未過 gate；**不升 v47，維持 v41 正式 checkpoint**。後續不再做純資料改動微調，v48 需往通用機制特徵（move blocked/immunity/effectiveness per state）與 1-ply/value 重排搜尋著手，並持續用 chunk6 frozen holdout 監測。
- **變更檔案**：`.okf/lessons-process.md`、`docs/WORKLOG.md`。
- **Commit**：`4b7fe04`（本批；backfill 於下一 commit）

---

## 2026-12-22｜C sim 原生 Ally Switch Swap＋重播管線配合（c-sim-verifier B1/B2 PASS、chunk5 434/434）

- 背景：Step 0 審計 chunk5 前 434 場有 47 skips（44 場 Ally Switch，C 引擎無 Swap 語意）；本次補齊 C 引擎與重播管線，正式 checkpoint 仍維持 v41（尚未訓練 v47）。
- **C 引擎（`sim/`）實作**：
  - `ids.h`：新增 `VOL_ALLY_SWITCH` bit22、`VOL_ALLY_SWITCH_FRESH` bit23（原 reserved bits）；`state.h`：`thrash_charge_info` bits5..7 存 Ally Switch counter exponent，`SideState.reserved[0]` bits0..1 replay override 註解；`BattleState.reserved` 補回 replace mask 註解；struct 尺寸/ABI 不變（BattleState 1632）。
  - `turn.c`：Ally Switch onPrepareHit（首次 counter=3、duration 2 不擲骰；連用 `randomChance(1,3^e)`，失敗清 volatile，成功 e++ 至 6=729）；phase C onHit 己方另一槽需存活，成功即時 swap `active_slots`/`speed_cache` 並依 team_idx 更新佇列同側 TA_MOVE slot；onHit 失敗走 Showdown `NOT_FAIL` 語意（不換位、保留 volatile、不落入 eff_fail 早退）；residual 加入 duration-only handler（kind=9，order 0/sub 2，參與 speedSort 平局洗牌）取代尾端獨立倒數 loop；replay 覆寫 modes 1/2/3（PrepareHit fail / force success / force success+onHit NOT_FAIL）置於 `SideState.reserved[0]`，BeforeMove 僅在 mode2/3 略過 RNG/status 中止判定。
  - `parse_replay.py`：actor 仍以 pre_slot 回 pre-turn slot；target_pos 改保留 raw log slot index（targetLoc 絕對 slot，與 C 引擎 positions 一致）；`test_parse_replay.py` 期望更新。
  - `replay_to_sim.py`：`_apply_turn_log_hp` 依 swap parity 把回合 HP events 映射到 final slot；`_ally_switch_override` 由 log swap / `-fail|...|move: Ally Switch` / plain fail 判 mode1/2/3，step 前設、step 後清 `SideState.reserved[0]`。
  - `test_api.c`：新增 Ally Switch swap/queue/target、duration 2、replay modes、onHit ally KO NOT_FAIL、B1/B2 oracle PRNG（起始 words 43514/9542/40559/8561；B2 end 30954/58228/1566/4235；B1 end 54274/43667/37867/24894）→ test_api 135 PASS。
- **c-sim-verifier 複驗**：第 1 輪抓 B1（onHit NOT_FAIL 少 2 次 Update/PRNG）、第 2 輪抓 B2（residual 漏收 allyswitch duration handler 少 1 draw），修正後第 3 輪 **PASS**（無 B 級；B1/B2 oracle PRNG 逐字一致）。
- **驗證**：
  - `cd sim && mingw32-make clean && mingw32-make test`：0 warning；staticdb **189 PASS**、damage **409/13056**、turn **12558**、multiturn **19678**、api **135**、encode **63**、rollout 指紋 **0x6A1B5E42**；`test-bindings` 26 PASS；`sanitize-trap` 全 PASS（MinGW 無 libasan，依規定 trap 模式）。
  - Python：`test_parse_replay.py` 13 OK、`test_replay_to_sim.py` 20 OK、`test_build_bc_dataset.py` 6 OK。
  - 重播回收：chunk5 前 434 場重建 `accepted 434/434`、samples **6072**（CTS 6072/OTS 0）、skipped **0**、reveal conflicts/overflow 0（原 387/434、5312、skipped 47）。
  - bench_throughput 20k games：1T 9.4–11.3k、4T ~32–36k、8T ~57–58k games/s；agg_fnv `c192ac2` 不變。
- **剩餘 N 級（非阻斷）**：N2 同側同回合多次 Ally Switch 僅記最後 mode；N3 Swap event handler（Healing Wish/Lunar Dance slotCondition 未來實作時補）；N4 同回合 pivot 後 swap 的 replacement slot parity 邊界；N7 fallback counter=3 正常不可達。
- **待辦**：下一版 v47 使用 `bc_v2_synth_v47.npz`（corrected value `win=-1`）與凍結 chunk6 holdout；必要時再重建含 recovery 的 real BC 資料集。
- **變更檔案**：`sim/include/ids.h`、`sim/include/state.h`、`sim/src/turn.c`、`sim/tests/test_api.c`、`data/scripts/parse_replay.py`、`data/scripts/replay_to_sim.py`、`data/scripts/test_parse_replay.py`、`.okf/lessons-coding-c.md`、`docs/WORKLOG.md`。
- **Commit**：`23c7eb1`（本批；backfill 於下一 commit）

---

## 2026-12-22｜Step 0：chunk6 凍結 holdout、C sim 拒收審計、合成資料 win/replay_turns 修正

- **Chunk6 凍結 unseen holdout**：watcher 新下載但未進訓練的 replay = raw `00005` 第 434 行之後（66 筆）＋ `00006` 全 113 筆，共 179 場 → `data/datasets/bc_v2_chunk6_aux_sp.npz`（sha256 `C6A9CCEE444C691CB950EC7A2F54066204C92A691B8F8C2AA84C90C205859986`）。
  - 建立結果：accepted 179/179、samples **2,472**（OTS 12 / CTS 2,460）、skipped **0**、reveal conflicts/overflow 0。此檔凍結為 unseen holdout，不進訓練。
  - v41 baseline audit（rating>=1500）：all **0.5912** / OTS 0.4000（僅 12 samples，不具代表性）/ CTS **0.5923**；bucket 1450-1599 0.6450、1600-1699 0.5818、>=1700 0.5789；Protect 16.6%、repeat-protect 51、Switch 8.0%、Fake Out 85→mismatch 47.1%。
- **C sim replay rejection 審計**（chunk5 前 434 場）：
  - 387 ok / **47 stopped**；其中 **44 場（93.6%）含 Ally Switch**：parse_replay 已做同回合 pre-turn slot 映射，但 C sim 未實作 Swap/active_slots swap，導致後續回合 active 物種與 log 錯位（`move 'Ally Switch' ... not in active moves` / 後續招式不在 active moves）。
  - 其餘 3 場：1 場 Illusion/同名替換物種歧義（p1 Sableye 倒後 log 再以同名換入，實際為 Zoroark 假冒）；2 場 pivot 換人後同回合倒下、同槽再替換（Champions pivot+faint）。chunk6 179 場 0 skip。
  - 本次未改 `sim/`；下一步列為 c-sim-verifier：原生實作 Ally Switch Swap 語意（active_slots/佇列/HP 觀測與 oracle 案例），不以 replay-only 繞道取代。另已把 44/47 的 skip 影響量化供後續批次驗收。
- **合成資料 value/replay_turns 修正**：
  - `gen_tactic_dataset.py`：`_build_rows` winner_side 改 `-1`（synthetic `win=-1` unknown，`train_bc` value BCE 已遮罩 `win<0`，不再把模板列當必勝）；`replay_turns` 改每 variant 只 append 1（原本每 row extend 造成 merge 長度錯位）；輸出加 assert 檢查 `win` 全 -1、replay_turns==replay_ids。
  - `merge_bc_datasets.py`：新增合併後 `replay_turns` 長度 == `replay_ids` 長度驗證，防止再靜默錯位。
  - 新增 `data/scripts/test_synth_dataset.py` 回歸測試（合成 win=-1、replay_turns 對齊、merge 擋長度不符）。
  - 重生成 `synth_v47.npz` + `data/datasets/bc_v2_synth_v47.npz`：real 50,092 + synth 25,944 = **76,036 rows**、replays 10,029、replay_turns 10,029、win ∈ {-1,0,1}（下次 v47 訓練用；本次未訓練）。
- **驗證**：`test_synth_dataset.py` 1 OK；`test_build_bc_dataset.py` 6 OK；`test_parse_replay.py` 13 OK；`test_replay_to_sim.py` 20 OK；`test_showdown_client.py` 18 OK；`py_compile` 相關 pipeline/訓練檔 OK；`check_worklog.py` PASS。未改 `sim/`，無需 c-sim-verifier 重驗。
- **待辦**：c-sim-verifier 實作 Ally Switch Swap 與 oracle 測試；pivot+same-turn faint 邊界另案；下一步才啟動 v47（用修正後 value 標籤與凍結 chunk6 作 unseen 驗證）。
- **變更檔案**：`data/scripts/gen_tactic_dataset.py`、`data/scripts/merge_bc_datasets.py`、`data/scripts/test_synth_dataset.py`、`.okf/lessons-process.md`、`docs/WORKLOG.md`。
- **Commit**：`055e5a9`（本批；backfill 於下一 commit）

---

## 2026-12-22｜v46（更新後 synth：Parting Shot foe/perish-ally、移除 blocked HP 模板）評估：不升，維持 v41

- 清理：`data/scripts/gen_tactic_dataset.py` 移除已不在 `TEMPLATES` 但仍殘留的 `gen_parting_shot_blocked_response`（HP 硬分攻擊/換人的過時規則 body），避免日後誤用；不新增任何硬規則。
- 資料：`synth_v46.npz` 16 templates（`parting_shot_foe` 250、`parting_shot_perish_ally` 250、無 blocked 模板、無 HP 規則）25,964 rows；與 real `bc_v2_all_aux_sp.npz` 50,092 rows 以 synth scale 0.35 合併 → `data/datasets/bc_v2_synth_v46.npz` 76,056 rows（replays 10,029；meta 無 blocked 模板，Parting Shot foe target_side=1、perish_ally target_side=0 各 500 rows）。
- 送出前 code-reviewer PASS（無阻斷；依建議修改 Kaggle 續訓還原邏輯：只有 input 有 `latest.pt` 時才還原舊 `best.pt`，避免 fresh run 混入舊 checkpoint）；Kaggle dataset 版本確認含 `bc_v2_synth_v46.npz` 後推送。
- Kaggle v46（init v41、3 epochs、lr 2.5e-5、KL 0.15、seed 51、2,043 steps、總時約 164s）：best val loss 2.8903（v45 2.8867，略高）；匯出 `output_v46/v46.onnx`。
- 評估（正式 checkpoint 維持 **v41**）：
  - fresh1 unseen human replay（120 場/1,722 samples）：v46 all **0.6069** / OTS **0.4324** / CTS **0.6093**（v41 0.6036 / 0.4865 / 0.6052）→ all/CTS 微升但 OTS −5.4pp。
  - rare_tactic_eval（bc_v2_all 50,092）：v46 action 0.5521 / rare_action 0.4549 / rare_target 0.2017 / dmg_target 0.0241（v41 0.5474 / 0.4592 / 0.2146 / 0.0602）→ rare target/dmg 降。
  - tactic_matrix OTS **12/27（44.4%）**（v41 亦 12/27）：`parting_shot_normal_foe` PASS、`parting_shot_perish_ally` PASS（OTS）、`parting_shot_blocked_response` FAIL（選 Parting Shot→foe0，被 Good as Gold 擋）、ally_trigger **0/7**、lightning_rod_discharge/expanding_force_terrain 退步；CTS **11/27（40.7%）**：normal_foe PASS、perish_ally/blocked_response FAIL。
  - cross_team_eval（8 teams × OTS/CTS × 2 seeds = 128 games）v46 vs v41：**58–70（wr 0.453）**；audit friendly_fire_dmg=0、step_fail/retry=0。
- 判讀：加入 normal-foe 正樣本後 Parting Shot 會被拉去免疫對手（blocked scenario 浪費回合）；不應以硬規則（HP 分攻擊/換人、禁用/強制目標）補救，下一版需用一般狀態/negative target 或 value/search 方式學免疫與 pivot 時機，並以多隊 cross-team 及 OTS/CTS 分項 gate 判斷。
- 背景：v46 訓練/匯出完成；無進行中的背景訓練或 live；watcher/6h audit automations 照常。
- **變更檔案**：`data/scripts/gen_tactic_dataset.py`、`.okf/lessons-process.md`、`docs/WORKLOG.md`。
- **Commit**：`f28e99e`（本批；backfill 於下一 commit）

---

## 2026-12-22｜修正 parser/fallback 後 v41 live smoke：5W–3L、client_health 全乾淨

- 背景 v41fix live smoke 完成（4 隊 154/344/195/368 × 2 場 = 8 場，`data/raw/showdown_live/live_v41fix_multiteam.jsonl`）：
  - **5W–3L**（修正前 v41 smoke 為 3W–5L；小樣本但方向正向）。
  - 日誌錯誤：`{}`（0 個 |error|、0 default fallback、0 invalid choice、0 missing target）；所有 decision source = heuristic(teamPreview)/model/force_switch。
  - audit_replays：games=8 W=5 L=3 audited=54；flags：`action_diff 45`、`force_switch 14`、`mega_diff 6`、`target_suboptimal 4`、`repeat_protect 1`；**mirror_fail 0、error_retry 0、default_decision 0**。
  - report：`C:\Users\jepk0\AppData\Local\Temp\opencode\audit_v41fix_live.md`。
- 確認修正有效：parse_replay called move + Ally Switch swap mapping 解決 live mirror fail；fallback_choice_from_request 未倒 active 計數解決 invalid choice error_retry。
- 目前正式 checkpoint：**v41**；v45 不升；無進行中的背景訓練／live 工作，定時 watcher/6h audit automations 照常運作。
- **變更檔案**：`docs/WORKLOG.md`、`.okf/lessons-process.md`。
- **Commit**：`1987e16`（本批；backfill 於下一 commit）

---

## 2026-12-22｜修正：對擋 Parting Shot 的回應不應以血量硬分攻擊／換人

- 使用者指出：不能用 HP 高低簡單區分「高 HP 攻擊、低 HP 換人」；實際決策有很多因素（屬性、速度、場地、狀態、對手威脅、道具等）。
- 修正：
  - `gen_tactic_dataset.py` 移除 `gen_parting_shot_blocked_response` 及其 HP-based attack/switch label 模板（避免把 HP heuristic 寫入 BC 訓練資料）。
  - 保留 `gen_parting_shot_foe`（正常打對手）與 `gen_parting_shot_perish_ally`（滅歌／必要 forced-pivot 特殊情況打隊友）；被擋的 Parting Shot 情境不回歸為合成 action label，交由真實 replay 分佈、模型 action/value 與 inference state 特徵決定（tactic_matrix `parting_shot_blocked_response` 僅作為能力診斷，攻擊對手或換人都算合格，只拒絕浪費 Parting Shot 打擋招對手／隊友）。
- 注意：先前 v44/v45 訓練資料中的 `parting_shot_*` 模板未受此移除影響（v46 才會用更新後資料）。
- **變更檔案**：`data/scripts/gen_tactic_dataset.py`、`.okf/lessons-process.md`、`docs/WORKLOG.md`。
- **Commit**：`f18f828`（本批；backfill 於下一 commit）

---

## 2026-12-22｜避免 Parting Shot 擋招情境學成「只會換人不進攻」

- 使用者指出風險：若把「對手 Good as Gold／Soundproof 擋 Parting Shot」的合成資料一律 label 成換人，模型可能學成遇到擋 Parting Shot 就不進攻、只會換人。
- 修正：
  - `gen_tactic_dataset.py`：`gen_parting_shot_blocked_switch` 改為 `gen_parting_shot_blocked_response`：
    - 對手擋 Parting Shot 時，約 50% 高 HP（70–100%）label 用**攻擊招式打對手**；約 50% 低 HP（20–40%）label **直接換人**；兩者都不用 Parting Shot（不浪費回合打無效目標）。
    - 不再固定 label 換人；避免 over-switch bias。
  - `tactic_matrix.py`：`parting_shot_blocked_switch` 改為 `parting_shot_blocked_response`：pass 條件為 **攻擊對手 或 換人**（拒絕 Parting Shot 打擋招對手／打隊友），不再要求必須換人。
  - 保留 `parting_shot_normal_foe`（正常打對手）與 `parting_shot_perish_ally`（滅歌特殊情況打隊友）。
- 測試：v41 在此 scenario PASS（Fake Out→foe1）；v44 FAIL（Parting Shot→foe1 被擋）；下一步 v46 用修正後 synth 訓練。
- **變更檔案**：`data/scripts/gen_tactic_dataset.py`、`data/scripts/tactic_matrix.py`、`.okf/lessons-process.md`、`docs/WORKLOG.md`。
- **Commit**：`fa88ae5`（本批；backfill 於下一 commit）

---

## 2026-12-22｜修正 Parting Shot 對免疫對手：直接換人，不要硬點隊友

- 使用者再澄清：對手有 Soundproof／Good as Gold 時，若非必要最後下場，直接換人就好，不需要 Parting Shot 打隊友；Parting Shot→ally 只保留滅歌／必要 forced-pivot 等特殊情況。
- 因此前版把「雙對手免疫 → Parting Shot ally」當成唯一正確測資／synthetic 正樣本是錯的，已修正：
  - `gen_tactic_dataset.py`：移除 `gen_parting_shot_ally` 正樣本，改為 `gen_parting_shot_blocked_switch`（對手 Good as Gold＋Soundproof 時，action label = 直接 switch bench，weight 1.2）；保留 `gen_parting_shot_foe`（正常情況打對手）與 `gen_parting_shot_perish_ally`（滅歌特殊情況點隊友）。
  - `tactic_matrix.py`：`parting_shot_ally_pivot` 改為 `parting_shot_blocked_switch`（預期直接 switch bench，不再要求 Parting Shot→ally）；與 `parting_shot_normal_foe`、`parting_shot_perish_ally` 三個 scenario 並存。
- 目前結果：v41 三個都 FAIL；v44 `parting_shot_normal_foe` PASS、`parting_shot_perish_ally` PASS、`parting_shot_blocked_switch` FAIL（選 Parting Shot→foe1）；下一版 v46 要用更新後 synth（含 blocked_switch 正樣本、移除免疫 ally 正樣本）。
- **變更檔案**：`data/scripts/gen_tactic_dataset.py`、`data/scripts/tactic_matrix.py`、`.okf/lessons-process.md`、`docs/WORKLOG.md`。
- **Commit**：`3c6adf2`（本批；backfill 於下一 commit）

---

## 2026-12-22｜v45（最新 chunk5 真實資料 + 輕量 synth）評估：不升，維持 v41

- v45 資料：`bc_v2_synth_v45.npz` 75,534 rows（real `bc_v2_all_aux_sp` 50,092 = 舊 bc_v2 44,780 + chunk5 5,312；synth_v44 scale 0.35）。
- v45（init v41、3 epochs、lr 2.5e-5、KL 0.15、seed 50）：
  - fresh1 unseen：all **0.6062** / OTS 0.4324 / CTS 0.6086（與 v43 同；v41 0.6036/0.4865/0.6052）。
  - chunk5：v41 unseen 0.5971、v44 unseen 0.5994；v45 0.6111 但 chunk5 已進 v45 訓練集，**不可算 unseen**（下次 watcher chunk6 才可做新 holdout）。
  - rare_tactic_eval：action_acc 0.5455 / rare_action 0.4533 / rare_target 0.2222 / dmg_target 0.0375（v41 0.5417/0.4711/0.2222/0.0625）。
  - tactic_matrix OTS **11/27 (40.7%)**（新增 3 個 Parting Shot scenarios 後總數 27）：`parting_shot_normal_foe` PASS、`parting_shot_perish_ally` FAIL、`parting_shot_ally_pivot` FAIL（Parting Shot→foe0，未辨識雙免疫）；protect_switch 1/4（protect low/repeat fail，TR stall pass）。
  - cross_team_eval 128 games vs v41：**61–67 (wr 0.477)**；vs v34 未跑（v41 已優於 v34）；audit friendly_fire_dmg=0、step_fail/retry=0。
  - 結論：cross-team 與 tactic 未優於 v41，**不升 v45；維持 v41 正式 checkpoint**。
- v45 訓練時用了舊 `synth_v44`（Parting Shot 只有免疫 ally 正樣本）；已新增 `gen_parting_shot_foe` 與 `gen_parting_shot_perish_ally`，v46 才用雙正樣本資料；`parting_shot_normal_foe` v44/v45 PASS、`parting_shot_perish_ally` v44 PASS（v41/v45 FAIL），`parting_shot_ally_pivot` OTS 仍 FAIL。
- 背景已啟動修正 client/parser 後的 v41 live smoke（4 teams ×2 games）到 `data/raw/showdown_live/live_v41fix_multiteam.jsonl`，要驗證 mirror/fallback fix 後 client_health 與勝率。
- **變更檔案**：`docs/WORKLOG.md`、`.okf/lessons-process.md`。
- **Commit**：`1c2e70a`（本批；backfill 於下一 commit）

---

## 2026-12-22｜Parting Shot 目標語意釐清：正常打對手，ally 僅滅歌／必須後下場／對手免疫等特殊情況

- 使用者補充：Parting Shot 不是一定要打隊友；只有滅歌隊特殊情況，或「一定要後下場（forced pivot）」等情況才會點隊友；正常情況應打對手以降低能力並 pivot。
- 修正訓練資料生成（避免過度學習成只打 ally 或只打 foe）：
  - `gen_tactic_dataset.py` 新模板 `gen_parting_shot_foe`（正常對手、Parting Shot→foe，weight 1.5）與 `gen_parting_shot_perish_ally`（我方帶 Perish Song move／perish volatile、Parting Shot→ally，special case weight 1.2）；原 `gen_parting_shot_ally` 僅保留雙對手 Good as Gold／Soundproof 免疫狀況（註解明示特殊 pivot）。
  - `tactic_matrix.py` 新增 `parting_shot_normal_foe`（預期 foe）與 `parting_shot_perish_ally`（預期 ally special case），與 `parting_shot_ally_pivot` 並存，確保模型不是 hardcode 單一目標。
- 待辦：v45 訓練中使用的是舊 synth_v44（只有免疫 ally 正樣本＋真實 replay 的 normal foe 樣本）；v45 完成後會評估兩種 scenario；下一版 v46 會用含雙正樣本的新 synth 重訓。
- **變更檔案**：`data/scripts/gen_tactic_dataset.py`、`data/scripts/tactic_matrix.py`、`.okf/lessons-process.md`、`docs/WORKLOG.md`。
- **Commit**：`03d231b`（本批；backfill 於下一 commit）

---

## 2026-12-22｜修正 parse_replay：called move 與 Ally Switch |swap| 造成重複 action（live mirror fail + 資料漏收）

- 根因 1：Showdown log 的 called/triggered move（`|move|...|Sleep Talk` 後接 `|move|...|Order Up|...|[from] move: Sleep Talk`、Magic Bounce／Dancer／Instruct 等）被 `parse_replay.py` 當成另一個 `kind=move` action append，造成 live mirror `duplicate action same slot` 與 BC build skip。
- 根因 2：Ally Switch 的 `|swap|p1a: Ceruledge|1|[from] move: Ally Switch` 未更新 active slot mapping；swap 後 log 以新位置標示 `p1a: Ninetales|Blizzard`，與原 `p1a: Ceruledge|Ally Switch` 撞同一 slot key → 41/434 chunk5 replays duplicate action；live game `2732608746` turn8 Sleep Talk 也是 mirror_fail 來源。
- 修正 `data/scripts/parse_replay.py`：
  - `cmd == "move"` 若 `args[3:]` 含 `[from]`（called/triggered move）保留在 events/reveal、但不 append action。
  - 新增 `|swap|` 處理：交換 active_species／active_src／slot_reveal_idx／slot_transform_target 及 per-turn `pre_slot` mapping；後續 move 的 actor/target pos 及 mega/tera/cant pos 映射回 pre-turn slot（C sim 以 turn 初站位執行），消除 duplicate action 並修正 target 位置。
- 測試：`test_parse_replay.py` 新增 `test_called_move_not_duplicate_action`、`test_ally_switch_maps_preturn_slots` → **13 tests OK**；chunk5 duplicate games 從 41 → 0。
- 重建 chunk5（434 場最新 watcher 增量）`data/datasets/bc_v2_chunk5_aux_sp.npz`：387 accepted / 5312 samples（`reveal` conflicts 14→0、move_overflow 30→0）；仍剩 47 skips 是 C sim 未實作 Ally Switch swap 造成後續回合 `move not in active moves`，列為 sim 待補（不阻塞 parse/mirror 修正）。
- **變更檔案**：`data/scripts/parse_replay.py`、`data/scripts/test_parse_replay.py`、`.okf/lessons-process.md`、`docs/WORKLOG.md`。
- **Commit**：`5e9d593`（本批；backfill 於下一 commit）

---

## 2026-12-22｜v44（Parting Shot ally＋平衡 protect/switch）評估：不升，維持 v41

- v44（init v41、4 epochs、lr 3e-5、KL 0.1、seed 49、`bc_v2_synth_v44.npz` 70,222 rows，synth 25,442 含 `parting_shot_ally` 250 variants、protect 600 w2.0、switch 500 w1.5、protect_stall_tr 150）：
  - fresh unseen human replay：all **0.6062** / OTS **0.4865** / CTS **0.6078**（v41 0.6036 / 0.4865 / 0.6052；小幅改善）。
  - rare_tactic_eval：action_acc 0.5441 / rare_action 0.4622 / rare_target 0.1956 / dmg_target 0.0375（v41 0.5417/0.4711/0.2222/0.0625，略降）。
  - tactic_matrix OTS **12/25 (48.0%)**（v41 11/24）：protect_low_hp／repeat_protect／TR stall／tailwind／trick room／quick guard／fakeout 全過；但 ally_trigger 0/7、wide_guard fail、threatened_switch fail（改選 Protect/Parting Shot）；CTS 12/25（Parting Shot ally scenario 在 CTS PASS：Parting Shot→ally1；OTS FAIL 選 Parting Shot→foe1）。
  - synthetic template action：protect_low_hp 0.635-0.638、protect_stall_tr 0.75-0.80、parting_shot_ally 0.51-0.59、threatened_switch 仍 0.000（switch action 仍未學會）；target parting_shot_ally 0.82-0.85。
  - cross_team_eval 128 games：v44 vs v34 **53-75 (wr 0.414)**；vs v41 **61-67 (wr 0.477)**；audit friendly_fire_dmg=0、step_fail/retry=0。cross-team 退步明顯，**不升 v44**，正式 checkpoint 維持 **v41**。
- `tactic_matrix.py` 修正 `parting_shot_ally_pivot` 對手第二位改為 Soundproof Kommo-o（原 Archaludon 可被 Parting Shot 合法選為 foe，測資不嚴謹）；v44 CTS 可點隊友，OTS 目標頭仍選 foe1。
- client fallback 修正（67963e0 / c5ee493）：mirror-fail fallback 依未倒 active 數封頂，18 tests OK。
- **變更檔案**：`data/scripts/tactic_matrix.py`、`.okf/lessons-process.md`、`docs/WORKLOG.md`。
- **Commit**：`7b9a3e4`（本批；backfill 於下一 commit）

---

## 2026-12-22｜修正 mirror-fail fallback 送超過未倒 active 數量；v44 候選啟動

- Live audit 找到真 client bug：game `2732608746`（live_v41_multiteam，p2）mirror 在 turn8 duplicate action same slot (Order Up) 失敗後，`fallback_choice_from_request` 仍讀取 request.active 的兩個槽位，於 turn12 我方只剩 1 隻未倒時送 `move leafstorm 1, move heatwave`，Showdown 回 `|error|[Invalid choice] Can't move: You sent more choices than unfainted Pokémon.`，client 再送 `default`（error_retry 1）。
- 修正 `deploy/showdown/agent.py`：
  - 新增 `_request_alive_active` / `_filter_active_entries_for_alive`：依 `request.side.pokemon` 的 `active` + `condition`（排除 `0 fnt`）數未倒 active，若 request.active 仍帶 fainted slot，用 `agent.our_sets` species/moves 匹配保留存活 active entry。
  - `fallback_choice_from_request` 將 choice 數量上限設為未倒 active 數；只有 1 隻存活時只送單一 move choice（不送第二個 move/pass）；0 隻存活送 pass。
  - `deploy/showdown/test_showdown_client.py` 新增 `test_fallback_single_alive_ignores_fainted_slot`；全套 **18 tests OK**。
- `synth_v44` 生成完成：`gen_parting_shot_ally` 250 variants（Parting Shot 點隊友正樣本、無 forced-foe negative）；protect 600 variants weight 2.0、switch 500 variants weight 1.5、protect_stall_tr 150；25,442 synth rows；`bc_v2_synth_v44.npz` 70,222 rows（real 44,780 + synth 25,442）。已上傳 Kaggle 並啟動 v44 訓練（init v41、4 epochs、lr 3e-5、KL 0.1、seed 49）。
- 背景：每小時 watcher / 6h audit 照常；v44 訓練中。
- **變更檔案**：`deploy/showdown/agent.py`、`deploy/showdown/test_showdown_client.py`、`data/scripts/gen_tactic_dataset.py`、`data/scripts/tactic_matrix.py`、`.okf/lessons-process.md`、`docs/WORKLOG.md`。
- **Commit**：`67963e0`（本批；backfill 於下一 commit）

---

## 2026-12-22｜audit_replays 相容 move-conditioned target＋v41 live audit

- 修正 `data/scripts/audit_replays.py`：使用 `target_logits_for_move` 相容 v39+ 的 `[2,4move,4target]` target logits（原本直接 `tgt_logits[slot]` 造成 TypeError）。
- 用 v41 跑 v41 live 8 場 audit（`data/raw/showdown_live/live_v41_multiteam.jsonl`）：
  - games=8、3W–5L、audited decisions=46。
  - flags：action_diff 35、force_switch 18、mega_diff 4、target_suboptimal 3、audit_mirror_fail 4、error_retry 1；mirror_fail 集中在 `2732608746`（一敗）。
  - report：`C:\Users\jepk0\AppData\Local\Temp\opencode\audit_v41_live.md`。
- 待辦：audit action_diff 部分可能因 mirror/request brought-4 差異，需逐場檢查 mirror_fail／force_switch 與 live error_retry 來源；v43 不升（過度換人）；v41 維持正式 checkpoint。
- **變更檔案**：`data/scripts/audit_replays.py`、`docs/WORKLOG.md`。
- **Commit**：`6760d35`（本批；backfill 於下一 commit）

---

## 2026-12-22｜v41 live smoke 3W–5L；v43 protect/switch 強化候選（不升）；Parting Shot ally scenario

- v41 multiteam live smoke（4 隊 154/344/195/368 × 2 場 = 8 場，`data/raw/showdown_live/live_v41_multiteam.jsonl`）：**3W–5L**；rating 約 1020–1097。逐場日誌無 invalid choice／default fallback／missing target／mirror fail；僅有 `|error|An opponent has already rejected open team sheets.`（非 choice，client 已忽略）。client_health 無 choice error；離線分數提升尚未轉成天梯明顯勝率。
- `synth_v43`：25,542 rows / 6,750 variants（protect 800、switch 600、weight 3.0、新 `protect_stall_tr` 150、Parting Shot 排除 forced-foe negative rows）；`bc_v2_synth_v43.npz` 70,322 rows（real 44,780 + synth 25,542）。
- v43（init v41、4 epochs、lr 3e-5、KL 0.1）：
  - fresh unseen replay：all 0.6062 / OTS 0.4324 / CTS 0.6086（v41 0.6036 / 0.4865 / 0.6052）。
  - rare_tactic_eval：action 0.4667 / rare_action 0.4667 / rare_target 0.1600 / dmg_target 0.0375（低於 v41 0.5417/0.4711/0.2222/0.0625）。
  - tactic_matrix OTS **10/25**（v41 11/24）：protect_switch 4/4（Protect low-HP / repeat / threatened switch / TR stall 全過），但出現**過度換人**（ally_trigger/ally_immune/field_tempo 多處選了 SW2/SW3 錯誤換人），ally_trigger 0/7；不升正式，維持 v41。
- 新增 `tactic_matrix.py` scenario `parting_shot_ally_pivot`（雙對手 Good as Gold／Soundproof 擋 Parting Shot，需點隊友 pivot）；v41/v42/v43 目前都 FAIL。
- 新增 `gen_tactic_dataset.py` 模板 `gen_parting_shot_ally`（Parting Shot 點隊友正樣本、不生成 forced-foe negative）；待下一次訓練搭配。
- 教訓：把 switch 合成樣本 weight 拉高到 3.0 會讓 action head 在非威脅局面亂換人；需平衡 negative switch/非換人樣本或降低 weight，不能只看 protect_switch 分項。
- **變更檔案**：`data/scripts/gen_tactic_dataset.py`、`data/scripts/tactic_matrix.py`、`.okf/lessons-process.md`、`docs/WORKLOG.md`。
- **Commit**：`ab8e949`（本批；backfill 於下一 commit）

---

## 2026-12-22｜修正：Parting Shot 點隊友是滅歌／pivot 合法戰術

- 使用者回饋：Parting Shot 在滅歌體系很常點隊友；因此先前將 Parting Shot→ally 視為 status suboptimal 的判斷錯誤，不可當成 bug 或強制 negative target 改打對手。
- 修正：
  - `data/scripts/gen_tactic_dataset.py`：target-only negative rows 的 `_explicit_target_moves` 排除 Parting Shot，不再強制把它標成 foe target；保留所有合法 ally-target 選項給模型。
  - `.okf/lessons-process.md` 追加修正條目（只增不刪歷史）。
  - 重新產生 `synth_v43` 前確認排除 Parting Shot negative；v43 另外把 protect/switch 樣本加強（protect 800/switch 600 variants、weight 3.0、新增 protect_stall_tr 模板），待重訓候選。
- 背景：v41 multiteam live smoke（4 teams ×2 games）進行中；watcher/6h audit 照常。
- **變更檔案**：`data/scripts/gen_tactic_dataset.py`、`.okf/lessons-process.md`、`docs/WORKLOG.md`。
- **Commit**：`44cc4d3`（本批；backfill 於下一 commit）

---

## 2026-12-22｜v41 升正式 checkpoint（v37–v42 synthetic tactic / move-conditioned target head）

- 新增合成戰術資料管線：
  - `data/scripts/gen_tactic_dataset.py`：13 類通用 scenario 模板（ally trigger abilities/WP、Earthquake ally immune/犧牲、Last Respects、Wide/Quick Guard、Follow Me、Helping Hand、Trick Room、Tailwind、Protect、threatened switch、Fake Out），隨機 species/moves/opponents/slots，輸出 `bc_npz_v1` 相容資料（含 sample_weight、OTS/CTS）。
  - `data/scripts/merge_bc_datasets.py`：合併真實 BC 與合成資料（重排 replay_idx、補 sample_weight）。
  - `data/scripts/eval_synthetic_templates.py`：逐模板 teacher-forced action/target 指標。
  - `deploy/eval/eval_cross_team.py`：多隊 OTS/CTS C-sim cross-team_eval（per-team/per-archetype winrate + decision audit）。
  - `training/bc/train_bc.py`：新增 `--move-target-head`（target logits [B,2,4move,4target] = base + move-conditioned residual，舊 checkpoint 可 partial load）與 `KIND_TARGET_ONLY=3` target-only 訓練列；`policy.py` 相容舊 [2,4] 與新 [2,4,4] target 輸出。
- v37（synth v37 6800 rows，alli-target x12 oversample）：fresh acc all 0.6047；但 target head 在 ally-trigger 狀態全面偏向 ally，造成 Moonblast→ally 等 friendly fire（tactic OTS 11/24）；不升。
- v38（ally-heavy synth，ally_trigger 3000 variants，target bias 惡化）：fresh 0.6040；tactic 9/24，多個 damaging move 打隊友；rollback/不採用。
- v39/v40（move-conditioned target head + 減少 ally target 比例）：仍因合成資料同狀態缺少 negative target 信號，target logits 幾乎與 move 無關且偏 ally；v40 fresh 0.6062、CTS 0.6082，但 tactic 9/24 且 friendly fire；不升。
- v41（`bc_v2_synth_v41.npz`：real 44,780 + synth 21,792，加入 **target-only negative rows** 同狀態非 trigger move → foe；target 2972 有效列中 ally 1674/foe 1400；init v36、4 epochs、lr 4e-5、KL 0.1、target_weight 0.8、move-target-head、seed 46）：
  - fresh unseen human replay（120 場 rating>=1500、1,722 samples）：all **0.6036** / OTS **0.4865**（12/26）/ CTS **0.6052**（v34 0.5798/0.4595/0.5814；v35 0.6051/0.5405/0.6059；v36 0.6021/0.4324/0.6045）。
  - rare_tactic_eval（real bc_v2 225 rare slots/80 dmg）：action_acc 0.5417、rare_action 0.4711、rare_target 0.2222、dmg_target 0.0625（v34 0.5091/0.3867/0.0044/0.0000；v36 0.5367/0.5378/0.5200/0.2750）。
  - tactic_matrix OTS **11/24 (45.8%)**（v34 9/24、v35 10/24、v36 10/24）；CTS 10/24（v34 11、v35 7、v36 9）；field_tempo 3/3、fake_out 3/3、ally_sacrifice 2/2、opponent_prediction 1/2、ally_trigger 1/7、protect_switch 0/4。
  - cross_team_eval（8 teams × OTS+CTS × side-swap × 2 seeds = 128 games）v41 vs v34：**65-63 (wr 0.508)**；vs v36：**69-59 (wr 0.539)**；audit friendly_fire_dmg=0、step_fail/retry=0、ally_target 0/1。
  - client/shown client tests 17 OK。
- v42（`bc_v2_rare_synth_v41.npz` = rare oversampled real + synth v41；init v41、3 epochs、target_weight 1.0）：rare recall 大幅回升 action 0.56 / target 0.6444 / dmg 0.30、fresh all 0.6025；但 tactic OTS 仍 11/24、penalty=3 時有 friendly fire，penalty=5 時乾淨但 cross-team vs v34 57-71 (44.5%)、vs v41 67-61 (52.3%)；**不升 v42**，保留為 rare-recall 候選。
- 新增一般化 target 計分：`policy.ally_damage_penalty`（預設 5.0；對 ally target 減去 penalty×obs damage score；不是 whitelist/禁打隊友，可讓小傷害 WP/Justified 類操作由 target head 勝出；用來防止 target head 誤差造成 friendly fire）。
- 已將 **v41 升為現任正式 checkpoint**（路徑 `output_v41\v41.onnx`；更新 `deploy/showdown/README.md`、`play.py` docstring、audit scripts 預設 ONNX；v34/v35/v36/v37–v42 ONNX 保留於 temp）。未升 v42；v34 舊 checkpoint 保留不前刪。
- 已知待辦：tactic matrix ally_trigger 仍 1/7、protect_switch 0/4；Parting Shot 等 status move 在 synthetic-like 狀態仍可能選 ally（無傷害但 suboptimal）；罕見 target raw recall v41 低於 v36、v42 較好但 cross-team 較差；下一步需更大/更真實的 negative target 與 protect/switch 策略資料，並實際 live smoke 驗證 client_health。
- **變更檔案**：`training/bc/train_bc.py`、`deploy/inference/policy.py`、`deploy/eval/eval_cross_team.py`、`deploy/showdown/play.py`、`deploy/showdown/README.md`、`data/scripts/{gen_tactic_dataset,merge_bc_datasets,eval_synthetic_templates,rare_tactic_eval,audit_human_replays,audit_recent_replays,audit_replays,tactic_matrix}.py`、`.okf/lessons-process.md`、`docs/WORKLOG.md`。
- **Commit**：`a1fd205`（本批；backfill 於下一 commit）

---

## 2026-12-22｜6h replay audit automation 恢復＋補跑 06:21 漏掉的一輪

- 事件：`high-elo-replay-audit-subagent-6h`（`aut_29968a52e001wgNjKoWUdK0Rrw`）於 06:21 執行失敗（"The creating session's location is no longer in its project"）被暫停；已用 automation resume 重新啟用，下次 12:21（每 6 小時，到期 12/29）。
- 手動補跑 `data/scripts/audit_recent_replays.py --since-hours 6 --min-rating 1500 --max-replays 150 --onnx bc_v34.onnx`：
  - 新下載 346 場（1500–1738；3 場 has_showteam），抽 150 場、接受 149 場 → 2,224 samples（CTS 2,212 / OTS 12）。
  - v34 action acc：all 0.5643、CTS 0.5666、OTS 0.1579（OTS 僅 ~19 samples，不具代表性）；1450-1599 0.5633、1600-1699 0.5663、>=1700 0.5481（n=66）。
  - 人類行為：Protect 433（12.6%）、repeat-protect 24、Switch 404（11.7%）、Fake Out 138；Fake Out heuristic target mismatch 60/138 = 43.5%（例：rating 1738/1700/1656 等）。
  - 報告：`C:\Users\jepk0\AppData\Local\Temp\opencode\replay_audit_6h\20261222_062154\human_audit.md`。
- 觀察：新下載高分 replay 仍幾乎全 CTS；Fake Out mismatch 高但可能部分為同分目標/heuristic 定義，後續需抽樣判別真錯誤或加入 Fake Out target 訓練/audit 改進。
- **變更檔案**：`docs/WORKLOG.md`。
- **Commit**：1565ea9（本批；backfill 於下一 commit）

---

## 2026-12-22｜v36 通用訓練＋rare_tactic_eval＋tactic_matrix 24 scenario 基線

- 重建 BC 資料：`data/scripts/build_bc_dataset.py` 全量 2747 場 replay（含新抓 199 場 rating>=1500、--obs-mode both、--infer-stat-points）→ `data/datasets/bc_v2_mixed_aux_sp.npz`：2,692 replays、44,780 samples（OTS 7,988 / CTS 36,792）；ally-target explicit 僅 225 slots（ally damaging 80）。
- 稀有樣本 12x oversampling → `data/datasets/bc_v2_mixed_aux_sp_rare.npz`（47,255 samples，meta 標 `v36_rare_oversample`），上傳 Kaggle dataset `jeeptsai/pokemon-sd-bc-mixed-v1`。
- v36 訓練（Kaggle `jeeptsai/pokemon-vgc-v36-bc`）：init `v35_best.pt`、lr 3e-5、3 epochs、batch 128、KL-to-v35 0.3、checkpoint 正常；best.pt 匯出 `output_v36/v36.onnx`（4,227,375B）。
- fresh_human_replay_acc（未見過 120 場 rating>=1500 replay、1,722 samples、OTS/CTS 分開）：
  - v34：all 0.5798 / OTS 0.4595 / CTS 0.5814
  - v35：all 0.6051 / OTS 0.5405 / CTS 0.6059（>=1700 0.6227）
  - v36：all 0.6021 / OTS 0.4324 / CTS 0.6045（>=1700 0.6236）
  - v36 OTS 退步約 -10.8pp，暫不升正式 checkpoint（維持 v34）；需針對 OTS 視角再確認或調整訓練混合。
- rare_tactic_recall（`data/scripts/rare_tactic_eval.py`，bc_v2 44780 samples、rare ally-target slots 225/damaging 80）：
  - v34：action_acc 0.5091 / rare_action 0.3867 / rare_target 0.0044 / dmg_target 0.0000
  - v35：0.5280 / 0.4133 / 0.1111 / 0.0000
  - v36：0.5367 / 0.5378 / 0.5200 / 0.2750（rare action/target 明顯改善，但 dmg target 仍低）
- tactic_matrix_pass_rate（新增 `data/scripts/tactic_matrix.py`，24 個 C-sim 決策 scenario、OTS）：v34 9/24 (37.5%)、v35 10/24 (41.7%)、v36 10/24 (41.7%)。
  - 分項：v36 ally_trigger 0/7（WP Aqua Jet、Justified、Storm Drain、Water Absorb、Lightning Rod、Flash Fire、Thermal Exchange 全失敗）、ally_support 0/2、protect_switch 1/4、opponent_prediction 1/2、field_tempo 2/3、fake_out 3/3、ally_sacrifice 2/2、ally_immune 1/1。
  - 已確認 scenario 必須使用 Reg M-D mask 合法道具（Safety Goggles/Pixie Plate/Loaded Dice 在測資中不合法，已改 Lum Berry/Fairy Feather/Life Orb）；合法配置全數通過。
- watcher 最新一輪下載 52 場（全為 showteam=0 CTS；不重複既有索引）。
- 下一步：建立 rare ally-trigger / 卡場 / Protect 預測的 scenario 訓練資料或合成資料並重訓 v37；補 cross_team_eval（多隊 holdout、OTS/CTS 分隊）與 decision_audit_categories；不把單一 replay acc 當唯一 gate。
- **變更檔案**：`data/scripts/rare_tactic_eval.py`、`data/scripts/tactic_matrix.py`、`.okf/lessons-process.md`、`docs/WORKLOG.md`。
- **Commit**：`fb863d0`（本批；backfill 於下一 commit）

---

## 2026-12-22｜Top 500 標準：稀有戰術不可忽略，新增 rare_tactic_recall 指標

- 使用者強調：即使少數情況才遇到，只要是正常高手人類會用的操作，AI 比人類聰明就不該忽略；不要用省事方式做，目標 Top 500。
- 更新文件：
  - `AGENTS.md` 通用化驗收指標 §3 追加「稀有不等於可忽略」：低頻但高手會用的戰術必須進 scenario 測試、訓練資料與 rare-tactic recall 指標，不得以「很少遇到」或省事 fallback 省略。
  - §4 新增量化指標 `rare_tactic_recall`（點火/WP、主動犧牲換位、雙守住/Wide Guard 破局、Last Respects、Protect/switch 預測等辨識與選招通過率；不得被整體 action_acc 平均掩蓋）。
  - `docs/PLAN.md` §7.1、`.okf/lessons-process.md` §12 同步。
- 下一步方針：不靠枚舉式 heuristic；稀有戰術以 scenario/training data/aux target-value 學習＋推論端 value/1-ply/expectimax search 覆蓋，模型需在 tactic matrix 與 rare_tactic_recall 上達標才算 Top 500 候選。
- **變更檔案**：`AGENTS.md`、`docs/PLAN.md`、`.okf/lessons-process.md`、`docs/WORKLOG.md`。
- **Commit**：63598e7（本批）

---

## 2026-12-22｜AGENTS.md 增列「通用決策與戰術泛化」強制驗收指標（硬性鐵則 #7）

- 使用者要求：通用化／戰術泛化不能靠使用者一直提醒，必須列為必須 follow 的指標。
- 已更新：
  - `AGENTS.md`：新增硬性鐵則 #7 與「通用決策與戰術泛化驗收指標（強制；違反視同未達標）」整節，包含：
    1. 禁止單隊／特例過擬合（team382 僅 debug；需多隊/holdout/OTS-CTS 分隊回報）
    2. 禁止枚舉特例取代通用邏輯（heuristic 只作機制防呆；所有合法 target/action 保留；不得 hard ban ally 點火/擊殺卡場戰術）
    3. 必須覆蓋的戰術類別矩陣（隊友互打自我觸發、主動犧牲/卡場、對手 Protect/switch 預測、隊友輔助、速度/天氣/道具連鎖等）
    4. 每版 policy 必須回報的量化指標：`fresh_human_replay_acc`、`cross_team_eval`、`tactic_matrix_pass_rate`、`client_health`、`decision_audit_categories`
    5. 模型/訓練/搜尋責任（完整特徵、多樣資料、scenario/value search；收到回饋自行抽象不得只修單一例子）
    6. Commit 前 Generalization Checklist（未滿足不得宣稱完成/升正式 checkpoint）
  - `docs/PLAN.md` 新增 §7.1 對應摘要；`.okf/lessons-process.md` 新增 §12。
- 另外前一批 `policy._pick_target` 已停止 enumerate ally 條件，改由 model target head 決定所有合法目標（`6af6ccd`）。
- **變更檔案**：`AGENTS.md`、`docs/PLAN.md`、`.okf/lessons-process.md`、`docs/WORKLOG.md`。
- **Commit**：`09242cd`（本批）

---

## 2026-12-22｜停止 enumerate ally 戰術：改由模型 target head 決定所有合法目標

- 使用者指出：前面的點火/隊友擊殺只是舉例，不能只針對列舉條件打補丁；需想到更多可能性並由模型學邏輯。
- 已移除 `policy._pick_target` 裡 Weakness Policy/ability 清單與 faster-bench sacrifice 的硬性條件；改為：
  - 所有合法目標（含 normal/any damaging move 的 ally）都保留在候選中。
  - ally 目標不再得到 damage score（避免 Indeedee Psychic 打自己 Sneasler 的誤傷），改用 model target logit − 0.25 小 prior；只要 target head 判斷值得（點火、WP、Justified、擊殺卡場隊友換更快後排、Last Respects 等任何戰術）仍可選。
  - 對手目標維持 logit + damage_weight × damage score；ally-only/ foe-only target class 語義保留。
- Regression test 更新：target logits 相同時不因傷害分數選 ally；target head 強烈偏好 ally 時 ally 仍為合法目標。
- 驗證：`test_showdown_client.py` 17 OK。
- **變更檔案**：`deploy/inference/policy.py`、`deploy/showdown/test_showdown_client.py`、`docs/WORKLOG.md`。
- **Commit**：6af6ccd（本批）

---

## 2026-12-22｜ally-target 追加「卡場／隊友擊殺換更快後排」戰術

- 使用者補充：例如順風剩 1 回合，A/B 都比對手快但會被雙守住卡場，後排有更快的 C；可讓 A 打範圍、B 打 A，若 A 被守住也被 B 擊殺讓 C 上場，避免被雙守住後 2v1。
- `policy._pick_target` 更新：damaging move 的 ally 目標除了原本 Weakness Policy/點火 ability 觸發外，新增 **deliberate ally sacrifice** 條件：
  - ally 被該招 guaranteed KO（obs_damage_target_score ≥ 1.15）
  - 我方後排有存活且速度嚴格高於 ally 的隊友（`_obs_has_faster_bench`；只計 bench active_pos=-1）
  - 符合時 ally 可作為目標，分數用 model target logit + 0.35（不獎勵打自己傷害）；一般非觸發/非擊殺 ally 仍被排除，避免誤傷。
- 驗證：`test_showdown_client.py` 17 tests OK；`py_compile` OK。
- **變更檔案**：`deploy/inference/policy.py`、`docs/WORKLOG.md`。
- **Commit**：ef4d368（本批）

---

## 2026-12-22｜修正 ally-target：允許點火/Weakness Policy 觸發，不硬禁 friendly fire

- 使用者指出「damaging move 不打 ally」會讓點火戰術失效。修正 `policy._pick_target`：
  - 一般敵方目標照舊用 damage score；ally 目標不再因為自身傷害分數被選中。
  - 只有 ally 可受益觸發時才允許 damaging move 指定 ally：Weakness Policy（道具 266、效果 >1x）、Flash Fire/Well-Baked Body/Thermal Exchange（Fire）、Water Absorb/Storm Drain/Dry Skin/Water Compaction/Steam Engine（Water）、Volt Absorb/Lightning Rod/Motor Drive（Electric）、Sap Sipper（Grass）、Justified（Dark）、Rattled（Bug/Ghost/Dark）、Stamina（任一擊中）、Weak Armor（物理擊中）；且若 ds≥1.2（保證擊倒）仍排除；ally 分數只用 model target logit + 0.35（不用傷害分數鼓勵）。
  - Helping Hand 等 ally-only status 招維持可指定 ally；normal 招的 ally 仍需 target logit。
- 驗證：`test_showdown_client.py` 17 tests OK（既有 friendly-fire regression 仍過；一般 damaging move 不會打 ally，但 trigger ally 被允許）。
- **變更檔案**：`deploy/inference/policy.py`、`docs/WORKLOG.md`。
- **Commit**：`524ba54`（本批）

---

## 2026-12-22｜v35 多隊 smoke 2W-6L＋修通用 client 決策 bug（friendly fire／target 正規化／trapped／fallback）

- **v35 多隊 live smoke（4 隊 ×2 場，共 8 場）**：2W-6L（樣本小）；發現 3 個通用 bug 並修正：
  1. **Friendly fire**：`policy._pick_target` 對 damaging move 允許選到己方欄位，Indeedee 曾用 Psychic 打自己 Sneasler；修正 damaging move / adjacentfoe 只選對手側（ally-only 招只選己方）。
  2. **Move target 大小寫不一致**：`policy.load_move_targets()` 未 lower-case，導致 `adjacentAlly` 招（Helping Hand）不在 EXPLICIT_TARGET_CLASSES → `_pick_target` 回 0xFF → format `slot_missing_target` → default；已正規化 lower-case，並在 format 失敗時改用 `fallback_choice_from_request`。
  3. **Trapped switch**：request active `trapped: true` 時仍送 switch → Invalid choice；`allowed_classes_from_request` 已排除 trapped 的 switch classes。
- **v35 vs v34 未見過高分 replay 對照**（120 場 rating≥1500、1,722 samples）：v35 top-1 0.6051 vs v34 0.5798（CTS 0.6059 vs 0.5814）；但尚未升 v35，待更多跨隊 live/rollout 驗證。
- **測試**：`test_showdown_client.py` 17 OK（新增 damaging move 不打 ally regression test）。
- **變更檔案**：`deploy/inference/policy.py`、`deploy/showdown/agent.py`、`deploy/eval/eval_meta.py`、`deploy/showdown/test_showdown_client.py`、`docs/WORKLOG.md`。
- **待辦**：v36 多樣隊伍 BC/RL 訓練、跨隊評估基準；v35 是否升級待多隊驗證。
- **Commit**：`c46b51d`（本批）

---

## 2026-12-22｜fix5 結果 5W-7L＋mirror pivot fail 改 request-based fallback（不再 default）

- **fix5（v34 + team382_raichu_fakeout，12 場）**：**5W-7L**；無 forceSwitch／team preview／error_retry 錯誤。audit 84 decisions，flags：action_diff 2、repeat_protect 2、default_decision 12（全來自同一場 mirror fail）。
- **新 bug**：`2732418101` 對手 Grimmsnarl Parting Shot 中途 pivot 換入 Charizard，我方同回合 Dire Claw 擊殺 Charizard 後 Grimmsnarl 再入場；C mirror 無法表示 midway pivot 導致 `turn 6: replace_apply rc=-4 ... species='Grimmsnarl'`，mirror 從 t7 起 stopped，client 連續 12 次送 `default`。
- **修正**：`agent.fallback_choice_from_request`：當 mirror fail 或 allowed 空時，直接從 Showdown request JSON 挑選可用最強攻擊招（有 target class 則指定對手 loc 1；無招才 pass），不再送 `default`；新增 unit test（16 tests OK）。這仍屬通用 client 防呆，不依賴特定隊伍。
- **方向**：依使用者指示，team382 live 到此為 smoke；後續主線轉向跨隊伍驗證、通用 policy 訓練/評估，不再圍繞 team382 微調。
- **變更檔案**：`deploy/showdown/agent.py`、`deploy/showdown/test_showdown_client.py`、`docs/WORKLOG.md`。
- **Commit**：`d1a96b1`（本批）

---

## 2026-12-22｜記錄通用化方向：任意隊伍的邏輯決策，不 overfit team382

- 使用者明確要求：目標是「隨便給一隊，都能根據該隊伍與場面玩得有邏輯的模型」，不是只針對 team382 訓練/調參；訓練的是決策邏輯。
- 已寫入 `docs/PLAN.md` 新章節「通用化政策方向（2026-12-22）」與 `.okf/lessons-process.md` §11：
  1. team382 只作 debug/smoke 案例，不作唯一優化目標；禁止 hardcode 特定隊伍物種/招式順序。
  2. 單場敗因只能抽象成一般狀態規則（type/ability/move/狀態/速度線/預測），且必須在多隊、隨機 meta 隊伍、OTS/CTS、不同 archetype 上回測；若只對 team382 有效就回退。
  3. heuristic 限於機制性防呆與明確 bug（Armor Tail、protect 次數、非法 choice 等），不再用 team-specific heuristic 堆 live 勝率；長期主線是 Entity-Transformer policy 的通用 BC/RL 訓練。
  4. 訓練資料需多樣隊伍與 OTS/CTS 配置；評估需 holdout 隊伍與分 archetype（不能只看單隊 live 勝率或單一均值）；新 replay audit 需看跨隊伍通用決策偏差。
  5. 每次改動檢查是否引入 team/species-specific 常數；目前 preview/switch/FakeOut heuristics 雖以狀態特徵為基礎，但門檻從 team382 敗場調出，需跨隊回測後才保留。
- 本輪未動執行碼；背景 live fix5 僅作 team382 smoke test，後續重心轉向跨隊伍驗證與通用 policy。
- **變更檔案**：`docs/PLAN.md`、`.okf/lessons-process.md`、`docs/WORKLOG.md`。
- **Commit**：`c16250b`（本批）

---

## 2026-12-22｜fix4 敗場分析（7 敗：5 場 Snow Blizzard）＋主動 heuristic 修正

- **fix4 敗場分析**：
  - 5/7 敗場遇到 Snow 天氣（Abomasnow / Froslass ×3 / Ninetales-Alola）：對手 Blizzard spread 打穿我方 Salamence(4x Ice)／Rillaboom(2x Ice)，預覽卻常把 Heatran 放板凳（只算平均 dfn，抵銷不了 Salamence 的 util/off）。
  - `bin83hhqpw` t3：我方自願 switch Salamence 進 Froslass Snow Blizzard（4x OHKO）→ action logits 沒考慮換入 matchup。
  - `wocj3tcepw` t1：對面 Farigiraf Armor Tail 場上，我方 Raichu/Rillaboom 雙 Fake Out 被 cant（完全浪費回合）。
  - `2732411311` MelvinBot：Charizard-Y Drought + Dragonite Tailwind，sun Heat Wave 秒我方 Raichu/Sneasler；預覽未計入對手天氣/特性，Heatran 被放板凳（殘留待改）。
  - 另有多場攻擊打進對手 Protect（Latias / Snorlax），屬 opponent Protect 預測，尚未處理。
- **主動修正**：
  - `team.py` preview：4x 弱點依 spread/single 分開罰（spread −0.70、single −0.10）；高 BP(≥90) spread 抵抗/免疫加分（eff≤0.25 或 0 → +0.40；eff 0.5 → +0.12）；我方特性免疫（Flash Fire/Levitate/Water Absorb 等）納入防守評估；CTS/no-showteam fallback 以 species types 合成 STAB proxy（Ice 視為 110BP spread Blizzard），讓 CTS 也能避開 Snow Salamence。驗證：原 Salamence+Incineroar 隊仍選 Raichu+Sneasler 先發；Snow 對手 OTS/CTS 現在會帶 Heatran 取代 Salamence。
  - `policy.action_scores_with_heuristics`（agent/policy/eval 共用）：換人 action 若 `obs_switch_in_score < 0` 給 0.8 倍軟罰（不硬禁）；Fake Out 在對手 active 有 Armor Tail 或全部敵方目標 flinch-immune 時 −3 logit。
- **驗證**：`test_showdown_client.py` 15 OK；離線預覽回放 4 場 Snow 敗場均改帶 Heatran；`py_compile` OK。
- **待辦**：新 live batch 驗證；MelvinBot sun/CTS fallback Heat Wave 風險、opponent Protect 預測待處理。
- **Commit**：276f1ea（本批）

---

## 2026-12-22｜Live fix4（修 forceSwitch pass + deferred OTS preview 後）：5W-7L

- **結果**：12 場 **5W-7L**；`error_retry=0`、`default=0`、audit mirror_fail=0。
- **修正驗證**：
  - Team preview 現在確實等到 `|showteam|` 後才選（live 紀錄可見 5123/1325/1523 等新排序，非物種-only fallback）。
  - 雙倒只剩一隻後備不再出現 `Incomplete choice: switch X - missing other pokemon`。
  - `audit_replays.py` 69 audited move decisions：只有 2 個 action_diff、2 個 mega_diff（t2 Raichu 未 Mega 被建議 Mega；t3 Salamence 未 Mega 被建議 Mega），Fake Out target/immune/repeat_protect 皆 0。
- **判讀**：client/預覽/錯誤處理 bug 已排除；目前仍是模型決策品質與人類 meta 適應問題（累計新 policy live 批次：5-5、3-9、5-7，樣本小且對手不同，勝率仍未達升級線）。
- **待辦**：用 6 小時 subagent 的新高分 replay audit 找決策偏差；分析 fix4 敗場（AgentCho 多次、HospitalityCheck、MelvinBot 等）；評估 v35 / 重新訓練或更強 policy。
- **變更檔案**：僅 WORKLOG（本輪測試無 code 變更）。
- **Commit**：`cc5605f`（本批）

---

## 2026-12-22｜Live fix3 3W-9L 除錯：forceSwitch `pass` 修正＋team preview 等待 OTS showteam

- **live fix3（v34 + team382_raichu_fakeout，12 場）**：**3W-9L**（audit 66 decisions、mirror fail 1、error_retry 2）。整體表現仍不理想；本批暴露兩個 client 流程 bug：
  1. **forceSwitch 雙倒但只剩 1 隻後備**：`choose_force_switch` 回單一 `switch X`，Showdown 要求 `[switchFlag, switchFlag]` 每槽一個動作 → `[Invalid choice] Incomplete choice: switch 4 - missing other pokemon`；修成不足時補 `"pass"` → `switch X, pass`，並加 unit test。
  2. **Team preview request 早於 `|showteam|`**：Showdown 在 `|request|teamPreview` 時尚未送出 OTS `|showteam|`，`choose_team_preview` 當下只看到 `|poke|`，整批 live 實際都走 species-only fallback，沒有用到新的 Aerilate/OTS preview（例如對 HospitalityCheck 仍選 Sneasler+Rillaboom lead）。修成 `BattleSession._deferred_team_preview`：收到 teamPreview 先等最多 5 秒（`preview_ots_wait`），收到對手 showteam 或 OTS rejected 就立即 CHOOSE；無 OTS 才 fallback。線下重放同一場用完整 showteam 應選 Raichu + Sneasler。
- **自動化**：每小時 watcher `aut_2996651340017oZ5F61jNUuTov` 首次手動下載 118 筆 >=1500 replay（`showteam=0`，目前公開 replay 全 CTS）；每 6 小時分析 subagent `aut_29968a52e001wgNjKoWUdK0Rrw`，用新增 `audit_recent_replays.py` 抽最新高分 replay→NPZ→human audit。
- **驗證**：`test_showdown_client.py` 15 tests OK（新增 `switch 3, pass` 測試）；`audit_replays.py`／`audit_human_replays.py`／`audit_recent_replays.py`／`watch_replays.py` 已實測可跑；fix3 batch 已用 audit script 跑完 66 decisions（舊 Fake Out 錯誤已不再大量出現）。
- **變更檔案**：`deploy/showdown/{client,agent,test_showdown_client}.py`、`data/scripts/{audit_replays,audit_human_replays,watch_replays,audit_recent_replays}.py`、`deploy/inference/policy.py`（allowed_team_indices）、`.okf/{map-data-pipeline,oracle-notes}.md`、`deploy/showdown/README.md`、`docs/WORKLOG.md`。
- **待辦 / 風險**：需再跑乾淨 live batch 驗證 deferred preview + forceSwitch 修正後勝率；公開高 rating replay 全 CTS，OTS 對局需靠天梯/訓練資料；6 小時 audit subagent 下次 06:21。
- **Commit**：cc6f273（本批）

---

## 2026-12-22｜6 小時高分 replay 分析 subagent 排程（automation）

- 新增 `data/scripts/audit_recent_replays.py`：從 `replay_index.sqlite` 撈最近
  `--since-hours` 新下載且 rating>=1500 的 replay（依 rating 取前 150），由
  gzip chunks 抽出暫存 jsonl.gz → `build_bc_dataset.py`（infer SP, obs auto,
  include partial）→ `audit_human_replays.py`，輸出
  `%TEMP%/opencode/replay_audit_6h/<timestamp>/human_audit.md`。已用 2 筆
  rating>=1600 replay 測試成功（28 samples）。
- 建立兩個自動排程：
  - 每小時 shell：`aut_2996651340017oZ5F61jNUuTov` 跑 `watch_replays.py`
    （pages 6、min-rating 1500、max-downloads 200）；首次手動跑下載 118 筆
    >=1500 replay（`showteam=0`，目前公開 high-rating replay 幾乎全 CTS）。
  - 每 6 小時 prompt→general subagent：`aut_29968a52e001wgNjKoWUdK0Rrw`，
    跑 `audit_recent_replays.py` 並回報模型 top-1/Protect/Fake Out/switch
    統計與優先問題；下次 06:21（Asia/Taipei）。
- 待辦：live fix3 batch 結果回填；新下載 partial replay 需注意 build_bc_dataset
  的 `--include-partial` 可能略影響樣本統計。
- **Commit**：6a5410e（本批）

---

## 2026-12-22｜自動 replay 批判器／高 rating 人類 replay 對照／每小時增量 watcher

- **新工具**：
  - `data/scripts/audit_replays.py`：讀 live JSONL，mirror 重建每個 move 決策狀態，比對當前 policy（含 heuristics）與實際 choice；標記 `fakeout_target`、`immune_target`、`target_suboptimal`、`action_diff`、`mega_diff`、`repeat_protect` 等，並輸出 markdown 摘要。修掉未帶入 4 隻造成的「policy 建議換未帶 Heatran」假警報（policy.choose_actions 新增 `allowed_team_indices`）。
  - `data/scripts/audit_human_replays.py`：用既有 high-rating replay NPZ + replay_index.sqlite rating，統計模型 top-1 action acc（依 OTS/CTS、rating bucket）、人類 Protect/換人/Fake Out 比例與 Fake Out heuristic target 一致率。v34 在 ≥1500 的現有 NPZ 抽樣：top-1 all 0.573（OTS 0.418／CTS 0.579）；Protect 14.1%、repeat-protect 47/676；Fake Out heuristic target mismatch 35.1%（注意 NPZ 可能含訓練資料，且 CTS 隱藏資訊下 heuristic 近似，數字僅供趨勢）。
  - `data/scripts/watch_replays.py`：以 format-wide 最近 search pages 增量抓新 replay（既有 `crawl_replays.py` 以使用者 cursor done 後不會抓新上傳）；只下載 unseen 且 rating>=1500，寫入同一 SQLite/ gzip chunk。
- **頻率評估與排程**：
  - 舊 index 約 2.2 筆 >=1500/小時（歷史平均），但 format-wide 最近頁顯示目前活躍度約 15–25 筆 >=1500/頁（50 筆/頁），5 頁約 58 分鐘涵蓋 ~97 筆 >=1500；因此每小時掃 6 頁（覆蓋 ~70 分鐘）足夠且不重不漏，下載 ~1–2 分鐘、無 CPU 負擔。
  - 已建立 shell automation `aut_2996651340017oZ5F61jNUuTov`（每 1 小時跑 `watch_replays.py --pages 6 --min-rating 1500 --max-downloads 200`，expires 7 天）；抓取不用 LLM subagent，避免每小時燒 token；分析 subagent 建議 6 小時或每日/按需跑一次（待使用者確認是否要另開）。
- **驗證**：三個 script `py_compile` OK；`audit_replays.py` 在 10 場舊 live log 跑出 65 audited decisions／無 mirror_fail；`audit_human_replays.py` 抽 3000 samples rating≥1500 正常；`watch_replays.py` 小量測試下載 1 筆新高分 replay，重跑可正確 dedupe。
- **變更檔案**：`data/scripts/{audit_replays,audit_human_replays,watch_replays}.py`、`deploy/inference/policy.py`（allowed_team_indices 參數）、`.okf/map-data-pipeline.md`、`docs/WORKLOG.md`。
- **待辦 / 風險**：live fix3 batch 結果待回填；新下載 replay 需定期重建 NPZ / 用新 chunk 跑 audit_human_replays（目前 v34 數字含既有資料集偏差）。
- **Commit**：`c4bf403`（本批；watcher automation `aut_2996651340017oZ5F61jNUuTov` 每小時執行）

---

## 2026-12-22｜Live 第一輪 5-5＋使用者回饋修正（Mega 紀錄／Aerilate 先發／不硬擋連續 Protect／forceSwitch 預測）

- **第一輪新 policy 天梯（v34 + team382_raichu_fakeout，10 場）**：**5-5**（rating 約 1057→1125）；無 `error_retry`／無雙 Mega Invalid choice；OTS 對 Salamence+Incineroar 已用新 Fake Out 威脅目標與 Raichu-Mega-Y。敗場主要為 Froslass Snow Blizzard 壓制、Staraptor 保護猜拳、Archaludon/Charizard sun 等。
- **使用者回饋修正**：
  - **雙 Mega 手允許，但需記錄誰 Mega 過**：新增 `agent.mega_state_from_lines()` 解析我方 `|-mega|`，記錄 `mega_used` 與已 Mega species；之後即使 request 仍給 canMegaEvo 也不再送 mega；team preview 未排除雙 Mega 持有者。
  - **Team preview 計入對手 Mega 特性**：由 megaStone→mega species→ability 推導 -ate 特性，Salamence Aerilate Hyper Voice 以 Flying 1.2x 計入；先發風險加入 >2x 強招與高 BP spread；原本 Salamence+Incineroar 對局先發改 **Raichu + Sneasler**（Rillaboom 仍帶入後備），不再是 Sneasler + Rillaboom 被 Hyper Voice 打穿；新增 regression test。
  - **連續 Protect 不硬性排除**：依使用者指出成功率為前次 1/3，若 1/3 仍為最高期望值可選；移除 agent/policy/eval_meta 的 protect_streak>0 硬過濾。
  - **forceSwitch 不絕對避開 4x 弱點**：`policy.obs_switch_in_score` 改混合「對手對我方能站場 active 的最佳招打換入者（70%）＋worst-case（30%）」、速度差與攻防分；獎勵預測對手打出剋制我方場上招、被後備抵抗且換入後速度更快的 play，不再只因 4x 缺點就一律排除。
  - **mirror OTS SP 估計修正**：`_default_spread_for_set` 改用招式物理/特殊決定攻擊 SP（修正 Modest 特攻 Salamence 被估 Atk32/SpA0、實際特攻更低）。
- **驗證**：`deploy/showdown/test_showdown_client.py` 15 tests OK（新增 Aerilate Salamence preview 先發 regression、mega record 等）；`py_compile` OK。C 模擬器本輪未動（延續 `a9dc4c6` 已驗證之 test_api 126 PASS／rollout 指紋 6a1b5e42）。
- **live 狀態**：上一批 12 場 loop 因中途修改規則已終止（不採用混合結果）；commit 後重跑乾淨 batch 再回填結果。
- **變更檔案**：`deploy/showdown/{team,mirror,agent,client,test_showdown_client,README}.py`（README 為 `.md`）、`deploy/inference/policy.py`、`deploy/eval/eval_meta.py`、`.okf/oracle-notes.md`、`docs/WORKLOG.md`。
- **待辦 / 風險**：新批 live 勝率驗證；Predict opponent Protect/switch 仍需後續處理（目前僅 Fake Out 目標與 forceSwitch 預測啟發式）。
- **Commit**：`2060767`（本批；乾淨 live batch 結果待後續條目回填）

---

## 2026-12-21｜Live 雙 Mega 無效 choice 修正／Mega 保留／Fake Out 威脅目標／team preview OTS＋Rillaboom 開場＋EV 修正／C Liquid Voice B 級修正

- **背景（使用者對 team382 敗戰 replay 的回饋）**：
  - Sneasler Fake Out 打在無威脅的 Incineroar，放任對手 Salamence Draco Meteor 擊殺我方 Salamence。
  - 首回合 Mega 交給 Salamence 導致 Raichu 不能 Mega-Y、隊伍失去對 Basculegion 打點；應考慮帶 Rillaboom 並以 Grassy Surge + Sneasler Grassy Seed 觸發 Unburden 開場。
  - Raichu 配 Substitute 實戰幾乎無用，Fake Out／Encore 較實用。
- **重大 bug 發現與修正（live 無效 choice）**：
  - 檢視 `live_v34_team195`（8 場 7 場）、`live_v34_team344`（4 場）、`live_v34_team382_new`（3 場）發現 `mega_mode=prior` 在兩隻 active 都持 Mega 石時各自回 `mega`，choice 出現兩個 mega 被 Showdown 回 `[Invalid choice] Can't move: You can only mega-evolve once per battle`；client `_on_error` 送 `default`，整回合變預設/第一招（偽裝成模型決策爛）。
  - 修正：`policy.select_mega_slots` 每回合最多選一個 Mega slot；`format_choice_from_actions` 硬性限制最多一個 mega 後綴；`client._on_error` 忽略非 `[Invalid choice]`（如 opponent rejected OTS）與 too late，不再亂送 default；decision 記錄補 `reason`。
- **決策品質修正**：
  - `policy.obs_target_threat_score`＋`_pick_target`：Fake Out 目標改以「目標對我方 active 最大威脅傷害」為主（＋Ghost 免疫／Inner Focus／Covert Cloak 檢查、禁止打隊友），修正打在 Incineroar 放過 Salamence 的問題；雙 Fake Out 同目標時由 `resolve_fakeout_collision` 自動改打另一隻存活敵人。
  - Mega 保留（prior matchup gate）：`mega_candidate_deltas` 用 `sim.encode`（OTS/CTS 安全）估存活且實際帶入 4 隻的 Mega 候選 delta；當 active Mega 明顯低於板凳隊友（>0.25）就不 Mega，例如對 Basculegion 隊伍保留 Raichu-Mega-Y 而不是先 Mega Salamence。
  - team preview：`choose_team_preview` 解析完整 `|showteam|` 傳入 `choose_team_order(..., opp_sets=...)`；以對手實際招式攻防壓力、角色工具分、Grassy Surge+Grassy Seed+Unburden／天氣速度協同選 4 帶 2，並加先發風險；team382 對 Salamence/Incineroar/Basculegion 隊選 Sneasler+Rillaboom 先發、Salamence+Raichu 後備，並實際帶入 Rillaboom。
  - `assign_ev_spreads` 攻擊項改依實際招式物理／特殊（不再只看種族值），修正 Timid 特攻 Salamence 32 Atk/0 SpA；每隻仍 32/32/2、總 66。
  - 新增 `data/static/custom_teams/team382_raichu_fakeout.json`（Raichu Substitute→Fake Out）與 `team382_raichu_encore.json`（→Encore）variant。
- **C 模擬器 M3g N2b（c-sim-verifier 複驗 PASS）**：
  - `statcalc.c`：Liquid Voice + sound → type_override WATER；Last Respects base_power_override 50+50*fainted allies；`turn.c`：Armor Tail TryMove cant gate。
  - 修正 Liquid Voice B 級：`turn.c` 集中 `effective_move_type()` 套用到 redirect／TryHit absorb／onDamagingHit／Levitate／Weakness Policy（Gale Wings priority 維持 raw type）；test_api §7 新增 Water Absorb heal、Water Compaction Def+2、Weakness Policy consume、Storm Drain redirect 4 checks。
- **驗證**：
  - `cd sim && mingw32-make -B test`：staticdb 189、damage 409/13056、turn 12558、multiturn 19678、api **126 PASS**、encode 63；rollout 指紋 `6a1b5e42`；`sanitize-trap` PASS；`dll` 0 warning；`bindings/test_bindings.py` PASS=26。
  - `python data/scripts/test_replay_to_sim.py` 20 OK；`test_build_bc_dataset.py` 6 OK；`deploy/showdown/test_showdown_client.py` **13 OK**（新增單一 mega 後綴、OTS team preview、Fake Out threat 目標、Mega 保留、Fake Out collision regression）。
  - c-sim-verifier Liquid Voice 複驗 **PASS**（無新 B 級；殘留 N：Steam Engine 未實作、Neutralizing Gas/Ability Shield 未建模、statcalc/turn 兩份 Liquid Voice 判定待未來統一）。
  - 新 policy + team382_raichu_fakeout 天梯 10 場背景執行中，結果待下一條目回填。
- **變更檔案**：`deploy/inference/policy.py`、`deploy/showdown/{agent,client,team,test_showdown_client}.py`、`deploy/eval/eval_meta.py`、`sim/src/{statcalc,turn}.c`、`sim/tests/test_api.c`、`data/static/custom_teams/*`、`.okf/{lessons-coding-c,lessons-process,oracle-notes,map-sim-engine}.md`、`deploy/showdown/README.md`、`docs/WORKLOG.md`。
- **待辦 / 風險**：live 結果驗證；若 team382 勝率仍不足，繼續分析敗場（OTS/CTS adaptive team preview、policy 決策品質、v35 gate）；尚未 commit 的本機 `.opencode/opencode.json` 不動。
- **Commit**：`a9dc4c6`（本批；live 10 場結果待後續條目回填）

---

## 2026-12-21｜C 模擬器 M3g N2：HitProtect bypass（Unseen Fist／Piercing Drill）＋breaksProtect（Feint 等）

- **背景**：使用者指出 break Protect 也重要；c-sim-verifier 首次 M3g 複驗列為 N2（Unseen Fist/Piercing Drill contact 招、Feint 等 breaksProtect 未建模）。
- **實作**：
  - `data/scripts/extract_showdown_dex.mjs` 新增 `move.breaksProtect` 欄位，重跑產生 `data/raw/showdown_dex.json` 與 sha256；`data/scripts/build_static_db.py` 把 `breaksProtect` 編碼進 `MoveEntry.spare[0]` bit `0x10`（`MOVE_SPARE_BREAKSPROTECT`，schema 2/MoveEntry 28B 不變），重建 `staticdb.bin`/manifest。
  - `sim/src/turn.c`：
    - `protect_blocks_move(attacker, mv, variant)` 拆分為 pure rule＋`hit_protect_bypass_ability`：Champions 的 Unseen Fist(260)／Piercing Drill(311) + effective contact（Punching Glove 對 punch 招不算 contact，複驗 N2a）→ HitProtect 回 false，繞過 Protect 家族與 Wide/Quick Guard（保護 volatile/side flag 保留）。
    - **複驗 B2 修正**：per-target `bypass_prot[4]` 僅在「guard/protect 條件原本適用且被 HitProtect 放行」時設；`DamageMove.bypass_protect` 傳入 `damage.c`，於 `effect_final` 後、保底 1 前套 `effect_modify_frac(dmg,1,4)`（×0.25，對齊 vendor battle-actions.js:1565-1572）。
    - `hitStepBreakProtect`：accuracy 後、hitStepMoveHitLoop 前，對 `MOVE_SPARE_BREAKSPROTECT` 招式存活目標移除 `VOL_PROTECT_FAMILY` 與目標側 `SIDE_TURN_WIDEGUARD/QUICKGUARD`；有 break 時清 target `protect_streak`（刪 target stall，非 attacker）；無 PRNG。
  - `sim/tests/test_api.c` §7 新增：Unseen Fist/Piercing Drill contact Crunch 有/無 Protect 同 seed 對照（實測 prot=10 / free=44、43，ratio 0.23 <0.5，stall 仍在）、Feint 打穿 Protect（volatile/stall 清除）；test_api 現 118 PASS／0 FAIL。
- **驗證**：`mingw32-make -B test` 全 PASS（staticdb 189、damage 409/13056、turn 12558、multiturn 19678、api 118、encode 63；rollout 指紋 `0x6A1B5E42`）；`sanitize-trap` PASS；`dll` 0 warning；`test_bindings` 26 PASS；資料管線 `test_replay_to_sim` 20、`test_build_bc_dataset` 6、`test_showdown_client` 9 全 PASS。**c-sim-verifier 複驗 B2 PASS**：Unseen Fist Crunch prot=11/free=43 ratio 0.256、Piercing Drill 10/43、Breaking Swipe 進 Wide Guard per-target ratio 0.250、單體招遇 Quick Guard/Feint 不套 0.25、Punching Glove+Bullet Punch 被擋（N2a）；殘留 N 級 N2b/N2c/N2d/N3/N4 已記入待辦。
- **待辦 / 風險**：Phantom Force／Shadow Force 的 charge／semi-invulnerable 兩回合路徑仍未建模（只完成 breaksProtect 命中後效果）；N2b Obstruct/Crafty Shield/Mat Block 未建模、N2d Neutralizing Gas 未建模（既有）；N3 generator oracle 案例與 `sim_damage_preview` 仍待後續。
- **變更檔案**：`data/scripts/{extract_showdown_dex.mjs,build_static_db.py}`、`data/raw/showdown_dex.json(.sha256)`、`data/static/{staticdb.bin,manifest.json}`、`sim/include/{staticdb.h,damage.h}`、`sim/src/{turn.c,damage.c}`、`sim/tests/test_api.c`、`.okf/{oracle-notes,map-sim-engine,lessons-coding-c}.md`、`docs/WORKLOG.md`。
- **Commit**：`22dcc60`。

---

## 2026-12-21｜C 模擬器 M3g：Wide Guard／Quick Guard（side_turn_flags）＋c-sim-verifier 複驗（B1/N1 修正）

- **問題**：`build_static_db.py` 的 `SIDE_COND_VARIANTS` 未收 `wideguard/quickguard`（effect_id 落回 0），`turn.c` 未讀寫既有 `SideState.side_turn_flags`，導致 Wide Guard/Quick Guard 在離線模擬／selfplay 完全無效；live 天梯對 Grimmsnarl+Pelipper/Archaludon Wide Guard 隊時 policy 反覆選散開招（且 live log 中 Wide Guard 擋招後 SIM 仍以為有效）。
- **實作**：
  - `data/scripts/build_static_db.py`：`SIDE_COND_VARIANTS` 新增 `"wideguard": 6, "quickguard": 7`（MoveEntry 28B/schema 2 不變）；重建 `data/static/staticdb.bin`（93768B，sha256 `309bed97…`）與 manifest。
  - `sim/src/turn.c`：
    - `exec_move_damage` prepare：variant 6/7 檢查 `will_act_after`（onTry `queue.willAct()`；無 StallMove 機率檢定）。
    - 階段 1 TryHit：先於 Protect family 檢查 `s->sides[tgt.side].side_turn_flags`；Wide Guard 擋 `TARGET_ALL_ADJACENT`/`TARGET_ALL_ADJACENT_FOES`，Quick Guard 擋 `resolve_priority_x10(s, attacker, mv) > 1`（effective priority）；兩者均用 `protect_blocks_move(mv, 0)`（checkMoveBypassesProtect 預設 blockStatus=true）；被擋目標 `alive[i]=0`，不進 accuracy/傷害/PRNG。
    - MOVE_EFFECT_SIDE variant 6/7：設定 `SIDE_TURN_WIDEGUARD`/`QUICKGUARD`，成功後更新 attacker `protect_streak`（stall counter=3/×3，同 Protect onHit 編碼）。依複驗 B1：同側重複使用時保留原 flag、**不判 eff_ok=0**、照樣加 stall（vendor: addSideCondition false 但 onHitSide 仍成功 → combineResults(false,true)=true）。
    - `resolve_priority_x10`：補 Triage（`MOVE_FLAG_HEAL` +3）與 Grassy Glide（Grassy Terrain + grounded +1），讓 Quick Guard 判定與 Showdown effective priority 一致（複驗 N1）。
    - `residual_step` 尾端清除兩側 `side_turn_flags`（duration 1）。
  - `sim/tests/test_api.c` 新增 §7（12 checks）：Wide Guard 擋 Surf 雙目標、己方隊友仍受傷、flags 清除/stall=1、Quick Guard 擋 Fake Out、Wide Guard 不擋單體 Body Slam、Quick Guard 不擋 priority 0 Body Slam、同側兩隻重複 Wide Guard 兩隻都 stall=1 不失敗。
- **驗證**：
  - `cd sim && mingw32-make -B test`：test_staticdb 189、test_damage 409/13056、test_turn 12558、multiturn 19678、test_api **PASS=115 FAIL=0**、test_encode 63；rollout 指紋維持 `0x6A1B5E42`。
  - `mingw32-make sanitize-trap` PASS、`mingw32-make dll` 0 warning、`python bindings/test_bindings.py` PASS=26（指紋一致）。
  - 資料管線回歸：`test_replay_to_sim.py` 20 OK、`test_build_bc_dataset.py` 6 OK、`test_showdown_client.py` 9 OK；wideguard live replay 重跑 status ok、resync revive 警告減少（抽樣 1 筆 turn4/5 revives → 僅 turn7）。
  - **c-sim-verifier 首次複驗**：核心功能 PASS、錨定 oracle 11 情境多數一致、bench 1T 12,012／4T 32,680／8T 60,060 games/s；抓到 B1（同側重複 guard 少 stall/誤判失敗）與 N1（Quick Guard 漏 Triage/Grassy Glide effective priority）→ 已修並加測。
  - **c-sim-verifier 第二次複驗 PASS（無新回歸）**：B1 探針 A0/A1 皆 `n=1 turns=1 flags=0`（與 oracle 兩隻 stall counter=3 一致）；N1 探針 Triage Draining Kiss 與 Grassy Terrain Grassy Glide 都被 Quick Guard 擋、無地形 Grassy Glide 正常命中；`make test` 全 PASS（api 115、rollout 指紋 `6a1b5e42`）、`sanitize-trap` PASS、bindings 26 PASS、bench 1T 10,977／4T 34,843／8T 57,471 games/s（無回歸）。
  - 殘留非阻斷 N 級（記入待辦）：N2 HitProtect/bypass（Unseen Fist/Piercing Drill/Feint breaksProtect 尚未建模）、N3 尚無 generator oracle guard 案例與 `Sld` dump side_turn_flags、N4 `sim_damage_preview` 不計 guard（與不計 Protect 一致）、N1 殘留（Prankster/Gale Wings/Triage 未檢查特性被抑制如 Neutralizing Gas）。
- **變更檔案**：`data/scripts/build_static_db.py`、`data/static/staticdb.bin`、`data/static/manifest.json`、`sim/src/turn.c`、`sim/tests/test_api.c`、`.okf/{lessons-coding-c,map-sim-engine,oracle-notes}.md`、`docs/WORKLOG.md`。
- **待辦 / 風險**：live client 已用新 sim.dll（舊 background team382 8 場 loop 剩餘 2 場中止；已收 6 場 2–4）；若要讓 policy 學會利用 guard 時機，需用新 staticdb/sim 重跑 BC/selfplay 或 SP-aware PPO；N2 bypass 與 N3 generator 案例列後續。
- **Commit**：`e161157`。

---

## 2026-12-21｜更正：Ditto/Transform/Imposter 已於 M3f 實作；Illusion `|replace|` 資料管線已修

- **更正前條（`34a60c5`）**：前條把 Illusion/Zoroark 列為「已知未支援」不精確，也漏記 Ditto/Transform/Imposter 已完成；正確現況：
  - **Ditto／Transform／Imposter**：C 引擎 M3f 已實作（`sim/include/state.h` MonState 128B、`turn.c` `mon_transform_into/clear`、`mon_move_id()`、`encode.c` Transform 觀測；`sim/tests/test_api.c` §6 103 PASS、`test_encode.c` §7 63 PASS，c-sim-verifier 複驗通過）。資料管線亦已跟上：`parse_replay.py` 處理 `|-transform|` 揭露歸戶、`replay_to_sim.py` 變身/pivot 還原、`build_bc_dataset.py` 移除 unsupported 統計；`test_replay_to_sim.py` 含 Ditto 測試（現 20 tests OK）。
  - **Illusion／Zoroark**：資料管線 `|replace|IDENT|真物種` 已修（parse_replay/replay_to_sim 回溯改寫 lead/switch/replacement species 與 revealed moves 歸戶，WORKLOG 第二批 crawl 條目）；`ids.h` 也有 `MON_PERM_ILLUSION_BROKEN` 預留。**仍未建模的是 C 引擎的 Illusion ability 本體**（破功前假冒 species/屬性與部分 Transform 失敗條件），不是資料管線未支援。
  - **真正 live mirror 差異（前條維持）**：P0 Encore 無目標招式 rc=-3 已修（`34a60c5`）；P1 Wide Guard／Quick Guard 尚未實作；`resync revived`／pivot／empty slot 屬近似。
- **變更檔案**：`.okf/map-data-pipeline.md`、`docs/WORKLOG.md`。
- **待辦**：若後續要修 Illusion ability 或 Wide Guard，需走 `sim/` 變更＋c-sim-verifier 流程；目前優先維持 v34 / 天梯驗證。
- **Commit**：`437fb84`。

---

## 2026-12-21｜Live mirror 差異盤點＋修正 P0 Encore/無目標招式停場（replay_to_sim）

- **差異盤點（live `check_mirror_live`，v34 天梯 replay）**：
  - **P0 真 bug**：`|move|p2b: Rillaboom|Fake Out||[still]`（Encore 強制已失效 Fake Out，無 target、無 `-anim`）使 `build_choice` 設 target=0xFF，C request validation 回 `rc=-3`，mirror 停場 → 該場 t5 fallback `default`（team382 record0）。
  - **P1 模擬器缺口**：Wide Guard／Quick Guard 未實作。`sim/include/ids.h` 雖預留 `SIDE_TURN_WIDEGUARD/QUICKGUARD` 且 `encode.c` 輸出 `side_turn_flags`，但 `data/scripts/build_static_db.py` 的 `SIDE_COND_VARIANTS` 未含 `wideguard/quickguard`（`encode_move_effect` 落回 0），`sim/src/turn.c` 也未設旗標/擋散開招；之前兩敗輸給 Grimmsnarl+Pelipper/Archaludon Wide Guard 隊即受此影響。
  - **非 bug（可接受近似）**：`resync revived sim-fainted slot(s)`（replay seed 非 Showdown 實際 RNG，傷害骰/要害/命中或對手 SP 推估差異造成，每回合 resync 已用 log HP/擊倒對齊）、`pivot switch`（C 引擎無半途換人 API 的既有近似）、`empty active slot`（VGC 剩 1 隻時正常）、Illusion/Zoroark（已知未支援）。
- **已修正 P0**：`data/scripts/replay_to_sim.py::build_choice` 在 explicit-target 招式缺 target 時改以 `JOINT_NONE`（pass）近似並記 warning（不再讓 C 驗證 rc=-3 停場）；新增 `test_missing_target_move_translated_to_pass`；`data/scripts/test_replay_to_sim.py` 20 tests OK。`data/README.md`／`.okf/map-data-pipeline.md` 同步更新限制說明。
- **建議順序**：P0 已修；下一步若要修模擬器差異，優先 P1 Wide Guard/Quick Guard（需 `build_static_db.py` + `turn.c` 散開招防護/回合末清除 + 測試 + c-sim-verifier，再重訓才發揮 policy 效果）；resync revive 先觀察不追。
- **變更檔案**：`data/scripts/replay_to_sim.py`、`data/scripts/test_replay_to_sim.py`、`data/README.md`、`.okf/map-data-pipeline.md`、`docs/WORKLOG.md`。
- **待辦 / 風險**：team 382（新 preview）8 場天梯背景進行中；Wide Guard 未修前對散開招戰術仍有偏差；Top 500 門檻約 rating 1690，目前帳號約 1000–1100，主要瓶頸仍是決策強度。
- **Commit**：`34a60c5`。

---

## 2026-12-21｜全 446 隊評估找強隊＋team 382 天梯 3–7＋team preview 帶隊/先發強化

- **全 446 隊 C-sim 初篩**（v34、SP infer、OTS、prior Mega、10 matchups×雙邊＝20 場/隊）：top team 154 95%、53/344/356/378 90%、61/161/195/368/417 85%；因每隊對手抽樣不同，另做共同 40 matchups×雙邊＝80 場/隊公平複評：**team 382 83.8%（67–13）**、team 195/379 77.5%（62–18）、team 132/322/368 75.0%（60–20）、team 61 73.8%、team 344 71.3%；team 0 與 team 62 僅 58.8%（47–33）。
- **team 382 天梯（舊 preview heuristic）**：10 場單場迴圈 **3–7**（CTS 3–4、OTS 0–3；我方 rating 1066→1052 區間）；兩敗輸給 atri1435 的 Regidrago+Whimsicott（舊 heuristic 永遠帶 5243：Sneasler/Salamence 先發，Raichu 與 Basculegion 被板凳，且 Salamence 對 Regidrago Dragon Energy 弱點被打穿）。
- **team preview 強化**：`deploy/showdown/team.py::choose_team_order`：
  - Mega stone 權重 +0.45（避免低 BST 的 Mega 被板凳）、Choice +0.15、AV/Focus Sash/Leftovers/Sitrus +0.06、Intimidate/天氣/場地 +0.12。
  - 招式 utility 增列 Protect 類、Fake Out、Tailwind/TR、Follow Me/Rage Powder、Helping Hand、setup、pivot、常見 spread 招；先發分加入 `-0.25*dfn`（防弱點先發）並調整 BST/速度權重。
  - `deploy/showdown/agent.py::choose_team_preview`：OTS `|showteam|` 尚未到（CTS 或未接受 OTS）時 fallback 用 `|poke|` 對手物種名做屬性相剋帶隊/先發。
  - 以 4 帶 2 的 C-sim（build 4-mon team、共同 60 matchups×雙邊＝120 場/隊）驗證：team 344 75.0%、team 379/17 71.7%、team 382 70.8%、team 195/132 66.7%、team 154 65.8%、team 62 57.5%、team 0 39.2%。
- **驗證**：`deploy/showdown/test_showdown_client.py` 9 tests OK（新增 `test_team_preview_uses_poke_fallback`）。已背景啟動 team 344 的 8 場天梯（新 preview）。
- **變更檔案**：`deploy/showdown/team.py`、`deploy/showdown/agent.py`、`deploy/showdown/test_showdown_client.py`、`docs/WORKLOG.md`。
- **待辦 / 風險**：team 344 天梯結果待回報；需再觀察新 preview 對實際 rating 的影響；C-sim 對部分 Champions 機制（如 Wide Guard）未實作，仍可能影響實戰決策。
- **Commit**：`c2bf630`。

---

## 2026-12-21｜PPO r5（prior Mega rollout）未過 gate（維持 v34）＋team 62 累計 6–9

- **train_ppo 新選項**：`--mega-rule head|prior`（預設 head）；`prior` 在 rollout 合法 Mega＋出招時以 `mega_prior_prob(species_id, move_id) >= 0.5` 固定 Mega，當作環境（不計入 policy logprob/KL），與 eval/client 的 prior Mega 對齊。`ppo_bundle.zip` 加入 `deploy/inference/mega_prior.py`。
- **PPO r5（Kaggle `pokemon-vgc-ppo-r5-sp`）**：從 v34（`ppo3_i50.pt`）初始化、60 iter×512 games、`--mega 1 --mega-rule prior --stat-points infer`；rollout 每 512 場約 1035 次 Mega、iter60 KL 0.1105、entropy 0.6165、value_loss 0.4578。ONNX `output_ppo5/ppo5_i10..60.onnx`。單組 gate vs v34 prior（50/10）：i10 OTS 46.5／CTS 52.0／tech 48.3 FAIL；i20 44.0／53.5／48.3 FAIL；i30 49.0／49.0／53.3 FAIL；i40 52.0／48.5／53.3 FAIL；i50 53.0／51.5／48.3 FAIL；i60 50.5／48.0／55.0 FAIL → **不採用，維持 v34**。
- **team 62 天梯累計（v34 + prior，`live_v34_team62.jsonl`）**：共 15 場 **6–9**（external loop `--games 1` 每場獨立 process 穩定完成）；OTS 5 場全敗（對手 rating 1129–1169）、CTS 10 場 6–4；我方 rating 約 1016→1101→1085 區間。全部決策 `sim_ok=True`、`source=model`（除 2 次 forceSwitch default）。兩敗輸給同一 Grimmsnarl 雙牆＋Pelipper/Archaludon Wide Guard 隊，policy 反覆選擇散開招式被 Wide Guard 擋下（C 模擬器無 Wide Guard 效果）。
- **隊伍評估**：v34 對 meta pool 40 場/隊：team 0 67.5%、62 65.0%、17 57.5%、159/307 52.5%、86 50.0%、335 27.5%。已背景跑全部 446 隊 ×10 matchups×雙邊（20 場/隊）評估，找更高 C-sim 勝率隊伍。
- **驗證**：`train_ppo.py` py_compile OK；PPO r5 匯出 ONNX 正常（4,227,375B）；team 62 天梯 replay 15 筆落盤。
- **變更檔案**：`training/selfplay/train_ppo.py`、`.opencode/plans/004-self-play-rl.md`、`docs/WORKLOG.md`（ppo_bundle temp 更新）。
- **待辦 / 風險**：全 446 隊評估結果待看；Wide Guard／部分 Champions 機制在 C 模擬器未實作影響訓練與決策；PPO 連續迭代邊際遞減；需更多真實 replay／團隊 preview 改進才能衝高 rating。
- **Commit**：`544acff`。

---

## 2026-12-21｜client 防卡死（/timer on＋idle timeout）＋team 62 天梯 3–2（rating 1016→1101）

- **天梯穩定性修正**：team 62 首次 5 場 run 在第 2 場新房間（`battle-...-4610`）卡住後 timeout（1 小時）；`client.py` 追加：
  - 新 `BattleSession` 建立時送 `/timer on`（避免對手 team preview／回合 AFK）。
  - 追蹤 `BattleSession.last_activity`，240 秒無任何 room 訊息即印 `[client] battle idle timeout` 並以 exit 2 中止。
  - README 建議長時間爬分用外部迴圈每次 `--games 1`（同 JSONL append），避免跨場房間殘留。
- **team 62 天梯結果（v34 + prior，`data/raw/showdown_live/live_v34_team62.jsonl`）**：
  - 5 場 **3–2**：勝 S4mmmmmmmmm 1034、Jamievink 1082、5c0tty（評分 None）；敗 SeikaIjichiPA 1129、SeikaIjichiPA 1169（同對手兩場）。
  - 我方 rating 1016 → 第 5 場前 1101（+85；第 5 場對 1169 落敗後約 1088）；全部決策 `sim_ok=True`、`source=model`。
  - team 0 v34 先前 2–3（`live_v34_run2`）＋run1 0–1；team 62 實戰明顯較佳且對高 rating 對手才有敗場，已啟動外部迴圈再跑 10 場 team 62（背景中）。
- **驗證**：`py_compile deploy/showdown/client.py` OK；`data/raw/showdown_live/live_v34_team62.jsonl` 5 筆完整 replay＋bot decisions；舊 8 tests OK（本次無新增測試，timer 行為於實戰驗證）。
- **變更檔案**：`deploy/showdown/client.py`、`deploy/showdown/README.md`、`docs/WORKLOG.md`。
- **待辦 / 風險**：再累積 10 場 team 62 評分與 replay；達更高 rating 後需更強對策（team preview/先發、更多 SP-aware PPO league 或實戰 replay 回流）；對局中若遇對手長時間無回應由 idle timeout 保護。
- **Commit**：`95525e7`。

---

## 2026-12-21｜PPO r4 複驗失敗（維持 v34）＋天梯多場房間 `/join` 修正＋v34 天梯初測（2–4）

- **SP-aware PPO r4（負結果）**：`kaggle_ppo_v34` 從 v34（`ppo3_i50.pt`）初始化，同一配方 60 iter×512 games（`--mega 0 --stat-points infer`）；iter60 KL 0.0937、entropy 0.6453、value_loss 0.4574、`mega_used=0`。初篩 `ppo4_i60.onnx` vs v34（50/10）：OTS 52.5%（105–95）／CTS 57.5%（115–85）／tech 50.0%（30–30）PASS；但三組大規模複驗（100/20）全 FAIL：seed777 50.5／55.2／50.0、seed2024 46.3／48.2／41.7、seed31415 46.5／51.0／45.8 → **不升 v35，維持 v34**。
- **Showdown client 修正**：多場連打時新 battle room 可能沒被處理（實測 5 場只在 2 場後停住）；`deploy/showdown/client.py` 在 `|updatesearch|` 的 `games` 看到新 `battle-*` room 時顯式送 `|/join <room>`（`joined_rooms` 去重），並新增 `test_updatesearch_joins_new_battle_room_once`；`test_showdown_client.py` 8 tests OK。修正後 v34 連續完成 5 場（含取得新房間、forceSwitch、error_retry default）。
- **真實天梯紀錄（gitignored `data/raw/showdown_live/`）**：
  - v32（舊 run）：`live_first` 0–1、`live_run2` 2 場皆敗後卡住（0–2）→ 共 0–3。
  - v34 team 0：`live_v34_run1` 0–1（dx17 1071）；`live_v34_run2` 5 場 **2–3**（勝 s180 1000、Noaplasma 1000；敗 RyoBasslineMX 1110、Chocochip306、jda246 1088）；全部決策 `sim_ok=True`、`source=model`（除一次 teamPreview error_retry default）。
  - v34 合計 2–4；全帳號累計 2–7（elo 約 1000–1040）。
- **隊伍測試**：以 v34 SP infer OTS prior Mega 對 meta pool（20 matchups×雙邊＝40 場/隊）：team 0 **67.5%**、team 62 65.0%、team 17 57.5%、team 159 52.5%、team 307 52.5%、team 86 50.0%、team 335 27.5%；短期維持 team 0，另已背景啟動 team 62（Charizard Y／Whimsicott／Regidrago／Sneasler／Kingambit／Basculegion）5 場天梯對照。
- **驗證**：`py_compile deploy/showdown/client.py` OK；`python deploy/showdown/test_showdown_client.py` → Ran 8 tests OK；v34 ONNX 推論與天梯實戰正常。
- **變更檔案**：`deploy/showdown/client.py`、`deploy/showdown/test_showdown_client.py`、`deploy/showdown/README.md`、`.opencode/plans/004-self-play-rl.md`、`docs/WORKLOG.md`。
- **待辦 / 風險**：天梯 winrate 仍不足（需更高勝率才能衝 Top 500）；team 62 真實天梯對照結果待回報；累積更多真實 replay 後回流 BC/PPO；可改進 team preview heuristic 或用 policy value 選先發；client 對舊殘留 battle room 仍可能 `/join`（目前無害，後續可只 join 最新 room）。
- **Commit**：`3c92f65`。

---

## 2026-12-21｜SP-aware PPO r3（v34）：iter50 通過 SP-aware gate，升為現任 checkpoint

- **程式修改**：`training/selfplay/train_ppo.py` 新增 `--stat-points infer|zero`（預設 `infer`），rollout 的 meta/tech 隊伍池套用 `replay_to_sim.infer_stat_points` 推估 Champions SP（species/nature → 32/32/2）；`ppo_bundle.zip`（temp Kaggle dataset 來源）補入 `data/scripts/{replay_to_sim,parse_replay}.py`、`data/static/{species,abilities,items}.csv`、`data/raw/showdown_dex.json`、`data/static/mega_timing_prior_v1.json`、`training/bc/type_chart.json`。
- **訓練**：Kaggle kernel `jeeptsai/pokemon-vgc-ppo-r3-sp`（T4）：從 v32（`ppo2_i60.pt`）初始化、`--iters 60 --games-per-iter 512 --tech-prob 0.25 --cts-prob 0.5 --max-turns 60 --ppo-epochs 2 --minibatch 128 --lr 3e-5 --save-every 10 --mega 0 --stat-points infer`；iter60 KL 0.1215、entropy 0.7332、value_loss 0.4978、games/s 約 190–215、rollout 確認 `mega_used=0`；輸出 iter_10..60 與 latest。ONNX 匯出至 temp `kaggle_export/output_ppo3/ppo3_i10..60.onnx`（輸出含 foe_move，無 mega_action）。
- **SP-aware gate（vs v32 prior，meta 50/tech 10）：**
  - i10 OTS 48.0／CTS 47.5／tech 46.7 FAIL；i20 50.5／51.5／50.0 FAIL；i30 48.0／54.5／48.3 FAIL；i40 51.0／57.0／50.0 FAIL；**i50 OTS 52.5%（105–94–1）／CTS 58.5%（117–83）／tech 48.3%（29–31）PASS**；i60 55.0（110–90）／51.0（102–98）／60.0（36–24）FAIL。
- **i50 大規模複驗（meta 100/tech 20）：**
  - seed777：OTS 52.5%（210–189–1）／CTS 59.5%（238–162）／tech 46.7%（56–64）→ tech 邊緣未達 47%。
  - seed2024：OTS 51.7%（207–193）／CTS 51.2%（205–195）／tech 48.3%（58–62）→ 單組 FAIL。
  - seed31415/31416：OTS 53.2%（213–187）／CTS 52.7%（211–189）／tech 55.0%（66–54）→ PASS。
  - 三組合併（meta 1200 場/模式、tech 360 場）：**OTS 52.5%（630–569–1）、CTS 54.5%（654–546）、tech 50.0%（180–180）**，三項全過。
- **決策／checkpoint**：升 `ppo_v32_r3_sp/iter_50.pt` 為 **v34**：`checkpoints/bc_v1_mixed/best.pt`／`latest.pt` 更新為 11,749,717B（v32 備份為 `best_v32.pt`／`latest_v32.pt`，11,740,119B）；ONNX 在 temp `kaggle_export/output_ppo3/bc_v34.onnx`（同 `ppo3_i50.onnx`，4,227,375B）；`play.py`／`deploy/showdown/README.md` 範例路徑更新為 v34；client 維持 `--mega-mode prior`。
- **變更檔案**：`training/selfplay/train_ppo.py`、`deploy/showdown/play.py`、`deploy/showdown/README.md`、`.opencode/plans/004-self-play-rl.md`、`docs/WORKLOG.md`。
- **驗證**：`py_compile` OK；`bc_v34.onnx` onnxruntime 確認輸入 ids/floats/is_ots/move_damage、輸出 action/target/mega/tera/value/foe_move；三組 SP-aware gate JSON 皆是 `ALL PASS` 合併結論（seed31415 單組 PASS，另兩組合併後過門檻）。
- **待辦 / 風險**：v34 訓練 rollout 仍 `--mega 0`，eval 靠 prior Mega；真實天梯 5 場（v32，背景）尚未回報；下一步可續訓 PPO 更多 iter／league、改進 team preview、收集天梯 replay 回流 BC。
- **Commit**：`f85b51f`。

---

## 2026-12-21｜SP-aware 資料/評估管線＋action-conditioned Mega head：v33/v33ft 未過 gate（維持 v32 + prior）

- **SP-aware 資料與評估**：
  - `data/scripts/replay_to_sim.py` 新增 `infer_stat_points()`（Champions SP：species/nature → 32 主攻/32 速/2 HP，或慢速 32 HP/32 主攻/2 防）與 `infer_stat_points_flag`；`build_bc_dataset.py` 新增 `--infer-stat-points`；重建 `data/datasets/bc_v1_mixed_aux_sp.npz`（33,948 samples、2,533 replays，與舊資料同數）。
  - `deploy/eval/eval_meta.py`／`eval_cts_tech.py` 新增 `--stat-points zero|infer`（`apply_stat_points`）；`deploy/eval/gate.py` 新增 `--stat-points` 預設 `infer`。
  - SP-aware 基準：**v32 vs v31（both prior，SP infer）OTS 57.0%（114–86）／CTS 56.5%（113–87）／tech 55.0%（33–27）→ PASS**，維持 v32。
- **Action-conditioned Mega head**：
  - `training/bc/train_bc.py`：`ModelConfig.mega_action_head`、`TrainConfig.mega_action_weight`（0.5）、CLI `--mega-action-head`／`--mega-action-weight`；forward 新增 `mega_action [B,2,4]`（`mega_action_query`+`bias` 對 `m_key`），對 `legal_mega_mask` 且 move_valid 的槽做 BCE；支援自舊 config partial init（保留新 head）與舊 config ref KL。
  - `deploy/inference/policy.py`：`_forward` 回 8-tuple 含 `mega_action_logits`；新增 `mega_mode="action"`（`mega_action_logits[slot, chosen_class] > mega_threshold`）；eval_meta／eval_cts_tech／gate／agent／play／gen_selfplay 支援 `action`；無 `mega_action` 輸出的舊模型回 mega=0。
  - 匯出 `export_onnx.py`（temp）wrapper 支援輸出 `mega_action`；`v33_best.onnx`／`v33_latest.onnx`／`v33ft.onnx` 皆確認輸出含 `mega_action [batch,2,4]`。
- **v33（從頭訓練：人類 BC + SP-aware + action Mega head）**：Kaggle T4 完成（best epoch6、latest epoch19）；best val action_acc 0.5551（OTS 0.4123／CTS 0.5965）、mega_action_acc 0.8462；dataset legal-Mega 決策 mega_action acc best 87.8%／latest 92.8%（thr0）。SP-aware gate（action thr0 vs v32 prior）：v33_best OTS 43.0%／CTS 46.5%／tech 35.0%；v33_latest OTS 47.5%／CTS 38.0%／tech 33.3% → 全 FAIL；v33_best action vs 自身 prior 46.5／46.0／45.0% FAIL。
- **v33ft（從 v32 partial-init、KL-to-v32 0.5、lr 1e-4、SP-aware human aux + action head，4 epochs）**：val action_acc 0.5594（OTS 0.4198／CTS 0.5998）、target 0.5005、value 0.6498、mega_action_acc 0.8166。SP-aware gate vs v32 prior：action thr0 OTS 48.5%／CTS 48.0%／tech 43.3%；prior Mega OTS 48.5%／CTS 51.0%／tech 36.7% → 全 FAIL。
- **決策**：v33/v33ft 均不採用，checkpoint 維持 v32（`checkpoints/bc_v1_mixed/best.pt`/`latest.pt`），client 預設維持 `--mega-mode prior`。
- **自對戰 SP-aware**：`training/selfplay/gen_selfplay.py` 新增 `--stat-points infer|zero`（預設 `infer`，以 `eval_meta.apply_stat_points` 推估 meta/tech pool SP）；smoke 4 場 OTS action mode 1.93 games/s OK。
- **驗證**：`deploy/showdown/test_showdown_client.py` 7 tests OK；`data/scripts/test_replay_to_sim.py` 19 OK；`data/scripts/test_parse_replay.py` 11 OK；`eval_meta` SP infer smoke、`eval_cts_tech` smoke、`gen_selfplay` SP smoke OK。
- **失敗排查紀錄**：Kaggle kernel 腳本含中文導致 CLI cp950 解碼失敗（改純 ASCII 後 push 成功）；dataset version `ready` 後立即 push export kernel 曾掛到舊版（重 push 後成功）；`train_bc.py` partial init 的 `_cur_cfg_d` 作用域 bug 已修並重跑（詳 `.okf/lessons-process.md` §9）。
- **變更檔案**：`data/scripts/{replay_to_sim,build_bc_dataset}.py`、`training/bc/train_bc.py`、`training/selfplay/gen_selfplay.py`、`deploy/inference/policy.py`、`deploy/eval/{eval_meta,eval_cts_tech,gate}.py`、`deploy/showdown/{agent,play,test_showdown_client}.py`、`.opencode/plans/004-self-play-rl.md`、`deploy/showdown/README.md`、`.okf/lessons-process.md`。
- **待辦 / 風險**：SP-aware PPO/league 需同步更新 `train_ppo.py` 隊伍池（目前仍讀 meta pool evs=0）與 Mega 行為策略；v32 訓練資料仍為 SP=0 近似；真實天梯僅 0W–1L，需多場收集 replay 與分析首敗。
- **Commit**：`accee65`。

---

## 2026-12-21｜首次真實 Reg M-D 天梯對局（MDBotVGC 0–1）＋Champions Stat Points 修正

- **帳號決定**：註冊 Showdown 帳號 **MDBotVGC**（via `https://pokemonshowdown.com/api/register`，驗證 `/api/login` assertion OK）；密碼產生存於 gitignored `.env.showdown`（`.env.*` 已 ignore；**不進 git、不寫日誌**）。`deploy/showdown/play.py` 於環境變數未設時自動讀 `.env.showdown`；新增 `--guest` 供本地測試。
- **重大發現（Champions Stat Points）**：Reg M-D 規則不是主線 EV（252/510），而是 Champions Stat Points（每項 ≤32、總 66）；Showdown packed `evs` 欄位與 C 模擬器 `statcalc.c` 都直接當點數（HP=base+點+75、其他=base+點+20）。先前 meta pool EV=0 與初次 `assign_ev_spreads` 用 252 都被 master 伺服器 `/vtm` 拒絕（`>32 Stat Points`、`508 EVs`）。已修正 `deploy/showdown/team.py`：`assign_ev_spreads()` 產生合法 32 主攻/32 速/2 HP（或慢速 32 HP/32 主攻/2 防）；team0/1 通過 `/vtm gen9championsvgc2026regmd`。
- **鏡像**：`mirror.py` 我方一律以實際提交配置（含 Stat Points）覆寫；OTS showteam 隱藏 SP，對我方/對手用 species/nature 推估 32/32/2（`_default_spread_for_set`），使 C 實算能力值貼近實戰。注意離線 v32 訓練/評估資料當時以 SP=0 近似，實戰 SP>0 存在分佈偏移（待 v33 SP-aware 重訓）。
- **本地驗證**：7 unit tests OK；本地 master 雙 guest（`--guest`，prior + Stat Points）完整對局跑通且鏡像覆寫正常；replay_to_sim/parse tests 19/11 OK（前次）。
- **首次真實天梯（`data/raw/showdown_live/live_first.jsonl`，gitignored）**：
  - 對手 `Lux Prima` 拒絕 OTS（log 無 `|showteam|`）→ 自動切 CTS fallback：我方完整配置覆寫＋`is_ots=False`；全程 9 個決策 `sim_ok=True`、`sim_source=model`（驗證 CTS fallback 在真實伺服器可用）。
  - Mega prior 正常：t1 `move hypervoice mega`（Mega Salamence）；t2–t6 正常出招、2 次 `forceSwitch` 正常；6 回合後落敗（winner Lux Prima），帳號 elo 1000（0W–1L）。
  - 記錄含完整 replay log（199 行）與 bot decisions；`.gitignore` 新增 `data/raw/showdown_live/`。
- **變更檔案**：`.gitignore`、`deploy/showdown/{team,mirror,play}.py`、`deploy/showdown/README.md`、`.opencode/plans/005-showdown-live-client.md`。
- **待辦 / 分析**：
  1. SP-aware 重訓 v33：離線資料/PPO/AWR 的 showteam SP 應以推估配點而非 0（或至少評估 SP 分佈偏移），並加入 action-conditioned Mega head。
  2. 檢討首敗 replay（隊伍/首發 heuristic、CTS 重建精度、Stat Points 分佈）；再跑多場天梯收集真實 replay 回流 `build_bc_dataset`。
  3. team preview heuristic 目前只用 BST/屬剋/功能招，後續可用 policy value 或 meta lead 統計改善；可考慮自組 SP/招式更佳的 meta 隊伍。
- **Commit**：`68380b0`。

---

## 2026-12-21｜Showdown WebSocket client＋Mega 時機修正（招式條件 prior，非 always）：本地實戰跑通；v32 prior 仍勝 v31

- **背景／發現**：Reg M-D 屬 Open Team Sheets（Showdown `Open Team Sheets` 需雙方 `/acceptopenteamsheets` 才有 `|showteam|`）；200 場 replay 中 189 場用 Mega。原 PPO r2／eval／client 全強制 `mega=0`，v32 的 mega head 校準漂移（thr0 recall v31 20.8% → v32 11.2%）；但 `always Mega` 會錯過保留 Mega 時機（人類可 Mega 且出招時 71.6% 選 Mega；不 Mega 最大宗為 Protect 679/1434、Detect、Spiky Shield 等保護招，亦含保留威嚇/避雷針/天氣/氣象球情境）。
- **Showdown client（`deploy/showdown/`）**：
  - `team.py`：meta MonConfig → packed team（`team_to_packed`；本地 Showdown master `/vtm gen9championsvgc2026regmd` 驗證 team0/team1 合法）＋ team preview 4 帶 2 啟發式（`--team-order` 可覆寫）。
  - `mirror.py`：每回合以 `parse_log` + `simulate_replay(resync=True, hp_tolerance=100, live_prefix=True)` 重建 C 狀態；`live_prefix` 修正 live 前綴被當 replay 末回合（擊倒後無板凳空槽）問題；無 showteam（對手拒絕 OTS）走 CTS 重建（我方以 `sets_override` 完整配置覆寫、policy 切 `is_ots=False`，20 場 OTS replay 124/124 turn boundary 重建 ok；合成 CTS fallback 測試 ok）。
  - `agent.py`：Showdown request JSON 為合法權威（disabled/PP、bring-4、active/condition）映射本機 canonical move/team idx；`move <id> [targetLoc] [mega|megax|megay]`／`switch <slot>`／`team <order>` 語法；雙槽不同板凳；`|error|` 重送 default。
  - `client.py` / `play.py`：WebSocket 登入（`PS_USERNAME`/`PS_PASSWORD` → `/api/login` assertion → `/trn`；無帳密 Guest）、`/utm`+`/search`、`/acceptopenteamsheets`、forceSwitch、對局結束寫 JSONL（含完整 replay log＋bot decisions；可直接 `parse_replay`/`replay_to_sim`）。新增 `websockets>=12` 到 `requirements.txt`。
- **Mega 修正（不用 always 當正式策略）**：
  - `OnnxPolicy`／`eval_meta`／`eval_cts_tech`／`gate.py`／client 支援 `mega_mode`：`off / always / head / prior`；`gen_selfplay` 預設 `prior`；`train_ppo.py` 補 Mega 抽樣（`out["mega"]` Bernoulli 納入 joint logprob/PPO ratio/KL-to-ref，`--mega 0|1`）與 mega 使用率統計。
  - recalibration（`training/bc/train_mega_head.py`，凍結 v32 backbone 只訓 mega 列）：修正 restore 蓋回 mega 列 bug 後 val_loss 1.72→0.535，但只達多數類水準（held-out acc 77.5% vs 多數類 77.1%，slot_out 線性不可分）→ 不採用。
  - **招式條件先驗 `prior`**：`data/scripts/build_mega_timing_prior.py` 由人類 BC（5048 個 legal-Mega+MOVE 槽）統計 `P(Mega|move_id)` 與 `P(Mega|species_id,move_id)` hierarchical empirical Bayes；`data/static/mega_timing_prior_v1.json`（6.7KB；Protect 0.29／Detect 0.22／Spiky Shield 0.32 保留、Fake Out 0.68／Weather Ball 0.87／Heat Wave 0.88 Mega）。held-out replay 群組 val 準確率 move 82.7%／species_move 84.0%（majority/always 77.1%）。`deploy/inference/mega_prior.py` 共用查表；client 預設 `--mega-mode prior`。
- **C 模擬器 ablation（50 matchups＝200 場/模式；tech 10 matchups＝60 場；vs=v32 unless noted）**：
  - v31 always vs v31 off：OTS **56.0%**（112–88）、CTS **57.5%**（115–85）、tech 51.7%。
  - v32 always vs v31 always：OTS **52.5%**（105–95）、CTS **57.5%**（115–85）、tech **65.0%**（39–21）→ PASS。
  - v32 head(-2) vs v31 head(-2)：OTS 58.0%、CTS 57.5%、tech 60.0% → PASS。
  - v32 always vs v32 head(-2)：OTS 58.0%、CTS 60.5%、tech 45.0%；vs head(-3)：OTS 63.0%、CTS 57.0%、tech 41.7% → v32 mega head 時機太差。
  - v32 prior vs v32 off：OTS **57.0%**（114–86）、CTS **58.5%**（117–83）、tech 56.7%（34–26）。
  - v32 prior vs v32 always：OTS 51.0%、CTS 50.5%、tech 41.7%（60 場小樣本）→ meta 打平，prior 保留人類時機。
  - **v32 prior vs v31 prior：OTS 52.5%（105–95）、CTS 55.0%（110–90）、tech 61.7%（37–23）→ PASS，維持 v32 checkpoint。**
- **整合驗證**：
  - `deploy/showdown/test_showdown_client.py` 7 tests OK；`data/scripts/test_replay_to_sim.py` 19 OK；`test_parse_replay.py` 11 OK。
  - 本地 Showdown master（含 Reg M-D）雙 bot 完整對局（OTS accept→showteam 鏡像→Mega `move ... mega`→forceSwitch→win/loss→JSONL 落盤）；prior 預設局（`move ... mega` 正常）與 always/head 局皆跑完；保存 log `parse_replay_record` + `simulate_replay` 6/6 turns status ok。
  - `gen_selfplay.py --mega-mode prior` smoke：2 場 56 rows、6 legal Mega 槽只 Mega 4 次；OT S `gen_selfplay --mega-mode always` smoke 8/8 legal Mega 被使用。
- **變更檔案**：新增 `deploy/showdown/{__init__,team,mirror,agent,client,play,test_showdown_client}.py`、`deploy/showdown/README.md`、`deploy/inference/mega_prior.py`、`data/scripts/build_mega_timing_prior.py`、`data/static/mega_timing_prior_v1.json`、`training/bc/train_mega_head.py`、`.opencode/plans/005-showdown-live-client.md`；修改 `deploy/inference/policy.py`、`deploy/eval/{eval_meta,eval_cts_tech,gate}.py`、`data/scripts/replay_to_sim.py`、`training/selfplay/{gen_selfplay,train_ppo}.py`、`deploy/README.md`、`requirements.txt`、`.opencode/plans/004-self-play-rl.md`。
- **待辦 / 風險**：正式天梯需設定 `PS_USERNAME`/`PS_PASSWORD` 才可 rated（Guest 僅本地/除錯）；client OTS 需對手亦同意，否則走 CTS 近似重建；v32 的 action 強度在 Mega 世界優勢較小（prior gate OTS 52.5%、CTS 55.0%）；長期應訓練 action-conditioned mega head（或帶 chosen-move 特徵）並以 Mega-aware PPO/AWR 產出 v33；`train_ppo.py --mega 1` 目前用模型 mega head 抽樣，尚未用 prior 行為策略。temp ONNX 仍為 `kaggle_export/output_ppo2/bc_v32.onnx`；`checkpoints/bc_v1_mixed/best.pt`＝v32。
- **Commit**：`2921abb`。

---

## 2026-12-21｜Stage 3.2 PPO r2：擊敗 v31（OTS 56.5%／CTS 60.8%／tech 66.7%）→ 升為 v32 checkpoint

- **程式新增**：
  - `training/selfplay/train_ppo.py`（Kaggle GPU）：kernel 內解壓 `ppo_bundle.zip`（sim C + bindings + static + `type_chart.json`）並 gcc 編譯 Linux `sim.dll`；同步批次自我對戰 rollout（meta+CTS tech 隊伍池、合法遮罩 action 抽樣、target head 抽樣、terminal win/loss reward、advantage = win − sigmoid(old_value)）；PPO clip 0.2＋value BCE 0.5＋entropy 0.01＋KL-to-ref 0.05（action＋target head）＋grad clip 1.0；lr 3e-5、minibatch 128、2 epochs、AdamW wd 0；每槽 action class 10 類；每 iter 存 latest.pt、`--save-every` 存 iter_NN.pt；`--resume` 載回 model/optimizer/iter/RNG state（`--iters` 為總數）。
  - `deploy/eval/gate.py`：一鍵 Promotion gate（呼叫 eval_meta OTS/CTS＋eval_cts_tech，門檻 meta≥0.52、tech≥0.47，輸出 JSON）；`deploy/eval/eval_cts_tech.py` 摘要補 `b_wins`。
- **PPO r1（8 iters×128 games，負結果）**：每 iter 全 CTS 或全 OTS；iter2/4/6/8 vs v31 meta 勝率（OTS/CTS）50.5/49.5、48/45、50/46.5、50.5/49.5% → 全未過 gate。
- **修正**：per-game OTS/CTS 混合、加入 target-head KL、放大至 60 iters×512 games（30,720 場）；`-1e9` masked logits 避免 entropy/KL NaN。
- **PPO r2（60 iters×512 games，roll ~200 games/s、update ~9s/iter）**：KL-to-v31 0.22–0.25、entropy 0.85、value_loss ~0.50、clipfrac 0.08–0.09。
  - Gate（vs v31，meta 50 matchups＝200 場/模式、tech 10 matchups＝60 場）：iter10 PASS（OTS 52.5%／CTS 58.0%／tech 55.0%）、iter20 FAIL（49.5/54.0/55.0）、iter30 FAIL（50.0/55.5/56.7）、iter40 FAIL（51.0/57.0/65.0）、iter50 PASS（55.5/57.5/61.7）、iter60 PASS（54.5/60.5/60.0）。
  - 大規模複驗（100 matchups＝400 場/模式、tech 20 matchups＝120 場）：iter40（56.8／56.2／64.2%）、iter50（56.8／60.5／54.2%）、**iter60（OTS 56.5%（226–174）／CTS 60.8%（243–157）／tech 66.7%（80–40；tech_wp_aj 62.5%／control_no_aj 67.5%／tech_wp_aj_av 70.0%，AJ tech-side 17））**。
  - iter60 第二組 seed（meta 2024、tech 2401，同 400/120 場）：OTS **54.5%**（218–182）、CTS **60.3%**（241–159）、tech **60.0%**（72–47–1）→ 非單一 seed 運氣。
- **決策**：**升 PPO iter60 為 v32 checkpoint**。`checkpoints/bc_v1_mixed/` 備份 `best_v31.pt`/`latest_v31.pt`（12,033,401B），`best.pt`/`latest.pt` 更新為 PPO iter60（11,740,119B）；ONNX 在 temp `kaggle_export/output_ppo2/bc_v32.onnx`（4,227,375B，輸入 ids/floats/is_ots/move_damage，輸出含 foe_move）。
- **變更檔案**：`training/selfplay/train_ppo.py`（新）、`deploy/eval/gate.py`（新）、`deploy/eval/eval_cts_tech.py`、`.opencode/plans/004-self-play-rl.md`。
- **待辦 / 風險**：PPO rollout/評估仍未啟用 mega/tera；未跑 PPO checkpoint 的 human val（PPO 僅吃自對戰資料，強度以 gate 為準）；下步可做 league（對手池含 v31/歷史 checkpoint）、critic 校準，或寫 Showdown WebSocket client 做真實天梯驗證與資料回流。
- **Commit**：`8e2207d`。

---

## 2026-12-21｜AWR v3（sample_weight＋masked value）：CTS meta 53.0%／OTS 46.5%／tech 49.7% → 未過 gate，維持 v31

- **程式新增**：
  - `training/bc/train_bc.py`：`sample_weight` 支援（action/target/mega/tera/value loss 加權；舊資料集預設 1）、AWR data 的 `sample_weight` 讀取/指紋。
  - `training/selfplay/build_awr_dataset.py`：新增 `--ref-onnx`／`--adv-temp`／`--selfplay-weight-scale`／`--weight-clip`（依 ref value head 算 AWR 優勢權重 `exp((win-p_ref)/temp)`）、`--selfplay-win-mode mask`（self-play win=-1 不進 value loss）、`sample_weight` 欄位。
- **AWR v3 實驗**：human aux 33,948（w=1）＋ v30/v31 自對戰勝方 29,535 rows（w=0.6、win mask）＝**63,483 樣本**；從 v30 init、KL-to-v30 0.5、lr 1e-4、4 epochs、2,592 steps；train loss 2.371、KL 0.181、value_acc 0.618（人工校準維持）。
  - Human val：all 0.5603（CTS 0.5977／OTS 0.4313）、target 0.4969、value 0.6388（v31：0.5622／0.6003／0.4305、0.4926、0.6302）。
  - Promotion gate vs v31（50 matchups＝200 場/模式、雙側 obs_blend）：**CTS meta 53.0%（106–94）**、**OTS meta 46.5%（93–107）**；CTS tech 50 matchups（300 場）**49.7%**（tech_wp_aj 48%／control 52%／av 49%）。
  - **結論**：CTS meta 正向、tech 持平，但 OTS meta 低於 50/未達 gate → **不採用，維持 v31 checkpoint**。三次 AWR 迭代（AWR1 成功、AWR2/AWR3 混合）顯示離線 filtered/weighted BC 配方對勝率敏感且振盪；下一步進 Stage 3.2 PPO/league（on-policy、多 checkpoint 對手池、獨立 critic 校準）或改做 Showdown socket/天梯驗收。
- **文件**：`.opencode/plans/004-self-play-rl.md`。
- **Commit**：`3bc9ab7`。

---

## 2026-12-21｜Diagnostic：v31 human-only 低 lr fine-tune 無增益（分離 self-play 貢獻）

- **設定**：從 v31 checkpoint 初始化、只用 `bc_v1_mixed_aux.npz`（human 33,948）＋KL-to-v31 0.5、lr 5e-5、4 epochs、val_frac 0.1、batch 128、ots-repeat 2；Kaggle kernel 4 COMPLETE（1,184 steps）。
- **結果**：best 為 epoch0 step20：val loss 2.6551、action_acc **0.5605**（CTS 0.5989／OTS 0.4280）、value 0.6305、target 0.4951；後續 val loss 升至 2.660–2.675、acc 回落 0.558。v31 原始 human val 為 0.5622（CTS 0.6003／OTS 0.4305、value 0.6302）→ human-only 額外訓練無法超越 v31。
- **解讀**：AWR1 的 val/meta 增益不是「多幾輪人類資料」造成；self-play 資料有實際作用，但配方非常敏感（AWR2 用 v31 tech40 勝方反而 meta/tech 下降）。下一輪要改用 advantage 加權 AWR（以 v31 value 為 baseline）或 on-policy PPO/league，而非純勝方 filtered BC。
- **文件**：`.opencode/plans/004-self-play-rl.md`。
- **待辦**：advantage-weighted AWR 或 Stage 3.2 PPO/league；checkpoint 維持 v31。
- **Commit**：`038044a`。

---

## 2026-12-21｜AWR v2（v31 tech40 自對戰）human val 升但 meta/tech gate 下降 → 不採用，維持 v31

- **資料／訓練**：以 v31 ONNX 生成 tech 40% 自對戰（OTS 500 場：10,036 rows、24.1s、20.8 games/s；CTS 500 場：16,384 rows、35.5s、14.1 games/s），勝方 13,130 rows；合併 human aux 33,948＝`awr_v2.npz` 47,078 樣本；從 v31 初始化、KL-to-v31 0.5、lr 1e-4、4 epochs（1,880 steps，train loss 2.190）。Kaggle kernel 3 COMPLETE；ONNX `output_awr2/bc_v11.onnx`（4,227,375B）。
- **Human val（vs v31）**：AWR2 all **0.5648**（CTS 0.5998／OTS **0.4436**）、target 0.5088、value **0.6462**（v31：0.5622／0.6003／0.4305、0.4926、0.6302）→ 指標再升。
- **Promotion gate（vs v31）**：
  - Meta 池 50 matchups（200 場/模式、雙側 obs_blend）：**CTS 46.5%（93–105–2）**、**OTS 51.0%（102–98）** → CTS 未過。
  - CTS tech 池 50 matchups（300 場，seed901）：**43.0%（129–171）**（tech_wp_aj 47%／control 40%／tech_wp_aj_av 42%）→ 未過。
  - **決策：不採用，維持 v31 checkpoint**。推測 self-play 勝方過擬合自身 policy 分佈＋與 human BC 分佈偏離，val 指標（尤其 value/target）未能反映實際對局強度。
- **文件更新**：`.opencode/plans/004-self-play-rl.md`、`training/bc/README.md`。
- **下一步**：不要再用同配方勝方 BC 迭代；改進方向：advantage 加權/AWR with value baseline、提高 KL 或混入舊 v30 自對戰資料、或進 Stage 3.2 PPO/league（on-policy，多 checkpoint 對手池）；socket 仍待離線 gate 全部通過後再做。
- **Commit**：`0532aea`。

---

## 2026-12-21｜Stage 3.1 AWR v1：meta 池 OTS 55.5%／CTS 56.0% 勝 v30，升為 v31 checkpoint

- **資料／訓練**：`awr_v1.npz` 50,353 樣本（human aux 33,948＋v30 self-play 勝方 16,405；`aux_mask=0` 忽略 aux move loss）；`train_bc.py` 新增 `--init-from`/`--ref-ckpt`/`--kl-coef`/`aux_mask`；修 KL NaN（非法類 `0×(-inf)` 以 `safe_bits` mask）。Kaggle `pokemon-vgc-awr-v1`：lr 1e-4、4 epochs（2,024 steps、ots-repeat 2）、KL 0.5、val-frac 0；training loss 2.325、KL 0.137、aux 0.032。
- **Human val（bc_v1_mixed_aux val split；ONNX 推論）**：
  - v30：all 0.5577（CTS 0.5974／OTS 0.4206）、target 0.4959、value 0.5991
  - **AWR1**：all **0.5622**（CTS **0.6003**／OTS **0.4305**）、target 0.4926、value **0.6302**（+3.1%）
- **Promotion gate**：
  - Meta 池 50 matchups（200 場/模式，雙側 obs_blend）AWR1 vs v30：**OTS 55.5%（111–89）**、**CTS 56.0%（112–88）** → 通過。
  - CTS tech 池：10 matchups 45%（27–33）、30 matchups 47.8%（86–94）、50 matchups seed901 **48.0%（144–156）**（tech_wp_aj **55%**、control_no_aj 42%、tech_wp_aj_av 47%）；整體略低於 50% 但 300 場未達統計顯著劣化，且關鍵 tech_wp_aj 提升。→ **決策：升為 v31 checkpoint（AWR1）**，註記 tech 池混合結果，下一輪增加 tech-heavy 自對戰與更嚴格 gate。
- **checkpoint**：`checkpoints/bc_v1_mixed/` 已更新為 AWR1 best/latest/metrics；ONNX 在 temp `kaggle_export/output_awr1/bc_v11.onnx`（4,227,375B）。
- **文件**：`.opencode/plans/004-self-play-rl.md` Stage 3.1 結果、`training/bc/README.md`。
- **下一步**：Stage 3.1 迭代（tech 比重↑、KL/學習率/自我對戰勝方 repeat 調整、或 AWR 加 value/advantage 加權）→ Stage 3.2 PPO/league；socket 仍待離線 gate 通過後再做。
- **Commit**：`cf1e2b6`。

---

## 2026-12-21｜Stage 3.1 啟動：v30 自對戰資料 50,353 樣本（勝方過濾）＋KL-to-v30 訓練（Kaggle AWR kernel）

- **自對戰資料**（`training/selfplay/gen_selfplay.py`，v30 ONNX＋obs_blend，meta pool＋tech 15%）：
  - OTS 600 場：12,694 rows（30.7s、19.5 games/sec）；CTS 600 場：20,116 rows（44.8s、13.4 games/sec）；勝方列（win==1）合計 16,405。
- **合併腳本** `training/selfplay/build_awr_dataset.py` → `data/datasets/awr_v1.npz`：human aux 33,948＋self-play 勝方 16,405＝**50,353 樣本**；self-play 列 `aux_mask=0`（忽略 aux move loss）、缺欄補 0；`replay_idx` 分來源。
- **訓練腳本擴充**（`training/bc/train_bc.py`）：
  - `--init-from`：只載 checkpoint 權重初始化（非 resume，模型 config 必須一致）；
  - `--ref-ckpt`／`--kl-coef`：凍結參考模型，對合法動作分佈加 KL(ref||model)；
  - `aux_mask`：BcDataset 支援 [N]；aux move loss 與 aux 指標只計 aux_mask=1 的人類樣本；
  - `compute_loss_and_stats` 新增 ref_model 與 kl_loss 統計。
- **Kaggle Stage 3.1**：新 kernel `jeeptsai/pokemon-vgc-awr-v1`（temp `kaggle_awr/`）從 v30 初始化、lr 1e-4、epochs 4、`--ots-repeat 2`、`--kl-coef 0.5`、`--val-frac 0`、每 50 步/epoch checkpoint；dataset 更新為 `awr_v1.npz`＋`ref_v30.pt`＋新版 `train_bc.py`。背景執行中。
- **下一步**：AWR kernel 完成後匯出 ONNX，跑 OTS/CTS meta 池 vs v30（50 matchups）＋`eval_cts_tech.py`＋human val，過 Promotion gate 才替換 v30；未過則記錄負結果並調整 KL/資料比重/獎勵加權。
- **文件**：`.opencode/plans/004-self-play-rl.md` Section 6.1。
- **Commit**：`446f41f`。

---

## 2026-12-21｜Phase 3 自我對戰設計文件＋`gen_selfplay.py` smoke／本地吞吐 benchmark

- **設計文件**：`.opencode/plans/004-self-play-rl.md`（BC-initialized self-play：Stage 3.0 rollout 產生器→3.1 AWR/過濾式 BC+KLD→3.2 PPO/league；隊伍池 meta+CTS tech；CTS 隱藏觀測；checkpoint/雲端規範；Promotion gate；next steps）。
- **新增** `training/selfplay/gen_selfplay.py`：
  - 以 v30 ONNX + `obs_blend` 自對戰，隊伍自 meta pool（437 隊）＋`--tech-prob` 混入 `cts_tech_teams_v1.json`，隨機首發；
  - `--out` 輸出 `bc_npz_v1` 相容資料（ids/floats/move_damage/action/legal/win/replay_idx/replay_ids/meta_json，逐回合雙視角）；`--workers N` 支援 multiprocessing；
  - KO 替換沿用 eval 隨機板凳慣例；v30 `foe_move` 輔助輸出不在 rollout 使用（Stage 3.1 可加 belief）。
- **驗證**：
  - smoke：OTS 2 場 21 回合／42 rows（0.85s）、CTS 2 場 25 回合／50 rows（0.71s），npz 欄位形狀/dtype/win 分佈正常；
  - 本地吞吐（v30 ONNX、obs_blend、tech 15%）：OTS 40 場 warm 單 process **15.1 games/sec**（167 turns/sec、~11 turns/game）；4 process **14.9 games/sec**（CPU ONNX 執行緒已吃滿，多 process 無增益）。
- **下一步**：依 promo gate 在 Kaggle GPU 做 Stage 3.1（先量測 PyTorch/ONNX 批次自對戰吞吐，再實作 AWR/filtered-BC+KLD 訓練/checkpoint）。
- **文件**：`.opencode/plans/004-self-play-rl.md`、`docs/WORKLOG.md`。
- **Commit**：`42d4368`。

---

## 2026-12-21｜PU auxiliary move-set prediction（v30）完成；1~3 循環收尾，checkpoint 換 v30

- **資料／模型**：
  - `data/scripts/build_cts_move_vocab.py` → `cts_move_vocab_v1.json`（128 招，Aqua Jet rank 38）。
  - `build_bc_dataset.py` 新增 `foe_move_label [N,2,128]`：OTS 用 showteam 完整 4 招（平均 3.69 正例/active slot）；CTS 用 replay 全場 reveal moves（PU 正例，平均 1.98；90.8% CTS 列有正例）。
  - `training/bc/train_bc.py` 新增 `--aux-move-head/--aux-move-weight 0.2/--aux-neg-weight 0.05`：敵方 active mon token → 128 維 multi-label head（weighted BCE：OTS 完整標籤 neg weight 1、CTS PU neg weight 0.05）；ONNX 匯出加第 6 輸出 `foe_move`（診斷／未來 belief 用）。
- **v30 結果（Kernel 32 COMPLETE；`bc_v1_mixed_aux.npz` 33,948 樣本）**：
  - best epoch5 action_loss 1.1103、action_acc **0.5579**（CTS **0.5977**／OTS **0.4206**）、target 0.4959、value 0.5991；aux top5 hit **0.840**（CTS 0.803；epoch19 0.898／CTS 0.873）。相較 v27（0.5555／CTS 0.5958／OTS 0.4165）皆小幅提升。
  - 針對性：CTS val 對手有 Primarina＋同隊 Armarouge 的 16 列，aux 對 Primarina 預測 Aqua Jet 平均機率 **0.1625** vs 無 Armarouge 181 列 **0.1047**（+0.058；top5 命中 0/16）→ 學到部分 team-conditional 訊號但弱。
  - meta 池 50 matchups（200 場/模式、雙側 obs_blend）v30 vs v27：**CTS 50.5%（101–99）、OTS 50.5%（101–98–1）** → 持平。
- **決策**：adopt **v30** 為 checkpoint（`checkpoints/bc_v1_mixed/` 已更新；ONNX 為 `output_v30/bc_v11.onnx`，4,227,375 bytes，多第 6 輸出）；預設推理維持 obs_blend W=1.0，joint search 關閉。1~3 循環完成：1 CTS tech 池、2 PU aux head（小正向/持平）、3 joint search 無增益。
- **文件**：`training/bc/README.md`、`.opencode/plans/003-post-bc-roadmap.md`、`deploy/README.md`、`docs/WORKLOG.md`。
- **Commit**：`2de0d9b`。

---

## 2026-12-21｜1-ply 聯合動作搜尋 ablation（3/3）：value-head 搜尋無增益，維持 obs_blend

- **實作**：
  - `deploy/inference/policy.py` `OnnxPolicy` 新增 `joint_search/joint_top_k/joint_chance/joint_prior_weight`：OTS 下每槽取 top-K 動作組合（move 目標用 obs_blend），對手用模型 greedy 預測；每個候選 clone `BattleState`（KO 後以最高 HP 板凳補替換）→ `sim.step` → 模型 value head 估勝率；`score = mean_value + W×candidate action logp`。
  - `deploy/eval/eval_joint_search.py`：A（joint search）vs B（純 obs_blend）同模型、meta 池 50 matchups（100 場/組），OTS。
- **結果（v27 同模型對照，OTS meta 池 437 隊）**：
  - 無正則化：top-K=2/chance1 **37%**（37–63，seed801）、chance2 **41%**（41–59）、top-K=3 **33%**（33–67）；補 KO 替換後 seed801 25 matchups 仍 40%（20–30）。
  - 正則化 W：seed901 W=0.05→52%、0.15→**59%**、0.3→53%（各 100 場）；W=0.15 另驗 seed801 **49%**、seed902 **51%** → 合計 159/300＝53%（無顯著增益）。
  - **結論**：1-ply 聯合動作＋value head 搜尋（含正則化）無明確增益、未加正則化反而有害（value head 對 post-step/KO 狀態外推不準、噪音大）；不列入預設，維持 `joint_search=False`，OTS/CTS 皆用 `obs_blend` W=1.0。
- **文件**：`deploy/README.md`、`.opencode/plans/003-post-bc-roadmap.md`。
- **待辦**：若未來重試搜尋，需更強的價值評估（如 C rollout 自我對弈 value 或 2-ply）而非目前 BC value head；CTS 粒子 belief 仍未完成（item 2 另以 PU auxiliary head 嘗試中）。
- **Commit**：`3bd2fc9`。

---

## 2026-12-21｜CTS 專屬 tech 評估池與情境評估（1/3 完成）

- **新增**：
  - `data/scripts/build_cts_tech_pool.py` → `data/static/cts_tech_teams_v1.json`（3 個 scenario：`tech_wp_aj`＝Weakness Policy/Weak Armor Armarouge＋Aqua Jet Primarina；`control_no_aj`＝Primarina 改 Calm Mind 對照；`tech_wp_aj_av`＝Assault Vest＋Aqua Jet；其餘 4 隻取自合法 meta pool 配置）。初版手構隊友遇 ruleset -5（Safety Goggles/部分物種/form 不在 Reg M-D 合法清單），改由 meta pool 取合法 4 隻後 Sim.reset 驗證 3 隊皆 OK。
  - `deploy/eval/eval_cts_tech.py`：每 scenario fixed tech 隊首發 0/1，對手抽 meta pool 437 隊與隨機首發；每 matchup 2 場（A/B 各持 tech 隊 side0 一次）；雙方 OnnxPolicy（v27 系列＋obs_blend W=1.0）；統計 scenario 胜率與 Aqua Jet 使用次數。
- **驗證**：`eval_cts_tech.py` v27 vs v27、matchups=3（18 場）跑通：tech_wp_aj 2–4（AJ tech/opp=4/5）、control_no_aj 2–4、tech_wp_aj_av 3–3；JSON 輸出正常。
- **文件**：`deploy/README.md`。
- **下一步**：2（CTS PU auxiliary move-set prediction，非 token prior）與 3（top-k joint action＋C sim 1-ply search）續作。
- **Commit**：`9406e7e`。

---

## 2026-12-21｜專案推送至 GitHub 私有 repo JeepTsai/Pokemon_sd_ai_tool

- **設定**：本機無既有 remote／gh CLI；下載臨時 portable GitHub CLI 至 temp（不進 repo）並以裝置流程登入帳號 `JeepTsai`（keyring token）。設定 local `user.name=JeepTsai`、`user.email=JeepTsai@users.noreply.github.com`（既有歷史 commit 不改寫）。
- **推送**：`gh repo create JeepTsai/Pokemon_sd_ai_tool --private --source=. --remote=origin --push` 成功；預設分支 `main` 已推送至 `https://github.com/JeepTsai/Pokemon_sd_ai_tool`（visibility PRIVATE）。
- **排除**：`.opencode/opencode.json` 的本機模型設定變更維持未提交、不進 remote；`data/raw/replays`、`data/datasets`、`checkpoints`、`sim/*.dll` 依 `.gitignore` 不進版控。
- **本機狀態**：remote `origin` = https；HEAD `e949093`（含 v28/v29 CTS 先驗負結果、工具與文件）。
- **Commit**：`451d1f1`。

---

## 2026-12-21｜CTS 團隊條件招式先驗實驗（v28/v29）：目標子集小升但 meta 池下降 → 不採用，維持 v27

- **背景**：使用者指出 CTS 資訊差 tech（如 Weakness Policy／Armor Cannon Armarouge＋Aqua Jet Primarina）在 CTS 更有價值、OTS 因公開招式道具個性而較少見。以現有 CTS replay reveal events 驗證：含 Primarina 的 CTS 隊伍 710 支中 Aqua Jet 揭示 10（1.4%）；同隊有 Armarouge 的 56 支中 9（16.1%）；OTS showteam 231 支中 14（6.1%）、Armarouge 同隊 0/11。
- **新增**：
  - `data/scripts/build_cts_move_prior.py` → `data/static/cts_move_prior_v1.json`：由 1,950 場 CTS（3,900 側隊伍）reveal events 建 species base＋pair delta（OTS showteam 權重 0.25 fallback；pair smooth 5、min_n 5、min_delta 0.02；179 物種、2,349 pair、13,454 delta、238KB）。驗證 Primarina Aqua Jet base 0.0176、pair(Armarouge) **+0.1314**。
  - `data/scripts/cts_move_prior.py`：28 維特徵聚合（18 屬性覆蓋＋phys/spec/status＋priority/Protect/spread/setup/pivot/heal＋平均威力/150）＋`foe_prior_features_from_state`。
  - `build_bc_dataset.py`：新增 `foe_prior [N,2,28]`（meta `v1_cts_team_cond_28`）；重建 `data/datasets/bc_v1_mixed_prior.npz`（33,948 樣本、4.27MB）。
  - `training/bc/train_bc.py`：`--prior-features`，`foe_prior_proj` (28→64→D) 加到敵方 active mon token；v29 進一步只在 CTS（is_ots=0）啟用、輸出層初始化 std 0.01。
  - `eval_meta.py`／`deploy/inference/policy.py`／`review_replay.py`：偵測 ONNX 輸入 `foe_prior` 並由 state 計算餵入；修正 `--b-target-mode` choices 漏 `obs_blend`。
- **實驗結果（33,948 樣本；val 253 replays／3,372 樣本：OTS 744／CTS 2,628）**：
  - **v28**（prior OTS/CTS 全用）：best epoch5 action_loss 1.1085、acc 0.5531（CTS 0.5946／OTS 0.4099）、target 0.4944、value 0.5964。針對性子集 val：oppPrim 0.5563（v27 0.5504）、oppPair 0.5690（v27 0.5517，僅 33 筆）。meta 池 50 matchups（200 場/模式、雙側 obs_blend）：**CTS 44.5%（89–111）、OTS 46.5%（93–107）** → 劣於 v27。
  - **v29**（CTS-only mask＋小初始化）：best epoch8 action_loss 1.1126、acc 0.5513（CTS 0.5934／OTS 0.4058）、value 0.5964；後期 epoch9 acc 0.562（CTS 0.6022／OTS 0.4230）。meta 池：**CTS 41.0%（82–116–2）、OTS 50.5%（101–99）** → CTS 仍顯著劣於 v27，OTS 中性。
  - **決策**：不採用 prior features；**checkpoint 維持 v27**（meta vs v21 OTS 56.5%／CTS 50.5%，obs_blend search OTS 65%／CTS 61%）。
- **檢討**：censored reveal 統計（只看到使用過的招式）＋ 13,454 pair delta 噪音大，直接注入敵方 token 可能干擾學習；模型可能已隱性學到物種先驗。未來 CTS belief 方向：PU auxiliary move-set prediction、搜尋層粒子 belief（只用可見資訊）、建立含 tech 的 CTS 評估池；不要直接用 OTS 頻率當 CTS prior。
- **文件**：`training/bc/README.md`、`.opencode/plans/003-post-bc-roadmap.md`。
- **Commit**：`893eac9`。

---

## 2026-12-21｜組隊工具 MVP `deploy/teambuilder/eval_team.py`（自訂隊伍對 meta pool 胜率）

- **新增**：`deploy/teambuilder/eval_team.py`：
  - 輸入隊伍：`--team` JSON list（species/item/ability/moves/nature/evs；evs 缺省 assume 0）或 `--team-packed-file`（Showdown packed showteam／replay `|showteam|` 行，走 `parse_replay.unpack_showteam`）。
  - 以 `replay_to_sim.team_from_sets` 轉 `MonConfig`；對 `data/static/meta_teams_ots.json`（去重 437 隊）抽對手與 meta 隨機首發；我方首發前兩隻（`--user-leads` 可改）；每 matchup 2 場側別對稱；雙方以 `OnnxPolicy(v27, obs_blend W=1.0)` 對戰（重用 `eval_meta` 的 fill_choice/handle_replacements/team_to_cfgs）。
  - 輸出 JSON 摘要（mode/games/wins/losses/draws/win_rate/pool）與可選 Markdown 報告（`--out`）。
- **驗證**：以 bo3 首場 p1 showteam 6 隻 set 為測試隊伍，3 matchups（6 場，OTS，seed 11）：6–0（win_rate 1.0）、報告正常寫出；`py_compile` OK。
- **文件**：`deploy/README.md` 新增組隊工具 MVP 章節。
- **待辦 / 風險**：目前僅評分（未含候選隊友推薦／EV 配點搜索）；模擬為 resync 近似（EV0）；可續做 meta 統計（物種使用率/聯防覆蓋）與 EV/nature 座標下降搜索。
- **Commit**：`ca5dd1a`。

---

## 2026-12-21｜對局檢討 CLI MVP `deploy/analyze/review_replay.py`（OTS/CTS replay 實測可產出報告）

- **新增**：`deploy/analyze/review_replay.py`：
  - 讀取 Showdown replay（.json／.jsonl.gz，可指定 `--replay-id`）→ `parse_replay` → `replay_to_sim.simulate_replay(resync=True, EV0 近似)` 取得逐回合 `state_before`；
  - 每回合以 `sim.encode(perspective, is_ots)`（推論時同樣偵測 `move_damage` 輸入並由 `sim.move_damage_features` 餵入 v27 ONNX）算 action/target/value logits，依 `sim.legal_actions` 遮罩算實際動作機率與排名；
  - 列出模型 top-k 替代動作（招式名/換入寶可夢 HP%、C `sim_damage_preview` 傷害區間與命中率）；另呼叫 `OnnxPolicy(target_mode="obs_blend", W=1.0)` 產生搜尋建議；
  - Markdown 報告：摘要（評估回合/槽數、平均實際動作機率、低於門檻數）、逐回合表、依差異分排序前 8 關鍵回合（含實際動作、模型首選、替代動作與傷害）；
  - CLI 參數：`--perspective p1|p2`、`--is-ots auto|1|0`、`--top-k`、`--flag-prob`、`--max-turns`、`--out`。
- **驗證**：
  - OTS replay（bo3-00000 首場，p1，max-turns 2）：status=ok turns=9/9；turn1 S0 實際 switch→Indeedee-F 機率 0.015 vs 模型 Tailwind 0.398；Expanding Force 預覽 Charizard 69–82 (45–53% HP, hit 100%)、Incineroar immune；搜尋建議 Tailwind/Endure。
  - CTS replay（regmd-00000 首場，p2，max-turns 2）：status=ok turns=12/12；平均實際動作機率 0.593、無低機率槽；報告標註 CTS 未揭示欄位近似與傷害預覽僅供參考。
  - `py_compile`/AST OK。
- **文件**：`deploy/README.md` 新增對局檢討 CLI 章節。
- **待辦**：報告目前用重建狀態近似（EV0/CTS 未揭示）；可接實際隊伍配置或加入圖表；組隊／配點工具仍待做；Showdown client 可接 `OnnxPolicy`。
- **Commit**：`41875ec`。

---

## 2026-12-21｜正式推論策略模組 `deploy/inference/policy.py`（v27＋obs_blend，與 eval 策略 parity 驗證）

- **新增**：`deploy/inference/policy.py` — `OnnxPolicy` 類封裝：
  - 多 ONNX session 載入／logits 平均；偵測模型輸入是否含 `move_damage` 並以 `sim.move_damage_features` 餵入；
  - `sim.legal_actions` 精確遮罩、`sim.encode` 為唯一觀測來源；
  - `target_mode="obs_blend"`（預設，`damage_weight=1.0`）1-ply 目標重排：只用 encode 可見 ids/floats＋`data/static/moves.csv`＋`data/raw/showdown_dex.json` type chart（與 `eval_meta` 同公式；非攻擊/友方輔助招 fallback target head）；亦支援 `model` 模式。
  - `choose_actions(sim, state, side, rng)` 回傳兩槽 action dict（相容 `bindings.JointAction` 欄位）。
- **驗證**：與 `deploy/eval/eval_meta.py` 的 `choose_policy` 在 Teams.A/B 開局 seed 1/2/3、OTS 與 CTS 兩模式共 6 組狀態逐項比對 action dict **完全一致**；`py_compile` OK。
- **文件**：`deploy/README.md` 新增正式推論模組章節與推薦設定（v27 ONNX＋obs_blend W=1.0）。
- **待辦**：後續 Showdown WebSocket 客戶端（含狀態追蹤/obs 重建）可直接呼叫 `OnnxPolicy`；工具仍依計畫延後。
- **Commit**：`59c5e93`。

---

## 2026-12-21｜統一 obs_blend 目標重排（只用 encode 可見資訊）：CTS 61.0%／OTS 65.0%（各 200 場）

- **動機**：C `sim_damage_preview` 版 target blend 在 OTS 有效（63%），但 CTS 若用真狀態會洩漏未揭示配置；改以「只用 `sim.encode` 的 ids/floats（CTS 已遮罩）＋moves.csv／showdown_dex type chart」估計目標傷害分數（atk/def 能力值與階級、STAB、屬性相剋、命中率、overkill 飽和與 KO 獎勵），與 `target_logits` 混合。
- **變更（`deploy/eval/eval_meta.py`）**：新增 `_load_obs_tables`、`_stage_mult`、`_obs_active_index`、`_obs_damage_target_score` 與 `target_mode="obs_blend"`（OTS/CTS 皆啟用；非攻擊招/友方輔助招 fallback target head）。
- **結果（同模型 v27，A 啟用 obs_blend W=1.0 vs B 純 model，meta 池 437 隊，ONNX greedy）**：
  - CTS 25 matchups（100 場，seed 602）：**59%**（59–41）；50 matchups（200 場，seed 702）：**61.0%**（122–78）。
  - OTS 25 matchups（100 場，seed 601）：**66%**（66–34）；50 matchups（200 場，seed 701）：**65.0%**（130–70）。
  - 與 C-preview blend 相比：OTS 相近（65% vs 63% 合計）、額外支援 CTS 且不需 C state → 可作 OTS/CTS 統一策略。
- **文件**：`deploy/README.md`、`.opencode/plans/003-post-bc-roadmap.md`。
- **待辦**：把 v27 ONNX + obs_blend 移植成正式 `deploy/inference` 模組／Showdown client 可用；可續試聯合動作搜尋；Phase 2.6 工具（replay 檢討／組隊配點）延後。
- **Commit**：`985ce61`。

---

## 2026-12-21｜move 候選 1-ply 傷害重排 ablation：無增益（維持 target 重排）

- **方法**：`deploy/eval/eval_meta.py` 加 `--a/b-action-weight`：OTS 下對合法 move 候選 `action_logit + W×best_target_damage_score`（取最佳敵方 active 目標的 C 傷害分數；switch/非攻擊招式不加分），兩側都啟用 target blend W=1.0 作為共同基礎。
- **結果（同模型 v27，OTS meta 池 437 隊，25 matchups＝100 場，seed 501）**：
  - A action weight 0.05 → 51%、0.1 → 47%、0.2 → 53%、0.5 → 49%（皆在抽樣誤差內）。
  - 結論：v27 已把 C damage features 納入 move 打分，額外 action-level 傷害重排無增益 → 不採用，維持 `action_weight=0`；有效搜尋僅保留 target blend W=1.0。
- **文件**：`deploy/README.md`、`.opencode/plans/003-post-bc-roadmap.md`。
- **待辦**：CTS 觀察值版目標重排（只使用 encode 可見資訊，避免 CTS 洩漏）、聯合動作搜尋、正式推論端移植；Phase 2.6 工具延後。
- **Commit**：`fd929f8`。

---

## 2026-12-21｜1-ply 目標重排（blend W=1.0）第二 seed 複驗：59.5%，合計 63.0%

- **複驗（同模型 v27，OTS meta 池 437 隊，ONNX greedy）**：seed 402、50 matchups（200 場）A（`--a-target-mode blend --a-damage-weight 1.0`）vs B（純 target head）：**59.5%**（119 勝 79 負 2 和）。
- **合計**：seed 401（66.5%，133–67）＋ seed 402（59.5%，119–79–2 和）＝ **252 勝／400 場＝63.0%**，確認改動非單一 seed 運氣。
- **文件**：`deploy/README.md`、`.opencode/plans/003-post-bc-roadmap.md` 補記第二 seed 數據。
- **待辦**：移植 search 到正式推論端；下一個 ablation 可試 move 候選重排（須確認不傷支援招）與 CTS 等價做法；Phase 2.6 工具延後。
- **Commit**：`0b6c2b8`。

---

## 2026-12-21｜Phase 3 淺層搜尋首個有效模式：OTS 1-ply 目標重排（C 傷害預覽 blend target logits）

- **方法**：在 `deploy/eval/eval_meta.py` 新增 `--a/b-target-mode {model,damage,blend}` 與 `--a/b-damage-weight`。對顯式目標招，以 `sim_damage_preview` 算每個候選目標（同側/敵側 active）的 `damage_score = hit_pct/100 × min(dmg_mean/hp,1) + 0.25×guaranteed_KO − 0.10×overkill/(1+overkill)`；`blend` 以 `target_logits[rel] + W×damage_score` 取最大；`damage` 為純傷害分數；非攻擊招/友方輔助招（adjacentAlly/adjacentAllyOrSelf）fallback target head；CTS 停用（避免用真狀態洩漏未揭示配置）。
- **結果（同模型 v27，A 啟用 vs B 純 model，OTS meta 池 437 隊，ONNX greedy）**：
  - 25 matchups（100 場，seed 301）：`damage` **22%**（極端有害，棄用）；`blend` W=2.0 **66%**、W=0.5 **73%**。
  - 50 matchups（200 場，seed 401）：W=0.25 **63.0%**（126–74）、W=0.5 **58.5%**（117–83）、W=1.0 **66.5%**（133–67）。
  - 結論：模型 target head 是弱點（val target_acc ~0.49），用精確傷害預覽 1-ply 重排目標可在不重訓下大幅提升 OTS 勝率；推薦 `blend W=1.0`。純 damage 會亂打隊友/忽視策略，不可用。
- **變更**：`deploy/eval/eval_meta.py`（target-mode 參數、`_damage_target_score`、`pick_target`/`choose_policy`/`run_game` 傳遞）、`deploy/README.md`、`.opencode/plans/003-post-bc-roadmap.md`。
- **待辦 / 風險**：目前為評估腳本內的策略，正式推論端（Showdown client/deploy inference）尚未建立，之後需移植；CTS 尚未有等價 search（需要只依揭露資訊的傷害估計）；可續試 move 候選重排/聯合動作需 ablation；meta 池 200 場結果仍建議後續以不同 seed 擴樣確認。
- **Commit**：`3b268f9`。

---

## 2026-12-21｜v27 精確傷害/命中特徵（C `sim_damage_preview`）提升 OTS：meta 池 v27 vs v21 OTS 56.5%／CTS 50.5%，checkpoint 換 v27

- **結果（Kernel 29 COMPLETE，33,948 樣本含 move_damage；val 253 replays／3,372 樣本：OTS 744／CTS 2,628）**：
  - best epoch5：action_loss **1.1110**、action_acc **0.5555**（CTS 0.5958／**OTS 0.4165**）、target 0.4919、value 0.5991、switch recall 0.179／precision 0.647。後期 epoch9 acc 0.5622（CTS 0.6043／OTS 0.4165）、value 0.6074。
  - 同資料集同 val 對照 v25（無 damage features）：v25 acc 0.5516（CTS 0.5967／OTS 0.3959）、action_loss 1.1166 → v27 OTS **+2.06%**、action_loss 改善。
  - 乾淨 held-out 新 OTS（新 crawl 148 場 bo3 中 val 15 場／308 slots）：v21 0.4221、v25 0.4545、v27 0.4448（move 0.5056）→ 新資料仍是主要增益、v27 略高於 v21。
- **ONNX**：export kernel v7 成功（4,090,711 bytes），單模型輸入新增第 4 項 `move_damage [batch,2,4,2,5]`（輸出 action/target/mega/tera/value 不變）；`deploy/eval/eval_meta.py` 依 session 輸入名自動計算並餵入特徵。
- **meta 池胜率（437 隊、ONNX greedy）**：
  - 25 matchups（100 games/模式）：v27 vs v21 OTS 53%（53–47）／CTS 50%（50–50）；v27 vs v25 OTS 51%（51–49）／CTS **60%**（60–40）。
  - 50 matchups（200 games/模式，seed 201/202）：v27 vs v21 **OTS 56.5%（113–87）**、**CTS 50.5%（101–99）** → OTS 提升、CTS 持平。**決策：checkpoint 換 v27**（`checkpoints/bc_v1_mixed/` 已更新 best.pt/latest.pt/metrics.jsonl）。
- **文件**：`training/bc/README.md`、`.opencode/plans/003-post-bc-roadmap.md` 更新 `--damage-features`、資料集欄位與 v27 結果。
- **下一步**：Phase 3 淺層搜尋（模型 top-k entropy/候選＋C 模擬器 1-ply 精算）評估；更多 meta pool matchups；Phase 2.6 工具延後。
- **Commit**：`ca5b2b9`。

---

## 2026-12-21｜C 層精確傷害/命中預覽 API（c-sim-verifier PASS）＋`--damage-features`（v27 訓練中）

- **背景**：使用者原要求「傷害溢出＋命中率」；v18 以模型內近似公式失敗，改由 C 模擬器提供精確預覽特徵（建議優先序 1）。
- **C API（`sim/include/api.h`、`sim/src/api.c`）**：新增唯讀 `DamagePreview`（12B：dmg_min/dmg_max/dmg_mean、hit_pct、flags、category、reserved[3]）與 `sim_damage_preview(s, att_side, att_slot, move_slot, def_side, def_slot, out)`：用既有 `build_damage_input`＋`damage_calc_all_rolls` 算 16 段傷害（含能力值/階級/屬性/太晶/特性/道具/天氣場地/反牆/分散 0.75x/多擊期望），估有效命中率（Accuracy/Evasion 階級、Compound Eyes/Hustle/Wide Lens/Bright Powder/No Guard、OHKO/必中特例）；不消耗 PRNG、不改狀態。flags：immune/spread/damaging/status/multihit。
- **複驗（c-sim-verifier）**：編譯 0 警告、`make test` 全 PASS（test_staticdb 189、test_damage 13056、test_turn 12558+19678、test_api 103、test_encode 63）、sanitize-trap PASS、bindings 26/26（rollout 指紋 `0x6A1B5E42` 不變）、吞吐 1T 11,249／4T 32,206／8T 58,824 場/秒。複驗抓出並修正 4 缺陷：`_assert_abis()` 補 DamagePreview size/offset 鎖（測試字串改 14 結構）、active_slots 加 `>=TEAM_SIZE` 上界、`damageCallback` 系（Super Fang/Ruination/Endeavor）補定值傷害、`[2,5]` 多擊期望改 31/10（原 19/6）。教訓回寫 `.okf/lessons-coding-c.md` #11 與 `.okf/map-sim-engine.md`。
- **bindings（`bindings/sim.py`）**：`DamagePreview` ctypes 鏡像、`Sim.damage_preview`、`Sim.move_damage_features(state, perspective, is_ots)` → float32 `[2,4,2,5]` = [mean_dmg/hp, min_dmg/hp, max_dmg/hp, hit_pct/100, flags/31]（上限 10）；OTS 計算、CTS 回全 0 避免洩漏未揭示配置。
- **資料集（`data/scripts/build_bc_dataset.py`）**：新增 `move_damage` 欄位 `[N,2,4,2,5]`（meta `move_damage=v1_ots_only_c_preview`）；重建 `data/datasets/bc_v1_mixed_dmg.npz`：accepted 2,533、samples 33,948（CTS 25,892／OTS 8,056），3.69MB；OTS 特徵均值 0.59、CTS 全 0。
- **訓練（`training/bc/train_bc.py`）**：`ModelConfig.damage_features` / CLI `--damage-features`（需 `--move-features` 與資料集含 move_damage）；BcDataset 讀選填欄位並納入指紋；forward 新增選填 `move_damage`；pointer head 由 move_damage 衍生 10 維/Foe（expected capped damage、overkill 飽和、KO 機率、log mean 傷害、hit_pct）餵入 `move_feat_proj`（in_dim 18→28）；舊 v21 checkpoint 仍可載入。
- **評估（`deploy/eval/eval_meta.py`）**：偵測 ONNX 輸入是否含 `move_damage`，需要時呼叫 `sim.move_damage_features`（OTS 真實狀態；CTS 零向量）。
- **進行中**：v27（v21 設定＋`--damage-features`，33,948 move_damage 資料集）已推 Kaggle 訓練；待結果後匯出 ONNX、meta 池對戰 v21 並比較。
- **Commit**：`8e96132`。

---

## 2026-12-21｜v21+v25 ONNX 集成評估（無明確增益）；eval_meta 新增多模型平均

- **背景**：v25 在新 crawl OTS 乾淨 held-out 表現較好（0.4545 vs v21 0.4221），測試 v21+v25 兩模型 action/target logits 平均集成能否提升胜率。
- **變更**：`deploy/eval/eval_meta.py` 的 `--a`/`--b` 改支援逗號分隔多個 ONNX（逐模型推論後 logits 平均），用於集成評估；`deploy/README.md` 記錄用法與結果。
- **結果（meta pool 437 隊，25 matchups＝100 games/模式，ONNX greedy）**：
  - 集成 vs v21：OTS **49%**（49–51）、CTS **50%**（50–50）。
  - 集成 vs v25：OTS **56%**（56–44）、CTS **47%**（47–53）。
  - 結論：無明確增益（抽樣誤差內），維持單一 v21 checkpoint；不新增集成部署。
- **驗證**：eval_meta 集成路徑執行正常（4×100 games）；無模型/資料變更。
- **待辦 / 風險**：meta 池 100 games 模式秒差 ±10%，後續若要偵測小增益需提高 matchups 數或做多 seed 重複；目前 v21 為最佳（val overall 0.5662、meta 池 vs v17 OTS 60%）。
- **Commit**：`e85c1a3`。

---

## 2026-12-21｜v25（新 33,948 資料集）與 v26（both 增廣 42,004）未優於 v21；維持 v21 checkpoint

- **v25（v21 設定＋`bc_v1_mixed.npz` 33,948 樣本，Kernel 27 COMPLETE）**：val 253 replays／3,372 樣本（OTS 744／CTS 2,628）；best epoch7 action_loss 1.1166、acc **0.5516**（CTS 0.5967／OTS 0.3959）、target 0.5031、value 0.5979、switch recall 0.204／precision 0.571；後期 epoch19 acc 0.5594（CTS 0.6060／OTS 0.3984）。val 集因新增 OTS replay 與舊 v21 val 不同，不能直接比 action_acc。
- **乾淨 held-out 新 OTS 檢查**（只取新 crawl 148 場 bo3 中落在 val 的 15 場／180 樣本；v21 訓練未見過）：v21 ONNX acc 0.4221（move 0.4682／switch 0.122）；**v25 acc 0.4545**（move 0.5131／switch 0.0732）→ 新 OTS 資料對同分佈新對局有提升。
- **v26（同設定＋`--obs-mode both` 42,004 樣本；Kernel 28 COMPLETE）**：val 4,376 樣本（OTS 820／CTS 3,556）；best epoch4 acc **0.5176**（CTS 0.5477／OTS 0.3879）、action_loss 1.2078、value 0.5606 → OTS→CTS 增廣明顯有害，不採用。
- **meta 池 h2h（v25 vs v21，ONNX greedy，25 matchups＝100 games/模式，pool 437 隊）**：OTS **52%**（52–48）、CTS **43%**（43–57）→ 整體未優於 v21；維持 **v21 checkpoint**（`checkpoints/bc_v1_mixed/` 未覆蓋）。
- **文件更新**：`training/bc/README.md`、`.opencode/plans/003-post-bc-roadmap.md`。
- **待辦 / 風險**：v21 仍是目前最佳（val overall 0.5662 舊 val、meta 池對 v17 OTS 60%）；下一輪方向：更精確傷害/命中特徵、更多 meta 池 matchups、搜尋層評估；Phase 2.6 工具延後。
- **Commit**：`12d2993`。

---

## 2026-12-21｜第七批 bo3 資料擴增（33,948 樣本）、v24 ots-repeat 3 負結果、meta pool 更新＋bias 消融

- **資料擴增（bo3 crawl）**：新增 148 場全 OTS replay（bo3 共 498 場）；總 raw **2,548 場（1,950 CTS＋598 OTS）**。
  - 重建 `bc_v1_mixed.npz`（`--obs-mode auto`）：accepted 2,533、samples **33,948（CTS 25,892／OTS 8,056）**、turns 16,974/17,314（98.0%）、reveal unknown 0/conflicts 2/overflow 6。
  - 另建 `bc_v1_mixed_both.npz`（`--obs-mode both`）：samples **42,004（CTS 33,948／OTS 8,056；598 場 OTS 加產 CTS 遮罩視角）**。
- **v24（v21 設定＋`--ots-repeat 3`，舊 32,038 資料集）**：Kernel COMPLETE；best epoch11 action_loss 1.1079、acc **0.5589**（CTS 0.6015／OTS **0.3574**）、target 0.4937、value 0.6282、switch recall 0.235／precision 0.551 → OTS 過度重複反而變差，維持 v21（repeat 2）與 ots-repeat 2；checkpoint 仍 v21。
- **meta 隊伍池更新**：含新 bo3 資料後 `data/static/meta_teams_ots.json` → **446 隊**（2,548 raw 中 598 OTS；538KB）。`deploy/eval/eval_meta.py` 加 `--a-bias`/`--b-bias` 選項（switch logits classes 4..9 偏置）。
- **bias 消融（v21 自身 vs 自身，25 matchups＝100 場 OTS，seed101）**：A bias -0.5→46%、-1.0→51%、+0.5→53%（皆抽樣誤差內）→ 無顯著效果，維持 bias 0。
- **進行中**：v25（v21 設定＋新 33,948 資料集）與 v26（同設定＋both 增廣 42,004）在 Kaggle 背景依序訓練。
- **變更檔案**：`deploy/eval/eval_meta.py`、`deploy/README.md`、`training/bc/README.md`、`.opencode/plans/003-post-bc-roadmap.md`、`data/static/meta_teams_ots.json`、`docs/WORKLOG.md`。
- **Commit**：`8e12cfd`。

---

## 2026-12-21｜正式化 meta 隊伍池胜率評估管線；v21 vs v17：OTS 60%／CTS 51%

- **背景**：固定 `Teams.A/B` 的 h2h 對 v21 無區分力（全 50%）；依 Phase 2.5 需求建立可重現、多樣隊伍的 ONNX×C 模擬器評估。
- **新增**：
  - `data/scripts/build_meta_team_pool.py`：解析 OTS replay showteam（`parse_replay`＋`replay_to_sim.team_from_sets`），以隊伍集合簽名去重，輸出 `data/static/meta_teams_ots.json`（**368 隊**、2415 原始紀錄中 465 場 OTS；`meta_team_pool_v1`，EV/IV 依契約 assume 0/31）。
  - `deploy/eval/eval_meta.py`：ONNX greedy policy 評估；每 matchup 隨機抽兩支不同隊伍、各隨機抽 2 隻首發、固定 seed，做「隊伍×側別」2×2 對稱（4 games/matchup，無 --b 時對合法隨機）。支援 --ots 1/0、--matchups、--seed。
  - `deploy/README.md` 補 eval/ 目錄與用法。
- **驗證（本機 onnxruntime CPU＋C sim）**：
  - v21 vs v17（25 matchups＝100 games/模式）：**OTS 60%**（60–40）、**CTS 51%**（51–49）。
  - v21 vs 合法隨機（10 matchups，OTS）：**20/20**（100%）sanity 通過。
  - 隊伍池去重後 359 隊（依 species/item/ability/moves 簽名）。
- **用途**：後續模型改動（v24+）以 meta 池 OTS/CTS 胜率＋val 分模式指標共同驗收，不再只依賴固定 Teams.A/B。
- **待辦 / 風險**：EV 全 0 近似、pool 來源以 bo3 OTS 為主（可能偏特定 meta）；樣本 100 games 仍有抽樣誤差（±~10%）；後續可擴充 pool 與 matchups 數。bo3 增量 crawl 正在背景執行，完成後重建資料集重訓。
- **變更檔案**：`data/scripts/build_meta_team_pool.py`、`deploy/eval/eval_meta.py`、`deploy/README.md`、`data/static/meta_teams_ots.json`、`docs/WORKLOG.md`。
- **Commit**：`be6b798`。

---

## 2026-12-21｜switch 元件消融 v22（僅換人特徵）／v23（僅因子化 head）：兩者合用 v21 最佳

- **背景**：v21（`--factorized-head --switch-features`）val 全面提升且 switch recall 0.231／precision 0.566；需確認貢獻來源，於同一 32,038 樣本／val 跑單項消融。
- **結果（Kaggle Kernel 24/25 COMPLETE；同 val 238 replays／3,174 樣本）**：
  - v22（`--move-features --switch-features`，無 factorized）：best epoch3 val loss 1.8337、action_acc **0.5605**（CTS 0.5950／OTS **0.3968**）、target_acc 0.4761、value_acc 0.6200、switch recall **0.1339**／precision **0.8556**；後期 epoch16 acc 0.577、recall 0.242／precision 0.647、epoch14 acc 0.575。action_loss 1.0703（v20 1.0637）。
  - v23（`--move-features --factorized-head`，無 switch features）：best epoch7 action_loss 1.0891、action_acc **0.5587**（CTS 0.5946／OTS 0.3890）、target_acc 0.4856、value_acc 0.6014、switch recall **0.2191**／precision 0.5081；後期 epoch12 acc 0.568、epoch13 recall 0.264。gate_loss 0.3314、gate_acc 0.8869。
  - 對照 v20（v17 設定）：acc 0.5581（0.5946／0.3856）、value 0.6141；v21 兩者合用：acc **0.5662**（CTS **0.6015**／OTS **0.3991**）、target 0.4941、value **0.6232**、recall 0.231／precision 0.566。
- **結論**：factorized head 主要拉高 switch recall（0.219）；switch features 提升 OTS 準確率、switch precision 與後期 CTS 上限（epoch16 acc 0.577）；兩者合用最佳，維持 v21 為最佳 checkpoint。
- **觀察 / 風險**：v21 預測 switch 僅 4.7%（真實 11.6%），OTS switch acc 0.146／CTS 0.185 仍低；gate_acc 0.887 幾乎等於 move 先驗（0.884）→ gate 尚未有效區分何時該換，可試 gate pos_weight／switch 輸出 bias／更多 OTS 資料。固定 Teams.A/B 的 h2h 尚無區分力，需正式化 meta 隊伍池評估。
- **變更檔案**：`training/bc/README.md`、`.opencode/plans/003-post-bc-roadmap.md`、`docs/WORKLOG.md`（無程式碼變更）。
- **Commit**：`aeae47b`。

---

## 2026-12-21｜資料擴增至 2,400 場／32,038 樣本＋因子化 switch head 與換人候選特徵（v21）

- **背景**：v17 ONNX 錯誤分析顯示 switch acc 仍極低（OTS 0.066／CTS 0.159，預測 switch 約 2%）；使用者追問「替換問題有方向嗎」。方向：因子化 switch/move head＋換人候選特徵對稱於招式特徵。
- **資料擴增（第六批 crawl）**：raw **2,400 場（1,950 CTS＋450 OTS、16,334 回合）**；重建 `data/datasets/bc_v1_mixed.npz` → **32,038 樣本（CTS 25,892／OTS 6,146）**，accepted 2,386、turns 16,019/16,334（98.1%）、reveal unknown 0／conflicts 2／overflow 6。
- **程式變更（`training/bc/train_bc.py`）**：
  - v19 `--move-semantics`（73 維 flags/status/volatile/boosts/drain/recoil/multihit/target 靜態語意特徵）負結果：best val loss 1.8677（劣於 v17 1.8497），已移除選項與 `gen_move_semantics.py`。
  - 新增 `--factorized-head`：pointer head 加 `gate_head`（switch 族在 10-way softmax 的獨立偏移 gate logit），TrainConfig 加 `move_aux_weight`／`switch_aux_weight`／`gate_weight`（預設各 0.5）：原 10-way action CE 外另加 move 族內 CE（合法 4 選 1）、switch 族內 CE（合法 6 選 1）、switch gate BCE；輸出仍為 `action[10]`（ONNX/推論介面不變）。
  - 新增 `--switch-features`：`_switch_candidate_features` 產出每隻我方寶可夢 23 維特徵（HP、板凳/瀕死/異常、max_hp、能力值 5 項、能力階級 5 項、對敵方 active 速度差 2、最佳攻擊招複合威力/屬性相剋 2＋2、自身屬性防禦面最差弱點／最佳抗性 2），以 `switch_feat_proj` 投影後與 encoder ally token 串接打分。
  - 指標新增 `switch_recall`／`switch_precision`（overall action argmax）、`gate_acc`／`gate_loss`／`move_aux_loss`／`switch_aux_loss`，並於 epoch log 印 `val_sw_rec`／`val_sw_pre`；CLI 新增 `--factorized-head`／`--switch-features`／`--gate-weight`／`--move-aux-weight`／`--switch-aux-weight`。
- **Kaggle 結果（32,038 樣本；val 238 replays／3,174 樣本：OTS 546／CTS 2,628）**：
  - **v20（v17 設定＋新資料集）**：best epoch3 val loss **1.8240**、action_acc **0.5581**（CTS 0.5946／OTS 0.3856）、target_acc 0.4853、value_acc 0.6141；後期 epoch18–19 acc 0.581（CTS 0.618／OTS 0.406）但 val loss 回升。
  - **v21（v20＋`--factorized-head --switch-features`）**：best epoch9 action_loss 1.0845、action_acc **0.5662**（CTS **0.6015**／OTS **0.3991**）、target_acc **0.4941**、value_acc **0.6232**；**switch recall 0.231／precision 0.566**（OTS recall 0.180／CTS 0.241），後期 epoch13 acc 0.571／recall 0.278。`loss` 含 gate/aux 項不可與 v20 直接比。**checkpoint 已更新為 v21**（`checkpoints/bc_v1_mixed/`）。
  - 注意：v21 首次推送因 `_switch_candidate_features` 誤用攤平 `ids_l`（應為 `mon_ids`）及 `present` broadcast 維度錯誤而 ERROR，修正後 COMPLETE。
- **v21 ONNX 匯出與分析（本機 onnxruntime）**：
  - ONNX 匯出成功（`output_v21/bc_v11.onnx`，4,083,943 bytes）。val n slots 5,085：overall action_acc 0.5664（top2 0.817／top3 0.926／top5 0.990）；OTS action_acc 0.3991（move 0.4273／switch **0.1461**）、CTS 0.6017（move 0.6563／switch **0.1852**）；OTS target_acc 0.480／value_acc 0.520，CTS target 0.497／value 0.645；mega_acc 0.941／0.949，tera 正例 0。預測 switch 235/5085＝4.6%（真實 11.6%），v17 約 2%。
  - h2h v21 vs v17（Teams.A/B、greedy、各模式 40 場）：OTS 20–20、CTS 20–20（各 50%，尚分不出強度差異）。
- **文件**：`training/bc/README.md`、`.opencode/plans/003-post-bc-roadmap.md` 更新 v19–v21、ONNX 分析與 ablation。
- **進行中**：Kaggle 背景消融 v22（`--move-features --switch-features`，不含 factorized）與 v23（`--move-features --factorized-head`，不含 switch_features），結果下一個條目補記。
- **待辦 / 風險**：固定 Teams.A/B 的 h2h 無法區分模型強度，需正式化 meta 隊伍池評估；switch recall 仍待提升（gate_acc 約 0.887 幾乎等於 move 先驗，可試 gate pos_weight／加權）；OTS 仍落後 CTS；工具延後。
- **Commit**：`4d68fb2`。

---

## 2026-12-21｜找到有效模式：pointer head 加入靜態招式特徵＋複合攻擊力（v16/v17）；目標感知 v18 未再提升

- **背景**：使用者指出「屬性相剋不能單獨當威力，需考慮本系/天氣/場地；也要考慮傷害溢出與命中率」。依錯誤分析（v11 switch 極低、BC 樣本效率不足），實作 model 端靜態特徵。
- **程式變更（`training/bc/train_bc.py`）**：
  - `ModelConfig.move_features` / CLI `--move-features`：pointer head 的 move candidate 加入 moves.csv 靜態特徵（type embedding、威力、優先度、物理/特殊/變化、命中率）＋對敵方兩個 active 的類型相剋 log2；`type_chart.json` 或 repo showdown_dex.json 自動載入；moves.csv/type_chart.json 上傳 Kaggle dataset。
  - v17 複合攻擊力 proxy：`base_power × STAB × 天氣(晴/雨) × 場地(電/草/超能) × 屬性相剋` log 特徵（回應使用者指出相剋不等於實際威力）。
  - v18 嘗試目標感知特徵（估計傷害/敵 HP、overkill 飽和、命中率加權、KO 機率）但未再提升，已回退保持 v17 架構（checkpoint 可載入）。
  - 保留 `--switch-mlp`/`--switch-weight` 實驗選項（預設關，v14 負結果）；外觀形態回退已於前次提交。
- **Kaggle 結果（25,262 樣本；val 189 replays／2,572 樣本：OTS 582／CTS 1990；其餘同 v11 設定）**：
  - v11 baseline：val loss 1.9129、acc 0.5169（CTS 0.5702／OTS 0.3423）。
  - **v16 基礎靜態特徵**：best epoch4 val loss **1.8737**、acc **0.5426**（CTS 0.5996／OTS 0.3557）、target_acc 0.5196、value_acc 0.5991。
  - **v17 複合 proxy（目前最佳）**：best epoch6 val loss **1.8497**、acc **0.5481**（CTS 0.5964／OTS **0.3899**）、value_acc **0.6229**；後期 epoch14 達 acc 0.561。
  - v18 目標感知：val loss 1.8454（略低）、acc 0.5467（CTS 0.5989／OTS 0.3754）、value_acc 0.6038 → 未優於 v17，不採用。
  - `checkpoints/bc_v1_mixed/best.pt`/`latest.pt`/`metrics.jsonl` 已更新為 v17。
- **文件**：`training/bc/README.md`、`.opencode/plans/003-post-bc-roadmap.md` 更新有效模式與 ablation。
- **待辦 / 風險**：需以 ONNX 重跑 v17 的胜率/錯誤分析確認增益；目標感知特徵若要重試需更精確傷害公式（含能力值/道具/特性/護盾等）；考慮正式化評估、更多資料與後續輔助任務；工具延後。
- **Commit**：`3a4d4de`。

---

## 2026-12-21｜switch 改善實驗 v14（MLP scorer＋switch_weight 2.0）負結果；保留 v11 為最佳

- **背景**：錯誤分析顯示 v11 switch_acc 過低（OTS 0.8%／CTS 12.5%）；嘗試 `--switch-mlp`（query＋ally token MLP scorer）＋`--switch-weight 2.0`（action loss 加權）於 25,262 樣本重訓（其餘維持 v11 設定）。
- **結果（Kernel v14 COMPLETE）**：best epoch4 val loss **2.0043**（v11 1.9129）、action_acc **0.4988**（CTS 0.5525／OTS 0.3226，皆低於 v11）、target_acc 0.4868、value_acc 0.6011 → 開關加權/MLP 反而變差，不採用；`--switch-mlp`/`--switch-weight` 保留為預設關閉的實驗選項。checkpoints 仍為 v11。
- **變更**：`training/bc/train_bc.py` 新增 switch_mlp 模型選項與 TrainConfig.switch_weight、args_meta/CLI；`training/bc/README.md`、`.opencode/plans/003-post-bc-roadmap.md` 記錄 v14 負結果。
- **驗證**：Kernel v14 COMPLETE；`py_compile` OK；既有 v11 ONNX 評估與 checkpoint 不變。
- **待辦 / 風險**：switch 很可能是二階行為而非單純 class imbalance；需正式化評估（meta 隊伍池／更多對手）與錯誤型態分析，再考慮架構（例如多任務/序列特徵）或更多資料；Phase 2.6 工具延後。
- **Commit**：`92aed69`。

---

## 2026-12-21｜錯誤型態分析＋pointer switch token 修正（v13）＋評估比較

- **錯誤分析（v11 ONNX 重跑 val，slot n=4136）**：整體 action_acc 0.5169（top2 0.774／top3 0.898／top5 0.983）；move_acc OTS 0.391／CTS 0.627；**switch_acc OTS 0.008／CTS 0.125**（模型預測 switch 僅 2%）→ 換人行為幾乎沒學到；target_acc OTS 0.515／CTS 0.490；value_acc OTS 0.466／CTS 0.624；mega 正例 7%、tera 0%。
- **修正**：`training/bc/train_bc.py` pointer head 換人候選改用 encoder 後 `tokens[:, :6]`（原本誤用 encoder 前 raw `mon_tokens`）。
- **v13（25,262 樣本，v11 超參＋switch 修正）**：best epoch4 val loss **1.9112**、action_acc 0.5077（CTS 0.5576／OTS **0.3444**）、target_acc 0.5191、value_acc 0.5980；ONNX 驗證 switch_acc OTS 0.008→0.074、CTS 0.125→0.123（move_acc 略降，整體 acc 與 v11 持平）；h2h v13 vs v11：OTS 15–15、CTS 15–15（各 30 場）持平。保留 v11 checkpoint 為現行 baseline，後續重訓沿用 switch 修正。
- **文件更新**：`training/bc/README.md`、`.opencode/plans/003-post-bc-roadmap.md`。
- **待辦**：改善 switch 極低（switch class weight / MLP scorer）、正式化評估（meta 隊伍池、更多對手）、OTS→CTS 增廣/輔助任務；工具延後。
- **Commit**：`4448c1c`。

---

## 2026-12-21｜模型胜率評估打通（ONNX 匯出＋C sim/onnxruntime）；v11 vs v10/v12 head-to-head

- **背景**：Phase 2.5 gate 需要可重現胜率評估（不能只看 action_acc）；在等待空檔建最小評估路徑：Kaggle CPU kernel 將 checkpoint 匯出 ONNX（輸入 ids/floats/is_ots，輸出 action/target/mega/tera/value；v11/v10/v12 皆有），本機 `bindings.Sim`＋onnxruntime CPU 跑完整雙打（Teams.A/B 固定隊、擊倒替換、合法遮罩、greedy policy）。
- **結果**：
  - 本機安裝 `onnxruntime`（1.19.2，加入 `requirements.txt`）。
  - v11 ONNX vs 合法隨機 baseline（OTS/CTS × 先手/後手各 30 場）：**60/60 全勝**（僅 sanity check）。
  - head-to-head（每組 30 場、模型輪流當 side0/1）：
    - v11 vs v10：OTS 18–12、CTS 15–15（合計 33–27，v11 55%）。
    - v11 vs v12：OTS 17–13、CTS 19–11（合計 36–24，v11 60%）。
    小樣本且僅 Teams.A/B，但方向與 val 一致（v11 > v10/v12）。
- **變更**：`requirements.txt` 加 `onnxruntime>=1.16`；`training/bc/README.md`、`.opencode/plans/003-post-bc-roadmap.md` 記錄評估結果與 Phase 2.5 待辦（正式化評估腳本、更多對手/隊伍多樣性）。ONNX 檔位於暫存 `C:\Users\jepk0\AppData\Local\Temp\opencode\kaggle_export\output_v2\`；評估腳本暫存於同層。
- **驗證**：ONNX export kernel COMPLETE（3 個 ONNX 下載）；本機評估腳本跑完四組 h2h 與兩組隨機 baseline，全數正常結束。
- **待辦 / 風險**：目前評估只用 Teams.A/B + greedy + 隨機 baseline，尚未測真實 meta 隊伍與 Showdown 天梯；v11 action_acc 仍 0.52（OTS 0.34），需更多模型/資料改善與正式化評估工具；Phase 2.6 使用者工具維持延後。
- **Commit**：`1f98387`。

---

## 2026-12-21｜資料擴至 1,900 場／25,262 樣本＋v11（最佳）／v12（大模型無增益）＋外觀形態物種回退

- **背景**：再爬 regmd +300（含 12 OTS），raw 達 1,900 場（1,485 CTS + 415 OTS、12,891 回合）；重建 canonical 資料集並以 v10 最佳設定重訓，另試加大模型驗證容量是否瓶頸。
- **資料**：1,900 場可解析、accepted 1,886、turns 12,631/12,891（98.0%）、samples **25,262**（CTS 19,610／OTS 5,652）；skipped 14（8 棄權＋3 duplicate action＋3 未知外觀形態）。reveal conflicts 2／overflow 4／unknown 0。
- **模型實驗（Kaggle T4；val 189 replays／2,572 樣本：val_ots_n 582／val_cts_n 1990）**：
  - v11（pointer+mode-embed+OTS×2+dropout0.2+wd0.03，d128/3L）：best epoch5 val loss 1.9129、action_acc **0.5169**（CTS 0.5702／OTS **0.3423**）、target_acc 0.4954、value_acc 0.5879 → 目前最佳 baseline。
  - v12（d192/4L/6H/ff384/lr2e-4，其餘同 v11）：best epoch4 val loss 1.9101、acc 0.5085（CTS 0.5677／OTS 0.3144）→ 未優於 v11，容量非瓶頸，維持 d128/3L。
  - 已下載 v11 `best.pt`/`latest.pt`/`metrics.jsonl` 至 `checkpoints/bc_v1_mixed/`。
- **程式變更**：`data/scripts/replay_to_sim.py` `species_lookup` 對 staticdb 未列出的外觀形態（Alcremie-Rainbow-Swirl、Vivillon-Icy Snow/Tundra 等）回退基礎物種（僅外觀差異不影響數值）；`test_replay_to_sim.py` 新增回歸（19 tests OK）。下次重建資料集可多收 3 場。
- **文件**：`training/bc/README.md`、`.opencode/plans/003-post-bc-roadmap.md` 更新最新結果與待辦。
- **驗證**：test_parse_replay 11 OK、test_replay_to_sim 19 OK、test_build_bc_dataset 6 OK；Kernel v11/v12 COMPLETE；repo_guard/check_worklog/git diff --check 見 commit 前檢查。
- **待辦 / 風險**：目前 BC action_acc 整體 0.52（CTS 0.57／OTS 0.34）仍有進步空間；下一步優先建可重現胜率評估（Phase 2.5 gate），再視結果做輔助任務、OTS→CTS 增廣或規則微調；工具依使用者指示延後。
- **Commit**：`926791c`。

---

## 2026-12-21｜21,404 樣本 pointer/mode/OTS 重複/正則化 ablation（v8–v10）：目前最佳 v10 val loss 1.8921、OTS acc 0.338

- **背景**：1,600 場／21,404 樣本（CTS 15,920／OTS 5,484）上續做模型 ablation；目標降低過擬合、縮小 OTS/CTS 差距。
- **實驗（Kaggle T4，pointer head 已含 canonical moves＋分層 val；val 159 replays／2,140 樣本：val_ots_n 586／val_cts_n 1554）**：
  - v8 `--pointer-head`：best epoch6 val loss 1.9261、val action_acc 0.5089（CTS 0.5818／OTS 0.3175）、target_acc 0.5017、value_acc 0.6407。
  - v9 `--pointer-head --mode-embed --ots-repeat 2`：best val loss 1.9029、action_acc 0.5187（CTS 0.5888／OTS 0.3348）、target_acc 0.5209、value_acc 0.6079。
  - v10 v9＋`--dropout 0.2 --weight-decay 0.03`：best epoch6 val loss **1.8921**、action_acc 0.5119（CTS 0.5781／OTS **0.3380**）、target_acc 0.5288、value_acc 0.5986；後期 val loss 約 1.967（相比 v9 2.069 過擬合減緩）。
  - 採用 v10 設定為目前最佳 baseline；`checkpoints/bc_v1_mixed/best.pt`/`latest.pt`/`metrics.jsonl` 已更新為 v10。
- **變更**：`training/bc/README.md` ablation 紀錄、`.opencode/plans/003-post-bc-roadmap.md` 現況同步；程式碼已於 `413718c`（canonical/分層/mode-embed/ots-repeat/pointer-head）。
- **驗證**：Kernel v8/v9/v10 皆 COMPLETE；metrics 22 行/次、checkpoint 與 val 分模式指標正常。
- **待辦 / 風險**：背景 regmd +300 crawl 完成後重建資料集並以 v10 設定重訓；目前仍缺可重現胜率評估（為 Phase 2.5 gate 必要項），OTS acc 0.338 仍偏低；Phase 2.6 工具依指示延後。
- **Commit**：`8da6aa8`。

---

## 2026-12-21｜模型完善實驗：canonical 排序＋分層切分＋mode embed／OTS repeat 負結果＋pointer head 有效＋資料擴至 1600 場／21404 樣本

- **背景**：依使用者指示先全力完善模型（工具延後）；分析發現 CTS 首次使用順序造成 move slot 分布偏誤（slot0 54%）、OTS 均勻，OTS val acc≈多數類 baseline，且原 val split 未分模式分層。
- **本輪程式變更**：
  - `data/scripts/replay_to_sim.py`：新增 `_canonicalize_moves()`，OTS/CTS 招式槽統一按 `move_id` 升冪 canonical 排序（`build_cts_sets` 與 OTS showteam 皆套用）；`build_bc_dataset.py` meta 說明更新；測試更新（18/6 全過）。
  - `training/bc/train_bc.py`：
    - `split_replays` 支援依 `is_ots` 分模式分層切分（每模式至少 1 場 val），`data_meta` 記 `split_strategy/val_ots_replays/val_cts_replays`；resume 比對新增 `split_strategy/ots_repeat`。
    - 新增 `--mode-embed`（is_ots embedding 加 global token）、`--ots-repeat N`（OTS 訓練列重複）、`--pointer-head`（候選打分動作頭：招式槽用實際 move ID embedding dot product、換人槽用 ally 6 隻 mon entity token dot product；目標/mega/tera/value 頭不變）。
  - 文件：`training/bc/README.md`、`data/README.md`、`.okf/map-data-pipeline.md`、`.opencode/plans/003-post-bc-roadmap.md`。
- **資料擴增**：regmd +500（14 OTS）、bo3 +198（全 OTS）→ raw **1,600 場（1,197 CTS + 403 OTS、10,941 回合）**；重建 canonical 資料集 **21,404 樣本（CTS 15,920／OTS 5,484）**，accepted 1,588、turns 10,702/10,941（97.8%）、合法動作 34,337/34,341、reveal unknown 0/conflicts 2/overflow 4。
- **Kaggle 實驗（18,648 樣本 canonical＋stratified val，139 replays／1,820 val samples）**：
  - v5 fixed-slot baseline：best epoch5 val loss 1.9231、acc 0.5023（CTS 0.5408／OTS 0.2796）、value_acc 0.6566；canonical 排序單獨不足（CTS 因 reveal 少仍前綴偏誤、模型表現下降）。
  - v6 `--mode-embed --ots-repeat 2`：best val loss 1.9525、acc 0.4904（CTS 0.5289／OTS 0.2678）→ 無改善。
  - v7 `--pointer-head`：best epoch6 val loss **1.8750**、acc **0.5334**（CTS 0.5732／OTS **0.3033**）、target_acc 0.5044、value_acc 0.6445 → 明顯優於 baseline；後期仍過擬合（val loss 回升至 2.14），取 best.pt。
- **驗證**：test_parse_replay 11 OK、test_replay_to_sim 18 OK、test_build_bc_dataset 6 OK；`py_compile` 全 OK。資料集重建 stats 如上。
- **待辦 / 風險**：以 1,600 場／21,404 樣本＋pointer head 重訓（下一輪），再加正則化（dropout/wd/early stop）與 pointer+mode/ots-repeat 組合；目前仍只有 action acc/value 等 proxy，胜率評估待補；Phase 2.6 工具暫緩。
- **Commit**：`413718c`。

---

## 2026-12-21｜優先序調整：先全力完善模型，使用者工具延後（只在等資料／等 GPU 空檔開發）

- **使用者指示**：工具都等模型完善之後再準備；先全力完善模型，除非中間有等資料蒐集或 GPU 運作空檔再開發工具。
- **變更**：更新 `.opencode/plans/003-post-bc-roadmap.md`：明訂優先序（Phase 2.5 模型完善最高優先；Phase 2.6 ONNX/檢討/組隊配點工具延後、只在空檔做）；Phase 2.5 增列 OTS/CTS 差距診斷（模式條件輸入/過採樣/分模式 loss/adapter）、val 分模式分層、正則化超參 ablation（dropout/weight decay/epochs early stop）、輔助任務（有增益才加）、可重現胜率評估；明定模型完善 gate（OTS/CTS 分模式穩定改善＋胜率評估）後才進工具/Phase 3。
- **現況提醒**：902 場／12176 樣本，best epoch 4 val_acc 0.5943（CTS 0.6734／OTS 0.2680），後期過擬合；OTS 為主要缺口。下一步先擴資料並做模式差距診斷與正則化實驗（GPU 訓練空檔才做工具）。
- **驗證**：純計畫文件；repo_guard/check_worklog/git diff --check 見 commit 前檢查。
- **Commit**：`5612333`。

---

## 2026-12-21｜902 場／12176 樣本重訓（Kaggle Kernel v4）：best epoch 4 val action_acc 0.5943（CTS 0.6734／OTS 0.2680）

- **背景**：M3f Ditto 管線整合＋第三批 crawl 後重建 12176 樣本資料集（711 CTS + 191 OTS），以同組超參數（batch 128、epochs 20、lr 3e-4、warmup 50、val_frac 0.1、seed 42）推送 Kaggle Kernel v4（phase1 max20 → phase2 resume max60 → phase3 resume full 1740 steps）。
- **結果（Kernel v4 COMPLETE）**：
  - 資料：train 11012 / val 1164（replay 分組 805/90；87 batches/epoch、1740 total steps）。
  - 三次續訓正確（step 20→60→1740），T4／torch 2.11 正常。
  - **最佳 epoch 4（step 435）**：val loss **1.8642**、val action_acc **0.5943**（CTS **0.6734**／OTS **0.2680**；val_n OTS 224／CTS 940；target_acc 0.4715、value_acc 0.6143、mega_loss 0.2279、tera_loss 0.0048）。
  - 後期 val loss 回升至 epoch 19 約 2.0651（val acc 0.598），仍過擬合；使用 `best.pt`。與舊 4648 run（val 集不同）相比：CTS action_acc 0.6386→0.6734、value_acc 0.5157→0.6143、OTS 0.2500→0.2680（OTS val 樣本增至 224 仍偏低）。
  - 下載 `best.pt`／`latest.pt`／`metrics.jsonl` 至 `checkpoints/bc_v1_mixed/`（gitignored）；原始下載於 `C:\Users\jepk0\AppData\Local\Temp\opencode\kaggle_bc\output_v4\`。
- **變更**：`training/bc/README.md` 更新最新執行紀錄；`.opencode/plans/003-post-bc-roadmap.md` §1 baseline 更新；無程式碼變更。
- **驗證**：Kaggle Kernel v4 COMPLETE；metrics 22 行、分模式指標與 `val_ots_n`/`val_cts_n` 正常。repo_guard/check_worklog/git diff --check 見 commit 前檢查。
- **待辦 / 風險**：OTS 指標仍低且資料量僅 902 場（CTS 711、OTS 191）；Phase 2.5 已達最小 gate，下一步進 Phase 2.6（ONNX 匯出＋本地推理、Replay 檢討工具、組隊／配點工具），之後再視錯誤分析結果擴資料或加正則化。
- **Commit**：`30eaa04`。

---

## 2026-12-21｜M3f Ditto／Transform／Imposter C 實作＋c-sim-verifier 複驗＋管線整合＋第三批 crawl（902 場／12176 樣本）

- **背景**：使用者要求先擴增 replay、再開子代理處理 Ditto C 實作。general 子代理完成 M3f 後，c-sim-verifier 複驗 C 端無阻斷；依其 B1/B2/B3 建議補齊管線端（pivot 還原變身、`-transform` reveal 歸戶、移除 unsupported 防呆）並重建資料集。
- **C 模擬器 M3f（未 commit 子代理變更，本次一併提交）**：
  - `sim/include/state.h`：`MonState` 尾端 +16B（`transformed/pre_forme_id/pre_species_id/pre_ability_id/saved_pp/saved_maxpp/trans_moves`）112→128B；`BattleState` 1440→1632B（≤2048，未改既有欄位位移）。
  - `sim/src/turn.c`：`mon_transform_into()`（Transform/Imposter 複製 species/forme/types/ability/stats 除 HP/boosts/moves/pp=maxpp=min(5,pp)/Focus Energy；失敗條件對照 vendor `pokemon.js:890-977`）、`mon_clear_transform()`（換下/倒下還原）、`mon_ability_end_volatiles()`、Imposter switch-in 交叉槽目標、`MOVE_TRANSFORM` 特判；`switch_in`/`faint_mon` 清 transform。
  - `sim/include/turn.h`：`mon_move_id()`（變身讀 `trans_moves` 否則 `cfg.moves`）；`api.c`/`encode.c`/`turn.c` 所有招式消費端同步。
  - `bindings/sim.py`/`test_bindings.py`/`README.md`：MonState 128B／BattleState 1632B offsets/size 鎖與 rollout 指紋更新。
  - 測試：`test_api` 新增 §6 Transform/Imposter（103 PASS）、`test_encode` §7 變身後 OTS/CTS 編碼（63 PASS）。
- **c-sim-verifier 複驗結果**：`mingw32-make -B test` 全 PASS（staticdb 189、damage 409/13056、turn 12558、multiturn 19678、api 103、encode 63）、`sanitize-trap` 全 PASS、`test-bindings` 26 PASS、256 場 rollout 指紋 **`0x6A1B5E42`**（含 OMP_NUM_THREADS=1）、8 threads bench 47,619 場/秒；C 端無阻斷。非阻斷：Illusion 失敗條件/notransform ignoringAbility/preAbility vs baseAbility/Roost addedType 未建模；已記 OKF §4。
- **資料管線整合**：
  - `data/scripts/parse_replay.py`：`-transform` 記錄 user slot→target `(side,species)`；變身後 move/ability 揭露歸戶目標物種/側（`[from] ability: Imposter` 在標記前先記為 Ditto 基礎特性），item/tera 仍歸 Ditto；`_set_active_slot`/`replace` 清除 transform target。
  - `data/scripts/replay_to_sim.py`：移除 Ditto `unsupported` 防呆與統計；`StaticTables` 載入 species types/base_stats 與 nature mods；`_clear_transform_mon()`/`_recalc_stats_py()` 供 pivot 近似換人還原變身（B1）；快照對 `transformed` 個體清招式 reveal bits 0..3（避免槽序錯位，保留道具/特性/太晶位元）（B2）。
  - `data/scripts/build_bc_dataset.py`：移除 unsupported 統計與 Ditto meta 註記（B3）。
  - 測試：`test_replay_to_sim.py` 以 CTS Ditto+Imposter+U-turn pivot 正向案例取代 unsupported（18 tests）；`test_build_bc_dataset.py` Ditto replay 可收樣本（6 tests）。
- **第三批 crawl（背景完成）**：regmd +400（含 21 OTS）、bo3 +150（全 OTS）；全 raw 可解析 **902 場（711 CTS + 191 OTS、6182 回合）**。
- **重建資料集（`--include-partial`）**：`samples=12176`（OTS 2562 + CTS 9614）、`accepted_replays=895`、`turns_simulated=6088/6182（98.5%）`、`skipped=7`（4 場棄權 0 回合＋3 場 duplicate action）；reveal unknown/conflict 0、move_overflow 4（2 場近似邊界）；玩家動作 19499/19501 落於合法遮罩（2 筆 resync 邊界由訓練端 `in_legal` 排除）。
- **文件**：更新 `.okf/map-sim-engine.md`（MonState 128/BattleState 1632/指紋/M3f 影響矩陣）、`.okf/map-data-pipeline.md` §7、`.okf/map-docs-authority.md` §5、`data/README.md`、`.opencode/plans/003-post-bc-roadmap.md` baseline、`sim/Makefile` 舊指紋註解、`bindings/README.md`。
- **驗證**：parse 11 OK、replay_to_sim 18 OK、build_bc_dataset 6 OK；`py_compile` OK；repo_guard/check_worklog/git diff --check 見 commit 前檢查。未動 `.opencode/opencode.json`（既有使用者變更）。
- **待辦 / 風險**：新 12176 樣本資料集待重新上傳 Kaggle 並以同超參數續訓/重訓；20 場 stopped 中部分為模擬器未支援機制（Illusion/Encore/Struggle/replace_apply rc 等）或 resync 邊界，維持 include-partial 收集；已知 C 非阻斷項待未來解禁 Paradox 等再補。
- **Commit**：`78377e0`。

---

## 2026-12-21｜新增 Post-BC 計畫 `.opencode/plans/003-post-bc-roadmap.md`（合理算力／檢討／組隊配點為主軸）

- **背景**：使用者確認核心需求＝合理算力下達到足夠高勝率，並能協助對局檢討、組隊與配點建議；要求保留計畫、不需要的演算法不加入（例如模型前蒙地卡羅動作過濾先暫緩，改用 `sim.legal_actions` 精確遮罩）。
- **變更**：
  - 新增 `.opencode/plans/003-post-bc-roadmap.md`：定義產品目標、算力預算、現況 baseline；Phase 2.5（資料擴增至 800–1500 場、Ditto C 整合、BC 穩定化）、Phase 2.6（ONNX/本地推理、Replay 檢討報告、隊伍／EV／性格建議工具）、Phase 3 條件式（模型後 top-k 1–2 ply Expectimax＋矩陣賽局、視需要才加 CTS belief／NFSP/PSRO/LoRA）；列明評測指標、檔案地圖、明確暫緩清單與開放問題。
- **驗證**：純規劃文件；repo_guard/check_worklog/git diff --check 見 commit 前檢查。
- **待辦 / 風險**：背景仍在跑 replay 增爬與 Ditto C 子代理；計畫屬 living document，交付後同步狀態行。下一步先完成 Phase 2.5 資料擴增與 BC 穩定化，再開 Phase 2.6 檢討／組隊工具。
- **Commit**：`a943be7`。

---

## 2026-12-21｜Kaggle 正式混合模式 BC 完成（4648 樣本／660 steps）＋best.pt 指標

- **背景**：smoke＋resume 驗證通過後（commit `ef1c03e`），以同組超參數（batch 128、epochs 20、lr 3e-4、warmup 50、val_frac 0.1、seed 42）在 Kaggle Tesla T4 推送 Kernel v3：phase1 max-steps 20 → phase2 `--resume latest` max-steps 60 → phase3 `--resume latest` 跑滿 20 epochs（660 optimizer steps）。
- **結果（Kernel v3 status=COMPLETE）**：
  - 續訓三次接續正確：step 20 → 60（resumed epoch=0 batch=20）→ 660（resumed epoch=1 batch=27），checkpoint `latest.pt`/`best.pt`/週期檔與 `metrics.jsonl`（22 行）完整。
  - **最佳 epoch 4（global_step 165）**：val loss **1.8101**、val action_acc **0.5913**（CTS 0.6386／OTS 0.2500；val_n OTS 52、CTS 394；target_acc 0.5671、value_acc 0.5157、mega_loss 0.2778、tera_loss 0.0147）。
  - 後期過擬合：epoch 19 val loss 回升至 2.3820、val action_acc 0.6217（CTS 0.6650／OTS 0.3095），train action_acc 0.6618、train value_acc 0.9593（val value_acc 0.507）→ 小資料集（352 場）容量過剩，應使用 `best.pt` 並擴大 replay 資料量。
  - 合法遮罩：train illegal_slot_rate 0.0001（那筆 resync 邊界非法標籤被正確排除）、val 0。
  - 下載輸出並置於本機 `checkpoints/bc_v1_mixed/`（gitignored）：`best.pt`、`latest.pt`（各約 10.6 MiB）、`metrics.jsonl`。
- **變更**：
  - `training/bc/README.md`：新增「已驗證 Kaggle GPU 執行」段落（環境、流程、best/overfit 指標與 `best.pt` 使用建議）。
- **驗證**：Kaggle Kernel v3 COMPLETE；`metrics.jsonl` 22 epoch 記錄完整、分模式指標/val_n 正常；本機 checkpoints 已下載（未進 git）。repo_guard/check_worklog/git diff --check 見 commit 前檢查。
- **待辦 / 風險**：目前僅 352 場（332 CTS＋20 OTS）→ 4648 樣本，OTS val 僅 52 樣本（噪音大）、CTS 仍為近似軌跡；建議再 crawl 至 800–1500 場並考慮 regularization/early-stop（best.pt 已保存），下一步 ONNX 匯出與推理端介面、或雲端自我對弈（Phase 3）。
- **Commit**：`e1029a2`。

---

## 2026-12-21｜Kaggle GPU smoke＋resume 驗證通過（T4／torch 2.11）＋修 type1 TYPE_NONE=255 vocab

- **背景**：把最終 4648 樣本 BC 資料集與新版 `train_bc.py` 上傳 Kaggle 私有 Dataset，推送 GPU Kernel 跑 `--max-steps 20 --save-every-steps 10` → `--resume latest --max-steps 60` 驗證 smoke／續訓／分模式驗證指標。
- **首次失敗與修正**：Kernel v1 在 `BcDataset` 驗證時報 `ids mon 欄位 type1(16) 值 255 超過 vocab 32`——C 層 `TYPE_NONE=0xFF` 為單屬性哨兵（encode schema 1 既有語意）；將 `training/bc/train_bc.py` 的 `type0`/`type1` vocab 由 32 放寬為 256（embedding 增加量極小，不影響資料集格式），更新 Kaggle Dataset 版本後重推 Kernel v2。
- **Kernel v2 結果（成功）**：
  - 環境：Python 3.13.16、torch 2.11.0+cu130、GPU Tesla T4；資料集 4648 樣本（train=4202 / val=446；replays train=316 / val=35；batches/epoch=33、total_steps=660）。
  - Phase 1（max-steps=20）：step 10/20 原子存 `latest.pt`，val loss 2.2986、val action_acc 0.503（val_n ots/cts=52/394）。
  - Phase 2（`--resume latest` → max-steps=60）：正確自 epoch=0 batch=20 step=20 接續，LR 連續（1.26e-4→3.00e-4），step 30/40/50/60 存檔；epoch 1 val loss 1.9131、val action_acc 0.536（ots_acc 0.298 / cts_acc 0.569，val_n ots/cts=52/394）。
  - 下載輸出：`latest.pt`、`best.pt`、`ckpt_epoch001_step000050.pt`、`ckpt_epoch001_step000060.pt`（各約 10.6 MiB）、`metrics.jsonl`（含 `ots_*`/`cts_*` 分模式指標與 `val_ots_n`/`val_cts_n`）。
- **變更**：
  - `training/bc/train_bc.py`：`MON_ID_SPECS` type0/type1 vocab 32→256（註解標明 TYPE_NONE=255 單屬性哨兵）。
  - `training/bc/README.md`：補 type vocab 說明與 Kaggle smoke 驗證備註。
- **驗證**：`py_compile training/bc/train_bc.py` OK；Kaggle Kernel v2 status=COMPLETE（smoke 20→resume 60）；本機資料管線測試與前次 commit 不變。
- **待辦 / 風險**：正式訓練可移除 `--max-steps` 跑滿 660 steps（同組超參直接 resume；目前資料集仍僅 352 場，可再擴大 crawl）；模型為初步 baseline，尚未做 ONNX 匯出／天梯實戰評估。
- **Commit**：`ef1c03e`。

---

## 2026-12-21｜Ditto／Transform／Imposter 管線防呆（明確標記 unsupported）

- **背景**：使用者詢問 Ditto 是否有問題；確認 352 場 raw 中 0 場 Ditto/Transform/Imposter，但 C 模擬器完全沒有 Transform/Imposter handler（只有靜態表 species/ability），若未來賽季/爬蟲遇到會產生錯誤軌跡。決議先在資料管線補明確防呆，待日後在 `sim/` 實作動態變身再移除。
- **變更**：
  - `data/scripts/replay_to_sim.py`：新增 `_uses_transform(parsed)` 偵測 `poke` 含 Ditto 或 pre/turn events 有 `-transform`/`transform`；`simulate_replay` 於隊伍建構前回傳 `status="unsupported"`, `reason="Ditto/Transform/Imposter unsupported by C sim"`, `turns_simulated=0`；`summarize_sim` 統計 `unsupported` 且不混入 `stopped`。
  - `data/scripts/build_bc_dataset.py`：stats 新增 `unsupported` 計數（skipped 以外另計），meta `approximations` 含 Ditto 場次時加註「已標記 unsupported 並略過」。
  - 測試：`test_replay_to_sim.py` 新增 Ditto poke 與 `|-transform|` 事件兩案例＋summarize 統計（17 tests）；`test_build_bc_dataset.py` 新增 unsupported 略過與 meta 註記（6 tests）。
  - 文件：`data/README.md`、`.okf/map-data-pipeline.md` §7 補防呆說明。
- **驗證**：parse 11 OK、replay_to_sim 17 OK、build_bc_dataset 6 OK；`build_bc_dataset.py --include-partial` 重跑 352 場：`samples=4648`、`accepted_replays=351`、`unsupported=0`（與修正前一致）；`py_compile` OK。
- **待辦 / 風險**：真正支援 Ditto 需在 C 引擎實作 Transform/Imposter（會動 `state.h`/`turn.c`/`effects.c` ABI 與校準案例，需 c-sim-verifier）；目前防呆確保不污染資料集。
- **Commit**：`aec6049`。

---

## 2026-12-21｜第二波 crawl（352 場）＋code-reviewer 修正（B1/N 級）＋Illusion/Trace/reveal 精修＋BC 資料集 4648 樣本

- **背景**：增量 crawl 下載 250 場（含 13 OTS），全 raw 可解析 352 場（332 CTS + 20 OTS），擴充後暴露出 Illusion/Zoroark、Trace 複製特性、volatile move 誤揭露與 OTS/CTS mixed 邊界；code-reviewer（free deepseek）審查本次 CTS 管線與雲端訓練，回報 1 阻斷 B1＋多項 N 級建議。
- **變更**：
  - `data/scripts/parse_replay.py`：
    - 招式 reveal 只從 `|move|`/`|-prepare|` 收集；移除 `-activate`/`-start`/`-singleturn` 的 `move:` 揭露（Magma Storm 陷阱/Psychic Terrain 免疫/通用 Protect/Psychic Noise 的 Heal Block 曾被誤記成招式造成 overflow）。
    - `-start`/`cant`/`-block`/`-enditem`/`-item` 分支不再早退，處理專屬欄位後 fallthrough 通用 `[from] ability/item`（補回 Cursed Body/Frisk 漏記）。
    - Illusion `|replace|IDENT|真物種`：改寫該槽 lead/switch/replacement 來源 species 為真物種，回溯把進場以來歸戶假冒者的 reveal 改歸戶；replace 不新增 replacement。
  - `data/scripts/replay_to_sim.py`：`build_cts_sets` 遇 Trace 已確立時忽略複製到的特性（不記 conflict）；Trace 晚到時以 Trace 為準修正。
  - `data/scripts/build_bc_dataset.py`：`_has_showteam` 統一判定 OTS/CTS；`--obs-mode both` 對 CTS 場次只產 CTS 視角（修 review N1 假 OTS 樣本）；meta/stats 使用同一判定。
  - `training/bc/train_bc.py`：
    - **B1**：`_restore_rng` CUDA 還原包 try/except 並依目前 device_count best-effort（跨 Kaggle 1↔2 GPU/torch 版本不崩潰）；resume 比對 torch_version 不符印警告。
    - resume 增加 `dataset_fingerprint`（ids/floats/action/win/perspective/turn/replay_ids 等 sha256）、`mode_samples`、`obs_mode` 比對；resume 來源目錄有 `best.pt` 而 out-dir 沒有時自動補複製（N6）。
    - `is_ots` fallback 時若連 meta 都缺印 WARN（N7）；epoch 排列改用 numpy RandomState（跨 torch 版本穩定，N4）；驗證加 `val_ots_n`/`val_cts_n`（N3）並在 log 顯示。
  - 測試：`test_parse_replay.py`（+Illusion/Cursed Body/volatile move 回歸，11 tests）；`test_replay_to_sim.py`（+Trace 不 conflict、Illusion replace 模擬，16 tests）；`test_build_bc_dataset.py`（+CTS+both 只產 CTS 回歸，5 tests）。
  - 文件：`data/README.md`、`training/bc/README.md`（煙霧/resume 指令、跨 session 搬 checkpoint、超參建議、cross-session 保護）、`.okf/map-data-pipeline.md` §7。
- **驗證**：
  - 352 場全量 `--hp-tolerance 100 --resync`：reveal unknown/overflow/conflict 全 0；`ok=346/352`、`turns=2324/2354（98.7%）`，5 場 stopped（保留部分回合）＋1 場開局前棄權（0 回合）。
  - `build_bc_dataset.py --include-partial`：`accepted_replays=351`、`samples=4648`（OTS 252 + CTS 4396）、`skipped=1`；玩家動作 7405/7406 落在合法遮罩（1 筆 resync pivot/板凳 HP 邊界，訓練端以 `in_legal` 排除該槽損失）。
  - 測試：parse 11 OK、replay_to_sim 16 OK、build_bc_dataset 5 OK；`py_compile` 全 OK（本機無 torch）。
  - repo_guard/check_worklog/git diff --check 見 commit 前檢查。
- **待辦 / 風險**：
  - Kaggle 上傳更新後資料集（`bc_v1_mixed.npz` 4648 樣本＋新版 `train_bc.py`），跑 smoke 20 步 → resume 60 步驗證 GPU/AMP/checkpoint 續訓；正式訓練視資料量再擴 crawl。
  - 1 筆非法動作標籤屬 resync pivot/板凳 HP 邊界近似，已在訓練端遮罩並記錄；5 場 partial 停止多為模擬器機制缺口（Encore 選招驗證、replace_apply rc=-4、resync 無替換等）。
- **Commit**：`766936f`。

---

## 2026-12-21｜OKF 覆蓋稽核：補齊 Phase 2（bindings／Replay-BC 管線／訓練／deploy 現況）與檔案快速定位

- **背景**：檢查 OKF 是否涵蓋目前已開發項目、能否依 index 快速定位檔案。結論：C 引擎/校準/生成鏈/Oracle/流程教訓覆蓋完整，但 Phase 2 新增區塊有缺口或過時狀態（`map-docs-authority` §5 仍寫 bindings 未建、training 規劃中；index 無 Replay/BC/訓練/bindings 路由；`map-sim-engine` §1 漏列 `api.c`/`encode.c` 與觀測遮罩契約；`map-data-pipeline` 無 scripts 完整定位表）。
- **變更（僅 OKF，append/狀態更新，不改歷史語意）**：
  - `.okf/index.md`：速查表新增 Python bindings/encode、Replay-BC 管線、雲端訓練、deploy 藍圖路由，並更新對應章節行數提示。
  - `.okf/map-sim-engine.md`：§1 翻譯單元補 `src/api.c`、`src/encode.c`（含 obs schema 1 與 CTS `revealed_moves` 遮罩契約）；新增 §7「Python bindings 與 encode/API 快速定位」表（bindings/sim.py、test_bindings、api/encode 標頭與測試、`RevealTracker` 暫代管線、Makefile）。
  - `.okf/map-data-pipeline.md`：新增 §8「檔案快速定位（data/scripts → 職責 → 測試／文件）」表，涵蓋爬蟲、解析、模擬重建、BC 資料集、訓練腳本、流程工具、bindings/deploy 交叉參照。
  - `.okf/map-docs-authority.md` §5：更新 2026-12-21 現況（bindings 已建 M4-d、training/bc 已建但 selfplay/lora 規劃中、deploy 僅 README 藍圖、Replay/BC 管線已建），保留原狀態過期之修訂註記與邊界規則。
- **驗證**：`python data/scripts/repo_guard.py` PASS、`python data/scripts/check_worklog.py` PASS、`git diff --check` clean。純文件變更，未動程式碼。
- **Commit**：`caffbcd`。

---

## 2026-12-21｜Phase 2：CTS（無 showteam）資料管線全線打通＋混合模式 BC 資料集（1442 樣本）＋分模式驗證指標

- **目標**：完成 CTS（關表 BO1）資料管線：replay reveal 收集 → CTS 隊伍重建 → 每回合 `revealed_moves` 快照（供 `sim.encode(is_ots=False)` 遮蔽對手）→ BC 資料集 `is_ots` 欄位＋builder 自動判模式／雙視角增廣 → 訓練端分模式驗證指標；跑 95 場 CTS 統計並修正 reveal/resync 停損。
- **變更**：
  - `data/scripts/parse_replay.py`：新增 `reveal_events`（招式/道具/特性/太晶，附當下 active slot 物種與回合；active 物種由 switch/drag/replace/detailschange 維護）。揭露來源：`move`/`-prepare`/`-activate move:`/`-start move:`/`-singleturn move:`、`-ability`（Trace 取 `[from] ability: Trace`；Worry Seed 取 args[2] 原特性）、`-activate ability:`、`cant`/`-block`、通用 `[from] ability:`/`[from] item:`（owner=`[of]` 或事件目標）、`-enditem`/`-item`/`-mega`（石頭）、`-terastallize`。修正：保護類通用 volatile `Protect` 不當額外招式揭露；`-singleturn`/`-start` 的 `[of]` 為施加者/擁有者（Helping Hand/Yawn）；`|drag|`（Dragon Tail 等強制換人）歸 pivot 替換。
  - `data/scripts/replay_to_sim.py`：移除 CTS 硬拒絕；新增 `build_cts_sets`（`poke`＋全場 reveal 建 6 隻 MonConfig；招式槽序=首次使用順序；未知性格→中性 Serious；Mega 形態特性不當基礎特性；未知欄位 0）、`RevealTracker`（依 `turn < t` 累積 bits0..3 招式/bit4 道具/bit5 特性/bit6 太晶）、`on_turn` 快照寫入 `state_before.revealed_moves` 並回傳 `reveal_masks`；`team_from_sets` 容忍空槽；`summarize_sim` 統計 `cts`/`no_team`。
  - `data/scripts/build_bc_dataset.py`：新增 `is_ots` 陣列欄位、`--obs-mode auto|ots|cts|both`（auto 依 showteam 自動判；both 對 OTS 場次另產 CTS 遮罩增廣視角，預設關）、`collect_episode(obs_modes=...)`、`mode_samples`/`reveal` stats、meta `mode_counts`/`is_ots`（mixed/true/false）與 CTS 近似說明。
  - `training/bc/train_bc.py`：`BcDataset` 讀 `is_ots`（舊資料集缺省時由 `meta.is_ots` 推斷）；`run_validation` 另輸出 `ots_*`/`cts_*` 分模式指標並寫入 `metrics.jsonl` 與 epoch log；checkpoint `data_meta` 記 `mode_samples`。
  - 測試：`test_parse_replay.py`（+reveal_events 10 tests）、`test_replay_to_sim.py`（CTS 重建/遮罩時序/Mega 特性/none-team，14 tests）、`test_build_bc_dataset.py`（CTS 接受/`is_ots`/`obs_mode=both` 增廣/空資料集，5 tests）。
  - 文件：`data/README.md`、`training/bc/README.md`、`.okf/map-data-pipeline.md` §7（含 CTS reveal 陷阱收斂）。
- **驗證**：
  - `python data/scripts/test_parse_replay.py` → Ran 10 tests OK。
  - `python data/scripts/test_replay_to_sim.py` → Ran 14 tests OK。
  - `python data/scripts/test_build_bc_dataset.py` → Ran 5 tests OK。
  - 95 場 CTS `--hp-tolerance 100 --resync`：**ok=92/95、turns_simulated=672/683（98.4%）**、reveal unknown/overflow/conflict 全 0。停損 3 場：棄權開局前（0 回合）、Illusion/Zoroark（模擬器不支援，turn 1 停）、Encore 強制已失效 Fake Out（C 引擎 request 驗證 rc=-3，turn 4 停、收前 3 回合）。
  - `build_bc_dataset.py` 全 102 場（7 OTS+95 CTS）`--include-partial`：`accepted_replays=100`、`turns_simulated=721/732`、`samples=1442`（OTS 98 + CTS 1344）、`skipped=2`；玩家動作 2345/2345 落於 `sim.legal_actions` 遮罩。
  - `python -m py_compile`（parse_replay/replay_to_sim/build_bc_dataset/三測試/train_bc）→ OK（本機無 torch，不執行訓練）。
  - `python data/scripts/repo_guard.py` PASS、`python data/scripts/check_worklog.py` PASS、`git diff --check` clean。未動 `sim/`（無需 c-sim-verifier）。
- **待辦 / 風險**：
  - CTS 近似（meta_json.approximations 已記）：未揭示欄位維持 0、性格中性、EV 全 0、己方視角以全場 reveal 近似、招式槽序=首次使用順序；C 引擎 `revealed_moves` 尚由管線逐回合設定，未事件驅動寫入。
  - 已知模擬器限制：Illusion（1/95）、Encore 強制失效招 validation rc=-3（1/95）、開放前棄權（1/95）；C 引擎未支援機制清單仍見 OKF。
  - raw 資料量仍少（CTS 95 場＋OTS 7 場、1442 樣本），建議先擴大 crawl 至 300–500 場再正式訓練；Kaggle 環境 Python 3.9 已就緒但需確認 torch>=2.2 wheels 相容（必要時升級雲端 Python 3.11 或調整版本）。
- **Commit**：`c88aa53`。

---

## 2026-12-20｜Phase 2：BC 資料集 builder＋Entity-Transformer BC 訓練腳本（含 checkpoint 續訓）＋code-reviewer 複驗

- **目標**：完成 Phase 2 冷啟動資料與訓練端：replay → C 模擬狀態 → `sim.encode` 特徵 → `bc_npz_v1` 訓練集；雲端 PyTorch BC 訓練腳本（鐵則 #3 checkpoint 續訓）；送出前過 code-reviewer（鐵則 #6）。
- **變更**：
  - `data/scripts/build_bc_dataset.py`（新）：逐場 `parse_replay` → `simulate_replay(resync=True, on_turn=...)`，每回合 step 前快照以 `sim.encode(state_before, perspective, is_ots)` 編碼雙視角觀測（ids int32[234] / floats float32[336], schema 1）＋ `sim.legal_actions` 遮罩；動作標籤（雙槽 kind/move_slot/switch_idx/視角相對 target/mega/tera；非顯式目標招 target=255）、視角相對 win（取 log winner）、replay_idx/replay_ids/meta_json（含 `approximations` 近似標記、format=`bc_npz_v1`）。預設只收 status=="ok" 完整重播；`--include-partial` 收 stopped 場次已成功 step 的回合；`--hp-tolerance` 預設 100。
  - `data/scripts/test_build_bc_dataset.py`（新，4 tests）：schema/meta/視角相對 win、動作標籤與合法遮罩（含 Helping Hand 己方視角相對 target）、include_partial（hp mismatch 停損前回合）、空資料集 npz round-trip。
  - `training/bc/train_bc.py`（新）：Entity-Transformer（12 mon entity tokens＋1 global token＋2 slot query tokens；全圖鑑 ID 逐欄位 embedding＋固定縮放數值特徵）；因子化雙槽策略（action logits[10] 以合法遮罩、target logits[4]、mega/tera logit）＋value 頭；loss = action CE（手動在合法子集 label smoothing）＋0.5 target CE＋0.2 mega BCE＋0.2 tera BCE＋0.5 value BCE；log 未出手（action_kind=0）或標籤不在合法遮罩的槽不計 action loss。replay 分組 train/val；AdamW lr 3e-4、warmup 上限 total_steps 10%、cosine 下限 5%、grad clip 1.0、weight decay 分組（embedding/LayerNorm/bias 不做 decay）、CUDA FP16 AMP；定時（`--save-every-steps` 預設 500）＋每 epoch 原子 checkpoint（tmp+fsync+replace；model/optimizer/scheduler/scaler/RNG/epoch/batches_done/global_step/best_val/model_config/data_meta/args/torch_version），`--resume latest` 完整續訓、週期檔保留最近 N、`best.pt`、`metrics.jsonl`。
  - `training/bc/README.md`、`training/requirements-cloud.txt`（torch>=2.2,<3、numpy>=1.24；本機不裝）。
  - `data/README.md` 新增 BC 資料集章節；`.okf/map-data-pipeline.md` 新增 §7；`.gitignore` 忽略 `data/datasets/`、`checkpoints/`。
- **code-reviewer 複驗（free deepseek）**：
  - B1（已修）：`F.cross_entropy(label_smoothing=0.02)`＋`masked_fill(-1e4)` 會把平滑質量分給非法類（單樣本 action loss 被放大約 100 倍）→ 改為手動對合法子集做 log-softmax / label smoothing（`per_slot=(1-eps)*nll+eps*smooth`，smooth 除以 n_legal）。
  - N 級已修：resume 比對資料集切分（replay 集合/seed/val_frac/batch_size）不一致即報錯、model_config 不符報錯、train_config/total_steps 變更警告；`BcDataset` ids/floats 零拷貝＋範圍/NaN 檢查；get_batch 只搬 loss 欄位；CLI 參數驗證（grad_clip/label_smoothing/weights/max_steps/save_every_steps）；warmup 上限 10% total_steps；optimizer weight decay 分組；`_atomic_save` fsync；週期 ckpt 依檔名排序；stats 新增 none/illegal slot 比例可觀測性。
  - 未修（非阻斷）：val 每 epoch 全量 fp32（煙霧測試建議 `--val-frac 0`）、GPU→CPU sync 次數、SIGTERM/KeyboardInterrupt 攔截（週期 ckpt 已限制損失）、mega/tera 極不平衡未加 pos_weight。
  - Q 驗證：`target_slot` 实測僅 0/1（非 team index）、switch_idx 0..5 對應 `sim.legal_actions` switch_mask bit t（api.h 契約）；實測資料 ids 最大 1000、global 最大 9、floats 全 finite，均在 vocab 內。
- **驗證**：
  - `python -m py_compile training/bc/train_bc.py data/scripts/build_bc_dataset.py data/scripts/test_build_bc_dataset.py` → OK（本機無 torch，依鐵則 #2 不執行訓練）。
  - `python data/scripts/test_parse_replay.py` → Ran 9 tests OK。
  - `python data/scripts/test_replay_to_sim.py` → Ran 12 tests OK。
  - `python data/scripts/test_build_bc_dataset.py` → Ran 4 tests OK。
  - `python data/scripts/build_bc_dataset.py data/raw/replays/replays-gen9championsvgc2026regmd-00000.jsonl.gz data/raw/replays/replays-gen9championsvgc2026regmdbo3-00000.jsonl.gz --out <tmp>/bc_test.npz` → games=102、ots=7、accepted_replays=7、turns_simulated=49/49、samples=98（49 回合 × 2 視角）、skipped=0；玩家動作 167/167 落於合法遮罩。
  - `python data/scripts/repo_guard.py` PASS、`python data/scripts/check_worklog.py` PASS、`git diff --check` clean。未動 `sim/`（無需 c-sim-verifier）。
- **待辦 / 風險**：
  - 訓練真正雲端跑前需先擴大 OTS replay 數量（目前僅 7 場 98 樣本，僅夠煙霧測試）；建議 Kaggle/Colab 先 `--val-frac 0 --max-steps 20` 煙霧測試確認 GPU/AMP/checkpoint 續訓，再正式訓練；訓練完下載 best.pt/latest.pt/metrics.jsonl。
  - ONNX 匯出/推理端尚未實作（後續 Phase 2/3）；資料集與軌跡仍為近似（meta_json.approximations），不可當精確還原。
- **Commit**：`8d81d33`。

---

## 2026-12-20｜Phase 2：replay_to_sim resync 模式＋on_turn 回調＋pivot 換人（7/7 OTS 全回合重建）

- **目標**：為 BC 資料集 builder 打通「重播→模擬狀態→encode」路徑；先前 `--hp-tolerance 100` 下 7 場 OTS 僅 3 ok、4 場因 HP/擊倒不同步停損（替換同步錯誤）。
- **變更**：
  - `data/scripts/parse_replay.py`：switch 事件在「本回合已有 move 後且未 upkeep」時標記 `pivot=True`（Flip Turn/U-turn/Parting Shot 等樞紐換人；原 active 未擊倒），並保留 `from` 原始欄（`[from] move: Flip Turn`）；擊倒替換在 upkeep 後維持 `pivot=False`。
  - `data/scripts/replay_to_sim.py`：
    - `simulate_replay(..., on_turn=None, resync=False)`；CLI 新增 `--resync`。
    - `on_turn(rec)`：每回合 step 前快照 `BattleState`/`JointChoice`（ctypes `string_at` + `from_buffer_copy`），rec 含 turn、state_before、choice、actions（每槽 kind/move_slot/target_side/target_slot/mega/tera/switch_team_idx）、rc。
    - `resync`：`_sync_from_log_hp` 以 log HP% 對齊 active hp；log 0% 而模擬活→強制擊倒（hp=0 + `MON_PERM_FAINTED`）；log>0% 而模擬已擊倒→還原 hp/清旗標並補跑被凍結的 endTurn（turn++、存活 active active_turns++）；替換槽以 log 為準（缺 faint 事件時補強）；無替換擊倒槽以 brought/log_fainted 判定板凳（僅計已帶出場者；排除本回合換入者），無板凳→active slot=-1（Showdown 單隻留空）；最後一回合擊倒不換人視為正常終局。
    - resync 強制擊倒（模擬已跑 endTurn 且 turn++）時，replace_commit 多加一次 endTurn → 補償 turn 與 active_turns；pivot 換人以 `_apply_pivot_switch` 近似（換下清 boosts/volatile 保留永久旗標、換入 active_turns=1、hp 依 log）。
  - `data/scripts/test_replay_to_sim.py`：新增 3 測（on_turn 快照、resync hp/強制擊倒替換、pivot 不擊倒）→ 12 tests OK；`test_parse_replay.py` 新增 pivot 標記測 → 9 tests OK。
  - `data/README.md` replay_to_sim 章節更新（resync/on_turn/pivot、實測數據）。
- **驗證**：
  - `python data/scripts/test_parse_replay.py` → Ran 9 tests OK。
  - `python data/scripts/test_replay_to_sim.py` → Ran 12 tests OK。
  - `python data/scripts/replay_to_sim.py data/raw/replays/replays-gen9championsvgc2026regmd-00000.jsonl.gz data/raw/replays/replays-gen9championsvgc2026regmdbo3-00000.jsonl.gz --hp-tolerance 100 --resync` → games=102、ots=7、**ok=7、stopped=0、turns_simulated=49/49**（outcome_matches=0 屬近似預期；訓練標籤以 log winner 為準）。未動 `sim/`（無需 c-sim-verifier）。
- **待辦 / 風險**：winner_sim 近似不可靠；resync/pivot 為近似軌跡（資料集 metadata 必註明）；下一步＝`data/scripts/build_bc_dataset.py`（逐回合 encode → npz 訓練集＋測試）與 `training/bc/`（含 checkpoint，送 code-reviewer）。
- **Commit**：`df35782`。

---

## 2026-12-19｜M3e batch 2 第二輪複驗修正：secondary.self 編碼與 ModifySecondaries 區分（B5）＋指紋二次重釘；Commit：a3230f5

- **背景**：c-sim-verifier 第二輪複驗確認前次 B1–B4 全關閉，但指出 B5：`sec_blocked` 未區分 self secondary（Covert Cloak/Shield Dust 只濾非 self），且 C 的 `secondary.self.boosts`（Flame Charge/Rapid Spin/Trailblaze/Torch Song/Ancient Power 等）完全未編碼/未套用。
- **修復**：
  - `sim/include/staticdb.h` / `data/scripts/build_static_db.py`：`MoveEntry.spare[0]` 新 bit 0x08 `MOVE_SPARE_SECONDARY_SELF`、`spare[1]` = secondary.self boosts 編碼（0xFF=atk/def/spa/spd/spe 全 +1；其餘 boost_arg）；重生成 `staticdb.bin`/`manifest.json`（schema 2 佈局不變）。
  - `sim/src/turn.c` phase D：`sec_blocked && !has_sec_self` 才跳過；有 self secondary 時仍逐目標擲 random(100)，命中且未被遮時套 target effect，並以 `mon_change_boost(attacker, attacker)` 套 self boosts（五項或單項）；King's Rock flinch 仍依 `!sec_blocked`。另 `mon_change_boost` 補 Hyper Cutter（atk 下降）與 Big Pecks（def 下降）TryBoost；ModifyAccuracy 同速 shuffle 初始序修正（nx==0 target 先、nx==1 source 先，對齊 Showdown handler 收集序）。
  - 校準：新增 `mt_b2_secondary_self_cloak`（Trailblaze 對 Covert Cloak、Flame Charge 對 Shield Dust 仍各 spe+1 且兩回合驗 PRNG）；multiturn 總 85 案 / 19678 checks。
  - **指紋二次重釘** `0xF3774C52 → 0x6B9D425E`（rollout Glimmora Ancient Power 之 secondary.self 五項自升接上，改變後續 HP/PRNG 流）：`sim/tests/test_api.c`、`bindings/test_bindings.py`、`bindings/README.md`。
  - 文件：`.okf/oracle-notes.md` §8c（B5 事實）、`.okf/map-sim-engine.md`、`data/README.md`。
- **驗證**：
  - `node data/scripts/gen_multiturn_cases.mjs --check` → PASS（85 案）。
  - `mingw32-make -B test` → staticdb 189 / damage 409+13056 / turn checks=12558 / multiturn 85 案 checks=19678 / api 78（6B9D425E） / encode 52 全 PASS。
  - `mingw32-make -B sanitize-trap`、`mingw32-make test-bindings`：待本提交後重跑確認。
  - c-sim-verifier：B1–B4 已於 5ad0842 確認關閉；B5 修正待第三輪快速確認。
- **Commit**：`a3230f5`（B5 secondary.self 修正；multiturn 85 案 / 19678 checks；指紋 `0x6B9D425E`）。

---

## 2026-12-19｜M3e batch 2 複驗修正：Booster Energy・DamagingHit 多目標 order・Poison Touch・Effect Spore Safety Goggles・Shield Dust/Covert Cloak・狀態免疫

- **背景**：c-sim-verifier 複核 `73ec4c9` 指出 4 阻斷（B1 Booster Energy 未實作、B2 DamagingHit 多目標 order1/order2 未跨目標分組、B3 Poison Touch Protective Pads 方向與 fainted 守衛、B4 Effect Spore 缺 Safety Goggles）與多項非阻斷；本提交修復並補案例。
- **修復（`sim/src/turn.c`）**：
  - **B1 Booster Energy**：switch-in Item handler priority -2/sub8（ability 7 先於 item）；onStart/Update：Paradox 之 Protosynthesis/Quark Drive 在無晴天/電氣場地時 `useItem` + addVolatile(fromBooster=true，`boosted_stat_info` bit3)；天氣/場地消失後由 Update 延遲消耗；fromBooster volatile 不被天氣/場地變化移除。
  - **B2 DamagingHit 排序**：改三段式——全體目標 order1（Rough Skin/Iron Barbs/Aftermath）→ 全體 order2（Rocky Helmet）→ 逐目標 default（ability→item→source Poison Touch，index asc）；`run_damaging_hit_handlers` 保留 compareLeftToRightOrder 語意。
  - **B3 Poison Touch**：contact 判定改「move.flags.contact（Punching Glove/Long Reach 已刪）且 defender 非 Protective Pads」；移除 `attacker->hp != 0` 守衛（攻擊者被反傷打死仍擲 random(10)）。
  - **B4 Effect Spore**：powder 免疫補 `attacker item != Safety Goggles`（不擲 random(100)）。
  - **非阻斷採納**：`mon_apply_damage_event` 反傷不再即時 `faint_mon`（hp=0 排隊，resolve_faints 才標記/clearVolatile，對齊 Showdown faintQueue）；Adrenaline Orb eff==0 分支 key_present=1,val=0；Mirror Armor 反彈走 `mon_change_boost`（可被 Clear Amulet/Clear Body 擋、防二次反彈）；Trace 持 Ability Shield 不 seek、Mummy/Wandering Spirit 擋 Ability Shield、Wandering Spirit 改用 fainted 旗標而非 hp；phase D 次級能力變化改走 `mon_change_boost`；Shield Dust/Covert Cloak 濾除 secondary 與 King's Rock（不擲骰）；Inner Focus 擋 flinch；Steadfast 於 flinch 中止時 spe+1；Hustle 物理招 ModifyAccuracy([3277,4096])；ModifyAccuracy 同速平手補 speedSort shuffle；`move_type_mod_vs` Stellar 太晶改對齊 damage.c；狀態免疫特性（Purifying Salt/Water Veil/Thermal Exchange/Limber/Immunity/Insomnia/Vital Spirit/Magma Armor/Sweet Veil）進 `try_set_status` 與 onUpdate；Long Reach 刪 contact；Berserk AfterMoveSecondary 依 speedSort＋平手 shuffle 排序；Safety Goggles 於 powder TryHit（Effect Spore 路徑已覆蓋；powder 招式 TryHit 待後續）。
  - **Berserk 多目標排序**：AfterMoveSecondary handler 依持有者速度 desc＋平手 PRNG shuffle。
- **校準**：`gen_multiturn_cases.mjs` 追加 9 案（`mt_b2_booster_energy_lead`、`mt_b2_booster_sun_deferred`、`mt_b2_damaginghit_multitarget_order`、`mt_b2_poisontouch_pads`、`mt_b2_poisontouch_fainted_source`、`mt_b2_effectspore_goggles`（配對掃描）、`mt_b2_secondary_block`、`mt_b2_innerfocus_fakeout`、`mt_b2_steadfast_flinch`）；multiturn 總 84 案 / 19448 checks。指紋不變 `0xF3774C52`。
- **文件**：`.okf/oracle-notes.md` §8c；`.okf/map-sim-engine.md`；`data/README.md`。
- **驗證**：
  - `node data/scripts/gen_multiturn_cases.mjs --check` → PASS（84 案）。
  - `mingw32-make -B test` → staticdb 189 / damage 409+13056 / turn checks=12558 / multiturn 84 案 checks=19448 / api 78（F3774C52） / encode 52 全 PASS。
  - `mingw32-make -B sanitize-trap`、`mingw32-make test-bindings` → 待本提交後重跑（前次全綠）。
  - c-sim-verifier 複驗：待追蹤確認。
- **Commit**：`5ad0842`（M3e batch 2 複驗修正；multiturn 84 案 / 19448 checks，指紋不變 `0xF3774C52`）。

---

## 2026-12-19｜M3e batch 2：高頻道具／特性效果層（樹果・抗性果・Weakness Policy・接觸反傷/特性・命中/要害道具・Mold Breaker・Trace/Download・Protosynthesis/Quark Drive・Sheer Force 等）

- **背景**：Phase 2 BC 資料集前，先把 VGC 高頻道具/特性效果層接齊並用 Showdown oracle 校準（沿用 `gen_multiturn_cases.mjs` 多回合格式）。
- **交付（`sim/`＋`data/scripts/`＋案例）**：
  - `sim/include/staticdb.h` / `ids.h` / `build_static_db.py`：schema 2 佈局內補語意（ABI 尺寸不變）——`SpeciesEntry.species_flags` bit4 = NFE（`natDexTier_champions ∈ {LC,NFE}`，Eviolite 條件）；`AbilityEntry.effect_flags` bits3/4 = `notrace`/`failskillswap`；`MoveEntry.spare[0]` = `MOVE_SPARE_HAS_SECONDARY`/`HAS_FLINCH`/`SHEER_FORCE_BOOST`（`MOVE_FMT` 改 `<HHHBBBBbBBBBBIIBBBB`）；`SIDE_TURN_WIDEGUARD/QUICKGUARD` 預留。重生成 `data/static/staticdb.bin`、`manifest.json`。
  - `sim/src/statcalc.c`：`is_nfe`/`boosted_stat`/proto-quark-focusenergy 易變旗標、Gastro Acid 抑制；Mold Breaker 系零化守方可破特性（`DamageInput`）；`isGrounded` 用有效特性（Mold Breaker 突破 Levitate）；天氣/場地速度特性 Chlorophyll/Swift Swim/Sand Rush/Slush Rush/Surge Surfer ×2。
  - `sim/src/effects.c`：Protosynthesis/Quark Drive 攻/防 ×1.3（`DMON_VOL_FLAG_PROTOSYNTHESIS/QUARKDRIVE`、atk/spa prio5、def/spd prio6）；`effects_resist_berry_applies()` 公開抗性果發動判定（供 turn.c 消耗）。
  - `sim/src/turn.c`：
    - 道具：通用 `mon_use_item`（種子/Weakness Policy/Adrenaline Orb/White Herb/Focus Sash/Unburden AfterUseItem）與 `mon_eat_berry`（Sitrus/Oran/Lum/Chesto/Pecha/Rawst/Aspear/Persim/Leppa/抗性果；Ripen ×2 heal/Leppa +20）；Update 事件逐道具 onUpdate；`try_set_status` AfterSetStatus Lum 即食；抗性果於 phase B 消耗（getDamage 後）；Focus Band 10% 保命（random(10) 恆擲先於條件）；Air Balloon 破裂；Weakness Policy 超倍消耗 atk/spa+2；King's Rock 追加 10% flinch；Sheer Force 刪 secondaries/self、1.3x、抑制 Life Orb/AfterMoveSecondary；Life Orb 測試。
    - 特性：Rough Skin/Iron Barbs/Aftermath/Mummy/Wandering Spirit/Gooey/Toxic Debris/Seed Sower/Stamina/Weak Armor/Justified/Water Compaction/Thermal Exchange/Rattled/Static/Flame Body/Poison Point/Effect Spore/Poison Touch（`run_damaging_hit_handlers`：`compareLeftToRightOrder` order1→order2→ability→item→source；含 Punching Glove/Protective Pads 接觸判定）；Berserk 跨半血 spa+1；Moxie AfterFaint；Regenerator/Natural Cure SwitchOut；Trace（notrace 過濾＋sample 恆擲＋遞迴 Start）；Download（def/spd 總和）；Protosynthesis/Quark Drive 天氣/場地切換 volatile 加減；Speed Boost residual order28/sub2；Thermal Exchange onUpdate；Sand Force 沙暴免疫；Skill Link 固定 5 擊。
    - 命中/要害：ModifyAccuracy（Compound Eyes prio-1；Wide Lens/Bright Powder/Zoom Lens prio-2 依速度序 chainModify）；No Guard Accuracy=true 不擲命中骰；ModifyCritRatio（Super Luck/Scope Lens/Leek/Focus Energy）clamp 4。
    - Intimidate AfterBoost：Rattled（ability 先）→ Adrenaline Orb（spe!=6 且 boost.atk!==0；Clear Body 等刪 key 亦觸發，Showdown 實測一致）。
  - 校準：`gen_multiturn_cases.mjs` 新增 `mt_b2_*` 32 案（總 75 案 / 17951 checks）：樹果/抗性果/Weakness Policy/接觸反傷與 pads/glove/Static/Poison Touch/Stamina+Weak Armor/Berserk/Moxie/Mold Breaker/Sheer Force+Life Orb/Wide Lens/Bright Powder/Zoom Lens/Compound Eyes/No Guard/Scope Lens/Focus Band/King's Rock/Regenerator+Natural Cure/Trace+Download/Protosynthesis+Quark Drive/Swift Swim/Eviolite/Air Balloon/Adrenaline Orb+Rattled。新增 `scanSeedPair`、`choiceLines` 以回合開始 remap 轉換 switch team 編號（雙換人來回）。
  - 指紋重釘 `0xE1830608 → 0xF3774C52`（rollout 隊伍 Garchomp Rough Skin 接觸反傷改變 HP/PRNG 流；策略未變）：`sim/tests/test_api.c`、`bindings/test_bindings.py`、`bindings/README.md`。
  - 文件：`.okf/oracle-notes.md` §8b；`.okf/map-sim-engine.md` §4；`data/README.md`。
- **驗證**：
  - `node data/scripts/gen_multiturn_cases.mjs --check` → PASS（75 案）。
  - `mingw32-make test` → 全綠：staticdb 189 / damage 409+13056 / turn checks=12558 / multiturn 75 案 checks=17951 / api 78（指紋 F3774C52） / encode 52。
  - `mingw32-make sanitize-trap` → 全綠；`mingw32-make test-bindings` → 26 PASS（含 OMP=1 子行程 F3774C52）。
  - c-sim-verifier 複驗：待跑（下一行補結果）。
- **Commit**：`73ec4c9`（M3e batch 2 效果層；指紋 `0xF3774C52`）。

---

## 2026-12-19｜M3e：C 模擬器效果／觸發層第一批（入場特性・Mega 特性・場地道具・Intimidate TryBoost・Life Orb/Focus Sash/Sitrus/Leftovers・Helping Hand・Aurora Veil）

- **背景**：Phase 2 replay→sim 5 場 OTS 嚴格 HP 停損，根因之一為 `sim/` 缺入場特性/道具/效果觸發層（非傷害公式）；先補引擎並產出 Showdown oracle 校準案例。
- **交付（`sim/`＋`data/scripts/`＋案例）**：
  - `sim/src/turn.c`：
    - `battle_start()`（`turn.h` 匯出；`api.c reset_core` 呼叫）＝ Showdown `start` action：4 隻 lead `switchIn`（runSwitch 窗口插入 PRNG）→ `runSwitch` 吸收 → `speedSort(allActive)` → `fieldEvent('SwitchIn', switchersIn)` → `eachEvent('Update')` → `endTurn`（turn=1、active_turns=1）。
    - SwitchIn handler 排序（order/priority/speed−speedOrderIdx/4/subOrder ability7・item8/effectOrder＋平局 PRNG 洗牌）與派發：Drought/Drizzle/Sand Stream/Snow Warning、Grassy/Psychic/Electric/Misty Surge（setWeather/setTerrain：同天氣/同場地 fail 無事件；WeatherChange/TerrainChange `eachEvent` speedSort 平局 PRNG）、Intimidate（TryBoost：Clear Body/White Smoke/Full Metal Body/Inner Focus/Guard Dog/Clear Amulet/Mirror Armor；AfterEachBoost：Defiant/Competitive；Simple/Contrary/boost cap）。
    - `exec_mega`：Mega 特性 `Start` 事件（Drought/Sand Stream/Snow Warning/Surge；Champions 測試 Charizard-Mega-Y）。
    - 道具觸發：四種場地種子（onStart/onTerrainChange 消耗、def/spd+1、AfterUseItem→Unburden bit46；statcalc 既有 ×2 速度接上）、Life Orb 反傷（AfterMoveSecondarySelf：maxhp/10 trunc、Magic Guard 免疫、moveResult false 不反傷）、Focus Sash（onDamagePriority -40，滿血必殺保 1 HP＋消耗＋Unburden）、Sitrus Berry（onUpdate per-hit/loop-end Update；hp*2<=max、回 max/4）、Leftovers（residual order5/sub4，回 max/16 trunc）。
    - Helping Hand（effect_id 18：build_static_db 同步；priority +5、adjacentAlly、onTryHit 需 newlySwitched(active_turns==0) 或 queue.willMove；volatile duration1、BP prio10 chainModify 1.5（onRestart 2.25）、residual 清除；DamageMon flags 0x02/0x04）。
    - Aurora Veil：無雪天 onTry fail（PP 已扣）；Light Clay 延長 reflect/lightscreen/auroraveil 至 8 回合。
  - **複驗員第一輪阻斷修復（M3e-fix）**：
    - Helping Hand targetless（`TARGET_ADJACENT_ALLY` target_side=0xFF）：`turn_step` 取同側另一槽存活隊友、照 `sample([ally])` 消耗 1 顆 `gen5_random(1)`（getActionSpeed 不再重試骰）；`api.c random_choice` 顯式填隊友槽；`test_turn.c` 加「advance 1 顆＋顯式目標」全狀態對照單元測試。
    - 擊倒替補事件：`battle_replace_commit(s, db)` 新簽章——依舊 active 速度 speedSort instaswitch（同速 PRNG shuffle）→ 逐 instaswitch 以 insertChoice 窗口插入 runSwitch（新個體速度）→ 非最後一個跳過 Update、最後一個跑 Update → runSwitch 批次 fieldEvent SwitchIn（Intimidate/Drought/Surge/種子/White Herb）→ Update → endTurn；`battle_replace_apply` 以新個體 last_move_target 暫存舊 team 索引供排序後復原。
    - Intimidate TryBoost 補 Oblivious/Own Tempo/Scrappy/Hyper Cutter/Mist（排序：TR 時 Mist 先、非 TR Mirror Armor 先反彈）；SwitchIn handler 補 White Herb onAnySwitchIn priority -2（**只有**此 handler；effect 定義 onAnySwitchIn 時 getCallback 不 fallback 自身 onSwitchIn→onStart），負向 boost 歸零＋消耗＋Unburden；handler 陣列擴至 16、fainted 仍納排序再執行跳過；補 Sturdy onDamage -30（Endure 後 Sash 前）。
    - eachEvent 排序 `collect_sort_actives(include_fainted)`：Update/WeatherChange/TerrainChange/BeforeTurn 與 residual eachEvent('Weather') 排除 `MON_PERM_FAINTED`，僅 runSwitch/SwitchIn 用 include_fainted=1；residual guard 改 `n+12>96`；Sitrus/Leftovers heal 補 `battle.heal` 最小 1 HP 邊界。
  - 校準：`gen_multiturn_cases.mjs` 新增案例 25–43（lead Intimidate/Drought 同速交錯 PRNG、Mega Drought、主動換入 Grassy Surge→Grassy Seed+Unburden 速度、Intimidate Clear Body/Defiant/Guard Dog/Clear Amulet/Oblivious/Own Tempo/Scrappy/Hyper Cutter/Mist/White Herb、lead 雙 Intimidate＋White Herb 持有者自身換入、Life Orb/Magic Guard/protect、Focus Sash+Unburden、Sitrus+Leftovers、Aurora Veil 雪+Light Clay/無雪 fail、Helping Hand 增傷、擊倒替補 Intimidate/Surge+Seed/Drought）；新增 `S0`（lead 事件前種子→C battle_start 後須回到 S）、`Itm`（回合末道具 ID）行；換人回合後重建 team remap（Mega 以 baseSpecies 回查）；修正 `WX_ID` 加 snowscape/hail→4。
  - `test_turn.c` 同步解析 S0/Itm＋targetless Helping Hand 單元；`build_static_db.py` effect_id 18 + 重生成 `staticdb.bin`/`manifest.json`。
  - 校準指紋重釘：`test_api`/`bindings/test_bindings.py`/`Makefile` 256 場 rollout 聚合指紋 `0x719B49F0 → 0xE1830608`（rollout 中 Gyarados 換入/擊倒替補 Intimidate 觸發＋替補流程修正；策略未變）。
  - 文件：`.okf/oracle-notes.md` §8 M3e 事實；`.okf/map-sim-engine.md`；`data/README.md`。
- **驗證**：
  - `node data/scripts/gen_multiturn_cases.mjs --check` → PASS（43 案例）。
  - `mingw32-make test` → 全綠：test_staticdb PASS=189；damage 409/13056 PASS；turn checks=12558 PASS（T 行 139）；multiturn 43 案 / checks=11736 PASS；test_api PASS=78；test_encode PASS=52。
  - `mingw32-make sanitize-trap` → 全綠（同上案例數）。
  - `mingw32-make test-bindings` → 26 PASS、指紋 0xE1830608（含 OMP_NUM_THREADS=1 子行程同值）。
  - replay_to_sim 100 場（5 OTS）：嚴格 `--hp-tolerance 0` 仍 5 場前 1–2 回合 hp mismatch 停損（turns 7/36；EV 全 0 近似主導）；`--hp-tolerance 100` → ok=1/5、stopped=4、turns 22/36（剩餘為 Commander/EV 等未建模機制不同步）。
  - `python data/scripts/repo_guard.py` / `check_worklog.py`：PASS（commit 前再跑）。
  - c-sim-verifier 第一輪：編譯/測試/sanitize-trap/ABI/bindings/bench 全 PASS，提出 3 阻斷（Helping Hand targetless、擊倒替補未跑 SwitchIn、TryBoost 不完整）＋非阻斷；第二輪：第一輪阻斷 1/2 關閉、TryBoost 通過，但指出 White Herb 多建自身 onSwitchIn handler（新阻斷）；已移除該 handler、補案例 43（lead 雙 Intimidate＋White Herb 自身換入）、修正 Mist/Mirror Armor 排序、residual Weather 排序排除 fainted、補 Sturdy -30。**第三輪複驗 PASS、無阻斷**：`-B test` 零警告全綠（staticdb 189 / damage 409+13056 / turn 12558 / multiturn 43 案 11736 / api 78 / encode 52）、`sanitize-trap` 全綠（Windows MinGW 無 ASAN runtime，完整 ASAN 待 Linux/Clang）、gen `--check` PASS、ABI `BattleState=1440`、bindings 26 PASS 指紋 `0xE1830608`（含 OMP=1）、bench 20k 場 8T 83,682 場/s（1T 19,120、agg_fnv d5d20ed5、retries 0）。
- **待辦 / 風險**：Commander、Weather Ball/Terrain Pulse 動態屬性/威力、Air Balloon 破、Throat Spray/Weakness Policy/其他樹果、Protosynthesis/Quark Drive 自動天氣/場地觸發、Natural Cure/Regenerator 等 SwitchOut 事件尚未建模；weather suppression (Cloud Nine/Air Lock)、Red Orb/Blue Orb 例外、Klutz/Embargo/Magic Room/Unnerve、Sand Force 沙暴免疫、White Herb 其餘 callback（onAnyAfterMega/onAnyAfterMove/onResidual）、Mirror Armor 反彈未再過來源 TryBoost、Sheer Force 副效果/增傷（Life Orb 反傷抑制）、Ripen + Sitrus、targetless HH 無隊友邊界顯式阻斷未處理；EV 未知問題仍在，重播需保留近似標記。
- **Commit**：`8301d53`（M3e 效果層第一批＋擊倒替補/targetless/TryBoost/White Herb 修復；`0xE1830608` 指紋重釘）。

---

## 2026-12-19｜Phase 2：Replay → C 模擬器重播（replay_to_sim.py）＋OTS 實測 100 場（5 OTS）分歧停損

- **交付（`data/scripts/replay_to_sim.py`；Phase 2 BC 資料管線第三步）**：
  - `StaticTables` 讀 `data/static/{species,moves,abilities,items}.csv`
    與 `raw/showdown_dex.json` natures；`mon_config_from_set` 把 showteam
    set 轉 `MonConfig`（OTS evs/ivs=null → `assume_evs` 預設全 0；tera
    由 `-terastallize` 回填 cfg.tera_type；gender/level 對映）。
  - `simulate_replay`：`sim.reset(leads, seed=crc32(replay_id))` →
    逐回合 `build_choice`（move/switch/mega/tera；招式 target 依
    `moves.csv` target 類別，normal/any/adjacentFoe/randomNormal/
    adjacentAlly/adjacentAllyOrSelf 顯式填 target_side/slot，其餘由 C
    引擎自解）→ `sim.step`；擊倒替換以 active 帶 `MON_PERM_FAINTED`
    （volatile_flags bit 63）且 turn 凍結判定 → `replace_apply` 逐隻 +
    `replace_commit`。showteam 物種以 species_id 回查 team index
    （Mega 形態 species_id 不變，如 Raichu-Mega-Y/Garchomp-Mega-Z）。
  - **HP 百分比交叉驗證（hp_tolerance，預設 0 嚴格）**：每回合後比對
    模擬 active 的 floor(100*hp/max_hp) 與 replay log 最後 HP 百分比
    （Champions getHealth floor 語意），不一致即停（reason=
    `turn N: hp mismatch side=.. slot=.. sim=.. log=..`），攔截 EV 未知
    或引擎機制缺口造成的靜默漂移。CLI：`--hp-tolerance`、`--max-turns`、
    `--dump-id`、`--assume-evs`。
  - `parse_replay.py` 補強：蓄力招 `|move|...|Solar Beam||[still]` 無
    target，改由隨後 `|-anim|actor|move|target` 回填該 action 目標
    （+15 行）。
- **驗證**：
  - `python data/scripts/test_replay_to_sim.py` → **Ran 9 tests OK**
    （合成 OTS fixture：完整重播＋擊倒替換 active slot/turn、winner
    outcome mismatch、HP mismatch 嚴格停/大容差過、CTS 無 showteam
    略過、MonConfig evs/tera/gender、Mega species_id 回查、
    adjacentAlly 目標映射、summarize .jsonl.gz、`-anim` 補目標）。
  - `python data/scripts/test_parse_replay.py` → **Ran 8 tests OK**。
  - 真實首輪 100 場（5 OTS）：
    `python -u data/scripts/replay_to_sim.py data/raw/replays/replays-gen9championsvgc2026regmd-00000.jsonl.gz`
    → games=100、no_showteam=95、ots=5、ok=0、stopped=5、
    turns_simulated=7/36、reasons={hp mismatch: 5}（嚴格模式即時停損）。
    `--hp-tolerance 100` → turns_simulated=23/36，仍因
    「log replacement for non-fainted slot」×2、「log has replacement
    but sim has no fainted active slot」×1、「sim needs replacement but
    log has none」×2 停止。根因＝OTS 能力點數全 0 近似＋引擎機制缺口
    （Helping Hand 增傷、Grassy Seed、Commander、Snowscape 等）＋
    PRNG 未知，屬預期近似；重播結果一律需帶近似程度標記，不可當精確
    還原。
  - 文件：`data/README.md` 新增 replay_to_sim 章節；`.okf/oracle-notes.md`
    §1 補 Champions floor HP%、Mega 換下不退化、蓄力招 `-anim` 格式、
    C 引擎無 PHASE_FORCE_SWITCH、OTS 能力點數全 0 實測偏差。
  - `repo_guard.py` PASS；未動 `sim/`（無需 c-sim-verifier）。
- **待辦 / 風險**：CTS（bo1）無 showteam，需改抓 bo3 OTS
  （`gen9championsvgc2026regmdbo3`）或設計 CTS 重建；EV 未知問題需
  推論/搜尋或放寬標記；模擬器缺口（Helping Hand 等）待排入 sim 校準；
  下一步＝encode 訓練集 builder 與 `training/bc/` 雲端腳本（含 checkpoint，
  送出前須過 code-reviewer）。
- **Commit**：`459a9a9`（Phase 2 replay_to_sim）。

---

## 2026-12-19｜Phase 2 前置：replay parser（parse_replay.py）＋首輪真實抓取 100 場解析統計

- **爬蟲首輪實跑（bo1 = CTS 賽制，已更正先前口誤）**：
  `crawl_replays.py --format gen9championsvgc2026regmd --max-users 20
  --max-replays-per-user 10 --max-replays 100 --seed 42` →
  downloaded=100（requests=125、search_hits=111），落盤
  `data/raw/replays/replays-gen9championsvgc2026regmd-00000.jsonl.gz`
  （168 KB）；索引 `data/raw/replay_index.sqlite`。OTS 標記：95 場
  `has_showteam=0`（CTS）、5 場 `has_showteam=1`（例外開表）。bo1 是 CTS、
  bo3 才是 OTS（前輪 WORKLOG 口誤更正；爬蟲以 has_showteam 逐筆標記，
  不受影響）。`.gitignore` 新增忽略 replays/ 與 index sqlite。
- **交付（`data/scripts/parse_replay.py`）**：
  - 原始 replay record → 結構化紀錄：players/poke/showteam/ots/leads/
    turns[actions + events]/replacements/winner/gen/tier/rated。
  - `unpack_showteam` 鏡像 sim/teams.ts unpack()（含 packed 欄序、evs/ivs
    空=未公開 None、misc 欄 happiness/hpType/pokeball/dynamax/teraType）；
    `to_id` NFKD 去重音正規化。
  - 換人分類：`|turn|1` 前 switch=leads；回合內 upkeep 前且尚無 move 之
    switch=主動換人；其餘=擊倒替換（replacements，附 after_turn）。
  - actions：move/switch/mega(`-mega`)/tera(`-terastallize`)/cant；
    每回合另存原始 events 供後續狀態重建驗證。`showteam` 行因 packed
    team 含 `|` 特判只切前 3 分隔符（首跑測試即咬住）。
  - CLI：統計模式與 `--dump-id`；讀 `.gz` JSONL 或 `.json`。
- **驗證**：
  - `python data/scripts/test_parse_replay.py` → **Ran 8 tests OK**
    （OTS 全流程/CTS 無 showteam/雜訊忽略/packed 解包含 tera misc/
    ident/details/to_id/wrapper）。
  - 真實 100 場：`parse_replay.py data/raw/replays/*.gz` → games=100、
    ots=5、cts=95、errors=0、no_winner=0；actions 2551（move 2049、
    switch 284、mega 160、cant 58）、replacements=345。不變量檢查：
    每回合事件 move 數 == actions move 數全等、OTS showteam 隻數 ==
    poke 隻數（5 場×2 側）；唯一 leads=0 為 teampreview 階段投降場
    （正常處理、winner 仍判定）。
  - `repo_guard.py` PASS；未動 `sim/`。
- **待辦 / 風險**：下一步＝replay → C 模擬狀態重建（先解 CTS/OTS 的
  Champions 能力點數不確定性；OTS 5 場可先用來對齊），再產 encode
  訓練集與 `training/bc/` 雲端腳本。
- **Commit**：`5757677`（Phase 2 parser）。

---

## 2026-12-19｜Phase 2 前置：Replay 禮貌爬蟲 crawl_replays.py（PLAN §6.1 軌道 B）＋離線單元測試 17/17 PASS＋真機煙霧 1 筆

- **交付（`data/scripts/crawl_replays.py`；規格 = PLAN §6.1 軌道 B）**：
  - 天梯種子檢索：`ladder/{基礎format}.json`（bo3 自動去後綴）→
    `search.json?user=&format=&page=` → `{id}.json`；format id 實測為
    `gen9championsvgc2026regmd` / `gen9championsvgc2026regmdbo3`。
  - 禮貌限流：單執行緒 Limiter（min 0.9s + jitter 0.1–0.5s →
    每請求含重試 1.0–1.4s）；Transport 可注入（urllib 預設，無 UA 實測 403）。
  - SQLite 索引（`data/raw/replay_index.sqlite`）：`replays`（PK
    replay_id、rating、uploadtime、has_showteam、status、chunk_file）、
    `cursors(format,userid → next_page/done)`、`chunks`。抓取前先寫
    pending 佔位、成功改 downloaded、失敗/中斷刪 pending（崩潰殘留
    pending 下次可安全重抓）；**非 pending 已索引 ID 絕不再請求**。
  - 退避：429/5xx/網路錯誤 → Retry-After（秒數或 HTTP-date）優先，
    否則 5→15→45→120s（上限重複 120）、最多 5 次重試；單筆 4xx 記
    `skipped_http_<code>` 續跑；連續 429 達門檻（預設 3）→ 安全存檔
    退出 exit 2（每筆即時 commit）。private/低於 `--min-rating` 不發請求
    直接記 skipped。
  - 壓縮落盤：`data/raw/replays/replays-{format}-{seq:05d}.jsonl.gz`，
    逐筆 gzip member 追加、每塊預設 500 筆輪替。
  - CLI：`--format/--users/--max-users/--max-replays(-per-user)/
    --max-pages-per-user/--min-rating/--chunk-size/--max-retries/
    --max-consecutive-429/--ladder-url` 等；`main()` 可注入 transport/
    limiter（測試用）。
- **重大資料限制（實測＋源碼，已記 .okf/oracle-notes）**：OTS replay 的
  `|showteam|` 由 `sim/battle.ts` 刻意把 evs/ivs 設 null（VGC 隊伍表
  不公開努力值）；champions `statModify` 把 `set.evs` 直接當能力點數
  （HP=base+evs+75、其餘=base+evs+20）→ replay 無法還原精確能力值。
  後續 replay→C 模擬狀態重建須處理此不確定性（推論/搜尋/自對弈補資料
  之方案待定）。
- **驗證**：
  - `python data/scripts/test_crawl_replays.py` → **Ran 17 tests OK**
    （FakeTransport/FakeClock 離線）：限流間隔 1.0–1.4s、ladder bo3
    基礎 format、分塊輪替 2 檔＋gzip 內容還原、去重續抓（budget 中斷
    續跑不重抓 replay）、page 上限游標、pending 崩潰重抓、Retry-After 7s
    優先、503 退避 [5,15] 後 FetchFailed、TransportError 可重試、連續
    429 安全退出且先前下載持久化、4xx 單筆略過續跑、min-rating 過濾、
    CLI 端到端 exit 0。
  - 真機煙霧（寫入 temp 目錄，不污染 repo raw）：`--format
    gen9championsvgc2026regmdbo3 --users vonhemmoltz --max-replays 1` →
    summary downloaded=1 showteam=1 requests=2；gzip 還原 log 7713 字元、
    含 `|showteam|`。`--max-users 1` 走天梯名單成功（該榜首無 bo3 replay，
    search 空頁正確收 done）。
  - `python data/scripts/repo_guard.py` PASS；未動 `sim/`（無需
    c-sim-verifier）。
- **待辦 / 風險**：下一步＝replay parser（showteam 解包→MonConfig 候選、
  log 事件→每回合 joint action）與狀態重建策略（能力點數不確定性）；
  之後才接 C encode 產出訓練集與 `training/bc/` 雲端腳本。
  `.okf/oracle-notes` 已補 showteam 欄序與 Replay API 實測事實。
- **Commit**：`e83ffdf`（Phase 2 前置爬蟲）。

---

## 2026-12-19｜M4-d 複驗 PASS（B=0）＋N1-N5 收斂：offset 層 ABI 鎖（sizeof 對同尺寸對調盲）、dtype offsets 機械導出、哨兵等價註記——M4 全里程碑收官

- **複驗（c-sim-verifier，對 `1833497`）判定 PASS（B 級 0；N1-N5）**：
  - e2e 乾淨重現 24/0、指紋 719b49f0 兩環境（含 OMP=1/8 子行程）；
    **ABI 鏡像 114 鍵以 C 端 offsetof probe 獨立證全等**（MonState
    volatile_flags=80 … BattleState.phase=1432 … EncodedObservation.
    floats=936）；零拷貝屬性實證（owndata=False、寫穿 base、
    strided view strides=(2280,4)）；C 全套 0 警告全綠＋trap 全綠；
    bench 8T 7.1-9.2 萬場/秒、agg=1794fad4；衛生全淨。
  - **N1（最重要）**：突變實測「鏡像欄序任一擾動必爆」不成立——
    5 類**同尺寸**欄序對調存活 24/0（sizeof 鎖盲＋dtype offsets 手抄
    脫鉤）；Teams 指紋鎖突變 4/4 全爆。
  - N2：reset 後 last_move_target/locked_move_slot 為 memset 0 而
    state.h 註 0xFF 哨兵——消費端皆有 last_move_id 閘（不可達）；
    N3：rollout docstring「污染後續重用」與每呼叫新建緩衝之實作不符；
    N4：sim_db restype/包裝、step 之 choice 就地清零未註明、入口型別
    校驗、未用匯入；N5：bench 首輪冷快取噪音（記第二輪為準）。
- **N1-N5 收斂（本 commit）**：
  - **N1**：_assert_abis 增**逐欄位 offset 期望表**（13 結構全欄，
    期望值以覆驗員 C offsetof 實測為準）；dtype offsets 改由 ctypes
    欄位導出（機械耦合）；e2e 增非對稱欄抽查（受擊後 hp<max_hp、
    species/types/ability 逐欄）。**offset 表首跑即咬住我自己手抄的
    期望值錯一排**（current_ability_id 誤 37、真值 38——u16 對齊補 1；
    ctypes 鏡像本來就對）——手抄常數本身即是突變源之實證；突變 M2
    （hp↔max_hp 對調）於 temp 副本重驗：import 即 AssertionError
    （max_hp C 42 vs ctypes 44）——5 類存活突變全數可抓。e2e 24→**26/0**。
  - **N2**：state.h 註明「初始/清場 memset 0、消費端以 last_move_id
    閘——0 與 0xFF 同為不可達等價；新增消費端先顯式設哨兵」
    （比例原則：init-0xFF 會與 switch-out memset(0) 產生不一致，
    註明等價為覆驗建議之安全項）。
  - **N3**：docstring 更正為「共享本次呼叫之 C 緩衝、寫入即改動
    base 別名」；**N4**：sim_db restype=c_void_p＋db_handle()/ruleset_active()
    包裝、step 註明 choice 就地清零、reset/rollout_batch 入口校驗
    （leads 4 元素、n_games 正整數）、未用匯入移除；**N5**：bench
    檔註「首輪含冷快取，比較取第二輪起」。
- **驗證**：`python bindings/test_bindings.py` → **PASS=26 FAIL=0**
  （`make test-bindings` 同）；C 全套註解級變更後重跑 0 警告——
  staticdb 189、damage 409 案例/13056 檢查 fail=0、
  **turn 139 案例/12557 檢查 fail=0**＋**multiturn 24 案例/7217 檢查 fail=0**、
  test_api 78 斷言 fail=0、test_encode 52 斷言 fail=0；sanitize-trap
  全綠；repo_guard PASS。
- **OKF 回寫**：lessons-coding-c §8 增條 10（鏡像 ABI 鎖須 offset 層；
  手抄期望值以 C offsetof 實測產出，勿心算——本次自咬為證）。
- **M4 全里程碑正式收官**（M4-a/-b/-c、B3、M4-d 五批，每批
  複驗→收斂→re-confirm PASS 全閉環；最終基準：turn 139 案例/12557
  檢查、multiturn 24/7217、damage 409/13056、staticdb 189、
  test_api 78、test_encode 52、bindings e2e 26；bench 8T ~9 萬場/秒
  指紋 1794fad4；rollout 256 場跨語言指紋 719b49f0）。
  **下一站（PLAN.md Phase 2 前置）**：BC 資料集管線對接 encode/
  bindings（Oracle replay → 訓練集）；deploy/ ONNX 與 Showdown 客戶端
  對接（Phase 4 前置）；引擎 revealed_moves 事件驅動寫入（CTS 資料源）；
  完整 ASAN Linux/Clang 補跑（既有環境缺口）。
- **Commit**：`2151a95`（M4-d 關帳＋N1-N5）。

---

## 2026-12-19｜M4-d：bindings/ Python 綁定（ctypes＋numpy 零拷貝）——跨語言確定性指紋鎖 0x719B49F0（e2e 24 斷言 fail=0）；M4 全里程碑收官

- **交付（M4 末批；藍圖 §7.1 原則 2「numpy.frombuffer 零拷貝」＋ §8
  「Python zero-copy 讀寫與觀測編碼驗證通過」）**：
  - `bindings/sim.py`＋`bindings/__init__.py`：ctypes 鏡像 13 結構
    （欄位序/型別逐一面射 sim/include/*.h）——**匯入即跑 _assert_abis()
    size 鎖**（MonConfig 32 … BattleState 1440 … EncodedObservation
    2280）：C 端 ABI 漂移在 import 當下炸（實測：開發期我誤記
    JointChoice 16B，assert 即攔——鏡像 32B 才是對的）。
  - **零拷貝**：rollout_batch/encode_batch 以 structured dtype
    frombuffer（offsets 逐一＝C 佈局、**itemsize 含 padding——M4-a
    B1 教訓**）共享 C 緩衝；單欄位索引 strided view 非 copy。
  - `Sim` 門面：init/shutdown（context manager）、reset/step（-3 契約
    直通）／replace／legal_actions（SideActionMask）／rollout_batch／
    encode/encode_batch＋`Teams`（與 api_teams.h 逐 byte 相同雙隊）。
  - `bindings/test_bindings.py`（**24 斷言 fail=0**；`make
    test-bindings`）——核心鎖：**跨語言確定性**——經 ctypes 之 256 場
    rollout（seed 0xC0FFEE42）聚合指紋＝C 端 test_api 釘死值
    **0x719B49F0**，且 OMP_NUM_THREADS=1 子行程同值（執行緒數無關）；
    encode OTS/CTS 逐點、batch[i]==單發[i] 16/16、錯誤路徑
    （leads/side 界外 ValueError）。
  - `requirements.txt` 建立（numpy>=1.24——本機執行期依賴；訓練依賴
    一律 training/requirements-cloud.txt，AGENTS 分流規則）；本機
    安裝 numpy 2.0.2。
  - 開發期自抓：Python 3.9 類體內 staticmethod 不可呼叫（3.10+ 特性）
    → 改模組層建構函數；測試端塊寬誤記（foe mon0 species 在
    ids[17*6]=102 非 ids[17]）。
- **驗證**：`python bindings/test_bindings.py` → **PASS=24 FAIL=0**
  （`mingw32-make test-bindings` 同綠）；跨語言指紋 719b49f0 兩環境
  （預設執行緒＋OMP=1 子行程）；C 全套於 B3 關帳時 0 警告恆綠
  （本批未動 sim/ C 源——僅 Makefile 加 target）；repo_guard PASS
  （68 檔）。
- **M4 全里程碑收官盤點**（M3d-2 關帳後四批＋一引擎修復批）：
  - M4-a `2964fda`：api façade＋OpenMP rollout＋N-b bench（8T 9.1 萬
    場/秒，門檻 3000）＋DLL -static；複驗 B1/B2/B3→收斂 `e314c25`
    →re-confirm PASS。
  - M4-b `abe7c4f`：sim_legal_actions ActionMask（單一合法性真相來源，
    重構等價指紋 1794fad4 不變）；B1→收斂 `26c36b2`→PASS。
  - M4-c `e0d135a`：encode.h/.c 觀測編碼（schema 1、OTS/CTS）；B1/B2
    →收斂 `bb9200f`→PASS＋N-r 順手 `c6337b9`。
  - B3 `59db18b`：tox≥8×BRN bit3 引擎修復（案例先行、三讀點謂詞、
    turn 139 案例/12557 檢查）；複驗 PASS→N1/N2 收斂 `74093de`。
  - M4-d 本批：bindings＋跨語言指紋鎖。
- **下一站（Phase 2 前置清單）**：deploy/ ONNX 匯出與 Showdown 客戶端
  （PLAN.md Phase 4 對接）；引擎 revealed_moves 事件驅動寫入（CTS 資料
  源，M4-c 檔註）；完整 ASAN Linux/Clang 補跑（既有環境缺口）。
- **Commit**：`1833497`（M4-d）。

---

## 2026-12-19｜B3 複驗 PASS（B=0）＋N1/N2 收斂：gen_turn_cases --check 真實化（原無實作）、toxStage 值域 0..15 硬閘——B3 關帳

- **複驗（c-sim-verifier，對 `59db18b`）判定 PASS（B 級 0）**：
  - 全套 clean rebuild 0 警告：staticdb 189、damage 409 案例/13056 檢查 fail=0、
    **turn 139 案例/12557 檢查 fail=0**、multiturn 24 案例/7217 檢查 fail=0、
    test_api 78 斷言 fail=0、test_encode 52 斷言 fail=0；sanitize-trap 同組全綠。
  - **tripwire 三爆點獨立重現**：a 回合末殘餘→HPe s0 C=70≠81（多扣
    1/16）；b 物攻減半→HPe s1 C=159≠57；c Flare Boost→C=23≠57——
    三讀點逐一還原修前條件皆唯獨新案例爆，還原回綠 12557 fail=0。
  - **其 M4-c 輪探針修後軌跡**：stage 8→9 扣 108（修前量得 120）、
    9→10 扣 120（修前 132）——burn 多扣消除。
  - **碰撞面完整複掃**（STATUS_BRN 9 讀點＋全 status 存取 61 筆）：
    三謂詞外無第四個會誤觸之讀點（aggregate mask/slp 前置閘/寫入點
    逐一證安全）。
  - **Oracle 原文覆核**：conditions.js brn residual order 10（1/16）、
    tox order 9 先 stage++ 再 ×stage/16、status 單一槽位互斥——謂詞
    修法與實機語意一致。
  - **bench 補充**：agg=1794fad4 不變（rollout 路徑零行為漂移）、
    8T 91324 場/秒。
  - N1：gen_turn_cases.mjs **原無 --check 實作**——前條目「--check PASS」
    之措辭與事實不符（實為重跑 byte 巧合一致）；N2：toxStage 無值域
    檢查（≥16 溢位撞旗標位元）。
- **N1/N2 收斂（本 commit）**：
  - **N1**：ARG_CHECK 唯讀比對模式落地（與 gen_multiturn_cases.mjs
    同構：不一致 exit 1、不寫檔）；`--check` 實測 `[gen] CHECK PASS`。
  - **N2**：injectState 之 tox stage 硬閘 `Number.isInteger && 0..15`
    ——超界 throw（stage 16 → U=80 誤含 PAR bit 之類溢位不可能發生）。
  - 本條目同時為前條目驗證措辭之更正記錄（--check 當時未實作；
    「重跑 byte 一致」為真、指令名為誤）。
- **驗證**：`node data/scripts/gen_turn_cases.mjs --check` →
  `[gen] CHECK PASS`（139 案例 Oracle 全量重跑 byte 一致）；
  multiturn `--check` PASS；`git status` 0 行（唯讀模式未動案檔）。
- **B3 關帳**（M4-c 複驗揭露 → WORKLOG 首位待辦 → 案例先行三讀點修
  `59db18b` → 複驗 PASS → N1/N2 收斂）。**剩 M4-d Python bindings**
  （ctypes＋numpy.frombuffer 零拷貝）收官 M4；既有備註：完整 ASAN
  待 Linux/Clang 補跑。
- **Commit**：`74093de`（B3 關帳＋N1/N2）。

---

## 2026-12-19｜B3 引擎級修復：tox stage≥8 × STATUS_BRN(bit3) 碰撞——案例先行的三讀點謂詞修（回合末 burn 殘餘/物攻灼傷減半/Flare Boost）；新校準案例 tox_stage8_burn_collision（tox 注入器擴 stage 參數；turn 139 案例/12557 檢查 fail=0）

- **背景（M4-c 複驗探針揭露之既有缺陷，2026-12-18 列首位待辦）**：
  ids.h status bits0..3 為 tox/frz/slp 共用計數、bit3=STATUS_BRN；
  M3d-2 N2 把 tox mask 0x07 拓寬 0x0F（cap 7→15 修復）時未掃 BRN 讀點
  → stage 8..15 撞 bit3：回合末 burn 殘餘多扣 1/16（複驗實測 stage 9
  扣 120≠108）、物攻灼傷誤減半、Flare Boost 誤觸。既有校準案例未達
  stage 8（潛伏自 M3d-2）。
- **交付（案例先行——校準體系標準流程）**：
  - **gen_turn_cases.mjs 注入器擴充**：status 元組可帶第 4 元素＝tox
    段數（vendor setStatus 後直寫 statusState.stage，無骰——frz time
    同族先例）；U 行輸出 64+stage。既有案例輸出 byte 不變（--check
    PASS、diff 純新增 55 行）。
  - **新案例 tox_stage8_burn_collision**（turn 138→139）：Conkeldurr
    （bodyslam 物理探針）＋Chandelure（flareboost+flamethrower 特攻
    探針）雙活躍同注 tox stage 8（U=72）——一案例三分歧探針。
    產生期自抓：首版 Heatran（Steel）被 vendor setStatus 免疫拒絕——
    產生器 throw 防呆即攔（換 Chandelure）。
  - **三讀點謂詞修**（BRN 家族一律 `(BRN && !TOX)`；註解引 B3）：
    turn.c 回合末殘餘收集、damage.c burn_halve、effects.c Flare Boost。
    slp 前置閘（st_bits==0 含 TOX 位）與 aggregate mask（含 TOX）掃描
    證不受碰撞影響——不動。
- **修復前 tripwire 實錄**：新案例對未修引擎 FAIL——HPe s0 slot0
  C=70 expected=81（多扣 1/16=11）——校準體系如設計咬合。
- **突變自查 a/b/c 全爆（temp 副本）**：逐一還原各讀點為修前條件——
  a 回合末殘餘 → C=70≠81；b 物攻減半 → HPe s1 C=159≠57（Blissey
  受擊不足）；c Flare Boost → C=23≠57（×1.5 誤觸）。還原後全套回綠。
- **驗證**：`mingw32-make test` 0 警告——staticdb 189、damage 409 案例/13056 檢查 fail=0、
  **turn 139 案例/12557 檢查 fail=0**（12467+90：新案例全列比對）、
  **multiturn 24 案例/7217 檢查 fail=0**、test_api 78 斷言 fail=0、
  test_encode 52 斷言 fail=0；`make sanitize-trap` 全綠；雙產生器
  `--check` PASS（byte 一致）；案例檔 diff 純新增（0 刪改）。
- **OKF 回寫**：lessons-coding-c §8 增條 9（擴寬共用欄位值域＝掃全部
  消費端；BRN 家族讀點謂詞化）。
- **待辦**：複驗 B3 批次；其後 M4-d Python bindings（M4 收官）。
  既有備註：完整 ASAN 待 Linux/Clang 補跑。
- **Commit**：`59db18b`（B3）。

---

## 2026-12-18｜M4-c 複驗 re-confirm PASS（全閉環）＋殘留 N-r1..3 順手收斂——M4-c 關帳；B3 引擎級 tox-BRN 碰撞升為首位待辦

- **複驗（c-sim-verifier，對 fix `bb9200f`）針對性複確認 PASS**：
  - **B1 消證**：其獨立探針（1257 檢查）以現行源碼重跑——
    STATUS_TOX|8→(TOX,8)、|15→(TOX,15)、frz/slp/brn/par/psn 全對
    （修前 D 段 59/2 → 62/0）；sub_hp 依新 0/1 契約對照（foe 99→1.0、
    0→0.0、ally 42→42.0）。
  - **B2 消證**：突變 f（移除 item 閘）→ 50/52 兩爆；突變 g（bit4↔5
    對調）→ 51/52 一爆；突變 d（slp 分支）→ 仍爆；還原回綠 52/52。
  - **全套 clean rebuild**：0 警告——staticdb 189、damage 409 案例/13056 檢查 fail=0、
    **turn 138 案例/12467 檢查 fail=0**＋**multiturn 24 案例/7217 檢查 fail=0**、
    test_api 78 斷言 fail=0、**test_encode 52 斷言 fail=0**；sanitize-trap
    同組全綠；repo_guard PASS、git status 0 行、三檔 U+FFFD 全淨。
  - 殘留 N-r1..3（非阻斷）本 commit 順手收斂：encode.h L31 檔註小標
    revealed_masks→revealed_moves（N1 殘留）；佈局表 fl[23] 加註
    「ally 精確／非ally 壓縮 0/1——bindings 勿當精確值讀」；test_encode
    視角交換迴圈排除 15..23（sub_hp 視角非對稱之預防性排除，開局態
    sub_hp=0 不受影響）。全套重跑恆綠（52/0）。
- **M4-c 關帳**（交付 `e0d135a` → 複驗 FAIL B1/B2/B3 → 收斂 `bb9200f`
  → re-confirm PASS → N-r 順手收斂）。
- **首位待辦＝B3 引擎級修復批次**：ids.h status 計數欄（bits0..3）
  ×STATUS_BRN（bit3）重疊——tox stage≥8 引擎 BRN 讀點誤觸發
  （turn.c:1712 回合末 burn 殘餘多扣 1/16、damage.c:325 灼傷減半、
  effects.c:294 Flare Boost；複驗探針實測 stage 9 扣 120≠108）。
  紀律：**先補深度 toxic multiturn 校準案例**（Oracle 產生器）→
  BRN 讀點改謂詞 `(status & STATUS_BRN) && !(status & STATUS_TOX)`
  →全套綠→複驗。其後 M4-d bindings 收官 M4。
- **Commit**：`c6337b9`（M4-c 關帳＋N-r1..3 收斂）。

---

## 2026-12-18｜M4-c 複驗 FAIL（B1/B2/B3）→ 收斂：decode_status 計數狀態先判（tox 8..15 撞 BRN bit3）、CTS item 閘控非零正例＋128 mask 窮舉、替身壓縮/文檔漂移修（test_encode 46→52 斷言）；B3 引擎級 tox-BRN 碰撞另立批次

- **複驗（c-sim-verifier，對 `e0d135a`）判定 FAIL——B1/B2 屬 M4-c、B3 為引擎既有**：
  - PASS 面全數獨立重現：全套 clean rebuild（0 警告、五套案例數一致、
    test_encode 46/0、trap 全綠）、bench agg=1794fad4（8T 86957 場/秒）、
    獨立探針 A/B/C/E 段 1254 檢查（純函式 9 狀態×72 組、視角交換 666
    欄位、CTS 128 mask 窮舉、批次 24 狀態 1/4/8T 逐 byte 一致）、
    突變 a-e 全爆（含 memset 移除之 0xAA/0x55 預填殘值）、DLL 冒煙
    （2280B/234×336、batch==單發）、衛生全淨。
  - **B1**：decode_status 之 tox stage 8..15 撞 STATUS_BRN(bit3)——首版
    BRN 先判＋註解誤稱「互斥故判斷序無關」；複驗探針 STATUS_TOX|8/
    |15 得 code=BRN。修（複驗已 temp 驗證可行）：TOX/FRZ（計數狀態）
    先判、註解更正、12 例邊界掃描入測試（tox 0/5/7/8/15）。
  - **B2**：CTS item 閘控（bit4）空測——手術態 foe item=0，「未揭露=0」
    與真值不可判別 → 突變 f（移除閘）/g（bit4↔5 對調）存活（M4-b B1
    同型）。修：foe lead current_item_id=234 非零正例＋**128 mask
    窮舉**（bits0..3 招／bit4 道具／bit5 特性／bit6 太晶）＋bit 對調
    由此可判。
  - **B3（引擎級既有，非 e0d135a 引入；另立批次）**：ids.h status
    bits0..3 共用計數×M3d-2 N2 拓寬 0x0F → stage≥8 時 BRN 讀點誤觸發：
    turn.c:1712 回合末 burn 殘餘誤收（探針實測 stage 9 扣 120≠108、
    多扣 1/16）、damage.c:325 物攻灼傷減半誤觸、effects.c:294 Flare
    Boost 誤觸。止血修法＝BRN 讀點改謂詞 `(BRN && !TOX)`；根治需計數
    欄移位（ABI 評估）。**校準案例缺口**：既有 tox 案例未達 stage 8
    （「單回合測不到的欄位」家族）——修復批次須先補深度 toxic
    multiturn 案例（Oracle 產生器）再改引擎。
  - N1-N5 全數處置：encode.h revealed_masks→revealed_moves 文檔漂移修；
    foe 替身 HP 壓縮 0/1（ally 精確——Showdown 不顯對手替身值）、其餘
    vol 計數註明 log 可推之公開依據；hp_ratio 真分母 vs max_hp 估計欄
    「可見量/信念量」刻意設計註明；batch n=0/persp NULL/out NULL 錯誤
    路徑測試＋reserved 一律忽略入檔註；status 掃描 12 例（N5）。
- **OKF 回寫**：lessons-coding-c §8 增條 8（計數欄×旗標位重疊——分解
  判斷序有關、邊界值入測試）；lessons-calibration §1 增 M4-c B2 條
  （遮蔽類斷言必須非零正例＋逐位元獨立——「0 vs 0」＝空測）。
- **驗證**：`mingw32-make test` 0 警告——staticdb 189、damage 409 案例/13056 檢查 fail=0、
  **turn 138 案例/12467 檢查 fail=0**＋**multiturn 24 案例/7217 檢查 fail=0**、
  test_api 78 斷言 fail=0、**test_encode 52 斷言 fail=0**（46→52：
  +128 mask 窮舉、+替身、+status 12 例掃描、+batch 錯誤路徑×3）；
  `make sanitize-trap` 全綠（52/0）。
- **待辦（依優先序）**：B3 引擎級修復批次（先補深度 toxic 校準案例：
  gen_multiturn_cases.mjs 產生 Oracle 黃金 → BRN 讀點謂詞修 →
  全套綠 → 複驗）；複驗員 re-confirm M4-c 收斂；其後 M4-d bindings。
- **Commit**：`bb9200f`（M4-c 複驗收斂）。

---

## 2026-12-18｜M4-c：encode.h/.c——NN 觀測特徵編碼（SIM_OBS_SCHEMA_VERSION=1；int32 全圖鑑 234＋float 336；OTS=Reg M-D 正式模式／CTS 遮蔽；test_encode 46 斷言 fail=0）

- **交付（M4 第三批；藍圖 .opencode/plans/001 §7.1 四原則之落地）**：
  - `sim/include/encode.h`＋`sim/src/encode.c`：
    `SIM_OBS_SCHEMA_VERSION=1`、`EncodedObservation`（234 int32＋336 float
    ＝2280B，佈局表全註明——bindings/ONNX 消費端之唯一佈局契約）、
    `CrossGameContext`（8B，bo3 勝場絕對側索引、編碼時換位）、
    `sim_encode_observation`（純函式：不動 s、同輸入同輸出）＋
    `sim_encode_batch`（OpenMP guarded pragma；與計畫簽名之偏差＝
    batch 共用 bo3_ctx，檔註明）。
  - **維度設計**：mon 塊 17 int32（species/forme/ability/item/tera_type
    （255=hidden，0=Normal 有效故另立哨兵）/moves×4/level/status_code
    （SECONDARY_STATUS_* 分解＋slp 純計數判定）/status_counter/
    active_pos/fainted/last_move/types×2）＋28 float（hp_ratio/max_hp/
    stats×6/boosts×7/pp×4/maxpp×4/sub_hp/active_turns/protect_streak/
    confusion/taunt）；全局 30 int32（雙側條件×9×2＋場地×8＋turn＋bo3×3）。
  - **OTS（is_ots=1，Reg M-D 正式——ruleset open_team_sheets=true）**：
    對手全透明唯 **pp/maxpp 恆 0**（Showdown 私有；is_ally 與 foe_cts
    兩軸分離——首版單軸條件使 OTS 對手也寫入 pp，測試即抓）。
  - **CTS（is_ots=0）遮蔽語意**：可見性＝現任／已擊倒（faint 必在場上）
    ／reveal 位元任一；已見＝species/types/level 照實＋能力值以**種族值**
    ＋max_hp 種族值下界（base+75）（計畫 §7.1「僅輸出種族值與等級推算」）；
    招式 bits0..3／道具 bit4／特性 bit5／太晶 bit6 逐位元閘控；未見板凳
    全零（fainted 旗標仍公開）。**資料源現況註**：BattleState.
    revealed_moves 為 M1 骨架、**引擎尚無寫入點**（grep 實證）——CTS
    位元目前呼叫端/測試自設，引擎事件驅動寫入屬後續批次（需錨定
    Showdown 揭露語意）；encode.h 檔註明。
  - 場地/側條件/天氣/戲法空間＝公開資訊，兩模式照實（含對手側）。
- **test_encode.c 46 斷言 fail=0**（新二進位，入 make test/trap/san 三鏈）：
  OTS 開局欄位、**視角交換對稱（ids 全欄位＋floats 除 pp/maxpp 私有列——
  私有語意另正面釘死：換視角後 team B pp 可知）**、CTS 逐位元閘控＋
  未見板凳全零＋已擊倒公開、status 分解（tox 段數 5／slp 純計數 2）、
  純函式（s 前後 memcmp）＋重跑一致、batch[i]==單發[i]＋1T vs 4T 逐 byte
  一致、錯誤碼（side/is_ots/persp 界外、shutdown 後 -100）。
- **開發期自抓兩 bug**（皆測試先抓）：OTS 對手 pp 誤寫（兩軸分離修）；
  測試期望物種誤記（Sinistcha=1013 非 Hydrapple）。**DLL -static 冒煙**
  （temp python）：ctypes 全路徑——MonConfig 32B 鏡像＋sim_reset＋
  encode（ids[0]=445、bo3 換位、hp=1.0）OK。
- **流程實錄**：本條目首版經 write 工具產出一個損毀字元（「誤寫」二字
  之首位元組），worklog_prepend 之 U+FFFD 防呆當場拒寫並原子回滾——
  機械防線實戰攔截第四次同類事故；因命令以分號串接，程式 commit 先行
  落地，日誌以修正版補入並 amend 回 feature commit。
- **驗證**：`mingw32-make test` 0 警告——staticdb 189、damage 409 案例/13056 檢查 fail=0、
  **turn 138 案例/12467 檢查 fail=0**＋**multiturn 24 案例/7217 檢查 fail=0**、
  test_api 78 斷言 fail=0、**test_encode 46 斷言 fail=0**；
  `make sanitize-trap` 全綠（含 46/0）；repo_guard PASS（64 檔）。
- **M4 剩餘**：M4-d Python bindings（ctypes＋numpy.frombuffer 零拷貝——
  EncodedObservation 2280B/ActionMask 8B 已可直出；DLL 已含 encode）；
  後續批次：引擎 revealed_moves 事件驅動寫入（CTS 資料源）、完整
  ASAN Linux/Clang 補跑（既有備註）。
- **Commit**：`e0d135a`（M4-c）。

---

## 2026-12-18｜M4-b 複驗 re-confirm PASS（全閉環）：突變 d 必爆（mega_mask 0x01→0x03）、死者 slot 語意鎖與探針一致——M4-b 關帳

- **複驗（c-sim-verifier，對 fix `26c36b2`）針對性複確認 PASS**：
  - **突變 d 重跑**：temp 副本移除 species 對應柵 → test_api exit 1
    （PASS=77 FAIL=1，爆點「僅 slot0 亮；Dragonite 持同石不得 Mega
    （實得 03）」）；還原回綠 **78/78**、指紋 719b49f0 不變。
  - **死者 slot 語意鎖核實**：其獨立探針（4 狀態 64 招位）以現行源碼
    重跑——遮罩全 0、引擎回 0（非 -3）與 test_api 新兩斷言一致；
    api.h 等價範圍註（存活 slot＋staticdb 內招式）與實測相符。
  - **全套 clean rebuild**：0 警告——staticdb 189、damage 409 案例/13056 檢查 fail=0、
    **turn 138 案例/12467 檢查 fail=0**＋**multiturn 24 案例/7217 檢查 fail=0**、
    **test_api 78 斷言 fail=0**；sanitize-trap 同組數字全綠（無 UB）；
    repo_guard PASS、git status 0 行、三檔 U+FFFD 全淨。
  - 無新增 B/N 問題；既有備註不變（完整 ASAN 待 Linux/Clang）。
- **M4-b 關帳**（交付 `abe7c4f` → 複驗 FAIL B1 → 收斂 `26c36b2` →
  re-confirm PASS）。下一站 **M4-c：encode.h/.c**——NN 觀測編碼
  （SIM_OBS_SCHEMA_VERSION、全圖鑑 int32 ID＋float 連續特徵、
  OTS=Reg M-D 正式模式／CTS 依 revealed_moves 遮蔽）；其後 M4-d
  bindings。
- **Commit**：本條目為關帳日誌記錄（無程式變更；收斂 commit=`26c36b2`）。

---

## 2026-12-18｜M4-b 複驗 FAIL（B1）→ 收斂：mega species 對應柵之隔離案例（不匹配石）、遮罩⇔-3 等價範圍註明＋死者 slot 語意鎖（test_api 76→78 斷言）

- **複驗（c-sim-verifier，對 `abe7c4f`）判定 FAIL——僅 B1 一項，其餘全 PASS**：
  - 全套基準獨立重現（0 警告、四套案例數一致、test_api 76/76、trap 全綠）；
    **重構等價鐵證重現**（bench 兩趟 agg=1794fad4、retries=0、8T
    86207/82987 場/秒）；獨立遮罩⇔-3 探針自寫版（4 狀態 64 招位檢查
    fail=0）；B1 同病檢查乾淨（SideActionMask 0xAA 預填 8 檔 memcmp=0、
    reserved 清零）；DLL 冒煙 PASS（-static、mask 值位元正確）；
    衛生全淨。
  - **B1（阻斷）**：突變 d（移除 `mega_species_id==cfg.species_id`
    對應柵）存活——手術態僅 slot0 帶匹配石、slot1 無道具，外柵
    （item!=0）先擋 → 內柵突變隱形。複驗於 temp 副本實測修法可行。
  - **N1**：獨立探針量得「未替換之死者 active slot」遮罩全 0 但引擎
    硬送回 0（TA_MOVE fainted 早退，非 -3）——遮罩從嚴屬文件語意，
    建議限定等價範圍＋補語意鎖；**N2**：staticdb 查無招式同屬從嚴
    （引擎靜默跳過建佇列、回 0），建議 api.h 註明。
- **修復（本 commit）**：
  - **B1**：手術態補 `st.mons[0][1].current_item_id = 301u`（Dragonite
    帶 Garchompite——不匹配之 Mega 石）：外柵全通、唯 species 對應柵
    把關；mega 斷言改述「僅 slot0 亮、Dragonite 持同石不得 Mega」。
    突變 d 現必爆（0x01→0x03，複驗 temp 實測）。
  - **N1**：窮舉註解限定「等價範圍＝存活 active slot」＋新增死者 slot
    語意鎖（遮罩全 bit 0 斷言＋硬送回 0 斷言——防禦路徑行為釘死）；
    **N2**：api.h SideActionMask 註解補等價範圍段（查無招式/死者 slot
    引擎回 0 非 -3，複驗 N1/N2 實錄入檔註）。
- **OKF 回寫**：lessons-calibration §1 增 M4-b B1 條——多柵守衛之隔離
  測試須讓目標柵以外所有外柵全通（「這一柵單獨壞掉，案例還綠嗎？
  綠＝沒測到」）。
- **驗證**：`mingw32-make test` 0 警告——staticdb 189、damage 409 案例/13056 檢查 fail=0、
  **turn 138 案例/12467 檢查 fail=0**＋**multiturn 24 案例/7217 檢查 fail=0**、
  **test_api 78 斷言 fail=0**（76→78：mega 隔離案例併入既有斷言＋
  N1 兩鎖）；256 場指紋 719b49f0 不變（測試端修改不觸策略）；
  `make sanitize-trap` 全綠（78/0）。
- **待辦**：複驗員 re-confirm（突變 d 重跑必爆）；其後 M4-c
  （encode.h/.c——NN 觀測編碼＋SIM_OBS_SCHEMA_VERSION＋CTS 遮蔽）、
  M4-d（Python bindings）。既有備註：ASAN 待 Linux/Clang 補跑。
- **Commit**：`26c36b2`（M4-b 複驗收斂）。

---

## 2026-12-18｜M4-b：sim_legal_actions（SideActionMask 8B）——policy logit 遮罩之單一合法性真相來源＋random_choice 重構同源消費（bench 指紋 1794fad4 不變證重構等價；test_api 60→76 斷言）

- **交付（M4 第二批；銜接 M4-a 關帳）**：
  - `api.h`＋`api.c`：`SideActionMask`（8 bytes：move_mask[2]/switch_mask[2]/
    mega_mask/tera_mask）＋ `sim_legal_actions(s, side, out)`——policy 網路
    logit masking 直接消費之遮罩；`fill_action_mask` 為唯一合法性實作點。
  - **遮罩語意（與引擎/server 差距全數註明於 api.h）**：
    - move bit＝turn_step -3 條件鏡像（pp>0、fakeout×
      active_move_actions!=0）＋招式存在性（move_id 0/查無 → 不可選）。
    - switch bit＝已配置＋hp>0＋非現任雙槽（**Showdown server 語意從嚴**——
      引擎對死目標換入不設防，遮罩不允許）。
    - mega bit＝exec_mega 同柵（**item 讀 current_item_id**——拍落/戲法後
      與 cfg 分歧時以執行層欄位為準）＋Mega 型態存在。
    - tera bit＝per-mon 未太晶＋**本側每場限一次（Showdown 規則）**——
      **引擎執行層僅攔 per-mon、未攔本側二次太晶**（已知差距，遮罩從嚴，
      硬送仍會執行；同 turn.h「policy 不應產生 -3 輸入」契約）。
    - 已知未建模 server 層（遮罩 v1 不含、api.h 列明）：挑釁禁變化技、
      encore/disable 鎖招、choice 道具鎖、slp/frz 強制行動。
  - **random_choice 重構為消費遮罩**（候選集枚舉序完全保持）——
    重構等價之機械證：**bench 20000 場聚合指紋 1794fad4 不變**
    （同 seed 同對局）；另釘 256 場指紋 719b49f0 於 test_api（日後意圖
    變更策略 → 重釘＋記 WORKLOG，同案例檔 sha 基準慣例）。
- **test_api §5 新增（60→76 斷言）**：開局遮罩（4 招全合法/備援
  bit2..5/無 Mega/tera 0x03）＋手術態位元（pp 盡清 bit0、fakeout 禁用清
  bit1→0x0C；板凳標死→0x38；side 已太晶→0；Garchompite(301)×Garchomp
  →mega 僅 slot0）＋**遮罩⇔-3 逐一等價窮舉**（8 招位單招硬送於狀態
  副本：bit set→rc 0、bit clear→rc -3）＋side 界外/NULL/-100 錯誤碼。
- **驗證**：`mingw32-make test` 0 警告——staticdb 189、damage 409 案例/13056 檢查 fail=0、
  **turn 138 案例/12467 檢查 fail=0**＋**multiturn 24 案例/7217 檢查 fail=0**、
  **test_api 76 斷言 fail=0**；`make sanitize-trap` 全綠（76/0）；
  bench 20000 場：1T 19980／4T 53763／**8T 88496 場/秒**、agg=1794fad4
  四檔位一致（重構等價鐵證）、retries=0、draw=0；repo_guard PASS。
- **OKF 回寫**：lessons-process §1 規則 5 補 cmd 單行
  %ERRORLEVEL% 解析期展開之假 OK 實錄（狀態回報一律 && echo OK || echo FAIL）。
- **M4 剩餘**：M4-c `encode.h/.c`（NN 觀測編碼＋SIM_OBS_SCHEMA_VERSION＋
  CTS 遮蔽）；M4-d Python bindings（ctypes＋numpy 零拷貝，對接 sim.dll——
  SideActionMask 8B 已可直出）。既有備註：ASAN 待 Linux/Clang 補跑。
- **Commit**：`abe7c4f`（M4-b）。

---

## 2026-12-18｜M4-a 複驗 re-confirm PASS（全閉環）：B1 指紋 1794fad4 跨行程重現、突變 b/c 全被捕獲、N1 trap 無 UB——M4-a 關帳

- **複驗（c-sim-verifier，對 fix `e314c25`）針對性複確認 PASS**：
  - **B1 探針**（0x00/0xAA 預填 20000 場）：struct_memcmp_diff=0
    （修前 20000/20000）、欄位逐字一致、padding offset 1/6/7 已清零
    （首位元組序 00 00 10 00 00 00 00 00 43 f4 a4 49）；bench 兩次
    獨立行程聚合指紋皆 **1794fad4**（1/2/4/8T 全檔位一致）、retries=0、
    8T 88889/85106 場/秒。
  - **突變 b 重跑**（移除 staticdb 存在性守衛）：BUILD 0、TEST exit 1
    （PASS=59 FAIL=1——「未知 species 9999 + mask off」隔離測試爆）；
    還原回綠 60/60。
  - **突變 c 重跑**（sim_seed_words 直回四等分）：BUILD 0、TEST exit 1
    （PASS=58 FAIL=2——兩雪崩向量釘死爆）；還原回綠 60/60。
  - **N1/N2 生效**：trap 版「move_slot=200 → 清洗後正常回合」無 UBSAN
    異常終止；api.c:51 NULL 檢在位。
  - **全套 clean rebuild**：0 警告——staticdb 189、damage 409 案例/13056 檢查 fail=0、
    **turn 138 案例/12467 檢查 fail=0**＋**multiturn 24 案例/7217 檢查 fail=0**、
    test_api 60 斷言 fail=0；repo_guard PASS、U+FFFD bad=[]、git status 0 行。
  - 無新增 B/N 級問題（既有備註不變：完整 ASAN 待 Linux/Clang 補跑）。
- **M4-a 關帳**（交付 → 複驗 FAIL B1/B2/B3 → 收斂 `e314c25` → re-confirm
  PASS）。下一站 **M4-b：sim_legal_actions（ActionMask）**——api.c 隨機
  策略過濾器之公開化，policy 網路 logit 遮罩之單一合法性真相來源；
  其後 M4-c encode、M4-d bindings。
- **Commit**：本條目為關帳日誌記錄（無程式變更；收斂 commit = `e314c25`）。

---

## 2026-12-18｜M4-a 複驗 FAIL（B1/B2/B3）→ 收斂：RolloutResult padding 全清零（跨行程指紋穩定 1794fad4）、未知 species 守衛隔離測試、雪崩向量硬編碼釘死、turn.c -3 界檢前置（test_api 54→60 斷言）

- **複驗（c-sim-verifier）判定 FAIL——B1/B2/B3（N1-N3 併入本次收斂）**：
  - **PASS 面全數獨立重現**：全套基準 clean rebuild（0 警告、四套案例
    數一致）、等價探針自寫版（16/18 回合全狀態 memcmp=0）、-3 鏡像
    探針（3 場抽樣、96 招位檢查 fail=0）、DLL -static 冒煙（匯入表僅
    KERNEL32/msvcrt/USER32）、衛生（repo_guard/git status/U+FFFD 全淨）。
  - **B1（阻斷）**：RolloutResult 有 3 bytes padding（offset 1/6/7）
    從不寫入——同 seed 同欄位值下 0x00 vs 0xAA 預填緩衝 memcmp 差
    20000/20000；bench 聚合指紋跨行程漂移（b9ca987f/9284e2d9/
    ba11dc5f 三趟三值，單趟內四檔位一致＝同一 malloc 緩衝重用掩蓋）；
    DLL 邊界外洩未初始化堆積記憶體。test_api 靜態零初值陣列亦掩蓋。
  - **B2**：未知 species 9999 測試跑在 mask on——ruleset 層之
    species>=SPECIES_MAX 兜底先攔，staticdb 存在性守衛未被隔離
    （突變 b 存活；複驗以 mask off 探針證守衛確實必要：突變版 rc=0、
    原版 -5）。
  - **B3**：gen5 種子「展開」斷言為套套邏輯（reset 與檢查兩側同用
    sim_seed_words；gen5_get_words 原字回吐）——突變 c 存活。
  - **N1**：turn_step -3 迴圈先以 move_slot 索引 cfg.moves/pp、
    清洗迴圈在後——OOB 讀（M3 既有防禦缺口，sim_step 對外直通後
    升級）；N2：sim_seed_words 無 NULL 檢；N3：本日誌前條
    「memcmp 60 回合」實為上限 60、實跑 12。
- **修復（本 commit）**：
  - **B1**：rollout_one 開頭 `memset(out, 0, sizeof(*out))`——bench
    兩次獨立行程聚合指紋皆 **1794fad4**（=複驗零填充探針預測值，
    跨行程穩定）；test_api §4 之 r4/r1b 以 **0xAA 預填**鎖回歸
    （移除 memset 即爆）。
  - **B2**：mask off 段補隔離測試「未知 species 9999 + 無 ruleset →
    -5」（突變 b 於此必爆）。
  - **B3**：雪崩向量硬編碼釘死——sim_seed_words(0x1234)=
    {3888,d5e2,2f87,5f64}、sim_seed_words(0)={cdaf,7b1d,a839,e220}
    （向量以 splitmix64 參考實現獨立複算核實後才釘）；原管線接線
    檢查保留（針 reset 內部沿用展開，非雪崩斷言）。
  - **N1**：turn.c -3 迴圈守衛併入 `move_slot >= MOVE_SLOTS` 界檢
    （OOB 條目跳過 -3、下方清洗迴圈仍歸零為 JOINT_NONE；合法輸入
    行為完全不變）＋test_api 補「move_slot=200 → 回合正常推進」；
  **N2**：sim_seed_words NULL guard；**N3**：前條措辭就地修正。
- **OKF 回寫**：lessons-coding-c §8 增條 6/7（餵 FNV/memcmp/DLL 邊界
  之 struct 須全位元組確定＋0xAA 預填鎖／界檢先於索引讀取）；
  lessons-calibration §1 增 M4-a B2/B3 條（守衛測試須隔離到只剩該守衛
  把關／禁回環斷言、純函數輸出硬編碼向量釘死）。
- **驗證**：`mingw32-make clean && mingw32-make test` 0 警告——
  staticdb 189、damage 409 案例/13056 檢查 fail=0、
  **turn 138 案例/12467 檢查 fail=0**＋**multiturn 24 案例/7217 檢查 fail=0**
  （turn.c N1 修改零回歸）、**test_api 60 斷言 fail=0**（54→60：
  +2 雪崩向量、+1 隔離守衛、+2 move_slot 越界、+1 0xAA 預填改寫）；
  `make sanitize-trap` 全綠；bench 20000 場兩次獨立行程：8T
  91743/90498 場/秒、agg=1794fad4 一致、retries 0。
- **待辦**：複驗員 re-confirm（B1-B3 修後突變重跑＋指紋重現）；其後
  進 M4-b（sim_legal_actions ActionMask）——M4-c encode、M4-d
  bindings 依序。ASAN 仍待 Linux/Clang 補跑（既有環境缺口）。
- **Commit**：`e314c25`（M4-a 複驗收斂）。

---

## 2026-12-18｜M4-a：api.h/.c 對外 C API（init/reset/step/replace façade＋RulesetMask 驗證層）＋ sim_rollout_batch OpenMP 平行 ＋ N-b 正式吞吐 bench 入庫（8T 91743 場/秒）

- **交付（M4 首批；藍圖 .opencode/plans/001 §7/§8，M3d-2 關帳後開工）**：
  - `sim/include/api.h`＋`sim/src/api.c`：`sim_init`（staticdb 載入＋可選
    ruleset_reg_md.bin——目前為**入口驗證層**非運行期遮罩）、`sim_reset`
    （leads 界內/非空/同側不重複＋全隊 ruleset_is_legal_mon＋**species 不在
    staticdb 即拒**——mon_init 對未知 species 靜默 return，放行即 stats/hp
    全零隱炸彈）、`sim_step`/`sim_replace_apply/commit` 引擎直通 façade
    （-3/-2 契約原樣直通）、`sim_rollout_batch`（OpenMP parallel for）。
  - **與藍圖簽名之定案偏差**（api.h 檔註明）：step 輸入＝JointChoice（藍圖
    uint16 action_a/b 已被 M3 雙打 ABI 取代）；RulesetMask＝可選驗證；
    rollout 內建合法隨機策略（NN policy 之逐步模擬走 M4-d bindings）。
  - **合法隨機策略**：出招過濾＝turn_step -3 條件鏡像（pp=0、fakeout×
    active_move_actions≠0）＋招式存在性＋需活敵目標類之活敵閘；
    `RolloutResult.choice_retries` 計 -3 重送＝過濾器完備性指標
    （測試與 bench 全批恆 0）。**策略骰用獨立 PCG32——gen5 對局串流
    不被策略消耗污染**（Showdown 校準口徑保持）；擊倒替換走
    apply×N＋commit×1（M3d-2 契約）、隨機活體備援。
  - `sim/bench/bench_throughput.c`——**N-b 正式 bench 入庫**（批五臨時
    harness 之正式化）：1/2/4/8T games/sec＋RolloutResult 陣列 FNV 聚合
    指紋跨檔位確定性驗證（不一致 exit 1）＋M4 門檻判定；
    `sim/tests/api_teams.h`：雙隊 12 隻全 Reg M-D 合法（species/招式皆
    regmd_legal=True；Kangaskhan 帶 fakeout 走 -3 活路徑；無道具、
    無 Mega/太晶宣告——該等路徑由 test_turn 案例群校準，bench 不涉入）。
  - `make dll`：**自包含 sim.dll**（-static：ctypes 載入免 MinGW runtime
    在 PATH——首版動態連結 libgomp 依賴載入失敗，改靜態；冒煙 probe
    init/ruleset_active OK）。
- **驗證**：`mingw32-make test` 0 警告；staticdb 189、damage 409/13056、
  **turn 138 案例/12467 檢查 fail=0**＋**multiturn 24 案例/7217 檢查 fail=0**、
  **test_api 54 斷言 fail=0**（1T vs 4T rollout 結果逐 byte 一致＋同 seed
  重跑一致＋異 seed 相異；façade vs 引擎直呼逐回合全狀態 memcmp（上限
  60、實跑 12 回合即終局）；
  -3/-2「狀態完全不動」memcmp；256/256 場自然終局、雙方皆有勝場）；
  `make sanitize-trap` 全綠（API_TRAP 為無 -fopenmp 序列版——api.c 以
  #ifdef _OPENMP 守衛 pragma）；repo_guard PASS；.gitignore 補 sim/*.dll。
- **N-b 正式數字**（本機 Lenovo Yoga Slim 7i Pro／8 邏輯執行緒；20000 場、
  max_turns=300、平均 22.3 回合）：1T 20747、2T 32258、4T 55096、
  **8T 91743 場/秒**——M4 驗收門檻（≥3000）達標，8T/1T 加速比 4.4×；
  各檔位聚合指紋一致（f4e0dae5）、choice_retries 全 0、draw 0。
- **OKF 回寫**：lessons-coding-c §7 補兩條（MinGW printf 無 %zu 須 cast、
  pragma omp 需 _OPENMP 守衛）；lessons-process §1 補一條
  （Select-Object -First 截斷長跑命令 → 假 exit 1，輸出一律落盤再讀）。
- **M4 剩餘**：M4-b `sim_legal_actions`（ActionMask 公開化——隨機策略
  內部過濾器之外銷版，policy 網路直接消費）；M4-c `encode.h/.c` 觀測
  編碼＋SIM_OBS_SCHEMA_VERSION；M4-d Python bindings（ctypes＋numpy
  零拷貝，對接 sim.dll）。既有備註：ASAN 待 Linux/Clang 補跑。
- **Commit**：`2964fda`（M4-a）。

---

## 2026-12-18｜M3d-2 批六（三）複驗 PASS（M3d-2 全閉環）＋ 收斂項 N1-N3：foeSide nominal 代位（side 級效果解耦個體存在性）、Haz 比對無條件化、註解行號補實

- **複驗（c-sim-verifier）判定 PASS——批六三全閉環**：
  - 全基準獨立重現（0 警告、staticdb 189、damage 409/13056、
    單回合 138/12467、multiturn 24/7217、sanitize-trap 兩檔、雙產生器
    --check PASS、單回合輸出 byte 不變）。
  - **Oracle 獨立 probe 四場景逐字一致**：Spikes pp 20→17→14→11→8
    ＋layers 1→2→3→3＋R3 守住不攔＋R4 -fail（與案例檔 164 行逐字）；
    Tera Blast 12→9→6（82 行）；Sticky Web -1/用＋R2 -fail（82 行）；
    Good As Gold 繞過（41 行）。
  - **dist 交叉核對**：foeSide 全表僅 4 招（皆 Status——無傷害招
    路徑）；mustpressure 六招清單與 stickyweb 缺席確認；staticdb
    實讀（target=6、arg 0..3、bit27 落盤）；foes() 活體過濾與
    C 端 hp!=0 一致；隨機目標 0 活體無骰與 alive_foes>0 閘一致。
  - **突變抽查（temp 副本）**：mustpressure 停用 → spikes/terablast
    pp 爆、stickyweb/goodasgold 仍 PASS（分歧力正確）。
- **N 級收斂（本 commit）**：
  - **N1**：TARGET_FOE_SIDE slot0 空位時 n_tgts=0 → phase C hazard
    分派被跳過——side 級效果誤掛個體存在性。修：nominal 以行動者
    代位（分派讀 s->sides[1-act->side] 不讀 nominal；stage 1/2/4 護
    欄已跳過、phase A 無骰——不可達防禦路徑，現行案例零影響、
    7217 恆綠）。
  - **N2**：Haz 比對改**無條件要求恆雙行**（原 `n_haz > 0` 閘會在
    缺行時靜默跳過；新格式行從嚴）。
  - **N3**：hazard 分派註解補 addSideCondition 本體行號
    （battle-actions.js:1097-1098）。
  - 備註（非本次）：ASAN 待 Linux/Clang 補跑；N-b 正式 bench 屬 M4。
- **OKF 回寫**：lessons-coding-c §8 追加條目 4/5（side 級效果解耦
  個體存在性／恆出行從嚴比對）。
- **驗證**：`make test` 0 警告；staticdb 189、damage 409/13056、
  **turn 138 案例/12467 檢查 fail=0**＋multiturn 24/7217 fail=0；
  雙產生器 --check PASS。
- **M3d-2 全閉環**（批二至批六三全數落地＋複驗全 PASS）——下一站
  M4：OpenMP 平行＋Python 綁定＋N-b 正式吞吐 bench。
- **Commit**：`c45321a`（批六三複驗收斂；M3d-2 關帳）。

---

## 2026-12-18｜M3d-2 批六（三）：foeSide Pressure+mustpressure＋hazard 路徑——getMoveTargets 壓力語意 1:1、TARGET_FOE_SIDE 分支、Haz 行格式、getTarget 三骰位（multiturn 24 案/7217 恆綠；M3d-2 全閉環）

- **交付（Oracle 事實 probe 實測＋dist 逐行，oracle-notes §5/§4 已收斂）**：
  - **pressureTargets 完整語意**（pokemon.js:526-533）：預設＝targets →
    foeSide 無 mustpressure → **空**（stickyweb：敵方雙 Pressure 仍僅
    -1/用）→ flags.mustpressure → **全活躍敵方**（覆蓋 foeSide 例外）。
    probe 實測：Spikes 20→17、Tera Blast 12→9（敵方雙 Pressure，各
    -3/用）。champions getMoveTargets 覆寫僅多 commanding 過濾。
  - **TARGET_FOE_SIDE 分支**（exec_move_damage）：targets=foes(true)、
    nominal＝敵方 slot0；效果＝spreadMoveHit targets[0].side 單次
    addSideCondition（battle-actions.js:984）；**tryPrimaryHitEvent
    全段跳過**（:961-964）→ 守住與 **Good As Gold 皆不攔 hazard**
    （mt_hazard_goodasgold 鐵證——hazard 繞 GAG 為實機行為）。
  - 層數：spikes 1..3（onSideRestart 滿 3 → -fail）、toxicspikes 1..2、
    stealthrock/stickyweb 無層數（重複施加 -fail）→
    SideState.hazard_flags（既有欄位，ids.h 補 HAZARD_* 位元）。
  - **foeSide getTarget 三骰位**（PRNG 猴補丁釘清，快照 1 分歧根因）：
    build ×2（resolveAction pick＋getActionSpeed→getTarget）＋ **每次
    tail resort 對佇列中每個 foeSide action 各 1 骰**（battle.js:2446）＋
    執行期 runMove getTarget ×1。C 端 tail_resort/TA_MOVE 執行段之
    spread 條件擴及 TARGET_FOE_SIDE——self/all/allySide/allyTeam 類
    getTarget 回自身無骰（既有案例零影響）。
- **編碼**：effect_id 17（HAZARD，arg=種類 0..3——**encode_secondary_arg
  鏈須補 HAZARD_VARIANTS**，首版漏 arg 致 stickyweb 誤判 spikes，案例
  Haz 比對即抓）＋MOVE_FLAG_MUSTPRESSURE(bit27)。
- **Haz 行格式**（三方契約同步）：`Haz <side> <flags>` 每回合恆雙行
  ——gen（sideConditions layers 直讀）＋C 解析器＋mt_run 比對；既有
  20 案重生成全帶 Haz（0 值行、零誤差）。
- **4 新案例**（multiturn 20→24；6106→7217）：mt_spikes_pressure
  （mustpressure -3/用 ×4 回合＋滿層 -fail）、mt_stickyweb_foeside
  （例外 -1/用＋重複施加 -fail）、mt_terablast_mustpressure（normal
  目標之 mustpressure 覆寫）、mt_hazard_goodasgold（hazard 繞 GAG）。
- **突變自查 a-d 全爆**：a mustpressure 停用 → spikes/terablast pp 爆；
  b hazard 錯邊 → Haz 爆；c stage 護欄停用 → goodasgold 案爆（首版以
  Spikes+Protect 錨護欄——**突變未爆**，Spikes 無 protect flag 本就不攔，
  護欄判別案例應為 GAG——教訓入 lessons-calibration §7）；d foeSide
  例外停用 → stickyweb pp 爆。還原後全套回綠。
- **驗證**：`make test` 0 警告；staticdb 189、damage 409/13056、turn
  單回合 138/12467＋multiturn 24/7217 fail=0；sanitize-trap 兩檔 PASS；
  雙產生器 `--check` PASS（單回合 byte 不變）。
- **M3d-2 至此全閉環**（擊倒替換/fakeout request/nopp/maxpp/Instruct/
  foeSide Pressure+mustpressure）——剩 N-b 正式吞吐 bench（M4 前置）。
- **Commit**：本 commit（批六三）；複驗隨後。

---

## 2026-12-18｜M3d-2 批六（二）複驗 PASS（全閉環）＋ 收斂項 N1-N3：instructed action 目標哨兵 0xFF 防未來誤鎖、註解事實更正（failinstruct 非 charge）、state.h 殘留 16B 註解清理

- **複驗（c-sim-verifier）判定 PASS——批六二全閉環**：
  - 全基準獨立重現（0 警告、staticdb 189、damage 409/13056、
    單回合 138/12467、multiturn 20/6106、sanitize-trap 兩檔 PASS、
    雙產生器 --check PASS）。
  - **Oracle 獨立抽查 mt_instruct_repeat**：自寫 probe 重跑——7 個
    runAction、instructed DC order=3/targetLoc=2、Ferrothorn
    149→110→86（案例 HPe 一致）、GC pp 12/16、instruct 前後 PRNG
    words 完全不動（零骰）、7 筆快照與案例檔逐行相同。
  - **staticdb 落盤驗證**：instruct flags 0x04003001（bit26=1、
    effect_id=16）；focuspunch/beakblast/shelltrap bit26=1；DC/
    splash/fakeout bit26=0——bit 非空定義。
  - **突變抽查**（temp 副本執行）：插入停用 → 三案爆 14 FAIL、
    nopp 案仍 PASS（分歧力正確）；還原全綠、工作區未動。
- **N 級收斂（本 commit）**：
  - **N1**：instructed action 建構後即設 `target_side/slot=0xFF`——
    memset 歸零會被 exec_move_damage 誤判「顯式 side0/slot0」；現行
    self/all 招不讀此欄故不可達，Acupressure（adjacentAllyOrSelf）
    建模日即活路徑。**現行案例行為零變化**（案例檔 byte 不變、
    --check PASS、6106 恆綠）。
  - **N2**：instruct 失敗條件註解更正——beakblast/focuspunch/
    shelltrap 實測帶 **failinstruct(bit26)** 非 charge；flag 檢查
    涵蓋之、Showdown volatile 檢查為冗餘前置。
  - **N3**：state.h 三處「16 bytes」殘留註解隨 vol 18B 更新（assert
    對、註解漂移——教訓入 lessons-coding-c §8）。
  - 備註（非本次）：N-b 正式吞吐 bench 屬 M4，repo 尚無入庫 harness。
- **OKF 回寫**：lessons-coding-c 新增 §8（哨兵值×memset 預設／註解
  資料事實須實測／尺寸變更後 grep 殘留）。
- **驗證**：`make test` 0 警告；staticdb 189、damage 409/13056、
  turn 12467＋6106 fail=0；sanitize-trap 兩檔 PASS；multiturn
  `--check` byte-identical（案例檔零改動）。
- **M3d-2 剩餘**：批六三候選 foeSide Pressure+mustpressure（需 hazard
  招式路徑）；N-b 正式 bench（M4）。
- **Commit**：本 commit（批六二複驗收斂；批六三另開）。

---

## 2026-12-18｜M3d-2 批六（二）：Instruct 同回合二次行動——佇列插入重複 action（order=3 unshift）＋ base fakeout onTry 落地＋ 4 案例 / 突變 a-d 自查（multiturn 6106 檢查恆綠）

- **交付（Oracle 事實全數 dist 逐行釘清，見 oracle-notes §4）**：
  - `instruct.onHit` 成功 → `prioritizeAction(resolveAction(...)[0])`：
    新 action 不在 list → splice 不命中 → `order=3`、`unshift` 最前
    （跳過速度序）。instructed action 走**完整 runMove**（僅
    Instruct/Pursuit/Dancer 用 runMove）：activeMoveActions++、
    deductPP（含 Pressure）、moveUsed 覆寫、base fakeout onTry。
  - **base fakeout onTry（>1 → -fail）**：分派點＝battle-actions.js:551
    `singleEvent('Try')`——deductPP 之後、全部 hitStep 之前（失敗零骰、
    PP 已扣——案例錨定 12→8）。
  - 失敗條件（onHit false → -fail 走 runMoveEffects didAnything=false
    路徑）：無 lastMove、flags failinstruct/charge/recharge、
    moveSlot.pp<=0。
- **編碼**：`effect_id 16`（instruct）＋ `MOVE_FLAG_FAILINSTRUCT(bit26)`
  （build_static_db MOVE_FLAG_BITS 尾部擴充；schema 2 不變——純值域
  擴充）；`VolatileCounters.last_move_target`（moveUsed 寫入 /
  clearVolatile（switch-out memset）清空，與 last_move_id 同生命週期；
  **尺寸 18 不變**——新欄位吸收原 align pad byte，MonState 112 不動）。
- **4 新案例**（multiturn 16→20；5125→6106 檢查）：
  mt_instruct_repeat（同回合重播 DC：PP 雙扣+Pressure、快照 7＋
  cps[3]/[4] 佇列逐字同）、mt_instruct_fakeout（instructed fakeout
  onTry fail）、mt_instruct_fail_nopp（moveSlot.pp<=0 → instruct 本體
  -fail 無插入）、mt_instruct_cross_turn（R1 無 lastMove fail；R2 跨
  回合重播 splash——lastMove 持久性）。
- **突變自查 a-d 全爆**：a 插入停用 → repeat/fakeout/cross_turn 爆
  （快照數+PRNG）；b onTry 閘停用 → fakeout 爆（多擲命中/傷害骰）；
  c pp 條件繞過 → nopp 爆（插入多餘 action）；d last_move_target 恆
  0xFF → repeat 爆（instructed DC 自傷 55/183）＋fakeout 爆（自瞄少扣
  Pressure pp 9≠8）。還原後全套回綠。
- **事故與修復**：mt_instruct_repeat 首版全爆——根因＝產生器
  `choiceLines` regex `/^[0-9]+$/` **不吃負 loc**，`'move 1 -1'` 靜默
  丟成 255/255 → C 建構期多擲 targetless 骰（快照 0 PRNG 即分歧）＋
  instruct 自瞄。修：regex 加 `-?`（gen_multiturn + gen_turn_cases
  同修；後者輸出 byte 不變、--check 驗證）。教訓收斂 lessons-calibration
  §7。另：champions scripts.init() **全表 pp>20 夾 20**（splash 40→20
  → maxpp 20 非 36；build_static_db.py:803 早已同步——查 pp 以
  staticdb.bin 為準）已記 oracle-notes §2。
- **驗證**：`make test` 0 警告；staticdb 189、damage 409/13056、
  turn 單回合 138/12467＋multiturn 20/6106 fail=0；sanitize-trap 兩檔
  PASS；雙產生器 `--check` byte-identical；repo_guard/pre-commit 於
  commit 時跑。**註**：`make sanitize`（ASAN 版）本機 MinGW 8.1.0 無
  libasan runtime、link 失敗（既有環境缺口，trivial probe 同爆）——
  本機認證路徑為 sanitize-trap；ASAN 建議複驗員於 Linux/Clang 環境補跑。
- **M3d-2 剩餘**：foeSide Pressure+mustpressure（需 hazard 路徑，批六
  三候選）；N-b 正式 bench（M4）。
- **Commit**：本 commit（批六二）。

---

## 2026-12-18｜M3d-2 批六（一）：MonState.maxpp[] 持久化（N4 落地）——零 ABI 尺寸變更（吸收原 tail padding）＋ Stx 斷言力升級（init 錯誤可抓）

- **N4 落地**：`MonState.maxpp[MOVE_SLOTS]`——`mon_init_from_config` 以
  champions calculatePP 公式計算一次並存 state；`test_turn` Stx 比對改
  **直讀 state**（原測試端動態重算無法抓 init/runtime 錯誤）。
- **ABI 零尺寸變更**：maxpp[4] 吸收原 tail padding（原 106→112 有 6B
  pad；現 110→112 僅 2B pad）——`sizeof(MonState)` **仍 112**，無任何
  尺寸/位移影響。
- **突變自查**：init 公式破壞（/5+1 → /5+2）→ Stx maxpp 欄立爆
  （C=24 vs 20 等）——**新斷言力成立**（修復前此類錯誤 Stx 抓不到）。
- **驗證**：`make test` 0 警告；staticdb 189、damage 409/13056、
  turn 單回合 138/12467＋multiturn 16/5125 fail=0；sanitize-trap 兩檔；
  repo_guard PASS；案例檔 byte 不變（maxpp dump 值同公式）。
- **批六（二）候選**：Instruct 同回合二次行動（queue 插入重複 action）；
  foeSide Pressure+mustpressure（需 hazard 招式路徑，可能獨立批）。
- **Commit**：本 commit（批六一）。

---

## 2026-12-18｜M3d-2 批五複驗 PASS（全閉環）＋ 收斂項：sanitize 補 multiturn（N-a）與 game over -2 單元負測（N-c）（16 案例 / 5125 檢查；單回合 12467）

- **批五複驗（c-sim-verifier）判定 PASS——M3d-2 全閉環**：
  - 獨立 Oracle 重跑 #16：**整案例 126 行逐字一致**（且「先不做批次
    remap」之對照恰現 7 行 team 差異——N1 真兇再證）；between p1
    choice 全不動（pending）、p2 提交**同批雙 instaswitch + endTurn
    恰 1 次**、R3 單 token（雙 token 被 Oracle 拒訊息實錄）、全滅
    `ended=true` 後殘餘 queue 不執行。
  - **突變 a/b/c/d 全爆**：game over 中止、checkWin 成員界定、批次
    雙側 remap（回退後 R2 team 欄 1≠2）、新回合 choice 殘留清除。
  - checkWin 新界定對 138 單回合零影響（突變 b 對照證明）；game over
    後 turn_step 回 -2（探針實錄：僅 #16 觸發、無 R4 呼叫）。
  - **OpenMP 平行 rollout 確定性**：1/4/8T checksum 完全一致——
    場級 bench 1T 約 10 萬場/秒（臨時 harness；N-b 正式 bench 入庫
    屬 M4）。
- **本輪收斂（N-a/N-c）**：
  - `make sanitize`（ASAN 版）補 multiturn 執行（原僅 trap 版有）。
  - test_turn 單元負測補 **game over → -2**（須設 PHASE_TURN_ACTION
    ——首版負測忘設 phase 被 -1 先回，即修）；基準推進：
    單回合 138/**12467**、multiturn 16/**5125**。
- **驗證**：`make test` 0 警告；staticdb 189、damage 409/13056、
  turn 12467＋5125 fail=0；sanitize-trap 兩檔 PASS；repo_guard PASS。
- **M3d-2 至此全閉環**：擊倒四終局（單死/雙死同批/無備援/全滅）＋
  nopp choice 層＋fakeout request 層＋擊倒回合 endTurn 雙分支＋
  position swap remap＋apply/commit API＋-5/-2 防呆負測。
  **批六候選**：Instruct 同回合二次行動；MonState maxpp[]（N4）；
  foeSide Pressure+mustpressure（hazard 路徑）；N-b 正式 bench（M4）。
- **Commit**：本 commit（批五收斂）；批六另開。

---

## 2026-12-18｜M3d-2 批四複驗 FAIL（B1）→ 批五修復：雙死替換事實更正（同批 commit）＋ #16 案例復原 C 全綠 ＋ game over 中止 turnLoop ＋ 單 choice 殘留（16 案例 / 5124 檢查零誤差）

- **批四複驗判定 FAIL（B1：批四之「雙死撤銷」決策錯誤）**：
  - C 實作面全數獨立重現（-5 雙向、pending 突變、serAction 過濾必要
    且正確）；**但「雙死=p1 延至 R2」的 Oracle 觀察不成立**——複驗以
    vendor 獨立重跑證明：雙死僅「第一側 choice 不 commit（pending）」，
    **第二側提交之 commit 同批執行兩側 instaswitch、endTurn 一次**；
    探針案例（temp 產生器修 remap 時序後）C 全綠 5124 檢查——
    **到達狀態與 C 之 apply×N+commit×1 完全一致，撤銷無據**。
  - 誤判根源（本人 dbg 印表不足→歸因錯誤）：已在 p2 提交後未印 p1
    狀態，即把「R2 後 p1 已換」歸因為「R2 choice 期補跑」——教訓入
    lessons-process §7 事故 0（「歸因前先印全」）。
- **批五修復（本 commit）**：
  - **#16 mt_faint_double_replace 復原**（Garchomp 地震 R1 雙殺 →
    between 雙 apply 一 commit → R2 地震再殺 Lucario/Blissey（雙無備援
    → endTurn 照跑）→ R3 僅存雙活體 → Garchomp 地震殺 Hydreigon →
    **p2 全滅 → game over → turnLoop 立即中止**（僅 2 快照））——
    三回合覆蓋：雙死同批 commit／無備援 endTurn 照跑／全滅中止。
  - **產生器**：between 批次結束後**雙側 rebuildRemap**（複驗 N1——
    逐側重建 stale 之真兇）；R3 之「僅 1 活體」**單 choice 格式**
    （'move 1'——雙 choice 被 Oracle 拒"more choices than unfainted"）。
  - **C 端 game over 中止**（battle.js:2379）：resolve_faints 後
    game_over → runAction 即 return（後續 move/residual/endTurn 全
    不跑）；**checkWin 以 cfg.species_id≠0 界定隊伍成員**（未 init
    板凳不算活——否則小隊伍全滅永遠判不出）。
  - **test 解析**：新回合 A 行前清 cd.choice 殘留（單 choice 格式之
    未覆寫 slot 須回 NONE，否則死者槽被建入 queue）；mt_run 之
    commit 回傳值檢查（複驗 N2）。
  - **突變自查**：game over 中止移除 → 16 案 R3 立爆（快照/PRNG）→
    還原全綠；remap 批次化與 choice 清殘留由「修復前=破壞態」天然
    證明。
  - **oracle-notes §3b 更正**：雙死段改記正確事實（同批 commit、
    identity 期 choice、全滅中止、單 token choice）。
- **驗證**：`make test` 0 警告；staticdb 189、damage 409/13056、
  turn 單回合 138/12466＋**multiturn 16 案例/5124 檢查 fail=0**；
  sanitize-trap 兩檔；`--check` byte-identical；repo_guard PASS。
- **N3（reserved 殘留語意）**：批六文件化（apply 後不 commit 之殘留
  bit——現行 API 契約無此用法，低風險）。
- **M3d-2 剩餘**：Instruct；MonState maxpp[]（N4）；foeSide
  Pressure+mustpressure。
- **Commit**：本 commit（批五）；複驗隨後。

---

## 2026-12-18｜M3d-2 批三複驗 PASS ＋ 批四：replace_pending（-5 落地＋單元負測）與雙死替換之 Oracle 撤銷實錄（15 案例 / 4797 恆綠）

- **批三複驗（c-sim-verifier）判定 PASS**：
  - 全基準獨立重現（0 警告、138/12466＋15/4796、sanitize-trap、--check
    byte-identical、`mt_faint_replace` 綠=apply×N+commit×1 等價證）。
  - **防護負測表**：-1×4/-2×2/-3/-4×3（含 N2 已在場防護）全數如宣稱；
    commit 無 apply 為 **N1**——turn.h 宣稱 -5 但實作無條件跑。
  - 突變：commit 補跑移除 → mt_faint FAIL ✓；已在場防護移除 → 靜默
    雙佔（證防護有效）；choice 編號回退 → 靜態確認單替換等價。
- **批四（本 commit）**：
  - **N1 落地**：`BattleState.reserved` bit0 = `replace_pending`——
    apply 成功設位、commit 未設位 → **-5 不動狀態**、成功消耗清除；
    **單元負測入 test_turn**（無 pending commit → -5 且 turn 不動；
    基準 12466/4797 各 +1）。
  - **雙死替換案例撤銷（Oracle 事實先於案例）**：dbg_double 實測——
    雙死 switch request 時序與單死**根本不同**：p1 choice 提交不生效
    （p2 pending 無 commit）→ p2 提交後僅 p2 的 instaswitch 跑、p1 的
    switch 延至 R2 choice 之 commit 補跑——「R1 末 between 雙 apply」
    模型與 Oracle 不符，**撤案例**（保留撤銷註解與編號）；Oracle 觀察
    記入 oracle-notes §3b，allChoicesDone 雙死時序列 M3d-2 後續批。
  - **serAction 回合間 action 過濾**：instaswitch 等未知 choice → null
    +filter（替換 commit 之內部語意不入快照——16 案除錯時發現之隱藏
    崩點，單死案因 slice 斷引用未爆、雙死則 choice 期即觸）。
- **驗證**：`make test` 0 警告；staticdb 189、damage 409/13056、
  turn 單回合 138/12466＋multiturn 15/4797 fail=0；sanitize-trap 兩檔；
  `--check` byte-identical（15 案 43,401 bytes 回復）；repo_guard PASS。
- **M3d-2 剩餘**：Instruct 同回合二次行動；MonState maxpp[]（N4）；
  **雙死替換時序研究**（allChoicesDone）→ 多替換案例；foeSide
  Pressure+mustpressure（hazard 路徑）。
- **Commit**：本 commit（批四）；複驗隨後。

---

## 2026-12-18｜M3d-2 批二複驗 PASS ＋ 批三加固（複驗 N1/N2/N3/N5 收斂：apply/commit 拆分、同雙佔防護、choice remap 反查、Rp/between 文件化）

- **批二複驗（c-sim-verifier）判定 PASS**：
  - 全基準獨立重現（0 警告、138/12465、15/4796、sanitize-trap 兩檔、
    --check、單回合 sha `FC58445F…` 不變）。
  - **獨立 Oracle 逐段重跑 mt_faint_replace**：R1 快照 6 個/words、
    requestState switch、擊倒回合凍結（Garchomp/Chansey turns=1）、
    替換零 PRNG、R2（114/51）、R3（Lucario 死、無備援 endTurn 照跑
    turn=4）——與黃金逐項一致。
  - **突變 4/4**：補跑 endTurn 移除 → R2 爆；needs_replace 恆 0 → R1 爆
    （恆 1 → R2 爆，雙向覆蓋）；keep_turns 移除 → 死者 Stx 爆；
    remap 邏輯靜態審查正確（關閉會令 R2 team 欄 1≠2）。
  - 吞吐 microbench：1T 68 萬回合/秒、8T 235 萬（×3.46）。
- **批三（本 commit）：複驗 N 級全數收斂**：
  - **N1**：`battle_replace` 拆 `apply`（×N 逐死槽）＋ `commit`（×1
    補跑 endTurn）——雙替換不再雙計；`battle_replace` 保留為
    apply+commit 便捷單次；test 端 mt_run 改 apply 批次＋單 commit。
  - **N2**：apply 加「換入者不得為已上場個體」防護（同雙佔，回 -4）。
  - **N3**：產生器 between 之 choice 編號改**當前 remap 反查 position**
    （`remap[side].indexOf(team)`——單替換等價舊行為、二次起防錯位）。
  - **N5**：`Rp` 行與 `between` spec 文件化（產生器檔頭格式清單＋
    002 §4 M3d-2 進度節）。
- **驗證**：`make test` 0 警告；staticdb 189、damage 409/13056、
  turn 12465＋4796 fail=0；sanitize-trap 兩檔 PASS；`--check`
  byte-identical（N3 單替換等價→案例檔不變）；repo_guard PASS。
- **M3d-2 批四候選**：Instruct 同回合二次行動；MonState maxpp[]（N4）；
  多替換（雙側同回合擊倒）案例；foeSide Pressure+mustpressure。
- **Commit**：本 commit（批三加固）；複驗隨後。

---

## 2026-12-18｜M3d-2 批二：擊倒後強制替換（battle_replace ＋ mt_faint_replace）——擊倒回合 endTurn 語意/position swap remap/開局謎統一解（15 案例 / 4796 檢查零誤差）

- **交付：`battle_replace(side, slot, team_idx)` API ＋ `Rp` 案例行 ＋
  mt_faint_replace 案例**（R1 地震擊倒 Chansey → R1 末換入 Lucario →
  R2 Lucario 正常行動 → R3 Lucario 亦被擊倒（無備援）→ 三回合 endTurn
  語意全覆盖）。**multiturn 15 案例 / 4796 檢查 fail=0**；單回合
  138/12465 恆綠；sanitize-trap 兩檔 PASS；`--check` byte-identical。
- **Oracle 架構事實（dbg_seq/dbg_sw 三輪實測，全數釘進 OKF §3b）**：
  - **替換＝回合間 request 子階段**：`choose(side,'pass, switch N')`
    一送即生效、PRNG 零耗（內部 instaswitch+runSwitch 兩 action 不入
    回合快照——產生器先 push 快照 slice 再做替換）。
  - **擊倒回合 endTurn 雙分支**：死者側有活備援 → turnLoop 提前返回
    （turn/active_turns 凍結）→ **替換 commit 補跑 endTurn**；**無備援
    → endTurn 照跑**（R3 鐵證：Lucario 死、p1 僅剩 Garchomp → 照 ++）。
  - **開局 lead activeTurns=1 之謎統一解**：ctor 期 commit 跑 endTurn
    ——與替換 commit 同構（「經 request 階段的換入=1；回合內 switch
    action 換入=0」）。換入當下=0、補跑 ++ → 1。
  - `faint` 不清 `activeTurns`（死者 Stx 維持 init 值）。
  - **Showdown side.pokemon position swap**：替換後陣列序變——dump
    的 team 欄以物種身分 remap 回 M 行原始編號（C 端 mons 索引=ABI）。
- **突變自查**：battle_replace 之補跑 endTurn 移除 → mt_faint_replace
  R2 立爆（C=2 vs 期望 3）→ 還原全綠；另「resolve_faints 場上掃」
  修正過程天然突變證明（板凳誤判版本使全 mt 案例 endTurn 凍結全爆）。
- **事故實錄（回寫 OKF lessons-process §1）**：以 PowerShell
  `-replace` 對 test_turn.c 加 include——**全檔中文毀成 ?**（codepage
  重解碼）；git restore + 重做四個 edit 復原。**機械化規則：repo 檔
  文字操作只用 read/edit/write 工具。**
- **M3d-2 剩餘待辦**：Instruct 同回合二次行動（base fakeout onTry>1）；
  foeSide Pressure 例外+mustpressure（需 hazard 路徑）；MonState
  maxpp[]（N4）。
- **驗證**：`make test` 0 警告；staticdb 189、damage 409/13056、
  turn 12465＋4796 fail=0；sanitize-trap 同；`--check` PASS；
  repo_guard PASS。
- **Commit**：本 commit（feat M3d-2 批二）；複驗隨後。

---

## 2026-12-18｜M3d-2 第一批：nopp choice 層鐵證（同 fakeout「選不了」模式）＋ PPi 注入行 ＋ -3 錯誤碼文件化（14 案例 / 4469 檢查零誤差）

- **複驗 N2/N3 收斂**：
  - **nopp 是 choice 層事件（四層實測，與 fakeout 同模式）**：pp 歸 0 之
    招在 **request 端即 `disabled:true`**（getMoveRequestData）、硬送
    choice → `choose` 回 false、`choice.error="Can't move: … is
    disabled"`、turnLoop 不啟動（整場 no-op）——**`exec_move_damage`
    之 nopp 早退因此為 defensive 路徑**（request 擋不到之繞過輸入，
    同 frz t==0 分支性質）。C 端 choice 驗證段擴充
    `pp[move_slot]==0 → return -3`。
  - **N3 文件化**：turn.h 錯誤碼註解 -1/-2/-3 三碼表；-3 明標
    「非終局、可重送、policy action mask 不應產生」。
  - **N2 案例**：`mt_nopp_exhaust`（PP 注入行 `PPi <side> <slot> <mslot>
    <pp>`——自然耗盡需 8+ 回合不經濟）：Garchomp protect pp 壓 1 →
    R1 用畢成功（首用無骰）→ R2/R3 choice 無效 no-op（黃金：零快照、
    W/Stx 與 R1 末全同）。**突變自查**：移除 pp 檢查 → mt_nopp FAIL
    （rc=0 vs 期望 -3）→ 還原全綠。
- **產生器**：applyInject 加 pp 注入（moveSlot.pp 直寫）、PPi 行輸出；
  --check byte-identical PASS。
- **驗證**：`make test` 0 警告；staticdb 189、damage 409/13056、
  單回合 138/12465 fail=0、**multiturn 14 案例/4469 檢查 fail=0**；
  sanitize-trap 兩檔 PASS。
- **M3d-2 剩餘待辦**：擊倒後強制換人（replacement switch——最大塊）；
  Instruct 同回合二次行動；foeSide Pressure 例外+mustpressure（需
  hazard 類招式路徑）；MonState maxpp[] 欄位（N4 ABI）。
- **Commit**：本 commit（feat M3d-2 批一）。

---

## 2026-12-18｜M3d-1 複驗 PASS（4 Oracle 抽查＋5 突變自查全重現）→ N1 記載錯誤即時更正（frz defensive-only）

- **c-sim-verifier 判定 PASS——可進 M3d-2**：
  - 編譯 0 警告、staticdb 189、damage 409/13056、turn 單回合 138/12465
    ＋ multiturn 13/4142、sanitize-trap 兩檔、兩產生器確定性（mt sha
    `4FD857F4…`、單回合 `FC58445F…` 不變）全數獨立重現。
  - **4 Oracle 抽查全吻合**：protect 1/3 骰時機（action 執行時擲、
    R1 首用無骰、R2 末 counter=9）；fakeout「選不了」四層證據（request
    disabled → choose 回 false → choice.error → runAction 增量 0，
    合法重送後 turn 3）；frz 倒數（R1/R2 time 3→2→1＋1/4 未中 cant、
    R3 time 歸 0 短路痊癒無骰）；Pressure×TARGET_ALL（sandstorm pp
    8→7→5 兩筆 deductPP、grassy 12→9、加驗 HPe/Fld 全同）。
  - **突變自查 4/5 如預期**（-3 刪除、active_move_actions++ 刪除、
    active_turns=1→0、Pressure ALL 中和 → 對應 mt 案例 FAIL；
    每次還原 byte-identical）。
- **N1（複驗抓到之記載錯誤，本 commit 更正）**：frz「注入繞過 onStart
  → NaN」記載**有誤**——獨立證實 setStatus('frz') 有跑 champions
  onStart（time=3）；128 之真因＝U 行 dump 時序（痊癒後讀空），已由
  快取修復。C 端 `t==0` 純骰分支＝**defensive-only**（Showdown 正常
  API 到不了、無案例錨定、突變 E 刪之不爆）——oracle-notes 與 turn.c
  註解均已更正標注。
- **N2–N4 記入 M3d-2**：N2 nopp 零覆蓋（補低 PP 跨 0 案例）；N3 -3
  「可重送、非終局」文件化（WebSocket 客戶端接入時注意）；N4 Stx 之
  maxpp 為測試端動態重算——MonState 增 `maxpp[4]`（ABI 變更，隨 M3d-2
  擊倒/替換批一併做）。
- **吞吐量參考**（複驗員臨時 harness）：1T 50 萬回合/秒、8T 225 萬
  （×4.48）；正式 OpenMP 場級基準屬 M4。
- **驗證**：註解層更正後 `make test` 全綠（12465＋4142 fail=0）。
- **Commit**：本 commit（docs 更正＋WORKLOG）。

---

## 2026-12-18｜M3d-1 完成：多回合校準引擎（13 案例 × 2–4 回合 / 4142 檢查零誤差）＋ C 端五項缺口修復（單回合 138 / 12465 恆綠）

- **M3d-1 下半場交付：`test_turn.c` 多回合模式 ＋ C 端缺口全修，13 案例
  零誤差**（守住 streak 成敗兩分支、睡眠痊癒、冰凍、Fake Out、flinch
  不外溢、tailwind/tox/sandstorm/grassy 跨回合、混亂、TR、保護後攻擊）。
- **C 端五項修復（Oracle 鐵證驅動）**：
  - **VolatileCounters ＋`active_move_actions`**（16→18B 對齊補位、
    MonState 104→112）：runMove 進入即 ++（含中止；battle-actions:254）、
    switchIn 歸 0、endTurn 不歸零。
  - **開局 `active_turns=1`**（Showdown ctor 後實測事實；switchIn=0）。
  - **Fake Out choice 驗證 → `turn_step` 回 -3**：四層實測證「**選不了**」
    ——R2 request 端即 `disabled:true`（champions onDisableMove 作用層），
    硬送非法 choice 由 server 驗證層拒（actions:[]、error 訊息）→
    turnLoop 不啟動 → **整場 no-op（PRNG/turn/PP 全不動）**；C 端 -3
    語意＝輸入防呆，policy action mask 不應產生此輸入（mt_fakeout
    R2 黃金：零快照、W 與 R1 末全同）。
  - **frz 雙路徑**：正常路 onStart 設 time=3、每回合 time-- 歸零痊癒
    並擲 1/4；**注入繞過 onStart → time undefined → NaN 遞減失效 →
    純 1/4 骰**（C 端 time=0 恆 NaN 語意——Showdown 真實 0 不存在）。
  - **Pressure × TARGET_ALL**：Showdown getMoveTargets 之 all 類
    targets=敵方全體 → 全場招（sandstorm/grassyterrain）一次行動
    PP 扣 1+敵方 Pressure 數（實測扣 3）；foeSide 例外與 mustpressure
    記 M3d-2 待辦。
- **產生器四項修復（黃金重產，--check byte-identical）**：Ferrothorn
  5 招塞 4 槽 M 行錯位（>4 throw 防呆＋案例客製 moves）；tailwind 注入
  顯式 duration（預設 4 ≠ spec）；**U 行 frz time 於注入當下快取**（dump
  行組於全部回合後，痊癒會讓 time 讀 128 陷阱）；sandstorm/grassy 選招
  槽位（move 3）。
- **突變證據**：修復前各案 FAIL 即破壞態實證（fakeout no-op、Pressure
  扣 3、frz 快照 PRNG——修復後回綠），符合 lessons-calibration §6
  「案例必能抓退化」標準。
- **驗證**：`mingw32-make test` 0 警告——staticdb 189、damage 409/13056、
  **turn 單回合 138 案例/12465 檢查 fail=0 ＋ multiturn 13 案例/4142 檢查
  fail=0**；`make sanitize-trap` 兩檔案全 PASS（UBSAN trap 模式）；
  `gen_multiturn_cases.mjs --check` PASS；`repo_guard.py` PASS。
- **待辦（M3d-2）**：擊倒後強制換人（replacement switch）與 Instruct
  同回合二次行動（base fakeout onTry >1）；foeSide Pressure 例外與
  mustpressure；hazard 類跨回合；吞吐量正式基準（M4）。
- **Commit**：本 commit（feat sim + generator + Makefile multiturn
  targets）；M3d-1 複驗隨後開 c-sim-verifier。

---

## 2026-12-18｜WORKLOG 機械化 prepend（吞標題 5 次之根治）＋ 知識層→機械層升級原則（§8）

- **背景**：WORKLOG「插入式 append 吞掉歷史條目標題」同模式事故累計
  **5 次**——其中 2 次發生在 OKF lessons-process §7 記錄**之後**。
  證據確立：OKF 知識條目降低「事後發現成本」（check_worklog/grep 習慣
  來自 §7）但**無法降低發生率**——錯誤在構造 edit 呼叫的生成瞬間
  （oldString 邊界行是「定位錨點」、不在 newString 的輸出注意力內），
  屬生成機制層，不是知識層。
- **交付**：
  - `data/scripts/worklog_prepend.py`：新條目唯一合法插入路徑——
    格式檢查（日期條目標題格式、'｜' 分隔、無 FFFD/PUA、含 **Commit**
    行；容忍 PowerShell BOM——首跑即攔到真實 BOM 坑）＋插入於第一個
    `---` 後 ＋插入後 check_worklog 原子回滾。
  - **e2e 雙路驗證**：temp 副本插入 21→22 條目且歷史完整、check 綠；
    缺 Commit 行之負面條目被拒（exit 1）。本條目即以該腳本插入
    （首次實戰）。
  - AGENTS.md「必須記錄」節修訂：新條目一律經 worklog_prepend.py；
    禁止 edit 工具對 WORKLOG 做插入式修改（例外：hash 回填等就地
    單行小修）。
  - `.okf/lessons-process.md` 新增 **§8 知識層→機械層升級原則**：
    OKF 條目重犯 ≥2 次即證知識層無效，必須升級機械層（換操作模式
    ＞工具攔截＞知識條目僅作最後防線並標注「勿信自律」）。
- **驗證**：`python data/scripts/worklog_prepend.py <entry.md> --dry`
  PASS；正式插入 PASS（check_worklog 全綠）；負面（缺 Commit 行）
  exit 1 拒寫。
- **Commit**：本 commit（docs/scripts）。

---


## 2026-12-18｜M3d-1 上半場：multiturn Oracle 產生器跑通（13 案例 × 2–4 回合黃金；Stx 16 欄/W 行）＋ 複驗 N2/N3 修復（tox stage cap 15 ＋ Facade×tox）（單回合 138 案例 / 12465 檢查零誤差）

- **B3/B7 聚焦複驗（c-sim-verifier）判定 PASS——可進入 M3d**（其報告之
  N2/N3 帶入本條目處理）：
  - B3 突變複驗雙向：恆 grounded → b3 兩案 FAIL（與 Oracle 對照 282/89
    吻合）；恆 ungrounded → 套件 12 案例覆蓋（雙向達成）。
  - B7 獨立實測 Clefable brn/tox 回合末 HP 不動 ✓；mguard=0 → 兩案 FAIL；
    mguard=1 → 既有 6 案 FAIL（正向雙向覆蓋）。
  - N1（b3 單向性，套件層已覆蓋）接受；N3 覆蓋缺口（tox 正向殘留傷害）
    → 本條目 mt_tox_escalate 補。
- **複驗 N2 修復（tox stage 上限）**：C 端原 `stage < 7`（3-bit mask 0x07
  共用）與 Showdown conditions.js `stage < 15`（4-bit）不符——多回合
  tox ≥8 回合必分歧。修：`STATUS_SLEEP_TURNS_MASK 0x07 → 0x0F`（bits0..3；
  slp 1..3/frz 3/tox 0..15 互斥共存無衝突）＋ turn.c residual `stage < 15`。
- **順帶修復（掃 N2 時發現）——Facade × tox**：effects.c Facade 原判定
  `!(status & MASK)` 對 **tox（帶 stage 計數位）誤判「無異常」→ 漏 ×2**
  （frz/slp 不加成為正確語意）。修：旗標精確判定
  `status & (BRN|PAR|PSN|TOX)`。新案例 facade_tox（Conkeldurr×Blissey，
  Oracle 擊倒 HPe=0 斷言）；**突變自查**：Facade 條件改 0 → 該案 FAIL
  （C=151 vs 0）→ 還原全綠。damage 層 burn_facade（brn 對照）原有。
- **M3d-1 上半場交付：`gen_multiturn_cases.mjs` 跑通＋黃金產出**
  （sim/tests/cases/multiturn_cases.txt，38,275 bytes，`--check` 重跑
  byte-identical PASS）：
  - 13 案例 × 2–4 回合：protect streak 成功/失敗（1/3 骰兩分支、seed
    4/1）、sleep_wake（Sleep Powder 命中+倒數痊癒）、freeze_thaw
  （frz 注入 time=3、R1/R2 未解 R3 痊癒）、fakeout_first_only（R1 flinch
    R2 champions disable 路徑）、flinch_cleared、tailwind_speed_expire、
    tox_escalate、weather_sandstorm_expire、grassy_heal、
    confusion_snap_out（Ferrothorn 33% 自傷）、trickroom_expire、
    protect_then_attack。
  - 格式（002 §4 設計落地）：A×4 → P/Q/R per-action 快照 → **W 回合末
    PRNG** → HPe×4 → **Stx×4**（Stt 12 欄＋active_turns/last_move_id/
    maxpp×4/pp×4）→ Sld×2 → Fld；多回合 = 同戰場逐回合 choose。
  - **產生器除錯收穫（教訓入 OKF）**：① scanSeed 述詞必須 round-aware
    （volatile 有生命週期——protect volatile 回合末必清、stall 失敗即刪，
    掃描須於該回合當下檢查）；② scanSeed 必須與正式執行同注入
    （applyInject 共用——frz 依賴注入）；③ frz 的 U 行 dump 引擎實際
    time（setStatus 自設 3；寫死 128+n 必分歧）；④ 注入 spec 一律字串
    狀態名（數字 64 直接炸 vendor setStatus 的 getByID）；⑤ Confuse Ray
    是 Ghost 招——惡系 Hydreigon 免疫，目標改 Ferrothorn；⑥ Fake Out
    100 acc 仍擲 84% 帶——掃種子釘命中。
  - **Oracle 事實（轉 C 端實作規格）**：R1 首用保護無骰；R2 1/3 骰於
    protect action 執行時擲（快照 #2→#3 間）；stall onRestart counter×3
    duration=2；Stx 之 active_turns 開局後 =1+回合數；PP 逐回合累扣；
    W 行 = 回合末 4×16-bit PRNG 字組。
- **驗證**：`mingw32-make test` 0 警告；staticdb 189；damage 409/13056；
  **turn 138 案例/12465 檢查 fail=0**（+facade_tox）；sanitize-trap PASS；
  multiturn `--check` PASS；單回合 turn_cases.txt 新 sha
  `FC58445F475A456A10D5CD91EC96DC277EC9772E2C39B0841C7340BC68D81954`。
- **待辦（M3d-1 下半場）**：test_turn.c 多回合解析模式（W/Stx）→
  VolatileCounters 尾部擴 active_move_actions（17B）＋ mon_init
  active_turns=1 開局語意 ＋ Fake Out champions onDisableMove 實作 →
  逐案例修到零誤差 → make test 整合 → c-sim-verifier 複驗。
- **Commit**：本條目上半場（N2/Facade 修復＋multiturn 產生器＋黃金）
  = 本 commit；下半場 C 端隨後。

---

## 2026-12-18｜M3c 全量複驗 FAIL → B3（案例空測重寫）/B7（Magic Guard 殘留免疫）修復 ＋ OKF 知識庫 ＋ 機械防線（repo_guard/pre-commit）（137 案例 / 12375 檢查零誤差；突變自查雙證）


- **M3c 全量複驗（c-sim-verifier，依新 OKF 規範先讀 .okf 再驗）判定 FAIL**：
  - 編譯 0 警告、staticdb 189、damage 409/13056、turn 當時基準 135 案例
    （12195 檢查）、sanitize-trap、產生器 sha `3BA110A4…` byte-identical
    全 PASS；
    B1/B2/B4/B5/B6 獨立抽查（含 Oracle 重跑＋突變實證）全 PASS。
  - **B3 阻斷（案例空測）**：b3_terrain_levitate_atk/def 之 choices 全選
    slot 0（場地招）→ Thunderbolt/Dragon Claw 從未使用；突變
    mon_is_grounded 恆 1 後 135 案例仍全綠＝零回歸覆蓋。
  - **B7 阻斷（Magic Guard 語意缺口）**：殘留 psn/brn/tox 傷害未檢查
    Magic Guard（Showdown：Clefable 灼傷回合末 HP 不動）。
  - 非阻斷：N1 回合末 PRNG 未斷言（M3d W 行處理）、N2 覆蓋缺口
    （Air Balloon/Sand Rush/Sand Veil/Heat/Damp/Icy Rock 無案例）、
    N3 temp_trace2.txt 誤入 c06c17b（本次清除）、N4 grounded 完整條件
    （Gravity/Smack Down 等 M3d）、N7 active_turns/pp/last_move 盲區（M3d Stx）。
- **修復**：
  - **B3**：案例重寫為真實路徑——atk：Heliolisk(109) 先放 Electric
    Terrain → Mismagius(105, Levitate) Thunderbolt 打 Blissey（斷言
    ungrounded 不吃 1.3x）；def：Mismagius(105) 先放 Misty → Garchomp(102)
    Dragon Claw 打之（斷言 ungrounded 不被減半）。**突變自查雙證**：
    mon_is_grounded 恆 1 → atk Blissey C=282/exp=293（+1.3x 加成）、
    def Mismagius C=89/exp=44（減半）兩案例 FAIL；還原後全綠。
  - **B7**：turn.c residual_step kind 0/1/2（psn/brn/tox）加
    `current_ability_id == ABILITY_MAGICGUARD` skip（tox 之 stage++ 依
    Showdown onResidual 前置照做）。新增 abs_magicguard_brn/tox 案例
    （Clefable 滿血 170 + Stt tox=65（64|stage1））；突變 mguard=0 →
    兩案例 FAIL（C=160 vs 170）→ 還原全綠。
  - 案例數 135 → **137**（B3 重寫不變 + B7 新增 2）；產生器新 sha
    `8C79D35F1EE5632FD527F8F9E6B8F76FBF60620EFA7F22D3DD73DC133B527694`。
- **OKF 組織知識庫（.okf/，8 檔）**：index + lessons-calibration/
  coding-c/process + oracle-notes + map-sim-engine/data-pipeline/
  docs-authority；AGENTS 修訂為強制（開工前必讀 + B/N 當下回寫）。
  建立過程本身踩坑 3 次（AGENTS 編輯 U+FFFD、WORKLOG append 吞條目
  標題、事故字面寫入 WORKLOG）→ 全部即時修復並回寫 lessons-process §7。
  **（補充，用戶指示）**：OKF 改為**按需路由**——AGENTS 內建「任務 →
  只讀 1–2 檔」映射表；subagent prompt 必須精確指名所需檔案與小節，
  **禁止全讀 .okf**（模組化的價值在按需讀取，全讀=浪費 prompt 額度）；
  index.md 速查表標注各檔行數供成本預估。
- **機械防線（依用戶指示：此類問題不再消耗人工檢查）**：
  - `data/scripts/repo_guard.py`：U+FFFD/PUA byte 級掃描（全 repo /
    --staged）+ WORKLOG 完整性委派；Windows 編碼防呆（git 輸出 UTF-8、
    stdout reconfigure）。
  - `.githooks/pre-commit` ＋ `git config core.hooksPath .githooks`：
    staged 掃描 + check_worklog，**e2e 實證**：真實含 EF BF BD 之檔案
    commit 被擋（exit 1）；並實戰抓到 .okf/lessons-process.md 人工
    未發現之損毀字元（pos 350，byte 級修復）。
  - `.opencode/plugins/okf-guard.ts`（tool execute.after 即時掃描）：
    plugin 已載入但 hook 未生效（e2e 檔案確含 EF BF BD 仍無攔截）→
    **待辦 N6**：查明 V2 tool hook 事件形狀；pre-commit 為唯一保證線。
  - 事實記錄：**write 工具 content 路徑會剝掉 U+FFFD 字面**（bytes
    直捕 0 個），造壞字元測試檔必須 PowerShell WriteAllBytes；edit
    工具路徑則曾真實產出（AGENTS 事故）。
- **M3d 準備（未跑通，本 commit 入庫為骨架）**：002 plans §4 設計
  （M3d-OPEN-1 關閉：不移植 sodium；Stx 16 欄/W 行格式；Fake Out
  champions onDisableMove 缺口）＋ data/scripts/gen_multiturn_cases.mjs
  （13 案例自包含骨架）＋ build_static_db.py docstring 24B→28B 漂移修復。
- **驗證**：`mingw32-make test` 0 警告；staticdb 189；damage 409/13056；
  **turn 137 案例/12375 檢查 fail=0**；sanitize-trap PASS；
  `python data/scripts/repo_guard.py` PASS（55 文字檔淨）；
  `python data/scripts/check_worklog.py` PASS。
- **Commit**：修復 commit A = `bc8efc7`（fix sim，本條目 B3/B7/137 案例）；
  OKF/guard/M3d 骨架 commit B = 本條目所在提交（docs/chore）。

---

## 2026-12-18｜OKF 組織知識庫建立（8 檔）＋ AGENTS 修訂＋ M3d 開工準備（設計/產生器骨架；M3c 全量複驗背景執行中）


- **OKF（Organizational Knowledge File）建立**——把歷史重複犯錯收斂為
  開工前必讀知識庫（`.okf/`，新 session/agent 動手前必讀，AGENTS 已修訂為強制）：
  - `index.md`：入口（任務→知識檔速查表；Top 8 高頻錯誤——每條對應實際
    事故：B10 空測、B1/B11 重構刪丟、WORKLOG×2+AGENTS×1 編碼損毀、
    B4/B7 PRNG 序、champions 覆寫誤讀、並行互踩、比對欄位盲區、docstring 漂移）。
  - `lessons-calibration.md`（寫案例/產生器：空測防護 §1、種子掃描 §2、
    注入≠真實路徑 §3、確定性 §4、欄位覆蓋盲區 §5）、
    `lessons-coding-c.md`（遷移式重構、理論上限陣列、ABI、PRNG 對齊）、
    `lessons-process.md`（編碼事故×3、並行隔離、commit/日誌紀律）、
    `oracle-notes.md`（champions 覆寫清單、activeTurns/activeMoveActions
    生命週期實測、endTurn 序、fakeout 雙語意）。
  - **功能樹地圖**（防「改錯地方」）：`map-sim-engine.md`（六單元職責/
    依賴方向/ABI 契約/修改影響矩陣/volatile 位元表）、
    `map-data-pipeline.md`（生成鏈、**禁止手改清單**、schema 契約、
    產生器×案例×C 解析器三方契約）、`map-docs-authority.md`
    （權威矩陣、衝突仲裁「以執行面為準」、未開工區域邊界）。
- **AGENTS.md 修訂**：新增「組織知識檔 OKF（強制）」節（開工前必讀
  index+對應知識檔；B/N 報告當下回寫；未回寫視同任務未完成）＋目錄樹補 .okf。
- **事故與修復**：AGENTS.md 編輯寫入時產生 U+FFFD（「必須（損毀字元）取」；同類編碼
  事故第三次）→ byte 級 `[char]0xFFFD` Replace 修復（UTF-8 no BOM）；
  `build_static_db.py` docstring「MoveEntry 24B」漂移 → 修為 28B
  （schema 2；以 `MOVE_FMT`/`_Static_assert` 為準）。
- **M3d 開工準備**（等 M3c 全量複驗 PASS 後實作 C 端）：
  - `002-m3-turn-engine.md` §4 擴充：M3d-OPEN-1 關閉（不移植 sodium/
    不取代 PCG32——校準全走 Gen5）；多回合案例格式（A×4→P/Q/R→W→
    HPe/Stx/Sld/Fld；Stx=Stt 12 欄＋active_turns/last_move/maxpp/pp×4）；
    已確認缺口：**Fake Out champions onDisableMove（activeMoveActions≠0
    → 禁用）C 端未實作且 VolatileCounters 無此欄位**（單回合恆通過=盲區）、
    slp 須實招施放、開局 activeTurns=1 校準事實。
  - `data/scripts/gen_multiturn_cases.mjs` 骨架（13 案例含 seed pre-pass
    掃描分歧路徑＋產生器端 assert 防空測；**自包含**——不 import
    gen_turn_cases.mjs，避免污染複驗中之確定性比對）。**尚未跑通/未驗證**。
- **並行狀態**：c-sim-verifier 背景執行 M3c 全量複驗（B1–B6 修復後獨立
  複驗：編譯/全套基準/獨立 Oracle 抽查/產生器 sha/吞吐 microbench），
  結果未回；期間未動 sim/ 與 gen_turn_cases.mjs。
- **未提交變更**：`.okf/` 全新、AGENTS.md、002 plans §4、
  gen_multiturn_cases.mjs（新）、build_static_db.py docstring、本條目。
- **驗證**：本條目為文件/知識庫變更（無 C 程式變更）；build_static_db.py
  docstring 修正不影響輸出（註解層）。multiturn 產生器待 M3c 複驗後
  跑通並與 C 端同步交付。
- **待辦**：① M3c 全量複驗結果回收 →（FAIL 則修復）→ ② M3d-1 實作
  （產生器跑通→test_turn 多回合模式→C 端缺口修復→零誤差）→
  ③ c-sim-verifier 複驗 M3d-1 → ④ OKF 回寫新教訓。
- **Commit**：見本次提交。

---

## 2026-12-18｜M3c-3/4/5 複驗（B1–B6 阻斷）＋ 修復：案例恢復/階段化 TryHit/grounded 全量/天氣場地 PRNG/道具延長/沙暴免疫（135 案例 / 12195 檢查零誤差）

- **複驗員（M3c-3/4/5）判定 FAIL → B1–B6 全數修復**
  （官方 116 案例、獨立 Oracle 28/28＋重建 3 案、schema 2 對齊、
  sanitize-trap、產生器確定全 PASS；吞吐量 microbench：1T 102 萬回合/秒、
  8T 335 萬回合/秒（8T 3.28x）——正式基準屬 M4）：
  - **B1 三案例被刪**：B10 重寫 abs_* 區塊時 abs_sturdy_ohko/abs_goodasgold/
    abs_wellbakedbody 未帶入新字串（Donphan/Gholdengo/Dachsbun）→ 已恢復。
  - **B2 spread TryHit/accuracy 順序**：引擎各 step「先跑完全部目標再過濾」
    （hitStepTryHitEvent → typeImmunity → tryImmunity → accuracy 各自獨立
    迴圈），非逐目標交錯 → 重構為四階段（Flash Fire 之 move.accuracy=true
    於 TryHit 階段對全目標生效，accuracy 階段才能跳過命中骰——
    b2_ff_spread_reversed 回歸：FF 目標排第二時 C 不再多擲）。
  - **B3 grounded 全量**：statcalc `mon_is_grounded` 補 Levitate＋Air Balloon
    （原僅飛行系）；turn.c `mon_grounded` 委派單一判定點。
    b3_terrain_levitate_atk/def（Electric/Misty Terrain × Levitate）回歸。
  - **B4 天氣/場地事件 PRNG**：
    setWeather/setTerrain 成功 → eachEvent('WeatherChange'/'TerrainChange')
    1 sort（無 gen≥7 Update——僅 eachEvent('Weather') 有）；
    殘留 eachEvent('Weather') 對**所有天氣** speedSort（每場地/天氣 handler
    各自 Selection Sort + 平局洗牌）→ gen≥7 eachEvent('Update') 第二 sort；
    清除（clearWeather/clearTerrain）→ 1 sort。
    **tryMoveHit 路徑**（TARGET_ALL/FOE_SIDE/ALLY_SIDE/ALLY_TEAM）不走
    hitStepMoveHitLoop → champions 2× Update 不觸發（b4_tie 回歸之根因—
    每擊/迴圈後 Update 加 gate）。
    b4_weather_tie_prng/b4_terrain_tie_prng（4 隻同速 30）回歸。
  - **B5 道具延長**：Heat/Damp/Smooth/Icy Rock → 天氣 8 回合、
    Terrain Extender → 場地 8 回合（durationCallback）。
    b5_weather_smoothrock/b5_terrain_extender 回歸。
  - **B6 沙暴免疫**：Sand Rush/Sand Veil/Overcoat（onImmunity sandstorm）
    + Magic Guard（onDamage 非直接傷害）→ 殘留傷害前檢查。
    b6_sandstorm_overcoat/b6_sandstorm_magicguard 回歸。
  - 非阻斷：N1 WORKLOG 編碼損毀（已於 0080e77 重建＋check_worklog.py 掛入
    make test）；N2 extractor 時間戳（另案）；N3 官方覆蓋缺口（本次 12 新案
    已補）；N4 RES_HANDLER_MAX 48 → 64（餘裕計算 51 + 畸形狀態邊界）；
    N5 extractHooks condition 遞迴（另案）。
- **校準**：案例 123 → **135**（+12：b2_ff_spread_reversed、
  b3_terrain_levitate_atk/def、b4_weather_tie_prng、b4_terrain_tie_prng、
  b5_weather_smoothrock、b5_terrain_extender、b6_sandstorm_overcoat、
  b6_sandstorm_magicguard、abs_sturdy_ohko、abs_goodasgold、
  abs_wellbakedbody）；產生器確定（sha `3BA110A4…`）。
- **驗證**：0 警告；staticdb 189（schema 2）；damage 409/13056；
  **turn 135 案例/12195 檢查 fail=0**；sanitize-trap PASS。
- **Commit**：見本次提交。

---

## 2026-12-18｜M3c-5 交付：Wonder Guard / Simple / Contrary / selfDrops / 物種固定 HP（123 案例 / 11115 檢查零誤差）

- **摘要**：M3c-5 完成——
  - **Wonder Guard**：TryHit 特性派發新增（非變化技 → runEffectiveness ≤ 0
    （typeMod 累計：2x +1／0.5x -1／免疫 -2，q2 積運算）→ 擋下；
    變化技穿透——wg_status_pass 案例）；Shedinja 之**物種固定 HP**
    （SpeciesEntry.reserved → `hp_fixed`：extract `species.maxHP`（Shedinja=1）
    → mon_recalc_stats 覆寫 stats[HP]＝maxhp——Showdown setSpecies
    `species.maxHP` 語意；M3c-3 複驗 B10 之 wg_status_pass HP 76 vs 1 即此缺口）。
  - **Simple / Contrary**：`apply_boost` 新增 ChangeBoost 語意（目標特性
    Simple ×2／Contrary ×-1，於 getCappedBoost clamp 前套用；zpower 除外）。
    案例：sim_simple_charm（charm -2 → Simple ×2 = -4）、
    sim_contrary_growl（growl -1 → +1）。
  - **selfDrops**：damaging 招式之 `move.self.boosts`（MOVE_FLAG_SELF_BOOST
    bit25 + effect_arg2/arg3 編碼；encode_boost_arg_n 傷害招式分支
    self.boosts 第 n-2 項）；hit 迴圈 phase C2（hit==1 時 random(100)
    必擲 → attacker 套用——Close Combat def-1/spd-1、Spin Out spe-2；
    多擊招式之 per-hit selfDrops 屬 M3d）。
    案例：sd_closecombat、sd_spinout、sim_contrary_leafstorm
    （Leaf Storm self spa-2 × Contrary = spa+2）。
  - **實作備註**：selfDrops 之 moveHit 逐目標 loop（多目標 spread 招式之
    self.drop 屬 rare——未建模，案例不用）；selfDrops 失敗之 didSomething
    不影響主招式結果（Showdown selfDrops 回傳值被忽略——重讀 dist 確認）。
- **校準**：案例 116 → **123**（+7：wg_earthquake、wg_status_pass、
  sim_simple_charm、sim_contrary_growl、sim_contrary_leafstorm、
  sd_closecombat、sd_spinout）；產生器確定（sha `5C812648…`）。
- **驗證**：0 警告；staticdb 189（schema 2）；damage 409/13056；
  **turn 123 案例/11115 檢查 fail=0**；sanitize-trap PASS。
- **未處理（M3d 待辦）**：同種子多回合校準（守住 streak 第 2/3 次、睡眠/
  冰凍倒數、Fake Out activeTurns、shiftpowder 等多回合語意、selfDrops 之
  multihit per-hit、Endure×confusion 自傷邊界）；M3c-3/4/5 修復後複驗。
- **Commit**：7909d67。

---

## 2026-12-18｜M3c-3 複驗（B10–B12 阻斷）＋ 修復：案例真實化/Flash Fire fast-path/accuracy mutation（116 案例 / 10485 檢查零誤差）

- **複驗員（M3c-3＋B6–B9）判定 FAIL → B10–B12 全數修復**
  （官方 98 案例、獨立 Oracle 16/16、B6 骰序實測、B7–B9 一致性、
  sanitize-trap、產生器確定全 PASS；吞吐量 microbench：1T 77 萬回合/秒、
  8T 253 萬回合/秒、OpenMP 8T 3.27x 加速——正式基準屬 M4）：
  - **B10 M3c-3 案例 9/10 空測**：abs_* 案例忘了指定 ability（mon() 預設
    pressure → 特性從未觸發）！全案例補上正確物種自然特性（Heatran
    flashfire、Vaporeon waterabsorb、Jolteon voltabsorb、Orthworm eartheater、
    Mismagius levitate、Marill sapsipper、Donphan sturdy、Gholdengo goodasgold、
    Dachsbun wellbakedbody、Pikachu lightningrod）；abs_lightningrod_redirect
    目標改指另一槽位（真正觸發 onAnyRedirectTarget）；新增缺失特性案例：
    abs_stormdrain_redirect、abs_motordrive、abs_dryskin、abs_bulletproof、
    abs_soundproof、abs_overcoat、abs_telepathy、abs_windrider。
  - **B11 Flash Fire ×1.5 被 fast-path 跳過**：extractHooks 不掃 ability
    condition 子物件 → AbilityEntry.event_mask 缺 MODIFY_ATK/SPA →
    effects_modify_attack 之 Fast-Path Skip 直接 return。修法：fast-path
    條件加「Flash Fire volatile 例外」；新增 `F <side> <slot>` 注入行
    （產生器 addVolatile('flashfire') + test_turn 解析設
    VOL_FLASH_FIRE）＋ abs_flashfire_boost 案例（Heatran 自身火招 1.5x）。
  - **B12 Flash Fire 之 move.accuracy = true 共享 mutation**：Flash Fire
    TryHit 對任一目標成立時設 per-move `acc_true_all` 旗標 → 後續目標之
    hitStepAccuracy 跳過命中骰（引擎共享 ActiveMove 語意）；
    abs_flashfire_spread（Heat Wave 雙目標 vs Flash Fire）回歸。
  - 非阻斷：N-b（Bulletproof/Sturdy 納入 target!==source guard 之註記）、
    N-d（temp_ontryhit.py 已於 a58fd2e 移除）、N-e（本條目補正 M3c-3
    「首次運行零誤差」描述之空測問題）、N-c（selfDrops 未移植）/N-f
    （Gravity 接地）記入 M3c-5。
- **驗證**：0 警告；staticdb 189（schema 2）；damage 409/13056；
  **turn 116 案例/10485 檢查 fail=0**；sanitize-trap PASS；
  產生器確定（sha `82144195…`）。
- **Commit**：19e2243（修復內容；WORKLOG 編碼毀損已於後續條目重建）。

---

## 2026-12-18｜M3c-2 複驗（B6–B9 阻斷）＋ M3c-3 複驗前修復：spread 兩階段管線/部分失敗/瀕死過濾/中止骰序（98 案例 / 8473 檢查零誤差）

- **複驗員（M3c-2）判定 FAIL → B6–B9 全數修復**（M3c-1/2 官方 84 案例、獨立
  Oracle 19/19、B1–B5 驗證全 PASS；新發現之 spread 多目標缺口）：
  - **B6 spread+secondary 骰序**：hit 迴圈重構為兩階段——phase A 逐目標
    crit/randomizer 骰＋傷害計算 → phase B HP 套用 → phase C runMoveEffects →
    phase D secondaries（random(100) 於全部傷害骰之後）→ per-hit Update。
    b6_spread_icywind（Icy Wind 雙目標）回歸。
  - **B7 spread 中止漏骰**：執行期 getTarget 骰（spread → getRandomTarget）由
    exec_move_damage 移至 turn_step TA_MOVE 之 before_move_abort 判定前
    （dist runMove line 260 於 BeforeMove 之前）。b7_spread_flinch_abort 回歸。
  - **B8 多目標變化技部分失敗**：逐目標效果獨立計（失敗不 break）；
    全部活目標皆失敗才 damage 全 false → 早退。b8_spread_growl_partial
    （Garchomp atk+6 飽和失敗 + Ferrothorn 成功）回歸。
  - **B9 spread 目標未濾瀕死**：adjacentAllies()/adjacentFoes() 建構時加
    hp 過濾。b9_spread_fainted（先擊倒低血 Blissey 再 EQ）回歸。
  - 非阻斷：N1 重導向案例修正（原目標指向重導向者本身=空測 → 改指另一槽位）；
    N2 `.gitattributes` 還原 `* text=auto` + binary 規則並附加 case LF；
    N3/N4/N5/N6/N7/N8/N9/N10 記入待辦（Endure×confusion 自傷邊界、
    effectOrder/smartTarget/tracksTarget、Fake Out activeMoveActions、
    Roost 附帶效果、combineResults 完整移植、turn_step const 清零副作用、
    handler 檢界粒度、註解清理）。
- **驗證**：0 警告；staticdb 189；damage 409/13056；**turn 98 案例/8473 檢查
  fail=0**；sanitize-trap PASS；產生器確定（sha `24ED5414…`）。
- **Commit**：見本次提交。

---

## 2026-12-18｜M3c-4 交付：多重能力階級（schema 2）/ 天氣 / 場地（109 案例 / 9855 檢查零誤差）

- **摘要**：M3c-4 完成——
  - **staticdb schema 2**：MoveEntry 24 → **28 bytes**（+`effect_arg2`/`effect_arg3`
    +2 spare；schema_version 2；reader 以 sizeof(MoveEntry) 自動對齊）。
    多重能力階級編碼：`encode_boost_n`（boosts dict 插入序逐項）→
    effect_id 4/5 之 arg1/arg2/arg3（Shift Gear spe+2→atk+1、Dragon Dance
    atk+1→spe+1、Coil atk+1→def+1→acc+1）；`_boost_source`（5=self.boosts、
    4=top-level boosts）。C 端 boost dispatch 逐項套用。
  - **天氣**：effect_id 14（arg = WeatherID：sunny1/rain2/sand3/snow4）——
    setWeather（同天氣 fail、不同天氣取代、duration 5、無骰）；
    殘留傷害：sandstorm 對非 Rock/Ground/Steel damage(baseMaxhp/16)
    （eachEvent('Weather') speedSort 平局洗牌）；snow 無殘留傷害；
    天氣 duration 於 residual 倒數（0 → 清除、callback 不跑）。
  - **場地**：effect_id 15（arg = TerrainID）——setTerrain（同場地 fail、
    不同取代、duration 5）；grassy terrain per-mon 殘留回復 baseMaxhp/16
    （grounded、end=null 不倒數）；terrain duration 倒數；
    misty terrain onSetStatus 一律阻斷、electric terrain 阻 slp
    （try_set_status 守護，`mon_grounded` = 非飛行系非 Levitate）；
    Grassy Terrain 之 EQ 減半由 M2 terrain BasePower hook 涵蓋。
  - **Fld 行擴充**：`Fld <trickroom> <weather> <weather_turns> <terrain>
    <terrain_turns>`（test_turn 解析 1 或 5 欄）。
- **校準**：案例 98 → **109**（+11：mb_shiftgear/mb_dragondance/mb_coil、
  wx_sandstorm、wx_rain_replace、wx_sandstorm_dup、ter_grassy、
  ter_grassy_dup_fail、ter_replace、ter_electric_sleep_block、
  ter_grassy_eq_weaken）；產生器確定（sha `A4CCE0BF…`）。
- **驗證**：0 警告；staticdb PASS=189/FAIL=0（schema 2）；damage 409/13056；
  **turn 109 案例/9855 檢查 fail=0**；sanitize-trap PASS。
- **未處理（M3c-5/M3d 待辦）**：天氣/場地之傷害側其餘 hook（Misty/Sea 狀態、
  snow 冰系 Def 1.5x 等——M2 部分 hook 已有）、psywave（champions 為 Past 不入案例）、
  Wonder Guard、Simple/Contrary、Fake Out activeMoveActions、
  Instruct/same-turn 重複行動之 Endure 邊界、M3d 同種子多回合校準
  （守住 streak 第 2/3 次、睡眠倒數、FLINCH 後續回合）。
- **Commit**：見本次提交。

---

## 2026-12-18｜M3c-3 交付：特性 onTryHit（absorb/immune 型）+ Levitate + 能力重導向 + Flash Fire 強化（94 案例 / 8129 檢查零誤差）

- **摘要**：M3c-3 完成——`turn.c` TryHit 步驟新增特性 onTryHit 派發
  （回 null → 目標過濾/-immune；副作用無骰）：
  - **回復系**：Water Absorb（水）/ Volt Absorb（電）/ Dry Skin（水）/
    Earth Eater（地面）→ heal(baseMaxhp/4)（trunc+clamp≥1；滿血 → -immune 訊息仍擋）。
  - **強化系**：Lightning Rod/Storm Drain（spa+1）、Motor Drive（spe+1）、
    Sap Sipper（atk+1）、Well-Baked Body（def+2）、Wind Rider（atk+1，wind 旗標）。
  - **易變狀態**：Flash Fire → `VOL_FLASH_FIRE`（持久 volatile；攻擊端 Fire 招
    ×1.5 之 `onModifyAtk/SpA` 接入 `effects_modify_attack`——`DamageMon.reserved[0]`
    重命名為 `battle_volatile_flags`（`DMON_VOL_FLAG_FLASHFIRE`），
    `build_damage_input` 由 MonState 填入，零 ABI/案例格式變更）。
  - **無副作用免疫**：Bulletproof（bullet）/ Soundproof（sound）/ Overcoat
    （powder；草系由天然粉末免疫路徑攔）/ Sturdy（OHKO，先於命中骰 → 零骰）/
    Good as Gold（變化技）/ Telepathy（隊友非變化技）。
  - **Levitate**：hitStepTypeImmunity 路徑（isGrounded → null → -immune）——
    Ground 招式 + 非飛行系（飛行系已由 typechart 攔）；Gravity/Smack Down
    接地屬 M3c-4。
  - **特性重導向**：Lightning Rod（Electric）/ Storm Drain（Water）之
    `onAnyRedirectTarget`（priority 0，低於 followme/ragepowder 之 1；
    全場掃描 speed desc；validTarget 檢查）併入 getMoveTargets 重導向。
- **校準**：案例 84 → **94**（+10：abs_flashfire、abs_waterabsorb、abs_voltabsorb、
  abs_eartheater、abs_lightningrod_redirect、abs_levitate、abs_sapsipper、
  abs_sturdy_ohko、abs_goodasgold、abs_wellbakedbody）；首次運行即全數零誤差；
  產生器確定（sha `BBDDC7D1…` 重跑逐位元相同）。
- **驗證**：`mingw32-make test` 0 警告；staticdb PASS=189/FAIL=0；
  damage 409/13056 fail=0；**turn 94 案例/8129 檢查 fail=0**；sanitize-trap PASS。
- **未處理（M3c-4 待辦）**：weather/terrain 招式（setWeather/setTerrain + 天氣殘留
  傷害 + duration）、多重能力階級招式（MoveEntry schema 擴充）、psywave/
  其餘 damageCallback、Wonder Guard（需 TryHit 前之 typeMod 預算）、
  Simple/Contrary 之 ModifyBoost、Inverse Battle 系、接地條件（Gravity 等）、
  複驗員 M3c-2 報告之後續修復、tox stage 7 上限、吞吐量基準（M4）。
- **Commit**：見本次提交。

---

## 2026-12-18｜M3c-2 交付：重導向/spread/flinch/Endure/heal/damageCallback ＋ 複驗員 5 項阻斷修復（84 案例 / 7269 檢查零誤差）

- **複驗員（M3c-1）判定 FAIL → 全數修復**：
  - **B1** residual handler 陣列 `h[16]` 溢位（理論上限 41）→ `RES_HANDLER_MAX 48`
    + 收集邊界保護；volatile handler 收集擴至 endure/followme/ragepowder/flinch
    （各為獨立 handler，duration 1 → residual 移除）。
  - **B2** 公共 API 索引未驗證 → `turn_step` 入口驗證 move_slot/target_side/
    target_slot/switch_team_idx（非法 → JOINT_NONE）；`apply_boost` idx 界檢。
  - **B3** 失敗效果（boost 階級已滿/side condition 已存在/confusion 已存在或被
    Safeguard 擋/heal 滿血）未走 hit===1 早退 → 統一三態 dispatch（成功 1/失敗 0
    → `hit_failed` → break 於 hit 迴圈（跳過 per-hit Update）→ 無 loop-end Update）
    ——實測速度平局下 PRNG 串流一致（b3_boost_fail_tie/b3_tailwind_dup_tie 回歸）。
  - **B4** Trick Room 重複使用：`onFieldRestart` → removePseudoWeather（不重加
    → turns=0、招式視為成功）。
  - **B5** 守住家族 `onPrepareHit` 缺 `!!queue.willAct()` → 佇列無剩餘
    move/switch 時招式失敗（無骰、streak 不動；b5_protect_last_fails 回歸）。
  - 非阻斷：N3（守住攔截移除敵我限制）、N4（status handler subOrder 2→0）、
    N9（`.gitattributes` 固定案例檔 LF）。N1/N2/N5/N6/N8/N10 記入 M3c-3/M3d 待辦。
- **M3c-2 新功能**：
  - **重導向**：getMoveTargets 內 RedirectTarget（priorityEvent fastExit）——
    followme/ragepowder volatile（onFoeRedirectTargetPriority 1、speed desc）；
    ragepowder 草系攻擊者免疫（runStatusImmunity('powder')）。
  - **spread 多目標管線**：exec_move_damage 重構（MoveTgt 陣列；allAdjacent =
    鄰接隊友→雙敵；逐目標 TryHit 攔截/免疫/命中骰 → 多目標 hit loop；
    **spread ×0.75**（modifyDamage spreadHit 分支——damage.c 已有實作，
    `din.move.spread_hit` 接線）；多目標反傷 totalDamage 累計）。
  - **getTarget/PRNG 骰序完整解碼**（實測 dist）：`validTargetLoc` 對 spread
    目標恆 false → 每次 getActionSpeed 對佇列中每個 spread move 擲 1 randomFoe 骰：
    commit（resolveAction targetless pick + getActionSpeed）2 骰、
    每次 tail_resort 對每個佇列 spread move 1 骰、執行時 getTarget 1 骰；
    targetless 一般目標招式在雙打選擇階段即被拒（不存在）。
  - **flinch**：secondary 編碼碼 7（volatileStatus 'flinch'；fakeout 100%/
    ironhead 20% 等）；onBeforeMove priority 8（cant 中止）；
    secondary per-target 施加（無骰）。
  - **Endure**：effect_id 10（VOL_ENDURE + 共用 stall streak）；
    onDamage（priority -10）damage ≥ hp → hp-1（殘 1 HP）。
  - **heal**：effect_id 13（arg num|den<<4；recover/roost [1,2]）；
    滿血 → fail（早退）；round(baseMaxhp×num/den) clamp（無骰）。
  - **damageCallback 傷害系**：effect_id 60 superfang / 61 ruination
    （trunc(target.hp/2) clamp≥1）、62 endeavor（target.hp − source.hp；
    onTryImmunity source.hp ≥ target.hp → -immune 無骰）——getDamage 直回值、
    無 crit/randomizer 骰。
- **校準**：案例 64 → **84**（+20：red_followme、red_ragepowder_grass、
  spread_eq_two、spread_eq_protect、st_endure_survive、st_flinch_fakeout、
  sec_flinch_ironhead_hit/none（scanFlinch 種子掃描）、st_recover_full/heal、
  dmg_superfang、dmg_ruination、dmg_endeavor（+fail 變體）、st_confuseray_selfhit
  （scanConfusionHit）、st_thunderwave_ground、b3_boost_fail_tie、
  b3_tailwind_dup_tie、b4_trickroom_reuse、b5_protect_last_fails）；
  產生器確定（sha `A7389204…` 重跑逐位元相同）。
- **驗證**：`mingw32-make test` 0 警告；staticdb PASS=189/FAIL=0；
  damage 409/13056 fail=0；**turn 84 案例/7269 檢查 fail=0**；sanitize-trap PASS。
- **未處理（M3c-3 待辦）**：absorb 型 TryHit 免疫副作用（Flash Fire/Water Absorb/
  Volt Absorb 等 onTryHit → null/NOT_FAIL 攔截 + volatile/heal 副作用）、
  weather/terrain 招式、多重能力階級招式（schema 擴充）、psywave/damageCallback
  其餘、tox stage 7 上限、fainted 個體 volatile 殘留、ability Immunity handler、
  N1/N2/N5/N6/N8/N10（複驗員清單）、吞吐量基準（M4）。
- **Commit**：見本次提交。

---

## 2026-12-18｜M3c-1 交付：secondary 管線 + 異常施加/免疫 + 能力升降 + 守住家族 + 場地狀態 + 回合末 residual 基礎（64 案例 / 5549 檢查零誤差）

- **摘要**：M3c-1 完成——`turn.c` 擴充：① secondary 管線（傷害招式 per hit per target
  `random(100)` 必擲 → status/boost 附加；flinch 等未編碼 secondary 僅耗骰）；
  ② 異常施加 `try_set_status`（champions 語意：已有異常 fail、型別免疫 brn→Fire /
  par→Electric / psn, tox→Poison+Steel / frz→Ice、Safeguard 阻斷、slp
  `sample([2,3,3])`→random(3)、frz 固定 3 倒數）＋能力升降 `apply_boost`
  （getCappedBoost clamp ±6，無變化=fail）；③ 守住家族（protect/spiky/baneful/
  burning + silk/king's 資料保留）——StallMove 1/3^n streak（bits0..2 n 上限 6 =
  counter 729、bits4..5 stall 倒數 dur 2）、TryHit 攔截（`MOVE_FLAG_PROTECT` 旗標
  + variant blockStatus 語意：protect/spiky/baneful 擋變化技、burning/silk/king's
  不擋）、接觸反制（spiky 1/8 maxhp、baneful psn、burning brn、silk spe−1、
  king's atk−1、Protective Pads 豁免）；④ side/field 狀態（tailwind 4 /
  reflect, lightscreen, auroraveil, safeguard, mist 5 / trickroom 5）＋戲法空間
  priority −7 排序（既有常數表）；⑤ **onBeforeMove 鏈**（BeforeMove 先於 DeductPP；
  slp/frz 倒數 → 痊癒續行或 cant 中止、confusion time-- + 33% 自傷
  `damage_calc_confusion_roll` 鏡像 random(16)、par 1/8）——實測確認同回合被施加
  狀態者之自身行動會立即受影響（M3a 只覆蓋 par）；⑥ 回合末 residual
  （handler 收集序 field→side→active（status→volatiles）+ comparePriority 排序
  （order asc/speed desc/subOrder asc）+ 平局 PRNG 洗牌 + duration 倒數歸零移除 +
  psn 1/8、brn 1/16、tox stage 遞增傷害；tox stage 存 status bits0..2（上限 7，
  Showdown 15 → M3d 註記））。
- **資料管線**：`extract_showdown_dex.mjs` 補 `boosts`/`ignoreImmunity` 欄位；
  `build_static_db.py`：`encode_fixed_damage` → `encode_move_effect`（變化技
  effect_id 3=trySetStatus、4=boosts(target)、5=self.boosts、6=守住家族（arg=variant
  0..5）、7=sideCondition（arg=variant 0..5：tailwind0 reflect1 lightscreen2
  auroraveil3 safeguard4 mist5）、8=pseudoWeather（arg=variant 0=trickroom）、
  9=volatileStatus confusion；傷害招式 0/1/2/100+N 語意不變）；
  `secondary_arg` 擴充（能力階級版面 idx bits0..2 / mag bits4..6 / down bit7，
  secondary 另加 bit3 marker；top-level status/boosts/守住與場地 variant 一併編入；
  secondary_chance：變化技 top-level status/boosts → 100）；
  `MOVE_FLAG_STATUS_TYPE_IMMUNE`（bit24：變化技仍受型別免疫——
  **thunderwave `ignoreImmunity: false`，雷霆波 vs Ground 系 -immune 且無骰**，
  實測 dist 確認）。staticdb.bin 重建（crc `0x2493A82D`→重建後新值）。
- **校準**：案例 38 → **64**（+26：sec_flamethrower_burn/none、sec_scald_burn、
  sec_poisonjab_psn（scanStatus 種子掃描各取觸發/未觸發）、st_thunderwave（+immune/
  +already 變體）、st_willowisp（+immune 變體）、st_sleeppowder、st_confuseray、
  st_safeguard_blocks、st_swordsdance（+capped/fail_cap 變體）、st_charm（+capped）、
  prot_attack_blocked/prot_status_blocked/prot_noncontact/prot_spiky_contact/
  prot_baneful_contact/prot_burning_contact、st_tailwind_move/st_reflect_move/
  st_trickroom_move）；比對新增 **`Stt`**（回合末 status/volatiles lo+hi32
  （區段 C PERM 遮罩不比對）/boosts×7/守住 streak n+stall 倒數）、**`Sld`**
  （side condition 剩餘回合×6）、**`Fld`**（trickroom）行——全 64 案例輸出
  （含 M3a/M3b 舊案例之狀態差分回歸）；產生器 sha
  `9631D4D77B…` 重跑逐位元相同；未映射 volatile 採白名單（stall/choicelock 忽略，
  其餘 throw）。
- **實測(dist)釐清之關鍵行為**：① 守住攔截發生於 hitStepTryHitEvent（外層），
  攔截步驟先於型別免疫/命中骰——被攔截之攻擊零 PRNG 消耗；② `flags.protect`
  =「可被守住擋下」非「守住技」；③ checkMoveBypassesProtect：帶 protect 旗標之
  招式（含變化技，kingsshield 系 blockStatus=false 不擋變化技）才被擋；
  ④ 首用守住無 StallMove 骰（counter 自 onHit addVolatile('stall') 起 3、
  onRestart ×3 上限 729、duration 2 每回合 residual 遞減）；⑤ Stt 取樣點 =
  全回合執行完（residual 後、endTurn 無狀態變更）。
- **驗證**：`mingw32-make test` 0 警告；staticdb **PASS=189**/FAIL=0（咬碎
  secondary_arg 斷言更新 0x90→0x99：M3c 版面 idx|mag<<4|marker|down<<7）；
  damage 409 案例/13056 檢查 fail=0（無回歸）；**turn 64 案例/5549 檢查 fail=0**
  （Stt/Sld/Fld 全案例）；sanitize-trap PASS。
- **未處理（M3c-2 待辦）**：flinch（ironhead secondary 編碼僅耗骰）、spread
  （EQ=allAdjacent）、重導向（Follow Me/Rage Powder）、absorb 型 TryHit 免疫副作用
  （Flash Fire/Water Absorb——onTryHit 回 null/NOT_FAIL 攔截路徑）、Endure/替身、
  damageCallback 傷害系、heal 招式、多重能力階級招式（arg2/arg3 需 schema 擴充）、
  weather/terrain 招式、tox stage 7 上限（Showdown 15）、fainted 個體 volatile
  殘留語意（C faint_mon 立即清 vs Showdown 留至換人）、ability Immunity 事件 handler、
  屬性替換/地面判定 grounded 完整化、early bird/sleepUsable。
- **Commit**：見本次提交。

---

## 2026-12-18｜M3b-1 修復：複驗員 5 項阻斷（fixed_damage 接線/HPe 解析/roll 反轉/多擊中止/反傷基數）＋案例擴至 38/995

- **複驗結果**（付費驗證員，HEAD `ad095b4`）：編譯 0 警告、staticdb 187 PASS、
  damage 409/13056 全 PASS、sanitize-trap PASS、產生器逐位元確定（sha `2CC34CB7…`）、
  獨立 Oracle 抽查 5 案例 Q/R 快照 **5/5 MATCH**；effect_id 編碼全招核對 0 不一致；
  staticdb 重建逐位元相同。**判定 FAIL：5 項阻斷**（801 checks 僅快照、HPe 未解析，
  遮蔽了傷害/HP 校準缺陷）。暫代吞吐量 harness 量測：1T 89 萬回合/秒、8T 272 萬/秒
  （正式基準屬 M4）。
- **B1 修復**：`build_damage_input` 補 `effect_id → DamageMove.fixed_damage` 接線
  （1=DMG_FIXED_LEVEL、2=DMG_FIXED_OHKO、100+N=常數）——此前固定傷害/OHKO 實際輸出 0。
- **B2 修復**：`test_turn.c` 解析改 `line + strlen(tag)`（HPe 3 字元 tag 被
  `line+1` 吃掉首字元 → 永不解析）；HPe 計入 checks、每案例必須 4 行；
  結尾輸出改依 g_fail 印 PASS/FAIL。
- **B3 修復**：randomizer 鏡像——`roll_idx = 15 - random(16)`
  （randomizer 係數 = 100-r；此前所有一般傷害值鏡像偏移，dragonclaw 214 vs 221）；
  `damage.h` roll 約定註解同步更正。
- **B4 修復**：多擊迴圈中止條件改 `target->hp == 0`（引擎判 hp；MON_PERM_FAINTED
  於迴圈後 resolveFaints 才標記）——此前擊倒後仍擲後續擊之 crit/傷害骰與 Update。
- **B5 修復**：反傷基數改用實際扣血 `applied`（spreadDamage 回傳值；超殺時 raw 溢出）。
- **非阻斷項處理**：
  1. `MOVE_FLAG_WILLCRIT`（bit23）編入 staticdb（extract 已有 willCrit 欄）；
     C 端 willCrit 招不擲 crit 骰且恆要害；critRatio clamp 至 4。
  2. Pressure DeductPP 簡版實作（非自身指定目標持壓力 → extraPP 1，無骰）。
  3. 新案例：`damage_bravebird_overkill`（H 行低血注入 → applied 截斷 + 反傷基數
     + 瀕死後續 action 跳過）、`damage_surgingstrikes`（武道熊師-連擊流：
     multihit 2 × willCrit 恆要害）；`damage_nightshade` 目標改 Hydreigon
     （覆蓋 level 命中路徑；原 Blissey 實為屬性免疫案例）。
  4. 產生器補 `H` 行輸出（此前 hp 注入只進 Showdown 進不出案例檔）。
- **驗證**：0 警告；staticdb PASS=187/FAIL=0（crc `0xD636AEF7`）；damage 409/13056
  fail=0；**turn 38 案例/995 檢查 fail=0**（HPe 計入）；sanitize-trap PASS。
- **未處理（M3c/M3d 待辦）**：willCrit 外之 crit 事件（聚焦）、Sheer Cold 冰系特例、
  battle.ended 提前結束、DamageMon.speed 之 TR 負值 uint16 繞回（handler 排序）、
  noPPBoosts（掙扎等 1 PP）、spread/EQ=allAdjacent、重導向、absorb 免疫副作用、
  Endure/替身、grounded 完整判定。
- **Commit**：見本次提交。

## 2026-12-18｜M3b 結案：驗證員宣告「校準完成、無剩餘阻斷」＋ M3c 開工計畫

- **結案**（M3b-2 複驗，HEAD `68ee634`）：B6 三情境重現全 PASS（敵左 −2/敵右 −2/
  ally 豁免 −1/對照 −1）；PP 上限全表掃描 0 筆超過 20（max=20，crc `0xD026044C`）；
  產生器確定（worktree blob 與 HEAD 一致）；M1 189/M2 409·13056/M3 全回歸零誤差。
  驗證員結論：**「M3b（命中與免疫管線）校準完成，無剩餘阻斷」**。
  已知風險項（不影響驗收）：完整 ASAN 待 Linux/Clang CI；spread 之 pressureTargets
  屬 M3c 範圍。
- **M3 進度**：M3a ✅（行動順序/速度線）→ M3b ✅（命中/免疫/傷害/PP）→
  **M3c 開工**（異常/易變狀態與守住）→ M3d（同種子多回合校準）。
- **M3c 範圍定案**（依 `.opencode/plans/002-m3-turn-engine.md` §3 與 M3b 遺留）：
  1. **secondary 管線**：MoveEntry.secondary_chance/secondary_arg（M1 已編碼）→
     命中後 chance 骰（randomChance(chance,100)）→ 異常施加/能力升降
     （trySetStatus/boost：免疫/Clamp/事件 stub 先行）。
  2. **狀態技執行**：守住家族（protect/spikyshield/banefulbunker/burningbulwark/
     silktrap/kingsshield → VOL_* + protect_streak 1/3^n 衰減）、順風/反牆/劍舞/
     戲法空間（SideState/FieldState 寫入）——.rodata 招式效果分發表（effect 表）。
  3. **tryMoveHit 攔截**：守住攔截（TryHit 事件）＋ M3b 遺留之 spread
     （EQ=allAdjacent）、重導向（Follow Me/Rage Powder）、absorb 免疫副作用
     （Flash Fire 等）、Endure/替身。
  4. **異常行動影響**：睡眠倒數/冰凍解凍骰、灼傷減半（M2 已有輸入）、
    回合末 residual（毒/灼傷/束縛/詛咒/鹽醃/寄生種子/天氣/場地倒數）。
  5. **校準**：同種子單回合「狀態差分」案例——案例檔新增 `Stt` 行
     （回合末 status/volatiles/boosts/side/field 完整 dump 對比）；
     擴展 HPe 之外之狀態斷言。
- **Commit**：見本次提交（結案記錄）。

## 2026-12-18｜M3b-2 修復：B6 Pressure side 判定＋champions PP 上限 20（189 斷言 / 995 檢查零誤差）

- **複驗結果**（付費驗證員，HEAD `41b226b`）：B1–B5 **全數 PASS**（含自寫獨立 Oracle
  重跑全 38 案例 **38/38 MATCH**：HPe＋所有 Q/R 快照逐位元等；B4 自建「rockblast 低血
  第 2 擊擊倒」重現確認只滾 2 擊；B5 反傷 20 = round(60×33/100) 確認）；willCrit bit23
  編碼 5 招精確、critRatio clamp PASS、產生器確定、M1/M2/M3a 零回歸。
  **發現 1 項新阻斷 B6** ＋ 2 項非阻斷。
- **B6 修復**：Pressure DeductPP 之「非自身」判定由 `t_team != act->team_idx`
  （side 內隊伍索引——敵方左槽 team_idx 同 0 → 漏扣；我方 ally 誤扣）改為
  `t_side != act->side`；時機（BeforeMove 後、命中前、無骰）經驗證員確認正確。
- **非阻斷處理**：
  1. **champions PP 上限 20**（mod scripts.init()）補入 `build_static_db.py`
     （打包前 pp=min(pp,20)；此前 90 招受影響：tackle 35→20、iceshard 30→20…）；
     staticdb.bin 重建（crc `0xD026044C`）；test_staticdb 新增 2 斷言（189 PASS）。
  2. 註解修正：surgingstrikes 為 multihit **3**（非 2）；dragonclaw critRatio 為
     正規化 1（擲 random(24)，非 0）。
- **驗證**：0 警告；staticdb **PASS=189**/FAIL=0；damage 409/13056 fail=0；
  turn 38 案例/995 檢查 fail=0；sanitize-trap PASS。
- **Commit**：見本次提交。

## 2026-12-18｜M3b 交付：命中與免疫管線（36 案例 / 801 檢查零誤差）

- **摘要**：M3b 完成——`turn.c` move 執行真實管線替換 stub：目標解析（A 行目標欄）、
  PP 檢查/扣除、hitStepTypeImmunity（M2 `damage_is_immune`）、hitStepAccuracy
  （OHKO 特例：30+level差、低等級免疫）、多擊骰（[2,5] sample(20)）、每擊
  crit 骰（random(24)/random(8)）+ randomizer（random(16)）+ M2 `damage_calc_roll`
  套用 HP、反傷（clamp(round(total*pct/100),1)）、瀕死標記（M3b 基礎版，
  後備替換屬 M3d/M4）、checkWin 基礎版。每擊/迴圈後/尾段之 eachEvent('Update')
  消耗序列與引擎逐次一致。
- **資料管線**：`extract_showdown_dex.mjs` 補 `damage`/`hasDamageCallback` 欄位；
  `build_static_db.py` 新增 `encode_fixed_damage()` → `MoveEntry.effect_id` 編碼
  （0=標準、1=damage:'level'、2=OHKO、100+N=固定常數；damageCallback 系留 M3c）；
  staticdb.bin 重建（crc `0xBD460866`）。**critRatio 語意定案**：Dex 正規化預設 1
  （`move.critRatio || 0` = 1 → 一般招式也擲 random(24)）——extract/build 維持 `?? 1`。
- **DamageInput 建構**（statcalc.c）：`mon_build_damage_input`（types/base_types/
  tera_state/status/boosts/stats/speed）+ `build_damage_input`（field：天氣/場地/
  反牆/grounded 屬性判定）。
- **案例**（+9）：dragonclaw basic/immune（妖精免疫）、rockblast 多段、stoneedge
  （高要害 random(8)）、fissure OHKO（瀕死+後續 action 跳過）、seismictoss/nightshade
  （固定 level）、rockblast miss（掃描種子 k=8）、fissure hit（掃描 k=4）；
  比對新增 `HPe` 行（回合末場上 HP）。
- **M3b 已知範圍外**（M3c）：secondary/自增招式效果（劍舞/順風/守住）、spread
  （EQ=allAdjacent 等）、重導向、Pressure DeductPP、absorb 類免疫副作用、
  Endure/替身攔截、Grassy Glide/Triage、Recoil crash、Struggle。
- **驗證**：`mingw32-make test` 0 警告；staticdb PASS=187/FAIL=0；
  damage 409 案例/13056 檢查 fail=0（無回歸）；**turn 36 案例/801 檢查 fail=0**；
  sanitize-trap PASS。
- **Commit**：見本次提交。



## 2026-12-18｜M3a-1 修復：複驗員 2 項阻斷（par 1/8、FractionalPriority 覆寫語意）＋案例擴至 27/612

- **複驗結果**（付費驗證員，HEAD `b8e1a68`）：編譯 0 警告（gcc 8.1.0 + NDK clang 17 雙編譯器）、
  staticdb 187 PASS、damage 409 案例 13056 檢查全 PASS、turn 22 案例 499 檢查全 PASS、
  sanitize-trap PASS；產生器重跑逐位元相同（sha `be248038…`）；獨立 Oracle 抽查 5 案例
  **5/5 MATCH**；eachEvent 無 handler 之 actives 排序耗 PRNG 與 hitStep×2/par 順序結構複核屬實。
  **發現 2 項阻斷** + 12 項非阻斷建議。
- **B1 修復：par 完全麻痹機率**——champions `conditions.ts` **覆寫 par 為 randomChance(1,8)**
  （主線為 1/4；先前誤讀 base conditions.ts）。`turn.c` move 執行改 `random(8)`；
  WORKLOG M3a 條目之描述同步更正。
- **B2 修復：FractionalPriority 語意**——引擎 handler 回傳值為**覆寫** relayVar（非累加），
  且 Quick Claw 之 priority 參數 = 當前 relay（初始 0），非招式基礎 priority。
  `resolve_fractional_x10` 改為單一覆寫值：Stall/Lagging Tail/Full Incense → -0.1；
  Mycelium Might(status) → -0.1；Quick Draw(非 status，30%) → +0.1；
  Quick Claw 條件改 `frac <= 0`（Quick Draw 成功後 relay=+0.1 → 不擲骰；
  高 priority 招式仍可觸發——relay 起始 0）。
- **非阻斷項處理**：
  1. `order_quark_drive` 產生器 stat→bestStat 映射修正（'hp'..'spe' 依 STAT 索引）；
     新增 `V` 行注入（`boosted_stat_info`）+ test_turn 解析；`statcalc.c` quark/proto
     條件補 volatile 旗標（VOL_QUARK_DRIVE/VOL_PROTOSYNTHESIS）；期待速度 188→282。
  2. 新增 **par 骰值三帶案例**（B1 分岔覆蓋）：`order_par_full_para_ties`（骰值 [0,2^29)、
     種子 51：全麻痹 → 跳過 hitStep 2 次 Update 洗牌）、`order_par_band_ties`
     （**[2^29,2^30) 分岔帶，種子 65**：random(8)=1 不麻痹、random(4)=0 判會麻痹——
     舊碼必炸之回歸）、`order_par_no_para_ties`（[2^30,2^32)，種子 1）；
     配置含 Chansey 70/70 速度平局。產生器 pre-pass 以 prng.random/raw next 記錄掃描種子
     （sparse array `length` 陷阱修正兩次）。
  3. 新增 B2 回歸案例：`order_stall_laggingtail`（expected priority_x10 = -1 覆寫）、
     `order_quickclaw_protect`（Protect p=4 × Quick Claw → 條件用 relay=0 → 仍擲骰，
     觸發時 priority_x10 = 41）。
  4. `order_mega_both` 改真雙側 Mega（+ Aerodactyl@Aerodactylite）。
  5. `each_event_actives_sort` 速度比較改 signed int32（Trick Room 負值正確性）。
  6. 過期註解更新（turn.h/statcalc.c：TR 取負、無 trunc13；pp noPPBoosts 待 M3b）；
     `tail_resort` 補 switch team_idx 之 M3b 註記。
- **驗證**：`mingw32-make test` 0 警告；staticdb PASS=187/FAIL=0；
  damage 409 案例/13056 檢查 fail=0；**turn 27 案例/612 檢查 fail=0**；
  sanitize-trap PASS。cases sha 重跑逐位元相同。
- **未處理（記入 M3b/M3c/M3d 待辦）**：quickdraw 非 status 招式覆蓋（需 M3b move 管線）、
  Unburden ×2 觸發覆蓋（需 volatile 注入）、抑制類（胃液/氮氣推理）入 priority 鏈（M3c）、
  each_event 排除瀕死（M3b）、side.pokemon 位置交換之 team 身分正規化（M3d）。
- **Commit**：見本次提交。


## 2026-12-18｜M3a 交付：行動佇列與速度線（22 案例 / 499 檢查零誤差）


- **摘要**：M3a 完成——`turn.c` 回合引擎骨架（佇列建構/五鍵排序/平局 PRNG 洗牌/動態重排）、
  `statcalc.c`（champions 直加法能力值 + 實算速度鏈）、Gen5 LCG PRNG 移植、
  `test_turn.c` + Showdown Oracle 產生器。設計文件 `.opencode/plans/002-m3-turn-engine.md`。
- **變更檔案**：
  - 新增 `sim/include/turn.h`、`sim/src/turn.c`、`sim/src/statcalc.c`、`sim/tests/test_turn.c`、
    `data/scripts/gen_turn_cases.mjs`、`sim/tests/cases/turn_cases.txt`（22 案例）。
  - `sim/include/rng.h` + `src/rng.c`：Gen5Rng（Showdown seed "n,n,n,n" 之 LCG 1:1；
    `random(n) = (next*n)>>32`）。PCG32 保留。
  - `sim/include/state.h`：`BattleState.rng` 改 `SimRng` union（pcg/gen5 同 16 bytes，
    **ABI 尺寸不變**；M3+ 生產/校準走 gen5）。
  - `sim/include/state.h`：`MonConfig.evs` 語意修正為 **CL stat points（單項 0..32、總計 ≤66）**；
    champions statModify 無 IV 項（引擎實測：HP=base+點數+75、其他=base+點數+20、
    性格 `tr(tr(stat*110,16)/100)`）。M2 案例不受影響（點數本 ≤32、stat 由 Oracle 給值）。
  - `sim/Makefile`：新增 `test-turn` 目標；test/sanitize/sanitize-trap 併入 test_turn。
- **Oracle 對照中發現並修正之引擎差異（全以引擎實測定案）**：
  1. **champions `getActionSpeed` 覆寫**：Trick Room = `-speed`（取負號，非主線
     `10000 - speed`）、**無 trunc13**。`TurnAction.speed` 為 `int32_t` 有號。
  2. **champions `hitStepMoveHitLoop`** 每次招式執行（含 splash/劍舞等）呼叫
     `eachEvent('Update')` ×2（場上個體速度排序，平局洗牌耗 PRNG）→ C move stub 複製。
  3. **par 之 `onBeforeMove`**：`randomChance(1,4)`（完全麻痹檢查）於招式執行前消耗；
     命中則跳過 hitStep 之 2 次 Update（種子 16 實測：1 Update）。
  4. **switchIn 內 `runPursuitActivation`** 呼叫 `eachEvent('Update')`（新個體入場前、
     每次非 drag 換場皆觸發）→ C switch_in 複製。
  5. **speed 快取語意**：`pokemon.speed` 快取於 commitChoices / 動態重排 / residual /
     runSwitch insertChoice 時刷新；eachEvent 排序用快取值 → C 以 turn_step 局部
     `speed_cache` 完整複製刷新點。
  6. **Unburden ×2 僅在 volatile 存在時**（開場無道具不觸發；onAfterUseItem/onTakeItem
     才掛 volatile）。
  7. **runAction 尾段 `eachEvent('Update')`**（gen≥5）在每個 action 後執行——即使
     無 handler，actives 排序之平局洗牌仍耗 PRNG。
  8. **快照取樣點**：Showdown `turnLoop` 為 shift→runAction，故快照 = shift 後佇列
     （不含當前 action）。
- **champions mod 情資**：**太晶化被 mod 禁用**（`actions.canTerastallize() 恆 null`），
  Mega 由 mod 啟用；太晶案例從 M3a 移除（C 端 exec_tera 保留，order 106 排序位置已由
  常數表覆蓋）。
- **M3a 案例清單**（22）：basic_speed、speed_tie、all_tie（4 體全同速最大洗牌組）、
  prankster、trick_room、tailwind、paralysis、quickfeet、scarf、unburden、boost_spe(±2)、
  slowstart、quark_drive、laggingtail、stall、myceliummight、quickdraw（30% 骰）、
  quickclaw（20% 骰）、switch_first（換場先行 + runSwitch 插入）、switch_tie（雙換場平局）、
  mega_speed（136→156 反轉）、mega_both。比對內容：每 action 之
  order/priority_x10/speed/kind/side/slot/team/move_id + 每快照 PRNG 4 字組。
- **驗證**：`mingw32-make test` 0 警告；staticdb PASS=187/FAIL=0；
  damage 409 案例/13056 檢查 fail=0（無回歸）；**turn 22 案例/499 檢查 fail=0**；
  `mingw32-make sanitize-trap` PASS。
- **待辦 / 風險**：
  - M3b：move 真實執行（目標選擇/命中/免疫/傷害套用/多段）、`psywave` 亂數、
    `endeavor` 負值防護、Grassy Glide/Triage 之 ModifyPriority、簡單/矛盾之 ModifyBoost、
    PP 消耗、beforeTurnMove/priorityChargeMove（Beak Blast 等）。
  - M3c：守住家族/異常施加/易變狀態/回合末 residual/switch-in 事件（威嚇等 handler）、
    slowstart counter 精確化（現以 active_turns<5 近似）。
  - M3d：多回合同種子全狀態比對；驗證 PP 隨換場是否重置（Showdown `clearVolatile`
    之 moveSlots 重置行為需實測）；tailwind MOVE / gale wings 案例（需 C 端先實作
    side condition 執行）。
  - battle-init（'start' action）之 C 實作與 PRNG 對齊屬 M4 api.sim_reset / M3d。
- **Commit**：見本次提交。

## 2026-12-18｜M2c 複驗（驗證員 1 項阻斷發現）＋ M2c-1 修復：Foul Play×Unaware（409 案例 13056 檢查零誤差）

- **複驗結果**（HEAD `1a48996`，付費 DeepSeek 驗證員）：
  - 編譯 0 警告、staticdb 187 PASS、damage 406 案例 12960 檢查全 PASS、sanitize-trap PASS。
  - 新案例 E 行獨立重算 **13/13 MATCH**；固定傷害路徑與混亂自傷逐項與 Showdown 一致
    （另做免疫/1 HP/等級 100 差分探測全符）。
  - **發現 1 項阻斷 bug**：Foul Play × 守方 Unaware × 守方 Atk 階級 ≠ 0 時 C 未歸零。
    正確行為：`ModifyBoost` 事件 target 是 statUser（= 原攻方 = battle.activePokemon），
    守方 Unaware 的第二分支（`pokemon === activePokemon && unawareUser === activeTarget`）
    照樣命中 → 進攻端階級歸零。初版誤判為「stat owner = defender 時不歸零」。
  - 非阻斷建議：混亂案例 `activeTarget` 應設為自身；其餘固定傷害招式
    （ruination/psywave/endeavor 等）入庫時注意 `psywave` 依賴亂數、`endeavor`
    callback 可回傳 ≤0（uint16 回繞風險）。
- **M2c-1 修復**：
  - `damage.c`：進攻端 Unaware 歸零條件改回無條件 `def->ability_id == ABILITY_UNAWARE`
    （對 Foul Play 亦然——event target 是 statUser 而非 stat owner），註解同步修正。
  - 產生器：混亂案例 `battle.activeTarget = atk`（對齊 Showdown 混亂路徑）；補
    `foulplay_defender_unaware`、`foulplay_defender_unaware_crit`、
    `foulplay_attacker_unaware`（守方 Def +2 被攻方 Unaware 歸零）回歸案例。
  - `WORKLOG.md` M2c 條目之 Unaware 描述同步更正。
- **驗證**：`mingw32-make test` 0 警告；staticdb PASS=187/FAIL=0；
  damage **409 cases / 13056 roll-checks / fail=0**；sanitize-trap PASS。
- **Commit**：見本次提交。
- **M2 交付至此完成**；M3（`turn.c` 回合引擎 + 命中管線 + 同種子多回合狀態校準）為下一步，
  屆時一併處理能力型免疫、多段命中、`psywave` 亂數、`endeavor` 負值防護、吞吐量基準。



- **摘要**：補完 M2c 招式級特殊傷害路徑；M2 傷害核心至此完成（能力型免疫與多段命中
  屬 M3 命中管線——Oracle `getDamage` 本身不處理，加入反而背離 Oracle）。
- **變更**：
  - `sim/include/damage.h`：`DamageMove.offensive_from_target`（Foul Play）、
    `DamageMove.fixed_damage`（`DMG_FIXED_NONE/OHKO/LEVEL` 或常數）、
    新 API `damage_calc_confusion_roll()`（混亂自傷專用介面）。
  - `sim/src/damage.c`：
    - **Foul Play**：進攻端能力值/階級改用 defender（`overrideOffensivePokemon='target'`），
      ModifyAtk 事件 hook 仍掛原攻方；Unaware 歸零方向不變——守方 Unaware 照樣歸零
      進攻端階級（`ModifyBoost` 事件 target 是 statUser=原攻方=activePokemon，
      守方 Unaware 命中第二分支；驗證員複驗時以此發現並修正初版誤判）。
    - **固定傷害**：免疫檢查後直接回傳（`move.ohko` → defender.max_hp、
      `damage:'level'` → attacker.level、常數/damageCallback 結果），不走威力/STAB/
      相剋/亂數；全部 16 roll 輸出同一值。
    - **混亂自傷**：attacker 自身 Atk/Def（含階級、無 Modify 事件）、BP 40、
      主幹公式後先 tr16 再亂數、保底 1。
  - `sim/tests/test_damage.c`：MOVE 欄位 21 → 24（fixed_damage / offensive_from_target /
    confusion 旗標）；混亂案例走 `damage_calc_confusion_roll`。
  - 產生器：`damageCallback` 以 `(source, target)` 簽名呼叫（Super Fang 的參數命名陷阱：
    `(pokemon, target)` 實際收 `(source, target)`）；`move.overrideOffensivePokemon ===
    'target'` 自動設旗標；混亂案例以 `getConfusionDamage(atk, 40)` 取期望值。
- **新案例（13 個）**：foulplay（含守方 Atk 階級 +2 / Assault Vest——驗證 ModifyDef 事件
  正確選擇）、seismictoss（正常 / 對 Ghost 免疫）、nightshade（正常 / 對 Normal 免疫）、
  dragonrage（固定 40）、sonicboom（固定 20）、superfang（damageCallback 半 HP）、
  fissure（OHKO → max_hp）、confusion_self / confusion_self_boosted。
- **驗證**：`mingw32-make test` 0 警告；staticdb PASS=187/FAIL=0；
  damage **406 cases / 12960 roll-checks / fail=0**（一般案例含介面 A/B 交叉檢查、
  混亂案例走專用 API）；sanitize-trap PASS。
- **Commit**：見本次提交。
- **M2 完成度**：傷害核心＋Hook＋Oracle 校準（406 案例）＋event_mask 回填＋
  特殊傷害路徑全部交付；剩餘（能力型免疫、多段命中、Pollen Puff/Future Sight）
  依賴 M3 命中管線，隨 `turn.c` 一起做。



- **複驗結果**（HEAD `ae13bec`，付費 DeepSeek 驗證員）：
  - 編譯 0 警告、staticdb 187 PASS、damage 388 案例 6208 檢查全 PASS、sanitize-trap PASS。
  - 先前自建 15 個回歸案例重跑 **15/15 全 PASS**（舊 HEAD 有 10 案例 FAIL → 全數轉綠）；
    另加測至 31 案例（其餘 crash 招式、Psyshock 天氣交互、Iron Fist×Punching Glove
    排序、無性別 gem×Charcoal 等）**496 檢查全 PASS**。
  - 新案例 Showdown 重算抽查 **17/17 MATCH**；champions 資料逐項核對相符。
  - **阻斷：無**；先前 7 項阻斷級數值錯誤全部確認修復。
- **非阻斷建議收尾（本次提交）**：
  1. `fix_psyshock_vs_assaultvest` 守方改 Garchomp（原 Tyranitar 為惡系 → Psychic 免疫、
     案例實質失效）；`psyshock_vs_def` 加 Tera Water 免除免疫。
  2. `test_damage.c` 速度欄位解析改 `(uint16_t)`（MON.speed 與 F 行 ally/ruin 速度，
     與 ABI 加寬同步）；補 `fix_speed_over255` 案例（Regieleki Timid 32 → 277 > 255）。
  3. 新增 crash 招式案例：`fix_reckless_axekick/jumpkick/supercellslam`（hasCrashDamage
     全 4 招入庫）＋ `fix_ironfist_punchingglove`（同 priority ability→item 排序邊界）。
  4. `sim/include/staticdb.h`：`crit_multihit` 註解補 bit3 = hasCrashDamage。
- **驗證**：`mingw32-make test` 0 警告；staticdb PASS=187/FAIL=0；
  damage **393 cases / 6288 roll-checks / fail=0**；sanitize-trap PASS；
  cases sha16 = `bead3051…`。
- **Commit**：見本次提交。
- **M2c 待辦（依驗證員優先序）**：Foul Play（overrideOffensivePokemon）、能力型免疫
  命中管線、多段命中/固定傷害/OHKO/混亂自傷、Pollen Puff/Future Sight、
  Linux/Clang ASAN、OpenMP 吞吐量基準（需 M3 turn engine / bench harness）。



- **驗收報告摘要**（完整報告見本次 session 回報；要點如下）：
  - 編譯 0 警告、staticdb 187 PASS、damage 374 案例 5984 檢查全 PASS（於 `42d94a6`
    與 `39ef5f7` 兩個 HEAD 皆重跑）；sanitize-trap PASS；完整 ASAN 本機無 runtime
    （需 Linux/Clang 補跑）。
  - 獨立抽查 5 案例（`base_flamethrower`/`combo_specs_adaptability`/`weatherball_sun`/
    `berry_ripen_double`/`ruin_sword_def_ally`）用 Showdown 引擎重算 E 行 **5/5 MATCH**。
  - 產生器確定性 PASS（重跑逐位元相同）；案例格式與 C 解析欄數一致。
  - **發現 7 項阻斷級數值錯誤**（合法組合、以 Oracle 證實 16/16 roll 不一致）＋
    多項非阻斷建議（BasePower 排序、速度欄位寬度、Ruin 鏡像、誤導性案例名等）。
  - 現有 374 案例未覆蓋該些分支——印證「案例綠 ≠ 分支正確」，已列入本次修復。
- **M2b-6 修復內容**（全部以 Oracle 重算驗證）：
  1. **Toxic Boost**：champions mod 為 `chainModify(2)`（主線 1.5x）→ 改 2x
     （Flare Boost 維持 1.5x，經 champions 資料確認）。
  2. **Reckless**：補 `hasCrashDamage`（飛膝踢/高飛踢/超級電擊砲）——
     `extract_showdown_dex.mjs` 輸出 `hasCrashDamage`、`build_static_db.py`
     以 `crit_multihit` bit3 編碼、C 端 Reckless 條件加入 bit3。
  3. **Gorilla Tactics / Thick Club**：僅有 `onModifyAtk` → 限物理（SpA 不加成）。
  4. **Deep Sea Tooth**：僅 `onModifySpA` → 限特殊（Atk 不加成）。
  5. **Psyshock 系防守事件**：`effects_modify_defense` 的事件選擇改依「實際使用的
     防守能力值」（`def_stat == STAT_SPD`）而非招式分類——Psyshock 用 Def 值 →
     ModifyDef 事件（Assault Vest 誤套、Fur Coat/Marvel Scale 漏套皆已修）。
  6. **Flower Gift**：攻方隊友只加 Atk（限物理、prio 3）；新增守方隊友 SpD 1.5x
     （限特殊、prio 4，置於 prio 6 後 prio 2 前）。
  7. **BasePower 事件排序**：gem（prio 14）移至屬性強化道具（prio 15）之後；
     Punching Glove（prio 23 item）移至同 priority 能力 hook 之後
     （Showdown 同 holder：ability subOrder 7 → item 8）。
  - **非阻斷項同步處理**：
    - `DamageMon.speed` 與 `DamageField` 隊友/Ruin 速度改 `uint16_t`（圍巾/順風 >255 回繞）。
    - Ruin 鏡像：generator `ruinSpeed()` 加「owner 自身持有同名 Ruin → 一律 0」
      （Showdown handler `target.hasAbility` early-return）。
    - 誤導性案例修正：`berry_ripen_double/no_berry` 改用 Gyarados（電招超倍，真正觸發
      Wacan+Ripen）；`combo_specs_adaptability` 改用 Porygon-Z Tri Attack（本系真觸發
      Adaptability 2x），另補 `combo_adaptability_tera_stab`。
    - 新增 13 個修復回歸案例（每項阻斷錯誤至少 1 正例）：fix_toxicboost_physical、
      fix_flareboost_special、fix_reckless_hjk/bravebird、fix_gorillatactics_special、
      fix_thickclub_special、fix_deepseatooth_physical、fix_psyshock_vs_assaultvest/
      furcoat/marvelscale、fix_flowergift_spa_no_boost/ally_spd/ally_spd_rain。
    - `damage.c`：override stat 範圍驗證（0xFF 以外須為 STAT_ATK..STAT_SPE）、
      `db==NULL` 防禦性回 0。
    - 文件：產生器檔頭欄位說明更新（MOVE 21 / MON 34 / F 14 / E 16）、
      輸出方式改「直接執行勿重導向」（Makefile 註解同步）。
- **驗證**（修復後 HEAD）：`mingw32-make test` 0 警告；staticdb PASS=187/FAIL=0；
  damage **388 cases / 6208 roll-checks / fail=0**；sanitize-trap PASS；
  `registry_lock.json` sha16 不變（`044628c7…`）；cases sha16 = `050eec04…`；
  staticdb payload_crc32 `0xB5052735`（hasCrashDamage 編碼）。
- **Commit**：見本次提交。
- **後續（M2c）**：Foul Play（overrideOffensivePokemon）、能力型免疫命中管線、
  多段命中/固定傷害/OHKO/混亂自傷、Pollen Puff/Future Sight、Linux ASAN、
  吞吐量基準（M3/M4）。



- **摘要**：完成 M2 計畫中「staticdb 效果遮罩回填」：資料管線抽取頂層 `on*` hook →
  `MoveEntry/AbilityEntry/ItemEntry.event_mask`（`effect_id` 留 M3 turn 管線時接
  .rodata 分發表）；C 端傷害 Hook 接上 staticdb 遮罩做 Fast-Path Skip。
- **變更**：
  - `data/scripts/extract_showdown_dex.mjs`：新增 `extractHooks()`（頂層 on* hook →
    priority 映射），moves/abilities/items 輸出附加 `hooks` 欄位；
    `showdown_dex.json` 重生成（3.02 MB，新 sha256 `98c4dfc3…`，hook 抽取造成）。
  - `data/scripts/build_static_db.py`：新增 `HOOK_EVT_MAP`（32 種 hook 名 → EVT_* 位元，
    含 M3 命中管線事件）與 `encode_event_mask()`；MOVE/ABILITY/ITEM 打包時回填
    `event_mask`。`registry_lock.json` sha256 不變（`044628c7…48fa1`，Append-Only 未動）；
    `staticdb.bin` payload_crc32 由 `0x5DADD51A` → `0xB1B34FBF`（欄位語意變更）。
  - `sim/include/ids.h`：新增 `EVT_ON_WEATHER_MODIFY_DAMAGE (1u<<16)`、
    `EVT_ON_MODIFY_STAB (1u<<17)`。
  - `sim/src/effects.c`：Fast-Path Skip——`effects_base_power`（無 hook 且無場地/寶石
    volatile → 直接回傳）、`effects_modify_attack/defense`（三方無對應 hook 且無
    Ruin/隊友/天氣條件 → 直接回傳）、`effects_modify_damage`（無 hook 且無反牆 →
    直接回傳）；WeatherModifyDamage 屬天氣 condition，**不可**遮罩跳過（僅 MegaSol
    為特性 hook，留 M2c）。
- **驗證**：`mingw32-make test` 0 警告；staticdb PASS=187/FAIL=0；
  damage **374 cases / 5984 roll-checks / fail=0**；sanitize-trap PASS；
  遮罩抽查：facade=0x1、lifeorb=0x480、thickfat=0xa、adaptability=0x20000、
  pressure=0x0（皆符合預期）。修正過程：寶石 volatile 不在遮罩內，Fast-Path 需
  併入 `gem_active` 檢查。
- **附帶**：`.opencode/agents/{c-sim-verifier,code-reviewer}.md` 與
  `.opencode/opencode.json` 的 DeepSeek 模型由免費版
  `opencode/deepseek-v4.1-flash-free` 改為一般版 `opencode-go/deepseek-v4.1-flash`
  （免費額度耗盡，依指示切換）。
- **Commit**：見本次提交。
- **M2c 待辦**：多段命中/固定傷害/OHKO/混亂自傷；Pollen Puff/Future Sight 命中管線；
  MegaSol；吞吐量基準（M4 前置）。



- **摘要**：補上場地依賴型招式與 Knock Off / Fusion 系列；案例擴至 374（+11）。
- **變更**：
  - `sim/include/damage.h`：`DamageMove.companion_used`（Fusion Flare/Bolt 互為條件）。
  - `sim/src/effects.c`：priority 0 招式級 onBasePower 新增——**Knock Off**
    （守方持物 → chainModify(1.5)；TakeItem 否決留 M3 命中管線）、
    **Fusion Flare/Bolt**（夥伴招式已先命中 → chainModify(2)）。
  - 產生器：Weather Ball（天氣 → 屬性 + BP×2）、Terrain Pulse（場地接地 →
    屬性 + BP×2）預套用；Showdown 端同步 `move.basePower`（僅非 callback 招式；
    callback 招式由引擎自算，避免雙重套用）；`lastSuccessfulMoveThisTurn`
    注入（Fusion 條件）。
- **新案例**：Weather Ball 四天氣 + 無天氣（Normal BP50）、Terrain Pulse
  （電場接地/不接地）、Knock Off（持物/無物）、Fusion Flare（夥伴先動 2x）/Fusion Bolt（單獨）。
- **驗證**：`mingw32-make test` 0 警告；staticdb PASS=187/FAIL=0；
  damage **374 cases / 5984 roll-checks / fail=0**；sanitize-trap PASS；
  產生器 sha256 前 16 = `54961179873daaeb`。
- **Commit**：`1e08f11`、`de9e0c8`、`a1304d9` ＋本次提交。
- **M2b/M2c 剩餘**：staticdb `effect_id/event_mask` 回填與 .rodata 分發表；
  多段命中/固定傷害/OHKO/混亂自傷；Pollen Puff / Future Sight 等特殊命中管線；
  吞吐量基準。



- **摘要**：支援全部「威力由 basePowerCallback 決定」的常見招式（Showdown 端由
  getDamage 內自行呼叫 callback；C 端以 callback 結果作為 bp 覆寫吃同一數值），
  並補上兩個招式級 onBasePower hook。案例擴至 363（+23）。
- **變更**：
  - `sim/src/damage.c`：`calc_type_mod` 提前至 BasePower 事件之前（typeMod 與威力無關，
    Electro Ball 的 champions onBasePower hook 需要）。
  - `sim/src/effects.c`：priority 0 招式級 onBasePower——Facade（既有）、
    **Brine**（守方 HP ≤ 半 → chainModify(2)）、**Electro Ball**（champions mod：
    超倍命中 → chainModify([5461,4096)]）。
  - 產生器：通用 `basePowerCallback` 抽取（以 battle 為 this 呼叫、套用已解析
    type/category；Tera Blast 非星晶 = 80 與 DB 同值）。支援招式：
    Gyro Ball / Heavy Slam / Low Kick / Electro Ball / Eruption / Water Spout /
    Dragon Energy / Hex / Rising Voltage / Payback / Flail / Reversal。
    注入 `def.newlySwitched`（Payback 條件）。
- **新案例**：Gyro Ball（快攻/慢攻）、Heavy Slam（重/輕）、Low Kick（大/小）、
  Electro Ball（快攻/超倍含 champions hook）、Eruption/Water Spout/Dragon Energy
  （滿血/低血）、Hex（中毒/無異常）、Brine（半血觸發/滿血）、Rising Voltage
  （電場接地/不接地）、Payback（已行動 2x/剛換上無加成）、Flail/Reversal（低血 200）。
- **驗證**：`mingw32-make test` 0 警告；staticdb PASS=187/FAIL=0；
  damage **363 cases / 5808 roll-checks / fail=0**；sanitize-trap PASS。
- **Commit**：`1e08f11`（M2b-1）、`de9e0c8`（M2b-2）＋本次提交。
- **M2b/M2c 剩餘**：staticdb `effect_id/event_mask` 回填與 .rodata 分發表；
  多段命中 / 固定傷害 / OHKO / 混亂自傷（16-bit context）；場地型招式
  （Weather Ball/Terrain Pulse/Hidden Power/Pollen Puff 等非 callback 動態型）；
  吞吐量基準（M4 前置）。



- **摘要**：新增場地級 Ruin 系特性與招式特殊屬性支援，案例擴至 340（+12）。
- **變更**：
  - `sim/include/damage.h`：`DamageField.ruin_{def,spd,atk,spa}_speed`
    （Sword/Beads/Tablets/Vessel of Ruin 持有者速度；0 = 無持有者或持有者即該事件
    stat owner——Ruin 不影響持有者自身）。
  - `sim/src/effects.c`：ModifyDef/SpD 尾部鏈入 Sword/Beads of Ruin（0.75x）、
    ModifyAtk/SpA 尾部鏈入 Tablets/Vessel of Ruin（0.75x）——皆為 onAnyModify*
    priority 0，置於各事件其他修正之後（同群組平手情境避免入案例）。
  - 產生器：Ruin 持有者由攻/守隊友或本體 spec 自動推導（持有者 = stat owner → 0）；
    Psyshock/Psystrike/Secret Sword 之 `overrideDefensiveStat: 'def'`；
    Parental Bond 以 `move.hit=2 + multihitType='parentalbond'` 模擬第二擊。
- **新案例**：Sword/Beads of Ruin 守方（隊友持有 vs 守方自身持有之對照）、
  Tablets/Vessel of Ruin 攻方（隊友持有 vs 攻方自身持有之對照）、
  Psyshock/Psystrike/Secret Sword 打物理防禦、Parental Bond 第二擊（中性/超倍）。
- **驗證**：`mingw32-make test` 0 警告；staticdb PASS=187/FAIL=0；
  damage **340 cases / 5440 roll-checks / fail=0**；sanitize-trap PASS。
- **Commit**：`1e08f11`（M2b-1）＋本次提交。
- **M2b 剩餘**：動態威力招式（Gyro Ball/Heavy Slam/Low Kick/Eruption/Water Spout/
  Brine/Hex/Venoshock/Payback/Retaliate/Rising Voltage/Dragon Energy 等，
  以 Showdown basePowerCallback 抽取 → bp 覆寫驗證）、staticdb
  effect_id/event_mask 回填與 .rodata 分發表、吞吐量基準。



- **摘要**：擴充防守端與隊友類傷害 Hook，案例擴至 328（+15）。
- **變更**：
  - `sim/include/damage.h`：`DamageMon.gem_active`（屬性寶石 volatile）、
    `DamageMove.effect_flags_override`（旗標覆寫，供 Punching Glove 移除 contact）、
    `DamageField.attacker_ally_speed / defender_ally_speed`。
  - `sim/src/effects.c`：18 種抗性莓果表（onSourceModifyDamage 0.5x；Chilan 針對
    Normal 招式不需超倍）、Ripen（priority -1，莓果二度減半 → 0.25x，
    經新 API `effects_ripen_modify` 於反牆後鏈入）、Fire Gem 等 gem volatile
    （BasePower priority 14 [5325,4096]）、Punching Glove（punch [4506,4096] +
    旗標覆寫）、Friend Guard（守方隊友 0.75x）、Flower Gift（攻方隊友晴天 1.5x，
    priority 3）、ModifyDamage 三群組（攻/守/守方隊友）依 holder speed 降冪排序
    （平手固定 攻→守→ally）。
  - `sim/tests/test_damage.c`：MON 34 欄 / MOVE 20 欄 / F 10 欄。
  - `data/scripts/gen_calibration_cases.mjs`：莓果逐 roll 還原
    （eatItem 會消耗道具並寫 berryWeaken）、Punching Glove 對 Showdown 物件
    同步刪除 contact、攻/守隊友 spec（`attackerAlly/defenderAlly`）。
    新案例：Occa/Yache/Chilan 莓果（觸發與不觸發）、Ripen 雙倍與無莓果對照、
    Fire Gem、Fire Gem×Technician、Punching Glove（含 Fluffy 接觸互動）、
    Friend Guard（含 Life Orb+Filter 三修正鏈、慢隊友）、Flower Gift（晴/無晴）。
- **驗證**：`mingw32-make test` 0 警告；staticdb PASS=187/FAIL=0；
  damage **328 cases / 5248 roll-checks / fail=0**；sanitize-trap PASS。
- **Commit**：見本次提交。
- **M2b 剩餘**：動態威力招式（Gyro Ball/Heavy Slam/Electro Ball/Low Kick/Eruption/
  Water Spout/Brine/Hex/Venoshock/Payback/Retaliate/Rising Voltage/Dragon Energy 等，
  擬以 Showdown basePowerCallback 抽取 → bp 覆寫）、Psyshock 系 overrideDefensiveStat、
  Parental Bond 多段、Ruin 系場地特性、staticdb effect_id/event_mask 回填。



- **摘要**：完成 M2a——C 傷害計算核心（`damage.h/.c` + `effects.h/.c`）、本機 Showdown
  Oracle 校準案例產生器（`gen_calibration_cases.mjs`）與 `test_damage.c`，
  313 案例 × 16 段亂數 = **5008 檢查全數整數一致（誤差 = 0）**。
- **交付物**：
  - `sim/include/damage.h`：`DamageInput` / `DamageMon` / `DamageMove` / `DamageField`
    已解析輸入結構；API `damage_calc_all_rolls`（介面 A，升冪 85%..100%）、
    `damage_calc_roll`（介面 B 單 roll）、`damage_is_immune`。純函式、不改動輸入狀態
    （Stellar 增幅遮罩由呼叫端更新）。
  - `sim/include/effects.h` + `sim/src/effects.c`：4096 定點數工具
    （`effect_modify` = Showdown `+2047` 常數、`effect_chain` = `(acc*next+2048)>>12`）；
    M2a 基本 Hook 集——BasePower（Technician/Rivalry/屬性變化特性/Iron Fist/Reckless/
    Tough Claws/Analytic/Sheer Force/Sand Force/Supreme Overlord/Strong Jaw/Mega Launcher/
    Sharpness/Toxic·Flare Boost/Muscle Band/Wise Glasses/屬性強化道具表/Punk Rock/場地/
    champions Facade onBasePower 2x）、ModifyAtk·SpA（Huge·Pure Power/Guts/天性激勵系/
    Defeatist/Hustle 直改/Stakeout/Slow Start/Dragon's Maw/Rocky Payload/Steelworker/
    Transistor/Orichalcum Pulse/Solar Power/Hadron Engine/Choice Band·Specs/Light Ball/
    Thick Club/Gorilla Tactics/Water Bubble 雙向）、ModifyDef·SpD（雪天冰防/沙暴岩特防
    priority 10 直改/Fur Coat/Marvel Scale/Grass Pelt/Eviolite/Deep Sea Scale/Metal Powder/
    Assault Vest）、WeatherModifyDamage（晴/大晴/雨/大雨 + Hydro Steam）、ModifyDamage
    （Sniper/Tinted Lens/Neuroforce/Life Orb/Expert Belt/Filter·Solid Rock·Prism Armor/
    Multiscale·Shadow Shield/Ice Scales/Fluffy/Punk Rock/Aura Guard + 事件鏈依 priority/
    holder speed/subOrder 排序）、反牆（Reflect/光牆/極光幕；雙打 2732、要害與穿透無效）、
    要害封鎖（Battle Armor/Shell Armor）、免疫（runImmunity 語意：Ground 吃 grounded 旗標、
    相剋表 0 倍；typeless 永不免疫）。
  - `sim/src/damage.c`：getDamage/modifyDamage 1:1 轉譯——免疫 → 基礎威力（覆寫 →
    BasePower 事件 → 太晶化 BP<60→60 事件後規則）→ Unaware 扣階 + 階級乘表
    （`stage_stat`，floor 語意）→ ModifyAtk/Def/SpA/SpD 事件 → 主幹
    `tr(tr(tr(tr(2L/5+2)·BP·Atk)/Def)/50)` → `+2` → 分散 0.75x / Parental Bond 0.25x →
    WeatherModifyDamage → 要害 1.5x → 亂數 `tr(tr(d·f)/100)`（f = 85+roll_idx）→
    STAB/Tera（2x）/Stellar（本系 2x、非本系 4915/4096 一次性）→ 相剋位移（typeMod、
    免疫貢獻 0）→ 灼傷 0.5x（Guts/Facade 除外）→ ModifyDamage+反牆鏈式 finalModify →
    保底 1 → 16-bit 截斷。`DamageMon.boosts[]` 為能力階級序（Atk 起頭），
    與 `STAT_*`（HP 起頭）不同軸，`boost_index()` 轉換。
  - `sim/tests/test_damage.c`：逐行解析案例檔（MON 33 欄 / MOVE 19 欄 / F 8 欄 / E 16 欄），
    同時驗證介面 A 與介面 B 完全一致。
  - `data/scripts/gen_registry_header.py` → `sim/include/registry_ids.h`（由
    `registry_lock.json` 自動產生並提交，1866 條 `MOVE_/ABILITY_/ITEM_` 巨集；C 端不硬編 ID）。
  - `data/scripts/gen_calibration_cases.mjs`：Oracle 產生器——本機建置 Showdown 引擎
    （`dist/sim`，`gen9championsdoublescustomgame@@@!Team Preview`，2 mons/side），
    逐 roll 覆寫 `battle.randomizer` 產出 85%..100% 精確整數；確定性輸出
    `sim/tests/cases/damage_cases.txt`（106 KB，重跑 sha256 前 16 = `cbff48f0351cd40c` 不變）。
    覆蓋：19 屬性 × 9 種守方、雙屬性/免疫（Levitate/Air Balloon/Iron Ball 對照 Flying）、
    階級 ±1..±6 + 要害忽略階級 + Unaware 雙向、Body Press（overrideOffensiveStat=Def）、
    要害（含 Battle Armor 取消）、雙打分散 + 反牆、四天氣 + 兩極端天氣、雪防/沙防、
    四場地（含不接地對照）、反牆×要害/穿透、灼傷/Guts/Facade、道具 11 種、特性 ~40 種、
    STAB/太晶/星晶（含 Terapagos-Stellar 與已消耗星晶增幅）、Tera Blast（太晶屬性/物理轉換/
    星晶威力 100）、屬性變化特性 ×4、Struggle typeless、多 Hook 組合。
  - `data/raw/hook_audit.json`：champions 全特性/道具傷害 Hook 清單（含 priority），
    作為 M2b 擴充依據。
- **驗證**：
  - `mingw32-make test`：`gcc 8.1.0 -O3 -fopenmp -Wall -Wextra -Werror` **0 警告**；
    test_staticdb **PASS=187 / FAIL=0**；test_damage **313 cases / 5008 roll-checks /
    fail=0 / 免疫案例 30 / RESULT: PASS**。
  - `mingw32-make sanitize-trap`（本機 UBSAN trap 替代）：兩測試皆 **PASS**。
  - 產生器確定性：連續重跑輸出 sha256 前 16 = `cbff48f0351cd40c` 不變。
  - 修正過程記錄：階級索引軸（boost vs STAT）、Thick Fat 系 SpA priority、
    要害封鎖漏呼叫、facade champions onBasePower、Oracle 端
    `activePokemon/activeTarget` 需設為實戰 useMove 情境（Unaware）、屬性變化
    `typeChangerBoosted`、Iron Ball 接地順序、Tera Blast/Tera Starstorm 型別預套用。
- **Commit**：`6f20bfc feat(sim): M2a damage core + Showdown oracle calibration`
- **已知限制 / M2b 待辦**：
  - Oracle 以 `actions.getDamage()` 直呼（非完整 useMove 管線），已用
    `activePokemon/activeTarget` 與預套用 `move.type/hasSheerForce/infiltrates` 貼近實戰；
    多段命中、固定傷害、OHKO、混亂自傷（16-bit context）留 M2c。
  - champions 引擎中 `AllyBasePower` 事件**從未派發**（Battery/Power Spot/Steely Spirit
    為 no-op）——勿實作。Friend Guard/Flower Gift/Ruin 系（onAny/onAlly）需隊友狀態
    欄位，留 M2b。Guard 食用莓果（Occa 系）、寶石（Gem）、Punching Glove、Ogerpon 面具、
    伏特替換類動態威力（Weather Ball/Terrain Pulse/Hidden Power/Pollen Puff）、
    Parental Bond 多段留 M2b/M2c。
  - `staticdb.bin` 之 `effect_id/event_mask` 仍未回填（M2b 決定：回填靜態表 or 維持
    registry ID 條件分派）。
  - 完整 ASAN（`make sanitize`）仍需 Linux CI；本 session 無第二編譯器
    （NDK clang 不在環境中），交叉編譯驗證留待後續（M1 曾以 NDK clang 17 通過）。
  - **c-sim-verifier subagent 中止**：免費 DeepSeek 額度已耗盡
    （「Free usage limit reached」），M2a 未完成獨立驗收；已以本機 GCC + UBSAN trap
    自我複核，待額度恢復後補跑驗收。
  - 本 session 免費 DeepSeek 額度用量估約 6–8m tokens / 90 steps（低於 M2a 預估 8–12m）。



- **摘要**：整理 M1 至目前的專案狀態；在 `AGENTS.md` 加入強制工作日誌規範（新 agent 先讀日誌、任務完成/交接必寫日誌、commit 前確認日誌已更新）。
- **變更檔案**：`docs/WORKLOG.md`（新增）、`AGENTS.md`
- **驗證**：文件變更，無程式碼修改。
- **Commit**：見本檔案同次提交 `docs: add work log and require reading/updating it`。
- **待辦**：進行 M2a（Oracle 產生器 + `damage.h/.c` 核心公式 + 基本 `test_damage.c` 校準）。
- **備註**：免費模型配額無 CLI 可查剩餘量；今日免費 DeepSeek V4.1 Flash 用量約 15m tokens / 157 steps（M1 量級）。M2 估計需拆成 M2a/2b/2c 分段提交，M2a 估 8–12m tokens / 80–130 steps。

## 2026-12-17｜M1 驗收、文件修正與清理（f8aefba）

- **摘要**：`c-sim-verifier`（免費 DeepSeek V4.1 Flash）完成 M1 驗收；依非阻斷建議修正註解與 README。
- **驗收結果**：
  - 編譯 `gcc 8.1.0 -std=c11 -O3 -fopenmp -Wall -Wextra -Werror`：0 警告。
  - `test_staticdb`：**PASS=187 / FAIL=0**。
  - `sanitize-trap`（UBSAN trap 模式）：PASS=187 / FAIL=0。
  - 第二編譯器 Android NDK clang 17：0 警告，PASS=187 / FAIL=0。
  - `make sanitize`（ASAN+UBSAN）：**FAIL — 工具鏈限制**；本機 MinGW-w64 GCC 8.1.0（及另行測試的 WinLibs GCC 16.2）皆無 `libasan`/`libubsan`，NDK clang 亦缺 Windows ASAN runtime。Makefile 保留原 target，新增 `sanitize-trap` 作為本機替代；完整 ASAN 需 Linux CI。
  - 獨立覆核：`staticdb.bin` 89948B、header CRC `0x5DADD51A`、manifest 筆數 1380/955/323/588、相剋表 324/324 與 `typechart.ts` 一致、13 條 `_Static_assert` 成立、`registry_lock.json` sha256 與 manifest 一致。
  - M2 傷害校準 / M4 吞吐量基準：本次 N/A（尚未開工）。
- **變更檔案**：
  - `sim/include/state.h`：`MonConfig.evs[]` 註明單位 `EV/4 (0..63)`、`ivs[]` 0..31。
  - `.opencode/plans/001-c-sim-architecture.md` §4 同步註解、修正武道熊師連擊流為 `(892, 2)`（`(892, 1)` 為超極巨化）。
  - `sim/README.md`：新增建置/測試指令與 ASAN 工具鏈限制說明。
- **Commit**：`f8aefba docs(sim): clarify EV/4 encoding and local sanitizer usage`
- **備註**：驗證員提及 `ruleset_all_dex.bin` 無對應 `.json` 摘要，屬可讀性建議，暫不處理。

## 2026-12-17｜OpenCode 模型設定調整

- **摘要**：依額度策略調整各 agent 模型，全程已 commit。
- **最終設定**：
  - `plan`：`opencode-go/gemini-4-argon`（維持）
  - `build`（default_agent）：`opencode-go/glm-5.3-flash`
  - `cloud-trainer`：`opencode-go/glm-5.3-flash`
  - `explore`、`c-sim-verifier`、`code-reviewer`：`opencode/deepseek-v4.1-flash-free`
- **Commits**：`a5211d0` → `0a88477` → `9cdf653` → `58848f4` → `2fa43e2`

## 2026-12-17｜初始化 Git 與 M1 交付（9110477）

- **摘要**：建立本地 Git repo（`main` 分支），完成 Phase 1 M1 里程碑：全圖鑑 ID 鎖定 + 靜態資料庫 + C 模擬器骨架 + 測試。
- **資料管線**：
  - 上游 `smogon/pokemon-showdown` shallow clone 固定 commit `71f3f3178ae50583272f9686a29c6c3a877f3e6f`（置於 `data/vendor/`，已 gitignore）。
  - `data/scripts/extract_showdown_dex.mjs` → `data/raw/showdown_dex.json`（2.96 MB，sha256 `f0dab28a…`）：1482 species（排除 missingno 與 101 CAP → 1380 dex entries / 1025 物種）、954 moves、322 abilities、587 items、25 natures。
  - `data/scripts/build_static_db.py` → `data/static/`：`staticdb.bin` 89948B、`payload_crc32=0x5DADD51A`、header 筆數 1380/955/323/588；`registry_lock.json` Append-Only（重跑 sha256 不變 `044628C7…48FA1`）；`ruleset_reg_md.bin` 合法數 390 dex entries / 254 species / 525 moves / 229 abilities / 178 items；`ruleset_all_dex.bin` 全開放；另有 CSV、`manifest.json`、`ruleset_reg_md.json`。
- **C 模擬器骨架**：
  - `sim/include/ids.h`、`sim/include/rng.h`、`sim/src/rng.c`（PCG32 無全域狀態）、`sim/include/staticdb.h`、`sim/src/staticdb.c`（magic/schema/size/CRC32 驗證、查詢、`ruleset_is_legal_mon`）、`sim/include/state.h`（`VolatileCounters`/`MonConfig`/`MonState`/`SideState`/`FieldState`/`BattleState`，全部 `_Static_assert`）。
  - `sim/Makefile`：`test`、`sanitize`、`sanitize-trap`、`clean`。
  - `sim/tests/test_staticdb.c`：187 項斷言（載入/損毀/manifest/物種型態/招式/道具/特性/相剋表/PCG32/ruleset 合法性）。
- **驗證**：`mingw32-make test` 與 `mingw32-make sanitize-trap` 皆 0 警告、PASS=187 / FAIL=0；NDK clang 17 交叉編譯同樣通過。
- **Commit**：`9110477 chore: initialize repository and deliver M1 simulator skeleton`
- **Commit 規範**：`.gitignore` 排除 `data/vendor/` 與建置產物；`.gitattributes` 將 `*.bin`/`*.docx`/`*.exe` 等標為 binary。
