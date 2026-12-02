"""New scenes (Scenes tab, New Scene wizard): battle stages the original game never had, made from a stock stage.

How the game takes them (pso_ep3_new_scenes.md, checked in game 2026-11-08):
- A card battle's stage is the map's byte +0x0A (0..18, PSO3_MapData_ValidateStageId 80285BB0). TCardDemo_RecordBattleState
  copies it into the battle record (+0x112 at 0x804D717A) and PSO3_CardMode_ChangeToRulesStage starts that card mode.
- The stage's scene is the file base name at position stage + 1 of area 1's file list (PSO3_Area_GetMapFileList 801200E8,
  table 0x804557F0). Two positions name files that are not on the disc: stage 10 "MapMan" and stage 16 "n_map_13" (the
  game's unused placeholder maps 511/531 and 517/537 use them, and crash). Every file name goes through the runtime's
  file lookup, which finds a modpack's files first, so a pack that supplies Scene/MapMann.rel, MapManc.rel, MapMan.gvm ...
  gives the game a working stage 10. The scene loader (TScene, strings at 0x803F0408) opens <base>n.rel, .gvm, c.rel,
  .tam, i.bin, s.gj, s.njm, s.gvm (and optional t.rel, b.bin, r.rel, m.* files, which it skips when missing); the battle
  also opens <base>d.dat at the root and SET/<base>o.dat when present.
- What the stage itself contributes (compiled into the game, the same for any scene in the slot): light record stage + 1
  in lightentry.bin (TCGame +0x174), fog record of the stage table 0x80479EB0 +4 in fogentry_card.dat (11 for stage 10,
  21 for stage 16), music duel2.adx (0x80479E60), camera module cam_bone.rel (PSO3_Stage_LoadCameraRel default) and the
  generic component list (board grid, no stage props). The wizard copies the template stage's light and fog values into
  the slot's records, which no other stage uses: whole records, because the bytes the light editor keeps change the
  look too (copying only direction, colour and ambient into record 11 left the figures red).

The project keeps a new scene as added files named after the slot (Project.add_files with a template: each file's stock
is the stock file it was copied from, so Scenes-tab edits, Restore and the replacement checks work as on a stock scene)
plus edits of lightentry.bin / fogentry_card.dat and of the maps the wizard moves onto the new stage, and lists the
slots it filled in caelum_new_scenes.json ({stage: template base name}; not packed), which tells each file its template
at every point of the history. Creating and removing one are single Undo steps.
"""
import json
from collections import Counter
from pathlib import PurePosixPath

from . import battle_maps as maps, scene_lighting as sl
from .formats import FormatError

SLOTS = {10: 'MapMan', 16: 'n_map_13'}                 # free positions of area 1's list (stage: base name)
SCENE_SUFFIXES = ('n.rel', 'c.rel', '.gvm', '.tam', 'i.bin', 's.gj', 's.nj', 's.gvm', 's.njm')
LANGUAGES = 'efgjs'
STOCK_NAMES = {0: 'Unguis Lapis', 1: 'Nebula Montana 1', 2: 'Lupus Silva 1', 3: 'Lupus Silva 2', 4: 'Molae Venti',
               5: 'Nebula Montana 2', 6: 'Tener Sinus', 7: 'Mortis Fons', 8: 'Morgue', 9: 'Tower of Caelum',
               11: 'Simulator', 12: 'Final boss (???)', 13: 'Final boss (second stage)',
               14: 'Dolor Odor', 15: 'Ravum Aedes Sacra', 17: 'Via Tubus', 18: 'Morgue / Nameless'}
LIGHT_FIELDS = ((0x00, 0x44),)   # whole records: the slot records are the new stage's own (scene_lighting.SLOT_LIGHT)
FOG_FIELDS = (0x00, 0x40)        # whole record, type and extras included (scene_lighting.SLOT_FOG_CARD)
SPEC = 'caelum_new_scenes.json'
KIND = 'New scenes'


def base_of(stage):
    return sl.BATTLE[stage + 1]


def templates_stage(base):
    """The stock stage whose scene files are named `base`."""
    return sl.BATTLE.index(base) - 1


def light_record(stage):
    return stage + 1


def fog_record(stage):
    return sl.BATTLE_FOG[stage]


def _disc_files(report):
    return {a['name'].lower(): a for a in report['assets'][:report['assets_count']] if a['depth'] == 0}


def template_files(report, base):
    """[(destination suffix with folder, disc asset)] of a stock stage's scene files."""
    files = _disc_files(report)
    out = []
    for suffix in SCENE_SUFFIXES:
        asset = files.get(f'scene/{base}{suffix}'.lower())
        if asset:out.append(('Scene/', asset['name'].rsplit('/', 1)[1][len(base):], asset))
    for folder, suffix in (('', 'd.dat'), ('SET/', 'o.dat')):
        asset = files.get(f'{folder}{base}{suffix}'.lower())
        if asset:out.append((folder, asset['name'].rsplit('/', 1)[-1][len(base):], asset))
    return out


def templates(report):
    """[(stage, base name, location)] of the stock battle stages a new scene can start from."""
    files = _disc_files(report)
    return [(stage, base_of(stage), STOCK_NAMES.get(stage, base_of(stage))) for stage in range(19)
            if stage not in SLOTS and f'scene/{base_of(stage)}n.rel'.lower() in files]


def spec_asset(project):
    return next((a for a in project.report['assets'][project.disc_count:] if a['name'] == SPEC), None)


def load(project):
    """{stage: template base name} of the project's new scenes at this point of the history."""
    asset = spec_asset(project)
    if asset is None or not project.new_file_present(asset['id']):return {}
    digest = project.edits[str(asset['id'])]
    cache = getattr(project, '_new_scenes_cache', None)
    if cache is None or cache[0] != digest:
        data = json.loads(project.object(digest).decode('utf-8'))
        if data.get('schema') != 1:raise FormatError(f'{SPEC} has an unknown schema')
        scenes = {int(k): v for k, v in data['scenes'].items()}
        if any(k not in SLOTS or v not in sl.BATTLE for k, v in scenes.items()):raise FormatError(f'{SPEC} is not valid')
        cache = project._new_scenes_cache = (digest, scenes)
    return dict(cache[1])


def _spec_blob(scenes):
    return json.dumps({'schema': 1, 'scenes': {str(k): v for k, v in sorted(scenes.items())}}, indent=1).encode('utf-8')


def slot_of(name):
    """(stage, file name after the slot's base name, folder) of an added new-scene file name, or None."""
    path = PurePosixPath(name)
    folder = str(path.parent) + '/' if str(path.parent) != '.' else ''
    for stage, base in SLOTS.items():
        if path.name.lower().startswith(base.lower()) and not path.name[len(base):][:1].isdigit():
            return stage, path.name[len(base):], folder
    return None


def template_for(project, name):
    """The disc asset id a new-scene file named `name` copies at this point of the history (Project.template_of)."""
    found = slot_of(name)
    base = load(project).get(found[0]) if found else None
    if base is None:return None
    asset = _disc_files(project.report).get(f'{found[2]}{base}{found[1]}'.lower())
    return asset['id'] if asset else None


def slot_assets(project, stage):
    """The project's added files named after a slot."""
    out = []
    for asset in project.report['assets'][project.disc_count:]:
        meta = project.state.get('new_files', {}).get(str(asset['id']), {})
        found = slot_of(asset['name'])
        if meta.get('template') is not None and found and found[0] == stage:out.append(asset)
    return out


def present(project):
    """{stage: template base name} of the new scenes in the project."""
    return load(project)


def free_slots(project):
    return [stage for stage in SLOTS if stage not in present(project)]


def _lighting_ids(project):
    files = _disc_files(project.report)
    if sl.LIGHT_FILE not in files or sl.FOG_CARD not in files:raise FormatError('This disc has no lighting tables')
    return files[sl.LIGHT_FILE]['id'], files[sl.FOG_CARD]['id']


def _copy_fields(data, source, target, size, fields):
    out = bytearray(data)
    for start, end in fields:
        out[target * size + start:target * size + end] = data[source * size + start:source * size + end]
    return bytes(out)


def map_list(project, lang='e'):
    """[(number, title, location, stage)] from the project's selection index (current stages)."""
    index = project.map_bytes(project.map_asset(f'CardBattleMap/mapinf_{lang}.bin'))
    out = []
    for number, row in sorted(maps.index_info(index).items()):
        text = [s.decode('cp1252' if lang != 'j' else 'shift_jis', 'replace') for s in row['strings'][:2]]
        out.append((number, text[0], text[1], maps.stage(index, number)))
    return out


def _stage_edits(project, numbers, stage_for):
    """{asset id: data} moving each map number to stage_for(number, stock stage), every language."""
    edits = {}
    for lang in LANGUAGES:
        try:index_id = project.map_asset(f'CardBattleMap/mapinf_{lang}.bin')
        except FormatError:continue
        index = project.map_bytes(index_id)
        stock_index = project.map_baseline(index_id)
        changed = False
        for number in numbers:
            map_id = project.map_asset(f'CardBattleMap/m{number:06d}p_{lang}.bin')
            current = edits.get(map_id) or project.map_bytes(map_id)
            value = stage_for(number, maps.stage(stock_index, number))
            if value == maps.stage(index, number) and current[maps.STAGE] == value:continue
            current, index = maps.set_stage(current, index, value)
            edits[map_id] = current;changed = True
        if changed:edits[index_id] = index
    return edits


def create(project, stage, template, numbers=()):
    """Add a new scene in a free slot as one Undo step: the template stage's files under the slot's name, its light
    and fog values in the slot's records, and the maps `numbers` moved onto the new stage. Returns the added ids."""
    if stage not in SLOTS:raise FormatError('A new scene uses stage 10 or 16 (the two free stages)')
    if stage in present(project):raise FormatError(f'Stage {stage} already has a new scene in this project')
    choices = {base: s for s, base, _ in templates(project.report)}
    if template not in choices:raise FormatError(f'{template} is not a stock battle stage scene')
    files = []
    for folder, suffix, asset in template_files(project.report, template):
        data = project.asset_bytes(asset['id'])
        files.append((f'{folder}{SLOTS[stage]}{suffix}', asset['kind'], data, {'template': asset['id'], 'category': asset['category']}))
    light_id, fog_id = _lighting_ids(project)
    source = choices[template]
    edits = {}
    light = project.asset_bytes(light_id)
    copied = _copy_fields(light, light_record(source), light_record(stage), sl.LIGHT_SIZE, LIGHT_FIELDS)
    if copied != light:edits[light_id] = copied
    fog = project.asset_bytes(fog_id)
    copied = _copy_fields(fog, fog_record(source), fog_record(stage), sl.FOG_SIZE, (FOG_FIELDS,))
    if copied != fog:edits[fog_id] = copied
    known = {n for n, *_ in map_list(project)}
    for number in numbers:
        if number not in known:raise FormatError(f'Map {number} is not in the map list')
    edits.update(_stage_edits(project, numbers, lambda number, stock: stage))
    scenes = load(project);scenes[stage] = template
    spec = spec_asset(project)
    if spec is not None and project.new_file_present(spec['id']):edits[spec['id']] = _spec_blob(scenes)
    else:files.append((SPEC, KIND, _spec_blob(scenes)))
    return project.add_files(files, edits, note=f'New scene: stage {stage} ({SLOTS[stage]}) from {template}')


def move_maps(project, stage, numbers):
    """Set which maps use a stage (others that used it go back to their stock stage), as one Undo step."""
    if stage not in present(project):raise FormatError(f'Stage {stage} has no new scene in this project')
    wanted = set(numbers)
    current = {n: s for n, _, _, s in map_list(project)}
    if wanted - set(current):raise FormatError('Unknown map number')
    affected = sorted(wanted | {n for n, s in current.items() if s == stage})
    edits = _stage_edits(project, affected, lambda number, stock: stage if number in wanted else stock)
    _commit(project, edits)


def _commit(project, edits, removing=()):
    changes = dict(project.edits)
    for asset_id in removing:changes.pop(str(asset_id), None)
    for asset_id, data in edits.items():
        asset = project.report['assets'][asset_id]
        stock = (project.map_baseline(asset_id) if maps.kind(asset) else None if project.is_new_file(asset_id)
                 else project.baseline(asset_id))
        if data == stock:changes.pop(str(asset_id), None)
        else:changes[str(asset_id)] = project.store(data)
    project.change(changes, removing={str(i) for i in removing})


def remove(project, stage):
    """Remove a new scene as one Undo step: its files, its light/fog records back to stock and every map on that stage
    back to its stock stage."""
    if stage not in present(project):raise FormatError(f'Stage {stage} has no new scene in this project')
    ids = [a['id'] for a in slot_assets(project, stage) if project.new_file_present(a['id'])]
    light_id, fog_id = _lighting_ids(project)
    edits = {}
    for asset_id, record, size, fields in ((light_id, light_record(stage), sl.LIGHT_SIZE, LIGHT_FIELDS),
                                           (fog_id, fog_record(stage), sl.FOG_SIZE, (FOG_FIELDS,))):
        current, stock = bytearray(project.asset_bytes(asset_id)), project.baseline(asset_id)
        current[record * size:(record + 1) * size] = stock[record * size:(record + 1) * size]
        edits[asset_id] = bytes(current)
    on_stage = [n for n, _, _, s in map_list(project) if s == stage]
    edits.update(_stage_edits(project, on_stage, lambda number, stock: stock))
    scenes = load(project);del scenes[stage]
    spec = spec_asset(project)['id']
    if scenes:edits[spec] = _spec_blob(scenes)
    else:ids.append(spec)
    _commit(project, edits, removing=ids)


def check(project):
    """Build check: a map the project moved onto stage 10 or 16 needs that stage's new scene (the game crashes on a
    stage without files)."""
    have = present(project)
    for key in project.edits:
        asset = project.report['assets'][int(key)]
        spec = maps.kind(asset)
        if not spec or spec[0] != 'map':continue
        data, stock = project.map_bytes(int(key)), project.map_baseline(int(key))
        if data[maps.STAGE] != stock[maps.STAGE] and data[maps.STAGE] in SLOTS and data[maps.STAGE] not in have:
            raise FormatError(f"Map {spec[2]} uses stage {data[maps.STAGE]}, which has no scene: create it with New Scene "
                              f"or move the map back to another stage")


def location_names(project):
    """{stage: most common English location name of its maps}, for lists."""
    names = {}
    try:rows = map_list(project)
    except FormatError:return dict(STOCK_NAMES)
    by = {}
    for _, _, location, stage in rows:by.setdefault(stage, Counter())[location] += 1
    for stage in range(19):
        names[stage] = STOCK_NAMES.get(stage) or (by[stage].most_common(1)[0][0] if stage in by else base_of(stage))
    return names
