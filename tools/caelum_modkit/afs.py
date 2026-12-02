"""Bounded AFS writer. No-edit output is the complete original byte stream.

Sector-aligned archives with ordered, disjoint payloads and an optional trailing
48-byte filename table are supported. Unknown metadata permits in-place edits
only. Appending is a container operation, not a playable catalog expansion.
"""
from dataclasses import dataclass
import struct

from .formats import FormatError, LIMIT, MEMBERS, ascii_fold

SECTOR = 0x800


def align(value):
    return (value + SECTOR - 1) & -SECTOR


@dataclass
class Layout:
    entries: list
    header_end: int
    first: int
    metadata_offset: int
    metadata_size: int
    standard_sizes: bool
    header_words: bool = False


def layout(data):
    if len(data) > LIMIT or len(data) < 8 or data[:4] != b"AFS\0":
        raise FormatError("Invalid/oversized AFS archive")
    count = struct.unpack_from("<I", data, 4)[0]
    table_end = 8 + count * 8
    if not 0 < count <= MEMBERS or table_end > len(data):
        raise FormatError("Invalid AFS member count/table")
    entries = [struct.unpack_from("<II", data, 8 + i * 8) for i in range(count)]
    first = min((o for o, s in entries if s), default=len(data))
    header_end = table_end + 8 if first >= table_end + 8 else table_end
    no, ns = struct.unpack_from("<II", data, table_end) if header_end > table_end else (0, 0)
    if (no or ns) and (not no or ns < count * 48 or no < first or no + ns > len(data)):
        raise FormatError("Unsupported AFS filename-table pointer")
    previous = header_end
    for offset, size in entries:
        if offset > len(data) or size > len(data) - offset:
            raise FormatError("AFS member outside archive")
        if not size:
            continue
        if offset % SECTOR or offset < previous:
            raise FormatError("AFS writer requires ordered, sector-aligned, disjoint payloads")
        previous = offset + size
    if no and (no < previous or no % SECTOR):
        raise FormatError("AFS writer requires a disjoint trailing filename table")
    standard = bool(no) and all(struct.unpack_from("<I", data, no + i * 48 + 44)[0] == s
                               for i, (_, s) in enumerate(entries))
    # sound.bin's +44 fields repeat the archive header's words in order (count, offset 0, size 0, ...).
    header_words = bool(no) and not standard and all(data[no+i*48+44:no+i*48+48] == data[4+i*4:8+i*4]
                                                     for i in range(count))
    return Layout(entries, header_end, first, no, ns, standard, header_words)


def rebuild(data, replacements, additions=()):
    """Replace by ordinal, optionally append (name-or-None, bytes) members.

    Old payloads, opaque gap bytes, filename/timestamp bytes and trailers survive.
    Zero alignment padding is resized to keep CRI's cumulative-sector layout.
    Only offsets, sizes, the count, and verified filename size fields change.
    Unknown metadata blocks any size/layout change. Limits apply before growth.
    """
    spec = layout(data)
    count = len(spec.entries)
    changes = dict(replacements)
    extra = list(additions)
    if count + len(extra) > MEMBERS:
        raise FormatError("AFS member count exceeds limit")
    for index, value in changes.items():
        if type(index) is not int or not 0 <= index < count or not isinstance(value, bytes):
            raise FormatError("Invalid AFS replacement ordinal/payload")
        if len(value) > LIMIT:
            raise FormatError("AFS replacement exceeds limit")
    changes = {i: value for i, value in changes.items()
               if value != data[spec.entries[i][0]:sum(spec.entries[i])]}
    if not changes and not extra:
        return data
    no, ns = spec.metadata_offset, spec.metadata_size
    if no and spec.header_words and extra:
        raise FormatError("Appending to this AFS variant is not supported")
    if no and not spec.standard_sizes and not spec.header_words:
        if extra or any(len(value) != spec.entries[i][1] for i, value in changes.items()):
            raise FormatError("Unknown AFS metadata allows only same-size in-place edits")
        out = bytearray(data)
        for i, value in changes.items():
            start, size = spec.entries[i]
            out[start:start+size] = value
        return bytes(out)
    names = []
    used_names = {ascii_fold(data[no+i*48:no+i*48+32].split(b"\0")[0].decode("latin-1"))
                  for i in range(count)} if no else set()
    for name, value in extra:
        if not isinstance(value, bytes) or len(value) > LIMIT:
            raise FormatError("Invalid appended AFS payload")
        if no:
            if not isinstance(name, str) or not name or any(ord(c) < 32 or c in '/\\' for c in name):
                raise FormatError("Appended named AFS member needs a simple filename")
            try:
                encoded = name.encode("latin-1")
            except UnicodeEncodeError as error:
                raise FormatError("AFS filenames must fit Latin-1") from error
            if len(encoded) > 31:
                raise FormatError("AFS filename exceeds 31 bytes")
            folded = ascii_fold(name)
            if folded in used_names:
                raise FormatError("Duplicate appended AFS filename")
            used_names.add(folded)
            names.append(encoded)
        elif name is not None:
            raise FormatError("Unnamed AFS additions must use name=None")
    new_count = count + len(extra)
    # Retain opaque header padding even when the member table expands.
    out = bytearray(data[:8]) + bytearray(new_count * 8 + 8)
    out += data[spec.header_end:spec.first]
    if len(out) > LIMIT:
        raise FormatError("Rebuilt AFS header exceeds limit")
    new_entries = list(spec.entries)
    def extend(blob):
        if len(out) + len(blob) > LIMIT:
            raise FormatError("Rebuilt AFS exceeds 64 MiB limit")
        out.extend(blob)
    def pad():
        extend(bytes(align(len(out)) - len(out)))
    def gap(blob):
        space = align(len(out)) - len(out)
        if len(blob.rstrip(b"\0")) > space:
            raise FormatError("Opaque AFS gap cannot fit consecutive member sectors")
        extend(blob[:space])
        extend(bytes(max(0, space-len(blob))))
    active = [i for i, (_, size) in enumerate(spec.entries) if size or changes.get(i)]
    old_end = spec.first
    for i in active:
        offset, size = spec.entries[i]
        if size:
            gap(data[old_end:offset])
        else:
            pad()
        payload = changes.get(i, data[offset:offset+size])
        new_entries[i] = (len(out), len(payload))
        extend(payload)
        if size:
            old_end = offset + size
    # Zero-size original members are retained by ordinal, without inventing data.
    for i, value in changes.items():
        if not value:
            new_entries[i] = (new_entries[i][0], 0)
    for _, value in extra:
        pad()
        new_entries.append((len(out), len(value)))
        extend(value)
    if no:
        extend(data[old_end:no])
        pad()
        new_no = len(out)
        metadata = bytearray(data[no:no+count*48])
        if not spec.header_words:
            for i, (_, size) in enumerate(new_entries[:count]):
                struct.pack_into("<I", metadata, i*48+44, size)
        for name, (_, value) in zip(names, extra):
            metadata += name.ljust(32, b"\0") + bytes(12) + struct.pack("<I", len(value))
        metadata += data[no+count*48:no+ns]
        extend(metadata)
        extend(data[no+ns:])
        struct.pack_into("<II", out, 8+new_count*8, new_no, len(metadata))
    else:
        extend(data[old_end:])
    struct.pack_into("<I", out, 4, new_count)
    for i, pair in enumerate(new_entries):
        struct.pack_into("<II", out, 8+i*8, *pair)
    if no and spec.header_words:
        table = struct.unpack_from("<I", out, 8+new_count*8)[0]
        for i in range(count):
            out[table+i*48+44:table+i*48+48] = out[4+i*4:8+i*4]
    result = bytes(out)
    checked = layout(result)
    for i, (offset, size) in enumerate(checked.entries):
        expected = extra[i-count][1] if i >= count else changes.get(i, data[spec.entries[i][0]:sum(spec.entries[i])])
        if result[offset:offset+size] != expected:
            raise FormatError("AFS output member validation failed")
    return result
