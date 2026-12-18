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

/* ------------------------------------------------------------------------- */
/* Gen5 LCG（M3+）：Showdown seed "w0,w1,w2,w3"（全數字字首）之 PRNG 1:1 移植。  */
/*   x_{n+1} = x_n * 0x5D588B656C078965 + 0x00269EC3 (mod 2^64)                */
/*   next() 回傳 x >> 32（高 32 bits）                                         */
/* 同 seed 必須與 Showdown prng.ts Gen5RNG 串流逐字一致（M3d 同種子校準基礎）。  */
/* ------------------------------------------------------------------------- */
typedef struct {
    uint64_t x;
} Gen5Rng;

/* 以 4 個 16-bit 亂數字初始化（Showdown PRNGSeed "w0,w1,w2,w3"）。 */
void     gen5_seed(Gen5Rng* rng, uint32_t w0, uint32_t w1, uint32_t w2, uint32_t w3);

/* 取出目前狀態之 4 個 16-bit 亂數字（供校準產生器對照）。 */
void     gen5_get_words(const Gen5Rng* rng, uint32_t out_words[4]);

/* prng.next()：推進一個 frame，回傳高 32 bits。 */
uint32_t gen5_next(Gen5Rng* rng);

/* prng.random(n)：floor(next * n / 2^32)；n==0 時依 Showdown 語意回傳 0。 */
uint32_t gen5_random(Gen5Rng* rng, uint32_t n);

/* prng.random(from, to)：[from, to) 整數。 */
uint32_t gen5_random_from(Gen5Rng* rng, uint32_t from, uint32_t to);

#ifdef __cplusplus
}
#endif

#endif /* SIM_RNG_H */
