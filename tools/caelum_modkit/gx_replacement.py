"""Arbitrary-topology GX model compiler for the Blender replacement backend.

Native contracts: 8038ABBC ninja_model.c (mesh tables), 8038A4F8
ninja_material.c (material lists), 8038A284/80389C7C ninja_matcmd.c
(vertex formats/descriptors), 80338378 gx_sdk.c (display list submission).
No source vertex IDs, old vertex/triangle counts or old attribute arrays are
needed. Loader allocation, GVM bindings and scene ownership are separate build
steps; this module alone is not an artist-facing replacement importer.
"""
from dataclasses import dataclass
import math,struct

from .formats import FormatError
from .scene_positions import radius_bytes

MAX_BYTES=64<<20
MAX_TRIANGLES=200000
# 8004D334 has u16 relocation deltas in words. Keep each direct display list
# below that gap, inserting unused pointer-anchor words between lists. These
# anchors are outside GPU lists; relocating them cannot alter vertex bytes.
DRAW_VERTICES=6000 # whole triangles, also below GXBegin's u16 vertex count.


@dataclass(frozen=True)
class Vertex:
    position:tuple
    normal:tuple|None=None
    uv:tuple=(0.,0.)
    color:tuple=(255,255,255,255)


@dataclass(frozen=True)
class Material:
    # Draw-state commands supplied by the material-conversion layer. Vertex
    # formats/descriptors and texture selectors are owned by this compiler.
    commands:tuple=()
    texture:int|None=None
    texture_flags:int=0
    translucent:bool=False


@dataclass(frozen=True)
class Primitive:
    vertices:tuple
    indices:tuple
    material:Material


@dataclass(frozen=True)
class Model:
    data:bytes
    offset:int
    pointers:tuple
    triangles:int
    meshes:int
    textures:tuple
    center:tuple
    radius:float


def floats(value,width,label):
    if not isinstance(value,(tuple,list)) or len(value)!=width or any(type(v) not in (int,float) or not math.isfinite(v) for v in value):
        raise FormatError('Invalid replacement '+label)
    try:
        raw=struct.pack('>'+'f'*width,*value)
        if any(not math.isfinite(v) for v in struct.unpack('>'+'f'*width,raw)):raise ValueError('overflow')
        return raw
    except (struct.error,OverflowError,ValueError) as error:raise FormatError('Replacement '+label+' exceeds native float range') from error


def material_commands(material,uv_array=False):
    if not isinstance(material,Material) or type(material.translucent) is not bool:raise FormatError('Invalid replacement material')
    if material.texture is not None and (not isinstance(material.texture,int) or isinstance(material.texture,bool) or not 0<=material.texture<=8191):
        raise FormatError('GX texture selector must fit its native 13-bit field')
    if type(material.texture_flags) is not int or not 0<=material.texture_flags<=0xffffffff or material.texture_flags&8191:
        raise FormatError('Invalid GX texture selector flags')
    commands=[]
    for entry in material.commands:
        if not isinstance(entry,(tuple,list)) or len(entry)!=2:raise FormatError('Invalid replacement material command')
        kind,value=entry
        if type(kind) is not int or kind not in (0,1,2,4,5,6,7,8,9,10) or type(value) is not int or not 0<=value<=0xffffffff:
            raise FormatError('Unsupported native replacement material command')
        if kind not in (0,1,8):commands.append((kind,value))
    # Direct F32 XYZ/normal/ST and RGBA8; independent of old arrays/indices.
    # uv_array: TEX0 as an index16 s16 array with 8 fraction bits, the stock scrolling format (0x58308)
    # that Mesh_OffsetUVArrays 801B37F8 shifts; otherwise direct F32 ST.
    commands.extend(((0,0x11400),(0,0x20400),(0,0x31a00),(0,0x58308 if uv_array else 0x51400),
                     (1,(1<<2)|(1<<4)|(1<<6)|((3 if uv_array else 1)<<10))))
    if material.texture is not None:commands.append((8,material.texture_flags|material.texture))
    if len(commands)>256:raise FormatError('Replacement material exceeds native command budget')
    return b''.join(struct.pack('>B3xI',kind,value) for kind,value in commands)


def append_model(source,primitives,uv_array=False):
    """Append a new GX model to a REL data body; return all new pointer slots.

    The caller rebuilds the REL relocation list with these slots and redirects
    the intended owner's model pointer. Source data is never modified. Source
    may be empty for a new resource; it must exclude any old REL trailer/list.
    Material groups may grow/shrink independently. Large primitives split into
    additional native meshes rather than overflowing the GPU vertex count.
    """
    if not isinstance(source,bytes) or len(source)>MAX_BYTES:raise FormatError('Invalid replacement source body')
    if not isinstance(primitives,(tuple,list)) or len(primitives)>65535:raise FormatError('Invalid replacement primitive list')
    out=bytearray(source or b'\0'*4);pointers=set();tables=[[],[]];used=[];textures=set();triangles=0
    def allocate(raw,alignment=4):
        padding=(-len(out))%alignment
        if len(out)+padding+len(raw)>MAX_BYTES:raise FormatError('Compiled replacement exceeds 64 MiB build budget')
        out.extend(b'\0'*padding);at=len(out);out.extend(raw);return at
    model=allocate(bytes(0x24));uv_slots={}
    if uv_array:
        # One TEX0 array for the whole model (801B3568 collects every TEX0/TEX1 array of a matching model).
        for primitive in primitives:
            for v in primitive.vertices:
                uv=floats(v.uv,2,'UV');q=tuple(round(x*256) for x in struct.unpack('>2f',uv))
                if any(not -32768<=x<=32767 for x in q):raise FormatError('Scrolling UVs must lie within +-127 texture repeats')
                uv_slots.setdefault(q,len(uv_slots))
        if not 0<len(uv_slots)<=60000:raise FormatError('Scrolling material needs 1 to 60,000 distinct UVs')
        data=allocate(b''.join(struct.pack('>hh',*q) for q in uv_slots),32)
        listing=allocate(struct.pack('>BBHII',5,4,len(uv_slots),0x38,data)+struct.pack('>I',len(uv_slots)*4)+bytes((0xFF,))+bytes(15))
        pointers.update((listing+8,model));struct.pack_into('>I',out,model,listing)
    for primitive in primitives:
        if not isinstance(primitive,Primitive):raise FormatError('Invalid replacement primitive')
        vertices,indices,material=primitive.vertices,primitive.indices,primitive.material
        if not isinstance(vertices,(tuple,list)) or not isinstance(indices,(tuple,list)) or len(indices)%3:
            raise FormatError('Replacement geometry must contain indexed triangles')
        if any(type(i) is not int or not 0<=i<len(vertices) for i in indices):raise FormatError('Replacement triangle index outside vertex buffer')
        triangles+=len(indices)//3
        if triangles>MAX_TRIANGLES:raise FormatError('Replacement exceeds the prototype triangle build budget')
        encoded={}
        for i in set(indices):
            v=vertices[i]
            if not isinstance(v,Vertex):raise FormatError('Invalid replacement vertex')
            position=floats(v.position,3,'position');normal=floats(v.normal,3,'normal') if v.normal is not None else None
            uv=floats(v.uv,2,'UV')
            if not isinstance(v.color,(tuple,list)) or len(v.color)!=4 or any(type(c) is not int or not 0<=c<=255 for c in v.color):
                raise FormatError('Replacement vertex color must contain four byte values')
            point=struct.unpack('>3f',position);used.append(point)
            tail=bytes(v.color)+(struct.pack('>H',uv_slots[tuple(round(x*256) for x in struct.unpack('>2f',uv))]) if uv_array else uv)
            encoded[i]=(position,normal,tail,point)
        commands=material_commands(material,uv_array)
        if not indices:continue
        command_at=allocate(commands)
        if material.texture is not None:textures.add(material.texture)
        for start in range(0,len(indices),DRAW_VERTICES):
            pointers.add(allocate(b'\0'*4))
            group=indices[start:start+DRAW_VERTICES];display=bytearray(struct.pack('>BH',0x90,len(group)))
            for j in range(0,len(group),3):
                corners=[encoded[i] for i in group[j:j+3]];a,b,c=[v[3] for v in corners]
                u=[b[k]-a[k] for k in range(3)];v=[c[k]-a[k] for k in range(3)]
                n=(u[1]*v[2]-u[2]*v[1],u[2]*v[0]-u[0]*v[2],u[0]*v[1]-u[1]*v[0]);length=math.hypot(*n)
                generated=floats(tuple(x/length for x in n) if length else (0.,0.,0.),3,'generated normal')
                for position,normal,tail,point in corners:display.extend(position+(normal if normal is not None else generated)+tail)
            display.extend(b'\0'*((-len(display))%32));at=allocate(display,32)
            tables[int(material.translucent)].append((command_at,len(commands)//8,at,len(display)))
    for pass_index,table in enumerate(tables):
        if len(table)>65535:raise FormatError('Replacement mesh count exceeds native u16 range')
        if not table:continue
        at=allocate(b''.join(struct.pack('>4I',*row) for row in table))
        for i in range(len(table)):pointers.update((at+i*16,at+i*16+8))
        field=model+8+pass_index*4;struct.pack_into('>I',out,field,at);pointers.add(field)
        struct.pack_into('>H',out,model+0x10+pass_index*2,len(table))
    center=tuple((min(p[i] for p in used)+max(p[i] for p in used))/2 for i in range(3)) if used else (0.,0.,0.)
    center=struct.unpack('>3f',floats(center,3,'bound center'))
    radius=radius_bytes(0,max((math.dist(center,p) for p in used),default=0))
    out[model+0x14:model+0x24]=struct.pack('>3f',*center)+radius
    return Model(bytes(out),model,tuple(sorted(pointers)),triangles,sum(map(len,tables)),tuple(sorted(textures)),center,struct.unpack('>f',radius)[0])


# ---- compact (indexed) models: the layout the stock item, prop and scene models use ----
# Disc scan 2026-11-11 (1,226 GJCM chunks): vertex formats 0x11400 position F32 XYZ, 0x22400 normal F32,
# 0x36a00 colour RGBA8, 0x58308 / 0x5830a TEX0 S16 ST with 8 / 10 fraction bits; arrays {attribute, stride, count,
# flags, data, size} with flags 0x41 / 0x42 / 0xa6 / 0x38 (position / normal / colour / TEX0); descriptors with
# index8 and index16 fields (0x828, 0xc3c, 0xcfc, ...); triangle strips (0x98) and lists (0x90). Each vertex is
# stored once per array and every corner is a few index bytes, so a model costs about a fifth of the direct
# layout (36 bytes per corner). Nothing here is new to the game's GX path.
ARRAY_FLAGS={1:(12,0x41),2:(12,0x42),3:(4,0xa6),5:(4,0x38)}   # NJ attribute: (stride, flags)
WHITE=(255,255,255,255)


def _strips(triangles):
    """Greedy strips over corner keys: ([strip corner lists], [left-over triangles]). A strip's triangle k is
    (s[k], s[k+1], s[k+2]) for even k and (s[k+1], s[k], s[k+2]) for odd k (ninja_reader.emit), so every
    triangle keeps its winding."""
    edges={}
    for t,(a,b,c) in enumerate(triangles):
        for e in ((a,b),(b,c),(c,a)):edges.setdefault(e,[]).append(t)
    used=[False]*len(triangles)
    def third(t,u,v):
        a,b,c=triangles[t]
        return {(a,b):c,(b,c):a,(c,a):b}.get((u,v))
    def extend(strip,taken):
        while True:
            n=len(strip);u,v=(strip[n-2],strip[n-1]) if (n-2)%2==0 else (strip[n-1],strip[n-2])
            nxt=next((t for t in edges.get((u,v),()) if not used[t] and t not in taken),None)
            if nxt is None:return
            taken.add(nxt);strip.append(third(nxt,u,v))
    strips=[];single=[]
    for t,(a,b,c) in enumerate(triangles):
        if used[t]:continue
        best=None
        for start in ((a,b,c),(b,c,a),(c,a,b)):
            strip=list(start);taken={t};extend(strip,taken)
            if best is None or len(taken)>len(best[1]):best=(strip,taken)
        for k in best[1]:used[k]=True
        (strips.append(best[0]) if len(best[1])>1 else single.append(best[0]))
    return strips,single


def append_model_indexed(source,primitives):
    """append_model's contract (same Model result, same material commands apart from the vertex format and
    descriptor), written in the compact indexed layout above: one array per attribute for the whole model,
    index8 fields when an array has at most 256 entries, else index16; strips, left-over triangles as lists.
    Corners without a normal take their triangle's face normal, as in append_model. Colour is stored only
    when a vertex is not white or a material takes its colour from the vertex (channel bit 0x800)."""
    if not isinstance(source,bytes) or len(source)>MAX_BYTES:raise FormatError('Invalid replacement source body')
    if not isinstance(primitives,(tuple,list)) or len(primitives)>65535:raise FormatError('Invalid replacement primitive list')
    out=bytearray(source or b'\0'*4);pointers=set();tables=[[],[]];used=[];textures=set();triangles=0
    def allocate(raw,alignment=4):
        padding=(-len(out))%alignment
        if len(out)+padding+len(raw)>MAX_BYTES:raise FormatError('Compiled replacement exceeds 64 MiB build budget')
        out.extend(b'\0'*padding);at=len(out);out.extend(raw);return at
    pools={1:{},2:{},3:{},5:{}}
    def slot(attr,raw):return pools[attr].setdefault(raw,len(pools[attr]))
    vertex_colour=any(kind==2 and value&0x800 for p in primitives if isinstance(p,Primitive) and isinstance(p.material,Material)
                      for kind,value in ((e[0],e[1]) for e in p.material.commands if isinstance(e,(tuple,list)) and len(e)==2)
                      if type(value) is int)
    uvs=[]
    for primitive in primitives:
        if not isinstance(primitive,Primitive):raise FormatError('Invalid replacement primitive')
        for v in primitive.vertices:
            if not isinstance(v,Vertex):raise FormatError('Invalid replacement vertex')
            uvs.append(struct.unpack('>2f',floats(v.uv,2,'UV')))
            if not isinstance(v.color,(tuple,list)) or len(v.color)!=4 or any(type(c) is not int or not 0<=c<=255 for c in v.color):
                raise FormatError('Replacement vertex color must contain four byte values')
            if tuple(v.color)!=WHITE:vertex_colour=True
    frac=next((f for f in (10,8) if all(-32768<=round(x*(1<<f))<=32767 for uv in uvs for x in uv)),None)
    if frac is None:raise FormatError('Item UVs must lie within +-127 texture repeats')
    meshes=[]
    for primitive in primitives:
        vertices,indices,material=primitive.vertices,primitive.indices,primitive.material
        if not isinstance(vertices,(tuple,list)) or not isinstance(indices,(tuple,list)) or len(indices)%3:
            raise FormatError('Replacement geometry must contain indexed triangles')
        if any(type(i) is not int or not 0<=i<len(vertices) for i in indices):raise FormatError('Replacement triangle index outside vertex buffer')
        triangles+=len(indices)//3
        if triangles>MAX_TRIANGLES:raise FormatError('Replacement exceeds the prototype triangle build budget')
        commands=material_commands(material)   # validates the material; the vertex format part is replaced below
        corners=[]
        for j in range(0,len(indices),3):
            tri=[vertices[i] for i in indices[j:j+3]]
            points=[struct.unpack('>3f',floats(v.position,3,'position')) for v in tri];a,b,c=points
            u=[b[k]-a[k] for k in range(3)];w=[c[k]-a[k] for k in range(3)]
            n=(u[1]*w[2]-u[2]*w[1],u[2]*w[0]-u[0]*w[2],u[0]*w[1]-u[1]*w[0]);length=math.hypot(*n)
            generated=floats(tuple(x/length for x in n) if length else (0.,0.,0.),3,'generated normal')
            keys=[]
            for v,point in zip(tri,points):
                used.append(point)
                normal=floats(v.normal,3,'normal') if v.normal is not None else generated
                uv=struct.pack('>2h',*(round(x*(1<<frac)) for x in struct.unpack('>2f',floats(v.uv,2,'UV'))))
                keys.append((slot(1,struct.pack('>3f',*point)),slot(2,normal),slot(3,bytes(v.color)) if vertex_colour else None,slot(5,uv)))
            corners.append(tuple(keys))
        meshes.append((material,commands,corners))
    if any(len(p)>65536 for p in pools.values()):raise FormatError('Replacement has more than 65,536 distinct positions, normals, colours or UVs')
    width={a:(2 if len(p)<=256 else 3) for a,p in pools.items()}   # descriptor field: 2 index8, 3 index16
    attrs=[a for a in (1,2,3,5) if pools[a]]
    model=allocate(bytes(0x24))
    arrays=[]
    for a in attrs:
        stride,flags=ARRAY_FLAGS[a];data=b''.join(sorted(pools[a],key=pools[a].get))
        arrays.append((a,stride,len(pools[a]),flags,allocate(data,32),len(data)))
    listing=allocate(b''.join(struct.pack('>BBHIII',*row) for row in arrays)+bytes((0xFF,))+bytes(15))
    struct.pack_into('>I',out,model,listing);pointers.add(model);pointers.update(listing+16*i+8 for i in range(len(arrays)))
    formats=((0,0x11400),(0,0x22400))+(((0,0x36a00),) if vertex_colour else ())+((0,0x58300|frac),)
    desc=(width[1]<<2)|(width[2]<<4)|((width[3]<<6) if vertex_colour else 0)|(width[5]<<10)
    def corner(key):
        raw=b''
        for a,i in zip((1,2,3,5),key):
            if a==3 and not vertex_colour:continue
            raw+=struct.pack('>B' if width[a]==2 else '>H',i)
        return raw
    for material,commands,tris in meshes:
        if not tris:continue
        kept=[cmd for cmd in (struct.unpack_from('>B3xI',commands,k) for k in range(0,len(commands),8)) if cmd[0] not in (0,1,8)]
        cmds=kept+list(formats)+[(1,desc)]+([(8,material.texture_flags|material.texture)] if material.texture is not None else [])
        if len(cmds)>256:raise FormatError('Replacement material exceeds native command budget')
        command_at=allocate(b''.join(struct.pack('>B3xI',k,v) for k,v in cmds))
        if material.texture is not None:textures.add(material.texture)
        strips,single=_strips(tris)
        groups=[(0x98,s) for s in strips]+[(0x90,[k for t in single[i:i+DRAW_VERTICES//3] for k in t]) for i in range(0,len(single),DRAW_VERTICES//3)]
        lists=[];display=bytearray();count=0
        for op,keys in groups:
            for start in range(0,len(keys),DRAW_VERTICES) if op==0x90 else (0,):
                part=keys[start:start+DRAW_VERTICES] if op==0x90 else keys
                if op==0x98 and len(part)>DRAW_VERTICES:raise FormatError('Replacement strip exceeds the GX vertex budget')
                if count and count+len(part)>DRAW_VERTICES:lists.append(display);display=bytearray();count=0
                display+=struct.pack('>BH',op,len(part))+b''.join(corner(k) for k in part);count+=len(part)
        if display:lists.append(display)
        for display in lists:
            pointers.add(allocate(b'\0'*4))
            display.extend(b'\0'*((-len(display))%32));at=allocate(bytes(display),32)
            tables[int(material.translucent)].append((command_at,len(cmds),at,len(display)))
    for pass_index,table in enumerate(tables):
        if len(table)>65535:raise FormatError('Replacement mesh count exceeds native u16 range')
        if not table:continue
        at=allocate(b''.join(struct.pack('>4I',*row) for row in table))
        for i in range(len(table)):pointers.update((at+i*16,at+i*16+8))
        field=model+8+pass_index*4;struct.pack_into('>I',out,field,at);pointers.add(field)
        struct.pack_into('>H',out,model+0x10+pass_index*2,len(table))
    center=tuple((min(p[i] for p in used)+max(p[i] for p in used))/2 for i in range(3)) if used else (0.,0.,0.)
    center=struct.unpack('>3f',floats(center,3,'bound center'))
    radius=radius_bytes(0,max((math.dist(center,p) for p in used),default=0))
    out[model+0x14:model+0x24]=struct.pack('>3f',*center)+radius
    return Model(bytes(out),model,tuple(sorted(pointers)),triangles,sum(map(len,tables)),tuple(sorted(textures)),center,struct.unpack('>f',radius)[0])
