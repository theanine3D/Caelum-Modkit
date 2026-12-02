"""Battle-map warp pairs and random spots in the placement grid (map +0x1C68, 16x16, row y, column x).

Ground truth: PSO3_TCardServer_StartBattle 80240284 (port_bstart_80240284, caelum/port/render/
zz_modkit_battlestart.c). With the placement grid at rules +0x464:
- 0x3N: warp group N (editor supports existing 0..3). First two cells form the warp pair.
  Movement consumers 80238ABC and 8023B5D0 exchange the pair's coordinates.
- 0x4N: random spot of group N (0..4). Only the first eight per group are listed; one is picked at random.
- 0x10 / 0x20 / 0x50: the tile under them becomes blocked. Map tiles above 1 become 1 first.
The placement grid is not part of the language index (the index copies only the tile grid and the +0x10C bytes),
so these edits change the map file alone.

Authoring rules: only codes the stock map already uses can be placed; a cell may change only between empty and
a warp/random code (cells with any other stock code stay fixed); a placed code must sit on an interior floor tile
(tile 1 in the edited grid); each warp group keeps 1-2 cells and each random group 1-8 spots.
"""
from collections import Counter

from .formats import FormatError

PLACEMENT, GRID = 0x1C68, 12
LIMITS = {0x30: 2, 0x40: 8}


def label(code):
    return f"Warp pair, group {code - 0x30}" if code & 0xF0 == 0x30 else f"Random spot, group {code - 0x40}"


def movable(code):
    return code & 0xF0 in LIMITS and (code & 0xF) < (4 if code & 0xF0 == 0x30 else 5)


def spots(data):
    """{code: [(x, y), ...]} of the start/random codes, in the order the port scans them (row by row)."""
    found = {}
    for y in range(16):
        for x in range(16):
            code = data[PLACEMENT+y*16+x]
            if movable(code):
                found.setdefault(code, []).append((x, y))
    return found


def codes(stock):
    return sorted(spots(stock))


def width_height(data):
    return data[8], data[9]


def validate(stock, edited):
    """Placement bytes an edit may change (for battle_maps.validate); raises on any rule break."""
    w, h = width_height(stock)
    allowed = set()
    for y in range(16):
        for x in range(16):
            at = PLACEMENT+y*16+x
            if stock[at] == 0 or movable(stock[at]):
                allowed.add(at)
            if edited[at] == stock[at]:
                continue
            if at not in allowed:
                raise FormatError("Only empty cells and existing start/random spots can change")
            code = edited[at]
            if code:
                if code not in codes(stock):
                    raise FormatError("Only start/random codes this map already uses can be placed")
                if not (1 <= x < w-1 and 1 <= y < h-1) or edited[GRID+y*16+x] != 1:
                    raise FormatError("A start or random spot must sit on an interior floor tile")
    before, after = Counter({c: len(v) for c, v in spots(stock).items()}), Counter({c: len(v) for c, v in spots(edited).items()})
    for code in before:
        limit = LIMITS[code & 0xF0]
        if not 1 <= after[code] <= limit:
            raise FormatError(f"{label(code)}: keep between 1 and {limit} cells")
    # a code that stayed in place may not lose its floor through a grid edit
    for code, cells in spots(edited).items():
        for x, y in cells:
            if edited[GRID+y*16+x] != stock[GRID+y*16+x] and edited[GRID+y*16+x] != 1:
                raise FormatError("A start or random spot must stay on a floor tile")
    return allowed


def update(stock, current, x, y, code):
    if type(x) is not int or type(y) is not int or not (0 <= x < 16 and 0 <= y < 16):
        raise FormatError("Select a cell")
    if type(code) is not int or (code and code not in codes(stock)):
        raise FormatError("Select a start/random code this map uses, or 0 to clear")
    out = bytearray(current)
    out[PLACEMENT+y*16+x] = code
    validate(stock, bytes(out))
    return bytes(out)


def move(stock, current, code, source, target):
    """Move one cell of `code` from source to target in a single checked step."""
    out = bytearray(current)
    sx, sy = source;tx, ty = target
    if out[PLACEMENT+sy*16+sx] != code:
        raise FormatError("The source cell does not hold that spot")
    out[PLACEMENT+sy*16+sx] = 0
    if out[PLACEMENT+ty*16+tx] != 0:
        raise FormatError("The target cell is not empty")
    out[PLACEMENT+ty*16+tx] = code
    validate(stock, bytes(out))
    return bytes(out)
