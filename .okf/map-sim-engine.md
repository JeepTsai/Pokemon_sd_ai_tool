# map-sim-engine — C 引擎功能樹（sim/）

> 對象：任何要動 `sim/` 的任務。先看懂這棵樹，再改代碼。
> 「改這個檔 → 必跑什麼 → 會影響誰」全在本檔。歷史錯誤教訓見
> lessons-coding-c.md；Showdown 行為事實見 oracle-notes.md。

## §1 翻譯單元職責表

| 檔案 | 職責 | 上下游關鍵契約 |
|---|---|---|
| `src/rng.c` | Gen5 LCG（Showdown 1:1）＋PCG32（生產） | `SimRng` union 16B；**校準一律走 gen5**；M3d-OPEN-1 已關閉（不移植 sodium） |
| `src/staticdb.c` | `staticdb.bin` 載入器 | 只讀不寫；schema 版本檢查（現 = 2）；CRC32 自檢 |
| `src/statcalc.c` | 能力值實算、`mon_is_grounded`、速度 | CL stat points 制（非 EV/IV 公式）；`mon_calc_speed` = champions 覆寫（TR 取負） |
| `src/damage.c` | 傷害公式（getDamage/modifyModify 1:1） | **純函式**：不得改動任何輸入狀態；4096 定點；roll_idx = 15 - random(16) 鏡像 |
| `src/effects.c` | 傷害相關 hook（特性/道具/場地倍率） | 依 staticdb `event_mask` 快速跳過；**fast-path 修改 = B11 事故區** |
| `src/turn.c` | 回合引擎（佇列/排序/執行/residual）＋M3e 入場事件/道具觸發 | 全專案最大檔；PRNG 每一骰對齊 dist（B4/B7 事故區）；`battle_start()` = Showdown `start` 開局（lead SwitchIn/特性/場地/Update/endTurn），`sim_reset` 已呼叫 |

## §2 依賴方向（改動傳播）

```
ids.h ──→ state.h ──→ staticdb.h ──→ damage.h ──→ effects.h ──→ turn.h
   │                                                      ↑            │
   └── registry_ids.h（生成物）          damage.c/effects.c ─┘     turn.c
```
- `ids.h` / `state.h` 是**根**：動了 = 全樓重新編譯 + ABI 審查（§3）。
- `damage.c` 純函式契約：turn.c 負責把 MonState「解析」成 DamageInput
  並在事後回寫（Stellar 首增幅、boosts 變化）——**damage.c 內部回寫狀態 = bug**。
- `effects.c` 讀 `staticdb` 的 `event_mask`；新增效果時須同步
  `build_static_db.py` 的 hook 提取編碼（map-data-pipeline §3）。

## §3 ABI 契約（state.h / staticdb.h）

- `_Static_assert` 鎖定的尺寸：`VolatileCounters 18`（17 資料 + 1 pad
  ——2026-12-18 M3d-2 批六二 last_move_target 吸收原 pad byte，尺寸不變）、
  `MonConfig 32`、`MonState 112`、`SideState 16`、`FieldState 8`、
  `BattleState ≤2048`、`SpeciesEntry 28`、`MoveEntry 28`（schema 2）。
- 尾部擴充允許；**改既有欄位語意/位移 = 推翻 = 禁止**。
- `staticdb.bin` 佈局 = `build_static_db.py` 的 `struct.pack` 逐欄位鏡像：
  改任一端必須同時改另一端 + `STATICDB_SCHEMA` 遞增 + 重跑 build +
  `test_staticdb` 過。
- 案例格式（cases/*.txt）= 產生器與 test 解析器的三方契約
  （map-data-pipeline §4）。

## §4 修改影響矩陣（動手前查這張表）

| 你改了… | 必跑 | 會影響的案例群 |
|---|---|---|
| `rng.c` gen5 任何行為 | `make test` 全套 | **全部**（PRNG 串流 = 校準根基） |
| `staticdb.h`/`build_static_db.py` 結構 | 重跑 build → `test_staticdb` → 全套 | staticdb 189 斷言 + damage 409 案例 |
| `damage.c` 公式 | `test_damage`（409/13056）→ `test_turn` | damage 409 + turn 全部含傷害案例 |
| `effects.c` hook | `test_damage` + `test_turn` | 對應 hook 的 abs_*/wx_*/ter_* 案例 |
| `turn.c` 佇列/排序 | `test_turn`（turn checks=12558） | **全部**（順序 = PRNG 消耗序） |
| `turn.c` residual | `test_turn` | Stt/Sld/Fld 差分全部 + b4/b5/b6 群 |
| `turn.c` 入場/道具觸發（M3e） | `test_turn` multiturn（43 案 / 11736 checks）＋ `test_api`（rollout 指紋 E1830608） | 案例 25–43；`S0`/`Itm` 行＋generator remap；擊倒替補 commit 走完整 instaswitch/runSwitch 流程 |
| `turn.c` 效果層 batch 2（M3e-b2） | `test_turn` multiturn（85 案 / 19678 checks）＋ `test_api`（rollout 指紋 6B9D425E）＋ `test-bindings` | 案例 `mt_b2_*`（42 案）：樹果/抗性果/Weakness Policy/Adrenaline Orb/Rocky Helmet/Rough Skin/Iron Barbs/Focus Band/King's Rock/Scope Lens/Wide Lens/Bright Powder/Zoom Lens/Compound Eyes/Hustle/No Guard/Eviolite/Air Balloon/Sheer Force+Life Orb/Booster Energy(lead+晴天延遲)/Shield Dust+Covert Cloak/Inner Focus+Steadfast；Static/Poison Touch(Pads+fainted source)/Effect Spore+Safety Goggles/Stamina/Weak Armor/Berserk/Moxie/Mold Breaker/Regenerator/Natural Cure/Trace/Download/Protosynthesis/Quark Drive/Swift Swim/狀態免疫/多目標 DamagingHit order、secondary.self vs Covert Cloak/Shield Dust；`SpeciesEntry.species_flags` bit4 NFE、`AbilityEntry.effect_flags` bits3/4 notrace/failskillswap、`MoveEntry.spare[0]` MOVE_SPARE_*（含 SECONDARY_SELF）/`spare[1]` self boosts（build 格式 `<...IIBBBB` 明確寫 spare） |
| `state.h` 欄位 | 全套 + sanitize-trap | 全部；需同步：產生器 dump 欄位、test 解析器 |
| 案例格式行 | 產生器 + C 解析器**同一次交付** | 對應案例檔全部重生成 |

## §5 volatile_flags 位元表（ids.h §5）——動 bit 前先查佔用

- 分區 A（bit0..23）回合性易變：protect 家族 0..4、endure 5、flinch 6、
  followme 7、ragepowder 8…
- 分區 B（bit24..42）狀態性：confusion 24…
- 分區 C（bit43..51）持久：protosynthesis 43、quarkdrive 44、flashfire 45…
- **PERM 旗標區**（fainted/tera…）：Stt dump 以遮罩排除比對——新增 PERM bit
  需同步 test_turn.c 的遮罩。
- 產生器 `VOLBITS` 映射表（gen_turn_cases.mjs / gen_multiturn_cases.mjs）
  必須與 C 位元表同步；未映射 volatile 在產生器直接 throw（防呆已有）。

## §6 命名與結構慣例（新代碼遵循）

- 常數前綴：`TA_`（action）、`VOL_`（volatile bit）、`STATUS_`、
  `MOVE_FLAG_`、`ABILITY_`（registry_ids.h 生成）、`TARGET_`。
- 函式：`mon_*`（個體級）、`turn_*`（回合級）、`residual_*`、
  `build_damage_input`/`mon_build_damage_input`（解析層）。
- 實作註解必帶：dist 函式+行號、複驗員編號（「複驗員 B4」）、
  champions 覆寫說明。無註解的行為改動會被複驗員要求補。
