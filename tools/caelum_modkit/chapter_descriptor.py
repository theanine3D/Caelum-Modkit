"""Story chapter descriptors: Scenario/snr_{hero,dark}_NN/{hero,dark}_NN.bin.

Loaded raw (big-endian, no byte swap) by ``PSO3_ScenarioChapter_Ctor`` 0x802CC5F4 as "<dir>/<hero_|dark_><chapter+1
:02d>.bin" and fixed up by ``PSO3_ScenarioChapter_Relocate`` 0x802CC550 (string offsets become pointers when
header bit 0 of +4 is set). Layout and meanings, from the code that reads each part:

  header (14 u32): +00 magic 0x7853; +04 flags (bit 0: relocate; bit 16 ALT_CITY: on the Hunters side the city is
    map_city02 instead of map_city00 - PSO3_Scenario_CreateChapterObject 0x802D2C80 via 0x802CB698; set on the disc
    in hero_17 / hero_18 only; the Arkz side always uses map_city01); +08 chapter number; +0C file size;
    +10/+14/+18 names (string-table offsets) of the chapter script, object set and NPC set;
    +1C/+20 offset/count of the MAP list; +24/+28 offset/count of the CHARACTER list;
    +2C/+30 offset/count of the BATTLE list; +34 string table ("STR\\0" then NUL-terminated names).
  MAP list (u32): bits 0-29 map number. The Entry Counter offers the chapter's maps whose flag 2000+map is set
    (``Scenario_ListOwnedCards`` → ``HasCard_ByKind(map, 0)``, base table 0x80422060 = 2000/3000/4000; used by
    ``TMapListLoader_BuildMapList``). When the chapter reward is granted (``Scenario_GrantRewardOrFlag``
    0x802D2AE0) flag 2000+map is set to bit 31 (0 = withdrawn). Bit 30 is set on Hunters ch.12-17 maps; its
    reader is not known, so it is kept as is.
  CHARACTER list (u32): bits 0-30 index into the 42 story-character names (0x804814B8: GUYKILD … POLLUX_USR).
    ``Scenario_ListUnlockedMaps`` (feeds ``Deck_ValidateCharacter``) lists the ones whose flag 6000+index is
    set: the story characters a deck may use. At the chapter reward flag 6000+index is set to bit 31.
  BATTLE list (variable-size entries, +4 = size; every disc entry is 0x2C): +00 type (1 MATCH, 2 COUNT; the
    scenario debugger ``Story_DrawProgressList`` 0x802E3928 prints "MATCH [map,opponent]" / "COUNT [n]");
    +08 result (0 NONE, 1 NEXT = chapter won → next chapter via flag 8004/8005 in ``StoryEvent_ApplyResult``,
    2 END = story ending, 3 CHAIN-n = continue with battle +10); +0C flag set when this battle is won
    (``DeckCard_AddBatch``; 0x7FFF = none); +10 chain target; +14 options (bit 0/1/2: the files at +18/+1C/+20
    take the language suffix); +18 event file for scene 0x14 and +20 for scene 0x15
    (``MapData_BuildBinFilename``), +1C CPU chat file (``Scenario_LoadChoiceChunkFile`` ← ``AITalk_Load``);
    +24 map number (MATCH) or count (COUNT); +28 opponent story character (42 = ALL).
  Winning a battle also sets 3000+map (played), 4000+map (won) and its progress check 8008+index / 8033+index.
"""
import struct
from .formats import FormatError

MAGIC = 0x7853
CHARACTERS = ('GUYKILD', 'KILIA', 'SALIGUN', 'RELMITOS', 'KRANZ', 'SILFER', 'INOLIS', 'VIVIANA', 'TEIFU', 'ORLAND', 'STELLA',
              'GLUSTAR', 'HEIZ', 'RUFINA', 'PEKO', 'CREINU', 'REIZ', 'LURA', 'BREAK', 'RIO', 'ENDU', 'MEMORU', 'KC', 'OHGUN',
              'HERO_1', 'HERO_2', 'HERO_3', 'HERO_4', 'HERO_5', 'HERO_6', 'DARK_1', 'DARK_2', 'DARK_3', 'DARK_4', 'DARK_5',
              'DARK_6', 'LEUKON', 'CASTOR', 'POLLUX', 'AMPLUM', 'CASTOR_USR', 'POLLUX_USR')   # table 0x804814B8
ALL = 42
TYPES = {1: 'MATCH', 2: 'COUNT'}
RESULTS = {0: 'NONE', 1: 'NEXT chapter', 2: 'END of story', 3: 'CHAIN'}
NO_FLAG = 0x7FFF
ENTRY_SIZE = 0x2C
STRING_FIELDS = ('event_a', 'ai_talk', 'event_b')   # +18, +1C, +20


def is_descriptor(asset):
    return asset.get('kind') == 'Story chapter descriptor' and asset.get('depth', 0) == 0


def _string(data, table, offset):
    if offset == 0:return ''
    start = table + offset
    if not table < start < len(data):raise FormatError('String offset outside the string table')
    end = data.find(b'\0', start)
    if end < 0:raise FormatError('Unterminated string')
    try:return data[start:end].decode('ascii')
    except UnicodeDecodeError:raise FormatError('Descriptor names must be ASCII')


ALT_CITY = 0x10000
CITIES = {0: 'map_city00', ALT_CITY: 'map_city02'}   # Hunters side, by the ALT_CITY bit


def city(d, hero):
    """The city scene a chapter's story city loads."""
    return CITIES[d['flags'] & ALT_CITY] if hero else 'map_city01'


def set_city(d, alternate):
    """The descriptor dict with the Hunters city choice (ALT_CITY bit) set or cleared."""
    return dict(d, flags=(d['flags'] | ALT_CITY) if alternate else (d['flags'] & ~ALT_CITY))


def parse(data):
    if len(data) < 0x3C:raise FormatError('Chapter descriptor too small')
    h = struct.unpack_from('>14I', data, 0)
    magic, flags, chapter, size, script, objects, npcs, mo, mc, co, cc, bo, bc, st = h
    if magic != MAGIC or size != len(data) or data[st:st + 4] != b'STR\0':raise FormatError('Not a chapter descriptor')
    if max(mc, cc, bc) > 256:raise FormatError('Descriptor list too long')
    def words(offset, count):
        if offset + 4 * count > len(data):raise FormatError('Descriptor list outside the file')
        return list(struct.unpack_from(f'>{count}I', data, offset))
    maps = [{'map': v & 0x3FFFFFFF, 'reward': bool(v >> 31), 'bit30': bool(v >> 30 & 1)} for v in words(mo, mc)]
    chars = [{'character': v & 0x7FFFFFFF, 'reward': bool(v >> 31)} for v in words(co, cc)]
    battles = [];o = bo
    for _ in range(bc):
        if o + ENTRY_SIZE > len(data):raise FormatError('Battle entry outside the file')
        e = struct.unpack_from('>11I', data, o)
        if e[1] != ENTRY_SIZE:raise FormatError(f'Battle entry size {e[1]:#x} (only 0x2C entries are known)')
        battles.append({'type': e[0], 'result': e[2], 'flag': e[3], 'chain': e[4], 'options': e[5],
                        'event_a': _string(data, st, e[6]), 'ai_talk': _string(data, st, e[7]), 'event_b': _string(data, st, e[8]),
                        'map': e[9], 'opponent': e[10]})
        o += e[1]
    return {'flags': flags, 'chapter': chapter, 'script': _string(data, st, script), 'objects': _string(data, st, objects),
            'npcs': _string(data, st, npcs), 'maps': maps, 'characters': chars, 'battles': battles}


def build(d):
    """Bytes in the disc layout: header, map list, character list, battles, string table (battle strings first,
    then script / object set / NPC set, each once)."""
    for b in d['battles']:
        if b['type'] not in TYPES:raise FormatError(f'Battle type {b["type"]} is not MATCH (1) or COUNT (2)')
        if b['result'] not in RESULTS:raise FormatError(f'Battle result {b["result"]} is not 0-3')
        if not (0 <= b['opponent'] <= ALL):raise FormatError('Opponent must be a story character 0-41 or 42 (ALL)')
        if not (0 <= b['flag'] < 0x2000 or b['flag'] == NO_FLAG):raise FormatError('Battle flag must be 0-8191 (or none)')
    for c in d['characters']:
        if not 0 <= c['character'] < ALL:raise FormatError('Story character index must be 0-41')
    for m in d['maps']:
        if not 0 <= m['map'] < 1000:raise FormatError('Map numbers are 0-999 (flags 2000+map)')
    refs = []   # one string per reference, in order (the disc files do not share strings)
    def check(text):
        if text and (any(ord(ch) > 126 or ord(ch) < 33 for ch in text) or len(text) > 64):
            raise FormatError(f'"{text}": names are ASCII without spaces, at most 64 characters')
        return text
    table = bytearray(b'STR\0')
    def ref(text):
        if not check(text):return 0
        offset = len(table);table.extend(text.encode('ascii') + b'\0');return offset
    battle_refs = [[ref(b[key]) for key in STRING_FIELDS] for b in d['battles']]
    head_refs = [ref(d[key]) for key in ('script', 'objects', 'npcs')]
    mo = 0x38;co = mo + 4 * len(d['maps']);bo = co + 4 * len(d['characters']);st = bo + ENTRY_SIZE * len(d['battles'])
    body = bytearray(struct.pack('>14I', MAGIC, d['flags'], d['chapter'], 0, *head_refs,
                                 mo, len(d['maps']), co, len(d['characters']), bo, len(d['battles']), st))
    for m in d['maps']:body += struct.pack('>I', m['map'] | (0x80000000 if m['reward'] else 0) | (0x40000000 if m.get('bit30') else 0))
    for c in d['characters']:body += struct.pack('>I', c['character'] | (0x80000000 if c['reward'] else 0))
    for b, refs in zip(d['battles'], battle_refs):
        body += struct.pack('>11I', b['type'], ENTRY_SIZE, b['result'], b['flag'], b['chain'], b['options'], *refs, b['map'], b['opponent'])
    body += table;struct.pack_into('>I', body, 0x0C, len(body))
    return bytes(body)


def validate(data, name=''):
    if build(parse(data)) != data:raise FormatError('Chapter descriptor edit is not canonical')
    return data


def apply(project, asset_id, data):
    """Store an edited descriptor as one Undo step."""
    from .scene_import import Reader
    asset = project.report['assets'][asset_id]
    if not is_descriptor(asset):raise FormatError('Select a story chapter descriptor (hero_NN.bin / dark_NN.bin)')
    validate(data);project.editable_asset(asset_id)
    reader = Reader(project.report, project);edits = dict(project.edits);original = reader.read(asset_id, False)
    if data == original:edits.pop(str(asset_id), None)
    else:edits[str(asset_id)] = project.store(data)
    if str(asset_id) not in project.state['stock']:project.state['stock'][str(asset_id)] = project.store(original)
    project.change(edits)


def character(index):
    return 'ALL' if index == ALL else (CHARACTERS[index] if 0 <= index < ALL else f'#{index}')


def summary(d):
    side = 'Hunters' if 'scenario_h' in d['script'] else 'Arkz' if 'scenario_d' in d['script'] else ''
    wins = [b for b in d['battles'] if b['result'] == 1]
    maps = ', '.join('m000%03dp' % m['map'] for m in d['maps'])
    text = '%s chapter %d: maps %s; %d story characters allowed; %d battle outcomes' % (
        side, d['chapter'], maps, len(d['characters']), len(d['battles']))
    if wins:text += ' (next chapter after map %s)' % ', '.join(str(b['map']) for b in wins)
    return text
