"""Read-only native collision companion layer and source-owned GLB inspection.

8011EE38 (zz_modkit_scene.c) loads <base>c.rel and registers its root's first
word as a stride-0x18 collision list. Mesh/face decoding reuses tools/collision.py;
this adapter bounds its allocations and retains unknown native flags verbatim.
No render-to-collision ownership or editable collision format is inferred here.
"""
import hashlib,json,math,struct

from .formats import FormatError
from .chunk_writer import rel_parts
from . import units


def companion(assets,render):
    name=render['name']
    if not name.lower().endswith('n.rel'):return None
    wanted=(name[:-5]+'c.rel').lower()
    matches=[a for a in assets if a['name'].lower()==wanted and a['kind']=='Scene collision REL' and a.get('parent') is None]
    if len(matches)>1:raise FormatError('Ambiguous scene collision companion: '+wanted)
    return matches[0] if matches else None


class Collision:
    def __init__(self,data,source):
        import collision
        self.data=bytes(data);self.source=source;self.sha256=hashlib.sha256(data).hexdigest()
        if len(data)>64*1024*1024:raise FormatError('Collision file exceeds inspection budget')
        limit,slots,trailer=rel_parts(data)
        def span(at,size):
            if at<0 or at%4 or size<0 or at+size>limit:raise FormatError('Collision data points outside native storage')
        for at in slots:span(at,4)
        root=trailer[4];span(root,4);table=struct.unpack_from('>I',data,root)[0]
        if table>root or (root-table)%0x18 or (root-table)//0x18>4096:raise FormatError('Invalid collision mesh table')
        span(table,root-table);entries=[];vertices=faces=0
        for entry in range(table,root,0x18):
            mesh=struct.unpack_from('>I',data,entry)[0]
            if not mesh:break
            span(mesh,16);nv,vo,nf,fo=struct.unpack_from('>4I',data,mesh)
            vertices+=nv;faces+=nf
            if vertices>250000 or faces>500000:raise FormatError('Collision geometry exceeds preview budget')
            span(vo,nv*12);span(fo,nf*36)
            entries.append((entry,mesh,vo,fo))
        self.meshes=collision.load(data)
        for index,(m,(entry,offset,vo,fo)) in enumerate(zip(self.meshes,entries)):
            m.update(index=index,entry_offset=entry,offset=offset,vertex_offset=vo,face_offset=fo)
            if any(not math.isfinite(v) for p in m['verts'] for v in p) or any(not math.isfinite(v) for v in m['sphere']) or m['sphere'][3]<0:raise FormatError('Invalid collision vertices or sphere')
            for i,face in enumerate(m['faces']):
                if any(v>=len(m['verts']) for v in face['v']):raise FormatError('Collision face references an absent vertex')
                values=struct.unpack_from('>7f',data,fo+i*36+8)
                if any(not math.isfinite(v) for v in values) or values[6]<0:raise FormatError('Invalid cached collision face geometry')
                # Legacy key: +0x20 is an opaque extent word. 800BD9B4 writes
                # a squared horizontal extent, so never treat it as a plain radius.
                face.update(center=values[3:6],radius=values[6])

    def preview(self):
        vertices=[];faces=[]
        for mesh in self.meshes:
            base=len(vertices);vertices.extend(mesh['verts']);faces.extend(tuple(base+i for i in f['v']) for f in mesh['faces'])
        from PIL import Image
        return {'vertices':vertices,'faces':faces,'uvs':[((0.,0.),)*3]*len(faces),'face_textures':[0]*len(faces),
                'textures':{0:Image.new('RGBA',(1,1),(0,220,255,255))},'cull':False}

    def export(self):
        """Inspection GLB only. Face order/flags and source ownership are retained."""
        blob=bytearray();views=[];accessors=[];meshes=[];nodes=[]
        def accessor(values,fmt,kind,component,target):
            while len(blob)%4:blob.append(0)
            at=len(blob)
            for value in values:blob.extend(struct.pack(fmt,*value))
            views.append({'buffer':0,'byteOffset':at,'byteLength':len(blob)-at,'target':target})
            accessors.append({'bufferView':len(views)-1,'componentType':component,'count':len(values),'type':kind})
            if kind=='VEC3':
                accessors[-1].update(min=[min(v[i] for v in values) for i in range(3)],max=[max(v[i] for v in values) for i in range(3)])
            return len(accessors)-1
        for m in self.meshes:
            if not m['verts'] or not m['faces']:continue
            position=accessor([tuple(v/units.GAME_UNITS_PER_METRE for v in p) for p in m['verts']],'<3f','VEC3',5126,34962)
            indices=accessor([(v,) for f in m['faces'] for v in f['v']],'<H','SCALAR',5123,34963)
            meshes.append({'primitives':[{'attributes':{'POSITION':position},'indices':indices,'material':0}],
                           'extras':{'native_face_flags':[f['flags'] for f in m['faces']]}})
            nodes.append({'name':f'collision_{m["index"]:04d}','mesh':len(meshes)-1,'extras':{
                'native_entry':m['index'],'mesh_flags':m['flags'],'sphere':m['sphere']}})
        if not meshes:raise FormatError('The collision layer has no triangles to export')
        document={'asset':{'version':'2.0','generator':'Caelum Modkit collision inspection'},'scene':0,'scenes':[{'nodes':list(range(len(nodes)))}],
                  'nodes':nodes,'meshes':meshes,'materials':[{'name':'Collision','doubleSided':True,'pbrMetallicRoughness':{
                      'baseColorFactor':[0,.86,1,1],'metallicFactor':0,'roughnessFactor':1}}],
                  'buffers':[{'byteLength':len(blob)}],'bufferViews':views,'accessors':accessors,
                  'extras':{'caelum_collision':{'schema':1,'source':self.source,'sha256':self.sha256,'read_only':True,'game_units_per_metre':units.GAME_UNITS_PER_METRE}}}
        text=json.dumps(document,separators=(',',':')).encode('utf-8');text+=b' '*((-len(text))%4);blob+=b'\0'*((-len(blob))%4)
        return struct.pack('<4sII',b'glTF',2,28+len(text)+len(blob))+struct.pack('<I4s',len(text),b'JSON')+text+struct.pack('<I4s',len(blob),b'BIN\0')+blob
