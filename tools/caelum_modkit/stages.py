"""Stages window data (Scenes tab > Stages…): how battles, battle stages and scenes connect.

A story or free battle names a map (CardBattleMap/mNNNNNNp_?.bin); the map's byte +0x0A is its battle stage (0..18,
battle_maps.STAGE); the stage decides the scene and the rest of the place. Per stage, from the game code:
- scene files: area 1's file list position stage + 1 (PSO3_Area_GetMapFileList 801200E8, scene_lighting.BATTLE);
  stages 10 and 16 have no files on the disc (new_scenes);
- light record stage + 1 in lightentry.bin, fog record = stage table 0x80479EB0 +4 in fogentry_card.dat (scene_lighting);
- music: the stage table of PSO3_TCGame_GetStageBgmFile 0x80229F7C (music_catalog TABLES['stage'], read from PsoV3.dol);
- battle camera module: PSO3_Stage_LoadCameraRel 0x80251DE0 (its switch; stages 10 and 16 take the default);
- stage props: the stage table's component list (props.json, the battle-board grid left out).
Moving a map to another stage changes +0x0A in every language's map file and the selection index row's +4
(battle_maps.set_stage), as one Undo step; a stage without scene files is refused.
"""
import json
from pathlib import Path

from . import battle_maps as maps, new_scenes, scene_lighting as sl
from .formats import FormatError

CAMERA = ('cam_bone', 'cam_alpine', 'cam_forest_1', 'cam_forest_2', 'cam_windmill', 'cam_alpine_2', 'cam_coast',
          'cam_geyser', 'cam_morgue_b', 'cam_tower', 'cam_bone', 'cam_cyber', 'cam_boss', 'cam_boss_r', 'cam_stomach',
          'cam_mystic', 'cam_bone', 'cam_metro', 'cam_morgue')   # .rel; 10 and 16 fall through to the default
GRID = 'grid_norm.bml'


def stage_props():
    """{stage: [prop files]} from props.json (the stage table's component lists)."""
    data = json.loads(Path(__file__).with_name('props.json').read_text(encoding='utf-8'))
    out = {}
    for row in data['stages']:
        out.setdefault(row['stage'], []).extend(f for f in row['files'] if f != GRID)
    return out


def stage_music(report):
    """[19 track names] or None when PsoV3.dol is not readable."""
    from . import music_catalog as mc
    try:
        names, count, _ = mc.TABLES['stage']
        return mc.dol_of(report).find_table(names, count)[1]
    except FormatError:
        return None


def _text(raw, lang):
    """A map index string: Shift-JIS in the Japanese index, and in a few untranslated rows of the others (map 531's
    title is マップマン in every language); otherwise cp1252."""
    if lang == 'j' or sum(b >= 0x80 for b in raw) >= 4:
        try:
            text = raw.decode('shift_jis')
            if lang == 'j' or any('぀' <= c <= 'ヿ' or '一' <= c <= '鿿' for c in text):return text
        except UnicodeDecodeError:
            pass
    return raw.decode('cp1252', 'replace')


def map_rows(report, project=None, lang='e'):
    """[(number, title, location, current stage, stock stage)]."""
    report = project.report if project is not None else report   # the project's catalog lists its added files
    from .catalog import resolve
    index_asset = next(a for a in report['assets'] if maps.kind(a) == ('index', lang, None))
    stock = maps.unpack(resolve(report, index_asset['id']), 'index')
    current = project.map_bytes(index_asset['id']) if project is not None else stock
    out = []
    for number, row in sorted(maps.index_info(current).items()):
        text = [_text(s, lang) for s in row['strings'][:2]]
        out.append((number, text[0], text[1], maps.stage(current, number), maps.stage(stock, number)))
    return out


def map_places(report, project=None):
    """{map number: 'title, place'}: a battle's name and where it is fought (its current stage's location; a map on
    a stage New Scene filled says "new scene")."""
    names = dict(new_scenes.STOCK_NAMES)
    return {number: f'{title}, {names.get(stage, "new scene" if stage in new_scenes.SLOTS else location)}'
            for number, title, location, stage, _ in map_rows(report, project)}


def scene_state(report, project, stage):
    """(scene base name, render REL asset or None, description) of a stage's scene."""
    report = project.report if project is not None else report   # the project's catalog lists its added files
    base = sl.BATTLE[stage + 1]
    if stage in new_scenes.SLOTS:
        made = new_scenes.present(project) if project is not None else {}
        if stage in made:
            render = next(a for a in report['assets'] if a['name'].lower() == f'scene/{base}n.rel'.lower())
            return base, render, f'new scene (copy of {made[stage]})'
        return base, None, 'no files (free for New Scene…)'
    render = next((a for a in report['assets'][:report['assets_count']]
                   if a['depth'] == 0 and a['name'].lower() == f'scene/{base}n.rel'.lower()), None)
    return base, render, 'on the disc' if render else 'missing'


def rows(report, project=None):
    """One dict per stage 0..18 for the Stages window."""
    report = project.report if project is not None else report   # the project's catalog lists its added files
    music = stage_music(report) or [''] * 19
    props = stage_props()
    battles = map_rows(report, project)
    names = dict(new_scenes.STOCK_NAMES)
    out = []
    for stage in range(19):
        base, render, state = scene_state(report, project, stage)
        out.append({'stage': stage, 'location': names.get(stage, 'New scene' if render else 'Free stage'),
                    'scene': base, 'render': render, 'state': state, 'usable': render is not None,
                    'light': new_scenes.light_record(stage), 'fog': new_scenes.fog_record(stage),
                    'music': music[stage], 'camera': CAMERA[stage] + '.rel', 'props': props.get(stage, []),
                    'maps': [r for r in battles if r[3] == stage]})
    return out


def move_map(project, number, stage):
    """Move one map (every language) to another stage as one Undo step."""
    if type(stage) is not int or not 0 <= stage <= maps.MAX_STAGE:raise FormatError('Choose a stage 0-18')
    if scene_state(project.report, project, stage)[1] is None:
        raise FormatError(f'Stage {stage} has no scene files: make one with New Scene… first')
    if number not in {r[0] for r in map_rows(project.report, project)}:raise FormatError(f'Map {number} is not in the map list')
    new_scenes._commit(project, new_scenes._stage_edits(project, [number], lambda n, stock: stage))


def restore_map(project, number):
    """Put one map back on its own (stock) stage."""
    stock = next(r[4] for r in map_rows(project.report, project) if r[0] == number)
    move_map(project, number, stock)
