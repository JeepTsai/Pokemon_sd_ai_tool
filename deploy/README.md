# deploy/ — 部署與實戰介面

```
onnx/        導出的權重（reg_md_ots.onnx、reg_md_cts.onnx，INT8/FP16 量化）
inference/   C + ONNX Runtime 本地推理引擎（單次推理 2–8 ms 目標）
showdown/    Showdown WebSocket 客戶端（登入、挑戰、Team Preview、下指令）
expectimax/  1–2 回合深度受限 Expectimax / MCTS 搜尋層（Phase 3）
```

本機效能目標：45 秒回合限制內，1.5 秒完成 100–200 種猜拳與信念分支平行模擬。
