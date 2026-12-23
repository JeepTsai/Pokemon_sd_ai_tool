# 008 — 淺層精確搜尋（shallow search）設計文件

> 日期：2026-12-23
> 狀態：**設計文件＋Stage 0/1/2 infra 已實作（2026-12-23）**：`deploy/expectimax/shallow_search.py`（opt-in、預設關閉）＋6 tests／`diag_search_value.py`；tactic matrix OTS 20/27（=baseline）／CTS fallback 16/27，4v4 OTS pilot n=256 為 125-131（.488，CI .428-.549，無顯著增益）、avg ~21 ms/decision、fallback_unsupported ~7.8%；value head 1-ply 診斷（40 states/120 pairs）pred mean .5685 vs rollout .4875（bias +.081、ECE .165、top1 一致 .475、Spearman .161）→ value head 高估且排序接近隨機，先校準/改 payoff 再 ablation。Stage 3 CTS belief 未做；C 端 deferred 規劃見 `009-c-sim-deferred-mechanics-and-roll-api.md`（含精確 damage-roll API）。official 維持 `v49a_e2`、live 凍結。**2026-12-23 補記**：plan 009 的 C0–C6 已全部完成，§1.1 的 C 端缺口已補齊。§1.2 與上述 pilot、診斷數字都是在 C0–C6 之前量的，而且診斷的參照值雜訊偏大；重新量測與後續步驟改依 `.opencode/plans/010-shallow-search-rebaseline-and-rollout-payoff.md`。**2026-12-23 補記**：plan 010 步驟 1/2 已完成（`docs/DIAGNOSTICS.md` §7.58）：C6 後 200 states 重新量測 value top1 一致 .500 CI [.430,.570]、Spearman .279 CI [.143,.409]、bias +.050 → 排序有訊號；候選召回正式預設 any 21/27、search_harm 0。**步驟 3（方案 A，OTS only，seeds 4242/9001 各 2,048 場）已完成且未通過（§7.59）**：合併 2,063-2,033-0、wr .5037、95% CI [.4884,.5190]；tactic matrix 20/27、延遲 p95 107.8ms/max 204.4ms、switch rate 0.52%、fallback 全 0；維持 `shallow_search=False` 預設、official `v49a_e2`、live 凍結，下一步進 plan 010 步驟 4（rollout payoff：實作/11 tests/延遲診斷/預註冊 §7.60 已完成；原 count=8 在 tactic 防護 19/27＋13 timeout，修訂 v2 count=4 後 tactic 20/27、search_harm 0、延遲 p95 495ms；正式 4v4 合併 2,616-1,480-0 wr .6387 CI [.6238,.6532] 主要指標與防護全過，§7.61 → **僅成為候選**，official 維持 `v49a_e2`、live 凍結、`shallow_search` 預設關閉，下一步 code-reviewer 審查→protocol 評估升版；top1 消融尚未跑）。
> 依據：`.opencode/plans/003-post-bc-roadmap.md` 第 4 節（Phase 3）、`.opencode/plans/007-protocol-v3-v70b-then-shallow-search.md` 第 5 節。
> 權威：規則行為以 `sim/` + `.okf/oracle-notes.md` 為準；進度與結果記入 `docs/WORKLOG.md`、`docs/DIAGNOSTICS.md`。

## 0. 背景與目的

v70b（protocol v3 首個候選，合成權重 0.68、合成有效佔比 14.69%）結果為 **reject**：
- tactic matrix OTS 最高 18/27（e0；其餘 16–17）、CTS 最高 18/27（e3；範圍 14–18），未達 OTS≥20／CTS≥16 的全 epoch 門檻；
- holdout_v2 switch precision 全 epoch 低於現任 official `v49a_e2`（.477–.676 vs .5375；e2–e7 全 < .5375），clean CTS hi switch recall 在 e0–e3/e5 也低於 .1774；
- 但真實資料擴增帶來明確提升：clean CTS action/target/value/protect/status 全 episode 達原絕對門檻，holdout_v2 action/target/OTS action、CTS v4、OTS v4/v5、template、rare 皆持平或改善。

結論：BC 資料與 loss 軸（v57–v70b）已接近瓶頸；依使用者決定，**不論 v70b 結果，下一步轉向淺層搜尋（inference-only，不重訓）**，以 policy 先驗 + C 模擬器精算 + value head 改善決策，而不是再堆 BC loss/資料。

## 1. 前提（實作前必須確認）

### 1.1 C 模擬器目前尚未支援／仍為近似的機制清單

以下清單來自 `map-sim-engine.md`、`docs/DIAGNOSTICS.md`、`docs/WORKLOG.md` 與 `data/README.md`；實作搜尋前必須先決定「補齊」或「在偵測到時 fallback」：

1. **Illusion（Zoroark）能力本體**：資料管線已處理 `|replace|` 歸戶，但 C 引擎尚未建模破功前的假冒 species/屬性與部分失敗條件（`sim/` 未建模 Illusion；`ids.h` 只預留 `MON_PERM_ILLUSION_BROKEN`）。
2. **Neutralizing Gas、Steam Engine**：`lessons-coding-c.md` 殘留 N 已列未實作；Ability Shield 僅在部分 setAbility 路徑（Trace/Mummy/Wandering Spirit）有處理，非全域建模。
3. **Commander（Dondozo/Tatsugiri）**：資料管線／文件列為模擬器未支援機制。
4. **Encore/Disable 選招互動**：Encore 已對「強制失效招無目標」以 pass 近似（避免 validation rc=-3 停場），但完整禁用/強制選招語意仍屬近似。
5. **`mon_grounded` 的邊界**：未包含 Gastro Acid / Mold Breaker / Gravity / Ingrain / Smack Down / Iron Ball / Roost（M3g 註記）。
6. **onFoeTryMove 的 target-all 例外**：perishsong / flowershield / rototiller 等未逐一細分（M3g 註記）。
7. **動態招式屬性/威力邊界**（如 Weather Ball 動態屬性/威力等，data/README 已知近似）與其他未列入校準案例的 Champions/VGC 新效果。
8. **資料管線近似（僅影響訓練資料，不影響 live search）**：pivot 換人近似、revive/resync HP 對齊、empty active slot、PRNG seed 由 replay_id 衍生、`--hp-tolerance` 容忍。

**搜尋層紀律**：
- 搜尋只能使用 `sim.legal_actions`／`sim.step` 與 encode 可見觀測；不得用 species/team whitelist 或特例腳本。
- 若目前狀態含上述未建模機制（例如 active 有 Zoroark/Neutralizing Gas/Steam Engine/Commander 或招式為 Encore/Disable 相關），搜尋層必須**偵測並 fallback 回原 policy**（記 health 計數），不得默默用錯誤模擬結果改決策。
- 所有合法目標（含 ally-target 點火／WP／Justified／主動犧牲）與所有合法動作（Protect/switch/Mega/太晶）必須保留在候選空間，由 value/矩陣賽局評估，不 hard ban。

### 1.2 Value head 準確度與校準

- 現任 official `v49a_e2`：clean CTS hi value acc **.6665**；holdout_v2 .7262；CTS v4 .7252；OTS v4 .6149。
- v70b 8 epochs：clean CTS hi value acc **.6759–.6822**；holdout_v2 更高（約 .73–.76）；但 value 是在 BC 分佈上訓練的勝率分類，**未經搜尋分佈校準**，且在 CTS 隱藏資訊下可能高估。
- 要求：搜尋前先量測 value head 在 1-ply 候選上的排序品質／校準（ECE/Brier、候選間 Δvalue vs 實際勝率），若無增益則不進搜尋主線（003 §4「先度量再加演算法」）。

## 2. 設計範圍（依 003 第 4 節）

### 2.1 候選產生（model top-k joint actions）

- 以 BC policy 的 factorized heads（合法遮罩後）產生每槽 top-k 動作類別（含 move/switch/Protect/Mega/太晶），以及對應 target 候選（顯式目標招的 ally/foe 所有合法 target）。
- 聯合動作候選 = 兩槽候選的笛卡兒積，依 policy log prob 排序取前 K（初始 K=4–8，可調）；Mega/太晶決策作為聯合動作的額外維度（若 head 支援）。
- 保留所有合法 target 名稱與 ally-target 選項；不得用 heuristic 刪除特定招式或隊友目標。
- 對手候選：以同一 policy（或對手模型）在相同可見觀測下產生 top-k；OTS 用完整資訊，CTS 需另定義 belief/遮罩（見 §2.5）。

### 2.2 C 模擬器精算一回合結果

- 對每個「我方候選 i × 對手候選 j」呼叫 C 模擬器 step（`sim_step`/批次 rollout API），取得下一狀態與我方 value。
- **傷害亂數 16 段直接列舉**：使用既有 `sim_damage_preview`／精確傷害公式枚舉 `roll ∈ [85..100]%`（或引擎 16 段 roll vector），以期望值或分佈加權計算 payoff，不用蒙地卡羅抽樣；命中/要害/追加效果若為亂數，先以引擎可枚舉範圍加權（或在 v1 明確列為未展開項並記錄近似）。
- 必須維持確定性：固定 seed／枚舉順序，相同狀態與候選必須產生相同 payoff；不得寫回或污染 `BattleState`（使用副本）。
- 一回合深度（1-ply）優先；2-ply 僅在 1-ply 有增益後再評估。

### 2.3 Value head 評估結果

- payoff(i,j) = 我方下一狀態的 value head 機率（可能加上：存活/HP/擊倒數等由狀態直接計算的輔助項，但須事前預註冊且非 team-specific）。
- 若一回合後遊戲結束，直接用勝負（±1 或 0/1）覆蓋 value。
- 以 value head 輸出經校準（例如 temperature/Platt，只用 validation split，不可用 holdout 調參）後作為 payoff；先做純 BC value 的 baseline ablation。

### 2.4 同時行動猜拳與混合策略

- 聯合動作同一回合雙方同時選招，形成 K×K payoff 矩陣 A（我方 i vs 對手 j）。
- 以小型零和矩陣賽局求解混合策略（fictitious play / regret matching；K≤16 時可用精確 LP），輸出我方混合分佈與期望 value；再依分佈抽樣或取上限策略（需 ablation）。
- 目的：避免 deterministic argmax 被剝削，符合 PLAN §2.2「近似納許均衡（Mixed Strategy）」；矩陣賽局僅在 payoff 可信時啟用，否則退回 policy 分數。
- 需報告：混合策略熵、與純 argmax 的胜率差、被固定對手利用的 exploitability（小型矩陣精確值）。

### 2.5 CTS 隱藏資訊（必要前提）

- C 模擬器 `sim_step` 需要完整 `BattleState`；live CTS 只有部分對手配置可見，**不可用隱藏真實配置做搜尋**（否則離線/線上不一致且作弊）。
- 選項：(a) v1 搜尋僅在 OTS 或對手配置已完全揭露的狀態啟用；(b) CTS 以 meta 配置池建 K 個 belief particle worlds，對每個 world 以可見觀測推演並平均 payoff（條件式，成本高，需另案評估）。
- 任何 CTS world 必須來自公開可得的配置先驗，不可讀取 replay 隱藏欄位；實作前需與資料管線契約對齊。

## 3. 評估方式（事前預註冊；任何 gate 修訂只能往前適用）

1. **4v4 對現任 official**：固定 manifests（seeds 4242/9001，`--bring4 --cand-preview heur --base-preview heur --teams 32 --opponents 2 --seeds 4 --modes ots,cts`），每 seed 1,024 場，共 2,048 場；比對「同 ONNX 純 BC」vs「同 ONNX + 淺層搜尋」的 paired 胜率與 Wilson CI；對 official 的 gate 沿用 protocol v2（wr>0.5 且 CI 低界>0.5）。
2. **tactic matrix**：OTS≥20／CTS≥16（沿用現行門檻）；同時看 27 個 scenario 分項，避免搜尋只修某一類。
3. **實際換人率**：報告候選 predicted switch rate 與人類實際換人率（clean CTS hi 10.52%、holdout_v2 9.17%），須 ≤1.5× 人類（protocol v3）；避免搜尋造成 over-switch。
4. **單回合延遲**：CPU 單核（本機無 GPU）量測 p50/p95/max；目標在 45 秒回合限制內，單一決策總延遲 <1–2 秒（PLAN §4.1／003 §0 合理算力預算），並記錄候選數 K、模擬次數、矩陣求解時間；超時則 fallback 純 BC。
5. **消融**：純 BC vs +1-ply value rerank vs +矩陣賽局；value 校準前後；不同 K（2/4/8）；OTS/CTS 分開報告。
6. **guardrail**：不得退步現有 holdout_v2、CTS v4、OTS v4/v5、template、rare、audit；client_health invalid/error_retry/default=0。

## 4. 分階段落地（建議順序）

- **Stage 0（度量／工具）**：1-ply C 模擬 payoff 計算器 + 單元測試（16 roll 列舉、確定性、狀態不污染、unsupported 偵測 fallback）；在固定 replay/state 上驗證 payoff 與 C 傷害預覽一致。
- **Stage 1（action/target rerank）**：只對 top-k action/target 候選做 1-ply value rerank（不含矩陣賽局）；先於 OTS 衡量 4v4/tactic/latency。
- **Stage 2（矩陣賽局）**：加入 K×K payoff matrix 混合策略；評估 exploitability 與 4v4 增益。
- **Stage 3（CTS belief）**：條件式；僅在 §2.5 方案獲同意且 Stage 1/2 有增益時實作。
- 每一階段獨立預註冊與 reviewer 審查（不改 gate、不 live；official 維持 `v49a_e2` 直到新候選全過）。

## 5. 風險與回滾

| 風險 | 影響 | 降低方法 | 回滾 |
|---|---|---|---|
| C sim 未支援機制導致搜尋失真 | 高 | §1.1 偵測清單 + fallback 純 BC + health 計數 | 關閉搜尋回純 BC |
| value head 未校準，payoff 選錯 | 高 | 先做 value 校準/排序診斷；以 paired ablation 驗證 | 只保留 policy 分數 |
| 單回合延遲超標 | 中 | 候選上限 K、批次模擬、超時 fallback | 降 K 或停用 |
| CTS 使用隱藏資訊作弊 | 高 | 只用可見觀測/belief prior；禁止讀 hidden fields | 停用 CTS 搜尋 |
| 搜尋只改善 tactic 卻退 4v4 | 中 | 4v4 primary 與 tactic matrix 雙 gate、paired 比較 | reject 不升版 |
| over-switch | 中 | protocol v3 換人率上限；報告 predicted vs human | 調門檻或停用 |

## 6. 完成定義

- Design 文件（本檔）完成，含 §1 兩項前提（C 模擬器缺口清單、value head 準確度 ~.67）。
- 後續實作需另案：Stage 0 工具與測試 → 預註冊 → reviewer PASS → 離線評估（4v4/tactic/換人率/延遲）→ 才決定是否進 Stage 1/2。
- 全程不修改 `sim/` 除非另有 c-sim-verifier 審查的獨立 sim 修正案；不在本機訓練；official 維持 `v49a_e2`、live 凍結。
