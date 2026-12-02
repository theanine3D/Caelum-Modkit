"""Initial Story Character tiles, read by port_spawn_8023CDE4 (8023CDE4).

Map +0x10C holds twelve packed facing/marker descriptors. The reader searches
the tile grid for the first matching low-six-bit marker, before StartBattle
normalizes special tiles to floor. Only existing unambiguous markers move here;
descriptors, team layouts and facing bytes remain unchanged.
"""
from collections import Counter

from .formats import FormatError

GRID, DESCRIPTORS = 12, 0x10C


def positions(data, marker):
    return [(i % 16, i // 16) for i, value in enumerate(data[GRID:GRID+256]) if value == marker]


def markers(stock):
    """Only referenced, unique interior markers without a placement code can move."""
    result = {}
    for descriptor in stock[DESCRIPTORS:DESCRIPTORS+12]:
        marker = descriptor & 63
        if descriptor == 255 or not 2 <= marker < 64:
            continue
        cells = positions(stock, marker)
        if len(cells) != 1:
            continue
        x, y = cells[0]
        if 1 <= x < stock[8]-1 and 1 <= y < stock[9]-1 and stock[0x1C68+y*16+x] == 0:
            result.setdefault(marker, []).append((descriptor >> 6) & 3)
    return result


def validate_grid(stock, edited, width, height, movable, placement=None):
    """Validate marker moves along with independent ordinary floor/block edits."""
    before, after = Counter(stock), Counter(edited)
    for marker in movable:
        if before[marker] != 1 or after[marker] != 1:
            raise FormatError("Each start marker must remain present exactly once")
    allowed = set()
    for i, (old, new) in enumerate(zip(stock, edited)):
        x, y = i % 16, i // 16
        interior = 1 <= x < width-1 and 1 <= y < height-1
        if interior and old in {0, 1, *movable} and (placement is None or placement[i] == 0):
            allowed.add(i)
            if new not in {0, 1, *movable}:
                raise FormatError("Only existing start markers and ordinary tiles may move")
        elif old != new:
            raise FormatError("Start markers cannot change borders, other special tiles or placement cells")
    return allowed


def validate(stock, edited):
    movable = markers(stock)
    allowed = validate_grid(stock[GRID:GRID+256], edited[GRID:GRID+256], stock[8], stock[9], movable,
                            stock[0x1C68:0x1D68])
    # A placement edit must not introduce a warp/random spot over a moved start.
    for marker in movable:
        for x, y in positions(edited, marker):
            if edited[0x1C68+y*16+x] != stock[0x1C68+y*16+x]:
                raise FormatError("A start marker cannot share an edited placement cell")
    return {GRID+i for i in allowed}


def move(stock, current, marker, target):
    if type(marker) is not int or marker not in markers(stock):
        raise FormatError("Select a unique existing start marker")
    if not isinstance(target, (tuple, list)) or len(target) != 2:
        raise FormatError("Select a destination cell")
    x, y = target
    if type(x) is not int or type(y) is not int or not (1 <= x < stock[8]-1 and 1 <= y < stock[9]-1):
        raise FormatError("A start marker must stay inside the map border")
    validate(stock, current)
    source = positions(current, marker)[0]
    if source == (x, y):
        return current
    if current[GRID+y*16+x] != 1 or current[0x1C68+y*16+x] != 0:
        raise FormatError("A start marker needs an empty interior floor tile")
    out = bytearray(current)
    out[GRID+source[1]*16+source[0]] = 1
    out[GRID+y*16+x] = marker
    validate(stock, bytes(out))
    return bytes(out)


def restore(stock, current):
    validate(stock, current)
    movable = markers(stock)
    out = bytearray(current)
    for i in range(256):
        if out[GRID+i] in movable:
            out[GRID+i] = 1
    for i in range(256):
        if stock[GRID+i] in movable:
            out[GRID+i] = stock[GRID+i]
    return bytes(out)
