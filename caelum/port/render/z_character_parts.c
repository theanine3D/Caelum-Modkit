/* Character assembly recipes: separate body, head, hair/cap and texture names.
 * Checked against the PAL instructions and Ghidra decompilation. Registered in
 * zz_character_parts.rows after recorded PAL ports-off/on A/B (2026-11-03).
 * See pso_ep3_caelum_modkit_character_assembly.md for coverage and limits.
 * No filename pairing guesses. */
#include "port.h"

enum {
    CHR_TABLE = G_CHR_TABLE, CHR_TABLE_STRIDE = 0x2C,
    REQ_VISUAL = 0x38, REQ_FLAGS = 0x3C, REQ_SLOT = 0x40,
    REQ_BODY = 0x44, REQ_PARTS = 0x48, REQ_TABLE = 0x5C,
    VIS_HEAD = 0x3E, VIS_HAIR = 0x40,

    /* CharVisual (the player's look record): fields used when naming textures */
    VIS_HAIR_COLOR = 0x30,      /* s8 hair colour index, -1 = none */
    VIS_HAIR_FLAGS = 0x32,      /* u8, bit 0 set = no hair colour */
    VIS_COSTUME = 0x38,         /* s16 costume number, 0-based */
    VIS_SECTION_COLOR = 0x3A,   /* s16 section colour index */
    VIS_FACE = 0x3C,            /* s16 face index */

    /* class descriptor (CHR_TABLE entry) */
    DESC_COSTUME_COUNT = 0,     /* s16, > 0: costume digits are substituted */
    DESC_COLOR_COUNT = 2,       /* s16, > 0: section colour letter is substituted */
    DESC_FACE_COUNT = 4,        /* s16, > 0: face digit is substituted */
    DESC_HAIR_TEXTURES = 0x20,  /* table of texture name lists, indexed by hair */
    DESC_HEAD_TEXTURES = 0x24,  /* table of texture name lists, indexed by head */
    DESC_BODY_TEXTURES = 0x28,  /* body texture name list {names,count} */

    /* texture-name output block (0x16C bytes) */
    TEXOUT_NAMES = 4,           /* up to 8 names of 0x20 bytes */
    TEXOUT_ENTRIES = 0x104,     /* up to 8 NJS_TEXNAME entries of 12 bytes */
    TEXOUT_ENTRY_PTR = 0x164,   /* points at TEXOUT_ENTRIES */
    TEXOUT_ENTRY_COUNT = 0x168,
    TEX_NAME_SIZE = 0x20,
    TEX_NAME_LAST = 0x1F,       /* last name byte, forced to 0 (strncpy limit) */
    TEX_ENTRY_SIZE = 12,
    TEXENT_NAME = 0, TEXENT_ATTR = 4, TEXENT_ADDR = 8,

    /* character positions inside one texture name */
    TEXNAME_KIND = 4,           /* 'b' body, 'f' face, 't', 'c' hair colour */
    TEXNAME_COSTUME_TENS = 6,   /* costume number as two digits at +6/+7 */
    TEXNAME_COSTUME_ONES = 7,   /* for 'f' names this is the face digit */
    TEXNAME_COLOR = 8,          /* section or hair colour letter ('z' = none) */

    /* model request tables, relative to the REQ_TABLE pointer */
    MODELS_CAP = 0x14, MODELS_HAIR = 0x10, MODELS_HEAD = 0x18, MODELS_BODY = 0x1C,
    /* pending-bit masks and the request block built by chr_model_request */
    PENDING_CAP = 8, PENDING_HAIR = 0x10, PENDING_HEAD = 0x20, PENDING_BODY = 0x40,

    /* ChrPartLoader fields */
    LOADER_VISUAL = 4,
    LOADER_TEXSET_ACCESSORY = 0x54, LOADER_TEXSET_HEAD = 0x1C0, LOADER_TEXSET_BODY = 0x32C,
    LOADER_TEXLIST_ACCESSORY = 0x1B8, LOADER_TEXLIST_HEAD = 0x324, LOADER_TEXLIST_BODY = 0x490,
    LOADER_PARTS = 0x498,       /* hair, cap (+4), head (+8) model pointers */
    LOADER_BODY = 0x4A4,
    LOADER_REQUEST = 0x4A8,

    /* port_ChrPartLoader_Ctor stack: 8-word create request at sp+8 */
    STK_CREATE_REQ = 8,
    STK_CREATE_TEXLIST_BODY = 0x1C, STK_CREATE_TEXLIST_HEAD = 0x20,
    STK_CREATE_TEXLIST_ACCESSORY = 0x24,

    /* port_TChCrLoad_RequestModel stack: five-word request blocks */
    STK_REQ_BODY = 0x44, STK_REQ_CAP = 0x30, STK_REQ_HAIR = 0x1C, STK_REQ_HEAD = 8
};

/* Save r<first>..r31 at sp+offset like the game's prologue (stmw) and return sp. */
static u32 chr_frame(CPUState* ctx,u32 size,u32 first,u32 offset) {
    u32 sp=port_frame_enter(ctx,size);
    for(u32 r=first;r<32;r++)g_w32(ctx,sp+offset+(r-first)*4,ctx->gpr[r]);
    return sp;
}

/** 80186D74 PSO3_ChrCreate_BuildPartTextureNames (122 instructions).
 * Build up to eight texture names and NJS_TEXNAME entries from a template list.
 * r3 output (0x16C bytes), r4 visual, r5 class descriptor, r6 {names,count}.
 * Costume, skin, face and section colour substitute only the game's marked fields. */
void port_ChrCreate_BuildPartTextureNames(CPUState* ctx) {
    const u32 out=ctx->gpr[3],visual=ctx->gpr[4],desc=ctx->gpr[5],list=ctx->gpr[6];
    chr_frame(ctx,0x30,23,0xC);
    /* only lists of at most eight names fit in the output block */
    if(g_s32(ctx,list+4)<=8){
        g_w32(ctx,out+TEXOUT_ENTRY_PTR,out+TEXOUT_ENTRIES);
        g_w32(ctx,out+TEXOUT_ENTRY_COUNT,g_u32(ctx,list+4));
        u32 source=g_u32(ctx,list);
        for(s32 i=0;i<g_s32(ctx,list+4);i++,source+=4){
            const u32 name=out+TEXOUT_NAMES+(u32)i*TEX_NAME_SIZE,entry=out+TEXOUT_ENTRIES+(u32)i*TEX_ENTRY_SIZE;
            /* copy the template name, always NUL-terminated */
            guest_call(ctx,SDK_strlen,g_u32(ctx,source)); /* strlen: retained original call */
            guest_call(ctx,SDK_strncpy,name,g_u32(ctx,source),TEX_NAME_LAST);
            g_w8(ctx,name+TEX_NAME_LAST,0);
            s32 kind=g_s8(ctx,name+TEXNAME_KIND);
            /* costume number as two digits (body and 't' names, unless marked "00") */
            if(g_s16(ctx,desc+DESC_COSTUME_COUNT)>0 && (g_u8(ctx,name+TEXNAME_COSTUME_TENS)!='0'||g_u8(ctx,name+TEXNAME_COSTUME_ONES)!='0') && (kind=='b'||kind=='t')){
                s32 costume=g_s16(ctx,visual+VIS_COSTUME)+1,ten=costume/10;
                g_w8(ctx,name+TEXNAME_COSTUME_TENS,(u32)(ten+'0'));
                g_w8(ctx,name+TEXNAME_COSTUME_ONES,(u32)(costume-ten*10+'0'));
            }
            /* section colour letter (not for names already marked 'z') */
            if(g_s16(ctx,desc+DESC_COLOR_COUNT)>0 && g_u8(ctx,name+TEXNAME_COLOR)!='z' && (kind=='b'||kind=='f'||kind=='t'))
                g_w8(ctx,name+TEXNAME_COLOR,(u32)(g_s16(ctx,visual+VIS_SECTION_COLOR)+'a'));
            /* face digit for face names */
            if(g_s16(ctx,desc+DESC_FACE_COUNT)>0 && g_u8(ctx,name+TEXNAME_COSTUME_ONES)!='0' && g_u8(ctx,name+TEXNAME_KIND)=='f')
                g_w8(ctx,name+TEXNAME_COSTUME_ONES,(u32)(g_s16(ctx,visual+VIS_FACE)+'1'));
            /* hair colour letter, or 'z' when the visual has no hair colour */
            if(g_u8(ctx,name+TEXNAME_KIND)=='c')
                g_w8(ctx,name+TEXNAME_COLOR,(g_u8(ctx,visual+VIS_HAIR_FLAGS)&1)||g_s8(ctx,visual+VIS_HAIR_COLOR)==-1?'z':g_u8(ctx,visual+VIS_HAIR_COLOR)+'a');
            /* NJS_TEXNAME entry: name pointer, no attributes, no address yet */
            g_w32(ctx,entry+TEXENT_NAME,name);g_w32(ctx,entry+TEXENT_ADDR,0);g_w32(ctx,entry+TEXENT_ATTR,0);
        }
    }
    port_frame_leave(ctx,0x30);
}

/** 80186B40 PSO3_ChrCreate_GetPartTextureSets (66 instructions).
 * r3 accessory, r4 head, r5 body output sets; r6 visual. Select the effective
 * class descriptor, optional hair/head lists and the required body list. */
void port_ChrCreate_GetPartTextureSets(CPUState* ctx) {
    const u32 accessory=ctx->gpr[3],head=ctx->gpr[4],body=ctx->gpr[5],visual=ctx->gpr[6];
    chr_frame(ctx,0x20,27,0xC);
    /* class descriptor of the visual's effective costume */
    u32 type=guest_call(ctx,PSO3_CharVisual_GetEffectiveCostume,visual),desc=CHR_TABLE+type*CHR_TABLE_STRIDE;
    if(!guest_call(ctx,PSO3_Object_CheckTime)){
        g_w32(ctx,accessory,0);g_w32(ctx,head,0);g_w32(ctx,body,0);
    }else{
        /* accessory set is indexed by hair, head set by head; each is optional */
        const u32 outputs[2]={accessory,head},indices[2]={VIS_HAIR,VIS_HEAD},tables[2]={DESC_HAIR_TEXTURES,DESC_HEAD_TEXTURES};
        for(u32 i=0;i<2;i++){
            g_w32(ctx,outputs[i],0);
            u32 table=g_u32(ctx,desc+tables[i]);
            if(table){
                u32 names=g_u32(ctx,table+(u32)g_s16(ctx,visual+indices[i])*4);
                if(names){guest_call(ctx,PSO3_ChrCreate_BuildPartTextureNames,outputs[i],visual,desc,names);g_w32(ctx,outputs[i],1);}
            }
        }
        /* the body set is always built */
        guest_call(ctx,PSO3_ChrCreate_BuildPartTextureNames,body,visual,desc,g_u32(ctx,desc+DESC_BODY_TEXTURES));
        g_w32(ctx,body,1);
    }
    port_frame_leave(ctx,0x20);
}

/* Fill a request block {file name, target pointer, slot, pending mask, flags}
 * at local and queue it with the model factory. Returns the factory result. */
static u32 chr_model_request(CPUState* ctx,u32 self,u32 local,u32 filename,u32 target,u32 mask) {
    g_w32(ctx,local,filename);g_w32(ctx,local+4,target);
    g_w32(ctx,local+8,g_u32(ctx,self+REQ_SLOT));g_w32(ctx,local+12,mask);
    g_w32(ctx,local+16,g_u32(ctx,self+REQ_FLAGS));
    return guest_call(ctx,PSO3_TChCrLoadGmNjReq_New,self,local);
}

/** 80185564 PSO3_TChCrLoad_RequestModel (117 instructions).
 * r3 request: queue body, optional cap, optional hair and head in original order.
 * Output model pointers are cleared before each request. Missing optional models
 * clear pending bits 8/16; a failed factory stops the sequence immediately. */
void port_TChCrLoad_RequestModel(CPUState* ctx) {
    const u32 self=ctx->gpr[3],sp=chr_frame(ctx,0x60,30,0x58);
    guest_call(ctx,PSO3_TChCrLoadReq_GetSlotBuffer,g_u32(ctx,self+REQ_SLOT));
    /* body model: always requested */
    g_w32(ctx,g_u32(ctx,self+REQ_BODY),0);
    if(!chr_model_request(ctx,self,sp+STK_REQ_BODY,g_u32(ctx,g_u32(ctx,self+REQ_TABLE)+MODELS_BODY),g_u32(ctx,self+REQ_BODY),PENDING_BODY))
        goto done;
    s32 hair=g_s16(ctx,g_u32(ctx,self+REQ_VISUAL)+VIS_HAIR);
    /* cap model (parts +4): optional, else clear its pending bit */
    g_w32(ctx,g_u32(ctx,self+REQ_PARTS)+4,0);
    u32 table=g_u32(ctx,g_u32(ctx,self+REQ_TABLE)+MODELS_CAP),name=table?g_u32(ctx,table+(u32)hair*4):0;
    if(name){
        if(!chr_model_request(ctx,self,sp+STK_REQ_CAP,name,g_u32(ctx,self+REQ_PARTS)+4,PENDING_CAP))goto done;
    }else{
        u32 flags=g_u32(ctx,self+REQ_FLAGS);g_w32(ctx,flags,g_u32(ctx,flags)&~(u32)PENDING_CAP);
    }
    /* hair model (parts +0): optional, else clear its pending bit */
    g_w32(ctx,g_u32(ctx,self+REQ_PARTS),0);
    table=g_u32(ctx,g_u32(ctx,self+REQ_TABLE)+MODELS_HAIR);name=table?g_u32(ctx,table+(u32)hair*4):0;
    if(name){
        if(!chr_model_request(ctx,self,sp+STK_REQ_HAIR,name,g_u32(ctx,self+REQ_PARTS),PENDING_HAIR))goto done;
    }else{
        u32 flags=g_u32(ctx,self+REQ_FLAGS);g_w32(ctx,flags,g_u32(ctx,flags)&~(u32)PENDING_HAIR);
    }
    /* head model (parts +8): always requested, picked by the head index */
    g_w32(ctx,g_u32(ctx,self+REQ_PARTS)+8,0);
    table=g_u32(ctx,g_u32(ctx,self+REQ_TABLE)+MODELS_HEAD);
    name=g_u32(ctx,table+(u32)g_s16(ctx,g_u32(ctx,self+REQ_VISUAL)+VIS_HEAD)*4);
    chr_model_request(ctx,self,sp+STK_REQ_HEAD,name,g_u32(ctx,self+REQ_PARTS)+8,PENDING_HEAD);
done:
    port_frame_leave(ctx,0x60);
}

/** 80183FCC PSO3_ChrPartLoader_Ctor (55 instructions).
 * r3 loader, r4 owner, r5 visual, r6 arena/slot. Copy the visual, build three
 * texture sets and request models into +0x498 hair / +0x49C cap / +0x4A0 head /
 * +0x4A4 body. Texture lists: +0x1B8 accessory, +0x324 head, +0x490 body. */
void port_ChrPartLoader_Ctor(CPUState* ctx) {
    const u32 self=ctx->gpr[3],owner=ctx->gpr[4],visual=ctx->gpr[5],slot=ctx->gpr[6];
    const u32 sp=chr_frame(ctx,0x40,29,0x34);
    /* keep a copy of the visual inside the loader, then build the texture sets from it */
    guest_call(ctx,PSO3_CharVisual_Copy,self+LOADER_VISUAL,visual);
    g_w32(ctx,self+LOADER_REQUEST,0xFF);
    guest_call(ctx,PSO3_ChrCreate_GetPartTextureSets,self+LOADER_TEXSET_ACCESSORY,self+LOADER_TEXSET_HEAD,self+LOADER_TEXSET_BODY,self+LOADER_VISUAL);
    /* create request on the stack: visual, request word, slot, body and part outputs, then texture lists */
    const u32 args[8]={self+LOADER_VISUAL,self+LOADER_REQUEST,slot,self+LOADER_BODY,self+LOADER_PARTS,0,0,0};
    for(u32 i=0;i<8;i++)g_w32(ctx,sp+STK_CREATE_REQ+i*4,args[i]);
    if(g_u32(ctx,self+LOADER_TEXSET_BODY))g_w32(ctx,sp+STK_CREATE_TEXLIST_BODY,self+LOADER_TEXLIST_BODY);
    if(g_u32(ctx,self+LOADER_TEXSET_HEAD))g_w32(ctx,sp+STK_CREATE_TEXLIST_HEAD,self+LOADER_TEXLIST_HEAD);
    if(g_u32(ctx,self+LOADER_TEXSET_ACCESSORY))g_w32(ctx,sp+STK_CREATE_TEXLIST_ACCESSORY,self+LOADER_TEXLIST_ACCESSORY);
    g_w32(ctx,self,guest_call(ctx,PSO3_TChCrLoadReq_CreateWithAlloc,owner,sp+STK_CREATE_REQ));
    ctx->gpr[3]=self;port_frame_leave(ctx,0x40);
}
