/* pso_prs.h - readable core: Sega PRS decompression (LZ77 variant).
 *
 * Ported from tools/prs.py, which mirrors PSO3_PRS_DecompressCore. Control bits
 * are consumed LSB-first from control bytes interleaved with the data stream:
 *   1            -> literal byte
 *   0 0 b b      -> short copy: len = bb + 2, offset = next_byte - 0x100
 *   0 1          -> long copy: 16-bit LE word w; offset = (w >> 3) - 0x2000;
 *                   len = (w & 7) + 2, or (w & 7) == 0 -> next_byte + 1; w == 0 ends
 * Offsets are negative, relative to the current output position.
 *
 * `pso_prs_decompress` returns the output length, or -1 on a truncated/over-
 * running stream. `*consumed` (optional) receives the input bytes used.
 * A null destination validates/measures without allocating decoded storage.
 */
#ifndef PSO_PRS_H
#define PSO_PRS_H

#include <stdint.h>

static inline int pso_prs_decompress(const uint8_t* src, uint32_t src_len,
                                     uint8_t* dst, uint32_t dst_cap,
                                     uint32_t* consumed) {
    uint32_t i = 0, o = 0, bits = 0, nb = 0;
    for (;;) {
        int b;
        if (nb == 0) { if (i >= src_len) return -1; bits = src[i++]; nb = 8; }
        b = (int)(bits & 1u); bits >>= 1; nb--;
        if (b) {
            if (i >= src_len || o >= dst_cap) return -1;
            if (dst) dst[o] = src[i];
            o++; i++;
            continue;
        }
        if (nb == 0) { if (i >= src_len) return -1; bits = src[i++]; nb = 8; }
        b = (int)(bits & 1u); bits >>= 1; nb--;
        int off, len;
        if (b) {                                        /* long copy */
            uint32_t w;
            if (i + 2u > src_len) return -1;
            w = (uint32_t)src[i] | ((uint32_t)src[i + 1] << 8); i += 2;
            if (w == 0) break;                          /* end marker */
            off = (int)(w >> 3) - 0x2000;
            len = (int)(w & 7u);
            if (len == 0) { if (i >= src_len) return -1; len = src[i++] + 1; }
            else len += 2;
        } else {                                        /* short copy: 2-bit len */
            int a, c;
            if (nb == 0) { if (i >= src_len) return -1; bits = src[i++]; nb = 8; }
            a = (int)(bits & 1u); bits >>= 1; nb--;
            if (nb == 0) { if (i >= src_len) return -1; bits = src[i++]; nb = 8; }
            c = (int)(bits & 1u); bits >>= 1; nb--;
            len = ((a << 1) | c) + 2;
            if (i >= src_len) return -1;
            off = (int)src[i++] - 0x100;
        }
        for (int k = 0; k < len; k++) {
            int pos = (int)o + off;
            if (o >= dst_cap || pos < 0) return -1;
            if (dst) dst[o] = dst[pos];
            o++;
        }
    }
    if (consumed) *consumed = i;
    return (int)o;
}

#endif /* PSO_PRS_H */
