"""BML multi-model archive -> Ninja/GJ (GameCube Flipper) meshes -> OBJ.

    python tools/bml.py --list FILE.bml
    python tools/bml.py --obj OUTFILE.obj FILE.bml
    python tools/bml.py --objdir OUTDIR FILE.bml [FILE.bml ...]
    python tools/bml.py --skel FILE.rel [N]

A `.bml` (spec: PSOBB `FORMAT_SPEC.md` section 5) is an archive of PRS-compressed
entries. Header: `count` at +0x04 (BE preferred, GC). Entry table at 0x40, 0x40
bytes each: name[0x20], compressed_size(+0x20), unknown(+0x24),
decompressed_size(+0x28), pvm_comp(+0x2C), pvm_decomp(+0x30). The compressed
payload region starts at `(0x40 + count*0x40 + 0x7FF) & ~0x7FF`; per entry, skip
0x00 padding, read `compressed_size` bytes, PRS-decompress.

A model entry is a Ninja chunk stream: `{char magic[4]; u32 chunk_len(LE);
payload}` where GJCM/GJTL payloads are big-endian (spec section 4). This tool
walks the root node, meshes, GX vertex attributes and packed primitive strips
(section 4.3-4.8) and writes OBJ (node world transforms applied).

Port artifact for Phase 3.2 (model import).
"""
import sys, os, struct, math

sys.path.insert(0, os.path.dirname(__file__))
from prs import decompress as prs_decompress

BAMS = 2.0 * math.pi / 65536.0


# ------------------------------------------------------------- BML archive ---

def parse_bml(b):
    """Return the list of decompressed entries (dicts) for a .bml file."""
    cnt_be = int.from_bytes(b[4:8], 'big')
    cnt_le = int.from_bytes(b[4:8], 'little')
    if 0 < cnt_be <= 2000:
        count, bo = cnt_be, 'big'
    elif 0 < cnt_le <= 2000:
        count, bo = cnt_le, 'little'
    else:
        return []
    entries = []
    for i in range(count):
        base = 0x40 + i * 0x40
        slot = b[base:base + 0x40]
        if len(slot) < 0x34:
            break
        name = slot[:0x20].split(b'\x00')[0].decode('latin-1').strip()
        entries.append(dict(
            name=name,
            comp=int.from_bytes(slot[0x20:0x24], bo),
            decomp=int.from_bytes(slot[0x28:0x2C], bo),
            pvm_comp=int.from_bytes(slot[0x2C:0x30], bo),
            pvm_decomp=int.from_bytes(slot[0x30:0x34], bo)))
    ofs = (0x40 + count * 0x40 + 0x7FF) & ~0x7FF
    out = []
    for e in entries:
        while ofs < len(b) and b[ofs] == 0:
            ofs += 1
        raw = b[ofs:ofs + e['comp']]
        ofs += e['comp']
        try:
            data, _ = prs_decompress(raw)
        except Exception:
            data = b''
        out.append(dict(e, kind='model', data=data))
        if e['pvm_comp']:
            while ofs < len(b) and b[ofs] == 0:
                ofs += 1
            rawt = b[ofs:ofs + e['pvm_comp']]
            ofs += e['pvm_comp']
            try:
                tdata, _ = prs_decompress(rawt)
            except Exception:
                tdata = b''
            texname = os.path.splitext(e['name'])[0] + '.gvm'
            out.append(dict(name=texname, comp=e['pvm_comp'], decomp=e['pvm_decomp'],
                            pvm_comp=0, pvm_decomp=0, kind='tex', data=tdata))
    return out


# ---------------------------------------------------------- chunk + nodes ----

def _u32le(d, o): return int.from_bytes(d[o:o+4], 'little')
def _u32be(d, o): return int.from_bytes(d[o:o+4], 'big')
def _f32(d, o): return struct.unpack_from('>f', d, o)[0]
def _i16(d, o): return struct.unpack_from('>h', d, o)[0]
def _u16(d, o): return struct.unpack_from('>H', d, o)[0]


def iter_chunks(data):
    pos = 0
    while pos + 8 <= len(data):
        magic = data[pos:pos + 4]
        length = _u32le(data, pos + 4)
        if length > len(data) - pos - 8:
            break
        payload = data[pos + 8:pos + 8 + length]
        yield magic, payload
        if magic in (b'GJCM', b'NJCM'):
            break
        pos += 8 + length


# ---- 4x4 row-vector matrix (DashMat4, spec 1.4) ----

def _ident():
    return [[1.0 if r == c else 0.0 for c in range(4)] for r in range(4)]

def _matmul(a, b):
    return [[sum(a[r][k] * b[k][c] for k in range(4)) for c in range(4)] for r in range(4)]

def _rot_xyz(rx, ry, rz):
    cx, sx = math.cos(rx), math.sin(rx)
    cy, sy = math.cos(ry), math.sin(ry)
    cz, sz = math.cos(rz), math.sin(rz)
    Rx = [[1, 0, 0, 0], [0, cx, sx, 0], [0, -sx, cx, 0], [0, 0, 0, 1]]
    Ry = [[cy, 0, -sy, 0], [0, 1, 0, 0], [sy, 0, cy, 0], [0, 0, 0, 1]]
    Rz = [[cz, sz, 0, 0], [-sz, cz, 0, 0], [0, 0, 1, 0], [0, 0, 0, 1]]
    return _matmul(_matmul(Rx, Ry), Rz)

def _trans(tx, ty, tz):
    m = _ident(); m[3][0], m[3][1], m[3][2] = tx, ty, tz
    return m

def _xf(m, p):
    x, y, z = p
    return (x * m[0][0] + y * m[1][0] + z * m[2][0] + m[3][0],
            x * m[0][1] + y * m[1][1] + z * m[2][1] + m[3][1],
            x * m[0][2] + y * m[1][2] + z * m[2][2] + m[3][2])

def _xfn(m, n):
    x, y, z = n
    return (x * m[0][0] + y * m[1][0] + z * m[2][0],
            x * m[0][1] + y * m[1][1] + z * m[2][1],
            x * m[0][2] + y * m[1][2] + z * m[2][2])


def read_props(payload, prop_ofs):
    """spec 4.5 - attribute table -> flat arrays."""
    pos, nrm, col, uv = [], [], [], []
    o = prop_ofs
    while o + 16 <= len(payload):
        t = payload[o]
        if t == 0xFF:
            break
        count = _u16(payload, o + 2)
        off = _u32be(payload, o + 8)
        o += 16
        if off <= 0 or off >= len(payload):
            continue
        if t == 1:                                   # POS
            for i in range(count):
                pos.append((_f32(payload, off + i*12), _f32(payload, off + i*12 + 4),
                            _f32(payload, off + i*12 + 8)))
        elif t == 2:                                 # NORM
            for i in range(count):
                nrm.append((_f32(payload, off + i*12), _f32(payload, off + i*12 + 4),
                            _f32(payload, off + i*12 + 8)))
        elif t == 3:                                 # COLOR RGBA u32 BE
            for i in range(count):
                v = _u32be(payload, off + i*4)
                col.append(((v >> 24) & 0xFF, (v >> 16) & 0xFF, (v >> 8) & 0xFF, v & 0xFF))
        elif t == 5:                                 # UV 2x i16 BE /255, V flip
            for i in range(count):
                u = _i16(payload, off + i*4) / 255.0
                v = _i16(payload, off + i*4 + 2) / 255.0
                uv.append((u, 1.0 - v))
    return pos, nrm, col, uv


def read_indices(payload, strip_ofs, strip_len, fmt, arrays, verts, faces, base_index):
    """spec 4.8 - packed GX primitives -> (verts, faces). `verts`/`faces` are
    shared output lists; returns the new base_index."""
    d = payload[strip_ofs:strip_ofs + strip_len]
    i = 0
    running = base_index
    while i < len(d):
        prim = d[i]; i += 1
        if prim == 0x00:
            continue
        if prim not in (0x90, 0x98):
            return running, False
        if i + 2 > len(d):
            break
        vc = _u16(d, i); i += 2
        start = len(verts)
        for v in range(vc):
            key = []
            for (chan, w) in fmt:
                if i + w > len(d):
                    i = len(d) + 1
                    break
                if w == 2:
                    idx = _u16(d, i); i += 2
                else:
                    idx = d[i]; i += 1
                arr = arrays.get(chan)
                key.append(arr[idx] if (arr and 0 <= idx < len(arr)) else None)
            verts.append((running, tuple(key)))
            running += 1
        n = len(verts) - start
        if prim == 0x98:                             # triangle strip
            cw = True
            for t in range(n - 2):
                a, b, c = (t, t + 2, t + 1) if cw else (t + 1, t + 2, t)
                cw = not cw
                faces.append((start + a, start + b, start + c))
        else:                                        # 0x90 triangle list
            for t in range(n // 3):
                faces.append((start + 3*t, start + 3*t + 2, start + 3*t + 1))
    return running, True


def read_mesh(payload, mesh_ofs, verts, faces, matrix, base_index, node_normals):
    """spec 4.4-4.8 - one mesh; appends transformed vertices/faces."""
    if mesh_ofs + 24 > len(payload):
        return base_index
    prop_ofs = _u32be(payload, mesh_ofs)
    strip_ofs = _u32be(payload, mesh_ofs + 8)
    astrip_ofs = _u32be(payload, mesh_ofs + 12)
    strip_count = _i16(payload, mesh_ofs + 16)
    astrip_count = _i16(payload, mesh_ofs + 18)
    pos, nrm, col, uv = read_props(payload, prop_ofs) if prop_ofs else ([], [], [], [])
    arrays = {'pos': pos, 'norm': nrm, 'color': col, 'uv': uv}
    for (tbl, cnt) in ((strip_ofs, strip_count), (astrip_ofs, astrip_count)):
        if not tbl or cnt <= 0:
            continue
        for g in range(cnt):
            eo = tbl + g * 16
            if eo + 16 > len(payload):
                break
            mat_ofs = _u32be(payload, eo)
            mat_count = _u32be(payload, eo + 4)
            gstrip_ofs = _u32be(payload, eo + 8)
            gstrip_len = _u32be(payload, eo + 12)
            ff = 0
            mo = mat_ofs
            for _ in range(mat_count):
                if mo + 8 > len(payload):
                    break
                t = payload[mo]
                val = _u32be(payload, mo + 4)
                mo += 8
                if t == 0x01:
                    ff = val
            fmt = []
            if ff & 0x8:   fmt.append(('pos',   2 if ff & 0x04 else 1))
            if ff & 0x20:  fmt.append(('norm',  2 if ff & 0x10 else 1))
            if ff & 0x80:  fmt.append(('color', 2 if ff & 0x40 else 1))
            if ff & 0x800: fmt.append(('uv',    2 if ff & 0x400 else 1))
            base_index, _ = read_indices(payload, gstrip_ofs, gstrip_len, fmt,
                                         arrays, verts, faces, base_index)
    return base_index


def read_node(payload, ofs, parent, verts, faces, base_index, depth=0):
    """spec 4.3 - DFS node traversal."""
    if ofs < 0 or depth > 64 or ofs + 52 > len(payload):
        return base_index
    flags = _u32be(payload, ofs)
    mesh_ofs = _u32be(payload, ofs + 4)
    px, py, pz = _f32(payload, ofs + 8), _f32(payload, ofs + 12), _f32(payload, ofs + 16)
    rx, ry, rz = _i16(payload, ofs + 20) * BAMS, _i16(payload, ofs + 22) * BAMS, _i16(payload, ofs + 24) * BAMS
    # note: rot are i32 BAMS; read as full 32-bit
    rx = struct.unpack_from('>i', payload, ofs + 20)[0] * BAMS
    ry = struct.unpack_from('>i', payload, ofs + 24)[0] * BAMS
    rz = struct.unpack_from('>i', payload, ofs + 28)[0] * BAMS
    sx, sy, sz = _f32(payload, ofs + 32), _f32(payload, ofs + 36), _f32(payload, ofs + 40)
    child_ofs = _u32be(payload, ofs + 44)
    sib_ofs = _u32be(payload, ofs + 48)
    m = _ident()
    if not (flags & 0x02):
        m = _rot_xyz(rx, ry, rz)
    if not (flags & 0x01):
        m = _matmul(m, _trans(px, py, pz))
    if parent is not None:
        m = _matmul(m, parent)
    if mesh_ofs:
        base_index = read_mesh(payload, mesh_ofs, verts, faces, m, base_index, None)
    if child_ofs:
        base_index = read_node(payload, child_ofs, m, verts, faces, base_index, depth + 1)
    if sib_ofs:
        base_index = read_node(payload, sib_ofs, parent, verts, faces, base_index, depth + 1)
    return base_index


def extract_model(data):
    """Return (verts, faces); verts = list of (x,y,z), faces = triangles."""
    for magic, payload in iter_chunks(data):
        if magic in (b'GJCM',):
            verts, faces = [], []
            read_node(payload, 0, None, verts, faces, 0)
            outv = [key[0] if key and key[0] else (0.0, 0.0, 0.0)
                    for _, key in verts]
            return outv, faces
        if magic in (b'NJCM',):
            return extract_nj(payload)
    return [], []


# ===================== NJ (Dreamcast/GC Ninja) mesh stream =====================
# spec FORMAT_SPEC.md section 2.4-2.6 (big-endian / GC path).

GC_VERTEX_SIZE = {32: 16, 33: 32, 34: 12, 35: 16, 36: 12, 37: 12, 38: 12, 39: 12,
                  40: 12, 41: 24, 42: 28, 43: 24, 44: 28, 45: 24, 46: 24, 47: 24,
                  48: 16, 49: 20, 50: 16}
CHUNK_BITS = set(range(1, 6))
CHUNK_TINY = {8, 9}
CHUNK_MATERIAL = set(range(17, 24))
CHUNK_VERTEX = set(range(32, 51))
CHUNK_VOLUME = {56, 57, 58}
CHUNK_STRIP = set(range(64, 76))


class _NjCtx:
    def __init__(self):
        self.vstack = {}
        self.points = []
        self.store_ofs = {}
        self.jump_to = None
        self.material = {}
        self.matrix = _ident()


def _nj_vertex(payload, p, ch):
    """Read one vertex (BE); return (new_pos, pos, norm) in local space."""
    x, y, z = _f32(payload, p), _f32(payload, p + 4), _f32(payload, p + 8)
    p += 12
    is_sh = ch in (32, 33)
    is_vnx = ch in (48, 49, 50)
    read_normal = 41 <= ch <= 50
    read_color = ch in (42, 49, 35)
    if is_sh:
        p += 4
    nrm = None
    if is_vnx:
        pac = _u32be(payload, p); p += 4
        nrm = (((pac >> 20) & 0x3FF) / 511.0 - 1.0,
               ((pac >> 10) & 0x3FF) / 511.0 - 1.0,
               (pac & 0x3FF) / 511.0 - 1.0)
    elif read_normal:
        nrm = (_f32(payload, p), _f32(payload, p + 4), _f32(payload, p + 8))
        p += 12
        if is_sh:
            p += 4
    if read_color:
        p += 4
    if ch == 44:
        p += 4          # [padding, nofs] BE
    return p, (x, y, z), nrm


def _nj_read_chunks(payload, pos, ctx, limit=4096):
    n = 0
    while pos + 2 <= len(payload) and n < limit:
        n += 1
        start = pos
        word0 = _u16(payload, pos)
        ch_cand = word0 & 0xFF
        no_len = (ch_cand in (0, 0xFF) or ch_cand in CHUNK_BITS or ch_cand in CHUNK_TINY
                  or ch_cand in CHUNK_STRIP or ch_cand in CHUNK_VOLUME
                  or 0x10 <= ch_cand <= 0x1F)
        ch = cf = None
        if no_len and ch_cand not in (0, 0xFF):
            word1 = _u16(payload, pos + 2) if pos + 4 <= len(payload) else 0
            vc = word1 & 0xFF
            confirmed = False
            if vc in CHUNK_VERTEX:
                vsz = GC_VERTEX_SIZE[vc]
                body = word0 * 4 - 4
                if body > 0 and body % vsz == 0 and pos + 6 <= len(payload):
                    if _u16(payload, pos + 4) == body // vsz:
                        ch, cf = vc, word1 >> 8
                        pos += 4
                        vcount = _u16(payload, pos); p = pos + 4
                        vofs = _u16(payload, pos + 2)
                        for i in range(vcount):
                            if p + 32 > len(payload):
                                break
                            p, pp, nn = _nj_vertex(payload, p, ch)
                            ctx.vstack[str(vofs + i)] = (_xf(ctx.matrix, pp), _xfn(ctx.matrix, nn) if nn else None)
                        pos = p
                        confirmed = True
            if not confirmed:
                ch, cf = ch_cand, word0 >> 8
                pos += 2
        elif no_len:
            ch, cf = ch_cand, word0 >> 8
            pos += 2
        else:
            word1 = _u16(payload, pos + 2)
            ch, cf = word1 & 0xFF, word1 >> 8
            pos += 4
        # ---- dispatch ----
        if ch == 0:
            continue
        if ch == 0xFF:
            if ctx.jump_to is not None:
                pos = ctx.jump_to; ctx.jump_to = None; continue
            return
        if ch in CHUNK_BITS:
            if ch == 4:
                ctx.store_ofs[cf] = pos
                return
            if ch == 5:
                ctx.jump_to = pos
                pos = ctx.store_ofs.get(cf, pos)
                continue
            continue
        if ch in CHUNK_VERTEX:
            vcount = _u16(payload, pos)
            vofs = _u16(payload, pos + 2)
            p = pos + 4
            for i in range(vcount):
                if p + 32 > len(payload):
                    break
                p, pp, nn = _nj_vertex(payload, p, ch)
                ctx.vstack[str(vofs + i)] = (_xf(ctx.matrix, pp), _xfn(ctx.matrix, nn) if nn else None)
            pos = p
            continue
        if ch in CHUNK_MATERIAL:
            clen = _u16(payload, pos)
            pos += 2 + clen * 2
            continue
        if ch in CHUNK_TINY:
            body = _u16(payload, pos)
            ctx.material['tex'] = body & 0x1FFF
            pos += 2
            continue
        if ch in CHUNK_STRIP or ch in CHUNK_VOLUME:
            clen = _u16(payload, pos)
            body = _u16(payload, pos + 2)
            # The size counts the shorts after the size word, the strip header included.
            end = min(len(payload), pos + 2 + clen * 2)
            p = pos + 4
            sc = body & 0x3FFF
            uoff = body >> 14
            is_strip = ch in CHUNK_STRIP
            for _ in range(sc):
                if p + 2 > end:
                    break
                raw = struct.unpack_from('>h', payload, p)[0]; p += 2
                slen = abs(raw)
                pts = []
                for k in range(slen):
                    if p + 2 > end:
                        break
                    idx = _u16(payload, p); p += 2
                    uv = None
                    if is_strip and ch in (65, 66):
                        if p + 4 > end:
                            break
                        scale = 255.0 if ch == 65 else 1023.0
                        u = struct.unpack_from('>h', payload, p)[0] / scale
                        v = struct.unpack_from('>h', payload, p + 2)[0] / scale
                        p += 4
                        uv = (u, 1.0 - v)
                    if k > 1 and uoff:
                        p += uoff * 2
                    pts.append((idx, uv))
                ctx.points.append(pts)
            pos = max(end, p)
            if ch in CHUNK_VOLUME:
                return
            continue
        # unknown chunk: stop to avoid an infinite loop
        return


def _nj_walk(payload, ofs, parent, ctx, depth):
    if ofs < 0 or depth > 64 or ofs + 52 > len(payload):
        return
    flags = _u32be(payload, ofs)
    mesh_ofs = _u32be(payload, ofs + 4)
    px, py, pz = _f32(payload, ofs + 8), _f32(payload, ofs + 12), _f32(payload, ofs + 16)
    rx = struct.unpack_from('>i', payload, ofs + 20)[0] * BAMS
    ry = struct.unpack_from('>i', payload, ofs + 24)[0] * BAMS
    rz = struct.unpack_from('>i', payload, ofs + 28)[0] * BAMS
    child = _u32be(payload, ofs + 44)
    sib = _u32be(payload, ofs + 48)
    m = _ident()
    if not (flags & 0x02):
        m = _rot_xyz(rx, ry, rz)
    if not (flags & 0x01):
        m = _matmul(m, _trans(px, py, pz))
    if parent is not None:
        m = _matmul(m, parent)
    if mesh_ofs and mesh_ofs + 24 <= len(payload):
        vofs = _u32be(payload, mesh_ofs)
        cofs = _u32be(payload, mesh_ofs + 4)
        old = ctx.matrix
        ctx.matrix = m
        if vofs and vofs < len(payload):
            _nj_read_chunks(payload, vofs, ctx)
        if cofs and cofs < len(payload):
            _nj_read_chunks(payload, cofs, ctx)
        ctx.matrix = old
    if child:
        _nj_walk(payload, child, m, ctx, depth + 1)
    if sib:
        _nj_walk(payload, sib, parent, ctx, depth + 1)


def _nj_finish(ctx):
    out = []
    faces = []
    for pts in ctx.points:
        base = len(out)
        for (idx, uv) in pts:
            v = ctx.vstack.get(str(idx))
            out.append(v[0] if v else None)
        slen = len(pts)
        cw = False
        for k in range(slen - 2):
            tri = (k, k + 2, k + 1) if cw else (k + 1, k + 2, k)
            cw = not cw
            a, b, c = tri
            if out[base + a] is None or out[base + b] is None or out[base + c] is None:
                continue
            faces.append((base + a, base + b, base + c))
    verts = [v if v else (0.0, 0.0, 0.0) for v in out]
    return verts, faces


def extract_nj(payload):
    if len(payload) < 52:
        return [], []
    ctx = _NjCtx()
    _nj_walk(payload, 0, None, ctx, 0)
    return _nj_finish(ctx)


def extract_rel(data):
    """Pointer-rooted GC Ep3 model `.rel` (spec section 7.5, e.g.
    npc_*_data.rel): a zero-terminated pointer list at `u32(size-16)`, each entry
    a root NJ bone node (or the texture-list header, which is skipped). Pointers
    are absolute file offsets; no POF0."""
    n = len(data)
    if n < 0x40 or n % 4:
        return [], []
    slot = _u32be(data, n - 16)
    if not (0 < slot < n - 0x20):
        return [], []
    roots = []
    p = slot
    while p + 4 <= n - 0x20:
        v = _u32be(data, p)
        p += 4
        if v == 0:
            break
        roots.append(v)
    ctx = _NjCtx()
    for r in roots:
        if 0 < r and r + 52 <= n and _u32be(data, r) <= 0x3FFF:
            _nj_walk(data, r, None, ctx, 0)
    return _nj_finish(ctx)


# -------------------------------------------------------------- skeleton -----

def _skel_walk(payload, ofs, parent, nodes, depth=0):
    """DFS an NJ/GJ bone node into `nodes` as
    `{index, parent, pos, euler, scale, flags, has_mesh}`. Children are visited
    before siblings, which is the bone index order the NJM motions index."""
    if ofs < 0 or depth > 64 or ofs + 52 > len(payload):
        return
    flags = _u32be(payload, ofs)
    mesh_ofs = _u32be(payload, ofs + 4)
    px, py, pz = _f32(payload, ofs + 8), _f32(payload, ofs + 12), _f32(payload, ofs + 16)
    rx = struct.unpack_from('>i', payload, ofs + 20)[0] * BAMS
    ry = struct.unpack_from('>i', payload, ofs + 24)[0] * BAMS
    rz = struct.unpack_from('>i', payload, ofs + 28)[0] * BAMS
    sx, sy, sz = _f32(payload, ofs + 32), _f32(payload, ofs + 36), _f32(payload, ofs + 40)
    child = _u32be(payload, ofs + 44)
    sib = _u32be(payload, ofs + 48)
    # node flags: 0x02 = ignore the stored rotation, 0x01 = ignore the position
    # (identity for that component) - the same rule the mesh walker applies.
    if flags & 0x02:
        rx = ry = rz = 0.0
    if flags & 0x01:
        px = py = pz = 0.0
    idx = len(nodes)
    nodes.append(dict(index=idx, parent=parent, ofs=ofs, flags=flags,
                      pos=(px, py, pz), euler=(rx, ry, rz), scale=(sx, sy, sz),
                      has_mesh=bool(mesh_ofs)))
    if child:
        _skel_walk(payload, child, idx, nodes, depth + 1)
    if sib:
        _skel_walk(payload, sib, parent, nodes, depth + 1)


def extract_rel_skeleton(data):
    """Bone list of a pointer-rooted GC Ep3 model `.rel` (spec 7.5)."""
    n = len(data)
    if n < 0x40 or n % 4:
        return []
    slot = _u32be(data, n - 16)
    if not (0 < slot < n - 0x20):
        return []
    roots = []
    p = slot
    while p + 4 <= n - 0x20:
        v = _u32be(data, p)
        p += 4
        if v == 0:
            break
        roots.append(v)
    nodes = []
    for r in roots:
        if 0 < r and r + 52 <= n and _u32be(data, r) <= 0x3FFF:
            _skel_walk(data, r, -1, nodes, 0)
    return nodes


def extract_skeleton(data):
    """Bone hierarchy of a model: a GJ/NJ chunk stream (BML entry) or a raw REL."""
    for magic, payload in iter_chunks(data):
        if magic in (b'GJCM', b'NJCM'):
            nodes = []
            _skel_walk(payload, 0, -1, nodes, 0)
            return nodes
    return extract_rel_skeleton(data)


def write_obj(verts, faces, path, name='model'):
    with open(path, 'w', encoding='utf-8') as f:
        f.write('# %s - extracted by tools/bml.py\n' % name)
        for (x, y, z) in verts:
            f.write('v %.5f %.5f %.5f\n' % (x, y, z))
        for (a, b, c) in faces:
            f.write('f %d %d %d\n' % (a + 1, b + 1, c + 1))


def cmd_check(paths):
    """Parse each BML and extract all models; report totals."""
    nfile = nmodel = nverts = ntris = 0
    bad = 0
    for f in paths:
        try:
            b = open(f, 'rb').read()
        except Exception:
            bad += 1
            continue
        nfile += 1
        for e in parse_bml(b):
            if e['kind'] != 'model' or not e['data']:
                continue
            v, fa = extract_model(e['data'])
            if v:
                nmodel += 1
                nverts += len(v)
                ntris += len(fa)
    print('bml check: %d files, %d models, %d verts, %d tris' %
          (nfile, nmodel, nverts, ntris))
    return 0 if (bad == 0 and nmodel > 0) else 1


def cmd_list(path):
    b = open(path, 'rb').read()
    ents = parse_bml(b)
    print('%s: %d entries' % (os.path.basename(path), len(ents)))
    for e in ents:
        tag = 'tex' if e['kind'] == 'tex' else 'mdl'
        print('  [%s] %-32s comp=%-7d decomp=%-7d got=%d' %
              (tag, e['name'], e['comp'], e['decomp'], len(e['data'])))
    return 0


def cmd_obj(path, out):
    b = open(path, 'rb').read()
    ents = parse_bml(b)
    tot_v = tot_f = 0
    for e in ents:
        if e['kind'] != 'model' or not e['data']:
            continue
        verts, faces = extract_model(e['data'])
        if not verts:
            print('  no geometry in %s' % e['name'])
            continue
        write_obj(verts, faces, out, e['name'])
        tot_v += len(verts); tot_f += len(faces)
        print('  %s -> %s  (%d verts, %d tris)' % (e['name'], out, len(verts), len(faces)))
        break
    return 0 if tot_v else 1


def cmd_rel(path, out):
    data = open(path, 'rb').read()
    verts, faces = extract_rel(data)
    if not verts:
        print('  no geometry in %s' % os.path.basename(path))
        return 1
    write_obj(verts, faces, out, os.path.basename(path))
    print('  %s -> %s (%d verts, %d tris)' % (os.path.basename(path), out,
                                              len(verts), len(faces)))
    return 0


def cmd_reldir(outdir, files):
    os.makedirs(outdir, exist_ok=True)
    n = 0
    for f in files:
        data = open(f, 'rb').read()
        v, fa = extract_rel(data)
        if not v:
            continue
        out = os.path.join(outdir, os.path.basename(f) + '.obj')
        write_obj(v, fa, out, os.path.basename(f))
        print('%s (%d verts, %d tris)' % (out, len(v), len(fa)))
        n += 1
    return 0 if n else 1


def cmd_relcheck(paths):
    n = nmodel = nverts = ntris = 0
    for f in paths:
        try:
            data = open(f, 'rb').read()
        except Exception:
            continue
        n += 1
        v, fa = extract_rel(data)
        if v:
            nmodel += 1
            nverts += len(v)
            ntris += len(fa)
    print('rel check: %d files, %d models, %d verts, %d tris' % (n, nmodel, nverts, ntris))
    return 0 if nmodel > 0 else 1


def cmd_skel(path, limit=8):
    raw = open(path, 'rb').read()
    nodes = extract_skeleton(raw)
    if not nodes:
        try:
            for e in parse_bml(raw):
                if e.get('kind') == 'model' and e.get('data'):
                    nodes = extract_skeleton(e['data'])
                    if nodes:
                        break
        except Exception:
            pass
    print('%s: %d bones' % (os.path.basename(path), len(nodes)))
    for nd in nodes[:limit]:
        print('  [%3d] parent=%-4d pos=(%.3f, %.3f, %.3f) euler=(%.3f, %.3f, %.3f) mesh=%d'
              % (nd['index'], nd['parent'], nd['pos'][0], nd['pos'][1], nd['pos'][2],
                 nd['euler'][0], nd['euler'][1], nd['euler'][2],
                 1 if nd['has_mesh'] else 0))
    return 0 if nodes else 1


def main():
    args = sys.argv[1:]
    if not args:
        print(__doc__)
        return 0
    if args[0] == '--skel':
        return cmd_skel(args[1], int(args[2]) if len(args) > 2 else 8)
    if args[0] == '--list':
        return cmd_list(args[1])
    if args[0] == '--check':
        return cmd_check(args[1:])
    if args[0] == '--relcheck':
        return cmd_relcheck(args[1:])
    if args[0] == '--rel':
        return cmd_rel(args[2], args[1])
    if args[0] == '--reldir':
        return cmd_reldir(args[1], args[2:])
    if args[0] == '--obj':
        return cmd_obj(args[2], args[1])
    if args[0] == '--objdir':
        outdir = args[1]
        os.makedirs(outdir, exist_ok=True)
        rc = 0
        for f in args[2:]:
            b = open(f, 'rb').read()
            for e in parse_bml(b):
                if e['kind'] != 'model' or not e['data']:
                    continue
                verts, faces = extract_model(e['data'])
                if not verts:
                    continue
                out = os.path.join(outdir, os.path.splitext(os.path.basename(f))[0] +
                                   '_' + os.path.splitext(e['name'])[0] + '.obj')
                write_obj(verts, faces, out, e['name'])
                print('%s (%d verts, %d tris)' % (out, len(verts), len(faces)))
        return rc
    print('unknown args; see docstring')
    return 2


if __name__ == '__main__':
    sys.exit(main())
