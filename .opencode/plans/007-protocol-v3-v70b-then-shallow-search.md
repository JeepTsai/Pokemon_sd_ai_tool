# 003 — 採納 protocol v3、修正 v70（v70b）後再跑，之後轉向淺層搜尋

> 日期：2026-12-23　執行者：build agent（雲端前須 code-reviewer PASS）
> 建議放進 repo 的路徑：`.opencode/plans/007-protocol-v3-v70b-then-shallow-search.md`
> 前一份計畫：`.opencode/plans/006-switch-recall-diagnostics-and-next-steps.md`（Stage 1–3 已完成）

## 交接狀態（2026-12-23，plan agent 交給 build agent）

**狀態：已完成（2026-12-23）。** protocol v3 已於 §7.54 採納；v70b 資料／預註冊（§7.55）已建置並通過 reviewer PASS，訓練／匯出與 8 epoch 完整評估完成，結果為 **reject**（§7.56；official 維持 `v49a_e2`、live 維持凍結）。步驟 4 的 v70 對照因 v70b tactic matrix 未通過而不執行；步驟 5 的 OKF 通則與淺層搜尋設計文件 `.opencode/plans/008-shallow-search.md` 已完成。

### 原始交接狀態（留檔）

### 已完成

- Commits：`6f981e7`（D1–D3 診斷）、`97d3739`（v69 結果、protocol v3 草案、v70 預註冊與 holdout manifest），以及本計畫檔與交接條目的 commit。
- 診斷結論在 `docs/DIAGNOSTICS.md` §7.50–§7.52；protocol v3 草案在 §7.51；v70（合成權重 0.35）的預註冊在 §7.53。
- v69 的訓練與匯出都已完成，結果為 reject；loss 權重這個方向已經結案。
- Kaggle 現況：
  - `jeeptsai/pokemon-sd-bc-v70-data`：v70（合成權重 0.35）的資料集，狀態 ready，**沒有用於訓練**。只有在步驟 5 的條件成立時，才當作對照組使用。
  - `jeeptsai/pokemon-vgc-v70-bc`、`jeeptsai/pokemon-vgc-v70b-bc`、`jeeptsai/pokemon-sd-bc-v70b-data`、`jeeptsai/pokemon-sd-bc-v70b-ckpts`：都尚未建立。
- 暫存資產（都在 `%LOCALAPPDATA%\Temp\opencode\`）：
  - `bc_v2_real_v70_priorcts.npz`：真實資料，100,278 rows。步驟 2 重新合併時的輸入。
  - `synth_v47.npz`：合成資料，25,944 rows。
  - `kaggle_v70\`、`kaggle_export_v70\`、`kaggle_v70_data\`：0.35 版本的腳本，步驟 2 複製成 v70b 時的來源。
  - `switch_diag\`：D1–D3 與 v69 的診斷結果 JSON。
  - `kaggle_export\output_v49\v49a_e2.onnx`、`kaggle_export\output_v68\v68a_e2.onnx`、`kaggle_export_v69_out\v69a_e0..e7.onnx`。
- Repo 內可用的工具：
  - `data/scripts/diag_switch_frontier.py`：switch 曲線診斷。
  - `data/scripts/extract_replays_by_ids.py`：依 replay_id 抽出原始紀錄。
  - `data/scripts/diag_model_errors.py`、`data/scripts/tactic_matrix.py`：評估用。
  - `docs/holdout_manifests/real_cts_hi_v70.json`：凍結 holdout 的 manifest。

### 未完成，接手後要做的

1. 補上 §7.53 的兩處更正（reviewer N1、N2），內容見步驟 2 的 3.3。
2. 執行步驟 1 到步驟 3：採納 v3、建立 v70b、複核、推送、評估。
3. v70b 結束後，執行步驟 5。

### 接手注意

- v70 的 reviewer 審查已經 PASS，但對象是合成權重 0.35 的版本。v70b 的資料 sha 不同，必須重新複核。
- reviewer 對 v70 提出的建議 N3 到 N5，同樣適用於 v70b：
  - N3：真實資料中 CTS 的比例提高，需要監控 OTS 指標。總訓練步數會變成 7,984。
  - N4：必須等 checkpoint 資料集狀態為 ready 之後，才能推送匯出 kernel。
  - N5：匯出腳本依賴 `pokemon-sd-bc-v60-code` 是唯一含有測試檔的 code dataset。
- Kaggle 的訓練腳本與匯出腳本必須是純 ASCII。
- 推送 kernel 之前，先用 `kaggle datasets files` 確認資料集已列出新檔案。
- WORKLOG 的插入指令與 `git commit` 分開執行，不要串在同一行。
- `.opencode/opencode.json` 有使用者尚未提交的變更，不要把它加入 commit。
- 使用者已經決定的三件事：
  - 採納 protocol v3，參數用預設值。
  - v70 改為 v70b（合成權重 0.68）之後再跑。
  - v70b 結束後，不論結果都轉向淺層搜尋。

## 0. 現況與本計畫要解決的問題

**已完成的事實（DIAGNOSTICS §7.50–§7.53）：**

- switch recall 卡在 .15–.19 的主因不是 CTS 遮蔽（D1：v68 在完整資訊下的 recall 反而更低），也不是 loss 權重（v69 無效）。這個指標已貼近模型行為的可達上限。
- 現任 official `v49a_e2` 本身過不了 switch 門檻（clean CTS hi 為 .1774／.3561，門檻 .21／.45）。在現行門檻下，任何候選都會因為這一項被拒。
- `v68a_e2` 的 4v4 是 1072-976（.5234，CI .5018–.5450），略勝現任；但 tactic matrix 只有 OTS 16/27、CTS 15/27（門檻 20／16）。
- 自 v49 以來，每一次增加真實資料，tactic matrix 都掉到門檻以下（v55、v61、v68）。`v68a_e2` 失敗的項目是對隊友觸發特性、Follow Me 引導、Helping Hand、Trick Room 節奏，這些主要靠合成資料學習。最可能的原因是真實資料變多後，合成資料被稀釋。

**合成資料有效佔比（以加權後的樣本量計，未計 OTS 重複取樣）：**

| 版本 | 真實 rows | 合成權重 | 合成有效佔比 | tactic matrix OTS／CTS |
|---|---|---|---|---|
| v49 時期 | 50,852 | 0.35 | 約 15.1% | 20／16（通過） |
| v61 | 80,370 | 0.35 | 約 10.2% | 19／14 |
| v65、v68 | 64,754 | 0.35 | 約 12.3% | 16／15（v68a_e2） |
| v70（已上傳、未訓練） | 100,278 | 0.35 | 約 8.3% | 未測 |

「稀釋」是依過去結果做的推論，還沒有單獨驗證。本計畫的 v70b 會在增加真實資料的同時，把合成有效佔比拉回約 15%。

**使用者已決定：**

- 採納 protocol v3，參數用預設值（見步驟 1）。
- v70 改為 v70b（合成權重 0.68）後再跑。
- v70b 結束後，不論結果都轉向淺層搜尋。

## 1. 全域約束

**開工前只讀這些**（禁止全讀 `.okf`）：

- `docs/WORKLOG.md` 最上方 5 則
- `.okf/map-data-pipeline.md` §7 最後 5 條
- `docs/DIAGNOSTICS.md` §7.50–§7.53

**禁止事項：**

1. 不得在本機訓練。
2. 沒有 code-reviewer PASS，不得推送任何 Kaggle kernel。
3. WORKLOG 新條目一律用 `python data/scripts/worklog_prepend.py <entry.md>`。
4. 不得修改 `sim/`、不得 live、official 維持 `v49a_e2`。
5. 已上傳的 v70（合成權重 0.35，dataset `jeeptsai/pokemon-sd-bc-v70-data`）不得作為升版候選推送；只有在步驟 4 的條件成立時，才作為診斷對照組。
6. 不得用 protocol v3 重新判定 v66–v69。
7. 不得把 `docs/holdout_manifests/real_cts_hi_v70.json` 內的 replay 併入任何訓練資料。

**工具位置：**

- Kaggle CLI：`%LOCALAPPDATA%\Packages\PythonSoftwareFoundation.Python.3.9_qbz5n2kfra8p0\LocalCache\local-packages\Python39\Scripts\kaggle.exe`
- 暫存目錄：`%LOCALAPPDATA%\Temp\opencode\`
- 現有 ONNX：`kaggle_export\output_v49\v49a_e2.onnx`、`kaggle_export\output_v68\v68a_e2.onnx`、`kaggle_export_v69_out\v69a_e0..e7.onnx`

## 2. 步驟 1：正式採納 protocol v3

在 `docs/DIAGNOSTICS.md` 檔案最後新增 `### 7.54 Protocol v3 採納（2026-12-23，使用者同意）`。§7.51 的原始提案內容不改。內容如下：

1. **switch 專項改為相對現任 official 不退步**，在兩個 holdout 同時適用：
   - clean CTS hi：switch recall 與 precision 都不低於現任值（目前為 .1774 與 .3561）
   - holdout_v2：switch recall 與 precision 都不低於現任值（目前為 .184 與 .5375）
   - 基準是「現任 official」，升版後以新的 official 重新量測基準值
2. **過度換人防護**：候選在該 holdout 的預測換人率，不得超過人類實際換人率的 1.5 倍。
   - clean CTS hi：人類 10.52%（265／2,520），上限 15.8%
   - holdout_v2：人類 9.17%（1,636／17,838），上限 13.8%
3. 舊門檻 recall≥.21、precision≥.45 仍須回報，但不再阻擋。
4. **必報的診斷**（不阻擋）：
   - 用 `data/scripts/diag_switch_frontier.py` 回報 recall@P≥.45、AUC、分回合 recall、bootstrap CI
   - 在 `data/datasets/bc_v2_real_cts_holdout_v70_hi.npz` 回報同一組指標（僅供診斷）
5. **適用範圍**：只適用 v3 公告後才訓練的候選（v70b 起）。不追溯 v66–v69，也不因此自動升版任何既有候選。
6. **其他一切不變**：tactic matrix OTS≥20／CTS≥16、holdout_v2、CTS v4、OTS v4、OTS v5、template、rare、audit 等防護項目維持原門檻；primary 4v4 維持 2×1,024 場對現任 official，勝率大於 .5 且 Wilson CI 下界大於 .5。

同時：

- 用 `worklog_prepend.py` 寫一則 WORKLOG 條目，說明 v3 已採納及其參數。
- 在 `.okf/map-data-pipeline.md` §7 尾端新增一條：絕對改善門檻若連現任模型都達不到，會擋住所有候選；switch 專項因此改為相對現任不退步，並以 CI 回報。只新增，不改舊文字。

## 3. 步驟 2：建立 v70b 資料

### 3.1 重新合併

```
python data/scripts/merge_bc_datasets.py ^
  --real "%LOCALAPPDATA%\Temp\opencode\bc_v2_real_v70_priorcts.npz" ^
  --synth "%LOCALAPPDATA%\Temp\opencode\synth_v47.npz" ^
  --synth-scale 0.68 ^
  --out data/datasets/bc_v2_synth_v70b_priorcts.npz
```

### 3.2 驗證並記錄

- 總列數應為 126,222，replay 數 13,078，mode 為 cts 98,300、ots 27,922（與 v70 相同）。
- 權重總和應約為 117,728（真實約 100,087，合成 25,944 × 0.68 ≈ 17,642）。
- 合成有效佔比應約為 15.0%。計算方式：合成 replay（`syn_` 開頭）的 `sample_weight` 總和，除以全部 `sample_weight` 總和。
- 計算 sha256 並記錄。
- 再確認一次 replay_id 交集：與 `data/datasets/` 下所有檔名含 `holdout`、`fresh`、`v3low`、`cts_v4`、`template` 的 npz，以及 manifest 的 300 個 id，交集都必須是 0。

### 3.3 更正文件（reviewer N1、N2）

在 §7.53 尾端新增兩條「更正／補充」，不要改寫原有文字：

- **N1**：原本記錄的「v70 合法招式數 mean 3.664、不足 4 招占 15.2%（v65 為 3.893／10.3%）」用了不同分母。以相同定義重算的結果如下，prior-fill 品質與 v65 相當：
  - 只算有效槽：v65 3.893／10.3%，v70 3.898／9.9%
  - 算全部槽位：v65 3.690／15.2%，v70 3.671／15.3%
- **N2**：v70 訓練池跳過的 16 場中，有 15 場在 turn 1 就有完整動作，1 場（`gen9championsvgc2026regmd-2732169697`）沒有任何動作。這 16 場都已排除在訓練資料與 holdout 之外。

### 3.4 準備 Kaggle 檔案

- 複製 `%LOCALAPPDATA%\Temp\opencode\kaggle_v70\` 為 `kaggle_v70b\`：
  - 檔名改為 `train_v70b_kaggle.py`
  - `EXPECTED_DATA_SHA` 改為 v70b 的 sha256
  - npz 檔名改為 `bc_v2_synth_v70b_priorcts.npz`
  - `out_dir` 改為 `/kaggle/working/checkpoints/v70b_bc`
  - 其他訓練參數一律不動
- `kernel-metadata.json`：
  - id 為 `jeeptsai/pokemon-vgc-v70b-bc`
  - code_file 為 `train_v70b_kaggle.py`
  - dataset_sources 把 `pokemon-sd-bc-v70-data` 換成 `pokemon-sd-bc-v70b-data`
- 複製 `kaggle_export_v70\` 為 `kaggle_export_v70b\`：
  - 檔名改為 `export_v70b.py`，輸出名稱 `v70a` 改為 `v70b`
  - kernel id 為 `jeeptsai/pokemon-vgc-v70b-export`
  - dataset_sources 把 `v70-ckpts` 換成 `v70b-ckpts`
- 建立 `kaggle_v70b_data\`：放入 v70b npz 與 `dataset-metadata.json`（id `jeeptsai/pokemon-sd-bc-v70b-data`），執行 `kaggle datasets create`，並確認狀態為 ready。

### 3.5 預註冊 v70b

在 `docs/DIAGNOSTICS.md` 新增 `### 7.55 v70b 單軸預註冊`，並用 `worklog_prepend.py` 寫 WORKLOG 條目。內容：

- **實驗目的**：在合成有效佔比維持約 15% 的前提下，把真實 CTS 決策量增加約 1.7 倍，看 tactic matrix 能否回到門檻，同時保住其他指標。
- **相對 v69a 的改動**：只有訓練資料，從 v65 npz 換成 v70b npz。v70b 包含 v65 的 3,616 場，加上 2,512 場新的 no-showteam replay（rating 1500 以上），合成權重為 0.68。訓練參數沿用 v69a，包含 `--switch-margin-weight 1.5`、`--switch-margin-pos-weight 1.5`、`--gate-pos-weight 2.0`、`--protect-weight 1.5`、`--status-weight 1.25`、`--switch-weight 1.2`。
- **預期訓練量**：每 epoch 998 個 batch，共 7,984 步。
- **Gate**：依 §7.54 的 v3 判定 switch 專項；其他防護項目與 primary 4v4 沿用原門檻。
- **必須回報的項目**：
  - `diag_switch_frontier.py` 的診斷結果
  - 真實 CTS holdout 的診斷結果
  - OTS 相關指標（OTS v4、OTS v5 的 action 與 target，以及 holdout_v2 的 OTS action）。原因是真實資料中 CTS 的比例提高，需要確認 OTS 表現沒有被稀釋。

### 3.6 reviewer 複核

請 code-reviewer 針對 v70b 做複核。v70 的審查已 PASS，這次只需要確認以下幾點：

- v70b 的 sha、列數、權重總和、合成有效佔比
- 訓練腳本與 v70 的差異只有名稱與 sha
- replay_id 交集為 0
- Kaggle 資料集的狀態與 sha

## 4. 步驟 3：推送 v70b 並評估

1. reviewer PASS 後，推送 `kaggle_v70b`。等待 `jeeptsai/pokemon-vgc-v70b-bc` 狀態為 COMPLETE。
2. 下載輸出，確認有 8 個 `ckpt_epoch*_end_step*.pt`。把它們放進 `kaggle_v70b_ckpts\`（含 `dataset-metadata.json`，id `jeeptsai/pokemon-sd-bc-v70b-ckpts`），執行 `kaggle datasets create`，並確認狀態為 ready。
3. 推送 `kaggle_export_v70b`。完成後下載 `v70b_e0..e7.onnx`，記錄每個檔案的 sha256 前 8 碼。
4. 對 8 個 epoch 依序評估：
   - clean CTS hi：`python data/scripts/diag_model_errors.py --npz data/datasets/bc_v2_clean_cts_holdout_v63_hi_aux_sp.npz --onnx LABEL=PATH --min-rating 0 --json OUT`
   - switch 專項：`python data/scripts/diag_switch_frontier.py --npz <holdout> --onnx LABEL=PATH --min-rating 0 --bootstrap 2000 --seed 20261223 --json OUT`，分別對 clean CTS hi 與 holdout_v2 執行
   - tactic matrix：`python data/scripts/tactic_matrix.py --onnx PATH --json OUT`，以及加上 `--cts` 再跑一次
   - 其他防護項目：CTS v4、OTS v4、OTS v5、template、rare、audit，沿用 v56a 評估時的指令與 rating 門檻（見 WORKLOG 的 v56 條目）
5. **判定順序**：
   1. tactic matrix 須達 OTS≥20 且 CTS≥16。這是這條路線最主要的精神關卡。
   2. switch 專項須符合 v3。
   3. 其他防護項目須全部通過。
   4. 全部通過的 epoch，才跑 primary 4v4：`python deploy/eval/eval_cross_team.py --onnx <v70b.onnx> --baseline <v49a_e2.onnx> --bring4 --cand-preview heur --base-preview heur --teams 32 --opponents 2 --seeds 4 --seed 4242 --modes ots,cts --out OUT`，再用 seed 9001 跑一次，最後用 `python deploy/eval/summarize_cross_team.py A.json B.json` 彙整。
   5. 任一項未過即 reject，不 live，official 維持 `v49a_e2`。
6. 不論結果，都要執行下列記錄工作：
   - 在 `docs/DIAGNOSTICS.md` 新增 `### 7.56 v70b 結果`
   - 用 `worklog_prepend.py` 寫 WORKLOG 條目
   - 在 OKF 新增教訓

## 5. 步驟 4（可選）：驗證稀釋假說

**進入條件**：v70b 的 tactic matrix 通過門檻。

- 用已上傳的 v70 資料（合成權重 0.35，dataset `jeeptsai/pokemon-sd-bc-v70-data`，sha `09064a3a…`）跑 `kaggle_v70`。這是對照組，只做診斷，不作為升版候選。
- 事前在 WORKLOG 聲明這是診斷性對照。
- 只評估 tactic matrix 與 `diag_switch_frontier.py`。
- 解讀方式：
  - 如果 v70 的 tactic matrix 比 v70b 差，就能證實稀釋假說。
  - 如果兩者相當，代表 tactic matrix 退步另有原因，需要另外診斷。
- 如果 v70b 沒有通過 tactic matrix，就不做這一步，直接進入步驟 5。

## 6. 步驟 5：轉向淺層搜尋

v70b 結束後，不論結果，都要進行下列工作：

1. 在 OKF 新增一條通則：之後擴增真實資料時，必須同步調整合成權重，讓合成的有效佔比維持約 15%，並在預註冊中記錄調整前後的數值。
2. 由 plan agent 撰寫淺層搜尋的設計文件（`.opencode/plans/008-shallow-search.md`）。本計畫不實作。範圍依 `.opencode/plans/003-post-bc-roadmap.md` 第 4 節：
   - 模型產生 top-k 聯合動作候選
   - C 模擬器精算一回合的結果，傷害亂數直接列舉
   - 以 value head 評估結果
   - 同時行動的猜拳用小型矩陣賽局求混合策略
   - 評估方式：4v4 對現任 official、tactic matrix、實際換人率、單回合延遲
3. 設計文件需要列出兩項前提：
   - C 模擬器目前尚未支援的機制清單
   - value head 的準確度（clean CTS hi 約 .67）

## 7. 風險與回滾

| 風險 | 嚴重度 | 降低方法 | 回滾 |
|---|---|---|---|
| v3 被用來追溯重判舊候選 | 高 | §7.54 明定只適用 v70b 起的候選 | 撤回 §7.54，gate 不變 |
| v70b 的 tactic matrix 仍然不過 | 中 | 這是可接受的結果，據此關閉 BC 資料軸並轉向步驟 5 | 不升版即可 |
| 提高合成權重後，真實數據上的 action 或 target 退步 | 中 | 必報 OTS 指標與真實 CTS holdout 診斷 | 退回 v65 資料 |
| 合成權重 0.68 被當成討論戰術測試的特例 | 中 | 這是維持既有資料比例的通則，並已寫進 OKF | 不採用該資料 |
| CTS 比例提高使 OTS 防護項目退步 | 中 | OTS v4、OTS v5、holdout_v2 OTS action 門檻維持不變 | reject |

**全程不變的事項**：official 維持 `v49a_e2`、live 凍結、不修改 `sim/`、不修改凍結 holdout 的 npz。

## 8. 完成定義

- §7.54（v3 採納）已寫入，WORKLOG 與 OKF 已更新。
- v70b 資料已建立並通過驗證，sha 與合成有效佔比已記錄；§7.53 的更正已補上。
- v70b 的預註冊（§7.55）與 reviewer 複核已完成。
- v70b 的 8 個 epoch 都已評估，結果已寫入 §7.56 與 WORKLOG。
- 步驟 5 的 OKF 通則已新增，淺層搜尋設計文件的撰寫已排入下一步。
