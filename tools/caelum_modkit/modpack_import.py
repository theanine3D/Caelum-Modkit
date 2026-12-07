"""Import finished Caelum packs without extracting ZIP paths onto the filesystem.

Finished files are retained in a content-addressed project manifest. Native project
edits made afterwards win over those files. Cards are reconstructed separately so
their numbers, text, art and per-card rules can move together. Game formats are
read/written by the existing native-format modules, not inferred from ZIP names.
"""
import copy
import io
import json
import re
import struct
import zipfile
from pathlib import Path, PurePosixPath

from .formats import FormatError, ascii_fold, prs_decode

SPEC = 'caelum_imported_pack.json'
KIND = 'Imported modpack content'
CATEGORIES = ('Scenes', 'Props', 'Characters', 'NPCs', 'Textures', 'Audio', 'Quests',
              'Battles', 'Cards', 'Creatures', 'Items', 'Parameters', 'Text', 'Files')
RULES = ('caelum_card_alias.txt', 'caelum_card_skin.txt', 'caelum_card_sound.txt')
STORY_RULES = 'caelum_story_chars.txt'   # story_chars.RULES: merged row by row (_story), never kept as a finished file


def key(name):
    low = ascii_fold(name)
    base = low.rsplit('/', 1)[-1]
    return 'texturepack/' + base if low.startswith('texturepack/') else base


def asset(project):
    return next((a for a in project.report['assets'][project.disc_count:] if a['name'] == SPEC), None)


def load(project):
    a = asset(project)
    if a is None or not project.new_file_present(a['id']):
        return {'schema': 1, 'entries': {}}
    value = json.loads(project.object(project.edits[str(a['id'])]))
    if value.get('schema') != 1 or not isinstance(value.get('entries'), dict):
        raise FormatError('The imported files list in this project is damaged.')
    return value


def imported_base(project, asset_id):
    """Imported native stock-card/text data, before later edits and new cards."""
    digest = load(project).get('bases', {}).get(str(asset_id))
    return project.object(digest) if digest else None


def restore_base(project, asset_id):
    manifest = copy.deepcopy(load(project))
    if str(asset_id) not in manifest.get('bases', {}):return False
    del manifest['bases'][str(asset_id)]
    root = project.report['assets'][project.root_id(project.report['assets'][asset_id])]
    manifest['entries'].pop(key(root['name']), None)
    changes = dict(project.edits);changes.pop(str(asset_id), None)
    _put(project, changes, SPEC, KIND, _json(manifest));project.change(changes)
    return True


def pack_outputs(project):
    return {k: (v['name'], entry_bytes(project, v)) for k, v in load(project)['entries'].items()}


def entry_bytes(project, entry):
    return (b''.join(project.object(d) for d in entry['chunks']) if entry.get('chunks')
            else project.object(entry['object']))


def store_entry(project, name, blob, **extra):
    value = {'name': name, **extra}
    if len(blob) > 64 << 20:
        value['chunks'] = [project.store(blob[start:start + (64 << 20)]) for start in range(0, len(blob), 64 << 20)]
    else:value['object'] = project.store(blob)
    return value


def combine_rules(before, after, *, sounds=False):
    """Last rule wins per card (per card/sound for sounds); preserve other cards."""
    rows = {}
    for blob in (before, after):
        for line in blob.decode('ascii').splitlines():
            words = line.split('#', 1)[0].split()
            if words:
                identity = (str(int(words[0], 0)), str(int(words[1], 0))) if sounds else (str(int(words[0], 0)),)
                rows[identity] = ' '.join(words)
    return ('\n'.join(rows.values()) + '\n').encode('ascii')


def _read(path, project):
    from . import modpack_metadata
    # path: a ZIP file, or the bytes of one (plus_mod builds its pack in memory)
    if (len(path) if isinstance(path, (bytes, bytearray)) else Path(path).stat().st_size) > 1 << 30:
        raise FormatError('This ZIP is too large. Choose a modpack smaller than 1 GB.')
    try:
        with zipfile.ZipFile(io.BytesIO(path) if isinstance(path, (bytes, bytearray)) else path) as z:
            infos = [i for i in z.infolist() if not i.is_dir()]
            if len(infos) > 65535 or sum(i.file_size for i in infos) > 1 << 30:
                raise FormatError('The unpacked modpack is too large to import (1 GB limit).')
            names = {ascii_fold(i.filename) for i in infos}
            if any(n.rsplit('/', 1)[-1] in ('caelum_server_pack.txt', 'caelum_server_pack.idx') for n in names) or any(i.flag_bits & 0x2041 for i in infos):
                raise FormatError('Encrypted server modpacks cannot be imported. Select a regular, unencrypted modpack ZIP instead.')
            if 'mod.txt' not in names:
                raise FormatError('This is not a Caelum modpack: mod.txt is missing from the ZIP.')
            result = {};editing_objects = {}
            for info in infos:
                name = info.filename
                parts = name.split('/')
                if (getattr(info, 'orig_filename', name) != name or len(name) > 240 or '\\' in name or any(p in ('', '.', '..') for p in parts)
                        or any(ord(c) < 32 or c in ':\x7f' for c in name) or name.startswith('/')
                        or (info.external_attr >> 16) & 0o170000 == 0o120000):
                    raise FormatError(f'The ZIP contains an unsafe file name: {name!r}.')
                limit = modpack_metadata.MAX_SIZE if key(name) == modpack_metadata.NAME else 256 << 20
                if info.compress_type not in (zipfile.ZIP_STORED, zipfile.ZIP_DEFLATED) or info.file_size > limit:
                    raise FormatError(f'{name}: this file uses an unsupported ZIP format or exceeds the 256 MB game file limit.')
                k = key(name)
                if name.lower().startswith('caelum_modkit/'):
                    if (not re.fullmatch(re.escape(modpack_metadata.OBJECTS) + '[0-9a-f]{64}', name)
                            or info.file_size > 256 << 20 or k in editing_objects):
                        raise FormatError('The modpack contains an invalid saved editing file. Rebuild it and try again.')
                    editing_objects[k] = z.read(info);continue
                if k in result:
                    raise FormatError(f'The ZIP contains more than one file named {PurePosixPath(name).name}. Rebuild it without duplicate file names.')
                result[k] = (k if k.startswith('texturepack/') else PurePosixPath(name).name, z.read(info))
            metadata = {}
            if len(result['mod.txt'][1]) > 16384:
                raise FormatError('The modpack information file is too large.')
            for line in result.pop('mod.txt')[1].decode('utf-8-sig').splitlines():
                line = line.strip()
                if not line or line.startswith(('#', ';')):continue
                separator = '=' if '=' in line else ':'
                if separator not in line:raise FormatError('The modpack information file contains an invalid line.')
                k, v = line.split(separator, 1);k = ascii_fold(k.strip());v = v.strip()
                if len(v.encode('utf-8')) > 512:raise FormatError('A line in the modpack information file is too long.')
                if k in metadata:raise FormatError('The modpack information file contains a repeated setting.')
                metadata[k] = v
            if not all(metadata.get(k) for k in ('name', 'author', 'version')):
                raise FormatError('The modpack is missing its name, author or version.')
            region = ascii_fold(metadata.get('region') or 'any')
            if region not in ('any', project.report['identity']['region']):
                raise FormatError(f"This modpack is for {region}. Open a project made from that disc region first.")
            blob = result.pop(modpack_metadata.NAME, None)
            if editing_objects and not blob:raise FormatError('The modpack’s editing information file is missing. Rebuild it and try again.')
            native = modpack_metadata.decode(blob[1], project, result, editing_objects, finished_on_mismatch=region == 'any') if blob else None
            return result, native
    except (zipfile.BadZipFile, RuntimeError, UnicodeError, NotImplementedError) as error:
        raise FormatError(f'The modpack ZIP could not be read: {error}') from error


def _roots(project):
    return {key(a['name']): a for a in project.report['assets'][:project.disc_count] if a['depth'] == 0}


def file_tabs(project):
    """Use the same loader-derived catalogs as the model tabs. Shared files may
    belong to several tabs; their texture/motion companions travel with them."""
    from . import character_catalog, props, card_models
    result = {}
    for a in project.report['assets']:
        path = a['locator'][0]['path'];k = key(path)
        result.setdefault(k, set()).add(a['category'] if a['category'] in CATEGORIES else 'Files')
        if path.lower().startswith('scene/') or k.startswith(('map_cardlobby', 'map_city', 'n_map_', 'mapman')):result[k].add('Scenes')
        if k.startswith(('npc_', 'bm_n_', 'npcplayerchar', 'gameshowchar')):result[k].add('NPCs')
        if k.startswith(('bm_cardplayer', 'bm_ply_', 'ply')):result[k].update(('Characters', 'NPCs'))
        if k.startswith('bm_ene_'):result[k].add('Creatures')
        if k in ('itemmodel.afs', 'itemtexture.afs'):result[k].add('Items')
        if k.startswith('textcard') or k in ('psocarddatatbl_base.prs', 'caelum_cards.bin'):result[k].add('Cards')
        if k == 'cardtex_full.afs':result[k].add('Cards')
    def filenames(value):
        if isinstance(value, dict):
            for v in value.values():yield from filenames(v)
        elif isinstance(value, (list, tuple)):
            for v in value:yield from filenames(v)
        elif isinstance(value, str) and re.search(r'\.(bml|gvm|afs|rel|nj|gj|njm)$', value, re.I):yield key(value)
    for name in filenames(character_catalog.FIELD_NPCS):result.setdefault(name, set()).add('NPCs')
    for path, tab, part in (('props.json', 'Props', None), ('card_models.json', 'Creatures', 'creatures'), ('card_models.json', 'Items', 'items')):
        doc = json.loads(Path(__file__).with_name(path).read_text(encoding='utf-8'))
        for name in filenames(doc if part is None else doc.get(part, {})):result.setdefault(name, set()).add(tab)
    for name in props.PLAYER_PROPS:result.setdefault(key(name), set()).add('Props')
    for name, tabs in result.items():
        if tabs & {'Props', 'Creatures', 'Items'}:tabs.discard('Characters')
        if 'NPCs' in tabs and not name.startswith(('bm_cardplayer', 'bm_ply_', 'ply')):tabs.discard('Characters')
        if len(tabs) > 1:tabs.discard('Files')
    return result


def category(name, roots):
    k = key(name)
    if k.startswith('textcard') or k in ('psocarddatatbl_base.prs', 'caelum_cards.bin'):return 'Cards'
    if k in roots:return roots[k]['category'] if roots[k]['category'] in CATEGORIES else 'Files'
    if k.startswith('caelum_card') or k.startswith('csnd_') or k in ('caelum_sc_weapons.txt', 'caelum_game_rules.txt'):return 'Cards'
    if k == 'caelum_lobby_lights.bin':return 'Scenes'
    if k.startswith('texturepack/'):return 'Textures'
    if k.endswith(('.adx', '.acx', '.samp', '.sdir', '.pool', '.proj')) or k == 'caelum_music.txt':return 'Audio'
    if k == 'caelum_com_decks.txt':return 'Battles'
    if k.startswith(('map_', 'n_map_', 'mapman', 'caelum_lobb', 'caelum_cit', 'caelum_scene')):return 'Scenes'
    if k.startswith(('hero_', 'dark_', 'map_city_scenario')):return 'Quests'
    if k.startswith('npc_'):return 'NPCs'
    return 'Files'


def _put(project, changes, name, kind, blob):
    """Internal manifests use the same edit/history machinery as ordinary assets."""
    existing = next((a for a in project.report['assets'][project.disc_count:] if a['name'] == name), None)
    if existing is None:
        ident = len(project.report['assets'])
        project.state.setdefault('new_files', {})[str(ident)] = {'name': name, 'kind': kind}
        project.state['stock'][str(ident)] = project.store(b'')
        project.attach_new_files()
    else:ident = existing['id']
    changes[str(ident)] = project.store(blob)


def _json(value):
    return json.dumps(value, ensure_ascii=False, sort_keys=True).encode('utf-8')


def _rules(blob):
    rows = []
    try:
        for line in blob.decode('ascii').splitlines():
            words = line.split('#', 1)[0].split()
            if words:
                if len(words) not in (2, 3):raise ValueError()
                card = int(words[0], 0)
                if not 1 <= card <= 751:raise ValueError()
                rows.append((card, words[1:]))
    except (UnicodeError, ValueError):
        raise FormatError('A card model, sound or base-card list in the modpack is damaged.') from None
    return rows


def _story(project, files, changes, mapping, incoming, overwrite, merge, progress):
    """The pack's caelum_story_chars.txt as project rows (story_chars): the custom model of a stock Story Character
    and of a new Story Character card (under the number the card got here). The list and the model files it names
    leave `files`: the project writes them again when it builds. A model that is a disc file is kept as a disc model when
    this disc has the file (story_chars.disc_models); one that is not the first model of its file is left out. A stock character that already has a custom model keeps it
    unless overwriting."""
    from . import story_chars
    if STORY_RULES not in files:return
    rules = story_chars.parse_rules(files.pop(STORY_RULES)[1])
    rows = dict(story_chars.load(project));before = dict(rows)
    for card, rule in sorted(rules.items()):
        k = key(rule['model']) if rule['model'] else None
        if k is None:continue
        stock = card in story_chars.VARIANT_OF_CARD
        dest = card if stock else mapping.get(card) if card in incoming else None
        if dest is None or rule['index'] or (stock and card in before and not (overwrite and not merge)):continue
        if k not in files:   # a disc file: kept as a disc model when this disc has it (story_chars.disc_models)
            disc = next((a for a in project.report['assets'][:project.disc_count]
                         if a['depth'] == 0 and a['name'] == rule['model']), None)
            if disc is None:continue
            try:triangles, textures = story_chars.model_counts(story_chars._disc_bml(project.report, rule['model']))
            except (FormatError, ValueError, KeyError, IndexError):continue
            rows[dest] = {'name': f'card {dest}', 'record': None, 'bml': rule['model'], 'disc': True, 'files': {},
                          'triangles': triangles, 'textures': textures}
            continue
        data = files[k][1]
        progress(f'Importing the model of Story Character card {card}…')
        triangles, textures = story_chars.model_counts(data)
        rows[dest] = {'name': f'card {dest}', 'record': None, 'bml': rule['model'], 'files': {rule['model']: project.store(data)},
                      'triangles': triangles, 'textures': textures}
    for rule in rules.values():
        if rule['model']:files.pop(key(rule['model']), None)
        if rule['appearance']:files.pop(key(rule['appearance']), None)
    if rows != before:
        _put(project, changes, story_chars.SPEC, story_chars.KIND,
             _json({'schema': 1, 'characters': {str(c): rows[c] for c in sorted(rows)}}))
        spec = next(a for a in project.report['assets'][project.disc_count:] if a['name'] == story_chars.SPEC)
        project.state['new_files'][str(spec['id'])].setdefault('category', 'NPCs')


def _expand_card_merge(project, files, table_name, native_stock, tail):
    """A pack's caelum_cards.bin (card_merge.py: its new cards, stock card fields and card text as additions) as the
    whole card table and TextCard files it means on THIS disc, so the import below reads it like an older pack's
    files. A pack that also has the whole table keeps its own table."""
    from . import card_merge, card_text, new_cards
    from .expansion import card_records
    from prs_encode import compress
    if card_merge.NAME not in files:return
    news, patches, texts = card_merge.parse(files.pop(card_merge.NAME)[1])
    if table_name not in files and (news or patches):
        stock_rows, _ = card_records(native_stock)
        merged = card_merge.apply(new_cards.records_by_id(native_stock), news, patches)
        order = [struct.unpack_from('>I', r)[0] for r in stock_rows]
        order += [i for i in merged if i not in set(order)]
        root = project.report['assets'][project.root_id(new_cards.table_asset(project.report))]
        files[table_name] = (PurePosixPath(root['name']).name, compress(b''.join(merged[i] for i in order) + tail))
    for a in new_cards.text_assets(project.report):
        lang = card_text.language(a);k = key(a['name'])
        mine = [(card, record) for card, letter, record in texts if letter == lang]
        if not mine or k in files:continue
        data = bytearray(project.text_baseline(a['id']))
        for card, record in mine:
            if 1 <= card < card_text.COUNT:data[(card - 1) * card_text.STRIDE:card * card_text.STRIDE] = record
        files[k] = (PurePosixPath(a['name']).name, bytes(data))


def _cards(project, files, manifest, changes, overwrite, merge, progress, native_art=False):
    from . import new_cards, cards, card_text, card_art, story_chars
    from .expansion import card_records, STRIDE
    from prs_encode import compress
    table_asset = new_cards.table_asset(project.report)
    table_name = key(project.report['assets'][project.root_id(table_asset)]['name'])
    current_new = copy.deepcopy(new_cards.load(project))
    native_stock = project.card_baseline(table_asset['id'])
    stock_rows, tail = card_records(native_stock)
    stock = new_cards.records_by_id(native_stock)
    current = new_cards.stock_table(project)
    current_rows = new_cards.records_by_id(current)
    existing = {c['id']: c for c in current_new}
    _expand_card_merge(project, files, table_name, native_stock, tail)
    source = new_cards.records_by_id(prs_decode(files[table_name][1])[0]) if table_name in files else {}
    if any(not 1 <= ident <= 751 for ident in source):
        raise FormatError('The modpack has a card number outside the supported range (1–751).')
    if source and not stock.keys() <= source.keys():
        raise FormatError('The modpack card table is missing original cards. Import a pack made for this disc.')
    incoming = sorted(source.keys() - stock.keys())
    # Reserve unchanged incoming numbers before assigning colliding ones.
    free = set(new_cards.free_ids(project))
    mapping = {i: i for i in incoming if i in free or (not merge and overwrite)}
    if merge:
        remaining = sorted(free - set(mapping.values()))
        collisions = [i for i in incoming if i not in mapping]
        if len(remaining) < len(collisions):
            raise FormatError(f'Not enough unused card slots: this pack adds {len(incoming)} cards, but only {len(free)} slots are free. Delete some custom cards first, then try again. Nothing was imported.')
        mapping.update(zip(collisions, remaining))
    rules = {name: _rules(files[name][1]) if name in files else [] for name in RULES}
    aliases = {ident: int(words[0], 0) for ident, words in rules[RULES[0]]}
    story = story_chars.parse_rules(files[STORY_RULES][1]) if STORY_RULES in files else {}
    texts = {}
    for a in new_cards.text_assets(project.report):
        k = key(a['name'])
        if k in files:texts[card_text.language(a)] = card_text.records(files[k][1])
    # Copy whole native records, including abilities the stock field editor cannot create.
    owned_resources = {key(word) for rows in rules.values() for ident, words in rows if ident in incoming for word in words if key(word) in files}
    for ident in incoming:
        if ident not in mapping:continue
        dest = mapping[ident];raw = source[ident]
        is_story = raw[0x44] in new_cards.STORY_TYPES
        if raw[0x44] not in new_cards.HAND_TYPES and not is_story:
            raise FormatError('Only item, creature, action, assist and Story Character cards can be added by a modpack.')
        base = story.get(ident, {}).get('base') if is_story else aliases.get(ident)
        seen = set()
        while base in aliases and base not in stock and base not in seen:
            seen.add(base);base = aliases[base]
        if is_story and base not in story_chars.VARIANT_OF_CARD:base = None
        if base not in stock or stock[base][0x44] != raw[0x44]:
            base = next(i for i, r in sorted(stock.items()) if r[0x44] == raw[0x44] and (not is_story or i in story_chars.VARIANT_OF_CARD))
        names = cards.names(raw)
        card = {'id': dest, 'base': base, **names, 'native_record': raw.hex(),
                'alias': ident in aliases, 'text': {}, 'imported_text': True, 'pack_rules': {}, 'pack_files': {}}
        if is_story:   # (a card without a line in the pack's list had no row in the deck editor: it gets one here, locked)
            card['story'] = {'unlock': bool(story.get(ident, {}).get('unlock', False))};card['alias'] = False
            look = story.get(ident, {}).get('appearance')
            if look and key(look) in files:   # its own appearance record: kept when it is a record of this disc
                found_look = story_chars.find_appearance(project.report, files[key(look)][1], story[ident].get('variant'))
                if found_look is not None:card['story']['appearance'] = found_look
        for lang, rows in texts.items():
            card['text'][lang] = [card_text.display(p, lang) for p in rows[ident - 1][2]]
        # Per-card resource names are content-addressed too: unrelated packs often reuse a filename.
        for rule_name in RULES[1:]:
            own = []
            for owner, words in rules[rule_name]:
                if owner != ident:continue
                replaced = []
                for word in words:
                    k = key(word)
                    if k in files:
                        owned_resources.add(k)
                        data = files[k][1]
                        # The synchronous BML loader gets loose textures from
                        # each member's header name (figure_skins.py). Rename
                        # those headers and their GVMs together, not only the BML.
                        if k.endswith('.bml') and len(data) >= 64 and data[9] == 0:
                            count = int.from_bytes(data[4:8], 'big')
                            if not 0 < count <= 2000 or 64 + 64 * count > len(data):
                                raise FormatError('A custom card model has a damaged file list.')
                            data = bytearray(data)
                            for n in range(count):
                                at = 64 + 64 * n
                                member_name = bytes(data[at:at + 32]).split(b'\0')[0].decode('ascii')
                                texture = key(str(PurePosixPath(member_name).with_suffix('.gvm')))
                                if texture not in files:continue
                                tex_digest = project.store(files[texture][1]);stem = 'imp_' + tex_digest[:24]
                                tex_name = stem + '.gvm';card['pack_files'][tex_name] = tex_digest
                                owned_resources.add(texture)
                                new_name = stem + PurePosixPath(member_name).suffix
                                if len(new_name.encode('ascii')) >= 32:raise FormatError('A custom card model has a file name that is too long.')
                                data[at:at + 32] = new_name.encode('ascii').ljust(32, b'\0')
                            data = bytes(data)
                        digest = project.store(data)
                        name = 'imp_' + digest[:24] + PurePosixPath(word).suffix.lower()
                        card['pack_files'][name] = digest;replaced.append(name)
                    else:replaced.append(word)
                own.append(' '.join([str(dest)] + replaced))
            if own:card['pack_rules'][rule_name] = own
        existing[dest] = card
    # Only retain an original resource name if some stock-card rule also uses it.
    shared = {key(word) for rows in rules.values() for ident, words in rows if ident not in incoming for word in words}
    for k in owned_resources - shared:files.pop(k, None)
    # With merge enabled existing stock-card changes always win, even if Allow overwrites is checked.
    merged = []
    for old in stock_rows:
        ident = int.from_bytes(old[:4], 'big');before = current_rows[ident]
        incoming_row = source.get(ident, old)
        merged.append(incoming_row if incoming_row != old and ((overwrite and not merge) or before == old) else before)
    merged_table = b''.join(merged) + tail
    bases = manifest.setdefault('bases', {})
    if source:
        digest = project.store(merged_table);bases[str(table_asset['id'])] = digest
        changes.pop(str(table_asset['id']), None)
        root = project.report['assets'][project.root_id(table_asset)]
        packed = compress(merged_table)
        files[table_name] = (PurePosixPath(root['name']).name, packed)
    # Imported custom text becomes part of the custom-card record; keep its underlying slot empty.
    for a in new_cards.text_assets(project.report):
        lang = card_text.language(a);k = key(a['name'])
        if k not in files:continue
        baseline = project.text_baseline(a['id']);current_text = project.text_bytes(a['id'])
        data = bytearray(current_text);imported = files[k][1]
        for ident in stock:
            start = (ident - 1) * card_text.STRIDE;end = start + card_text.STRIDE
            if imported[start:end] != baseline[start:end] and ((overwrite and not merge) or current_text[start:end] == baseline[start:end]):
                data[start:end] = imported[start:end]
        card_text.records(bytes(data))
        bases[str(a['id'])] = project.store(bytes(data));changes.pop(str(a['id']), None)
        files[k] = (files[k][0], bytes(data))
    # Decode imported member files into editable artwork; regenerate for the destination member number.
    art = card_art.manifest(project)
    original_members = {k for k in files if k.startswith('caelum_cardtex_')}
    for old_id in incoming:
        dest = mapping.get(old_id)
        progress(f'Importing artwork for card {old_id}…')
        for version in card_art.VERSIONS:
            for old_member, new_member in zip(card_art.members(old_id, version), card_art.members(dest or old_id, version)):
                if dest is not None:art.pop(new_member, None)
                k = card_art.member_name(old_member)
                if k not in files and not any(n.startswith('texturepack/') for n in files):continue
                from .textures import image, replacement_name
                gvm = prs_decode(files.pop(k)[1])[0] if k in files else card_art.read_member(project.report, old_member)
                png_key = 'texturepack/' + replacement_name(gvm, 0)
                if png_key in files:
                    png = files.pop(png_key)[1]
                elif k not in original_members:continue
                else:
                    out = io.BytesIO();image(gvm, 0).save(out, format='PNG');png = out.getvalue()
                if dest is not None:art[new_member] = project.store(png)
    # A new Story Character's strip: the member its line names, kept under the member of the card's number here.
    for old_id in incoming:
        dest = mapping.get(old_id);member = story.get(old_id, {}).get('strip')
        if member is None:continue
        k = card_art.member_name(member)
        if k not in files:continue
        from .textures import image
        gvm = prs_decode(files.pop(k)[1])[0]
        if dest is None:continue
        try:
            out = io.BytesIO();image(gvm, 0).save(out, format='PNG')
            art[story_chars.new_strip_member(project, dest)] = project.store(out.getvalue())
        except FormatError:
            pass   # (a card number without a strip slot: the row shows its base character's strip)
    # Older packs have no authoring map for stock card PNGs. Match their names
    # against the disc with bounded native batches, rather than thousands of
    # codec processes. New packs restore the original art objects directly.
    if not native_art:
        from .textures import image, replacement_name, replacement_names
        for k in list(files):
            match = re.fullmatch(r'caelum_cardtex_(\d+)\.gvm', k)
            if not match:continue
            member = int(match[1])
            if card_art.card_of(member) not in stock:continue
            gvm = prs_decode(files.pop(k)[1])[0];png_key = 'texturepack/' + replacement_name(gvm, 0)
            if png_key in files:png = files.pop(png_key)[1]
            else:
                out = io.BytesIO();image(gvm, 0).save(out, format='PNG');png = out.getvalue()
            if overwrite and not merge or member not in art:art[member] = project.store(png)
        candidates = {k for k in files if k.startswith('texturepack/') and k.endswith('_14.png')}
        if candidates:
            table = card_art._table(project.report)
            members = sorted({m for ident in stock for version in card_art.VERSIONS for m in card_art.members(ident, version)})
            matched = set()
            for start in range(0, len(members), 64):
                progress(f'Matching card artwork ({start + 1} of {len(members)})…')
                batch = members[start:start + 64]
                names = replacement_names(card_art._member(*table, m) for m in batch)
                for member, name in zip(batch, names):
                    k = 'texturepack/' + name
                    if k in candidates:
                        matched.add(k)
                        if overwrite and not merge or member not in art:art[member] = project.store(files[k][1])
            # A shared stock picture may occur in more than one card slot.
            # Consume only files actually matched to card artwork.
            for k in matched:files.pop(k, None)
    if mapping or art != card_art.manifest(project):
        if art:_put_art(project, changes, art)
        else:
            a = card_art.archive(project.report)
            if a:changes.pop(str(a['id']), None)
    # Custom rules are generated from their reconstructed cards. Retain stock rules only.
    for name, rows in rules.items():
        if name not in files:continue
        kept = [' '.join([str(i)] + words) for i, words in rows if i not in incoming]
        files[name] = (name, ('\n'.join(kept) + '\n').encode('ascii'))
    all_new = sorted(existing.values(), key=lambda c: c['id'])
    new_cards.grow(merged_table, [new_cards.make_record(merged_table, c) for c in all_new])
    if incoming:
        _put(project, changes, new_cards.SPEC, new_cards.KIND, _json({'schema': 1, 'cards': all_new}))
    _story(project, files, changes, mapping, set(incoming), overwrite, merge, progress)
    return mapping


def _put_art(project, changes, art):
    from . import card_art
    a = card_art.archive(project.report)
    if a is None:raise FormatError('This project has no card artwork file.')
    changes[str(a['id'])] = project.store(_json({'schema': 2, 'members': {str(k): v for k, v in art.items()}}))


def import_pack(project, path, categories=CATEGORIES, *, overwrite=False, merge_cards=True, progress=lambda message: None):
    """Single atomic Undo step. Failure restores all project state; unused hash objects are harmless.

    Never extract ZIP members, change metadata, keys or source disc. No network or server keys are used.
    """
    from . import game_profiles
    if game_profiles.is_ep12(project.report):raise FormatError('Importing Caelum modpacks requires an Episode III project.')
    selected = set(categories)
    if not selected or selected - set(CATEGORIES):raise FormatError('Select at least one tab to import into.')
    state = copy.deepcopy(project.state)
    try:
        progress('Checking the modpack…')
        files, native = _read(path, project);roots = _roots(project)
        manifest = copy.deepcopy(load(project));entries = manifest['entries']
        protected_finished = set(entries) if not overwrite else set()
        changes = dict(project.edits)
        # Runtime files shared by several tabs are indivisible; selecting any of their tabs imports the whole file.
        tabs = file_tabs(project)
        dependencies = set()
        if STORY_RULES in files:   # the Story Character list and its models belong to the Cards tab (new cards, stock models)
            from . import story_chars
            tabs[STORY_RULES] = {'Cards'}
            for rule in story_chars.parse_rules(files[STORY_RULES][1]).values():
                if rule['model']:tabs[key(rule['model'])] = {'Cards'}
                if rule['appearance']:tabs[key(rule['appearance'])] = {'Cards'}
            for k in [k for k in files if re.fullmatch(r'caelum_cardtex_\d+\.gvm', k)]:tabs[k] = {'Cards'}
        if 'Cards' in selected:
            for rule in RULES[1:]:
                for _, words in _rules(files[rule][1]) if rule in files else []:
                    dependencies.update(key(word) for word in words if key(word) in files)
            for name in list(dependencies):
                data = files[name][1]
                if name.endswith('.bml') and len(data) >= 64 and data[9] == 0:
                    count = int.from_bytes(data[4:8], 'big')
                    if 0 < count <= 2000 and 64 + 64 * count <= len(data):
                        from .bml_archive import entry
                        dependencies.update(key(str(PurePosixPath(entry(data, i)['name']).with_suffix('.gvm'))) for i in range(count))
        files = {k: v for k, v in files.items() if selected & tabs.get(k, {category(v[0], roots)}) or k in dependencies
                 or 'Cards' in selected and k.startswith('texturepack/')}
        mapping = {}
        if 'Cards' in selected:
            native_art = bool(native and any(row['name'].lower() == 'cardtex_full.afs' for row in native[0]['edits']))
            mapping = _cards(project, files, manifest, changes, overwrite, merge_cards, progress, native_art)
        protected = {}
        for edit in project.edits:
            a = project.report['assets'][int(edit)]
            if a['kind'] in (KIND, 'New cards'):continue
            protected.setdefault(key(project.report['assets'][project.root_id(a)]['name']), []).append(edit)
        imported = skipped = 0
        for k, (name, blob) in files.items():
            if k.startswith('texturepack/') and 'Textures' not in selected:continue
            # Cards/text were merged as rows above, including their current native edits.
            card_file = k.startswith('textcard') or k in ('psocarddatatbl_base.prs', 'caelum_cards.bin')
            if not card_file and (k in protected or k in entries) and not overwrite:
                skipped += 1;continue
            if k in RULES:
                if k in entries:
                    prior = entry_bytes(project, entries[k])
                    blob = combine_rules(prior, blob, sounds=k == RULES[2]) if overwrite and not merge_cards else combine_rules(blob, prior, sounds=k == RULES[2])
            if overwrite or card_file:
                for edit in protected.get(k, []):changes.pop(edit, None)
            entries[k] = store_entry(project, name, blob, category=category(name, roots), tabs=sorted(tabs.get(k, {category(name, roots)})))
            imported += 1
        if native:
            from . import modpack_metadata
            progress('Restoring the pack’s editing information…')
            finished = modpack_metadata.apply(project, *native, selected, overwrite, changes, mapping, merge_cards, protected_finished)
            for k in finished:
                if k not in protected_finished:entries.pop(k, None)
        _put(project, changes, SPEC, KIND, _json(manifest))
        imported_step = project.state['cursor']
        project.change(changes, removing=set(project.edits) - set(changes))
        _repair_scene_sets(project, merge=project.state['cursor'] != imported_step)
        return {'files': imported, 'skipped': skipped, 'cards': mapping}
    except Exception:
        project.state = state;project.attach_new_files()
        raise


def _repair_scene_sets(project, merge):
    """Lobbies/cities from packs made before Modkit 0.7.72 have no placement file of their own. Add the missing copies
    (as opening such a project does) and fold that step into the import's Undo step."""
    from pathlib import Path
    from .quest_sets import repair_scene_sets
    if not Path(project.report.get('source') or '').is_file():return   # added on the next open with the disc present
    cursor = project.state['cursor']
    if repair_scene_sets(project) and merge:
        history = project.state['history']
        assert project.state['cursor'] == cursor + 1 == len(history) - 1
        del history[cursor];project.state['cursor'] = cursor


def remove_card(project, card_id):
    """Remove owned imported files/rules and all six art members in the same Undo step."""
    from . import new_cards, card_art
    cards = new_cards.load(project)
    if not any(c['id'] == card_id for c in cards):raise FormatError('Select a custom card to delete.')
    changes = dict(project.edits)
    removed = next(c for c in cards if c['id'] == card_id)
    cards = [c for c in cards if c['id'] != card_id]
    _put(project, changes, new_cards.SPEC, new_cards.KIND, _json({'schema': 1, 'cards': cards}))
    own = {m for v in card_art.VERSIONS for m in card_art.members(card_id, v)}
    from . import story_chars
    try:own.add(story_chars.new_strip_member(project, card_id))   # a new Story Character's Strip Icon
    except FormatError:pass
    try:own.add(story_chars.new_deck_member(project, card_id))    # ... and its Deck Image
    except FormatError:pass
    rows = story_chars.load(project)
    if rows.pop(card_id, None) is not None:                         # ... and its own model
        spec = story_chars._spec_asset(project)
        if rows:changes[str(spec['id'])] = project.store(_json({'schema': 1, 'characters': {str(c): rows[c] for c in sorted(rows)}}))
        else:changes.pop(str(spec['id']), None)
    art = {m: digest for m, digest in card_art.manifest(project).items() if m not in own}
    if art:_put_art(project, changes, art)
    else:
        a = card_art.archive(project.report)
        if a:changes.pop(str(a['id']), None)
    # ... and its Story Character weapon lines: its own, and the ones giving its weapon (a new item card) to a character
    from . import sc_weapons
    weapons = sc_weapons.load(project)
    kept = {sc: v for sc, v in weapons.items() if sc != card_id and not (v[0] == 'item' and v[1] == card_id)}
    removing = set()
    if kept != weapons:
        spec = sc_weapons.spec_asset(project)
        if kept:changes[str(spec['id'])] = project.store(sc_weapons.serialize(kept))
        else:
            changes.pop(str(spec['id']), None);removing.add(str(spec['id']))
    # ... and the COM decks (Edit COM Decks). A deck it leads goes: a deck this project added is removed, a stock deck
    # changed to it gets its own values back (its line goes; a hide line stays). Otherwise the build refuses "<card> is
    # not a Story Character card". A deck that has it among its 30 cards gets the stock card it was made from in its
    # place, when the deck then still keeps the deck rules (at most 3 copies, every card usable by its Story
    # Character); otherwise that deck goes too.
    from . import com_decks
    decks = com_decks.load(project)
    gone = [n for n, d in decks['decks'].items() if d['sc'] == card_id]
    swapped = []
    records = allowed = None
    for n, d in decks['decks'].items():
        if n in gone or card_id not in d['cards']:
            continue
        if records is None:
            records = com_decks.card_table(project.report, project)
            allowed = {sc for sc, _, _ in com_decks.characters(project.report, project, records)} - {card_id}
        base = removed.get('base')
        cards_now = [base if c == card_id else c for c in d['cards']]
        if base in records and not any(fatal for fatal, _ in com_decks.problems(dict(d, cards=cards_now), records, allowed)):
            d['cards'] = cards_now;swapped.append(n)
        else:
            gone.append(n)
    if gone or swapped:
        for n in gone:
            del decks['decks'][n]
        spec = com_decks.spec_asset(project)
        if com_decks.is_empty(decks):
            changes.pop(str(spec['id']), None);removing.add(str(spec['id']))
        else:changes[str(spec['id'])] = project.store(com_decks.serialize(decks))
    project.change(changes, removing=removing)
