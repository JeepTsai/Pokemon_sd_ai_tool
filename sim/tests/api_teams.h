/*
 * api_teams.h — test_api.c 與 bench/bench_throughput.c 共用之 Reg M-D 隊伍（M4-a）
 *
 * 資料來源：data/static/species.csv + moves.csv（registry lock ID）。
 * 全部成員 species regmd_legal=True（Chi-Yu 等非法種不在此列）；
 * 全部招式 moves.csv regmd_legal=True（ruleset_reg_md.bin 之 move mask 可過）。
 * 能力值：CL stat points 合計 66（HP/Atk/Def/SpA/SpD/Spe = 16/16/10/10/10/4）、
 * 等級 50、性格 0（Hardy 中性）。招式選型以 M3 校準涵蓋之路徑為主
 * （直傷＋常見 secondary＋spread＋fakeout/protect/sucker 先制），無道具、
 * 無 Mega/太晶宣告（那些路徑由 test_turn 案例群校準，吞吐 bench 不涉入）。
 *
 * 注意：本檔三個陣列（API_TEAM_A/B/LEADS）必須被每一個引入它的 .c 全部使用，
 * 否則 -Wunused-const-variable × -Werror 直接擋編譯——目前僅 test_api.c 與
 * bench_throughput.c 引入，兩者皆全用。
 */
#ifndef SIM_API_TEAMS_H
#define SIM_API_TEAMS_H

#include "state.h"

/* 12 bytes/mon 之便捷建構（ designated initializer；欄位見 state.h MonConfig）。 */
#define API_MON(sp, ab, mv0, mv1, mv2, mv3)                                \
    {                                                                      \
        .species_id = (sp), .item_id = ITEM_NONE, .ability_id = (ab),       \
        .moves = {(mv0), (mv1), (mv2), (mv3)}, .forme_id = 0u,             \
        .level = 50u, .evs = {16, 16, 10, 10, 10, 4},                      \
        .ivs = {0, 0, 0, 0, 0, 0}, .nature_id = 0u, .tera_type = 0u,       \
        .happiness = 0u, .gender = 0u                                      \
    }

/* Side A：物理取向（Kangaskhan 帶 Fake Out——rollout 之 -3 過濾器活路徑）。 */
static const MonConfig API_TEAM_A[TEAM_SIZE] = {
    API_MON(445u, 24u, 89u, 157u, 258u, 182u),   /* Garchomp / Rough Skin：Earthquake, Rock Slide, Crunch, Protect */
    API_MON(149u, 39u, 127u, 58u, 261u, 182u),    /* Dragonite / Inner Focus：Waterfall, Ice Beam, Extreme Speed, Protect */
    API_MON(130u, 22u, 127u, 258u, 439u, 182u),   /* Gyarados / Intimidate：Waterfall, Crunch, Ice Fang, Protect */
    API_MON(143u, 47u, 34u, 89u, 258u, 182u),    /* Snorlax / Thick Fat：Body Slam, Earthquake, Crunch, Protect */
    API_MON(115u, 48u, 268u, 405u, 34u, 258u),   /* Kangaskhan / Early Bird：Fake Out, Sucker Punch, Body Slam, Crunch */
    API_MON(142u, 46u, 157u, 258u, 89u, 182u),   /* Aerodactyl / Pressure：Rock Slide, Crunch, Earthquake, Protect */
};

/* Side B：特攻取向。 */
static const MonConfig API_TEAM_B[TEAM_SIZE] = {
    API_MON(1000u, 283u, 263u, 94u, 202u, 182u), /* Gholdengo：Shadow Ball, Psychic, Giga Drain, Protect */
    API_MON(1018u, 5u, 57u, 85u, 258u, 182u),    /* Archaludon / Sturdy：Surf, Thunderbolt, Crunch, Protect */
    API_MON(1019u, 306u, 202u, 188u, 58u, 182u), /* Hydrapple：Giga Drain, Sludge Bomb, Ice Beam, Protect */
    API_MON(1013u, 299u, 202u, 263u, 53u, 182u), /* Sinistcha / Hospitality：Giga Drain, Shadow Ball, Flamethrower, Protect */
    API_MON(970u, 295u, 188u, 262u, 94u, 182u),  /* Glimmora / Toxic Debris：Sludge Bomb, Ancient Power, Psychic, Protect */
    API_MON(121u, 30u, 57u, 58u, 85u, 94u),      /* Starmie / Natural Cure：Surf, Ice Beam, Thunderbolt, Psychic */
};

/* leads：[a_slot0, a_slot1, b_slot0, b_slot1] 之 team_idx。 */
static const int API_LEADS[4] = {0, 1, 0, 1};

#endif /* SIM_API_TEAMS_H */
