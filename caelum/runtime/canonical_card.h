#ifndef PSO_CANONICAL_CARD_H
#define PSO_CANONICAL_CARD_H
#include "core/cpu.h"

/* Normalize a known base-disc table before PAL code copies/unpacks its records.
 * Canonical whole-file mods are already in the common schema and pass through.
 * Failure never modifies guest RAM. Native PAL tables pass through unchanged. */
int pso_canonical_card_rules(CPUState* ctx, u32 address, int source_region, int canonical_override);
#endif
