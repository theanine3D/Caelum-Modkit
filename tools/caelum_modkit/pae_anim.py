"""The animation layer of AE packages (.pae): sprites, element lists, keyframe tracks, and a preview renderer.

pae.py reads the container and edits the textures (the GVM). This module reads and writes the animation block the
game draws the screens from, and draws them as the game does. Ground truth is the ported game code:

- caelum/port/ui/ae.c: PSO3_AePackage_Parse 8024FEE0, PSO3_AeAnim_Relocate 8024FE0C (the block's pointers),
  PSO3_AeTimeline_DrawNode 80250564 (a list: each element live while in <= t + 0.0001 < out, with
  t = (time - start / rate) x rate; type 1 = a sprite, 2 = a child list, 3 = a hook the game code fills),
  PSO3_AeAnim_BuildElementXform 80250864 (the element's matrix and colour), PSO3_AeTrack_Eval1/2/3/Quad
  80250BFC / 80250C84 / 80250D30 / 80250ABC (linear keys, the first / last value held outside them);
- caelum/port/render/gxquad.c: PSO3_AeSprite_DrawQuad 80251894 (a sprite's quad, UVs and blending).
Constants from the DOL's float pool (r2 = 0x80587340): the pivot factor 0.5 (r2-0x3FCC), degrees to angle units
182.044 (r2-0x3FC4), the live epsilon 0.0001 (r2-0x3FD0), the UV scale 1/256 (r2-0x3FA4) plus half of it (r2-0x3FA8).

Animation block (offsets relative to the block; big-endian):
    +0 u32 sprite table offset (always 8)    +4 u32 element array offset
    sprites, 0x10 bytes: u16 texture (the GVM's texture n), u16 u, v, du, dv (texels: the UVs are / 256),
        u16 width, height (the quad drawn), u16 flags (2 / 4: blended / additive)
    tracks: keys {f32 time, values}, ended by a key with a negative time; key sizes per slot below
    elements, 0x3C bytes, in lists ended by an all-zero record; two zero records in a row end the array:
        +0 s16 type (1 sprite, 2 list, 3 hook), +2 u16 sprite index / child list (record index) / sprite of a hook,
        +4 u16 draw flags (ORed into the state), +6 u16 (unused by the draw), +8 f32 width, +C f32 height (the
        pivot is half of them), +10 f32 rate, +14 f32 start, +18 f32 in, +1C f32 out, +20..+38 the seven track
        offsets (0 = none): 0 pivot (x, y), 1 position (x, y), 2 scale (x, y), 3 rotation (degrees),
        4 opacity, 5 colour (r, g, b), 6 corners (4 x (x, y))
    Element transform (column vectors): T(pivot + position) . R(rotation) . S(scale) . T(-pivot - pivot track),
    multiplied after the parent's. On the disc (147 packages) the block holds the sprites at +8, then every track
    once, packed, then the elements: write() keeps that layout and the tracks' order, so an unchanged animation
    writes back byte for byte.
"""
import math, struct

from .formats import FormatError, prs_decode

HEADER = 0x20
SPRITE = 0x10
ELEMENT = 0x3C
SLOTS = ('pivot', 'position', 'scale', 'rotation', 'opacity', 'colour', 'corners')
VALUES = {'pivot': 2, 'position': 2, 'scale': 2, 'rotation': 1, 'opacity': 1, 'colour': 3, 'corners': 8}
TYPES = {1: 'sprite', 2: 'list', 3: 'hook'}
LIVE_EPSILON = 0.0001
UV_SCALE = 1 / 256
DEGREES = 182.04444885253906 / (65536 / 360)   # (the game rounds to angle units: shown in degrees here)
LIMIT_SIZE = 32 << 20


# ---- the file ----

def unpack(data):
    """{'header': bytes 0x20, 'flags', 'size', 'body', 'tail' (bytes after a compressed body), 'anim', 'table',
    'gvm'} of a .pae file: the three sections as bytes."""
    data = bytes(data)
    if len(data) < HEADER:raise FormatError('Truncated AE package header')
    flags, size = int.from_bytes(data[2:4], 'big'), int.from_bytes(data[4:8], 'big')
    if flags not in (0, 1) or not 0 < size <= LIMIT_SIZE:raise FormatError('Unknown AE package flags or size')
    ao, az, to, tz, go = struct.unpack_from('>5I', data, 12)
    if flags & 1:
        body, end = prs_decode(data, HEADER);tail = data[end:]
    else:
        body, tail = data[HEADER:HEADER + size], data[HEADER + size:]
    body = body[:size]
    if len(body) != size or ao != 0 or to != az or go != to + tz or body[go:go + 4] != b'GVMH':
        raise FormatError('This AE package has a layout the editor does not write (sections out of order)')
    return {'header': data[:HEADER], 'flags': flags, 'size': size, 'body': body, 'tail': tail,
            'anim': body[ao:ao + az], 'table': body[to:to + tz], 'gvm': body[go:]}


def pack(original, anim):
    """A .pae file: `original`'s header, texture table, GVM and trailer around a new animation block (encode()). The
    texture table keeps its own offsets (relative to itself); the GVM follows it as on the disc."""
    from prs_encode import compress
    parts = unpack(original)
    body = anim + parts['table'] + parts['gvm']
    header = bytearray(parts['header'])
    header[4:8] = len(body).to_bytes(4, 'big')
    struct.pack_into('>5I', header, 12, 0, len(anim), len(anim), len(parts['table']), len(anim) + len(parts['table']))
    if len(body) > LIMIT_SIZE:raise FormatError('The AE package became too large')
    stored = compress(body) if parts['flags'] & 1 else body
    out = bytes(header) + stored + parts['tail']
    check = unpack(out)
    if check['anim'] != anim or check['gvm'] != parts['gvm'] or check['table'] != parts['table']:
        raise FormatError('The rebuilt AE package does not read back')
    return out


# ---- the animation block ----

def _track(block, offset, slot):
    """[(time, (values...))] of a track and its byte length."""
    n = VALUES[SLOTS[slot]];size = 4 + 4 * n
    keys, at = [], offset
    while True:
        if at + size > len(block):raise FormatError('An animation track runs past its block')
        time, *values = struct.unpack_from(f'>{1 + n}f', block, at)
        at += size
        if time < 0:
            if any(values):raise FormatError('An animation track ends with a non-empty key')
            return keys, at - offset
        keys.append((time, tuple(values)))


def decode(block):
    """{'sprites': [dict], 'elements': [dict | None (a list end)], 'order': [(element, slot)] in the tracks' byte
    order}. An element: {'type', 'ref', 'flags', 'spare', 'size': (w, h), 'rate', 'start', 'in', 'out',
    'tracks': {slot name: [(time, values)]}}."""
    block = bytes(block)
    if len(block) < 8:raise FormatError('Truncated AE animation block')
    sprites_at, elements_at = struct.unpack_from('>2I', block, 0)
    if sprites_at != 8 or elements_at > len(block) or (len(block) - elements_at) % ELEMENT:
        raise FormatError('Unexpected AE animation block layout')
    records = [block[p:p + ELEMENT] for p in range(elements_at, len(block), ELEMENT)]
    starts = {}
    elements = []
    for i, raw in enumerate(records):
        kind = struct.unpack_from('>h', raw, 0)[0]
        if kind == 0:
            if any(raw):raise FormatError('An element list ends with a non-empty record')
            elements.append(None);continue
        if kind not in TYPES:raise FormatError(f'Unknown element type {kind}')
        ref, flags, spare = struct.unpack_from('>3H', raw, 2)
        w, h, rate, start, t_in, t_out = struct.unpack_from('>6f', raw, 8)
        offsets = struct.unpack_from('>7I', raw, 0x20)
        tracks = {}
        for slot, off in enumerate(offsets):
            if off:
                keys, length = _track(block, off, slot)
                tracks[SLOTS[slot]] = keys
                starts[off] = (i, slot, length)
        elements.append({'type': kind, 'ref': ref, 'flags': flags, 'spare': spare, 'size': (w, h), 'rate': rate,
                         'start': start, 'in': t_in, 'out': t_out, 'tracks': tracks})
    if not elements or elements[-1] is not None or (len(elements) > 1 and elements[-2] is not None):
        raise FormatError('The element array does not end with two empty records')   # (cbmapdsp.pae: one, no list)
    first = min(starts) if starts else elements_at
    if (first - 8) % SPRITE:raise FormatError('The sprite table has a partial record')
    pos = first
    for off in sorted(starts):
        if off != pos:raise FormatError('The animation tracks are not packed')
        pos += starts[off][2]
    if pos != elements_at:raise FormatError('Data between the tracks and the elements')
    sprites = []
    for p in range(8, first, SPRITE):
        texture, u, v, du, dv, w, h, flags = struct.unpack_from('>8H', block, p)
        sprites.append({'texture': texture, 'uv': (u, v, du, dv), 'size': (w, h), 'flags': flags})
    order = [starts[off][:2] for off in sorted(starts)]
    return {'sprites': sprites, 'elements': elements, 'order': order}


def encode(anim):
    """The animation block of decode()'s structure: sprites, tracks (in 'order', then any new ones by element and
    slot), elements."""
    check(anim)
    sprites, elements = anim['sprites'], anim['elements']
    out = bytearray(struct.pack('>2I', 8, 0))
    for s in sprites:
        out += struct.pack('>8H', s['texture'], *s['uv'], *s['size'], s['flags'])
    wanted = [(i, SLOTS.index(name)) for i, e in enumerate(elements) if e for name in e['tracks']]
    order = [k for k in anim.get('order', []) if k in set(wanted)]
    order += sorted(set(wanted) - set(order))
    offsets = {}
    for i, slot in order:
        name = SLOTS[slot];n = VALUES[name]
        offsets[(i, slot)] = len(out)
        for time, values in elements[i]['tracks'][name]:
            out += struct.pack(f'>{1 + n}f', time, *values)
        out += struct.pack(f'>{1 + n}f', -1.0, *([0.0] * n))
    struct.pack_into('>I', out, 4, len(out))
    for i, e in enumerate(elements):
        if e is None:
            out += bytes(ELEMENT);continue
        out += struct.pack('>h3H6f7I', e['type'], e['ref'], e['flags'], e['spare'], *e['size'], e['rate'], e['start'],
                           e['in'], e['out'], *[offsets.get((i, s), 0) for s in range(7)])
    return bytes(out)


def lists(anim):
    """[first record index] of every element list."""
    elements = anim['elements']
    starts = [0] + [i + 1 for i, e in enumerate(elements[:-1]) if e is None]
    return [s for s in starts if s < len(elements) - 1 and elements[s] is not None]


def list_members(anim, start):
    """Record indices of the list beginning at `start`."""
    out, i = [], start
    while i < len(anim['elements']) and anim['elements'][i] is not None:
        out.append(i);i += 1
    return out


def roots(anim):
    """Lists no element of the package names as its child: the clips the game's code starts (TAeLayer_Create takes
    one by its first record)."""
    used = {e['ref'] for e in anim['elements'] if e and e['type'] == 2}
    return [s for s in lists(anim) if s not in used]


def check(anim):
    """Refuse a structure the game would read wrongly (indices out of range, unordered or empty tracks, bad key
    sizes, a list without its end record)."""
    sprites, elements = anim['sprites'], anim['elements']
    if len(sprites) > 0xFFFF or len(elements) > 0x7FFF:raise FormatError('Too many sprites or elements')
    if not elements or elements[-1] is not None or (len(elements) > 1 and elements[-2] is not None):
        raise FormatError('The element array must end with two empty records')
    starts = set(lists(anim))
    for s in sprites:
        if not all(0 <= v <= 0xFFFF for v in (s['texture'], *s['uv'], *s['size'], s['flags'])):
            raise FormatError('A sprite value is out of range (0 to 65535)')
    for i, e in enumerate(elements):
        if e is None:continue
        where = f'element {i}'
        if e['type'] not in TYPES:raise FormatError(f'{where}: unknown type')
        if e['type'] in (1, 3) and not 0 <= e['ref'] < len(sprites):raise FormatError(f'{where}: no sprite {e["ref"]}')
        if e['type'] == 2 and e['ref'] not in starts:raise FormatError(f'{where}: {e["ref"]} does not start an element list')
        if e['type'] == 2 and i in list_members(anim, e['ref']):raise FormatError(f'{where}: a list cannot hold itself')
        if not e['rate'] or not all(math.isfinite(v) for v in (*e['size'], e['rate'], e['start'], e['in'], e['out'])):
            raise FormatError(f'{where}: the rate must not be 0 and every number must be finite')
        for name, keys in e['tracks'].items():
            if name not in VALUES:raise FormatError(f'{where}: unknown track {name}')
            if not keys:raise FormatError(f'{where}: the {name} track has no keys (remove the track instead)')
            last = -1.0
            for time, values in keys:
                if time < 0 or time < last:raise FormatError(f'{where}: {name} key times must be 0 or more and in order')
                if len(values) != VALUES[name] or not all(math.isfinite(v) for v in values):
                    raise FormatError(f'{where}: a {name} key needs {VALUES[name]} finite value(s)')
                last = time


# ---- evaluation (PSO3_AeTrack_Eval*) ----

def evaluate(keys, t):
    """The values of a track at time t: linear between keys, the first key's before them, the last's after."""
    if t <= keys[0][0]:return keys[0][1]
    for (t0, v0), (t1, v1) in zip(keys, keys[1:]):
        if t < t1:
            u = (t - t0) / (t1 - t0) if t1 > t0 else 0.0
            return tuple(a + u * (b - a) for a, b in zip(v0, v1))
    return keys[-1][1]


def local_time(e, t):
    return (t - e['start'] / e['rate']) * e['rate']


def live(e, t):
    at = local_time(e, t) + LIVE_EPSILON
    return e['in'] <= at < e['out']


def duration(anim, start, seen=None):
    """The time span a list shows anything in: the latest out-time over its elements (children included)."""
    seen = seen or set()
    if start in seen:return 0.0
    seen = seen | {start};best = 0.0
    for i in list_members(anim, start):
        e = anim['elements'][i]
        end = e['out'] / e['rate'] + e['start'] / e['rate'] if math.isfinite(e['out']) and e['out'] < 1e6 else 0.0
        best = max(best, end)
        if e['type'] == 2:
            best = max(best, min(end, duration(anim, e['ref'], seen) + e['start'] / e['rate']) if end else 0.0)
    return best


def _mul(a, b):
    return [[sum(a[r][k] * b[k][c] for k in range(3)) for c in range(3)] for r in range(3)]


def element_matrix(e, t):
    """The element's 3x3 matrix at its local time t (BuildElementXform)."""
    tr = e['tracks']
    px, py = e['size'][0] * 0.5, e['size'][1] * 0.5
    ox, oy = px, py
    if 'position' in tr:
        x, y = evaluate(tr['position'], t);ox, oy = ox + x, oy + y
    m = [[1, 0, ox], [0, 1, oy], [0, 0, 1]]
    if 'rotation' in tr:
        units = int(evaluate(tr['rotation'], t)[0] * 182.04444885253906)   # the game truncates to angle units
        a = units * 2 * math.pi / 65536
        m = _mul(m, [[math.cos(a), -math.sin(a), 0], [math.sin(a), math.cos(a), 0], [0, 0, 1]])
    if 'scale' in tr:
        sx, sy = evaluate(tr['scale'], t);m = _mul(m, [[sx, 0, 0], [0, sy, 0], [0, 0, 1]])
    bx, by = -px, -py
    if 'pivot' in tr:
        x, y = evaluate(tr['pivot'], t);bx, by = bx - x, by - y
    return _mul(m, [[1, 0, bx], [0, 1, by], [0, 0, 1]])


def _apply(m, x, y):
    return (m[0][0] * x + m[0][1] * y + m[0][2], m[1][0] * x + m[1][1] * y + m[1][2])


def draw_list(anim, start, t, matrix=None, colour=(1.0, 1.0, 1.0, 1.0), flags=0, quad=None, depth=0, hooks=None, path=()):
    """The quads a list draws at time t (DrawNode): [{'sprite', 'corners': 4 x (x, y) in (0,0) (0,h) (w,h) (w,0)
    order, 'colour': (r, g, b, a), 'flags', 'element', 'hook': bool}]. hooks: draw a hook's own sprite (the game
    shows what its code attaches there; the preview shows the placeholder sprite) when True."""
    matrix = matrix or [[1, 0, 0], [0, 1, 0], [0, 0, 1]]
    out = []
    if depth > 32:return out
    for i in list_members(anim, start):
        e = anim['elements'][i]
        lt = local_time(e, t)
        if not live(e, t):continue
        m = _mul(matrix, element_matrix(e, lt))
        r, g, b, a = colour
        if 'opacity' in e['tracks']:a *= evaluate(e['tracks']['opacity'], lt)[0]
        if 'colour' in e['tracks']:
            cr, cg, cb = evaluate(e['tracks']['colour'], lt);r, g, b = r * cr, g * cg, b * cb
        q = quad
        if q is None and 'corners' in e['tracks']:
            c = evaluate(e['tracks']['corners'], lt)
            q = [_apply(m, c[2 * k], c[2 * k + 1]) for k in range(4)]
        state = ((r, g, b, a), flags | e['flags'], q)
        if e['type'] == 1 or (e['type'] == 3 and hooks):
            s = anim['sprites'][e['ref']]
            w, h = s['size']
            corners = q or [_apply(m, x, y) for x, y in ((0, 0), (0, h), (w, h), (w, 0))]
            # flags: the element's (ORed down the lists: DrawNode) and the sprite's; additive only by the element's
            out.append({'sprite': e['ref'], 'corners': corners, 'colour': state[0], 'flags': state[1] | s['flags'],
                        'state_flags': state[1], 'element': i, 'hook': e['type'] == 3, 'path': path + (i,)})
        elif e['type'] == 2:
            out += draw_list(anim, e['ref'], lt, m, state[0], state[1], q, depth + 1, hooks, path + (i,))
    return out


def walk(anim, start, path=(), seen=None):
    """(record index, path of the list elements above it) of every element a list shows, depth first; a list that
    holds itself (directly or not) is not entered twice."""
    seen = seen or frozenset()
    if start in seen:return
    for i in list_members(anim, start):
        yield i, path
        e = anim['elements'][i]
        if e['type'] == 2:
            yield from walk(anim, e['ref'], path + (i,), seen | {start})


def context(anim, path, t):
    """(the matrix of the lists above an element, its list's time) at clip time t, for the element whose path (walk)
    this is: what its position track is measured in."""
    m = [[1, 0, 0], [0, 1, 0], [0, 0, 1]]
    for i in path:
        e = anim['elements'][i]
        t = local_time(e, t)
        m = _mul(m, element_matrix(e, t))
    return m, t


def move(anim, index, dx, dy, path, t):
    """Shift an element by (dx, dy) on the screen at clip time t: every key of its position track moves by the same
    amount in its list's space (a track with one key is added when it has none)."""
    m, _ = context(anim, path, t)
    a, b, c, d = m[0][0], m[0][1], m[1][0], m[1][1]
    det = a * d - b * c
    if abs(det) < 1e-9:raise FormatError('The lists above this element are scaled to nothing at this time')
    lx, ly = (d * dx - b * dy) / det, (-c * dx + a * dy) / det
    e = anim['elements'][index]
    keys = e['tracks'].get('position') or [(0.0, (0.0, 0.0))]
    e['tracks']['position'] = [(time, (x + lx, y + ly)) for time, (x, y) in keys]


def add_sprite(anim, like=None):
    """Append a sprite (a copy of sprite `like`, else a 64 x 64 one of texture 0); returns its index. Sprites are only
    ever appended: elements and the game's code address them by number."""
    s = dict(anim['sprites'][like]) if like is not None else {'texture': 0, 'uv': (0, 0, 64, 64), 'size': (64, 64), 'flags': 2}
    anim['sprites'].append(s)
    return len(anim['sprites']) - 1


# ---- preview (PIL) ----

def _homography(src, dst):
    """Coefficients for PIL's PERSPECTIVE transform mapping output points dst -> input points src."""
    rows, rhs = [], []
    for (x, y), (u, v) in zip(dst, src):
        rows.append([x, y, 1, 0, 0, 0, -u * x, -u * y]);rhs.append(u)
        rows.append([0, 0, 0, x, y, 1, -v * x, -v * y]);rhs.append(v)
    n = 8
    a = [row[:] + [r] for row, r in zip(rows, rhs)]
    for c in range(n):
        p = max(range(c, n), key=lambda r: abs(a[r][c]))
        if abs(a[p][c]) < 1e-12:return None
        a[c], a[p] = a[p], a[c]
        for r in range(n):
            if r != c:
                f = a[r][c] / a[c][c]
                a[r] = [x - f * y for x, y in zip(a[r], a[c])]
    return [a[i][n] / a[i][i] for i in range(n)]


def render(anim, textures, start, t, size=(640, 480), origin=(0, 0), hooks=True, background=(0, 0, 0, 0), highlight=None):
    """A PIL RGBA picture of list `start` at time t: textures = [PIL image per GVM texture]. origin: where the list's
    (0, 0) goes on the picture (the game's layer puts it; screens use the 640 x 480 frame). highlight: an element
    index whose quads get an outline."""
    from PIL import Image, ImageChops, ImageDraw
    canvas = Image.new('RGBA', size, background)
    ox, oy = origin
    for q in draw_list(anim, start, t, hooks=hooks):
        s = anim['sprites'][q['sprite']]
        if not 0 <= s['texture'] < len(textures):continue
        tex = textures[s['texture']]
        tw, th = tex.size
        u, v, du, dv = s['uv']
        x0, y0 = (u * UV_SCALE + UV_SCALE / 2) * tw, (v * UV_SCALE + UV_SCALE / 2) * th
        x1, y1 = (u + du) * UV_SCALE * tw, (v + dv) * UV_SCALE * th
        src = [(x0, y0), (x0, y1), (x1, y1), (x1, y0)]
        dst = [(x + ox, y + oy) for x, y in q['corners']]
        left, top = max(0, int(min(p[0] for p in dst))), max(0, int(min(p[1] for p in dst)))
        right, bottom = min(size[0], int(math.ceil(max(p[0] for p in dst)))), min(size[1], int(math.ceil(max(p[1] for p in dst))))
        if right <= left or bottom <= top:continue
        coeffs = _homography(src, [(x - left, y - top) for x, y in dst])
        if coeffs is None:continue
        piece = tex.transform((right - left, bottom - top), Image.PERSPECTIVE, coeffs, Image.BILINEAR)
        mask = Image.new('L', piece.size, 0)
        ImageDraw.Draw(mask).polygon([(x - left, y - top) for x, y in dst], fill=255)
        r, g, b, a = q['colour']
        bands = list(piece.split())
        for k, f in enumerate((r, g, b, a)):
            if f != 1.0:bands[k] = bands[k].point(lambda c, f=max(0.0, min(1.0, f)): int(c * f + 0.5))
        bands[3] = ImageChops.multiply(bands[3], mask)
        piece = Image.merge('RGBA', bands)
        if q['hook']:   # what the game's code attaches here; the preview shows the placeholder sprite, faded
            piece.putalpha(bands[3].point(lambda c: c // 3))
        if q['state_flags'] & 4:   # additive (DrawQuad: src alpha, dst one when the state's flags have 4)
            region = canvas.crop((left, top, right, bottom))
            add = Image.merge('RGB', [ImageChops.multiply(c, piece.split()[3]) for c in piece.split()[:3]])
            rgb = ImageChops.add(region.convert('RGB'), add)
            region = Image.merge('RGBA', (*rgb.split(), region.split()[3]))
            canvas.paste(region, (left, top))
        else:
            canvas.alpha_composite(piece, (left, top))
    if highlight is not None:
        draw = ImageDraw.Draw(canvas)
        for q in draw_list(anim, start, t, hooks=True):
            if highlight in q['path']:   # the element, or every quad of a list element
                draw.polygon([(x + ox, y + oy) for x, y in q['corners']], outline=(255, 200, 0, 255))
    return canvas


# ---- the project (Edit -> UI Layout…) ----
#
# An edit is the whole .pae file (Project.pae_file): the stock file with the new animation block (pack). The GVM's
# textures stay where they are, so texture edits of the same package (Textures tab, Import Pictures…) build into it.

def load(report, project, asset_id):
    """(animation, the file as the project has it) of a .pae asset."""
    from .catalog import resolve
    key = str(asset_id)
    data = project.object(project.edits[key]) if project is not None and key in project.edits else bytes(resolve(report, asset_id))
    return decode(unpack(data)['anim']), data


def textures(report, project, asset_id):
    """[(name, PIL image)] of the package's textures in GVM order, with the project's texture edits."""
    from . import pae
    from .catalog import resolve
    from .formats import children
    from .textures import image
    gvm = next((a for a in report['assets'] if a.get('parent') == asset_id and a['kind'] == 'GVM texture bank'), None)
    if gvm is None:raise FormatError('This AE package has no textures')
    bank = project.bank_bytes(gvm['id']) if project is not None else bytes(resolve(report, gvm['id']))
    count = len(list(children('bank.gvm', bank)))
    names = pae.names_of(report, project, asset_id)
    out = []
    for i in range(count):
        try:
            picture = image(bank, i).convert('RGBA')
        except Exception:
            from PIL import Image
            picture = Image.new('RGBA', (8, 8), (255, 0, 255, 255))
        out.append((names[i] if i < len(names) else f'texture_{i:04d}', picture))
    return out


def apply(project, asset_id, anim):
    """Store the animation as the package's edit (one Undo step); an animation equal to the disc's removes the edit.
    Returns True when the project changed."""
    asset = project.report['assets'][asset_id]
    if not project.pae_file(asset):raise FormatError('Only .pae files of the disc can be edited here')
    stock = project.baseline(asset_id)
    block = encode(anim)
    edits = dict(project.edits);key = str(asset_id)
    if block == unpack(stock)['anim']:
        if key not in edits:return False
        edits.pop(key)
        project.change(edits, removing=(key,))
        return True
    data = pack(stock, block)
    if key in edits and project.object(edits[key]) == data:return False
    edits[key] = project.store(data)
    project.change(edits)
    return True


JSON_FORMAT = 'caelum-pae-animation'


def to_json(anim, name='', texture_names=()):
    """A readable copy of the animation (Export…): edit it in a text editor and bring it back with from_json."""
    import json
    elements = []
    for i, e in enumerate(anim['elements']):
        if e is None:
            elements.append(None);continue
        row = {'index': i, 'type': TYPES[e['type']], ('sprite' if e['type'] != 2 else 'list'): e['ref'], 'flags': e['flags'],
               'size': list(e['size']), 'rate': e['rate'], 'start': e['start'], 'in': e['in'], 'out': e['out'],
               'tracks': {k: [[t, *v] for t, v in keys] for k, keys in e['tracks'].items()}}
        if e['spare']:row['spare'] = e['spare']
        elements.append(row)
    doc = {'format': JSON_FORMAT, 'version': 1, 'package': name,
           'about': 'Element lists end with null. Tracks: key = [time, values...]: pivot / position / scale [t, x, y], '
                    'rotation [t, degrees], opacity [t, a], colour [t, r, g, b], corners [t, x0, y0, x1, y1, x2, y2, x3, y3]. '
                    'Sprite uv = [u, v, width, height] in texels of a 256-texel texture.',
           'textures': list(texture_names),
           'sprites': [{'index': i, 'texture': s['texture'], 'uv': list(s['uv']), 'size': list(s['size']), 'flags': s['flags']}
                       for i, s in enumerate(anim['sprites'])],
           'elements': elements, 'track_order': [list(k) for k in anim.get('order', [])]}
    return json.dumps(doc, indent=1, ensure_ascii=False)


def from_json(text):
    """The animation of a to_json file (checked)."""
    import json
    try:
        doc = json.loads(text)
    except ValueError as error:
        raise FormatError(f'Not a valid JSON file: {error}') from None
    if not isinstance(doc, dict) or doc.get('format') != JSON_FORMAT or doc.get('version') != 1:
        raise FormatError('Not an animation file exported by the UI Layout editor')
    kinds = {v: k for k, v in TYPES.items()}
    try:
        sprites = [{'texture': int(s['texture']), 'uv': tuple(int(v) for v in s['uv']), 'size': tuple(int(v) for v in s['size']),
                    'flags': int(s['flags'])} for s in doc['sprites']]
        elements = []
        for e in doc['elements']:
            if e is None:
                elements.append(None);continue
            kind = kinds[e['type']]
            elements.append({'type': kind, 'ref': int(e['list'] if kind == 2 else e['sprite']), 'flags': int(e.get('flags', 0)),
                             'spare': int(e.get('spare', 0)), 'size': tuple(float(v) for v in e['size']),
                             'rate': float(e['rate']), 'start': float(e['start']), 'in': float(e['in']), 'out': float(e['out']),
                             'tracks': {k: [(float(key[0]), tuple(float(v) for v in key[1:])) for key in keys]
                                        for k, keys in e.get('tracks', {}).items()}})
        order = [tuple(int(v) for v in k) for k in doc.get('track_order', [])]
    except (KeyError, TypeError, ValueError, IndexError) as error:
        raise FormatError(f'The animation file is incomplete: {error}') from None
    anim = {'sprites': sprites, 'elements': elements, 'order': order}
    check(anim)
    if any(s['uv'] and len(s['uv']) != 4 or len(s['size']) != 2 for s in sprites) or \
            any(e and len(e['size']) != 2 for e in elements):
        raise FormatError('A sprite needs uv [u, v, width, height] and size [width, height]')
    return anim
