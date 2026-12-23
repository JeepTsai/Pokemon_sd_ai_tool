# 002 — switch recall 停滯：本機診斷（D1–D3）與後續步驟

> 日期：2026-12-23　執行者：build agent（雲端前須 code-reviewer PASS；動 `sim/` 須 c-sim-verifier）
> 狀態：official 維持 `v49a_e2`，live 凍結。v69（commit `e98e8f4`）已預註冊、scripts 已備、**尚未推送**。
> **狀態更新（2026-12-23）**：Stage 1–3 已完成，結果見 `docs/DIAGNOSTICS.md` §7.50–§7.53。Stage 3-A 的 v69 已評估並 reject；Stage 3-B 的 v70（合成權重 0.35）沒有推送訓練，已由 `.opencode/plans/007-protocol-v3-v70b-then-shallow-search.md` 的 v70b 取代。後續工作一律以 007 為準。

## 0. 背景（給執行者的最小上下文）

v65–v68 在 clean CTS hi holdout 的 switch recall 一直停在 .12–.185，門檻是 recall≥.21 且 precision≥.45。既有的數字指向以下歸因：

- **主因是排序天花板。** 同一批 replay 的 OTS（完整資訊）視角下，`v49a_e2` 的 switch recall 也只有 .188 / .1935；CTS 視角是 .1774。現任模型在 clean CTS hi 是 .1774 / .3561、在 holdout_v2 是 .184 / .5375，兩處都過不了 switch 門檻。
- **loss 加權不是瓶頸。** v57、v60、v66、v67、v68 落在同一條 recall–precision 曲線上。v68e7 的 bias 掃描：th+0.5 → .094 / .510，th0 → .185 / .422，th−0.5 → .275 / .296。
- **觀測缺口的幅度未知**，這是 D1 要回答的問題。CTS 觀測把未揭露的對手整塊清零（含物種），turn 1 的 44 個 switch 全漏。
- **門檻本身有統計與來源問題**（D2）：clean CTS hi 只有 265 個 switch，recall 標準誤約 2.4pp。

本計畫先做不訓練、不改 gate 的本機診斷，再依結果分流。

## 1. 全域約束（每個 Stage 都適用）

**開工前只讀這些**（禁止全讀 `.okf`）：

- `docs/WORKLOG.md` 最上方 3 則
- `.okf/map-data-pipeline.md` §7 最後 15 條（v57 至 v68）
- `docs/DIAGNOSTICS.md` §7.46–§7.49

**禁止事項：**

1. 不得在本機訓練任何模型。
2. 不得修改任何 gate 門檻或凍結 holdout 的 npz。
3. 沒有 code-reviewer PASS **且**使用者明確同意，不得推送 Kaggle。
4. WORKLOG 新條目一律用 `python data/scripts/worklog_prepend.py <entry.md>`；不得用 edit 工具插入。
5. Stage 1–3 不得修改 `sim/`。
6. 不得把 holdout manifest 內的 replay 併入任何訓練資料。
7. 不得升版 official、不得 live、不得事後用新規則重新判定 v66–v69。
8. Stage 3-A1 之前不得推送 v69。

**通用規定：**

- 暫存輸出統一放 `%LOCALAPPDATA%\Temp\opencode\switch_diag\`，不寫進 `data/datasets`（Stage 3 的正式資料除外）。
- 每個 Stage 結束時 commit，並更新 WORKLOG（commit hash 可在下一則回填）。
- 新增的診斷程式只能用 numpy 與 onnxruntime，CPU 可跑，不得含任何隊伍或物種的特例。
- 任何一步結果與本文件預期不符，先停下記錄，不要自行調整門檻或規則。

## 2. Stage 1 — 本機診斷 D1–D3（不訓練）

### 1.1 新增工具 `data/scripts/diag_switch_frontier.py`

現有 `data/scripts/diag_model_errors.py` 只給整體 switch recall/precision。新增一支專門工具，之後每個候選都要用它回報。

**CLI：**

```
python data/scripts/diag_switch_frontier.py \
  --npz <a.npz> [--npz <b.npz> ...] \
  --onnx LABEL=PATH [--onnx LABEL=PATH ...] \
  --min-rating 0 --bootstrap 2000 --seed 20261223 \
  --json <out.json> --md <out.md>
```

**行為：**

- 多個 `--npz` 要合併計算（`replay_idx` 依檔案位移）。
- rating 篩選沿用 `diag_model_errors._select_by_rating`（用 import，不要複製）。
- 合法遮罩與標籤的算法比照 `diag_model_errors._evaluate`（第 152–165 行）。
- ONNX 餵入方式改為**依 session 的輸入名稱**餵 `ids` / `floats` / `is_ots` / `move_damage`，若 session 有 `foe_prior` 輸入也要餵（現有工具是寫死四個名稱，Stage 3-C 會需要）。
- 只統計 `action_kind != 0` 的槽。
- 每個模型輸出：
  - `recall`、`precision`、TP / FP / FN、預測 switch 數、實際 switch 數
  - 分回合 recall / precision 與數量：turn 1、2–3、4–6、7+
  - **bias 掃描**：對 class 4–9（switch）加上 b ∈ {−1.0, −0.9, …, +2.0} 後重算 argmax，輸出每個 b 的 recall / precision
  - `recall_at_p45`：掃描點中 precision ≥ .45 的最大 recall（沒有這樣的點就輸出 0 並標記）
  - switch 族機率 = 合法 class softmax 後 class 4–9 之和；輸出它對實際 switch 的 AUC（rank 法）
  - 以 replay 為單位的 bootstrap 95% CI：b=0 的 recall / precision，以及 `recall_at_p45`

**測試 `data/scripts/test_diag_switch_frontier.py`：** 用小量手造 logits 與標籤，斷言 recall、precision、AUC、`recall_at_p45` 與手算完全相同；另測「無合法 switch 的槽不計入」與「不產生 NaN」。測試必須真的驗數值，不能只驗不丟例外。

### 1.2 驗證工具（先做，不通過不得往下）

```
python data/scripts/diag_model_errors.py --npz data/datasets/bc_v2_clean_cts_holdout_v63_hi_aux_sp.npz \
  --onnx v49=%LOCALAPPDATA%\Temp\opencode\kaggle_export\output_v49\v49a_e2.onnx \
  --onnx v68e7=%LOCALAPPDATA%\Temp\opencode\kaggle_export\output_v68\v68a_e7.onnx \
  --min-rating 0 --json <temp>\check_diag.json
```

- 必須重現：v49 switch recall .1774 / precision .3561；v68e7 .1849 / .4224（取到小數 4 位）。
- 新工具在 b=0 的 recall / precision 必須與上表一致。
- 先核對 ONNX sha256 前 8 碼與 WORKLOG 相符：v68a_e2 `e705e509`、v68a_e7 `fe5ed79e`。

### 1.3 D1：配對 OTS / CTS 比較

三個 npz 是同樣 111 場 replay、同樣 2,520 個有效槽與 265 個 switch：

| 視角 | 檔案 |
|---|---|
| OTS | `data/datasets/bc_v2_ots_holdout_v4_hi_aux_sp.npz`（92 場）＋ `bc_v2_ots_holdout_v5_fresh_aux_sp.npz`（19 場） |
| CTS | `data/datasets/bc_v2_clean_cts_holdout_v63_hi_aux_sp.npz` |

- 執行前斷言：兩邊的 `replay_ids` 集合相同，且 (replay_id, perspective, turn, slot, action_kind, action_switch_idx) 的多重集合相同。
- 用新工具跑三個模型：`v49`、`v68e2`、`v68e7`，OTS 兩個 npz 合併為一組。
- 產出對照表：每個模型 × 兩種視角的 recall、precision、`recall_at_p45`、AUC、分回合 recall，附 CI。
- **gap = OTS 視角 recall − CTS 視角 recall**（b=0），並另列 `recall_at_p45` 的差距。

### 1.4 D2：門檻統計審計

1. 從新工具取 `v49a_e2`、`v68a_e7` 在 clean CTS hi 的 recall / precision bootstrap CI。
2. 計算「真實 recall 分別是 .21、.22、.23、.24、.25 時，在 265 個 switch 中觀測值 ≥ .21 的機率」（二項分布）。註明這只算 recall，未計 precision 條件。
3. 列出 `v49a_e2` 對 clean CTS hi 每一條門檻的成績，標明哪些是現任模型自己達不到的。
4. 比較 clean CTS hi 與 holdout_v2 的 replay rating 分佈與 switch 比例（rating 查 `data/raw/replay_index.sqlite`）。

### 1.5 D3：診斷性 4v4（不具升版效力）

**執行前**先用 `worklog_prepend.py` 寫一則 WORKLOG 預告，寫明：單一候選 `v68a_e2`、結果無論好壞都不升版、不 live。

```
python deploy/eval/eval_cross_team.py --onnx <v68a_e2.onnx> --baseline <v49a_e2.onnx> ^
  --bring4 --cand-preview heur --base-preview heur --teams 32 --opponents 2 --seeds 4 ^
  --seed 4242 --modes ots,cts --out <temp>\d3_manifest_4242.json
python deploy/eval/eval_cross_team.py (同上，--seed 9001) --out <temp>\d3_manifest_9001.json
python deploy/eval/summarize_cross_team.py <temp>\d3_manifest_4242.json <temp>\d3_manifest_9001.json
python data/scripts/tactic_matrix.py --onnx <v68a_e2.onnx> --json <temp>\d3_tactic_ots.json
python data/scripts/tactic_matrix.py --onnx <v68a_e2.onnx> --cts --json <temp>\d3_tactic_cts.json
```

- 參數須與 protocol v2 相同：teams 32、opponents 2、seeds 4、bring4、兩側 preview heur、tactical 開啟（`summarize_cross_team.py` 會檢查）。
- 所有結果都要記錄，不能只記好看的。

**D3 判定：**

- 正面：合併勝率 Wilson CI 下界 > .5
- 接近：CI 下界在 .48–.5
- 非正面：其他

### 1.6 Stage 1 記錄

- `docs/DIAGNOSTICS.md` 檔案最後新增 `### 7.50`：D1–D3 的數據、對照表與判讀。
- WORKLOG 新條目：數據摘要、變更檔案、驗證指令、commit。
- `.okf/map-data-pipeline.md` §7 尾端新增一條教訓：在同一資訊集下調 loss 權重只會沿 recall–precision 曲線移動；開新軸前先做配對 OTS/CTS 分解。只新增，不改舊文字。

## 3. Stage 2 — 判讀與分流（停下來問使用者）

填好下表後，用提問工具向使用者報告並確認方向。**未獲回答前不得進入 Stage 3。**

**訓練端下一軸（依 D1 gap，取 v68e2 與 v68e7 的平均）：**

| gap | 下一軸 |
|---|---|
| < 3pp | 觀測缺口不是主因 → Stage 3-B 資料擴充 (c) |
| 3–6pp | 看 OTS 視角的 turn 1 recall：≥ .05 → Stage 3-C (b) 當探針；< .05 → Stage 3-B |
| ≥ 6pp | 觀測缺口有實質影響 → Stage 3-C (b)，之後再評估 Stage 4 (d) |

**gate 流程（依 D3）：**

- 正面或接近 → 優先做 Stage 3-D（protocol v3 草案）。
- 非正面 → Stage 3-D 仍要起草（D2 的統計與現任模型不及格兩點獨立成立），但排在訓練端下一軸之後。

**v69：** 一律先問使用者是否要推。若要推，走 Stage 3-A。

## 4. Stage 3 — 分支執行

### 3-A　v69（選擇性，需使用者同意）

1. 請 code-reviewer 做 preflight，PASS 後才推送 `kaggle_v69`、`kaggle_export_v69`（可用 cloud-trainer）。
2. 匯出 `v69a_e0..e7`，下載，記錄 sha。
3. 用 `diag_model_errors.py --min-rating 0` 做 clean CTS hi 門檻表，其餘 guardrail 與 v68 相同做法。
4. 用新工具回報：與 v68 **同 epoch** 的 recall / precision / `recall_at_p45`，分回合 recall。
5. 無論結果如何，在 OKF 與 WORKLOG 註記「loss 權重軸已結案，不再開 v70 調 margin / gate / class 權重」。

### 3-B　(c) 擴大 prior-filled 真實 CTS 資料

**B1 先凍結 real-CTS 診斷用 holdout（不得跳過）**

- 候選池：`replays` 資料表中 `has_showteam=0`、`rating≥1500`、`status='downloaded'`、`chunk_file` 非空，且**從未出現在任何 npz** 的 replay。2026-12-23 的數字是 1,057 場，執行時重新計數（watcher 每小時新增）。
- 依 rating 分層（≥1700、1600–1699、1500–1599）各取最多 100 場，按 replay_id 排序後以固定 seed 抽樣，共約 300 場。
- 建立 manifest：`data/datasets/holdout_manifests/real_cts_hi_v70.json`，內含名稱、建立時間、抽取規則、replay_ids、npz 檔名與 sha256。若 repo 已有 manifest 慣例，沿用既有慣例。
- 建立 npz：抽出這 300 場的 raw 記錄後執行
  `python data/scripts/build_bc_dataset.py <jsonl.gz> --out data/datasets/bc_v2_real_cts_holdout_v70_hi.npz --obs-mode cts --cts-prior-fill --infer-stat-points --hp-tolerance 100`
  （旗標名稱以 `--help` 為準，須與 v65 相同。）
- 這份 holdout **只供診斷，不進 gate**。

**B2 建立訓練資料**

- 訓練池 = v65 的 3,616 場 ＋ 候選池扣除 manifest 的其餘 replay。
- 以 `chunk_file` 抽出 raw 記錄，用與 v65 相同的參數建檔（`--obs-mode both --cts-prior-fill --infer-stat-points --hp-tolerance 100`）。
- 與 synthetic 資料合併：
  `python data/scripts/merge_bc_datasets.py --real <real.npz> --synth <synth_v47 來源 npz> --synth-scale 0.35 --out data/datasets/bc_v2_synth_v70_priorcts.npz`
  來源 npz 以「合成列數為 25,944」確認與 v65 相同。
- 驗證並記錄：
  - replay_id 與所有 holdout npz 的交集必須為 0。目前的 holdout 檔共 8 個：檔名含 `holdout`、`fresh`、`v3low`、`cts_v4` 者，加上新的 manifest。
  - 總列數、replay 數、各 mode（OTS / CTS）的列數、sha256。
  - 依來源（OTS replay、配對 CTS、prior-filled CTS、合成）與回合的 switch 比例。

**B3 預註冊 v70**

- `docs/DIAGNOSTICS.md` 新增一節，並寫 WORKLOG 條目。
- 唯一軸 = 訓練資料。recipe 沿用 v68a 的全部旗標；若 v69 已執行，改用 v68 / v69 中同 epoch `recall_at_p45` 較佳者，並在預註冊中寫明選擇。
- gate 完全沿用 §7.47，不改門檻。
- 另外回報（不擋）：新 real-CTS holdout 上的指標、新工具的輸出。

**B4 上雲與評估**

- 複製 `kaggle_v69` 為 `kaggle_v70`，資料 dataset 改為 `pokemon-sd-bc-v70-data`；複製 `kaggle_export_v69` 為 `kaggle_export_v70`。
- code-reviewer PASS ＋ 使用者同意後推送，匯出 8 個 epoch。
- 依 §7.47 的 gate 評估；全過才跑 primary 4v4；未過即 reject。

### 3-C　(b) `--prior-features` 探針

**程式修改（`training/bc/train_bc.py` 約第 2997–3013 行）：**

- `_optional_partial` 加入 `prior_features`。
- 允許的 missing key 前綴加入 `foe_prior_proj.`。
- 預設行為不變（`--prior-features` 預設關閉）。

**其他配合：**

- 新增或擴充單元測試：從不含 `foe_prior_proj` 的 checkpoint 做 partial init 不報錯，且新模組維持初始化值。
- `diag_model_errors.py` 改為依 session 輸入名稱餵入 `foe_prior`（`deploy/inference/policy.py` 與 `deploy/eval/eval_meta.py` 已支援）。
- 依 OKF 既有規則同步更新 Kaggle script 的 `EXPECTED_TRAIN_SHA`、`EXPECTED_TEST_SHA` 與 code dataset 版本。
- 本機只做 `py_compile` 與單元測試。

**預註冊與評估：**

- 唯一軸 = 加入 `--prior-features`，其餘同 B3 的 recipe。
- gate 不變。另以新工具回報分回合 recall，重點是 turn 1–3。
- 判定：turn 1–3 的 `recall_at_p45` 比 v68 同 epoch 增加 ≥ 3pp，才視為「物種資訊有用」，並據此提議 Stage 4。

### 3-D　(e) protocol v3 草案

只在 `docs/DIAGNOSTICS.md` 新增「Protocol v3 提案（待使用者同意）」一節，**不付諸實施**。內容：

1. 問題陳述：引用 D2 的 CI、誤判機率，以及現任模型不及格的門檻清單。
2. 建議的 switch 專項改法：
   - 相對 `v49a_e2` 在同一 holdout 上 recall 與 precision 皆不退步
   - 保留過度換人的防護
   - 是否真的較強交由 primary 4v4 裁決
3. 必報但不阻擋的診斷：`recall_at_p45`、AUC、分回合 recall、CI。
4. 適用範圍：只適用 v3 公告後才訓練的候選；v66–v69 不追溯。
5. 需要使用者決定的項目清單。

## 5. Stage 4 — (d) CTS 觀測補上對手 team-preview 物種（有條件）

**進入條件：** D1 gap ≥ 6pp，或 Stage 3-C 判定物種資訊有用，**且**使用者同意進行 protocol 修訂。

**現況：** live mirror 已從 `|poke|` 建出對手 6 隻，但 `sim/src/encode.c` 的 `encode_mon` 在 CTS 模式下把未揭露的對手整塊清零（含物種）。

**步驟：**

1. 先由 plan agent 產出設計文件 `.opencode/plans/003-cts-team-preview-obs.md`。重點：
   - 新增 encode 模式值（例如 `is_ots=2`），舊模式 0 / 1 必須逐位元不變。
   - 未揭露但已知的對手：輸出物種、形態、等級、屬性與種族值；招式、道具、特性維持 0。
   - 資料管線、holdout 重建、baseline 重設與部署端的對應修改。
2. 使用者同意設計後才實作。
3. 修改 `sim/` 後一律請 c-sim-verifier 驗證。
4. 重建全部 CTS 資料與 holdout，並在 protocol v3 之下重新取得 baseline。

## 6. Stage 5 — 之後的方向（不在本計畫執行）

若 D1 顯示 gap < 3pp，且 D3 非正面，訓練端已無高把握的軸可提升 switch。屆時可考慮在推論層用 value head 或 C-sim 比較「留下出招」與「換人」。這需要另外預註冊，並以 primary 4v4 與行為指標（預測 switch 比例對照人類的 10%）評估。

## 7. 風險與回滾

| 風險 | 嚴重度 | 降低方法 | 回滾 |
|---|---|---|---|
| 為特定候選事後改 gate | 高 | v3 只往前適用；D3 事先聲明不升版 | 撤回提案，gate 不變 |
| 新 replay 同時進訓練與驗證 | 高 | Stage 3-B1 先凍結 manifest，再做交集檢查 | 該 npz 不得當驗證證據，重建資料 |
| (c) 讓 OTS 防護指標退步 | 中 | 既有 OTS 門檻作為中止條件 | 退回 v65 資料 sha `bffb0a8e…` |
| 小樣本差異被當成趨勢 | 中 | 同 epoch 比較並附 CI | 不採用該結論 |
| (b) 的 partial init 放行不該放行的 missing key | 中 | 白名單只加兩個前綴，測試涵蓋拒絕案例 | 還原 `train_bc.py`，旗標預設關閉 |
| Stage 4 改變舊模式輸出 | 中 | 新模式值；c-sim-verifier 驗證 | 使用舊模式 |
| 在已結案的軸上消耗雲端額度 | 低 | v69 明定為最後一發 | 不推送即可 |

## 8. 完成定義

- **Stage 1：** 新工具與測試通過；1.2 重現既有數字；D1 對照表、D2 審計、D3 結果都寫入 DIAGNOSTICS §7.50 與 WORKLOG；OKF 已新增教訓。
- **Stage 2：** 已向使用者報告判讀表並取得方向。
- **Stage 3：** 每個執行過的分支都有預註冊、reviewer PASS、完整 gate 結果與紀錄；被 reject 的結果同樣記錄。
- **全程：** official 維持 `v49a_e2`，live 凍結，gate 門檻與凍結 holdout 未被修改。
