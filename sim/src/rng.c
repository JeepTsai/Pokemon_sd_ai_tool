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

/* ------------------------------------------------------------------------- */
/* Gen5 LCG（M3+；prng.ts Gen5RNG 1:1 移植）                                   */
/* ------------------------------------------------------------------------- */

#define GEN5_MULT 0x5D588B656C078965ULL
#define GEN5_ADD  0x00269EC3ULL

void gen5_seed(Gen5Rng* rng, uint32_t w0, uint32_t w1, uint32_t w2, uint32_t w3) {
    rng->x = ((uint64_t)(w0 & 0xFFFFu) << 48) |
             ((uint64_t)(w1 & 0xFFFFu) << 32) |
             ((uint64_t)(w2 & 0xFFFFu) << 16) |
              (uint64_t)(w3 & 0xFFFFu);
}

void gen5_get_words(const Gen5Rng* rng, uint32_t out_words[4]) {
    out_words[0] = (uint32_t)((rng->x >> 48) & 0xFFFFu);
    out_words[1] = (uint32_t)((rng->x >> 32) & 0xFFFFu);
    out_words[2] = (uint32_t)((rng->x >> 16) & 0xFFFFu);
    out_words[3] = (uint32_t)(rng->x & 0xFFFFu);
}

uint32_t gen5_next(Gen5Rng* rng) {
    rng->x = rng->x * GEN5_MULT + GEN5_ADD;
    return (uint32_t)(rng->x >> 32);
}

uint32_t gen5_random(Gen5Rng* rng, uint32_t n) {
    /* prng.random(n) = Math.floor(next * n / 2^32)；n=0 時 Showdown 走
     * `Math.floor(result * from / 2^32)`（from=0）→ 恆 0。 */
    if (n == 0u) {
        (void)gen5_next(rng);
        return 0u;
    }
    return (uint32_t)(((uint64_t)gen5_next(rng) * (uint64_t)n) >> 32u);
}

uint32_t gen5_random_from(Gen5Rng* rng, uint32_t from, uint32_t to) {
    /* prng.random(from, to) = floor(next * (to-from) / 2^32) + from；
     * to == 0 時 Showdown 走單參數路徑（此處呼叫端保證 to > from）。 */
    if (to <= from) {
        return gen5_random(rng, from);
    }
    return gen5_random(rng, to - from) + from;
}
