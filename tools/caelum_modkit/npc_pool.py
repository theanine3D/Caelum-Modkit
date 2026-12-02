"""New NPCs from the free NPC pool: 21 NPC classes in the city's type table that no set on the disc places.

Facts (pso_ep3_caelum_modkit_npc_pool.md, proven in game on the Hunters chapter 2 city):
- A placement names a class by its type id in the area's table (quest_types.json, table 0x80438CE0); the classes'
  constructors are referenced only by these tables, so nothing else spawns them.
- The city loads every NPC class's files at area load (placed or not), so a free class costs nothing extra.
- Every humanoid NPC model, including the 35 unused ones, has the same 64-node tree as the town NPC motions; a model
  copied into a free class's files plays that class's motion group (motion_catalog.TOWN_GROUPS).

A new NPC = one free slot (its type id) + a model and textures written into that slot's own files + a name the
Modkit shows. The game has no NPC names; the name lives in the project (state "npc_slots"). A slot counts as a new
NPC only while its model edit is in the project, so Undo of the wizard's step frees it again.
"""
import copy, hashlib, time

from .formats import FormatError
from . import quest_sets as qs

AREA = '0'                    # the story chapters' and the free-battle city's NPC table
# (type id, class) of the classes the city table spawns and no disc set places (counted over all 114 sets).
SLOTS = ((1, 'TObjNpcFemaleBase'), (2, 'TObjNpcFemaleChild'), (3, 'TObjNpcFemaleDwarf'), (5, 'TObjNpcFemaleMacho'),
         (6, 'TObjNpcFemaleOld'), (7, 'TObjNpcFemaleTall'), (8, 'TObjNpcMaleBase'), (11, 'TObjNpcMaleFat'),
         (12, 'TObjNpcMaleMacho'), (13, 'TObjNpcMaleOld'), (14, 'TObjNpcMaleTall'), (25, 'TObjNpcSoldierBase'),
         (26, 'TObjNpcSoldierMacho'), (27, 'TObjNpcGovernorBase'), (33, 'TObjNpcHHM00'), (34, 'TObjNpcNHW00'),
         (38, 'TObjNpcARW00'), (39, 'TObjNpcHFW00'), (40, 'TObjNpcNFM00'), (41, 'TObjNpcNFW00'), (49, 'TObjNpcNFM01'))
GROUP_NAMES = {'A': 'Female motions', 'B': 'Male motions', 'HFW00': 'HFW00 motions'}
# Default motion group for an unused model (the Modkit cannot tell a body's build; the wizard lets the user change it).
MALE_UNUSED = ('n_hakase_i', 'n_leo_w', 'n_paganini_t', 'ncman', 'gunsinei', 'npc_c01', 'npc_d00', 'npc_e00')
SKELETON_NODES = 64


def group_of(cls):
    from .motion_catalog import town_group
    return town_group(cls)


def slots(characters):
    """[{type, cls, entry (field_npcs index), npc, kind, group}] of the free slots, in table order."""
    rows = []
    for type_id, cls in SLOTS:
        index = next((i for i, n in enumerate(characters['field_npcs']) if n['cls'] == cls and not n.get('unused')), None)
        if index is None:raise FormatError(f'{cls} is missing from the NPC catalog')
        npc = characters['field_npcs'][index]
        rows.append({'type': type_id, 'cls': cls, 'entry': index, 'npc': npc, 'kind': npc['kind'], 'group': group_of(cls),
                     'label': npc['name']})
    return rows


def _edited(project, npc):
    edits = project.edits if project is not None else {}
    return str(npc['model_asset']) in edits or (npc.get('texture_asset') is not None and str(npc['texture_asset']) in edits)


def names(project, characters=None):
    """{type id: record} of the project's new NPCs whose slot model edit is in the project (Undo frees a slot)."""
    if project is None:return {}
    kept = project.state.get('npc_slots') or {}
    out = {}
    for key, record in kept.items():
        if characters is not None:
            slot = next((s for s in slots(characters) if s['type'] == int(key)), None)
            if slot is None or not _edited(project, slot['npc']):continue
        elif str(record.get('model_asset')) not in project.edits:
            continue
        out[int(key)] = record
    return out


def publish_names(project, characters=None):
    """Make the placement editors and set summaries show new NPCs by name (quest_sets.CUSTOM_NAMES)."""
    qs.CUSTOM_NAMES.clear()
    for type_id, record in names(project, characters).items():
        qs.CUSTOM_NAMES[type_id] = record['name']
    return dict(qs.CUSTOM_NAMES)


def status(report, project, characters, placements=None):
    """[(slot, state, text)] per slot: 'free', 'new' (a new NPC of this project), 'placed' (the project places the
    class with its stock look), 'edited' (its model was replaced another way)."""
    if placements is None:
        from . import npc_links
        from .scene_import import Reader
        placements = npc_links.placements(report, Reader(report, project), characters['field_npcs'])
    named = names(project, characters)
    out = []
    for slot in slots(characters):
        if slot['type'] in named:
            out.append((slot, 'new', f'new NPC "{named[slot["type"]]["name"]}"'))
        elif placements.get(slot['entry']):
            out.append((slot, 'placed', f'placed {len(placements[slot["entry"]])} time(s) by your project with its own look'))
        elif _edited(project, slot['npc']):
            out.append((slot, 'edited', 'its model or textures were replaced in your project'))
        else:
            out.append((slot, 'free', 'free'))
    return out


def sources(characters):
    """[(field_npcs index, label)] of models a new NPC can start from: the unused NPCs first, then the field NPCs on
    the town skeleton (not the walking mekas or the hero-side Governor, which have other skeletons)."""
    out = []
    for unused in (True, False):
        for i, n in enumerate(characters['field_npcs']):
            if bool(n.get('unused')) != unused or n['cls'] in ('TObjNpcWalkingMeka_Hero', 'TObjNpcWalkingMeka_Dark'):continue
            if n['name'] == 'Governor (hero side)':continue
            out.append((i, n['name']))
    return out


def default_group(characters, source):
    """Motion group a source model suggests: its class's group, else female/male from the unused model's name."""
    npc = characters['field_npcs'][source]
    if not npc.get('unused'):
        return group_of(npc['cls']) or 'A'
    stem = npc['name'].split(': ', 1)[-1]
    return 'B' if stem in MALE_UNUSED else 'A'


def pick_slot(states, group, kind=None):
    """The first free slot of a motion group, preferring the source's model form (BML / REL: copied byte for byte)."""
    free = [s for s, state, _ in states if state == 'free' and s['group'] == group]
    same = [s for s in free if kind is None or s['kind'] == kind]
    return (same or free or [None])[0]


def _read(reader, asset_id):
    return reader.object(reader.edits[str(asset_id)]) if str(asset_id) in reader.edits else reader.read(asset_id, False)


def _sha(data):
    return hashlib.sha256(data).hexdigest()


def plan(report, project, characters, slot_type, name, source=None, glb=None, placement=None):
    """A new NPC, validated; mutates nothing.
    slot_type: a free slot's type id; name: shown by the Modkit; source: a field_npcs index to copy (same model
    form: byte copy; other form: converted through glTF), or glb: a model skinned to an NPC's exported skeleton;
    placement: None or {'set': asset id, 'near': record index, 'label': message label} adds one placement."""
    from .scene_import import Reader
    from . import npc_replacement as nr, character_catalog, character_gltf, character_assembly
    if project is None:raise FormatError('Open or create a project first: a new NPC is part of a project')
    name = (name or '').strip()
    if not name or len(name) > 40 or any(c in name for c in '\t\r\n'):raise FormatError('Give the new NPC a name of one line, at most 40 characters')
    taken = {r['name'].lower() for r in names(project, characters).values()}
    if name.lower() in taken:raise FormatError(f'Your project already has a new NPC called "{name}"')
    states = {s['type']: (s, state, text) for s, state, text in status(report, project, characters)}
    if slot_type not in states:raise FormatError('Not one of the free NPC slots')
    slot, state, text = states[slot_type]
    if state != 'free':raise FormatError(f'Slot {slot["label"]} is not free: {text}')
    if (source is None) == (glb is None):raise FormatError('Choose one model to start from: an NPC or a GLB file')
    target = slot['npc'];reader = Reader(report, project)
    lines = [f'New NPC "{name}" in slot {slot["label"]} (type {slot_type}, {GROUP_NAMES[slot["group"]].lower()}).']
    notes = []
    if source is not None:
        src = characters['field_npcs'][source]
        nodes = len(character_catalog.npc_assembly(report, src)['parts']['model']['nodes'])
        if nodes != SKELETON_NODES:raise FormatError(f'{src["name"]} has {nodes} bones; new NPCs use the 64-bone town NPC skeleton')
        if src['kind'] == target['kind']:
            model, gvm = _read(reader, src['model_asset']), _read(reader, src['texture_asset'])
            if target['kind'] == 'bml':nr._limits(model, gvm)
            lines.append(f'Model and textures: a copy of {src["name"]} ({src["model_name"]}, {src["texture_name"]}).')
        else:
            edits = character_assembly.npc_project_overrides(report, project, src)
            with character_assembly.baseline(edits):
                glb, _ = character_gltf.export(character_catalog.npc_assembly(report, src), report)
            lines.append(f'Model and textures: {src["name"]}, converted from a {src["kind"].upper()} model to the slot\'s '
                         f'{target["kind"].upper()} form.')
    if glb is not None:
        prepared = nr.plan(report, characters, target, glb, reader, check_source=False)
        model, gvm, notes = prepared['file'], prepared['gvm'], prepared['notes']
        if source is None:lines.append(f'Model and textures: the GLB ({prepared["triangles"]:,} triangles, {prepared["textures_added"]} new texture(s)).')
    files = [(target['model_asset'], model), (target['texture_asset'], gvm)]
    lines.append('Writes: ' + ', '.join(report['assets'][a]['name'] for a, _ in files) + ' (the slot\'s own files; the game loads them '
                 'in every city).')
    set_edit = None
    if placement is not None:
        asset = report['assets'][placement['set']]
        if not qs.is_set(asset) or qs.kind_of(asset['name']) != qs.NPC:raise FormatError('Choose an NPC set (_e.dat) for the placement')
        records = qs.parse(_read(reader, placement['set']), qs.NPC)
        area = qs.area_of(asset['name'], qs.NPC, {r['type'] for r in records})
        if area != AREA:raise FormatError('New NPCs can be placed in story chapters and the free-battle city (the city NPC table)')
        if not records:raise FormatError('That NPC set is empty; place the NPC with the Placements editor instead')
        near = records[min(max(int(placement.get('near', 0)), 0), len(records) - 1)]
        rec = copy.deepcopy(near)
        rec.update(index=len(records), type=slot_type, id_num=0)
        step = 15.0   # 0.75 m to the side; further out while that spot is taken (another new NPC put there)
        def taken(x):return any(abs(r['pos'][0] - x) < 7.5 and abs(r['pos'][2] - near['pos'][2]) < 7.5 for r in records)
        x = near['pos'][0] + step
        while taken(x):x += step
        rec['pos'] = [x, near['pos'][1], near['pos'][2]]
        rec['angle'] = [0, near['angle'][1], 0]
        work = list(rec['work']);work[1] = work[2] = work[3] = 0.0;work[4] = float(int(placement.get('label', 0)))
        rec['work'] = work
        data = qs.build(records + [rec], qs.NPC);qs.validate(data, asset['name'])
        set_edit = (placement['set'], data)
        from .npc_links import place_name
        lines.append(f'Placement: {place_name(asset["name"])}, next to NPC #{near["index"]} ({(x - near["pos"][0]) / 20:.2f} m to the side), '
                     f'message label {int(work[4])}. Move it in the Placements editor.')
    return {'slot': slot_type, 'name': name, 'label': slot['label'], 'files': files, 'set': set_edit, 'lines': lines, 'notes': notes,
            'model_asset': target['model_asset'], 'texture_asset': target['texture_asset'],
            'source': characters['field_npcs'][source]['name'] if source is not None else 'GLB',
            'bases': {str(a): _sha(_read(reader, a)) for a, _ in files}}


def apply(project, prepared):
    """Write the new NPC as one Undo step and record its name."""
    from .scene_import import Reader
    reader = Reader(project.report, project)
    for asset_id, digest in prepared['bases'].items():
        if _sha(_read(reader, int(asset_id))) != digest:raise FormatError('The slot\'s files changed while the wizard was open; start again')
    for asset_id, _ in prepared['files']:project.baseline(asset_id)
    edits = dict(project.edits)
    for asset_id, data in prepared['files']:
        if data != reader.read(asset_id, False):edits[str(asset_id)] = project.store(data)
        else:edits.pop(str(asset_id), None)
    if str(prepared['model_asset']) not in edits:edits[str(prepared['model_asset'])] = project.store(prepared['files'][0][1])
    before = copy.deepcopy(project.state)
    try:
        if prepared['set'] is not None:
            set_id, data = prepared['set'];project.editable_asset(set_id)
            if str(set_id) not in project.state['stock']:project.state['stock'][str(set_id)] = project.store(reader.read(set_id, False))
            edits[str(set_id)] = project.store(data)
        project.state.setdefault('npc_slots', {})[str(prepared['slot'])] = {
            'name': prepared['name'], 'source': prepared['source'], 'model_asset': prepared['model_asset'],
            'created': time.strftime('%Y-%m-%d %H:%M')}
        project.change(edits)
    except Exception:
        project.state = before;raise
    return prepared['slot']


def rename(project, slot_type, name):
    record = (project.state.get('npc_slots') or {}).get(str(slot_type))
    if record is None:raise FormatError('Not a new NPC of this project')
    name = (name or '').strip()
    if not name or len(name) > 40:raise FormatError('Give the new NPC a name of one line, at most 40 characters')
    record['name'] = name   # state differs from the saved one: the project asks to be saved
    return name
