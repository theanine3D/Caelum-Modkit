"""Character assembly provenance, derived from the native loader and node walkers.

Source parts, joints and native skin records remain distinct even when their
geometry is displayed together. Native resource import is not implemented.
"""
import contextlib
import contextvars
import struct
import hashlib
from .formats import FormatError


# The files a character is read from: stock, or with the project's edits over them ({asset id: bytes},
# project_overrides / npc_project_overrides). Exports and the import that compares against them read through it, so
# an edited character exports as it is in the project and comes back as changes to that state.
_BASELINE = contextvars.ContextVar("caelum_character_baseline", default=None)


@contextlib.contextmanager
def baseline(edits):
    """Read characters with these edited files ({asset id: bytes}) in place of the disc's, inside the block."""
    token = _BASELINE.set(dict(edits) if edits else None)
    try:
        yield
    finally:
        _BASELINE.reset(token)


def with_baseline(overrides=None):
    """overrides over the active baseline (None when neither has anything)."""
    edits = _BASELINE.get()
    if not edits:
        return overrides
    return dict(edits, **(overrides or {}))


def current(report, asset_id):
    """An asset's bytes as the active baseline has them (the disc's when not edited)."""
    from .catalog import resolve
    edits = _BASELINE.get()
    return edits[asset_id] if edits and asset_id in edits else resolve(report, asset_id)


def edit_stamp(edits):
    """{asset id (text): sha256} of baseline edits: written into an export, compared on import."""
    return {str(k): hashlib.sha256(v).hexdigest() for k, v in sorted((edits or {}).items())}


def node_records(payload, root=0):
    """Native preorder, including hidden/break nodes; offsets identify instances.

    PSO3_NetConfig_BuildSettingsFlags (800A026C, historical misleading symbol)
    builds this exact node-record order. Nj_DrawMotionTree (8038B29C) visits the
    child at +2C and sibling at +30 regardless of HIDE/BREAK, and the capture
    callback (800A0558) advances one 0x30-byte matrix slot per visited node.
    Unlike the static draw walker, BREAK does not prune this skeleton traversal.
    """
    records=[]
    pending=[(root,None,frozenset())]
    while pending:
        offset,parent,ancestors=pending.pop()
        if offset in ancestors:raise FormatError('Cycle in character node hierarchy')
        if offset<0 or offset+0x34>len(payload):raise FormatError('Character node outside model payload')
        if len(records)>=65536:raise FormatError('Character node traversal limit exceeded')
        words=struct.unpack_from('>13I',payload,offset)
        index=len(records)
        records.append({'index':index,'offset':offset,'parent':parent,'flags':words[0],'model_offset':words[1]})
        path=ancestors|{offset}
        if words[12]:pending.append((words[12],parent,path))
        if words[11]:pending.append((words[11],index,path))
    return records


def model_node_records(data):
    # Same container and endian handling as the existing model exporter.
    from .model_export import bml,is_little_endian_nj,nj_to_gamecube
    chunks=[(magic,payload) for magic,payload in bml.iter_chunks(data) if magic in (b'NJCM',b'GJCM')]
    if len(chunks)!=1:raise FormatError('Expected one character model chunk')
    magic,payload=chunks[0]
    if is_little_endian_nj(payload):payload=nj_to_gamecube(payload)
    return node_records(payload)


def attachment_nodes(data):
    """Player draw attachment slots, from TObjPlayer_DrawAttachedParts (800D818C).

    Return source node offsets and traversal/parent indices, not guessed bone
    names. Geometry import must still retain its explicit source part/instance.
    """
    nodes=model_node_records(data)
    if len(nodes)<=0x3B:raise FormatError('Character body lacks native attachment matrix slots')
    return {'head':nodes[0x3A],'hair':nodes[0x3B],'cap':nodes[0x3B]}


def source_parts(report, recipe, overrides=None):
    """Resolve an audited appearance without changing any disc/project bytes.

    Every file/member must still have its audited identity. No name search or
    nearest-match fallback can replace a missing or mismatched source part.
    """
    from .catalog import resolve
    overrides=with_baseline(overrides)
    if recipe['disc']!=report['identity']['disc_id']:raise FormatError('Appearance belongs to another disc region')
    cache={}
    def asset_bytes(asset_id):
        if asset_id not in cache:cache[asset_id]=resolve(report,asset_id)
        return cache[asset_id]
    parts={role:_part_bytes(part,overrides,asset_bytes) for role,part in recipe['parts'].items()}
    sources=[]
    for blend in recipe['morph_sources'].get('selected',[]):
        source={'shape':blend['shape']}
        for role in ('head','body'):
            entry=blend[role]
            member=_member_id(report,entry['bank_asset'],ordinal=entry.get('ordinal')) if overrides else None
            if member is not None and member in overrides:
                source[role]=overrides[member]   # an edited shape member (project / import check)
                continue
            bank=asset_bytes(entry['bank_asset'])
            data=bank[entry['offset']:entry['offset']+entry['size']]
            if hashlib.sha256(data).hexdigest()!=entry['sha256']:raise FormatError('Character morph source hash changed')
            source[role]=data
        sources.append(source)
    if len(sources)!=3:raise FormatError('Appearance has no verified three-shape morph selection')
    return parts,sources


def _part_bytes(part, overrides, asset_bytes):
    selected=part.get('selected_asset')
    source=next((a for a in part['candidate_assets'] if a['id']==selected),None)
    if source is None:raise FormatError('Appearance has no verified source part')
    if overrides and selected in overrides:
        return overrides[selected]   # an edited part (character_import's self-check), not a disc read
    data=asset_bytes(selected)
    if hashlib.sha256(data).hexdigest()!=source['sha256']:raise FormatError('Character source part hash changed')
    return data


def morphed_roles(recipe):
    """The parts the game draws through its proportion blend: the body, and the head unless a story model replaced it
    (character_catalog.story_models: TCCPlayerTexCtrl swaps the head after ChrCreate_LoadAndBlendModel 80185324 has
    blended the requested one, so the story head is drawn as stored)."""
    head=recipe['parts'].get('head')
    return ('body',) if head is None or head.get('story_model') else ('body','head')


def morph_inputs(report, recipe, parts, overrides=None):
    """{'body', 'head'} file bytes the proportion blend runs on: the drawn parts, or for a story character the head
    the loader requested (recipe['appearance_parts']), which the game still loads and blends but does not draw."""
    if 'head' in morphed_roles(recipe):return {k:parts[k] for k in ('body','head')}
    from .catalog import resolve
    head=(recipe.get('appearance_parts') or {}).get('head')
    if head is None:raise FormatError('Story character has no requested head for the proportion blend')
    return {'body':parts['body'],'head':_part_bytes(head,with_baseline(overrides),lambda i:resolve(report,i))}


def appearance_source(report, recipe):
    from .catalog import resolve
    if recipe.get('serialized_visual') is not None:   # a save file's character (character_catalog.custom_records)
        data=bytes(recipe['serialized_visual'])
        if hashlib.sha256(data).hexdigest()!=recipe['appearance_sha256']:raise FormatError('Appearance record changed')
        return {'asset_id':None,'offset':None,'serialized_visual':data,'save':recipe['table'],
                'hair_rgb':struct.unpack_from('<3H',data,0x42)}
    matches=[a for a in report['assets'] if a['depth']==0 and a['name'].casefold()==recipe['table'].casefold()]
    if len(matches)!=1:raise FormatError('Appearance table is missing or ambiguous')
    source=matches[0];offset=recipe['index']*80
    data=resolve(report,source['id'])[offset:offset+80]
    if len(data)!=80 or hashlib.sha256(data).hexdigest()!=recipe['appearance_sha256']:
        raise FormatError('Appearance source record hash changed')
    return {'asset_id':source['id'],'offset':offset,'serialized_visual':data,
            'hair_rgb':struct.unpack_from('<3H',data,0x42)}


def rest_nodes(payload, parent_matrix=None, motion=True, root=0):
    """Rest-pose source joints with local/world matrices, kept per instance.

    Body matrices mirror the no-motion-data defaults of Nj_Motion_NodeTransform
    (803861A8) and node_apply (ninja.c): full translate/rotate/scale per node.
    The head/hair/cap use the static transform rules in Nj_TransformObjectTree.
    """
    from . import ninja_reader as nj
    nodes=node_records(payload,root)
    for node in nodes:
        at,flags=node['offset'],node['flags']
        parent=parent_matrix if node['parent'] is None else nodes[node['parent']]['world_matrix']
        parent=parent if parent is not None else nj.identity()
        local=nj.identity()
        if motion or not flags&1:
            local=nj.mul(nj.translation(*struct.unpack_from('>3f',payload,at+8)),local)
        if motion or not flags&2:
            if not motion and flags&0x1000:
                # Static draw replaces world rotation with the previously saved
                # parent 3x3. This case needs the actual parent, not a local SRT.
                raise FormatError('Saved-rotation attachment needs a native matrix evaluation')
            if flags&0x400:
                if at+0x38>len(payload):raise FormatError('Truncated character quaternion')
                rotation=nj.quaternion(*struct.unpack_from('>3f',payload,at+0x14),nj.f32(payload,at+0x34))
            else:rotation=nj.rotation_xyz(*struct.unpack_from('>3i',payload,at+0x14),flags&0x20)
            local=nj.mul(rotation,local)
        if motion or not flags&4:
            x,y,z=struct.unpack_from('>3f',payload,at+0x20)
            local=nj.mul([[x,0,0,0],[0,y,0,0],[0,0,z,0],[0,0,0,1]],local)
        node['local_matrix']=local
        node['world_matrix']=nj.mul(local,parent)
    return nodes


def skin_records(payload, nodes):
    """Retain native local vertices, source joint, pool index and raw weights.

    From Nj_EnvMapVertices/Nj_EnvMapXformWeighted: signed weight/256, and
    start/add flags, including the per-chunk first-index offset. This data is
    retained alongside the preview; preview flattening is never an import map.
    """
    from . import ninja_reader as nj
    records=[]
    for node in nodes:
        model=node['model_offset']
        if not model:continue
        at=nj.u32(payload,model)
        if not at:continue
        for _ in range(4096):
            head=nj.u32(payload,at);kind=head&255
            if kind==255:break
            if at+8>len(payload):raise FormatError('Truncated character skin stream')
            count,first=struct.unpack_from('>2H',payload,at+4)
            stride={0x29:24,0x2A:28,0x2C:28,0x23:16}.get(kind)
            if stride is None:raise FormatError('Unsupported character skin vertex chunk')
            if at+8+count*stride>len(payload):raise FormatError('Truncated character skin vertices')
            for i in range(count):
                vertex=at+8+i*stride
                weighted=kind==0x2C
                weight=nj.s16(payload,vertex+24) if weighted else 256
                index=first+nj.u16(payload,vertex+26) if weighted else first+i
                records.append({'node':node['index'],'vertex_offset':vertex,'pool_index':index,
                                'chunk_type':kind,'chunk_flags':(head>>8)&255,'first_index':first,
                                'weight_raw':weight,'weight':weight/256,
                                'accumulate':bool((head>>8)&0x7F) if weighted else False,
                                'position':struct.unpack_from('>3f',payload,vertex),
                                'normal':struct.unpack_from('>3f',payload,vertex+12) if kind!=0x23 else None})
            advance=8+((head>>16)-1)*4
            if advance<=0:raise FormatError('Invalid character skin chunk length')
            at+=advance
        else:raise FormatError('Character skin chunk budget exceeded')
    return records


def assemble(report, recipe, bridge=None, overrides=None):
    """Build separate, morphed rest-pose parts with explicit source ownership.

    The audited recipe is a prerequisite. This backend does not infer NPC
    identities from filenames or claim a complete quest/spawn catalog.
    """
    from .character_morph import deform
    parts,sources=source_parts(report,recipe,overrides)
    changed=deform(morph_inputs(report,recipe,parts,overrides),sources,recipe['proportions'],bridge)
    changed={k:v for k,v in changed.items() if k in morphed_roles(recipe)}   # a story head is drawn unmorphed
    return _assembly(report,recipe,parts,changed)


SHAPES=7   # native proportion shapes per class (character_morph.SECTOR_TRIPLES ids 0-6; 7 -> 4, 8 -> 0)


_MEMBERS={}


def _member_id(report, bank_id, ordinal=None, offset=None):
    """Asset id of an AFS member of bank_id, by ordinal or byte offset (the catalog's slice locator), or None."""
    key=(id(report),bank_id)
    if key not in _MEMBERS:
        by_ordinal,by_offset={},{}
        for a in report['assets']:
            if a.get('parent')==bank_id and a['locator'] and a['locator'][-1].get('op')=='slice':
                last=a['locator'][-1]
                if last.get('ordinal') is not None:by_ordinal[last['ordinal']]=a['id']
                by_offset[last['offset']]=a['id']
        _MEMBERS.clear();_MEMBERS[key]=(by_ordinal,by_offset)
    by_ordinal,by_offset=_MEMBERS[key]
    return by_ordinal.get(ordinal) if ordinal is not None else by_offset.get(offset)


def _shape_bank(report, recipe):
    morph=recipe.get('morph_sources') or {}
    matches=[a for a in report['assets'] if a['depth']==0 and a['name'].casefold().rsplit('/',1)[-1]==morph.get('bank','plZsmpnj.afs').casefold()]
    if len(matches)!=1:raise FormatError('Morph shape bank is missing or ambiguous')
    return matches[0]


def project_overrides(report, project, recipe):
    """{asset id: bytes} of this character's files the project has edited: its parts, its class's proportion shape
    members (plZsmpnj.afs) and its textures, so the preview shows what a built pack gives the game. Read only. A loose
    texture (an AFS member, pl?tex.afs) comes back as a one-entry GVM bank (textures.single_bank); a texture inside a
    bank (the story characters' CardPlayerTex.afs lists) as its whole edited bank, under the bank's id."""
    if project is None or not project.edits:
        return {}
    ids=[part.get('selected_asset') for part in recipe['parts'].values()]
    ids+=[part.get('selected_asset') for part in (recipe.get('appearance_parts') or {}).values()]   # the blended head
    morph=recipe.get('morph_sources') or {}
    if morph.get('body_ordinals'):
        bank=_shape_bank(report,recipe)['id']
        ids+=[_member_id(report,bank,ordinal=o) for o in morph['body_ordinals']+morph.get('head_ordinals',[])]
    for entries in recipe.get('textures',{}).values():
        for entry in entries:
            if entry:ids+=[_member_id(report,entry['bank_asset'],offset=entry['offset']),entry['bank_asset']]
    from .motion_catalog import is_library
    ids+=[a['id'] for a in report['assets'][:report['assets_count']] if is_library(a)]   # the player motions (exports carry them)
    return {i:project.object(project.edits[str(i)]) for i in ids if i is not None and str(i) in project.edits}


def npc_project_overrides(report, project, npc):
    """{asset id: bytes} of a field NPC's files the project has edited: its model and its texture bank."""
    if project is None or not project.edits:
        return {}
    ids=[npc.get('model_asset'),npc.get('texture_asset')]
    from .motion_catalog import is_town
    ids+=[a['id'] for a in report['assets'][:report['assets_count']] if is_town(a)]   # the town NPC motions
    return {i:project.object(project.edits[str(i)]) for i in ids if i is not None and str(i) in project.edits}


def shape_sources(report, recipe, overrides=None):
    """[(body bytes, head bytes)] for the character's class shapes 0-6, from plZsmpnj.afs at the ordinals the game
    computes (character_catalog.resolve_records: morph_start + shape * stride + head / + (shape + 1) * stride - 1)."""
    from . import afs
    from .catalog import resolve
    overrides=with_baseline(overrides)
    morph=recipe.get('morph_sources') or {}
    bodies,heads=morph.get('body_ordinals'),morph.get('head_ordinals')
    if not bodies or not heads or len(bodies)!=SHAPES or len(heads)!=SHAPES:raise FormatError('Appearance has no native shape ordinals')
    bank_id=_shape_bank(report,recipe)['id']
    bank=resolve(report,bank_id);entries=afs.layout(bank).entries
    def entry(ordinal):
        if not 0<=ordinal<len(entries):raise FormatError('Morph ordinal outside native bank')
        member=_member_id(report,bank_id,ordinal=ordinal) if overrides else None
        if member is not None and member in overrides:return overrides[member]
        offset,size=entries[ordinal];return bank[offset:offset+size]
    return [(entry(b),entry(h)) for b,h in zip(bodies,heads)]


def assemble_shape(report, recipe, shape, overrides=None, sources=None):
    """The character with body and head taken unmorphed from native shape `shape` (0-6) of its class: the geometry
    the game's proportion blend (80187B8C) weighs; shape 0 holds the base parts' positions. Hair and cap attach as usual."""
    from .character_morph import model_payload
    parts,_=source_parts(report,recipe,overrides)
    body,head=(sources or shape_sources(report,recipe,overrides))[shape]
    changed={'body':model_payload(body),'head':model_payload(head)}
    return _assembly(report,recipe,parts,{k:v for k,v in changed.items() if k in morphed_roles(recipe)})


def _assembly(report, recipe, parts, changed):
    from .character_morph import model_payload
    identity={k:recipe[k] for k in ('disc','table','index','name')}
    assembly={'identity':identity,'appearance_source':appearance_source(report,recipe),
              'parts':{},'morph_sources':recipe['morph_sources']}
    body_nodes=rest_nodes(changed['body'])
    for role in ('body','head','hair','cap'):
        if role not in parts:continue
        payload=changed[role] if role in changed else model_payload(parts[role])
        anchor=None if role=='body' else 58 if role=='head' else 59
        nodes=body_nodes if role=='body' else rest_nodes(payload,body_nodes[anchor]['world_matrix'],motion=False)
        texture_role='accessory' if role in ('hair','cap') else role
        assembly['parts'][role]={
            'instance_id':f"{recipe['disc']}:{recipe['table']}:{recipe['index']}:{role}",
            'source_asset':recipe['parts'][role]['selected_asset'],
            'source_sha256':hashlib.sha256(parts[role]).hexdigest(),
            'payload':payload,'nodes':nodes,'skin_records':skin_records(payload,nodes),
            'attachment_body_node':anchor,'textures':recipe['textures'].get(texture_role,[]),
            'morphed':role in morphed_roles(recipe),'story_model':recipe['parts'][role].get('story_model')}
    return assembly


def preview(assembly, report, load_textures=True, overrides=None):
    """Combined viewport geometry, retaining a distinct material namespace per part. overrides: edited
    textures (project_overrides: a loose texture or its whole edited bank) replace the stock ones."""
    from . import ninja_reader as nj
    from .catalog import resolve
    from .model_export import Groups,preview_mesh
    from .textures import image
    overrides=with_baseline(overrides)
    images,materials,banks={}, [], {}
    combined=Groups()
    for role,part in assembly['parts'].items():
        state=nj.ChunkState()
        slots={}
        # ChrModel_DrawEnvMapTinted (801865A0, render/misc.c) uses the
        # appearance's signed RGB halfwords times the native binary32 1/255.
        rgb=assembly['appearance_source']['hair_rgb'] if role=='hair' else (255,255,255)
        if any(not 0<=value<=255 for value in rgb):raise FormatError('Unsupported character material colour range')
        k=struct.unpack('>f',bytes.fromhex('3B808081'))[0]
        factor=[struct.unpack('>f',struct.pack('>f',value*k))[0] for value in rgb]+[1.0]
        def add(slot,corners):
            if slot not in slots:
                key=len(materials);slots[slot]=key
                resource=part['textures'][slot] if slot is not None and 0<=slot<len(part['textures']) else None
                materials.append({'id':key,'part':role,'native_slot':slot,'resource':resource,
                                  'color_multiplier':factor})
            # The material number, carrying the slot's wrap and how the game draws it (blend: Kireek's glowing eyes are
            # an additive head texture) for the viewport.
            key=nj.Tex(slots[slot],getattr(slot,'wrap',(1,1)))
            render=getattr(slot,'render',None)
            combined.add(nj.stamped(key,render) if render is not None else key,corners)
        payload=part['payload']
        # The body uses motion traversal. Attached static parts honor BREAK's
        # pruning of geometry but retain all joints in the assembly metadata.
        visible=[]
        for node in part['nodes']:
            parent=node['parent']
            drawn=parent is None or (visible[parent] and not part['nodes'][parent]['flags']&0x10)
            visible.append(drawn)
            if role=='body':drawn=True
            if drawn and not node['flags']&8 and node['model_offset']:
                nj.read_chunk_model(payload,node['model_offset'],node['world_matrix'],state,add)
    if load_textures:
        for material in materials:
            entry=material['resource']
            if entry is None:continue
            asset=entry['bank_asset']
            member=_member_id(report,asset,offset=entry['offset']) if overrides else None
            index=0
            if member is not None and member in overrides:
                bank=overrides[member]   # the project's edited loose texture (stored as a one-entry bank)
            elif overrides and asset in overrides:
                bank,index=overrides[asset],entry['ordinal']   # an edited texture bank: the entry's ordinal in it
            else:
                if asset not in banks:banks[asset]=resolve(report,asset)
                raw=banks[asset][entry['offset']:entry['offset']+entry['size']]
                if hashlib.sha256(raw).hexdigest()!=entry['sha256']:raise FormatError('Character texture source hash changed')
                # A temporary single-entry bank feeds the existing GVM decoder. The
                # original GVR payload and archive/member ownership remain intact.
                bank=b'GVMH'+struct.pack('<I',6)+struct.pack('>3H',0,1,0)+raw
            decoded=image(bank,index)
            factor=material['color_multiplier']
            if factor[:3]!=[1.0,1.0,1.0]:
                # Preview modulation only; keep the original texture resource
                # and separate material factor for subsequent glTF authoring.
                from PIL import Image
                channels=list(decoded.split())
                for i in range(3):channels[i]=channels[i].point([int(v*factor[i]) for v in range(256)])
                decoded=Image.merge('RGBA',channels)
            images[material['id']]=decoded
    mesh=preview_mesh(combined,images)
    mesh['materials']=materials
    mesh['name']=assembly['identity']['name']
    # The game draws characters with culling off: Frame_End (800FC81C) turns it off every frame and the draws that
    # turn it on (battle-stage map sections, TScene_Render 8011DF64) turn it off again. The strip drawers ignore a
    # strip's winding sign, and the story models (bm_cardplayer_*_parts.bml) mix windings: culled, half their
    # triangles would vanish (holes in Sil'fer's head).
    mesh['cull']=False
    return mesh
