/* pso_build.h - which build of the game (PAL / NTSC-U / NTSC-J) this exe was generated from, and which one a disc or
 * a PsoV3.dol belongs to. See pso_ep3_region_builds.md and pso_ep3_ntsc_support_plan.md.
 *
 * The recompiled chunks, the hand ports and every fixed game address are specific to one build, so an exe flavour
 * only runs the disc of its own build. PSO_THIS_BUILD (set by CMake, -DPSO_BUILD=PAL|NTSC|JPN) is the exe's build;
 * hand code can branch with  #if PSO_THIS_BUILD == PSO_BUILD_NTSC  (preprocessor-safe numbers). */
#ifndef PSO_BUILD_H
#define PSO_BUILD_H

#include <stddef.h>

#define PSO_BUILD_NONE 0
#define PSO_BUILD_PAL  1        /* GPSP8P, Europe   */
#define PSO_BUILD_NTSC 2        /* GPSE8P, USA      */
#define PSO_BUILD_JPN  3        /* GPSJ8P, Japan    */

#ifndef PSO_THIS_BUILD
#define PSO_THIS_BUILD PSO_BUILD_PAL
#endif

/* "PAL (Europe)", "NTSC-U (USA)", "NTSC-J (Japan)" */
const char* pso_build_name(int build);
/* the exe file name of a build's flavour: pso_recomp.exe (PAL), pso_recomp_ntsc.exe, pso_recomp_jpn.exe */
const char* pso_build_exe(int build);
/* from the disc's game id: GPSP8P / GPSE8P / GPSJ8P (PSO_BUILD_NONE for anything else) */
int pso_build_from_disc_id(const char* id);
/* from the bytes of a PsoV3.dol (size + FNV-1a 64 of the whole file); PSO_BUILD_NONE when it is none of the known builds */
int pso_build_from_dol(const unsigned char* dol, size_t size);
/* the FNV-1a 64 hash pso_build_from_dol compares (for messages and the builder's disc check) */
unsigned long long pso_build_dol_hash(const unsigned char* dol, size_t size);

#endif
