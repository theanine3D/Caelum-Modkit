"""Experimental whole-file collision translation, derived from original consumers.

8011EE38 registers the stride-0x18 table. 800279D0 /80027B64 use vertices and
face normals. 800BD9B4 builds face centers at +0x14..+0x1C and squared extent
at +0x20. Translate points/centers only; preserve normals, all extent words,
flags, indices and relocation data. No arbitrary geometry editing is enabled.
"""
import copy,math,struct

from .formats import FormatError
from .scene_collision import Collision
from .chunk_writer import rel_parts
from .scene_import import Reader,sha

MAX_OFFSET=32768
MAX_COORDINATE=131072


def delta(value):
    if not isinstance(value,(tuple,list)) or len(value)!=3 or any(type(v) is not int or abs(v)>MAX_OFFSET for v in value):
        raise FormatError('Collision offsets must be three integers between -32768 and 32768 game units')
    return tuple(value)


def fields(layer):
    """Reject aliased controls, partial points and incompatible shared storage."""
    data=layer.data;limit,slots,trailer=rel_parts(data);root=trailer[4];table=struct.unpack_from('>I',data,root)[0]
    controls=[(root,root+4),(limit,len(data))]+[(s,s+4) for s in slots];points=set()
    if sum(len(m['verts'])+len(m['faces']) for m in layer.meshes)>100000:raise FormatError('Collision translation exceeds the supported geometry budget')
    entries={m['entry_offset'] for m in layer.meshes}
    for at in range(table,root,0x18):
        if at not in entries:controls.append((at,at+0x18))
    for m in layer.meshes:
        at=m['entry_offset'];controls.extend(((at,at+4),(at+0x10,at+0x18),(m['offset'],m['offset']+16)))
        points.add((at+4,'mesh center'))
        for i in range(len(m['verts'])):points.add((m['vertex_offset']+i*12,'vertex'))
        for i in range(len(m['faces'])):
            at=m['face_offset']+i*36;controls.extend(((at,at+0x14),(at+0x20,at+0x24)));points.add((at+0x14,'face center'))
    spans=sorted([(a,b,'control') for a,b in controls]+[(a,a+12,role) for a,role in points])
    end=0;role=None
    for a,b,current in spans:
        if a<end and (current!='control' or role!='control'):raise FormatError('Collision point aliases structural or incompatible native storage')
        if b>end:end=b;role=current
    return sorted(points)


def translate(stock,offset,name):
    offset=delta(offset)
    layer=Collision(stock,name)
    if not any(offset):return bytes(stock)
    points=fields(layer)
    if not any(m['verts'] for m in layer.meshes):raise FormatError('Collision translation requires vertices')
    out=bytearray(stock)
    for at,role in points:
        for axis,step in enumerate(offset):
            old=struct.unpack_from('>f',stock,at+axis*4)[0];new=old+step
            if abs(old)>MAX_COORDINATE or abs(new)>MAX_COORDINATE:raise FormatError('Collision coordinates exceed the supported translation range')
            if step:struct.pack_into('>f',out,at+axis*4,new)
    # Native f32 translation may round very short edges at large coordinates.
    # Refuse a collapsed source triangle rather than retaining its old normal.
    def area(vertices):
        a,b,c=vertices;u=[b[i]-a[i] for i in range(3)];v=[c[i]-a[i] for i in range(3)]
        return sum(x*x for x in (u[1]*v[2]-u[2]*v[1],u[2]*v[0]-u[0]*v[2],u[0]*v[1]-u[1]*v[0]))
    for m in layer.meshes:
        for f in m['faces']:
            old=[m['verts'][i] for i in f['v']];new=[struct.unpack_from('>3f',out,m['vertex_offset']+i*12) for i in f['v']]
            if area(old)>1e-16 and area(new)<=1e-16:raise FormatError('Translation collapses a native collision face')
    return bytes(out)


def offset(stock,candidate,name):
    if len(stock)!=len(candidate):raise FormatError('Native collision storage size changed')
    if stock==candidate:return (0,0,0)
    layer=Collision(stock,name)
    first=next((m for m in layer.meshes if m['verts']),None)
    if first is None:raise FormatError('Collision translation requires vertices')
    at=first['vertex_offset'];old=first['verts'][0];new=struct.unpack_from('>3f',candidate,at)
    if any(not math.isfinite(v) for v in new):raise FormatError('Invalid collision translation')
    result=delta(tuple(round(b-a) for a,b in zip(old,new)))
    if translate(stock,result,name)!=candidate:raise FormatError('Collision contains edits outside one canonical whole-file translation')
    return result


def validate_native(stock,candidate,name):
    offset(stock,candidate,name)
    return candidate


def plan(report,asset_id,value,reader):
    if type(asset_id) is not int or not 0<=asset_id<len(report['assets']):raise FormatError('Invalid collision asset')
    asset=report['assets'][asset_id]
    if asset['kind']!='Scene collision REL' or asset['depth']!=0 or len(asset['locator'])!=1 or asset['locator'][0]['op']!='file':raise FormatError('Select a top-level collision REL')
    original=reader.read(asset_id,False);current=reader.read(asset_id);value=delta(value)
    return {'asset':asset_id,'source_sha256':sha(current),'stock_sha256':sha(original),'offset':value,
            'updated':translate(original,value,asset['name']),'stock':original}


def apply(project,prepared):
    ident=prepared['asset'];asset=project.editable_asset(ident)
    if asset['kind']!='Scene collision REL':raise FormatError('Unsupported collision target')
    reader=Reader(project.report,project);stock=reader.read(ident,False);current=reader.read(ident)
    if sha(current)!=prepared['source_sha256'] or sha(stock)!=prepared['stock_sha256']:raise FormatError('Collision changed while translation was being edited; reopen the editor')
    updated=validate_native(stock,prepared['updated'],asset['name'])
    if offset(stock,updated,asset['name'])!=delta(prepared['offset']) or prepared['stock']!=stock:raise FormatError('Collision translation review does not match native data')
    if updated==current:return False
    edits=dict(project.edits);snapshots=dict(project.state['stock'])
    if updated==stock:edits.pop(str(ident),None)
    else:edits[str(ident)]=project.store(updated)
    snapshots[str(ident)]=project.store(stock);before=copy.deepcopy(project.state)
    try:project.state['stock']=snapshots;project.change(edits)
    except Exception:project.state=before;raise
    return True
