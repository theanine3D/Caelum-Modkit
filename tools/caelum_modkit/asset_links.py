"""Related assets: the files that belong together, for jump links in the details panel.

Every link comes from a loader the Modkit already models or from observed game loads:
- scene companions: <stage>n.rel / c.rel / .tam / i.bin / s.gj / s.gvm / s.njm / d.dat / o.dat (Stage loaders
  8011F474 / 8011F5DC / 8011F2F4 / 8011F144 and the stage scripts; scene_collision.companion, tam.companion);
- texture banks: model_export.candidate_banks (8014A09C binds by position);
- light/fog records: scene_lighting.binding;
- story chapters: Scenario/snr_{hero,dark}_NN files of one chapter; the Hunters chapters run in
  map_city00_00n.rel and the Arkz chapters in map_city01_00n.rel (recorded story runs load those files);
- character episodes: <name>NN.pae with <name>NN_<lang>.bin.
Results are (label, target): target = asset id, or ('search', tab, text) for a filtered list.
"""
import re

from . import model_export as models

LANGS = 'efgjs'


class Index:
    def __init__(self, report):
        self.report = report
        self.by_name = {}
        for a in report['assets']:
            self.by_name.setdefault(a['name'].replace('\\', '/').lower(), []).append(a)

    def top(self, name):
        found = [a for a in self.by_name.get(name.lower(), []) if a['depth'] == 0]
        return found[0] if found else None


_cache = {}


def index(report):
    # A project adds its new files (new lobbies, cities, chapters) to the same catalog list later: rebuild then too.
    key = id(report)
    if key not in _cache or _cache[key].report is not report or _cache[key].count != len(report['assets']):
        _cache.clear();_cache[key] = Index(report);_cache[key].count = len(report['assets'])
    return _cache[key]


def related(report, asset):
    ix = index(report);out = [];A = report['assets']
    name = asset['name'].replace('\\', '/');low = name.lower();folder, _, base = low.rpartition('/')
    prefix = name[:len(name) - len(base)]
    def add(label, target):
        if target is None:return
        tid = target if isinstance(target, (int, tuple)) else target['id']
        if tid != asset['id'] and all(t != tid for _, t in out):out.append((label, tid))
    def file(path, label):
        add(label, ix.top(path))

    # ---- scenes ----
    stage = re.fullmatch(r'(.*?)(n\.rel|c\.rel|\.tam|i\.bin|s\.gj|s\.gvm|s\.njm|d\.dat|o\.dat)', base)
    if stage and (asset['kind'] in ('Scene render/set REL', 'Scene collision REL', 'Texture animation') or folder == 'scene'):
        root = prefix + stage.group(1)
        file(root + 'n.rel', 'Scene (render)');file(root + 'c.rel', 'Collision');file(root + '.tam', 'Texture animation')
        file(root + 'i.bin', 'Special-texture table');file(root + 's.gj', 'Sky/backdrop model');file(root + 's.gvm', 'Sky/backdrop textures')
        file(root + 's.njm', 'Sky/backdrop animation');file(root + 'd.dat', 'Object set');file(root + 'o.dat', 'Object set')
        city = re.fullmatch(r'(map_city\d+)_\d+', stage.group(1))
        if city:file(prefix + city.group(1) + 'd.dat', 'City object set')
        # Lobbies keep their placement sets in SET/ (stock and wizard-made: SET/<stem>o.dat), not beside the scene
        # (user 2026-11-17: a custom lobby's REL listed no placements)
        file('SET/' + stage.group(1) + 'o.dat', 'Object placements');file('SET/' + stage.group(1) + 'e.dat', 'NPC placements')
        render = ix.top(root + 'n.rel')
        if render is not None:
            banks, positional = models.candidate_banks(A, render)
            if banks and positional:add('Texture bank', banks[0])
            from . import scene_lighting
            b = scene_lighting.binding_for(report, render['name'])
            if b:
                if b['light'] is not None:add(f'Light record {b["light"]} ({b["context"]})', ix.top(scene_lighting.LIGHT_FILE))
                add(f'Fog record {b["fog"][1]}', ix.top(b['fog'][0]))
            story = {'map_city00_00': ('Hunters', 'snr_hero'), 'map_city01_00': ('Arkz', 'snr_dark')}.get(stage.group(1))
            if story:add(f'{story[0]} story chapters (scripts, NPC and object sets)', ('search', 'Quests', story[1]))
    # ---- a lobby's placement set (SET/<stem>o.dat / e.dat): its scene files ----
    placed = re.fullmatch(r'(.+?)(o|e)\.dat', base)
    if placed and folder == 'set':
        root = 'Scene/' + placed.group(1)
        file(root + 'n.rel', 'Scene (render)');file(root + 'c.rel', 'Collision');file(root + '.tam', 'Texture animation')
        file('SET/' + placed.group(1) + ('e.dat' if placed.group(2) == 'o' else 'o.dat'),
             'NPC placements' if placed.group(2) == 'o' else 'Object placements')
    # ---- light / fog tables: every scene that uses them ----
    from . import scene_lighting
    if base in scene_lighting.FILES:
        for a in A:
            if a['kind'] == 'Scene render/set REL' and a['depth'] == 0:
                b = scene_lighting.binding_for(report, a['name'])
                if b and (b['light'] is not None if base == scene_lighting.LIGHT_FILE else b['fog'][0] == base):
                    add(f'Used by (record {b["light"] if base == scene_lighting.LIGHT_FILE else b["fog"][1]})', a)
    # ---- story chapters ----
    chapter = re.search(r'snr_(hero|dark)_(\d+)/', low)
    if chapter:
        side, number = chapter.group(1), int(chapter.group(2));letter = 'h' if side == 'hero' else 'd'
        root = f'Scenario/snr_{side}_{number:02d}/'
        stem = f'{root}map_city_scenario_{letter}_{number:03d}'
        for lang in LANGS:file(f'{stem}_{lang}.bin', f'Chapter script ({lang})')
        file(stem + '_e.dat', 'Chapter NPC set');file(stem + '_o.dat', 'Chapter object set')
        file(f'{root}{side}_{number:02d}.bin', 'Chapter descriptor')
        file('Scene/' + ('map_city00_00n.rel' if side == 'hero' else 'map_city01_00n.rel'), 'City scene (seen loading in game runs)')
    # ---- character episodes ----
    episode = re.fullmatch(r'((kranz|silfer|inolis|lura|endu|break)\d+)(\.pae|_[efgjs]\.bin)', base)
    if episode:
        file(prefix + episode.group(1) + '.pae', 'Episode cutscene')
        for lang in LANGS:file(f'{prefix}{episode.group(1)}_{lang}.bin', f'Episode text ({lang})')
    # ---- models, banks, textures, archives ----
    if asset['kind'] == 'GX texture/palette' and asset['parent'] is not None:
        add('Texture bank', A[asset['parent']])
        asset = A[asset['parent']]
    if asset['kind'] == 'Ninja model':
        banks, positional = models.candidate_banks(A, asset)
        if banks:add('Texture bank' + ('' if positional else ' (name match)'), banks[0])
        stem = re.sub(r'\.\w+$', '', base)
        for a in ix.by_name.get((prefix + stem + '.njm').lower(), []):add('Animation', a)
    if asset['kind'] == 'GVM texture bank':
        stem = re.sub(r'\.\w+$', '', base)
        for ext in ('.nj', '.gj', 'n.rel', '_00n.rel'):
            for a in ix.by_name.get((prefix + stem + ext).lower(), []):add('Used by', a)
        if asset['parent'] is not None:
            parent = A[asset['parent']]
            for a in A[parent['id'] + 1:parent['id'] + 400]:
                if a['parent'] == parent['id'] and a['kind'] == 'Ninja model' and a['locator'][-1].get('ordinal') == asset['locator'][-1].get('ordinal'):
                    add('Model using it', a)
    if asset.get('parent') is not None and A[asset['parent']]['kind'] in ('BML archive', 'AFS archive', 'PRS wrapper'):
        add('Inside ' + A[asset['parent']]['kind'].split(' (')[0], A[asset['parent']])
    return out
