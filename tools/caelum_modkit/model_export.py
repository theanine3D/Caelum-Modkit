"""Static glTF 2.0 (.glb) export of GJ/NJ Ninja models with their paired GVM textures.

The model is baked into one mesh in model space: node transforms are applied, skinning and animation are not
kept (animated props: prop_rig exports them on their node skeleton with their motion). One primitive per texture.
Texture N of the model's texture list is image N of the paired GVM. export() writes metres (10 game units per metre, units.py),
the unit every GLB import of the Modkit reads (replacement_asset.read_glb, scene_roundtrip.in_metres), so an exported
model comes back at its own size through Replace Prop / Item Model.
"""
from array import array
import io
import json
import math
import re
import struct
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import bml  # noqa: E402

from .formats import FormatError  # noqa: E402
from . import ninja_reader  # noqa: E402


def texture_names(data):
    if scene_header(data) is not None:
        return scene_texture_names(data)
    for magic, payload in bml.iter_chunks(data):
        if magic in (b"GJTL", b"NJTL"):
            word = "<I" if bml._u32be(payload, 4) > 0xFFFF else ">I"   # little-endian lists: a count like 3 reads 0x03000000
            offset, count = struct.unpack_from(word, payload, 0)[0], struct.unpack_from(word, payload, 4)[0]
            names = []
            for i in range(min(count, 4096)):
                if offset+i*12+4 > len(payload):
                    break
                pointer = struct.unpack_from(word, payload, offset+i*12)[0]
                end = payload.find(b"\0", pointer)
                names.append(payload[pointer:end].decode("latin-1") if 0 <= pointer < end else "")
            return names
    return []


def gvm_names(bank):
    """Texture names from a GVM header, in image order; None where the bank stores no names."""
    if bank[:4] != b"GVMH":
        return []
    header = int.from_bytes(bank[4:8], "little")+8
    flags, count = int.from_bytes(bank[8:10], "big"), int.from_bytes(bank[10:12], "big")
    # Per entry, as gvm_codec.h: u16 id, then name (flag 1), format (2), dimensions (4), global index (8).
    size = 2+(28 if flags & 1 else 0)+(2 if flags & 2 else 0)+(2 if flags & 4 else 0)+(4 if flags & 8 else 0)
    names = []
    for i in range(count):
        at = 12+i*size
        if at+size > header or not flags & 1:
            names.append(None)
        else:
            names.append(bank[at+2:at+30].split(b"\0")[0].decode("latin-1"))
    return names


from .units import EXPORT_METRES as METRES   # file units per game unit in export(): metres, 10 game units each


# GX wrap codes (ninja_reader.Tex.wrap: 0 clamp, 1 repeat, 2 mirror) as glTF sampler codes.
GLTF_WRAP = {0: 33071, 1: 10497, 2: 33648}


def wrap_of(texture):
    return tuple(getattr(texture, 'wrap', (1, 1)))


def sampler_for(samplers, wrap):
    """Index of the glTF sampler for a wrap (S, T), added on first use."""
    entry = {"magFilter": 9729, "minFilter": 9729, "wrapS": GLTF_WRAP.get(wrap[0], 10497), "wrapT": GLTF_WRAP.get(wrap[1], 10497)}
    if entry not in samplers:
        samplers.append(entry)
    return samplers.index(entry)


def material_wrap(wraps, reach):
    """One (S, T) wrap for a material whose faces the game draws with several (a texture command per mesh): per axis,
    the most common wrap of the faces whose UVs leave 0..1 on that axis (clamp, repeat and mirror only differ there),
    else the most common of all faces. wraps: per face (s, t); reach: per face (leaves on S, leaves on T)."""
    if not wraps:
        return (1, 1)
    reach = list(reach) + [(False, False)] * (len(wraps) - len(reach))
    out = []
    for axis in (0, 1):
        needed = [w[axis] for w, r in zip(wraps, reach) if r[axis]]
        pool = needed or [w[axis] for w in wraps]
        out.append(max(set(pool), key=pool.count))
    return tuple(out)


WRAP_NAMES = {0: "clamp", 1: "repeat", 2: "mirror"}
WRAP_SUFFIX = re.compile(r"_(?:clamp|repeat|mirror)_(?:clamp|repeat|mirror)$")


def uv_reach(corners):
    """(leaves 0..1 on S, on T) for a face's corners (position, normal, uv, ...): only there do the wraps differ."""
    uvs = [c[2] for c in corners if c[2] is not None]
    return tuple(any(uv[axis] < -0.01 or uv[axis] > 1.01 for uv in uvs) for axis in (0, 1))


def wrap_index(wraps, wrap, reach):
    """Index of the first of `wraps` that draws a face as `wrap` does, or None. Axes the face stays inside match all."""
    for i, have in enumerate(wraps):
        if all(not r or GLTF_WRAP.get(a, 10497) == GLTF_WRAP.get(b, 10497) for a, b, r in zip(wrap, have, reach)):
            return i
    return None


def split_wraps(first, faces):
    """The wraps the materials of one texture need, so that every face is drawn with the wrap the game gives it (the game
    sets it with each texture command, a glTF material has one). `first` is the wrap of the material that keeps the plain
    name; faces: (wrap, reach) each. A face joins any wrap that looks the same on it, so most textures need only one."""
    wraps, first_needed = [tuple(first)], False
    for wrap, reach in faces:
        index = wrap_index(wraps, wrap, reach)
        if index is None:
            wraps.append(tuple(wrap))
        elif index == 0 and any(reach):
            first_needed = True
    return wraps if first_needed or len(wraps) == 1 else wraps[1:]


def split_name(name, wraps, index):
    """Material name of wraps[index]: the first keeps the plain name, others add their S and T wrap ("_mirror_clamp")."""
    return name if index == 0 else name + "_" + "_".join(WRAP_NAMES.get(w, "repeat") for w in wraps[index])


# The words draw_suffix adds, after a name the Modkit gives (an artist's own "eye_additive" keeps its name).
LOOK_SUFFIX = re.compile(r"^(.*(?:_slot(?:\d+|None)|texture_\d+))"
                         r"((?:_(?:opaque|alpha|additive|multiply|custom|lit|unlit|vertexcolor|materialcolor|envmap|uvmap))+(?:_\d+)?)$")


def unsplit_look(name):
    """(name without wrap and look suffix, name without the wrap suffix only)."""
    plain = WRAP_SUFFIX.sub("", name)
    found = LOOK_SUFFIX.match(plain)
    return (found[1] if found else plain), plain


def unsplit_name(name):
    """The plain name of a split material (files exported before the split have only those)."""
    return unsplit_look(name)[0] if isinstance(name, str) else name


def look_of(render):
    """What makes a face need a material of its own, from its render state (ninja_reader.stamped): (GX source and
    destination factor or None when opaque, lit, vertex colours, environment map). The material colour is not in it: it
    varies by a few steps within most textures, and the most common one is written."""
    if render is None:
        return None
    on, src, dst = render[3:6]
    return (None if blend_class(on, src, dst) == "opaque" else (src, dst), bool(render[1]), bool(render[2]),
            bool(len(render) > 8 and render[8]))


def draw_suffix(look, main):
    """The words that tell a look from the texture's main one: "_additive_unlit"."""
    if look is None or main is None or look == main:
        return ""
    out = []
    if look[0] != main[0]:
        out.append("opaque" if look[0] is None else blend_class(True, *look[0]))
    for at, yes, no in ((1, "lit", "unlit"), (2, "vertexcolor", "materialcolor"), (3, "envmap", "uvmap")):
        if look[at] != main[at]:
            out.append(yes if look[at] else no)
    return "_" + "_".join(out)


def split_draws(faces, first):
    """The materials one texture needs: [(name suffix, wrap, look)]. The game sets blending, lighting and wrap with each
    strip, a glTF material has one of each. faces: (wrap, reach, look) each; first(faces) gives the wrap of the material
    that keeps the plain name. The look most faces have comes first; within a look the wraps split as split_wraps says."""
    from collections import Counter
    order = [look for look, _ in Counter(f[2] for f in faces).most_common()] or [None]
    out, names = [], set()
    for look in order:
        own = [f[:2] for f in faces if f[2] == look]
        wraps = split_wraps(first(own), own)
        base = draw_suffix(look, order[0])
        number = 2
        while look != order[0] and base in names:   # two blends of one class
            base = f"{draw_suffix(look, order[0])}_{number}";number += 1
        names.add(base)
        out += [(split_name(base, wraps, i), wrap, look) for i, wrap in enumerate(wraps)]
    return out


def draw_index(draws, wrap, reach, look):
    """Index of the material (split_draws) that draws a face, or None."""
    own = [i for i, draw in enumerate(draws) if draw[2] == look]
    at = wrap_index([draws[i][1] for i in own], wrap, reach)
    return None if at is None else own[at]


def renders_like(counts, look):
    """The render states (a Counter) with this look, for render_extras; all of them when none has it."""
    from collections import Counter
    return Counter({s: n for s, n in (counts or {}).items() if look_of(s) == look}) or counts


def agrees_with_normals(corners):
    """True when the triangle's winding faces the way its corners' vertex normals point (or it has no normals)."""
    if any(c[1] is None for c in corners):
        return True
    (a, b, c) = (corner[0] for corner in corners)
    u = (b[0] - a[0], b[1] - a[1], b[2] - a[2]);w = (c[0] - a[0], c[1] - a[1], c[2] - a[2])
    face = (u[1] * w[2] - u[2] * w[1], u[2] * w[0] - u[0] * w[2], u[0] * w[1] - u[1] * w[0])
    normal = [sum(corner[1][i] for corner in corners) for i in range(3)]
    return sum(face[i] * normal[i] for i in range(3)) >= 0


# GX blend factors (GXSetBlendMode): 0 zero, 1 one, 2 source / destination colour, 3 its inverse, 4 source alpha,
# 5 inverse source alpha, 6 destination alpha, 7 inverse destination alpha.
GX_FACTORS = ("zero", "one", "colour", "inverse colour", "source alpha", "inverse source alpha", "destination alpha",
              "inverse destination alpha")


def blend_class(on, src, dst):
    """The caelum_render blend name of a GX blend (on, source factor, destination factor), as render_extras writes it
    and scene_replacement.render_commands reads it back."""
    if not on or (src, dst) == (1, 0):
        return "opaque"
    if (src, dst) == (4, 5):
        return "alpha"
    if dst == 1 and src in (1, 4):
        return "additive"
    if (src, dst) in ((0, 2), (2, 0)):
        return "multiply"
    return "custom"


def render_extras(counts):
    """The caelum_render material property from the render states a texture was drawn with (a Counter of
    ninja_reader.stamped tuples): the most common one, and whether others occur. Keys:
      blend: opaque | alpha (source alpha / inverse source alpha) | additive (destination one) | multiply | custom
      blend_src / blend_dst: the GX factor names; lit: shaded by the scene lights and ambient (else full colour);
      vertex_colors: the colour comes from the vertex colours (COLOR_0), else from `colour` (material RGBA 0-1);
      translucent_pass: drawn in the model's second (translucent) list; format: gx or chunk; mixed: other states too.
    The game multiplies the texture by that colour (GX_MODULATE), alpha included."""
    if not counts:
        return None
    state, _ = counts.most_common(1)[0]
    fmt, lit, vcol, on, src, dst, colour, translucent = state[:8]
    env = any(len(s) > 8 and s[8] for s in counts)   # an environment-mapped strip (ninja_reader: strip flag 0x40)
    blend = blend_class(on, src, dst)
    out = {"blend": blend, "blend_src": GX_FACTORS[src], "blend_dst": GX_FACTORS[dst], "lit": bool(lit),
           "vertex_colors": bool(vcol), "translucent_pass": bool(translucent), "format": fmt, "mixed": len(counts) > 1}
    if colour is not None and not vcol:
        out["colour"] = [round(c / 255, 4) for c in colour]
    if env:
        out["env_map"] = True   # UV from the view-space normal: u = 0.5 - 0.5 nx, v = 0.5 - 0.5 ny (blender_material_fix)
    return out


class Groups:
    """Triangles grouped by texture index (None = untextured). orient: turn each triangle to agree with its vertex
    normals (object models drawn without culling, whose authored windings are mixed or reversed)."""
    def __init__(self,cull=True,orient=False):
        self.by_texture = {}
        self.faces = set()
        self.two_sided = 0
        self.cull = cull
        self.orient = orient
        self.turned = 0
        self.renders = {}   # texture number -> Counter of render states (ninja_reader.stamped)

    def add(self, texture, corners):
        """corners: three (position, normal, uv, colour) tuples."""
        if corners[0][0] == corners[1][0] or corners[1][0] == corners[2][0] or corners[0][0] == corners[2][0]:
            return  # Strip joins repeat a position; importers drop such zero-area triangles.
        render = getattr(texture, "render", None)
        if render is not None:
            from collections import Counter
            self.renders.setdefault(int(texture), Counter())[render] += 1
        if self.orient and not agrees_with_normals(corners):
            corners = (corners[0], corners[2], corners[1]);self.turned += 1
        # UVs arrive in GX texture space (ninja_reader), top-down like glTF and image rows: no flip.
        # The same triangle twice (same corners, same winding) adds nothing; the reverse winding is the other side,
        # which the game draws too (for example the lobby ball, drawn culling back then front faces).
        k = min(range(3), key=lambda i: corners[i][0])
        face = (texture, tuple(corners[(k + i) % 3][0] for i in range(3)))
        if face in self.faces:
            return
        if (texture, (face[1][0], face[1][2], face[1][1])) in self.faces:
            self.two_sided += 1   # importers such as Blender keep only one face per set of three vertices
        self.faces.add(face)
        group = self.by_texture.setdefault(texture, {"keys": {}, "vertices": [], "indices": [], "wraps": []})
        group["wraps"].append(wrap_of(texture))   # per face: how the game wraps this face's texture
        group.setdefault("env", []).append(bool(render is not None and len(render) > 8 and render[8]))
        # per face: (GX source, destination factor) when the game blends it (render: format, lit, vertex colours,
        # blend on, source, destination, ...), else None
        group.setdefault("blend", []).append((render[4], render[5]) if render is not None and render[3] else None)
        group.setdefault("reach", []).append(uv_reach(corners))
        group.setdefault("looks", []).append(look_of(render))
        for corner in corners:
            index = group["keys"].get(corner)
            if index is None:
                index = group["keys"][corner] = len(group["vertices"])
                group["vertices"].append(corner)
            group["indices"].append(index)


def scene_header(data):
    return ninja_reader.scene_header(data)


def scene_texture_names(data):
    return ninja_reader.scene_texture_names(data)


def is_little_endian_nj(payload):
    """A big-endian read of node flags like 0x17 gives 0x17000000 when the model is in the PC/Dreamcast byte order."""
    flags = bml._u32be(payload, 0) if len(payload) >= 52 else 0
    return flags > 0xFFFF and flags & 0xFFFF == 0


def nj_to_gamecube(payload):
    """A little-endian NJCM payload in the GameCube layout the readers expect.

    GameCube Ninja is the PC layout with nodes, models and vertex lists swapped in 4-byte units, but polygon lists
    (material, tiny and strip chunks) swapped in 2-byte units. So swap everything by 4 bytes, then walk the nodes
    and redo each model's polygon list by 2 bytes from the original. Strings aren't in NJCM."""
    n = len(payload) // 4 * 4
    out = bytearray(b"".join(payload[i:i+4][::-1] for i in range(0, n, 4)) + payload[n:])
    stack, seen = [0], set()
    while stack:
        ofs = stack.pop()
        if ofs in seen or ofs + 52 > len(out) or len(seen) > 4096:
            continue
        seen.add(ofs)
        model = bml._u32be(out, ofs + 4)
        if model and model + 8 <= len(out):
            start = bml._u32be(out, model + 4)
            pos = start
            while 0 < pos and pos + 2 <= len(payload):
                ch = payload[pos]
                if ch == 0xFF:
                    pos += 2
                    break
                if ch == 0 or ch in bml.CHUNK_BITS:
                    pos += 2
                elif ch in bml.CHUNK_TINY:
                    pos += 4
                elif ch in bml.CHUNK_MATERIAL or ch in bml.CHUNK_STRIP or ch in bml.CHUNK_VOLUME:
                    if pos + 4 > len(payload):
                        break
                    pos += 4 + struct.unpack_from("<H", payload, pos + 2)[0] * 2
                else:
                    break
            pos = min(pos, len(payload)) // 2 * 2
            if start and pos > start:
                region = payload[start:pos]
                out[start:pos] = b"".join(region[i:i+2][::-1] for i in range(0, len(region), 2))
        stack += [v for v in (bml._u32be(out, ofs + 44), bml._u32be(out, ofs + 48)) if v]
    return bytes(out)


def no_geometry_reason(data):
    """Why read_model found nothing, as a sentence for the user."""
    little = meshes = 0
    for magic, payload in bml.iter_chunks(data):
        if magic not in (b"NJCM", b"GJCM") or len(payload) < 52:
            continue
        flags = bml._u32be(payload, 0)
        if flags > 0xFFFF and flags & 0xFFFF == 0:
            little += 1  # node flags are small: a big-endian read of 0x17 as 0x17000000 means little-endian
        stack, seen = [0], set()
        while stack:
            ofs = stack.pop()
            if ofs in seen or ofs + 52 > len(payload) or len(seen) > 4096:
                continue
            seen.add(ofs)
            meshes += bml._u32be(payload, ofs + 4) != 0
            stack += [v for v in (bml._u32be(payload, ofs + 44), bml._u32be(payload, ofs + 48)) if v]
    if little:
        return "This little-endian (PC/Dreamcast layout) Ninja model has no geometry the Modkit can decode"
    if not meshes:
        return "This model has no meshes: only placement or grouping nodes (often named null, posi or matome)"
    return "No geometry could be decoded from this model"


def read_model(data, orient=False):
    """Triangles of a model or scene, read as the game draws it (ninja_reader.py, from the ported draw code).
    orient: object models only: each triangle turned to agree with its vertex normals (card_models: creature and item
    models are drawn with culling off, and their authored windings are mixed or reversed)."""
    groups = Groups(orient=orient)
    if scene_header(data) is not None:
        # TScene render 8011DF64 enables backface culling only with external
        # battle-stage flags (8022940C), absent from an isolated render REL.
        # Lobby assets mix windings; match the two-sided scene GLB materials.
        groups.cull=False
        ninja_reader.read_scene(data, groups.add)
        if not any(g["indices"] for g in groups.by_texture.values()):
            raise FormatError("No geometry could be decoded from this scene")
        return groups
    for magic, payload in bml.iter_chunks(data):
        if magic in (b"GJCM", b"NJCM"):
            if is_little_endian_nj(payload):
                payload = nj_to_gamecube(payload)
            # GJCM files hold GX models; NJCM ones mostly chunk models, told apart per model.
            ninja_reader.read_object(payload, 0, ninja_reader.identity(), groups.add, "gx" if magic == b"GJCM" else None)
    if not any(g["indices"] for g in groups.by_texture.values()):
        raise FormatError(no_geometry_reason(data))
    return groups


def png(image):
    output = io.BytesIO()
    image.save(output, format="PNG")
    return output.getvalue()


def invert_affine(m):
    """Inverse of a row-vector affine 4x4 (3x3 part, then translation row)."""
    a = [row[:3] for row in m[:3]]
    det = (a[0][0] * (a[1][1] * a[2][2] - a[1][2] * a[2][1]) - a[0][1] * (a[1][0] * a[2][2] - a[1][2] * a[2][0])
           + a[0][2] * (a[1][0] * a[2][1] - a[1][1] * a[2][0]))
    if abs(det) < 1e-12:
        raise FormatError("A scene node has a flat (zero) scale")
    inv = [[(a[(j + 1) % 3][(i + 1) % 3] * a[(j + 2) % 3][(i + 2) % 3] - a[(j + 1) % 3][(i + 2) % 3] * a[(j + 2) % 3][(i + 1) % 3]) / det
            for j in range(3)] for i in range(3)]
    t = m[3][:3]
    tt = [-sum(t[k] * inv[k][j] for k in range(3)) for j in range(3)]
    return [inv[0] + [0.0], inv[1] + [0.0], inv[2] + [0.0], tt + [1.0]]


def rest_trs(m):
    """glTF (translation, rotation xyzw, scale) of a row-vector scale * rotation * translation matrix."""
    from .character_motion import quaternion_of
    scale = [math.sqrt(sum(v * v for v in m[i][:3])) for i in range(3)]
    if min(scale) < 1e-12:
        raise FormatError("A scene node has a flat (zero) scale")
    rot = [[m[i][j] / scale[i] for j in range(3)] + [0.0] for i in range(3)] + [[0, 0, 0, 1]]
    return list(m[3][:3]), list(quaternion_of(rot)), scale


def write_glb(groups, textures, name, assembly=None, provenance=None, material_extras=None, unit=1.0):
    """textures: {index: PIL image}. Returns GLB bytes. unit: file units per game unit for the positions."""
    blob = bytearray()
    views, accessors, meshes_primitives, materials, images, gltf_textures = [], [], [], [], [], []

    def view(data, target=None):
        while len(blob) % 4:
            blob.append(0)
        views.append({"buffer": 0, "byteOffset": len(blob), "byteLength": len(data), **({"target": target} if target else {})})
        blob.extend(data)
        return len(views)-1

    def accessor(values, kind, component, fmt, normalized=False, bounds=False, target=34962):
        data = b"".join(struct.pack(fmt, *v) if isinstance(v, tuple) else struct.pack(fmt, v) for v in values)
        entry = {"bufferView": view(data, target), "componentType": component, "count": len(values), "type": kind}
        if normalized:
            entry["normalized"] = True
        if bounds:
            entry["min"] = [min(v[i] for v in values) for i in range(3)]
            entry["max"] = [max(v[i] for v in values) for i in range(3)]
        accessors.append(entry)
        return len(accessors)-1

    material_of, draws_of, image_of = {}, {}, {}   # (texture, index) -> material; texture -> split_draws; -> its image
    samplers = []
    every = groups   # a scene's whole set (scene_parts passes all_groups): materials are shared by its parts
    def primitives(groups):
        meshes_primitives = []
        for texture in sorted(groups.by_texture, key=lambda t: (t is None, t if t is not None else 0)):
            local = groups.by_texture[texture]
            def faces_of(group):
                return list(zip(group.get("wraps") or [], group.get("reach") or [], group.get("looks") or []))
            if texture not in draws_of:
                draws_of[texture] = [("", (1, 1), None)] if texture is None else split_draws(
                    faces_of(every.by_texture.get(texture, local)),
                    lambda own: material_wrap([w for w, _ in own], [r for _, r in own]) if own else wrap_of(texture))
            # The material of each face (a texture drawn in several ways has one per way: split_draws)
            choice = []
            for wrap, reach, look in faces_of(local) if texture is not None else ():
                index = draw_index(draws_of[texture], wrap, reach, look)
                if index is None:   # a face the whole set dropped as another object's double
                    draws = draws_of[texture];index = len(draws)
                    suffix = draw_suffix(look, draws[0][2])
                    if any(d[2] == look for d in draws) or suffix in {d[0] for d in draws}:
                        suffix = split_name(suffix, {1: wrap}, 1)
                    draws.append((suffix, wrap, look))
                choice.append(index)
            for index in sorted(set(choice)) or [0]:
                add_primitive(meshes_primitives, groups, texture, index, material_for(groups, texture, index),
                              wrapped_part(local, choice, index))
        return meshes_primitives

    def wrapped_part(group, choice, index):
        """(vertices, indices) of the group's faces whose material is `index`."""
        if len(set(choice)) < 2:
            return group["vertices"], group["indices"]
        order, out = {}, []
        for face, at in enumerate(choice):
            if at == index:
                out += [order.setdefault(v, len(order)) for v in group["indices"][face * 3:face * 3 + 3]]
        return [group["vertices"][v] for v in order], out

    def material_for(groups, texture, index):
            key = (texture, index)
            if key not in material_of:
                suffix, wrap, look = draws_of[texture][index]
                plain = f"texture_{texture}" if texture is not None else "untextured"
                material = {"name": plain + suffix, "doubleSided": True,
                            "pbrMetallicRoughness": {"metallicFactor": 0.0, "roughnessFactor": 1.0}}
                if assembly is not None:
                    material['extras']={'caelum_texture_index':texture if texture is not None else -1}
                    material['extras'].update((material_extras or {}).get(texture,{}))
                if texture is not None:
                    material.setdefault('extras', {})['caelum_wrap'] = list(wrap)
                    render = render_extras(renders_like(getattr(every, "renders", {}).get(texture) or getattr(groups, "renders", {}).get(texture), look))
                    if render is not None:
                        material['extras']['caelum_render'] = render
                image = textures.get(texture)
                if image is not None:
                    if texture not in image_of:
                        images.append({"bufferView": view(png(image)), "mimeType": "image/png", "name": f"texture_{texture}"})
                        image_of[texture] = len(images)-1
                    gltf_textures.append({"source": image_of[texture], "sampler": sampler_for(samplers, wrap)})
                    material["pbrMetallicRoughness"]["baseColorTexture"] = {"index": len(gltf_textures)-1}
                    if image.mode == "RGBA" and image.getextrema()[3][0] < 255:
                        material["alphaMode"] = "MASK"
                blend = (material.get('extras', {}).get('caelum_render') or {}).get('blend')
                if blend in ("alpha", "additive", "multiply", "custom"):
                    material["alphaMode"] = "BLEND"   # drawn blended in game (caelum_render says how)
                materials.append(material)
                material_of[key] = len(materials)-1
            return material_of[key]

    def add_primitive(meshes_primitives, groups, texture, index, material, part):
            vertices, index_values = part
            if not index_values:
                return
            attributes = {"POSITION": accessor([tuple(float(c)*unit for c in v[0]) for v in vertices], "VEC3", 5126, "<3f", bounds=True)}
            if assembly is not None and all(len(v)==5 for v in vertices):
                attributes["_CAELUM_VERTEX"] = accessor([v[4] for v in vertices], "SCALAR", 5126, "<f")
            if all(v[1] for v in vertices):
                normals = []
                for v in vertices:
                    length = math.sqrt(sum(c*c for c in v[1])) or 1.0
                    normals.append(tuple(float(c)/length for c in v[1]))
                attributes["NORMAL"] = accessor(normals, "VEC3", 5126, "<3f")
            if all(v[2] for v in vertices):
                attributes["TEXCOORD_0"] = accessor([(float(v[2][0]), float(v[2][1])) for v in vertices], "VEC2", 5126, "<2f")
            if assembly is not None:
                # A consistent color layer across scene primitives prevents an
                # editor from replacing colored faces with a missing-layer white.
                attributes["COLOR_0"] = accessor([tuple(c/255 for c in (v[3] or (255,255,255,255))) for v in vertices], "VEC4", 5126, "<4f")
            elif all(v[3] for v in vertices):
                attributes["COLOR_0"] = accessor([tuple(v[3]) for v in vertices], "VEC4", 5121, "<4B", normalized=True)
            owner = getattr(groups, "joint_owner", None)
            if owner is not None:
                # Each vertex follows the Ninja node that draws it (scene_parts.entry_rig); rest positions unchanged.
                joint = [owner.get(tuple(round(float(c), 3) for c in v[0]), 0) for v in vertices]
                attributes["JOINTS_0"] = accessor([(j, 0, 0, 0) for j in joint], "VEC4", 5123, "<4H")
                attributes["WEIGHTS_0"] = accessor([(1.0, 0.0, 0.0, 0.0)] * len(vertices), "VEC4", 5126, "<4f")
            indices = accessor(index_values, "SCALAR", 5125, "<I", target=34963)
            meshes_primitives.append({"attributes": attributes, "indices": indices, "material": material})

    if assembly is None:
        meshes = [{"name": name, "primitives": primitives(groups)}]
        nodes = [{"mesh": 0, "name": name}]
    else:
        meshes, nodes, shared = [], [{"name": name, "children": [], "extras": provenance or {}}], {}
        animated, rigged, skins = [], [], []
        for section in assembly:
            parent = len(nodes)
            nodes[0]["children"].append(parent)
            nodes.append({"name": section["id"], "matrix": [v for row in section["matrix"] for v in row],
                          "extras": section["extras"], "children": []})
            for part in section["parts"]:
                node = {"name": part["id"], "extras": part["extras"]}
                key = part["key"]
                if key not in shared:
                    drawn = primitives(part["groups"])
                    if drawn:
                        shared[key] = len(meshes)
                        meshes.append({"name": f"object_{key:08x}", "primitives": drawn})
                    else:
                        shared[key] = None
                if shared[key] is not None:
                    node["mesh"] = shared[key]
                motion = part.get("motion")
                if motion and shared[key] is not None:
                    # The mesh is baked at the object's rest pose. A pivot node carries the native node transform
                    # (rest TRS, animated by the motion); the mesh node undoes the rest pose, so at rest every world
                    # matrix equals the unanimated export (scene_import.matrix reads the pivot's stored rest).
                    pivot = len(nodes)
                    rest = motion["rest"]
                    t, q, s = rest_trs(rest)
                    nodes[parent]["children"].append(pivot)
                    nodes.append({"name": f"{part['id']} motion", "translation": t, "rotation": q, "scale": s,
                                  "children": [pivot + 1],
                                  "extras": {"caelum_motion_pivot": {"rest": [v for row in rest for v in row]}}})
                    node["matrix"] = [v for row in invert_affine(rest) for v in row]
                    nodes.append(node)
                    animated.append((pivot, part["id"], motion["samples"]))
                    continue
                rig = part.get("rig")
                if rig and shared[key] is not None:
                    # Joints mirror the object's node tree under a "<part> rig" node; the mesh node (unchanged place)
                    # is skinned to them. At rest every joint has its bind pose, so the drawn mesh is the baked one.
                    container = len(nodes)
                    nodes[parent]["children"].append(container)
                    nodes.append({"name": f"{part['id']} rig", "children": [],
                                  "extras": {"caelum_motion_rig": part["id"]}})
                    first = len(nodes)
                    for k, joint in enumerate(rig["joints"]):
                        t, q, s = rest_trs(joint["rest"])
                        nodes.append({"name": f"{part['id']} node {k:02d}", "translation": t, "rotation": q, "scale": s,
                                      "extras": {"caelum_motion_joint": k}})
                        holder = nodes[container] if joint["parent"] is None else nodes[first + joint["parent"]]
                        holder.setdefault("children", []).append(first + k)
                    binds = accessor([tuple(v for row in invert_affine(j["world"]) for v in row) for j in rig["joints"]],
                                     "MAT4", 5126, "<16f", target=None)
                    skins.append({"name": part["id"], "joints": list(range(first, first + len(rig["joints"]))),
                                  "inverseBindMatrices": binds, "skeleton": container})
                    node["skin"] = len(skins) - 1
                    nodes[parent]["children"].append(len(nodes))
                    nodes.append(node)
                    rigged.append((first, part["id"], rig["samples"]))
                    continue
                nodes[parent]["children"].append(len(nodes))
                nodes.append(node)
        if not meshes:
            raise FormatError("The selected scene parts contain no drawable geometry")
    animations = []
    for pivot, label, samples in (animated if assembly is not None else ()):
        times = accessor([s[0] for s in samples], "SCALAR", 5126, "<f", target=None)
        accessors[times]["min"], accessors[times]["max"] = [samples[0][0]], [samples[-1][0]]
        channels, anim_samplers = [], []
        for path, column, kind, fmt in (("translation", 1, "VEC3", "<3f"), ("rotation", 2, "VEC4", "<4f"), ("scale", 3, "VEC3", "<3f")):
            values = [s[column] for s in samples]
            if all(v == values[0] for v in values):
                continue   # a constant track stays in the pivot's rest transform
            anim_samplers.append({"input": times, "output": accessor([tuple(v) for v in values], kind, 5126, fmt, target=None),
                                  "interpolation": "LINEAR"})
            channels.append({"sampler": len(anim_samplers) - 1, "target": {"node": pivot, "path": path}})
        if channels:
            animations.append({"name": label, "channels": channels, "samplers": anim_samplers})
    for first, label, samples in (rigged if assembly is not None else ()):
        times = accessor([s[0] for s in samples], "SCALAR", 5126, "<f", target=None)
        accessors[times]["min"], accessors[times]["max"] = [samples[0][0]], [samples[-1][0]]
        channels, anim_samplers = [], []
        for k in range(len(samples[0][1])):
            for path, column, kind, fmt in (("translation", 0, "VEC3", "<3f"), ("rotation", 1, "VEC4", "<4f"), ("scale", 2, "VEC3", "<3f")):
                values = [s[1][k][column] for s in samples]
                rest = nodes[first + k][path]
                if all(v == values[0] for v in values) and all(abs(a - b) < 1e-6 for a, b in zip(values[0], rest)):
                    continue   # never moves away from its rest value
                anim_samplers.append({"input": times, "output": accessor([tuple(v) for v in values], kind, 5126, fmt, target=None),
                                      "interpolation": "LINEAR"})
                channels.append({"sampler": len(anim_samplers) - 1, "target": {"node": first + k, "path": path}})
        if channels:
            animations.append({"name": label, "channels": channels, "samplers": anim_samplers})
    gltf = {"asset": {"version": "2.0", "generator": "Caelum Modkit"}, "scene": 0, "scenes": [{"nodes": [0]}],
            "nodes": nodes, "meshes": meshes,
            "materials": materials, "accessors": accessors, "bufferViews": views,
            "buffers": [{"byteLength": len(blob)}]}
    if animations:
        gltf["animations"] = animations
    if assembly is not None and skins:
        gltf["skins"] = skins
    if images:
        gltf.update(images=images, textures=gltf_textures, samplers=samplers)
    text = json.dumps(gltf, separators=(",", ":")).encode("utf-8")
    text += b" " * (-len(text) % 4)
    while len(blob) % 4:
        blob.append(0)
    body = struct.pack("<I4s", len(text), b"JSON") + text + struct.pack("<I4s", len(blob), b"BIN\0") + bytes(blob)
    return struct.pack("<4sII", b"glTF", 2, 12+len(body)) + body


def stem(name):
    return name.rsplit("/", 1)[-1].rsplit(".", 1)[0].lower()


# Loaders that pick a GVM not named like the model (archive or model stem -> GVM stem), from the game code.
# PSO3_TBinModel_LoadWithTlsPvm (80297A88) loads bm_map_cyber.bml with map_cyber.gvm, or map_cyber2..10.gvm by
# stage variant; the first is the default. PSO3_EnemyBall_LoadModels (800C197C) pairs fd_obj804_gorl03.gvm.
GAME_BANKS = {"bm_map_cyber": "map_cyber", "fd_obj804_gorl03_dai": "fd_obj804_gorl03"}


_BANKS = {}


def _bank_index(assets):
    """({stem: [GVM banks]}, {parent: [GVM banks]}) in catalog order, built once per asset list and length (a project
    appends its new files to the same list)."""
    key = (id(assets), len(assets))
    index = _BANKS.get(key)
    if index is None or index[0] is not assets:
        by_stem, by_parent = {}, {}
        for a in assets:
            if a["kind"] == "GVM texture bank":
                by_stem.setdefault(stem(a["name"]), []).append(a)
                by_parent.setdefault(a["parent"], []).append(a)
        _BANKS.clear()
        index = _BANKS[key] = (assets, by_stem, by_parent)
    return index[1], index[2]


def candidate_banks(assets, model):
    """(banks, positional): GVM banks to search for a model's textures.

    The game loads a GVM by name and PSO3_TexList_LoadPvmInto (ported in caelum/port/render/z_texlist.c)
    copies its entries into the model's texture list by position, ignoring names. Callers usually name the file
    like the model (robby_cat.nj with robby_cat.gvm, a top-level file). So a bank named like the model, beside it
    or anywhere on the disc, comes first and is bound by position; the rest of the model's archive follows as a
    name-matched fallback for models whose loader picks something else."""
    name = stem(model["name"])
    parent = stem(assets[model["parent"]]["name"]) if model["parent"] is not None else ""
    name = GAME_BANKS.get(parent, GAME_BANKS.get(name, name))
    if model.get("kind") == "Scene render/set REL":
        # Stage_LoadMapGvm: the map's base name plus ".gvm"; map_city00_00n.rel uses map_city00.gvm.
        # Only the city uses the extra _NN REL variant. In n_map_10n.rel
        # and r_map_02n.rel those digits belong to the bank's base name.
        city = re.fullmatch(r"(map_city\d+)_\d+n", name)
        name = city.group(1) if city else name.removesuffix("n")
        # Episode I&II (pso-decomp TScene::load_current_floor): the floor scene table's area name plus ".gvm", one
        # bank per area for all its variants: map_ancient03_03n.rel -> map_ancient03.gvm, map_aancient03_03n.rel ->
        # map_aancient03.gvm. A scene whose own name is a bank (map_lobby_01) keeps it.
        area = re.fullmatch(r"(map_[a-z]+\d*)_\d+", name)
        if area and not _bank_index(assets)[0].get(name):
            name = area.group(1)
    by_stem, by_parent = _bank_index(assets)
    named = list(by_stem.get(name, ()))
    named.sort(key=lambda a: (a["parent"] != model["parent"], a["depth"]))
    siblings = [a for a in by_parent.get(model["parent"], ()) if a not in named] if model["parent"] is not None else []
    return named[:1] + siblings, bool(named)


def export(data, name, banks=(), positional=False, orient=False):
    """GLB bytes and a short report; see textured() for banks and positional, read_model() for orient."""
    groups, textures, report = textured(data, banks, positional, orient=orient)
    if orient:
        report["faces_turned_to_normals"] = groups.turned
    report["units"] = "metres (10 game units per metre)"
    from . import units
    return units.stamp(write_glb(groups, textures, name, unit=METRES)), report


def preview_mesh(groups, textures):
    """The 3D viewport's mesh: shared vertices, faces, and per face its texture index and three UVs."""
    vertices, faces, face_textures, uvs, face_wraps, face_env, normals, face_blend = [], [], [], [], [], [], [], []
    colours, coloured = array("B"), False
    for texture, group in groups.by_texture.items():
        base = len(vertices)
        vertices.extend(v[0] for v in group["vertices"])
        bound = texture if texture in textures else None
        env_list, blend_list, looks = group.get("env", []), group.get("blend", []), group.get("looks", [])
        plain = bytes((255, 255, 255, 255) if bound is not None else (148, 148, 148, 255)) * 3   # grey: no texture
        for i in range(0, len(group["indices"]), 3):
            corner = group["indices"][i:i+3]
            faces.append(tuple(base + c for c in corner))
            face_textures.append(bound)
            face_wraps.append(group.get("wraps", [])[i // 3] if i // 3 < len(group.get("wraps", [])) else (1, 1))
            uvs.append(tuple(group["vertices"][c][2] for c in corner))
            env = bool(i // 3 < len(env_list) and env_list[i // 3])
            face_env.append(env)
            face_blend.append(blend_list[i // 3] if i // 3 < len(blend_list) else None)
            # The vertex colours, where the game multiplies the texture by them (the orange of the lobby pumpkin's grey
            # skin). Not where it takes the material colour: hair models store one the game replaces.
            look = looks[i // 3] if i // 3 < len(looks) else None
            tint = [group["vertices"][c][3] for c in corner] if look is None or look[2] else (None,)
            if None in tint:
                colours.frombytes(plain)
            else:
                coloured = True
                for c in tint:colours.extend(c)
            # environment-mapped faces: the corner normals, so the viewport makes their UVs from the view
            normals.append(tuple(tuple(group["vertices"][c][1] or (0.0, 0.0, 1.0)) for c in corner) if env else None)
    mesh = {"vertices": vertices, "faces": faces, "face_textures": face_textures, "uvs": uvs, "textures": textures, "cull": groups.cull,
            "face_wraps": face_wraps}
    if coloured:
        mesh["face_colours"] = colours   # RGBA bytes of each face's three corners
    if any(face_env):
        mesh["face_env"], mesh["normals"] = face_env, normals
    if any(face_blend):
        mesh["face_blend"] = face_blend   # how the game blends each face (viewports: additive glow, multiply...)
    return mesh


def textured(data, banks=(), positional=False, groups=None, orient=False):
    """(groups, {texture index: PIL image}, report) for a model.

    banks: candidate GVM banks as (label, bytes), the paired one first. positional: bind texture N to the first bank's
    image N, as the game does when it loads that bank for this model; otherwise look texture N up by its texture-list
    name in any bank, falling back to the first bank's image N when the list or that bank has no names.
    groups: geometry already read by the caller (for example a REL NPC's root object), else read from data."""
    groups = groups if groups is not None else read_model(data, orient=orient)
    names = texture_names(data)
    from .textures import image
    from .formats import children
    loaded = []
    for label, bank in banks:
        try:
            loaded.append((label, bank, gvm_names(bank), len(list(children("bank.gvm", bank)))))
        except Exception:
            continue
    textures, sources, missing, empty = {}, {}, [], []
    for index in sorted(t for t in groups.by_texture if t is not None):
        wanted = names[index].lower() if index < len(names) and names[index] else None
        found = None
        if positional and loaded and index < loaded[0][3]:
            found = (loaded[0][0], loaded[0][1], index)
        for label, bank, bank_names, count in ([] if found else loaded):
            if wanted and wanted in [n.lower() for n in bank_names if n]:
                found = (label, bank, [n.lower() if n else None for n in bank_names].index(wanted))
                break
        if found is None and loaded and index < loaded[0][3] and (not wanted or not any(n for n in loaded[0][2])):
            found = (loaded[0][0], loaded[0][1], index)
        if found is None and positional and loaded:
            # LoadPvmInto copies only the bank's entries into a zeroed list: in game this slot has no texture.
            empty.append(names[index] if index < len(names) and names[index] else index)
            continue
        if found is None:
            missing.append(names[index] if index < len(names) and names[index] else index)
            continue
        textures[index] = image(found[1], found[2])
        sources[index] = f"{found[0]}#{found[2]}"
    used = sorted(t for t in groups.by_texture if t is not None)
    triangles = sum(len(g["indices"])//3 for g in groups.by_texture.values())
    report = {"triangles": triangles, "textures_used": used, "textures_embedded": sorted(textures), "texture_list": names,
              "sources": sources, "missing": missing, "empty_in_game": empty, "two_sided": groups.two_sided}
    return groups, textures, report
