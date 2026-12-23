# deploy/ — 部署與實戰介面

```
onnx/        導出的權重（reg_md_ots.onnx、reg_md_cts.onnx，INT8/FP16 量化）
inference/   C + ONNX Runtime 本地推理引擎（單次推理 2–8 ms 目標）
showdown/    Showdown WebSocket 客戶端（登入、挑戰、Team Preview、下指令）
expectimax/  1–2 回合深度受限 Expectimax / MCTS 搜尋層（Phase 3）
eval/        Phase 2.5 可重現胜率評估（ONNX×C 模擬器）
```

## Showdown 天梯客戶端（`deploy/showdown/`）

- `python deploy/showdown/play.py --onnx bc_v32.onnx --format
  gen9championsvgc2026regmd --pool data/static/meta_teams_ots.json
  --team-index 0 --games 1 --out data/raw/showdown_live/live.jsonl`
- 流程：WebSocket 登入（`PS_USERNAME`/`PS_PASSWORD` 或 Guest）→ `/utm`+
  `/search` → `|/acceptopenteamsheets` 請求 OTS → 以 `parse_replay`+
  `replay_to_sim` 重建每回合 C 狀態（`live_prefix=True`）→ `OnnxPolicy`
  （obs_blend W=1.0）決策 → 以 Showdown request JSON 過濾合法動作（bring-4、
  disabled/PP）並轉 `move/switch/team` 指令 → 對局結束寫出 replay JSONL。
- Mega 時機：`--mega-mode prior`（預設，招式條件式人類時機先驗
  `data/static/mega_timing_prior_v1.json`；Protect/Detect 等保留 Mega）、
  `head`（mega head logit>門檻）、`always`（診斷）／`off`；支援
  `canMegaEvo/X/Y` → ` mega/megax/megay`。
- 細節、本地 master 伺服器整合測試與已知限制見 `deploy/showdown/README.md`。

## 正式推論策略模組（`deploy/inference/policy.py`）

- `OnnxPolicy(onnx_paths, is_ots=True, target_mode="obs_blend",
  damage_weight=1.0)`：封裝 ONNX greedy（支援多模型 logits 平均、偵測
  `move_damage` 輸入並餵入 `sim.move_damage_features`）、`sim.legal_actions`
  遮罩、`obs_blend` 1-ply 目標重排（只用 encode 觀測＋moves.csv/typechart）。
- `pol.choose_actions(sim, state, side, rng)` 回傳雙打兩槽 action dict（格式同
  `eval_meta`／`bindings.JointAction` 欄位），與 `eval_meta.choose_policy`
  在同狀態／同 seed 下 action 完全一致（OTS/CTS 皆驗證 parity）。
- 推薦設定：v27 ONNX + `is_ots` 依對局模式 + `target_mode="obs_blend"`、
  `damage_weight=1.0`（meta 池對純 target head：OTS 65%／CTS 61%）。
- **Official OTS 推論設定（2026-12-24）**：`v49a_e2.onnx` +
  `deploy/expectimax/search_configs/rollout4_sampled.json`（sha256
  `d8074d8e...`；payoff=rollout、rollout_count=4、opp_first_action=sampled）。
  Plan 011 推廣 gate：G1–G5/G7 通過，G6 延遲/health 通過但 tactic 量測集
  `rollout_unfinished` 8/216=3.70% 高於原門檻（全數為 `last_respects`
  的 30 回合 horizon cutoff；正式 G1 eval 0/226,480、G3 0/3,440），
  **使用者 2026-12-24 明示 waiver**（不改門檻/config）。confirmatory OTS
  4,096 場 wr .6018 CI [.5867,.6167]、tactic matrix 20/27、search_harm 0、
  人類 OTS ≥1300（31 場/683 slots，小樣本限制）non-inferiority 內、live
  parity tests 17/33 OK。code-reviewer B1–B3/N1–N7 已修正（見
  `docs/DIAGNOSTICS.md` §7.62）。**程式庫 `OnnxPolicy` 預設仍為
  `shallow_search=False`**（保留舊 baseline 再現性）；正式部署/eval 必須
  明確傳入 `--shallow-search-config`（live：`play.py`；離線：
  `eval_cross_team.py --shallow-search --search-config`）。live ranked games
  仍凍結，未經同意不送出。
- **通用機制戰術評分（`deploy/inference/mech.py`，預設開啟）**：
  `OnnxPolicy(tactical_scoring=True, tactical_action_weight=3.0)` 只使用
  `sim.encode` 可見觀測＋靜態招式/特性/道具表（OTS/CTS 同一套、不洩漏 CTS
  未揭示欄位），為一般機制加上有界分數而非硬禁用動作：
  - 隊友/自身觸發（Weakness Policy、Justified、Storm Drain、Water Absorb、
    Flash Fire、Thermal Exchange 等）與致死傷害保護；
  - Good as Gold / Soundproof / Bulletproof 等招式被封鎖時的負分；
  - 低 HP Protect（含連續使用成功率衰減）、Wide Guard／Quick Guard、
    Follow Me／Rage Powder、Helping Hand 的預估效益；
  - 受威脅且換入可降低可見 incoming damage 的換人加分。
  所有合法動作與 target（含 ally target）皆保留；可用 `--no-tactical`
  （`eval_cross_team.py` / `tactic_matrix.py`）做 ablation。`FakePolicy` 等
  未走 `OnnxPolicy.__init__` 的測試子類別 fallback 為關閉，維持舊行為。
  - **Opt-in 機制 target 策略（預設關閉，保持 legacy parity）**：可透過
    `tactical_weights` / `eval_cross_team.py --cand-tactical-weights` 設
    `trigger_target_bias>0` + `mega_trigger_enabled=1`；只在 visible
    beneficial ally trigger（benefit>=0.5）、非 lethal、低自傷 ds<=0.30
    且先制招 priority>=1 時加 bounded prior，並支援 visible Mega ability
    trigger（species/forme/mega stone + side mega-used flag）。`rare_tactic_eval.py`
    另回報 deployed `tactical_target_recall/tactical_mech_target_recall`。

## 對局檢討 CLI（Phase 2.6 MVP；`deploy/analyze/review_replay.py`）

- 用法：`python deploy/analyze/review_replay.py <replay.json|jsonl.gz>
  --onnx deploy/onnx/reg_md_v27.onnx --perspective p1 [--replay-id ID]
  [--is-ots auto|1|0] [--max-turns N] [--out report.md]`
- 流程：`parse_replay` → `replay_to_sim.simulate_replay(resync, EV0 近似)`
  → 每回合 `sim.encode` → v27 ONNX（curated 多模型平均）→ 計算實際動作機率/
  排名、模型 top-k 替代動作、C `sim_damage_preview` 傷害/命中預覽與
  `obs_blend` 搜尋建議 → 輸出 Markdown（摘要、逐回合表、依差異排序關鍵回合）。
- 已測：OTS 與 CTS replay 皆可產生報告（`status=ok`、10–12 回合）；CTS 報告
  標註未揭示欄位近似、傷害預覽僅供參考。

## 組隊工具 MVP（`deploy/teambuilder/eval_team.py`）

- 用法：`python deploy/teambuilder/eval_team.py --team my_team.json
  --onnx deploy/onnx/reg_md_v27.onnx --matchups 20 --ots 1 [--out report.md]`
  或 `--team-packed-file team.txt`（Showdown packed showteam 字串／replay
  `|showteam|` 行）。
- `--team` JSON：6 隻 set（`species,item,ability,moves,nature,evs`；evs 可省
  → assume 0）。評估方式：自 meta 池 437 隊抽對手與隨機首發，我方預設首發
  前兩隻（`--user-leads` 可改），每 matchup 打側別對稱 2 場；雙方以
  `OnnxPolicy(v27, obs_blend W=1.0)` 對戰，輸出勝率 JSON／Markdown。
- 已測：以 bo3 首場 p1 showteam 為隊伍、3 matchups（6 場）→ 6–0 報告正常。

## CTS 資訊差 tech 評估（`data/scripts/build_cts_tech_pool.py`＋`deploy/eval/eval_cts_tech.py`）

- `build_cts_tech_pool.py` 產生 `data/static/cts_tech_teams_v1.json`：3 個 CTS
  scenario——`tech_wp_aj`（Weakness Policy/Weak Armor Armarouge＋Aqua Jet
  Primarina）、`control_no_aj`（同隊但 Primarina 改 Calm Mind）、
  `tech_wp_aj_av`（Assault Vest＋Aqua Jet 變體）；其餘 4 隻取自合法 meta pool。
- `eval_cts_tech.py --a A.onnx --b B.onnx --matchups N --ots 0`：fixed tech 隊
  首發 0/1，對手自 meta pool 抽隊與首發；每 matchup 2 場（A/B 各持 tech 隊
  side0 一次），雙方 OnnxPolicy(v27 系列＋obs_blend W=1.0)；輸出每 scenario
  胜率與 Aqua Jet 使用次數（驗證 tech 實際被執行）。
- 已測：v27 vs v27、3 matchups/scenario（18 場）跑通（Aqua Jet 計數 4/5）。

## 1-ply 聯合動作搜尋 ablation（`deploy/eval/eval_joint_search.py`）

- `OnnxPolicy(joint_search=True, joint_top_k=K, joint_chance=C,
  joint_prior_weight=W)`：OTS 下取我方每槽 top-K 動作組合（含 obs_blend 目標），
  對手以模型 greedy 預測；對每個候選 clone BattleState（KO 後補替換）→
  `sim.step` → 模型 value head 評估勝率，並以 `W×action_logp` 正則化取最高。
- 結果（v27 同模型對照純 obs_blend，OTS meta 池，50 matchups＝100 場/組）：
  - 無正則化：top-K=2/chance1 **37%**、chance2 **41%**、top-K=3 **33%**
    （value head 對 post-step 狀態外推不準，明顯有害）。
  - 正則化 `--prior-weight 0.15`：seed901 59%（100 場）、seed801 49%、
    seed902 51% → 合計 159/300＝53%（無顯著增益）。
  - 結論：1-ply joint value-head 搜尋未達 gain gate，維持預設
    `joint_search=False`（OTS 仍用 obs_blend；CTS 也不啟用）。

## 胜率評估（Phase 2.5）

- 隊伍池：`python data/scripts/build_meta_team_pool.py` 從 `data/raw/replays/*.gz`
  的 OTS showteam 產生 `data/static/meta_teams_ots.json`（去除重複、6 隻合法配置；
  EV/IV 依 OTS 契約未知 → 沿用 assume EV=0/IV=31 近似）。
- `python deploy/eval/eval_meta.py --a model_a.onnx [--b model_b.onnx] \
    --matchups 25 --ots 1`：每 matchup 抽兩隊＋隨機首發，以隊伍×側別 2×2
  對稱各打一場（`--b` 省略＝合法隨機 baseline）；greedy policy、`sim.legal_actions`
  精確遮罩、onnxruntime CPU。輸出 JSON `a_win_rate`。
- 例（2026-12-21，v21 vs v17，25 matchups＝100 games/模式）：OTS **60%**
  （60–40）、CTS **51%**（51–49）；v21 vs 合法隨機 20/20 全勝（sanity）。
- `--a-bias` / `--b-bias` 可對 switch logits（classes 4..9）加固定偏置做消融
  （v21 測 -0.5/-1.0/+0.5 vs 0 戰績 46/51/53% → 無顯著效果、維持 0）。
- 最新 pool：446 隊（2,548 raw 場中 598 場 OTS）。
- `--a path1.onnx,path2.onnx`（`--b` 同）支援多模型 logits 平均集成；
  測 v21+v25 集成 vs v21：OTS 49%／CTS 50%，vs v25：OTS 56%／CTS 47%
  → 無明確增益，維持單一 v21。
- **Phase 3 淺層搜尋（1-ply 目標重排；OTS）**：`--a-target-mode blend
  --a-damage-weight W` 對顯式目標招在 `target_logits[rel] + W ×
  damage_score` 上重排目標（`damage_score` 由 `sim_damage_preview` 精算：
  hit × min(mean_dmg/hp,1) + 0.25×guaranteed_KO − 0.10×overkill 飽和；
  `damage` 模式＝純傷害分數；非攻擊招/友方輔助招 fallback target head；
  CTS 模式停用以避免洩漏未揭示配置）。
  - 同模型 v27 對照（A 啟用 vs B 純 target head，OTS meta 池 50 matchups
    ＝200 場）：weight 0.25→**63.0%**、0.5→58.5%、1.0→**66.5%**（seed 401）、
    1.0 另 seed 402→**59.5%**（119–79–2；兩 seed 合計 252/400＝**63.0%**）；
    25 matchups：weight 0.5→73%、2.0→66%；純 `damage` 僅 22%（不採用）。
    → 推薦 `blend` weight 1.0。
  - **move 候選重排 ablation（`--a-action-weight`）**：兩側都用 target
    blend W=1.0 下，A 再加 `action_logit + W×best_target_damage_score`；
    W=0.05/0.1/0.2/0.5 → 51%/47%/53%/49%（25 matchups，seed 501）→
    無增益（v27 已有 damage features，move 選擇已足夠），維持 action weight 0。
  - **統一 obs_blend（只用 encode 可見觀測；OTS/CTS 皆可用）**：
    `--a-target-mode obs_blend --a-damage-weight 1.0` 以 ids/floats（CTS 已遮罩）
    + moves.csv/typechart 估每目標傷害分數（不讀未揭示對手配置）混合
    target_logits。同模型 v27 對照（50 matchups＝200 場）：
    **CTS 61.0%（122–78，seed 702）**、**OTS 65.0%（130–70，seed 701）**；
    25 matchups 初測 CTS 59%／OTS 66%。→ 推薦作為 OTS/CTS 統一目標重排策略
    （不需要 C state / 無洩漏；正式推論端可直接移植）。

## 淺層精確搜尋（`deploy/expectimax/shallow_search.py`，2026-12-23 Stage 0/1/2 infra）

- 設計文件：`.opencode/plans/008-shallow-search.md`。推論期 opt-in，預設關閉
  （`OnnxPolicy(shallow_search=False)` 保持舊行為；不影響 official `v49a_e2`）。
- 用法：
  - `OnnxPolicy(..., shallow_search=True, shallow_search_config={...})`
  - `eval_cross_team.py` 新增 `--shallow-search`、`--search-config <json或檔案>`；
    JSON 增 `params.cand_shallow_search`/`cand_search_config` 與 `search_health`。
  - `tactic_matrix.py` 同步新增 `--shallow-search`、`--search-config`。
- 流程：`generate_candidates` 以 deployed policy 分數（logits + heuristics +
  tactical/obs_blend；沿用 `choose_actions` 相同評分與 target picker）取每槽
  top-k class 與所有合法 target（含 ally-target，最多 `max_targets_per_move`），
  joint 依 policy 分數排序後取上限；對我方×對手候選 pair clone `BattleState` →
  C 模擬器（KO 後補替換）→ 模型 value head（sigmoid）評估。C0 精確 roll：
  整回合只有單一 damaging roll 時用 `sim.step_forced_rolls` 列舉 roll_idx
  0..15（16 分支均勻平均）；無 damaging roll 則單步；多目標/多擊/未知
  roll 數（保守 fallback）用 deterministic Gen5-RNG `roll_branches` 分支平均
  （預設 4；report `roll_mode`/health 計數）。
  `use_matrix_game=True` 以 regret matching 解小型零和矩陣並輸出 mixed
  strategy（`sample_mixed=True` 抽樣，否則取對 col mixed 的 best response）。
  Rerank 以 `prior_weight × action agreement(plain policy)` 正則化（預設 0.15），
  避免未校準 value head 覆寫 tactic 目標（wp_aqua_jet 實測 prior 0 會選 foe0）。
- Fallback：`unsupported_reason` 的 C0–C5 清單已清空（Illusion/Neutralizing
  Gas/Steam Engine/Commander/Encore/Disable 皆已由 C 引擎建模；hook 保留給
  未來未建模機制並計 health fallback_unsupported）；CTS 或非 greedy/非 OTS
  不啟用搜尋；非 value payoff 任何 deadline timeout（含 partial）回 None
  並觸發 live fallback 純 policy。
- 測試：`python deploy/expectimax/test_shallow_search.py` **17 tests OK**（RPS/
  dominated matrix solver、determinism + state immutability、formerly
  unsupported supported + fallback hook、exact 16-roll enumeration 對照
  手動 `step_forced_rolls` 平均 + multi-roll fallback、candidate space keeps
  all legal classes/ally targets、matrix game、time limit、rollout payoff
  config/bounds/determinism/state immutability、候選共用 seed、blend 公式、
  top1/side=1、部分 timeout/abort、timeout fallback、allowed_team_indices/
  mega filter/base_acts、non-greedy fallback、Stage1 partial deadline
  fallback）；另 `test_diag_candidate_recall.py` 2 OK、
  `test_eval_cross_team.py` 7 OK、`test_mech.py` 8 OK、
  `test_showdown_client.py` 33 OK；`py_compile` OK。
- Pilot（v49a_e2 同模型 candidate=search vs baseline=純 BC，OTS only）：
  - tactic matrix：預設搜尋 OTS **20/27**（=baseline）、CTS fallback **16/27**；
    config B/D/C 亦 20/27；wp_aqua_jet prior_weight 0 fail、0.15/0.3 pass。
  - 4v4 bring4/heur preview：seed 4242 teams16×opp2×seeds4 n=256 →
    **125-131-0 (.488, CI .428-.549)**（無顯著增益；search calls 1,836／
    fallback_unsupported 144／avg latency ~21 ms/decision）；64 場 configs
    A .516、B(matrix) .500、D .531（皆噪聲內）。
  - 結論：Stage 0/1/2 infra 完成但 pilot **無顯著增益**，維持
    `shallow_search=False` 預設、official `v49a_e2` 不變；下一步需 value head
    校準、payoff 改進或 Stage 3 CTS belief（或精確 per-roll C API）再評估。
- **Value head 1-ply 診斷（`deploy/expectimax/diag_search_value.py`）**：
  OTS self-play meta 池（teams16、40 states/120 candidate pairs、rollouts=4、
  roll_branches=4，v49a_e2）：pred mean **.5685** vs rollout mean **.4875**
  （高估 +.081）、Brier/MSE .160、ECE .165、Pearson .466、value top1 與
  rollout top1 一致率 **.475**、mean Spearman .161；search changed 17.5%、
  rollout base .550 vs search chosen .5625（+1.25pp 噪聲）、best candidate
  .694、value-top .506、mean regret value-top .1875 vs base .1438。
  16-state 小樣本同向（pred .513 vs rollout .458、top1 .563、ECE .158）。
  → value head 對 post-step 狀態高估且候選排序接近隨機，是搜索無增益主因；
  先做校準/直接 payoff 特徵或短 rollout blend 再重新 ablation。
- **Plan 010 步驟 1/2（C6 後重新量測，`docs/DIAGNOSTICS.md` §7.58）**：
  - `diag_search_value.py` 新增 `--paired-seeds`（預設開啟，所有候選與 base
    共用 rollout seed；`--no-paired-seeds` 保留舊行為）、每狀態
    `value_side0`/`value_side1`/`two_sided_sum`、狀態級 2,000 次 bootstrap
    95% CI、`fallback_unsupported`/`exact_roll_pairs`/`fallback_roll_pairs`
    統計；`_collect_states` 改為有序配對直到 `max_states`（原每隊一對手最多
    48 狀態）。seed 31337、teams16、200 states/600 pairs、每候選 32 場：
    top1 一致率 .500 CI [.430,.570]、mean Spearman .279 CI [.143,.409]、
    bias +.050、two-sided sum 1.323、search chosen .606 vs base .588、
    fallback_unsupported 0、exact_roll_pairs 18/fallback 582 → value 排序
    有訊號，進入 plan 010 步驟 3 預註冊（待使用者確認評估設計）。
  - `diag_candidate_recall.py`：逐 tactic_matrix 情境檢查 pure policy /
    candidate list / first pass rank / search chosen，輸出 JSON 表格。
    預設正式設定 pure 20/27、any candidate 21/27、search 20/27、
    search_harm 0；擴大候選（top_k=5/max_joint=8/max_targets=4）any 25/27；
    `test_diag_candidate_recall.py` 2 tests OK。
  - **Plan 010 步驟 3 正式評估（`docs/DIAGNOSTICS.md` §7.59）**：方案 A
    （OTS only，seeds 4242/9001 各 `--teams 32 --opponents 2 --seeds 16
    --modes ots`，v49a_e2 search vs 純 BC）合併 2,063-2,033-0、wr .5037、
    95% CI [.4884,.5190] → 未通過；tactic matrix OTS 20/27、延遲
    mean 50.7 / p50 42.4 / p95 107.8 / max 204.4ms、candidate switch rate
    0.52%、search fallback_unsupported/error/timeout 全 0。維持
    `shallow_search=False` 預設、official `v49a_e2`、live 凍結，下一步
    plan 010 步驟 4（rollout payoff）。
  - **Plan 010 步驟 4 實作（`docs/DIAGNOSTICS.md` §7.60）**：`SearchConfig`
    新增 `payoff=value|rollout|blend`（預設 value）、`rollout_count=16`、
    `rollout_max_turns=30`、`opp_first_action=sampled|top1`、
    `blend_weight=0.5`；rollout 使用狀態決定、候選共用的 numpy 種子與
    fork 的模擬器 RNG，首回合後純 policy 續打，未分勝負記 0.5，逾時
    依已完成場數（下限 min(8,count)）部分平均或退回純 policy；health
    新增 `rollout_total`/`rollout_unfinished`/`rollout_timeouts`。
    200 個診斷狀態延遲（seed 31337）：count=8 mean 501ms/p95 919ms/
    max 1,170ms（無逾時）、count=16 mean 933ms/p95 1,518ms/max 1,562ms
    （3 次逾時 fallback）→ 預註冊主設定選 `payoff=rollout, rollout_count=8,
    opp_first_action=sampled`，消融 `top1`，4v4 同步驟 3 方案 A。
    `test_shallow_search.py` 11 tests OK（reviewer 後補測試增至 13 OK，見
    §7.61 與 `deploy/expectimax/search_configs/rollout4_sampled.json`）。
  - **Plan 010 步驟 4 正式評估（§7.60–§7.61，修訂 v2 `rollout_count=4`、`opp_first_action=sampled`）**：原 count=8 在 tactic matrix OTS 19/27、13/27 timeout fallback（>1.5s），依 §5.4 與使用者確認降為 count=4：tactic OTS **20/27**、`search_harm` 0、0 timeout、avg 832ms/call；200 個診斷狀態 mean 262.5ms/p50 256.8ms/p95 495.4ms/max 633.9ms。4v4 OTS seeds 4242/9001 各 2,048 場（`--teams 32 --opponents 2 --seeds 16 --modes ots`，v49a_e2 search vs 純 BC）：
    - seed 4242 1,360-688（wr .6641 CI .6433–.6842）、seed 9001 1,256-792（wr .6133 CI .5920–.6341）；**合併 2,616-1,480-0，wr .6387，95% CI [.6238,.6532] → 主要指標與防護全過**；rollout_total 236,816/unfinished 11/timeouts 0、fallback 全 0、switch rate 0.542% ≤15.78%、step_fail/retry 0/0。**僅成為候選**：official 維持 `v49a_e2`、live 凍結、`shallow_search=False` 預設，下一步 code-reviewer 審查→protocol 評估升版；`opp_first_action=top1` 消融尚未執行。
- **C 端 deferred 機制（C0–C6）**：見 `.opencode/plans/009-c-sim-deferred-mechanics-and-roll-api.md`；
  C0 精確 damage-roll API、C1a Steam Engine/Weather Ball/Terrain Pulse、
  C1b/C1c grounding/weather、C2 Encore/Disable/Taunt、C3 Illusion、
  C4 Commander、C5 Neutralizing Gas、C6 資料管線/搜尋清理已完成；精確 roll
  期望已接上搜尋但 `shallow_search=False` 預設不變，value head 校準/ablation
  仍待後續。

本機效能目標：45 秒回合限制內，1.5 秒完成 100–200 種猜拳與信念分支平行模擬。
