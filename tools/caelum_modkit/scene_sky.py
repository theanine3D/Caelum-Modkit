"""Scene skies (TSceneSora): import an animated sky GLB into a scene's sky files.

A scene's sky is three files beside its render REL: <stem>s.gj (the model), <stem>s.gvm (its textures, bound by
position) and, for most skies, <stem>s.njm (its motion). The game builds the sky in PSO3_TSceneSora_Ctor 0x8011F9FC
(port/battle/battle6a.c: the model and the motion come from one resource; no motion file, no motion) and draws it in
PSO3_TSceneSora_Render 0x8011F870 (port/battle/battle1.c): Nj_DrawMotion 0x8038AFF0 with the motion at the frame
PSO3_TSceneSora_Update 0x8011F8F4 advances (wrapping at the motion's last frame), or Nj_DrawObject without a motion
(then the sky turns about Y by one step a frame in sub-scenes 1 and 2). A motion is applied node by node, so the
model and its motion must fit (one motion row per animated node).

Export: Export glTF… on the sky model gives it on its node skeleton with its motion (model_motions.export_glb; the
sky's own motion is model_motions rule 0). Import (Import Scene GLB… on the scene, or on the sky model):
- the GLB's source sky (extras parts.model.source_asset of the export) becomes the base: when it is another scene's
  sky (r_map_04s.gj into a lobby), its skeleton, motion and textures come with it;
- the model: the base model as it is when the GLB's meshes, materials and images are those of a fresh export of the
  base, else rebuilt from the GLB (prop_replacement, skinned to the base's skeleton when the GLB has a skin);
- the motion: the base motion, with the GLB's edited animation written into it (prop_rig.plan_motions);
- everything goes into this scene's sky files, as one Undo step.
"""
import copy
import hashlib
import json
import struct

from .formats import FormatError


def sha(data):return hashlib.sha256(data).hexdigest()


def sky_root(report, asset):
    """'<folder>/<stem>' of a scene render REL or sky file (Scene/map_cardlobby06 for map_cardlobby06n.rel), or None."""
    import re
    name = asset['name'].replace('\\', '/')
    match = re.fullmatch(r'(?i)(.*?)(n\.rel|s\.gj|s\.gvm|s\.njm)', name)
    if not match or asset.get('parent') is not None:return None
    if match.group(2).lower() == 'n.rel' and asset['kind'] != 'Scene render/set REL':return None
    return match.group(1)


def sky_files(report, asset):
    """{'model', 'bank', 'motion'}: the scene's sky assets (None where a file is missing)."""
    root = sky_root(report, asset)
    if root is None:return {'model': None, 'bank': None, 'motion': None}
    from .asset_links import index
    ix = index(report)
    def top(path):
        found = ix.top(path)
        return report['assets'][found if isinstance(found, int) else found['id']] if found is not None else None
    return {'model': top(root + 's.gj'), 'bank': top(root + 's.gvm'), 'motion': top(root + 's.njm')}


def is_sky(report, asset):
    """A scene's sky model (Scene/<stem>s.gj with its scene beside it)."""
    if asset['kind'] != 'Ninja model' or asset.get('parent') is not None or not asset['name'].lower().endswith('s.gj'):return False
    root = sky_root(report, asset)
    if root is None:return False
    from .asset_links import index
    return index(report).top(root + 'n.rel') is not None or root.lower().startswith('scene/')


def source_of(doc):
    """The asset id the GLB was exported from (character_gltf extras parts.model.source_asset), or None."""
    def find(extras):
        if not isinstance(extras, dict):return None
        for holder in (extras.get('caelum_modkit'), extras):
            if isinstance(holder, dict):
                part = (holder.get('parts') or {}).get('model') if isinstance(holder.get('parts'), dict) else None
                if isinstance(part, dict) and type(part.get('source_asset')) is int:return part['source_asset']
        return None
    for scene in doc.get('scenes', []):
        found = find(scene.get('extras') if isinstance(scene, dict) else None)
        if found is not None:return found
    found = find((doc.get('asset') or {}).get('extras'))
    if found is not None:return found
    for node in doc.get('nodes', []):
        if 'mesh' in node:
            found = find(node.get('extras'))
            if found is not None:return found
    return None


def is_model_glb(glb):
    """True when the GLB is a model export (one model on its node skeleton, character_gltf), not a scene export."""
    try:
        n = struct.unpack_from('<I', glb, 12)[0];doc = json.loads(glb[20:20 + n])
    except (struct.error, ValueError, UnicodeError):
        return False
    if source_of(doc) is not None:return True
    from . import bone_names
    bone_names.to_numbered(doc)
    names = [node.get('name', '') for node in doc.get('nodes', []) if isinstance(node, dict)]
    return bool(doc.get('skins')) and any(str(n).startswith('model_000') for n in names)


def geometry_key(glb):
    """A digest of what a model import reads from a GLB: every mesh primitive's attribute and index data, its
    material, and the images the materials use. Two GLBs with equal keys import as the same model."""
    from . import scene_import
    doc, _, _ = scene_import.parse(glb, replacement=True, skinned=True)
    n = struct.unpack_from('<I', glb, 12)[0];binary = glb[28 + n:]
    from .character_import import COMPONENT, WIDTH
    views = doc.get('bufferViews', [])
    def accessor_bytes(index):
        a = doc['accessors'][index];view = views[a['bufferView']]
        unit = COMPONENT[a['componentType']][1] * WIDTH[a['type']];stride = view.get('byteStride', unit)
        start = view.get('byteOffset', 0) + a.get('byteOffset', 0)
        return b''.join(binary[start + i * stride:start + i * stride + unit] for i in range(a['count']))
    def image_bytes(index):
        view = views[doc['images'][index]['bufferView']]
        return binary[view.get('byteOffset', 0):view.get('byteOffset', 0) + view['byteLength']]
    digest = hashlib.sha256()
    for mesh in doc.get('meshes', []):
        for primitive in mesh['primitives']:
            for key in sorted(primitive['attributes']):
                digest.update(key.encode());digest.update(accessor_bytes(primitive['attributes'][key]))
            if 'indices' in primitive:digest.update(b'I' + accessor_bytes(primitive['indices']))
            digest.update(b'M%d' % primitive.get('mode', 4))
            if 'material' in primitive:
                material = copy.deepcopy(doc['materials'][primitive['material']])
                material.pop('name', None)
                texture = (material.get('pbrMetallicRoughness') or {}).get('baseColorTexture')
                if isinstance(texture, dict):
                    source = doc['textures'][texture['index']]
                    digest.update(image_bytes(source['source']))
                    if 'sampler' in source:digest.update(json.dumps(doc['samplers'][source['sampler']], sort_keys=True).encode())
                digest.update(json.dumps(material, sort_keys=True, default=str).encode())
    for node in doc.get('nodes', []):   # where the meshes sit (Blender may move the object)
        if 'mesh' in node:digest.update(json.dumps({k: node.get(k) for k in ('matrix', 'translation', 'rotation', 'scale', 'skin')}, sort_keys=True).encode())
    return digest.hexdigest()


def still_motion(model_data):
    """A two-frame motion with empty key lists for every animated node: every node keeps its own transform (for a
    sky without a motion going into a scene that has a motion file)."""
    from . import model_motions, motion_writer
    count = model_motions.animated_nodes(model_data)
    if not count:raise FormatError('The sky model cannot be read')
    return motion_writer.encode_nmdm({'frames': 2, 'type': 3, 'elements': 2, 'angle_stride': 16,
                                      'rows': [{'pos': [], 'ang': []} for _ in range(count)]})


def plan(report, project, asset_id, glb):
    """{'kind': 'scene_sky', 'target', 'source', 'files': [(asset id, bytes, label)], 'notes', ...} for one Undo step
    (apply). asset_id: a scene render REL or its sky model."""
    from . import scene_import, model_motions, prop_rig, prop_replacement, character_motion as cm, model_export
    if project is None:raise FormatError('Open a project first')
    assets = report['assets']
    if type(asset_id) is not int or not 0 <= asset_id < len(assets):raise FormatError('Invalid scene asset')
    asset = assets[asset_id]
    slot = sky_files(report, asset)
    if slot['model'] is None:raise FormatError(f'{asset["name"]} has no sky model (…s.gj) beside it')
    if slot['bank'] is None:raise FormatError(f'{asset["name"]} has no sky texture file (…s.gvm) beside it')
    doc, _, _ = scene_import.parse(glb, replacement=True, skinned=True)
    reader = scene_import.Reader(report, project)
    def current(ident):
        return project.object(project.edits[str(ident)]) if str(ident) in project.edits else reader.read(ident, False)
    source_id = source_of(doc)
    if source_id is None:source_id = slot['model']['id']
    if not 0 <= source_id < len(assets) or assets[source_id]['kind'] != 'Ninja model' or not assets[source_id]['name'].lower().endswith('.gj'):
        raise FormatError('This GLB was exported from something other than a GX model (.gj); export the sky with Export glTF…')
    source = assets[source_id]
    if not prop_rig.model_payload(current(source_id)):raise FormatError('The source sky cannot be read')
    banks, positional = model_export.candidate_banks(assets, source)
    source_files = sky_files(report, source) if sky_root(report, source) else {'model': source, 'bank': None, 'motion': None}
    source_bank = source_files['bank'] or (banks[0] if banks and positional and banks[0].get('parent') is None else None)
    if source_bank is None:raise FormatError(f'{source["name"]}: no texture file bound to it by position')
    row = model_motions.prop_row(report, source, project=project)
    own = [m for m in row['motion_members'] if m['asset'] == (source_files['motion'] or {}).get('id')] or row['motion_members'][:1]
    row['motion_members'] = own
    source_motion = assets[own[0]['asset']] if own else None
    notes = []
    skinned = any('skin' in n and 'mesh' in n for n in doc.get('nodes', []))
    # the model and its textures
    fresh, _ = model_motions.export_glb(report, project, source)
    if geometry_key(glb) == geometry_key(fresh):
        model_data, bank_data, rebuilt = current(source_id), current(source_bank['id']), None
    else:
        rebuilt = prop_replacement.plan(report, source_id, glb, reader, rig=skinned and source_motion is not None)
        model_data, bank_data = rebuilt['file'], rebuilt['gvm']
        notes += list(rebuilt['notes'])
        if source_motion is not None and not skinned:
            notes.append('This GLB has no skin: the whole sky is drawn by the root node, so only the root\'s part of the motion '
                         'moves it. Model on the skeleton of Export glTF… (bones model_000, …) to keep the parts moving.')
    # the motion
    motion_data, motion_rows = None, []
    if source_motion is not None:
        motion_data = current(source_motion['id'])
        if len(doc.get('animations', [])) > 1 or (doc.get('animations') and doc['animations'][0].get('name') != 'Rest pose'):
            motions = prop_rig.plan_motions(report, row, glb, project)
            if motions['refusals']:raise FormatError('Some animations cannot be written: ' + '; '.join(motions['refusals'][:4]))
            for f in motions['files']:
                if f['asset'] == source_motion['id']:motion_data = f['data']
            motion_rows = list(motions['rows'])
            notes += list(motions.get('notes') or [])
        cm.decode_nmdm(motion_data)
    files = [(slot['model']['id'], model_data, 'model'), (slot['bank']['id'], bank_data, 'textures')]
    if slot['motion'] is not None:
        if motion_data is None:
            motion_data = still_motion(model_data)
            notes.append(f'{source["name"]} has no motion: {slot["motion"]["name"]} is written as a still motion that fits it '
                         '(the scene loads its motion file whenever it is there)')
        files.append((slot['motion']['id'], motion_data, 'motion'))
    elif motion_data is not None:
        notes.append(f'{asset["name"]} has no sky motion file (…s.njm): the sky is drawn still (the game turns it slowly in some '
                     'sub-scenes); the motion of ' + source['name'] + ' is not used')
    # the model and its motion must fit (Nj_DrawMotion applies one row per animated node)
    if slot['motion'] is not None:
        rows = len(cm.decode_nmdm(motion_data)['rows']);nodes = model_motions.animated_nodes(model_data)
        if rows != nodes:raise FormatError(f'The sky motion has {rows} node rows and the model {nodes} animated nodes')
    for ident, _, _ in files:project.editable_asset(ident)
    changed = [(i, d, label) for i, d, label in files if d != current(i)]
    return {'kind': 'scene_sky', 'target': asset['name'], 'sky': slot['model']['name'], 'source': source['name'],
            'transplant': source_id != slot['model']['id'], 'rebuilt': rebuilt is not None,
            'triangles': rebuilt['triangles'] if rebuilt else None, 'textures': rebuilt['textures'] if rebuilt else None,
            'motion': source_motion['name'] if source_motion else None, 'motion_rows': motion_rows,
            'files': changed, 'file_names': [assets[i]['name'] for i, _, _ in changed], 'before': {str(i): sha(current(i)) for i, _, _ in files}, 'notes': notes}


def summary(prepared):
    """Lines for the review dialog (whole sentences, so each translates as one template)."""
    p = prepared
    lines = []
    if p['transplant'] and p['motion']:
        lines.append(f'The sky becomes {p["source"]} with its skeleton, textures and motion ({p["motion"]}), written into {p["sky"]} and its files.')
    elif p['transplant']:
        lines.append(f'The sky becomes {p["source"]} with its skeleton and textures, written into {p["sky"]} and its files.')
    if p['rebuilt']:
        lines.append(f'New model from the GLB: {p["triangles"]:,} triangles, {p["textures"]} new texture(s).')
    elif not p['transplant']:
        lines.append('The model and textures are unchanged.')
    for _, name, joints, frames in p['motion_rows'][:8]:
        lines.append(f'Edited animation {name}: {joints} bone(s) changed, {frames} frames.')
    lines.append(f'Files written: {", ".join(p["file_names"]) or "none"}')
    return lines


def apply(project, prepared):
    """Write the planned sky files as one Undo step; returns the number of files changed."""
    from .scene_import import Reader
    reader = Reader(project.report, project)
    def current(ident):
        return project.object(project.edits[str(ident)]) if str(ident) in project.edits else reader.read(ident, False)
    for key, digest in prepared['before'].items():
        if sha(current(int(key))) != digest:raise FormatError('The sky files changed while the import was reviewed; import again')
    if not prepared['files']:return 0
    edits = dict(project.edits)
    for ident, data, _ in prepared['files']:
        stock = project.baseline(ident)
        if data == stock and not project.is_new_file(ident):edits.pop(str(ident), None)
        else:edits[str(ident)] = project.store(data)
    before = copy.deepcopy(project.state)
    try:project.change(edits)
    except Exception:
        project.state = before;raise
    return len(prepared['files'])
