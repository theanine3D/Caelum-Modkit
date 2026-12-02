/* ninja.c - Sega's Ninja library, the matrix stack (the first RENDERING ports; see port.h
 * for the rules of a port, layout.h for the addresses).
 *
 * Every 3D draw goes through these: the game keeps a stack of 3x4 float matrices (12 floats, 0x30
 * bytes each), NJ_CURRENT points at the top one, and njTranslate / njRotateX / njScale / ... change
 * it in place. A matrix argument of 0 means the current matrix. Most functions are thin wrappers
 * around the Dolphin SDK's MTX functions (still reached with guest_call); three are hand-written
 * paired-single assembly in the original (PushMatrix, ScaleV, Translate) and are written out here
 * as the float arithmetic they do.
 *
 * FLOAT RULES (they must match the recompiled originals bit for bit, which tools/gx_ab.py checks):
 * a paired-single multiply / add rounds to single after EACH operation (ps_madd = multiply, round,
 * add, round - not fused), and a paired-single store writes 0 for a denormal (ps_store). Angles are
 * Ninja's 16-bit units, converted in double and rounded once to single, as the original does.
 * The paired-single forms read GQR0; the game leaves it 0 (plain floats) - if it were not, the
 * port runs the original instead (branch "Nj: GQR0 not float").
 *
 * Proven by tools/gx_ab.py (the GPU input of whole battles, with and without PSO_PORT). */
#include "port.h"
#include "layout.h"

/* a Ninja matrix: 3 rows of 4 floats (3x4), 0x30 bytes, rows 0x10 bytes apart */
#define NJ_MATRIX_BYTES      0x30
#define NJ_MATRIX_ROW_BYTES  0x10

/* a matrix row: x axis, y axis, z axis, translation (columns of the 3x4) */
enum { NJM_COL1 = 4, NJM_COL2 = 8, NJM_TRANS = 12 };
/* a rotation given as three Ninja angles (u32 each) */
enum { NJANG_X = 0, NJANG_Y = 4, NJANG_Z = 8 };

/* stack slots of the functions below (offsets from the frame pointer f) */
enum {
    SCALE_STK_MTX = 8,                                  /* the scale matrix MTXScale builds */
    ROT_STK_MTX = 8, ROT_STK_MAGIC_HI = 0x38, ROT_STK_MAGIC_LO = 0x3C   /* rotation matrix; int->double trick words */
};

/* the camera struct of njInitCamera / njSetCamera / njCameraMotion */
enum {
    NJCAM_POS = 0,             /* f32 x, y, z: where the camera is */
    NJCAM_DIR = 0xC,           /* f32 x, y, z: where it looks (relative direction) */
    NJCAM_DIR_Z = 0x14,
    NJCAM_ROLL = 0x18,         /* s32 Ninja angle */
    NJCAM_ANGLE = 0x1C,        /* s32 Ninja angle: field of view (0x2AAA = 60 degrees) */
    NJCAM_NEAR = 0x20,         /* f32 near clip (negative) */
    NJCAM_FAR = 0x24           /* f32 far clip (negative) */
};
#define NJCAM_DEFAULT_ANGLE 0x2AAAu
enum {
    SETCAM_STK_R31 = 0x1C, SETCAM_STK_TARGET = 8,       /* saved r31; the look-at point x, y, z */
    LOOKAT_STK_TARGET = 8, LOOKAT_STK_EYE = 0x14,       /* point x, y, z; the (unfilled) eye */
    LOOKAT_STK_SAVE_F29 = 0x28, LOOKAT_STK_SAVE_F30 = 0x30, LOOKAT_STK_SAVE_F31 = 0x38,
    ROLL_STK_MTX = 8, ROLL_STK_MAGIC_HI = 0x38, ROLL_STK_MAGIC_LO = 0x3C
};

/* NJ_VIEW_SCREEN: the screen terms (f32) */
enum {
    VSCR_X_SCALE = 0x00,       /* width x distance */
    VSCR_Y_SCALE = 0x04,       /* -(height x distance) */
    VSCR_CENTRE_X = 0x08, VSCR_CENTRE_Y = 0x0C,
    VSCR_INV_X = 0x10, VSCR_INV_Y = 0x14,   /* 1 / x scale, 1 / y scale */
    VSCR_DISTANCE = 0x18,      /* projection plane distance d */
    VSCR_WIDTH = 0x1C, VSCR_HEIGHT = 0x20,
    VSCR_ASPECT = 0x24,        /* height / width */
    VSCR_PERSP_NUM = 0x28      /* numerator of the distance in njSetPerspective */
};
/* NJ_VIEW_CLIP (f32) */
enum { VCLIP_FAR = 0, VCLIP_NEAR = 4, VCLIP_BOUNDS = 8 };
/* NJ_2D_VIEW: the projection matrix (0x00-0x3F) and what SetProjection keeps beside it */
enum {
    VIEW_PROJ_M11 = 0x14,      /* projection matrix element m11 */
    VIEW_ZERO = 0x40, VIEW_NEAR = 0x44, VIEW_FAR = 0x48, VIEW_ASPECT = 0x4C,
    VIEW_HALF_HEIGHT = 0x50,   /* half the screen height x m11 */
    VIEW_INV_HALF_HEIGHT = 0x54
};
enum { SCREEN_HEIGHT_U16 = 6 };                         /* NJ_SCREEN: u16 height (width +4) */
enum {
    PERSP_STK_R31 = 0xC, PERSP_STK_F31 = 0x10, PERSP_STK_F31_PS1 = 0x1C,
    PROJ_STK_MAGIC_ANGLE = 8, PROJ_STK_CONV_HALF = 0x10, PROJ_STK_CONV_UNITS = 0x18,
    PROJ_STK_MAGIC_UNITS = 0x20, PROJ_STK_MAGIC_HEIGHT = 0x28, PROJ_STK_R31 = 0x3C,
    PROJ_STK_SAVE_F28 = 0x40, PROJ_STK_SAVE_F29 = 0x50, PROJ_STK_SAVE_F30 = 0x60, PROJ_STK_SAVE_F31 = 0x70
};

/* constants from the pool at r2 (offsets below GUEST_R2; values from tools/port_peek.py) */
enum {
    K_CAM_ZERO = 0x2178,       /* f32 0.0 */
    K_CAM_DIR_Z = 0x2174,      /* f32 -1.0 */
    K_CAM_FAR = 0x2170,        /* f32 -60000.0 */
    K_RAD_PER_UNIT = 0x2168,   /* f64 9.587379e-5 = 2 pi / 65536 */
    K_MAGIC_S32 = 0x2160,      /* f64 2^52 + 2^31: the int -> double trick (signed) */
    K_CLIP_NEAR_MAX = 0x2158,  /* f32 -1.0 */
    K_CLIP_FAR_MIN = 0x2154,   /* f32 -65535.0 */
    K_ONE_SCREEN_SIZE = 0x2150,    /* f32 1.0 */
    K_TWO = 0x2148,            /* f32 2.0 */
    K_ONE_PERSPECTIVE = 0x2144,    /* f32 1.0 */
    K_ONE_SET_SCREEN = 0x2140,     /* f32 1.0 */
    K_FOV_SCALE = 0x2138,      /* f32 0.85 */
    K_DEG_PER_UNIT = 0x2130,   /* f64 0.0054931640625 = 360 / 65536 */
    K_UNITS_PER_RAD = 0x2128,  /* f64 10430.38 = 65536 / 2 pi */
    K_HALF = 0x2120,           /* f32 0.5 */
    K_ONE = 0x211C,            /* f32 1.0 */
    K_FOUR_THIRDS = 0x2118,    /* f32 1.3333334 */
    K_MAGIC_S32_B = 0x2110,    /* f64 2^52 + 2^31 */
    K_MAGIC_U32 = 0x2108,      /* f64 2^52: the int -> double trick (unsigned) */
    K_ZERO = 0x2100,           /* f32 0.0 */
    K_MAGIC_S32_C = 0x20F8,    /* f64 2^52 + 2^31 */
    K_ONE_DIVISORS = 0x20F0,   /* f32 1.0, 1.0: the divisor pair (index 0 = frames to the next key <= 0) */
    K_HALF_SPLINE = 0x20E8,    /* f32 0.5 */
    K_TWO_SPLINE = 0x20E4,     /* f32 2.0 */
    K_SPLINE_ONE = 0x20E0,     /* f32 1.0 */
    K_SPLINE_1_5 = 0x20DC,     /* f32 1.5 */
    K_SPLINE_2_5 = 0x20D8,     /* f32 2.5 */
    K_SPLINE_NEG_1_5 = 0x20D4, /* f32 -1.5 */
    K_MAGIC_U32_SPLINE = 0x20D0,   /* f64 2^52 */
    K_ONE_BLEND = 0x20C8,      /* f32 1.0 */
    K_MAGIC_U32_KEYPAIR = 0x20C0,  /* f64 2^52 */
    K_MAGIC_S32_KEYPAIR = 0x20B8,  /* f64 2^52 + 2^31 */
    K_DIST_MIN_SQ = 0x1F08,    /* f32 0.025 */
    K_DIST_ZERO = 0x1F04,      /* f32 0.0 */
    K_DIST_HALF = 0x1F00,      /* f64 0.5 */
    K_DIST_THREE = 0x1EF8,     /* f64 3.0 */
    K_TRUNC_ZERO = 0x2188,     /* f32 0.0 (njTrunc) */
    K_CEIL_ZERO = 0x2180       /* f32 0.0 (njRoundAway) */
};

/* the camera-motion context (see the comment above cmo()): +0x30.. are the node element handlers */
enum {
    CMO_DATA = 0, CMO_LIST_BYTES = 4, CMO_LIST_BYTES_X2 = 8, CMO_LIST_PTRS = 0xC, CMO_LIST_COUNTS = 0x10,
    CMO_FRAME = 0x14, CMO_FRAME_COUNT = 0x18, CMO_ELEMENT = 0x1C, CMO_TYPE = 0x20,
    CMO_FN_VEC = 0x24, CMO_FN_ROT = 0x28, CMO_FN_ANGLE = 0x2C,
    CMO_FN_NODE_POS = 0x30, CMO_FN_NODE_ANGLES = 0x34, CMO_FN_NODE_SCALE = 0x38, CMO_FN_NODE_QUAT = 0x3C,
    CMO_SIZE_SHIFT = 6, CMO_MODE_MASK = 0xC0, CMO_MODE_SHIFT = 6
};
#define CMO_ELEMS_MASK 0xFF3Fu                          /* the element count without the mode bits */
/* a motion (camera or node): the header word layout */
enum { MOTION_DATA = 0, MOTION_FRAMES = 4, MOTION_TYPE = 8, MOTION_ELEMS = 0xA };
/* camera motion type bits */
enum {
    CM_POS = 1, CM_SKIP_2 = 2, CM_SKIP_4 = 4, CM_DIR_ABS = 8, CM_SKIP_10 = 0x10, CM_SKIP_20 = 0x20,
    CM_DIR_REL = 0x40, CM_ROLL = 0x80, CM_ANGLE = 0x100
};
/* node motion type bits */
enum { MOT_POS = 1, MOT_ANGLES = 2, MOT_SCALE = 4, MOT_QUAT = 0x2000 };
/* a motion key list: stride per kind, and the value after the frame */
enum { KEY_VALUE = 4, KEY_STRIDE_ANGLE = 8, KEY_STRIDE_VEC3 = 0x10, KEY_STRIDE_QUAT = 0x14 };
enum { KEYPAIR_STK_MAGIC_A = 8, KEYPAIR_STK_MAGIC_B = 0x10, KEYPAIR_STK_SAVE = 0x30,
       IKEYS_STK_K1 = 8, IKEYS_STK_K0 = 0xC, IKEYS_STK_T = 0x10 };
/* a skeleton node of a motion */
enum { NODE_FLAGS = 0, NODE_POS = 8, NODE_ANGLES = 0x14, NODE_SCALE = 0x20, NODE_QUAT_W = 0x34 };
enum { NODE_FLAG_ZXY = 0x20, NODE_FLAG_STATIC = 0x40, NODE_FLAG_QUAT = 0x400 };
/* stack of Motion_NodeTransformBlend (a = context 0, b = context 1) and node_apply */
enum {
    BLEND_STK_QUAT_B = 8, BLEND_STK_ANG_B = 0x18, BLEND_STK_SCALE_B = 0x24, BLEND_STK_POS_B = 0x30,
    BLEND_STK_QUAT_A = 0x3C, BLEND_STK_ANG_A = 0x4C, BLEND_STK_SCALE_A = 0x58, BLEND_STK_POS_A = 0x64,
    NODE_STK_QUAT = 8, NODE_STK_ANGLES = 0x18, NODE_STK_SCALE = 0x24, NODE_STK_POS = 0x30, NODE_STK_R31 = 0x4C
};

/* byte offset of a matrix element: row r, column c = 16 r + 4 c (the names sys/mtxidentity.c uses) */
enum {
    MTX_R0C1 = 0x4, MTX_R0C2 = 0x8, MTX_R0C3 = 0xC, MTX_R1C0 = 0x10, MTX_R1C1 = 0x14, MTX_R1C2 = 0x18,
    MTX_R1C3 = 0x1C, MTX_R2C0 = 0x20, MTX_R2C1 = 0x24, MTX_R2C2 = 0x28, MTX_R2C3 = 0x2C
};
/* more constants from the pool at r2 (offsets below GUEST_R2; values from tools/port_peek.py) */
enum {
    K_QUAT_ONE = 0x2070,       /* f32 1.0 (port_Nj_QuatLerp) */
    K_QUAT_ZERO = 0x206C,      /* f32 0.0 */
    K_QUAT_HALF = 0x2068,      /* f64 0.5 (Newton step) */
    K_QUAT_THREE = 0x2060,     /* f64 3.0 (Newton step) */
    K_MTXQUAT_ONE = 0x2AB0,    /* f32 1.0 (port_MTXQuat) */
    K_RAD_PER_UNIT_B = 0x2080, /* f64 2 pi / 65536 (port_Nj_RotateAxis) */
    K_MAGIC_S32_D = 0x2078,    /* f64 2^52 + 2^31 */
    K_SQRT_ZERO = 0x2058,      /* f32 0.0 (newton_sqrt_at, MirrorAlongDir) */
    K_SQRT_HALF = 0x2050,      /* f64 0.5 */
    K_SQRT_THREE = 0x2048,     /* f64 3.0 */
    K_UNITS_PER_RAD_B = 0x2040,/* f64 10430.38 = 65536 / 2 pi */
    K_MIRROR_ONE = 0x2038,     /* f32 1.0 */
    K_MIRROR_NEG_ONE = 0x2034, /* f32 -1.0 */
    K_PRINT_BUF_INIT = 0x20B0  /* f32 16.0: the print buffer's NJ_PRINT_BUF_F */
};
/* stack slots: a 0x10 frame saves r31 / r30 here; RotateAxis, QuatLerp, MirrorAlongDir */
enum {
    STK16_R31 = 0xC, STK16_R30 = 8,
    ROTAXIS_STK_MTX = 8, ROTAXIS_STK_MAGIC = 0x38, ROTAXIS_STK_R31 = 0x4C,
    QLERP_STK_LEN = 8,
    MIRROR_STK_SQRT_LEN = 8, MIRROR_STK_SQRT_H = 0xC, MIRROR_STK_CONV = 0x10,
    MIRROR_STK_SAVE_F30 = 0x30, MIRROR_STK_SAVE_F31 = 0x40
};
/* the mirror plane argument { position (3 floats), direction (3 floats) } */
enum { MIRROR_DIR_X = 0xC, MIRROR_DIR_Y = 0x10, MIRROR_DIR_Z = 0x14 };

/* memory access: the matrix stack lives in the locked-cache scratchpad (0xE0000000..0xE00005D0),
 * not in main RAM, so go through the recompiler's own accessors (they route the scratchpad) -
 * port.h's g_* helpers only see RAM. */
static u32 read_u32(CPUState* ctx, u32 a) { return mem_read32(ctx, a); }
static void write_u32(CPUState* ctx, u32 a, u32 v) { mem_write32(ctx, a, v); }

/* the current matrix (0 = use it) */
static u32 cur(CPUState* ctx) { return read_u32(ctx, NJ_CURRENT); }
static u32 or_cur(CPUState* ctx, u32 m) { return m ? m : cur(ctx); }

/* a paired-single load / store of one float (GQR0 = plain floats) */
static f32 ps_load(CPUState* ctx, u32 a) { union { u32 u; f32 f; } x = { read_u32(ctx, a) }; return x.f; }
static void ps_store(CPUState* ctx, u32 a, f32 v) {
    union { f32 f; u32 u; } x = { v };
    if ((x.u & 0x7F800000u) == 0 && (x.u & 0x007FFFFFu) != 0) x.u = 0;     /* a denormal stores as 0 */
    write_u32(ctx, a, x.u);
}
static f32 ps(f32 v) { return v; }      /* the single rounding after each paired-single operation */

/* the paired-single functions need plain-float GQR0; otherwise run the original (it can scale) */
static bool gqr0_is_float(CPUState* ctx, u32 self) {
    if (ctx->gqr[0] == 0) return true;
    port_branch("Nj: GQR0 not float, original ran");
    guest_call_original(ctx, self, ctx->gpr[3]);
    return false;
}

/* PSO3_Nj_CalcPoint(m, src, dst) (original: 0x80386F90): dst = m x src (MTXMultVec) */
void port_Nj_CalcPoint(CPUState* ctx) {
    ctx->gpr[3] = guest_call(ctx, PSO3_MTXMultVec, or_cur(ctx, ctx->gpr[3]), ctx->gpr[4], ctx->gpr[5]);
}

/* PSO3_Nj_GetMatrix(dst) (original: 0x80386FE8): dst = the current matrix */
void port_Nj_GetMatrix(CPUState* ctx) {
    ctx->gpr[3] = guest_call(ctx, PSO3_MTXCopy, cur(ctx), or_cur(ctx, ctx->gpr[3]));
}

/* PSO3_Nj_SetMatrix(dst, src) (original: 0x803879A8): dst = src */
void port_Nj_SetMatrix(CPUState* ctx) {
    u32 dst = or_cur(ctx, ctx->gpr[3]), src = or_cur(ctx, ctx->gpr[4]);
    ctx->gpr[3] = guest_call(ctx, PSO3_MTXCopy, src, dst);
}

/* PSO3_Nj_UnitMatrix(m) (original: 0x80387358): m = identity */
void port_Nj_UnitMatrix(CPUState* ctx) {
    ctx->gpr[3] = guest_call(ctx, PSO3_Nj_MatrixIdentityPS, or_cur(ctx, ctx->gpr[3]));
}

/* PSO3_Nj_MultiMatrix(m, n) (original: 0x80387DB4): m = m x n */
void port_Nj_MultiMatrix(CPUState* ctx) {
    u32 m = or_cur(ctx, ctx->gpr[3]), n = or_cur(ctx, ctx->gpr[4]);
    ctx->gpr[3] = guest_call(ctx, PSO3_MTXConcat, m, n, m);
}

/* PSO3_Nj_TranslateM(m, f1 x, f2 y, f3 z) (original: 0x80387CA8) */
void port_Nj_TranslateM(CPUState* ctx) {
    ctx->gpr[3] = guest_call(ctx, PSO3_Nj_TranslateCore, or_cur(ctx, ctx->gpr[3]));
}

/* PSO3_Nj_Scale(m, f1 x, f2 y, f3 z) (original: 0x803871E0): m = m x scale(x, y, z) */
void port_Nj_Scale(CPUState* ctx) {
    const u32 m = or_cur(ctx, ctx->gpr[3]);
    const u32 f = port_frame_enter(ctx, 0x40), s = f + SCALE_STK_MTX;
    /* build the scale matrix in a stack slot, then multiply it onto m */
    guest_call(ctx, PSO3_MTXScale, s);                     /* x, y, z stay in f1-f3 */
    ctx->gpr[3] = guest_call(ctx, PSO3_MTXConcat, m, s, m);
    port_frame_leave(ctx, 0x40);
}

/* njRotateX/Y/Z(m, angle): m = m x rotation; angle in Ninja units (0x10000 = a full turn), 0 = no-op */
static void rotate(CPUState* ctx, u32 axis, s32 k_off) {
    const u32 m_arg = ctx->gpr[3];
    const s32 angle = (s32)ctx->gpr[4];
    if (angle == 0) return;
    const u32 m = or_cur(ctx, m_arg);
    const u32 f = port_frame_enter(ctx, 0x50), r = f + ROT_STK_MTX;
    union { u64 u; f64 d; } k = { ((u64)read_u32(ctx, GUEST_R2 + (u32)k_off) << 32) | read_u32(ctx, GUEST_R2 + (u32)k_off + 4) };
    /* the int -> double trick leaves its two words in the frame */
    write_u32(ctx, f + ROT_STK_MAGIC_HI, 0x43300000u);
    write_u32(ctx, f + ROT_STK_MAGIC_LO, (u32)angle ^ 0x80000000u);
    ctx->fpr[1] = (f64)(f32)(k.d * (f64)angle);           /* radians, rounded once to single */
    ctx->ps1[1] = ctx->fpr[1];
    guest_call(ctx, PSO3_MTXRotRad, r, axis);
    ctx->gpr[3] = guest_call(ctx, PSO3_MTXConcat, m, r, m);
    port_frame_leave(ctx, 0x50);
}
/* (originals: 0x80387D2C, 0x80387898, 0x80387920; each reads its own copy of the radians-per-unit
 * constant: r2-0x2010, r2-0x2020+..., see the k_off values) */
enum { R2_RAD_PER_UNIT_X = -0x2010, R2_RAD_PER_UNIT_Y = -0x2030, R2_RAD_PER_UNIT_Z = -0x2020 };   /* r2 offsets of each copy (f64 2 pi / 65536) */
void port_Nj_RotateX(CPUState* ctx) { rotate(ctx, 'x', R2_RAD_PER_UNIT_X); }
void port_Nj_RotateY(CPUState* ctx) { rotate(ctx, 'y', R2_RAD_PER_UNIT_Y); }
void port_Nj_RotateZ(CPUState* ctx) { rotate(ctx, 'z', R2_RAD_PER_UNIT_Z); }

/* PSO3_Nj_PushMatrixFrom(src) (original: 0x80387E78): push a copy of src (0 = of the top);
 * 0 when the stack is full */
void port_Nj_PushMatrixFrom(CPUState* ctx) {
    const u32 src = ctx->gpr[3], top = cur(ctx), next = top + NJ_MATRIX_BYTES;
    if (next > read_u32(ctx, NJ_STACK_LIMIT)) { ctx->gpr[3] = 0; return; }
    guest_call(ctx, PSO3_Nj_MemCopy, next, src ? src : top, NJ_MATRIX_BYTES);
    write_u32(ctx, NJ_CURRENT, next);
    ctx->gpr[3] = 1;
}

/* PSO3_Nj_PopMatrixN(n) (original: 0x80387EE0); 0 = it would go below the stack */
void port_Nj_PopMatrixN(CPUState* ctx) {
    const u32 p = cur(ctx) - ctx->gpr[3] * NJ_MATRIX_BYTES;
    if (p < read_u32(ctx, NJ_STACK_BASE)) { ctx->gpr[3] = 0; return; }
    write_u32(ctx, NJ_CURRENT, p);
    ctx->gpr[3] = 1;
}

/* PSO3_Nj_PopMatrix() (original: 0x80388200) */
void port_Nj_PopMatrix(CPUState* ctx) {
    const u32 p = cur(ctx) - NJ_MATRIX_BYTES;
    if (p < read_u32(ctx, NJ_STACK_BASE)) { ctx->gpr[3] = 0; return; }
    write_u32(ctx, NJ_CURRENT, p);
    ctx->gpr[3] = 1;
}

/* PSO3_Nj_PushMatrix() (original: 0x803881B4, paired singles): push a copy of the top. No limit
 * check (unlike PushMatrixFrom). The copy goes through float registers: a denormal becomes 0. */
void port_Nj_PushMatrix(CPUState* ctx) {
    if (!gqr0_is_float(ctx, PSO3_Nj_PushMatrix)) return;
    const u32 top = cur(ctx), next = top + NJ_MATRIX_BYTES;
    write_u32(ctx, NJ_CURRENT, next);
    for (u32 i = 0; i < 12; i++) ps_store(ctx, next + 4 * i, ps_load(ctx, top + 4 * i));
    ctx->gpr[3] = 1;
}

/* PSO3_Nj_ScaleV(v) (original: 0x80388228, paired singles): scale the current matrix's columns by
 * v = (x, y, z) - each row's first three entries times x, y, z */
void port_Nj_ScaleV(CPUState* ctx) {
    if (!gqr0_is_float(ctx, PSO3_Nj_ScaleV)) return;
    const u32 v = ctx->gpr[3], m = cur(ctx);
    const f32 x = ps_load(ctx, v), y = ps_load(ctx, v + 4), z = ps_load(ctx, v + 8);
    for (u32 row = 0; row < 3; row++) {
        const u32 r = m + row * NJ_MATRIX_ROW_BYTES;
        const f32 a = ps_load(ctx, r), b = ps_load(ctx, r + NJM_COL1), c = ps_load(ctx, r + NJM_COL2);
        ps_store(ctx, r, ps(a * x));
        ps_store(ctx, r + NJM_COL1, ps(b * y));
        ps_store(ctx, r + NJM_COL2, (f32)((f64)z * (f64)c));      /* fmul (double), stored as single */
    }
}

/* PSO3_Nj_Translate(v) (original: 0x80388288, paired singles): move the current matrix by
 * v = (x, y, z): each row's translation += its first three entries . v, summed in the original's
 * order - (a*x + c*z) + (b*y + t) */
static void translate_rows(CPUState* ctx, u32 m, f32 x, f32 y, f32 z, f32 w) {
    for (u32 row = 0; row < 3; row++) {
        const u32 r = m + row * NJ_MATRIX_ROW_BYTES;
        const f32 a = ps_load(ctx, r), b = ps_load(ctx, r + NJM_COL1), c = ps_load(ctx, r + NJM_COL2), t = ps_load(ctx, r + NJM_TRANS);
        const f32 ax = ps(a * x), by = ps(b * y);                 /* ps_mul */
        const f32 s0 = ps(ps(c * z) + ax), s1 = ps(ps(t * w) + by);   /* ps_madd: multiply, round, add, round */
        ps_store(ctx, r + NJM_TRANS, ps(s0 + s1));                       /* ps_sum0 */
    }
}

void port_Nj_Translate(CPUState* ctx) {
    if (!gqr0_is_float(ctx, PSO3_Nj_Translate)) return;
    const u32 v = ctx->gpr[3];
    translate_rows(ctx, cur(ctx), ps_load(ctx, v), ps_load(ctx, v + 4), ps_load(ctx, v + 8), 1.0f);
}

/* PSO3_Nj_TranslateCore(m, f1 x, f2 y, f3 z) (original: 0x80387CD4, paired singles): the same on
 * matrix m with the vector in registers; the fourth component is the float at r13-0x625C (1.0) */
void port_Nj_TranslateCore(CPUState* ctx) {
    if (!gqr0_is_float(ctx, PSO3_Nj_TranslateCore)) return;
    union { u32 u; f32 f; } w = { read_u32(ctx, NJ_ONE_B) };
    translate_rows(ctx, ctx->gpr[3], (f32)ctx->fpr[1], (f32)ctx->fpr[2], (f32)ctx->fpr[3], w.f);
}

/* PSO3_Nj_MatrixIdentityPS(m) (original: 0x8038732C, paired singles): m = identity, from the float
 * at r13-0x6264 (1.0) and that minus itself (0) */
void port_Nj_MatrixIdentityPS(CPUState* ctx) {
    if (!gqr0_is_float(ctx, PSO3_Nj_MatrixIdentityPS)) return;
    const u32 m = ctx->gpr[3];
    union { u32 u; f32 f; } one = { read_u32(ctx, NJ_ONE_A) };
    const f32 zero = ps(one.f - one.f);
    static const int diag[12] = {1, 0, 0, 0, 0, 1, 0, 0, 0, 0, 1, 0};
    /* store order as the original: +8, +0x10, +0x1C, +0x20, +0, +0x14, +0x28 (pairs) */
    static const u32 order[12] = {2, 3, 4, 7, 8, 9, 0, 1, 5, 6, 10, 11};
    for (u32 k = 0; k < 12; k++) {
        const u32 i = order[k];
        ps_store(ctx, m + 4 * i, diag[i] ? one.f : zero);
    }
}

/* PSO3_Nj_Sin / PSO3_Nj_Cos(angle) (originals: 0x80384780, 0x8038479C): the game's sine table,
 * {sin, cos} float pairs per Ninja angle unit (65536 to a turn), pointer at NJ_SINCOS_TABLE */
static void sincos(CPUState* ctx, u32 lane) {
    const u32 t = read_u32(ctx, NJ_SINCOS_TABLE) + ((ctx->gpr[3] & 0xFFFFu) << 3) + lane * 4;
    union { u32 u; f32 f; } v = { read_u32(ctx, t) };
    ctx->fpr[1] = (f64)v.f;                                  /* lfs fills both halves */
    ctx->ps1[1] = ctx->fpr[1];
}
void port_Nj_Sin(CPUState* ctx) { sincos(ctx, 0); }
void port_Nj_Cos(CPUState* ctx) { sincos(ctx, 1); }

/* PSO3_Nj_RotateXYZ(angles, zxy) (original: 0x80388080, paired-single assembly): the current
 * matrix's 3x3 part rotated by three Ninja angles (u32 x +0, y +4, z +8; 65536 to a turn) through
 * the sin/cos table (NJ_SINCOS_TABLE; an angle of 0 mod 65536 is skipped). Applied z, y, x - or
 * with zxy != 0 y, x, z (the order of the original's branches). Each new element is
 * round(round(p) + round(q)) - the paired-single multiply-add is not fused. The 3x3 part is
 * always stored back (a denormal stores as 0); column 3 is not touched. */
static bool rot_sincos(CPUState* ctx, u32 angle, f32* s, f32* c) {
    const u32 i = (angle & 0xFFFFu) << 3;
    if (!i) return false;
    const u32 t = read_u32(ctx, NJ_SINCOS_TABLE) + i;
    *s = ps_load(ctx, t);
    *c = ps_load(ctx, t + 4);
    return true;
}
static void rot_z(f32 a[3], f32 b[3], f32 s, f32 c) {         /* m00/m01 of each row */
    for (u32 r = 0; r < 3; r++) {
        const f32 p = s * b[r], q = c * a[r], u = c * b[r], v = -s * a[r];
        a[r] = ps(p + q);
        b[r] = ps(u + v);
    }
}
static void rot_y(f32 a[3], f32 m2[3], f32 s, f32 c) {        /* m00/m02 */
    for (u32 r = 0; r < 3; r++) {
        const f32 p = -s * m2[r], q = c * a[r], u = c * m2[r], v = s * a[r];
        a[r] = ps(p + q);
        m2[r] = ps(u + v);
    }
}
static void rot_x(f32 b[3], f32 m2[3], f32 s, f32 c) {        /* m01/m02 */
    for (u32 r = 0; r < 3; r++) {
        const f32 p = s * m2[r], q = c * b[r], u = c * m2[r], v = -s * b[r];
        b[r] = ps(p + q);
        m2[r] = ps(u + v);
    }
}
void port_Nj_RotateXYZ(CPUState* ctx) {
    if (!gqr0_is_float(ctx, PSO3_Nj_RotateXYZ)) return;
    const u32 v = ctx->gpr[3], zxy = ctx->gpr[4], m = cur(ctx);
    f32 a[3], b[3], m2[3], s, c;
    for (u32 r = 0; r < 3; r++) {
        a[r] = ps_load(ctx, m + NJ_MATRIX_ROW_BYTES * r);
        b[r] = ps_load(ctx, m + NJ_MATRIX_ROW_BYTES * r + NJM_COL1);
        m2[r] = ps_load(ctx, m + NJ_MATRIX_ROW_BYTES * r + NJM_COL2);
    }
    /* the three rotations, in the order of the original's two branches */
    if (!zxy) {
        if (rot_sincos(ctx, read_u32(ctx, v + NJANG_Z), &s, &c)) rot_z(a, b, s, c);
        if (rot_sincos(ctx, read_u32(ctx, v + NJANG_Y), &s, &c)) rot_y(a, m2, s, c);
        if (rot_sincos(ctx, read_u32(ctx, v + NJANG_X), &s, &c)) rot_x(b, m2, s, c);
    } else {
        if (rot_sincos(ctx, read_u32(ctx, v + NJANG_Y), &s, &c)) rot_y(a, m2, s, c);
        if (rot_sincos(ctx, read_u32(ctx, v + NJANG_X), &s, &c)) rot_x(b, m2, s, c);
        if (rot_sincos(ctx, read_u32(ctx, v + NJANG_Z), &s, &c)) rot_z(a, b, s, c);
    }
    /* store the 3x3 part back (column 3 stays) */
    for (u32 r = 0; r < 3; r++) {
        ps_store(ctx, m + NJ_MATRIX_ROW_BYTES * r, a[r]);
        ps_store(ctx, m + NJ_MATRIX_ROW_BYTES * r + NJM_COL1, b[r]);
        ps_store(ctx, m + NJ_MATRIX_ROW_BYTES * r + NJM_COL2, m2[r]);
    }
}

/* PSO3_Nj_InvertMatrix(m) (original: 0x8038706C): m (0 = the current matrix) = its inverse
 * (MTXInverse in place; a singular matrix is left as it is, the result is MTXInverse's 0/1) */
void port_Nj_InvertMatrix(CPUState* ctx) {
    const u32 f = port_frame_enter(ctx, 0x10);
    (void)f;
    /* invert in place: MTXInverse(m, m) */
    const u32 m = or_cur(ctx, ctx->gpr[3]);
    ctx->gpr[3] = guest_call(ctx, PSO3_MTXInverse, m, m);
    port_frame_leave(ctx, 0x10);
}

/* (original: 0x803910DC, unnamed, paired-single assembly) the current matrix rewritten in place in
 * column-major order: m00 m10 m20 m01 m11 m21 m02 m12 m22 m03 m13 m23 (4 columns of 3) - through
 * float registers, so a denormal stores as 0 */
void port_Nj_CurrentToColumnMajor(CPUState* ctx) {
    if (!gqr0_is_float(ctx, NJ_FN_CUR_COLUMN_MAJOR)) return;
    const u32 m = cur(ctx);
    f32 x[12];
    for (u32 i = 0; i < 12; i++) x[i] = ps_load(ctx, m + 4 * i);
    for (u32 col = 0, k = 0; col < 4; col++)
        for (u32 row = 0; row < 3; row++, k++) ps_store(ctx, m + 4 * k, x[4 * row + col]);
}

/* ---- thin wrappers around the SDK's MTX functions (a 0 matrix = the current one) ---- */
static void wrap_frame(CPUState* ctx, u32 fn, u32 a, u32 b, u32 c, u32 d) {
    const u32 f = port_frame_enter(ctx, 0x10);
    (void)f;
    guest_call(ctx, fn, a, b, c, d);
    port_frame_leave(ctx, 0x10);
}

/* PSO3_Nj_CalcPoints(m, src, dst, count) (original: 0x80386FBC): MTXMultVecArray */
void port_Nj_CalcPoints(CPUState* ctx) {
    wrap_frame(ctx, PSO3_MTXMultVecArray, or_cur(ctx, ctx->gpr[3]), ctx->gpr[4], ctx->gpr[5], ctx->gpr[6]);
}

/* PSO3_Nj_CalcVector(m, src, dst) (original: 0x80387438): MTXMultVecSR (rotation/scale only) */
void port_Nj_CalcVector(CPUState* ctx) {
    wrap_frame(ctx, PSO3_MTXMultVecSR, or_cur(ctx, ctx->gpr[3]), ctx->gpr[4], ctx->gpr[5], ctx->gpr[6]);
}

/* PSO3_Nj_MultiMatrixPre(dst, src) (original: 0x80387DF0): dst = src x dst (MTXConcat) */
void port_Nj_MultiMatrixPre(CPUState* ctx) {
    const u32 dst = or_cur(ctx, ctx->gpr[3]), src = or_cur(ctx, ctx->gpr[4]);
    wrap_frame(ctx, PSO3_MTXConcat, src, dst, dst, ctx->gpr[6]);
}

/* PSO3_Nj_TranslateV(m, v) (original: 0x80387300): TranslateM(m, v.x, v.y, v.z) */
void port_Nj_TranslateV(CPUState* ctx) {
    const u32 v = ctx->gpr[4];
    for (u32 i = 0; i < 3; i++) {                        /* lfs: both lanes */
        const f64 x = (f64)ps_load(ctx, v + 4 * i);
        ctx->fpr[1 + i] = x; ctx->ps1[1 + i] = x;
    }
    wrap_frame(ctx, PSO3_Nj_TranslateM, ctx->gpr[3], v, ctx->gpr[5], ctx->gpr[6]);
}

/* current x (x, y, z, w) for rows 0-2, paired-single: each row = round(round(m2 z + round(m0 x))
 * + round(m3 w + round(m1 y))) - multiply-adds not fused; stored as singles (a denormal as 0) */
static void cur_times(CPUState* ctx, u32 src, u32 dst, f32 w) {
    const u32 m = cur(ctx);
    const f32 x = ps_load(ctx, src), y = ps_load(ctx, src + 4), z = ps_load(ctx, src + 8);
    for (u32 r = 0; r < 3; r++) {
        const u32 row = m + NJ_MATRIX_ROW_BYTES * r;
        const f32 p0 = ps(ps_load(ctx, row) * x), p1 = ps(ps_load(ctx, row + NJM_COL1) * y);
        const f32 q0 = ps(ps(ps_load(ctx, row + NJM_COL2) * z) + p0), q1 = ps(ps(ps_load(ctx, row + NJM_TRANS) * w) + p1);
        ps_store(ctx, dst + 4 * r, ps(q0 + q1));
    }
}

/* PSO3_Nj_CalcPointCur(src, dst) (original: 0x80387F0C): dst = current x (src, 1) */
void port_Nj_CalcPointCur(CPUState* ctx) {
    if (!gqr0_is_float(ctx, PSO3_Nj_CalcPointCur)) return;
    cur_times(ctx, ctx->gpr[3], ctx->gpr[4], 1.0f);
}

/* PSO3_Nj_CalcVectorCur(src, dst) (original: 0x80388018): dst = current x (src, w) with w =
 * NJ_VEC_W (r13-0x6258; presumably 0 - a direction ignores the translation; FLAGGED, not read) */
void port_Nj_CalcVectorCur(CPUState* ctx) {
    if (!gqr0_is_float(ctx, PSO3_Nj_CalcVectorCur)) return;
    cur_times(ctx, ctx->gpr[3], ctx->gpr[4], g_f32(ctx, NJ_VEC_W));
}

/* ---- the Vec3 helpers. The scalar ones use the recompiler's own float helpers (ppc_fma for
 * fmadds, ppc_frsqrte, ppc_fres - each leaves its register unchanged when it refuses), so the
 * estimates come out bit for bit as the recompiled original's. ---- */
static f64 lfs_at(CPUState* ctx, u32 a) { return (f64)ps_load(ctx, a); }   /* lfs: the bits as a single */
static void set_f(CPUState* ctx, u32 r, f64 v) { ctx->fpr[r] = v; ctx->ps1[r] = v; }   /* lfs / single ops */
static f64 fmuls(f64 a, f64 b) { return (f64)(f32)(a * b); }
static void fmadds(CPUState* ctx, u32 d, f64 a, f64 c, f64 b) {
    f64 r;
    if (ppc_fma(ctx, a, c, b, true, false, false, &r)) set_f(ctx, d, r);
}
static void stfs_at(CPUState* ctx, u32 a, f64 v) { union { f32 f; u32 u; } x = { (f32)v }; write_u32(ctx, a, x.u); }

/* PSO3_Nj_Vec3_Add(a, b) / PSO3_Nj_Vec3_Sub(a, b) (originals: 0x80386F6C, 0x803879F4, paired
 * single): a += b / a -= b, each component rounded to single, stored with denormals as 0 */
static void vec_addsub(CPUState* ctx, bool sub) {
    const u32 a = ctx->gpr[3], b = ctx->gpr[4];
    for (u32 i = 0; i < 3; i++) {
        const f32 x = ps_load(ctx, a + 4 * i), y = ps_load(ctx, b + 4 * i);
        ps_store(ctx, a + 4 * i, ps(sub ? x - y : y + x));
    }
}
void port_Nj_Vec3_Add(CPUState* ctx) {
    if (!gqr0_is_float(ctx, PSO3_Nj_Vec3_Add)) return;
    vec_addsub(ctx, false);
}
void port_Nj_Vec3_Sub(CPUState* ctx) {
    if (!gqr0_is_float(ctx, PSO3_Nj_Vec3_Sub)) return;
    vec_addsub(ctx, true);
}

/* PSO3_Nj_Vec3_Dot(a, b) (original: 0x80387044): f1 = a.b = fmadds(a2, b2, fmadds(a1, b1, b0 a0)) */
void port_Nj_Vec3_Dot(CPUState* ctx) {
    const u32 a = ctx->gpr[3], b = ctx->gpr[4];
    set_f(ctx, 0, lfs_at(ctx, a)); set_f(ctx, 3, lfs_at(ctx, b));
    set_f(ctx, 0, fmuls(ctx->fpr[3], ctx->fpr[0]));
    set_f(ctx, 1, lfs_at(ctx, a + 4)); set_f(ctx, 4, lfs_at(ctx, b + 4));
    fmadds(ctx, 0, ctx->fpr[1], ctx->fpr[4], ctx->fpr[0]);
    set_f(ctx, 2, lfs_at(ctx, a + 8)); set_f(ctx, 5, lfs_at(ctx, b + 8));
    fmadds(ctx, 1, ctx->fpr[2], ctx->fpr[5], ctx->fpr[0]);
}

/* the squared length into f1 (f0 = x^2 + y^2 on the way), as LengthSq / Length do it */
static void length_sq(CPUState* ctx, u32 v) {
    set_f(ctx, 0, lfs_at(ctx, v)); set_f(ctx, 1, lfs_at(ctx, v + 4));
    set_f(ctx, 0, fmuls(ctx->fpr[0], ctx->fpr[0]));
    set_f(ctx, 2, lfs_at(ctx, v + 8));
    fmadds(ctx, 0, ctx->fpr[1], ctx->fpr[1], ctx->fpr[0]);
    fmadds(ctx, 1, ctx->fpr[2], ctx->fpr[2], ctx->fpr[0]);
}

/* PSO3_Nj_Vec3_LengthSq(v) (original: 0x80387384): f1 = |v|^2 */
void port_Nj_Vec3_LengthSq(CPUState* ctx) { length_sq(ctx, ctx->gpr[3]); }

/* PSO3_Nj_Vec3_Length(v) (original: 0x8038725C): f1 = fres(frsqrte(|v|^2)) - the hardware
 * estimates, not an exact square root */
void port_Nj_Vec3_Length(CPUState* ctx) {
    length_sq(ctx, ctx->gpr[3]);
    f64 r;
    if (ppc_frsqrte(ctx, ctx->fpr[1], &r)) ctx->fpr[1] = r;          /* frsqrte: ps0 only */
    if (ppc_fres(ctx, ctx->fpr[1], &r)) set_f(ctx, 1, r);
}

/* PSO3_Nj_Vec3_Normalize(v) (original: 0x80387E3C): v *= frsqrte(|v|^2) (stfs, in place);
 * f1 = fres of that factor (= the length estimate) */
void port_Nj_Vec3_Normalize(CPUState* ctx) {
    const u32 v = ctx->gpr[3];
    set_f(ctx, 2, lfs_at(ctx, v)); set_f(ctx, 3, lfs_at(ctx, v + 4));
    set_f(ctx, 0, fmuls(ctx->fpr[2], ctx->fpr[2]));
    set_f(ctx, 4, lfs_at(ctx, v + 8));
    fmadds(ctx, 0, ctx->fpr[3], ctx->fpr[3], ctx->fpr[0]);
    fmadds(ctx, 1, ctx->fpr[4], ctx->fpr[4], ctx->fpr[0]);
    f64 r;
    if (ppc_frsqrte(ctx, ctx->fpr[1], &r)) ctx->fpr[0] = r;
    for (u32 i = 0; i < 3; i++) {
        set_f(ctx, 2 + i, fmuls(ctx->fpr[0], ctx->fpr[2 + i]));
        stfs_at(ctx, v + 4 * i, ctx->fpr[2 + i]);
    }
    if (ppc_fres(ctx, ctx->fpr[0], &r)) set_f(ctx, 1, r);
}

enum { DIST_STK_RESULT = 8 };                    /* Vec3_Distance: the single stored and read back */
static f64 lfd_at(CPUState* ctx, u32 a) {
    union { u64 u; f64 d; } x = { ((u64)g_u32(ctx, a) << 32) | g_u32(ctx, a + 4) };
    return x.d;
}

/* PSO3_Nj_Vec3_Distance(a, b) (original: 0x803906A8): f1 = |a - b|. The squared distance d is
 * summed z first (fsubs/fmuls/fadds). Below 0.025 it gives 0 (both r2 constants); a NaN comes back
 * as it is; otherwise f1 = d * y, y = frsqrte(d) refined by three Newton steps in double
 * (y = 0.5y * (3 - d y^2)), rounded to single through the stack. */
void port_Nj_Vec3_Distance(CPUState* ctx) {
    const u32 a = ctx->gpr[3], b = ctx->gpr[4], f = ctx->gpr[1] - 0x10;
    mem_write32(ctx, f, ctx->gpr[1]);                                   /* stwu: the back chain */
    set_f(ctx, 1, lfs_at(ctx, a + 8)); set_f(ctx, 0, lfs_at(ctx, b + 8));
    set_f(ctx, 0, (f64)(f32)(ctx->fpr[1] - ctx->fpr[0]));
    set_f(ctx, 3, fmuls(ctx->fpr[0], ctx->fpr[0]));
    set_f(ctx, 1, lfs_at(ctx, a)); set_f(ctx, 0, lfs_at(ctx, b));
    set_f(ctx, 0, (f64)(f32)(ctx->fpr[1] - ctx->fpr[0]));
    set_f(ctx, 2, fmuls(ctx->fpr[0], ctx->fpr[0]));
    set_f(ctx, 1, lfs_at(ctx, a + 4)); set_f(ctx, 0, lfs_at(ctx, b + 4));
    set_f(ctx, 0, (f64)(f32)(ctx->fpr[1] - ctx->fpr[0]));
    set_f(ctx, 0, fmuls(ctx->fpr[0], ctx->fpr[0]));
    set_f(ctx, 0, (f64)(f32)(ctx->fpr[2] + ctx->fpr[0]));
    set_f(ctx, 4, (f64)(f32)(ctx->fpr[3] + ctx->fpr[0]));
    const f64 d = ctx->fpr[4];
    set_f(ctx, 0, lfs_at(ctx, GUEST_R2 - K_DIST_MIN_SQ));                      /* 0.025 */
    if (d < ctx->fpr[0]) { set_f(ctx, 1, lfs_at(ctx, GUEST_R2 - K_DIST_ZERO)); return; }   /* 0 */
    set_f(ctx, 0, lfs_at(ctx, GUEST_R2 - K_DIST_ZERO));
    if (!(d > ctx->fpr[0])) { ctx->fpr[1] = d; return; }                /* fmr: ps0 only */
    f64 r;
    if (ppc_frsqrte(ctx, d, &r)) ctx->fpr[0] = r;                       /* frsqrte: ps0 only */
    const f64 half = lfd_at(ctx, GUEST_R2 - K_DIST_HALF), three = lfd_at(ctx, GUEST_R2 - K_DIST_THREE);
    ctx->fpr[3] = half; ctx->fpr[2] = three;                            /* lfd: ps0 only */
    for (int i = 0; i < 3; i++) {                                       /* the double ops: ps0 only */
        ctx->fpr[1] = half * ctx->fpr[0];
        ctx->fpr[0] = ctx->fpr[0] * ctx->fpr[0];
        ctx->fpr[0] = d * ctx->fpr[0];
        ctx->fpr[0] = three - ctx->fpr[0];
        ctx->fpr[0] = ctx->fpr[1] * ctx->fpr[0];
    }
    ctx->fpr[0] = d * ctx->fpr[0];
    set_f(ctx, 0, (f64)(f32)ctx->fpr[0]);                               /* frsp */
    stfs_at(ctx, f + DIST_STK_RESULT, ctx->fpr[0]);
    set_f(ctx, 1, lfs_at(ctx, f + DIST_STK_RESULT));
}

/* ---- Ninja's camera, view and rounding helpers (0x803846F8-0x80384BB0, all unnamed in Ghidra;
 * the names are the Ninja SDK functions they match by what they do - FLAGGED: inferred). Float
 * lanes as the recompiled originals: a single op (lfs, fadds, fmuls, fdivs, frsp) sets both, fneg /
 * fmr / lfd / a double op only ps0. ---- */
static void stfd_at(CPUState* ctx, u32 a, f64 v) {
    union { f64 d; u64 u; } x = { v };
    mem_write32(ctx, a, (u32)(x.u >> 32)); mem_write32(ctx, a + 4, (u32)x.u);
}
static f64 fdivs(f64 a, f64 b) { return (f64)(f32)(a / b); }

/* njRoundOff / njRoundUp style (originals: 0x803846F8 truncate, 0x8038473C round away from 0):
 * f1 = round_fn(x) for x >= 0 (or NaN), else -round_fn(-x), rounded to single; round_fn is the
 * math library's floor (0x8034C2D0) / ceil (0x8034C090, FLAGGED: inferred) */
static void round_by(CPUState* ctx, u32 fn, u32 k_zero) {
    port_frame_enter(ctx, 0x10);
    set_f(ctx, 0, lfs_at(ctx, GUEST_R2 - k_zero));                      /* 0.0 */
    if (!(ctx->fpr[1] < ctx->fpr[0])) {
        guest_call(ctx, fn);
        set_f(ctx, 1, (f64)(f32)ctx->fpr[1]);
    } else {
        ctx->fpr[1] = -ctx->fpr[1];
        guest_call(ctx, fn);
        set_f(ctx, 0, (f64)(f32)ctx->fpr[1]);
        ctx->fpr[1] = -ctx->fpr[0];
    }
    port_frame_leave(ctx, 0x10);
}
void port_Nj_Trunc(CPUState* ctx) { round_by(ctx, PSO3_floor, K_TRUNC_ZERO); }
void port_Nj_RoundAway(CPUState* ctx) { round_by(ctx, PSO3_ceil, K_CEIL_ZERO); }

/* njInitCamera(camera) (original: 0x803847B8): position 0, direction (0, 0, -1), roll 0, angle
 * 0x2AAA (60 degrees), near clip -1, far clip -60000 */
void port_Nj_InitCamera(CPUState* ctx) {
    const u32 c = ctx->gpr[3];
    /* position (0, 0, 0) and direction x, y = 0 */
    set_f(ctx, 0, lfs_at(ctx, GUEST_R2 - K_CAM_ZERO));                      /* 0.0 */
    for (u32 i = 0; i < 5; i++) stfs_at(ctx, c + 4 * i, ctx->fpr[0]);
    /* direction z, roll, angle, near clip */
    set_f(ctx, 0, lfs_at(ctx, GUEST_R2 - K_CAM_DIR_Z));                      /* -1.0 */
    stfs_at(ctx, c + NJCAM_DIR_Z, ctx->fpr[0]);
    write_u32(ctx, c + NJCAM_ROLL, 0);
    write_u32(ctx, c + NJCAM_ANGLE, NJCAM_DEFAULT_ANGLE);
    stfs_at(ctx, c + NJCAM_NEAR, ctx->fpr[0]);
    /* far clip */
    set_f(ctx, 0, lfs_at(ctx, GUEST_R2 - K_CAM_FAR));                      /* -60000.0 */
    stfs_at(ctx, c + NJCAM_FAR, ctx->fpr[0]);
    ctx->gpr[0] = NJCAM_DEFAULT_ANGLE;
}

/* njSetCamera(camera) (original: 0x803847F8): the current matrix = look-at from the position to
 * position + direction (up NJ_UP_CAMERA), then the roll, then the perspective of the angle */
void port_Nj_SetCamera(CPUState* ctx) {
    const u32 c = ctx->gpr[3], f = port_frame_enter(ctx, 0x20);
    write_u32(ctx, f + SETCAM_STK_R31, ctx->gpr[31]);
    /* the look-at point = position + direction */
    for (u32 i = 0; i < 3; i++) {
        set_f(ctx, 1, lfs_at(ctx, c + NJCAM_POS + 4 * i)); set_f(ctx, 0, lfs_at(ctx, c + NJCAM_DIR + 4 * i));
        set_f(ctx, 0, (f64)(f32)(ctx->fpr[1] + ctx->fpr[0]));
        stfs_at(ctx, f + SETCAM_STK_TARGET + 4 * i, ctx->fpr[0]);
    }
    /* look-at, then the roll, then the perspective of the angle */
    guest_call(ctx, NJ_FN_LOOK_AT, c, f + SETCAM_STK_TARGET, NJ_UP_CAMERA);
    guest_call(ctx, NJ_FN_CAMERA_ROLL, read_u32(ctx, c + NJCAM_ROLL));
    guest_call(ctx, NJ_FN_SET_PERSPECTIVE, read_u32(ctx, c + NJCAM_ANGLE));
    port_frame_leave(ctx, 0x20);
}

/* (original: 0x80384870) the camera moved by (f1, f2, f3): NJ_FN_TRANSLATE_NEG */
void port_Nj_CameraTranslate(CPUState* ctx) {
    port_frame_enter(ctx, 0x10);
    guest_call(ctx, NJ_FN_TRANSLATE_NEG);
    port_frame_leave(ctx, 0x10);
}

/* (original: 0x80384890) (f1 x, f2 y, f3 z): the current matrix = identity, then a look-at to the
 * point (x, y, z), up NJ_UP_LOOKAT. The eye is a frame local that NJ_FN_GET_EYE (an empty
 * function) was meant to fill - the original passes it uninitialised (whatever the stack holds) */
void port_Nj_LookAtPoint(CPUState* ctx) {
    const f64 x = ctx->fpr[1], y = ctx->fpr[2], z = ctx->fpr[3];
    const u32 f = port_frame_enter(ctx, 0x40);
    const f64 s31 = ctx->fpr[31], s30 = ctx->fpr[30], s29 = ctx->fpr[29];
    stfd_at(ctx, f + LOOKAT_STK_SAVE_F31, s31); stfd_at(ctx, f + LOOKAT_STK_SAVE_F30, s30); stfd_at(ctx, f + LOOKAT_STK_SAVE_F29, s29);
    ctx->fpr[29] = x; ctx->fpr[30] = y; ctx->fpr[31] = z;               /* fmr: ps0 only */
    guest_call(ctx, NJ_FN_GET_EYE, f + LOOKAT_STK_EYE);
    stfs_at(ctx, f + LOOKAT_STK_TARGET, x); stfs_at(ctx, f + LOOKAT_STK_TARGET + 4, y); stfs_at(ctx, f + LOOKAT_STK_TARGET + 8, z);
    /* identity, then look from the eye to the point */
    guest_call(ctx, PSO3_Nj_UnitMatrix, 0);
    guest_call(ctx, NJ_FN_LOOK_AT, f + LOOKAT_STK_EYE, f + LOOKAT_STK_TARGET, NJ_UP_LOOKAT);
    ctx->fpr[31] = s31; ctx->fpr[30] = s30; ctx->fpr[29] = s29;         /* lfd: ps0 only */
    port_frame_leave(ctx, 0x40);
}

/* (original: 0x80384900) the camera roll: current = rotation about z by -roll (Ninja units,
 * converted in double through the 0x43300000 magic and rounded once) x current */
void port_Nj_CameraRoll(CPUState* ctx) {
    const u32 f = port_frame_enter(ctx, 0x40);
    const u32 neg = (0u - ctx->gpr[3]) ^ 0x80000000u;
    ctx->gpr[0] = neg;
    write_u32(ctx, f + ROLL_STK_MAGIC_LO, neg); write_u32(ctx, f + ROLL_STK_MAGIC_HI, 0x43300000u);
    ctx->fpr[2] = lfd_at(ctx, GUEST_R2 - K_RAD_PER_UNIT);                       /* 2 pi / 65536 */
    ctx->fpr[1] = lfd_at(ctx, GUEST_R2 - K_MAGIC_S32);                       /* 2^52 + 2^31 */
    ctx->fpr[0] = lfd_at(ctx, f + ROLL_STK_MAGIC_HI) - ctx->fpr[1];
    set_f(ctx, 1, (f64)(f32)(ctx->fpr[2] * ctx->fpr[0]));
    /* rotation about z (axis 'z'), multiplied onto the current matrix */
    guest_call(ctx, PSO3_MTXRotRad, f + ROLL_STK_MTX, 'z');
    const u32 m = read_u32(ctx, NJ_CURRENT);
    guest_call(ctx, PSO3_MTXConcat, f + ROLL_STK_MTX, m, m);
    port_frame_leave(ctx, 0x40);
}

/* (original: 0x80384968) Nj_TranslateM(current, -f1, -f2, -f3) */
void port_Nj_TranslateNeg(CPUState* ctx) {
    port_frame_enter(ctx, 0x10);
    for (u32 r = 1; r <= 3; r++) ctx->fpr[r] = -ctx->fpr[r];           /* fneg: ps0 only */
    guest_call(ctx, PSO3_Nj_TranslateM, 0);
    port_frame_leave(ctx, 0x10);
}

/* (original: 0x80384998) empty - presumably a get-eye-position left as a stub */
void port_Nj_GetEye(CPUState* ctx) { (void)ctx; }

/* (original: 0x8038499C) (eye, target, up): current = MTXLookAt(eye, up, target) */
void port_Nj_LookAt(CPUState* ctx) {
    const u32 eye = ctx->gpr[3], target = ctx->gpr[4], up = ctx->gpr[5];
    port_frame_enter(ctx, 0x10);
    ctx->gpr[0] = eye;
    guest_call(ctx, PSO3_MTXLookAt, read_u32(ctx, NJ_CURRENT), eye, up, target);
    port_frame_leave(ctx, 0x10);
}

/* njClipZ(f1 near, f2 far) (original: 0x803849CC): both clamped to [-65535, -1] (a NaN stays a
 * NaN), stored negated: NJ_VIEW_CLIP +4 = -near, +0 = -far */
static f64 clip_clamp(CPUState* ctx, f64 v) {
    set_f(ctx, 0, lfs_at(ctx, GUEST_R2 - K_CLIP_NEAR_MAX));                      /* -1.0 */
    if (v > ctx->fpr[0]) v = ctx->fpr[0];
    set_f(ctx, 0, lfs_at(ctx, GUEST_R2 - K_CLIP_FAR_MIN));                      /* -65535.0 */
    if (v < ctx->fpr[0]) v = ctx->fpr[0];
    return v;
}
void port_Nj_ClipZ(CPUState* ctx) {
    ctx->fpr[1] = clip_clamp(ctx, ctx->fpr[1]);                         /* fmr: ps0 only */
    ctx->fpr[2] = clip_clamp(ctx, ctx->fpr[2]);
    ctx->gpr[3] = NJ_VIEW_CLIP;
    ctx->fpr[0] = -ctx->fpr[1]; stfs_at(ctx, NJ_VIEW_CLIP + VCLIP_NEAR, ctx->fpr[0]);
    ctx->fpr[0] = -ctx->fpr[2]; stfs_at(ctx, NJ_VIEW_CLIP + VCLIP_FAR, ctx->fpr[0]);
}

/* the screen's projection terms from its distance d and width w / height h:
 * +0 = w d, +4 = -(h d), +0x10 = 1 / (w d), +0x14 = 1 / -(h d) (the constant 1.0 at r2 - k_one) */
static void screen_terms(CPUState* ctx, f64 w, f64 h, f64 d, u32 k_one) {
    set_f(ctx, 3, fmuls(w, d)); stfs_at(ctx, NJ_VIEW_SCREEN + VSCR_X_SCALE, ctx->fpr[3]);
    set_f(ctx, 0, fmuls(h, d));
    ctx->fpr[2] = -ctx->fpr[0]; stfs_at(ctx, NJ_VIEW_SCREEN + VSCR_Y_SCALE, ctx->fpr[2]);
    set_f(ctx, 1, lfs_at(ctx, GUEST_R2 - k_one));
    set_f(ctx, 0, fdivs(ctx->fpr[1], ctx->fpr[3])); stfs_at(ctx, NJ_VIEW_SCREEN + VSCR_INV_X, ctx->fpr[0]);
    set_f(ctx, 0, (f64)(f32)ctx->fpr[2]);
    set_f(ctx, 0, fdivs(ctx->fpr[1], ctx->fpr[0])); stfs_at(ctx, NJ_VIEW_SCREEN + VSCR_INV_Y, ctx->fpr[0]);
}

/* (original: 0x80384A28) (f1 w, f2 h): the screen size - NJ_VIEW_SCREEN +0x1C = w, +0x20 = h, +0x24 =
 * h / w, and the projection terms with the current distance (+0x18) */
void port_Nj_SetScreenSize(CPUState* ctx) {
    const f64 w = ctx->fpr[1], h = ctx->fpr[2];
    ctx->gpr[3] = NJ_VIEW_SCREEN;
    stfs_at(ctx, NJ_VIEW_SCREEN + VSCR_WIDTH, w); stfs_at(ctx, NJ_VIEW_SCREEN + VSCR_HEIGHT, h);
    set_f(ctx, 0, fdivs(h, w)); stfs_at(ctx, NJ_VIEW_SCREEN + VSCR_ASPECT, ctx->fpr[0]);
    set_f(ctx, 0, (f64)(f32)w);
    set_f(ctx, 1, lfs_at(ctx, NJ_VIEW_SCREEN + VSCR_DISTANCE));
    screen_terms(ctx, ctx->fpr[0], (f64)(f32)h, ctx->fpr[1], K_ONE_SCREEN_SIZE);
}

/* njSetPerspective(angle) (original: 0x80384A7C): the distance for a field of view of angle
 * (Ninja units): +0x18 = +0x28 / (2 tan(angle / 2)) - tan as sin / cos from the table - then the
 * projection terms */
void port_Nj_SetPerspective(CPUState* ctx) {
    const u32 f = port_frame_enter(ctx, 0x20);
    port_save_fpr(ctx, f + PERSP_STK_F31, 31);
    write_u32(ctx, f + PERSP_STK_R31, ctx->gpr[31]);
    /* half the angle, through cos and sin of the table: tan = sin / cos */
    const s32 a = (s32)ctx->gpr[3];
    ctx->gpr[0] = (u32)a + ((u32)a >> 31);
    const u32 half = (u32)((s32)ctx->gpr[0] >> 1);
    guest_call(ctx, PSO3_Nj_Cos, half);
    const f64 c = ctx->fpr[1];
    guest_call(ctx, PSO3_Nj_Sin, half);
    set_f(ctx, 1, fdivs(ctx->fpr[1], c));
    set_f(ctx, 0, lfs_at(ctx, GUEST_R2 - K_TWO));                      /* 2.0 */
    set_f(ctx, 1, fmuls(ctx->fpr[0], ctx->fpr[1]));
    ctx->gpr[3] = NJ_VIEW_SCREEN;
    set_f(ctx, 0, lfs_at(ctx, NJ_VIEW_SCREEN + VSCR_PERSP_NUM));
    set_f(ctx, 1, fdivs(ctx->fpr[0], ctx->fpr[1])); stfs_at(ctx, NJ_VIEW_SCREEN + VSCR_DISTANCE, ctx->fpr[1]);
    screen_terms(ctx, lfs_at(ctx, NJ_VIEW_SCREEN + VSCR_WIDTH), lfs_at(ctx, NJ_VIEW_SCREEN + VSCR_HEIGHT), ctx->fpr[1], K_ONE_PERSPECTIVE);
    ctx->ps1[31] = lfs_at(ctx, f + PERSP_STK_F31_PS1);                               /* psq_l, then lfd */
    ctx->fpr[31] = lfd_at(ctx, f + PERSP_STK_F31);
    port_frame_leave(ctx, 0x20);
}

/* njSetScreen(screen) (original: 0x80384B24): the distance (+0x18) and centre (+8, +0xC) copied
 * into NJ_VIEW_SCREEN, the projection terms, then NJ_VIEW_CLIP +8 / +0xC / +0x10 / +0x14 = its +0x20 / +0x18
 * minus the centre x and +0x24 / +0x1C minus the centre y */
void port_Nj_SetScreen(CPUState* ctx) {
    const u32 s = ctx->gpr[3];
    set_f(ctx, 1, lfs_at(ctx, s + VSCR_DISTANCE));
    ctx->gpr[4] = NJ_VIEW_SCREEN;
    stfs_at(ctx, NJ_VIEW_SCREEN + VSCR_DISTANCE, ctx->fpr[1]);
    set_f(ctx, 5, lfs_at(ctx, s + VSCR_CENTRE_X)); stfs_at(ctx, NJ_VIEW_SCREEN + VSCR_CENTRE_X, ctx->fpr[5]);
    set_f(ctx, 4, lfs_at(ctx, s + VSCR_CENTRE_Y)); stfs_at(ctx, NJ_VIEW_SCREEN + VSCR_CENTRE_Y, ctx->fpr[4]);
    set_f(ctx, 0, lfs_at(ctx, NJ_VIEW_SCREEN + VSCR_WIDTH));
    screen_terms(ctx, ctx->fpr[0], lfs_at(ctx, NJ_VIEW_SCREEN + VSCR_HEIGHT), ctx->fpr[1], K_ONE_SET_SCREEN);
    ctx->gpr[3] = NJ_VIEW_CLIP;
    static const u32 src[4] = {0x20, 0x18, 0x24, 0x1C};
    for (u32 i = 0; i < 4; i++) {
        set_f(ctx, 0, (f64)(f32)(lfs_at(ctx, NJ_VIEW_CLIP + src[i]) - ctx->fpr[i < 2 ? 5 : 4]));
        stfs_at(ctx, NJ_VIEW_CLIP + VCLIP_BOUNDS + 4 * i, ctx->fpr[0]);
    }
}

/* ---- Ninja's projection set-up and camera motion (0x80384BB4-0x80385FDC, unnamed in Ghidra; names
 * FLAGGED: inferred). Registers the originals keep across calls (f28-f31, r26-r31) are given the
 * same values here while the callees run, so the callees' frames hold what they held. ---- */
static void restore_fpr(CPUState* ctx, u32 at, u32 r) {               /* psq_l at + 8, then lfd at */
    ctx->ps1[r] = lfs_at(ctx, at + 0xC);
    ctx->fpr[r] = lfd_at(ctx, at);
}
static void save_gprs(CPUState* ctx, u32 r11, u32 first) {            /* _savegpr_<first>: below r11 */
    for (u32 r = first; r <= 31; r++) write_u32(ctx, r11 - 4 * (32 - r), ctx->gpr[r]);
}
static void restore_gprs(CPUState* ctx, u32 r11, u32 first) {
    for (u32 r = first; r <= 31; r++) ctx->gpr[r] = read_u32(ctx, r11 - 4 * (32 - r));
}
/* an integer as a single through the 0x43300000 magic double the original leaves at `at`
 * (signed: the word stored xor 0x80000000) */
static f64 int_single_at(CPUState* ctx, u32 at, u32 v, bool is_signed) {
    write_u32(ctx, at, 0x43300000u); write_u32(ctx, at + 4, is_signed ? v ^ 0x80000000u : v);
    return is_signed ? (f64)(f32)(f64)(s32)v : (f64)(f32)(f64)v;
}
static f64 int_double_at(CPUState* ctx, u32 at, u32 v) {               /* the same, fsub (double) */
    write_u32(ctx, at, 0x43300000u); write_u32(ctx, at + 4, v ^ 0x80000000u);
    return (f64)(s32)v;
}
static u32 fctiwz_at(CPUState* ctx, f64 x, u32 at) {
    u64 r = 0;
    if (!ppc_fctiw(ctx, x, true, &r)) port_branch("Nj: float conversion refused");
    write_u32(ctx, at, (u32)(r >> 32)); write_u32(ctx, at + 4, (u32)r);
    return (u32)r;
}

/* (original: 0x80384BB4) (r3 angle, f1 aspect, f2 near, f3 far): the 3D projection. The field of
 * view: half of angle x 0.85 (Ninja units, truncated) -> t = tan / aspect -> 2 atan(t) in Ninja
 * units (truncated) -> degrees; MTXPerspective(NJ_2D_VIEW, fov, aspect, near, far) and
 * GXSetProjection(perspective). NJ_2D_VIEW +0x40 = 0, +0x44 near, +0x48 far, +0x4C aspect, +0x50 =
 * half the screen height x m11, +0x54 its inverse; NJ_VIEW_SCREEN: distance = that, width aspect
 * x 3/4, height 1, and the projection terms; NJ_VIEW_CLIP +0 = far, +4 = near */
void port_Nj_SetProjection(CPUState* ctx) {
    const f64 aspect = ctx->fpr[1], near = ctx->fpr[2], far = ctx->fpr[3];
    const u32 ang = ctx->gpr[3], r31 = ctx->gpr[31], f = port_frame_enter(ctx, 0x80);
    port_save_fpr(ctx, f + PROJ_STK_SAVE_F31, 31); port_save_fpr(ctx, f + PROJ_STK_SAVE_F30, 30);
    port_save_fpr(ctx, f + PROJ_STK_SAVE_F29, 29); port_save_fpr(ctx, f + PROJ_STK_SAVE_F28, 28);
    write_u32(ctx, f + PROJ_STK_R31, r31);
    ctx->fpr[29] = aspect; ctx->fpr[30] = near; ctx->fpr[31] = far;     /* fmr: ps0 only */
    /* field of view: half of angle x 0.85, then 2 atan(tan / aspect) in Ninja units */
    ctx->fpr[1] = lfd_at(ctx, GUEST_R2 - K_MAGIC_S32_B);
    set_f(ctx, 1, int_single_at(ctx, f + PROJ_STK_MAGIC_ANGLE, ang, true));
    set_f(ctx, 0, lfs_at(ctx, GUEST_R2 - K_FOV_SCALE));                      /* 0.85 */
    set_f(ctx, 0, fmuls(ctx->fpr[1], ctx->fpr[0]));
    const u32 a = fctiwz_at(ctx, ctx->fpr[0], f + PROJ_STK_CONV_HALF);
    ctx->gpr[0] = a + (a >> 31);
    const u32 half = (u32)((s32)ctx->gpr[0] >> 1);
    ctx->gpr[31] = half;
    guest_call(ctx, PSO3_Nj_Cos, half);
    ctx->fpr[28] = ctx->fpr[1];
    guest_call(ctx, PSO3_Nj_Sin, half);
    set_f(ctx, 0, fdivs(ctx->fpr[1], ctx->fpr[28]));
    set_f(ctx, 1, fdivs(ctx->fpr[0], ctx->fpr[29]));
    guest_call(ctx, PSO3_atan);
    set_f(ctx, 1, (f64)(f32)ctx->fpr[1]);
    ctx->fpr[2] = lfd_at(ctx, GUEST_R2 - K_DEG_PER_UNIT);                       /* 360 / 65536 */
    ctx->fpr[0] = lfd_at(ctx, GUEST_R2 - K_UNITS_PER_RAD) * ctx->fpr[1];         /* 65536 / 2 pi */
    const u32 units = fctiwz_at(ctx, ctx->fpr[0], f + PROJ_STK_CONV_UNITS) << 1;
    ctx->fpr[1] = lfd_at(ctx, GUEST_R2 - K_MAGIC_S32_B);
    ctx->fpr[0] = int_double_at(ctx, f + PROJ_STK_MAGIC_UNITS, units);
    ctx->gpr[0] = units ^ 0x80000000u;
    set_f(ctx, 1, (f64)(f32)(ctx->fpr[2] * ctx->fpr[0]));
    ctx->fpr[2] = aspect; ctx->fpr[3] = near; ctx->fpr[4] = far;
    /* the GX projection matrix, then the view terms kept beside it */
    guest_call(ctx, PSO3_MTXPerspective, NJ_2D_VIEW);
    guest_call(ctx, PSO3_GXSetProjection, NJ_2D_VIEW, 0);
    const u32 v = NJ_2D_VIEW;
    write_u32(ctx, v + VIEW_ZERO, 0);
    stfs_at(ctx, v + VIEW_NEAR, near); stfs_at(ctx, v + VIEW_FAR, far); stfs_at(ctx, v + VIEW_ASPECT, aspect);
    set_f(ctx, 2, lfs_at(ctx, GUEST_R2 - K_HALF));                      /* 0.5 */
    const u32 height = mem_read16(ctx, read_u32(ctx, NJ_SCREEN) + SCREEN_HEIGHT_U16);
    ctx->fpr[1] = lfd_at(ctx, GUEST_R2 - K_MAGIC_U32);
    set_f(ctx, 1, int_single_at(ctx, f + PROJ_STK_MAGIC_HEIGHT, height, false));
    set_f(ctx, 0, fmuls(ctx->fpr[1], lfs_at(ctx, v + VIEW_PROJ_M11)));
    set_f(ctx, 2, fmuls(ctx->fpr[2], ctx->fpr[0])); stfs_at(ctx, v + VIEW_HALF_HEIGHT, ctx->fpr[2]);
    set_f(ctx, 3, lfs_at(ctx, GUEST_R2 - K_ONE));                      /* 1.0 */
    set_f(ctx, 0, fdivs(ctx->fpr[3], ctx->fpr[2])); stfs_at(ctx, v + VIEW_INV_HALF_HEIGHT, ctx->fpr[0]);
    /* the screen terms: distance = half the height x m11, width = aspect x 3/4, height 1 */
    const u32 s = NJ_VIEW_SCREEN;
    stfs_at(ctx, s + VSCR_DISTANCE, ctx->fpr[2]);
    set_f(ctx, 0, lfs_at(ctx, GUEST_R2 - K_FOUR_THIRDS));                      /* 4 / 3 */
    set_f(ctx, 1, fdivs(aspect, ctx->fpr[0])); stfs_at(ctx, s + VSCR_WIDTH, ctx->fpr[1]);
    stfs_at(ctx, s + VSCR_HEIGHT, ctx->fpr[3]);
    set_f(ctx, 0, fdivs(ctx->fpr[3], aspect)); stfs_at(ctx, s + VSCR_ASPECT, ctx->fpr[0]);
    set_f(ctx, 0, (f64)(f32)ctx->fpr[2]);
    set_f(ctx, 2, fmuls(ctx->fpr[1], ctx->fpr[0])); stfs_at(ctx, s + VSCR_X_SCALE, ctx->fpr[2]);
    set_f(ctx, 0, fmuls(ctx->fpr[3], ctx->fpr[0]));
    ctx->fpr[1] = -ctx->fpr[0]; stfs_at(ctx, s + VSCR_Y_SCALE, ctx->fpr[1]);
    set_f(ctx, 0, fdivs(ctx->fpr[3], ctx->fpr[2])); stfs_at(ctx, s + VSCR_INV_X, ctx->fpr[0]);
    set_f(ctx, 0, (f64)(f32)ctx->fpr[1]);
    set_f(ctx, 0, fdivs(ctx->fpr[3], ctx->fpr[0])); stfs_at(ctx, s + VSCR_INV_Y, ctx->fpr[0]);
    ctx->gpr[3] = NJ_VIEW_CLIP; ctx->gpr[4] = v; ctx->gpr[0] = 0x43300000u;
    stfs_at(ctx, NJ_VIEW_CLIP + VCLIP_FAR, far); stfs_at(ctx, NJ_VIEW_CLIP + VCLIP_NEAR, near);
    restore_fpr(ctx, f + PROJ_STK_SAVE_F31, 31); restore_fpr(ctx, f + PROJ_STK_SAVE_F30, 30);
    restore_fpr(ctx, f + PROJ_STK_SAVE_F29, 29); restore_fpr(ctx, f + PROJ_STK_SAVE_F28, 28);
    ctx->gpr[31] = r31;
    port_frame_leave(ctx, 0x80);
}

/* ---- camera motion. NJ_CMOTION points at the current interpolation context (NJ_CMOTION_CTXS,
 * 0x40 bytes each): +0 the key data, +4 / +8 the key-list header sizes, +0xC / +0x10 the key-list
 * pointer / count arrays, +0x14 the frame, +0x18 / +0x20 the motion's frame count / type, +0x1C the
 * element being read, +0x24 / +0x28 / +0x2C the vector, rotation and integer-angle interpolators
 * (by the motion's interpolation mode). (Layout FLAGGED: inferred from use.) ---- */
static u32 cmo(CPUState* ctx) { return read_u32(ctx, NJ_CMOTION); }

/* (original: 0x80385D20) (n): NJ_CMOTION = context n */
void port_Nj_CMotion_Select(CPUState* ctx) {
    const u32 off = ctx->gpr[3] << CMO_SIZE_SHIFT;
    ctx->gpr[4] = off; ctx->gpr[3] = 0x80540000u;
    ctx->gpr[0] = NJ_CMOTION_CTXS + off;
    write_u32(ctx, NJ_CMOTION, ctx->gpr[0]);
}

/* (original: 0x80385BB8) (n elements): +4 = 4n, +8 = 8n, +0xC = the data, +0x10 = data + 4n, +0x1C = 0 */
void port_Nj_CMotion_SetElements(CPUState* ctx) {
    const u32 n4 = ctx->gpr[3] << 2, c = cmo(ctx);
    write_u32(ctx, c + CMO_LIST_BYTES, n4);
    write_u32(ctx, c + CMO_LIST_BYTES_X2, n4 + n4);
    const u32 data = read_u32(ctx, c + CMO_DATA);
    write_u32(ctx, c + CMO_LIST_PTRS, data);
    write_u32(ctx, c + CMO_LIST_COUNTS, data + read_u32(ctx, c + CMO_LIST_BYTES));
    write_u32(ctx, c + CMO_ELEMENT, 0);
    ctx->gpr[0] = 0; ctx->gpr[3] = c; ctx->gpr[4] = data;
}

/* (original: 0x80385BFC) the next motion: data += +8, the lists again from there, +0x1C = 0 */
void port_Nj_CMotion_Next(CPUState* ctx) {
    const u32 c = cmo(ctx), data = read_u32(ctx, c + CMO_DATA) + read_u32(ctx, c + CMO_LIST_BYTES_X2);
    write_u32(ctx, c + CMO_DATA, data);
    write_u32(ctx, c + CMO_LIST_PTRS, data);
    write_u32(ctx, c + CMO_LIST_COUNTS, data + read_u32(ctx, c + CMO_LIST_BYTES));
    write_u32(ctx, c + CMO_ELEMENT, 0);
    ctx->gpr[0] = 0; ctx->gpr[3] = c; ctx->gpr[4] = data;
}

/* (original: 0x80385C38) (motion or 0 = NJ_CMOTION_DEFAULT, f1 frame): the context from the
 * motion - data +0, frame count +4, type (u16 +8), frame, element 0, the elements (u16 +0xA without
 * the mode bits 0xC0), and the interpolators of mode (bits 6-7): NJ_CMOTION_VEC_FNS[mode],
 * NJ_CMOTION_ROT_FNS[NJ_MOTION_ALT_INTERP ? 3 : mode], NJ_CMOTION_ANGLE_FN */
void port_Nj_CMotion_Begin(CPUState* ctx) {
    u32 m = ctx->gpr[3];
    const u32 f = port_frame_enter(ctx, 0x10);
    write_u32(ctx, f + STK16_R31, ctx->gpr[31]);
    if (!m) m = NJ_CMOTION_DEFAULT;
    const u32 mode = (mem_read16(ctx, m + MOTION_ELEMS) & CMO_MODE_MASK) >> CMO_MODE_SHIFT;
    write_u32(ctx, cmo(ctx), read_u32(ctx, m + MOTION_DATA));
    write_u32(ctx, cmo(ctx) + CMO_FRAME_COUNT, read_u32(ctx, m + MOTION_FRAMES));
    write_u32(ctx, cmo(ctx) + CMO_TYPE, mem_read16(ctx, m + MOTION_TYPE));
    stfs_at(ctx, cmo(ctx) + CMO_FRAME, ctx->fpr[1]);
    write_u32(ctx, cmo(ctx) + CMO_ELEMENT, 0);
    const u32 r31 = ctx->gpr[31];
    ctx->gpr[31] = mode;
    guest_call(ctx, NJ_FN_CMOTION_SET_ELEMENTS, mem_read16(ctx, m + MOTION_ELEMS) & CMO_ELEMS_MASK);
    ctx->gpr[4] = mode << 2;
    write_u32(ctx, cmo(ctx) + CMO_FN_VEC, read_u32(ctx, NJ_CMOTION_VEC_FNS + (mode << 2)));
    const u32 rot = read_u32(ctx, NJ_MOTION_ALT_INTERP) ? NJ_CMOTION_ROT_FNS + 3 * 4 : NJ_CMOTION_ROT_FNS + (mode << 2);
    write_u32(ctx, cmo(ctx) + CMO_FN_ROT, read_u32(ctx, rot));
    ctx->gpr[0] = read_u32(ctx, NJ_CMOTION_ANGLE_FN);
    write_u32(ctx, cmo(ctx) + CMO_FN_ANGLE, ctx->gpr[0]);
    ctx->gpr[3] = cmo(ctx);
    ctx->gpr[31] = r31;
    port_frame_leave(ctx, 0x10);
}

/* (originals: 0x80385D38 u32 keys, 0x80385D78 u16 keys) (keys, stride, count, frame): binary search
 * - the last key whose frame (its first field, unsigned) is <= frame (0 if none) */
static void key_search(CPUState* ctx, bool u16_keys) {
    const u32 keys = ctx->gpr[3], stride = ctx->gpr[4], frame = ctx->gpr[6];
    u32 lo = 0, hi = ctx->gpr[5], mid = ctx->gpr[8];
    while (hi - lo > 1) {
        mid = (lo + hi) >> 1;
        const u32 a = keys + mid * stride, k = u16_keys ? mem_read16(ctx, a) : read_u32(ctx, a);
        ctx->gpr[0] = k;
        if (frame < k) hi = mid; else lo = mid;
    }
    ctx->gpr[0] = hi - lo; ctx->gpr[5] = hi; ctx->gpr[7] = lo; ctx->gpr[8] = mid;
    ctx->gpr[3] = lo;
}
void port_Nj_KeySearch32(CPUState* ctx) { key_search(ctx, false); }
void port_Nj_KeySearch16(CPUState* ctx) { key_search(ctx, true); }

/* (originals: 0x80385ECC u32 keys, 0x80385DB8 u16 keys) (keys, stride, count, &k0, &k1, &t, f1
 * frame): k0 = the key at or before the frame (NJ key search on the frame as an unsigned), k1 =
 * the next one (the first again after the last), t = (frame - k0's frame) / (k1 - k0 frames) - or
 * frame - k0's frame if k1 is not later (singles throughout) */
static void key_pair(CPUState* ctx, bool u16_keys) {
    const u32 f = port_frame_enter(ctx, 0x40);
    port_save_fpr(ctx, f + KEYPAIR_STK_SAVE, 31);
    save_gprs(ctx, f + KEYPAIR_STK_SAVE, 26);
    const u32 keys = ctx->gpr[3], stride = ctx->gpr[4], count = ctx->gpr[5];
    const u32 pk0 = ctx->gpr[6], pk1 = ctx->gpr[7], pt = ctx->gpr[8];
    const f64 frame = ctx->fpr[1];
    ctx->gpr[26] = keys; ctx->gpr[27] = stride; ctx->gpr[28] = count;
    ctx->gpr[29] = pk0; ctx->gpr[30] = pk1; ctx->gpr[31] = pt;
    ctx->fpr[31] = frame;                                               /* fmr: ps0 only */
    /* the frame as an unsigned integer, then the key search */
    guest_call(ctx, PSO3_cvt_fp2unsigned);
    const u32 i = guest_call(ctx, u16_keys ? NJ_FN_KEY_SEARCH16 : NJ_FN_KEY_SEARCH32, keys, stride, count, ctx->gpr[3]);
    /* the key at or before the frame, and the next one (wrapping to the first) */
    const u32 k0 = keys + i * stride, k1 = i < count - 1 ? keys + (i + 1) * stride : keys;
    ctx->gpr[4] = k0; ctx->gpr[5] = k1;
    write_u32(ctx, pk0, k0); write_u32(ctx, pk1, k1);
    const u32 f0 = u16_keys ? mem_read16(ctx, k0) : read_u32(ctx, k0);
    const u32 d = (u16_keys ? mem_read16(ctx, k1) : read_u32(ctx, k1)) - f0;
    ctx->gpr[3] = f0;
    ctx->fpr[1] = lfd_at(ctx, GUEST_R2 - K_MAGIC_U32_KEYPAIR);
    if ((s32)d > 0) {
        set_f(ctx, 0, int_single_at(ctx, f + KEYPAIR_STK_MAGIC_A, f0, false));
        set_f(ctx, 2, (f64)(f32)(frame - ctx->fpr[0]));
        ctx->fpr[1] = lfd_at(ctx, GUEST_R2 - K_MAGIC_S32_KEYPAIR);
        ctx->gpr[0] = d ^ 0x80000000u; ctx->gpr[3] = 0x43300000u;
        set_f(ctx, 0, int_single_at(ctx, f + KEYPAIR_STK_MAGIC_B, d, true));
        set_f(ctx, 0, fdivs(ctx->fpr[2], ctx->fpr[0]));
    } else {
        /* this branch builds its magic at +0x10 */
        ctx->gpr[0] = 0x43300000u;
        set_f(ctx, 0, int_single_at(ctx, f + KEYPAIR_STK_MAGIC_B, f0, false));
        set_f(ctx, 0, (f64)(f32)(frame - ctx->fpr[0]));
    }
    stfs_at(ctx, pt, ctx->fpr[0]);
    restore_fpr(ctx, f + KEYPAIR_STK_SAVE, 31);
    restore_gprs(ctx, f + KEYPAIR_STK_SAVE, 26);
    port_frame_leave(ctx, 0x40);
}
void port_Nj_KeyPair32(CPUState* ctx) { key_pair(ctx, false); }
void port_Nj_KeyPair16(CPUState* ctx) { key_pair(ctx, true); }

/* the shared start of the key interpolators: (keys r3, count r4, dst r5, f1 frame) -> the pair
 * pair_fn (NJ_FN_KEY_PAIR32 / 16) finds with stride `stride` (r31 saved at frame size - 4) */
static void interp_keys(CPUState* ctx, u32 size, u32 pair_fn, u32 stride, u32* k0, u32* k1, f64* t, u32* dst) {
    const u32 f = port_frame_enter(ctx, size);
    write_u32(ctx, f + size - 4, ctx->gpr[31]);
    *dst = ctx->gpr[5];
    const u32 r31 = ctx->gpr[31];
    ctx->gpr[31] = *dst;
    guest_call(ctx, pair_fn, ctx->gpr[3], stride, ctx->gpr[4], f + IKEYS_STK_K0, f + IKEYS_STK_K1, f + IKEYS_STK_T);
    ctx->gpr[31] = r31;
    *k0 = read_u32(ctx, f + IKEYS_STK_K0); *k1 = read_u32(ctx, f + IKEYS_STK_K1); *t = lfs_at(ctx, f + IKEYS_STK_T);
}
/* one component: k0 + t (k1 - k0), each step rounded to single */
static void lerp_component(CPUState* ctx, u32 k0, u32 k1, f64 t, u32 at, u32 dst) {
    set_f(ctx, 2, lfs_at(ctx, k0 + at)); set_f(ctx, 1, t); set_f(ctx, 0, lfs_at(ctx, k1 + at));
    set_f(ctx, 0, (f64)(f32)(ctx->fpr[0] - ctx->fpr[2]));
    set_f(ctx, 0, fmuls(ctx->fpr[1], ctx->fpr[0]));
    set_f(ctx, 0, (f64)(f32)(ctx->fpr[2] + ctx->fpr[0]));
    stfs_at(ctx, dst, ctx->fpr[0]);
}

/* (original: 0x80385254) a vector key list (frame u32, x, y, z): dst = the linear interpolation */
void port_Nj_InterpVec3(CPUState* ctx) {
    u32 k0, k1, dst; f64 t;
    interp_keys(ctx, 0x20, NJ_FN_KEY_PAIR32, KEY_STRIDE_VEC3, &k0, &k1, &t, &dst);
    for (u32 i = 0; i < 3; i++) { ctx->gpr[3] = k1; lerp_component(ctx, k0, k1, t, KEY_VALUE + 4 * i, dst + 4 * i); }
    port_frame_leave(ctx, 0x20);
}

/* (original: 0x80385304) the same with x, y only; dst z = 0 */
void port_Nj_InterpVec2(CPUState* ctx) {
    u32 k0, k1, dst; f64 t;
    interp_keys(ctx, 0x20, NJ_FN_KEY_PAIR32, KEY_STRIDE_VEC3, &k0, &k1, &t, &dst);
    for (u32 i = 0; i < 2; i++) { ctx->gpr[3] = k1; lerp_component(ctx, k0, k1, t, KEY_VALUE + 4 * i, dst + 4 * i); }
    set_f(ctx, 0, lfs_at(ctx, GUEST_R2 - K_ZERO));                      /* 0.0 */
    stfs_at(ctx, dst + 8, ctx->fpr[0]);
    port_frame_leave(ctx, 0x20);
}

/* one Ninja angle: a0 + t x (the s16 difference a1 - a0, so the short way round), truncated to an
 * integer - the two magic doubles at frame `at` / at + 8, the conversion at at + 0x10 */
static u32 angle_lerp(CPUState* ctx, u32 at, s32 a0, s32 a1, f64 t) {
    set_f(ctx, 2, int_single_at(ctx, at, (u32)a0, true));
    set_f(ctx, 1, t);
    const u32 diff = (u32)(s32)(int16_t)((u32)a1 - (u32)a0);
    set_f(ctx, 0, int_single_at(ctx, at + 8, diff, true));
    set_f(ctx, 0, fmuls(ctx->fpr[1], ctx->fpr[0]));
    set_f(ctx, 0, (f64)(f32)(ctx->fpr[2] + ctx->fpr[0]));
    ctx->gpr[0] = fctiwz_at(ctx, ctx->fpr[0], at + 0x10);
    ctx->gpr[4] = 0x43300000u; ctx->gpr[5] = (u32)a0;
    return ctx->gpr[0];
}

/* (original: 0x80385398) an angle key list (frame u32, angle s32): dst = angle_lerp */
void port_Nj_InterpAngle(CPUState* ctx) {
    u32 k0, k1, dst; f64 t;
    interp_keys(ctx, 0x40, NJ_FN_KEY_PAIR32, KEY_STRIDE_ANGLE, &k0, &k1, &t, &dst);
    ctx->fpr[3] = lfd_at(ctx, GUEST_R2 - K_MAGIC_S32_C);
    const u32 v = angle_lerp(ctx, ctx->gpr[1] + 0x18, (s32)read_u32(ctx, k0 + KEY_VALUE), (s32)read_u32(ctx, k1 + KEY_VALUE), t);
    ctx->gpr[3] = k1;
    write_u32(ctx, dst, v);
    port_frame_leave(ctx, 0x40);
}

/* (originals: 0x80385440 s32 angles, stride 0x10; 0x803855A0 s16 angles, u16 frames, stride 8)
 * three angle keys (x, y, z): dst[3] = angle_lerp of each */
static void interp_angle3(CPUState* ctx, bool s16_keys) {
    u32 k0, k1, dst; f64 t;
    interp_keys(ctx, 0x70, s16_keys ? NJ_FN_KEY_PAIR16 : NJ_FN_KEY_PAIR32, s16_keys ? KEY_STRIDE_ANGLE : KEY_STRIDE_VEC3, &k0, &k1, &t, &dst);
    ctx->fpr[3] = lfd_at(ctx, GUEST_R2 - K_MAGIC_S32_C);
    for (u32 i = 0; i < 3; i++) {
        const u32 a = s16_keys ? 2 + 2 * i : KEY_VALUE + 4 * i;
        const s32 a0 = s16_keys ? (int16_t)mem_read16(ctx, k0 + a) : (s32)read_u32(ctx, k0 + a);
        const s32 a1 = s16_keys ? (int16_t)mem_read16(ctx, k1 + a) : (s32)read_u32(ctx, k1 + a);
        ctx->gpr[3] = k1;
        write_u32(ctx, dst + 4 * i, angle_lerp(ctx, ctx->gpr[1] + 0x18 + 0x18 * i, a0, a1, t));
    }
    port_frame_leave(ctx, 0x70);
}
void port_Nj_InterpAngle3(CPUState* ctx) { interp_angle3(ctx, false); }
void port_Nj_InterpAngle3S16(CPUState* ctx) { interp_angle3(ctx, true); }

/* (original: 0x803851F4) a rotation key list (stride 0x14: frame, then 4 floats): NJ_FN_KEY_PAIR32,
 * then NJ_FN_QUAT_INTERP(k0 + 4, k1 + 4, dst, f1 t) */
void port_Nj_InterpQuat(CPUState* ctx) {
    u32 k0, k1, dst; f64 t;
    interp_keys(ctx, 0x20, NJ_FN_KEY_PAIR32, KEY_STRIDE_QUAT, &k0, &k1, &t, &dst);
    const u32 r31 = ctx->gpr[31];
    ctx->gpr[31] = dst;
    set_f(ctx, 1, t);
    guest_call(ctx, NJ_FN_QUAT_INTERP, k0 + KEY_VALUE, k1 + KEY_VALUE, dst);
    ctx->gpr[31] = r31;
    port_frame_leave(ctx, 0x20);
}

/* (originals: 0x8038501C vector, 0x8038510C rotation, 0x80385094 integer angle, 0x80385184 quaternion) (dst):
 * the context's current element: if its key list is not empty, the interpolator (the context's
 * function at `fn_off`, or NJ_FN_INTERP_QUAT) runs on it (keys, count, dst, f1 = the frame) and 1
 * is returned; either way the element index moves on (an empty list returns 0) */
static void cmotion_element(CPUState* ctx, u32 fn_off) {
    const u32 dst = ctx->gpr[3];
    port_frame_enter(ctx, 0x10);
    const u32 c = cmo(ctx), idx = read_u32(ctx, c + CMO_ELEMENT), keys = read_u32(ctx, read_u32(ctx, c + CMO_LIST_PTRS) + (idx << 2));
    ctx->gpr[5] = dst; ctx->gpr[6] = c; ctx->gpr[0] = idx << 2;
    if (keys) {
        const u32 count = read_u32(ctx, read_u32(ctx, c + CMO_LIST_COUNTS) + (idx << 2));
        set_f(ctx, 1, lfs_at(ctx, c + CMO_FRAME));
        guest_call(ctx, fn_off ? read_u32(ctx, c + fn_off) : NJ_FN_INTERP_QUAT, keys, count, dst);
        const u32 c2 = cmo(ctx);
        ctx->gpr[4] = c2;
        ctx->gpr[0] = read_u32(ctx, c2 + CMO_ELEMENT) + 1;
        write_u32(ctx, c2 + CMO_ELEMENT, ctx->gpr[0]);
        ctx->gpr[3] = 1;
    } else {
        ctx->gpr[4] = idx;
        ctx->gpr[0] = idx + 1;
        write_u32(ctx, c + CMO_ELEMENT, ctx->gpr[0]);
        ctx->gpr[3] = 0;
    }
    port_frame_leave(ctx, 0x10);
}
void port_Nj_CMotion_Vec(CPUState* ctx) { cmotion_element(ctx, CMO_FN_VEC); }
void port_Nj_CMotion_Rot(CPUState* ctx) { cmotion_element(ctx, CMO_FN_ROT); }
void port_Nj_CMotion_Angle(CPUState* ctx) { cmotion_element(ctx, CMO_FN_ANGLE); }
void port_Nj_CMotion_Quat(CPUState* ctx) { cmotion_element(ctx, 0); }

/* njCameraMotion(camera, motion, out[4], f1 frame) (original: 0x80384DA8): context 0, begin the
 * motion, then by the motion's type bits: position (1), (2, 4 skip an element), direction (0x40:
 * relative to the position, 8: absolute), (0x10, 0x20 skip), roll (0x80), angle (0x100). Each
 * output whose element is missing (or not in the type) is the camera's own value: out[0] = position
 * (+0), out[1] = direction (+0xC; 0x40: the interpolated target minus the position), out[2] = roll
 * (+0x18, only with bit 0x80), out[3] = angle (+0x1C). */
static void copy3(CPUState* ctx, u32 src, u32 dst) {
    for (u32 i = 0; i < 3; i++) { set_f(ctx, 0, lfs_at(ctx, src + 4 * i)); stfs_at(ctx, dst + 4 * i, ctx->fpr[0]); }
}
/* stack slots of the camera-motion / motion / quaternion / light functions below (saved registers
 * and the conversion words; NxxxFORM = Motion_NodeTransform) */
enum {
    CAMMOT_STK_SAVE_F31 = 0x20, CAMMOT_STK_SAVE_GPRS = 0x20,   /* f31 and the end of the saved r26..r31 */
    SPLINE_STK_DIVISORS = 8, SPLINE_STK_DIV_B = 0xC, SPLINE_STK_CONV_D = 0x10, SPLINE_STK_CONV_F0 = 0x18,
    SPLINE_STK_SAVE_R29 = 0x24, SPLINE_STK_SAVE_R30 = 0x28, SPLINE_STK_SAVE_R31 = 0x2C, SPLINE_STK_SAVE_F31 = 0x30,
    MSETUP_STK_SAVE_R31 = 0x14, MSETUP_STK_SAVE_F31 = 0x18,
    MBLEND_STK_SAVE_R31 = 0xC, MBLEND_STK_SAVE_F31 = 0x10,
    NXFORM_STK_SAVE_GPRS = 0x20,
    NXBLEND_STK_SAVE_GPRS = 0x90, NXBLEND_STK_SAVE_F30 = 0x90, NXBLEND_STK_SAVE_F31 = 0xA0,
    EULER_STK_SAVE_R30 = 8, EULER_STK_SAVE_R31 = 0xC,
    RQ_STK_XYZ = 8, RQ_STK_W = 0x14, RQ_STK_MTX = 0x18,
    ROT3_STK_SAVE_R29 = 0x14, ROT3_STK_SAVE_R30 = 0x18, ROT3_STK_SAVE_R31 = 0x1C,
    LIGHTPOS_STK_SAVE_R31 = 0x14, LIGHTPOS_STK_SAVE_F29 = 0x18
};
static void skip_element(CPUState* ctx) {
    const u32 c = cmo(ctx);
    ctx->gpr[4] = c; ctx->gpr[3] = read_u32(ctx, c + CMO_ELEMENT); ctx->gpr[0] = ctx->gpr[3] + 1;
    write_u32(ctx, c + CMO_ELEMENT, ctx->gpr[0]);
}
void port_Nj_CameraMotion(CPUState* ctx) {
    const u32 cam = ctx->gpr[3], motion = ctx->gpr[4], out = ctx->gpr[5];
    const f64 frame = ctx->fpr[1];
    const u32 f = port_frame_enter(ctx, 0x30);
    port_save_fpr(ctx, f + CAMMOT_STK_SAVE_F31, 31);
    save_gprs(ctx, f + CAMMOT_STK_SAVE_GPRS, 26);
    const u32 pos = read_u32(ctx, out), dir = read_u32(ctx, out + 4), roll = read_u32(ctx, out + 8), ang = read_u32(ctx, out + 12);
    ctx->gpr[28] = cam; ctx->gpr[31] = motion; ctx->fpr[31] = frame;
    ctx->gpr[27] = pos; ctx->gpr[26] = dir; ctx->gpr[30] = roll; ctx->gpr[29] = ang;
    guest_call(ctx, NJ_FN_CMOTION_SELECT, 0);
    ctx->fpr[1] = frame;                                                /* fmr: ps0 only */
    guest_call(ctx, NJ_FN_CMOTION_BEGIN, motion);
    const u32 type = read_u32(ctx, cmo(ctx) + CMO_TYPE);
    ctx->gpr[31] = type;
    if (!(type & CM_POS) || guest_call(ctx, NJ_FN_CMOTION_VEC, pos) == 0) copy3(ctx, cam + NJCAM_POS, pos);
    if (type & CM_SKIP_2) skip_element(ctx);
    if (type & CM_SKIP_4) skip_element(ctx);
    if (type & CM_DIR_REL) {
        if (guest_call(ctx, NJ_FN_CMOTION_VEC, dir) != 0) {
            for (u32 i = 0; i < 3; i++) {
                set_f(ctx, 1, lfs_at(ctx, dir + 4 * i)); set_f(ctx, 0, lfs_at(ctx, pos + 4 * i));
                set_f(ctx, 0, (f64)(f32)(ctx->fpr[1] - ctx->fpr[0]));
                stfs_at(ctx, dir + 4 * i, ctx->fpr[0]);
            }
        } else copy3(ctx, cam + NJCAM_DIR, dir);
    } else if (!(type & CM_DIR_ABS) || guest_call(ctx, NJ_FN_CMOTION_VEC, dir) == 0) copy3(ctx, cam + NJCAM_DIR, dir);
    if (type & CM_SKIP_10) skip_element(ctx);
    if (type & CM_SKIP_20) skip_element(ctx);
    if ((type & CM_ROLL) && guest_call(ctx, NJ_FN_CMOTION_ANGLE, roll) == 0) {
        ctx->gpr[0] = read_u32(ctx, cam + NJCAM_ROLL); write_u32(ctx, roll, ctx->gpr[0]);
    }
    if (!(type & CM_ANGLE) || guest_call(ctx, NJ_FN_CMOTION_ANGLE, ang) == 0) {
        ctx->gpr[0] = read_u32(ctx, cam + NJCAM_ANGLE); write_u32(ctx, ang, ctx->gpr[0]);
    }
    restore_fpr(ctx, f + CAMMOT_STK_SAVE_F31, 31);
    restore_gprs(ctx, f + CAMMOT_STK_SAVE_GPRS, 26);
    port_frame_leave(ctx, 0x30);
}

/* (original: 0x80384FEC) (camera_and_motion[2], out, f1 frame): njCameraMotion(pair[0], pair[1], out) */
void port_Nj_CameraMotionPair(CPUState* ctx) {
    const u32 p = ctx->gpr[3], out = ctx->gpr[4];
    port_frame_enter(ctx, 0x10);
    ctx->gpr[6] = p;
    guest_call(ctx, NJ_FN_CAMERA_MOTION, read_u32(ctx, p), read_u32(ctx, p + 4), out);
    port_frame_leave(ctx, 0x10);
}

/* (original: 0x80385700) a vector key list (stride 0x10: frame u32, x, y, z) as a Catmull-Rom
 * spline through the keys before, at, after and two after the frame (the list wraps): t = (frame
 * - k0's frame) / (k1 - k0 frames) (/ 1 if k1 is not later), weights 0.5 (-t^3 + 2t^2 - t),
 * 1 + 1.5 t^3 - 2.5 t^2, 0.5 t + (-1.5 t^3 + 2 t^2), 0.5 (t^3 - t^2); singles throughout */
static u32 divwu(u32 a, u32 b) { return b ? a / b : 0; }               /* the recompiled divwu */
void port_Nj_InterpSpline(CPUState* ctx) {
    const u32 keys = ctx->gpr[3], count = ctx->gpr[4], dst = ctx->gpr[5];
    const f64 frame = ctx->fpr[1];
    const u32 f = port_frame_enter(ctx, 0x40);
    port_save_fpr(ctx, f + SPLINE_STK_SAVE_F31, 31);
    write_u32(ctx, f + SPLINE_STK_SAVE_R31, ctx->gpr[31]); write_u32(ctx, f + SPLINE_STK_SAVE_R30, ctx->gpr[30]); write_u32(ctx, f + SPLINE_STK_SAVE_R29, ctx->gpr[29]);
    const u32 s29 = ctx->gpr[29], s30 = ctx->gpr[30], s31 = ctx->gpr[31];
    ctx->gpr[29] = keys; ctx->gpr[30] = count; ctx->gpr[31] = dst; ctx->fpr[31] = frame;
    write_u32(ctx, f + SPLINE_STK_DIVISORS, read_u32(ctx, GUEST_R2 - K_ONE_DIVISORS));                  /* {1.0, 1.0}: the divisors */
    write_u32(ctx, f + SPLINE_STK_DIV_B, read_u32(ctx, GUEST_R2 - (K_ONE_DIVISORS - 4)));
    guest_call(ctx, PSO3_cvt_fp2unsigned);
    const u32 i = guest_call(ctx, NJ_FN_KEY_SEARCH32, keys, KEY_STRIDE_VEC3, count, ctx->gpr[3]);
    const u32 kp = keys + ((i + count - 1) - divwu(i + count - 1, count) * count) * KEY_STRIDE_VEC3;
    const u32 k0 = keys + i * KEY_STRIDE_VEC3;
    const u32 k1 = keys + ((i + 1) - divwu(i + 1, count) * count) * KEY_STRIDE_VEC3;
    const u32 k2 = keys + ((i + 2) - divwu(i + 2, count) * count) * KEY_STRIDE_VEC3;
    const u32 f0 = read_u32(ctx, k0), d = read_u32(ctx, k1) - f0;
    ctx->fpr[1] = lfd_at(ctx, GUEST_R2 - K_MAGIC_U32_SPLINE);
    set_f(ctx, 0, int_single_at(ctx, f + SPLINE_STK_CONV_D, d, false));
    stfs_at(ctx, f + SPLINE_STK_DIV_B, ctx->fpr[0]);
    set_f(ctx, 0, int_single_at(ctx, f + SPLINE_STK_CONV_F0, f0, false));
    set_f(ctx, 1, (f64)(f32)(frame - ctx->fpr[0]));
    ctx->gpr[0] = ((0u - d) & ~d) >> 31 << 2;                           /* 4 if d > 0 (signed) */
    set_f(ctx, 0, lfs_at(ctx, f + SPLINE_STK_DIVISORS + ctx->gpr[0]));
    const f64 t = fdivs(ctx->fpr[1], ctx->fpr[0]);
    const f64 t2 = fmuls(t, t), t3 = fmuls(t2, t);
    const f64 half = lfs_at(ctx, GUEST_R2 - K_HALF_SPLINE);                   /* 0.5 */
    const f64 t2x2 = fmuls(lfs_at(ctx, GUEST_R2 - K_TWO_SPLINE), t2);        /* 2 t^2 */
    const f64 wp = fmuls(half, (f64)(f32)((f64)(f32)(-t3 + t2x2) - t));
    const f64 w0 = (f64)(f32)(lfs_at(ctx, GUEST_R2 - K_SPLINE_ONE) +
                              (f64)(f32)(fmuls(lfs_at(ctx, GUEST_R2 - K_SPLINE_1_5), t3) - fmuls(lfs_at(ctx, GUEST_R2 - K_SPLINE_2_5), t2)));
    const f64 w1 = (f64)(f32)(fmuls(half, t) + (f64)(f32)(fmuls(lfs_at(ctx, GUEST_R2 - K_SPLINE_NEG_1_5), t3) + t2x2));
    const f64 w2 = fmuls(half, (f64)(f32)(t3 - t2));
    for (u32 c = KEY_VALUE; c <= KEY_VALUE + 8; c += 4) {
        const f64 a = fmuls(w2, lfs_at(ctx, k2 + c)), b = fmuls(w1, lfs_at(ctx, k1 + c));
        const f64 p = fmuls(wp, lfs_at(ctx, kp + c)), q = fmuls(w0, lfs_at(ctx, k0 + c));
        const f64 sum = (f64)(f32)(a + (f64)(f32)(b + (f64)(f32)(p + q)));
        stfs_at(ctx, dst + c - KEY_VALUE, sum);
        if (c == KEY_VALUE + 8) {                                     /* the registers the last component leaves */
            set_f(ctx, 4, a); set_f(ctx, 3, b); set_f(ctx, 2, p); set_f(ctx, 0, sum);
        } else set_f(ctx, 5, a);
    }
    set_f(ctx, 1, w0); set_f(ctx, 6, w1); set_f(ctx, 7, w2); set_f(ctx, 8, t3);
    ctx->gpr[3] = f + 8; ctx->gpr[4] = f0;
    ctx->gpr[5] = kp; ctx->gpr[6] = k0; ctx->gpr[7] = k1; ctx->gpr[8] = k2;
    restore_fpr(ctx, f + SPLINE_STK_SAVE_F31, 31);
    ctx->gpr[29] = s29; ctx->gpr[30] = s30; ctx->gpr[31] = s31;
    port_frame_leave(ctx, 0x40);
}

/* (originals: 0x80386448 and 0x80386450) an element handler for a missing element: returns 0
 * (the element index does not move) */
void port_Nj_CMotion_None(CPUState* ctx) { ctx->gpr[3] = 0; }

/* (original: 0x80386028) (motion, f1 frame): NJ_FN_CMOTION_BEGIN, then the node element handlers
 * by the motion's type: +0x30 position (bit 1: vector, else none), +0x34 / +0x3C rotation (bit 2:
 * angles; bit 0x2000: a quaternion in +0x3C; else none), +0x38 scale (bit 4: vector, else none) */
void port_Nj_Motion_Begin(CPUState* ctx) {
    port_frame_enter(ctx, 0x10);
    guest_call(ctx, NJ_FN_CMOTION_BEGIN, ctx->gpr[3]);
    const u32 c = cmo(ctx), type = read_u32(ctx, c + CMO_TYPE);
    ctx->gpr[4] = c; ctx->gpr[5] = type; ctx->gpr[3] = 0x80380000u;
    write_u32(ctx, c + CMO_FN_NODE_POS, (type & MOT_POS) ? NJ_FN_CMOTION_VEC : NJ_FN_CMOTION_NONE);
    if (type & MOT_ANGLES) {
        write_u32(ctx, c + CMO_FN_NODE_ANGLES, NJ_FN_CMOTION_ROT); write_u32(ctx, c + CMO_FN_NODE_QUAT, 0);
    } else if (type & MOT_QUAT) {
        write_u32(ctx, c + CMO_FN_NODE_ANGLES, 0); write_u32(ctx, c + CMO_FN_NODE_QUAT, NJ_FN_CMOTION_QUAT);
    } else {
        write_u32(ctx, c + CMO_FN_NODE_ANGLES, NJ_FN_CMOTION_NONE2); write_u32(ctx, c + CMO_FN_NODE_QUAT, 0);
    }
    ctx->gpr[0] = (type & MOT_SCALE) ? NJ_FN_CMOTION_VEC : NJ_FN_CMOTION_NONE;
    write_u32(ctx, c + CMO_FN_NODE_SCALE, ctx->gpr[0]);
    ctx->gpr[3] = c;
    port_frame_leave(ctx, 0x10);
}

/* (original: 0x80385FE0) (motion, f1 frame): context 0, then NJ_FN_MOTION_BEGIN */
void port_Nj_Motion_Setup(CPUState* ctx) {
    const u32 motion = ctx->gpr[3];
    const f64 frame = ctx->fpr[1];
    const u32 f = port_frame_enter(ctx, 0x20);
    stfd_at(ctx, f + MSETUP_STK_SAVE_F31, ctx->fpr[31]);
    write_u32(ctx, f + MSETUP_STK_SAVE_R31, ctx->gpr[31]);
    const u32 r31 = ctx->gpr[31];
    const f64 f31 = ctx->fpr[31];
    ctx->gpr[31] = motion; ctx->fpr[31] = frame;
    guest_call(ctx, NJ_FN_CMOTION_SELECT, 0);
    ctx->fpr[1] = frame;
    guest_call(ctx, NJ_FN_MOTION_BEGIN, motion);
    ctx->fpr[31] = f31; ctx->gpr[31] = r31;                             /* lfd: ps0 only */
    port_frame_leave(ctx, 0x20);
}

/* (original: 0x80385914) (blend { motion a, motion b, frame a, frame b }, f1 weight of b): context
 * 1 = b at frame b, context 0 = a at frame a; NJ_MOTION_BLEND = the weight */
void port_Nj_Motion_SetupBlend(CPUState* ctx) {
    const u32 m = ctx->gpr[3];
    const f64 w = ctx->fpr[1];
    const u32 f = port_frame_enter(ctx, 0x20);
    port_save_fpr(ctx, f + MBLEND_STK_SAVE_F31, 31);
    write_u32(ctx, f + MBLEND_STK_SAVE_R31, ctx->gpr[31]);
    const u32 r31 = ctx->gpr[31];
    ctx->gpr[31] = m; ctx->fpr[31] = w;
    guest_call(ctx, NJ_FN_CMOTION_SELECT, 1);
    set_f(ctx, 1, lfs_at(ctx, m + 0xC));
    guest_call(ctx, NJ_FN_MOTION_BEGIN, read_u32(ctx, m + 4));
    guest_call(ctx, NJ_FN_CMOTION_SELECT, 0);
    set_f(ctx, 1, lfs_at(ctx, m + 8));
    guest_call(ctx, NJ_FN_MOTION_BEGIN, read_u32(ctx, m));
    stfs_at(ctx, NJ_MOTION_BLEND, w);
    restore_fpr(ctx, f + MBLEND_STK_SAVE_F31, 31);
    ctx->gpr[31] = r31;
    port_frame_leave(ctx, 0x20);
}

/* (original: 0x803861A8) (node, pos, angles, scale, quat) -> the rotation kind (0 = angles XYZ,
 * 1 = angles ZXY - node flag 0x20, 2 = quaternion): one node's transform from the current context.
 * Node flag 0x40 = not animated: everything from the node. Otherwise the context's element handlers
 * (+0x30 position, +0x34 angles or +0x3C quaternion, +0x38 scale) fill what they have, the node
 * the rest, and the context moves to the next node. The node: +0 flags, +8 position, +0x14 angles
 * (or quaternion x, y, z with w at +0x34 - flag 0x400), +0x20 scale. */
static u32 node_rotation_default(CPUState* ctx, u32 node, u32 ang, u32 quat) {
    if (read_u32(ctx, node + NODE_FLAGS) & NODE_FLAG_QUAT) {
        static const u32 src[4] = {NODE_QUAT_W, NODE_ANGLES, NODE_ANGLES + 4, NODE_ANGLES + 8};
        for (u32 i = 0; i < 4; i++) { set_f(ctx, 0, lfs_at(ctx, node + src[i])); stfs_at(ctx, quat + 4 * i, ctx->fpr[0]); }
        return 2;
    }
    for (u32 i = 0; i < 3; i++) { ctx->gpr[0] = read_u32(ctx, node + NODE_ANGLES + 4 * i); write_u32(ctx, ang + 4 * i, ctx->gpr[0]); }
    ctx->gpr[0] = read_u32(ctx, node + NODE_FLAGS) & NODE_FLAG_ZXY;
    return ctx->gpr[0] ? 1 : 0;
}
void port_Nj_Motion_NodeTransform(CPUState* ctx) {
    const u32 node = ctx->gpr[3], pos = ctx->gpr[4], ang = ctx->gpr[5], scale = ctx->gpr[6], quat = ctx->gpr[7];
    const u32 f = port_frame_enter(ctx, 0x20);
    save_gprs(ctx, f + NXFORM_STK_SAVE_GPRS, 27);
    ctx->gpr[29] = node; ctx->gpr[27] = pos; ctx->gpr[30] = ang; ctx->gpr[31] = scale; ctx->gpr[28] = quat;
    u32 kind;
    if (!(read_u32(ctx, node + NODE_FLAGS) & NODE_FLAG_STATIC)) {
        if (guest_call(ctx, read_u32(ctx, cmo(ctx) + CMO_FN_NODE_POS), pos) == 0) copy3(ctx, node + NODE_POS, pos);
        const u32 c = cmo(ctx), fn_ang = read_u32(ctx, c + CMO_FN_NODE_ANGLES);
        ctx->gpr[4] = c;
        if (fn_ang) {
            if (guest_call(ctx, fn_ang, ang) != 0) {
                ctx->gpr[0] = read_u32(ctx, node + NODE_FLAGS) & NODE_FLAG_ZXY;
                kind = ctx->gpr[0] ? 1 : 0;
            } else kind = node_rotation_default(ctx, node, ang, quat);
        } else {
            if (guest_call(ctx, read_u32(ctx, c + CMO_FN_NODE_QUAT), quat) != 0) kind = 2;
            else kind = node_rotation_default(ctx, node, ang, quat);
        }
        ctx->gpr[30] = kind;
        if (guest_call(ctx, read_u32(ctx, cmo(ctx) + CMO_FN_NODE_SCALE), scale) == 0) copy3(ctx, node + NODE_SCALE, scale);
        guest_call(ctx, NJ_FN_CMOTION_NEXT);
    } else {
        copy3(ctx, node + NODE_POS, pos);
        copy3(ctx, node + NODE_SCALE, scale);
        kind = node_rotation_default(ctx, node, ang, quat);
    }
    restore_gprs(ctx, f + NXFORM_STK_SAVE_GPRS, 27);
    ctx->gpr[3] = kind;
    port_frame_leave(ctx, 0x20);
}

/* (original: 0x8038597C) (node, pos, angles (unused), scale, quat) -> 2: the node in context 1 and
 * context 0 (NJ_FN_MOTION_NODE_TRANSFORM), each rotation as a quaternion (angles converted by
 * NJ_FN_EULER_TO_QUAT_XYZ / _ZXY), blended by NJ_MOTION_BLEND = w: pos / scale = a (1 - w) + b w,
 * quat = NJ_FN_QUAT_INTERP(a, b, w) */
void port_Nj_Motion_NodeTransformBlend(CPUState* ctx) {
    const u32 node = ctx->gpr[3], pos = ctx->gpr[4], scale = ctx->gpr[6], quat = ctx->gpr[7];
    const u32 f = port_frame_enter(ctx, 0xB0);
    port_save_fpr(ctx, f + NXBLEND_STK_SAVE_F31, 31); port_save_fpr(ctx, f + NXBLEND_STK_SAVE_F30, 30);
    save_gprs(ctx, f + NXBLEND_STK_SAVE_GPRS, 27);
    const f64 w = lfs_at(ctx, NJ_MOTION_BLEND);
    const f64 wa = (f64)(f32)(lfs_at(ctx, GUEST_R2 - K_ONE_BLEND) - w);      /* 1 - w */
    set_f(ctx, 1, w); set_f(ctx, 0, lfs_at(ctx, GUEST_R2 - K_ONE_BLEND));
    ctx->fpr[30] = w; set_f(ctx, 31, wa);
    ctx->gpr[27] = node; ctx->gpr[28] = pos; ctx->gpr[29] = scale; ctx->gpr[30] = quat;
    guest_call(ctx, NJ_FN_CMOTION_SELECT, 1);
    const u32 kind_b = guest_call(ctx, NJ_FN_MOTION_NODE_TRANSFORM, node, f + BLEND_STK_POS_B, f + BLEND_STK_ANG_B, f + BLEND_STK_SCALE_B, f + BLEND_STK_QUAT_B);
    ctx->gpr[31] = kind_b;
    guest_call(ctx, NJ_FN_CMOTION_SELECT, 0);
    const u32 kind_a = guest_call(ctx, NJ_FN_MOTION_NODE_TRANSFORM, node, f + BLEND_STK_POS_A, f + BLEND_STK_ANG_A, f + BLEND_STK_SCALE_A, f + BLEND_STK_QUAT_A);
    if (kind_a != 2) guest_call(ctx, kind_a == 0 ? NJ_FN_EULER_TO_QUAT_XYZ : NJ_FN_EULER_TO_QUAT_ZXY, f + BLEND_STK_ANG_A, f + BLEND_STK_QUAT_A);
    if (kind_b != 2) guest_call(ctx, kind_b == 0 ? NJ_FN_EULER_TO_QUAT_XYZ : NJ_FN_EULER_TO_QUAT_ZXY, f + BLEND_STK_ANG_B, f + BLEND_STK_QUAT_B);
    /* position and scale: a (1 - w) + b w, per component */
    static const u32 a_at[6] = {BLEND_STK_POS_A, BLEND_STK_POS_A + 4, BLEND_STK_POS_A + 8, BLEND_STK_SCALE_A, BLEND_STK_SCALE_A + 4, BLEND_STK_SCALE_A + 8},
                     b_at[6] = {BLEND_STK_POS_B, BLEND_STK_POS_B + 4, BLEND_STK_POS_B + 8, BLEND_STK_SCALE_B, BLEND_STK_SCALE_B + 4, BLEND_STK_SCALE_B + 8};
    for (u32 i = 0; i < 6; i++) {
        set_f(ctx, 1, fmuls(lfs_at(ctx, f + a_at[i]), wa));
        set_f(ctx, 0, fmuls(lfs_at(ctx, f + b_at[i]), w));
        set_f(ctx, 0, (f64)(f32)(ctx->fpr[1] + ctx->fpr[0]));
        stfs_at(ctx, (i < 3 ? pos : scale) + 4 * (i % 3), ctx->fpr[0]);
    }
    ctx->fpr[1] = w;                                                    /* fmr: ps0 only */
    guest_call(ctx, NJ_FN_QUAT_INTERP, f + BLEND_STK_QUAT_A, f + BLEND_STK_QUAT_B, quat);
    restore_fpr(ctx, f + NXBLEND_STK_SAVE_F31, 31); restore_fpr(ctx, f + NXBLEND_STK_SAVE_F30, 30);
    restore_gprs(ctx, f + NXBLEND_STK_SAVE_GPRS, 27);
    ctx->gpr[3] = 2;
    port_frame_leave(ctx, 0xB0);
}

/* (originals: 0x8038611C single motion, 0x80385B2C blended) (node): the current matrix x the node's
 * transform - Nj_Translate(pos), then the rotation (Nj_RotateXYZ(angles, 0 / 1) or
 * NJ_FN_ROTATE_QUAT_V(quat)), then Nj_ScaleV(scale) */
static void node_apply(CPUState* ctx, u32 transform_fn) {
    const u32 f = port_frame_enter(ctx, 0x50);
    write_u32(ctx, f + NODE_STK_R31, ctx->gpr[31]);
    const u32 r31 = ctx->gpr[31];
    const s32 kind = (s32)guest_call(ctx, transform_fn, ctx->gpr[3], f + NODE_STK_POS, f + NODE_STK_ANGLES, f + NODE_STK_SCALE, f + NODE_STK_QUAT);
    ctx->gpr[31] = (u32)kind;
    guest_call(ctx, PSO3_Nj_Translate, f + NODE_STK_POS);
    if (kind == 0 || kind == 1) guest_call(ctx, PSO3_Nj_RotateXYZ, f + NODE_STK_ANGLES, (u32)kind);
    else guest_call(ctx, NJ_FN_ROTATE_QUAT_V, f + NODE_STK_QUAT);
    guest_call(ctx, PSO3_Nj_ScaleV, f + NODE_STK_SCALE);
    ctx->gpr[31] = r31;
    port_frame_leave(ctx, 0x50);
}
void port_Nj_Motion_Node(CPUState* ctx) { node_apply(ctx, NJ_FN_MOTION_NODE_TRANSFORM); }
void port_Nj_Motion_NodeBlend(CPUState* ctx) { node_apply(ctx, NJ_FN_MOTION_NODE_TRANSFORM_BLEND); }

/* ---- Ninja's quaternions and the remaining matrix helpers (0x8038701C-0x80388014, unnamed in
 * Ghidra; names FLAGGED: inferred). A Ninja quaternion is { w, x, y, z }. ---- */

/* (original: 0x80387490) (a, b, dst, f1 t): dst = normalize((1 - t) a + t b), with b negated when
 * a.b <= 0 (the shorter way). The length is the hardware estimate frsqrte refined by three Newton
 * steps in double (y = 0.5y (3 - d y^2)), times d, rounded to single through the stack; a length
 * squared <= 0 (or NaN) is used as it is. Singles throughout otherwise. */
void port_Nj_QuatLerp(CPUState* ctx) {
    const u32 a = ctx->gpr[3], b = ctx->gpr[4], dst = ctx->gpr[5], f = ctx->gpr[1] - 0x10;
    const f64 t = ctx->fpr[1];
    write_u32(ctx, f, ctx->gpr[1]);                                         /* stwu: the back chain */
    f64 qa[4], qb[4], q[4];
    for (u32 i = 0; i < 4; i++) { qa[i] = lfs_at(ctx, a + 4 * i); qb[i] = lfs_at(ctx, b + 4 * i); }
    const f64 s = (f64)(f32)(lfs_at(ctx, GUEST_R2 - K_QUAT_ONE) - t);       /* 1 - t */
    const f64 dot = (f64)(f32)(fmuls(qa[3], qb[3]) +
                               (f64)(f32)(fmuls(qa[2], qb[2]) + (f64)(f32)(fmuls(qa[0], qb[0]) + fmuls(qa[1], qb[1]))));
    const bool same = dot > lfs_at(ctx, GUEST_R2 - K_QUAT_ZERO);             /* > 0 */
    for (u32 i = 0; i < 4; i++) {
        const f64 x = fmuls(qa[i], s), y = fmuls(qb[i], t);
        q[i] = (f64)(f32)(same ? x + y : x - y);
    }
    f64 len = (f64)(f32)(fmuls(q[3], q[3]) +
                         (f64)(f32)(fmuls(q[2], q[2]) + (f64)(f32)(fmuls(q[0], q[0]) + fmuls(q[1], q[1]))));
    if (len > lfs_at(ctx, GUEST_R2 - K_QUAT_ZERO)) {
        f64 y = 0.0, r;
        if (ppc_frsqrte(ctx, len, &r)) y = r;
        const f64 half = lfd_at(ctx, GUEST_R2 - K_QUAT_HALF), three = lfd_at(ctx, GUEST_R2 - K_QUAT_THREE);
        for (int k = 0; k < 3; k++) y = half * y * (three - len * (y * y));
        stfs_at(ctx, f + QLERP_STK_LEN, (f64)(f32)(len * y));
        len = lfs_at(ctx, f + QLERP_STK_LEN);
    }
    const f64 inv = fdivs(lfs_at(ctx, GUEST_R2 - K_QUAT_ONE), len);
    for (u32 i = 0; i < 4; i++) {
        set_f(ctx, 0, fmuls(q[i], inv));
        stfs_at(ctx, dst + 4 * i, ctx->fpr[0]);
    }
    set_f(ctx, 1, q[3]); set_f(ctx, 2, q[1]); set_f(ctx, 3, q[2]); set_f(ctx, 4, inv); set_f(ctx, 8, len);
}

/* (originals: 0x80387A18 order XYZ, 0x80387B60 order ZXY) (angles s32[3], quat): the quaternion of
 * three Ninja angles - the sines / cosines of the half angles (arithmetic shift), products rounded
 * to single at each step as the original groups them */
static void euler_to_quat(CPUState* ctx, bool zxy) {
    const u32 v = ctx->gpr[3], q = ctx->gpr[4];
    const u32 f = port_frame_enter(ctx, 0x60);
    for (u32 r = 31, at = 0x50; r >= 27; r--, at -= 0x10) port_save_fpr(ctx, f + at, r);
    write_u32(ctx, f + EULER_STK_SAVE_R31, ctx->gpr[31]); write_u32(ctx, f + EULER_STK_SAVE_R30, ctx->gpr[30]);
    f64 sc[6];                                                          /* s0 c0 s1 c1 s2 c2 */
    for (u32 i = 0; i < 6; i++) {
        ctx->gpr[0] = read_u32(ctx, v + 4 * (i / 2));
        guest_call(ctx, (i & 1) ? PSO3_Nj_Cos : PSO3_Nj_Sin, (u32)((s32)ctx->gpr[0] >> 1));
        sc[i] = ctx->fpr[1];
    }
    const f64 s0 = sc[0], c0 = sc[1], s1 = sc[2], c1 = sc[3], s2 = sc[4], c2 = sc[5];
    f64 w[4];
    w[0] = (f64)(f32)(fmuls(c2, fmuls(c0, c1)) + fmuls(s2, fmuls(s0, s1)));
    if (!zxy) {
        w[1] = (f64)(f32)(fmuls(s2, fmuls(-c0, s1)) + fmuls(c2, fmuls(s0, c1)));
        w[2] = (f64)(f32)(fmuls(s0, fmuls(c1, s2)) + fmuls(c0, fmuls(s1, c2)));
    } else {
        w[1] = (f64)(f32)(fmuls(s2, fmuls(c0, s1)) + fmuls(c2, fmuls(s0, c1)));
        w[2] = (f64)(f32)(fmuls(s0, fmuls(-c1, s2)) + fmuls(c0, fmuls(s1, c2)));
    }
    const f64 last = fmuls(s1, fmuls(-c2, s0));
    w[3] = (f64)(f32)(last + fmuls(c1, fmuls(s2, c0)));
    for (u32 i = 0; i < 4; i++) stfs_at(ctx, q + 4 * i, w[i]);
    set_f(ctx, 0, w[3]); set_f(ctx, 1, last);
    for (u32 r = 31, at = 0x50; r >= 27; r--, at -= 0x10) restore_fpr(ctx, f + at, r);
    port_frame_leave(ctx, 0x60);
}
void port_Nj_EulerToQuatXYZ(CPUState* ctx) { euler_to_quat(ctx, false); }
void port_Nj_EulerToQuatZXY(CPUState* ctx) { euler_to_quat(ctx, true); }

/* (originals: 0x80387F6C (quat), 0x80387FC4 (xyz, f1 w)) current = current x MTXQuat({x, y, z, w}) */
static void rotate_quat(CPUState* ctx, u32 xyz, bool w_in_f1) {
    const u32 f = port_frame_enter(ctx, 0x50);
    if (w_in_f1) stfs_at(ctx, f + RQ_STK_W, ctx->fpr[1]);
    else { set_f(ctx, 0, lfs_at(ctx, xyz - 4)); stfs_at(ctx, f + RQ_STK_W, ctx->fpr[0]); }
    for (u32 i = 0; i < 3; i++) { set_f(ctx, 0, lfs_at(ctx, xyz + 4 * i)); stfs_at(ctx, f + RQ_STK_XYZ + 4 * i, ctx->fpr[0]); }
    guest_call(ctx, PSO3_MTXQuat, f + RQ_STK_MTX, f + RQ_STK_XYZ);
    const u32 m = read_u32(ctx, NJ_CURRENT);
    guest_call(ctx, PSO3_MTXConcat, m, f + RQ_STK_MTX, m);
    port_frame_leave(ctx, 0x50);
}
/* PSO3_MTXQuat(m, q) (original: 0x8031F188, the Dolphin SDK's PSMTXQuat, hand-written paired
 * singles): m = the rotation of quaternion q = {x, y, z, w}, translation 0. With s = 2 / |q|^2 (the
 * reciprocal is fres refined by one Newton step, r (2 - n r), then doubled):
 *   row 0: 1 - (y^2 + z^2) s,  (xy - zw) s,        (xz + yw) s
 *   row 1: (xy + zw) s,        1 - (x^2 + z^2) s,  (yz - xw) s
 *   row 2: (xz - yw) s,        (yz + xw) s,        1 - (x^2 + y^2) s
 * Written lane by lane as the original pairs them (each paired-single multiply / add rounded to
 * single, FLOAT RULES above; ps_madd / ps_nmsub = multiply, round, add / subtract, round), stores in
 * its order, and its volatile registers f0-f11 left as it leaves them (both halves). Animated props
 * with quaternion motions and every blended motion (Nj_Motion_NodeTransformBlend) rotate through
 * this, via NJ_FN_ROTATE_QUAT_V / NJ_FN_ROTATE_QUAT. */
typedef struct { f32 p0, p1; } ps_pair;
static ps_pair pp(f32 a, f32 b) { ps_pair r = { a, b }; return r; }
static f32 madd(f32 a, f32 c, f32 b) { return ps(ps(a * c) + b); }          /* a*c + b */
static f32 nmsub(f32 a, f32 c, f32 b) { return -ps(ps(a * c) - b); }        /* -(a*c - b) */
static void set_pair(CPUState* ctx, u32 r, ps_pair v) { ctx->fpr[r] = (f64)v.p0; ctx->ps1[r] = (f64)v.p1; }
void port_MTXQuat(CPUState* ctx) {
    if (!gqr0_is_float(ctx, PSO3_MTXQuat)) return;
    const u32 m = ctx->gpr[3], q = ctx->gpr[4];
    const f32 one = (f32)lfs_at(ctx, GUEST_R2 - K_MTXQUAT_ONE);                    /* 1.0 */
    const ps_pair f1 = pp(one, one);
    const ps_pair f4 = pp(ps_load(ctx, q), ps_load(ctx, q + 4));             /* x, y */
    ps_pair f5 = pp(ps_load(ctx, q + 8), ps_load(ctx, q + 12));              /* z, w */
    const f32 zero = ps(one - one), two = ps(one + one);                     /* fsubs / fadds: both halves */
    const ps_pair f0 = pp(zero, zero), f2 = pp(two, two);
    ps_pair f6 = pp(ps(f4.p0 * f4.p0), ps(f4.p1 * f4.p1));                   /* ps_mul */
    ps_pair f9 = pp(f4.p1, f4.p0);                                           /* ps_merge10 */
    ps_pair f8 = pp(madd(f5.p0, f5.p0, f6.p0), madd(f5.p1, f5.p1, f6.p1));   /* ps_madd */
    ps_pair f7 = pp(ps(f5.p0 * f5.p0), ps(f5.p1 * f5.p1));
    ps_pair f3 = pp(ps(f8.p0 + f8.p1), f8.p1);                               /* ps_sum0 */
    ps_pair f10 = pp(ps(f9.p0 * f5.p1), ps(f9.p1 * f5.p1));                  /* ps_muls1 */
    f64 est = 0.0;
    if (!ppc_fres(ctx, (f64)f3.p0, &est)) est = (f64)(1.0f / f3.p0);
    ps_pair f11 = pp((f32)est, (f32)est);                                    /* fres: both halves */
    f8 = pp(f8.p0, ps(f7.p0 + f6.p1));                                       /* ps_sum1 */
    f3 = pp(nmsub(f3.p0, f11.p0, f2.p0), nmsub(f3.p1, f11.p1, f2.p1));       /* 2 - n r */
    f7 = pp(ps(f5.p0 * f5.p1), ps(f5.p1 * f5.p1));                           /* ps_muls1 */
    f3 = pp(ps(f11.p0 * f3.p0), ps(f11.p1 * f3.p1));
    f6 = pp(ps(f6.p0 + f6.p1), f6.p1);                                       /* ps_sum0 */
    { const f32 s = (f32)((f64)f3.p0 * (f64)f2.p0); f3 = pp(s, s); }        /* fmuls: s = 2 / n */
    f11 = pp(madd(f4.p0, f9.p0, f7.p0), madd(f4.p1, f9.p1, f7.p1));         /* ps_madd */
    f7 = pp(ps(ps(f4.p0 * f9.p0) - f7.p0), ps(ps(f4.p1 * f9.p1) - f7.p1));  /* ps_msub */
    ps_store(ctx, m + MTX_R0C3, f0.p0);
    f6 = pp(nmsub(f6.p0, f3.p0, f1.p0), nmsub(f6.p1, f3.p1, f1.p1));
    f8 = pp(nmsub(f8.p0, f3.p0, f1.p0), nmsub(f8.p1, f3.p1, f1.p1));
    ps_store(ctx, m + MTX_R2C3, f0.p0);
    f11 = pp(ps(f11.p0 * f3.p0), ps(f11.p1 * f3.p1));
    f7 = pp(ps(f7.p0 * f3.p0), ps(f7.p1 * f3.p1));
    ps_store(ctx, m + MTX_R2C2, f6.p0);
    f9 = pp(madd(f4.p0, f5.p0, f10.p0), madd(f4.p1, f5.p0, f10.p1));        /* ps_madds0 */
    f5 = pp(f11.p0, f8.p0);                                                  /* ps_merge00 */
    f10 = pp(nmsub(f10.p0, f2.p0, f9.p0), nmsub(f10.p1, f2.p1, f9.p1));
    const ps_pair f4b = pp(f8.p1, f7.p0);                                    /* ps_merge10 */
    ps_store(ctx, m + MTX_R1C0, f5.p0); ps_store(ctx, m + MTX_R1C1, f5.p1);
    f9 = pp(ps(f9.p0 * f3.p0), ps(f9.p1 * f3.p1));
    f10 = pp(ps(f10.p0 * f3.p0), ps(f10.p1 * f3.p1));
    ps_store(ctx, m, f4b.p0); ps_store(ctx, m + MTX_R0C1, f4b.p1);
    ps_store(ctx, m + MTX_R0C2, f9.p0);
    f7 = pp(f10.p1, f0.p0);                                                  /* ps_merge10 */
    f11 = pp(f10.p0, f9.p1);                                                 /* ps_merge01 */
    ps_store(ctx, m + MTX_R1C2, f7.p0); ps_store(ctx, m + MTX_R1C3, f7.p1);
    ps_store(ctx, m + MTX_R2C0, f11.p0); ps_store(ctx, m + MTX_R2C1, f11.p1);
    set_pair(ctx, 0, f0); set_pair(ctx, 1, f1); set_pair(ctx, 2, f2); set_pair(ctx, 3, f3);
    set_pair(ctx, 4, f4b); set_pair(ctx, 5, f5); set_pair(ctx, 6, f6); set_pair(ctx, 7, f7);
    set_pair(ctx, 8, f8); set_pair(ctx, 9, f9); set_pair(ctx, 10, f10); set_pair(ctx, 11, f11);
}

void port_Nj_RotateQuatV(CPUState* ctx) { rotate_quat(ctx, ctx->gpr[3] + 4, false); }
void port_Nj_RotateQuat(CPUState* ctx) { rotate_quat(ctx, ctx->gpr[3], true); }

/* (original: 0x8038701C) (m or 0 = current, dst): dst = the floats at m +0x30 / +0x34 / +0x38 */
void port_Nj_GetTranslation(CPUState* ctx) {
    const u32 m = or_cur(ctx, ctx->gpr[3]);
    ctx->gpr[3] = m;
    for (u32 i = 0; i < 3; i++) { set_f(ctx, 0, lfs_at(ctx, m + 0x30 + 4 * i)); stfs_at(ctx, ctx->gpr[4] + 4 * i, ctx->fpr[0]); }
}

/* (original: 0x8038709C) (a, b, dst): dst = a x b (fused multiply-subtract, rounded once), f1 =
 * fres(frsqrte(|dst|^2)) - the length estimate (|dst|^2 summed with fused double multiply-adds) */
void port_Nj_Vec3_Cross(CPUState* ctx) {
    const u32 a = ctx->gpr[3], b = ctx->gpr[4], dst = ctx->gpr[5];
    set_f(ctx, 8, lfs_at(ctx, b + 4)); set_f(ctx, 6, lfs_at(ctx, a + 8));
    set_f(ctx, 0, fmuls(ctx->fpr[8], ctx->fpr[6]));
    set_f(ctx, 5, lfs_at(ctx, a + 4)); set_f(ctx, 9, lfs_at(ctx, b + 8));
    f64 r;
    if (ppc_fma(ctx, ctx->fpr[9], ctx->fpr[5], ctx->fpr[0], true, true, false, &r)) set_f(ctx, 0, r);
    set_f(ctx, 4, lfs_at(ctx, a));
    set_f(ctx, 1, fmuls(ctx->fpr[9], ctx->fpr[4]));
    set_f(ctx, 7, lfs_at(ctx, b));
    if (ppc_fma(ctx, ctx->fpr[7], ctx->fpr[6], ctx->fpr[1], true, true, false, &r)) set_f(ctx, 1, r);
    stfs_at(ctx, dst, ctx->fpr[0]);
    set_f(ctx, 2, fmuls(ctx->fpr[7], ctx->fpr[5]));
    stfs_at(ctx, dst + 4, ctx->fpr[1]);
    if (ppc_fma(ctx, ctx->fpr[8], ctx->fpr[4], ctx->fpr[2], true, true, false, &r)) set_f(ctx, 2, r);
    set_f(ctx, 10, fmuls(ctx->fpr[0], ctx->fpr[0]));
    stfs_at(ctx, dst + 8, ctx->fpr[2]);
    if (ppc_fma(ctx, ctx->fpr[1], ctx->fpr[1], ctx->fpr[10], false, false, false, &r)) ctx->fpr[10] = r;
    if (ppc_fma(ctx, ctx->fpr[2], ctx->fpr[2], ctx->fpr[10], false, false, false, &r)) ctx->fpr[10] = r;
    if (ppc_frsqrte(ctx, ctx->fpr[10], &r)) ctx->fpr[1] = r;           /* frsqrte: ps0 only */
    if (ppc_fres(ctx, ctx->fpr[1], &r)) set_f(ctx, 1, r);
}

/* (originals: 0x803870F0 order z, y, x; 0x80387168 order y, x, z) (m, x, y, z angles): Nj_RotateX /
 * Y / Z of each non-zero angle */
static void rotate3(CPUState* ctx, bool yxz) {
    const u32 m = ctx->gpr[3], x = ctx->gpr[4], y = ctx->gpr[5], z = ctx->gpr[6];
    const u32 f = port_frame_enter(ctx, 0x20);
    write_u32(ctx, f + ROT3_STK_SAVE_R31, ctx->gpr[31]); write_u32(ctx, f + ROT3_STK_SAVE_R30, ctx->gpr[30]); write_u32(ctx, f + ROT3_STK_SAVE_R29, ctx->gpr[29]);
    const u32 s29 = ctx->gpr[29], s30 = ctx->gpr[30], s31 = ctx->gpr[31];
    ctx->gpr[29] = m; ctx->gpr[30] = x; ctx->gpr[31] = yxz ? z : y;
    const u32 order_fn[3] = { yxz ? PSO3_Nj_RotateY : PSO3_Nj_RotateZ, yxz ? PSO3_Nj_RotateX : PSO3_Nj_RotateY,
                              yxz ? PSO3_Nj_RotateZ : PSO3_Nj_RotateX };
    const u32 order_ang[3] = { yxz ? y : z, yxz ? x : y, yxz ? z : x };
    for (u32 i = 0; i < 3; i++)
        if (order_ang[i]) guest_call(ctx, order_fn[i], m, order_ang[i]);
    ctx->gpr[29] = s29; ctx->gpr[30] = s30; ctx->gpr[31] = s31;
    port_frame_leave(ctx, 0x20);
}
void port_Nj_RotateZYX(CPUState* ctx) { rotate3(ctx, false); }
void port_Nj_RotateYXZ(CPUState* ctx) { rotate3(ctx, true); }

/* (original: 0x80387230) (m, v): Nj_Scale(m, v.x, v.y, v.z) */
void port_Nj_ScaleVM(CPUState* ctx) {
    port_frame_enter(ctx, 0x10);
    for (u32 i = 0; i < 3; i++) set_f(ctx, 1 + i, lfs_at(ctx, ctx->gpr[4] + 4 * i));
    guest_call(ctx, PSO3_Nj_Scale);
    port_frame_leave(ctx, 0x10);
}

/* (original: 0x80387280) (m or 0 = current, axis, angle): angle != 0 -> m = m x MTXRotAxisRad(axis,
 * angle in Ninja units, converted in double and rounded once) */
void port_Nj_RotateAxis(CPUState* ctx) {
    const u32 m = or_cur(ctx, ctx->gpr[3]), axis = ctx->gpr[4], ang = ctx->gpr[5];
    const u32 f = port_frame_enter(ctx, 0x50);
    write_u32(ctx, f + ROTAXIS_STK_R31, ctx->gpr[31]);
    const u32 s31 = ctx->gpr[31];
    ctx->gpr[31] = m;
    if (ang) {
        ctx->fpr[2] = lfd_at(ctx, GUEST_R2 - K_RAD_PER_UNIT_B);                   /* 2 pi / 65536 */
        ctx->fpr[1] = lfd_at(ctx, GUEST_R2 - K_MAGIC_S32_D);
        ctx->fpr[0] = int_double_at(ctx, f + ROTAXIS_STK_MAGIC, ang);
        ctx->gpr[0] = 0x43300000u;
        set_f(ctx, 1, (f64)(f32)(ctx->fpr[2] * ctx->fpr[0]));
        guest_call(ctx, PSO3_MTXRotAxisRad, f + ROTAXIS_STK_MTX, axis);
        guest_call(ctx, PSO3_MTXConcat, m, f + ROTAXIS_STK_MTX, m);
    }
    ctx->gpr[31] = s31;
    port_frame_leave(ctx, 0x50);
}

/* (original: 0x80387464) (m or 0 = current, src, dst, count): MTXMultVecArraySR */
void port_Nj_CalcVectors(CPUState* ctx) {
    wrap_frame(ctx, PSO3_MTXMultVecArraySR, or_cur(ctx, ctx->gpr[3]), ctx->gpr[4], ctx->gpr[5], ctx->gpr[6]);
}

/* ---- more Ninja helpers (names FLAGGED: inferred) ---- */

/* the square root the originals inline: frsqrte refined by three Newton steps in double, times d,
 * rounded to single through the frame word `at` (f0 = 0.0 if frsqrte refuses) */
static f64 newton_sqrt_at(CPUState* ctx, f64 d, u32 at) {
    f64 y = lfs_at(ctx, GUEST_R2 - K_SQRT_ZERO), r;
    if (ppc_frsqrte(ctx, d, &r)) y = r;
    const f64 half = lfd_at(ctx, GUEST_R2 - K_SQRT_HALF), three = lfd_at(ctx, GUEST_R2 - K_SQRT_THREE);
    for (int k = 0; k < 3; k++) y = half * y * (three - d * (y * y));
    stfs_at(ctx, at, (f64)(f32)(d * y));
    return lfs_at(ctx, at);
}
/* trunc(65536 / 2 pi x asin-like(x)) in Ninja units (the math function at PSO3_asinf), the
 * conversion word at frame `at` */
static u32 angle_of(CPUState* ctx, f64 x, u32 at) {
    set_f(ctx, 1, x);
    guest_call(ctx, PSO3_asinf);
    set_f(ctx, 1, (f64)(f32)ctx->fpr[1]);
    ctx->fpr[0] = lfd_at(ctx, GUEST_R2 - K_UNITS_PER_RAD_B) * ctx->fpr[1];
    return fctiwz_at(ctx, ctx->fpr[0], at);
}

/* (original: 0x803875F8) (m, { pos, dir }): m scaled by -1 along dir about pos - translate to pos,
 * turn dir onto the z axis (yaw from asin(z / |xz|), pitch from asin(|xz| / |dir|)), scale (1, 1,
 * -1), turn back, translate back. A NaN component leaves its angle register as it came in (as the
 * original does). */
void port_Nj_MirrorAlongDir(CPUState* ctx) {
    const u32 m = ctx->gpr[3], v = ctx->gpr[4];
    const u32 f = port_frame_enter(ctx, 0x50);
    port_save_fpr(ctx, f + MIRROR_STK_SAVE_F31, 31); port_save_fpr(ctx, f + MIRROR_STK_SAVE_F30, 30);
    for (u32 r = 31, at = 0x2C; r >= 28; r--, at -= 4) write_u32(ctx, f + at, ctx->gpr[r]);
    u32 pitch = ctx->gpr[31], yaw = ctx->gpr[30];
    ctx->gpr[28] = m; ctx->gpr[29] = v;
    const f64 zero = lfs_at(ctx, GUEST_R2 - K_SQRT_ZERO);
    f64 h = (f64)(f32)(fmuls(lfs_at(ctx, v + MIRROR_DIR_X), lfs_at(ctx, v + MIRROR_DIR_X)) + fmuls(lfs_at(ctx, v + MIRROR_DIR_Z), lfs_at(ctx, v + MIRROR_DIR_Z)));
    if (h > zero) h = newton_sqrt_at(ctx, h, f + MIRROR_STK_SQRT_H);
    f64 len = (f64)(f32)(fmuls(lfs_at(ctx, v + MIRROR_DIR_Y), lfs_at(ctx, v + MIRROR_DIR_Y)) + fmuls(h, h));
    if (len > zero) len = newton_sqrt_at(ctx, len, f + MIRROR_STK_SQRT_LEN);
    ctx->fpr[31] = h; ctx->fpr[30] = len;
    const f64 y = lfs_at(ctx, v + MIRROR_DIR_Y), x = lfs_at(ctx, v + MIRROR_DIR_X);
    if (y >= zero) { pitch = 0u - angle_of(ctx, fdivs(h, len), f + MIRROR_STK_CONV); ctx->gpr[31] = pitch; }
    if (y < zero) { pitch = angle_of(ctx, fdivs(h, len), f + MIRROR_STK_CONV); ctx->gpr[31] = pitch; }
    if (x >= zero) { yaw = angle_of(ctx, fdivs(lfs_at(ctx, v + MIRROR_DIR_Z), h), f + MIRROR_STK_CONV); ctx->gpr[30] = yaw; }
    if (x < zero) { yaw = 0u - angle_of(ctx, fdivs(lfs_at(ctx, v + MIRROR_DIR_Z), h), f + MIRROR_STK_CONV); ctx->gpr[30] = yaw; }
    ctx->gpr[31] = pitch; ctx->gpr[30] = yaw;
    for (u32 i = 0; i < 3; i++) set_f(ctx, 1 + i, lfs_at(ctx, v + 4 * i));
    guest_call(ctx, PSO3_Nj_TranslateM, m);
    guest_call(ctx, PSO3_Nj_RotateY, m, yaw);
    guest_call(ctx, PSO3_Nj_RotateX, m, pitch);
    set_f(ctx, 1, lfs_at(ctx, GUEST_R2 - K_MIRROR_ONE));                      /* 1.0 */
    ctx->fpr[2] = ctx->fpr[1];                                          /* fmr: ps0 only */
    set_f(ctx, 3, lfs_at(ctx, GUEST_R2 - K_MIRROR_NEG_ONE));                      /* -1.0 */
    guest_call(ctx, PSO3_Nj_Scale, m);
    guest_call(ctx, PSO3_Nj_RotateX, m, 0u - pitch);
    guest_call(ctx, PSO3_Nj_RotateY, m, 0u - yaw);
    for (u32 i = 0; i < 3; i++) {
        set_f(ctx, 0, lfs_at(ctx, v + 4 * i));
        ctx->fpr[1 + i] = -ctx->fpr[0];                                 /* fneg: ps0 only */
    }
    guest_call(ctx, PSO3_Nj_TranslateM, m);
    restore_fpr(ctx, f + MIRROR_STK_SAVE_F31, 31); restore_fpr(ctx, f + MIRROR_STK_SAVE_F30, 30);
    for (u32 r = 31, at = 0x2C; r >= 28; r--, at -= 4) ctx->gpr[r] = read_u32(ctx, f + at);
    port_frame_leave(ctx, 0x50);
}

/* (original: 0x803864A8) (buffer, count, size): Nj_PrintString's buffer - start / write position =
 * buffer, end = buffer + 16 count, count, size, last = -1, NJ_PRINT_BUF_F = r2 constant */
void port_Nj_PrintBuf_Init(CPUState* ctx) {
    const u32 b = ctx->gpr[3], end = b + (ctx->gpr[4] << 4);
    write_u32(ctx, NJ_PRINT_BUF_BASE, b);
    write_u32(ctx, NJ_PRINT_BUF_END, end);
    write_u32(ctx, NJ_PRINT_BUF_COUNT, ctx->gpr[4]);
    write_u32(ctx, NJ_PRINT_BUF_SIZE, ctx->gpr[5]);
    write_u32(ctx, NJ_PRINT_BUF_POS, b);
    write_u32(ctx, NJ_PRINT_BUF_LIMIT, end);
    write_u32(ctx, NJ_PRINT_BUF_LAST, 0xFFFFFFFFu);
    set_f(ctx, 0, lfs_at(ctx, GUEST_R2 - K_PRINT_BUF_INIT));
    stfs_at(ctx, NJ_PRINT_BUF_F, ctx->fpr[0]);
    ctx->gpr[0] = 0xFFFFFFFFu;
}

/* (original: 0x80386F20) () -> the print buffer's full test: 0 while base + 16 count <= pos;
 * otherwise bit 31 of (end + size) << cntlzw((end + size) ^ (limit + 1)) (kept bit for bit) */
void port_Nj_PrintBuf_Check(CPUState* ctx) {
    const u32 top = read_u32(ctx, NJ_PRINT_BUF_BASE) + (read_u32(ctx, NJ_PRINT_BUF_COUNT) << 4);
    ctx->gpr[0] = read_u32(ctx, NJ_PRINT_BUF_POS);
    if (top <= ctx->gpr[0]) { ctx->gpr[3] = 0; return; }
    const u32 a = read_u32(ctx, NJ_PRINT_BUF_END) + read_u32(ctx, NJ_PRINT_BUF_SIZE);
    const u32 x = a ^ (read_u32(ctx, NJ_PRINT_BUF_LIMIT) + 1);
    const u32 n = x ? (u32)__builtin_clz(x) : 32;
    ctx->gpr[4] = a;
    ctx->gpr[0] = n >= 32 ? 0 : a << n;
    ctx->gpr[3] = ctx->gpr[0] >> 31;
}

/* (original: 0x803882E8) (p): the word at p byte-swapped in place */
void port_Nj_SwapWord(CPUState* ctx) {
    const u32 p = ctx->gpr[3], v = read_u32(ctx, p);
    ctx->gpr[7] = v;
    ctx->gpr[4] = v >> 24; ctx->gpr[5] = (v & 0xFF00u) << 8; ctx->gpr[6] = (v & 0xFFu) << 24;
    ctx->gpr[0] = ctx->gpr[6] | ctx->gpr[5] | ctx->gpr[4] | ((v & 0xFF0000u) >> 8);
    write_u32(ctx, p, ctx->gpr[0]);
}

/* (original: 0x8038878C) (n) -> 1 if (n & 0xFF) is 8, 9 or 10, else 0 */
void port_Nj_Is8To10(CPUState* ctx) {
    ctx->gpr[0] = ctx->gpr[3] & 0xFF;
    ctx->gpr[3] = (ctx->gpr[0] >= 8 && ctx->gpr[0] < 0xB) ? 1 : 0;
}

/* (original: 0x80388678) (string): each byte up to the 0 replaced through NJ_CHAR_MAP (0xFF stays) */
void port_Nj_MapString(CPUState* ctx) {
    u32 p = ctx->gpr[3];
    ctx->gpr[4] = NJ_CHAR_MAP;
    for (;;) {
        const u32 c = mem_read8(ctx, p);
        ctx->gpr[5] = c;
        if (!c) { ctx->gpr[0] = 0; break; }
        const u32 out = c == 0xFF ? 0xFF : mem_read8(ctx, NJ_CHAR_MAP + c);
        mem_write8(ctx, p, out);
        p++;
    }
    ctx->gpr[3] = p;
}

/* ---- the matrix stack set-up, the fast paired-single matrix helpers, the
 * lights' set-up, the fog defaults and the 2D draw wrappers (unnamed in Ghidra unless said; names
 * FLAGGED: inferred) ---- */

/* (original: 0x8038D43C) (unused, depth): the matrix stack in the scratchpad - NJ_STACK_BASE =
 * NJ_CURRENT = 0xE0000000, NJ_STACK_LIMIT = the last of `depth` slots; NJ_ENVMAP_MATRIX made the
 * identity (MTXIdentity) and copied to the bottom slot */
void port_Nj_InitMatrixStack(CPUState* ctx) {
    port_frame_enter(ctx, 0x10);
    ctx->gpr[0] = 0xE0000000u;
    write_u32(ctx, NJ_STACK_BASE, 0xE0000000u);
    write_u32(ctx, NJ_CURRENT, 0xE0000000u);
    ctx->gpr[0] = 0xE0000000u + (ctx->gpr[4] - 1) * 0x30;
    write_u32(ctx, NJ_STACK_LIMIT, ctx->gpr[0]);
    guest_call(ctx, PSO3_MTXIdentity, NJ_ENVMAP_MATRIX);
    guest_call(ctx, PSO3_Nj_MemCopy, read_u32(ctx, NJ_STACK_BASE), NJ_ENVMAP_MATRIX, 0x30);
    port_frame_leave(ctx, 0x10);
}

static f32 pool(CPUState* ctx, u32 off) { return ps_load(ctx, GUEST_R2 - off); }
static void set_both(CPUState* ctx, u32 r, f64 v) { ctx->fpr[r] = v; ctx->ps1[r] = v; }
static void st_f32(CPUState* ctx, u32 a, f32 v) { union { f32 f; u32 u; } x = { v }; write_u32(ctx, a, x.u); }

/* (original: 0x8038D4A0) () - the lights' defaults: NJ_RENDER_MODE 0, the constant attribute words
 * -1 / 0, NJ_ADD_COLOUR = {255, 0, 0, 0}, NJ_LIGHT_MASK 0, NJ_LIGHT_DISTANCE 1e8, light 0's
 * attenuation k = (1, 0, 0) (GXInitLightAttnK); then the fog defaults (unnamed 0x803912D8) */
void port_Nj_InitLights(CPUState* ctx) {
    port_frame_enter(ctx, 0x10);
    ctx->gpr[4] = 0;
    write_u32(ctx, NJ_RENDER_MODE, 0);
    ctx->gpr[0] = 0xFFFFFFFFu;
    write_u32(ctx, NJ_CONST_ATTR_A, 0xFFFFFFFFu);
    write_u32(ctx, NJ_CONST_ATTR_B, 0);
    const f32 c255 = pool(ctx, 0x1FB0), zero = pool(ctx, 0x1FAC);
    st_f32(ctx, NJ_ADD_COLOUR, c255);
    st_f32(ctx, NJ_ADD_COLOUR + 4, zero);
    st_f32(ctx, NJ_ADD_COLOUR + 8, zero);
    st_f32(ctx, NJ_ADD_COLOUR + 0xC, zero);
    write_u32(ctx, NJ_LIGHT_MASK, 0);
    const f32 dist = pool(ctx, 0x1FA8);
    st_f32(ctx, NJ_LIGHT_DISTANCE, dist);
    set_both(ctx, 0, dist);
    set_both(ctx, 1, pool(ctx, 0x1FA4));
    set_both(ctx, 2, zero);
    ctx->fpr[3] = zero;                                                 /* fmr: ps0 only */
    guest_call(ctx, PSO3_GXInitLightAttnK, NJ_LIGHTS);
    guest_call(ctx, NJ_FN_FOG_DEFAULTS);
    port_frame_leave(ctx, 0x10);
}

/* (original: 0x8038DAC0) (light, on): gjLight_CheckId, then the light's GX id (NJ_GX_LIGHT_IDS) set
 * in or cleared from NJ_LIGHT_MASK */
void port_Nj_LightEnable(CPUState* ctx) {
    const u32 id = ctx->gpr[3], on = ctx->gpr[4];
    const u32 f = port_frame_enter(ctx, 0x10);
    write_u32(ctx, f + STK16_R31, ctx->gpr[31]); write_u32(ctx, f + STK16_R30, ctx->gpr[30]);
    const u32 s30 = ctx->gpr[30], s31 = ctx->gpr[31];
    ctx->gpr[30] = id; ctx->gpr[31] = on;
    guest_call(ctx, PSO3_gjLight_CheckId, id);
    ctx->gpr[4] = read_u32(ctx, NJ_LIGHT_MASK);
    ctx->gpr[3] = NJ_GX_LIGHT_IDS;
    const u32 bit = read_u32(ctx, NJ_GX_LIGHT_IDS + (id << 2));
    ctx->gpr[0] = on ? (ctx->gpr[4] | bit) : (ctx->gpr[4] & ~bit);
    write_u32(ctx, NJ_LIGHT_MASK, ctx->gpr[0]);
    ctx->gpr[30] = s30; ctx->gpr[31] = s31;
    port_frame_leave(ctx, 0x10);
}

/* (original: 0x8038DB38) (light, f1 x, f2 y, f3 z): gjLight_CheckId, GXInitLightPos(NJ_LIGHTS[light]) */
void port_Nj_LightPos(CPUState* ctx) {
    const u32 id = ctx->gpr[3];
    const u32 f = port_frame_enter(ctx, 0x30);
    const f64 x = ctx->fpr[1], y = ctx->fpr[2], z = ctx->fpr[3];
    f64 sf[3]; f64 sp1[3];
    for (u32 r = 29; r <= 31; r++) {
        union { f64 d; u64 u; } v = { ctx->fpr[r] };
        const u32 at = f + LIGHTPOS_STK_SAVE_F29 + (r - 29) * 8;
        write_u32(ctx, at, (u32)(v.u >> 32)); write_u32(ctx, at + 4, (u32)v.u);    /* stfd only */
        sf[r - 29] = ctx->fpr[r]; sp1[r - 29] = ctx->ps1[r];
    }
    write_u32(ctx, f + LIGHTPOS_STK_SAVE_R31, ctx->gpr[31]);
    const u32 s31 = ctx->gpr[31];
    ctx->gpr[31] = id;
    ctx->fpr[29] = x; ctx->fpr[30] = y; ctx->fpr[31] = z;              /* fmr: ps0 only */
    guest_call(ctx, PSO3_gjLight_CheckId, id);
    ctx->gpr[4] = id << 6;
    ctx->gpr[0] = NJ_LIGHTS;
    ctx->fpr[1] = x; ctx->fpr[2] = y; ctx->fpr[3] = z;
    guest_call(ctx, PSO3_GXInitLightPos, NJ_LIGHTS + (id << 6));
    for (u32 r = 29; r <= 31; r++) { ctx->fpr[r] = sf[r - 29]; ctx->ps1[r] = sp1[r - 29]; }
    ctx->gpr[31] = s31;
    port_frame_leave(ctx, 0x30);
}

/* (original: 0x803912D8) () - the fog defaults: colour -1 (white), range 0 .. 1e6, mode 2,
 * enabled, applied */
void port_Nj_FogDefaults(CPUState* ctx) {
    port_frame_enter(ctx, 0x10);
    guest_call(ctx, PSO3_Nj_FogSetColor, 0xFFFFFFFFu);
    set_both(ctx, 1, pool(ctx, 0x1EA0));
    set_both(ctx, 2, pool(ctx, 0x1E9C));
    guest_call(ctx, PSO3_Nj_FogSetRange);
    guest_call(ctx, PSO3_Nj_FogSetMode, 2);
    guest_call(ctx, PSO3_Nj_FogSetEnabled1);
    guest_call(ctx, PSO3_Nj_FogApply);
    port_frame_leave(ctx, 0x10);
}

/* (original: 0x80390EA8, paired singles) (f1 x, f2 y, f3 z): the current matrix translated - as
 * Nj_TranslateCore, the fourth component the float at NJ_ONE_C (1.0) */
void port_Nj_TranslateCurPS(CPUState* ctx) {
    if (!gqr0_is_float(ctx, NJ_FN_TRANSLATE_CUR_PS)) return;
    translate_rows(ctx, cur(ctx), (f32)ctx->fpr[1], (f32)ctx->fpr[2], (f32)ctx->fpr[3], ps_load(ctx, NJ_ONE_C));
}

/* (original: 0x80390F0C) (angle): f1 = sin, f2 = cos from NJ_SINCOS_TABLE (no zero test) */
void port_Nj_SinCosFast(CPUState* ctx) {
    ctx->gpr[5] = read_u32(ctx, NJ_SINCOS_TABLE);
    ctx->gpr[6] = ctx->gpr[5] + ((ctx->gpr[3] << 3) & 0x7FFF8u);
    set_both(ctx, 1, ps_load(ctx, ctx->gpr[6]));
    set_both(ctx, 2, ps_load(ctx, ctx->gpr[6] + 4));
}

/* (original: 0x80390F2C, paired singles) (angle): the current matrix rotated about X (columns 1
 * and 2; no zero test), the angle's sin / cos by Nj_SinCosFast */
void port_Nj_RotateXCurPS(CPUState* ctx) {
    if (!gqr0_is_float(ctx, NJ_FN_ROTATE_X_CUR_PS)) return;
    const u32 i = (ctx->gpr[3] << 3) & 0x7FFF8u, t = read_u32(ctx, NJ_SINCOS_TABLE) + i;
    const f32 s = ps_load(ctx, t), c = ps_load(ctx, t + 4);
    const u32 m = cur(ctx);
    f32 b[3], m2[3];
    for (u32 r = 0; r < 3; r++) { b[r] = ps_load(ctx, m + NJ_MATRIX_ROW_BYTES * r + NJM_COL1); m2[r] = ps_load(ctx, m + NJ_MATRIX_ROW_BYTES * r + NJM_COL2); }
    rot_x(b, m2, s, c);
    for (u32 r = 0; r < 3; r++) { ps_store(ctx, m + NJ_MATRIX_ROW_BYTES * r + NJM_COL1, b[r]); ps_store(ctx, m + NJ_MATRIX_ROW_BYTES * r + NJM_COL2, m2[r]); }
}

/* (originals: 0x80390F84, 0x80390FBC) (n): the current matrix loaded as GX position matrix n
 * (NJ_POS_MTX_IDS[n]) / as GX texture matrix n (NJ_TEX_MTX_IDS[n], 3x4) */
void port_Nj_LoadPosMtx(CPUState* ctx) {
    port_frame_enter(ctx, 0x10);
    ctx->gpr[0] = ctx->gpr[3] << 2;
    guest_call(ctx, PSO3_GXLoadPosMtxImm, cur(ctx), read_u32(ctx, NJ_POS_MTX_IDS + ctx->gpr[0]));
    port_frame_leave(ctx, 0x10);
}
void port_Nj_LoadTexMtx(CPUState* ctx) {
    port_frame_enter(ctx, 0x10);
    ctx->gpr[0] = ctx->gpr[3] << 2;
    guest_call(ctx, PSO3_GXLoadTexMtxImm, cur(ctx), read_u32(ctx, NJ_TEX_MTX_IDS + ctx->gpr[0]), 0);
    port_frame_leave(ctx, 0x10);
}

/* (original: 0x80391138, paired singles; it ends in Nj_CurrentToColumnMajor's body) () - push: the
 * new top = the old one in column-major order */
void port_Nj_PushColumnMajor(CPUState* ctx) {
    if (!gqr0_is_float(ctx, NJ_FN_PUSH_COLUMN_MAJOR)) return;
    const u32 old = cur(ctx), m = old + NJ_MATRIX_BYTES;
    write_u32(ctx, NJ_CURRENT, m);
    f32 x[12];
    for (u32 i = 0; i < 12; i++) x[i] = ps_load(ctx, old + 4 * i);
    for (u32 col = 0, k = 0; col < 4; col++)
        for (u32 row = 0; row < 3; row++, k++) ps_store(ctx, m + 4 * k, x[4 * row + col]);
}

/* (original: 0x803911C8, paired singles; inside nuReLoadTexture's range in Ghidra) () - the current
 * matrix = identity, from the float at NJ_ONE_D (1.0) and that minus itself, in Nj_MatrixIdentityPS's
 * store order */
static void identity_from(CPUState* ctx, u32 m) {
    const f32 one = ps_load(ctx, NJ_ONE_D), zero = ps(one - one);
    static const int diag[12] = {1, 0, 0, 0, 0, 1, 0, 0, 0, 0, 1, 0};
    static const u32 order[12] = {2, 3, 4, 7, 8, 9, 0, 1, 5, 6, 10, 11};
    for (u32 k = 0; k < 12; k++) ps_store(ctx, m + 4 * order[k], diag[order[k]] ? one : zero);
}
void port_Nj_UnitCurrent(CPUState* ctx) {
    if (!gqr0_is_float(ctx, NJ_FN_UNIT_CURRENT)) return;
    identity_from(ctx, cur(ctx));
}

/* (original: 0x80391200, paired singles; it ends in 0x803911C8's body) () - push an identity */
void port_Nj_PushUnit(CPUState* ctx) {
    if (!gqr0_is_float(ctx, NJ_FN_PUSH_UNIT)) return;
    const u32 m = cur(ctx) + NJ_MATRIX_BYTES;
    write_u32(ctx, NJ_CURRENT, m);
    identity_from(ctx, m);
}

/* (original: 0x803914B0) () - nothing (NJ_FN_2D_END) */
void port_Nj_Nop(CPUState* ctx) { (void)ctx; }

/* (originals: 0x80391C64, 0x8038DDD8) () - NJ_FN_2D_END called */
void port_Nj_2DCallEnd(CPUState* ctx) {
    port_frame_enter(ctx, 0x10);
    guest_call(ctx, NJ_FN_2D_END);
    port_frame_leave(ctx, 0x10);
}

/* (original: 0x80391DD0) (blend): the current matrix as GX position matrix 0, Nj_Begin2DBlend or
 * Nj_Begin2DOpaque, the current texture loaded (NJ_FN_2D_LOAD_TEXTURE) */
void port_Nj_2DTexturedSetup(CPUState* ctx) {
    const u32 blend = ctx->gpr[3];
    const u32 f = port_frame_enter(ctx, 0x10);
    write_u32(ctx, f + STK16_R31, ctx->gpr[31]);
    const u32 s31 = ctx->gpr[31];
    ctx->gpr[31] = blend;
    guest_call(ctx, NJ_FN_LOAD_CURRENT_POS_MTX);
    guest_call(ctx, blend ? PSO3_Nj_Begin2DBlend : PSO3_Nj_Begin2DOpaque);
    guest_call(ctx, NJ_FN_2D_LOAD_TEXTURE);
    ctx->gpr[31] = s31;
    port_frame_leave(ctx, 0x10);
}

/* (original: 0x8038DF7C) (blend): the current matrix as GX position matrix 0, then the untextured
 * 2D blend or opaque state (NJ_FN_2D_BLEND_STATE / NJ_FN_2D_OPAQUE_STATE) */
void port_Nj_2DColourSetup(CPUState* ctx) {
    const u32 blend = ctx->gpr[3];
    const u32 f = port_frame_enter(ctx, 0x10);
    write_u32(ctx, f + STK16_R31, ctx->gpr[31]);
    const u32 s31 = ctx->gpr[31];
    ctx->gpr[31] = blend;
    guest_call(ctx, NJ_FN_LOAD_CURRENT_POS_MTX);
    guest_call(ctx, blend ? NJ_FN_2D_BLEND_STATE : NJ_FN_2D_OPAQUE_STATE);
    ctx->gpr[31] = s31;
    port_frame_leave(ctx, 0x10);
}

/* (originals: 0x80391C18 textured, 0x8038DD8C coloured) (vertices, count, blend): the set-up for
 * `blend`, the vertices emitted (Nj_Emit2DUV / Nj_Emit2DColour), the end */
static void draw_2d(CPUState* ctx, u32 setup, u32 emit, u32 end) {
    const u32 v = ctx->gpr[3], n = ctx->gpr[4], blend = ctx->gpr[5];
    const u32 f = port_frame_enter(ctx, 0x10);
    write_u32(ctx, f + STK16_R31, ctx->gpr[31]); write_u32(ctx, f + STK16_R30, ctx->gpr[30]);
    const u32 s30 = ctx->gpr[30], s31 = ctx->gpr[31];
    ctx->gpr[30] = v; ctx->gpr[31] = n;
    guest_call(ctx, setup, blend);
    guest_call(ctx, emit, v, n);
    guest_call(ctx, end);
    ctx->gpr[30] = s30; ctx->gpr[31] = s31;
    port_frame_leave(ctx, 0x10);
}
void port_Nj_Draw2DUV(CPUState* ctx) { draw_2d(ctx, NJ_FN_2D_TEXTURED_SETUP, NJ_FN_EMIT_2D_UV, NJ_FN_2D_UV_END); }
void port_Nj_Draw2DColour(CPUState* ctx) { draw_2d(ctx, NJ_FN_2D_COLOUR_SETUP, NJ_FN_EMIT_2D_COLOUR, NJ_FN_2D_COLOUR_END); }

/* (original: 0x80392190) (src): the current matrix's 3x3 part = src's (lfs / stfs, so each float
 * goes through a double: a signalling NaN comes out quiet, as in the recompiled original) */
void port_Nj_SetCurrent3x3(CPUState* ctx) {
    const u32 src = ctx->gpr[3], m = cur(ctx);
    static const u32 at[9] = {0, 4, 8, 0x10, 0x14, 0x18, 0x20, 0x24, 0x28};
    f64 last = 0;
    for (u32 k = 0; k < 9; k++) {
        last = (f64)ps_load(ctx, src + at[k]);
        st_f32(ctx, m + at[k], (f32)last);
    }
    ctx->gpr[4] = m;
    set_both(ctx, 0, last);
}
