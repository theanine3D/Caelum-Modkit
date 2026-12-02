"""GSL archives (gsl_<area>.gsl, ItemPT.gsl, ItemRT.gsl): a named-file table and sector-aligned members.

Ground truth, from the ported loaders (the same engine in Episode III and Episode I&II):
- PSO3_Adx_LoadFileBlocking 0x80059594 (caelum/port/render/zz_modkit_audio.c port_snd_80059594) opens the archive
  and reads its first 6 sectors (6 x 0x800 = 0x3000 bytes) into the table at 0x804979A0: 0x30-byte records. The
  member count is the index of the first of the first 255 records whose name starts with a zero byte; when all 255
  are filled the count stays 0 and the archive is unusable, so an archive holds at most 254 members.
- PSO3_Str_CompareThunk 0x80059488 (caelum/port/sys/file.c port_scrb_80059488) looks a file name up with strcmp
  over the counted records: exact and case-sensitive, the first match wins. A name found there is read from the
  archive (record +0x20 = start sector inside the archive, +0x24 = byte size; PSO3_File_GetSizeImpl 0x800590EC reads
  +0x24); only a name the open archive lacks comes from the disc's file system. While an archive is open its copy of
  a file wins over a loose file of the same name.

Record: char name[0x20] (NUL-terminated), u32 sector, u32 size, 8 bytes zero (all big-endian).
Every disc archive (204 on the four Episode I&II builds, 13,340 members; temp/ep12_scan_1113/gsl_layout.py) has: the
table area exactly 0x3000 bytes, zero after the last record, members in table order, each at the next 0x800 boundary
after the previous one, zero padding, and the file padded to 0x800. 72 names occur twice or more in one archive; the
copies are always byte-identical (the lookup only ever returns the first). rebuild() writes that same layout, so an
unedited archive comes back byte-exact, and an edited member also replaces the other copies of its name.
"""
from __future__ import annotations

import struct

from .formats import FormatError

SECTOR = 0x800
TABLE = 6 * SECTOR          # the 6 sectors PSO3_Adx_LoadFileBlocking reads
RECORD = 0x30
MAX_MEMBERS = 254           # the 255th record must stay empty for the count to be stored
NAME_BYTES = 0x1F           # 0x20 with its NUL
LIMIT = 256 * 1024 * 1024


def is_gsl(name):
    return name.lower().endswith(".gsl")


def layout(data):
    """[{name, offset, size, ordinal}] in table order (offset in bytes from the archive start)."""
    if len(data) < TABLE:
        raise FormatError("Truncated GSL table")
    members = []
    for ordinal in range(MAX_MEMBERS + 1):
        record = data[ordinal * RECORD:(ordinal + 1) * RECORD]
        if record[0] == 0:
            break
        if ordinal == MAX_MEMBERS:
            raise FormatError("GSL table has more than 254 members (the game would not use it)")
        raw_name = record[:0x20]
        if b"\0" not in raw_name:
            raise FormatError("GSL member name without its NUL")
        name = raw_name.split(b"\0")[0]
        try:
            text = name.decode("ascii")
        except UnicodeDecodeError:
            raise FormatError("GSL member name is not ASCII")
        if any(c in text for c in "/\\") or not text.isprintable():
            raise FormatError("Unsafe GSL member name")
        sector, size = struct.unpack_from(">II", record, 0x20)
        offset = sector * SECTOR
        if offset < TABLE or size > LIMIT or offset + size > len(data):
            raise FormatError(f"GSL member {text} lies outside the archive")
        members.append({"name": text, "offset": offset, "size": size, "ordinal": ordinal})
    if not members:
        raise FormatError("Empty GSL table")
    return members


def member(data, ordinal):
    for m in layout(data):
        if m["ordinal"] == ordinal:
            return data[m["offset"]:m["offset"] + m["size"]]
    raise FormatError("GSL member ordinal outside the table")


def rebuild(raw, changes):
    """The archive with members replaced ({ordinal: bytes}); the table order and names are kept. A changed member's
    other same-name copies take the same bytes (they are identical on the disc and the game reads only the first)."""
    members = layout(raw)
    stock = [raw[m["offset"]:m["offset"] + m["size"]] for m in members]
    payloads = list(stock)
    by_name = {}
    for m in members:
        by_name.setdefault(m["name"], []).append(m["ordinal"])
    for ordinal, data in changes.items():
        if type(ordinal) is not int or not 0 <= ordinal < len(members):
            raise FormatError("GSL member ordinal outside the table")
        for twin in by_name[members[ordinal]["name"]]:
            if twin != ordinal and twin in changes and changes[twin] != data:
                raise FormatError(f"Two different edits to the copies of {members[ordinal]['name']}")
            payloads[twin] = bytes(data)
    table = bytearray(TABLE)
    body = bytearray()
    for m, payload in zip(members, payloads):
        offset = TABLE + len(body)
        name = m["name"].encode("ascii")
        if len(name) > NAME_BYTES:
            raise FormatError("GSL member name longer than 31 characters")
        record = name + bytes(0x20 - len(name)) + struct.pack(">II", offset // SECTOR, len(payload)) + bytes(8)
        table[m["ordinal"] * RECORD:(m["ordinal"] + 1) * RECORD] = record
        body += payload + bytes(-len(payload) % SECTOR)
    result = bytes(table + body)
    if len(result) > LIMIT:
        raise FormatError("Rebuilt GSL archive exceeds 256 MiB")
    return result


def verify(raw, result, changes):
    """Every member of the rebuilt archive: the change for its name, else its stock bytes; names and order kept."""
    old, new = layout(raw), layout(result)
    if [m["name"] for m in old] != [m["name"] for m in new]:
        raise FormatError("Rebuilt GSL changed its member table")
    changed = {old[o]["name"]: data for o, data in changes.items()}
    for a, b in zip(old, new):
        expected = changed.get(a["name"], raw[a["offset"]:a["offset"] + a["size"]])
        if result[b["offset"]:b["offset"] + b["size"]] != expected:
            raise FormatError(f"Rebuilt GSL member {a['name']} does not match")
