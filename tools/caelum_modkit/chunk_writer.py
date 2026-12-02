"""Writes a part's Ninja chunk model again from a triangle list, so geometry can be added and removed.

The layout follows what the ported drawer reads (ninja_reader, from port_CHNK_MemoryAssert, port_Nj_EnvMapVertices,
port_Nj_EnvMapXformWeighted and port_Nj_EnvMapPolygons):

- Every vertex gets one buffer slot. For each bone it is weighted to, it is a 0x2C entry (position and normal in that
  bone's local space, s16 weight / 256, u16 slot) in that bone's vertex list; the first bone in draw order SETS the slot
  (flags 0x80: no accumulate bit), later bones ADD to it (flags 0x81). With weights that sum to 256/256 the slot ends
  at exactly the vertex's position. 0x80 and 0x81 are both used by stock models.
- All triangles are drawn by one polygon list, on the last node (in draw order) whose model writes vertices: by then
  every slot is complete. Triangles are grouped by the state they are drawn with (raw texture command, material
  chunks, strip command and flags, taken from stock triangles: ChunkState.drawn_state); each group emits its full
  state then a strip chunk with one 3-vertex strip per triangle (GX strip order = the triangle's own order).
- The node tree and every node record stay where they are (offsets keep, so motions and attachments still match);
  node models are repointed, new lists and models appended. The POF0 that follows the NJCM is written again from the
  live pointer words (node +4 / +0x2C / +0x30, model +0 / +4), using Nj_ParseChunk's encoding.

Limits: buffer slots below 8192 (the drawer's buffer is the 0x80000-byte block set at 0x8000ECC4: 16384 32-byte
slots; half of that kept as margin. Creature figures also copy every strip vertex into a shared overlay buffer at its
slot, TCFigureCreatureBase_SharedBuffers 80210FF4: the game makes it 0x11200 bytes, 2192 slots, and Caelum grows it
to 8192 slots before a figure skin is worn); strips per chunk below 0x3FFF; UVs within the s16 range of their strip
type.
"""
import math
import struct

from .formats import FormatError

MAX_SLOTS = 8192
SET_FLAGS, ADD_FLAGS, END_FLAGS = 0x80, 0x81, 0x82   # weight status start / middle / end, as stock bodies
STRIPS_PER_CHUNK = 4000


# ---- POF0 (Nj_ParseChunk: top 2 bits 01 = 6-bit, 10 = 14-bit, 11 = 30-bit step in words; 00 = nothing) ----

def pof0_decode(data):
    out, word, i = [], 0, 0
    while i < len(data):
        b = data[i]
        kind = b & 0xC0
        if kind == 0:
            i += 1
            continue
        if kind == 0x40:
            step, i = b & 0x3F, i + 1
        elif kind == 0x80:
            step, i = ((b & 0x3F) << 8) | data[i + 1], i + 2
        else:
            step, i = ((b & 0x3F) << 24) | (data[i + 1] << 16) | (data[i + 2] << 8) | data[i + 3], i + 4
        word += step << 2
        out.append(word)
    return out


def pof0_encode(offsets):
    out, last = bytearray(), 0
    for offset in sorted(offsets):
        step = (offset - last) >> 2
        if offset & 3 or step <= 0 and out:
            raise FormatError("Pointer offsets must be word aligned and distinct")
        if step < 0x40:
            out.append(0x40 | step)
        elif step < 0x4000:
            out += bytes((0x80 | step >> 8, step & 0xFF))
        else:
            out += bytes((0xC0 | (step >> 24) & 0x3F, (step >> 16) & 0xFF, (step >> 8) & 0xFF, step & 0xFF))
        last = offset
    while len(out) % 4:
        out.append(0)
    return bytes(out)


def chunks(data):
    """[(tag, offset of payload, size)] of a Ninja file (tag, little-endian size, payload) and the trailing bytes."""
    out, p = [], 0
    while p + 8 <= len(data):
        tag = data[p:p + 4]
        if not tag.isalnum():
            break
        size = struct.unpack_from("<I", data, p + 4)[0]
        if p + 8 + size > len(data):
            raise FormatError("Truncated chunk " + tag.decode("latin-1"))
        out.append((tag, p + 8, size))
        p += 8 + size
    return out, data[p:]


def stripify(triangles, key):
    """Triangle strips for triangles of one draw state: each triangle a list of 3 corners in its own winding; key(corner)
    is what two strip corners must share to be the same (slot and stored UV). GX strips (ninja_reader.emit): triangle k
    of a strip is (s[k], s[k+1], s[k+2]) when k is even, (s[k+1], s[k], s[k+2]) when odd. Greedy: from each unused
    triangle (its best rotation), extend while a triangle holds the directed edge the next position needs."""
    by_edge = {}
    for t, tri in enumerate(triangles):
        k = [key(c) for c in tri]
        for i in range(3):
            by_edge.setdefault((k[i], k[(i + 1) % 3]), []).append((t, i))
    used = [False] * len(triangles)
    def grow(strip, keys, taken):
        while True:
            k = len(strip) - 2
            edge = (keys[-2], keys[-1]) if k % 2 == 0 else (keys[-1], keys[-2])
            found = next(((t, i) for t, i in by_edge.get(edge, ()) if not used[t]), None)
            if found is None:
                return
            t, i = found;used[t] = True;taken.append(t)
            third = triangles[t][(i + 2) % 3]
            strip.append(third);keys.append(key(third))
    strips = []
    for t in range(len(triangles)):
        if used[t]:
            continue
        best = None
        for r in range(3):
            tri = triangles[t][r:] + triangles[t][:r]
            strip, keys, taken = list(tri), [key(c) for c in tri], [t]
            used[t] = True
            grow(strip, keys, taken)
            if best is None or len(strip) > len(best[0]):
                best = (strip, list(taken))
            for i in taken:   # undo this trial
                used[i] = False
        for i in best[1]:
            used[i] = True
        strips.append(best[0])
    return strips


def compact(payload, nodes):
    """(payload, nodes) laid out again with only what is live: the node records (traversal order, root first), the
    model records, and the vertex / polygon lists they point at. rewrite_payload appends its new lists after the stock
    payload, whose old lists are then dead bytes; stock player bodies are loaded only up to about their own size
    (a rebuilt plAbdy00.nj of 46 KB, and the stock one padded to 32 KB, were not drawn in game), so shape rebuilds
    use this. Every list rewrite_payload writes is repointed, so no stock list survives."""
    payload = bytes(payload)
    lists = set()
    for node in nodes:
        if node["model_offset"]:
            for field in (0, 4):
                at = struct.unpack_from(">I", payload, node["model_offset"] + field)[0]
                if at:lists.add(at)
    starts = sorted({n["offset"] for n in nodes} | {n["model_offset"] for n in nodes if n["model_offset"]} | lists | {len(payload)})
    def end_of(at):
        return next(x for x in starts if x > at)
    out, where = bytearray(), {}
    def put(at, size):
        while len(out) % 4:out.append(0)
        where[at] = len(out);out.extend(payload[at:at + size])
    for node in nodes:
        put(node["offset"], 0x34)
    for node in nodes:
        if node["model_offset"]:put(node["model_offset"], 0x18)
    for at in sorted(lists):
        put(at, end_of(at) - at)
    while len(out) % 4:out.append(0)
    def fix(at):
        value = struct.unpack_from(">I", out, at)[0]
        if value:
            if value not in where:raise FormatError("Compaction met a pointer to data it did not move")
            struct.pack_into(">I", out, at, where[value])
    moved = []
    for node in nodes:
        at = where[node["offset"]]
        for field in (4, 0x2C, 0x30):fix(at + field)
        node = dict(node, offset=at, model_offset=where.get(node["model_offset"], 0) if node["model_offset"] else 0)
        if node["model_offset"]:
            for field in (0, 4):fix(node["model_offset"] + field)
        moved.append(node)
    if where.get(0) != 0:raise FormatError("The root node must come first")
    return bytes(out), moved


def live_pointers(payload, nodes):
    """Pointer words of the object tree and its chunk models (offsets into the NJCM payload)."""
    out = set()
    for node in nodes:
        at = node["offset"]
        for field in (4, 0x2C, 0x30):
            if struct.unpack_from(">I", payload, at + field)[0]:
                out.add(at + field)
        model = node["model_offset"]
        if model:
            for field in (0, 4):
                if struct.unpack_from(">I", payload, model + field)[0]:
                    out.add(model + field)
    return out


# ---- geometry ----

def invert(m):
    """Inverse of a row-vector affine 4x4 (rows 0-2 the 3x3, row 3 the translation)."""
    a = [row[:3] for row in m[:3]]
    det = (a[0][0] * (a[1][1] * a[2][2] - a[1][2] * a[2][1]) - a[0][1] * (a[1][0] * a[2][2] - a[1][2] * a[2][0])
           + a[0][2] * (a[1][0] * a[2][1] - a[1][1] * a[2][0]))
    if abs(det) < 1e-20:
        raise FormatError("Singular bone matrix")
    inv = [[(a[(j + 1) % 3][(i + 1) % 3] * a[(j + 2) % 3][(i + 2) % 3] - a[(j + 1) % 3][(i + 2) % 3] * a[(j + 2) % 3][(i + 1) % 3]) / det
            for j in range(3)] for i in range(3)]
    t = m[3][:3]
    it = [-sum(t[k] * inv[k][j] for k in range(3)) for j in range(3)]
    return inv, it


def local_point(inv, p):
    m, t = inv
    return tuple(sum(p[k] * m[k][j] for k in range(3)) + t[j] for j in range(3))


def local_vector(inv, v):
    m, _ = inv
    return tuple(sum(v[k] * m[k][j] for k in range(3)) for j in range(3))


def quantize_weights(influences):
    """[(node, s16 weight)] summing to exactly 256, largest remainders first; zero weights dropped."""
    total = sum(w for _, w in influences)
    if total <= 0:
        raise FormatError("A vertex has no weight")
    raw = [(n, w * 256.0 / total) for n, w in influences if w > 0]
    out = [[n, int(math.floor(w))] for n, w in raw]
    left = 256 - sum(w for _, w in out)
    for i in sorted(range(len(raw)), key=lambda i: raw[i][1] - out[i][1], reverse=True)[:left]:
        out[i][1] += 1
    return [(n, w) for n, w in out if w > 0]


def rewrite(file_bytes, nodes, drawn, triangles, default_state, compact_layout=False):
    """A Ninja file (.nj, or a BML member) with its NJCM model rebuilt from `triangles` (rewrite_payload) and the POF0
    after it written again from the live pointer words."""
    table, tail = chunks(file_bytes)
    where = [i for i, (tag, _, _) in enumerate(table) if tag == b"NJCM"]
    if len(where) != 1:
        raise FormatError("Expected one NJCM chunk")
    k = where[0]
    _, start, size = table[k]
    if not (k + 1 < len(table) and table[k + 1][0] == b"POF0"):
        raise FormatError("The NJCM chunk has no POF0 after it")
    payload, nodes = rewrite_payload(file_bytes[start:start + size], nodes, drawn, triangles, default_state)
    if compact_layout:
        payload, nodes = compact(payload, nodes)
    pof = pof0_encode(live_pointers(payload, nodes))
    out = bytearray()
    for i, (tag, s, z) in enumerate(table):
        if i == k:
            out += b"NJCM" + struct.pack("<I", len(payload)) + payload
        elif i == k + 1:
            out += b"POF0" + struct.pack("<I", len(pof)) + pof
        else:
            out += file_bytes[s - 8:s + z]
    return bytes(out) + tail


# ---- model RELs (npc_*_data.rel) ----
#
# PSO3_RelFile_ApplyRelocations (0x8004D334, port_RelFile_ApplyRelocations, rules.c): the last 0x20 bytes are a trailer,
# +0 the offset of the relocation list, +4 its count, +0x10 the root; each list entry is a u16 step in words, and the
# word reached gets the load address added. FileEntry_Create (0x8004D21C, port_rel_8004D21C in sys/zz_modkit_loaders.c) sizes the buffer from the file,
# so the file may grow. Stock layout: data, the list (u16s), zero padding to 0x20, the trailer.

def rel_parts(data):
    """(data end = list start, [pointer offsets], trailer words) of a model REL."""
    if len(data) < 0x40 or len(data) % 0x20:
        raise FormatError("Not a model REL")
    trailer = list(struct.unpack_from(">8I", data, len(data) - 0x20))
    at, count = trailer[0], trailer[1]
    if not 0 < at <= len(data) - 0x20 - count * 2:
        raise FormatError("REL relocation list outside the file")
    words, target = [], 0
    for i in range(count):
        target += struct.unpack_from(">H", data, at + i * 2)[0] * 4
        words.append(target)
    return at, words, trailer


def rel_pack(body, pointers, trailer):
    """A REL from its data, pointer offsets and trailer (+0 / +4 set here), laid out as stock files are."""
    out = bytearray(body)
    while len(out) % 4:
        out.append(0)
    at, last, steps = len(out), 0, []
    for offset in sorted(pointers):
        step = (offset - last) >> 2
        if offset & 3 or offset >= at or (steps and step == 0):
            raise FormatError("REL pointer offsets must be distinct, word aligned and inside the data")
        if step > 0xFFFF:
            raise FormatError("Two REL pointers are too far apart for the relocation list")
        steps.append(step)
        last = offset
    for step in steps:
        out += struct.pack(">H", step)
    while len(out) % 0x20:
        out.append(0)
    trailer = list(trailer)
    trailer[0], trailer[1] = at, len(steps)
    return bytes(out) + struct.pack(">8I", *trailer)


def rewrite_rel(data, nodes, drawn, triangles, default_state):
    """A model REL with its chunk model rebuilt (rewrite_payload). The relocation list keeps every stock pointer that
    is not part of the model's node/model records (root list and the rest), drops the model pointers that are gone and
    adds the new ones."""
    at, words, trailer = rel_parts(data)
    stock_model = live_pointers(data, nodes)
    payload, new_nodes = rewrite_payload(data[:at], nodes, drawn, triangles, default_state)
    pointers = (set(words) - stock_model) | live_pointers(payload, new_nodes)
    return rel_pack(payload, pointers, trailer)


def rewrite_payload(source, nodes, drawn, triangles, default_state):
    """(payload, nodes) with the chunk model rebuilt from `triangles`. Pointers in the payload are payload offsets.

    nodes: the part's native nodes in draw order (character_assembly.rest_nodes: index, offset, flags, model_offset,
    world_matrix); drawn: per node, whether the drawer runs that node's model (same rule as character_gltf.collect).
    triangles: [(state, [corner] * 3)], corner = (position, normal or None, uv or None, [(node index, weight)]), in the
    game's drawn space. state: (texture command bytes, ((material type, bytes), ...), (strip command, flags)) or None
    for default_state. A triangle may carry a third element, the node whose polygon list should draw it (the node that
    drew it in the stock model): it is drawn there when every vertex is complete by that node's turn (all its bones
    come at or before it in draw order), else by the last node. Game code can address a node's own list (the
    Scientist's scrolling crest, TObjNpcHeroScientist_Render 802E0A9C), so stock triangles stay on their node."""
    payload = bytearray(source)
    by_index = {n["index"]: n for n in nodes}

    # Buffer slots: one per distinct (position, normal, influences); UVs live on the strip corners.
    slots, slot_of = [], {}
    tris = []
    for item in triangles:
        state, corners = item[0], item[1];preferred = item[2] if len(item) > 2 else None
        state = state or default_state
        if state is None:
            raise FormatError("No stock draw state for a triangle")
        out = []
        for corner in corners:
            position, normal, uv, influences = corner[:4]
            identity = corner[4] if len(corner) > 4 else None
            weights = tuple(sorted(quantize_weights(influences)))
            for n, _ in weights:
                if n not in by_index or not drawn[n]:
                    raise FormatError(f"A vertex is weighted to node {n}, which the game does not draw for this part")
            # A corner may carry an explicit vertex identity (proportion shapes: one layout for every shape file, whose
            # positions differ); else vertices merge by position, normal and weights.
            key = (("id", identity, weights) if identity is not None else
                   (tuple(round(c, 6) for c in position), tuple(round(c, 5) for c in normal) if normal else None, weights))
            if key not in slot_of:
                slot_of[key] = len(slots)
                slots.append((position, normal or (0.0, 1.0, 0.0), weights))
            out.append((slot_of[key], uv))
        tris.append((state, out, preferred))
    if len(slots) >= MAX_SLOTS:
        raise FormatError(f"{len(slots)} distinct vertices; the game's vertex buffer allows {MAX_SLOTS - 1} here")

    order = [n["index"] for n in nodes]
    position_in_order = {n: i for i, n in enumerate(order)}
    inverse = {n["index"]: invert(n["world_matrix"]) for n in nodes}
    # Slot numbers as stock bodies lay them out: each node's single-bone vertices in one contiguous run (written by
    # a plain 0x29 chunk {count, first slot}), node by node in draw order, then the vertices shared between bones
    # (0x2C entries carrying their own slot). Player bodies (plXbdy00.nj) are drawn from this layout.
    single = sorted((i for i, s in enumerate(slots) if len(s[2]) == 1), key=lambda i: (position_in_order[slots[i][2][0][0]], i))
    shared = [i for i, s in enumerate(slots) if len(s[2]) != 1]
    renumber = {old: new for new, old in enumerate(single + shared)}
    slots = [slots[old] for old in single + shared]
    tris = [(state, [(renumber[slot], uv) for slot, uv in corners], preferred) for state, corners, preferred in tris]
    per_node = {}   # node -> {"plain": [...], "set": [...], "add": [...], "end": [...]} of (slot, local position, local normal, weight)
    for slot, (position, normal, weights) in enumerate(slots):
        if len(weights) == 1:
            n = weights[0][0]
            per_node.setdefault(n, {"plain": [], "set": [], "add": [], "end": []})["plain"].append(
                (slot, local_point(inverse[n], position), local_vector(inverse[n], normal), weights[0][1]))
            continue
        first = min((n for n, _ in weights), key=position_in_order.get)
        last = max((n for n, _ in weights), key=position_in_order.get)
        for n, w in weights:
            inv = inverse[n]
            entry = (slot, local_point(inv, position), local_vector(inv, normal), w)
            # The first bone in draw order starts the slot, the last ends it (0x82), any between add (0x81): the
            # weight status stock player bodies use (plXbdy00.nj), which their drawer may rely on.
            kind = "set" if n == first else "end" if n == last else "add"
            per_node.setdefault(n, {"plain": [], "set": [], "add": [], "end": []})[kind].append(entry)
    if not per_node:
        raise FormatError("The edited part has no triangles left")
    draw_node = max(per_node, key=position_in_order.get)
    # Which polygon list draws each triangle: its preferred node when the triangle's slots are complete by then.
    lists = {}
    for state, corners, preferred in tris:
        node = draw_node
        candidates = preferred if isinstance(preferred, (list, tuple)) else ([] if preferred is None else [preferred])
        last = max(position_in_order[n] for slot, _ in corners for n, _ in slots[slot][2])
        for candidate in sorted((c for c in candidates if c in position_in_order and drawn.get(c)), key=position_in_order.get):
            if last <= position_in_order[candidate]:
                node = candidate   # the earliest stock node whose turn comes after every bone of the triangle
                break
        lists.setdefault(node, []).append((state, corners))

    def align4():
        while len(payload) % 4:
            payload.append(0)

    def vertex_list(lists):
        align4()
        at = len(payload)
        plain = sorted(lists.get("plain", []))
        runs = []
        for entry in plain:   # contiguous slot runs (one per node by construction)
            if runs and entry[0] == runs[-1][-1][0] + 1 and len(runs[-1]) < 0x2000:
                runs[-1].append(entry)
            else:
                runs.append([entry])
        for run in runs:
            payload.extend(struct.pack(">II", 0x29 | 0x80 << 8 | (len(run) * 6 + 1) << 16, len(run) << 16 | run[0][0]))
            for _, p, nrm, _ in run:
                payload.extend(struct.pack(">6f", *p, *nrm))
        for flags, entries in ((SET_FLAGS, lists["set"]), (ADD_FLAGS, lists["add"]), (END_FLAGS, lists.get("end", []))):
            for i in range(0, len(entries), 0x2000):
                part = entries[i:i + 0x2000]
                payload.extend(struct.pack(">II", 0x2C | flags << 8 | (len(part) * 7 + 1) << 16, len(part) << 16))
                for slot, p, nrm, w in part:
                    payload.extend(struct.pack(">6fhH", *p, *nrm, w, slot))
        payload.extend(struct.pack(">I", 0xFF))
        return at

    def polygon_list(node_tris):
        align4()
        at = len(payload)
        # Consecutive triangles of one state form a run; runs keep the order given (stock draw order), so layers
        # drawn over each other on the same plane stay in front.
        runs = []
        for state, corners in node_tris:
            if runs and runs[-1][0] == state:
                runs[-1][1].append(corners)
            else:
                runs.append((state, [corners]))
        for state, group in runs:
            tex, mats, strip = state
            for _, raw in mats:
                payload.extend(raw)
            if tex:
                payload.extend(tex)
            cmd, extra = strip
            kind = cmd & 0xFF
            if kind not in (0x40, 0x41, 0x42) or extra:
                raise FormatError(f"Strip type {kind:#x} with extra data cannot be written")
            scale = {0x41: 256, 0x42: 4096}.get(kind)
            # Triangles sharing an edge (same slots, same stored UVs) are joined into strips, as stock models are.
            quant = (lambda c: (c[0], tuple(int(round(x * scale)) for x in c[1]) if c[1] is not None else None)) if scale else (lambda c: (c[0], None))
            group = stripify([list(t) for t in group], quant)
            for i in range(0, len(group), STRIPS_PER_CHUNK):
                part = group[i:i + STRIPS_PER_CHUNK]
                body = bytearray()
                for corners in part:
                    body += struct.pack(">h", len(corners))
                    for slot, uv in corners:
                        body += struct.pack(">h", slot)
                        if scale:
                            if uv is None:
                                raise FormatError("A textured strip corner has no UV")
                            q = [int(round(c * scale)) for c in uv]
                            if any(not -32768 <= c <= 32767 for c in q):
                                raise FormatError("A UV is outside the range this strip type stores")
                            body += struct.pack(">hh", *q)
                words = 1 + len(body) // 2
                payload.extend(struct.pack(">hHh", cmd if cmd < 0x8000 else cmd - 0x10000, words, len(part)))
                payload.extend(body)
        payload.extend(struct.pack(">h", 0xFF))
        return at

    def model_for(node):
        """The node's model record (0x18 bytes: vertices, polygons, centre, radius), appended when it has none."""
        if node["model_offset"]:
            return node["model_offset"]
        align4()
        at = len(payload)
        payload.extend(bytes(0x18))
        struct.pack_into(">I", payload, node["offset"] + 4, at)
        node["model_offset"] = at
        return at

    # Models that had a polygon list keep a valid one (an empty list: just the end chunk). Game code walks some of
    # them directly without a null check: TObjNpcHeroScientist_Render (802E0A9C) scrolls texture 1's UVs through one
    # node's list with 801498B0, and crashed on the null pointer an earlier version left (game run 2026-11-07).
    stock_lists = {node["index"]: struct.unpack_from(">I", payload, node["model_offset"] + 4)[0]
                   for node in nodes if node["model_offset"]}
    stock_spheres = {}
    for node in nodes:
        if node["model_offset"]:
            values = struct.unpack_from(">4f", payload, node["model_offset"] + 8)
            if all(math.isfinite(v) for v in values):
                stock_spheres[node["index"]] = (list(values[:3]), values[3])
    empty = []

    def empty_list():
        if not empty:
            align4()
            empty.append(len(payload))
            payload.extend(struct.pack(">hh", 0xFF, 0))
        return empty[0]

    for node in nodes:
        n = node["index"]
        if n not in per_node and n not in lists:
            if node["model_offset"]:
                struct.pack_into(">II", payload, node["model_offset"], 0, empty_list() if stock_lists.get(n) else 0)
            continue
        model = model_for(node)
        vl = vertex_list(per_node[n]) if n in per_node else 0
        pl = polygon_list(lists[n]) if n in lists else (empty_list() if stock_lists.get(n) else 0)
        struct.pack_into(">II", payload, model, vl, pl)
        # Bounding sphere in the node's space: the slots it writes and the slots its polygon list draws.
        written = per_node.get(n, {})
        used = {e[0] for kind in ("plain", "set", "add", "end") for e in written.get(kind, [])}
        used |= {slot for _, corners in lists.get(n, []) for slot, _ in corners}
        points = [local_point(inverse[n], slots[s][0]) for s in sorted(used)]
        if n in stock_spheres and stock_spheres[n][1] == 0:
            # A zero radius stays zero (stock player bodies, plXbdy00.nj: no sphere on most node models; their
            # drawer did not show a body whose nodes were given computed spheres).
            struct.pack_into(">4f", payload, model + 8, *stock_spheres[n][0], 0.0)
            continue
        if n in stock_spheres:
            # Keep the stock centre (translucent parts may be sorted by it) and grow the radius only when needed.
            centre, stock_radius = stock_spheres[n]
            radius = max(stock_radius, max(math.dist(centre, p) for p in points) * 1.01)
        else:
            centre = [sum(p[i] for p in points) / len(points) for i in range(3)]
            radius = max(math.dist(centre, p) for p in points) * 1.01
        struct.pack_into(">4f", payload, model + 8, *centre, radius)
    align4()
    return bytes(payload), nodes
