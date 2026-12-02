"""Constrained static render-position writes with derived conservative radii.

Model centre +0x14/radius +0x20: port 80316D9C (nj_rndb.c).
Section centre +4/radius +0x1C and special culling: original 8011CCCC
(TScene_CullVisibleObjects, cull_scene.c; its readable draft is unregistered).
Model/node centers and collision stay unchanged. Section placement translations
are validated separately against immutable stock before payload checks.
"""
import math
import struct
from collections import defaultdict
from bisect import bisect_left

from . import scene_geometry as geometry,ninja_reader as ninja
from .formats import FormatError


def encode(record,value):
    if record.attribute==10:
        from .scene_normals import encode as normal_encode
        return normal_encode(record,value)
    if record.attribute!=9:return geometry.encode(record,value)
    try:value=tuple(value)
    except TypeError as error:raise FormatError('Invalid native position') from error
    if len(value)!=3 or any(type(v) not in (int,float) or not math.isfinite(v) for v in value):raise FormatError('Invalid native position')
    if value==record.value:return record.raw
    width=2+record.count
    if width==2 and value[2]!=0:raise FormatError('Native XY positions cannot store Z')
    try:
        if record.kind==4:
            raw=struct.pack('>'+'f'*width,*value[:width])
            if any(not math.isfinite(v) for v in struct.unpack('>'+'f'*width,raw)):raise ValueError('overflow')
            raw=b''.join(record.raw[i*4:i*4+4] if value[i]==record.value[i] else raw[i*4:i*4+4] for i in range(width))
        else:
            scaled=[v*(1<<record.fraction) for v in value[:width]]
            if any(v!=round(v) for v in scaled):raise ValueError('quantization')
            raw=struct.pack('>'+{0:'B',1:'b',2:'H',3:'h'}[record.kind]*width,*(int(v) for v in scaled))
        return raw
    except (KeyError,ValueError,OverflowError,struct.error) as error:raise FormatError('Position is not representable in the native format') from error


def write_values(data,mapping,values):
    """Prepare attribute payloads only; rebuild() must validate and derive bounds."""
    if geometry.digest(data)!=mapping.sha256:raise FormatError('Stale position source map')
    out=bytearray(data);changed=[];blocked=mapping.blocked()
    for ident,value in values.items():
        if type(ident) is not int or not 0<=ident<len(mapping.records):raise FormatError('Unknown native position record')
        record=mapping.records[ident];raw=encode(record,value)
        if raw==record.raw:continue
        if ident in blocked:raise FormatError('Position overlaps native control or incompatible attribute storage')
        out[record.offset:record.offset+record.size]=raw;changed.append(ident)
    return bytes(out),changed


def radius_bytes(original,required):
    if not math.isfinite(original) or original<0 or not math.isfinite(required):raise FormatError('Invalid native culling radius')
    if required<=original:return struct.pack('>f',original)
    # Expand outward, including a margin for the runtime's single-precision
    # matrix/distance arithmetic. Never shrink an original culling volume.
    required+=max(.0001,required*.000001)
    try:
        raw=struct.pack('>f',required);v=struct.unpack('>f',raw)[0]
        if v<required:raw=struct.pack('>I',struct.unpack('>I',raw)[0]+1)
        if not math.isfinite(struct.unpack('>f',raw)[0]):raise ValueError('overflow')
        return raw
    except (ValueError,OverflowError,struct.error) as error:raise FormatError('Derived culling radius exceeds native float range') from error


class Spans:
    def __init__(self,mapping):
        spans=[(a,b,role) for a,b,role in mapping._protected]
        spans.extend((r.offset,r.offset+r.size,'attribute') for r in mapping.records)
        self.spans=sorted(spans);self.starts=[a for a,b,role in self.spans]
        self.maximum=max((b-a for a,b,role in spans),default=0)

    def check(self,offset,owner):
        lo=bisect_left(self.starts,offset-self.maximum)
        hi=bisect_left(self.starts,offset+4)
        for a,b,role in self.spans[lo:hi]:
            if b>offset and (a,b,role)!=owner:raise FormatError('Derived bound overlaps unrelated native storage')


def rebuild(stock,candidate,name,*,derive=False):
    """Canonical native render edit from immutable stock; no IO/project mutation.

Canonical whole-unit section translations, existing position/normal/UV/color
payloads and automatically derived radius words may differ. derive=True discards incoming radius words and computes them afresh;
the default additionally requires those words to match exactly. Stock restoration
restores original raw bounds rather than retaining radii from previous edits.
"""
    if candidate==stock:return bytes(stock),[]
    if len(candidate)!=len(stock):raise FormatError('Native scene storage size changed')
    from .scene_placement import quick,strip
    cached=quick(stock,candidate,name)
    if cached is not None:return cached,[]
    mapping=geometry.GeometryMap(stock,name);values={}
    candidate,placements=strip(mapping,candidate)
    if candidate==stock:
        # A placement-only edit has already passed point/control alias checks.
        # Avoid sorting every vertex span and rebuilding unrelated mesh bounds.
        out=bytearray(stock)
        for index,(raw,offset) in placements.items():
            at=mapping.catalog['sections'][index]['offset']+4
            out[at:at+12]=raw
        return bytes(out),[]
    for i,r in enumerate(mapping.records):
        if candidate[r.offset:r.offset+r.size]!=r.raw:
            if r.attribute not in (9,10,11,13):raise FormatError('Unsupported native attribute edit')
            values[i]=ninja.gx_value(candidate,r.offset,r.attribute,r.count,r.kind,r.fraction)
    prepared,changed=write_values(stock,mapping,values);out=bytearray(prepared)
    moved={i for i in changed if mapping.records[i].attribute==9};bounds=[]
    normals={i for i in changed if mapping.records[i].attribute==10}
    if normals:
        normal_roots={root for i in normals for root,*_ in mapping.owners[i]}
        if any(p['kind']!='static' for p in mapping.catalog['instances'] if p['object'] in normal_roots):raise FormatError('Animated or shared animated normals are not editable')
        if any(role=='object' and ninja.u32(stock,a)&8 and ninja.u32(stock,a+4) for a,b,role in mapping._protected):raise FormatError('Hidden model ownership must be mapped before normal edits')
        traced=defaultdict(set)
        for t in mapping.triangles:
            for refs in t['sources']:
                if 10 in refs and refs[10][0] in normals:traced[refs[10][0]].add((t['root'],t['node'],t['model'],t['mesh']))
        if any(mapping.owners[i]-traced[i] for i in normals):raise FormatError('Normal has line/point or unassembled geometry users')
    models={model for i in moved for root,node,model,mesh in mapping.owners[i]}
    roots={root for i in moved for root,node,model,mesh in mapping.owners[i]}
    selected=[p for p in mapping.catalog['instances'] if p['object'] in roots]
    if any(p['kind']!='static' for p in selected):raise FormatError('Animated or shared animated positions are not editable')
    if any(mapping.catalog['sections'][p['section']]['flags']&0x180000 for p in selected):raise FormatError('Scripted or per-object scene culling requires placement support before position edits')
    if moved:
        if any(role=='object' and ninja.u32(stock,a)&8 and ninja.u32(stock,a+4) for a,b,role in mapping._protected):
            raise FormatError('Hidden model ownership must be mapped before position edits')
        guard=Spans(mapping);local=defaultdict(set);world=defaultdict(set)
        traced=defaultdict(set)
        sections=defaultdict(list)
        for p in selected:sections[p['object']].append(mapping.catalog['sections'][p['section']])
        for t in mapping.triangles:
            if t['model'] not in models:continue
            corners=[]
            for corner,refs in zip(t['corners'],t['sources']):
                ident=refs[9][0];r=mapping.records[ident]
                if ident in moved:traced[ident].add((t['root'],t['node'],t['model'],t['mesh']))
                v=ninja.gx_value(out,r.offset,9,r.count,r.kind,r.fraction);local[t['model']].add(v)
                p=ninja.point(t['matrix'],v);corners.append(p)
                for section in sections[t['root']]:
                    world[section['index']].add(ninja.point(section['matrix'],p))
            def area(points):
                a,b,c=points;u=[b[i]-a[i] for i in range(3)];v=[c[i]-a[i] for i in range(3)]
                return sum(x*x for x in (u[1]*v[2]-u[2]*v[1],u[2]*v[0]-u[0]*v[2],u[0]*v[1]-u[1]*v[0]))
            if area([c[0] for c in t['corners']])>1e-16 and area(corners)<=1e-16:raise FormatError('Position edit collapses a source triangle')
        if any(mapping.owners[i]-traced[i] for i in moved):
            raise FormatError('Position has line/point or unassembled geometry users that need dedicated bounds mapping')
        def write_bound(offset,center,points,owner):
            mapping.bounds(offset,4);guard.check(offset,owner)
            if any(not math.isfinite(v) for v in center):raise FormatError('Nonfinite native bound centre')
            required=max((math.dist(center,p) for p in points),default=0)
            raw=radius_bytes(ninja.f32(stock,offset),required)
            if raw!=stock[offset:offset+4]:
                out[offset:offset+4]=raw;bounds.append({'offset':offset,'radius':struct.unpack('>f',raw)[0]})
        for model,points in local.items():
            write_bound(model+0x20,struct.unpack_from('>3f',stock,model+0x14),points,(model,model+0x24,'model'))
        for index,points in world.items():
            section=mapping.catalog['sections'][index];at=section['offset']
            write_bound(at+0x1c,section['position'],points,(at,at+0x34,'section'))
    # No unrelated change can enter the output. Old derived bounds may be
    # discarded when planning subsequent edits, including a return to stock.
    expected=bytearray(candidate)
    if derive:
        radii={t['model']+0x20 for t in mapping.triangles}|{s['offset']+0x1c for s in mapping.catalog['sections']}
        for at in radii:expected[at:at+4]=out[at:at+4]
    if out!=expected:raise FormatError('Native scene contains changes outside supported payloads or canonical derived bounds')
    for index,(raw,offset) in placements.items():
        at=mapping.catalog['sections'][index]['offset']+4
        out[at:at+12]=raw
    return bytes(out),bounds
