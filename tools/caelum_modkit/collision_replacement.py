"""Editable scene collision: Blender GLB <-> whole native <base>c.rel.

Export writes every stock face with a material named for its native face flags
("Collision flags 0x0120"). In Blender, add/remove/move vertices and faces and
objects freely; assign one of those materials (or any material whose name holds
"0x" + hex flags) to choose a face's flags. Faces without a flag material get a
defined default from their slope (FLOOR / WALL below) and are reported.

Native layout and derived caches, checked on all 224 stock PAL meshes / 1,256
city faces (temp/modkit_scene_replacement_1106/coll_derive.py, coll_flags.py):
- REL (8004D334 relocations): per mesh its vertices (f32 xyz), faces (0x24:
  u16 v0/v1/v2, u16 flags, f32 normal, f32 centre, f32 radius) and header
  {nv, vertices, nf, faces}; then the entry table (0x18: mesh, f32 sphere
  centre xyz + radius, u32 flags) ending in a zero entry; then the root word
  pointing at the table (trailer +0x10). 8011F5DC / 8011EE38 register the root's
  first word with the collision owner.
- Face normal = normalized (v1-v0) x (v2-v0): Collision_RayTriangle 80027B64
  (rules/state.c) backface/edge tests use it with vertex order.
- Face centre = vertex mean; radius = max 3-D vertex distance: FloorProbe 80027480
  skips faces whose XZ distance from the centre exceeds the radius.
- Sphere = bounding-box centre, radius = farthest vertex (stock: all meshes).
- Entry flags = OR of face flags, plus 0x80000000 when a mesh has one flag value
  (every stock single-flag mesh). The writer makes one mesh per flag value.
"""
import copy,hashlib,json,math,re,struct

from .formats import FormatError
from .chunk_writer import rel_parts,rel_pack
from . import ninja_reader as ninja
from . import units

FLOOR=0x101        # most common stock walkable flags
WALL=0x120         # most common stock wall flags
FLOOR_NORMAL_Y=0.7
MAX_FACES=500000
MAX_MESH_VERTICES=65535   # u16 indices
# 8004D334 steps are u16 words: consecutive relocated words must be < 0x40000 bytes apart, and each mesh's
# arrays sit between two mesh headers, so one mesh keeps its vertices and faces below this many bytes.
MAX_MESH_BYTES=0x3F000
ONLINE_LOBBY_LIMIT=0x10000   # 8011F5DC in scene 0xF
FLAG_NAME=re.compile(r'0x([0-9a-fA-F]{1,4})\b')


def sha(data):return hashlib.sha256(data).hexdigest()


def f32(value):
    raw=struct.pack('>f',value);result=struct.unpack('>f',raw)[0]
    if not math.isfinite(result):raise FormatError('Collision value exceeds native float range')
    return result


def up(value):
    """The float32 at or above value (bounds must contain after rounding)."""
    result=f32(value)
    while result<value:
        bits=struct.unpack('>I',struct.pack('>f',result))[0]
        bits=bits+1 if result>=0 else bits-1
        result=f32(struct.unpack('>f',struct.pack('>I',bits))[0]) if result!=0 else 1.401298464324817e-45
    return result


def material_name(flags):return 'Collision flags 0x%04X'%flags


def flags_of(material):
    if not isinstance(material,dict):return None
    found=FLAG_NAME.search(str(material.get('name','')))
    return int(found.group(1),16) if found else None


# ---- export ----

def export(collision):
    """Editable GLB of a scene_collision.Collision: one node per stock mesh, one material per face-flag value."""
    flags=sorted({f['flags'] for m in collision.meshes for f in m['faces']})
    material={value:i for i,value in enumerate(flags)}
    blob=bytearray();views=[];accessors=[];meshes=[];nodes=[]
    def accessor(values,fmt,kind,component,target):
        while len(blob)%4:blob.append(0)
        at=len(blob)
        for value in values:blob.extend(struct.pack(fmt,*value))
        views.append({'buffer':0,'byteOffset':at,'byteLength':len(blob)-at,'target':target})
        accessors.append({'bufferView':len(views)-1,'componentType':component,'count':len(values),'type':kind})
        if kind=='VEC3':accessors[-1].update(min=[min(v[i] for v in values) for i in range(3)],max=[max(v[i] for v in values) for i in range(3)])
        return len(accessors)-1
    for m in collision.meshes:
        if not m['verts'] or not m['faces']:continue
        position=accessor([tuple(v/units.GAME_UNITS_PER_METRE for v in p) for p in m['verts']],'<3f','VEC3',5126,34962)
        primitives=[]
        for value in sorted({f['flags'] for f in m['faces']}):
            faces=[f for f in m['faces'] if f['flags']==value]
            indices=accessor([(v,) for f in faces for v in f['v']],'<I','SCALAR',5125,34963)
            primitives.append({'attributes':{'POSITION':position},'indices':indices,'material':material[value]})
        meshes.append({'name':'collision_%04d'%m['index'],'primitives':primitives})
        nodes.append({'name':'collision_%04d'%m['index'],'mesh':len(meshes)-1})
    if not meshes:raise FormatError('The collision layer has no triangles to export')
    colours=[(0,.86,1),(1,.55,0),(.3,1,.3),(1,.25,.6),(.7,.5,1),(1,1,.2)]
    document={'asset':{'version':'2.0','generator':'Caelum Modkit editable collision'},'scene':0,'scenes':[{'nodes':list(range(len(nodes)))}],
              'nodes':nodes,'meshes':meshes,
              'materials':[{'name':material_name(value),'doubleSided':True,'pbrMetallicRoughness':{
                  'baseColorFactor':list(colours[i%len(colours)])+[1],'metallicFactor':0,'roughnessFactor':1}} for i,value in enumerate(flags)],
              'buffers':[{'byteLength':len(blob)}],'bufferViews':views,'accessors':accessors,
              'extras':{'caelum_collision_edit':{'schema':1,'source':collision.source,'sha256':collision.sha256,'game_units_per_metre':units.GAME_UNITS_PER_METRE,
                        'flags':{material_name(v):v for v in flags}}}}
    text=json.dumps(document,separators=(',',':')).encode('utf-8');text+=b' '*((-len(text))%4);blob+=b'\0'*((-len(blob))%4)
    return struct.pack('<4sII',b'glTF',2,28+len(text)+len(blob))+struct.pack('<I4s',len(text),b'JSON')+text+struct.pack('<I4s',len(blob),b'BIN\0')+blob


# ---- import ----

def triangles(data):
    """([(a, b, c, flags)], notes) in native units from any static GLB (no Caelum IDs needed)."""
    from . import replacement_asset
    return triangles_from(replacement_asset.read_glb(data),lambda node:True)


def triangles_from(asset,keep):
    """As triangles(), for the meshes of an already read GLB whose node index passes keep(node).

    Upside-down floors: the game stands players only on the upper side of a floor face (FloorProbe 80027480 skips a
    face whose normal Y is below its threshold, and its edge tests assume the winding seen from above), so a floor
    whose Blender normals point down is not there at all: the player falls or cannot move (user Beach Lobby,
    2026-11-17: 308 of 310 floors faced down). In a Blender object whose floor faces (flag bit 0x1, or flat faces
    without a flag material) mostly face down, those down-facing faces are turned over and the review says so. No
    stock collision mesh of the PAL disc meets that rule (224 checked; the most is r_map_05's 44 down to 137 up)."""
    out=[];notes=[];defaulted=degenerate=total=0;turned={}
    by_node={}
    for mesh in asset.meshes:
        if not keep(mesh.node):continue
        material=asset.materials[mesh.material] if mesh.material is not None and 0<=mesh.material<len(asset.materials) else None
        value=flags_of(material)
        points=[ninja.point(mesh.matrix,v.position) for v in mesh.vertices]
        determinant=(lambda m:m[0][0]*(m[1][1]*m[2][2]-m[1][2]*m[2][1])-m[0][1]*(m[1][0]*m[2][2]-m[1][2]*m[2][0])+m[0][2]*(m[1][0]*m[2][1]-m[1][1]*m[2][0]))(mesh.matrix)
        faces=by_node.setdefault(mesh.node,(mesh.name,[]))[1]
        for j in range(0,len(mesh.indices),3):
            a,b,c=(tuple(f32(x) for x in points[i]) for i in mesh.indices[j:j+3])
            if determinant<0:b,c=c,b
            normal=normal_of(a,b,c)
            if normal is None:degenerate+=1;continue
            faces.append([a,b,c,value,normal]);total+=1
            if total>MAX_FACES:raise FormatError('Collision exceeds 500,000 faces')
    def floorish(face):return face[3] is None or face[3]&1
    for node,(name,faces) in by_node.items():
        up=sum(1 for f in faces if floorish(f) and f[4][1]>=FLOOR_NORMAL_Y)
        down=[f for f in faces if floorish(f) and f[4][1]<=-FLOOR_NORMAL_Y]
        if len(down)>up and len(down)>=3:
            for f in down:f[1],f[2]=f[2],f[1];f[4]=normal_of(f[0],f[1],f[2])
            turned[name or f'object {node}']=(len(down),len(down)+up)
        for a,b,c,flags,normal in faces:
            if flags is None:flags=FLOOR if normal[1]>=FLOOR_NORMAL_Y else WALL;defaulted+=1
            out.append((a,b,c,flags))
    for name,(n,total) in sorted(turned.items()):
        notes.append(f'Collision object "{name}": {n} of its {total} floor faces faced down, so players could not stand on '
                     f'them; they were turned over. In Blender, Mesh > Normals > Recalculate Outside keeps the file right')
    if defaulted:notes.append(f'{defaulted} face(s) had no "0x…" flag material: slopes with normal Y ≥ {FLOOR_NORMAL_Y} became floor 0x{FLOOR:04X}, the rest wall 0x{WALL:04X}')
    if degenerate:notes.append(f'{degenerate} zero-area face(s) dropped (no defined collision normal)')
    if not out:raise FormatError('Collision GLB has no usable triangles')
    return out,notes


def normal_of(a,b,c):
    u=[b[i]-a[i] for i in range(3)];v=[c[i]-a[i] for i in range(3)]
    n=(u[1]*v[2]-u[2]*v[1],u[2]*v[0]-u[0]*v[2],u[0]*v[1]-u[1]*v[0]);length=math.hypot(*n)
    if not length or not math.isfinite(length):return None
    return tuple(f32(x/length) for x in n)


def build(faces,trailer=(0,0,1,0,0,0,0,0)):
    """A native collision REL from [(a, b, c, flags)] (native units)."""
    groups={}
    for a,b,c,flags in faces:
        if type(flags) is not int or not 0<=flags<=0xFFFF:raise FormatError('Collision face flags must be 16-bit')
        # float32 first, so a rebuild from read-back floats is byte-identical (signed zeros included)
        groups.setdefault(flags,[]).append(tuple(tuple(f32(float(x)) for x in p) for p in (a,b,c)))
    meshes=[]
    for flags in sorted(groups):
        current=None
        for tri in groups[flags]:
            if current is None or len(current['index'])+3>MAX_MESH_VERTICES or (len(current['index'])+3)*12+(len(current['faces'])+1)*36>MAX_MESH_BYTES:
                current={'flags':flags,'verts':[],'index':{},'faces':[]};meshes.append(current)
            ids=[]
            for p in tri:
                if p not in current['index']:current['index'][p]=len(current['verts']);current['verts'].append(p)
                ids.append(current['index'][p])
            current['faces'].append((ids,tri))
    if len(meshes)>4095:raise FormatError('Collision needs more than 4,095 native meshes')
    body=bytearray();slots=[];entries=[]
    for m in meshes:
        vo=len(body)
        for p in m['verts']:body+=struct.pack('>3f',*p)
        fo=len(body)
        for ids,(a,b,c) in m['faces']:
            n=normal_of(a,b,c);centre=tuple(f32((a[i]+b[i]+c[i])/3) for i in range(3))
            radius=up(max(math.dist(p,centre) for p in (a,b,c)))
            body+=struct.pack('>4H',*ids,m['flags'])+struct.pack('>7f',*n,*centre,radius)
        header=len(body);body+=struct.pack('>4I',len(m['verts']),vo,len(m['faces']),fo);slots+=[header+4,header+12]
        lo=[min(p[i] for p in m['verts']) for i in range(3)];hi=[max(p[i] for p in m['verts']) for i in range(3)]
        centre=tuple(f32((lo[i]+hi[i])/2) for i in range(3))
        entries.append((header,centre,up(max(math.dist(p,centre) for p in m['verts'])),0x80000000|m['flags']))
    table=len(body)
    for header,centre,radius,flags in entries:
        slots.append(len(body));body+=struct.pack('>I4fI',header,*centre,radius,flags)
    body+=bytes(0x18);root=len(body);body+=struct.pack('>I',table);slots.append(root)
    trailer=list(trailer);trailer[4]=root
    return rel_pack(bytes(body),slots,trailer)


def faces_of(data):
    """[(a, b, c, flags)] of a collision REL in native mesh/face order (collision.py reader)."""
    import collision
    return [(tuple(t[0]),tuple(t[1]),tuple(t[2]),flags) for t,_,flags in collision.triangles(collision.load(data))]


def validate_native(stock,data,name):
    """Revalidate a rebuilt collision REL before preview/build: structurally sound and byte-identical to what this
    writer produces from its own faces with the stock trailer, so hand-edited or corrupted objects refuse."""
    from .scene_collision import Collision
    at,words,trailer=rel_parts(data)
    for slot in words:
        if slot+4>at or struct.unpack_from('>I',data,slot)[0]>=at:raise FormatError(name+': collision pointer outside its data')
    layer=Collision(data,name)
    for m in layer.meshes:
        for face in m['faces']:
            if normal_of(*(m['verts'][i] for i in face['v'])) is None:raise FormatError(name+': zero-area collision face')
    _,_,stock_trailer=rel_parts(stock)
    if build(faces_of(data),stock_trailer)!=data:raise FormatError(name+': collision is not a canonical Modkit rebuild')
    return data


def plan(report,asset_id,data,reader):
    """Whole-file collision replacement from a Blender GLB; asset_id may be the render REL (its companion) or the c.rel."""
    from .scene_collision import companion
    if type(asset_id) is not int or not 0<=asset_id<len(report['assets']):raise FormatError('Invalid collision asset')
    asset=report['assets'][asset_id]
    if asset['kind']=='Scene render/set REL':
        asset=companion(report['assets'],asset)
        if asset is None:raise FormatError('This scene has no collision companion (<base>c.rel)')
    if asset['kind']!='Scene collision REL' or asset['depth']!=0 or len(asset['locator'])!=1 or asset['locator'][0]['op']!='file':
        raise FormatError('Select a scene with a top-level collision REL')
    stock=reader.read(asset['id'],False);current=reader.read(asset['id'])
    faces,notes=triangles(data)
    _,_,trailer=rel_parts(stock)
    updated=build(faces,trailer)
    validate_native(stock,updated,asset['name'])
    if len(stock)<=ONLINE_LOBBY_LIMIT<len(updated):
        notes.append(f'Collision is {len(updated)} bytes: normal stages load it, but the online lobby (scene 0xF) refuses collision files above {ONLINE_LOBBY_LIMIT} bytes')
    flags={}
    for *_,value in faces:flags[value]=flags.get(value,0)+1
    return {'asset':asset['id'],'target':asset['name'],'source_sha256':sha(current),'stock_sha256':sha(stock),
            'updated':updated,'faces':len(faces),'flags':flags,'notes':notes,'snapshots':dict(reader.roots)}


def apply(project,prepared):
    from .scene_import import Reader
    ident=prepared['asset'];asset=project.editable_asset(ident)
    if asset['kind']!='Scene collision REL':raise FormatError('Unsupported collision target')
    reader=Reader(project.report,project)
    if sha(reader.read(ident))!=prepared['source_sha256'] or sha(reader.read(ident,False))!=prepared['stock_sha256']:
        raise FormatError('Collision changed while the import was reviewed; import again')
    stock=reader.read(ident,False);updated=validate_native(stock,prepared['updated'],asset['name'])
    edits=dict(project.edits);snapshots=dict(project.state['stock'])
    for root,data in prepared['snapshots'].items():
        if sha(data)!=project.report['assets'][root]['sha256']:raise FormatError('Invalid collision stock snapshot')
        snapshots[str(root)]=project.store(data)
    if updated==stock:edits.pop(str(ident),None)
    else:edits[str(ident)]=project.store(updated)
    before=copy.deepcopy(project.state)
    try:project.state['stock']=snapshots;project.change(edits)
    except Exception:project.state=before;raise
    return prepared['faces']
