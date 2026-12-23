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

## 7. 後續（v48 與通用機制戰術評分，2026-12-22）

### 7.1 通用觀測機制戰術評分（`deploy/inference/mech.py`）
- 只使用 `sim.encode` 可見 ids/floats + 靜態 move/ability/item 表（OTS/CTS 同一套、不讀 CTS 隱藏欄位）；僅加有界分數，不刪除/禁用任何合法動作或 target（含 ally target）。
- 覆蓋：隊友觸發（WP、Justified、Storm Drain、Water Absorb、Flash Fire、Thermal Exchange...，含致死傷害不給 bonus）、Good as Gold/Soundproof/Bulletproof 封鎖、低 HP Protect（含連續使用衰減）、Wide/Quick Guard、Follow Me/Rage Powder、Helping Hand、受威脅換人減傷。
- 以 `OnnxPolicy(tactical_scoring=True, tactical_action_weight=3.0)` 為預設；`--no-tactical` 可 ablation；`FakePolicy` fallback 維持舊行為通過 18 項 showdown client 測試；新增 `deploy/inference/test_mech.py` 5 項測試。
- Tactic matrix（`ally_damage_penalty=3.0`）預設 vs `--no-tactical`：
  - OTS：v41 **17/27**（raw 12）、v47 **22/27**（raw 12）、v48 **19/27**（raw 14）
  - CTS：v41 **15/27**（raw 11）、v47 **15/27**（raw 11）、v48 **19/27**（raw 14）
- 同模型 1024 games（v47+機制 vs v47 raw，seed4242，`--no-def` 去除防禦項）：508-516=**0.496**（95%CI 0.466..0.527）→ 對一般對局 neutral、主要修 tactic/rare 決策；v47+完整機制 vs v47 raw 512 games 246-266=0.480（CI 0.438..0.524，noise）。

### 7.2 v48 training ablation（同一份 `bc_v2_synth_v47.npz`，加長 cosine schedule）
- Kaggle `jeeptsai/pokemon-vgc-v48-bc`（init/ref v41_best，8 epochs、lr 4e-5、warmup150、KL0.10、seed52 同 split、batch128；code-reviewer PASS，N 建議已記錄）；最終 best epoch7 step5480 val_loss **2.8409**（v47 2.9294）、val action_acc .5376（OTS .4566/CTS .5602）、target .5463、value .6908；ONNX `output_v48\v48.onnx`；checkpoint dataset `jeeptsai/pokemon-sd-v48-best`。
- Real-only holdout（v41 / v47 / **v48**）：
  - holdout_v2：action top1 .5888/.5942/**0.6002**（OTS .500/.500/**.5476**、CTS .5890/.5944/**.6003**）；value acc .7189/.7259/**.7356**（Brier .1804/.1769/**.1727**）；target .5719/.5730/**0.6407**（OTS .5417/.5417/**.7083**）；ally target 32/42/**56** of106、pred_ally_when_foe 29/28/**10**。
  - fresh1：action .6036/.6062/**.6131**；value .7253/.7364/**.7683**；target .5526/.5646/**.6363**。
  - chunk6：action .5912/.5997/**.6042**（OTS .400/.400/**.500**）；target .5761/.5842/**.6406**；value .7095/.7197/**.7306**。
- Synthetic templates（teacher-forced）：overall action .5191/.5375/**.5608**、target .4712/.4898/**.5574**；protect_low_hp OTS .005/.358/**.635**、tailwind .420/.795/**.805** 等大幅改善；但 `threatened_switch` 仍 0.000、`ally_trigger` action .462/.378/**.457**（v48 未超過 v41）。
- Rare eval（`bc_v2_real_v47` 50,852 rows, rare235/dmg83）：v48 action .5601（v47 .5525/v41 .5473）；rare_action .4383（.4426/.4553）、rare_target .2128 不變、dmg_target **0.0000**（v47 .0361/v41 .0602）→ 稀有 ally damaging target recall 退步。
- 擴大 cross-team 1024 games/manifest（v48 vs v41，`eval_cross_team.py`）：
  - 預設機制評分：seed4242 **503-521（0.491，OTS .479 / CTS .504）**；seed9001 **510-514（0.498，OTS .484 / CTS .512）**；合計 1013-1035 = **0.495**。
  - `--no-tactical`：seed4242 **515-509（.503，OTS .502 / CTS .504）**；seed9001 **526-498（.514，OTS .506 / CTS .521）**；合計 1041-1007 = **0.508**（OTS .504 / CTS .513，95%CI 約 0.487..0.530）。
  - v48 vs v47（tactical on, teams16 seeds4=512 games）：**230-282 = 0.449（95%CI 0.407..0.492；OTS .477、CTS .422）** → v48 明顯遜於 v47 對戰強度。
- 結論：v48 滯後於訓練效率（human holdout/target/value/templates 全面改善；reference 與 synthetic template 學得更好），但 C-sim cross-team 對 v47 明顯退步、對 v41 僅 noise/neutral，且 rare dmg target 退步；依 gate **不升 v48、維持 v41 為正式 checkpoint**。通用機制評分保留為推論預設（tactic matrix OTS/CTS +5~10 且同模型對局 neutral），後續 v49 應以 v47 初始化、縮短/混合 schedule + 保留 cross-team early-stop 與 rare damaging target 加權，避免長訓練 BC 過擬合 human replay 而失去 C-sim 對戰強度。

### 7.3 v47 vs v41 候選升版確認（新機制評分預設開啟，兩個 1,024-game manifests）
- 補跑 seed9001（`eval_cross_team.py`，tactical on）：**501-523 = 0.489（95%CI 0.459..0.520；OTS 245-267=0.479，CTS 256-256=0.500）**；audit step_fail/retry=0、friendly_fire_dmg=5、ally_target=794。
- 與 seed4242 合併（tactical on 兩側）：**1,026-1,022 = 0.5010（95%CI 0.4794..0.5226）**；OTS 529-495=**0.5166**（CI 0.486..0.547）、CTS 497-527=**0.4854**（CI 0.455..0.516）。
- Per-archetype（OTS/CTS）：balance .571/.537、snow .688/.562；rain .438/.375、sand .469/.344、trick_room .371/.396 仍弱。
- 對照 `--no-tactical` 舊兩 manifest 合併（1,075-973=0.525，CI 0.503..0.546）→ 機制戰術評分對 v41 的提升幅度大於對 v47，兩者同時套用後 v47 優勢消失（v47 OTS 較好、CTS 略差）。依事前決策規則（需合併 >0.5 且 95%CI 下界 >0.5 才升版）：**不升 v47，正式 checkpoint 維持 v41**；v47 仍為 OTS candidate，後續 v49 以 v47 或 v41 為起點時必須在實際部署 stack（tactical on）下比較，且優先處理 CTS/rain/sand/trick_room 與 rare damaging target。

### 7.4 v48 post-mortem review 與 v49a 預註冊（2026-12-22）
- `code-reviewer` post-mortem 裁決：PASS 進 v49 準備、FAIL 上雲（修完 B1–B4 前）；根因排序：
  1. BC/synthetic 過度擬合＋objective 與 C-sim 對戰強度不一致（主因，中等信心）：v48 對 v47 同時改 steps×2.67、lr×1.6、warmup、KL×0.67（integrated LR ~4.3×），train KL(ref) .038→.060；human holdout 改善主要在 non-dmg ally target / foe 多數類，dmg ally-target 在 holdout_v2 仍 0/18；v48 vs v47 同 manifest 子集 .449（teams16, 512 games）、no-tactical .463；但該 512 子 manifest 與官方 32-team gate 不相容。
  2. checkpoint 選模只看混合 val loss，8/8 epoch improved→必選最後 epoch；`keep-periodic=4` 刪除 epoch0–6 ckpt，無法回測早停。
  3. `sample_weight` 未套用 gate/move_aux/switch_aux/aux_move/KL（約總 loss 29% 的項目，synthetic 相對權重 2.7×）；target loss 本身有套用。aux_move/KL 影響小；gate/move/switch_aux 較大。
  4. `ots_repeat` 重複 all OTS（含 synthetic OTS ×2）；屬 bug。
- 評估 bug 修正：`eval_cross_team.py` archetype ability IDs 修正（DROUGHT 70、SNOWWARNING 117；原 73/81 是 White Smoke/Snow Cloak）；PROTECT_IDS 改 protect family（移除 Endure 203、納入 Spiky/Baneful/Obstruct/Silk/Burning）、GUARD_IDS={Wide Guard,Quick Guard}、audit 新增 guard；新增 `deploy/eval/test_eval_cross_team.py` 3 tests。
- 凍結 held-out templates：`data/datasets/bc_v2_synth_template_holdout_aux_sp.npz`，生成指令 `python data/scripts/gen_tactic_dataset.py --out <file> --n-per-template 20 --seed 20261223 --rid-prefix ho_syn_`；1,062 rows / 380 replays / 16 templates，與 `bc_v2_synth_v47.npz` replay_id 交集 0、ids+floats 交集 0，sha256 `608c8c3f0ada366d2be0aea2bd48a87cd7416f946bc755164b4c68e28b729f06`。基線 action/target：v41 .3477/.3496、v47 .5307/.4069、v48 .6784/.4484。
- Rare holdout_v2 診斷（`bc_v2_holdout_v2_aux_sp.npz`）：rare ally slots 39（dmg 18），v41/v47/v48 rare_action .436/.462/.487、rare_target 0/0/.051、dmg_target 0/0/0；樣本太小，**只能 diagnostic，不可當 gate**，後續補真實 rare/OTS ally-target 樣本。
- **v49a 預註冊（單軸 bug-fix 重跑）**：資料 `bc_v2_synth_v47.npz`（同 seed52 split）、init/ref `v41_best.pt`；超參與 v47 完全一致（3 epochs, batch128, lr2.5e-5, warmup80, KL0.15, dropout0.2, wd0.03, ots_repeat2, arch/loss flags same），只帶 B1 加權修正、N1 real-only ots_repeat、B2 `--save-epoch-checkpoints` + `--keep-periodic 0`；不改資料、不改推論 heuristic、不新增旋鈕。因加權後 val loss 尺度改，`best_val` 不可與 v47/v48 數字直接比較，選模不用 val loss。
- **選模/評估規則**：3 個 epoch-end checkpoint 全部匯出 ONNX；每個 epoch 跑固定 2 張 manifests（`teams32 opponents2 seeds4 modes ots,cts`，seed4242 與 seed9001，tactical on 兩側），對 v41 official（paired）與 v47 對照；以合併 cross-team W-L-D/CI、OTS/CTS、修正後 per-archetype、audit（step_fail/retry=0、friendly_fire_dmg、guard/protect/switch/ally_target）選 epoch。Guardrails：tactic matrix OTS/CTS（tactical 與 raw）、real holdout 三套（fresh1/chunk6/holdout_v2）、held-out template、rare holdout diagnostic（不作 gate）、client_health。**升版條件**：2×1024 manifests tactical on 合併 wr>0.5 且 95%CI 下界>0.5、paired vs v41 不低於 0、對 v47 同 manifest 不顯著退步、per-archetype 不崩塌、client_health 0、rare dmg target 不退步、tactic matrix ≥ v41；任一 epoch 未過即維持 v41。

### 7.5 v49a 單軸修正結果與升版（2026-12-22）
- 訓練：Kaggle `jeeptsai/pokemon-vgc-v49-bc`（code dataset `pokemon-sd-bc-v49-code`；weighting test 於訓練前通過；`train_bc.py` sha `4f3a22c4...`；3 epochs、1,779 steps、batches/epoch 593、n_train 75,858；val_loss 2.9556→2.9478→2.9479；因加權不可與 v47/v48 val loss 直接比）。期間發現並修正加權分母 `clamp(min=1.0)` 在小權重時扭曲加權平均（改 `1e-8`）與測試 gate 分母手算錯誤；重跑後權重測試通過。
- 3 個 epoch-end checkpoint 全部匯出 ONNX（`v49a_e0/e1/e2.onnx`）；對 v41 兩張固定 1,024-game manifests（tactical on 兩側、32 teams/2 opponents/4 seeds、seed4242+9001）：
  - e0：1,038-1,010 = **0.5068**（CI 0.4852..0.5284；OTS .5166 / CTS .4971）
  - e1：1,058-990 = **0.5166**（CI 0.4950..0.5382；OTS .5244 / CTS .5088）
  - e2：**1,071-977 = 0.5229（CI 0.5013..0.5445；OTS .5186 / CTS .5273）** ← 最佳 epoch，達 gate（合併 >0.5 且 CI 下界 >0.5）
- e2 vs v47 同兩張 manifests：**1,028-1,020 = 0.5020（CI 0.4803..0.5236；OTS .5088 / CTS .4951）** → 不顯著退步（略正）。
- e2 其他指標：tactic matrix OTS **20/27**（v41 17、v47 22）、CTS **16/27**（v41 15、v47 15）；holdout_v2 action .5948 / OTS .5000 / CTS .5950、value .7259 / Brier .1766、target .5736、ally target 42/106；fresh1 action .6062、value .7334、target .5599；chunk6 action .6013、value .7160、target .5808；held-out template action .4795 / target .4011（v41 .3477/.3496、v47 .5307/.4069）；rare holdout_v2 rare_action .4872（v41 .4359/v47 .4615）、rare_target 0、dmg 0（n=39/dmg18 diagnostic）；audit e2 vs v41 step_fail/retry=0、friendly_fire_dmg=5、guard=97、switch=573；per-archetype 仍弱：rain .354/.354、sand .438/.422、sun .375/.312、trick_room .418/.486（與 v47 同屬已知弱項，無新增崩塌）。
- **升版**：v49a_e2 符合事前 gate（合併 CI 下界 >0.5、vs v47 不顯著退步、tactic matrix ≥ v41、real holdout/rare 無退步）；正式 checkpoint 更新為 **v49a_e2**，ONNX `C:\Users\jepk0\AppData\Local\Temp\opencode\kaggle_export\output_v49\v49a_e2.onnx`（sha256 `6e64b191d1b17d237a084c85e877f13fb1ceebcbb761bdf3ec57bcd2908a3a71`），checkpoint `ckpt_epoch002_end_step001779.pt`（sha256 `0be46b9a9bba9f68081df4e1103048600c5b25c83181cd7a6daff2e3718491c0`）。

### 7.6 v49a_e2 live smoke 與 OTS holdout v3（2026-12-22）
- **live smoke（v49a_e2）**：`play.py --onnx output_v49/v49a_e2.onnx --format gen9championsvgc2026regmd --team-index 0 --games 1 --out data/raw/showdown_live/v49a_e2_smoke.jsonl`；1 局 loss（vs HospitalityCheck，155 log lines），replay log 無 `|error|` / `Invalid choice` / default fallback 行；play 決策全為 model/force_switch，client health 無異常；單局僅煙霧測試，不足以代表 live 強度。
- **OTS 資料擴充**：`watch_replays.py --format gen9championsvgc2026regmdbo3 --pages 12 --min-rating 0 --max-downloads 120` 下載 120 筆（raw `replays-gen9championsvgc2026regmdbo3-00001.jsonl.gz` 118 筆）。以 `build_bc_dataset.py ... --obs-mode ots --infer-stat-points --hp-tolerance 100` 建凍結 `data/datasets/bc_v2_ots_holdout_v3_aux_sp.npz`：118 games → accepted 114、rows **1,610**（全 OTS）、skipped 4（incomplete leads ×3、turn8 replace_apply rc=-4 ×1），sha256 `9ff3f7e114c65ecd310f4a7e2abab1fa8c82b7faa3d5a541d14f12c171828a36`；與 v49 training / holdout_v2 / chunk6 / fresh1 replay_ids 交集皆 0。
- **v3 基線（min-rating=0，OTS action slots 2,586，target n=1,396）**：action top1 v41 .3763 / v47 .3855 / v49a_e2 **.3817**；top3 .78；switch recall .154/.167/.154；value acc .6056/.6180/**.6199**；target .5272/.5516/**.5530**；ally target 7/8/8 of 13；rare ally slots 5（dmg 0），僅供日後 rare 追蹤，不當 gate。

### 7.7 v49a_e2 錯誤分項與 mech.py tactical ablation（2026-12-22）
- **OTS v3 錯誤分項（v49a_e2，2,586 action slots）**：move categories：fakeout .908（n=131）、physical .493（948）、special .510（721）、**protect .187（363）**、**status .209（612）**；switch recall .154 / precision .197（actual 305 / pred 238）；target .553（ally 8/13 命中、pred_ally_when_foe 11）；value acc .620。top confusion 包含 Protect→Hyper Voice/Fake Out、Draco Meteor→Hyper Voice、Flare Blitz→Fake Out、Aqua Jet/Liquidation→Last Respects、Tailwind→Hyper Voice。rating bucket 1300-1499 與 unknown 都約 .38；這批 bo3 分布偏中低 rating、難度高，仍顯示 OTS 的 Protect/status/switch 決策是主要瓶頸。
- **mech.py ablation（v49a_e2 同模型，seed4242 32-team 1,024 games，candidate variant vs default tactical stack）**：
  - raw（`tactical_scoring=False`）vs default：**511-513 = .4990**（OTS .5117 / CTS .4863），audit step_fail/retry=0、friendly_fire_dmg=0
  - trigger/block-only（`def_features=False`）vs default：**512-511-1 = .5000**（OTS .5039 / CTS .4961）
  - `action_weight=2.0` vs default（3.0）：**495-528-1 = .4834**（OTS .4863 / CTS .4805；n=1024，CI 約 .453.. .514，方向偏負）
  - 結論：現行 default（aw=3.0 + def features）與 raw/no-def 統計上 neutral、優於 aw2 的方向，**不調整 mech.py 推論預設**；保留 tactical stack（tactic matrix OTS 20 vs raw 14、CTS 16 vs raw 14）。
- 下一步依 v48 post-mortem 建議：rare damaging ally-target 在 v49 holdout_v2 仍 0/18，進入 **v50a 單軸實驗 `--target-ally-weight`（2.0~3.0）** 前先 write review/pre-register；另持續補 OTS/rare 真實資料。

### 7.8 v50a 預註冊：`--target-ally-weight` 單軸實驗（2026-12-22）
- **假設**：v49a_e2 在 rare ally target（holdout_v2 rare 39/dmg18、OTS v3 rare 5/dmg0）仍 0/recall 低；target CE 對 ally target（`action_target_side=0`）乘 2.5 應改善 rare ally-target 學習，同時不改變合法 action/target 空間、不引入 species/team 特例。
- **唯一軸**：v49a 配方（`bc_v2_synth_v47.npz`、seed52 split、v41_best init/ref、3 epochs、lr2.5e-5、warmup80、KL0.15、batch128、ots_repeat2、arch/loss flags 同 v49a）＋ `train_bc.py --target-ally-weight 2.5`（v49a 預設 1.0）；新增 `--target-ally-weight` 僅作用 target CE 權重，測試與 CLI 驗證通過後才送 code-reviewer。
- **選模**：保留 3 個 epoch-end ckpt 全匯出 ONNX，固定 2×1,024 manifests（tactical on 兩側、seed4242+9001）對 **official v49a_e2**（paired）與 v41 參考；不用混合 val loss 選模。
- **升版 gate（事前）**：對 v49a_e2 合併 wr>0.5 且 95%CI 下界>0.5、tactic matrix OTS/CTS ≥ v49a_e2（20/16）、real holdout（mode-specific 評分：OTS >=1300 參考、CTS >=1500）不顯著退步、held-out template 不顯著退步、client tests/audit step_fail/retry=0；rare holdout ally/dmg 與 OTS v3（低 rating）僅作 diagnostic 呈現，不單獨決定升版（v49a_e2 rare holdout dmg 0/18 太小，若硬列 gate 會變成要求 0→1 命中）；否則維持 v49a_e2 official 並記錄。OTS v3 為低 rating/未知 rating bo3 diagnostic，不得當 top500 OTS gate。
- **風險**：ally-target 監督量原本就少（real 2.2pp + synth 4.7% target valid），權重過高可能使模型在非觸發狀態也偏 ally target；以 friendly_fire audit/OTS v3 target/real holdout target 監控，必要時回退。實驗只做一軸，不混入 OTS 資料重訓或推論 heuristic 修改。

### 7.9 Rating 基準拆分：OTS top500 ~1330、CTS 1500（2026-12-22 使用者補充）
- **OTS ladder 分數基準校正**：目前 Reg M-D OTS 約 **1330** 即進前 500（不是 1500）；先前 `diag_model_errors.py` 的 `--min-rating 1500` 會濾掉大量 OTS top500 真實對局，且 `_bucket` 把所有 <1500 錯標成 `1300-1499`。已修正 `_bucket` 為 `<1200 / 1200-1299 / 1300-1329 / 1330-1499 / 1500-1599 / 1600-1699 / >=1700`；mode-specific gate：`--min-rating-ots` 預設 **1200**（放寬參考池；>=1300 高參考值、>=1330 top500 另列 bucket）、`--min-rating-cts` 預設 **1500**；`--min-rating` 保留為全域 override（如 `0` 做低 rating diagnostic），並輸出 `by_bucket_mode` OTS/CTS 各自分桶。
- **既有 OTS 高參考資料盤點**：main format OTS 共 104 replays，其中 >=1300 有 80、>=1330 有 76、>=1500 有 50，但 **76 個 >=1330 幾乎全在 v47 training 內**；holdout_v2 OTS 高 rating 僅 2 replays（1503/1583）、chunk6 1（1583）、fresh1 2（1661/1669）、另有 1 個 unseen main OTS（1581）未入資料集；bo3 OTS 618 replays 中 >=1300 僅 7、>=1330 僅 3（且多已入訓練/低 rating）。
- **v3 定位修正**：`bc_v2_ots_holdout_v3_aux_sp.npz` 的 114 replays 實測 rating 為 1000–1228 或 unknown（**0 個 >=1300**），因此 v3 只能是低 rating OTS 泛化 diagnostic，不是 top500 OTS gate；先前 v3 的 .38 action top1 不代表 top500 OTS 水準。
- **後續**：需要專門收集未入訓練且 rating >=1300（最好 >=1330）的 OTS 新 replay 建獨立高參考 holdout（main/bo3 均可，先以 `watch_replays.py --format gen9championsvgc2026regmd --min-rating 1300` 等補抓）；在此之前 OTS 高 rating 評估以未見的少量 main OTS replays + holdout_v2/ fresh/chunk6 高 rating 子集作 diagnostic，並在報告中分開 OTS>=1300 / >=1330 與 CTS>=1500，不可混算。
- **放寬 OTS 1200+（2026-12-22 使用者建議）**：已把 OTS 預設廣義門檻降至 **1200**（保留 1200-1299 / 1300-1329 / 1330-1499 buckets，top500 仍看 >=1330）。在 OTS v3 上 `>=1200` 僅 **6 replays / 78 rows / 121 action slots**：v49a_e2 action .4545、target .597（ally 2/2）；v50a_e2 action .4545、target .5821（ally 2/2）；樣本仍小，只能作較高品質 diagnostic，不足作 top500 gate。後續補抓時以 1200+ 為較大參考池、>=1300/>=1330 另列。
- **新增 CTS 高 rating holdout v4**：由未入訓練的 raw chunk7 386 replays 建 `data/datasets/bc_v2_cts_holdout_v4_aux_sp.npz`：accepted 376/386、4,876 rows（全 CTS）、sha256 `0ec9c524ab63e01209effd55ade13d78d17f6f64dd94f167ec752fe3af066704`，與 train/舊 holdouts replay_ids 交集 0；CTS rating>=1500 選 3,122 rows / 4,757 action slots：action top1 v41 .5888 / v47 .6000 / v49a_e2 .5981；target .5663/.5880/.5846；value acc .7175/.7268/.7252。高 rating OTS 新來源仍缺（main 高 rating 搜尋最近多無 showteam、bo3 高 rating 稀少），列為持續補資料項。

### 7.10 v50a `--target-ally-weight 2.5` 單軸結果（2026-12-22）
- **訓練**：Kaggle `jeeptsai/pokemon-vgc-v50-bc`（code `pokemon-sd-bc-v50-code`，train_bc sha `c47cff7e...`，test sha `09d69e11...`；weighting/target test 於訓練前通過）；3 epochs / 1,779 steps，val_loss 2.9503→2.9406→2.9402；3 個 epoch-end ckpt 全匯出 `v50a_e0/e1/e2.onnx`。
- **對 official v49a_e2 的 2×1,024 manifests（tactical on 兩側）**：
  - e0：1014-1034-0 = .4951（CI .4735.. .5167；OTS .4980 / CTS .4922）
  - e1：1025-1023-0 = .5005（CI .4789.. .5221；OTS .4971 / CTS .5039）
  - **e2：1047-1000-1 = .5115（CI .4898.. .5331；OTS .5049 / CTS .5181）** ← 所有 epoch 最佳但未達事前 gate（CI 下界 <0.5、未顯著贏過 v49a_e2）。
- **e2 其他指標**：tactic matrix OTS **19/27**（v49a_e2 20/27，退步）、CTS 16/27（相同）；holdout_v2 action .5948（同）、target .5719（v49 .5736 微降）、ally_ok 52/106（v49 42）但 pred_ally_when_foe **68**（v49 29，大幅過度預測 ally）；OTS v3（低 rating diagnostic）ally_ok 10/13、pred_ally_when_foe 39（v49 11）；CTS v4 action .5976（v49 .5981）、target .5773（v49 .5846）、ally_ok 12/26、pred_ally_when_foe 17（v49 8）；rare holdout_v2 rare_action .4615（v49 .4872）、rare_target .0769（v49 0）、**dmg_target 仍 0/18**；audit step_fail/retry=0、friendly_fire_dmg=10（v49 vs v41 audit 5，非直接可比但偏高方向）。
- **結論**：weight 2.5 增加一般 ally target 預測（recall 上升）但 precision 大幅下降（pred_ally_when_foe 約 2–3×），且 rare damaging ally target 仍 0/18、tactic matrix OTS 退 1、對 v49a_e2 cross-team 未達顯著；依事前 gate **不升 v50a、維持 v49a_e2 official**。記錄：`v50a_e2.onnx` sha256 `79398eb5f9d839eecaa76adb72e04949dafc094d02f171972365f00a4000c7fd`（checkpoint `8f420689...`），未部署。
- **後續**：不再單純提高 target-ally-weight；下一個調整前先 review（可能方向：改以 damaging-trigger ally target 監督或獨立補高 rating OTS 資料；避免非觸發 ally 過度預測）。

### 7.11 OTS 高參考 holdout v4（bo3 1200+）與 baseline（2026-12-22）
- **資料**：`data/datasets/bc_v2_ots_holdout_v4_hi_aux_sp.npz`，來源為新抓 `gen9championsvgc2026regmdbo3` 未入訓練/舊 holdouts 的 94 筆（build accepted 92/94，2 筆 parser 錯誤：1 bo3 + 1 main OTS 1581；故實際全為 bo3 OTS），1,332 action rows / 2,122 action slots，sha256 `acc51e8aa5f961ae1b530bc018fe7516058c64e12af07139cb2d66fa2ae8477d`；與 train v47/holdout_v2/chunk6/OTS v3/CTS v4/fresh1 的 replay_ids 交集全為 0。
- **Rating 分佈**：all 92 replays >=1200（min 1200, max 1402）：1200-1299 81、1300-1329 6、1330-1349+ 5（>=1300 共 11、>=1330 共 5、>=1500 為 0）。slots：1200-1299 1,872、1300-1329 156、1330-1499 94。
- **Baseline（`diag_model_errors.py --min-rating-ots 1200 --min-rating-cts 1500`，實際選 1,332 rows / 2,122 slots）**：
  - v41：action .4100、top3 .7974、switch recall .167/precision .210、target .5559、value .6014/Brier .2265、ally 9/19（pred_ally_when_foe 8）；cats protect .186 / status .213
  - v47：action .4086、top3 .7992、switch .188/.232、target .5620、value .6194/.2209；protect .192 / status .219
  - v49a_e2（official）：action .4057、top3 .7997、switch .188/.227、target .5680、value .6149/.2210、ally 9/19（pred_ally 8）；cats protect .192 / status .225；bucket 1200-1299 .4001、1300-1329 .4231、1330-1499 .4894
  - v50a_e2：action .4090、target .5637、value .6156/.2210、ally 11/19（pred_ally_when_foe 25，過度預測 ally）；bucket 1200-1299 .4044、1300-1329 .4231、1330-1499 .4787
- **診斷**：高參考 OTS/bo3 上所有版本 action 約 .40、Protect ~.19、status ~.22、switch recall ~.19，與 CTS 高 rating (~.60) 存在明顯 OTS 泛化落差；v47/v49a 在此幾乎無進步、v50a 亦無改善。訓練資料中真實 OTS 僅 578 replays / 7,988 rows（bo3 479 + main 99；bo3 rating 多 unknown/低，>=1300 僅 7；main 99 中 77 >=1300），而真實 CTS ~42.9k rows + synthetic 25.9k rows，OTS 監督訊號嚴重不足。本 holdout 為 bo3 1200+ 高參考 diagnostic（>=1300 sample 小），後續升版仍以固定 2×1,024 manifests + tactic matrix 為主、本 holdout 列為「OTS 非退步 + 加分」診斷。下一步依此瓶頸優先做 OTS 訓練資料擴充（新抓未見 OTS chunk，不動 holdout v4），再 review 後單軸訓練。

### 7.12 Holdout 完整性稽核與 v51a 預註冊（2026-12-22）
- **Holdout 交集稽核（重要修正）**：以 replay_ids 對 `bc_v2_synth_v47.npz` 檢查，holdout_v2 / chunk6 / OTS v3 / OTS v4 / CTS v4 / template holdout 交集皆 **0**；但 `fresh1/recent_bc.npz`（120 replays，rating 高 main CTS）**120/120 全在 v47 訓練內**（來源 raw main chunk4 已入 v47），因此 fresh1 不是 unseen/fresh holdout，先前 `.6062` 只能當 in-sample legacy diagnostic，**不得再列 fresh_human_replay_acc 或升版證據**；`chunk6` 179 replays 全部是 holdout_v2 的子集（重複，非獨立），報告以 holdout_v2 為準。真正 unseen 高 rating 評測改以 CTS holdout v4 + OTS holdout v4 + holdout_v2 高 rating 子集 + 未來新抓 future 玩家 replays 為準。
- **v51a 單軸資料實驗預註冊**：在 v47 資料基礎上只新增未見 OTS 訓練資料：從新抓 bo3（`watch_replays.py --format gen9championsvgc2026regmdbo3 --pages 40 --min-rating 0 --max-downloads 200`，200 新 replays）＋既有未用 OTS 候選共 215 筆，排除 train/holdouts 後 build accepted 199 replays（2,774 rows，全 is_ots=1、sample_weight 1.0，sha256 `c72211e917b7faabd42640249948fe7a4c759e6d719a33ee6dfbc89458137860`）；與 v47 real base 合併再併原 synth_v47（scale 0.35）成 `bc_v2_synth_v51_ots.npz`：79,570 rows / 10,275 replays，sha256 `b129be4e47ebbadb8ea8d4693ee3acbb652da3546e6222892db1e9c2d2ee3438`，mode_counts cts 55,836 / ots 23,734；與 holdout_v2/chunk6/OTS v3/OTS v4/CTS v4/template holdout replay 交集皆 0。新 OTS 199 筆在 seed52 split 中 179 train / 20 val，且 v47 舊資料 train/val 分配逐 replay 完全保留（groups -1/0 不變，新 group 1 最後抽取）。
- **訓練設定（與 v49a 相同，只改資料）**：seed52/val0.1、v41_best init+ref、3 epochs、batch128、lr2.5e-5、warmup80、KL0.15、ots_repeat2（只重複 real OTS）、全部 arch flags 不變、不設 target-ally-weight（預設1.0）。保留 3 個 epoch-end ckpts 匯出 ONNX 選模。
- **事前 gate**：固定 2×1,024 manifests（tactical 兩側，seed4242+9001）合併對 official v49a_e2 wr>0.5 且 CI 下界>0.5；tactic matrix OTS/CTS ≥20/16；real holdout 不退步（holdout_v2 action≥.5948、CTS v4 action≥.5981、OTS v4 action≥.4057 且 protect/status 不降、held-out template 不顯著退）；audit step_fail/retry=0、client/decision audit 無異常。OTS v4 ≥1300/≥1330 與 rare holdout 僅 diagnostic（rare dmg_target 0/18 為已知缺口，v51a 非針對它）。未達 gate 維持 v49a_e2。

### 7.13 v51a 新增 OTS 資料單軸結果（2026-12-22；不升版、維持 v49a_e2）
- **訓練**：Kaggle `jeeptsai/pokemon-vgc-v51-bc`（code v50-code，data v51 sha `b129be4e...`，code/test hash assert 通過、weighting test 跑過）；3 epochs → 632/1,264/1,896 steps，val_loss 2.9919/2.9818/2.9815，val action .5095/.5111/.5105、val_ots .4092/.4130/.4115、val_cts .5435/.5444/.5441、target .4722/.4748/.4758、value .6783/.6799/.6788（val 組成含新增 20 OTS replays，與 v49 val 不完全同分佈）。3 epoch-end ckpts 全匯出 ONNX：e0 `2be4f4c1...`、e1 `3820ab5d...`、e2 `a4a1796d...`（ckpt e2 `2d2e4816...`）。
- **對 official v49a_e2 固定 2×1,024 manifests（tactical on 兩側）**：
  - e0：1046-1002-0 = **.5107**（CI .4891.. .5323；OTS 529-495 .5166 CI .4860.. .5470 / CTS 517-507 .5049 CI .4744.. .5354）
  - e1：1040-1008-0 = .5078（CI .4862.. .5294；OTS .5059 CI .4753.. .5363 / CTS .5098 CI .4792.. .5402）
  - e2：1010-1038-0 = .4932（CI .4716.. .5148；OTS .4814 CI .4510.. .5120 / CTS .5049 CI .4744.. .5354）
  - 最佳 e0 未達主 gate（CI 下界 .4891 < .5；無顯著贏過 v49a_e2）。e0 分 archetype：balance OTS .577/CTS .571、rain .438/.354、sand .438/.375、snow .484/.453、sun .406/.250、trick_room .409/.442；audit step_retry/step_fail=0、friendly_fire_dmg=5、ally_target=1529、protect=9083、guard=84、fake_out=1520。
- **Tactic matrix（OTS / CTS）**：v49a_e2 20/27、16/27 → v51a e0/e1/e2 全部 OTS **19/27**、CTS e0 15/e1 14/e2 15（**全部退步，未達 ≥20/16**）。
- **Holdout v2（min OTS1200/CTS1500，11,524 rows / 17,838 slots）**：v49 action .5940 / target .5734 / ally 42/111(pred_ally_when_foe 29) / value .7262 Brier .1765；e0 .5912 / .5728 / 40/111(27) / .7262/.1786；e1 .5940 / .5678 / 44/111(34) / .7243/.1780；e2 .5942 / .5736 / 45/111(31) / .7252/.1774。
  - Human audit（e0 vs v49）：all .5912 vs .5940；OTS .3827 vs .3704（n 小）；CTS .5922 vs .5950；bucket 1450-1599 .5749 vs .5766、1600-1699 .6009 vs .6047、>=1700 .6209 vs .6249；protect 2524/repeat 192/switch 1636/fakeout 559 皆相同，Fake Out heuristic target mismatch 233(41.7%) vs 241(43.1%)。
- **OTS holdout v4（bo3 1200+，1,332 rows / 2,122 slots）**：v49 action .4057 top3 .7997 target .5680 value .6149 protect .192 status .225，buckets 1200-1299 .4001 / 1300-1329 .4231 / 1330-1499 .4894；e0 .4119/.8101/.5525/.6029/.208/.238（.408/.417/.489）；e1 .4232/.8096/.5508/.6066/.189/.233（.420/.410/.500）；e2 .4175/.8101/.5731/.6149/.186/.227（.414/.410/.500）。OTS action +0.6~+1.75pp 但 target/value 多微降、protect 只有 e0 升、top500 bucket 樣本小；未構成 gate pass。
- **CTS holdout v4（CTS>=1500，3,122 rows / 4,757 slots）**：v49 action .5981 target .5846 value .7252 Brier .1783 ally 8/26(pred 8)；e0 .5947/.5740/.7261/.1794/8/26；e1 .6000/.5751/.7242/.1797/9/26；e2 .5979/.5799/.7229/.1786/9/26。
- **Rare holdout v2（n=39 rare slots / dmg 18）**：v49 action .5906 rare_action .4872 rare_target 0.000 dmg 0.000；e0 .5879/.4359/0/0；e1 .5909/.4359/0/0；e2 .5912/.4359/0/0（rare action recall **退 -5.1pp**、dmg target 仍 0/18）。
- **Held-out template（action 880 / target 698）**：v49 action .4795 target .4011；e0 .4500/.4011；e1 .4614/.4054；e2 .4727/.3897（e0/e1/e2 action 全退）。
- **結論**：新增低 rating/unknown bo3 OTS 資料使 OTS v4 action top1 小幅上升（e1 最佳 .4232），但對 official cross-team 未顯著、tactic matrix OTS/CTS 全部退步、rare action recall 退、template holdout action 退、CTS v4 target 下降；依事前 gate **不升 v51a，維持 v49a_e2 official**。v51a ONNX 僅留作 ablation artifacts，推論碼未變故未部署/node client_health 不適用（eval step_fail/retry=0）。教訓：低 rating OTS 資料增量無法替代高品質 OTS 策略監督，且會稀釋 rare/tactic 行為；下一輪應針對 ally-trigger mechanism supervision 或高品質 OTS/戰術資料，不再盲目擴低 rating OTS。

### 7.14 高 rating OTS 新 holdout v5_fresh 與 v52a 機制式 ally-trigger 監督預註冊（2026-12-22）
- **高 rating OTS 持續累積**：`watch_replays.py --format gen9championsvgc2026regmdbo3 --pages 40 --min-rating 1300 --max-downloads 100` 新下載 20 筆 unseen bo3 全 >=1300（7 筆 >=1330；最高 1427）；build accepted 19/20（1 筆 resync fainted skip）、260 rows 全 OTS，寫成 `data/datasets/bc_v2_ots_holdout_v5_fresh_aux_sp.npz` sha256 `7e56e4a88fc7edbd4c459551bc8db596e5577726a5ab958eaf4f5b67654d57bf`，與 train/v47、holdout_v2、OTS v4、CTS v4 replay 交集皆 0；維持 prospective untouched holdout（不進訓練；n=398 action slots，>=1300/>=1330 分桶另列）。v49a_e2 baseline：action .4397 top3 .8417 target .6453 value .7538（1300-1329 .413、1330-1499 .500）；v51a_e0 .4548/.8568/.6337/.7615（僅供 reference）。
- **Rare holdout 機制診斷**：holdout_v2 39 個 ally-target explicit slots / 18 damaging；其中只有 **5 個 damaging slot 具可見對應觸發機制**（Archaludon Stamina×4：Iron Head×2/Volt Switch/Aqua Jet；Armarouge Weak Armor+Weakness Policy×1：Shadow Sneak），其餘多為 redirection（如 Lightning Rod 吸收 ally Electric 招後 log 終點為 ally）或非觸發 misclick/特殊互動，因此 rare_tactic_eval 新增 `mech_trigger_slots/mech_action_recall/mech_target_recall` 子指標（v49：mech_n=5、action .4000、target 0.0000）。v49 raw target logits 在 5 個可見機制 ally slot 全部仍偏好 foe（ally-vs-foe logit gap 約 2.7–3.4）。v47 訓練資料舊診斷（`mech.target_effect` benefit>0）有 4,447 可見機制 ally damaging slots（synthetic 4,422、real 25）；**修正後訓練 mask 實際計數**：全資料 4,743 slots（synthetic 4,718 / real 25），seed52 train split 4,300（syn 4,280 / real 20）、val 443；排除 424 個會 KO 隊友的 lethal ally hits，並要求 eff>0、Weak Armor 僅 physical 招；~7.5% train valid target slots（實際值由 reviewer 再核）。target head move-specific residual 缺顯式 ally 觸發特徵，故一般 ally 影像訓練未能泛化。
- **v52a 預審 FAIL 修正（B1/B2）**：B1：`move_id=0`/未知 id 的 `move_type=19` 直接索引 19 欄表會 IndexError（switch/NONE 行常出現）；已加 `valid_move=(mid>0)&(raw_mt<19)`、`mtype.clamp(0,18)`、非 move/未用 slot 取 0、`wp_id` sentinel 改 -1、`air_balloon_id` 同。B2：lethal guard 只排除「非免疫且估算傷害 frac>=0.97 當前 HP（ds>=0.97）」；同步修正 `deploy/inference/mech.py` 的 lethal 單位 bug（原 ds 為當前 HP 比例卻乘 `hp_r`；改 `ds >= 0.97`）與 Weak Armor 僅 physical 招（`move_cat==0`）；rare mech 子指標仍 5 slots。測試 `test_target_mech_weight` 改為 attacker slot1→ally slot0，並覆蓋 Storm Drain、non-trigger ability、Weakness Policy super-effective、status 招排除與 missing move id 不 crash。Kaggle preflight 加 `moves.csv/type_chart.json/abilities.csv/items.csv` 存在與 sha assert。
- **v52a 單軸預註冊**：沿用 v49a 完全相同的資料 `bc_v2_synth_v47.npz`、seed52 split、init/ref v41_best、3 epochs、lr2.5e-5、warmup80、KL0.15、batch128、ots_repeat2 與所有 arch flags；**唯一變更 `--target-mech-weight 3.0`**：在 `training/bc/train_bc.py` loss 中只對「合法 tgt label、target_side=0、action 為 damaging move、目標 ally 在 obs 的可見 ability/item/types 符合通用觸發表（Storm Drain/Water Absorb/Dry Skin/Lightning Rod/Motor Drive/Volt Absorb/Flash Fire/Well-Baked Body/Thermal Exchange/Sap Sipper/Earth Eater/Justified/Rattled/Weak Armor/Stamina/Water Compaction/Steam Engine、Weakness Policy+super-effective、Absorb Bulb/Cell Battery/Luminous Moss/Snowball）」的 ally target CE 乘上 3.0；不對一般 ally status/非觸發 ally target 加權、不移除任何合法 action/target、無 species/team whitelist；不改變模型輸入/輸出/推論碼。需在 code dataset 加 `abilities.csv`/`items.csv`（與 moves/type chart 同目錄），訓練前 weighting/target test 先跑；測試 `test_target_mech_weight` 驗證 mask/loss 手算與非觸發對照。
- **事前 gate**：固定 2×1,024 manifests vs official v49a_e2（tactical 兩側，seed4242+9001）合併 wr>0.5 且 CI 下界>0.5；tactic matrix OTS/CTS ≥20/16；holdout_v2 action≥.5940/target≥.5734；CTS v4 action≥.5981/target≥.5846；OTS v4 action≥.4057 且 protect/status 不降；template holdout action≥.4795；audit step_fail/retry=0、friendly_fire_dmg 不超過 baseline 2×、pred_ally_when_foe 不超過 baseline 2×；rare mech_target_recall 需 >0（診斷導向，不能只靠 rare 通過升版）。v5_fresh（n=19 replays/260 rows）作 prospective diagnostic 報告，不單獨決定 gate。未達維持 v49a_e2。

### 7.15 v52a 機制式 ally-trigger 目標加權結果（2026-12-22；不升版，維持 v49a_e2）
- **訓練**：Kaggle `jeeptsai/pokemon-vgc-v52-bc`（code v52-code 新 version，train_bc sha `f8aaf6de...`、test sha `4b16928e...`；asset shas assert 過、6 tests OK）；3 epochs steps 593/1,186/1,779，val_loss 2.9529/2.9441/2.9442，val action .5129/.5165/.5161、val_ots .4144/.4176/.4172、val_cts .5405/.5442/.5438、target .4603/.4563/.4586、value .6896/.6872/.6877。3 epoch-end ckpts 全匯出 ONNX：e0 `0116a424...`、e1 `a2d4d602...`、e2 `6f8b74a6...`（ckpt e2 `899a8c34...`）。
- **對 official v49a_e2 固定 2×1,024 manifests（tactical 兩側，mech.py 修正版對雙方一致）**：
  - e0：1020-1028-0 = .4980（CI .4764.. .5197；OTS .4912 / CTS .5049）
  - e1：1028-1019-1 = .5022（CI .4806.. .5238；OTS .5010 / CTS .5034）
  - e2：999-1049-0 = .4878（CI .4662.. .5094；OTS .5078 / CTS .4678）
  - 全部未達主 gate（最佳 e1 CI 低 .4806 < .5）。e1 archetype：balance OTS .554/CTS .583、rain .562/.271、sand .438/.375、snow .469/.453、sun .344/.281、trick_room .385/.413；audit e1 step_fail/retry=0、friendly_fire_dmg=3、ally_target 1617、protect 8839、guard 66、fake_out 1541；e0/e2 friendly_fire_dmg 4、step_fail/retry 0。
- **Tactic matrix**：v49 20/27（OTS）、16/27（CTS）→ e0 20/15、e1 20/15、e2 20/16（e0/e1 CTS 退，e2 matrix 過但主 gate 與其他退）。
- **Holdout v2（min OTS1200/CTS1500，11,524 rows/17,838 slots）**：v49 action .5940/target .5734/ally 42-111(pred 29)/value .7262 Brier .1765；e0 .5913/.5783/39-111(38)/.7248/.1781；e1 .5954/.5691/41-111(35)/.7254/.1769；e2 .5936/.5731/40-111(33)/.7267/.1765。e1 human audit all .5954（OTS .3580/CTS .5964）vs v49 .5940（.3704/.5950）；Fake Out mismatch 224/559(40.1%) vs 241(43.1%)；protect/switch human 計數不變。
- **OTS holdout v4（bo3 1200+）**：v49 .4057/.7997(top3)/target .5680/value .6149/protect .192/status .225（bucket .4001/.4231/.4894）；e0 .3973/.7964/.5663/.6074/.195/.213；e1 .4090/.7997/.5516/.6089/.189/.221；e2 .4076/.7988/.5671/.6156/.189/.225。e1 protect 降 .189、target/value 降。
- **CTS holdout v4**：v49 .5981/.5846/.7252/.1783（ally 8-26/pred 8）；e0 .5958/.5832/.7284/.1794(pred 12)；e1 .5997/.5788/.7229/.1788(pred 11)；e2 .5976/.5813/.7239/.1784(pred 10)。target/precision 多為退。
- **OTS v5_fresh（n=19 replays/260 rows prospective）**：v49 action .4397/top3 .8417/target .6453/value .7538；e0 .4397/.8467/.6395/.7385；e1 .4447/.8417/.6512/.7500；e2 .4397/.8442/.6512/.7538。
- **Rare holdout v2**：v49 rare_action .4872/rare_target 0/dmg 0/mech_action .4000/mech_target 0（mech_n=5）；e0 rare_action .4359、e1/e2 .4872，三者 rare_target 0/dmg 0/**mech_target 仍 0.0000**。
- **Template holdout（action 880/target 698）**：v49 .4795/.4011；e0 .4489/.2923；e1 .4693/.2951；e2 .4761/.2923（target 大幅崩 -10.6pp、action 退）。
- **結論**：機制式 loss 加權 3.0 雖讓 holdout_v2 ally 預測增加（pred_ally_when_foe 29→33-38）但未學到人類 mech-trigger 目標（mech_target 0/5）、template target 大幅退化、cross-team 未顯著、tactic/CTS/target/value 多項退 → 依事前 gate **不升 v52a、維持 v49a_e2 official**；v52a artifacts 不部署（client_health：推論未上線、eval step_fail/retry=0；`deploy/inference/test_mech.py` 6 tests OK）。修正後 `mech.py` lethal/WeakArmor bug fix 保留（v49 tactic matrix 仍 20/16）。根因假設：target head 的 move-specific residual 沒有顯式 target-candidate 機制特徵（目標屬性相剋/觸發特性道具/HP lethal 等），只加 loss 權重放大既有 ally bias 與 synthetic shortcut；下一步應針對 target head 加入通用 target-candidate 機制特徵（含可見 Mega ability/type 改變）。

### 7.16 v53a 預註冊：通用 target-candidate 機制特徵（含可見 Mega 變化）（2026-12-22）
- **模型改動（單軸 `--target-cand-features`，需 `--pointer-head --move-target-head`）**：在既有 target head 上加新 residual `target_cand_head`（Linear(d_model+32+21,64)->GELU->Linear(64,1)，輸出層 zero-init，partial init v41_best 時初始等於舊模型）；對 [B,2action,4move,4target] 每個 target candidate 計算 21 維通用特徵：
  0 valid、1 is_ally、2 is_self、3 target hp_ratio、4 log2(current type eff)、5 super-effective、6 immune（type/ability/Air Balloon）、7 damaging move、8 estimated ds（同 mech 當前 HP frac proxy）、9 lethal(ds>=0.97 非免疫)、10 ability trigger benefit、11 item trigger benefit（WP+SE/吸收道具）、12 total trigger benefit、13 **visible Mega potential**、14 log2(Mega form type eff)、15 Mega super-effective、16 Mega immune（Mega ability/type）、17 Mega ability trigger benefit、18 Mega ds、19 Mega lethal、20 safe trigger flag（非 lethal 且 eff>0）。
  - **可見 Mega ability/type 變化**：由 `species.csv` + `items.csv` 的 `megaStone` mapping（實際表 92 mega items / 97 mappings；Crucibellite 因 species.csv 無 Crucibelle 被 skip；含多形態如 Greninja/Meowstic/Tatsugiri）建 item+base species/forme -> mega forme/ability/types table（單屬性 Mega 的第二屬性用 neutral index 20，不重複 type0）；只當 obs 的 target species/forme 匹配 base、持有對應 mega stone、且該側 global `team_mechanic_flags` bit1（Mega 尚未使用）為 0 時，mega potential 才啟用。涵蓋全表可見 mega 能力改變（例：Sceptile-Mega Lightning Rod、Heatran-Mega Water Compaction、Baxcalibur-Mega Thermal Exchange、Zeraora-Mega Volt Absorb 等，全圖鑑合法/非法皆保留 table、依實際 obs 狀態 gate）；Mega 屬性（如 Sceptile-Mega Grass/Dragon、Charizard-Mega-X Fire/Dragon、Blastoise-Mega pure Water）用於 type eff/immune；Mega 目前仍持有 mega stone 故不假設同時有 WP；不寫 species/team whitelist，不改合法 target/action 空間、不改模型輸入輸出介面（ONNX 輸入仍 ids/floats/is_ots/move_damage/foe_prior）。近似限制：Mega 的 ds/defense 仍用 base form stats（只建模 Mega ability/types），attacker 自身 Mega 後 STAB/ability 未計入。新 code dataset 需加 `species.csv`。
- **訓練設定**：資料 `bc_v2_synth_v47.npz`、seed52 split、v41_best init+ref（partial load base 權重、新的 target_cand_head zero-init；ref 舊 cfg 僅供 action KL，因新 head 不影響 action logits）、v49a 全部 hyperparams/flags 不變；唯一加 `--target-cand-features`，**不使用** v52 的 `--target-mech-weight`（維持 1.0）。
- **事前 gate**：固定 2×1,024 manifests vs official v49a_e2（tactical 兩側，seed4242+9001）wr>0.5 且 CI 下界>0.5；tactic matrix OTS/CTS ≥20/16；holdout_v2 action≥.5940/target≥.5734；CTS v4 action≥.5981/target≥.5846；OTS v4 action≥.4057 且 protect/status 不降；template holdout action≥.4795、target≥.4011；rare holdout mech_target_recall >0 且 rare_action≥.4872；audit step_fail/retry=0、friendly_fire_dmg 與 pred_ally_when_foe 不超過 baseline 2×；v5_fresh prospective diagnostic（不單獨決定 gate）。未達維持 v49a_e2。
- **OTS replay 抓取頻率**：先前短暫建立過 2h automation，但確認原本 session 已有爬蟲後已**立即刪除**（避免兩個 crawler 並行；`aut_29d4a0fbb001PpehlujIA21Mi4` removed）。DB 實際現存 automation 仍在原 session `ses_d75ff0883ffeYJ77Sfu8stHmay`：`high-elo-replay-watcher`（`aut_2996651340017oZ5F61jNUuTov`，每 1h，main format `gen9championsvgc2026regmd --pages 6 --min-rating 1500`）與 `high-elo-replay-audit-6h`（`aut_29968a52e001wgNjKoWUdK0Rrw`，每 6h audit_recent_replays；上次 failed 因 creating session location no longer in project）。本次未改原 automation 頻率；若要調快既有 6h script 應直接更新該原 automation/session，不再新增第二個。
- **Mega-visible 覆蓋統計（v47 train / holdout_v2）**：v47 中 ally target 行動 slots 8,000，其中可見 Mega potential 且 Mega ability 對招式 type 有 trigger 的 slots = **4**（皆 real bo3，例 Sceptile base + Sceptilite 接 Electric；其他 Mega 屬性/immune/benefit 特徵仍 rarer）；holdout_v2 = 0。故此特徵主要提升泛化/不遺漏 Mega 機制，無法靠 v47 少樣本大幅拉高 rare recall；仍需真人 rarity 示例與 candidate features 學習。

### 7.17 v53a target-candidate 機制特徵（含 Mega）結果（2026-12-22；不升版，維持 v49a_e2）
- **訓練**：Kaggle `jeeptsai/pokemon-vgc-v53-bc`（code v53-code，preflight 8 tests OK，部分載入 v41_best + zero-init target_cand_head、ref 舊 cfg action KL）；3 epochs steps 593/1,186/1,779，val_loss 2.9364/2.9120/2.9084，val action .5126/.5159/.5154、val_ots .4117/.4140/.4153、val_cts .5408/.5444/.5434、**target .5810/.5993/.6075**、value .6905/.6883/.6877。3 epoch-end ONNX（修正 export 後重匯出）：e0 `0c63cf59...`、e1 `fb2c83b6...`、e2 `0f20745a...`（ckpt e2 `f15d55e4...`）。
- **ONNX export 修正**：首次 export 因 (a) 非 bool tensor 的 bitwise `&` 不支援（改 `torch.remainder(flag,4)>=2` 等價 Mega bit1）與 (b) `_target_candidate_features` 中 `int(ids_l.shape[0])` 固化 batch=2 導致 dynamic batch reshape 失敗（改保留動態 `ids_l.shape[0]`）失敗；兩處修復後 export/ORT dynamic batch 正常（數值語意與 bit1 等價），checkpoint 未重訓沿用以相同 weights 匯出。
- **固定 2×1,024 manifests vs official v49a_e2（tactical 兩側）**：
  - e0：1057-991-0 = **.5161**（CI .4945.. .5377；OTS .5166 / CTS .5156）
  - e1：1046-1001-1 = .5110（CI .4894.. .5326；OTS .4980 / CTS .5239）
  - e2：1032-1016-0 = .5039（CI .4823.. .5255；OTS .4834 / CTS .5244）
  - 最佳 e0 CI 低 .4945 未過 >.5 主 gate。e0 archetype：balance OTS .569/CTS .581、rain .542/.271、sand .438/.484、snow .469/.516、sun .469/.156、trick_room .404/.447；audit step_fail/retry=0、friendly_fire_dmg=2、ally_target 1594、protect 9022、guard 78、fake_out 1546。
- **Tactic matrix**：v49 OTS/CTS 20/16 → e0 20/**14**、e1 20/**14**、e2 20/16。
- **Holdout v2（min OTS1200/CTS1500）**：v49 action .5940 / **target .5734** / ally 42-111(pred 29) / value .7262 / Brier .1765；e0 .5922 / **.7331** / 41-111(33) / .7248/.1779；e1 .5958 / **.7441** / 42-111(31) / .7257/.1768；e2 .5943 / **.7477** / 42-111(29) / .7263/.1765 — **target 大幅提升 +16~17pp**（主要為 foe target slot 選擇改善）。e0 human audit all .5922（OTS .3827/CTS .5932）vs v49 .5940（.3704/.5950）；Fake Out mismatch 232/559(41.5%) vs 241/559(43.1%)。
- **CTS holdout v4**：v49 action .5981/target .5846/value .7252/Brier .1783/ally 8-26 pred8；e0 .5962/**.7202**/.7271/.1793/pred9；e1 .5991/**.7264**/.7239/.1787/pred8；e2 .5985/**.7312**/.7249/.1783/pred8。
- **OTS holdout v4**：v49 .4057/.7997(top3)/.5680/.6149/protect .192/status .225（bucket .4001/.4231/.4894）；e0 .3982/.7955/**.6807**/.6059/.198/.215；e1 .4090/.8011/**.7100**/.6096/.189/.221；e2 .4072/.8007/**.7134**/.6164/.192/.225（e2 action/protect/status 達 non-regress，buckets .402/.423/.489）。
- **OTS v5_fresh（19 replays/260 rows prospective）**：v49 .4397/.8417/.6453/.7538；e0 .4422/.8442/.6802/.7423；e1 .4422/.8417/**.7442**/.7500；e2 .4397/.8417/**.7442**/.7538。
- **Rare holdout v2**：v49 rare_action .4872 / rare_target 0 / dmg 0 / mech_action .4000 / **mech_target 0**（mech_n=5）；e0 rare_action .4359、e1/e2 .4872，三者 rare_target 0、dmg 0、**mech_target 仍 0.0000**。
- **Template holdout（action 880/target 698）**：v49 .4795/.4011；e0 .4477/.3825；e1 .4670/.4226；e2 .4795/.4327（e2 action 追平、target +3.2pp；e0/e1 action 退）。
- **結論**：target-candidate 機制特徵（含 visible Mega ability/type）使 **target accuracy 在所有 holdout 大幅提升（+14~17pp）**且 e2 template/OTS v4 不退，但主 gate e0 CI 低 .4945 未顯著、e0/e1 CTS tactic matrix 退、rare mech_target 仍 0/5（raw target head 未學到 ally 觸發 target），依事前 gate **不升 v53a、維持 v49a_e2 official**；v53a ONNX 留作 ablation artifacts。根因：features 改善 foe slot 排序但 rare ally trigger 目標仍需在特徵存在下搭配機制式 ally-trigger 監督（例如 v52 mechanism-gated weight 與此特徵組合）才能學到 ally 例外；下一步可預註冊「target-cand features + mechanism-gated target weight」單軸組合（需另 review）。

### 7.18 v54a 預註冊：target-candidate 機制特徵＋機制式 ally-trigger 監督組合（2026-12-22）
- **假設**：v53a 已讓 target head 大幅改善一般 foe target 選擇（holdout target .573→.73+）但 rare visible-trigger ally target 仍 0/5；v52a 的 mechanism-gated target CE weighting 在無 candidate 特徵時只放大 ally bias。若把兩者結合，模型已有候選層級機制特徵（type/ability/trigger/lethal/visible Mega），gated weight 可專門教 rare ally-trigger 例外而不傷害一般 foe 選擇。
- **唯一組合變更**：沿用 v53a 的 `--target-cand-features`（21 維，含 visible Mega ability/types）＋ v52a 的 `--target-mech-weight 3.0`；其他資料 v47、seed52 split、v41_best init/ref（partial init zero-init target_cand_head；ref 舊 cfg action KL）、3 epochs、batch128、lr2.5e-5、warmup80、KL0.15、ots_repeat2、全部 flags 不變。`_mechanism_ally_target_mask` 同步加入 **visible Mega ability trigger**（species/forme/item megaStone mapping + 側 global Mega-used bit；單屬性 neutral t1；lethal 排除；免疫 ds 不計；與 target candidate 特徵同一 static 表）；實際 mask 計數（reviewer numpy 複核）：v47 全資料 **4,747**（原 4,743 + 4 個 Sceptile+Sceptilite+Electric Mega Lightning Rod real slots），train split **4,304**（syn 4,280 / real 24）、val 443。無 species/team whitelist、不改合法 target/action、不改推論碼。
- **事前 gate**：固定 2×1,024 manifests vs official v49a_e2（tactical 兩側，seed4242+9001）wr>0.5 且 CI 下界>0.5；tactic matrix OTS/CTS ≥20/16；holdout_v2 action≥.5940/target≥.5734；CTS v4 action≥.5981/target≥.5846；OTS v4 action≥.4057 且 protect/status 不降；template action≥.4795/target≥.4011；rare holdout `mech_target_recall >0` 且 `rare_action_recall ≥.4872`；audit step_fail/retry=0、friendly_fire_dmg 與 pred_ally_when_foe 不超過 baseline 2×；v5_fresh diagnostic only。未達維持 v49a_e2。

### 7.19 v54a target-cand 特徵＋機制式 ally-trigger 加權組合結果（2026-12-22；不升版，維持 v49a_e2）
- **訓練**：Kaggle `jeeptsai/pokemon-vgc-v54-bc`（code v54-code，8 tests OK，partial init v41_best + zero-init target_cand_head；`--target-cand-features --target-mech-weight 3.0`）；3 epochs steps 593/1,186,1,779，val_loss 2.9331/2.9059/2.9018，val action .5133/.5165/.5159、val_ots .4144/.4181/.4176、val_cts .5410/.5441/.5434、target .5664/.5823/.5889、value .6897/.6874/.6881。3 epoch-end ONNX：e0 `79a4a6c6...`、e1 `2463675a...`、e2 `3f541075...`（ckpt e2 `62dc3734...`）。
- **固定 2×1,024 manifests vs official v49a_e2（tactical 兩側）**：e0 1048-1000-0 = .5117（CI .4901.. .5333；OTS .5117/CTS .5117）；e1 1022-1026-0 = .4990（CI .4774.. .5206；OTS .5000/CTS .4980）；e2 1042-1006-0 = .5088（CI .4872.. .5304；OTS .5049/CTS .5127）。全部未達主 gate（最佳 e0 CI 低 .4901<.5）。e0 audit step_fail/retry=0、friendly_fire_dmg=4、ally_target 1623、protect 8975、guard 75、fake_out 1554；e1 friendly_fire 6；e2 4。
- **Tactic matrix**：v49 20/16 → e0 20/**15**、e1 20/**15**、e2 **19**/**15**（全退）。
- **Holdout v2（min OTS1200/CTS1500）**：v49 .5940/target .5734/ally 42-111(pred29)/.7262/.1765；e0 .5915/**.7296**/39-111(37)/.7247/.1780；e1 .5952/**.7421**/40-111(34)/.7253/.1769；e2 .5938/**.7481**/40-111(31)/.7268/.1765。e0 human audit all .5915（OTS .3704/CTS .5925）vs v49 .5940；Fake Out mismatch 233/559 vs 241/559。
- **CTS v4**：v49 .5981/.5846/.7252/.1783（ally 8-26 pred8）；e0 .5958/**.7194**/.7274/.1794(pred11)；e1 .5997/**.7249**/.7239/.1788(pred11)；e2 .5983/**.7271**/.7242/.1783(pred10)。
- **OTS v4**：v49 .4057/.7997/.5680/.6149/protect .192/status .225（bucket .4001/.4231/.4894）；e0 .3982/.7955/**.6764**/.6089/.195/.213；e1 .4095/.8002/**.7074**/.6089/**.189**/.221（protect 降）；e2 .4086/.8002/**.7108**/.6141/**.189**/.225（protect 降）；e2 buckets .404/.417/.489。
- **OTS v5_fresh**：v49 .4397/.8417/.6453/.7538；e0 .4397/.8467/.6860/.7385；e1 .4447/.8417/**.7442**/.7538；e2 .4397/.8417/**.7500**/.7538。
- **Rare holdout v2**：v49 rare_action .4872/rare_target0/dmg0/mech_action .4000/mech_target0(n=5)；e0 rare_action .4359、e1/e2 .4872，三者 rare_target0/dmg0/**mech_target 仍 0.0000**。
- **Template holdout**：v49 action .4795/target .4011；e0 .4466/**.2994**；e1 .4693/**.3052**；e2 .4761/**.3066**（target 大幅崩 -9.5~10.2pp）。
- **結論**：v53 特徵雖讓 target 準確率大增，但加上 mechanism-gated weight 3.0 後（1）raw rare mech_target 仍 0/5、ally recall 無改善甚至 pred_ally_when_foe 上升（holdout_v2 29→31-37、OTS v4 8→10-11）；（2）template target 再次崩至 ~.30；（3）tactic matrix 全退、primary CI 未過 → 依事前 gate **不升 v54a、維持 v49a_e2 official**。證據顯示 loss-level ally weighting（即使有 candidate 特徵）仍學不到 rare 真實 trigger 目標且系統性破壞模板/一般 target 分佈；不再調權重倍率，下一方向應改以 auxiliary trigger-target head / 針對機制狀態的合成資料生成/蒸餾，或直接部署 target-candidate 特徵的推論期機制加權（不動 BC target loss）等需另案 review。

### 7.20 推論期通用機制 target scoring（opt-in）與 Mega visible trigger（2026-12-22）
- **設計（不重訓；official model 維持 v49a_e2）**：`mech.py` `load_tables` 統一建 species/items megaStone mapping（92 items/97 mappings、單屬性 neutral t1=20；與訓練端 v54 特徵同表），新增 `_mega_target_info`（target species/forme/item + side global team_mechanic_flags bit1 clear 判定 visible Mega potential）；`target_effect` 支援 visible Mega ability trigger benefit（approx base-form ds lethal guard；Mega-only type immunity/非 trigger defensive ability 不在本版支援，已在 code/doc 註明）。將 `pick_target_tactical` 評分邏輯抽成 `score_target_candidates`，線上 (`pick_target_tactical`) 與離線 `rare_tactic_eval.py` 共用同一邏輯（避免 metric/policy 分歧）。
- **Opt-in conservative ally-trigger prior**：`trigger_target_bias` / `mega_trigger_enabled` 預設 **0（維持 legacy parity）**；可由 `tactical_weights` / `eval_cross_team.py --cand-tactical-weights` 開啟。開啟時 only `benefit>=0.5`、`ds<=0.30`、`priority>=1.0`、非 lethal 的 visible ally trigger 加 `bias * min(1.0, benefit)` bounded prior；不 hard ban、不改合法 target 空間、無 species/team whitelist；Stamina 等小 trigger 與慢招/高自傷不強制打隊友。
- **Review**：code-reviewer **PASS**（refactor parity：`mega_trigger_enabled=0` 對舊 target_effect 20,002 pairs 0 diff；pick_target_tactical baseline override 0 對舊 4,000 pairs 0 diff；mega map/offset/gate/rare valid candidates/eval override 全部核對；tests 8 + 3 OK）。Rollout 建議：**維持 opt-in、不要 default-on**（因 cross-team 未達 non-inferiority）。
- **驗證（v49a_e2 ONNX，opt-in）**：`rare_tactic_eval` deployed `tactical_target_recall .0256 (1/39)`、`tactical_mech_target_recall .2000 (1/5，Armarouge WP)`（raw 0/5）；tactic matrix OTS 20→**21/27**、CTS 16→**17/27**。Cross-team policy ablation（同 ONNX candidate opt-in vs baseline legacy override 0）：4 manifests（seeds 4242/9001/7777/8888）合計 **2025-2069-2 = .4946（CI 約 .479–.510，neutral/未達 non-inferiority）**；quick 128 games 64-64。因此不作為 default，保留為可審核的 opt-in 機制策略並記錄 ablation 方法。
- **檔案/測試**：`deploy/inference/mech.py`、`deploy/inference/policy.py`（預設 zero keys）、`deploy/inference/test_mech.py`（8 tests OK，含 WP prior vs old、visible Mega Lightning Rod + mega-used flag、lethal/nonlethal）、`deploy/eval/eval_cross_team.py`（`--cand-tactical-weights/--base-tactical-weights`）、`data/scripts/rare_tactic_eval.py`（tactical recall metrics）、`deploy/README.md`。

### 7.21 P0 v53a target 特徵底座確認＋v55a 高層級 OTS 資料擴充預註冊（2026-12-22）
- **P0 額外 manifests（v53a e0 vs v49a_e2）**：seed7777 536-488-0、seed8888 506-518-0；併原 4242/9001 共 4096 games：**2099-1997-0 = .5125（CI .4971.. .5277）**；OTS 1054-994 = .5146（CI .4930.. .5362）、CTS 1045-1003 = .5103（CI .4886.. .5318）；archetype balance .550/.556、rain .375/.289、sand .611/.569、snow .475/.487、sun .521/.229、trick_room .428/.459；audit step_fail/retry=0、friendly_fire_dmg=40。點估計穩定正向但 CI 跨 0.5；保留 v53a target-candidate 特徵作後續 base 架構，official 仍 v49a_e2。
- **P1 高層級 OTS targeted crawl**：201 個 bo3 high-rating/ladder 新用戶/bo3 >=1200 玩家（排除已有 cursor、bot；原 bo3 cursors 507 done/2 undone，ladder 99 新用戶）→ `crawl_replays.py --format gen9championsvgc2026regmdbo3 --users <201> --max-pages-per-user 1 --max-replays-per-user 20 --max-replays 300 --min-rating 1200`；下載 300 筆 showteam replays（50 用戶處理後達 max-replays budget），另既有 unseen high 候選合計 309 筆（308 bo3+1 main；rating 已知 18/7/1/1 buckets，282 筆為 bo3 search metadata rating unknown 但來自 targeted 高層級玩家）。Build accepted 294/309 replays（15 parse/incomplete leads skips）→ `bc_v2_ots_train_v55_aux_sp.npz`：4,188 rows 全 OTS，sha256 `f5504fa3...`；與 v47 train/所有 frozen holds（holdout_v2、chunk6、OTS v3/v4/v5_fresh、CTS v4、template、fresh1）replay 交集全 0。
- **v55 資料集**：`bc_v2_real_v55_aux_sp.npz` = real_v47 50,852 + new OTS 4,188 = 55,040 rows / 3,420 replays；`bc_v2_synth_v55_ots.npz` = + synth_v47 scale0.35：**80,984 rows / 10,370 replays**（cts 55,836 / ots 25,148），sha256 `fed08965...`；與所有 holdout replay 交集 0；seed52 split 保留舊 v47 分配，新 294 replays split 265 train / 29 val（舊 val 1,008 不變 → 1,037）。新 OTS 多為 bo3 高層級玩家對局（rating metadata unknown/>=1200），無 CTS-view 副本（build auto）。**Provenance 風險明示（reviewer note）**：extract query 為「所有 unseen、showteam、rating null 或 >=1200」而非嚴格 user allowlist；accepted 294 中 top-level metadata 為 unknown 271 / 1200-1299 16 / 1300-1329 1 / 1330-1499 6，raw log 可見部分對手 rating<1200 或未知/有 bot 名稱，因此不宜宣稱全部 high-level；若 gate 退步先做資料切片 ablation。新 4,188 rows 為 real `is_ots=1`，`--ots-repeat 2` 會重複（約 2× 權重，既有 recipe 行為）。
- **v55a 單軸預註冊**：architecture/recipe 同 v53a（`--target-cand-features`、pointer/move_target/target_cand features、v41_best init+ref、seed52、3 epochs、lr2.5e-5、warmup80、KL0.15、batch128、ots_repeat2、**不啟用** target-mech-weight），唯一差異為資料 v55（v47 + 294 高層級 bo3 OTS）；3 epoch-end ckpts 保留。
- **Gate**：固定 2×1,024 manifests vs official v49a_e2（tactical 兩側，seed4242+9001；可輔以 7777/8888）wr>0.5 且 CI 低>0.5；tactic matrix OTS/CTS ≥20/16；holdout_v2 action≥.5940/target≥.5734；CTS v4 action≥.5981/target≥.5846；OTS v4 action≥.4057 且 protect/status 不降（並列 OTS v5_fresh ≥.4397）；template action≥.4795/target≥.4011；audit step_fail/retry=0、friendly_fire_dmg/pred_ally_when_foe ≤2×baseline；rare holdout diagnostic only。未達維持 v49a_e2。
- **Code staging**：`kaggle_v55_code`（train_bc sha `21025b4a...`、test `7ad6cea7...`、species/abilities/items/moves/type_chart）、`kaggle_v55_data`（v55 npz + metadata）、`kaggle_v55/train_v55_kaggle.py`、`kaggle_export_v55/*`。已本地 py_compile；待 code-reviewer 複審 PASS 後上傳資料/程式 dataset 並啟動 v55a。

### 7.22 v55a 高層級 bo3 OTS 資料擴充結果（2026-12-22；不升版，維持 v49a_e2）
- **訓練**：`jeeptsai/pokemon-vgc-v55-bc` version 1 COMPLETE（code-reviewer PASS，8 tests OK；v53a 同架構 `--target-cand-features`、無 `--target-mech-weight`；v55 資料 80,984 rows，train 83,470 / val 8,370、train replays 9,333 / val 1,037）。3 epochs steps 653/1,306/1,959、best val_loss 2.9722（e2）；val action .5082/.5096/.5112、val_ots .4136/.4139/.4165、val_cts .5420/.5438/.5451、val target .5878/.6086/.6129、val value .6761/.6790/.6804。3 個 epoch-end ckpt：e0 `2491eebf...`、e1 `3989260c...`、e2 `9fc5f1c8...`；ONNX e0 `59cbbb76...`、e1 `fad84b0e...`、e2 `391a16e7...`。
- **主 gate（固定 2×1,024 manifests vs official v49a_e2，tactical 兩側）**：
  - e0：1056-992-0 = **.5156（CI .4940.. .5372；OTS .5361 / CTS .4951）**
  - e1：1033-1015-0 = **.5044（CI .4828.. .5260；OTS .5078 / CTS .5010）**
  - e2：1065-983-0 = **.5200（CI .4984.. .5416；OTS .4990 / CTS .5410 CI .5105.. .5713）**
  - 三 epoch CI 低界皆未 >0.5（e2 差 .0016）；e2 archetype OTS/CTS：balance .541/.617、rain .479/.417、sand .453/.453、snow .562/.547、sun .375/.312、trick_room .394/.409，仍不穩。
- **Guardrails**：
  - Tactic matrix：v49 20/16 → e0 **18/14**（protect_low_hp、parting_shot_normal_foe 退步）、e1 20/**14**、e2 20/**14**；CTS 全部未達 16。
  - Holdout_v2：action/target/value 為 v49 .5940/.5734/.7262（ally 42/111、pred_ally_when_foe 29）→ e0 .5902/**.7384**/.7242（41、26）、e1 .5935/**.7503**/.7254（44、29）、e2 .5926/**.7496**/.7264（43、28）；target 大幅改善但 action 均未達 .5940；OTS action .3704→.3827。
  - CTS v4：v49 .5981/.5846/.7252（ally 8/26、pred 8）→ e0 .5964/**.7271**/.7261（8、8）、e1 .5979/**.7253**/.7255（9、7）、e2 .5972/**.7319**/.7284（9、7）；action 均未達 .5981。
  - OTS v4：v49 .4057/.5680/.6149（protect .192/status .225、switch recall .188、buckets .4001/.4231/.4894）→ e0 .4213/**.6876**/.6051（protect **.176**/status **.217**、switch recall .120）、e1 .4180/**.7065**/.6074（**.182**/.229、.103）、e2 .4189/**.7134**/.6179（**.182**/.229、.107、buckets .4145/.4167/.5106）；action 上升但 protect 全部退步（gate fail），OTS switch recall 亦下降。
  - OTS v5_fresh：v49 .4397/.6453/.7538 → e0 .4523/.6802/.7385、e1 .4573/.7500/.7231、e2 .4598/.7442/.7385；action 過 .4397。
  - Template holdout：v49 action .4795/target .4011 → e0 .4386/.4183、e1 .4568/.4341、e2 .4693/.4499；target 過但 action 全未達 .4795。
  - Rare holdout v2（diagnostic）：v49 rare_action .4872/rare_target 0/dmg 0/mech_action .4000/mech_target 0（n=39/dmg18/mech5）；v55 三 epoch rare_action **.4359**，其餘 0/0/.4000/0、tactical 不變。rare_target 仍 0/5。
  - Audit：三個 epoch step_fail/step_retry=0；friendly_fire_dmg e0/e1/e2 = 2/2/3（兩 manifests）；pred_ally_when_foe 在 holdout/CTS/OTS 多數持平或下降，未超過 baseline 2×。
- **決策**：主 gate 與 tactic matrix/OTS v4 protect/template action 多項 guardrail 未達，依事前規則 **拒絕 v55a（全部 epoch），official 維持 v49a_e2**；不部署 v55 ONNX。保留 v53a target-candidate 特徵作後續 target 改善基礎，但停止純 OTS 資料量擴充（本次只改資料仍無法帶動 action/跨隊穩定過關），下一版需聚焦 action/policy 或 team preview 的單軸介入並重新預註冊。

### 7.23 4 帶 2 先發（4v4）preview 診斷、天梯驗證改採分數線、v56a 預註冊（2026-12-22）
- **發現：原 cross-team 評估是 6 隻全上，不是 live 的 4 帶 2。** 以 meta pool 建 4-mon cfg（selected 4 依 preview 順序放 0..3，leads 固定 0/1，其餘兩 slot 空）重跑 v49a_e2 自對弈診斷（512 games 除註明）：
  - OTS `choose_team_order` heuristic vs fixed order：seed4242 279-233-0 = .5449、seed9001 244-268-0 = .4766；合計 523-501-0 = **.5107**（≈.48–.54）。
  - OTS heuristic vs random preview：271-241-0 = .5293（512）；C-sim value-head 選 180 種 preview vs heuristic：248-264-0 = **.4844**（512）。→ 現有 heuristic 略優於 fixed/random，但 value head 直接排序 preview 無效。
  - v55a_e2 vs official v49a_e2，4v4 + heuristic 兩側：seed4242 OTS 261-251=.5098 / CTS 280-232=.5469；seed9001 OTS 252-260=.4922 / CTS 268-244=.5234；合計 OTS 513-511=.5010 / CTS 548-476=**.5352** / overall 1061-987=**.5181**（仍與 6v6 結論一致未達 CI 低 >.5）。→ 後續 gate 必須同時報 4v4 live-aligned 結果，不能只看 6v6。
- **Live 驗證 gate 修訂（使用者指示）**：不再要求 1–200 場維持高勝率；改用 Showdown 官方分數線「站穩」：先抓當季格式 Top 500 floor `T`（動態；結算時 main ladder API 顯示約 1657，bo3 約 1705，以測試當日 API 為準）；累積 ≥50 場 placement、RD 降到合理範圍（約 ≤60–70）後，曾達 `rating >= T`，達線後至少 30–50 場維持 `>= T - 50` 且期末 `>= T - 50`（最好 `>= T`），無連續 20 場破防守線；同時報 peak/median/min/final rating、W-L、場數、RD、對手平均 rating。100 場後仍未接近 `T-100`、或 peak 回撤 >100 且 replays 顯示輸低分對手 → rollback/audit。
- **v56a 單軸預註冊（action observable damage features）**：
  - **問題證據**：CTS 訓練/評測資料 `move_damage` 全為 0（v55 資料 CTS 55,836 rows 非零 0 列；OTS 25,148 rows 全非零），即 majority CTS 樣本的 action head 冇任何 C 層精準傷害/KO 特徵；v53 target-candidate 特徵用同一組可見 stats/HP/type 估 ds 已令 target 大幅改善，但 action head 未受惠。預期把相同 types/visible stats/HP 推估的 ds/lethal/immune 特徵加進 action head 可改善 CTS/OTS action ranking。
  - **唯一軸**：在 v53a recipe（`bc_v2_synth_v47.npz`、seed52 split、v41_best init/ref、3 epochs、batch128、lr2.5e-5、warmup80、KL0.15、ots_repeat2、pointer/move_features/damage_features/aux_move/factorized/switch_features/move_target/**target-cand-features** 全同）上加 `--action-dmg-features`：zero-init `action_dmg_head`（64 hidden）輸入 `[slot_out, m_key, 10 維 observable damage feat]`（per foe ds/lethal/immune、best_ds、ds_sum、lethal_cnt、is_dmg）；partial init v41_best 保留新 head 初始化，不改 target/推論介面/合法動作空間。3 epoch-end checkpoint 全匯出 ONNX。
  - **事前 gate**（至少一個 epoch 全部通過才升版，否則維持 v49a_e2）：
    1. 歷史 6v6：固定 2×1,024 manifests（seed4242+9001）vs official v49a_e2，tactical 兩側，合併 wr>0.5 且 CI 低界>0.5；並報 per-archetype。
    2. 4v4 live-aligned：同兩 seeds、heuristic preview 兩側、OTS/CTS 各 512（合計 2,048），wr>0.5 且 CI 低界>0.5，OTS/CTS 分項報告。
    3. Tactic matrix OTS ≥20/27 且 CTS ≥16/27；holdout_v2 action ≥.5940 / target ≥.5734；CTS v4 action ≥.5981 / target ≥.5846；OTS v4 action ≥.4057 且 protect/status 不下降（並列 OTS v5_fresh action ≥.4397）；template action ≥.4795 / target ≥.4011；rare holdout 列 diagnostic（rare_action/rare_target/mech、不得單獨 gate）；audit step_fail/retry=0、friendly_fire_dmg 與 pred_ally_when_foe ≤2× baseline。
    4. 若離線 gate 通過才進 live：依上列 Top-500 floor 分數線站穩規則驗證（不是固定 200 場高勝率）。
- **Harness bug 與修正（2026-12-22，formalize 4v4 gate 時抓到）**：舊 `deploy/eval/eval_cross_team.py` 6v6 的 `cand_side=1` 分支呼叫 `run_game(cfgs[j], cfgs[i], ..., pol_c, pol_b, ..., candidate_side=1)`，candidate ONNX（pol_c）仍控 side0 但結果用 side1（pol_b baseline）勝負計 candidate 勝，導致「candidate 越強、swap 場次反而被算輸」，兩場合計把實力差抵消至期望 ≈0.50；且 per_team/per_archetype/audit 亦錯歸屬。歷史 6v6 cross-team 數字（含 v49a_e2 升 official 的證據、v53a/v54a/v55a gate）不可再當實力證據，gate #1 必須以修正後 harness 重新量測 baseline；§7.23 的 4v4 診斷用當時獨立 temp script（swap 正確）故仍有效。已修正 6v6/4v4 的 candidate side0/1 policy 映射與 candidate team/archetype 歸屬，新增 `--bring4 --cand-preview/--base-preview {heur,fixed,random}`、JSON `cand_order/base_order`、`cand_team/base_team/cand_arch/base_arch`，新增 `deploy/eval/summarize_cross_team.py`（manifest params 相容檢查＋pooled Wilson CI）、`test_eval_cross_team.py` 7 tests（含 side-swap、candidate team attribution、bring4 order、summarizer 驗證）。Gate #2 命令：兩個 manifest seeds 4242/9001，各 `--bring4 --cand-preview heur --base-preview heur --teams 32 --opponents 2 --seeds 4 --modes ots,cts`（每 seed OTS 512 + CTS 512 = 1024；合計 2,048），tactical 兩側，再以 summarize_cross_team.py pool 後 CI 判定。註：repo harness 沿用歷史 `rng_game=np.random.default_rng(seed+7)` 並用獨立 preview rng；§7.23 的 temp script 用 `RandomState(seed+7)`，故同一小樣本 4v4 數字可略有差異（v55e2 vs v49 seed4242 OTS repo harness 為 276-236=.539 vs temp .510）；gate 以 repo harness 重測 v49 baseline 為準。

### 7.24 v56a 可觀察 action 傷害特徵結果（2026-12-23；嚴格雙 gate 未全過，維持 v49a_e2）
- **訓練/匯出**：Kaggle `jeeptsai/pokemon-vgc-v56-bc`：v1 因 test fixture `ids.view(1,12,17)` 未切掉 global ids（234 vs 204）fail-fast（test-only 修正 commit `3d2f339`）；v2 COMPLETE（10 tests OK、partial init v41_best zero-init `action_dmg_head`、資料 v47 76,796 rows / val 7,988）。3 epochs steps 593/1,186/1,779，best val_loss 2.9083（e2）；val action .5127/.5161/.5155、val_ots .4117/.4140/.4149、val_cts .5410/.5447/.5437、val target .581/.599/.608、val value .691/.688/.688。ckpt e0 `5c64ff48...`、e1 `deecee7f...`、e2 `42810983...`；ONNX e0 `9f926ffd...`、e1 `cb102d33...`、e2 `e7cf8cec...`。
- **修正後 cross-team gate（vs v49a_e2，tactical 兩側，每格為兩 seeds pooled；n=2,048 except 6v6 draw）**：
  | epoch | 6v6 historical pooled | 4v4 live-aligned pooled | 判定 |
  |---|---|---|---|
  | e0 | 1028-1020-0 = .5020（CI .4803–.5236） | 1045-1003-0 = .5103（CI .4886–.5318） | fail |
  | e1 | 1065-983-0 = .5200（CI .4984–.5416） | 1061-987-0 = .5181（CI .4964–.5396） | fail |
  | e2 | 1055-991-2 = .5156（CI .4940–.5372；OTS .5156/CTS .5156） | **1078-970-0 = .5264（CI .5047–.5479；OTS .5156 CI .4851–.5461 / CTS .5371 CI .5065–.5674）** | 4v4 pass、6v6 fail |
  e2 4v4 per-archetype OTS/CTS：balance .5806/.6118、rain .3750/.3542、sand .4375/.3594、snow .4688/.6562、sun .3438/.4062、trick_room .4231/.3990（rain/sand/sun/tr 仍弱）。6v6 e2：balance .5987/.5789、rain .4167/.3958、sand .4062/.3281、snow .4219/.5000、sun .4062/.2188、trick_room .3750/.4663。
- **e2 guardrails（全部達標、零退步）**：
  - Tactic matrix OTS **20/27**、CTS **16/27**（=v49）。
  - Holdout_v2：action **.5940**（=v49）、target **.7477**（v49 .5734）、value .7262、ally 42-111/pred_ally_when_foe 29 同；OTS action .3704、OTS target .6667（v49 .5）。
  - CTS v4：action **.5989**（≥.5981）、target **.7308**（≥.5846）、value .7249、pred_ally 8 same。
  - OTS v4：action **.4076**（≥.4057）、protect .192/status .225（同）、target **.7134**（v49 .5680）、value .6164、switch recall .188 same。
  - OTS v5_fresh：action **.4397**（=）、target **.7442**（v49 .6453）、value .7538。
  - Template holdout：action **.4795**（=v49）、target **.4327**（v49 .4011）。
  - Rare diagnostic：rare_action .4872（=v49）、rare_target 0/5、mech_action .4、tactical 不變。
  - Audit：6v6 兩 manifests friendly_fire_dmg=0、4v4=6、step_fail/retry=0；holdout pred_ally_when_foe 29/8/7/0 ≤ baseline 29/8/8/1。
- **裁決**：事前 gate 要求 6v6 與 4v4 兩個 primary 均 CI 低界>0.5；e0/e1/e2 全部未同時通過，依規則 **不升 v56a、official 維持 v49a_e2**。但 e2 是首個在 live-aligned 4v4 gate 達標（.5264 CI .5047–.5479）且所有 guardrails 持平/改善的版本；下一步可（a）以 v56a_e2 做非 official 的 live Top-500 分數線站穩驗證，或（b）以新 seeds 做 confirmatory 4v4 manifests 後再議，不得事後改寫本次 strict gate。另註：歷史 6v6 cross-team 證據受 side-swap bug 影響不可用，v49a_e2 自身的 6v6 優勢亦需修正 harness 重測。
- **事後 confirmatory 4v4（額外 seeds 7777/8888，非事後改寫 gate）**：e2 vs v49 兩新 manifests 為 530-494-0=.5176、523-501-0=.5107；與 4242/9001 合併 4 seeds **2131-1965-0 = .5203（CI .5050–.5355，n=4,096）**；OTS .5112（CI .4896–.5328）、CTS .5293（CI .5077–.5508）；per-archetype OTS/CTS：balance .5414/.5779、rain .3594/.3828、sand .5764/.5347、snow .5250/.7125、sun .4792/.4167、trick_room .4471/.4062；audit friendly_fire_dmg=19、step_fail/retry=0。4v4 小優勢跨 4 seeds 仍在（CI 低 .505），但幅度約 +2pp 且 rain/TR 仍弱；strict gate 仍未通過，official 維持 v49a_e2。

### 7.25 v56a_e2 Live 分數線驗證（2026-12-23，第一批結果 negative；official 仍 v49a_e2）
- **使用者決策**：以 v56a_e2（strict gate 未全過、4v4 pass + guardrails clean）做非 official 的 live 天梯分數線站穩驗證；official 維持 v49a_e2，直到 live 達標再議升版。
- **事前快照（測試啟動前，已修正 rating 欄位口徑）**：格式 `gen9championsvgc2026regmd`；官方 ladder API toplist 以 `elo` 排序，**Showdown 顯示／battle `|player|...|rating` 是 `elo`**（account profile `elo=1090.54`、battle rating 1091 一致；`rpr=1310.55` 是另一 rating 內部欄位，勿混用）。Top-500 floor（#500）`T = elo = 1540.19`（#500 rpr=1657.19）；防守線 `T-50 = 1490.19`、fail 線 `T-100 = 1440.19`。測試帳號 `MDBotVGC` 現況 `elo=1090.54`、`rpr=1310.55`、`rprd=29.84`、W48/L96（144 場，placement 已過）。
- **第一批（8 場，teams [154,344,195,368] ×2）結果**：**1W–7L–0**（team154 0-2、team344 0-2、team195 0-2、team368 1-1）；battle visible rating 1091→1000（最後一場勝後 profile 回復到 **elo=1040**，較起始 1090.54 跌 50.5；`rpr=1301.03`，W49/L103）。8 場樣本小但方向明確向下，離 T=1540.19 仍差 500 分。
- **Client health（首批）**：`mirror_fail=0`；但 `error_retry=1`、`default=1`（team344 t4 Hyper Beam recharge）：Showdown request 的 locked pseudo-move `Recharge` 只有 `{move:"Recharge", id:"recharge"}`、無 `target` 且不在 `moves.csv`，`fallback_choice_from_request` 送出 `move recharge` → `[Invalid choice] Can't move: recharge needs a target` → `/choose default`。另有 2 場 opponent 先 reject OTS 導致 server `|error|An opponent has already rejected open team sheets.`（外部 protocol error，非 action fallback；battle 以 CTS/無 showteam 繼續）。決策來源：heuristic(teamPreview)=8、model=54、force_switch=14、fallback_req=1、default=1；audit flags（replay 對照）action_diff=45、force_switch=14、mega_diff=7、target_suboptimal=2、error_retry=1。
- **修正（已做）**：`deploy/showdown/agent.py` `fallback_choice_from_request` 對 request 無 `target` 的偽/鎖定招（如 `recharge`，或已知 move 的 dex target 屬 choosable）自動補 ` 1` target；新增 `test_fallback_recharge_pseudo_move_gets_target`；`test_showdown_client.py` **19 tests OK**。此批 live 驗證因 client_health 未全乾淨且 rating 向下，不延伸現有 batch；official 維持 v49a_e2，是否修好後再續 live 或先停 live/改 offline 待決。
- **Post-mortem 根因（2026-12-23，停 live 後檢討）**：live `agent.choose_move_choice` 繞過 `OnnxPolicy.choose_actions`，**沒有套用 tactical stack**（`tactical_scoring` 預設 True）：只用了 `action_scores_with_heuristics` 與 `_pick_target` obs_blend，完全未呼叫 `mech.move_components`/`mech.switch_bonus` action 分數，也未用 `mech.pick_target_tactical` 覆寫 target。離線 4v4/6v6 cross-team gate 與 tactic matrix 都用含 tactical 的 `OnnxPolicy.choose_actions`。因此本次 live batch（以及先前 live smoke 若在 tactical 預設開啟後執行）測到的是**非 tactical policy**，不能當作離線 gate 所用部署 stack 的 live 驗證；觀察到的 live 行為（例如只 2 次 voluntary switch、重複 Protect、team195 對 Corviknight 被動）亦可能與此 parity gap 有關。已修：`agent.py` 匯入 `mon_move_id`/`target_logits_for_move`，鏡像 `OnnxPolicy.choose_actions` 的 tactical action scoring（move_components + switch_bonus）與 `mech.pick_target_tactical` target override；新增 `test_live_choice_applies_tactical_stack` 驗證兩者被呼叫與 choice 改變；`test_showdown_client.py` **20 tests OK**。先前 live 結果需在 parity 修正後重測，strict gate/official 仍維持 v49a_e2。
- **修正後第二輪 live（2026-12-23 01:00–01:21，tactical parity + recharge 修正）**：teams [154,344,195,368] ×2 = 8 場安排，實際寫入 7 筆（team195 第 2 場遇 `[client] battle idle timeout (240s)` room 舊 battle 2732923537、rc=2 未寫入；新房間 join 後 updatesearch games 變 null，屬 client session 切換 bug）。7 筆為 1W–6L（team154 0-2、team344 0-2、team195 0-1 + idle timeout、team368 1-1）；帳號 profile W 由 49→51、L 由 103→109（合計本輪 2W–6L、8 場）、`elo=1090.54→1071.91`（總 16 場 3W–13L、-18.6）、`rpr=1310.55→1300.23`，距離 Top-500 floor `elo=1540.19` 仍差 ~468。決策來源 heuristic=7/model=45/force_switch=11（0 voluntary switch）、Protect 15 次；logs 0 個 `|error|`/Invalid choice/fallback（recharge 修正有效），但 idle timeout 仍屬 client health 未清。結論：parity 修正後 tactical live 仍未帶來分數提升，8 場小樣本且帳號長期 W/L 已 51-109；依使用者「停 live 檢討敗因」原則，**再次停止 live 驗證**，official 維持 v49a_e2，下一步回 offline 分析 voluntary switch/team preview/隊伍池強度，不再續燒測試帳號。
- **Offline 敗因分析與 idle-timeout 修正（2026-12-23）**：
  - 第二輪 tactical live 的 45 個 model move decisions 中 **voluntary switch=0**（14 次 switch 全部 force_switch）、Protect 15 次；決策來源 heuristic=7/model=45/force_switch=11；敗場多在 4–10 turns 內被快速擊倒（未有效換位/保留 win condition）。此行為與離線 switch recall 長期低（.18–.24）一致，代表 action policy 的 switch 決策而非 target/rare-trigger 是主瓶頸之一；小樣本不能單獨定位單一隊伍，但全隊池皆呈現 0 voluntary switch。
  - 注意：離線 `audit_replays.py` 對 live JSONL 的 action_diff 不能直接解讀（live log 未記錄 team-preview 選擇與完整我方 bring order，parser 重建狀態會偏；audit 只用來找 mirror/fallback 類 flags，不拿 action_diff 當 live 品質分數）。
  - **Idle-timeout root cause/fix**：舊 battle room 結束後延遲到達的 room lines 在 `cur_battle=None` 時被 `_handle_room_line` 誤認為新 battle（room_id 舊），造成新 battle 被忽略、240s idle timeout；`ShowdownClient` 新增 `finished_rooms`，`on_battle_end` 記錄完成的 room，`_handle_room_line` 忽略 finished room 的 late lines；新增 `test_finished_battle_room_not_reopened_by_late_lines`，`test_showdown_client.py` **21 tests OK**。
  - 下一步單軸方向：action policy 的主動換人/站位（switch supervision/weight 或 candidate features）需另案預註冊；team preview 與隊伍池強度需以固定 4v4 harness 分離測試，不再用 live 直接試錯。

### 7.26 v57a 單軸預註冊：switch decision loss weight（2026-12-23）
- **診斷假設**：v56a_e2 tactical live（修正 parity 後）45 個 model 決策中 0 次 voluntary switch、Protect 15 次；離線 holdout switch recall 仍 .184（OTS v4 .188），switch 樣本僅約 9–12%。前次 v43/v44 失敗的是 synthetic sample-weight 3.0（造成大量誤換）；本次只測 action loss 內建的 loss-level `--switch-weight`（乘在 switch label 的 CE，gate/aux/其他 loss 不變），預期溫和提高 switch 召回/決策而不硬改合法動作或 target。
- **唯一軸**：沿用 v56a 全部 recipe（`bc_v2_synth_v47.npz`、seed52 split、v41_best init/ref、partial zero-init target_cand_head/action_dmg_head、`--target-cand-features --action-dmg-features`、3 epochs、batch128、lr2.5e-5、warmup80、KL0.15、ots_repeat2、所有 flags 不變），唯一改動 `--switch-weight 1.5`（default 1.0）；不新增程式碼/旗標邏輯，改 code-reviewer preflight 後上雲；3 個 epoch-end checkpoint 全匯出 ONNX。
- **事前 gate（任一 epoch 全部通過才升版，否則維持 v49a_e2）**：
  1. 4v4 live-aligned 2×1,024 manifests（seeds 4242/9001，`--bring4 --cand-preview heur --base-preview heur --teams 32 --opponents 2 --seeds 4 --modes ots,cts`）vs official v49a_e2，合併 wr>0.5 且 Wilson CI 低界>0.5；6v6 legacy 2×1,024 同樣需 wr>0.5 且 CI 低界>0.5（與 v56 相同 strict dual gate，不退讓）。
  2. Guardrails：tactic matrix OTS≥20/CTS≥16；holdout_v2 action≥.5940 / target≥.5734 / action OTS≥.3704；CTS v4 action≥.5981 / target≥.5846；OTS v4 action≥.4057、protect≥.192/status≥.225；OTS v5_fresh action≥.4397；template action≥.4795 / target≥.4011；rare diagnostic 不得退步（rare_action≥.4872、dmg/mech 列報告）；audit step_fail/retry=0、friendly_fire_dmg/pred_ally_when_foe ≤2× baseline。
  3. **Switch 專項（本軸假設）**：holdout_v2 switch recall ≥ .21（baseline .184）且 switch precision ≥ .45（避免 v43 式 over-switch）；若 switch recall 未明顯提升，即使其他指標持平亦視為本軸失敗並記錄。
  4. 通過離線 gate 才進 live Top-500 分數線站穩驗證（§7.25），live 前必修 idle timeout/finished_rooms (已完成) 與 parity tests。
- **v57a 結果（2026-12-23；不升版，維持 v49a_e2）**：code-reviewer PASS；Kaggle v57-bc v1 COMPLETE（v47 data/8 tests OK/`--switch-weight 1.5`），val `sw_rec` .321/.293/.307、`sw_pre` .404/.435/.408（val action .507/.512/.510，val loss 為加權後不可與 v56a 比）；ckpt e0/e1/e2 `b19be8fb...`/`96e62692...`/`66fb4eeb...`；ONNX e0 `962e954d...`、e1 `30d8f6da...`、e2 `13fca9a7...`。**Switch 假設只部分成立**：holdout_v2 switch recall .267/.245/.260 達 ≥.21，但 precision **.401/.446/.427 全部 < .45**（e1 差 .004），validation 已見同方向 precision 下滑。Guardrails 也退步：holdout_v2 action .583/.589/.587（<.5940）、OTS v4 action .377/.390/.387（<.4057）protect .179/.173/.176（<.192）status .200/.202/.206（<.225）、OTS v5 action .412/.422/.415（<.4397）、CTS v4 action .586/.594/.592（<.5981）、template action .440/.457/.471（<.4795，e0 target .385<.401）、tactic matrix CTS e0/e1 14/27（<16）、rare_action .410/.436/.436（<.4872 diagnostic）；target 仍升（holdout .733-.748、OTS .681-.713）。依事前 gate 直接 reject（guardrail/switch precision fail，primary cross-team 未再花時間跑），**official 維持 v49a_e2**。教訓：單純 loss-level 上調 switch 權重會把 action 推向過度換人並拉低 action/protect/status/template，不能用粗暴 loss weight 解 voluntary switch=0；需 context-aware switch 特徵/輔助頭或把 switch 決策與 action 分離。

### 7.27 v58a 單軸預註冊：context-aware switch threat features（2026-12-23）
- **診斷假設**：v57a 顯示提高 switch 權重雖增 recall 但 precision 崩與 action/protect/status/template 全退；live tactical batch 亦 0 voluntary switch。現有 switch pointer 的 23 維特徵只有 hp/bench/status/stats/boosts/速度差/一般屬性防禦面/自身招式 proxy，缺「對手 active 可見招式對每個 candidate 的即時 incoming 傷害/lethal」與「candidate 對 active foe 的 outgoing ds/lethal/safe」；因此模型無法在「這隻會被秒、板凳有安全換入」時提高 switch 分數。改以候選層級可觀察特徵 + zero-init residual head（不改 loss weighting）提供 context。
- **唯一軸**：v56a 完整 recipe（`bc_v2_synth_v47.npz`、seed52 split、v41_best init/ref、partial zero-init target_cand_head/action_dmg_head、`--target-cand-features --action-dmg-features`、3 epochs、batch128、lr2.5e-5、warmup80、KL0.15、ots_repeat2、所有 flags 不變）加 `--switch-threat-features`（無 switch_weight）：新增 `switch_threat_head`（zero-init，輸入 `[slot_out, ally_token, 10維威脅特徵]`）殘差加到 switch logits（gate/action/target 不變；推論 ONNX 介面不變）。特徵：每個隊伍 member（含板凳）對 2 個 active foe 的 incoming best ds/lethal（由對手可見 damaging 招、attacker/defender stats+boosts+HP+type 推估；OTS 全招、CTS visible/revealed 招 fallback）、outgoing best ds/lethal（自身可見招）、matchup diff、safe_incoming (in_max<=.25)；無 species/team whitelist、不改合法動作。
- **事前 gate（任一 epoch 全部通過才升版，否則維持 v49a_e2）**：同 v57a strict dual gate（4v4 live-aligned + legacy 6v6 各 2×1,024 vs v49 均 wr>0.5 & Wilson CI 低界>0.5）；tactic matrix OTS≥20/CTS≥16；holdout_v2 action≥.5940/target≥.5734/OTS action≥.3704、CTS v4 action≥.5981/target≥.5846、OTS v4 action≥.4057/protect≥.192/status≥.225、OTS v5≥.4397、template action≥.4795/target≥.4011、rare diagnostic 不退步、audit clean；switch 專項 holdout_v2 recall≥.21 **且 precision≥.45**；任一 epoch 全過才升版，通過才 live。需 code-reviewer preflight PASS 後上雲。
- **Protocol 修訂（2026-12-23 使用者同意，v58a 評估前）**：**6v6 不再作為升版硬 gate，降為 diagnostic-only**（仍可跑作機制/長局回歸與 per-archetype 參考，但不阻擋升版）；primary gate 改為 **4v4 live-aligned**：對 official `v49a_e2` 的兩個固定 manifests（seeds 4242/9001，`--bring4 --cand-preview heur --base-preview heur --teams 32 --opponents 2 --seeds 4 --modes ots,cts`，每 seed 1,024 場、合計 2,048 場，tactical 兩側）wr>0.5 且 Wilson CI 低界>0.5，並報 OTS/CTS 與 per-archetype 分項（要求模式不崩塌）。理由：live VGC 是 bring-4/lead-2，6v6 非 live 格式且舊 6v6 證據曾受 side-swap bug 影響；v56a_e2 已通過 4v4 gate 與全部 guardrails 卻被 6v6 擋下。其餘 holdout/tactic/template/rare/switch/audit guardrails 維持不變；v58a 尚未看評估結果，屬事前格式修正。
- **v58a 結果（2026-12-23；switch 專項失敗，reject，維持 v49a_e2）**：code-reviewer PASS；v58-bc v1 COMPLETE（v47 data、3 epochs、`--switch-threat-features` zero-init head），ckpt e0/e1/e2 `f13fc93d...`/`e7e4807c...`/`00d8f376...`；ONNX e0 `843e0547...`、e1 `a4ef0d05...`、e2 `ae81a7ae...`。Holdout_v2 評估（vs v49）：action e0/e1/e2 .5922/.5960/.5941；target .7331/.7441/.7477；value .7250/.7257/.7262；**switch recall .1913/.1748/.1846（全部 < .21；baseline .184）**、precision .5278/.5743/.5412（≥.45 但 recall 未達）；e0 action<.5940、e1 OTS action .358<.3704；e2 僅 switch recall 未達。新 context threat head 幾乎沒改變行為（val sw_rec 與 v56a 相近），未能帶動 voluntary switch。依事前 gate switch 專項直接 reject，**不以 6v6/4v4 主 gate 再花時間**；official 維持 v49a_e2。教訓：增加離線特徵但 head 零初始化 + 3 epochs 低 lr 下若訊號弱，action 分佈幾乎不變；switch 問題需更大監督訊號（auxiliary head / 資料分配 / live-policy），不能只加候選特徵期待自發學會。

### 7.28 v59a 單軸預註冊：slot-level switch-gate threat features（2026-12-23）
- **診斷假設**：v58a 只在 switch candidate logits 加 residual，factorized gate logit（決定 switch vs move 的整體偏移）完全未接觸新威脅特徵；候選分數改變無法越過 gate 的 move 偏壓。v59a 把 threat context 直接加在 gate logit（zero-init `gate_threat_head`），特徵為 [active in_f0/in_f1/max_lethal_in/out_f0/out_f1/matchup_diff/hp_ratio, bench_min_incoming_max, bench_best_diff, active_safe_in] 10 維；不使用 loss weighting、不改候選/合法空間；以 gate BCE 與既有 action loss 自然學習 switch 時機。
- **唯一軸**：v56a recipe（`bc_v2_synth_v47.npz`、seed52 split、v41_best init/ref、partial zero-init target_cand_head/action_dmg_head、`--target-cand-features --action-dmg-features`、3 epochs、batch128、lr2.5e-5、warmup80、KL0.15、ots_repeat2、所有 flags 不變）＋ `--gate-threat-features`（zero-init `gate_threat_head` 輸入 `[slot_out,10維]` residual 加在 factorized gate_logit；無 switch_weight/switch_threat_head）；推論 ONNX 介面不變。
- **事前 gate（protocol 修訂後：4v4 primary、6v6 diagnostic-only）**：對官方 v49a_e2 兩個固定 4v4 live-aligned manifests（seeds 4242/9001、`--bring4 --cand-preview heur --base-preview heur --teams 32 --opponents 2 --seeds 4 --modes ots,cts`，合計 2,048 場）wr>0.5 且 Wilson CI 低界>0.5，報 OTS/CTS 與 per-archetype；tactic matrix OTS≥20/CTS≥16；holdout_v2 action≥.5940/target≥.5734/OTS action≥.3704、CTS v4 action≥.5981/target≥.5846、OTS v4 action≥.4057/protect≥.192/status≥.225、OTS v5≥.4397、template action≥.4795/target≥.4011、rare diagnostic 不退步、audit clean；switch 專項 holdout_v2 recall≥.21 且 precision≥.45；任一 epoch 全過才升版，6v6 只列 diagnostic；通過才 live。需 code-reviewer preflight PASS 後上雲。
- **v59a 結果（2026-12-23；switch recall 未變，reject，維持 v49a_e2）**：reviewer 發現 test fixture stale assert B1（`test_train_bc_weighting`），修正並補 gate assertions 後複審 PASS；v59-bc v1 COMPLETE（`--gate-threat-features`）。val action .5129/.5162/.5153、sw_rec .2434/.2224/.2343、gate_acc .8899；ckpt e0/e1/e2 `8d169351...`/`830dbe7f...`/`7806c37c...`；ONNX e0 `578d5c69...`、e1 `e4487919...`、e2 `7dc525e7...`。Holdout_v2：action .5922/.5958/.5941、target .7330/.7441/.7477、value .7248/.7257/.7262；**switch recall .1913/.1748/.1846（全部 < .21）**、precision .5278/.5720/.5403；幾乎與 v58a 相同，zero-init gate residual 在 3 epochs 低 lr + KL 下未實質移動 gate/switch 決策。依事前 switch 專項直接 reject，**未跑 4v4/6v6 primary**；official 維持 v49a_e2。教訓：新 residual head 以 zero-init + 相同低 lr 訓練，輸出移動量近乎 0；下一步若要讓新 head 生效，需改變最佳化強度（如 gate loss weight）而非再堆同型特徵。

### 7.29 v60a 單軸預註冊：factorized gate weight 2.0（2026-12-23）
- **假設**：v59a gate_threat_head 未能移動 gate；現有 `gate_weight=0.5` 對 gate BCE 監督太弱，而 v57a 是主 action CE 的全域 switch 權重（傷 switch candidate/action 分佈）。本次只把既有 factorized gate BCE 權重從 0.5 提到 2.0（不改 action CE、不改 target/其他 loss、不改模型/資料），直接加強 switch-vs-move gate 監督，預期 gate/switch recall 上升但不應像 v57 那樣扭曲 switch candidate ranking。
- **唯一軸**：v59a 完整 recipe（v47 data、v41 init/ref、`--target-cand-features --action-dmg-features --gate-threat-features`、3 epochs 等全同）＋ `--gate-weight 2.0`；無新程式碼（既有 CLI/TrainConfig）。仍需 code-reviewer preflight 確認 loss 權重 scaling 與 checkpoint/resume 安全。
- **Gate（protocol v2）**：4v4 live-aligned 2×1,024 vs v49a_e2 wr>0.5 & Wilson CI 低界>0.5；6v6 只列 diagnostic；tactic matrix OTS≥20/CTS≥16；holdout_v2 action≥.5940/target≥.5734/OTS action≥.3704、CTS v4 .5981/.5846、OTS v4 .4057/protect .192/status .225、OTS v5 .4397、template .4795/.4011、rare 不退、audit clean；switch 專項 holdout_v2 recall≥.21 且 precision≥.45；任一 epoch 全過才升版，通過才 live。
- **v60a 結果（2026-12-23；switch recall 仍 < .21，reject，維持 v49a_e2）**：reviewer PASS；v60-bc v1 COMPLETE（v59a recipe + `--gate-weight 2.0`；val loss 為加權後不可與 v59a 比，gate_loss/gate_acc 未加權：gate_acc .8899、gate_loss .317/.316/.3153；val sw_rec .2489/.2261/.2361、val sw_pre .4884/.5061/.4896）；ckpt e0/e1/e2 `04a8dc25...`/`7d7e9525...`/`7cf59ddc...`；ONNX e0 `e92aaf7a...`、e1 `a44eeb0d...`、e2 `ef7497af...`。Holdout_v2：action .5906/.5940/.5931、target .7327/.7444/.7480、value .7254/.7280/.7283；**switch recall .1907/.1864/.1919（全部 < .21）**、precision .5191/.5545/.5358；e0 action<.5940、e1 OTS action .358<.3704，e2 亦只差 switch recall。依事前 switch 專項 reject（未跑 primary），official 維持 v49a_e2。教訓：即使 gate BCE ×4，zero-init gate threat head 仍未產生足夠 switch 決策變化；v57/v58/v59/v60 四種 switch 干預皆未達 recall≥.21 且保 precision/action，停止此方向（不再加 loss weight/同型 head），轉向 team preview/team-selection 或其他結構性 policy 改進。

### 7.30 C-sim rollout team-preview search（inference-only；live candidate）
- **動機**：live v56 批次 1–7L、voluntary switch 0；同時 4v4/6v6 都以 heuristic `choose_team_order` 決定 4 帶 2。Team preview subset/lead matchup 可能被 heuristic 錯配；以 C sim + 同部署 policy 對候選 preview 做 rollout 選擇，無需重訓。
- **離線 pilot（temp script，兩側僅 candidate preview strategy 不同）**：v56a_e2 同模型 simsearch vs heuristic：seed4242 8 teams 128 場 **102-26-0 = .797**（OTS .797/CTS .797）、seed9001 另 8 teams **84-44-0 = .656**、合計 **186-70-0 = .7265（256 場）**；heur vs heur sanity 62-66=.484。官方 v49a_e2 同模型 simsearch vs heuristic seed4242 128 場 **96-32-0 = .75**（OTS 49-15=.766、CTS 47-17=.734）。simsearch 以 15 subsets（heuristic 內部排序）＋最佳 subset 12 lead orders、每 candidate 2 seeds，預測對手 heuristic preview；live preview 單次約 3.8s（time budget 18s，逾時 fallback heuristic）。
- **實作（repo，commit pending）**：新增 `deploy/showdown/preview_search.py`（自包含 C-sim rollout `_run_sim_game`、`choose_preview_simsearch`；OTS showteam→`replay_to_sim.team_from_sets` 建對手 cfg；只在有 OTS showteam 啟用，否則 heuristic）；`agent.choose_team_preview` 在 `agent.preview_search` 且 OTS showteam 時呼叫，失敗 fallback heuristic；`LiveAgent.preview_search`；`play.py --preview-mode {heur,sim}`（預設 heur，live 驗證後才考慮預設）；`test_showdown_client.py` 加 integration/fallback tests（23 tests OK）。無 species/team whitelist、不改對手/合法 choice、不改模型/ONNX/offline gate。
- **待驗證/風險**：offline pilot 假設對手 heuristic preview，真實人類/不同 bot 的 preview 不同，優勢可能縮小；需在 live 以 Top-500 分數線站穩規則測試（先官方 v49a_e2 + `--preview-mode sim` 或 v56a_e2，依實際效果），並確認 preview runtime 不會 timeout、client_health=0；若 live 無效或 timeout 則維持 heur。code-reviewer preflight PASS 後才上 live。
- **Reviewer B1/B2 修正（2026-12-23）**：初版 FAIL：B1 move slots 未 canonical order、B2 對手 SP 用 species-only 與 live mirror 不同；修正為 `_dicts_to_cfgs` moves 升冪排序、`_opponent_cfgs` deepcopy→mirror `_default_spread_for_set`（evs/ivs）→`_canonicalize_moves`→`team_from_sets(infer=False)`；另加 per-game rng、10s budget、max_choose/team 長度驗證、last_preview_info 記錄、client preview metadata；26 tests OK；reviewer 複審 PASS。commit `1f8415f`（初版）、`c1221f8`（B1/B2）、`b677748`（preview decision metadata）。
- **Live pilot（官方 v49a_e2 + `--preview-mode sim`）結果（2026-12-23，8 場完成）**：輸出 `data/raw/showdown_live/live_v49a_e2_simpreview_multiteam.jsonl`；8 場 **2W–6L–0**（team154 1-1、team344 1-1、team195 0-2、team368 0-2；唯一非模型勝場為 game1 對手 t1 投降，1 真勝為 game2 vs HospitalityCheck 1089；敗場對手 rating 1005/1161/1185/1000/1080/1027）。**preview search 實際只在 2/8 場執行**（OTS 雙方可見 showteam：game2 elapsed 2.58s order [0,2,1,5] 勝、game3 elapsed 1.58s order [0,1,2,3] 敗）；其餘 6 場 fallback heuristic（2 場對手明確 reject OTS、4 場等待 5s 內對手未 accept showteam，含對手 preview 拖延 20–30s）。preview 執行時間安全（<3s，無 timeout），但低天梯 OTS 接受率低使 sim preview 覆蓋有限。決策來源 teamPreview heuristic 6 / sim 2、model move 54、force switch 13；model 決策中 voluntary switch 仍僅 2 次（都在 sim 場 t1），Protect 18 次、Helping Hand 17 次；value_logit 多數偏負。**client health**：無 mirror_fail / fallback_req / default / Invalid choice；`|error|` 1 次（game4 對手先 reject OTS 後 client 仍送 `/acceptopenteamsheets`，server 回「already rejected open team sheets」的外部 protocol error，不影響 choice；可後續以 rejected 訊息抑制送出來清零）。**Rating**：帳號 elo **1071.91→1014.48**（-57.4）、rpr 1300.23→1298.92、profile W51/L109→**W53/L115（本輪 2W–6L）**、gxe 25.6；確認 Top-500 floor `T=elo 1541.05`（#500 vgcltmdricedragon 1541.05；防守線 1491.05、fail 1441.05），距 T 仍差 **526.6**。**判定**：live 分數線連續三批（第一批 1W-7L、第二批 1W-6L+timeout、本批 2W-6L）皆負向且未接近 T；preview search 非主因（只覆蓋 2 場），整體 live 強度遠低於 Top-500 門檻。依分數線規則 **停止 live 消耗**；official 維持 v49a_e2，回 offline 做敗因診斷（policy 絕對強度、live vs gate 配置 parity、mechanics/sim 覆蓋與 BC/搜尋改善），修復與新證據後再考慮 live。
- **Live 敗因初步診斷（2026-12-23，verification）**：(a) live mirror 在逐回合重建與實際決策一致（對 game2/3/5/6 以 log prefix 呼叫 `mirror.build_mirror_state` + `OnnxPolicy.choose_actions`，回合/HP/terrain/classes/targets 與 logged 決策一致；game6 turn1 terrain=Psychic 且 is_ots=False），非 mirror 走鐘；(b) **live vs offline gate 配置 parity 缺口**：`play.py` 用 `mega_mode="prior"` + `assign_ev_spreads` + heuristic/sim preview，而 `eval_cross_team`/tactic_matrix 預設 `OnnxPolicy(mega_mode="off")` 且用 `apply_stat_points`，gate 未測 live 的 Mega 決策與 EV 配點；`agent` preview→mirror state ok，但 `preview_search` 只在 OTS showteam 可用時觸發（本次 2/8）；(c) **C sim / 推論機制缺口示例**：game6 t1 Incineroar Fake Out 打 grounded Indeedee 被 Psychic Terrain 擋下，但 `sim/src/turn.c` 無 Psychic Terrain 擋 priority 的實作、`action_scores_with_heuristics`/`mech` 也未計入；Fake Out/terrain 類機制在 C sim 自對弈與 rollout 中會得到錯誤結果，離線 gate 與 live 真實機制不一致。下一步先做診斷性離線比較與修正，不直接改 official。

### 7.31 推論期通用機制修正：Helping Hand joint consistency＋priority block（inference-only，2026-12-23）
- **診斷證據（live 54 個 move 決策重播）**：用 `mirror.build_mirror_state` + `OnnxPolicy` 在 log prefix 狀態重播 v49a_e2 live 8 場 54 個 move 決策，classes/targets/mega 與 logged 幾乎完全一致（2 個決策因 prefix 截法差 1，state parity 良好）。**舊 runtime policy 的問題**：(1) tactical stack 把 Helping Hand（HH）獨立加分（`helping_w .6 × aw 3.0`），兩槽獨立 argmax 會產生「HH + 隊友 Protect / Tailwind / 其他非攻擊招」的浪費組合：live 8 場 logged 有 17 次 HH、其中 **7 次 HH→Protect**（game0 t2、game2 t2/t4、game4 t4、game5 t3/t5/t7）；重播舊 policy 為 protect 18、HH 15、HH→Protect 5、switch 2。(2) Fake Out 只因 Armor Tail/鬼系/Inner Focus/Covert Cloak 降分，未算 Psychic Terrain（grounded target 擋 priority）與 Queenly Majesty；live game6 t1 對 grounded Indeedee Fake Out 被 Psychic Terrain 擋、game7 t2 我方 Indeedee 的 Psychic Terrain 同樣擋我方 Fake Out；`mech.blocked_target`/`_pick_target` 也無此檢查。
- **修正（通用機制、無 species/team whitelist、不改模型/ONNX/訓練資料）**：
  - `deploy/inference/policy.py`：新增 `choose_slot_classes(...)` 共享給 `OnnxPolicy.choose_actions` 與 `deploy/showdown/agent.py::choose_move_choice`（消除 live/eval 重複路徑）；對合法 class 枚舉成對分數（含既有 tactical 分數），當 HH 的隊友該回合不是 damaging move（Protect/status/switch/pass）時，HH 分數改採移除 `helping_w` 且再 -2.0 的 no-HH 分數（不硬 ban、仍在合法候選中），並跳過雙槽同板凳 switch；當隊友選攻擊招時保留 HH tactical bonus。新增 `obs_priority_blocked`（Psychic Terrain + grounded（Flying/Levitate/Air Balloon 例外），及 Armor Tail/Queenly Majesty/Dazzling side-wide）；`action_scores_with_heuristics`、`_pick_target` Fake Out 分支套用；`mech.blocked_target`/`score_target_candidates` 同步（priority block 視為 blocked）。
  - `deploy/inference/mech.py` 重用 policy 的 grounded/priority-block helper；`deploy/showdown/agent.py` 改用共享 `choose_slot_classes`。
- **驗證**：`test_showdown_client.py` **28 tests OK**（新增 HH+Protect joint coordination 兩種 partner 情境、Psychic Terrain/Queenly/Armor Tail/Fake Out 測試）、`test_mech.py` 8 OK、`test_eval_cross_team.py` 7 OK；tactic matrix v49a_e2 **OTS 20/27、CTS 16/27**（與 baseline 相同，`helping_hand` 在 pair 重評後由 HH+Protect 轉為 HH+Make It Rain 仍 PASS）；C-sim 絕對基線重測（16 teams ×2 opponents ×2 sides，live 配置）：v49live vs Random 64-0/64-0，vs MaxDmg **OTS 47-17=.734 / CTS 39-25=.609**（修正前 OTS 48-16=.75 / CTS 35-29=.547；單一 seed 64 場 CTS +6pp 方向正向但雜訊大）；v49 同模型 gate 配置 vs live 配置：OTS 26-38、CTS 29-35（mega prior 在此自對弈較有利）。重播 live 54 個決策：新 policy protect 14、HH 14、switch 3、**HH→Protect=0**；10/54 決策改變，皆為移除浪費 HH 或 blocked Fake Out（例如 game6 t1 Fake Out→切招、game7 t2 Fake Out→切招、game5 t1 HH→攻擊、game0/2/4 HH+Protect 改為攻擊/HH 搭配）。live 重測前仍需後續 offline/health 確認；official 維持 v49a_e2。**未改 `sim/`**：C 引擎尚未實作 Psychic Terrain/Queenly Majesty priority 擋招，rollout/自對弈仍有機制近似（下一個 sim 修正案由 c-sim-verifier 驗證）。

### 7.32 v61a 單軸預註冊：未用高 rating 真實人類 replay 資料擴充（2026-12-23）
- **診斷依據**：live 8 場失敗且 CTS 佔 6/8；v49/v56 在 4v4 C-sim 對 MaxDmg 的 CTS 僅 35-29=.547（修正後 39-25=.609），與 high-rating CTS 訓練資料不足一致。檢查全部 42 個既有 npz 與 `replay_index.sqlite`：有 **1,927 個未曾進入任何 train/holdout/diagnostic npz 的 raw replays**（1,310 筆 >=1600、477 筆 1500-1599、其餘少數；1,797 main + 130 bo3；24 筆 showteam）。抽 raw jsonl 得 1,819 筆（108 筆 raw chunk 無記錄），`build_bc_dataset.py --obs-mode auto --infer-stat-points --hp-tolerance 100` accepted **1,769 筆 / 25,330 rows**（OTS 12 / CTS 25,318；skipped 50 典型 parse/incomplete）；accepted rating 分布 **>=1600 1,301、1500-1599 468**（全 main ladder、無低 rating 注入）；與 `real_v55` replay 交集 0、與所有 frozen holdout 交集 0。
- **唯一軸（資料）**：v56a_e2 完整 recipe/架構/超參/init/ref **完全不變**（`bc_v2_synth_v47` → `bc_v2_synth_v61`；seed52 split、v41_best init/ref、3 epochs、batch128、lr2.5e-5、warmup80、KL0.15、ots_repeat2、dropout .2、wd .03、pointer/mode-embed/move-features/damage-features/aux-move-head/factorized-head/switch-features/move-target-head/target-weight .8/target-cand-features/action-dmg-features），唯一改 `--data`。`bc_v2_synth_v61.npz` = real_v55（3,420 replays/55,040 rows）+ 新 1,769 replays/25,330 rows + synth_v47（6,950 replays/25,944 rows, sample weight 0.35）：**106,314 rows / 12,139 replays / real 80,370 / weight sum 89,258.95**，mode_counts ots 25,160 / cts 81,154，sha256 **`8c5a15950c06104d7ca89c56a6fed87f90c245a8c5db528d23b1831667cf5850`**；與 holdout_v2、CTS v4、OTS v3/v4/v5_fresh、chunk6、template holdout replay 交集全 0（chunk5 舊診斷檔重疊不屬 frozen holdout；新 1,769 與其亦 0）。
- **雲端訓練（待 code-reviewer preflight PASS 後 push）**：Kaggle `jeeptsai/pokemon-vgc-v61-bc`；code dataset `pokemon-sd-bc-v60-code`（train_bc.py sha `9d10badd...`、test sha `2625a611...`，v56 flag 子集下行為與 v56 相同）、data dataset `pokemon-sd-bc-v61-data`（已建立 private, npz sha 8c5a1595...）；script `kaggle_v61/train_v61_kaggle.py` assert train/test/asset/data sha、執行 weighting tests、3 epoch-end ckpt、resume support；輸出 3 ONNX 匯出待評估。
- **事前 gate（任一 epoch 全過才升版，否則維持 v49a_e2）**：protocol v2：4v4 live-aligned vs official `v49a_e2` 固定 2×1,024 manifests（seeds 4242/9001，`--bring4 --cand-preview heur --base-preview heur --teams 32 --opponents 2 --seeds 4 --modes ots,cts`，tactical 兩側）合併 wr>0.5 且 Wilson CI 低界>0.5，報 OTS/CTS 與 per-archetype 不崩塌；6v6 diagnostic-only；tactic matrix OTS≥20/CTS≥16；holdout_v2 action≥.5940、target≥.5734、OTS action≥.3704；CTS v4 action≥.5981、target≥.5846；OTS v4 action≥.4057、protect≥.192、status≥.225；OTS v5_fresh action≥.4397；template holdout action≥.4795、target≥.4011；rare diagnostic 不退步；audit step_fail/retry=0、friendly_fire_dmg/pred_ally_when_foe ≤2× baseline；switch 專項 holdout_v2 recall≥.21 且 precision≥.45。若通過才進入 live 分數線驗證候選（仍需先更新 client health / 小批次確認）。
- **v61a 結果（2026-12-23；多項事前 guardrail/switch 專項失敗，reject，維持 v49a_e2）**：reviewer preflight **PASS**（資料/sha/recipe/checkpoint/OOM 全核、建議限縮結論為高 rating CTS 資料軸）；Kaggle `pokemon-vgc-v61-bc` COMPLETE（106,314 train / 10,794 val；train action_acc .519/.522/.525、val action .533/.536/.536、val sw_rec .182/.176/.180、val_cts .565/.568/.568；best_val 2.8068）；ckpt e0/e1/e2 `d6fe3bbe…`/`cdc17e59…`/`3bf09818…`；ONNX e0 `f3aad9fc…`、e1 `bdf57d67…`、e2 `276f5586…`。**凍結 holdout 結果（raw head ONNX，v49 baseline in parentheses）**：
  - Holdout_v2：action **.5949/.5984/.5987**（v49 .5940；≥.5940 pass）、OTS .3951/.3704/.3827（≥.3704 pass）、target **.7460/.7518/.7539**（.5734，改善）、value **.7314/.7346/.7355**（.7262，改善）、**switch recall .1711/.1638/.1638（< .21 FAIL）**、precision .5761/.6036/.6036；protect .4604/.5111/.5111、status .4591/.4958/.4982。
  - CTS holdout v4：action .5968/**.6040**/**.6031**（.5981；e0 <門檻 fail）、target .7330/.7396/.7400（.5846，大幅改善）、value .7229/.7258/.7281、**switch recall .1765/.1647/.1647**（.1812，全退）、precision .5282/.5645/.5600；protect .4593/.5052/.5037、status .4843/.5138/.5166。
  - OTS v4（hi）：action **.4274/.4265/.4260**（.4057，改善）、target .7040/.7160/.7151（.5680，大幅改善）、value .6051/.6134/.6164（.6149）、**switch recall .1026/.1068/.1068（< .21；v49 .188）**、protect .1761/.1950/.1887（≥.192：e1 pass、e0/e2 fail）、status .2423/.2423/.2404（≥.225 pass）。
  - OTS v5_fresh：action **.4523/.4598/.4648**（.4397，pass）、target .7267/.7558/.7558（.6453）、value .7192/.7154/.7308（.7538，略退）、switch recall .0968/.0968/.1290（.1935）。
  - Tactic matrix：OTS **19/27**（<20 FAIL，v49 20）、CTS **14/27**（<16 FAIL，v49 16）。
  - Template holdout：action **.4341/.4682/.4648**（<.4795 FAIL；v49 .4795）、target .4269/.4427/.4398（≥.4011 pass）。
  - Rare diagnostic（holdout_v2）：rare_action e0 .4615（<.4872 fail）、e1/e2 .4872（=）、rare_target 0、mech_action .4、tactical unchanged。
- **判定/教訓**：v61a 依事前規則 reject（switch recall、OTS protect e0/e2、tactic matrix、template action 多項 fail；未跑跨隊 primary，official 仍 v49a_e2）。新增純高 rating main-ladder CTS 資料確實讓平均 action/target/value 與 OTS/CTS action 上升（target +14~17pp vs v49，value +1pp），但**決策分佈往少換人偏移**（switch recall 降 ~2–8pp、OTS v4 幾乎腰斬）、並拖累 tactic/template 與 early epoch protect；說明 candidate 不是單純資料不足，而是 CTS 高 rating 人類示範與 OTS/競技模板行為有 trade-off。後續若要利用此資料軸需重新設計資料混合/加權（保 OTS/tactic/switch）而不是再擴純 CTS，且不得事後改 pre-registered gate；暫無新 checkpoint 升版。

### 7.33 C sim 機制 parity 修正：Queenly Majesty/Dazzling priority gate＋Psychic Terrain onTryHit（2026-12-23）
- **背景**：§7.31 live replay 發現 Fake Out 被 Psychic Terrain 擋下（game6 t1、game7 t2），但 C 引擎 `turn.c` 的 Armor Tail TryMove gate 只認 `ABILITY_ARMORTAIL`（296），未含註解所稱 Queenly Majesty(214)/Dazzling(219)，且完全沒有 Psychic Terrain priority 擋招；推論 heuristic 修正不能替代 sim 對齊（rollout/自對弈/校準）。
- **修改（`sim/src/turn.c`，無 ABI/資料佈局/PRNG 變動）**：
  - Armor Tail TryMove gate 條件擴充為 `ABILITY_ARMORTAIL || ABILITY_QUEENLYMAJESTY || ABILITY_DAZZLING`（維持既有 side-wide、effective priority > 0.1、mold/ignored 檢查）。
  - 在 `hitStepTryHitEvent` 階段 1、priority-4 Wide/Quick Guard 之後、priority-3 Protect 家族之前，新增 Psychic Terrain onTryHit：`field.terrain == TERRAIN_PSYCHIC && resolve_priority_x10(...) > 1 && mv->target != TARGET_SELF && tgts[i].side != act->side && !(volatile_flags & VOL_SEMI_INVULNERABLE) && mon_grounded(target)` → `alive[i]=0; continue;`（對應 Showdown `data/moves.js` psychicterrain onTryHitPriority 4；PP 已扣、無傷害/secondary、無 PRNG；ally/self/foeSide 排除）。
- **回歸測試（`sim/tests/test_api.c` §7 內新增 10 checks）**：Psychic Terrain grounded Fake Out 被擋（無傷/flinch、PP 扣、目標反擊）與 Flying target 不受擋；Queenly Majesty Fake Out cant、Prankster Spore 被擋（effective priority +1）、Dazzling runtime override Fake Out cant。
- **驗證（repo 實跑）**：`cd sim && mingw32-make test`：staticdb **189 PASS**、damage **409 cases / 13,056 roll-checks / 0 fail**、turn checks **12,558**、multiturn checks **19,678**、test_api **145 PASS / 0 FAIL**（原 135+10）、test_encode **63 PASS**；rollout fingerprint 仍 `6a1b5e42`。`mingw32-make sanitize-trap` 全 PASS（Windows 無 ASAN，trap 模式）。bench 20000×300：1T 11,744 / 2T 18,657 / 4T 33,333 / 8T 57,803 games/s，agg_fnv `c192ac2` 不變，1T==多執行緒逐 byte PASS。無推論/模型/ONNX/官方 checkpoint 變更，official 仍 `v49a_e2`。

### 7.34 v62a 單軸預註冊：延長 optimization schedule（2026-12-23）
- **診斷依據**：v56/v49 只在 v47 資料訓練 3 epochs、lr 2.5e-5、warmup 80、KL .15，train/val action acc 幾乎相等（underfit）；歷史 v48 用 8 epochs、lr 4e-5、warmup 150、KL .10 在舊 v47 資料/舊特徵上，holdout_v2 action .6002、target .6407、value .7356、template action .6784，遠高於 v49/v56，但 v48 缺 v53+ target-cand/action-dmg 特徵且當年 cross-team 舊 harness 有 side-swap bug。目標：以現行 v56a_e2 features/資料重跑長 schedule，取得更高 action/target/value/template 且維持 cross-team。
- **唯一軸（optimization budget）**：資料固定 `bc_v2_synth_v47.npz`（sha `046b4140…`，10,076 replays/76,796 rows）、split seed52/val .1、init/ref `v41_best.pt`、batch128、dropout .2、wd .03、ots_repeat2、全部 v56 feature flags（pointer/mode-embed/move/damage/aux-move/factorized/switch/move-target/target-weight .8/target-cand/action-dmg）不變；**唯一改** `--epochs 8 --lr 4e-5 --warmup-steps 150 --kl-coef 0.10`（原 3/2.5e-5/80/0.15）。Kaggle `jeeptsai/pokemon-vgc-v62-bc`（data dataset `pokemon-sd-bc-v62-data`、code `v60-code`）；save-every 500/keep-periodic2/save-epoch-checkpoints，8 個 epoch-end ckpt 全部匯出 ONNX（`kaggle_export_v62`）。
- **事前 gate（任一 epoch 全過才升版，否則維持 v49a_e2）**：protocol v2：4v4 live-aligned vs official `v49a_e2` 固定 2×1,024 manifests（seeds 4242/9001，`--bring4 --cand-preview heur --base-preview heur --teams 32 --opponents 2 --seeds 4 --modes ots,cts`，tactical 兩側）合併 wr>0.5 且 Wilson CI 低界>0.5，報 OTS/CTS 與 per-archetype 不崩塌；6v6 diagnostic-only；tactic matrix OTS≥20/CTS≥16；holdout_v2 action≥.5940、target≥.5734、OTS action≥.3704；CTS v4 action≥.5981、target≥.5846；OTS v4 action≥.4057、protect≥.192、status≥.225；OTS v5_fresh action≥.4397；template holdout action≥.4795、target≥.4011；rare diagnostic 不退步；audit step_fail/retry=0、friendly_fire_dmg/pred_ally_when_foe ≤2× baseline；switch 專項 holdout_v2 recall≥.21 且 precision≥.45。8 個 epoch 先全跑凍結 guardrails，只有全部 guardrail 通過的 epoch 才跑 primary；全部失敗即 reject，不改 gate、不 live。
- **後續（若 v62a 只差 switch）**：另案預註冊 v62b inference-only switch logit calibration（校準 bias 只在 v47 training validation split 上以 recall≥.21/precision≥.45 與 action/protect/status 損失上限選定，再於 frozen holdout 重跑完整 gate；不得用 holdout 調參）。


### 7.35 Phase A 診斷：CTS 訓練資料分佈缺陷與 switch 校準分析（2026-12-23）
- **A1 真實 validation 的 switch 分析（排除 synthetic/template）**：以 `bc_v2_synth_v47.npz` 的 seed52 val split，過濾 `syn_/ho_syn_` 後為 5,460 rows / 320 real replays / 8,543 valid slots / 991 actual switches（synthetic val 2,528 rows 幾乎不換人且模型 0 switch 預測，之前混算的 val 曲線不可用於校準）。實測 baseline（bias 0）：v49 recall .2603/precision .4914/action .5314；v56 .2593/.4895/.5311；v48 .2694/.4855/.5353；v61e2 .2230/.5711/.5344（明顯更保守）。分 rating 後 v49 recall：1500-1599 .2205/.6056、1600-1699 .2645/.4706、>=1700 .1875/.4286、unknown .3293/.4451；v49 real_ots .3469/.3656、real_cts .2390/.5605。
- **A2 frozen holdout_v2 的 switch 上限**：17,838 valid slots / 1,636 actual switches（9.17%），v49 只預測 560 switches（3.1%），recall .184 / precision .5375；v56 相同；v61e2 預測更少（444/2.5%），recall .1638 / precision .6036。global switch bias sweep（僅診斷，非調參）：v49 bias +.05 recall .1925/prec .5155/action .5929；+.10 .2011/.4970/.5921；+.15 .2127/.4895/.5919（action 跌破 .5940）；v61 bias +.30 recall .2194/prec .4965/action .5944 但 tactic/template 仍 fail。**結論：switch 瓶頸不是單純閾值，現有模型排名/分佈不足；bias 校準無法同時維持 action≥.5940 與 protect/status。** 錯誤特徵：TP 的 protect_streak (.21) 與 active_turns/FN 不同、TP n_mv 平均 1.89（多為 choice/locked/少招槽）vs FN 2.73/FP 3.06；HP 差異小；非單一特徵可硬解。
- **A3 根因（重大）：CTS 訓練資料重建含未來資訊且自身招式槽不完整**：`replay_to_sim.build_cts_sets` 對無 showteam 的 replay 以**整場** reveal_events 建構雙方隊伍（招式槽依全場首次使用），再用 `encode(is_ots=0)` 遮罩：對手招式依時間遮罩，但**己方（ally）欄位不遮罩**，且未在整場使用過的招式不存在。實測 v47：
  - real_ots 7,988 rows / 12,699 valid slots：mean legal moves 3.896、10.4% slots <4；real_cts 42,864 rows / 67,156 valid slots：mean **2.527**、**75.4% slots <4**（turn1 CTS mean 3.23、35% <4；turn>=3 mean 2.61、74% <4）；synthetic 25,944 rows：mean 4.0、0% <4。CTS 佔 v47 rows 55,836/76,796（72.7%）；v61 新增 leaky CTS 後達 81,154/106,314（76.3%）。
  - 具體例子：replay 0 turn1 己方 active slot0 只有 `[182,195]`（legal mask bitcount 2）、slot1 只有 `[405]`（bitcount1），但 live CTS 己方應完整 4 招；且 195 等是全場稍後才使用的招式（未來資訊）。此分佈與 **live CTS（己方完整 4 招、對手只揭露至今）** 及 **offline gate CTS（己方完整 cfg、對手全遮罩）** 均不一致；v61 以更多 leaky CTS 資料訓練，導致平均 raw holdout action/target 上升但 switch 更保守、tactic/template/OTS protect 退步（見 §7.32）。
  - **可用的 clean live-like 資料來源**：對 OTS replays 使用 `build_bc_dataset.py --obs-mode both` 會額外產生 CTS 遮罩視圖（己方完整、對手依 RevealTracker 時序遮罩）；3-replay smoke accepted 2/3、26 OTS + 26 CTS rows，turn1 己方 active 4 moves、foe moves 全 0、legal mask 15（無未來洩漏）。現有 real OTS replays：v47 578 replays/7,988 rows；v51/v55 OTS 另有 199/294 replays（2,774/4,188 rows）；`both` 可再生約 2× 真實 OTS rows 的 clean rows，加上既有 clean synthetic 25,944 rows。非 OTS CTS replays 無法還原未使用/未揭露的己方招式，不應直接當 live CTS 訓練（除非重設計 temporal/own-team 補值方案）。
- **A4 v61 退步案例定位**：template action .4795→.4648(e2)：主要是 `parting_shot_foe` .55→.50、`parting_shot_perish_ally` .55→.50、`ally_trigger` .5167→.4833（e0 更差：-.20/-.15）；tactic matrix OTS 20→19 新增 `protect_low_hp` fail（Armarouge 30% HP 選 Trick Room 不選 Protect）；CTS 16→14 新增 `fakeout_vs_armor_tail`（選 Fake Out 被擋）與 `parting_shot_normal_foe`（選 Fake Out+Shadow Ball 不選 Parting Shot），但修好 `parting_shot_blocked_response`。方向與「更多 leaky CTS 資料改變 action 先驗、壓低 Protect/switch/樞紐招」一致。
- **v62a 處置**：v62a（8 epoch schedule on leaky v47 data）kernel 已 COMPLETE，但依 A3 根因不應再由 export/gate 推進；暫存/Kaggle artifact 保留但**作廢不升版**，等新資料/評估方案確認後再決定是否重跑。official 維持 v49a_e2。
- **建議下一步（需使用者同意 protocol 重大變更）**：(1) 建 clean live-aligned 資料管線（OTS replays `--obs-mode both`；排除 leaky no-showteam CTS 或另設 temporal 模式）；(2) 增建 clean CTS holdout（由 frozen OTS holdout 的 OTS replays 產生 `both` CTS 視圖）或修訂 CTS 評估口徑，保留現有 OTS/holdout_v2/primary gate 報告；(3) 重新預註冊 v63 clean-CTS 訓練實驗，再走完整 gate；在此之前不 export v62a、不 live。


### 7.36 Protocol 修訂（使用者同意）＋v63 單軸預註冊：clean live-like CTS 資料（2026-12-23）
- **Protocol 修訂**：依 §7.35，既有 no-showteam CTS 訓練/評估資料含未來資訊與己方招式槽缺失，不代表 live CTS。經使用者同意：(1) 用 OTS replays 經 `build_bc_dataset.py --obs-mode both` 產生 clean live-like CTS rows（己方完整 cfg、對手依 RevealTracker 時序遮罩）；(2) 排除 leaky no-showteam CTS rows；(3) 由 frozen OTS holdout replays 產生 clean CTS holdout。保留既有 OTS/holdout_v2/primary 報告與門檻、tactic matrix/template/rare/audit/switch 專項；另新增 clean CTS holdout 硬指標。
- **新資料**：
  - `bc_v2_clean_cts_holdout_v63_hi_aux_sp.npz`：由 frozen OTS holdout v4 hi（92 replays）+ v5 fresh（19 replays）共 111 OTS replays 以 `--obs-mode both` 產生，取 CTS rows **1,592 rows / 111 replays**，sha `51c01d47…`；與 training replay 交集 0（原 holdouts 已 disjoint）。
  - 低 rating diagnostic `bc_v2_clean_cts_holdout_v63_v3low_aux_sp.npz`（v3 114 OTS replays→1,610 CTS rows，sha `7c738ed8…`）。
  - **clean CTS hi baseline（all rows `--min-rating 0`）**：v49 action .4115 / target .5555 / value .6665 / switch recall .1774 / precision .3561 / protect .2571 / status .2699；v56 action .4119 / target .7204 / value .6665 / switch recall .1774 / precision .3588 / protect .2571 / status .2699；v48 action .4107 / target .6139 / value .6734 / switch recall .2189 / precision .3187；v61 action .4151 / target .7084 / value .6677 / switch recall .1434 / precision .4000 / protect .2622 / status .2808。→ 之前 leaky CTS v4 action .60 是高估；live-like clean CTS 上所有現有模型 action 僅 ~.41、switch precision 僅 .32–.40，證實 §7.35 根因與 live 弱點一致。
  - 訓練資料 `bc_v2_synth_v63_cleancts.npz`：union OTS train replays（v47/v51/v55 共 **1,071 OTS replays / 14,950 OTS rows**，raw 全數找到）以 `--obs-mode both` accepted 1,071 / skipped 0 → **29,900 clean rows（OTS 14,950 / CTS 14,950）**，含 v56 特徵所需 full teams/masks；merge 原 `synth_v47.npz`（25,944 rows, weight 0.35）→ **55,844 rows / 8,021 replays / weight sum 38,788.9 / mode_counts ots 27,922 cts 27,922 / sha256 `cf1b1bdeb7fb9624c3b52747e99d773b890838729b676befed5963e4d5f09a7f`**；與所有 frozen holdouts replay 交集 0。clean real valid slots mean legal moves 3.89（<4 11.0%），與 OTS 一致（非 leaky CTS 的 2.53/75.4%）。
- **v63 唯一軸（資料修正）**：v56a_e2 完整 recipe/架構/超參/init/ref/seed52 split/3 epochs/lr2.5e-5/warmup80/KL.15/ots_repeat2/所有特徵 flags 不變；唯一改 `--data` 為 `bc_v2_synth_v63_cleancts.npz`（移除 leaky CTS、加入 OTS-both clean CTS）。Kaggle `jeeptsai/pokemon-vgc-v63-bc`（data dataset `pokemon-sd-bc-v63-data`、code `v60-code`）；3 epoch-end ckpt 全匯出 `v63a_e0..2.onnx`；須 code-reviewer preflight PASS 後 push。
- **事前 gate（任一 epoch 全過才升版，否則維持 v49a_e2）**：
  1. Primary 不變：4v4 live-aligned vs `v49a_e2` 2×1,024（seeds 4242/9001，bring4/heur preview/tactical 兩側）wr>0.5 & Wilson CI low>0.5，報 OTS/CTS/per-archetype；6v6 diagnostic-only。
  2. 保留既有 guardrails：tactic matrix OTS≥20/CTS≥16；holdout_v2 action≥.5940/target≥.5734/OTS≥.3704/switch recall≥.21 & precision≥.45；CTS v4 action≥.5981/target≥.5846（legacy leaky；仍列報/不退步檢查）；OTS v4 action≥.4057/protect≥.192/status≥.225；OTS v5≥.4397；template action≥.4795/target≥.4011；rare diagnostic 不退步；audit clean。
  3. **新增 clean CTS hi gate**：action ≥ v49 baseline .4115 且 target ≥ best prior v56 .7204（同時 ≥v49 .5555）、value ≥ v49 .6665、protect ≥ v49 .2571、status ≥ v49 .2699；clean CTS switch 專項 recall≥.21 且 precision≥.45（v49 baseline .177/.356，列為必過）。
  4. 3 epoch ckpt 先全跑 guardrails，只有全過 epoch 跑 primary；通過後才 live。若 clean CTS 指標改善但舊 leaky holdout_v2 掉，仍依事前 gate 判 reject 並記錄 trade-off，不改門檻。


### 7.37 v63a clean live-like CTS 資料結果：多項 guardrail 未過，reject（維持 v49a_e2）
- **訓練**：reviewer preflight PASS；Kaggle `jeeptsai/pokemon-vgc-v63-bc` COMPLETE（55,844 rows/8,021 replays；train 50,496 + OTS oversample 13,576 = 64,072 → 501 batches/epoch、total_steps 1,503；val action .403/.406/.406、val ots .412/.410/.411、val cts .394/.402/.401、val sw_rec .087/.104/.113；best_val 3.4142）；ckpt e0/e1/e2、ONNX `v63a_e0..e2.onnx` sha `0c995ac6…`/`545901c6…`/`5b048560…`（3 epoch 全匯出）。註：clean CTS rows 的 `foe_move_label`/`foe_prior` 仍沿用 OTS full-team 標籤（`--prior-features` 未啟用、非輸入洩漏；aux 僅監督用）。
- **Clean CTS hi（新硬指標，v49 baseline action .4115 / target .5555 / value .6665 / swrec .1774 / swpre .3561 / protect .2571 / status .2699）**：e0/e1/e2 action **.4278/.4298/.4325**（+1.6~2.1pp vs v49，改善）、target **.6672/.7009/.7001**（較 v49 +11~14pp，但 **< gate .7204**）、value .6495/.6627/.6508（< gate .6665）、switch recall **.0755/.1019/.1057（<.21 FAIL）**、precision .3636/.4426/.4000（<.45，e1 差 .0074）、protect .2237/.2057/.2031（<.2571 FAIL）、status .2605/.2402/.2465（<.2699 FAIL）。
- **既有 guardrails**：holdout_v2 action **.5917/.5918/.5908（<.5940 FAIL）**、OTS action .4321/.4198/.4074（≥.3704）、target .7182/.7453/.7452、value .7047/.7044/.7018（低於 v49 .7262）、switch recall .1608/.1687/.1718（<.21 FAIL）、precision .5644/.5679/.5521；CTS v4 action e0 .5985、e1 .6006（pass）、e2 .5976（<.5981 fail）、target .7213/.7345/.7337、switch recall .1718/.1788/.1812（<.21 fail）、protect .4563/.4474/.4385（<.5081? guardrail CTS v4 protect 未列但大退）、status .4796/.4596/.4596；OTS v4 action **.4288/.4279/.4260**（≥.4057 pass）、target .6756/.7005/.7057、protect e0 .1918（=pass）、e1 .1824/e2 .1887（<.192 fail）、status .2481/.2404/.2500、switch recall .0726/.0940/.0983（<.21 fail）；OTS v5 action .4472/.4623/.4598（≥.4397 pass）、target .6977/.7267/.7442、switch recall .0645/.129/.129（<.1935 baseline）；tactic matrix OTS **20/27**（pass）、CTS **15/27**（<16 fail）；template action **.4330/.4443/.4568**（<.4795 fail）、target e1/e2 .4284/.4298（≥.4011，e0 .3883 fail）；rare action .4615/.4359/.4359（<.4872 diagnostic）。
- **判定**：依事前 §7.36 gate 多項 fail → **reject v63a、未跑 primary、official 維持 v49a_e2**。正面訊號：clean live-like CTS action/target 與 OTS v4/v5 action/target 改善，証明資料方向有效；但 3 epochs/lr2.5e-5/1503 steps 在較難 clean 資料上**明顯 underfit**（train action .416 vs old v56 .513），且 switch/protect/status/template 大幅退步。下一步單軸應為 **v64a：同一 clean 資料改 v48/v62 長 schedule**（8 epochs、lr4e-5、warmup150、KL.10；其餘 flags 不變），先不換資料/架構；若長 schedule 仍無法達 switch/protect/status 門檻，再考慮 auxiliary/結構修正。v64 需重新預註冊 + reviewer PASS 後上雲，門檻沿用 §7.36 不改。


### 7.38 v64a 單軸預註冊：clean live-like CTS 資料＋延長 optimization schedule（2026-12-23）
- **依據**：v63a（clean data，v56 3-epoch schedule）clean CTS action .4325/target .7001 較 v49 大幅改善但 target/template/switch/protect/status 未過，且 train action .416/val .406 明顯 underfit；v62a 舊資料長 schedule 已 COMPLETE 但基於 leaky data 作廢未 export。v64a 固定 §7.36 clean data，只把 v63a schedule 改為 v48/v62 長 schedule。
- **唯一軸（相對 v63a）**：資料固定 `bc_v2_synth_v63_cleancts.npz`（sha `cf1b1bde…`；1,071 OTS replays both-mode + synth_v47 .35，55,844 rows/8,021 replays）、seed52 split、v41 init/ref（sha asserted）、batch128、dropout .2、wd .03、ots_repeat2、全部 v56 flags 不變；唯一改 `--epochs 8 --lr 4e-5 --warmup-steps 150 --kl-coef 0.10`（原 3/2.5e-5/80/0.15）。Kaggle `jeeptsai/pokemon-vgc-v64-bc`（data `pokemon-sd-bc-v63-data`、code `v60-code`）；8 epoch ckpt 全匯出 `v64a_e0..7.onnx`；需 reviewer PASS 後 push。
- **事前 gate（任一 epoch 全過才升版，否則維持 v49a_e2）**：完全沿用 §7.36（protocol v2 4v4 primary 2×1,024 vs v49a_e2；既有 holdout_v2/CTS v4/OTS v4/v5/tactic/template/rare/audit；新增 clean CTS hi gate action≥.4115、target≥.7204、value≥.6665、protect≥.2571、status≥.2699、switch recall≥.21 & precision≥.45）。8 epoch 先全跑 guardrails，全過 epoch 才跑 primary；全部 fail 即 reject、不改門檻、不 live。
- **待辦/風險**：clean data 50/50 OTS/CTS 更難，長 schedule 可能仍無法同時達 switch/protect/status；若仍 fail，下一步才考慮 aux/結構性修正而非再調 schedule。


### 7.39 v64a clean CTS＋長 schedule 結果：仍多項 guardrail fail，reject（維持 v49a_e2）
- **訓練**：reviewer preflight PASS；Kaggle `jeeptsai/pokemon-vgc-v64-bc` COMPLETE；8 epoch ckpt（steps 501/1002/1503/2004/2505/3006/3507/4008，total_steps 4,008、warmup 150 未 cap）；train action .426→.430、val action .403→.411、val_ots .412→.416、val_cts .394→.406、val sw_rec .087→.146、sw_pre .357（仍低）；best_val 3.3055。ONNX `v64a_e0..e7` sha e0 `f8e19372…`、e1 `179bd3d9…`、e2 `df52b7d8…`、e3 `59003010…`、e4 `7b9438a2…`、e5 `6376aafa…`、e6 `2ffb1294…`、e7 `c0b04789…`。
- **Clean CTS hi（v49 baseline action .4115/tgt .5555/val .6665/sw .1774/.3561/prot .2571/status .2699）**：8 epoch e0–e7 action .4270→**.4377(e3)**（+2.6pp vs v49，全部 >門檻）、target .7039→.7196（最佳 e3/e6/e7 .7196，**差 .0008 未達 .7204**）、value .6482–.6577（全 < .6665 FAIL）、switch recall .0792→.1434（全 << .21 FAIL）、precision .359–.431（全 < .45 FAIL）、protect .195–.221（全 < .2571 FAIL）、status .246–.262（全 < .2699 FAIL）。**八個 epoch clean CTS gate 全部 fail**。
- **最佳進展 epoch e3（長訓練後其他 guardrail 抽樣）**：holdout_v2 action .5871（<.5940 FAIL）、target .7548、value .6893、switch recall .1748 < .21、protect .3292/status .3669（大幅退）；CTS v4 action .5962（<.5981 FAIL）、target .7407、switch .1718、protect/status 大退；OTS v4 action .4359 pass、target .7246、protect .1855 fail、status .2558、sw .1154 fail；OTS v5 action .4623 pass、target .7674、sw .1613 fail；template action **.5125**（≥.4795 pass）target .4542 pass；rare e3 action .4103 fail（diagnostic；dmg target .0556 首次非零但太小）；tactic matrix OTS **18/27** fail、CTS 16/27 pass。
- **判定**：依 §7.36/§7.38 事前 gate reject v64a（clean CTS gate 全 epoch fail；e3 仍 holdout_v2 action<.5940、switch recall<.21、protect/status 退、tactic OTS<20），未跑 primary、official 維持 v49a_e2。**正向**：clean CTS action +2.6pp、template 首次回升過 .4795、OTS v4/v5 action+target 升、target 接近門檻；**仍存在結構瓶頸**：switch recall/precision 長期不足且 clean data/長訓練使 Protect/status 大幅下滑（可能與 clean data 50/50 OTS/CTS + ots_repeat2/輔助 loss 權重有關），不是再調 schedule 或 global threshold 可解。下一步須先診斷 Protect/status/switch 聯合退化（例如 OTS/CTS 資料配比、aux/gate loss 平衡或 switch 結構性輔助頭），再預註冊新實驗；live 保持凍結。


### 7.40 v64 結構診斷：Protect/switch 塌陷與 clean paired-CTS 的資料/監督結構（2026-12-23）
- **v64e3 在 holdout_v2 的預測類別率**：actual Protect 14.15%、status 7.12%、switch 9.17%；v49 預測 Protect 14.39%/status 6.18%/switch 3.14%；v64e3 預測 **Protect 8.85%**/status 5.95%/switch 3.10%，Protect recall .504→.329、switch recall .184→.175，攻擊類別 accuracy 反而升（physical .703→.721、special .669→.709）。→ v64 不是亂掉，而是系統性**低估 Protect/switch**。
- **根因假設（資料結構）**：v63/v64 的 clean real 資料只有 1,071 OTS replays 產生的 29,900 paired rows（OTS/CTS 同 label、同決策重複）；舊 v47 有 3,126 replays/50,852 real rows（real valid slots 79,855），clean real valid slots 47,286（-41% unique decisions 只剩 ~1/3）。paired clean CTS 只是把 OTS 全資訊下的決策標籤複製到對手隱藏視角，並非真實 CTS 玩家行為；且 `ots_repeat 2` 使 real OTS 有效權重 ≈2× clean real CTS，CTS 分支保護/換人監督更稀薄。v61 增加 leaky CTS 真實隱藏資訊標籤雖使 raw action/target 升，但 future leakage 不合法；v63/64 修正洩漏後失去真實 CTS 決策多樣性。
- **結構性修改方向（待實作/驗證）**：
  1. **CTS 資料重建（優先）**：對 3,126 個 no-showteam replays 以 meta team pool / cts_move_prior 依已揭露招式補全己方（與對手 cfg）未揭露招式/道具/特性，建立完整 team cfg 後用 RevealTracker 對對手做時序遮罩，保留真實 CTS 隱藏資訊下的人類動作標籤；新增 `docs`/pipeline flag + 測試（己方 full 4 moves、對手未揭露 0、無未來 ally 洩漏），取代/減少 paired OTS→CTS relabel 並保住 unique decision volume。或至少在 clean dataset 平衡 real OTS/CTS 權重、取消 `ots_repeat2` 對 CTS 的相對稀釋。
  2. **監督結構**：針對 Protect/status/switch 稀疏或低估，考慮 auxiliary move-class（protect/status/switch）heads/loss 或 class-balanced gate，而非只調 schedule/global switch bias；需與 (1) 分軸預註冊。
  3. **驗證**：clean CTS holdout hi + v3low、holdout_v2/holdout_v2 OTS、OTS v4/v5、template/tactic/rare/audit、primary 4v4；Protect 預測率與 recall 必須回到接近人類 prior（~14%），switch recall≥.21/precision≥.45；不得以 leaky future 特徵或 hardcode species/team 取回分數。
- v64a 結果已 reject（§7.39），official 維持 v49a_e2；等結構修改方案預註冊 + reviewer PASS 再上雲。


### 7.41 v65a 單軸預註冊：prior-filled clean live-like CTS 資料（§7.40 結構修改）
- **結構修改已實作**：
  - `data/scripts/replay_to_sim.py`：新增 `_load_cts_prior` / `_cts_prior_fill`，對無 showteam CTS replay 以 `data/static/meta_teams_ots.json` 為 species prior，依已揭露招式/特性/道具挑選最匹配 set，補齊缺少招式至4招與 item/ability/nature（canonical move_id 排序不變）；`build_cts_sets(..., prior_fill=False)` 新增 opt-in；`simulate_replay(..., cts_prior_fill=False)` 傳遞。
  - `data/scripts/build_bc_dataset.py` 新增 `--cts-prior-fill`（collect_episode/build_dataset 傳遞）；`test_replay_to_sim.py` 新增 `CtsPriorFillTest`（21 tests OK），`test_build_bc_dataset.py` 6 tests OK。
  - 3-record CTS smoke：prior-fill 後 ally active full4 moves、legal moves mean 3.876（<4 12.4%）、無未來 ally 洩漏（opponent 由 RevealTracker 時序遮罩）。
  - **新資料 `bc_v2_synth_v65_priorcts.npz`**：union 3,619 真實 train replays（v47/v51/v55；raw 0 missing）`--obs-mode both --cts-prior-fill --infer-stat-points --hp-tolerance 100` → accepted 3,616 / skipped 3（replace_apply rc=-4）、real **64,754 rows（OTS 14,950 / CTS 49,804；replay 3,616）**，CTS valid slots mean **3.893** / <4 10.3%（vs leaky 2.53/75.4%），與 OTS 分佈一致；merge `synth_v47` 0.35 → **90,698 rows / 10,566 replays / weight sum 73,642.9 / mode ots 27,922 cts 62,776 / sha `bffb0a8e9aaf5dff680c24f6ee6ddae01bd615f78639c80fb2b9938fb11c6ef1`**。與 frozen holdouts replay 交集 0（相同 train replay union）。Kaggle data dataset `pokemon-sd-bc-v65-data` 已建立。
- **v65a 唯一軸（相對 v64a）**：recipe/架構/8 epochs/lr4e-5/warmup150/KL.10/init/ref v41/seed52/所有 flags 完全不變，只換 `--data` 為 v65 prior-filled clean CTS（解決 paired-OTS relabel 失去真實 CTS 隱藏資訊行為與 unique decision 量問題）。Kaggle `jeeptsai/pokemon-vgc-v65-bc`（data `pokemon-sd-bc-v65-data`、code `v60-code`）；8 epoch ckpt 匯出 `v65a_e0..7.onnx`；需 code-reviewer preflight PASS 後 push。
- **事前 gate（完全沿用 §7.36/§7.38）**：protocol v2 4v4 primary 2×1,024 vs v49a_e2；既有 holdout_v2/CTS v4/OTS v4/v5/tactic/template/rare/audit + switch 專項；clean CTS hi：action≥.4115、target≥.7204、value≥.6665、protect≥.2571、status≥.2699、switch recall≥.21 & precision≥.45。8 epoch 全跑 guardrails，全過才 primary；fail 即 reject、不 live。特別檢視 Protect 預測率應回近 actual ~14%（v64 8.85% 低估）、CTS mode 不崩塌。


### 7.42 v65a prior-filled clean CTS 結果：clean CTS gate 仍未全過，reject（維持 v49a_e2）
- **訓練/匯出**：reviewer PASS（結構修改 a47038b＋v65 preflight）；Kaggle `pokemon-vgc-v65-bc` COMPLETE（total_steps 5,984、val action .415、val_ots .416、val_cts .415、val sw_rec .116/sw_pre .389、best_val 3.3793）；8 epoch ONNX `v65a_e0..e7`（sha e0 `5f9396fc…`、e1 `ad8c8287…`、e2 `28803932…`、e3 `73d31a5f…`、e4 `b44f9a7d…`、e5 `90cbd9be…`、e6 `d30a28cb…`、e7 `fbecf152…`）。
- **Clean CTS hi（v49 baseline .4115/.5555/.6665/.1774/.3561/.2571/.2699）**：e0–e7 action .4286–.4357（全 pass）；target e2/e3/e4/e5/e6/e7 .7211–.7279（≥.7204 pass；e0 .7144/e1 .7181 fail）；value .6740–.6796（**全 pass** ≥.6665）；switch recall **.1208–.1698（全 < .21 FAIL）**、precision e0 .4571/e1 .5/e2 .4578 pass、e3 .4369/e4+.4111-.4151 fail；protect .1542–.2468（**全 < .2571 FAIL**，最佳 e0 .2468）；status e0 .2886/e6 .273 pass，其餘 fail。→ clean CTS gate 無 epoch 全過，依事前規則 reject、未跑 primary/其他 guardrails 完整表，official 維持 v49a_e2。
- **解讀**：prior-filled clean CTS 成功讓 Value 全 epoch 過門檻、target 6/8 epoch 過、action 全過，且 Protect/status 比 v64 回升（e0 protect .247/status .289、v64 e3 .195/.253）；但 switch recall（最高 e3 .1698）與 protect（最高 e0 .2468）仍未達前置門檻。下一個結構性修改應針對 **switch / Protect 的監督稀疏** 加 auxiliary/class-balanced head/loss（general，不改合法動作、不 hardcode），而非再換資料或調 schedule。

### 7.43 v66a 單軸預註冊：class-balanced protect/status/switch action loss（2026-12-23）
- **依據**：§7.42 v65 prior-filled clean CTS 讓 value 全 epoch 過、target 6/8 epoch 過、action 全過，但 switch recall .121–.170（<.21）與 protect .154–.247（<.2571）仍不足；v64 預測 Protect 8.85% vs actual 14.15%。故直接做結構性監督修正。
- **唯一軸（相對 v65a）**：資料 `bc_v2_synth_v65_priorcts.npz`（sha `bffb0a8e…`）、recipe/8ep/lr4e-5/warmup150/KL.10/init/ref/seed52 全不變；`train_bc.py::compute_loss_and_stats` 新增 opt-in class-balanced action CE flags `--protect-weight 1.5 --status-weight 1.25 --switch-weight 1.2`：由 active mon move IDs（ids）+ moves.csv 動態判定 Protect 家族/status/switch 標籤並乘以權重（不改合法遮罩/模型輸出/目標/aux/gate）。`--protect-weight`/`--status-weight` 已加入 TrainConfig/CLI/meta；需 reviewer PASS 後 push。
- **Gate（沿用 §7.36/§7.41，不改門檻）**：clean CTS hi action≥.4115/target≥.7204/value≥.6665/protect≥.2571/status≥.2699/switch recall≥.21 & precision≥.45；既有 holdout_v2/CTS v4/OTS v4/v5/tactic/template/rare/audit；4v4 primary 2×1,024 vs v49a_e2；8 epoch guardrails 全過才 primary；fail reject、不 live。

### 7.44 v66a class-balanced protect/status/switch action loss 結果：protect/status 通過、switch recall 仍不足 → reject（維持 v49a_e2）
- **訓練/匯出**：reviewer 初次 FAIL（B1 ids `[B,234]` 直接 view crash、B2 `_action_class_kind_table()` 未傳 script dir 導致 Kaggle `moves.csv` 找不到、B3 v66 script EXPECTED_TRAIN_SHA 舊版）→ 修復 `8d78d81`（ids 先切 `[:, :NUM_MONS*OBS_MON_IDS]`、`_action_class_kind_table(dirname(__file__))`、更新 code dataset/EXPECTED_TRAIN_SHA＋parser freshness flags）→ reviewer PASS。Kaggle `pokemon-vgc-v66-bc` COMPLETE（8 epoch/5,984 steps、best_val 3.4028）；8 epoch ONNX `v66a_e0..e7`（e0 sha 見 export log；export COMPLETE）。
- **Clean CTS hi（v49 baseline .4115/.5555/.6665/.1774/.3561/.2571/.2699；門檻 action≥.4115/target≥.7204/value≥.6665/protect≥.2571/status≥.2699/switch recall≥.21 & precision≥.45）**：
  - e0 action .4163 pass / target .7106 fail / value .6759 pass / protect .3625 pass / status .3713 pass / switch recall .1472 FAIL / precision .4756 pass
  - e1 action .4357 pass / target .7189 fail / value .6759 pass / protect .2622 pass / status .2980 pass / switch recall .1509 FAIL / precision .4878 pass
  - e2 action .4341 pass / target .7271 pass / value .6696 pass / protect .2931 pass / status .3214 pass / switch recall .1623 FAIL / precision .4674 pass
  - e3 action .4321 pass / target .7211 pass / value .6803 pass / protect .2982 pass / status .3261 pass / switch recall .1698 FAIL / precision .4054 fail
  - e4 action .4310 / .7249 / .6740 / .3239 / .3510 / recall .1774 FAIL / precision .4087 fail
  - e5 action .4302 / .7256 / .6740 / .3188 / .3432 / recall .1736 FAIL / precision .4000 fail
  - e6 action .4306 / .7241 / .6765 / .3445 / .3588 / recall .1774 FAIL / precision .4052 fail
  - e7 action .4321 / .7279 / .6790 / .3265 / .3463 / recall .1774 FAIL / precision .3950 fail
- **結果**：protect/status 監督成功拉回（e0-e2 甚至超過門檻、e2 全項除 switch recall 外皆過）；value 全 epoch 過、target e2-e7 過、action 全過。但 **switch recall 全部 .1472–.1774 < .21 FAIL**（precision 僅 e0-e2 pass），無 epoch 全過 clean CTS gate → 依 §7.43 事前規則 reject，未跑 primary/完整 guardrails，official 維持 v49a_e2、live 維持凍結。
- **根因（結構）**：v66 的 `switch_weight 1.2` 只加權 10-way action CE；factorized head 的 switch 決策另受 **unweighted gate BCE（gate_weight 0.5，正例僅 ~10%）** 控制，且 `switch_aux` CE 只在真 switch 槽；gate 正負類別不平衡未被修正，模型仍系統性低估換人（e1 預測 switch 82/2520 vs actual 265，precision .488/recall .151）。下一軸（v67）應對 switch gate BCE 做 opt-in class-balanced positive weighting（general，不改合法動作/架構輸出），維持 v66 的 protect/status/switch action weights。

### 7.45 v67a 單軸預註冊：class-balanced factorized switch gate BCE（2026-12-23）
- **依據**：§7.44 v66a clean CTS hi 中 e1/e2 已除 switch recall 外全項過（e2: action .4341/target .7271/value .6696/protect .2931/status .3214/switch precision .4674，但 switch recall .1623 <.21；e1 recall .1509/precision .4878）。根因：v66 `--switch-weight 1.2` 只加權 10-way action CE，factorized head 的 switch gate BCE 仍 unweighted（`gate_weight 0.5`、正例僅 ~10%），模型低估 switch（e1 預測 82 vs actual 265）。
- **唯一軸（相對 v66a）**：資料 `bc_v2_synth_v65_priorcts.npz`（sha `bffb0a8e…`）、recipe/8ep/lr4e-5/warmup150/KL.10/init v41/ref/seed52/架構/所有 v66 flags（含 `--protect-weight 1.5 --status-weight 1.25 --switch-weight 1.2`）完全不變；`training/bc/train_bc.py` 新增 opt-in `--gate-pos-weight`（default 1.0，>0）：當 !=1.0 時只在 factorized `gate` BCE 對正例（`is_switch`）乘上此權重，負例/樣本權重/合法遮罩/模型輸出/其他 loss 項不變；加入 TrainConfig/CLI/meta 並補單元測試（`test_action_class_weights`、`test_gate_pos_weight`，待 reviewer 驗證）。v67 設定 `--gate-pos-weight 2.0`（正例 effective 1.0 vs 負例 0.5，gate_weight 保持 0.5）。`--gate-pos-weight` 已加入 TrainConfig/CLI/meta；需 reviewer PASS 後 push。
- **Gate（沿用 §7.36/§7.41/§7.43，不改門檻）**：clean CTS hi action≥.4115/target≥.7204/value≥.6665/protect≥.2571/status≥.2699/switch recall≥.21 & precision≥.45；既有 holdout_v2/CTS v4/OTS v4/v5/tactic/template/rare/audit；4v4 primary 2×1,024 vs v49a_e2；8 epoch guardrails 全過才 primary；fail reject、不 live。監控重點：switch recall/precision 平衡（避免以大量 FP 換 recall）、protect/status 維持、action/value 不崩。

### 7.46 v67a gate-pos-weight 結果＋switch 診斷：無實質改善，reject（維持 v49a_e2）
- **訓練/匯出**：reviewer preflight PASS（新增 `--gate-pos-weight` 與兩項新測試邏輯核對無阻斷；僅建議 export typo 已修）；Kaggle `pokemon-vgc-v67-bc` COMPLETE（5,984 steps，best_val 3.4849；train/val action .422/.408、val_sw_rec .092→.127、val_sw_pre .392→.369）；新測試 `test_action_class_weights`、`test_gate_pos_weight` 在 Kaggle 先行執行 OK；8 epoch ckpt 上傳 `pokemon-sd-bc-v67-ckpts`、export COMPLETE，ONNX `v67a_e0..e7` sha (`13fc641b…`/`b52bd500…`/`df437b2e…`/`602198c6…`/`a5e50a5d…`/`5a0b249a…`/`c0b85caa…`/`908420ba…`)。
- **Clean CTS hi（v49 baseline .4115/.5555/.6665/.1774/.3561/.2571/.2699；門檻同 §7.36/§7.41/§7.43）**：
  - e0 action .4179 / target .7121 / value .6759 / protect .3625 / status .3697 / swrec .1396 / swpre .4405 (pred 84)
  - e1 .4345 / .7211 / .6740 / .2622 / .2980 / .1509 / .4762 (84)
  - e2 .4337 / .7271 / .6677 / .2982 / .3245 / .1660 / .4681 (94)
  - e3 .4306 / .7219 / .6840 / .2931 / .3214 / .1736 / .4035 (114)
  - e4 .4298 / .7256 / .6721 / .3239 / .3495 / .1774 / .4017 (117)
  - e5 .4317 / .7256 / .6734 / .3213 / .3463 / .1736 / .4107 (112)
  - e6 .4306 / .7241 / .6778 / .3419 / .3588 / .1774 / .3983 (118)
  - e7 .4310 / .7279 / .6784 / .3316 / .3495 / .1774 / .3852 (122)
- **判定**：與 v66a 幾乎相同（pred switch 只多 2–3 個；門檻全 epoch switch recall .1396–.1774 < .21，best e2 其餘全過但 recall .1660 FAIL；precision e3+ 亦 < .45）→ 無 epoch 全過，依事前規則 reject，未跑 primary；official 維持 v49a_e2。
- **switch 診斷（v67a_e2 on clean CTS hi，診斷性 ONNX 分析，非調參）**：
  - 2520 合法槽 / actual switch 265（10.5%）；TP 44 / FP 50 / FN 221，pred 94。
  - 分回合：turn1（404 slots）actual 44 / pred 0 / recall 0；turn2-3 762 slots act115 pred29 rec .139 prec .552；turn4-6 920 act80 pred45 rec .238 prec .422；turn7+ 434 act26 pred20 rec .346 prec .450 → **turn1 零預測**是最大缺口；3 招合法槽（332）switch rate .190、4 招槽（2188）rate .092。
  - switch family 機率校準大致單調但系統性低估：swprob<.05 n727 actual .021；.05-.1 n587 .073；.1-.15 n398 .113；.15-.2 n259 .162；.2-.3 n309 .136；.3-.5 n199 .286；≥.5 n41 .512。
  - 實際 switch 槽的 action margin（max legal switch − max legal move logit）中位數 −1.321（quartiles −2.036/−.532，mean switch prob .233）；非 switch 中位數 −2.138；switch class 在實際 switch 列的 argmax rank：rank0 44 / rank1 23 / rank2 25 / rank3 72 / rank4 101（top1 recall 僅 .166，top3 有 switch class 92/265=.347）。
  - **推論開關/校準無法救**：對所有 switch class 加 margin threshold（等價 switch bias）掃描 th=0 pred94 rec .166 prec .468；th=−0.5 pred216 rec .245 prec .301；無任何門檻同時達 recall≥.21 & precision≥.45 → 必須改善 switch-vs-move 排名，不是調 bias/閾值。
- **根因/下一軸（v68）**：v67 只在 factorized gate BCE 對正例乘 2（effective pos .5→1.0，總 gate 權重仍 .5），梯度訊號太小；v66 action CE 則是 10-way 逐類 CE，對 switch 列只推特定板凳目標、未直接最大化『最佳合法 switch logit > 最佳合法 move logit』的決策 margin。下一軸擬加 opt-in **switch-vs-move decision-margin auxiliary loss**（在最終合法 action logits 上，以 max legal switch logit − max legal move logit 做 softplus/class-balanced 二元 margin BCE；不改合法遮罩/模型輸出/其他 loss；default off），搭配 v66 現有 action class weights，再跑同一 clean CTS hi gate。

### 7.47 v68a 單軸預註冊：switch-vs-move decision-margin auxiliary loss（2026-12-23）
- **依據**：§7.46 v67 診斷顯示 switch 排序瓶頸：v67e2 clean CTS hi recall .166（TP44/FP50/FN221）、turn1 0 預測、margin threshold 無點可同時 recall≥.21 & precision≥.45；v67 gate pos weight 2.0 幾乎無效。根因是現有 10-way action CE 逐類監督特定 switch 板凳目標、factorized gate BCE 權重小，未直接最大化實際 argmax 的「最佳合法 switch logit vs 最佳合法 move logit」gap。
- **唯一軸（相對 v67a）**：資料 `bc_v2_synth_v65_priorcts.npz`（sha `bffb0a8e…`）、recipe/8ep/lr4e-5/warmup150/KL.10/init v41/ref/seed52/架構/所有 v66 flags（`--protect-weight 1.5 --status-weight 1.25 --switch-weight 1.2`）與 v67 `--gate-pos-weight 2.0` 完全不變；`training/bc/train_bc.py::compute_loss_and_stats` 新增 opt-in `switch_margin_weight` / `switch_margin_pos_weight`（CLI `--switch-margin-weight` default 0.0、`--switch-margin-pos-weight` default 1.0，>0 檢查）：在最終合法 action logits 上，`gap = max(legal switch logits) − max(legal move logits)`，對 `is_switch` 做 `softplus(-gap)`、非 switch 做 `softplus(gap)` 的二元 margin BCE（正例乘 pos weight），僅在 move/switch 兩族皆至少一合法選項的 `slot_valid` 槽位加權平均；不改合法遮罩、模型輸出/ONNX 介面、其他 loss 或 target；default 0.0 完全關閉（舊行為位元等價）。新增單元測試 `test_switch_margin_loss`（手算 margin BCE、驗 loss 差與其他 loss 項不變、無合法 switch 槽位排除且無 NaN）。v65/v66/v67 資料/其他 flags 不變，v68 只新增 `--switch-margin-weight 0.5 --switch-margin-pos-weight 1.5`。
- **Gate（沿用 §7.36/§7.41/§7.43/§7.45，不改門檻）**：clean CTS hi action≥.4115/target≥.7204/value≥.6665/protect≥.2571/status≥.2699/switch recall≥.21 & precision≥.45；既有 holdout_v2/CTS v4/OTS v4/v5/tactic/template/rare/audit；4v4 primary 2×1,024 vs v49a_e2；8 epoch guardrails 全過才 primary；fail reject、不 live。監控重點：switch recall/precision 是否同時達標、action/protect/status/template 不退步、turn1 預測覆蓋改善。需 code-reviewer preflight PASS 後 push。

### 7.48 v68a switch-vs-move margin loss 結果：方向正向但 switch recall 仍未達標，reject（維持 v49a_e2）
- **前置修正**：首次 Kaggle v68 在測試階段即失敗（未進訓練）：`test_switch_margin_loss` 期望分母誤用 `sw.sum()` 而非 `sw.expand(2,2).sum()`（少乘每列 2 slot），實際值恰為測試期望一半；修正 test（commit `1e4fb70`，train_bc.py 未變）、更新 script `EXPECTED_TEST_SHA=79d6f7d0…`、重傳 code dataset + reviewer 複核 PASS 後重推 v68 version2。
- **訓練/匯出**：Kaggle `pokemon-vgc-v68-bc` COMPLETE（8 ep / 5,984 steps；`test_switch_margin_loss` 通過；best_val 3.6658 含 margin loss 不可與 v67 比）；8 epoch ckpt 上傳 `pokemon-sd-bc-v68-ckpts` ready，export COMPLETE；ONNX `v68a_e0..e7` sha（前 8 碼）`0c0f75bc`/`9b534371`/`e705e509`/`70324a20`/`a828bcce`/`9f9648e5`/`fdc1de17`/`fe5ed79e`。
- **Clean CTS hi（v49 baseline .4115/.5555/.6665/.1774/.3561/.2571/.2699；門檻同 §7.36/§7.41/§7.43）**：
  - e0 action .4147 / target .7114 / value .6759 / protect .3702 / status .3744 / swrec .1434 / swpre .4318 (pred 88)
  - e1 .4345 / .7204 / .6734 / .2648 / .3011 / .1585 / .5185 (81)
  - e2 .4353 / .7249 / .6683 / .3008 / .3214 / .1698 / .4737 (95)
  - e3 .4341 / .7219 / .6847 / .3059 / .3261 / .1736 / .4340 (106)
  - e4 .4317 / .7256 / .6727 / .3368 / .3573 / .1774 / .4196 (112)
  - e5 .4357 / .7241 / .6727 / .3265 / .3448 / .1774 / .4519 (104)
  - e6 .4317 / .7264 / .6765 / .3445 / .3604 / .1811 / .4364 (110)
  - e7 .4341 / .7286 / .6784 / .3368 / .3541 / .1849 / .4224 (116)
- **判定**：各 epoch action/value/protect/status 多數過、target e1-e7 過；e2 除 switch recall .1698 外全過（precision .4737）；但 **switch recall 最高僅 e7 .1849 < .21**（且 precision .4224 < .45；e6 recall .1811 fail；e0-e5 precision e2 pass 但 recall 更低）→ 無 epoch 全過 clean CTS gate，依事前規則 reject，未跑 primary/其他 guardrails；official 維持 v49a_e2。
- **診斷（v68a_e7 clean CTS hi）**：TP49/FP67/FN216（pred116/actual265）→ 相較 v67e2（TP44/rec .166/top3 .347），margin loss 讓 ranking 改善：recall .166→.1849（+1.9pp）、top3 含 switch class .347→.430（+8.3pp）；但 precision 從 .468→.422（因 recall 更高但 FP 也多）。分回合：turn1 仍 act44/pred0/rec0；turn2-3 rec .183/prec .457；turn4-6 .238/.380；turn7+ .346/.450；margin threshold sweep th0 rec .185/prec .422、th-0.5 rec .275/prec .296、th+0.5 rec .094/prec .510 → 仍無點可同時達 rec≥.21 & prec≥.45。**結論：方向有效但 margin 監督強度不足**（目前 weight .5、pos 1.5），下一步 v69 同軸提高 margin loss 強度（weight .5→1.5、pos 維持 1.5；其餘資料/recipe/flags/gate 全不變），驗證 ranking/recall 能否進一步提升且 precision 不掉破 .45。

### 7.49 v69a 單軸預註冊：提高 switch-vs-move decision-margin loss 強度（2026-12-23）
- **依據**：§7.48 v68e7 顯示 margin loss 確有 ranking 改善（top3 switch .347→.430、switch recall .166→.1849），但強度不足且 precision 掉至 .4224；e2 其餘全過但 recall .1698。
- **唯一軸（相對 v68a）**：資料 `bc_v2_synth_v65_priorcts.npz`（sha `bffb0a8e…`）、v65/v66/v67/v68 recipe、8ep/lr4e-5/warmup150/KL.10/init v41/ref/seed52/架構、所有 flags（含 `--protect-weight 1.5 --status-weight 1.25 --switch-weight 1.2`、`--gate-pos-weight 2.0`、`--switch-margin-pos-weight 1.5`）完全不變；無任何 code/data 變更，唯一改 `--switch-margin-weight 0.5 → 1.5`（Kaggle `pokemon-vgc-v69-bc`，export `v69a_e0..7.onnx`）。驗證假設：較高的 margin loss 權重能否進一步提升 switch-vs-move ranking（recall 往 .21 邁進）且維持 precision≥.45 與其他 guardrails。
- **Gate（沿用 §7.36/§7.41/§7.43/§7.47，不改門檻）**：clean CTS hi action≥.4115/target≥.7204/value≥.6665/protect≥.2571/status≥.2699/switch recall≥.21 & precision≥.45；既有 holdout_v2/CTS v4/OTS v4/v5/tactic/template/rare/audit；4v4 primary 2×1,024 vs v49a_e2；8 epoch guardrails 全過才 primary；fail reject、不 live。需 code-reviewer preflight PASS 後 push。

### 7.50 switch recall 停滯診斷 D1–D3（2026-12-23）
- **依據／範圍**：依 `.opencode/plans/006-switch-recall-diagnostics-and-next-steps.md` Stage 1 執行（本機診斷，不訓練、不改 gate／凍結 holdout、不推送 Kaggle、不改 `sim/`；official 維持 v49a_e2）。診斷輸出暫存於 `%LOCALAPPDATA%\Temp\opencode\switch_diag\`。
- **新工具 `data/scripts/diag_switch_frontier.py`**（＋`test_diag_switch_frontier.py` 7 tests OK）：合法遮罩／標籤建構沿用 `diag_model_errors.py`（含 `_select_by_rating`），ONNX 依 session 輸入名稱餵 `ids/floats/is_ots/move_damage`（若 session 有 `foe_prior` 也餵）；回報 b=0 的 switch recall／precision／TP/FP/FN、分回合（turn 1／2–3／4–6／7+）recall/precision、switch-bias 掃描（class 4–9 加 b∈[−1.0,+2.0] step 0.1）的 recall/precision 曲線、`recall_at_p45`（scan 點中 precision≥.45 的最大 recall；同 recall/precision 取最接近 b=0 者；無合格點輸出 0 並標記 found=false）、switch 族機率（合法 softmax class 4–9 之和）AUC、replay-level bootstrap 95% CI（2000 次、seed 20261223）；無合法 switch 的槽位排除於 switch 指標外；未定義比率輸出 null（JSON `allow_nan=False`）。測試涵蓋手算 recall/precision、AUC（含並列分數與單類未定義）、負 bias 才達 precision≥.45、無 switch 槽排除、無 NaN、多 npz 合併 replay_idx 位移、缺必要欄位報錯。
- **工具驗證**：`diag_model_errors.py --min-rating 0` 在 `bc_v2_clean_cts_holdout_v63_hi_aux_sp.npz`（1,592 rows）重現 v49 switch recall .1774 / precision .3561（TP47/pred132/actual265）、v68e7 .1849 / .4224（TP49/pred116）；action／target／value／protect／status 也與 §7.42/§7.48 一致。新工具 b=0 與其完全一致。ONNX sha256 前 8 碼：v49a_e2 `6e64b191`、v68a_e2 `e705e509`、v68a_e7 `fe5ed79e`。
- **D1 配對 OTS/CTS**（同 111 場 replay、2,520 有效槽、265 個 voluntary switch；OTS＝`bc_v2_ots_holdout_v4_hi_aux_sp.npz`（92 場）＋`bc_v2_ots_holdout_v5_fresh_aux_sp.npz`（19 場）合併；CTS＝`bc_v2_clean_cts_holdout_v63_hi_aux_sp.npz`；配對檢查：replay_ids 集合相同，3,184 個 (replay_id, perspective, turn, slot) 的 action 標籤多重集合完全一致）：
  - 整體（b=0；recall / precision / recall@P≥.45 / AUC / pred / TP）：
    - v49：OTS .1887 / .2294（CI .176–.285）/ n/a / .672 / 218 / 50；CTS .1774 / .3561（CI .268–.450）/ n/a / .699 / 132 / 47
    - v68e2：OTS .1094 / .3152（CI .208–.429）/ n/a / .715 / 92 / 29；CTS .1698 / .4737（CI .370–.581）/ .1698 @b=0 / .749 / 95 / 45
    - v68e7：OTS .1585 / .3360（CI .221–.461）/ n/a / .722 / 125 / 42；CTS .1849 / .4224（CI .330–.516）/ .1698 @b=−.1 / .756 / 116 / 49
    - CTS recall bootstrap CI：v49 [.124–.229]、v68e2 [.118–.222]、v68e7 [.135–.237]。
  - **gap（OTS − CTS recall，b=0）**：v49 +1.2pp、v68e2 −6.1pp、v68e7 −2.6pp（v68 兩 epoch 平均 −4.3pp）→ **對 clean-CTS 模型而言 CTS 遮蔽沒有讓 switch recall 變差，OTS 視角反而更低**（v68 在 OTS 視角動作更保守且 precision 也更低）；且三模型在 OTS 視角的整條 bias 掃描都到不了 precision≥.45（最高 .282／.357／.368，對應 recall .042／.019／.026）。依事前規則 gap < 3pp → 觀測缺口不是 switch recall 卡住的主因。
  - 分回合 recall（OTS／CTS）：v49 t1 .023/.000、t2-3 .209/.174、t4-6 .225/.250、t7+ .269/.269；v68e2 t1 .000/.000、t2-3 .070/.157、t4-6 .200/.225、t7+ .192/.346；v68e7 t1 .023/.000、t2-3 .122/.183、t4-6 .225/.237、t7+ .346/.346。turn 1（44 個 switch）即使在完整資訊（OTS）下 recall 也 ≈0 → 非資訊缺口，是模型對 turn-1 換人的排序能力不足。
  - CTS 門檻掃描補充：v68e7 b=−.3 .1358/.5143、b=−.2 .1623/.5000、b=−.1 .1698/.4500、b=0 .1849/.4224、b=+.1 .1962/.4063、b=+.2 .2075/.3642、b=+.4 .2491/.3173 → 無 recall≥.21 且 precision≥.45 的點；v68e2 b=−.2 .1321/.5072、b=−.1 .1547/.5062、b=0 .1698/.4737、b=+.1 .1774/.4273；v49 sweep 最高 precision .4474 @b=−.7（recall .0642）。
- **D2 門檻統計審計**：
  - 現任 v49a_e2 對 clean CTS hi gate（§7.36，`--min-rating 0`）：action .4115（=門檻 .4115 pass）、target .5555（<.7204 FAIL）、value .6665（pass）、protect .2571（n=389，=門檻 pass）、status .2699（n=641，=門檻 pass）、**switch recall .1774（<.21 FAIL）、precision .3561（<.45 FAIL）**。holdout_v2：action .5940、target .5734、OTS action .3704（n=81）、value .7262、**switch recall .184（<.21 FAIL）**／precision .5375；CTS v4 .5981/.5846（switch .181）；OTS v4 .4057／protect .1918／status .225（switch .188/.227）；OTS v5 .4397（switch .194/.250）。→ switch recall≥.21 在 clean CTS hi 與 holdout_v2 都高於現任模型；precision≥.45 在 clean CTS hi 也高於現任（.3561）。
  - 雜訊：clean CTS hi 265 個 switch（TP 門檻 56/265）；bootstrap CI 寬度約 ±.05。二項檢定（僅 recall 條件）：真值 .21 時觀測過關機率 .503；.22→.657、.23→.785、.24→.879、.25→.939；達 80% 過關需真值 ≈.231。precision 以 ~100–120 個預測計 SE≈.045（v49 CI 上界 .450、v68e7 [.330–.516]）。
  - 組成差異：**clean CTS hi 的 111 場 replay 實際 rating 全在 1200–1427（中位 1246，全 <1500）**——`hi` 只是承自 `ots_holdout_v4_hi` 的 ≥1200（原 WORKLOG 亦記 1200-1299 81／1300-1329 6／≥1330 5／≥1500 0）；switch rate 10.52%（t1 44、t2-3 115、t4-6 80、t7+ 26）。holdout_v2：855 場、rating 中位 1603（<1500 21、1500-1599 385、1600-1699 302、≥1700 138、unknown 9）、17,838 槽／1,636 switch（9.17%）。→ .21/.45 是從 holdout_v2（較高 rating 族群）複製到不同 rating 族群、不同大小（265 vs 1,636 switch）的 clean CTS hi。
  - 訓練資料對照（v65）：有效槽 128,141／voluntary switch 11,771（9.20%）；合成 500/13,272（.0377，全在 t1）、OTS replay 2,456/23,643（.1039）、prior-filled real CTS 5,861/54,311（.1079）→ 基礎比例與 holdout 一致，非比例偏差。
- **D3 診斷性 4v4（不具升版效力；執行前已以 `worklog_prepend.py` 事前預告）**：
  - v68a_e2 vs v49a_e2，protocol v2 固定 manifests（seeds 4242/9001、每 seed 1,024 場、`--bring4 --cand-preview heur --base-preview heur --teams 32 --opponents 2 --seeds 4 --modes ots,cts`，`eval_cross_team.py`＋`summarize_cross_team.py` 參數一致）。
  - 結果：seed 4242 534-490（.5215，CI .4909–.5519；OTS .4961／CTS .5469）；seed 9001 538-486（.5254，CI .4948–.5558；OTS .5293／CTS .5215）；**合併 1072-976-0 = .5234，Wilson CI .5018–.5450（wr>.5 且 CI 低界>.5 → 正面）**；OTS 525-499（.5127，CI .4821–.5431）、CTS 547-477（.5342，CI .5036–.5645）。per-archetype（OTS／CTS）：balance .5576/.5806、sand .531/.609、snow .516/.516、rain .396/.604、sun .313/.500、trick_room .433/.370。audit：step_fail 0／step_retry 0、friendly_fire_dmg 8、候選決策 switch 210／move 27,488／protect 4,953。
  - tactic matrix v68a_e2：OTS 16/27、CTS 15/27（未過既有 guardrail ≥20/≥16）。
  - 判定：D3 正面 → switch 專項門檻擋住的候選（v68a_e2）在 primary 4v4 上顯著勝過現任。此為診斷紀錄，**不升版、不 live、official 維持 v49a_e2**。
- **判讀（Stage 2 待使用者確認）**：D1 gap < 3pp → 觀測缺口不是主因，訓練端下一軸建議 (c) 擴大 prior-filled 真實 CTS 資料；D3 正面 → 優先起草 protocol v3（switch 專項改為相對現任不退步＋由 primary 裁決、往前適用、不追溯 v66–v69）；v69 是否推送待使用者決定。全程未訓練、未改 gate／holdout。

### 7.51 Protocol v3 提案（switch 專項；待使用者同意，尚未實施）（2026-12-23）
- **依據（§7.50）**：(1) 現任 official `v49a_e2` 本身在 clean CTS hi 過不了 target≥.7204、switch recall≥.21、precision≥.45（.5555／.1774／.3561），在 holdout_v2 也過不了 switch recall≥.21（.184）→ switch 專項不是「不得退步」而是連現任都到不了的絕對改善門檻；(2) clean CTS hi 只有 265 個 voluntary switch（recall bootstrap CI 約 ±.05）：真值 recall=.21 的觀測過關率僅 .503，達 80% 過關需真值 ≈.231；precision 以 ~100–120 個預測計 SE ≈ .045；(3) clean CTS hi 的 111 場實際 rating 全在 1200–1427（中位 1246），與 holdout_v2（中位 1603、1,636 switch）不是同一難度族群，.21/.45 是由 holdout_v2 原樣複製；(4) D1：即使是 OTS 完整資訊視角，switch recall 也只有 .16–.19，且整條 bias 掃描到不了 precision≥.45、turn 1 recall 兩視角皆 ≈0 → top-1 argmax recall 指標已貼近模型行為可達上限；(5) D3 診斷性 4v4：`v68a_e2` vs `v49a_e2` 合併 1072-976-0 = .5234（CI .5018–.5450）顯著勝出，卻被 switch 專項（及 tactic matrix 16/15）擋在 primary 之前。
- **提案（只改 switch 專項，其餘 guardrail、primary 4v4、official 不變）**：
  1. **相對現任非退步**：新候選在 clean CTS hi 的 switch recall 與 precision 點估計皆 ≥ 現任 official 同 holdout 值（以目前 official v49a_e2 計：recall ≥ .1774、precision ≥ .3561），取代絕對門檻 .21/.45；舊門檻仍並列報告。
  2. **過度換人防護**：候選在 clean CTS hi 的預測 switch 率 ≤ 1.5 × 人類實際 switch 率（目前 10.52% → 上限 15.8%）；precision < 現任即 fail。
  3. **必報但不阻擋的診斷**（`data/scripts/diag_switch_frontier.py`）：`recall_at_p45`、switch 族機率 AUC、分回合 recall、replay-level bootstrap CI、預測 switch 率；另在凍結的 real-CTS 診斷 holdout（`bc_v2_real_cts_holdout_v70_hi.npz`，manifest `data/datasets/holdout_manifests/real_cts_hi_v70.json`；290 場／4,054 rows／6,208 有效槽／550 個 voluntary switch；1500+ rating、no-showteam 真 CTS＋prior-fill）回報同一組指標，但暫不列為阻擋門檻。
  4. **適用範圍**：只適用 v3 公告後才訓練的候選（v70 起）；v66–v69 不追溯重判；不因 v3 自動升版任何既有候選。
  5. **primary 與其他 guardrail 完全不變**：protocol v2 4v4 2×1,024 vs official、wr>0.5 且 Wilson CI 低界>0.5；tactic matrix OTS≥20／CTS≥16；holdout_v2/CTS v4/OTS v4/v5/template/rare/audit 原門檻。
- **需使用者決定**：是否採納 v3；非退步基準是否固定 `v49a_e2` 或改為「現任 official」動態基準；過度換人防護倍率（草案 1.5×）；real-CTS 診斷 holdout 是否維持僅診斷（草案：是）。未經同意前不改變任何 gate。

### 7.52 v69a 結果：margin loss 強度 0.5→1.5 未移動 frontier，reject（維持 v49a_e2；loss 權重軸結案）（2026-12-23）
- **訓練狀態**：`jeeptsai/pokemon-vgc-v69-bc` 在本段開始前已以正確 recipe 跑完（log 確認 data sha `bffb0a8e…`、train_bc sha `1cd5d8a9…`、test sha `79d6f7d0…`、args 含 `--switch-margin-weight 1.5 --switch-margin-pos-weight 1.5`、5,984 steps、best_val 4.0264、18 tests OK、8 個 epoch-end ckpt）；依 code-reviewer M1 未重推訓練。reviewer preflight PASS（訓練腳本與匯出腳本與預註冊 §7.49 逐項一致；M2：先建 ckpts dataset）。
- **匯出**：由 kernel output 下載 8 個 `ckpt_epoch*_end_step*.pt`（各 12,467,417 B，與 log 尺寸一致）→ 上傳 `jeeptsai/pokemon-sd-bc-v69-ckpts`（ready，8 檔）→ 推 `jeeptsai/pokemon-vgc-v69-export` v1（COMPLETE）→ 下載 `v69a_e0..e7.onnx`（各 4,556,912 B；sha256 前 8 碼 e0 `15eee67e`、e1 `c5638683`、e2 `ac9e4240`、e3 `2fc6cb4c`、e4 `c9636605`、e5 `1fa194eb`、e6 `46309d2b`、e7 `218d5353`）。
- **Clean CTS hi（v49 baseline .4115/.5555/.6665/.1774/.3561/.2571/.2699；門檻 action≥.4115/target≥.7204/value≥.6665/protect≥.2571/status≥.2699/switch recall≥.21 & precision≥.45）**：
  - e0 action .4095 / target .7091 / value .6734 / protect .3753 / status .3775 / swrec .1396 / swpre .4302 (pred 86)
  - e1 .4286 / .7181 / .6771 / .2674 / .2902 / .1472 / .4756 (82)
  - e2 .4302 / .7264 / .6696 / .3033 / .3183 / .1660 / .4681 (94)
  - e3 .4329 / .7226 / .6803 / .3059 / .3198 / .1660 / .4314 (102)
  - e4 .4294 / .7256 / .6696 / .3445 / .3573 / .1849 / .4224 (116)
  - e5 .4310 / .7279 / .6759 / .3368 / .3448 / .1736 / .4554 (101)
  - e6 .4313 / .7271 / .6753 / .3470 / .3573 / .1849 / .4623 (106)
  - e7 .4310 / .7286 / .6784 / .3342 / .3479 / .1887 / .4464 (112)
  - **判定**：無 epoch 全過（e0 action .4095<.4115、e1 target .7181<.7204；e6 除 switch recall .1849 外全過；e7 除 recall .1887 與 precision .4464 差 .0036 外全過）→ 依 §7.49 事前規則 reject，未跑 primary/其他 guardrails；official 維持 v49a_e2。
- **同 epoch 對 v68 與 frontier**（`diag_switch_frontier.py`，clean CTS hi，bootstrap 2000）：recall（v68→v69）：e2 .1698→.1660、e6 .1811→.1849、e7 .1849→.1887（八個 epoch 平均 Δ≈−0.2pp，在噪聲內）；`recall@P≥.45`（v68→v69）：e2 .1698→.1660、e6 .1698→.1849、e7 .1698→.1623；AUC e2 .749→.756、e6 .756→.765、e7 .756→.765；precision e6 .4364→.4623、e7 .4224→.4464。最佳 joint 為 v69e6：recall .1849［CI .132–.241］／precision .4623［.366–.552］／recall@P≥.45 .1849；v69e6 掃描：b=−.1 .1623/.4778、b=0 .1849/.4623、b=+.1 .1925/.4215、b=+.2 .2189/.4056（仍無 recall≥.21 且 precision≥.45 的點）；turn1 recall e6/e7 .023（1/44）。
- **結論**：margin loss 強度 ×3 只讓 precision 略升、recall 在噪聲內，未移動 frontier；**loss 權重軸（v57/v60/v66/v67/v68/v69）正式結案**，不再開同軸實驗。依 §7.50/D1 判讀，下一訓練軸為 (c) 擴增 prior-filled 真實 CTS 資料（v70 預註冊見下節）。

### 7.53 v70a 單軸預註冊：擴增 prior-filled 真實 CTS 資料（Stage 3-B；待 reviewer PASS 與使用者同意後推送）（2026-12-23）
- **依據**：§7.50 D1 gap < 3pp（遮蔽非主因）→ 訓練端下一軸 (c)；§7.52 v69a 結案，base recipe 採 v69a（最佳 joint e6 recall .1849／precision .4623／recall@P≥.45 .1849）。
- **B1 先凍結診斷用 real-CTS holdout（不進 gate）**：自「從未出現在任何 `data/datasets/*.npz`」的 no-showteam、rating≥1500、status=downloaded、有 raw chunk 的 replay（1,057 場：≥1700 183／1600–1699 536／1500–1599 338）按 rating 分層各抽 100 場（sorted replay_id、`random.Random(20261223+bucket_idx).sample`）→ 300 場；抽出 raw（`extract_replays_by_ids.py` 300/300）→ `build_bc_dataset --obs-mode cts --cts-prior-fill --infer-stat-points --hp-tolerance 100` accepted 290／skipped 10（3 incomplete leads、7 replace_apply rc=-4；10 場亦自訓練池排除）→ **`data/datasets/bc_v2_real_cts_holdout_v70_hi.npz`**：4,054 rows／290 replays／6,208 有效槽／550 voluntary switch（8.86%）／sha256 `29fb5b0679488f98f607cc7850524cc097477cb8b1998adb39d2971398b95cd7`。manifest（replay_ids 全 300＋rules＋sha）版本控於 `docs/holdout_manifests/real_cts_hi_v70.json`（另存 `data/datasets/holdout_manifests/real_cts_hi_v70.json`）。診斷 baseline（`diag_switch_frontier.py`，bias 0，bootstrap 2000）：v49 recall .115［.089–.143］／precision .236／AUC .675；v68e2 .060／.258／.737；v68e7 .089／.277／.741；三者整條 bias 掃描皆無 precision≥.45 的點；turn1 recall v49 .040／v68e2 .000／v68e7 .020（100 個 turn1 switch）。
- **B2 訓練資料 `bc_v2_synth_v70_priorcts.npz`**：訓練池＝v65 的 3,616 場 ∪ 2,528 場 free no-showteam rating≥1500 replay（free pool 2,828 − manifest 300；其中 1,771 場曾用於已作廢的 v61 leaky 資料、757 場從未進任何 npz）＝6,144 場（raw 6,144/6,144 found）→ `build_bc_dataset --obs-mode both --cts-prior-fill --infer-stat-points --hp-tolerance 100` accepted 6,128／skipped 16（samples 100,278＝OTS 14,950＋CTS 85,328、turns 42,713/42,762、reveal conflicts 2）→ 併 `synth_v47.npz`（25,944 rows）`--synth-scale 0.35` → **126,222 rows／13,078 replays（real 6,128＋synth 6,950）／mode cts 98,300 ots 27,922／weight sum 109,166.9／sha256 `09064a3af21dfc44107100742cef67253136dbea4c4af71c700e0ec35c2506a5`**。與既有 9 個 holdout npz 及新 manifest 300 ids 交集皆為 0。來源 switch rate：real-CTS prior-fill 10,733/109,325（.0982）、OTS replay 2,456/23,643（.1039）、synth 500/13,272（.0377）。Caveat：prior-fill CTS 合法招式數 mean 3.664／<4 15.2%（v65 3.893／10.3%）——新抓 replay 的 prior 覆蓋較低，列為監控項（若 v70 action/目標退步需先查此分佈）。
- **唯一軸（相對 v69a）**：唯一改 `--data`（v65→v70 npz）；v69a 架構/recipe/flags/8ep/lr4e-5/warmup150/KL.10/init+ref v41/seed52/ots_repeat2 全不變（含 `--protect-weight 1.5 --status-weight 1.25 --switch-weight 1.2 --gate-pos-weight 2.0 --switch-margin-weight 1.5 --switch-margin-pos-weight 1.5`）。Kaggle：data dataset `jeeptsai/pokemon-sd-bc-v70-data`（ready，npz sha 同上）、code `pokemon-sd-bc-v60-code`（train_bc `1cd5d8a9…`／test `79d6f7d0…`）、kernel `jeeptsai/pokemon-vgc-v70-bc`（scripts 已備）；export kernel `jeeptsai/pokemon-vgc-v70-export`（`v70a_e0..7.onnx`）。**待 code-reviewer preflight PASS 與使用者同意後才 push 訓練 kernel**。
- **Gate（完全沿用 §7.47，不改門檻）**：clean CTS hi action≥.4115/target≥.7204/value≥.6665/protect≥.2571/status≥.2699/switch recall≥.21 & precision≥.45；既有 holdout_v2/CTS v4/OTS v4/v5/tactic/template/rare/audit；4v4 primary 2×1,024 vs `v49a_e2`；8 epoch guardrails 全過才 primary；fail reject、不 live。另必報（不擋）：`diag_switch_frontier.py` 分回合／recall@P≥.45／AUC／CI、以及新 real-CTS holdout 診斷。protocol v3（§7.51）尚未獲同意、本實驗仍走 v2 門檻。


- **更正／補充（reviewer N1，2026-12-23）**：先前記錄的「prior-fill CTS 合法招式數 mean 3.664／不足 4 招 15.2%（v65 3.893／10.3%）」用了不同分母。以相同定義重算：只算有效槽 v65 3.893／10.3%、v70 3.898／9.9%；算全部槽位 v65 3.690／15.2%、v70 3.671／15.3%——prior-fill 品質與 v65 相當。
- **更正／補充（reviewer N2，2026-12-23）**：v70 訓練池跳過的 16 場中，15 場在 turn 1 即有完整動作，1 場（`gen9championsvgc2026regmd-2732169697`）沒有任何動作；16 場皆已排除於訓練資料與 holdout 之外。
### 7.54 Protocol v3 採納（2026-12-23，使用者同意）

- **狀態**：使用者已決定採納 protocol v3（參數用 §7.51 草案預設值）；§7.51 原始提案內容不改，本節為正式生效條文。
- **1. switch 專項改為相對現任 official 不退步**（兩個 holdout 同時適用）：
  - clean CTS hi：switch recall 與 precision 都不低於現任 official 同 holdout 值（目前 v49a_e2：recall .1774、precision .3561）。
  - holdout_v2：switch recall 與 precision 都不低於現任 official 同 holdout 值（目前 v49a_e2：recall .184、precision .5375）。
  - 基準是「現任 official」；升版後以新的 official 重新量測基準值。
- **2. 過度換人防護**：候選在該 holdout 的預測換人率不得超過人類實際換人率的 1.5 倍。
  - clean CTS hi：人類 10.52%（265／2,520），上限 15.8%。
  - holdout_v2：人類 9.17%（1,636／17,838），上限 13.8%。
- **3.** 舊門檻 recall≥.21、precision≥.45 仍須回報，但不再阻擋。
- **4. 必報診斷（不阻擋）**：
  - 以 `data/scripts/diag_switch_frontier.py` 回報 recall@P≥.45、AUC、分回合 recall、bootstrap CI。
  - 在 `data/datasets/bc_v2_real_cts_holdout_v70_hi.npz` 回報同一組指標（僅供診斷）。
- **5. 適用範圍**：只適用 v3 公告後才訓練的候選（v70b 起）。不追溯 v66–v69，也不因此自動升版任何既有候選。
- **6. 其他一切不變**：tactic matrix OTS≥20／CTS≥16、holdout_v2、CTS v4、OTS v4、OTS v5、template、rare、audit 等防護項目維持原門檻；primary 4v4 維持 2×1,024 場對現任 official，勝率大於 .5 且 Wilson CI 下界大於 .5。


### 7.55 v70b 單軸預註冊（合成權重 0.68；protocol v3 首個候選）（2026-12-23）

- **實驗目的**：在合成有效佔比維持約 15%（拉回 v49 時期水準）的前提下，把真實 CTS 決策量增加約 1.7 倍，檢驗 tactic matrix 能否回到門檻，同時保住其他指標（稀釋假說）。
- **相對 v69a 的唯一改動**：只有訓練資料，從 v65 npz 換成 v70b npz（`--data`）。v70b 組成：v65 的 3,616 場真實 replay，加上 2,512 場新的 no-showteam replay（rating≥1500；free pool 2,528 場扣除 manifest 300 後入池，其中 16 場 build skip），以 `--obs-mode both --cts-prior-fill` 產生 100,278 rows（OTS 14,950＋CTS 85,328）為真實部分；再併 `synth_v47.npz`（25,944 rows）`--synth-scale 0.68`。
- **資料驗證**：`data/datasets/bc_v2_synth_v70b_priorcts.npz`：126,222 rows／13,078 replays（real 6,128＋synth 6,950）／mode cts 98,300、ots 27,922／sample_weight 總和 **117,547.96**（真實 100,278.0，每列 1.0；合成 25,397.0×0.68＝17,269.96）／**合成有效佔比 14.69%**／sha256 `d93249c862a57cf700818fe4545cfe5ebf7c7d42b6e07a39acad7f6a30f718fa`。註：§7.55 草案原估權重總和約 117,728／佔比約 15.0%，是以「合成每列權重 1」估算（25,944×0.68＝17,642）；實際 `synth_v47.npz` 內含混合 sample_weight（0.3/0.5/0.6/1.0/1.2/1.5，總和 25,397.0），故實際 17,269.96／14.69%（對照 v70 0.35 實際為 8.14%）。與 `holdout`/`fresh`/`v3low`/`cts_v4`/`template` 等 9 個既有 npz 及 `docs/holdout_manifests/real_cts_hi_v70.json` 300 ids 的 replay_id 交集全為 0。
- **訓練參數**：沿用 v69a 全部 flags／recipe／架構／init+ref v41／seed52／8 epoch（`--lr 4e-5 --warmup-steps 150 --kl-coef 0.10 --protect-weight 1.5 --status-weight 1.25 --switch-weight 1.2 --gate-pos-weight 2.0 --switch-margin-weight 1.5 --switch-margin-pos-weight 1.5 --batch-size 128 --ots-repeat 2` 等）；每 epoch 998 batch，共 7,984 步。code `pokemon-sd-bc-v60-code`（train_bc `1cd5d8a9…`／test `79d6f7d0…`）；data `jeeptsai/pokemon-sd-bc-v70b-data`（ready）；訓練 kernel `jeeptsai/pokemon-vgc-v70b-bc`、匯出 kernel `jeeptsai/pokemon-vgc-v70b-export`（scripts 已備，待 code-reviewer PASS）。
- **Gate（protocol v3 首次適用）**：
  - tactic matrix：OTS≥20 且 CTS≥16（先檢查，為此路線主精神關卡）。
  - switch 專項依 §7.54 v3：clean CTS hi 與 holdout_v2 的 recall 與 precision 皆不低於現任 official `v49a_e2`（clean CTS hi .1774／.3561；holdout_v2 .184／.5375），且預測換人率 ≤ 1.5× 人類實際（clean CTS hi 15.8%；holdout_v2 13.8%）；舊門檻 .21／.45 仍回報但不阻擋。
  - 其他防護項目維持原門檻（holdout_v2、CTS v4、OTS v4、OTS v5、template、rare、audit 等）；8 個 epoch 全數評估，全過者才跑 primary 4v4（2×1,024，seeds 4242/9001，勝率>.5 且 Wilson CI 下界>.5）；任一項未過即 reject、不 live。
- **必須回報**：`diag_switch_frontier.py` 結果（clean CTS hi 與 real-CTS 診斷 holdout）、`bc_v2_real_cts_holdout_v70_hi.npz` 診斷指標、OTS 相關指標（OTS v4、OTS v5 的 action 與 target，以及 holdout_v2 的 OTS action），確認 CTS 比例提高未稀釋 OTS。
- **Commit**：`b1d8f0f`

### 7.56 v70b 結果：合成權重 0.68（有效佔比 14.69%）→ tactic matrix OTS 16–18/27 未過、holdout_v2 switch precision 全 < .5375；reject（維持 v49a_e2；BC 資料/loss 軸結案，轉淺層搜尋）（2026-12-23）

- **範圍**：依 `.opencode/plans/007-protocol-v3-v70b-then-shallow-search.md` 步驟 2–4；protocol v3（§7.54）首個候選；本機評估、不改 `sim/`、不 live、official 維持 `v49a_e2`。資料與預註冊見 §7.55；更正見 §7.53 N1/N2。
- **reviewer preflight**：PASS（無阻斷；N1 zip 下載端點 404 但單檔 sha 正確、N2 WORKLOG hash 已回填、N3 權重估算註記、N4 訓練完成後才建 ckpts dataset 再推 export、N5 N1/N2 統計無法從 npz 重算）。
- **訓練／匯出**：`jeeptsai/pokemon-vgc-v70b-bc` v1 COMPLETE（log 確認 data sha `d93249c8…`、train_bc sha `1cd5d8a9…`、test sha `79d6f7d0…`、18 tests OK、samples 126,222 → train 127,702／val 12,162、8 epochs `7,984` steps）；val action .426（ots .426／cts .426）、val sw_rec .111／sw_pre .404、best_val 3.9362（e7；loss 含加權項不可與 v69a 直接比）。8 個 epoch-end ckpt（各 12,474,969 B）→ `jeeptsai/pokemon-sd-bc-v70b-ckpts` ready → export kernel v1 COMPLETE → 8 個 ONNX（各 4,556,912 B）sha256 前 8 碼：e0 `15da8743`、e1 `62e2d85a`、e2 `2a8cce73`、e3 `1174e9a2`、e4 `694c3d1d`、e5 `a2f14ff1`、e6 `0f803867`、e7 `c39f4074`。
- **Tactic matrix（判定順序第 1 項）**：
  | epoch | e0 | e1 | e2 | e3 | e4 | e5 | e6 | e7 | 門檻 |
  |---|---|---|---|---|---|---|---|---|---|
  | OTS | 18/27 | 16/27 | 17/27 | 17/27 | 17/27 | 17/27 | 17/27 | 17/27 | ≥20 |
  | CTS | 15/27 | 15/27 | 17/27 | 18/27 | 16/27 | 15/27 | 14/27 | 15/27 | ≥16 |
  - **所有 epoch 的 OTS 皆 <20**（最高 e0 18）；CTS 僅 e2/e3/e4 達 ≥16（最高 e3 18）。第 1 項即全 epoch fail。
- **Clean CTS hi（`--min-rating 0`；1,592 rows／2,520 valid slots／265 voluntary switch；v49 baseline action .4115／target .5555／value .6665／protect .2571／status .2699／sw recall .1774／precision .3561）**：
  | epoch | action | target | value | protect | status | sw rec | sw prec | pred rate（pred/2520） |
  |---|---|---|---|---|---|---|---|---|
  | e0 | .4286 | .7054 | .6778 | .2674 | .2964 | .0679 | .4737 | 1.51%（38） |
  | e1 | .4266 | .7204* | .6790 | .3085 | .3167 | .1132 | .5172 | 2.30%（58） |
  | e2 | .4258 | .7256 | .6759 | .3213 | .3401 | .1623 | .4300 | 3.97%（100） |
  | e3 | .4341 | .7271 | .6796 | .3033 | .3245 | .1547 | .4824 | 3.37%（85） |
  | e4 | .4317 | .7279 | .6815 | .3111 | .3354 | .1887 | .4808 | 4.13%（104） |
  | e5 | .4302 | .7256 | .6765 | .3419 | .3541 | .1660 | .4490 | 3.89%（98） |
  | e6 | .4290 | .7264 | .6796 | .3239 | .3401 | .1887 | .4717 | 4.21%（106） |
  | e7 | .4313 | .7249 | .6822 | .3162 | .3276 | .1887 | .4717 | 4.21%（106） |
  - `*` e1 target 精確 .720390 < .7204（差 .00001，邊緣未達門檻）；e0 target .7054 fail；e2–e7 pass。action/value/protect/status 全 epoch 達標。
  - **v3 switch 專項**（非退步 v49 .1774／.3561；預測換人率 ≤15.8%）：e4/e6/e7 pass（recall .1887 ≥ .1774、precision .4717–.4808 ≥ .3561、rate 4.1–4.2% ≤15.8%）；e0/e1/e2/e3/e5 fail recall（.0679–.1660 < .1774）；precision 全 epoch ≥ .4300 pass；換人率全部遠低於 15.8%。舊門檻 recall≥.21／precision≥.45 僅回報（無 epoch recall≥.21）。
- **Holdout_v2（預設 rating 門檻：ots≥1200／cts≥1500；11,524 rows／17,838 slots／1,636 switch＝9.17%；v49 baseline action .5940／target .5734／OTS action .3704／sw recall .184／precision .5375）**：
  | epoch | action | target | OTS action | sw rec | sw prec | pred rate（pred/17838） |
  |---|---|---|---|---|---|---|
  | e0 | .5974 | .7553 | .4074 | .1565 | .6755 | 2.12%（379） |
  | e1 | .5983 | .7573 | .4198 | .1711 | .5882 | 2.67%（476） |
  | e2 | .5956 | .7565 | .3951 | .2139 | .5014 | 3.91%（698） |
  | e3 | .5976 | .7596 | .3827 | .2029 | .5171 | 3.60%（642） |
  | e4 | .5965 | .7592 | .3827 | .2225 | .4771 | 4.28%（763） |
  | e5 | .5963 | .7589 | .3704 | .2109 | .4957 | 3.90%（696） |
  | e6 | .5968 | .7601 | .3704 | .2213 | .4892 | 4.15%（740） |
  | e7 | .5972 | .7600 | .4074 | .2170 | .4890 | 4.07%（726） |
  - action/target/OTS action 全 epoch 達標（OTS e5/e6 等於 v49 精確 .370370，非退步）。**v3 switch 全 epoch fail**：e0/e1 recall .1565/.1711 < .184（precision 高但漏太多）；e2–e7 recall .2029–.2225 達標（≥.184）但 precision .4771–.5171 < .5375；換人率 2.1–4.3% 遠低於上限 13.8%（過度換人防護全 pass，問題是保守且精準度不足）。
- **其他防護項目（全 epoch）**：
  - CTS v4（3,122 rows／4,757 slots）：action .6056–.6107 ≥ .5981、target .7429–.7499 ≥ .5846 → 全過（v49 .5981／.5846）。
  - OTS v4（1,332 rows／2,122 slots）：action .4095–.4237 ≥ .4057、protect .2956–.3585 ≥ .192、status .3096–.3635 ≥ .225 → 全過（v49 .4057／.1918／.225；protect/status 顯著高於 v49）。
  - OTS v5 fresh（260 rows／398 slots）：action .4397（e0 等於 v49 精確 .439698）–.4598 ≥ .4397 → 全過。
  - Template holdout（1,062 rows；`eval_synthetic_templates.py`）：action .5080–.5909 ≥ .4795、target .4441–.4971 ≥ .4011 → 全過（v49 .4795／.4011）。
  - Rare holdout_v2（39 rare slots／18 damaging／5 mech）：rare_action e0 .5128、e1–e7 .4872 ≥ .4872（v49 .4872）→ 不退步；rare_target 0–.0513、dmg_target 0–.0556（v49 0）、mech_action .6000（v49 .4）、mech_target 0、tactical_target .0256–.0513、tactical_mech .2；屬 diagnostic。
  - Audit/primary：依事前規則 guardrail 已 fail 不跑 primary、不 live；無推論/sim 變更，client_health 無新 live 數據。
- **必報 switch 診斷（`diag_switch_frontier.py`，bootstrap 2000、seed 20261223；不阻擋）**：
  - clean CTS hi（`--min-rating 0`，1,592 rows）：

| label | recall (95% CI) | precision (95% CI) | recall@P>=.45 (95% CI) | AUC | pred/actual |
|---|---|---|---|---|---|
| v49 | 0.177 (0.124-0.229) | 0.356 (0.268-0.450) | n/a (no sweep point with precision>=.45) | 0.699 | 132/265 |
| v70b_e0 | 0.068 (0.035-0.101) | 0.474 (0.293-0.655) | 0.136 @b=0.3 (0.008-0.238) | 0.748 | 38/265 |
| v70b_e1 | 0.113 (0.069-0.158) | 0.517 (0.373-0.652) | 0.140 @b=0.1 (0.065-0.222) | 0.754 | 58/265 |
| v70b_e2 | 0.162 (0.112-0.212) | 0.430 (0.325-0.534) | 0.136 @b=-0.1 (0.042-0.253) | 0.763 | 100/265 |
| v70b_e3 | 0.155 (0.109-0.199) | 0.482 (0.380-0.593) | 0.155 @b=0.0 (0.060-0.270) | 0.766 | 85/265 |
| v70b_e4 | 0.189 (0.135-0.241) | 0.481 (0.385-0.580) | 0.189 @b=0.0 (0.054-0.283) | 0.769 | 104/265 |
| v70b_e5 | 0.166 (0.115-0.216) | 0.449 (0.355-0.549) | 0.196 @b=0.1 (0.060-0.276) | 0.770 | 98/265 |
| v70b_e6 | 0.189 (0.134-0.241) | 0.472 (0.378-0.565) | 0.189 @b=0.0 (0.058-0.289) | 0.771 | 106/265 |
| v70b_e7 | 0.189 (0.137-0.242) | 0.472 (0.379-0.566) | 0.189 @b=0.0 (0.059-0.287) | 0.771 | 106/265 |

| label | turn 1 recall (n) | turn 2-3 recall (n) | turn 4-6 recall (n) | turn 7+ recall (n) |
|---|---|---|---|---|
| v49 | 0.000 (44) | 0.174 (115) | 0.250 (80) | 0.269 (26) |
| v70b_e0 | 0.000 (44) | 0.052 (115) | 0.113 (80) | 0.115 (26) |
| v70b_e1 | 0.000 (44) | 0.104 (115) | 0.150 (80) | 0.231 (26) |
| v70b_e2 | 0.000 (44) | 0.148 (115) | 0.237 (80) | 0.269 (26) |
| v70b_e3 | 0.000 (44) | 0.157 (115) | 0.212 (80) | 0.231 (26) |
| v70b_e4 | 0.000 (44) | 0.183 (115) | 0.250 (80) | 0.346 (26) |
| v70b_e5 | 0.000 (44) | 0.174 (115) | 0.212 (80) | 0.269 (26) |
| v70b_e6 | 0.000 (44) | 0.191 (115) | 0.250 (80) | 0.308 (26) |
| v70b_e7 | 0.000 (44) | 0.191 (115) | 0.237 (80) | 0.346 (26) |

  - real-CTS 診斷 holdout `bc_v2_real_cts_holdout_v70_hi.npz`（`--min-rating 0`；4,054 rows／6,208 slots／550 switch）：

| label | recall (95% CI) | precision (95% CI) | recall@P>=.45 (95% CI) | AUC | pred/actual |
|---|---|---|---|---|---|
| v49 | 0.115 (0.089-0.143) | 0.236 (0.183-0.293) | n/a (no sweep point with precision>=.45) | 0.675 | 267/550 |
| v70b_e0 | 0.016 (0.007-0.027) | 0.243 (0.111-0.400) | n/a (no sweep point with precision>=.45) | 0.749 | 37/550 |
| v70b_e1 | 0.025 (0.013-0.041) | 0.264 (0.143-0.400) | n/a (no sweep point with precision>=.45) | 0.753 | 53/550 |
| v70b_e2 | 0.076 (0.056-0.100) | 0.365 (0.278-0.459) | n/a (no sweep point with precision>=.45) | 0.762 | 115/550 |
| v70b_e3 | 0.069 (0.048-0.091) | 0.380 (0.284-0.483) | n/a (no sweep point with precision>=.45) | 0.764 | 100/550 |
| v70b_e4 | 0.085 (0.062-0.110) | 0.351 (0.269-0.431) | n/a (no sweep point with precision>=.45) | 0.767 | 134/550 |
| v70b_e5 | 0.082 (0.059-0.105) | 0.372 (0.287-0.458) | n/a (no sweep point with precision>=.45) | 0.769 | 121/550 |
| v70b_e6 | 0.087 (0.063-0.113) | 0.350 (0.271-0.433) | n/a (no sweep point with precision>=.45) | 0.772 | 137/550 |
| v70b_e7 | 0.085 (0.063-0.109) | 0.367 (0.283-0.450) | n/a (no sweep point with precision>=.45) | 0.772 | 128/550 |

| label | turn 1 recall (n) | turn 2-3 recall (n) | turn 4-6 recall (n) | turn 7+ recall (n) |
|---|---|---|---|---|
| v49 | 0.040 (100) | 0.135 (244) | 0.138 (174) | 0.062 (32) |
| v70b_e0 | 0.000 (100) | 0.008 (244) | 0.040 (174) | 0.000 (32) |
| v70b_e1 | 0.000 (100) | 0.029 (244) | 0.034 (174) | 0.031 (32) |
| v70b_e2 | 0.000 (100) | 0.090 (244) | 0.098 (174) | 0.094 (32) |
| v70b_e3 | 0.010 (100) | 0.074 (244) | 0.092 (174) | 0.094 (32) |
| v70b_e4 | 0.020 (100) | 0.090 (244) | 0.109 (174) | 0.125 (32) |
| v70b_e5 | 0.020 (100) | 0.086 (244) | 0.103 (174) | 0.125 (32) |
| v70b_e6 | 0.010 (100) | 0.098 (244) | 0.109 (174) | 0.125 (32) |
| v70b_e7 | 0.030 (100) | 0.086 (244) | 0.109 (174) | 0.125 (32) |

  - holdout_v2（`--min-rating 0` 全部 rows＝11,814 rows／18,352 valid slots／1,721 switch；與上列 gate 的預設 rating 選取不同，僅診斷）：

| label | recall (95% CI) | precision (95% CI) | recall@P>=.45 (95% CI) | AUC | pred/actual |
|---|---|---|---|---|---|
| v49 | 0.187 (0.167-0.207) | 0.535 (0.492-0.581) | 0.222 @b=0.2 (0.184-0.272) | 0.800 | 600/1721 |
| v70b_e0 | 0.156 (0.138-0.175) | 0.671 (0.626-0.718) | 0.221 @b=0.4 (0.180-0.265) | 0.796 | 401/1721 |
| v70b_e1 | 0.171 (0.153-0.191) | 0.588 (0.547-0.633) | 0.210 @b=0.2 (0.189-0.253) | 0.799 | 502/1721 |
| v70b_e2 | 0.213 (0.193-0.234) | 0.501 (0.466-0.538) | 0.233 @b=0.1 (0.197-0.275) | 0.805 | 732/1721 |
| v70b_e3 | 0.202 (0.182-0.221) | 0.518 (0.481-0.556) | 0.218 @b=0.1 (0.194-0.274) | 0.804 | 672/1721 |
| v70b_e4 | 0.221 (0.200-0.241) | 0.478 (0.444-0.513) | 0.246 @b=0.1 (0.189-0.281) | 0.808 | 795/1721 |
| v70b_e5 | 0.210 (0.190-0.229) | 0.497 (0.463-0.534) | 0.233 @b=0.1 (0.194-0.285) | 0.809 | 726/1721 |
| v70b_e6 | 0.220 (0.200-0.240) | 0.490 (0.457-0.526) | 0.240 @b=0.1 (0.199-0.283) | 0.810 | 771/1721 |
| v70b_e7 | 0.216 (0.196-0.235) | 0.490 (0.456-0.527) | 0.240 @b=0.1 (0.196-0.282) | 0.810 | 757/1721 |

| label | turn 1 recall (n) | turn 2-3 recall (n) | turn 4-6 recall (n) | turn 7+ recall (n) |
|---|---|---|---|---|
| v49 | 0.223 (349) | 0.178 (719) | 0.180 (527) | 0.159 (126) |
| v70b_e0 | 0.218 (349) | 0.159 (719) | 0.123 (527) | 0.111 (126) |
| v70b_e1 | 0.223 (349) | 0.185 (719) | 0.129 (527) | 0.127 (126) |
| v70b_e2 | 0.238 (349) | 0.236 (719) | 0.173 (527) | 0.183 (126) |
| v70b_e3 | 0.235 (349) | 0.228 (719) | 0.154 (527) | 0.167 (126) |
| v70b_e4 | 0.249 (349) | 0.248 (719) | 0.171 (527) | 0.198 (126) |
| v70b_e5 | 0.241 (349) | 0.238 (719) | 0.161 (527) | 0.167 (126) |
| v70b_e6 | 0.244 (349) | 0.250 (719) | 0.175 (527) | 0.167 (126) |
| v70b_e7 | 0.244 (349) | 0.248 (719) | 0.165 (527) | 0.167 (126) |

  - 解讀：clean CTS hi 的 switch 族 AUC 由 v49 .699 升至 .748–.771、recall@P≥.45 有掃描點（.136–.196，v49 n/a），但 turn 1（44 switch）全 epoch recall 仍為 0；real-CTS holdout AUC 也升至 .749–.772（v49 .675）、precision .243–.380 高於 v49 .236，但 b=0 recall 僅 .016–.087（低於 v49 .115）→ 排序能力改善但決策門檻仍保守，且 switch 專項在 holdout_v2 precision 仍未過。
- **判定**：依步驟 4.5 判定順序：(1) tactic matrix OTS 全部 <20 → **reject**；(2) switch 專項 v3 無 epoch 全過（holdout_v2 precision 全 fail；clean CTS hi recall e0/e1/e2/e3/e5 fail）；(3) 其他防護多數通過但不可繞過前兩項；(4) 不跑 primary 4v4；(5) official 維持 `v49a_e2`、live 維持凍結。步驟 4 的 v70（0.35）對照組因進入條件（v70b tactic matrix 通過）不成立而不執行。
- **解讀與下一步**：合成有效佔比由 v70 的 8.14% 拉回 14.69% 後，tactic matrix 較 v68a_e2（OTS 16／CTS 15）回升至 OTS 最佳 18（e0）、CTS 最佳 18（e3），但未達 OTS≥20；clean CTS 的 action/target/value/protect/status 與 CTS v4、OTS v4/v5、template、rare 多數達標或改善（target/protect/status/OTS 大幅提升），顯示 prior-fill 真實 CTS 擴增有效提高平均決策與防禦/稀有類；唯一瓶頸集中在 tactic OTS 與 switch 決策（holdout_v2 precision 隨 recall 提升而下降）。BC 資料／loss 軸（v57–v70b）結案；依計畫 007 步驟 5：OKF 新增「擴增真實資料須維持合成有效佔比約 15%」通則，並已撰寫 `.opencode/plans/008-shallow-search.md`（淺層搜尋設計文件，含 C 模擬器尚未支援機制清單與 value head 準確度前提）；下一步為實作淺層搜尋（另案預註冊）。OKF 已新增 v70b 教訓。
- **變更檔案**：`docs/DIAGNOSTICS.md`（§7.56）、`docs/WORKLOG.md`、`.okf/map-data-pipeline.md`、`.opencode/plans/008-shallow-search.md`。
- **Commit**：`8aec889`
- **Commit**：待回填


### 7.57 淺層搜尋 Stage 0/1/2 實作＋value head 1-ply 校準診斷與 C 模擬器 deferred 規劃（2026-12-23）

- **實作**：依 `.opencode/plans/008-shallow-search.md` 新增 `deploy/expectimax/shallow_search.py`（＋`__init__.py`、`test_shallow_search.py`、`diag_search_value.py`）與 `deploy/inference/policy.py` 的 opt-in hook（`shallow_search=False` 預設）；`eval_cross_team.py`/`tactic_matrix.py` 新增 `--shallow-search`、`--search-config`。流程：候選以 deployed policy 分數（logits＋heuristics＋tactical/obs_blend 同源）取每槽 top-k class 與全部合法 target（含 ally-target）；clone `BattleState` → `sim.step`（KO 補替換）→ value head sigmoid；`roll_branches` deterministic Gen5-RNG 分支平均；`use_matrix_game` 用 regret matching 解 zero-sum 矩陣（可選 mixed 抽樣）；rerank 以 `prior_weight × action agreement(plain policy)` 正則化（預設 0.15，避免 value 覆寫 tactic target）。Unsupported（active Illusion/Neutralizing Gas/Steam Engine/Commander 或 Encore/Disable 招式）／CTS／逾時 fallback plain policy；health counters。未動 `sim/`、未訓練。
- **測試**：`deploy/expectimax/test_shallow_search.py`（6 tests：RPS/dominated/1x1 zero-sum solver、determinism+state immutability、unsupported ability/move fallback、候選空間保留全部合法 class 與 ally-target、matrix game deterministic、time limit fallback）；`deploy/eval/test_eval_cross_team.py` 7 OK、`deploy/inference/test_mech.py` 8 OK、`deploy/showdown/test_showdown_client.py` 28 OK；`py_compile` OK。
- **Pilot（v49a_e2 同模型 candidate=search vs baseline=純 BC）**：
  - tactic matrix OTS 預設搜尋 **20/27 = 74.1%**（=baseline；CTS fallback 16/27）；configs A/B/C/D 皆 20/27；wp_aqua_jet prior_weight 0 fail、0.15/0.3 pass。
  - 4v4 bring4/heur preview OTS（seed 4242, teams16×opp2×seeds4, n=256）：**125-131-0 = .488（CI .428-.549）**；calls 1,836／searched 1,692／fallback_unsupported 144（7.8%）／fallback_error 0／timeout 0／total_ms 38,546（avg ~21 ms/decision）。64 場 pilot：A .516、B(matrix) .500、D .531（噪聲內）→ **無顯著增益；維持 opt-in 預設關閉、official v49a_e2、live 凍結**。
- **Value head 1-ply 校準／排序診斷**（`deploy/expectimax/diag_search_value.py`，v49a_e2，OTS self-play meta 池 teams16，40 states／120 candidate pairs，rollouts=4，roll_branches=4）：value pred mean **.5685** vs rollout mean **.4875**（bias **+.0810** 高估）、Brier/MSE **.15996**、ECE(5-bin) **.1652**、Pearson **.466**；value top1 與 rollout top1 一致率 **.475**（接近隨機）、mean Spearman **.161**；search_changed_rate **.175**；rollout base **.550** vs search chosen **.5625**（+1.25pp 噪聲內）、value_top **.506**、best candidate **.694**（選擇偏誤上界）；mean regret value-top vs best **.1875** vs base **.14375**。16-state 小樣本同向（pred .5127 vs roll .4583、ECE .1576、top1 .5625）→ **value head 對 post-step 分佈明顯高估且候選排序接近隨機**，是搜索無增益主因；需先校準或加直接 payoff 特徵/短 rollout，再重新預註冊 ablation。
- **C 模擬器 deferred 規劃**：新增 `.opencode/plans/009-c-sim-deferred-mechanics-and-roll-api.md`（未實作、未動 `sim/`）：Tier C0 精確 damage-roll API（`sim_step_forced_rolls` 平坦 ABI + thread-local override，保留 PRNG 消耗、不改 BattleState layout）；C1 Steam Engine / Weather Ball・Terrain Pulse / grounded 缺口（Gravity、Smack Down、Ingrain、Roost、Iron Ball、Gastro Acid）／onFoeTryMove target-all；C2 Encore/Disable/Taunt（`legal_actions` 與 volatile counters 既有欄位）；C3 Illusion；C4 Commander；C5 Neutralizing Gas；C6 資料管線與搜尋 fallback 清理。每 batch 需 c-sim-verifier 與 ABI/指紋同步規則。
- **變更檔案**：`deploy/expectimax/{__init__.py,shallow_search.py,test_shallow_search.py,diag_search_value.py}`、`deploy/inference/policy.py`、`deploy/eval/eval_cross_team.py`、`data/scripts/tactic_matrix.py`、`deploy/README.md`、`.okf/map-docs-authority.md`、`.opencode/plans/008-shallow-search.md`、`.opencode/plans/009-c-sim-deferred-mechanics-and-roll-api.md`、`docs/DIAGNOSTICS.md`、`docs/WORKLOG.md`。
- **Commit**：`c334578`（Stage 0/1/2 實作）；本節與 plan 009 於下一 commit。

### 7.58 plan 010 步驟 1/2：C6 後價值診斷重新量測＋候選召回＋步驟 3 預註冊（2026-12-23）

- **步驟 1 方法（C6 後、v49a_e2 ONNX、OTS self-play）**：`diag_search_value.py` 新增 `--paired-seeds`（預設開啟，所有候選與 base 共用同一 rollout `seed_base`）、每狀態兩側對稱檢查（`_value_prob` side0/side1）、以狀態為單位的 2,000 次 bootstrap 95% CI，以及 `fallback_unsupported`/`exact_roll_pairs`/`fallback_roll_pairs` 統計。另修正 `_collect_states`：原本每隊只排一名循環對手（16 隊最多 48 狀態），改為依序跑有序配對直到 `max_states`，才能達到預定 200 狀態。指令：`--teams 16 --max-states 200 --rollouts 32 --seed 31337 --paired-seeds`（`search-config` 頂層預設 top_k_per_slot=3、max_joint_candidates=3、opp_top_k=1）。實測 200 states／600 candidate pairs（每狀態 k=3）、每個候選 32 場 rollout（max_turns=30）、elapsed 716.62s。
- **步驟 1 結果**：
  - value pred mean **.61865** vs rollout mean **.56896**；bias **+.04969**（前次 +.081）、Brier/MSE **.16038**、ECE(5-bin) **.16879**、Pearson **.45141**。
  - value top1 與 rollout top1 一致率 **.500**，95% CI **[.430, .570]**（n=200；k=3 隨機水準 1/3，CI 下界 .430 > .333）；mean Spearman **.27949**，95% CI **[.14312, .40877]**（n=132 個有非零變異的狀態）。依事前登錄判讀規則：value 排序有訊號，H1 不成立或影響有限，進入步驟 3。
  - 兩側對稱檢查：`value_side0_mean` .68335、`value_side1_mean` .63945、兩者之和平均 **1.32279**（>1）→ 模型對被評估的一方（不論 side）有系統性樂觀偏移，屬固定偏移，不影響同狀態候選排序；也部分解釋正偏差。
  - rollout：base .58828、search chosen **.60594**（+1.76pp，仍在噪聲內）、value top .61188、best candidate .65875（選擇偏誤上界）；mean regret value-top .04688 vs base .07047；search_changed_rate **.14**。
  - health：`fallback_unsupported` **0**、`fallback_error` 0、`fallback_timeout` 0；`exact_roll_pairs` **18**（273 steps）／`fallback_roll_pairs` **582**（2,328 steps，多 roll 回合為主，C6 精確列舉僅涵蓋單一 damage roll 回合）。
- **步驟 2 候選召回（`deploy/expectimax/diag_candidate_recall.py`，新增＋2 tests OK）**：
  - 預設正式設定（SearchConfig 預設 top_k=2/max_joint=2/max_targets=2）：pure policy **20/27**、any candidate **21/27（77.8%）**、search chosen **20/27**、`search_harm` **0**；pure fail but candidate pass 1 項（`expanding_force_terrain`，first_pass_rank 2）；pure fail and no candidate 6 項（`justified_dark`、`thermal_exchange_lava`、`repeat_protect_streak1`、`threatened_switch`、`tailwind_tempo`、`parting_shot_perish_ally`）。
  - 擴大診斷（僅診斷用；top_k=5/max_joint=8/max_targets=4）：any candidate **25/27（92.6%）**；pure fail but candidate pass 5 項（`expanding_force_terrain` rank 2、`tailwind_tempo` rank 3、`thermal_exchange_lava` rank 5、`repeat_protect_streak1` rank 5、`justified_dark` rank 7）；pure fail no candidate 2 項（`threatened_switch`、`parting_shot_perish_ally`）；search chosen 20/27、`search_harm` 0。
  - 純候選空間檢查（top_k=10/max_targets=4，不跑模擬）：全部 7 個 pure-fail 情境都至少有一個達標候選，first_pass_rank 分別為 `expanding_force_terrain` 2、`tailwind_tempo` 3、`thermal_exchange_lava` 5、`repeat_protect_streak1` 5、`justified_dark` 7、`parting_shot_perish_ally` 9、`threatened_switch` 81。結論：H3 成立於「正式候選上限（top_k/max_joint）內 policy 排名不足」，不是合法目標不可達；其中 5 項可由評分改善（H1/H2），`threatened_switch`/`parting_shot_perish_ally` 在正式上限下需要更前面或更大的候選空間／訓練資料。
- **步驟 3 預註冊（待使用者確認評估設計）**：
  - **目的**：在 C6 後重新檢驗現行淺層搜尋（value-head payoff、Stage 1 rerank）是否對 v49a_e2 有可重現增益。僅作為候選驗證，不自動升版。
  - **固定設定**：同一 ONNX `v49a_e2`（candidate=search 與 baseline=純 BC）；OTS only；`--bring4 --cand-preview heur --base-preview heur`；搜尋設定固定為 SearchConfig 預設值：`top_k_per_slot=2, max_joint_candidates=2, opp_top_k_per_slot=1, opp_max_joint_candidates=1, max_targets_per_move=2, roll_branches=4, use_matrix_game=False, sample_mixed=False, prior_weight=0.15, time_limit_ms=1500`；不跑 CTS（CTS 兩側皆純 BC 無資訊量）。
  - **設計提案（待確認）**：方案 A（建議，符合 plan 010）：兩個 seed 4242、9001，各 `--teams 32 --opponents 2 --seeds 16 --modes ots` = 每 seed 2,048 場、合計 4,096 場 OTS；方案 B（plan 008 §3.1 原設計）：`--teams 32 --opponents 2 --seeds 4 --modes ots,cts`，每 seed 1,024 場（CTS 一半無資訊量）。
  - **設計確認（2026-12-23）**：使用者選擇 **方案 A**（OTS only，每 seed 2,048 場，兩 seed 合計 4,096 場）；其餘固定設定、主要指標、防護與回滾條件不變。
  - **主要指標**：合併 4,096 場 OTS 的 paired 勝率 > .50 且 Wilson 95% CI 下界 > .50（各 seed 分開報告，不取代主要指標）。
  - **防護項目**：tactic matrix OTS（開搜尋）≥20/27 且無 `search_harm` 情境；換人率 ≤1.5× 人類（以 clean CTS hi 10.52% 為基準，上限約 15.78%）；單回合延遲 p50/p95/max 記錄且在 1–2 秒內；`search_health` 記錄 fallback_unsupported/fallback_error/timeout/roll_mode；official 維持 `v49a_e2`、live 凍結。
  - **回滾／未通過**：任一主要指標或防護未過，維持 `shallow_search=False` 預設、official `v49a_e2` 不變，進入 plan 010 步驟 4（rollout payoff）；不調整 gate 門檻。
- **變更檔案**：`deploy/expectimax/diag_search_value.py`、`deploy/expectimax/diag_candidate_recall.py`（新增）、`deploy/expectimax/test_diag_candidate_recall.py`（新增）、`deploy/README.md`、`.opencode/plans/010-shallow-search-rebaseline-and-rollout-payoff.md`、`.opencode/plans/008-shallow-search.md`、`docs/DIAGNOSTICS.md`、`docs/WORKLOG.md`。

### 7.59 plan 010 步驟 3 評估結果：方案 A 正式 4v4 OTS 4,096 場（未通過，進入步驟 4）（2026-12-23）

- **執行設定**：使用者於 §7.58 確認方案 A（OTS only，兩個 seed 4242/9001，各 `--teams 32 --opponents 2 --seeds 16 --modes ots` = 每 seed 2,048 場、合計 4,096 場）；同一 `v49a_e2` ONNX（candidate=search vs baseline=純 BC）、`--bring4 --cand-preview heur --base-preview heur --shallow-search`、SearchConfig 預設（top_k=2/max_joint=2/max_targets=2/roll_branches=4/prior_weight=0.15/time_limit=1500ms/matrix off）。非正式 seed 未用於調參。
- **4v4 結果**：
  - seed 4242：1,023-1,025-0，**wr .4995**，Wilson 95% CI **[.4779, .5211]**；search calls 15,684、searched 15,684、fallback_unsupported/error/timeout **0/0/0**、exact_roll_pairs 2,452（36,502 steps）／fallback_roll_pairs 28,916（115,664 steps）、total_ms 865,112.6（avg **55.2 ms/call**）。
  - seed 9001：1,040-1,008-0，**wr .5078**，CI **[.4862, .5294]**；calls 13,531、searched 13,531、fallback **0/0/0**、exact_roll_pairs 1,612（23,647 steps）／fallback 25,450（101,800 steps）、avg **58.7 ms/call**。
  - **合併（pooled）**：**2,063-2,033-0，wr .5037，95% CI [.4884, .5190]**（n=4,096）→ 未達預註冊主要指標（勝率 >.5 且 Wilson CI 下界 >.5；下界 .4884 <.5）。判讀：C6 後、足夠樣本下，現行 value-head 淺層搜尋對 v49a_e2 無可偵測增益（+0.37pp，CI 涵蓋 .5），與 pilot .488 同向「無顯著增益」。
- **tactic matrix OTS（開搜尋，v49a_e2）**：**20/27 = 74.1%**（達防護 ≥20/27；與純 policy 20/27 相同，無 `search_harm`）；search_health calls 27/searched 27、fallback 0、timeout 0、exact_roll_pairs 0／fallback_roll_pairs 54、total_ms 1231.8（avg 45.6 ms/call）。分項：ally_trigger 5/7、ally_immune 1/1、ally_sacrifice 2/2、ally_support 3/4、fake_out 3/3、field_tempo 1/3、opponent_prediction 2/2、protect_switch 3/5。
- **延遲**：在步驟 1 的 200 個診斷狀態（seed 31337、正式 SearchConfig）量 200 次 `ShallowSearcher.choose_actions`：mean **50.7 ms**、p50 **42.4 ms**、p95 **107.8 ms**、max **204.4 ms**（全 searched、fallback 0；exact_roll_pairs 13／fallback 387）→ 遠低於 1–2 秒上限，防護通過。
- **換人率**：candidate 決策 audit pooled：move 52,451／switch 306／none 5,673（slot decisions 58,430）→ **switch rate 0.524%**（seed A 0.768%、seed B 0.240%），遠低於 protocol v3 上限 1.5×人類（clean CTS hi 10.52% → ≤15.78%），防護通過（但顯著低於人類 10.52%，列為後續檢視點）；step_fail/step_retry **0/0**；ally_target 1,920、friendly_fire_dmg 386（為 tactic 觸發/點火等候選行為的 audit 計數，非 fallback 錯誤）。
- **分 archetype（pooled OTS 診斷，非 gate）**：balance 1,318-1,114（wr .5419，n=2,432）、snow 146-110（.5703，n=256）、sand 125-131（.4883，n=256）、rain 81-111（.4219，n=192）、trick_room 350-482（.4207，n=832）、sun 43-85（.3359，n=128）→ 平均值掩蓋明顯異質性；後續 rollout payoff 或訓練評估須分 archetype 回報。
- **判定與下一步**：主要指標未通過（防護均通過）→ 依 §7.58 回滾條件與 plan 010：維持 `shallow_search=False` 預設、official `v49a_e2`、live 凍結，**進入步驟 4（rollout payoff）**；不調整 gate。步驟 4 需先在 `shallow_search.py` 實作 `payoff/rollout_count/rollout_max_turns/opp_first_action/blend_weight`、補測試、量延遲並預註冊（設定只用診斷 seed 挑選），再以同步驟 3 的 4v4 設計評估。
- **變更檔案**：`docs/DIAGNOSTICS.md`、`.opencode/plans/010-shallow-search-rebaseline-and-rollout-payoff.md`、`.opencode/plans/008-shallow-search.md`、`deploy/README.md`、`docs/WORKLOG.md`。

### 7.60 plan 010 步驟 4 實作＋rollout payoff 延遲診斷＋預註冊（2026-12-23）

- **實作（`deploy/expectimax/shallow_search.py`）**：`SearchConfig` 新增 `payoff`（`value`/`rollout`/`blend`，預設 `value`）、`rollout_count`（預設 16）、`rollout_max_turns`（預設 30）、`opp_first_action`（`sampled`/`top1`，預設 `sampled`）、`blend_weight`（0–1，預設 0.5），全部驗證；預設值保持既有 value-head 行為。`_rollout_payoff`：每場 clone 狀態、模擬器 RNG 用 `diagnostic_search_value._fork_rng` 同式 `raw[0]^delta`（r=0 不動）、numpy 種子由狀態 `raw[0]` 低位與 rollout index 決定（各候選相同、不用呼叫端 rng）；`sampled` 以 `policy.choose_actions(... _skip_search=True)` 抽對手首回合動作，`top1` 用 `opp_acts`；首回合後雙方以純 policy 續打到遊戲結束或 `rollout_max_turns`（補位用 `eval_meta.handle_replacements`，未分勝負記 0.5 並計 `rollout_unfinished`）；每場 rollout 前檢查 deadline，超時時若已完成 >= min(8, rollout_count) 用平均，否則退回純 policy（`_rollout_abort`），兩種都計 `rollout_timeouts`；health 新增 `rollout_total`/`rollout_unfinished`/`rollout_timeouts`。`blend` = `blend_weight×rollout + (1-blend_weight)×value`。測試 `deploy/expectimax/test_shallow_search.py` 新增 4 tests（預設 config/health、bounds/determinism/state immutability、候選共用 seed、timeout fallback）→ **11 OK**；`test_diag_candidate_recall.py` 2 OK、`test_eval_cross_team.py` 7 OK、`test_mech.py` 8 OK、`py_compile` OK。
- **延遲診斷（診斷 seed 31337 的 200 個步驟 1 狀態；正式 SearchConfig top_k=2/max_joint=2/max_targets=2/time_limit=1500ms，payoff=rollout、rollout_max_turns=30、opp_first_action=sampled）**：
  - `rollout_count=8`：200 calls 全 searched、fallback 0；mean **500.85ms**、p50 **502.05ms**、p95 **919.15ms**、max **1,170.06ms**；`rollout_total` 3,200、`rollout_unfinished` 0、`rollout_timeouts` 0。
  - `rollout_count=16`：mean **933.41ms**、p50 **916.45ms**、p95 **1,518.21ms**、max **1,561.76ms**；searched 197／fallback_timeout **3**（time_limit 1500ms）、`rollout_total` 6,298、`rollout_timeouts` 21、`rollout_unfinished` 0 → 逾時回退開始出現且接近 2 秒上限。
  - 依 plan §5.4「超過 1–2 秒先減少 rollout_count」選擇 **rollout_count=8** 作為正式設定。
- **步驟 4 預註冊（設定僅用診斷 seed 挑選，待執行）**：
  - **目的**：直接檢驗「評分品質是瓶頸」——以候選實際續打 rollout 勝率取代/混合 value head payoff，對 v49a_e2 做 1-ply rerank。
  - **固定設定（主設定）**：`payoff="rollout"`、`rollout_count=8`、`rollout_max_turns=30`、`opp_first_action="sampled"`、`blend_weight=0.5`（主設定 rollout 不使用，僅固定備查）、`top_k_per_slot=2`、`max_joint_candidates=2`、`opp_top_k_per_slot=1`、`opp_max_joint_candidates=1`、`max_targets_per_move=2`、`roll_branches=4`、`use_matrix_game=False`、`sample_mixed=False`、`prior_weight=0.15`、`time_limit_ms=1500`；同一 `v49a_e2` ONNX（candidate=search vs baseline=純 BC）、OTS only、`--bring4 --cand-preview heur --base-preview heur`。
  - **消融（同份預註冊）**：`opp_first_action="top1"`（其餘同主設定），單獨檢驗 H2（只用對手第一名動作是否高估守住/換人）。
  - **評估設計（同步驟 3 方案 A）**：seeds 4242/9001，各 `--teams 32 --opponents 2 --seeds 16 --modes ots` = 每 seed 2,048 場、合計 4,096 場 OTS；主設定與 top1 消融各自報告，分 seed 與分 archetype。
  - **主要指標**：主設定合併 4,096 場 OTS paired 勝率 > .50 且 Wilson 95% CI 下界 > .50。
  - **防護項目**：tactic matrix OTS（主設定）≥20/27 且 `search_harm=0`；換人率 ≤1.5× 人類（≤15.78%）；延遲 p50/p95/max 在 1–2 秒內；`search_health` 記錄 `fallback_unsupported`/`fallback_error`/`fallback_timeout`/`rollout_unfinished`/`rollout_timeouts`；official 維持 `v49a_e2`、live 凍結、`shallow_search=False` 預設。
  - **回滾／判定**：任一主要指標或防護未過 → 維持 `shallow_search=False` 預設、official `v49a_e2`、live 凍結，進入 plan 010 §8 分歧點（需使用者決定方向）；通過僅成為候選，先交 code-reviewer 再依 protocol 評估是否升版，不自動升版。
  - **成本估計**：主設定平均 ~0.5 s/decision，依步驟 3 每 seed ~13.5–15.7k 次 search calls 估算約 2 小時/seed（兩 seed 平行約 2 小時）；top1 消融另計。
  - **修訂 v2（2026-12-23，正式 4v4 執行前，經使用者確認）**：原主設定 `rollout_count=8` 在 tactic matrix OTS（主設定）得到 **19/27（<20 防護門檻）**、13/27 因 1.5s time_limit 觸發 fallback（`fallback_timeout=13`、`searched=14`、`rollout_timeouts=13`、total_ms 39,305、avg 1,456ms/call）；比步驟 1 診斷狀態（mean 500.85ms/p95 919.15ms）慢，因固定 tactic 情境的純 policy rollout 較長。依 plan §5.4「超過 1–2 秒先減少 rollout_count」，以固定 tactic 情境與 200 個診斷狀態再做延遲診斷：`rollout_count=4` 時 tactic matrix OTS **20/27**、`fallback_timeout=0`、`rollout_timeouts=0`、searched 27/27、total_ms 22,460.6（avg **832ms/call**）、rollout_total 216／unfinished 8；200 個 seed 31337 狀態 mean **262.51ms**、p50 **256.84ms**、p95 **495.38ms**、max **633.93ms**（fallback 0、unfinished 0）。**修訂預註冊**：主設定改為 `rollout_count=4`，其餘設定、消融（`opp_first_action=top1`）、評估設計（方案 A：seeds 4242/9001 各 2,048 場合計 4,096 場 OTS）、主要指標、防護與回滾條件全部不變；原 count=8 結果保留為失敗紀錄（不作為正式評估）。正式 4v4 尚未執行。
- **變更檔案**：`deploy/expectimax/shallow_search.py`、`deploy/expectimax/test_shallow_search.py`、`deploy/README.md`、`.opencode/plans/010-shallow-search-rebaseline-and-rollout-payoff.md`、`.opencode/plans/008-shallow-search.md`、`docs/DIAGNOSTICS.md`、`docs/WORKLOG.md`。

### 7.61 plan 010 步驟 4 正式評估結果（修訂 v2，rollout_count=4、opp_first_action=sampled）：合併 wr .6387 CI [.6238,.6532]，主要指標與防護全過（成為候選）（2026-12-24）

- **執行設定**：依 §7.60 修訂 v2 預註冊（使用者確認），主設定 `payoff=rollout, rollout_count=4, rollout_max_turns=30, opp_first_action=sampled, blend_weight=0.5, prior_weight=0.15, time_limit_ms=1500`＋SearchConfig 其餘預設；同一 `v49a_e2.onnx`（candidate=search vs baseline=純 BC）、`--bring4 --cand-preview heur --base-preview heur --teams 32 --opponents 2 --seeds 16 --modes ots --shallow-search --search-config rollout4_sampled.json`；seeds 4242/9001 各 2,048 場、合計 4,096 場 OTS。
- **主要結果**：
  - seed 4242：**1,360-688-0**，wr **.6641**，Wilson 95% CI **[.6433, .6842]**；search calls 16,082／searched 16,082、fallback_unsupported/error/timeout **0/0/0**、rollout_total 128,656、rollout_unfinished **11**、rollout_timeouts **0**、avg **276.2 ms/call**。
  - seed 9001：**1,256-792-0**，wr **.6133**，CI **[.5920, .6341]**；calls 13,520／searched 13,520、fallback **0/0/0**、rollout_total 108,160、rollout_unfinished **0**、rollout_timeouts **0**、avg **249.5 ms/call**。
  - **合併（pooled）**：**2,616-1,480-0，wr .6387，95% CI [.6238, .6532]**（n=4,096）→ 主要指標「合併 wr >.50 且 Wilson CI 下界 >.50」**通過**（較步驟 3 value-head 搜尋 .5037 提升 +13.5pp）；兩 seed 各自 CI 下界亦 >.5。
- **防護項目（全過）**：
  - tactic matrix OTS（主設定 rollout4/sampled）：**20/27 = 74.1%**（≥20）；tactic_matrix search_health calls 27/searched 27、fallback_unsupported/error/timeout **0/0/0**、rollout_total 216、rollout_unfinished 8、rollout_timeouts 0、total_ms 22,460.6（avg 832ms/call）。`diag_candidate_recall.py --search-config deploy/expectimax/search_configs/rollout4_sampled.json`：pure 20/27、any candidate 21/27、search chosen 20/27、**`search_harm` 0**。
  - **tactic matrix 27 情境分項（主設定，reviewer B1 補報）**：category：ally_immune 1/1、ally_sacrifice 2/2、ally_support 3/4、ally_trigger 5/7、fake_out 3/3、field_tempo 1/3、opponent_prediction 2/2、protect_switch 3/5（合計 20/27）。失敗 7 項：`justified_dark`、`thermal_exchange_lava`、`repeat_protect_streak1`、`threatened_switch`、`expanding_force_terrain`（any candidate 有解 rank 2，但 search chosen 仍 fail）、`tailwind_tempo`、`parting_shot_perish_ally`；其餘 20 項 pure 與 search 均 pass。`search_harm=0` 代表無「純 policy pass 但搜尋選別的動作 fail」情境（步驟 3.2 列出的搜尋傷害戰術情境為 0）。
  - 延遲：200 個 seed 31337 診斷狀態（主設定）mean **262.51ms**、p50 **256.84ms**、p95 **495.38ms**、max **633.93ms**；正式評估 search_health 只有 total_ms/calls（avg 276.2/249.5ms/call，無逐次 p50/p95/max）；tactic matrix avg 832ms/call。p50/p95/max 的分布量測集為上述 200 診斷狀態（reviewer N8 註記），均遠低於 1–2 秒上限。
  - 換人率：candidate audit pooled move 53,347／switch 321／none 5,536（slot decisions 59,204）→ **0.542%**（seed 4242 0.696%、seed 9001 0.359%）≤ 上限 15.78%；step_fail/step_retry **0/0**；ally_target 1,984、friendly_fire_dmg 462（tactic 點火/輔助候選行為計數）。
  - search health 總計：rollout_total **236,816**、rollout_unfinished **11（0.0046%）**、rollout_timeouts **0**、fallback_unsupported/error/timeout **0/0/0**。
  - 分 archetype（pooled OTS）：balance 1,688-744（.6941，n=2,432）、snow 175-81（.6836，n=256）、sand 164-92（.6406，n=256）、rain 100-92（.5208，n=192）、trick_room 426-406（.5120，n=832）、sun 63-65（.4922，n=128）→ 除 sun 接近 .5、rain/trick_room 溫和正向外，多數 archetype 皆 >.5；非只靠單一隊伍（每隊/每 archetype 明細在評估 JSON）。
- **判定與下一步**：依 §7.60 預註冊，主要指標與所有防護通過 → **僅成為候選**，不自動升版；official 維持 `v49a_e2`、live 維持凍結、`shallow_search` 預設維持關閉。下一步依 plan §5.6：先交 code-reviewer 審查（rollout payoff 實作/評估完整性），再依 protocol 評估是否升版；同份預註冊的 `opp_first_action=top1` 消融尚未執行（建議後續補做以檢驗 H2），不影響本次主設定通過判定。§8 分歧點不觸發。
- **詮釋限制（reviewer N1/N9）**：
  - `opp_first_action="sampled"` 在正式評估的 `greedy=True` policy 下呼叫 `choose_actions(_skip_search=True)` 是**確定性**選招（唯讀探針 54 side 的 rng-sensitive=0/54），不是分布抽樣；與 `top1` 的差異來自 `generate_candidates` 與 `choose_actions` 的 class/target 預設與排序差異（probe mismatches 23/54）。主設定 PASS 仍代表對 rollout 內同一個確定性 greedy policy 的 1-ply best-response；未來若要跑 top1 消融，需先明確定義其為「候選產生器 top1 動作」而非隨機抽樣對照。
  - 本次為同模型（v49a_e2）確定性自對弈：1-ply 增益可能高於對人類/異質對手；per-team 原始資料 64 隊中有 12 隊 wr<.5（最差 .266），單一隊伍最大超額勝場占比 5.6%（非單隊過擬合），但 archetype 中只有 balance/snow/sand 的 CI 下界 >.5（rain CI [.451,.590]、trick_room [.478,.546]、sun [.408,.577] 含 .5）。protocol/升版前須依 AGENTS 補多對手（人類 replay／不同對手模型）證據，不得僅憑同模型自對弈解凍 live。
  - 正式 4v4 評估 JSON 的 search_health 僅有 total_ms/calls；p50/p95/max 來自 seed 31337 的 200 個診斷狀態（見上）。config 已存入 `deploy/expectimax/search_configs/rollout4_sampled.json`。
- **Code-reviewer 審查後修正（2026-12-24）**：reviewer 判定原 FAIL 的唯一 B1 為文件中缺 tactic matrix 各情境分項（已於本節補齊 7 項失敗清單＋category 分項）；另修正 N4（`_policy_acts_nosearch` 以 signature 判斷是否支援 `_skip_search`，移除可能遞迴的 TypeError fallback）、N5（`deploy/eval` 加入 `shallow_search` sys.path 確保 `eval_meta` 補位路徑一致）、N6（SearchConfig 嚴格驗證正整數、拒絕 bool/float/str）、N7（rollout 首回合 step 失敗先 `default_choice` 重試並計 unfinished，不再靜默丟棄）、N2（Stage1/matrix deadline 超過時保留已取得的部分平均與既有最佳候選，不再一律丟棄；timeout 不重複計 rollout_timeouts）、N3（新增 blend 公式、top1、side=1、部分 timeout/abort 與嚴格驗證測試 → `test_shallow_search.py` **13 OK**）；N1/N8/N9 已於本節記載。上述修正皆為正式評估未觸發的邊界路徑；正式 4,096 場主結果與數值不受影響（rollout_timeouts=0、fallback_timeout=0、rollout_total 精確等於 calls×2×4）。
- **變更檔案**：`docs/DIAGNOSTICS.md`、`.opencode/plans/010-shallow-search-rebaseline-and-rollout-payoff.md`、`.opencode/plans/008-shallow-search.md`、`deploy/README.md`、`deploy/expectimax/shallow_search.py`、`deploy/expectimax/test_shallow_search.py`、`deploy/expectimax/search_configs/rollout4_sampled.json`（新增）、`.okf/lessons-process.md`、`docs/WORKLOG.md`。
