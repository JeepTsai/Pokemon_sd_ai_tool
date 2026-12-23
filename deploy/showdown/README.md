# deploy/showdown — Pokémon Showdown WebSocket 天梯客戶端

以 C 模擬器鏡像 + ONNX 策略（v49a_e2/v49a_e2.onnx＝BC v49a 單軸修正最佳 epoch，obs_blend W=1.0 + 通用機制評分）直接打 Showdown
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
  --onnx "C:\Users\jepk0\AppData\Local\Temp\opencode\kaggle_export\output_v49\v49a_e2.onnx" `
  --shallow-search-config deploy/expectimax/search_configs/rollout4_sampled.json `
  --format gen9championsvgc2026regmd `
  --pool data/static/meta_teams_ots.json --team-index 0 `
  --games 1 --mega-mode prior `
  --out data/raw/showdown_live/live_run1.jsonl --verbose
```

`--shallow-search-config` 是 2026-12-24 起的 official OTS 推論設定
（`v49a_e2` + rollout4；Plan 011 G1–G5/G7 通過，G6 tactic unfinished
8/216 經使用者 waiver——全數為 `last_respects` 30 回合 horizon cutoff，
正式 eval 0%；見 §7.62）。未傳時 `play.py` 使用純 BC；CTS 一律回退純 BC；
live 逾時/不合法候選回 plain actions；`search_health` 以 per-battle delta
記入 JSONL。live ranked games 仍維持凍結，未經同意不要送出。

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
    python deploy/showdown/play.py --onnx "...\v49a_e2.onnx" `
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

## Live 決策修正（2026-12-21）

- **單一 Mega 硬約束**：`policy.select_mega_slots` 每回合只回一個 mega slot；
  `format_choice_from_actions` 亦限制最多輸出一個 `mega/megax/megay` 後綴。
  原本兩隻 active 同時持 Mega 石（Raichu-Mega-Y + Salamence-Mega、Heatran-Mega
  + Froslass-Mega 等）會送兩個 `mega` 被 Showdown 判 Invalid choice → client
  送 `default` 讓整回合變預設動作；此 bug 已修並加 regression test。
- **Mega 時機／選擇**：`mega_mode=prior` 新增 matchup gate：用 encode 觀測
  （OTS/CTS 安全）估各隻存活且「實際帶入 4 隻」的 Mega 候選 delta（mega 形態
  攻擊分数 − 原形態）；若 active 的 mega delta 明顯低於板凳隊友（>0.25），
  本回合不 Mega、保留石頭，例如把 Salamence-Mega 留給 Raichu-Mega-Y 打
  Basculegion。
- **Fake Out 目標**：`_pick_target` 對 Fake Out 改用「目標對我方的最大威脅
  傷害分數」＋免疫檢查（Ghost 免疫、Inner Focus/Covert Cloak 不 flinch），
  不再被 Fake Out 自身 40BP 傷害主導（避免打在無威脅的 Incineroar 而放過
  會 Draco Meteor 殺我方 Salamence 的目標）。
- **Team preview（OTS）**：`choose_team_preview` 解析完整 `|showteam|` 傳入
  `choose_team_order(..., opp_sets=...)`；以對方實際招式的攻防壓力、角色
  工具分、以及 Grassy Surge + Grassy Seed + Unburden／天氣速度等隊友協同
  （含先發加成）選 4 帶 2。team 382 對 Salamence/Incineroar 隊會帶 Rillaboom
  並先發 Sneasler + Rillaboom（青草場地觸發種子/輕裝）。
- **Stat Points 配點**：`assign_ev_spreads` 攻擊項改依實際招式物理/特殊
  （不再只看種族值），修正 Timid 特攻 Mega Salamence 被配 32 Atk / 0 SpA
  的問題；每隻仍 32/32/2、總 66。
- **Rillaboom 開啟場地**：C 引擎已模擬 Grassy Surge + Grassy Seed（消耗、
  Def+1）與 Unburden（速度 ×2）。
- **客戶端錯誤處理**：`client._on_error` 不再對非 `[Invalid choice]`
  （例如 opponent rejected open team sheets）或 too late 錯誤送 `default`。
- **Raichu 配招 variant**：`data/static/custom_teams/team382_raichu_fakeout.json`
  為 team 382 把 Raichu 的 Substitute 換成 Fake Out（使用者建議；Encore
  為替代選項），用 `play.py --team-json` 載入。

## Live 修正二（2026-12-22，使用者回饋）

- **連續 Protect 不硬性排除**：連續使用成功率為前次 1/3；若 1/3 仍是最高
  期望值就應可選，因此移除 protect_streak>0 的硬過濾（模型仍可見 streak）。
- **forceSwitch 不絕對迴避 4x 弱點**：obs_switch_in_score 改混合「對手對
  我方仍存活 active 的最佳招打換入者的傷害（70%）＋ worst-case（30%）」、
  速度差與攻防分數；獎勵預測對手打出剋制我方場上招、被後場抵抗且換入後
  速度更快的 play。
- **team preview 計入對手 Mega 特性**：Salamence 的 Aerilate Hyper Voice
  視為 Flying 1.2x（>2x 弱點/強力 spread 提高先發風險）；原 Salamence +
  Incineroar 對局先發改 Raichu + Sneasler（Rillaboom 仍帶入隊中後備），
  不再 Sneasler + Rillaboom 同時先發被 Hyper Voice 打穿。
- **Mega 紀錄**：mega_state_from_lines 解析我方 |-mega|，每場最多一次
  並記錄已 Mega species；選雙 Mega 手仍允許，只是不能再二次 Mega。
- **mirror OTS SP 估計**：_default_spread_for_set 依招式物理/特殊估算，
  修正 Modest 特攻 Salamence 被低估（Atk32/SpA0 → SpA32）。
