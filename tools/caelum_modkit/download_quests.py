"""Free Battle quests and download quests: Episode III battle maps made for the server (Teaserv / newserv).

The game's battle maps are MapDefinition records of 0x5A18 bytes (battle_maps.MAP_SIZE; big-endian), stored on the
disc as raw PRS in CardBattleMap/m<NNNNNN>p_<lang>.bin. Teaserv / newserv keep the maps they offer in
system/ep3/maps/<category>/ (newserv src/Episode3/DataIndexes.cc, MapIndex):
  * <anything>-<lang>.mnm (or .bin): raw PRS of one MapDefinition, no header, no checksum; .mnmd / .bind: the same
    record uncompressed. Only the last "-<lang>" (e j f g s) of the name counts; the map number is the record's own
    (+4), and every language file of one number must hold the same gameplay fields (only texts may differ).
  * each category folder has a category.json {"VisibilityFlags", "Name", "Description"}: 0x01 / 0x02 online lists
    (trial / final), 0x04 / 0x08 Download quests menu. The download menu also checks the online bit
    (SendCommands.cc send_ep3_download_quest_menu), so the shipped download folders use 0x0F (DOWNLOAD_FLAGS).
  * the server sends a chosen map to the client as m<NNNNNN>p_<lang>.bin (command A6 type 3, then A7 chunks); the
    client keeps it as a download quest. No client modpack is needed.
A map is a quest (CPU opponents with dialogue, rewards) when its map_category (+0x59DC) is 0, 1 or 2; other values
(the disc's free battles use 0xFF) are free battles (MapDefinition::is_quest).

In a project a new map is an added file DownloadQuests/m<NNNNNN>p_<lang>.bin (kind "Download quest", the disc's
PRS form) per language; it is server-only, so Build Modpack leaves it out and Export Download Quest writes the
.mnm files (and a category folder) for the server.
"""
import json
import unicodedata
import re
from pathlib import Path, PurePosixPath

from .formats import FormatError, prs_decode

MAP_SIZE = 0x5A18
TRIAL_SIZE = 0x41A0
TAG = 0x100
KIND = 'Download quest'
FOLDER = 'DownloadQuests'
LANGUAGES = ('e', 'f', 'g', 'j', 's')
LANGUAGE_NAMES = {'e': 'English', 'f': 'French', 'g': 'German', 'j': 'Japanese', 's': 'Spanish'}
DOWNLOAD_FLAGS = 0x0F
CATEGORY = 0x59DC
FREE_CATEGORY = 0xFF
CATEGORY_NAMES = {0: 'Quest (category 0)', 1: 'Quest (category 1)', 2: 'Quest (category 2)', FREE_CATEGORY: 'Free battle'}
STAGE, MAX_STAGE = 0x0A, 0x12
ENTRY_STATES = 0x5A10
# Text fields (offset, size, label): NUL-padded, Latin-1 (e f g s) or Shift-JIS (j); the description may hold line breaks.
TEXTS = {'name': (0x1DF0, 0x14, 'Name'), 'location': (0x1E04, 0x14, 'Location'),
         'quest_name': (0x1E18, 0x3C, 'Quest name'), 'description': (0x1E54, 0x190, 'Description')}
MESSAGES = {'before': 0x2440, 'after': 0x25D0, 'dispatch': 0x2760}   # one 0x190 text each (map_dialogue.py edits them)
MESSAGE_SIZE = 0x190
REWARDS, REWARD_COUNT = 0x59B0, 16
FILE_NAME = re.compile(r'(?:.*[-_])?([efgjs])\.(mnm|bin|mnmd|bind)', re.I)
PATH = re.compile(r'DownloadQuests/m(\d{6})p_([efgjs])\.bin')


def encoding(lang):
    if lang not in LANGUAGES:raise FormatError(f'Unknown map language {lang!r}')
    return 'shift_jis' if lang == 'j' else 'latin-1'


def check(data):
    """FormatError unless data is one final-format MapDefinition."""
    if len(data) == TRIAL_SIZE:
        raise FormatError('This is a trial-edition map (0x41A0 bytes); only final-edition maps (0x5A18) can be used')
    if len(data) != MAP_SIZE:
        raise FormatError(f'A battle map is 0x{MAP_SIZE:X} bytes; this one is 0x{len(data):X}')
    if int.from_bytes(data[0:4], 'big') != TAG:
        raise FormatError('This map does not start with the final-edition tag 0x100')
    if not 3 <= data[8] <= 16 or not 3 <= data[9] <= 16:
        raise FormatError('This map has an unsupported size')
    return data


def decode_file(name, raw):
    """(map bytes, language) of a server map file (.mnm / .bin PRS, .mnmd / .bind raw) or a disc m######p_<l>.bin."""
    match = FILE_NAME.fullmatch(PurePosixPath(name.replace('\\', '/')).name)
    if not match:
        raise FormatError('A map file name ends in -<language>.mnm (e j f g s; .bin, .mnmd or .bind also work)')
    lang, ext = match[1].lower(), match[2].lower()
    if ext in ('mnmd', 'bind'):
        data = bytes(raw)
    else:
        try:
            data, _ = prs_decode(raw, 0)
        except Exception as error:
            raise FormatError(f'{name}: not a PRS-compressed map ({error})') from error
        data = bytes(data)
    return check(data), lang


def compress(data):
    from prs_encode import compress as prs
    out = prs(check(data))
    if bytes(prs_decode(out, 0)[0]) != data:
        raise FormatError('PRS compression did not round-trip')
    return out


def number(data):
    return int.from_bytes(data[4:8], 'big')


def text(data, key, lang):
    offset, size, _ = TEXTS[key]
    raw = data[offset:offset + size].split(b'\0', 1)[0]
    out = raw.decode(encoding(lang), 'replace')
    if lang != 'j' and any(unicodedata.category(c).startswith('C') and c not in '\n\r\t' for c in out):
        try:   # an English file with Japanese text (Teaserv's e901 quest name): Shift-JIS reads it
            return raw.decode('shift_jis')
        except UnicodeError:
            pass
    return out


def info(data, lang='e'):
    check(data)
    category = data[CATEGORY]
    players = [data[ENTRY_STATES + 2 * i] for i in range(4)]
    return {'number': number(data), 'width': data[8], 'height': data[9], 'stage': data[STAGE], 'category': category,
            'quest': category <= 2, 'kind': CATEGORY_NAMES.get(category, f'Free battle (category {category})'),
            'cpu_slots': sum(1 for p in players if p == 3), 'human_slots': sum(1 for p in players if p in (0, 1)),
            'rewards': [int.from_bytes(data[REWARDS + 2 * i:REWARDS + 2 * i + 2], 'big') for i in range(REWARD_COUNT)
                        if data[REWARDS + 2 * i:REWARDS + 2 * i + 2] != b'\xff\xff'],
            **{key: text(data, key, lang) for key in TEXTS}}


def set_text(data, key, value, lang):
    """data with a text field set; FormatError when it does not fit or encode."""
    offset, size, label = TEXTS[key]
    if not isinstance(value, str):raise FormatError(f'{label} must be text')
    allowed = '\n' if key == 'description' else ''
    if any(unicodedata.category(c).startswith('C') and c not in allowed for c in value):
        raise FormatError(f'{label}: no control characters' + ('' if allowed else ' or line breaks'))
    try:
        raw = value.encode(encoding(lang), 'strict')
    except UnicodeError as error:
        raise FormatError(f'{label} cannot be written in {LANGUAGE_NAMES[lang]} map text ({error.reason})') from error
    if len(raw) >= size:
        raise FormatError(f'{label} allows at most {size - 1} bytes in {LANGUAGE_NAMES[lang]} (Japanese characters take two); '
                          f'this is {len(raw)}')
    out = bytearray(data)
    if text(data, key, lang) != value:   # unchanged text keeps its stock bytes (color codes, odd padding)
        out[offset:offset + size] = raw.ljust(size, b'\0')
    return bytes(out)


def disc_numbers(report):
    """Map numbers of the disc's battle maps (a new map needs another number)."""
    out = set()
    for a in report['assets'][:report.get('assets_count', len(report['assets']))]:
        m = re.fullmatch(r'CardBattleMap/m(\d{6})p_[efgjs]\.bin', a['name']) if a.get('depth') == 0 else None
        if m:out.add(int(m[1]))
    return out


def project_maps(project):
    """{number: {lang: asset}} of the download quests the project adds (present ones)."""
    out = {}
    for a in project.report['assets'][project.disc_count:]:
        m = PATH.fullmatch(a['name'])
        if m and a['kind'] == KIND and project.new_file_present(a['id']):
            out.setdefault(int(m[1]), {})[m[2]] = a
    return out


def templates(report, project=None, lang='e'):
    """[(label, source)] of the disc's battle maps: source ('disc', number). Quests (category <= 2) first."""
    from .catalog import resolve
    rows = []
    for a in report['assets'][:report.get('assets_count', len(report['assets']))]:
        m = re.fullmatch(r'CardBattleMap/m(\d{6})p_' + lang + r'\.bin', a['name']) if a.get('depth') == 0 else None
        if not m:continue
        try:
            data, _ = decode_file(a['name'], resolve(report, a['id']))
        except FormatError:
            continue
        i = info(data, lang)
        rows.append((not i['quest'], i['number'], f"{i['number']}: {i['name'] or '(no name)'} · {i['location']} · {i['kind']} · "
                     f"{i['width']}x{i['height']}" + (f" · {i['cpu_slots']} CPU" if i['cpu_slots'] else ''), ('disc', i['number'])))
    return [(label, source) for _, _, label, source in sorted(rows)]


def disc_languages(report, number_):
    """{lang: map bytes} of a disc map in every language the disc has."""
    from .catalog import resolve
    out = {}
    for a in report['assets'][:report.get('assets_count', len(report['assets']))]:
        m = re.fullmatch(r'CardBattleMap/m(\d{6})p_([efgjs])\.bin', a['name']) if a.get('depth') == 0 else None
        if m and int(m[1]) == number_:
            out[m[2]] = decode_file(a['name'], resolve(report, a['id']))[0]
    return out


def read_files(paths):
    """{lang: map bytes} from server map files (one map: the same number in every file)."""
    out = {}
    for p in paths:
        data, lang = decode_file(str(p), Path(p).read_bytes())
        if lang in out:raise FormatError(f'Two {LANGUAGE_NAMES[lang]} files were chosen')
        out[lang] = data
    if len({number(d) for d in out.values()}) > 1:
        raise FormatError('These files hold different maps (map numbers differ); choose the language files of one map')
    return out


def siblings(path):
    """The other language files of a server map file beside it (same name except the language letter)."""
    p = Path(path)
    m = re.fullmatch(r'(.*[-_])([efgjs])(\.\w+)', p.name, re.I)
    if not m:return [p]
    found = [p.with_name(m[1] + lang + m[3]) for lang in LANGUAGES]
    return [f for f in found if f.is_file()] or [p]


# The per-language parts of a map (newserv MapDefinition::assert_semantically_equivalent): the four texts, the three
# messages, the CPU dialogue (map_dialogue.py) and the CPU deck names (the first 0x18 bytes of each deck).
LANGUAGE_SPANS = ([(o, o + s) for o, s, _ in TEXTS.values()] + [(o, o + MESSAGE_SIZE) for o in MESSAGES.values()]
                  + [(0x28F0, 0x59B0)] + [(0x1FE8 + i * 0x58, 0x1FE8 + i * 0x58 + 0x18) for i in range(3)])
# What only a download quest may change against its template (besides the map editors' own fields): the language
# parts, the reward cards, the kind (map_category) and the stage.
QUEST_SPANS = LANGUAGE_SPANS + [(REWARDS, REWARDS + 2 * REWARD_COUNT), (CATEGORY, CATEGORY + 1), (STAGE, STAGE + 1),
                                (0x59D0, 0x59D8), (0x59E0, 0x5A10)]   # level overrides, unavailable characters (map_rewards.py)


def _blank(data, spans):
    b = bytearray(data)
    for a, z in spans:b[a:z] = bytes(z - a)
    return bytes(b)


def sync(source, target):
    """target with every gameplay byte of source (the language parts stay target's): a map editor's change to one
    language file, applied to the quest's other languages."""
    out = bytearray(source)
    for a, z in LANGUAGE_SPANS:out[a:z] = target[a:z]
    return bytes(out)


def masked(stock, current):
    """stock with current's QUEST_SPANS: the map editors' checks (battle_maps.validate) then see only their own fields."""
    out = bytearray(stock)
    for a, z in QUEST_SPANS:out[a:z] = current[a:z]
    return bytes(out)


def semantic_check(maps):
    """FormatError unless the language versions differ only in texts (the server rejects the others)."""
    first = None
    for lang, data in maps.items():
        m = _blank(data, LANGUAGE_SPANS)
        if first is None:first = (lang, m)
        elif m != first[1]:
            raise FormatError(f'The {LANGUAGE_NAMES[lang]} and {LANGUAGE_NAMES[first[0]]} versions differ outside their texts')


def compatible(maps):
    """The languages of maps that the server takes together with the English one (or the first): two disc maps (512,
    532) have a Japanese version that differs outside its texts."""
    if not maps:return []
    base = 'e' if 'e' in maps else sorted(maps)[0]
    out = []
    for lang in sorted(maps):
        try:
            semantic_check({base: maps[base], lang: maps[lang]})
            out.append(lang)
        except FormatError:
            pass
    return out


def make(template, new_number, texts=None, category=None, stage=None, english_for_all=True):
    """{lang: map bytes}: the template's languages with a new number, the texts {lang: {key: text}} (a text given for
    'e' only is used for every Latin-1 language without its own), category and stage."""
    if type(new_number) is not int or not 1 <= new_number <= 999999:
        raise FormatError('The map number is 1-999999')
    if category is not None and (type(category) is not int or not 0 <= category <= 0xFF):
        raise FormatError('The map kind is 0, 1, 2 (quest) or 255 (free battle)')
    if stage is not None and (type(stage) is not int or not 0 <= stage <= MAX_STAGE):
        raise FormatError('A map\'s stage is 0-18')
    texts = texts or {}
    out = {}
    for lang, data in template.items():
        d = bytearray(check(data))
        d[4:8] = new_number.to_bytes(4, 'big')
        if category is not None:d[CATEGORY] = category
        if stage is not None:d[STAGE] = stage
        d = bytes(d)
        given = dict(texts.get('e', {})) if lang != 'j' and english_for_all else {}
        given.update(texts.get(lang, {}))
        for key, value in given.items():
            d = set_text(d, key, value, lang)
        out[lang] = d
    semantic_check(out)
    return out


def path(number_, lang):
    return f'{FOLDER}/m{number_:06d}p_{lang}.bin'


def add(project, maps):
    """Add the maps {lang: bytes} to the project (one Undo step); returns their asset ids."""
    numbers = {number(d) for d in maps.values()}
    if len(numbers) != 1:raise FormatError('All languages of a download quest have one map number')
    n = numbers.pop()
    if n in disc_numbers(project.report):
        raise FormatError(f'Map {n} is one of the disc\'s battle maps; a download quest needs a number of its own')
    if n in project_maps(project):
        raise FormatError(f'This project already has download quest {n}')
    files = [(path(n, lang), KIND, compress(data)) for lang, data in sorted(maps.items())]
    ids = project.add_files(files, note=f'New download quest {n}')
    for asset_id, (_, _, packed) in zip(ids, files):   # the map as made is its stock: the map editors' Restore and checks
        project.state['stock'][str(asset_id)] = project.store(packed)
    return ids


def stock(project, asset_id):
    """The map an added download quest file was made as (its stock for the map editors), else its current map."""
    digest = project.state.get('stock', {}).get(str(asset_id))
    raw = project.object(digest) if digest else b''
    if not raw:return current(project, asset_id)
    return decode_file(project.report['assets'][asset_id]['name'], raw)[0]


def language_of(project, asset_id):
    """The language of a project download quest file, or None for any other asset."""
    if not project.is_new_file(asset_id) or not 0 <= asset_id < len(project.report['assets']):return None
    asset = project.report['assets'][asset_id]
    m = PATH.fullmatch(asset['name']) if asset['kind'] == KIND else None
    return m[2] if m else None


def store_edits(project, changes):
    """Project edits {asset id: PRS bytes} for map changes {download quest asset id: map bytes}: every changed file,
    and its gameplay bytes copied into the quest's other language files (sync), so the server keeps taking them."""
    out = {}
    for asset_id, data in changes.items():
        check(data)
        m = PATH.fullmatch(project.report['assets'][asset_id]['name'])
        siblings_ = project_maps(project).get(int(m[1]), {})
        for lang, sibling in siblings_.items():
            if sibling['id'] == asset_id or sibling['id'] in changes:continue
            other = current(project, sibling['id'])
            synced = sync(data, other)
            if synced != other:out[sibling['id']] = compress(synced)
        out[asset_id] = compress(data)
    return out


def current(project, asset_id):
    """The map bytes of an added download quest file as the project has it."""
    if str(asset_id) not in project.edits:raise FormatError('This download quest was removed (Undo); Redo brings it back')
    data, _ = decode_file(project.report['assets'][asset_id]['name'], project.object(project.edits[str(asset_id)]))
    return data


def edit(project, number_, *, new_number=None, texts=None, category=None, stage=None):
    """Change a project download quest (every language; one Undo step). Renumbering is New Quest with it as template."""
    files = project_maps(project).get(number_)
    if not files:raise FormatError(f'No download quest {number_} in this project')
    maps = {lang: current(project, a['id']) for lang, a in files.items()}
    if new_number not in (None, number_):
        raise FormatError('To give a download quest another number, make a new quest from it (New Quest…) and remove this one with Undo')
    changed = make(maps, number_, texts, category, stage, english_for_all=False)
    edits = {a['id']: compress(changed[lang]) for lang, a in files.items() if changed[lang] != maps[lang]}
    if edits:   # an added file's content is its edit entry
        state = dict(project.edits)
        for asset_id, data in edits.items():state[str(asset_id)] = project.store(data)
        project.change(state)
    return sorted(edits)


def file_name(number_, lang):
    """Teaserv's naming (e901-gc3-e.mnm)."""
    return f'e{number_}-gc3-{lang}.mnm'


def export(maps, folder, category_name=None, description=''):
    """Write <folder>/e<N>-gc3-<lang>.mnm for each language; with category_name, <folder> is a category folder and
    gets a category.json (kept when it exists). Returns the written paths."""
    folder = Path(folder)
    semantic_check(maps)
    folder.mkdir(parents=True, exist_ok=True)
    written = []
    if category_name is not None and not (folder / 'category.json').exists():
        (folder / 'category.json').write_text(json.dumps({'VisibilityFlags': DOWNLOAD_FLAGS, 'Name': category_name,
                                                          'Description': description or category_name}, indent=2), encoding='utf-8')
        written.append(folder / 'category.json')
    for lang, data in sorted(maps.items()):
        target = folder / file_name(number(data), lang)
        target.write_bytes(compress(data))
        written.append(target)
    return written
