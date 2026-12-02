"""Opt-in scene culling with independent bounds for static model instances.

Native layout/draw: 8011DD08, 8011D980, 8038B140. The 32-byte prefix before
the copied fmt header is a Caelum extension, not a field in the native format.
Only ZIP output is extended; project geometry/provenance stays editable.
"""
import copy
import json
import math
import struct
from pathlib import PurePosixPath

from . import ninja_reader as nj, scene_parts
from .chunk_writer import rel_parts, rel_pack
from .formats import FormatError

SPEC = 'caelum_scene_culling.json'
KIND = 'Scene culling settings'
MAGIC = b'CAELUM_SCENE_3D\0'
MAX_SECTIONS = 4096


def distance(value):
    if type(value) not in (int, float) or not math.isfinite(value) or not 1 <= value <= 100000:
        raise FormatError('Culling distance must be between 1 and 100000 game units')
    return float(value)


def settings(project, report=None):
    if project is None:return {}
    a = next((a for a in (report or project.report)['assets'] if a['name'] == SPEC), None)
    key = str(a['id']) if a else ''
    if key not in project.edits:return {}
    doc = json.loads(project.object(project.edits[key]).decode('utf-8'))
    if doc.get('schema') != 1 or not isinstance(doc.get('scenes'), dict):
        raise FormatError('Invalid scene culling settings')
    out = {}
    for name, value in doc['scenes'].items():
        if '/' in name or '\\' in name or not name.lower().endswith('n.rel') or name.lower() in out:
            raise FormatError('Invalid scene culling target')
        out[name.lower()] = distance(value)
    return out


def configure(project, asset_id, enabled, value=800):
    a = project.report['assets'][asset_id]
    if a['kind'] != 'Scene render/set REL' or a['depth'] != 0:
        raise FormatError('Select a top-level scene render REL')
    # Reject unsupported-only scenes now, rather than failing after ZIP review.
    if enabled:build(project.asset_bytes(asset_id), distance(value))
    have = settings(project);name = PurePosixPath(a['name']).name.lower()
    if enabled:have[name] = distance(value)
    else:have.pop(name, None)
    if have == settings(project):return False
    before = copy.deepcopy(project.state)
    try:
        spec = next((x for x in project.report['assets'] if x['name'] == SPEC), None)
        if have:
            raw = json.dumps({'schema':1, 'scenes':have}, sort_keys=True).encode('utf-8')
            project.add_files([(SPEC, KIND, raw, {'category':'Scenes'})])
        elif spec:
            edits = dict(project.edits);edits.pop(str(spec['id']), None)
            project.change(edits, removing=(str(spec['id']),))
    except Exception:
        project.state = before
        raise
    return True


def build(data, limit):
    """Attach model bounds while preserving section keys, geometry and draw order.

    Expand only the coarse section radius so its XZ/origin test cannot reject
    an eligible nearby model before the host applies the model's 3-D bounds.
    Moving/effect/special-profile entries remain on the native draw path.
    """
    limit = distance(limit);catalog = scene_parts.inspect(data, 'scene')
    end, pointers, trailer = rel_parts(data);pointers = set(pointers)
    header = catalog['header']
    if header >= 32 and data[header-32:header-16] == MAGIC:
        raise FormatError('This scene already contains built culling data; edit the project source instead')
    out = bytearray(data[:end]);extensions = [];sections = []
    def put(raw):
        out.extend(bytes((-len(out)) % 4));at = len(out);out.extend(raw);return at
    for section in catalog['sections']:
        record = bytearray(data[section['offset']:section['offset']+0x34])
        sections.append(record)
        if section['flags'] & 0x180000:continue
        first = len(extensions)
        coarse = struct.unpack_from('>f',record,28)[0]
        if not math.isfinite(coarse) or coarse < 0:raise FormatError('Nonfinite scene culling bounds')
        for part in section['parts']:
            if part['kind'] != 'static' or not part['object'] or part['flags'] & 0x200:continue
            lo = [math.inf]*3;hi = [-math.inf]*3;triangles = 0
            def add(texture, corners):
                nonlocal triangles
                triangles += 1
                if triangles > 500000:raise FormatError('Scene culling geometry exceeds limits')
                for corner in corners:
                    for axis, v in enumerate(corner[0]):
                        if not math.isfinite(v):raise FormatError('Nonfinite scene culling bounds')
                        lo[axis] = min(lo[axis],v);hi[axis] = max(hi[axis],v)
            nj.read_object(data, part['object'], section['matrix'], add, 'gx')
            if not triangles:continue
            world = tuple((a+b)/2 for a,b in zip(lo,hi))
            radius = math.dist(lo,hi)/2*1.0001+0.01
            rounded = struct.unpack('>3f',struct.pack('>3f',*world))
            radius += math.dist(world,rounded)
            if radius > 1000000 or any(abs(v) > 1000000 for v in world):
                raise FormatError('Scene culling bounds exceed supported coordinates')
            extensions.append((section['index'],part['ordinal'],*world,radius,limit,0))
            # Triangle inequality: every camera within the model sphere + range
            # lies inside this section circle. Native cone/far checks cannot
            # pre-empt the model's bounds-aware 3-D range test.
            coarse = max(coarse,math.dist(world,section['position'])+radius+limit+1)
        struct.pack_into('>f',record,28,coarse)
        if len(extensions) != first:
            # Some scenes share one entry list between transformed instances.
            # Give each section its own list so transient skips cannot affect
            # another instance. Models and their vertex storage stay shared.
            old = nj.u32(data,section['offset']+32)
            size = nj.u32(data,section['offset']+40)*16
            listing = put(data[old:old+size])
            for offset in range(0,size,4):
                if old+offset in pointers:pointers.add(listing+offset)
            struct.pack_into('>I',record,32,listing)
    if not extensions:raise FormatError('This scene has no supported static scenery to cull')
    if len(extensions)>MAX_SECTIONS:raise FormatError('Too many scene culling sections')
    table = put(b''.join(sections))
    for i,section in enumerate(catalog['sections']):
        for offset in range(0,0x34,4):
            if section['offset']+offset in pointers:pointers.add(table+i*0x34+offset)
    entries = put(b''.join(struct.pack('>II5fI',*r) for r in extensions))
    prefix = put(MAGIC+struct.pack('>4I',1,len(extensions),entries,0))
    pointers.add(prefix+24)
    new_header = put(data[header:header+24])
    assert new_header == prefix+32
    for offset in range(0,24,4):
        if header+offset in pointers:pointers.add(new_header+offset)
    struct.pack_into('>I',out,new_header+16,table);pointers.add(new_header+16)
    trailer[4] = new_header
    result = rel_pack(out,pointers,trailer)
    scene_parts.inspect(result,'scene')
    return result


def pack_outputs(project, outputs, manifest):
    for name, limit in settings(project).items():
        candidates = [a for a in project.report['assets'] if a['depth']==0 and
                      PurePosixPath(a['name']).name.lower()==name and a['kind']=='Scene render/set REL']
        matches = [a for a in candidates if not project.is_new_file(a['id']) or project.new_file_present(a['id'])]
        # Removed custom scenes are absent from this build; Undo can restore
        # their scene files and the same settings without orphaned outputs.
        if candidates and not matches:continue
        if len(matches)!=1:raise FormatError('Scene culling target is missing or ambiguous: '+name)
        a = matches[0];base = PurePosixPath(a['name']).name
        data = outputs[name][1] if name in outputs else project.asset_bytes(a['id'])
        compiled = build(data,limit);outputs[name] = (base,compiled)
        from .scene_import import sha
        manifest[:] = [m for m in manifest if m.get('entry','').lower()!=name]
        manifest.append({'path':a['name'],'entry':base,'scene_culling':True,'bytes':len(compiled),'sha256':sha(compiled)})
