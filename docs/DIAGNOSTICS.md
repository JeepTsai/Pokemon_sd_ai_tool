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
