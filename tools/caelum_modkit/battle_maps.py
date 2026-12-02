"""Constrained battle-grid edits with synchronized language map indexes."""
import hashlib
import json
from pathlib import Path
import re

from .formats import FormatError, prs_decode

MAP_SIZE, GRID, ENTRY, ENTRY_GRID = 0x5A18, 12, 0x220, 0x1C
# The battle stage (scene, camera, fog, music) of a map: map +0x0A, which TCardDemo_RecordBattleState copies into the
# battle record (+0x112, read by PSO3_CardMode_ChangeToRulesStage), and the selection index row's u16 at +4.
STAGE, INDEX_STAGE, MAX_STAGE = 0x0A, 4, 0x12


def kind(asset):
    if asset["depth"] != 0 or len(asset["locator"]) != 1:
        return None
    path = asset["locator"][0]["path"]
    match = re.fullmatch(r"CardBattleMap/m([0-9]{6})p_([efgjs])\.bin", path)
    if match:
        return "map", match[2], int(match[1])
    match = re.fullmatch(r"CardBattleMap/mapinf_([efgjs])\.bin", path)
    return ("index", match[1], None) if match else None


def profile(report, asset, raw):
    profiles = json.loads(Path(__file__).with_name("source_profiles.json").read_text())["profiles"]
    keys = ("disc_id", "revision", "header_sha256", "fst_sha256")
    known = next((p for p in profiles if all(p["identity"][k] == report["identity"].get(k) for k in keys)), None)
    manifest = json.loads(Path(__file__).with_name("map_profiles.json").read_text())
    expected = manifest["regions"].get(known["identity"]["region"], {}) if known else {}
    if not kind(asset) or expected.get(asset["locator"][0]["path"]) != hashlib.sha256(raw).hexdigest():
        raise FormatError("Map editing requires a verified indexed map/language source profile")


def unpack(raw, which):
    if which not in ("map", "index"):
        raise FormatError("Unsupported map resource")
    data, end = prs_decode(raw, 0 if which == "map" else 4)
    if which == "map":
        map_info(data)
    else:
        if len(raw) < 4 or int.from_bytes(raw[:4], "big") != len(data):
            raise FormatError("Map index size prefix mismatch")
        index_info(data)
    return data


def pack(raw, data, which, lang=None):
    from prs_encode import compress
    original = unpack(raw, which)
    if data == original:
        return raw
    validate(original, data, which, lang)
    _, end = prs_decode(raw, 0 if which == "map" else 4)
    return (len(data).to_bytes(4, "big") if which == "index" else b"") + compress(data) + raw[end:]


def map_info(data):
    if len(data) != MAP_SIZE or not 3 <= data[8] <= 16 or not 3 <= data[9] <= 16:
        raise FormatError("Unsupported map shape/dimensions")
    return {"number": int.from_bytes(data[4:8], "big"), "width": data[8], "height": data[9], "stage": data[10]}


def index_info(data):
    if len(data) < 16:
        raise FormatError("Truncated map index")
    count, reserved, table_size, size = [int.from_bytes(data[i:i+4], "big") for i in range(0, 16, 4)]
    pool = 16+table_size
    if count != 156 or reserved != 0 or table_size != count*ENTRY or size != len(data) or not pool < len(data) <= 1024*1024:
        raise FormatError("Unsupported map index header")
    rows = {}
    for i in range(count):
        offset = 16+i*ENTRY
        number = int.from_bytes(data[offset+6:offset+8], "big")
        if number in rows:
            raise FormatError("Duplicate map index identity")
        strings = []
        for j in range(4):
            at = pool+int.from_bytes(data[offset+8+j*4:offset+12+j*4], "big")
            end = data.find(b"\0", at)
            if not pool <= at <= end < len(data):
                raise FormatError("Map string pointer outside pool")
            strings.append(data[at:end])
        width, height = [int.from_bytes(data[offset+i:offset+i+2], "big") for i in (24, 26)]
        if not 3 <= width <= 16 or not 3 <= height <= 16:
            raise FormatError("Invalid map index dimensions")
        rows[number] = {"offset": offset, "grid": offset+ENTRY_GRID, "width": width, "height": height, "strings": strings}
    return rows


def check_pair(definition, index):
    info = map_info(definition)
    row = index_info(index).get(info["number"])
    if row is None or (row["width"], row["height"]) != (info["width"], info["height"]) or index[row["grid"]:row["grid"]+256] != definition[GRID:GRID+256]:
        raise FormatError("Map definition and selection index must have matching identity, dimensions and grid")
    return info, row


def stage(index, number):
    """A map's stage as its selection index row gives it."""
    row = index_info(index)[number]
    return int.from_bytes(index[row["offset"]+INDEX_STAGE:row["offset"]+INDEX_STAGE+2], "big")


def set_stage(current, index, value):
    """(map, index) with the map's stage set in both (new_scenes.py: battles on a new scene)."""
    info, row = check_pair(current, index)
    if type(value) is not int or not 0 <= value <= MAX_STAGE:
        raise FormatError("A map's stage must be 0-18")
    changed, changed_index = bytearray(current), bytearray(index)
    changed[STAGE] = value
    changed_index[row["offset"]+INDEX_STAGE:row["offset"]+INDEX_STAGE+2] = value.to_bytes(2, "big")
    return bytes(changed), bytes(changed_index)


def editable(stock, x, y):
    info = map_info(stock)
    return (type(x) is int and type(y) is int and 1 <= x < info["width"]-1 and 1 <= y < info["height"]-1
            and stock[GRID+y*16+x] in (0, 1) and stock[0x1C68+y*16+x] == 0)


def edit_definition(stock, current, x, y, value):
    """The map with one interior ordinary cell set to floor (1) / blocked (0): a map with no selection index row (a
    server download quest, download_quests.py)."""
    map_info(current)
    if type(value) is not int or value not in (0, 1) or not editable(stock, x, y):
        raise FormatError("Select an interior ordinary floor/blocked cell without a placement code")
    changed = bytearray(current)
    changed[GRID+y*16+x] = value
    validate(stock, bytes(changed), "map")
    return bytes(changed)


def edit(stock, current, index, x, y, value):
    info, row = check_pair(current, index)
    changed = edit_definition(stock, current, x, y, value)
    changed_index = bytearray(index)
    changed_index[row["grid"]+y*16+x] = value
    return changed, bytes(changed_index)


def validate(stock, edited, which, lang=None):
    if len(stock) != len(edited):
        raise FormatError("Map resource size must remain unchanged")
    if which == "map":
        from . import battle_rules as rules
        from . import opponents
        from . import map_spawns
        map_info(stock);map_info(edited)
        allowed = map_spawns.validate(stock, edited)
        rules.validate(stock, edited)
        allowed.update(range(rules.OFFSET, rules.OFFSET+rules.SIZE))
        allowed.update(opponents.validate(stock, edited, lang))
        from . import map_ai
        allowed.update(map_ai.validate(stock, edited))
        from . import map_starts
        allowed.update(map_starts.validate(stock, edited))
        # messages and CPU dialogue (map_dialogue), reward cards / drop levels / unavailable Story Characters
        # (map_rewards): free text and id lists, checked by their own editors
        allowed.update(range(0x2440, 0x59D8))
        allowed.update(range(0x59E0, 0x5A10))
        if edited[STAGE] != stock[STAGE]:
            if not 0 <= edited[STAGE] <= MAX_STAGE:
                raise FormatError("A map's stage must be 0-18 (PSO3_MapData_ValidateStageId)")
            allowed.add(STAGE)
    elif which == "index":
        before, after = index_info(stock), index_info(edited)
        if before.keys() != after.keys():
            raise FormatError("Map index identities must remain unchanged")
        allowed = set()
        for number, row in before.items():
            from . import map_spawns
            at = row["grid"]
            original, current = stock[at:at+256], edited[at:at+256]
            movable = {v for v in original if 2 <= v < 64 and original.count(v) == 1}
            allowed.update(at+i for i in map_spawns.validate_grid(original, current, row["width"], row["height"], movable))
            stage_at = row["offset"]+INDEX_STAGE
            if edited[stage_at:stage_at+2] != stock[stage_at:stage_at+2]:
                if not 0 <= int.from_bytes(edited[stage_at:stage_at+2], "big") <= MAX_STAGE:
                    raise FormatError("A map's stage must be 0-18")
                allowed.update((stage_at, stage_at+1))
    else:
        raise FormatError("Unsupported map resource")
    if any(a != b and i not in allowed for i, (a, b) in enumerate(zip(stock, edited))):
        raise FormatError("Map edit changed protected data outside supported grid, rule or opponent fields")
