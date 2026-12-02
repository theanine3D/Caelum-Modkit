"""New cards (Cards tab, New Card wizard): cards the original game never had, made from a stock card.

How the game takes them (pso_ep3_new_cards.md, all checked in game):
- The card table PsoCardDataTbl_Base.prs is a REL file the loader reads by name, so the modpack overlay supplies a
  grown copy. Its length is not fixed in code: PSO3_CardTable_LoadFromArray 8023D51C counts 0x128-byte records up to
  the sentinel (negative type byte) and hashes them into 32 buckets. The buffer (PSO3_CardDB_LoadFromPRS 80285468,
  0x36EC0 bytes) holds 55 records more than the PAL table.
- The REL tail after the array - the sentinel record, the root {u32 count, u32 array pointer, u32 count}, one
  relocation word and a 0x20-byte trailer {reloc offset, reloc count, 1, 0, root offset} - moves with the array:
  grow() shifts the trailer offsets and the relocation word and raises both counts.
- Card ids must be 1..751: the save keeps one owned-count byte per id up to 0x2F0, and the collection lists and the
  validation stop at 0x2EF. Every id the PAL table leaves free in that range already has its own art members in
  cardtex_full.afs (card_art) and an empty page record in every TextCard?.bin (card_text).
- Caelum (since 2026-11-08) lists new cards in the deck editor (port.h card_catalog_ids) and reads
  caelum_card_alias.txt, so a new card borrows its stock card's battle figure, equip visual and assist effect
  (ported PSO3_TableC34_LookupPair 801E9A58, PSO3_AssistCodeForCard 802691FC).

Abilities: a new card starts with its base card's ability slots. "dropped_abilities" (a list of base slot positions
0-2) leaves some out. The game runs a card's abilities in slot order and stops at the first slot without an effect
(port rules/trigger.c RunTrigger: `if effect == 0 break`), so the kept abilities move up to close the gap: each keeps
its own bytes (effect, magnitude, trigger, duration, condition, target and the last byte, which the AI reads with the
slot, port ai/ai_b7.c) and takes the slot number (+0) of the position it lands on; the freed slots are zero, as the
disc's empty slots are. "effects" (ability edits) stay keyed by base slot position.

The project keeps its new cards as one added file, caelum_new_cards.json (so Undo / Redo work like any edit). A
build turns it into the grown card table (after the project's stat edits), the TextCard files with the new pages
(after its text edits) and caelum_card_alias.txt; the JSON itself is not packed.
"""
import json
import struct

from . import cards, card_text
from .expansion import card_records, STRIDE
from .formats import FormatError

SPEC = 'caelum_new_cards.json'
KIND = 'New cards'
ALIAS = 'caelum_card_alias.txt'
TABLE_BUFFER = 0x36EC0           # PSO3_CardDB_LoadFromPRS allocation (decompressed table)
ID_LIMIT = 0x2EF                 # save collection / lists (CountObtainable, CreateCollectionList stop after it)
HAND_TYPES = {2: 'Item', 3: 'Creature', 4: 'Action', 5: 'Assist'}   # record +0x44; 0/1 are story characters
# A new Story Character card (pso_ep3_single_model_story_chars_plan.md): the card dict has 'story': {'unlock': bool}
# and its base is one of the 24 stock Story Character cards (record type 0 Hunters / 1 Arkz). Caelum lists it in the
# deck editor through caelum_story_chars.txt (story_chars.pack_outputs); it takes no caelum_card_alias.txt line.
STORY_TYPES = {0: 'Story Character (Hunters)', 1: 'Story Character (Arkz)'}


def is_story(card):
    return isinstance(card.get('story'), dict)


def story_bases(project, table=None):
    """[(id, name, type)] of the stock Story Character cards a new Story Character can start from."""
    from .story_chars import VARIANT_OF_CARD
    out = []
    for card, record in sorted(records_by_id(table or stock_table(project)).items()):
        if card in VARIANT_OF_CARD and record[0x44] in STORY_TYPES:out.append((card, cards.name(record), STORY_TYPES[record[0x44]]))
    return out
RARITY_AT = 0x93


def table_asset(report):
    asset = next((a for a in report['assets'] if a['kind'] == 'Card definitions' and a['depth'] > 0), None)
    if asset is None:raise FormatError('This disc has no decoded card table')
    return asset


def text_assets(report):
    return [a for a in report['assets'] if a['kind'] == 'Card text' and a['depth'] == 0]


def spec_asset(project):
    return next((a for a in project.report['assets'][project.disc_count:] if a['name'] == SPEC), None)


def load(project):
    """The project's new cards (list of dicts), in id order."""
    asset = spec_asset(project)
    if asset is None or not project.new_file_present(asset['id']):return []
    data = json.loads(project.object(project.edits[str(asset['id'])]).decode('utf-8'))
    if data.get('schema') != 1:raise FormatError(f'{SPEC} has an unknown schema')
    return sorted(data['cards'], key=lambda c: c['id'])


def _store(project, new):
    blob = json.dumps({'schema': 1, 'cards': sorted(new, key=lambda c: c['id'])}, indent=1, ensure_ascii=False).encode('utf-8')
    asset = spec_asset(project)
    if asset is not None and project.new_file_present(asset['id']):
        changes = dict(project.edits)
        changes[str(asset['id'])] = project.store(blob)
        project.change(changes)
    else:
        project.add_files([(SPEC, KIND, blob)], note='New cards made with New Card')


def stock_table(project):
    """The card table the new cards are added to: the project's (stat edits included)."""
    return project.card_bytes(table_asset(project.report)['id'])


def records_by_id(table):
    records, _ = card_records(table)
    return {struct.unpack_from('>I', r)[0]: r for r in records}


def free_ids(project, table=None):
    used = set(records_by_id(table or stock_table(project))) | {c['id'] for c in load(project)}
    return [i for i in range(1, ID_LIMIT + 1) if i not in used]


def base_cards(project, table=None):
    """[(id, name, type)] of the stock cards a new card can start from (no story characters)."""
    out = []
    for card, record in sorted(records_by_id(table or stock_table(project)).items()):
        kind = record[0x44]
        if kind in HAND_TYPES:out.append((card, cards.name(record), HAND_TYPES[kind]))
    return out


DROPPED = 'dropped_abilities'


def dropped_abilities(card, base=None):
    """The base slot positions (0-2) a new card leaves out, sorted; checked against the base record when given."""
    value = card.get(DROPPED) or []
    if not isinstance(value, (list, tuple)) or any(type(i) is not int or not 0 <= i < 3 for i in value) or len(set(value)) != len(value):
        raise FormatError('The abilities a new card leaves out are slot positions 0, 1 or 2, each once')
    if base is not None:
        slots = cards.effect_slots(base)
        for index in value:
            if not cards.active_effect(slots[index]):raise FormatError(f'Ability slot {index + 1} is empty on the base card: there is nothing to leave out')
    return sorted(value)


def slot_positions(card, base):
    """{slot of the new card's record: base slot position its ability comes from}. Without left-out abilities every
    used slot stays where the base card has it; with them the kept abilities fill the slots from the first one."""
    slots = cards.effect_slots(base)
    used = [i for i in range(3) if cards.active_effect(slots[i])]
    dropped = dropped_abilities(card, base)
    if not dropped:return {i: i for i in used}
    return dict(enumerate(i for i in used if i not in dropped))


def make_record(table, card):
    """The new card's 0x128-byte record: the base card's record (as edited in this project) with the new id, names,
    rarity and the bounded stat fields of the stat editor."""
    by_id = records_by_id(table)
    if card['base'] not in by_id:raise FormatError(f"Base card {card['base']} is not in the card table")
    base = by_id[card['base']]
    if card.get('native_record'):
        try:base = bytes.fromhex(card['native_record'])
        except (ValueError, TypeError):raise FormatError('The imported card data is damaged.') from None
        if len(base) != STRIDE or base[0x44] not in (STORY_TYPES if is_story(card) else HAND_TYPES):
            raise FormatError('The imported card data is damaged.')
        replacement = bytearray(base);struct.pack_into('>I', replacement, 0, card['base'])
        records, tail = card_records(table)
        table = b''.join(bytes(replacement) if int.from_bytes(r[:4], 'big') == card['base'] else r for r in records) + tail
    if is_story(card):
        from .story_chars import VARIANT_OF_CARD
        if card['base'] not in VARIANT_OF_CARD or base[0x44] not in STORY_TYPES:
            raise FormatError('A new Story Character must start from one of the 24 Story Character cards')
        if set(card['story']) - {'unlock', 'appearance'} or type(card['story'].get('unlock', True)) is not bool:
            raise FormatError('Invalid Story Character settings')
        if card['story'].get('appearance') is not None:
            from .story_chars import check_appearance
            check_appearance(card['story']['appearance'])
    elif base[0x44] not in HAND_TYPES:raise FormatError('A new card must start from an item, creature, action or assist card')
    stats = {k: card['stats'][k] for k in cards.EDITABLE if k in card.get('stats', {})}   # usable: class limit
    if stats:   # the stat editor's own checks (cost 0-7, packed HP/AP/TP/MV modes)
        edited = cards.update(table, card['base'], stats)
        base = records_by_id(edited)[card['base']]
    record = bytearray(base)
    struct.pack_into('>I', record, 0, card['id'])
    for key in ('name_en', 'short_en', 'name_jp', 'short_jp'):
        if card.get(key):
            offset, size, _ = cards.NAMES[key]
            record[offset:offset + size] = cards.name_field(key, card[key])
    if card.get('rarity') is not None:
        if not 1 <= int(card['rarity']) <= 11:raise FormatError('Rarity must be 1-11')
        record[RARITY_AT] = int(card['rarity'])
    base_slots = cards.effect_slots(base)
    slots = list(base_slots)
    for index, raw in effect_edits(table, base, card.get('effects')).items():slots[index] = raw
    if dropped_abilities(card, base):   # the kept abilities close the gap (the game stops at the first empty slot)
        kept = slot_positions(card, base)
        moved = [bytes(cards.EFFECT_SIZE)] * 3
        for index, position in kept.items():
            moved[index] = bytes([base_slots[index][0]]) + bytes(slots[position][1:])
        slots = moved
    for index, raw in enumerate(slots):
        start = cards.EFFECT_START + index * cards.EFFECT_SIZE
        record[start:start + cards.EFFECT_SIZE] = raw
    return bytes(record)


def effect_edits(table, base, effects):
    """{slot index: 32-byte ability slot} of a new card's ability edits ('effects' in its JSON: {"0".."2": hex}),
    checked the way the stock ability editor (cards.update_effect) checks a stock card's: only a slot the base card
    already uses, keeping its slot ordinal (+0) and label index (+31); trigger, duration, condition and target (+1,
    +17..+30) those of a stock ability; the magnitude that ability's own expression or a whole number -127..127."""
    if not effects:return {}
    if not isinstance(effects, dict):raise FormatError('New card abilities must be a group of slots')
    allowed = {}
    for _, _, _, slot in cards.effect_templates(table):
        allowed.setdefault(cards.effect_key(slot), set()).add(bytes(slot[2:17]))
    base_slots = cards.effect_slots(base)
    out = {}
    for key, value in effects.items():
        if str(key) not in ('0', '1', '2'):raise FormatError(f'New card ability slot {key!r} is not 0, 1 or 2')
        index = int(key)
        try:raw = bytes.fromhex(value)
        except (TypeError, ValueError):raw = b''
        if len(raw) != cards.EFFECT_SIZE:raise FormatError(f'New card ability slot {index + 1} is not a 32-byte slot')
        if not cards.active_effect(base_slots[index]):raise FormatError(f'Ability slot {index + 1} is empty on the base card; adding slots is not enabled')
        if raw[0] != base_slots[index][0] or raw[31] != base_slots[index][31] or not cards.active_effect(raw):
            raise FormatError(f'Ability slot {index + 1} must keep its slot order and label')
        magnitudes = allowed.get(cards.effect_key(raw))
        if not magnitudes:raise FormatError(f'Ability slot {index + 1} is not one of the game\'s abilities')
        if bytes(raw[2:17]) not in magnitudes and cards.numeric_magnitude(cards.magnitude(raw)) != raw[2:17]:
            raise FormatError(f'Ability slot {index + 1} has an invalid magnitude')
        out[index] = raw
    return out


def edit_effect(project, card_id, slot_index, *, template=None, expression=None):
    """Change one ability slot of a new card (a stock ability as template, or a whole-number magnitude), one Undo
    step. The result is kept only where it differs from the base card's slot."""
    card = next((c for c in load(project) if c['id'] == card_id), None)
    if card is None:raise FormatError(f'Card {card_id} is not one of this project\'s new cards')
    if type(slot_index) is not int or not 0 <= slot_index < 3:raise FormatError('Select an existing ability slot (1-3)')
    table = stock_table(project)
    base = records_by_id(table)[card['base']]
    position = slot_positions(card, base).get(slot_index)   # the base slot this ability comes from
    if position is None:raise FormatError('Adding ability slots is not enabled; select an existing active slot')
    slot = bytearray(effect_edits(table, base, card.get('effects')).get(position, cards.effect_slots(base)[position]))
    if template is not None:
        stock = project.card_baseline(table_asset(project.report)['id'])
        donor = next((s for ident, ordinal, _, s in cards.effect_templates(stock) if (ident, ordinal) == tuple(template)), None)
        if donor is None:raise FormatError('Select a stock ability template')
        slot[1:31] = donor[1:31]
    if expression is not None and expression != cards.magnitude(slot):
        slot[2:17] = cards.numeric_magnitude(expression)
    _store_effect(project, card, position, bytes(slot), table)


def restore_effect(project, card_id, slot_index):
    """A new card's ability slot back to its base card's, one Undo step."""
    card = next((c for c in load(project) if c['id'] == card_id), None)
    if card is None:raise FormatError(f'Card {card_id} is not one of this project\'s new cards')
    if type(slot_index) is not int or not 0 <= slot_index < 3:raise FormatError('Select ability slot 1-3')
    table = stock_table(project)
    position = slot_positions(card, records_by_id(table)[card['base']]).get(slot_index, slot_index)
    _store_effect(project, card, position, None, table)


def effect_edited(project, card, slot_index):
    """Whether the ability shown in a new card's slot differs from its base card's (Restore has something to do)."""
    base = records_by_id(stock_table(project))[card['base']]
    position = slot_positions(card, base).get(slot_index)
    return position is not None and str(position) in (card.get('effects') or {})


def set_dropped(project, card_id, positions):
    """Choose the base abilities a new card leaves out (base slot positions; [] keeps all), one Undo step. Edits of
    an ability that is left out are dropped with it."""
    card = next((c for c in load(project) if c['id'] == card_id), None)
    if card is None:raise FormatError(f'Card {card_id} is not one of this project\'s new cards')
    card = dict(card)
    if positions:card[DROPPED] = sorted(positions)
    else:card.pop(DROPPED, None)
    base = records_by_id(stock_table(project))[card['base']]
    gone = {str(i) for i in dropped_abilities(card, base)}
    effects = {k: v for k, v in (card.get('effects') or {}).items() if k not in gone}
    if effects:card['effects'] = effects
    else:card.pop('effects', None)
    add(project, card)


def _store_effect(project, card, slot_index, raw, table):
    """slot_index: the BASE slot position the edit belongs to."""
    base = cards.effect_slots(records_by_id(table)[card['base']])[slot_index]
    effects = dict(card.get('effects') or {})
    if raw is None or raw == base:effects.pop(str(slot_index), None)
    else:effects[str(slot_index)] = raw.hex()
    card = dict(card)
    if effects:card['effects'] = effects
    else:card.pop('effects', None)
    add(project, card)


def grow(table, new_records):
    """The table with new records added before the sentinel; the REL tail moves with them."""
    records, tail = card_records(table)
    if not new_records:return table
    base = len(records) * STRIDE
    delta = len(new_records) * STRIDE
    t = bytearray(tail)
    end = len(t) - 0x20
    reloc_off, reloc_count, _, _, root_off = struct.unpack_from('>5I', t, end)
    if reloc_count != 1 or not base <= root_off - 4 < base + len(t) or struct.unpack_from('>I', t, root_off - base)[0] != 0:
        raise FormatError('Unrecognized card table layout (REL root)')
    count = struct.unpack_from('>I', t, root_off - base - 4)[0]
    if count != len(records) + 1 or struct.unpack_from('>I', t, root_off - base + 4)[0] != count:
        raise FormatError('Unrecognized card table layout (record count)')
    if struct.unpack_from('>H', t, reloc_off - base)[0] * 4 != root_off:
        raise FormatError('Unrecognized card table layout (relocation)')
    struct.pack_into('>I', t, root_off - base - 4, count + len(new_records))
    struct.pack_into('>I', t, root_off - base + 4, count + len(new_records))
    struct.pack_into('>H', t, reloc_off - base, (root_off + delta) // 4)
    struct.pack_into('>5I', t, end, reloc_off + delta, reloc_count, 1, 0, root_off + delta)
    grown = b''.join(records) + b''.join(new_records) + bytes(t)
    if len(grown) > TABLE_BUFFER:
        raise FormatError(f'Too many new cards: the game reads at most {(TABLE_BUFFER - len(table)) // STRIDE} more than the disc has')
    check, _ = card_records(grown)
    if len(check) != len(records) + len(new_records):raise FormatError('Card table growth check failed')
    return grown


def without_abilities(pages, lang, record, dropped):
    """A card's raw text pages without the abilities left out (positions among the record's used slots): their name
    lines on the first page and the pages that describe them. Unchanged when the first page does not list one name
    per used slot (the text cannot be matched to the slots then)."""
    from . import card_abilities
    if not dropped or not pages:return list(pages)
    used = [i for i, slot in enumerate(cards.effect_slots(record)) if cards.active_effect(slot)]
    names = card_abilities.ability_names(pages[0], lang)
    if len(names) != len(used):return list(pages)
    gone = {names[used.index(i)] for i in dropped if i in used}
    kept = {names[n] for n, i in enumerate(used) if i not in dropped}
    gone -= kept   # two slots under one name: the name stays while one of them does
    if not gone:return list(pages)
    mark, more = b'\tCG\tS', b'\tCG  '

    def title(lines, start):
        """(ability name, index after its lines) of the name that starts at lines[start]."""
        name = lines[start][len(mark):].strip();end = start + 1
        while end < len(lines) and lines[end].startswith(more):
            name += b' ' + lines[end][len(more):].strip();end += 1
        return name.decode(card_text.encoding(lang), 'replace'), end
    first, out_lines, i = pages[0].split(b'\n'), [], 0
    while i < len(first):
        if first[i].startswith(mark):
            name, end = title(first, i)
            if name not in gone:out_lines += first[i:end]
            i = end
        else:
            out_lines.append(first[i]);i += 1
    out, skipping = [b'\n'.join(out_lines)], False
    for page in pages[1:]:
        lines = page.split(b'\n')
        if lines and lines[0].startswith(mark):
            skipping = title(lines, 0)[0] in gone
        if not skipping:out.append(page)
    return out


def default_pages(stock_text, lang, base, name, card=None, table=None):
    """Text pages for a new card: the base card's pages with the first line renamed, without the abilities the card
    leaves out (card + table given)."""
    pages = [bytes(p) for p in card_text.records(stock_text)[base - 1][2]]
    if card is not None and table is not None and card.get(DROPPED):
        record = records_by_id(table).get(base)
        if record is not None:pages = without_abilities(pages, lang, record, dropped_abilities(card, record))
    if pages:
        first = pages[0].split(b'\n', 1)
        try:raw = name.encode(card_text.encoding(lang))
        except UnicodeError:raw = first[0]
        raw = wrap_name(raw, lang)
        pages[0] = raw + (b'\n' + first[1] if len(first) > 1 else b'')
    return [card_text.display(p, lang) for p in pages]


def wrap_name(raw, lang):
    """A card name wider than the card's text box (card_text.line_limit) broken at its last space that fits."""
    name = raw.decode(card_text.encoding(lang), 'replace')
    if card_text.line_width(name, lang) <= card_text.line_limit(lang):
        return raw
    cut = max((i for i, c in enumerate(name) if c == ' ' and card_text.line_width(name[:i], lang) <= card_text.line_limit(lang)), default=-1)
    return raw if cut <= 0 else (name[:cut] + '\n' + name[cut + 1:]).encode(card_text.encoding(lang), 'replace')


def with_pages(text, lang, new, table=None):
    """A TextCard file with each new card's pages written into its (empty) record. table (the card table): pages made
    from the base card leave out the abilities the new card leaves out."""
    data = bytearray(text)
    recs = card_text.records(text)
    for card in new:
        _, header, pages = recs[card['id'] - 1]
        if pages and pages != [b'']:raise FormatError(f"Card {card['id']} already has text in TextCard{lang}.bin")
        display = card.get('text', {}).get(lang)
        if display is None:display = default_pages(text, lang, card['base'], card.get('name_jp' if lang == 'J' else 'name_en') or card.get('name_en', ''),
                                                    card, table)
        raw = [card_text.encode_display(page, lang) for page in display]
        if card.get('text', {}).get(lang) is not None and not card.get('imported_text'):   # pages written for the card: every line must fit the card
            allowed = card_text.stock_lines(text, lang)
            for number, page in enumerate(raw, 1):
                card_text.check_lines(page, lang, allowed, f"Card {card['id']} {card_text.LANGUAGES[lang]} text, page {number}")
        row = header + b'\0'.join(raw) + b'\0'
        if len(row) > card_text.STRIDE:raise FormatError(f"Card {card['id']}: its {card_text.LANGUAGES[lang]} text is longer than the game's 1024-byte record")
        start = (card['id'] - 1) * card_text.STRIDE
        data[start:start + card_text.STRIDE] = row.ljust(card_text.STRIDE, b'\0')
    card_text.records(bytes(data))
    return bytes(data)


def check(project, card, others=()):
    """Validate one new card against the project (raises FormatError)."""
    table = stock_table(project)
    if type(card.get('id')) is not int or not 1 <= card['id'] <= ID_LIMIT:raise FormatError(f'Card number must be 1-{ID_LIMIT}')
    if card['id'] in records_by_id(table):raise FormatError(f"Card {card['id']} already exists on the disc")
    if any(o['id'] == card['id'] for o in others):raise FormatError(f"Card {card['id']} is already one of this project's new cards")
    if not card.get('name_en'):raise FormatError('A new card needs an English name')
    if not card.get('short_en'):card['short_en'] = card['name_en'][:7].strip()
    make_record(table, card)
    if card.get('skin'):   # its own figure model (figure_skins; Caelum caelum_card_skin.txt)
        from . import figure_skins
        card['skin'] = figure_skins.check(project.report, card['base'], card['skin'], project)
    if card.get('sounds'):   # its own sounds (card_sounds; Caelum caelum_card_sound.txt)
        from . import card_sounds
        card['sounds'] = card_sounds.check(project.report, card['base'], card['sounds'])
    for asset in text_assets(project.report):
        lang = card_text.language(asset)
        with_pages(project.text_bytes(asset['id']), lang, [card], table)
    return card


def add(project, card):
    """Add (or replace, same id) a new card as one Undo step."""
    others = [c for c in load(project) if c['id'] != card['id']]
    check(project, dict(card), others)
    card = dict(card)
    card.setdefault('short_en', card['name_en'][:7].strip())
    card.setdefault('alias', True)
    new = others + [card]
    grow(stock_table(project), [make_record(stock_table(project), c) for c in sorted(new, key=lambda c: c['id'])])
    _store(project, new)
    return card


def renumber(project, card_id, new_id):
    """Give a new card another number (one Undo step): its record, text and own model and sounds move with it (they
    are kept in its record), its card art moves to the new number's members (card_art manifest) and the project's COM
    decks that hold it hold the new number. Two modpacks that add a card of the same number cannot both be enabled in
    Caelum; this is how one of them makes way. Story Character cards are not renumbered (their number picks their
    portrait and deck editor slot)."""
    import json
    from . import card_art, com_decks
    cards_now = load(project)
    card = next((c for c in cards_now if c['id'] == card_id), None)
    if card is None:raise FormatError(f"Card {card_id} is not one of this project's new cards")
    if is_story(card):raise FormatError('A Story Character card keeps its number (it picks its portrait and deck editor slot)')
    if type(new_id) is not int or new_id == card_id:raise FormatError('Choose another card number')
    if new_id not in free_ids(project):raise FormatError(f'Card number {new_id} is taken (a card of the disc or of this project)')
    moved = dict(card);moved['id'] = new_id
    others = [c for c in cards_now if c['id'] != card_id]
    check(project, dict(moved), others)
    new = others + [moved]
    grow(stock_table(project), [make_record(stock_table(project), c) for c in sorted(new, key=lambda c: c['id'])])
    changes = dict(project.edits)
    spec = spec_asset(project)
    changes[str(spec['id'])] = project.store(json.dumps({'schema': 1, 'cards': sorted(new, key=lambda c: c['id'])}, indent=1,
                                                        ensure_ascii=False).encode('utf-8'))
    art = card_art.manifest(project)   # the card's pictures: from the old number's members to the new number's
    moves = {old: fresh for version in card_art.VERSIONS
             for old, fresh in zip(card_art.members(card_id, version), card_art.members(new_id, version))}
    moved_art = sum(1 for m in moves if m in art)
    if moved_art:   # (the new number's members hold no art of their own: it was free)
        art = {moves.get(m, m): v for m, v in art.items() if m not in moves.values()}
        changes[str(card_art.archive(project.report)['id'])] = project.store(json.dumps(
            {'schema': 2, 'members': {str(k): v for k, v in sorted(art.items())}}, sort_keys=True).encode('utf-8'))
    decks = com_decks.load(project)   # the project's COM decks that hold the card
    used = [n for n, d in decks['decks'].items() if card_id in d['cards']]
    if used:
        for n in used:decks['decks'][n]['cards'] = [new_id if c == card_id else c for c in decks['decks'][n]['cards']]
        changes[str(com_decks.spec_asset(project)['id'])] = project.store(com_decks.serialize(decks))
    project.change(changes)
    return {'card': moved, 'art': moved_art, 'decks': used}


def remove(project, card_id):
    from .modpack_import import remove_card
    remove_card(project, card_id)



def pack_outputs(project, region_ok=True):
    """{folded name: (name, bytes)} for a build: the alias list and, when a new creature has its own model or sounds,
    caelum_card_skin.txt / caelum_card_sound.txt and their pack files. The new cards' records and pages themselves go
    into caelum_cards.bin (card_merge.py), which Caelum merges into any region's card files, so a card pack no longer
    needs to target its source region (region_ok is kept for older callers and not used)."""
    new = load(project)
    if not new:return {}
    out = {}
    lines = ['# new card -> stock card it borrows its battle figure, equip visual and assist effect from (Caelum)']
    lines += [f"{c['id']} {c['base']}" for c in new if c.get('alias', True) and not is_story(c)]
    out[ALIAS] = (ALIAS, ('\n'.join(lines) + '\n').encode('ascii'))
    skins = [(c['id'], c['skin']) for c in new if c.get('skin')]
    if skins:
        from . import figure_skins
        out[figure_skins.SKIN_FILE.lower()] = (figure_skins.SKIN_FILE, figure_skins.skin_text(skins))
        for c in new:   # imported models: their BML and loose texture file exist only in the pack
            out.update(figure_skins.pack_files(project, c.get('skin')))
    sounds = [(c['id'], s['id'], s['replace']) for c in new for s in c.get('sounds') or ()]
    if sounds:
        from . import card_sounds
        out[card_sounds.SOUND_FILE.lower()] = (card_sounds.SOUND_FILE, card_sounds.sound_text(sounds))
        for c in new:   # sounds of the pack (WAV)
            out.update(card_sounds.pack_files(project, c.get('sounds')))
    # Imported custom cards retain their own model/sound rows and content-addressed files.
    from .modpack_import import combine_rules
    for c in new:
        for name, digest in c.get('pack_files', {}).items():
            out[name.lower()] = (name, project.object(digest))
        for name, rows in c.get('pack_rules', {}).items():
            if name == 'caelum_card_skin.txt' and c.get('skin') or name == 'caelum_card_sound.txt' and c.get('sounds'):continue
            data = ('\n'.join(rows) + '\n').encode('ascii')
            if name in out:data = combine_rules(out[name][1], data, sounds=name == 'caelum_card_sound.txt')
            out[name] = (name, data)
    return out
