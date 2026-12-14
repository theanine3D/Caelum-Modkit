"""Bounded container discovery and decoding shared by Modkit readers/writers."""
from __future__ import annotations

import re
import struct
from pathlib import PurePosixPath

LIMIT = 64 * 1024 * 1024
MEMBERS = 8192
# Episode I&II SOUND.BIN: an AFS without a name table holding 38 MusyX banks of four files each, in this order
# (pso-decomp src/pso/audio/SoundControlState.cpp sound_bank_filenames / sound_bank_file_indices: <bank>.proj,
# .pool, .sdir, .samp). Episode III's sound.bin names its members itself.
EP12_SOUND_BANKS = ("player", "weapon", "technic", "system", "a_enemy", "a_env", "b1_enemy", "b2_enemy", "b3_enemy",
                    "b4_enemy", "b5_enemy", "b6_enemy", "b7_enemy", "b81_enemy", "b82_enemy", "c_enemy", "c_env", "city",
                    "d1_enemy", "d1_env", "d2_enemy", "d2_env", "f_enemy", "f_env", "j_enemy", "j_env", "m_enemy",
                    "m_env", "nb_enemy", "nb_env", "t_enemy", "t_env", "v1_enemy", "v1_env", "v2_enemy", "v2_env",
                    "w_enemy", "w_env")
EP12_SOUND_FILES = tuple(f"{bank}.{part}" for bank in EP12_SOUND_BANKS for part in ("proj", "pool", "sdir", "samp"))


class FormatError(ValueError):
    pass


def ascii_fold(value):
    return value.translate(str.maketrans("ABCDEFGHIJKLMNOPQRSTUVWXYZ", "abcdefghijklmnopqrstuvwxyz"))


def prs_decode(data, start=0, limit=LIMIT):
    from .scan_codec import prs
    result = prs(data, start, limit)
    return result if result is not None else prs_decode_python(data, start, limit)


def prs_decode_python(data, start=0, limit=LIMIT):
    out = bytearray()
    pos, bits, left = start, 0, 0
    def byte():
        nonlocal pos
        if pos >= len(data):
            raise FormatError("Truncated PRS stream")
        value = data[pos]
        pos += 1
        return value
    def bit():
        nonlocal bits, left
        if not left:
            bits, left = byte(), 8
        value = bits & 1
        bits >>= 1
        left -= 1
        return value
    while True:
        if bit():
            if len(out) >= limit:
                raise FormatError("PRS expansion limit exceeded")
            out.append(byte())
            continue
        if bit():
            word = byte() | byte() << 8
            if not word:
                return bytes(out), pos
            offset = (word >> 3) - 8192
            length = (word & 7) + 2 if word & 7 else byte() + 1
        else:
            length = (bit() << 1 | bit()) + 2
            offset = byte() - 256
        if offset >= 0 or len(out) + offset < 0:
            raise FormatError("Invalid PRS back-reference")
        if len(out) + length > limit:
            raise FormatError("PRS expansion limit exceeded")
        for _ in range(length):
            out.append(out[offset])


def span(data, offset, size):
    if offset < 0 or size < 0 or offset + size > len(data):
        raise FormatError("Container member outside file")
    return data[offset:offset + size]


def bml_layout(data):
    if len(data) < 0x40:
        raise FormatError("Truncated BML header")
    candidates = [(int.from_bytes(data[4:8], order), order) for order in ("big", "little")]
    count, order = next(((n, o) for n, o in candidates if 0 < n <= 2000 and 0x40 + n * 0x40 <= len(data)), (0, "big"))
    if not count:
        raise FormatError("Invalid BML count/table")
    pos = (0x40 + count * 0x40 + 0x7FF) & ~0x7FF
    result = []
    for i in range(count):
        entry = span(data, 0x40 + i * 0x40, 0x40)
        name = entry[:32].split(b"\0")[0].decode("latin-1") or f"member_{i}"
        for part, field in (("model", 0x20), ("texture", 0x2C)):
            stored = int.from_bytes(entry[field:field + 4], order)
            expected = int.from_bytes(entry[field + (8 if field == 0x20 else 4):field + (12 if field == 0x20 else 8)], order)
            if not stored:
                continue
            while pos < len(data) and data[pos] == 0:
                pos += 1
            span(data, pos, stored)
            if expected > LIMIT:
                raise FormatError("BML decoded member exceeds limit")
            result.append({"name": name if part == "model" else str(PurePosixPath(name).with_suffix(".gvm")),
                           "offset": pos, "size": stored, "expected": expected, "part": part, "ordinal": i})
            pos += stored
    return result


def bml_decode(raw, expected):
    if expected in (0, len(raw)) and raw[:4] in (b"GJCM", b"NJCM", b"GVMH", b"NMDM", b"GJTL", b"NJTL"):
        return raw
    decoded, _ = prs_decode(raw)
    if len(decoded) != expected:
        raise FormatError("BML decoded-size mismatch")
    return decoded


def pae_payload(data):
    if len(data) < 32:
        raise FormatError("Truncated PAE header")
    expected = int.from_bytes(data[4:8], "big")
    if not 0 < expected <= LIMIT:
        raise FormatError("Invalid PAE decoded size")
    body = prs_decode(data, 32)[0] if int.from_bytes(data[2:4], "big") & 1 else data[32:]
    body = span(body, 0, expected)
    ao, az, to, tz, go = struct.unpack_from(">5I", data, 12)
    span(body, ao, az)
    span(body, to, tz)
    if go >= len(body) or body[go:go+4] != b"GVMH":
        raise FormatError("PAE texture block is not a supported GVM bank")
    return body[go:]


def children(name, data, gsl=False):
    """Yield (display name, locator step, payload). Errors remain visible upstream. gsl: expand GSL archives
    (catalog.scan does on Episode I&II discs; Episode III catalogs keep their two GSLs whole, so their asset
    numbering, which projects store edits by, does not change)."""
    ext = PurePosixPath(name).suffix.lower()
    if gsl and ext == ".gsl":
        # gsl.py: table read as PSO3_Adx_LoadFileBlocking 0x80059594 reads it. A plain slice of the archive, tagged
        # so the project's writer rebuilds the archive (gsl.rebuild) instead of treating it as an AFS.
        from . import gsl as gsl_archive
        for member in gsl_archive.layout(data):
            yield member["name"], {"op": "slice", "offset": member["offset"], "size": member["size"],
                                   "ordinal": member["ordinal"], "container": "gsl"}, span(data, member["offset"], member["size"])
        return
    if data.startswith(b"AFS\0"):
        if len(data) < 8:
            raise FormatError("Truncated AFS header")
        count = int.from_bytes(data[4:8], "little")
        if not 0 < count <= MEMBERS or 8 + count * 8 > len(data):
            raise FormatError("Invalid AFS count/table")
        names = []
        table_end = 8 + count * 8
        if table_end + 8 <= len(data):
            no, ns = struct.unpack_from("<II", data, table_end)
            if ns >= count * 48 and no >= table_end and no + ns <= len(data):
                names = [data[no+i*48:no+i*48+32].split(b"\0")[0].decode("latin-1") for i in range(count)]
        if not names and PurePosixPath(name).name.lower() == "sound.bin" and count == len(EP12_SOUND_FILES):
            names = list(EP12_SOUND_FILES)
        for i in range(count):
            off, size = struct.unpack_from("<II", data, 8 + i * 8)
            if size and off < 8 + count * 8:
                raise FormatError("AFS payload overlaps member table")
            raw = span(data, off, size)
            yield names[i] if names and names[i] else f"member_{i:04d}.bin", {"op": "slice", "offset": off, "size": size, "ordinal": i}, raw
    elif ext == ".bml":
        for member in bml_layout(data):
            raw = span(data, member["offset"], member["size"])
            step = {"op": "bml", **member}
            decoded = bml_decode(raw, member["expected"])
            yield member["name"], step, decoded
    elif data.startswith(b"GVMH"):
        if len(data) < 12:
            raise FormatError("Truncated GVM header")
        count = int.from_bytes(data[10:12], "big")
        pos = 8 + int.from_bytes(data[4:8], "little")
        if not 0 < count <= 4096 or pos < 12 or pos > len(data):
            raise FormatError("Invalid GVM header/count")
        found = 0
        while found < count:
            head = span(data, pos, 8)
            size = 8 + int.from_bytes(head[4:8], "little")
            if size < 8:
                raise FormatError("Invalid GVM chunk size")
            raw = span(data, pos, size)
            if head[:4] == b"GVRT":
                if size < 16:
                    raise FormatError("Truncated GVRT")
                yield f"texture_{found:04d}.gvr", {"op": "slice", "offset": pos, "size": size, "ordinal": found}, raw
                found += 1
            pos += size
    elif ext == ".pae":
        yield name + ".textures.gvm", {"op": "pae"}, pae_payload(data)
    elif ext in (".pr2", ".pr3", ".cpt") or PurePosixPath(name).name.lower() == "chatsensor.prs" or (ext == ".bin" and PurePosixPath(name).name.lower().startswith("ws_data")):
        if len(data) < 8:
            raise FormatError("Truncated encrypted PRS header")
        from .scan_codec import v2
        expected, seed = struct.unpack_from(">II", data)
        if not 0 < expected <= LIMIT:
            raise FormatError("Invalid encrypted PRS size")
        decoded, _ = prs_decode(v2(data[8:], seed))
        if len(decoded) != expected:
            raise FormatError("Encrypted PRS size mismatch")
        yield name + ".decoded", {"op": "encrypted_prs"}, decoded
    elif ext == ".prs":
        decoded, _ = prs_decode(data)
        yield str(PurePosixPath(name).with_suffix(".bin")), {"op": "prs", "start": 0}, decoded
    elif ext == ".bin" and len(data) >= 7 and 0 < int.from_bytes(data[:4], "big") <= LIMIT:
        # Only a successful bounded decode with the declared length is evidence.
        try:
            decoded, _ = prs_decode(data, 4)
        except FormatError:
            return
        if len(decoded) == int.from_bytes(data[:4], "big"):
            yield name + ".decoded", {"op": "prs", "start": 4}, decoded
    elif ext == ".bin" and len(data) <= 8 * 1024 * 1024 and PurePosixPath(name).name.startswith("member_"):
        try:
            decoded, end = prs_decode(data)
        except FormatError:
            return
        if len(data) - end <= 31 and not any(data[end:]) and decoded[:4] in (b"GVMH", b"GJCM", b"NJCM", b"NMDM", b"GJTL", b"NJTL", b"AFS\0"):
            yield name + ".decoded", {"op": "prs", "start": 0}, decoded


def classify(name, head, size, inside=None):
    """inside: the disc file a nested asset comes from (None for a disc file itself)."""
    lower = name.lower()
    base = PurePosixPath(lower).name
    ext = PurePosixPath(lower).suffix
    kind, category, evidence = "Unknown", "Files", "unrecognized"
    magic = head[:4]
    if magic == b"AFS\0":
        kind, evidence = "AFS archive", "header"
        category = "Audio" if base == "sound.bin" else "Files"
    elif magic == b"GVMH": kind, category, evidence = "GVM texture bank", "Textures", "header"
    elif magic in (b"GVRT", b"GBIX", b"GVPL"): kind, category, evidence = "GX texture/palette", "Textures", "header"
    elif magic in (b"GJCM", b"NJCM", b"GJTL", b"NJTL"):
        kind, category, evidence = "Ninja model", "Scenes" if "scene/" in lower else "Characters", "header"
    elif magic == b"NMDM": kind, category, evidence = "Ninja motion", "Files", "header"   # no Animations tab (0.7.41)
    elif ext in (".njm", ".tam"):
        kind, category, evidence = ("Ninja motion" if ext == ".njm" else "Texture animation"), "Files", "path/profile; structure pending"
    elif head[:2] == b"\x80\x00" and b"(c)CRI" in head[:512]: kind, category, evidence = "ADX stream", "Audio", "header"
    elif ext == ".bml": kind, category, evidence = "BML archive", "Files" if "motion" in lower else "Characters", "structure pending"
    elif base == "plymotiondata.rlc":   # PlayerSystem_Init / PlyMotionData_Open: the player motions the game reads
        kind, category, evidence = "Player motion library (RelChunk)", "Files", "header; motion_catalog"
    elif base in ("plymotionnpctown.rel", "plyendingmotiondata.rel"):   # no code names them (the town NPCs read the .cpt)
        kind, category, evidence = "Unused motion REL", "Files", "no code names it"
    elif base == "plymotiondata.rel":   # never named by the code: the game reads PlyMotionData.rlc
        kind, category, evidence = "Unused player motion REL", "Files", "no code names it (the game reads PlyMotionData.rlc)"
    elif ext == ".rel":
        kind, evidence = "Data REL (variant unresolved)", "path/profile; structure pending"
        category = "Scenes" if "scene/" in lower else "Files" if "motion" in lower else "Characters" if base.startswith(("pl", "npc_")) else "Parameters"
        if base == "movie.rel": kind, category = "Executable REL (not a model)", "Files"
        elif base.startswith(("text", "shopmes_")): kind, category = "Text table REL", "Text"
        # QtOff*: Episode I/II offline quest and Challenge lists; no Episode III executable names or loads them.
        elif base.startswith("qtoff"): kind, category = "Unused Episode I/II quest list", "Files"
        elif base.endswith("c.rel") and "scene/" in lower: kind = "Scene collision REL"
        elif base.endswith("n.rel") and "scene/" in lower: kind = "Scene render/set REL"
    elif base.startswith("psocarddatatbl_base"):
        kind, category, evidence = "Card definitions", "Cards", "known source profile"
    elif "textcard" in base: kind, category, evidence = "Card text", "Text", "known source profile"
    elif base.startswith("text") or ext in (".pr2", ".pr3", ".fon"): kind, category, evidence = "Text/font archive", "Text", "path/profile"
    elif base == "aiprm.dat": kind, category, evidence = "AI parameters", "Battles", "known record-chain profile"
    elif "cardbattlemap/" in lower: kind, category, evidence = "Battle map/index", "Battles", "path/profile"
    elif ext == ".pae": kind, category, evidence = "PAE 2D package", "Quests" if "scenario" in lower else "Textures", "AE package: animation block, named texture table and GVM (pae.py, from PSO3_AePackage_Parse)"
    elif ext in (".adx", ".acx", ".sfd", ".samp", ".sdir", ".pool", ".proj"):
        kind, category, evidence = {".adx":"ADX stream", ".acx":"ACX stream collection", ".sfd":"Sofdec movie", ".samp":"MusyX samples", ".sdir":"MusyX sample directory", ".pool":"MusyX pool", ".proj":"MusyX project"}[ext], "Audio", "extension/profile"
    elif base in ("npcplayerchar.dat", "gameshowchar.dat"): kind, category, evidence = "Character appearance catalog", "Characters", "known source profile"
    elif ext == ".bin" and len(head) >= 16:
        code, labels, declared, marker = struct.unpack_from("<IIII", head)
        if marker == 0xFFFFFFFF and 16 <= code <= labels <= declared <= size:
            kind, category, evidence = "Quest bytecode", "Quests", "validated header bounds"
    if kind == "Unknown" and ext == ".dat":
        from .quest_sets import kind_of, SIZE
        placement = kind_of(name)
        if placement and size % SIZE[placement] == 0:
            kind = "NPC placement set" if placement == "npc" else "Object placement set"
            # story chapter sets and Episode I&II sets (no folder; no Episode III file has such a name) go to Quests
            category = "Quests"
            evidence = "game loader/editor record layout"
    if kind == "Unknown" and ext == ".bin" and lower.startswith("scenario/") and re.search(r"/(hero|dark)_\d+\.bin$", lower):
        kind, category, evidence = "Story chapter descriptor", "Quests", "path/profile; structure pending"
    if kind == "Unknown" and ext == ".dat" and inside and inside.lower() in ("gsl_set_enemy.gsl", "gsl_set_object.gsl"):
        # Episode I&II placement sets: every member of the two set archives (294 on each build) parses and rebuilds
        # byte-exact with the record layouts of quest_sets (0x48 enemy/NPC, 0x44 object records).
        from .quest_sets import SIZE
        placement = "npc" if inside.lower() == "gsl_set_enemy.gsl" else "object"
        if size % SIZE[placement] == 0:
            kind = "NPC placement set" if placement == "npc" else "Object placement set"
            category, evidence = "Quests", "game loader/editor record layout; GSL set archive"
    if kind == "Unknown" and ext == ".gsl":
        kind, category, evidence = "GSL archive", "Files", "named sector table (gsl.py, from PSO3_Adx_LoadFileBlocking)"
    if kind == "Unknown" and ext == ".evt":   # Episode I&II area event lists (gsl_set_event.gsl)
        kind, category, evidence = "Event list", "Quests", "path/profile; structure pending"
    if kind == "Unknown" and ext == ".dat" and "/" not in name and re.fullmatch(r"quest\d+_[a-z]\.dat", lower) \
            and len(head) >= 16 and struct.unpack_from("<I", head)[0] in (1, 2, 3):
        # Episode I&II offline quest placements: object / enemy / wave sections per floor (quest_dat.py)
        kind, category, evidence = "Quest placement data", "Quests", "section layout (quest_dat.py), all disc quests rebuild byte-exact"
    if kind == "Unknown" and ext == ".bin" and re.fullmatch(r"scenario/(kranz|silfer|inolis|lura|endu|break)\d+_[ejfgs]\.bin", lower):
        # the manga cutscenes: message table, entry table and command stream (episode_text.py, from PSO3_Table_GetEntryPtr)
        kind, category, evidence = "Character episode script", "Quests", "message / entry tables and command stream (episode_text.py); all 145 rebuild byte-exact"
    if kind == "Unknown" and ext in (".dat", ".bin", ".pr2", ".pr3"):
        kind, category, evidence = "Data (schema unresolved)", "Parameters", "extension only"
    if ext == ".prs" and kind == "Unknown": kind, evidence = "PRS wrapper", "structure pending"
    if category == "Parameters":
        category = "Files" if kind == "Data (schema unresolved)" and size < 16 else retab(lower, base, category)   # < 16 bytes: archive padding
    if kind in ('BML archive', 'Ninja model'):
        from .props import PLAYER_PROPS
        if PurePosixPath((inside or name).lower()).name in PLAYER_PROPS:
            category = 'Props'
    return {"kind": kind, "category": category, "evidence": evidence}


# Files the Parameters fallback used to collect that belong to another tab (audit 2026-11-09,
# pso_ep3_caelum_modkit_parameters_audit.md). Matched on the base name (a PRS wrapper's decoded child has the same stem).
RETAB = (
    (r"(kranz|silfer|inolis|lura|endu|break)\d+_[efgjs]\.bin", "Text"),   # character episode: script + dialogue
    (r"tutal_.*\.bin", "Text"),                                             # tutorial step: script + text
    (r"ws_data_\w+\.bin", "Text"),                                         # chat word filter lists
    (r"aitalk\.bin", "Text"),                                               # CPU opponent battle chatter
    (r"symbolchat\.dat", "Text"),                                           # symbol chat presets
    (r"(bo\d+(op|en)cam|cam_\w+|commoncam)\.rel", "Battles"),             # battle / boss camera scripts
    (r"cardstagecommon\.rel", "Battles"),                                   # shared card-battle stage data
    (r"aichaindat\.bin", "Battles"),                                        # CPU card-combo recipes
    (r"fogentry(_a|_card)?\.dat|lightentry\.bin", "Scenes"),               # fog / light tables (edited per scene)
    (r"(map_\w+|[nr]_map_\d+)i\.bin", "Scenes"),                            # indirect-texture ("ind0") tables
    (r"([nr]_map_\d+|map_city\d+)d\.dat", "Scenes"),                        # battle stage / city object sets
    (r"indinfo\.dat", "Scenes"),                                            # indirect-texture info
    (r"(switcher|adending|addrawlinetask|dummy)\.(prs|rel|bin)", "Files"),  # executable / UI modules, placeholder
)


def retab(lower, base, category):
    """The tab of a file the classifier only knew as data: Parameters keeps real parameter tables."""
    for pattern, tab in RETAB:
        if re.fullmatch(pattern, base):
            return tab
    return category
