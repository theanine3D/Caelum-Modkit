"""A player motion (motion_catalog) evaluated on a character's body, the way the game draws it.

From the ported Ninja motion code (caelum/port/render/ninja.c):
- ``Nj_CMotion_Begin`` 0x80385C38: the motion {u32 per-node table, u32 frame count, u16 type, u16 elements | mode};
  ``Nj_CMotion_SetElements``: each node's row holds n key-list pointers then n counts (n = elements, here position
  and angles), ``Nj_CMotion_Next`` moves to the next row.
- ``Nj_Motion_NodeTransform`` 0x803861A8: per node in draw-tree order (``Nj_DrawMotionTree``), a node with flag 0x40
  takes its own values and uses no row; otherwise position / angles come from their key lists when not empty, else
  from the node; scale from the node. ``node_apply``: translate, rotate (XYZ, or ZXY with node flag 0x20), scale.
- Players draw with the alternative rotation interpolator on (``Nj_MotionRotAltInterpOn`` from
  ``TObjPlayer_Render`` / ``TObjPlayer_DrawMotionWithCallback``): angle keys are {u16 frame, s16 x, y, z}
  (``Nj_InterpAngle3S16`` 0x803855A0); position keys {u32 frame, f32 x, y, z} (``Nj_InterpVec3`` 0x80385254, mode 0).
- ``Nj_KeyPair``: k0 = the last key at or before the frame, k1 the next (the first after the last); t = (frame - f0)
  / (f1 - f0), or frame - f0 when k1 is not later. Positions: k0 + t (k1 - k0) in single precision; angles:
  a0 + t * s16(a1 - a0) (the short way round), truncated to an integer.
"""
import math
import struct

from . import ninja_reader as nj
from .formats import FormatError

FPS = 24.0   # glTF seconds per motion frame: one motion frame per Blender frame at Blender's default 24 per second, so
             # an editor's keys land on whole frames and its re-export samples exactly the motion's frames (the game
             # itself advances each motion by its own table speed, so there is no single native rate)


def _f32(x):
    return struct.unpack('>f', struct.pack('>f', x))[0]


def motion_count(rel):
    """Motions in a motion REL: the entry table {u32 0, u32 motion} runs from the table to the root word."""
    n = len(rel);root = struct.unpack_from('>I', rel, n - 16)[0];table = struct.unpack_from('>I', rel, root)[0]
    if not 0 <= table < root or (root - table) % 8:raise FormatError('Motion REL entry table')
    return (root - table) // 8


def block_order(rel):
    """Motion indices in the order their data blocks sit in the file (the disc's town library: 1, 0, 2, 3)."""
    n = len(rel);root = struct.unpack_from('>I', rel, n - 16)[0];table = struct.unpack_from('>I', rel, root)[0]
    heads = [struct.unpack_from('>I', rel, table + 8 * i + 4)[0] for i in range(motion_count(rel))]
    return sorted(range(len(heads)), key=lambda i: heads[i])


def decode(rel, index=0):
    """{'frames', 'rows': [{'pos': [(frame, (x, y, z))], 'ang': [(frame, (x, y, z))]}]} of motion `index` of a REL
    (a .rlc chunk holds one; PlyMotionNpcTown.cpt four)."""
    n = len(rel)
    slot = struct.unpack_from('>I', rel, n - 16)[0]
    table = struct.unpack_from('>I', rel, slot)[0]
    if not 0 <= index < motion_count(rel):raise FormatError(f'The motion REL has no motion {index}')
    motion = struct.unpack_from('>I', rel, table + 8 * index + 4)[0]
    mdata, frames, kind, elements = struct.unpack_from('>IIHH', rel, motion)
    if kind & ~0x2007 or kind & 0x2004:raise FormatError(f'Unsupported player motion type 0x{kind:X} (position + angles only)')
    count = elements & 0xFF3F;mode = (elements & 0xC0) >> 6
    if mode:raise FormatError(f'Motion interpolation mode {mode} is not the linear one players use')
    if count != (kind & 1) + ((kind >> 1) & 1):raise FormatError('Motion element count does not match its type')
    rows, at = [], mdata
    while at + 8 * count <= motion:
        pointers = struct.unpack_from(f'>{count}I', rel, at);counts = struct.unpack_from(f'>{count}I', rel, at + 4 * count)
        row, k = {'pos': [], 'ang': []}, 0
        if kind & 1:
            row['pos'] = [(struct.unpack_from('>I', rel, pointers[k] + i * 16)[0], struct.unpack_from('>3f', rel, pointers[k] + i * 16 + 4))
                          for i in range(counts[k])];k += 1
        if kind & 2:
            row['ang'] = [(struct.unpack_from('>H', rel, pointers[k] + i * 8)[0], struct.unpack_from('>3h', rel, pointers[k] + i * 8 + 2))
                          for i in range(counts[k])]
        rows.append(row);at += 8 * count
    return {'frames': frames, 'rows': rows, 'type': kind, 'elements': elements}


def _pair(keys, frame):
    """(k0, k1, t) as Nj_KeyPair."""
    whole = int(frame) & 0xFFFFFFFF
    lo, hi = 0, len(keys)
    while hi - lo > 1:
        mid = (lo + hi) >> 1
        if whole < keys[mid][0]:hi = mid
        else:lo = mid
    k0 = keys[lo];k1 = keys[lo + 1] if lo < len(keys) - 1 else keys[0]
    d = k1[0] - k0[0]
    t = _f32(_f32(frame - k0[0]) / d) if d > 0 else _f32(frame - k0[0])
    return k0, k1, t


def position(keys, frame):
    k0, k1, t = _pair(keys, frame)
    return tuple(_f32(a + _f32(t * _f32(b - a))) for a, b in zip(k0[1], k1[1]))


def angles(keys, frame):
    k0, k1, t = _pair(keys, frame)
    out = []
    for a, b in zip(k0[1], k1[1]):
        diff = ((b - a + 0x8000) & 0xFFFF) - 0x8000
        out.append(int(_f32(a + _f32(t * diff))))   # fctiwz: toward zero
    return tuple(out)


def _unsigned_single(v):
    """An unsigned integer to single, as the port's magic-double conversion (0x43300000 00000000)."""
    return _f32(float(v & 0xFFFFFFFF))


def spline(keys, frame):
    """Nj_InterpSpline 0x80385700 (port_Nj_InterpSpline): Catmull-Rom through the keys before, at, after and two after
    the frame (the list wraps), t = (frame - f0) / (f1 - f0) (/ 1 when k1 is not later), singles throughout."""
    n = len(keys)
    whole = int(frame) & 0xFFFFFFFF
    lo, hi = 0, n
    while hi - lo > 1:
        mid = (lo + hi) >> 1
        if whole < keys[mid][0]:hi = mid
        else:lo = mid
    kp, k0, k1, k2 = keys[(lo + n - 1) % n], keys[lo], keys[(lo + 1) % n], keys[(lo + 2) % n]
    d = (k1[0] - k0[0]) & 0xFFFFFFFF
    divisor = _unsigned_single(d) if 0 < d < 0x80000000 else 1.0
    t = _f32(_f32(frame - _unsigned_single(k0[0])) / divisor)
    t2 = _f32(t * t);t3 = _f32(t2 * t);t2x2 = _f32(2.0 * t2)
    wp = _f32(0.5 * _f32(_f32(-t3 + t2x2) - t))
    w0 = _f32(1.0 + _f32(_f32(1.5 * t3) - _f32(2.5 * t2)))
    w1 = _f32(_f32(0.5 * t) + _f32(_f32(-1.5 * t3) + t2x2))
    w2 = _f32(0.5 * _f32(t3 - t2))
    out = []
    for c in range(3):
        a, b = _f32(w2 * k2[1][c]), _f32(w1 * k1[1][c])
        p, q = _f32(wp * kp[1][c]), _f32(w0 * k0[1][c])
        out.append(_f32(a + _f32(b + _f32(p + q))))
    return tuple(out)


def vector(keys, frame, mode=0):
    """A position / scale key list as the motion's interpolation mode reads it (NJ_CMOTION_VEC_FNS 0x804925A0):
    0 Nj_InterpVec3 (linear), 1 Nj_InterpSpline, 2 Nj_InterpVec2 (x, y; z = 0)."""
    if mode == 1:return spline(keys, frame)
    value = position(keys, frame)
    return (value[0], value[1], 0.0) if mode == 2 else value


def quaternion_key(keys, frame):
    """Nj_InterpQuat 0x803851F4 + Nj_QuatLerp 0x80387490 (port_Nj_InterpQuat / port_Nj_QuatLerp): keys {u32 frame, f32 w,
    x, y, z}; k0 / k1 / t as Nj_KeyPair; dst = normalize((1 - t) a + t b), b negated when a.b <= 0; singles. Returns
    the Ninja quaternion (w, x, y, z)."""
    k0, k1, t = _pair(keys, frame)
    a, b = k0[1], k1[1]
    s = _f32(1.0 - t)
    dot = _f32(_f32(a[3] * b[3]) + _f32(_f32(a[2] * b[2]) + _f32(_f32(a[0] * b[0]) + _f32(a[1] * b[1]))))
    q = [_f32(_f32(x * s) + _f32(y * t)) if dot > 0 else _f32(_f32(x * s) - _f32(y * t)) for x, y in zip(a, b)]
    n = _f32(_f32(q[3] * q[3]) + _f32(_f32(q[2] * q[2]) + _f32(_f32(q[0] * q[0]) + _f32(q[1] * q[1]))))
    if n > 0:n = _f32(math.sqrt(n))   # frsqrte + three Newton steps in double, times n, rounded to single
    inv = _f32(1.0 / n) if n else float('inf')
    return tuple(_f32(c * inv) for c in q)


def quaternion_rotation(q):
    """3x3 row-vector rotation of a Ninja quaternion (w, x, y, z), as MTXQuat 0x8031F188 (port_MTXQuat) builds it with
    s = 2 / |q|^2 (transposed to the row-vector form ninja_reader uses)."""
    w, x, y, z = q
    n = x * x + y * y + z * z + w * w
    s = 2.0 / n if n else 0.0
    return [[1 - (y * y + z * z) * s, (x * y + z * w) * s, (x * z - y * w) * s],
            [(x * y - z * w) * s, 1 - (x * x + z * z) * s, (y * z + x * w) * s],
            [(x * z + y * w) * s, (y * z - x * w) * s, 1 - (x * x + y * y) * s]]


def mode_of(motion):
    return (motion.get('elements', 0) & 0xC0) >> 6


def row_values(payload, node, r, motion, frame):
    """(position, rotation 3x3, scale) of an animated node at `frame` (Nj_Motion_NodeTransform): each element from
    its key list when the list is not empty, else from the node."""
    pos, ang, scale = node_values(payload, node)
    mode = mode_of(motion)
    if r['pos']:pos = vector(r['pos'], frame, mode)
    if r.get('quat'):rot = quaternion_rotation(quaternion_key(r['quat'], frame))
    else:
        if r['ang']:ang = angles(r['ang'], frame)
        rot = _rot3(*ang, node['flags'] & 0x20)
    if r.get('scl'):scale = vector(r['scl'], frame, mode)
    return pos, rot, scale


def node_values(payload, node):
    at = node['offset']
    return (struct.unpack_from('>3f', payload, at + 8), struct.unpack_from('>3i', payload, at + 0x14),
            struct.unpack_from('>3f', payload, at + 0x20))


def pose(payload, nodes, motion, frame):
    """World matrices of the body's nodes at `frame` (draw-tree order, as rest_nodes)."""
    worlds, row = [], 0
    for node in nodes:
        pos, ang, scale = node_values(payload, node)
        if node['flags'] & 0x400:raise FormatError('Quaternion nodes are not used by player bodies')
        if not node['flags'] & 0x40:
            if row >= len(motion['rows']):raise FormatError('The motion has fewer node rows than the body has animated nodes')
            r = motion['rows'][row];row += 1
            pos, rot, scale = row_values(payload, node, r, motion, frame)
            rotation = [rot[0] + [0], rot[1] + [0], rot[2] + [0], [0, 0, 0, 1]]
        else:
            rotation = nj.rotation_xyz(*ang, node['flags'] & 0x20)
        local = nj.mul(rotation, nj.translation(*pos))
        local = nj.mul([[scale[0], 0, 0, 0], [0, scale[1], 0, 0], [0, 0, scale[2], 0], [0, 0, 0, 1]], local)
        parent = worlds[node['parent']] if node['parent'] is not None else nj.identity()
        worlds.append(nj.mul(local, parent))
    return worlds   # extra rows are never read (Nj_Motion_NodeTransform consumes one per animated node)


def quaternion_of(m):
    """glTF (x, y, z, w) of a row-vector rotation matrix (orthonormal 3x3 part)."""
    # glTF column vectors: R = m transposed
    r = [[m[c][r_] for c in range(3)] for r_ in range(3)]
    trace = r[0][0] + r[1][1] + r[2][2]
    if trace > 0:
        s = math.sqrt(trace + 1.0) * 2
        q = ((r[2][1] - r[1][2]) / s, (r[0][2] - r[2][0]) / s, (r[1][0] - r[0][1]) / s, 0.25 * s)
    elif r[0][0] > r[1][1] and r[0][0] > r[2][2]:
        s = math.sqrt(1.0 + r[0][0] - r[1][1] - r[2][2]) * 2
        q = (0.25 * s, (r[0][1] + r[1][0]) / s, (r[0][2] + r[2][0]) / s, (r[2][1] - r[1][2]) / s)
    elif r[1][1] > r[2][2]:
        s = math.sqrt(1.0 + r[1][1] - r[0][0] - r[2][2]) * 2
        q = ((r[0][1] + r[1][0]) / s, 0.25 * s, (r[1][2] + r[2][1]) / s, (r[0][2] - r[2][0]) / s)
    else:
        s = math.sqrt(1.0 + r[2][2] - r[0][0] - r[1][1]) * 2
        q = ((r[0][2] + r[2][0]) / s, (r[1][2] + r[2][1]) / s, 0.25 * s, (r[1][0] - r[0][1]) / s)
    n = math.sqrt(sum(c * c for c in q))
    return tuple(c / n for c in q)


def trs(local):
    """(translation, rotation quaternion) of a rigid row-vector matrix."""
    return tuple(local[3][:3]), quaternion_of(local)


def _m3(a, b):
    return [[a[i][0] * b[0][j] + a[i][1] * b[1][j] + a[i][2] * b[2][j] for j in range(3)] for i in range(3)]


def _rot3(x, y, z, zxy):
    """3x3 of ninja_reader.rotation_xyz."""
    from .ninja_reader import BAMS
    cx, sx, cy, sy, cz, sz = (math.cos(x * BAMS), math.sin(x * BAMS), math.cos(y * BAMS), math.sin(y * BAMS),
                              math.cos(z * BAMS), math.sin(z * BAMS))
    rx = [[1, 0, 0], [0, cx, sx], [0, -sx, cx]];ry = [[cy, 0, -sy], [0, 1, 0], [sy, 0, cy]];rz = [[cz, sz, 0], [-sz, cz, 0], [0, 0, 1]]
    return _m3(_m3(rz, rx), ry) if zxy else _m3(_m3(rx, ry), rz)


def _orthonormal(rows):
    out = []
    for v in rows:
        v = list(v)
        for u in out:
            d = v[0] * u[0] + v[1] * u[1] + v[2] * u[2]
            v = [v[0] - d * u[0], v[1] - d * u[1], v[2] - d * u[2]]
        n = math.sqrt(v[0] * v[0] + v[1] * v[1] + v[2] * v[2])
        if n < 1e-12:raise FormatError('Degenerate joint matrix')
        out.append([v[0] / n, v[1] / n, v[2] / n])
    return out


def rigid_locals(payload, nodes, motion, frame):
    """Per node (translation, rotation quaternion): the rigid world (character_gltf.rigid) relative to the parent's
    rigid world, at `frame` - what the export writes for each joint. The same transform as pose(), in 3x3 form."""
    rows, row = [], 0
    worlds = []   # (3x3 world, translation) unrigid, and rigid
    out = []
    for node in nodes:
        pos, ang, scale = node_values(payload, node)
        if not node['flags'] & 0x40:
            r = motion['rows'][row];row += 1
            pos, rot, scale = row_values(payload, node, r, motion, frame)
        else:
            rot = _rot3(*ang, node['flags'] & 0x20)
        local = [[scale[i] * rot[i][j] for j in range(3)] for i in range(3)]   # S * R
        if node['parent'] is None:
            world, t = local, list(pos)
        else:
            pw, pt = worlds[node['parent']][0], worlds[node['parent']][1]
            world = _m3(local, pw)
            t = [pos[0] * pw[0][j] + pos[1] * pw[1][j] + pos[2] * pw[2][j] + pt[j] for j in range(3)]
        try:
            rigid = _orthonormal(world)
        except FormatError:
            # a part scaled to nothing (motions hide parts that way, the Dolmolm's at some frames): its rotation
            # without the scales, on the parent's rigid world, so it has a joint rotation at every frame
            parent_rigid = worlds[node['parent']][2] if node['parent'] is not None else [[1, 0, 0], [0, 1, 0], [0, 0, 1]]
            rigid = _orthonormal(_m3(rot, parent_rigid))
        worlds.append((world, t, rigid))
        if node['parent'] is None:
            rel, rt = rigid, t
        else:
            prig, pt = worlds[node['parent']][2], worlds[node['parent']][1]
            prt = [[prig[j][i] for j in range(3)] for i in range(3)]   # inverse of a rotation = transpose
            rel = _m3(rigid, prt)
            d = [t[k] - pt[k] for k in range(3)]
            rt = [d[0] * prt[0][j] + d[1] * prt[1][j] + d[2] * prt[2][j] for j in range(3)]
        out.append((tuple(rt), quaternion_of([r_ + [0.0] for r_ in rel] + [[0, 0, 0, 1]])))
    return out


SCALE_TOLERANCE = 1e-4   # a scale key this close to its node's own scale does not scale it


def scales(payload, nodes, motion):
    """True when the motion scales a node away from the scale it has at rest (its scale keys, not only their presence:
    many motions carry scale keys of 1) and joints can show it (scaled_locals: no part needs a shear)."""
    row = 0
    for node in nodes:
        if node['flags'] & 0x40:continue
        if row >= len(motion['rows']):return False
        keys = motion['rows'][row].get('scl');row += 1
        if keys:
            own = node_values(payload, node)[2]
            if any(abs(a - b) > SCALE_TOLERANCE for _, value in keys for a, b in zip(value, own)):break
    else:
        return False
    bases = rest_frames(nodes)
    if all(abs(a[i][j] - (i == j)) < SCALE_TOLERANCE for a, _ in bases for i in range(3) for j in range(3)):
        return True   # every part has scale 1 at rest: exact
    shear = []
    for frame in range(max(1, motion['frames'])):
        scaled_locals(payload, nodes, motion, frame, bases, shear)
    return max(shear) < 1e-2


def _inverse3(m):
    from .character_gltf import invert
    return [r[:3] for r in invert([list(r) + [0.0] for r in m] + [[0.0, 0.0, 0.0, 1.0]])[:3]]


def rest_frames(nodes):
    """Per node (A, inverse of A), A = rigid(W0) * W0^-1 with W0 its world matrix at rest (3x3): the export writes its
    joints without the rest scale (character_gltf.rigid), so the joint that draws the native pose W is A * W. The
    identity for a node drawn at scale 1, which is nearly all of them."""
    out = []
    for node in nodes:
        world = [list(r[:3]) for r in node['world_matrix'][:3]]
        try:
            a = _m3(_orthonormal(world), _inverse3(world))
        except FormatError:   # a part with no size at rest: nothing of it is in the mesh
            a = [[1.0, 0.0, 0.0], [0.0, 1.0, 0.0], [0.0, 0.0, 1.0]]
        out.append((a, _inverse3(a)))
    return out


def scaled_locals(payload, nodes, motion, frame, frames=None, shear=None):
    """Per node (translation, rotation quaternion, scale) of a motion that scales nodes (scales()): the joint's local
    transform in glTF terms, where a parent's scale carries on to its children as in the game (scale, rotate, translate,
    times the parent: Nj_Motion_NodeTransform). With J = A W (rest_frames), local = A (S R) Aparent^-1. Exact when the
    rest scales are 1. A part that is stretched at rest and turns inside a stretched parent (the Morfos' arm, the R boss)
    would need a shear, which a joint cannot hold: scales() leaves those motions out."""
    frames = rest_frames(nodes) if frames is None else frames
    identity = [[1.0, 0.0, 0.0], [0.0, 1.0, 0.0], [0.0, 0.0, 1.0]]
    out, row = [], 0
    for k, node in enumerate(nodes):
        pos, ang, scale = node_values(payload, node)
        if not node['flags'] & 0x40:
            r = motion['rows'][row];row += 1
            pos, rot, scale = row_values(payload, node, r, motion, frame)
        else:
            rot = _rot3(*ang, node['flags'] & 0x20)
        a = frames[k][0];up = frames[node['parent']][1] if node['parent'] is not None else identity
        local = _m3(_m3(a, [[scale[i] * rot[i][j] for j in range(3)] for i in range(3)]), up)
        place = tuple(pos[0] * up[0][j] + pos[1] * up[1][j] + pos[2] * up[2][j] for j in range(3))
        size = [math.sqrt(sum(c * c for c in v)) for v in local]
        if min(size) < 1e-9:   # scaled to nothing (motions hide parts that way): the rotation without the scale
            turn = _orthonormal(_m3(_m3(a, rot), up))
        else:
            own = node_values(payload, node)[2]
            sign = [-1.0 if scale[i] * own[i] < 0 else 1.0 for i in range(3)]
            size = [s * g for s, g in zip(size, sign)]
            turn = _orthonormal([[c * g for c in v] for v, g in zip(local, sign)])
        if shear is not None:
            shear.append(max(abs(size[i] * turn[i][j] - local[i][j]) for i in range(3) for j in range(3)))
        out.append((place, quaternion_of([v + [0.0] for v in turn] + [[0, 0, 0, 1]]), tuple(size)))
    return out


def _angle_stride(body, lists, frames):
    """8 or 16: which of the two ported angle interpolators the motion's angle keys are laid out for.

    The game has both (caelum/port/render/ninja.c): Nj_InterpAngle3 0x80385440 reads {u32 frame, s32 x, y, z}
    (stride 0x10) and Nj_InterpAngle3S16 0x803855A0 reads {u16 frame, s16 x, y, z} (stride 8); the draw picks one with
    Nj_MotionRotAltInterpOn / Off 0x80393FE4 / 0x80393FF0 (players, NPCs and creatures turn it on; most city and lobby
    props draw with it off). A motion file is authored for the draw that plays it, so its key layout tells which: the
    keys fit only one reading (frames rising from the list start, within the motion's frames, and the key list fitting
    before the next list). lists: [(offset, count, room)] of the angle key lists, room = bytes to the next key list."""
    if not lists:return 8
    def fits(stride):
        for at, count, room in lists:
            if count * stride > room:return False
            keyed = [struct.unpack_from('>I' if stride == 16 else '>H', body, at + i * stride)[0] for i in range(count)]
            if keyed[0] > frames or any(b <= a for a, b in zip(keyed, keyed[1:])) or keyed[-1] > frames:return False
        return True
    wide, compact = fits(16), fits(8)
    if wide and compact:   # single-key lists read either way: the packing decides (lists follow each other)
        return 16 if all(room == 16 * count for _, count, room in lists[:-1]) and len(lists) > 1 else 8
    if wide or compact:return 16 if wide else 8
    raise FormatError('The angle keys fit neither of the game\'s angle key layouts')


def decode_nmdm(data):
    """A BML ".njm" motion: "NMDM" + u32 LE size, then the motion with offsets relative to its start (+8): header
    {u32 table, u32 frames, u16 type, u16 elements}, one row per animated node (pointers then counts), the key lists;
    a POF0 chunk names the pointers. Positions / scales {u32 frame, f32 x, y, z}; angles in the compact layout players
    and NPCs draw with ({u16 frame, s16 x, y, z}) or the full one most props draw with ({u32 frame, s32 x, y, z}):
    'angle_stride' 8 or 16 (_angle_stride). Angle values are the same Ninja angles either way (65536 per turn).
    Type 0x2000 (instead of 2): quaternion keys {u32 frame, f32 w, x, y, z} in 'quat'. Elements bits 6-7: the
    interpolation mode of positions and scales (vector(): 0 linear, 1 spline, 2 x/y only); angles stay linear in every
    mode (NJ_CMOTION_ROT_FNS 0x804925AC: Nj_InterpAngle3 for modes 0-2), quaternions always use Nj_InterpQuat."""
    if data[:4] != b'NMDM' or len(data) < 20:raise FormatError('Not an NMDM motion')
    size = struct.unpack_from('<I', data, 4)[0];body = data[8:8 + size]
    if len(body) != size:raise FormatError('Truncated NMDM motion')
    table, frames, kind, elements = struct.unpack_from('>IIHH', body, 0)
    if kind & ~0x2007 or (kind & 2 and kind & 0x2000):
        raise FormatError(f'Unsupported motion type 0x{kind:X} (node motions: position, angle or quaternion, scale keys)')
    count = elements & 0xFF3F
    if (elements & 0xC0) == 0xC0 or count != (kind & 1) + ((kind >> 1) & 1) + ((kind >> 2) & 1) + ((kind >> 13) & 1):
        raise FormatError('Unsupported NMDM interpolation or elements')
    table_rows, at, first_key = [], table, size
    while at + 8 * count <= first_key:
        pointers = struct.unpack_from(f'>{count}I', body, at);counts = struct.unpack_from(f'>{count}I', body, at + 4 * count)
        for p, c in zip(pointers, counts):
            if c:
                if not 0 <= p < size:raise FormatError('NMDM key list outside the motion')
                first_key = min(first_key, p)
        table_rows.append((pointers, counts));at += 8 * count
    starts = sorted({p for pointers, counts in table_rows for p, c in zip(pointers, counts) if c} | {size})
    angle_slot = kind & 1   # the rotation element (angles or quaternion) follows the position one
    angle_lists = [(p[angle_slot], c[angle_slot], next(s for s in starts if s > p[angle_slot]) - p[angle_slot])
                   for p, c in table_rows if kind & 2 and c[angle_slot]]
    stride = _angle_stride(body, angle_lists, frames)
    rows = []
    for pointers, counts in table_rows:
        row, k = {'pos': [], 'ang': []}, 0
        if kind & 1:
            row['pos'] = [(struct.unpack_from('>I', body, pointers[k] + i * 16)[0], struct.unpack_from('>3f', body, pointers[k] + i * 16 + 4))
                          for i in range(counts[k])];k += 1
        if kind & 2:
            if stride == 16:
                row['ang'] = [(struct.unpack_from('>I', body, pointers[k] + i * 16)[0], struct.unpack_from('>3i', body, pointers[k] + i * 16 + 4))
                              for i in range(counts[k])]
            else:
                row['ang'] = [(struct.unpack_from('>H', body, pointers[k] + i * 8)[0], struct.unpack_from('>3h', body, pointers[k] + i * 8 + 2))
                              for i in range(counts[k])]
            k += 1
        if kind & 0x2000:   # quaternion keys {u32 frame, f32 w, x, y, z} (Nj_InterpQuat, stride 0x14)
            row['quat'] = [(struct.unpack_from('>I', body, pointers[k] + i * 20)[0], struct.unpack_from('>4f', body, pointers[k] + i * 20 + 4))
                           for i in range(counts[k])];k += 1
        if kind & 4:   # scale keys: vectors like positions (frame, x, y, z)
            row['scl'] = [(struct.unpack_from('>I', body, pointers[k] + i * 16)[0], struct.unpack_from('>3f', body, pointers[k] + i * 16 + 4))
                          for i in range(counts[k])]
        rows.append(row)
    return {'frames': frames, 'rows': rows, 'type': kind, 'elements': elements, 'angle_stride': stride}
