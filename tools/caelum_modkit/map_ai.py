"""Embedded (per-map) AI weight tables: edit the signed parameters of existing tables.

Ground truth, all in the port (caelum/port/ai):
- AI_TryUseCustomWeightTable 8025FA40 (port_ai_8025FA40, ai.c): for CPU group g (0..2) a negative selector word at
  map +0x2434 + g*4 chooses the embedded record at map +0x20F8 + g*0x114, usable only when its signed faction byte
  (+0x110) equals the AI's faction. It hands the record (+0x00, a 16-byte name) and +0x10 (the weights) to
- AI_BuildCustomWeightRecord 8026B160 (port_ai_8026B160, ai_b12.c), which copies 0xF2 bytes (Hunters, faction 0:
  121 signed halfwords) or 0x100 bytes (Arkz, faction 1: 128) as the AI's weight payload - the same payload shape
  as one AIPrm.dat record, so the same parameter roles and read-only combo references apply (ai_parameters.role,
  recipe_start).
Only tables whose faction byte is 0 or 1 exist (others are 0xFF: unused). Names, faction, the three trailing bytes,
selector words and empty tables stay protected; the opponent editor chooses which table a deck uses.
"""
import struct

from . import ai_parameters
from .formats import FormatError

BASE, STRIDE, WEIGHTS, FACTION, SELECTOR = 0x20F8, 0x114, 0x10, 0x110, 0x2434
COUNT = {0: 121, 1: 128}


def tables(data):
    if len(data) != 0x5A18:
        raise FormatError("Invalid map size")
    result = []
    for group in range(3):
        at = BASE + group*STRIDE
        faction = data[at+FACTION]
        if faction not in COUNT:
            continue
        result.append({"group": group, "faction": faction, "offset": at,
                       "name": data[at:at+16].split(b"\0", 1)[0].decode("latin-1"),
                       "weights": list(struct.unpack_from(f">{COUNT[faction]}h", data, at+WEIGHTS)),
                       "selected": struct.unpack_from(">i", data, SELECTOR+group*4)[0] < 0})
    return result


def table(data, group):
    row = next((t for t in tables(data) if t["group"] == group), None)
    if row is None:
        raise FormatError("This map has no embedded AI table for that CPU group")
    return row


def editable_bytes(stock):
    allowed = set()
    for row in tables(stock):
        start = row["offset"] + WEIGHTS
        allowed.update(range(start, start + ai_parameters.recipe_start(row["faction"])*2))
    return allowed


def update(stock, current, group, changes):
    row = table(stock, group)
    out = bytearray(current)
    for ident, value in changes.items():
        if type(ident) is not int or not 0 <= ident < ai_parameters.recipe_start(row["faction"]):
            raise FormatError("Select an existing score/probability parameter; combo references are read-only")
        if type(value) is not int or not -32768 <= value <= 32767:
            raise FormatError("AI parameters must be signed 16-bit integers (-32768..32767)")
        struct.pack_into(">h", out, row["offset"] + WEIGHTS + ident*2, value)
    validate(stock, bytes(out))
    return bytes(out)


def restore(stock, current, group):
    row = table(stock, group)
    start, end = row["offset"] + WEIGHTS, row["offset"] + WEIGHTS + COUNT[row["faction"]]*2
    return current[:start] + stock[start:end] + current[end:]


def validate(stock, edited):
    """The embedded-table bytes an edit may change (for battle_maps.validate); everything else in the tables is fixed."""
    allowed = editable_bytes(stock)
    for i in range(BASE, BASE + 3*STRIDE):
        if stock[i] != edited[i] and i not in allowed:
            raise FormatError("Embedded AI names, factions, padding and combo references are read-only")
    return allowed
