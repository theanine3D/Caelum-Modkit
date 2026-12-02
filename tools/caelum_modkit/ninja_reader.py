"""Ninja model and scene geometry, read the way the game draws it.

Every rule here comes from the ported game code in caelum/port (named per function below); where the port calls
code that is still recompiled or reads hardware, the note says what was used instead. The game draws two kinds of
models, both loaded as plain NJCM data (PSO3_NjChunk_LoadAndRelocate, nj_rndb.c, turns GJCM into NJCM too):

- GX models, drawn by PSO3_Nj_DrawObject -> Nj_DrawModelMeshes (ninja_model.c): vertex arrays plus, per mesh,
  material commands (ninja_material.c, ninja_matcmd.c) and a GX display list the GPU reads. .gj files and scenes.
- Chunk models, drawn by PSO3_Nj_DrawObjectEnvMap -> CHNK_MemoryAssert (ninja_state.c, ninja_draw.c; the "env-map"
  names in the port are FLAGGED there as inferred): a vertex chunk list into a shared 32-byte vertex buffer, then a
  polygon list of strips indexing it. Most .nj files.

Output: (position, normal, uv, colour) corners per triangle, handed to an add(texture, corners) callback, positions
in model (or scene) space. UVs are in GX texture space: (0, 0) the top-left texel, as glTF and image rows.

Matrices are row-vector 4x4 lists (bml.py's convention): a point p becomes p * M, and a child's world matrix is
local * parent. Ninja's own matrices are column-vector (v' = M v) with each call post-multiplying the current one,
so a Ninja sequence translate, rotate, scale is S * R * T here.
"""
import math
import struct
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import bml  # noqa: E402

BAMS = 2 * math.pi / 65536


def u8(d, o):
    return d[o] if 0 <= o < len(d) else 0


def u16(d, o):
    return struct.unpack_from(">H", d, o)[0] if 0 <= o and o + 2 <= len(d) else 0


def s16(d, o):
    return struct.unpack_from(">h", d, o)[0] if 0 <= o and o + 2 <= len(d) else 0


def u32(d, o):
    return struct.unpack_from(">I", d, o)[0] if 0 <= o and o + 4 <= len(d) else 0


def f32(d, o):
    return struct.unpack_from(">f", d, o)[0] if 0 <= o and o + 4 <= len(d) else 0.0


# ---- matrices ----

def identity():
    return [[1.0, 0, 0, 0], [0, 1.0, 0, 0], [0, 0, 1.0, 0], [0, 0, 0, 1.0]]


def mul(a, b):
    return [[sum(a[i][k] * b[k][j] for k in range(4)) for j in range(4)] for i in range(4)]


def translation(x, y, z):
    m = identity()
    m[3][0], m[3][1], m[3][2] = x, y, z
    return m


def axis_rotation(axis, angle):
    """Row-vector rotation by a Ninja angle (65536 to a turn) about x (0), y (1) or z (2)."""
    c, s = math.cos(angle * BAMS), math.sin(angle * BAMS)
    if axis == 0:
        return [[1, 0, 0, 0], [0, c, s, 0], [0, -s, c, 0], [0, 0, 0, 1]]
    if axis == 1:
        return [[c, 0, -s, 0], [0, 1, 0, 0], [s, 0, c, 0], [0, 0, 0, 1]]
    return [[c, s, 0, 0], [-s, c, 0, 0], [0, 0, 1, 0], [0, 0, 0, 1]]


def rotation_xyz(x, y, z, zxy):
    """PSO3_Nj_RotateXYZ (ninja.c): the current matrix times Rz, Ry, Rx in that order, or Ry, Rx, Rz with zxy.
    As row vectors the order turns round: x first (Rx * Ry * Rz), or z first (Rz * Rx * Ry)."""
    rx, ry, rz = axis_rotation(0, x), axis_rotation(1, y), axis_rotation(2, z)
    return mul(mul(rz, rx), ry) if zxy else mul(mul(rx, ry), rz)


def quaternion(x, y, z, w):
    """NJ_FN_ROTATE_QUAT (0x80387FC4, port_Nj_RotateQuat -> MTXQuat 0x8031F188, port_MTXQuat): the unit-quaternion
    rotation, row-vector."""
    return [[1 - 2 * (y * y + z * z), 2 * (x * y + z * w), 2 * (x * z - y * w), 0],
            [2 * (x * y - z * w), 1 - 2 * (x * x + z * z), 2 * (y * z + x * w), 0],
            [2 * (x * z + y * w), 2 * (y * z - x * w), 1 - 2 * (x * x + y * y), 0], [0, 0, 0, 1]]


def point(m, p):
    x, y, z = p
    return (x * m[0][0] + y * m[1][0] + z * m[2][0] + m[3][0], x * m[0][1] + y * m[1][1] + z * m[2][1] + m[3][1],
            x * m[0][2] + y * m[1][2] + z * m[2][2] + m[3][2])


def vector(m, n):
    x, y, z = n
    return (x * m[0][0] + y * m[1][0] + z * m[2][0], x * m[0][1] + y * m[1][1] + z * m[2][1],
            x * m[0][2] + y * m[1][2] + z * m[2][2])


# ---- the object tree ----

def walk_object(d, node, parent, draw, depth=0, saved=None, source=None):
    """PSO3_Nj_TransformObjectTree (ninja_model.c), NJS_OBJECT: +0 flags, +4 model, +8 position, +0x14 angles (or the
    quaternion's x, y, z with flag 0x400, w at +0x34), +0x20 scale, +0x2C child, +0x30 sibling. Per node: 0x800 saves
    the current matrix; unless 1, 2 and 4 are all set, translate (unless 1), rotate (unless 2: 0x1000 = the saved
    matrix's 3x3, 0x400 = the quaternion, else the angles, ZXY with 0x20), scale (unless 4); the model is drawn unless
    HIDE (8), the child walked unless BREAK (0x10). draw(model offset, world matrix) is called per drawn model."""
    saved = saved if saved is not None else [identity()]
    seen = 0
    # The first node may sit at offset 0 (a file's root); after it, 0 ends the sibling chain (do-while in the port).
    while (seen == 0 or node) and node + 0x34 <= len(d) and depth < 512 and seen < 65536:
        seen += 1
        if source:source.protect(node, 0x38 if u32(d,node)&0x400 else 0x34, "object")
        flags = u32(d, node)
        if flags & 0x800:
            saved[0] = parent
        m = parent
        if flags & 7 != 7:
            # The port's calls in order; each Ninja call post-multiplies the current matrix, so here each one
            # pre-multiplies (row vectors).
            if not flags & 1:
                m = mul(translation(f32(d, node + 8), f32(d, node + 0xC), f32(d, node + 0x10)), m)
            if not flags & 2:
                if flags & 0x1000:
                    # NJ_FN_SET_ROTATION: the current 3x3 part becomes the saved matrix's; the translation stays.
                    m = [saved[0][0][:3] + [0], saved[0][1][:3] + [0], saved[0][2][:3] + [0], m[3][:]]
                elif flags & 0x400:
                    m = mul(quaternion(f32(d, node + 0x14), f32(d, node + 0x18), f32(d, node + 0x1C), f32(d, node + 0x34)), m)
                else:
                    m = mul(rotation_xyz(*(struct.unpack_from(">i", d, node + o)[0] for o in (0x14, 0x18, 0x1C)), flags & 0x20), m)
            if not flags & 4:
                m = mul([[f32(d, node + 0x20), 0, 0, 0], [0, f32(d, node + 0x24), 0, 0], [0, 0, f32(d, node + 0x28), 0], [0, 0, 0, 1]], m)
        if not flags & 8 and u32(d, node + 4):
            if source:source.node=node
            draw(u32(d, node + 4), m)
        if not flags & 0x10 and u32(d, node + 0x2C):
            walk_object(d, u32(d, node + 0x2C), m, draw, depth + 1, saved, source)
        node = u32(d, node + 0x30)
        depth += 1


# ---- GX models ----

# GX vertex attribute formats: {gx attribute: (count, type, fraction)}; GXInit's defaults (GX_DEFAULT_VAT_LIST,
# 0x8048CD04, gx_sdk.c) are float for every attribute and RGBA8 for colours.
DEFAULT_VAT = {9: (1, 4, 0), 10: (0, 4, 0), 11: (1, 5, 0), 12: (1, 5, 0), 13: (1, 4, 0)}
NJ_GX_ATTR = [0, 9, 10, 11, 12, 13, 14, 15, 16, 17, 18, 19]       # NJ_GX_ATTR_TABLE (0x80494644), from the DOL
NJ_GX_COUNT = [0, 1, 0, 1, 2, 0, 1, 0, 1]                         # NJ_GX_COMP_COUNTS (0x804946C4)
NJ_GX_TYPE = [0, 1, 2, 3, 4, 0, 1, 2, 3, 4, 5]                    # NJ_GX_COMP_TYPES (0x804946E8)
GX_POS, GX_NRM, GX_CLR0, GX_TEX0 = 9, 10, 11, 13


def gx_size(attr, count, kind):
    """Bytes of one value of a GX attribute in a vertex format."""
    if attr == GX_CLR0:
        return {0: 2, 1: 3, 2: 4, 3: 2, 4: 3, 5: 4}.get(kind, 4)
    n = {GX_POS: 2 + count, GX_NRM: 3 if count == 0 else 9, GX_TEX0: 1 + count}.get(attr, 2)
    return n * {0: 1, 1: 1, 2: 2, 3: 2, 4: 4}.get(kind, 4)


def gx_value(d, o, attr, count, kind, frac):
    """One attribute value as the GPU reads it."""
    if attr == GX_CLR0:
        if kind == 5 or kind == 2:
            return (u8(d, o), u8(d, o + 1), u8(d, o + 2), u8(d, o + 3) if kind == 5 else 255)
        if kind == 1:
            return (u8(d, o), u8(d, o + 1), u8(d, o + 2), 255)
        v = u16(d, o)
        if kind == 0:
            return ((v >> 11) * 255 // 31, ((v >> 5) & 63) * 255 // 63, (v & 31) * 255 // 31, 255)
        return tuple(((v >> s) & 15) * 17 for s in (12, 8, 4, 0))
    n = {GX_POS: 2 + count, GX_NRM: 3, GX_TEX0: 1 + count}.get(attr, 2)
    if attr == GX_NRM:
        frac = {1: 6, 3: 14}.get(kind, 0)   # GX fixes the normal's fraction bits by type
    size, code = {0: (1, "B"), 1: (1, "b"), 2: (2, "H"), 3: (2, "h"), 4: (4, "f")}.get(kind, (4, "f"))
    if o + size * n > len(d) or o < 0:
        return None
    values = struct.unpack_from(">" + code * n, d, o)
    if kind != 4:
        values = tuple(v / (1 << frac) for v in values)
    if attr == GX_POS and n == 2:
        values = values + (0.0,)
    if attr == GX_TEX0 and n == 1:
        values = values + (0.0,)
    return values


class Tex(int):
    """A texture number that also carries how the game wraps it: wrap = (s, t) in GX codes (0 clamp, 1 repeat,
    2 mirror). It compares and hashes as the plain number, so callers that only want the number are unaffected.
    GX models: port_Nj_MatTexture (ninja_matcmd.c, 0x8038A2F8 family) passes S = bits 18-19 and T = bits 16-17 of
    the material command to Nj_LoadTexNum. Chunk models: port_Nj_EnvMapTextureCmd (0x80392B8C) uses the texture
    command's bits: S clamp 0x2000 / mirror 0x8000, T clamp 0x1000 / mirror 0x4000, else repeat."""
    wrap = (1, 1)

    def __new__(cls, number, wrap=(1, 1)):
        value = super().__new__(cls, number);value.wrap = tuple(wrap);return value


def chunk_wrap(cmd):
    return (0 if cmd & 0x2000 else 2 if cmd & 0x8000 else 1, 0 if cmd & 0x1000 else 2 if cmd & 0x4000 else 1)


def stamped(texture, render):
    """A copy of the texture number carrying `render`, how the game draws the triangle (it still compares as the number):
    (format, lit, vertex colours, blend on, GX source factor, GX destination factor, material RGBA or None, translucent
    list). From the ported draw code:
      both formats: the TEV stage is GX_MODULATE (texture x rasterised colour, colour and alpha; port_Nj_MatTevStage,
        port_Nj_EnvMapTevTextured) or GX_PASSCLR without a texture;
      GX models: port_Nj_MatChannel - lit unless value bit 0x100, the colour from the vertex with 0x800, else the
        material colour (kind 5, port_Nj_MatColour); the blend word (kind 4, port_Nj_MatBlend): type bits 14-15
        (0 none, 1 blend, 3 subtract), source 11-13, destination 8-10, GX factor codes; meshes of the second list are
        the translucent pass (port_Nj_DrawModelMeshes);
      chunk models: port_Nj_EnvMapChannels - vertex colours (0x23 shape vertices) draw unlit, else lit unless strip
        flag bit 0 (ignore light), from the material colour (odd material chunks, port_Nj_EnvMapColourCmd); blending
        with strip flag 8, factors from the last material chunk (port_Nj_EnvMapBlendCmd, port_Nj_EnvMapBlendState)."""
    if texture is None:
        return None
    copy = Tex(int(texture), texture.wrap)
    copy.render = render
    return copy


class GXState:
    """The GX state a model draw leaves behind: vertex format 0, the vertex descriptor, the arrays, the texture.
    Kept across meshes and models of one draw, as the GPU keeps it."""
    def __init__(self, source=None):
        self.source = source
        self.vat = dict(DEFAULT_VAT)
        self.desc = {}
        self.arrays = {}
        self.texture = None
        self.channel = 0          # kind 2 value (colour channel bits)
        self.blend = 0            # kind 4 blend word
        self.colour = None        # kind 5 material RGBA
        self.translucent = False  # drawing the model's second mesh list

    def render(self):
        kind = (self.blend >> 14) & 3
        return ("gx", not self.channel & 0x100, bool(self.channel & 0x800), kind in (1, 3), (self.blend >> 11) & 7,
                (self.blend >> 8) & 7, self.colour, self.translucent)


def read_gx_model(d, model, m, state, add):
    """PSO3_Nj_DrawModelMeshes (ninja_model.c). Model: +0 vertex arrays, +8 / +0x10 opaque meshes and their u16
    count, +0xC / +0x12 translucent meshes. Both lists are drawn (ApplyMeshMaterial only moves a mesh between the two
    passes). Mesh, 16 bytes: material commands and their count, display list and its size."""
    source = state.source
    if source:source.protect(model, 0x24, "model")
    arrays = u32(d, model)
    if arrays:
        # PSO3_Nj_SetVertexArrays: 16-byte entries {u8 attribute, u8 stride, .., u32 data at +8} until 0xFF.
        a = arrays
        if source:source.protect(a, 1, "array sentinel")
        while a + 16 <= len(d) and d[a] != 0xFF:
            if source:source.protect(a, 16, "array descriptor")
            attr = NJ_GX_ATTR[d[a]] if d[a] < len(NJ_GX_ATTR) else None
            if attr:
                state.arrays[attr] = (u32(d, a + 8), d[a + 1])
            a += 16
            if source:source.protect(a, 1, "array sentinel")
    normal_m = m
    for second, (table, count) in enumerate(((u32(d, model + 8), u16(d, model + 0x10)), (u32(d, model + 0xC), u16(d, model + 0x12)))):
        state.translucent = bool(second)
        if source and count:
            if not table:source.fail("Null scene mesh table")
            source.protect(table, count*16, "mesh table")
        for i in range(count if table else 0):
            mesh = table + i * 16
            if mesh + 16 > len(d):
                break
            materials, n, dl, size = struct.unpack_from(">IIII", d, mesh)
            if source:
                if n>256:source.fail("Scene material list exceeds supported limit")
                source.protect(materials, n*8, "material commands")
                source.model,source.mesh = model,mesh
            for k in range(min(n, 256)):
                apply_material(state, u8(d, materials + k * 8), u32(d, materials + k * 8 + 4))
            render = state.render()
            stamp = lambda t, c, r=render: add(stamped(t, r), c)
            if source:   # the traced triangles (scene_geometry) take the GX state's texture: stamp it for this mesh
                unstamped = state.texture
                state.texture = stamped(unstamped, render)
                read_display_list_sources(d, dl, size, m, normal_m, state, stamp)
                state.texture = unstamped
            else:read_display_list(d, dl, size, m, normal_m, state, stamp)


def apply_material(state, kind, value):
    """The material command handlers (ninja_matcmd.c) that change what geometry the GPU reads."""
    if kind == 0:      # port_Nj_MatVtxAttrFmt: GXSetVtxAttrFmt(format 0, attribute, count, type, fraction)
        attr = NJ_GX_ATTR[(value >> 16) & 0xFF] if (value >> 16) & 0xFF < len(NJ_GX_ATTR) else None
        ci, ti = (value >> 12) & 0xF, (value >> 8) & 0xF
        if attr and ci < len(NJ_GX_COUNT) and ti < len(NJ_GX_TYPE):
            state.vat[attr] = (NJ_GX_COUNT[ci], NJ_GX_TYPE[ti], value & 0xFF)
    elif kind == 1:    # port_Nj_MatVtxDesc: 2 bits per field - none, direct, index8, index16
        state.desc = {attr: (value >> (field * 2)) & 3 for attr, field in ((GX_POS, 1), (GX_NRM, 2), (GX_CLR0, 3), (GX_TEX0, 5))}
    elif kind == 2:    # port_Nj_MatCounts -> port_Nj_MatChannel: lit unless 0x100, colour from the vertex with 0x800
        state.channel = value
    elif kind == 4:    # port_Nj_MatBlend: the blend word
        state.blend = value
    elif kind == 5:    # port_Nj_MatColour: the material colour, RGBA
        state.colour = ((value >> 24) & 0xFF, (value >> 16) & 0xFF, (value >> 8) & 0xFF, value & 0xFF)
    elif kind == 8:    # port_Nj_MatTexture: texture number = the low 13 bits, wrap S bits 18-19, T bits 16-17
        state.texture = Tex(value & 0x1FFF, ((value >> 18) & 3, (value >> 16) & 3))


GX_ORDER = (GX_POS, GX_NRM, GX_CLR0, GX_TEX0)   # the order the GPU reads a vertex's attributes in


def read_display_list(d, start, size, m, normal_m, state, add):
    """A GX display list, as the GPU reads it (the port only passes it on: PSO3_GXCallDisplayList). Commands:
    0x00 nop, 0x08 CP register (5 bytes more), 0x10 XF registers (u16 count - 1, u16 address, the words), 0x20-0x38
    indexed loads (4 bytes), 0x40 call (8 bytes), 0x48 invalidate; 0x80-0xB8 a primitive in vertex format op & 7:
    u16 vertex count, then each vertex's attributes. Quads, triangles, strips and fans make triangles; lines and points
    don't. Other vertex formats than 0 are taken as GXInit left them (the model draw sets only format 0)."""
    end = min(len(d), start + size)
    p = start
    while p < end:
        op = d[p]
        p += 1
        if op == 0x00 or op == 0x48:
            continue
        if op == 0x08:
            p += 5
            continue
        if op == 0x10:
            p += 4 + (u16(d, p) + 1) * 4
            continue
        if op in (0x20, 0x28, 0x30, 0x38):
            p += 4
            continue
        if op == 0x40:
            p += 8
            continue
        if not 0x80 <= op <= 0xBF:
            return  # not a GX command: the rest of this list can't be followed
        prim, fmt = op & 0xF8, op & 7
        vat = state.vat if fmt == 0 else DEFAULT_VAT
        n = u16(d, p)
        p += 2
        corners = []
        for _ in range(n):
            values = {}
            for attr in GX_ORDER:
                mode = state.desc.get(attr, 0)
                if mode == 0:
                    continue
                count, kind, frac = vat.get(attr, DEFAULT_VAT.get(attr, (1, 4, 0)))
                if mode == 1:
                    values[attr] = gx_value(d, p, attr, count, kind, frac)
                    p += gx_size(attr, count, kind)
                else:
                    index = d[p] if mode == 2 and p < len(d) else u16(d, p)
                    p += 1 if mode == 2 else 2
                    if attr in state.arrays:
                        data, stride = state.arrays[attr]
                        values[attr] = gx_value(d, data + index * stride, attr, count, kind, frac)
            position = values.get(GX_POS)
            normal = values.get(GX_NRM)
            uv = values.get(GX_TEX0)
            corners.append(None if position is None else (point(m, position), vector(normal_m, normal) if normal else None,
                                                          uv[:2] if uv else None, values.get(GX_CLR0)))
        emit(prim, corners, state.texture, add)


def read_display_list_sources(d, start, size, m, normal_m, state, add):
    """A GX display list, as the GPU reads it (the port only passes it on: PSO3_GXCallDisplayList). Commands:
    0x00 nop, 0x08 CP register (5 bytes more), 0x10 XF registers (u16 count - 1, u16 address, the words), 0x20-0x38
    indexed loads (4 bytes), 0x40 call (8 bytes), 0x48 invalidate; 0x80-0xB8 a primitive in vertex format op & 7:
    u16 vertex count, then each vertex's attributes. Quads, triangles, strips and fans make triangles; lines and points
    don't. Other vertex formats than 0 are taken as GXInit left them (the model draw sets only format 0)."""
    source = state.source
    if source:source.bounds(start, size)
    end = min(len(d), start + size)
    p = start
    while p < end:
        if source:source.protect(p, 1, "display command")
        op = d[p]
        p += 1
        if op == 0x00 or op == 0x48:
            continue
        if source and op in (0x08,0x10,0x20,0x28,0x30,0x38,0x40):
            source.fail("Display-list state commands/calls need a dedicated source mapping")
        if op == 0x08:
            p += 5
            continue
        if op == 0x10:
            p += 4 + (u16(d, p) + 1) * 4
            continue
        if op in (0x20, 0x28, 0x30, 0x38):
            p += 4
            continue
        if op == 0x40:
            p += 8
            continue
        if not 0x80 <= op <= 0xBF:
            if source:source.fail("Unsupported GX command")
            return  # not a GX command: the rest of this list can't be followed
        prim, fmt = op & 0xF8, op & 7
        vat = state.vat if fmt == 0 else DEFAULT_VAT
        if source:
            if p+2>end:source.fail("Truncated GX primitive")
            source.protect(p, 2, "primitive count")
        n = u16(d, p)
        p += 2
        corners = []
        for _ in range(n):
            values = {}
            refs = {} if source else None
            for attr in GX_ORDER:
                mode = state.desc.get(attr, 0)
                if mode == 0:
                    continue
                count, kind, frac = vat.get(attr, DEFAULT_VAT.get(attr, (1, 4, 0)))
                width = gx_size(attr, count, kind) if source or mode==1 else 0
                if mode == 1:
                    if source:
                        if p+width>end:source.fail("Truncated direct GX attribute")
                        refs[attr] = source.attribute(p,attr,count,kind,frac,mode,p,None)
                    values[attr] = gx_value(d, p, attr, count, kind, frac)
                    p += width
                else:
                    slot=p;index_width=1 if mode==2 else 2
                    if source:
                        if p+index_width>end:source.fail("Truncated GX attribute index")
                        source.protect(p,index_width,"attribute index")
                        if attr not in state.arrays:source.fail("GX attribute has no source array")
                    index = d[p] if mode == 2 and p < len(d) else u16(d, p)
                    p += index_width
                    if attr in state.arrays:
                        data, stride = state.arrays[attr]
                        if source:
                            if stride<width:source.fail("Overlapping GX array stride")
                            refs[attr] = source.attribute(data+index*stride,attr,count,kind,frac,mode,slot,index)
                        values[attr] = gx_value(d, data + index * stride, attr, count, kind, frac)
            position = values.get(GX_POS)
            normal = values.get(GX_NRM)
            uv = values.get(GX_TEX0)
            corners.append(None if position is None else (point(m, position), vector(normal_m, normal) if normal else None,
                                                          uv[:2] if uv else None, values.get(GX_CLR0)))
            if source and corners[-1] is not None:corners[-1] += (refs,)
        if source:
            def traced(texture, triangle):
                add(texture, tuple(c[:4] for c in triangle))
                source.triangle(texture, triangle, m)
            emit(prim, corners, state.texture, traced)
        else:emit(prim, corners, state.texture, add)


def emit(prim, corners, texture, add):
    """Triangles of a primitive in GX's own vertex order, the same for GX and chunk models since both end in GXBegin
    strips. Checked with back-face culling: robby_cat (chunk) and fd_obj804_gorl03_dai (GX) both show their outsides
    this way and their insides reversed. (The old .gj reader reversed every triangle, so culled GX models and scenes
    showed their insides.)"""
    def tri(a, b, c):
        if None not in (corners[a], corners[b], corners[c]):
            add(texture, (corners[a], corners[b], corners[c]))
    n = len(corners)
    if prim == 0x90:          # triangles
        for k in range(0, n - 2, 3):
            tri(k, k + 1, k + 2)
    elif prim == 0x98:        # strip: odd triangles flip to keep one winding
        for k in range(n - 2):
            tri(k, k + 1, k + 2) if k % 2 == 0 else tri(k + 1, k, k + 2)
    elif prim == 0xA0:        # fan
        for k in range(1, n - 1):
            tri(0, k, k + 1)
    elif prim == 0x80:        # quads
        for k in range(0, n - 3, 4):
            tri(k, k + 1, k + 2)
            tri(k, k + 2, k + 3)


# ---- chunk models ----

class ChunkState:
    """The env-map vertex buffer (NJ_ENVMAP_BUFFER: 32-byte vertices, shared by every model of one draw, so weighted
    vertices add up across nodes) and the cached polygon lists (types 4 / 5)."""
    def __init__(self, skin=False):
        self.vertices = {}
        self.cached = {}
        # With skin: per buffer slot, the ((joint, weight), ...) that made it, kept with the same set/add rules as
        # the positions; `joint` is whatever the caller sets before each node's model. Corners then carry it as a
        # fifth element. Off for previews.
        self.skin = {} if skin else None
        self.joint = None
        # Also with skin, the native origin of every drawn vertex: a slot "generation" starts whenever a vertex chunk
        # writes the slot fresh (0x29 / 0x2A / 0x23, or 0x2C without accumulation) and collects the native vertex
        # records that built it (payload offset, chunk type, joint matrix, weight); later adds join it. Corners carry
        # (generation, uv offset, uv scale) as a sixth element, so an edit can be written back to the native bytes.
        self.origin = {}
        self.generations = []
        # Also with skin, the polygon-list state each triangle is drawn with, as raw command bytes (the last texture
        # command, the last material chunk of each type, the strip command and flags), so a writer can draw a
        # triangle again exactly as the stock list did (chunk_writer). `drawn_state` is read by the add callback.
        self.poly_tex = None
        self.poly_mats = {}
        self.poly_strip = None
        # the render state of the polygon list (stamped(): the last material chunk's blend bits and colour)
        self.blend = 0
        self.colour = None

    def drawn_state(self):
        # Material chunks in the order they were last set: each carries the blend mode in its high byte and the last
        # one sent wins (the Scientist's crest is additive, 0x21xx, after other materials set 0x25xx).
        return (self.poly_tex, tuple(self.poly_mats.items()), self.poly_strip)

    def _start(self, slot, record):
        if self.skin is not None:
            self.origin[slot] = len(self.generations)
            self.generations.append([record])

    def _add(self, slot, record):
        if self.skin is not None:
            self.generations[self.origin[slot]].append(record)


def read_chunk_model(d, model, m, state, add):
    """CHNK_MemoryAssert (ninja_state.c): model +0 vertex chunks into the buffer, +4 the polygon list drawn from it."""
    if u32(d, model):
        read_vertex_chunks(d, u32(d, model), m, state)
    if u32(d, model + 4):
        read_polygons(d, u32(d, model + 4), state, add, 0)


def read_vertex_chunks(d, p, m, state):
    """NJ_FN_ENVMAP_VERTICES (0x80393650, port_Nj_EnvMapVertices): u32 head = type (low byte), flags (next byte),
    size in words (high half); u32 = count (high half), first buffer index (low half); the data. Until type 0xFF.
      0x29: {position, normal} per vertex (24 bytes), through the current matrix (port_Nj_EnvMapXformPN).
      0x2C: weighted {position, normal, s16 weight / 256, u16 index} (28 bytes) into buffer first + index, set or,
            when the flags (without bit 0x80) are non-zero, added (port_Nj_EnvMapXformWeighted).
      0x2A: {position, normal, colour} (28 bytes) through the current matrix (port_Nj_EnvMapXformCalc).
      0x23: {position, ARGB} (16 bytes), drawn with colour strips (NJ_FN_ENVMAP_SHAPE). Other types: nothing."""
    for _ in range(4096):
        head = u32(d, p)
        kind = head & 0xFF
        if kind == 0xFF or p + 8 > len(d):
            return
        words, w1 = head >> 16, u32(d, p + 4)
        count, first = w1 >> 16, w1 & 0xFFFF
        data = p + 8
        if kind in (0x29, 0x2A):
            step = 0x18 if kind == 0x29 else 0x1C
            for i in range(count):
                v = data + i * step
                position = (f32(d, v), f32(d, v + 4), f32(d, v + 8))
                normal = (f32(d, v + 12), f32(d, v + 16), f32(d, v + 20))
                state.vertices[first + i] = (point(m, position), vector(m, normal))
                if state.skin is not None:
                    state.skin[first + i] = ((state.joint, 1.0),)
                    state._start(first + i, (v, kind, m, 1.0))
        elif kind == 0x23:
            # NJ_FN_ENVMAP_SHAPE (0x80394108, port_mkn_80394108 in render/zz_modkit_ninja.c): {position, u32 ARGB} (16 bytes),
            # the position through Nj_CalcPoint, the colour kept at +0x18 for the colour strips, a constant normal.
            for i in range(count):
                v = data + i * 0x10
                argb = u32(d, v + 12)
                colour = ((argb >> 16) & 0xFF, (argb >> 8) & 0xFF, argb & 0xFF, argb >> 24)
                state.vertices[first + i] = (point(m, (f32(d, v), f32(d, v + 4), f32(d, v + 8))), (0.0, 1.0, 0.0), colour)
                if state.skin is not None:
                    state.skin[first + i] = ((state.joint, 1.0),)
                    state._start(first + i, (v, kind, m, 1.0))
        elif kind == 0x2C:
            accumulate = (head >> 8) & 0xFF & ~0x80
            for i in range(count):
                v = data + i * 0x1C
                position = point(m, (f32(d, v), f32(d, v + 4), f32(d, v + 8)))
                normal = vector(m, (f32(d, v + 12), f32(d, v + 16), f32(d, v + 20)))
                weight, index = s16(d, v + 0x18) / 256.0, first + u16(d, v + 0x1A)
                old = state.vertices.get(index) if accumulate else None
                if state.skin is not None:
                    state.skin[index] = (state.skin.get(index, ()) if old is not None else ()) + ((state.joint, weight),)
                    (state._add if old is not None and index in state.origin else state._start)(index, (v, kind, m, weight))
                if old is None:
                    state.vertices[index] = (tuple(c * weight for c in position), tuple(c * weight for c in normal))
                else:
                    state.vertices[index] = (tuple(a + c * weight for a, c in zip(old[0], position)),
                                             tuple(a + c * weight for a, c in zip(old[1], normal)))
        p = data + (words - 1) * 4


def read_polygons(d, p, state, add, depth, texture=None):
    """NJ_FN_ENVMAP_POLYGONS (0x803931AC, port_Nj_EnvMapPolygons): s16 commands until 0xFF, low byte the type.
      < 8: 4 caches the list here in slot (cmd >> 8) and ENDS the walk; 5 draws the cached list of that slot.
      8-0xF: the next s16 is the texture (low 13 bits, port_Nj_EnvMapTextureCmd).
      0x10-0x3F: s16 n, then n s16 of material data.
      0x40 and up: u16 size, s16 strip flags (bits 0-13 strips, 14-15 extra s16 per vertex), the strips; the walk
        goes on size - 1 s16 past the flags. Drawn: 0x40 (no UV), 0x41 (s16 UV, 8 fraction bits), 0x42 (12 bits);
        0x43 and up are not drawn. A strip: s16 count (the sign is not used), per vertex an s16 buffer index (and
        the UV pair). Strips are GX triangle strips (port_Nj_EnvMapStrips*, Nj_DrawIndexedStrips)."""
    if depth > 8:
        return texture
    for _ in range(65536):
        if p + 2 > len(d):
            return texture
        cmd = s16(d, p)
        p += 2
        if cmd == 0xFF:
            return texture
        kind = cmd & 0xFF
        if kind < 8:
            slot = (cmd >> 8) & 0xFF
            if kind == 1:   # port_Nj_EnvMapBlendCmd
                state.blend = cmd & 0x3F00
            if kind == 4:
                state.cached[slot] = p
                return texture
            if kind == 5 and slot in state.cached:
                texture = read_polygons(d, state.cached[slot], state, add, depth + 1, texture)
            continue
        if kind < 0x10:
            texture = Tex(s16(d, p) & 0x1FFF, chunk_wrap(cmd & 0xFFFF))
            if state.skin is not None:
                state.poly_tex = bytes(d[p - 2:p + 2])
            p += 2
            continue
        if kind < 0x40:
            state.blend = cmd & 0x3F00   # port_Nj_EnvMapBlendCmd
            if (kind - 0x10) & 1:        # port_Nj_EnvMapColourCmd: two s16, R = b & 0xFF, G = a >> 8, B = a & 0xFF, A = b >> 8
                a, b = u16(d, p + 2), u16(d, p + 4)
                state.colour = (b & 0xFF, a >> 8, a & 0xFF, b >> 8)
            if state.skin is not None:
                state.poly_mats.pop(kind, None)   # keep recency order (drawn_state)
                state.poly_mats[kind] = bytes(d[p - 2:p + 2 + s16(d, p) * 2])
            p += 2 + s16(d, p) * 2
            continue
        size, sflags = u16(d, p), s16(d, p + 2) & 0xFFFF
        if state.skin is not None:
            state.poly_strip = (cmd & 0xFFFF, sflags & 0xC000)
        body = p + 4
        p = body + (size - 1) * 2
        if kind > 0x42:
            continue
        uv_scale = {0x41: 256.0, 0x42: 4096.0}.get(kind)
        extra = ((sflags >> 14) & 3) * 2
        q = body
        for _ in range(sflags & 0x3FFF):
            n = abs(s16(d, q))
            q += 2
            corners = []
            for _ in range(n):
                index = s16(d, q)
                q += 2
                uv = uv_at = None
                if uv_scale:
                    uv = (s16(d, q) / uv_scale, s16(d, q + 2) / uv_scale)
                    uv_at = q
                    q += 4
                q += extra
                v = state.vertices.get(index)
                corner = None if v is None else (v[0], v[1], uv, v[2] if len(v) > 2 else None)
                if corner is not None and state.skin is not None:
                    corner += (state.skin.get(index), (state.origin.get(index), uv_at, uv_scale))
                corners.append(corner)
            flags = (cmd >> 8) & 0xFF
            env = bool(flags & 0x40)
            if env:
                # Strip flag 0x40 (Ninja's environment map): the game makes the UVs from the normals,
                # GXSetTexCoordGen(0, MTX2x4, NRM, TEXMTX 0x2A) in port_Nj_EnvMapPolygons, the matrix being
                # translate(0.5, 0.5) x scale(-0.5, -0.5) x the inverse transpose of the modelview (port_Nj_LoadModelMatrix,
                # constants r2-0x1FE8 / -0x1FE4): u = 0.5 - 0.5 nx, v = 0.5 - 0.5 ny with the normal in view space. The
                # strip's own UVs are not used. The UV here is that mapping seen from the front (view = model space),
                # a stand-in for exports; the 3D preview makes it from the view each frame.
                corners = [None if c is None else (c[0], c[1], (0.5 - 0.5 * c[1][0], 0.5 - 0.5 * c[1][1]) if c[1] else c[2],
                                                    *c[3:]) for c in corners]
            vertex_colours = any(c is not None and len(c) > 3 and c[3] is not None for c in corners)
            render = ("chunk", not vertex_colours and not flags & 1, vertex_colours, bool(flags & 8),
                      (state.blend >> 11) & 7, (state.blend >> 8) & 7, None if vertex_colours else state.colour, False, env)
            emit(0x98, corners, stamped(texture, render), add)
    return texture


def is_chunk_model(d, model):
    """Which drawer a model is meant for. The game knows from the call (Nj_DrawObject or Nj_DrawObjectEnvMap); the
    data shows it too: a GX model's +4 is unused (0) and +8 points at its meshes, a chunk model's +4 is its polygon
    list and +0 starts with a vertex chunk (type 0x20-0x32) or the end mark."""
    if u32(d, model + 4) == 0:
        for pointer_at,count_at in ((8,0x10),(0xC,0x12)):
            table,count=u32(d,model+pointer_at),u16(d,model+count_at)
            if table and count and table+count*16<=len(d):return False
    first = u32(d, model)
    return first == 0 or (u32(d, first) & 0xFF) in range(0x20, 0x33) or (u32(d, first) & 0xFF) == 0xFF


def read_object(d, root, base, add, kind=None, source=None):
    """An object tree drawn with its models: kind "gx", "chunk" or None to tell per model."""
    gx, chunk = GXState(source), ChunkState()

    def draw(model, m):
        if source:source.bounds(model, 0x14)
        if model + 0x14 > len(d):
            return
        if kind == "chunk" or (kind is None and is_chunk_model(d, model)):
            if source:source.fail("Chunk geometry is outside the scene GX mapping")
            read_chunk_model(d, model, m, chunk, add)
        else:
            read_gx_model(d, model, m, gx, add)
    walk_object(d, root, base, draw, source=source)


# ---- scenes ----

def scene_header(d):
    """The fmt header of a scene render REL (map_*n.rel): the u32 at size-16 points at it. Pointers are file
    offsets. Header: "fmt2" (or "fmt1"), ?, u16 section count, ?, ?, sections, texture list.
    fmt1 (Episode I&II Pioneer 2, Cave 3, Mine 2, De Rol Le, Vol Opt...): the stage loader (0x8011EDE4, Episode III
    PAL) matches the tag against {"fmt1" -> 0, "fmt2" -> 1} (0x80455540) only to pick the update member
    (0x80455618 + index * 12: 0x8011C0A8 / 0x8011BC84); the draw path 0x8011DF64 calls the same
    PSO3_TScene_DrawMapSections 0x8011DD08 for both, so both share this header and the 0x34-byte sections."""
    if len(d) < 0x40:
        return None
    header = u32(d, len(d) - 16)
    if header + 0x18 > len(d) or d[header:header + 4] not in (b"fmt2", b"fmt1"):
        return None
    return header


def read_scene(d, add, pass_mode=0, sub_scene=0):
    """PSO3_TScene_DrawMapSections (battle1.c) and the two list walkers (fieldobj.c):
    Section, 0x34 bytes: +4 position, +0x10 angles, +0x20 static list, +0x24 animated list, +0x28 / +0x2C their
    counts, +0x30 flags. Bit 0x10000 there is set by the visibility cull each frame (every section is drawn here).
    Flag 0x80000: no transform, the "only flagged" pass decided by the sub-scene (0, 0xF, 0x12: all; else flagged);
    0x100000: translate, rotate (ZXY), flagged entries only; neither: translate, rotate, all entries.
    Entries (PSO3_TScene_DrawStaticModels 16 bytes, flags at +0xC; DrawAnimatedModels 32 bytes, motion at +4, flags at
    +0x1C): skipped without a model, in the "only flagged" pass without flag 0x10000, and by the draw mode
    (r13-0x5380, which Stage_LoadMapGvm resets to 0: mode 0 skips flag 0x100, mode 1 draws only it). With flag 0x200
    the entry's word points at the object pointer (PSO3_GetPtrOrDoubleDeref / Object_GetIndirect). Static objects are
    drawn by Nj_DrawObject, animated ones by Nj_DrawMotion (here in their rest pose): GX models."""
    header = scene_header(d)
    count, sections = u16(d, header + 8), u32(d, header + 0x10)
    for s in range(min(count, 4096)):
        sect = sections + s * 0x34
        if sect + 0x34 > len(d):
            break
        flags = u32(d, sect + 0x30)
        if flags & 0x80000:
            base, only = identity(), sub_scene not in (0, 0xF, 0x12)
        else:
            angles = struct.unpack_from(">iii", d, sect + 0x10)
            base = mul(rotation_xyz(*angles, True), translation(f32(d, sect + 4), f32(d, sect + 8), f32(d, sect + 0xC)))
            only = bool(flags & 0x100000)
        for table, n, stride, flag_at, need_motion in ((u32(d, sect + 0x20), u32(d, sect + 0x28), 0x10, 0xC, False),
                                                        (u32(d, sect + 0x24), u32(d, sect + 0x2C), 0x20, 0x1C, True)):
            # A list may sit at file offset 0 (r_map_02n.rel): in the game the REL's pointers are relocated, so only
            # the count says whether there is one.
            for i in range(min(n, 65536)):
                entry = table + i * stride
                if entry + stride > len(d):
                    break
                ef = u32(d, entry + flag_at)
                if only and not ef & 0x10000:
                    continue
                if not u32(d, entry) or (need_motion and not u32(d, entry + 4)):
                    continue
                if (pass_mode == 0 and ef & 0x100) or (pass_mode == 1 and not ef & 0x100):
                    continue
                obj = u32(d, u32(d, entry)) if ef & 0x200 else u32(d, entry)
                if obj and obj + 0x34 <= len(d):
                    read_object(d, obj, base, add, "gx")


def scene_texture_names(d):
    header = scene_header(d)
    entries, count = u32(d, u32(d, header + 0x14)), u32(d, u32(d, header + 0x14) + 4)
    names = []
    for i in range(min(count, 4096)):
        pointer = u32(d, entries + i * 12)
        names.append(d[pointer:d.find(b"\0", pointer)].decode("ascii", "replace") if 0 < pointer < len(d) else None)
    return names
