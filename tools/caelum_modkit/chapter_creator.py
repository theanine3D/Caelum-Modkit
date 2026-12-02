"""New story chapters: a chapter made from an existing one (the template), with its own number and file names.

How the game finds a chapter (port / decompiles): ``PSO3_ScenarioChapter_Ctor`` 0x802CC5F4 loads
"<dir>/<hero_|dark_><chapter+1:02d>.bin", the chapter being the saved counter ``DeckID`` 0x2E (Hunters) / 0x2F (Arkz)
(game data +0x12B4 + id * 4, a u32); ``PSO3_Scenario_GetDirName`` names the folder "scenario/snr_<hero|dark>_<NN>".
The counter advances by one in ``PSO3_Deck_AssignIdIfBattleMode2`` when flag 8004 / 8005 (set by a battle whose
result is NEXT, ``StoryEvent_ApplyResult``) is set, with no upper limit; its other readers only build these names
(BGM uses its own counters 0x28/0x29). So chapter N+1 after the last one loads when its files exist, and the last
chapter's battles lead to it when their result is NEXT instead of END.

The runtime serves modpack files by file name (pso_mods.cpp ``lookup``), so a new chapter's files carry their own
names: hero_23.bin, map_city_scenario_h_023_{e,f,g,j,s}.bin, map_city_scenario_h_023_e.dat / _o.dat. They become
files the project adds (Project.add_files): the Chapter, Script and Placements editors open them like disc files.

A copied script keeps the template's flags. Map flags are the game's per map, not per chapter: a won battle sets
3000+map and 4000+map (``DeckCard_AddBatch``) and scripts test 4000+map; a chapter's maps are offered through
2000+map. When maps are renumbered, every flag 2000/3000/4000+old map in the scripts and the battles' won flags
follow. A chapter that plays maps an earlier chapter already played can clear those flags once, when the chapter is
first entered (guarded by a chapter flag, Hunters 500-999 / Arkz 1500-1999, which the game clears at each chapter start,
``GlobalFlag_AssignDeckId``), so the copied script starts as the template's did.
"""
import re

from . import chapter_descriptor as cd, quest_script as qsc
from .formats import FormatError

SIDES = {'hero': 'Hunters', 'dark': 'Arkz'}
LANGUAGES = ('e', 'f', 'g', 'j', 's')
MAP_BASES = (2000, 3000, 4000)
COUNTER = {'hero': 0x2E, 'dark': 0x2F}   # DeckID ids of the chapter counters


def stem(side, number):
    return f'map_city_scenario_{side[0]}_{number:03d}'


def folder(side, number):
    return f'Scenario/snr_{side}_{number:02d}'


def chapter_files(report, side, number):
    """{'descriptor': asset, 'scripts': {lang: asset}, 'npcs': asset, 'objects': asset} of a chapter (disc or added)."""
    base = folder(side, number).lower() + '/'
    name = stem(side, number)
    out = {'scripts': {}}
    for a in report['assets']:
        low = a['name'].lower()
        if a['depth'] or not low.startswith(base):continue
        tail = low[len(base):]
        if tail == f'{side}_{number:02d}.bin':out['descriptor'] = a
        elif tail == f'{name}_e.dat':out['npcs'] = a
        elif tail == f'{name}_o.dat':out['objects'] = a
        elif tail.startswith(name + '_') and tail.endswith('.bin') and qsc.is_script(a):out['scripts'][qsc.language(tail)] = a
    return out


def present(project, asset):
    """A disc file, or a file the project adds that exists at this point of its history."""
    return not asset['locator'][0].get('new') or (project is not None and str(asset['id']) in project.edits)


def chapters(report, project, side):
    """[{number, descriptor (parsed), files, added}] for one side, in order (stops at the first missing number)."""
    from .scene_import import Reader
    reader = Reader(report, project)
    out = []
    for number in range(1, 1000):
        files = chapter_files(report, side, number)
        desc = files.get('descriptor')
        if desc is None or not present(project, desc):break
        try:d = cd.parse(reader.read(desc['id']))
        except FormatError as error:d = {'error': str(error), 'maps': [], 'battles': [], 'characters': []}
        out.append({'number': number, 'descriptor': d, 'files': files, 'added': bool(desc['locator'][0].get('new')),
                    'title': title_of(project, desc)})
    return out


def title_of(project, asset):
    meta = (project.state.get('new_files', {}) if project is not None else {}).get(str(asset['id'])) or {}
    return meta.get('title', '')


def summary(chapter):
    """One line about a chapter: maps and opponents."""
    d = chapter['descriptor']
    if 'error' in d:return f"ch.{chapter['number']}: {d['error']}"
    maps = ', '.join(str(m['map']) for m in d['maps']) or 'no maps'
    opponents = sorted({cd.character(b['opponent']) for b in d['battles']})
    ends = sorted({cd.RESULTS.get(b['result'], b['result']) for b in d['battles']})
    text = f"ch.{chapter['number']}" + (f" \"{chapter['title']}\"" if chapter.get('title') else '') + (' (added)' if chapter['added'] else '')
    return f"{text}: maps {maps}; vs {', '.join(opponents[:6])}{' ...' if len(opponents) > 6 else ''}; {', '.join(ends)}"


def all_maps(report, project):
    """{map: [(side, chapter)]} over every chapter of both sides: the battle maps a chapter can use."""
    out = {}
    for side in SIDES:
        for ch in chapters(report, project, side):
            for m in ch['descriptor'].get('maps', []):out.setdefault(m['map'], []).append((side, ch['number']))
    return out


def _flag_ops():
    from .quest_flags import FLAG_OPS
    return FLAG_OPS


def renumber_maps(script, mapping):
    """Script items with every flag 2000/3000/4000 + old map changed to the new map (count of changed args)."""
    flags = {base + old: base + new for old, new in mapping.items() if old != new for base in MAP_BASES}
    items, changed = [], 0
    for item in qsc.program(script):
        if not isinstance(item, tuple) and item.name in _flag_ops() and item.args and item.args[0][0] == 'h' and item.args[0][1] in flags:
            item = qsc.Instruction(item.pc, item.op, item.name, item.decoder, [('h', flags[item.args[0][1]])] + list(item.args[1:]), item.end)
            changed += 1
        items.append(item)
    return items, changed


CHAPTER_FLAGS = {'hero': range(500, 1000), 'dark': range(1500, 2000)}   # cleared at each chapter start (GlobalFlag_AssignDeckId)


def free_chapter_flag(scripts, side='hero'):
    """A chapter flag of the side (Hunters 500-999, Arkz 1500-1999) no script of the chapter uses, highest first."""
    used = set()
    for s in scripts:
        for ins in s.instructions:
            if ins.name in _flag_ops() and ins.args and ins.args[0][0] == 'h':used.add(ins.args[0][1])
    for flag in reversed(CHAPTER_FLAGS[side]):
        if flag not in used:return flag
    raise FormatError('Every chapter flag of this side is used by the script; cannot add the map-flag reset')


def free_register(scripts):
    used = set()
    for s in scripts:
        for ins in s.instructions:
            for kind, value in ins.args:
                if kind == 'b' and ins.name != 'arg_pushb':used.add(value)
                if kind == 'R':used.update(value)
    for r in range(255, -1, -1):
        if r not in used:return r
    raise FormatError('The script uses every register; cannot add the map-flag reset')


def add_reset(script, items, flags, guard, register):
    """Items with, at the top of label 0 (run on every entry to the city), a once-per-chapter clear of flags."""
    labels = {n for item in items if isinstance(item, tuple) for n in [item[1]]}
    skip = max(labels | set(range(len(script.labels)))) + 1
    t = qsc.table();by_name = {v[0]: (int(k, 16), v[1]) for k, v in t['ops'].items()}
    def ins(name, *args):
        op, decoder = by_name[name];return qsc.Instruction(-1, op, name, decoder, list(args), -1)
    block = [ins('gget', ('h', guard), ('b', register)), ins('jmp_on', ('h', skip), ('R', [register]))]
    block += [ins('gclear', ('h', f)) for f in sorted(flags)]
    block += [ins('gset', ('h', guard)), ('label', skip)]
    at = items.index(('label', 0)) + 1
    while at < len(items) and isinstance(items[at], tuple):at += 1
    return items[:at] + block + items[at:]


def plan(report, project, side, template, number=None, title='', map_mapping=None, opponents=None, characters=None,
         link=True, link_battles=None, ends_story=True, reset_map_flags=True):
    """What creating the chapter adds and changes. side 'hero' / 'dark'; template: chapter number of that side.
    map_mapping {template map: new map}; opponents {battle index: story character}; characters [indices] (None =
    the template's); link: the side's last chapter leads here (its battles link_battles, default its END battles,
    become NEXT); ends_story: this chapter's NEXT battles become END (it is the last chapter).
    Returns {'files': [(path, kind, bytes)], 'edits': {asset id: bytes}, 'lines': [summary], 'number', ...}."""
    from .scene_import import Reader
    if side not in SIDES:raise FormatError('Side must be hero (Hunters) or dark (Arkz)')
    reader = Reader(report, project)
    existing = chapters(report, project, side)
    if not existing:raise FormatError('No chapters on this side')
    last = existing[-1]['number']
    number = last + 1 if number is None else number
    if number != last + 1:
        raise FormatError(f'The game finds chapters by number, one after another: the next {SIDES[side]} chapter is {last + 1}')
    if number > 99:raise FormatError('Chapter numbers above 99 are not supported (two-digit folder names)')
    source = next((c for c in existing if c['number'] == template), None)
    if source is None:raise FormatError(f'{SIDES[side]} chapter {template} does not exist')
    files = source['files']
    if 'error' in source['descriptor']:raise FormatError(f'Template descriptor: {source["descriptor"]["error"]}')
    if not files.get('npcs') or not files.get('objects') or set(files['scripts']) != set(LANGUAGES):
        raise FormatError('The template chapter lacks its NPC set, object set or one of its five scripts')
    if any(ch in title for ch in '\r\n\t') or len(title) > 80:raise FormatError('The title is one line of at most 80 characters')
    d = {k: (list(v) if isinstance(v, list) else v) for k, v in source['descriptor'].items()}
    d['maps'] = [dict(m) for m in d['maps']];d['battles'] = [dict(b) for b in d['battles']];d['characters'] = [dict(c) for c in d['characters']]
    name = stem(side, number)
    d['chapter'] = number;d['script'] = name;d['objects'] = name + '_o';d['npcs'] = name + '_e'
    mapping = {m['map']: m['map'] for m in d['maps']}
    for old, new in (map_mapping or {}).items():
        if old not in mapping:raise FormatError(f'Map {old} is not one of the template\'s maps')
        if not 0 <= new < 1000:raise FormatError('Map numbers are 0-999')
        mapping[old] = new
    if len(set(mapping.values())) != len(mapping):raise FormatError('Two of the chapter\'s maps would become the same map')
    known = all_maps(report, project)
    unknown = sorted(m for m in mapping.values() if m not in known)
    if unknown:raise FormatError('No chapter on the disc uses map ' + ', '.join(map(str, unknown)) + ': pick a battle map the game has')
    for m in d['maps']:m['map'] = mapping[m['map']]
    for i, b in enumerate(d['battles']):
        if b['map'] in mapping:
            old = b['map'];b['map'] = mapping[old]
            if b['flag'] == 4000 + old:b['flag'] = 4000 + mapping[old]
        if opponents and i in opponents:
            if not 0 <= opponents[i] <= cd.ALL:raise FormatError('Opponent must be a story character (0-41) or 42 (ALL)')
            b['opponent'] = opponents[i]
        if ends_story and b['result'] == 1:b['result'] = 2
    if characters is not None:
        if any(not 0 <= c < cd.ALL for c in characters):raise FormatError('Story characters are 0-41')
        reward = {c['character']: c['reward'] for c in d['characters']}
        d['characters'] = [{'character': c, 'reward': reward.get(c, False)} for c in characters]
    descriptor = cd.build(d)
    # scripts: map flags renumbered; the reused maps' flags cleared once at chapter start
    scripts = {lang: qsc.Script(reader.read(files['scripts'][lang]['id']), files['scripts'][lang]['name']) for lang in LANGUAGES}
    reused = sorted(m for m in mapping.values() if any(where != (side, number) for where in known.get(m, [])))
    guard = register = None
    if reset_map_flags and reused:
        guard, register = free_chapter_flag(scripts.values(), side), free_register(scripts.values())
    out_files, renumbered = [], 0
    folder_name = folder(side, number)
    out_files.append((f'{folder_name}/{side}_{number:02d}.bin', 'Story chapter descriptor', descriptor))
    for lang in LANGUAGES:
        s = scripts[lang]
        items, n = renumber_maps(s, mapping);renumbered = max(renumbered, n)
        if guard is not None:items = add_reset(s, items, {base + m for m in reused for base in MAP_BASES}, guard, register)
        data = qsc.assemble(s, items)
        qsc.Script(data, f'{name}_{lang}.bin')   # decodes
        out_files.append((f'{folder_name}/{name}_{lang}.bin', 'Quest bytecode', data))
    out_files.append((f'{folder_name}/{name}_e.dat', 'NPC placement set', reader.read(files['npcs']['id'])))
    out_files.append((f'{folder_name}/{name}_o.dat', 'Object placement set', reader.read(files['objects']['id'])))
    # the previous last chapter leads here
    edits, lines = {}, []
    previous = existing[-1]
    if link:
        pd = previous['descriptor']
        if 'error' in pd:raise FormatError(f'Chapter {last}: {pd["error"]}')
        chosen = [i for i, b in enumerate(pd['battles']) if b['result'] == 2] if link_battles is None else list(link_battles)
        if not chosen:raise FormatError(f'Chapter {last} has no battle that ends the story; choose the battles that lead on')
        pd = dict(pd, battles=[dict(b) for b in pd['battles']])
        for i in chosen:
            if not 0 <= i < len(pd['battles']):raise FormatError(f'Chapter {last} has no battle {i}')
            pd['battles'][i]['result'] = 1
        edits[previous['files']['descriptor']['id']] = cd.build(pd)
        lines.append(f'{SIDES[side]} chapter {last}: battle(s) {", ".join(map(str, chosen))} now lead to chapter {number} (NEXT instead of END).')
    else:
        lines.append(f'Not linked: no chapter leads to chapter {number} yet (link it later in chapter {last}: a battle result NEXT).')
    lines.insert(0, f'New {SIDES[side]} chapter {number}' + (f' "{title}"' if title else '') + f', made from chapter {template}.')
    lines.append(f'Maps: ' + ', '.join(f'{old} -> {new}' if old != new else str(new) for old, new in mapping.items())
                 + (f' ({renumbered} map flag use(s) renumbered in each script)' if renumbered else ''))
    if guard is not None:
        lines.append(f'{_maps(reused)} played in other chapters too: {"their" if len(reused) > 1 else "its"} offered / played / won '
                     f'flags are cleared when this chapter is first entered (guard flag {guard}, register r{register}).')
    elif reused:
        lines.append(f'{_maps(reused)} played in other chapters too; {"their" if len(reused) > 1 else "its"} won flags may already be set.')
    lines.append('Battles: ' + '; '.join(f'{i}: map {b["map"]} vs {cd.character(b["opponent"])} -> {cd.RESULTS.get(b["result"])}'
                                         for i, b in enumerate(d['battles'])))
    lines.append('Deck characters: ' + ', '.join(cd.character(c['character']) for c in d['characters']))
    lines.append('Files: ' + ', '.join(p.rsplit('/', 1)[1] for p, _, _ in out_files))
    return {'side': side, 'number': number, 'template': template, 'title': title, 'files': out_files, 'edits': edits,
            'lines': lines, 'descriptor': d, 'reset': (guard, register, reused)}


def _maps(maps):
    return (f'Maps {", ".join(map(str, maps[:-1]))} and {maps[-1]} are' if len(maps) > 1 else f'Map {maps[0]} is')


def create(project, plan):
    """Add the planned chapter to the project (one Undo step). Returns the new descriptor's asset id."""
    note = f'New {SIDES[plan["side"]]} chapter {plan["number"]} (from chapter {plan["template"]}), added by this project'
    ids = project.add_files(plan['files'], plan['edits'], note=note)
    for asset_id in ids:
        project.state['new_files'][str(asset_id)]['title'] = plan['title']
    return ids[0]


def counter_patch(project_report_ram_base, side, number):
    """A PSO_RAMPATCH line that puts the saved chapter counter on chapter `number` (test aid: game data pointer at
    r13-0x540C, counters at +0x12B4 + id * 4; the counter holds chapter - 1)."""
    address = project_report_ram_base + 0x12B4 + COUNTER[side] * 4
    return f'{address:08X} {number - 1:08X}\n'
