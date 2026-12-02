"""caelum_cards.bin: a project's card changes as additions Caelum merges into any region's card files.

A pack used to carry the whole card table (PsoCardDataTbl_Base.prs) and all five TextCard files of the disc it was
made on, so it worked on that region only and the last card pack replaced every other one's cards. Now the build
writes only what the project changes (pso_ep3_caelum_modkit_region_cards.md; runtime/card_merge.h):

- new cards: each record as built here (the card table Caelum uses has the common PAL rules on every region), with
  its base card and, for each of its ability slots, the base slot it came from: Caelum takes those slots' localized
  label bytes (+31) from the base card of the disc it runs on, so the ability texts match that disc's TextCard files;
- stock card changes (Card Stats, abilities, class limits, names): the changed bytes of each record, as patches;
- card text: every TextCard record that differs from the disc's (new cards' pages, edited pages), per language.

The comparison is made against the stock table as Caelum loads it (project.card_baseline: USA / Japan normalized to
the PAL rules as canonical_card.c does), so a patch never carries a regional difference of the stock data.

File layout (little-endian): "CCMG" u16 1 u16 0, u32 new cards, u32 patches, u32 texts; new card = u16 base, u8 origin
x3 (0xFF none), u8 0, u16 0, record 0x128; patch = u16 card, u16 offset, u16 size, u16 0, bytes (padded to 4);
text = u16 card, u8 language letter, u8 0, record 0x400.
"""
import struct

from .formats import FormatError

NAME = 'caelum_cards.bin'
RECORD, TEXT = 0x128, 0x400
GAP = 8           # differing byte runs closer than this become one patch


def _runs(stock, current):
    runs, start, last = [], None, None
    for k in range(RECORD):
        if stock[k] != current[k]:
            if start is None:start = k
            elif k - last > GAP:runs.append((start, last + 1));start = k
            last = k
    if start is not None:runs.append((start, last + 1))
    return runs


def _imported(project, asset_id):
    from .modpack_import import imported_base
    return imported_base(project, asset_id) is not None


def parts(project):
    """(new cards [(base, origins, record)], patches [(card, offset, bytes)], texts [(card, letter, record)]) of the
    project, or three empty lists when it changes no card."""
    from . import card_text, new_cards
    from .expansion import card_records
    report = project.report
    try:
        table_asset = new_cards.table_asset(report)
    except FormatError:
        table_asset = None   # a disc without a card table: only card text can change
    patches, news, new, current = [], [], [], None
    if table_asset is not None and (str(table_asset['id']) in project.edits or new_cards.load(project)
                                    or _imported(project, table_asset['id'])):
        stock_table = project.card_baseline(table_asset['id'])
        current = new_cards.stock_table(project)
        stock = new_cards.records_by_id(stock_table)
        now = new_cards.records_by_id(current)
        for card in sorted(stock):
            if card in now and now[card] != stock[card]:
                for a, b in _runs(stock[card], now[card]):
                    patches.append((card, a, now[card][a:b]))
        new = new_cards.load(project)
    for card in new:
        record = new_cards.make_record(current, card)
        base = stock[card['base']] if card['base'] in stock else None
        origins = [0xFF, 0xFF, 0xFF]
        if base is not None:
            for slot, position in new_cards.slot_positions(card, now[card['base']]).items():
                origins[slot] = position
        news.append((card['base'], origins, record))
    texts = []
    for asset in new_cards.text_assets(report):
        if not new and str(asset['id']) not in project.edits and not _imported(project, asset['id']):
            continue   # untouched: nothing to compare (and no stock profile needed)
        lang = card_text.language(asset)
        stock_text = project.text_baseline(asset['id'])
        text = new_cards.with_pages(project.text_bytes(asset['id']), lang, new, current) if new else project.text_bytes(asset['id'])
        for ordinal in range(card_text.COUNT - 1):
            a, b = ordinal * TEXT, (ordinal + 1) * TEXT
            if stock_text[a:b] != text[a:b]:
                texts.append((ordinal + 1, lang, text[a:b]))
    return news, patches, texts


def build(news, patches, texts):
    out = bytearray(b'CCMG' + struct.pack('<HHIII', 1, 0, len(news), len(patches), len(texts)))
    for base, origins, record in news:
        if len(record) != RECORD:raise FormatError('A new card record has the wrong size')
        out += struct.pack('<HBBBBH', base, *origins, 0, 0) + record
    for card, offset, data in patches:
        out += struct.pack('<HHHH', card, offset, len(data), 0) + data + bytes(-len(data) % 4)
    for card, lang, record in texts:
        if len(record) != TEXT:raise FormatError('A text record has the wrong size')
        out += struct.pack('<HBB', card, ord(lang), 0) + record
    return bytes(out)


def parse(data):
    """The file read back the way card_merge.h reads it: (news, patches, texts). Raises FormatError."""
    if len(data) < 20 or data[:4] != b'CCMG' or struct.unpack_from('<H', data, 4)[0] != 1:
        raise FormatError(f'{NAME} is not a version-1 card merge file')
    n, p, t = struct.unpack_from('<III', data, 8)
    at, news, patches, texts = 20, [], [], []
    try:
        for _ in range(n):
            base, a, b, c, _, _ = struct.unpack_from('<HBBBBH', data, at)
            news.append((base, [a, b, c], data[at + 8:at + 8 + RECORD]));at += 8 + RECORD
        for _ in range(p):
            card, offset, size, _ = struct.unpack_from('<HHHH', data, at)
            if not size or offset + size > RECORD:raise FormatError
            patches.append((card, offset, data[at + 8:at + 8 + size]));at += 8 + size + (-size % 4)
        for _ in range(t):
            card, lang, _ = struct.unpack_from('<HBB', data, at)
            texts.append((card, chr(lang), data[at + 4:at + 4 + TEXT]));at += 4 + TEXT
    except (struct.error, FormatError):
        raise FormatError(f'{NAME} is damaged') from None
    if at != len(data) or any(len(r) != RECORD for _, _, r in news) or any(len(r) != TEXT for _, _, r in texts):
        raise FormatError(f'{NAME} is damaged')
    return news, patches, texts


def apply(table_records, news, patches):
    """{card: record} after merging, as Caelum does (records = {card: 0x128 bytes} of the loaded table)."""
    out = dict(table_records)
    for card, offset, data in patches:
        if card in out:
            rec = bytearray(out[card]);rec[offset:offset + len(data)] = data;out[card] = bytes(rec)
    for base, origins, record in news:
        card = struct.unpack_from('>I', record)[0]
        if card in out or not 1 <= card <= 0x2EF:continue
        rec = bytearray(record)
        if base in out:
            for slot, origin in enumerate(origins):
                if origin < 3:rec[0xC7 + slot * 0x20 + 31] = out[base][0xC7 + origin * 0x20 + 31]
        out[card] = bytes(rec)
    return out


def expand(project, data):
    """The whole decoded card table and TextCard files caelum_cards.bin means on this project's disc, as Caelum loads
    them: {'table': decoded table bytes, 'TextCardE.bin': bytes, ...} (tests; Import from Modpack does the same)."""
    from . import card_text, new_cards
    from .expansion import card_records
    news, patches, texts = parse(data)
    out = {}
    try:
        table_asset = new_cards.table_asset(project.report)
    except FormatError:
        table_asset = None   # a disc without a card table: texts only
    if table_asset is not None:
        stock = project.card_baseline(table_asset['id'])
        rows, tail = card_records(stock)
        merged = apply(new_cards.records_by_id(stock), news, patches)
        order = [struct.unpack_from('>I', r)[0] for r in rows]
        order += [i for i in merged if i not in set(order)]
        out['table'] = b''.join(merged[i] for i in order) + tail
    for asset in new_cards.text_assets(project.report):
        if not any(letter == card_text.language(asset) for _, letter, _ in texts):
            continue
        lang = card_text.language(asset)
        text = bytearray(project.text_baseline(asset['id']))
        for card, letter, record in texts:
            if letter == lang and 1 <= card < card_text.COUNT:text[(card - 1) * TEXT:card * TEXT] = record
        out[asset['name']] = bytes(text)
    return out


def pack_output(project):
    """{folded name: (name, bytes)} for a build: caelum_cards.bin, or nothing when the project changes no card."""
    news, patches, texts = parts(project)
    if not news and not patches and not texts:
        return {}
    data = build(news, patches, texts)
    parse(data)
    return {NAME: (NAME, data)}
