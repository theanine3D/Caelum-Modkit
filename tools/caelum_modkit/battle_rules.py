"""Map rule overrides, bounded by the original 8023541C validator.

Every byte below 0x80 fixes that rule and every negative byte inherits it: port_cards_802C5544
(RuleMenu_CopyDefaultTable) locks the rule-menu item of each non-negative byte and copies the
default table's value for negative ones (and for 0 in fields 3, 4 and 7). An all-0xFF block is
therefore not a special case: it is the same table with every field inherited, so authoring fixed
rules into it (free-battle maps) and returning a story block to all-inherit are both allowed."""
from .formats import FormatError

OFFSET, SIZE = 0x1DDC, 20
# offset: (label, maximum, explanation)
FIELDS = {
    0: ("Battle time", 36, "Units of 5 minutes; 0 = unlimited"),
    1: ("Phase time", 120, "Seconds; 0 = unlimited"),
    2: ("Allowed cards", 3, "0 all; 1 N; 2 N/R; 3 N/R/S"),
    3: ("Minimum die", 9, "0 = default minimum 1"),
    4: ("Maximum die", 9, "0 = default maximum 6"),
    5: ("Disable deck shuffle", 1, "0 no; 1 yes"),
    6: ("Disable deck loop", 1, "0 no; 1 yes"),
    7: ("Story Character HP", 99, "0 = default 15"),
    8: ("HP mode", 2, "0 player defeat; 1 team defeat; 2 common HP"),
    9: ("No assist cards", 1, "0 no; 1 yes"),
    11: ("Dice exchange", 2, "0 high die to ATK; 1 high die to DEF; 2 none"),
    12: ("Disable dice boost", 1, "0 no; 1 yes; maximum die 1/2 requires 1"),
}


def available(stock):
    return len(stock) == 0x5A18


def all_inherit(data):
    return data[OFFSET:OFFSET+SIZE] == b"\xff"*SIZE


def validate(stock, current):
    if len(stock) != 0x5A18 or len(current) != len(stock):
        raise FormatError("Invalid map rule resource size")
    before, after = stock[OFFSET:OFFSET+SIZE], current[OFFSET:OFFSET+SIZE]
    if before == after:
        return
    for i, (a, b) in enumerate(zip(before, after)):
        if a == b:
            continue
        if i not in FIELDS or not (b == 255 or 0 <= b <= FIELDS[i][1]):
            raise FormatError("Unsupported or out-of-range map rule")
    low, high = after[3], after[4]
    if low != 255 and high != 255 and (low or 1) > (high or 6):
        raise FormatError("Minimum die must not exceed maximum die (0 means 1/6)")
    if high in (1, 2) and after[12] != 1:
        raise FormatError("Maximum die 1 or 2 requires Disable dice boost = 1")


def update(stock, current, values):
    changed = bytearray(current)
    for field, value in values.items():
        if type(field) is not int or field not in FIELDS or type(value) is not int or not (value == 255 or 0 <= value <= FIELDS[field][1]):
            raise FormatError("Select a supported rule and a value in its range, or 255 to inherit")
        changed[OFFSET+field] = value
    validate(stock, bytes(changed))
    return bytes(changed)
