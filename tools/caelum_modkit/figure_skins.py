"""Figure skins: a new creature card's own 3D model (Caelum caelum_card_skin.txt; pso_ep3_caelum_figure_skins.md).

Caelum gives a card listed in caelum_card_skin.txt ("<card id> <BML file> [model index]") the model of that BML in
place of its stock figure's model, after the figure class's InitModel (runtime/figure_skin.h). The class keeps its
motions, which move the nodes by order, so Caelum only takes a model whose node tree (parent list) equals the stock
one; otherwise it keeps the stock model. This module finds those models: models in the never-loaded files
(unused_characters.json, the Episode I/II leftovers) and in other creatures' model files, with the same tree as the
base card's stock model.

The BML loader reads the leading model entries of a BML in order (TBinModel_LoadByName 8001C990 with a descriptor
built from the BML header), so a model index counts the file's leading .nj / .gj entries.

Item cards (Caelum 2026-11-10): an item card's look is the item a story character equips (card_models: the card's
ItemModel.afs / ItemTexture.afs members). A line "<card id> <model file> [<texture file>]" gives the card other
members: files of the pack with the disc members' format (a PRS chunk model, a PRS GVM). Caelum loads them in place
of the stock members when the card's item is equipped (runtime/figure_skin.h item_skin_call). An item skin is either
another item card's model and texture (copied from the disc into the pack) or an imported model (card_replacement.
plan_item, the Items tab's import: the same game limits).
"""
from functools import lru_cache
import struct

from .formats import FormatError

SKIN_FILE = 'caelum_card_skin.txt'
# Figure classes Caelum's skin hook does not cover (runtime/figure_skin.h, port/figure_skin_addrs.inc): story
# characters draw through equip visuals; Canadin's figure has two model parts.
UNSUPPORTED = {'TCFigureHumor': 'story characters are not drawn from one model',
               'TCFigureCanadin': "this creature's figure has two model parts"}


def node_tree(data):
    """Parent list of a .nj / .gj model's node tree (NJCM chunk; node +0x2C child, +0x30 sibling), or None."""
    i = data.find(b'NJCM')
    if i < 0:
        i = data.find(b'GJCM')
    if i < 0:
        return None
    base, parents, stack, seen = i + 8, [], [(0, -1)], set()
    while stack:
        off, parent = stack.pop()
        if off in seen or base + off + 0x34 > len(data) or len(parents) > 400:
            return None
        seen.add(off)
        index = len(parents); parents.append(parent)
        child, sibling = struct.unpack_from('>II', data, base + off + 0x2C)
        if sibling: stack.append((sibling, parent))
        if child: stack.append((child, index))
    return tuple(parents)


def _index(report):
    key = id(report)
    cache = _index.__dict__.setdefault('cache', {})
    if key not in cache or cache[key][0] is not report:
        children = {}
        for a in report['assets']:
            if a['parent'] is not None:
                children.setdefault(a['parent'], []).append(a)
        tops = {a['name']: a for a in report['assets'] if a['depth'] == 0}
        cache.clear(); cache[key] = (report, children, tops, {})
    return cache[key][1:]


def file_models(report, name):
    """[(member asset, node tree)] of a BML's leading model entries, in the order the loader reads them."""
    children, tops, trees = _index(report)
    if name in trees:
        return trees[name]
    out = []
    top = tops.get(name)
    if top is not None and name.lower().endswith('.bml'):
        from .catalog import resolve
        kids = sorted(children.get(top['id'], []), key=lambda a: a['locator'][-1].get('offset', 0))
        for k in kids:
            if k['kind'] == 'GVM texture bank':
                continue
            if not k['name'].lower().endswith(('.nj', '.gj')):
                break
            try:
                tree = node_tree(bytes(resolve(report, k['id'])))
            except Exception:
                tree = None
            out.append((k, tree))
    trees[name] = out
    return out


def stock_model(report, card):
    """(class, BML file name, model index, node tree) of a creature card's stock figure model, or raise FormatError."""
    from . import card_models
    catalog = card_models.catalog(report)
    row = (catalog.get('creatures') or {}).get(card)
    if row is None:
        raise FormatError(f'Card {card} has no creature figure: only creature cards have a figure model')
    if row.get('class') in UNSUPPORTED:
        raise FormatError(f"Caelum cannot give card {card} another model: {UNSUPPORTED[row['class']]}")
    member = report['assets'][row['model']]
    top = report['assets'][member['parent']] if member['parent'] is not None else None
    if top is None or top['depth'] != 0:
        raise FormatError(f'The figure model of card {card} is not a member of a BML')
    models = file_models(report, top['name'])
    index = next((i for i, (m, _) in enumerate(models) if m['id'] == member['id']), None)
    if index is None or models[index][1] is None:
        raise FormatError(f"The figure model of card {card} could not be read")
    return row['class'], top['name'], index, models[index][1]


def item_row(report, card):
    """card_models' row of an item card (equip tables), else None."""
    from . import card_models
    return (card_models.catalog(report).get('items') or {}).get(card)


def is_item(report, card):
    return item_row(report, card) is not None


def item_options(report, card):
    """Other item cards' model + texture pairs for an item card: [{'label', 'skin': {'item': source card}}], the same
    weapon class first (the story characters hold those the same way), then the rest of the same kind. Items whose
    texture is the card's own (no ItemTexture.afs member) are left out: a model needs its texture file."""
    from . import card_models
    base = item_row(report, card)
    if base is None:raise FormatError(f'Card {card} has no item model')
    catalog = card_models.catalog(report);names = catalog.get('names') or {};assets = report['assets']
    rows = [(c, r) for c, r in sorted(catalog['items'].items()) if r['kind'] == base['kind'] and r.get('model') is not None
            and r.get('texture') is not None and (r['model_index'], r['texture_index']) != (base['model_index'], base['texture_index'])]
    rows.sort(key=lambda cr: (cr[1]['item'][:2] != base['item'][:2], cr[0]))
    out, seen = [], set()
    for c, r in rows:
        pair = (r['model_index'], r['texture_index'])
        if pair in seen:continue
        seen.add(pair)
        same = ' - same weapon class' if r['item'][:2] == base['item'][:2] else ''
        label = f"#{c:03d} {names.get(c, (f'card {c}',))[0]} · {assets[r['model']]['name']}{same}"
        out.append({'label': label, 'skin': {'item': c}})
    return out


def options(report, card):
    """Models that fit card's figure: [{'bml', 'model', 'member', 'unused', 'label'}], never-loaded files first,
    then other creature figures' model files. The stock model itself is not listed. An item card gets item_options."""
    if is_item(report, card):
        return item_options(report, card)
    from . import asset_info, card_models
    cls, stock_file, stock_index, tree = stock_model(report, card)
    unused = asset_info.unused_characters()
    catalog = card_models.catalog(report)
    names = catalog.get('names') or {}
    creature_files = {}
    for other, row in (catalog.get('creatures') or {}).items():
        member = report['assets'][row['model']]
        if member['parent'] is not None:
            creature_files.setdefault(report['assets'][member['parent']]['name'], []).append(other)
    candidates = sorted(n for n in unused if n.lower().endswith('.bml')) + sorted(creature_files)
    out, seen = [], set()
    for name in candidates:
        if name in seen:
            continue
        seen.add(name)
        for i, (member, other) in enumerate(file_models(report, name)):
            if other != tree or (name == stock_file and i == stock_index):
                continue
            if name in unused:
                label = f'{name} · {member["name"]} (never used by the game)'
            else:
                users = ', '.join(names.get(c, (f'#{c}',))[0] for c in creature_files.get(name, [])[:3])
                label = f'{name} · {member["name"]} ({users})'
            out.append({'bml': name, 'model': i, 'member': member['id'], 'unused': name in unused, 'label': label})
    return out


def export_base(report, project, card):
    """A skinned GLB of the base creature on its skeleton (Creatures tab export), the start for a new model; for an
    item card the item model (Items tab export)."""
    from . import card_models, card_replacement
    if is_item(report, card):
        result = card_replacement.export_item(report, project, item_row(report, card), motions=False)
        return result[0] if isinstance(result, tuple) else result   # (glb, info), as the creature export
    stock_model(report, card)   # refuses unsupported figures first
    row = card_models.catalog(report)['creatures'][card]
    glb, _ = card_replacement.export_creature(report, project, row, motions=False)
    return glb


def import_model(project, card, glb, title=''):
    """A new model that exists only in the modpack, for a card whose figure is `card`'s: the GLB (rigged to the
    exported skeleton) goes through the Creatures tab import (card_replacement.plan_creature: model member + loose
    GVM). The result is the stock model BML rebuilt with that member (bml_archive) and its entry renamed to a name of
    its own, so the game's loader (Bml_RegisterModel, then BinModel_LoadTextureSub by member name with ".gvm") loads the
    pack's texture file and not the stock one. Returns the skin {'bml', 'model', 'files': {name: object}, 'title'}."""
    import hashlib
    from . import bml_archive, card_models, card_replacement
    from .scene_import import Reader
    report = project.report
    if is_item(report, card):   # an item: the Items tab's import, packed as disc-format members
        from prs_encode import compress
        prepared = card_replacement.plan_item(report, item_row(report, card), glb, Reader(report, project), title)
        tag = hashlib.sha256(prepared['file'] + prepared['gvm']).hexdigest()[:8]
        model, tex = f'cskin_{tag}_m.bin', f'cskin_{tag}_t.bin'
        files = {model: project.store(compress(prepared['file'])), tex: project.store(compress(prepared['gvm']))}
        return {'item': 'import', 'model': model, 'tex': tex, 'files': files, 'title': title or 'imported model'}
    _, _, _, tree = stock_model(report, card)
    row = card_models.catalog(report)['creatures'][card]
    member = report['assets'][row['model']]
    step = member['locator'][-1]
    if step.get('op') != 'bml':
        raise FormatError(f'The figure model of card {card} is not a BML member')
    reader = Reader(report, project)
    prepared = card_replacement.plan_creature(report, row, glb, reader, title)
    if node_tree(prepared['file']) != tree:
        raise FormatError("The imported model's skeleton differs from the base creature's: rig it to the skeleton of "
                          "the exported base creature without adding, removing or reordering bones")
    raw = card_replacement._current(reader, member['parent'])
    change = {(step['ordinal'], 'model'): prepared['file']}
    # Header +9 = 0 and a 0x800-step stream: the loader Caelum uses for skins (TBinModel_LoadByName, synchronous)
    # then loads each model's textures by name (BinModel_LoadTextureSub: the member name with ".gvm"). The stock
    # creature BMLs have +9 = 1 with no texture parts; their class loader (asynchronous, whole sectors) fetches the
    # loose GVM by name either way, but the synchronous path with +9 set finds no texture (game test 2026-11-09:
    # the imported Hildebear drew with garbage textures).
    out = bytearray(bml_archive.rebuild(raw, change, step=0x800))
    out[9] = 0
    if skin_member(bytes(out), step['ordinal']) != prepared['file']:
        raise FormatError('The rebuilt figure model file does not read back')
    tag = hashlib.sha256(prepared['file'] + prepared['gvm']).hexdigest()[:8]
    stem = f'cskin_{tag}'
    at = 0x40 + 0x40 * step['ordinal']
    out[at:at + 0x20] = (stem + '.nj').encode('ascii').ljust(0x20, b'\0')
    bml_name = f'caelum_skin_{tag}.bml'
    files = {bml_name: project.store(bytes(out)), stem + '.gvm': project.store(prepared['gvm'])}
    return {'bml': bml_name, 'model': step['ordinal'], 'files': files, 'title': title or 'imported model'}


def skin_member(data, index):
    """Decoded model member `index` of an imported skin BML (header +9 = 0, members on 0x800 steps, as the game's
    synchronous loader reads it). bml_archive only takes files with +9 set, so its layout is read on a copy that
    says so: the layout depends only on the entry sizes and the step."""
    from . import bml_archive
    from .formats import prs_decode
    if len(data) < 0x80 or data[9] != 0:
        raise FormatError('Not an imported figure model file')
    probe = bytearray(data);probe[9] = 1
    for i, part, offset, stored in bml_archive.layout(bytes(probe), step=0x800)[0]:
        if (i, part) == (index, 'model'):
            return prs_decode(data[offset:offset + stored])[0]
    raise FormatError('No such model in the imported figure model file')


def item_files(skin):
    """(model file, texture file) names of an item skin."""
    if skin.get('item') == 'import':return skin['model'], skin['tex']
    return f"cskin_item{skin['item']}_m.bin", f"cskin_item{skin['item']}_t.bin"


def item_members(report, source):
    """(raw ItemModel.afs member, raw ItemTexture.afs member) of an item card: PRS, as on the disc."""
    from .catalog import resolve
    row = item_row(report, source)
    if row is None or row.get('model') is None or row.get('texture') is None:raise FormatError(f'Card {source} has no item model and texture')
    assets = report['assets']
    return tuple(bytes(resolve(report, assets[row[k]]['parent'])) for k in ('model', 'texture'))


def pack_files(project, skin):
    """{folded name: (name, bytes)} of a skin's pack-only files (import_model; an item skin's members), empty for a
    disc model of a creature."""
    out = {}
    if skin and 'item' in skin and skin['item'] != 'import':
        names = item_files(skin)
        for name, data in zip(names, item_members(project.report, skin['item'])):out[name.lower()] = (name, data)
        return out
    for name, digest in (skin or {}).get('files', {}).items():
        out[name.lower()] = (name, project.object(digest))
    return out


def check(report, card, skin, project=None):
    """Validate a skin {'bml', 'model'[, 'files']} for a card whose figure is base's (raises FormatError)."""
    if not skin:
        return None
    if 'item' in skin:   # an item card's model and texture members
        from . import card_replacement
        from .formats import prs_decode
        if not is_item(report, card):raise FormatError(f'Card {card} is not an item card')
        if skin['item'] == 'import':
            if project is None or set(skin.get('files', {})) != {skin.get('model'), skin.get('tex')}:
                raise FormatError('An imported item model needs its project files')
            try:
                model, gvm = (prs_decode(project.object(skin['files'][skin[k]]))[0] for k in ('model', 'tex'))
                card_replacement.item_limits(model, gvm)
            except FormatError:
                raise
            except Exception as error:
                raise FormatError(f'The imported item model cannot be read: {error}') from None
            return {'item': 'import', 'model': skin['model'], 'tex': skin['tex'], 'files': dict(skin['files']),
                    'title': skin.get('title', '')}
        if type(skin['item']) is not int:raise FormatError('An item skin names an item card')
        item_members(report, skin['item'])   # it has both members
        return {'item': skin['item']}
    bml, model = skin.get('bml'), skin.get('model', 0)
    if not isinstance(bml, str) or not bml.lower().endswith('.bml') or type(model) is not int or not 0 <= model <= 31:
        raise FormatError('A figure skin needs a BML file name and a model number 0-31')
    _, _, _, tree = stock_model(report, card)
    if skin.get('files'):   # an imported model: its BML is a project object, not a disc file
        if project is None or bml not in skin['files']:
            raise FormatError('An imported figure model needs its project files')
        try:
            data = skin_member(project.object(skin['files'][bml]), model)
        except Exception as error:
            raise FormatError(f'The imported figure model cannot be read: {error}') from None
        if node_tree(data) != tree:
            raise FormatError(f'The imported model does not have the same node tree as the figure of card {card}')
        return {'bml': bml, 'model': model, 'files': dict(skin['files']), 'title': skin.get('title', '')}
    models = file_models(report, bml)
    if model >= len(models) or models[model][1] != tree:
        raise FormatError(f'{bml} model {model} does not have the same node tree as the figure of card {card}')
    return {'bml': bml, 'model': model}


def skin_text(rules):
    """caelum_card_skin.txt bytes for [(card id, bml, model)] or [(card id, skin)] (creature or item skins)."""
    lines = ['# card -> BML file and model index Caelum draws in place of its figure model (same node tree);',
             '# item card -> item model file and texture file (ItemModel.afs / ItemTexture.afs member format)']
    for rule in rules:
        if len(rule) == 2 and isinstance(rule[1], dict):
            card, skin = rule
            if 'item' in skin:
                lines.append(f'{card} ' + ' '.join(item_files(skin)));continue
            rule = (card, skin['bml'], skin.get('model', 0))
        lines.append('{} {} {}'.format(*rule))
    return ('\n'.join(lines) + '\n').encode('ascii')
