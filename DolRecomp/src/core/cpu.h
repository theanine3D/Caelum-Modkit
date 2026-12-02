#ifndef DOLRECOMP_CPU_H
#define DOLRECOMP_CPU_H

#include "types.h"

// Minimal CPU support ABI for generated code and CPU tests.

#define GC_MAIN_RAM_SIZE    (24 * 1024 * 1024)
#define GC_RAM_BASE         0x80000000u
#define GC_RAM_UNCACHED     0xC0000000u

#define PPC_EXC_PROGRAM       0x00000001u
#define PPC_EXC_DSI           0x00000002u
#define PPC_EXC_ALIGNMENT     0x00000004u
#define PPC_EXC_SYSTEM_CALL   0x00000008u
#define PPC_EXC_MACHINE_CHECK 0x00000010u

#define PPC_PROGRAM_FP        0x00100000u
#define PPC_PROGRAM_ILLEGAL   0x00080000u
#define PPC_PROGRAM_PRIV      0x00040000u
#define PPC_PROGRAM_TRAP      0x00020000u

#define PPC_DSI_EAR_DISABLED  0x00100000u

#define PPC_VECTOR_MACHINE_CHECK 0x00200u
#define PPC_VECTOR_DSI           0x00300u
#define PPC_VECTOR_ALIGNMENT     0x00600u
#define PPC_VECTOR_PROGRAM       0x00700u
#define PPC_VECTOR_SYSTEM_CALL   0x00C00u

#define PPC_HID2_LSQE   0x80000000u
#define PPC_HID2_PSE    0x20000000u
#define PPC_HID2_LCE    0x10000000u
#define PPC_HID2_DCHERR 0x00800000u
#define PPC_HID2_DCHEE  0x00080000u

typedef struct CPUState CPUState;
typedef u64 (*PPCExternalRead)(CPUState* cpu, u32 ea, u8 size);
typedef void (*PPCExternalWrite)(CPUState* cpu, u32 ea, u64 value, u8 size);
typedef u32 (*PPCExternalRead32)(CPUState* cpu, u32 ea, u8 rid);
typedef void (*PPCExternalWrite32)(CPUState* cpu, u32 ea, u32 value, u8 rid);
typedef void (*PPCInstructionFallback)(CPUState* cpu, u32 raw, u32 cia);
typedef bool (*PPCHostCall)(CPUState* cpu, u32 address);

struct CPUState {
    u32 gpr[32];
    f64 fpr[32];
    f64 ps1[32];
    u32 pc;
    u32 lr;
    u32 ctr;
    u32 cr;
    u32 xer;
    u32 fpscr;
    u32 msr;
    u32 srr0;
    u32 srr1;
    u32 dar;
    u32 dsisr;
    u32 ear;
    u32 hid2;
    u64 timebase;
    u32 sr[16];
    u32 gqr[8];
    u32 exception;
    u32 program_exception;
    u32 tlb_last_vps;
    u32 tlb_last_index;
    u32 tlb_invalidate_count;
    u32 external_addr;
    u32 external_value;
    u8 external_rid;
    u8 external_read_count;
    u8 external_write_count;
    u32 reserve_addr;
    bool reserve_valid;
    u32 locked_cache_tag[512];
    bool locked_cache_valid[512];
    PPCExternalRead external_read;
    PPCExternalWrite external_write;
    PPCExternalRead32 external_read32;
    PPCExternalWrite32 external_write32;
    PPCInstructionFallback instruction_fallback;
    PPCHostCall host_call;
    void* external_user_data;

    u8* ram;
    u32 ram_size;
};
/* optional host fast paths (globals: CPUState's size is part of the recording format). dolrecomp_lc_mem: the
 * 16 KB locked-cache scratchpad at 0xE0000000, accessed directly; dolrecomp_gx_pipe: stores to the GPU
 * write-gather pipe page (0xCC008000), passed straight to the host instead of through external_write */
extern u8* dolrecomp_lc_mem;
extern PPCExternalWrite dolrecomp_gx_pipe;

bool cpu_init(CPUState* cpu);
void cpu_free(CPUState* cpu);
void cpu_reset(CPUState* cpu);

/* guest memory access. The common case - cached main RAM (0x80000000..), the whole access inside it and, for
 * stores, no lwarx reservation to clear - is inline; everything else (the uncached mirror, MMIO and other
 * external addresses, accesses crossing the end of RAM, reservations, unmapped warnings) is the out-of-line
 * *_slow path with the same results. */
u64  mem_read64_slow(CPUState* cpu, u32 addr);
void mem_write64_slow(CPUState* cpu, u32 addr, u64 value);
u32  mem_read32_slow(CPUState* cpu, u32 addr);
void mem_write32_slow(CPUState* cpu, u32 addr, u32 value);
u16  mem_read16_slow(CPUState* cpu, u32 addr);
void mem_write16_slow(CPUState* cpu, u32 addr, u16 value);
u8   mem_read8_slow(CPUState* cpu, u32 addr);
void mem_write8_slow(CPUState* cpu, u32 addr, u8 value);
#define DOLRECOMP_MEM_FAST(n) ((u64)(addr - GC_RAM_BASE) + (n) <= (u64)cpu->ram_size && addr >= GC_RAM_BASE)
#define DOLRECOMP_LC_FAST(n) (dolrecomp_lc_mem && addr >= 0xE0000000u && addr - 0xE0000000u + (n) <= 0x4000u)
#define DOLRECOMP_GX_PIPE ((addr & ~0xFFFu) == 0xCC008000u && dolrecomp_gx_pipe)
static inline u64 mem_read64(CPUState* cpu, u32 addr) {
    if (DOLRECOMP_MEM_FAST(8)) return read_be64(cpu->ram + (addr - GC_RAM_BASE));
    if (DOLRECOMP_LC_FAST(8)) return read_be64(dolrecomp_lc_mem + (addr - 0xE0000000u));
    return mem_read64_slow(cpu, addr);
}
static inline u32 mem_read32(CPUState* cpu, u32 addr) {
    if (DOLRECOMP_MEM_FAST(4)) return read_be32(cpu->ram + (addr - GC_RAM_BASE));
    if (DOLRECOMP_LC_FAST(4)) return read_be32(dolrecomp_lc_mem + (addr - 0xE0000000u));
    return mem_read32_slow(cpu, addr);
}
static inline u16 mem_read16(CPUState* cpu, u32 addr) {
    if (DOLRECOMP_MEM_FAST(2)) return read_be16(cpu->ram + (addr - GC_RAM_BASE));
    if (DOLRECOMP_LC_FAST(2)) return read_be16(dolrecomp_lc_mem + (addr - 0xE0000000u));
    return mem_read16_slow(cpu, addr);
}
static inline u8 mem_read8(CPUState* cpu, u32 addr) {
    if (DOLRECOMP_MEM_FAST(1)) return cpu->ram[addr - GC_RAM_BASE];
    if (DOLRECOMP_LC_FAST(1)) return dolrecomp_lc_mem[addr - 0xE0000000u];
    return mem_read8_slow(cpu, addr);
}
static inline void mem_write64(CPUState* cpu, u32 addr, u64 value) {
    if (DOLRECOMP_MEM_FAST(8) && !cpu->reserve_valid) write_be64(cpu->ram + (addr - GC_RAM_BASE), value);
    else if (DOLRECOMP_LC_FAST(8)) write_be64(dolrecomp_lc_mem + (addr - 0xE0000000u), value);
    else if (DOLRECOMP_GX_PIPE) dolrecomp_gx_pipe(cpu, addr, value, 8);
    else mem_write64_slow(cpu, addr, value);
}
static inline void mem_write32(CPUState* cpu, u32 addr, u32 value) {
    if (DOLRECOMP_MEM_FAST(4) && !cpu->reserve_valid) write_be32(cpu->ram + (addr - GC_RAM_BASE), value);
    else if (DOLRECOMP_LC_FAST(4)) write_be32(dolrecomp_lc_mem + (addr - 0xE0000000u), value);
    else if (DOLRECOMP_GX_PIPE) dolrecomp_gx_pipe(cpu, addr, value, 4);
    else mem_write32_slow(cpu, addr, value);
}
static inline void mem_write16(CPUState* cpu, u32 addr, u16 value) {
    if (DOLRECOMP_MEM_FAST(2) && !cpu->reserve_valid) write_be16(cpu->ram + (addr - GC_RAM_BASE), value);
    else if (DOLRECOMP_LC_FAST(2)) write_be16(dolrecomp_lc_mem + (addr - 0xE0000000u), value);
    else if (DOLRECOMP_GX_PIPE) dolrecomp_gx_pipe(cpu, addr, value, 2);
    else mem_write16_slow(cpu, addr, value);
}
static inline void mem_write8(CPUState* cpu, u32 addr, u8 value) {
    if (DOLRECOMP_MEM_FAST(1) && !cpu->reserve_valid) cpu->ram[addr - GC_RAM_BASE] = value;
    else if (DOLRECOMP_LC_FAST(1)) dolrecomp_lc_mem[addr - 0xE0000000u] = value;
    else if (DOLRECOMP_GX_PIPE) dolrecomp_gx_pipe(cpu, addr, value, 1);
    else mem_write8_slow(cpu, addr, value);
}

f64 ppc_approx_reciprocal(f64 value);
f64 ppc_approx_rsqrt(f64 value);
bool ppc_fres(CPUState* cpu, f64 value, f64* result);
bool ppc_frsqrte(CPUState* cpu, f64 value, f64* result);
void ppc_ps_res(CPUState* cpu, f64 a, f64 b, f64* result_a, f64* result_b);
void ppc_ps_rsqrte(CPUState* cpu, f64 a, f64 b, f64* result_a, f64* result_b);
bool ppc_fma(CPUState* cpu, f64 a, f64 c, f64 b, bool single,
             bool subtract, bool negative, f64* output);
bool ppc_fctiw(CPUState* cpu, f64 value, bool toward_zero, u64* result);
bool ppc_add_overflowed(u32 a, u32 b, u32 result);
bool ppc_trap_condition(u8 to, u32 a, u32 b);
void ppc_set_xer_ov(CPUState* cpu, bool ov);
void ppc_take_exception(CPUState* cpu, u32 exception, u32 vector, u32 srr0, u32 srr1_info);
void ppc_program_exception(CPUState* cpu, u32 cause, u32 cia);
void ppc_fallback_instruction(CPUState* cpu, u32 raw, u32 cia);
bool ppc_host_call(CPUState* cpu, u32 address);
void ppc_system_call_exception(CPUState* cpu, u32 cia);
void ppc_dsi_exception(CPUState* cpu, u32 ea, u32 cia, u32 dsisr);
void ppc_alignment_exception(CPUState* cpu, u32 ea, u32 cia);
u32 ppc_mftb(CPUState* cpu, u16 tbr, u32 cia);
void ppc_rfi(CPUState* cpu, u32 cia);
void ppc_dcbz_l(CPUState* cpu, u32 ea, u32 cia);
void ppc_psq_load(CPUState* cpu, u8 frD, u32 ea, bool w, u8 gqr, bool indexed, u32 cia);
void ppc_psq_store(CPUState* cpu, u8 frS, u32 ea, bool w, u8 gqr, bool indexed, u32 cia);
u32 ppc_eciwx(CPUState* cpu, u32 ea, u32 cia);
void ppc_ecowx(CPUState* cpu, u32 ea, u32 value, u32 cia);
void ppc_tlbie(CPUState* cpu, u32 ea, u32 cia);
void ppc_fpscr_updated(CPUState* cpu);
void ppc_memory_fence(void);

/* Float arithmetic of the generated code (and of ports that must match it). On x86 these are the plain operators,
 * exactly what the recompiled code always computed. On other CPUs (arm64) a NaN that the operation itself creates -
 * 0 * inf, inf - inf, 0 / 0 - gets x86's default NaN bits (sign set), so every host reaches the same guest state:
 * x86 builds 0xFFF8.../0xFFC00000 there, arm64 0x7FF8.../0x7FC00000. A NaN operand propagates as before.
 * (Caelum: pso_ep3_linux_arm64_plan.md R2.) */
#if (defined(__x86_64__) || defined(__i386__) || defined(_M_X64) || defined(_M_IX86)) && !defined(DR_FORCE_PORTABLE)   /* DR_FORCE_PORTABLE: test the other branch on x86 */
#define DR_FADD(a, b) ((a) + (b))
#define DR_FSUB(a, b) ((a) - (b))
#define DR_FMUL(a, b) ((a) * (b))
#define DR_FDIV(a, b) ((a) / (b))
#define DR_FADDS(a, b) ((a) + (b))
#define DR_FSUBS(a, b) ((a) - (b))
#define DR_FMULS(a, b) ((a) * (b))
#define DR_FDIVS(a, b) ((a) / (b))
#else
/* Only "r == r" and a branch stay inline: the NaN fix-up is rare and lives out of line (inlining the whole test cost
 * ~9 instructions per float op on aarch64, +14% code in the float-heavy chunks; 2026-11-30, arm64 plan Phase E). */
#if defined(__GNUC__) || defined(__clang__)
#define DR_NAN_COLD static __attribute__((noinline, cold))
#define DR_LIKELY(c) __builtin_expect(!!(c), 1)
#else
#define DR_NAN_COLD static __declspec(noinline)
#define DR_LIKELY(c) (c)
#endif
DR_NAN_COLD f64 dr_nan_fix_64(f64 r, f64 a, f64 b) {
    if (a != a || b != b) return r;
    { union { u64 u; f64 f; } x; x.u = 0xFFF8000000000000ull; return x.f; }
}
DR_NAN_COLD f32 dr_nan_fix_32(f32 r, f32 a, f32 b) {
    if (a != a || b != b) return r;
    { union { u32 u; f32 f; } x; x.u = 0xFFC00000u; return x.f; }
}
static inline f64 dr_nan_x86_64(f64 r, f64 a, f64 b) {
    if (DR_LIKELY(r == r)) return r;
    return dr_nan_fix_64(r, a, b);
}
static inline f32 dr_nan_x86_32(f32 r, f32 a, f32 b) {
    if (DR_LIKELY(r == r)) return r;
    return dr_nan_fix_32(r, a, b);
}
static inline f64 dr_fadd(f64 a, f64 b) { return dr_nan_x86_64(a + b, a, b); }
static inline f64 dr_fsub(f64 a, f64 b) { return dr_nan_x86_64(a - b, a, b); }
static inline f64 dr_fmul(f64 a, f64 b) { return dr_nan_x86_64(a * b, a, b); }
static inline f64 dr_fdiv(f64 a, f64 b) { return dr_nan_x86_64(a / b, a, b); }
static inline f32 dr_fadds(f32 a, f32 b) { return dr_nan_x86_32(a + b, a, b); }
static inline f32 dr_fsubs(f32 a, f32 b) { return dr_nan_x86_32(a - b, a, b); }
static inline f32 dr_fmuls(f32 a, f32 b) { return dr_nan_x86_32(a * b, a, b); }
static inline f32 dr_fdivs(f32 a, f32 b) { return dr_nan_x86_32(a / b, a, b); }
#define DR_FADD(a, b) dr_fadd((a), (b))
#define DR_FSUB(a, b) dr_fsub((a), (b))
#define DR_FMUL(a, b) dr_fmul((a), (b))
#define DR_FDIV(a, b) dr_fdiv((a), (b))
#define DR_FADDS(a, b) dr_fadds((a), (b))
#define DR_FSUBS(a, b) dr_fsubs((a), (b))
#define DR_FMULS(a, b) dr_fmuls((a), (b))
#define DR_FDIVS(a, b) dr_fdivs((a), (b))
#endif

#endif /* DOLRECOMP_CPU_H */
