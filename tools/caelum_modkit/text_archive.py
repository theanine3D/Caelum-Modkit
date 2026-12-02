"""Main UI text archive Text<Language>.pr2 / .pr3: bounded edits of existing strings.

Ground truth, all in the port:
- PSO3_LoadPr2Pr3Archive 8004D024 (caelum/port/sys/file.c port_scrb_8004D024) loads "<name>.pr2" and
  "<name>.pr3" with File_LoadDecrypt 8004CECC (u32 size, u32 seed, V2-encrypted PRS) and hands both to
  AllocZeroCopy 8004D104.
- Record_ApplyPointerRelocs 8004D2E0 (port/sys/memcard.c port_scrb_8004D2E0): the .pr3 header holds the
  slot count at +4 and the root offset at +0x10; u16 deltas from +0x20, each times 4, walk the slot
  addresses from the start of the .pr2 data, and each slot gets the data base added. The root is
  data + root offset.
- Lang_LoadTextArchive 8008D9D8 (port/ui/menu.c port_scrb_8008D9D8) publishes root word 0 and root word 1;
  Text_GetString 8008DBDC (generated leaf) returns ((u32**)word1)[group][index].
- runtime/canonical_data.c canonical_text_archive (USA/Japan TextEnglish/TextJapanese) expects the
  53-entry group table right before the root and group 2's string pointers to point below the array.

Writer: edited strings are never written over stock bytes (a stock string can be shared by several
slots). The archive is rebuilt from stock with every edited string appended to the string area at the
first relocated slot; everything from there on moves up, so the slot pointers that point there move
with it, the first .pr3 delta grows and the root offset moves. All other .pr3 deltas stay the same.
"""
from functools import lru_cache
import re
import struct

from . import card_text
from .formats import FormatError

LANGS = {"English": "E", "French": "F", "German": "G", "Japanese": "J", "Spanish": "S"}
LIMIT = 1024


def kind(asset):
    """('pr2' | 'pr3', language) for the decoded children of Text<Language>.pr2/.pr3."""
    match = re.fullmatch(r"Text(English|French|German|Japanese|Spanish)\.(pr2|pr3)\.decoded", asset.get("name", ""))
    if not match or asset.get("depth") != 1 or [s["op"] for s in asset.get("locator", [])] != ["file", "encrypted_prs"]:
        return None
    return match[2], match[1]


def code(lang):
    return LANGS[lang]


@lru_cache(maxsize=16)
def layout(pr2, pr3):
    """Slots, root and the (group, index) -> string offset table, checked like the loader reads them."""
    if len(pr3) < 0x20:
        raise FormatError("Text relocation table too short")
    magic, count, one, zero, root = struct.unpack_from(">5I", pr3)
    if magic != 0x20000000 or one != 1 or zero != 0 or len(pr3) != 0x20 + 2*count or count == 0:
        raise FormatError("Unsupported text relocation header")
    slots, at = [], 0
    for i in range(count):
        at += struct.unpack_from(">H", pr3, 0x20 + 2*i)[0]*4
        if at + 4 > len(pr2) or (slots and at <= slots[-1]):
            raise FormatError("Text relocation outside the archive or out of order")
        slots.append(at)
    if root + 8 != len(pr2) or root not in slots or root + 4 not in slots:
        raise FormatError("Text archive root must be the last 8 bytes")
    word = lambda o: struct.unpack_from(">I", pr2, o)[0]
    first, slotset = slots[0], set(slots)
    groups = word(root + 4)
    if groups < first or (root - groups) % 4 or not 0 < (root - groups)//4 <= 256:
        raise FormatError("Unsupported text group table")
    starts = [word(groups + 4*g) for g in range((root - groups)//4)]
    bounds = sorted(set(starts) | {groups})
    table = {}
    for g, start in enumerate(starts):
        if start < first or start >= groups or start % 4:
            raise FormatError("Text group array outside the pointer area")
        end = bounds[bounds.index(start) + 1]
        for i in range((end - start)//4):
            slot = start + 4*i
            if slot not in slotset:
                raise FormatError("Text group entry is not relocated")
            target = word(slot)
            if target < first:
                stop = pr2.find(b"\0", target)
                if stop < 0 or stop >= first:
                    raise FormatError("Unterminated text string")
                table[(g, i)] = target
    for slot in slots:
        if word(slot) >= len(pr2):
            raise FormatError("Text pointer outside the archive")
    return {"slots": slots, "root": root, "first": first, "groups": groups, "table": table}


def strings(pr2, pr3):
    info = layout(bytes(pr2), bytes(pr3))
    return {key: pr2[o:pr2.index(b"\0", o)] for key, o in info["table"].items()}


@lru_cache(maxsize=16)
def glyphs(pr2, pr3, lang):
    found = set()
    for raw in strings(pr2, pr3).values():
        try:
            found |= set(raw.decode(card_text.encoding(code(lang)), "strict"))
        except UnicodeError:
            pass
    return found


def check(before, after, lang, supported):
    """Same token rules as card text: tab commands and newlines stay in order, each text run within its
    stock byte budget (strings are copied into fixed buffers by some consumers), stock glyphs only."""
    if len(after) > LIMIT:
        raise FormatError("Text string too long")
    card_text.check_page(before, after, code(lang), supported)


def build(stock2, stock3, edits):
    """Rebuild (pr2, pr3) from stock with {(group, index): bytes} appended at the first slot."""
    info = layout(stock2, stock3)
    first = info["first"]
    blob, place = bytearray(), {}
    for key in sorted(edits):
        if key not in info["table"]:
            raise FormatError("Unknown text group/index")
        place[key] = first + len(blob)
        blob += edits[key] + b"\0"
        blob += bytes(-len(blob) % 4)
    shift = len(blob)
    if not shift:
        return stock2, stock3
    pr2 = bytearray(stock2[:first] + bytes(blob) + stock2[first:])
    for slot in info["slots"]:
        value = struct.unpack_from(">I", stock2, slot)[0]
        struct.pack_into(">I", pr2, slot + shift, value + shift if value >= first else value)
    for key, target in place.items():
        g, i = key
        start = struct.unpack_from(">I", stock2, info["groups"] + 4*g)[0]
        struct.pack_into(">I", pr2, start + shift + 4*i, target)
    pr3 = bytearray(stock3)
    delta = struct.unpack_from(">H", stock3, 0x20)[0] + shift//4
    if delta > 0xFFFF:
        raise FormatError("Edited text exceeds the relocation step limit")
    struct.pack_into(">H", pr3, 0x20, delta)
    struct.pack_into(">I", pr3, 0x10, info["root"] + shift)
    return bytes(pr2), bytes(pr3)


def edits_of(stock2, stock3, pr2, pr3):
    before, after = strings(stock2, stock3), strings(pr2, pr3)
    if set(before) != set(after):
        raise FormatError("Text group/index layout changed")
    return {k: v for k, v in after.items() if v != before[k]}


def validate(stock2, stock3, pr2, pr3, lang):
    """The pair must be exactly what build() makes from stock and its edits, with legal edits."""
    edits = edits_of(stock2, stock3, pr2, pr3)
    supported, before = glyphs(stock2, stock3, lang), strings(stock2, stock3)
    for key, raw in edits.items():
        check(before[key], raw, lang, supported)
    if build(stock2, stock3, edits) != (pr2, pr3):
        raise FormatError("Text archive is not a canonical rebuild of stock")
    return edits


def update(stock2, stock3, pr2, pr3, lang, group, index, text):
    edits = edits_of(stock2, stock3, pr2, pr3)
    before = strings(stock2, stock3)
    if (group, index) not in before:
        raise FormatError("Select an existing text string")
    after = card_text.encode_display(text, code(lang))
    if after == before[(group, index)]:
        edits.pop((group, index), None)
    else:
        check(before[(group, index)], after, lang, glyphs(stock2, stock3, lang))
        edits[(group, index)] = after
    return build(stock2, stock3, edits)


def restore(stock2, stock3, pr2, pr3, group, index):
    edits = edits_of(stock2, stock3, pr2, pr3)
    edits.pop((group, index), None)
    return build(stock2, stock3, edits)


def resolve_string(pr2, pr3, group, index):
    """Mirror of the load path: relocate at base 0 like 8004D2E0, then Text_GetString 8008DBDC."""
    _, count, _, _, root = struct.unpack_from(">5I", pr3)
    at = 0
    data = bytearray(pr2)  # base 0: relocation adds nothing; walk proves every slot address is reachable
    for i in range(count):
        at += (struct.unpack_from(">H", pr3, 0x20 + 2*i)[0] << 2) & 0x3FFFC
    table = struct.unpack_from(">I", data, root + 4)[0]
    array = struct.unpack_from(">I", data, table + 4*group)[0]
    target = struct.unpack_from(">I", data, array + 4*index)[0]
    return bytes(data[target:data.index(b"\0", target)])
