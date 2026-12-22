# 模型診斷報告（2026-12-22；v41 vs v47）

> 目的：在繼續訓練前建立可信評估與失敗分類；本檔為診斷快照，行為真相仍在程式與 Oracle，
> 進度真相在 `docs/WORKLOG.md`。重現指令與原始 JSON 見文末。

## 1. 評估集與工具

- 凍結 human holdout：
  - `fresh1/recent_bc.npz`：120 replays / 1,722 rows（rating>=1500；實際 OTS 僅 37 slot 決策，CTS 2,690）。
  - `data/datasets/bc_v2_chunk6_aux_sp.npz`：179 unseen replays / 2,472 rows（OTS 20 slots，CTS 3,745；sha256 `C6A9CCEE...`）。
  - **新增** `data/datasets/bc_v2_holdout_v2_aux_sp.npz`：868 unseen raw replays 中 accepted 855、samples 11,814（OTS 168 / CTS 11,646；rating>=1500 後 11,502 rows、OTS 42 slots / CTS 17,757），sha256 `5072EFF0...A83`；skipped 13（主要 incomplete leads 11）。
  - 注意：human OTS 決策樣本仍極少（fresh1 37、holdout_v2 42），OTS 百分比變動以數個 slot 計，不能單獨作決策依據。
- 新增診斷工具：
  - `deploy/eval/eval_cross_team.py`：新增 `--modes`、Wilson 95% CI、paired per-game records、manifest/params 寫入 JSON（並修正 by_mode 統計順序）。
  - `data/scripts/diag_model_errors.py`：real-only human replay 分項診斷（action top1/top3、switch recall/precision、target 遮罩/teacher-forced 準確率、value acc/Brier、OTS/CTS、rating bucket、move 類別、confusion、ally-target、錯誤例）。
  - `data/scripts/diag_tactic_logits.py`：tactic_matrix 逐 scenario 輸出 raw/heuristic action top-k、target logits per move、`_pick_target` 結果與 value。

## 2. 擴大 cross-team 評估（v47 vs v41）

每個 manifest：32 teams × 2 opponents × 4 seeds × OTS/CTS × 先後手 = **1,024 games**。

| manifest seed | overall W-L-D (wr, 95%CI) | OTS | CTS |
|---|---|---|---|
| 4242 | 552-472 (0.539, 0.508..0.569) | 283-229 (0.553, 0.510..0.595) | 269-243 (0.525, 0.482..0.568) |
| 9001 | 523-501 (0.511, 0.480..0.541) | 274-238 (0.535, 0.492..0.578) | 249-263 (0.486, 0.443..0.529) |
| 合併 2,048 | 1,075-973 (**0.525**, 0.503..0.546) | 557-467 (**0.544**, 0.513..0.574) | 518-506 (0.506, 0.475..0.536) |

- 先前 128-game 評估（v47 vs v41 62-66、0.484）落在小樣本雜訊內，**不能單憑 128 games 判 v47 退步**；擴大後 v47 對 v41 小幅正向，主要來自 OTS，CTS 大致持平。
- archetype 仍不穩定：seed 4242 中 rain/snow/trick_room 偏低（balance 較佳）；seed 9001 snow 較佳、rain/trick_room 偏低；需分 archetype 追蹤，不能只看整體平均。
- audit：`friendly_fire_dmg=0`、`step_fail=0`、`step_retry=0`；ally_target 有出現但無傷害型 friendly fire。

## 3. Real-only human replay 分項（v41 / v47）

| eval set | action top1 all / OTS / CTS | top3 | switch recall / precision | target acc all / OTS / CTS | value acc / Brier |
|---|---|---|---|---|---|
| fresh1 | v41 .6036 / .4865(37) / .6052; v47 .6062 / .4324(37) / .6086 | .960 | .242/.547 → .223/.573 | .5526 / .7222 / .5505 → .5646 / .7222 / .5627 | .7253/.1773 → .7364/.1704 |
| chunk6 | v41 .5912 / .4000(20) / .5923; v47 .5997 / .4000 / .6008 | .960 | .210/.432 → .190/.559 | .5761 / .7000 / .5755 → .5842 / .7000 / .5836 | .7095/.1851 → .7197/.1809 |
| holdout_v2 | v41 .5888 / .5000(42) / .5890; v47 .5942 / .5000 / .5944 | .957/.960 | .202/.467 → .182/.549 | .5719 / .5417 / .5720 → .5730 / .5417 / .5731 | .7189/.1804 → .7259/.1769 |

- **Action 排序**：top1 約 0.59–0.60，但 top3 約 0.96 → 多數正確動作已在候選前三名，弱點是 top-1 區辨與排序，適合做 rerank/search。
- **Action 類別**（holdout_v2）：physical ~.70、special ~.65–.67、Protect ~.44–.51、status ~.45–.50、Fake Out ~.94–.96；switch recall 僅 .18–.24、precision .43–.57（模型仍明顯偏向出招不換人）。
- **Target**：整體 teacher-forced target acc 僅 ~.57；ally target actual ~106，v47 命中 42（v41 32），仍有 ~60% ally target 漏選；且 v47 `pred_ally_when_foe` 約 28（v41 29），不是單純偏 ally。
- **Value**：v47 小升（acc +0.7~1.1pp、Brier 改善）但校準仍非完美。
- **Top action/move confusion**：Protect↔Close Combat / Sucker Punch / Moonblast；Blizzard↔Freeze-Dry；Kowtow Cleave↔Sucker Punch；Bitter Blade↔Shadow Sneak；反映招式效果/節奏/位置特徵不足，而非單純 slot 編號亂。

## 4. Tactic matrix 失敗歸因（OTS）

- v41/v47 同為 **12/27 OTS**、**11/27 CTS**（總分相同但項目轉移；部分 scenario 單一 check 過嚴，需保留作為診斷而非唯一 gate）。
- **Ally trigger（0–1/7）主因是 action head 把觸發招排在預設攻擊招之後**，不是 target head 單獨問題：
  - 例 `wp_aqua_jet`：Primarina raw top Moonblast .892 / Hyper Voice .402 / **Aqua Jet -0.076**；`justified_dark`：Incineroar Flare Blitz .752 / Fake Out .650 / **Knock Off .314**；`storm_drain_surf`：Moonblast .800 / Hyper Voice .117 / **Surf .041**；`flash_fire_lava_plume`：Heat Wave 1.209 / Lava Plume .579。
  - 即使 target head 對某些單體招偏好 ally（例 Aqua Jet target logits ally0 +0.90 vs foe +0.44），policy `obs_blend` 的對手傷害加分／ally penalty 會把 target 拉回 foe（`_pick_target` 選 foe）；代表 action head 與 target heuristic 都短視，需 value/1-ply 或狀態條件特徵。
- **Parting Shot**：v47 `parting_shot_normal_foe`/`perish_ally` 在 OTS PASS，但 `parting_shot_blocked_response` FAIL（選 Parting Shot→foe1；被 Good as Gold 擋）；action head 未學到 blocked status 條件。
- **Protect/switch**：`protect_low_hp`/`repeat_protect_streak1`/`threatened_switch` 仍在 v41/v47 FAIL；`obs_blend` 與 action head 偏低估防守/換人價值。

## 5. 對下一步的建議（依優先順序）

1. **先做 1-ply / top-k value rerank（最直接對應診斷）**：action top3 已 0.96，但 top1 與 ally-target/Protect/switch 決策弱；用 C sim 對 top-k 聯合行動（保留所有合法 ally/foe targets）算期望傷害/KO/速度/場地/存活 + value head 重排，先量測 latency 與 cross-team/ tactic matrix，避免寫 whitelist。
2. **通用 move-effectiveness / block 特徵**：由 state ability/item/status 與招式資料計算「這招對這個目標是否被免疫/被擋/是否有效」特徵給 pointer/target head（Good as Gold/Soundproof、Fake Out 免疫、Prankster vs Dark、Protect streak 等），處理 blocked Parting Shot 與 status 類低分，不寫 specific species 規則。
3. **Target 與 switch 專項改進**：增加真實 ally-target 與換人樣本（不靠單純拉高 weight，v43 已證明會過度換人）；評估 target head 與 `obs_blend` 的交互（是否需要在 rerank 中讓 target head 與 value 共同決定，而不是固定 damage score）。
4. **建立 v48 前的 promotion gate（擴大後）**：至少兩個 32-team × 1024-game manifests、real-only human holdout（OTS 樣本需擴大）、tactic_matrix 分項與 rare_tactic_eval、client_health；不再以 128 games 或單一項目升/退版。
5. **持續補 OTS 真資料**：目前 human OTS 決策僅 ~37–42 slots，統計功效不足；優先補抓 bo3/OTS replay 並凍結新 holdout。

## 6. 重現指令與原始檔（暫存路徑）

```bash
# expanded cross-team (2 manifests, 1024 games each)
python deploy/eval/eval_cross_team.py --onnx <v47.onnx> --baseline <v41.onnx> \
  --teams 32 --opponents 2 --seeds 4 --modes ots,cts --seed 4242 --out out_4242.json
python deploy/eval/eval_cross_team.py --onnx <v47.onnx> --baseline <v41.onnx> \
  --teams 32 --opponents 2 --seeds 4 --modes ots,cts --seed 9001 --out out_9001.json
# real-only human diagnostics
python data/scripts/diag_model_errors.py --npz <holdout.npz> \
  --onnx v41=<v41.onnx> --onnx v47=<v47.onnx> --min-rating 1500 --json out.json --md out.md
# tactic logits
python data/scripts/diag_tactic_logits.py --onnx <v41.onnx> <v47.onnx> \
  --ally-damage-penalty 3.0 --json tactic_ots.json --md tactic_ots.md
```

原始檔：`C:\Users\jepk0\AppData\Local\Temp\opencode\{diag_fresh1_v41_v47,diag_holdoutv2_v41_v47,diag_chunk6_v41_v47,diag_tactic_ots,diag_tactic_cts,cross_team_v47_vs_v41_1024,cross_team_v47_vs_v41_1024b}.{json,md}`。
