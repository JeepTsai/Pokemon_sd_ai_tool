/*
 * test_staticdb.c — M1 靜態資料庫單元測試與黃金斷言
 *
 * 執行（工作目錄 = sim/）：
 *   ./test_staticdb [static_dir]     預設 static_dir = ../data/static
 *
 * 覆蓋：
 *   1. staticdb.bin 載入成功、magic/schema/CRC32 校驗
 *   2. 損毀 byte（payload / magic）必須回傳對應錯誤碼
 *   3. 各表筆數與 manifest.json 完全一致
 *   4. 物種／型態、招式、道具、特性黃金抽樣
 *   5. 屬性相剋表（含免疫/減半/等倍/加倍與 Stellar/Typeless 邊界）
 *   6. PCG32 確定性重現與已知測試向量
 *   7. Reg M-D RulesetMask 抽樣合法性
 */
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <stdint.h>
#include <stdbool.h>
#include <stdarg.h>

#include "ids.h"
#include "rng.h"
#include "staticdb.h"
#include "registry_ids.h"

/* ------------------------------------------------------------------------- */
/* 測試框架                                                                    */
/* ------------------------------------------------------------------------- */
static int g_pass = 0;
static int g_fail = 0;
static int g_section_fail = 0;
static const char* g_section = "";

static void section(const char* name) {
    g_section = name;
    g_section_fail = 0;
    printf("\n== %s ==\n", name);
}

static void check(bool cond, const char* fmt, ...) {
    /* 簡化：僅在失敗時印訊息 */
    if (cond) {
        g_pass++;
    } else {
        g_fail++;
        g_section_fail++;
        va_list ap;
        va_start(ap, fmt);
        printf("  [FAIL] ");
        vprintf(fmt, ap);
        printf("\n");
        va_end(ap);
    }
}

static uint32_t parse_manifest_u32(const char* json, const char* key) {
    char pat[128];
    snprintf(pat, sizeof(pat), "\"%s\":", key);
    const char* p = strstr(json, pat);
    if (p == NULL) return 0;
    p += strlen(pat);
    while (*p == ' ' || *p == '\t') p++;
    return (uint32_t)strtoul(p, NULL, 10);
}

static char* read_text_file(const char* path) {
    FILE* fp = fopen(path, "rb");
    if (!fp) return NULL;
    fseek(fp, 0, SEEK_END);
    long sz = ftell(fp);
    fseek(fp, 0, SEEK_SET);
    if (sz < 0) { fclose(fp); return NULL; }
    char* buf = (char*)malloc((size_t)sz + 1);
    if (!buf) { fclose(fp); return NULL; }
    if (fread(buf, 1, (size_t)sz, fp) != (size_t)sz) { free(buf); fclose(fp); return NULL; }
    buf[sz] = '\0';
    fclose(fp);
    return buf;
}

static bool write_modified_copy(const char* src, const char* dst, long offset, uint8_t xor_mask) {
    FILE* in = fopen(src, "rb");
    if (!in) return false;
    fseek(in, 0, SEEK_END);
    long sz = ftell(in);
    fseek(in, 0, SEEK_SET);
    uint8_t* buf = (uint8_t*)malloc((size_t)sz);
    if (!buf) { fclose(in); return false; }
    if (fread(buf, 1, (size_t)sz, in) != (size_t)sz) { free(buf); fclose(in); return false; }
    fclose(in);
    if (offset < 0 || offset >= sz) { free(buf); return false; }
    buf[offset] ^= xor_mask;
    FILE* out = fopen(dst, "wb");
    if (!out) { free(buf); return false; }
    fwrite(buf, 1, (size_t)sz, out);
    fclose(out);
    free(buf);
    return true;
}

static bool write_resized_copy(const char* src, const char* dst, long delta) {
    FILE* in = fopen(src, "rb");
    if (!in) return false;
    fseek(in, 0, SEEK_END);
    long sz = ftell(in);
    fseek(in, 0, SEEK_SET);
    if (sz < 0) { fclose(in); return false; }
    uint8_t* buf = (uint8_t*)calloc((size_t)(sz + (delta > 0 ? delta : 0)), 1);
    if (!buf) { fclose(in); return false; }
    if (fread(buf, 1, (size_t)sz, in) != (size_t)sz) { free(buf); fclose(in); return false; }
    fclose(in);
    long new_sz = sz + delta;
    if (new_sz < 0) new_sz = 0;
    FILE* out = fopen(dst, "wb");
    if (!out) { free(buf); return false; }
    bool ok = (fwrite(buf, 1, (size_t)new_sz, out) == (size_t)new_sz);
    fclose(out);
    free(buf);
    return ok;
}

/* ------------------------------------------------------------------------- */
/* 主測試                                                                      */
/* ------------------------------------------------------------------------- */
int main(int argc, char** argv) {
    const char* static_dir = (argc >= 2) ? argv[1] : "../data/static";

    char db_path[512];
    char manifest_path[512];
    char ruleset_path[512];
    char all_path[512];
    snprintf(db_path, sizeof(db_path), "%s/staticdb.bin", static_dir);
    snprintf(manifest_path, sizeof(manifest_path), "%s/manifest.json", static_dir);
    snprintf(ruleset_path, sizeof(ruleset_path), "%s/ruleset_reg_md.bin", static_dir);
    snprintf(all_path, sizeof(all_path), "%s/ruleset_all_dex.bin", static_dir);

    StaticDB db;

    /* --------------------------------------------------------------------- */
    section("1. 載入與檔頭校驗");
    /* --------------------------------------------------------------------- */
    int rc = staticdb_load(db_path, &db);
    check(rc == STATICDB_OK, "staticdb_load 應成功，實得 %d（路徑 %s）", rc, db_path);
    if (rc != STATICDB_OK) {
        printf("\n結果：PASS=%d FAIL=%d（無法載入，中止後續測試）\n", g_pass, g_fail);
        return 1;
    }
    check(db.header->magic == STATICDB_MAGIC, "magic 應為 PKSD，實得 0x%08X", db.header->magic);
    check(db.header->schema_version == STATICDB_SCHEMA, "schema_version 應為 1，實得 %u", db.header->schema_version);
    check(db.header->num_dex_entries > 0, "num_dex_entries > 0");
    check(db.header->num_moves > 0, "num_moves > 0");
    check(db.header->num_abilities > 0, "num_abilities > 0");
    check(db.header->num_items > 0, "num_items > 0");

    /* 規模下限（全國圖鑑 ≥ 1025 種） */
    {
        uint32_t species_count = 0;
        for (uint32_t i = 1; i < SPECIES_MAX; i++) {
            if (db.species_forme_count[i] > 0) species_count++;
        }
        check(species_count >= 1025, "全國圖鑑物種數應 >= 1025，實得 %u", species_count);
        check(db.header->num_moves >= 900, "招式數應 >= 900，實得 %u", db.header->num_moves);
        check(db.header->num_abilities >= 300, "特性數應 >= 300，實得 %u", db.header->num_abilities);
        check(db.header->num_items >= 500, "道具數應 >= 500，實得 %u", db.header->num_items);
    }

    /* --------------------------------------------------------------------- */
    section("2. CRC32 與損毀偵測");
    /* --------------------------------------------------------------------- */
    {
        const char* tmp = "staticdb_corrupt_test.bin";

        /* 損毀 payload 中段（dex_entries 起始附近）→ 應回 CRC 錯誤 */
        check(write_modified_copy(db_path, tmp, (long)(sizeof(StaticDBHeader) + 64 + 100), 0x01),
              "寫出損毀副本成功");
        StaticDB bad;
        int rc_crc = staticdb_load(tmp, &bad);
        check(rc_crc == STATICDB_ERR_CRC, "payload 損毀應回 STATICDB_ERR_CRC(%d)，實得 %d", STATICDB_ERR_CRC, rc_crc);

        /* 損毀 magic → 應回 ERR_MAGIC */
        check(write_modified_copy(db_path, tmp, 0, 0xFF), "寫出 magic 損毀副本成功");
        int rc_magic = staticdb_load(tmp, &bad);
        check(rc_magic == STATICDB_ERR_MAGIC, "magic 損毀應回 STATICDB_ERR_MAGIC(%d)，實得 %d", STATICDB_ERR_MAGIC, rc_magic);

        /* 損毀 schema_version → 應回 ERR_SCHEMA */
        check(write_modified_copy(db_path, tmp, 4, 0xFF), "寫出 schema 損毀副本成功");
        int rc_schema = staticdb_load(tmp, &bad);
        check(rc_schema == STATICDB_ERR_SCHEMA, "schema 損毀應回 STATICDB_ERR_SCHEMA(%d)，實得 %d", STATICDB_ERR_SCHEMA, rc_schema);

        /* 損毀 num_dex_entries → 檔案長度不符期望，應回 ERR_SIZE */
        check(write_modified_copy(db_path, tmp, 8, 0xFF), "寫出筆數損毀副本成功");
        int rc_count = staticdb_load(tmp, &bad);
        check(rc_count == STATICDB_ERR_SIZE, "筆數與長度不符應回 STATICDB_ERR_SIZE(%d)，實得 %d", STATICDB_ERR_SIZE, rc_count);
        check(bad.raw == NULL, "失敗時 out_db 必須保持為空");

        /* 截斷 1 byte → ERR_SIZE */
        check(write_resized_copy(db_path, tmp, -1), "寫出截斷副本成功");
        int rc_short = staticdb_load(tmp, &bad);
        check(rc_short == STATICDB_ERR_SIZE, "截斷檔應回 STATICDB_ERR_SIZE(%d)，實得 %d", STATICDB_ERR_SIZE, rc_short);

        /* 尾端多 1 byte → ERR_SIZE */
        check(write_resized_copy(db_path, tmp, +1), "寫出加長副本成功");
        int rc_long = staticdb_load(tmp, &bad);
        check(rc_long == STATICDB_ERR_SIZE, "加長檔應回 STATICDB_ERR_SIZE(%d)，實得 %d", STATICDB_ERR_SIZE, rc_long);

        /* 不存在的檔案 → ERR_IO */
        int rc_io = staticdb_load("no_such_staticdb_file.bin", &bad);
        check(rc_io == STATICDB_ERR_IO, "不存在檔案應回 STATICDB_ERR_IO(%d)，實得 %d", STATICDB_ERR_IO, rc_io);
        check(bad.raw == NULL, "ERR_IO 時 out_db 必須保持為空");

        remove(tmp);
    }

    /* --------------------------------------------------------------------- */
    section("3. 與 manifest.json 筆數一致性");
    /* --------------------------------------------------------------------- */
    {
        char* json = read_text_file(manifest_path);
        check(json != NULL, "讀取 manifest.json 成功（%s）", manifest_path);
        if (json) {
            uint32_t m_dex = parse_manifest_u32(json, "num_dex_entries");
            uint32_t m_mov = parse_manifest_u32(json, "num_moves");
            uint32_t m_ab  = parse_manifest_u32(json, "num_abilities");
            uint32_t m_it  = parse_manifest_u32(json, "num_items");
            check(m_dex == db.header->num_dex_entries, "num_dex_entries 一致：manifest=%u header=%u", m_dex, db.header->num_dex_entries);
            check(m_mov == db.header->num_moves, "num_moves 一致：manifest=%u header=%u", m_mov, db.header->num_moves);
            check(m_ab  == db.header->num_abilities, "num_abilities 一致：manifest=%u header=%u", m_ab, db.header->num_abilities);
            check(m_it  == db.header->num_items, "num_items 一致：manifest=%u header=%u", m_it, db.header->num_items);
            free(json);
        }
    }

    /* --------------------------------------------------------------------- */
    section("4. 物種／型態黃金斷言");
    /* --------------------------------------------------------------------- */
    {
        /* 噴火龍 (6)：base=0, gmax=1, megaX=2, megaY=3 */
        const SpeciesEntry* zard = staticdb_get_species(&db, 6, 0);
        check(zard != NULL, "噴火龍 (6,0) 存在");
        if (zard) {
            check(zard->species_id == 6, "species_id == 6");
            check(zard->forme_id == 0, "forme_id == 0");
            check(zard->types[0] == TYPE_FIRE && zard->types[1] == TYPE_FLYING, "噴火龍屬性 Fire/Flying，實得 %u/%u", zard->types[0], zard->types[1]);
            check(zard->base_stats[0] == 78 && zard->base_stats[1] == 84 && zard->base_stats[2] == 78 &&
                  zard->base_stats[3] == 109 && zard->base_stats[4] == 85 && zard->base_stats[5] == 100,
                  "噴火龍種族值 78/84/78/109/85/100");
            check(zard->weight_kg > 90.0f && zard->weight_kg < 91.0f, "噴火龍體重 90.5 kg，實得 %.1f", (double)zard->weight_kg);
        }

        const SpeciesEntry* zardx = staticdb_get_species(&db, 6, 2);
        check(zardx != NULL, "噴火龍 Mega-X (6,2) 存在");
        if (zardx) {
            check(zardx->types[0] == TYPE_FIRE && zardx->types[1] == TYPE_DRAGON, "Mega-X 屬性 Fire/Dragon，實得 %u/%u", zardx->types[0], zardx->types[1]);
            check(zardx->base_stats[1] == 130 && zardx->base_stats[3] == 130, "Mega-X 攻 130 / 特攻 130");
            check(zardx->mega_item_id != 0, "Mega-X 有 mega_item_id，實得 %u", zardx->mega_item_id);
            check((zardx->species_flags & SPECIES_FLAG_BATTLE_ONLY) != 0, "Mega-X 標記 SPECIES_FLAG_BATTLE_ONLY");
            check(zardx->mega_item_id == 278, "Mega-X mega_item_id == 278 (Charizardite X)，實得 %u", zardx->mega_item_id);
        }
        const SpeciesEntry* zardy = staticdb_get_species(&db, 6, 3);
        check(zardy != NULL, "噴火龍 Mega-Y (6,3) 存在");
        if (zardy) {
            check(zardy->base_stats[3] == 159, "Mega-Y 特攻 159，實得 %u", zardy->base_stats[3]);
        }

        /* 武道熊師 (892)：0=一擊流, 2=連擊流（中間為 Gmax 型態） */
        const SpeciesEntry* urshifu = staticdb_get_species(&db, 892, 0);
        check(urshifu != NULL, "武道熊師 (892,0) 存在");
        if (urshifu) {
            check(urshifu->types[0] == TYPE_FIGHTING && urshifu->types[1] == TYPE_DARK, "一擊流屬性 Fighting/Dark");
            check(urshifu->base_stats[1] == 130 && urshifu->base_stats[5] == 97, "一擊流攻 130 速 97");
        }
        const SpeciesEntry* urshifu_rs = staticdb_get_species(&db, 892, 2);
        check(urshifu_rs != NULL, "武道熊師-連擊流 (892,2) 存在");
        if (urshifu_rs) {
            check(urshifu_rs->types[0] == TYPE_FIGHTING && urshifu_rs->types[1] == TYPE_WATER, "連擊流屬性 Fighting/Water");
        }

        /* 厄詭椪 (1017)：0=Teal, 1=Cornerstone, 3=Hearthflame, 6=Wellspring；2/4/5/7 為太晶面具型態 */
        const SpeciesEntry* og = staticdb_get_species(&db, 1017, 0);
        check(og != NULL, "厄詭椪 (1017,0) 存在");
        if (og) {
            check(og->types[0] == TYPE_GRASS && og->types[1] == TYPE_NONE, "Teal 面具 Grass（單屬性）");
            check(og->base_stats[5] == 110 && og->base_stats[1] == 120, "厄詭椪 攻 120 / 速 110");
            check(og->weight_kg > 39.0f && og->weight_kg < 40.0f, "厄詭椪體重 39.8 kg，實得 %.1f", (double)og->weight_kg);
        }
        const SpeciesEntry* og_cs = staticdb_get_species(&db, 1017, 1);
        check(og_cs != NULL, "厄詭椪-礎石面具 (1017,1) 存在");
        if (og_cs) check(og_cs->types[0] == TYPE_GRASS && og_cs->types[1] == TYPE_ROCK, "礎石面具 Grass/Rock");
        const SpeciesEntry* og_hf = staticdb_get_species(&db, 1017, 3);
        check(og_hf != NULL, "厄詭椪-火灶面具 (1017,3) 存在");
        if (og_hf) check(og_hf->types[0] == TYPE_GRASS && og_hf->types[1] == TYPE_FIRE, "火灶面具 Grass/Fire");
        const SpeciesEntry* og_ws = staticdb_get_species(&db, 1017, 6);
        check(og_ws != NULL, "厄詭椪-水井面具 (1017,6) 存在");
        if (og_ws) check(og_ws->types[0] == TYPE_GRASS && og_ws->types[1] == TYPE_WATER, "水井面具 Grass/Water");

        /* 太樂巴戈斯 (1024)：0=普通, 1=星晶, 2=太晶 */
        const SpeciesEntry* tera = staticdb_get_species(&db, 1024, 0);
        check(tera != NULL, "太樂巴戈斯 (1024,0) 存在");
        if (tera) {
            check(tera->types[0] == TYPE_NORMAL && tera->types[1] == TYPE_NONE, "太樂巴戈斯屬性 Normal（無第二屬性）");
            check(tera->base_stats[0] == 90, "太樂巴戈斯 HP 90，實得 %u", tera->base_stats[0]);
            check((tera->species_flags & SPECIES_FLAG_RESTRICTED_LEGENDARY) != 0, "太樂巴戈斯為 Restricted Legendary");
            check(tera->weight_kg > 6.0f && tera->weight_kg < 7.0f, "太樂巴戈斯體重 6.5 kg，實得 %.1f", (double)tera->weight_kg);
        }
        const SpeciesEntry* tera_st = staticdb_get_species(&db, 1024, 1);
        check(tera_st != NULL, "太樂巴戈斯-星晶 (1024,1) 存在");
        if (tera_st) {
            check(tera_st->types[0] == TYPE_NORMAL && tera_st->base_stats[0] == 160, "星晶型態 Normal / HP 160，實得 HP %u", tera_st->base_stats[0]);
            check(tera_st->base_stats[1] == 105 && tera_st->base_stats[3] == 130 && tera_st->base_stats[5] == 85, "星晶型態 攻105 特攻130 速85");
            check(tera_st->weight_kg > 76.0f && tera_st->weight_kg < 78.0f, "星晶型態體重 77 kg，實得 %.1f", (double)tera_st->weight_kg);
        }
        const SpeciesEntry* tera_tl = staticdb_get_species(&db, 1024, 2);
        check(tera_tl != NULL, "太樂巴戈斯-太晶 (1024,2) 存在");
        if (tera_tl) {
            check(tera_tl->types[0] == TYPE_NORMAL && tera_tl->base_stats[0] == 95 && tera_tl->base_stats[2] == 110, "太晶型態 Normal / HP 95 / 防 110");
            check((tera_tl->species_flags & SPECIES_FLAG_BATTLE_ONLY) != 0, "太晶型態為 battle-only");
        }

        /* 越界與 NONE */
        check(staticdb_get_species(&db, 0, 0) == NULL, "species_id=0 應回 NULL");
        check(staticdb_get_species(&db, 4095, 0) == NULL, "species_id=4095 應回 NULL");
        check(staticdb_get_species(&db, 6, 60) == NULL, "越界 forme_id 應回 NULL");
    }

    /* --------------------------------------------------------------------- */
    section("5. 招式黃金斷言");
    /* --------------------------------------------------------------------- */
    {
        const MoveEntry* protect = staticdb_get_move(&db, 182);
        check(protect != NULL, "守住 (182) 存在");
        if (protect) {
            check(protect->priority == 4, "守住優先度 +4，實得 %d", (int)protect->priority);
            check(protect->category == CATEGORY_STATUS, "守住為變化技");
            check(protect->target == TARGET_SELF, "守住目標 SELF，實得 %u", protect->target);
        }

        const MoveEntry* fakeout = staticdb_get_move(&db, 268);
        check(fakeout != NULL, "擊掌奇襲 (268) 存在");
        if (fakeout) {
            check(fakeout->priority == 3, "擊掌奇襲優先度 +3，實得 %d", (int)fakeout->priority);
            check(fakeout->base_power == 40, "擊掌奇襲威力 40，實得 %u", fakeout->base_power);
            check((fakeout->effect_flags & MOVE_FLAG_CONTACT) != 0, "擊掌奇襲為接觸技");
            check(fakeout->category == CATEGORY_PHYSICAL, "擊掌奇襲為物理技");
        }

        const MoveEntry* espeed = staticdb_get_move(&db, 261);
        check(espeed != NULL, "神速 (261) 存在");
        if (espeed) {
            check(espeed->priority == 2, "神速優先度 +2，實得 %d", (int)espeed->priority);
            check(espeed->base_power == 80, "神速威力 80，實得 %u", espeed->base_power);
        }

        const MoveEntry* tr = staticdb_get_move(&db, 449);
        check(tr != NULL, "戲法空間 (449) 存在");
        if (tr) {
            check(tr->priority == -7, "戲法空間優先度 -7，實得 %d", (int)tr->priority);
            check(tr->target == TARGET_ALL, "戲法空間目標 ALL，實得 %u", tr->target);
        }

        const MoveEntry* qg = staticdb_get_move(&db, 517);
        check(qg != NULL, "快速防守 (517) 存在");
        if (qg) {
            check(qg->priority == 3, "快速防守優先度 +3，實得 %d", (int)qg->priority);
            check(qg->target == TARGET_ALLY_SIDE, "快速防守目標 ALLY_SIDE，實得 %u", qg->target);
        }

        const MoveEntry* wg = staticdb_get_move(&db, 485);
        check(wg != NULL, "廣域防守 (485) 存在");
        if (wg) {
            check(wg->priority == 3, "廣域防守優先度 +3，實得 %d", (int)wg->priority);
            check(wg->target == TARGET_ALLY_SIDE, "廣域防守目標 ALLY_SIDE，實得 %u", wg->target);
        }

        const MoveEntry* fm = staticdb_get_move(&db, 282);
        check(fm != NULL, "看我嘛 (282) 存在");
        if (fm) check(fm->priority == 2, "看我嘛優先度 +2，實得 %d", (int)fm->priority);

        const MoveEntry* tw = staticdb_get_move(&db, 382);
        check(tw != NULL, "順風 (382) 存在");
        if (tw) {
            check(tw->priority == 0, "順風優先度 0");
            check((tw->effect_flags & MOVE_FLAG_WIND) != 0, "順風帶 WIND 旗標");
        }

        const MoveEntry* tblast = staticdb_get_move(&db, 849);
        check(tblast != NULL, "太晶爆發 (849) 存在");
        if (tblast) {
            check(tblast->type == TYPE_NORMAL, "太晶爆發基礎屬性 Normal");
            check(tblast->base_power == 80, "太晶爆發威力 80，實得 %u", tblast->base_power);
            check(tblast->category == CATEGORY_SPECIAL, "太晶爆發為特殊技");
        }
        const MoveEntry* tstar = staticdb_get_move(&db, 904);
        check(tstar != NULL, "晶光星群 (904) 存在");
        if (tstar) {
            check(tstar->type == TYPE_NORMAL, "晶光星群基礎屬性 Normal（星晶由效果動態轉 TYPE_STELLAR）");
            check(tstar->category == CATEGORY_SPECIAL && tstar->base_power == 120, "晶光星群 特殊/威力120");
            check(tstar->accuracy == 100 && tstar->pp == 5, "晶光星群 命中100/PP5");
            /* champions mod scripts.init()：pp > 20 一律改 20（M3b-1 補） */
            {
                const MoveEntry* tk = staticdb_get_move(&db, MOVE_TACKLE);
                const MoveEntry* ic = staticdb_get_move(&db, MOVE_ICESHARD);
                check(tk && tk->pp == 20, "champions PP 上限 20（tackle 實得 %u）", tk ? (unsigned)tk->pp : 0u);
                check(ic && ic->pp == 20, "champions PP 上限 20（iceshard 實得 %u）", ic ? (unsigned)ic->pp : 0u);
            }
        }

        /* 編碼欄位抽查：反作用力/吸取/附加效果/連擊/子彈旗標 */
        const MoveEntry* dbl = staticdb_get_move(&db, 38);
        check(dbl != NULL, "捨身衝撞 (38) 存在");
        if (dbl) {
            check(MOVE_IS_RECOIL(dbl->recoil_drain_pct), "捨身衝撞標記 recoil");
            check(MOVE_RECOIL_DRAIN_PCT(dbl->recoil_drain_pct) == 33, "捨身衝撞反傷 33%%，實得 %u", MOVE_RECOIL_DRAIN_PCT(dbl->recoil_drain_pct));
            check((dbl->effect_flags & MOVE_FLAG_CONTACT) != 0, "捨身衝撞為接觸技");
        }
        const MoveEntry* gd = staticdb_get_move(&db, 202);
        check(gd != NULL, "終極吸取 (202) 存在");
        if (gd) {
            check(!MOVE_IS_RECOIL(gd->recoil_drain_pct), "終極吸取非 recoil");
            check(MOVE_RECOIL_DRAIN_PCT(gd->recoil_drain_pct) == 50, "終極吸取吸取 50%%，實得 %u", MOVE_RECOIL_DRAIN_PCT(gd->recoil_drain_pct));
            check((gd->effect_flags & MOVE_FLAG_HEAL) != 0, "終極吸取帶 HEAL 旗標");
        }
        const MoveEntry* ib = staticdb_get_move(&db, 58);
        check(ib != NULL, "冰凍光束 (58) 存在");
        if (ib) {
            check(ib->secondary_chance == 10, "冰凍光束附加機率 10%%，實得 %u", ib->secondary_chance);
            check(ib->secondary_arg == SECONDARY_STATUS_FRZ, "冰凍光束附加參數 = 冰凍(6)，實得 %u", ib->secondary_arg);
            check((ib->effect_flags & MOVE_FLAG_PROTECT) != 0, "冰凍光束受守住阻擋");
        }
        const MoveEntry* cr = staticdb_get_move(&db, 258);
        check(cr != NULL, "咬碎 (258) 存在");
        if (cr) {
            check(cr->secondary_chance == 20, "咬碎附加機率 20%%，實得 %u", cr->secondary_chance);
            check(cr->secondary_arg == 0x99, "咬碎附加參數 = 降防1階 M3c 版面(idx1|mag1<<4|marker8|down<<7)(0x99)，實得 0x%02X", (unsigned)cr->secondary_arg);
            check((cr->effect_flags & MOVE_FLAG_BITE) != 0, "咬碎帶 BITE 旗標");
        }
        const MoveEntry* ss = staticdb_get_move(&db, 797);
        check(ss != NULL, "鱗射 (797) 存在");
        if (ss) {
            check(ss->crit_multihit == 0x61, "鱗射 crit_multihit = 範圍連擊(6)<<4 | crit1 = 0x61，實得 0x%02X", (unsigned)ss->crit_multihit);
        }
        const MoveEntry* wb = staticdb_get_move(&db, 327);
        check(wb != NULL, "氣象球 (327) 存在");
        if (wb) check((wb->effect_flags & MOVE_FLAG_BULLET) != 0, "氣象球帶 BULLET 旗標");

        check(staticdb_get_move(&db, 0) == NULL, "move_id=0 應回 NULL");
        check(staticdb_get_move(&db, 4095) == NULL, "move_id=4095 應回 NULL");
    }

    /* --------------------------------------------------------------------- */
    section("6. 道具與特性黃金斷言");
    /* --------------------------------------------------------------------- */
    {
        const ItemEntry* cix = staticdb_get_item(&db, 278);
        check(cix != NULL, "噴火龍進化石 X (278) 存在");
        if (cix) {
            check(cix->mega_species_id == 6, "Mega 石對應物種 6，實得 %u", cix->mega_species_id);
            check(cix->mega_forme_id == 2, "Mega 石對應 forme 2 (Mega-X)，實得 %u", cix->mega_forme_id);
            check((cix->effect_flags & ITEM_FLAG_MEGA_STONE) != 0, "標記 ITEM_FLAG_MEGA_STONE");
        }
        const AbilityEntry* intim = staticdb_get_ability(&db, 22);
        check(intim != NULL, "威嚇 (22) 存在");
        check(staticdb_get_ability(&db, 0) == NULL, "ability_id=0 應回 NULL");
        check(staticdb_get_item(&db, 0) == NULL, "item_id=0 應回 NULL");
    }

    /* --------------------------------------------------------------------- */
    section("7. 屬性相剋表（含 Stellar/Typeless 邊界）");
    /* --------------------------------------------------------------------- */
    {
        /* 免疫 0 */
        check(staticdb_type_multiplier_q2(&db, TYPE_GHOST, TYPE_NORMAL) == TYPE_CHART_IMMUNE, "幽靈防一般 = 免疫(0)");
        check(staticdb_type_multiplier_q2(&db, TYPE_GHOST, TYPE_FIGHTING) == TYPE_CHART_IMMUNE, "幽靈防格鬥 = 免疫(0)");
        check(staticdb_type_multiplier_q2(&db, TYPE_DARK, TYPE_PSYCHIC) == TYPE_CHART_IMMUNE, "惡防超能 = 免疫(0)");
        check(staticdb_type_multiplier_q2(&db, TYPE_FAIRY, TYPE_DRAGON) == TYPE_CHART_IMMUNE, "妖精防龍 = 免疫(0)");
        check(staticdb_type_multiplier_q2(&db, TYPE_STEEL, TYPE_POISON) == TYPE_CHART_IMMUNE, "鋼防毒 = 免疫(0)");
        check(staticdb_type_multiplier_q2(&db, TYPE_GROUND, TYPE_ELECTRIC) == TYPE_CHART_IMMUNE, "地面防電 = 免疫(0)");

        /* 減半 0.5 (q2=2) */
        check(staticdb_type_multiplier_q2(&db, TYPE_FIRE, TYPE_FIRE) == TYPE_CHART_RESIST, "火防火 = 0.5x(2)");
        check(staticdb_type_multiplier_q2(&db, TYPE_FIRE, TYPE_GRASS) == TYPE_CHART_RESIST, "火防草 = 0.5x(2)");
        check(staticdb_type_multiplier_q2(&db, TYPE_WATER, TYPE_WATER) == TYPE_CHART_RESIST, "水防水 = 0.5x(2)");

        /* 等倍 1.0 (q2=4) */
        check(staticdb_type_multiplier_q2(&db, TYPE_NORMAL, TYPE_NORMAL) == TYPE_CHART_NEUTRAL, "一般防一般 = 1.0x(4)");
        check(staticdb_type_multiplier_q2(&db, TYPE_NORMAL, TYPE_FIRE) == TYPE_CHART_NEUTRAL, "一般防火 = 1.0x(4)");

        /* 加倍 2.0 (q2=8) */
        check(staticdb_type_multiplier_q2(&db, TYPE_FIRE, TYPE_WATER) == TYPE_CHART_WEAK, "火防水 = 2.0x(8)");
        check(staticdb_type_multiplier_q2(&db, TYPE_WATER, TYPE_GRASS) == TYPE_CHART_WEAK, "水防草 = 2.0x(8)");
        check(staticdb_type_multiplier_q2(&db, TYPE_GRASS, TYPE_FIRE) == TYPE_CHART_WEAK, "草防火 = 2.0x(8)");
        check(staticdb_type_multiplier_q2(&db, TYPE_NORMAL, TYPE_FIGHTING) == TYPE_CHART_WEAK, "一般防格鬥 = 2.0x(8)");

        /* Stellar (18) / Typeless (19)：所有攻防皆等倍 4 */
        bool stellar_row_ok = true, stellar_col_ok = true;
        for (uint8_t i = 0; i < TYPE_CHART_DIM; i++) {
            if (staticdb_type_multiplier_q2(&db, TYPE_STELLAR, i) != TYPE_CHART_NEUTRAL) stellar_row_ok = false;
            if (staticdb_type_multiplier_q2(&db, i, TYPE_STELLAR) != TYPE_CHART_NEUTRAL) stellar_col_ok = false;
            if (staticdb_type_multiplier_q2(&db, TYPE_TYPELESS, i) != TYPE_CHART_NEUTRAL) stellar_row_ok = false;
        }
        check(stellar_row_ok, "Stellar/Typeless 防守列全為等倍(4)");
        check(stellar_col_ok, "Stellar 進攻行全為等倍(4)");

        /* 越界 */
        check(staticdb_type_multiplier_q2(&db, 99, 0) == TYPE_CHART_NEUTRAL, "越界屬性安全回等倍");
    }

    /* --------------------------------------------------------------------- */
    section("8. PCG32 確定性與已知向量");
    /* --------------------------------------------------------------------- */
    {
        PCG32_Rng a, b;
        pcg32_seed(&a, 42u, 54u);
        pcg32_seed(&b, 42u, 54u);

        /* PCG32 官方示範測試向量（pcg32_srandom_r(&rng, 42u, 54u)） */
        uint32_t first = pcg32_next(&a);
        uint32_t second = pcg32_next(&a);
        check(first == 0xA15C02B7u, "PCG32(42,54) 首值 = 0xA15C02B7，實得 0x%08X", first);
        check(second == 0x7B47F409u, "PCG32(42,54) 次值 = 0x7B47F409，實得 0x%08X", second);

        /* 同 seed 連續 1000 個輸出完全可重現（使用獨立兩組 RNG，避免消耗次數不同） */
        PCG32_Rng r1, r2;
        pcg32_seed(&r1, 123456789u, 7u);
        pcg32_seed(&r2, 123456789u, 7u);
        bool repeatable = true;
        for (int i = 0; i < 1000; i++) {
            if (pcg32_next(&r1) != pcg32_next(&r2)) { repeatable = false; break; }
        }
        check(repeatable, "同 seed 連續 1000 個輸出完全一致");

        /* 不同 seed 應產生不同序列 */
        PCG32_Rng c;
        pcg32_seed(&c, 43u, 54u);
        check(pcg32_next(&c) != first, "不同 seed 產生不同輸出");

        /* bounded 範圍 */
        PCG32_Rng d;
        pcg32_seed(&d, 7u, 1u);
        bool bounded_ok = true;
        for (int i = 0; i < 10000; i++) {
            uint32_t r = pcg32_bounded(&d, 16u);
            if (r >= 16u) { bounded_ok = false; break; }
        }
        check(bounded_ok, "pcg32_bounded(16) 全部落在 [0,16)");
        check(pcg32_bounded(&d, 0u) == 0u, "pcg32_bounded(0) 回傳 0");
    }

    /* --------------------------------------------------------------------- */
    section("9. Reg M-D RulesetMask 抽樣合法性");
    /* --------------------------------------------------------------------- */
    {
        FILE* fp = fopen(ruleset_path, "rb");
        check(fp != NULL, "開啟 ruleset_reg_md.bin 成功（%s）", ruleset_path);
        if (fp) {
            RulesetMask* mask = (RulesetMask*)malloc(sizeof(RulesetMask));
            size_t got = fread(mask, 1, sizeof(RulesetMask), fp);
            fclose(fp);
            check(got == sizeof(RulesetMask), "ruleset_reg_md.bin 大小 == %zu，實得 %zu", sizeof(RulesetMask), got);
            if (got == sizeof(RulesetMask)) {
                /* 合法抽查：皮卡丘、噴火龍、烈咬陸鯊應合法 */
                check((mask->species_mask_bits[25 >> 4] & (1u << (25 & 15))) != 0, "Reg M-D 皮卡丘合法");
                check((mask->species_mask_bits[6 >> 4] & (1u << (6 & 15))) != 0, "Reg M-D 噴火龍合法");
                check((mask->species_mask_bits[445 >> 4] & (1u << (445 & 15))) != 0, "Reg M-D 烈咬陸鯊合法");
                /* 非法抽查：超夢(150)、故勒頓(1007) 應非法 */
                check((mask->species_mask_bits[150 >> 4] & (1u << (150 & 15))) == 0, "Reg M-D 超夢非法");
                check((mask->species_mask_bits[1007 >> 4] & (1u << (1007 & 15))) == 0, "Reg M-D 故勒頓非法");
                /* Mega 型態：噴火龍 Mega-X (6,2) 合法 */
                check((mask->forme_mask_bits[6][0] & (1ULL << 2)) != 0, "Reg M-D Mega-X 型態合法");
                /* ruleset_flags 應允許太晶與 Mega、OTS */
                check((mask->ruleset_flags & RULESET_ALLOW_TERA) != 0, "ruleset 允許太晶化");
                check((mask->ruleset_flags & RULESET_ALLOW_MEGA) != 0, "ruleset 允許 Mega 進化");
                check((mask->ruleset_flags & RULESET_OTS) != 0, "ruleset 採 OTS 開表");
                check(mask->ruleset_flags == (RULESET_ALLOW_TERA | RULESET_ALLOW_MEGA | RULESET_OTS |
                                              RULESET_SPECIES_CLAUSE | RULESET_ITEM_CLAUSE),
                      "ruleset_flags 全五項皆啟用，實得 0x%02X", (unsigned)mask->ruleset_flags);
                check(mask->restricted_limit == 0, "Reg M-D 一級神限制 0，實得 %u", (unsigned)mask->restricted_limit);
                check(mask->bring_count == 4, "Reg M-D 帶出 4 隻，實得 %u", (unsigned)mask->bring_count);

                /* ruleset_is_legal_mon 正向 */
                MonConfig cfg;
                memset(&cfg, 0, sizeof(cfg));
                cfg.species_id = 6;        /* 噴火龍 */
                cfg.forme_id = 0;
                cfg.ability_id = 66;       /* 猛火（若不存在 mask 仍可能為 0 → 先查表再填） */
                cfg.item_id = 0;
                cfg.moves[0] = 182;        /* 守住 */
                /* 特性 66 是否合法不確定 → 直接以 mask 查詢後的結果為主 */
                bool ability_ok = (cfg.ability_id < ABILITY_MAX) &&
                    ((mask->ability_mask_bits[cfg.ability_id >> 4] & (1u << (cfg.ability_id & 15))) != 0);
                if (!ability_ok) cfg.ability_id = 0;
                bool legal = ruleset_is_legal_mon(mask, &cfg);
                check(legal, "噴火龍 + 守住 在 Reg M-D 合法");

                /* 非法型態（超極巨化 forme 1）與越界 forme 必須被拒絕 */
                cfg.forme_id = 1;
                check(!ruleset_is_legal_mon(mask, &cfg), "噴火龍超極巨化型態在 Reg M-D 非法");
                cfg.forme_id = 200;
                check(!ruleset_is_legal_mon(mask, &cfg), "forme_id=200 越界必須非法");
                cfg.forme_id = 0;

                /* 非法招式（太晶爆發在 Reg M-D 未開放）必須被拒絕 */
                cfg.moves[1] = 849;
                check(!ruleset_is_legal_mon(mask, &cfg), "太晶爆發在 Reg M-D 未開放（招式遮罩）");
                cfg.moves[1] = 0;

                cfg.species_id = 150;      /* 超夢 */
                check(!ruleset_is_legal_mon(mask, &cfg), "超夢在 Reg M-D 非法");
            }
            free(mask);
        }

        /* all-dex mask 應全部合法 */
        FILE* fa = fopen(all_path, "rb");
        check(fa != NULL, "開啟 ruleset_all_dex.bin 成功");
        if (fa) {
            RulesetMask* all = (RulesetMask*)malloc(sizeof(RulesetMask));
            size_t got = fread(all, 1, sizeof(RulesetMask), fa);
            fclose(fa);
            check(got == sizeof(RulesetMask), "ruleset_all_dex.bin 大小正確");
            if (got == sizeof(RulesetMask)) {
                check((all->species_mask_bits[150 >> 4] & (1u << (150 & 15))) != 0, "all-dex 超夢合法");
                check((all->species_mask_bits[1007 >> 4] & (1u << (1007 & 15))) != 0, "all-dex 故勒頓合法");
                check((all->move_mask_bits[849 >> 4] & (1u << (849 & 15))) != 0, "all-dex 太晶爆發合法");
                check(all->restricted_limit == 2, "all-dex restricted_limit == 2，實得 %u", (unsigned)all->restricted_limit);
            }
            free(all);
        }
    }

    staticdb_free(&db);

    printf("\n==================================================\n");
    printf("M1 test_staticdb 結果：PASS=%d FAIL=%d\n", g_pass, g_fail);
    printf("==================================================\n");
    return (g_fail == 0) ? 0 : 1;
}
