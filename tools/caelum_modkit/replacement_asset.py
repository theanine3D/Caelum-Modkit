"""Blender static replacement IR, independent of stock vertices/material slots.

Retains arbitrary new materials, images and instance transforms for the native
resource builder. It does not yet publish native game replacements. Skinned
adapters and collision flags/derived-cache rebuilding remain separate work.
"""
from dataclasses import dataclass
import io,math,struct

from . import scene_import,ninja_reader as ninja,gx_replacement as gx
from .formats import FormatError

MAX_IMAGE_BYTES=128<<20


@dataclass(frozen=True)
class Image:
    name:str
    width:int
    height:int
    rgba:bytes


@dataclass(frozen=True)
class Mesh:
    node:int
    name:str
    matrix:tuple
    material:int|None
    vertices:tuple
    indices:tuple
    bones:tuple=()     # skinned GLBs (read_glb skinned=True): per vertex, the name of its strongest joint's node


@dataclass(frozen=True)
class Asset:
    meshes:tuple
    materials:tuple
    textures:tuple
    samplers:tuple
    images:tuple
    document:dict
    source:bytes


def read_glb(data,skinned=False):
    """Read an ordinary Blender GLB; no Caelum extras/vertex IDs are required.

    Vertices and matrix translations become native units (20 per metre).
    Full affine node matrices, authored material settings and the image/sampler
    graph remain explicit; later conversion must not silently discard features.
    skinned: also take skinned meshes (an animated prop on its exported skeleton, prop_rig): each vertex is posed at
    the file's rest pose as glTF skinning defines it (sum of weight x vertex x inverse bind x joint world; the mesh
    node's own transform is not used), in game units with an identity matrix, and Mesh.bones names its strongest
    joint per vertex.
    """
    from . import units
    original=bytes(data);data=units.normalize_metres(data)   # files of every age at the 20 game units per metre used below (units.py)
    doc,accessor,_=scene_import.parse(data,replacement=True,skinned=skinned)
    if skinned:
        from . import bone_names
        bone_names.to_numbered(doc)
    selected=doc.get('scene',0);scenes=doc.get('scenes',[]);nodes=doc.get('nodes',[])
    if type(selected) is not int or not 0<=selected<len(scenes) or not isinstance(scenes[selected],dict):
        raise FormatError('Replacement has no valid active glTF scene')
    roots=scenes[selected].get('nodes',[])
    if not isinstance(roots,list):raise FormatError('Invalid replacement root nodes')
    stack=[(i,ninja.identity(),0) for i in reversed(roots)];seen=set();meshes=[];triangles=0;worlds={};skinned_nodes=[]
    def values(attrs,key,width,count,default):
        if key not in attrs:return [default]*count
        result=accessor(attrs[key])
        if len(result)!=count or any(len(v)!=width or any(type(x) not in (int,float) or not math.isfinite(x) for x in v) for v in result):
            raise FormatError('Invalid replacement '+key+' accessor')
        return result
    while stack:
        index,parent,depth=stack.pop()
        if type(index) is not int or not 0<=index<len(nodes) or index in seen or depth>256:
            raise FormatError('Cyclic, shared or invalid replacement node tree')
        seen.add(index);node=nodes[index]
        if set(node.get('extensions',{}))=={'KHR_lights_punctual'} and 'mesh' not in node:continue   # lights: Import Scene Lighting
        rig=scene_import.is_motion_rig(node)   # a scene export's native motion rig: read as its static rest mesh
        if (('skin' in node) and not skinned and not rig) or 'weights' in node or node.get('extensions'):raise FormatError('Unsupported static replacement node features')
        world=ninja.mul(scene_import.matrix(node),parent);children=node.get('children',[]);worlds[index]=world
        if not isinstance(children,list):raise FormatError('Invalid replacement node children')
        stack.extend((i,world,depth+1) for i in reversed(children))
        if 'mesh' not in node:continue
        if 'skin' in node and not rig:
            skinned_nodes.append(index);continue
        matrix=tuple(tuple(v*20 if r==3 and c<3 else v for c,v in enumerate(row)) for r,row in enumerate(world))
        for primitive in doc['meshes'][node['mesh']]['primitives']:
            if primitive.get('mode',4)!=4 or primitive.get('targets') or primitive.get('extensions'):
                raise FormatError('Static replacement requires triangle primitives without morph targets/extensions')
            attrs=primitive['attributes']
            if 'POSITION' not in attrs:raise FormatError('Replacement primitive has no positions')
            positions=accessor(attrs['POSITION']);count=len(positions)
            if any(len(p)!=3 for p in positions):raise FormatError('Replacement positions must be VEC3')
            normals=values(attrs,'NORMAL',3,count,None);uvs=values(attrs,'TEXCOORD_0',2,count,(0.,0.))
            key=scene_import.colour_key(doc,accessor,attrs)   # COLOR_0, or COLOR_1 after Blender's white stand-in
            colors=accessor(attrs[key]) if key else [(1.,1.,1.,1.)]*count
            if len(colors)!=count:raise FormatError('Replacement vertex color count differs')
            if rig:   # skinned rest pose (scene_import.rig_vertex_matrices) in scene space; the mesh then has no matrix
                posed=scene_import.rig_vertex_matrices(doc,accessor,node,primitive)
                positions=[ninja.point(m,p) for m,p in zip(posed,positions)]
                normals=[None if n is None else ninja.vector(m,n) for m,n in zip(posed,normals)]
                matrix=tuple(tuple(1.0 if r==c else 0.0 for c in range(4)) for r in range(4))
            vertices=[]
            for position,normal,uv,color in zip(positions,normals,uvs,colors):
                position=tuple(v*20 for v in position);gx.floats(position,3,'position')
                if len(color) not in (3,4) or any(type(v) not in (float,int) or not math.isfinite(v) or not 0<=v<=1 for v in color):
                    raise FormatError('Replacement colors must be RGB/RGBA between zero and one')
                color=tuple(round(v*255) for v in color)+( (255,) if len(color)==3 else ())
                vertices.append(gx.Vertex(position,tuple(normal) if normal is not None else None,tuple(uv),color))
            indices=accessor(primitive['indices']) if 'indices' in primitive else [(i,) for i in range(count)]
            if any(len(i)!=1 or type(i[0]) is not int or not 0<=i[0]<count for i in indices):raise FormatError('Invalid replacement triangle index')
            indices=tuple(i[0] for i in indices)
            if len(indices)%3:raise FormatError('Incomplete replacement triangle')
            triangles+=len(indices)//3
            if triangles>gx.MAX_TRIANGLES:raise FormatError('Static replacement exceeds prototype triangle budget')
            # Preserve the glTF material reference, including a default/no-material
            # primitive. New names/counts are not compared to a stock export.
            meshes.append(Mesh(index,str(node.get('name','mesh_'+str(index))),matrix,primitive.get('material'),tuple(vertices),indices))
    for index in skinned_nodes:
        triangles=_skinned_meshes(doc,accessor,nodes,index,worlds,meshes,values,triangles)
    from PIL import Image as PillowImage
    images=[];decoded=0;blob_start=28+struct.unpack_from('<I',data,12)[0]
    for index,entry in enumerate(doc.get('images',[])):
        view=doc['bufferViews'][entry['bufferView']];start=blob_start+view.get('byteOffset',0)
        try:
            with PillowImage.open(io.BytesIO(data[start:start+view['byteLength']])) as image:
                if image.format not in ('PNG','JPEG') or not 0<image.width<=4096 or not 0<image.height<=4096:
                    raise FormatError('Replacement texture exceeds image dimension/format budget')
                decoded+=image.width*image.height*4
                if decoded>MAX_IMAGE_BYTES:raise FormatError('Replacement images exceed decoded memory budget')
                images.append(Image(str(entry.get('name','image_'+str(index))),image.width,image.height,image.convert('RGBA').tobytes()))
        except (OSError,PillowImage.DecompressionBombError) as error:raise FormatError('Invalid replacement image') from error
    return Asset(tuple(meshes),tuple(doc.get('materials',[])),tuple(doc.get('textures',[])),tuple(doc.get('samplers',[])),tuple(images),doc,original)


def _skinned_meshes(doc,accessor,nodes,index,worlds,meshes,values,triangles):
    """Mesh entries of one skinned mesh node at the file's rest pose (read_glb skinned=True); returns the triangle total."""
    node=nodes[index];skins=doc.get('skins',[])
    if type(node['skin']) is not int or not 0<=node['skin']<len(skins):raise FormatError('Invalid replacement skin')
    skin=skins[node['skin']];joints=skin.get('joints',[])
    if not isinstance(joints,list) or not joints or any(type(j) is not int or j not in worlds for j in joints):
        raise FormatError("The skin's joints must be nodes of the active scene")
    if 'inverseBindMatrices' in skin:
        binds=accessor(skin['inverseBindMatrices'])
        if len(binds)!=len(joints) or any(len(m)!=16 for m in binds):raise FormatError('Invalid replacement inverse bind matrices')
        binds=[[list(m[i:i+4]) for i in range(0,16,4)] for m in binds]
    else:binds=[ninja.identity() for _ in joints]
    skinning=[ninja.mul(bind,worlds[j]) for bind,j in zip(binds,joints)]   # row vectors: v x inverse bind x joint world
    names=[str(nodes[j].get('name','')) for j in joints]
    def weights_of(attrs,key,count):
        found=accessor(attrs[key]);entry=doc['accessors'][attrs[key]]
        scale={5121:255.,5123:65535.}.get(entry.get('componentType'),1.)
        return [tuple(w/scale for w in v) for v in found] if len(found)==count else None
    for primitive in doc['meshes'][node['mesh']]['primitives']:
        if primitive.get('mode',4)!=4 or primitive.get('targets') or primitive.get('extensions'):
            raise FormatError('Replacement requires triangle primitives without morph targets/extensions')
        attrs=primitive['attributes']
        if 'POSITION' not in attrs or 'JOINTS_0' not in attrs or 'WEIGHTS_0' not in attrs:
            raise FormatError('A skinned replacement primitive needs positions, JOINTS_0 and WEIGHTS_0')
        positions=accessor(attrs['POSITION']);count=len(positions)
        normals=values(attrs,'NORMAL',3,count,None);uvs=values(attrs,'TEXCOORD_0',2,count,(0.,0.))
        key=scene_import.colour_key(doc,accessor,attrs)
        colors=accessor(attrs[key]) if key else [(1.,1.,1.,1.)]*count
        if len(colors)!=count:raise FormatError('Replacement vertex color count differs')
        influences=[[] for _ in range(count)];s=0
        while f'JOINTS_{s}' in attrs and f'WEIGHTS_{s}' in attrs:
            js=accessor(attrs[f'JOINTS_{s}']);ws=weights_of(attrs,f'WEIGHTS_{s}',count)
            if len(js)!=count or ws is None:raise FormatError('Invalid replacement joint / weight accessor')
            for v,(jv,wv) in enumerate(zip(js,ws)):
                for j,w in zip(jv,wv):
                    if w>0:
                        if type(j) is not int or not 0<=j<len(joints):raise FormatError('Replacement joint index outside the skin')
                        influences[v].append((j,float(w)))
            s+=1
        vertices=[];bones=[]
        for position,normal,uv,color,influence in zip(positions,normals,uvs,colors,influences):
            total=sum(w for _,w in influence)
            if not influence or total<=0:raise FormatError('A skinned replacement vertex has no joint weight')
            p=[0.,0.,0.];n=[0.,0.,0.]
            for j,w in influence:
                q=ninja.point(skinning[j],position);p=[a+w/total*b for a,b in zip(p,q)]
                if normal is not None:
                    r=ninja.vector(skinning[j],normal);n=[a+w/total*b for a,b in zip(n,r)]
            position=tuple(v*20 for v in p);gx.floats(position,3,'position')
            length=math.hypot(*n) if normal is not None else 0
            if len(color) not in (3,4) or any(type(v) not in (float,int) or not math.isfinite(v) or not 0<=v<=1 for v in color):
                raise FormatError('Replacement colors must be RGB/RGBA between zero and one')
            color=tuple(round(v*255) for v in color)+((255,) if len(color)==3 else ())
            vertices.append(gx.Vertex(position,tuple(c/length for c in n) if length else None,tuple(uv),color))
            bones.append(names[max(influence,key=lambda x:x[1])[0]])
        indices=accessor(primitive['indices']) if 'indices' in primitive else [(i,) for i in range(count)]
        if any(len(i)!=1 or type(i[0]) is not int or not 0<=i[0]<count for i in indices):raise FormatError('Invalid replacement triangle index')
        indices=tuple(i[0] for i in indices)
        if len(indices)%3:raise FormatError('Incomplete replacement triangle')
        triangles+=len(indices)//3
        if triangles>gx.MAX_TRIANGLES:raise FormatError('Replacement exceeds the triangle budget')
        meshes.append(Mesh(index,str(node.get('name','mesh_'+str(index))),tuple(tuple(r) for r in ninja.identity()),
                           primitive.get('material'),tuple(vertices),indices,tuple(bones)))
    return triangles


def compile_gx(asset,materials,source=b'',uv_array=False,indexed=False):
    """Bake Blender instances/placements into one new static GX model.

    `materials` maps every used glTF material index (or None) to a native Material
    prepared by the resource/material builder. Do not guess stock slots or drop
    new materials. This is geometry compilation, not native GVM/loader publication.
    indexed: the compact stock layout (gx_replacement.append_model_indexed), for size-bound models (items).
    """
    if indexed and uv_array:raise FormatError('Scrolling UVs are not supported in the compact layout')
    from .character_import import invert3
    if not isinstance(asset,Asset) or not isinstance(materials,dict):raise FormatError('Invalid replacement compilation input')
    primitives=[]
    for mesh in asset.meshes:
        if mesh.material not in materials:raise FormatError('Replacement material has no native resource binding')
        m=mesh.matrix;inv=invert3(m) if any(v.normal is not None for v in mesh.vertices) else None
        determinant=(m[0][0]*(m[1][1]*m[2][2]-m[1][2]*m[2][1])
                     -m[0][1]*(m[1][0]*m[2][2]-m[1][2]*m[2][0])
                     +m[0][2]*(m[1][0]*m[2][1]-m[1][1]*m[2][0]))
        vertices=[]
        for v in mesh.vertices:
            normal=v.normal
            if normal is not None:
                normal=tuple(sum(normal[k]*inv[j][k] for k in range(3)) for j in range(3))
                length=math.hypot(*normal)
                normal=tuple(x/length for x in normal) if length else (0.,0.,0.)
            vertices.append(gx.Vertex(ninja.point(m,v.position),normal,v.uv,v.color))
        indices=mesh.indices
        if determinant<0:indices=tuple(i for j in range(0,len(indices),3) for i in (indices[j],indices[j+2],indices[j+1]))
        primitives.append(gx.Primitive(tuple(vertices),indices,materials[mesh.material]))
    return gx.append_model_indexed(source,primitives) if indexed else gx.append_model(source,primitives,uv_array)
