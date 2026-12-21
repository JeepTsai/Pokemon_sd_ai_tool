# 005 — Showdown 天梯 WebSocket 客戶端設計（Phase 4）

> 狀態：2026-12-21 實作 MVP，本地 Showdown master 端到端驗證通過。
> 權威：進度/結果見 `docs/WORKLOG.md`；推論模組見 `deploy/inference/policy.py`。

## 1. 目標與前置

- 以 v32 checkpoint（PPO iter60，已過 offline gate）打 Reg M-D
  (`gen9championsvgc2026regmd`) 天梯，收集真實對局 replay 回流訓練。
- 前置已完成：offline gate（OTS/CTS meta 池 + CTS tech）通過、C 模擬器
  重建管線（`parse_replay` + `replay_to_sim`）與 ONNX 推論（obs_blend）。

## 2. 連線與協議

- WebSocket：`wss://sim3.psim.us/showdown/websocket`（SockJS 純文字協議）。
- 登入：`PS_USERNAME`/`PS_PASSWORD` env → 收到 `|challstr|` 後 POST
  `https://play.pokemonshowdown.com/api/login`（name/pass/challstr）取得
  assertion → `|/trn USER,0,ASSERTION`；無帳密為 Guest（僅本地/除錯）。
- 開局：`|/utm <packed>` → `|/search <format>`；packed team 由
  `data/static/meta_teams_ots.json` MonConfig dict 經 `team.py` 轉換（已在
  master 伺服器以 `/vtm` 驗證合法）。
- Team Preview：`|/teampreview|` → 送 `{room}|/acceptopenteamsheets`
  請求 OTS；`teamPreview` request 回 `team <4 positions>`（先發二位＋板凳）。
  OTS 需雙方都同意；`|showteam|` 行出現與否決定 OTS/CTS 模式。

## 3. 每回合決策管線

1. `mirror.build_mirror_state(lines)`：過濾 live request/error 行後
   `parse_replay.parse_log` + `replay_to_sim.simulate_replay(resync=True,
   hp_tolerance=100, live_prefix=True)` 重建至當前回合開頭（與 BC 訓練同管
   線）；live 前綴不會被誤判為 replay 末回合（`last_turn=False`），擊倒後
   無板凳時可正確形成空槽並完成 endTurn。無 `|showteam|`（對手拒絕 OTS）
   時改 CTS 重建：我方以完整已知配置 `sets_override` 覆寫、policy 切
   `is_ots=False`。
2. `agent`：`OnnxPolicy._forward` 取得 action/target/mega/tera/value/ids/
   floats；合法動作以 **Showdown request JSON** 為權威（active moves
   disabled/PP；side.pokemon active/condition 的 bring-4 板凳），映射回本機
   canonical move slot / team idx，再在合法類別內取 argmax；單槽可 Mega 時
   依 Mega 決策模式標記，兩個槽不可換到同一板凳。
3. Choice 字串：`move <moveid> [targetLoc] [mega|megax|megay]`（友方負、
   對手正 targetLoc）或 `switch <1-based side.pokemon slot>`；`forceSwitch`
   以板凳 HP% 最高者（雙槽不重複）；`|error|` 自動重送 `default`（最多 2 次）。
4. 落盤：`|win|`/`|tie|` 時 append JSONL（`id/format/formatid/players/
   rating/uploadtime/log`＋`bot.decisions`），`log` 可直接被
   `parse_replay_record`/`build_bc_dataset` 消費。

## 4. Mega / Tera 與模型偏差

- C 模擬器（`exec_mega`）與人類 BC 資料均含 Mega（型態/屬性/特性/數值），
  但 v32 由 PPO r2 在「無 Mega」世界訓練（rollout/eval 強制 mega=0）→
  mega head 校準漂移（threshold 0 recall v31 20.8% → v32 11.2%）。
- Reg M-D replay 200 場中 189 場使用 Mega；人類在可 Mega 且出招時 71.6%
  選 Mega；不 Mega 的最大宗為 Protect（679/1434 no-Mega）與 Detect/
  Spiky Shield 等保護招，以及保留威嚇/避雷針/天氣/氣象球等情境。因此
  `always Mega` 只作診斷，不是正式策略。
- **Mega 決策模式**（`OnnxPolicy`/`eval_meta`/client/gate 共用）：
  `off`、`always`、`head`（mega logit > threshold）、**`prior`（預設）**：
  由 `data/scripts/build_mega_timing_prior.py` 從人類 BC 資料統計
  `P(Mega | chosen move_id, active species_id)` 的 hierarchical empirical
  Bayes 先驗（`data/static/mega_timing_prior_v1.json`），
  `p>=0.5` 才 Mega；held-out replay 群組 val 準確率 move 82.7%／
  species_move 84.0%（majority/always 77.1%）。例：Protect p=0.29、
  Detect p=0.22、Spiky Shield p=0.32 → 保留 Mega；Fake Out 0.68、
  Weather Ball 0.87、Heat Wave 0.88 → Mega。
- `gen_selfplay` 預設 `--mega-mode prior`；`train_ppo.py` 已加入 Mega 抽樣
  （`out["mega"]` Bernoulli 納入 joint logprob/PPO ratio/KL-to-ref），
  後續 v33 訓練不再處於無 Mega 世界；長期方向為訓練 action-conditioned
  mega head（凍結 backbone 只重訓 mega row 的實驗因 slot_out 線性不可分，
  val 僅多數類水準，已放棄作為正式策略）。
- Tera：Reg M-D 實戰無太晶（200 場 0 次），client 不宣告 tera。

## 5. 已知限制

- **Stat Points（2026-12-21 發現）**：Champions Reg M-D 不是主線 EV/4，而是
  Stat Points（每項 ≤32、總 66；C statcalc 直接加法）。client 出戰以
  `assign_ev_spreads`（32 主攻/32 速/2 HP，或 32 HP/32 主攻/2 防）合法配點；
  鏡像我方覆寫實際配置、對手 OTS 隱藏 SP 以 species/nature 推估同型配點。
  離線 v32 資料/評估當時誤以 SP=0 近似，實戰有分佈偏移，待 v33 SP-aware 重訓。
- 帳號 `MDBotVGC` 已註冊（密碼在 gitignored `.env.showdown`，勿提交）；
  `play.py` 自動讀取 `.env.showdown`；`--guest` 供本地測試。
- 對手拒絕 OTS 時的 CTS 鏡像：對手僅能用目前已揭露招式，未揭露為近似；
  我方完整配置已覆寫。
- 本地整合測試：`ps_master` config `noipchecks=true` 讓同 IP 兩 bot 配對；
  已跑完完整對局並寫出可重建 JSONL（`simulate_replay` 6/6 turns status ok）。
