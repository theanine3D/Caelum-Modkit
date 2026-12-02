"""Bounded section translation from 8011DD08 /8011CCCC.

The ordinary section's +4 vector is both its draw translation and culling
origin. Translate this vector only, preserving rotation, radius and instances.
Own-list /per-object culling profiles (0x180000) remain unsupported.
"""
import copy,math,struct
from collections import OrderedDict
from threading import Lock

from .formats import FormatError
from .scene_import import Reader,sha
from . import scene_parts

MAX_OFFSET=32768
MAX_COORDINATE=131072
_safe=OrderedDict();_lock=Lock()


def remember(mapping,indices):
    # Cache only the proven-safe section indices, not decoded meshes or bytes.
    # Every lookup still validates all candidate bytes against immutable stock.
    key=(mapping.sha256,mapping.catalog['source'])
    with _lock:
        _safe.setdefault(key,set()).update(indices);_safe.move_to_end(key)
        while len(_safe)>64:_safe.popitem(last=False)


def quick(stock,candidate,name):
    """Fast path for placement-only versions with previously proven safe spans."""
    key=(sha(stock),name)
    with _lock:
        safe=frozenset(_safe.get(key,()))
    if not safe:return None
    catalog=scene_parts.inspect(stock,name);values=vectors(stock,candidate,catalog)
    if not values or not set(values)<=safe:return None
    clean=bytearray(candidate)
    for index in values:
        at=catalog['sections'][index]['offset']+4;clean[at:at+12]=stock[at:at+12]
    return bytes(candidate) if clean==stock else None


def delta(value):
    if not isinstance(value,(tuple,list)) or len(value)!=3 or any(type(v) is not int or abs(v)>MAX_OFFSET for v in value):
        raise FormatError('Section offsets must be three integers between -32768 and 32768 game units')
    return tuple(value)


def point(section,value):
    value=delta(value);old=section['position']
    if not any(value):return None
    if section['flags']&0x180000:raise FormatError('Own-list or per-object culling sections cannot be translated yet')
    if any(abs(v)>MAX_COORDINATE or abs(v+d)>MAX_COORDINATE for v,d in zip(old,value)):
        raise FormatError('Section position exceeds the supported translation range')
    return tuple(v+d for v,d in zip(old,value))


def vectors(stock,candidate,catalog):
    """Read canonical offset vectors without decoding any model geometry."""
    if len(candidate)!=len(stock):raise FormatError('Native scene storage size changed')
    placements={}
    for section in catalog['sections']:
        at=section['offset']+4;raw=candidate[at:at+12];original=stock[at:at+12]
        if raw==original:continue
        new=struct.unpack('>3f',raw)
        if any(not math.isfinite(v) for v in new):raise FormatError('Invalid section position')
        offset=delta(tuple(round(b-a) for a,b in zip(section['position'],new)))
        values=point(section,offset)
        expected=bytearray(original)
        if values is not None:
            for axis,step in enumerate(offset):
                if step:struct.pack_into('>f',expected,axis*4,values[axis])
        if expected!=raw:raise FormatError('Section placement must be a canonical whole-unit translation from stock')
        radius=struct.unpack_from('>f',stock,at+0x18)[0]
        if not math.isfinite(radius) or radius<0:raise FormatError('Invalid section culling radius')
        placements[section['index']]=(raw,offset)
    return placements


def strip(mapping,candidate):
    """Validate positions/aliases and remove them for existing payload checks."""
    placements=vectors(mapping.data,candidate,mapping.catalog);clean=bytearray(candidate)
    spans=None
    for index,(raw,offset) in placements.items():
        section=mapping.catalog['sections'][index];at=section['offset']+4
        owner=(section['offset'],section['offset']+0x34,'section')
        if spans is None:spans=list(mapping._protected)+[(r.offset,r.offset+r.size,'attribute') for r in mapping.records]
        if any(a<at+12 and b>at and (a,b,role)!=owner for a,b,role in spans):
            raise FormatError('Section position aliases unrelated native storage')
        clean[at:at+12]=mapping.data[at:at+12]
    if placements:remember(mapping,placements)
    return bytes(clean),placements


def translate(stock,current,name,index,value):
    if type(index) is not int:raise FormatError('Invalid section index')
    catalog=scene_parts.inspect(stock,name)
    if not 0<=index<len(catalog['sections']):raise FormatError('Invalid section index')
    section=catalog['sections'][index];value=delta(value);values=point(section,value)
    at=section['offset']+4;out=bytearray(current);out[at:at+12]=stock[at:at+12]
    if values is not None:
        for axis,step in enumerate(value):
            if step:struct.pack_into('>f',out,at+axis*4,values[axis])
    from .scene_positions import rebuild
    return rebuild(stock,bytes(out),name)[0]


def offsets(stock,current,name):
    # Informational extraction; canonical payload/alias checks run in rebuild().
    values=vectors(stock,current,scene_parts.inspect(stock,name))
    return {index:value[1] for index,value in values.items()}


def plan(report,asset_id,index,value,reader):
    if type(asset_id) is not int or not 0<=asset_id<len(report['assets']):raise FormatError('Invalid scene asset')
    a=report['assets'][asset_id]
    if a['kind']!='Scene render/set REL' or a['depth']!=0 or len(a['locator'])!=1 or a['locator'][0]['op']!='file':
        raise FormatError('Select a top-level scene render REL')
    stock=reader.read(asset_id,False);current=reader.read(asset_id)
    updated=translate(stock,current,a['name'],index,value);needed={asset_id}
    if updated!=current and updated!=stock:
        from .model_export import candidate_banks
        for bank in candidate_banks(report['assets'],a)[0]:
            reader.read(bank['id'],False)
            while bank['parent'] is not None:bank=report['assets'][bank['parent']]
            needed.add(bank['id'])
    return dict(asset=asset_id,section=index,offset=delta(value),source_sha256=sha(current),stock_sha256=sha(stock),
                updated=updated,snapshots={k:v for k,v in reader.roots.items() if k in needed})


def apply(project,prepared):
    ident=prepared['asset'];a=project.editable_asset(ident)
    if a['kind']!='Scene render/set REL':raise FormatError('Unsupported placement target')
    reader=Reader(project.report,project);stock=reader.read(ident,False);current=reader.read(ident)
    if sha(current)!=prepared['source_sha256'] or sha(stock)!=prepared['stock_sha256']:
        raise FormatError('Scene changed while placement was being edited; reopen the editor')
    expected=translate(stock,current,a['name'],prepared['section'],prepared['offset'])
    if expected!=prepared['updated']:raise FormatError('Placement review does not match native data')
    if expected==current:return False
    before=copy.deepcopy(project.state);edits=dict(project.edits);snapshots=dict(project.state['stock'])
    if expected==stock:edits.pop(str(ident),None)
    else:edits[str(ident)]=project.store(expected)
    from .model_export import candidate_banks
    allowed={ident}
    for bank in candidate_banks(project.report['assets'],a)[0]:
        while bank['parent'] is not None:bank=project.report['assets'][bank['parent']]
        allowed.add(bank['id'])
    for root,data in prepared['snapshots'].items():
        if type(root) is not int or root not in allowed or sha(data)!=project.report['assets'][root]['sha256']:
            raise FormatError('Invalid scene placement dependency snapshot')
        snapshots[str(root)]=project.store(data)
    required=allowed if expected!=stock else {ident}
    if not required<=set(map(int,snapshots)):raise FormatError('Missing placement preview dependency snapshot')
    try:project.state['stock']=snapshots;project.change(edits)
    except Exception:project.state=before;raise
    return True
