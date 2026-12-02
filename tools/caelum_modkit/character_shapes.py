"""Proportion shape keys: a named character's body and head written back as the game's seven native shapes.

The game never draws a named character's base body/head positions: ``PSO3_ChrCreate_BlendProportionMorph`` 80187B8C
(port: render/z_character_morph.c) overwrites every vertex, node offset and scale of the base parts with
``w1 * A + w2 * B + w3 * C`` over three of the class's seven shapes (``plZsmpnj.afs``: body ordinal
``morph_start + (shape + 1) * stride - 1``, head ``morph_start + shape * stride + head``; character_catalog), the
weights coming from the appearance's proportions (sector, 801884B8 / 8018831C). Shape 0 has the base parts' positions (in its own chunk layout).

character_gltf exports shape 0 as the mesh and shapes 1-6 as morph targets ``Shape 1`` .. ``Shape 6`` (Blender shape
keys), valued with the character's weights. Here the edited file comes back: for every shape s, a vertex's world
position is base + Shape s; it is moved into that shape's own model (node-local, through that shape's own node
matrices, as character_import does for one model), so the game's blend of the edited shapes gives the edited
character. The shapes are shared by every character and player of the class (and head): the plan lists them.

This version keeps the stock vertex layout (same triangles; moved vertices). Added or removed triangles on body / head
are refused with the reason.
"""
import struct

from .formats import FormatError

ROLES = ("body", "head")


def target_names(gltf):
    """Morph target names of the (first) mesh: glTF mesh.extras.targetNames, as Blender writes them."""
    meshes = gltf.get("meshes") or []
    return list(((meshes[0].get("extras") or {}).get("targetNames") or [])) if meshes else []


def has_shape_keys(gltf):
    names = target_names(gltf)
    return any(n.startswith("Shape ") for n in names)


def shape_positions_from_file(gltf, accessor, scale):
    """({slot id: [position per shape 0-6]}, refusals) from the file's base mesh, its Shape 1-6 targets and the
    _CAELUM_SLOT attribute. Copies of one game vertex must agree in every shape."""
    from .character_gltf import SHAPE_KEY
    names = target_names(gltf)
    order = []
    for s in range(1, 7):
        name = SHAPE_KEY.format(s)
        if name not in names:
            return None, [f'the shape key "{name}" is missing (export from Blender with Shape Keys on)']
        order.append(names.index(name))
    out, refusals = {}, []
    tol = 1e-3 * scale
    for mesh in gltf.get("meshes", []):
        for prim in mesh.get("primitives", []):
            attrs = prim.get("attributes", {})
            if "_CAELUM_SLOT" not in attrs:
                return None, ["the file has no _CAELUM_SLOT vertex ids (in Blender's glTF export, tick Include > Attributes)"]
            base = accessor(attrs["POSITION"]);slots = accessor(attrs["_CAELUM_SLOT"])
            targets = prim.get("targets") or []
            if len(targets) < len(names):
                return None, ["a primitive lacks the shape keys"]
            deltas = [accessor(targets[i]["POSITION"]) for i in order]
            for k, (p, slot) in enumerate(zip(base, slots)):
                slot = int(round(slot[0] if isinstance(slot, (tuple, list)) else slot))
                row = [tuple(p)] + [tuple(a + b for a, b in zip(p, d[k])) for d in deltas]
                old = out.setdefault(slot, row)
                if old is not row and max(abs(a - b) for x, y in zip(old, row) for a, b in zip(x, y)) > tol:
                    refusals.append("copies of one game vertex differ in a shape key (keep vertices merged in the editor)")
                    return None, refusals
    return out, refusals


def _member(report, bank_id, ordinal):
    asset = next((a for a in report["assets"] if a.get("parent") == bank_id and a["locator"][-1].get("ordinal") == ordinal), None)
    if asset is None:
        raise FormatError(f"plZsmpnj.afs member {ordinal} is not in the catalog")
    return asset


def _payload_at(data):
    from .character_import import njcm_offset
    return njcm_offset(data) if data[:4] in (b"NJTL", b"NJCM", b"GJTL", b"GJCM", b"POF0") else 0


def _move(data, at, records_by_generation, gen_delta, role):
    """Each moved generation spreads its world offset over its native records (v_j += (d / sum w) * M_j^-1), exactly
    as character_import.geometry_edits; a record drawn by several generations must agree."""
    from .character_import import invert3
    record_delta = {}
    for gen, records in enumerate(records_by_generation):
        d = gen_delta.get(gen)
        if d is None:
            continue
        total = sum(w for _, _, _, w in records) or 1.0
        for offset, kind, m, w in records:
            inv = invert3(m)
            local = tuple(sum(d[k] / total * inv[k][j] for k in range(3)) for j in range(3))
            old = record_delta.setdefault(offset, local)
            if max(abs(a - b) for a, b in zip(old, local)) > 1e-6:
                raise FormatError(f"{role}: one game vertex is drawn in more than one place; moving it would move the others")
    out = bytearray(data)
    for offset, local in record_delta.items():
        values = struct.unpack_from(">3f", out, at + offset)
        struct.pack_into(">3f", out, at + offset, *(a + b for a, b in zip(values, local)))
    return bytes(out)


def plan(report, characters, entry, table, positions, scale):
    """(files, counts) for the edited shapes. positions: {slot: [7 positions]} (shape_positions_from_file); table: the
    stock export's slot table (character_gltf.export with shapes: part, generation, shape-0 position)."""
    from . import character_assembly, character_gltf
    from .catalog import resolve
    tol = 2e-3 * scale
    sources = character_assembly.shape_sources(report, entry)
    morph = entry["morph_sources"]
    bank = next(a for a in report["assets"] if a["depth"] == 0 and a["name"].casefold().rsplit("/", 1)[-1] == morph.get("bank", "plZsmpnj.afs").casefold())
    ordinals = {"body": morph["body_ordinals"], "head": morph["head_ordinals"]}
    stock_assemblies, moved_total, files = [], {}, []
    roles = character_assembly.morphed_roles(entry)   # a story character's head is drawn unmorphed: not a shape edit
    other = sorted({table[s]["part"] for s in positions if s in table} - set(roles))
    for s in range(len(sources)):
        assembly = character_assembly.assemble_shape(report, entry, s, sources=sources)
        stock_assemblies.append(assembly)
        origins = {}
        drawn = [(key[0], [c[5][0] for c in corners], [c[0] for c in corners])
                 for key, corners in character_gltf.collect(assembly, origins)[1]]
        stock = character_gltf.shape_positions(assembly)
        for role in roles:
            gen_delta = {}
            for slot, row in positions.items():
                info = table.get(slot)
                if info is None or info["part"] != role:
                    continue
                want = row[s];have = stock.get((role, info["generation"]))
                if have is None:
                    continue
                d = tuple(a - b for a, b in zip(want, have))
                if max(abs(c) for c in d) > tol:
                    gen_delta[info["generation"]] = d
            if not gen_delta:
                continue
            moved_total[(s, role)] = len(gen_delta)
            asset = _member(report, bank["id"], ordinals[role][s])
            data = character_assembly.current(report, asset["id"])
            # The shape's normals turn with its surface around the moved vertices (the blend mixes them too).
            from .character_import import turn_normals
            data, _ = turn_normals(data, _payload_at(data), [(g, p) for r, g, p in drawn if r == role], origins[role], gen_delta)
            files.append({"part": role, "shape": s, "asset": asset["id"], "asset_name": f"{bank['name']} #{ordinals[role][s]} ({role}, shape {s})",
                          "data": _move(data, _payload_at(data), origins[role], gen_delta, role), "moved": len(gen_delta),
                          "expected": {gen: d for gen, d in gen_delta.items()}})
            # The base part file is left alone: the blend overwrites every base position, and its chunk layout differs
            # from shape 0's (sizes too), so shape 0's offsets do not apply to it (a game run with them crashed).
    users = [r["name"] for r in characters["records"] if r.get("morph_sources", {}).get("body_ordinals") == morph["body_ordinals"]]
    for f in files:
        f["users"] = users;f.setdefault("uvs", 0)
    return files, {"shapes_moved": {f"{role} shape {s}": n for (s, role), n in sorted(moved_total.items())},
                   "shape_users": users, "other_parts_with_slots": other}


def self_check(report, entry, files, positions, table, scale):
    """Read every edited shape back as the game would load it: each vertex must land on base + its Shape key."""
    from . import character_assembly, character_gltf
    tol = 2e-3 * scale
    sources = [list(pair) for pair in character_assembly.shape_sources(report, entry)]
    for f in files:
        sources[f["shape"]][0 if f["part"] == "body" else 1] = f["data"]
    for s in range(len(sources)):
        got = character_gltf.shape_positions(character_assembly.assemble_shape(report, entry, s, sources=[tuple(x) for x in sources]))
        for slot, row in positions.items():
            info = table.get(slot)
            if info is None or info["part"] not in ROLES:
                continue
            have = got.get((info["part"], info["generation"]))
            if have is not None and max(abs(a - b) for a, b in zip(have, row[s])) > tol:
                return [f"self-check: shape {s} vertex {slot} ({info['part']}) reads back at the wrong place"]
    return []


def target_order(gltf):
    """Indices of the morph targets Shape 1..Shape 6 in the file, or None when any is missing."""
    from .character_gltf import SHAPE_KEY
    names = target_names(gltf)
    if not all(SHAPE_KEY.format(s) in names for s in range(1, 7)):
        return None
    return [names.index(SHAPE_KEY.format(s)) for s in range(1, 7)]


def shape_normals(report, entry, role, tris, sources):
    """normal_of(shape, seven positions, file normal) -> the vertex normal written into that shape's file.

    The game's blend (80187F8C) mixes the three sources' normals too and normalizes the result, so every shape needs
    its own normals. The exported normal is the character's (the blend's), not shape 0's. A vertex the edit kept (at a
    stock vertex's shape-0 position, with that vertex's blended normal, and where that vertex is in the shape) takes
    the stock shape's own normal: the shapes list their vertex records in one order (the blend walks them in
    lockstep), so its first record names it in every shape. Any other vertex takes the file's normal turned by how
    the shape turns the surface there: the rotation from its smooth geometric normal in the blend to the one in the
    shape (both from the file's triangles)."""
    import math
    from . import character_assembly, character_gltf
    from .character_import import POSITION_TOLERANCE
    cell = 4 * POSITION_TOLERANCE
    count = len(sources)
    stock = []
    for s in range(count):
        pool, origins = {}, {}
        shaped = character_assembly.assemble_shape(report, entry, s, sources=sources)
        record = {r["vertex_offset"]: i for i, r in enumerate(shaped["parts"][role]["skin_records"])}
        for (r, _), corners in character_gltf.collect(shaped, origins)[1]:
            if r == role:
                for c in corners:
                    if c[1] is not None and c[5][0] is not None:
                        # The vertex's first native record: records are in one order in every shape (lockstep)
                        pool.setdefault(record[origins[role][c[5][0]][0][0]], (c[0], c[1]))
        stock.append(pool)
    weights = [0.0] * count
    for blend in entry["morph_sources"].get("selected", []):
        weights[blend["shape"]] += float(blend["weight"])

    def grid(p):
        return tuple(int(round(x / cell)) for x in p)

    def vkey(shapes):
        return tuple(round(c, 4) for p in shapes for c in p)

    def sub(a, b):
        return (a[0] - b[0], a[1] - b[1], a[2] - b[2])

    def cross(a, b):
        return (a[1] * b[2] - a[2] * b[1], a[2] * b[0] - a[0] * b[2], a[0] * b[1] - a[1] * b[0])

    def dot(a, b):
        return a[0] * b[0] + a[1] * b[1] + a[2] * b[2]

    def unit(v):
        n = math.sqrt(dot(v, v))
        return tuple(c / n for c in v) if n > 1e-12 else None

    def blend(values):
        return tuple(sum(weights[t] * values[t][i] for t in range(count)) for i in range(3))

    at = {}   # shape-0 grid cell -> [(pool key, the stock vertex's blended normal)]
    for k, (p, _) in stock[0].items():
        # (a stock shape whose strips skip the vertex has no drawn normal for it: it counts as shape 0's here)
        mix = unit(blend([pool.get(k, stock[0][k])[1] for pool in stock]))
        if mix:
            at.setdefault(grid(p), []).append((k, mix))
    geo = [{} for _ in range(count + 1)]   # shapes 0-6, then the blend
    for _, corners, per, _ in tris:
        keys = [vkey(shapes) for shapes in per]
        for s in range(count + 1):
            a, b, c = (shapes[s] if s < count else blend(shapes) for shapes in per)
            face = cross(sub(b, a), sub(c, a))   # area-weighted; one winding in every shape
            for key in keys:
                old = geo[s].get(key, (0.0, 0.0, 0.0))
                geo[s][key] = (old[0] + face[0], old[1] + face[1], old[2] + face[2])

    def rotate(n, a, b):
        # Rodrigues: the rotation taking unit a onto unit b, applied to n
        v, c = cross(a, b), dot(a, b)
        if c < -0.999:
            return n
        vn = cross(v, n);k = dot(v, n) / (1.0 + c)
        return tuple(n[i] * c + vn[i] + v[i] * k for i in range(3))

    def normal_of(s, shapes, normal):
        if normal is None:
            return None
        g0 = grid(shapes[0])
        found = [kv for dx in (-1, 0, 1) for dy in (-1, 0, 1) for dz in (-1, 0, 1)
                 for kv in at.get((g0[0] + dx, g0[1] + dy, g0[2] + dz), ())
                 if max(abs(a - b) for a, b in zip(stock[0][kv[0]][0], shapes[0])) <= cell]
        if found:
            k, mix = max(found, key=lambda kv: dot(kv[1], normal))
            if k in stock[s] and dot(mix, normal) > 0.99:
                p, n = stock[s][k]
                if max(abs(a - b) for a, b in zip(p, shapes[s])) <= cell:
                    return n
        key = vkey(shapes)
        g, gs = unit(geo[count].get(key, (0, 0, 0))), unit(geo[s].get(key, (0, 0, 0)))
        if g is None or gs is None:
            return normal
        return unit(rotate(normal, g, gs)) or normal
    return normal_of


def rebuild_role(report, characters, entry, assembly, role, tris):
    """Added / removed triangles on body or head: the base part and the class's seven shape members are written again
    (chunk_writer) with ONE vertex layout. The game's blend (80187F8C) walks the base part's vertex lists and the three
    sources' in lockstep, chunk by chunk and entry by entry, and character_morph refuses differing layouts; a vertex's
    identity is therefore its seven shape positions and weights, the same in every file, while its position in each
    shape file is that shape's (node-local through that shape's own node matrices).
    tris: [(draw state, [(position, normal, uv, influences)] * 3, [7 shape positions per corner], preferred nodes)]."""
    import copy
    from . import character_assembly, character_gltf, chunk_writer
    from .catalog import resolve
    from .character_import import part_file, POSITION_TOLERANCE
    from .chunk_writer import quantize_weights
    tris = [t if len(t) > 3 else tuple(t) + (None,) for t in tris]
    if any(shapes is None or len(shapes) != 7 for _, _, per, _ in tris for shapes in per):
        raise FormatError("some vertices have no shape keys (keep Shape 1..Shape 6 on the whole mesh)")
    def identity(shapes, influences):
        return (tuple(round(c, 4) for p in shapes for c in p), tuple(sorted(quantize_weights(influences))))
    sources = character_assembly.shape_sources(report, entry)
    normal_of = shape_normals(report, entry, role, tris, sources)
    def corners_for(s, corners, per):
        return [(shapes[s], normal_of(s, shapes, normal), uv, inf, identity(shapes, inf))
                for (_, normal, uv, inf), shapes in zip(corners, per)]
    part = assembly["parts"][role]
    base_asset, base_data, _ = part_file(report, assembly, role)
    files = [{"part": role, "shape": "base", "asset": base_asset["id"], "asset_name": base_asset["name"],
              "data": chunk_writer.rewrite(base_data, copy.deepcopy(part["nodes"]), character_gltf.drawn_nodes(part, role),
                                           [(state, corners_for(0, c, per), node) for state, c, per, node in tris], None,
                                           compact_layout=True)}]
    morph = entry["morph_sources"]
    bank = next(a for a in report["assets"] if a["depth"] == 0 and a["name"].casefold().rsplit("/", 1)[-1] == morph.get("bank", "plZsmpnj.afs").casefold())
    ordinals = morph["body_ordinals" if role == "body" else "head_ordinals"]
    for s in range(len(sources)):
        shaped = character_assembly.assemble_shape(report, entry, s, sources=sources)["parts"][role]
        asset = _member(report, bank["id"], ordinals[s])
        data = chunk_writer.rewrite(character_assembly.current(report, asset["id"]), copy.deepcopy(shaped["nodes"]),
                                    character_gltf.drawn_nodes(shaped, role),
                                    [(state, corners_for(s, c, per), node) for state, c, per, node in tris], None,
                                    compact_layout=True)
        files.append({"part": role, "shape": s, "asset": asset["id"], "data": data, "rebuilt": True,
                      "asset_name": f"{bank['name']} #{ordinals[s]} ({role}, shape {s})"})
    # Read every rebuilt shape back as the game loads it: its triangles must be the file's, in that shape.
    rebuilt = [list(pair) for pair in sources]
    for f in files[1:]:
        rebuilt[f["shape"]][0 if role == "body" else 1] = f["data"]
    cell = 4 * POSITION_TOLERANCE
    def grid(p):
        return tuple(int(round(c / cell)) for c in p)
    for s in range(len(sources)):
        got = __import__("collections").Counter()
        shaped = character_assembly.assemble_shape(report, entry, s, sources=[tuple(x) for x in rebuilt])
        for (r, _), corners in character_gltf.collect(shaped)[1]:
            if r == role and len({c[0] for c in corners}) == 3:
                got[tuple(sorted(grid(c[0]) for c in corners))] += 1
        want = __import__("collections").Counter(tuple(sorted(grid(sh[s]) for sh in per)) for _, c, per, _ in tris
                                                  if len({tuple(sh[s]) for sh in per}) == 3)
        missing, extra = list((want - got).elements()), list((got - want).elements())
        for tri in missing[:]:   # a corner that fell on the other side of a grid edge: within one cell
            match = next((e for e in extra if all(abs(a - b) <= 1 for p, q in zip(tri, e) for a, b in zip(p, q))), None)
            if match is not None:
                missing.remove(tri);extra.remove(match)
        if missing:
            raise FormatError(f"self-check: rebuilt shape {s} reads back with {len(missing)} triangle(s) out of place")
    users = [r["name"] for r in characters["records"] if r.get("morph_sources", {}).get("body_ordinals") == morph["body_ordinals"]]
    for f in files:
        f.update(users=users, uvs=0, moved=0, rebuilt=True, triangles=len(tris))
    return files


def morph_check(report, entry, files):
    """Run the game's own blend (character_morph.deform, the native port) on the rebuilt base parts and shapes: it
    refuses base / shape layouts that differ, and must give every vertex the weighted mix of its shapes."""
    from . import character_assembly
    from .character_morph import deform
    edited = {(f["part"], f["shape"]): f["data"] for f in files if f.get("shape") is not None}
    if not any(k[1] == "base" for k in edited):
        return []
    parts, sources = character_assembly.source_parts(report, entry)
    parts = dict(parts, **{role: edited[(role, "base")] for role in ("body", "head") if (role, "base") in edited})
    sources = [dict(src, **{role: edited[(role, src["shape"])] for role in ("body", "head") if (role, src["shape"]) in edited})
               for src in sources]
    try:
        deform(character_assembly.morph_inputs(report, entry, parts), sources, entry["proportions"])
    except FormatError as error:
        return [f"the game's proportion blend refuses the rebuilt shapes: {error}"]
    return []


SLOT_BYTES = 256 * 1024 * 1024 - 128  # Runtime's safe maximum for one complete dynamic player slot.


PART_FILE = r"pl[A-Z](bdy|hed|hai|cap)\d\d\.nj$"   # player-class part files sharing one dynamically reserved slot


def project_part_sizes(report, project):
    """{file name: size} of the class part files (body, head, hair, cap) the open project has edited."""
    import re
    out = {}
    for key, digest in (project.edits.items() if project is not None else ()):
        asset = report["assets"][int(key)]
        name = asset["name"].rsplit("/", 1)[-1]
        if asset["depth"] == 0 and re.match(PART_FILE, name):
            out[name] = (project.root / "objects" / digest).stat().st_size
    return out


def slot_check(report, files, project_sizes=None):
    """Check the worst complete class combination against the dynamic runtime slot budget.
    Native 8018557C loads whole body/head/hair/cap files in 32-byte steps. Caelum
    reserves the active class's complete maximum before loading; it must never move
    live parts during an append. Include earlier project edits as well as this import.
    """
    import re
    up = lambda n: (n + 31) & ~31
    sizes = {a["name"].rsplit("/", 1)[-1]: a["size"] for a in report["assets"]
             if a["depth"] == 0 and re.match(PART_FILE, a["name"].rsplit("/", 1)[-1])}
    out = []
    mine = {report["assets"][f["asset"]]["name"].rsplit("/", 1)[-1]: len(f["data"]) for f in files
            if f.get("shape") in (None, "base") and report["assets"][f["asset"]]["depth"] == 0
            and re.match(PART_FILE, report["assets"][f["asset"]]["name"].rsplit("/", 1)[-1])}
    edited = dict(project_sizes or {}, **mine)
    for cls in sorted({n[2] for n in mine}):   # the classes this import changes
        def worst(kind, table):
            return max((up(s) for n, s in table.items() if n[2] == cls and n[3:6] == kind), default=0)
        stock = sum(worst(k, sizes) for k in ("bdy", "hed", "hai", "cap"))
        now = dict(sizes, **edited)
        new = sum(worst(k, now) for k in ("bdy", "hed", "hai", "cap"))
        budget = max(0, SLOT_BYTES - stock)
        if new - stock > budget:
            out.append(f"Class {cls}: the body, head, hair and cap together need {new:,} bytes; "
                       f"the import limit is {SLOT_BYTES:,}. Use a smaller model.")
    return out
