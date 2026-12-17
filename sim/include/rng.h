/*
 * rng.h — 確定性 PCG32 隨機數（M1/M2）
 *
 * 鐵則：所有隨機行為由明確 seed 驅動，同 seed 必須可重現同對局。
 * 不得使用任何全域可變狀態；PCG32_Rng 以值語意隨 BattleState 一起 memcpy / 複製。
 */
#ifndef SIM_RNG_H
#define SIM_RNG_H

#include <stdint.h>

#ifdef __cplusplus
extern "C" {
#endif

typedef struct {
    uint64_t state;
    uint64_t inc;   /* 必須為奇數 */
} PCG32_Rng;

/* 以 seed 與 sequence 初始化（PCG32 標準初始化流程）。seq=0 為預設 stream。 */
void pcg32_seed(PCG32_Rng* rng, uint64_t seed, uint64_t seq);

/* 產生下一個 32-bit 亂數。 */
uint32_t pcg32_next(PCG32_Rng* rng);

/* 產生 [0, bound) 的均勻亂數（Lemire multiply-shift；bound==0 回傳 0）。 */
uint32_t pcg32_bounded(PCG32_Rng* rng, uint32_t bound);

#ifdef __cplusplus
}
#endif

#endif /* SIM_RNG_H */
