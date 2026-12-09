"""Prop replacement: Blender GLB -> a stage/object GX model (.gj file or BML model member) + its grown GVM.

Native contracts (ported code):
- BML props: 8001C990 TBinModel_LoadByName registers each model member's chunks (Bml_RegisterModel 8001C558
  through Nj_ParseChunk 8038CA84: GJTL -> NJTL, GJCM -> NJCM, each followed by POF0) and uploads the entry's
  embedded GVM member into that model's texture list with Gvr_UploadToGX 8038C7E0, which sets the list count
  from the GVM. So the GJTL list and the GVM grow together. The original 0x37000 stored / 0x80000 decoded workspaces now grow in Caelum;
  bml_archive retains the shared 64 MiB authoring budget.
- GJTL payload: {entries, count} then 12-byte entries {name, 0, 0} then names; GJCM: the root object node at
  payload offset 0 (walk_object, ninja_model.c), GX models (gx_replacement). POF0 per chunk (chunk_writer).
- The stock node tree is kept node for node (flags, transforms, hierarchy), so motions that address nodes by
  order still match; every stock model is detached and the compiled model is drawn by the root node. Geometry
  is authored in the prop's exported space (root transform applied) and baked into root-local space.
- Skinned GLBs (rig=True: an animated prop modelled on its exported skeleton, prop_rig) keep the parts moving: each
  triangle goes to the node of the bone most of its corners are weighted to (bones "model_NNN" = native node NNN of
  the walk order, character_gltf), is baked into that node's rest space (character_assembly.rest_nodes with
  motion=True: the motion traversal the game draws these props with, Nj_DrawMotionTree / Nj_Motion_NodeTransform) and
  compiled as that node's own GX model, so the prop's motion moves it as it moved the stock part. GX models carry no
  per-vertex weights: a triangle follows one node.
"""
import copy,hashlib,struct

from .formats import FormatError, LIMIT
from . import ninja_reader as ninja,replacement_asset as replacement,scene_replacement as sr,chunk_writer as cw

DECODED_LIMIT=LIMIT  # Authoring budget; runtime buffers grow in the PC asset arena.
STORED_LIMIT=LIMIT


def sha(data):return hashlib.sha256(data).hexdigest()


def parse(data):
    chunks,tail=cw.chunks(data)
    tags=[c[0] for c in chunks]
    if tags not in ([b'GJTL',b'POF0',b'GJCM',b'POF0'],):raise FormatError('Prop replacement supports GX model files laid out GJTL, POF0, GJCM, POF0')
    if any(tail):raise FormatError('Unexpected data after the model chunks')
    (_,tl,tn),_,(_,gl,gn),_=chunks
    return data[tl:tl+tn],data[gl:gl+gn],len(tail)


def texture_names(gjtl):
    entries,count=struct.unpack_from('>II',gjtl,0)
    if not 0<=count<=sr.MAX_TEXTURES or entries+count*12>len(gjtl):raise FormatError('Invalid GJTL texture list')
    names=[]
    for i in range(count):
        at=struct.unpack_from('>I',gjtl,entries+i*12)[0]
        end=gjtl.find(b'\0',at)
        if not 0<=at<len(gjtl) or end<0:raise FormatError('Invalid GJTL texture name')
        names.append(gjtl[at:end])
    return names


def build_gjtl(names):
    head=8;entries=bytearray();blob=bytearray();pointers=[]
    base=head+12*len(names)
    for i,name in enumerate(names):
        pointers.append(head+12*i);entries+=struct.pack('>III',base+len(blob),0,0);blob+=bytes(name)[:31]+b'\0'
    payload=struct.pack('>II',head,len(names))+bytes(entries)+bytes(blob)
    payload+=b'\0'*((-len(payload))%4)
    return payload,[0]+pointers


def nodes_of(gjcm):
    """Stock node records in walk order: [(offset, size, child, sibling)]."""
    out=[];stack=[0];seen=set()
    while stack:
        node=stack.pop()
        if node in seen or node+0x34>len(gjcm) or len(out)>4096:raise FormatError('Invalid or cyclic prop node tree')
        seen.add(node);flags=ninja.u32(gjcm,node);size=0x38 if flags&0x400 else 0x34
        child,sibling=ninja.u32(gjcm,node+0x2C),ninja.u32(gjcm,node+0x30)
        out.append((node,size,child if child else None,sibling if sibling else None))
        if sibling:stack.append(sibling)
        if child:stack.append(child)
    return out


BONE_PREFIX='model_'   # character_gltf joint names of a one-part assembly: model_000, model_001, ...


def rig_split(stock,asset):
    """Skinned GLB meshes -> {native node index: [Mesh in that node's rest space]} and a report: triangles per node,
    triangles whose corners follow different bones (each went to the bone most of its corners use)."""
    from .character_assembly import rest_nodes
    rest=rest_nodes(stock,motion=True)
    if len(rest)!=len(nodes_of(stock)):raise FormatError('Prop node tree walk mismatch')
    by_node={};mixed=0;unknown=set()
    for mesh in asset.meshes:
        if not mesh.bones:raise FormatError('Mix of skinned and unskinned meshes: skin every mesh to the exported skeleton (or none)')
        nodes_of_vertex=[]
        for name in mesh.bones:
            k=int(name[len(BONE_PREFIX):]) if name.startswith(BONE_PREFIX) and name[len(BONE_PREFIX):].isdigit() else None
            if k is None or not 0<=k<len(rest):unknown.add(name)
            nodes_of_vertex.append(k)
        if unknown:break
        per={}
        for t in range(0,len(mesh.indices),3):
            corner=[nodes_of_vertex[i] for i in mesh.indices[t:t+3]]
            k=max(set(corner),key=lambda x:(corner.count(x),-corner.index(x)))
            if len(set(corner))>1:mixed+=1
            per.setdefault(k,[]).extend(mesh.indices[t:t+3])
        for k,indices in per.items():
            local=sr.section_inverse(rest[k]['world_matrix'])
            by_node.setdefault(k,[]).append(replacement.Mesh(mesh.node,mesh.name,tuple(tuple(r) for r in ninja.mul(mesh.matrix,local)),
                                                              mesh.material,mesh.vertices,tuple(indices)))
    if unknown:raise FormatError('The skin uses bones that are not the prop\'s skeleton ('+', '.join(sorted(unknown)[:6])+
                                 '): model on the skeleton of Export glTF… (bones model_000, model_001, …)')
    return by_node,{'mixed_triangles':mixed,'nodes_drawn':len(by_node)}


def drawn_faces(gjcm,rig=False):
    """Texture number per triangle as the game draws the model: the static walk (Nj_TransformObjectTree, BREAK prunes
    children) or, for rig, the motion traversal at rest (every node, HIDE skips only its own model)."""
    faces=[]
    if not rig:
        ninja.read_object(gjcm,0,ninja.identity(),lambda t,c:faces.append(t),'gx');return faces
    from .character_assembly import rest_nodes
    state=ninja.GXState()
    for node in rest_nodes(gjcm,motion=True):
        if node['model_offset'] and not node['flags']&8:
            ninja.read_gx_model(gjcm,node['model_offset'],node['world_matrix'],state,lambda t,c:faces.append(t))
    return faces


def build_gjcm(stock,asset,materials,rig=False,indexed=False):
    nodes=nodes_of(stock);index={off:i for i,(off,_,_,_) in enumerate(nodes)}
    body=bytearray();placed=[];pointers=set()
    for off,size,_,_ in nodes:
        placed.append(len(body));body+=stock[off:off+size];body+=b'\0'*((-len(body))%4)
    for i,(off,size,child,sibling) in enumerate(nodes):
        at=placed[i];struct.pack_into('>I',body,at+4,0)
        struct.pack_into('>I',body,at+0x2C,placed[index[child]] if child is not None else 0)
        struct.pack_into('>I',body,at+0x30,placed[index[sibling]] if sibling is not None else 0)
        if child is not None:pointers.add(at+0x2C)
        if sibling is not None:pointers.add(at+0x30)
    if rig:
        by_node,info=rig_split(stock,asset)
        out=bytes(body);total=0;meshes=0;last=None
        for k in sorted(by_node):
            part=replacement.Asset(tuple(by_node[k]),asset.materials,asset.textures,asset.samplers,asset.images,asset.document,asset.source)
            compiled=replacement.compile_gx(part,materials,out)
            out=bytearray(compiled.data);struct.pack_into('>I',out,placed[k]+4,compiled.offset)
            struct.pack_into('>I',out,placed[k],ninja.u32(out,placed[k])&~8)   # the node draws its model (HIDE off)
            pointers|=set(compiled.pointers)|{placed[k]+4};out=bytes(out)
            total+=compiled.triangles;meshes+=compiled.meshes;last=compiled
        if last is None:raise FormatError('Replacement GLB has no triangles')
        from dataclasses import replace as _replace
        return out,sorted(pointers),_replace(last,data=out,triangles=total,meshes=meshes,offset=None),info
    # Root node draws the model: bake geometry from exported (root-applied) space into root-local space.
    flags=ninja.u32(body,0)
    # The root's own rest transform (walk_object order), probed on a detached copy that draws a dummy model.
    probe=bytearray(body[:nodes[0][1]]);struct.pack_into('>I',probe,0,flags&~0x18);struct.pack_into('>I',probe,4,1)
    struct.pack_into('>II',probe,0x2C,0,0);seen=[]
    ninja.walk_object(bytes(probe),0,ninja.identity(),lambda model,m:seen.append(m));rest=seen[0]
    local=sr.section_inverse(rest)
    meshes=tuple(replacement.Mesh(m.node,m.name,tuple(tuple(r) for r in ninja.mul(m.matrix,local)),m.material,m.vertices,m.indices) for m in asset.meshes)
    compiled=replacement.compile_gx(replacement.Asset(meshes,asset.materials,asset.textures,asset.samplers,asset.images,asset.document,asset.source),materials,bytes(body),indexed=indexed)
    out=bytearray(compiled.data);struct.pack_into('>I',out,4,compiled.offset);struct.pack_into('>I',out,0,flags&~8)
    pointers|=set(compiled.pointers)|{4}
    return bytes(out),sorted(pointers),compiled,None


def chunk(tag,payload):return tag+struct.pack('<I',len(payload))+payload


def model_chunks(data):
    """(GJTL chunk bytes incl. its POF0, or b'') and the GJCM payload of a GX model laid out GJTL, POF0, GJCM, POF0
    or GJCM, POF0 (a model without a texture list of its own draws with the texture list its caller binds)."""
    chunks,tail=cw.chunks(data)
    tags=[c[0] for c in chunks]
    if any(tail):raise FormatError('Unexpected data after the model chunks')
    if tags==[b'GJTL',b'POF0',b'GJCM',b'POF0']:
        (_,gl,gn)=chunks[2];return data[:chunks[2][1]-8],data[gl:gl+gn]
    if tags==[b'GJCM',b'POF0']:
        (_,gl,gn)=chunks[0];return b'',data[gl:gl+gn]
    raise FormatError('Prop replacement supports GX model files laid out GJTL, POF0, GJCM, POF0 or GJCM, POF0')


GX_NAMES=('.gj','_gj.bin')   # a GX model file, or a PRS-packed one unpacked (ItemModel.afs members, yasi_yasi_gj.prs)


def bml_member(target):
    """A model member of a BML: a root BML's, or (Episode I&II) one inside an area GSL."""
    steps=target['locator']
    return (len(steps)>=2 and steps[0]['op']=='file' and steps[-1]['op']=='bml' and steps[-1].get('part')=='model'
            and all(s['op']=='slice' and s.get('container')=='gsl' for s in steps[1:-1]))


def packed_member(target):
    """A PRS-packed GX model: a root .prs file or a PRS member of a root AFS (ItemModel.afs)."""
    return [s['op'] for s in target['locator']] in (['file','prs'],['file','slice','prs'])


def packed_bank(report,target):
    """The texture file of a PRS-packed GX model: bound by position (model_export.candidate_banks), or its sibling
    file <stem>_tex (yasi_yasi_gj.prs, yasi_yasi_tex.prs); None when none is known."""
    from . import model_export as models
    banks,positional=models.candidate_banks(report['assets'],target)
    if banks and positional:return banks[0]
    name=target['name'].lower()
    if not name.endswith('_gj.bin'):return None
    sibling=name[:-len('_gj.bin')]+'_tex.bin'
    return next((a for a in report['assets'] if a['kind']=='GVM texture bank' and a['name'].lower()==sibling
                 and a['parent'] is not None and report['assets'][a['parent']]['locator'][0].get('op')=='file'
                 and [s['op'] for s in a['locator']]==['file','prs']),None)


def plan_named(report,model_id,data,reader,banks,rig=False):
    """A GX model whose texture list names textures of a GVM it does not own (model_export.candidate_banks, bound by
    name): the list is kept, each GLB image is matched to the named texture with the same picture, and the model's
    geometry and materials are rebuilt. New images are refused: the bank belongs to another model of the archive."""
    from .model_export import gvm_names
    from .textures import image as bank_image
    def current(asset_id):
        return reader.object(reader.edits[str(asset_id)]) if str(asset_id) in reader.edits else reader.read(asset_id,False)
    stock_file=current(model_id)
    head,gjcm=model_chunks(stock_file)
    names=texture_names(parse(stock_file)[0]) if head else []
    used=[t for t in drawn_faces(gjcm,rig) if t is not None]
    bank=next((b for b in banks if sr.gvm_layout(current(b['id']))[1]>max(used,default=-1)),banks[0])
    gvm=current(bank['id'])
    if not names:   # no (or an empty) texture list: it draws with the archive's bank by number, as a shared list
        owners=[a['name'] for a in report['assets'] if a['parent']==bank['parent'] and a['kind']=='Ninja model' and a['id']!=model_id]
        return plan_shared(report,model_id,data,reader,bank['id'],users=owners,rig=rig)
    in_bank={}
    for i,n in enumerate(gvm_names(gvm)):
        if n:in_bank.setdefault(n.lower().encode('latin-1'),i)
    stock_images={}
    for slot,name in enumerate(names):
        index=in_bank.get(name.lower())
        if index is None:continue
        try:
            picture=bank_image(gvm,index).convert('RGBA');stock_images.setdefault((picture.width,picture.height,picture.tobytes()),slot)
        except FormatError:
            pass
    faces=drawn_faces(gjcm,rig)
    asset=replacement.read_glb(data,skinned=rig)
    if not asset.meshes:raise FormatError('Replacement GLB has no mesh')
    materials,textures,notes=sr.convert_materials(asset,len(names),match=lambda im:stock_images.get((im.width,im.height,im.rgba)))
    if textures:raise FormatError(f'This model draws with textures of {bank["name"]}, which another model of its archive owns: '
                                  'give its materials the exported images (new images cannot be added)')
    new_gjcm,cm_pointers,compiled,rig_info=build_gjcm(gjcm,asset,materials,rig)
    out=head+chunk(b'GJCM',new_gjcm)+chunk(b'POF0',cw.pof0_encode(cm_pointers))
    read=drawn_faces(new_gjcm,rig)
    if len(read)!=compiled.triangles or any(t is not None and not 0<=t<len(names) for t in read):raise FormatError('Rebuilt prop does not read back')
    from prs_encode import compress
    if len(out)>DECODED_LIMIT:raise FormatError(f'Replacement model is {len(out):,} bytes; the import limit is {DECODED_LIMIT:,}')
    if len(compress(out))>STORED_LIMIT:raise FormatError(f'Replacement model compresses above the {STORED_LIMIT:,}-byte import limit')
    return {'model':model_id,'bank':bank['id'],'target':report['assets'][model_id]['name'],'bank_name':bank['name'],'file':out,'gvm':gvm,
            'source_sha256':sha(stock_file),'bank_sha256':sha(gvm),'triangles':compiled.triangles,'meshes':compiled.meshes,
            'textures':0,'materials':len(materials),'notes':notes,'nodes':len(nodes_of(gjcm)),'shared':True,
            'stock_triangles':len(faces),'rig':rig_info}


def plan_shared(report,model_id,data,reader,bank_id,users=(),rig=False):
    """Replacement of a prop that draws with a texture list its caller binds, not one of its own: the shared
    obj_lobby_main.GVM of the lobby decorations (r13-0x49B4 from PSO3_LoadObjLobbyMainGvm 801D0BA8, bound with
    Nj_SetTexList 80388E20 by e.g. TObjLobbyMain_Render 801D0F58; the models' texture numbers index it directly) or a
    GVM the prop's loader opens by name (props.json). Images equal to a texture of that bank reuse its number; new
    images are appended to the bank (numbers count.., so every other user keeps its textures). The model's own GJTL,
    when it has one, is kept as it is (the game does not read it for these props)."""
    if type(model_id) is not int or not 0<=model_id<len(report['assets']):raise FormatError('Invalid model asset')
    target=report['assets'][model_id];steps=target['locator']
    if target['kind']!='Ninja model' or not target['name'].lower().endswith(GX_NAMES):raise FormatError('Select a GX prop model (.gj)')
    member=bml_member(target) or packed_member(target)
    if not member and not (target['depth']==0 and len(steps)==1):raise FormatError('Prop replacement supports top-level .gj files and BML model members')
    bank=report['assets'][bank_id]
    if bank['kind']!='GVM texture bank':raise FormatError('The prop\'s texture file is not a GVM')
    def current(asset_id):
        return reader.object(reader.edits[str(asset_id)]) if str(asset_id) in reader.edits else reader.read(asset_id,False)
    stock_file=current(model_id);gvm=current(bank_id)
    head,gjcm=model_chunks(stock_file)
    _,count,_,_,_,_=sr.gvm_layout(gvm)
    faces=drawn_faces(gjcm,rig)
    if any(t is not None and not 0<=t<count for t in faces):
        raise FormatError(f'The stock model uses texture numbers beyond {bank["name"]} ({count} textures): it is not bound to that file')
    asset=replacement.read_glb(data,skinned=rig)
    if not asset.meshes:raise FormatError('Replacement GLB has no mesh')
    from .textures import image as bank_image
    stock_images={}
    for i in range(count):
        try:
            picture=bank_image(gvm,i).convert('RGBA');stock_images.setdefault((picture.width,picture.height,picture.tobytes()),i)
        except FormatError:
            pass
    materials,textures,notes=sr.convert_materials(asset,count,match=lambda im:stock_images.get((im.width,im.height,im.rgba)))
    new_gjcm,cm_pointers,compiled,rig_info=build_gjcm(gjcm,asset,materials,rig)
    out=head+chunk(b'GJCM',new_gjcm)+chunk(b'POF0',cw.pof0_encode(cm_pointers))
    new_gvm=sr.grow_gvm(gvm,textures) if textures else gvm
    new_count=sr.gvm_layout(new_gvm)[1]
    read=drawn_faces(new_gjcm,rig)
    if len(read)!=compiled.triangles or any(t is not None and not 0<=t<new_count for t in read):raise FormatError('Rebuilt prop does not read back')
    if member:
        from prs_encode import compress
        if len(out)>DECODED_LIMIT:raise FormatError(f'Replacement model is {len(out):,} bytes; the import limit is {DECODED_LIMIT:,}')
        if len(compress(out))>STORED_LIMIT:raise FormatError(f'Replacement model compresses above the {STORED_LIMIT:,}-byte import limit')
    if bank['depth']==1 and len(new_gvm)>DECODED_LIMIT:raise FormatError(f'The grown texture member is {len(new_gvm):,} bytes; the import limit is {DECODED_LIMIT:,}')
    if textures and users:notes=list(notes)+[f'{bank["name"]} is shared: {len(textures)} texture(s) are added after its {count}; '
                                              f'its other users ({", ".join(list(users)[:6])}{" …" if len(users)>6 else ""}) keep theirs']
    return {'model':model_id,'bank':bank_id,'target':target['name'],'bank_name':bank['name'],'file':out,'gvm':new_gvm,
            'source_sha256':sha(stock_file),'bank_sha256':sha(gvm),'triangles':compiled.triangles,'meshes':compiled.meshes,
            'textures':len(textures),'materials':len(materials),'notes':notes,'nodes':len(nodes_of(gjcm)),'shared':True,
            'stock_triangles':len(faces),'rig':rig_info}


def plan(report,model_id,data,reader,project=None,bank_id=None,users=(),rig=False):
    """Validated prop replacement for a GX model asset (top-level .gj or BML model member) and its GVM. With
    bank_id (Props tab: a prop drawn with a shared or loader-opened texture list), plan_shared."""
    from . import model_export as models
    if bank_id is not None:return plan_shared(report,model_id,data,reader,bank_id,users,rig)
    if type(model_id) is not int or not 0<=model_id<len(report['assets']):raise FormatError('Invalid model asset')
    target=report['assets'][model_id];steps=target['locator']
    if target['kind']!='Ninja model':raise FormatError('Select a GX prop model (.gj)')
    if bml_member(target):
        bank=next((a for a in report['assets'] if a['parent']==target['parent'] and a['kind']=='GVM texture bank'
                   and a['locator'][-1].get('ordinal')==steps[-1].get('ordinal') and a['locator'][-1].get('part')=='texture'),None)
        ep12=(report.get('identity') or {}).get('game')=='ep12'
        if bank is None and not ep12:raise FormatError('This BML model has no texture member of its own; replacement cannot add textures to it')
        if bank is None:   # Episode I&II: the GVM entry after the model in the same BML, bound by position
            banks,positional=models.candidate_banks(report['assets'],target)
            bank=banks[0] if banks and positional and banks[0]['parent']==target['parent'] else None
            same=[b for b in banks if b['parent']==target['parent']] if not positional else []
            if bank is None and same:   # bound by name (or by number) to another entry's GVM of the archive
                return plan_named(report,model_id,data,reader,same,rig)
        if bank is None:raise FormatError('No texture file is known for this model: its archive holds none and no loader names one')
    elif packed_member(target) and target['name'].lower().endswith(GX_NAMES):
        bank=packed_bank(report,target)
        if bank is None:raise FormatError('No texture file is known for this model (no item uses it); replacement needs one')
    elif target['depth']==0 and len(steps)==1 and steps[0]['op']=='file':
        banks,positional=models.candidate_banks(report['assets'],target)
        bank=banks[0] if banks and positional else None
        if bank is None or len(bank['locator'])!=1:raise FormatError('No position-bound GVM file for this model')
    else:raise FormatError('Prop replacement supports top-level .gj files and BML model members')
    def current(asset_id):
        return reader.object(reader.edits[str(asset_id)]) if str(asset_id) in reader.edits else reader.read(asset_id,False)
    stock_file=current(model_id);gvm=current(bank['id'])
    gjtl,gjcm,_=parse(stock_file);names=texture_names(gjtl)
    _,count,_,_,_,_=sr.gvm_layout(gvm)
    if count!=len(names):raise FormatError('Model texture list and its GVM have different counts')
    asset=replacement.read_glb(data,skinned=rig)
    if not asset.meshes:raise FormatError('Replacement GLB has no mesh')
    materials,textures,notes=sr.convert_materials(asset,count)
    new_gjtl,tl_pointers=build_gjtl(names+[t.name.encode('ascii','replace') for t in textures])
    new_gjcm,cm_pointers,compiled,rig_info=build_gjcm(gjcm,asset,materials,rig)
    out=chunk(b'GJTL',new_gjtl)+chunk(b'POF0',cw.pof0_encode(tl_pointers))+chunk(b'GJCM',new_gjcm)+chunk(b'POF0',cw.pof0_encode(cm_pointers))
    new_gvm=sr.grow_gvm(gvm,textures) if textures else gvm
    verify(out,new_gvm,compiled.triangles,rig)
    if target['depth']>=1:
        from prs_encode import compress
        for label,blob in (('model',out),('texture',new_gvm)):
            if len(blob)>DECODED_LIMIT:raise FormatError(f'Replacement {label} is {len(blob):,} bytes; the import limit is {DECODED_LIMIT:,}')
            if len(compress(blob))>STORED_LIMIT:raise FormatError(f'Replacement {label} compresses above the {STORED_LIMIT:,}-byte import limit')
    return {'model':model_id,'bank':bank['id'],'target':target['name'],'bank_name':bank['name'],'file':out,'gvm':new_gvm,
            'source_sha256':sha(stock_file),'bank_sha256':sha(gvm),'triangles':compiled.triangles,'meshes':compiled.meshes,
            'textures':len(textures),'materials':len(materials),'notes':notes,'nodes':len(nodes_of(gjcm)),'rig':rig_info}


def verify(data,gvm,triangles,rig=False):
    gjtl,gjcm,_=parse(data);names=texture_names(gjtl);count=sr.gvm_layout(gvm)[1]
    if len(names)!=count:raise FormatError('Rebuilt texture list does not match the grown GVM')
    for tag in (0,2):
        cs,_=cw.chunks(data);payload=data[cs[tag][1]:cs[tag][1]+cs[tag][2]];pof=cw.pof0_decode(data[cs[tag+1][1]:cs[tag+1][1]+cs[tag+1][2]])
        if any(o+4>len(payload) or struct.unpack_from('>I',payload,o)[0]>=len(payload) for o in pof):raise FormatError('Rebuilt prop pointer outside its chunk')
    faces=drawn_faces(gjcm,rig)
    if len(faces)!=triangles or any(t is not None and not 0<=t<count for t in faces):raise FormatError('Rebuilt prop does not read back')


def apply(project,prepared):
    from .scene_import import Reader
    reader=Reader(project.report,project)
    def current(asset_id):
        return project.object(project.edits[str(asset_id)]) if str(asset_id) in project.edits else reader.read(asset_id,False)
    if sha(current(prepared['model']))!=prepared['source_sha256'] or sha(current(prepared['bank']))!=prepared['bank_sha256']:
        raise FormatError('Model or texture bank changed while the replacement was reviewed; import again')
    if not project.model_file(project.report['assets'][prepared['model']]):raise FormatError('Unsupported prop target')
    project.baseline(prepared['model']);project.baseline(prepared['bank'])
    edits=dict(project.edits);edits[str(prepared['model'])]=project.store(prepared['file']);edits[str(prepared['bank'])]=project.store(prepared['gvm'])
    for f in prepared.get('motion_files') or ():   # an animated prop's edited motion (prop_rig.plan_motions), same Undo step
        if not project.model_file(project.report['assets'][f['asset']]):raise FormatError('Unsupported prop motion target')
        project.baseline(f['asset']);edits[str(f['asset'])]=project.store(f['data'])
    before=copy.deepcopy(project.state)
    try:project.change(edits)
    except Exception:project.state=before;raise
    return prepared['triangles']
