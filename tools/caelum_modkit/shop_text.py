"""Shop text TextShop<Language>.rel: bounded edits of existing strings.

Ground truth, all in the port:
- SysInit_TextShopRel_Init 8012E9FC (caelum/port/render/zz_modkit_shoptext.c) loads the file with
  FileEntry_Create 8004D21C (port_rel_8004D21C) and keeps RelFile_ApplyRelocations' result (8004D334,
  port_RelFile_ApplyRelocations: data + trailer root offset) in r13-0x5160. The REL layout (trailer, u16 step
  list) is the one chunk_writer.rel_parts/rel_pack already read and write from that port.
- TextShop_GetString 8012E8CC (generated leaf), Table_NestedLookup 8012E960 (leaf) and
  TextShop_GetStringForVariant 8012E8F8 (port_shtx_8012E8F8): string = (root word 0)[group][index].
On every disc: strings first, then the group arrays (relocated slots), the 19-entry group table, the root, padding
and the relocation list. ShopMes_*.rel files have the same shape but no code or data names them: they are not
loaded, so they stay read-only.

Writer: like text_archive, edited strings are appended to the string area at the first relocated slot (never over
stock bytes: a stock string may be shared); everything after it moves up, pointers into it follow, edited slots
point to their new copy, the relocation list and the root offset are rebuilt with rel_pack.
"""
from functools import lru_cache
import re
import struct

from . import card_text, text_archive
from .chunk_writer import rel_pack, rel_parts
from .formats import FormatError


def kind(asset):
    match = re.fullmatch(r"TextShop(English|French|German|Japanese|Spanish)\.rel", asset.get("name", ""))
    if not match or asset.get("depth") != 0 or [s["op"] for s in asset.get("locator", [])] != ["file"]:
        return None
    return match[1]


@lru_cache(maxsize=16)
def layout(data):
    at, slots, trailer = rel_parts(data)
    if not slots or trailer[2] != 1 or trailer[3] != 0:
        raise FormatError("Unsupported shop text REL")
    root = trailer[4]
    word = lambda o: struct.unpack_from(">I", data, o)[0]
    slotset, first = set(slots), slots[0]
    if root not in slotset or root + 8 > at:
        raise FormatError("Shop text root outside the relocated data")
    table = word(root)
    if table < first or table >= root or (root - table) % 4 or not 0 < (root - table)//4 <= 64:
        raise FormatError("Unsupported shop text group table")
    starts = [word(table + 4*g) for g in range((root - table)//4)]
    bounds = sorted(set(starts) | {table})
    strings = {}
    for g, start in enumerate(starts):
        if table + 4*g not in slotset or start < first or start >= table or start % 4:
            raise FormatError("Shop text group array outside the pointer area")
        end = bounds[bounds.index(start) + 1]
        for i in range((end - start)//4):
            slot = start + 4*i
            if slot not in slotset:
                raise FormatError("Shop text entry is not relocated")
            target = word(slot)
            if target < first:
                stop = data.find(b"\0", target)
                if stop < 0 or stop >= first:
                    raise FormatError("Unterminated shop text string")
                strings[(g, i)] = target
    if any(word(s) >= at for s in slots):
        raise FormatError("Shop text pointer outside the data")
    return {"at": at, "slots": tuple(slots), "trailer": tuple(trailer), "root": root, "first": first, "table": table,
            "strings": strings}


def strings(data):
    info = layout(bytes(data))
    return {k: data[o:data.index(b"\0", o)] for k, o in info["strings"].items()}


def glyphs(data, lang):
    return _glyphs(bytes(data), lang)


@lru_cache(maxsize=16)
def _glyphs(data, lang):
    found = set()
    for raw in strings(data).values():
        try:
            found |= set(raw.decode(card_text.encoding(text_archive.code(lang)), "strict"))
        except UnicodeError:
            pass
    return found


def build(stock, edits):
    info = layout(bytes(stock))
    if not edits:
        return stock
    first = info["first"]
    blob, place = bytearray(), {}
    for key in sorted(edits):
        if key not in info["strings"]:
            raise FormatError("Unknown shop text group/index")
        place[key] = first + len(blob)
        blob += edits[key] + b"\0"
        blob += bytes(-len(blob) % 4)
    blob += bytes(-len(blob) % 0x20)        # keep the list and trailer on the stock 0x20 grid
    shift = len(blob)
    body = bytearray(stock[:first] + bytes(blob) + stock[first:info["at"]])
    for slot in info["slots"]:
        value = struct.unpack_from(">I", stock, slot)[0]
        struct.pack_into(">I", body, slot + shift, value + shift if value >= first else value)
    for (g, i), target in place.items():
        start = struct.unpack_from(">I", stock, info["table"] + 4*g)[0]
        struct.pack_into(">I", body, start + shift + 4*i, target)
    trailer = list(info["trailer"]);trailer[4] += shift
    return rel_pack(bytes(body), [s + shift for s in info["slots"]], trailer)


def edits_of(stock, current):
    before, after = strings(stock), strings(current)
    if set(before) != set(after):
        raise FormatError("Shop text group/index layout changed")
    return {k: v for k, v in after.items() if v != before[k]}


def validate(stock, current, lang):
    edits = edits_of(stock, current)
    before = strings(stock)
    for key, raw in edits.items():
        text_archive.check(before[key], raw, lang, _glyphs(bytes(stock), lang))
    if build(stock, edits) != current:
        raise FormatError("Shop text REL is not a canonical rebuild of stock")
    return edits


def update(stock, current, lang, key, text):
    edits = edits_of(stock, current)
    before = strings(stock)
    if key not in before:
        raise FormatError("Select an existing shop string")
    after = card_text.encode_display(text, text_archive.code(lang))
    if after == before[key]:
        edits.pop(key, None)
    else:
        text_archive.check(before[key], after, lang, _glyphs(bytes(stock), lang))
        edits[key] = after
    return build(stock, edits)


def restore(stock, current, key):
    edits = edits_of(stock, current)
    edits.pop(key, None)
    return build(stock, edits)


def resolve_string(data, group, index):
    """Mirror of the load path at base 0: root = trailer root offset, table = root word 0, then [group][index]."""
    info = layout(bytes(data))
    word = lambda o: struct.unpack_from(">I", data, o)[0]
    target = word(word(word(info["root"]) + 4*group) + 4*index)
    return data[target:data.index(b"\0", target)]
