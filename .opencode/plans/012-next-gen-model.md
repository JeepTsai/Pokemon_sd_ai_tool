# 012 — 下一代模型規劃：live-like 強度、非 OTS/CTS 能力與自對弈／RL 路線（草案）

> 日期：2026-12-24
> 狀態：**草案（P0 前置審計已完成，2026-12-24；尚未執行任何訓練；待使用者確認訓練軸、protocol v4、預算與雲端預註冊）**
> 前一份計畫：`.opencode/plans/011-rollout4-shallow-search-promotion.md`（已完成；official OTS 推論設定為 `v49a_e2.onnx` + `deploy/expectimax/search_configs/rollout4_sampled.json`）
> 權威：行為真相在 `sim/`、`deploy/` 與 `.okf/oracle-notes.md`；進度真相在 `docs/WORKLOG.md`；規則真相在 `AGENTS.md`；資料與勝率證據在 `docs/DIAGNOSTICS.md`。
> 本檔只定義下一代模型的問題、候選路線、評估計畫與待決策；**不自動訓練、不改 official、不解凍 live**。

## 0. 為什麼需要下一代模型

### 0.1 已完成且不能重複踩的歷史

- **BC 資料／loss 軸已多次未通過升版 gate**：v55、v61、v68 增加真實資料後 tactic matrix 掉到門檻以下；v69 loss 權重軸無效；v70b（合成權重 0.68，有效佔比 14.69%）tactic matrix OTS 16–18/27、switch v3 無 epoch 全過而 reject（`docs/WORKLOG.md` 2026-12-23、`docs/DIAGNOSTICS.md` §7.56）。
- **推論層 rollout4 淺層搜尋已推廣**：Plan 011 G1 confirmatory 4,096 場 OTS（同 `v49a_e2` search vs 純 BC）合併 2,465-1,631-0、wr .6018、95% CI [.5867,.6167]；tactic matrix OTS 20/27、`search_harm=0`；G3 人類 OTS ≥1300 31 場/683 slots non-inferiority 內（小樣本限制）；G6 tactic `rollout_unfinished` 8/216=3.70% 經使用者 waiver；code-reviewer 最終複審 **PASS**（`docs/DIAGNOSTICS.md` §7.62、`docs/WORKLOG.md`）。
- **live 小批次（2026-12-24，`docs/DIAGNOSTICS.md` §7.63/§7.64）**：10 場 nominal 5W-5L，其中 3 勝為對手 forfeit，**完成對局實為 2W-5L**；僅 **4/10 場對手接受 OTS**（search 實際只在 4 場啟用，OTS 2W-2L），其餘 6 場走非 OTS/CTS 路徑（search 依設計關閉、純 BC），完成對局 **0W-3L**；我方 rating 約 1014→1097，距 Top-500 floor（約 1541）很遠。
- **live 發現並已修 bug**：Helping Hand self-target（`move helpinghand -2` 指向自己）導致 1 次 `[Invalid choice]`/error_retry/default；已修 `policy._pick_target`、`shallow_search._valid_targets`、`format_choice_from_actions` 與 live candidate validation，補回歸測試（`test_shallow_search.py` 18 OK、`test_showdown_client.py` 34 OK；commit `1d2b876`）。
- **推論 parity 注意事項**：live `play.py` 預設 `mega_mode=prior`，offline gate/audit 預設 `mega_mode=off`；live 10 場 audit 有 4 次 T1 `mega_diff`（`docs/DIAGNOSTICS.md` §7.64）；新模型評估前需決定是否對齊 live-like 配置或同時報兩種配置。

### 0.2 目前主要缺口（依 live 敗因診斷抽象）

1. **非 OTS/CTS 路徑的純 BC policy 太弱**：search 只支援 OTS；對手不接受 OTS（本次 6/10）時完全靠 BC。低分段 OTS 接受率低，使 live 至少有 40–60% 場次無法使用官方搜尋。
2. **決策失敗類別（通用）**：
   - Fake Out 與 partner Helping Hand 搭配（Staraptor 被 Fake Out 畏縮 → Helping Hand 浪費）；
   - Encore 鎖招與換人回應（Staraptor 被 Encore 鎖 Tailwind 未適時換人）；
   - 對手 setup threat 優先度（Delphox-Mega Nasty Plot +2 後連續擊殺）；
   - team preview/lead 對 Trick Room + spread（Torkoal Eruption）與 Mega 爆發 matchup；
   - 殘局細節（Incineroar Flare Blitz 反傷 trade、Torkoal vs Volcarona 4HP 差）。
3. **訓練面向的結構問題**：目前 official 仍是 `v49a_e2` BC 模型；現有 `training/selfplay/`（`gen_selfplay.py`、`build_awr_dataset.py`、`train_ppo.py`）是早期 Phase 3 骨架，尚未以此完整訓練/驗證過新 official；BC 資料堆疊已證明在現有配方下容易傷害 tactic/OTS 或退步。
4. **評估與 live 對齊不足**：現行 protocol v3 / 4v4 gate 與 live 的 `mega_mode=prior`、非 OTS 路徑、team preview heuristic 等尚未完全一致；新模型需要先量化這些差異，否則 offline gate 通過仍可能 live 無感。

## 1. 目的與非目標

**目的**：規劃下一代 policy（可先從 `v49a_e2` 出發或重新設計訓練路線），優先改善 **live-like OTS+CTS 強度**（尤其非 OTS/CTS 純 BC）與上述通用失敗類別，並建立可重現、預註冊的評估流程，逐步往 Top-500 門檻推進。

**非目標（本計畫階段）**：
- 不在本機訓練神經網路（AGENTS 鐵則 #2）；不在本計畫內自動送雲端燒錢（需先 code-reviewer PASS + 使用者確認預算/平台）。
- 不自動升版 official `v49a_e2`、不自動解凍 live、不送 ranked games。
- 不改 `sim/`；若 self-play/rollout 暴露 C sim 缺口，另立 c-sim-verifier 任務與回歸測試，不用推論 heuristic 取代 sim 對齊。
- 不針對單一隊伍／物種／戰術 hardcode；所有改動需通過 AGENTS「通用決策與戰術泛化驗收指標」。
- 不重跑已 reject 的 BC 資料/loss 軸而無新假設；不覆寫已凍結 holdout。

## 2. 候選訓練路線（待使用者決策；預設建議 Track A）

### Track A（建議）：自對弈／RL 微調（Phase 3）

- **假設 H1**：以 C 模擬器多隊 self-play 產生 trajectories，從現有 BC 模型（優先盤點可用的 `v49a_e2` 或最接近 checkpoint）用 PPO / AWR / NFSP / PSRO 微調，可改善 live-like OTS+CTS 強度且不破壞 tactic matrix。
- **現有骨架需先盤點**：`training/selfplay/gen_selfplay.py`（多隊 rollout 資料生成）、`training/selfplay/build_awr_dataset.py`、`training/selfplay/train_ppo.py`（PPO on-policy、KL-to-ref、checkpoint latest/iter）；需確認與目前 `bindings`、`sim.encode` schema、隊池 `meta_teams_ots.json` / `cts_tech_teams_v1.json`、乾淨 CTS 觀測對齊，且補測試與 checkpoint/resume 驗證。
- **第一步不直接全量訓練**：先做 P0 審計與小規模 pilot（例如 1 個 seed、小步數、完整評估）；確認訓練穩定性、延遲/吞吐、KL/entropy/價值校準與 guardrails 無直線退步，才放大。
- **資料/對戰生成紀律**：self-play 隊伍必須多樣（meta pool＋CTS tech pool＋多 archetype），不得只用固定隊伍；OTS/CTS 分開統計；禁止把凍結 holdout replay_ids 用進訓練或 self-play 評測集。

### Track B（備選，僅在具新假設時）：資料／BC 續訓或 LoRA

- 過去 BC 資料擴增與 loss 軸已失敗；若要走此路線，必須有**新的可證偽假設**（例如 clean live-aligned CTS `both` 視圖＋針對診斷失敗類別的通用 scenario 資料，或 Policy LoRA 跨賽季適配），先寫單軸預註冊與小規模 pilot，不可再「無腦加資料」。
- 需維持既有「合成資料有效佔比約 15%」與 frozen holdout 規則（v70b 教訓；見 `.okf/map-data-pipeline.md` / WORKLOG）。
- 需用 clean CTS 資料，不得重複使用 no-showteam CTS leaky reconstruction；新資料的 replay_id 必須與所有 train/holdout npz 及 `docs/holdout_manifests/` 交集為 0。

### Track C（可平行的小型推論／資料補強，非主線）

- **Team preview/lead 診斷與改進**：現有 `deploy/showdown/preview_search.py`（C-sim rollout preview search）與 heuristic preview 的差異；需評估 live OTS 接受率低時是否值得、以及 non-OTS 下 team preview 是否有更好的一般策略。
- **新增通用 tactic scenario／訓練資料**：把 Fake Out+Helping Hand、Encore/switch、setup threat、TR+spread/Eruption lead matchup 等抽象成 `tactic_matrix.py` / `gen_tactic_dataset.py` 的通用 scenario（不可 hardcode 單一隊伍或物種），作為 guardrail 與訓練資料；若只是推論 heuristic，需證明 cross-team 不傷害且保留所有合法動作。
- **搜尋延伸**：CTS 目前不啟用 search（設計如此）；若未來要讓 CTS 使用搜尋，需新預註冊與 value head/延遲評估，不在本計畫第一步。

## 3. 建議執行階段（P0–P4）

### P0：前置審計與 baseline 量化（本機、唯讀為主，不訓練）

1. **審計 `training/selfplay/`**：功能是否可用、與現行 sim/encode/ONNX/隊池相容性、測試缺口；列出需要的修正（不先改訓練演算法）。
2. **量化 live-like vs gate 配置差距**：在 `v49a_e2` 上以 4v4 live-aligned harness 比較 `mega_mode=off`（現 gate）vs `mega_mode=prior`（live），以及 OTS vs CTS 模式、completed/forfeit（offline 無 forfeit）、不同 archetype；確認現有 gate 對 live 的預測偏差。
3. **建立/更新通用 scenario**：把 §0.2 失敗類別抽象成 3–5 個 tactic matrix 新情境/檢查，先量現任 v49a_e2 baseline（通過率與失敗案例），作為新模型 guardrail。
4. **凍結資料與評估清單**：列出所有訓練資料（含 clean CTS）與 holdout manifests；確認無交集；checkpoint 資產位置與可用起始點（Kaggle/temp）。

**P0 交付物**：短報告（WORKLOG + DIAGNOSTICS 節）＋零程式碼或僅測試/診斷工具修改；使用者確認 Track A/B、預算與 gate 草案後才進 P1。

### P1：Protocol v4 草案與預註冊（使用者確認）

- 在 protocol v3 基礎上提案，**不可事後改已公告門檻**；需明確：
  - **Primary**：多隊 4v4 live-aligned、2×1,024 場（或依 P0 結果調整並事前公告）對現任 official `v49a_e2`；要求 pooled wr>.5 且 Wilson CI 下界>.5；另**必報 OTS/CTS 分模式與 per-archetype**；是否要求 OTS+CTS 各自不崩塌、是否加入 live-like 配置（`mega_mode=prior`）作為 primary 或必要 guardrail，待使用者決策。
  - **Guardrails**：沿用 protocol v3 的 tactic matrix OTS≥20/CTS≥16、holdout_v2、clean CTS holdout、CTS v4、OTS v4/v5、template、rare、audit step_fail/retry=0、switch 相對現任不退步與過度換人防護；新增的通用 scenario 門檻先量 baseline 後公告。
  - **G3/human replay/health**：新模型仍需 OTS/CTS 人類 replay 非劣化與 client health（live 前）檢查；本階段不送 live。
- 若新訓練路線需要新 loss/reward/資料，先送 `code-reviewer` 審查（OOM、checkpoint、lr、資料洩漏、假設合理性），PASS 才可上雲。

### P2：小規模 pilot（單一軸，先不放大）

- 只改一個軸（例如 Track A 的 self-play PPO 小步數 pilot；起始 checkpoint、資料、seed、超參、checkpoint 間隔、resume 測試事先寫入預註冊）。
- 必須內建定時 checkpoint 與斷點續訓（AGENTS 鐵則 #3）；Kaggle 免費 GPU 優先；若需 Vast.ai，遵守小額儲值、關閉自動儲值、限額子 API Key、任務結束下載 ONNX+checkpoint 後 destroy（鐵則 #4）。
- 評估所有 guardrails；若任一項 fail → 記錄失敗、回滾方向、不調門檻；不可只因單一指標好看就升版（AGENTS 鐵則 #8）。

### P3：放大／迭代（僅 P2 通過且使用者同意預算）

- 每次迭代只改一個軸；保存 checkpoint、ONNX、評估 JSON 與失敗紀錄；每版必報 AGENTS 要求的 `fresh_human_replay_acc`、`cross_team_eval`、`tactic_matrix_pass_rate`、`rare_tactic_recall`、`client_health`、`decision_audit_categories`。
- 新模型評估計畫需包含 non-OTS/CTS 純 BC 路徑與 live-like 配置，不可只看 OTS search 增益。

### P4：升版候選與 live 準備

- 新模型通過 protocol gate 且 code-reviewer PASS 後才成為候選；official ONNX 更換與 live 解凍仍需使用者另行同意；不得自動送 ranked games。
- live 驗證需先解決/記錄低分段 OTS 接受率（本次 4/10）與 completed vs forfeit 分開統計；live health（invalid choice/error_retry/default/mirror fail/search fallback/timeout）須為 0。

## 4. 評分與紀錄要求（每版必報）

- 對 `v49a_e2` + rollout4 official 的 4v4 live-aligned 2×1,024 場 primary（分 OTS/CTS、per-archetype、CIs、step_fail/retry、search health）。
- 舊有 holdout/guardrail 全套＋新增通用 scenario（§0.2 失敗類別）通過率。
- 人類 OTS/CTS replay 泛化（≥1300/≥1500 依模式；G3 小樣本 31 場限制需改善或註明）。
- 決策 audit 分類與代表案例；client health（若進 live 候選階段）。
- 每次訓練雲端 job：資料 sha、commit、config、checkpoint 路徑、耗時/成本、resume 驗證結果。
- 所有結果寫入 `docs/DIAGNOSTICS.md`、`docs/WORKLOG.md`，教訓進 OKF。

## 5. 風險與緩解／回滾

| 風險 | 嚴重度 | 緩解 | 回滾 |
|---|---|---|---|
| Self-play/RL 過擬合模擬器缺口或被 reward hacking | 高 | 多隊/多 archetype、OTS+CTS、tactic/human guardrails；C sim 缺口另立 c-sim-verifier | 不升版、維持 v49a_e2 |
| C 模擬器缺機制（Illusion/Neutralizing Gas/Commander/Encore/Disable 等已知近似）使 RL 學錯 | 高 | 先盤點 known unsupported；必要時先補 sim 校準，不以 heuristic 硬補 | 暫停訓練、回 sim 修正 |
| BC 資料/loss 舊軸重蹈覆轍 | 中 | 不再無新假設加資料；每次單軸預註冊與 pilot | reject、回 P0 |
| offline gate 與 live 配置不一致 | 中 | P0 量化 mega prior/off、OTS/CTS、preview 差異；gate 納入 live-like 必報 | 只當 diagnostic、不升版 |
| 訓練/推論延遲或 OOM 超預算 | 中 | 小 pilot、checkpoint、Kaggle 免費優先；code-reviewer 先審 | 停 job、降規模或終止 |
| 資料洩漏（holdout/新 replay IDs） | 高 | 凍結 manifest、交集稽核、sha256、只新增 clean data | 作廢資料與結果、重做 |
| live OTS 接受率低、只測到少數場 | 中 | 分開報 OTS/non-OTS、completed/forfeit；不把低樣本當強證據 | 不解凍 live |

## 6. 待使用者決策（本計畫開工前）

1. **訓練路線**：先走 Track A（self-play/RL，建議）／Track B（有新假設的 BC/LoRA）／Track A+B 小規模對照？
2. **P0 是否先做**：先只做 P0 審計＋baseline（不燒 GPU）再決策，或直接進 P1 預註冊？
3. **Protocol v4**：是否把 live-like 配置（`mega_mode=prior` 等）與 OTS/CTS 分模式不崩塌納入 primary/guardrail？維持 v3 還是修訂？
4. **雲端預算與平台**：先免費 Kaggle GPU；若需 Vast.ai，可接受小額預算上限（例如 $5–10）與任務後 destroy？
5. **新通用 scenario**：是否把 §0.2 五類失敗加入 tactic matrix/scenario 測試與訓練資料（先以通用方式，不 hardcode）？

## 7. 下一步（若使用者確認）

1. 先執行 P0（本機、唯讀審計與 baseline），不訓練、不改 official。
2. P0 報告後由使用者確認 Track A/B、protocol v4 與預算，再寫預註冊並送 `code-reviewer` 審查。
3. `code-reviewer` PASS 後才由 cloud-trainer 走 Kaggle / 小額 Vast.ai；official 維持 `v49a_e2` + rollout4，live 維持凍結。

## 8. P0 前置審計結果（2026-12-24 完成；詳 `docs/DIAGNOSTICS.md` §7.65）

- **selfplay/PPO 審計**：`py_compile` OK；`gen_selfplay.py` v49 OTS 1 場 smoke 正常（34 rows、17 turns、1.152s、0.868 games/s、npz 欄位符合 `bc_npz_v1`）；`build_awr_dataset.py` 以人類切片＋selfplay smoke＋ref v49 ONNX 正常（25 rows）；local 無 torch（依規則不本機訓練）。
- **P2 前必修缺口（2026-12-24 已修大部分）**：① ~~selfplay/PPO 目前是 6 隻全隊＋隨機 2 先發，無 live 4 帶 2 / team preview~~ → 已加 `--bring4`/`--preview`（heur/random；預設 0 保留舊 6v6）；② ~~PPO target 取樣未排除 `adjacentally` self/foe~~ → 改用 `selfplay_utils.explicit_target_candidates`（同時排除 foe/ally/self/fainted）；③ PPO 取樣未使用 mech tactical/obs_blend/rollout4 search，訓練/推論 parity 仍待決策；④ 已補 `training/selfplay/test_selfplay_tools.py` 3 OK、`build_awr_dataset` 改依 output name `value`；⑤ self-play 1 worker bring4 smoke ~0.77 games/s（legacy ~1.09 games/s），放大前需效能估算；PPO 尚未實際跑（本機無 torch）。
- **live-like baseline**：`eval_cross_team.py` 新增 `--cand-mega-mode/--base-mega-mode`（default off 保留舊行為；`test_eval_cross_team.py` **8 OK**）。同一 `v49a_e2` 在 4v4 bring4/heur preview 下 `cand=prior` vs `base=off`：seed31337 337-175-0（wr .658，CI [.616,.698]）；seed7777 312-200-0（wr .609，CI [.567,.651]）；pooled 649-375-0 **wr .6338 CI [.6038,.6627]**（OTS .6563 / CTS .6113）。證實 mega_mode 是巨大配置差異，protocol v4 必須對齊或分報 live-like 配置。現任 v49a_e2 tactic baseline 重測 OTS **20/27**、CTS **16/27**。
- **scenario 缺口**：5 類 live 失敗（Fake Out+Helping Hand、Encore/switch、+2 setup threat、TR+spread lead、recoil/4HP 殘局）尚未納入 tactic matrix；為避免破壞凍結 27 情境 baseline，本 P0 只記 spec，待 protocol v4 確認後以獨立 suite 加入 baseline。
- **資產**：v49 checkpoint 在 Kaggle `jeeptsai/pokemon-sd-v49-ckpts`（~24.4MB；`ckpt_epoch002_end_step001779.pt` 對應 v49a_e2）；本地只有 ONNX，P2 前需下載並核 sha。
- **下一步**：使用者確認 Track A（建議）／protocol v4（含 live-like 配置）／預算 → 修 P2 前缺口與測試 → 寫 P1 預註冊並送 `code-reviewer`；仍未訓練、official/live 不變。
