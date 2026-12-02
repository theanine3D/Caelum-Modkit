"""CPU dialogue and messages of a battle map (download quests: the Dialogue… window, Project.edit_map_dialogue).

From the game's code (PAL; the map being played is copied to 0x804EBF68):
* PSO3_MapMsg_PickLine 0x802F15E0 (port_a84_802F15E0, caelum/port/sys/rec84.c): the map's speech table is at map
  +0x28F0, one group of 0x1040 bytes per CPU deck (group = the speaker's deck, 0-2, from 0x80269C98), 16 records of
  0x104 bytes of which the first 13 are searched: {s16 situation, s16 chance, 4 lines of 0x40 bytes}. The first record
  whose situation matches is used; a random roll against chance (percent) decides whether it speaks; it then picks one
  of the lines before the first empty one or one starting with '^'. PSO3_MapMsg_HasAnyDialogue 0x802F14BC
  (port_bat6b_802F14BC): a map has dialogue when any searched record has situation >= 0.
* Situations 0-12 are shared with the per-chapter AI talk (PSO3_Speech_PickLine 0x802F190C; raised through
  PSO3_Speech_Raise 0x802F1DEC; ANALYSIS_PROGRESS.md "Speech situations"). The labels below are descriptive: the
  self / partner reading of the relation value is not settled.
* The three messages (newserv MapDefinition: before_message +0x2440, after_message +0x25D0, dispatch_message +0x2760,
  0x190 bytes each) are shown before the battle, after it, and when the player picks a deck ("You can only dispatch ...").
Texts are NUL-padded Latin-1 (e f g s) or Shift-JIS (j), like the map's names (download_quests.TEXTS).
"""
import unicodedata

from .formats import FormatError

TABLE, GROUP, RECORD, RECORDS, SEARCHED, LINES, LINE = 0x28F0, 0x1040, 0x104, 16, 13, 4, 0x40
MESSAGES = {'before': (0x2440, 'Before the battle'), 'after': (0x25D0, 'After the battle'),
            'dispatch': (0x2760, 'When choosing a deck')}
MESSAGE_SIZE = 0x190
SITUATIONS = {
    0: 'Situation 0 (no caller found)',
    1: 'Battle event, opponent side (newserv: battle start against the player)',
    2: 'Result of the turn check, relation 2',
    3: 'A card costing 6 or more is played',
    4: 'HP drops by 5 or more',
    5: 'After the damage step',
    6: 'HP falls below half',
    7: 'An attack does no damage (guarded)',
    8: 'Battle event, ally side (newserv: battle start beside the player)',
    9: 'Result of the turn check, relation 1',
    10: 'An attack does no damage (guarded), partner',
    11: 'HP drops by 5 or more, partner',
    12: 'Another damage case',
}


def _encoding(lang):
    return 'shift_jis' if lang == 'j' else 'latin-1'


def _read(raw, lang):
    raw = raw.split(b'\0', 1)[0]
    out = raw.decode(_encoding(lang), 'replace')
    if lang != 'j' and any(unicodedata.category(c).startswith('C') and c not in '\n\r\t' for c in out):
        try:
            return raw.decode('shift_jis')
        except UnicodeError:
            pass
    return out


def _write(text, size, lang, label, newlines=False):
    if not isinstance(text, str):raise FormatError(f'{label} must be text')
    if any(unicodedata.category(c).startswith('C') and not (newlines and c in '\n\r') for c in text):
        raise FormatError(f'{label}: no control characters' + ('' if newlines else ' or line breaks'))
    try:
        raw = text.encode(_encoding(lang), 'strict')
    except UnicodeError as error:
        raise FormatError(f'{label} cannot be written in this language\'s map text ({error.reason})') from error
    if len(raw) >= size:
        raise FormatError(f'{label} allows at most {size - 1} bytes (Japanese characters take two); this is {len(raw)}')
    return raw.ljust(size, b'\0')


def _s16(data, at):
    return int.from_bytes(data[at:at + 2], 'big', signed=True)


def record_at(group, index):
    return TABLE + group * GROUP + index * RECORD


def parse(data, lang):
    """{'messages': {key: text}, 'groups': [[{'record', 'situation', 'chance', 'lines'}] per CPU deck]} (searched
    records with a situation >= 0)."""
    groups = []
    for g in range(3):
        rows = []
        for i in range(SEARCHED):
            at = record_at(g, i)
            situation = _s16(data, at)
            if situation < 0:continue
            rows.append({'record': i, 'situation': situation, 'chance': _s16(data, at + 2),
                         'lines': [_read(data[at + 4 + k * LINE:at + 4 + (k + 1) * LINE], lang) for k in range(LINES)]})
        groups.append(rows)
    return {'messages': {k: _read(data[o:o + MESSAGE_SIZE], lang) for k, (o, _) in MESSAGES.items()}, 'groups': groups}


def update(data, changes, lang):
    """data with changes {'messages': {key: text}, 'groups': {group: {situation: {'chance', 'lines'} or None}}}: a
    situation gets its record (or the first unused searched one), None turns it off. Unchanged texts keep their bytes."""
    out = bytearray(data)
    current = parse(data, lang)
    for key, text in (changes.get('messages') or {}).items():
        if key not in MESSAGES:raise FormatError(f'Unknown message {key!r}')
        offset, label = MESSAGES[key]
        if text != current['messages'][key]:
            out[offset:offset + MESSAGE_SIZE] = _write(text, MESSAGE_SIZE, lang, label, newlines=True)
    for group, situations in (changes.get('groups') or {}).items():
        group = int(group)
        if not 0 <= group < 3:raise FormatError('CPU groups are 0-2')
        for situation, value in situations.items():
            situation = int(situation)
            if situation not in SITUATIONS:raise FormatError('Situations are 0-12')
            rows = parse(bytes(out), lang)['groups'][group]
            row = next((r for r in rows if r['situation'] == situation), None)
            if value is None:
                if row is not None:
                    at = record_at(group, row['record'])
                    out[at:at + 4] = b'\xff\xff\xff\xff'
                continue
            chance, lines = value.get('chance'), value.get('lines')
            if type(chance) is not int or not 0 <= chance <= 100:raise FormatError('Chance is 0-100 (percent)')
            if not isinstance(lines, list) or len(lines) > LINES:raise FormatError(f'At most {LINES} lines')
            lines = list(lines) + [''] * (LINES - len(lines))
            if row is None:
                used = {r['record'] for r in rows}
                free = next((i for i in range(SEARCHED) if i not in used), None)
                if free is None:raise FormatError('All 13 dialogue records of this CPU are in use')
                at = record_at(group, free)
                old = [''] * LINES
            else:
                at = record_at(group, row['record'])
                old = row['lines']
            out[at:at + 2] = situation.to_bytes(2, 'big', signed=True)
            out[at + 2:at + 4] = chance.to_bytes(2, 'big', signed=True)
            for k, text in enumerate(lines):
                if row is None or text != old[k]:
                    out[at + 4 + k * LINE:at + 4 + (k + 1) * LINE] = _write(text, LINE, lang, f'Line {k + 1}')
    return bytes(out)
