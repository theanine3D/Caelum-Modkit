"""The 3D models of creature and item cards (Creatures and Items tabs), from the PAL game code.

Creatures: a creature card's battle figure comes from the figure table at 0x80473130 (0x18-byte rows {u32,
ClassInit / load, release, Create, u32 card id, 0}; 187 rows, 115 creature and boss cards, the rest story
characters). Each figure class picks its model in its own Ctor (a switch on the card id read at card +6) and loads it
in LoadModels / ClassInit through TBinModel_LoadByName; card_models.json lists, per card, the BML files those routines
load (worked out by running each class's own code; see its "source"). Every file is checked against the disc's DOL.

Items: TCFigureHumor_SetEquipVisualForCard 801FFD2C finds the card in one of three {card id, code} tables and equips
an item on the story character (TCFigureHumor_SetWeaponAndPose 801FFF10 -> EquipItemAndClearAlt 801F4A6C: item bytes
{slot, code & 0xFF, (code >> 16) & 0xFF}):
  weapons 0x8041688C (217 rows, slot 0, code = (variant << 16) | class),
  shields 0x80416F54 (17 rows, card kind 0x15, code (x << 16) | 2 on slot 1 -> {1, 2, x}),
  mags    0x80416FDC (30 rows, card kind 0x17, code 0x50000 | x on slot 2 -> {2, x, 5}).
ItemPMT_GetEntry 80069D0C picks the item's ItemPMT entry and ItemPMT_ReadEntryCopy 8006B5C0 loads member
entry +4 + s16[0x803EA540 + 2 * class] of ItemModel.afs and entry +6 + s16[0x803EA548 + 2 * class] of
ItemTexture.afs (archives opened by TItemLoad_AllocTexCaches 8006A88C with 303 / 324 members; a texture number of
0x10000 and above is a card's own texture, not an ItemTexture member).
"""
import json, struct
from functools import lru_cache
from pathlib import Path

from .formats import FormatError

FIGURE_TABLE = 0x80473130   # PAL; every region's addresses in ADDRESSES
# Texture banks a figure class loads by name rather than through its model's BML (TCFigureRBoss_ClassInit 802E6618:
# LoadPvmFileTls("r_boss_unite.gvm") for the R boss's body).
EXTRA_TEXTURES = {'TCFigureRBoss': 'r_boss_unite.gvm'}
ITEM_TABLES = ((0x8041688C, 0xD9, 'weapon'), (0x80416F54, 0x11, 'shield'), (0x80416FDC, 0x1E, 'mag'))
MODEL_BASE, TEXTURE_BASE = 0x803EA540, 0x803EA548
# The same tables in each Episode III build, by disc-id region letter (as character_catalog.ADDRESSES). The USA and
# Japan rows were found by content in their own DOLs (temp/region_parity_1214/locate.py): the item tables and the two
# s16 bases are byte-identical to PAL, the figure table has the same 187 card ids (its routine pointers differ);
# each found exactly once. creatures() and items() check the figure table's card ids against card_models.json.
ADDRESSES = {
    'P': {'figure': 0x80473130, 'weapon': 0x8041688C, 'shield': 0x80416F54, 'mag': 0x80416FDC,
          'model_base': 0x803EA540, 'texture_base': 0x803EA548},
    'E': {'figure': 0x80470D60, 'weapon': 0x80414D9C, 'shield': 0x80415464, 'mag': 0x804154EC,
          'model_base': 0x803E8CC0, 'texture_base': 0x803E8CC8},
    'J': {'figure': 0x80470050, 'weapon': 0x80413C2C, 'shield': 0x804142F4, 'mag': 0x8041437C,
          'model_base': 0x803E7B28, 'texture_base': 0x803E7B30},
}
ITEM_KIND = {'weapon': 'Weapon', 'shield': 'Shield', 'mag': 'Mag'}


@lru_cache(None)
def data():
    return json.loads(Path(__file__).with_name('card_models.json').read_text(encoding='utf-8'))


def _dol(report):
    from .character_catalog import GameDol, find_root
    from .catalog import resolve
    return GameDol(resolve(report, find_root(report, 'PsoV3.dol')['id']))


def addresses(report):
    """This Episode III build's table addresses (ADDRESSES), else None."""
    return ADDRESSES.get(str((report.get('identity') or {}).get('disc_id', ''))[3:4])


def supported(report):
    return addresses(report) is not None


def _roots(report):
    return {a['name'].rsplit('/', 1)[-1].lower(): a for a in report['assets'][:report['assets_count']] if a['depth'] == 0}


def _children(report, asset_id):
    return [a for a in report['assets'] if a['parent'] == asset_id]


def creatures(report):
    """{card id: {'card', 'class', 'files': [BML asset], 'model': model member id, 'motions': BML asset or None}}."""
    if not supported(report):raise FormatError('Card models are worked out for the Episode III discs only')
    dol = _dol(report);roots = _roots(report);out = {}
    table = {}
    a = addresses(report)['figure']
    while True:   # the disc's own figure table: every listed card must be there with the same row
        create, card, zero = dol.u32(a + 12), dol.u32(a + 16), dol.u32(a + 20)
        if zero != 0 or not 0x80000000 <= create < 0x80400000:break
        table[card] = create;a += 0x18
    for key, entry in data()['creatures'].items():
        card = int(key)
        if card not in table:raise FormatError(f'Card {card} is missing from this disc\'s figure table')
        files = []
        for name in entry['files']:
            asset = roots.get(name.lower())
            if asset is None:raise FormatError(f'{name} (card {card}) is not on this disc')
            if name.encode('ascii') + b'\0' not in dol.data:raise FormatError(f'{name} is not named in this disc\'s game DOL')
            files.append(asset['id'])
        model_files = [f for f in files if not report['assets'][f]['name'].lower().endswith('_motion.bml')] or files
        motions = next((f for f in files if report['assets'][f]['name'].lower().endswith('_motion.bml')), None)
        # The figure's main model is its largest model member (bosses carry effect and part models too: the R boss's
        # eyes file comes first, the M boss's effect circles before its body); the others are listed as parts.
        members = [m for f in model_files for m in _children(report, f) if m['kind'] == 'Ninja model']
        members.sort(key=lambda m: -(m['locator'][-1].get('expected') or m['size']))
        extra = EXTRA_TEXTURES.get(entry['class'])
        out[card] = {'card': card, 'class': entry['class'], 'files': files, 'model_files': model_files,
                     'model': members[0]['id'] if members else None, 'parts': [m['id'] for m in members[1:]],
                     'motions': motions, 'textures': roots[extra.lower()]['id'] if extra and extra.lower() in roots else None}
    return out


def _decoded(report, member_id, kind):
    """The decoded child of a PRS member (ItemModel.afs / ItemTexture.afs) of the wanted kind, else None."""
    return next((c['id'] for c in _children(report, member_id) if c['kind'] == kind), None)


def items(report, pmt=None):
    """{card id: {'card', 'kind', 'item', 'model', 'texture', 'model_index', 'texture_index'}} (asset ids or None)."""
    if not supported(report):raise FormatError('Card models are worked out for the Episode III discs only')
    places = addresses(report)
    from .catalog import resolve
    from .character_catalog import find_root
    dol = _dol(report);roots = _roots(report)
    if pmt is None:
        wrapper = find_root(report, 'ItemPMT.prs')
        decoded = next(a for a in _children(report, wrapper['id']))
        pmt = resolve(report, decoded['id'])
    u32 = lambda o: struct.unpack_from('>I', pmt, o)[0]
    s16 = lambda o: struct.unpack_from('>h', pmt, o)[0]
    table = u32(len(pmt) - 16)   # REL trailer -> the pointer table (file offsets)

    def listed(slot, index, stride):
        base = u32(table + slot);count, ptr = u32(base), u32(base + 4)
        return ptr + min(index, count) * stride

    def weapon(group, index):   # ItemPMT_GetWeapon 80077CD0
        if group < 1:return None
        if group < 0xAA:
            count, ptr = u32(u32(table) + group * 8), u32(u32(table) + group * 8 + 4)
            if index < count:return ptr + index * 0x28
        return u32(u32(table) + 0x554)

    def entry_of(item):         # ItemPMT_GetEntry 80069D0C (the classes the card tables use)
        cls, a, b = item
        if cls == 0:return weapon(0x6E, 0) if a == 0x6E else weapon(a, b)
        if cls == 1:
            if a == 3:return listed(8, b, 0x14)
            if a in (1, 2):
                base = u32(table + 4) + (a - 1) * 8;count, ptr = u32(base), u32(base + 4)
                return ptr + min(b, count) * 0x1C
            return None
        if cls == 2:return listed(0x10, a, 0x18)
        return None
    half = lambda address: struct.unpack('>h', dol.data[dol.a2f(address):dol.a2f(address) + 2])[0]
    models = sorted((a for a in _children(report, roots['itemmodel.afs']['id'])), key=lambda a: a['locator'][-1].get('ordinal', 0))
    textures = sorted((a for a in _children(report, roots['itemtexture.afs']['id'])), key=lambda a: a['locator'][-1].get('ordinal', 0))
    out = {}
    for _, count, kind in ITEM_TABLES:
        base = places[kind]
        for k in range(count):
            card, code = dol.u32(base + 8 * k), dol.u32(base + 8 * k + 4)
            item = {'weapon': (0, code & 0xFF, (code >> 16) & 0xFF), 'shield': (1, 2, code & 0xFF),
                    'mag': (2, code & 0xFF, 5)}[kind]
            entry = entry_of(item)
            row = {'card': card, 'kind': kind, 'item': list(item), 'model': None, 'texture': None,
                   'model_index': None, 'texture_index': None}
            if entry is not None and s16(entry + 4) != -1 and s16(entry + 6) != -1:
                mi = s16(entry + 4) + half(places['model_base'] + 2 * item[0])
                ti = s16(entry + 6) + half(places['texture_base'] + 2 * item[0])
                if ti == 0x6D and item[2]:ti = item[2] + 0x10D51   # ItemPMT_ReadEntryCopy: a card's own texture
                row['model_index'], row['texture_index'] = mi, ti
                if 0 <= mi < len(models):row['model'] = _decoded(report, models[mi]['id'], 'Ninja model')
                if 0 <= ti < len(textures):row['texture'] = _decoded(report, textures[ti]['id'], 'GVM texture bank')
            out.setdefault(card, row)   # the first table row wins, as in the game's search order
    return out


def card_names(report, project=None):
    """{card id: (name, type)} from the card definitions (the project's edited names when a project is open)."""
    from . import cards
    from .catalog import resolve
    asset = next((a for a in report['assets'] if a['kind'] == 'Card definitions' and a['depth'] > 0), None)
    if asset is None:return {}
    try:
        raw = project.card_bytes(asset['id']) if project is not None else resolve(report, asset['id'])
    except Exception:
        raw = resolve(report, asset['id'])
    out = {}
    for row in cards.records(raw):
        out[int.from_bytes(row[:4], 'big')] = (cards.name(row), cards.TYPES[row[0x44]] if row[0x44] < len(cards.TYPES) else str(row[0x44]))
    return out


_STOCK = {}   # (id(report), asset count) -> (report, creatures, items): the disc's rows, built once per catalog


def _stock(report):
    """The creature and item rows of the disc (they depend only on the disc: about 2 s to build, so built once)."""
    key = (id(report), len(report['assets']))
    cached = _STOCK.get(key)
    if cached is None or cached[0] is not report:
        from .catalog import resolve
        rows = (creatures(report), items(report))
        for table in rows:   # model format: 'nj' chunk model or 'gj' GX model
            for row in table.values():
                if row.get('model') is not None:
                    head = resolve(report, row['model'])[:4]
                    row['format'] = 'gj' if head == b'GJTL' else 'nj' if head == b'NJTL' else '?'
        _STOCK.clear()
        cached = _STOCK[key] = (report,) + rows
    return cached[1], cached[2]


def catalog(report, project=None):
    """Everything the Creatures, Items and Cards tabs need: {'creatures', 'items', 'names', 'by_model'}. The disc's
    rows are built once per catalog (_stock); each call gets its own copies."""
    import copy
    stock_creatures, stock_items = _stock(report)
    names = card_names(report, project)
    result = {'creatures': copy.deepcopy(stock_creatures), 'items': copy.deepcopy(stock_items), 'names': names}
    by_model = {}
    for tab, rows in (('Creatures', result['creatures']), ('Items', result['items'])):
        for card, row in rows.items():
            if row.get('model') is not None:by_model.setdefault(row['model'], []).append((tab, card))
    result['by_model'] = by_model
    return result


def title(names, card):
    name = names.get(card, ('', ''))[0]
    if isinstance(card, str):   # an Episode I&II model row (ep12_models.card_catalog): its name alone
        return name or card
    return f'{card:03d} · {name}' if name else f'{card:03d}'
