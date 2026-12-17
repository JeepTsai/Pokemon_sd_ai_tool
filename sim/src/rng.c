/*
 * rng.c — PCG32 (PCG-XSH-RR 64-bit state) 實作（M1）
 *
 * 參考 PCG 官方 minimal C 實作（pcg32_random_r）：
 *   state = state * 6364136223846793005ULL + inc
 *   xorshifted = ((old >> 18u) ^ old) >> 27u
 *   rot = old >> 59u
 *   return (xorshifted >> rot) | (xorshifted << ((-rot) & 31))
 */
#include "rng.h"

#define PCG32_MULT 6364136223846793005ULL

void pcg32_seed(PCG32_Rng* rng, uint64_t seed, uint64_t seq) {
    rng->state = 0u;
    rng->inc = (seq << 1u) | 1u;
    (void)pcg32_next(rng);
    rng->state += seed;
    (void)pcg32_next(rng);
}

uint32_t pcg32_next(PCG32_Rng* rng) {
    uint64_t oldstate = rng->state;
    rng->state = oldstate * PCG32_MULT + rng->inc;
    uint32_t xorshifted = (uint32_t)(((oldstate >> 18u) ^ oldstate) >> 27u);
    uint32_t rot = (uint32_t)(oldstate >> 59u);
    return (xorshifted >> rot) | (xorshifted << ((0u - rot) & 31u));
}

uint32_t pcg32_bounded(PCG32_Rng* rng, uint32_t bound) {
    if (bound == 0u) return 0u;
    return (uint32_t)(((uint64_t)pcg32_next(rng) * (uint64_t)bound) >> 32u);
}
