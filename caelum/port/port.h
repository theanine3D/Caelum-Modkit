/* port.h - readable replacements of recompiled game functions, running INSIDE the recomp.
 *
 * This is the "core swap": a game function is rewritten by hand as readable C that works on the
 * game's own memory, and the host calls it in place of the recompiled original. Anything the
 * function calls that is not ported yet is still the recompiled code, reached with guest_call.
 * So functions can be replaced one at a time, in any order, and the game keeps running.
 *
 *   PSO_PORT=1   use every ported function (default: off - the recompiled originals run)
 *
 * How a port is proven: the game is deterministic from a save state, so a battle played with
 * PSO_PORT=1 must produce the same card log (PSO_CARDLOG) as the same battle without it -
 * tools/port_ab.py runs both and compares. A port that changes one hit, one HP value or one frame
 * shows up as a difference.
 *
 * Rules for a ported function (keep them, they are what makes the A/B test meaningful):
 *   - same inputs, same guest-memory writes, same callee calls IN THE SAME ORDER as the original
 *     (the callees send packets and draw random numbers);
 *   - arguments come from ctx->gpr[3..], the result goes to ctx->gpr[3];
 *   - only cross-chunk callers reach a hook (a caller in the same 16 KB chunk as the original
 *     still runs the recompiled body) - both then behave the same, so this is harmless.
 */
#ifndef PSO_PORT_H
#define PSO_PORT_H

#include "core/cpu.h"
#include "guest_names.h"   /* game function names (tools/port_names.py) */
#include "guest_data_names.h"   /* class vtables etc. (tools/port_data_names.py) */

/* ---- guest memory (big-endian), by guest address ---- */
static inline u8* g_ptr(CPUState* ctx, u32 a) { return ctx->ram + ((a | GC_RAM_BASE) - GC_RAM_BASE); }
static inline u32 g_u32(CPUState* ctx, u32 a) {
    const u8* p = g_ptr(ctx, a);
    return ((u32)p[0] << 24) | ((u32)p[1] << 16) | ((u32)p[2] << 8) | p[3];
}
static inline s32 g_s32(CPUState* ctx, u32 a) { return (s32)g_u32(ctx, a); }
static inline s32 g_s16(CPUState* ctx, u32 a) { const u8* p = g_ptr(ctx, a); return (int16_t)((p[0] << 8) | p[1]); }
static inline s32 g_s8(CPUState* ctx, u32 a) { return (int8_t)*g_ptr(ctx, a); }
static inline u32 g_u16(CPUState* ctx, u32 a) { const u8* p = g_ptr(ctx, a); return (u32)((p[0] << 8) | p[1]); }
static inline u32 g_u8(CPUState* ctx, u32 a) { return *g_ptr(ctx, a); }
static inline void g_w32(CPUState* ctx, u32 a, u32 v) {
    u8* p = g_ptr(ctx, a);
    p[0] = (u8)(v >> 24); p[1] = (u8)(v >> 16); p[2] = (u8)(v >> 8); p[3] = (u8)v;
}
static inline void g_w16(CPUState* ctx, u32 a, u32 v) { u8* p = g_ptr(ctx, a); p[0] = (u8)(v >> 8); p[1] = (u8)v; }
static inline void g_w8(CPUState* ctx, u32 a, u32 v) { *g_ptr(ctx, a) = (u8)v; }
static inline float g_f32(CPUState* ctx, u32 a) { union { u32 u; float f; } x; x.u = g_u32(ctx, a); return x.f; }
#define GUEST_R2 0x80587340u                    /* the game's float constant pool (register r2) */
#define GUEST_R13 0x80581F20u                   /* the game's small-data area (register r13): most global variables */
#define SMALL_DATA(off) (GUEST_R13 + (u32)(s32)(off))     /* a global at r13+off (port_bases.py) */
#define SMALL_DATA_BELOW(off) (GUEST_R13 - (u32)(off))    /* a global at r13-off */
#define CONST_POOL(off) (GUEST_R2 + (u32)(s32)(off))      /* a constant at r2+off */
#define CONST_POOL_BELOW(off) (GUEST_R2 - (u32)(off))     /* a constant at r2-off */
#include "pso_build.h"
/* the Ninja screen record (NJ_SCREEN): the height the viewport code reads is +6 in the PAL build and +8 in the NTSC-U build (+8 is the
 * display-copy height; the two are equal on NTSC video, they differ on PAL's 574-line mode) */
#define NJ_SCREEN_VIEW_H_OFF (PSO_THIS_BUILD == PSO_BUILD_NTSC ? 8 : 6)

/* ---- a stack frame for locals the callees get pointers to ----
 * A ported function that hands a callee the address of a local (a damage value, a packet under
 * construction) needs that local in GUEST memory. These open and close a frame on the game's own
 * stack exactly where the original function had its frame (size = its `stwu r1, -size(r1)`), so
 * the locals sit at the same addresses and the callees' frames below them too. */
/* The port wrapper (port.c, port_invoke) pre-writes the prologue words of a ported function that has
 * a row in generated/ports_frames.inc (back chain, saved LR, spilled callee-saved registers) at the addresses
 * the original's frame would have, WITHOUT moving r1 (a port reads stack-passed arguments relative
 * to the caller's r1). port_frame_enter with the same size then just moves r1 down onto that
 * frame. port_wf_* is the stack of port invocations (one record per active port). */
extern int port_wf_depth;
extern u32 port_wf_caller[32], port_wf_size[32];
extern unsigned char port_wf_made[32], port_wf_used[32];

static inline u32 port_frame_enter(CPUState* ctx, u32 size) {
    const int k = port_wf_depth - 1;
    const u32 caller_sp = ctx->gpr[1], sp = caller_sp - size;
    if (k >= 0 && port_wf_made[k] && !port_wf_used[k] && port_wf_size[k] == size && port_wf_caller[k] == caller_sp) {
        port_wf_used[k] = 1;                    /* the wrapper already wrote this frame's words */
        ctx->gpr[1] = sp;
        return sp;
    }
    g_w32(ctx, sp, caller_sp);                  /* the back chain */
    g_w32(ctx, caller_sp + 4, ctx->lr);         /* the return address, in the caller's frame */
    ctx->gpr[1] = sp;
    return sp;
}
static inline void port_frame_leave(CPUState* ctx, u32 size) {
    const int k = port_wf_depth - 1;
    if (k >= 0 && port_wf_used[k] && port_wf_size[k] == size && port_wf_caller[k] == ctx->gpr[1] + size)
        port_wf_used[k] = 0;
    ctx->gpr[1] += size;
}

/* the frame words of an original's FPR save: stfd at `at`, psq_st (both lanes as singles) at
 * at + 8 - a paired-single store writes 0 for a denormal (through mem_write32, so
 * the frame may be anywhere) */
static inline void port_save_fpr(CPUState* ctx, u32 at, u32 r) {
    union { f64 d; u64 u; } d = { ctx->fpr[r] };
    mem_write32(ctx, at, (u32)(d.u >> 32));
    mem_write32(ctx, at + 4, (u32)d.u);
    for (u32 lane = 0; lane < 2; lane++) {
        union { f32 f; u32 u; } s = { (f32)(lane ? ctx->ps1[r] : ctx->fpr[r]) };
        if ((s.u & 0x7F800000u) == 0 && (s.u & 0x007FFFFFu) != 0) s.u = 0;
        mem_write32(ctx, at + 8 + 4 * lane, s.u);
    }
}

/* signed division exactly as the recompiled `divw` does it: dividing by zero (or the one overflow
 * case) gives 0, or -1 for a negative dividend, instead of a host crash */
static inline s32 port_div(s32 a, s32 b) {
    if (b == 0 || ((u32)a == 0x80000000u && b == -1)) return a < 0 ? -1 : 0;
    return a / b;
}

/* ---- call a game function and return its r3 (host.c). Host hooks apply as for any cross-chunk
 * call: a ported callee runs its port, and the card log / shadow hooks see the call. ---- */
u32 host_guest_call(CPUState* ctx, u32 addr, int nargs, const u32* args);
int host_card_alias(int card);   /* modpack caelum_card_alias.txt: the stock card a new card borrows from, or 0 */
/* The deck editor's character list (TCDeckEdit_SubMenu_SelectChara) with the modpack's new Story Character cards
 * (runtime/story_char.h, caelum_story_chars.txt). A list index 0..23 is a stock character and answers exactly what the
 * DOL tables hold; 24 and up are the pack's new cards. Rows 24 and up of an open list live in an extra buffer.
 *   sc_list_count    how many list indices there are (24 without new cards)
 *   sc_list_card     the card id of a list index            (table 0x804245F0, s16)
 *   sc_list_tile     large portrait tile k (0..3) of an index (table 0x8041DDB8, the cardtex member)
 *   sc_list_sprite   the row strip's sprite of an index      (table 0x8041DFB8)
 *   sc_row_addr      where row `row` of the list keeps its list index (self + 0x28 + 4 * row for the first 24)
 *   sc_state_addr    where row `row` keeps its state word    (0x804F1980 + 4 * row for the first 24) */
u32 sc_list_count(CPUState* ctx);
u32 sc_list_card(CPUState* ctx, u32 index);
u32 sc_list_tile(CPUState* ctx, u32 index, u32 k);
int sc_portrait_tile(u32 member);   /* a cardtex member that is a large-portrait tile (drawn without the UV inset) */
u32 sc_list_sprite(CPUState* ctx, u32 index);
u32 sc_list_strip(CPUState* ctx, u32 index);    /* a new card's own strip: cardtex member + 1 (draw it with 80224E6C kind 3), else 0 */
u32 sc_row_addr(CPUState* ctx, u32 self, u32 row);
u32 sc_state_addr(CPUState* ctx, u32 self, u32 row);
#define GUEST_ARGS(...) (sizeof((u32[]){__VA_ARGS__}) / sizeof(u32)), (u32[]){__VA_ARGS__}
#define guest_call(ctx, addr, ...) host_guest_call((ctx), (addr), GUEST_ARGS(__VA_ARGS__))
/* call the ORIGINAL (recompiled) body of a ported function, skipping its port once - a port's
 * fallback for a case it does not handle */
u32 host_guest_call_original(CPUState* ctx, u32 addr, int nargs, const u32* args);
#define guest_call_original(ctx, addr, ...) host_guest_call_original((ctx), (addr), GUEST_ARGS(__VA_ARGS__))

/* ---- game rules from a modpack (runtime/game_rules_ext.h, caelum_game_rules.txt; -1 / 1 = the game's own) ---- */
int game_rules_pack_cards(int tier);          /* cards per pack after a win at rank tier 0..9, -1 = the game's table */
int game_rules_pack_loss(void);               /* cards per pack after a loss, -1 = the game's 2 */
int game_rules_starter(int i);                /* entry i of the new-save card list (0 past its end), -1 = the game's */
int game_rules_deck_check(void);              /* 0 = PSO3_Deck_Validate accepts every deck */
int game_rules_collection_check(void);        /* 0 = PSO3_CardCollection_Validate keeps every card */
int game_rules_catalog(s32* out, int max);    /* the deck editor's card order, -1 = the game's list */
int game_rules_sound_count(void);             /* sound-chat sounds after the game's 39 */
u32 game_rules_sound_id(int i);               /* the sound id of extra sound i */
u32 game_rules_sound_label(CPUState* ctx, int i);   /* guest address of extra sound i's label */

/* ---- the card catalog order (deck editor lists, category counts) ----
 * The game walks a fixed list of card ids at 0x8042A228 (s32 each, count at r2-0x3260); a pack's game rules may
 * give another order (catalog, game_rules_ext.h). A modpack's new cards (pso_ep3_new_cards.md) are in the card table
 * but not in that list, so Caelum appends every card id the loaded table has and the list lacks, ascending, up to
 * 0x2EF (the save's collection range). Returns the number written. */
static inline int card_catalog_ids(CPUState* ctx, s32* out, int max) {
    static unsigned char listed[0x2F1];
    int n = game_rules_catalog(out, max);
    for (unsigned i = 0; i < sizeof listed; i++) listed[i] = 0;
    if (n >= 0) {
        for (int i = 0; i < n; i++) listed[out[i]] = 1;   /* (the rules hold card ids 1..0x2EF) */
    } else {
        const s32 limit = g_s32(ctx, GUEST_R2 - 0x3260);
        n = 0;
        for (s32 i = 0; i < limit && n < max; i++) {
            const s32 id = g_s32(ctx, 0x8042A228u + (u32)i * 4);
            out[n++] = id;
            if (id >= 0 && id < 0x2F1) listed[id] = 1;
        }
    }
    for (s32 id = 1; id <= 0x2EF && n < max; id++)
        if (!listed[id] && guest_call(ctx, PSO3_CardTable_GetRecordById_8023D5C8, (u32)id) != 0) out[n++] = id;
    return n;
}

/* ---- the table of ported functions (port.c) ---- */
int port_on(void);
/* true = `address` is ported and was executed (registers hold its result; the caller returns to lr) */
bool port_dispatch(CPUState* ctx, u32 address);
void port_report(void);
/* count a branch of a ported function: the end-of-run report lists which paths a run exercised
 * (an A/B proof only covers the paths that ran). `tag` must be a string literal. */
void port_branch(const char* tag);

/* ---- the ported functions ---- */
void port_Combat_ApplyDamageModifiers(CPUState* ctx);        /* damage.c, original at 0x8024A940 */
void port_Card_ApplyOneHit(CPUState* ctx);                   /* damage.c, original at 0x8023792C */
void port_Card_ApplyDamage(CPUState* ctx);                   /* damage.c, original at 0x80237C14 */
void port_Card_GetDefense(CPUState* ctx);                    /* damage.c, original at 0x80236868 */
void port_Card_ComputeDamageComponents(CPUState* ctx);       /* damage.c, original at 0x8023638C */
void port_Combat_ApplyPowerOverrides(CPUState* ctx);         /* damage.c, original at 0x8024A61C */
void port_Combat_TryPreventLethal(CPUState* ctx);            /* damage.c, original at 0x802456E8 */
void port_Card_OnDestroyed(CPUState* ctx);                   /* damage.c, original at 0x802384B0 */
void port_Combat_ResolveInterceptor(CPUState* ctx);          /* intercept.c, original at 0x80244318 */
void port_Card_FindStatusSlot(CPUState* ctx);                /* status.c, original at 0x80236534 */
void port_Card_QueryStatusEffect(CPUState* ctx);             /* status.c, original at 0x80236614 */
void port_Card_SetHP(CPUState* ctx);                         /* card.c, original at 0x80236A64 */
void port_Team_SyncSharedHP(CPUState* ctx);                  /* card.c, original at 0x802369AC */
void port_Card_TickStatusEffects(CPUState* ctx);             /* status.c, original at 0x80238980 */
void port_Card_ComputeIncomingPower(CPUState* ctx);          /* attack.c, original at 0x80236D80 */
void port_Attack_Execute(CPUState* ctx);                     /* attack.c, original at 0x80237F78 */
void port_CardState_ClearGuardFlags(CPUState* ctx);          /* attack.c, original at 0x80238904 */
void port_Card_ComputeAttackPower(CPUState* ctx);            /* attack.c, original at 0x80236EE8 */
void port_Card_ApplyStatusSlot(CPUState* ctx);               /* status.c, original at 0x80236638 */
void port_Battle_RefreshAllCards(CPUState* ctx);             /* attack.c, original at 0x80236B04 */
void port_Battle_UpdateTargetableFlags(CPUState* ctx);       /* attack.c, original at 0x80236BA0 */
void port_Attack_Finalize(CPUState* ctx);                    /* attack.c, original at 0x80238220 */
void port_Attack_DeclareTargets(CPUState* ctx);              /* attack.c, original at 0x802382D4 */
void port_Card_SetHPAndMax(CPUState* ctx);                   /* card.c, original at 0x80236188 (PSO3_Object_Set20And1c) */
void port_Card_IsCombatant(CPUState* ctx);                   /* card.c, original at 0x80236194 (PSO3_Card_IsCombatant) */
void port_Card_RecordLossCounters(CPUState* ctx);            /* card.c, original at 0x802361D0 (PSO3_Card_RecordLossCounters) */
void port_Card_ResetAttackState(CPUState* ctx);              /* card.c, original at 0x802362CC (PSO3_Card_ResetAttackState) */
void port_Card_BeginTurn(CPUState* ctx);                     /* card.c, original at 0x80236300 (PSO3_CardAbility_ExecuteForTurnPlayer_Thunk) */
void port_Card_PrepareAndApply(CPUState* ctx);               /* card.c, original at 0x8023633C (PSO3_CardAbility_PrepareAndApply_Thunk) */
void port_Card_GetSide(CPUState* ctx);                       /* card.c, original at 0x8023636C (PSO3_Card_GetSide) */
void port_Card_IsSpecies15(CPUState* ctx);                   /* card.c, original at 0x80236374 (PSO3_Card_CheckSlot96Equals15) */
void port_Card_GetSession(CPUState* ctx);                    /* card.c, original at 0x802364D0 (PSO3_Card_GetSession) */
void port_Card_FindBestStatusSlot(CPUState* ctx);            /* status.c, original at 0x802364D8 (PSO3_Card_FindBestStatusSlot_BROKEN) */
void port_Card_ReplicateStatusSlots(CPUState* ctx);          /* replicate.c, original at 0x80237680 (PSO3_Card_ReplicateStatusSlots) */
void port_Card_ReplicateState(CPUState* ctx);                /* replicate.c, original at 0x80237794 (PSO3_Card_ReplicateState) */
void port_Card_SetField62(CPUState* ctx);                    /* card.c, original at 0x80238200 (PSO3_Object_SetField62) */
void port_Card_ClearFlags700(CPUState* ctx);                 /* card.c, original at 0x802387CC (PSO3_Object_Clear50Bits) */
void port_Card_ResolvePersistence(CPUState* ctx);            /* status.c, original at 0x802387DC (PSO3_CardAbility_ResolvePersistenceAndPower) */
void port_CardState_ResetAndRef(CPUState* ctx);              /* card.c, original at 0x80238A58 (PSO3_CardState_ResetAndRef) */
void port_Card_GetInstanceId(CPUState* ctx);                 /* card.c, original at 0x80238AB4 (PSO3_Card_GetInstanceId) */
void port_Card_Move(CPUState* ctx);                          /* move.c, original at 0x80238ABC (PSO3_Battle_SendCmd2CWithCost) */
void port_Card_CanMoveTo(CPUState* ctx);                     /* move.c, original at 0x80238C40 (PSO3_Card_CanMoveWithReachCopy) */
void port_LiveCard_FillCardEntry(CPUState* ctx);             /* card.c, original at 0x80238CF0 (PSO3_LiveCard_FillCardEntry) */
void port_Card_TestFlags(CPUState* ctx);                     /* card.c, original at 0x80238D7C (PSO3_Object_Mask50) */
void port_Card_GetPlayerSlot(CPUState* ctx);                 /* card.c, original at 0x80238D88 (PSO3_Card_GetPlayerSlot) */
void port_Card_GetDefRecord(CPUState* ctx);                  /* card.c, original at 0x80238D90 (PSO3_Card_GetDefRecord) */
void port_Card_GetMaxHP(CPUState* ctx);                      /* card.c, original at 0x80238D98 (PSO3_Card_GetMaxHP) */
void port_Card_GetHP(CPUState* ctx);                         /* card.c, original at 0x80238DA0 (PSO3_Card_GetHP) */
void port_Mem_Zero9C(CPUState* ctx);                         /* state.c, original at 0x8024E558 (PSO3_Mem_ZeroThunkM) */
void port_BattlePlayer_ComputeCardState(CPUState* ctx);      /* state.c, original at 0x801EC26C */
void port_Def_TestBits(CPUState* ctx);                       /* state.c, original at 0x8024E580 (PSO3_BitSet_Test) */
void port_Def_ClearBits(CPUState* ctx);                      /* state.c, original at 0x8024E598 (PSO3_Object_Clear8) */
void port_Def_SetBits(CPUState* ctx);                        /* state.c, original at 0x8024E5A8 (PSO3_Object_Or8) */
void port_Def_AddDefenseCard(CPUState* ctx);                 /* state.c, original at 0x8024E5B8 (PSO3_Card_AddTargetId) */
void port_Def_AddAttacker(CPUState* ctx);                    /* state.c, original at 0x8024E634 (PSO3_List_Append36Short2) */
void port_Def_ClearDefenseCards(CPUState* ctx);              /* state.c, original at 0x8024E668 (PSO3_Record_InitTargets) */
void port_Def_ClearAttackers(CPUState* ctx);                 /* state.c, original at 0x8024E698 (PSO3_Record_Init36Minus1B) */
void port_Def_ResetAndZero(CPUState* ctx);                   /* state.c, original at 0x8024E6C4 (PSO3_CardRef_ResetAndZero) */
void port_Def_Reset(CPUState* ctx);                          /* state.c, original at 0x8024E708 (PSO3_CardRef_Reset) */
void port_Atk_StampTurn(CPUState* ctx);                      /* state.c, original at 0x8024E758 (PSO3_Object_SetByte1b) */
void port_Atk_CanExecute(CPUState* ctx);                     /* state.c, original at 0x8024E78C (PSO3_Card_CanExecuteAttack) */
void port_Atk_TestBits(CPUState* ctx);                       /* state.c, original at 0x8024E7DC (PSO3_BitSet_TestAt24) */
void port_Atk_ClearBits(CPUState* ctx);                      /* state.c, original at 0x8024E7F4 (PSO3_BitSet_ClearAt24) */
void port_Atk_SetBits(CPUState* ctx);                        /* state.c, original at 0x8024E804 (PSO3_BitSet_SetAt24) */
void port_Atk_ClassifyAction(CPUState* ctx);                 /* state.c, original at 0x8024E814 (PSO3_Card_GetRecordByIdResolved_Thunk) */
void port_Atk_AddActionCard(CPUState* ctx);                  /* state.c, original at 0x8024E8B4 (PSO3_BitSet_SetAt24_Thunk) */
void port_Atk_AddTarget(CPUState* ctx);                      /* state.c, original at 0x8024E920 (PSO3_List_Append36Short) */
void port_Atk_ClearTargets(CPUState* ctx);                   /* state.c, original at 0x8024E954 (PSO3_Record_InitPlus28) */
void port_Atk_ZeroPower(CPUState* ctx);                      /* state.c, original at 0x8024E97C (PSO3_Card_ZeroAttackPowerBlock) */
void port_Atk_ResetAndZero(CPUState* ctx);                   /* state.c, original at 0x8024E9AC (PSO3_CardState_ResetAndZero) */
void port_Atk_Reset(CPUState* ctx);                          /* state.c, original at 0x8024E9E8 (PSO3_CardState_Reset) */
void port_BattlePkt_Init09(CPUState* ctx);                   /* rules.c, original at 0x802431B0 (PSO3_ActionCtx_PrepareExecWithGlobal) */
void port_Pose_Clear(CPUState* ctx);                         /* rules.c, original at 0x80243240 (PSO3_Struct_Clear3Bytes) */
void port_Rules_TestByte38(CPUState* ctx);                   /* rules.c, original at 0x80243254 (PSO3_Object_TestByte38) */
void port_Card_RenumberStatusSlots(CPUState* ctx);           /* rules.c, original at 0x8024326C (PSO3_Card_SortStatusSlotsByRank) */
void port_Card_GetBoardPose(CPUState* ctx);                  /* rules.c, original at 0x80243364 (PSO3_Card_GetBoardPose) */
void port_Card_IsStatusBlocked(CPUState* ctx);               /* rules.c, original at 0x8024346C (PSO3_Card_IsStatusBlocked) */
void port_Battle_ResolveCardRefOrReport(CPUState* ctx);      /* rules.c, original at 0x802436D4 (PSO3_Battle_ResolveCardRefOrReport) */
void port_Range_ResolveRangeId(CPUState* ctx);               /* rules.c, original at 0x8024376C (PSO3_Range_ResolveRangeId) */
void port_Card_RemoveEffectsFromSource(CPUState* ctx);       /* rules.c, original at 0x802437E8 (PSO3_CardAbility_RemoveEffect_Thunk) */
void port_Battle_RemoveEffectsFromSource(CPUState* ctx);     /* rules.c, original at 0x8024386C (PSO3_Session_GetStoryCharacterRecord) */
void port_Card_CheckDestroyed(CPUState* ctx);                /* rules.c, original at 0x80244110 (PSO3_Card_CheckDestroyed) */
void port_Battle_SendCardEvent7E(CPUState* ctx);             /* rules.c, original at 0x8024416C (PSO3_Battle_SendCardEvent7E) */
void port_Player_HasStatus48(CPUState* ctx);                 /* rules.c, original at 0x80244200 (PSO3_Player_HasDicePlusOneEffect) */
void port_Card_ShouldBeDestroyed(CPUState* ctx);             /* rules.c, original at 0x80244E64 (PSO3_Card_ShouldBeDestroyed) */
void port_StatusSlot_IsFromTrigger2021(CPUState* ctx);       /* rules.c, original at 0x8024506C (PSO3_Card_GetRecordByIdResolved_Thunk2) */
void port_CardAbility_NotifyEvent(CPUState* ctx);            /* rules.c, original at 0x80245F68 (PSO3_CardAbility_NotifyEvent) */
void port_CardAbility_BroadcastEvent(CPUState* ctx);         /* rules.c, original at 0x80245FE4 (PSO3_CardAbility_BroadcastEvent) */
void port_StatusSlot_Clear(CPUState* ctx);                   /* effects.c, original at 0x802391BC (PSO3_Struct10_Clear) */
void port_CardAbility_RemoveEffect(CPUState* ctx);           /* effects.c, original at 0x80243924 (PSO3_CardAbility_RemoveEffect) */
void port_Card_IsImmuneOnTeam(CPUState* ctx);                /* effects.c, original at 0x80243E18 (PSO3_Card_IsImmuneOnTeam) */
void port_Ability_ApplyMultiplierR(CPUState* ctx);           /* effects.c, original at 0x80244038 (PSO3_Ability_ApplyMultiplierR) */
void port_CardAbility_EvaluatePersistence(CPUState* ctx);    /* effects.c, original at 0x80244EDC (PSO3_CardAbility_EvaluatePersistence) */
void port_Card_ApplySlotDivisors(CPUState* ctx);             /* effects.c, original at 0x80245138 (PSO3_Card_ApplySlotDivisors) */
void port_Card_ApplySlotMultipliers(CPUState* ctx);          /* effects.c, original at 0x802451E0 (PSO3_Card_ApplySlotMultipliers) */
void port_Card_SweepLapsedEffects(CPUState* ctx);            /* effects.c, original at 0x80245278 (PSO3_Card_SweepLapsedEffects) */
void port_Battle_SweepAllLapsedEffects(CPUState* ctx);       /* effects.c, original at 0x80245370 (PSO3_Battle_SweepAllLapsedEffects) */
void port_CardAbility_PrepareAndApply(CPUState* ctx);        /* effects.c, original at 0x802454AC (PSO3_CardAbility_PrepareAndApply) */
void port_CardAbility_TurnEvents(CPUState* ctx);             /* effects.c, original at 0x80245570 (PSO3_CardAbility_ExecuteForTurnPlayerAlt) */
void port_Combat_ApplySupportBonus(CPUState* ctx);           /* effects.c, original at 0x80245914 (PSO3_Combat_ApplySupportBonus) */
void port_CardAbility_ApplySlotEffect(CPUState* ctx);        /* effects.c, original at 0x80245B48 (PSO3_CardAbility_ApplySlotEffect) */
void port_StatusSlot_GetAbility(CPUState* ctx);              /* effects.c, original at 0x80246088 (PSO3_Card_GetRecordByIdResolved_Thunk3) */
void port_CardEffect_NullifyVsSpecies(CPUState* ctx);        /* stats.c, original at 0x802460F0 (PSO3_CardEffect_NullifyVsSpecies) */
void port_StatusSlot_Copy(CPUState* ctx);                    /* stats.c, original at 0x802480D0 (PSO3_StatusSlot_Copy) */
void port_CardEffect_Apply_Thunk(CPUState* ctx);             /* stats.c, original at 0x8024813C (PSO3_CardEffect_Apply_Thunk) */
void port_Battle_SendCardStatsEvent(CPUState* ctx);          /* stats.c, original at 0x8024815C (PSO3_Battle_SendCardStatsEvent) */
void port_Card_NotifyStatChange(CPUState* ctx);              /* stats.c, original at 0x8024825C (PSO3_Card_NotifyStatChange) */
void port_Card_FindStatusSlotEx(CPUState* ctx);              /* stats.c, original at 0x802492E4 (PSO3_Card_FindStatusSlotEx) */
void port_StatusSlot_IsSourceSuppressed(CPUState* ctx);      /* stats.c, original at 0x802493FC (PSO3_StatusSlot_IsSourceSuppressed) */
void port_Card_HasStatusFromOtherSource(CPUState* ctx);      /* stats.c, original at 0x80249454 (PSO3_Card_HasStatusEffectFromOtherSource) */
void port_Battle_RecalcAtkLevel(CPUState* ctx);              /* stats.c, original at 0x8024A5A4 (PSO3_Battle_RecalcAtkLevel) */
void port_Card_GetOwnStoryCharacter(CPUState* ctx);          /* stats.c, original at 0x8024B170 (PSO3_Card_GetStoryCharacterForSession) */
void port_CardAbility_OnAttackDeclared(CPUState* ctx);       /* abilities.c, original at 0x80249928 (PSO3_CardAbility_Execute) */
void port_CardAbility_OnDestroyed(CPUState* ctx);            /* abilities.c, original at 0x8024AB2C (PSO3_CardAbility_ExecuteAndSendEvent7E) */
void port_Action_BuildDefense(CPUState* ctx);                /* abilities.c, original at 0x8024B058 (PSO3_ActionCtx_BuildRemappedPair) */
void port_Action_BuildAttack(CPUState* ctx);                 /* abilities.c, original at 0x8024B1A8 (PSO3_ActionCtx_BuildRemapped) */
void port_CardAbility_ApplyLinkStatuses(CPUState* ctx);      /* abilities.c, original at 0x8024B2A0 (PSO3_CardAbility_ApplyLinkStatuses) */
void port_CardAbility_FireEvent1(CPUState* ctx);             /* abilities.c, original at 0x8024B598 (PSO3_CardAbility_ApplyToStoryCharacter) */
void port_CardAbility_OnTurnPlayerAttack(CPUState* ctx);     /* abilities.c, original at 0x80249B1C (PSO3_CardAbility_ExecuteForTurnPlayer) */
void port_CardAbility_QueuedEvent0A(CPUState* ctx);          /* abilities.c, original at 0x80249D24 (PSO3_CardAbility_BroadcastEvent_Base0a) */
void port_CardAbility_QueuedEvent3D(CPUState* ctx);          /* abilities.c, original at 0x80249F34 (PSO3_CardAbility_BroadcastEvent_Base22) */
void port_CardAbility_AttackEvent03(CPUState* ctx);          /* abilities.c, original at 0x8024A244 (PSO3_CardAbility_ExecuteWithStatus) */
void port_CardAbility_AttackEvent02(CPUState* ctx);          /* abilities.c, original at 0x8024AC5C (PSO3_CardAbility_BroadcastEvent_Base02) */
void port_CardAbility_DefenseCardsEvent01(CPUState* ctx);    /* abilities.c, original at 0x8024AFA4 (PSO3_CardAbility_BroadcastEvent_Base01) */
void port_CardAbility_QueuedActionCards(CPUState* ctx);      /* abilities.c, original at 0x8024B380 (PSO3_CardAbility_BroadcastEvent_Queued01) */
void port_Float_Round(CPUState* ctx);                        /* magnitude.c, original at 0x802450E8 (PSO3_Float_Round) */
void port_Float_AddAndRound(CPUState* ctx);                  /* magnitude.c, original at 0x8024510C (PSO3_Float_AddAndRound) */
void port_Magnitude_NextToken(CPUState* ctx);                /* magnitude.c, original at 0x802494BC (PSO3_MagnitudeExpr_NextToken) */
void port_CardAbility_ParseMagnitude(CPUState* ctx);         /* magnitude.c, original at 0x80249690 (PSO3_CardAbility_ParseMagnitude) */
void port_CardAbility_RunTrigger(CPUState* ctx);            /* trigger.c, original at 0x8024CB78 (PSO3_CardAbility_ApplyAbnormalStatus) */
void port_Board_CountSameCardId(CPUState* ctx);              /* select.c, original at 0x8024D16C (PSO3_Board_CountSameCardId) */
void port_Board_MaxIncomingPower(CPUState* ctx);             /* select.c, original at 0x8024D218 (PSO3_Board_MaxChannelValue) */
void port_Board_CountPlayedWithEffect(CPUState* ctx);        /* select.c, original at 0x8024D308 (PSO3_Board_CountMatchingAllPlayers) */
void port_Card_CountPlayedWithEffect(CPUState* ctx);         /* select.c, original at 0x8024D3B8 (PSO3_CardCount_AttachedByAbilityOpcode) */
void port_Select_AllSetCards(CPUState* ctx);                 /* select.c, original at 0x8024D4F0 (PSO3_CardAbility_SelectAllBoardCards) */
void port_Select_DamagedByLastHit(CPUState* ctx);            /* select.c, original at 0x8024D57C (PSO3_CardAbility_SelectDamagedThisAttack) */
void port_Select_ByHPRange(CPUState* ctx);                   /* select.c, original at 0x8024D6A0 (PSO3_CardAbility_SelectByHPRange) */
void port_Select_WithoutPassThrough(CPUState* ctx);          /* select.c, original at 0x8024D78C (PSO3_CardAbility_SelectCardsWithoutPassThrough) */
void port_Select_WithPassThrough(CPUState* ctx);             /* select.c, original at 0x8024D874 (PSO3_CardAbility_SelectCardsWithPassThrough) */
void port_Select_ByStatus(CPUState* ctx);                    /* select.c, original at 0x8024D95C (PSO3_CardAbility_SelectByStatusEffect) */
void port_Select_Wounded(CPUState* ctx);                     /* select.c, original at 0x8024DBAC (PSO3_CardAbility_SelectWoundedCards) */
void port_Select_TeamSetCards(CPUState* ctx);                /* select.c, original at 0x8024DC98 (PSO3_CardAbility_SelectAlliedCreatures) */
void port_Select_TeamCards(CPUState* ctx);                   /* select.c, original at 0x8024DD58 (PSO3_CardAbility_SelectTeamCards) */
void port_Select_BySpecies(CPUState* ctx);                   /* select.c, original at 0x8024DE74 (PSO3_CardAbility_SelectBySpecies) */
void port_Select_StoryCharactersBySpecies(CPUState* ctx);    /* select.c, original at 0x8024DFB4 (PSO3_CardAbility_SelectSCsBySpecies) */
void port_Select_PlayerStoryCharacter(CPUState* ctx);        /* select.c, original at 0x8024E03C (PSO3_CardAbility_SelectPlayerSC) */
void port_Select_ActionCardIfType2or3(CPUState* ctx);        /* select.c, original at 0x8024E090 (PSO3_CardAbility_SelectTargetIfActionOrAssist) */
void port_Select_ActionCardWithHolder(CPUState* ctx);        /* select.c, original at 0x8024E110 (PSO3_CardAbility_SelectTargetPlusOwnerSC) */
void port_Select_ByCostRange(CPUState* ctx);                 /* select.c, original at 0x8024E1CC (PSO3_CardAbility_SelectByCostRange) */
void port_Select_KeepInRange(CPUState* ctx);                 /* select.c, original at 0x8024E284 (PSO3_CardAbility_FilterTargetsPostPass) */
void port_SC_LookupAffinityPair(CPUState* ctx);              /* select.c, original at 0x8024E3C4 (PSO3_SC_LookupAffinityPair) */
void port_CardAbility_BuildVariables(CPUState* ctx);         /* cond.c, original at 0x802483EC (PSO3_CardAbility_BuildVariables) */
void port_CardCond_Evaluate(CPUState* ctx);                  /* cond.c, original at 0x80248968 (PSO3_CardCond_Evaluate) */
void port_CardEffect_Apply(CPUState* ctx);                   /* effect_apply.c, original at 0x802461CC (PSO3_CardEffect_Apply) */
void port_Nj_CalcPoint(CPUState* ctx);            /* ninja.c, original at 0x80386F90 (PSO3_Nj_CalcPoint) */
void port_Nj_GetMatrix(CPUState* ctx);            /* ninja.c, original at 0x80386FE8 (PSO3_Nj_GetMatrix) */
void port_Nj_Scale(CPUState* ctx);                /* ninja.c, original at 0x803871E0 (PSO3_Nj_Scale) */
void port_Nj_UnitMatrix(CPUState* ctx);           /* ninja.c, original at 0x80387358 (PSO3_Nj_UnitMatrix) */
void port_Nj_RotateY(CPUState* ctx);              /* ninja.c, original at 0x80387898 (PSO3_Nj_RotateY) */
void port_Nj_RotateZ(CPUState* ctx);              /* ninja.c, original at 0x80387920 (PSO3_Nj_RotateZ) */
void port_Nj_SetMatrix(CPUState* ctx);            /* ninja.c, original at 0x803879A8 (PSO3_Nj_SetMatrix) */
void port_Nj_TranslateM(CPUState* ctx);           /* ninja.c, original at 0x80387CA8 (PSO3_Nj_TranslateM) */
void port_Nj_RotateX(CPUState* ctx);              /* ninja.c, original at 0x80387D2C (PSO3_Nj_RotateX) */
void port_Nj_MultiMatrix(CPUState* ctx);          /* ninja.c, original at 0x80387DB4 (PSO3_Nj_MultiMatrix) */
void port_Nj_PushMatrixFrom(CPUState* ctx);       /* ninja.c, original at 0x80387E78 (PSO3_Nj_PushMatrixFrom) */
void port_Nj_PopMatrixN(CPUState* ctx);           /* ninja.c, original at 0x80387EE0 (PSO3_Nj_PopMatrixN) */
void port_Nj_PushMatrix(CPUState* ctx);           /* ninja.c, original at 0x803881B4 (PSO3_Nj_PushMatrix) */
void port_Nj_PopMatrix(CPUState* ctx);            /* ninja.c, original at 0x80388200 (PSO3_Nj_PopMatrix) */
void port_Nj_ScaleV(CPUState* ctx);               /* ninja.c, original at 0x80388228 (PSO3_Nj_ScaleV) */
void port_Nj_Translate(CPUState* ctx);            /* ninja.c, original at 0x80388288 (PSO3_Nj_Translate) */
void port_Gx_Write3Floats(CPUState* ctx);         /* gxquad.c, original at 0x802D29B0 (PSO3_Gx_Write3Floats) */
void port_Gx_Write2Floats(CPUState* ctx);         /* gxquad.c, original at 0x802D2994 (PSO3_Gx_Write2Floats) */
void port_Gx_WriteWord(CPUState* ctx);            /* gxquad.c, original at 0x802D29A4 (PSO3_Gx_WriteWord) */
void port_Gx_DrawQuadList(CPUState* ctx);         /* gxquad.c, original at 0x802D1AD4 (PSO3_Gx_DrawQuadList) */
void port_TCFigureEffect_DrawQuad(CPUState* ctx); /* gxquad.c, original at 0x802D1DD8 (PSO3_TCFigureEffect_DrawQuad) */
void port_TCFigureEffect_DrawGradientQuad(CPUState* ctx); /* gxquad.c, original at 0x802D1C90 (PSO3_TCFigureEffect_DrawGradientQuad) */
void port_Nj_TranslateCore(CPUState* ctx);        /* ninja.c, original at 0x80387CD4 (PSO3_Nj_TranslateCore) */
void port_Nj_MatrixIdentityPS(CPUState* ctx);     /* ninja.c, original at 0x8038732C (PSO3_Nj_MatrixIdentityPS) */
void port_Nj_Sin(CPUState* ctx);                  /* ninja.c, original at 0x80384780 (PSO3_Nj_Sin) */
void port_Nj_Cos(CPUState* ctx);                  /* ninja.c, original at 0x8038479C (PSO3_Nj_Cos) */
void port_Nj_DrawSpriteQuad(CPUState* ctx);       /* ninja_draw.c, original at 0x8038D670 (PSO3_Nj_DrawSpriteQuad) */
void port_Nj_DrawModel(CPUState* ctx);            /* ninja_draw.c, original at 0x80389BF0 (PSO3_Nj_DrawModel) */
void port_Nj_DrawObject(CPUState* ctx);           /* ninja_draw.c, original at 0x80389B50 (PSO3_Nj_DrawObject) */
void port_Nj_SetVertexArrays(CPUState* ctx);      /* ninja_draw.c, original at 0x8038AAA0 (PSO3_Nj_SetVertexArrays) */
void port_Nj_DrawModelMeshes(CPUState* ctx);      /* ninja_model.c, original at 0x8038ABBC (PSO3_Nj_DrawModelMeshes) */
void port_Nj_LoadMatricesToGX(CPUState* ctx);     /* ninja_model.c, original at 0x8038AEC8 (PSO3_Nj_LoadMatricesToGX) */
void port_Nj_BeginModelBatch(CPUState* ctx);      /* ninja_model.c, original at 0x8038992C (PSO3_Nj_BeginModelBatch) */
void port_Nj_FlushModelBatch(CPUState* ctx);      /* ninja_model.c, original at 0x80389AA4 (PSO3_Nj_FlushModelBatch) */
void port_Nj_FlushBatchIfAny(CPUState* ctx);      /* ninja_model.c, original at 0x80389A70 (unnamed 80389A70: flush the batch if any) */
void port_Nj_DrawObjectNodeCB(CPUState* ctx);     /* ninja_model.c, original at 0x80389BC8 (PSO3_Nj_DrawObjectNodeCB) */
void port_Nj_DrawBegin(CPUState* ctx);            /* ninja_model.c, original at 0x8038AD5C (unnamed 8038AD5C: begin a model draw) */
void port_Nj_DrawEnd(CPUState* ctx);              /* ninja_model.c, original at 0x8038AE50 (unnamed 8038AE50: end a model draw) */
void port_Nj_ApplyMeshMaterial(CPUState* ctx);    /* ninja_material.c, original at 0x8038A4F8 (PSO3_Nj_ApplyMeshMaterial) */
void port_Nj_Draw2DSprites(CPUState* ctx);        /* ninja_2d.c, original at 0x8039190C (PSO3_Nj_Draw2DSprites) */
void port_Nj_Load2DScreenMatrix(CPUState* ctx);   /* ninja_2d.c, original at 0x80391318 (PSO3_Nj_Load2DScreenMatrix) */
void port_Nj_Set2DVertexFormat(CPUState* ctx);    /* ninja_2d.c, original at 0x80391630 (PSO3_Nj_Set2DVertexFormat) */
void port_Nj_Begin2DOpaque(CPUState* ctx);        /* ninja_2d.c, original at 0x80391468 (PSO3_Nj_Begin2DOpaque) */
void port_Nj_Begin2DBlend(CPUState* ctx);         /* ninja_2d.c, original at 0x8039148C (PSO3_Nj_Begin2DBlend) */
void port_Nj_FogSetEnabled1(CPUState* ctx);       /* ninja_2d.c, original at 0x80391218 (PSO3_Nj_FogSetEnabled1) */
void port_Nj_FogSetEnabled0(CPUState* ctx);       /* ninja_2d.c, original at 0x80391224 (PSO3_Nj_FogSetEnabled0) */
void port_Nj_FogSetColor(CPUState* ctx);          /* ninja_2d.c, original at 0x80391230 (PSO3_Nj_FogSetColor) */
void port_Nj_FogSetRange(CPUState* ctx);          /* ninja_2d.c, original at 0x80391264 (PSO3_Nj_FogSetRange) */
void port_Nj_FogSetMode(CPUState* ctx);           /* ninja_2d.c, original at 0x80391270 (PSO3_Nj_FogSetMode) */
void port_Nj_FogApply(CPUState* ctx);             /* ninja_2d.c, original at 0x80391278 (PSO3_Nj_FogApply) */
void port_Nj_QueueModel(CPUState* ctx);           /* ninja_model.c, original at 0x80389950 (PSO3_Nj_QueueModel) */
void port_Nj_CacheSync(CPUState* ctx);            /* ninja_model.c, original at 0x8038AB78 (Nj_unnamed_8038AB78) */
void port_Nj_MatLookup(CPUState* ctx);            /* ninja_model.c, original at 0x80389C40 (Nj_unnamed_80389C40) */
void port_Nj_SetRotation(CPUState* ctx);          /* ninja_model.c, original at 0x8038B0F0 (Nj_unnamed_8038B0F0) */
void port_Nj_TransformObjectTree(CPUState* ctx);  /* ninja_model.c, original at 0x8038B140 (PSO3_Nj_TransformObjectTree) */
void port_Nj_ApplyBlendMode(CPUState* ctx);       /* ninja_2d.c, original at 0x8038B494 (PSO3_Nj_ApplyBlendMode) */
void port_Nj_2DOpaqueState(CPUState* ctx);        /* ninja_2d.c, original at 0x80391420 (Nj_unnamed_80391420) */
void port_Nj_2DBlendState(CPUState* ctx);         /* ninja_2d.c, original at 0x80391444 (Nj_unnamed_80391444) */
void port_Nj_2DOpaqueSetup(CPUState* ctx);        /* ninja_2d.c, original at 0x80391748 (Nj_unnamed_80391748) */
void port_Nj_2DBlendSetup(CPUState* ctx);         /* ninja_2d.c, original at 0x8039176C (Nj_unnamed_8039176C) */
void port_Nj_2DFormatUntextured(CPUState* ctx);   /* ninja_2d.c, original at 0x803915B8 (Nj_unnamed_803915B8) */
void port_Nj_2DChannels(CPUState* ctx);           /* ninja_2d.c, original at 0x803916D0 (Nj_unnamed_803916D0) */
void port_Nj_2DTevUntextured(CPUState* ctx);      /* ninja_2d.c, original at 0x80391790 (Nj_unnamed_80391790) */
void port_Nj_2DTev(CPUState* ctx);                /* ninja_2d.c, original at 0x803917D4 (Nj_unnamed_803917D4) */
void port_Nj_2DNoTexGen(CPUState* ctx);           /* ninja_2d.c, original at 0x803918A8 (Nj_unnamed_803918A8) */
void port_Nj_2DTexGen(CPUState* ctx);             /* ninja_2d.c, original at 0x803918CC (Nj_unnamed_803918CC) */
void port_Nj_MatVtxAttrFmt(CPUState* ctx);        /* ninja_matcmd.c, original at 0x8038A284 (Nj_unnamed_8038A284) */
void port_Nj_Field2(CPUState* ctx);               /* ninja_matcmd.c, original at 0x80389C30 (Nj_unnamed_80389C30) */
void port_Nj_MatVtxDesc(CPUState* ctx);           /* ninja_matcmd.c, original at 0x80389C7C (Nj_unnamed_80389C7C) */
void port_Nj_MatChannel(CPUState* ctx);           /* ninja_matcmd.c, original at 0x80389D08 (Nj_unnamed_80389D08) */
void port_Nj_MatCounts(CPUState* ctx);            /* ninja_matcmd.c, original at 0x80389E14 (Nj_unnamed_80389E14) */
void port_Nj_MatBlend(CPUState* ctx);             /* ninja_matcmd.c, original at 0x8038A254 (Nj_unnamed_8038A254) */
void port_Nj_MatColour(CPUState* ctx);            /* ninja_matcmd.c, original at 0x8038A080 (Nj_unnamed_8038A080) */
void port_Nj_MatColour2(CPUState* ctx);           /* ninja_matcmd.c, original at 0x8038A1D4 (Nj_unnamed_8038A1D4) */
void port_Nj_MatColour3(CPUState* ctx);           /* ninja_matcmd.c, original at 0x8038A214 (Nj_unnamed_8038A214) */
void port_Nj_MatTexture(CPUState* ctx);           /* ninja_matcmd.c, original at 0x8038A2F8 (Nj_unnamed_8038A2F8) */
void port_Nj_MatTevStage(CPUState* ctx);          /* ninja_matcmd.c, original at 0x8038A350 (Nj_unnamed_8038A350) */
void port_Nj_MatTexGen(CPUState* ctx);            /* ninja_matcmd.c, original at 0x8038A424 (Nj_unnamed_8038A424) */
void port_Nj_RotateXYZ(CPUState* ctx);            /* ninja.c, original at 0x80388080 (PSO3_Nj_RotateXYZ) */
void port_Nj_InvertMatrix(CPUState* ctx);         /* ninja.c, original at 0x8038706C (PSO3_Nj_InvertMatrix) */
void port_Nj_CurrentToColumnMajor(CPUState* ctx); /* ninja.c, original at 0x803910DC (Nj_unnamed_803910DC) */
void port_Nj_LoadTexNum(CPUState* ctx);           /* ninja_state.c, original at 0x80390FF8 (PSO3_Nj_LoadTexNum) */
void port_Nj_SetSpriteTexAndColor(CPUState* ctx); /* ninja_state.c, original at 0x8038D904 (PSO3_Nj_SetSpriteTexAndColor) */
void port_Nj_SetColorARGB(CPUState* ctx);         /* ninja_state.c, original at 0x8038D954 (PSO3_Nj_SetColorARGB) */
void port_Nj_Begin2D(CPUState* ctx);              /* ninja_state.c, original at 0x8038D610 (PSO3_Nj_Begin2D) */
void port_Nj_End2D(CPUState* ctx);                /* ninja_state.c, original at 0x8038D650 (PSO3_Nj_End2D) */
void port_Nj_SetConstantAttr(CPUState* ctx);      /* ninja_state.c, original at 0x8038D51C (PSO3_Nj_SetConstantAttr) */
void port_Nj_SetConstantMaterial(CPUState* ctx);  /* ninja_state.c, original at 0x8038D528 (PSO3_Nj_SetConstantMaterial) */
void port_Nj_ColorBlendingMode(CPUState* ctx);    /* ninja_state.c, original at 0x8038B390 (PSO3_Nj_ColorBlendingMode) */
void port_Nj_SetLightAmbient(CPUState* ctx);      /* ninja_state.c, original at 0x8038DA0C (PSO3_Nj_SetLightAmbient) */
void port_Nj_SetLightColor(CPUState* ctx);        /* ninja_state.c, original at 0x8038DBA8 (PSO3_Nj_SetLightColor) */
void port_Nj_SetLightVector(CPUState* ctx);       /* ninja_state.c, original at 0x8038DC78 (PSO3_Nj_SetLightVector) */
void port_Nj_LoadLight(CPUState* ctx);            /* ninja_state.c, original at 0x8038DD3C (PSO3_Nj_LoadLight) */
void port_Nj_CalcPoints(CPUState* ctx);           /* ninja.c, original at 0x80386FBC (PSO3_Nj_CalcPoints) */
void port_Nj_CalcVector(CPUState* ctx);           /* ninja.c, original at 0x80387438 (PSO3_Nj_CalcVector) */
void port_Nj_MultiMatrixPre(CPUState* ctx);       /* ninja.c, original at 0x80387DF0 (PSO3_Nj_MultiMatrixPre) */
void port_Nj_TranslateV(CPUState* ctx);           /* ninja.c, original at 0x80387300 (PSO3_Nj_TranslateV) */
void port_Nj_CalcPointCur(CPUState* ctx);         /* ninja.c, original at 0x80387F0C (PSO3_Nj_CalcPointCur) */
void port_Nj_CalcVectorCur(CPUState* ctx);        /* ninja.c, original at 0x80388018 (PSO3_Nj_CalcVectorCur) */
void port_Nj_ApplyViewport(CPUState* ctx);        /* ninja_state.c, original at 0x8038B558 (PSO3_Nj_ApplyViewport) */
void port_Nj_AlphaRef(CPUState* ctx);             /* ninja_state.c, original at 0x80392DB0 (Nj_unnamed_80392DB0) */
void port_Nj_EnvMapBegin(CPUState* ctx);          /* ninja_state.c, original at 0x80393774 (PSO3_Nj_EnvMapBegin) */
void port_Nj_EnvMapEnd(CPUState* ctx);            /* ninja_state.c, original at 0x80393888 (PSO3_Nj_EnvMapEnd) */
void port_Nj_Vec3_Add(CPUState* ctx);             /* ninja.c, original at 0x80386F6C (PSO3_Nj_Vec3_Add) */
void port_Nj_Vec3_Sub(CPUState* ctx);             /* ninja.c, original at 0x803879F4 (PSO3_Nj_Vec3_Sub) */
void port_Nj_Vec3_Dot(CPUState* ctx);             /* ninja.c, original at 0x80387044 (PSO3_Nj_Vec3_Dot) */
void port_Nj_Vec3_LengthSq(CPUState* ctx);        /* ninja.c, original at 0x80387384 (PSO3_Nj_Vec3_LengthSq) */
void port_Nj_Vec3_Length(CPUState* ctx);          /* ninja.c, original at 0x8038725C (PSO3_Nj_Vec3_Length) */
void port_Nj_Vec3_Normalize(CPUState* ctx);       /* ninja.c, original at 0x80387E3C (PSO3_Nj_Vec3_Normalize) */
void port_Nj_DrawObjectEnvMap(CPUState* ctx);     /* ninja_state.c, original at 0x80393ADC (PSO3_Nj_DrawObjectEnvMap) */
void port_Nj_DrawIndexedStrips(CPUState* ctx);    /* ninja_state.c, original at 0x80393B1C (PSO3_Nj_DrawIndexedStrips) */
void port_Nj_SetTexList(CPUState* ctx);           /* ninja_state.c, original at 0x80388E20 (PSO3_Nj_SetTexList) */
void port_Nj_SetTextureNum(CPUState* ctx);        /* ninja_state.c, original at 0x80388E3C (PSO3_Nj_SetTextureNum) */
void port_Nj_SetTextureInfo(CPUState* ctx);       /* ninja_state.c, original at 0x8038888C (PSO3_Nj_SetTextureInfo) */
void port_Nj_SetTextureName(CPUState* ctx);       /* ninja_state.c, original at 0x803888A0 (PSO3_Nj_SetTextureName) */
void port_Nj_MotionRotAltInterpOn(CPUState* ctx); /* ninja_state.c, original at 0x80393FE4 (PSO3_Nj_MotionRotAltInterpOn) */
void port_Nj_MotionRotAltInterpOff(CPUState* ctx); /* ninja_state.c, original at 0x80393FF0 (PSO3_Nj_MotionRotAltInterpOff) */
void port_Nj_ProjectToScreen(CPUState* ctx);      /* ninja_draw.c, original at 0x803873A0 (PSO3_Nj_ProjectToScreen) */
void port_Nj_DrawMotionNode(CPUState* ctx);       /* ninja_draw.c, original at 0x8038B060 (PSO3_Nj_DrawMotionNode) */
void port_Nj_DrawMotion(CPUState* ctx);           /* ninja_draw.c, original at 0x8038AFF0 (PSO3_Nj_DrawMotion) */
void port_Nj_DrawMotionEnvMap(CPUState* ctx);     /* ninja_draw.c, original at 0x80393F14 (PSO3_Nj_DrawMotionEnvMap) */
void port_Nj_EndFrameCopyDisp(CPUState* ctx);     /* ninja_state.c, original at 0x8038B624 (PSO3_Nj_EndFrameCopyDisp) */
void port_Nj_Control3D(CPUState* ctx);            /* ninja_state.c, original at 0x8038D514 (PSO3_Nj_Control3D) */
void port_Nj_SetPrintSize(CPUState* ctx);         /* ninja_state.c, original at 0x803864DC (PSO3_Nj_SetPrintSize) */
void port_Nj_SetPrintColor(CPUState* ctx);        /* ninja_state.c, original at 0x80386508 (PSO3_Nj_SetPrintColor) */
void port_Nj_MemCopy(CPUState* ctx);              /* ninja_state.c, original at 0x8038CED4 (PSO3_Nj_MemCopy) */
void port_Nj_Vec3_Distance(CPUState* ctx);        /* ninja.c, original at 0x803906A8 (PSO3_Nj_Vec3_Distance) */
void port_gjLight_CheckId(CPUState* ctx);         /* ninja_state.c, original at 0x8038D9C4 (PSO3_gjLight_CheckId) */
void port_SysHeap_Alloc(CPUState* ctx);           /* ninja_state.c, original at 0x8038CF94 (PSO3_SysHeap_Alloc) */
void port_SysHeap_Free(CPUState* ctx);            /* ninja_state.c, original at 0x8038CFEC (PSO3_SysHeap_Free) */
void port_Nj_ReleaseTexture(CPUState* ctx);       /* ninja_state.c, original at 0x803887F4 (PSO3_Nj_ReleaseTexture) */
void port_nuReLoadTexture(CPUState* ctx);         /* ninja_state.c, original at 0x80391150 (nuReLoadTexture) */
void port_Njtl_BuildTextureTable(CPUState* ctx);  /* ninja_state.c, original at 0x8038C524 (PSO3_Njtl_BuildTextureTable) */
void port_CHNK_MemoryAssert(CPUState* ctx);       /* ninja_state.c, original at 0x803938F4 (CHNK_MemoryAssert) */
void port_Gvr_UploadToGX(CPUState* ctx);          /* ninja_state.c, original at 0x8038C7E0 (PSO3_Gvr_UploadToGX) */
void port_GVR_LoadFile(CPUState* ctx);            /* ninja_state.c, original at 0x8038BEE0 (GVR_LoadFile) */
void port_Nj_ParseChunk(CPUState* ctx);           /* ninja_state.c, original at 0x8038CA84 (PSO3_Nj_ParseChunk) */
void port_Nj_EnvMapPolygons(CPUState* ctx);       /* ninja_state.c, original at 0x803931AC (Nj_unnamed_803931AC) */
void port_Nj_EnvMapStrips(CPUState* ctx);         /* ninja_state.c, original at 0x8039292C (Nj_unnamed_8039292C) */
void port_Nj_EnvMapStripsSkip(CPUState* ctx);     /* ninja_state.c, original at 0x80393C00 (Nj_unnamed_80393C00) */
void port_Nj_EnvMapStripsUV(CPUState* ctx);       /* ninja_state.c, original at 0x80392794 (Nj_unnamed_80392794) */
void port_Nj_EnvMapStripsColourUV(CPUState* ctx); /* ninja_state.c, original at 0x803948BC (Nj_unnamed_803948BC) */
void port_Nj_EnvMapBlendCmd(CPUState* ctx);       /* ninja_state.c, original at 0x80392B74 (Nj_unnamed_80392B74) */
void port_Nj_EnvMapTextureCmd(CPUState* ctx);     /* ninja_state.c, original at 0x80392B8C (Nj_unnamed_80392B8C) */
void port_Nj_EnvMapTevUntextured(CPUState* ctx);  /* ninja_state.c, original at 0x80392C18 (Nj_unnamed_80392C18) */
void port_Nj_EnvMapTevTextured(CPUState* ctx);    /* ninja_state.c, original at 0x80392C64 (Nj_unnamed_80392C64) */
void port_Nj_EnvMapChannels(CPUState* ctx);       /* ninja_state.c, original at 0x80392CE4 (Nj_unnamed_80392CE4) */
void port_Nj_EnvMapBlendState(CPUState* ctx);     /* ninja_state.c, original at 0x80392DE4 (Nj_unnamed_80392DE4) */
void port_Nj_EnvMapColourCmd(CPUState* ctx);      /* ninja_state.c, original at 0x80392A28 (Nj_unnamed_80392A28) */
void port_Nj_Emit2DProjected(CPUState* ctx);      /* ninja_state.c, original at 0x80391E34 (Nj_unnamed_80391E34) */
void port_Nj_Emit2DProjectedUV(CPUState* ctx);    /* ninja_state.c, original at 0x80391FD8 (Nj_unnamed_80391FD8) */
void port_Nj_Emit2DUV(CPUState* ctx);             /* ninja_state.c, original at 0x80391C84 (Nj_unnamed_80391C84) */
void port_Nj_Draw2DStripTextured(CPUState* ctx);  /* ninja_state.c, original at 0x80391A78 (Nj_unnamed_80391A78) */
void port_Nj_Emit2DColour(CPUState* ctx);         /* ninja_state.c, original at 0x8038DDF8 (Nj_unnamed_8038DDF8) */
void port_Nj_DrawSpriteQuadProjected(CPUState* ctx);/* ninja_state.c, original at 0x8038D7B0 (Nj_unnamed_8038D7B0) */
void port_Nj_2DLoadTexture(CPUState* ctx);        /* ninja_state.c, original at 0x803914B4 (Nj_unnamed_803914B4) */
void port_GX_Position3f32(CPUState* ctx);         /* gxquad.c, original at 0x800FBE68 (PSO3_GX_Position3f32) */
void port_GX_WriteFifo32(CPUState* ctx);          /* gxquad.c, original at 0x800FBE5C (PSO3_GX_WriteFifo32) */
void port_Gx_Write2FloatsAlt5(CPUState* ctx);     /* gxquad.c, original at 0x800FC1E4 (PSO3_Gx_Write2FloatsAlt5) */
void port_Struct_CopyWord(CPUState* ctx);         /* gxquad.c, original at 0x800FC1F4 (PSO3_Struct_CopyWord) */
void port_Global_Set7a58_C(CPUState* ctx);        /* gxquad.c, original at 0x800FBF78 (PSO3_Global_Set7a58_C) */
void port_Vec2_Copy(CPUState* ctx);               /* gxquad.c, original at 0x8002AE98 (PSO3_Vec2_Copy) */
void port_Gfx_DrawLineStrip2D(CPUState* ctx);     /* gxquad.c, original at 0x800FBD6C (PSO3_Gfx_DrawLineStrip2D) */
void port_Gfx_DrawLines3D(CPUState* ctx);         /* gxquad.c, original at 0x800FBE7C (PSO3_Gfx_DrawLines3D) */
void port_Gfx_DrawColoredStrip2D(CPUState* ctx);  /* gxquad.c, original at 0x800FC024 (PSO3_Gfx_DrawColoredStrip2D) */
void port_Gfx_DrawTriStrip(CPUState* ctx);        /* gxquad.c, original at 0x800FC200 (PSO3_Gfx_DrawTriStrip) */
void port_Nj_DrawWithSetup(CPUState* ctx);        /* gxquad.c, original at 0x800FBD24 (PSO3_Nj_DrawWithSetup) */
void port_ScreenFlash_Draw(CPUState* ctx);        /* gxquad.c, original at 0x801BC2AC (PSO3_ScreenFlash_Draw) */
void port_Nj_2DUntexturedBegin(CPUState* ctx);    /* ninja_state.c, original at 0x80391F78 (Nj_unnamed_80391F78) */
void port_Nj_2DTexturedBegin(CPUState* ctx);      /* ninja_state.c, original at 0x8039214C (Nj_unnamed_8039214C) */
void port_Nj_2DEnd(CPUState* ctx);                /* ninja_state.c, original at 0x80391E14 (Nj_unnamed_80391E14) */
void port_Nj_LoadCurrentPosMtx(CPUState* ctx);    /* ninja_state.c, original at 0x803913F8 (Nj_unnamed_803913F8) */
void port_Nj_SetTextureById(CPUState* ctx);       /* ninja_state.c, original at 0x80389408 (Nj_unnamed_80389408) */
void port_Gx_Write3FloatsAlt3(CPUState* ctx);     /* gxquad.c, original at 0x80251D94 (PSO3_Gx_Write3FloatsAlt3) */
void port_Gx_Write2FloatsAlt3(CPUState* ctx);     /* gxquad.c, original at 0x80251D84 (PSO3_Gx_Write2FloatsAlt3) */
void port_AeSprite_DrawQuad(CPUState* ctx);       /* gxquad.c, original at 0x80251894 (PSO3_AeSprite_DrawQuad) */
void port_Gx_Write2FloatsAlt6(CPUState* ctx);     /* gxquad.c, original at 0x80032000 (PSO3_Gx_Write2FloatsAlt6) */
void port_Gx_WriteWordD(CPUState* ctx);           /* gxquad.c, original at 0x80032010 (PSO3_Gx_WriteWordD) */
void port_Gx_Write3FloatsAlt5(CPUState* ctx);     /* gxquad.c, original at 0x8003201C (PSO3_Gx_Write3FloatsAlt5) */
void port_Gx_Setup2DTexturedBlendState(CPUState* ctx);/* gxquad.c, original at 0x80032174 (PSO3_Gx_Setup2DTexturedBlendState) */
void port_Gx_DrawFramebufferTexQuad(CPUState* ctx);/* gxquad.c, original at 0x800323E0 (PSO3_Gx_DrawFramebufferTexQuad) */
void port_Ui_DrawProjectedOverlay(CPUState* ctx); /* gxquad.c, original at 0x80251554 (PSO3_Ui_DrawProjectedOverlay) */
void port_Gx_WriteWordC(CPUState* ctx);           /* gxquad.c, original at 0x801E20F4 (PSO3_Gx_WriteWordC) */
void port_Gx_Write2FloatsAlt4(CPUState* ctx);     /* gxquad.c, original at 0x801E20E4 (PSO3_Gx_Write2FloatsAlt4) */
void port_Gx_Write3FloatsAlt4(CPUState* ctx);     /* gxquad.c, original at 0x801E2100 (PSO3_Gx_Write3FloatsAlt4) */
void port_Gx_Write2FloatsAlt2(CPUState* ctx);     /* gxquad.c, original at 0x802BF464 (PSO3_Gx_Write2FloatsAlt2) */
void port_Gx_Write3FloatsAlt2(CPUState* ctx);     /* gxquad.c, original at 0x802BF474 (PSO3_Gx_Write3FloatsAlt2) */
void port_Gx_SetupScreenQuadState(CPUState* ctx); /* gxquad.c, original at 0x80251B98 (PSO3_Gx_SetupScreenQuadState) */
void port_TMovieCard_DrawFrame(CPUState* ctx);    /* gxquad.c, original at 0x802BE5E0 (PSO3_TMovieCard_DrawFrame) */
void port_Gx_DrawAtProjectedPoint(CPUState* ctx); /* gxquad.c, original at 0x801E1124 (PSO3_Gx_DrawAtProjectedPoint) */
void port_Gx_Write2FloatsAlt(CPUState* ctx);      /* gxquad.c, original at 0x802C752C (PSO3_Gx_Write2FloatsAlt) */
void port_Gx_WriteWordB(CPUState* ctx);           /* gxquad.c, original at 0x802C753C (PSO3_Gx_WriteWordB) */
void port_Gx_Write3FloatsAlt(CPUState* ctx);      /* gxquad.c, original at 0x802C7548 (PSO3_Gx_Write3FloatsAlt) */
void port_TEff2DScreen_DrawRadialBurst(CPUState* ctx);/* gxquad.c, original at 0x802C6DF0 (PSO3_TEff2DScreen_DrawRadialBurst) */
void port_Nj_PrintFlush(CPUState* ctx);           /* ninja_state.c, original at 0x80386BE8 (PSO3_Nj_PrintFlush) */
void port_GXFifo_WriteF32x2(CPUState* ctx);       /* gxquad.c, original at 0x80197FBC (PSO3_GXFifo_WriteF32x2) */
void port_GXFifo_WriteU32(CPUState* ctx);         /* gxquad.c, original at 0x80197FCC (PSO3_GXFifo_WriteU32) */
void port_GXFifo_WriteF32x3(CPUState* ctx);       /* gxquad.c, original at 0x80197FD8 (PSO3_GXFifo_WriteF32x3) */
void port_TEffIndirectEditor_DrawIndirectQuad(CPUState* ctx);/* gxquad.c, original at 0x80197E04 (PSO3_TEffIndirectEditor_DrawIndirectQuad) */
void port_TEffIndirectEditor_DrawTexturePreview(CPUState* ctx);/* gxquad.c, original at 0x80197FEC (PSO3_TEffIndirectEditor_DrawTexturePreview) */
void port_TEffIndirectEditor_DrawCapturePreview(CPUState* ctx);/* gxquad.c, original at 0x801982C4 (PSO3_TEffIndirectEditor_DrawCapturePreview) */
void port_Gx_Write2Halfs(CPUState* ctx);          /* gxquad.c, original at 0x8000E7E0 (PSO3_Gx_Write2Halfs) */
void port_GX_RenderStateInit(CPUState* ctx);      /* gxquad.c, original at 0x8000E680 (PSO3_GX_RenderStateInit) */
void port___GXSetDirtyState(CPUState* ctx);       /* gx_sdk.c, original at 0x80334854 (__GXSetDirtyState) */
void port_GXBegin(CPUState* ctx);                 /* gx_sdk.c, original at 0x803348F4 (GXBegin) */
void port_GXSetCullMode(CPUState* ctx);           /* gx_sdk.c, original at 0x80334B58 (GXSetCullMode) */
void port_GXSetZMode(CPUState* ctx);              /* gx_sdk.c, original at 0x80338104 (GXSetZMode) */
void port_GXSetBlendMode(CPUState* ctx);          /* gx_sdk.c, original at 0x80338058 (GXSetBlendMode) */
void port_GXSetColorUpdate(CPUState* ctx);        /* gx_sdk.c, original at 0x803380AC (GXSetColorUpdate) */
void port_GXSetZCompLoc(CPUState* ctx);           /* gx_sdk.c, original at 0x80338138 (GXSetZCompLoc) */
void port_GXPixModeSync(CPUState* ctx);           /* gx_sdk.c, original at 0x803344DC (GXPixModeSync) */
void port_GXSetAlphaCompare(CPUState* ctx);       /* gx_sdk.c, original at 0x80337894 (GXSetAlphaCompare) */
void port_GXSetLineWidth(CPUState* ctx);          /* gx_sdk.c, original at 0x80334A6C (GXSetLineWidth) */
void port_GXSetNumChans(CPUState* ctx);           /* gx_sdk.c, original at 0x80335E2C (GXSetNumChans) */
void port_GXSetNumTexGens(CPUState* ctx);         /* gx_sdk.c, original at 0x803341C0 (GXSetNumTexGens) */
void port_GXSetNumTevStages(CPUState* ctx);       /* gx_sdk.c, original at 0x80337B44 (GXSetNumTevStages) */
void port_GXSetTevColorIn(CPUState* ctx);         /* gx_sdk.c, original at 0x803375B0 (GXSetTevColorIn) */
void port_GXSetTevColorOp(CPUState* ctx);         /* gx_sdk.c, original at 0x803375F4 (GXSetTevColorOp) */
void port_GXSetTevColor(CPUState* ctx);           /* gx_sdk.c, original at 0x8033765C (GXSetTevColor) */
void port_GXSetTevSwapMode(CPUState* ctx);        /* gx_sdk.c, original at 0x803377A8 (GXSetTevSwapMode) */
void port_GXSetTevSwapModeTable(CPUState* ctx);   /* gx_sdk.c, original at 0x803377FC (GXSetTevSwapModeTable) */
void port_GXSetCurrentMtx(CPUState* ctx);         /* gx_sdk.c, original at 0x803387D0 (GXSetCurrentMtx) */
void port_GXLoadPosMtxImm(CPUState* ctx);         /* gx_sdk.c, original at 0x80338730 (GXLoadPosMtxImm) */
void port_GXLoadNrmMtxImm(CPUState* ctx);         /* gx_sdk.c, original at 0x80338780 (GXLoadNrmMtxImm) */
void port_GXInvalidateVtxCache(CPUState* ctx);    /* gx_sdk.c, original at 0x80333EE0 (GXInvalidateVtxCache) */
void port_GXSetArray(CPUState* ctx);              /* gx_sdk.c, original at 0x80333E54 (GXSetArray) */
void port_GXClearVtxDesc(CPUState* ctx);          /* gx_sdk.c, original at 0x803336B0 (GXClearVtxDesc) */
void port___GXSetGenMode(CPUState* ctx);          /* gx_sdk.c, original at 0x80334BE0 (__GXSetGenMode) */
void port___GXSendFlushPrim(CPUState* ctx);       /* gx_sdk.c, original at 0x803349E4 (__GXSendFlushPrim) */
void port___GXSetMatrixIndex(CPUState* ctx);      /* gx_sdk.c, original at 0x80338B5C (__GXSetMatrixIndex) */
void port___GXXfVtxSpecs(CPUState* ctx);          /* gx_sdk.c, original at 0x80333090 (__GXXfVtxSpecs) */
void port___GXSetVCD(CPUState* ctx);              /* gx_sdk.c, original at 0x80333538 (__GXSetVCD) */
void port___GXSetVAT(CPUState* ctx);              /* gx_sdk.c, original at 0x80333DB8 (__GXSetVAT) */
void port___GXCalculateVLim(CPUState* ctx);       /* gx_sdk.c, original at 0x8033358C (__GXCalculateVLim) */
void port___GXUpdateBPMask(CPUState* ctx);        /* gx_sdk.c, original at 0x80337434 (__GXUpdateBPMask) */
void port___SetSURegs(CPUState* ctx);             /* gx_sdk.c, original at 0x80336A60 (__SetSURegs) */
void port___GXSetSUTexSize(CPUState* ctx);        /* gx_sdk.c, original at 0x80336B18 (__GXSetSUTexSize) */
void port_GXSetVtxDesc(CPUState* ctx);            /* gx_sdk.c, original at 0x803331E8 (GXSetVtxDesc) */
void port_GXSetVtxAttrFmt(CPUState* ctx);         /* gx_sdk.c, original at 0x803336E8 (GXSetVtxAttrFmt) */
void port_GXSetTexCoordGen(CPUState* ctx);        /* gx_sdk.c, original at 0x80333EF0 (GXSetTexCoordGen) */
void port_GXSetTevOrder(CPUState* ctx);           /* gx_sdk.c, original at 0x8033796C (GXSetTevOrder) */
void port_GXSetTevOp(CPUState* ctx);              /* gx_sdk.c, original at 0x80337524 (GXSetTevOp) */
void port_GXSetChanCtrl(CPUState* ctx);           /* gx_sdk.c, original at 0x80335E70 (GXSetChanCtrl) */
void port_GXSetChanMatColor(CPUState* ctx);       /* gx_sdk.c, original at 0x80335D38 (GXSetChanMatColor) */
void port_GXSetChanAmbColor(CPUState* ctx);       /* gx_sdk.c, original at 0x80335C44 (GXSetChanAmbColor) */
void port_GXLoadTexMtxImm(CPUState* ctx);         /* gx_sdk.c, original at 0x80338808 (GXLoadTexMtxImm) */
void port___GXFlushTextureState(CPUState* ctx);   /* gx_sdk.c, original at 0x80337500 (__GXFlushTextureState) */
void port_GXInitTexObj(CPUState* ctx);            /* gx_sdk.c, original at 0x80336160 (GXInitTexObj) */
void port_GXInitTexObjCI(CPUState* ctx);          /* gx_sdk.c, original at 0x803363D4 (GXInitTexObjCI) */
void port_GXInitTexObjLOD(CPUState* ctx);         /* gx_sdk.c, original at 0x8033641C (GXInitTexObjLOD) */
void port_GXGetTexObjFmt(CPUState* ctx);          /* gx_sdk.c, original at 0x803365B0 (GXGetTexObjFmt) */
void port_GXLoadTexObjPreLoaded(CPUState* ctx);   /* gx_sdk.c, original at 0x803365B8 (GXLoadTexObjPreLoaded) */
void port_GXLoadTexObj(CPUState* ctx);            /* gx_sdk.c, original at 0x80336750 (GXLoadTexObj) */
void port_GXInitTlutObj(CPUState* ctx);           /* gx_sdk.c, original at 0x803367A4 (GXInitTlutObj) */
void port_GXLoadTlut(CPUState* ctx);              /* gx_sdk.c, original at 0x803367EC (GXLoadTlut) */
void port_GXInitTlutRegion(CPUState* ctx);        /* gx_sdk.c, original at 0x803369A8 (GXInitTlutRegion) */
void port_GXInvalidateTexAll(CPUState* ctx);      /* gx_sdk.c, original at 0x803369F0 (GXInvalidateTexAll) */
void port_GXSetTlutRegionCallback(CPUState* ctx); /* gx_sdk.c, original at 0x80336A4C (GXSetTlutRegionCallback) */
void port_GXSetFog(CPUState* ctx);                /* gx_sdk.c, original at 0x80337B74 (GXSetFog) */
void port_GXSetFogRangeAdj(CPUState* ctx);        /* gx_sdk.c, original at 0x80337F58 (GXSetFogRangeAdj) */
void port_GXSetScissor(CPUState* ctx);            /* gx_sdk.c, original at 0x80338A1C (GXSetScissor) */
void port_GXGetScissor(CPUState* ctx);            /* gx_sdk.c, original at 0x80338AAC (GXGetScissor) */
void port_GXSetScissorBoxOffset(CPUState* ctx);   /* gx_sdk.c, original at 0x80338AF4 (GXSetScissorBoxOffset) */
void port_GXSetViewportJitter(CPUState* ctx);     /* gx_sdk.c, original at 0x803388BC (GXSetViewportJitter) */
void port_GXSetViewport(CPUState* ctx);           /* gx_sdk.c, original at 0x803389C0 (GXSetViewport) */
void port_GXGetViewportv(CPUState* ctx);          /* gx_sdk.c, original at 0x803389E4 (GXGetViewportv) */
void port_GXSetProjection(CPUState* ctx);         /* gx_sdk.c, original at 0x8033855C (GXSetProjection) */
void port_GXGetProjectionv(CPUState* ctx);        /* gx_sdk.c, original at 0x803386D0 (GXGetProjectionv) */
void port_GXCallDisplayList(CPUState* ctx);       /* gx_sdk.c, original at 0x80338378 (GXCallDisplayList) */
void port_GXLoadLightObjImm(CPUState* ctx);       /* gx_sdk.c, original at 0x80335BC8 (GXLoadLightObjImm) */
void port_GXInitLightAttnK(CPUState* ctx);        /* gx_sdk.c, original at 0x80335920 (GXInitLightAttnK) */
void port_GXInitLightPos(CPUState* ctx);          /* gx_sdk.c, original at 0x80335B90 (GXInitLightPos) */
void port_GXInitLightDir(CPUState* ctx);          /* gx_sdk.c, original at 0x80335BA0 (GXInitLightDir) */
void port_GXInitLightColor(CPUState* ctx);        /* gx_sdk.c, original at 0x80335BBC (GXInitLightColor) */
void port_GXSetTevIndirect(CPUState* ctx);        /* gx_sdk.c, original at 0x80336ED4 (GXSetTevIndirect) */
void port_GXSetTevDirect(CPUState* ctx);          /* gx_sdk.c, original at 0x80337388 (GXSetTevDirect) */
void port_GXSetTevIndWarp(CPUState* ctx);         /* gx_sdk.c, original at 0x803373D0 (GXSetTevIndWarp) */
void port_GXSetIndTexMtx(CPUState* ctx);          /* gx_sdk.c, original at 0x80336F70 (GXSetIndTexMtx) */
void port_GXSetIndTexCoordScale(CPUState* ctx);   /* gx_sdk.c, original at 0x803370D0 (GXSetIndTexCoordScale) */
void port_GXSetIndTexOrder(CPUState* ctx);        /* gx_sdk.c, original at 0x8033724C (GXSetIndTexOrder) */
void port_GXSetNumIndStages(CPUState* ctx);       /* gx_sdk.c, original at 0x80337360 (GXSetNumIndStages) */
void port_GXSetZTexture(CPUState* ctx);           /* gx_sdk.c, original at 0x803378E8 (GXSetZTexture) */
void port_GXSetPixelFmt(CPUState* ctx);           /* gx_sdk.c, original at 0x80338170 (GXSetPixelFmt) */
void port_GXSetDispCopySrc(CPUState* ctx);        /* gx_sdk.c, original at 0x80334D24 (GXSetDispCopySrc) */
void port_GXSetTexCopySrc(CPUState* ctx);         /* gx_sdk.c, original at 0x80334DB4 (GXSetTexCopySrc) */
void port_GXSetDispCopyDst(CPUState* ctx);        /* gx_sdk.c, original at 0x80334E44 (GXSetDispCopyDst) */
void port___GetImageTileCount(CPUState* ctx);     /* gx_sdk.c, original at 0x80336098 (__GetImageTileCount) */
void port_GXSetTexCopyDst(CPUState* ctx);         /* gx_sdk.c, original at 0x80334E80 (GXSetTexCopyDst) */
void port_GXSetDispCopyYScale(CPUState* ctx);     /* gx_sdk.c, original at 0x8033529C (GXSetDispCopyYScale) */
void port_GXSetCopyClear(CPUState* ctx);          /* gx_sdk.c, original at 0x80335364 (GXSetCopyClear) */
void port_GXSetCopyFilter(CPUState* ctx);         /* gx_sdk.c, original at 0x803353CC (GXSetCopyFilter) */
void port_GXCopyDisp(CPUState* ctx);              /* gx_sdk.c, original at 0x80335610 (GXCopyDisp) */
void port_GXCopyTex(CPUState* ctx);               /* gx_sdk.c, original at 0x8033576C (GXCopyTex) */
void port_GXSetPointSize(CPUState* ctx);          /* gx_sdk.c, original at 0x80334AB4 (GXSetPointSize) */
void port_GXEnableTexOffsets(CPUState* ctx);      /* gx_sdk.c, original at 0x80334AFC (GXEnableTexOffsets) */
void port_GXSetCoPlanar(CPUState* ctx);           /* gx_sdk.c, original at 0x80334BA4 (GXSetCoPlanar) */
void port_GXSetDispCopyFrame2Field(CPUState* ctx);/* gx_sdk.c, original at 0x80334FD4 (GXSetDispCopyFrame2Field) */
void port_GXSetCopyClamp(CPUState* ctx);          /* gx_sdk.c, original at 0x80334FFC (GXSetCopyClamp) */
void port_GXSetDispCopyGamma(CPUState* ctx);      /* gx_sdk.c, original at 0x803355F4 (GXSetDispCopyGamma) */
void port_GXClearBoundingBox(CPUState* ctx);      /* gx_sdk.c, original at 0x803358E8 (GXClearBoundingBox) */
void port_GXSetTexRegionCallback(CPUState* ctx);  /* gx_sdk.c, original at 0x80336A38 (GXSetTexRegionCallback) */
void port_GXSetAlphaUpdate(CPUState* ctx);        /* gx_sdk.c, original at 0x803380D8 (GXSetAlphaUpdate) */
void port_GXSetDither(CPUState* ctx);             /* gx_sdk.c, original at 0x80338258 (GXSetDither) */
void port_GXSetDstAlpha(CPUState* ctx);           /* gx_sdk.c, original at 0x80338284 (GXSetDstAlpha) */
void port_GXSetFieldMask(CPUState* ctx);          /* gx_sdk.c, original at 0x803382C0 (GXSetFieldMask) */
void port_GXSetFieldMode(CPUState* ctx);          /* gx_sdk.c, original at 0x803382F8 (GXSetFieldMode) */
void port_GXSetClipMode(CPUState* ctx);           /* gx_sdk.c, original at 0x80338B34 (GXSetClipMode) */
void port_GXSetTevKColorSel(CPUState* ctx);       /* gx_sdk.c, original at 0x803376D0 (GXSetTevKColorSel) */
void port_GXSetTevKAlphaSel(CPUState* ctx);       /* gx_sdk.c, original at 0x8033773C (GXSetTevKAlphaSel) */
void port_GXSetProjectionv(CPUState* ctx);        /* gx_sdk.c, original at 0x80338610 (GXSetProjectionv) */
void port_GXFlush(CPUState* ctx);                 /* gx_sdk.c, original at 0x80334294 (GXFlush) */
void port_GXSetVtxAttrFmtv(CPUState* ctx);        /* gx_sdk.c, original at 0x80333A40 (GXSetVtxAttrFmtv) */
void port_GXPokeAlphaMode(CPUState* ctx);         /* gx_sdk.c, original at 0x80334500 (GXPokeAlphaMode) */
void port_GXPokeAlphaRead(CPUState* ctx);         /* gx_sdk.c, original at 0x80334514 (GXPokeAlphaRead) */
void port_GXPokeAlphaUpdate(CPUState* ctx);       /* gx_sdk.c, original at 0x80334528 (GXPokeAlphaUpdate) */
void port_GXPokeColorUpdate(CPUState* ctx);       /* gx_sdk.c, original at 0x803345CC (GXPokeColorUpdate) */
void port_GXPokeDither(CPUState* ctx);            /* gx_sdk.c, original at 0x803345FC (GXPokeDither) */
void port_GXPokeBlendMode(CPUState* ctx);         /* gx_sdk.c, original at 0x80334544 (GXPokeBlendMode) */
void port_GXPokeDstAlpha(CPUState* ctx);          /* gx_sdk.c, original at 0x803345E8 (GXPokeDstAlpha) */
void port_GXPokeZMode(CPUState* ctx);             /* gx_sdk.c, original at 0x80334618 (GXPokeZMode) */
void port_GXClearGPMetric(CPUState* ctx);         /* gx_sdk.c, original at 0x80339428 (GXClearGPMetric) */
void port_GXGetYScaleFactor(CPUState* ctx);       /* gx_sdk.c, original at 0x80335064 (GXGetYScaleFactor) */
void port___GXInitGX(CPUState* ctx);              /* gx_sdk.c, original at 0x80332198 (__GXInitGX) */
void port___GXFifoReadEnable(CPUState* ctx);      /* gx_sdk.c, original at 0x80332F90 (__GXFifoReadEnable) */
void port___GXFifoReadDisable(CPUState* ctx);     /* gx_sdk.c, original at 0x80332FB4 (__GXFifoReadDisable) */
void port___GXFifoLink(CPUState* ctx);            /* gx_sdk.c, original at 0x80332FD4 (__GXFifoLink) */
void port___GXWriteFifoIntEnable(CPUState* ctx);  /* gx_sdk.c, original at 0x80333010 (__GXWriteFifoIntEnable) */
void port___GXWriteFifoIntReset(CPUState* ctx);   /* gx_sdk.c, original at 0x8033304C (__GXWriteFifoIntReset) */
void port_GXGetGPFifo(CPUState* ctx);             /* gx_sdk.c, original at 0x80333088 (GXGetGPFifo) */
void port___GXFifoInit(CPUState* ctx);            /* gx_sdk.c, original at 0x80332F44 (__GXFifoInit) */
void port_GXInitFifoLimits(CPUState* ctx);        /* gx_sdk.c, original at 0x80332C6C (GXInitFifoLimits) */
void port_GXInitFifoPtrs(CPUState* ctx);          /* gx_sdk.c, original at 0x80332BFC (GXInitFifoPtrs) */
void port_GXInitFifoBase(CPUState* ctx);          /* gx_sdk.c, original at 0x80332B90 (GXInitFifoBase) */
void port_GXSetCPUFifo(CPUState* ctx);            /* gx_sdk.c, original at 0x80332C78 (GXSetCPUFifo) */
void port_GXSetGPFifo(CPUState* ctx);             /* gx_sdk.c, original at 0x80332D88 (GXSetGPFifo) */
void port_GXSetMisc(CPUState* ctx);               /* gx_sdk.c, original at 0x80334200 (GXSetMisc) */
void port___GXPEInit(CPUState* ctx);              /* gx_sdk.c, original at 0x803347D4 (__GXPEInit) */
void port_GXInitTexCacheRegion(CPUState* ctx);    /* gx_sdk.c, original at 0x80336888 (GXInitTexCacheRegion) */
void port___GXSetTmemConfig(CPUState* ctx);       /* gx_sdk.c, original at 0x80336C94 (__GXSetTmemConfig) */
void port_GXInit(CPUState* ctx);                  /* gx_sdk.c, original at 0x80331908 (GXInit) */
void port___GXDefaultTexRegionCallback(CPUState* ctx);/* gx_sdk.c, original at 0x803316D8 (__GXDefaultTexRegionCallback) */
void port___GXDefaultTlutRegionCallback(CPUState* ctx);/* gx_sdk.c, original at 0x80331754 (__GXDefaultTlutRegionCallback) */
void port_GXSetGPMetric(CPUState* ctx);           /* gx_sdk.c, original at 0x80338BE0 (GXSetGPMetric) */
void port_GXSetBreakPtCallback(CPUState* ctx);    /* gx_sdk.c, original at 0x80332F00 (GXSetBreakPtCallback) */
void port_GXSetDrawSyncCallback(CPUState* ctx);   /* gx_sdk.c, original at 0x80334640 (GXSetDrawSyncCallback) */
void port_GXSetDrawDoneCallback(CPUState* ctx);   /* gx_sdk.c, original at 0x8033470C (GXSetDrawDoneCallback) */
void port_GXTokenInterruptHandler(CPUState* ctx); /* gx_sdk.c, original at 0x80334684 (GXTokenInterruptHandler) */
void port_GXFinishInterruptHandler(CPUState* ctx);/* gx_sdk.c, original at 0x80334750 (GXFinishInterruptHandler) */
void port_GXCPInterruptHandler(CPUState* ctx);    /* gx_sdk.c, original at 0x80332A5C (GXCPInterruptHandler) */
void port_GXDrawDone(CPUState* ctx);              /* gx_sdk.c, original at 0x8033445C (GXDrawDone) */
void port___GXAbort(CPUState* ctx);               /* gx_sdk.c, original at 0x803342F0 (__GXAbort) */
void port___GXShutdown(CPUState* ctx);            /* gx_sdk.c, original at 0x80331778 (__GXShutdown) */
void port_GX_ViewportHook(CPUState* ctx);         /* gx_sdk.c, original at 0x80338374 (GX_ViewportHook) */
void port_GXInitLightSpot(CPUState* ctx);         /* gx_sdk.c, original at 0x80335930 (GXInitLightSpot) */
void port_GXInitLightDistAttn(CPUState* ctx);     /* gx_sdk.c, original at 0x80335AC0 (GXInitLightDistAttn) */
void port_GXGetTexBufferSize(CPUState* ctx);      /* gx_sdk.c, original at 0x80335F3C (GXGetTexBufferSize) */
void port_GXAdjustForOverscan(CPUState* ctx);     /* gx_sdk.c, original at 0x80334C04 (GXAdjustForOverscan) */
void port_GXInitFogAdjTable(CPUState* ctx);       /* gx_sdk.c, original at 0x80337D90 (GXInitFogAdjTable) */
void port_GXProject(CPUState* ctx);               /* gx_sdk.c, original at 0x803383E8 (GXProject) */
void port_Nj_Trunc(CPUState* ctx);                /* ninja.c, original at 0x803846F8 (Nj_Trunc) */
void port_Nj_RoundAway(CPUState* ctx);            /* ninja.c, original at 0x8038473C (Nj_RoundAway) */
void port_Nj_InitCamera(CPUState* ctx);           /* ninja.c, original at 0x803847B8 (Nj_InitCamera) */
void port_Nj_SetCamera(CPUState* ctx);            /* ninja.c, original at 0x803847F8 (Nj_SetCamera) */
void port_Nj_CameraTranslate(CPUState* ctx);      /* ninja.c, original at 0x80384870 (Nj_CameraTranslate) */
void port_Nj_LookAtPoint(CPUState* ctx);          /* ninja.c, original at 0x80384890 (Nj_LookAtPoint) */
void port_Nj_CameraRoll(CPUState* ctx);           /* ninja.c, original at 0x80384900 (Nj_CameraRoll) */
void port_Nj_TranslateNeg(CPUState* ctx);         /* ninja.c, original at 0x80384968 (Nj_TranslateNeg) */
void port_Nj_GetEye(CPUState* ctx);               /* ninja.c, original at 0x80384998 (Nj_GetEye) */
void port_Nj_LookAt(CPUState* ctx);               /* ninja.c, original at 0x8038499C (Nj_LookAt) */
void port_Nj_ClipZ(CPUState* ctx);                /* ninja.c, original at 0x803849CC (Nj_ClipZ) */
void port_Nj_SetScreenSize(CPUState* ctx);        /* ninja.c, original at 0x80384A28 (Nj_SetScreenSize) */
void port_Nj_SetPerspective(CPUState* ctx);       /* ninja.c, original at 0x80384A7C (Nj_SetPerspective) */
void port_Nj_SetScreen(CPUState* ctx);            /* ninja.c, original at 0x80384B24 (Nj_SetScreen) */
void port_Nj_SetProjection(CPUState* ctx);        /* ninja.c, original at 0x80384BB4 (Nj_SetProjection) */
void port_Nj_CameraMotion(CPUState* ctx);         /* ninja.c, original at 0x80384DA8 (Nj_CameraMotion) */
void port_Nj_CameraMotionPair(CPUState* ctx);     /* ninja.c, original at 0x80384FEC (Nj_CameraMotionPair) */
void port_Nj_CMotion_Vec(CPUState* ctx);          /* ninja.c, original at 0x8038501C (Nj_CMotion_Vec) */
void port_Nj_CMotion_Angle(CPUState* ctx);        /* ninja.c, original at 0x80385094 (Nj_CMotion_Angle) */
void port_Nj_CMotion_Rot(CPUState* ctx);          /* ninja.c, original at 0x8038510C (Nj_CMotion_Rot) */
void port_Nj_CMotion_Quat(CPUState* ctx);         /* ninja.c, original at 0x80385184 (Nj_CMotion_Quat) */
void port_Nj_InterpQuat(CPUState* ctx);           /* ninja.c, original at 0x803851F4 (Nj_InterpQuat) */
void port_Nj_InterpVec3(CPUState* ctx);           /* ninja.c, original at 0x80385254 (Nj_InterpVec3) */
void port_Nj_InterpVec2(CPUState* ctx);           /* ninja.c, original at 0x80385304 (Nj_InterpVec2) */
void port_Nj_InterpAngle(CPUState* ctx);          /* ninja.c, original at 0x80385398 (Nj_InterpAngle) */
void port_Nj_CMotion_SetElements(CPUState* ctx);  /* ninja.c, original at 0x80385BB8 (Nj_CMotion_SetElements) */
void port_Nj_CMotion_Next(CPUState* ctx);         /* ninja.c, original at 0x80385BFC (Nj_CMotion_Next) */
void port_Nj_CMotion_Begin(CPUState* ctx);        /* ninja.c, original at 0x80385C38 (Nj_CMotion_Begin) */
void port_Nj_CMotion_Select(CPUState* ctx);       /* ninja.c, original at 0x80385D20 (Nj_CMotion_Select) */
void port_Nj_KeySearch32(CPUState* ctx);          /* ninja.c, original at 0x80385D38 (Nj_KeySearch32) */
void port_Nj_KeySearch16(CPUState* ctx);          /* ninja.c, original at 0x80385D78 (Nj_KeySearch16) */
void port_Nj_KeyPair16(CPUState* ctx);            /* ninja.c, original at 0x80385DB8 (Nj_KeyPair16) */
void port_Nj_KeyPair32(CPUState* ctx);            /* ninja.c, original at 0x80385ECC (Nj_KeyPair32) */
void port_Nj_InterpAngle3(CPUState* ctx);         /* ninja.c, original at 0x80385440 (Nj_InterpAngle3) */
void port_Nj_InterpAngle3S16(CPUState* ctx);      /* ninja.c, original at 0x803855A0 (Nj_InterpAngle3S16) */
void port_Nj_InterpSpline(CPUState* ctx);         /* ninja.c, original at 0x80385700 (Nj_InterpSpline) */
void port_Nj_Motion_SetupBlend(CPUState* ctx);    /* ninja.c, original at 0x80385914 (Nj_Motion_SetupBlend) */
void port_Nj_Motion_NodeTransformBlend(CPUState* ctx);/* ninja.c, original at 0x8038597C (Nj_Motion_NodeTransformBlend) */
void port_Nj_Motion_NodeBlend(CPUState* ctx);     /* ninja.c, original at 0x80385B2C (Nj_Motion_NodeBlend) */
void port_Nj_Motion_Setup(CPUState* ctx);         /* ninja.c, original at 0x80385FE0 (Nj_Motion_Setup) */
void port_Nj_Motion_Begin(CPUState* ctx);         /* ninja.c, original at 0x80386028 (Nj_Motion_Begin) */
void port_Nj_Motion_Node(CPUState* ctx);          /* ninja.c, original at 0x8038611C (Nj_Motion_Node) */
void port_Nj_Motion_NodeTransform(CPUState* ctx); /* ninja.c, original at 0x803861A8 (Nj_Motion_NodeTransform) */
void port_Nj_CMotion_None(CPUState* ctx);         /* ninja.c, original at 0x80386448 (Nj_CMotion_None) */
void port_Nj_GetTranslation(CPUState* ctx);       /* ninja.c, original at 0x8038701C (Nj_GetTranslation) */
void port_Nj_Vec3_Cross(CPUState* ctx);           /* ninja.c, original at 0x8038709C (Nj_Vec3_Cross) */
void port_Nj_RotateZYX(CPUState* ctx);            /* ninja.c, original at 0x803870F0 (Nj_RotateZYX) */
void port_Nj_RotateYXZ(CPUState* ctx);            /* ninja.c, original at 0x80387168 (Nj_RotateYXZ) */
void port_Nj_ScaleVM(CPUState* ctx);              /* ninja.c, original at 0x80387230 (Nj_ScaleVM) */
void port_Nj_RotateAxis(CPUState* ctx);           /* ninja.c, original at 0x80387280 (Nj_RotateAxis) */
void port_Nj_CalcVectors(CPUState* ctx);          /* ninja.c, original at 0x80387464 (Nj_CalcVectors) */
void port_Nj_QuatLerp(CPUState* ctx);             /* ninja.c, original at 0x80387490 (Nj_QuatLerp) */
void port_Nj_EulerToQuatXYZ(CPUState* ctx);       /* ninja.c, original at 0x80387A18 (Nj_EulerToQuatXYZ) */
void port_Nj_EulerToQuatZXY(CPUState* ctx);       /* ninja.c, original at 0x80387B60 (Nj_EulerToQuatZXY) */
void port_Nj_RotateQuatV(CPUState* ctx);          /* ninja.c, original at 0x80387F6C (Nj_RotateQuatV) */
void port_Nj_RotateQuat(CPUState* ctx);           /* ninja.c, original at 0x80387FC4 (Nj_RotateQuat) */
void port_MTXQuat(CPUState* ctx);                /* ninja.c, original at 0x8031F188 (PSO3_MTXQuat, PSMTXQuat) */
void port_Nj_PrintBuf_Init(CPUState* ctx);        /* ninja.c, original at 0x803864A8 (Nj_PrintBuf_Init) */
void port_Nj_PrintBuf_Check(CPUState* ctx);       /* ninja.c, original at 0x80386F20 (Nj_PrintBuf_Check) */
void port_Nj_MirrorAlongDir(CPUState* ctx);       /* ninja.c, original at 0x803875F8 (Nj_MirrorAlongDir) */
void port_Nj_SwapWord(CPUState* ctx);             /* ninja.c, original at 0x803882E8 (Nj_SwapWord) */
void port_Nj_MapString(CPUState* ctx);            /* ninja.c, original at 0x80388678 (Nj_MapString) */
void port_Nj_Is8To10(CPUState* ctx);              /* ninja.c, original at 0x8038878C (Nj_Is8To10) */
void port_Nj_Gvr_ParseHeader(CPUState* ctx);      /* ninja_tex.c, original at 0x80388320 (Nj_Gvr_ParseHeader) */
void port_Nj_Tex_LoadInfo(CPUState* ctx);         /* ninja_tex.c, original at 0x80388430 (Nj_Tex_LoadInfo) */
void port_Nj_Tex_UploadWait(CPUState* ctx);       /* ninja_tex.c, original at 0x8038848C (Nj_Tex_UploadWait) */
void port_Nj_Tex_Resolve(CPUState* ctx);          /* ninja_tex.c, original at 0x803884C0 (Nj_Tex_Resolve) */
void port_Nj_Tex_FileName(CPUState* ctx);         /* ninja_tex.c, original at 0x803886C0 (Nj_Tex_FileName) */
void port_Nj_Tex_Load(CPUState* ctx);             /* ninja_tex.c, original at 0x803887B4 (Nj_Tex_Load) */
void port_Nj_Tex_InitSlots(CPUState* ctx);        /* ninja_tex.c, original at 0x803888CC (Nj_Tex_InitSlots) */
void port_Nj_Tex_InitImages(CPUState* ctx);       /* ninja_tex.c, original at 0x80388A10 (Nj_Tex_InitImages) */
void port_Nj_Tex_FindSlot(CPUState* ctx);         /* ninja_tex.c, original at 0x80388BE4 (Nj_Tex_FindSlot) */
void port_Nj_Tex_AllocSlot(CPUState* ctx);        /* ninja_tex.c, original at 0x80388C30 (Nj_Tex_AllocSlot) */
void port_Nj_Tex_FindSlotAttr(CPUState* ctx);     /* ninja_tex.c, original at 0x80388D10 (Nj_Tex_FindSlotAttr) */
void port_Nj_Tex_ReleaseSlot(CPUState* ctx);      /* ninja_tex.c, original at 0x80388D68 (Nj_Tex_ReleaseSlot) */
void port_Nj_Tex_Init(CPUState* ctx);             /* ninja_tex.c, original at 0x80388DDC (Nj_Tex_Init) */
void port_Nj_Tex_CurrentList(CPUState* ctx);      /* ninja_tex.c, original at 0x80388E30 (Nj_Tex_CurrentList) */
void port_Nj_Tex_HeapInfo(CPUState* ctx);         /* ninja_tex.c, original at 0x80388E74 (Nj_Tex_HeapInfo) */
void port_Nj_Tex_ResetStatus(CPUState* ctx);      /* ninja_tex.c, original at 0x80388EC0 (Nj_Tex_ResetStatus) */
void port_Nj_Tex_CopyFlush(CPUState* ctx);        /* ninja_tex.c, original at 0x80388EE8 (Nj_Tex_CopyFlush) */
void port_Nj_Tex_UpdateImage(CPUState* ctx);      /* ninja_tex.c, original at 0x80388F2C (Nj_Tex_UpdateImage) */
void port_Nj_Tex_ReplaceImage(CPUState* ctx);     /* ninja_tex.c, original at 0x80388F94 (Nj_Tex_ReplaceImage) */
void port_Nj_Tex_Share(CPUState* ctx);            /* ninja_tex.c, original at 0x80388FC4 (Nj_Tex_Share) */
void port_Nj_Tex_NewImage(CPUState* ctx);         /* ninja_tex.c, original at 0x80389150 (Nj_Tex_NewImage) */
void port_Nj_Tex_Link(CPUState* ctx);             /* ninja_tex.c, original at 0x8038925C (Nj_Tex_Link) */
void port_Nj_Tex_Upload(CPUState* ctx);           /* ninja_tex.c, original at 0x8038927C (Nj_Tex_Upload) */
void port_Nj_Tex_SlotFree(CPUState* ctx);         /* ninja_tex.c, original at 0x803892FC (Nj_Tex_SlotFree) */
void port_Nj_Tex_SlotMake(CPUState* ctx);         /* ninja_tex.c, original at 0x80389328 (Nj_Tex_SlotMake) */
void port_Nj_Tex_SlotSetup(CPUState* ctx);        /* ninja_tex.c, original at 0x80389404 (Nj_Tex_SlotSetup) */
void port_Nj_Tex_Reload(CPUState* ctx);           /* ninja_tex.c, original at 0x80389464 (Nj_Tex_Reload) */
void port_Nj_Tex_ReloadNum(CPUState* ctx);        /* ninja_tex.c, original at 0x803894FC (Nj_Tex_ReloadNum) */
void port_Nj_Tex_Release(CPUState* ctx);          /* ninja_tex.c, original at 0x80389578 (Nj_Tex_Release) */
void port_Nj_Tex_SetWord8(CPUState* ctx);         /* ninja_tex.c, original at 0x80389648 (Nj_Tex_SetWord8) */
void port_Nj_Tex_SetWord8Num(CPUState* ctx);      /* ninja_tex.c, original at 0x80389650 (Nj_Tex_SetWord8Num) */
void port_Nj_Tex_LoadPalette(CPUState* ctx);      /* ninja_tex.c, original at 0x80389688 (Nj_Tex_LoadPalette) */
void port_Nj_Tex_LoadTlut(CPUState* ctx);         /* ninja_tex.c, original at 0x8038973C (Nj_Tex_LoadTlut) */
void port_Nj_EnvMapXformPN(CPUState* ctx);        /* ninja_draw.c, original at 0x803925F8 (Nj_EnvMapXformPN) */
void port_Nj_EnvMapXformWeighted(CPUState* ctx);  /* ninja_draw.c, original at 0x80392378 (Nj_EnvMapXformWeighted) */
void port_Nj_EnvMapXformCalc(CPUState* ctx);      /* ninja_draw.c, original at 0x80392718 (Nj_EnvMapXformCalc) */
void port_Nj_EnvMapVertices(CPUState* ctx);       /* ninja_draw.c, original at 0x80393650 (Nj_EnvMapVertices) */
void port_Nj_EnvMapSetStages(CPUState* ctx);      /* ninja_draw.c, original at 0x80392A10 (Nj_EnvMapSetStages) */
void port_Nj_EnvMapSetTexGens(CPUState* ctx);     /* ninja_draw.c, original at 0x80392A1C (Nj_EnvMapSetTexGens) */
void port_Nj_EnvMapSetStripHook(CPUState* ctx);   /* ninja_draw.c, original at 0x803931A4 (Nj_EnvMapSetStripHook) */
void port_Nj_EnvMapSetBuffer(CPUState* ctx);      /* ninja_draw.c, original at 0x80393D4C (Nj_EnvMapSetBuffer) */
void port_Nj_EnvMapSetSkip(CPUState* ctx);        /* ninja_draw.c, original at 0x80393D60 (Nj_EnvMapSetSkip) */
void port_Nj_EnvMapClearSkip(CPUState* ctx);      /* ninja_draw.c, original at 0x80393D68 (Nj_EnvMapClearSkip) */
void port_Nj_EnvMapClearSkip600(CPUState* ctx);   /* ninja_draw.c, original at 0x80393D74 (Nj_EnvMapClearSkip600) */
void port_Nj_EnvMapSetEndHook(CPUState* ctx);     /* ninja_draw.c, original at 0x80393D84 (Nj_EnvMapSetEndHook) */
void port_Nj_DrawModelEnvMap(CPUState* ctx);      /* ninja_draw.c, original at 0x80393AA4 (Nj_DrawModelEnvMap) */
void port_Nj_EnvMapMotionTree(CPUState* ctx);     /* ninja_draw.c, original at 0x80393E1C (Nj_EnvMapMotionTree) */
void port_Nj_EnvMapMotionBlend(CPUState* ctx);    /* ninja_draw.c, original at 0x80393D8C (Nj_EnvMapMotionBlend) */
void port_Nj_EnvMapMotionWalk(CPUState* ctx);     /* ninja_draw.c, original at 0x80393FFC (Nj_EnvMapMotionWalk) */
void port_Nj_DrawMotionBlendEnvMap(CPUState* ctx);/* ninja_draw.c, original at 0x80393EB4 (Nj_DrawMotionBlendEnvMap) */
void port_Nj_DrawEnvMap3(CPUState* ctx);          /* ninja_draw.c, original at 0x80393F74 (Nj_DrawEnvMap3) */
void port_Nj_EnvMapWalk(CPUState* ctx);           /* ninja_draw.c, original at 0x803921E0 (Nj_EnvMapWalk) */
void port_Gx_SetTevSwapModeAndTable(CPUState* ctx);/* render_state.c, original at 0x8009EB1C (PSO3_Gx_SetTevSwapModeAndTable) */
void port_Render_CullOff(CPUState* ctx);          /* render_state.c, original at 0x8009EBBC (PSO3_Render_CullOff) */
void port_Gfx_SetCullFront(CPUState* ctx);        /* render_state.c, original at 0x8009EBE0 (PSO3_Gfx_SetCullFront) */
void port_Render_CullBackOn(CPUState* ctx);       /* render_state.c, original at 0x8009EC04 (PSO3_Render_CullBackOn) */
void port_Nj_SetWhiteMaterial(CPUState* ctx);     /* render_state.c, original at 0x8009EC28 (PSO3_Nj_SetWhiteMaterial) */
void port_Record16Pair_InitAndCopy(CPUState* ctx);/* render_state.c, original at 0x8009EC70 (PSO3_Record16Pair_InitAndCopy) */
void port_Record16_Copy(CPUState* ctx);           /* render_state.c, original at 0x8009ECDC (PSO3_Record16_Copy) */
void port_Record16Pair_InitAndRegisterNinja(CPUState* ctx);/* render_state.c, original at 0x8009ED18 (PSO3_Record16Pair_InitAndRegisterNinja) */
void port_RenderState_ApplySavedDrawMode(CPUState* ctx);/* render_state.c, original at 0x8009ED9C (PSO3_Call38af88With804a07d8) */
void port_Nj_SetModel(CPUState* ctx);             /* render_state.c, original at 0x8009EDC8 (PSO3_Nj_SetModel) */
void port_RenderState_Restore(CPUState* ctx);     /* render_state.c, original at 0x8009EDF4 (PSO3_RenderState_Restore) */
void port_RenderState_Save(CPUState* ctx);        /* render_state.c, original at 0x8009EE24 (PSO3_RenderState_Save) */
void port_Nj_ResetTexNum(CPUState* ctx);          /* render_state.c, original at 0x8009EE54 (PSO3_Nj_ResetTexNum) */
void port_Nj_SetTexNum(CPUState* ctx);            /* render_state.c, original at 0x8009EE8C (PSO3_Nj_SetTexNum) */
void port_Gx_SetZModeAndCompLoc(CPUState* ctx);   /* render_state.c, original at 0x8009EECC (PSO3_Gx_SetZModeAndCompLoc) */
void port_Gx_SetZAndAlphaMode(CPUState* ctx);     /* render_state.c, original at 0x8009EF30 (PSO3_Gx_SetZAndAlphaMode) */
void port_Gfx_ResetZState(CPUState* ctx);         /* render_state.c, original at 0x8009EFB0 (PSO3_Gfx_ResetZState) */
void port_Gfx_SetOpaqueZState(CPUState* ctx);     /* render_state.c, original at 0x8009F014 (PSO3_Gfx_SetOpaqueZState) */
void port_Gx_ApplyAlphaZState(CPUState* ctx);     /* render_state.c, original at 0x8009F09C (PSO3_Gx_ApplyAlphaZState) */
void port_Nj_SetBlendAdd(CPUState* ctx);          /* render_state.c, original at 0x8009F51C (PSO3_Nj_SetBlendAdd) */
void port_Nj_SetBlendAddInv(CPUState* ctx);       /* render_state.c, original at 0x8009F550 (PSO3_Nj_SetBlendAddInv) */
void port_Nj_SetBlendSrcAlpha(CPUState* ctx);     /* render_state.c, original at 0x8009F584 (PSO3_Nj_SetBlendSrcAlpha) */
void port_Nj_SetAlphaBlendDefault(CPUState* ctx); /* render_state.c, original at 0x8009F5B8 (PSO3_Nj_SetAlphaBlendDefault) */
void port_S16_AbsDiff(CPUState* ctx);             /* render_state.c, original at 0x8009F5EC (PSO3_S16_AbsDiff) */
void port_Math_SubHalfwords(CPUState* ctx);       /* render_state.c, original at 0x8009F610 (PSO3_Math_SubHalfwords) */
void port_Fog_Disable(CPUState* ctx);             /* render_state.c, original at 0x800FB938 (PSO3_Fog_Disable) */
void port_Fog_Enable(CPUState* ctx);              /* render_state.c, original at 0x800FB95C (PSO3_Fog_Enable) */
void port_Gx_SetCopyClearRGBA(CPUState* ctx);     /* render_state.c, original at 0x800FB980 (PSO3_Gx_SetCopyClearRGBA) */
void port_GetGlobal5DA4OrZeroB(CPUState* ctx);    /* render_state.c, original at 0x8001E62C (PSO3_GetGlobal5DA4OrZeroB) */
void port_Gx_ApplyScreenShift(CPUState* ctx);     /* render_state.c, original at 0x8001E674 (PSO3_Gx_ApplyScreenShift) */
void port_Struct48_CopyRows(CPUState* ctx);       /* render_state.c, original at 0x8001E750 (PSO3_Struct48_CopyRows) */
void port_Gx_ResetFullScreenView(CPUState* ctx);  /* render_state.c, original at 0x8001E7A8 (PSO3_Gx_ResetFullScreenView) */
void port_TObjMotion_DrawWithCallback(CPUState* ctx);/* render_draw.c, original at 0x800A0608 (PSO3_TObjMotion_DrawWithCallback) */
void port_TCFigureCreatureBase_DrawMotionEnvMap(CPUState* ctx);/* render_draw.c, original at 0x800A0690 (PSO3_TCFigureCreatureBase_DrawMotionEnvMap) */
void port_TObjMotion_DrawSkinned(CPUState* ctx);  /* render_draw.c, original at 0x800A0704 (PSO3_TObjMotion_DrawSkinned) */
void port_Nj_DrawMotionWithBlendA(CPUState* ctx); /* render_draw.c, original at 0x800A0784 (PSO3_Nj_DrawMotionWithBlendA) */
void port_Nj_GetMatrix_Thunk(CPUState* ctx);      /* render_draw.c, original at 0x800A0558 (PSO3_Nj_GetMatrix_Thunk) */
void port_Nj_LoadInvTransposeNrmMtxA(CPUState* ctx);/* render_draw.c, original at 0x800FB758 (PSO3_Nj_LoadInvTransposeNrmMtxA) */
void port_Nj_LoadInvTransposeNrmMtxB(CPUState* ctx);/* render_draw.c, original at 0x800FB870 (PSO3_Nj_LoadInvTransposeNrmMtxB) */
void port_Nj_SetupInvTransposeNrmMtxA_Thunk(CPUState* ctx);/* render_draw.c, original at 0x800FB708 (PSO3_Nj_SetupInvTransposeNrmMtxA_Thunk) */
void port_Nj_SetupInvTransposeNrmMtxB_Thunk(CPUState* ctx);/* render_draw.c, original at 0x800FB820 (PSO3_Nj_SetupInvTransposeNrmMtxB_Thunk) */
void port_Frame_End(CPUState* ctx);               /* render_draw.c, original at 0x800FC81C (PSO3_Frame_End) */
void port_Gfx_DrawFullScreenOverlay(CPUState* ctx);/* render_draw.c, original at 0x800FB9D0 (PSO3_Gfx_DrawFullScreenOverlay) */
void port_Sprite_DrawUVFlip(CPUState* ctx);       /* render_draw.c, original at 0x800FBA28 (PSO3_Sprite_DrawUVFlip) */
void port_Gx_SetScissorFromRect(CPUState* ctx);   /* render_draw.c, original at 0x800FBBB8 (PSO3_Gx_SetScissorFromRect) */
void port_Gfx_DrawColoredStripRGBA(CPUState* ctx);/* render_draw.c, original at 0x800FBF8C (PSO3_Gfx_DrawColoredStripRGBA) */
void port_Gfx_CopyFrameAndWait(CPUState* ctx);    /* render_draw.c, original at 0x800C8F54 (PSO3_Gfx_CopyFrameAndWait) */
void port_Nj_SetTexListIfNotNull(CPUState* ctx);  /* render_draw.c, original at 0x80149E50 (PSO3_Nj_SetTexListIfNotNull) */
void port_NjStateSave_Dtor(CPUState* ctx);        /* render_draw.c, original at 0x80221934 (PSO3_NjStateSave_Dtor) */
void port_Font_DrawText(CPUState* ctx);           /* render_text.c, original at 0x8015961C (PSO3_Font_DrawText) */
void port_TAeLayer_DrawTransformed(CPUState* ctx);/* render_draw.c, original at 0x8024ED4C (PSO3_TAeLayer_DrawTransformed) */
void port_Light_ApplySceneLight(CPUState* ctx);   /* render_draw.c, original at 0x8008ECB8 (PSO3_Light_ApplySceneLight) */
void port_CardDraw_EndState(CPUState* ctx);       /* render_draw.c, original at 0x802219F8 (PSO3_CardDraw_EndState) */
void port_TCFigureCreatureBase_DrawMotionShadow(CPUState* ctx);/* render_draw.c, original at 0x800A0478 (PSO3_TCFigureCreatureBase_DrawMotionShadow) */
void port_Camera_WorldToView(CPUState* ctx);      /* render_draw.c, original at 0x8001E818 (PSO3_Camera_WorldToView) */
void port_TObj_GetModelNodePos(CPUState* ctx);    /* render_draw.c, original at 0x8007B54C (PSO3_TObj_GetModelNodePos) */
void port_Screen_DrawBorderQuads(CPUState* ctx);  /* render_draw.c, original at 0x80049298 (PSO3_Screen_DrawBorderQuads) */
void port_Font_DrawString(CPUState* ctx);         /* render_text.c, original at 0x800A2C18 (PSO3_Font_DrawString) */
void port_NjNode_MaxReach(CPUState* ctx);         /* render_draw.c, original at 0x8020CA20 (PSO3_NjNode_MaxReach) */
void port_WinIcon_DrawSprite(CPUState* ctx);      /* render_draw.c, original at 0x8016067C (PSO3_WinIcon_DrawSprite) */
void port_TItemEquip_DrawModel(CPUState* ctx);    /* render_draw.c, original at 0x8007B67C (PSO3_TItemEquip_DrawModel) */
void port_AeTimeline_DrawNode(CPUState* ctx);     /* render_draw.c, original at 0x80250564 (PSO3_AeTimeline_DrawNode) */
void port_TObjEnemyBase_ApplyObjectLighting(CPUState* ctx);/* render_draw.c, original at 0x8008EDA0 (PSO3_TObjEnemyBase_ApplyObjectLighting) */
void port_Frame_UpdateAndRender(CPUState* ctx);   /* render_draw.c, original at 0x8004D54C (PSO3_Frame_UpdateAndRender) */
void port_TCardModTex_DrawCardSprite(CPUState* ctx);/* render_draw.c, original at 0x80226418 (PSO3_TCardModTex_DrawCardSprite) */
void port_TObject_RenderChildren(CPUState* ctx);  /* render_draw.c, original at 0x80134750 (PSO3_TObject_RenderChildren) */
void port_TObject_RenderChildrenPass2(CPUState* ctx);/* render_draw.c, original at 0x801346F0 (PSO3_TObject_RenderChildrenPass2) */
void port_TObject_DeleteChildren(CPUState* ctx);  /* render_draw.c, original at 0x801348F0 (PSO3_TObject_DeleteChildren) */
void port_TObject_UpdateChildren(CPUState* ctx);  /* render_draw.c, original at 0x801347B0 (PSO3_TObject_UpdateChildren) */
void port_Color_Modulate(CPUState* ctx);          /* render_draw.c, original at 0x80228548 (PSO3_Color_Modulate) */
void port_AeTrack_Eval1(CPUState* ctx);           /* render_draw.c, original at 0x80250BFC (PSO3_AeTrack_Eval1) */
void port_AeTrack_Eval2(CPUState* ctx);           /* render_draw.c, original at 0x80250C84 (PSO3_AeTrack_Eval2) */
void port_AeTrack_Eval3(CPUState* ctx);           /* render_draw.c, original at 0x80250D30 (PSO3_AeTrack_Eval3) */
void port_AeTrack_EvalQuad(CPUState* ctx);        /* render_draw.c, original at 0x80250ABC (PSO3_AeTrack_EvalQuad) */
void port_AeAnim_FindHook(CPUState* ctx);         /* render_draw.c, original at 0x802507F8 (PSO3_AeAnim_FindHook) */
void port_LayoutElem_Find(CPUState* ctx);         /* render_draw.c, original at 0x8024F0E0 (PSO3_LayoutElem_Find) */
void port_AeLayer_GetElement10(CPUState* ctx);    /* render_draw.c, original at 0x8024FC64 (PSO3_AeLayer_GetElement10) */
void port_Color_LerpARGB(CPUState* ctx);          /* render_draw.c, original at 0x80228724 (PSO3_Color_LerpARGB) */
void port_AeAnim_BuildElementXform(CPUState* ctx);/* render_draw.c, original at 0x80250864 (PSO3_AeAnim_BuildElementXform) */
void port_TItem_EndIndirectDraw(CPUState* ctx);   /* render_draw.c, original at 0x8005C6FC (PSO3_TItem_EndIndirectDraw) */
void port_TItem_EndShadowDraw(CPUState* ctx);     /* render_draw.c, original at 0x8005C77C (PSO3_TItem_EndShadowDraw) */
void port_TItem_EndNoFog(CPUState* ctx);          /* render_draw.c, original at 0x8005C82C (PSO3_TItem_EndNoFog) */
void port_TItem_EndRenderStates(CPUState* ctx);   /* render_draw.c, original at 0x8007AE9C (PSO3_TItem_EndRenderStates) */
void port_TCFrameItem_Render(CPUState* ctx);      /* render_draw.c, original at 0x80212D98 (PSO3_TCFrameItem_Render) */
void port_TCAeFrm_Render(CPUState* ctx);          /* render_draw.c, original at 0x8021DEB0 (PSO3_TCAeFrm_Render) */
void port_QuadSprite_PushInstance(CPUState* ctx); /* render_draw.c, original at 0x800FD970 (PSO3_QuadSprite_PushInstance) */
void port_QuadSprite_ResetLists(CPUState* ctx);   /* render_draw.c, original at 0x800FD9A4 (PSO3_QuadSprite_ResetLists) */
void port_TQuadSpriteSclCol_Render(CPUState* ctx);/* render_draw.c, original at 0x800FE714 (PSO3_TQuadSpriteSclCol_Render) */
void port_TQuadSpriteSclColRot_Render(CPUState* ctx);/* render_draw.c, original at 0x800FEA6C (PSO3_TQuadSpriteSclColRot_Render) */
void port_TFadeStateMachine_Render(CPUState* ctx);/* render_draw.c, original at 0x80268784 (PSO3_TFadeStateMachine_Render) */
void port_ParticleElem0_Render(CPUState* ctx);    /* render_draw.c, original at 0x8003846C (PSO3_ParticleElem0_Render) */
void port_FontCache_CheckGeneration(CPUState* ctx);/* render_text.c, original at 0x800A2924 (PSO3_FontCache_CheckGeneration) */
void port_FontCache_TestGeneration(CPUState* ctx);/* render_text.c, original at 0x800A2988 (PSO3_FontCache_TestGeneration) */
void port_Font_SetupGlyphSprite(CPUState* ctx);   /* render_text.c, original at 0x800A2AF8 (PSO3_Font_SetupGlyphSprite) */
void port_Font_SetGlyphQuadWidth(CPUState* ctx);  /* render_text.c, original at 0x800A2324 (PSO3_Font_SetGlyphQuadWidth) */
void port_BattleRes_GetSpriteUV(CPUState* ctx);   /* render_draw.c, original at 0x80226004 (PSO3_BattleRes_GetSpriteUV) */
void port_AeLayer_GetElement3C(CPUState* ctx);    /* render_draw.c, original at 0x8024FB68 (PSO3_AeLayer_GetElement3C) */
void port_LightParams_Copy(CPUState* ctx);        /* render_draw.c, original at 0x8008E8F8 (PSO3_LightParams_Copy) */
void port_TItemType02_ApplyDrawTransform(CPUState* ctx);/* render_draw.c, original at 0x80089F30 (PSO3_TItemType02_ApplyDrawTransform) */
void port_StageComp_SEProp_DrawWithGlowNode(CPUState* ctx);/* render_draw.c, original at 0x802E28E8 (PSO3_StageComp_SEProp_DrawWithGlowNode) */
void port_TNECFontEORFunction_ParseEscapeCodes(CPUState* ctx);/* render_text.c, original at 0x800A2068 (PSO3_TNECFontEORFunction_ParseEscapeCodes) */
void port_SJIS_ToGlyphIndex(CPUState* ctx);       /* render_text.c, original at 0x800A2700 (PSO3_SJIS_ToGlyphIndex) */
void port_Text_GetCharWidthClass(CPUState* ctx);  /* render_text.c, original at 0x800A2678 (PSO3_Text_GetCharWidthClass) */
void port_TTypewriterText_DrawTypewriterText(CPUState* ctx);/* render_draw.c, original at 0x80161D80 (PSO3_TTypewriterText_DrawTypewriterText) */
void port_UiText_DrawFont10(CPUState* ctx);       /* render_draw.c, original at 0x80226FE8 (PSO3_UiText_DrawFont10) */
void port_CardGlyph_GetSize(CPUState* ctx);       /* render_draw.c, original at 0x802246C4 (PSO3_CardGlyph_GetSize) */
void port_CardModTex_QueueSprite(CPUState* ctx);  /* render_draw.c, original at 0x80226C34 (PSO3_CardModTex_QueueSprite) */
void port_TItem_DrawNodeTree(CPUState* ctx);      /* render_draw.c, original at 0x8005CFA0 (PSO3_TItem_DrawNodeTree) */
void port_TCardReadyFrame_Render(CPUState* ctx);  /* render_draw.c, original at 0x80220F98 (PSO3_TCardReadyFrame_Render) */
void port_Shadow_IsEnabled(CPUState* ctx);        /* render_draw.c, original at 0x800320E8 (PSO3_Shadow_IsEnabled) */
void port_Gx_SetTexCoordGenViaThunk5(CPUState* ctx);/* render_draw.c, original at 0x80251D5C (PSO3_Gx_SetTexCoordGenViaThunk5) */
void port_Gx_SetTexCoordGenViaThunk4(CPUState* ctx);/* render_draw.c, original at 0x800316D4 (PSO3_Gx_SetTexCoordGenViaThunk4) */
void port_LayoutElem_Clear(CPUState* ctx);        /* render_draw.c, original at 0x8024EEE4 (PSO3_LayoutElem_Clear) */
void port_LayoutElem_SetDrawCallback(CPUState* ctx);/* render_draw.c, original at 0x8024EF14 (PSO3_LayoutElem_SetDrawCallback) */
void port_LayoutElem_SetText(CPUState* ctx);      /* render_draw.c, original at 0x8024F038 (PSO3_LayoutElem_SetText) */
void port_LayoutElem_SetTextByIndex(CPUState* ctx);/* render_draw.c, original at 0x8024EFF0 (PSO3_LayoutElem_SetTextByIndex) */
void port_AeAnim_ResetChannelFrames(CPUState* ctx);/* render_draw.c, original at 0x8024EEAC (PSO3_AeAnim_ResetChannelFrames) */
void port_Ae_SetF20(CPUState* ctx);               /* render_draw.c, original at 0x8024F264 (PSO3_Ae_SetF20) */
void port_TCAeFrm_Get8(CPUState* ctx);            /* render_draw.c, original at 0x8024ED20 (PSO3_TCAeFrm_Get8) */
void port_TCAeFrm_GetRectPtr(CPUState* ctx);      /* render_draw.c, original at 0x802132E4 (PSO3_TCAeFrm_GetRectPtr) */
void port_TCAeFrm_SetLoadingFrame(CPUState* ctx); /* render_draw.c, original at 0x8021DA70 (PSO3_TCAeFrm_SetLoadingFrame) */
void port_TCAeFrm_HasOwner(CPUState* ctx);        /* render_draw.c, original at 0x802132EC (PSO3_TCAeFrm_HasOwner) */
void port_TCAeFrm_IsTransformDirty(CPUState* ctx);/* render_draw.c, original at 0x8021DF34 (PSO3_TCAeFrm_IsTransformDirty) */
void port_TCAeFrm_ModifyColor(CPUState* ctx);     /* render_draw.c, original at 0x8021D7D4 (PSO3_TCAeFrm_ModifyColor) */
void port_TCAeFrm_GetExtent(CPUState* ctx);       /* render_draw.c, original at 0x8021D818 (PSO3_TCAeFrm_GetExtent) */
void port_TCAeFrm_GetScale(CPUState* ctx);        /* render_draw.c, original at 0x8021D8C8 (PSO3_TCAeFrm_GetScale) */
void port_TAeLayer_AdvanceFrame(CPUState* ctx);   /* render_draw.c, original at 0x8024F4B4 (PSO3_TAeLayer_AdvanceFrame) */
void port_TCFigureHumor_GetDrawColor(CPUState* ctx);/* render_draw.c, original at 0x80200404 (PSO3_TCFigureHumor_GetDrawColor) */
void port_TCardModTex_GetTexIndexForGroup(CPUState* ctx);/* render_draw.c, original at 0x8022763C (PSO3_TCardModTex_GetTexIndexForGroup) */
void port_StageComp_AnimModelB_GetFadeScale(CPUState* ctx);/* render_draw.c, original at 0x801DBB1C (PSO3_StageComp_AnimModelB_GetFadeScale) */
void port_ParticleElem1_Render(CPUState* ctx);    /* render_draw.c, original at 0x80039CB8 (PSO3_ParticleElem1_Render) */
void port_Camera_ProjectAndTestFront(CPUState* ctx);/* render_draw.c, original at 0x8022841C (PSO3_Camera_ProjectAndTestFront) */
void port_TObjKazariGeyserMizu_Render(CPUState* ctx);/* render_draw.c, original at 0x802793A4 (PSO3_TObjKazariGeyserMizu_Render) */
void port_Gfx_SetupShadowTev(CPUState* ctx);      /* render_draw.c, original at 0x800316FC (PSO3_Gfx_SetupShadowTev) */
void port_Camera_GetViewOffsetNorm(CPUState* ctx);/* render_draw.c, original at 0x8003134C (PSO3_Camera_GetViewOffsetNorm) */
void port_Camera_FovToShadowScale(CPUState* ctx); /* render_draw.c, original at 0x80031B20 (PSO3_Camera_FovToShadowScale) */
void port_Shadow_BuildLightMatrixFromCamera(CPUState* ctx);/* render_draw.c, original at 0x800318A4 (PSO3_Shadow_BuildLightMatrixFromCamera) */
void port_Mesh_OffsetUVArrays(CPUState* ctx);     /* render_draw.c, original at 0x801B37F8 (PSO3_Mesh_OffsetUVArrays) */
void port_Mesh_OffsetUVArrays_Thunk(CPUState* ctx);/* render_draw.c, original at 0x801B37B8 (PSO3_Mesh_OffsetUVArrays_Thunk) */
void port_LayoutElem_SetPackedDrawCallback(CPUState* ctx);/* render_draw.c, original at 0x80224E6C (PSO3_LayoutElem_SetPackedDrawCallback) */
void port_LayoutElem_SetDrawCallback_Thunk4(CPUState* ctx);/* render_draw.c, original at 0x80224E40 (PSO3_LayoutElem_SetDrawCallback_Thunk4) */
void port_TCAeFrm_SetHighlight(CPUState* ctx);    /* render_draw.c, original at 0x80213018 (PSO3_TCAeFrm_SetHighlight) */
void port_TCAeFrm_GetPosition(CPUState* ctx);     /* render_draw.c, original at 0x8021D9C8 (PSO3_TCAeFrm_GetPosition) */
void port_TCAeFrm_GetTopLeft(CPUState* ctx);      /* render_draw.c, original at 0x8021D958 (PSO3_TCAeFrm_GetTopLeft) */
void port_Gx_SetupIndirectTexture(CPUState* ctx); /* render_draw.c, original at 0x8019637C (PSO3_Gx_SetupIndirectTexture) */
void port_StageComp_AnimModelB_DrawWithReflection(CPUState* ctx);/* render_draw.c, original at 0x801DB81C (PSO3_StageComp_AnimModelB_DrawWithReflection) */
void port_TCardModTex_GetLoadedTexList(CPUState* ctx);/* render_draw.c, original at 0x80227EE0 (PSO3_TCardModTex_GetLoadedTexList) */
void port_TCardModTex_FindLoaderSlot(CPUState* ctx);/* render_draw.c, original at 0x8022766C (PSO3_TCardModTex_FindLoaderSlot) */
void port_TParticleCtrl_CopyRgba(CPUState* ctx);  /* render_draw.c, original at 0x80035654 (PSO3_TParticleCtrl_CopyRgba) */
void port_AeObj_UpdateParticleCtrl34(CPUState* ctx);/* render_draw.c, original at 0x8024F2A0 (PSO3_AeObj_UpdateParticleCtrl34) */
void port_AnimCtl_IsPlaying(CPUState* ctx);       /* render_draw.c, original at 0x8021767C (PSO3_AnimCtl_IsPlaying) */
void port_TCFigure_IsAnimPlaying(CPUState* ctx);  /* render_draw.c, original at 0x8021CB48 (PSO3_TCFigure_IsAnimPlaying) */
void port_StageComp_AnimModelB_GetBoardCell(CPUState* ctx);/* render_draw.c, original at 0x801DCC3C (PSO3_StageComp_AnimModelB_GetBoardCell) */
void port_StageComp_AnimModelB_GetSelectedCell(CPUState* ctx);/* render_draw.c, original at 0x801DCCA0 (PSO3_StageComp_AnimModelB_GetSelectedCell) */
void port_TExpireEffectA_CheckExpire(CPUState* ctx);/* render_draw.c, original at 0x80037BBC (PSO3_TExpireEffectA_CheckExpire) */
void port_TExpireEffectB_CheckExpire(CPUState* ctx);/* render_draw.c, original at 0x800393D8 (PSO3_TExpireEffectB_CheckExpire) */
void port_Ae_Get4(CPUState* ctx);                 /* render_draw.c, original at 0x8024F2EC (PSO3_Ae_Get4) */
void port_TAeLayer_GetDrawParams(CPUState* ctx);  /* render_draw.c, original at 0x8024F300 (PSO3_TAeLayer_GetDrawParams) */
void port_TAeLayer_DrawFrame(CPUState* ctx);      /* render_draw.c, original at 0x8024F3C0 (PSO3_TAeLayer_DrawFrame) */
void port_TCAeFrmDice_Render(CPUState* ctx);      /* render_draw.c, original at 0x80214E1C (PSO3_TCAeFrmDice_Render) */
void port_TCAeFrm_ReleaseAeSlot(CPUState* ctx);   /* render_draw.c, original at 0x80213150 (PSO3_TCAeFrm_ReleaseAeSlot) */
void port_LayoutElem_SetDigits(CPUState* ctx);    /* render_draw.c, original at 0x8021E934 (PSO3_LayoutElem_SetDigits) */
void port_TCardModTex_ResolveTexIndex(CPUState* ctx);/* render_draw.c, original at 0x80227380 (PSO3_TCardModTex_ResolveTexIndex) */
void port_CardModTex_GetTexture(CPUState* ctx);   /* render_draw.c, original at 0x802272B0 (PSO3_CardModTex_GetTexture) */
void port_TParticleCtrl_CopyRgba_Thunk(CPUState* ctx);/* render_draw.c, original at 0x8022185C (PSO3_TParticleCtrl_CopyRgba_Thunk) */
void port_Nj_SetupConstantMaterialWith3D(CPUState* ctx);/* render_draw.c, original at 0x802217F0 (PSO3_Nj_SetupConstantMaterialWith3D) */
void port_Gx_SetupTevStagesB(CPUState* ctx);      /* render_draw.c, original at 0x802118F0 (PSO3_Gx_SetupTevStagesB) */
void port_Gx_DisableIndirect(CPUState* ctx);      /* render_draw.c, original at 0x801B3D00 (PSO3_Gx_DisableIndirect) */
void port_Shadow_Disable(CPUState* ctx);          /* render_draw.c, original at 0x80031994 (PSO3_Shadow_Disable) */
void port_Gx_SetTexCoordGen_Thunk3(CPUState* ctx);/* render_draw.c, original at 0x80212A08 (PSO3_Gx_SetTexCoordGen_Thunk3) */
void port_Gx_SetTexCoordGenViaThunk3A(CPUState* ctx);/* render_draw.c, original at 0x8021199C (PSO3_Gx_SetTexCoordGenViaThunk3A) */
void port_Sprite_ClipToWindowRect(CPUState* ctx); /* render_draw.c, original at 0x80158960 (PSO3_Sprite_ClipToWindowRect) */
void port_TObjEnemyBase_UnpackLightColors(CPUState* ctx);/* render_draw.c, original at 0x8009001C (PSO3_TObjEnemyBase_UnpackLightColors) */
void port_CardFont_SjisToGlyph(CPUState* ctx);    /* render_draw.c, original at 0x80224740 (PSO3_CardFont_SjisToGlyph) */
void port_LayoutElem_SetGlyphNumber(CPUState* ctx);/* render_draw.c, original at 0x80224B34 (PSO3_LayoutElem_SetGlyphNumber) */
void port_LayoutElem_SetDrawCallback_Thunk14(CPUState* ctx);/* render_draw.c, original at 0x80224A14 (PSO3_LayoutElem_SetDrawCallback_Thunk14) */
void port_LayoutElem_SetDrawCallback_Thunk15(CPUState* ctx);/* render_draw.c, original at 0x80224A78 (PSO3_LayoutElem_SetDrawCallback_Thunk15) */
void port_TCAeFrm_SetKind38(CPUState* ctx);       /* render_draw.c, original at 0x80213070 (PSO3_TCAeFrm_SetKind38) */
void port_TCAeFrm_SetSecondaryOwner(CPUState* ctx);/* render_draw.c, original at 0x80212A30 (PSO3_TCAeFrm_SetSecondaryOwner) */
void port_LayoutElem_SetKind2(CPUState* ctx);     /* render_draw.c, original at 0x8024EFA4 (PSO3_LayoutElem_SetKind2) */
void port_Nj_SetTexNumAndFlag(CPUState* ctx);     /* render_draw.c, original at 0x80186B14 (PSO3_Nj_SetTexNumAndFlag) */
void port_Nj_ResetTexNumAndFlag(CPUState* ctx);   /* render_draw.c, original at 0x80186AE8 (PSO3_Nj_ResetTexNumAndFlag) */
void port_Gx_DisableIndirect_b(CPUState* ctx);    /* render_draw.c, original at 0x80195FD0 (PSO3_Gx_DisableIndirect_b) */
void port_Color_Modulate_Thunk(CPUState* ctx);    /* render_draw.c, original at 0x80224EDC (PSO3_Color_Modulate_Thunk) */
void port_TCameraCtrl_IsInfOrNan(CPUState* ctx);  /* render_draw.c, original at 0x8002065C (PSO3_TCameraCtrl_IsInfOrNan) */
void port_CardObj_SetXY18(CPUState* ctx);         /* render_draw.c, original at 0x8024F2E0 (PSO3_CardObj_SetXY18) */
void port_CardObj_SetScale28(CPUState* ctx);      /* render_draw.c, original at 0x8024F2CC (PSO3_CardObj_SetScale28) */
void port_Object_GetFloat20(CPUState* ctx);       /* render_draw.c, original at 0x8024F2D8 (PSO3_Object_GetFloat20) */
void port_Global_Get44a0(CPUState* ctx);          /* render_draw.c, original at 0x8021DA78 (PSO3_Global_Get44a0) */
void port_Object_ProcessM(CPUState* ctx);         /* render_draw.c, original at 0x80214604 (PSO3_Object_ProcessM) */
void port_TCFrameItem_Update(CPUState* ctx);      /* render_draw.c, original at 0x80212A7C (PSO3_TCFrameItem_Update) */
void port_TCAeFrm_Update(CPUState* ctx);          /* render_draw.c, original at 0x8021DAD0 (PSO3_TCAeFrm_Update) */
void port_TFadeStateMachine_Update(CPUState* ctx);/* render_draw.c, original at 0x8026887C (PSO3_TFadeStateMachine_Update) */
void port_CardFigure_BeginOverlayDraw(CPUState* ctx);/* render_draw.c, original at 0x80211570 (PSO3_CardFigure_BeginOverlayDraw) */
void port_CardFigure_EndOverlayDraw(CPUState* ctx);/* render_draw.c, original at 0x802110C4 (PSO3_CardFigure_EndOverlayDraw) */
void port_ParticleElem0_Update(CPUState* ctx);    /* render_draw.c, original at 0x80037C60 (PSO3_ParticleElem0_Update) */
void port_ParticleElem1_Update(CPUState* ctx);    /* render_draw.c, original at 0x8003940C (PSO3_ParticleElem1_Update) */
void port_Obj_Get1C(CPUState* ctx);               /* render_draw.c, original at 0x8001E930 (PSO3_Obj_Get1C) */
void port_TestFlagsAt30(CPUState* ctx);           /* render_draw.c, original at 0x8000EFEC (PSO3_TestFlagsAt30) */
void port_TItemEffCane_TestFlags1C0(CPUState* ctx);/* render_draw.c, original at 0x80063BCC (PSO3_TItemEffCane_TestFlags1C0) */
void port_TObjPlayer_DrawExtra_Nop(CPUState* ctx);/* render_draw.c, original at 0x800D8188 (PSO3_TObjPlayer_DrawExtra_Nop) */
void port_TParticleCtrl_CopyRgba_Thunk3(CPUState* ctx);/* render_draw.c, original at 0x800DCC1C (PSO3_TParticleCtrl_CopyRgba_Thunk3) */
void port_Nj_ApplyMaterialState(CPUState* ctx);   /* render_draw.c, original at 0x800DCBD8 (PSO3_Nj_ApplyMaterialState) */
void port_TItemDualTrail_DrawWithTrails(CPUState* ctx);/* render_draw.c, original at 0x8007A8BC (PSO3_TItemDualTrail_DrawWithTrails) */
void port_TItemDualTrail_RenderModelPass3(CPUState* ctx);/* render_draw.c, original at 0x8007A95C (PSO3_TItemDualTrail_RenderModelPass3) */
void port_TItemDualTrail_RenderModel(CPUState* ctx);/* render_draw.c, original at 0x8007AA9C (PSO3_TItemDualTrail_RenderModel) */
void port_TEnvMapModelRenderer_Render(CPUState* ctx);/* render_draw.c, original at 0x802D0A64 (PSO3_TEnvMapModelRenderer_Render) */
void port_TCFigureHumor_DrawBody(CPUState* ctx);  /* render_draw.c, original at 0x801F4C88 (PSO3_TCFigureHumor_DrawBody) */
void port_TCFigurePlayer_DrawModel(CPUState* ctx);/* render_draw.c, original at 0x801F4D74 (PSO3_TCFigurePlayer_DrawModel) */
void port_TOwnerStateSync_Render(CPUState* ctx);  /* render_draw.c, original at 0x801F4BA4 (PSO3_TOwnerStateSync_Render) */
void port_TCFigureHumor_DrawBodyIfOwned(CPUState* ctx);/* render_draw.c, original at 0x80200DF4 (PSO3_TCFigureHumor_DrawBodyIfOwned) */
void port_TCFigureHumor_DrawModel(CPUState* ctx); /* render_draw.c, original at 0x80200DA4 (PSO3_TCFigureHumor_DrawModel) */
void port_TObjPlayer_DrawEnvMapped(CPUState* ctx);/* render_draw.c, original at 0x800CDBDC (PSO3_TObjPlayer_DrawEnvMapped) */
void port_TCAeLayBattle0_Render(CPUState* ctx);   /* render_draw.c, original at 0x80267A28 (PSO3_TCAeLayBattle0_Render) */
void port_TItem_DrawTreeWithModels(CPUState* ctx);/* render_draw.c, original at 0x8005D164 (PSO3_TItem_DrawTreeWithModels) */
void port_TCFigureCreatureBase_Render2(CPUState* ctx);/* render_draw.c, original at 0x8020DB60 (PSO3_TCFigureCreatureBase_Render2) */
void port_TObjPlayer_DrawAttachedParts(CPUState* ctx);/* render_draw.c, original at 0x800D818C (PSO3_TObjPlayer_DrawAttachedParts) */
void port_TCFigureCreatureBase_Render(CPUState* ctx);/* render_draw.c, original at 0x8020DD20 (PSO3_TCFigureCreatureBase_Render) */
void port_ParticlePool_Alloc(CPUState* ctx);      /* render_draw.c, original at 0x80033F08 (PSO3_ParticlePool_Alloc) */
void port_AeAnim_Traverse(CPUState* ctx);         /* render_draw.c, original at 0x80250374 (PSO3_AeAnim_Traverse) */
void port_TCAeFrmDice_Update(CPUState* ctx);      /* render_draw.c, original at 0x80214818 (PSO3_TCAeFrmDice_Update) */
void port_TCFigureCreatureBase_GetOwnerCardData(CPUState* ctx);/* render_draw.c, original at 0x80210960 (PSO3_TCFigureCreatureBase_GetOwnerCardData) */
void port_TCFigureCreatureBase_GetCardSlotObj(CPUState* ctx);/* render_draw.c, original at 0x802109FC (PSO3_TCFigureCreatureBase_GetCardSlotObj) */
void port_TCFigureCreatureBase_GetSlotCardData(CPUState* ctx);/* render_draw.c, original at 0x80210994 (PSO3_TCFigureCreatureBase_GetSlotCardData) */
void port_TCFigureCreatureBase_GetSlotCardSubD8(CPUState* ctx);/* render_draw.c, original at 0x8020C8B8 (PSO3_TCFigureCreatureBase_GetSlotCardSubD8) */
void port_TCFigureCreatureBase_GetBattleSlotEntry(CPUState* ctx);/* render_draw.c, original at 0x802109C8 (PSO3_TCFigureCreatureBase_GetBattleSlotEntry) */
void port_TCFigureCreatureBase_GetMapFolderEntry(CPUState* ctx);/* render_draw.c, original at 0x802129A0 (PSO3_TCFigureCreatureBase_GetMapFolderEntry) */
void port_TCFigureCreatureBase_IsCardDataEmpty(CPUState* ctx);/* render_draw.c, original at 0x8020E76C (PSO3_TCFigureCreatureBase_IsCardDataEmpty) */
void port_TCFigureHumor_GetFlags100(CPUState* ctx);/* render_draw.c, original at 0x80201254 (PSO3_TCFigureHumor_GetFlags100) */
void port_TCFigureCreatureBase_GetU32_164Slot53(CPUState* ctx);/* render_draw.c, original at 0x8020DD18 (PSO3_TCFigureCreatureBase_GetU32_164Slot53) */
void port_TAdDrawLineTask_ClearFlag10(CPUState* ctx);/* render_draw.c, original at 0x80018220 (PSO3_TAdDrawLineTask_ClearFlag10) */
void port_TAdDrawLineCtrl_GetInstance(CPUState* ctx);/* render_draw.c, original at 0x80017DA8 (PSO3_TAdDrawLineCtrl_GetInstance) */
void port_AnimCtl_IsPlayingAndGetSub20(CPUState* ctx);/* render_draw.c, original at 0x8021CADC (PSO3_AnimCtl_IsPlayingAndGetSub20) */
void port_Shadow_SetupSpotProjection(CPUState* ctx);/* render_draw.c, original at 0x800319E4 (PSO3_Shadow_SetupSpotProjection) */
void port_ChrModel_DrawEnvMapTinted(CPUState* ctx);/* render_draw.c, original at 0x801865A0 (PSO3_ChrModel_DrawEnvMapTinted) */
void port_TCAeFrmPhase_Render(CPUState* ctx);     /* render_draw.c, original at 0x802159FC (PSO3_TCAeFrmPhase_Render) */
void port_TParticleCtrl_CopyRgba_Thunk4(CPUState* ctx);/* render_draw.c, original at 0x801D7158 (PSO3_TParticleCtrl_CopyRgba_Thunk4) */
void port_ParticleCtrl_CopyRgba_Thunk4(CPUState* ctx);/* render_draw.c, original at 0x801D7188 (PSO3_ParticleCtrl_CopyRgba_Thunk4) */
void port_TParticleCtrl_CopyRgbaViaThunk4(CPUState* ctx);/* render_draw.c, original at 0x801D707C (PSO3_TParticleCtrl_CopyRgbaViaThunk4) */
void port_ItemMag_SetFade(CPUState* ctx);         /* render_draw.c, original at 0x801D70B8 (PSO3_ItemMag_SetFade) */
void port_TParticleCtrl_CopyRgba_Thunk2(CPUState* ctx);/* render_draw.c, original at 0x801D71DC (PSO3_TParticleCtrl_CopyRgba_Thunk2) */
void port_ParticleCtrl_CopyRgba_Thunk3(CPUState* ctx);/* render_draw.c, original at 0x801D7228 (PSO3_ParticleCtrl_CopyRgba_Thunk3) */
void port_TCAeLayBattle0_UpdateLayers(CPUState* ctx);/* render_draw.c, original at 0x80264110 (PSO3_TCAeLayBattle0_UpdateLayers) */
void port_TCFigure_BeginBoneCapture(CPUState* ctx);/* render_draw.c, original at 0x80211AA8 (PSO3_TCFigure_BeginBoneCapture) */
void port_TCFigureCreatureBase_StopParticleSlot(CPUState* ctx);/* render_draw.c, original at 0x8020BCAC (PSO3_TCFigureCreatureBase_StopParticleSlot) */
void port_TCFigureRiRi_MotionNodeCallback(CPUState* ctx);/* render_draw.c, original at 0x802056D0 (PSO3_TCFigureRiRi_MotionNodeCallback) */
void port_TItemWeapon_UpdateTrailEffect(CPUState* ctx);/* render_draw.c, original at 0x800794B8 (PSO3_TItemWeapon_UpdateTrailEffect) */
void port_TCAeFrmPhase_Update(CPUState* ctx);     /* render_draw.c, original at 0x80215608 (PSO3_TCAeFrmPhase_Update) */
void port_Motion_IsFrameInClip(CPUState* ctx);    /* render_draw.c, original at 0x802CF610 (PSO3_Motion_IsFrameInClip) */
void port_Motion_IsFrameInClipViaThunk(CPUState* ctx);/* render_draw.c, original at 0x802CF580 (PSO3_Motion_IsFrameInClipViaThunk) */
void port_TCFigureCreatureBase_GetPosAndRot(CPUState* ctx);/* render_draw.c, original at 0x802107AC (PSO3_TCFigureCreatureBase_GetPosAndRot) */
void port_TCFigureCreatureBase_GetFrameTime(CPUState* ctx);/* render_draw.c, original at 0x80210A98 (PSO3_TCFigureCreatureBase_GetFrameTime) */
void port_TCFigureMotion_GetPosAndRot(CPUState* ctx);/* render_draw.c, original at 0x80212624 (PSO3_TCFigureMotion_GetPosAndRot) */
void port_TCFigureMotion_AdvanceMotion(CPUState* ctx);/* render_draw.c, original at 0x802126B8 (PSO3_TCFigureMotion_AdvanceMotion) */
void port_TCFigureCreatureBase_GetHoverOffset(CPUState* ctx);/* render_draw.c, original at 0x8020C844 (PSO3_TCFigureCreatureBase_GetHoverOffset) */
void port_TCFigureCreatureBase_IsDeadOrOverDamaged(CPUState* ctx);/* render_draw.c, original at 0x8020BF00 (PSO3_TCFigureCreatureBase_IsDeadOrOverDamaged) */
void port_TCFigureCreatureBase_SyncOwnerState(CPUState* ctx);/* render_draw.c, original at 0x8020BF70 (PSO3_TCFigureCreatureBase_SyncOwnerState) */
void port_TAeObject_Update(CPUState* ctx);        /* render_draw.c, original at 0x8024FCE0 (PSO3_TAeObject_Update) */
void port_TCFigureCreatureBase_UpdateStatusAura(CPUState* ctx);/* render_draw.c, original at 0x8020A0EC (PSO3_TCFigureCreatureBase_UpdateStatusAura) */
void port_TObjMotion_TestFlagB0(CPUState* ctx);   /* render_draw.c, original at 0x800A0A68 (PSO3_TObjMotion_TestFlagB0) */
void port_TObjMotion_ClearFlagsB0(CPUState* ctx); /* render_draw.c, original at 0x80042A50 (PSO3_TObjMotion_ClearFlagsB0) */
void port_TObjMotion_GetMotionPtr(CPUState* ctx); /* render_draw.c, original at 0x800A0244 (PSO3_TObjMotion_GetMotionPtr) */
void port_TObjMotion_CacheMotionPtr(CPUState* ctx);/* render_draw.c, original at 0x800A021C (PSO3_TObjMotion_CacheMotionPtr) */
void port_TObjMotion_SetMotionFlag80(CPUState* ctx);/* render_draw.c, original at 0x800A0A54 (PSO3_TObjMotion_SetMotionFlag80) */
void port_TObjMotion_BeginMotion(CPUState* ctx);  /* render_draw.c, original at 0x800A0804 (PSO3_TObjMotion_BeginMotion) */
void port_TObjMotion_AdvanceMotion(CPUState* ctx);/* render_draw.c, original at 0x800A0BAC (PSO3_TObjMotion_AdvanceMotion) */
void port_StageComp_ChildHost_GetFigureAnimFlags(CPUState* ctx);/* render_draw.c, original at 0x8021A110 (PSO3_StageComp_ChildHost_GetFigureAnimFlags) */
void port_Obj_UpdateSineMotionAlt3(CPUState* ctx);/* render_draw.c, original at 0x8005A1A8 (PSO3_Obj_UpdateSineMotionAlt3) */
void port_TCCPlayerTexLoad_Update(CPUState* ctx); /* render_draw.c, original at 0x802C8A40 (PSO3_TCCPlayerTexLoad_Update) */
void port_TCFrameItem_Get_20(CPUState* ctx);      /* render_draw.c, original at 0x80201DA0 (PSO3_TCFrameItem_Get_20) */
void port_Struct3c_CopyU16Floats(CPUState* ctx);  /* render_draw.c, original at 0x8024FBD8 (PSO3_Struct3c_CopyU16Floats) */
void port_Struct20_CopyFloats(CPUState* ctx);     /* render_draw.c, original at 0x800A2ED0 (PSO3_Struct20_CopyFloats) */
void port_Struct20_CopyWordFloats(CPUState* ctx); /* render_draw.c, original at 0x8022790C (PSO3_Struct20_CopyWordFloats) */
void port_BitsToFloat(CPUState* ctx);             /* render_draw.c, original at 0x8009F508 (PSO3_BitsToFloat) */
void port_Math_FloatBits(CPUState* ctx);          /* render_draw.c, original at 0x8009F4F4 (PSO3_Math_FloatBits) */
void port_Window_ScaleRect(CPUState* ctx);        /* render_draw.c, original at 0x801585A0 (PSO3_Window_ScaleRect) */
void port_TCardReadyFrame_IsReadyByTimer(CPUState* ctx);/* render_draw.c, original at 0x8021F29C (PSO3_TCardReadyFrame_IsReadyByTimer) */
void port_TCardReadyFrame_GetScale(CPUState* ctx);/* render_draw.c, original at 0x8021F224 (PSO3_TCardReadyFrame_GetScale) */
void port_TCardReadyFrame_TickReadyTimer(CPUState* ctx);/* render_draw.c, original at 0x8021E464 (PSO3_TCardReadyFrame_TickReadyTimer) */
void port_TCardReadyFrame_Update(CPUState* ctx);  /* render_draw.c, original at 0x80220914 (PSO3_TCardReadyFrame_Update) */
void port_TObject_RenderFlaggedChildren(CPUState* ctx);/* render_draw.c, original at 0x80134688 (PSO3_TObject_RenderFlaggedChildren) */
void port_TItem_Render(CPUState* ctx);            /* render_draw.c, original at 0x8005E338 (PSO3_TItem_Render) */
void port_StageComp_AnimModelB_BoardToWorld(CPUState* ctx);/* render_draw.c, original at 0x801DB9AC (PSO3_StageComp_AnimModelB_BoardToWorld) */
void port_ItemPMT_GetPhotonColor(CPUState* ctx);  /* render_draw.c, original at 0x80077DE4 (PSO3_ItemPMT_GetPhotonColor) */
void port_TItemEquip_GetPhotonColor(CPUState* ctx);/* render_draw.c, original at 0x8007B068 (PSO3_TItemEquip_GetPhotonColor) */
void port_Window_AnimateRectStep(CPUState* ctx);  /* render_draw.c, original at 0x80150CB0 (PSO3_Window_AnimateRectStep) */
void port_CardDraw_DrawCardAtCalculatedPoint(CPUState* ctx);/* render_draw.c, original at 0x802251F8 (PSO3_CardDraw_DrawCardAtCalculatedPoint) */
void port_StageComp_ChildHost_PickIdleAnim(CPUState* ctx);/* render_draw.c, original at 0x80216528 (PSO3_StageComp_ChildHost_PickIdleAnim) */
void port_StageComp_ChildHost_IsIdleAnimHolding(CPUState* ctx);/* render_draw.c, original at 0x802166E8 (PSO3_StageComp_ChildHost_IsIdleAnimHolding) */
void port_StageComp_ChildHost_IsIdleAnimFinished(CPUState* ctx);/* render_draw.c, original at 0x8021671C (PSO3_StageComp_ChildHost_IsIdleAnimFinished) */
void port_TCardPsoText2_ResetThunk(CPUState* ctx);/* render_draw.c, original at 0x802C8D90 (PSO3_TCardPsoText2_ResetThunk) */
void port_TCardPsoText2_Reset_Thunk(CPUState* ctx);/* render_draw.c, original at 0x802C9244 (PSO3_TCardPsoText2_Reset_Thunk) */
void port_TCardPsoText2_Reset_Thunk2(CPUState* ctx);/* render_draw.c, original at 0x802C91DC (PSO3_TCardPsoText2_Reset_Thunk2) */
void port_TCardPsoText2_ResetViaThunk2(CPUState* ctx);/* render_draw.c, original at 0x802C937C (PSO3_TCardPsoText2_ResetViaThunk2) */
void port_TScreenCaptureEffect_GetFlag10(CPUState* ctx);/* render_draw.c, original at 0x800314C8 (PSO3_TScreenCaptureEffect_GetFlag10) */
void port_TAeObject_UpdateLoad(CPUState* ctx);    /* render_draw.c, original at 0x8024F890 (PSO3_TAeObject_UpdateLoad) */
void port_StageComp_AnimModelB_RenderBoard(CPUState* ctx);/* render_draw.c, original at 0x801DBC00 (PSO3_StageComp_AnimModelB_RenderBoard) */
void port_TParticleCtrl_Update(CPUState* ctx);    /* render_draw.c, original at 0x80034C10 (PSO3_TParticleCtrl_Update) */
void port_TIconList_Update(CPUState* ctx);        /* render_draw.c, original at 0x80286388 (PSO3_TIconList_Update) */
void port_TCardAeFrmRenderer_Update(CPUState* ctx);/* render_draw.c, original at 0x8030C504 (PSO3_TCardAeFrmRenderer_Update) */
void port_LayoutElem_DrawTextBoxed(CPUState* ctx);/* render_draw.c, original at 0x8022341C (PSO3_LayoutElem_DrawTextBoxed) */
void port_ParticleElem2_Update(CPUState* ctx);    /* render_draw.c, original at 0x8003A930 (PSO3_ParticleElem2_Update) */
void port_BattleHud_DrawSetCardEntry(CPUState* ctx);/* render_draw.c, original at 0x802642C0 (PSO3_BattleHud_DrawSetCardEntry) */
void port_ParticleElem2_Render(CPUState* ctx);    /* render_draw.c, original at 0x8003AEAC (PSO3_ParticleElem2_Render) */
void port_BattleHud_LayoutSetCardRow(CPUState* ctx);/* render_draw.c, original at 0x80263B10 (PSO3_BattleHud_LayoutSetCardRow) */
void port_TCAeLayDiceCharge_Update(CPUState* ctx);/* render_draw.c, original at 0x802BCCA0 (PSO3_TCAeLayDiceCharge_Update) */
void port_TCCPlayerTexCtrl_Update(CPUState* ctx); /* render_draw.c, original at 0x802C9BC0 (PSO3_TCCPlayerTexCtrl_Update) */
void port_Board_DrawRangeOverlay(CPUState* ctx);  /* render_draw.c, original at 0x8021ED8C (PSO3_Board_DrawRangeOverlay) */
void port_LayoutElem_DrawDigits(CPUState* ctx);   /* render_draw.c, original at 0x8021E520 (PSO3_LayoutElem_DrawDigits) */
void port_TCAeLayWinLose_Update(CPUState* ctx);   /* render_draw.c, original at 0x8021602C (PSO3_TCAeLayWinLose_Update) */
void port_TCAeLayTurn_Update(CPUState* ctx);      /* render_draw.c, original at 0x802B5960 (PSO3_TCAeLayTurn_Update) */
void port_TCAeFrmBigCard_UpdateCardFlip(CPUState* ctx);/* render_draw.c, original at 0x80213F6C (PSO3_TCAeFrmBigCard_UpdateCardFlip) */
void port_TFogCtrl_Update(CPUState* ctx);         /* render_draw.c, original at 0x8004EF58 (PSO3_TFogCtrl_Update) */
void port_ParticleElem_SpawnRegisteredAlt(CPUState* ctx);/* render_draw.c, original at 0x8003A400 (PSO3_ParticleElem_SpawnRegisteredAlt) */
void port_ParticleElem0_Ctor(CPUState* ctx);      /* render_draw.c, original at 0x80038A70 (PSO3_ParticleElem0_Ctor) */
void port_AnimScript_EvalAndCallPair(CPUState* ctx);/* render_draw.c, original at 0x8011BC84 (PSO3_AnimScript_EvalAndCallPair) */
void port_TCAeFrmOneLine_Update(CPUState* ctx);
void port_TCAeLayPreDice_Update(CPUState* ctx);     /* render_draw.c, original at 0x802AB304 (PSO3_TCAeLayPreDice_Update) */     /* render_draw.c, original at 0x802150B4 (PSO3_TCAeFrmOneLine_Update) */
void port_Nj_InitMatrixStack(CPUState* ctx);      /* ninja.c, original at 0x8038D43C (Nj_InitMatrixStack) */
void port_Nj_InitLights(CPUState* ctx);           /* ninja.c, original at 0x8038D4A0 (Nj_InitLights) */
void port_Nj_LightEnable(CPUState* ctx);          /* ninja.c, original at 0x8038DAC0 (Nj_LightEnable) */
void port_Nj_LightPos(CPUState* ctx);             /* ninja.c, original at 0x8038DB38 (Nj_LightPos) */
void port_Nj_FogDefaults(CPUState* ctx);          /* ninja.c, original at 0x803912D8 (Nj_FogDefaults) */
void port_Nj_TranslateCurPS(CPUState* ctx);       /* ninja.c, original at 0x80390EA8 (Nj_TranslateCurPS) */
void port_Nj_SinCosFast(CPUState* ctx);           /* ninja.c, original at 0x80390F0C (Nj_SinCosFast) */
void port_Nj_RotateXCurPS(CPUState* ctx);         /* ninja.c, original at 0x80390F2C (Nj_RotateXCurPS) */
void port_Nj_LoadPosMtx(CPUState* ctx);           /* ninja.c, original at 0x80390F84 (Nj_LoadPosMtx) */
void port_Nj_LoadTexMtx(CPUState* ctx);           /* ninja.c, original at 0x80390FBC (Nj_LoadTexMtx) */
void port_Nj_PushColumnMajor(CPUState* ctx);      /* ninja.c, original at 0x80391138 (Nj_PushColumnMajor) */
void port_Nj_UnitCurrent(CPUState* ctx);          /* ninja.c, original at 0x803911C8 (Nj_UnitCurrent) */
void port_Nj_PushUnit(CPUState* ctx);             /* ninja.c, original at 0x80391200 (Nj_PushUnit) */
void port_Nj_Nop(CPUState* ctx);                  /* ninja.c, original at 0x803914B0 (Nj_2DEndNop) */
void port_Nj_2DCallEnd(CPUState* ctx);            /* ninja.c, original at 0x80391C64 (Nj_2DUVEnd) */
void port_Nj_2DTexturedSetup(CPUState* ctx);      /* ninja.c, original at 0x80391DD0 (Nj_2DTexturedSetup) */
void port_Nj_2DColourSetup(CPUState* ctx);        /* ninja.c, original at 0x8038DF7C (Nj_2DColourSetup) */
void port_Nj_Draw2DUV(CPUState* ctx);             /* ninja.c, original at 0x80391C18 (Nj_Draw2DUV) */
void port_Nj_Draw2DColour(CPUState* ctx);         /* ninja.c, original at 0x8038DD8C (Nj_Draw2DColour) */
void port_Nj_SetCurrent3x3(CPUState* ctx);        /* ninja.c, original at 0x80392190 (Nj_SetCurrent3x3) */
void port_Nj_Tex_LoadByKind(CPUState* ctx);       /* ninja_tex.c, original at 0x8038BE38 (Nj_Tex_LoadByKind) */
void port_Nj_Tex_LoadMemory(CPUState* ctx);       /* ninja_tex.c, original at 0x8038C078 (Nj_Tex_LoadMemory) */
void port_Nj_Tex_LoadSlotOnly(CPUState* ctx);     /* ninja_tex.c, original at 0x8038C1C4 (Nj_Tex_LoadSlotOnly) */
void port_Nj_Tex_LoadEmpty(CPUState* ctx);        /* ninja_tex.c, original at 0x8038C290 (Nj_Tex_LoadEmpty) */
void port_Nj_Tex_LoadList(CPUState* ctx);         /* ninja_tex.c, original at 0x8038C3AC (Nj_Tex_LoadList) */
void port_Nj_SwapValue(CPUState* ctx);            /* ninja_tex.c, original at 0x8038CA54 (Nj_SwapValue) */
void port_Nj_Chunk_Begin(CPUState* ctx);          /* ninja_tex.c, original at 0x8038C47C (Nj_Chunk_Begin) */
void port_Nj_Chunk_Take(CPUState* ctx);           /* ninja_tex.c, original at 0x8038C488 (Nj_Chunk_Take) */
void port_Nj_Chunk_Seek(CPUState* ctx);           /* ninja_tex.c, original at 0x8038C49C (Nj_Chunk_Seek) */
void port_Nj_Copy2(CPUState* ctx);                /* ninja_tex.c, original at 0x8038C4D4 (Nj_Copy2) */
void port_Nj_Copy4(CPUState* ctx);                /* ninja_tex.c, original at 0x8038C4F0 (Nj_Copy4) */
void port_Nj_Gvm_RecordSize(CPUState* ctx);       /* ninja_tex.c, original at 0x8038C658 (Nj_Gvm_RecordSize) */
void port_Nj_Chunk_ToGvrt(CPUState* ctx);         /* ninja_tex.c, original at 0x8038C6A8 (Nj_Chunk_ToGvrt) */
void port_Nj_MemCopy16(CPUState* ctx);            /* ninja_tex.c, original at 0x8038CEF4 (Nj_MemCopy16) */
void port_Nj_MemCopy32(CPUState* ctx);            /* ninja_tex.c, original at 0x8038CF18 (Nj_MemCopy32) */
void port_Nj_MemSet(CPUState* ctx);               /* ninja_tex.c, original at 0x8038CF3C (Nj_MemSet) */
void port_SysHeap_Init(CPUState* ctx);            /* ninja_tex.c, original at 0x8038CF60 (SysHeap_Init) */
void port_SysHeap_Calloc(CPUState* ctx);          /* ninja_tex.c, original at 0x8038CFC0 (SysHeap_Calloc) */
void port_SysHeap_Check(CPUState* ctx);           /* ninja_tex.c, original at 0x8038D018 (SysHeap_Check) */
void port_SysHeap_OsAlloc(CPUState* ctx);         /* ninja_tex.c, original at 0x8038D060 (SysHeap_OsAlloc) */
void port_SysHeap_OsFree(CPUState* ctx);          /* ninja_tex.c, original at 0x8038D088 (SysHeap_OsFree) */
void port_SysHeap_OsCalloc(CPUState* ctx);        /* ninja_tex.c, original at 0x8038D0B0 (SysHeap_OsCalloc) */
void port_SysHeap_Realloc(CPUState* ctx);         /* ninja_tex.c, original at 0x8038D104 (SysHeap_Realloc) */
void port_Nj_InitGX(CPUState* ctx);               /* ninja_state.c, original at 0x8038B834 (PSO3_Nj_InitGX) */
void port_Nj_ShowFirstFrame(CPUState* ctx);       /* ninja_state.c, original at 0x8038B9F0 (Nj_ShowFirstFrame) */
void port_Nj_InitView(CPUState* ctx);             /* ninja_state.c, original at 0x8038BA3C (Nj_InitView) */
void port_Nj_InitViewDefaults(CPUState* ctx);     /* ninja_state.c, original at 0x8038BA5C (Nj_InitViewDefaults) */
void port_Nj_TlutRegion(CPUState* ctx);           /* ninja_state.c, original at 0x8038BB24 (Nj_TlutRegion) */
void port_Nj_XfbSize(CPUState* ctx);              /* ninja_state.c, original at 0x8038BB38 (Nj_XfbSize) */
void port_Nj_SetVSyncHook(CPUState* ctx);         /* ninja_state.c, original at 0x8038BB84 (Nj_SetVSyncHook) */
void port_njSetTvFormat(CPUState* ctx);           /* ninja_state.c, original at 0x8038BB8C (njSetTvFormat) */
void port_Nj_InitSinCos(CPUState* ctx);           /* ninja_state.c, original at 0x8038BC48 (Nj_InitSinCos) */
void port_Nj_SetFogFlags(CPUState* ctx);          /* ninja_state.c, original at 0x8038BD3C (Nj_SetFogFlags) */
void port_Nj_InitTexNames(CPUState* ctx);         /* ninja_state.c, original at 0x8038BD44 (Nj_InitTexNames) */
void port_Nj_SetAlphaRef(CPUState* ctx);          /* ninja_state.c, original at 0x8038A4C4 (Nj_SetAlphaRef) */
void port_Nj_SetArrayHook(CPUState* ctx);         /* ninja_state.c, original at 0x8038AA98 (Nj_SetArrayHook) */
void port_Nj_SetDrawMode(CPUState* ctx);          /* ninja_state.c, original at 0x8038AF88 (Nj_SetDrawMode) */
void port_Nj_SetStateECE0(CPUState* ctx);         /* ninja_state.c, original at 0x8038AF90 (Nj_SetStateECE0) */
void port_Nj_SetReserved77(CPUState* ctx);        /* ninja_state.c, original at 0x8038AF98 (Nj_SetReserved77) */
void port_Nj_SetReserved78(CPUState* ctx);        /* ninja_state.c, original at 0x8038AFAC (Nj_SetReserved78) */
void port_Nj_SetAfterDrawHook(CPUState* ctx);     /* ninja_state.c, original at 0x8038AFC0 (Nj_SetAfterDrawHook) */
void port_Nj_SetAltBlend(CPUState* ctx);          /* ninja_state.c, original at 0x8038AFC8 (Nj_SetAltBlend) */
void port_Nj_SetMotionNodeHook(CPUState* ctx);    /* ninja_state.c, original at 0x8038AFE8 (Nj_SetMotionNodeHook) */
void port_Nj_DrawMotionTree(CPUState* ctx);       /* ninja_state.c, original at 0x8038B29C (Nj_DrawMotionTree) */
void port_Nj_SelectTexList(CPUState* ctx);        /* ninja_state.c, original at 0x8038B334 (Nj_SelectTexList) */
void port_Nj_DefaultParams(CPUState* ctx);        /* ninja_state.c, original at 0x8038B34C (Nj_DefaultParams) */
void port_Nj_SetAlphaRefValue(CPUState* ctx);     /* ninja_state.c, original at 0x8038B504 (Nj_SetAlphaRefValue) */
void port_Nj_InitVideo(CPUState* ctx);            /* ninja_state.c, original at 0x8038B50C (Nj_InitVideo) */
void port_Nj_EndFrame(CPUState* ctx);             /* ninja_state.c, original at 0x8038B668 (Nj_EndFrame) */
void port_Nj_FlipFrame(CPUState* ctx);            /* ninja_state.c, original at 0x8038B688 (Nj_FlipFrame) */
void port_Nj_CallVSyncHook(CPUState* ctx);        /* ninja_state.c, original at 0x8038B740 (Nj_CallVSyncHook) */
void port_Nj_SetVideoConfig(CPUState* ctx);       /* ninja_state.c, original at 0x8038B770 (Nj_SetVideoConfig) */
void port_Nj_SetVideoMode(CPUState* ctx);         /* ninja_state.c, original at 0x8038B7DC (Nj_SetVideoMode) */
void port_Nj_Tex_InitHeader(CPUState* ctx);       /* ninja_tex.c, original at 0x8038978C (Nj_Tex_InitHeader) */
void port_Nj_Tex_BufferSize(CPUState* ctx);       /* ninja_tex.c, original at 0x8038983C (Nj_Tex_BufferSize) */
void port_Nj_Tex_AllocImage(CPUState* ctx);       /* ninja_tex.c, original at 0x80389894 (Nj_Tex_AllocImage) */
void port_Nj_Tex_FreeImage(CPUState* ctx);        /* ninja_tex.c, original at 0x803898EC (Nj_Tex_FreeImage) */
void port_Nj_Tex_Zero(CPUState* ctx);             /* ninja_tex.c, original at 0x8038991C (Nj_Tex_Zero) */
void port_CardAbility_ResolveTargets(CPUState* ctx);         /* select.c, original at 0x8024B608 (PSO3_CardAbility_ResolveTargets) */
void port_Player_IsAssistImmune(CPUState* ctx);              /* assist.c, original at 0x80269288 (PSO3_Player_IsAssistImmune) */
void port_AssistMgr_RefreshCodes(CPUState* ctx);             /* assist.c, original at 0x802696F4 (PSO3_AssistMgr_RefreshCodes) */
void port_AssistList_Rebuild(CPUState* ctx);                 /* assist.c, original at 0x802695A4 (PSO3_AssistList_Rebuild) */
void port_AssistList_BuildEffectCodes(CPUState* ctx);        /* assist.c, original at 0x80269354 (PSO3_AssistList_BuildEffectCodes) */
void port_AssistList_GetEffectCodeAt(CPUState* ctx);         /* assist.c, original at 0x8026925C (PSO3_AssistList_GetEffectCodeAt) */
void port_Card_IsStoryCharOwned(CPUState* ctx);              /* state.c, original at 0x801E9AA4 (PSO3_Card_IsStoryCharOwned) */
void port_Battle_GetCardRecordForPlayer(CPUState* ctx);      /* state.c, original at 0x801E97F0 (PSO3_Battle_GetCardRecordForPlayer) */
void port_TCMapFolder_GetSeatOrActivePlayerObj(CPUState* ctx); /* state.c, original at 0x801DF514 (PSO3_TCMapFolder_GetSeatOrActivePlayerObj) */
void port_Collision_RayTriangle(CPUState* ctx);           /* state.c, original at 0x80027B64 (PSO3_Collision_RayTriangle) */
void port_ActionRec_Copy(CPUState* ctx);                 /* state.c, original at 0x801ECE78 (PSO3_ActionRec_Copy) */
void port_CardState_Copy(CPUState* ctx);                 /* state.c, original at 0x801E31E8 (PSO3_CardState_Copy) */
void port_Struct60_Copy(CPUState* ctx);                  /* state.c, original at 0x8022553C (PSO3_Struct60_Copy) */
void port_CardSlotState_Copy(CPUState* ctx);             /* state.c, original at 0x801EDB50 (PSO3_CardSlotState_Copy) */
void port_TCardRuler_PhaseTimerReset(CPUState* ctx);     /* rules.c, original at 0x801EFDB4 (PSO3_TCardRuler_PhaseTimerReset) */
void port_Buffer_ReadByte(CPUState* ctx);               /* rules.c, original at 0x80316990 (PSO3_Buffer_ReadByte) */
void port_Random_StepLfsr(CPUState* ctx);               /* rules.c, original at 0x80316AFC (PSO3_Random_StepLfsr) */
void port_Mem_CopyThunk2(CPUState* ctx);                /* rules.c, original at 0x803169D4 (PSO3_Mem_CopyThunk2) */
void port_V2Crypt_Crypt(CPUState* ctx);                 /* rules.c, original at 0x8002A6D4 (PSO3_V2Crypt_Crypt) */
void port_V2Crypt_Mix(CPUState* ctx);                   /* rules.c, original at 0x8002A794 (PSO3_V2Crypt_Mix) */
void port_V2Crypt_Next(CPUState* ctx);                  /* rules.c, original at 0x8002A73C (PSO3_V2Crypt_Next) */
void port_Stream_ReadByteAdvance(CPUState* ctx);        /* rules.c, original at 0x80316AE8 (PSO3_Stream_ReadByteAdvance) */
void port_Gx_ComputeOffset2(CPUState* ctx);             /* rules.c, original at 0x80197310 (PSO3_Gx_ComputeOffset2) */
void port_TV3Crypt_V3Crypt_Mix(CPUState* ctx);          /* rules.c, original at 0x801D959C (PSO3_TV3Crypt_V3Crypt_Mix) */
void port_TV3Crypt_V3Crypt_Init(CPUState* ctx);         /* rules.c, original at 0x801D9600 (PSO3_TV3Crypt_V3Crypt_Init) */
void port_Kbd_IsCtrlHeld(CPUState* ctx);                /* rules.c, original at 0x8008CEB8 (PSO3_Kbd_IsCtrlHeld) */
void port_Pad_UpdateHoldCounter(CPUState* ctx);         /* rules.c, original at 0x800CA3C8 (PSO3_Pad_UpdateHoldCounter) */
void port_Pad_UpdateHoldCounters(CPUState* ctx);        /* rules.c, original at 0x800CA3EC (PSO3_Pad_UpdateHoldCounters) */
void port_EnvSound_GetField(CPUState* ctx);             /* rules.c, original at 0x8014B418 (PSO3_EnvSound_GetField) */
void port_Kbd_IsShiftHeld(CPUState* ctx);               /* rules.c, original at 0x8008D014 (PSO3_Kbd_IsShiftHeld) */
void port_Kbd_IsAltHeld(CPUState* ctx);                 /* rules.c, original at 0x8008CFE8 (PSO3_Kbd_IsAltHeld) */
void port_UIObject_SetFlag0x10(CPUState* ctx);          /* rules.c, original at 0x80018538 (PSO3_UIObject_SetFlag0x10) */
void port_SplitScreen_IsActive(CPUState* ctx);                  /* rules.c, original at 0x800C64F0 (PSO3_SplitScreen_IsActive) */
void port_Kbd_IsKeyDown_Thunk(CPUState* ctx);           /* rules.c, original at 0x800C9290 (PSO3_Kbd_IsKeyDown_Thunk) */
void port_Kbd_NoModifiers_ThunkA(CPUState* ctx);        /* rules.c, original at 0x800C91C8 (PSO3_Kbd_NoModifiers_ThunkA) */
void port_Kbd_PopQueuedChar(CPUState* ctx);             /* rules.c, original at 0x800CA14C (PSO3_Kbd_PopQueuedChar) */
void port_TObj_GetU16_1C_Thunk(CPUState* ctx);          /* rules.c, original at 0x8012D754 (PSO3_TObj_GetU16_1C_Thunk) */
void port_TQuadSpriteBase_Ctor(CPUState* ctx);          /* rules.c, original at 0x800FDA74 (PSO3_TQuadSpriteBase_Ctor) */
void port_Nj_GetPeripheral(CPUState* ctx);              /* rules.c, original at 0x8038D318 (PSO3_Nj_GetPeripheral) */
void port_TBinModel_Release(CPUState* ctx);             /* rules.c, original at 0x8001C7F8 (PSO3_TBinModel_Release) */
void port_Pad_MapControllers(CPUState* ctx);            /* rules.c, original at 0x800C9DDC (PSO3_Pad_MapControllers) */
void port_BattleScene_FrameTick(CPUState* ctx);         /* rules.c, original at 0x800C6D68 (PSO3_BattleScene_FrameTick) */
void port_TAdDrawLineTask_RenderAndClear(CPUState* ctx); /* rules.c, original at 0x80133938 (PSO3_TAdDrawLineTask_RenderAndClear) */
void port_IndirectInfo_Load(CPUState* ctx);             /* rules.c, original at 0x801975EC (PSO3_IndirectInfo_Load) */
void port_RelFile_ApplyRelocations(CPUState* ctx);      /* rules.c, original at 0x8004D334 (PSO3_RelFile_ApplyRelocations) */
void port_Kbd_IsKeyDown(CPUState* ctx);                 /* rules.c, original at 0x8008D0CC (PSO3_Kbd_IsKeyDown) */
void port_Kbd_GetLayoutKind(CPUState* ctx);             /* rules.c, original at 0x8008D108 (PSO3_Kbd_GetLayoutKind) */
void port_Kbd_NoModifiers(CPUState* ctx);               /* rules.c, original at 0x8008CE54 (PSO3_Kbd_NoModifiers) */
void port_SplitScreen_GateValue(CPUState* ctx);           /* rules.c, original at 0x8012EA50 (PSO3_SplitScreen_GateValue) */
void port_TObjFieldBase_GetU16_1C(CPUState* ctx);       /* rules.c, original at 0x8000F0E0 (PSO3_TObjFieldBase_GetU16_1C) */
void port_QuadSprites_Init(CPUState* ctx);              /* rules.c, original at 0x800FDE8C (PSO3_QuadSprites_Init) */
void port_SysHeap_Free_Thunk3(CPUState* ctx);           /* rules.c, original at 0x8001B848 (PSO3_SysHeap_Free_Thunk3) */
void port_rand(CPUState* ctx);                          /* rules.c, original at 0x80346500 (rand) */
void port_OperatorNew(CPUState* ctx);                   /* rules.c, original at 0x800A5494 (PSO3_OperatorNew) */
void port_Mem_FillForward(CPUState* ctx);               /* rules.c, original at 0x8000E414 (PSO3_Mem_FillForward) */
void port_DCStoreRange(CPUState* ctx);                  /* rules.c, original at 0x80318FB4 (DCStoreRange) */
void port_DCFlushRange(CPUState* ctx);                  /* rules.c, original at 0x80318F84 (DCFlushRange) */
void port_DCInvalidateRange(CPUState* ctx);             /* rules.c, original at 0x80318F58 (DCInvalidateRange) */
void port_strncpy(CPUState* ctx);                       /* rules.c, original at 0x8034791C (strncpy) */
void port_Shadow_RenderToTexture(CPUState* ctx);        /* rules.c, original at 0x80031C80 (PSO3_Shadow_RenderToTexture) */
void port_strlen(CPUState* ctx);                        /* rules.c, original at 0x80347A18 (strlen) */
void port_OperatorDelete(CPUState* ctx);                /* rules.c, original at 0x800A546C (PSO3_OperatorDelete) */
void port_TShopSequenceFactory_Ret0Slot4(CPUState* ctx); /* rules.c, original at 0x8012DE5C (PSO3_TShopSequenceFactory_Ret0Slot4) */
void port_Heap_Alloc(CPUState* ctx);                   /* rules.c, original at 0x80134514 (PSO3_Heap_Alloc) */
void port_OSGetSystemTime(CPUState* ctx);              /* rules.c, original at 0x8031E738 (__OSGetSystemTime) */
void port_Task_RunUpdateMasks(CPUState* ctx);          /* rules.c, original at 0x800C6E3C (PSO3_Task_RunUpdateMasks) */
void port_TAmemCacheRead_CreateIfBattle(CPUState* ctx); /* rules.c, original at 0x802CA36C (PSO3_TAmemCacheRead_CreateIfBattle) */
void port_FileCache_ReleaseByOwner(CPUState* ctx);      /* rules.c, original at 0x8004CCAC (PSO3_FileCache_ReleaseByOwner) */
void port_ParseDecimal(CPUState* ctx);                 /* rules.c, original at 0x80348A40 (PSO3_ParseDecimal) — UNPROVEN, commented out */
void port_atan2f(CPUState* ctx);                      /* rules.c, original at 0x8001594C (PSO3_atan2f) */
void port_Pad_HeldComboCheck(CPUState* ctx);          /* rules.c, original at 0x800C94D4 (PSO3_Pad_HeldComboCheck) */
void port_Input_UpdateFrame(CPUState* ctx);           /* rules.c, original at 0x800C9790 (PSO3_Input_UpdateFrame) */
void port_ObjList_Present(CPUState* ctx);             /* rules.c, original at 0x80133440 (PSO3_ObjList_Present) */
void port_ObjList_Draw(CPUState* ctx);                /* rules.c, original at 0x80133834 (PSO3_ObjList_Draw) */
void port_Heap_AllocFrom(CPUState* ctx);              /* rules.c, original at 0x8009E8B4 (PSO3_Heap_AllocFrom) */
void port_Heap_FreeTo(CPUState* ctx);                 /* rules.c, original at 0x8009E7E0 (PSO3_Heap_FreeTo) */
void port_sqrtf(CPUState* ctx);                       /* rules.c, original at 0x80015100 (PSO3_sqrtf) */
void port_memset(CPUState* ctx);                      /* rules.c, original at 0x8000E3E4 (memset) */
void port_OSDisableInterrupts(CPUState* ctx);         /* rules.c, original at 0x8031A420 (OSDisableInterrupts) */
void port_OSRestoreInterrupts(CPUState* ctx);         /* rules.c, original at 0x8031A448 (OSRestoreInterrupts) */
void port_Object_Clear40(CPUState* ctx);              /* rules.c, original at 0x802CA6D0 (PSO3_Object_Clear40) */
void port_Kbd_ClearRaw(CPUState* ctx);                /* rules.c, original at 0x8008D444 (PSO3_Kbd_ClearRaw) */
void port_Scene_IsInBattleStage(CPUState* ctx);       /* rules.c, original at 0x8022CDD4 (PSO3_Scene_IsInBattleStage) */
void port_V2Crypt_Init(CPUState* ctx);                /* rules.c, original at 0x8002A7E8 (PSO3_V2Crypt_Init) */
void port_Pad_RecalibrateOnReconnect(CPUState* ctx);  /* rules.c, original at 0x800C9074 (PSO3_Pad_RecalibrateOnReconnect) */
void port_destroy_arr(CPUState* ctx);                 /* rules.c, original at 0x80340358 (__destroy_arr) */
void port_Sound_FXKeyOff_Thunk(CPUState* ctx);        /* rules.c, original at 0x8014BAFC (PSO3_Sound_FXKeyOff_Thunk) */
void port_Lobby_IsCounterFree(CPUState* ctx);         /* rules.c, original at 0x8012D6FC (PSO3_Lobby_IsCounterFree) */
void port_TObject_Ctor(CPUState* ctx);                /* rules.c, original at 0x80134A60 (PSO3_TObject_Ctor) */
void port_AI_FindWeightRecord(CPUState* ctx);         /* rules.c, original at 0x8026B090 (PSO3_AI_FindWeightRecord) */
void port_TQuadSpriteSclCol_Ctor(CPUState* ctx);      /* rules.c, original at 0x800FEA28 (PSO3_TQuadSpriteSclCol_Ctor) */
void port_State14_CardBattle_Tick(CPUState* ctx);     /* rules.c, original at 0x800C7050 (PSO3_State14_CardBattle_Tick) */
void port_Scene_GetCurrent(CPUState* ctx);            /* rules.c, original at 0x8000E9C8 (PSO3_Scene_GetCurrent) */
void port_Scene_GetCurrentSub(CPUState* ctx);         /* rules.c, original at 0x8011BAB0 (PSO3_Scene_GetCurrentSub) */
void port_SysFree(CPUState* ctx);                     /* rules.c, original at 0x8002C634 (PSO3_SysFree) */

void port_Vec3_Copy(CPUState* ctx);  /* rules.c, original at 0x8000EF4C (PSO3_Vec3_Copy) */
void port_Vec3_Sub(CPUState* ctx);  /* rules.c, original at 0x8009FA50 (PSO3_Vec3_Sub) */
void port_CardHandle_GetPlayerIndex(CPUState* ctx);  /* rules.c, original at 0x80230910 (PSO3_CardHandle_GetPlayerIndex) */
void port_Card_DecodeId(CPUState* ctx);  /* rules.c, original at 0x801E9B54 (PSO3_Card_DecodeId) */
void port_ActionPool_GetRecord(CPUState* ctx);  /* rules.c, original at 0x802175C8 (PSO3_ActionPool_GetRecord) */
void port_ActionPool_GetInstance(CPUState* ctx);  /* rules.c, original at 0x80217294 (PSO3_ActionPool_GetInstance) */
void port_CardTable_GetRecordById(CPUState* ctx);  /* rules.c, original at 0x8023D5C8 (PSO3_CardTable_GetRecordById) */
void port_BattlePlayer_GetCardSlotRec(CPUState* ctx);  /* rules.c, original at 0x801EF5EC (PSO3_BattlePlayer_GetCardSlotRec) */

#endif
