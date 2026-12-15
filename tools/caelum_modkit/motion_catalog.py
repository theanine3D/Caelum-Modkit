"""Player and story-character motions: PlyMotionData.rlc and the game's motion-set tables.

From the game code (decompiles; names in ghidra_scripts/ApplyPsoNames.txt):
- ``PSO3_PlayerSystem_Init`` opens "PlyMotionData.rlc" (``PlyMotionData_Open`` 0x80195CC4); the 1.9 MB
  PlyMotionData.rel next to it is never named by the code. The .rlc is "RelChunkVer0.20": u32 chunk count at +0x10,
  header size +0x14, data start +0x18, then {u32 offset, u32 size} per chunk (``PlyMotionData_GetChunk`` 0x80195B48,
  at most 600, ``_MaxChunks``). A chunk is {u32 decoded size, u32 key, V2-encrypted PRS}
  (``Blob_DecryptDecompress`` 0x8004CDC0, into a 0x4000-byte slot) and decodes to a REL holding one motion
  (``RelFile_ApplyAndDestroy``): footer u32 slot -> u32 table offset -> {u32, u32 motion offset} entries; motion =
  {u32 per-bone table, u32 frame count, u16 type, u16 interpolation}, 64 bones, position + euler (pso_ep3_motion.md).
- Motion sets (``PlyMotionSet_LoadMotions`` 0x8019583C: list = vtable +0x20 (row, variant), count = vtable +0x12C):
  lobby (mode 0) 56 motions, table 0x80469630, two rows loaded for every player (``PlyMotionSet_Lobby_LoadForPlayer``
  0x801B51DC; the row is the interactive mode, ``TPlayerMotionCtrlA_GetMotionTableForMode``); field (mode 1) 16
  motions, table 0x80466270 [class group 0-5][weapon motion kind 0-18] (``PlyMotionSet_Field_ClassMotionTableB``
  0x80195374; kind = ``TObjPlayer_GetWeaponMotionKind`` 0x800E8D20); battle (mode 2) 6 motions, table 0x80485E28, two
  rows loaded for every player (``PlyMotionSet_Battle_LoadForPlayer`` 0x802ED438). Counts: ``GetMotionCount`` 0x8019572C.
- Class -> field class group: ``TObjPlayer_SetControllerVoiceSetByClass`` 0x800D2454 (classes 0,2,3,4,7 -> 0; 1,5,8 ->
  1; 6 -> 2; 10 -> 3; 9 -> 4; 11 -> 5).
"""
import hashlib
import struct

from .formats import FormatError

LIBRARY = 'PlyMotionData.rlc'
MAGIC = b'RelChunkVer0.20\0'
MAX_CHUNKS = 600            # PlyMotionData_CopyDir refuses >= 600
SLOT_BYTES = 0x4000         # LoadOneMotion's decode capacity
SETS = (('lobby', 0x80469630, 56, 2), ('field', 0x80466270, 16, 6), ('battle', 0x80485E28, 6, 2))
# The same three tables in the USA and Japan builds (disc-id region letter): found by following the pointers back from
# PAL's motion lists (temp/region_parity_1214/locate_motion.py); every list holds the same chunk numbers as PAL.
REGION_TABLES = {'P': {'lobby': 0x80469630, 'field': 0x80466270, 'battle': 0x80485E28},
                 'E': {'lobby': 0x80467278, 'field': 0x80463EB8, 'battle': 0x80483A50},
                 'J': {'lobby': 0x804666C0, 'field': 0x80463300, 'battle': 0x80482D18}}
VARIANTS = 19               # CheckAtLeast19: weapon motion kinds
CLASS_GROUP = {0: 0, 2: 0, 3: 0, 4: 0, 7: 0, 1: 1, 5: 1, 8: 1, 6: 2, 10: 3, 9: 4, 11: 5}
TYPES = {1: 'position', 2: 'euler', 4: 'scale', 0x2000: 'quaternion'}


def is_library(asset):
    return asset.get('depth', 0) == 0 and asset['name'].rsplit('/', 1)[-1].lower() == LIBRARY.lower()


def directory(data):
    """[(offset, size)] of the chunks."""
    if data[:16] != MAGIC or len(data) < 0x20:raise FormatError('Not a RelChunkVer0.20 file')
    count, header, start = struct.unpack_from('>III', data, 0x10)
    if not 0 < count < MAX_CHUNKS or header != 0x20 or start != 0x20 + count * 8:raise FormatError('Unexpected RelChunk header')
    out = []
    for i in range(count):
        offset, size = struct.unpack_from('>II', data, 0x20 + i * 8)
        if offset < start or offset + size > len(data):raise FormatError(f'Chunk {i} outside the file')
        out.append((offset, size))
    return out


def decode_chunk(raw):
    """The chunk's REL (V2 decrypt + PRS, as Blob_DecryptDecompress)."""
    from .formats import prs_decode
    from .scan_codec import v2
    if len(raw) < 8:raise FormatError('Truncated motion chunk')
    expected, key = struct.unpack_from('>II', raw)
    if not 0 < expected <= SLOT_BYTES:raise FormatError('Motion chunk larger than the game\'s 0x4000-byte slot')
    data, _ = prs_decode(v2(raw[8:], key))
    if len(data) != expected:raise FormatError('Motion chunk size mismatch')
    return data


def motion_header(rel):
    """{frames, type, channels, bones, interpolation} of the one motion in a chunk REL."""
    n = len(rel)
    if n < 0x20 or n % 4:raise FormatError('Motion REL size')
    slot = struct.unpack_from('>I', rel, n - 16)[0]
    if not 0x20 < slot <= n - 16:raise FormatError('Motion REL footer')
    table = struct.unpack_from('>I', rel, slot)[0]
    if not 0 < table < slot:raise FormatError('Motion REL table')
    motion = struct.unpack_from('>I', rel, table + 4)[0]
    if not 0 < motion <= n - 12:raise FormatError('Motion REL entry')
    mdata, frames, kind, interp = struct.unpack_from('>IIHH', rel, motion)
    channels = [name for bit, name in sorted(TYPES.items()) if kind & bit]
    bones = (motion - mdata) // (len(channels) * 8) if channels and motion > mdata else 0
    return {'frames': frames, 'type': kind, 'channels': channels, 'bones': bones, 'interpolation': interp}


def sets_for(report):
    """The motion-set tables of the disc's build: Episode III PAL (SETS), or an Episode I&II build's lobby and field
    tables (game_profiles.json tables.motion_sets, found by temp/ep12_phase7_1113/find_motion_tables.py: the same
    motion lists as Episode III PAL, byte for byte; there is no card-battle set). None when the build has none known."""
    from . import game_profiles
    if game_profiles.is_ep12(report):
        identity = report['identity']
        row = game_profiles.build_for(identity.get('disc_id'), identity.get('revision'), identity.get('dol_sha256'))
        found = (row or {}).get('tables', {}).get('motion_sets')
        if found is None:
            from . import ep12_tables
            found = (ep12_tables.for_report(report) or {}).get('motion_sets')
        if not found:
            return None
        by_name = {name: (count, rows) for name, _, count, rows in SETS}
        return tuple((name, int(found[name], 16), *by_name[name]) for name in ('lobby', 'field'))
    found = REGION_TABLES.get(str(report['identity'].get('disc_id', ''))[3:4])
    if found is None:
        return None
    return tuple((name, found[name], count, rows) for name, _, count, rows in SETS)


def tables(dol_memory, sets=SETS):
    """{chunk: [(set, row, variant, slot)]} from the motion-set tables."""
    def u32(address):
        return struct.unpack_from('>I', dol_memory, address - 0x80000000)[0]
    uses = {}
    for name, table, count, rows in sets:
        for row in range(rows):
            per_row = u32(table + row * 4)
            for variant in range(VARIANTS):
                motions = u32(per_row + variant * 4)
                for slot in range(count):
                    uses.setdefault(u32(motions + slot * 4), []).append((name, row, variant, slot))
    return uses


def build(report):
    """The motion library: one entry per chunk with its header and its uses in the game's motion sets."""
    from .catalog import resolve
    from .character_catalog import GameDol, find_root
    sets = sets_for(report)
    if sets is None:
        raise FormatError('No player motion tables are known for this disc\'s build')
    library = next((a for a in report['assets'] if is_library(a)), None)
    if library is None:raise FormatError(f'{LIBRARY} is not on this disc')
    data = resolve(report, library['id'])
    uses = tables(GameDol(resolve(report, find_root(report, 'PsoV3.dol')['id'])).image(), sets)
    motions = []
    for index, (offset, size) in enumerate(directory(data)):
        raw = data[offset:offset + size]
        entry = {'chunk': index, 'offset': offset, 'size': size, 'sha256': hashlib.sha256(raw).hexdigest(),
                 'uses': sorted(uses.get(index, []))}
        try:
            entry.update(motion_header(decode_chunk(raw)))
        except FormatError as error:
            entry['error'] = str(error)
        motions.append(entry)
    unknown = sorted(c for c in uses if not 0 <= c < len(motions))
    if unknown:raise FormatError(f'Motion tables name chunks the library does not have: {unknown[:6]}')
    return {'library': library['id'], 'motions': motions}


def groups_for(class_index):
    return CLASS_GROUP.get(class_index)


def character_motions(catalog, class_index):
    """Chunk numbers a player-class character plays: its class group's field motions (every weapon kind) and the
    lobby and battle motions every player loads."""
    group = groups_for(class_index)
    out = []
    for m in catalog['motions']:
        if any(s in ('lobby', 'battle') or (s == 'field' and row == group) for s, row, _, _ in m['uses']):
            out.append(m['chunk'])
    return out


def use_text(uses):
    """Short description of where a motion is used."""
    if not uses:return 'not in the player motion tables (another part of the game may play it)'
    parts = []
    by = {}
    for s, row, variant, slot in uses:by.setdefault((s, row, slot), set()).add(variant)
    for (s, row, slot), variants in sorted(by.items()):
        if s == 'field':
            kinds = sorted(variants)
            span = 'all weapon kinds' if len(kinds) == VARIANTS else 'weapon kind' + ('s ' if len(kinds) > 1 else ' ') + _ranges(kinds)
            parts.append(f'field slot {slot}, class group {row}, {span}')
        else:
            parts.append(f'{s} slot {slot} ({"interactive" if row else "standard"} list)')
    return '; '.join(parts)


def _ranges(values):
    out, start = [], None
    for i, v in enumerate(values):
        if start is None:start = v
        if i + 1 == len(values) or values[i + 1] != v + 1:
            out.append(str(start) if start == v else f'{start}-{v}');start = None
    return ', '.join(out)


def title(m):
    """List label of a motion."""
    sets = sorted({s for s, _, _, _ in m['uses']})
    where = '/'.join(sets) if sets else 'unlisted'
    return f'PlyMotionData #{m["chunk"]:03d} ({where})'


def action_name(m, class_index=None):
    """A short, unique animation name for a character's export (Blender keeps 63 characters): the chunk and where the
    character plays it (its own class group's field slot / weapon kinds, else lobby / battle)."""
    group = groups_for(class_index) if class_index is not None else None
    mine = [u for u in m['uses'] if u[0] != 'field' or group is None or u[1] == group]
    text = use_text(mine or m['uses']).split(';')[0].replace(', class group ' + str(group), '') if (mine or m['uses']) else 'unlisted'
    return f'#{m["chunk"]:03d} {text}'[:63]


def export_motions(report, catalog, class_index, decode):
    """[{name, source, motion}] for character_gltf.export: the character's motions (character_motions), decoded with
    decode(rel) (character_motion.decode)."""
    from .character_assembly import current
    data = current(report, catalog['library'])   # the project's edited library inside an export baseline
    chunks = directory(data)
    out, names = [], set()
    for chunk in character_motions(catalog, class_index):
        m = catalog['motions'][chunk]
        name = action_name(m, class_index)
        while name in names:name = name[:60] + '+'
        names.add(name)
        offset, size = chunks[chunk];raw = data[offset:offset + size]
        out.append({'name': name, 'source': {'library': LIBRARY, 'chunk': chunk, 'sha256': hashlib.sha256(raw).hexdigest()},
                    'motion': decode(decode_chunk(raw))})
    return out


# ---- town NPC motions ----
# PSO3_NpcTownMotion_Load 0x800A6C28 loads "PlyMotionNpcTown.cpt" (File_LoadDecryptCached: {size, key, V2 PRS} of a
# motion REL with four motions; PlyMotionNpcTown.rel is named by no code). The NPC classes' constructors give it to
# TObjEnemyBase_SetMotionSet with their own per-motion settings: TNpcGroupA_Ctor 0x800A6EC4 (table 0x803EB798),
# TNpcGroupB_Ctor 0x800A8168 (0x803EB9E0), TObjNpcHFW00_BaseCtor 0x800A7CC4 (0x803EB950); their callers (xrefs) below.
# The walking mekas take their motions from their own BML (TObjNpcWalkingMeka_*_Ctor: BinModel +0x434).
TOWN = 'PlyMotionNpcTown.cpt'
TOWN_GROUPS = {
    'A': ('TObjNpcARW00', 'TObjNpcFemaleBase', 'TObjNpcFemaleChild', 'TObjNpcFemaleDwarf', 'TObjNpcFemaleFat',
          'TObjNpcFemaleMacho', 'TObjNpcFemaleOld', 'TObjNpcFemaleTall', 'TObjNpcNFW00', 'TObjNpcNHW00', 'TObjNpcSecretaryBase'),
    'B': ('TObjNpcHHM00', 'TObjNpcMaleBase', 'TObjNpcMaleChild', 'TObjNpcMaleDwarf', 'TObjNpcMaleFat', 'TObjNpcMaleMacho',
          'TObjNpcMaleOld', 'TObjNpcMaleTall', 'TObjNpcNFM00', 'TObjNpcNFM01', 'TObjNpcSoldierBase', 'TObjNpcSoldierMacho',
          'TObjNpcHeroScientist', 'TObjNpcHeroGovernor', 'TObjNpcHeroAide', 'TObjNpcGovernorBase'),
    'HFW00': ('TObjNpcHFW00',),
}
OWN_BML = ('TObjNpcWalkingMeka_Hero', 'TObjNpcWalkingMeka_Dark')
OWN_BML_FILES = ('bm_obj_npc_meka_walk_hero.bml', 'bm_obj_npc_meka_walk_dark.bml')   # their BMLs (character_catalog)


def town_group(cls):
    return next((g for g, classes in TOWN_GROUPS.items() if cls in classes), None)


def is_town(asset):
    """The decoded town motion REL (the catalog's child of PlyMotionNpcTown.cpt)."""
    return asset['name'].rsplit('/', 1)[-1].lower() == (TOWN + '.decoded').lower()


def town_library(report):
    """{'library': decoded asset id, 'container': .cpt asset id, 'motions': [{index, frames, bones, ...}]}."""
    from .catalog import resolve
    from . import character_motion as cm
    asset = next((a for a in report['assets'][:report['assets_count']] if is_town(a)), None)
    if asset is None:raise FormatError(f'{TOWN} is not on this disc')
    rel = resolve(report, asset['id'])
    motions = []
    for index in range(cm.motion_count(rel)):
        m = cm.decode(rel, index)
        motions.append({'index': index, 'frames': m['frames'], 'bones': len(m['rows']),
                        'keyed': sum(1 for r in m['rows'] if r['pos'] or r['ang'])})
    return {'library': asset['id'], 'container': asset['parent'], 'motions': motions}


def town_title(m):
    return f'Town NPC motion #{m["index"]} ({m["frames"]} frames)'


def town_action_name(m):
    return f'Town #{m["index"]} ({m["frames"]} frames)'


def export_town_motions(report, town, decode):
    """[{name, source, motion}] of the four town motions, read through the export baseline."""
    from .character_assembly import current
    rel = current(report, town['library'])
    return [{'name': town_action_name(m), 'source': {'library': TOWN, 'index': m['index']}, 'motion': decode(rel, m['index'])}
            for m in town['motions']]


# ---- an NPC's own motions (the walking mekas) ----
# TObjNpcWalkingMeka_*_Ctor: TBinModel_LoadByName of bm_obj_npc_meka_walk_<side>.bml; the BML's ".njm" members load in
# archive order into the motion list (TBinModel_CtorLoadLists, +0x434) that SetMotionSet receives: stop = 0, walk = 1.


def own_motions(report, npc):
    """[{'asset', 'index', 'name', 'frames'}] of the NMDM motions in the NPC's own BML (walking mekas), in archive order."""
    from .catalog import resolve
    from . import character_motion as cm
    if npc.get('cls') not in OWN_BML or npc.get('model_asset') is None:return []
    parent = report['assets'][npc['model_asset']]['parent']
    members = sorted((a for a in report['assets'][:report['assets_count']] if a['parent'] == parent and a['kind'] == 'Ninja motion'),
                     key=lambda a: a['locator'][-1].get('ordinal', 0))
    out = []
    for index, a in enumerate(members):
        out.append({'asset': a['id'], 'index': index, 'name': a['name'], 'frames': cm.decode_nmdm(resolve(report, a['id']))['frames']})
    return out


def own_action_name(m):
    return f'Meka #{m["index"]} {m["name"].rsplit(".", 1)[0]} ({m["frames"]} frames)'[:63]


def export_own_motions(report, npc, decode_nmdm):
    from .character_assembly import current
    return [{'name': own_action_name(m), 'source': {'library': 'bml', 'member': m['asset'], 'index': m['index']},
             'motion': decode_nmdm(current(report, m['asset']))} for m in own_motions(report, npc)]
