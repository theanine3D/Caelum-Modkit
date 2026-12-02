"""BML archives as the game reads them, and a writer that replaces members.

Reader: PSO3_TBinModel_LoadByName (0x8001C990, synchronous path, flag 1 - the one every NPC loader passes;
port_bml_8001C990) and PSO3_Bml_LoadExec (0x8001BA20, the asynchronous path; port_bml_8001BA20), both in
caelum/port/sys/zz_modkit_loaders.c, with PSO3_Bml_RegisterModel (0x8001C558) and PSO3_Nj_ParseChunk
(port_Nj_ParseChunk, render/ninja_state.c). The ports are proven against the original code (tools/check_modkit_loaders.py,
recorded A/B in pso_ep3_caelum_modkit_port_scope.md):

- The member counts come from the caller's descriptor (+0xC models, +0xE motions), not the file. The header read is
  (models + motions + 1) * 0x40 bytes rounded up to 0x800-byte sectors, at most 0x4000 sectors.
- Header +8 == 'P': members are PRS-compressed. Header +9 != 0: textures are stored in the archive and every read is
  followed by aligning the stream to 0x20; otherwise reads align to 0x800 and textures load by name.
- Entry i (0x40 bytes at 0x40 + i * 0x40): name[32], +0x20 stored size, +0x28 decoded size, +0x2C texture stored size,
  +0x30 texture decoded size; +0x24 and the rest are not read by this path (kept as they are).
- Files opened by the asynchronous loader (PSO3_Bml_LoadExec, 0x8001BA20, flag 2) are read in whole 0x800-byte
  sectors per member, so they are laid out on sector boundaries whatever +9 says. The writer keeps a file's stock
  alignment: the one (0x20 or 0x800) under which the stock file rebuilds to itself.
- Stream, from the end of the header sectors: per model entry the model (stored size), aligned; then, when the model
  registered a texture list (an NJTL chunk), the texture (+0x2C), aligned. Then each motion entry's data, aligned.
- PRS members decode into the buffer at r13-0x5ED0, 0x80000 bytes (allocated at 0x8000ECA4); stored sizes above
  0x37000 overflow the read buffer ("TBinModel: tmpbuf overflow").
- Bml_RegisterModel walks the decoded member chunk by chunk while the offset is below the member's STORED size; each
  step (Nj_ParseChunk) moves 8 + size + 4, and when the next tag is POF0 another 4 + its size. Only NJTL and NJCM
  (GJTL / GJCM map to them) are kept.

The writer keeps every header byte except the size fields of a replaced member, keeps member order, and lays the
stream out by the rules above. Rebuilding with no changes must give the stock bytes back (checked by every caller
through `rebuild`), which is what confirms these rules on a given file.
"""
import struct

from .formats import FormatError, prs_decode, LIMIT

DECODE_BUFFER = LIMIT  # Modkit authoring budget; Caelum grows the runtime buffer.
READ_BUFFER = LIMIT
MODEL_TAGS = {b"NJTL": b"NJTL", b"GJTL": b"NJTL", b"NJCM": b"NJCM", b"GJCM": b"NJCM"}


def align(value, step):
    return (value + step - 1) // step * step


def header(raw):
    """(count, compressed, read alignment) for the archive variant this writer supports."""
    if len(raw) < 0x40:
        raise FormatError("Truncated BML header")
    count = struct.unpack_from(">I", raw, 4)[0]
    if not 0 < count <= 2000 or 0x40 + count * 0x40 > len(raw):
        raise FormatError("BML count is not big-endian (the little-endian variant has no writer)")
    if raw[8] != 0x50 or raw[9] == 0:
        raise FormatError("Only PRS-compressed BMLs with embedded textures can be rebuilt")
    return count, True, 0x20


def entry(raw, index):
    at = 0x40 + index * 0x40
    stored, decoded, tex_stored, tex_decoded = struct.unpack_from(">I4xIII", raw, at + 0x20)
    return {"name": raw[at:at + 32].split(b"\0")[0].decode("latin-1"), "stored": stored, "decoded": decoded,
            "texture_stored": tex_stored, "texture_decoded": tex_decoded}


def registered_chunks(decoded, stored):
    """The chunks Bml_RegisterModel keeps for one member: (tag, offset) in walk order. Raises if the walk would
    read past the member or stop inside a chunk."""
    pos, found = 0, []
    while pos < stored:
        if pos + 8 > len(decoded):
            raise FormatError("BML member walk runs past the decoded data (stored size too large)")
        tag = decoded[pos:pos + 4]
        size = struct.unpack_from("<I", decoded, pos + 4)[0]
        if tag not in MODEL_TAGS:
            raise FormatError(f"BML member has a chunk the game does not register ({tag!r})")
        found.append((MODEL_TAGS[tag], pos))
        pos += 8 + size
        if pos + 4 > len(decoded):
            raise FormatError("BML member chunk is truncated")
        nxt = decoded[pos:pos + 4]
        pos += 4
        if nxt == b"POF0":
            pos += 4 + struct.unpack_from("<I", decoded, pos)[0]
        elif pos - 4 < len(decoded):
            # Nj_ParseChunk has read 4 bytes into the next chunk's tag: the next step would be misaligned.
            if pos < stored:
                raise FormatError("BML member chunk is not followed by POF0")
    return found


def stock_step(raw):
    """The member alignment the stock file uses (see the module notes)."""
    for step in (0x20, 0x800):
        try:
            members, _ = layout(raw, step=step)
        except FormatError:
            continue
        if all(raw[o:o + 4] != bytes(4) for _, _, o, _ in members) and rebuild(raw, {}, step=step) == raw:
            return step
    raise FormatError("BML layout does not follow the game's read order")


def layout(raw, models=None, step=None):
    """[(index, part, offset, stored)] in stream order. models: the descriptor's model count (the rest are motions);
    by default every entry with a texture or chunk data is taken as a model."""
    count, _, default = header(raw)
    step = step or default
    pos = align((count + 1) * 0x40, 0x800)
    out = []
    for i in range(count):
        e = entry(raw, i)
        out.append((i, "model", pos, e["stored"]))
        pos = align(pos + e["stored"], step)
        is_model = i < models if models is not None else True
        if is_model and e["texture_stored"]:
            out.append((i, "texture", pos, e["texture_stored"]))
            pos = align(pos + e["texture_stored"], step)
    if pos > align(len(raw), step):
        raise FormatError("BML stream runs past the file")
    return out, pos


def member(raw, index, part):
    for i, p, offset, stored in layout(raw, step=stock_step(raw))[0]:
        if (i, p) == (index, part):
            data, _ = prs_decode(raw[offset:offset + stored])
            return data
    raise FormatError("No such BML member")


def rebuild(raw, changes, compress=None, step=None):
    """raw with members replaced. changes: {(index, "model" | "texture"): decoded bytes}. Unchanged members are copied
    byte for byte; changed ones are PRS-compressed and their entry sizes updated."""
    if compress is None:
        from prs_encode import compress
    count = header(raw)[0]
    if step is None:
        step = stock_step(raw)
    members, end = layout(raw, step=step)
    head = bytearray(raw[:align((count + 1) * 0x40, 0x800)])
    if any(raw[len(head):members[0][2]]) if members else False:
        raise FormatError("BML has data between header and stream")
    stream = bytearray()
    base = len(head)
    known = {(i, p) for i, p, _, _ in members}
    for key in changes:
        if key not in known:
            raise FormatError(f"BML has no member {key}")
    for i, part, offset, stored in members:
        blob = raw[offset:offset + stored]
        if (i, part) in changes:
            decoded = bytes(changes[(i, part)])
            if len(decoded) > DECODE_BUFFER:
                raise FormatError("Edited BML member exceeds the 64 MiB import limit")
            blob = compress(decoded)
            if len(blob) > READ_BUFFER:
                raise FormatError("Edited BML member exceeds the 64 MiB import limit")
            if prs_decode(blob)[0] != decoded:
                raise FormatError("PRS round trip failed")
            at = 0x40 + i * 0x40 + (0x20 if part == "model" else 0x2C)
            if part == "model":
                stock = prs_decode(raw[offset:offset + stored])[0]
                if stock[:4] == b"NMDM":
                    # A motion member: BinModel_LoadBinMotion -> Nj_ParseChunk 0x8038CA84 reads one chunk (NMDM) and its
                    # POF0 relocation list (motion_writer.encode_nmdm writes exactly that).
                    size = struct.unpack_from("<I", decoded, 4)[0] if len(decoded) >= 8 else -1
                    if decoded[:4] != b"NMDM" or decoded[8 + size:12 + size] != b"POF0":
                        raise FormatError("Edited BML motion is not one NMDM chunk with its POF0 list")
                # Same chunk types in the same order; offsets may move (a grown texture list shifts the model).
                elif [t for t, _ in registered_chunks(decoded, len(blob))] != [t for t, _ in registered_chunks(stock, stored)]:
                    raise FormatError("Edited BML model would register different chunks than the stock one")
                struct.pack_into(">I", head, at, len(blob))
                struct.pack_into(">I", head, at + 8, len(decoded))
            else:
                struct.pack_into(">II", head, at, len(blob), len(decoded))
        # Keep the stock bytes between members where the member is unchanged and the gap is padding.
        start = base + len(stream)
        if start != align(start, step):
            raise FormatError("BML stream misaligned")
        stream += blob
        pad = align(base + len(stream), step) - (base + len(stream))
        stream += b"\0" * pad
    tail = raw[end:] if end <= len(raw) else b""
    out = bytes(head) + bytes(stream)
    # The stock file may stop short of the last alignment or carry trailing padding: keep its tail length rule.
    if not changes:
        out = out[:len(raw)] if len(out) >= len(raw) else out + tail
    else:
        out += tail
    return out


def verify(raw, out, changes):
    """Re-read `out` the way the game does and compare every member with the stock or the change."""
    step = stock_step(raw)
    old, new = layout(raw, step=step)[0], layout(out, step=step)[0]
    if [(i, p) for i, p, _, _ in old] != [(i, p) for i, p, _, _ in new]:
        raise FormatError("Rebuilt BML lists different members")
    for (i, p, o1, s1), (_, _, o2, s2) in zip(old, new):
        got = prs_decode(out[o2:o2 + s2])[0]
        want = changes.get((i, p))
        if want is None:
            if out[o2:o2 + s2] != raw[o1:o1 + s1]:
                raise FormatError(f"Rebuilt BML changed member {i} {p}")
        elif got != bytes(want):
            raise FormatError(f"Rebuilt BML member {i} {p} does not read back")
    return True


def append_motions(raw, motions, compress=None):
    """raw with motion members added after its last entry: motions [(name, decoded NMDM member bytes)]. Every stock
    member is copied byte for byte; the header grows by one 0x40-byte entry per motion (name, stored and decoded size,
    no texture) and the stream is laid out again by the module's rules (the header sectors may grow, moving the
    stream). Used by custom characters (Project.add_clone) for the template's motions kept in other files: the game
    reads motions after the models, by the descriptor's motion names (Caelum builds it from the entry names)."""
    if compress is None:
        from prs_encode import compress
    if not motions:
        return raw
    count = header(raw)[0]
    step = stock_step(raw)
    members, _ = layout(raw, step=step)
    names = {entry(raw, i)["name"].lower() for i in range(count)}
    new_count = count + len(motions)
    if new_count > 2000:
        raise FormatError("BML would hold more than 2000 members")
    head = bytearray(raw[:0x40 + count * 0x40])
    struct.pack_into(">I", head, 4, new_count)
    blobs = []
    for name, decoded in motions:
        encoded = name.encode("latin-1")
        if not encoded or len(encoded) > 32 or name.lower() in names:   # the name field is 32 bytes (disc names fill it)
            raise FormatError(f"Motion name {name!r} cannot be added to this BML")
        names.add(name.lower())
        size = struct.unpack_from("<I", decoded, 4)[0] if len(decoded) >= 8 else -1
        if decoded[:4] != b"NMDM" or decoded[8 + size:12 + size] != b"POF0":
            raise FormatError(f"{name} is not one NMDM chunk with its POF0 list")
        blob = compress(bytes(decoded))
        if prs_decode(blob)[0] != bytes(decoded):
            raise FormatError("PRS round trip failed")
        row = bytearray(0x40)
        row[:len(encoded)] = encoded
        struct.pack_into(">I4xIII", row, 0x20, len(blob), len(decoded), 0, 0)
        head += row
        blobs.append(blob)
    head += b"\0" * (align((new_count + 1) * 0x40, 0x800) - len(head))
    stream = bytearray()
    base = len(head)
    for _, _, offset, stored in members:
        stream += raw[offset:offset + stored]
        stream += b"\0" * (align(base + len(stream), step) - (base + len(stream)))
    for blob in blobs:
        stream += blob
        stream += b"\0" * (align(base + len(stream), step) - (base + len(stream)))
    out = bytes(head) + bytes(stream)
    # read back as the game does: the old members unchanged, the new ones decoding to their motions
    got, _ = layout(out, step=step)
    if [(i, p, s) for i, p, _, s in got[:len(members)]] != [(i, p, s) for i, p, _, s in members]:
        raise FormatError("Appended BML lists different members")
    for (i, p, o, s), (_, _, o0, s0) in zip(got, members):
        if out[o:o + s] != raw[o0:o0 + s0]:
            raise FormatError(f"Appended BML changed member {i} {p}")
    for (i, p, o, s), (name, decoded) in zip(got[len(members):], motions):
        if entry(out, i)["name"] != name or prs_decode(out[o:o + s])[0] != bytes(decoded):
            raise FormatError(f"Appended motion {name} does not read back")
    return out
