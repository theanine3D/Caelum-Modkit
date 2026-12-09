"""Animated props (Props tab) on their node skeleton, with their motion: glTF export, motion import, the target the
skinned Replace Prop Model reads.

The game draws an animated prop with the motion traversal (Nj_DrawMotionTree / Nj_Motion_NodeTransform, ported in
caelum/port/render/ninja.c): every node of the model, one motion row per node (node flag 0x40 takes none), HIDE (8)
skipping only that node's own model and BREAK (0x10) pruning nothing. (On the disc's animated props this draws the
same triangles at rest as the static walk of model_export; checked over every one, 2026-11-08.)

Export (character_gltf with a one-part assembly, as the walking mekas and creatures): one joint per native node
(bones model_000, model_001, ... in walk order), each GX model's vertices rigid to the node that draws it (GX models
carry no weights; chunk models keep their own weights), vertex colours, the prop's texture file bound as the Props tab
binds it (own member, loader-opened or shared list, else by name), faces turned to their normals (props draw with
culling off). Units are metres (10 game units per metre, units.py), the unit Replace Prop Model reads. Animations: a one-key
"Rest pose", then the prop's node motion (props.catalog pairs it by name, or by the path object's creator) as
character_motion reads it from the ported code: positions / scales by the motion's interpolation mode (linear,
Nj_InterpSpline, x/y only), angles in either of the game's two key layouts, quaternion keys (Nj_InterpQuat +
Nj_QuatLerp, applied with MTXQuat 0x8031F188, port_MTXQuat).

Path objects (props.PATH_OBJECTS: the city ship, the lobby pigeons and crows) also fly a path: a motion whose first
row of positions NjMotion_SampleClamped 0x8019C5D0 samples. Each path becomes an animation "Path #k <name>" of the
node PATH_NODE above the skeleton: the path point per path frame and the heading toward the point a look-ahead further
(the record's +0xC), without the game's turn easing and banking.

Import: edited node animations go back into the prop's motion member (character_import.motion_edits with the prop as
a one-motion target, as the creature and item motions); edited paths into their path members (plan_paths); the
skinned model goes through prop_replacement with rig=True.
"""
import copy

from .formats import FormatError

from .units import EXPORT_METRES as METRES   # file units per game unit (10 game units per metre since 0.7.42)


def _current(report, project, asset_id):
    from .catalog import resolve
    if project is not None and str(asset_id) in project.edits:
        return project.object(project.edits[str(asset_id)])
    if project is not None and project.is_new_file(asset_id):   # a new scene's file (new_lobbies, new_scenes): its template
        template = project.template_of(asset_id)
        if template is not None:
            return _current(report, project, template)
    return resolve(report, asset_id)


def model_payload(data):
    """The GJCM / NJCM payload of a prop model file (one model chunk)."""
    from .model_export import bml, is_little_endian_nj, nj_to_gamecube
    chunks = [(m, p) for m, p in bml.iter_chunks(data) if m in (b'GJCM', b'NJCM')]
    if len(chunks) != 1:raise FormatError('Expected one model chunk in the prop file')
    magic, payload = chunks[0]
    if magic == b'NJCM' and is_little_endian_nj(payload):
        payload = nj_to_gamecube(payload)
    return bytes(payload)


def motion_of(report, row, project=None):
    """(decoded motion, '') for the prop's motion, or (None, reason)."""
    from . import character_motion as cm, character_assembly as ca
    if row.get('motion') is None:return None, 'the prop has no motion'
    try:
        motion = cm.decode_nmdm(_current(report, project, row['motion']))
    except FormatError as error:
        return None, str(error)
    nodes = ca.node_records(model_payload(_current(report, project, row['model'])))
    animated = sum(1 for n in nodes if not n['flags'] & 0x40)
    if len(motion['rows']) < animated:
        return None, f"the motion has {len(motion['rows'])} node rows for {animated} animated nodes"
    if any(n['flags'] & 0x400 for n in nodes):
        return None, 'the model has quaternion nodes'
    return motion, ''


def animated(report, row, project=None):
    """True when the prop has a node motion or a path the Modkit reads and writes (or, from model_motions.prop_row,
    motions that fit its skeleton)."""
    if row.get('motion_members'):
        return True
    if row.get('motion') is not None and motion_of(report, row, project)[0] is not None:
        return True
    return any(motion is not None for _, motion, _ in paths_of(report, row, project))


def animation_state(report, row, project=None):
    """(readable, reason): whether every animation of the prop is read (node motion and paths), and why not."""
    reasons = []
    if row.get('motion') is not None:
        motion, reason = motion_of(report, row, project)
        if motion is None:reasons.append(reason)
    for path, motion, reason in paths_of(report, row, project):
        if motion is None:reasons.append(f"{report['assets'][path['motion']]['name']}: {reason}")
    has = row.get('motion') is not None or bool(row.get('paths'))
    return has and not reasons, '; '.join(reasons)


def rest_groups(payload, orient=True, motion=None, frame=0):
    """Groups at rest or at a sampled motion pose (motion traversal: every node; HIDE skips its model)."""
    from . import model_export, ninja_reader as nj, character_assembly as ca
    groups = model_export.Groups(orient=orient)
    gx, chunk = nj.GXState(), nj.ChunkState()
    nodes = ca.rest_nodes(payload, motion=True)
    if motion is not None:
        from . import character_motion as cm
        worlds = cm.pose(payload, nodes, motion, frame)
        nodes = [dict(node, world_matrix=world) for node, world in zip(nodes, worlds)]
    for node in nodes:
        if node['model_offset'] and not node['flags'] & 8:
            if nj.is_chunk_model(payload, node['model_offset']):
                nj.read_chunk_model(payload, node['model_offset'], node['world_matrix'], chunk, groups.add)
            else:
                nj.read_gx_model(payload, node['model_offset'], node['world_matrix'], gx, groups.add)
    return groups


def preview_groups(data, motion_data, orient=True):
    """Runtime-visible endpoint of an animated reveal (photon chair), not its collapsed bind pose."""
    from . import character_motion as cm
    motion = cm.decode_nmdm(motion_data)
    return rest_groups(model_payload(data), orient=orient, motion=motion, frame=max(0, motion['frames']-1))


def _banks(report, project, row):
    """[(label, bytes)] and positional, as the Props tab binds the prop's textures (props.catalog)."""
    from . import model_export
    assets = report['assets']
    if row.get('bank') is not None:
        return [(assets[row['bank']]['name'], _current(report, project, row['bank']))], bool(row.get('positional'))
    banks, positional = model_export.candidate_banks(assets, assets[row['model']])
    return [(b['name'], _current(report, project, b['id'])) for b in banks], positional


def assembly(report, row, project=None, title=''):
    """The prop as a one-part assembly (character_catalog.npc_assembly's form) and the texture report."""
    import hashlib
    from . import model_export, character_assembly as ca
    assets = report['assets']
    data = _current(report, project, row['model'])
    payload = model_payload(data)
    nodes = ca.rest_nodes(payload, motion=True)
    banks, positional = _banks(report, project, row)
    groups = rest_groups(payload)
    _, textures, info = model_export.textured(data, banks, positional, groups=groups)
    images = {}
    for index, picture in textures.items():
        label, _, ordinal = info['sources'][index].rpartition('#')
        images[index] = (picture, {'bank': label, 'ordinal': int(ordinal), 'binding': 'position' if positional else 'name'})
    model = assets[row['model']];container = assets[row['file']]
    part = {'instance_id': f"{report['identity']['disc_id']}:prop:{model['name']}", 'source_asset': row['model'],
            'source_sha256': hashlib.sha256(data).hexdigest(), 'payload': payload, 'nodes': nodes, 'skin_records': [],
            'attachment_body_node': None, 'textures': [], 'motion': True, 'gx': True, 'texture_images': images}
    return ({'identity': {'disc': report['identity']['disc_id'], 'name': title or model['name'], 'class': 'prop',
                          'model': model['name'], 'container': container['name'] if container['id'] != model['id'] else None,
                          'evidence': 'props.json (Props tab)'},
             'parts': {'model': part}}, info)


def motion_entry(report, row, motion):
    name = report['assets'][row['motion']]['name']
    return {'name': f"#0 {name.rsplit('.', 1)[0]}"[:63], 'motion': motion,
            'source': {'library': 'bml', 'member': row['motion'], 'index': 0}}


# ---- path objects (props.PATH_OBJECTS: the city ship, the lobby pigeons) ----

PATH_TOLERANCE = 0.01   # game units: a path point that moved less than this is unchanged


def _record(report, address):
    """(speed, look-ahead) of a path record {+4 path frames per game frame, +0xC look-ahead} in the game DOL."""
    import struct
    from .character_catalog import GameDol
    from .props import _dol_bytes
    dol = GameDol(_dol_bytes(report))
    return tuple(struct.unpack('>f', struct.pack('>I', dol.u32(address + o)))[0] for o in (4, 0xC))


def paths_of(report, row, project=None):
    """[(path entry, decoded motion or None, reason)] of a path object's path motions."""
    from . import character_motion as cm
    out = []
    for path in row.get('paths') or ():
        try:
            motion = cm.decode_nmdm(_current(report, project, path['motion']))
            if not motion['rows'] or not motion['type'] & 1:raise FormatError('the path has no position keys')
            out.append((path, motion, ''))
        except FormatError as error:
            out.append((path, None, str(error)))
    return out


def path_point(payload, root, motion, frame):
    """The path position at `frame` as NjMotion_SampleClamped 0x8019C5D0 takes it (port_rnd_8019C5D0): the frame
    clamped to the last one, then the motion's first row through Nj_Motion_NodeTransform on the model's root node
    (positions by the motion's interpolation mode; the city ship's path is a Catmull-Rom spline)."""
    from . import character_motion as cm
    frame = min(frame, float(motion['frames'] - 1))
    return cm.row_values(payload, root, motion['rows'][0], motion, frame)[0]


def path_samples(payload, root, motion, look_ahead):
    """Per path frame (translation, rotation quaternion) of the flight: the point (path_point) and the heading toward
    the point a look-ahead further on, as TPathProjectileA/B_FollowPathAndSteer 0x8019ACA4 / 0x8019B3BC aim it:
    yaw = atan2(dx, dz) in Ninja angles (Nj_RotateY in the draws). The game also eases the turn (turn rate +0x10 of
    the record) and banks up to 45 degrees in turns; that steering state is left out of the file."""
    import math
    from . import character_motion as cm, ninja_reader as nj
    out = []
    for f in range(max(1, motion['frames'])):
        a = path_point(payload, root, motion, float(f))
        b = path_point(payload, root, motion, float(f) + look_ahead)
        dx, dz = b[0] - a[0], b[2] - a[2]
        yaw = int(math.atan2(dx, dz) * 65536 / (2 * math.pi)) if (dx or dz) else 0
        rotation = nj.rotation_xyz(0, yaw, 0, False)
        out.append((tuple(a), cm.quaternion_of(rotation)))
    return out


def path_tracks(report, row, project=None):
    """character_gltf root_tracks of a path object: one animation per path ("Path #k <motion name>")."""
    from . import character_assembly as ca
    payload = model_payload(_current(report, project, row['model']))
    root = ca.node_records(payload)[0]
    tracks, skipped = [], []
    for path, motion, reason in paths_of(report, row, project):
        name = report['assets'][path['motion']]['name']
        if motion is None:
            skipped.append(f'{name}: {reason}');continue
        _, look_ahead = _record(report, path['record'])
        tracks.append({'name': f"Path #{path['index']} {name.rsplit('.', 1)[0]}"[:63],
                       'samples': path_samples(payload, root, motion, look_ahead),
                       'source': {'library': 'path', 'member': path['motion'], 'index': path['index']}})
    return tracks, skipped


def export(report, project, row, title='', motions=True):
    """(GLB bytes, report): the prop on its node skeleton in metres, rest pose first, then its node motion and, for a
    path object, one animation per path (the node PATH_NODE above the skeleton flies it)."""
    from . import character_gltf
    asm, texture_info = assembly(report, row, project, title)
    moves, skipped, tracks, paths_skipped = None, '', None, []
    if motions and row.get('motion_members'):   # every motion that fits (model_motions.prop_row), as the preview shows
        from . import model_motions
        moves = model_motions.export_entries(report, project, row['motion_members']) or None
    elif motions:
        motion, skipped = motion_of(report, row, project)
        if motion is not None:
            moves = [motion_entry(report, row, motion)]
        if row.get('paths'):
            tracks, paths_skipped = path_tracks(report, row, project)
    if moves:   # one row per node a motion moves (flag 0x40 nodes take none): shorter motions do not fit this skeleton
        nodes = sum(1 for n in asm['parts']['model']['nodes'] if not n.get('flags', 0) & 0x40)
        fitting = [m for m in moves if len(m['motion']['rows']) >= nodes]
        if len(fitting) < len(moves) and not skipped:
            skipped = f'{len(moves) - len(fitting)} motion(s) have fewer tracks than the model has nodes'
        moves = fitting or None
    glb, info = character_gltf.export(asm, report, motions=moves, orient=True, unit=METRES, root_tracks=tracks or None)
    info['units'] = 'metres (10 game units per metre)'
    info['missing_textures'] = texture_info['missing']
    info['paths'] = len(tracks or [])
    if motions and skipped and row.get('motion') is not None:
        info['motion_left_out'] = skipped
    if paths_skipped:
        info['paths_left_out'] = paths_skipped
    return glb, info


def target(report, row, title=''):
    """The prop in the form character_import.motion_edits reads: its motion member as motion 0."""
    assets = report['assets']
    if row.get('motion') is None and not row.get('motion_members'):raise FormatError('This prop has no motion')
    members = row.get('motion_members') or [{'index': 0, 'asset': row['motion'], 'name': assets[row['motion']]['name']}]
    return {'name': title or assets[row['model']]['name'], 'cls': 'prop', 'kind': 'bml', 'model_asset': row['model'],
            'model_name': assets[row['model']]['name'], 'container': assets[row['file']]['name'], 'texture_asset': None,
            'texture_name': None, 'evidence': 'props.json (Props tab)', 'model_ordinal': 0, 'binding': 'positional',
            'motion_members': members}


def game_units(gltf, accessor, unit=None):
    """(gltf, accessor) in game units. character_import.parse_glb already converts every file it reads (units.py), so
    this only applies an explicit unit (kept for callers that pass one)."""
    if unit is None:
        return gltf, accessor
    scale = 1 / unit
    doc = copy.deepcopy(gltf)
    for node in doc.get('nodes', []):
        if 'matrix' in node:
            node['matrix'] = [v * scale if 12 <= k < 15 else v for k, v in enumerate(node['matrix'])]
        elif 'translation' in node:
            node['translation'] = [v * scale for v in node['translation']]
    outputs = {a['samplers'][c['sampler']]['output'] for a in doc.get('animations', []) for c in a.get('channels', [])
               if c.get('target', {}).get('path') == 'translation' and 0 <= c.get('sampler', -1) < len(a.get('samplers', []))}
    def scaled(index):
        values = accessor(index)
        return [tuple(v * scale for v in value) for value in values] if index in outputs else values
    return doc, scaled


def _path_animations(gltf):
    """{(member, index): animation} of the file's path animations (extras caelum_path, else the name "Path #k")."""
    import re
    out = {}
    for animation in gltf.get('animations') or []:
        source = (animation.get('extras') or {}).get('caelum_path')
        if isinstance(source, dict) and source.get('library') == 'path' and isinstance(source.get('index'), int):
            out[('index', source['index'])] = animation
            continue
        m = re.match(r'Path #(\d+)\b', animation.get('name') or '')
        if m:out[('index', int(m.group(1)))] = animation
    return out


def plan_paths(report, row, gltf, accessor, project=None):
    """(files, rows, refusals, notes) for the edited paths of a path object (accessor in game units, game_units()).
    A path is its motion's first row of positions; an edited one gets a key per path frame (a spline passes through
    its keys, so the game's path meets the file at every frame); its angle keys and the rest of the motion stay."""
    from . import character_motion as cm, character_assembly as ca, motion_import as mi, motion_writer as mw
    from .character_gltf import PATH_NODE
    animations = _path_animations(gltf)
    if not animations:return [], [], [], []
    node = next((i for i, n in enumerate(gltf.get('nodes', [])) if n.get('name') == PATH_NODE), None)
    if node is None:return [], [], [f'the file has path animations but no node "{PATH_NODE}"'], []
    payload = model_payload(_current(report, project, row['model']))
    root = ca.node_records(payload)[0]
    files, rows, refusals, notes = [], [], [], []
    stock_paths = {p['index']: (p, m, reason) for p, m, reason in paths_of(report, row, project)}
    for (_, index), animation in sorted(animations.items()):
        name = animation.get('name') or f'Path #{index}'
        if index not in stock_paths:
            refusals.append(f'"{name}": not a path this prop flies');continue
        path, stock, reason = stock_paths[index]
        if stock is None:
            refusals.append(f'"{name}": {reason}');continue
        track = rot = None
        for channel in animation.get('channels', []):
            t = channel.get('target', {})
            if t.get('node') != node:continue
            sampler = animation['samplers'][channel['sampler']]
            data = ([v[0] for v in accessor(sampler['input'])], [tuple(v) for v in accessor(sampler['output'])],
                    sampler.get('interpolation', 'LINEAR'))
            if t.get('path') == 'translation':track = data
            elif t.get('path') == 'rotation':rot = data
        if track is None:continue
        duration = track[0][-1] if track[0] else 0.0
        frames = max(1, int(round(duration * cm.FPS)) + 1) if duration > 0 else stock['frames']
        targets = [mi.sampler_value(*track, 'translation', f / cm.FPS) for f in range(frames)]
        moved = frames != stock['frames'] or any(
            max(abs(a - b) for a, b in zip(path_point(payload, root, stock, float(f)), targets[f])) > PATH_TOLERANCE
            for f in range(frames))
        if not moved:continue
        first = dict(stock['rows'][0], pos=[(f, tuple(cm._f32(c) for c in targets[f])) for f in range(frames)])
        motion = dict(stock, rows=[first] + list(stock['rows'][1:]), frames=frames)
        worst = max(max(abs(a - b) for a, b in zip(path_point(payload, root, motion, float(f)), targets[f])) for f in range(frames))
        if worst > PATH_TOLERANCE:
            refusals.append(f'"{name}": the game\'s path cannot follow it ({worst:.3f} units off; mode {cm.mode_of(stock)} keeps '
                            'only x and y)' if cm.mode_of(stock) == 2 else f'"{name}": the written path is {worst:.3f} units off')
            continue
        data = mw.encode_nmdm(motion)
        if cm.decode_nmdm(data) != motion:
            refusals.append(f'"{name}": self-check: the rewritten path does not read back');continue
        member = report['assets'][path['motion']]
        files.append({'part': 'motions', 'asset': member['id'], 'data': data, 'moved': 0, 'uvs': 0,
                      'asset_name': f"{member['name']} in {report['assets'][member['parent']]['name']}",
                      'users': [f"every {report['assets'][row['model']]['name']} flying this path"], 'motions': []})
        rows.append((index, name, 1, frames))
        if rot is not None:
            notes.append(f'"{name}": the game turns the prop along its path itself; rotations of {PATH_NODE} are not written')
    return files, rows, refusals, notes


def plan_motions(report, row, glb, project, title=''):
    """Edited prop animations in a GLB exported with export() -> the node motion member and, for a path object, the
    path members (one Undo step with apply_motions): {'kind': 'prop_motions', 'files', 'rows', 'refusals', 'notes',
    'animations', 'title'}."""
    from . import character_import as ci, character_assembly as ca, motion_import as mi
    if not animated(report, row, project):
        raise FormatError('This prop\'s animations are not ones the Modkit writes (' + (animation_state(report, row, project)[1] or 'none') + ')')
    gltf, accessor, _ = ci.parse_glb(glb, game_units=True)
    found = len(mi.file_animations(gltf, accessor)) + len(_path_animations(gltf))
    gltf, accessor = game_units(gltf, accessor)
    name = title or report['assets'][row['model']]['name']
    files, rows, refusals = [], [], []
    if row.get('motion_members') or (row.get('motion') is not None and motion_of(report, row, project)[0] is not None):
        entry = target(report, row, title)
        edits = {}
        if project is not None:
            for asset_id in [row['model']] + [m['asset'] for m in entry['motion_members']]:
                if str(asset_id) in project.edits:edits[asset_id] = project.object(project.edits[str(asset_id)])
        with ca.baseline(edits):
            asm, _ = assembly(report, row, project, title)
            node_files, rows, refusals = ci.motion_edits(report, entry, asm, gltf, accessor, kind='fld')
        files = node_files if isinstance(node_files, list) else ([node_files] if node_files else [])
        for f in files:
            f['users'] = [f"the prop {name} (every placement of it)"]
    path_files, path_rows, path_refusals, notes = plan_paths(report, row, gltf, accessor, project)
    return {'kind': 'prop_motions', 'files': files + path_files, 'rows': list(rows) + path_rows,
            'refusals': list(refusals) + path_refusals, 'notes': notes, 'animations': found, 'title': name}


def apply_motions(project, prepared):
    if prepared['refusals']:raise FormatError('Some animations cannot be written: ' + '; '.join(prepared['refusals'][:4]))
    if not prepared['files']:raise FormatError('No edited animations in this file')
    project.import_model_files([(f['asset'], f['data']) for f in prepared['files']])
    return len(prepared['files'])


def is_skinned(glb):
    """True when the GLB has a skinned mesh (modelled on the exported skeleton)."""
    from . import scene_import
    doc, _, _ = scene_import.parse(glb, replacement=True, skinned=True)
    return any('skin' in n and 'mesh' in n for n in doc.get('nodes', []))
