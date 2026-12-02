"""New lobbies (Scenes tab, New Lobby wizard): online card lobbies after the game's 20, made from a stock card lobby.

How Caelum and the game take them (pso_ep3_caelum_data_file_extensions.md, sections 5-7; tested in game 2026-11-10):
- The server's join packet (0x67) carries the lobby number, which PSO3_Lobby_Start stores as the area-15 map number.
  Every reader of that number decides by range, so maps from 20 on behave as card lobbies: the card-lobby menu, music
  (lobby_b.adx), word set, fog record 37 and the area's light 15; the room banner reads "C<number - 14>".
- Caelum (runtime/lobby_ext.h) reads caelum_lobbies.txt from an active pack: one "<lobby number> <scene stem>
  <based-on map> <menu name>" per line. It extends the area's scene list and object-set (SET) list, and adds a
  teleporter row per lobby that the server lists. The based-on map (15-19, card lobbies 01-05) supplies the object
  set (teleporters, counters, tables) when the pack has no SET/<stem>o.dat.
- The server lists and joins the lobby: Teaserv's system/caelum-lobbies.txt "<lobby number> <name>", numbers from 20
  without gaps, and the pack in its mod list (caelum-modpacks.txt) so every admitted client has the scenes.

The project keeps a new lobby as added files named after its stem, map_cardlobby<number - 14> (lobby 20 =
map_cardlobby06): copies of the template card lobby's scene files, whose stock is the template file (Project.add_files
with a template), so Scenes-tab edits, Restore and the replacement checks work as on a stock scene. caelum_lobbies.txt
is the project's list (an added file, packed as is); the template of each lobby is its based-on map. The wizard also
copies SET/<stem>o.dat for editing under Quests > Placement sets. Online use of this gameplay file requires the
server-approved pack; locally enabled cosmetic packs retain the stock placement fallback. Creating, renaming and removing are single Undo steps.
"""
import re
from pathlib import PurePosixPath

from . import scene_lighting as sl
from .formats import FormatError

SPEC = 'caelum_lobbies.txt'
KIND = 'New lobbies'
FIRST, LAST = 20, 63                                  # Caelum keeps lobby list entries up to 63
TEMPLATES = {m: sl.LOBBY[m] for m in range(15, 20)}   # card lobbies 01-05 (area-15 map numbers 15-19)
SUFFIXES = ('n.rel', 'c.rel', '.gvm', '.tam', 's.gj', 's.gvm', 's.njm')
NAME_MAX = 32                                          # Teaserv's limit for the same name
STEM = re.compile(r'map_cardlobby(\d{2})', re.I)
HEADER = ('# Caelum extra lobbies (Caelum Modkit, New Lobby): <lobby number> <scene stem> <based-on map> <menu name>\n'
          '# The server lists them: Teaserv system/caelum-lobbies.txt "<lobby number> <name>"\n')


def stem_of(number):
    return f'map_cardlobby{number - 14:02d}'


def number_of_stem(stem):
    m = STEM.fullmatch(stem)
    return int(m.group(1)) + 14 if m and int(m.group(1)) + 14 >= FIRST else None


def default_name(number):
    return f'LOBBY-CARD{number - 14:02d}'


def check_name(name):
    name = name.strip()
    if not name:raise FormatError('Give the lobby a name for the teleporter menu')
    if len(name) > NAME_MAX:raise FormatError(f'A lobby name has at most {NAME_MAX} characters')
    if any(not (' ' <= c <= '~') for c in name) or name.startswith('#') or '"' in name:
        raise FormatError('A lobby name uses plain letters, digits, spaces and punctuation (no quotes, no leading #)')
    return name


def parse(text):
    """{number: (stem, based-on map, name)} from caelum_lobbies.txt as the runtime reads it."""
    out = {}
    for line in text.splitlines():
        line = line.strip()
        if not line or line.startswith('#'):continue
        parts = line.split(None, 3)
        if len(parts) < 3 or not parts[0].isdigit() or not parts[2].isdigit():raise FormatError(f'{SPEC}: bad line {line!r}')
        number, stem, base = int(parts[0]), parts[1], int(parts[2])
        name = parts[3].strip().strip('"') if len(parts) > 3 else stem
        if not FIRST <= number <= LAST or number in out or base not in TEMPLATES or stem != stem_of(number):
            raise FormatError(f'{SPEC}: bad line {line!r}')
        out[number] = (stem, base, name)
    return out


def serialize(lobbies):
    return (HEADER + ''.join(f'{n} {stem} {base} {name}\n' for n, (stem, base, name) in sorted(lobbies.items()))).encode('ascii')


def server_lines(lobbies):
    """Teaserv's system/caelum-lobbies.txt for these lobbies (numbers must run from 20 without gaps there)."""
    return ''.join(f'{n} {name}\n' for n, (_, _, name) in sorted(lobbies.items()))


def gaps(lobbies):
    return [n for n in range(FIRST, max(lobbies, default=FIRST - 1) + 1) if n not in lobbies]


def _disc_files(report):
    return {a['name'].lower(): a for a in report['assets'][:report['assets_count']] if a['depth'] == 0}


def template_files(report, base):
    """[(file name after the stem, disc asset)] of a stock card lobby's scene files."""
    files = _disc_files(report)
    out = []
    for suffix in SUFFIXES:
        asset = files.get(f'scene/{base}{suffix}'.lower())
        if asset:out.append((asset['name'].rsplit('/', 1)[1][len(base):], asset))
    return out


def templates(report):
    """[(map number, base name, label)] of the stock card lobbies a new lobby can start from."""
    files = _disc_files(report)
    return [(m, base, f'Card lobby {m - 14:02d}') for m, base in TEMPLATES.items() if f'scene/{base}n.rel' in files]


def spec_asset(project):
    return next((a for a in project.report['assets'][project.disc_count:] if a['name'] == SPEC), None)


def load(project):
    """{number: (stem, based-on map, name)} of the project's new lobbies at this point of the history."""
    asset = spec_asset(project)
    if asset is None or not project.new_file_present(asset['id']):return {}
    digest = project.edits[str(asset['id'])]
    cache = getattr(project, '_new_lobbies_cache', None)
    if cache is None or cache[0] != digest:
        cache = project._new_lobbies_cache = (digest, parse(project.object(digest).decode('ascii')))
    return dict(cache[1])


present = load


def lobby_of(name):
    """(number, file name after the stem) of an added new-lobby scene file name, or None."""
    path = PurePosixPath(name)
    if str(path.parent).lower() not in ('scene', 'set'):return None
    m = re.match(r'(map_cardlobby\d{2})(.*)$', path.name, re.I)
    number = number_of_stem(m.group(1)) if m else None
    return (number, m.group(2)) if number is not None else None


def template_for(project, name):
    """The disc asset id a new-lobby file named `name` copies at this point of the history (Project.template_of)."""
    found = lobby_of(name)
    entry = load(project).get(found[0]) if found else None
    if entry is None:return None
    asset = _disc_files(project.report).get(f'{PurePosixPath(name).parent}/{TEMPLATES[entry[1]]}{found[1]}'.lower())
    return asset['id'] if asset else None


def lobby_assets(project, number):
    """The project's added files of a lobby (present or not)."""
    out = []
    for asset in project.report['assets'][project.disc_count:]:
        meta = project.state.get('new_files', {}).get(str(asset['id']), {})
        found = lobby_of(asset['name'])
        if meta.get('template') is not None and found and found[0] == number:out.append(asset)
    return out


def free_number(project):
    have = load(project)
    return next((n for n in range(FIRST, LAST + 1) if n not in have), None)


def create(project, template_map, name, number=None):
    """Add a new lobby as one Undo step: the template card lobby's scene files (the project's current version) under
    the lobby's stem, and its line in caelum_lobbies.txt. Returns the lobby number."""
    if template_map not in TEMPLATES:raise FormatError('A new lobby starts from one of the card lobbies 01-05')
    have = load(project)
    number = free_number(project) if number is None else number
    if number is None:raise FormatError(f'This project already has every lobby number up to {LAST}')
    if not FIRST <= number <= LAST or number in have:raise FormatError(f'Lobby {number} is taken or outside {FIRST}-{LAST}')
    name = check_name(name)
    stem, base = stem_of(number), TEMPLATES[template_map]
    files = []
    for suffix, asset in template_files(project.report, base):
        files.append((f'Scene/{stem}{suffix}', asset['kind'], project.asset_bytes(asset['id']),
                      {'template': asset['id'], 'category': asset['category']}))
    if not files:raise FormatError(f'{base} is not on this disc')
    placement = _disc_files(project.report).get(f'set/{base}o.dat'.lower())
    if placement is None:raise FormatError('The template has no object placement file')
    files.append((f'SET/{stem}o.dat', 'Object placement set', project.asset_bytes(placement['id']),
                  {'template': placement['id'], 'category': 'Quests'}))
    have[number] = (stem, template_map, name)
    spec = spec_asset(project)
    edits = {}
    if spec is not None and project.new_file_present(spec['id']):edits[spec['id']] = serialize(have)
    else:files.append((SPEC, KIND, serialize(have)))
    project.add_files(files, edits, note=f'New lobby {number} ({stem}) from {base}')
    return number


def rename(project, number, name):
    have = load(project)
    if number not in have:raise FormatError(f'Lobby {number} is not in this project')
    stem, base, _ = have[number]
    have[number] = (stem, base, check_name(name))
    _commit(project, {spec_asset(project)['id']: serialize(have)})


def _commit(project, edits, removing=()):
    changes = dict(project.edits)
    for asset_id in removing:changes.pop(str(asset_id), None)
    for asset_id, data in edits.items():changes[str(asset_id)] = project.store(data)
    project.change(changes, removing={str(i) for i in removing})


def remove(project, number):
    """Remove a new lobby (its files and its line) as one Undo step."""
    have = load(project)
    if number not in have:raise FormatError(f'Lobby {number} is not in this project')
    ids = [a['id'] for a in lobby_assets(project, number) if project.new_file_present(a['id'])]
    del have[number]
    spec = spec_asset(project)['id']
    if have:_commit(project, {spec: serialize(have)}, removing=ids)
    else:_commit(project, {}, removing=ids + [spec])


def check(project):
    """Build check: every listed lobby has its render REL (the runtime skips a line without it)."""
    for number, (stem, _, _) in load(project).items():
        if not any(a['name'].lower() == f'scene/{stem}n.rel' and project.new_file_present(a['id']) for a in lobby_assets(project, number)):
            raise FormatError(f'Lobby {number} has no Scene/{stem}n.rel: remove it with New Lobby or Undo')
