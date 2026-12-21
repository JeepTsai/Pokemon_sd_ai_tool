/*
 * staticdb.h — 靜態資料庫結構體與載入 API（M1）
 *
 * 資料來源：data/static/staticdb.bin（由 data/scripts/build_static_db.py 自動產生）。
 * 所有結構體佈局以 _Static_assert 鎖定大小，必須與 build_static_db.py 的
 * struct.pack 格式逐欄位一致（little-endian、無隱式 padding）。
 */
#ifndef SIM_STATICDB_H
#define SIM_STATICDB_H

#include <stdint.h>
#include <stddef.h>
#include <stdbool.h>
#include "ids.h"
#include "state.h"

#ifdef __cplusplus
extern "C" {
#endif

#define STATICDB_MAGIC     0x504B5344u  /* "PKSD" */
#define STATICDB_SCHEMA    2u   /* 2：MoveEntry 28B（effect_arg2/arg3，M3c-4） */
#define STATICDB_HEADER_SIZE 64u

/* ------------------------------------------------------------------------- */
/* 二進位檔頭（64 bytes，cache-line 對齊）                                     */
/* ------------------------------------------------------------------------- */
typedef struct {
    uint32_t magic;            /* 0x504B5344 "PKSD" */
    uint32_t schema_version;   /* 1 */
    uint32_t num_dex_entries;  /* SpeciesEntry 實際筆數 */
    uint32_t num_moves;        /* MoveEntry 筆數（含 ID 0） */
    uint32_t num_abilities;    /* AbilityEntry 筆數（含 ID 0） */
    uint32_t num_items;        /* ItemEntry 筆數（含 ID 0） */
    uint32_t payload_crc32;    /* header 之後全部 payload 之 CRC-32 (IEEE) */
    uint32_t reserved[9];
} StaticDBHeader;

_Static_assert(sizeof(StaticDBHeader) == 64, "StaticDBHeader must be 64 bytes");

/* ------------------------------------------------------------------------- */
/* 物種（28 bytes）                                                            */
/* ------------------------------------------------------------------------- */
typedef struct {
    uint16_t dex_entry_id;     /* 緊湊陣列索引 */
    uint16_t species_id;       /* 全國圖鑑編號 (1..1025+) */
    uint16_t abilities[3];     /* [0]=特性1 [1]=特性2 [2]=隱藏特性 (0=無) */
    uint16_t mega_item_id;     /* 觸發此 Mega 型態之 Mega 石 ItemID (0=非 Mega) */
    float    weight_kg;
    uint8_t  forme_id;         /* 物種下型態序號 (0..63) */
    uint8_t  types[2];         /* 0..17；無第二屬性 = TYPE_NONE (0xFF) */
    uint8_t  base_stats[STAT_COUNT]; /* HP/Atk/Def/SpA/SpD/Spe */
    uint8_t  gender_ratio;     /* 0=全雄, 254=全雌, 255=無性別, 其餘=round(M*254) */
    uint8_t  species_flags;    /* SPECIES_FLAG_*（bit0:Restricted, bit1:Mythical, bit2:Paradox, bit3:battle-only, bit4:NFE） */
    uint8_t  hp_fixed;         /* 物種固定 HP 覆寫（Shedinja maxHP=1；0=無） */
} SpeciesEntry;

_Static_assert(sizeof(SpeciesEntry) == 28, "SpeciesEntry must be 28 bytes");

/* ------------------------------------------------------------------------- */
/* 招式（28 bytes）                                                            */
/* ------------------------------------------------------------------------- */
typedef struct {
    uint16_t move_id;
    uint16_t base_power;       /* 0 = 變化技或動態威力技（由 on_base_power 計算） */
    uint16_t effect_id;        /* 指向 g_move_effects[]（M3 turn 管線） */
    uint8_t  type;             /* TypeID 0..19 / TYPE_NONE */
    uint8_t  category;         /* MoveCategory */
    uint8_t  accuracy;         /* 1..100；0 = 必中 */
    uint8_t  pp;
    int8_t   priority;         /* -7..+5 */
    uint8_t  target;           /* MoveTarget */
    uint8_t  secondary_chance; /* 0..100 */
    uint8_t  secondary_arg;    /* bits0..2 異常碼; bits4..6 能力索引; bit7 下降 */
    uint8_t  recoil_drain_pct; /* bit7=recoil; 低 7 bits 為百分比 */
    uint8_t  crit_multihit;    /* bit3=hasCrashDamage; bits0..2 critRatio; bits4..7 multihit 模式 */
    uint32_t effect_flags;     /* MOVE_FLAG_* */
    uint32_t event_mask;       /* EVT_*（M2b-5 由 hooks 回填） */
    /* M3c-4（schema 2）：多重能力階級 arg（Victory Dance 等三階級招式；
     * effect_id 4/5 時 secondary_arg = 第 1 項、arg2/arg3 = 第 2/3 項） */
    uint8_t  effect_arg2;
    uint8_t  effect_arg3;
    uint8_t  spare[2];         /* spare[0] = MOVE_SPARE_*（附加效果旗標；schema 2 佈局不變） */
} MoveEntry;

/* MoveEntry.spare[0] 位元（build_static_db.py encode_secondary_meta 同步） */
#define MOVE_SPARE_HAS_SECONDARY      0x01u  /* 有任何 secondary/secondaries（含未編碼者） */
#define MOVE_SPARE_HAS_FLINCH         0x02u  /* 原招式已含 flinch secondary（King's Rock 不重複加） */
#define MOVE_SPARE_SHEER_FORCE_BOOST  0x04u  /* hasSheerForceBoost（Sheer Force 不刪 secondaries、仍加成） */
#define MOVE_SPARE_SECONDARY_SELF     0x08u  /* secondary.self.boosts 存在（編碼於 spare[1]） */
#define MOVE_SPARE_BREAKSPROTECT      0x10u  /* move.breaksProtect（Feint/Phantom Force/Shadow Force/Hyperspace Fury/Hole） */
/* MoveEntry.spare[1]：MOVE_SPARE_SECONDARY_SELF 時之 self boosts 編碼——
 * 0xFF = atk/def/spa/spd/spe 全 +1（Ancient Power/Ominous Wind/Silver Wind）；
 * 其餘為 boost_arg（idx bits0..2 / mag bits4..6 / down bit7）。 */

_Static_assert(sizeof(MoveEntry) == 28, "MoveEntry must be 28 bytes");

/* ------------------------------------------------------------------------- */
/* 特性（12 bytes）                                                            */
/* ------------------------------------------------------------------------- */
typedef struct {
    uint16_t ability_id;
    uint16_t effect_id;        /* 指向 g_ability_effects[]（M3 turn 管線時補） */
    uint32_t effect_flags;     /* ABILITY_FLAG_* */
    uint32_t event_mask;       /* EVT_*（M2b-5 由 hooks 回填） */
} AbilityEntry;

_Static_assert(sizeof(AbilityEntry) == 12, "AbilityEntry must be 12 bytes");

/* ------------------------------------------------------------------------- */
/* 道具（20 bytes）                                                            */
/* ------------------------------------------------------------------------- */
typedef struct {
    uint16_t item_id;
    uint16_t effect_id;        /* 指向 g_item_effects[]（M3 turn 管線時補） */
    uint16_t mega_species_id;  /* 若為 Mega 石，對應基礎物種 ID（否則 0） */
    uint8_t  mega_forme_id;    /* 若為 Mega 石，進化後目標 forme_id */
    uint8_t  fling_power;
    uint8_t  natural_gift_power;
    uint8_t  natural_gift_type; /* TypeID 或 TYPE_NONE */
    uint16_t item_arg;         /* 通用參數（M2/M3 使用） */
    uint32_t effect_flags;     /* ITEM_FLAG_* */
    uint32_t event_mask;       /* EVT_*（M2b-5 由 hooks 回填） */
} ItemEntry;

_Static_assert(sizeof(ItemEntry) == 20, "ItemEntry must be 20 bytes");

/* ------------------------------------------------------------------------- */
/* 賽季合法性遮罩（34184 bytes；與 ruleset_*.bin 逐 byte 對應）                  */
/* ------------------------------------------------------------------------- */
typedef struct {
    uint16_t species_mask_bits[SPECIES_MAX / 16];        /* 512 B */
    uint64_t forme_mask_bits[SPECIES_MAX][FORME_MAX / 64]; /* 32768 B */
    uint16_t move_mask_bits[MOVE_MAX / 16];              /* 512 B */
    uint16_t ability_mask_bits[ABILITY_MAX / 16];        /* 128 B */
    uint16_t item_mask_bits[ITEM_MAX / 16];              /* 256 B */
    uint8_t  ruleset_flags;                              /* RULESET_* */
    uint8_t  restricted_limit;
    uint8_t  bring_count;
    uint8_t  reserved;
} RulesetMask;

_Static_assert(sizeof(RulesetMask) == 34184, "RulesetMask must be 34184 bytes");

/* ------------------------------------------------------------------------- */
/* 執行期載入視圖（指向已讀入的 buffer，不拷貝資料）                              */
/* ------------------------------------------------------------------------- */
typedef struct {
    uint8_t*      raw;                  /* 擁有的整檔 buffer */
    size_t        raw_size;
    StaticDBHeader* header;
    uint16_t*     species_forme_offset; /* [SPECIES_MAX] */
    uint8_t*      species_forme_count;  /* [SPECIES_MAX] */
    SpeciesEntry* dex_entries;          /* [num_dex_entries] */
    MoveEntry*    moves;                /* [num_moves] */
    AbilityEntry* abilities;            /* [num_abilities] */
    ItemEntry*    items;                /* [num_items] */
    uint8_t*      type_chart_q2;        /* [TYPE_CHART_DIM * TYPE_CHART_DIM] */
} StaticDB;

/* 載入 staticdb.bin。成功回傳 0；失敗回傳負值錯誤碼並保證 out_db 為空。 */
int  staticdb_load(const char* bin_path, StaticDB* out_db);
void staticdb_free(StaticDB* db);

/* 查詢（越界或保留槽位回傳 NULL，永不回傳未初始化指標）。 */
const SpeciesEntry* staticdb_get_species(const StaticDB* db, uint16_t species_id, uint8_t forme_id);
const MoveEntry*    staticdb_get_move(const StaticDB* db, uint16_t move_id);
const AbilityEntry* staticdb_get_ability(const StaticDB* db, uint16_t ability_id);
const ItemEntry*    staticdb_get_item(const StaticDB* db, uint16_t item_id);

/* type_chart_q2 查詢：回傳 Q2 倍率 (0/2/4/8)。 */
uint8_t staticdb_type_multiplier_q2(const StaticDB* db, uint8_t defense_type, uint8_t attack_type);

/* 合法性查詢（species+forme + ability + item + 已帶招式）。 */
bool ruleset_is_legal_mon(const RulesetMask* mask, const MonConfig* cfg);

/* 錯誤碼 */
enum {
    STATICDB_OK = 0,
    STATICDB_ERR_IO = -1,
    STATICDB_ERR_MAGIC = -2,
    STATICDB_ERR_SCHEMA = -3,
    STATICDB_ERR_SIZE = -4,
    STATICDB_ERR_CRC = -5,
    STATICDB_ERR_OOM = -6
};

#ifdef __cplusplus
}
#endif

#endif /* SIM_STATICDB_H */
