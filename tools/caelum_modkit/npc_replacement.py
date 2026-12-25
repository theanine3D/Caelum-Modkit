"""NPC model replacement: a Blender model skinned to a field NPC's exported skeleton → that NPC's Ninja chunk model,
with any topology, any number of materials and new textures (its BML texture bank grown to match).

Native contracts:
- Field NPCs load through TBinModel_LoadByName 8001C990 (e.g. TObjNpcHeroScientist_LoadModel 802E0CA4 →
  "bm_hkenk_body.bml"): each model member's NJTL/NJCM chunks are registered (each followed by POF0) and the entry's
  own GVM member is uploaded into that model's texture list with Gvr_UploadToGX 8038C7E0, which sets the list count
  from the GVM. So the NJTL name list and the GVM grow together (as for props, prop_replacement; proven in game).
- The chunk model is rebuilt by chunk_writer.rewrite (weighted vertices per bone, one polygon list, node tree kept so
  the NPC's motions still drive it). A triangle's draw state is a stock polygon-list state with the texture command's
  texture number (low 13 bits of its s16, port_Nj_EnvMapTextureCmd) set to the material's texture.
- BML members must stay within the game's read buffers (prop_replacement.DECODED_LIMIT / STORED_LIMIT).
- Model-REL NPCs (npc_*_data.rel, e.g. PSO3_Npc_LoadA00Body 800A7FB4): the REL through FileEntry_Create (buffer
  sized from the file; chunk_writer.rewrite_rel rebuilds the relocation list) and a separate GVM through
  LoadPvmFileTls 800FD360, which builds the texture list from the GVM's own count (heap buffer above 0x37000
  bytes). There is no name list in the model, so growing the GVM file is enough.

Textures: an image identical to one of the NPC's stock textures uses that texture; any other image becomes a new
texture (CMPR, power-of-two sides up to 256, resampled when needed) appended to the bank.
"""
import collections, copy, hashlib, struct

from .formats import FormatError
from . import chunk_writer as cw, scene_replacement as sr

MAX_SIDE = 256


def sha(data):return hashlib.sha256(data).hexdigest()


def _pow2(n):
    p = 1
    while p < n and p < MAX_SIDE:p <<= 1
    return min(p, MAX_SIDE)


def _texture(image, name):
    """sr.Texture (RGBA, power-of-two sides <= 256) and a note when it had to be resampled."""
    from PIL import Image
    image = image.convert('RGBA');w, h = _pow2(image.width), _pow2(image.height);note = ''
    if (w, h) != image.size:
        note = f'{name}: {image.width}x{image.height} resampled to {w}x{h}';image = image.resize((w, h), Image.LANCZOS)
    return sr.Texture(w, h, image.tobytes(), name[:27], note), note


def texture_list(njtl):
    """Names of an NJTL payload ({entries, count}, 12-byte entries {name, attr, texaddr})."""
    entries, count = struct.unpack_from('>II', njtl, 0)
    if not 0 <= count <= sr.MAX_TEXTURES or entries + count * 12 > len(njtl):raise FormatError('Invalid NJTL texture list')
    names = []
    for i in range(count):
        at = struct.unpack_from('>I', njtl, entries + i * 12)[0];end = njtl.find(b'\0', at)
        if not 0 <= at < len(njtl) or end < 0:raise FormatError('Invalid NJTL texture name')
        names.append(njtl[at:end])
    return names


GLTF_WRAP = {33071: 0, 10497: 1, 33648: 2}   # glTF sampler wrap → GX code (0 clamp, 1 repeat, 2 mirror)


def chunk_wrap_bits(wrap):
    """Texture-command flag bits for a wrap (S, T), as port_Nj_EnvMapTextureCmd (0x80392B8C) reads them:
    S clamp 0x2000 / mirror 0x8000, T clamp 0x1000 / mirror 0x4000, neither = repeat."""
    s, t = wrap
    return (0x2000 if s == 0 else 0x8000 if s == 2 else 0) | (0x1000 if t == 0 else 0x4000 if t == 2 else 0)


def _with_texture(state, number, wrap=None):
    """The draw state with its texture command pointing at texture `number`; wrap (S, T) GX codes, when given,
    replace the command's wrap bits (else the stock command's wrap stays)."""
    tex, mats, strip = state
    if tex is None:raise FormatError('The stock draw state has no texture command')
    cmd, value = struct.unpack('>HH', tex[:4])
    if wrap is not None:
        cmd = (cmd & ~0xF000) | chunk_wrap_bits(wrap)
    return (struct.pack('>HH', cmd, (value & ~0x1FFF) | number), mats, strip)


# Strip flag bits (high byte of the strip command) that change how a material looks: bit 0 ignore light
# (port_Nj_EnvMapChannels), bit 3 blending (port_Nj_EnvMapBlendCmd), bit 6 environment map.
STRIP_UNLIT, STRIP_BLEND, STRIP_ENV = 0x01, 0x08, 0x40


def _with_material_flags(state, material):
    """A borrowed stock draw state for a material of the GLB's own (no stock texture slot): the lighting, blending and
    environment-map bits come from the material, not from whichever stock state the node drew most. Without this a
    new material took, on some nodes, a stock special effect's state (2026-11-25: 1757 of the imported Pikachu's
    triangles got the Rag Rappy's eye-shine state, ignore light + blending, and drew flat bright patches).
    Unlit: KHR_materials_unlit or the Modkit's caelum_render "lit": false. Blending: alphaMode BLEND / MASK or a
    caelum_render blend other than opaque."""
    tex, mats, strip = state
    cmd, extra = strip
    render = (material.get('extras') or {}).get('caelum_render') or {}
    unlit = 'KHR_materials_unlit' in (material.get('extensions') or {}) or render.get('lit') is False
    blend = material.get('alphaMode') in ('BLEND', 'MASK') or render.get('blend') not in (None, 'opaque')
    flags = (cmd >> 8) & 0xFF & ~(STRIP_UNLIT | STRIP_BLEND | STRIP_ENV)
    flags |= (STRIP_UNLIT if unlit else 0) | (STRIP_BLEND if blend else 0)
    return (tex, mats, ((cmd & 0xFF) | flags << 8, extra))


def sampler_wrap(gltf, ref):
    """The (S, T) GX wrap of a glTF texture reference's sampler (glTF default: repeat)."""
    texture = (gltf.get('textures') or [])[ref['index']] if 0 <= ref.get('index', -1) < len(gltf.get('textures') or []) else {}
    samplers = gltf.get('samplers') or []
    sampler = samplers[texture['sampler']] if isinstance(texture.get('sampler'), int) and 0 <= texture['sampler'] < len(samplers) else {}
    wrap = tuple(GLTF_WRAP.get(sampler.get(k, 10497)) for k in ('wrapS', 'wrapT'))
    if None in wrap:raise FormatError('Unknown texture wrap mode in the GLB')
    return wrap


def _merge(influences):
    out = {}
    for n, w in influences:out[n] = out.get(n, 0) + w
    return list(out.items())


def _current(reader, asset_id):
    return reader.object(reader.edits[str(asset_id)]) if str(asset_id) in reader.edits else reader.read(asset_id, False)


def plan(report, characters, npc, glb, reader, check_source=True):
    """Validated replacement of a field NPC's model (and texture bank) from a Blender GLB; mutates nothing.
    check_source=False accepts a GLB exported from another NPC on the same 64-bone town skeleton (npc_pool)."""
    from . import bone_names, character_catalog, character_gltf, character_import as ci, textures
    if npc.get('kind') not in ('bml', 'rel'):raise FormatError('Model replacement supports BML and model-REL field NPCs')
    if npc.get('texture_asset') is None:raise FormatError('This NPC model has no texture bank of its own')
    rel = npc['kind'] == 'rel'
    model_id, bank_id = npc['model_asset'], npc['texture_asset']
    stock_file, gvm = _current(reader, model_id), _current(reader, bank_id)
    whole, rest = stock_file, b''
    gltf, accessor, picture = ci.parse_glb(glb, game_units=True)
    extras = ci.provenance(gltf)
    if extras is not None and check_source:
        part = (extras.get('parts') or {}).get('model') or {}
        if part.get('source_asset') != model_id:raise FormatError('This GLB was exported from another character; export this NPC and model on its skeleton')
    assembly = character_catalog.npc_assembly(report, npc, {model_id: stock_file})
    part = assembly['parts']['model']
    # Stock draw states, per texture slot and overall.
    states, origins, draw_nodes = [], {}, []
    _, stock_tris, stock_materials = character_gltf.collect(assembly, origins, states, draw_nodes)
    by_slot, overall, slot_nodes, node_textured = {}, collections.Counter(), {}, {}
    # Per exported material (a slot drawn blended and opaque, lit and unlit... has one for each; the wrap comes from the
    # GLB): its nodes and the states each used there.
    from .model_export import unsplit_look
    look_nodes = {}
    for name, state, node in zip(character_gltf.triangle_names(stock_tris, stock_materials), states, draw_nodes):
        look_nodes.setdefault(unsplit_look(name)[1], {}).setdefault(node, collections.Counter())[state] += 1
    for ((role, slot), _), state, node in zip(stock_tris, states, draw_nodes):
        by_slot.setdefault(slot, collections.Counter())[state] += 1;overall[state] += 1
        # Per texture slot, the nodes whose own lists drew it and the state each used there: a triangle is drawn
        # by the earliest such node at which its vertices are complete, with that node's state, so draw order
        # (additive parts such as the Scientist's crest drawn over the head) and material context stay as stock.
        slot_nodes.setdefault(slot, {}).setdefault(node, collections.Counter())[state] += 1
        if state[0] is not None:node_textured.setdefault(node, collections.Counter())[state] += 1
    order = {n['index']: i for i, n in enumerate(part['nodes'])}
    if not overall:raise FormatError('The stock NPC model draws no triangles to take a draw state from')
    textured = collections.Counter({s: c for s, c in overall.items() if s[0] is not None})
    if not textured:raise FormatError('The stock NPC model draws no textured triangles')
    # Texture names and bank must agree (the game sets the list count from the GVM); REL NPCs have no name list.
    count = sr.gvm_layout(gvm)[1]
    if not rel:
        chunks, tail = cw.chunks(stock_file)
        tags = [c[0] for c in chunks]
        if (len(tags) > 4 and tags[:4] == [b'NJTL', b'POF0', b'NJCM', b'POF0'] and not any(tail)
                and all(t == b'POF0' for t in tags[5::2]) and all(t == b'NJCM' for t in tags[4::2])):
            # further chunk models after the first (an item's blade effect): the first is rebuilt, the rest kept
            rest = stock_file[chunks[4][1] - 8:];stock_file = stock_file[:chunks[4][1] - 8];tags = tags[:4]
        if tags == [b'NJCM', b'POF0'] and not any(tail):
            names = None   # no texture list of its own (Episode I&II Canadine, De Rol Le): its bank's textures by number
        else:
            if tags != [b'NJTL', b'POF0', b'NJCM', b'POF0'] or any(tail):raise FormatError('Expected an NPC model laid out NJTL, POF0, NJCM, POF0')
            names = texture_list(stock_file[chunks[0][1]:chunks[0][1] + chunks[0][2]])
            if count != len(names):raise FormatError('The model\'s texture list and its GVM have different counts')
    stock_images = {}
    for i in range(count):
        try:stock_images[i] = textures.image(gvm, i).convert('RGBA')
        except FormatError:pass
    # Materials → texture numbers (stock image reused, else a new texture).
    mine = ci.gltf_corners(gltf, accessor)
    by_name = {m.get('name'): m for m in gltf.get('materials', [])}
    joints = {f"model_{n['index']:03d}": n['index'] for n in part['nodes']}
    # Weights on bones the drawer runs no model for (chunk_writer needs drawn nodes) move to the nearest drawn ancestor.
    drawn = character_gltf.drawn_nodes(part, 'model');by_index = {n['index']: n for n in part['nodes']};moved_to = {}
    def drawn_bone(index):
        if index not in moved_to:
            k = index
            while k is not None and not drawn.get(k):
                parent = by_index[k]['parent'];k = part['nodes'][parent]['index'] if parent is not None else None
            if k is None:raise FormatError(f'Bone {bone_names.display(part["nodes"], index) or f"model_{index:03d}"} has no drawn ancestor to carry its weights')
            moved_to[index] = k
        return moved_to[index]
    from .model_export import unsplit_name
    new_textures, numbers, notes, tris = [], {}, [], []
    # A file exported before that split has only the plain materials: those take any state of their slot.
    looks = {unsplit_look(n) for n in by_name if isinstance(n, str)}
    split_slots = {plain for plain, own in looks if own != plain and own in look_nodes}
    for name, triangles in mine.items():
        material = by_name.get(name) or {}
        ref = (material.get('pbrMetallicRoughness') or {}).get('baseColorTexture')
        slot_name = unsplit_name(name) or ''   # a slot drawn with several wraps has several materials; each brings its wrap
        stock_slot = int(slot_name[len('model_slot'):]) if slot_name.startswith('model_slot') and slot_name[len('model_slot'):].isdigit() else None
        own_nodes = look_nodes.get(unsplit_look(name)[1]) if slot_name in split_slots else None
        nodes_here = own_nodes or slot_nodes.get(stock_slot) or {}
        base = (sum(own_nodes.values(), collections.Counter()) if own_nodes else by_slot.get(stock_slot) or textured).most_common(1)[0][0]
        if base[0] is None:base = textured.most_common(1)[0][0]
        wrap = sampler_wrap(gltf, ref) if ref is not None else None   # Blender's Image Texture extension → wrap bits
        untextured = False
        if ref is None:
            number = stock_slot if stock_slot is not None and stock_slot < count else None
            # a stock part the export draws without a texture slot (material model_slotNone): drawn again with the
            # model's own draw states for those triangles (no texture command, or one without UVs)
            untextured = number is None and bool(by_slot.get(None))
            if number is None and not untextured:raise FormatError(f'Material "{name}" has no texture; give it an image (Base Color) or use a stock material')
        else:
            image = picture(ref['index']).convert('RGBA')
            number = next((i for i, s in stock_images.items() if s.size == image.size and s.tobytes() == image.tobytes()), None)
            if number is None:
                key = (image.size, image.tobytes())
                if key not in numbers:
                    texture, note = _texture(image, f'npc_{len(new_textures):02d}')
                    numbers[key] = count + len(new_textures);new_textures.append(texture)
                    if note:notes.append(note)
                number = numbers[key]
        if untextured:
            candidates = {node: c.most_common(1)[0][0] for node, c in (slot_nodes.get(None) or {}).items()}
            plain = by_slot[None].most_common(1)[0][0]
        else:
            candidates = {node: c.most_common(1)[0][0] for node, c in nodes_here.items() if c.most_common(1)[0][0][0] is not None}
            if not candidates:candidates = {node: c.most_common(1)[0][0] for node, c in node_textured.items()}
        ranked = sorted(candidates, key=order.get)
        for t in triangles:
            try:influences = [_merge([(drawn_bone(joints[j]), w) for j, w in c['influences']]) for c in t]
            except KeyError as error:
                raise FormatError(f'A vertex is weighted to "{error.args[0]}", which is not one of this NPC\'s bones; parent the model to the exported armature')
            last = max(order[n] for inf in influences for n, _ in inf)
            node = next((n for n in ranked if order[n] >= last), None)   # earliest stock node with complete vertices
            if untextured:
                state = candidates[node] if node is not None else plain
            else:
                state = _with_texture(candidates[node] if node is not None else base, number, wrap)
                if stock_slot is None:state = _with_material_flags(state, material)
            tris.append((state, [(c['position'], c['normal'], c['uv'], inf) for c, inf in zip(t, influences)], node))
    if not tris:raise FormatError('The GLB has no triangles skinned to the NPC')
    shifted = sorted(k for k, v in moved_to.items() if k != v)
    if shifted:notes.append(f'{len(shifted)} bone(s) the game draws no model for carried weights; those weights moved to their nearest drawn parent bone')
    write = cw.rewrite_rel if rel else cw.rewrite
    model = write(stock_file, copy.deepcopy(part['nodes']), drawn, tris, None)
    if new_textures and rel:
        gvm_out = sr.grow_gvm(gvm, new_textures)
    elif new_textures and names is None:
        raise FormatError('This model has no texture list of its own, so it can only use the textures it has; give its '
                          'materials the exported images')
    elif new_textures:
        from .prop_replacement import build_gjtl, chunk
        njtl, pointers = build_gjtl(names + [t.name.encode('ascii', 'replace') for t in new_textures])
        mc, _ = cw.chunks(model)
        model = chunk(b'NJTL', njtl) + chunk(b'POF0', cw.pof0_encode(pointers)) + model[mc[2][1] - 8:]
        gvm_out = sr.grow_gvm(gvm, new_textures)
    else:
        gvm_out = gvm
    model += rest
    if not rel:_limits(model, gvm_out)
    verify(report, npc, model, gvm_out, len(tris))
    return {'npc': npc['name'], 'model': model_id, 'bank': bank_id, 'file': model, 'gvm': gvm_out,
            'source_sha256': sha(whole), 'bank_sha256': sha(gvm), 'triangles': len(tris), 'materials': len(mine),
            'textures_added': len(new_textures), 'stock_triangles': len(stock_tris), 'notes': notes,
            'model_name': report['assets'][model_id]['name'], 'bank_name': report['assets'][bank_id]['name']}


def _limits(model, gvm):
    from .prop_replacement import DECODED_LIMIT, STORED_LIMIT
    from prs_encode import compress
    for label, blob in (('model', model), ('texture bank', gvm)):
        if len(blob) > DECODED_LIMIT:raise FormatError(f'The new {label} is {len(blob):,} bytes; the import limit is {DECODED_LIMIT:,}')
        if len(compress(blob)) > STORED_LIMIT:raise FormatError(f'The new {label} compresses above the {STORED_LIMIT:,}-byte import limit')


def verify(report, npc, model, gvm, expected):
    """Read the rebuilt model back as the game draws it: the triangle count, every texture number inside the list."""
    from . import character_catalog, character_gltf
    count = sr.gvm_layout(gvm)[1]
    if npc['kind'] != 'rel':
        chunks, _ = cw.chunks(model)
        if chunks[0][0] == b'NJTL':
            names = texture_list(model[chunks[0][1]:chunks[0][1] + chunks[0][2]])
            if len(names) != count:raise FormatError('Rebuilt texture list does not match the grown GVM')
    assembly = character_catalog.npc_assembly(report, npc, {npc['model_asset']: model})
    states = []
    _, tris, _ = character_gltf.collect(assembly, {}, states)
    if len(tris) != expected:raise FormatError(f'Rebuilt model reads back {len(tris)} triangles, expected {expected}')
    for tex, _, _ in states:
        if tex is not None and (struct.unpack('>H', tex[2:4])[0] & 0x1FFF) >= count:raise FormatError('A rebuilt triangle names a texture outside the list')


def apply(project, prepared):
    """Store the model and its bank as one Undo step."""
    from .scene_import import Reader
    reader = Reader(project.report, project)
    if sha(_current(reader, prepared['model'])) != prepared['source_sha256'] or sha(_current(reader, prepared['bank'])) != prepared['bank_sha256']:
        raise FormatError('The NPC model or its textures changed while the replacement was reviewed; import again')
    project.baseline(prepared['model']);project.baseline(prepared['bank'])
    edits = dict(project.edits);edits[str(prepared['model'])] = project.store(prepared['file'])
    if prepared['gvm'] != _current(reader, prepared['bank']):edits[str(prepared['bank'])] = project.store(prepared['gvm'])
    before = copy.deepcopy(project.state)
    try:project.change(edits)
    except Exception:project.state = before;raise
    return prepared['triangles']
