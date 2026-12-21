# deploy/ — 部署與實戰介面

```
onnx/        導出的權重（reg_md_ots.onnx、reg_md_cts.onnx，INT8/FP16 量化）
inference/   C + ONNX Runtime 本地推理引擎（單次推理 2–8 ms 目標）
showdown/    Showdown WebSocket 客戶端（登入、挑戰、Team Preview、下指令）
expectimax/  1–2 回合深度受限 Expectimax / MCTS 搜尋層（Phase 3）
eval/        Phase 2.5 可重現胜率評估（ONNX×C 模擬器）
```

## 胜率評估（Phase 2.5）

- 隊伍池：`python data/scripts/build_meta_team_pool.py` 從 `data/raw/replays/*.gz`
  的 OTS showteam 產生 `data/static/meta_teams_ots.json`（去除重複、6 隻合法配置；
  EV/IV 依 OTS 契約未知 → 沿用 assume EV=0/IV=31 近似）。
- `python deploy/eval/eval_meta.py --a model_a.onnx [--b model_b.onnx] \
    --matchups 25 --ots 1`：每 matchup 抽兩隊＋隨機首發，以隊伍×側別 2×2
  對稱各打一場（`--b` 省略＝合法隨機 baseline）；greedy policy、`sim.legal_actions`
  精確遮罩、onnxruntime CPU。輸出 JSON `a_win_rate`。
- 例（2026-12-21，v21 vs v17，25 matchups＝100 games/模式）：OTS **60%**
  （60–40）、CTS **51%**（51–49）；v21 vs 合法隨機 20/20 全勝（sanity）。

本機效能目標：45 秒回合限制內，1.5 秒完成 100–200 種猜拳與信念分支平行模擬。
