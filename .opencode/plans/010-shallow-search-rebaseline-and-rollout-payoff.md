# 010 — 淺層搜尋增益驗證：C6 後重新量測、候選召回、rollout payoff

> 日期：2026-12-23
> 狀態：**步驟 1–4 已完成（2026-12-23/24，見 `docs/DIAGNOSTICS.md` §7.58–§7.61）**：C6 後重新量測（200 states/600 pairs、每候選 32 場、paired seeds、seed 31337）value top1 一致率 .500 CI [.430,.570]、mean Spearman .279 CI [.143,.409]、bias +.050、two-sided sum 1.323、fallback_unsupported 0；候選召回（正式預設）pure 20/27、any candidate 21/27、search chosen 20/27、search_harm 0（擴大候選 any 25/27）。步驟 3 方案 A（OTS only，seeds 4242/9001 各 2,048 場）：合併 2,063-2,033-0 **wr .5037，95% CI [.4884,.5190] → 未通過**。步驟 4 實作 rollout payoff（`SearchConfig` 新欄位＋health＋4 新 tests，共 11 tests OK）；預註冊原 count=8 在 tactic 防護 19/27＋13 timeout → 修訂 v2 count=4（使用者確認）：tactic matrix OTS **20/27**、`search_harm` 0、延遲 p95 495ms/max 634ms（診斷狀態）、eval avg 276/249ms，正式合併 **2,616-1,480-0 wr .6387 CI [.6238,.6532] → 主要指標與防護全過**。**僅成為候選**：官方維持 `v49a_e2`、live 凍結、`shallow_search=False` 預設；code-reviewer 初判 FAIL 唯一 B1 為 §5.5 必報 tactic matrix 情境分項缺漏（已補齊 §7.61），N2/N3/N4/N5/N6/N7 已修並補測試至 13 OK、N1/N8/N9 已記錄/限制說明，config 存入 `deploy/expectimax/search_configs/rollout4_sampled.json`，reviewer 複驗 **PASS（B=0）**，剩餘 N 級建議已記於 OKF/WORKLOG（Stage 2 前補 timeout 邊界、health 語意、補測；protocol 前補多對手/人類 replay 證據）；protocol 評估是否升版與 `opp_first_action=top1` 消融尚未執行；步驟 5–6 為條件式。**2026-12-24 補記**：Plan 011 推廣 gate G1–G5/G7 通過、G6 延遲/health 通過但 tactic `rollout_unfinished` 8/216=3.70% 經使用者 waiver（全數 `last_respects` 30 回合 horizon cutoff；正式 eval 0%；§7.62）；使用者決議採用 `rollout4_sampled.json` 為 official OTS 部署設定（見 plan 011、`deploy/expectimax/search_configs/README.md`），程式庫 `shallow_search=False` 預設保留、live ranked 仍凍結。
> 前一份計畫：`.opencode/plans/008-shallow-search.md`（設計）、`.opencode/plans/009-c-sim-deferred-mechanics-and-roll-api.md`（C 端，C0–C6 已完成）。
> 權威：行為以 `sim/` 與 `.okf/oracle-notes.md` 為準；進度與結果記入 `docs/WORKLOG.md`、`docs/DIAGNOSTICS.md`。本文件與實作衝突時以實作為準，並回頭更新本狀態行。

## 交接狀態（2026-12-23，plan agent 交給 build agent）

### 已完成

- Plan 009 的 C0–C6 全部實作並提交（`e8cad91`，之後 `897fd6b` 更新 OKF）。淺層搜尋現況：
  - 單一傷害 roll 以 `sim_step_forced_rolls` 精確列舉 16 段；多目標、多擊或無法判定時，退回 `roll_branches` 分支平均。
  - `_UNSUPPORTED_ABILITY_NAMES` 與 `_UNSUPPORTED_MOVE_NAMES` 已清空。Reg M-D 隊伍上的 `fallback_unsupported` 應為 0。
- Plan 008 的 Stage 0/1/2 基礎建設已完成：`deploy/expectimax/shallow_search.py`，7 tests。
- 價值診斷工具 `deploy/expectimax/diag_search_value.py` 已存在，結果記於 `docs/DIAGNOSTICS.md` §7.57。
- 現用 ONNX：`%LOCALAPPDATA%\Temp\opencode\kaggle_export\output_v49\v49a_e2.onnx`。

### 未完成，接手後要做的

1. 步驟 1：在 C6 之後的程式碼上重新量測價值診斷。**（2026-12-23 已完成，§7.58）**
2. 步驟 2：檢查 tactic matrix 的候選召回。**（2026-12-23 已完成，§7.58；`diag_candidate_recall.py`）**
3. 步驟 3、4：依步驟 1、2 的結果預註冊並評估。**（步驟 3 已完成：方案 A 評估未通過，§7.59；步驟 4 已完成：修訂 v2 count=4 主設定正式 4v4 合併 wr .6387 CI [.6238,.6532] 主要指標與防護全過，§7.61，僅成為候選；下一步 code-reviewer＋protocol 評估，top1 消融尚未跑）**

### 接手注意

- §7.57 與 WORKLOG 把「value 校準」列為下一步。本文件 §0.2 說明為什麼要先重新量測，以及為什麼單調校準修不了排序。接手後以本文件為準。
- Pilot 與價值診斷都是在 C0–C6 之前量的，數字不能直接沿用。
- Pilot 與診斷都使用 seed 4242，隊伍池與正式 manifest 重疊。在 pilot 上比較過的設定（A、B、C、D）不能當成正式證據。
- 搜尋只在 OTS 啟用，CTS 會退回純 policy。
- 步驟 1–4 是本機 Python 推論工作，由 build agent 執行即可，不需要 c-sim-verifier。步驟 5 才需要 code-reviewer 與 cloud-trainer。
- `.opencode/opencode.json` 有使用者尚未提交的變更，不要加入 commit。
- WORKLOG 新條目一律用 `python data/scripts/worklog_prepend.py <entry.md>`，而且插入與 `git commit` 分開執行。

## 0. 現況與本計畫要回答的問題

### 0.1 既有數字（全部在 C0–C6 之前量測）

| 項目 | 數字 |
|---|---|
| 4v4 OTS pilot：開搜尋對純 BC，同一個 ONNX，n=256 | 勝率 .488，95% CI .428–.549 |
| tactic matrix OTS：開搜尋 | 20/27，與純 BC 相同 |
| 價值診斷偏差：value 預測減 rollout 勝率 | +.081 |
| value 第一名與 rollout 第一名的一致率 | .475（40 個狀態、120 組候選） |
| 平均 Spearman | .161 |
| 每個候選的 rollout 數 | 4 |
| 平均延遲 | 約 21 ms／決策 |
| 因未支援機制退回純 policy 的決策 | 7.8% |

### 0.2 三個需要修正的判讀

1. **「value 排序接近隨機」尚未證實。**
   - 診斷用 4 場 rollout 的平均當參照值。單場結果的變異上限是 .25，所以 4 場平均的標準差上限也是 .25。
   - 候選之間的真實勝率差距若小於這個值，參照值本身就會把名次打亂，再好的 value head，一致率也高不了。
   - 每個狀態有 3 個候選時，Spearman 在「沒有關聯」下的標準差約 .71。40 個狀態的平均值標準差因此約 .11，.161 只比 0 高約 1.4 個標準差。
   - 現有資料無法區分「value 排序差」與「參照值太吵」。
2. **單調校準改變不了排序。**
   - 溫度或 Platt 校準只調整預測值的大小，同一狀態下候選的先後順序不變。
   - 所以校準不會改進一致率與 Spearman。它只影響偏差、矩陣賽局的 payoff，以及 value 與 policy 先驗的混合比重。
3. **數字是在 C0–C6 之前量的。**
   - 當時 7.8% 的決策因未支援機制退回純 policy，傷害亂數以 4 個分支的平均來近似。這兩項現在都已改變。
   - 精確列舉讓每組候選的模擬步數增加，延遲需要重測。

### 0.3 待檢驗的假設

| 編號 | 假設 | 既有證據 | 由哪一步檢驗 |
|---|---|---|---|
| H1 | value head 在走完一步之後的狀態上排序不可靠 | 一致率 .475、Spearman .161，但參照值太吵 | 步驟 1 |
| H2 | 對手動作只取第一名的預測，會高估守住與換人 | Stage 1 只對對手的第一名動作評分。v48 時期的同類原型就曾高估守住與換人，見 `.okf/lessons-process.md` 的 2026-12-22 v48 條目 | 步驟 4 |
| H3 | 達標動作不在候選裡，再好的評分也選不到 | 開搜尋後 tactic matrix 仍是 20/27 | 步驟 2 |
| H4 | 延遲或逾時吃掉增益 | pilot 逾時 0 次，可能性低 | 步驟 1、4 |

### 0.4 評估的解析度

- 2,048 場的 95% 信賴區間半寬約 ±2.2 個百分點。觀察勝率要超過 .522，下界才會高於 .5。
- 要穩定偵測 1 個百分點的增益，需要約 1 萬場。
- 搜尋每場約 0.15 秒，這是 pilot 的 38.5 秒除以 256 場。1 萬場的搜尋時間約半小時，本機負擔得起。精確列舉之後會變慢，以步驟 1 的實測為準。

## 1. 全域約束

**開工前只讀這些**，禁止全讀 `.okf`：

- `docs/WORKLOG.md` 最上方 3 則
- `.opencode/plans/008-shallow-search.md` §1.2、§2、§3
- `.opencode/plans/009-c-sim-deferred-mechanics-and-roll-api.md` 的狀態行
- `docs/DIAGNOSTICS.md` §7.57
- `.okf/lessons-process.md` §1（編碼與指令輸出）與 §3（WORKLOG 與 commit）

**禁止事項**：

1. 不得在本機訓練，見鐵則 #2。步驟 1–4 只做推論。
2. 不得修改 `sim/`。步驟 1–4 若發現模擬器問題，停下來，另外開 c-sim-verifier 的批次。
3. official 維持 `v49a_e2`、live 凍結、`shallow_search=False` 的預設值不變，直到有候選通過預註冊的 gate。
4. 沒有預註冊，不得跑 4v4 並把結果當成升版依據。
5. 診斷與調參不得使用 seed 4242 與 9001。這兩個 seed 保留給預註冊的正式評估。
6. 不得加入隊伍、物種或道具的 whitelist，也不得硬禁任何合法動作或目標。所有合法候選都要保留。
7. 不改 gate 門檻，也不改凍結的 holdout npz。評估設計若有調整，只能寫在預註冊中，而且只往前適用。
8. 驗證指令的輸出不要接 `| Select-Object -First N`。長時間執行的指令要把輸出寫進暫存目錄，再讀檔判讀。
9. WORKLOG 新條目一律用 `worklog_prepend.py`，插入與 `git commit` 分開執行。
10. `.opencode/opencode.json` 是使用者的變更，不納入 commit。

**工具位置**：

- 暫存目錄：`%LOCALAPPDATA%\Temp\opencode\`。診斷輸出建議放 `%LOCALAPPDATA%\Temp\opencode\search_diag\`。
- 診斷：`deploy/expectimax/diag_search_value.py`
- 搜尋：`deploy/expectimax/shallow_search.py`、`deploy/expectimax/test_shallow_search.py`
- 情境：`data/scripts/tactic_matrix.py`
- 4v4：`deploy/eval/eval_cross_team.py`、`deploy/eval/summarize_cross_team.py`

## 2. 步驟 1：C6 後重新量測（價值診斷）

### 2.1 修改 `diag_search_value.py`

1. **各候選共用亂數種子。**
   - 現況：`analyze_state` 對第 `ci` 個候選用 `seed + ci * 101`，對 base 動作用 `seed + 9999` 呼叫 `rollout_estimate`。
   - 改成全部共用同一個 `seed_base`。
   - 模擬器的亂數由 `_fork_rng` 決定，只依狀態與第幾場 rollout 而定，本來就各候選相同。要改的是 policy 抽樣與補位所用的 numpy 亂數。
   - 新增 `--paired-seeds`，預設開啟。關閉時保留舊行為，以便重現 §7.57。
2. **加入兩側對稱檢查。** 對每個收集到的狀態，用 `shallow_search._value_prob` 分別算 side 0 與 side 1 的勝率預測，並輸出兩者之和的平均。
3. **加入信賴區間。** 以狀態為單位，對一致率與平均 Spearman 做 2,000 次 bootstrap，輸出 95% CI。
4. **記錄 `fallback_unsupported`、`exact_roll_pairs`、`fallback_roll_pairs`。** `fallback_unsupported` 應為 0。

### 2.2 執行

先做小規模 smoke，確認指令可用並通過 `py_compile`：

```
python deploy/expectimax/diag_search_value.py --onnx "%LOCALAPPDATA%\Temp\opencode\kaggle_export\output_v49\v49a_e2.onnx" --teams 4 --max-states 6 --rollouts 4 --seed 31337
```

再跑完整版，輸出寫進暫存目錄：

```
python deploy/expectimax/diag_search_value.py --onnx "%LOCALAPPDATA%\Temp\opencode\kaggle_export\output_v49\v49a_e2.onnx" --teams 16 --max-states 200 --rollouts 32 --seed 31337 --out "%LOCALAPPDATA%\Temp\opencode\search_diag\diag_c6.json"
```

完整版約 25,000 場 rollout。依 §7.57 的耗時推估在半小時內，以實測為準。

### 2.3 判讀規則（執行前先寫進 WORKLOG）

- **一致率的 CI 下界高於隨機水準。** 每個狀態有 k 個候選時，隨機水準約為 1/k；診斷的預設設定下 k=3。這代表 value 排序有訊號，H1 不成立或影響有限，進入步驟 3。
- **CI 包含隨機水準。** 排序品質仍未證實。跳過步驟 3，直接做步驟 4，因為 rollout payoff 不依賴 value 的排序。
- **兩側預測之和。** 接近 1，代表 +.081 的偏差來自這些狀態本身對 side 0 有利。明顯大於 1，代表模型對「我方」一致的偏高。後者屬於固定偏移，不影響排序。

無論結果如何，都要在 `docs/DIAGNOSTICS.md` 新開一節記錄數字，並用 `worklog_prepend.py` 寫 WORKLOG 條目。

## 3. 步驟 2：候選召回檢查

### 3.1 新增 `deploy/expectimax/diag_candidate_recall.py`

對 `tactic_matrix.SCENARIOS` 的每個情境執行：

1. 用 `tactic_matrix._build_state(sim, builder)` 建立狀態。
2. 用 `shallow_search.generate_candidates` 產生 side 0 的候選，設定與正式評估相同。
3. 每個候選先用 `tactic_matrix._decode` 解碼，再交給該情境的 `check`。
4. 輸出 JSON 與逐情境的表格，欄位如下：
   - 純 policy 是否通過
   - 是否有任一候選通過
   - 第一個通過的候選排在第幾位
   - 候選總數
   - 搜尋實際選擇的動作是否通過

### 3.2 判讀

- **純 policy 未通過，但有候選通過。** 問題在評分，也就是 H1 或 H2。步驟 4 有機會修正。
- **純 policy 未通過，而且沒有候選通過。** 問題在候選產生，也就是 H3。可以在診斷用的 seed 下提高 `top_k_per_slot` 或 `max_targets_per_move` 再看一次。若提高後仍然沒有，代表 policy 沒有把達標動作排進前面，搜尋幫不上忙，需要訓練資料。把這類情境記到步驟 5 的前提。
- **純 policy 通過，但搜尋選了別的動作而未通過。** 搜尋會傷害戰術。這類情境列入步驟 3、4 的必報項目。

### 3.3 測試

新增 `deploy/expectimax/test_diag_candidate_recall.py`，至少兩個測試：

- 工具能在單一情境上輸出 JSON。
- 沒有候選通過時，召回為 False。

## 4. 步驟 3（條件式）：現行版的預註冊評估

**進入條件**：步驟 1 顯示 value 排序有訊號。

1. 在 `docs/DIAGNOSTICS.md` 撰寫預註冊，使用下一個可用編號，目前為 §7.58。內容包含目的、固定的搜尋設定、主要指標、防護項目與回滾條件。
2. **評估設計要先請使用者確認。**
   - Plan 008 §3.1 的設定是 `--modes ots,cts`，每個 seed 1,024 場。
   - 搜尋只在 OTS 啟用。CTS 場次的兩側都是純 BC，沒有資訊量，還會把整體勝率拉回 .5。
   - 建議改成只跑 OTS，並把 OTS 場次補到 2,048。
3. 指令，兩個 seed 各跑一次：
   ```
   python deploy/eval/eval_cross_team.py --onnx <v49a_e2.onnx> --baseline <v49a_e2.onnx> --bring4 --cand-preview heur --base-preview heur --teams 32 --opponents 2 --seeds 8 --seed 4242 --modes ots --shallow-search --out A.json
   python deploy/eval/eval_cross_team.py --onnx <v49a_e2.onnx> --baseline <v49a_e2.onnx> --bring4 --cand-preview heur --base-preview heur --teams 32 --opponents 2 --seeds 8 --seed 9001 --modes ots --shallow-search --out B.json
   python deploy/eval/summarize_cross_team.py A.json B.json
   ```
   `--teams 32 --opponents 2 --seeds 8 --modes ots` 每個 seed 是 1,024 場。
4. 同時跑 tactic matrix：OTS、開搜尋，並記錄 `search_health`。
5. 通過條件沿用 plan 008 §3：
   - 勝率大於 .5，而且 Wilson CI 下界大於 .5。
   - tactic matrix OTS 至少 20 項通過。
   - 換人率符合 protocol v3。
   - 單回合延遲在 1 到 2 秒內。
6. 通過也只是成為候選，不自動升版。未通過則進入步驟 4。

## 5. 步驟 4：rollout payoff

### 5.1 目的

直接檢驗「評分品質是瓶頸」。payoff 不再來自 value head，而是讓每個候選實際續打到比賽結束，以勝率的平均值評分。

### 5.2 設計：修改 `shallow_search.py`

**`SearchConfig` 新增欄位。** 預設值必須讓現有行為完全不變。

| 欄位 | 可選值 | 預設 |
|---|---|---|
| `payoff` | `"value"`、`"rollout"`、`"blend"` | `"value"` |
| `rollout_count` | 正整數 | 16 |
| `rollout_max_turns` | 正整數 | 30 |
| `opp_first_action` | `"sampled"`、`"top1"` | `"sampled"` |
| `blend_weight` | 0 到 1，rollout 所占的比重 | 0.5 |

**`_pair_value` 在 payoff 含有 rollout 時，對每一場 rollout 執行：**

1. 複製狀態。模擬器亂數的分歧方式沿用 `diag_search_value._fork_rng`，各候選相同。
2. numpy 亂數的種子由狀態決定，例如取 `st.rng.raw[0]` 的低位元。各候選相同，而且不使用呼叫端傳入的 `rng`。這樣同狀態、同設定會得到相同的 payoff。
3. 決定對手的第一回合動作。`"sampled"` 時用 `policy.choose_actions(sim, st, 1 - side, rng, _skip_search=True)` 抽樣；`"top1"` 沿用現況。我方的第一回合動作是該候選。
4. 走完第一回合後，雙方都以純 policy 續打到比賽結束或 `rollout_max_turns`。補位方式沿用 `rollout_estimate` 的做法。未分勝負的場次記為 0.5，並計入 health 的 `rollout_unfinished`。

**其他事項**：

- payoff 是各場結果的平均。`"blend"` 時為 `blend_weight × rollout + (1 - blend_weight) × value`。
- 每場 rollout 之間檢查時間上限。超過時，若已完成的場數達到下限，建議 8 場，就用平均值；否則退回純 policy。兩種情況都計入 health 的 `rollout_timeouts`。
- health 新增 `rollout_total`、`rollout_unfinished`、`rollout_timeouts`。

### 5.3 測試：加入 `test_shallow_search.py`

- 預設設定下，決策與 health 和修改前完全相同。
- payoff 落在 0 到 1 之間。
- 同一個狀態執行兩次，得到相同的 payoff。
- 搜尋前後，傳入的 `BattleState` 逐 byte 相同。
- 不同的候選拿到相同的亂數種子。
- 時間上限觸發時退回純 policy。

### 5.4 量延遲

在步驟 1 的診斷狀態上量 p50、p95、max。

- 依 §7.57 的耗時粗估，一場 rollout 約 40 毫秒。16 場乘以 2 到 3 個候選，約 1.3 到 2 秒，接近上限。
- 超過 1 到 2 秒時，先減少 `rollout_count`，暫不做平行化。

### 5.5 預註冊與評估

1. 設定在執行前固定，並寫入預註冊。`rollout_count`、`opp_first_action`、`blend_weight` 只能用診斷用的 seed 挑選。
2. 必報項目：
   - 4v4，設計同步驟 3。
   - tactic matrix OTS 的總數與各情境分項。
   - 步驟 3.2 列出的「搜尋會傷害戰術」的情境。
   - 換人率。
   - 延遲分布與 `rollout_unfinished`。
3. 建議的消融，放在同一份預註冊內：`opp_first_action` 的 `"sampled"` 對 `"top1"`，用來單獨檢驗 H2。
4. 通過條件同步驟 3。

### 5.6 判定

- **通過**：成為候選。先交 code-reviewer 審查，再依 protocol 評估是否升版。
- **未通過**：進入 §8 的分歧點。

## 6. 步驟 5（條件式）：把 rollout 蒸餾進 value head

**進入條件**：步驟 4 有增益，但延遲不符合實戰需求。

1. 先讀 `.okf/map-data-pipeline.md` §7。
2. 重建 BC 資料集。
   - C6 改了 `data/scripts/replay_to_sim.py`，現有的 npz 與目前的管線不一致。
   - 重建後記錄 sha256，並確認與所有 holdout 的 replay_id 交集為 0。
3. 在本機用推論產生自打 rollout 的勝負標籤。這一步不訓練。
4. 撰寫預註冊，並通過 code-reviewer。
5. 在 Kaggle 微調 value head。腳本必須是純 ASCII，並具備 checkpoint 續訓。
6. 完整走一次 gate，並與步驟 4 的延遲比較。

## 7. 步驟 6（條件式）：Stage 2 與 Stage 3

只在 1 回合搜尋通過預註冊評估之後進行，範圍依 plan 008 §2.4 與 §2.5：

- **Stage 2 矩陣賽局。** payoff 必須先校準，因為矩陣賽局會比較 payoff 的大小。
- **Stage 3 CTS 信念。** 需要使用者同意方案後另案設計。

## 8. 分歧點：需要使用者決定

如果步驟 4 在足夠的場次下仍然沒有增益，淺層搜尋即可結案為「已量測、無增益」。屆時請使用者在三個方向中選擇：

1. 進入自打對弈訓練，見 `.opencode/plans/003-post-bc-roadmap.md` 第 4 節。
2. 解凍 live，用天梯實戰回饋。
3. 先做檢討與組隊工具，見 plan 003 第 3 節的 Phase 2.6。

## 9. 暫緩的項目

| 項目 | 何時再處理 |
|---|---|
| C1–C5 列出的 N 級邊緣機制，例如 Gravity 對 semi-invulnerable 的取消、部分天氣的逐隻效果 | tactic 情境或實戰 replay 碰到時 |
| C1–C5 的 turn 與 multiturn golden 測試 | 解凍 live 之前補一批，交 c-sim-verifier |
| BC 資料集重建 | 步驟 5 的前提 |
| CTS 下的搜尋 | Stage 3 |

## 10. 風險與回滾

| 風險 | 嚴重度 | 降低方法 | 回滾 |
|---|---|---|---|
| 診斷仍因參照值雜訊而誤判 | 中 | 每個候選 32 場以上、共用亂數種子、回報 CI | 增加場數後重新量測 |
| 在 seed 4242 或 9001 上調參，正式評估失去意義 | 高 | 診斷一律使用其他 seed | 換 seed 重跑診斷 |
| rollout payoff 的雜訊讓搜尋選到運氣好的候選 | 中 | 共用亂數種子、與 policy 先驗混合、必報消融 | 調整 `blend_weight` 或停用 |
| 延遲超過 1 到 2 秒 | 中 | 先量延遲；時間上限與退回機制 | 減少 `rollout_count` 或停用 |
| 搜尋改善了 4v4，卻傷害 tactic matrix | 中 | 兩者都列為必報項目 | 不升版 |
| 評估設計的變更被視為放寬 gate | 中 | 事先寫進預註冊，並取得使用者同意 | 沿用 plan 008 §3.1 的原設定 |

## 11. 完成定義

- 步驟 1、2 完成，結果寫入 `docs/DIAGNOSTICS.md` 與 WORKLOG。
- 依步驟 1、2 的結果，完成步驟 3、4 中適用者。每個評估都有事前的預註冊。
- Plan 008 與本文件的狀態行已更新。
- 除非有候選通過完整 gate，否則 official 維持 `v49a_e2`，live 維持凍結。
