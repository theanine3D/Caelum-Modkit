"""Scene GLB texture and source-bound native UV/vertex-color import.

Source geometry/ownership comes from scene_parts and the ported scene/Ninja
drawers. Texture writing uses the established GVM codec and PNG pack builder.
"""
import copy
import hashlib
import io
import json
import math
from pathlib import Path
import struct
import tempfile
from collections import defaultdict
from functools import lru_cache

from .formats import FormatError
from . import character_import as interchange, model_export as models, ninja_reader as ninja
from . import scene_parts, textures
from .catalog import resolve

MAX_FILE=128<<20


def sha(data):return hashlib.sha256(data).hexdigest()


class Reader:
    """Read-only snapshot of project versions; no stock/history mutation on plan."""
    def __init__(self,report,project=None):
        self.report=report;self.roots={}
        from .scene_culling import settings
        self.scene_culling=settings(project,report)
        self.edits=dict(project.edits) if project else {}
        self.stock=dict(project.state['stock']) if project else {}
        self.object=project.object if project else None
        # new-scene files (new_scenes.py): their stock is the stock disc file they were copied from
        new=project.state.get('new_files',{}) if project else {}
        self.templates={int(k):(project.template_of(int(k)) if hasattr(project,'template_of') else v['template'])
                        for k,v in new.items() if v.get('template') is not None}

    def root(self,asset_id):
        asset=self.report['assets'][asset_id]
        while asset['parent'] is not None:asset=self.report['assets'][asset['parent']]
        ident=asset['id']
        if ident not in self.roots:
            data=self.object(self.stock[str(ident)]) if str(ident) in self.stock else resolve(self.report,ident)
            if sha(data)!=asset['sha256']:raise FormatError('Scene stock snapshot does not match the catalog')
            self.roots[ident]=data
        return ident,self.roots[ident]

    def read(self,asset_id,edited=True):
        asset=self.report['assets'][asset_id]
        if asset_id in self.templates and not (edited and str(asset_id) in self.edits):
            return self.read(self.templates[asset_id],False)
        if edited and str(asset_id) in self.edits:
            data=self.object(self.edits[str(asset_id)])
            if asset['kind']=='Scene render/set REL':
                from .scene_surface import validate_native
                stock=self.read(asset_id,False)
                if len(data)!=len(stock):
                    # Blender replacement (scene_replacement): rebuilt, size-changed REL.
                    from .scene_replacement import validate_native as validate_replacement
                    return validate_replacement(stock,data,asset['name'])
                return validate_native(stock,data,asset['name'])
            if asset['kind']=='Scene collision REL':
                from .collision_move import validate_native
                stock=self.read(asset_id,False)
                try:return validate_native(stock,data,asset['name'])
                except FormatError:
                    # Blender collision import (collision_replacement): a rebuilt whole file.
                    from .collision_replacement import validate_native as validate_rebuilt
                    return validate_rebuilt(stock,data,asset['name'])
            from .scene_lighting import FILES as lighting_files,validate as validate_lighting
            if asset['name'].lower() in lighting_files:return validate_lighting(asset['name'].lower(),data,self.read(asset_id,False))
            from . import quest_sets
            if quest_sets.is_set(asset):return quest_sets.validate(data,asset['name'])
            from . import quest_dat
            if quest_dat.is_quest_dat(asset):return quest_dat.validate(data)   # Episode I&II quest placement file
            from . import quest_script
            from .game_profiles import game as game_of_report
            if quest_script.is_script(asset):return quest_script.validate(data,asset['name'],game_of_report(self.report),self.read(asset_id,False))
            from . import chapter_descriptor
            if chapter_descriptor.is_descriptor(asset):return chapter_descriptor.validate(data,asset['name'])
            if asset['kind']=='Texture animation':
                from .tam import parse,build
                if build(parse(data))!=data:raise FormatError('Texture animation edit is not canonical')
                return data
            if asset['kind']!='GVM texture bank':raise FormatError('Unexpected scene data edit')
            return data
        from .project import Project
        _,data=self.root(asset_id)
        for step in asset['locator'][1:]:data=Project.unwrap(data,step)
        if sha(data)!=asset['sha256']:raise FormatError('Scene resource does not match its catalog hash')
        return data


def parse(data,*,replacement=False,skinned=False):
    """Validate bounds before using the existing accessor/image reader. skinned: allow skins and animations (an
    animated prop's GLB: replacement_asset.read_glb skinned=True poses the skin, prop_rig reads the animations)."""
    if not isinstance(data,bytes) or not 28<=len(data)<=MAX_FILE or data[:4]!=b'glTF':
        raise FormatError('Select a binary GLB smaller than 128 MiB')
    if struct.unpack_from('<II',data,4)!=(2,len(data)):raise FormatError('Invalid GLB length or version')
    n,kind=struct.unpack_from('<I4s',data,12)
    if kind!=b'JSON' or n>16<<20 or n%4 or 20+n+8>len(data):raise FormatError('Invalid GLB JSON chunk')
    def bad_constant(value):raise FormatError('Nonfinite glTF JSON')
    try:doc=json.loads(data[20:20+n],parse_constant=bad_constant)
    except (ValueError,UnicodeError,RecursionError) as error:raise FormatError('Invalid glTF JSON') from error
    size,kind=struct.unpack_from('<I4s',data,20+n)
    if kind!=b'BIN\0' or size%4 or 28+n+size!=len(data):raise FormatError('Invalid GLB binary chunk')
    if not isinstance(doc,dict) or not isinstance(doc.get('asset'),dict) or doc['asset'].get('version')!='2.0':raise FormatError('Unsupported glTF document')
    def integer(v):return type(v) is int and v>=0
    buffers=doc.get('buffers',[])
    if not isinstance(buffers,list) or len(buffers)!=1 or not isinstance(buffers[0],dict) or 'uri' in buffers[0] or not integer(buffers[0].get('byteLength')) or not size-3<=buffers[0]['byteLength']<=size:
        raise FormatError('External or invalid glTF buffers are unsupported')
    for key,limit in (('bufferViews',200000),('accessors',200000),('nodes',100000),('meshes',100000),('materials',8192),('images',4096),('textures',4096),('samplers',4096)):
        if not isinstance(doc.get(key,[]),list) or len(doc.get(key,[]))>limit:raise FormatError('glTF table exceeds limits')
        if any(not isinstance(row,dict) for row in doc.get(key,[])):raise FormatError('Invalid glTF table entry')
    views=doc.get('bufferViews',[])
    for view in views:
        start=view.get('byteOffset',0);length=view.get('byteLength')
        if view.get('buffer',0)!=0 or not integer(start) or not integer(length) or start+length>buffers[0]['byteLength']:
            raise FormatError('glTF buffer view outside bounds')
        if 'byteStride' in view and (not integer(view['byteStride']) or not 4<=view['byteStride']<=252 or view['byteStride']%4):
            raise FormatError('Invalid glTF vertex stride')
    count_total=0
    for entry in doc.get('accessors',[]):
        index=entry.get('bufferView');count=entry.get('count');offset=entry.get('byteOffset',0)
        component=interchange.COMPONENT.get(entry.get('componentType'));width=interchange.WIDTH.get(entry.get('type'))
        if 'sparse' in entry or not integer(index) or index>=len(views) or not integer(count) or count>2000000 or not integer(offset) or not component or not width:
            raise FormatError('Unsupported or invalid glTF accessor')
        unit=component[1]*width;stride=views[index].get('byteStride',unit)
        if stride<unit or offset+(max(count-1,0)*stride+unit if count else 0)>views[index]['byteLength']:
            raise FormatError('glTF accessor outside buffer view')
        if ('normalized' in entry and type(entry['normalized']) is not bool) or (views[index].get('byteOffset',0)+offset)%component[1]:raise FormatError('Invalid glTF accessor alignment/normalization')
        count_total+=count
        if count_total>4000000:raise FormatError('glTF accessor budget exceeded')
    if (doc.get('skins') or doc.get('animations')) and not skinned and not motion_preview_only(doc):raise FormatError('Scene animation or skin changes cannot be imported yet')
    for image in doc.get('images',[]):
        i=image.get('bufferView')
        if 'uri' in image or image.get('mimeType') not in (('image/png','image/jpeg') if replacement else ('image/png',)) or not integer(i) or i>=len(views):
            raise FormatError('Replacement textures must be embedded PNG/JPEG images' if replacement else 'Scene textures must be embedded PNG images')
    def reference(index,table):
        if not integer(index) or index>=len(doc.get(table,[])):raise FormatError('Invalid glTF '+table+' reference')
    for texture in doc.get('textures',[]):
        reference(texture.get('source'),'images')
        if 'sampler' in texture:reference(texture['sampler'],'samplers')
    for material in doc.get('materials',[]):
        pbr=material.get('pbrMetallicRoughness',{})
        if not isinstance(pbr,dict):raise FormatError('Invalid glTF material')
        if 'baseColorTexture' in pbr:
            if not isinstance(pbr['baseColorTexture'],dict):raise FormatError('Invalid glTF texture reference')
            reference(pbr['baseColorTexture'].get('index'),'textures')
    primitive_count=0
    for mesh in doc.get('meshes',[]):
        if not isinstance(mesh.get('primitives'),list) or mesh.get('weights'):raise FormatError('Invalid or unsupported scene mesh')
        primitive_count+=len(mesh['primitives'])
        if primitive_count>100000:raise FormatError('Scene primitive budget exceeded')
        for primitive in mesh['primitives']:
            if not isinstance(primitive,dict) or not isinstance(primitive.get('attributes'),dict):raise FormatError('Invalid scene primitive')
            if not replacement or 'material' in primitive:reference(primitive.get('material'),'materials')
            for index in primitive['attributes'].values():reference(index,'accessors')
            if 'indices' in primitive:
                reference(primitive['indices'],'accessors');a=doc['accessors'][primitive['indices']]
                if a['type']!='SCALAR' or a['componentType'] not in (5121,5123,5125) or a.get('normalized'):raise FormatError('Invalid triangle index accessor')
    for node in doc.get('nodes',[]):
        if 'mesh' in node:reference(node['mesh'],'meshes')
    try:return interchange.parse_glb(data)
    except (ValueError,KeyError,TypeError,IndexError,struct.error) as error:raise FormatError('Malformed GLB') from error


BLENDER_GENERATOR='Khronos glTF Blender I/O'


def colour_key(doc,accessor,attributes):
    """The vertex colour attribute of a primitive: COLOR_0, except Blender's stand-in for it.

    Blender's glTF export (Use Vertex Color = Material, its default) only finds a colour attribute that feeds the Base
    Color; for an Emission shader (the Material Fix Script's unlit, vertex-coloured materials, like most stock scene
    parts) it writes a stand-in COLOR_0 of unsigned bytes all 255 and puts the mesh's colour attributes after it as
    COLOR_1, COLOR_2... (io_scene_gltf2/blender/exp/primitive_extract.py, 'forced' vertex colour with Export All
    Vertex Colors). Real colour attributes are written as floats or unsigned shorts, never unsigned bytes. When the
    stand-in is followed by exactly one colour attribute, that one is the vertex colour; with several, which one the
    material meant is unknown and COLOR_0 (white) stays. None when the primitive has no colour."""
    if 'COLOR_0' not in attributes:return None
    generator=str((doc.get('asset') or {}).get('generator',''))
    if not generator.startswith(BLENDER_GENERATOR) or 'COLOR_1' not in attributes or 'COLOR_2' in attributes:return 'COLOR_0'
    entry=doc['accessors'][attributes['COLOR_0']]
    if entry.get('componentType')!=5121 or entry.get('type')!='VEC4' or not entry.get('normalized'):return 'COLOR_0'
    return 'COLOR_1' if all(v==1.0 for colour in accessor(attributes['COLOR_0']) for v in colour) else 'COLOR_0'


def is_motion_rig(node):
    """A scene part exported with its native motion as a skin (scene_parts.entry_rig): its mesh is the rest pose."""
    extras=node.get('extras') if isinstance(node.get('extras'),dict) else {}
    info=extras.get('caelum_motion')
    return 'skin' in node and isinstance(info,dict) and bool(info.get('rig'))


def rig_vertex_matrices(doc,accessor,node,primitive):
    """Per vertex, the row-vector matrix that places a motion-rig mesh's vertex in the scene at rest, as glTF skinning
    defines it (inverse bind x joint world; the mesh node's own transform is not used). Blender writes such meshes in
    its armature's space, so their raw positions are not comparable without this."""
    nodes=doc.get('nodes',[]);parents={c:i for i,n in enumerate(nodes) for c in n.get('children',[])}
    worlds={}
    def world(i):
        if i not in worlds:
            m=matrix(nodes[i]);parent=parents.get(i)
            worlds[i]=ninja.mul(m,world(parent)) if parent is not None else m
        return worlds[i]
    skin=doc['skins'][node['skin']];joints=skin['joints']
    binds=accessor(skin['inverseBindMatrices']) if 'inverseBindMatrices' in skin else [tuple(v for r in ninja.identity() for v in r)]*len(joints)
    if len(binds)!=len(joints) or any(len(b)!=16 for b in binds):raise FormatError('Invalid motion rig bind matrices')
    per_joint=[ninja.mul([list(b[r*4:r*4+4]) for r in range(4)],world(j)) for b,j in zip(binds,joints)]
    a=primitive['attributes']
    if 'JOINTS_0' not in a:raise FormatError('A motion rig mesh lost its joint weights')
    js=accessor(a['JOINTS_0']);ws=accessor(a['WEIGHTS_0']) if 'WEIGHTS_0' in a else [(1,0,0,0)]*len(js)
    out=[]
    for j,w in zip(js,ws):
        total=sum(w) or 1
        m=[[0.0]*4 for _ in range(4)]
        for k in range(4):
            if w[k] and 0<=int(j[k])<len(per_joint):
                pj=per_joint[int(j[k])]
                for r in range(4):
                    for c in range(4):m[r][c]+=w[k]/total*pj[r][c]
        out.append(m)
    return out


def motion_rig_nodes(doc):
    """{skin index: set of its joint node indices} for skins used only by scene parts exported with a native motion
    rig (extras caelum_motion.rig on the mesh node), or None when any skin is something else."""
    nodes=doc.get('nodes',[]);skins=doc.get('skins',[]);users={}
    for node in nodes:
        if 'skin' not in node:continue
        extras=node.get('extras') if isinstance(node.get('extras'),dict) else {}
        info=extras.get('caelum_motion') if isinstance(extras.get('caelum_motion'),dict) else {}
        if not info.get('rig') or 'mesh' not in node or not isinstance(extras.get('id'),str):return None
        users.setdefault(node['skin'],[]).append(node)
    out={}
    for i,skin in enumerate(skins):
        if i not in users or not isinstance(skin,dict):return None
        joints=skin.get('joints')
        if not isinstance(joints,list) or not all(type(j) is int and 0<=j<len(nodes) for j in joints):return None
        if any('mesh' in nodes[j] for j in joints):return None
        out[i]=set(joints)
    return out


def motion_preview_only(doc):
    """True when every skin and animation only shows a scene export's native motion (scene_parts.entry_motion pivots,
    entry_rig joints). Those never change what is imported: the import reads the rest pose and keeps the game's
    motion."""
    nodes=doc.get('nodes',[])
    rigs=motion_rig_nodes(doc)
    if rigs is None:return False
    joints=set().union(*rigs.values()) if rigs else set()
    for animation in doc.get('animations',[]):
        for channel in animation.get('channels',[]) if isinstance(animation,dict) else [None]:
            target=channel.get('target') if isinstance(channel,dict) else None
            index=target.get('node') if isinstance(target,dict) else None
            if type(index) is not int or not 0<=index<len(nodes):return False
            if index in joints:continue
            node=nodes[index];extras=node.get('extras') if isinstance(node.get('extras'),dict) else {}
            if 'caelum_motion_pivot' not in extras or 'mesh' in node:return False
    return True


def matrix(node):
    extras=node.get('extras') if isinstance(node.get('extras'),dict) else {}
    pivot=extras.get('caelum_motion_pivot')
    if isinstance(pivot,dict) and 'mesh' not in node:
        # A scene export's motion pivot (scene_parts.entry_motion): Blender writes whatever frame is current, so
        # its node transform may be an animated pose; the object's place is the rest pose stored with it.
        values=pivot.get('rest')
        if not isinstance(values,list) or len(values)!=16:raise FormatError('Invalid motion pivot')
        node={'matrix':values}
    if 'matrix' in node:
        if any(k in node for k in ('translation','rotation','scale')):raise FormatError('Ambiguous glTF transform')
        values=node['matrix']
        if len(values)!=16:raise FormatError('Invalid node matrix')
        out=[values[i:i+4] for i in range(0,16,4)]
    else:
        t=node.get('translation',[0,0,0]);r=node.get('rotation',[0,0,0,1]);s=node.get('scale',[1,1,1])
        if len(t)!=3 or len(r)!=4 or len(s)!=3:raise FormatError('Invalid glTF transform')
        if abs(sum(x*x for x in r)-1)>.0001:raise FormatError('Invalid glTF quaternion')
        scale=[[s[0],0,0,0],[0,s[1],0,0],[0,0,s[2],0],[0,0,0,1]]
        out=ninja.mul(ninja.mul(scale,ninja.quaternion(*r)),ninja.translation(*t))
    if any(not isinstance(v,(int,float)) or not math.isfinite(v) for row in out for v in row):raise FormatError('Nonfinite scene transform')
    if any(abs(out[i][3])>1e-6 for i in range(3)) or abs(out[3][3]-1)>1e-6:raise FormatError('Non-affine scene transform')
    return out


def owned_nodes(doc):
    nodes=doc.get('nodes',[]);owned={};manifest=None;seen=set()
    selected=doc.get('scene',0);scenes=doc.get('scenes',[])
    if type(selected) is not int or not 0<=selected<len(scenes):raise FormatError('Invalid active glTF scene')
    stack=[(i,ninja.identity(),None,0) for i in reversed(scenes[selected].get('nodes',[]))]
    while stack:
        index,parent,owner,depth=stack.pop()
        if type(index) is not int or not 0<=index<len(nodes) or index in seen or depth>256:raise FormatError('Cyclic, shared or invalid glTF node tree')
        seen.add(index);node=nodes[index]
        if set(node.get('extensions',{}))=={'KHR_lights_punctual'} and 'mesh' not in node and not node.get('children'):continue   # scene light (scene_lighting)
        if ('skin' in node and not is_motion_rig(node)) or 'weights' in node or node.get('extensions'):raise FormatError('Scene node features changed')
        world=ninja.mul(matrix(node),parent);extras=node.get('extras',{})
        if not isinstance(extras,dict):raise FormatError('Scene node metadata was removed')
        if 'caelum_scene' in extras:
            if manifest is not None:raise FormatError('Multiple scene provenance records')
            manifest=extras['caelum_scene']
        ident=extras.get('id')
        if ident is not None:
            if not isinstance(ident,str) or ident in owned:raise FormatError('Duplicate scene part identifiers')
            owned[ident]={'node':node,'world':world,'parent':owner};owner=ident
        if 'mesh' in node and ident is None:raise FormatError('A mesh has no scene ownership identifier')
        for child in reversed(node.get('children',[])):stack.append((child,world,owner,depth+1))
    if len(seen)!=len(nodes) or len(scenes)!=1:raise FormatError('Unowned nodes or extra glTF scenes were added')
    meshes={r['node']['mesh'] for r in owned.values() if 'mesh' in r['node']}
    if meshes!=set(range(len(doc.get('meshes',[])))):raise FormatError('Unowned scene meshes were added')
    if not isinstance(manifest,dict):raise FormatError('Scene provenance is missing; export from Blender with Custom Properties enabled')
    return owned,manifest


def material_slot(material):
    extras=material.get('extras',{})
    if 'caelum_texture_index' in extras:
        index=extras['caelum_texture_index']
        if type(index) is int and index==-1:return None
        if index is not None and (type(index) is not int or index<0):raise FormatError('Invalid texture ownership')
        return index
    # Compatibility with 0.6.35 exports, cross-checked against source geometry.
    name=material.get('name','')
    if name=='untextured':return None
    if name.startswith('texture_') and name[8:].isdigit():return int(name[8:])
    raise FormatError('Texture ownership is missing; keep material custom properties')


def material_signature(doc,material):
    pbr=material.get('pbrMetallicRoughness',{})
    if any(k in material for k in ('normalTexture','occlusionTexture','emissiveTexture')) or material.get('extensions') or pbr.get('metallicRoughnessTexture'):
        raise FormatError('Only base-color texture image edits are supported')
    texture=pbr.get('baseColorTexture');sampler={}
    if texture:
        if texture.get('texCoord',0)!=0 or texture.get('extensions'):raise FormatError('Texture coordinate transforms cannot be imported yet')
        tex=doc['textures'][texture['index']]
        if tex.get('extensions'):raise FormatError('Unsupported scene texture extension')
        sampler=doc.get('samplers',[])[tex['sampler']] if 'sampler' in tex else {}
    return (material.get('doubleSided',False),material.get('alphaMode','OPAQUE'),material.get('alphaCutoff',.5),
            tuple(pbr.get('baseColorFactor',[1]*4)),pbr.get('metallicFactor',1),pbr.get('roughnessFactor',1),
            tuple(material.get('emissiveFactor',[0]*3)),bool(texture),sampler.get('wrapS',10497),sampler.get('wrapT',10497))


def allowed_signatures(base,stocks,matches):
    """For a material of the file, the settings it may have. A texture the game draws with several wraps has a material
    per wrap (model_export.split_wraps), told apart by name. A file exported before that has one, whose wrap was picked
    per axis from the same ones."""
    signatures={m.get('name'):material_signature(base,m) for m in stocks}
    if len(stocks)==1 or set(signatures)<={m.get('name') for m in matches}:
        return lambda match:{signatures[match.get('name')]} if match.get('name') in signatures else set(signatures.values())
    either={(*sig[:-2],s[-2],t[-1]) for sig in signatures.values() for s in signatures.values() for t in signatures.values()}
    return lambda match:either


def triangles(doc,accessor,record,identities=False):
    node=record['node'];out=defaultdict(list)
    if 'mesh' not in node:return out
    mesh=doc['meshes'][node['mesh']];world=record['world']
    for primitive in mesh['primitives']:
        if primitive.get('mode',4)!=4 or primitive.get('targets') or primitive.get('extensions'):raise FormatError('Only unchanged triangle meshes can be imported')
        material=doc['materials'][primitive['material']];slot=material_slot(material)
        a=primitive['attributes']
        for attribute,widths in (('POSITION',('VEC3',)),('NORMAL',('VEC3',)),('TEXCOORD_0',('VEC2',)),('COLOR_0',('VEC3','VEC4'))):
            if attribute in a:
                index=a[attribute]
                if type(index) is not int or not 0<=index<len(doc['accessors']) or doc['accessors'][index]['type'] not in widths:raise FormatError('Invalid scene vertex attribute')
        positions=accessor(a['POSITION']);nrm=accessor(a['NORMAL']) if 'NORMAL' in a else None
        key=colour_key(doc,accessor,a)
        if key not in (None,'COLOR_0') and doc['accessors'][a[key]]['type'] not in ('VEC3','VEC4'):raise FormatError('Invalid scene vertex attribute')
        uv=accessor(a['TEXCOORD_0']) if 'TEXCOORD_0' in a else None;color=accessor(a[key]) if key else None
        ids=None
        if identities:
            from .scene_surface import ATTRIBUTE
            entry=doc['accessors'][a[ATTRIBUTE]] if ATTRIBUTE in a else {}
            if entry.get('type')!='SCALAR' or entry.get('componentType')!=5126 or entry.get('normalized'):raise FormatError('Native vertex identities missing; export Blender Attributes and Custom Properties')
            ids=accessor(a[ATTRIBUTE])
            if len(ids)!=len(positions):raise FormatError('Native vertex identity count changed')
        if any(len(values)!=len(positions) for values in (nrm,uv,color) if values is not None):raise FormatError('Mismatched vertex attributes')
        indices=[v[0] for v in accessor(primitive['indices'])] if 'indices' in primitive else list(range(len(positions)))
        if len(indices)%3 or len(indices)>1500000 or any(type(i) is not int or not 0<=i<len(positions) for i in indices):raise FormatError('Invalid scene triangle indices')
        corners=[]
        per_vertex=rig_vertex_matrices(doc,accessor,node,primitive) if is_motion_rig(node) else None
        for i in indices:
            here=per_vertex[i] if per_vertex is not None else world
            p=ninja.point(here,positions[i]);normal=ninja.vector(here,nrm[i]) if nrm else (0,0,0)
            length=math.sqrt(sum(v*v for v in normal)) or 1
            attributes=(int(nrm is not None),*(v/length for v in normal),int(uv is not None),*(uv[i] if uv else (0,0)),
                        int(color is not None),*(tuple(color[i])+((1,) if len(color[i])==3 else ()) if color else (1,1,1,1)))
            if ids is not None:attributes+=tuple(ids[i])
            if not all(math.isfinite(v) for v in (*p,*attributes)):raise FormatError('Nonfinite scene geometry')
            corners.append((tuple(v/20 for v in p),attributes))
        out[slot].extend(tuple(corners[i:i+3]) for i in range(0,len(corners),3))
    return out


def srgb(value):
    return value*12.92 if value<=.0031308 else 1.055*value**(1/2.4)-.055


def same_triangle(actual,expected):
    for rotation in range(3):
        valid=True
        for j in range(3):
            p,a=actual[(rotation+j)%3];q,b=expected[j]
            if max(abs(x-y) for x,y in zip(p,q))>interchange.POSITION_TOLERANCE:valid=False;break
            # Normals may be omitted for texture-only exchange: the exact native
            # normals are retained. Explicit provided normals must still match.
            if b[0] and a[0] and max(abs(x-y) for x,y in zip(a[1:4],b[1:4]))>.001:valid=False;break
            if b[4] and (not a[4] or max(abs(x-y) for x,y in zip(a[5:7],b[5:7]))>.0001):valid=False;break
            if not b[4] and any(abs(v)>.0001 for v in a[5:7]):valid=False;break
            if not b[7]:
                if a[7] and any(abs(v-1)>.0001 for v in a[8:12]):valid=False;break
            elif not a[7]:
                if any(abs(v-1)>.0001 for v in b[8:12]):valid=False;break
            else:
                # Blender's importer stores colors as BYTE_COLOR in sRGB even
                # for float glTF colors. Permit one code of that quantization;
                # retain the exact native colors instead of writing it back.
                if any(not 0<=x<=1 or abs(srgb(x)-srgb(y))>1/255+.00001 for x,y in zip(a[8:11],b[8:11])) or abs(a[11]-b[11])>.0001:valid=False;break
        if valid:return True
    return False


def recalculated(doc,record):
    """Whether the Blender Material Fix Script recalculated this mesh's normals (its mesh custom property)."""
    node=record['node']
    return 'mesh' in node and bool((doc['meshes'][node['mesh']].get('extras') or {}).get('caelum_normals'))


def restore_facing(shapes,stock_shapes,identities=False):
    """The Material Fix Script turns faces and replaces their normals for a clean look in Blender; neither is an edit.
    Each triangle gets back the winding and normals of the native triangle it came from: the one with the same vertex
    ids, else the same corners. A triangle without one is left as it is, for the comparison to judge."""
    tolerance=interchange.POSITION_TOLERANCE;cell=tolerance*4;out={}
    for slot,mine in shapes.items():
        by=defaultdict(list);stock=stock_shapes.get(slot,[]);used=set()
        def cells(t):return tuple(int(sum(c[0][i] for c in t)/3//cell) for i in range(3))
        def ids(t):return tuple(sorted(c[1][-1] for c in t))
        for n,t in enumerate(stock):by[ids(t) if identities else cells(t)].append(n)
        def match(a,b):
            """b's corner order in a's corners, or None"""
            for order in ((0,1,2),(1,2,0),(2,0,1),(0,2,1),(2,1,0),(1,0,2)):
                pairs=[(a[i],q) for i,q in zip(order,b)]
                if identities:
                    if all(p[1][-1]==q[1][-1] for p,q in pairs):return pairs
                elif all(max(abs(x-y) for x,y in zip(p[0],q[0]))<=tolerance and
                         max(abs(x-y) for x,y in zip(p[1][4:7],q[1][4:7]))<=.0001 for p,q in pairs):return pairs
        rows=[]
        for t in mine:
            if identities:near=by.get(ids(t),())
            else:
                k=cells(t);near=[n for x in (-1,0,1) for y in (-1,0,1) for z in (-1,0,1) for n in by.get((k[0]+x,k[1]+y,k[2]+z),())]
            found=None
            for n in near:
                if n in used:continue
                found=match(t,stock[n])
                if found:used.add(n);break
            rows.append(tuple((p[0],q[1][:4]+p[1][4:]) for p,q in found) if found else t)
        out[slot]=rows
    return out


def same_triangles(actual,expected):
    # Blender can merge a native front/back duplicate into one double-sided face.
    # Only orientations already present in the source are accepted, at most once.
    groups={};grid=defaultdict(list);cell=interchange.POSITION_TOLERANCE*4
    def key(t):return tuple(int(sum(c[0][i] for c in t)/3//cell) for i in range(3))
    for triangle in expected:
        k=tuple(sorted(triangle))
        if k not in groups:
            group=[];groups[k]=group;grid[key(triangle)].append(group)
        groups[k].append([triangle,False])
    for triangle in actual:
        k=key(triangle);found=False;candidates=0
        for x in (-1,0,1):
            for y in (-1,0,1):
                for z in (-1,0,1):
                    for group in grid.get((k[0]+x,k[1]+y,k[2]+z),()):
                        candidates+=1
                        if candidates>2048:raise FormatError('Overlapping scene geometry exceeds validation limits')
                        for row in group:
                            if not row[1] and same_triangle(triangle,row[0]):row[1]=True;found=True;break
                        if found:break
                    if found:break
                if found:break
            if found:break
        if not found:return False
    return all(any(row[1] for row in group) for group in groups.values())


def plan(report,asset_id,data,reader=None):
    """Return a fully validated, prepared scene change set; mutate no project."""
    try:return _plan(report,asset_id,data,reader or Reader(report))
    except FormatError:raise
    except (KeyError,IndexError,TypeError,ValueError,AttributeError,OverflowError,struct.error,RecursionError) as error:
        raise FormatError('Malformed or unsupported scene GLB: '+str(error)[:150]) from error


def _plan(report,asset_id,data,reader):
    if type(asset_id) is not int or not 0<=asset_id<len(report['assets']):raise FormatError('Invalid scene asset')
    asset=report['assets'][asset_id]
    if asset['kind']!='Scene render/set REL' or asset['depth']!=0:raise FormatError('Select a top-level scene render REL')
    doc,accessor,picture=parse(data);accessor=lru_cache(None)(accessor)
    if 'caelum_collision' in doc.get('extras',{}) or 'caelum_collision_edit' in doc.get('extras',{}):raise FormatError('This is a collision-only GLB from an older Modkit: export the whole scene with Export glTF… and import that')
    owned,manifest=owned_nodes(doc)
    source=reader.read(asset_id)
    if manifest.get('schema')!=1 or manifest.get('source')!=asset['name'] or manifest.get('sha256')!=sha(source):raise FormatError('Scene GLB does not match the selected source file')
    if 'locator' in manifest and manifest['locator']!=asset['locator']:raise FormatError('Scene GLB locator does not match the selected asset')
    if 'disc_identity' in manifest and any(manifest['disc_identity'].get(k)!=report['identity'].get(k) for k in ('disc_id','revision','fst_sha256')):raise FormatError('Scene GLB was exported from a different disc')
    banks,positional=models.candidate_banks(report['assets'],asset)
    sources=[(b['name'],reader.read(b['id'])) for b in banks]
    versions={b['id']:sha(raw) for b,(_,raw) in zip(banks,sources)}
    declared=manifest.get('texture_sources')
    expected_sources=[{'name':name,'sha256':sha(raw)} for name,raw in sources]
    if declared is not None and declared!=expected_sources:raise FormatError('Texture banks changed since this scene was exported; re-export before importing')
    if declared is None and any(str(b['id']) in reader.edits for b in banks):raise FormatError('Older GLB has no texture version data; re-export the current scene')
    scene=scene_parts.Scene(source,asset['name'],sources,positional)
    mode=manifest.get('pass');ids=manifest.get('instances')
    if type(mode) is not int or mode not in (0,1) or not isinstance(ids,list) or not ids or len(ids)!=len(set(ids)):raise FormatError('Invalid scene selection metadata')
    selected=set(ids);scope=None
    if selected!=set(p['id'] for p in scene.selected(pass_mode=mode)):
        scope=next((s['id'] for s in scene.catalog['sections'] if selected==set(p['id'] for p in scene.selected(s['id'],mode))),None)
        if scope is None:
            if len(ids)!=1 or not any(p['id']==ids[0] for p in scene.catalog['instances']):raise FormatError('Scene selection differs from the exported source')
            scope=ids[0]
    surface=manifest.get('surface_schema')
    if surface is not None and (type(surface) is not int or surface!=1):raise FormatError('Unsupported native surface exchange version')
    positions=manifest.get('position_schema')
    if positions is not None and (type(positions) is not int or positions!=1 or not surface):raise FormatError('Unsupported render position exchange version')
    normals=manifest.get('normal_schema')
    if normals is not None and (type(normals) is not int or normals!=1 or not surface):raise FormatError('Unsupported render normal exchange version')
    exchange=None
    golden,info=scene.export(scope,mode,surface=bool(surface),positions=bool(positions),normals=bool(normals));base,base_accessor,base_picture=parse(golden);base_accessor=lru_cache(None)(base_accessor)
    if surface:
        from .scene_surface import Exchange
        exchange=Exchange(source,asset['name'],scene.surface_data,positions=bool(positions),stock=reader.read(asset_id,False) if positions or normals else None,normals=bool(normals))
    base_owned,_=owned_nodes(base)
    if set(owned)!=set(base_owned):raise FormatError('Scene sections or instances were added, removed or lost their identifiers')
    for ident,reference in base_owned.items():
        mine=owned[ident]
        if mine['parent']!=reference['parent']:raise FormatError('Scene hierarchy changed')
        for key,value in reference['node']['extras'].items():
            if mine['node']['extras'].get(key)!=value:raise FormatError('Scene source metadata changed: '+ident)
        if any(abs(mine['world'][i][j]-reference['world'][i][j])>(.002 if i==3 else .00001) for i in range(4) for j in range(4)):raise FormatError('Scene placement or transforms changed; native placement editing is not supported')
        shapes=triangles(doc,accessor,mine,bool(surface));stock_shapes=triangles(base,base_accessor,reference,bool(surface))
        if recalculated(doc,mine):shapes=restore_facing(shapes,stock_shapes,bool(surface))
        if exchange:exchange.compare(shapes,stock_shapes,reference['world'])
        elif set(shapes)!=set(stock_shapes) or any(not same_triangles(shapes[k],stock_shapes[k]) for k in shapes):raise FormatError('Scene geometry changed; export with UV/color reimport enabled to edit surfaces')
    native,surface_changes,shared_users=exchange.finish() if exchange else (source,[],[])
    materials=defaultdict(list)
    for material in doc.get('materials',[]):materials[material_slot(material)].append(material)
    changes=[];unchanged=0;new_images={};updates={}
    stock_materials=defaultdict(list)
    for material in base['materials']:stock_materials[material_slot(material)].append(material)
    for slot,stocks in stock_materials.items():
        material=stocks[0];matches=materials.pop(slot,[])
        allowed=allowed_signatures(base,stocks,matches)
        if not matches:raise FormatError('A scene material was removed')
        images=[]
        reference_texture=material.get('pbrMetallicRoughness',{}).get('baseColorTexture')
        reference=base_picture(reference_texture['index']) if reference_texture else None
        for match in matches:
            if material_signature(doc,match) not in allowed(match):raise FormatError('Scene material settings changed; only image pixels can be imported')
            if reference is not None:
                texture=match['pbrMetallicRoughness']['baseColorTexture']['index'];entry=doc['images'][doc['textures'][texture]['source']]
                view=doc['bufferViews'][entry['bufferView']];json_size=struct.unpack_from('<I',data,12)[0];start=28+json_size+view.get('byteOffset',0)
                from PIL import Image
                try:
                    image=Image.open(io.BytesIO(data[start:start+view['byteLength']]))
                    if image.format!='PNG' or image.size!=reference.size:raise FormatError('Scene texture dimensions changed')
                    images.append(image.convert('RGBA'))
                except OSError as error:raise FormatError('Invalid embedded scene PNG') from error
        if not images:continue
        image=images[0]
        if any(other.tobytes()!=image.tobytes() for other in images[1:]):raise FormatError('One source texture has conflicting edited materials')
        if image.tobytes()==reference.tobytes():unchanged+=1;continue
        label,index=info['sources'][slot].rsplit('#',1);index=int(index)
        targets=[b for b in banks if b['name']==label]
        if len(targets)!=1:raise FormatError('Ambiguous scene texture bank')
        bank=targets[0];stock=reader.read(bank['id'],False)
        replacement=textures.replacement_name(stock,index)
        if replacement in new_images and new_images[replacement]!=image.tobytes():raise FormatError('Identical source texture content has conflicting edits')
        new_images[replacement]=image.tobytes()
        users=[a['name'] for a in report['assets'] if a['kind']=='Scene render/set REL' and any(b['id']==bank['id'] for b in models.candidate_banks(report['assets'],a)[0])]
        changes.append({'bank':bank['id'],'index':index,'name':label,'image':image,'users':users,'replacement':replacement})
    if materials:raise FormatError('Scene materials were added')
    with tempfile.TemporaryDirectory(prefix='caelum_scene_import_') as folder:
        path=Path(folder)/'texture.png'
        for change in changes:
            bank=change['bank'];change['image'].save(path)
            updates[bank]=textures.import_png(updates.get(bank,reader.read(bank)),change['index'],path)
    return {'asset':asset_id,'target':asset['name'],'source_sha256':sha(source),'bank_versions':versions,
            'changes':changes,'updates':updates,'snapshots':dict(reader.roots),'unchanged_textures':unchanged,
            'surface_changes':surface_changes,'shared_users':shared_users,'native_update':native if surface_changes else None}


def apply(project,import_plan):
    """Publish prepared native scene and banks as one history checkpoint."""
    count=len(import_plan['changes'])+len(import_plan.get('surface_changes',[]))
    if not count:return 0
    reader=Reader(project.report,project)
    if sha(reader.read(import_plan['asset']))!=import_plan['source_sha256']:raise FormatError('Scene source changed while import was being reviewed')
    for bank,version in import_plan['bank_versions'].items():
        if sha(reader.read(bank))!=version:raise FormatError('Project textures changed while import was being reviewed; import again')
    if project.state['cursor']+1>=10000:raise FormatError('Project history limit reached')
    edits=dict(project.edits);stock=dict(project.state['stock'])
    if import_plan.get('native_update') is not None:
        from .scene_surface import validate_native
        asset=project.report['assets'][import_plan['asset']]
        if not project.scene_file(asset):raise FormatError('Unsupported native scene target')
        original=reader.read(asset['id'],False)
        native=validate_native(original,import_plan['native_update'],asset['name'])
        if native==original:edits.pop(str(asset['id']),None)
        else:edits[str(asset['id'])]=project.store(native)
    for bank,data in import_plan['updates'].items():
        project.bank_asset(bank)
        if bank not in import_plan['bank_versions']:raise FormatError('Unreviewed scene texture bank')
        edits[str(bank)]=project.store(data)
    for root,data in import_plan['snapshots'].items():
        if sha(data)!=project.report['assets'][root]['sha256']:raise FormatError('Invalid scene stock snapshot')
        stock[str(root)]=project.store(data)
    before=copy.deepcopy(project.state)
    try:project.state['stock']=stock;project.change(edits)
    except Exception:project.state=before;raise
    return count
