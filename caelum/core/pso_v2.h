/* pso_v2.h - readable core: the PSO V2 32-bit stream generator.
 *
 * Ported from tools/psocrypt.py: class V2, which mirrors the DOL routines
 * PSO3_V2Crypt_Init (0x8002A7E8) / PSO3_V2Crypt_Next (0x8002A73C) /
 * PSO3_V2Crypt_Mix (0x8002A794). It is a 56-word subtractive lagged generator:
 * after a seed-dependent setup and four mixes, each `next` advances the index and
 * re-mixes once it wraps. The same generator drives save encryption and the
 * battle randomness stream.
 *
 * `pso_v2_crypt_inplace` XORs the buffer with the stream one BIG-ENDIAN dword at
 * a time (self-inverse for the same seed/state).
 */
#ifndef PSO_V2_H
#define PSO_V2_H

#include <stdint.h>
#include <string.h>

typedef struct {
    uint32_t W[56];
    int i;
} PsoV2;

static inline void pso_v2_mix(PsoV2* s) {
    int i;
    for (i = 1; i <= 24; i++)  s->W[i] = s->W[i] - s->W[i + 31];
    for (i = 25; i <= 55; i++) s->W[i] = s->W[i] - s->W[i - 24];
}

static inline void pso_v2_init(PsoV2* s, uint32_t seed) {
    uint32_t k = 1, j = seed;
    int n, t;
    memset(s->W, 0, sizeof(s->W));
    s->W[55] = seed;
    for (n = 1; n <= 54; n++) {
        int idx = (21 * n) % 55;
        s->W[idx] = k;
        k = j - k;
        j = s->W[idx];
    }
    for (t = 0; t < 4; t++) pso_v2_mix(s);
    s->i = 55;
}

static inline uint32_t pso_v2_next(PsoV2* s) {
    s->i++;
    if (s->i > 55) { pso_v2_mix(s); s->i = 1; }
    return s->W[s->i];
}

/* XOR the buffer with the stream (big-endian words); self-inverse. */
static inline void pso_v2_crypt_inplace(PsoV2* s, uint8_t* buf, uint32_t len) {
    uint32_t o;
    for (o = 0; o + 4u <= len; o += 4u) {
        uint32_t w = ((uint32_t)buf[o] << 24) | ((uint32_t)buf[o + 1] << 16) |
                     ((uint32_t)buf[o + 2] << 8) | buf[o + 3];
        w ^= pso_v2_next(s);
        buf[o]     = (uint8_t)(w >> 24);
        buf[o + 1] = (uint8_t)(w >> 16);
        buf[o + 2] = (uint8_t)(w >> 8);
        buf[o + 3] = (uint8_t)w;
    }
}

/* gameplay [0,1) value over the V2 stream: (next >> 16) / 65536 */
static inline double pso_v2_rand01(PsoV2* s) {
    return (double)(pso_v2_next(s) >> 16) / 65536.0;
}

/* the battle seed helper FUN_8038D970: ((u >> 32) << 26) | ((u & 0xFFFFFFFF) >> 6) */
static inline uint32_t pso_v2_seed_from_time(uint64_t timebase) {
    return (uint32_t)(((timebase >> 32) << 26) | ((timebase & 0xFFFFFFFFull) >> 6));
}

#endif /* PSO_V2_H */
