"""Episode I&II quest placement files: questNN_j.dat at the disc root (one per offline quest, every language).

Layout (all 30 files of the Plus discs and 26 of the original USA / Europe discs; little-endian):
    section: u32 type, u32 next (= 16 + size), u32 floor, u32 size, then `size` bytes
             type 1 = objects (0x44-byte records, quest_sets OBJECT), 2 = enemies and NPCs (0x48, quest_sets NPC),
             3 = wave events (kept as they are)
    end:     16 zero bytes
The floor is the quest's own floor number in its episode (Episode I: Pioneer 2 0, Forest 1-2, ...; Episode II: Lab 0,
VR Temple Alpha 1, ... Tower 17). The object / enemy class tables are the game's per-area tables (quest_types_ep12.json:
areas 0-17 Episode I, 18-35 Episode II), so the episode is the one whose tables hold every type of the file (quests
27-29 of the Plus discs are Episode II, every other one Episode I).
These files used to be listed as unresolved data; the Quests tab now lists each under its quest and Edit Placements
edits each object / enemy section like a placement set (quest_editor), stored as one Undo step (apply).
"""
import re
import struct

from . import quest_sets as qs
from .formats import FormatError

KIND = "Quest placement data"
NAME = re.compile(r"quest\d+_[a-z]\.dat")
SECTION_KINDS = {1: qs.OBJECT, 2: qs.NPC, 3: None}
SECTION_TITLES = {1: "Objects", 2: "Enemies and NPCs", 3: "Wave events"}
HEADER = 16
EPISODE_BASE = {1: 0, 2: 18}


def is_name(name):
    return "/" not in name and NAME.fullmatch(name.lower()) is not None


def is_quest_dat(asset):
    return asset.get("kind") == KIND and asset.get("depth", 0) == 0 and is_name(asset["name"])


def parse(data):
    """[{'type', 'floor', 'body'}] of a quest .dat; refuses anything that would not rebuild byte for byte."""
    data = bytes(data)
    out, at = [], 0
    while True:
        if at + HEADER > len(data):
            raise FormatError("Quest data ends without its end marker")
        kind, nxt, floor, size = struct.unpack_from("<IIII", data, at)
        if kind == 0:
            if data[at:] != bytes(HEADER):
                raise FormatError("Quest data has bytes after its end marker")
            return out
        if kind not in SECTION_KINDS or nxt != HEADER + size or at + nxt > len(data):
            raise FormatError(f"Quest data section at {at:#x} is malformed")
        record = qs.SIZE.get(SECTION_KINDS[kind]) if SECTION_KINDS[kind] else None
        if record and size % record:
            raise FormatError(f"Quest data section at {at:#x} is not whole records")
        out.append({"type": kind, "floor": floor, "body": data[at + HEADER:at + nxt]})
        at += nxt


def build(sections):
    out = bytearray()
    for s in sections:
        out += struct.pack("<IIII", s["type"], HEADER + len(s["body"]), s["floor"], len(s["body"])) + s["body"]
    return bytes(out + bytes(HEADER))


def episode(sections):
    """1 or 2: the episode whose area tables hold the most of the file's object and enemy types (ties: Episode I)."""
    types = qs.types_ep12()
    best = None
    for ep, base in EPISODE_BASE.items():
        missing = 0
        for s in sections:
            kind = SECTION_KINDS[s["type"]]
            if kind is None:
                continue
            table = types["npcs" if kind == qs.NPC else "objects"].get(str(base + s["floor"]), {})
            size = qs.SIZE[kind]
            missing += sum(1 for i in range(0, len(s["body"]), size) if str(struct.unpack_from("<H", s["body"], i)[0]) not in table)
        if best is None or missing < best[1]:
            best = (ep, missing)
    return best[0]


def area_key(ep, floor):
    """The quest_sets area key of a section (its class table)."""
    return f"ep12:{EPISODE_BASE[ep] + floor}"


def area_name(ep, floor):
    names = qs.types_ep12()["areas"]
    index = EPISODE_BASE[ep] + floor
    return names[index] if 0 <= index < len(names) else f"floor {floor}"


def sections_info(data):
    """[(index, type, floor, records, label)] of every section, and the episode."""
    sections = parse(data)
    ep = episode(sections)
    out = []
    for i, s in enumerate(sections):
        kind = SECTION_KINDS[s["type"]]
        count = len(s["body"]) // qs.SIZE[kind] if kind else None
        what = SECTION_TITLES[s["type"]]
        label = f"{what} · {area_name(ep, s['floor'])} (floor {s['floor']})" + (f" · {count}" if count is not None else "")
        out.append((i, s["type"], s["floor"], count, label))
    return out, ep


def editable_sections(data):
    return [row for row in sections_info(data)[0] if SECTION_KINDS[row[1]]]


def map_name(ep, floor):
    """The area's map file stem (quest_types_ep12 "files": map_city00, map_jungle07, ...), or None."""
    area = EPISODE_BASE[ep] + floor
    return next((name for name, a in sorted(qs.types_ep12()["files"].items()) if a == area), None)


def section(data, index):
    """(kind, body, area key, set name) of an object / enemy section: the set name is the area's default map set
    (map_<area>_00o.dat / e.dat), which picks the reference scene and the models of a Placements GLB."""
    sections = parse(data)
    if not 0 <= index < len(sections):
        raise FormatError(f"Section {index} is not in this quest file")
    s = sections[index]
    kind = SECTION_KINDS[s["type"]]
    if kind is None:
        raise FormatError("Wave event sections hold no placements")
    ep = episode(sections)
    stem = map_name(ep, s["floor"]) or "map_city00"
    return kind, s["body"], area_key(ep, s["floor"]), f"{stem}_00{'e' if kind == qs.NPC else 'o'}.dat"


def with_section(data, index, body):
    """The file with section `index` replaced by `body` (a rebuilt placement set)."""
    sections = parse(data)
    s = sections[index]
    kind = SECTION_KINDS[s["type"]]
    if kind is None:
        raise FormatError("Wave event sections are kept as they are")
    qs.build(qs.parse(body, kind), kind)   # whole, canonical records
    sections[index] = dict(s, body=bytes(body))
    return build(sections)


def summary(data):
    """One line for the details: episode, floors, objects and enemies."""
    rows, ep = sections_info(data)
    objects = sum(r[3] for r in rows if r[1] == 1)
    enemies = sum(r[3] for r in rows if r[1] == 2)
    floors = []
    for r in rows:
        name = area_name(ep, r[2])
        if name not in floors:
            floors.append(name)
    return f"Episode {'I' if ep == 1 else 'II'} · {objects} objects, {enemies} enemies / NPCs · " + ", ".join(floors)


def validate(data):
    if build(parse(data)) != bytes(data):
        raise FormatError("Quest data edit is not canonical")
    return data


def apply(project, asset_id, data):
    """Store an edited quest .dat as one Undo step (an unchanged file removes the edit)."""
    from .scene_import import Reader
    asset = project.report["assets"][asset_id]
    if not is_quest_dat(asset):
        raise FormatError("Select a quest placement file (questNN_j.dat)")
    validate(data)
    project.editable_asset(asset_id)
    reader = Reader(project.report, project)
    edits = dict(project.edits)
    original = reader.read(asset_id, False)
    if data == original:
        edits.pop(str(asset_id), None)
    else:
        edits[str(asset_id)] = project.store(data)
    if str(asset_id) not in project.state["stock"]:
        project.state["stock"][str(asset_id)] = project.store(original)
    project.change(edits)
