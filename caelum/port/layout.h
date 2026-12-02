/* layout.h - what the ported functions know about the game's memory.
 *
 * Two things: the ADDRESSES of game functions (ported or not - a port reaches every one of
 * them with guest_call) and the OFFSETS of fields inside the game's objects. Both were read
 * from the disassembly; a comment says so where a meaning is a guess. Names follow
 * ghidra_scripts/ApplyPsoNames.txt unless the comment gives the list's (worse) name. */
#ifndef PSO_PORT_LAYOUT_H
#define PSO_PORT_LAYOUT_H

/* ---- game functions, by address ---- */
#define PSO3_memmove                           0x8000E4CCu
#define PSO3_ActionCtx_Copy                    0x801E23B4u
#define PSO3_ActionCtx_PrepareExec             0x801E50A4u
#define PSO3_ActionRec_Copy                    0x801ECE78u
#define PSO3_BattlePkt_Swap4E                  0x8022DCF4u
#define PSO3_BattlePkt_Swap4D                  0x8022DD44u
#define PSO3_BattlePkt_Swap4C                  0x8022DD78u
#define PSO3_BattlePkt_Swap2C                  0x8022E1C4u
#define PSO3_BattlePkt_SwapAndDecodeBody       0x8022ED54u
#define PSO3_Record_InitSentinels              0x8022EEF8u
#define PSO3_Copy4Bytes                        0x8022F170u
#define PSO3_CardHandle_GetPlayerIndex         0x80230910u
#define PSO3_Board_BuildRangeMask              0x80230D80u
#define PSO3_Card_IsCombatant                  0x80236194u
#define PSO3_Card_RecordLossCounters           0x802361D0u
#define PSO3_Card_GetSide                      0x8023636Cu
#define PSO3_Card_ComputeDamageComponents      0x8023638Cu
#define PSO3_Card_GetSession                   0x802364D0u
#define PSO3_Card_FindStatusSlot               0x80236534u
#define PSO3_Card_QueryStatusEffect            0x80236614u
#define PSO3_Card_GetDefense                   0x80236868u
#define PSO3_Team_SyncSharedHP                 0x802369ACu
#define PSO3_Card_SetHP                        0x80236A64u
#define PSO3_Battle_RefreshAllCards            0x80236B04u
#define PSO3_Battle_UpdateTargetableFlags      0x80236BA0u
#define PSO3_Card_ComputeIncomingPower         0x80236D80u
#define PSO3_Card_ComputeAttackPower           0x80236EE8u
#define PSO3_Card_ReplicateStatusSlots         0x80237680u
#define PSO3_Card_ReplicateState               0x80237794u
#define PSO3_Card_ApplyOneHit                  0x8023792Cu
#define PSO3_Card_ApplyDamage                  0x80237C14u
#define PSO3_Card_OnDestroyed                  0x802384B0u
#define PSO3_CardAbility_ResolvePersistenceAndPower 0x802387DCu
#define PSO3_CardState_ResetAndRef             0x80238A58u
#define PSO3_Card_GetInstanceId                0x80238AB4u
#define PSO3_Card_CanMoveWithReachCopy         0x80238C40u
#define PSO3_Card_GetPlayerSlot                0x80238D88u
#define PSO3_Card_GetDefRecord                 0x80238D90u
#define PSO3_Card_GetHP                        0x80238DA0u
#define PSO3_Object_Mask50                     0x80238D7Cu
#define PSO3_BattlePkt_Init4E                  0x8023907Cu   /* named PSO3_GetGlobalByte6CCC_Thunk13 */
#define PSO3_BattlePkt_Init4D                  0x802390BCu   /* ..._Thunk12 */
#define PSO3_BattlePkt_Init4C                  0x802390FCu   /* ..._Thunk11 */
#define PSO3_BattlePkt_InitKind06              0x8023913Cu
#define PSO3_BattlePkt_Init2C                  0x8023917Cu   /* named PSO3_BattleCmdHandler_2C */
#define PSO3_CardStruct_CopyWithNineRows       0x802391FCu
#define PSO3_BattlePkt_CopySubHeader           0x802392DCu   /* named PSO3_TObjPlayer_CopySubHeaderViaThunk3 */
#define PSO3_CardSlotRef_Clear                 0x802393ACu
#define PSO3_Hand_InsertCardAndPublish         0x8023946Cu
#define PSO3_Session_GetTeamIndex              0x80239FECu
#define PSO3_Board_QueryCardsInRange           0x80239FF4u
#define PSO3_Player_GetBoardCardAt             0x8023A264u
#define PSO3_Object_GetSignedHalf60            0x8023A274u
#define PSO3_Dice_GetValue                     0x8023A2ECu
#define PSO3_Session_SpendPool2                0x8023B5A8u
#define PSO3_Player_PublishState               0x8023BD98u
#define PSO3_Session_GetCardAt                 0x8023C014u
#define PSO3_Session_GetStoryCharacter         0x8023C03Cu
#define PSO3_CardState_ClearGuardFlags_Thunk   0x8023C984u
#define PSO3_List_CountSet8                    0x8023CB38u
#define PSO3_BattlePkt_Hook_Nop                0x8023D9BCu   /* named PSO3_Stub_Nop_S: an empty function */
#define PSO3_Battle_IsReplicationBatched       0x8023DBBCu
#define PSO3_Battle_ComputeTeamCounter         0x8023E3C0u
#define PSO3_Battle_AddAtkGauge                0x8023E400u
#define PSO3_Battle_SendAllPlayerSummaries     0x8023E610u
#define PSO3_Battle_SendEventPacket            0x8023E6B0u
#define PSO3_Action_ResolveTargets             0x8023F150u
#define PSO3_Card_GetRecordByIdResolved       0x8023FB58u
#define PSO3_Card_ResolveEffectiveCardId       0x8023FB7Cu
#define PSO3_CardTable_GetRecordById_b         0x8023FB34u
#define PSO3_Player_GetHandCardAt              0x8023A23Cu
#define PSO3_Session_CountLivingCards          0x8023CAF8u
#define PSO3_Session_GetPool2                  0x8023CBA8u
#define PSO3_Ctx_GetCardByHandle               0x8023FC50u
#define PSO3_RandBelow                         0x80240B18u
#define PSO3_Object_Get44C                     0x80240B98u
#define PSO3_Object_GetSigned40                0x80240C4Cu
#define PSO3_Ctx_GetPlayerSession              0x80240D4Cu
#define PSO3_TCardServer_BroadcastRulesIfChanged 0x80241D94u
#define PSO3_Ctx_GetPhase                      0x80242AFCu
#define PSO3_Card_SortStatusSlotsByRank        0x8024326Cu
#define PSO3_Card_GetBoardPose                 0x80243364u
#define PSO3_Card_SelectAttackStats            0x802435C4u
#define PSO3_Card_GetAttackStatMode            0x802435FCu
#define PSO3_Battle_ResolveCardRefOrReport     0x802436D4u
#define PSO3_CardAbility_RemoveEffect          0x80243924u
#define PSO3_Combat_ResolveInterceptor         0x80244318u
#define PSO3_CardAbility_EvaluatePersistence   0x80244EDCu
#define PSO3_StatusSlot_StillValid             0x8024506Cu   /* named PSO3_Card_GetRecordByIdResolved_Thunk2 */
#define PSO3_CardAbility_PrepareAndApply       0x802454ACu
#define PSO3_CardAbility_ExecuteForTurnPlayerAlt 0x80245570u
#define PSO3_Combat_TryPreventLethal           0x802456E8u
#define PSO3_Combat_ApplySupportBonus          0x80245914u
#define PSO3_CardAbility_BroadcastEvent        0x80245FE4u
#define PSO3_Combat_DefenseAbilityHook         0x80246084u   /* named ..._Stub in the name list */
#define PSO3_Battle_SendCardStatsEvent         0x8024815Cu
#define PSO3_StatusSlot_IsSourceSuppressed     0x802493FCu
#define PSO3_CardAbility_Execute               0x80249928u
#define PSO3_CardAbility_ExecuteForTurnPlayer  0x80249B1Cu
#define PSO3_CardAbility_ExecuteWithStatus     0x8024A244u
#define PSO3_Battle_RecalcAtkLevel             0x8024A5A4u
#define PSO3_Combat_ApplyPowerOverrides        0x8024A61Cu
#define PSO3_Combat_ApplyDamageModifiers       0x8024A940u
#define PSO3_CardAbility_ExecuteAndSendEvent7E 0x8024AB2Cu
#define PSO3_CardAbility_BroadcastEvent_Base02 0x8024AC5Cu
#define PSO3_CardAbility_BroadcastEvent_Base01 0x8024AFA4u
#define PSO3_CardAbility_ApplyLinkStatuses     0x8024B2A0u
#define PSO3_CardAbility_SelectTargetPlusOwnerSC 0x8024E110u
#define PSO3_CardAbility_SelectTargetIfActionOrAssist 0x8024E090u
#define PSO3_CardAbility_SelectPlayerSC        0x8024E03Cu
#define PSO3_CardAbility_SelectSCsBySpecies    0x8024DFB4u
#define PSO3_CardAbility_SelectTeamCards       0x8024DD58u
#define PSO3_CardAbility_SelectAlliedCreatures 0x8024DC98u
#define PSO3_CardAbility_SelectCardsWithoutPassThrough 0x8024D78Cu
#define PSO3_CardAbility_SelectCardsWithPassThrough 0x8024D874u
#define PSO3_CardAbility_SelectByStatusEffect  0x8024D95Cu
#define PSO3_CardAbility_SelectByHPRange       0x8024D6A0u
#define PSO3_CardAbility_SelectAllBoardCards   0x8024D4F0u
#define PSO3_CardAbility_SelectWoundedCards    0x8024DBACu
#define PSO3_CardAbility_SelectByCostRange     0x8024E1CCu
#define PSO3_CardAbility_FilterTargetsPostPass 0x8024E284u
#define PSO3_SC_LookupAffinityPair             0x8024E3C4u
#define PSO3_BitSet_Test                       0x8024E580u
#define PSO3_Object_Clear8                     0x8024E598u
#define PSO3_Object_Or8                        0x8024E5A8u
#define PSO3_Card_AddTargetId                  0x8024E5B8u
#define PSO3_List_Append36Short2               0x8024E634u
#define PSO3_CardRef_Reset                     0x8024E708u
#define PSO3_Object_SetByte1b                  0x8024E758u
#define PSO3_Card_CanExecuteAttack             0x8024E78Cu
#define PSO3_BitSet_TestAt24                   0x8024E7DCu
#define PSO3_BitSet_ClearAt24                  0x8024E7F4u
#define PSO3_BitSet_SetAt24                    0x8024E804u
#define PSO3_Card_GetRecordByIdResolved_Thunk  0x8024E814u
#define PSO3_BitSet_SetAt24_Thunk              0x8024E8B4u
#define PSO3_List_Append36Short                0x8024E920u
#define PSO3_Record_InitPlus28                 0x8024E954u
#define PSO3_CardState_Reset                   0x8024E9E8u
#define PSO3_AssistList_GetEffectCodeAt        0x8026925Cu
#define PSO3_AssistList_Rebuild                0x802695A4u
#define PSO3_Ctx_GetTeammateSC                 0x80272F2Cu
#define PSO3_Battle_GetPlayerState1C           0x802730CCu
#define PSO3_Card_CanMove                      0x80273CE8u
#define PSO3_Card_IsProtectedFromDestruction   0x80274FBCu
#define PSO3_Attack_TestGroupB                 0x802777FCu
#define PSO3_List_TestSlots8                   0x802778E0u
#define PSO3_Attack_TestGroupA                 0x802779FCu
#define PSO3_StatusSlot_EvalConditionByHandles 0x802788F0u
#define PSO3_Pathfind_ReachAndCostCopy         0x80279040u
#define PSO3_memcmp                            0x80344070u
#define PSO3_ParseDecimal                      0x80348A40u
#define PSO3_GROUP_B_BITS                      0x8047ACA8u   /* u32[4]: 0x200, 0x400, 0x800, 0x1000 */
#define PSO3_GROUP_A_BITS                      0x8047ACB8u   /* u32[4]: 0x2000, 0x4000, 0x8000, 0x10000 */
#define PSO3_PLAYER_BIT_TABLE                  0x8047B334u   /* u32[4]: one bit per player slot */

/* ---- field offsets and constants (prefix = the object: CARD_ live card, ATK_ the attack
 *      state inside it, SLOT_ status slot, SESSION_ per-player battle state, SERVER_ battle
 *      server, RULES_ rules object, RECORD_ card database record, ST_ status opcodes, ...) ---- */
enum {
    RULES_SERVER       = 0x1C,      /* rules object -> the battle server */
    SERVER_COND_CTX    = 0x1B44,    /* server -> the condition evaluator's context */
    SERVER_TEAM_POOL   = 0x1B68,    /* server: s32 damage pool per team (x 4) */
    CARD_STATUS        = 0xCC,      /* live card: 9 status slots of 0x10 bytes */
    CARD_ATK_FIELD75   = 0x75,      /* the attacker's byte handed to the condition evaluator */
    SLOT_OPCODE        = 0x00,      /* s8, 0 = empty */
    SLOT_COND_ARG      = 0x05,      /* s8 */
    SLOT_COND          = 0x06,      /* s16 condition id */
    SLOT_MAGNITUDE     = 0x08,      /* s16 */
};
enum {
    CARD_MAX_HP        = 0x1C,      /* s32 */
    CARD_HP            = 0x20,      /* s32 */
    CARD_RECORD        = 0x24,      /* -> the card's database record */
    CARD_OWNER_SLOT    = 0x28,      /* s16: the owning player's slot */
    CARD_SESSION       = 0x2C,      /* -> the owning player's session (per-player battle stats) */
    CARD_INSTANCE      = 0x32,      /* s16: instance id */
    CARD_FLAGS         = 0x50,      /* u32; 0x4 = took damage */
    CARD_GUARD_BITS    = 0x15C,     /* bit set; bit 0x10 = takes no damage */
    CARD_SERVER        = 0x1D0,     /* -> the battle server */
    CARD_LAST_DAMAGE   = 0x1F2,     /* s16: the damage of the last hit */
    SERVER_RULES       = 0xDE0,     /* server -> the rules object */
    SERVER_ASSISTS     = 0x1B3C,    /* server -> the assist list */
    RECORD_TYPE        = 0x44,      /* s8: 0/1 = a Story Character (Hunters / Arkz) */
    SESSION_DMG_DEALT  = 0x1EDC,    /* u16 stats, per player */
    SESSION_DMG_TAKEN  = 0x1EDE,
    SESSION_MAX_HIT    = 0x1EF6,
    SESSION_SC_DMG     = 0x1EFE,    /* damage taken by this player's Story Character */
    HITSTATS_ABSORBED  = 0x0E,      /* u8 in the caller's hit record: damage the pool absorbed */
    ASSIST_TEAM_POOL   = 0x2D,      /* assist effect: the team's damage pool absorbs hits */
};
/* the assist list object (server+0x1B3C): four slots, parallel arrays indexed by slot i (stride 4) */
enum {
    ALIST_VT           = 0x18,      /* -> the vtable (lookup methods vt+0x18 / vt+0x1C) */
    ALIST_CODE         = 0x1C,      /* u32[4] + i*4: assist code per slot (0 = none) */
    ALIST_CARD         = 0x2C,      /* u32[4] + i*4: card object per slot */
    ALIST_COUNT        = 0x3C,      /* u32: number of active assists */
    ALIST_SORTED       = 0x40,      /* u32[4] + i*4: sorted slot indices */
    ALIST_ECODE        = 0x50,      /* u32[4] + i*4: effect code (sorted) */
    ALIST_ECARD        = 0x60,      /* u32[4] + i*4: effect card object (sorted) */
    ALIST_ECOUNT       = 0x70,      /* u32: number of effect codes */
    ALIST_REC          = 0x74,      /* u32[4] + i*4: card record per slot */
    ALIST_TEAM         = 0x94,      /* u32[4] + i*4: team object per slot */
    ALIST_REC_ID       = 0x4C,      /* card record: s16 card id (-1 = use record index) */
    ALIST_REC_INDEX    = 0x48,      /* card record: s16 record index */
    ALIST_CARD_SCOPE   = 0x8C,      /* card object: s8 scope (3=self, 4=team, 5=all) */
    ALIST_REC_PRIO     = 0x4A,      /* card record: s16 sort priority (ascending) */
    ALIST_CARD_SUPPRESS = 0x4F,     /* card record: s8, >0 = assist suppressed */
    ALIST_TEAM_ID      = 0x10,      /* team object: s32 team identifier */
    ALIST_SCOPE_SELF   = 3,
    ALIST_SCOPE_TEAM   = 4,
    ALIST_SCOPE_ALL    = 5,
};
/* Story Character cards and the per-player record cache */
enum {
    SC_CARD_ID_MIN     = 0x2CC,     /* the first Story Character card id */
    SC_CARD_ID_MAX     = 0x2E3,     /* the last Story Character card id */
    SC_OWNED_FLAGS     = 0x8057DB3C, /* r13-0x43E4 (r13 = 0x80581F20): s8[4], non-zero = the player's SC is active */
    SC_REC_CACHE       = 0x804D6188, /* per-player card-record cache (0x128 each) */
    SC_REC_CACHE_SIZE  = 0x128,
    SC_REC_NAME_OFF    = 0xA0,      /* cache: the player name (also copied to +4) */
};
/* collision ray-triangle result state (r13-relative) and scratch buffers */
enum {
    COLL_HIT_COUNT     = 0x8057C1D0, /* r13-0x5D50: u32 hit count (mode 2 collect) */
    COLL_CLOSEST_T     = 0x8057C1D4, /* r13-0x5D4C: f32 closest hit distance */
    COLL_FOUND_PTR     = 0x8057C1D8, /* r13-0x5D48: -> u32 found flag */
    COLL_RESULT_PTR    = 0x8057C1DC, /* r13-0x5D44: -> result record (0x1C bytes per hit) */
    COLL_SCRATCH       = 0x804A0680, /* static scratch: normal / edge vectors / cross */
    COLL_HIT_POINT     = 0x804A0700, /* static scratch: the computed hit point */
    COLL_MAX_HITS      = 0x20,
};
#define PSO3_Nj_Vec3_Dot                 0x80387044u
#define PSO3_Vec3_Sub                    0x8009FA50u
#define PSO3_Vec3_Copy                   0x8000EF4Cu
#define PSO3_AssistCodeForCard            0x802691FCu
#define PSO3_AssistMgr_RefreshCodes       0x802696F4u
#define PSO3_Player_IsAssistImmune        0x80269288u
#define PSO3_AssistList_BuildEffectCodes  0x80269354u
#define PSO3_Card_IsStoryCharOwned        0x801E9AA4u
#define PSO3_CardTable_GetRecordById_Thunk 0x8022C7C0u
#define PSO3_Battle_GetPlayerName         0x801E9724u
#define PSO3_CardRecord_Copy              0x801E98A0u
#define PSO3_strcpy                       0x80347960u
#define PSO3_Scene_IsCardBattle           0x8022D79Cu
#define PSO3_GetCurrentIdentity           0x8011B56Cu
#define PSO3_Stream_ReadByteAdvance       0x80316AE8u
#define PSO3_memcpy                       0x80344114u
#define PSO3_V2Crypt_Next                 0x8002A73Cu
#define PSO3_V2Crypt_Mix                  0x8002A794u
#define PSO3_OSGetResetButtonState    0x8031C5F0u
#define PSO3_Sound_FXKeyOff               0x8014D128u
#define PSO3_TObj_GetU16_1C_Thunk         0x8012D754u
#define PSO3_Struct_InitMinus1And0        0x8026B210u
#define PSO3_TQuadSpriteBase_Ctor         0x800FDA74u
#define PSO3_GetGlobal54A8                0x8001FAA0u
#define PSO3_Game_FrameUpdate             0x800C6C98u
#define PSO3_BattleScene_FrameTick        0x800C6D68u
#define PSO3_SysHeap_Free                 0x8038CFECu
#define PSO3_Kbd_IsKeyDown                0x8008D0CCu
#define PSO3_Kbd_GetLayoutKind            0x8008D108u
#define PSO3_Kbd_NoModifiers              0x8008CE54u
#define PSO3_Kbd_GetQueuedCount           0x8008D0C4u
#define PSO3_Kbd_GetQueuedChar            0x8008D0A0u
#define PSO3_Table_OrMasksByKey           0x800CA220u
#define PSO3_TObjFieldBase_GetU16_1C      0x8000F0E0u
#define PSO3_TObject_Ctor                 0x80134A60u
#define PSO3_OperatorNew                  0x800A5494u
#define PSO3_QuadSprite_ResetLists        0x800FD9A4u
#define PSO3_TmpBuf_Release               0x8001B6E0u
#define PSO3_List_MarkByKey               0x8004D720u
#define PSO3_SysHeap_Free_Thunk3          0x8001B848u
#define PSO3_Nj_ReleaseTexture            0x803887F4u
#define PSO3_OperatorDelete               0x800A546Cu
#define PSO3_SysFree                      0x8002C634u
#define PSO3_Nj_GetPeripheral             0x8038D318u
#define PSO3_Nj_ApplyViewport             0x8038B558u
#define PSO3_Input_UpdateFrame            0x800C9790u
#define PSO3_DebugPrintf_Stripped               0x8002C5E0u
#define PSO3_Field_DrawSplitScreen        0x800C6E9Cu
#define PSO3_Task_RunUpdateMasks          0x800C6E3Cu
#define PSO3_FileServer_AsyncReadUpdate   0x8004DBB0u
#define PSO3_Sound_FrameUpdate            0x80130860u
#define PSO3_MemCard_OpStateMachine       0x8011A13Cu
#define PSO3_Stub_Nop_AV                  0x801BE3E0u
#define PSO3_Snapshot_CaptureAndSave      0x8002B534u
#define PSO3_Disc_PollError               0x800C96DCu
#define PSO3_BattleScene_HandleDiscErrorExit 0x800C64F8u
#define PSO3_Loader_WaitIdleThenIsReady   0x8004D418u
#define PSO3_Scene_Request                0x8000EA98u
#define PSO3_PendingReload_GetA           0x8000EA14u
#define PSO3_PendingReload_ClearA         0x8000EA28u
#define PSO3_PendingReload_GetB           0x8000EA5Cu
#define PSO3_PendingReload_ClearB         0x8000EA70u
#define PSO3_BattleScene_EnterQuestBlocking 0x800C68BCu
#define PSO3_BattleScene_ReloadFieldBlocking 0x800C6AA8u
#define PSO3_Frame_End                    0x800FC81Cu
#define PSO3_Pad_Update                   0x800C97E8u
#define PSO3_TObject_RenderFlaggedChildren 0x80134688u
#define PSO3_TObject_RenderChildren       0x80134750u
#define PSO3_Nj_SetModel                  0x8009EDC8u
#define PSO3_TAdDrawLineTask_ClearFlag10  0x80018220u
#define PSO3_Call38af88With804a07d8       0x8009ED9Cu
#define PSO3_SysHeap_Alloc                0x8038CF94u
#define PSO3_memset                       0x8000E3E4u
#define PSO3_File_Read                    0x8004D528u
#define PSO3_Gx_ComputeOffset2            0x80197310u
#define PSO3_Kbd_IsShiftHeld              0x8008D014u
#define PSO3_Kbd_IsAltHeld                0x8008CFE8u
#define PSO3_Kbd_IsCtrlHeld               0x8008CEB8u
#define PSO3_SplitScreen_GateValue          0x8012EA50u
#define PSO3_Heap_Alloc                   0x80134514u
#define PSO3_TQuadSpriteNormal_Ctor       0x800FE384u
#define PSO3_TQuadSpriteScl_Ctor          0x800FE6D0u
#define PSO3_TQuadSpriteCol_Ctor          0x800FDDDCu
#define PSO3_TQuadSpriteSclCol_Ctor       0x800FEA28u
#define PSO3_TQuadSpriteSclColRot_Ctor    0x800FEE50u
#define PSO3_SysHeap_Free                 0x8038CFECu
#define PSO3_memmove                      0x8000E4CCu
#define PSO3_Shadow_IsEnabled             0x800320E8u
#define PSO3_Nj_PopMatrix                 0x80388200u
#define PSO3_Render_CullOff               0x8009EBBCu
#define PSO3_Global_Get6730               0x802E931Cu
#define PSO3_Nj_SetLightAmbient           0x8038DA0Cu
#define PSO3_Nj_LoadLight                 0x8038DD3Cu
#define PSO3_Light_ApplySceneLight        0x8008ECB8u
#define PSO3_Gx_ApplyScreenShift          0x8001E674u
#define PSO3_Heap_AllocFrom               0x8009E8B4u
#define PSO3_OSDisableInterrupts          0x8031A420u
#define PSO3_OSRestoreInterrupts          0x8031A448u
#define PSO3_OSGetTime                    0x8031E718u
#define PSO3_ObjList_PreUpdate_Stub       0x80133498u
#define PSO3_Global_SetHalf5da0           0x800C732Cu
#define PSO3_Task_UpdateWithLayerMask     0x80133E70u
#define PSO3_TMainTask_Render2            0x80133F28u
#define PSO3_ObjList_Draw                 0x80133834u
#define PSO3_ObjList_Present              0x80133440u
#define PSO3_Scene_IsInBattleStage        0x8022CDD4u
#define PSO3_Object_Clear40               0x802CA6D0u
#define PSO3_TAmemCacheRead_Ctor          0x802CB058u
#define PSO3_SysFreeIfNotNull             0x8002C674u
#define PSO3_strtol_impl                  0x80348FB8u
#define PSO3_Pad_RecalibrateOnReconnect   0x800C9074u
#define PSO3_PADRecalibrate               0x8032639Cu
#define PSO3_Kbd_Update                   0x8008D354u
#define PSO3_SplitScreen_IsActive                 0x800C64F0u
#define PSO3_Kbd_PopQueuedChar            0x800CA14Cu
#define PSO3_Pad_UpdateHoldCounters       0x800CA3ECu
#define PSO3_Scene_DrawOverlay            0x80133DD8u
#define PSO3_Stub_Nop_BI                  0x80134684u
#define PSO3_Stub_Nop_BL                  0x801337E8u
#define PSO3_ScreenFlash_UpdateAndDraw    0x801BC234u
#define PSO3_UIObject_SetFlag0x10         0x80018538u
#define PSO3_TAdDrawLineTask_ClearFlag10  0x80018220u
#define PSO3_Scene_Draw3D                 0x80133AF8u
#define PSO3_TAdDrawLineTask_RenderWithZState 0x80133A8Cu
#define PSO3_TObject_RenderChildrenWithState  0x80133A4Cu
#define PSO3_TAdDrawLineTask_RenderAndClear   0x80133938u
#define PSO3_Stub_Nop_BK                  0x80133934u
#define PSO3_TAdDrawLineTask_RenderWithControl3D 0x801339E0u
#define PSO3_Mem_FillForward              0x8000E414u
#define PSO3_Scene_GetCurrent             0x8000E9C8u
#define PSO3_Scene_GetCurrentSub          0x8011BAB0u
#define PSO3_Scene_GetCurrentId           0x802304C4u
#define PSO3_V2Crypt_Mix                  0x8002A794u
#define PSO3_Battle_IsPlayerActive        0x801EB9E4u
#define PSO3_Battle_GetPlayerObj          0x801EC080u
enum {
    CARD_INCOMING_POWER = 0x163,    /* s8: the attack power waiting to be applied to this card */
    CARD_NET_DAMAGE     = 0x1F0,    /* s16: power - defense - reduction of the last attack */
    CARD_FIELD_1FC      = 0x1FC,    /* s16, compared with the damage dealt for the overkill statistic */
    ATK_HEAL_AMOUNT     = 0x5D,     /* attacker: s8 amount when its action heals */
    ATK_ACTION_KIND     = 0x75,     /* attacker: u8; 3 = the action heals instead of hitting */
    ATK_HIT_COUNT       = 0x78,     /* attacker: s8 number of hits of its action */
    CARD_FLAG_DESTROYED = 0x2,
    SESSION_ATTACKS_TAKEN = 0x1EFC, /* u16 statistics */
    SESSION_OVERKILL    = 0x1F00,
};
enum {
    CARD_DEF_COUNT      = 0x15F,    /* s8: how many defense cards are set against attackers */
    CARD_DEF_TOTAL      = 0x161,    /* s8: their summed defense value */
    CARD_DEF_BONUS      = 0x162,    /* s8: added by defense abilities */
    CARD_DEF_CARD_ID    = 0x1B0,    /* s16[]: the defense cards' ids */
    CARD_DEF_AGAINST    = 0x1C0,    /* s16[]: the attacker instance each one answers */
    RECORD_DEFENSE      = 0x4B,     /* u8: the unpacked HP-slot value = a defense card's defense */
    SLOT_OVERRIDE_BY_TARGET = 0x0A, /* s16: status 0x5F - the declared target's instance */
    SLOT_OVERRIDE_BY_EXTRA  = 0x06, /* s16: status 0x60 - the instance in the extra field */
    SLOT_OVERRIDE_POWER = 0x0D,     /* s8: the power the override forces */
};
enum {
    SESSION_SAVES_USED  = 0x1ED1,   /* s8: how often a partner already saved this player's card */
    PLAYERSTATE_ACTIVE  = 0x07,     /* s8 in the per-player state: 0 = that player is out */
    AFFINITY_CHANCE     = 0x03,     /* s8 in an affinity-pair entry: percent chance of the save */
};
enum {
    CARD_FIELD_3C       = 0x3C,     /* s32; the item-loss rule below needs it to be 0 (meaning unknown) */
    CARD_TEAM           = 0x44,     /* s32 0/1: the card's team */
    CARD_FIELD_1D4      = 0x1D4,    /* -> an object whose byte +0x14C selects "SC lost = all cards lost" */
    CARD_SAVED_BY       = 0x1F8,    /* -> the killer's Story Character, when destruction was prevented */
    SERVER_SESSIONS     = 0xE00,    /* server: the 4 players' sessions (0 = empty seat) */
    RECORD_TYPE_ITEM    = 2,        /* record type 2 = an item card */
    SESSION_KILLS       = 0x1EE0,   /* u16 statistics */
    SESSION_LOSSES      = 0x1EE2,
    ASSIST_GAUGE_ON_LOSS = 0x25,    /* assist: a destroyed card gives its team attack gauge = its max HP */
    ASSIST_RETURN_TO_HAND = 0x45,   /* assist: the affected player's destroyed card returns to the hand */
};
enum {
    RULES_BOARD         = 0x20,     /* rules object -> the board (its +0x20 goes to the range mask) */
    ATK_IMMUNE_BITS     = 0x5C,     /* attacker: bit set, per player whose interceptors it ignores */
    ATK_TARGET_COUNT    = 0x76,     /* attacker: s8 number of targets of its action */
    SLOT_TARGET         = 0x0A,     /* s16: the instance a status slot protects / points at */
    ST_RANDOM_REDIRECT  = 0x5D,     /* on the target: the hit goes to a random other card in range */
    ST_GUARD_ONE        = 0x39,     /* on a guard: takes direct hits aimed at the slot's target */
    ST_GUARD_ONE_B      = 0x3A,     /* the same for the second kind of hit (argument 4 of the call) */
    ST_GUARD_MULTI      = 0x3B,     /* takes multi-target hits aimed at its own side */
    ST_GUARD_SC         = 0x43,     /* mode 1 only: guards its player's Story Character */
    ST_FORCED_TARGET    = 0x76,     /* a direct hit must be aimed at this card's slot target */
    INTERCEPTOR_MAX     = 0x24,
};
enum {
    STATUS_BASE         = 0x5C,     /* the status functions get card+0x5C; the slots are at +0x70 of that */
    SLOT_PRIORITY       = 0x0E,     /* s8: among several matching slots the highest wins */
    ST_ANY              = 0x78,     /* as the wanted opcode: any status */
    HPRULE_OFFSET       = 0x14C,    /* u8 in the object at card+0x1D4: 1 = SC lost -> all cards lost,
                                     * 2 = the team's Story Characters share one HP value */
};
enum {
    SLOT_DURATION       = 0x01,     /* s8: turns left; 0x63 and above = permanent */
    CARD_TICK_COUNT     = 0x1EC,    /* s32: how often the card's statuses were counted down */
};
enum {
    ATK_POWER           = 0x5F,     /* attacker: u8 the attack power of its action (read as s8) */
    ATK_TARGETS         = 0x84,     /* attacker: s16[] the target instances (count at +0x76) */
    ACTION_TARGETS      = 0x08,     /* action record: s16[] target instances, ended by -1 */
    ATKBIT_NO_POWER     = 0x20000,  /* attacker bit: its targets get no incoming power */
};
enum {
    ATK_FIELD_74        = 0x74,     /* attacker: s8, its largest value per player is kept as a statistic */
    ATKBIT_SILENT       = 0x40,     /* attacker bit: its attack triggers no ability events */
    SESSION_MAX_74      = 0x1EF8,   /* u16 statistics */
    SESSION_ATTACKS     = 0x1EFA,
    CARD_FLAG_ATTACKED  = 0x200,
};
enum {
    CARD_FIELD_38       = 0x38,     /* u32: for an item, non-zero = it adds its Story Character's power */
    CARD_POS_X          = 0x54,     /* s8 board position */
    CARD_POS_Y          = 0x55,
    ATK_AP              = 0x5C,     /* s8: the attack-point total (max 99) */
    ATK_TP              = 0x5D,     /* s8: the technique-point total (also the heal amount) */
    ATK_AP_BONUS        = 0x5E,     /* s8: added by assists */
    ATK_ACTION_CARDS    = 0x64,     /* s16[]: the action cards played with the attack (count at +0x74) */
    ATK_ACTION_COUNT    = 0x74,
    ATK_MULTIPLIER      = 0x79,     /* s8: the final power is multiplied by this */
    ATK_TP_BONUS        = 0x7B,     /* s8: added by assists */
    CARD_STAT_A         = 0x1D8,    /* s16, s16: the card's two attack stats handed to SelectAttackStats */
    CARD_STAT_B         = 0x1DA,
    RECORD_COST         = 0x45,     /* s8 */
    RECORD_AP_VALUE     = 0x4F,     /* s8: an action card's AP */
    RECORD_TP_VALUE     = 0x53,     /* s8: an action card's TP */
    RECORD_SPECIES      = 0x96,     /* s16 */
    SPECIES_ADDS_STATS  = 0x17,     /* a set card of this species adds its stats to its Story Character */
    SERVER_TEAM_LOSSES  = 0x1B80,   /* s32 per team (x 4): the attrition counter */
    ATKBIT_FREEZE_AP    = 0x10,
    ATKBIT_FREEZE_TP    = 0x20,
    ATKBIT_PLUS_5       = 0x100,
};
enum {
    ABILITY_EFFECT      = 0x01,     /* card ability slot (record+0xC7+n*0x20): u8 effect opcode */
    ABILITY_DURATION    = 0x12,     /* char: the kind of duration ... */
    ABILITY_DURATION_N  = 0x13,     /* ... and its decimal number */
    SLOT_COUNTER2       = 0x02,     /* s8: the number of an 'a' duration */
    SLOT_DIE            = 0x03,     /* s8: the die value the status was made with */
    SLOT_FIELD_4        = 0x04,
    SLOT_FIELD_C        = 0x0C,     /* s8: the last argument of ApplyStatusSlot */
    SLOT_MAGNITUDE_BYTE = 0x0D,     /* s8: the magnitude again (the power overrides read it here) */
    ST_STACKING         = 0x6A,     /* the one status whose magnitude adds up when applied again */
};
enum {
    CARD_ATTACKER_COUNT = 0x15E,    /* s8: how many attackers have this card as their target */
    CARD_ATTACKERS      = 0x168,    /* s16[]: their instances */
    ACTION_FIELD_6      = 0x06,     /* s16 in an action record */
    ACTION_FIELD_62     = 0x62,     /* s16 */
};
enum {
    CARD_FIELD_58       = 0x58,     /* u8: byte 3 of the action record */
    ATK_QUEUE_INDEX     = 0x7A,     /* s8: the card's place in the server's attack queue, negative = none */
    CARD_FLAG_TARGETED  = 0x8,
    SERVER_QUEUE_COUNT  = 0xE20,    /* s32: attacks queued this turn */
    SERVER_QUEUE_CARDS  = 0xE24,    /* -> the attacking cards */
    SERVER_QUEUE_ACTIONS = 0xEA4,   /* their action records, 0x64 bytes each */
};
enum {
    CARD_LOSS_SEEN      = 0x1F4,    /* s32: how many cards of its team were lost while this card lived */
    SESSION_CARDS_LOST  = 0x1ECC,   /* s32 */
    SERVER_TEAM_LOSSES2 = 0x1B88,   /* s32 per team: a second loss counter, bumped together with 0x1B80 */
};
enum {
    SESSION_MIRROR_A    = 0x4A4,    /* per board slot (x 0x100): the last replicated card+0x5C.. (0x70 bytes) */
    SESSION_MIRROR_A2   = 0x514,    /* ... and card+0xCC.. (0x90 bytes: the status slots) */
    SESSION_MIRROR_B    = 0xDA4,    /* per board slot (x 0x74): the last replicated card+0x15C.. */
};
enum {
    SESSION_STATE_FLAGS = 0x248,    /* u32; 0x80 = the player may not move cards now */
    SESSION_MOVE_COST   = 0x1EE4,   /* u16 statistics: summed movement cost */
    SERVER_WARPS        = 0x1B4C,   /* 5 pairs of board squares (x, y, x, y): stepping on one end
                                     * puts the card on the other */
    CARD_FLAG_MOVED     = 0x80,
    ERR_MAY_NOT_MOVE    = -0x76,
    ERR_DESTROYED       = -0x60,
    ERR_CANNOT_MOVE     = -0x7B,
    ERR_NO_PATH         = -0x79,
};

#define PSO3_memset                            0x8000E3E4u
#define PSO3_Def_ClearDefenseCards             0x8024E668u   /* named PSO3_Record_InitTargets */
#define PSO3_Def_ClearAttackers                0x8024E698u   /* named PSO3_Record_Init36Minus1B */
#define PSO3_Atk_ZeroPower                     0x8024E97Cu   /* named PSO3_Card_ZeroAttackPowerBlock */

/* ---- the two state blocks inside a live card, as their own functions see them ----
 * ATTACK STATE = card+0x5C (0x70 bytes, replicated as packet 4C). The CARD_ / ATK_ names above
 * give the same fields as offsets from the card (ATK_AP 0x5C = AS_AP 0x00, and so on).
 * DEFENSE STATE = card+0x15C (0x74 bytes, packet 4D). */
enum {
    AS_AP = 0x00, AS_TP = 0x01, AS_AP_BONUS = 0x02, AS_POWER = 0x03,
    AS_OWNER = 0x04,            /* s16: the card's own instance */
    AS_FIELD_6 = 0x06,          /* s16 */
    AS_ACTION_CARDS = 0x08,     /* s16[8]: action cards played with the attack */
    AS_ACTION_COUNT = 0x18,     /* s8 */
    AS_ACTION_KIND = 0x19,      /* s8: 1 physical, 2 technique (3 = heal is set elsewhere) */
    AS_TARGET_COUNT = 0x1A,     /* s8 */
    AS_TURN_STAMP = 0x1B,       /* s8: server value +0x40 when the state was last touched */
    AS_HIT_COUNT = 0x1C, AS_MULTIPLIER = 0x1D,
    AS_QUEUE_INDEX = 0x1E,      /* s8: place in the server's attack queue, -1 = none */
    AS_TP_BONUS = 0x1F,
    AS_BITS = 0x24,             /* u32: 4 = has attacked, 8 = action declared, 0x10 / 0x20 freeze
                                 * AP / TP, 0x40 silent, 0x100 +5 power, 0x200.. per player */
    AS_TARGETS = 0x28,          /* s16[0x24] */
    SPECIES_TECHNIQUE_A = 0x20, SPECIES_TECHNIQUE_B = 0x21, SPECIES_TECHNIQUE_C = 0x24,   /* action cards that make the action a technique */

    DS_OWNER = 0x00,            /* s16: the card's own instance */
    DS_ATTACKER_COUNT = 0x02,   /* s8 */
    DS_DEFENSE_COUNT = 0x03,    /* s8 */
    DS_TURN_STAMP = 0x04,
    DS_DEFENSE_TOTAL = 0x05, DS_DEFENSE_BONUS = 0x06, DS_INCOMING_POWER = 0x07,
    DS_BITS = 0x08,             /* u32: 0x10 takes no damage, 0x20 is a target of the current attack */
    DS_ATTACKERS = 0x0C,        /* s16[0x24]: instances attacking this card */
    DS_DEFENSE_CARDS = 0x54,    /* s16[8]: defense cards set */
    DS_DEFENSE_AGAINST = 0x64,  /* s16[8]: the attacker each one answers */
};

#define PSO3_GetGlobalByte6CCC                 0x8023D9C8u   /* starts a battle packet header */
#define PSO3_Card_ResolveEffectiveCardId_Thunk 0x8023DB78u
#define PSO3_Card_ResolveRangeSource           0x80276C9Cu
#define PSO3_Card_RemoveEffectsFromSource      0x802437E8u   /* named PSO3_CardAbility_RemoveEffect_Thunk */
#define PSO3_Card_FindStatusSlotEx             0x802492E4u
#define PSO3_Card_QueryAbility                 0x802789D8u
#define PSO3_StatusSlot_Copy                   0x802480D0u
#define PSO3_Object_ProcessGetId               0x80278CCCu
#define PSO3_CardAbility_ApplySlotEffect       0x80245B48u
#define PSO3_CardAbility_NotifyEvent           0x80245F68u
#define PSO3_ActionCtx_BuildRemapped           0x8024B1A8u
#define PSO3_ActionCtx_BuildRemappedPair       0x8024B058u

enum {
    CARD_ATTACK_DIRECTION = 0x58,   /* s8: the direction of the declared attack (0-3), negative = none
                                     * (the same byte as CARD_FIELD_58 = byte 3 of the action record) */
    SLOT_ABILITY_INDEX  = 0x05,     /* = SLOT_COND_ARG: which of the source card's three abilities made the status */
    SLOT_SOURCE         = 0x06,     /* = SLOT_COND: the card the status came from */
    RECORD_ABILITIES    = 0xC7,     /* card record: three ability slots of 0x20 bytes */
    ABILITY_TRIGGER     = 0x11,     /* u8 in an ability slot */
    ST_DICE_PLUS_ONE    = 0x48,
    EFFECT_BLOCKED_ON_SC = 0x1C,    /* this effect never lands on a Story Character */
};

#define PSO3_StatusSlot_Clear                  0x802391BCu   /* named PSO3_Struct10_Clear */
#define PSO3_Card_NotifyStatChange             0x8024825Cu
#define PSO3_Card_CheckDestroyed               0x80244110u
#define PSO3_Card_FindBestStatusSlot_BROKEN    0x802364D8u
#define PSO3_CardAbility_ResolveTargets        0x8024B608u
#define PSO3_CardAbility_SelectBySpecies       0x8024DE74u
#define PSO3_CardAbility_SelectDamagedThisAttack 0x8024D57Cu
#define PSO3_Card_SweepLapsedEffects           0x80245278u
#define PSO3_CardAbility_ApplyAbnormalStatus   0x8024CB78u
#define PSO3_Player_IsMyTurn                   0x8023BB88u

enum {
    CARD_AP_STAT        = 0x1D8,    /* = CARD_STAT_A: the card's current AP */
    CARD_TP_STAT        = 0x1DA,    /* = CARD_STAT_B: the card's current TP */
    STATCHANGE_AP       = 0xA0,     /* PSO3_Card_NotifyStatChange codes */
    STATCHANGE_TP       = 0x80,
    STATCHANGE_HP       = 0x20,
    SLOT_FLAGS          = 0x04,     /* u8; 2 = the status changed a stat that must be given back when it ends */
    ABILITY_TARGET_ARG  = 0x1B,     /* the decimal part of the ability's target string ("p17" -> 17) */
    DURATION_F          = 0x64,     /* slot duration byte of an 'f' duration */
    DURATION_R          = 0x66,     /* ... of an 'r' duration: lasts while its card is among the ability's targets */
    ACTION_SOURCE       = 0x04,     /* action record: s16 the acting card's instance */
    ACTION_CARDS        = 0x50,     /* action record: s16[] the action cards */
    /* events (ability triggers) sent by the functions in effects.c */
    EVENT_04 = 0x04, EVENT_09 = 0x09, EVENT_13 = 0x13, EVENT_27 = 0x27, EVENT_46 = 0x46,
};

#define PSO3_StatusSlot_GetAbility             0x80246088u   /* named PSO3_Card_GetRecordByIdResolved_Thunk3 */
#define PSO3_Object_ClearByteF                 0x8022F2D0u
#define PSO3_LiveCard_FillCardEntry            0x80238CF0u
#define PSO3_Mem_Zero9C                        0x8024E558u   /* named PSO3_Mem_ZeroThunkM */
#define PSO3_EffectWho_Clear                   0x801DEB54u   /* named PSO3_Mem_ZeroThunkD */
#define PSO3_CardAbility_BuildVariables        0x802483ECu
#define PSO3_CardAbility_ParseMagnitude        0x80249690u
#define PSO3_CardEffect_Apply_Thunk            0x8024813Cu

enum {
    SESSION_BONUSES_USED = 0x1ED0,  /* s8: how often a partner already gave this player the +5 bonus */
    AFFINITY_BONUS_CHANCE = 0x02,   /* s8 in an affinity-pair entry: percent chance of the +5 bonus */
    ABILITY_MAGNITUDE   = 0x02,     /* the magnitude expression (text) of an ability slot */
    ST_REMOVED_BY_DAMAGE = 0x0A,    /* ends on event 2 once its card took damage */
    ST_HP_DRAIN         = 0x14,     /* on event 4: its card loses 1 HP */
    SLOTEVENT_LIVE      = 0x4,      /* ApplySlotEffect flag: the real thing (not a preview) */
    SLOTFLAG_ANNOUNCED  = 0x1,      /* status slot flag: the "die value" packet was already sent */
};

#define PSO3_CardEffect_Apply                  0x802461CCu
#define PSO3_Card_GetMaxHP                     0x80238D98u
#define PSO3_Card_HasStatusFromOtherSource     0x80249454u   /* named PSO3_Card_HasStatusEffectFromOtherSource */
#define PSO3_Ability_ApplyMultiplierR          0x80244038u

enum {
    ST_SILENCED         = 0x1B,     /* a card holding this (from anyone) has all its own statuses' sources "suppressed":
                                     * the statuses it gave to others stop counting */
    SERVER_TEAM_LEVEL   = 0x1B70,   /* s32 per team: pool / (count x 12), at most 8 */
    SERVER_TEAM_COUNT   = 0x1B78,   /* s32 per team: the divisor's count */
    NULLIFY_ATTACK      = 0x02,     /* PSO3_CardEffect_NullifyVsSpecies flags */
    NULLIFY_DEFENSE     = 0x10,
};

#define PSO3_Card_GetOwnStoryCharacter         0x8024B170u   /* named PSO3_Card_GetStoryCharacterForSession */
#define PSO3_Battle_SendCardEvent7E            0x8024416Cu

/* THE ACTION RECORD (0x64 bytes; what the name list calls ActionCtx). It describes one action for
 * the abilities that react to it:
 *   +0x04 s16      the acting card (ACTION_SOURCE)
 *   +0x08 s16[..]  its targets, ended by -1 (ACTION_TARGETS) - for a defense record: the defender
 *   +0x50 s16[9]   the action cards played, ended by -1 (ACTION_CARDS)
 *   +0x62 s16      for a defense record: the attacker it answers (ACTION_FIELD_62), else -1
 * Every instance in it went through PSO3_Battle_ResolveCardRefOrReport with a code saying which
 * field it is (4 source, 5 action card, 6 target, 7 defense card, 8 defender, 9 attacker). */
enum {
    EVENT_01 = 0x01,
    EVENT_ON_DESTROYED = 0x05,      /* abilities with trigger 5 run when their card is destroyed */
    EVENT_0A = 0x0A,
    EVENT_ATTACK_DECLARED = 0x0F,
    EVENT_LINK_29 = 0x29, EVENT_LINK_2A = 0x2A, EVENT_LINK_2B = 0x2B,
    ST_ON_KILL          = 0x18,     /* a status on the killer whose effect runs when it destroys a card */
};

#define PSO3_CardAbility_BroadcastEvent_Base0a 0x80249D24u
#define PSO3_CardAbility_BroadcastEvent_Base22 0x80249F34u
#define PSO3_CardAbility_BroadcastEvent_Queued01 0x8024B380u
enum {
    RULES_CURRENT_ACTION = 0x24,    /* rules object: a copy of the action record being worked through */
    /* The meaning of these triggers is known only by where they fire (see abilities.c). */
    EVENT_02 = 0x02, EVENT_03 = 0x03, EVENT_0B = 0x0B, EVENT_0C = 0x0C, EVENT_0D = 0x0D, EVENT_0E = 0x0E,
    EVENT_15 = 0x15, EVENT_16 = 0x16, EVENT_17 = 0x17, EVENT_20 = 0x20, EVENT_21 = 0x21, EVENT_22 = 0x22,
    EVENT_33 = 0x33, EVENT_34 = 0x34, EVENT_35 = 0x35, EVENT_3D = 0x3D, EVENT_3E = 0x3E, EVENT_3F = 0x3F,
};

#define PSO3_MagnitudeExpr_NextToken           0x802494BCu
#define PSO3_MAGVAR_NAMES                      0x8047B278u   /* char*[0x27]: the variable names below */

/* MAGNITUDE EXPRESSIONS (magnitude.c). The variables, by number:
 *    0 f    1 d    2 ap   3 tp   4 hp   5 mhp  6 dm   7 tdm  8 tf   9 ac  10 php 11 dc  12 cs
 *   13 a   14 kap 15 ktp 16 dn  17 hf  18 df  19 ff  20 ef  21 bi  22 ab  23 mc  24 dk  25 sa
 *   26 gn  27 wd  28 tt  29 lv  30 adm 31 ddm 32 sat 33 edm 34 ldm 35 rdm 36 fdm 37 ndm 38 ehp
 * What each one holds is PSO3_CardAbility_BuildVariables' business (not ported yet). */
enum {
    MAGTOK_NONE = 0, MAGTOK_VARIABLE = 1, MAGTOK_NUMBER = 2,
    MAGTOK_MINUS = 3, MAGTOK_PLUS = 4, MAGTOK_DIV = 5, MAGTOK_DIV_DOWN = 6, MAGTOK_TIMES = 7,
    MAGVAR_D = 1, MAGVAR_DC = 11, MAGVAR_COUNT = 0x27,
    COND_USED_DICE  = 3,            /* condition context: s8 set when the magnitude read the dice */
    SDA2_FLOAT_HALF = -0x4004,      /* r2-relative: the float 0.5 */
};

#define PSO3_Card_ApplyStatusSlot              0x80236638u
#define PSO3_Card_IsStatusBlocked              0x8024346Cu
#define PSO3_Stub_Nop_O                        0x802441FCu   /* an emptied debug print */
#define PSO3_CardCond_Evaluate                 0x80248968u
#define PSO3_STR_SET_ABNORMAL                  0x8041AB48u   /* "!set abnormal.." */
enum {
    ABILITY_CONDITION = 0x16,       /* the condition text of an ability slot */
    /* the small context PSO3_CardAbility_ApplyAbnormalStatus hands to the condition and the
     * magnitude (PSO3_EffectWho_Clear zeroes it): */
    COND_PLAYER  = 0,               /* s8: the player the card belongs to */
    COND_FIELD_1 = 1,               /* always 3 here */
    COND_DICE    = 2,               /* s8: that player's dice (1 with no session) */
};

#define PSO3_CardCount_AttachedByAbilityOpcode 0x8024D3B8u
#define PSO3_Card_HasPassThroughEffect         0x80278B78u

#define PSO3_Range_ResolveRangeId              0x8024376Cu
#define PSO3_Board_CollectPlayerCardsInRange_Thunk 0x8023A094u
#define PSO3_AFFINITY_TABLE                    0x8041A8E0u   /* see port_SC_LookupAffinityPair */
#define PSO3_PLAYER_BIT_TABLE_HI               0x8047B314u   /* u32[4]: 0x2000, 0x4000, 0x8000, 0x10000 */
#define PSO3_PLAYER_BIT_TABLE_LO               0x8047B324u   /* u32[4]: 0x200, 0x400, 0x800, 0x1000 */

/* ---- the Ninja matrix stack (port/ninja.c, the first rendering ports) ---- */
#define NJ_CURRENT                             0x8057ED74u   /* r13-0x31AC: u32 -> the current (top) matrix */
#define NJ_STACK_BASE                          0x8057ED70u   /* r13-0x31B0: u32 -> the bottom matrix */
#define NJ_STACK_LIMIT                         0x8057ED6Cu   /* r13-0x31B4: u32 -> the last usable slot */
#define PSO3_MTXCopy                           0x8031ECA4u   /* Dolphin SDK MTX library */
#define PSO3_MTXConcat                         0x8031ECD8u
#define PSO3_MTXRotRad                         0x8031EEECu
#define PSO3_MTXScale                          0x8031F160u
#define PSO3_MTXMultVec                        0x8031F518u
#define PSO3_Nj_MatrixIdentityPS               0x8038732Cu
#define PSO3_Nj_TranslateCore                  0x80387CD4u
#define PSO3_Nj_MemCopy                        0x8038CED4u
#define PSO3_Nj_PushMatrix                     0x803881B4u
#define PSO3_Nj_ScaleV                         0x80388228u
#define PSO3_Nj_Translate                      0x80388288u
#define NJ_ONE_A                               0x8057BCBCu   /* r13-0x6264: f32 1.0 (MatrixIdentityPS) */
#define NJ_ONE_B                               0x8057BCC4u   /* r13-0x625C: f32 1.0 (TranslateCore) */
#define NJ_SINCOS_TABLE                        0x8057ED48u   /* u32 -> {f32 sin, f32 cos}[65536] */

/* ---- the Ninja draw path (port/ninja_draw.c) ---- */
#define NJ_SPRITE_COLOUR                       0x8057EDB0u   /* r13-0x3170: u32 the 2D sprite vertex colour */
#define NJ_AFTER_DRAW_HOOK                     0x8057ECE4u   /* r13-0x323C: u32 -> a function, or 0 */
#define NJ_ARRAY_HOOK                          0x8057ED08u   /* r13-0x3218: u32 -> a function, or 0 */
#define NJ_FOG_FLAGS                           0x8057ED88u   /* r13-0x3198: u32; bit 2 = fog in use */
#define NJ_GX_ATTR_TABLE                       0x80494644u   /* u32[]: Ninja attribute -> GX attribute */
#define PSO3_GXSetArray                        0x80333E54u
#define PSO3_Nj_BeginModelBatch                0x8038992Cu
#define PSO3_Nj_DrawObjectNodeCB               0x80389BC8u
#define PSO3_Nj_DrawModelMeshes                0x8038ABBCu
#define PSO3_Nj_LoadMatricesToGX               0x8038AEC8u
#define PSO3_Nj_TransformObjectTree            0x8038B140u
#define PSO3_Nj_FogSetEnabled1                 0x80391218u
#define PSO3_Nj_FogApply                       0x80391278u
#define NJ_FN_FLUSH_BATCH                      0x80389A70u   /* unnamed: flush the model batch if one is pending */
#define NJ_FN_DRAW_BEGIN                       0x8038AD5Cu   /* unnamed: fog off, reset Ninja's GX state cache */
#define NJ_FN_DRAW_END                         0x8038AE50u   /* unnamed: fog on, Z mode back, the after-draw hook */

/* ---- drawing a Ninja model (port/ninja_model.c) ---- */
#define NJ_DRAW_FLAGS                          0x8057ED04u   /* r13-0x321C: u32 the mesh pass flags */
#define NJ_DRAW_MODE                           0x8057ED0Cu   /* r13-0x3214: u32; bit 1 opaque pass, bit 2 translucent */
#define NJ_RENDER_MODE                         0x8057ED8Cu   /* r13-0x3194: u32; 0x100000 = environment mapping */
#define NJ_MODEL_BATCH                         0x8053CC20u   /* {u32 -> models, u32 count, u32 -> callback} */
#define NJ_BATCH_MODELS                        0x8053CBF8u   /* the batch's model list */
#define NJ_BATCH_TEXMTX                        0x8053CA18u   /* the batch's texture matrices, 0x30 each */
#define NJ_GX_CACHE                            0x8053CC30u   /* Ninja's cache of the GX state it last set */
#define NJ_FN_CACHE_SYNC                       0x8038AB78u   /* unnamed: invalidate the GX cache on a render-mode change */
#define NJ_FN_SET_ALPHA_REF                    0x8038A4C4u   /* unnamed: GXSetAlphaCompare(4, ref, 0, 7, 0) */
#define PSO3_Nj_QueueModel                     0x80389950u
#define PSO3_Nj_GetMatrix                      0x80386FE8u
#define PSO3_Nj_UnitMatrix                     0x80387358u
#define PSO3_Nj_PopMatrix                      0x80388200u
#define PSO3_Nj_RotateXYZ                      0x80388080u
#define NJ_FN_SET_ROTATION                     0x8038B0F0u   /* unnamed: the current matrix's 3x3 part = a matrix's */
#define NJ_FN_ROTATE_QUAT                      0x80387FC4u   /* unnamed: current x the rotation of quaternion (vec3, f1 w) -
                                                                 FLAGGED: its callee 0x8031F188 is taken to be MTXQuat
                                                                 (it sits where the SDK has it) */
#define NJ_TREE_MATRIX                         0x8053CCC0u   /* the matrix an object node with flag 0x800 saves / 0x1000 restores */
#define PSO3_Nj_FlushModelBatch                0x80389AA4u
#define PSO3_Nj_ApplyMeshMaterial              0x8038A4F8u
#define PSO3_Nj_SetVertexArrays                0x8038AAA0u
#define PSO3_Nj_FogSetEnabled0                 0x80391224u
#define PSO3_GXSetZMode                        0x80338104u
#define PSO3_GXSetZCompLoc                     0x80338138u
#define PSO3_GXCallDisplayList                 0x80338378u
#define PSO3_GXLoadPosMtxImm                   0x80338730u
#define PSO3_GXLoadNrmMtxImm                   0x80338780u
#define PSO3_GXSetCurrentMtx                   0x803387D0u
#define PSO3_GXLoadTexMtxImm                   0x80338808u
#define PSO3_MTXTranspose                      0x8031EDA4u
#define PSO3_MTXInverse                        0x8031EDF4u
#define PSO3_MTXTrans                          0x8031F12Cu

/* ---- a mesh's material (port/ninja_material.c) ---- */
#define NJ_MAT_HANDLERS                        0x80494618u   /* u32[] -> the handler per material command kind */
#define NJ_FN_MAT_LOOKUP                       0x80389C40u   /* unnamed: (kind, argument) -> what to apply, 0 = cached */
#define NJ_ALT_BLEND                           0x8057BCD8u   /* r13-0x6248: u32 the alternative blend word */
#define NJ_ALPHA_REF                           0x8057BCE8u   /* r13-0x6238: u32, low byte = the alpha test reference */
#define NJ_TEXLIST_PTR                         0x8057ED4Cu   /* r13-0x31D4: u32 -> the current texture list context */
#define NJ_ENV_VALUE                           0x8053D370u   /* f32 compared by render-mode bits 0x10/0x20 (FLAGGED) */
#define PSO3_GXSetAlphaCompare                 0x80337894u
#define PSO3_GXSetBlendMode                    0x80338058u

/* ---- the material command handlers (port/ninja_matcmd.c) ---- */
#define NJ_GX_COMP_COUNTS                      0x804946C4u   /* u32[]: Ninja component count -> GXCompCnt */
#define NJ_GX_COMP_TYPES                       0x804946E8u   /* u32[]: Ninja component type -> GXCompType */
#define NJ_GX_TEXCOORDS                        0x8049467Cu   /* u32[]: -> GXTexCoordID */
#define NJ_GX_TEXMAPS                          0x804946A0u   /* u32[]: -> GXTexMapID (0xFF = none) */
#define NJ_GX_TEXMTXS                          0x80494714u   /* u32[]: -> GX texture matrix (0x3C = identity) */
#define NJ_LIGHT_MASK                          0x8057ED94u   /* r13-0x318C: u32 the GX light mask */
#define NJ_DIFFUSE_FN                          0x8057BCD4u   /* r13-0x624C: u32 GXDiffuseFn */
#define NJ_ATTN_FN                             0x8057BCD0u   /* r13-0x6250: u32 GXAttnFn */
#define NJ_ALT_MAT_COLOUR                      0x8057BCDCu   /* r13-0x6244: GXColor used with draw flag 2 */
#define NJ_ADD_COLOUR                          0x8053D370u   /* f32[4] RGBA added to / replacing the material colour
                                                                 (render mode 0x20 / 0x10); the same address as NJ_ENV_VALUE */
#define NJ_HOOK_CHANS                          0x8057ECE8u   /* r13-0x3238: fn(0), sets up the reserved colour channels */
#define NJ_HOOK_TEXGENS                        0x8057ECECu   /* r13-0x3234 */
#define NJ_HOOK_TEVS                           0x8057ECF0u   /* r13-0x3230 */
#define NJ_HOOK_CHANS_AFTER                    0x8057ECF4u   /* r13-0x322C: fn(first slot), the extra ones after the material's */
#define NJ_HOOK_TEXGENS_AFTER                  0x8057ECF8u   /* r13-0x3228 */
#define NJ_HOOK_TEVS_AFTER                     0x8057ECFCu   /* r13-0x3224 */
#define NJ_TEXMTX_REMAP                        0x8057ED00u   /* r13-0x3220: u32, non-zero = identity texgen matrix 0x3C -> 0x1E */
#define NJ_FN_FIELD2                           0x80389C30u   /* unnamed: (word, i) -> 2-bit field i */
#define NJ_FN_MAT_CHANNEL                      0x80389D08u   /* unnamed: (channel, value) -> GXSetChanCtrl x2 */
#define NJ_FN_FLOATS_TO_RGBA                   0x80386458u   /* unnamed: f32[4] -> RGBA8 (paired-single quantised stores) */
#define NJ_FN_RGBA_TO_FLOATS                   0x80386480u   /* unnamed: RGBA8 -> f32[4] */
#define PSO3_GXSetChanMatColor                 0x80335D38u
#define PSO3_Nj_LoadTexNum                     0x80390FF8u

/* ---- draw-state setters (port/ninja_state.c) ---- */
#define PSO3_GXInitTexObj                      0x80336160u
#define PSO3_GXInitTexObjCI                    0x803363D4u   /* 9 arguments: the palette name on the stack */
#define PSO3_GXLoadTexObj                      0x80336750u
#define NJ_TEXOBJ                              0x8053DA50u   /* Ninja's GXTexObj for LoadTexNum */
#define NJ_GX_TEXMAP_IDS                       0x804948A8u   /* u32[]: map index -> GXTexMapID */
#define NJ_CONST_ATTR_A                        0x8057ED84u   /* r13-0x319C: SetConstantAttr's first word */
#define NJ_CONST_ATTR_B                        0x8057ED80u   /* r13-0x31A0: its second word */
#define NJ_BLEND_MODES                         0x80431948u   /* u32[12]: Ninja blend mode -> blend factor (0-7) */
#define PSO3_Nj_Begin2DOpaque                  0x80391468u
#define PSO3_Nj_Begin2DBlend                   0x8039148Cu
#define NJ_FN_CUR_COLUMN_MAJOR                 0x803910DCu   /* unnamed: the current matrix in column-major order, in place */
#define NJ_LIGHTS                              0x8053D3D8u   /* GXLightObj[6], 0x40 each */
#define NJ_GX_LIGHT_IDS                        0x80494820u   /* u32[6]: light index -> GXLightID */
#define NJ_LIGHT_DISTANCE                      0x8057ED90u   /* r13-0x3190: f32, how far light 0 sits along -its vector */
#define PSO3_gjLight_CheckId                   0x8038D9C4u   /* OSPanic unless 0 <= id <= 5 */
#define PSO3_GXSetChanAmbColor                 0x80335C44u
#define PSO3_GXInitLightPos                    0x80335B90u
#define PSO3_GXInitLightDir                    0x80335BA0u
#define PSO3_GXInitLightColor                  0x80335BBCu
#define PSO3_GXLoadLightObjImm                 0x80335BC8u
#define PSO3_MTXMultVecArray                   0x8031F56Cu
#define PSO3_MTXMultVecSR                      0x8031F5F8u
#define PSO3_Nj_TranslateM                     0x80387CA8u
#define PSO3_Nj_CalcPointCur                   0x80387F0Cu
#define PSO3_Nj_CalcVectorCur                  0x80388018u
#define NJ_VEC_W                               0x8057BCC8u   /* r13-0x6258: f32, CalcVectorCur's w */
#define PSO3_VIGetNextField                    0x80325894u
#define PSO3_GXSetViewportJitter               0x803388BCu
#define PSO3_GXSetViewport                     0x803389C0u
#define PSO3_GXInvalidateVtxCache              0x80333EE0u
#define PSO3_GXInvalidateTexAll                0x803369F0u
#define NJ_ENVMAP_MATRIX                       0x8053D340u   /* the env-map draw's GPU matrix 0 */
#define NJ_ENVMAP_A                            0x8057EDD0u   /* r13-0x3150: u32, set 0 by EnvMapBegin */
#define NJ_ENVMAP_B                            0x8057EDD4u   /* r13-0x314C: u32, set -1 by EnvMapBegin */
#define NJ_ENVMAP_END_HOOK                     0x8057EDDCu   /* r13-0x3144: fn(), called by EnvMapEnd */
#define NJ_FN_ALPHA_REF                        0x80392DB0u   /* unnamed: GXSetAlphaCompare(GREATER, ref, AND, ALWAYS, 0) */
#define PSO3_Nj_EnvMapBegin                    0x80393774u
#define PSO3_Nj_EnvMapEnd                      0x80393888u
#define NJ_FN_ENVMAP_WALK                      0x803921E0u   /* unnamed: (object, callback) - walks an object tree for the env-map draw */
#define NJ_ENVMAP_TREE_MATRIX                  0x8053DA90u   /* the matrix an env-map object node with flag 0x800 saves / 0x1000 restores */
#define NJ_FN_SET_CURRENT_3X3                  0x80392190u   /* unnamed: (src) - the current matrix 3x3 part = src's */
/* the game's render-state helpers (render_state.c) */
#define GAME_RSTATE_BASE                       0x804A0660u   /* the block holding the render-state records (+0x140 / +0x154 / +0x168) */
#define GAME_RSTATE                            0x804A07A0u   /* the current render-state record (0x14 bytes: +0 alpha func, +4 Z loc u8, +5 Z test u8, +8 Z func, +0xC Z update u8, +0xD alpha ref u8, +0x10 Ninja draw mode) */
#define GAME_RSTATE_COPY                       0x804A07B4u   /* a second copy of the defaults, made at init (FLAGGED: its use not traced) */
#define GAME_RSTATE_SAVED                      0x804A07C8u   /* the saved render-state record (RenderState_Save / _Restore, Gx_ApplyAlphaZState) */
#define GAME_TEV_SWAP_IDENTITY                 0x803EB350u   /* u32[4] {0, 1, 2, 3} - the channel selectors Gx_SetTevSwapModeAndTable picks from */
#define GAME_VIEW                              0x804965B4u   /* the screen view (0x48 bytes; +8 / +0xC the screen centre) */
#define GAME_VIEW_SAVED                        0x804965FCu   /* its backup (Gx_ResetFullScreenView saves, Gx_ApplyScreenShift restores) */
#define GAME_VIEW_SHIFTED                      0x8057C182u   /* r13-0x5D9E: u16, 1 while the screen view is shifted off centre */
#define GAME_CAMERA_OBJ                        0x8057C168u   /* r13-0x5DB8: u32 -> the camera object (+0x19C its projection angle), or 0 */
#define PSO3_Record16_Copy                     0x8009ECDCu
#define PSO3_Gx_ApplyAlphaZState               0x8009F09Cu
#define PSO3_Struct48_CopyRows                 0x8001E750u
#define PSO3_SplitScreen_IsActive                      0x800C64F0u
#define PSO3_GetGlobal5DA4                     0x8001E1CCu
#define PSO3_Global_StoreVec2                  0x800FBD14u
#define PSO3_Nj_SetConstantMaterial            0x8038D528u
#define PSO3_Nj_ColorBlendingMode              0x8038B390u
#define NJ_FN_ENVMAP_SET_END_HOOK              0x80393D84u   /* Nj_EnvMapSetEndHook (port) */
#define NJ_FN_SET_AFTER_DRAW_HOOK              0x8038AFC0u   /* Nj_SetAfterDrawHook (port) */
#define NJ_FN_SET_DRAW_MODE                    0x8038AF88u   /* Nj_SetDrawMode (port) */
#define NJ_FN_SET_ALPHA_REF_VALUE              0x8038B504u   /* Nj_SetAlphaRefValue (port) */
#define NJ_FN_SET_PROJECTION                   0x80384BB4u   /* Nj_SetProjection (port): (angle, f1 aspect, f2 near, f3 far) */
#define GAME_MOTION_MTX_OUT                    0x8057C694u   /* r13-0x588C: u32 -> where PSO3_Nj_GetMatrix_Thunk copies the next node matrix */
#define GAME_PRINT_CTX                         0x8057A4CCu   /* r13-0x7A54: the debug text context Frame_End flushes */
#define PSO3_Nj_GetMatrix_Thunk                0x800A0558u
#define PSO3_Nj_SetMotionCallback              0x80394100u
#define NJ_FN_DRAW_MOTION_BLEND_ENVMAP         0x80393EB4u   /* Nj_DrawMotionBlendEnvMap (port): (tree, motion pair, f1 frame) */
#define PSO3_Nj_DrawMotionEnvMap               0x80393F14u
#define PSO3_Nj_MotionRotAltInterpOn           0x80393FE4u
#define PSO3_Nj_MotionRotAltInterpOff          0x80393FF0u
#define PSO3_Stub_Nop_EF                       0x8009FDE0u
#define PSO3_Stub_Nop_EG                       0x8009FDDCu
#define PSO3_Nj_SetupInvTransposeNrmMtxA_Thunk 0x800FB708u
#define PSO3_Nj_SetupInvTransposeNrmMtxB_Thunk 0x800FB820u
#define PSO3_Nj_LoadInvTransposeNrmMtxA        0x800FB758u
#define PSO3_Nj_LoadInvTransposeNrmMtxB        0x800FB870u
#define NJ_FN_SET_MOTION_NODE_HOOK             0x8038AFE8u   /* Nj_SetMotionNodeHook (port) */
#define PSO3_BGM_SegmentSequencerUpdate        0x8000E84Cu
#define PSO3_Render_CullOff                    0x8009EBBCu
#define PSO3_Nj_PrintFlush                     0x80386BE8u
#define PSO3_Nj_EndFrameCopyDisp               0x8038B624u
#define NJ_FN_END_FRAME                        0x8038B668u   /* Nj_EndFrame (port) */
#define PSO3_TObject_UpdateChildren_Thunk2     0x8000E8ACu
#define PSO3_Ui_DrawRotatedSprite              0x80132020u
#define NJ_FN_DRAW_2D_UV                       0x80391C18u   /* Nj_Draw2DUV (port): (vertices, count, blend) */
#define GAME_SCREEN_OFS_A                      0x8057A4D4u   /* r13-0x7A4C: f32, a screen offset Gx_SetScissorFromRect subtracts (FLAGGED: x or y unknown) */
#define GAME_SCREEN_OFS_B                      0x8057A4D0u   /* r13-0x7A50: f32, the other one */
#define PSO3_Gfx_DrawColoredStrip2D            0x800FC024u
#define PSO3_Global5C28_SetAndStore            0x800C8F9Cu
#define NJ_FN_TEX_LOAD_TLUT                    0x8038973Cu   /* Nj_Tex_LoadTlut (port) */
#define PSO3_Nj_Control3D                      0x8038D514u
#define PSO3_Nj_SetConstantAttr                0x8038D51Cu
#define NJ_STATE_ED0C                          0x8057ED0Cu   /* r13-0x3214: u32 a saved Ninja state record puts back (FLAGGED: meaning unknown) */
#define PSO3_SysFree                           0x8002C634u
#define GAME_FONT_SINGLE_BYTE_OK               0x8057C51Cu   /* r13-0x5A04: u32; 0 = Font_DrawText reads two-byte (SJIS) characters (FLAGGED: meaning inferred) */
#define GAME_FONT_VERTICAL                     0x8057CF98u   /* r13-0x4F88: u32, newline moves x instead of y (FLAGGED: vertical text, inferred) */
#define GAME_FONT_WRAP_X                       0x8057CF90u   /* r13-0x4F90: f32, the x past which a line wraps */
#define GAME_FONT_CLIP                         0x8057CF94u   /* r13-0x4F8C: u32, clip glyphs to GAME_FONT_WINDOW */
#define GAME_FONT_WINDOW                       0x8057CF88u   /* r13-0x4F98: u32 -> the text window rectangle */
#define GAME_FONT_Z                            0x8057CF8Cu   /* r13-0x4F94: f32, the glyph sprites' depth */
#define PSO3_TNECFontEORFunction_ParseEscapeCodes 0x800A2068u
#define PSO3_Nj_Begin2DAndSetSprite            0x800A2BD4u
#define PSO3_Nj_End2D_Thunk                    0x800A2BB4u
#define PSO3_SJIS_ToGlyphIndex                 0x800A2700u
#define PSO3_Text_GetCharWidthClass            0x800A2678u
#define PSO3_Font_SetGlyphQuadWidth            0x800A2324u
#define PSO3_Font_SetupGlyphSprite             0x800A2AF8u
#define PSO3_Geometry_PointInBox               0x801587E8u
#define PSO3_Sprite_ClipToWindowRect           0x80158960u
#define PSO3_Window_ScaleRect                  0x801585A0u
#define PSO3_Nj_DrawSpriteQuad                 0x8038D670u
#define GAME_AE_TRAVERSE_ARG0                  0x8041AB70u   /* u32[3] template of TAeLayer_DrawTransformed's traverse argument; only +0 is kept */
#define PSO3_TAeLayer_GetDrawParams            0x8024F300u
#define PSO3_AeAnim_Traverse                   0x80250374u
#define PSO3_Nj_PushMatrixFrom                 0x80387E78u
#define PSO3_Nj_PopMatrixN                     0x80387EE0u
#define GAME_LIGHT_PARAMS                      0x8049AAC0u   /* the scene light parameters Light_ApplySceneLight copies (+0xC direction, +0x28 colour, +0x38 ambient) */
#define GAME_MOTION_MTX_BUF                    0x8057C690u   /* r13-0x5890: u32 -> the node matrix buffer of the motion shadow */
#define GAME_PLAYER_VIEWS                      0x80496680u   /* Mtx[4]: the per-player view matrices (Camera_WorldToView) */
#define GAME_VIEW_MATRIX                       0x80496650u   /* Mtx: the view matrix otherwise */
#define GAME_BORDER_TEXLIST                    0x8057C2D0u   /* r13-0x5C50: u32 -> the screen border texture list */
#define GAME_BORDER_RECT                       0x80438908u   /* the screen border sprite rectangle record */
#define NJ_FN_2D_END_B                         0x80391FB8u   /* unnamed: the 2D end (Nj_2DEnd, second copy) */
#define PSO3_LightParams_Copy                  0x8008E8F8u
#define PSO3_BattleTable_GetEntry8             0x80228DECu
#define PSO3_Scene_GetCurrentSub               0x8011BAB0u
#define PSO3_Nj_SetLightVector                 0x8038DC78u
#define PSO3_Nj_SetLightColor                  0x8038DBA8u
#define PSO3_Nj_LoadLight                      0x8038DD3Cu
#define PSO3_Nj_SetLightAmbient                0x8038DA0Cu
#define PSO3_Stub_Nop_BZ                       0x800FC91Cu
#define PSO3_Nj_PushAndPopMatrix_Thunk         0x800FC778u
#define PSO3_Battle_GetLocalPlayerIndexEx      0x800C66E0u
#define PSO3_Nj_MultiMatrixPre                 0x80387DF0u
#define PSO3_Object_GetRecord30                0x8007B644u
#define PSO3_Nj_SetMatrix                      0x803879A8u
#define PSO3_TObjPlayer_GetLocalPlayerSaveSlot 0x8001E938u
#define PSO3_Stub_Return0ViaThunk              0x80049270u
#define PSO3_Gfx_ResetZState                   0x8009EFB0u
#define PSO3_Sprite_DrawUVFlip                 0x800FBA28u
#define PSO3_Struct20_CopyFloats               0x800A2ED0u
#define GAME_WINICON_TEXLIST                   0x8057CF50u   /* r13-0x4FD0: u32 -> the window icon texture list */
#define PSO3_NjNode_MaxReach                   0x8020CA20u
#define PSO3_Nj_Vec3_Length                    0x8038725Cu
#define PSO3_Nj_Begin2D                        0x8038D610u
#define PSO3_Nj_End2D                          0x8038D650u
#define PSO3_Nj_SetSpriteTexAndColor           0x8038D904u
#define PSO3_Table_GetRecord8D                 0x80160668u
#define PSO3_TGaugeBar_ClipAndScaleRect        0x80158AD8u
#define GAME_ITEM_DRAWING                      0x8057C4ECu   /* r13-0x5A34: u32 -> the item being drawn (TItemEquip_DrawModel) */
#define GAME_ITEM_S16                          0x8057C4E8u   /* r13-0x5A38: s16 the item's +0x1D4 while it is drawn (FLAGGED: meaning unknown) */
#define GAME_ITEM_RGB                          0x8049AA08u   /* u16[3] the drawn item's colour bytes (+0x21..+0x23 of its +0x1E4) */
#define GAME_ITEM_BITS                         0x8057C3C4u   /* r13-0x5B5C: the bits cleared after an item draw (Bits32_Clear) */
#define GAME_FN_ITEM_NODE_CB                   0x8007AE9Cu   /* unnamed: the item draw's node / motion callback */
#define PSO3_Global_Clear5b60                  0x8007B964u
#define PSO3_TItem_TestFlag400At4              0x8005C4DCu
#define PSO3_Object_GetSigned179               0x80065BBCu
#define PSO3_TObjPlayer_GetEntry30             0x8005A6E8u
#define PSO3_TCFigure_BeginBoneCapture         0x80211AA8u
#define PSO3_CardFigure_BeginOverlayDraw       0x80211570u
#define PSO3_CardFigure_EndOverlayDraw         0x802110C4u
#define PSO3_TItem_TestFlag40                  0x8005C534u
#define PSO3_TItemEquipBase_GetOwnerF608       0x8005C5D8u
#define PSO3_Object_SetE0                      0x8007B95Cu
#define PSO3_ParticleCtrl_CopyRgba_Thunk3      0x801D7228u
#define PSO3_ItemMag_SetFade                   0x801D70B8u
#define NJ_FN_SET_ALT_BLEND                    0x8038AFC8u   /* Nj_SetAltBlend (port) */
#define PSO3_Nj_SetWhiteMaterial               0x8009EC28u
#define PSO3_TItemEffCane_TestFlags1C0         0x80063BCCu
#define GAME_MAGIC_S32_G                       0x80419260u   /* f64 a seventh signed int-to-float magic (TCFigureCreatureBase_Render2) */
#define GAME_MAGIC_S32_H                       0x803ED4A0u   /* f64 an eighth signed int-to-float magic (TObjPlayer_DrawAttachedParts) */
#define PSO3_TCFigureCreatureBase_GetCardSlotObj 0x802109FCu
#define PSO3_TCFigureCreatureBase_GetOwnerCardData 0x80210960u
#define PSO3_TCFigureCreatureBase_GetMapFolderEntry 0x802129A0u
#define PSO3_Motion_IsFrameInClip              0x802CF610u
#define PSO3_Motion_IsFrameInClip_Thunk        0x802CF5C4u
#define PSO3_CineFigure_GetMotionFrameCounter  0x802CF498u
#define PSO3_TObjEnemy_SetFlag400              0x800499F0u
#define PSO3_TCFigureCreatureBase_FogDisable_Push 0x80209B08u
#define PSO3_TCFigureCreatureBase_FogEnable_Pop 0x80209B3Cu
#define PSO3_TObjEnemy_ClearFlag400            0x800499E0u
#define PSO3_TItem_GetF1C                      0x8005C610u
#define PSO3_ChrModel_DrawEnvMapTinted         0x801865A0u
#define PSO3_Nj_SetTexNumAndFlag               0x80186B14u
#define PSO3_Nj_ResetTexNumAndFlag             0x80186AE8u
#define PSO3_TObjPlayer_DrawEnvMapped          0x800CDBDCu
#define GAME_FIGURE_BASE_MATERIAL              0x80446E10u   /* f32[4] the creature figure base constant material (TCFigureCreatureBase_Render) */
#define GAME_MAGIC_U32_F                       0x80419268u   /* f64 a sixth unsigned int-to-float magic (TCFigureCreatureBase_Render) */
#define GAME_FIGURE_LABEL_DX                   0x8057DA34u   /* r13-0x44EC: f32 the figure label x offset (guard byte +4) */
#define GAME_FIGURE_LABEL_DY                   0x8057DA3Cu   /* r13-0x44E4: f32 the figure label y offset (guard byte +4) */
#define PSO3_SpecialCam_SetupScissorOnly       0x80191EE4u
#define PSO3_Object_Get14                      0x801DEA34u
#define PSO3_Object_GetNested14                0x802CF560u
#define PSO3_Gx_SetupTevAndTex                 0x802E71B4u
#define PSO3_Nj_ResetStateIfFlag               0x802E7160u
#define PSO3_Object_CallVf12AndGetSeatA        0x80219858u
#define GAME_PARTICLE_HEAP                     0x8057C674u   /* r13-0x58AC: u32 -> the particle heap (ParticlePool_Alloc) */
#define GAME_PARTICLE_HEAP_ALT                 0x8057C260u   /* r13-0x5CC0: u32 -> the overflow heap particles fall back to */
#define PSO3_Heap_AllocFrom                    0x8009E8B4u
#define PSO3_TCFrameItem_Get_20                0x80201DA0u
#define PSO3_TObject_CallVf13                  0x801DD284u
#define PSO3_Object_GetAt64c0                  0x80214F48u
#define PSO3_Object_GetAt65e0                  0x80214F38u
#define PSO3_Battle_GetPlayerField22c          0x801EE434u
#define PSO3_AI_Sim_GetPlayerField228          0x801EE460u
#define PSO3_Object_GetSlotFromIndex           0x80213124u
#define PSO3_Object_GetAt66b0                  0x80212978u
#define PSO3_Object_Check50Is2                 0x80214F58u
#define PSO3_Object_Load65c0                   0x80214F20u
#define PSO3_DiceFrame_TrackRoll               0x8021462Cu
#define PSO3_TCAeFrm_ReleaseAeSlot             0x80213150u
#define PSO3_TCAeFrm_SetKind38                 0x80213070u
#define PSO3_TCAeFrm_Update                    0x8021DAD0u
#define PSO3_Ae_Get4                           0x8024F2ECu
#define GAME_DRAW_LINE_CTRL                    0x8057A628u   /* r13-0x78F8: u32 -> the TAdDrawLineCtrl instance */
#define PSO3_Object_GetSignedD8                0x8021294Cu
#define PSO3_BattleCtx_GetPlayerSlotEntry      0x8021C940u
#define PSO3_BattleCtx_GetSlotEntry5910        0x8021CA44u
#define PSO3_Obj_GetWord0                      0x801DEA04u
#define PSO3_TCMapFolder_IsSelectable          0x801DF6F4u
#define PSO3_TCFigureCreatureBase_GetSlotCardData 0x80210994u
#define GAME_SHADOW_LIGHT_ORIGIN               0x80436168u   /* f32[3] the spot shadow light origin (Shadow_SetupSpotProjection) */
#define GAME_MAGIC_S32_I                       0x803F3F80u   /* f64 a ninth signed int-to-float magic (ChrModel_DrawEnvMapTinted) */
#define GAME_PHASE_ICON_DY                     0x8057DA68u   /* r13-0x44B8: f32 the phase icon height offset (guard byte +4) */
#define GAME_MAGIC_U32_G                       0x80419378u   /* f64 a seventh unsigned int-to-float magic (TCAeFrmPhase_Render) */
#define PSO3_MTXLightFrustum                   0x8031F3B8u
#define GAME_MAG_FADE_STATE                    0x8057D5C8u   /* r13-0x4958: u32 -> the mag fade state (+0 render mode, +4 / +8 constant attributes, +0xC / +0x1C saved colours, +0x2C f32 fade) */
#define GAME_MAG_FADE_COLOUR                   0x804142F8u   /* f32[4] the mag fade colour template (ItemMag_SetFade) */
#define GAME_BONE_CAPTURE_ORIGIN               0x804742D4u   /* f32[3] the point TCFigure_BeginBoneCapture transforms (FLAGGED: presumably zero) */
#define GAME_RIRI_NODE_INDEX                   0x8057D930u   /* r13-0x45F0: s32 the RiRi motion node counter */
#define GAME_RIRI_NODE_ANGLE                   0x8057D934u   /* r13-0x45EC: s32 the RiRi node 1 Y angle */
#define GAME_RIRI_NODE_POINTS                  0x8057D938u   /* r13-0x45E8: u32 -> two f32[3] points moved at node 0xE */
#define PSO3_TParticleCtrl_CopyRgba_Thunk4     0x801D7158u
#define PSO3_ParticleCtrl_CopyRgba_Thunk4      0x801D7188u
#define PSO3_BattleUi_QueueFx12_Thunk          0x802652D8u
#define PSO3_Camera_GetViewMatrixForLocalPlayer 0x8001E898u
#define PSO3_TItem_CanActLocally               0x8005C494u
#define PSO3_Object_GetSignedHalfB8            0x80079598u
#define PSO3_TObjPlayer_TestFlagB0_4           0x8007958Cu
#define PSO3_TObj_GetModelNodePos              0x8007B54Cu
#define PSO3_TItemEffectWeapon_AddTrailSegment 0x801D6534u
#define GAME_PHASE_FRAME_TABLES                0x80474908u   /* s32[12] x 3 by phase: +0 phase icons, +0x30 layout element 0x2F4 values, +0x60 phase sounds */
#define PSO3_Object_GetA0                      0x801DF484u
#define PSO3_TCFigure_IsAnimPlaying            0x8021CB48u
#define PSO3_Battle_AnyFigureBusy              0x801EAB7Cu
#define PSO3_Battle_IsPlayersPhaseTurn         0x801EBDB0u
#define PSO3_Battle_PlayerMayActNow            0x801EBF54u
#define PSO3_Object_Get3cE                     0x801E509Cu
#define PSO3_StageComp_ChildHost_IsStageInteractive 0x80216794u
#define PSO3_Object_Get54B                     0x801E0708u
#define PSO3_TCAeFrm_RebuildSprite             0x8021DFF4u
#define PSO3_TCAeFrm_SetSecondaryOwner         0x80212A30u
#define PSO3_LayoutElem_SetKind2               0x8024EFA4u
#define PSO3_SE_Play                           0x80130608u
#define PSO3_Ae_SetF30                         0x8024F298u
#define PSO3_Object_Max67f0                    0x80219678u
#define PSO3_Battle_GetPlayerObj               0x801EC080u
#define PSO3_Battle_IsPlayerActive             0x801EB9E4u
#define PSO3_Battle_AllPlayersFlag8            0x801EA624u
#define PSO3_Battle_AllPlayersReady            0x801EEE30u
#define PSO3_BattlePlayer_QueryStage           0x801EEEF8u
#define PSO3_Object_GetAt65e0                  0x80214F38u   /* (item-20, i): the [.. + 0x65E0 + 4 i] word */
#define PSO3_SysFree_Thunk23                   0x80214764u   /* (ptr, refcount s16): frees while ref > 0 */
#define PREDICE_TINT_GREY                      0xFFA0A0A0u   /* the ARGB of the active banner's sprite (lis -0x5f / addi -0x5f60) */
#define PSO3_TCMapFolder_AreAllPlayersIdleViaThunk 0x801DF48Cu
#define GAME_MOTION_CLIP                       0x8057DF1Cu   /* r13-0x4004: u32 -> the playing motion clip (+0x1C frame, +0x20 descriptor: s16 +0 id, +0xC start, +0x10 length; +0x2C value) */
#define GAME_MOTION_CLIP_OFFSET                0x8057B5D8u   /* r13-0x6948: s32 frame offset subtracted from the clip frame */
#define PSO3_Object_SetFlagB0                  0x8003E9E8u
#define PSO3_Object_GetB0Bit5                  0x800E7618u
#define PSO3_TObjMotion_PauseMotion            0x800DF8ACu
#define PSO3_TObjMotion_AdvanceMotion          0x800A0BACu
#define PSO3_TObjMotion_ResumeMotion           0x800E0928u
#define PSO3_Object_ClearB0Bit0                0x8003D08Cu
#define PSO3_TAeObject_UpdateLoad              0x8024F890u
#define PSO3_TCFigureCreatureBase_IsDeadOrOverDamaged 0x8020BF00u
#define GAME_FIGURE_TICK                       0x8057C36Cu   /* r13-0x5BB4: s32 frame counter read by the creature status aura (FLAGGED: likely the global frame counter) */
#define GAME_STATUS_AURA_MASKS                 0x80419234u   /* u32[4] card status bits (+0x28) that show an aura particle */
#define GAME_STATUS_AURA_EFFECTS               0x80419244u   /* u32[4] the particle id per status (index 4 read when none is set, as the original) */
#define GAME_AURA_PULSE_BASE                   0x8057DA4Cu   /* r13-0x44D4: f32 aura glow base (lazy, guard byte +4) */
#define GAME_AURA_PULSE_AMP                    0x8057DA54u   /* r13-0x44CC: f32 aura glow amplitude (lazy, guard byte +4) */
#define GAME_AURA_PULSE_RATE                   0x8057DA5Cu   /* r13-0x44C4: f32 aura glow angle rate (lazy, guard byte +4) */
#define PSO3_Particle_Create                   0x800348C4u
#define PSO3_Heap_Alloc                        0x80134514u
#define PSO3_TCFigureCreature_CreateWithParticle 0x802E9A7Cu
#define PSO3_ParticleSystem_CreateWithModel    0x802E95F0u
#define PSO3_UIObject_SetFlag0x10              0x80018538u
#define PSO3_TAdDrawLineTask_ClearFlag10       0x80018220u
#define GAME_MAGIC_U32_H                       0x803EB398u   /* f64 an eighth unsigned int-to-float magic (TObjMotion_BeginMotion) */
#define PSO3_TObjMotion_TestFlagB0             0x800A0A68u
#define PSO3_TObjMotion_ClearFlagsB0           0x80042A50u
#define PSO3_TObjMotion_GetMotionPtr           0x800A0244u
#define PSO3_TObjMotion_CacheMotionPtr         0x800A021Cu
#define PSO3_TObjMotion_SetMotionFlag80        0x800A0A54u
#define PSO3_TObjMotion_BeginMotion            0x800A0804u
#define GAME_FIGURE_ANIM_TABLES                0x80474B00u   /* figure animation flag tables: +0x6C0 / +0x6F0 / +0x720 / +0x750 u32*[kind] -> 8-byte entries by phase (flags at +4) */
#define PSO3_Object_GetAt5e08                  0x801E06D0u
#define PSO3_CheckThresholdForIndex            0x802537A0u
#define PSO3_ActionPool_GetRecord              0x802175C8u
#define PSO3_Battle_PlayerMayActNowFromObj     0x80218EF0u
#define PSO3_Battle_GetTimeRemaining           0x80229554u
#define GAME_MAGIC_S32_J                       0x803E9F90u   /* f64 a tenth signed int-to-float magic (Obj_UpdateSineMotionAlt3) */
#define PSO3_Obj_UpdateSineMotionAlt3          0x8005A1A8u
#define PSO3_TCCPlayerTexLoad_Reset            0x802C88E4u
#define PSO3_TCCPlayerTexLoad_Request          0x802C8944u
#define PSO3_ADXF_GetStat                      0x8037AE84u
#define PSO3_ADXF_Close                        0x8037BA70u
#define PSO3_GetGlobal5DDC                     0x8001B7E0u
#define PSO3_TCCPlayerTexLoad_DecompressAndUpload 0x802C8830u
#define GAME_READY_FRAME_MIN_SCALE             0x8057B180u   /* r13-0x6DA0: f32 ready frames at or below this scale y count as ready by timer */
#define PSO3_TCAeFrm_GetScale                  0x8021D8C8u
#define PSO3_TCardReadyFrame_IsReadyByTimer    0x8021F29Cu
#define GAME_READY_FRAME_MAX_SCALE             0x8057B184u   /* r13-0x6D9C: f32 ready frames above this scale y use sprite 0xF5 */
#define PSO3_Global_ReturnMinus1               0x8021968Cu
#define PSO3_AeAnim_ResetChannelFrames         0x8024EEACu
#define PSO3_CardInfoPanel_Fill                0x8021F940u
#define PSO3_SysAlloc                          0x8002C654u
#define PSO3_TAeAnimClipPlayer_Ctor2           0x8024F838u
#define PSO3_ModuleTable_FindWidgetOwner_Thunk 0x802125F8u
#define PSO3_TeamMask_ToBattleSlot             0x8020D5B0u
#define GAME_ITEM_RENDER_INIT                  0x8057C3E4u   /* r13-0x5B3C: s8 guard - TItem_Render has filled GAME_ITEM_RENDER_PTMFS */
#define GAME_ITEM_RENDER_PTMF_SRC              0x8043E048u   /* item render data; +0xC0: the first three draw pointer-to-members (12 bytes each) */
#define GAME_ITEM_RENDER_PTMFS                 0x8043E12Cu   /* pointer-to-member[4] the item draw per equip state (filled once by TItem_Render) */
#define GAME_ITEM_RENDER_PTMF_LAST             0x8042E9D8u   /* the fourth item draw pointer-to-member (12 bytes) */
#define PSO3_TObject_RenderFlaggedChildren     0x80134688u
#define PSO3_Object_Clear4Bits                 0x801344C0u
#define PSO3_TItem_GetEquipState               0x8005BC60u
#define GAME_BOARD_DIMS                        0x804D6F58u   /* s16[2] board width / height used by BoardToWorld (FLAGGED: meaning inferred from the formula) */
#define GAME_BOARD_WORLD_ORIGIN                0x804F1940u   /* s16[2] the board world origin x / z used by BoardToWorld (FLAGGED: inferred) */
#define GAME_ITEM_PMT                          0x8057C4CCu   /* r13-0x5A54: u32 -> the item parameter table (+0x18: photon colour entries, 0x24 bytes each) */
#define PSO3_Global_Get48e4                    0x801F4328u
#define PSO3_csnVecterUnder_Thunk              0x801F4240u
#define PSO3_ItemPMT_GetPhotonColor            0x80077DE4u
#define GAME_MAGIC_U32_I                       0x803F2858u   /* f64 a ninth unsigned int-to-float magic (Window_AnimateRectStep) */
#define PSO3_TWindow_SyncRectFromTarget        0x8014E8F0u
#define PSO3_CardTable_GetRecordById_Thunk     0x8022C7C0u
#define PSO3_Color_Modulate_Thunk              0x80224EDCu
#define PSO3_CardGlyph_GetSize                 0x802246C4u
#define GAME_MAGIC_S32_K                       0x80419630u   /* f64 an eleventh signed int-to-float magic (StageComp_ChildHost_PickIdleAnim) */
#define GAME_PSO_TEXT_CACHE                    0x8057DEBCu   /* r13-0x4064: u32 -> the player text-texture cache (MRU list +0x24, pinned entry +0x28) */
#define GAME_SCREEN_CAPTURE_FLAGS              0x8057C254u   /* r13-0x5CCC: u8 screen capture effect flags */
#define PSO3_TCardPsoText2_Reset               0x802C9334u
#define PSO3_List_FindByKeyAndProcess          0x802C8D38u
#define PSO3_TCardPsoText2_ResetThunk          0x802C8D90u
#define PSO3_TCardPsoText2_Reset_Thunk         0x802C9244u
#define PSO3_TCardPsoText2_Reset_Thunk2        0x802C91DCu
#define GAME_BOARD_FX                          0x8057ADC8u   /* r13-0x7158: board effect params - five pulses (colour A, colour B, speed) from +0, ripple radius +0x3C, ripple glow +0x40..+0x54 */
#define GAME_BOARD_RES                         0x8057D5F8u   /* r13-0x4928: u32 -> the board model set (BinModel entries 0-8) */
#define GAME_BOARD_MODE_FLAGS                  0x8057ED0Cu   /* r13-0x3214: u32 board draw flags; bit 2 = reflections / overlays on */
#define GAME_BOARD_SCROLL_POS                  0x8057D5FCu   /* r13-0x4924: s16 the marker texture scroll last applied */
#define GAME_BOARD_SCROLL_RATE                 0x8057D600u   /* r13-0x4920: s32 marker scroll rate (lazy 2, guard byte +4) */
#define GAME_BOARD_BOB_RATE                    0x8057D608u   /* r13-0x4918: s32 marker bob rate (lazy 2, guard byte +4) */
#define GAME_BOARD_SEAT_COLOURS                0x8046CB20u   /* u32[4] the board tint per seat */
#define GAME_BOARD_PLAYER_TINTS                0x8046CB30u   /* f32[4][4] marker colour per player, then the shared tint at +0x40 */
#define GAME_MAGIC_U32_J                       0x80414988u   /* f64 a tenth unsigned int-to-float magic (RenderBoard) */
#define GAME_OBJ_ROOT_F                        0x8057CEE4u   /* r13-0x503C: the parent particle emitters move to from GAME_OBJ_ROOT_C (TParticleCtrl_Update) */
#define GAME_MAGIC_U32_K                       0x803E7D40u   /* f64 an eleventh unsigned int-to-float magic (TParticleCtrl_Update) */
#define GAME_PARTICLE_SPAWNERS                 0x804361F0u   /* the registered particle spawners by element mode, 8 bytes each (function at +4) */
#define PSO3_TLoadCtrl_IsActive                0x80019DECu
#define PSO3_Vec3_DistXZSq                     0x8009F360u
#define PSO3_ParticleElem_SpawnMode0           0x80037AF4u
#define PSO3_ParticleElem_SpawnMode1           0x80039308u
#define PSO3_ParticleElem_SpawnMode2           0x8003A818u
#define PSO3_TParticleCtrl_SetScaleXY          0x80035678u
#define PSO3_TParticleCtrl_MarkColorDirty      0x80035620u
#define PSO3_TParticleCtrl_SetAttractor        0x800355ECu
#define PSO3_TParticleCtrl_SetTargetPoint      0x800334BCu
#define PSO3_TParticleCtrl_CopyVelocityTo      0x800355C8u
#define PSO3_TParticleCtrl_EnableTrailPass     0x8003382Cu
#define GAME_HUD_SEAT                          0x8057C368u   /* r13-0x5BB8: s32 the seat whose battle player the HUD icon list follows (FLAGGED: presumably the local player) */
#define GAME_ICON_STEP_X                       0x8057B3F8u   /* r13-0x6B28: f32 the HUD icon row spacing */
#define GAME_ICON_BASE_X                       0x8057B3FCu   /* r13-0x6B24: f32 the HUD icon row start x */
#define GAME_ICON_Y                            0x8057B400u   /* r13-0x6B20: f32 the HUD icon row y */
#define GAME_ICON_COUNTER_RANGES               0x8047EE60u   /* s32[6] battle counter bounds for icons 1..5 (icon i: [i-1, i)) */
#define GAME_MAGIC_U32_L                       0x8041DD48u   /* f64 a twelfth unsigned int-to-float magic (TIconList_Update) */
#define GAME_MAGIC_S32_L                       0x8041DD50u   /* f64 a signed int-to-float magic (TIconList_Update) */
#define PSO3_Scene_IsCardBattle                0x8022D79Cu
#define PSO3_BattlePlayer_SetVisibility        0x801EA958u
#define PSO3_Battle_PlayerQueryIfPresent       0x801EB364u
#define PSO3_GameData_TestFlags10_ThunkJ       0x800C8938u
#define PSO3_BattlePlayer_CanSeePlayer         0x801EAADCu
#define PSO3_Battle_GetActiveParticipatingPlayer 0x801EA890u
#define PSO3_TCardRuler_SetVisibilityMask      0x801EAA28u
#define PSO3_Battle_GetPlayerTeam              0x801EF394u
#define PSO3_TIconList_FindIconSlot            0x802862BCu
#define PSO3_TIconList_AddIcon                 0x802861CCu
#define PSO3_TIconList_ReleaseIconSlot         0x8028619Cu
#define PSO3_Global_Get4fc4Bit0                0x80151544u
#define PSO3_Global_Get4fc4Bit1                0x80151518u
#define PSO3_Global_Get4fc4Bit0B               0x8015150Cu
#define PSO3_Battle_GetCounters                0x80218E70u
#define PSO3_TCAeFrm_GetRectPtr                0x802132E4u
#define PSO3_GetU32At5de4Indexed               0x8021AE48u
#define GAME_TARGET_SEAT                       0x8057B9F0u   /* r13-0x6530: s32 the seat the battle target selector points at (-1 none) */
#define GAME_TARGET_SELECTORS_OPEN             0x8057E488u   /* r13-0x3A98: s32 count of open target selectors (TCardAeFrmRenderer +0xDC) */
#define PSO3_CardDraw_RegisterSlotB            0x80224B8Cu
#define PSO3_Battle_IsPlayerParticipating      0x801EB3B0u
#define PSO3_AeAnim_SetMode                    0x8024F1E4u
#define GAME_TEXT_TINT                         0x8057B198u   /* r13-0x6D88: u32 RGBA a global tint modulating boxed layout text (LayoutElem_DrawTextBoxed) */
#define GAME_MAGIC_U32_M                       0x80419780u   /* f64 a thirteenth unsigned int-to-float magic (LayoutElem_DrawTextBoxed) */
#define GAME_MAGIC_S32_M                       0x80419788u   /* f64 a signed int-to-float magic (LayoutElem_DrawTextBoxed) */
#define PSO3_Object_Get12c                     0x80227904u
#define PSO3_ScissorScope_Ctor                 0x80221718u
#define PSO3_ScissorScope_Dtor                 0x802216B4u
#define PSO3_Font_MeasureWidth                 0x800A239Cu
#define PSO3_Font_DrawString                   0x800A2C18u
#define GAME_MAGIC_S32_N                       0x803E8128u   /* f64 a signed int-to-float magic (ParticleElem2_Update) */
#define GAME_MAGIC_U32_N                       0x803E8130u   /* f64 a fourteenth unsigned int-to-float magic (ParticleElem2_Update) */
#define PSO3_Vec3_MoveTowards                  0x8009F624u
#define PSO3_TExpireEffectC_CheckExpire        0x8003A8D8u
#define GAME_HUD_EASE_DELAY                    0x8057B2B8u   /* r13-0x6C68: s32 ticks a changed HUD card stat waits before its shown value eases */
#define GAME_HUD_SPRING_K                      0x8057B2C4u   /* r13-0x6C5C: f32 HUD entry bounce spring stiffness */
#define GAME_HUD_SPRING_DAMP                   0x8057B2C8u   /* r13-0x6C58: f32 HUD entry bounce spring damping (velocity factor) */
#define GAME_HUD_EDGE_SPAN                     0x8057B2CCu   /* r13-0x6C54: f32 HUD set-card row column step (x: also the edge-fade band half-width, x r2-0x3E48) */
#define GAME_HUD_EDGE_CENTRE                   0x8057B2D4u   /* r13-0x6C4C: f32 HUD set-card row centre x for the edge fade */
#define GAME_HUD_HIGHLIGHT_SCALE               0x8057DC1Cu   /* r13-0x4304: f32 HUD highlighted entry scale (set once from r2-0x3E18) */
#define GAME_HUD_HIGHLIGHT_INIT                0x8057DC20u   /* r13-0x4300: s8 guard of GAME_HUD_HIGHLIGHT_SCALE */
#define GAME_HUD_CARD_CLIPS                    0x8047DC00u   /* s32[] HUD main clip by card count (layouts 0/1) */
#define GAME_MAGIC_S32_O                       0x8041B478u   /* f64 a signed int-to-float magic (BattleHud_DrawSetCardEntry) */
#define PSO3_BattleHud_GetSlotCardIds          0x8026537Cu
#define PSO3_AiPlan_Reset                      0x80265454u
#define PSO3_CardHandle_GetRecord              0x801E97B0u
#define PSO3_TCFigure_Get6930                  0x80212988u
#define PSO3_AbilityCtx_GetEffectiveHP         0x802780A8u
#define PSO3_Object_Set74FromGlobalFloat       0x80265370u
#define PSO3_Object_CreateWithVec3WithAlloc    0x802D16B0u
#define PSO3_LayoutElem_SetDrawCallback_Thunk13 0x802F98C8u
#define PSO3_CardHandle_GetSlotOwner           0x801E9B7Cu
#define PSO3_Battle_GetParticipatingPlayerObj  0x80265FA0u
#define PSO3_LayoutElem_SetDrawCallback_Thunk3 0x802F9894u
#define PSO3_LayoutElem_SetDrawCallback_Thunk15 0x80224A78u
#define PSO3_LayoutElem_SetDrawCallback_Thunk  0x80224C28u
#define GAME_PARTICLE2_ANGLE_SCALE             0x803E8138u   /* f64 radians-to-Ninja-angle factor for streak particles (ParticleElem2_Render) */
#define GAME_PARTICLE2_ANGLES0                 0x803E8118u   /* u32[3] the initial angles handed to Vec3_ToAngles (ParticleElem2_Render) */
#define GAME_HUD_ROW_STEP_Y                    0x8057B2D0u   /* r13-0x6C50: f32 HUD set-card row line step (y) */
#define GAME_HUD_ROW_CENTRE_Y                  0x8057B2D8u   /* r13-0x6C48: f32 HUD set-card row centre y */
#define PSO3_TCAeLayBattle0_ReleaseAll         0x8026417Cu
#define PSO3_AiPlan_Reset_Thunk                0x802655DCu
#define PSO3_BattleHud_DrawSetCardEntry        0x802642C0u
#define GAME_DICE_CHARGE_LIMITS                0x804D7178u   /* s8 at +0 the high and +4 the low end of the dice charge span (TCAeLayDiceCharge_Update; FLAGGED: meaning inferred) */
#define GAME_DICE_VIEW_TEAM                    0x804D6F43u   /* s8 the team the dice charge gauge shows while the map folder +0x3120 is set (FLAGGED: meaning inferred) */
#define GAME_MAGIC_S32_P                       0x80420DC8u   /* f64 a signed int-to-float magic (TCAeLayDiceCharge_Update) */
#define PSO3_Battle_GetPlayerField195c         0x801EA430u
#define PSO3_Battle_GetPlayerField1964         0x801EA3FCu
#define PSO3_TCAeLayDiceCharge_UpdateGauge     0x802BCA4Cu
#define PSO3_AnimCtl_IsPlayingAndGetSub20      0x8021CADCu
#define PSO3_Object_Get66dc                    0x8021AB20u
#define PSO3_SE_PlayKeyed                      0x80130424u
#define GAME_PLAYER_TEX_SLOTS                  0x804810A8u   /* u32[] -> per player class (TCCPlayerTexCtrl +0x20): +4..+0xC the model texture indices for the portrait source (-1 none) */
#define PSO3_TCCPlayerTexCtrl_GetPortraitTexIdForClass 0x802C9BA4u
#define PSO3_TCCPlayerTexCtrl_GetFaceTexIdForClass 0x802C9B8Cu
#define PSO3_TCCPlayerTexCtrl_GetBodyTexIdForClass 0x802C9B74u
#define PSO3_TCCPlayerTexCtrl_GetModelForClass 0x802C9B48u
#define PSO3_TCCPlayerTexLoad_Ctor             0x802C8BF0u
#define PSO3_Object_GetSub2cIfMode2            0x802C8A24u
#define PSO3_State_CheckFlags                  0x8004D6FCu
#define PSO3_TBinModel_LoadByName              0x8001C990u
#define PSO3_Word0_TestBit10                   0x8001B67Cu
#define PSO3_Object_GetAt490                   0x801A5A74u
#define PSO3_Object_GetAt1b8                   0x801A5A4Cu
#define PSO3_Object_GetAt324                   0x801A5A64u
#define PSO3_TCCPlayerTexCtrl_IsPortraitTexReady 0x802C9A84u
#define PSO3_TCCPlayerTexCtrl_IsBodyTexReady   0x802C9A50u
#define PSO3_TCCPlayerTexCtrl_IsFaceTexReady   0x802C9A1Cu
#define PSO3_TCCPlayerTexCtrl_GetPortraitSource 0x802C9AB8u
#define GAME_RANGE_GLYPH_OFFSET                0x8057B188u   /* r13-0x6D98: f32[2] x / y offset of the range-grid cell glyphs over their backing (Board_DrawRangeOverlay) */
#define GAME_MAGIC_S32_Q                       0x80419708u   /* f64 a signed int-to-float magic (Board_DrawRangeOverlay) */
#define PSO3_Vec4i_Zero                        0x802212ECu
#define GAME_PARTICLE_ALT_VTABLE               0x80436AD0u   /* the vtable of the particle elements ParticleElem_SpawnRegisteredAlt builds */
#define PSO3_ParticleElem_BaseCtor             0x80033D88u
#define PSO3_Thunk_801960f0                    0x801B3D80u
#define PSO3_TFogCtrl_IsEntryAnimated          0x8004ED70u
#define PSO3_TFogCtrl_SwapEntries              0x8004EE54u
#define PSO3_TFogCtrl_ApplyAnimatedEntry       0x8004EB88u
#define GAME_BIGCARD_FLIP_IN_STEP              0x8057B174u   /* f32 the big card flip step towards page 0 (FLAGGED: meaning inferred) */
#define GAME_BIGCARD_FLIP_OUT_STEP             0x8057B170u   /* f32 the big card flip step towards a later page (FLAGGED: meaning inferred) */
#define PSO3_CardSlotState_Init                0x801DEAC0u
#define PSO3_CardSlotState_Copy                0x801EDB50u
#define GAME_TURN_SE_MODE                      0x804D6F40u   /* s16 picks the turn banner sound: 0x51476 at most 1, else 0x51449 (FLAGGED: meaning inferred) */
#define PSO3_Battle_AllPlayersHaveNoSCPos      0x8021C7F0u
#define PSO3_Rumble_QueueEvent13               0x8014DF08u
#define GAME_WINLOSE_ENTRIES                   0x80474A38u   /* u32[] -> win / lose banner entries by result + step (+0 sprite, +4 / +8 rank slots, +0xC badge, +0x10.. per player) */
#define GAME_WIN_BGM                           0x80419608u   /* char[] "q_win.adx" */
#define GAME_LOSE_BGM                          0x80419614u   /* char[] "q_lose.adx" */
#define PSO3_TCMapFolder_AreAllPlayersIdle_Thunk 0x801DF3CCu
#define PSO3_Battle_PlayerHasFlag4             0x801EA788u
#define PSO3_Window_ApplyPreset8045af18        0x8015536Cu
#define PSO3_BGM_PlayFile                      0x8013125Cu
#define PSO3_Rank_ComputeTierFromValue         0x80215E20u
#define PSO3_TCAeLayWinLose_GetEntryValue      0x80215DC8u
#define PSO3_Object_Get78Bit1                  0x801EB398u
#define PSO3_Battle_GetPlayerName              0x801E9724u
#define PSO3_LayoutElem_SetDrawCallback_Thunk6 0x80224DE8u
#define PSO3_TCAeLayWinLose_GetEntryPtr        0x80215D9Cu
#define PSO3_File_GetSize                      0x8004D4B4u
#define PSO3_SysAlloc2                         0x8002C6BCu
#define PSO3_ADXF_RegisterFile                 0x8004DAD4u
#define PSO3_AePackage_Parse                   0x8024FEE0u
#define PSO3_SysFreeIfNotNull                  0x8002C674u
#define PSO3_Card_GetSeatIndex                 0x801DD2DCu
#define PSO3_ActionList_GetActiveRecord        0x801E5F24u
#define PSO3_List_FindLastKind2                0x801E58CCu
#define PSO3_ActionList_GetActiveField194      0x801E5E20u
#define PSO3_StageComp_AnimModelB_GetBoardCell 0x801DCC3Cu
#define PSO3_StageComp_AnimModelB_GetSelectedCell 0x801DCCA0u
#define PSO3_sqrtf                             0x80015100u
#define PSO3_Render_CullBackOn                 0x8009EC04u
#define PSO3_Scene_GetCurrentId                0x802304C4u
#define PSO3_StageComp_AnimModelB_GetFadeScale 0x801DBB1Cu
#define PSO3_StageComp_AnimModelB_DrawWithReflection 0x801DB81Cu
#define PSO3_Figure_QueryFlagByIndex           0x801DD2E4u
#define PSO3_Obj_Get61A0                       0x80158288u
#define PSO3_Object_CallVf12AndGetSeatB        0x80219814u
#define PSO3_Global_Get164OrNull               0x802296B8u
#define PSO3_Ui2D_ShiftVertices                0x80149798u
#define PSO3_BattlePlayer_GetCardSlotRec       0x801EF5ECu
#define PSO3_Nj_DrawObjectEnvMap               0x80393ADCu
#define PSO3_TItem_DrawTreeWithModels          0x8005D164u
#define PSO3_TItem_DrawTreeWithModels_b        0x8005D1B4u
#define PSO3_TItem_DrawTreeNoModels            0x8005D204u
#define PSO3_TItem_EndConstMaterial            0x8005C8ACu
#define PSO3_TItem_EndNoFog                    0x8005C82Cu
#define PSO3_TItem_EndShadowDraw               0x8005C77Cu
#define PSO3_TItem_EndIndirectDraw             0x8005C6FCu
#define PSO3_TParticleCtrl_CopyRgbaViaThunk4   0x801D707Cu
#define PSO3_TParticleCtrl_CopyRgba_Thunk2     0x801D71DCu
#define PSO3_Bits32_Clear                      0x80019AACu
#define PSO3_Nj_SetTexListIfNotNull            0x80149E50u
#define PSO3_Struct60_Copy                     0x8022553Cu
#define PSO3_AeAnim_BuildElementXform          0x80250864u
#define PSO3_AeSprite_DrawQuad                 0x80251894u
#define PSO3_AeTimeline_DrawNode               0x80250564u
#define PSO3_AeAnim_FindHook                   0x802507F8u
#define GAME_FADE_TEXLIST                      0x8057DC34u   /* r13-0x42EC: u32 -> the texture list TFadeStateMachine_Render draws with (FLAGGED: owner unknown) */
#define GAME_FADE_MATERIAL                     0x8041B52Cu   /* f32[4] the constant material TFadeStateMachine_Render starts from (+0 replaced by the fade alpha) */
#define PSO3_Bits32_Test                       0x8001968Cu
#define PSO3_Flags_AndNot                      0x8001967Cu
#define PSO3_Stub_Return0_Thunk                0x800315F8u
#define PSO3_Gx_DisableIndirect                0x801B3D00u
#define PSO3_TItemEquip_GetPhotonColor         0x8007B068u
#define PSO3_TItem_BeginConstMaterial10        0x8005C96Cu
#define PSO3_Item_GetGlobal5B60                0x8007AFBCu
#define PSO3_TItem_BeginNoFog                  0x8005C86Cu
#define PSO3_Global_Inc5b60                    0x8007AFACu
#define PSO3_CardModTex_QueueSprite            0x80226C34u
#define PSO3_TCFrameItem_Render                0x80212D98u
#define PSO3_TCAeFrm_SetLoadingFrame           0x8021DA70u
#define PSO3_BattleUi_QueueFx12                0x80226B48u
#define PSO3_Nj_SetBlendAdd                    0x8009F51Cu
#define PSO3_Nj_SetBlendAddInv                 0x8009F550u
#define PSO3_Nj_SetColorARGB                   0x8038D954u
#define PSO3_QuadSprite_ResetLists             0x800FD9A4u
#define PSO3_QuadSprite_PushInstance           0x800FD970u
#define PSO3_Nj_DrawSpriteQuadProjected        0x8038D7B0u
#define PSO3_TCFigureCreatureBase_GetPosAndRot 0x802107ACu
#define PSO3_NjStateSave_Ctor                  0x8022199Cu
#define PSO3_Nj_DrawMotion                     0x8038AFF0u
#define PSO3_NjStateSave_Dtor                  0x80221934u
#define GAME_PARTICLE_AXES                     0x803E80C0u   /* f32[3][3] the three unit axes ParticleElem0_Render turns by the particle / camera yaws (copied to its frame) */
#define GAME_PARTICLE_ANGLES0                  0x803E80E4u   /* u32[3] the zero angles Vec3_ToAngles starts from in ParticleElem0_Render */
#define GAME_PARTICLE_ANGLE_SCALE              0x803E8100u   /* f64: radians to Ninja angle units (x atan2f), ParticleElem0_Render */
#define GAME_QUAD_BATCHES                      0x804A6188u   /* u32[] -> the quad-sprite batches by particle kind (+0x36 = the second set; FLAGGED: what selects it) */
#define GAME_SAVED_RENDER_MODE                 0x8057C678u   /* r13-0x58A8: u32, NJ_RENDER_MODE saved around a particle model draw */
#define PSO3_Nj_ProjectToScreen                0x803873A0u
#define PSO3_atan2f                            0x8001594Cu
#define PSO3_Nj_Vec3_Dot                       0x80387044u
#define PSO3_Vec3_ToAngles                     0x8009F874u
#define PSO3_Nj_SinCosA                        0x8002C304u
#define GAME_PARTICLE0_VTABLE                  0x80436AB8u   /* the first-kind particle element's vtable (ParticleElem0_Ctor) */
#define GAME_ANIM_SCRIPT_MGR                   0x8057CB8Cu   /* r13-0x5394: u32 -> the anim-script manager (records +0x10, s16 count +8) */
#define GAME_ANIM_SCRIPT_MGR_ON                0x8057CBC4u   /* r13-0x535C: u32 gate - the anim scripts only run while set */
#define PSO3_Pair_CallBoth                     0x80149638u
#define PSO3_AnimScript_FindFrames             0x8011E3E0u
#define PSO3_Object_GetIndirect                0x8011B90Cu
#define PSO3_GetPtrOrDoubleDeref               0x8011B92Cu
#define PSO3_Mesh_OffsetUVArrays_Thunk         0x801B37B8u
#define PSO3_Shadow_SetupProjection            0x800317B8u
#define PSO3_Gfx_SetupShadowTev                0x800316FCu
#define PSO3_TBillboardSprite_IsTexFlagBit0    0x80033808u
#define PSO3_TBillboardSprite_SetupMaterialColor 0x80033BE4u
#define PSO3_Nj_SetModel                       0x8009EDC8u
#define PSO3_Nj_DrawObject                     0x80389B50u
#define PSO3_Call38af88With804a07d8            0x8009ED9Cu
#define PSO3_TBillboardSprite_DrawBillboardIndirect 0x80033A14u
#define GAME_FONT_CACHE                        0x8057C6FCu   /* r13-0x5824: u32 -> the glyph cache (10-byte entries; +0xA00 the overflow, +0xB36 the blank entry) */
#define GAME_FONT_GEN                          0x8057C700u   /* r13-0x5820: u8, the glyph cache generation (entries of older generations are re-used) */
#define PSO3_Text_BuildCharWidthTable          0x800A283Cu
#define PSO3_FontCache_CheckGeneration         0x800A2924u
#define PSO3_FontCache_TestGeneration          0x800A2988u
#define GAME_CARD_TEX_TABLE                    0x80477620u   /* u32[10] -> per sprite kind 1-9 the card-texture sprite record (Struct20_CopyWordFloats source) */
#define GAME_DEFAULT_SPRITE_TEX                0x80477414u   /* u32 -> the texture BattleRes_GetSpriteUV returns for other kinds */
#define PSO3_Struct20_CopyWordFloats           0x8022790Cu
#define PSO3_BattleRes_GetLazy                 0x802255C4u
#define PSO3_fabsf                             0x80013FE8u
#define PSO3_CardModTex_GetTexture             0x802272B0u
#define GAME_STAGE_COMP                        0x8057E270u   /* r13-0x3CB0: u32 -> the stage component (+0x430 its prop table, 16 bytes each, +8 the object) */
#define GAME_SEPROP_GLOW_NODE                  0x8042AB70u   /* s32[] per stage prop: the node index drawn as its glow (FLAGGED: table length unknown) */
#define GAME_TEXT_COLOURS                      0x803EB3F8u   /* u32[10] RGBA: the TAB C 0-9 text colours */
#define GAME_CHAR_WIDTH_CLASS                  0x80446EE8u   /* u32[0xBF]: the width class (low byte) of characters 0x21-0xDF */
#define PSO3_TNECFontEORFunction_GetPartyNameColor 0x800A2308u
#define GAME_MAGIC_S32                         0x803F3078u   /* f64 0x4330000080000000: the signed int-to-float magic (TTypewriterText_DrawTypewriterText) */
#define PSO3_Font_DrawText                     0x8015961Cu
#define PSO3_UI_SetPending4F98                 0x801599CCu
#define PSO3_Font_DrawClippedGlyphSprite       0x80159440u
#define PSO3_Table4_GetPtr74d0                 0x802270A0u
#define GAME_SPRITE_VIEW                       0x8057DA98u   /* r13-0x4488: u32 -> the card sprite view / queue (+0x120 entries, +0x124 pointers, +0x128 count, +0x134.. mapping) */
#define GAME_ITEM_MATRIX_OUT                   0x8057C3DCu   /* r13-0x5B44: u32 -> where TItem_DrawNodeTree captures node matrices (advances 0x30), or 0 */
#define GAME_ITEM_NODE_HOOK                    0x8057C3D4u   /* r13-0x5B4C: u32 -> the per-node hook of TItem_DrawNodeTree (node), or 0 */
#define GAME_ITEM_MODEL_HOOK                   0x8057C3D0u   /* r13-0x5B50: u32 -> the model draw hook of TItem_DrawNodeTree (model), or 0 */
#define PSO3_TItem_DrawNodeTree                0x8005CFA0u
#define PSO3_TCardReadyFrame_DrawSpriteIcon    0x80212C34u
#define PSO3_Global_Get5cd0                    0x800320C8u
#define PSO3_Scene_GetCurrent                  0x8000E9C8u
#define PSO3_TObjPlayer_GetBySlot              0x800D7910u
#define PSO3_TObjPlayer_IsCFCNull              0x80032164u
#define PSO3_TCAeFrm_Render                    0x8021DEB0u
#define GAME_AE_LOADING_FRAME                  0x8057DA80u   /* r13-0x44A0: u32, the Ae frame set by TCAeFrm_SetLoadingFrame */
#define PSO3_BattleRes_GetLayerElement3C       0x80224654u
#define PSO3_LayoutElem_Clear                  0x8024EEE4u
#define PSO3_LayoutElem_SetText                0x8024F038u
#define PSO3_TCAeFrm_HasOwner                  0x802132ECu
#define GAME_AE_FRAME_STEP                     0x8057B274u   /* r13-0x6CAC: f32, the Ae animation frame step per game frame */
#define GAME_CARD_TEX_GROUP_BASE               0x804773D8u   /* u32[9] the first card texture index of each texture group */
#define GAME_MAGIC_S32_B                       0x80414980u   /* f64 0x4330000080000000: a second copy of the signed int-to-float magic */
#define PSO3_CardObjFlags_Set20                0x8024F244u
#define PSO3_Object_Set4Bit6                   0x8024F198u
#define PSO3_TCFigureCreatureBase_GetU32_164Slot53 0x8020DD18u
#define PSO3_BattleRules_GetByte5C             0x802294B4u
#define GAME_CAMERA_FORWARD0                   0x80419800u   /* f32[3] the camera forward axis before its rotation (Camera_ProjectAndTestFront) */
#define PSO3_Nj_CalcVector                     0x80387438u
#define PSO3_Camera_ProjectAndTestFront        0x8022841Cu
#define GAME_SHADOW_FOV_SCALE                  0x803E7C98u   /* f64 (0x3F768000_00000000) x the shadow field of view, Shadow_BuildLightMatrixFromCamera */
#define GAME_SHADOW_RAD_TO_ANGLE               0x803E7CA0u   /* f64 10430.378 = 65536 / 2 pi: radians to Ninja angle units */
#define GAME_MAGIC_S32_C                       0x803E7CA8u   /* f64 0x4330000080000000: a third copy of the signed int-to-float magic */
#define PSO3_Nj_SetReserved77                  0x8038AF98u
#define PSO3_Nj_SetReserved78                  0x8038AFACu
#define PSO3_Nj_LoadPosMtx                     0x80390F84u
#define PSO3_Nj_LoadTexMtx                     0x80390FBCu
#define PSO3_MTXLightPerspective               0x8031F44Cu
#define PSO3_Float_Ceil                        0x80031C08u
#define PSO3_Global_Test5d9e                   0x8001E1BCu
#define PSO3_Camera_GetViewOffsetNorm          0x8003134Cu
#define PSO3_Camera_FovToShadowScale           0x80031B20u
#define PSO3_DCFlushRangeNoSync                0x80318FE4u
#define PSO3_CardDraw_DrawCardAtCalculatedPoint 0x802251F8u
#define PSO3_CardDraw_DrawCardWithGlyph        0x802242BCu
#define PSO3_Mesh_OffsetUVArrays               0x801B37F8u
#define PSO3_LayoutElem_SetDrawCallback        0x8024EF14u
#define GAME_INDTEX_SCALES                     0x8041186Cu   /* u32[5] the indirect texture coordinate scales by mode (Gx_SetupIndirectTexture) */
#define GAME_INDTEX_WARP_EXP                   0x8057D144u   /* r13-0x4DDC: s32 the indirect warp matrix exponent (-2; guard byte +4; +8 a second word, guard +0xC) */
#define GAME_INDTEX_WARP_SCALE                 0x8057D154u   /* r13-0x4DCC: f32 the indirect warp matrix scale (guard byte +4) */
#define GAME_CARD_LOADER_IDS                   0x8057DA94u   /* r13-0x448C: u32 -> s32[0x50] the card texture loader slot ids */
#define GAME_CARD_LOADER_BUFS                  0x8057DA90u   /* r13-0x4490: u32 -> u32[0x50] the card texture loader slot buffers */
#define PSO3_GXSetIndTexOrder                  0x8033724Cu
#define PSO3_Obj_GetSub20                      0x801DEA0Cu
#define PSO3_AnimCtl_IsPlaying                 0x8021767Cu
#define PSO3_TObject_CallVf12                  0x801DD254u
#define PSO3_Nj_Vec3_LengthSq                  0x80387384u
#define PSO3_UIObject_MarkForDelete            0x80017B74u
#define PSO3_Table_GetSlot5dc4                 0x8021C8D8u
#define GAME_CARD_TEX_MARKS                    0x8057DA8Cu   /* r13-0x4494: u32 -> u8[] the card texture use marks (bit 1 = used) */
#define GAME_TEVB_OP_SEL                       0x8057DA14u   /* r13-0x450C: s32 the TEV stage-2 op selector (1; guard byte +4) */
#define GAME_TEVB_OPS                          0x804742F4u   /* u32[] the TEV stage-2 ops by selector (Gx_SetupTevStagesB) */
#define GAME_TEVB_COLOUR                       0x8057B148u   /* r13-0x6DD8: GXColor TEV register 3 for stage B */
#define PSO3_LayoutElem_DrawDigits             0x8021E520u
#define PSO3_TCardModTex_GetTexIndexForGroup   0x8022763Cu
#define PSO3_TCardModTex_FindLoaderSlot        0x8022766Cu
#define PSO3_TCardModTex_GetLoadedTexList      0x80227EE0u
#define PSO3_TCardModTex_ResolveTexIndex       0x80227380u
#define PSO3_Object_GetHalf26                  0x80227950u
#define PSO3_Shadow_IsEnabled                  0x800320E8u
#define PSO3_Gx_SetTexCoordGen_Thunk3          0x80212A08u
#define GAME_MAGIC_U32                         0x803EAF30u   /* f64 the unsigned int-to-float magic (0x4330 high word; TObjEnemyBase_UnpackLightColors) */
#define GAME_SJIS_GLYPH_TABLES                 0x80477258u   /* the card font Shift-JIS glyph tables (ASCII +0xA64, hiragana +0xD64, katakana +0xEEC; CardFont_SjisToGlyph) */
#define GAME_CARD_KIND_COLOURS                 0x80477648u   /* u32[7] the card-kind modulation colours, kinds 1-6 (Color_Modulate_Thunk) */
#define PSO3_LayoutElem_DrawGlyphNumber        0x8022207Cu
#define PSO3_CardDraw_DrawCardSpriteSimple2    0x80224F30u
#define PSO3_CardDraw_DrawCardSpriteSimple3    0x80225094u
#define PSO3_Nj_SetTexNum                      0x8009EE8Cu
#define PSO3_Nj_ResetTexNum                    0x8009EE54u
#define GAME_AE_LAYOUT                         0x8057DA80u   /* r13-0x44A0: u32 -> the shared Ae-frame layout (Global_Get44a0) */
#define GAME_AE_FADE_IN_STEP                   0x8057B178u   /* r13-0x6DA8: f32 the Ae-frame highlight (+0xC8) rise per step (FLAGGED: role inferred) */
#define GAME_AE_FADE_OUT_STEP                  0x8057B17Cu   /* r13-0x6DA4: f32 its fall per step */
#define GAME_MAGIC_U32_B                       0x804196F8u   /* f64 a second unsigned int-to-float magic (TCAeFrm_Update) */
#define PSO3_TCFrameItem_Update                0x80212A7Cu
#define PSO3_TCAeFrm_IsTransformDirty          0x8021DF34u
#define PSO3_TAeLayer_DrawTransformed          0x8024ED4Cu
#define PSO3_Object_GetFloat20                 0x8024F2D8u
#define PSO3_Object_ProcessM                   0x80214604u
#define PSO3_Global_Get44a0                    0x8021DA78u
#define PSO3_CardObj_SetXY18                   0x8024F2E0u
#define PSO3_CardObj_SetScale28                0x8024F2CCu
#define PSO3_LayoutElem_SetTextByIndex         0x8024EFF0u
#define PSO3_CardDraw_DrawCardFromAeFrame      0x8021D634u
#define PSO3_Ae_SetF20                         0x8024F264u
#define PSO3_AeObj_UpdateParticleCtrl34        0x8024F2A0u
#define PSO3_GXSetTevIndWarp                   0x803373D0u
#define PSO3_GXSetIndTexMtx                    0x80336F70u
#define PSO3_Nj_DrawModel                      0x80389BF0u
#define PSO3_Struct3c_CopyU16Floats            0x8024FBD8u
#define PSO3_TItem_BeginShadowDraw             0x8005C7D0u
#define PSO3_TItem_Call318a4                   0x8005C6D8u
#define PSO3_Gx_SetZModeAndCompLoc             0x8009EECCu
#define PSO3_Ui_DrawAdditiveGlow2D             0x800334F8u
#define PSO3_TBillboardSprite_DrawBillboard    0x8003385Cu
#define NJ_FN_TEX_CURRENT_LIST                 0x80388E30u   /* Nj_Tex_CurrentList (port): () -> the current texture list */
#define PSO3_Object_ProcessSub84               0x8024ED28u
#define PSO3_TCAeFrm_Get8                      0x8024ED20u
#define NJ_FN_ENVMAP_NODE_CB                   0x803938F4u   /* its node callback (named CHNK_MemoryAssert - FLAGGED, looks wrong) */
#define PSO3_Nj_Vec3_Add                       0x80386F6Cu
#define PSO3_Nj_Vec3_Sub                       0x803879F4u
#define NJ_MOTION_ALT_INTERP                   0x8057EE08u   /* r13-0x3118: u32, the alternative rotation interpolation */
#define PSO3_GXGetProjectionv                  0x803386D0u
#define PSO3_GXGetViewportv                    0x803389E4u
#define PSO3_GXProject                         0x803383E8u
#define PSO3_Nj_DrawMotionNode                 0x8038B060u
#define NJ_FN_MOTION_SETUP                     0x80385FE0u   /* unnamed: (motion) - DrawMotion's set-up */
#define NJ_FN_MOTION_NODE                      0x8038611Cu   /* unnamed: (node) - the motion's transform for one node */
#define NJ_MOTION_NODE_HOOK                    0x8057ED10u   /* r13-0x3210: fn(node), or 0 */
#define NJ_DRAW_CONTEXT                        0x8057BCB0u   /* r13-0x6270: u32 -> a draw context, +0xC = its model callback */
#define NJ_FN_ENVMAP_MOTION_WALK               0x80393FFCu   /* unnamed: (object, motion, f1 frame, callback) */
#define PSO3_GXSetColorUpdate                  0x803380ACu
#define PSO3_GXCopyDisp                        0x80335610u
#define PSO3_GXDrawDone                        0x8033445Cu   /* a host hook in host.c: returns at once */
#define PSO3_memcpy                            0x80344114u
#define NJ_XFB                                 0x8057ED38u   /* r13-0x31E8: u32 -> the external frame buffer */
#define NJ_PRINT_SIZE                          0x8057ECD8u   /* r13-0x3248: f32, the debug print size */
#define NJ_PRINT_COLOUR                        0x8057ECDCu   /* r13-0x3244: u32, the debug print colour */
#define PSO3_Nj_Vec3_Distance                  0x803906A8u
#define GAME_FADE_LEVEL_MAX                    0x8057B2F0u   /* r13-0x6C30: f32 the fade state machine level ceiling (TFadeStateMachine_Update) */
#define GAME_FADE_LEVEL_MIN                    0x8057B2F4u   /* r13-0x6C2C: f32 its floor */
#define GAME_MAGIC_S32_D                       0x8041B540u   /* f64 a fourth signed int-to-float magic (TFadeStateMachine_Update) */
#define GAME_MAGIC_U32_C                       0x8041B548u   /* f64 a third unsigned int-to-float magic (TFadeStateMachine_Update) */
#define GAME_OVERLAY_FIG                       0x8057D9F4u   /* r13-0x452C: u32 -> the card figure the overlay is drawn for */
#define GAME_OVERLAY_SCALED                    0x8057D9F0u   /* r13-0x4530: u32 1 while the overlay pushed a scaled matrix */
#define GAME_OVERLAY_SLOT                      0x8057B138u   /* r13-0x6DE8: s16 the overlay battle slot (-1 = none) */
#define GAME_OVERLAY_SCALE                     0x8057DA1Cu   /* r13-0x4504: f32 the overlay uniform scale (guard byte +4) */
#define GAME_OVERLAY_TEX                       0x8057DA24u   /* r13-0x44FC: s32 the overlay texture number (0; guard byte +4) */
#define GAME_OVERLAY_TEXLIST                   0x80477264u   /* the overlay texture list (swapped into NJ_TEXLIST_PTR +0x20) */
#define PSO3_TCFigureCreatureBase_GetSlotCardSubD8 0x8020C8B8u
#define PSO3_TCFigureCreatureBase_GetBattleSlotEntry 0x802109C8u
#define PSO3_CardSlot_GetSubD8                 0x80144FA0u
#define PSO3_Object_GetByte137                 0x80212960u
#define PSO3_Table_CountThresholds             0x80212450u
#define PSO3_TableC34_LookupPair               0x801E9A58u
#define PSO3_TParticleCtrl_CopyRgba_Thunk      0x8022185Cu
#define PSO3_Gx_SetupTevStagesB                0x802118F0u
#define PSO3_Gx_SetTexCoordGenViaThunk3A       0x8021199Cu
#define PSO3_Shadow_BuildLightMatrixFromCamera 0x800318A4u
#define PSO3_Gx_SetupTevStagesA                0x802119CCu
#define PSO3_Gx_SetTexCoordGenViaThunk3B       0x80211A78u
#define PSO3_EffSlot_Dispatch_Thunk            0x801B3D48u
#define PSO3_Nj_EnvMapSetStages                0x80392A10u
#define PSO3_Nj_EnvMapSetTexGens               0x80392A1Cu
#define PSO3_Nj_EnvMapSetStripHook             0x803931A4u
#define PSO3_Nj_SetArrayHook                   0x8038AA98u
#define PSO3_CardFigure_ComputeOverlayTransform 0x80211FE0u
#define PSO3_CardFigure_ComputeOverlayTransformAlt 0x80211B44u
#define PSO3_CardFigure_DrawOverlayCallback    0x80211C78u
#define GAME_OVERLAY_TRAIL_BASE                0x80419218u   /* f32[3] the overlay trail point base (its z lerped by the figure rise) */
#define GAME_OVERLAY_TRAIL_MTX                 0x8057D9E8u   /* r13-0x4538: u32 -> the matrix the overlay trail points are taken through */
#define GAME_OVERLAY_VIEW_MTX                  0x8057D9E4u   /* r13-0x453C: u32 -> the matrix inverted for the overlay marker draw */
#define PSO3_Object_GetByte136                 0x80212958u
#define PSO3_CardFigure_DrawRotatedMarker      0x8020BFD0u
#define PSO3_Nj_SetupConstantMaterialWith3D    0x802217F0u
#define GAME_MAGIC_S32_E                       0x803E80F0u   /* f64 a fifth signed int-to-float magic (ParticleElem0_Update) */
#define GAME_MAGIC_U32_D                       0x803E80F8u   /* f64 a fourth unsigned int-to-float magic (ParticleElem0_Update) */
#define PSO3_Vec3_ApproachFraction             0x80022774u
#define PSO3_rand                              0x80346500u
#define PSO3_FieldObj_FindById                 0x800B0D30u
#define PSO3_Vec3_PullTowardCamera             0x80141500u
#define PSO3_TExpireEffectA_CheckExpire        0x80037BBCu
#define GAME_ENVMAP_BIN                        0x8057DEE8u   /* r13-0x4038: u32 -> the env-map model bin (TEnvMapModelRenderer_Render, entry 4) */
#define GAME_ENVMAP_SCALE                      0x8057DF0Cu   /* r13-0x4014: f32 the env-map model scale (guard byte +4) */
#define GAME_SPECIALCAM_OBJ                    0x804AA294u   /* an object whose +0x1C bit 0x20 enables the special-camera area draw path (FLAGGED: identity unknown) */
#define PSO3_Obj_Get1C                         0x8001E930u
#define PSO3_TestFlagsAt30                     0x8000EFECu
#define PSO3_TItemEquip_CallWithSlot           0x8007B970u
#define PSO3_TItemWeapon_UpdateTrailEffect     0x800794B8u
#define PSO3_TItemEquip_DrawModel              0x8007B67Cu
#define PSO3_TItem_Get_D8                      0x8003BD0Cu
#define PSO3_TableB0_EnsureInitAndSet          0x801D6FF0u
#define PSO3_TItemEffectWeapon_DrawTrail       0x801D6904u
#define PSO3_TItemDualTrail_DrawWithTrails     0x8007A8BCu
#define PSO3_BinModel_GetEntry                 0x8001B6B0u
#define PSO3_BinModel_GetEntryAux0C            0x8001B69Cu
#define PSO3_ParticleCtrl_CopyRgba_Thunk2      0x80227048u
#define PSO3_Scene_IsSpecialCameraArea         0x80191C70u
#define PSO3_TObjEnemyBase_ApplyObjectLighting 0x8008EDA0u
#define PSO3_TParticleCtrl_CopyRgba_Thunk3     0x800DCC1Cu
#define PSO3_TObjPlayer_SetTransparencyMaterial 0x800D16B0u
#define PSO3_TObjMotion_DrawWithCallback       0x800A0608u
#define PSO3_Nj_ApplyMaterialState             0x800DCBD8u
#define PSO3_TObjPlayer_DrawAttachedParts      0x800D818Cu
#define PSO3_Light_ApplySceneLight             0x8008ECB8u
#define PSO3_TObjPlayer_DrawMotionWithCallback 0x800A03F0u
#define PSO3_TObjPlayer_DrawExtra_Nop          0x800D8188u
#define PSO3_SpecialCam_SetupScissorForLocalPlayer 0x80191E20u
#define PSO3_Nj_TranslateV                     0x80387300u
#define PSO3_TCFigureHumor_DrawBody            0x801F4C88u
#define PSO3_TCFigurePlayer_DrawModel          0x801F4D74u
#define PSO3_SpecialCam_EndDraw                0x80191F7Cu
#define PSO3_TObjPlayer_IsSubScene0F           0x800CBFECu
#define PSO3_TCAeLayBattle0_UpdateLayers       0x80264110u
#define PSO3_TExpireEffectB_CheckExpire        0x800393D8u
#define GAME_MAGIC_S32_F                       0x803E8108u   /* f64 a sixth signed int-to-float magic (ParticleElem1_Update) */
#define GAME_MAGIC_U32_E                       0x803E8110u   /* f64 a fifth unsigned int-to-float magic (ParticleElem1_Update) */
#define PSO3_SysHeap_Alloc                     0x8038CF94u   /* through NJ_SYS_HEAP +0 */
#define PSO3_SysHeap_Free                      0x8038CFECu   /* through NJ_SYS_HEAP +4 */
#define PSO3_Nj_ReleaseTexture                 0x803887F4u
#define PSO3_nuReLoadTexture                   0x80391150u
#define PSO3_Njtl_BuildTextureTable            0x8038C524u
#define PSO3_CHNK_MemoryAssert                 0x803938F4u   /* the env-map node callback (= NJ_FN_ENVMAP_NODE_CB) */
#define PSO3_OSPanic                           0x80319D9Cu
#define PSO3_OSReport                          0x80319D1Cu
#define PSO3_strlen                            0x80347A18u
#define NJ_SYS_HEAP                            0x8057EDA8u   /* r13-0x3178: u32 -> the system heap interface {alloc, free} */
#define NJ_CHUNK_CURSOR                        0x8057EDA0u   /* r13-0x3180: u32, the chunk stream position (unnamed 0x8038C488 takes and advances it) */
#define NJ_TEX_ERROR_INDEX                     0x8053D320u   /* u32, the index of the texture whose release failed */
#define NJ_FN_RELEASE_TEX                      0x80389578u   /* unnamed: (handle) -> < 0 on failure */
#define NJ_FN_RELOAD_TEX                       0x803894FCu   /* unnamed: (n, data, size) - texture n of the current list reloaded */
#define NJ_STR_GJLIGHT_FILE                    0x80494834u   /* the OSPanic file name of gjLight_CheckId */
#define NJ_STR_GJLIGHT_ID                      0x80494840u   /* its message */
#define NJ_STR_RELOAD_FILE                     0x804948D0u   /* the OSPanic file name of nuReLoadTexture */
#define NJ_STR_RELOAD_MSG                      0x8057BD08u   /* r13-0x6218: its message */
#define NJ_STR_CHNK_MEM                        0x804948E8u   /* the "CHNK MEM..." OSReport string */
#define NJ_ENVMAP_SKIP                         0x8057EDF8u   /* r13-0x3128: u32, bit 4 = the env-map node callback does nothing */
#define NJ_ENVMAP_E0                           0x8057EDE0u   /* r13-0x3140: u32, zeroed per env-map node */
#define NJ_ENVMAP_CACHE_MODE                   0x8057EDE4u   /* r13-0x313C: u32, 1 build / 2 fill / 4 use the env-map vertex cache */
#define NJ_ENVMAP_CACHE                        0x8057EDE8u   /* r13-0x3138: u32 -> {ptr, size}[], the index at +0x100 */
#define NJ_ENVMAP_BUFFER                       0x8057EE00u   /* r13-0x3120: u32 -> the env-map vertex buffer */
#define NJ_FN_ENVMAP_VERTICES                  0x80393650u   /* unnamed: (vertex data, buffer) -> a count of 32-byte vertices made in the buffer */
#define NJ_FN_ENVMAP_POLYGONS                  0x803931ACu   /* unnamed: (polygon data, buffer) - the env-map draw of a chunk model's polygons */
#define PSO3_Gvr_UploadToGX                    0x8038C7E0u   /* in fact: a GVM archive in memory loaded into a texture list */
#define PSO3_GVR_LoadFile                      0x8038BEE0u
#define PSO3_DVDOpen                           0x80320B18u
#define PSO3_DVDClose                          0x80320BE0u
#define PSO3_DVDReadPrio                       0x80320F78u
#define NJ_CHUNK_BASE                          0x8057EDA4u   /* r13-0x317C: u32, the chunk stream base (seeks from 0 are relative to it) */
#define NJ_GVR_HEADER_BUF                      0x8053D720u   /* the 32-byte buffer GVR_LoadFile reads a file header into */
#define NJ_TEX_SLOTS                           0x8057ED68u   /* r13-0x31B8: u32 -> the texture slots, 0x18 bytes each (+0xC -> the image: +0x20 its memory) */
#define NJ_STR_GVR_EXT                         0x8057BCF0u   /* r13-0x6230: ".GVR" */
#define NJ_FN_CHUNK_TO_GVRT                    0x8038C6A8u   /* unnamed: the chunk stream moved to the next GVRT chunk (other chunks skipped) */
#define NJ_FN_TEX_RESOLVE                      0x803884C0u   /* unnamed: (list, n, &index, &attr) -> 1 = shares the previous entry's image, -1 error, 0 = to load */
#define NJ_FN_TEX_SLOT_MAKE                    0x80389328u   /* unnamed: (list, n, index, attr, gvr header, &slot) -> 0 made, -1 error, else nothing to load (FLAGGED: inferred from the callers) */
#define NJ_FN_TEX_UPLOAD                       0x8038927Cu   /* unnamed: (slot, image) -> -1 on failure */
#define NJ_FN_TEX_SLOT_FREE                    0x803892FCu   /* unnamed: (slot) */
#define NJ_FN_TEX_UPLOAD_WAIT                  0x8038848Cu   /* unnamed: () -> 1 when done (0x80389924 returns 0: always done) */
#define NJ_FN_TEX_FILE_NAME                    0x803886C0u   /* unnamed: (out, name, extension) */
#define NJ_FN_GVR_PARSE_HEADER                 0x80388320u   /* unnamed: (&header out, &attr, file header) -> the image data in it, or 0 */
#define PSO3_Nj_ParseChunk                     0x8038CA84u
#define PSO3_DCFlushRange                      0x80318F84u
#define PSO3_Nj_DrawIndexedStrips              0x80393B1Cu
#define NJ_FN_ENVMAP_MAT                       0x80392DE4u   /* unnamed: (strip flags, textured) - the env-map material state */
#define NJ_FN_ENVMAP_TEV_A                     0x80392C64u   /* unnamed: the env-map TEV setup with the texture coordinate */
#define NJ_FN_ENVMAP_TEV_B                     0x80392C18u   /* unnamed: the env-map TEV setup without it */
#define NJ_FN_ENVMAP_STRIPS                    0x8039292Cu   /* unnamed: (strips, vertices, flags) - position + normal */
#define NJ_FN_ENVMAP_STRIPS_SKIP               0x80393C00u   /* unnamed: (strips, vertices, flags) - position + normal at +0x40, with the skip test */
#define NJ_FN_ENVMAP_STRIPS_UV                 0x80392794u   /* unnamed: (strips, vertices, flags, uv_hi) - position + normal + UV */
#define NJ_FN_ENVMAP_STRIPS_COLOUR_UV          0x803948BCu   /* unnamed: (strips, vertices, flags, uv_hi) - position + colour + UV */
#define NJ_FN_ENVMAP_CMD_A                     0x80392B74u   /* unnamed: (cmd) - polygon-list command types 1 and 0x10-0x3F */
#define NJ_FN_ENVMAP_CMD_B                     0x80392B8Cu   /* unnamed: (cmd, s16) - polygon-list command types 8-0x0F */
#define NJ_FN_ENVMAP_CMD_DATA                  0x80392A28u   /* unnamed: (cmd, data) - the data of types 0x10-0x3F */
#define NJ_FN_ENVMAP_FLAGS                     0x80392CE4u   /* unnamed: (strip flags) - run when the flags bit 0 changes */
#define NJ_ENVMAP_CACHED_LISTS                 0x8053D518u   /* u32[]: polygon-list positions cached by command type 4 */
#define NJ_ENVMAP_CACHE_DEPTH                  0x8057ED98u   /* r13-0x3188: u32, + 1 per type 4, - 1 per type 5 */
#define NJ_ENVMAP_STRIP_HOOK                   0x8057EDECu   /* r13-0x3134: fn(type, &strips, &vertices, &flags) for strip types 0x41/0x42, or 0 */
#define NJ_ENVMAP_BLEND                        0x8057EDF4u   /* r13-0x312C: u32, the env-map blend factors (cmd & 0x3F00) */
#define NJ_ENVMAP_TEXTURE                      0x8057EDF0u   /* r13-0x3130: u32, the env-map texture number */
#define NJ_ENVMAP_STAGES                       0x8057EDD8u   /* r13-0x3148: u8, extra TEV stages - 1 with render mode 0x80000 (FLAGGED) */
#define NJ_ENVMAP_TEXGENS                      0x8057EDD9u   /* r13-0x3147: u8, the same for texture coordinates (FLAGGED) */
#define NJ_FOG_MAT_COLOUR                      0x8057BD18u   /* r13-0x6208: GXColor, the env-map material colour with fog flag 2 (FLAGGED) */
#define NJ_FN_2D_LOAD_TEXTURE                  0x803914B4u   /* unnamed: the current texture (list context +8) set up and loaded as GX texture 0 */
#define NJ_TEXOBJ_2D                           0x8053DA70u   /* GXTexObj, the one the 2D strip texture is loaded through */
#define PSO3_GXSetLineWidth                    0x80334A6Cu
#define PSO3_Nj_SetTexList                     0x80388E20u
#define PSO3_Nj_SetTextureNum                  0x80388E3Cu
#define PSO3_Gfx_DrawLineStrip2D               0x800FBD6Cu
#define PSO3_Vec2_Copy                         0x8002AE98u
#define PSO3_Struct_CopyWord                   0x800FC1F4u
#define PSO3_Gx_ResetFullScreenView            0x8001E7A8u
#define PSO3_Nj_SetBlendSrcAlpha               0x8009F584u
#define PSO3_Nj_SetAlphaBlendDefault           0x8009F5B8u
#define PSO3_Fog_Disable                       0x800FB938u
#define PSO3_Fog_Enable                        0x800FB95Cu
#define PSO3_Gx_ApplyScreenShift               0x8001E674u
#define GFX_LINE_WIDTH                         0x8057A4C8u   /* r13-0x7A58: u32, the 3D line width (reset to 12 after each Gfx_DrawLines3D) */
#define SCREEN_FLASH_VERTS                     0x80469D40u   /* the screen flash vertices: 4 at +0 (16 bytes), 4 at +0x40 and 4 at +0xA0 (24 bytes) */
#define SCREEN_FLASH_FLAGS                     0x8057D3F0u   /* r13-0x4B30: u32, bit 4 = use texture 1 */
#define SCREEN_FLASH_TEXLIST                   0x8057D3F4u   /* r13-0x4B2C: u32 -> the flash texture list, or 0 */
#define SCREEN_FLASH_TEXLIST2                  0x8057CF50u   /* r13-0x4FD0: u32 -> the second texture list */
#define NJ_FN_LOAD_CURRENT_POS_MTX             0x803913F8u   /* unnamed: the current matrix as GX position matrix 0 */
#define NJ_FN_SET_TEXTURE_BY_ID                0x80389408u   /* unnamed: (id) the texture slot of id made current */
#define NJ_FN_TEX_SLOT_FIND                    0x80388BE4u   /* unnamed: (id) -> the texture slot index, or < 0 */
#define NJ_FN_2D_STRIP_TEXTURED                0x80391A78u   /* unnamed: (vertices, n, blend) a textured 2D strip */
#define NJ_FN_2D_UNTEXTURED_BEGIN              0x80391F78u   /* unnamed: (blend) */
#define NJ_FN_2D_UNTEXTURED_END                0x80391E14u   /* unnamed */
#define NJ_FN_2D_TEXTURED_BEGIN                0x8039214Cu   /* unnamed: (blend) */
#define NJ_FN_2D_TEXTURED_END                  0x80391FB8u   /* unnamed */
#define NJ_FN_2D_EMIT_PROJECTED                0x80391E34u   /* unnamed: (vertices, n) */
#define NJ_FN_2D_EMIT_PROJECTED_UV             0x80391FD8u   /* unnamed: (vertices, n) */
#define PSO3_Nj_CalcPoints                     0x80386FBCu
#define PSO3_cvt_fp2unsigned                   0x803406D8u   /* __cvt_fp2unsigned: f1 -> r3 */
#define PSO3_Ui_DrawProjectedOverlay           0x80251554u
#define PSO3_cosf                              0x8034CB20u   /* unnamed in Ghidra; the math library cosf by its use (FLAGGED: inferred) */
#define PSO3_floor                             0x8034C2D0u   /* unnamed in Ghidra; the math library floor (fdlibm) by its code */
#define PSO3_ceil                              0x8034C090u   /* unnamed in Ghidra; the math library ceil by its use (FLAGGED: inferred) */
#define PSO3_MTXLookAt                         0x8031F22Cu
#define NJ_FN_LOOK_AT                          0x8038499Cu   /* unnamed: (eye, target, up) - current = MTXLookAt */
#define NJ_FN_CAMERA_ROLL                      0x80384900u   /* unnamed: (roll) - current = rotation z by -roll x current */
#define NJ_FN_SET_PERSPECTIVE                  0x80384A7Cu   /* unnamed: njSetPerspective(angle) (FLAGGED: Ninja name inferred) */
#define NJ_FN_TRANSLATE_NEG                    0x80384968u   /* unnamed: Nj_TranslateM(current, -f1, -f2, -f3) */
#define NJ_FN_GET_EYE                          0x80384998u   /* unnamed: an empty function (blr) */
#define NJ_UP_CAMERA                           0x80431928u   /* f32[3] (0, 1, 0): njSetCamera's up vector */
#define NJ_UP_LOOKAT                           0x80492590u   /* f32[3] (0, 1, 0): the look-at-point up vector */
#define NJ_VIEW_CLIP                           0x8053D380u   /* f32: +0 -far, +4 -near, +8..+0x14 the clip bounds minus the centre (FLAGGED: layout inferred) */
#define NJ_VIEW_SCREEN                         0x8053D3A8u   /* f32: +0 w d, +4 -h d, +8/+0xC centre, +0x10/+0x14 their inverses, +0x18 distance d, +0x1C w, +0x20 h, +0x24 h / w, +0x28 the perspective numerator (FLAGGED: inferred) */
#define PSO3_atan                              0x8034BE90u   /* unnamed in Ghidra; fdlibm atan by its code (FLAGGED: inferred) */
#define PSO3_MTXPerspective                    0x8031F770u   /* unnamed in Ghidra; MTXPerspective(m, fovY, aspect, n, f) by its use (FLAGGED: inferred) */
#define NJ_CMOTION                             0x8057ECBCu   /* r13-0x3264: u32 -> the current camera-motion context */
#define NJ_CMOTION_CTXS                        0x8053C968u   /* the camera-motion contexts, 0x40 bytes each (layout FLAGGED: inferred) */
#define NJ_CMOTION_DEFAULT                     0x80431938u   /* the motion used for a null one */
#define NJ_CMOTION_VEC_FNS                     0x804925A0u   /* fn[3]: the vector interpolators by mode */
#define NJ_CMOTION_ROT_FNS                     0x804925ACu   /* fn[4]: the rotation interpolators by mode, [3] = the alternative */
#define NJ_CMOTION_ANGLE_FN                    0x804925BCu   /* fn: the integer-angle interpolator */
#define NJ_FN_CAMERA_MOTION                    0x80384DA8u   /* unnamed: njCameraMotion(camera, motion, out[4], f1 frame) */
#define NJ_FN_CMOTION_SELECT                   0x80385D20u   /* unnamed: (n) - NJ_CMOTION = context n */
#define NJ_FN_CMOTION_BEGIN                    0x80385C38u   /* unnamed: (motion, f1 frame) */
#define NJ_FN_CMOTION_SET_ELEMENTS             0x80385BB8u   /* unnamed: (n elements) */
#define NJ_FN_CMOTION_VEC                      0x8038501Cu   /* unnamed: (dst) - the current element by the vector interpolator */
#define NJ_FN_CMOTION_ANGLE                    0x80385094u   /* unnamed: (dst) - the current element by the integer-angle interpolator */
#define NJ_FN_KEY_SEARCH32                     0x80385D38u   /* unnamed: (keys, stride, count, frame) -> index */
#define NJ_FN_KEY_SEARCH16                     0x80385D78u   /* unnamed: the same with u16 frames */
#define NJ_FN_KEY_PAIR32                       0x80385ECCu   /* unnamed: (keys, stride, count, &k0, &k1, &t, f1 frame) */
#define NJ_FN_INTERP_QUAT                      0x803851F4u   /* unnamed: (keys, count, dst, f1 frame) - a rotation key list */
#define NJ_FN_QUAT_INTERP                      0x80387490u   /* unnamed: (q0, q1, dst, f1 t) - port_Nj_QuatLerp */
#define NJ_FN_CMOTION_NONE                     0x80386448u   /* unnamed: (dst) -> 0, a missing element */
#define NJ_FN_CMOTION_NONE2                    0x80386450u   /* unnamed: the same (the rotation slot) */
#define NJ_FN_CMOTION_ROT                      0x8038510Cu   /* unnamed: (dst) - the current element by the rotation interpolator */
#define NJ_FN_CMOTION_QUAT                     0x80385184u   /* unnamed: (dst) - the current element as a quaternion key list */
#define NJ_FN_CMOTION_NEXT                     0x80385BFCu   /* unnamed: () - the context moves to the next node */
#define NJ_FN_KEY_PAIR16                       0x80385DB8u   /* unnamed: NJ_FN_KEY_PAIR32 with u16 frames */
#define NJ_FN_MOTION_BEGIN                     0x80386028u   /* unnamed: (motion, f1 frame) - the context and its node element handlers */
#define NJ_FN_MOTION_NODE_TRANSFORM            0x803861A8u   /* unnamed: (node, pos, angles, scale, quat) -> rotation kind */
#define NJ_FN_MOTION_NODE_TRANSFORM_BLEND      0x8038597Cu   /* unnamed: the same for two blended motions */
#define NJ_FN_EULER_TO_QUAT_XYZ                0x80387A18u   /* unnamed: (angles, quat) by its use (FLAGGED: inferred) */
#define NJ_FN_EULER_TO_QUAT_ZXY                0x80387B60u   /* unnamed: (angles, quat), the ZXY order (FLAGGED: inferred) */
#define NJ_FN_ROTATE_QUAT_V                    0x80387F6Cu   /* unnamed: (quat) - the current matrix x its rotation (FLAGGED: inferred) */
#define NJ_MOTION_BLEND                        0x8057ECB0u   /* r13-0x3270: f32, the weight of the second blended motion */
#define PSO3_Nj_RotateX                        0x80387D2Cu
#define PSO3_Nj_RotateY                        0x80387898u
#define PSO3_Nj_RotateZ                        0x80387920u
#define PSO3_Nj_Scale                          0x803871E0u
#define PSO3_MTXQuat                           0x8031F188u   /* unnamed in Ghidra; MTXQuat by its use (FLAGGED: inferred); port_MTXQuat (ninja.c) */
#define PSO3_MTXRotAxisRad                     0x8031F0BCu   /* unnamed in Ghidra; MTXRotAxisRad(m, axis, rad) by its use (FLAGGED: inferred) */
#define PSO3_MTXMultVecArraySR                 0x8031F64Cu
#define PSO3_asinf                             0x8034CA38u   /* unnamed in Ghidra; a float wrapper of 0x80349510, taken to be asin (FLAGGED: inferred) */
#define NJ_PRINT_BUF_LIMIT                     0x8057ECC0u   /* r13-0x3260: u32, Nj_PrintString buffer end (FLAGGED: field names inferred) */
#define NJ_PRINT_BUF_POS                       0x8057ECC4u   /* r13-0x325C: u32, its write position */
#define NJ_PRINT_BUF_SIZE                      0x8057ECC8u   /* r13-0x3258: u32 */
#define NJ_PRINT_BUF_COUNT                     0x8057ECCCu   /* r13-0x3254: u32, entries of 16 bytes */
#define NJ_PRINT_BUF_END                       0x8057ECD0u   /* r13-0x3250: u32 */
#define NJ_PRINT_BUF_BASE                      0x8057ECD4u   /* r13-0x324C: u32 */
#define NJ_PRINT_BUF_F                         0x8057ECD8u   /* r13-0x3248: f32 */
#define NJ_PRINT_BUF_LAST                      0x8057ECDCu   /* r13-0x3244: u32, -1 after init */
#define NJ_CHAR_MAP                            0x8048DA58u   /* u8[256]: Nj_MapString's character table */
#define PSO3_strcpy                            0x80347960u
#define PSO3_strcat                            0x803478F0u
#define PSO3_strcmp                            0x8034777Cu
#define PSO3_OSCheckHeap                       0x80318930u
#define NJ_TEX_STATUS                          0x8053D320u   /* the texture load status: +0 / +4 indices, +8 the error code (= NJ_TEX_ERROR_INDEX) */
#define NJ_TEX_SLOT_COUNT                      0x8057ED64u   /* r13-0x31BC: s32, the number of texture slots */
#define NJ_TEX_IMAGES                          0x8057ED60u   /* r13-0x31C0: u32 -> the texture images, 0x28 bytes each */
#define NJ_TEX_IMAGE_COUNT                     0x8057ED5Cu   /* r13-0x31C4: s32 */
#define NJ_TEX_IMAGES_USED                     0x8057ED58u   /* r13-0x31C8: s32, images in use */
#define NJ_TEX_HEAP                            0x8057ED54u   /* r13-0x31CC: the heap OSCheckHeap is asked about (FLAGGED: inferred) */
#define NJ_TEX_HEAP_INFO                       0x8057ED50u   /* r13-0x31D0: u32 (FLAGGED: meaning unknown) */
#define NJ_FN_SWAP_WORD                        0x803882E8u   /* unnamed: (p) - the word at p byte-swapped */
#define NJ_FN_MAP_STRING                       0x80388678u   /* unnamed: (string) - mapped through NJ_CHAR_MAP */
#define NJ_FN_TEX_INIT_SLOTS                   0x803888CCu   /* unnamed: (slots, count) */
#define NJ_FN_TEX_INIT_IMAGES                  0x80388A10u   /* unnamed: (images, count) */
#define NJ_FN_TEX_FIND_SLOT_ATTR               0x80388D10u   /* unnamed: (global index, attribute) -> slot or -1 */
#define NJ_FN_TEX_ALLOC_SLOT                   0x80388C30u   /* unnamed: (&slot, &image or 0) -> slot index or -1 */
#define NJ_FN_TEX_SLOT_SETUP                   0x80389404u   /* unnamed: (slot) - empty */
#define NJ_FN_TEX_LOAD                         0x803887B4u   /* unnamed: (image, a, b, data) */
#define NJ_FN_TEX_LOAD_A                       0x8038978Cu   /* unnamed: (header, width, height, flags) -> 0 or 4 */
#define NJ_FN_TEX_LOAD_B                       0x80389894u   /* unnamed: (header) -> 0 or 3 - its memory allocated */
#define NJ_FN_TEX_BUSY                         0x80389924u   /* unnamed: () -> 0 (always done) */
#define NJ_FN_TEX_COPY_FLUSH                   0x80388EE8u   /* unnamed: (dst, src, size) - copy and DCFlushRange */
#define PSO3_GXGetTexBufferSize                0x80335F3Cu
#define PSO3_GXInitTlutObj                     0x803367A4u
#define PSO3_GXLoadTlut                        0x803367ECu
#define PSO3_OSAllocFromHeap                   0x803186CCu
#define PSO3_OSFreeToHeap                      0x803187C8u
#define NJ_FN_IS_PALETTE_FORMAT                0x8038878Cu   /* unnamed: (format) -> 1 for 8-10 (the palette formats) */
#define NJ_FN_TEX_FIND_SLOT                    0x80388BE4u   /* unnamed: (global index) -> slot or -1 */
#define NJ_FN_TEX_SHARE                        0x80388FC4u   /* unnamed: (global index, attribute, format, &slot) -> 1 shared, 0 none, -1 */
#define NJ_FN_TEX_NEW_IMAGE                    0x80389150u   /* unnamed: (global index, attribute, info) -> slot or -1 */
#define NJ_FN_TEX_LINK                         0x8038925Cu   /* unnamed: (list, n, slot index) */
#define NJ_FN_TEX_LOAD_INFO                    0x80388430u   /* unnamed: (slot, info) -> 1 or -1 */
#define NJ_FN_TEX_UPDATE_IMAGE                 0x80388F2Cu   /* unnamed: (image header, src, offset, size) -> 0 or 7 */
#define NJ_FN_TEX_REPLACE_IMAGE                0x80388F94u   /* unnamed: (image header, src) -> 0 */
#define NJ_FN_TEX_ZERO                         0x8038991Cu   /* unnamed: () -> 0 */
#define NJ_FN_TEX_FREE_IMAGE                   0x803898ECu   /* unnamed: (image header) - OSFreeToHeap */
#define NJ_FN_TEX_RELEASE_SLOT                 0x80388D68u   /* unnamed: (slot) */
#define NJ_FN_TEX_RESET_STATUS                 0x80388EC0u   /* unnamed: () - NJ_TEX_STATUS reset */
#define NJ_FN_TEX_RELOAD                       0x80389464u   /* unnamed: (texture, data, partial) -> 1 or -1 */
#define NJ_FN_TEX_SET_WORD8                    0x80389648u   /* unnamed: (texture, value) - its +8 */
#define NJ_FN_SWAP_WORD2                       0x80389610u   /* unnamed: a second copy of NJ_FN_SWAP_WORD */
#define NJ_FN_TEX_BUFFER_SIZE                  0x8038983Cu   /* unnamed: (image header) -> GXGetTexBufferSize */
#define PSO3_VISetNextFrameBuffer              0x8032573Cu
#define PSO3_VISetBlack                        0x803257A8u
#define PSO3_VIGetRetraceCount                 0x80325824u
#define PSO3_VIWaitForRetrace                  0x8032491Cu
#define PSO3_VIFlush                           0x8032560Cu
#define PSO3_VIConfigure                       0x80324DE4u
#define PSO3_Nj_InitGX                         0x8038B834u
#define PSO3_njSetTvFormat                     0x8038BB8Cu
#define PSO3_OSDestroyHeap                     0x803188C4u   /* the Ghidra name - but it is called (start, end) and its result kept as a heap: likely OSCreateHeap (FLAGGED) */
#define NJ_STATE_ECE0                          0x8057ECE0u   /* r13-0x3240: u32 set by the shadow / projection-texture code (FLAGGED: meaning unknown) */
#define NJ_MOTION_TREE_HOOK                    0x8057ECB8u   /* r13-0x3268: fn(node), or 0 */
#define NJ_FN_DRAW_MOTION_TREE                 0x8038B29Cu   /* unnamed: (node) - a motion node tree drawn */
#define NJ_TEXLIST_CTXS                        0x8053D230u   /* the texture list contexts, 0x28 bytes each */
#define NJ_VSYNC_HOOK                          0x8057ED18u   /* r13-0x3208: fn(retrace count), or 0 */
#define NJ_VI_BLACK                            0x8057BCE0u   /* r13-0x6240: u8, 1 = VISetBlack(0) at the next flip */
#define NJ_RETRACE_LAST                        0x8057ED2Cu   /* r13-0x31F4: u32, the retrace count of the last flip */
#define NJ_RETRACE_INTERVAL                    0x8057ED30u   /* r13-0x31F0: u32, retraces per frame */
#define NJ_XFB_A                               0x8057ED40u   /* r13-0x31E0: u32 -> frame buffer A */
#define NJ_XFB_B                               0x8057ED3Cu   /* r13-0x31E4: u32 -> frame buffer B */
#define NJ_VIDEO_10                            0x8057ED28u   /* r13-0x31F8: u32, the video config +0x10 = the GX FIFO base GXInit gets */
#define NJ_VIDEO_14                            0x8057ED24u   /* r13-0x31FC: u32, the video config +0x14 = the GX FIFO size */
#define NJ_DEFAULT_RMODE                       0x8053D1F0u   /* the render mode njSetTvFormat fills when none is given */
#define NJ_FN_FLIP_FRAME                       0x8038B688u   /* unnamed: () - the frame flip */
#define NJ_FN_VIDEO_PREP                       0x80319160u   /* unnamed: (config) - called first by the video config (FLAGGED: unknown) */
#define NJ_FN_SET_VIDEO_MODE                   0x8038B7DCu   /* unnamed: (render mode or 0, interval) */
#define NJ_FN_SET_VIDEO_CONFIG                 0x8038B770u   /* unnamed: (config) */
#define NJ_FN_VIDEO_DONE                       0x8038B9F0u   /* unnamed: () - after Nj_InitGX */
#define PSO3_GXInit                            0x80331908u
#define PSO3_GXGetYScaleFactor                 0x80335064u
#define PSO3_GXAdjustForOverscan               0x80334C04u
#define PSO3_OSGetArenaLo                      0x80318C98u
#define PSO3_OSSetArenaLo                      0x80318CA8u   /* unnamed in Ghidra; a 2-instruction setter next to OSGetArenaLo (FLAGGED) */
#define PSO3_sin                               0x8034C8E8u   /* unnamed in Ghidra: fdlibm sin (FLAGGED: sin / cos told apart by the sine table use) */
#define PSO3_cos                               0x8034C1FCu   /* unnamed in Ghidra: fdlibm cos (FLAGGED) */
#define NJ_TEX_LOADERS                         0x80494760u   /* fn[4]: the texture loaders by kind (GVR file, memory, slot only, empty image) */
#define NJ_FN_TEX_LOAD_BY_KIND                 0x8038BE38u   /* unnamed: (list, n) -> 1 / -1 */
#define NJ_FN_SWAP_WORD3                       0x8038C444u   /* unnamed: a third copy of NJ_FN_SWAP_WORD (the chunk stream's) */
#define NJ_FN_CHUNK_TAKE                       0x8038C488u   /* unnamed: (n) -> the chunk stream position, moved on n */
#define NJ_FN_CHUNK_SEEK                       0x8038C49Cu   /* unnamed: (offset, 1 = from the position / 0 = from the base) */
#define NJ_FN_MEMSET                           0x8038CF3Cu   /* unnamed: (p, byte, n) - memset */
#define NJ_SYS_HEAP_HANDLE                     0x8057EDACu   /* r13-0x3174: the OS heap handle behind NJ_SYS_HEAP */
#define NJ_SYS_HEAP_FUNCS                      0x80431998u   /* fn[3]: the system heap interface {alloc, free, calloc} */
#define NJ_GX_FIFO                             0x8057ED20u   /* r13-0x3200: GXFifoObj* GXInit returned */
#define NJ_GX_FIFO2                            0x8057ED1Cu   /* r13-0x3204: the same FIFO (FLAGGED: second use unknown) */
#define NJ_TLUT_REGIONS                        0x8053CCF0u   /* GXTlutRegion[80], 16 bytes each */
#define NJ_FN_TLUT_REGION                      0x8038BB24u   /* unnamed: (n) -> &NJ_TLUT_REGIONS[n], the GX TLUT region callback */
#define NJ_FN_VIEW_DEFAULTS                    0x8038BA5Cu   /* unnamed: () - the view defaults, the sine table, the texture list contexts */
#define NJ_FN_SINCOS_INIT                      0x8038BC48u   /* unnamed: () - NJ_SINCOS_TABLE built */
#define NJ_FN_DEFAULT_PARAMS                   0x8038B34Cu   /* unnamed: (p) - a default parameter block */
#define NJ_FN_SELECT_TEXLIST                   0x8038B334u   /* unnamed: (n) - texture list context n selected */
#define NJ_INV_65535                           0x8057ED7Cu   /* r13-0x31A4: f32, set to 1 / 65535 by the view defaults (FLAGGED: meaning unknown) */
#define NJ_STR_GJSYSTEM_C                      0x80494740u   /* "gjSystem.c" */
#define NJ_STR_INVALID_TV                      0x8049474Cu   /* "invalid TV format\n" */
#define NJ_ONE_C                               0x8057BD04u   /* r13-0x621C: f32 1.0 (Nj_TranslateCurPS) */
#define NJ_ONE_D                               0x8057BD14u   /* r13-0x620C: f32 1.0 (Nj_UnitCurrent) */
#define NJ_POS_MTX_IDS                         0x80494858u   /* u32[10]: n -> GX position matrix id (0, 3, 6, ...) */
#define NJ_TEX_MTX_IDS                         0x80494880u   /* u32[10]: n -> GX texture matrix id (30, 33, ...) */
#define PSO3_GXInitLightAttnK                  0x80335920u
#define PSO3_Nj_FogSetColor                    0x80391230u
#define PSO3_Nj_FogSetRange                    0x80391264u
#define PSO3_Nj_FogSetMode                     0x80391270u
#define NJ_FN_FOG_DEFAULTS                     0x803912D8u   /* unnamed: () - the fog defaults */
#define NJ_FN_TRANSLATE_CUR_PS                 0x80390EA8u   /* unnamed: (f1, f2, f3) - the current matrix translated (paired singles) */
#define NJ_FN_ROTATE_X_CUR_PS                  0x80390F2Cu   /* unnamed: (angle) - the current matrix rotated about X (paired singles) */
#define NJ_FN_PUSH_COLUMN_MAJOR                0x80391138u   /* unnamed: () - push, the new top = the old in column-major order */
#define NJ_FN_UNIT_CURRENT                     0x803911C8u   /* unnamed: () - the current matrix = identity (inside nuReLoadTexture in Ghidra) */
#define NJ_FN_PUSH_UNIT                        0x80391200u   /* unnamed: () - push an identity */
#define NJ_FN_2D_TEXTURED_SETUP                0x80391DD0u   /* unnamed: (blend) - textured 2D set-up */
#define NJ_FN_2D_COLOUR_SETUP                  0x8038DF7Cu   /* unnamed: (blend) - untextured 2D set-up */
#define NJ_FN_EMIT_2D_UV                       0x80391C84u   /* unnamed: (vertices, count) - textured 2D vertices emitted */
#define NJ_FN_EMIT_2D_COLOUR                   0x8038DDF8u   /* unnamed: (vertices, count) - coloured 2D vertices emitted */
#define NJ_FN_2D_UV_END                        0x80391C64u   /* unnamed: () - NJ_FN_2D_END called */
#define NJ_FN_2D_COLOUR_END                    0x8038DDD8u   /* unnamed: () - NJ_FN_2D_END called */
#define NJ_FN_ENVMAP_XFORM_PN                  0x803925F8u   /* unnamed: (record, column-major matrix) - env-map vertices {position, normal} */
#define NJ_FN_ENVMAP_XFORM_WEIGHTED            0x80392378u   /* unnamed: (record, matrix, accumulate) - weighted env-map vertices */
#define NJ_FN_ENVMAP_XFORM_CALC                0x80392718u   /* unnamed: (record) - env-map vertices through Nj_CalcPointCur */
#define NJ_FN_ENVMAP_SHAPE                     0x80394108u   /* unnamed: (record, matrix) - env-map chunk type 0x23 (FLAGGED: not read) */
#define NJ_FN_ENVMAP_MOTION_TREE               0x80393E1Cu   /* unnamed: (node) - an object tree with a blended motion */
#define NJ_FN_ENVMAP_MOTION_BLEND              0x80393D8Cu   /* unnamed: (object, motion pair, callback, f1 frame) */
#define NJ_FN_ENVMAP_WALK3                     0x803941ACu   /* unnamed: (a, b, c, f1, callback) - a third env-map walk (FLAGGED: not read) */
#define NJ_FN_ENVMAP_OBJECT_TREE               0x80394068u   /* unnamed: (object) - the tree walked by NJ_FN_ENVMAP_MOTION_WALK */
#define NJ_ENVMAP_MOTION_HOOK                  0x8057EE10u   /* r13-0x3110: fn(node), or 0 - called per node of the blended env-map motion tree */
#define NJ_ENVMAP_BUFFER_SIZE                  0x8057EDFCu   /* r13-0x3124: u32, set with NJ_ENVMAP_BUFFER (FLAGGED: its size, inferred) */
#define NJ_FN_MOTION_SETUP_BLEND               0x80385914u   /* Nj_Motion_SetupBlend (port) */
#define NJ_FN_MOTION_NODE_BLEND                0x80385B2Cu   /* Nj_Motion_NodeBlend (port) */
#define PSO3_GXFlush                           0x80334294u
#define PSO3_GXGetGPFifo                       0x80333088u
#define PSO3_GXGetTexObjFmt                    0x803365B0u
#define PSO3_GXSetBreakPtCallback              0x80332F00u
#define PSO3_GXSetDrawDoneCallback             0x8033470Cu
#define PSO3_GXSetDrawSyncCallback             0x80334640u
#define PSO3_OSClearContext                    0x803198C8u
#define PSO3_OSGetTime                         0x8031E718u
#define PSO3_OSResumeThread                    0x8031DFBCu
#define PSO3_OSSetCurrentContext               0x80319700u
#define PSO3_OSSleepThread                     0x8031E3B4u
#define PSO3_OSSuspendThread                   0x8031E244u
#define PSO3_OSWakeupThread                    0x8031E4A0u
#define PSO3___GXAbort                         0x803342F0u
#define GX_SHUTDOWN_COUNTER                    0x8057E898u   /* r13-0x3688 */
#define GX_SHUTDOWN_TIME                       0x8057E8A0u   /* r13-0x3680: s64 (hi, lo) */
#define GX_SHUTDOWN_STARTED                    0x8057E8A8u   /* r13-0x3678 */
#define GX_BREAKPT_CB                          0x8057E8C4u   /* r13-0x365C */
#define GX_OVERFLOW_COUNT                      0x8057E8C8u   /* r13-0x3658 */
#define GX_DRAW_SYNC_CB                        0x8057E8D0u   /* r13-0x3650 */
#define GX_DRAW_DONE_CB                        0x8057E8D4u   /* r13-0x364C */
#define GX_FINISH_FLAG                         0x8057E8D8u   /* r13-0x3648: u8 */
#define GXD_CP_STATUS                          0x0000000Cu
#define GXD_PERF0                              0x000004E4u
#define GXD_PERF1                              0x000004E8u
#define PSO3_GXCPInterruptHandler              0x80332A5Cu
#define PSO3_GXFinishInterruptHandler          0x80334750u
#define PSO3_GXInitFifoBase                    0x80332B90u
#define PSO3_GXInitFifoLimits                  0x80332C6Cu
#define PSO3_GXInitFifoPtrs                    0x80332BFCu
#define PSO3_GXInitTexCacheRegion              0x80336888u
#define PSO3_GXInitTlutRegion                  0x803369A8u
#define PSO3_GXSetCPUFifo                      0x80332C78u
#define PSO3_GXSetGPFifo                       0x80332D88u
#define PSO3_GXSetMisc                         0x80334200u
#define PSO3_GXTokenInterruptHandler           0x80334684u
#define PSO3_OSDisableInterrupts               0x8031A420u
#define PSO3_OSGetCurrentThread                0x8031D510u
#define PSO3_OSInitThreadQueue                 0x8031D500u
#define PSO3_OSRegisterResetFunction           0x8031C108u
#define PSO3_OSRegisterVersion                 0x80317EC8u
#define PSO3_OSRestoreInterrupts               0x8031A448u
#define PSO3_PPCMfhid2                         0x803172D4u
#define PSO3_PPCMthid2                         0x803172DCu
#define PSO3_PPCMtwpar                         0x803172E4u
#define PSO3___GXFifoInit                      0x80332F44u
#define PSO3___GXFifoLink                      0x80332FD4u
#define PSO3___GXFifoReadDisable               0x80332FB4u
#define PSO3___GXFifoReadEnable                0x80332F90u
#define PSO3___GXInitGX                        0x80332198u
#define PSO3___GXPEInit                        0x803347D4u
#define PSO3___GXSetTmemConfig                 0x80336C94u
#define PSO3___GXWriteFifoIntEnable            0x80333010u
#define PSO3___GXWriteFifoIntReset             0x8033304Cu
#define PSO3___OSSetInterruptHandler           0x8031A46Cu
#define PSO3___OSUnmaskInterrupts              0x8031A870u
#define GX_DATA                                0x804F8240u   /* __GXData itself (GX_DATA_PTR points here); the FIFO object is at +0x4F8 */
#define GX_PI_REGS_PTR                         0x8057E888u   /* r13-0x3698: u32 -> the processor interface registers (0xCC003000) */
#define GX_MEM_REGS_PTR                        0x8057E894u   /* r13-0x368C: u32 -> the memory interface registers (0xCC004000) */
#define GX_RESET_REGISTERED                    0x8057E8ACu   /* r13-0x3674: u32 */
#define GX_CPU_FIFO                            0x8057E8B0u   /* r13-0x3670: u32 -> the CPU FIFO object */
#define GX_GP_FIFO                             0x8057E8B4u   /* r13-0x366C: u32 -> the GP FIFO object */
#define GX_CURRENT_THREAD                      0x8057E8B8u   /* r13-0x3668 */
#define GX_CPGP_LINKED                         0x8057E8BCu   /* r13-0x3664: u8 */
#define GX_OVERFLOW_SUSPEND                    0x8057E8C0u   /* r13-0x3660 */
#define GX_FINISH_QUEUE                        0x8057E8DCu   /* r13-0x3644: the draw-done OSThreadQueue */
#define GX_VERSION_STR_PTR                     0x8057BBA8u   /* r13-0x6378: u32 -> the GX version string */
#define GX_RESET_FUNC_INFO                     0x8048CDF0u   /* the OSResetFunctionInfo GXInit registers */
#define GXD_CP_ENABLE                          0x00000008u
#define GXD_CP_CLR                             0x00000010u
#define GXD_TEX_CACHE_RGN                      0x00000208u   /* GXTexRegion[8] */
#define GXD_TEX_CACHE_RGN_CI                   0x00000288u   /* GXTexRegion[4] */
#define GXD_TLUT_RGN                           0x000002D0u   /* GXTlutRegion[20] */
#define GXD_PERF_SEL                           0x000004ECu
#define GXD_IN_DISP_LIST                       0x000004F0u   /* u8 */
#define GXD_DL_SAVE_CONTEXT                    0x000004F1u   /* u8 */
#define GXD_ABORT_WAIT_COPYOUT                 0x000004F2u   /* u8 */
#define PSO3_GXClearBoundingBox                0x803358E8u
#define PSO3_GXClearGPMetric                   0x80339428u
#define PSO3_GXEnableTexOffsets                0x80334AFCu
#define PSO3_GXPokeAlphaMode                   0x80334500u
#define PSO3_GXPokeAlphaRead                   0x80334514u
#define PSO3_GXPokeAlphaUpdate                 0x80334528u
#define PSO3_GXPokeBlendMode                   0x80334544u
#define PSO3_GXPokeColorUpdate                 0x803345CCu
#define PSO3_GXPokeDither                      0x803345FCu
#define PSO3_GXPokeDstAlpha                    0x803345E8u
#define PSO3_GXPokeZMode                       0x80334618u
#define PSO3_GXSetAlphaUpdate                  0x803380D8u
#define PSO3_GXSetClipMode                     0x80338B34u
#define PSO3_GXSetCoPlanar                     0x80334BA4u
#define PSO3_GXSetCopyClamp                    0x80334FFCu
#define PSO3_GXSetCopyClear                    0x80335364u
#define PSO3_GXSetCopyFilter                   0x803353CCu
#define PSO3_GXSetDispCopyDst                  0x80334E44u
#define PSO3_GXSetDispCopyFrame2Field          0x80334FD4u
#define PSO3_GXSetDispCopyGamma                0x803355F4u
#define PSO3_GXSetDispCopySrc                  0x80334D24u
#define PSO3_GXSetDispCopyYScale               0x8033529Cu
#define PSO3_GXSetDither                       0x80338258u
#define PSO3_GXSetDstAlpha                     0x80338284u
#define PSO3_GXSetFieldMask                    0x803382C0u
#define PSO3_GXSetFieldMode                    0x803382F8u
#define PSO3_GXSetFogRangeAdj                  0x80337F58u
#define PSO3_GXSetGPMetric                     0x80338BE0u
#define PSO3_GXSetIndTexCoordScale             0x803370D0u
#define PSO3_GXSetNumIndStages                 0x80337360u
#define PSO3_GXSetPixelFmt                     0x80338170u
#define PSO3_GXSetPointSize                    0x80334AB4u
#define PSO3_GXSetProjectionv                  0x80338610u
#define PSO3_GXSetScissor                      0x80338A1Cu
#define PSO3_GXSetScissorBoxOffset             0x80338AF4u
#define PSO3_GXSetTevDirect                    0x80337388u
#define PSO3_GXSetTevKAlphaSel                 0x8033773Cu
#define PSO3_GXSetTevKColorSel                 0x803376D0u
#define PSO3_GXSetTexRegionCallback            0x80336A38u
#define PSO3_GXSetTlutRegionCallback           0x80336A4Cu
#define PSO3_GXSetVtxAttrFmtv                  0x80333A40u
#define PSO3_GXSetZTexture                     0x803378E8u
#define PSO3_VIGetTvFormat                     0x803259D4u
#define GX_PE_REGS_PTR                         0x8057E890u   /* r13-0x3690: u32 -> the pixel engine registers (0xCC001000) */
#define GX_CP_REGS_PTR                         0x8057E88Cu   /* r13-0x3694: u32 -> the command processor registers (0xCC000000) */
#define GX_RMODE_NTSC                          0x8048CF60u   /* GXRenderModeObj of __GXInitGX per TV format (FLAGGED: names inferred) */
#define GX_RMODE_PAL                           0x8048D014u
#define GX_RMODE_MPAL                          0x8048CFD8u
#define GX_RMODE_EURGB60                       0x8048D050u
#define GX_DEFAULT_VAT_LIST                    0x8048CD04u   /* the GXVtxAttrFmtList __GXInitGX gives all 8 formats */
#define GX_DEFAULT_PROJECTION                  0x8048CDD4u   /* float[7] for GXSetProjectionv */
#define GX_DEFAULT_TEX_REGION_CB               0x803316D8u   /* the SDK default texture region callback */
#define GX_DEFAULT_TLUT_REGION_CB              0x80331754u
#define GXD_NEXT_TEX_RGN                       0x000002C8u
#define GXD_NEXT_TEX_RGN_CI                    0x000002CCu
#define PSO3_PPCSync                           0x80317240u
#define GXD_CP_DISP_SRC                        0x000001E0u   /* cpDispSrc, then cpDispSize +4, cpDispStride +8 */
#define GXD_CP_DISP_STRIDE                     0x000001E8u
#define GXD_CP_DISP                            0x000001ECu
#define GXD_CP_TEX_SRC                         0x000001F0u   /* cpTexSrc, cpTexSize +4, cpTexStride +8 */
#define GXD_CP_TEX_STRIDE                      0x000001F8u
#define GXD_CP_TEX                             0x000001FCu
#define GXD_CP_TEX_Z                           0x00000200u   /* u8 */
#define PSO3___GetImageTileCount               0x80336098u   /* unnamed in Ghidra (FLAGGED: SDK name, inferred) */
#define GXD_IND_TEX_SCALE0                     0x00000128u
#define GXD_IND_TEX_SCALE1                     0x0000012Cu
#define GXD_CMODE1                             0x000001D4u
#define GX_PIXEL_FMT_HW                        0x8048D350u   /* u32[8]: GXPixelFmt -> the PE control pixel format */
#define PSO3_GXSetTevIndirect                  0x80336ED4u
#define GXD_SU_SCIS0                           0x000000F8u
#define GXD_SU_SCIS1                           0x000000FCu
#define GXD_PROJ_TYPE                          0x00000420u
#define GXD_PROJ_MTX                           0x00000424u   /* f32[6] */
#define GXD_VP_LEFT                            0x0000043Cu   /* f32[6]: left, top, wd, ht, near, far */
#define GXD_VP_HOOK_ON                         0x00000454u   /* u8 */
#define GXD_VP_HOOK_ARG                        0x00000458u   /* f32 */
#define PSO3_GX_ViewportHook                   0x80338374u   /* unnamed in Ghidra; an empty function (blr) in this build */
#define GXD_TEX_REGION_CB                      0x00000410u   /* the TMEM region callback (GXSetTexRegionCallback) */
#define GXD_TLUT_REGION_CB                     0x00000414u   /* the TLUT region callback */
#define GX_TEXMAP_REG_MODE0                    0x8057BBC0u   /* r13-0x6360: u8[8], the BP address of each map register (FLAGGED: names inferred) */
#define GX_TEXMAP_REG_MODE1                    0x8057BBC8u
#define GX_TEXMAP_REG_IMAGE0                   0x8057BBD0u
#define GX_TEXMAP_REG_IMAGE1                   0x8057BBD8u
#define GX_TEXMAP_REG_IMAGE2                   0x8057BBE0u
#define GX_TEXMAP_REG_IMAGE3                   0x8057BBE8u
#define GX_TEXMAP_REG_TLUT                     0x8057BBF0u
#define GX_TEX_MIN_FILTER_HW                   0x8057BBF8u   /* r13-0x6328: u8[6], GXTexFilter -> the hardware min filter */
#define PSO3___GXFlushTextureState             0x80337500u   /* unnamed in Ghidra (FLAGGED: SDK name, inferred) */
#define PSO3_GXLoadTexObjPreLoaded             0x803365B8u
#define GXD_AMB_COLOR                          0x000000A8u   /* u32[2] */
#define GXD_MAT_COLOR                          0x000000B0u   /* u32[2] */
#define GXD_NRM_TYPE                           0x00000418u   /* u32 */
#define GX_TEV_CHAN_TABLE                      0x8048D328u   /* u32[]: GXChannelID -> the TEV order colour channel */
#define GX_TEV_OP_TABLE                        0x8048D2D8u   /* u32[20]: the GXSetTevOp presets (colour stage 0, colour, alpha stage 0, alpha) */
#define GXD_VNUM                               0x00000004u   /* __GXData +4: u16, the flush primitive vertex count */
#define GXD_VLIM                               0x00000006u   /* u16: bytes per vertex */
#define GXD_VAT_A                              0x0000001Cu   /* u32[8] */
#define GXD_VAT_B                              0x0000003Cu   /* u32[8] */
#define GXD_VAT_C                              0x0000005Cu   /* u32[8] */
#define GXD_MAT_IDX_B                          0x00000084u
#define GXD_SU_TS0                             0x000000B8u   /* u32[8] */
#define GXD_SU_TS1                             0x000000D8u   /* u32[8] */
#define GXD_TREF                               0x00000100u   /* u32[8]: the TEV orders */
#define GXD_IREF                               0x00000120u
#define GXD_BP_MASK                            0x00000124u
#define GXD_TIMAGE0                            0x0000045Cu   /* u32[8] */
#define GXD_TMODE0                             0x0000047Cu   /* u32[8] */
#define GXD_TEXMAP_ID                          0x0000049Cu   /* u32[16] */
#define GXD_TCS_MAN_ENAB                       0x000004DCu
#define GXD_TEV_TC_ENAB                        0x000004E0u
#define GXD_DIRTY_VAT                          0x000004F3u   /* u8 */
#define GX_VLIM_POS_NRM                        0x8057BBB8u   /* r13-0x6368: u8[4], bytes of a position / normal by index type */
#define GX_VLIM_CLR                            0x8057BBB0u   /* r13-0x6370: u8[4] */
#define GX_VLIM_TEX                            0x8057BBB4u   /* r13-0x636C: u8[4] */
#define PSO3___GXXfVtxSpecs                    0x80333090u   /* unnamed in Ghidra (FLAGGED: SDK name, inferred) */
#define PSO3___SetSURegs                       0x80336A60u   /* unnamed in Ghidra (FLAGGED) */
#define GX_DATA_PTR                            0x805848D0u   /* r2-0x2A70: u32 -> __GXData, the GX state block (field offsets GXD_*; FLAGGED: SDK names, inferred) */
#define GXD_VNUM_NOT                           0x00000000u   /* __GXData +0: u16 vNumNot, read as a u32 with bpSentNot (+2): 0 = nothing sent since the last flush */
#define GXD_BP_SENT_NOT                        0x00000002u   /* __GXData +2: u16, 0 after a BP write */
#define GXD_VCD_LO                             0x00000014u
#define GXD_VCD_HI                             0x00000018u
#define GXD_LP_SIZE                            0x0000007Cu
#define GXD_MAT_IDX_A                          0x00000080u
#define GXD_INDEX_BASE                         0x00000088u   /* u32[4]: the texture-coordinate arrays 12-15 */
#define GXD_INDEX_STRIDE                       0x00000098u   /* u32[4] */
#define GXD_TEVC                               0x00000130u   /* u32[16]: the TEV colour combiners */
#define GXD_TEVA                               0x00000170u   /* u32[16]: the TEV alpha combiners */
#define GXD_TEV_KSEL                           0x000001B0u   /* u32[8]: the konstant / swap-table selects */
#define GXD_CMODE0                             0x000001D0u
#define GXD_ZMODE                              0x000001D8u
#define GXD_PE_CTRL                            0x000001DCu
#define GXD_GEN_MODE                           0x00000204u
#define GXD_HAS_NRMS                           0x0000041Cu   /* u8 */
#define GXD_HAS_BINRMS                         0x0000041Du   /* u8 */
#define GXD_DIRTY_STATE                        0x000004F4u   /* u32: 1 SU tex size, 2 BP mask, 4 gen mode, 8 VCD, 0x10 VAT */
#define PSO3_GXPixModeSync                     0x803344DCu
#define PSO3_GXSetTevColor                     0x8033765Cu
#define PSO3_GXSetTevSwapMode                  0x803377A8u
#define PSO3_GXSetTevSwapModeTable             0x803377FCu
#define PSO3___GXSetDirtyState                 0x80334854u
#define PSO3___GXSetSUTexSize                  0x80336B18u   /* unnamed in Ghidra (FLAGGED: SDK name, inferred) */
#define PSO3___GXUpdateBPMask                  0x80337434u   /* unnamed in Ghidra (FLAGGED) */
#define PSO3___GXSetGenMode                    0x80334BE0u   /* unnamed in Ghidra (FLAGGED) */
#define PSO3___GXSetVCD                        0x80333538u   /* unnamed in Ghidra (FLAGGED) */
#define PSO3___GXSetVAT                        0x80333DB8u   /* unnamed in Ghidra (FLAGGED) */
#define PSO3___GXCalculateVLim                 0x8033358Cu   /* unnamed in Ghidra (FLAGGED) */
#define PSO3___GXSendFlushPrim                 0x803349E4u   /* unnamed in Ghidra (FLAGGED) */
#define PSO3___GXSetMatrixIndex                0x80338B5Cu   /* unnamed in Ghidra (FLAGGED) */
#define EFF_INDIRECT_TEXLIST                   0x80466584u   /* the indirect-effect editor texture list (dev tool) */
#define PSO3_Gx_SetupIndirectWarpStages        0x80198200u
#define PSO3_Gx_SetTevDirectAndIndStages_Thunk 0x801981D8u
#define PSO3_Gx_SetTexCoordGen_Thunk5          0x801981B0u
#define PSO3_Nj_SetTexListAndLoadTexNum        0x801962ECu
#define PSO3_Gx_SetTevSwapModeAndTable         0x8009EB1Cu
#define PSO3_Nj_SetTexListAndLoadTexNum3       0x8003263Cu
#define PSO3_Gx_SetTexCoordGen_Thunk2          0x802C7504u
#define PSO3_Gx_SetTevSwapAlphaFromRed         0x8009EA70u
#define PSO3_Nj_Cos                            0x8038479Cu
#define PSO3_Nj_Sin                            0x80384780u
#define PSO3_GXInitTexObjLOD                   0x8033641Cu
#define PSO3_GXSetProjection                   0x8033855Cu
#define PSO3_MTXOrtho                          0x8031F840u   /* unnamed in Ghidra; C_MTXOrtho(t, b, l, r, n, f, m) by its code (FLAGGED: inferred) */
#define NJ_PRINT_TEXOBJ                        0x8053C9F8u   /* the debug font GXTexObj */
#define NJ_PRINT_FONT_IMAGE                    0x804925E0u   /* the debug font, 128 x 128 I4 */
#define NJ_PRINT_FIRST                         0x8057ECD4u   /* r13-0x324C: the debug print queue start (16-byte entries) (FLAGGED: inferred name) */
#define NJ_PRINT_NEXT                          0x8057ECC4u   /* r13-0x325C: the queue end (FLAGGED: inferred name) */
#define NJ_PRINT_POOL_BASE                     0x8057ECD0u   /* r13-0x3250: reset value of NJ_PRINT_POOL_NEXT (FLAGGED: inferred name) */
#define NJ_PRINT_POOL_NEXT                     0x8057ECC0u   /* r13-0x3260 (FLAGGED: inferred name) */
#define PSO3_GXSetCullMode                     0x80334B58u
#define PSO3_Nj_CalcPoint                      0x80386F90u
#define PSO3_Gx_SetTexCoordGenViaThunk5        0x80251D5Cu
#define PSO3_Gx_SetupScreenQuadState           0x80251B98u
#define GAME_AREA_LIGHTS                       0x8049B09Cu   /* GAME_LIGHT_PARAMS +0x5DC: the area lights, 0x2C each (+0 dir, +0x10 colour, +0x20 ambient level, +0x24 flags, +0x28 area) */
#define GAME_AREA_LIGHT_COUNT                  0x8057C540u   /* r13-0x59E0: s32 their count */
#define GAME_AREA_LIGHTS_B                     0x8049AB1Cu   /* GAME_LIGHT_PARAMS +0x5C: the second area light table (same layout) */
#define GAME_AREA_LIGHTS_B_COUNT               0x8057C53Cu   /* r13-0x59E4: s32 its count */
#define GAME_OBJ_ROOT_A                        0x8057CEA8u   /* r13-0x5078: the first object tree root (updated + rendered every frame) */
#define GAME_OBJ_ROOT_B                        0x8057CEB0u   /* r13-0x5070: updated, not rendered by Frame_UpdateAndRender */
#define GAME_OBJ_ROOT_C                        0x8057CED4u   /* r13-0x504C */
#define GAME_OBJ_ROOT_D                        0x8057CEE0u   /* r13-0x5040 */
#define GAME_OBJ_ROOT_E                        0x8057CEF0u   /* r13-0x5030: only while Global_Get5e28 / TObject_IsAliveChain */
#define PSO3_Scene_IsInBattleStage             0x8022CDD4u
#define PSO3_TObjEnemyBase_UnpackLightColors   0x8009001Cu
#define PSO3_TParticleCtrl_CopyRgba            0x80035654u
#define PSO3_TObjFieldBase_GetU16_1C           0x8000F0E0u
#define PSO3_Nj_ApplyViewport                  0x8038B558u
#define PSO3_Global_Set5c08One                 0x8004C3E0u
#define PSO3_TObject_UpdateChildren            0x801347B0u
#define PSO3_Global_Get5e28                    0x8004D62Cu
#define PSO3_TObject_IsAliveChain              0x8013453Cu
#define PSO3_TObject_RenderChildren            0x80134750u
#define PSO3_Stub_Nop_BI                       0x80134684u
#define PSO3_Stub_Nop_BJ                       0x8013458Cu
#define PSO3_Loader_WaitIdleThenIsReady        0x8004D418u
#define PSO3_System_HardReset                  0x800FB6CCu
#define PSO3_Stub_Nop_CD                       0x800FB68Cu
#define PSO3_Disc_PollError                    0x800C96DCu
#define PSO3_Global_Set5c06If                  0x8004BF84u
#define PSO3_CardLoadScreen_Draw               0x801BC094u
#define PSO3_Frame_End                         0x800FC81Cu
#define GAME_CARD_OVERLAYS                     0x80477458u   /* u32[10][3]: per card id 1-9 {overlay card, base frame or -1, frame count} */
#define PSO3_Vec3_Copy                         0x8000EF4Cu
#define PSO3_BattleRes_GetSpriteUV             0x80226004u
#define PSO3_TCardModTex_DrawCardSprite        0x80226418u
#define PSO3_Color_Modulate                    0x80228548u
#define PSO3_AeTrack_Eval1                     0x80250BFCu
#define PSO3_AeTrack_Eval2                     0x80250C84u
#define PSO3_AeTrack_Eval3                     0x80250D30u
#define PSO3_AeTrack_EvalQuad                  0x80250ABCu
#define PSO3_Field28_Bit1                      0x8024F884u
#define PSO3_Copy16Bytes                       0x8024F09Cu
#define PSO3_Nj_MultiMatrix                    0x80387DB4u
#define PSO3_LayoutElem_Find                   0x8024F0E0u
#define PSO3_AeLayer_GetElement10              0x8024FC64u
#define PSO3_Color_LerpARGB                    0x80228724u
#define PSO3_TObject_RenderChildrenPass2       0x801346F0u
#define PSO3_TObject_DeleteChildren            0x801348F0u
#define PSO3_CardDraw_EndState                 0x802219F8u
#define PSO3_Nj_InvertMatrix                   0x8038706Cu
#define PSO3_Obj_CopyPosition                  0x80250F5Cu   /* in fact a polygon clip to a w x h rectangle (returns the vertex count) - name kept */
#define PSO3_MoveAndCopyVec3                   0x8025148Cu
#define GX_FB_TEXLIST                          0x8043614Cu   /* the texture list of the frame-buffer copy (texture 0: 640 x 480, or 256 x 192 while drawn small) */
#define PSO3_Gx_SetTexCoordGenViaThunk4        0x800316D4u

/* ---- 2D drawing and the fog (port/ninja_2d.c) ---- */
#define NJ_2D_VIEW                             0x8053C910u   /* the view: +0x44 near, +0x48 far, +0x4C distance, +0x54 2D scale */
#define NJ_SCREEN                              0x8057ED34u   /* r13-0x31EC: u32 -> the screen (u16 width +4, height +6) */
#define NJ_FOG_MODE                            0x8057EDB8u   /* r13-0x3168: u32 the GX fog type */
#define NJ_FOG_END                             0x8057EDBCu   /* r13-0x3164: f32 */
#define NJ_FOG_START                           0x8057EDC0u   /* r13-0x3160: f32 */
#define NJ_FOG_COLOUR                          0x8057EDC4u   /* r13-0x315C: GXColor */
#define NJ_FOG_ON                              0x8057EDC8u   /* r13-0x3158: s8 */
#define PSO3_Nj_Load2DScreenMatrix             0x80391318u
#define PSO3_Nj_Set2DVertexFormat              0x80391630u
#define PSO3_MTXIdentity                       0x8031EC78u
#define PSO3_GXSetVtxDesc                      0x803331E8u
#define PSO3_GXClearVtxDesc                    0x803336B0u
#define PSO3_GXSetVtxAttrFmt                   0x803336E8u
#define PSO3_GXSetFog                          0x80337B74u
#define NJ_FN_2D_OPAQUE_STATE                  0x80391420u   /* unnamed (9 instructions, 7 callers) */
#define NJ_FN_2D_BLEND_STATE                   0x80391444u   /* unnamed (9 instructions, 7 callers) */
#define NJ_FN_2D_END                           0x803914B0u   /* unnamed: an empty function (blr) */
#define NJ_FN_2D_CHANNELS                      0x803916D0u   /* unnamed: GXSetNumChans + GXSetChanCtrl */
#define NJ_FN_2D_OPAQUE_SETUP                  0x80391748u   /* unnamed: calls PSO3_Nj_ApplyBlendMode */
#define NJ_FN_2D_BLEND_SETUP                   0x8039176Cu   /* unnamed: calls PSO3_Nj_ApplyBlendMode */
#define NJ_FN_2D_TEV                           0x803917D4u   /* unnamed: the TEV stages */
#define NJ_FN_2D_TEXGEN                        0x803918CCu   /* unnamed: GXSetNumTexGens + GXSetTexCoordGen */
#define NJ_FN_2D_FORMAT_UNTEXTURED             0x803915B8u   /* unnamed: vertex format 4 without a texture coordinate */
#define NJ_FN_2D_TEV_UNTEXTURED                0x80391790u   /* unnamed: one TEV stage, vertex colour only */
#define NJ_FN_2D_NO_TEXGEN                     0x803918A8u   /* unnamed: GXSetNumTexGens(0) */
#define PSO3_Nj_ApplyBlendMode                 0x8038B494u
#define NJ_BLEND_FACTORS                       0x80431978u   /* u32[8]: Ninja's blend factor -> GXBlendFactor */
#define PSO3_GXSetNumChans                     0x80335E2Cu
#define PSO3_GXSetChanCtrl                     0x80335E70u
#define PSO3_GXSetNumTevStages                 0x80337B44u
#define PSO3_GXSetTevOrder                     0x8033796Cu
#define PSO3_GXSetTevOp                        0x80337524u
#define PSO3_GXSetTevColorOp                   0x803375F4u
#define PSO3_GXSetTevColorIn                   0x803375B0u
#define PSO3_GXSetNumTexGens                   0x803341C0u
#define PSO3_GXSetTexCoordGen                  0x80333EF0u

/* ---- the game's GX quad helpers (port/gxquad.c) ---- */
#define PSO3_GXBegin                           0x803348F4u   /* Dolphin SDK: the draw command header */
#define PSO3_Stub_Nop_F                        0x802D2990u   /* GXEnd, empty in this build */

/* ---- PSO3_CardEffect_Apply (port/effect_apply.c) and its callees ---- */
#define PSO3_CardState_ClearGuardFlags         0x80238904u
#define PSO3_Hand_InsertCardInstance           0x8023B114u
#define PSO3_Hand_DiscardCard                  0x8023B230u
#define PSO3_Session_SpendPool1                0x8023B598u
#define PSO3_Player_ReturnHandCardToDeck       0x8023C4F0u
#define PSO3_CountValidEntries6                0x8023CB6Cu   /* a session's hand size */
#define PSO3_Session_GetPool1                  0x8023CBA0u
#define PSO3_Object_Get28B                     0x80242B04u
#define PSO3_Session_GetStoryCharacterRecord   0x8024386Cu
#define PSO3_Stub_Nop_P                        0x802441F8u   /* an emptied debug print */
#define PSO3_Card_ShouldBeDestroyed            0x80244E64u
#define PSO3_Float_AddAndRound                 0x8024510Cu
#define PSO3_CardEffect_NullifyVsSpecies       0x802460F0u
#define PSO3_Board_CountSameCardId             0x8024D16Cu
#define PSO3_Board_MaxChannelValue             0x8024D218u
#define PSO3_Board_CountMatchingAllPlayers     0x8024D308u
#define PSO3_Card_ZeroAttackPowerBlock         0x8024E97Cu   /* = PSO3_Atk_ZeroPower */
enum {
    /* the phase bits PSO3_CardEffect_Apply is called with (which part of the effect to apply) */
    FX_ATTACK      = 0x01,          /* attack-point / assist bonuses */
    FX_POWER       = 0x02,          /* the action's attack power */
    FX_NOW         = 0x04,          /* immediate effects: HP, stats, hand, pools */
    FX_DEFENSE     = 0x08,          /* defense bonus */
    FX_INCOMING    = 0x20,          /* add to / take from the waiting incoming power */
    FX_INCOMING_SET = 0x40,         /* set the waiting incoming power */
    CARD_ATK_KIND  = 0x75,          /* s8: what the card's current action is (1 = an attack) */
    FX_FRAME       = 0xA0,          /* the original's stack frame */
    /* the stat codes PSO3_Card_NotifyStatChange reports */
    STAT_HP        = 0x20,
    STAT_TP        = 0x80,
    STAT_AP        = 0xA0,
};

/* ---- PSO3_TCAeFrmOneLine_Update (render_draw.c): the one-line battle timer / turn text ---- */
#define PSO3_Battle_GetResultBlock             0x80218E94u   /* (*result, *count, returns the result text or 0) */
#define PSO3_Text_GetString                    0x8008DBDCu   /* (collection, id) -> the string or 0 */
#define PSO3_Video_IsModeFlag                  0x8000E8D8u   /* 0 args; the video mode flag the countdown divides by */
#define PSO3_GetBattleController4414_Thunk     0x801E9D48u   /* (obj) */
#define PSO3_Object_GetByIndex5c               0x801EF3B0u   /* (obj, -1) */
#define PSO3_LayoutElem_SetTextBoxed           0x80224D64u   /* (layout, ?, &TEXT-BOX plan) */
#define PSO3_sprintf                           0x803444D0u   /* the guest's own libc sprintf */
#define GAME_ONELINE_FMT_FALLBACK              0x8041934Cu   /* "%d:%d" - the countdown format if text id 0x2B/0x36.. returned 0 */
#define GAME_ONELINE_NAME_NOTFOUND             0x80419354Cu  /* "notfound text." - the slot name if text id 0x2B returned 0 */
#define GAME_ONELINE_NAME_DEFAULT              0x80583020u   /* r2-0x4320: an empty string (the constant pool's start) for slots outside 0..10 */
#define GAME_ONELINE_NAME_TAB_A                0x80419308u   /* u32 ids 0x18..0x22 by slot (when the object's 78-bit-1 is set) */
#define GAME_ONELINE_NAME_TAB_B                0x804192A8u   /* u32 ids 0x00..0x0A by slot (when Object_GetByIndex5c(obj,-1) is 0) */
#define GAME_ONELINE_NAME_TAB_C                0x804192D8u   /* u32 ids 0x0C..0x16 by slot (when that object exists) */
#define GAME_ONELINE_DIM_LIMIT                 0x80583024u   /* r2-0x431C: f32 0.5 - [self+0xC8] below this behaves as "the round has ended" */
#define GAME_ONELINE_RESULT_ALPHA              0x80583028u   /* r2-0x4318: f32 ~0.999: the text alpha while a result is shown (also the PSO3_Ae_SetF20 argument) */
#define GAME_ONELINE_IDLE_ALPHA                0x8058302Cu   /* r2-0x4314: f32 0.99609375 - the text alpha otherwise (meaning inferred) */

/* ---- the pre-dice banner (PSO3_TCAeLayPreDice_Update 0x802AB304; its port was DRAFTED and
 * REVERTED - its first dd5 proof differed at frame 714 (18,322 frames, the diff is a
 * color write E7E7E7 -> FFFFFF after ~1,000 dropped GX commands: some banner layer that B (the
 * port) did not draw). A closer study of ScanPlayerTypes + the panel's float picks is needed.
 * These defines stay for it ---- */
#define PSO3_TCAeLayPreDice_ScanPlayerTypes    0x802AB6C8u   /* (self, a=f+0x10, b=f+0xC, c=f+8): u8 a = a kind-1 seat with 65e0 nil, u8 b = a kind-2 seat, u8 c = some kind-1 */
#define PSO3_TCAeLayPreDice_LayoutPanelForPlayer 0x802AB810u /* (self, playerIdx): the panel's position math (its 0xDC / 0x44 / 0x60 writes) */
#define PSO3_TCAeLayPreDice_FillPlayerPanel    0x802AB144u   /* (layout, playerObj, panel, [0xDC]) - the panel's texts */
#define PSO3_DiceFrame_TrackRoll               0x8021462Cu   /* (frame, the panel, self): the 4-word roll ring + sounds */
#define PSO3_Battle_AllPlayersFlag8            0x801EA624u   /* (playerIdx or -1): every VALID player's +8 flag is set */
#define PSO3_Battle_AllPlayersReady            0x801EEE30u   /* (obj): Obj_Get61A0 plus the action being inactive / done */
#define PSO3_BattlePlayer_QueryStage           0x801EEEF8u   /* (obj): 0 while the player participates; its stage byte */
#define PSO3_Object_GetAt65e0                  0x80214F38u   /* (item-20, i): the word at item-20 + 0x65E0 + 4 i */
#define PSO3_SysFree_Thunk23                   0x80214764u   /* (ptr, s16 refcount): PSO3_SysFree while ref > 0 */
#define PREDICE_TINT_GREY                      0xFFA0A0A0u   /* the active banner's ARGB (built with lis -0x5f / addi -0x5f60) */
#define GAME_PREDICE_FADE_IN                   0x805839F0u   /* r2-0x3950: f32 0.1 - the banner's alpha starts here */
#define GAME_PREDICE_FADE_CAP                  0x805839F4u   /* r2-0x394C: f32 1.0 */
#define GAME_PREDICE_FADE_DECAY                0x805839F8u   /* r2-0x3948: f32 0.9 - the alpha decays by this in the hidden state */
#define GAME_PREDICE_TINT_DIV                  0x805839FCu   /* r2-0x3944: f32 255.0 - the sprite bytes -> [0, 1] floats */
#define GAME_PREDICE_MAGIC                     0x8041F480u   /* f64: the 0x4330-signed magic constant (2^52 + 2^31) this band subtracts */
#define PREDICE_PANEL_K_STEP                   0x80583A00u   /* r2-0x3940: f32 57  - the +707 x f0 term */
#define PREDICE_PANEL_K_BASE                   0x80583A04u   /* r2-0x393C: f32 120 - the +44 x const term */
#define PREDICE_PANEL_K_SLOPE                  0x80583A08u   /* r2-0x3938: f32 0.5 - the negative x f0 term */
#define PREDICE_PANEL_K_MULT                   0x80583A0Cu   /* r2-0x3934: f32 55  - the +706 x f0 term */
#define PREDICE_PANEL_K_TOP                    0x80583A14u   /* r2-0x392C: f32 650 - the node height (FLAGGED: rows, not y) */
#define PREDICE_PANEL_K_PIPE                   0x80583A18u   /* r2-0x3928: f32 320 - the panel g term */
#define PREDICE_PANEL_K_GROW                   0x80583A1Cu   /* r2-0x3924: f32 350 - the +708 x f0 term */

/* ---- the battle player's per-card state record (state.c) ---- */
#define PSO3_CardRef_ToCardId                  0x801E9C00u
#define PSO3_Battle_GetCardRecordForPlayer     0x801E97F0u
#define PSO3_Battle_GetPlayerBlock38           0x8022C75Cu
#define PSO3_Card_SetHighNibble                0x801E9B30u
#define PSO3_GetBattleController4414           0x8022B82Cu
#define PSO3_Card_GetMovePoints                0x8027469Cu
#define PSO3_Table_ContainsSortedId            0x802308C4u
#define PSO3_AssistList_GetCountGlobal         0x8022BAE8u   /* (player): rebuilds the global assist list, returns its count */
#define PSO3_AssistList_GetEffectCodeAtGlobal  0x8022BAC0u
#define PSO3_Bits_ScanForward                  0x801E9D6Cu
#define PSO3_BattleSlotTable_Get               0x801E51F8u
#define GAME_CARDSTATE_LIVE_BITS               0x8046DA78u   /* 27 x {s32 status code, u32 state bit, u32 needs a positive value}: live status -> state bit */
#define GAME_CARDSTATE_RECORD_BITS             0x8046DA48u   /* 4 x the same shape: a card record's own ability codes -> state bit */
#define CARDSTATE_SIZE                         0x4C          /* the caller (0x801ECB48 loop) lays 16 per player */
#define CARDSTATE_PLAYER                       0x00          /* s8 */
#define CARDSTATE_KIND                         0x01          /* s8: 0, 1..6, 7..14, 0xF = the Story Character */
#define CARDSTATE_TYPE                         0x04          /* s16 = (s8) record +0x44 */
#define CARDSTATE_CARD_ID                      0x06          /* u16 = record +0 */
#define CARDSTATE_CARD_REF                     0x08          /* s16 */
#define CARDSTATE_FLAGS                        0x24          /* u32 */
#define CARDSTATE_BITS                         0x28          /* u32: status / assist state bits */
#define CARDSTATE_VALUES                       0x2C          /* s8 per state bit (indexed by the bit number) */
#define PLAYER_BLOCK_STRIDE                    0x175C        /* the battle player object's per-player block */

#define PSO3_CardSlotRec_Get                   0x801EF58Cu
#define PSO3_CardTable_FindNodeById            0x8023D5FCu
#define PSO3_CardTable_GetRecordById           0x8023D5C8u
#define PSO3_Card_DecodeId                     0x801E9B54u
#define PSO3_ActionPool_GetInstance            0x80217294u

#endif
