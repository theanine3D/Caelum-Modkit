"""New city scenes (Scenes tab, New City wizard; chosen per chapter in the Chapter window's City scene): a story
chapter's offline city from new scene files.

How Caelum takes them (pso_ep3_caelum_data_file_extensions.md section 9; runtime/city_ext.h; tested in game
2026-11-12): caelum_cities.txt in an active pack lists "<side H|A> <chapter> <scene stem>". When that chapter's city
loads (PSO3_Scenario_CreateChapterObject's 8011FDB4(0, map)), Caelum points area 0's map-name list entry `map` at the
stem, so the city's scene files come from <stem>.gvm, <stem>_00n.rel, _00c.rel, _00.tam, _00i.bin, _00s.gj, _00s.gvm
(_00s.njm). The map number stays the chapter's own city (0 Hunters, 1 Arkz, 2 the alternate Hunters city), so its
lights, fog, music and chapter NPCs retain their existing settings. Its base object set comes from the copied
<stem>d.dat, editable under Quests > Placement sets (old packs without it use map_city0Nd.dat).

The project keeps a city scene as added files named after its stem, map_city03 .. map_city99: copies of a stock city's
scene files, whose stock is the template file (Project.add_files with a template), so Scenes-tab edits, Restore and the
replacement checks work as on the stock city. caelum_cities.txt is the project's list (an added file, packed as is):
"# scene <stem> <template map>" comment lines (the runtime ignores them) keep each scene's template, and one line per
chapter that uses it. Creating a scene (New City), choosing a chapter's scene (Chapter window) and removing a scene
(New City's Welcome page) are single Undo steps.
"""
import re
from pathlib import PurePosixPath

from .formats import FormatError

SPEC = 'caelum_cities.txt'
KIND = 'New cities'
FIRST, LAST = 3, 99
TEMPLATES = {0: 'map_city00', 1: 'map_city01', 2: 'map_city02'}
TEMPLATE_LABELS = {0: 'the Hunters city', 1: 'the Arkz city', 2: 'the alternate Hunters city'}
SUFFIXES = ('.gvm', '_00n.rel', '_00c.rel', '_00.tam', '_00i.bin', '_00s.gj', '_00s.gvm', '_00s.njm')
STEM = re.compile(r'map_city(\d{2})', re.I)
HEADER = ('# Caelum chapter cities (Caelum Modkit: New City, Chapter window > City scene): <side H|A> <chapter> <scene stem>\n'
          '# "# scene <stem> <template map>" lines record what each scene was copied from (the runtime skips them)\n')
CHAPTER_FILE = re.compile(r'scenario/snr_(hero|dark)_(\d{2,3})/(hero|dark)_(\d{2,3})\.bin$', re.I)


def stem_of(number):
    return f'map_city{number:02d}'


def number_of_stem(stem):
    m = STEM.fullmatch(stem)
    return int(m.group(1)) if m and FIRST <= int(m.group(1)) <= LAST else None


def chapter_of(name):
    """(side 'H' or 'A', chapter number) of a chapter descriptor's file name, or None."""
    m = CHAPTER_FILE.search(name.replace('\\', '/'))
    return ('H' if m.group(1).lower() == 'hero' else 'A', int(m.group(4))) if m else None


def parse(text):
    """({stem: template map}, {(side, chapter): stem}) from caelum_cities.txt."""
    scenes, chapters = {}, {}
    for line in text.splitlines():
        line = line.strip()
        m = re.fullmatch(r'#\s*scene\s+(\S+)\s+(\d)', line)
        if m:
            if number_of_stem(m.group(1)) is None or int(m.group(2)) not in TEMPLATES:raise FormatError(f'{SPEC}: bad line {line!r}')
            scenes[m.group(1)] = int(m.group(2));continue
        if not line or line.startswith('#'):continue
        parts = line.split()
        if (len(parts) != 3 or parts[0].upper() not in ('H', 'A') or not parts[1].isdigit() or not 1 <= int(parts[1]) <= 99
                or number_of_stem(parts[2]) is None):
            raise FormatError(f'{SPEC}: bad line {line!r}')
        key = (parts[0].upper(), int(parts[1]))
        if key in chapters:raise FormatError(f'{SPEC}: chapter {key[0]}{key[1]} is listed twice')
        chapters[key] = parts[2]
    for stem in chapters.values():
        if stem not in scenes:raise FormatError(f'{SPEC}: {stem} has no "# scene" line')
    return scenes, chapters


def serialize(scenes, chapters):
    lines = [f'# scene {stem} {template}\n' for stem, template in sorted(scenes.items())]
    lines += [f'{side} {chapter} {stem}\n' for (side, chapter), stem in sorted(chapters.items())]
    return (HEADER + ''.join(lines)).encode('ascii')


def _disc_files(report):
    return {a['name'].lower(): a for a in report['assets'][:report['assets_count']] if a['depth'] == 0}


def template_files(report, template):
    """[(file name after the stem, disc asset)] of a stock city's scene files."""
    files = _disc_files(report);base = TEMPLATES[template]
    out = []
    for suffix in SUFFIXES:
        asset = files.get(f'scene/{base}{suffix}')
        if asset:out.append((asset['name'].rsplit('/', 1)[1][len(base):], asset))
    return out


def spec_asset(project):
    return next((a for a in project.report['assets'][project.disc_count:] if a['name'] == SPEC), None)


def load(project):
    """({stem: template map}, {(side, chapter): stem}) of the project at this point of the history."""
    asset = spec_asset(project)
    if asset is None or not project.new_file_present(asset['id']):return {}, {}
    digest = project.edits[str(asset['id'])]
    cache = getattr(project, '_new_cities_cache', None)
    if cache is None or cache[0] != digest:
        cache = project._new_cities_cache = (digest, parse(project.object(digest).decode('ascii')))
    return dict(cache[1][0]), dict(cache[1][1])


def city_of(name):
    """(stem, file name after the stem) of an added city-scene file name, or None."""
    path = PurePosixPath(name)
    if str(path.parent).lower() not in ('scene', 'set') and str(path.parent) != '.':return None
    m = re.match(r'(map_city\d{2})(.*)$', path.name, re.I)
    return (m.group(1), m.group(2)) if m and number_of_stem(m.group(1)) is not None else None


def template_for(project, name):
    """The disc asset id a city-scene file named `name` copies at this point of the history (Project.template_of)."""
    found = city_of(name)
    if not found:return None
    template = load(project)[0].get(found[0])
    if template is None:return None
    folder = '' if str(PurePosixPath(name).parent) == '.' else str(PurePosixPath(name).parent) + '/'
    asset = _disc_files(project.report).get(f'{folder}{TEMPLATES[template]}{found[1]}'.lower())
    return asset['id'] if asset else None


def scene_assets(project, stem):
    """The project's added files of a city scene (present or not)."""
    out = []
    for asset in project.report['assets'][project.disc_count:]:
        meta = project.state.get('new_files', {}).get(str(asset['id']), {})
        found = city_of(asset['name'])
        if meta.get('template') is not None and found and found[0].lower() == stem.lower():out.append(asset)
    return out


def free_stem(project):
    scenes = load(project)[0]
    taken = {s.lower() for s in scenes} | {a['name'].lower().rsplit('/', 1)[-1][:10] for a in project.report['assets'][:project.disc_count]}
    return next((stem_of(n) for n in range(FIRST, LAST + 1) if stem_of(n) not in taken), None)


def _commit(project, edits, removing=()):
    changes = dict(project.edits)
    for asset_id in removing:changes.pop(str(asset_id), None)
    for asset_id, data in edits.items():changes[str(asset_id)] = project.store(data)
    project.change(changes, removing={str(i) for i in removing})


def create(project, template, chapter=None):
    """Add a city scene as one Undo step: the stock city's scene files (the project's current version) under a new stem,
    and its "# scene" line (plus the chapter's line when `chapter` (side, number) is given). Returns the stem."""
    if template not in TEMPLATES:raise FormatError('A city scene starts from map_city00, map_city01 or map_city02')
    scenes, chapters = load(project)
    stem = free_stem(project)
    if stem is None:raise FormatError(f'This project already has every city scene up to {stem_of(LAST)}')
    files = []
    for suffix, asset in template_files(project.report, template):
        files.append((f'Scene/{stem}{suffix}', asset['kind'], project.asset_bytes(asset['id']),
                      {'template': asset['id'], 'category': asset['category']}))
    if not files:raise FormatError(f'{TEMPLATES[template]} is not on this disc')
    placement = _disc_files(project.report).get(f'{TEMPLATES[template]}d.dat'.lower())
    if placement is None:raise FormatError('The template has no object placement file')
    files.append((f'{stem}d.dat', 'Object placement set', project.asset_bytes(placement['id']),
                  {'template': placement['id'], 'category': 'Quests'}))
    scenes[stem] = template
    if chapter is not None:chapters[chapter] = stem
    spec = spec_asset(project)
    edits = {}
    if spec is not None and project.new_file_present(spec['id']):edits[spec['id']] = serialize(scenes, chapters)
    else:files.append((SPEC, KIND, serialize(scenes, chapters)))
    note = f'New city scene {stem} from {TEMPLATES[template]}' + (f' for {chapter[0]}{chapter[1]}' if chapter else '')
    project.add_files(files, edits, note=note)
    return stem


def assign(project, chapter, stem):
    """Chapter (side, number) loads city scene `stem` (None = the stock city) as one Undo step."""
    scenes, chapters = load(project)
    if stem is not None and stem not in scenes:raise FormatError(f'{stem} is not a city scene of this project')
    if chapters.get(chapter) == stem:return
    if stem is None:chapters.pop(chapter, None)
    else:chapters[chapter] = stem
    _commit(project, {spec_asset(project)['id']: serialize(scenes, chapters)})


def users(project, stem):
    return sorted(c for c, s in load(project)[1].items() if s == stem)


def remove(project, stem):
    """Remove a city scene (its files, its lines and the chapters' choice of it) as one Undo step."""
    scenes, chapters = load(project)
    if stem not in scenes:raise FormatError(f'{stem} is not a city scene of this project')
    ids = [a['id'] for a in scene_assets(project, stem) if project.new_file_present(a['id'])]
    del scenes[stem]
    chapters = {c: s for c, s in chapters.items() if s != stem}
    spec = spec_asset(project)['id']
    if scenes:_commit(project, {spec: serialize(scenes, chapters)}, removing=ids)
    else:_commit(project, {}, removing=ids + [spec])


def check(project):
    """Build check: every scene a chapter uses has its render REL (the runtime skips a line without it)."""
    scenes, chapters = load(project)
    for stem in set(chapters.values()):
        if not any(a['name'].lower() == f'scene/{stem}_00n.rel'.lower() and project.new_file_present(a['id']) for a in scene_assets(project, stem)):
            raise FormatError(f'City scene {stem} has no Scene/{stem}_00n.rel: choose another in the Chapter window or Undo')
