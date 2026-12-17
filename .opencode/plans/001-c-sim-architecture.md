# 001 — C 模擬器架構設計（Phase 1）

狀態：定案 v2（已解決全部架構待決策項，含傷害計算公式移植設計） ｜ 適用里程碑：M1–M4

## 1. 模組劃分

```
sim/
├── include/
│   ├── ids.h          全圖鑑 ID 空間定義、屬性/狀態/事件常數與位元遮罩（M1）
│   ├── staticdb.h     靜態資料結構體：Species/Move/Ability/Item/RulesetMask（M1）
│   ├── state.h        對戰狀態結構體：BattleState/MonState/VolatileCounters/FieldState（M1/M3）
│   ├── effects.h      事件 Hook 函式指標結構體與分發表介面（M2/M3）
│   ├── damage.h       傷害計算定點數 API：單筆 / 全 16 段亂數 / 校準用（M2）
│   ├── encode.h       NN 觀測特徵編碼結構體（Entity-Transformer 輸入）與版本常數（M4）
│   ├── api.h          對外 C API（extern "C"，無狀態 step / batch rollout / batch encode）（M4）
│   └── rng.h          確定性隨機數（PCG32）（M1/M2）
├── src/
│   ├── staticdb.c     靜態表載入與 CRC32/Schema 校驗（從 data/static/staticdb.bin）
│   ├── damage.c       傷害計算（M2，4096 定點數逐階段取整，Showdown 整數零誤差核心）
│   ├── turn.c         回合流程：Mega/太晶宣告 → 動作排序 → 逐一執行 → 回合結束處理（M3）
│   ├── effects.c      招式/道具/特性唯讀函式指標分發表與處理器實作（M3）
│   ├── encode.c       C 層高速觀測特徵編碼與 CTS 資訊遮罩（M4）
│   ├── rng.c          PCG32 實作
│   └── api.c          step / reset / legal_actions / rollout_batch（OpenMP）（M4）
├── tests/
│   ├── test_staticdb.c  M1 靜態表載入、結構體大小與抽樣數值自檢
│   ├── test_damage.c    M2 傷害校準案例（對比本機 Showdown Engine Oracle 全 16 段亂數）
│   ├── test_turn.c      M3 回合順序、速度線、守住、太晶、Mega 與機制測試
│   └── cases/           JSON/Binary 格式校準案例（由 data/scripts/ 自動產生）
└── bench/
    └── bench_throughput.c   每秒模擬場數與 OpenMP 1/4/8 執行緒加速比基準
```

---

## 2. 全圖鑑 ID 預留制（M1，鐵則 #1 的實作）

### 2.1 ID 空間與 Append-Only 穩定註冊制

所有類別均保留 **`ID = 0` 為 `NONE / UNKNOWN / HIDDEN` 哨兵值**（同時供神經網路 Embedding `padding_idx = 0` 與 CTS 未揭露資訊遮罩共用）。

| 類別 | ID 寬度 | 編排與跨賽季擴充規則 | 預留上限 |
|---|---|---|---|
| Species | `uint16_t` | 官方全國圖鑑編號（`1..1025+`）直接作 `species_id`；`0 = SPECIES_NONE` | `SPECIES_MAX = 4096` |
| Forme | `uint8_t` | 每物種下的型態序號（`0` = 原生基礎型態，`1..63` = 地區型態/Mega/特殊戰鬥型態；太晶化不計入 Forme） | `FORME_MAX = 64` |
| DexEntry | `uint16_t` | `(species_id, forme_id)` 對應至緊湊 `SpeciesEntry` 陣列的內部索引（由 `forme_offset[species_id]` O(1) 查表） | `DEX_ENTRY_MAX = 4096` |
| Move | `uint16_t` | 初版以 Showdown `num` + 名稱確定性排序種子化，寫入 `registry_lock.json` 後**永久凍結**；未來新招式一律以 Append-Only 追加於尾端 | `MOVE_MAX = 4096` |
| Ability | `uint16_t` | 同上（`registry_lock.json` 永久凍結既有編號，新增項目尾端追加） | `ABILITY_MAX = 1024` |
| Item | `uint16_t` | 同上（`registry_lock.json` 永久凍結既有編號，新增項目尾端追加） | `ITEM_MAX = 2048` |
| Type | `uint8_t` | `0..17` 標準 18 屬性、`18 = TYPE_STELLAR`、`19 = TYPE_TYPELESS (???)`、`0xFF = TYPE_NONE` | `TYPE_MAX = 32` |
| Status | `uint8_t` | 低 3 bits (`0..5`) 為睡眠剩餘回合；bits `3..7` 為互斥異常旗標（`PAR/BRN/FRZ/PSN/TOX`） | — |

> **跨賽季穩定性保證**：嚴禁在每次重新匯出資料時對全部招式/特性/道具重新依字母序重排（否則新世代插入 `A` 開頭項目會導致後續所有 ID 位移，破壞凍結底座模型 Embedding）。一切既有 ID 以 `data/static/registry_lock.json` 鎖定，只增不改。

### 2.2 星晶屬性（Stellar）於 ID 空間與相剋邏輯之規範

1. **統一枚舉空間**：`TYPE_STELLAR = 18` 正式納入 `TypeID`（`0..17` 為一般至妖精 18 屬性，`19 = TYPE_TYPELESS` 供掙扎 Struggle 及燃盡/雙重電擊失去屬性時使用，`0xFF = TYPE_NONE` 表示無第二屬性）。NN 屬性維度固定預留 `TYPE_MAX = 32`。
2. **物種與太晶約束**：
   - `SpeciesEntry.types[0..1]` 僅允許 `0..17`（及 `types[1] = 0xFF`），任何物種基礎屬性不得為 `TYPE_STELLAR`。
   - `MonConfig.tera_type` 允許 `0..18`。
3. **攻防分離判定（符合 Showdown Gen 9 實機規則）**：
   - **防守端**：當寶可夢以 `TYPE_STELLAR` 太晶化時，防守屬性**保留該寶可夢當前原屬性**（不覆蓋為單一 Stellar 屬性）。基礎屬性相剋表維持 `20 × 20` 緊湊查表（索引 `18`、`19` 預設倍率為 `1.0x`）。
   - **進攻端（招式屬性為 `TYPE_STELLAR`）**：僅太晶爆發（星晶太晶時）與晶光星群（太樂巴戈斯-星晶型態）動態轉為 `TYPE_STELLAR (18)`；命中「已太晶化」目標時固定判定為 `2.0x`（效果絕佳），命中未太晶化目標時固定 `1.0x`。
   - **星晶首次屬性增幅追蹤**：於 `MonState` 設置 `uint32_t stellar_boosted_mask`（使用 bits `0..18`），記錄星晶太晶後各屬性是否已消耗過首次威力加成（原屬性 `2.0x`、非原屬性 `4915/4096`；太樂巴戈斯-星晶型態永久享有加成且不消耗此遮罩）。

### 2.3 合法性 Mask（賽季規則）

```c
typedef struct {
    uint16_t species_mask_bits[SPECIES_MAX / 16];        // 512B: 物種開放遮罩
    uint64_t forme_mask_bits[SPECIES_MAX][FORME_MAX / 64]; // 32768B: 各物種型態開放遮罩
    uint16_t move_mask_bits[MOVE_MAX / 16];              // 512B: 招式開放遮罩
    uint16_t ability_mask_bits[ABILITY_MAX / 16];        // 128B: 特性開放遮罩
    uint16_t item_mask_bits[ITEM_MAX / 16];              // 256B: 道具開放遮罩
    uint8_t  ruleset_flags;                              // bit0:允許太晶, bit1:允許Mega, bit2:OTS開表, bit3:物種唯一條款, bit4:道具唯一條款
    uint8_t  restricted_limit;                           // 一級神限制數量 (如 0 / 1 / 2)
    uint8_t  bring_count;                                // 選角帶上場數 (VGC 雙打固定為 4)
    uint8_t  reserved;
} RulesetMask;  // Reg M-D 一份，新賽季僅切換 RulesetMask 與 LoRA，模型輸入維度零變動
```

### 2.4 靜態資料結構體（顯式零填充對齊，供 C 模擬與 NN 數值特徵共用）

所有結構體均於編譯期以 `_Static_assert` 鎖定 byte size，禁止隱式編譯器 padding：

```c
typedef struct {
    uint32_t magic;               // 0x504B5344 ("PKSD")
    uint32_t schema_version;      // M1 初版 = 1
    uint32_t num_dex_entries;     // SpeciesEntry 實際有效筆數
    uint32_t num_moves;           // MoveEntry 實際有效筆數 (含 ID 0)
    uint32_t num_abilities;       // AbilityEntry 實際有效筆數 (含 ID 0)
    uint32_t num_items;           // ItemEntry 實際有效筆數 (含 ID 0)
    uint32_t payload_crc32;       // Header 之後所有 payload 之 CRC32
    uint32_t reserved[9];         // 湊滿 64 bytes cache-line 對齊
} StaticDBHeader;                 // _Static_assert(sizeof(StaticDBHeader) == 64)

typedef struct {
    uint16_t dex_entry_id;        // 緊湊陣列索引 (0..DEX_ENTRY_MAX-1)
    uint16_t species_id;          // 全國圖鑑編號 (1..1025+, 0=NONE)
    uint16_t abilities[3];        // [0]=特性1, [1]=特性2, [2]=隱藏特性 (0=無)
    uint16_t mega_item_id;        // 觸發此 Mega 型態所需 Mega 石 ItemID (0=非 Mega)
    float    weight_kg;           // 體重 (kg)
    uint8_t  forme_id;            // 物種下型態序號 (0..63)
    uint8_t  types[2];            // 0..17, 無第二屬性填 TYPE_NONE (0xFF)
    uint8_t  base_stats[6];       // HP / Atk / Def / SpA / SpD / Spe
    uint8_t  gender_ratio;        // 0=全雄, 127=1:1, 254=全雌, 255=無性別
    uint8_t  species_flags;       // bit0:Restricted Legendary, bit1:Mythical, bit2:Paradox, bit3:戰鬥中限定型態 (battleOnly)
    uint8_t  reserved;
} SpeciesEntry;                   // _Static_assert(sizeof(SpeciesEntry) == 28)

typedef struct {
    uint16_t move_id;             // 全域穩定 Move ID
    uint16_t base_power;          // 基礎威力 (0=變化技或純動態威力技，後者由 on_base_power 計算)
    uint16_t effect_id;           // 指向 g_move_effects[] 分發表索引
    uint8_t  type;                // 0..19 (含 TYPE_STELLAR=18, TYPE_TYPELESS=19)
    uint8_t  category;            // 0=物理, 1=特殊, 2=變化
    uint8_t  accuracy;            // 1..100, 0=必中 (Showdown accuracy: true)
    uint8_t  pp;                  // 基礎 PP (開賽時預設依 min(64, pp * 8 / 5) 換算上限)
    int8_t   priority;            // -7..+5
    uint8_t  target;              // 目標範圍枚舉 (單體/敵方全體/全場鄰近/自身/隊友...)
    uint8_t  secondary_chance;    // 通用附加效果機率 (0..100，供 MOVE_EFF_GENERIC 驅動)
    uint8_t  secondary_arg;       // 通用附加效果參數 (異常碼或能力階級編碼)
    uint8_t  recoil_drain_pct;    // 反作用力/吸取比例編碼
    uint8_t  crit_multihit;       // bits 0..2: 要害加成階級, bits 4..7: 連擊模式
    uint32_t effect_flags;        // 招式屬性標籤位元 (接觸/守住有效/聲音/拳/咬/彈/風/切斬/波動/粉...)
    uint32_t event_mask;          // 已註冊事件 Hook 位元遮罩 (Fast-path skip)
} MoveEntry;                      // _Static_assert(sizeof(MoveEntry) == 24)

typedef struct {
    uint16_t ability_id;          // 全域穩定 Ability ID
    uint16_t effect_id;           // 指向 g_ability_effects[] 分發表索引
    uint32_t effect_flags;        // bit0:可被破格無視(breakable), bit1:不可被胃液消除(cantsuppress), bit2:不可交換
    uint32_t event_mask;          // 已註冊事件 Hook 位元遮罩 (Fast-path skip)
} AbilityEntry;                   // _Static_assert(sizeof(AbilityEntry) == 12)

typedef struct {
    uint16_t item_id;             // 全域穩定 Item ID
    uint16_t effect_id;           // 指向 g_item_effects[] 分發表索引
    uint16_t mega_species_id;     // 若為 Mega 石，對應基礎物種 ID (否則 0)
    uint8_t  mega_forme_id;       // 若為 Mega 石，進化後目標 forme_id
    uint8_t  fling_power;         // 投擲威力
    uint8_t  natural_gift_power;  // 自然之恩威力
    uint8_t  natural_gift_type;   // 自然之恩屬性 (0xFF=無)
    uint16_t item_arg;            // 通用參數 (如屬性增強對應 TypeID、樹果數值)
    uint32_t effect_flags;        // BERRY / CHOICE / MEGA_STONE / BOOSTER / ASSAULT_VEST / FOCUS_SASH / UNREMOVABLE...
    uint32_t event_mask;          // 已註冊事件 Hook 位元遮罩 (Fast-path skip)
} ItemEntry;                      // _Static_assert(sizeof(ItemEntry) == 20)
```

---

## 3. 效果系統架構：唯讀事件函式指標表 + `event_mask` 快速跳過（M2/M3）

為兼顧 Showdown 多階段事件精確度、OpenMP 多執行緒零競爭與 CPU 快取效能，**不採用巨型 `switch-case`**，亦**不在 `BattleState` 內存放任何函式指標**，改採「`.rodata` 靜態唯讀函式指標分發表 + 位元遮罩短路（Fast-Path Bitmask）」：

```c
// 事件遮罩常數 (對應 MoveEntry / AbilityEntry / ItemEntry 的 event_mask)
enum {
    EVT_ON_BASE_POWER      = 1u << 0,
    EVT_ON_MODIFY_ATK      = 1u << 1,
    EVT_ON_MODIFY_DEF      = 1u << 2,
    EVT_ON_MODIFY_SPA      = 1u << 3,
    EVT_ON_MODIFY_SPD      = 1u << 4,
    EVT_ON_MODIFY_SPE      = 1u << 5,
    EVT_ON_MODIFY_PRIORITY = 1u << 6,
    EVT_ON_MODIFY_DAMAGE   = 1u << 7,
    EVT_ON_TRY_HIT         = 1u << 8,
    EVT_ON_HIT             = 1u << 9,
    EVT_ON_AFTER_MOVE      = 1u << 10,
    EVT_ON_SWITCH_IN       = 1u << 11,
    EVT_ON_SWITCH_OUT      = 1u << 12,
    EVT_ON_RESIDUAL        = 1u << 13,
    EVT_ON_DAMAGING_HIT    = 1u << 14,
    EVT_ON_ALLY_TRY_HIT    = 1u << 15,
};

typedef struct {
    int32_t (*on_base_power)(EffectCtx* ctx, int32_t bp);
    int32_t (*on_modify_atk)(EffectCtx* ctx, int32_t atk);
    int32_t (*on_modify_def)(EffectCtx* ctx, int32_t def);
    int32_t (*on_modify_spa)(EffectCtx* ctx, int32_t spa);
    int32_t (*on_modify_spd)(EffectCtx* ctx, int32_t spd);
    int32_t (*on_modify_spe)(EffectCtx* ctx, int32_t spe);
    int8_t  (*on_modify_priority)(EffectCtx* ctx, int8_t prio);
    int32_t (*on_modify_damage)(EffectCtx* ctx, int32_t dmg); // 回傳 4096 定點倍率或修正後值
    int     (*on_try_hit)(EffectCtx* ctx);                    // 免疫/吸收/反彈/守住攔截
    void    (*on_hit)(EffectCtx* ctx);
    void    (*on_after_move)(EffectCtx* ctx);
    void    (*on_switch_in)(EffectCtx* ctx);
    void    (*on_switch_out)(EffectCtx* ctx);
    void    (*on_residual)(EffectCtx* ctx);
    void    (*on_damaging_hit)(EffectCtx* ctx, uint16_t dmg);
} EffectCallbacks;
```

設計重點：
1. **三張唯讀分發表**：`g_move_effects[]`、`g_ability_effects[]`、`g_item_effects[]` 均宣告為 `static const EffectCallbacks`，編譯入 `.rodata` 段，多執行緒完全唯讀。
2. **單指令短路跳過**：在觸發某事件（如 `EVT_ON_MODIFY_ATK`）前，先檢查 `if (entry->event_mask & EVT_ON_MODIFY_ATK)`；90% 以上無關特性/道具於暫存器比對階段直接跳過，不讀取 `EffectCallbacks` 記憶體亦不觸發間接跳轉。
3. **通用參數化處理器（`MOVE_EFF_GENERIC`）**：標準傷害＋機率異常/能力升降/反傷/吸取類招式全部指向同一個 `MOVE_EFF_GENERIC`，直接讀取 `MoveEntry` 的 `secondary_chance`、`secondary_arg`、`recoil_drain_pct`，僅特殊機制招式（拍落、守住、順風、戲法空間、太晶爆發、擊掌奇襲、拋下狠話等）獨立實作 callback。

---

## 4. 對戰狀態結構體與 Volatile 位元配置表（M3）

### 4.1 `volatile_flags` 64-bit 分區位元配置表

將單一位元布林狀態統一收斂於 `uint64_t volatile_flags`，依生命週期切為三個固定區段，實現**單指令批次清除**：

- **區段 A — 回合末自動清除（Bits `0..23`，`VOL_MASK_TURN = 0x0000000000FFFFFFULL`）**
  回合結束階段只需執行 `mon->volatile_flags &= ~VOL_MASK_TURN;`：

| Bit | 常數名稱 | 語意與 VGC 關鍵判定 |
|---|---|---|
| 0 | `VOL_PROTECT` | 標準守住 / 看穿 |
| 1 | `VOL_SPIKY_SHIELD` | 尖刺防守（接觸扣攻方 1/8 最大 HP） |
| 2 | `VOL_BANEFUL_BUNKER` | 碉堡（接觸使攻方中毒） |
| 3 | `VOL_BURNING_BULWARK` | 灼熱壁壘（阻擋攻擊技，接觸使攻方灼傷） |
| 4 | `VOL_SILK_TRAP` | 線阱（阻擋攻擊技，接觸降攻方速度 1 階） |
| 5 | `VOL_ENDURE` | 挺住（本回合致命傷保留 1 HP） |
| 6 | `VOL_FLINCH` | 畏縮（本回合未行動前觸發則跳過出招） |
| 7 | `VOL_FOLLOW_ME` | 看我嘛引導（無視草系與防塵護目鏡） |
| 8 | `VOL_RAGE_POWDER` | 憤怒粉引導（草系、防塵特性、防塵護目鏡免疫引導） |
| 9 | `VOL_HELPING_HAND` | 幫助增幅（威力 `1.5x`） |
| 10 | `VOL_HELPING_HAND_2` | 雙重幫助疊加（配合號令時 `2.25x`） |
| 11 | `VOL_ROOST` | 羽棲（本回合暫時失去飛行屬性） |
| 12 | `VOL_MOVED_THIS_TURN` | 本回合已完成行動 |
| 13 | `VOL_DAMAGED_THIS_TURN` | 本回合已受招式傷害（供雪崩/報復/雙倍奉還判定） |
| 14 | `VOL_INSTRUCTED` | 本回合已被號令過 |
| 15 | `VOL_QUASHED` | 延後（強制移至本回合行動佇列末尾） |
| 16 | `VOL_AFTER_YOU` | 您先請（強制提至下一個行動） |
| 17 | `VOL_MAGIC_COAT` | 魔法反射生效中 |
| 18 | `VOL_POWDER` | 粉塵狀態（使用火系招式自爆扣 1/4） |
| 19 | `VOL_BEAK_BLAST_CHARGE` | 鳥嘴加農砲蓄力中（受接觸攻擊使攻方灼傷） |
| 20 | `VOL_FOCUS_PUNCH_CHARGE` | 真氣拳蓄力中（受攻擊則失手） |
| 21..23 | *Reserved* | 預留單回合旗標 |

- **區段 B — 換下場自動清除（Bits `24..55`，`VOL_MASK_SWITCH = 0x00FFFFFFFF000000ULL`）**
  換手離場時執行 `mon->volatile_flags &= ~VOL_MASK_SWITCH;` 並將 `VolatileCounters` 清零：

| Bit | 常數名稱 | 語意與對應計數器 |
|---|---|---|
| 24 | `VOL_CONFUSION` | 混亂中（剩餘回合見 `vol.confusion_turns`） |
| 25 | `VOL_TAUNT` | 挑釁中（剩餘回合見 `vol.taunt_turns`） |
| 26 | `VOL_ENCORE` | 再來一次（回合與槽位見 `vol.encore_info`） |
| 27 | `VOL_DISABLE` | 定身法（回合與槽位見 `vol.disable_info`） |
| 28 | `VOL_SUBSTITUTE` | 替身在場（剩餘血量見 `vol.substitute_hp`） |
| 29 | `VOL_LEECH_SEED` | 寄生種子（受益敵方槽位見 `vol.boosted_stat_info`） |
| 30 | `VOL_PERISH_SONG` | 滅亡之歌倒數中（計數見 `vol.perish_yawn`） |
| 31 | `VOL_YAWN` | 哈欠睡意中（計數見 `vol.perish_yawn`） |
| 32 | `VOL_PARTIAL_TRAP` | 旋渦/流沙地獄等束縛中（回合見 `vol.trap_throat_syrup`） |
| 33 | `VOL_TRAPPED` | 黑色目光/踩影等無法換下（幽靈系免疫） |
| 34 | `VOL_SALT_CURE` | 鹽醃（回合末扣 1/8；當前屬性含鋼或水則扣 1/4） |
| 35 | `VOL_CURSE` | 幽靈系詛咒（回合末扣 1/4） |
| 36 | `VOL_SYRUP_BOMB` | 糖漿炸彈（回合末降速，計數見 `vol.trap_throat_syrup`） |
| 37 | `VOL_THROAT_CHOP` | 地獄突刺（禁止聲音招式，計數見 `vol.trap_throat_syrup`） |
| 38 | `VOL_TORMENT` | 無理取鬧（禁止連續使用與 `vol.last_move_id` 相同招式） |
| 39 | `VOL_IMPRISON` | 封印（敵方禁止使用此寶可夢持有的招式） |
| 40 | `VOL_DESTINY_BOND` | 同命生效中 |
| 41 | `VOL_DESTINY_BOND_STALE` | 上次成功發動過同命（防止連續兩回合成功） |
| 42 | `VOL_GLAIVE_RUSH` | 巨劍突擊破綻（下次行動前受擊必中且 `2.0x` 傷害） |
| 43 | `VOL_PROTOSYNTHESIS` | 古代活性加成生效中（加成項與是否消耗能量見 `vol.boosted_stat_info`） |
| 44 | `VOL_QUARK_DRIVE` | 夸克充能加成生效中（同上） |
| 45 | `VOL_FLASH_FIRE` | 引火生效中（火系招式威力 `1.5x`） |
| 46 | `VOL_UNBURDEN` | 輕裝生效中（失去道具且未獲得新道具時速度 `2.0x`） |
| 47 | `VOL_FOCUS_ENERGY` | 聚氣（要害率 +2 階） |
| 48 | `VOL_CHARGED` | 充電（下次電系招式威力 `2.0x`） |
| 49 | `VOL_GASTRO_ACID` | 胃液（特性無效化） |
| 50 | `VOL_SMACK_DOWN` | 擊落接地狀態 |
| 51 | `VOL_MUST_RECHARGE` | 破壞光線類下回合強制僵直 |
| 52 | `VOL_SEMI_INVULNERABLE` | 飛翔/潛水/挖洞/暗影潛襲半無敵蓄力回合 |
| 53 | `VOL_TANTRUM_BOOST` | 上回招式失敗/落空（本回跺腳/洩憤威力翻倍） |
| 54 | `VOL_COMMANDER_ACTIVE` | 發號施令合體狀態（米立龍躲入吃吼霸口中 / 吃吼霸不可換下） |
| 55 | `VOL_TYPELESS_LOST` | 燃盡 / 雙重電擊失去原屬性（換下場自動恢復） |

- **區段 C — 整場對局個體永久旗標（Bits `56..63`，`VOL_MASK_PERSIST = 0xFF00000000000000ULL`）**
  換下場**不清除**，跟隨該個體直至對局結束：

| Bit | 常數名稱 | 語意 |
|---|---|---|
| 56 | `MON_PERM_TERA` | 該個體已太晶化 |
| 57 | `MON_PERM_MEGA` | 該個體已 Mega 進化 |
| 58 | `MON_PERM_ATE_BERRY` | 本場曾吃過樹果（供飽嗝 Belch 全場解鎖判定） |
| 59 | `MON_PERM_CUD_CHEW_PENDING` | 反芻特性待下回合末再次發動樹果效果 |
| 60 | `MON_PERM_ONCE_ABILITY_USED` | 每場僅觸發一次之特性已發動（如甘露糖漿/強大氣場） |
| 61 | `MON_PERM_BOOSTER_USED` | 已觸發過驅勁能量 |
| 62 | `MON_PERM_ILLUSION_BROKEN` | 幻覺已破除 |
| 63 | `MON_PERM_FAINTED` | 已瀕死 |

### 4.2 多位元易變計數器與完整 `BattleState` 結構體

```c
typedef struct {
    uint16_t substitute_hp;       // 0=無替身, >0 為替身剩餘 HP
    uint16_t last_move_id;        // 上次施放招式 ID (供再來一次/定身法/血月/巨力錘/無理取鬧判定)
    uint8_t  active_turns;        // 在場經過回合數 (0=本回剛上場，供擊掌奇襲/迎頭一擊合法性判定)
    uint8_t  protect_streak;      // 連續守住/廣域防守/快速防守/挺住次數 (成功率 1 / 3^n)
    uint8_t  locked_move_slot;    // 講究道具/一猩一意/逆鱗鎖定招式槽位 (0..3, 0xFF=未鎖定)
    uint8_t  boosted_stat_info;   // bits 0..2: 古代活性/夸克充能能力索引, bit 3: 驅勁能量觸發, bits 4..5: 寄生種子吸取槽
    uint8_t  confusion_turns;     // 混亂剩餘回合 (0..5)
    uint8_t  taunt_turns;         // 挑釁剩餘回合 (0..4)
    uint8_t  encore_info;         // bits 0..2: 剩餘回合 (0..4), bits 4..5: 鎖定招式槽 (0..3)
    uint8_t  disable_info;        // bits 0..2: 剩餘回合 (0..5), bits 4..5: 禁用招式槽 (0..3)
    uint8_t  perish_yawn;         // bits 0..2: 滅歌倒數 (0=無, 4..1), bits 4..5: 哈欠倒數 (0=無, 2..1)
    uint8_t  trap_throat_syrup;   // bits 0..2: 束縛回合, bits 3..4: 地獄突刺回合, bits 5..7: 糖漿炸彈回合
    uint8_t  thrash_charge_info;  // bits 0..1: 逆鱗類剩餘回合, bits 2..4: 蓄力目標槽位
    uint8_t  cud_chew_berry_arg;  // 反芻待重播之樹果參數
} VolatileCounters;               // _Static_assert(sizeof(VolatileCounters) == 16)

typedef struct {
    uint16_t species_id;
    uint16_t item_id;
    uint16_t ability_id;
    uint16_t moves[4];
    uint8_t  forme_id;
    uint8_t  level;               // VGC 標準為 50
    uint8_t  evs[6];              // 單位 EV/4 (0..63，對應原始 EV 0..252)
    uint8_t  ivs[6];              // 0..31
    uint8_t  nature_id;           // 0..24
    uint8_t  tera_type;           // 0..18 (含 TYPE_STELLAR=18)
    uint8_t  happiness;
    uint8_t  gender;
} MonConfig;                      // 開賽前固定配置

typedef struct {
    MonConfig        cfg;
    uint16_t         current_species_id;
    uint8_t          current_forme_id;     // 支援 Mega 進化 / 海豚俠 / 太樂巴戈斯變身
    uint8_t          current_types[2];     // 支援森林詛咒/浸水/太晶/燃盡動態屬性
    uint16_t         current_ability_id;   // 支援特性互換/化學變化氣體/木乃伊
    uint16_t         current_item_id;      // 支援拍落/戲法/消耗道具 (0=無道具)
    uint16_t         max_hp;
    uint16_t         hp;
    uint16_t         stats[6];             // 當前型態基礎實算能力值 (HP/Atk/Def/SpA/SpD/Spe)
    int8_t           boosts[7];            // Atk/Def/SpA/SpD/Spe/Acc/Eva (-6..+6)
    uint8_t          status;               // 異常狀態旗標 + 睡眠計數
    uint8_t          pp[4];                // 4 招剩餘 PP
    uint32_t         stellar_boosted_mask; // 星晶太晶已消耗首次增幅之屬性遮罩 (bits 0..18)
    uint64_t         volatile_flags;       // 64-bit 三分區狀態旗標
    VolatileCounters vol;                  // 16B 多位元易變計數器 (換下場一鍵清零)
} MonState;

typedef struct {
    uint8_t  tailwind_turns;
    uint8_t  reflect_turns;
    uint8_t  light_screen_turns;
    uint8_t  aurora_veil_turns;
    uint8_t  safeguard_turns;
    uint8_t  mist_turns;
    uint8_t  hazard_flags;        // 隱形岩 / 撒菱層數(2b) / 毒菱層數(2b) / 黏黏網
    uint8_t  side_turn_flags;     // 單回合陣營狀態：廣域防守 / 快速防守 / 戲法防守 / 隊友已陣亡加成等
    uint8_t  team_mechanic_flags; // bit0: 本隊已使用太晶化, bit1: 本隊已使用 Mega 進化
    uint8_t  selected_order[4];   // Team Preview 6 選 4 帶出之隊伍索引 (0..5)
    uint8_t  reserved[3];         // 湊滿 16 bytes（SideState == 16）
} SideState;

typedef struct {
    uint8_t  weather;             // NONE / SUN / RAIN / SAND / SNOW / HARSH_SUN / HEAVY_RAIN / STRONG_WINDS
    uint8_t  weather_turns;
    uint8_t  terrain;             // NONE / ELECTRIC / GRASSY / PSYCHIC / MISTY
    uint8_t  terrain_turns;
    uint8_t  trick_room_turns;
    uint8_t  gravity_turns;
    uint8_t  magic_room_turns;
    uint8_t  wonder_room_turns;
} FieldState;

typedef struct {
    MonState   mons[2][6];            // [side][team_idx 0..5]
    int8_t     active_slots[2][2];    // 場上左/右位置對應之 team_idx (0..5, -1=空位/已倒下無後備)
    SideState  sides[2];
    FieldState field;
    uint16_t   turn;
    uint16_t   revealed_moves[2][6];  // 每隻寶可夢各 4 招是否已揭露 (bits 0..3) + 道具/特性/太晶揭露旗標 (bits 4..7)
    PCG32_Rng  rng;
    uint8_t    phase;                 // TEAM_PREVIEW / TURN_ACTION / FORCE_SWITCH / GAME_OVER
    uint8_t    game_over;
    int8_t     winner;                // -1=未分勝負/平手, 0=Side A, 1=Side B
    uint8_t    reserved;
} BattleState;
```

設計要點：
- `BattleState` 純值語意（約 1.3 KB）、無任何內部指標，直接支援 `memcpy`、無狀態展開與 OpenMP 執行緒私有堆疊分配。
- `revealed_moves` 原生追蹤 CTS 揭露進度（招式、道具、特性、太晶屬性），供 C 層特徵編碼器直接匯出不完全資訊觀測。

---

## 5. 傷害計算設計（M2，最高風險項 — 公式移植，非自行發明）

### 5.1 設計原則：以現成權威計算機為唯一真理來源

Gen 9 傷害公式已有完全開源且最權威的實作——Smogon 官方 **`@smogon/calc`**（`calc/src/mechanics/gen789.ts`）與 Showdown 引擎（`sim/battle-actions.ts`）。本專案**不自行重推公式**，而是：

1. **執行期（C）**：將上述開源源碼 1:1 轉譯為 `sim/src/damage.c` 的 C11 程式碼——原始碼已固定每個修正的套用順序與取整方式，移植即可、不會漏細節。
2. **測試期（Node.js Oracle）**：由 `data/scripts/gen_calibration_cases.mjs` 直接 `require` 現成 `@smogon/calc` / Showdown 引擎，批次產出黃金案例（含全 16 段亂數精確傷害），作為 `test_damage.c` 的標準答案，確保鐵則 #5「整數誤差容忍 = 0」。

> **為何不在執行期呼叫 JS 計算機**：自我對弈/演化組隊需每秒數十萬次傷害計算，跨語言呼叫 Node.js 會慢 100–1000 倍，故執行期一律走 C。

### 5.2 核心：4096 定點數（Fixed-Point）+ 逐階段獨立取整

自製模擬器常與 Showdown 差 1–2 HP，根因是全程 `float` 連乘。寶可夢與 Showdown 內部實際採 **`4096` 定點倍率 + 每步獨立整數取整**，`damage.c` 嚴格照搬：

```c
// 寶可夢官方取整規則：倍率以 4096 為分母，餘數 <= 2048 向下捨去，> 2048 進位（非四捨五入）
static inline int32_t apply_mod(int32_t val, int32_t mod_4096) {
    return ((val * mod_4096) + 2048) / 4096;  // 對應 Showdown Battle.round()
}
```

常用定點常數：`1.5x = 6144`、生命寶珠 `1.3x ≈ 5324`、星晶非本系 `1.2x ≈ 4915`、雙打牆 `2732`、災禍降能力 `3072/4096`、場地/屬性增強依表。

### 5.3 嚴格固定流水線（階段順序不可對調，與 Showdown 逐階段對齊）

1. **Step 1 — 基礎威力（Base Power）**：招式表威力（或動態威力 Hook：拍落、重磅衝撞、太晶爆發、電球等）→ 鏈式套用特性/道具/場地/幫助 → `apply_mod` 取整。（太晶化且威力 < 60 且非連擊/先制等例外，於此步補至 60。）
2. **Step 2 — 有效攻防（Atk / Def）**：能力階級（要害時忽略攻方負階與守方正階）→ 災禍四神獸降能力 → 天氣防禦加成（雪天冰系物防 / 沙暴岩系特防 `1.5x`）→ 攻防特性與道具（大力士、古代活性/夸克充能、講究頭帶、突擊背心）。
3. **Step 3 — 主幹整數截斷公式**：
   ```
   base = floor( floor( floor( (2*Level/5 + 2) * Power * Atk / Def ) / 50 ) ) + 2
   ```
   （每層 `floor` 為獨立整數除法，禁止合併。）
4. **Step 4 — 後段逐項獨立取整（順序嚴格固定）**：
   雙打分散 `3072/4096` → 天氣加成/減半 → 擊中要害 `1.5x` → **亂數骰點 `× (85..100) / 100`（整數除法）** → STAB / 太晶 / 星晶加成 → 屬性相剋位移 → 灼傷物攻減半 → 最終減傷/增傷（雙牆、多重鱗片、達人帶、生命寶珠）→ 非免疫保底 1 HP。
5. **道具/特性以 Hook 掛載，不改主公式**：講究眼鏡、屬性增強石、猛火、破格、厚脂肪等透過第 3 節 `.rodata` 函式指標表 + `event_mask`，在 Step 1/2/4 掛對應 4096 倍率，僅觸發實際使用者。

### 5.4 雙介面輸出（`damage.h`）：高速模擬 + 實戰斬殺線精算

```c
// 介面 A — 一次展開全 16 段亂數（供 Expectimax/MCTS 與斬殺線精算，如「13/16 確一」）
void damage_calc_all_rolls(const DamageInput* in, uint16_t out_damage[16]);

// 介面 B — 單一亂數骰點（一般 sim_step 由 PCG32 骰 roll_idx 0..15）
uint16_t damage_calc_roll(const DamageInput* in, uint8_t roll_idx);

// 介面 C — 校準用：回傳給定 roll 的確定值，供 test_damage 比對 Oracle
```

- Step 1 至要害前只算一次，介面 A 僅在最後展開 `85..100` 共 16 個亂數的**精確整數傷害陣列**，AI 因此能直接判斷斬殺機率與文柚果血線，無需隨機抽樣。

---

## 6. 傷害校準與 Replay 資料取得管線（M2/M3）

### 6.1 雙軌校準架構（解耦「整數零誤差校準」與「線上 Replay 限流爬取」）

Showdown 公開 Replay 僅記錄敵我 HP 百分比（如 `43/100`）且隱藏雙方 EV/IV 與每擊亂數種子，單靠公開 Replay **無法驗證整數零誤差**。因此採雙軌管線：

1. **軌道 A — 本機 Showdown Engine Oracle（M2/M3 整數零誤差校準主力，零網路請求）**：
   - 於開發環境固定 `smogon/pokemon-showdown` 指定 commit 版本，由 `data/scripts/gen_calibration_cases.mjs` 在本機呼叫 Showdown 原生 `Dex` / `Battle` 引擎（及 `@smogon/calc`），批次產出 `sim/tests/cases/*.json`。
   - 每個傷害校準案例給定精確雙方 `MonConfig`、場地/能力階級/狀態，並輸出全部 16 段亂數（`85..100`）對應之**精確整數傷害陣列 `expected_damage[16]`**。
   - **零 API 速率限制**，本機 5 秒內可生成上萬筆邊界案例，C 端 `test_damage.c` 逐點比對 `actual[r] == expected[r]`（誤差容忍 = 0）。
   - M3 同理透過本機 Showdown `BattleStream` 給定固定 PRNG seed 與雙方指令序列，匯出每回合結束之精確 HP、能力階級、場地計數與行動先後順序作為狀態校準黃金基準。

2. **軌道 B — Showdown Replay API 禮貌爬蟲管線（M3 實戰覆蓋率統計 & Phase 2 BC 資料集）**：
   - **天梯種子檢索法（突破全站搜尋翻頁上限）**：先透過 `https://pokemonshowdown.com/ladder/{format}.json` 取得該賽季 Top 500 玩家 ID，再以 `https://replay.pokemonshowdown.com/search.json?user={user}&format={format}&page={p}` 分頁檢索高分段（1700–1950+）對局 ID，最後抓取 `https://replay.pokemonshowdown.com/{id}.json`。
   - **嚴格速率限制與防封鎖規範（`data/scripts/crawl_replays.py`）**：
     - **單執行緒限流（Token Bucket）**：`search.json` 與 `{id}.json` 全程限制 `concurrency = 1`，每次請求間隔 **`1.0 ~ 1.4 秒`**（`0.9s + random(0.1, 0.5)` jitter），禁止併發突發請求。
     - **SQLite 本地索引去重與斷點續抓**：以 `data/raw/replay_index.sqlite` 記錄已下載之 `replay_id`、賽制、分數、是否含 `|showteam|`（OTS 標記）與爬蟲游標；已存在之 ID 絕不重複請求，中斷後重跑可無縫續抓。
     - **退避重試（Exponential Backoff）**：遇 HTTP `429` 或 `5xx` 時優先遵守 `Retry-After` header；若無 header 則按 `5s → 15s → 45s → 120s` 指數退避（最多 5 次），連續觸發限流則安全存檔退出。
     - **壓縮儲存**：原始 JSON 以 `.jsonl.zst`（或 `.json.gz`）分塊落盤於 `data/raw/replays/`，節省本機 SSD 空間。

---

## 7. C API 與 C 層 NN 觀測特徵編碼（M4）

### 7.1 決策結論：NN 觀測特徵編碼統一置於 C 層（`sim/src/encode.c`）

1. **零訓練/部署特徵漂移（Zero Train-Serve Skew）**：BC 資料集轉換（Phase 2）、雲端 NFSP/PSRO 自我對弈（Phase 3）、本機演化組隊與 Showdown 實戰 ONNX 推理（Phase 4）100% 呼叫同一套 C 函式 `sim_encode_observation`，徹底杜絕 Python 與 C 兩套正規化/遮罩實作不一致。
2. **突破 Python GIL 瓶頸**：`sim_encode_batch` 以 OpenMP 平行將大批 `BattleState` 直接寫入連續的 `int32_t`（全圖鑑 ID）與 `float`（連續數值特徵 + Multi-hot 標籤）緩衝區，Python `bindings/` 以 `numpy.frombuffer` 零拷貝對接 PyTorch 與 ONNX Runtime。
3. **原生 OTS / CTS 雙模式支援**：由 `is_ots` 參數控制——`is_ots = 1` 時輸出對手完整配置；`is_ots = 0` 時依據 `s->revealed_moves` 自動將對手未揭露之道具、特性、太晶屬性與未出招欄位遮蔽為 `ID = 0 (HIDDEN)`，並隱藏對手精確 EV 實算能力值（僅輸出種族值與等級推算基準區間）。
4. **Schema 版本鎖定**：於 `encode.h` 定義 `#define SIM_OBS_SCHEMA_VERSION 1`，寫入處理後訓練集標頭與 `.onnx` custom metadata，載入時強制驗證版本一致。

### 7.2 對外 C API 簽名（`extern "C"`）

```c
int  sim_init(const char* static_db_path, const RulesetMask* mask);
void sim_reset(uint64_t seed, const MonConfig team_a[6], const MonConfig team_b[6],
               BattleState* out);
void sim_legal_actions(const BattleState* s, uint8_t side, ActionMask* out);
void sim_step(BattleState* s, uint16_t action_a, uint16_t action_b);

// 觀測編碼 API（供 PyTorch 訓練與本機 ONNX Runtime 共用）
void sim_encode_observation(const BattleState* s, uint8_t perspective_side,
                            uint8_t is_ots, const CrossGameContext* bo3_ctx,
                            EncodedObservation* out);
void sim_encode_batch(const BattleState* states, const uint8_t* perspective_sides,
                      uint8_t is_ots, int n, EncodedObservation* out_batch); // OpenMP

// 高吞吐平行模擬 API（供演化組隊 GA 與基準測試使用）
int  sim_rollout_batch(const MonConfig* teams_a, const MonConfig* teams_b,
                       uint64_t base_seed, int n_games, RolloutResult* out); // OpenMP
```

---

## 8. 里程碑驗收與分工

| 里程碑 | 交付物 | 驗證方式 |
|---|---|---|
| **M1** | `ids.h` / `staticdb.h` / `state.h`（骨架）+ `staticdb.c` + `data/scripts/` 靜態表產生管線 + `test_staticdb.c` | `registry_lock.json` 與 `staticdb.bin` 筆數對齊 Showdown 官方資料；`_Static_assert` 全部通過；`c-sim-verifier` 編譯與 ASAN/UBSAN 零錯誤 |
| **M2** | `rng.h/.c` + `damage.h/.c` + `effects.h`（傷害相關 Hook）+ `test_damage.c` + 本機 Oracle 案例產生腳本 | `c-sim-verifier`：Reg M-D Top 100 招式 + 全 19 屬性（含星晶）+ 道具/特性/場地組合全部 16 段亂數整數零誤差 PASS |
| **M3** | `turn.c` + `effects.c` + `test_turn.c` | 速度線/優先度/守住連發衰減/太晶化/Mega 進化/異常與易變狀態測試全數 PASS；與本機 Showdown 同種子多回合對局狀態一致 |
| **M4** | `encode.h/.c` + `api.h/.c` + `bindings/` + `bench_throughput.c` | 單機 8 執行緒 OpenMP 吞吐量 ≥ 數千場/秒；Python zero-copy 讀寫與觀測編碼驗證通過；ASAN/UBSAN 乾淨 |

---

## 9. M1 動工規格（Build Agent 直接執行交付清單）

Build Agent 進入 M1 時，請嚴格依下列清單順序實作，完成後交由 `c-sim-verifier` 驗收：

### 9.1 資料管線交付物（`data/`）

1. **`data/scripts/extract_showdown_dex.mjs` + `data/scripts/build_static_db.py`**
   - 以官方 `smogon/pokemon-showdown` 資料為唯一上游（記錄上游 commit SHA 於 `data/static/manifest.json`），嚴禁手刻任何數值。
   - 自動處理 Showdown `pokedex.ts` / `moves.ts` / `abilities.ts` / `items.ts` 的型態繼承（如 `baseSpecies`、`inherit: true`、Mega 石對應關係）。
   - **穩定 ID 鎖定機制**：
     - 若 `data/static/registry_lock.json` 不存在，建立初版確定性編號（`0 = NONE`，Species 用全國圖鑑 `num`，Forme 用該物種內型態穩定序號 `0..K`，Move/Ability/Item 依 `num > 0` 優先再依 canonical ID 字典序編號）。
     - 若 `registry_lock.json` 已存在，**100% 保留既有映射**，僅將新出現條目追加於 `max_id + 1`；若任何條目超出 `SPECIES_MAX / FORME_MAX / MOVE_MAX / ABILITY_MAX / ITEM_MAX` 則直接報錯終止。
2. **自動產出之靜態檔案（存於 `data/static/`）**
   - `registry_lock.json`：Species+Forme / Move / Ability / Item 的永久 ID 鎖定表。
   - `species.csv`、`moves.csv`、`abilities.csv`、`items.csv`：人類可讀檢視表（供除錯與資料審計）。
   - `ruleset_reg_md.json` + `ruleset_reg_md.bin`：Reg M-D 賽季合法性 `RulesetMask`（初版若 Reg M-D 完整白名單待微調，支援由配置檔匯入開放名單並預設產生標準 VGC 測試 Mask 與全開放 `ruleset_all_dex.bin`）。
   - `staticdb.bin`：供 C 端直接 `fread` 載入之二進位檔，結構順序固定為：
     1. `StaticDBHeader`（64B，含 magic `"PKSD"`、`schema_version = 1`、各表筆數與 `payload_crc32`）
     2. `uint16_t species_forme_offset[SPECIES_MAX]`（8192B）+ `uint8_t species_forme_count[SPECIES_MAX]`（4096B）
     3. `SpeciesEntry dex_entries[num_dex_entries]`（每筆 28B）
     4. `MoveEntry moves[num_moves]`（每筆 24B）
     5. `AbilityEntry abilities[num_abilities]`（每筆 12B）
     6. `ItemEntry items[num_items]`（每筆 20B）
     7. `uint8_t type_chart_q2[20][20]`（400B，以定點數編碼：`0 = 0x`、`2 = 0.5x`、`4 = 1x`、`8 = 2x`）

### 9.2 C 模擬器骨架交付物（`sim/`）

1. **`sim/include/ids.h`**
   - 定義上限常數：`SPECIES_MAX (4096)`、`FORME_MAX (64)`、`DEX_ENTRY_MAX (4096)`、`MOVE_MAX (4096)`、`ABILITY_MAX (1024)`、`ITEM_MAX (2048)`、`TYPE_MAX (32)`。
   - 定義 `TypeID` 枚舉（`TYPE_NORMAL = 0` .. `TYPE_FAIRY = 17`, `TYPE_STELLAR = 18`, `TYPE_TYPELESS = 19`, `TYPE_NONE = 0xFF`）。
   - 定義 `MoveCategory`、`MoveTarget`、`StatusFlags`、`MoveEffectFlags`、`AbilityEffectFlags`、`ItemEffectFlags`、`EventMask`、`VolatileFlags`（含 `VOL_MASK_TURN`、`VOL_MASK_SWITCH`、`VOL_MASK_PERSIST` 與全部已分配 bit 常數）。
2. **`sim/include/rng.h` & `sim/src/rng.c`**
   - 實作確定性 `PCG32_Rng`（`pcg32_seed`、`pcg32_next`、`pcg32_bounded`），不含任何全域可變狀態。
3. **`sim/include/staticdb.h` & `sim/src/staticdb.c`**
   - 定義第 2.3 / 2.4 節之 `StaticDBHeader`、`SpeciesEntry`、`MoveEntry`、`AbilityEntry`、`ItemEntry`、`RulesetMask`，每個結構體附帶 `_Static_assert(sizeof(...) == ...)`。
   - 實作載入與查詢 API：
     - `int staticdb_load(const char* bin_path, StaticDB* out_db);`（驗證 magic、schema_version、檔案長度與 CRC32）
     - `void staticdb_free(StaticDB* db);`
     - `const SpeciesEntry* staticdb_get_species(const StaticDB* db, uint16_t species_id, uint8_t forme_id);`
     - `const MoveEntry* staticdb_get_move(const StaticDB* db, uint16_t move_id);`
     - `const AbilityEntry* staticdb_get_ability(const StaticDB* db, uint16_t ability_id);`
     - `const ItemEntry* staticdb_get_item(const StaticDB* db, uint16_t item_id);`
     - `bool ruleset_is_legal_mon(const RulesetMask* mask, const MonConfig* cfg);`
4. **`sim/include/state.h`**
   - 落地第 4.2 節之 `VolatileCounters`、`MonConfig`、`MonState`、`SideState`、`FieldState`、`BattleState` 結構體與 `_Static_assert` 對齊檢查，確保 M2/M3 無須推翻重改 ABI。
5. **建置腳本與 M1 單元測試（`sim/Makefile` + `sim/tests/test_staticdb.c`）**
   - `sim/Makefile` 支援 Windows MinGW-w64 / Clang 與 Linux GCC：
     - `make test`（`-std=c11 -O3 -fopenmp -Wall -Wextra -Werror`）
     - `make sanitize`（`-std=c11 -O1 -g -fsanitize=address,undefined -Wall -Wextra -Werror`）
   - `sim/tests/test_staticdb.c` 必測項目：
     1. 成功載入 `data/static/staticdb.bin` 且 CRC32 校驗通過；損毀 byte 時必須回傳錯誤碼。
     2. 驗證總筆數與 `data/static/manifest.json` 記錄完全一致（全國圖鑑 ≥ 1025 種、招式 ≥ 900+、特性 ≥ 300+、道具 ≥ 500+）。
     3. 抽樣黃金斷言（Golden Assertions）：
        - 基礎物種與多型態查詢：如武道熊師-一擊流 `(892, 0)` vs 連擊流 `(892, 2)`（`(892, 1)` 為超極巨化型態）、噴火龍 `(6, 0)` vs Mega X/Y、厄詭椪四面具型態、太樂巴戈斯三型態之屬性、種族值與體重完全正確。
        - 招式查詢：守住（優先度 `+4`）、擊掌奇襲（優先度 `+3`、接觸技）、神速（`+2`）、戲法空間（`-7`）、太晶爆發、星晶相關招式欄位正確。
        - 相剋表查詢：含免疫（`0`）、減半（`2`）、等倍（`4`）、雙倍（`8`）與 `TYPE_STELLAR (18)` 邊界不越界。
        - `PCG32_Rng` 同 seed 連續輸出 1000 次亂數完全可重現。

### 9.3 M1 完成判定準則（Definition of Done）

- [ ] 執行 `python data/scripts/build_static_db.py` 從無到有一次產出 `data/static/` 全部檔案，連續執行兩次 `registry_lock.json` ID 零變動。
- [ ] `c-sim-verifier` 執行 `gcc -std=c11 -O3 -fopenmp -Wall -Wextra -Werror` 零警告通過，`test_staticdb` 全數 PASS。
- [ ] `c-sim-verifier` 執行 `-fsanitize=address,undefined` 零記憶體洩漏與零未定義行為。
