# deploy/showdown — Pokémon Showdown WebSocket 天梯客戶端

以 C 模擬器鏡像 + ONNX 策略（v34/bc_v34.onnx＝SP-aware PPO r3 iter50，obs_blend W=1.0）直接打 Showdown
Reg M-D（`gen9championsvgc2026regmd`）天梯，並把每場完整協定 log 與決策 append
成 JSONL（可直接餵 `data/scripts/parse_replay.py` / `build_bc_dataset.py`）。

## 流程

1. **連線／登入**：`wss://sim3.psim.us/showdown/websocket`。設定環境變數
   `PS_USERNAME`、`PS_PASSWORD`（或放在 gitignored 的 `.env.showdown`，
   `play.py` 於環境變數未設時自動讀取，本次已建立帳號 `MDBotVGC`）；
   收到 `|challstr|` 後 POST `https://play.pokemonshowdown.com/api/login`
   取得 assertion 並送 `|/trn USER,0,ASSERTION`。未設定帳密或加 `--guest`
   時以 Guest 連線（僅供本地/除錯）。
2. **隊伍**：`data/static/meta_teams_ots.json`（`--team-index N`）或
   `--team-json`（6 隻 MonConfig dict JSON）→ `assign_ev_spreads()` 先產生
   Champions 合法 Stat Points（每項 ≤32、總 66；32 主攻／32 速／2 HP 等）
   → `team_to_packed()` 轉 packed team 由 `|/utm PACKED` 設定，再
   `|/search gen9championsvgc2026regmd`。`|/vtm` 已在本地 Showdown master
   驗證 team0/team1（含 Stat Points）皆為合法 Reg M-D 隊伍。
3. **Team Preview**：收到 `|teampreview|` / `teamPreview` request 時送
   `{room}|/acceptopenteamsheets` 請求 OTS（官方 Reg M-D 為 Open Team Sheets；
   需雙方同意才會有 `|showteam|` 行）。選 4 帶 2 由 `choose_team_order()`
   啟發式（BST／屬性相剋／Protect/Fake Out 等）決定，`--team-order 1234`
   可覆寫。
4. **OTS 鏡像**：每個決策點把目前 battle room 累積的所有協定行交給
   `mirror.build_mirror_state()`：`parse_replay.parse_log` +
   `replay_to_sim.simulate_replay(resync=True, hp_tolerance=100,
   live_prefix=True)` 重建至當前回合開頭，與 BC 訓練同一條重建管線
   （EV 全 0、OTS showteam 全公開）。
5. **決策**：`agent.choose_move_choice()`：
   - `OnnxPolicy`（`is_ots=True/False` 依是否有 showteam）產生 action/target/
     mega logits；以 **Showdown request JSON 為合法權威**（disabled/PP 招、
     side.pokemon active/condition 的 bring-4 板凳限制）映射回本機 canonical
     move slot / team idx，再在合法類別取 argmax。
   - 目標用 `obs_blend`（只用 encode 可見 ids/floats＋moves.csv/typechart 估
     傷害，不洩漏 CTS 隱藏配置）。
   - **Mega**：`--mega-mode prior`（預設）依 request `canMegaEvo/X/Y` 與
     「招式條件式 Mega 時機先驗」（`data/static/mega_timing_prior_v1.json`，
     由人類 BC 資料統計；Protect/Detect 等保護招傾向保留 Mega，Fake Out/
     Weather Ball/攻擊招傾向 Mega，p>=0.5）決定是否 Mega；choice 會加上
     ` mega` / `megax` / `megay` 後綴。`head`（mega head logit>門檻）或
     `always`/`off` 可選；`always` 僅供診斷，不建議正式。
   - Choice 語法：`move <moveid> [<targetLoc>] [mega...]`（友方負、對手正）、
     `switch <1-based slot>`；擊倒替換 `forceSwitch` 以板凳 HP% 最高者、
     雙槽同時替換不重複。
6. **錯誤／結束**：收到 `|error|` 自動重送 `default`（最多 2 次）；任何
   request 若鏡像失敗或無合法動作也安全退回 `default`。`|win|` / `|tie|`
   時將完整 log＋`bot` 決策記錄寫入 JSONL。

## 用法

```powershell
$env:PS_USERNAME = "YourShowdownName"
$env:PS_PASSWORD = "..."
python deploy/showdown/play.py `
  --onnx "C:\Users\jepk0\AppData\Local\Temp\opencode\kaggle_export\output_ppo3\bc_v34.onnx" `
  --format gen9championsvgc2026regmd `
  --pool data/static/meta_teams_ots.json --team-index 0 `
  --games 1 --mega-mode prior `
  --out data/raw/showdown_live/live_run1.jsonl --verbose
```

常用選項：`--team-order 5423`、`--team-json`、`--target-mode obs_blend`
（預設）、`--damage-weight 1.0`、`--search-timeout 300`、`--ws-url`（本地
測試用 `ws://localhost:8001/showdown/websocket`）、`--quiet`。

## 多場天梯執行

- `play.py --games N` 會連續搜尋並打完 N 場；client 收到 `|updatesearch|`
  新 `battle-*` 房間時會顯式 `/join`，進房後自動送 `/timer on`，240 秒
  無活動會中止（避免對手 AFK／房間卡住）。
- 長時間爬分建議外部迴圈每場一個 process（`--games 1`，JSONL 以 append
  寫入同一檔），完全避免跨場房間狀態；`deploy/showdown/README.md` 範例：
  ```powershell
  for ($i=1; $i -le 10; $i++) {
    python deploy/showdown/play.py --onnx "...\bc_v34.onnx" `
      --team-index 62 --games 1 --mega-mode prior `
      --out data/raw/showdown_live/live_v34_team62.jsonl
    Start-Sleep -Seconds 3
  }
  ```

## 本地整合測試（不需外網帳號）

1. `git clone https://github.com/smogon/pokemon-showdown`（master 含 Reg M-D），
   `npm install`、`node build`、`config/config.js` 設 `noipchecks = true`
   （同 IP 兩個 bot 才能配對），`node pokemon-showdown start --skip-build 8001`。
2. 同時啟動兩個 `play.py`（不同 `--team-index`）對打；已驗證：OTS
   `/acceptopenteamsheets`、showteam 鏡像、Mega `move hypervoice mega`、
   `forceSwitch`、完整對局結束與 JSONL 落盤（`simulate_replay` 重建 6/6 回合
   status ok）。

## 已知限制

- 對手拒絕 OTS 時切 CTS 重建：我方以完整已知配置覆寫，對手用 poke＋目前
  已揭露招式組隊（`is_ots=False`）；未揭露資訊為近似，與 CTS 訓練資料同管線。
  首次真實天梯對局即遇到對手拒絕 OTS，CTS fallback 全程 `sim_ok=True`。
- **Stat Points**：Reg M-D（Champions）用 Stat Points（每項 ≤32、總 66），
  C 模擬器 `statcalc.c` 直接將 MonConfig.evs 當點數（HP=base+點+75、其他=
  base+點+20）。client 我方出戰採用 `assign_ev_spreads` 的 32/32/2；鏡像我方
  覆寫實際配置，對手 OTS showteam 隱藏 SP 以 species/nature 推估 32/32/2。
  v32 訓練資料為 SP=0 近似，但 gate 改用 `--stat-points infer` 後 v32 仍勝
  v31（OTS 57.0%／CTS 56.5%／tech 55.0%）；v33 SP-aware human fine-tune
  與 action-conditioned Mega head 均未過 gate。**SP-aware PPO r3 iter50**
  （v34）通過 SP-aware gate 升為現任 checkpoint（三組 seed 合併：OTS 52.5%／
  CTS 54.5%／tech 50.0%，vs v32）。
- **Mega action head**：`--mega-mode action` 使用 v33 系列 action-conditioned
  mega head（`mega_action` ONNX 輸出）；v31/v32 無此輸出時等同 off。經 gate
  測試仍以 `prior` 較佳，client 預設維持 `prior`。
- Tera：Reg M-D 實戰無太晶（200 場 replay 中 0 次），client 目前不宣告 tera。
