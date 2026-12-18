/*
 * staticdb.c — 靜態資料庫載入與查詢（M1）
 *
 * 載入流程：
 *   1. fopen / 讀整檔 / 檢查大小 >= StaticDBHeader
 *   2. 驗 magic == "PKSD" 與 schema_version == 2（schema 2：MoveEntry 28B）
 *   3. 由 header 各表筆數推算期望檔案大小，必須 exact match
 *   4. 計算 header 之後 payload 之 CRC-32，必須等於 payload_crc32
 *   5. 建立各表指標視圖（皆指向同一塊 buffer，無額外拷貝）
 */
#include "staticdb.h"

#include <stdio.h>
#include <stdlib.h>
#include <string.h>

/* ------------------------------------------------------------------------- */
/* CRC-32 (IEEE 802.3, poly 0xEDB88320) — 與 Python zlib.crc32 相符             */
/* ------------------------------------------------------------------------- */
static uint32_t crc32_ieee(const uint8_t* data, size_t len) {
    uint32_t crc = 0xFFFFFFFFu;
    for (size_t i = 0; i < len; i++) {
        crc ^= (uint32_t)data[i];
        for (int b = 0; b < 8; b++) {
            uint32_t mask = (uint32_t)(-(int32_t)(crc & 1u));
            crc = (crc >> 1) ^ (0xEDB88320u & mask);
        }
    }
    return ~crc;
}

/* ------------------------------------------------------------------------- */
/* 檔案大小輔助                                                                */
/* ------------------------------------------------------------------------- */
static int file_size_of(FILE* fp, size_t* out_size) {
    if (fseek(fp, 0, SEEK_END) != 0) return -1;
    long sz = ftell(fp);
    if (sz < 0) return -1;
    if (fseek(fp, 0, SEEK_SET) != 0) return -1;
    *out_size = (size_t)sz;
    return 0;
}

/* 計算期望 payload 大小（需與 build_static_db.py 同步） */
static size_t expected_payload_size(const StaticDBHeader* h) {
    size_t sz = 0;
    sz += (size_t)SPECIES_MAX * sizeof(uint16_t);
    sz += (size_t)SPECIES_MAX * sizeof(uint8_t);
    sz += (size_t)h->num_dex_entries * sizeof(SpeciesEntry);
    sz += (size_t)h->num_moves * sizeof(MoveEntry);
    sz += (size_t)h->num_abilities * sizeof(AbilityEntry);
    sz += (size_t)h->num_items * sizeof(ItemEntry);
    sz += (size_t)TYPE_CHART_DIM * (size_t)TYPE_CHART_DIM * sizeof(uint8_t);
    return sz;
}

int staticdb_load(const char* bin_path, StaticDB* out_db) {
    if (out_db == NULL) return STATICDB_ERR_IO;
    memset(out_db, 0, sizeof(*out_db));
    if (bin_path == NULL) return STATICDB_ERR_IO;

    FILE* fp = fopen(bin_path, "rb");
    if (fp == NULL) return STATICDB_ERR_IO;

    size_t raw_size = 0;
    if (file_size_of(fp, &raw_size) != 0) {
        fclose(fp);
        return STATICDB_ERR_IO;
    }
    if (raw_size < sizeof(StaticDBHeader)) {
        fclose(fp);
        return STATICDB_ERR_SIZE;
    }

    uint8_t* raw = (uint8_t*)malloc(raw_size);
    if (raw == NULL) {
        fclose(fp);
        return STATICDB_ERR_OOM;
    }
    if (fread(raw, 1, raw_size, fp) != raw_size) {
        free(raw);
        fclose(fp);
        return STATICDB_ERR_IO;
    }
    fclose(fp);

    /* 對齊檢查（malloc 回傳通常為 16-byte 對齊；保護非標準平台） */
    if (((uintptr_t)raw % 4u) != 0u) {
        free(raw);
        return STATICDB_ERR_IO;
    }

    StaticDBHeader* h = (StaticDBHeader*)raw;
    if (h->magic != STATICDB_MAGIC) {
        free(raw);
        return STATICDB_ERR_MAGIC;
    }
    if (h->schema_version != STATICDB_SCHEMA) {
        free(raw);
        return STATICDB_ERR_SCHEMA;
    }

    /* 範圍檢查：避免惡意 header 造成後續越界或大小計算溢位 */
    if (h->num_dex_entries == 0u || h->num_dex_entries > DEX_ENTRY_MAX ||
        h->num_moves == 0u || h->num_moves > MOVE_MAX ||
        h->num_abilities == 0u || h->num_abilities > ABILITY_MAX ||
        h->num_items == 0u || h->num_items > ITEM_MAX) {
        free(raw);
        return STATICDB_ERR_SIZE;
    }

    size_t payload_size = raw_size - sizeof(StaticDBHeader);
    size_t expected = expected_payload_size(h);
    if (payload_size != expected) {
        free(raw);
        return STATICDB_ERR_SIZE;
    }

    uint32_t crc = crc32_ieee(raw + sizeof(StaticDBHeader), payload_size);
    if (crc != h->payload_crc32) {
        free(raw);
        return STATICDB_ERR_CRC;
    }

    uint8_t* p = raw + sizeof(StaticDBHeader);
    out_db->raw = raw;
    out_db->raw_size = raw_size;
    out_db->header = h;

    out_db->species_forme_offset = (uint16_t*)p;
    p += (size_t)SPECIES_MAX * sizeof(uint16_t);

    out_db->species_forme_count = (uint8_t*)p;
    p += (size_t)SPECIES_MAX * sizeof(uint8_t);

    out_db->dex_entries = (SpeciesEntry*)p;
    p += (size_t)h->num_dex_entries * sizeof(SpeciesEntry);

    out_db->moves = (MoveEntry*)p;
    p += (size_t)h->num_moves * sizeof(MoveEntry);

    out_db->abilities = (AbilityEntry*)p;
    p += (size_t)h->num_abilities * sizeof(AbilityEntry);

    out_db->items = (ItemEntry*)p;
    p += (size_t)h->num_items * sizeof(ItemEntry);

    out_db->type_chart_q2 = p;

    return STATICDB_OK;
}

void staticdb_free(StaticDB* db) {
    if (db == NULL) return;
    if (db->raw != NULL) {
        free(db->raw);
    }
    memset(db, 0, sizeof(*db));
}

const SpeciesEntry* staticdb_get_species(const StaticDB* db, uint16_t species_id, uint8_t forme_id) {
    if (db == NULL || db->raw == NULL) return NULL;
    if (species_id == SPECIES_NONE || species_id >= SPECIES_MAX) return NULL;
    uint16_t off = db->species_forme_offset[species_id];
    if (off == FORM_OFFSET_NONE) return NULL;
    uint8_t cnt = db->species_forme_count[species_id];
    if (forme_id >= cnt) return NULL;
    uint32_t idx = (uint32_t)off + (uint32_t)forme_id;
    if (idx >= db->header->num_dex_entries) return NULL;
    return &db->dex_entries[idx];
}

const MoveEntry* staticdb_get_move(const StaticDB* db, uint16_t move_id) {
    if (db == NULL || db->raw == NULL) return NULL;
    if (move_id == MOVE_NONE || move_id >= db->header->num_moves) return NULL;
    const MoveEntry* e = &db->moves[move_id];
    if (e->move_id != move_id) return NULL; /* 保留槽位 */
    return e;
}

const AbilityEntry* staticdb_get_ability(const StaticDB* db, uint16_t ability_id) {
    if (db == NULL || db->raw == NULL) return NULL;
    if (ability_id == ABILITY_NONE || ability_id >= db->header->num_abilities) return NULL;
    const AbilityEntry* e = &db->abilities[ability_id];
    if (e->ability_id != ability_id) return NULL;
    return e;
}

const ItemEntry* staticdb_get_item(const StaticDB* db, uint16_t item_id) {
    if (db == NULL || db->raw == NULL) return NULL;
    if (item_id == ITEM_NONE || item_id >= db->header->num_items) return NULL;
    const ItemEntry* e = &db->items[item_id];
    if (e->item_id != item_id) return NULL;
    return e;
}

uint8_t staticdb_type_multiplier_q2(const StaticDB* db, uint8_t defense_type, uint8_t attack_type) {
    if (db == NULL || db->raw == NULL) return TYPE_CHART_NEUTRAL;
    if (defense_type >= TYPE_CHART_DIM || attack_type >= TYPE_CHART_DIM) return TYPE_CHART_NEUTRAL;
    return db->type_chart_q2[(size_t)defense_type * TYPE_CHART_DIM + attack_type];
}

bool ruleset_is_legal_mon(const RulesetMask* mask, const MonConfig* cfg) {
    if (mask == NULL || cfg == NULL) return false;
    if (cfg->species_id == SPECIES_NONE || cfg->species_id >= SPECIES_MAX) return false;

    /* 物種 */
    if ((mask->species_mask_bits[cfg->species_id >> 4] & (uint16_t)(1u << (cfg->species_id & 15u))) == 0) {
        return false;
    }
    /* 型態 */
    if (cfg->forme_id >= FORME_MAX) return false;
    if ((mask->forme_mask_bits[cfg->species_id][cfg->forme_id >> 6] &
         (uint64_t)(1ULL << (cfg->forme_id & 63u))) == 0) {
        return false;
    }
    /* 特性（0 允許 = 無特性/未指定） */
    if (cfg->ability_id != ABILITY_NONE) {
        if (cfg->ability_id >= ABILITY_MAX) return false;
        if ((mask->ability_mask_bits[cfg->ability_id >> 4] & (uint16_t)(1u << (cfg->ability_id & 15u))) == 0) {
            return false;
        }
    }
    /* 道具（0 允許 = 無道具） */
    if (cfg->item_id != ITEM_NONE) {
        if (cfg->item_id >= ITEM_MAX) return false;
        if ((mask->item_mask_bits[cfg->item_id >> 4] & (uint16_t)(1u << (cfg->item_id & 15u))) == 0) {
            return false;
        }
    }
    /* 招式（0 表未帶，允許） */
    for (int i = 0; i < MOVE_SLOTS; i++) {
        uint16_t mv = cfg->moves[i];
        if (mv == MOVE_NONE) continue;
        if (mv >= MOVE_MAX) return false;
        if ((mask->move_mask_bits[mv >> 4] & (uint16_t)(1u << (mv & 15u))) == 0) {
            return false;
        }
    }
    return true;
}
