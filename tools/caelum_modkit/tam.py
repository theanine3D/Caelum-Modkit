"""Stage texture animation (<stage>.tam): UV scroll records and flipbook sequences.

Readers (ported): 8011E4A0 MapSection_FindById (scroll section), 8011E3E0 AnimScript_FindFrames (sequences),
both in caelum/port/battle/battle{3b,2b}.c; bound at stage load by 8011E714 and evaluated each frame by
8011BC84 (render/misc.c). Layout: sections {s16 type, s16 size, size bytes}, ended by s16 -1.
- type & 1, scroll: s16 count, s16 pad, then count x 0x14 {u16 id, u16 texture number, f32 start U, start V,
  rate U, rate V}. Rates are UV fixed-point units (8 fraction bits: 256 = one texture repeat) per game frame;
  Mesh_OffsetUVArrays 801B37F8 wraps the integer offset at 256.
- type & 2, flipbook: s16 id, s16 frame count, then count x {s16 texture number, s16 duration in frames}.
A scene entry with flag 0x20 points (+4) at a 0x18-byte record whose id selects a scroll record; flag 0x40
points (+8) at a 0x0C-byte record whose id selects a sequence (scene_replacement writes both).
"""
from dataclasses import dataclass,field
import struct

from .formats import FormatError

MAX_BYTES=1<<20


@dataclass
class Tam:
    scroll:list=field(default_factory=list)     # [(id, texture, start_u, start_v, rate_u, rate_v)]
    sequences:list=field(default_factory=list)  # [(id, [(texture, duration)], type)]
    order:list=field(default_factory=list)      # section kinds in file order: 'scroll' / sequence index


def parse(data):
    if len(data)>MAX_BYTES:raise FormatError('TAM file too large')
    out=Tam();p=0;scroll_seen=False
    while True:
        if p+2>len(data):raise FormatError('TAM has no end marker')
        kind=struct.unpack_from('>h',data,p)[0]
        if kind==-1:break
        if p+4>len(data):raise FormatError('Truncated TAM section')
        size=struct.unpack_from('>h',data,p+2)[0]
        if size<4 or size%2 or p+4+size>len(data):raise FormatError('Invalid TAM section size')
        if kind&1:
            if scroll_seen:raise FormatError('TAM has two scroll sections')
            scroll_seen=True;count=struct.unpack_from('>h',data,p+4)[0]
            if count<0 or 4+count*0x14>size:raise FormatError('Invalid TAM scroll count')
            out.scroll=[struct.unpack_from('>HH4f',data,p+8+i*0x14) for i in range(count)];out.order.append('scroll')
        elif kind&2:
            ident,count=struct.unpack_from('>hh',data,p+4)
            if count<0 or 4+count*4>size:raise FormatError('Invalid TAM sequence')
            out.sequences.append((ident,[struct.unpack_from('>hh',data,p+8+i*4) for i in range(count)],kind));out.order.append(len(out.sequences)-1)
        else:raise FormatError('Unknown TAM section type')
        p+=4+size
    return out


def build(tam):
    out=bytearray();order=list(tam.order)
    if tam.scroll and 'scroll' not in order:order.insert(0,'scroll')
    for i in range(len(tam.sequences)):
        if i not in order:order.append(i)
    for item in order:
        if item=='scroll':
            body=struct.pack('>hh',len(tam.scroll),0)+b''.join(struct.pack('>HH4f',*r) for r in tam.scroll)
            out+=struct.pack('>hh',1,len(body))+body
        else:
            ident,frames,kind=tam.sequences[item]
            body=struct.pack('>hh',ident,len(frames))+b''.join(struct.pack('>hh',*f) for f in frames)
            out+=struct.pack('>hh',kind,len(body))+body
    out+=struct.pack('>h',-1)
    if len(out)>MAX_BYTES:raise FormatError('TAM file too large')
    return bytes(out)


def companion(assets,render):
    """The <stage>.tam beside a <stage>n.rel (map_city00_00n.rel -> map_city00_00.tam)."""
    name=render['name']
    if not name.lower().endswith('n.rel'):return None
    wanted=(name[:-5]+'.tam').lower()
    found=[a for a in assets if a['name'].lower()==wanted and a.get('parent') is None]
    if len(found)>1:raise FormatError('Ambiguous texture animation companion '+wanted)
    return found[0] if found else None
