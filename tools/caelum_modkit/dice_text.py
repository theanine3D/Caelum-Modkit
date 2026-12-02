"""Dice-event text (TextDice<L>.bin) and status text (TextState<L>.bin): bounded edits of existing strings.

Ground truth, all in caelum/port/render/zz_modkit_dicetext.c:
- TextDice: port_dtxt_802C979C (SysInit_TextDice_Init) reads 0x200-byte records, id = little-endian u32 at +0
  (byte-swapped by 800FC90C), ids up to the first 0 (at most 100). port_dtxt_802C9528 (TCardPsoTextDice_Update)
  finds a record by id, copies all 0x200 bytes and points at +4 (title) and +0x102 (text). So the title field is
  0xFE bytes and the text field 0xFE bytes, each a NUL-terminated string.
- TextState: port_dtxt_802C9484 reads the 0x2000-byte file whole; generated leaf 802C9364
  (Global_GetIndexedRow) returns buffer + (state * 2 + part) * 0x100: part 0 = name, part 1 = description,
  each a NUL-terminated string in its 0x100-byte row.
Ids, record/row positions and sizes never change. A string is rewritten in its own field, NUL-terminated, the rest
of the field zeroed (stock padding is zero on every disc). Token, run-budget and glyph rules are the card-text rules.
"""
import re
import struct

from . import card_text
from .formats import FormatError

DICE, STATE = "dice", "state"
SIZES = {DICE: 35840, STATE: 0x2000}


def kind(asset):
    """(DICE | STATE, language letter) for the root TextDice<L>.bin / TextState<L>.bin files."""
    match = re.fullmatch(r"Text(Dice|State)([EFGJS])\.bin", asset.get("name", ""))
    if not match or asset.get("depth") != 0 or [s["op"] for s in asset.get("locator", [])] != ["file"]:
        return None
    return (DICE if match[1] == "Dice" else STATE), match[2]


def fields(data, which):
    """[(key, label, offset, size)] of every existing (non-empty) string field."""
    if len(data) != SIZES[which]:
        raise FormatError("Unexpected dice/status text size")
    result = []
    if which == DICE:
        for n in range(len(data)//0x200):
            base = n*0x200
            ident = struct.unpack_from("<I", data, base)[0]
            if ident == 0:
                break
            for part, (offset, size, label) in enumerate(((4, 0xFE, "title"), (0x102, 0xFE, "text"))):
                field = data[base+offset:base+offset+size]
                if b"\0" not in field:
                    raise FormatError("Unterminated dice text")
                if field[0]:
                    result.append(((n, part), f"Dice event {ident} · {label}", base+offset, size))
    else:
        for row in range(0x2000//0x100):
            field = data[row*0x100:(row+1)*0x100]
            if b"\0" not in field:
                raise FormatError("Unterminated status text")
            if field[0]:
                result.append(((row//2, row % 2), f"Status {row//2} · {'name' if row % 2 == 0 else 'description'}", row*0x100, 0x100))
    return result


def strings(data, which):
    return {key: data[o:data.index(b"\0", o)] for key, _, o, _ in fields(data, which)}


def glyphs(data, which, lang):
    found = set()
    for raw in strings(data, which).values():
        try:
            found |= set(raw.decode(card_text.encoding(lang), "strict"))
        except UnicodeError:
            pass
    return found


def update(stock, current, which, lang, key, text):
    rows = {k: (o, size) for k, _, o, size in fields(stock, which)}
    if key not in rows:
        raise FormatError("Select an existing dice or status string")
    offset, size = rows[key]
    before = stock[offset:stock.index(b"\0", offset)]
    after = card_text.encode_display(text, lang)
    if after != before:
        card_text.check_page(before, after, lang, glyphs(stock, which, lang))
    if len(after) >= size:
        raise FormatError("String does not fit its field")
    changed = bytearray(current)
    changed[offset:offset+size] = after + bytes(size - len(after))
    validate(stock, bytes(changed), which, lang)
    return bytes(changed)


def restore(stock, current, which, key):
    rows = {k: (o, size) for k, _, o, size in fields(stock, which)}
    offset, size = rows[key]
    return current[:offset] + stock[offset:offset+size] + current[offset+size:]


def validate(stock, current, which, lang):
    if len(current) != len(stock):
        raise FormatError("Dice/status text size changed")
    layout = fields(stock, which)
    allowed = bytearray(len(stock))
    supported = None
    for key, _, offset, size in layout:
        allowed[offset:offset+size] = b"\1"*size
        before, now = stock[offset:offset+size], current[offset:offset+size]
        if before == now:
            continue
        end = now.find(b"\0")
        if end <= 0 or any(now[end:]):
            raise FormatError("Edited string must be NUL-terminated with a zero-filled field")
        supported = supported or glyphs(stock, which, lang)
        card_text.check_page(before[:before.index(b"\0")], now[:end], lang, supported)
    if any(a != b and not allowed[i] for i, (a, b) in enumerate(zip(stock, current))):
        raise FormatError("Only existing dice/status strings are editable (ids, empty slots and layout stay fixed)")
