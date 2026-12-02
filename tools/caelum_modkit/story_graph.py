"""Story graph: the Hunters and Arkz campaigns as chapters → battle maps → outcomes, assembled from the
chapter descriptors (chapter_descriptor), the chapter scripts (quest_script) and the flag meanings (quest_flags).

For each chapter: its maps; the script labels that offer each map (they set flag 2000+map, the Entry Counter's
test); every battle outcome on that map (opponent, NEXT chapter / END of story / CHAIN to another battle, the
flag set when won, character episode and CPU chat files); and the game-wide flags (outside the chapter's own
ranges) the chapter script tests or sets — e.g. Hunters ch.22 testing 8001 "Arkz story cleared".
"""
from . import chapter_descriptor as cd, quest_flags as qf, quest_script as qsc
from .formats import FormatError

SIDES = (('hero', 'Hunters'), ('dark', 'Arkz'))


def _local(n):
    """Flags that belong to one chapter (reset at chapter start) or are map flags of its own maps."""
    return 500 <= n < 1000 or 1500 <= n < 2000 or 8008 <= n < 8058


def build(report, reader):
    """{'Hunters': [chapter, ...], 'Arkz': [...]}; chapter = dict(number, descriptor, script, maps, outcomes,
    external_flags, error)."""
    usage = qf.usage(report, reader)
    by_name = {a['name']: a for a in report['assets'] if a['depth'] == 0}
    out = {}
    for prefix, side in SIDES:
        chapters = []
        for number in range(1, 100):
            desc = by_name.get(f'Scenario/snr_{prefix}_{number:02d}/{prefix}_{number:02d}.bin')
            if desc is None or (desc['locator'][0].get('new') and str(desc['id']) not in reader.edits):break   # an added chapter undone
            letter = prefix[0]
            script = by_name.get(f'Scenario/snr_{prefix}_{number:02d}/map_city_scenario_{letter}_{number:03d}_e.bin')
            chapter = {'side': side, 'number': number, 'descriptor': desc['id'], 'script': script['id'] if script else None,
                       'maps': [], 'outcomes': [], 'external_flags': [], 'error': None}
            try:d = cd.parse(reader.read(desc['id']))
            except FormatError as error:
                chapter['error'] = str(error);chapters.append(chapter);continue
            chapter['characters'] = [cd.character(c['character']) for c in d['characters']]
            for m in d['maps']:
                setters = [label for asset_id, label, action in usage.get(2000 + m['map'], [])
                           if asset_id == chapter['script'] and action in ('set', 'assign')]
                chapter['maps'].append({'map': m['map'], 'offered_by': sorted(set(setters)), 'reward_keeps': m['reward']})
            for i, b in enumerate(d['battles']):
                chain_map = d['battles'][b['chain']]['map'] if b['result'] == 3 and 0 <= b['chain'] < len(d['battles']) else None
                chapter['outcomes'].append({'index': i, 'map': b['map'], 'type': cd.TYPES.get(b['type'], b['type']),
                                            'opponent': cd.character(b['opponent']), 'result': b['result'], 'chain': b['chain'],
                                            'chain_map': chain_map, 'flag': None if b['flag'] == cd.NO_FLAG else b['flag'],
                                            'event_a': b['event_a'], 'event_b': b['event_b'], 'ai_talk': b['ai_talk']})
            if chapter['script'] is not None:
                own_maps = {m['map'] for m in d['maps']}
                seen = {}
                for flag, uses in usage.items():
                    if _local(flag) or (2000 <= flag < 5000 and (flag % 1000) in own_maps):continue
                    for asset_id, label, action in uses:
                        if asset_id == chapter['script']:seen.setdefault(flag, set()).add(action)
                chapter['external_flags'] = [(flag, sorted(actions), qf.engine(flag)[0]) for flag, actions in sorted(seen.items())]
            chapters.append(chapter)
        out[side] = chapters
    return out


RESULT_WORDS = {0: 'stay', 1: 'NEXT chapter', 2: 'END of story', 3: 'CHAIN'}


def outcome_text(o):
    who = '' if o['opponent'] == 'ALL' else f' vs {o["opponent"]}'
    what = RESULT_WORDS.get(o['result'], str(o['result']))
    if o['result'] == 3 and o['chain_map'] is not None:what += f' → m000{o["chain_map"]:03d}p'
    files = [f for f in (o['event_a'], o['event_b']) if f]
    return f'm000{o["map"]:03d}p{who}: {what}' + (f' (plays {", ".join(files)})' if files else '')


def advancing_maps(chapter):
    return sorted({o['map'] for o in chapter['outcomes'] if o['result'] == 1})


def ending_maps(chapter):
    return sorted({o['map'] for o in chapter['outcomes'] if o['result'] == 2})


def describe(chapter):
    """Readable lines for one chapter."""
    lines = [f'{chapter["side"]} chapter {chapter["number"]}']
    if chapter['error']:return lines + [f'Descriptor could not be read: {chapter["error"]}']
    lines.append('Story characters allowed: ' + ', '.join(chapter.get('characters', [])))
    for m in chapter['maps']:
        offered = ('offered by script label ' + ', '.join(map(str, m['offered_by']))) if m['offered_by'] else 'not offered by the script (reached by CHAIN or another chapter)'
        lines.append(f'Map m000{m["map"]:03d}p — {offered}')
        for o in chapter['outcomes']:
            if o['map'] == m['map']:lines.append('    ' + outcome_text(o))
    if chapter['external_flags']:
        lines.append('Game-wide flags this chapter\'s script uses:')
        for flag, actions, name in chapter['external_flags']:lines.append(f'    {flag} {name} ({", ".join(actions)})')
    return lines


def to_dot(graph):
    """Graphviz text: one cluster per chapter with its maps; NEXT edges to the next chapter, CHAIN edges between
    maps, END nodes."""
    def q(text):return '"' + str(text).replace('\\', '\\\\').replace('"', '\\"') + '"'
    lines = ['digraph story {', '  rankdir=LR; node [shape=box, fontname="Arial", fontsize=10]; edge [fontsize=9];']
    for side, chapters in graph.items():
        lines.append(f'  subgraph {q("cluster_" + side)} {{ label={q(side)};')
        for c in chapters:
            cid = f'{side}_{c["number"]}'
            title = '%s ch.%d' % (side, c['number'])
            lines.append(f'    subgraph {q("cluster_" + cid)} {{ label={q(title)};')
            for m in c['maps']:
                label = f'm000{m["map"]:03d}p' + (f'\\noffered by label {",".join(map(str, m["offered_by"]))}' if m['offered_by'] else '')
                lines.append(f'      {q(cid + "_" + str(m["map"]))} [label={q(label)}];')
            lines.append('    }')
        lines.append('  }')
        for i, c in enumerate(chapters):
            cid = f'{side}_{c["number"]}'
            for o in c['outcomes']:
                src = q(cid + '_' + str(o['map']))
                tag = '' if o['opponent'] == 'ALL' else f' vs {o["opponent"]}'
                if o['result'] == 1 and i + 1 < len(chapters) and chapters[i + 1]['maps']:
                    nxt = chapters[i + 1];dst = q(f'{side}_{nxt["number"]}_{nxt["maps"][0]["map"]}')
                    lines.append(f'  {src} -> {dst} [label={q("NEXT" + tag)}, color="#2a7"];')
                elif o['result'] == 2:
                    end = q(f'{side}_end');lines.append(f'  {end} [shape=doubleoctagon, label={q(side + " ending")}];')
                    lines.append(f'  {src} -> {end} [label={q("END" + tag)}, color="#a27"];')
                elif o['result'] == 3 and o['chain_map'] is not None:
                    lines.append(f'  {src} -> {q(cid + "_" + str(o["chain_map"]))} [label={q("CHAIN" + tag)}, style=dashed];')
    lines.append('}')
    return '\n'.join(lines) + '\n'
