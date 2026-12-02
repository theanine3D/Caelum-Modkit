// ADX type 3 block codec for Caelum Modkit, matching runtime/host_audio.c adx_open/adx_block.
//   adx_bridge decode in.adx out.pcm     raw interleaved s16le, header sample count
//   adx_bridge encode in.pcm out.frames CHANNELS RATE HIGHPASS     18-byte blocks only
//   adx_bridge dspdec in.dsp coef.bin SAMPLES out.pcm     MusyX DSP-ADPCM, as samp_decode
//   adx_bridge dspenc in.pcm coef.bin out.dsp             using the given 8 predictor pairs
#include <cmath>
#include <cstdint>
#include <cstdio>
#include <cstdlib>
#include <vector>

#include "bridge_main.h"

using Bytes = std::vector<uint8_t>;

static bool load(const bchar* path, Bytes& out) {
    FILE* f = bridge_open(path, false);
    if (!f) return false;
    fseek(f, 0, SEEK_END);
    long size = ftell(f);
    fseek(f, 0, SEEK_SET);
    out.resize(size < 0 ? 0 : (size_t)size);
    bool ok = size >= 0 && (out.empty() || fread(out.data(), 1, out.size(), f) == out.size());
    fclose(f);
    return ok;
}

static bool save(const bchar* path, const void* data, size_t size) {
    FILE* f = bridge_open(path, true);
    if (!f) return false;
    bool ok = size == 0 || fwrite(data, 1, size, f) == size;
    return fclose(f) == 0 && ok;
}

static void coefficients(uint32_t highpass, uint32_t rate, int& c1, int& c2) {
    double z = cos(2.0 * 3.14159265358979 * (double)highpass / (double)rate);
    double a = 1.41421356237 - z, b = 1.41421356237 - 1.0;
    double c = (a - sqrt((a + b) * (a - b))) / b;
    c1 = (int)floor(c * 8192.0);
    c2 = (int)floor(c * c * -4096.0);
}

static uint32_t be(const uint8_t* p, int n) {
    uint32_t v = 0;
    for (int i = 0; i < n; i++) v = v << 8 | p[i];
    return v;
}

static int clamp16(int s) { return s > 32767 ? 32767 : s < -32768 ? -32768 : s; }

static int decode(const bchar* in, const bchar* out) {
    Bytes d;
    if (!load(in, d) || d.size() < 0x14) return 2;
    uint32_t start = be(&d[2], 2) + 4, ch = d[7], rate = be(&d[8], 4), total = be(&d[12], 4), hp = be(&d[16], 2);
    if (d[0] != 0x80 || d[4] != 3 || d[5] != 18 || d[6] != 4 || ch < 1 || ch > 2 || !rate) return 3;
    int c1, c2;
    coefficients(hp, rate, c1, c2);
    std::vector<int16_t> pcm((size_t)total * ch);
    int h1[2] = {0, 0}, h2[2] = {0, 0};
    for (uint32_t frame = 0; frame * 32ull < total; frame++) {
        size_t at = start + (size_t)frame * 18 * ch;
        if (at + 18 * ch > d.size()) return 4;
        for (uint32_t c = 0; c < ch; c++) {
            const uint8_t* p = &d[at + 18 * c];
            uint32_t word = be(p, 2);
            if (word == 0x8001) return 4;
            int scale = (int)(word & 0x1FFF) + 1;
            for (uint32_t i = 0; i < 32; i++) {
                int nib = (i & 1) ? (p[2 + i / 2] & 0xF) : (p[2 + i / 2] >> 4);
                if (nib & 8) nib -= 16;
                int s = clamp16(nib * scale + ((c1 * h1[c] + c2 * h2[c]) >> 12));
                h2[c] = h1[c];
                h1[c] = s;
                uint64_t index = (uint64_t)frame * 32 + i;
                if (index < total) pcm[index * ch + c] = (int16_t)s;
            }
        }
    }
    return save(out, pcm.data(), pcm.size() * 2) ? 0 : 2;
}

// Closed-loop trial of one 32-sample block; returns squared error and writes its nibbles.
static double trial(const int* x, int scale, int c1, int c2, int& h1, int& h2, uint8_t* nibbles) {
    double error = 0;
    int a = h1, b = h2;
    for (int i = 0; i < 32; i++) {
        int predicted = (c1 * a + c2 * b) >> 12;
        int residual = x[i] - predicted;
        int q = (int)lround((double)residual / scale);
        q = q > 7 ? 7 : q < -8 ? -8 : q;
        int s = clamp16(q * scale + predicted);
        nibbles[i] = (uint8_t)(q & 0xF);
        double e = x[i] - s;
        error += e * e;
        b = a;
        a = s;
    }
    h1 = a;
    h2 = b;
    return error;
}

static int encode(const bchar* in, const bchar* out, int ch, int rate, int hp) {
    Bytes raw;
    if (!load(in, raw) || ch < 1 || ch > 2 || rate <= 0) return 2;
    size_t samples = raw.size() / 2 / ch;
    int c1, c2;
    coefficients((uint32_t)hp, (uint32_t)rate, c1, c2);
    size_t frames = (samples + 31) / 32;
    Bytes result(frames * 18 * ch);
    const int16_t* pcm = (const int16_t*)raw.data();
    int h1[2] = {0, 0}, h2[2] = {0, 0};
    static const double factors[] = {0.6, 0.75, 0.9, 1.0, 1.15, 1.35, 1.7, 2.2};
    for (size_t frame = 0; frame < frames; frame++) {
        for (int c = 0; c < ch; c++) {
            int x[32];
            for (size_t i = 0; i < 32; i++) {
                size_t index = frame * 32 + i;
                x[i] = index < samples ? pcm[index * ch + c] : 0;
            }
            int a = h1[c], b = h2[c], peak = 0;
            for (int i = 0; i < 32; i++) {
                int predicted = (c1 * a + c2 * b) >> 12;
                int residual = abs(x[i] - predicted);
                if (residual > peak) peak = residual;
                b = a;
                a = x[i];
            }
            double best = -1;
            int best_scale = 1, best_h1 = 0, best_h2 = 0;
            uint8_t best_nibbles[32] = {0};
            for (double factor : factors) {
                int scale = (int)ceil(peak * factor / 7.0);
                scale = scale < 1 ? 1 : scale > 8192 ? 8192 : scale;
                int t1 = h1[c], t2 = h2[c];
                uint8_t nibbles[32];
                double error = trial(x, scale, c1, c2, t1, t2, nibbles);
                if (best < 0 || error < best) {
                    best = error;
                    best_scale = scale;
                    best_h1 = t1;
                    best_h2 = t2;
                    for (int i = 0; i < 32; i++) best_nibbles[i] = nibbles[i];
                }
            }
            h1[c] = best_h1;
            h2[c] = best_h2;
            uint8_t* p = &result[frame * 18 * ch + 18 * c];
            uint32_t word = (uint32_t)best_scale - 1;
            p[0] = (uint8_t)(word >> 8);
            p[1] = (uint8_t)word;
            for (int i = 0; i < 32; i += 2) p[2 + i / 2] = (uint8_t)(best_nibbles[i] << 4 | best_nibbles[i + 1]);
        }
    }
    return save(out, result.data(), result.size()) ? 0 : 2;
}

static bool coefficient_table(const bchar* path, int (*table)[2]) {
    Bytes c;
    if (!load(path, c) || c.size() != 32) return false;
    for (int i = 0; i < 8; i++)
        for (int k = 0; k < 2; k++) table[i][k] = (int16_t)be(&c[i * 4 + k * 2], 2);
    return true;
}

static int dsp_decode(const bchar* in, const bchar* coef, uint32_t samples, const bchar* out) {
    Bytes d;
    int table[8][2];
    if (!load(in, d) || !coefficient_table(coef, table) || d.size() < (samples + 13) / 14 * 8ull) return 2;
    std::vector<int16_t> pcm(samples);
    int h1 = 0, h2 = 0;
    uint32_t k = 0;
    for (size_t f = 0; k < samples; f++) {
        const uint8_t* p = &d[f * 8];
        int c1 = table[p[0] >> 4 & 7][0], c2 = table[p[0] >> 4 & 7][1], sc = p[0] & 0xF;
        for (int i = 0; i < 14 && k < samples; i++) {
            int nib = (i & 1) ? (p[1 + i / 2] & 0xF) : (p[1 + i / 2] >> 4);
            if (nib & 8) nib -= 16;
            int v = clamp16((int)((((int64_t)nib * (1 << sc)) * 2048 + 1024 + c1 * h1 + c2 * h2) >> 11));
            pcm[k++] = (int16_t)v;
            h2 = h1;
            h1 = v;
        }
    }
    return save(out, pcm.data(), pcm.size() * 2) ? 0 : 2;
}

static int dsp_encode(const bchar* in, const bchar* coef, const bchar* out) {
    Bytes raw;
    int table[8][2];
    if (!load(in, raw) || !coefficient_table(coef, table)) return 2;
    size_t samples = raw.size() / 2, frames = (samples + 13) / 14;
    const int16_t* pcm = (const int16_t*)raw.data();
    Bytes result(frames * 8);
    int h1 = 0, h2 = 0;
    for (size_t f = 0; f < frames; f++) {
        int x[14];
        for (size_t i = 0; i < 14; i++) x[i] = f * 14 + i < samples ? pcm[f * 14 + i] : 0;
        double best = -1;
        uint8_t best_header = 0, best_nibbles[14] = {0};
        int best_h1 = 0, best_h2 = 0;
        for (int p = 0; p < 8; p++) {
            for (int sc = 0; sc <= 12; sc++) {
                int a = h1, b = h2;
                double error = 0;
                uint8_t nibbles[14];
                for (int i = 0; i < 14; i++) {
                    int predicted = (1024 + table[p][0] * a + table[p][1] * b) >> 11;
                    int q = (int)lround((double)(x[i] - predicted) / (1 << sc));
                    q = q > 7 ? 7 : q < -8 ? -8 : q;
                    int v = clamp16((int)((((int64_t)q * (1 << sc)) * 2048 + 1024 + table[p][0] * a + table[p][1] * b) >> 11));
                    nibbles[i] = (uint8_t)(q & 0xF);
                    double e = x[i] - v;
                    error += e * e;
                    b = a;
                    a = v;
                }
                if (best < 0 || error < best) {
                    best = error;
                    best_header = (uint8_t)(p << 4 | sc);
                    best_h1 = a;
                    best_h2 = b;
                    for (int i = 0; i < 14; i++) best_nibbles[i] = nibbles[i];
                }
            }
        }
        h1 = best_h1;
        h2 = best_h2;
        uint8_t* o = &result[f * 8];
        o[0] = best_header;
        for (int i = 0; i < 14; i += 2) o[1 + i / 2] = (uint8_t)(best_nibbles[i] << 4 | best_nibbles[i + 1]);
    }
    return save(out, result.data(), result.size()) ? 0 : 2;
}

BRIDGE_MAIN {
    if (argc == 6 && bstring(argv[1]) == BARG("dspdec")) return dsp_decode(argv[2], argv[3], (uint32_t)bridge_int(argv[4]), argv[5]);
    if (argc == 5 && bstring(argv[1]) == BARG("dspenc")) return dsp_encode(argv[2], argv[3], argv[4]);
    if (argc == 4 && bstring(argv[1]) == BARG("decode")) return decode(argv[2], argv[3]);
    if (argc == 7 && bstring(argv[1]) == BARG("encode"))
        return encode(argv[2], argv[3], bridge_int(argv[4]), bridge_int(argv[5]), bridge_int(argv[6]));
    return 1;
}
