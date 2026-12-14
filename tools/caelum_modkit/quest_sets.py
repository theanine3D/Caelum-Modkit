"""Placement sets: which NPCs and objects a story chapter, lobby or stage puts where.

Files (all little-endian on disc, swapped field by field when loaded):
  NPC sets     ``*_e.dat`` (story chapters ``Scenario/snr_*/map_city_scenario_[hd]_NNN_e.dat``) — 0x48-byte records
  object sets  ``*_o.dat`` / ``SET/map_*o.dat`` / ``*d.dat`` — 0x44-byte records

Every field below comes from the game's own code (PAL PsoV3.dol, names in ghidra_scripts/ApplyPsoNames.txt):

  * loaders ``PSO3_Set_LoadEnemyDat`` 0x80122D48 / ``PSO3_Set_LoadObjectDat`` build ``<set>e.dat`` / ``<set>o.dat``;
  * the retail map editors ``TGroupEnemySetEditor`` / ``TGroupSetEditor`` read the files record by record
    (``PSO3_EnemySetEditor_Command_Load`` 0x80054AFC: 0x48 bytes, group transform on +0x14 position and +0x20
    angles; ``PSO3_SetEditor_Command_Load`` 0x80057288: 0x44 bytes, +0x10 position, +0x1C angles) and print each
    field with its label (``EnemySetEditor_Row*`` 0x800553DC-0x80055AF0 on an entry copy at editor +0xB4:
    ID NUM +6, POS +0x14, ANG +0x20, WORK 1-5 +0x2C, TYPE +0x40, ID +0x42; ``SetEditor_Row*`` 0x80057CB0-0x8005810C
    on a copy at +0xAC: POS +0x10, ANG +0x1C, SCL +0x28, WORK 1-3 +0x34);
  * spawning ``PSO3_SetData_IterateEnemySets`` 0x801248BC / ``PSO3_SetData_DispatchObjectSets`` 0x80124B48 skip
    records whose +2 flags have bit 1, 2 or 8, match block +0xC and wave (+0xE NPCs, +0xA objects), and pick the
    class by the type at +0 from the per-area tables 0x80438CE0 (NPCs) / 0x804502F8 (objects): quest_types.json;
  * per-class meanings of WORK/ANG fields are the classes' editor help (``*_EditorFieldHelp``), e.g.
    ``PSO3_TObjNpcBase_EditorFieldHelp`` 0x800A570C: WORK 2 DISP ON FLAG NO, WORK 3 DISP OFF FLAG NO,
    WORK 4 OBJECT NUMBER, WORK 5 MESSAGE LABEL (flag numbers from 1000 select the second flag set,
    constant r2-0x6DC0 = 1000.0); scientists/aides/enemy NPCs read ANG X as MODEL / TEXTURE / ENEMY NUMBER.

The loader rewrites +2 (cleared), +4 (sequential slot) and NPC +0xA / object +8 (0x1000+n / 0x4000+n ids) through
``PSO3_EnemySet_AssignIds`` 0x80122FA4 / ``PSO3_ObjectSet_AssignIds`` 0x80123074; NPC ID NUM (+6) below 1 is filled
from the class's sub-object count. Those bytes, and the +0x40/+0x44 object pointer, are kept as they are in the file.
"""
import json, math, re, struct
from functools import lru_cache
from pathlib import Path

from .formats import FormatError
from . import units

NPC, OBJECT = 'npc', 'object'
SIZE = {NPC: 0x48, OBJECT: 0x44}
MAX_RECORDS = 0x200          # editors: at most 0x200 entries per set (FindFreeEnemySet / FindFreeObjectSet)
MAX_BYTES = 0x8000           # SetData_LoadObjectAndEnemyDat 0x80122EE0 reads each file into GlobalBuf5270_Alloc(0x8000);
                             # Set_LoadEnemyDat skips a larger file entirely
ANGLE_UNITS = 0x10000        # 0x10000 = 360 degrees
UNITS_PER_METRE = 20   # the import code's scale (units.INTERNAL_UNITS_PER_METRE); files are normalized to it
FLAG_SPLIT = 1000            # TObjNpcBase: flag numbers >= 1000 use the second set (value - 1000)

# (key, offset, struct format, label, editable)
FIELDS = {
    NPC: (('type', 0x00, '<H', 'Class (type)', True), ('flags', 0x02, '<H', 'Runtime flags', False),
          ('state', 0x04, '<h', 'Slot (assigned at load)', False), ('id_num', 0x06, '<H', 'ID NUM (sub-objects; 0 = class default)', True),
          ('block', 0x0C, '<H', 'Block', True), ('wave', 0x0E, '<H', 'Wave', True),
          ('pos', 0x14, '<3f', 'Position', True), ('angle', 0x20, '<3i', 'Angle X/Y/Z', True),
          ('work', 0x2C, '<5f', 'WORK 1-5', True), ('move', 0x40, '<h', 'TYPE (movement)', True),
          ('ident', 0x42, '<h', 'ID', True)),
    OBJECT: (('type', 0x00, '<H', 'Class (type)', True), ('flags', 0x02, '<H', 'Runtime flags', False),
             ('state', 0x04, '<h', 'Slot (assigned at load)', False), ('wave', 0x0A, '<H', 'Wave', True),
             ('block', 0x0C, '<H', 'Block', True), ('pos', 0x10, '<3f', 'Position', True),
             ('angle', 0x1C, '<3i', 'Angle X/Y/Z', True), ('scale', 0x28, '<3f', 'Scale X/Y/Z', True),
             ('work', 0x34, '<3I', 'WORK 1-3', True)),
}

# Per-class field names from the classes' own editor help (row -> field).
NPC_BASE_WORK = ('WORK 1 (wander distance, TYPE 1)', 'Show when flag set (DISP ON FLAG NO)',
                 'Hide when flag set (DISP OFF FLAG NO)', 'Object number', 'Message label (script label)')
CLASS_FIELDS = {
    'TObjNpcHeroScientist': {'angle_x': 'Model number'},
    'TObjNpcHeroAide': {'angle_x': 'Model / texture number'},
    'TObjNpcEnemy': {'angle_x': 'Enemy number', 'angle_z': 'Motion test'},
    'TObjContainerItem': {'scale_x': 'Random item when > 0 (else fixed)', 'work1': 'Item parameter'},
}
# Warps (traced 2026-11-13, pso_ep3_caelum_modkit_warps.md). Two families: map warps move players inside the loaded
# scene (no loading screen) to the point in Scale X/Y/Z, turned to WORK 1; area warps load another area (loading
# screen), the one in WORK 1 unless the class picks its own. Labels follow the games' own editor help
# (Episode III PSO3_TObjMapWarp_EditorFieldHelp 0x800C3CDC / PSO3_TObjAreaWarp_EditorFieldHelp 0x800C3774 and the
# same strings in the Episode I&II executable: "<- DST POS X", "<- AREA NUM : %d", "<- COLOR : BLUE", ...).
_MAP_WARP = {'scale': 'Destination X/Y/Z', 'work1': 'Arrival facing (65536 = 360°)'}
_AREA_WARP = {'work1': 'Destination area number'}
CLASS_FIELDS.update({
    'TObjMapWarp': dict(_MAP_WARP),
    'TObjMapForceWarp': dict(_MAP_WARP, work2='Floor number (shown on arrival)', work3='Hide the floor number (0 = show, 1 = hide)'),
    'TObjAreaWarp': dict(_AREA_WARP),
    'TObjCityAreaWarp': {},
    'TObjWarpLobby': {'work2': 'Hide the beam (0 = shown, 1 = hidden)'},
    # Episode I&II
    'TObjAreaWarpForest': dict(_AREA_WARP, work3='Colour (0 = blue, 1 = red)'),
    'TObjAreaWarpQuest': dict(_AREA_WARP, work3='Keep in battle / challenge mode (0 = removed there)'),
    'TObjAreaWarpEnding': dict(_AREA_WARP, work3='Colour (0 = blue, 1 = red)'),
    'TObjAreaWarpEndingJung': dict(_AREA_WARP, work3='Colour (0 = red, 1 = blue)'),
    'TObjWarpJung': dict(_AREA_WARP),
    'TObjGoalWarpAncient': dict(_AREA_WARP, work3='Start or goal (0 or more = start, negative = goal)'),
    'TObjWarpBoss': {'work2': 'Key ID'},
    'TObjCityMainWarp': {'work2': 'Destination list (0 = normal, 1 = VR, 2 = Control Center)'},
    'TObjCityMainWarpChallenge': {'work1': 'Next stage number', 'work2': 'Key ID'},
    'TObjCityMapWarp': dict(_MAP_WARP, work2='Model type', work3='Sign text (0 = Governor, 1 = City, 2 = Lab)'),
    'TObjLaboMapWarp': dict(_MAP_WARP, work2='Model type', work3='Sign text (0 = Governor, 1 = City, 2 = Lab)'),
    'TObjMapWarpAncient': dict(_MAP_WARP, work2='One way (negative = one way, 0 or more = both ways)'),
})
# City counters (traced 2026-11-14, pso_ep3_caelum_modkit_shop_generator.md): TShopGenerator reads only WORK 1, the
# counter type 0..13 (ctor 0x8012DB70 deletes the object outside it); PSO3_TShopGenerator_Update 0x8012D7D4 opens
# entry WORK 1 of the table 0x804563B8 ({name, init, term, create, busy} x 14) when the player is within 20 units,
# faces it and presses A (PSO3_TShopGenerator_CheckRangeAndFacing 0x8012D5F4, Pad_IsPressed mask 4).
SHOP_TYPES = {0: 'DUMMY0: nothing opens', 1: 'DUMMY1: nothing opens', 2: 'DUMMY2: nothing opens', 3: 'DUMMY3: nothing opens',
              4: 'DUMMY4: nothing opens', 5: 'DUMMY5: nothing opens', 6: 'DUMMY6: nothing opens', 7: 'CARDEDIT: deck editor',
              8: 'COUNTER_A: battle counter', 9: 'CARD TRADE L: card trade, left seat', 10: 'CARD TRADE R: card trade, right seat',
              11: 'CARD AUCTION: card auction', 12: 'COUNTER_B: battle counter, second group', 13: 'GACHAGACHA: card gacha'}
CLASS_FIELDS['TShopGenerator'] = {'work1': 'Counter type (0-13)'}
CLASS_VALUES = {'TShopGenerator': {'work1': SHOP_TYPES}}   # names of a field's values (form, details)
# NPC TYPE (movement) and Wave: what a value does (TObjNpcBase_Update 800A6A3C state handlers; EnemySet_SpawnWave
# 80124A24; Help > Quests > NPC Parameters). (value -> meaning, meaning of any other value)
NPC_VALUES = {'move': ({0: 'Stands still', 1: 'Wanders up to WORK 1 units from its place', 2: 'Built-in route WORK 1 (fits no Episode III city)', 3: 'Built-in route with stops (fits no Episode III city)'}, 'Treated as 0 (stands still)'),
              'wave': ({0: 'Created when the area loads'}, 'Only created by a script (construct_delayed_enemy)')}
_SAME_SCENE = ('Moves the player inside this scene, with no loading screen, to Destination X/Y/Z (Scale X/Y/Z, world '
               'position in game units) turned to the arrival facing (WORK 1). ')
_OTHER_AREA = 'Loads another area (loading screen): the area number in WORK 1. '
# What each class does, for the editor and the details (plain words; the evidence is in the warps document).
CLASS_NOTES = {
    'TObjMapWarp': _SAME_SCENE + 'Up to four players arrive side by side.',
    'TObjMapForceWarp': _SAME_SCENE + ('On arrival it shows the floor number in WORK 2 unless WORK 3 is 1. Episode II\'s '
                                       'Control Tower teleporters (Episode I&II Plus quests 27-29); Episode III never '
                                       'places it. Caelum makes it available in cities and lobbies, including custom lobbies. '
                                       'It has no visible model; add a separate decoration if needed.'),
    'TShopGenerator': ('City counter: when the player stands within 20 units (2 m) of it, faces it and presses A, it '
                       'opens the counter WORK 1 names: 7 deck editor, 8 battle counter (12 a second battle counter '
                       'group), 9 / 10 the two seats of the card trade, 11 card auction, 13 card gacha; 0-6 open '
                       'nothing. Other values remove it. Its model is a separate object; Scale, angles and WORK 2-3 '
                       'are not read.'),
    'TObjAreaWarp': _OTHER_AREA,
    'TObjCityAreaWarp': ('Takes the player to the lobby (loading screen; Episode III: the card lobby). The destination is '
                         'fixed by the game (area 15); its own settings are not read.'),
    'TObjWarpLobby': ('Lobby teleporter: opens the list of lobbies and moves the player to the chosen one (loading '
                      'screen). The destination is picked in that list, not in the placement.'),
    'TObjCardCityMapWarpVariant0': 'Decoration: the animated warp pad model of the city. It does not move anyone.',
    'TObjCardCityMapWarpVariant1': 'Decoration: the animated warp pad model of the city. It does not move anyone.',
    'TObjCardCityMapWarpVariant2': 'Decoration: the animated warp pad model of the city. It does not move anyone.',
    'TObjCityWarpOff': 'Decoration: a switched-off warp pad model. It does not move anyone.',
    'TObjAreaWarpForest': _OTHER_AREA + 'WORK 3 is the colour; in battle and challenge mode blue warps (0) are removed.',
    'TObjAreaWarpQuest': _OTHER_AREA + 'In battle and challenge mode it is removed unless WORK 3 is 1.',
    'TObjAreaWarpEnding': _OTHER_AREA + 'WORK 3 is the colour.',
    'TObjAreaWarpEndingJung': _OTHER_AREA + 'WORK 3 is the colour.',
    'TObjWarpJung': _OTHER_AREA,
    'TObjGoalWarpAncient': _OTHER_AREA + 'WORK 3 marks it as a start (0 or more) or goal (negative) warp.',
    'TObjWarpBoss': ('Boss teleporter: loads the next stage, which the game chooses itself (loading screen); WORK 1 is '
                     'not read. WORK 2 is the key ID the editor shows.'),
    'TObjCityMainWarp': ('Main teleporter of the city: opens the destination menu and loads the chosen area (loading '
                         'screen). WORK 2 picks the menu: 0 = normal areas, 1 = VR, 2 = Control Center.'),
    'TObjWarpJungMain': ('Main teleporter of the Central Control Area: it replaces the same menu functions as the city\'s '
                         'main teleporter (destination menu, loading screen).'),
    'TObjCityMainWarpChallenge': 'Challenge mode teleporter: loads stage WORK 1 (loading screen); WORK 2 is the key ID.',
    'TObjCityMapWarp': _SAME_SCENE + 'WORK 2 picks its model, WORK 3 its sign (Governor, City or Lab).',
    'TObjLaboMapWarp': _SAME_SCENE + 'WORK 2 picks its model, WORK 3 its sign (Governor, City or Lab).',
    'TObjMapWarpAncient': _SAME_SCENE + 'A negative WORK 2 makes it one way.',
    'TObjCityDoor_Warp': 'A door (the one in front of the teleporter room). It opens and closes; it does not warp.',
}
CLASS_NOTES = {k: v.strip() for k, v in CLASS_NOTES.items()}
# What the generic fields of a record mean (the editor's field help): (field, whole sentence shown).
FIELD_HELP = (
    ('Block / Wave', 'Block / Wave: The spawn group of the record. The game creates the records of one Block and Wave together '
                     '(cities and lobbies: Block 0, Wave 0 at load); a quest script can create a later group with '
                     'construct_delayed_object (opcode 0x8A) or construct_delayed_enemy (0x8B). Keep the stock values '
                     'unless a script spawns the group.'),
    ('Scale X/Y/Z', 'Scale X/Y/Z: Three numbers each object class reads its own way: the size for most models, the destination '
                    'point for map warps.'),
    ('WORK 1-3', 'WORK 1-3: Settings each class reads its own way. Named ones are explained by their label; the others are '
                 'shown as the game stores them (hexadecimal).'),
    ('Angle X / Angle Z', 'Angle X / Angle Z: Extra angles; most classes ignore them, some read them as a model or texture number.'),
)


def class_note(cls):
    """What a class does, in plain words, or None."""
    return CLASS_NOTES.get(cls or '')


FIELD_HELP_CLASS = {   # the same fields, said for a class that names them
    'scale': 'Scale X/Y/Z: this class reads them as the destination point (Destination X/Y/Z, world position in game units).',
    'scale_x': 'Scale X/Y/Z: this class reads Scale X as named above; Scale Y and Z are shown as stored.',
    'work': 'WORK 1-3: this class reads the named ones as their labels say; the others are shown as the game stores them (hexadecimal).',
    'work_none': 'WORK 1-3: this class gives them no names; they are shown as the game stores them (hexadecimal).',
    'angle': 'Angle X / Angle Z: this class reads them as named above.',
}


def field_help(kind, cls):
    """The field help lines for a record of this class (the Edit Placements form's "About these fields")."""
    fields = CLASS_FIELDS.get(cls or '', {});generic = dict(FIELD_HELP);lines = [generic['Block / Wave']]
    if kind == OBJECT:
        lines.append(FIELD_HELP_CLASS['scale'] if 'scale' in fields else FIELD_HELP_CLASS['scale_x'] if 'scale_x' in fields
                     else generic['Scale X/Y/Z'])
        lines.append(FIELD_HELP_CLASS['work'] if any(k.startswith('work') for k in fields) else FIELD_HELP_CLASS['work_none'])
    lines.append(FIELD_HELP_CLASS['angle'] if 'angle_x' in fields or 'angle_z' in fields else generic['Angle X / Angle Z'])
    return lines


@lru_cache(None)
def types():
    return json.loads(Path(__file__).with_name('quest_types.json').read_text(encoding='utf-8'))


@lru_cache(None)
def types_ep12():
    """Episode I&II type tables (quest_types_ep12.json): objects from each build's per-area object table, enemy /
    NPC names from newserv; area keys 'ep12:<area>' (Episode 1 0..17, Episode 2 18..35)."""
    return json.loads(Path(__file__).with_name('quest_types_ep12.json').read_text(encoding='utf-8'))


@lru_cache(None)
def episode3_classes():
    t = types();return frozenset(e['class'] for kind in ('npcs', 'objects') for area in t[kind].values() for e in area.values())


# Episode I&II set files are named without a folder (GSL members, e.g. map_forest01_00e.dat, map_cave01_00_01o.dat,
# map_jungle01_offe.dat, map_boss02jmo.dat); no Episode III file has such a name.
EP12_SET = re.compile(r'(map_[a-z]+\d*)[a-z0-9_]*?(e|o)(_c1|_d)?\.dat')


def kind_of(name):
    """NPC or object set from the file name the game builds (e.dat / o.dat / d.dat), else None."""
    low = name.lower().rsplit('/', 1)[-1]
    if not low.endswith('.dat'):return None
    if re.fullmatch(r'(map_city\d{2}|[nr]_map_\d+|mapman)d\.dat', low):return OBJECT
    if '/' not in name:
        m = EP12_SET.fullmatch(low)
        return (NPC if m.group(2) == 'e' else OBJECT) if m else None
    if low.endswith('e.dat') and name.lower().startswith(('scenario/', 'set/')):return NPC
    if re.search(r'(o|o_c1|o_d|d|ad)\.dat$', low) and ('scenario' in name.lower() or name.lower().startswith(('set/', 'scene/'))):
        return OBJECT
    return None


def is_set(asset):
    steps = asset.get('locator') or [{}]
    member = asset.get('depth', 0) == 1 and len(steps) == 2 and steps[1].get('container') == 'gsl'   # Episode I&II
    return (asset.get('depth', 0) == 0 or member) and kind_of(asset['name']) is not None and asset.get('size', 0) % SIZE[kind_of(asset['name'])] == 0


def area_of(name, kind, type_ids, report=None):
    """Area whose class table the set uses: story/battle city 0, lobbies 15, else the only table holding every type.
    Episode I&II sets: the area of the map name ('ep12:N'); their lobby sets (SET/map_lobby_*o.dat) carry the same names
    as Episode III's, so pass the report to tell them apart."""
    low = name.lower()
    base = low.rsplit('/', 1)[-1]
    ep12 = '/' not in name
    if not ep12 and report is not None:
        from . import game_profiles
        ep12 = game_profiles.is_ep12(report)
    if ep12 and EP12_SET.fullmatch(base):   # Episode I&II: the area of the set's map name
        area = types_ep12()['files'].get(EP12_SET.fullmatch(base).group(1))
        return None if area is None else f'ep12:{area}'
    if low.startswith('scenario/') or re.fullmatch(r'(?:scene/)?map_city\d{2}d\.dat', low):return '0'
    if low.startswith('set/map_') and 'lobby' in low:return '15'
    table = types()['npcs' if kind == NPC else 'objects']
    fits = [area for area, t in table.items() if {str(x) for x in type_ids} <= set(t)]
    return fits[0] if len(fits) == 1 else (fits[0] if fits else None)


def class_of(kind, area, type_id):
    if area and area.startswith('ep12:'):
        entry = types_ep12()['npcs' if kind == NPC else 'objects'].get(area[5:], {}).get(str(type_id))
        return entry['class'] if entry else None
    entry = (types()['npcs' if kind == NPC else 'objects'].get(area or '', {})).get(str(type_id))
    return entry['class'] if entry else None


# New NPCs of the open project by slot type id (npc_pool.publish_names): shown in place of the slot class's name.
CUSTOM_NAMES = {}


def friendly(class_name, type_id):
    if class_name == 'TObjStendGlassLobby':return 'Stained Glass Lobby'
    if class_name == 'TObjLobbyMain_New':return 'Seasonal Decoration Slot'
    # type 387 only (areas 1 and 15): one pigeon or crow on a flight path (TObjPathObj_CreateRandomAlt2 8019BB4C)
    if class_name == 'TObjPathObjRandomAlt2_2':return 'Bird'
    if class_name == 'TObjButterflyLobby':return 'Butterfly'   # type 388 (TObjButterflyLobby_Ctor 801D0490)
    if class_name and type_id in CUSTOM_NAMES and class_name.startswith('TObjNpc'):
        return f'New NPC: {CUSTOM_NAMES[type_id]}'
    if not class_name:return f'Unknown type {type_id:#x}'
    if class_name.startswith(('Object type 0x', 'Enemy type 0x')):return class_name   # unnamed: no word splitting ("0x 8")
    name = re.sub(r'^(TObj|TO|T)', '', class_name).replace('_', ' ')
    name = re.sub(r'(?<=[a-z])(?=[A-Z0-9])|(?<=[0-9])(?=[A-Z])', ' ', name)
    name = name.replace('Npc ', 'NPC: ')
    if class_name in episode3_classes():   # the Episode III factions; Episode I&II 'Dark' classes are not Arkz
        name = name.replace('Hero ', 'Hunters ').replace('Dark', 'Arkz')
    return re.sub(r'\s+', ' ', name).strip()


def parse(data, kind):
    size = SIZE[kind]
    if len(data) % size:raise FormatError(f'Placement set size {len(data)} is not a multiple of 0x{size:X}')
    if len(data) // size > MAX_RECORDS:raise FormatError(f'Placement set has more than {MAX_RECORDS} records')
    out = []
    for index in range(len(data) // size):
        raw = data[index * size:(index + 1) * size];record = {'index': index, 'raw': raw}
        for key, offset, fmt, _, _ in FIELDS[kind]:
            value = struct.unpack_from(fmt, raw, offset)
            record[key] = value[0] if len(value) == 1 else list(value)
        out.append(record)
    return out


def build(records, kind):
    """Bytes for records; every byte not named in FIELDS (and every unchanged field) stays as read."""
    if len(records) > MAX_RECORDS or len(records) * SIZE[kind] > MAX_BYTES:
        raise FormatError(f'At most {min(MAX_RECORDS, MAX_BYTES // SIZE[kind])} placements per set (the game loads at most 0x{MAX_BYTES:X} bytes)')
    out = bytearray()
    for record in records:
        raw = bytearray(record.get('raw') or bytes(SIZE[kind]))
        if len(raw) != SIZE[kind]:raise FormatError('Invalid placement record length')
        for key, offset, fmt, label, _ in FIELDS[kind]:
            value = record[key];values = value if isinstance(value, (list, tuple)) else [value]
            if 'f' in fmt and any(not isinstance(v, (int, float)) or not math.isfinite(v) for v in values):
                raise FormatError(f'Placement {record.get("index")}: {label} must be finite numbers')
            try:struct.pack_into(fmt, raw, offset, *values)
            except struct.error as error:raise FormatError(f'Placement {record.get("index")}: {label} out of range ({error})')
        out += raw
    return bytes(out)


# Copy / Paste in the Placements window: every editable field below Class (position, angles, WORK, scale or movement /
# ID fields, block, wave) as one line of JSON, the values exactly as stored (f32 floats round-trip through repr, angles
# and WORK as the integers the file holds), so a paste writes the same bytes. The class and the bytes the editor does not
# show stay the target's own.
SETTINGS_KEY = 'caelum_placement_settings'


def settings_fields(kind):
    return [key for key, _, _, _, editable in FIELDS[kind] if editable and key != 'type']


def settings_text(record, kind):
    """The clipboard text of a placement's settings (Copy)."""
    data = {SETTINGS_KEY: 1, 'kind': kind}
    for key in settings_fields(kind):
        value = record[key]
        data[key] = list(value) if isinstance(value, (list, tuple)) else value
    return json.dumps(data, separators=(',', ':'))


def paste_settings(record, kind, text):
    """A copy of record with the settings of a Copy text (Paste); FormatError when the text is not one, or is another kind's."""
    try:
        data = json.loads(text)
    except (TypeError, ValueError):
        data = None
    if not isinstance(data, dict) or data.get(SETTINGS_KEY) != 1:
        raise FormatError('The clipboard holds no copied placement settings (use Copy in a Placements window first)')
    if data.get('kind') != kind:
        raise FormatError(f"These settings are an {'NPC' if data.get('kind') == NPC else 'object'}'s; paste them onto "
                          f"{'an NPC' if data.get('kind') == NPC else 'an object'}")
    new = dict(record)
    for key in settings_fields(kind):
        if key not in data:raise FormatError(f'The copied settings lack {key}')
        value = data[key]
        if isinstance(record[key], list) != isinstance(value, list) or (isinstance(value, list) and len(value) != len(record[key])):
            raise FormatError(f'The copied {key} has the wrong shape')
        values = value if isinstance(value, list) else [value]
        if any(isinstance(v, bool) or not isinstance(v, (int, float)) for v in values):
            raise FormatError(f'The copied {key} is not numeric')
        new[key] = list(value) if isinstance(value, list) else value
    build([new], kind)   # range checks (raises FormatError)
    return new


def describe(record, kind, area):
    """Readable labels for one record: class, its named fields."""
    cls = class_of(kind, area, record['type']);fields = CLASS_FIELDS.get(cls or '', {})
    info = {'class': cls, 'name': friendly(cls, record['type'])}
    work = record['work']
    if kind == NPC and cls and cls.startswith('TObjNpc') and cls in episode3_classes():   # Episode III NPC fields
        for i, label in enumerate(NPC_BASE_WORK):info[label] = work[i]
        for i in (1, 2):
            if work[i] >= FLAG_SPLIT:info[NPC_BASE_WORK[i]] = f'{work[i]:g} (second flag set, {work[i]-FLAG_SPLIT:g})'
    for key, label in fields.items():
        if key == 'angle_x':info[label] = record['angle'][0]
        elif key == 'angle_z':info[label] = record['angle'][2]
        elif key == 'scale':info[label] = record['scale']
        elif key == 'scale_x':info[label] = record['scale'][0]
        elif key.startswith('work'):
            value = work[int(key[4:]) - 1]
            info[label] = signed(value) if kind == OBJECT else value
            names = CLASS_VALUES.get(cls or '', {}).get(key, {})
            if info[label] in names:info[label] = f'{info[label]} ({names[info[label]]})'
    return info


def signed(value):
    """An object WORK value (stored as u32) as the signed number the classes compare (negative = one way, goal...)."""
    value = int(value) & 0xFFFFFFFF
    return value - (1 << 32) if value & 0x80000000 else value


def facing_degrees(record):
    return round(record['angle'][1] % ANGLE_UNITS * 360 / ANGLE_UNITS, 2)


def summary(data, name, report=None):
    """(kind, area, [(friendly class, count)], record count) for the details panel."""
    kind = kind_of(name);records = parse(data, kind);area = area_of(name, kind, {r['type'] for r in records}, report)
    counts = {}
    for r in records:
        label = friendly(class_of(kind, area, r['type']), r['type']);counts[label] = counts.get(label, 0) + 1
    return kind, area, sorted(counts.items(), key=lambda kv: (-kv[1], kv[0])), len(records)


def validate(data, name):
    """A project's edited set: whole records, canonical, within the editors' 0x200 limit."""
    kind = kind_of(name)
    if kind is None:raise FormatError('Not a placement set')
    if build(parse(data, kind), kind) != data:raise FormatError('Placement set edit is not canonical')
    return data


def apply(project, asset_id, data):
    """Store an edited set as one Undo step (an unchanged set removes the edit)."""
    from .scene_import import Reader
    asset = project.report['assets'][asset_id]
    if not is_set(asset):raise FormatError('Select a placement set (_e.dat / _o.dat)')
    validate(data, asset['name']);project.editable_asset(asset_id)
    reader = Reader(project.report, project);edits = dict(project.edits);original = reader.read(asset_id, False)
    if data == original and not project.is_new_file(asset_id):edits.pop(str(asset_id), None)
    else:edits[str(asset_id)] = project.store(data)
    if str(asset_id) not in project.state['stock']:project.state['stock'][str(asset_id)] = project.store(original)   # offline builds
    project.change(edits)



# ---- Blender: placements as arrows on top of the scene they belong to ----

ROOT = 'Caelum placements'
POSITION_EPSILON = 0.0005    # metres: smaller moves are float noise from Blender; the original bytes stay
FACING_EPSILON = 0.01        # degrees


def scene_for(report, name):
    """The render REL a set is placed in: story/free-battle city (Hunters city00, Arkz city01; asset_links),
    a lobby's or stage's own scene, else None."""
    low = name.lower();names = {a['name'].lower(): a for a in report['assets'] if a['depth'] == 0}
    if '/' not in name and EP12_SET.fullmatch(low):   # Episode I&II: map_cave01_00_01e.dat -> map_cave01_00n.rel
        m = re.match(r'(map_[a-z]+\d*)(?:_(\d\d))?', low)
        cands = ([f'scene/{m.group(1)}_{m.group(2)}n.rel'] if m.group(2) else []) + [f'scene/{m.group(1)}n.rel', f'scene/{m.group(1)}_00n.rel']
        for candidate in cands:
            if candidate in names:return names[candidate]
        hits = sorted(n for n in names if n.startswith('scene/' + m.group(1)) and n.endswith('n.rel'))
        return names[hits[0]] if hits else None
    if low.startswith('scenario/'):
        return names.get('scene/map_city01_00n.rel' if 'snr_dark' in low else 'scene/map_city00_00n.rel')
    stem = re.sub(r'(o_c1|o_d|ad|_?o|d)\.dat$', '', low.rsplit('/', 1)[-1])
    for candidate in (f'scene/{stem}n.rel', f'scene/{stem}_00n.rel', f'scene/{stem}00n.rel'):
        if candidate in names:return names[candidate]
    hits = sorted(n for n in names if n.startswith('scene/' + stem) and n.endswith('n.rel'))
    return names[hits[0]] if hits else None


def room_frames(reader, set_name, area):
    """{section id: (row-vector matrix, angles)} of the scene a set is placed in, for Episode I&II sets; {} otherwise.
    Episode I&II placement positions and angles are relative to their room (the record's Block, a scene section id):
    TSetManager::apply_floor_set_rows -> apply_room_transform_to_object_rows / _to_enemy_rows look the room up with
    find_scene_room_by_id (the section whose id, +0 of its 0x34-byte record, equals Block) and apply_room_transform
    moves the position by translate(room position) * Rz * Rx * Ry and adds the room's angles (pso-decomp
    src/pso/map/TSetManager.cpp). A Block with no such section is left as it is, as the game does."""
    if not str(area).startswith('ep12:'):return {}
    scene = scene_for(reader.report, set_name)
    if scene is None:return {}
    from . import scene_parts, ninja_reader as ninja
    try:
        data = reader.read(scene['id']);sections = scene_parts.inspect(data, scene['name'])['sections']
    except (OSError, FormatError, ValueError, struct.error):
        return {}
    out = {}
    for section in sections:
        sid = struct.unpack_from('>i', data, section['offset'])[0]
        x, y, z = section['angles']
        m = ninja.mul(ninja.mul(ninja.mul(ninja.axis_rotation(1, y), ninja.axis_rotation(0, x)), ninja.axis_rotation(2, z)),
                      ninja.translation(*section['position']))
        out.setdefault(sid, (m, tuple(section['angles'])))
    return out


def to_world(record, frames):
    """(world position in game units, world facing in degrees) of a record (room_frames)."""
    from . import ninja_reader as ninja
    frame = frames.get(record['block'])
    if frame is None:return list(record['pos']), facing_degrees(record)
    return list(ninja.point(frame[0], record['pos'])), round((facing_degrees(record) + frame[1][1] * 360 / ANGLE_UNITS) % 360, 4)


def to_room(position, degrees, block, frames):
    """The inverse of to_world: (room-relative position, room-relative facing in degrees)."""
    frame = frames.get(block)
    if frame is None:return list(position), degrees
    m = frame[0];d = [position[c] - m[3][c] for c in range(3)]
    local = [sum(d[c] * m[r][c] for c in range(3)) for r in range(3)]   # row-vector rotation: inverse = transpose
    return local, (degrees - frame[1][1] * 360 / ANGLE_UNITS) % 360


def _quaternion_y(degrees):
    half = math.radians(degrees) / 2
    return [0.0, math.sin(half), 0.0, math.cos(half)]


def _arrow():
    """A 0.6 m arrow pointing along +Z (the placement's facing) with its base on the placement point."""
    w, h, l = .15, .3, .6
    points = [(-w, 0, -.15), (w, 0, -.15), (w, h, -.15), (-w, h, -.15), (0, h / 2, l)]
    faces = [(0, 2, 1), (0, 3, 2), (0, 1, 4), (1, 2, 4), (2, 3, 4), (3, 0, 4)]
    return points, faces


def _sha(data):
    import hashlib
    return hashlib.sha256(data).hexdigest()


def properties(record, kind, area):
    """The editable custom properties of one placement (Blender keeps them through import/export)."""
    p = {'caelum_placement': record['index'], 'caelum_class': friendly(class_of(kind, area, record['type']), record['type']),
         'type': record['type'], 'angle_x': record['angle'][0], 'angle_z': record['angle'][2], 'block': record['block'],
         'wave': record['wave'], 'work': list(record['work'])}
    if kind == NPC:p.update(move=record['move'], ident=record['ident'], id_num=record['id_num'])
    else:p.update(scale=list(record['scale']))
    labels = {k: v for k, v in describe(record, kind, area).items() if k not in ('class', 'name')}
    if labels:p['caelum_fields'] = '; '.join(f'{k} = {v}' for k, v in labels.items())
    note = class_note(class_of(kind, area, record['type']))
    if note:p['caelum_note'] = note   # read-only information (the import reads the fields above only)
    return p


def placement_source(report, asset, project=None, section=None):
    """(kind, set bytes, area, set name, extra meta) of a placement set, or of one object / enemy section of an Episode
    I&II quest file (quest_dat; section required): its bytes are the section's records, its set name the floor's
    default map set (reference scene, models)."""
    from .scene_import import Reader
    from . import quest_dat
    data = Reader(report, project).read(asset['id'])
    if quest_dat.is_quest_dat(asset):
        if section is None:raise FormatError('A quest file holds one section per floor: choose a section')
        kind, body, area, name = quest_dat.section(data, section)
        s = quest_dat.parse(data)[section]
        return kind, body, area, name, {'section': section, 'section_type': s['type'], 'floor': s['floor']}
    kind = kind_of(asset['name']);records = parse(data, kind)
    return kind, data, area_of(asset['name'], kind, {r['type'] for r in records}, report), asset['name'], {}


def apply_placements(project, asset_id, data):
    """Store an edited set, or an edited quest file (quest_dat), as one Undo step."""
    from . import quest_dat
    if quest_dat.is_quest_dat(project.report['assets'][asset_id]):return quest_dat.apply(project, asset_id, data)
    return apply(project, asset_id, data)


def export_glb(report, asset, project=None, meshes=False, section=None):
    """(GLB, info): the set's placements alone, under "Caelum placements", in metres (units.py) at the world positions
    of the scene GLB, so the file can be imported into a Blender file that already holds the scene (no second copy of
    the scene, its collision, light or fog). meshes=False ("Arrows Only"): an arrow per placement pointing where its NPC
    or object faces. meshes=True ("Meshes + Textures"): each placement is drawn with its model and textures
    (placement_models), turned as the arrow; placements without a known model keep their arrow. Either way the
    placement node carries the custom properties Import Placements GLB reads; a model's own nodes are not read.
    An Episode I&II quest file exports one section (one floor's objects or enemies) per file."""
    kind, data, area, set_name, extra = placement_source(report, asset, project, section)
    records = parse(data, kind)
    doc = {'asset': {'version': '2.0', 'generator': 'Caelum Modkit placements'}, 'scenes': [{'nodes': []}], 'scene': 0, 'nodes': []}
    blob = bytearray()
    points, faces = _arrow()
    blob += struct.pack(f'<{len(points) * 3}f', *[c for p in points for c in p]);index_offset = len(blob)
    blob += struct.pack(f'<{len(faces) * 3}H', *[i for f in faces for i in f]);blob += b'\0' * ((-len(blob)) % 4)
    views = doc.setdefault('bufferViews', []);accessors = doc.setdefault('accessors', [])
    views.append({'buffer': 0, 'byteOffset': 0, 'byteLength': len(points) * 12, 'target': 34962})
    views.append({'buffer': 0, 'byteOffset': index_offset, 'byteLength': len(faces) * 6, 'target': 34963})
    accessors.append({'bufferView': 0, 'componentType': 5126, 'count': len(points), 'type': 'VEC3',
                      'min': [min(p[i] for p in points) for i in range(3)], 'max': [max(p[i] for p in points) for i in range(3)]})
    accessors.append({'bufferView': 1, 'componentType': 5123, 'count': len(faces) * 3, 'type': 'SCALAR'})
    colour = [1.0, .45, .05, 1.0] if kind == NPC else [.05, .75, 1.0, 1.0]
    doc.setdefault('materials', []).append({'name': 'Caelum placement', 'pbrMetallicRoughness': {'baseColorFactor': colour, 'metallicFactor': 0, 'roughnessFactor': 1}})
    doc.setdefault('meshes', []).append({'name': 'Caelum placement arrow', 'primitives': [{'attributes': {'POSITION': 0},
                                         'indices': 1, 'material': 0}]})
    arrow = 0
    builder = models = None
    if meshes:
        from . import placement_models
        builder = placement_models.Builder(doc, blob);models = placement_models.Models(report, project, set_name, kind)
    placed = []
    drawn = 0;fallback = 0;errors = []
    from .scene_import import Reader
    frames = room_frames(Reader(report, project), set_name, area)   # Episode I&II: room-relative -> scene positions
    for r in records:
        name = f"{r['index']:03d} {friendly(class_of(kind, area, r['type']), r['type'])}"
        world, facing = to_world(r, frames)
        node = {'name': name, 'translation': [v / units.GAME_UNITS_PER_METRE for v in world], 'rotation': _quaternion_y(facing),
                'extras': properties(r, kind, area)}
        key = None
        if models is not None:
            try:
                key = models.key_for(area, r)
                if key is not None:
                    children = []
                    for part in models.parts(key):   # an Episode I&II class may draw several models (base and beam)
                        children += builder.instance(builder.template(part, models.glb(part)), name)
                    node['children'] = children
                    drawn += 1
            except Exception as error:   # one model failing keeps its arrow; the info says why
                key = None;errors.append(f"{name}: {error}")
        if key is None:
            node['mesh'] = arrow
            fallback += meshes
        doc['nodes'].append(node);placed.append(len(doc['nodes']) - 1)
    if builder is not None:
        blob = builder.blob
    doc['nodes'].append({'name': ROOT, 'children': placed,
                         'extras': {'caelum_placements': dict({'schema': 1, 'source': asset['name'], 'sha256': _sha(data), 'kind': kind, 'area': area,
                                                               units.KEY: units.GAME_UNITS_PER_METRE, 'meshes': bool(meshes),
                                                               'room_transform': bool(frames), 'set_name': set_name}, **extra),
                                    'note': 'Move, turn (around the vertical axis), duplicate (Shift+D) or delete the placements (the arrows, or '
                                            'the objects carrying the placement number when models are shown); edit their custom properties. '
                                            'Each one faces where its NPC or object faces. Import it into the Blender file of its scene: the '
                                            'positions match the scene GLB.'}})
    doc['scenes'][0]['nodes'].append(len(doc['nodes']) - 1)
    doc['buffers'] = [{'byteLength': len(blob)}]
    from . import scene_roundtrip as rt
    glb = units.stamp(rt._pack(doc, bytes(blob)))
    scene = scene_for(report, set_name)
    return glb, dict({'placements': len(records), 'scene': scene['name'] if scene else None, 'kind': kind, 'area': area,
                      'meshes': bool(meshes), 'models': drawn, 'arrows': fallback if meshes else len(records), 'model_errors': errors[:8]}, **extra)


def _world(doc, root):
    """{node: world matrix} for the placements subtree (scene_import TRS rules, parents included)."""
    from . import scene_import as imp, ninja_reader as ninja
    nodes = doc.get('nodes', []);parents = {}
    for i, node in enumerate(nodes):
        for c in node.get('children', []):parents[c] = i
    def world(i, depth=0):
        if depth > 256:raise FormatError('Cyclic placement node tree')
        m = imp.matrix(nodes[i]);p = parents.get(i)
        return ninja.mul(m, world(p, depth + 1)) if p is not None else m
    out = {};stack = [root]
    while stack:
        i = stack.pop()
        if type(i) is not int or not 0 <= i < len(nodes) or i in out:raise FormatError('Cyclic or invalid placement node tree')
        out[i] = world(i);stack.extend(nodes[i].get('children', []))
    return out


def _edited(extras, record, base, kind, name):
    """Apply a node's custom properties to a record copy."""
    try:
        record['type'] = int(extras.get('type', record['type']))
        record['angle'][0] = int(extras.get('angle_x', record['angle'][0]));record['angle'][2] = int(extras.get('angle_z', record['angle'][2]))
        record['block'] = int(extras.get('block', record['block']));record['wave'] = int(extras.get('wave', record['wave']))
        work = extras.get('work', record['work'])
        if not isinstance(work, list) or len(work) != len(base['work']):raise ValueError('work needs %d values' % len(base['work']))
        if kind == NPC:
            # Unchanged values keep their exact float encodings.
            record['work'] = [b if struct.pack('<f', float(a)) == struct.pack('<f', b) else float(a) for a, b in zip(work, base['work'])]
            record['move'] = int(extras.get('move', record['move']));record['ident'] = int(extras.get('ident', record['ident']))
            record['id_num'] = int(extras.get('id_num', record['id_num']))
        else:
            record['work'] = [int(v) & 0xFFFFFFFF for v in work]
            scale = extras.get('scale', record['scale'])
            if not isinstance(scale, list) or len(scale) != 3:raise ValueError('scale needs 3 values')
            record['scale'] = [b if struct.pack('<f', float(a)) == struct.pack('<f', b) else float(a) for a, b in zip(scale, base['scale'])]
    except (TypeError, ValueError, OverflowError) as error:
        raise FormatError(f'"{name}": invalid custom property ({error})')


def _new_placement(extras, kind, name):
    """A new Blender placement need not point at an exported row. Its exported settings describe it fully.
    Start with an empty native record: the game assigns the runtime slot/IDs on load (80122FA4 / 80123074),
    while settings and the world transform below supply every editable field. Never borrow an unrelated row.
    """
    required = ('type', 'angle_x', 'angle_z', 'block', 'wave', 'work') + (
        ('move', 'ident', 'id_num') if kind == NPC else ('scale',))
    missing = [key for key in required if key not in extras]
    if missing:
        fields = ', '.join(missing)
        raise FormatError(f'"{name}" is missing placement settings ({fields}). Copy an arrow with all its Custom Properties in Blender, then export again.')
    return parse(bytes(SIZE[kind]), kind)[0]


def plan_glb(report, asset_id, data, reader):
    """(new set bytes, readable change lines, notes) from a Blender GLB of Export Placements; mutates nothing. For an
    Episode I&II quest file the GLB holds one section (its number is in the file) and the result is the whole file
    with that section rebuilt."""
    from . import scene_import as imp, quest_dat
    asset = report['assets'][asset_id]
    dat = quest_dat.is_quest_dat(asset)
    if not (is_set(asset) or dat):raise FormatError('Select a placement set (_e.dat / _o.dat) or an Episode I&II quest file (questNN_j.dat)')
    data = units.normalize_metres(data)   # any age of file -> the 20-per-metre scale used below
    doc, _, _ = imp.parse(data, replacement=True, skinned=True)   # skinned: NPC models (Meshes + Textures); only node transforms are read
    roots = [i for i, n in enumerate(doc.get('nodes', [])) if isinstance(n.get('extras'), dict) and isinstance(n['extras'].get('caelum_placements'), dict)]
    if len(roots) != 1:raise FormatError('No "Caelum placements" group found; export with Export: Placements GLB… and keep Custom Properties enabled in Blender')
    meta = doc['nodes'][roots[0]]['extras']['caelum_placements'];whole = reader.read(asset_id)
    if meta.get('source') != asset['name']:raise FormatError(f'These placements belong to {meta.get("source")}')
    if dat:
        number = meta.get('section')
        if type(number) is not int:raise FormatError('This GLB holds no quest file section; export it again from the quest file')
        sections = quest_dat.parse(whole)
        if not 0 <= number < len(sections) or sections[number]['type'] != meta.get('section_type') or sections[number]['floor'] != meta.get('floor'):
            raise FormatError('The quest file\'s sections changed since this GLB was exported; export it again')
        kind, current, area, _ = quest_dat.section(whole, number)
        if meta.get('sha256') != _sha(current):raise FormatError('The set changed since this GLB was exported; export it again')
        base = current
    else:
        kind, current = kind_of(asset['name']), whole
        # The GLB holds every placement of the set it came from. When the set changed since (another import, an
        # editor), read the GLB against that exported version - the project keeps every version it stored - so the
        # file still imports, as a whole replacement of the set (user 2026-11-17).
        base = current if meta.get('sha256') == _sha(current) else _exported_version(reader, asset_id, meta.get('sha256'))
        if base is None:
            raise FormatError('The set changed since this GLB was exported, and this project no longer holds the version '
                              'it was exported from; export it again')
    rebased = base is not current
    stock = parse(base, kind);by_index = {r['index']: r for r in stock}
    if not dat:area = area_of(asset['name'], kind, {r['type'] for r in stock}, report)
    world = _world(doc, roots[0]);seen = set();out = [];moved = turned = edited = added = 0;notes = []
    # GLBs written since the room fix (2026-12-10) hold scene positions; older ones the set's room-relative ones
    frames = room_frames(reader, meta.get('set_name') or (quest_dat.section(whole, number)[3] if dat else asset['name']), area) \
        if meta.get('room_transform') else {}
    def order(i):
        extras = doc['nodes'][i].get('extras') if isinstance(doc['nodes'][i].get('extras'), dict) else {}
        index = extras.get('caelum_placement');index = index if type(index) is int else 1 << 30
        return (index, bool(re.search(r'\.\d{3}$', doc['nodes'][i].get('name', ''))), i)   # Blender copies are named .001
    parent_of = {c: i for i, n in enumerate(doc.get('nodes', [])) for c in n.get('children', [])}
    def inside_placement(i):
        """True for the nodes of a placement's model (Meshes + Textures): their placement node is the one read."""
        p = parent_of.get(i)
        while p is not None and p != roots[0]:
            extras = doc['nodes'][p].get('extras')
            if isinstance(extras, dict) and type(extras.get('caelum_placement')) is int:return True
            p = parent_of.get(p)
        return False
    moved_models = set()
    for i in sorted(world, key=order):
        if i == roots[0]:continue
        node = doc['nodes'][i];extras = node.get('extras') if isinstance(node.get('extras'), dict) else {}
        if inside_placement(i):
            model = extras.get('caelum_placement_model')
            if isinstance(model, dict) and isinstance(model.get('rest'), dict):
                rest = imp.matrix(dict(model['rest']));now = imp.matrix(node)
                if any(abs(rest[r][c] - now[r][c]) > POSITION_EPSILON for r in range(4) for c in range(3)):
                    moved_models.add(node.get('name', str(i)).split(' · ')[0])
            continue
        index = extras.get('caelum_placement');name = node.get('name', str(i))
        if type(index) is not int or index < 0:
            notes.append(f'"{name}" has no placement number; ignored (duplicate an existing arrow to add one)');continue
        new_placement = index not in by_index
        base = _new_placement(extras, kind, name) if new_placement else by_index[index]
        record = dict(base);record['pos'] = list(base['pos']);record['angle'] = list(base['angle'])
        _edited(extras, record, base, kind, name)   # first: the Block says which room the position is relative to
        m = world[i];position = [m[3][c] * UNITS_PER_METRE for c in range(3)]
        forward = (m[2][0], m[2][2])          # the node's +Z axis in world space
        if math.hypot(*forward) < 1e-6:raise FormatError(f'"{name}" has no horizontal facing (scaled to zero or tipped over)')
        degrees = math.degrees(math.atan2(forward[0], forward[1])) % 360
        position, degrees = to_room(position, degrees, record['block'], frames)
        changed_pos = any(abs(position[c] - base['pos'][c]) > POSITION_EPSILON * UNITS_PER_METRE for c in range(3)) \
            or (record['block'] != base['block'] and record['block'] in frames)
        if changed_pos:record['pos'] = position
        changed_turn = abs((degrees - facing_degrees(base) + 180) % 360 - 180) > FACING_EPSILON
        if changed_turn:record['angle'][1] = round(degrees * ANGLE_UNITS / 360) % ANGLE_UNITS
        fields_changed = any(record[k] != base[k] for k in ('type', 'block', 'wave', 'work')) or record['angle'][0] != base['angle'][0] \
            or record['angle'][2] != base['angle'][2] or any(record[k] != base[k] for k in ('move', 'ident', 'id_num', 'scale') if k in base)
        if new_placement or index in seen:added += 1
        else:
            seen.add(index);moved += changed_pos;turned += changed_turn;edited += fields_changed
        if class_of(kind, area, record['type']) is None:notes.append(f'Placement {index}: type {record["type"]:#x} has no class in this area; the game skips it')
        record['index'] = len(out);out.append(record)
    for name in sorted(moved_models):
        notes.append(f'"{name}": its model was moved inside its placement; only the placement object above it is read (move or turn that one)')
    removed = len(stock) - len(seen)
    new = build(out, kind)
    if dat:new = quest_dat.with_section(whole, number, new)   # the whole quest file, this section rebuilt
    lines = [f'{n} placement(s) {what}' for n, what in ((moved, 'moved'), (turned, 'turned'), (edited, 'with changed properties'),
                                                        (added, 'added (duplicated)'), (removed, 'removed')) if n]
    if rebased:
        if new == whole:   # this file's changes are already in the project (imported before)
            return new, [], [ALREADY_IMPORTED] + notes
        lines.insert(0, "The set's current placements are replaced by the ones in this file")
        notes.insert(0, 'This GLB was exported before the set last changed: importing replaces every placement of the '
                        'set with the ones in this file, so changes made to the set since that export are replaced')
    return new, lines, notes


ALREADY_IMPORTED = 'These placements are already in the project; there is nothing to import'


def _exported_version(reader, asset_id, digest):
    """The set's bytes a placements GLB was exported from (its SHA-256 is in the file), when the project still holds
    them: the original (disc or template) copy, or any version the project stored (objects are named by SHA-256 and
    are never deleted). None when it is gone or is not a valid set."""
    if not isinstance(digest, str) or not re.fullmatch('[0-9a-f]{64}', digest):return None
    try:
        original = reader.read(asset_id, False)
        if _sha(original) == digest:return original
    except (OSError, FormatError):
        pass
    if getattr(reader, 'object', None) is None:return None
    try:
        data = reader.object(digest)
        parse(data, kind_of(reader.report['assets'][asset_id]['name']))
        return data
    except (OSError, FormatError, ValueError, struct.error):
        return None


def work_labels(kind, cls):
    """Names of the WORK slots for a class (editor help), generic where the game prints none."""
    fields = CLASS_FIELDS.get(cls or '', {})
    count = 5 if kind == NPC else 3
    labels = list(NPC_BASE_WORK) if kind == NPC and cls and cls.startswith('TObjNpc') and cls in episode3_classes() else [f'WORK {i + 1}' for i in range(count)]
    for key, label in fields.items():
        if key.startswith('work'):labels[int(key[4:]) - 1] = label
    return labels


def type_choices(kind, area):
    """[(type id, friendly name)] of the classes this area's table can spawn, by name."""
    if area and area.startswith('ep12:'):
        table = types_ep12()['npcs' if kind == NPC else 'objects'].get(area[5:], {})
    else:
        table = types()['npcs' if kind == NPC else 'objects'].get(area or '', {})
    return sorted(((int(t), friendly(e['class'], int(t))) for t, e in table.items()), key=lambda c: (c[1], c[0]))


def placement_kind(asset):
    """Catalog kind of a placement file ('NPC placement set' / 'Object placement set'), else None."""
    if not is_set(asset):return None
    return 'NPC placement set' if kind_of(asset['name']) == NPC else 'Object placement set'


def refresh_catalog(report):
    """Recognize placement files in saved indexes without requiring another disc scan; name the Episode I&II
    sound.bin banks in catalogs saved before formats.children named them (projects keep the catalog of their scan)."""
    from .formats import EP12_SOUND_FILES, classify
    sound = [a for a in report['assets'] if a['depth'] == 1 and a.get('parent') is not None
             and a['locator'][0].get('path', '').lower() == 'sound.bin' and a['locator'][1].get('op') == 'slice']
    if len(sound) == len(EP12_SOUND_FILES) and all(a['name'] == f'member_{a["locator"][1]["ordinal"]:04d}.bin' for a in sound):
        for asset in sound:
            name = EP12_SOUND_FILES[asset['locator'][1]['ordinal']]
            asset.update(name=name, **classify(name, b'', asset['size'], 'sound.bin'))
    for asset in report['assets']:
        kind = placement_kind(asset)
        if kind:
            asset.update(kind=kind, category='Quests', evidence='game loader/editor record layout')


def repair_scene_sets(project):
    """Upgrade older wizard-created scenes with missing placements, together in one unsaved Undo step."""
    from . import new_lobbies, new_cities
    candidates = [(f'SET/{stem}o.dat', f'SET/{new_lobbies.TEMPLATES[base]}o.dat')
                  for stem, base, _ in new_lobbies.load(project).values()]
    candidates += [(f'{stem}d.dat', f'{new_cities.TEMPLATES[base]}d.dat')
                   for stem, base in new_cities.load(project)[0].items()]
    present = {a['name'].lower() for a in project.report['assets'][project.disc_count:]
               if project.new_file_present(a['id'])}
    stock = {a['name'].lower(): a for a in project.report['assets'][:project.disc_count] if a['depth'] == 0}
    files = []
    for dest, source in candidates:
        if dest.lower() in present:continue
        asset = stock.get(source.lower())
        if asset is None:raise FormatError('The template has no object placement file')
        files.append((dest, 'Object placement set', project.asset_bytes(asset['id']),
                      {'template': asset['id'], 'category': 'Quests'}))
    if files:project.add_files(files, note='Add missing scene placement files')
    return len(files)
