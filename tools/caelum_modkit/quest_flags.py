"""Story flags: what each of the 8,192 global flags means, where scripts set/clear/test them, and names.

All flags live in one bitmap at 0x804A6A10 (flag N = word N/32, mask 0x80000000 >> N%32): the script opcodes
gset/gclear/grev/gget/glet (``PSO3_QOp_13_gset`` 0x80109AA8 … → ``PSO3_GlobalFlag_Set`` 0x8010C1D0 →
``PSO3_CardBit_Set``) and the engine helpers (``PSO3_GlobalFlag_Test``/``Assign``/``TestBool``) use the same bits.

Engine meanings below come from the game code that reads/writes them (PAL addresses):
  * ``PSO3_TCCEntryCounterSequence_OnOpen`` → ``PSO3_GlobalFlag_TestIfBattleMode2`` 0x802CB640: Entry Counter
    open only with 5000 (Hunters) / 5001 (Arkz).
  * ``PSO3_GlobalFlag_AssignDeckId`` 0x802D2BD4 (each chapter start): clears 500-999 / 1500-1999 (chapter
    flags) and 8008-8032 / 8033-8057 (the chapter's 25 progress checks, ``PSO3_Story_HasProgressCard``).
  * ``PSO3_DeckConfig_SaveActiveSelection`` 0x802D2D4C (story reset per side): clears 50-499 / 1050-1499,
    2000-2249 / 2250-2499, 3000-3249 / 3250-3499, 4000-4249 / 4250-4499 (blocks 0x80422758, +250 for Arkz),
    the side's unlock flags (6000+n) and 8002/8004/8006 or 8003/8005/8007 (lists 0x80422768 / 0x80422778).
  * ``PSO3_GlobalFlag_AssignForCurrentGameData`` 0x802D3048 (debug chapter jump) clears every flag except
    6100-6279, 2500-2999, 3500-3999, 4500-4999 (0x80422718) and 7001-7005 (0x80422740).
  * ``PSO3_DeckCard_AddBatchAndAssignFlag`` 0x802D31D4: story cleared 8000 (Hunters) / 8001 (Arkz) and ending
    reward 8002 / 8003; ``PSO3_Story_GetUnlockVariant`` 0x802CB6F4 tests the other side's clear flag.
  * ``PSO3_StoryEvent_ApplyResult`` 0x802D35C8 sets 8004 / 8005 (chapter won); ``PSO3_Deck_AssignIdIfBattleMode2``
    0x802D29C4 then clears it and 8006 / 8007 and advances the chapter counter.
  * ``PSO3_Scenario_GrantRewardOrFlag`` 0x802D2AE0: 8006 / 8007 = chapter reward granted.
  * ``PSO3_HasUnlockCard6000`` 0x802CB460: 6000+n (n 0-41) = story unlock n.
  * ``PSO3_GlobalFlag_TestBoolViaThunk2`` 0x802CB3A0 tests 7000 at battle end, post-battle save and auction
    eligibility; ``PSO3_GlobalFlag_TestBoolViaThunk`` 0x802CB2E0 tests 7006 (character select "backup available").
Map flags: 2000+map = offered at the Entry Counter (TMapListLoader_BuildMapList -> HasCard_ByKind(map, 0); bases
0x80422060 = 2000/3000/4000), 3000+map = played and 4000+map = won (DeckCard_AddBatch / DeckCard_AddFromDraft).
"""
import re
from .formats import FormatError

COUNT = 0x2000
SIDES = ('Hunters', 'Arkz')

FIXED = {
    5000: ('Entry Counter open (Hunters)', 'The Entry Counter menu opens only while this is set (TCCEntryCounterSequence_OnOpen). Chapter scripts clear it on entry and set it when the chapter\'s battles are ready.'),
    5001: ('Entry Counter open (Arkz)', 'As 5000, for the Arkz story.'),
    7000: ('Battle-end check 7000', 'Tested by the game at battle end (ratings), in the post-battle save and for auction eligibility; meaning not decoded.'),
    7006: ('Character backup available', 'Tested by the single-player character select (IsBackupAvailable).'),
    8000: ('Hunters story cleared', 'Set with the Hunters ending card batch (DeckCard_AddBatchAndAssignFlag); the Arkz side tests it.'),
    8001: ('Arkz story cleared', 'Set with the Arkz ending card batch; the Hunters side tests it (unlock variant / true final chapter).'),
    8002: ('Hunters ending reward granted', 'Set with the Hunters ending card batch; cleared on a Hunters story reset.'),
    8003: ('Arkz ending reward granted', 'As 8002, for Arkz.'),
    8004: ('Hunters chapter won', 'Set when the chapter\'s story battle is won; on return the game clears it and 8006 and advances the chapter.'),
    8005: ('Arkz chapter won', 'As 8004, for Arkz.'),
    8006: ('Hunters chapter reward granted', 'Set once the chapter reward (cards and flags from the chapter descriptor) was given.'),
    8007: ('Arkz chapter reward granted', 'As 8006, for Arkz.'),
}


def engine(n):
    """(name, meaning, kept on story reset) for flag n from the game code, or a range description."""
    if n in FIXED:return FIXED[n]
    side = lambda base:SIDES[0] if n < base + 250 else SIDES[1]
    if 50 <= n < 500:return (f'Hunters story {n}', 'Hunters story progress (kept between chapters; cleared on a Hunters story reset).')
    if 1050 <= n < 1500:return (f'Arkz story {n}', 'Arkz story progress (kept between chapters; cleared on an Arkz story reset).')
    if 500 <= n < 1000:return (f'Hunters chapter {n}', 'Hunters chapter flag: cleared at the start of every chapter.')
    if 1500 <= n < 2000:return (f'Arkz chapter {n}', 'Arkz chapter flag: cleared at the start of every chapter.')
    if 2000 <= n < 2500:
        return (f'{side(2000)} map m000{n - 2000:03d}p offered', f'Offers battle map m000{n - 2000:03d}p at the Entry Counter ({side(2000)} story block 2000-2499).')
    if 2500 <= n < 3000:return (f'Map {n - 2000:03d} offered (kept)', 'Map flag in the block a story reset keeps (2500-2999).')
    if 3000 <= n < 3500:return (f'{side(3000)} map m000{n - 3000:03d}p played', f'Set when a battle on map m000{n - 3000:03d}p ends (DeckCard_AddBatch / AddFromDraft; {side(3000)} block).')
    if 3500 <= n < 4000:return (f'Map {n - 3000:03d} played (kept)', 'Set when a battle on that map ends; block 3500-3999 is kept on a story reset.')
    if 4000 <= n < 4500:return (f'{side(4000)} map m000{n - 4000:03d}p won', f'Set when map m000{n - 4000:03d}p was won ({side(4000)} block 4000-4499).')
    if 4500 <= n < 5000:return (f'Map {n - 4000:03d} won (kept)', 'Block 4500-4999, kept on a story reset.')
    if 6000 <= n < 6042:
        from .chapter_descriptor import CHARACTERS
        return (f'Story character {CHARACTERS[n - 6000]} allowed', 'Decks may use this story character while set (chapter descriptor character list, '
                'Deck_ValidateCharacter); set or cleared when a chapter reward is granted; the side\'s list is cleared on a story reset.')
    if 6100 <= n < 6280:return (f'Kept flag {n}', 'Block 6100-6279, never cleared by a story reset.')
    if 7001 <= n <= 7005:return (f'Kept flag {n}', 'Never cleared by a story reset (list 0x80422740).')
    if 8008 <= n < 8033:return (f'Hunters chapter check {n - 8008}', 'One of the chapter\'s 25 progress checks (scenario debugger "progress list"); cleared at each chapter start.')
    if 8033 <= n < 8058:return (f'Arkz chapter check {n - 8033}', 'As 8008-8032, for Arkz.')
    if n < 50 or 1000 <= n < 1050:
        return (f'Flag {n}', 'No fixed meaning in the game code; not cleared at chapter start or by a story reset (only by the debug chapter jump).')
    return (f'Flag {n}', 'No game code gives this flag a fixed meaning; scripts use it freely.')


FLAG_OPS = {'gset': 'set', 'gclear': 'clear', 'grev': 'toggle', 'gget': 'test', 'glet': 'assign'}


def usage(report, reader, language='e'):
    """{flag: [(script asset id, label, action)]} over every story/quest script of one language."""
    from . import quest_script as qsc
    out = {}
    for a in report['assets']:
        if not qsc.is_script(a) or qsc.language(a['name']) != language:continue
        try:s = qsc.Script(reader.read(a['id']), a['name'])
        except FormatError:continue
        current = None
        for ins in s.instructions:
            if ins.pc in s.by_offset:current = s.by_offset[ins.pc][0]
            action = FLAG_OPS.get(ins.name)
            if action and ins.args and ins.args[0][0] == 'h':
                out.setdefault(ins.args[0][1], []).append((a['id'], current, action))
    return out


def chapter_name(name):
    m = re.search(r'snr_(hero|dark)_(\d+)', name.lower())
    if m:return f'{"Hunters" if m.group(1) == "hero" else "Arkz"} ch.{int(m.group(2))}'
    m = re.search(r'battle_(on|off)', name.lower())
    return f'free-battle city ({m.group(1)})' if m else name.rsplit('/', 1)[-1]


def names(project):
    """The project's own flag names {flag: name}."""
    if project is None:return {}
    return {int(k): v for k, v in project.state.get('flag_names', {}).items()}


def set_name(project, n, name):
    """Name a flag in the project (saved with the project; empty removes the name)."""
    if not 0 <= n < COUNT:raise FormatError('Flags are numbered 0-8191')
    name = name.strip()
    if len(name) > 80 or any(ord(c) < 32 for c in name):raise FormatError('A flag name is one line of at most 80 characters')
    table = dict(project.state.get('flag_names', {}))
    if name:table[str(n)] = name
    else:table.pop(str(n), None)
    if table:project.state['flag_names'] = table
    else:project.state.pop('flag_names', None)


def label(n, project=None):
    """Display name of a flag: the project's name, else the engine/range name."""
    return names(project).get(n) or engine(n)[0]


FLAG_LINE = re.compile(r'^(\s*)(gset|gclear|grev|gget|glet) (\d+)')


def annotate(text, project=None):
    """Script text with each flag instruction followed by a "# name" comment (the assembler ignores comments)."""
    out = []
    for line in text.split('\n'):
        m = FLAG_LINE.match(line)
        if m and '#' not in line:
            n = int(m.group(3))
            if 0 <= n < COUNT:line = f'{line}   # {label(n, project)}'
        out.append(line)
    return '\n'.join(out)
