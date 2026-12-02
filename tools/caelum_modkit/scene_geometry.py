"""Native scene GX source map and experimental, size-preserving surface writer.

Array/model/material layout: ports 8038AAA0 (ninja_draw.c), 8038ABBC
(ninja_model.c), 8038A284/80389C7C (ninja_matcmd.c). REL boundary and
relocation slots use chunk_writer.rel_parts, from port 8004D334.
GX index/direct payloads use the established ninja_reader GPU decoder;
this strict tracing path refuses state-changing display commands it cannot model.
The scene_surface/scene_import modules integrate this writer with GLB projects.
Position writes use the separate scene_positions derived-bounds validator;
normal writes use scene_normals through that same validator. Only representable UV/color edits
are supported by this constrained writer; every other byte stays exact.
"""
from collections import Counter,defaultdict
from dataclasses import dataclass
import hashlib
import math
import struct

from .formats import FormatError
from . import ninja_reader as ninja,scene_parts
from .chunk_writer import rel_parts


def digest(data):return hashlib.sha256(data).hexdigest()


@dataclass(frozen=True)
class Attribute:
    offset:int
    attribute:int
    count:int
    kind:int
    fraction:int
    size:int
    raw:bytes
    value:tuple


class GeometryMap:
    """Immutable source bytes; records and triangles bind every corner to native storage.

    Roots are mapped once, including hidden-by-section entries. A shared storage
    record lists all root/model/mesh owners, even if its scene entry was filtered
    from the default preview. Offsets are file offsets before runtime relocation.
    """
    def __init__(self,data,source):
        self.data=bytes(data);self.sha256=digest(data)
        self.catalog=scene_parts.inspect(self.data,source)
        self.limit,slots,trailer=rel_parts(self.data)
        self.records=[];self.triangles=[];self.owners=defaultdict(set)
        self.references=Counter();self._keys={};self._protected=set()
        self.root=self.node=self.model=self.mesh=None
        self.protect(self.catalog['header'],0x18,'scene header')
        for slot in slots:
            self.protect(slot,4,'relocated pointer')
        for section in self.catalog['sections']:
            self.protect(section['offset'],0x34,'section')
            for part in section['parts']:
                self.protect(part['offset'],0x20 if part['kind']=='animated' else 0x10,'instance')
        self.instances=defaultdict(list)
        for part in self.catalog['instances']:
            if part['object']:self.instances[part['object']].append(part['id'])
        for root in sorted(self.instances):
            self.root=root
            ninja.read_object(self.data,root,ninja.identity(),lambda *_:None,'gx',source=self)
        self.root=None
        # A separate normal-path read verifies tracing changed no emitted geometry.
        # Kept in verify(), rather than doubling every mapping call's work.
        self._blocked=None

    @staticmethod
    def fail(message):raise FormatError(message)

    def bounds(self,offset,size):
        if type(offset) is not int or type(size) is not int or offset<0 or size<0 or offset+size>self.limit:
            self.fail('Native geometry points outside the REL data area')

    def protect(self,offset,size,role):
        self.bounds(offset,size)
        if size:self._protected.add((offset,offset+size,role))

    def attribute(self,offset,attribute,count,kind,fraction,mode,slot,index):
        if attribute==ninja.GX_CLR0:
            if kind not in (0,1,2,5) or count not in (0,1):self.fail('Unsupported packed GX color encoding')
        elif kind not in range(5) or fraction not in range(32) or count not in ((0,) if attribute==ninja.GX_NRM else (0,1)):
            self.fail('Unsupported GX attribute encoding')
        size=ninja.gx_size(attribute,count,kind);self.bounds(offset,size)
        value=ninja.gx_value(self.data,offset,attribute,count,kind,fraction)
        if value is None or not all(math.isfinite(v) for v in value):self.fail('Nonfinite native geometry attribute')
        key=(offset,attribute,count,kind,fraction)
        ident=self._keys.get(key)
        if ident is None:
            if len(self.records)>=2000000:self.fail('Native geometry attribute budget exceeded')
            ident=len(self.records);self._keys[key]=ident
            self.records.append(Attribute(offset,attribute,count,kind,fraction,size,self.data[offset:offset+size],value))
        self.owners[ident].add((self.root,self.node,self.model,self.mesh));self.references[ident]+=1
        return (ident,slot,index,mode)

    def triangle(self,texture,corners,matrix):
        if len(self.triangles)>=500000:self.fail('Native geometry triangle budget exceeded')
        scene_parts.validate_corners(tuple(c[:4] for c in corners))
        self.triangles.append({'root':self.root,'node':self.node,'model':self.model,'mesh':self.mesh,'texture':texture,
                              'matrix':tuple(tuple(row) for row in matrix),
                              'corners':tuple(c[:4] for c in corners),'sources':tuple(c[4] for c in corners)})

    def blocked(self):
        """Record ids overlapping control data or differently interpreted attributes."""
        if self._blocked is not None:return self._blocked
        bad=set();intervals=sorted((r.offset,r.offset+r.size,i) for i,r in enumerate(self.records))
        # Merge controls first. Most REL controls are adjacent pointer words.
        controls=[]
        for a,b,_ in sorted(self._protected):
            if controls and a<=controls[-1][1]:controls[-1]=(controls[-1][0],max(b,controls[-1][1]))
            else:controls.append((a,b))
        k=0;active=[]
        for a,b,i in intervals:
            while k<len(controls) and controls[k][1]<=a:k+=1
            if k<len(controls) and controls[k][0]<b:bad.add(i)
            active=[(end,j) for end,j in active if end>a]
            for end,j in active:bad.update((i,j))
            active.append((b,i))
        self._blocked=frozenset(bad);return self._blocked

    def summary(self):
        counts=Counter(str(r.attribute) for r in self.records)
        formats=Counter(f'{r.attribute}:{r.count}:{r.kind}:{r.fraction}' for r in self.records)
        shared=[i for i,owners in self.owners.items() if len(owners)>1 or any(len(self.instances[root])>1 for root,*_ in owners)]
        return {'source':self.catalog['source'],'sha256':self.sha256,'roots':len(self.instances),
                'instances':sum(map(len,self.instances.values())),'triangles':len(self.triangles),
                'attributes':len(self.records),'by_attribute':dict(counts),'formats':dict(formats),
                'shared_attributes':len(shared),'blocked_attributes':len(self.blocked()),
                'scope':'Native base GX storage, including filtered entries; animated entries in rest pose. No array hooks or script props.'}

    def verify(self):
        """Compare tracing to established reader, including corner order and transforms."""
        grouped=defaultdict(list)
        for triangle in self.triangles:grouped[triangle['root']].append((triangle['texture'],triangle['corners']))
        for root in self.instances:
            plain=[]
            ninja.read_object(self.data,root,ninja.identity(),lambda t,c:plain.append((t,c)),'gx')
            if plain!=grouped[root]:self.fail('Geometry tracing differs from the native preview reader')
        for triangle in self.triangles:
            for corner,refs in zip(triangle['corners'],triangle['sources']):
                for attr,ref in refs.items():
                    r=self.records[ref[0]];v=ninja.gx_value(self.data,r.offset,attr,r.count,r.kind,r.fraction)
                    expected=ninja.point(triangle['matrix'],v) if attr==9 else ninja.vector(triangle['matrix'],v) if attr==10 else v
                    actual=corner[{9:0,10:1,13:2,11:3}[attr]]
                    if actual!=expected:self.fail('Native corner does not reconstruct from its mapped storage')
        return True


def encode(record,value):
    """Encode representable surface values, preserving original bytes on no-op."""
    try:value=tuple(value)
    except TypeError as error:raise FormatError('An attribute edit must contain component values') from error
    if len(value)!=len(record.value) or any(type(v) not in (int,float) or not math.isfinite(v) for v in value):
        raise FormatError('Invalid native attribute edit')
    if value==record.value:return record.raw
    if record.attribute not in (ninja.GX_TEX0,ninja.GX_CLR0):
        raise FormatError('Position/normal editing requires bounds and collision validation')
    try:
        if record.attribute==ninja.GX_CLR0:
            if any(type(v) is not int or not 0<=v<=255 for v in value):raise ValueError('color')
            if record.kind==0:
                r,g,b,a=value
                if a!=255:raise ValueError('alpha')
                raw=struct.pack('>H',(round(r*31/255)<<11)|(round(g*63/255)<<5)|round(b*31/255))
            elif record.kind in (1,2):
                if value[3]!=255:raise ValueError('alpha')
                raw=bytes(value[:3])+(record.raw[3:] if record.kind==2 else b'')
            else:raw=bytes(value)
        else:
            width=1+record.count
            if width==1 and value[1]!=0:raise ValueError('missing T component')
            values=value[:width]
            if record.kind==4:
                raw=struct.pack('>'+('f'*width),*values)
                if any(not math.isfinite(v) for v in struct.unpack('>'+('f'*width),raw)):raise ValueError('float overflow')
            else:
                integers=[v*(1<<record.fraction) for v in values]
                if any(v!=round(v) for v in integers):raise ValueError('fixed-point rounding')
                raw=struct.pack('>'+({0:'B',1:'b',2:'H',3:'h'}[record.kind]*width),*(int(v) for v in integers))
        if len(raw)!=record.size:raise ValueError('size')
        if record.attribute==ninja.GX_CLR0 and ninja.gx_value(raw,0,record.attribute,record.count,record.kind,record.fraction)!=value:
            raise ValueError('packed color rounding')
        return raw
    except (ValueError,OverflowError,struct.error) as error:
        raise FormatError('Edit cannot be represented exactly by the existing native attribute format') from error


def patch(data,mapping,updates):
    """Native UV/color patch; no file IO or project mutations.

    IDs are from this source map, never user-supplied byte offsets. Shared users
    must all be acknowledged using approve_shared=True in each changed edit.
    Updates: {id: {'value': components, 'approve_shared': bool}}.
    """
    if digest(data)!=mapping.sha256:raise FormatError('Native geometry map is stale or belongs to another source')
    if not isinstance(updates,dict):raise FormatError('Invalid native attribute updates')
    prepared={};changed=[]
    blocked=mapping.blocked()
    for ident,edit in updates.items():
        if type(ident) is not int or not 0<=ident<len(mapping.records) or not isinstance(edit,dict) or 'value' not in edit:
            raise FormatError('Unknown native geometry record')
        record=mapping.records[ident];raw=encode(record,edit['value'])
        if raw==record.raw:continue
        if ident in blocked:raise FormatError('Native attribute overlaps structural or differently interpreted data')
        owners=mapping.owners[ident]
        shared=len(owners)>1 or any(len(mapping.instances[root])>1 for root,*_ in owners)
        if shared and edit.get('approve_shared') is not True:raise FormatError('Native attribute is shared; acknowledge all mapped users before changing it')
        prepared[ident]=raw;changed.append(ident)
    if not prepared:return bytes(data),[]
    out=bytearray(data)
    for ident,raw in prepared.items():
        r=mapping.records[ident];out[r.offset:r.offset+r.size]=raw
    return bytes(out),changed
