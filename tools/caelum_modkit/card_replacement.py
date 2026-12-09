"""Model replacement for creature and item cards (Creatures / Items tabs; card_models gives each card its files).

Creatures (PAL code): a creature's model is a model member of its BML, loaded by TBinModel_LoadByName 8001C990. Its
BMLs have no texture parts (header byte 9 = 0), so for every model member with a texture list the loader calls
BinModel_LoadTextureSub 8001B90C: the member's name with the extension replaced by ".gvm", loaded as a loose file of at
most 0x37000 bytes and uploaded with Gvr_UploadToGX (the list count comes from the GVM). The member is a chunk model
(NJTL, POF0, NJCM, POF0) skinned to the creature's node tree, the same contract as field NPCs, so npc_replacement
rebuilds it (node tree kept, so the creature's motions still drive it; weights per bone; the loose GVM grows with new
textures). Two creatures use GX models (GJTL/GJCM): not replaceable yet.

Items (PAL code): ItemPMT_ReadEntryCopy 8006B5C0 queues ItemModel.afs / ItemTexture.afs members. The model member
(PRS) is read and decompressed into the 0x6000-byte item model cache (TItemLoad_AllocModelCache 8006B10C) and
TNjModelLoader_LoadModelChunks 8006A978 relocates its chunks (NJTL, up to four NJCM, NMDM; GJ tags parse as NJ) into
the model's 0x2C00-byte slot of the 0x21000 item buffer (TItemLoad_AllocTexCaches 8006A88C, twelve slots), each
chunk 32-byte aligned. The texture member is decompressed into the temporary buffer and uploaded with Gvr_UploadToGX
(TGvrTextureLoader_UploadTexture 8006ABD4). The first GX model is rebuilt like a prop (prop_replacement: node tree
kept, materials to the texture list, new textures appended to the item's GVM); further model chunks stay as they are.
"""
import copy, hashlib, struct

from .formats import FormatError, LIMIT
from . import chunk_writer as cw

# Runtime buffers and individual item slots grow in the expanded PC asset arena.
# LIMIT remains the Modkit's per-resource authoring budget, not a GameCube heap size.
LOOSE_GVM_LIMIT = LIMIT
ITEM_CACHE = 0x6000
ITEM_SLOT = 0x2C00
ITEM_TEXTURE_DECODED = LIMIT
CAELUM_ITEM_SLOT = LIMIT
CAELUM_ITEM_CACHE = LIMIT
ITEM_DECODED = LIMIT


def sha(data):return hashlib.sha256(data).hexdigest()


def _current(reader, asset_id):
    return reader.object(reader.edits[str(asset_id)]) if str(asset_id) in reader.edits else reader.read(asset_id, False)


# ---- creatures ----

def creature_target(report, row, title=''):
    """The creature card's model in the form npc_replacement / character_catalog.npc_assembly read (a BML NPC)."""
    assets = report['assets']
    if row.get('model') is None:raise FormatError('This card has no model')
    member = assets[row['model']]
    container = assets[member['parent']]
    if row.get('texture_member') is not None:   # Episode I&II: the GVM member after the model in its own BML
        gvm = assets[row['texture_member']]
        return {'name': title or member['name'], 'cls': row['class'], 'kind': 'bml', 'model_asset': member['id'],
                'model_name': member['name'], 'container': container['name'], 'texture_asset': gvm['id'],
                'texture_name': gvm['name'], 'evidence': 'ep12_models (pso-decomp BmlResourceDescriptor)', 'model_ordinal': 0,
                'binding': 'positional', 'motion_members': motion_members(report, row), 'own_bank': True}
    if any(a['parent'] == container['id'] and a['kind'] == 'GVM texture bank' for a in assets):
        raise FormatError('This creature keeps its textures inside its BML; replacement supports loose texture files')
    stem = member['name'].rsplit('.', 1)[0].lower()
    gvm = next((a for a in assets[:report['assets_count']] if a['depth'] == 0 and a['name'].rsplit('/', 1)[-1].lower() == stem + '.gvm'), None)
    if gvm is None:raise FormatError(f'No {stem}.gvm on the disc for this model')
    return {'name': title or member['name'], 'cls': row['class'], 'kind': 'bml', 'model_asset': member['id'],
            'model_name': member['name'], 'container': container['name'], 'texture_asset': gvm['id'],
            'texture_name': gvm['name'], 'evidence': 'card_models (figure table)', 'model_ordinal': 0, 'binding': 'positional',
            'motion_members': motion_members(report, row)}


def creature_users(report, target):
    """Other BML files with a model member of the same name: the game loads the same loose GVM for them."""
    if target.get('own_bank'):return []   # the bank is a member of this BML alone
    assets = report['assets'];name = target['model_name'].lower()
    return sorted({assets[a['parent']]['name'] for a in assets if a['kind'] == 'Ninja model' and a['depth'] == 1
                   and a['name'].lower() == name and assets[a['parent']]['name'] != target['container']})


def motion_members(report, row):
    """[{'index', 'asset', 'name'}] of the creature's motions: the ".njm" members of its motion BML, or of its model
    BMLs when it has no separate motion file (bosses), in archive order (the order TBinModel loads them)."""
    files = [row['motions']] if row.get('motions') is not None else list(row.get('model_files') or [])
    members = [a for f in files for a in sorted((a for a in report['assets'] if a['parent'] == f and a['kind'] == 'Ninja motion'),
                                                key=lambda a: a['locator'][-1].get('ordinal', 0))]
    base = [{'index': i, 'asset': a['id'], 'name': a['name']} for i, a in enumerate(members)]
    if row.get('model') is None:
        return base
    # then every other motion the 3D preview plays on this model (model_motions: other files of the same skeleton)
    from . import model_motions
    return model_motions.merged_members(report, report['assets'][row['model']], base)


def creature_motions(report, row, project=None):
    """The creature's motions for the export's animations, each with its source (the BML member it is written back
    to on import). Motions the decoder does not take (quaternion rotations) are left out."""
    from . import character_motion as cm
    from .catalog import resolve
    from . import model_motions
    out = []
    for m in motion_members(report, row):
        if m.get('chunk') is not None:   # a PlyMotionData motion (a boss on the player skeleton: model_motions rule 5)
            out += model_motions.export_entries(report, project, [m])
            continue
        try:
            data = (project.object(project.edits[str(m['asset'])]) if project is not None and str(m['asset']) in project.edits
                    else resolve(report, m['asset']))
            out.append({'name': f'#{m["index"]} {m["name"].rsplit(".", 1)[0]}'[:63], 'motion': cm.decode_nmdm(data),
                        'source': {'library': 'bml', 'member': m['asset'], 'index': m['index']}})
        except Exception:
            continue
    return out


def export_creature(report, project, row, title='', motions=True, overrides=None):
    """A skinned GLB of the creature on its skeleton (rest pose first, then its motions when they decode). overrides:
    (model member bytes, texture bank bytes or None) drawn in place of the creature's (a new card's own model,
    custom_cards)."""
    from . import character_catalog, character_gltf, character_assembly
    target = creature_target(report, row, title)
    if project is not None:
        from .scene_import import Reader
        reader = Reader(report, project)
        edits = {a: _current(reader, a) for a in (target['model_asset'], target['texture_asset']) if str(a) in project.edits}
    else:
        edits = {}
    if overrides is not None:
        edits[target['model_asset']] = overrides[0]
        if overrides[1] is not None and target['texture_asset'] is not None:edits[target['texture_asset']] = overrides[1]
    with character_assembly.baseline(edits):
        assembly = character_catalog.npc_assembly(report, target)
        moves = creature_motions(report, row, project) if motions else None
        # one row per node a motion moves (flag 0x40 nodes take none: Nj_Motion_NodeTransform)
        nodes = sum(1 for n in assembly['parts']['model']['nodes'] if not n.get('flags', 0) & 0x40)
        moves = [m for m in (moves or []) if len(m['motion']['rows']) >= nodes] or None
        try:
            return character_gltf.export(assembly, report, motions=moves, orient=True)
        except Exception:
            return character_gltf.export(assembly, report, orient=True)   # motions that do not fit the skeleton are left out


def plan_creature_motions(report, row, glb, project, title=''):
    """Edited creature motions in an exported creature GLB -> their BML members (motion_import, as the walking mekas'):
    {'files': [{'asset', 'data', ...}], 'rows': [(index, name, joints, frames)], 'refusals', 'animations'}."""
    from . import character_import as ci, character_catalog as cc, character_assembly as ca, motion_import as mi
    target = creature_target(report, row, title)
    gltf, accessor, _ = ci.parse_glb(glb, game_units=True)
    found = len(mi.file_animations(gltf, accessor))
    edits = {}
    if project is not None:
        for asset_id in [m['asset'] for m in target['motion_members']] + [target['model_asset'], target['texture_asset']]:
            if str(asset_id) in project.edits:edits[asset_id] = project.object(project.edits[str(asset_id)])
    with ca.baseline(edits):
        assembly = cc.npc_assembly(report, target)
        files, rows, refusals = ci.motion_edits(report, target, assembly, gltf, accessor, kind='fld')
    files = files if isinstance(files, list) else ([files] if files else [])
    return {'kind': 'creature_motions', 'files': files, 'rows': rows, 'refusals': refusals, 'animations': found,
            'card_title': title}


def plan_creature(report, row, glb, reader, title='', animations=False, project=None):
    """The model replacement; with animations, the GLB's edited motions too (written in the same Undo step)."""
    from . import npc_replacement as nr
    target = creature_target(report, row, title)
    stock = _current(reader, target['model_asset'])
    tags = [c[0] for c in cw.chunks(stock)[0]]
    if tags[:1] not in ([b'NJTL'], [b'NJCM']):raise FormatError('This creature uses a GX model (GJTL/GJCM); its replacement is not supported yet')
    prepared = nr.plan(report, {'field_npcs': []}, target, glb, reader)
    if len(prepared['gvm']) > LOOSE_GVM_LIMIT:
        raise FormatError(f'The texture file would be {len(prepared["gvm"]):,} bytes; the game loads at most {LOOSE_GVM_LIMIT:,}')
    prepared.update(kind='creature', card_title=title, users=creature_users(report, target), motion_files=[], motion_rows=[],
                    motion_refusals=[])
    if animations:
        motions = plan_creature_motions(report, row, glb, project, title)
        prepared.update(motion_files=motions['files'], motion_rows=motions['rows'], motion_refusals=motions['refusals'])
    return prepared


# ---- items ----

def _item_chunks(data):
    chunks, tail = cw.chunks(data)
    tags = [c[0] for c in chunks]
    if any(tail):raise FormatError('Unexpected data after the item model chunks')
    if tags[:4] != [b'GJTL', b'POF0', b'GJCM', b'POF0'] or len(tags) % 2 or any(t != b'POF0' for t in tags[1::2]):
        raise FormatError('Item replacement supports GX item models (GJTL, then GJCM chunks); this one is a Ninja chunk model')
    return chunks


def slot_bytes(data):
    """Bytes the item model takes in its 0x2C00 slot: each relocated chunk 32-byte aligned (LoadModelChunks)."""
    return sum((size + 0x20) & ~0x1F for tag, _, size in cw.chunks(data)[0] if tag != b'POF0')


def _sectors(n):
    return (n + 0x7FF) & ~0x7FF   # the loader reads whole 0x800-byte sectors into the cache


def item_limits(model, gvm):
    """Keep authoring budgets; the PC runtime sizes cache, decode and slots to each file."""
    from prs_encode import compress
    expanded = False
    for label, blob in (('model', model), ('texture file', gvm)):
        if len(blob) > ITEM_DECODED:
            raise FormatError(f'The new item {label} is {len(blob):,} bytes; the import limit is {ITEM_DECODED:,}')
        packed = _sectors(len(compress(blob))) if blob else 0
        if packed > CAELUM_ITEM_CACHE:
            raise FormatError(f'The packed item {label} is {packed:,} bytes; the import limit is {CAELUM_ITEM_CACHE:,}')
        expanded |= packed > ITEM_CACHE or len(blob) > 0x37000
    need = slot_bytes(model)
    if need > CAELUM_ITEM_SLOT:
        raise FormatError(f'The new item model needs {need:,} bytes; the import limit is {CAELUM_ITEM_SLOT:,}')
    expanded |= need > ITEM_SLOT
    return ['Requires Caelum with expanded asset memory support (2026-11-16 or newer).'] if expanded else []


def plan_item_chunk(report, row, glb, reader, title=''):
    """A static chunk item model (NJTL/NJCM) rebuilt on its node tree like a field NPC's (npc_replacement), its
    ItemTexture.afs member growing with new textures."""
    from . import npc_replacement as nr
    target = item_target(report, row, title, static=True)
    prepared = nr.plan(report, {'field_npcs': []}, target, glb, reader, check_source=False)
    notes = list(prepared['notes']) + item_limits(prepared['file'], prepared['gvm'])
    prepared.update(kind='item_chunk', card_title=title, notes=notes, users=[], motion_files=[], motion_rows=[], motion_refusals=[])
    return prepared


def plan_item(report, row, glb, reader, title=''):
    from . import prop_replacement as pr, replacement_asset as replacement, scene_replacement as sr, ninja_reader as ninja
    if row.get('model') is None:raise FormatError('This card has no item model')
    if row.get('texture') is None:raise FormatError('This item uses a card texture, not an ItemTexture.afs member; replacement needs its own texture file')
    if row.get('format') == 'nj':
        if item_animated(report, row):raise FormatError('This item is animated: bring it back with Import Item glTF…')
        return plan_item_chunk(report, row, glb, reader, title)
    model_id, bank_id = row['model'], row['texture']
    stock, gvm = _current(reader, model_id), _current(reader, bank_id)
    chunks = _item_chunks(stock)
    (_, tl, tn), _, (_, gl, gn), _ = chunks[:4]
    gjtl, gjcm = stock[tl:tl + tn], stock[gl:gl + gn]
    names = pr.texture_names(gjtl);count = sr.gvm_layout(gvm)[1]
    if count != len(names):raise FormatError('The item model\'s texture list and its texture file have different counts')
    asset = replacement.read_glb(glb)
    if not asset.meshes:raise FormatError('The GLB has no mesh')
    from .textures import image as bank_image
    stock_images = {}
    for i in range(count):
        try:
            picture = bank_image(gvm, i).convert('RGBA');stock_images[(picture.width, picture.height, picture.tobytes())] = i
        except FormatError:
            pass
    materials, textures, notes = sr.convert_materials(asset, count, match=lambda im: stock_images.get((im.width, im.height, im.rgba)))
    new_gjtl, tl_pointers = pr.build_gjtl(names + [t.name.encode('ascii', 'replace') for t in textures])
    new_gjcm, cm_pointers, compiled, _ = pr.build_gjcm(gjcm, asset, materials, indexed=True)   # stock compact layout: the slot is small
    first = (pr.chunk(b'GJTL', new_gjtl) + pr.chunk(b'POF0', cw.pof0_encode(tl_pointers)) +
             pr.chunk(b'GJCM', new_gjcm) + pr.chunk(b'POF0', cw.pof0_encode(cm_pointers)))
    new_gvm = sr.grow_gvm(gvm, textures) if textures else gvm
    pr.verify(first, new_gvm, compiled.triangles)
    rest = stock[chunks[4][1] - 8:] if len(chunks) > 4 else b''   # further model chunks (blade, effects) as they are
    out = first + rest
    notes = list(notes) + item_limits(out, new_gvm)
    faces = [];ninja.read_object(gjcm, 0, ninja.identity(), lambda t, c: faces.append(t), 'gx')
    return {'kind': 'item', 'card_title': title, 'model': model_id, 'bank': bank_id, 'file': out, 'gvm': new_gvm,
            'model_name': report['assets'][model_id]['name'], 'bank_name': report['assets'][bank_id]['name'],
            'source_sha256': sha(stock), 'bank_sha256': sha(gvm), 'triangles': compiled.triangles, 'stock_triangles': len(faces),
            'materials': len(materials), 'textures_added': len(textures), 'kept_models': (len(chunks) - 4) // 2, 'notes': notes,
            'slot_bytes': slot_bytes(out)}


# ---- item models with a built-in motion ----

def item_motion_chunk(data):
    """(start, end) of the NMDM chunk and the POF0 after it in an item model file, else None."""
    chunks, _ = cw.chunks(data)
    for i, (tag, offset, size) in enumerate(chunks):
        if tag == b'NMDM':
            end = offset + size
            if i + 1 < len(chunks) and chunks[i + 1][0] == b'POF0':end = chunks[i + 1][1] + chunks[i + 1][2]
            return offset - 8, end
    return None


def item_animated(report, row, project=None):
    if row.get('model') is None or row.get('format') != 'nj':return False
    return item_motion_chunk(_item_data(report, row, project)) is not None


def _item_data(report, row, project):
    from .catalog import resolve
    if project is not None and str(row['model']) in project.edits:return project.object(project.edits[str(row['model'])])
    return resolve(report, row['model'])


def item_target(report, row, title='', project=None, static=False):
    """A chunk item model in the form npc_assembly / motion_edits read: its built-in motion as member 0 (static: a
    model without one, no motion members)."""
    assets = report['assets']
    data = _item_data(report, row, project);span = item_motion_chunk(data)
    if span is None and static:
        return {'name': title or assets[row['model']]['name'], 'cls': 'item', 'kind': 'bml', 'model_asset': row['model'],
                'model_name': assets[row['model']]['name'], 'container': None, 'texture_asset': row.get('texture'),
                'texture_name': assets[row['texture']]['name'] if row.get('texture') is not None else None,
                'evidence': 'card_models (equip tables)', 'model_ordinal': 0, 'binding': 'positional', 'motion_members': []}
    if span is None:raise FormatError('This item model has no animation')
    def wrap(nmdm, data=data, span=span):
        out = data[:span[0]] + nmdm + data[span[1]:]
        item_limits(out, b'')
        return out
    return {'name': title or assets[row['model']]['name'], 'cls': 'item', 'kind': 'bml', 'model_asset': row['model'],
            'model_name': assets[row['model']]['name'], 'container': None, 'texture_asset': row.get('texture'),
            'texture_name': assets[row['texture']]['name'] if row.get('texture') is not None else None,
            'evidence': 'card_models (equip tables)', 'model_ordinal': 0, 'binding': 'positional',
            'motion_members': [{'index': 0, 'asset': row['model'], 'name': assets[row['model']]['name'],
                                'nmdm': data[span[0]:span[1]], 'wrap': wrap}]}


def export_item(report, project, row, title='', motions=True):
    """GLB of an item model: an animated item on its node tree with its motion (rest pose first); a static (GX) item
    as the textured mesh. Faces follow their vertex normals (items are drawn with culling off)."""
    from . import model_export, character_catalog, character_gltf, character_assembly, character_motion as cm
    from .catalog import resolve
    data = _item_data(report, row, project)
    banks = []
    if row.get('texture') is not None:
        bank = (project.object(project.edits[str(row['texture'])]) if project is not None and str(row['texture']) in project.edits
                else resolve(report, row['texture']))
        banks = [(report['assets'][row['texture']]['name'], bank)]
    if row.get('format') == 'nj' and not item_animated(report, row, project) and row.get('texture') is not None:
        # a static chunk item: on its node tree, so Replace Item Model with GLB… rebuilds it (plan_item_chunk)
        target = item_target(report, row, title, project, static=True)
        with character_assembly.baseline({row['model']: data, row['texture']: banks[0][1]}):
            return character_gltf.export(character_catalog.npc_assembly(report, target), report, orient=True)
    if not motions or not item_animated(report, row, project):
        return model_export.export(data, title or 'item', banks, True, orient=True)
    target = item_target(report, row, title, project)
    member = target['motion_members'][0]
    edits = {row['model']: data}
    if banks:edits[row['texture']] = banks[0][1]
    with character_assembly.baseline(edits):
        assembly = character_catalog.npc_assembly(report, target)
        moves = [{'name': f'#0 {member["name"].rsplit(".", 1)[0]}'[:63], 'motion': cm.decode_nmdm(member['nmdm']),
                  'source': {'library': 'bml', 'member': member['asset'], 'index': 0}}]
        return character_gltf.export(assembly, report, motions=moves, orient=True)


def plan_item_motions(report, row, glb, project, title=''):
    """An animated item's edited motion -> spliced into its model file (one Undo step)."""
    from . import character_import as ci, character_catalog as cc, character_assembly as ca, motion_import as mi
    target = item_target(report, row, title, project)
    gltf, accessor, _ = ci.parse_glb(glb, game_units=True)
    found = len(mi.file_animations(gltf, accessor))
    with ca.baseline({row['model']: _item_data(report, row, project)}):
        assembly = cc.npc_assembly(report, target)
        files, rows, refusals = ci.motion_edits(report, target, assembly, gltf, accessor, kind='fld')
    files = files if isinstance(files, list) else ([files] if files else [])
    return {'kind': 'creature_motions', 'files': files, 'rows': rows, 'refusals': refusals, 'animations': found, 'card_title': title}


def apply_motions(project, prepared):
    """Store edited creature motions (plan_creature_motions) as one Undo step."""
    if prepared['refusals']:raise FormatError('Some animations cannot be written: ' + '; '.join(prepared['refusals'][:4]))
    if not prepared['files']:raise FormatError('No edited animations in this file')
    project.import_model_files([(f['asset'], f['data']) for f in prepared['files']])
    return len(prepared['files'])


def apply(project, prepared):
    """Store the model and its texture file (and, for a creature, its edited motions) as one Undo step."""
    if prepared['kind'] == 'creature_motions':
        return apply_motions(project, prepared)
    if prepared['kind'] == 'item_chunk':
        from . import npc_replacement as nr
        if not project.model_file(project.report['assets'][prepared['model']]):raise FormatError('Unsupported item model')
        return nr.apply(project, prepared)
    if prepared['kind'] == 'creature':
        from . import npc_replacement as nr
        if not prepared.get('motion_files'):
            return nr.apply(project, prepared)
        if prepared.get('motion_refusals'):
            raise FormatError('Some animations cannot be written: ' + '; '.join(prepared['motion_refusals'][:4]))
        from .scene_import import Reader
        reader = Reader(project.report, project)
        if sha(_current(reader, prepared['model'])) != prepared['source_sha256'] or sha(_current(reader, prepared['bank'])) != prepared['bank_sha256']:
            raise FormatError('The creature model or its textures changed while the replacement was reviewed; import again')
        project.baseline(prepared['model']);project.baseline(prepared['bank'])
        edits = dict(project.edits);edits[str(prepared['model'])] = project.store(prepared['file'])
        if prepared['gvm'] != _current(reader, prepared['bank']):edits[str(prepared['bank'])] = project.store(prepared['gvm'])
        for f in prepared['motion_files']:
            if not project.model_file(project.report['assets'][f['asset']]):raise FormatError('Unsupported motion file')
            project.baseline(f['asset']);edits[str(f['asset'])] = project.store(f['data'])
        before = copy.deepcopy(project.state)
        try:project.change(edits)
        except Exception:project.state = before;raise
        return prepared['triangles']
    from .scene_import import Reader
    reader = Reader(project.report, project)
    if sha(_current(reader, prepared['model'])) != prepared['source_sha256'] or sha(_current(reader, prepared['bank'])) != prepared['bank_sha256']:
        raise FormatError('The item model or its textures changed while the replacement was reviewed; import again')
    if not project.model_file(project.report['assets'][prepared['model']]):raise FormatError('Unsupported item model')
    project.baseline(prepared['model']);project.baseline(prepared['bank'])
    edits = dict(project.edits);edits[str(prepared['model'])] = project.store(prepared['file'])
    if prepared['gvm'] != _current(reader, prepared['bank']):edits[str(prepared['bank'])] = project.store(prepared['gvm'])
    before = copy.deepcopy(project.state)
    try:project.change(edits)
    except Exception:project.state = before;raise
    return prepared['triangles']
