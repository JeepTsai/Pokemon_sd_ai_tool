# data/ — 資料管線

```
static/      自動產生的靜態表：全圖鑑 ID 映射、種族值、招式、特性、道具（CSV/JSON）
raw/         爬取的原始 Replay（Showdown）與 OTS 公開配置表
processed/   轉換後的 Entity-Transformer 訓練集
scripts/     爬蟲與轉換腳本
```

鐵則：
- 靜態表由腳本自動產生，不准手刻
- ID 映射涵蓋完整官方資料庫（全圖鑑預留制），未開放項目以 Mask 欄位標記
- 資料來源建議：Showdown 官方 GitHub（smogon/pokemon-showdown）的 `data/` 目錄
  （pokedex.ts、moves.ts、abilities.ts、items.ts、formats-data.ts）
