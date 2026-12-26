"""Constrained import of a character glTF exported by character_gltf (Modkit NPCs tab).

Routing is by the stable identifiers the export wrote into glTF extras, never by names alone:
- the target: the appearance record (disc, table, index) or the field NPC class; it must exist on the open disc;
- every part's source asset and hash must still match the disc (so the file belongs to this disc and these sources);
- each material's texture entry (archive asset + ordinal, or GVM bank + ordinal) names the exact texture to change.

The baseline is a fresh export of the state the file was exported from: stock, or the project's edits to the
character the file records (plan). Supported edits in this version: texture images (same size). Each changed
texture becomes a project edit of that exact source texture, built as a PNG texture-pack replacement; the runtime
replaces it by content hash, so every other character using the same texture changes too, and the plan lists them.

Refused, with the reason: changed geometry (positions, normals, UVs), bones, weights or triangle counts, changed hair
tint, new or removed materials. Geometry write-back needs a per-node native vertex mapping, and body / head are
re-morphed by the game at load (a baked proportion edit written into the base mesh would be morphed again).

Matching is order-independent (materials by name, geometry as a multiset of rounded triangle corners), so a file that
went through Blender and back is recognized.
"""
import hashlib
import io
import json
import math
import struct

from .formats import FormatError

COMPONENT = {5126: ("f", 4), 5125: ("I", 4), 5123: ("H", 2), 5121: ("B", 1), 5122: ("h", 2), 5120: ("b", 1)}
WIDTH = {"SCALAR": 1, "VEC2": 2, "VEC3": 3, "VEC4": 4, "MAT4": 16}


def parse_glb(data, game_units=False, role="model"):
    """(gltf json, accessor reader, image reader) for a .glb. Humanoid bones get their numbered names (bone_names), as
    part role when the file does not say which part they are."""
    if data[:4] != b"glTF" or len(data) < 20:
        raise FormatError("Not a binary glTF (.glb) file")
    length = struct.unpack_from("<I", data, 12)[0]
    gltf = json.loads(data[20:20 + length])
    from . import bone_names
    bone_names.to_numbered(gltf, role)
    rest = 20 + length
    blob = b""
    if rest + 8 <= len(data):
        size, kind = struct.unpack_from("<I4s", data, rest)
        if kind == b"BIN\0":
            blob = data[rest + 8:rest + 8 + size]

    def accessor(index):
        a = gltf["accessors"][index]
        v = gltf["bufferViews"][a["bufferView"]]
        code, size = COMPONENT[a["componentType"]]
        n = WIDTH[a["type"]]
        stride = v.get("byteStride") or size * n
        start = v.get("byteOffset", 0) + a.get("byteOffset", 0)
        values = []
        for i in range(a["count"]):
            row = struct.unpack_from("<" + code * n, blob, start + i * stride)
            if a.get("normalized") and code in "BHbh":
                row = tuple(x / {"B": 255, "H": 65535, "b": 127, "h": 32767}[code] for x in row)
            values.append(row)
        return values

    def picture(texture_index):
        from PIL import Image
        source = gltf["textures"][texture_index]["source"]
        image = gltf["images"][source]
        if "bufferView" not in image:
            raise FormatError("External image files are not supported; export the glTF as a single .glb")
        v = gltf["bufferViews"][image["bufferView"]]
        raw = blob[v.get("byteOffset", 0):v.get("byteOffset", 0) + v["byteLength"]]
        return Image.open(io.BytesIO(raw)).convert("RGBA")
    if game_units:
        # Character-family files (characters, NPCs, creatures, items, props on a skeleton, parts; units.py): exports
        # since 0.7.42 are in metres (10 game units each), older ones in game units; the caller gets game units, as
        # before. Metre files (scene_import.parse) are read as stored and normalized by units.normalize_metres.
        from . import units
        gltf, accessor = units.to_game_units(gltf, accessor, units.character_file_units(gltf, provenance(gltf)))
    return gltf, accessor, picture


def find_target(characters, report, extras):
    """The catalog entry a file was exported from, by its stable ids."""
    appearance = extras.get("appearance") or {}
    if appearance.get("disc") != report["identity"]["disc_id"]:
        raise FormatError("This glTF was exported from another disc ({}); open that disc".format(appearance.get("disc")))
    if "class" in appearance:
        # A class can draw several models (variants, hero / dark side): the model names the entry.
        matches = [("fld", i, n) for i, n in enumerate(characters.get("field_npcs", [])) if n["cls"] == appearance["class"]
                   and appearance.get("model", n["model_name"]) == n["model_name"]
                   and appearance.get("container", n["container"]) == n["container"]]
    else:
        matches = [("npc", i, r) for i, r in enumerate(characters["records"])
                   if (r["table"], r["index"]) == (appearance.get("table"), appearance.get("index"))]
    if len(matches) != 1:
        raise FormatError("The character this glTF names is not on this disc")
    return matches[0]


POSITION_TOLERANCE = 1e-4   # of the model's size: float noise from an editor's bind-pose rebuild stays far below edits
UV_TOLERANCE = 1e-3


def plain_material(gltf, prim):
    """The texture slot's material name of a primitive. A slot drawn in several ways (wrap, blending, lighting) has
    several materials (character_gltf.material_draws), compared as one: older exports have a single one, and the native
    strips keep how they are drawn either way."""
    from .model_export import unsplit_name
    return unsplit_name(gltf["materials"][prim["material"]]["name"]) if "material" in prim else None


def geometry(gltf, accessor, scale):
    """Triangles per material name (plain_material): three (position / scale, uv) corners each."""
    shapes = {}
    for mesh in gltf.get("meshes", []):
        for prim in mesh["primitives"]:
            if prim.get("mode", 4) != 4:
                raise FormatError("Only triangle meshes can be imported")
            name = plain_material(gltf, prim)
            pos = accessor(prim["attributes"]["POSITION"])
            uv = accessor(prim["attributes"]["TEXCOORD_0"]) if "TEXCOORD_0" in prim["attributes"] else None
            idx = [i[0] for i in accessor(prim["indices"])] if "indices" in prim else list(range(len(pos)))
            tris = shapes.setdefault(name, [])
            for k in range(0, len(idx) - 2, 3):
                tris.append(tuple((tuple(c / scale for c in pos[i]), tuple(uv[i]) if uv else None) for i in idx[k:k + 3]))
    return shapes


def same_triangle(a, b, uv_tolerance=UV_TOLERANCE):
    for r in range(3):
        if all(max(abs(x - y) for x, y in zip(a[(r + j) % 3][0], b[j][0])) <= POSITION_TOLERANCE and
               (a[(r + j) % 3][1] is None) == (b[j][1] is None) and
               (a[(r + j) % 3][1] is None or max(abs(x - y) for x, y in zip(a[(r + j) % 3][1], b[j][1])) <= uv_tolerance)
               for j in range(3)):
            return True
    return False


def same_geometry(mine, base, uv_tolerance=UV_TOLERANCE):
    """Every triangle pairs with one of the other side within the tolerances (a grid on the centroids finds them)."""
    if len(mine) != len(base):
        return False
    cell = POSITION_TOLERANCE * 4
    def key(t):
        return tuple(int(sum(c[0][i] for c in t) / 3 // cell) for i in range(3))
    grid = {}
    for i, t in enumerate(base):
        grid.setdefault(key(t), []).append(i)
    used = set()
    for t in mine:
        kx, ky, kz = key(t)
        found = None
        for dx in (-1, 0, 1):
            for dy in (-1, 0, 1):
                for dz in (-1, 0, 1):
                    for i in grid.get((kx + dx, ky + dy, kz + dz), ()):
                        if i not in used and same_triangle(t, base[i], uv_tolerance):
                            found = i
                            break
                    if found is not None:
                        break
                if found is not None:
                    break
            if found is not None:
                break
        if found is None:
            return False
        used.add(found)
    return True


def joint_names(gltf):
    skins = gltf.get("skins") or []
    return sorted(gltf["nodes"][j].get("name", "") for j in skins[0]["joints"]) if skins else []


def model_scale(gltf, accessor):
    size = 0.0
    for mesh in gltf.get("meshes", []):
        for prim in mesh["primitives"]:
            a = gltf["accessors"][prim["attributes"]["POSITION"]]
            if "max" in a and "min" in a:
                size = max(size, max(abs(v) for v in a["max"] + a["min"]))
            else:
                size = max(size, max(abs(c) for p in accessor(prim["attributes"]["POSITION"]) for c in p))
    return size or 1.0


def texture_asset(report, resource):
    """The catalog texture asset for a material's texture entry: an AFS member or a GVM bank member, by ordinal."""
    bank, ordinal = resource["bank_asset"], resource["ordinal"]
    matches = [a for a in report["assets"] if a["parent"] == bank and a["kind"] == "GX texture/palette"
               and a["locator"][-1].get("ordinal") == ordinal]
    if len(matches) != 1:
        raise FormatError(f"Texture {resource.get('requested_name') or ordinal} has no unique catalog entry")
    asset = matches[0]
    if "sha256" in resource and asset["sha256"] != resource["sha256"]:
        raise FormatError("Texture source changed on the disc")
    return asset


def texture_users(characters, resource):
    """Every catalog character that binds this texture entry (they all change with it)."""
    key = (resource["bank_asset"], resource["ordinal"])
    users = []
    for r in characters["records"]:
        if any((e["bank_asset"], e["ordinal"]) == key for entries in r["textures"].values() for e in entries):
            users.append(r["name"])
    for n in characters.get("field_npcs", []):
        if n["texture_asset"] == key[0]:
            users.append(n["name"])
    return users


def provenance(gltf):
    """The export's provenance: asset extras, else the scene's or a node's custom properties (Blender keeps those)."""
    candidates = [gltf.get("asset", {}).get("extras")]
    candidates += [(sc.get("extras") or {}).get("caelum_modkit") for sc in gltf.get("scenes", [])]
    candidates += [(n.get("extras") or {}).get("caelum_modkit") for n in gltf.get("nodes", [])]
    return next((c for c in candidates if isinstance(c, dict) and c.get("parts")), None)


def plan(report, characters, glb, selected=None, project=None, animations=True):
    """What importing this file would change. Raises FormatError for anything outside the supported edits.

    The baseline is what the file was exported from: stock, or (provenance "project_edits", Modkit 0.6.50 exports
    with a project open) the project's edits to this character, which must still be the project's (else re-export).
    The changes are then relative to that state; a stock export compares against stock as before.

    animations: the file's animations tied to the character's motions are written back (motion_import); False, or
    animations missing from the file, leave the motions as they are."""
    from . import character_assembly
    gltf = parse_glb(glb)[0]
    extras = provenance(gltf)
    recorded = (extras or {}).get("project_edits") or {}
    edits = {}
    if recorded:
        if extras is None:
            raise FormatError("internal: edits without provenance")
        kind, _, entry = find_target(characters, report, extras)
        edits = (character_assembly.npc_project_overrides(report, project, entry) if kind == "fld"
                 else character_assembly.project_overrides(report, project, entry))
        if character_assembly.edit_stamp(edits) != recorded:
            raise FormatError("This glTF was exported with project edits to this character that the open project no "
                              "longer has (an Undo, another import or another project since). Export the character "
                              "again and redo the change in the new file")
    with character_assembly.baseline(edits):
        return _plan(report, characters, glb, selected, project, animations)


def motion_edits(report, entry, assembly, gltf, accessor, kind="npc"):
    """(file edit or None, [(motion, name, changed joints, frames)], refusals) for the file's animations of this
    character's motions (motion_import): a named character's player motions (PlyMotionData.rlc chunks) or a field
    NPC's town motions (PlyMotionNpcTown.cpt). Animations of motions the character does not play are refused."""
    import struct as _struct
    from . import character_motion as cm, motion_catalog as mc, motion_import as mi, motion_writer as mw
    from . import bone_names
    from .character_assembly import current
    animations = mi.file_animations(gltf, accessor)
    if not animations:
        return None, [], []
    if (kind == "fld" and not entry.get("motion_members") and entry.get("cls") not in mc.OWN_BML
            and mc.town_group(entry.get("cls")) is None and entry.get("model_asset") is not None):
        # an NPC that plays motions of BML files (model_motions: what the 3D preview shows and Export glTF writes)
        from . import model_motions
        members = model_motions.merged_members(report, report["assets"][entry["model_asset"]])
        if members:
            entry = dict(entry, motion_members=members)
    role = "body" if "body" in assembly["parts"] else "model"
    body = assembly["parts"][role]
    names = {n.get("name"): i for i, n in enumerate(gltf.get("nodes", []))}
    joint_nodes = []
    for node in body["nodes"]:
        name = f"{role}_{node['index']:03d}"
        if name not in names:
            shown = bone_names.display(body["nodes"], node["index"]) or name
            return None, [], [f"the file lacks the bone {shown}: animations need the exported skeleton"]
        joint_nodes.append(names[name])
    def rest_of(node):
        if "matrix" in node:
            m = node["matrix"];rows = [m[0:4], m[4:8], m[8:12], m[12:16]]
            return cm.trs([list(r) for r in rows])
        return tuple(node.get("translation", (0.0, 0.0, 0.0))), tuple(node.get("rotation", (0.0, 0.0, 0.0, 1.0)))
    rest = {i: rest_of(n) for i, n in enumerate(gltf.get("nodes", []))}
    if kind == "npc":
        library = next((a for a in report["assets"][:report["assets_count"]] if mc.is_library(a)), None)
        if library is None:
            return None, [], ["the disc has no PlyMotionData.rlc"]
        data = current(report, library["id"]);directory = mc.directory(data)
        own = {("rlc", c) for c in mc.character_motions(mc.build(report), entry.get("class_index"))}
        def stock_of(key):
            offset, size = directory[key[1]];raw = data[offset:offset + size]
            return cm.decode(mc.decode_chunk(raw)), raw
    elif entry.get("cls") in mc.OWN_BML or entry.get("motion_members"):
        # the walking mekas' own BML motions, or a creature card's (card_replacement.motion_members): NMDM members
        source = entry["motion_members"] if entry.get("motion_members") else mc.own_motions(report, entry)
        members = {("own", m["index"]): m for m in source}
        members.update({("member", m["asset"]): m for m in source})   # by the motion file (motion_import.chunk_of)
        own = set(members);library = None
        def stock_of(key):   # a member may carry its NMDM bytes (an item model's built-in motion, card_replacement)
            m = members[key]
            return cm.decode_nmdm(m["nmdm"] if m.get("nmdm") else current(report, m["asset"])), None
    else:
        if mc.town_group(entry.get("cls")) is None:
            return None, [], ["this NPC's motions are not ones the Modkit writes (only the town NPC motions)"]
        town = mc.town_library(report);library = report["assets"][town["library"]]
        data = current(report, library["id"])
        own = {("town", m["index"]) for m in town["motions"]}
        def stock_of(key):
            return cm.decode(data, key[1]), None
    refusals, changed, report_rows = [], {}, []
    shared = {}   # PlyMotionData / town motions exported with a model (model_motions), read when first needed
    town_branch = kind != "npc" and not (entry.get("cls") in mc.OWN_BML or entry.get("motion_members"))
    for key, (name, tracks, duration) in sorted(animations.items()):
        if (kind != "npc" and key[0] == "rlc") or (key[0] == "town" and not town_branch):
            # Exported with the model so it can be viewed and posed; the motion is shared (every player's, or every
            # town NPC's), so an edit to it is not written from here: unchanged it is passed over, edited it is refused
            # with where to edit it.
            try:
                if key[0] == "rlc":
                    if "rlc" not in shared:
                        lib = next((a for a in report["assets"][:report["assets_count"]] if mc.is_library(a)), None)
                        shared["rlc"] = current(report, lib["id"]) if lib is not None else None
                    offset, size = mc.directory(shared["rlc"])[key[1]]
                    stock = cm.decode(mc.decode_chunk(shared["rlc"][offset:offset + size]))
                else:
                    if "town" not in shared:
                        shared["town"] = current(report, mc.town_library(report)["library"])
                    stock = cm.decode(shared["town"], key[1])
                motion, _, _ = mi.edit(body["payload"], body["nodes"], stock, joint_nodes, rest, tracks, duration)
            except (FormatError, IndexError, TypeError) as error:
                refusals.append(f'animation "{name}": {error}');continue
            if motion is not None:
                refusals.append(f'animation "{name}": a player motion (PlyMotionData.rlc) that every player plays; it is '
                                'exported for viewing only. Edit player motions on a Story Character in the NPCs tab'
                                if key[0] == "rlc" else
                                f'animation "{name}": a town NPC motion (PlyMotionNpcTown.cpt) that every town NPC plays; '
                                'edit it on a field NPC in the NPCs tab')
            continue
        if key not in own:
            refusals.append(f'animation "{name}": not a motion this character plays')
            continue
        stock, raw = stock_of(key)
        try:
            motion, joints, frames = mi.edit(body["payload"], body["nodes"], stock, joint_nodes, rest, tracks, duration)
        except FormatError as error:
            refusals.append(f'animation "{name}": {error}');continue
        if motion is None:
            continue
        def target(k, f, tracks=tracks):
            node = joint_nodes[k];tr = tracks.get(node, {});t = f / cm.FPS
            return (mi.sampler_value(*tr["translation"], "translation", t) if "translation" in tr else rest[node][0],
                    mi.sampler_value(*tr["rotation"], "rotation", t) if "rotation" in tr else rest[node][1])
        if mi.scaled_form(body["payload"], body["nodes"], stock, joint_nodes, tracks):   # a motion that scales parts
            worst_r, worst_t, worst_s = mi.check_scaled(body["payload"], body["nodes"], motion, mi.target_of(joint_nodes, rest, tracks), frames)
            worst_t = max(worst_t, worst_s)
        else:
            worst_r, worst_t = mi.check(body["payload"], body["nodes"], motion, target, frames)
        if worst_r > 0.01 or worst_t > 0.01:
            refusals.append(f'animation "{name}": the game\'s motion cannot reproduce it closely enough '
                            f'({worst_r:.4f} rad, {worst_t:.4f} units off); keep bone lengths, animate rotations')
            continue
        changed[key] = (motion, raw)
        report_rows.append((key[1], name, len(joints), frames))
    if refusals or not changed:
        return None, report_rows, refusals
    if kind == "npc":
        chunks = {}
        for key, (motion, raw) in changed.items():
            try:
                rel = mw.encode_rel(motion)
            except FormatError as error:
                return None, report_rows, [f"motion {key[1]}: {error}"]
            chunks[key[1]] = mw.encode_chunk(rel, _struct.unpack_from(">I", raw, 4)[0])
        new = mw.rebuild_library(data, chunks)
        for chunk, chunk_raw in chunks.items():   # read back as the game does
            offset, size = mc.directory(new)[chunk]
            if new[offset:offset + size] != chunk_raw or len(mc.decode_chunk(chunk_raw)) > mc.SLOT_BYTES:
                return None, report_rows, ["self-check: a rewritten motion does not read back"]
        users = "every player of the class group (and the lobby / battle motions of every player)"
    elif entry.get("cls") in mc.OWN_BML or entry.get("motion_members"):
        files = []
        for key, (motion, _) in changed.items():
            member = report["assets"][members[key]["asset"]]
            new = mw.encode_nmdm(motion)
            if cm.decode_nmdm(new) != motion:
                return None, report_rows, ["self-check: a rewritten motion does not read back"]
            if members[key].get("wrap"):
                new = members[key]["wrap"](new)   # spliced back into the file that holds it (an item model)
            holder = report["assets"][member["parent"]]["name"] if member.get("parent") is not None else None   # a motion file of its own (a scene sky's .njm)
            files.append({"part": "motions", "asset": member["id"], "asset_name": f"{member['name']} in {holder}" if holder else member["name"],
                          "data": new, "users": [f"{entry['name']} and every other model that loads {holder or member['name']}"], "moved": 0, "uvs": 0,
                          "motions": [row for row in report_rows if row[0] == key[1]]})
        return files, report_rows, []
    else:
        motions = [cm.decode(data, i) for i in range(cm.motion_count(data))]
        for key, (motion, _) in changed.items():
            motions[key[1]] = motion
        new = mw.encode_library(motions, cm.block_order(data))
        if [cm.decode(new, i) for i in range(len(motions))] != motions:
            return None, report_rows, ["self-check: the rewritten town motions do not read back"]
        users = "every town NPC (the male, female, soldier, scientist, aide, governor and secretary classes)"
    shown = (report["assets"][library["parent"]]["name"] + " (town NPC motions)") if kind != "npc" else library["name"]
    return ({"part": "motions", "asset": library["id"], "asset_name": shown, "data": new, "users": [users],
             "moved": 0, "uvs": 0, "motions": report_rows}, report_rows, [])


def _plan(report, characters, glb, selected=None, project=None, animations=True):
    """plan() against the active baseline.

    selected: (kind, index) of the character chosen in the NPCs tab, used only when the file carries no provenance
    (for example a Blender export without Custom Properties); the file must then match that character's stock
    bones and geometry exactly, which the checks below require anyway."""
    from . import character_assembly, character_catalog, character_gltf
    gltf, accessor, picture = parse_glb(glb, game_units=True)
    extras = provenance(gltf)
    if extras is not None:
        kind, index, entry = find_target(characters, report, extras)
    elif selected is not None:
        kind, index = selected
        entry = characters["field_npcs" if kind == "fld" else "records"][index]
    else:
        raise FormatError("This glTF carries no Caelum Modkit provenance. Select its character in the NPCs tab and "
                          "import there, or export from Blender with Custom Properties on")
    if kind == "fld":
        assembly = character_catalog.npc_assembly(report, entry)
    else:
        assembly = character_assembly.assemble(report, entry)
    if extras is not None:
        for role, part in assembly["parts"].items():
            mine = extras["parts"].get(role)
            if not mine or mine.get("source_sha256") != part["source_sha256"] or mine.get("source_asset") != part["source_asset"]:
                raise FormatError(f"Part {role} does not match this disc's source; re-export from this disc")
        if set(extras["parts"]) != set(assembly["parts"]):
            raise FormatError("The parts in this glTF differ from the character's")
    table, origins = {}, {}
    from . import character_shapes
    shape_mode = kind != "fld" and character_shapes.has_shape_keys(gltf)
    if shape_mode:
        # Proportion shape keys (character_shapes): the stock to compare with is the shape-key export.
        stock_shapes, stock_weights = character_gltf.shape_keys(report, entry)
        stock_glb, _ = character_gltf.export(assembly, report, table, origins, shapes=stock_shapes, shape_weights=stock_weights)
    else:
        stock_glb, _ = character_gltf.export(assembly, report, table, origins)
    base, base_accessor, base_picture = parse_glb(stock_glb, game_units=True)

    refusals = []
    if joint_names(gltf) != joint_names(base):
        refusals.append("bones were added, removed or renamed")
    scale = model_scale(base, base_accessor)
    mine_shape, base_shape = geometry(gltf, accessor, scale), geometry(base, base_accessor, scale)
    changed, files, counts = [], [], {}
    if set(mine_shape) - set(base_shape):
        refusals.append("materials were added or renamed: " + ", ".join(sorted(map(str, set(mine_shape) - set(base_shape)))))
    elif shape_mode:
        files, counts, shape_files, positions = [], {}, [], None
        mine_slots = slot_triangles(gltf, accessor)
        if mine_slots is None or character_shapes.target_order(gltf) is None:
            refusals.append("the file lacks _CAELUM_SLOT vertex ids or the Shape 1..Shape 6 keys (in Blender's glTF "
                            "export, tick Include > Attributes and Shape Keys)")
        else:
            stock_slots = slot_triangles(base, base_accessor)
            if recalculated(gltf):
                mine_slots = native_winding(mine_slots, stock_slots)
            mine_t, stock_t = by_topology(mine_slots), by_topology(stock_slots)
            if {k: len(v) for k, v in mine_t.items()} != {k: len(v) for k, v in stock_t.items()}:
                # Triangles added or removed: parts written again; body / head with all seven shapes (one layout).
                files, geo_refusals, counts = rebuild_edits(report, characters, assembly, gltf, accessor, table, scale, entry=entry)
                refusals += geo_refusals
                if not refusals:
                    refusals += character_shapes.slot_check(report, files, character_shapes.project_part_sizes(report, project))
                if not refusals:
                    refusals += character_shapes.morph_check(report, entry, files)
            else:
                positions, shape_refusals = character_shapes.shape_positions_from_file(gltf, accessor, scale)
                refusals += shape_refusals
            if positions is not None:
                # UVs, hair and cap through the one-model path; body / head positions through their shapes.
                flat = {slot: dict(row, position=positions[slot][0]) if row["part"] in character_shapes.ROLES and slot in positions else row
                        for slot, row in table.items()}
                files, geo_refusals, counts = geometry_edits(report, characters, assembly, base, base_accessor, gltf,
                                                             accessor, flat, origins, scale)
                refusals += geo_refusals
                files = files or []
                try:
                    shape_files, shape_counts = character_shapes.plan(report, characters, entry, table, positions, scale)
                    counts.update(shape_counts)
                except FormatError as error:
                    refusals.append(str(error))
                if not refusals and shape_files:
                    refusals += character_shapes.self_check(report, entry, shape_files, positions, table, scale)
                files = merge_files(report, files, shape_files, refusals)
    else:
        files, geo_refusals, counts = geometry_edits(report, characters, assembly, base, base_accessor, gltf, accessor,
                                                     table, origins, scale)
        refusals += geo_refusals
        if files is None:
            # No _CAELUM_SLOT ids (an editor dropped custom attributes): the geometry must be unchanged.
            files = []
            changed = sorted(str(k) for k in base_shape if not same_geometry(mine_shape.get(k, []), base_shape[k]))
    if changed:
        refusals.append("geometry changed in " + ", ".join(changed[:6]) + ", but the file has no _CAELUM_SLOT vertex ids "
                        "to write it back (in Blender's glTF export, tick Include > Attributes)")

    materials = {m["name"]: m for m in gltf.get("materials", [])}
    from .model_export import unsplit_name
    changes, untouched = [], set()   # a slot's materials (one per wrap) show one texture: reported once
    for m in base.get("materials", []):
        name = m["name"]
        mine = materials.get(name)
        if mine is None:
            continue   # a material Blender dropped because nothing used it; the geometry check covers real losses
        factor = (mine.get("pbrMetallicRoughness") or {}).get("baseColorFactor", [1, 1, 1, 1])
        stock_factor = m["pbrMetallicRoughness"].get("baseColorFactor", [1, 1, 1, 1])
        if any(abs(a - b) > 1 / 255 for a, b in zip(factor, stock_factor)):
            refusals.append(f"{name}: material colour changed (the hair tint comes from the appearance record)")
        resource = m["extras"]["texture"]
        if resource is None or "baseColorTexture" not in m["pbrMetallicRoughness"]:
            continue
        if "baseColorTexture" not in (mine.get("pbrMetallicRoughness") or {}):
            refusals.append(f"{name}: texture removed")
            continue
        new = picture(mine["pbrMetallicRoughness"]["baseColorTexture"]["index"])
        old = base_picture(m["pbrMetallicRoughness"]["baseColorTexture"]["index"])
        if new.size != old.size:
            refusals.append(f"{name}: texture size changed from {old.width}x{old.height} to {new.width}x{new.height}")
            continue
        if new.tobytes() == old.tobytes():
            untouched.add(unsplit_name(name))
            continue
        if any(unsplit_name(c["material"]) == unsplit_name(name) and c["image"].tobytes() == new.tobytes() for c in changes):
            continue
        asset = texture_asset(report, resource)
        changes.append({"material": name, "asset": asset["id"], "asset_name": asset["name"], "ordinal": resource["ordinal"],
                        "texture": resource.get("requested_name") or f"{resource.get('bank')} #{resource['ordinal']}",
                        "users": texture_users(characters, resource), "image": new})
    unchanged = len(untouched - {unsplit_name(c["material"]) for c in changes})
    # Several materials can bind one texture: their edits must agree.
    by_asset = {}
    for c in changes:
        other = by_asset.setdefault(c["asset"], c)
        if other is not c and other["image"].tobytes() != c["image"].tobytes():
            refusals.append(f"{c['texture']} is used by {other['material']} and {c['material']} with different edits")
    if not refusals and files and not shape_mode and kind == "npc" and counts.get("rebuilt"):
        # A named character's hair / cap with new faces: they share the body's load slot (character_shapes.slot_check).
        refusals += character_shapes.slot_check(report, files, character_shapes.project_part_sizes(report, project))
    if not refusals and files and not shape_mode:
        if counts.get("rebuilt"):
            refusals += rebuild_check(report, kind, entry, files, counts, scale)
        else:
            refusals += self_check(report, kind, entry, files, table, counts, scale)
    motion_rows = []
    if animations and gltf.get("animations") and not refusals:
        motion_file, motion_rows, motion_refusals = motion_edits(report, entry, assembly, gltf, accessor, kind)
        refusals += motion_refusals
        if motion_file is not None:
            files = list(files) + (motion_file if isinstance(motion_file, list) else [motion_file])
    if refusals:
        raise FormatError("This glTF cannot be imported:\n- " + "\n- ".join(refusals))
    from .character_catalog import describe_players
    for f in files:   # player characters loading the same file
        if f["part"] == "motions":
            f["players"] = [];continue
        if kind == "npc":
            f["players"] = describe_players(entry["parts"][f["part"]].get("player_users", []))
        else:
            f["players"] = describe_players(entry.get("player_users", []))
    for c in by_asset.values():
        if kind == "npc" and entry.get("player_creatable"):
            c["players"] = ["player characters who pick the same appearance choices (class archive texture)"]
        elif kind == "fld":
            shared = entry.get("texture_shared_with", {}).get(str(c["ordinal"]), [])
            c["players"] = [f"same texture content in {b}" for b in shared]
    return {"target": entry["name"], "kind": kind, "index": index, "changes": list(by_asset.values()),
            "files": files, "moved_vertices": counts.get("moved", 0), "changed_uvs": counts.get("uvs", 0),
            "shapes_moved": counts.get("shapes_moved", {}), "shape_users": counts.get("shape_users", []),
            "unchanged_textures": unchanged, "routed_by": "provenance" if extras is not None else "selected character",
            "motions": motion_rows, "animations_considered": bool(animations)}


def merge_files(report, first, second, refusals):
    """One edit per asset: the byte changes of both lists applied over the stock file (positions and UVs touch
    different bytes; a byte both change differently is refused)."""
    from .character_assembly import current
    by_asset = {}
    for f in list(first) + list(second):
        merged = by_asset.get(f["asset"])
        if merged is None:
            by_asset[f["asset"]] = dict(f);continue
        stock = current(report, f["asset"])   # the baseline the edits were made against
        if not len(merged["data"]) == len(f["data"]) == len(stock):
            refusals.append(f"{f['asset_name']}: two edits change its size");continue
        out = bytearray(merged["data"])
        for i, (mine, old) in enumerate(zip(f["data"], stock)):
            if mine != old:
                if out[i] != old and out[i] != mine:
                    refusals.append(f"{f['asset_name']}: two edits change the same bytes differently");break
                out[i] = mine
        merged["data"] = bytes(out);merged["moved"] = merged.get("moved", 0) + f.get("moved", 0)
    return list(by_asset.values())


def self_check(report, kind, entry, files, table, counts, scale):
    """Re-read the edited native files the way the game draws them: every vertex must land where the file put it."""
    from . import character_assembly, character_catalog, character_gltf
    overrides = {f["asset"]: f["data"] for f in files}
    if kind == "fld":
        assembly = character_catalog.npc_assembly(report, entry, overrides)
    else:
        assembly = character_assembly.assemble(report, entry, overrides=overrides)
    after = {}
    character_gltf.export(assembly, report, after)
    if set(after) != set(table):
        return ["self-check: the edited files read back with a different vertex layout"]
    tol = POSITION_TOLERANCE * scale
    moved, uvs = counts.get("expected_positions", {}), counts.get("expected_uvs", {})
    for slot, row in table.items():
        want = tuple(a + b for a, b in zip(row["position"], moved.get(slot, (0.0, 0.0, 0.0))))
        if max(abs(a - b) for a, b in zip(after[slot]["position"], want)) > tol:
            return [f"self-check: vertex {slot} reads back at the wrong place"]
        wanted = sorted(tuple(uvs.get((slot, uv), uv)) for uv in row["uvs"])
        got = sorted(tuple(uv) for uv in after[slot]["uvs"])
        if len(wanted) != len(got) or any(max(abs(a - b) for a, b in zip(w, g)) > 1 / 256 for w, g in zip(wanted, got)):
            return [f"self-check: vertex {slot} UVs read back wrong"]
    return []


def apply(project, import_plan):
    """Write the planned edits into the project: textures (one undo step each, as PNG imports are), then each edited
    model file as a whole-file edit, built as a native file override."""
    import os
    import tempfile
    if import_plan.get("files"):
        project.import_model_files([(change["asset"], change["data"]) for change in import_plan["files"]])   # one Undo step
    for change in import_plan["changes"]:
        with tempfile.TemporaryDirectory(prefix="caelum_import_") as folder:
            path = os.path.join(folder, "texture.png")
            change["image"].save(path)
            project.import_texture(change["asset"], path)
    return len(import_plan["changes"]) + len(import_plan.get("files", []))


# ---- geometry: positions and UVs written back to the native vertex and strip data ----

def slot_triangles(gltf, accessor):
    """{material name: [(slot, position, uv) x 3]} from the _CAELUM_SLOT attribute, or None if a primitive lacks it."""
    out = {}
    for mesh in gltf.get("meshes", []):
        for prim in mesh["primitives"]:
            attrs = prim["attributes"]
            if "_CAELUM_SLOT" not in attrs:
                return None
            name = plain_material(gltf, prim)
            slots = [int(round(v[0])) for v in accessor(attrs["_CAELUM_SLOT"])]
            pos = accessor(attrs["POSITION"])
            uv = accessor(attrs["TEXCOORD_0"]) if "TEXCOORD_0" in attrs else [None] * len(pos)
            idx = [i[0] for i in accessor(prim["indices"])] if "indices" in prim else list(range(len(pos)))
            tris = out.setdefault(name, [])
            for k in range(0, len(idx) - 2, 3):
                tris.append(tuple((slots[i], tuple(pos[i]), tuple(uv[i]) if uv[i] is not None else None) for i in idx[k:k + 3]))
    return out


def by_topology(shapes):
    """{(material, slot triple in its canonical rotation): [corner triples in that rotation]}."""
    keyed = {}
    for name, tris in shapes.items():
        for t in tris:
            r = min(range(3), key=lambda j: t[j][0])
            t = tuple(t[(r + j) % 3] for j in range(3))
            keyed.setdefault((name, tuple(c[0] for c in t)), []).append(t)
    return keyed


def recalculated(gltf):
    """Whether the Blender Material Fix Script recalculated the character's normals (its mesh custom property)."""
    return any((mesh.get("extras") or {}).get("caelum_normals") for mesh in gltf.get("meshes", []))


def native_winding(shapes, stock):
    """The Material Fix Script turns faces to agree with their neighbours. That is no edit (the game draws both sides):
    a triangle that is only a stock triangle turned over gets the stock order back."""
    import collections
    left = collections.Counter({key: len(tris) for key, tris in by_topology(stock).items()})
    out = {}
    for name, tris in shapes.items():
        rows, turned = [], []
        for t in tris:
            key = next(iter(by_topology({name: [t]})))
            if left[key] > 0:
                left[key] -= 1
                rows.append(t)
            else:
                turned.append(t)
        for t in turned:
            back = (t[0], t[2], t[1])
            key = next(iter(by_topology({name: [back]})))
            if left[key] > 0:
                left[key] -= 1
                t = back
            rows.append(t)
        out[name] = rows
    return out


def njcm_offset(data):
    """File offset of the NJCM payload (the walk bml.iter_chunks does)."""
    pos = 0
    while pos + 8 <= len(data):
        magic, length = data[pos:pos + 4], struct.unpack_from("<I", data, pos + 4)[0]
        if magic in (b"NJCM", b"GJCM"):
            return pos + 8
        pos += 8 + length
    raise FormatError("No NJCM chunk")


def invert3(m):
    a = [row[:3] for row in m[:3]]
    det = (a[0][0] * (a[1][1] * a[2][2] - a[1][2] * a[2][1]) - a[0][1] * (a[1][0] * a[2][2] - a[1][2] * a[2][0])
           + a[0][2] * (a[1][0] * a[2][1] - a[1][1] * a[2][0]))
    if abs(det) < 1e-20:
        raise FormatError("Singular joint matrix")
    return [[(a[(j + 1) % 3][(i + 1) % 3] * a[(j + 2) % 3][(i + 2) % 3] - a[(j + 1) % 3][(i + 2) % 3] * a[(j + 2) % 3][(i + 1) % 3]) / det
             for j in range(3)] for i in range(3)]


NORMAL_KINDS = (0x29, 0x2A, 0x2C)   # vertex chunks with a normal at +12 (skin_records); 0x23 has none


def turn_normals(data, base_at, triangles, records_by_generation, gen_delta):
    """Turn the stored normals around moved vertices with the surface (bytes, normals written).

    triangles: [(three generations, three drawn positions)] of the part as it is before the move; gen_delta:
    {generation: world offset}. Every vertex on a triangle that moved gets its smooth geometric normal before and after
    (area-weighted face normals), and each of its native records' normals is turned by the rotation between the two:
    the record's world normal (n * M, ninja_reader.vector) rotated, back through M^-1. The game's sum over weighted
    records then turns the same way. Vertices on no moved triangle keep their bytes."""
    import math
    def sub(a, b):
        return (a[0] - b[0], a[1] - b[1], a[2] - b[2])
    def cross(a, b):
        return (a[1] * b[2] - a[2] * b[1], a[2] * b[0] - a[0] * b[2], a[0] * b[1] - a[1] * b[0])
    def dot(a, b):
        return a[0] * b[0] + a[1] * b[1] + a[2] * b[2]
    def unit(v):
        n = math.sqrt(dot(v, v))
        return tuple(c / n for c in v) if n > 1e-12 else None
    zero = (0.0, 0.0, 0.0)
    triangles = [(gens, points) for gens, points in triangles if None not in gens]
    # One vertex can be drawn as several generations (UV seams split it): its surface is the whole fan at its place.
    def place(p):
        return tuple(round(c, 4) for c in p)
    where = {}
    for gens, points in triangles:
        for g, p in zip(gens, points):
            where.setdefault(g, place(p))
    reached = {where[g] for gens, _ in triangles if any(g in gen_delta for g in gens) for g in gens}
    before, after = {}, {}
    for gens, points in triangles:
        if not any(where[g] in reached for g in gens):
            continue
        moved = [tuple(p[i] + gen_delta.get(g, zero)[i] for i in range(3)) for g, p in zip(gens, points)]
        old, new = cross(sub(points[1], points[0]), sub(points[2], points[0])), cross(sub(moved[1], moved[0]), sub(moved[2], moved[0]))
        for key in {where[g] for g in gens}:
            a, b = before.get(key, zero), after.get(key, zero)
            before[key] = (a[0] + old[0], a[1] + old[1], a[2] + old[2]);after[key] = (b[0] + new[0], b[1] + new[1], b[2] + new[2])
    out = bytearray(data);turned = {}
    for g, key in where.items():
        if key not in reached:
            continue
        a, b = unit(before[key]), unit(after[key])
        if a is None or b is None or dot(a, b) > 1.0 - 1e-9 or dot(a, b) < -0.999:
            continue
        v, c = cross(a, b), dot(a, b)
        for offset, kind, m, _ in records_by_generation[g]:
            if kind not in NORMAL_KINDS:
                continue
            at = base_at + offset + 12
            if at in turned:
                continue   # a record drawn by several vertices turns once
            n = struct.unpack_from(">3f", data, at)
            world = tuple(sum(n[k] * m[k][j] for k in range(3)) for j in range(3))
            vn, k = cross(v, world), dot(v, world) / (1.0 + c)
            world = tuple(world[i] * c + vn[i] + v[i] * k for i in range(3))
            inv = invert3(m)
            turned[at] = tuple(sum(world[k] * inv[k][j] for k in range(3)) for j in range(3))
    for at, n in turned.items():
        struct.pack_into(">3f", out, at, *n)
    return bytes(out), len(turned)


def part_file(report, assembly, role):
    """(asset, file bytes, payload offset in the file) for a part the project can override as a whole file."""
    from .catalog import resolve
    from .model_export import is_little_endian_nj, bml
    part = assembly["parts"][role]
    asset = report["assets"][part["source_asset"]]
    steps = asset["locator"]
    in_bml = (len(steps) == 2 and steps[0]["op"] == "file" and steps[1]["op"] == "bml"
              and steps[1].get("part") == "model")   # the project rebuilds the BML around it (bml_archive)
    in_afs = (len(steps) == 2 and steps[0]["op"] == "file" and steps[1]["op"] == "slice" and asset["parent"] is not None
              and report["assets"][asset["parent"]]["kind"] == "AFS archive")   # plZsmpnj.afs: the AFS is rebuilt
    if not in_bml and not in_afs and (len(steps) != 1 or steps[0]["op"] != "file"):
        container = report["assets"][asset["parent"]]["name"] if asset["parent"] is not None else "a container"
        raise FormatError(f"{role}: {asset['name']} sits inside {container}, which the Modkit cannot rebuild")
    if in_bml:
        from .bml_archive import stock_step
        stock_step(resolve(report, asset["parent"]))   # raises for archive variants the writer does not handle
    from .character_assembly import current
    data = current(report, asset["id"])   # the baseline: stock, or the project's edit the export was made from
    if data[:4] in (b"NJTL", b"NJCM", b"GJTL", b"GJCM", b"POF0"):
        payloads = [p for m, p in bml.iter_chunks(data) if m == b"NJCM"]
        if len(payloads) != 1 or is_little_endian_nj(payloads[0]):
            raise FormatError(f"{role}: only big-endian GameCube .nj files can be written")
        return asset, data, njcm_offset(data)
    return asset, data, 0   # a model REL: the payload is the whole file


def geometry_edits(report, characters, assembly, base, base_accessor, gltf, accessor, table, origins, scale):
    """(file edits or None when the file has no slot ids, refusals, counts) for position / UV changes."""
    mine, stock = slot_triangles(gltf, accessor), slot_triangles(base, base_accessor)
    if mine is None:
        return None, [], {}
    if recalculated(gltf):
        mine = native_winding(mine, stock)
    mine_t, stock_t = by_topology(mine), by_topology(stock)
    if {k: len(v) for k, v in mine_t.items()} != {k: len(v) for k, v in stock_t.items()}:
        # Triangles added, removed or reconnected: the parts whose geometry differs are written again whole.
        return rebuild_edits(report, characters, assembly, gltf, accessor, table, scale)
    refusals = []
    positions, uvs = {}, {}
    for key, tris in mine_t.items():
        for t, s in zip(sorted(tris), sorted(stock_t[key])):
            for (slot, p, uv), (_, _, stock_uv) in zip(t, s):
                positions.setdefault(slot, []).append(p)
                if stock_uv is not None:
                    uvs.setdefault((slot, stock_uv), []).append(uv)
    tol = POSITION_TOLERANCE * scale
    moved, retextured = {}, {}
    for slot, ps in positions.items():
        if max(max(abs(a - b) for a, b in zip(p, ps[0])) for p in ps) > tol:
            refusals.append("copies of one game vertex were moved apart (keep vertices merged in the editor)")
            break
        d = tuple(a - b for a, b in zip(ps[0], table[slot]["position"]))
        if max(abs(c) for c in d) > tol:
            moved[slot] = d
    for (slot, stock_uv), us in uvs.items():
        if any(u is None for u in us) or max(max(abs(a - b) for a, b in zip(u, us[0])) for u in us) > UV_TOLERANCE:
            refusals.append("copies of one UV were changed differently")
            break
        sites = table[slot]["uvs"].get(stock_uv, ())
        if any(round(a * sc) != round(b * sc) for (_, sc) in sites for a, b in zip(us[0], stock_uv)):
            retextured[(slot, stock_uv)] = us[0]
    counts = {"moved": len(moved), "uvs": len(retextured)}
    if refusals or not (moved or retextured):
        return [], refusals, counts
    for role in sorted({table[s]["part"] for s in moved}):
        if assembly["parts"].get(role, {}).get("morphed"):   # body / head through the blend; a story head is a plain file
            refusals.append(f"{role}: vertices moved, but the game rebuilds body and head positions from the shared "
                            "proportion shapes at load; edit hair, cap, a single-model NPC, or UVs")
    files = {}
    for role in sorted({table[s]["part"] for s in moved} | {table[s]["part"] for s, _ in retextured}):
        try:
            files[role] = part_file(report, assembly, role)
        except FormatError as error:
            refusals.append(str(error))
    if refusals:
        return [], refusals, counts

    edits = {role: bytearray(data) for role, (asset, data, base_at) in files.items()}
    # Positions: each changed generation spreads its offset over its native records, v_j += (d / sum w) * M_j^-1, so
    # the game's weighted sum lands exactly on the new position. A record drawn by several generations must agree.
    record_delta = {}
    for role in sorted({table[s]["part"] for s in moved}):
        gen_delta = {table[s]["generation"]: d for s, d in moved.items() if table[s]["part"] == role}
        for gen, records in enumerate(origins[role]):
            d = gen_delta.get(gen, (0.0, 0.0, 0.0))
            total = sum(w for _, _, _, w in records) or 1.0
            for offset, kind, m, w in records:
                inv = invert3(m)
                local = tuple(sum(d[k] / total * inv[k][j] for k in range(3)) for j in range(3))
                old = record_delta.setdefault((role, offset), local)
                if max(abs(a - b) for a, b in zip(old, local)) > 1e-6:
                    refusals.append(f"{role}: one game vertex is drawn in more than one place; moving it would move the others")
                    return [], refusals, counts
    # Normals turn with the surface around moved vertices (read before the positions change).
    from . import character_gltf
    drawn = [(key[0], [c[5][0] for c in corners], [c[0] for c in corners]) for key, corners in character_gltf.collect(assembly)[1]]
    for role in sorted({table[s]["part"] for s in moved}):
        gen_delta = {table[s]["generation"]: d for s, d in moved.items() if table[s]["part"] == role}
        turned, n = turn_normals(bytes(edits[role]), files[role][2], [(g, p) for r, g, p in drawn if r == role],
                                 origins[role], gen_delta)
        edits[role] = bytearray(turned);counts["normals"] = counts.get("normals", 0) + n
    for (role, offset), local in record_delta.items():
        if not any(local):
            continue
        at = files[role][2] + offset
        values = struct.unpack_from(">3f", edits[role], at)
        struct.pack_into(">3f", edits[role], at, *(a + b for a, b in zip(values, local)))
    # UVs: every strip corner that drew this (vertex, uv) gets the new value, as s16 with the strip's scale.
    site_value = {}
    for (slot, stock_uv), uv in retextured.items():
        role = table[slot]["part"]
        for at, sc in table[slot]["uvs"][stock_uv]:
            value = tuple(int(round(c * sc)) for c in uv)
            if not all(-32768 <= v <= 32767 for v in value):
                refusals.append(f"{role}: a UV is outside the range the game's strips can store")
                return [], refusals, counts
            if site_value.setdefault((role, at), value) != value:
                refusals.append(f"{role}: one strip corner would get two different UVs")
                return [], refusals, counts
    for (role, at), value in site_value.items():
        struct.pack_into(">2h", edits[role], files[role][2] + at, *value)
    out = []
    for role, (asset, data, _) in files.items():
        if bytes(edits[role]) == data:
            continue
        users = [r["name"] for r in characters["records"] if any(p.get("selected_asset") == asset["id"] for p in r["parts"].values())]
        users += [n["name"] for n in characters.get("field_npcs", []) if n["model_asset"] == asset["id"]]
        out.append({"part": role, "asset": asset["id"], "asset_name": asset["name"], "data": bytes(edits[role]), "users": users,
                    "moved": sum(1 for s in moved if table[s]["part"] == role),
                    "uvs": sum(1 for s, _ in retextured if table[s]["part"] == role)})
    counts.update(expected_positions=moved, expected_uvs=retextured)
    return out, refusals, counts


# ---- geometry: added / removed triangles, the part's chunk model written again (chunk_writer) ----

def material_role(name):
    """The part a material belongs to (character_gltf names them "<part>_slot<n>")."""
    return name.rsplit("_slot", 1)[0] if name and "_slot" in name else None


def gltf_corners(gltf, accessor):
    """{material name: [triangle]}, triangle = 3 corners {position, normal, uv, slot, influences [(joint name, w)]}."""
    mesh_node = next((n for n in gltf["nodes"] if "mesh" in n and "skin" in n), None)
    if mesh_node is None:
        raise FormatError("The mesh is not skinned to the character's bones")
    joints = [gltf["nodes"][j].get("name", "") for j in gltf["skins"][mesh_node["skin"]]["joints"]]
    out = {}
    for prim in gltf["meshes"][mesh_node["mesh"]]["primitives"]:
        attrs = prim["attributes"]
        name = gltf["materials"][prim["material"]]["name"] if "material" in prim else None
        pos = accessor(attrs["POSITION"])
        nrm = accessor(attrs["NORMAL"]) if "NORMAL" in attrs else [None] * len(pos)
        uv = accessor(attrs["TEXCOORD_0"]) if "TEXCOORD_0" in attrs else [None] * len(pos)
        slots = [int(round(v[0])) for v in accessor(attrs["_CAELUM_SLOT"])] if "_CAELUM_SLOT" in attrs else [None] * len(pos)
        sets = []
        s = 0
        while f"JOINTS_{s}" in attrs:
            sets.append((accessor(attrs[f"JOINTS_{s}"]), accessor(attrs[f"WEIGHTS_{s}"])))
            s += 1
        if not sets:
            raise FormatError(f"{name}: the mesh has no bone weights")
        idx = [i[0] for i in accessor(prim["indices"])] if "indices" in prim else list(range(len(pos)))
        # Proportion shape keys (character_shapes): each corner's position in native shapes 0-6.
        from .character_shapes import target_order
        order = target_order(gltf)
        deltas = [accessor(prim["targets"][k]["POSITION"]) for k in order] if order and len(prim.get("targets", [])) > max(order) else None
        corners = []
        for i in range(len(pos)):
            influences = [(joints[j], w) for js, ws in sets for j, w in zip(js[i], ws[i]) if w > 0]
            corners.append({"position": tuple(pos[i]), "normal": tuple(nrm[i]) if nrm[i] else None,
                            "uv": tuple(uv[i]) if uv[i] is not None else None, "slot": slots[i], "influences": influences,
                            "shapes": [tuple(pos[i])] + [tuple(a + b for a, b in zip(pos[i], d[i])) for d in deltas] if deltas else None})
        tris = out.setdefault(name, [])
        for k in range(0, len(idx) - 2, 3):
            tris.append([corners[i] for i in idx[k:k + 3]])
    return out


def rebuild_edits(report, characters, assembly, gltf, accessor, table, scale, entry=None):
    """(file edits, refusals, counts) when triangles were added or removed: every part whose geometry differs from
    stock gets its chunk model written again from the file's triangles (chunk_writer.rewrite). Existing triangles keep
    the draw state of the stock triangle with the same game vertices (via _CAELUM_SLOT); new ones take the state most
    stock triangles of their material use."""
    import collections
    import copy
    from . import character_gltf, chunk_writer
    refusals = []
    mine = gltf_corners(gltf, accessor)
    states, origins, draw_nodes = [], {}, []
    _, stock_tris, stock_materials = character_gltf.collect(assembly, origins, states, draw_nodes)
    stock_state, common, stock_shapes, stock_node, material_nodes = {}, {}, {}, {}, {}
    stock_order, material_last, stock_corners = {}, {}, {}
    split = character_gltf.triangle_names(stock_tris, stock_materials)
    for position, (((role, slot), corners), state, drawer, own) in enumerate(zip(stock_tris, states, draw_nodes, split)):
        name = f"{role}_slot{slot}"
        if own != name:   # one look of a slot drawn in several ways: new faces of that material take its draw state
            common.setdefault(own, collections.Counter())[state] += 1
        stock_order.setdefault((role, tuple(sorted(c[5][0] for c in corners))), position)
        material_last[name] = position
        stock_corners.setdefault((role, tuple(sorted(c[5][0] for c in corners))), corners)
        stock_state[(role, tuple(sorted(c[5][0] for c in corners)))] = state
        stock_node[(role, tuple(sorted(c[5][0] for c in corners)))] = drawer
        material_nodes.setdefault(name, collections.Counter())[drawer] += 1
        common.setdefault(name, collections.Counter())[state] += 1
        stock_shapes.setdefault(name, []).append(tuple((c[0], c[2]) for c in corners))
    from .model_export import unsplit_name
    if recalculated(gltf):
        # Untouched triangles of a cleaned mesh (Material Fix Script) keep the game's own normals and winding.
        for name, tris in mine.items():
            role = material_role(name)
            for k, t in enumerate(tris):
                rows = [table.get(c["slot"]) for c in t]
                if any(row is None or row["part"] != role for row in rows):
                    continue
                at = {row["generation"]: i for i, row in enumerate(rows)}
                native = stock_corners.get((role, tuple(sorted(at))))
                if native is None or len(at) != 3:
                    continue
                order = [at[c[5][0]] for c in native]
                if all(max(abs(a - b) for a, b in zip(t[i]["position"], c[0])) <= POSITION_TOLERANCE * scale
                       for i, c in zip(order, native)):
                    tris[k] = [dict(t[i], normal=tuple(c[1]) if c[1] else t[i]["normal"]) for i, c in zip(order, native)]
    shapes = {}
    for name, tris in mine.items():
        shapes.setdefault(unsplit_name(name), []).extend(tuple((c["position"], c["uv"]) for c in t) for t in tris)
    if entry is not None:
        # Shape-key files carry native shape 0 as the mesh: compare with shape 0, not the morphed character, so
        # untouched parts (hair, cap) are not written again.
        from .character_assembly import assemble_shape
        stock_shapes = {}
        for (role, slot), corners in character_gltf.collect(assemble_shape(report, entry, 0))[1]:
            stock_shapes.setdefault(f"{role}_slot{slot}", []).append(tuple((c[0], c[2]) for c in corners))

    def scaled(tris):
        return [tuple((tuple(x / scale for x in p), uv) for p, uv in t) for t in tris if len({p for p, _ in t}) == 3]
    roles = sorted({material_role(n) for n in set(shapes) | set(stock_shapes)
                    if not same_geometry(scaled(shapes.get(n, [])), scaled(stock_shapes.get(n, [])))})
    files, counts = [], {"rebuilt": {}}
    for role in roles:
        if role not in assembly["parts"]:
            refusals.append(f"triangles use a material of no part ({role})")
            continue
        if assembly["parts"][role].get("morphed") and entry is None:
            refusals.append(f"{role}: triangles added or removed, but the game rebuilds body and head from the shared "
                            "proportion shapes: export with shape keys (Modkit 0.6.48 or later) to edit them")
            continue
        part = assembly["parts"][role]
        try:
            asset, data, _ = part_file(report, assembly, role)
        except FormatError as error:
            refusals.append(str(error))
            continue
        nodes = {f"{role}_{n['index']:03d}": n["index"] for n in part["nodes"]}
        tris, failed = [], False
        for name, triangles in mine.items():
            if material_role(name) != role or failed:
                continue
            default = (common.get(name) or common.get(unsplit_name(name)) or collections.Counter()).most_common(1)
            for t in triangles:
                try:
                    influences = [[(nodes[j], w) for j, w in c["influences"]] for c in t]
                except KeyError:
                    refusals.append(f"{role}: a vertex is weighted to a bone of another part; weight it to this "
                                    "part's bones")
                    failed = True
                    break
                gens = [table[c["slot"]]["generation"] if c["slot"] in table and table[c["slot"]]["part"] == role
                        else None for c in t]
                state = stock_state.get((role, tuple(sorted(gens)))) if None not in gens else None
                # The node whose polygon list drew it in stock (else the nodes that draw its material, most used
                # first): player bodies are drawn node by node, as stock spreads them (character_shapes).
                drawer = stock_node.get((role, tuple(sorted(gens)))) if None not in gens else None
                preferred = [drawer] if drawer is not None else [n for n, _ in material_nodes.get(unsplit_name(name), collections.Counter()).most_common()]
                # Draw order as stock: coplanar layers (a shoe's sole over its upper) rely on it. New triangles
                # come after their material's stock ones.
                order_key = stock_order.get((role, tuple(sorted(gens)))) if None not in gens else None
                order_key = order_key if order_key is not None else material_last.get(unsplit_name(name), 1 << 30) + 0.5
                if state is None:
                    if not default:
                        refusals.append(f"{name}: no stock triangles to take the draw state from")
                        failed = True
                        break
                    state = default[0][0]
                tris.append((state, [(c["position"], c["normal"], c["uv"], inf) for c, inf in zip(t, influences)],
                             [c.get("shapes") for c in t], preferred, order_key))
        if failed:
            continue
        tris = [t[:4] for t in sorted(tris, key=lambda t: t[4])]
        if part.get("morphed"):
            # Proportion shapes: the base part and all seven shape members written with one vertex layout.
            from . import character_shapes
            try:
                written = character_shapes.rebuild_role(report, characters, entry, assembly, role, tris)
            except FormatError as error:
                refusals.append(f"{role}: {error}")
                continue
            files += written
            counts["rebuilt"][role] = [(state, corners) for state, corners, _, _ in tris]
            continue
        tris = [(state, corners) for state, corners, _, _ in tris]
        try:
            # A Ninja file (.nj or BML member) carries a POF0; a model REL (npc_*_data.rel) its relocation list.
            write = chunk_writer.rewrite if data[:4] in (b"NJTL", b"NJCM", b"POF0") else chunk_writer.rewrite_rel
            new = write(data, copy.deepcopy(part["nodes"]), character_gltf.drawn_nodes(part, role), tris, None)
        except FormatError as error:
            refusals.append(f"{role}: {error}")
            continue
        users = [r["name"] for r in characters["records"]
                 if any(p.get("selected_asset") == asset["id"] for p in r["parts"].values())]
        users += [n["name"] for n in characters.get("field_npcs", []) if n["model_asset"] == asset["id"]]
        # Triangle counts without zero-area ones (strip joins in stock lists; editors drop them on import).
        stock_count = sum(len(scaled(v)) for n, v in stock_shapes.items() if material_role(n) == role)
        new_count = sum(1 for _, t in tris if len({c[0] for c in t}) == 3)
        files.append({"part": role, "asset": asset["id"], "asset_name": asset["name"], "data": new, "users": users,
                      "moved": 0, "uvs": 0, "rebuilt": True, "triangles": new_count, "stock_triangles": stock_count})
        counts["rebuilt"][role] = tris
    return files, refusals, counts


def rebuild_check(report, kind, entry, files, counts, scale):
    """Re-read rebuilt parts the way the game draws them: the same triangles (positions, UVs) and weights as the file."""
    import collections
    from . import character_assembly, character_catalog, character_gltf
    overrides = {f["asset"]: f["data"] for f in files}
    if kind == "fld":
        assembly = character_catalog.npc_assembly(report, entry, overrides)
    else:
        assembly = character_assembly.assemble(report, entry, overrides=overrides)
    joints, triangles, _ = character_gltf.collect(assembly)
    node_of = [j["node"]["index"] for j in joints]
    cell = POSITION_TOLERANCE * scale * 4
    for role, wanted in counts["rebuilt"].items():
        got = [t for (r, _), t in triangles if r == role]
        a = [tuple((tuple(x / scale for x in c[0]), c[2]) for c in t) for _, t in wanted if len({c[0] for c in t}) == 3]
        b = [tuple((tuple(x / scale for x in c[0]), c[2]) for c in t) for t in got if len({c[0] for c in t}) == 3]
        if not same_geometry(a, b, uv_tolerance=1 / 256 + 1e-6):
            return [f"self-check: the rebuilt {role} model reads back with different triangles"]
        weights = collections.defaultdict(list)
        for _, t in wanted:
            for p, _, _, inf in t:
                total = sum(w for _, w in inf)
                weights[tuple(round(x / cell) for x in p)].append({n: w / total for n, w in inf})
        for t in got:
            for c in t:
                total = sum(w for _, w in c[4])
                have = {node_of[j]: w / total for j, w in c[4]}
                options = weights.get(tuple(round(x / cell) for x in c[0]), [])
                if options and min(max(abs(have.get(n, 0) - o.get(n, 0)) for n in set(have) | set(o))
                                   for o in options) > 1 / 128:
                    return [f"self-check: the rebuilt {role} model reads back with different bone weights"]
    return []
