/*
 * bench_throughput.c — M4 正式吞吐量基準（N-b；WORKLOG 批五起懸置至今入庫）
 *
 * 量測：同一對 Reg M-D 合法隊伍、內建隨機合法策略之完整對局
 * （sim_rollout_batch：開局構建 → 逐回合 choice/step → 擊倒替換 → 終局），
 * 於 1/2/4/max 執行緒檔位量測 games/sec，並以結果陣列 FNV 聚合指紋驗證
 * OpenMP 確定性（各檔位必須逐 byte 一致，否則 verdict FAIL、exit 1）。
 *
 * 用法：bench_throughput [static_dir] [n_games] [max_turns]
 *   預設 ../data/static、20000 場、回合上限 300。
 * 退出碼：0 = 確定性 PASS；1 = 確定性 FAIL 或 init 失敗。
 * 量測噪音（M4-d 複驗 N5）：首輪含冷快取/頻率調整，吞吐低於穩態——
 * 比較基準取第二次起（或重跑多次）；指紋不受噪音影響。
 *
 * 注意：吞吐數字隨機器而異——M4 驗收數字（單機 8 執行緒 ≥ 數千場/秒）
 * 以本檔輸出記錄於 WORKLOG；無 -fopenmp 之建置（sanitize-trap）僅供記憶體
 * 安全複驗，量測無意義。
 */
#include "api.h"
#include "api_teams.h"

#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <time.h>

#ifdef _OPENMP
#include <omp.h>
#endif

static double wall_seconds(void) {
#ifdef _OPENMP
    return omp_get_wtime();
#else
    return (double)clock() / (double)CLOCKS_PER_SEC;
#endif
}

static int max_threads(void) {
#ifdef _OPENMP
    return omp_get_max_threads();
#else
    return 1;
#endif
}

static void set_threads(int n) {
#ifdef _OPENMP
    omp_set_num_threads(n);
#else
    (void)n;
#endif
}

/* 結果陣列聚合指紋（FNV-1a32 over 全部 RolloutResult）。 */
static uint32_t aggregate(const RolloutResult* r, int n) {
    uint32_t h = 0x811C9DC5u;
    const uint8_t* p = (const uint8_t*)r;
    const size_t len = (size_t)n * sizeof(RolloutResult);
    for (size_t i = 0; i < len; i++) {
        h ^= (uint32_t)p[i];
        h *= 0x01000193u;
    }
    return h;
}

int main(int argc, char** argv) {
    const char* static_dir = (argc >= 2) ? argv[1] : "../data/static";
    const int n_games = (argc >= 3) ? atoi(argv[2]) : 20000;
    const int max_turns = (argc >= 4) ? atoi(argv[3]) : 300;

    char db_path[512];
    char ruleset_path[512];
    snprintf(db_path, sizeof(db_path), "%s/staticdb.bin", static_dir);
    snprintf(ruleset_path, sizeof(ruleset_path), "%s/ruleset_reg_md.bin",
             static_dir);

    const int rc = sim_init(db_path, ruleset_path);
    if (rc != SIM_OK) {
        printf("[bench] sim_init 失敗：%d（路徑 %s）\n", rc, db_path);
        return 1;
    }

    RolloutResult* results =
        (RolloutResult*)malloc((size_t)n_games * sizeof(RolloutResult));
    if (results == NULL) {
        printf("[bench] OOM\n");
        sim_shutdown();
        return 1;
    }

    /* 檔位：1/2/4 + 機器最大執行緒（去重）。 */
    int tcs[8];
    int n_tc = 0;
    const int mt = max_threads();
    const int base_tcs[3] = {1, 2, 4};
    for (int i = 0; i < 3; i++) tcs[n_tc++] = base_tcs[i];
    if (mt > 4) {
        for (int i = 0; i < n_tc; i++) {
            if (tcs[i] == mt) break;
            if (i == n_tc - 1) tcs[n_tc++] = mt;
        }
    }

    printf("[bench] n_games=%d max_turns=%d sizeof(BattleState)=%u "
           "OMP=%s max_threads=%d\n",
           n_games, max_turns, (unsigned)sizeof(BattleState),
#ifdef _OPENMP
           "on",
#else
           "off",
#endif
           mt);
    printf("[bench] %-7s %10s %12s %9s %7s %7s %6s %8s %10s\n", "threads",
           "time_s", "games/sec", "avg_turn", "win_A%", "win_B%", "draw",
           "retries", "agg_fnv");

    uint32_t ref_agg = 0;
    int ref_set = 0;
    int all_match = 1;
    double best_gps = 0.0;
    const uint64_t base_seed = 0x5EEDC0DE5EEDULL;

    for (int ti = 0; ti < n_tc; ti++) {
        const int nt = tcs[ti];
        set_threads(nt);
        const double t0 = wall_seconds();
        const int brc = sim_rollout_batch(API_TEAM_A, API_TEAM_B, API_LEADS,
                                          base_seed, n_games, max_turns,
                                          results);
        const double dt = wall_seconds() - t0;
        if (brc != SIM_OK) {
            printf("[bench] rollout 失敗：%d\n", brc);
            free(results);
            sim_shutdown();
            return 1;
        }
        int wins_a = 0, wins_b = 0, draws = 0;
        long turns_sum = 0;
        unsigned retries = 0;
        for (int i = 0; i < n_games; i++) {
            if (results[i].winner == 0) wins_a++;
            else if (results[i].winner == 1) wins_b++;
            else draws++;
            turns_sum += results[i].turns;
            retries += results[i].choice_retries;
        }
        const uint32_t agg = aggregate(results, n_games);
        const double gps = (double)n_games / dt;
        if (gps > best_gps) best_gps = gps;
        printf("[bench] %-7d %10.3f %12.0f %9.1f %7d %7d %6d %8u %10x\n",
               nt, dt, gps, (double)turns_sum / (double)n_games,
               wins_a * 100 / n_games, wins_b * 100 / n_games, draws, retries,
               agg);
        if (!ref_set) {
            ref_agg = agg;
            ref_set = 1;
        } else if (agg != ref_agg) {
            all_match = 0;
        }
    }

    printf("[bench] 確定性：1T vs 各檔位聚合指紋 %s\n",
           all_match ? "PASS（逐 byte 一致）" : "FAIL");
    printf("[bench] 峰值吞吐：%.0f 場/秒（M4 驗收門檻：8 執行緒 ≥ 3000 → %s）\n",
           best_gps, best_gps >= 3000.0 ? "達標" : "未達標（見 WORKLOG 記錄）");

    free(results);
    sim_shutdown();
    return all_match ? 0 : 1;
}
