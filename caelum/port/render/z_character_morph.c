/* Character proportion morphing, from the PAL instructions and Ghidra.
 * Registered after Windows/Linux original-code fixtures and PAL recorded A/B
 * (2026-11-03); see pso_ep3_caelum_modkit_character_assembly.md for proof limits.
 * Tables and vertex streams belong to guest memory; no host asset-name guesses. */
#include "port.h"

enum { MORPH_STATE=0x804B1508u, SECTOR_TRIPLES=G_MAP_TRIPLE_TABLE,
       SHAPE_POINTS=G_SHAPE_POINTS, SMALL_TARGETS=G_CHAR_PART_SLOT_TABLE_A,
       SMALL_SOURCES=G_SMALL_SOURCES, BODY_TARGETS=G_CHAR_PART_SLOT_TABLE_B,
       BODY_SOURCES=G_CHAR_BODY_SLOT_TABLES };

/* Fields of the global morph state at MORPH_STATE (0x804B1508), written by
 * Angle_ComputeSectorOffset and read by the blend functions. */
enum {
    MS_SECTOR     = 0,   /* u32 triangle (sector) index 0..7 */
    MS_WEIGHT_A   = 4,   /* f32 barycentric weight of source a (1 - b - d) */
    MS_WEIGHT_B   = 8,   /* f32 weight of source b */
    MS_WEIGHT_D   = 12,  /* f32 weight of source d */
    MS_DEST_PTR   = 16,  /* u32 cursor over the destination node-pointer table */
    MS_SRC_PTR    = 20   /* 3 x u32 cursors over the a/b/d source record arrays */
};
/* Constants from the r2 pool (GUEST_R2 - x). */
enum {
    POOL_F32_0_0     = 0x57B0,  /* f32 0.0: lower proportion bound */
    POOL_F32_1_0_HI  = 0x57AC,  /* f32 1.0: upper proportion bound (exclusive) */
    POOL_F32_2_3     = 0x5790,  /* f32 0.6666667: sector split on x */
    POOL_F32_1_0     = 0x5794,  /* f32 1.0 */
    POOL_F32_3_0     = 0x578C,  /* f32 3.0: slope of the right edge */
    POOL_F32_1_3     = 0x5788,  /* f32 0.3333333: left sector split on x */
    POOL_F32_NEG_2_3 = 0x5784,  /* f32 -0.6666667: slope of the lower edge */
    POOL_F32_ZERO_N  = 0x5798   /* f32 0.0: zero-length check for normals */
};

static void morph_store(CPUState* c,u32 at,f64 value) {
    union { f32 f;u32 u; } v={(f32)value};g_w32(c,at,v.u);
}
static f64 morph_fma(CPUState* c,f64 a,f64 b,f64 sum) {
    f64 result=sum;ppc_fma(c,a,b,sum,true,false,false,&result);return result;
}
static u32 morph_frame(CPUState* c,u32 bytes,u32 first,u32 offset) {
    u32 sp=port_frame_enter(c,bytes);
    for(u32 i=first;i<32;i++)g_w32(c,sp+offset+(i-first)*4,c->gpr[i]);
    return sp;
}
static void morph_float(CPUState* c,u32 reg,f64 value) {
    c->fpr[reg]=(f64)(f32)value;c->ps1[reg]=c->fpr[reg];
}

/** 80186C48 PSO3_Vec2_ClampCheck (21 instructions).
 * r3 points to the two appearance proportions. If either coordinate is outside
 * [lower,upper), reset BOTH to lower. Ordered comparisons retain native NaN behavior. */
void port_Vec2_ClampCheck(CPUState* ctx) {
    /* Read bounds [0.0, 1.0) and both proportions; any outside resets both. */
    u32 p=ctx->gpr[3];f32 lo=g_f32(ctx,GUEST_R2-POOL_F32_0_0),hi=g_f32(ctx,GUEST_R2-POOL_F32_1_0_HI);
    f32 x=g_f32(ctx,p),y=g_f32(ctx,p+4);
    if(x<lo||x>=hi||y<lo||y>=hi){morph_store(ctx,p,lo);morph_store(ctx,p+4,lo);ctx->gpr[3]=1;}
    else ctx->gpr[3]=0;
}

/** 801884B8 PSO3_Angle_GetSector8 (55 instructions).
 * r3 two proportions -> r3 one of eight triangles in the shape-control plane.
 * Preserve the native diagonal ties and single-precision arithmetic. */
void port_Angle_GetSector8(CPUState* ctx) {
    /* Pick one of eight triangles: x split at 2/3 and 1/3, with slanted edges. */
    u32 p=ctx->gpr[3];f32 x=g_f32(ctx,p),y=g_f32(ctx,p+4);
    f32 split=g_f32(ctx,GUEST_R2-POOL_F32_2_3),one=g_f32(ctx,GUEST_R2-POOL_F32_1_0);
    if(x>split){
        f32 edge=(f32)(g_f32(ctx,GUEST_R2-POOL_F32_3_0)*(f64)(f32)(x-split));
        ctx->gpr[3]=edge<=y?6:7;
    }else if(x<=g_f32(ctx,GUEST_R2-POOL_F32_1_3)){
        if(x>=(f32)((f64)split*y))ctx->gpr[3]=0;
        else ctx->gpr[3]=x<=(f32)(g_f32(ctx,GUEST_R2-POOL_F32_NEG_2_3)*(f64)(f32)(y-one))?1:2;
    }else{
        if(x<=(f32)(g_f32(ctx,GUEST_R2-POOL_F32_NEG_2_3)*(f64)(f32)(y-one)))ctx->gpr[3]=3;
        else ctx->gpr[3]=x>=(f32)((f64)split*y)?4:5;
    }
}

/** 8018831C PSO3_Angle_ComputeSectorOffset (47 instructions).
 * r3 proportions -> global sector and three barycentric weights. Raw triangle
 * vertices include seam aliases 7/8; map to actual shape IDs only after weighting. */
void port_Angle_ComputeSectorOffset(CPUState* ctx) {
    u32 p=ctx->gpr[3];morph_frame(ctx,0x10,31,0xC);
    /* Find the triangle, then its three shape points (a,b,d), and store the barycentric weights. */
    u32 sector=guest_call(ctx,PSO3_Angle_GetSector8,p),t=SECTOR_TRIPLES+sector*12;
    g_w32(ctx,MORPH_STATE+MS_SECTOR,sector);
    u32 a=SHAPE_POINTS+g_u32(ctx,t)*8,b=SHAPE_POINTS+g_u32(ctx,t+4)*8,d=SHAPE_POINTS+g_u32(ctx,t+8)*8;
    f32 ax=g_f32(ctx,a),ay=g_f32(ctx,a+4);
    f32 third=(f32)((f64)(f32)(g_f32(ctx,p)-ax)/(f32)(g_f32(ctx,d)-ax));
    morph_store(ctx,MORPH_STATE+MS_WEIGHT_D,third);
    f64 residual=(f32)(g_f32(ctx,p+4)-ay);
    ppc_fma(ctx,(f32)(g_f32(ctx,d+4)-ay),third,residual,true,true,true,&residual);
    f32 second=(f32)(residual/(f32)(g_f32(ctx,b+4)-ay));
    morph_store(ctx,MORPH_STATE+MS_WEIGHT_B,second);
    morph_store(ctx,MORPH_STATE+MS_WEIGHT_A,(f32)(g_f32(ctx,GUEST_R2-POOL_F32_1_0)-(f64)(f32)(second+third)));
    port_frame_leave(ctx,0x10);
}

/** 801882C8 PSO3_Matrix_MulAccum3 (21 instructions).
 * r3 output vector, r4/r5/r6 source vectors. Weighted xyz, rounded after each
 * native multiply/fused multiply-add; returns 1. Supports the original alias order. */
void port_Matrix_MulAccum3(CPUState* ctx) {
    u32 out=ctx->gpr[3],a=ctx->gpr[4],b=ctx->gpr[5],d=ctx->gpr[6];
    for(u32 i=0;i<3;i++){
        f64 v=(f32)((f64)g_f32(ctx,MORPH_STATE+MS_WEIGHT_B)*g_f32(ctx,b+i*4));
        v=morph_fma(ctx,g_f32(ctx,MORPH_STATE+MS_WEIGHT_A),g_f32(ctx,a+i*4),v);
        v=morph_fma(ctx,g_f32(ctx,MORPH_STATE+MS_WEIGHT_D),g_f32(ctx,d+i*4),v);
        morph_store(ctx,out+i*4,v);
    }
    ctx->gpr[3]=1;
}

/* Blend the model bounds without a callee; the original writes these before
 * applying node transforms and vertices. Reload each source/weight in write order. */
static void morph_bounds(CPUState* c,u32 out,u32 a,u32 b,u32 d) {
    for(u32 i=8;i<=16;i+=4){
        f64 v=(f32)((f64)g_f32(c,MORPH_STATE+MS_WEIGHT_B)*g_f32(c,b+i));
        v=morph_fma(c,g_f32(c,MORPH_STATE+MS_WEIGHT_A),g_f32(c,a+i),v);
        v=morph_fma(c,g_f32(c,MORPH_STATE+MS_WEIGHT_D),g_f32(c,d+i),v);
        morph_store(c,out+i,v);
    }
}

/* NjNode fields (named in readability round 3). */
enum {
    NJNODE_SCALE = 0x20,   /* scale vec3 of a Ninja node (flag 4 blends it) */
};

/** 80187B8C PSO3_ChrCreate_BlendProportionMorph (256 instructions).
 * r3 proportions. Blend five optional part roots, then 64 body node records.
 * Each source record is {node,flags}; node transforms/bounds/vertex buffers are
 * separate. The body record stride is 0x208 (not 64*8). */
void port_ChrCreate_BlendProportionMorph(CPUState* ctx) {
    u32 visual=ctx->gpr[3],sp=morph_frame(ctx,0x30,29,0x24);
    /* Validate proportions, compute sector weights, map sector to three source shapes. */
    guest_call(ctx,PSO3_Vec2_ClampCheck,visual);guest_call(ctx,PSO3_Angle_ComputeSectorOffset,visual);
    guest_call(ctx,PSO3_Table_MapTriple,g_u32(ctx,MORPH_STATE+MS_SECTOR),sp+8);
    /* pass 0: five small part roots (stride 0x28); pass 1: 64 body nodes (stride 0x208). */
    for(u32 pass=0;pass<2;pass++){
        u32 source=pass?BODY_SOURCES:SMALL_SOURCES,stride=pass?0x208:0x28;
        g_w32(ctx,MORPH_STATE+MS_DEST_PTR,pass?BODY_TARGETS:SMALL_TARGETS);
        for(u32 k=0;k<3;k++)g_w32(ctx,MORPH_STATE+MS_SRC_PTR+k*4,source+g_u32(ctx,sp+8+k*4)*stride);
        for(u32 i=0;i<(pass?64u:5u);i++){
            u32 out=g_u32(ctx,g_u32(ctx,MORPH_STATE+MS_DEST_PTR));
            if(pass||out){
                u32 a=g_u32(ctx,MORPH_STATE+MS_SRC_PTR),b=g_u32(ctx,MORPH_STATE+MS_SRC_PTR+4),d=g_u32(ctx,MORPH_STATE+MS_SRC_PTR+8);
                if(g_u32(ctx,out+4))morph_bounds(ctx,g_u32(ctx,out+4),g_u32(ctx,g_u32(ctx,a)+4),g_u32(ctx,g_u32(ctx,b)+4),g_u32(ctx,g_u32(ctx,d)+4));
                u32 flags=g_u32(ctx,a+4)|g_u32(ctx,b+4)|g_u32(ctx,d+4);
                if(flags&1){
                    g_w32(ctx,out,g_u32(ctx,out)&~1u);
                    guest_call(ctx,PSO3_Matrix_MulAccum3,out+8,g_u32(ctx,a)+8,g_u32(ctx,b)+8,g_u32(ctx,d)+8);
                }
                if(pass&&(flags&4)){
                    g_w32(ctx,out,g_u32(ctx,out)&~4u);
                    guest_call(ctx,PSO3_Matrix_MulAccum3,out+NJNODE_SCALE,g_u32(ctx,a)+NJNODE_SCALE,g_u32(ctx,b)+NJNODE_SCALE,g_u32(ctx,d)+NJNODE_SCALE);
                }
                if((pass?flags:g_u32(ctx,a+4))&0x10)guest_call(ctx,PSO3_ChrModel_TransformVertexBuffers);
            }
            for(u32 k=0;k<4;k++){u32 at=MORPH_STATE+MS_DEST_PTR+k*4;g_w32(ctx,at,g_u32(ctx,at)+8);}
        }
    }
    port_frame_leave(ctx,0x30);
}

static f64 morph_bits_float(CPUState* c,u32 at) {
    guest_call(c,PSO3_BitsToFloat,g_u32(c,at));return c->fpr[1];
}
static f64 morph_vertex_component(CPUState* c,u32 a,u32 b,u32 d) {
    f64 value=morph_bits_float(c,b);
    value=(f32)((f64)g_f32(c,MORPH_STATE+MS_WEIGHT_B)*value);
    f64 next=morph_bits_float(c,a);
    value=morph_fma(c,g_f32(c,MORPH_STATE+MS_WEIGHT_A),next,value);
    next=morph_bits_float(c,d);
    return morph_fma(c,g_f32(c,MORPH_STATE+MS_WEIGHT_D),next,value);
}

/** 80187F8C PSO3_ChrModel_TransformVertexBuffers (190 instructions).
 * Use the current global {destination,three source} node records to blend chunk
 * positions, normalize blended normals, and blend only the high weight halfword
 * while retaining the destination's low index. Unknown chunk types stop processing. */
void port_ChrModel_TransformVertexBuffers(CPUState* ctx) {
    /* Save r23..r31 and f31; walk the chunk lists of destination + three sources in lockstep. */
    u32 sp=morph_frame(ctx,0x70,23,0x3C);port_save_fpr(ctx,sp+0x60,31);
    f64 saved=ctx->fpr[31],paired=ctx->ps1[31];
    u32 ptr[4];
    for(u32 k=0;k<4;k++)ptr[k]=g_u32(ctx,g_u32(ctx,g_u32(ctx,g_u32(ctx,MORPH_STATE+MS_DEST_PTR+k*4))+4));
    for(u32 chunk=0;chunk<1000;chunk++){
        s32 extra=(s32)guest_call(ctx,PSO3_Map_TypeCode,g_u32(ctx,ptr[0])&0xFF);
        if(extra<0)break;
        u32 count=g_u32(ctx,ptr[0]+4)>>16;
        for(u32 k=0;k<4;k++)ptr[k]+=8;
        for(u32 i=0;i<count;i++){
            for(u32 j=0;j<3;j++){
                morph_float(ctx,1,morph_vertex_component(ctx,ptr[1],ptr[2],ptr[3]));
                g_w32(ctx,ptr[0],guest_call(ctx,PSO3_Math_FloatBits));
                for(u32 k=0;k<4;k++)ptr[k]+=4;
            }
            s32 remaining=extra;
            if(extra>=3){
                for(u32 j=0;j<3;j++)morph_store(ctx,sp+8+j*4,morph_vertex_component(ctx,ptr[1]+j*4,ptr[2]+j*4,ptr[3]+j*4));
                guest_call(ctx,PSO3_Nj_Vec3_Length_8038725C,sp+8);
                if(ctx->fpr[1]!=(f64)g_f32(ctx,GUEST_R2-POOL_F32_ZERO_N))guest_call(ctx,PSO3_Nj_Vec3_Normalize,sp+8);
                for(u32 j=0;j<3;j++){
                    morph_float(ctx,1,g_f32(ctx,sp+8+j*4));g_w32(ctx,ptr[0]+j*4,guest_call(ctx,PSO3_Math_FloatBits));
                }
                for(u32 k=0;k<4;k++)ptr[k]+=12;
                remaining-=3;
            }
            if(remaining>0){
                f64 value=(f32)((f64)g_f32(ctx,MORPH_STATE+MS_WEIGHT_B)*(g_u32(ctx,ptr[2])>>16));
                value=morph_fma(ctx,g_f32(ctx,MORPH_STATE+MS_WEIGHT_A),g_u32(ctx,ptr[1])>>16,value);
                value=morph_fma(ctx,g_f32(ctx,MORPH_STATE+MS_WEIGHT_D),g_u32(ctx,ptr[3])>>16,value);
                u64 bits=0;ppc_fctiw(ctx,value,true,&bits);
                g_w32(ctx,ptr[0],((u32)bits<<16)|(g_u32(ctx,ptr[0])&0xFFFF));
                for(u32 k=0;k<4;k++)ptr[k]+=4;
                remaining--;
            }
            if(remaining>0)for(u32 k=0;k<4;k++)ptr[k]+=(u32)remaining*4;
        }
    }
    ctx->fpr[31]=saved;ctx->ps1[31]=paired;ctx->gpr[3]=1;
    port_frame_leave(ctx,0x70);
}
