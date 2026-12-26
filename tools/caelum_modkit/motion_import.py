"""Edited character animations back into the game's motions (PlyMotionData.rlc).

An exported character carries its motions as glTF animations (character_gltf, motion_catalog.export_motions); each is
tied to its motion by extras.caelum_motion.chunk or by its name ("#193 ..."). On import every such animation is
sampled at the game's frames (30 per second, whatever rate the editor wrote), each body joint compared with the
motion as the game draws it (character_motion.rigid_locals). Joints that did not change keep their key lists exactly;
a changed joint gets a key per frame: its angles solved from the edited pose through the game's node transform
(translate, rotate XYZ / ZXY, scale, times the parent's world) and its position when it moved. Animations the file
does not have are left alone; so are all of them when the import is told to skip animations.

A motion that scales parts (character_motion.scales) is exported with scale channels and the game's own local transforms
(scaled_locals); such an animation (scaled_form) is compared and written back in that form, scale keys included
(edit_scaled). Files from before 2026-12-26 have no scale channels: they are read as before and keep the scale keys.
"""
import math
import re

from . import character_motion as cm, motion_catalog as mc
from .formats import FormatError

ROTATION_TOLERANCE = 2e-3      # radians: editor round trips stay far below
TRANSLATION_TOLERANCE = 2e-3   # model units (a player is about 20 tall)
NAME = re.compile(r'#(\d{3})\b')


TOWN_NAME = re.compile(r'Town #(\d+)')


def chunk_of(animation):
    """The motion an animation stands for: ('rlc', chunk) or ('town', index), from its extras or its name; else None."""
    source = (animation.get('extras') or {}).get('caelum_motion') or {}
    if isinstance(source, dict) and isinstance(source.get('chunk'), int):return ('rlc', source['chunk'])
    if isinstance(source, dict) and isinstance(source.get('index'), int) and source.get('library') == mc.TOWN:return ('town', source['index'])
    # A BML motion by the file it came from: the same motion has different indices in different exports (the Creatures
    # tab lists the card's motion files first, Export glTF… the model's own BML), so the member decides, the index only
    # when an older file has no member.
    if isinstance(source, dict) and source.get('library') == 'bml' and isinstance(source.get('member'), int):return ('member', source['member'])
    if isinstance(source, dict) and source.get('library') == 'bml' and isinstance(source.get('index'), int):return ('own', source['index'])
    name = animation.get('name') or ''
    m = NAME.match(name)
    if m:return ('rlc', int(m.group(1)))
    m = TOWN_NAME.match(name)
    if m:return ('town', int(m.group(1)))
    m = re.match(r'(?:Meka|Motion) #(\d+)', name)   # "Motion #3 walk_...": model_motions exports (extras lost on the way)
    return ('own', int(m.group(1))) if m else None


def _slerp(a, b, t):
    d = sum(x * y for x, y in zip(a, b))
    if d < 0:b, d = tuple(-x for x in b), -d
    if d > 0.9995:
        out = tuple(x + t * (y - x) for x, y in zip(a, b))
    else:
        th = math.acos(d);s = math.sin(th)
        out = tuple((math.sin((1 - t) * th) * x + math.sin(t * th) * y) / s for x, y in zip(a, b))
    n = math.sqrt(sum(c * c for c in out));return tuple(c / n for c in out)


SAME_TIME = 2e-5   # seconds (a frame is 0.04)


def sampler_value(times, values, interpolation, path, t):
    """glTF sampler at time t (LINEAR / STEP / CUBICSPLINE value part)."""
    if interpolation == 'CUBICSPLINE':values = values[1::3]
    if t <= times[0]:return values[0]
    if t >= times[-1]:return values[-1]
    hi = next(i for i, x in enumerate(times) if x >= t);lo = hi - 1
    if times[hi] - t < SAME_TIME:return values[hi]   # on a key: file times are 32-bit, and the key before may be far off
    if t - times[lo] < SAME_TIME:return values[lo]
    if interpolation == 'STEP' or times[hi] == times[lo]:return values[lo]
    u = (t - times[lo]) / (times[hi] - times[lo])
    if path == 'rotation':return _slerp(values[lo], values[hi], u)
    return tuple(a + u * (b - a) for a, b in zip(values[lo], values[hi]))


def file_animations(gltf, accessor):
    """{chunk: (animation name, {node index: {path: (times, values, interpolation)}}, duration)}."""
    out = {}
    for animation in gltf.get('animations') or []:
        chunk = chunk_of(animation)
        if chunk is None:continue
        tracks, duration = {}, 0.0
        for channel in animation.get('channels', []):
            target = channel.get('target', {});path = target.get('path')
            if path not in ('translation', 'rotation', 'scale') or 'node' not in target:continue
            sampler = animation['samplers'][channel['sampler']]
            times = [v[0] for v in accessor(sampler['input'])];values = [tuple(v) for v in accessor(sampler['output'])]
            tracks.setdefault(target['node'], {})[path] = (times, values, sampler.get('interpolation', 'LINEAR'))
            duration = max(duration, times[-1] if times else 0.0)
        if chunk in out:raise FormatError(f'Two animations name motion {chunk}')
        if (animation.get('extras') or {}).get('caelum_scale'):tracks['scaled'] = True
        out[chunk] = (animation.get('name') or f'#{chunk:03d}', tracks, duration)
    return out


def _angle_between(q1, q2):
    d = abs(sum(a * b for a, b in zip(q1, q2)))
    return 2 * math.acos(min(1.0, d))


def _euler_options(r, zxy):
    """Euler angle triples (radians) of a row-vector rotation in ninja_reader.rotation_xyz's convention."""
    clamp = lambda v: max(-1.0, min(1.0, v))
    if not zxy:   # R = Rx Ry Rz: R[0][2] = -sy, R[1][2] = sx cy, R[2][2] = cx cy, R[0][1] = cy sz, R[0][0] = cy cz
        y = math.asin(clamp(-r[0][2]))
        options = []
        for yy in (y, math.pi - y):
            cy = math.cos(yy)
            if abs(cy) < 1e-9:
                options.append((math.atan2(-r[2][1], r[1][1]), yy, 0.0));continue
            options.append((math.atan2(r[1][2] / cy, r[2][2] / cy), yy, math.atan2(r[0][1] / cy, r[0][0] / cy)))
        return options
    # R = Rz Rx Ry: R[2][1] = -sx, R[2][0] = cx sy, R[2][2] = cx cy, R[0][1] = sz cx, R[1][1] = cz cx
    x = math.asin(clamp(-r[2][1]))
    options = []
    for xx in (x, math.pi - x):
        cx = math.cos(xx)
        if abs(cx) < 1e-9:
            options.append((xx, math.atan2(-r[0][2], r[0][0]), 0.0));continue
        options.append((xx, math.atan2(r[2][0] / cx, r[2][2] / cx), math.atan2(r[0][1] / cx, r[1][1] / cx)))
    return options


def _bams(radians, near):
    """The integer angle closest to `near` (mod 65536), as the s16 the compact keys store."""
    v = int(round(radians * 65536 / (2 * math.pi)))
    v += round((near - v) / 65536) * 65536
    return ((v + 0x8000) & 0xFFFF) - 0x8000


def _t3(m):
    return [[m[j][i] for j in range(3)] for i in range(3)]


def _inv3(m):
    a = m
    det = (a[0][0] * (a[1][1] * a[2][2] - a[1][2] * a[2][1]) - a[0][1] * (a[1][0] * a[2][2] - a[1][2] * a[2][0])
           + a[0][2] * (a[1][0] * a[2][1] - a[1][1] * a[2][0]))
    if abs(det) < 1e-20:raise FormatError('Singular node matrix')
    return [[(a[(j + 1) % 3][(i + 1) % 3] * a[(j + 2) % 3][(i + 2) % 3] - a[(j + 1) % 3][(i + 2) % 3] * a[(j + 2) % 3][(i + 1) % 3]) / det
             for j in range(3)] for i in range(3)]


def _quat_matrix(q):
    """Row-vector 3x3 of a glTF (x, y, z, w) quaternion (inverse of character_motion.quaternion_of)."""
    x, y, z, w = q
    col = [[1 - 2 * (y * y + z * z), 2 * (x * y - z * w), 2 * (x * z + y * w)],
           [2 * (x * y + z * w), 1 - 2 * (x * x + z * z), 2 * (y * z - x * w)],
           [2 * (x * z - y * w), 2 * (y * z + x * w), 1 - 2 * (x * x + y * y)]]
    return _t3(col)


def _rigid_error(ang, zxy, scale, pw, target_r):
    """Rotation (radians) between the rigid world a node gets with these Ninja angles (S R Pw, orthonormalised, as
    rigid_locals / check measure it) and the target rigid world."""
    rot3 = cm._rot3(*ang, zxy)
    try:
        got = cm._orthonormal(cm._m3([[scale[i] * rot3[i][j] for j in range(3)] for i in range(3)], pw))
    except FormatError:   # scaled to nothing: compared without the scales, as rigid_locals does
        got = cm._orthonormal(cm._m3(rot3, cm._orthonormal(pw)))
    d = cm._m3(got, _t3(target_r))
    return math.acos(max(-1.0, min(1.0, (d[0][0] + d[1][1] + d[2][2] - 1) / 2)))


def _refine(starts, zxy, scale, pw, target_r):
    """The Ninja angles (BAMS) closest to the target rigid world: coordinate descent from each start, steps halving
    from 4096 to 1. For a node under a parent with a non-uniform (animated) scale the closed form above is only an
    estimate: there the parent's shear turns the child, and the estimate could land a whole turn of the shear away
    (a scale-animated creature part was 68 degrees off, 2026-11-24)."""
    best = None
    for start in starts:
        ang = list(start);err = _rigid_error(ang, zxy, scale, pw, target_r)
        step = 4096
        while step >= 1:
            improved = True
            while improved:
                improved = False
                for axis in range(3):
                    for sign in (1, -1):
                        trial = list(ang);trial[axis] += sign * step
                        e = _rigid_error(trial, zxy, scale, pw, target_r)
                        if e < err - 1e-12:
                            ang, err, improved = trial, e, True
            step //= 2
        if best is None or err < best[1]:
            best = (tuple(ang), err)
    return best


SCALE_TOLERANCE = 2e-3


def scaled_form(payload, nodes, stock, joint_nodes, tracks):
    """True when the file's animation has the scaled form (character_motion.scaled_locals): the motion scales parts, and
    the file says so (extras caelum_scale) or, when an editor dropped the extras, scales a joint."""
    said = tracks.get('scaled') or any(max(abs(c - 1.0) for c in value) > SCALE_TOLERANCE for node in joint_nodes
                                       for value in tracks.get(node, {}).get('scale', ((), ()))[1])
    return bool(said) and cm.scales(payload, nodes, stock)


def target_of(joint_nodes, rest, tracks):
    """(joint, frame) -> the file's (translation, rotation, scale) of the joint."""
    def at(k, f):
        node = joint_nodes[k];tr = tracks.get(node, {});t = f / cm.FPS
        return (tuple(sampler_value(*tr['translation'], 'translation', t) if 'translation' in tr else rest[node][0]),
                tuple(sampler_value(*tr['rotation'], 'rotation', t) if 'rotation' in tr else rest[node][1]),
                tuple(sampler_value(*tr['scale'], 'scale', t) if 'scale' in tr else (1.0, 1.0, 1.0)))
    return at


def _resized(a, b):
    """How far two scales are apart, in proportion for large ones (the photon chairs open from 1e-5 to 1: a joint scale of
    100,000 over the rest pose)."""
    return max(abs(x - y) / max(1.0, abs(x)) for x, y in zip(a, b))


def _hidden(scale):
    return min(abs(c) for c in scale) < 1e-6


def edit_scaled(payload, nodes, stock, joint_nodes, rest, tracks, frames):
    """edit() for an animation in the scaled form: each changed joint's own position, angles and scale follow from its
    local transform directly (scaled_locals turned round), so no joint depends on another."""
    at = target_of(joint_nodes, rest, tracks);bases = cm.rest_frames(nodes)
    wanted = [[at(k, f) for k in range(len(nodes))] for f in range(frames)]
    have = [cm.scaled_locals(payload, nodes, stock, min(f, stock['frames'] - 1), bases) for f in range(frames)]
    row_of, count = {}, 0
    for k, node in enumerate(nodes):
        if not node['flags'] & 0x40:row_of[k] = count;count += 1
    apart = lambda a, b: max(abs(x - y) for x, y in zip(a, b))
    turned = {k for k in range(len(nodes)) if any(not _hidden(have[f][k][2]) and not _hidden(wanted[f][k][2]) and
              _angle_between(have[f][k][1], wanted[f][k][1]) > ROTATION_TOLERANCE for f in range(frames))}
    moved = {k for k in range(len(nodes)) if any(apart(have[f][k][0], wanted[f][k][0]) > TRANSLATION_TOLERANCE for f in range(frames))}
    sized = {k for k in range(len(nodes)) if any(_resized(have[f][k][2], wanted[f][k][2]) > SCALE_TOLERANCE for f in range(frames))}
    fixed = [k for k in turned | moved | sized if k not in row_of]
    if fixed:
        raise FormatError(f'the game does not animate node {nodes[fixed[0]]["index"]} of this model')
    if frames != stock['frames']:   # every keyed node follows the new length
        for k, r in row_of.items():
            row = stock['rows'][r]
            if row['pos']:moved.add(k)
            if row['ang'] or row.get('quat'):turned.add(k)
            if row.get('scl'):sized.add(k)
    changed = turned | moved | sized
    if not changed:return None, [], frames
    if turned and not stock['type'] & 0x2002:
        raise FormatError('this motion has no rotation keys, so a turned bone cannot be written')
    if moved and not stock['type'] & 1:
        raise FormatError('this motion has no position keys, so a moved bone cannot be written')
    quaternions = bool(stock['type'] & 0x2000)
    identity = [[1.0, 0.0, 0.0], [0.0, 1.0, 0.0], [0.0, 0.0, 1.0]]
    rows = [dict(r) for r in stock['rows']]
    for k in changed:
        node, r = nodes[k], row_of[k];stock_row = stock['rows'][r]
        base = bases[node['parent']][0] if node['parent'] is not None else identity
        own = cm.node_values(payload, node)
        pos, ang, scl = [], [], []
        for f in range(frames):
            t, q, s = wanted[f][k];sf = min(f, stock['frames'] - 1)
            stock_ang = cm.angles(stock_row['ang'], sf) if stock_row['ang'] else own[1]
            pos.append((f, tuple(cm._f32(t[0] * base[0][j] + t[1] * base[1][j] + t[2] * base[2][j]) for j in range(3))))
            matrix = _quat_matrix(q)
            local = cm._m3(cm._m3(bases[k][1], [[s[i] * matrix[i][j] for j in range(3)] for i in range(3)]), base)
            size = [math.sqrt(sum(c * c for c in v)) for v in local]
            sign = [-1.0 if s[i] * own[2][i] < 0 else 1.0 for i in range(3)]
            scl.append((f, tuple(cm._f32(a * b) for a, b in zip(size, sign))))
            if min(size) < 1e-6:   # nothing to see at this frame: the game's own angle is kept
                ang.append((f, stock_ang if not quaternions else cm.quaternion_key(stock_row['quat'], sf) if stock_row.get('quat') else (1.0, 0.0, 0.0, 0.0)))
                continue
            rot = cm._orthonormal([[c * g for c in v] for v, g in zip(local, sign)])
            if quaternions:
                x, y, z, w = cm.quaternion_of([v + [0.0] for v in rot] + [[0, 0, 0, 1]])
                key = tuple(cm._f32(c) for c in (w, x, y, z))
                if ang and sum(a * b for a, b in zip(ang[-1][1], key)) < 0:key = tuple(-c for c in key)
                ang.append((f, key))
            else:
                near = ang[-1][1] if ang else stock_ang
                best = min(_euler_options(rot, node['flags'] & 0x20), key=lambda e: sum(
                    abs(((_bams(a, b) - b + 0x8000) & 0xFFFF) - 0x8000) for a, b in zip(e, near)))
                ang.append((f, tuple(_bams(a, b) for a, b in zip(best, near))))
        if k in moved:rows[r]['pos'] = pos
        if k in turned:rows[r]['quat' if quaternions else 'ang'] = ang
        if k in sized:rows[r]['scl'] = scl
    return dict(stock, rows=rows, frames=frames), sorted(changed), frames


def check_scaled(payload, nodes, motion, target, frames):
    """check() for the scaled form: the largest rotation, translation and scale errors."""
    bases = cm.rest_frames(nodes);worst = [0.0, 0.0, 0.0]
    for f in range(frames):
        for k, (t, q, s) in enumerate(cm.scaled_locals(payload, nodes, motion, f, bases)):
            tt, tq, ts = target(k, f)
            if not _hidden(s) and not _hidden(ts):worst[0] = max(worst[0], _angle_between(q, tq))
            worst[1] = max(worst[1], max(abs(a - b) for a, b in zip(t, tt)))
            worst[2] = max(worst[2], _resized(s, ts))
    return tuple(worst)


def edit(payload, nodes, stock, joint_nodes, rest, tracks, duration, node_names=None):
    """(new motion or None when unchanged, changed node indices, frames). joint_nodes: body node index -> file node;
    rest: file node -> (translation, rotation) rest TRS (used where a joint has no channel)."""
    frames = max(1, int(round(duration * cm.FPS)) + 1) if duration > 0 else stock['frames']
    if scaled_form(payload, nodes, stock, joint_nodes, tracks):
        return edit_scaled(payload, nodes, stock, joint_nodes, rest, tracks, frames)
    resized = frames != stock['frames']
    def local(k, f):
        node = joint_nodes[k];tr = tracks.get(node, {});t = f / cm.FPS
        trans = sampler_value(*tr['translation'][:3], 'translation', t) if 'translation' in tr else rest[node][0]
        rot = sampler_value(*tr['rotation'][:3], 'rotation', t) if 'rotation' in tr else rest[node][1]
        return tuple(trans), tuple(rot)
    targets = [[local(k, f) for k in range(len(nodes))] for f in range(frames)]
    stock_locals = [cm.rigid_locals(payload, nodes, stock, min(f, stock['frames'] - 1)) for f in range(frames)]
    changed = set()
    for k in range(len(nodes)):
        for f in range(frames):
            (t0, q0), (t1, q1) = stock_locals[f][k], targets[f][k]
            if _angle_between(q0, q1) > ROTATION_TOLERANCE or max(abs(a - b) for a, b in zip(t0, t1)) > TRANSLATION_TOLERANCE:
                changed.add(k);break
    if resized:   # every keyed node follows the new length
        changed |= {k for k, row in enumerate(stock['rows']) if row['pos'] or row['ang'] or row.get('quat')}
    quaternions = bool(stock['type'] & 0x2000)
    if changed and not stock['type'] & 0x2002:
        raise FormatError('this motion has no rotation keys (position only), so a turned bone cannot be written')
    if not changed:return None, [], frames
    moved = {k for k in changed if any(max(abs(a - b) for a, b in zip(stock_locals[f][k][0], targets[f][k][0])) > TRANSLATION_TOLERANCE
                                       for f in range(frames))} | {k for k in changed if stock['rows'][k]['pos']}
    rows = [dict(r, pos=list(r['pos']), ang=list(r['ang'])) for r in stock['rows']]   # scale keys ('scl') kept as they are
    for k in changed:
        rows[k]['ang'] = [];rows[k]['pos'] = [] if k in moved else rows[k]['pos']
        if quaternions:rows[k]['quat'] = []
    for f in range(frames):
        # target rigid worlds from the file's joints
        tworld = []
        for k, node in enumerate(nodes):
            t, q = targets[f][k];r = _quat_matrix(q)
            if node['parent'] is None:tworld.append((r, list(t)))
            else:
                pr, pt = tworld[node['parent']]
                tworld.append((cm._m3(r, pr), [t[0] * pr[0][j] + t[1] * pr[1][j] + t[2] * pr[2][j] + pt[j] for j in range(3)]))
        # the game's worlds with the new values, node by node
        worlds, row = [], 0
        for k, node in enumerate(nodes):
            pos, ang, scale = cm.node_values(payload, node)
            stock_row = stock['rows'][k];sf = min(f, stock['frames'] - 1)
            sang = cm.angles(stock_row['ang'], sf) if stock_row['ang'] else ang
            pos, stock_rot, scale = cm.row_values(payload, node, stock_row, stock, sf)
            pw, pt = (worlds[node['parent']] if node['parent'] is not None else ([[1, 0, 0], [0, 1, 0], [0, 0, 1]], [0.0, 0.0, 0.0]))
            try:
                degenerate = False
                cm._orthonormal(cm._m3([[scale[i] * stock_rot[i][j] for j in range(3)] for i in range(3)], pw))
            except FormatError:
                degenerate = True   # a part scaled to nothing at this frame: nothing to see, the game's angle is kept
            if k in changed and degenerate and not quaternions:
                rows[k]['ang'].append((f, tuple(sang)))
                if k in moved:
                    rows[k]['pos'].append((f, tuple(cm._f32(c) for c in pos)))
                rot3 = stock_rot
            elif k in changed:
                target_r, target_t = tworld[k]
                pr = cm._orthonormal(pw)
                want = cm._m3(target_r, _t3(pr))       # the rotation wanted relative to the parent's rigid world
                rot = want
                for _ in range(6):                    # node scale / parent scale: correct until rigid(S R Pw) = target
                    got = cm._orthonormal(cm._m3([[scale[i] * rot[i][j] for j in range(3)] for i in range(3)], pw))
                    effective = cm._m3(got, _t3(pr))   # = rot D, D the distortion the scales add
                    distortion = cm._m3(_t3(rot), effective)
                    rot = cm._orthonormal(cm._m3(want, _t3(distortion)))
                zxy = node['flags'] & 0x20
                if quaternions:   # a Ninja quaternion key (w, x, y, z) whose MTXQuat rotation is `rot`
                    x, y, z, w = cm.quaternion_of([r_ + [0.0] for r_ in rot] + [[0, 0, 0, 1]])
                    key = tuple(cm._f32(c) for c in (w, x, y, z))
                    if rows[k]['quat'] and sum(a * b for a, b in zip(rows[k]['quat'][-1][1], key)) < 0:
                        key = tuple(-c for c in key)   # keep neighbouring keys on one side
                    rows[k]['quat'].append((f, key))
                    rot3 = cm.quaternion_rotation(key)
                else:
                    best = min(_euler_options(rot, zxy), key=lambda e: sum(abs(((_bams(a, s) - s + 0x8000) & 0xFFFF) - 0x8000) for a, s in zip(e, sang)))
                    ang = tuple(_bams(a, s) for a, s in zip(best, sang))
                    if _rigid_error(ang, zxy, scale, pw, target_r) > ROTATION_TOLERANCE / 4:
                        starts = [ang, tuple(sang)] + [tuple(_bams(a, s) for a, s in zip(e, sang)) for e in _euler_options(rot, zxy)]
                        ang = _refine(starts, zxy, scale, pw, target_r)[0]
                    rows[k]['ang'].append((f, ang))
                    rot3 = cm._rot3(*ang, zxy)
                if k in moved:
                    inv = _inv3(pw);d = [target_t[i] - pt[i] for i in range(3)]
                    pos = tuple(cm._f32(d[0] * inv[0][j] + d[1] * inv[1][j] + d[2] * inv[2][j]) for j in range(3))   # stored as f32
                    rows[k]['pos'].append((f, pos))
            else:
                rot3 = stock_rot
            lm = [[scale[i] * rot3[i][j] for j in range(3)] for i in range(3)]
            world = cm._m3(lm, pw)
            t = [pos[0] * pw[0][j] + pos[1] * pw[1][j] + pos[2] * pw[2][j] + pt[j] for j in range(3)]
            worlds.append((world, t))
    motion = dict(stock, rows=rows, frames=frames)
    return motion, sorted(changed), frames


def check(payload, nodes, motion, targets_fn, frames):
    """Largest rotation (radians) and translation error of the written motion against the file, over all frames."""
    worst_r = worst_t = 0.0
    for f in range(frames):
        got = cm.rigid_locals(payload, nodes, motion, f)
        for k, (t, q) in enumerate(got):
            tt, tq = targets_fn(k, f)
            worst_r = max(worst_r, _angle_between(q, tq));worst_t = max(worst_t, max(abs(a - b) for a, b in zip(t, tt)))
    return worst_r, worst_t
