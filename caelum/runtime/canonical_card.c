#include "canonical_card.h"
#include "pso_build.h"
#include <stdint.h>
#include <stdio.h>
#include <string.h>

enum { CARD_RECORD_COUNT = 700, CARD_RECORD_SIZE = 0x128, CARD_ID_LIMIT = 1024 };
typedef struct { u16 card_id, offset; u8 size, value[15]; } CanonicalCardRule;
#include "canonical_card_rules.inc"
#define COUNT_OF(a) (sizeof(a) / sizeof((a)[0]))

static uint64_t fnv64(const u8* bytes, size_t count) {
    uint64_t value = UINT64_C(0xCBF29CE484222325);
    for (size_t i = 0; i < count; i++) value = (value ^ bytes[i]) * UINT64_C(0x100000001B3);
    return value;
}
static u32 be32(const u8* p) { return (u32)p[0]<<24 | (u32)p[1]<<16 | (u32)p[2]<<8 | p[3]; }

int pso_canonical_card_rules(CPUState* ctx, u32 address, int region, int canonical_override) {
    const CanonicalCardRule* rules;
    size_t count;
    uint64_t source_hash, normalized_hash;
    u8* records[CARD_ID_LIMIT] = {0};
    if (region == PSO_BUILD_PAL) return 1;
    if (region == PSO_BUILD_NTSC) {
        rules = card_rules_usa; count = COUNT_OF(card_rules_usa);
        source_hash = CARD_USA_SOURCE_FNV; normalized_hash = CARD_USA_NORMALIZED_FNV;
    } else if (region == PSO_BUILD_JPN) {
        rules = card_rules_jpn; count = COUNT_OF(card_rules_jpn);
        source_hash = CARD_JPN_SOURCE_FNV; normalized_hash = CARD_JPN_NORMALIZED_FNV;
    } else return 0;
    if (canonical_override) {
        printf("[canonical] card table: canonical mod override, rules preserved\n");
        return 1;
    }
    const size_t bytes = CARD_RECORD_COUNT * CARD_RECORD_SIZE;
    if (!ctx || !ctx->ram || address < GC_RAM_BASE ||
        (u64)(address - GC_RAM_BASE) + bytes > ctx->ram_size) return 0;
    u8* base = ctx->ram + (address - GC_RAM_BASE);
    uint64_t hash = fnv64(base, bytes);
    if (hash == normalized_hash) return 1; /* A repeated load is idempotent. */
    if (hash != source_hash) {
        fprintf(stderr, "[canonical] card table: unrecognized base data (%016llX)\n", (unsigned long long)hash);
        return 0;
    }
    /* Validate the complete write plan before changing even one field. */
    for (unsigned i = 0; i < CARD_RECORD_COUNT; i++) {
        u8* record = base + i * CARD_RECORD_SIZE;
        u32 id = be32(record);
        if (!id || id >= CARD_ID_LIMIT || records[id]) return 0;
        records[id] = record;
    }
    for (size_t i = 0; i < count; i++) {
        const CanonicalCardRule* rule = &rules[i];
        if (rule->card_id >= CARD_ID_LIMIT || !records[rule->card_id] || !rule->size ||
            rule->size > sizeof rule->value || rule->offset + rule->size > CARD_RECORD_SIZE) return 0;
    }
    for (size_t i = 0; i < count; i++) {
        const CanonicalCardRule* rule = &rules[i];
        memcpy(records[rule->card_id] + rule->offset, rule->value, rule->size);
    }
    printf("[canonical] card table: %zu gameplay fields -> common PAL rules; source text retained\n", count);
    return 1;
}
