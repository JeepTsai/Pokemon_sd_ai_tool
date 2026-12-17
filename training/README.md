# training/ — 訓練腳本（僅限雲端執行）

**嚴禁在本機運行任何訓練**（本機為無獨顯輕薄本）。

```
bc/          行為克隆冷啟動（Phase 2，Kaggle / Colab）
selfplay/    NFSP / PSRO 自我對弈（Phase 3，Vast.ai）
lora/        Policy LoRA 微調與 merge_and_unload 匯出（Phase 3）
requirements-cloud.txt   雲端依賴（PyTorch、peft 等）
```

規範：
- 每個訓練腳本必須內建定時 Checkpoint 自動存檔 + 斷點續訓（含 optimizer/RNG state）
- 上傳前必過 code-reviewer subagent 審查
- 雲端任務由 cloud-trainer subagent 管理生命週期（任務結束務必 destroy instance）
