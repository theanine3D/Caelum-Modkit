"""One scene file each way: Export glTF… writes the whole scene, Import → Scene GLB… brings it all back.

Export (`export`): every drawn section/instance with native vertex identities (UV, colour, position and
normal edits), textures, texture-animation properties, the scene sun/ambient/fog (scene_lighting) and the
collision as a "Caelum collision" group (collision_replacement layout: one material per face-flag value).

Import (`plan` / `apply`), one history step. Per stock instance (by its Scene identifier):
- same shape (identities and topology intact): UV/colour/position/normal edits are written into the
  original storage (scene_surface.Exchange), so animated/effect entries keep their native behaviour;
- moved, reshaped, re-materialled or deleted: the stock entry is hidden and the GLB geometry is compiled
  as new models (scene_replacement), reusing stock textures whose pixels are unchanged;
- new mesh objects, including copies with duplicate identifiers: compiled the same way.
Names and exported identifiers are optional hints, never import requirements.
Files without matching provenance replace the scene's geometry as a whole.
Texture pixel edits of stock textures, lighting/fog and collision changes are applied when present.
"""
import copy,hashlib,json,math,struct
from collections import defaultdict
from functools import lru_cache

from .formats import FormatError
from . import scene_import as imp,scene_parts,scene_replacement as sr,replacement_asset as replacement
from . import scene_lighting,collision_replacement as cr,ninja_reader as ninja,model_export as models,textures

COLLISION_ROOT='Caelum collision'


def sha(data):return hashlib.sha256(data).hexdigest()


# ---- export ----

def _chunks(glb):
    n=struct.unpack_from('<I',glb,12)[0];doc=json.loads(glb[20:20+n]);rest=glb[20+n:]
    blob=b''
    if len(rest)>=8 and rest[4:8]==b'BIN\0':blob=rest[8:8+struct.unpack_from('<I',rest,0)[0]]
    return doc,bytearray(blob)


def _pack(doc,blob):
    blob=bytes(blob)+b'\0'*((-len(blob))%4);doc['buffers']=[{'byteLength':len(blob)}]
    text=json.dumps(doc,separators=(',',':')).encode('utf-8');text+=b' '*((-len(text))%4)
    body=struct.pack('<I4s',len(text),b'JSON')+text+struct.pack('<I4s',len(blob),b'BIN\0')+blob
    return struct.pack('<4sII',b'glTF',2,12+len(body))+body


def merge_collision(glb,collision_glb,extras):
    """The scene GLB with the collision GLB's meshes added under one root node."""
    doc,blob=_chunks(glb);extra,extra_blob=_chunks(collision_glb)
    blob+=b'\0'*((-len(blob))%4);offset=len(blob);blob+=extra_blob
    views,accessors,materials,meshes=(len(doc.get(k,[])) for k in ('bufferViews','accessors','materials','meshes'))
    for v in extra['bufferViews']:v=dict(v);v['byteOffset']=v.get('byteOffset',0)+offset;doc.setdefault('bufferViews',[]).append(v)
    for a in extra['accessors']:a=dict(a);a['bufferView']+=views;doc.setdefault('accessors',[]).append(a)
    doc.setdefault('materials',[]).extend(extra['materials'])
    for mesh in extra['meshes']:
        mesh=copy.deepcopy(mesh)
        for p in mesh['primitives']:
            p['indices']+=accessors;p['material']+=materials;p['attributes']={k:v+accessors for k,v in p['attributes'].items()}
        doc.setdefault('meshes',[]).append(mesh)
    first=len(doc['nodes'])
    for node in extra['nodes']:
        node=dict(node)
        if 'mesh' in node:node['mesh']+=meshes
        doc['nodes'].append(node)
    root={'name':COLLISION_ROOT,'children':list(range(first,len(doc['nodes']))),'extras':extras}
    doc['nodes'].append(root);doc['scenes'][doc.get('scene',0)]['nodes'].append(len(doc['nodes'])-1)
    return _pack(doc,blob)


from . import units
METRES=units.EXPORT_METRES   # the file: 10 game units per metre (units.py); the import code works at 20 (units.INTERNAL)


def in_metres(glb,per=None):
    """The scene GLB with its scene root scaled to metres (per game units each; default units.GAME_UNITS_PER_METRE),
    matching collision, fog, placements and new objects; imports normalize any file to 20 per metre (units.py)."""
    doc,blob=_chunks(glb);m=METRES if per is None else 1/per
    for i in doc['scenes'][doc.get('scene',0)]['nodes']:
        node=doc['nodes'][i];extras=node.get('extras') if isinstance(node.get('extras'),dict) else {}
        if 'caelum_scene' in extras:
            if isinstance(extras['caelum_scene'],dict):extras['caelum_scene'][units.KEY]=round(1/m,6)   # the file's scale
            if 'matrix' in node:node['matrix']=[v*m if k<12 else (v*m if k<15 else v) for k,v in enumerate(node['matrix'])]
            else:node['scale']=[x*m for x in node.get('scale',[1,1,1])];node['translation']=[x*m for x in node.get('translation',[0,0,0])]
    return _pack(doc,blob)


def export(report,asset,project=None):
    """(GLB bytes, info): the whole scene for Blender in metres, collision included."""
    scene=scene_parts.load_scene(report,asset,project)
    glb,info=scene.export(surface=True,positions=True,normals=True);glb=in_metres(glb)
    if scene.collision_source is not None:
        layer=scene.collision()
        glb=merge_collision(glb,cr.export(layer),{'caelum_collision_layer':1,'source':layer.source,'sha256':layer.sha256,
                            'note':'Collision: edit freely; a face\'s flags come from its material name (0x…). Hide this group while editing the scene.'})
        info['collision_faces']=sum(len(m['faces']) for m in layer.meshes)
    return glb,info


# ---- import ----

def _walk(doc):
    """{node index: world matrix}, the collision subtree, light nodes, the provenance record and how many "Caelum
    placements" groups were left out. Placement arrows (Export: Placements GLB…, often imported into the scene's
    Blender file) are never scene geometry: only Import Placements GLB… in the Quests tab reads them."""
    nodes=doc.get('nodes',[]);scene=doc['scenes'][doc.get('scene',0)]
    world={};collision=set();manifest=None;placements=0;stack=[(i,ninja.identity(),False) for i in scene.get('nodes',[])]
    while stack:
        i,parent,in_collision=stack.pop()
        if type(i) is not int or not 0<=i<len(nodes) or i in world:raise FormatError('Cyclic or invalid glTF node tree')
        node=nodes[i];extras=node.get('extras') if isinstance(node.get('extras'),dict) else {}
        if isinstance(extras.get('caelum_placements'),dict):placements+=1;continue
        world[i]=ninja.mul(imp.matrix(node),parent)
        here=in_collision or 'caelum_collision_layer' in extras
        if here:collision.add(i)
        if 'caelum_scene' in extras:manifest=extras['caelum_scene']
        for c in node.get('children',[]):stack.append((c,world[i],here))
    return world,collision,manifest,placements


FACE_TOLERANCE=0.02   # game units: the metre round trip through float32 moves a coordinate by about 1e-4
SLIVER_AREA=0.05      # game units squared: stock faces this thin can come back exactly flat (dropped on import)


def _area(f):
    a,b,c=f[:3];u=[b[i]-a[i] for i in range(3)];v=[c[i]-a[i] for i in range(3)]
    return math.hypot(u[1]*v[2]-u[2]*v[1],u[2]*v[0]-u[0]*v[2],u[0]*v[1]-u[1]*v[0])/2


def _same_faces(faces,stock_faces):
    """True when the GLB's collision faces are the stock faces: same flags, every corner within FACE_TOLERANCE.
    Faces are matched by their corners rounded to 0.1 first; the few a value right at a rounding boundary (e.g.
    -685.75 coming back as -685.7499) splits are then paired by distance. Stock slivers (area <= SLIVER_AREA; e.g.
    map_jungle07's 0.002-unit faces near +-10,000, which the float32 metre round trip makes exactly flat, so the
    import drops them as zero-area) may be missing from the GLB; every other stock face must be there.
    Winding counts: a face only matches with its corners in the same cyclic order, because the game stands players
    on the upper side of a floor only (user Beach Lobby 2026-11-17: normals fixed in Blender were judged "the same"
    as the upside-down collision in the project when corners were compared as sets, so the fix never arrived)."""
    if len(faces)>len(stock_faces):return False
    def rotations(corners):return (corners,corners[1:]+corners[:1],corners[2:]+corners[:2])
    def key(f):   # the rounded corners from the smallest one on, in the face's own cyclic order
        return (min(rotations(tuple(tuple(round(x,1) for x in p) for p in f[:3]))),f[3])
    def near(f,g):   # some rotation of g (same winding) lies within the tolerance of f's corners
        return any(all(abs(x-y)<=FACE_TOLERANCE for p,q in zip(f[:3],order) for x,y in zip(p,q)) for order in rotations(tuple(g[:3])))
    pending=defaultdict(list)
    for f in stock_faces:pending[key(f)].append(f)
    left=[]
    for f in faces:
        k=key(f)
        if pending.get(k):pending[k].pop()
        else:left.append(f)
    rest=[f for fs in pending.values() for f in fs]
    if len(left)>4096:return False
    for f in left:
        match=next((i for i,g in enumerate(rest) if g[3]==f[3] and near(f,g)),None)
        if match is None:return False
        rest.pop(match)
    return all(_area(g)<=SLIVER_AREA for g in rest)


def plan(report,asset_id,data,reader):
    """Everything the scene GLB changes, validated; mutates nothing."""
    asset=report['assets'][asset_id]
    if asset['kind']!='Scene render/set REL' or asset['depth']!=0:raise FormatError('Select a scene render REL')
    data=units.normalize_metres(data)   # any age of file -> the 20-per-metre scale this code computes in
    doc,accessor,picture=imp.parse(data,replacement=True);accessor=lru_cache(None)(accessor)
    world,collision_nodes,manifest,placements=_walk(doc)
    if placements and not any('mesh' in doc['nodes'][i] for i in world):
        raise FormatError('This is a placements GLB (Export: Placements GLB…): import it with Import Placements GLB… '
                          'on its placement set in the Quests tab')
    source=reader.read(asset_id)
    scene=scene_parts.load_scene(report,asset,_ProjectView(reader))
    expected=[{'name':n,'sha256':sha(raw)} for n,raw in scene.banks]
    # Matching provenance only enables preservation of native animated/effect
    # entries and in-place surface edits. Any other GLB is a full replacement.
    # Neither object names nor section/id properties restrict what can be imported.
    matching = (isinstance(manifest,dict) and manifest.get('source')==asset['name']
                and manifest.get('sha256')==sha(source)
                and (manifest.get('texture_sources') is None or manifest['texture_sources']==expected))
    manifests=[doc['nodes'][i].get('extras',{}).get('caelum_scene') for i in world
               if isinstance(doc['nodes'][i].get('extras'),dict) and isinstance(doc['nodes'][i]['extras'].get('caelum_scene'),dict)]
    # A merged Blender file can contain several exported scene roots. Their
    # local IDs and texture slots overlap, so none are target-wide identities.
    matching=matching and all(m==manifest for m in manifests)
    if matching and 'disc_identity' in manifest:
        identity=manifest['disc_identity']
        matching=isinstance(identity,dict) and all(identity.get(k)==report['identity'].get(k) for k in ('disc_id','revision','fst_sha256'))
    golden,_=scene.export(surface=True,positions=True,normals=True);golden=in_metres(golden,units.INTERNAL_UNITS_PER_METRE)
    base,base_accessor,base_picture=imp.parse(golden);base_accessor=lru_cache(None)(base_accessor)
    base_owned,_=imp.owned_nodes(base)
    # Optional stock hints. Blender copies custom properties on duplicate, so
    # one candidate may preserve the stock entry; every other mesh remains new.
    instance_ids={p['id'] for p in scene.selected()}
    candidates=defaultdict(list)
    for i,node in enumerate(doc.get('nodes',[])):
        ident=(node.get('extras') or {}).get('id') if isinstance(node.get('extras'),dict) else None
        if matching and isinstance(ident,str) and ident in instance_ids and 'mesh' in node and i in world and i not in collision_nodes:
            candidates[ident].append({'node':node,'world':world[i],'index':i})
    mine={}
    for ident,records in candidates.items():
        reference=base_owned[ident]['world']
        mine[ident]=min(records,key=lambda record:sum(abs(record['world'][r][c]-reference[r][c]) for r in range(4) for c in range(4)))
    from .scene_surface import Exchange
    exchange=Exchange(source,asset['name'],scene.surface_data,positions=True,stock=source,normals=True)
    kept,changed,removed=[],[],[]
    for ident,reference in base_owned.items():
        if ident not in instance_ids:continue
        # An entry the export drew no geometry for (e.g. n_map_02n's static 0128/0168/0176) has no mesh to delete:
        # it stays native. Counting it as removed rebuilt the REL with no models (IndexError on an unchanged import).
        if 'mesh' not in reference['node']:continue
        record=mine.get(ident)
        if record is None:removed.append(ident);continue
        if any(abs(record['world'][r][c]-reference['world'][r][c])>(.002 if r==3 else .00001) for r in range(4) for c in range(4)):
            changed.append(ident);continue
        try:
            shapes=imp.triangles(doc,accessor,record,True);stock_shapes=imp.triangles(base,base_accessor,reference,True)
            if imp.recalculated(doc,record):shapes=imp.restore_facing(shapes,stock_shapes,True)
            Exchange(source,asset['name'],scene.surface_data,positions=True,stock=source,normals=True).compare(shapes,stock_shapes,reference['world'])
        except FormatError:
            changed.append(ident);continue
        exchange.compare(shapes,stock_shapes,reference['world']);kept.append(ident)
    native,surface_changes,shared_users=exchange.finish()
    notes=[]
    # Stock texture pixel edits (materials keep their caelum_texture_index).
    bank=scene.banks[0] if scene.banks and scene.positional else None
    bank_asset=models.candidate_banks(report['assets'],asset)[0][0] if bank else None
    gvm=reader.read(bank_asset['id']) if bank_asset else None
    stock_images={}
    def stock_image(index):
        if gvm is None:return None
        if index not in stock_images:
            from . import textures
            try:stock_images[index]=textures.image(gvm,index).convert('RGBA')
            except FormatError:stock_images[index]=None
        return stock_images[index]
    image_edits={}
    for material in doc.get('materials',[]) if matching else ():
        extras=material.get('extras') if isinstance(material.get('extras'),dict) else {}
        index=extras.get('caelum_texture_index');reference=material.get('pbrMetallicRoughness',{}).get('baseColorTexture')
        if type(index) is not int or index<0 or reference is None:continue
        current=picture(reference['index'])
        if current is None:continue
        stock=stock_image(index)
        if stock is None or current.size!=stock.size:continue   # a resized image becomes a new texture of its replacement
        current=current.convert('RGBA')
        if current.tobytes()!=stock.tobytes():
            if index in image_edits and image_edits[index].tobytes()!=current.tobytes():raise FormatError(f'Texture {index} was edited differently in two materials')
            image_edits[index]=current
    if image_edits and gvm is not None:
        import tempfile
        from pathlib import Path
        with tempfile.TemporaryDirectory(prefix='caelum_roundtrip_') as folder:
            path=Path(folder)/'t.png'
            for index,image in sorted(image_edits.items()):image.save(path);gvm=textures.import_png(gvm,index,path)
        stock_images.clear()
    # Changed, removed and new geometry.
    matched_nodes={record['index'] for record in mine.values()}
    new_nodes=[i for i,node in enumerate(doc.get('nodes',[])) if 'mesh' in node and i in world and i not in collision_nodes
               and i not in matched_nodes]
    compile_nodes={mine[i]['index'] for i in changed}|set(new_nodes)
    rel=native;gvm_out=gvm;tam=None;info={'triangles':0,'hidden':[]};textures_added=0;animations={};full=None
    hide=[p for p in scene.catalog['instances'] if p['id'] in set(changed)|set(removed)]
    if hide or compile_nodes:
        full=replacement.read_glb(data)
        meshes=tuple(m for m in full.meshes if m.node in compile_nodes)
        part=replacement.Asset(meshes,full.materials,full.textures,full.samplers,full.images,full.document,full.source)
        count=sr.gvm_layout(gvm)[1] if gvm is not None else 0
        def reuse(index,image):
            stock=stock_image(index)
            return stock is not None and image.width==stock.width and image.height==stock.height and image.rgba==stock.tobytes()
        source_banks=None
        def frame_images(index,frames,first_image):
            """Resolve exported bank-local frame numbers before allocating target slots."""
            nonlocal source_banks
            if matching:return None
            if source_banks is None:
                source_banks={}
                named={a['name']:a for a in report['assets'] if a['kind']=='GVM texture bank'}
                for record in manifests:
                    entries=record.get('texture_sources',[])
                    if not isinstance(entries,list):continue
                    for entry in entries:
                        if not isinstance(entry,dict):continue
                        if not isinstance(entry.get('name'),str) or not isinstance(entry.get('sha256'),str):continue
                        bank=named.get(entry.get('name'))
                        if bank is None:continue
                        digest=entry.get('sha256')
                        if digest in source_banks:continue
                        for edited in (True,False):
                            raw=reader.read(bank['id'],edited)
                            if sha(raw)==digest:
                                source_banks[digest]=raw;break
            candidates=[];exact=[]
            for raw in source_banks.values():
                if max(frames)>=sr.gvm_layout(raw)[1]:continue
                candidates.append(raw)
                first=textures.image(raw,frames[0])
                if first.size==(first_image.width,first_image.height) and first.tobytes()==first_image.rgba:exact.append(raw)
            choices=exact or candidates
            if len(choices)!=1:
                raise FormatError('The animation on '+str(full.materials[index].get('name','this material'))+
                                  ' needs its original texture images. Export its original scene again, then keep that scene group when combining the models in Blender.')
            raw=choices[0];result=[]
            for number,frame in enumerate(frames):
                im=textures.image(raw,frame)
                # The visible first frame may have been repainted in Blender.
                image=first_image if number==0 else replacement.Image('animation_'+str(frame),im.width,im.height,im.tobytes())
                if sha(raw)==sha(gvm) and reuse(frame,image):result.append(frame)
                else:result.append(image)
            return result
        materials,new_textures,more=sr.convert_materials(part,count,animations,reuse,frame_images=frame_images) if meshes else ({},[],[])
        notes+=more
        tam_asset=tam_data=None;ids={}
        if animations:
            from . import tam as tam_format
            tam_asset=tam_format.companion(report['assets'],asset)
            if tam_asset is None:raise FormatError('This scene has no texture animation file (<stage>.tam); animated materials need one')
            tam_data=reader.read(tam_asset['id']);table=tam_format.parse(tam_data)
            next_scroll=max([r[0] for r in table.scroll]+[0])+1;next_sequence=max([q[0] for q in table.sequences]+[0])+1
            for index,anim in sorted(animations.items()):
                scroll_id=sequence_id=0
                if anim.get('scroll'):
                    scroll_id=next_scroll;next_scroll+=1
                    table.scroll.append((scroll_id,materials[index].texture,0.,0.,*(sr.scroll_rate(v) for v in anim['scroll'])))
                frames=anim.get('frames',[])
                if len(frames)>1:
                    sequence_id=next_sequence;next_sequence+=1;durations=anim['durations']
                    table.sequences.append((sequence_id,[(t,durations[k%len(durations)]) for k,t in enumerate(frames)],2))
                ids[index]=(scroll_id,sequence_id)
            tam=(tam_asset,tam_format.build(table),tam_data)
        section=scene.catalog['sections'][0]['id']
        rel,info=sr.rebuild_rel(native,part,materials,section,[t.name for t in new_textures],animations,ids,parts=hide,
                                split_static=asset['name'].rsplit('/',1)[-1].lower() in getattr(reader,'scene_culling',{}))
        if new_textures:gvm_out=sr.grow_gvm(gvm,new_textures)
        textures_added=len(new_textures)
        sr.validate_native(reader.read(asset_id,False),rel,asset['name']) if len(rel)!=len(reader.read(asset_id,False)) else None
    # Lighting and fog.
    lighting={}
    if scene_lighting.binding_for(report,asset['name']):
        try:
            lit=scene_lighting.plan(report,asset_id,data,reader);lighting=lit['changes']
            notes+=[n for n in lit['notes'] if n==scene_lighting.CODE_LIGHT_NOTE]
        except FormatError as error:
            if 'no directional light' not in str(error):raise
    # Collision.
    collision=None
    if collision_nodes and scene.collision_source is not None:
        full=full or replacement.read_glb(data)
        faces,more=cr.triangles_from(full,lambda node:node in collision_nodes)
        stock_layer=scene.collision();stock_data=reader.read(next(a['id'] for a in report['assets'] if a['name']==stock_layer.source and a['depth']==0))
        stock_faces=cr.faces_of(stock_data)
        if not _same_faces(faces,stock_faces):
            target=next(a for a in report['assets'] if a['name']==stock_layer.source and a['depth']==0)
            _,_,trailer=cr.rel_parts(stock_data);updated=cr.build(faces,trailer)
            collision=(target,updated,stock_data);notes+=more
    return {'asset':asset_id,'target':asset['name'],'culling_distance':getattr(reader,'scene_culling',{}).get(asset['name'].rsplit('/',1)[-1].lower()),'source_sha256':sha(source),'rel':rel,'bank':bank_asset['id'] if bank_asset else None,
            'gvm':gvm_out,'gvm_before':reader.read(bank_asset['id']) if bank_asset else None,'tam':tam,'lighting':lighting,'collision':collision,
            'kept':len(kept),'changed':changed,'removed':removed,'new_objects':len(new_nodes),'surface_changes':surface_changes,
            'image_edits':sorted(image_edits),'textures_added':textures_added,'triangles':info.get('triangles',0),'notes':notes,
            'shared_users':shared_users,'snapshots':dict(reader.roots)}


class _ProjectView:
    """What scene_parts.load_scene needs from a project, served from a Reader snapshot."""
    def __init__(self,reader):
        self.edits=reader.edits;self.object=reader.object
        self.state={'stock':reader.stock,'new_files':{str(k):{'template':v} for k,v in reader.templates.items()}}   # new scenes


def summary(p):
    parts=[]
    if p['surface_changes']:parts.append(f"{len(p['surface_changes'])} UV/colour/position values in unchanged objects")
    if p['image_edits']:parts.append(f"{len(p['image_edits'])} texture image(s) edited")
    if p['changed'] or p['new_objects']:parts.append(f"{len(p['changed'])} object(s) reshaped/moved, {p['new_objects']} new object(s): {p['triangles']:,} triangles compiled, {p['textures_added']} new texture(s)")
    if p['removed']:parts.append(f"{len(p['removed'])} object(s) deleted")
    if p['tam']:parts.append('texture animation updated')
    if p['lighting']:parts.append('lighting/fog: '+', '.join(v[0] for v in p['lighting'].values()))
    if p['collision']:parts.append(f"collision rebuilt ({len(cr.faces_of(p['collision'][1])):,} faces)")
    return parts


def apply(project,p):
    """Publish every change of the plan as one Undo step."""
    reader=imp.Reader(project.report,project)
    name=project.report['assets'][p['asset']]['name'].rsplit('/',1)[-1].lower()
    if reader.scene_culling.get(name)!=p.get('culling_distance'):
        raise FormatError('The scene changed while the import was reviewed; import again')
    if sha(reader.read(p['asset']))!=p['source_sha256']:raise FormatError('The scene changed while the import was reviewed; import again')
    edits=dict(project.edits);stock=dict(project.state['stock'])
    for root,data in p['snapshots'].items():
        if sha(data)!=project.report['assets'][root]['sha256']:raise FormatError('Invalid stock snapshot')
        stock[str(root)]=project.store(data)
    def put(asset_id,data):
        project.editable_asset(asset_id) if project.report['assets'][asset_id]['kind']!='GVM texture bank' else project.bank_asset(asset_id)
        original=reader.read(asset_id,False)
        if data==original:edits.pop(str(asset_id),None)
        else:edits[str(asset_id)]=project.store(data)
    put(p['asset'],p['rel'])
    if p['bank'] is not None and p['gvm']!=p['gvm_before']:put(p['bank'],p['gvm'])
    if p['tam']:put(p['tam'][0]['id'],p['tam'][1])
    for asset_id,(name,data,before,*_) in p['lighting'].items():
        if asset_id!='lobby':put(asset_id,data)   # a lobby's own light and fog: caelum_lobby_lights.bin, below
    if p['collision']:put(p['collision'][0]['id'],p['collision'][1])
    before=copy.deepcopy(project.state)
    try:
        project.state['stock']=stock
        if 'lobby' in p['lighting']:scene_lighting.store_lobby_change(project,p['lighting']['lobby'],edits)
        else:project.change(edits)
    except Exception:project.state=before;raise
    return summary(p)
