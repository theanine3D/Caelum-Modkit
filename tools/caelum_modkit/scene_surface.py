"""Source-bound GLB surface exchange; native storage comes from scene_geometry.

IDs are deterministic native corner identities, never editable byte offsets.
UV/color payloads and opt-in static render positions/normals may change. Ownership,
placements and topology stay fixed; shared storage must have consistent values.
"""
from collections import defaultdict,Counter
import math

from .formats import FormatError
from . import scene_geometry as geometry,ninja_reader as ninja
from .scene_normals import TOLERANCE,local_value

ATTRIBUTE='_CAELUM_VERTEX'


def source_vertices(data,name):
    mapping=geometry.GeometryMap(data,name)
    ids={};vertices={};roots=defaultdict(list)
    for triangle in mapping.triangles:
        corners=[]
        for corner,refs in zip(triangle['corners'],triangle['sources']):
            key=(triangle['root'],triangle['node'],triangle['matrix'],tuple(sorted((a,r[0]) for a,r in refs.items())))
            ident=ids.get(key)
            if ident is None:
                ident=len(ids)+1;ids[key]=ident
                vertices[ident]={a:r[0] for a,r in refs.items()}
                vertices[ident]['_matrix']=triangle['matrix']
            corners.append((*corner,ident))
        roots[triangle['root']].append((triangle['texture'],tuple(corners)))
    return roots,(mapping,vertices)


def cycle(ids):return min(tuple(ids[i:]+ids[:i]) for i in range(3))


class Exchange:
    def __init__(self,data,name,traced=None,positions=False,stock=None,normals=False):
        _,(self.mapping,self.vertices)=traced or source_vertices(data,name)
        self.values={};self.positions=positions;self.stock=stock;self.normals=normals

    def compare(self,actual,expected,world=None):
        from .scene_import import srgb
        if set(actual)!=set(expected):raise FormatError('Scene surface materials or topology changed')
        for slot,wanted in expected.items():
            # Permit Blender to collapse a front/back duplicate only when both
            # sides use the very same native identities. Never guess by position.
            reference={};orientations=Counter();groups=defaultdict(set)
            for triangle in wanted:
                ids=[int(c[1][12]) for c in triangle];key=cycle(ids)
                orientations[key]+=1;groups[tuple(sorted(ids))].add(key)
                for corner in triangle:reference[int(corner[1][12])]=corner
            seen=Counter()
            for triangle in actual[slot]:
                ids=[c[1][12] for c in triangle]
                if any(v!=int(v) or v not in reference for v in ids):raise FormatError('Native vertex identity was changed or lost')
                key=cycle([int(v) for v in ids]);seen[key]+=1
                if seen[key]>orientations[key]:raise FormatError('Scene surface topology or winding changed')
                for p,a in triangle:
                    ident=int(a[12]);q,b=reference[ident]
                    moved=max(abs(x-y) for x,y in zip(p,q))>.002
                    if moved and not self.positions:raise FormatError('Export with render positions enabled to edit static render geometry')
                    normal_changed=a[0] and b[0] and max(abs(x-y) for x,y in zip(a[1:4],b[1:4]))>(TOLERANCE if self.normals else .001)
                    if normal_changed and not self.normals:raise FormatError('Export with render normals enabled to edit existing native normals')
                    refs=self.vertices[ident]
                    if self.normals and 10 in refs:
                        if b[0] and not a[0]:raise FormatError('Native normal layer was removed; export Blender Normals')
                        record=self.mapping.records[refs[10]];value=record.value
                        # A zero source vector has no editable direction. Editors
                        # synthesize face normals for it; retain its exact bytes.
                        if normal_changed and math.hypot(*record.value)>1e-12:
                            if world is None:raise FormatError('Missing source instance transform')
                            value=local_value(record,a[1:4],ninja.mul(refs['_matrix'],world),self.stock)
                        self.observe(refs[10],value)
                    if self.positions:
                        record=self.mapping.records[refs[9]];value=record.value
                        if moved:
                            from .character_import import invert3
                            from .scene_positions import encode
                            if world is None:raise FormatError('Missing source instance transform')
                            m=ninja.mul(refs['_matrix'],world);inv=invert3(m)
                            delta=[p[j]*20-m[3][j] for j in range(3)]
                            proposed=tuple(sum(delta[j]*inv[j][i] for j in range(3)) for i in range(3))
                            if self.stock is not None:
                                original=ninja.gx_value(self.stock,record.offset,9,record.count,record.kind,record.fraction)
                                original_world=ninja.point(m,original)
                                if max(abs(p[j]*20-original_world[j]) for j in range(3))<=.04:proposed=original
                            # Discard only matrix inversion noise at exact native
                            # fixed-point codes; edited values must still fit.
                            if record.kind!=4:
                                scale=1<<record.fraction
                                proposed=tuple(round(v*scale)/scale if abs(v*scale-round(v*scale))<.0001 else v for v in proposed)
                            raw=encode(record,proposed)
                            value=ninja.gx_value(raw,0,9,record.count,record.kind,record.fraction)
                        self.observe(refs[9],value)
                    # Blender supplies zero UVs for untextured primitives when
                    # another primitive in the same mesh owns a UV layer.
                    if b[4] and not a[4]:raise FormatError('Scene UV layer was removed')
                    uv=tuple(a[5:7]);color=tuple(a[8:12])
                    if any(not 0<=v<=1 for v in color):raise FormatError('Vertex colors must be between zero and one')
                    if 13 in refs:
                        record=self.mapping.records[refs[13]]
                        value=record.value if max(abs(x-y) for x,y in zip(uv,b[5:7]))<=.000001 else uv
                        self.observe(refs[13],value)
                    elif any(abs(v)>.000001 for v in uv):raise FormatError('Native corner has no UV storage')
                    unchanged=(all(abs(srgb(x)-srgb(y))<=1/255+.00001 for x,y in zip(color[:3],b[8:11])) and abs(color[3]-b[11])<=.0001)
                    if 11 in refs:
                        if not a[7] and any(abs(v-1)>.0001 for v in b[8:12]):raise FormatError('Vertex color layer was removed')
                        record=self.mapping.records[refs[11]]
                        value=record.value if unchanged else tuple(round(v*255) for v in color)
                        self.observe(refs[11],value)
                    elif not unchanged:raise FormatError('Native corner has no vertex color storage')
            if any(not any(seen[k] for k in orientations_) for orientations_ in groups.values()):raise FormatError('Scene surface triangles were removed')

    def observe(self,record,value):
        value=tuple(value)
        if record in self.values and self.values[record]!=value:
            previous=self.values[record]
            attribute=self.mapping.records[record].attribute
            if attribute==10:
                if all(abs(x-y)<=max(1e-30,math.hypot(*previous)*TOLERANCE) for x,y in zip(previous,value)):return
            if attribute==9 and all(abs(x-y)<=max(.0001,max(abs(x),abs(y))*1e-7) for x,y in zip(previous,value)):return
            raise FormatError('Shared native attribute storage has conflicting edits; edit all exported users consistently')
        self.values[record]=value

    def finish(self):
        mapping=self.mapping
        if self.positions or self.normals:
            from .scene_positions import write_values,rebuild
            candidate,changed=write_values(mapping.data,mapping,self.values)
            if not changed:return mapping.data,[],[]
            data,_=rebuild(self.stock if self.stock is not None else mapping.data,candidate,mapping.catalog['source'],derive=True)
            radii={t['model']+0x20 for t in mapping.triangles}|{s['offset']+0x1c for s in mapping.catalog['sections']}
            bounds=[{'offset':at,'radius':ninja.f32(data,at)} for at in sorted(radii) if data[at:at+4]!=mapping.data[at:at+4]]
        else:
            data,changed=geometry.patch(mapping.data,mapping,{i:{'value':v,'approve_shared':True} for i,v in self.values.items()});bounds=[]
        users=set()
        for i in changed:
            for root,*_ in mapping.owners[i]:users.update(mapping.instances[root])
        changes=[{'record':i,'attribute':{9:'Position',10:'Normal',13:'UV',11:'Color'}[mapping.records[i].attribute]} for i in changed]
        changes.extend({'offset':b['offset'],'attribute':'Derived bounds','radius':b['radius']} for b in bounds)
        return data,changes,sorted(users)


def validate_native(stock,data,name):
    """Revalidate project objects before preview/build; reject arbitrary raw REL edits."""
    if data==stock:return data
    if len(data)!=len(stock):raise FormatError('Native scene storage size changed')
    from .scene_positions import rebuild
    return rebuild(stock,data,name)[0]
