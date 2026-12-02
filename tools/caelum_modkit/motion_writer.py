"""Writing player motions back: a chunk REL in the disc's layout, the encrypted chunk, and PlyMotionData.rlc.

REL layout (read by ``PSO3_RelFile_ApplyRelocations`` 0x8004D334 and checked against all 572 chunks): the key lists of
every node in order (position keys {u32 frame, 3 f32}, then compact angle keys {u16 frame, 3 s16}), the node table
(per node n key-list pointers then n counts; an empty list has pointer 0 and is not relocated), the motion header
{u32 table, u32 frames, u16 type, u16 elements}, an entry {u32 0, u32 motion}, the root word (-> the entry), padding
to 32 bytes, the relocation list (u16 word steps from the file start to each pointer: every non-empty key-list
pointer, the motion's table, the entry's motion and the root), padding to 32, and a 32-byte trailer {u32 relocation
list, u32 count, u32 1, u32 0, u32 root, 3 x u32 0}. The chunk is {u32 REL size, u32 key, V2-encrypted PRS}
(``Blob_DecryptDecompress`` 0x8004CDC0) and must decode within 0x4000 bytes; the .rlc keeps at most 600 chunks.
"""
import struct

from .formats import FormatError
from . import motion_catalog as mc


def _pad(out, align):
    out.extend(bytes(-len(out) % align))


def encode_rel(motion):
    """REL bytes of one decoded motion (a .rlc chunk)."""
    return encode_library([motion])


def encode_library(motions, order=None):
    """REL bytes of decoded motions (character_motion.decode form): each motion's block (key lists, node table,
    header) in `order` (default 0..n-1; the disc's town library has 1, 0, 2, 3), then the entry table in index order."""
    out = bytearray();relocs = [];headers = {}
    for index in (order if order is not None else range(len(motions))):
        motion = motions[index]
        kind, elements = motion['type'], motion['elements']
        lists = []
        for row in motion['rows']:
            pointers = []
            if kind & 1:
                if row['pos']:
                    pointers.append((len(out), len(row['pos'])))
                    for frame, (x, y, z) in row['pos']:out += struct.pack('>I3f', frame, x, y, z)
                else:pointers.append((None, 0))
            if kind & 2:
                if row['ang']:
                    pointers.append((len(out), len(row['ang'])))
                    for frame, (x, y, z) in row['ang']:
                        if not 0 <= frame <= 0xFFFF or not all(-0x8000 <= a <= 0x7FFF for a in (x, y, z)):
                            raise FormatError('Compact angle keys hold frames 0-65535 and angles -32768..32767')
                        out += struct.pack('>H3h', frame, x, y, z)
                else:pointers.append((None, 0))
            lists.append(pointers)
        _pad(out, 4)
        table = len(out)
        for pointers in lists:
            for at, n in pointers:
                if at is not None:relocs.append(len(out))
                out += struct.pack('>I', at or 0)
            for at, n in pointers:out += struct.pack('>I', n)
        headers[index] = len(out)
        relocs.append(len(out));out += struct.pack('>IIHH', table, motion['frames'], kind, elements)
    entries = len(out)
    for index in range(len(motions)):
        out += struct.pack('>I', 0);relocs.append(len(out));out += struct.pack('>I', headers[index])
    root = len(out);relocs.append(len(out));out += struct.pack('>I', entries)
    _pad(out, 32)
    reloc_at = len(out);previous = 0
    for at in sorted(relocs):
        step = (at - previous) // 4
        if (at - previous) % 4 or not 0 <= step <= 0xFFFF:raise FormatError('Motion REL pointer out of the relocation range')
        out += struct.pack('>H', step);previous = at
    _pad(out, 32)
    out += struct.pack('>8I', reloc_at, len(relocs), 1, 0, root, 0, 0, 0)
    if len(motions) == 1 and len(out) > mc.SLOT_BYTES:
        raise FormatError(f'The motion needs {len(out):,} bytes; the game decodes a motion into 0x4000 (16,384)')
    return bytes(out)


def encode_chunk(rel, key):
    """{u32 size, u32 key, V2(PRS(rel))}."""
    from prs_encode import compress
    from psocrypt import V2
    return struct.pack('>II', len(rel), key) + V2(key).crypt(compress(rel))


def rebuild_library(data, chunks):
    """PlyMotionData.rlc with chunks {index: raw chunk bytes} replaced; the directory and the data after it rebuilt in
    the stock order (each chunk at the next 32-byte boundary, as on the disc)."""
    directory = mc.directory(data)
    start = 0x20 + len(directory) * 8
    out = bytearray(data[:start]);table = []
    for index, (offset, size) in enumerate(directory):
        raw = chunks.get(index, data[offset:offset + size])
        _pad(out, ALIGN)
        table.append((len(out), len(raw)));out += raw
    for index, (offset, size) in enumerate(table):struct.pack_into('>II', out, 0x20 + index * 8, offset, size)
    _pad(out, ALIGN)   # the file ends on a 32-byte boundary too
    return bytes(out)


ALIGN = 32   # chunks start on 32-byte boundaries on the disc (stock_alignment); an unchanged rebuild equals the file


def stock_alignment(data):
    directory = mc.directory(data)
    for align in (32, 16, 8, 4, 1):
        if all(offset % align == 0 for offset, _ in directory):return align
    return 1


def encode_nmdm(motion):
    """A BML ".njm" motion in the disc's layout: "NMDM" + u32 LE size; header, one row per node, then the key lists
    (node by node, positions then angles, the angles in the motion's own key layout: 'angle_stride'); then "POF0" +
    u32 LE size with the pointer offsets as Ninja POF0 steps
    (0x40 | words for steps under 64 words, 0x80 | 14 bits, 0xC0 | 30 bits), padded to 4 bytes."""
    kind, elements = motion['type'], motion['elements']
    count = elements & 0xFF3F
    body = bytearray(struct.pack('>IIHH', 12, motion['frames'], kind, elements))
    table = len(body);body += bytes(8 * count * len(motion['rows']))
    pointers = [12 - 12]   # the header's table offset (at 0) is a pointer
    for r, row in enumerate(motion['rows']):
        lists = (([row['pos']] if kind & 1 else []) + ([row['ang']] if kind & 2 else []) +
                 ([row.get('quat', [])] if kind & 0x2000 else []) + ([row.get('scl', [])] if kind & 4 else []))
        angle_slot = 1 if kind & 1 else 0
        for k, keys in enumerate(lists):
            at_row = table + r * 8 * count
            if keys:
                struct.pack_into('>I', body, at_row + 4 * k, len(body));pointers.append(at_row + 4 * k)
                struct.pack_into('>I', body, at_row + 4 * count + 4 * k, len(keys))
                for frame, values in keys:
                    if kind & 0x2000 and k == angle_slot:body += struct.pack('>I4f', frame, *values)   # quaternion w, x, y, z
                    elif not (kind & 2 and k == angle_slot):body += struct.pack('>I3f', frame, *values)   # position / scale
                    elif motion.get('angle_stride', 8) == 16:   # the full layout (Nj_InterpAngle3, character_motion)
                        if not 0 <= frame <= 0xFFFFFFFF or not all(-0x80000000 <= a <= 0x7FFFFFFF for a in values):
                            raise FormatError('Angle keys hold 32-bit frames and angles')
                        body += struct.pack('>I3i', frame, *values)
                    else:
                        if not 0 <= frame <= 0xFFFF or not all(-0x8000 <= a <= 0x7FFF for a in values):
                            raise FormatError('Compact angle keys hold frames 0-65535 and angles -32768..32767')
                        body += struct.pack('>H3h', frame, *values)
    _pad(body, 4)
    pof, previous = bytearray(), 0
    for at in sorted(pointers):
        step = (at - previous) // 4;previous = at
        if step < 0x40:pof.append(0x40 | step)
        elif step < 0x4000:pof += struct.pack('>H', 0x8000 | step)
        else:pof += struct.pack('>I', 0xC0000000 | step)
    _pad(pof, 4)
    return b'NMDM' + struct.pack('<I', len(body)) + bytes(body) + b'POF0' + struct.pack('<I', len(pof)) + bytes(pof)
