"""Existing-card stats and stock ability templates in Caelum's common schema."""
import hashlib
import json
from pathlib import Path
import struct
import re
import subprocess
import tempfile

from . import native
from .expansion import card_records, STRIDE
from .formats import FormatError

FIELDS = {"cost": (0x45, 1), "hp": (0x48, 2), "ap": (0x4C, 2), "tp": (0x50, 2), "mv": (0x54, 2)}
TYPES = ("Hunter SC", "Arkz SC", "Item", "Creature", "Action", "Assist")
EFFECT_START, EFFECT_SIZE = 0xC7, 0x20
# Names embedded in each record: (offset, field size, encoding). Each keeps a terminating NUL.
NAMES = {"name_en": (0xA0, 0x14, "ascii"), "short_en": (0xBF, 8, "ascii"),
         "name_jp": (0x04, 0x40, "shift_jis"), "short_jp": (0xB4, 11, "shift_jis")}

# Who may use a card (class limits): record +0x92, the card's target mode as PSO3_Card_IsUsableByChar 802788AC asks
# PSO3_Ability_EvalTargetMode 80278464 (port sys/queue78.c; slot -1 reads +0x92) about a story character's card. For
# item cards it limits the character: 1 / 2 / 3 = the SC card's class (s16 +0x96) is 0 Hunter / 1 Ranger / 2 Force,
# 10 = Hunter or Ranger, 27 = Hunter or Force, 28 = Ranger or Force, 11-26 = the SC card id is in one of the lists
# at 0x8047E850 (PAL DOL; Caelum runs that table for every disc), 0 = anyone. Action cards use the same byte for other
# target modes (4-9: own team, other team...), so only item cards' class limits are editable. Deck editing
# (TCCAeObjDeck_RebuildCardsUsable 802EAEE0) and the battle hand (port battle11.c) both ask it.
USABLE_AT = 0x92
CLASS_LIMITS = {0: "Any character", 1: "Hunters only", 2: "Rangers only", 3: "Forces only",
                10: "Hunters and Rangers", 27: "Hunters and Forces", 28: "Rangers and Forces"}
CLASS_SETS = {frozenset({0, 1, 2}): 0, frozenset({0}): 1, frozenset({1}): 2, frozenset({2}): 3,
              frozenset({0, 1}): 10, frozenset({0, 2}): 27, frozenset({1, 2}): 28}   # SC classes -> code
CLASS_NAMES = ("Hunter", "Ranger", "Force")   # SC card class +0x96: Orland/Sil'fer 0, Kranz/Guykild 1, Ino'lis/Break 2
CHARACTER_LISTS = {   # code -> SC card ids (PAL DOL 0x8047E850 + 4 * (code - 11), lists ended by -1)
    11: (1, 2, 3, 4, 6, 273, 274, 277, 682, 683, 686, 687, 690, 691, 692, 693, 716, 717, 718, 719, 721, 725, 726, 729),
    12: (1, 275, 682, 684, 716, 727),
    13: (3, 4, 6, 272, 274, 276, 683, 685, 687, 689, 691, 693, 718, 719, 721, 724, 726, 728),
    14: (1, 3, 4, 273, 277, 274, 682, 683, 690, 691, 692, 693, 716, 718, 719, 725, 726, 729),
    15: (272, 275, 684, 685, 724, 727),
    16: (1, 3, 272, 273, 275, 682, 684, 685, 690, 691, 716, 718, 724, 725, 727),
    17: (1, 2, 5, 275, 682, 684, 686, 688, 716, 717, 720, 727),
    18: (4, 683, 719),
    19: (2, 5, 686, 688, 717, 720),
    20: (6, 276, 687, 689, 721, 722),
    21: (3, 6, 274, 276, 687, 689, 691, 693, 718, 721, 726, 728),
    22: (1, 2, 4, 6, 682, 683, 686, 687, 716, 717, 719, 721),
    23: (5, 276, 688, 689, 720, 728),
    24: (3, 274, 691, 693, 718, 726),
    25: (3, 4, 6, 274, 683, 687, 691, 693, 718, 719, 721, 726),
    26: (5, 272, 275, 276, 684, 685, 688, 689, 720, 724, 727, 728)}
EDITABLE = (*FIELDS, "usable")   # the bounded record fields (new cards' "stats" too)


def usable(record):
    return record[USABLE_AT]


def class_limit_text(code, card_names=None):
    """'Hunters only' / 'Only these characters: Orland, Kranz, ...' / 'Target mode 7 (not a class limit)'."""
    if code in CLASS_LIMITS:
        return CLASS_LIMITS[code]
    if code in CHARACTER_LISTS:
        ids = CHARACTER_LISTS[code]
        named = [card_names[i] for i in ids if card_names and card_names.get(i) and card_names[i] != "???"]
        return f"Only these characters (list {code}): " + (", ".join(dict.fromkeys(named)) if named else f"{len(ids)} character cards")
    return f"Target mode {code} (not a class limit)"


def effect_slots(record):
    return [record[EFFECT_START+i*EFFECT_SIZE:EFFECT_START+(i+1)*EFFECT_SIZE] for i in range(3)]


def active_effect(slot):
    return bool(slot[0] and slot[1])


def magnitude(slot):
    return slot[2:17].split(b"\0", 1)[0].decode("ascii", "replace")


def effect_key(slot):
    # Slot ordinal (+0) and localized label index (+31) belong to the destination.
    return slot[1:2] + slot[17:31]


def effect_templates(data):
    return [(int.from_bytes(row[:4], "big"), i, name(row), slot)
            for row in records(data) for i, slot in enumerate(effect_slots(row)) if active_effect(slot)]


def numeric_magnitude(text):
    if not isinstance(text, str) or not re.fullmatch(r"-?(0|[1-9][0-9]{0,2})", text) or not -127 <= int(text) <= 127:
        raise FormatError("Use an integer magnitude from -127 to 127, or retain the selected stock expression")
    return text.encode("ascii").ljust(15, b"\0")


def update_effect(data, card_id, slot_index, *, stock, template=None, expression=None):
    table = records(data)
    if type(slot_index) is not int or not 0 <= slot_index < 3:
        raise FormatError("Select an existing ability slot (1–3)")
    index = next((i for i, row in enumerate(table) if int.from_bytes(row[:4], "big") == card_id), None)
    if index is None:
        raise FormatError("Unknown card ID")
    slot = bytearray(effect_slots(table[index])[slot_index])
    if not active_effect(slot):
        raise FormatError("Adding ability slots is not enabled; select an existing active slot")
    if template is not None:
        donor = next((s for ident, ordinal, _, s in effect_templates(stock) if (ident, ordinal) == template), None)
        if donor is None:
            raise FormatError("Select a stock ability template")
        slot[1:31] = donor[1:31]
    if expression is not None and expression != magnitude(slot):
        slot[2:17] = numeric_magnitude(expression)
    start = index*STRIDE + EFFECT_START + slot_index*EFFECT_SIZE
    result = data[:start] + bytes(slot) + data[start+EFFECT_SIZE:]
    validate(stock, result)
    return result


def records(data):
    result, tail = card_records(data)
    if len(result) != 700 or len(data) != 207584 or len(tail) != 384:
        raise FormatError("Card editing requires the verified 700-record table and complete footer")
    return result


def profile(report, asset, parent):
    profiles = json.loads((Path(__file__).parent/"source_profiles.json").read_text())["profiles"]
    keys = ("disc_id", "revision", "header_sha256", "fst_sha256")
    known = next((p for p in profiles if all(p["identity"][key] == report["identity"].get(key) for key in keys)), None)
    if known is None:
        raise FormatError("Card authoring is not verified for this disc profile")
    locator = asset["locator"]
    if len(locator) != 2 or locator[0]["path"] != "PsoCardDataTbl_Base.prs" or locator[1] != {"op": "prs", "start": 0}:
        raise FormatError("Unsupported card table framing")
    expected = next(r["sha256"] for r in known["representatives"] if r["label"] == "Cards / Card definitions")
    if hashlib.sha256(parent).hexdigest() != expected:
        raise FormatError("Card source does not match the verified stock table")
    return known["identity"]["region"]


def normalize(stock, region):
    records(stock)
    if region == "pal":
        return stock
    if region not in ("usa", "japan"):
        raise FormatError("Unsupported card source region")
    exe = native.bridge_path("card_bridge")
    if not exe.is_file():
        raise FormatError("Run tools/build_modkit.ps1 to build the card normalizer")
    with tempfile.TemporaryDirectory(prefix="caelum_modkit_cards_") as folder:
        folder = Path(folder)
        source, target = folder/"stock.bin", folder/"common.bin"
        source.write_bytes(stock)
        result = subprocess.run([str(exe), "2" if region == "usa" else "3", str(source), str(target)],
                                capture_output=True, timeout=15,
                                creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        if result.returncode:
            raise FormatError(result.stderr.decode("utf-8", "replace").strip())
        output = target.read_bytes()
    records(output)
    if output[700*STRIDE:] != stock[700*STRIDE:]:
        raise FormatError("Card normalizer changed the stock footer")
    return output


def values(record):
    return {name: int.from_bytes(record[offset:offset+size], "big") for name, (offset, size) in FIELDS.items()}


def names(record):
    return {key: record[offset:offset+size].split(b"\0")[0].decode(encoding, "replace")
            for key, (offset, size, encoding) in NAMES.items()}


def name_field(key, text):
    offset, size, encoding = NAMES[key]
    if not isinstance(text, str) or not text or text != text.strip() or not text.isprintable():
        raise FormatError("Card names must be non-empty printable text without outer spaces")
    try:
        raw = text.encode(encoding, "strict")
    except UnicodeError:
        raise FormatError(f"Card name uses characters outside {encoding}") from None
    if len(raw) >= size:
        raise FormatError(f"Card name must fit {size-1} encoded bytes")
    return raw.ljust(size, b"\0")


def update(data, card_id, changes):
    table = records(data)
    index = next((i for i, row in enumerate(table) if int.from_bytes(row[:4], "big") == card_id), None)
    if index is None:
        raise FormatError("Unknown card ID; adding cards is not enabled")
    fields = {}
    for name, value in changes.items():
        if name in NAMES:
            fields[NAMES[name][0]] = name_field(name, value)
            continue
        if name == "usable":
            if type(value) is int and value == table[index][USABLE_AT]:
                continue   # unchanged (also a non-item card's target mode)
            if type(value) is not int or not (value in CLASS_LIMITS or value in CHARACTER_LISTS):
                raise FormatError("Class limit: use 0 (anyone), 1-3, 10, 27, 28 or a character list 11-26")
            if table[index][0x44] != 2 and value != table[index][USABLE_AT]:
                raise FormatError("Class limits apply to item cards only (other cards use that byte for their target)")
            continue
        if name not in FIELDS or type(value) is not int:
            raise FormatError("Only cost/HP/AP/TP/movement, class limit and name edits are supported")
        if name == "cost":
            valid = 0 <= value <= 7
        elif name == "mv":
            valid = value == 0 or 1000 <= value <= 1009
        else:
            mode, number = divmod(value, 1000)
            valid = (mode == 0 and number == 0) or (1 <= mode <= 4 and (0 <= number <= 127 or number == 999))
        if not valid:
            raise FormatError(f"Invalid {name}: use cost 0–7, movement 0/1000–1009, or stat modes 0–4 with value 0–127/999 (variable)")
    result = bytearray(data)
    for name, value in changes.items():
        if name in NAMES:
            continue
        if name == "usable":
            result[index*STRIDE+USABLE_AT] = value
            continue
        offset, size = FIELDS[name]
        start = index*STRIDE+offset
        result[start:start+size] = value.to_bytes(size, "big")
    for offset, raw in fields.items():
        result[index*STRIDE+offset:index*STRIDE+offset+len(raw)] = raw
    return bytes(result)


def name(record):
    english = record[0xA0:0xB4].split(b"\0")[0].decode("shift_jis", "replace").strip()
    return english or record[4:0x44].split(b"\0")[0].decode("shift_jis", "replace").strip()


def validate(stock, edited):
    original, changed = records(stock), records(edited)
    if stock[700*STRIDE:] != edited[700*STRIDE:]:
        raise FormatError("Card sentinel/footer must remain unchanged")
    templates = {}
    for _, _, _, slot in effect_templates(stock):
        templates.setdefault(effect_key(slot), set()).add(slot[2:17])
    for index, (before, after) in enumerate(zip(original, changed)):
        if before == after:
            continue
        changes = {key: value for key, value in values(after).items() if value != values(before)[key]}
        card_id = int.from_bytes(before[:4], "big")
        for key, (offset, size, _) in NAMES.items():
            if before[offset:offset+size] != after[offset:offset+size]:
                changes[key] = names(after)[key]
        if before[USABLE_AT] != after[USABLE_AT]:
            changes["usable"] = after[USABLE_AT]
        expected = bytearray(update(stock, card_id, changes)[index*STRIDE:(index+1)*STRIDE])
        for ordinal, (old_slot, new_slot) in enumerate(zip(effect_slots(before), effect_slots(after))):
            if old_slot == new_slot:
                continue
            if (not active_effect(old_slot) or not active_effect(new_slot)
                    or old_slot[0] != new_slot[0] or old_slot[31] != new_slot[31]
                    or effect_key(new_slot) not in templates):
                raise FormatError("Ability edits require an existing slot and stock template; ordinal/label must stay unchanged")
            if new_slot[2:17] not in templates[effect_key(new_slot)]:
                if numeric_magnitude(magnitude(new_slot)) != new_slot[2:17]:
                    raise FormatError("Invalid magnitude framing")
            start = EFFECT_START + ordinal*EFFECT_SIZE
            expected[start:start+EFFECT_SIZE] = new_slot
        if after != expected:
            raise FormatError("Card edits changed an ID, text or unknown field")


def stat_text(packed):
    mode, value = divmod(packed, 1000)
    if not mode:
        return "—"
    if value == 999:
        return f"Variable ({mode})"
    return ("+" if mode == 2 else "−" if mode == 3 else "") + str(value) + (" (special)" if mode == 4 else "")
