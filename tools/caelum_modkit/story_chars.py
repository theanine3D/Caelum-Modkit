"""Custom Story Characters: one model for a Story Character card's whole body (Caelum caelum_story_chars.txt;
pso_ep3_single_model_story_chars_plan.md, section 4.5).

A Story Character's stock look is a recipe: the class body pl?bdy00.nj, a head, hair and cap file and class textures,
files every player of the class and many other story characters use too. Importing a model into those files changed
all of them. This module is what the NPCs tab's Import glTF does for a Story Character instead: it builds ONE skinned
model from the file and lists it for the character's card in caelum_story_chars.txt. Caelum (runtime/story_char.h)
then draws that model in place of the recipe's body and attached parts whenever the card's character is drawn in a
battle. No stock file is edited.

What Caelum needs of the model (story_char.h story_char_check):
- a BML whose first model has the body's node tree: the same 64 nodes with the same parents. The model is rebuilt on
  the character's own body file (chunk_writer.rewrite keeps the node records), so the bone positions are the
  character's and the class battle motions move it as they move the stock body;
- its own texture list (NJTL) and the textures in the BML (the member's GVM), loaded by TBinModel_LoadByName.

The file to import is the character's normal export (Export glTF), edited freely: any topology, any number of
materials and textures. Vertices may be weighted to any body bone (body_000 .. body_063). Bones of the head, hair and
cap parts (head_*, hair_*, cap_*) fold onto the body bone the part hangs from (58 / 59), because the single model has
only the body's bones. Proportion shape keys are baked with the values the file has.

The BML container is a copy of a stock single-model NPC file (TEMPLATE) with its model and texture members replaced
(bml_archive.rebuild); the texture bank keeps that file's textures first, so the new ones are numbered after them.
"""
import collections, copy, hashlib, json, struct

from .formats import FormatError
from . import chunk_writer as cw, scene_replacement as sr

SPEC = 'caelum_story_chars.json'      # the project's list (a new file of the project, not packed)
KIND = 'Story characters'
RULES = 'caelum_story_chars.txt'      # the packed list Caelum reads
TEMPLATE = 'bm_n_ebw_i_body.bml'      # a stock one-model NPC BML: the container the new model and textures go in
BODY_NODES = 64
MAX_TRIANGLES = 20000

# PSO3_CharModel_ResolveVariant 802C9848 (port/sys/rec84.c): card id -> story index (the appearance's story_index)
VARIANT_OF_CARD = {1: 0x00, 2: 0x03, 3: 0x06, 4: 0x01, 5: 0x04, 6: 0x0B, 7: 0x11, 8: 0x16, 0x110: 0x09, 0x111: 0x0A,
                   0x112: 0x08, 0x113: 0x02, 0x114: 0x05, 0x115: 0x07, 0x116: 0x0C, 0x117: 0x0E, 0x118: 0x0D, 0x119: 0x13,
                   0x11A: 0x12, 0x11B: 0x15, 0x11C: 0x17, 0x11D: 0x14, 0x11E: 0x0F, 0x11F: 0x10}
CARD_OF_VARIANT = {v: c for c, v in VARIANT_OF_CARD.items()}


def sha(data):return hashlib.sha256(data).hexdigest()


def card_of(entry):
    """The Story Character card id of a named appearance record (character_catalog), else None. A new Story
    Character's NPCs-tab entry (new_entry) gives its own card."""
    if isinstance(entry, dict) and type(entry.get('new_card')) is int:return entry['new_card']
    story = entry.get('story_index') if isinstance(entry, dict) else None
    return CARD_OF_VARIANT.get(story) if type(story) is int and entry.get('table') == 'npcplayerchar.dat' else None


def is_story_character(entry):
    return card_of(entry) is not None


# ---- the project's list ----

def _spec_asset(project):
    return next((a for a in project.report['assets'] if a['name'] == SPEC), None)


def load(project):
    """{card id: {'name', 'bml', 'files': {bml name: object hash}, 'triangles', 'textures', 'record'}} of the project."""
    if project is None:return {}
    a = _spec_asset(project)
    if a is None or str(a['id']) not in project.edits:return {}
    doc = json.loads(project.object(project.edits[str(a['id'])]).decode('utf-8'))
    if doc.get('schema') != 1 or not isinstance(doc.get('characters'), dict):raise FormatError('Invalid story character list')
    out = {}
    for key, row in doc['characters'].items():
        card = int(key)   # a stock Story Character, or one of the project's new Story Character cards
        # A model file of the project ('files' = {bml: object}), or a disc file ('disc': True, no files: disc_models)
        stored = set(row.get('files') or {}) == {row.get('bml')} if isinstance(row, dict) else False
        disc = isinstance(row, dict) and row.get('disc') is True and not row.get('files')
        if not 1 <= card <= 0x2EF or not isinstance(row, dict) or not _bml_name_ok(row.get('bml')) or not (stored or disc):
            raise FormatError('Invalid story character list entry')
        out[card] = row
    return out


def _bml_name_ok(name):
    # runtime/figure_skin.h figure_skin_name_ok: under 48 characters, letters, digits, _ - . and the .bml ending
    return isinstance(name, str) and 5 <= len(name) < 48 and name.endswith('.bml') and \
        all(c.isalnum() and c.isascii() or c in '_-.' for c in name)


def _save(project, rows):
    before = copy.deepcopy(project.state)
    try:
        spec = _spec_asset(project)
        if rows:
            raw = json.dumps({'schema': 1, 'characters': {str(c): rows[c] for c in sorted(rows)}}, sort_keys=True).encode('utf-8')
            if spec is not None and project.new_file_present(spec['id']):
                edits = dict(project.edits);edits[str(spec['id'])] = project.store(raw);project.change(edits)
            else:
                project.add_files([(SPEC, KIND, raw, {'category': 'NPCs'})], note='Story Character models (Import glTF)')
        elif spec is not None and str(spec['id']) in project.edits:
            edits = dict(project.edits);edits.pop(str(spec['id']), None)
            project.change(edits, removing=(str(spec['id']),))
    except Exception:
        project.state = before
        raise


def model_of(project, entry):
    """The project's custom model row of this character, else None."""
    card = card_of(entry)
    return load(project).get(card) if card is not None else None


def new_entry(project, characters, card):
    """The NPCs-tab entry of one of the project's new Story Character cards, else None: a copy of the appearance
    record its body comes from (the card's own appearance when it is one of the disc's named records, else its base
    character's), named after the card, with 'new_card' (card_of, model_of, plan and remove then act on the card).
    That record is also the body a model imported for the card is built on, as in the New Card wizard."""
    card = int(card)
    row = next((c for c in new_story_cards(project) if c['id'] == card), None) if project is not None else None
    if row is None or characters is None:return None
    look = row['story'].get('appearance') or {}
    record = next((e for e in characters['records'] if (e.get('table'), e.get('index')) == (look.get('table'), look.get('index'))),
                  None) if look else None
    record = record or entry_of_card(characters, row['base'])
    if record is None:return None
    return dict(record, new_card=card, name=row.get('name_en') or f'Card {card}', body_of=record['name'],
                base_card=row['base'])


def model_bytes(report, project, row):
    """The BML of a model row: the project's stored file, or the disc file of a disc model."""
    if row.get('disc'):return _disc_bml(report, row['bml'])
    return project.object(row['files'][row['bml']])


def export_model(report, project, row, name, motions=None):
    """GLB bytes and a report of a custom model as the Story Character's normal export (character_gltf): one skinned
    model on the body's bones (named as in bone_names), its own textures, the class motions when given. Edited in
    Blender, the file imports back through plan() like any export. Materials are named custom_slot<N> (N: the slot
    in the model's own texture list), so the import gives them the body's default draw state rather than the state
    of an unrelated stock slot with the same number."""
    from . import bml_archive, character_gltf
    from .character_assembly import rest_nodes, skin_records
    from .character_morph import model_payload
    from .formats import children
    from .textures import image
    data = model_bytes(report, project, row)
    model = bml_archive.member(data, 0, 'model');bank = bml_archive.member(data, 0, 'texture')
    payload = model_payload(model)
    nodes = rest_nodes(payload, motion=True)
    if len(nodes) != BODY_NODES:raise FormatError(f"{row['bml']} does not have the 64-bone body skeleton")
    images = {slot: (image(bank, slot), {'bank': row['bml'], 'ordinal': slot, 'binding': 'position'})
              for slot in range(len(list(children('bank.gvm', bank))))}
    part = {'instance_id': f"{report['identity']['disc_id']}:story_char:{row['bml']}", 'source_asset': None,
            'source_sha256': sha(data), 'payload': payload, 'nodes': nodes, 'skin_records': skin_records(payload, nodes),
            'attachment_body_node': None, 'textures': [], 'motion': True, 'texture_images': images}
    assembly = {'identity': {'disc': report['identity']['disc_id'], 'name': name, 'model': row['bml'],
                             'custom_story_model': True}, 'parts': {'body': part}}
    glb, info = character_gltf.export(assembly, report, motions=motions)
    length = struct.unpack_from('<I', glb, 12)[0]
    doc = json.loads(glb[20:20 + length]);rest = glb[20 + length:]
    for m in doc.get('materials', []):
        if m.get('name', '').startswith('body_slot'):m['name'] = 'custom_slot' + m['name'][len('body_slot'):]
    raw = json.dumps(doc, separators=(',', ':')).encode('utf-8');raw += b' ' * (-len(raw) % 4)
    glb = b'glTF' + struct.pack('<II', 2, 12 + 8 + len(raw) + len(rest)) + struct.pack('<I4s', len(raw), b'JSON') + raw + rest
    info = dict(info, custom_model=row['bml'])
    return glb, info


# ---- building the model ----

def _template(report):
    from .catalog import resolve
    top = next((a for a in report['assets'] if a['depth'] == 0 and a['name'].lower() == TEMPLATE), None)
    if top is None:raise FormatError(f'{TEMPLATE} is not on this disc')
    return bytes(resolve(report, top['id']))


def _baked(gltf, accessor):
    """character_import.gltf_corners with the mesh's shape keys applied at the values the file stores (the look the
    artist sees with those values), since the single model is drawn as stored (no proportion morph)."""
    from . import character_import as ci
    corners = ci.gltf_corners(gltf, accessor)
    mesh_node = next((n for n in gltf['nodes'] if 'mesh' in n and 'skin' in n), None)
    mesh = gltf['meshes'][mesh_node['mesh']]
    weights = mesh_node.get('weights') or mesh.get('weights') or []
    if not any(weights):return corners, 0
    moved = 0
    at = 0
    out = {}
    for prim in mesh['primitives']:
        name = gltf['materials'][prim['material']]['name'] if 'material' in prim else None
        pos = accessor(prim['attributes']['POSITION'])
        deltas = [accessor(t['POSITION']) if 'POSITION' in t else None for t in prim.get('targets', [])]
        new = []
        for i, p in enumerate(pos):
            q = list(p)
            for w, d in zip(weights, deltas):
                if w and d is not None:
                    for k in range(3):q[k] += w * d[i][k]
            new.append(tuple(q))
        idx = [i[0] for i in accessor(prim['indices'])] if 'indices' in prim else list(range(len(pos)))
        tris = out.setdefault(name, [])
        source = corners[name][len(tris):]
        for k, tri in zip(range(0, len(idx) - 2, 3), source):
            fixed = []
            for vertex, corner in zip(idx[k:k + 3], tri):
                c = dict(corner)
                if new[vertex] != tuple(c['position']):moved += 1
                c['position'] = new[vertex]
                fixed.append(c)
            tris.append(fixed)
    return out, moved


def entry_of_card(characters, card):
    """The appearance record (character_catalog entry) of a stock Story Character card, else None."""
    return next((e for e in characters['records'] if card_of(e) == int(card)), None)


def plan(report, characters, entry, glb, new_card=None):
    """The single model of a Story Character built from a GLB; changes nothing. Returns the prepared import:
    {'card', 'name', 'bml', 'file', 'triangles', 'materials', 'textures', 'notes', 'stock_triangles'}.
    new_card: the id of a NEW Story Character card the model is for; entry is then its base character (the skeleton
    and the draw states come from it) and the result is listed under the new card."""
    from . import bml_archive, bone_names, character_assembly, character_gltf, character_import as ci, npc_replacement as nr, textures
    from .catalog import resolve
    from .prop_replacement import build_gjtl, chunk
    card = card_of(entry)
    if card is None:raise FormatError('Only the 24 Story Characters can take a single custom model')
    gltf, accessor, picture = ci.parse_glb(glb, game_units=True, role='body')
    with character_assembly.baseline(None):   # the stock character: the skeleton and draw states come from the disc
        assembly = character_assembly.assemble(report, entry)
    body = assembly['parts']['body']
    if len(body['nodes']) != BODY_NODES:raise FormatError('The body of this character does not have the 64-bone skeleton')
    stock_file = bytes(resolve(report, body['source_asset']))
    table, tail = cw.chunks(stock_file)
    if [t[0] for t in table].count(b'NJCM') != 1 or any(tail):raise FormatError('Unexpected body file layout')
    # The character's proportions: before drawing, the game morphs the body's node records (bone offsets, the head
    # node's scale) by the appearance's proportions (character_morph); the assembly's payload holds those records and
    # the export's positions sit on that skeleton. The single model is built on the same records, so it keeps the
    # character's own build. (On the disc file's unmorphed records the neck shortened and the shoulders narrowed.)
    _, njcm_at, njcm_size = next(t for t in table if t[0] == b'NJCM')
    if len(body['payload']) != njcm_size:raise FormatError('The morphed body does not match its file')
    stock_file = stock_file[:njcm_at] + bytes(body['payload']) + stock_file[njcm_at + njcm_size:]
    # Stock draw states: per (part, texture slot), and the body's most used textured state as the default.
    states = []
    _, stock_tris, stock_materials = character_gltf.collect(assembly, {}, states)
    by_material, body_textured = {}, collections.Counter()
    from .model_export import unsplit_look
    for ((role, slot), _), state, own in zip(stock_tris, states, character_gltf.triangle_names(stock_tris, stock_materials)):
        if state is None or state[0] is None:continue
        by_material.setdefault(f'{role}_slot{slot}', collections.Counter())[state] += 1
        look = unsplit_look(own)[1]   # a slot's extra material for another blending or lighting (split_draws)
        if look != f'{role}_slot{slot}':by_material.setdefault(look, collections.Counter())[state] += 1
        if role == 'body':body_textured[state] += 1
    if not body_textured:raise FormatError('The stock body draws no textured triangles to take a draw state from')
    default = body_textured.most_common(1)[0][0]
    # Bones: the body's own, and the other parts' folded onto the body bone they hang from.
    anchors = {role: part.get('attachment_body_node') for role, part in assembly['parts'].items() if role != 'body'}
    drawn = character_gltf.drawn_nodes(body, 'body');by_index = {n['index']: n for n in body['nodes']};moved_to = {}

    def drawn_bone(index):
        if index not in moved_to:
            k = index
            while k is not None and not drawn.get(k):
                parent = by_index[k]['parent'];k = body['nodes'][parent]['index'] if parent is not None else None
            if k is None:raise FormatError(f'Bone {bone_names.display(body["nodes"], index)} has no drawn parent bone to carry its weights')
            moved_to[index] = k
        return moved_to[index]

    folded = collections.Counter()

    def bone(name):
        role, _, number = (name or '').rpartition('_')
        if role == 'body' and number.isdigit() and int(number) in by_index:return drawn_bone(int(number))
        if role in anchors and anchors[role] is not None and number.isdigit():
            folded[role] += 1
            return drawn_bone(anchors[role])
        raise FormatError(f'A vertex is weighted to "{name}", which is not a bone of this character; parent the model to the '
                          'exported armature')

    mine, shape_moved = _baked(gltf, accessor)
    by_name = {m.get('name'): m for m in gltf.get('materials', [])}
    template = _template(report)
    bank = bml_archive.member(template, 0, 'texture')
    count = sr.gvm_layout(bank)[1]
    template_model = bml_archive.member(template, 0, 'model')
    tchunks, _ = cw.chunks(template_model)
    names = nr.texture_list(template_model[tchunks[0][1]:tchunks[0][1] + tchunks[0][2]])
    if len(names) != count:raise FormatError(f'{TEMPLATE}: texture list and bank disagree')
    from .model_export import unsplit_name
    new_textures, numbers, notes, tris, tinted = [], {}, [], [], set()
    for name, triangles in mine.items():
        material = by_name.get(name) or {};plain = unsplit_name(name)
        ref = (material.get('pbrMetallicRoughness') or {}).get('baseColorTexture')
        if ref is None:
            raise FormatError(f'Material "{name}" has no texture; give it an image (Base Color)')
        image = picture(ref['index']).convert('RGBA')
        # The game tints the hair part by the appearance's colour (ChrModel_DrawEnvMapTinted); the export writes it as
        # the material's base colour. A single model is drawn untinted, so the colour goes into the texture.
        factor = (material.get('pbrMetallicRoughness') or {}).get('baseColorFactor') or [1, 1, 1, 1]
        if any(abs(f - 1.0) > 1 / 512 for f in factor[:3]):
            from PIL import Image
            bands = image.split()
            image = Image.merge('RGBA', [b.point(lambda v, f=max(0.0, min(1.0, f)): int(v * f + 0.5)) for b, f in zip(bands[:3], factor)] + [bands[3]])
            tinted.add(name)
        key = (image.size, image.tobytes())
        if key not in numbers:
            texture, note = nr._texture(image, f'sc{card:03x}_{len(new_textures):02d}')
            numbers[key] = count + len(new_textures);new_textures.append(texture)
            if note:notes.append(note)
        states_here = by_material.get(unsplit_look(name)[1]) or by_material.get(plain)
        base = states_here.most_common(1)[0][0] if states_here else default
        state = nr._with_texture(base, numbers[key], nr.sampler_wrap(gltf, ref))
        for t in triangles:
            corners = []
            for c in t:
                influences = nr._merge([(bone(j), w) for j, w in c['influences']])
                if not influences:raise FormatError(f'Material "{name}": a vertex has no bone weights')
                corners.append((c['position'], c['normal'], c['uv'], influences))
            tris.append((state, corners))
    if not tris:raise FormatError('The GLB has no triangles skinned to the character')
    if len(tris) > MAX_TRIANGLES:raise FormatError(f'The model has {len(tris):,} triangles; the limit is {MAX_TRIANGLES:,}')
    if len(new_textures) + count > sr.MAX_TEXTURES:raise FormatError('The model uses too many textures')
    model = cw.rewrite(stock_file, copy.deepcopy(body['nodes']), drawn, tris, None, compact_layout=True)
    mchunks, _ = cw.chunks(model)
    k = next(i for i, c in enumerate(mchunks) if c[0] == b'NJCM')
    njtl, pointers = build_gjtl(names + [t.name.encode('ascii', 'replace') for t in new_textures])
    model = chunk(b'NJTL', njtl) + chunk(b'POF0', cw.pof0_encode(pointers)) + model[mchunks[k][1] - 8:]
    gvm = sr.grow_gvm(bank, new_textures)
    nr._limits(model, gvm)
    out = bml_archive.rebuild(template, {(0, 'model'): model, (0, 'texture'): gvm})
    bml_archive.verify(template, out, {(0, 'model'): model, (0, 'texture'): gvm})
    check = verify(report, body, out)
    if check['triangles'] != len(tris):raise FormatError(f"The rebuilt model reads back {check['triangles']} triangles, expected {len(tris)}")
    for role, n in sorted(folded.items()):
        notes.append(f'{role} bones are not in the single model: its {n:,} vertex weights moved to body bone {anchors[role]}')
    shifted = sorted(i for i, v in moved_to.items() if i != v)
    if shifted:notes.append(f'{len(shifted)} bone(s) the game draws no model for carried weights; those moved to their nearest drawn parent bone')
    if shape_moved:notes.append('Proportion shape keys were baked into the model at the values in the file')
    if tinted:notes.append(f'{len(tinted)} material(s) have a base colour (the hair tint): it was multiplied into their textures')
    if new_card is not None:card = int(new_card)
    name = f'caelum_sc_{card:03x}_{sha(out)[:12]}.bml'
    return {'card': card, 'name': entry['name'], 'record': entry['index'], 'bml': name, 'file': out, 'triangles': len(tris),
            'materials': len(mine), 'textures': len(new_textures), 'notes': notes, 'stock_triangles': len(stock_tris),
            'bytes': len(out)}


def verify(report, body, bml):
    """Read a built BML back as Caelum will: the first model's node tree against the body's, its triangles and that
    every texture number is inside the bank. Returns {'triangles', 'nodes', 'textures'}; raises FormatError."""
    from . import bml_archive, character_gltf, figure_skins, npc_replacement as nr
    from .character_assembly import rest_nodes, skin_records
    from .character_morph import model_payload
    model = bml_archive.member(bml, 0, 'model');gvm = bml_archive.member(bml, 0, 'texture')
    tree = figure_skins.node_tree(model)
    if tree is None or len(tree) != BODY_NODES or tree != _walk_parents(body):
        raise FormatError('The rebuilt model does not have the body\'s 64-node tree')
    count = sr.gvm_layout(gvm)[1]
    chunks, _ = cw.chunks(model)
    if [c[0] for c in chunks] != [b'NJTL', b'POF0', b'NJCM', b'POF0']:raise FormatError('Rebuilt model layout is wrong')
    if len(nr.texture_list(model[chunks[0][1]:chunks[0][1] + chunks[0][2]])) != count:
        raise FormatError('Rebuilt texture list does not match its bank')
    payload = model_payload(model)
    nodes = rest_nodes(payload, motion=True)
    part = {'payload': payload, 'nodes': nodes, 'skin_records': skin_records(payload, nodes), 'motion': True, 'textures': []}
    states = []
    _, tris, _ = character_gltf.collect({'parts': {'model': part}}, {}, states)
    for state in states:
        if state is not None and state[0] is not None and (struct.unpack('>H', state[0][2:4])[0] & 0x1FFF) >= count:
            raise FormatError('A rebuilt triangle names a texture outside the bank')
    return {'triangles': len(tris), 'nodes': len(tree), 'textures': count}


def _walk_parents(body):
    """The body's parent list in the order Caelum walks a tree (figure_skins.node_tree: child before sibling)."""
    from . import figure_skins
    return figure_skins.node_tree(b'NJCM' + struct.pack('<I', len(body['payload'])) + bytes(body['payload']))


def preview_mesh(bml, name, motion=None, frame=0, textured=True):
    """Viewport geometry of a built single model (rest pose, its own textures): what the Modkit's 3D preview shows for
    a character with a custom model, instead of the stock parts (plan section 4.5, item 9). motion / frame: that pose
    (character_animation); textured=False leaves the images out (the later frames of an animation)."""
    from . import bml_archive, model_export
    from .character_assembly import rest_nodes, skin_records
    from .character_gltf import collect
    from .character_morph import model_payload
    from .formats import children
    from .textures import image
    model = bml_archive.member(bml, 0, 'model');bank = bml_archive.member(bml, 0, 'texture')
    payload = model_payload(model)
    nodes = rest_nodes(payload, motion=True)
    part = {'payload': payload, 'nodes': nodes, 'skin_records': skin_records(payload, nodes), 'motion': True, 'textures': []}
    if motion is not None:
        from .character_animation import posed_assembly
        part = posed_assembly({'parts': {'model': part}}, motion, frame)['parts']['model']
    _, triangles, _ = collect({'parts': {'model': part}})
    groups = model_export.Groups()
    for (_, slot), corners in triangles:
        groups.add(slot, [c[:4] for c in corners])
    if not any(g['indices'] for g in groups.by_texture.values()):raise FormatError('No geometry in the custom model')
    count = len(list(children('bank.gvm', bank)))
    # (a slot is a ninja_reader.Tex: an int subclass carrying the wrap mode; "type(slot) is int" left every texture out)
    images = {slot: image(bank, slot) for slot in groups.by_texture if isinstance(slot, int) and not isinstance(slot, bool) and 0 <= slot < count}         if textured else {}
    mesh = model_export.preview_mesh(groups, images)
    mesh['name'] = name
    mesh['cull'] = False   # characters are drawn with culling off (Frame_End 800FC81C)
    return mesh


# ---- the Strip Icon: the character's face strip in the deck editor's list ----
#
# The deck editor's character select screen (TCDeckEdit_SubMenu_SelectChara) draws each open row of its list with a
# sprite of its layout package deck_edit_sub_select_char.pae: PSO3_LayoutElem_SetTextByIndex 8024EFF0 with sprite
# number [0x8041DFB8 + 4 * list index] (UpdateScrollAnim 802887AC, BuildLayoutIntro 80287E68; a locked row uses sprite
# 9, the "?"). A sprite record of the package (16 bytes, the first table of its animation block) is
# {u16 texture, x, y, width, height, width, height, flags}: the 24 strips are 190 x 64 cells, four per 256 x 256
# texture, in textures 8..13 of the package's GVM. The list index of a card is its place in the s16 table 0x804245F0.
# An edit replaces that cell of the texture (the other three strips of the texture stay as they are); the project
# keeps it as an edit of the package's texture bank, like any other texture edit.

STRIP_PACKAGE = 'deck_edit_sub_select_char.pae'
STRIP_SIZE = (190, 64)
LIST_CARDS = (4, 2, 3, 6, 0x112, 0x113, 0x111, 1, 5, 0x110, 0x114, 0x115,                     # 0x804245F0: Hunters
              8, 7, 0x116, 0x11E, 0x11D, 0x118, 0x11C, 0x119, 0x117, 0x11B, 0x11A, 0x11F)    # Arkz
ROW_SPRITES = (10, 11, 18, 19, 14, 15, 16, 12, 21, 13, 17, 20, 22, 30, 24, 28, 23, 31, 29, 32, 26, 27, 25, 33)   # 0x8041DFB8


def _strip_package(report):
    asset = next((a for a in report['assets'] if a['depth'] == 0 and a['name'].lower() == STRIP_PACKAGE), None)
    bank = asset and next((a for a in report['assets'] if a.get('parent') == asset['id'] and a['kind'] == 'GVM texture bank'), None)
    if bank is None:raise FormatError(f'{STRIP_PACKAGE} is not on this disc')
    return asset, bank


def strip_cell(report, card):
    """(texture number, x, y, width, height) of a Story Character card's strip in the package's texture bank."""
    from .catalog import resolve
    from .formats import prs_decode
    card = int(card)
    if card not in LIST_CARDS:raise FormatError(f'Card {card} has no Strip Icon: only the 24 Story Character cards have one')
    sprite = ROW_SPRITES[LIST_CARDS.index(card)]
    cache = strip_cell.__dict__.setdefault('cache', {})
    asset, _ = _strip_package(report)
    key = (report.get('source'), asset.get('sha256'))
    if key not in cache:
        data = bytes(resolve(report, asset['id']))
        flags, size = struct.unpack_from('>HI', data, 2)
        offset, length = struct.unpack_from('>II', data, 12)
        body = (prs_decode(data, 0x20)[0] if flags & 1 else data[0x20:])[:size]
        block = body[offset:offset + length]
        table = struct.unpack_from('>I', block, 0)[0]
        cache.clear();cache[key] = [struct.unpack_from('>8H', block, table + 16 * n) for n in range(34)]
    texture, x, y, w, h = cache[key][sprite][:5]
    if (w, h) != STRIP_SIZE or x + w > 256 or y + h > 256 or not 8 <= texture <= 13:
        raise FormatError('The deck editor package does not have the expected strip layout')
    return texture, x, y, w, h


def _strip_texture(report, project, card, stock=False):
    from .catalog import resolve
    from .textures import image
    _, bank = _strip_package(report)
    data = project.bank_bytes(bank['id'], stock=stock) if project is not None else bytes(resolve(report, bank['id']))
    cell = strip_cell(report, card)
    return bank, data, cell, image(data, cell[0]).convert('RGBA')


def strip_image(report, project, card, stock=False):
    """The card's Strip Icon (190 x 64) as the project has it (stock=True: as on the disc)."""
    if is_new_story(project, card):return _new_strip_image(project, card, stock)
    _, _, (_, x, y, w, h), picture = _strip_texture(report, project, card, stock)
    return picture.crop((x, y, x + w, y + h))


def strip_edited(project, card):
    """Whether the project's strip of this card differs from the disc's."""
    if is_new_story(project, card):
        from . import card_art
        return new_strip_member(project, card) in card_art.manifest(project)
    if project is None or int(card) not in LIST_CARDS:return False
    try:
        _, bank = _strip_package(project.report)
        digest = project.edits.get(str(bank['id']))
        if digest is None:return False          # the package's textures are untouched (the usual case: no decoding)
        cache = strip_edited.__dict__.setdefault('cache', {})
        key = (digest, int(card))
        if key not in cache:
            if len(cache) > 256:cache.clear()
            cache[key] = strip_image(project.report, project, card).tobytes() != strip_image(project.report, project, card, stock=True).tobytes()
        return cache[key]
    except FormatError:
        return False


def _strip_store(project, bank, data, cell, texture, strip):
    from .textures import codec
    texture = texture.copy();texture.paste(strip, (cell[1], cell[2]))
    updated = codec(data, cell[0], struct.pack('<II', *texture.size) + texture.tobytes())
    stock = project.bank_bytes(bank['id'], stock=True)
    project.baseline(bank['id'])
    changes = dict(project.edits)
    # An edited bank stores its changed textures as exact RGBA, so it never equals the disc's bytes again: when every
    # picture is back to the disc's, the edit goes (Restore leaves nothing behind in the project or the pack).
    from .formats import children
    from .textures import image
    count = len(list(children('bank.gvm', stock)))
    if all(image(updated, i).convert('RGBA').tobytes() == image(stock, i).convert('RGBA').tobytes() for i in range(count)):
        changes.pop(str(bank['id']), None)
    else:changes[str(bank['id'])] = project.store(updated)
    project.change(changes)


def strip_apply(project, card, picture):
    """Replace the card's Strip Icon with a picture of any size (190 x 64 goes in as it is, anything else is resized to
    it): one Undo step. Returns True when the strip changed."""
    from PIL import Image
    if is_new_story(project, card):return _new_strip_apply(project, card, picture)
    bank, data, cell, texture = _strip_texture(project.report, project, card)
    strip = picture.convert('RGBA')
    if strip.size != STRIP_SIZE:strip = strip.resize(STRIP_SIZE, getattr(Image, 'Resampling', Image).LANCZOS)
    x, y, w, h = cell[1:]
    if texture.crop((x, y, x + w, y + h)).tobytes() == strip.tobytes():return False
    _strip_store(project, bank, data, cell, texture, strip)
    return True


def strip_restore(project, card):
    """Put the card's Strip Icon back to the disc's (the texture's other strips keep their edits). True when it changed."""
    if not strip_edited(project, card):return False
    if is_new_story(project, card):
        from . import card_art
        numbers = card_art.manifest(project);numbers.pop(new_strip_member(project, card))
        card_art._write(project, numbers)
        return True
    bank, data, cell, texture = _strip_texture(project.report, project, card)
    _strip_store(project, bank, data, cell, texture, strip_image(project.report, project, card, stock=True))
    return True


# A NEW Story Character card's strip is not in the layout package: Caelum draws it from a member of cardtex_full.afs
# (caelum_story_chars.txt strip=<member>, runtime/story_char.h sc_list_strip: the row's layout element draws the card
# texture stretched to its size, the way the large portrait's tiles are drawn). The members used are big-art tile slots
# of card numbers no card can have (ids above 0x2EF: 4 * (752 + 24) = 3104 and up, placeholders on the disc), one per
# free card number of the disc in ascending order, so a card's member never depends on the project's other cards. The
# project keeps the strip as card art of that member (a 256 x 256 picture: the pack ships it as the member file
# caelum_cardtex_<member>.gvm, laid out like a portrait tile); without one the row shows the base character's strip.
# The row's element is 256 x 64 (the stock sprite fills its left 190): the game stretches the whole texture over it,
# so the strip is the left 190 columns of the texture at its full height, and the rest is transparent (seen in game
# 2026-11-20: a strip filling the whole texture came out a third too wide).

NEW_STRIP_BASE = 4 * (0x2F0 + 24)
NEW_STRIP_SLOTS = 56                 # 3104..3159; the Deck Images follow (NEW_DECK_BASE), the stock deck pictures at 3216
NEW_DECK_BASE = NEW_STRIP_BASE + NEW_STRIP_SLOTS


def is_new_story(project, card):
    """Whether the card is one of the project's new Story Character cards."""
    if project is None or int(card) in LIST_CARDS:return False
    try:
        return any(c['id'] == int(card) for c in new_story_cards(project))
    except Exception:
        return False


def _free_slot(project, card, slots, what):
    """A free card number's place among the disc's free card numbers (ascending)."""
    from . import new_cards
    cache = new_strip_member.__dict__.setdefault('cache', {})
    key = project.report.get('source')
    if key not in cache:
        stock = set(new_cards.records_by_id(new_cards.stock_table(project)))
        cache.clear();cache[key] = [i for i in range(1, new_cards.ID_LIMIT + 1) if i not in stock]
    if int(card) not in cache[key]:raise FormatError(f'Card {card} is not a free card number of this disc')
    slot = cache[key].index(int(card))
    if slot >= slots:raise FormatError(f'Card {card} has no {what} slot (only the first {slots} free card numbers have one)')
    return slot


def new_strip_member(project, card):
    """The cardtex member that holds a new Story Character card's strip."""
    return NEW_STRIP_BASE + _free_slot(project, card, NEW_STRIP_SLOTS, 'Strip Icon')


def _new_strip_image(project, card, stock=False):
    from . import card_art, new_cards
    from PIL import Image
    edits = {} if stock else card_art.manifest(project)
    member = new_strip_member(project, card)
    if member in edits:
        texture = card_art._png_image(project, edits[member])
        return texture.crop((0, 0, texture.width * STRIP_SIZE[0] // card_art.TILE, texture.height)).resize(
            STRIP_SIZE, getattr(Image, 'Resampling', Image).LANCZOS)
    base = next(c['base'] for c in new_story_cards(project) if c['id'] == int(card))   # none yet: the row shows its base's
    return strip_image(project.report, project, base)


def _new_strip_apply(project, card, picture):
    import io
    from . import card_art
    from PIL import Image
    member = new_strip_member(project, card)
    strip = Image.new('RGBA', (card_art.TILE, card_art.TILE), (0, 0, 0, 0))
    strip.paste(picture.convert('RGBA').resize((STRIP_SIZE[0], card_art.TILE), getattr(Image, 'Resampling', Image).LANCZOS), (0, 0))
    edits = card_art.manifest(project)
    if member in edits and card_art._png_image(project, edits[member]).tobytes() == strip.tobytes():return False
    buffer = io.BytesIO();strip.save(buffer, format='PNG')
    card_art.apply(project, {member: buffer.getvalue()})
    return True


def strip_card(project, member):
    """The free card number whose new Story Character strip a cardtex member holds, else None."""
    try:
        new_strip_member(project, 0)
    except FormatError:
        pass
    free = new_strip_member.cache[project.report.get('source')]
    slot = int(member) - NEW_STRIP_BASE
    return free[slot] if 0 <= slot < min(NEW_STRIP_SLOTS, len(free)) else None


def parse_rules(blob):
    """caelum_story_chars.txt as {card: {'base', 'unlock', 'strip', 'deck', 'model', 'index', 'appearance', 'variant'}}
    (Import from Modpack). Raises FormatError for a damaged list."""
    out = {}
    try:
        for line in blob.decode('ascii').splitlines():
            words = line.split('#', 1)[0].split()
            if not words:continue
            card = int(words[0], 0)
            if not 1 <= card <= 0x2EF:raise ValueError()
            row = {'base': None, 'unlock': False, 'strip': None, 'deck': None, 'model': None, 'index': 0, 'appearance': None, 'variant': None}
            for word in words[1:]:
                name, eq, value = word.partition('=')
                if not eq:
                    if row['model'] is None or not word.isdigit():raise ValueError()
                    row['index'] = int(word)
                elif name == 'base':row['base'] = int(value, 0)
                elif name == 'unlock':row['unlock'] = {'0': False, '1': True}[value]
                elif name == 'strip':row['strip'] = int(value)
                elif name == 'deck':row['deck'] = int(value)
                elif name == 'model':
                    if not _bml_name_ok(value):raise ValueError()
                    row['model'] = value
                elif name == 'appearance':
                    if not _bml_name_ok(value[:-4] + '.bml') or not value.lower().endswith('.bin'):raise ValueError()
                    row['appearance'] = value
                elif name == 'variant':row['variant'] = int(value, 0)
            out[card] = row
    except (UnicodeError, ValueError, KeyError):
        raise FormatError('The Story Character list in the modpack is damaged.') from None
    return out


def model_counts(bml):
    """(triangles, textures) of a single-model BML, read the way verify reads one (no skeleton to compare with)."""
    from . import bml_archive, character_gltf
    from .character_assembly import rest_nodes, skin_records
    from .character_morph import model_payload
    try:
        model = bml_archive.member(bml, 0, 'model');gvm = bml_archive.member(bml, 0, 'texture')
        payload = model_payload(model)
        nodes = rest_nodes(payload, motion=True)
        part = {'payload': payload, 'nodes': nodes, 'skin_records': skin_records(payload, nodes), 'motion': True, 'textures': []}
        _, tris, _ = character_gltf.collect({'parts': {'model': part}})
        return len(tris), sr.gvm_layout(gvm)[1]
    except FormatError:
        raise
    except Exception:
        raise FormatError('A Story Character model in the modpack could not be read.') from None


def new_strips(project):
    """{card: member} of the project's new Story Character cards that have their own strip."""
    from . import card_art
    edits = card_art.manifest(project)
    out = {}
    for c in new_story_cards(project):
        try:
            member = new_strip_member(project, c['id'])
        except FormatError:
            continue
        if member in edits:out[c['id']] = member
    return out


# ---- the Deck Image: the face on the tile of each of the character's decks (deck editor, deck list) ----
#
# TCCAeObjDeckCharaImage_Render 802EAA00 draws a deck's tile picture as a kind-4 card sprite: member N of
# cardtex_full.afs, N from PSO3_Table26_GetValue 802EAD90 = 26 pairs {s16 card, u32 N} at 0x8042B278 (DECK_MEMBERS:
# the 24 Story Characters and cards 702 / 703). The texture is 256x256 and the tile shows its top-left 131x93 (sprite
# record 0x80477580: u1 130, v1 92 of 255). Any other card got -1: the tiles of a new Story Character's decks were
# blank (2026-11-21). Caelum (runtime/story_char.h) now answers a new card's deck=<member> of caelum_story_chars.txt,
# or else its base character's picture. A new card's member is a big-art slot of an impossible card number like its
# strip: NEW_DECK_BASE + its free-number slot (3160..3215, placeholders on the disc; the stock deck pictures start at
# 3216, so both pools stop at 56 slots; a disc has 51 free numbers). Its picture is the project's edit of that member,
# or else one made from the card's own picture at build time (deck_from_card: the top of the card picture), or else
# none (the base character's).

DECK_PICTURE = (131, 93)
DECK_MEMBERS = {8: 3216, 282: 3217, 278: 3231, 277: 3232, 5: 3233, 279: 3247, 3: 3248, 286: 3249, 6: 3250, 2: 3251,
                7: 3252, 285: 3253, 287: 3254, 1: 3255, 281: 3256, 283: 3257, 273: 3258, 284: 3259, 280: 3260,
                272: 3261, 4: 3262, 276: 3263, 275: 3264, 274: 3265}
NEW_DECK_SLOTS = 56


def new_deck_member(project, card):
    """The cardtex member that holds a new Story Character card's Deck Image."""
    return NEW_DECK_BASE + _free_slot(project, card, NEW_DECK_SLOTS, 'Deck Image')


def deck_card(project, member):
    """The free card number whose new Story Character Deck Image a cardtex member holds, else None."""
    try:
        new_strip_member(project, 0)
    except FormatError:
        pass
    free = new_strip_member.cache[project.report.get('source')]
    slot = int(member) - NEW_DECK_BASE
    return free[slot] if 0 <= slot < min(NEW_DECK_SLOTS, len(free)) else None


def _deck_crop(texture):
    """The shown part of a deck picture texture (scaled with it)."""
    from . import card_art
    scale = max(1, texture.width // card_art.TILE)
    return texture.crop((0, 0, DECK_PICTURE[0] * scale, DECK_PICTURE[1] * scale))


def deck_texture(picture):
    """A 256x256 deck picture texture: the picture stretched to 131x93 at the top left, black elsewhere (as the
    stock ones)."""
    from . import card_art
    from PIL import Image
    texture = Image.new('RGBA', (card_art.TILE, card_art.TILE), (0, 0, 0, 255))
    texture.paste(picture.convert('RGBA').resize(DECK_PICTURE, getattr(Image, 'Resampling', Image).LANCZOS), (0, 0))
    return texture


def deck_from_card(project, card):
    """A new Story Character's Deck Image made from its own card picture (the top of the full art, at the deck
    picture's proportions), or None while the card has the placeholder picture."""
    from . import card_art
    from PIL import Image
    try:
        picture, _, edited = card_art.current_image(project.report, project, card, card_art.FULL)
    except FormatError:
        return None
    if not edited:return None
    picture = card_art.cropped(picture, card_art.FULL)
    w = picture.width;h = min(picture.height, round(w * DECK_PICTURE[1] / DECK_PICTURE[0]))
    return picture.crop((0, 0, w, h)).resize(DECK_PICTURE, getattr(Image, 'Resampling', Image).LANCZOS)


def _stock_deck_image(report, project, card):
    from . import card_art
    member = DECK_MEMBERS[int(card)]
    edits = card_art.manifest(project) if project is not None else {}
    texture = card_art._png_image(project, edits[member]) if member in edits else card_art._decode(card_art.read_member(report, member))
    return _deck_crop(texture).resize(DECK_PICTURE)


def deck_image(report, project, card, stock=False):
    """The picture (131x93) on the tiles of the card's decks: a stock Story Character's from the game; a new one's own
    Deck Image, else the one made from its card picture, else its base character's. stock=True: without the
    project's Deck Image edit."""
    if is_new_story(project, card):
        from . import card_art
        edits = {} if stock else card_art.manifest(project)
        member = new_deck_member(project, card)
        if member in edits:return _deck_crop(card_art._png_image(project, edits[member])).resize(DECK_PICTURE)
        made = deck_from_card(project, card)
        if made is not None:return made
        base = next(c['base'] for c in new_story_cards(project) if c['id'] == int(card))
        return _stock_deck_image(report, project, base)
    if int(card) not in DECK_MEMBERS:raise FormatError(f'Card {card} has no Deck Image: only Story Character cards have one')
    return _stock_deck_image(report, project, card)


def deck_edited(project, card):
    """Whether a new Story Character card has a Deck Image of its own (not made from its card picture)."""
    from . import card_art
    if not is_new_story(project, card):return False
    try:
        return new_deck_member(project, card) in card_art.manifest(project)
    except FormatError:
        return False


def deck_apply(project, card, picture):
    """Give a new Story Character card its own Deck Image (any size; stretched to 131x93): one Undo step. True when
    it changed."""
    import io
    from . import card_art
    if not is_new_story(project, card):
        raise FormatError('Only a new Story Character card has a Deck Image of its own; the 24 stock ones keep the game\'s')
    member = new_deck_member(project, card)
    texture = deck_texture(picture)
    edits = card_art.manifest(project)
    if member in edits and card_art._png_image(project, edits[member]).tobytes() == texture.tobytes():return False
    buffer = io.BytesIO();texture.save(buffer, format='PNG')
    card_art.apply(project, {member: buffer.getvalue()})
    return True


def deck_restore(project, card):
    """Drop a new Story Character card's own Deck Image (it is made from its card picture again). True when it changed."""
    from . import card_art
    if not deck_edited(project, card):return False
    numbers = card_art.manifest(project);numbers.pop(new_deck_member(project, card))
    card_art._write(project, numbers)
    return True


def new_decks(project):
    """{card: (member, PNG bytes or None)} of the project's new Story Character cards that have a Deck Image: None =
    their own edit (card_art.pack_outputs ships it), bytes = made from the card picture for this build."""
    import io
    from . import card_art
    edits = card_art.manifest(project)
    out = {}
    for c in new_story_cards(project):
        try:
            member = new_deck_member(project, c['id'])
        except FormatError:
            continue
        if member in edits:
            out[c['id']] = (member, None)
            continue
        made = deck_from_card(project, c['id'])
        if made is not None:
            buffer = io.BytesIO();deck_texture(made).save(buffer, format='PNG')
            out[c['id']] = (member, buffer.getvalue())
    return out


# ---- project edits ----

def apply(project, prepared):
    """Store the model and list it for its card: one Undo step. Returns the card id. A disc model (plan_disc) is
    listed by its file name only: nothing is stored or packed, Caelum loads it from the disc."""
    rows = load(project)
    row = {'name': prepared['name'], 'record': prepared['record'], 'bml': prepared['bml'],
           'triangles': prepared['triangles'], 'textures': prepared['textures']}
    if prepared.get('disc'):
        row.update(disc=True, files={})
    else:
        row['files'] = {prepared['bml']: project.store(prepared['file'])}
    rows[prepared['card']] = row
    _save(project, rows)
    return prepared['card']


# ---- unused NPC models from the disc (a new Story Character's model without a GLB) ----
#
# Caelum's caelum_story_chars.txt takes model=<file.bml> of the pack OR of the disc (runtime/story_char.h). 34 of the
# 42 unused NPC files (unused_characters.json, family "npcs": rico_body.bml, bm_n_karen_t_body.bml, ...; the game
# never loads them) are single models on the players' 64-node body tree, so Caelum can draw one as a Story
# Character's whole body without any rebuilding: it moves with the card's class battle motions; its bone lengths are
# the NPC's own. Checked here the way verify() reads a model: the first model member's tree against the character's
# body (story_char_check does the same in game).

def _body_tree(report, entry):
    from . import character_assembly
    with character_assembly.baseline(None):
        body = character_assembly.assemble(report, entry)['parts']['body']
    if len(body['nodes']) != BODY_NODES:raise FormatError('The body of this character does not have the 64-bone skeleton')
    return _walk_parents(body)


def _disc_bml(report, name):
    from .catalog import resolve
    asset = next((a for a in report['assets'] if a['depth'] == 0 and a['name'] == name), None)
    if asset is None:raise FormatError(f'{name} is not on this disc')
    return bytes(resolve(report, asset['id']))


def _first_tree(data):
    from . import bml_archive, figure_skins
    return figure_skins.node_tree(bml_archive.member(data, 0, 'model'))


_disc_model_cache = {}


def disc_models(report, characters):
    """[(file name, label)] of the disc's unused NPC models that Caelum can draw as a Story Character (the players'
    64-node body tree), in name order. Cached per disc."""
    from . import asset_info
    key = report.get('identity', {}).get('header_sha256') or id(report)
    if key not in _disc_model_cache:
        entry = entry_of_card(characters, 1)   # Orland: the players' body tree (every Story Character shares it)
        want = _body_tree(report, entry) if entry is not None else None
        out = []
        for name, family in sorted(asset_info.unused_characters().items()):
            if family != 'npcs' or not name.lower().endswith('.bml') or not _bml_name_ok(name):continue
            try:
                if want is not None and _first_tree(_disc_bml(report, name)) == want:
                    stem = name[:-4]
                    for cut in ('bm_n_', 'bm_npc_', 'bm_'):
                        if stem.startswith(cut):stem = stem[len(cut):];break
                    out.append((name, f"{stem.replace('_body', '')}  (unused NPC: {name})"))
            except (FormatError, ValueError, KeyError, IndexError):
                continue
        _disc_model_cache[key] = out
    return list(_disc_model_cache[key])


def plan_disc(report, characters, entry, name, new_card=None):
    """A disc NPC model as a Story Character's single model (the same result shape as plan(), with 'disc': True and no
    file). entry: the character whose body the model must match (the base, or the chosen appearance)."""
    if name not in {n for n, _ in disc_models(report, characters)}:
        raise FormatError(f'{name} is not one of the unused NPC models a Story Character can use')
    data = _disc_bml(report, name)
    if _first_tree(data) != _body_tree(report, entry):
        raise FormatError(f"{name} does not have this character's 64-node body tree")
    triangles, textures = model_counts(data)
    card = int(new_card) if new_card is not None else card_of(entry)
    return {'card': card, 'name': entry['name'], 'record': entry['index'], 'bml': name, 'file': None, 'disc': True,
            'triangles': triangles, 'materials': None, 'textures': textures, 'bytes': len(data), 'title': name,
            'notes': [f'Drawn from the disc file {name}: nothing is copied into the modpack.',
                      'It moves with the battle motions of the class the appearance gives; its proportions are the NPC\'s own.']}


def remove(project, entry):
    """Take the character's custom model out of the project (its stock look returns). True when there was one."""
    card = card_of(entry);rows = load(project)
    if card not in rows:return False
    del rows[card]
    _save(project, rows)
    return True


# A NEW Story Character's own appearance record (caelum_story_chars.txt appearance=<file.bin>, runtime/story_char.h):
# the record of any named character of the disc's appearance tables, copied into the pack in the game's memory layout
# (character_catalog.native_visual: the tables are little-endian in their numeric fields). The card keeps the source
# as {'table', 'index', 'name', 'variant'}: variant is the story texture set of a Story Character's record (its
# story index), None for anyone else (the record's own parts and textures are drawn then).

APPEARANCE_TABLES = ('npcplayerchar.dat', 'gameshowchar.dat')
APPEARANCE_SIZE = 0x50


def appearance_source(entry):
    """The 'appearance' value of a new Story Character card for a named character (character_catalog entry)."""
    if not isinstance(entry, dict) or entry.get('table') not in APPEARANCE_TABLES or type(entry.get('index')) is not int:
        raise FormatError('Choose a named character (an appearance record of the disc)')
    story = entry.get('story_index')
    return {'table': entry['table'], 'index': entry['index'], 'name': str(entry.get('name') or f"record {entry['index']}"),
            'variant': story if type(story) is int and entry['table'] == 'npcplayerchar.dat' else None}


def check_appearance(source):
    if not isinstance(source, dict) or set(source) != {'table', 'index', 'name', 'variant'} or source['table'] not in APPEARANCE_TABLES \
            or type(source['index']) is not int or not 0 <= source['index'] < 4096 or not isinstance(source['name'], str) \
            or len(source['name']) > 64 or not (source['variant'] is None or (type(source['variant']) is int and 0 <= source['variant'] <= 0x18)):
        raise FormatError('Invalid Story Character appearance')
    return source


def _appearance_table(report, table):
    from .catalog import resolve
    asset = next((a for a in report['assets'] if a['depth'] == 0 and a['name'].lower().rsplit('/', 1)[-1] == table), None)
    if asset is None:raise FormatError(f'{table} is not on this disc')
    return bytes(resolve(report, asset['id']))


def appearance_bytes(report, source):
    """The 0x50-byte record of an appearance source, in the game's memory layout (what the pack's .bin file holds)."""
    from .character_catalog import native_visual
    data = _appearance_table(report, check_appearance(source)['table'])
    raw = data[source['index'] * APPEARANCE_SIZE:(source['index'] + 1) * APPEARANCE_SIZE]
    if len(raw) != APPEARANCE_SIZE:raise FormatError(f"{source['table']} has no record {source['index']}")
    return native_visual(raw)


def appearance_name(card):
    return f'caelum_sc_{int(card):03x}_look.bin'


def find_appearance(report, record, variant=None):
    """The appearance source whose record equals these 0x50 bytes (Import from Modpack), else None."""
    from .character_catalog import native_visual
    if len(record) != APPEARANCE_SIZE:return None
    want = native_visual(bytes(record))
    for table in APPEARANCE_TABLES:
        try:data = _appearance_table(report, table)
        except FormatError:continue
        for index in range(len(data) // APPEARANCE_SIZE):
            if data[index * APPEARANCE_SIZE:(index + 1) * APPEARANCE_SIZE] == want:
                return {'table': table, 'index': index, 'name': f'{table} record {index}',
                        'variant': variant if type(variant) is int and 0 <= variant <= 0x18 else None}
    return None


def remove_card(project, card):
    """Take a card's custom model out of the project (a stock Story Character's stock look returns; a new one looks
    like its base again). True when there was one."""
    rows = load(project)
    if int(card) not in rows:return False
    del rows[int(card)]
    _save(project, rows)
    return True


def _appearance_words(card, has_model):
    source = card['story'].get('appearance')
    if not source:return ''
    # (a custom model draws no story textures, so the texture set is named only without one)
    return f" appearance={appearance_name(card['id'])}" + (f" variant={source['variant']}" if source.get('variant') is not None and not has_model else '')


def rules_text(rows, new=(), strips=None, decks=None):
    """caelum_story_chars.txt: rows = the stock characters' custom models ({card: row}); new = the project's new
    Story Character cards (new_cards dicts with 'story'); strips / decks = {card: cardtex member} of their own strips /
    Deck Images."""
    strips = strips or {};decks = decks or {}
    ids = {c['id'] for c in new}
    lines = ['# Story Character card -> the single model Caelum draws for its whole body in battle (same 64-node tree)']
    lines += [f"{card} model={rows[card]['bml']}" for card in sorted(rows) if card in VARIANT_OF_CARD]
    if new:
        lines.append('# new Story Character card: base = the stock character it borrows from; unlock=1 gives the card to the player')
        lines += [f"{c['id']} base={c['base']} unlock={1 if c['story'].get('unlock', True) else 0}"
                  + (f" strip={strips[c['id']]}" if c['id'] in strips else '')
                  + (f" deck={decks[c['id']]}" if c['id'] in decks else '')
                  + (f" model={rows[c['id']]['bml']}" if c['id'] in rows else '')
                  + _appearance_words(c, c['id'] in rows) for c in sorted(new, key=lambda c: c['id'])]
    return ('\n'.join(lines) + '\n').encode('ascii')


def new_story_cards(project):
    """The project's new Story Character cards (new_cards)."""
    from . import new_cards
    return [c for c in new_cards.load(project) if new_cards.is_story(c)]


def pack_outputs(project, outputs, manifest):
    """Add caelum_story_chars.txt and the model files to a build's outputs."""
    rows = load(project);new = new_story_cards(project)
    if not rows and not new:return
    spec = _spec_asset(project)
    files = {}
    # (a model row of a new card that was removed since stays in the project, unused: it is not shipped)
    rows = {card: row for card, row in rows.items() if card in VARIANT_OF_CARD or any(c['id'] == card for c in new)}
    if not rows and not new:return
    for card, row in rows.items():
        for name, digest in row['files'].items():
            data = project.object(digest)
            if name.lower() in outputs or name.lower() in files:raise FormatError(f'{name} is listed twice in the pack')
            files[name.lower()] = (name, data)
    for c in new:   # a new card's own appearance record: a 0x50-byte file of the pack
        if c['story'].get('appearance'):
            name = appearance_name(c['id'])
            if name in outputs or name in files:raise FormatError(f'{name} is listed twice in the pack')
            files[name] = (name, appearance_bytes(project.report, c['story']['appearance']))
    # a Deck Image made from the card picture: its member file goes into the pack here (own ones: card_art.pack_outputs)
    from . import card_art
    decks = new_decks(project)
    for card, (member, png) in sorted(decks.items()):
        if png is None:continue
        name = card_art.member_name(member)
        if name in outputs or name in files:raise FormatError(f'{name} is listed twice in the pack')
        files[name] = (name, card_art.member_file(project.report, member, png)[0])
    text = rules_text(rows, new, new_strips(project), {card: member for card, (member, _) in decks.items()})
    if RULES in outputs:raise FormatError(f'{RULES} is already in the pack')
    outputs[RULES] = (RULES, text)
    outputs.update(files)
    for name, data in [(RULES, text)] + [v for v in files.values()]:
        manifest.append({'path': name, 'entry': name, 'story_characters': True, 'sha256': sha(data), 'bytes': len(data),
                         **({'source_id': spec['id']} if spec is not None else {})})
