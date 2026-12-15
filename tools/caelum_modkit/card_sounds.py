"""Creature card sounds (pso_ep3_caelum_card_sounds.md) and Caelum's caelum_card_sound.txt.

How the game plays them (PAL): each creature figure class plays its own sounds from its functions - mostly
OnActionFlags (the motion's action flags: attack, hit, death) and MotionTick - by calling PSO3_SE_Play 80130608 with a
constant sound id in r3 and the figure's position (fig + 0x174) in r4. There is no per-card table: every card of a
class sounds the same. This module finds those calls in the class's functions (a bl to SE_Play with r3 set by
li / lis / ori / addi shortly before, the scan of tools/build_modkit_sound_names.py).

Caelum (runtime/figure_skin.h, figure_sound_call) reads caelum_card_sound.txt: "<card id> <sound id> <replacement>"
per line, the replacement being another sound id, "-" (silent) or a WAV file of the modpack (PCM 8 / 16-bit, mono or
stereo; Caelum mixes it with the sound effects). It finds the figure from SE_Play's position argument, so only the
calls that pass the figure's position are changed - the ones listed here.
"""
from functools import lru_cache
import io, json, re, struct, wave
from pathlib import Path

from .formats import FormatError

SOUND_FILE = 'caelum_card_sound.txt'
SE_PLAY = 0x80130608
WAV_LIMIT = 8 * 1024 * 1024      # runtime/figure_skin.h FIGURE_SOUND_WAV_LIMIT
ROOT = Path(__file__).resolve().parents[2]


@lru_cache(None)
def region_table(code):
    """The USA ('E') / Japan ('J') addresses of the code and data read here (region_tables.json, written by
    tools/make_modkit_region_tables.py from the port's PAL/NTSC/JPN maps), else None (PAL reads its own addresses)."""
    if code == 'P':
        return None
    table = json.loads(Path(__file__).with_name('region_tables.json').read_text(encoding='utf-8'))['regions'].get(code)
    if table is None:
        raise FormatError(f'No addresses known for disc region {code}')
    return table['card_sounds']


def _region(report):
    return region_table(str(report['identity'].get('disc_id', ''))[3:4])


@lru_cache(None)
def _symbols():
    out = []
    for line in (ROOT / 'ghidra_scripts/ApplyPsoNames.txt').read_text(encoding='utf-8', errors='replace').splitlines():
        m = re.match(r'([0-9A-Fa-f]{8})\s+(\S+)', line)
        if m:
            out.append((int(m.group(1), 16), m.group(2)))
    out.sort()
    return out


def _dol(report):
    from .character_catalog import find_root
    from .catalog import resolve
    return bytes(resolve(report, find_root(report, 'PsoV3.dol')['id']))


def _text(dol):
    offsets = struct.unpack_from('>18I', dol, 0); addresses = struct.unpack_from('>18I', dol, 0x48)
    sizes = struct.unpack_from('>18I', dol, 0x90)
    return [(offsets[i], addresses[i], sizes[i]) for i in range(7) if sizes[i]]


def _word(dol, sections, address):
    for off, base, size in sections:
        if base <= address < base + size:
            return struct.unpack_from('>I', dol, off + address - base)[0]
    return None


def _r3_before(dol, sections, at):
    """The constant in r3 before the bl at `at` (li / lis+ori / lis+addi within 16 instructions), else None."""
    low = None
    for back in range(1, 17):
        w = _word(dol, sections, at - back * 4)
        if w is None: return None
        op, rd, ra, imm = w >> 26, (w >> 21) & 31, (w >> 16) & 31, w & 0xFFFF
        if op == 18 or w == 0x4E800020: return None
        if op == 24 and rd == 3 and ra == 3: low = imm
        elif op == 14 and rd == 3 and ra == 3: low = imm - 0x10000 if imm & 0x8000 else imm
        elif op == 15 and rd == 3 and ra == 0: return ((imm << 16) + (low or 0)) & 0xFFFFFFFF
        elif op == 14 and rd == 3 and ra == 0: return (imm - 0x10000 if imm & 0x8000 else imm) & 0xFFFFFFFF
        elif rd == 3 and op in (31, 32, 33, 40, 41, 21): return None
    return None


def class_sounds(report, cls):
    """[{'id', 'function', 'address'}] of the SE_Play calls with a constant id in the class's functions, in address
    order, one row per distinct (function, id)."""
    key = (id(report), cls)
    if key not in _CACHE:
        _CACHE[key] = _class_sounds(cls, report)
    return list(_CACHE[key])


_CACHE = {}


def _class_sounds(cls, report):
    dol = _dol(report);sections = _text(dol)
    prefix = f'PSO3_{cls}_';region = _region(report)
    if region is None:   # PAL: the symbol file's addresses, each function up to the next symbol
        symbols = _symbols()
        spans = [(start, symbols[k + 1][0] if k + 1 < len(symbols) else start + 0x1000, name)
                 for k, (start, name) in enumerate(symbols) if name.startswith(prefix)]
        se_play = SE_PLAY
    else:   # USA / Japan: the same functions at their own addresses
        spans = sorted((int(start, 16), int(end, 16), name) for name, (start, end) in region['functions'].items()
                       if name.startswith(prefix))
        se_play = int(region['se_play'], 16)
    rows, seen = [], set()
    for start, end, name in spans:
        for at in range(start, min(end, start + 0x4000), 4):
            w = _word(dol, sections, at)
            if w is None or w >> 26 != 18 or w & 3 != 1: continue
            disp = w & 0x03FFFFFC
            if disp & 0x02000000: disp -= 0x04000000
            if (at + disp) & 0xFFFFFFFF != se_play: continue
            value = _r3_before(dol, sections, at)
            if value is None or (name, value) in seen: continue
            seen.add((name, value))
            rows.append({'id': value, 'function': name[5:], 'address': at})
    return tuple(rows)


def card_sounds(report, card):
    """The sounds of a creature card's figure: class_sounds of its figure class (raises FormatError)."""
    from . import card_models
    row = (card_models.catalog(report).get('creatures') or {}).get(card)
    if row is None:
        raise FormatError(f'Card {card} has no creature figure: only creature cards have figure sounds')
    return class_sounds(report, row['class'])


def wav_pcm(data):
    """A WAV as Caelum takes it: PCM 8 / 16-bit, mono or stereo, 8000-48000 Hz -> 16-bit WAV bytes (raises)."""
    try:
        with wave.open(io.BytesIO(data)) as w:
            channels, width, rate, frames = w.getnchannels(), w.getsampwidth(), w.getframerate(), w.getnframes()
            pcm = w.readframes(frames)
    except (wave.Error, EOFError) as error:
        raise FormatError(f'Not a PCM WAV file: {error}') from None
    if channels not in (1, 2) or width not in (1, 2) or not 8000 <= rate <= 48000 or not frames:
        raise FormatError('Use a PCM WAV, 8 or 16-bit, mono or stereo, 8000-48000 Hz')
    if width == 1:   # unsigned 8-bit -> signed 16-bit
        pcm = struct.pack(f'<{len(pcm)}h', *((b - 128) << 8 for b in pcm))
    out = io.BytesIO()
    with wave.open(out, 'wb') as w:
        w.setnchannels(channels);w.setsampwidth(2);w.setframerate(rate);w.writeframes(pcm)
    data = out.getvalue()
    if len(data) > WAV_LIMIT:
        raise FormatError(f'The sound is {len(data):,} bytes; Caelum takes at most {WAV_LIMIT:,}')
    return data


def import_wav(project, data):
    """Store a sound file for the pack: ('csnd_<hash>.wav', project object)."""
    import hashlib
    pcm = wav_pcm(data)
    return f'csnd_{hashlib.sha256(pcm).hexdigest()[:8]}.wav', project.store(pcm)


def check(report, base, sounds):
    """Validate [{'id', 'replace': {'id'} | {'mute': True} | {'file', 'object'}}] for a card whose figure is base's."""
    if not sounds:
        return []
    known = {s['id'] for s in card_sounds(report, base)}
    out = []
    for s in sounds:
        rep = s.get('replace') or {}
        if s.get('id') not in known:
            raise FormatError(f"Sound {s.get('id')!r} is not one of the base creature's sounds")
        if not (('id' in rep and type(rep['id']) is int and 0 <= rep['id'] <= 0xFFFFFFFF) or rep.get('mute') is True
                or (re.fullmatch(r'csnd_[0-9a-f]{8}\.wav', str(rep.get('file', ''))) and rep.get('object'))):
            raise FormatError(f"Sound 0x{s['id']:X} has no valid replacement")
        out.append({'id': s['id'], 'replace': dict(rep)})
    return out


def sound_text(rules):
    """caelum_card_sound.txt bytes for [(card id, sound id, replacement dict)]."""
    lines = ['# card -> sound id -> replacement (another sound id, - for silent, or a WAV of this pack)']
    for card, sound, rep in rules:
        what = f"0x{rep['id']:X}" if 'id' in rep else '-' if rep.get('mute') else rep['file']
        lines.append(f'{card} 0x{sound:X} {what}')
    return ('\n'.join(lines) + '\n').encode('ascii')


def pack_files(project, sounds):
    return {s['replace']['file'].lower(): (s['replace']['file'], project.object(s['replace']['object']))
            for s in sounds or () if s['replace'].get('file')}


# ---- playing a sound id (the New Card wizard's Play) ----
# How the game turns a sound id into a MusyX effect (PAL, decompiled 2026-11-25): PSO3_SE_StartById 80131C04 masks
# the id with 0xBFFF00FF (bits 8-14 are a volume cut, bit 15 and bit 30 flags) and queues (id >> 16, id & 0xFF);
# PSO3_SE_VoiceUpdate 8014C71C asks PSO3_Table_LookupRangeOffset 8014B754 for the effect: id >> 16 picks a
# {first, last} effect range - categories 0, 1, 2, 5 from the table at 8045A2C0, category 3 per stage from 8045A2DC,
# 4 per stage from 8045A330, 6 per stage from 8045A384 - and the low byte is the offset into it (refused past the
# end); then sndFXStartParaInfo 80354ACC plays that effect. An effect is a macro in its group's .pool; the macro's
# StartSample commands (opcode 0x10) name the samples (runtime/host_audio.c fx_start plays the same chain).
RANGE_TABLES = {'fixed': 0x8045A2C0, 3: 0x8045A2DC, 4: 0x8045A330, 6: 0x8045A384}
STAGES = 21


def _all_sections(dol):
    offsets = struct.unpack_from('>18I', dol, 0); addresses = struct.unpack_from('>18I', dol, 0x48)
    sizes = struct.unpack_from('>18I', dol, 0x90)
    return [(offsets[i], addresses[i], sizes[i]) for i in range(18) if sizes[i]]


def effect_ranges(report):
    """{category: (first effect, last effect)}. Categories 3 and 4 depend on the stage: the range most stages use
    (category 3, the creature sounds: every battle stage but one shares it)."""
    key = (id(report), 'ranges')
    if key not in _CACHE:
        dol = _dol(report);sections = _all_sections(dol);region = _region(report)
        tables = RANGE_TABLES if region is None else \
            {('fixed' if k == 'fixed' else int(k)): int(v, 16) for k, v in region['range_tables'].items()}
        def pair(pointer):
            if not pointer:return None
            first, last = _word(dol, sections, pointer), _word(dol, sections, pointer + 4)
            return (first, last) if first is not None and last is not None else None
        out = {}
        for category in (0, 1, 2, 5):
            found = pair(_word(dol, sections, tables['fixed'] + 4 * category))
            if found:out[category] = found
        for category in (3, 4, 6):
            seen = [pair(_word(dol, sections, tables[category] + 4 * stage)) for stage in range(STAGES)]
            seen = [s for s in seen if s]
            if seen:out[category] = max(set(seen), key=seen.count)
        _CACHE[key] = out
    return dict(_CACHE[key])


def effect_of(report, sound):
    """The MusyX effect id a sound id plays (None when the game would play nothing)."""
    request = sound & 0xBFFF00FF
    found = effect_ranges(report).get(request >> 16)
    if not found:return None
    effect = found[0] + (request & 0xFFFF)
    return effect if effect <= found[1] else None


def _macro_samples(pool):
    """{macro id: [sample ids of its StartSample commands]} from a group's .pool."""
    out = {}
    at = struct.unpack_from('>I', pool, 0)[0]
    while at + 8 <= len(pool):
        size = struct.unpack_from('>I', pool, at)[0]
        if size == 0xFFFFFFFF or size < 8 or at + size > len(pool):break
        ident = struct.unpack_from('>H', pool, at + 4)[0]
        out[ident] = [pool[c + 2] | pool[c + 1] << 8 for c in range(at + 8, at + size - 7, 8) if pool[c + 3] == 0x10]
        at += size
    return out


def _groups(report):
    """{group name: {'proj', 'pool', 'sdir', 'samp': asset id}} of sound.bin."""
    out = {}
    for asset in report['assets']:
        if asset.get('parent') is None or asset['locator'][0].get('path', '').lower() != 'sound.bin':continue
        stem, _, suffix = asset['name'].rpartition('.')
        if suffix in ('proj', 'pool', 'sdir', 'samp'):out.setdefault(stem, {})[suffix] = asset['id']
    return {k: v for k, v in out.items() if len(v) == 4}


def effect_sample(report, effect):
    """(group name, sample id) the effect starts first, or None."""
    from .catalog import resolve
    key = (id(report), 'effects')
    if key not in _CACHE:
        table = {}
        for name, ids in _groups(report).items():
            proj, pool = resolve(report, ids['proj']), resolve(report, ids['pool'])
            macros = _macro_samples(pool)
            start = struct.unpack_from('>I', proj, 0x1C)[0];count = struct.unpack_from('>H', proj, start)[0]
            for k in range(count):
                fx, macro = struct.unpack_from('>HH', proj, start + 4 + k * 10)
                samples = macros.get(macro & 0x3FFF) or []
                if samples:table.setdefault(fx, (name, samples[0]))
        _CACHE[key] = table
    return _CACHE[key].get(effect)


def sound_wav(report, project, sound):
    """WAV bytes of what a sound id plays (the first sample of its effect, as the project has it), or raises."""
    from . import musyx
    effect = effect_of(report, sound)
    if effect is None:raise FormatError(f'Sound 0x{sound:X} plays nothing the Modkit can find')
    found = effect_sample(report, effect)
    if found is None:raise FormatError(f'Sound 0x{sound:X} (effect {effect}) starts no sample')
    group, sample = found
    ids = _groups(report)[group]
    if project is not None:
        sdir, samp = project.sound_bytes(ids['sdir'])
    else:
        from .catalog import resolve
        sdir, samp = resolve(report, ids['sdir']), resolve(report, ids['samp'])
    row = next((r for r in musyx.samples(sdir) if r['id'] == sample), None)
    if row is None:raise FormatError(f'Sample {sample} of {group} is missing')
    return musyx.to_wav(sdir, samp, row['index'])
