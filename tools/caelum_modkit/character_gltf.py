"""Skinned rest-pose glTF (.glb) of an assembled character, from the assembly's native records.

Geometry, joints and weights come from the same walk as character_assembly.preview (body by motion traversal, head /
hair / cap attached at body nodes 58 / 59), reading chunk models with the ported drawer's rules (ninja_reader):
vertex chunks 0x29 / 0x2A / 0x23 belong to their node at weight 1, weighted chunks 0x2C carry s16 / 256 and set or add
per their flags, in draw order, so a buffer slot a later node reuses gets its new weights.

The glTF skin:
- one joint per native node of every part, in native traversal order; part roots are children of their body anchor;
  each joint is its rest world matrix without scale (see export), its inverse bind matrix the inverse of that;
- vertex positions are the rest-pose world positions the game draws (the weighted sum of each influence's matrix times
  its own local vertex). Standard linear skinning reproduces them exactly at rest. Posed, it blends one shared bind
  position, while the game blends each joint's own local vertex: the same at rest, close but not identical in motion;
- weights are normalized per vertex: glTF needs a sum of 1, while some native models store pairs such as 127 + 127
  (/256 = 0.992; the game draws those vertices at that blend). The export report counts them (native_weight_sums_not_one);
- materials keep one namespace per part, the original texture images, and the hair tint as baseColorFactor.

Provenance goes into glTF extras: the appearance record, every part (source asset, hash, instance id), every joint
(part, native index, source node offset, flags) and every material (part, native slot, texture archive entry and hash),
plus the morph sources. Nothing here changes disc or project bytes; this is an export, not an import path.
"""
import hashlib
import io
import json
import math
import struct

from . import ninja_reader as nj
from .formats import FormatError

WEIGHT_TOLERANCE = 1e-3


def invert(m):
    """Inverse of a row-vector affine 4x4 (3x3 part inverted, translation carried)."""
    a = [row[:3] for row in m[:3]]
    det = (a[0][0] * (a[1][1] * a[2][2] - a[1][2] * a[2][1]) - a[0][1] * (a[1][0] * a[2][2] - a[1][2] * a[2][0])
           + a[0][2] * (a[1][0] * a[2][1] - a[1][1] * a[2][0]))
    if abs(det) < 1e-20:
        raise FormatError("Singular joint matrix")
    inv = [[(a[(j + 1) % 3][(i + 1) % 3] * a[(j + 2) % 3][(i + 2) % 3] - a[(j + 1) % 3][(i + 2) % 3] * a[(j + 2) % 3][(i + 1) % 3]) / det
            for j in range(3)] for i in range(3)]
    t = m[3][:3]
    it = [-sum(t[k] * inv[k][j] for k in range(3)) for j in range(3)]
    return [inv[0] + [0.0], inv[1] + [0.0], inv[2] + [0.0], it + [1.0]]


def without_none(value):
    if isinstance(value, dict):
        return {k: without_none(v) for k, v in value.items() if v is not None}
    if isinstance(value, list):
        return [without_none(v) for v in value if v is not None]
    return value


def rigid(m):
    """The rotation and translation of an affine row-vector matrix: its axes orthonormalized (Gram-Schmidt)."""
    rows = []
    for r in range(3):
        v = list(m[r][:3])
        for u in rows:
            d = sum(a * b for a, b in zip(v, u))
            v = [a - d * b for a, b in zip(v, u)]
        length = math.sqrt(sum(a * a for a in v))
        if length < 1e-12:
            raise FormatError("Degenerate joint matrix")
        rows.append([a / length for a in v])
    return [rows[0] + [0.0], rows[1] + [0.0], rows[2] + [0.0], list(m[3][:3]) + [1.0]]


def gltf_matrix(m):
    """glTF wants column-major column-vector matrices: that is our row-vector matrix read row by row."""
    return [float(m[r][c]) for r in range(4) for c in range(4)]


def drawn_nodes(part, role):
    """Per node: whether the drawer runs its model (the same rule collect uses)."""
    out, visible = {}, []
    for node in part["nodes"]:
        parent = node["parent"]
        shown = parent is None or (visible[parent] and not part["nodes"][parent]["flags"] & 0x10)
        visible.append(shown)
        out[node["index"]] = (part.get("motion", role == "body") or shown) and not node["flags"] & 8
    return out


def collect(assembly, origins=None, states=None, draw_nodes=None, renders=None):
    """(joints, triangles): joints in glTF order; triangles as (material key, three corners with influences).
    origins: a dict to receive each part's native vertex generations (ninja_reader ChunkState.generations).
    states: a list to receive, per triangle, the polygon-list state it is drawn with (ChunkState.drawn_state).
    draw_nodes: a list to receive, per triangle, the native index of the node whose polygon list drew it.
    renders: a dict to receive, per material key, a Counter of the render states its triangles are drawn with
    (ninja_reader.stamped; model_export.render_extras makes the caelum_render material property of it)."""
    joints, index_of = [], {}
    for role, part in assembly["parts"].items():
        for node in part["nodes"]:
            index_of[(role, node["index"])] = len(joints)
            joints.append({"role": role, "node": node})
    triangles, materials = [], {}

    def tally(key, slot):
        render = getattr(slot, "render", None)
        if renders is not None and render is not None:
            from collections import Counter
            renders.setdefault(key, Counter())[render] += 1

    for role, part in assembly["parts"].items():
        state = nj.ChunkState(skin=True)
        gx_state = nj.GXState()   # GX models (props, prop_rig): the GX state is kept across the nodes of one draw
        payload = part["payload"]
        gx_vertices = {}

        def add_gx(slot, corners, role=role, gx_state=gx_state, gx_vertices=gx_vertices):
            """A GX model's triangle: every vertex rigid to the node that draws it (GX models carry no weights). The
            vertex identity (_CAELUM_SLOT) is one per distinct (node, corner)."""
            key = (role, slot)
            if key not in materials:
                materials[key] = len(materials)
            tally(key, slot)
            joint = gx_state.joint
            out = []
            for corner in corners:
                generation = gx_vertices.setdefault((joint, corner), len(gx_vertices))
                out.append((corner[0], corner[1], corner[2], corner[3], [(joint, 1.0)], (generation, None, None)))
            triangles.append((key, tuple(out)))
            if states is not None:
                states.append(None)
            if draw_nodes is not None:
                draw_nodes.append(joints[joint]["node"]["index"])

        def add(slot, corners, role=role, state=state):
            key = (role, slot)
            if key not in materials:
                materials[key] = len(materials)
            tally(key, slot)
            triangles.append((key, corners))
            if states is not None:
                states.append(state.drawn_state())
            if draw_nodes is not None:
                draw_nodes.append(joints[state.joint]["node"]["index"])
        visible = []
        for node in part["nodes"]:
            parent = node["parent"]
            drawn = parent is None or (visible[parent] and not part["nodes"][parent]["flags"] & 0x10)
            visible.append(drawn)
            if part.get("motion", role == "body"):
                drawn = True   # motion traversal (Nj_DrawMotionTree): every node, HIDE skips only its own model
            if drawn and not node["flags"] & 8 and node["model_offset"]:
                state.joint = gx_state.joint = index_of[(role, node["index"])]
                if part.get("gx") and not nj.is_chunk_model(payload, node["model_offset"]):
                    nj.read_gx_model(payload, node["model_offset"], node["world_matrix"], gx_state, add_gx)
                else:
                    nj.read_chunk_model(payload, node["model_offset"], node["world_matrix"], state, add)
        if origins is not None:
            origins[role] = state.generations
    return joints, triangles, materials


def material_draws(triangles, materials):
    """({material key: its model_export.split_draws}, [index into them per triangle]). The game sets wrap, blending and
    lighting with each strip, so faces of one texture slot can need several materials. collect's triangles carry their
    own strip's wrap and render state in their key; the slot's first wrap names the plain material."""
    from .model_export import draw_index, look_of, split_draws, uv_reach, wrap_of
    first = {key: wrap_of(key[1]) for key in materials}
    faces, rows = {key: [] for key in materials}, []
    for key, corners in triangles:
        face = (wrap_of(key[1]), uv_reach(corners) if key[1] is not None else (False, False),
                look_of(getattr(key[1], "render", None)))
        rows.append((key, face))
        if len({c[0] for c in corners}) == 3:
            faces[key].append(face)
    draws = {}
    for key in materials:
        # The plain material keeps the wrap of the slot's first texture command (asked for first); another look
        # starts from its own first one.
        asked = iter([first[key]])
        draws[key] = split_draws(faces[key], lambda own: next(asked, own[0][0] if own else first[key]))
    return draws, [draw_index(draws[key], *face) or 0 for key, face in rows]


def triangle_names(triangles, materials):
    """The exported material name of each of collect's triangles."""
    draws, picked = material_draws(triangles, materials)
    return [f"{key[0]}_slot{key[1]}{draws[key][index][0]}" for (key, _), index in zip(triangles, picked)]


def texture_image(report, entry, banks):
    from .catalog import resolve
    from .textures import image
    from .character_assembly import with_baseline, _member_id
    asset = entry["bank_asset"]
    edits = with_baseline(None)
    if edits:
        member = _member_id(report, asset, offset=entry["offset"])
        if member in edits:
            return image(edits[member], 0)   # an edited loose texture (a one-entry bank)
        if asset in edits:
            return image(edits[asset], entry["ordinal"])   # an edited texture bank
    if asset not in banks:
        banks[asset] = resolve(report, asset)
    raw = banks[asset][entry["offset"]:entry["offset"] + entry["size"]]
    if hashlib.sha256(raw).hexdigest() != entry["sha256"]:
        raise FormatError("Character texture source hash changed")
    # The same single-entry bank character_assembly.preview builds for the GVM decoder.
    return image(b"GVMH" + struct.pack("<I", 6) + struct.pack(">3H", 0, 1, 0) + raw, 0)


SHAPE_KEY = "Shape {}"   # glTF morph target names (Blender shape keys) for native proportion shapes 1-6


def shape_positions(assembly):
    """{(part, native vertex generation): drawn rest position} for an assembly (the vertex identity export uses)."""
    out = {}
    for key, corners in collect(assembly)[1]:
        for corner in corners:
            out[(key[0], corner[5][0])] = corner[0]
    return out


def shape_keys(report, recipe):
    """(positions per native shape 0-6, blend weight per shape) for a named appearance. The game's proportion morph
    (80187B8C) draws sum(weight_i * shape_i) over its sector's three shapes (weights sum to 1), so with shape 0 (the
    base parts) as the mesh, shapes 1-6 as morph targets and the weights as the target values, a glTF viewer shows
    the morphed character. Positions are blended in world space here while the game blends node-local positions
    and node offsets, so the shown shape is within a few percent of the game's."""
    from . import character_assembly
    sources = character_assembly.shape_sources(report, recipe)
    shapes = [shape_positions(character_assembly.assemble_shape(report, recipe, s, sources=sources)) for s in range(len(sources))]
    weights = [0.0] * len(shapes)
    for blend in recipe["morph_sources"].get("selected", []):
        weights[blend["shape"]] += float(blend["weight"])
    return shapes, weights


PATH_NODE = "prop_path"   # the parent node a path object's path animations move (prop_rig)


def export(assembly, report, table=None, origins=None, shapes=None, shape_weights=None, motions=None, orient=False, unit=None,
           root_tracks=None):
    """GLB bytes and a report for an assembled character (character_assembly.assemble).

    Vertices are one per native origin (part, slot generation) and UV, with that origin's slot id in the custom
    attribute _CAELUM_SLOT, so an edited file can be written back (character_import). table: a dict to receive, per
    slot id, its part, generation, rest position and UV sites; origins: a dict to receive the generations' records.
    shapes / shape_weights (shape_keys): write native shape 0 as the mesh and shapes 1-6 as morph targets.
    motions: [{'name', 'source': {...}, 'motion': character_motion.decode(...)}] become glTF animations of the body
    joints (character_motion.pose per frame, at 30 frames per second), after a one-key "Rest pose" animation: Blender
    makes the first animation the active action and stashes the others as muted NLA strips, so the model opens in
    its rest pose. Joints are then written as translation + rotation (glTF animates only those).
    unit: file units per game unit; default units.EXPORT_METRES (Blender metres, 10 game units each, 0.7.42). The
    file's provenance records it ("units"), and character_import.parse_glb turns a file back into game units.
    root_tracks: [{'name', 'source', 'samples': [(translation, rotation quaternion) per frame]}] (game units): a node
    PATH_NODE above the skeleton, animated by each track (a path object's flight, prop_rig); it is identity in "Rest
    pose"."""
    from . import units as _units
    unit = _units.EXPORT_METRES if unit is None else unit
    origins = {} if origins is None else origins
    renders = {}
    joints, triangles, materials = collect(assembly, origins, renders=renders)
    if not triangles:
        raise FormatError("No geometry in this character")
    blob = bytearray()
    views, accessors = [], []

    def view(data, target=None):
        while len(blob) % 4:
            blob.append(0)
        views.append({"buffer": 0, "byteOffset": len(blob), "byteLength": len(data), **({"target": target} if target else {})})
        blob.extend(data)
        return len(views) - 1

    def accessor(values, kind, component, fmt, target=34962, bounds=False, normalized=False):
        data = b"".join(struct.pack(fmt, *v) if isinstance(v, (tuple, list)) else struct.pack(fmt, v) for v in values)
        entry = {"bufferView": view(data, target), "componentType": component, "count": len(values), "type": kind}
        if bounds:
            entry["min"] = [min(v[i] for v in values) for i in range(3)]
            entry["max"] = [max(v[i] for v in values) for i in range(3)]
        if normalized:
            entry["normalized"] = True
        accessors.append(entry)
        return len(accessors) - 1

    # Vertices per material: corners with the same position, normal, uv, colour and influences are shared.
    groups = {}
    weight_errors, max_influences, two_sided, seen = 0, 0, 0, set()
    slot_ids, origin_of = {}, {}
    draws, picked = material_draws(triangles, materials)
    for (key, corners), at in zip(triangles, picked):
        group = groups.setdefault((key, at), {"keys": {}, "vertices": [], "indices": []})
        positions = tuple(c[0] for c in corners)
        if len(set(positions)) < 3:
            continue   # strip joins: zero-area, as model_export.Groups drops them
        if orient:   # creature figures: drawn with culling off; face each triangle the way its normals point
            from .model_export import agrees_with_normals
            if not agrees_with_normals(corners):
                corners = (corners[0], corners[2], corners[1]);positions = tuple(c[0] for c in corners)
        k = min(range(3), key=lambda i: positions[i])
        face = (key, tuple(positions[(k + i) % 3] for i in range(3)))
        if face in seen:
            continue
        if (key, (face[1][0], face[1][2], face[1][1])) in seen:
            two_sided += 1
        seen.add(face)
        for corner in corners:
            influences = corner[4]
            if not influences:
                raise FormatError("A drawn vertex has no joint influence")
            total = sum(w for _, w in influences)
            if abs(total - 1.0) > WEIGHT_TOLERANCE:
                weight_errors += 1
            max_influences = max(max_influences, len(influences))
            generation, uv_at, uv_scale = corner[5]
            origin = (key[0], generation)
            if origin not in slot_ids:
                slot_ids[origin] = len(slot_ids);origin_of[slot_ids[origin]] = origin
                if table is not None:
                    table[slot_ids[origin]] = {"part": key[0], "generation": generation, "uvs": {},
                                               "position": shapes[0].get(origin, corner[0]) if shapes else corner[0]}
            ck = (origin, corner[2])
            index = group["keys"].get(ck)
            if index is None:
                index = group["keys"][ck] = len(group["vertices"])
                group["vertices"].append((corner[0], corner[1], corner[2], corner[3], influences, slot_ids[origin]))
            group["indices"].append(index)
            if table is not None and uv_at is not None:
                table[slot_ids[origin]]["uvs"].setdefault(corner[2], set()).add((uv_at, uv_scale))
    sets = max(1, (max_influences + 3) // 4)

    from .model_export import png, renders_like
    banks, images, textures_out, gltf_materials, primitives = {}, [], [], [], []
    samplers = []
    # A split slot's extra materials follow its plain one; one whose faces were all dropped as doubles is left out.
    material_key = [(key, at) for key in sorted(materials, key=materials.get) for at in range(len(draws[key]))
                    if at == 0 or groups.get((key, at), {}).get("indices")]
    image_of = {}
    for key, at in material_key:
        role, slot = key
        part = assembly["parts"][role]
        resource = part["textures"][slot] if slot is not None and 0 <= slot < len(part["textures"]) else None
        rgb = assembly["appearance_source"]["hair_rgb"] if role == "hair" and assembly.get("appearance_source") else (255, 255, 255)
        # ChrModel_DrawEnvMapTinted (801865A0): signed RGB halfwords times the native binary32 1/255.
        k = struct.unpack(">f", bytes.fromhex("3B808081"))[0]
        factor = [struct.unpack(">f", struct.pack(">f", v * k))[0] for v in rgb] + [1.0]
        # Characters are drawn with culling off (Frame_End 800FC81C turns it off; cull-on draws switch it back).
        # A story model's parts (bm_cardplayer_*_parts.bml) mix windings, so viewers must show both sides of them.
        suffix, wrap, look = draws[key][at]   # the wrap is the texture commands' (ninja_reader.Tex)
        material = {"name": f"{role}_slot{slot}{suffix}", "doubleSided": bool(orient or part.get("story_model")),
                    "pbrMetallicRoughness": {"baseColorFactor": factor, "metallicFactor": 0.0, "roughnessFactor": 1.0},
                    "extras": {"part": role, "native_slot": slot, "texture": resource}}
        if slot in part.get("texture_images", {}):
            # Field NPCs: images already decoded from their GVM, bound by position (character_catalog.npc_assembly).
            picture, resource = part["texture_images"][slot]
            material["extras"]["texture"] = resource
        elif resource is not None:
            picture = texture_image(report, resource, banks)
        else:
            picture = None
        material["extras"]["caelum_wrap"] = list(wrap)
        from .model_export import render_extras
        render = render_extras(renders_like(renders.get(key), look))
        if render is not None:
            if role == "hair" and "colour" in render:
                # Hair is drawn in render mode 0x10 (port_Nj_EnvMapColourCmd; Episode I&II draw_colored_hair): the
                # appearance's hair colour replaces the colour stored in the model, alpha included.
                render["colour"], render["colour_set"] = [round(v, 4) for v in factor], True
            material["extras"]["caelum_render"] = render
        if picture is not None:
            if key not in image_of:
                images.append({"bufferView": view(png(picture)), "mimeType": "image/png", "name": resource.get("requested_name") or f"{resource['bank']}#{resource['ordinal']}"})
                image_of[key] = len(images) - 1
            from .model_export import sampler_for
            textures_out.append({"source": image_of[key], "sampler": sampler_for(samplers, wrap)})
            material["pbrMetallicRoughness"]["baseColorTexture"] = {"index": len(textures_out) - 1}
            if picture.mode == "RGBA" and picture.getextrema()[3][0] < 255:
                material["alphaMode"] = "MASK"
        if (material["extras"].get("caelum_render") or {}).get("blend") in ("alpha", "additive", "multiply", "custom"):
            material["alphaMode"] = "BLEND"   # drawn blended in game (caelum_render says how)
        gltf_materials.append(material)
        group = groups.get((key, at))
        if not group or not group["indices"]:
            continue
        vertices = group["vertices"]
        targets = None
        if shapes:
            # Shape keys: shape 0 as the mesh, shapes 1-6 as offsets from it (same vertex identity in every shape).
            base = [shapes[0].get(origin_of[v[5]], v[0]) for v in vertices]
            targets = [{"POSITION": accessor([tuple(float(a - b) * unit for a, b in zip(shape.get(origin_of[v[5]], p), p))
                                              for v, p in zip(vertices, base)], "VEC3", 5126, "<3f", bounds=True)}
                       for shape in shapes[1:]]
            vertices = [(p,) + tuple(v[1:]) for v, p in zip(vertices, base)]
        attributes = {"POSITION": accessor([tuple(float(c) * unit for c in v[0]) for v in vertices], "VEC3", 5126, "<3f", bounds=True)}
        if all(v[1] for v in vertices):
            normals = []
            for v in vertices:
                length = math.sqrt(sum(c * c for c in v[1])) or 1.0
                normals.append(tuple(float(c) / length for c in v[1]))
            attributes["NORMAL"] = accessor(normals, "VEC3", 5126, "<3f")
        if all(v[2] for v in vertices):
            attributes["TEXCOORD_0"] = accessor([(float(v[2][0]), float(v[2][1])) for v in vertices], "VEC2", 5126, "<2f")
        if all(v[3] for v in vertices):
            attributes["COLOR_0"] = accessor([tuple(v[3]) for v in vertices], "VEC4", 5121, "<4B", normalized=True)
        for s in range(sets):
            jw = []
            for v in vertices:
                total = sum(w for _, w in v[4])
                chunk = list(v[4][s * 4:s * 4 + 4]) + [(0, 0.0)] * 4
                jw.append(([j for j, _ in chunk[:4]], [w / total for _, w in chunk[:4]]))
            attributes[f"JOINTS_{s}"] = accessor([j for j, _ in jw], "VEC4", 5123, "<4H")
            attributes[f"WEIGHTS_{s}"] = accessor([w for _, w in jw], "VEC4", 5126, "<4f")
        attributes["_CAELUM_SLOT"] = accessor([float(v[5]) for v in vertices], "SCALAR", 5126, "<f")
        primitives.append({"attributes": attributes, "material": len(gltf_materials) - 1,
                           "indices": accessor(group["indices"], "SCALAR", 5125, "<I", target=34963)})
        if targets:
            primitives[-1]["targets"] = targets

    # Joint nodes: part roots under their body anchor (body roots under the scene root). Each joint is written as its
    # rest world matrix without scale (rigid()), and its local matrix relative to its parent's rigid matrix. Morphed
    # nodes carry non-uniform scale (Kranz's body node 59: 0.9937 / 1 / 1.0044), which editors' bones cannot hold at
    # rest (Blender re-bakes it and the attached hair moved by 5e-4 of the model). The vertex positions are the game's
    # drawn positions either way, and inverse bind = inverse rigid world, so rest skinning stays exact. The native
    # scale is kept in the joint's extras.
    index_of = {(j["role"], j["node"]["index"]): i for i, j in enumerate(joints)}
    parent_of, roots = {}, []
    for i, joint in enumerate(joints):
        node = joint["node"]
        if node["parent"] is not None:
            parent_of[i] = index_of[(joint["role"], node["parent"])]
        elif joint["role"] == "body" or assembly["parts"][joint["role"]].get("attachment_body_node") is None:
            roots.append(i)
        else:
            parent_of[i] = index_of[("body", assembly["parts"][joint["role"]]["attachment_body_node"])]
    rigid_world = [rigid(j["node"]["world_matrix"]) for j in joints]
    if unit != 1.0:
        rigid_world = [m[:3] + [[c * unit for c in m[3][:3]] + [m[3][3]]] for m in rigid_world]
    nodes = []
    from . import bone_names
    named = {role: bone_names.for_part(part["nodes"]) for role, part in assembly["parts"].items() if role in ("body", "model")}
    for i, joint in enumerate(joints):
        node = joint["node"]
        descriptive = named.get(joint["role"])   # the humanoid skeleton: spine, thigh.L, ... (bone_names)
        local = nj.mul(rigid_world[i], invert(rigid_world[parent_of[i]])) if i in parent_of else rigid_world[i]
        scale = [math.sqrt(sum(c * c for c in node["world_matrix"][r][:3])) for r in range(3)]
        nodes.append({"name": descriptive[node["index"]] if descriptive else f"{joint['role']}_{node['index']:03d}", "matrix": gltf_matrix(local),
                      "extras": {"part": joint["role"], "native_index": node["index"], "source_offset": node["offset"],
                                 "flags": node["flags"], "native_world_axis_scale": scale}})
    for i, parent in parent_of.items():
        nodes[parent].setdefault("children", []).append(i)
    animations = []
    if motions:
        from . import character_motion as cm
        rest_trs = []
        for i in range(len(joints)):
            local = nj.mul(rigid_world[i], invert(rigid_world[parent_of[i]])) if i in parent_of else rigid_world[i]
            rest_trs.append(cm.trs(local))
            nodes[i].pop("matrix");nodes[i]["translation"], nodes[i]["rotation"] = [float(c) for c in rest_trs[i][0]], [float(c) for c in rest_trs[i][1]]
        animated = "body" if "body" in assembly["parts"] else "model"   # a named character's body / a field NPC's model
        body = assembly["parts"][animated]
        body_joints = [index_of[(animated, node["index"])] for node in body["nodes"]]
        scaled_joints = set()   # joints some motion scales: every other animation puts them back to scale 1
        def channels_for(name, samples, extras):
            """samples: per frame [per body joint (t, r) or (t, r, s)]; one animation with the channels that differ from
            rest."""
            times = [f / cm.FPS for f in range(len(samples))]
            time_accessor = accessor(times, "SCALAR", 5126, "<f", target=None)
            accessors[time_accessor]["min"], accessors[time_accessor]["max"] = [min(times)], [max(times)]
            samplers, channels = [], []
            for k, joint in enumerate(body_joints):
                for path, part, fmt, kind in (("translation", 0, "<3f", "VEC3"), ("rotation", 1, "<4f", "VEC4")):
                    values = [frame[k][part] for frame in samples]
                    if len(samples) > 1 and all(max(abs(a - b) for a, b in zip(v, rest_trs[joint][part])) < 1e-6 for v in values):
                        continue
                    samplers.append({"input": time_accessor, "interpolation": "LINEAR",
                                     "output": accessor([tuple(float(c) for c in v) for v in values], kind, 5126, fmt, target=None)})
                    channels.append({"sampler": len(samplers) - 1, "target": {"node": joint, "path": path}})
                if k in scaled_joints:
                    values = [frame[k][2] for frame in samples] if len(samples[0][k]) > 2 else [(1.0, 1.0, 1.0)]
                    if all(max(abs(c - 1.0) for c in v) < 1e-6 for v in values):
                        values = [(1.0, 1.0, 1.0)]
                    when = time_accessor
                    if len(values) != len(samples):   # one key: scale 1 throughout
                        when = accessor([0.0], "SCALAR", 5126, "<f", target=None)
                        accessors[when]["min"], accessors[when]["max"] = [0.0], [0.0]
                    samplers.append({"input": when, "interpolation": "LINEAR",
                                     "output": accessor([tuple(float(c) for c in v) for v in values], "VEC3", 5126, "<3f", target=None)})
                    channels.append({"sampler": len(samplers) - 1, "target": {"node": joint, "path": "scale"}})
            animations.append({"name": name, "samplers": samplers, "channels": channels, "extras": extras})
        # Motions that scale parts are written with scale channels and the game's own local transforms (scaled_locals);
        # all others as before, rigid (rigid_locals).
        scaled_samples, frames_at_rest = {}, None
        for at, item in enumerate(motions):
            motion = item["motion"]
            if cm.scales(body["payload"], body["nodes"], motion):
                frames_at_rest = frames_at_rest or cm.rest_frames(body["nodes"])
                scaled_samples[at] = [[(tuple(c * unit for c in t), q, s) for t, q, s in
                                       cm.scaled_locals(body["payload"], body["nodes"], motion, frame, frames_at_rest)]
                                      for frame in range(max(1, motion["frames"]))]
                scaled_joints |= {k for frame in scaled_samples[at] for k, v in enumerate(frame)
                                  if max(abs(c - 1.0) for c in v[2]) > 1e-6}
        animations_rest = [[rest_trs[j] for j in body_joints]]
        channels_for("Rest pose", animations_rest, {"caelum_motion": None})
        for at, item in enumerate(motions):
            motion = item["motion"];samples = []
            if at in scaled_samples:
                channels_for(item["name"], scaled_samples[at], {"caelum_motion": item.get("source"), "caelum_scale": True})
                continue
            for frame in range(max(1, motion["frames"])):
                # each body joint's rigid local (as the rest joints above), from the game's node transform
                samples.append([(tuple(c * unit for c in t), q) for t, q in cm.rigid_locals(body["payload"], body["nodes"], motion, frame)])
            channels_for(item["name"], samples, {"caelum_motion": item.get("source")})
    skeleton_root = roots[0]
    if root_tracks:
        from . import character_motion as cm
        path_node = len(nodes)
        nodes.append({"name": PATH_NODE, "children": list(roots), "extras": {"caelum_path_node": True}})
        roots = [path_node]
        def path_animation(name, samples, extras):
            times = [f / cm.FPS for f in range(len(samples))]
            time_accessor = accessor(times, "SCALAR", 5126, "<f", target=None)
            accessors[time_accessor]["min"], accessors[time_accessor]["max"] = [min(times)], [max(times)]
            out_t = accessor([tuple(float(c) * unit for c in t) for t, _ in samples], "VEC3", 5126, "<3f", target=None)
            out_r = accessor([tuple(float(c) for c in q) for _, q in samples], "VEC4", 5126, "<4f", target=None)
            return {"name": name, "samplers": [{"input": time_accessor, "interpolation": "LINEAR", "output": out_t},
                                               {"input": time_accessor, "interpolation": "LINEAR", "output": out_r}],
                    "channels": [{"sampler": 0, "target": {"node": path_node, "path": "translation"}},
                                 {"sampler": 1, "target": {"node": path_node, "path": "rotation"}}], "extras": extras}
        rest = path_animation("Rest pose", [((0.0, 0.0, 0.0), (0.0, 0.0, 0.0, 1.0))], {"caelum_motion": None})
        if animations:   # the joints' Rest pose also puts the path node home
            base = len(animations[0]["samplers"])
            animations[0]["samplers"] += rest["samplers"]
            animations[0]["channels"] += [dict(c, sampler=c["sampler"] + base) for c in rest["channels"]]
        else:
            animations.append(rest)
        for track in root_tracks:
            animations.append(path_animation(track["name"], track["samples"], {"caelum_path": track.get("source")}))
    inverse_bind = accessor([gltf_matrix(invert(m)) for m in rigid_world], "MAT4", 5126, "<16f", target=None)
    name = assembly["identity"]["name"] or "character"
    mesh_node = len(nodes)
    nodes.append({"name": name, "mesh": 0, "skin": 0})   # extras added below
    identity = assembly["identity"]
    parts_extras = {role: {"instance_id": part["instance_id"], "source_asset": part["source_asset"],
                           "source_sha256": part["source_sha256"], "attachment_body_node": part["attachment_body_node"],
                           "skin_records": len(part["skin_records"])} for role, part in assembly["parts"].items()}
    source = assembly.get("appearance_source") or {}
    provenance = {"appearance": identity,
                                 "appearance_source": {"asset_id": source["asset_id"], "offset": source["offset"],
                                                       "serialized_visual": source["serialized_visual"].hex()} if source else None,
                                 "parts": parts_extras, "morph_sources": assembly.get("morph_sources"),
                  "pose": "rest", "scope": "Character import accepts texture edits (character_import.py)"}
    provenance["units"] = {"file_units_per_game_unit": unit, "game_units_per_metre": round(1 / unit, 6)}
    from .character_assembly import with_baseline, edit_stamp
    stamp = edit_stamp(with_baseline(None))
    if stamp:
        # Exported with the project's edits: an import compares against this same state (character_import.plan).
        provenance["project_edits"] = stamp
    if shapes:
        provenance["shape_keys"] = {"names": [SHAPE_KEY.format(s) for s in range(1, len(shapes))],
                                    "base": "native shape 0 (the base parts)", "weights": list(shape_weights or [])}
    # The same provenance on the asset, the scene and the mesh node: Blender drops asset extras but keeps scene and
    # object custom properties, and writes them back when its glTF export has "Custom Properties" on.
    custom = without_none(json.loads(json.dumps(provenance, default=list)))   # Blender custom properties hold no None
    nodes[mesh_node]["extras"] = {"caelum_modkit": custom}
    gltf = {"asset": {"version": "2.0", "generator": "Caelum Modkit (character_gltf)", "extras": provenance},
            "scene": 0, "scenes": [{"nodes": roots + [mesh_node], "extras": {"caelum_modkit": custom}}], "nodes": nodes,
            "skins": [{"joints": list(range(len(joints))), "inverseBindMatrices": inverse_bind, "skeleton": skeleton_root}],
            "meshes": [dict({"name": name, "primitives": primitives},
                            **({"weights": [float(w) for w in (shape_weights or [0.0] * len(shapes))[1:]],
                                "extras": {"targetNames": [SHAPE_KEY.format(s) for s in range(1, len(shapes))]}} if shapes else {}))],
            "materials": gltf_materials,
            "accessors": accessors, "bufferViews": views, "buffers": [{"byteLength": len(blob)}]}
    if images:
        gltf.update(images=images, textures=textures_out, samplers=samplers)
    if animations:
        gltf["animations"] = animations
    text = json.dumps(gltf, separators=(",", ":"), default=list).encode("utf-8")
    text += b" " * (-len(text) % 4)
    while len(blob) % 4:
        blob.append(0)
    body = struct.pack("<I4s", len(text), b"JSON") + text + struct.pack("<I4s", len(blob), b"BIN\0") + bytes(blob)
    report_out = {"triangles": sum(len(g["indices"]) // 3 for g in groups.values()), "joints": len(joints),
                  "materials": len(gltf_materials), "textures": len(images), "max_influences": max_influences,
                  "weight_sets": sets, "native_weight_sums_not_one": weight_errors, "two_sided": two_sided,
                  "animations": max(0, len(animations) - 1)}
    return struct.pack("<4sII", b"glTF", 2, 12 + len(body)) + body, report_out
