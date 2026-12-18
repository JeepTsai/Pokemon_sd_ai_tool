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

## Replay 爬蟲（Phase 2 前置，`scripts/crawl_replays.py`）

規格 = `.opencode/plans/001-c-sim-architecture.md` §6.1 軌道 B。單執行緒
禮貌限流（每請求 1.0–1.4s）、SQLite 去重索引與續抓游標、429/5xx 退避
（Retry-After 優先，否則 5/15/45/120s，最多 5 次；連續 429 安全退出
exit 2）、gzip JSONL 分塊（預設 500 筆/塊）。

```
python data/scripts/crawl_replays.py --format gen9championsvgc2026regmdbo3 \
    --max-users 50 --max-replays-per-user 20 --max-replays 200
python data/scripts/crawl_replays.py --format gen9championsvgc2026regmd \
    --users alice,bob --max-replays-per-user 5
python data/scripts/test_crawl_replays.py     # 離線單元測試（無網路）
```

## Replay 解析器（`scripts/parse_replay.py`）

把原始 replay record 轉為結構化遊戲紀錄（dict/JSON）：players、poke、
showteam（OTS packed team 解包）、leads、每回合 actions
（move/switch/mega/tera/cant）＋原始 events、replacements、winner。
判定：回合內 upkeep 前且尚無 move 之 switch = 主動換人；upkeep 後或
move 後之 switch = 擊倒替換；`|turn|1` 前之 switch = leads。
bo1 Reg M-D 為 CTS（多數無 showteam）、bo3 為 OTS。

```
python data/scripts/test_parse_replay.py      # 離線單元測試
python data/scripts/parse_replay.py data/raw/replays/*.gz   # 統計
python data/scripts/parse_replay.py data/raw/replays/*.gz --dump-id <id>
```

產出：`raw/replay_index.sqlite`（replays/cursors/chunks 表）＋
`raw/replays/replays-{format}-{seq}.jsonl.gz`（每行一筆原始 replay JSON，
含 id/format/players/rating/log/seed_userid）。已入索引之 replay_id
絕不重複請求；中斷重跑無縫續抓。

已知資料限制（供後續 parser/dataset 設計）：OTS `|showteam|` 由
Showdown battle.ts 刻意把 evs/ivs 設為 null（見 .okf/oracle-notes），
replay 不含 Champions 能力點數分配與精確能力值——replay→C 模擬狀態
重建需處理此不確定性。
