"""Atomic scene replacement resources: Blender GLB -> rebuilt n.rel + grown GVM.

One plan publishes geometry, materials, texture list and texture bank together.
Native contracts (all from ported game code):
- Live stage load 8011F6F4 (StageSub_LoadMapGvm): 8011F474 loads "<base>n.rel"
  into an owned buffer of the file's size (updated Caelum grows the original
  online lobby capacity), then binds "<base>.gvm" into the REL's texture list at
  fmt2 header +0x14 through 8014A09C (z_texlist.c). That copy uses the REL
  list's own count, from a 512-entry scratch list, so the list and bank grow
  together up to 512 entries without runtime changes.
- 800FD174 reads the whole GVM (SysAlloc2 above 0x37000 bytes); 8038C7E0
  (ninja_state.c) walks the GVMH records (texture number, flags 1/2/4/8 fields)
  and one GVRT chunk per texture number in order.
- Scene sections/entries: 8011D980 / 8011D6BC (fieldobj.c); an entry whose
  object word is 0 is skipped. Object nodes: walk_object (ninja_model.c).
- Material commands (ninja_matcmd.c): kind 5 material RGBA (8038A080); kind 8
  texture number bits 0-12, wrap S bits 18-19 / T 16-17 (8038A2F8 ->
  Nj_LoadTexNum 80390FF8, GX clamp 0 / repeat 1 / mirror 2).
- REL relocation: 8004D334 via chunk_writer.rel_parts / rel_pack.

The replaced scope (a Scene Parts section or instance) is hidden by clearing its
entry words (and their relocations); one new static entry draws the compiled
model. Placement is authored in Blender in scene coordinates and baked into the
section's local space. Collision is not part of this module.
"""
from dataclasses import dataclass
import hashlib,io,math,struct,copy

from .formats import FormatError
from . import ninja_reader as ninja,gx_replacement as gx,replacement_asset as replacement,scene_parts
from .chunk_writer import rel_parts,rel_pack

MAX_TEXTURES=512        # 8014A09C scratch list: 0x1800 bytes / 12
MAX_DIMENSION=1024      # GVM directory dimension nibble / GX texture limit used by the codec
GVM_RECORD_FLAGS=(1,2,4,8)
# Blend words observed on every stock city/lobby first-mesh material (opaque /
# translucent lists); kinds 2/9/10 set one colour channel, a modulating TEV
# stage and texture coordinate 0, as stock materials do.
OPAQUE=((4,0x2500),(2,0x10b11),(9,4),(10,0x104a))
TRANSLUCENT=((4,0x6100),(2,0x10b11),(9,4),(10,0x104a))
WRAP={33071:0,10497:1,33648:2}


def sha(data):return hashlib.sha256(data).hexdigest()


@dataclass(frozen=True)
class Texture:
    width:int
    height:int
    rgba:bytes
    name:str
    note:str=''


# ---- GVM growth ----

def gvm_layout(bank):
    if len(bank)<12 or bank[:4]!=b'GVMH':raise FormatError('Scene texture bank is not a GVM')
    header=struct.unpack_from('<I',bank,4)[0];flags,count=struct.unpack_from('>HH',bank,8)
    if flags&~0xF or not 0<count<=MAX_TEXTURES:raise FormatError('Unsupported GVM header flags/count')
    record=2+(28 if flags&1 else 0)+(2 if flags&2 else 0)+(2 if flags&4 else 0)+(4 if flags&8 else 0)
    start=header+8
    if 12+count*record>start or start>len(bank):raise FormatError('Invalid GVM directory')
    pos=start;chunks=[]
    while len(chunks)<count:
        if pos+16>len(bank):raise FormatError('Truncated GVM chunk')
        size=struct.unpack_from('<I',bank,pos+4)[0]+8
        if bank[pos:pos+4]!=b'GVRT' or size<16 or pos+size>len(bank):raise FormatError('GVM chunk is not a texture (GVRT)')
        chunks.append((pos,size));pos+=size
    return flags,count,record,start,chunks,pos


def log2(value):
    if value<1 or value&(value-1):raise FormatError('Texture dimensions must be powers of two')
    return value.bit_length()-1


def rgba8_chunk(texture):
    """The GVRT RGBA8 chunk gvm_codec.h rgba_chunk writes: 4x4 tiles, AR then GB planes."""
    w,h,src=texture.width,texture.height,texture.rgba
    if len(src)!=w*h*4:raise FormatError('Invalid replacement texture buffer')
    pixels=((w+3)//4)*((h+3)//4)*64;out=bytearray((16+pixels+31)&~31)
    out[0:4]=b'GVRT';struct.pack_into('<I',out,4,len(out)-8);out[11]=6;struct.pack_into('>HH',out,12,w,h)
    base=16
    for by in range(0,h,4):
        for bx in range(0,w,4):
            for y in range(4):
                for x in range(4):
                    if bx+x>=w or by+y>=h:continue
                    s=((by+y)*w+bx+x)*4;t=y*4+x
                    out[base+t*2]=src[s+3];out[base+t*2+1]=src[s]
                    out[base+32+t*2]=src[s+1];out[base+33+t*2]=src[s+2]
            base+=64
    return bytes(out)


def cmpr_placeholder(texture):
    """An all-zero CMPR GVRT chunk of the texture's size, filled by the native codec (gvm_codec.h cmpr_chunk)."""
    log2(texture.width);log2(texture.height)
    out=bytearray(16+((texture.width+7)//8)*((texture.height+7)//8)*32)
    out[0:4]=b'GVRT';struct.pack_into('<I',out,4,len(out)-8);out[11]=14;struct.pack_into('>HH',out,12,texture.width,texture.height)
    return bytes(out)


def grow_gvm(bank,new,cmpr=True):
    """The stock GVM with `new` textures appended as numbers count..count+n-1.

    CMPR (4 bits per pixel, the stock scene format) by default: the whole bank
    is read into one SysAlloc2 block (800FD174) and uploaded to texture memory,
    and a 5.3 MB RGBA8 bank failed to load in the PAL city (game run
    2026-11-06), leaving every list entry empty. RGBA8 remains for tests.

    Stock records/chunks are kept byte for byte; the directory grows by whole
    records and the first chunk moves by a multiple of 32 bytes. Global indices
    are derived from pixel content (0x40000000 range, never a stock value).
    """
    flags,count,record,start,chunks,end=gvm_layout(bank)
    if not flags&1:raise FormatError('Scene GVM has no texture names; growth is unsupported for this bank')
    total=count+len(new)
    if total>MAX_TEXTURES:raise FormatError(f'Scene texture list would exceed the game\'s {MAX_TEXTURES}-entry load list')
    used=set()
    if flags&8:
        at=2+(28 if flags&1 else 0)+(2 if flags&2 else 0)+(2 if flags&4 else 0)
        used={struct.unpack_from('>I',bank,12+i*record+at)[0] for i in range(count)}
    records=bytearray()
    for n,texture in enumerate(new,count):
        if not (0<texture.width<=MAX_DIMENSION and 0<texture.height<=MAX_DIMENSION):raise FormatError('Replacement texture exceeds 1024 pixels')
        name=texture.name.encode('ascii','replace')[:27]
        row=struct.pack('>H',n)+name.ljust(28,b'\0')
        if flags&2:row+=bytes((0,14 if cmpr else 6))      # no mipmaps; CMPR or RGBA8
        if flags&4:row+=bytes((0,((log2(texture.width)-2)<<4)|(log2(texture.height)-2)))
        if flags&8:
            gbix=0x40000000|(int.from_bytes(hashlib.sha256(texture.rgba+struct.pack('>HH',texture.width,texture.height)).digest()[:4],'big')&0x3FFFFFFF)
            while gbix in used:gbix=0x40000000|((gbix+1)&0x3FFFFFFF)
            used.add(gbix);row+=struct.pack('>I',gbix)
        assert len(row)==record;records+=row
    growth=(len(records)+31)&~31
    out=bytearray(bank[:12+count*record])+records
    out+=bank[12+count*record:start]+b'\0'*(growth-len(records))
    struct.pack_into('<I',out,4,start+growth-8);struct.pack_into('>H',out,10,total)
    out+=bank[start:end]
    for texture in new:out+=cmpr_placeholder(texture) if cmpr else rgba8_chunk(texture)
    out+=bank[end:]
    if cmpr and new:
        from . import textures as codec
        out=bytes(out)
        for n,texture in enumerate(new,count):
            out=codec.codec(out,n,struct.pack('<II',texture.width,texture.height)+texture.rgba,command='replace-cmpr')
    return bytes(out)


# ---- material conversion ----

# Stock words for materials drawn from both lists (OPAQUE / TRANSLUCENT above): kind 2 0x10b11 = one colour channel,
# one texture coordinate generator, one TEV stage, 0x100 unlit, 0x800 colour from the vertex (port_Nj_MatChannel).
CHANNEL=0x10b11
BLEND_DEFAULTS={'alpha':(4,5),'additive':(4,1),'multiply':(0,2),'custom':(4,5)}


def render_commands(render,label,notes):
    """(blend and channel commands, translucent, colour or None, use the vertex colours) from a material's
    caelum_render custom property: the Modkit export writes it from the game's draw state and the Blender Reimport
    Script from the Blender shader. The blend word (kind 4, port_Nj_MatBlend): type bits 14-15 (1 = blend), GX
    source factor 11-13, destination 8-10; opaque materials keep the stock 0x2500. The channel (kind 2): lit unless
    0x100, colour from the vertex with 0x800, else the material colour (kind 5)."""
    from .model_export import GX_FACTORS,blend_class
    blend=render.get('blend','opaque')
    if blend not in ('opaque','alpha','additive','multiply','custom'):raise FormatError(f'{label}: unknown caelum_render blend {blend!r}')
    named=tuple(GX_FACTORS.index(render[k]) if render.get(k) in GX_FACTORS else None for k in ('blend_src','blend_dst'))
    if blend=='opaque':word=0x2500
    else:
        src,dst=named if None not in named and blend_class(True,*named)==blend else BLEND_DEFAULTS[blend]
        word=0x4000|(src<<11)|(dst<<8)
    channel=CHANNEL
    lit=render.get('lit',False);vertex=render.get('vertex_colors',True)
    if type(lit) is not bool or type(vertex) is not bool:raise FormatError(f'{label}: caelum_render lit / vertex_colors must be true or false')
    if lit:channel&=~0x100
    if not vertex:channel&=~0x800
    colour=render.get('colour')
    if colour is not None and (not isinstance(colour,(list,tuple)) or len(colour)!=4 or any(type(v) not in (int,float) or not 0<=v<=1 for v in colour)):
        raise FormatError(f'{label}: caelum_render colour must be four numbers 0..1')
    if render.get('env_map'):notes.append(f'{label}: environment mapping (view-space UVs) is not rebuilt on import; the UVs in the file are used')
    translucent=blend!='opaque' or render.get('translucent_pass') is True
    return ((4,word),(2,channel),(9,4),(10,0x104a)),translucent,colour,vertex


def convert_materials(asset,stock_count,animations=None,reuse=None,match=None,frame_images=None):
    """(native material per glTF material index/None, [Texture], [notes]).

    Every used glTF material becomes a native material; every distinct base
    colour image becomes a new bank texture after the stock ones. Features GX
    cannot express here are reported, never silently treated as converted.
    """
    used=sorted({m.material for m in asset.meshes},key=lambda v:-1 if v is None else v)
    textures=[];by_image={};notes=[];natives={}
    def add(key,w,h,rgba,name):
        # One bank texture per distinct source image (or flipbook cell): power of two, at most 1024.
        if key in by_image:return by_image[key]
        note=''
        pw,ph=(min(MAX_DIMENSION,1<<max(0,(v-1).bit_length())) for v in (w,h))
        if (pw,ph)!=(w,h):
            from PIL import Image as PillowImage
            rgba=PillowImage.frombytes('RGBA',(w,h),rgba).resize((pw,ph),getattr(PillowImage,'Resampling',PillowImage).LANCZOS).tobytes()
            note=f'{name}: resampled {w}x{h} -> {pw}x{ph} (GameCube textures are power-of-two, at most 1024)';notes.append(note)
        if any(0<a<255 for a in rgba[3::4]):
            notes.append(f'{name}: partial image alpha is stored as CMPR 1-bit alpha (threshold 128); use the material alpha for smooth translucency')
        by_image[key]=stock_count+len(textures)
        textures.append(Texture(pw,ph,rgba,'rpl_%03d_%s'%(len(textures),name)[:27],note))
        return by_image[key]
    for index in used:
        if index is None:
            natives[None]=gx.Material(OPAQUE+((5,0xffffffff),));continue
        if not 0<=index<len(asset.materials) or not isinstance(asset.materials[index],dict):raise FormatError('Invalid replacement material reference')
        m=asset.materials[index];label=str(m.get('name','material_'+str(index)))
        pbr=m.get('pbrMetallicRoughness',{});factor=pbr.get('baseColorFactor',[1,1,1,1])
        if not isinstance(factor,list) or len(factor)!=4 or any(type(v) not in (int,float) or not 0<=v<=1 for v in factor):
            raise FormatError('Invalid base colour factor on '+label)
        extras=m.get('extras') if isinstance(m.get('extras'),dict) else {}
        render=extras.get('caelum_render')
        if render is not None and not isinstance(render,dict):raise FormatError(label+': caelum_render must be a group of properties')
        reference=pbr.get('baseColorTexture')
        emission=reference is None and 'emissiveTexture' in m
        if emission:
            # Blender exports an Emission shader (glow, full-bright) with its texture as the emissive texture and a
            # black base colour: that texture is the colour the game multiplies (GX_MODULATE).
            reference=m['emissiveTexture'];factor=[1,1,1,factor[3]]
            notes.append(f'{label}: the emission texture is used as the colour texture')
        mode=m.get('alphaMode','OPAQUE')
        if mode not in ('OPAQUE','BLEND','MASK'):raise FormatError('Unknown alpha mode on '+label)
        commands=None
        if render is not None:
            commands,translucent,render_colour,vertex=render_commands(render,label,notes)
            if render_colour is not None and not vertex:factor=list(render_colour)
        elif mode=='MASK':notes.append(f'{label}: alpha MASK drawn as blended translucency (native alpha test is not mapped)')
        colour=int.from_bytes(bytes(round(v*255) for v in factor),'big')
        for key in ('normalTexture','occlusionTexture','emissiveTexture'):
            if key in m and not (key=='emissiveTexture' and emission):notes.append(f'{label}: {key} is not used by GameCube shading; bake it into the base colour')
        if 'metallicRoughnessTexture' in pbr or pbr.get('metallicFactor',1)>0:
            notes.append(f'{label}: metallic/roughness are not represented; only base colour and alpha are converted')
        if m.get('extensions'):notes.append(f'{label}: material extensions {sorted(m["extensions"])} are ignored')
        texture=None;flags=0
        if reference is not None:
            if not isinstance(reference,dict) or type(reference.get('index')) is not int or not 0<=reference['index']<len(asset.textures):
                raise FormatError('Invalid base colour texture on '+label)
            if reference.get('texCoord',0)!=0:raise FormatError(label+': only TEXCOORD_0 is supported for base colour textures')
            if reference.get('extensions'):notes.append(f'{label}: texture transform/extensions are ignored')
            entry=asset.textures[reference['index']];source=entry.get('source')
            if type(source) is not int or not 0<=source<len(asset.images):raise FormatError(label+': base colour texture has no PNG/JPEG image')
            sampler=asset.samplers[entry['sampler']] if type(entry.get('sampler')) is int and 0<=entry['sampler']<len(asset.samplers) else {}
            s,t=(WRAP.get(sampler.get(k,10497)) for k in ('wrapS','wrapT'))
            if s is None or t is None:raise FormatError(label+': unknown texture wrap mode')
            flags=(s<<18)|(t<<16)
            image=asset.images[source]
            anim=material_animation(m,label)
            if anim.get('grid'):
                cols,rows=anim['grid'];cw,ch=image.width//cols,image.height//rows
                if not cw or not ch:raise FormatError(label+': flipbook grid is larger than its image')
                count=anim.get('count',cols*rows)
                if not 1<=count<=cols*rows:raise FormatError(label+': flipbook frame count outside its grid')
                frames=[]
                for k in range(count):
                    x,y=(k%cols)*cw,(k//cols)*ch;cell=bytearray()
                    for row in range(y,y+ch):cell+=image.rgba[(row*image.width+x)*4:(row*image.width+x+cw)*4]
                    frames.append(add((source,'cell',cols,rows,k),cw,ch,bytes(cell),f'{image.name}_{k}'))
                texture=frames[0];anim['frames']=frames
            elif anim.get('stock_frames'):
                resolved=frame_images(index,anim['stock_frames'],image) if frame_images is not None else None
                if resolved is None:
                    if any(t>=stock_count for t in anim['stock_frames']):raise FormatError(label+': caelum_flipbook_textures names a texture outside the scene bank')
                    anim['frames']=list(anim['stock_frames'])
                else:
                    anim['frames']=[frame if type(frame) is int else add(
                        ('animation-frame',frame.width,frame.height,sha(frame.rgba)),
                        frame.width,frame.height,frame.rgba,frame.name) for frame in resolved]
                texture=anim['frames'][0]
            else:
                stock_index=(m.get('extras') or {}).get('caelum_texture_index') if isinstance(m.get('extras'),dict) else None
                # A material exported from the scene whose image is still the stock texture keeps that texture number.
                if reuse is not None and type(stock_index) is int and stock_index>=0 and reuse(stock_index,image):texture=stock_index
                elif match is not None and match(image) is not None:texture=match(image)   # an image identical to a stock texture
                else:texture=add(source,image.width,image.height,image.rgba,image.name)
            if anim and animations is not None:animations[index]=anim
        if commands is None:
            translucent=mode!='OPAQUE' or factor[3]<1
            commands=TRANSLUCENT if translucent else OPAQUE
        natives[index]=gx.Material(commands+((5,colour),),texture,flags,translucent)
    return natives,textures,notes


# ---- texture animation (tam.py; entry flags 0x20 scroll / 0x40 flipbook) ----

GAME_FPS=30   # AnimScript_EvalAndCallPair 8011BC84 runs once per game frame; see the in-game measurement in
              # pso_ep3_caelum_modkit_replacement.md before changing this conversion


def material_animation(material,label):
    """Blender material custom properties (glTF material extras) -> animation settings.

    caelum_uv_scroll: [U, V] texture repeats per second added to the UVs;
    caelum_flipbook_grid: [columns, rows] sprite sheet, frames left to right, top to bottom; UVs are
    authored on the first (top-left) cell, or span the whole frame with caelum_flipbook_uvs = "whole frame"
    (the Blender setup that shrinks them with a Mapping node); caelum_flipbook_frames: frame count (default columns*rows);
    caelum_flipbook_fps: frames per second (default 10) or caelum_flipbook_durations: game frames per frame.
    """
    extras=material.get('extras') or {}
    if not isinstance(extras,dict):return {}
    out={}
    def numbers(key,count,low,high,kind=float):
        value=extras[key]
        if not isinstance(value,(list,tuple)) or len(value)!=count or any(type(v) not in (int,float) for v in value):
            raise FormatError(f'{label}: {key} must be a list of {count} numbers')
        value=[kind(v) for v in value]
        if any(not low<=v<=high for v in value):raise FormatError(f'{label}: {key} outside {low}..{high}')
        return value
    if 'caelum_uv_scroll' in extras:
        u,v=numbers('caelum_uv_scroll',2,-60,60)
        if u or v:out['scroll']=(u,v)
    if 'caelum_flipbook_textures' in extras and 'caelum_flipbook_grid' not in extras:
        # As Scene Parts exports stock flipbooks: existing bank texture numbers, frame by frame.
        frames=extras['caelum_flipbook_textures']
        if not isinstance(frames,(list,tuple)) or not 2<=len(frames)<=256 or any(type(t) is not int or not 0<=t<=8191 for t in frames):
            raise FormatError(label+': caelum_flipbook_textures must list 2 to 256 texture numbers')
        out['stock_frames']=list(frames)
    if 'caelum_flipbook_grid' in extras:
        cols,rows=numbers('caelum_flipbook_grid',2,1,64,int)
        out['grid']=(cols,rows)
        uvs=extras.get('caelum_flipbook_uvs','first cell')
        if uvs not in ('first cell','whole frame'):raise FormatError(label+': caelum_flipbook_uvs must be "first cell" or "whole frame"')
        if uvs=='whole frame':out['whole']=True   # the UVs already span one frame (Blender shrinks them with a Mapping node)
    if 'stock_frames' in out or 'grid' in out:
        if 'caelum_flipbook_frames' in extras and 'grid' in out:
            count=extras['caelum_flipbook_frames']
            if type(count) is not int:raise FormatError(label+': caelum_flipbook_frames must be a whole number')
            out['count']=count
        if 'caelum_flipbook_durations' in extras:
            durations=extras['caelum_flipbook_durations']
            if not isinstance(durations,(list,tuple)) or not durations or any(type(d) is not int or not 1<=d<=32767 for d in durations):
                raise FormatError(label+': caelum_flipbook_durations must list game frames (1..32767)')
            out['durations']=list(durations)
        else:
            fps=extras.get('caelum_flipbook_fps',10)
            if type(fps) not in (int,float) or not 0<fps<=GAME_FPS:raise FormatError(f'{label}: caelum_flipbook_fps must be above 0 and at most {GAME_FPS}')
            out['durations']=[max(1,round(GAME_FPS/fps))]
    return out


def scroll_rate(per_second):
    """Repeats per second -> TAM rate (UV units of 1/256 per game frame)."""
    return struct.unpack('>f',struct.pack('>f',per_second*256/GAME_FPS))[0]


# ---- REL rebuild ----

def section_inverse(matrix):
    from .character_import import invert3
    inv=invert3(matrix);t=matrix[3][:3]
    row=[-sum(t[k]*inv[k][j] for k in range(3)) for j in range(3)]
    return [inv[0]+[0],inv[1]+[0],inv[2]+[0],row+[1]]


def rebuild_rel(rel,asset,materials,scope,texture_names,animations=None,ids=None,parts=None,split_static=False):
    """(new n.rel, info) with `scope` replaced by the compiled Blender asset.

    animations: {material index: material_animation() + 'frames'}; ids: {material index: (scroll id, sequence id)}.
    Static materials share one model; every animated material gets its own model, node and static entry,
    because 801B3568 shifts every UV array of a matching model and Pair_CallBoth 80149638 swaps the texture
    of the first mesh of each list. Entry records follow stock city entries: flag 0x10021 + a 0x18-byte
    record at +4 (scroll), 0x10041 + a 0x0C-byte record at +8 (flipbook).
    """
    animations=animations or {};ids=ids or {}
    at,words,trailer=rel_parts(rel);words=set(words)
    catalog=scene_parts.inspect(rel,'scene');header=catalog['header']
    if header!=trailer[4]:raise FormatError('Scene REL root is not its fmt2 header')
    section=next((s for s in catalog['sections'] if s['id']==scope),None)
    if parts is not None:   # explicit entries to hide (scene round trip); new geometry goes into `scope`'s section
        wanted={p['offset'] for p in parts};parts=[p for p in catalog['instances'] if p['offset'] in wanted and p['object']]
        if section is None:raise FormatError('Unknown scene section')
    elif section is not None:parts=[p for p in section['parts'] if p['object']]
    else:
        parts=[p for p in catalog['instances'] if p['id']==scope and p['object']]
        if not parts:raise FormatError('Select a scene section or an instance with an object')
        section=catalog['sections'][parts[0]['section']]
    local=section_inverse(section['matrix']) if not section['flags']&0x80000 else ninja.identity()
    groups={}
    for m in asset.meshes:
        anim=animations.get(m.material,{})
        vertices=m.vertices
        if anim.get('grid') and not anim.get('whole'):
            cols,rows=anim['grid']
            vertices=tuple(gx.Vertex(v.position,v.normal,(v.uv[0]*cols,v.uv[1]*rows),v.color) for v in vertices)
        mesh=replacement.Mesh(m.node,m.name,tuple(tuple(r) for r in ninja.mul(m.matrix,local)),m.material,vertices,m.indices)
        key = ('animated',m.material,m.node) if split_static and anim else m.material if anim else ('static',m.node) if split_static else 'static'
        groups.setdefault(key,[]).append(mesh)
    body=bytearray(rel[:at])
    for part in parts:
        # Hide the replaced entries: zero object words, drop their relocations, and clear the texture
        # animation flags (0x20 / 0x40): 8011E714 binds and 8011BC84 evaluates them whatever the object.
        struct.pack_into('>I',body,part['offset'],0);words.discard(part['offset'])
        at_flags=part['offset']+(0xC if part['kind']=='static' else 0x1C)
        struct.pack_into('>I',body,at_flags,struct.unpack_from('>I',body,at_flags)[0]&~0x60)
    out=bytearray(body);pointers=set(words);entries=[];models=[];triangles=meshes=0;need=0
    def put(raw,alignment=4):
        out.extend(bytes((-len(out))%alignment));where=len(out);out.extend(raw);return where
    for key in sorted(groups,key=lambda k:(0,str(k)) if k=='static' or isinstance(k,tuple) else (1,k)):
        material = key[1] if isinstance(key,tuple) and key[0]=='animated' else key
        anim=animations.get(material,{}) if isinstance(material,int) else {}
        compiled=replacement.compile_gx(replacement.Asset(tuple(groups[key]),asset.materials,asset.textures,asset.samplers,asset.images,asset.document,asset.source),
                                        materials,bytes(out),uv_array=bool(anim.get('scroll')))
        out=bytearray(compiled.data);pointers|=set(compiled.pointers)
        node=put(struct.pack('>I',0x17)+struct.pack('>I',compiled.offset)+bytes(0x18)+struct.pack('>3f',1,1,1)+bytes(8));pointers.add(node+4)
        flags=0x10000;word4=word8=0
        if anim.get('scroll'):
            word4=put(struct.pack('>HH4fI',ids[material][0],materials[material].texture,0,0,0,0,0));flags|=0x21
        if len(anim.get('frames',[]))>1:
            word8=put(struct.pack('>HHHHI',ids[material][1],0,0,0,0));flags|=0x41
        entries.append((node,word4,word8,flags));models.append(node)
        triangles+=compiled.triangles;meshes+=compiled.meshes
        if compiled.triangles:need=max(need,math.hypot(*compiled.center)+compiled.radius)
    listing=struct.unpack_from('>I',out,header+0x14)[0];old_entries,count=struct.unpack_from('>II',out,listing)
    names=[put(name.encode('ascii','replace')[:27]+bytes(1)) for name in texture_names]
    if texture_names:
        rows=bytearray()
        for i in range(count):rows+=out[old_entries+i*12:old_entries+i*12+12]
        rows+=bytes(12*len(texture_names));new_entries=put(bytes(rows))
        for i in range(count):
            if old_entries+i*12 in words:pointers.add(new_entries+i*12)
        for i,where in enumerate(names):
            struct.pack_into('>I',out,new_entries+(count+i)*12,where);pointers.add(new_entries+(count+i)*12)
        new_list=put(struct.pack('>II',new_entries,count+len(texture_names)))
        pointers.add(new_list);struct.pack_into('>I',out,header+0x14,new_list);pointers.add(header+0x14)
    sect=section['offset'];old=struct.unpack_from('>I',out,sect+0x20)[0];n=struct.unpack_from('>i',out,sect+0x28)[0]
    rows=bytearray(out[old:old+n*16]) if n else bytearray()
    for entry in entries:rows+=struct.pack('>4I',*entry)
    table=put(bytes(rows),16)
    for i in range(n):   # every relocated word of a copied entry: object, scroll record (+4), flipbook record (+8)
        for k in (0,4,8,12):
            if old+i*16+k in words:pointers.add(table+i*16+k)
    for i,(node,word4,word8,flags) in enumerate(entries):
        where=table+(n+i)*16;pointers.add(where)
        if word4:pointers.add(where+4)
        if word8:pointers.add(where+8)
    struct.pack_into('>I',out,sect+0x20,table);pointers.add(sect+0x20);struct.pack_into('>i',out,sect+0x28,n+len(entries))
    radius=struct.unpack_from('>f',out,sect+0x1C)[0]
    if math.isfinite(radius) and need>radius:struct.pack_into('>f',out,sect+0x1C,need)
    rebuilt=rel_pack(bytes(out),pointers,trailer)
    return rebuilt,{'section':section['id'],'hidden':[p['id'] for p in parts],'triangles':triangles,'meshes':meshes,
                    'node':models[0],'nodes':models,'entries':[(f,bool(w4),bool(w8)) for _,w4,w8,f in entries]}


# ---- plan / apply ----

def plan(report,asset_id,data,scope,reader):
    """Validated scene replacement; mutates nothing. reader: scene_import.Reader."""
    from . import model_export as models
    if type(asset_id) is not int or not 0<=asset_id<len(report['assets']):raise FormatError('Invalid scene asset')
    target=report['assets'][asset_id]
    if target['kind']!='Scene render/set REL' or target['depth']!=0:raise FormatError('Select a top-level scene render REL')
    banks,positional=models.candidate_banks(report['assets'],target)
    if not positional or not banks:raise FormatError('This scene has no position-bound map GVM; replacement cannot add textures')
    bank=banks[0]
    if len(bank['locator'])!=1 or bank['locator'][0]['op']!='file':raise FormatError('Scene GVM is not a top-level disc file')
    rel=reader.read(asset_id);gvm=reader.read(bank['id'])
    asset=replacement.read_glb(data)
    if not asset.meshes:raise FormatError('Replacement GLB has no mesh')
    _,count,_,_,_,_=gvm_layout(gvm)
    listing=struct.unpack_from('>I',rel,ninja.scene_header(rel)+0x14)[0]
    if struct.unpack_from('>I',rel,listing+4)[0]!=count:raise FormatError('Scene texture list and GVM entry counts differ; restore the scene first')
    animations={};materials,textures,notes=convert_materials(asset,count,animations)
    tam_asset=tam_data=new_tam=None;ids={}
    if animations:
        from . import tam as tam_format
        tam_asset=tam_format.companion(report['assets'],target)
        if tam_asset is None:raise FormatError('This scene has no texture animation file (<stage>.tam); animated materials need one')
        tam_data=reader.read(tam_asset['id']);table=tam_format.parse(tam_data)
        next_scroll=max([r[0] for r in table.scroll]+[0])+1;next_sequence=max([q[0] for q in table.sequences]+[0])+1
        for index,anim in sorted(animations.items()):
            scroll_id=sequence_id=0
            if anim.get('scroll'):
                scroll_id=next_scroll;next_scroll+=1
                table.scroll.append((scroll_id,materials[index].texture,0.,0.,*(scroll_rate(v) for v in anim['scroll'])))
            frames=anim.get('frames',[])
            if len(frames)>1:
                sequence_id=next_sequence;next_sequence+=1;durations=anim['durations']
                table.sequences.append((sequence_id,[(t,durations[k%len(durations)]) for k,t in enumerate(frames)],2))
            ids[index]=(scroll_id,sequence_id)
        if max(next_scroll,next_sequence)>0x7FFF:raise FormatError('Too many texture animation ids')
        new_tam=tam_format.build(table)
        notes.append(f'{len(animations)} animated material(s): {tam_asset["name"]} grows from {len(tam_data)} to {len(new_tam)} bytes')
    new_rel,info=rebuild_rel(rel,asset,materials,scope,[t.name for t in textures],animations,ids,
                             split_static=target['name'].rsplit('/',1)[-1].lower() in getattr(reader,'scene_culling',{}))
    new_gvm=grow_gvm(gvm,textures) if textures else gvm
    verify(new_rel,new_gvm,info);validate_native(reader.read(asset_id,False),new_rel,target['name'])
    return {'asset':asset_id,'bank':bank['id'],'target':target['name'],'bank_name':bank['name'],'scope':scope,
            'culling_distance':getattr(reader,'scene_culling',{}).get(target['name'].rsplit('/',1)[-1].lower()),'source_sha256':sha(rel),'bank_sha256':sha(gvm),'rel':new_rel,'gvm':new_gvm,'info':info,
            'textures':len(textures),'materials':len(materials),'notes':notes,'snapshots':dict(reader.roots),
            'tam':tam_asset['id'] if tam_asset else None,'tam_data':new_tam,'tam_sha256':sha(tam_data) if tam_data else None,
            'animations':{k:{'scroll':v.get('scroll'),'frames':len(v.get('frames',[]))} for k,v in animations.items()}}


def verify(rel,gvm,info):
    """Reread both outputs with the readers the preview and codec use."""
    catalog=scene_parts.inspect(rel,'replacement')
    flags,count,_,_,_,_=gvm_layout(gvm)
    listing=struct.unpack_from('>I',rel,catalog['header']+0x14)[0]
    if struct.unpack_from('>I',rel,listing+4)[0]!=count:raise FormatError('Rebuilt texture list does not match the grown GVM')
    faces=[]
    for node in info.get('nodes',[info['node']]):
        ninja.read_object(rel,node,ninja.identity(),lambda texture,corners:faces.append(texture),'gx')
    if len(faces)!=info['triangles']:raise FormatError('Rebuilt scene model does not read back')
    if any(t is not None and not 0<=t<count for t in faces):raise FormatError('Rebuilt model references a texture outside the bank')


def validate_native(stock,data,name):
    """Revalidate a size-changed (replacement) scene REL before preview/build.

    Same fmt2 root and section table as stock; every relocation must land on a
    word inside the data and point inside it (8004D334 adds the load address);
    the texture list stays within the 512-entry load list; the whole scene must
    read back through the ported drawers' walkers.
    """
    at,words,trailer=rel_parts(data);stock_at,_,stock_trailer=rel_parts(stock)
    if trailer[4]!=stock_trailer[4] or at<stock_at:raise FormatError(name+': replacement REL root or data area is invalid')
    for slot in words:
        if slot+4>at or struct.unpack_from('>I',data,slot)[0]>=at:raise FormatError(name+': replacement REL pointer outside its data')
    catalog=scene_parts.inspect(data,name);original=scene_parts.inspect(stock,name)
    if catalog['header']!=original['header'] or [s['offset'] for s in catalog['sections']]!=[s['offset'] for s in original['sections']]:
        raise FormatError(name+': replacement changed the scene section table')
    listing=struct.unpack_from('>I',data,catalog['header']+0x14)[0]
    if listing+8>at or not 0<struct.unpack_from('>I',data,listing+4)[0]<=MAX_TEXTURES:raise FormatError(name+': invalid replacement texture list')
    faces=0
    def add(texture,corners):
        nonlocal faces
        faces+=1
        if faces>2000000:raise FormatError(name+': replacement scene exceeds the triangle budget')
    for mode in (0,1):ninja.read_scene(data,add,mode)
    return data


def apply(project,prepared):
    """Publish the REL and GVM as one history checkpoint."""
    from .scene_import import Reader
    reader=Reader(project.report,project)
    name=project.report['assets'][prepared['asset']]['name'].rsplit('/',1)[-1].lower()
    if reader.scene_culling.get(name)!=prepared.get('culling_distance'):
        raise FormatError('The scene changed while the import was reviewed; import again')
    if sha(reader.read(prepared['asset']))!=prepared['source_sha256'] or sha(reader.read(prepared['bank']))!=prepared['bank_sha256']:
        raise FormatError('Scene or texture bank changed while the replacement was reviewed; import again')
    asset=project.report['assets'][prepared['asset']]
    if not project.scene_file(asset):raise FormatError('Unsupported native scene target')
    project.bank_asset(prepared['bank'])
    edits=dict(project.edits);stock=dict(project.state['stock'])
    for root,data in prepared['snapshots'].items():
        if sha(data)!=project.report['assets'][root]['sha256']:raise FormatError('Invalid scene stock snapshot')
        stock[str(root)]=project.store(data)
    if prepared.get('tam') is not None:
        if sha(reader.read(prepared['tam']))!=prepared['tam_sha256']:raise FormatError('Texture animation changed while the replacement was reviewed; import again')
        project.editable_asset(prepared['tam']);edits[str(prepared['tam'])]=project.store(prepared['tam_data'])
    edits[str(prepared['asset'])]=project.store(prepared['rel'])
    edits[str(prepared['bank'])]=project.store(prepared['gvm'])
    before=copy.deepcopy(project.state)
    try:project.state['stock']=stock;project.change(edits)
    except Exception:project.state=before;raise
    return prepared['info']['triangles']
