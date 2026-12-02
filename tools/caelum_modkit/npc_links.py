"""Links between field NPC models (NPCs tab, character_catalog.field_npcs) and the placements that spawn them
(quest_sets: story chapter, free-battle city and lobby NPC sets).

A placement's class comes from the set's area table (quest_sets.class_of). Which catalog entry it draws:
- the story side picks the hero or dark archive (r13-0x4408: TObjNpcHeroScientist_LoadModel 802E0CA4,
  TObjNpcHeroGovernor loader 802E79A0, TObjNpcHeroAide loader 802F552C); a set under Scenario/snr_dark_* is
  Arkz, every other set Hunters (the free-battle city is the Hunters city, map_city00);
- the model number is the record's Angle X, mapped as the game does:
  TObjNpcHeroScientist_SelectModelEntry 802E09E8: < 0 or > 3 → 0;
  TObjNpcHeroAide_GetModelEntry 802F536C: Arkz 0-2 (else 0); Hunters 0 → 0, 1-2 → 1, anything else → 2;
  other classes have one model (entry 0).
"""
from . import quest_sets as qs


def side_of(set_name):
    return 'dark' if 'snr_dark' in set_name.lower() else 'hero'


def model_number(cls, side, angle_x):
    if cls == 'TObjNpcHeroScientist':
        return angle_x if 0 <= angle_x <= 3 else 0
    if cls == 'TObjNpcHeroAide':
        if side == 'dark':
            return angle_x if 0 <= angle_x <= 2 else 0
        return 0 if angle_x == 0 else (1 if angle_x in (1, 2) else 2)
    return 0


def entry_for(field_npcs, cls, side, number):
    """Index of the catalog entry a placement of `cls` draws, else None."""
    rows = [(i, n) for i, n in enumerate(field_npcs) if n['cls'] == cls and not n.get('unused')]
    if len(rows) > 1:   # side-specific archives (hero / dark in the entry name)
        sided = [(i, n) for i, n in rows if f'({side} side' in n['name'].lower() or f'{side} side' in n['name'].lower()]
        rows = sided or rows
    exact = [i for i, n in rows if n.get('model_ordinal', 0) == number]
    return exact[0] if exact else (rows[0][0] if rows else None)


def placements(report, reader, field_npcs):
    """{catalog index: [(set asset id, record index, where, position)]} over every NPC placement set."""
    out = {}
    for asset in report['assets']:
        if not qs.is_set(asset) or qs.kind_of(asset['name']) != qs.NPC:continue
        try:records = qs.parse(reader.read(asset['id']), qs.NPC)
        except Exception:continue
        area = qs.area_of(asset['name'], qs.NPC, {r['type'] for r in records});side = side_of(asset['name'])
        where = place_name(asset['name'])
        for r in records:
            cls = qs.class_of(qs.NPC, area, r['type'])
            if not cls:continue
            index = entry_for(field_npcs, cls, side, model_number(cls, side, r['angle'][0]))
            if index is not None:out.setdefault(index, []).append((asset['id'], r['index'], where, r['pos']))
    return out


def place_name(name):
    from .quest_flags import chapter_name
    return chapter_name(name)
