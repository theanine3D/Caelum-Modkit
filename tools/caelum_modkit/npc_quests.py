"""Quest scripts that create an NPC player from a named appearance (npcplayerchar.dat record), for the NPCs tab's
Related list.

The quest VM opcodes that make an NPC player take a first register and read their arguments from the registers after
it; one of them is the npcplayerchar.dat record (TNpcPlayer::load_npc_player_template / build_npc_player_record):
- npc_crp (0x66), npc_crptalk (0x7D): x, y, z, heading, leader / injured, record -> register + 5
  (pso-decomp QuestOpcodeHandlers.cpp qst_op_npc_crp, qst_op_npc_crptalk; Episode III handler 801086D4 reads the
  same registers);
- npc_crptalk_id: x, y, z, heading, injured, record, slot -> register + 5;
- npc_crp_id: x, y, z, heading, leader, slot, record -> register + 6;
- npc_talk_pl (0x79): x, y, z, scale, heading, record, mode, id -> register + 5 (set_params[0] of the TNpcTalkTrigger,
  whose spawner loads that record).
The record is the value of the last `leti` to that register before the call in the script (every call on the Episode
III PAL and Episode I&II Plus USA discs is set that way).

A quest can also hand the game an appearance record of its own: prepare_npc_visual <label> copies the 0x50 bytes at
the label into quest_npc_visual_record (qst_op_prepare_npc_visual), enable_npc_visual sets quest_npc_visual_pending,
and the next NPC player the game makes takes that record in place of its npcplayerchar.dat row
(load_npc_player_template / build_npc_player_record clear the flag). looks() ties a look to the NPC created in the
same straight-line block (looks_of). The look can be another character entirely: Seat of the Heart (Plus discs)
draws MARVEL in HOPKINS's place.
"""
import struct
import re

from . import quest_script as qsc

RECORD_REGISTER = {'npc_crp': 5, 'npc_crp_id': 6, 'npc_crptalk': 5, 'npc_crptalk_id': 5, 'npc_talk_pl': 5}
LOOKBACK = 60   # instructions searched back for the setter


# Episode I&II field NPC models that a named appearance (npcplayerchar.dat, by name) is also drawn with, from
# pso-decomp: TObjNpcKenkyu loads bm_npc_kenkyu.bml / kenkyu_body.nj (TObjNpcKenkyu.cpp:18-19); it is the Lab's NPC
# class 0xD0 that The East Tower and The West Tower place in the Lab, where the Chief says "Hopkins, guide him to the
# Lab" and that NPC speaks the teleporter lines. Elsewhere (The Grave's Butler) HOPKINS is npcplayerchar.dat's record.
FIELD_NPCS = {"bm_npc_kenkyu.bml": ("HOPKINS", "the Lab NPC (TObjNpcKenkyu) of The East Tower and The West Tower")}


def field_npc_of(name):
    """(appearance name, where) for a field NPC model file standing for a named appearance, else None."""
    return FIELD_NPCS.get(name.lower())


def field_npcs_for(name):
    """[(model file, where)] of the field NPC models a named appearance is also drawn with."""
    return [(model, where) for model, (who, where) in FIELD_NPCS.items() if who == name.strip().upper()]


def record_at(ins, k):
    """The npcplayerchar.dat record of NPC-creating instruction ins[k], or None (not one / value not known)."""
    i = ins[k]
    offset = RECORD_REGISTER.get(i.name)
    if offset is None or not i.args or i.args[0][0] != 'b':
        return None
    register = i.args[0][1] + offset
    for p in reversed(ins[max(0, k - LOOKBACK):k]):
        if p.name in RECORD_REGISTER or not p.args or p.args[0] != ('b', register):
            continue
        if p.name == 'leti' and len(p.args) > 1:
            return p.args[1][1]
        return None   # another writer of the register: value unknown
    return None


def records_of(script):
    """{npcplayerchar.dat record: count} of the NPC-creating calls of a decoded script."""
    out = {}
    for k in range(len(script.instructions)):
        record = record_at(script.instructions, k)
        if record is not None:
            out[record] = out.get(record, 0) + 1
    return out


def looks_of(script):
    """[(label, 0x50-byte record as stored (little-endian numbers), [records whose NPC slot it is drawn in])]: the
    script's own appearance records (prepare_npc_visual), each with the npcplayerchar.dat records of the NPC players
    created while it is pending (enable_npc_visual).

    Only a creation in the same straight-line block counts: a label start, ret or unconditional jmp ends the block
    and drops the pending look (the scripts set the look, then create the NPC, in one block; following calls and
    jumps would need the quest's run-time path). Every look is still listed, linked or not."""
    ins = script.instructions
    starts = {o for o in script.labels if o != 0xFFFFFFFF}
    found, pending, current = {}, False, None
    for k, i in enumerate(ins):
        if k and getattr(i, 'pc', None) in starts:
            pending, current = False, None
        if i.name in ('ret', 'jmp'):
            pending, current = False, None
            continue
        if i.name == 'prepare_npc_visual' and i.args:
            label = i.args[0][1]
            offset = script.labels[label] if 0 <= label < len(script.labels) else 0xFFFFFFFF
            if offset == 0xFFFFFFFF or offset + 0x50 > len(script.code):
                current = None
                continue
            current = label
            found.setdefault(label, (bytes(script.code[offset:offset + 0x50]), []))
        elif i.name == 'enable_npc_visual':
            pending = True
        elif i.name in RECORD_REGISTER and pending:
            pending = False
            record = record_at(ins, k)
            if current is not None and record is not None and record not in found[current][1]:
                found[current][1].append(record)
    return [(label, data, sorted(records)) for label, (data, records) in found.items()]


def look_name(data):
    return data[:16].split(b'\0')[0].decode('latin-1').strip() or '(no name)'


def looks(report, reader):
    """[{name, visual (as stored), label, drawn_for: [records], scripts: [asset ids], pick: asset id, title}]: the quests' own
    appearance records over every quest script of the disc / project, one per record and script (its language copies
    folded into the English one, else the first)."""
    return scan(report, reader)[1]


def scan(report, reader):
    """(uses, looks) in one pass over every quest script of the disc / project (each script decoded once): see uses()
    and looks()."""
    game = (report.get('identity') or {}).get('game', 'ep3')
    out, titles, groups = {}, {}, {}
    for asset in report['assets']:
        if not qsc.is_script(asset):
            continue
        try:
            script = qsc.Script(bytes(reader.read(asset['id'])), asset['name'], game)
        except Exception:
            continue
        found = records_of(script)
        for record in found:
            out.setdefault(record, []).append(asset['id'])
        has_looks = any(i.name == 'prepare_npc_visual' for i in script.instructions)
        if not found and not has_looks:
            continue
        title = script.text(script.data[0x14:0x34].split(b'\0')[0]).strip()
        if found:
            titles[asset['id']] = title
        for label, data, records in (looks_of(script) if has_looks else []):
            row = groups.setdefault((language_key(asset['name']), data), {
                'name': look_name(data), 'visual': data, 'label': label, 'drawn_for': [], 'scripts': [], 'titles': {}})
            row['scripts'].append(asset['id']);row['titles'][asset['id']] = title
            row['drawn_for'] = sorted(set(row['drawn_for']) | set(records))
    looks = []
    for key in sorted(groups, key=lambda k: (k[0], groups[k]['name'], k[1])):
        row = groups[key]
        pick = next((i for i in row['scripts'] if qsc.language(report['assets'][i]['name']) == 'e'), row['scripts'][0])
        row['pick'] = pick;row['title'] = row['titles'][pick]
        looks.append(row)
    return (out, titles), looks


def uses(report, reader):
    """({npcplayerchar.dat record: [script asset id]}, {script asset id: title}) over every quest script of the disc /
    project; the title is the script header's quest name."""
    return scan(report, reader)[0]


def language_key(name):
    """A script's name without its language letter (quest_script.language): the five language copies share it."""
    return re.sub(r'_[efgjs]((?:_u)?\.bin)$', r'_*\1', name.lower())


def related_rows(report, asset_ids, titles=None):
    """[(label, asset id)]: one row per script, its language copies folded into the English one (else the first); a
    script that is no story chapter shows its quest name (titles from uses)."""
    from .quest_flags import chapter_name
    groups = {}
    for i in asset_ids:
        groups.setdefault(language_key(report['assets'][i]['name']), []).append(i)
    rows = []
    for key in sorted(groups):
        ids = groups[key]
        pick = next((i for i in ids if qsc.language(report['assets'][i]['name']) == 'e'), ids[0])
        name = report['assets'][pick]['name']
        where = chapter_name(name);base = name.rsplit('/', 1)[-1]
        title = (titles or {}).get(pick, '')
        label = f"{where} · {base}" if where != base else (f"{title} · {base}" if title else base)
        if len(ids) > 1:
            label += f" (+{len(ids) - 1} languages)"
        rows.append((label, pick))
    return rows
