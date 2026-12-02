"""Portable authoring data embedded in regular built packs (no keys, saves or history).

Native edits and their referenced resources are hash-checked. Stock data comes
from the destination's verified disc, never from an absolute author-machine path.
"""
import base64
import hashlib
import json
import re

from .formats import FormatError

NAME = 'caelum_modkit_metadata.json'
OBJECTS = 'caelum_modkit/objects/'


def game_files(archive):
    """The file names of a built pack (a ZipFile or a list of names) without the Modkit's own authoring metadata
    (NAME and OBJECTS, which every build adds for Import from Modpack): the files the game reads, in pack order."""
    names = archive.namelist() if hasattr(archive, 'namelist') else list(archive)
    return [n for n in names if n != NAME and not n.startswith(OBJECTS)]
MAX_SIZE = 256 << 20


def describe(asset):
    return {k: asset[k] for k in ('name', 'kind', 'category', 'depth', 'locator', 'sha256')}


def identity(asset):
    return asset['name'], asset['kind'], json.dumps(asset['locator'], sort_keys=True)


# Modkit 0.7.72 reclassified root city/stage d.dat (and other placement files the catalog had not recognized) from
# this kind to 'Object placement set' / 'NPC placement set'. Packs built earlier still name them by the old kind.
LEGACY_PLACEMENT_KINDS = ('Data (schema unresolved)',)
PLACEMENT_KINDS = ('Object placement set', 'NPC placement set')


def upgrade_row(project, row, size=None):
    """Return the row with today's placement kind when an older pack used the former kind; otherwise unchanged.

    A disc file (size None) is upgraded only when the project's disc has the same file (name, place, SHA-256) and the
    catalog now calls it a placement set. An added file (size = its byte count) is upgraded by the same name/record-size
    rule the catalog uses."""
    if not isinstance(row, dict) or row.get('kind') not in LEGACY_PLACEMENT_KINDS:return row
    if size is None:
        stock = next((a for a in project.report['assets'][:project.disc_count]
                      if a['name'] == row.get('name') and a['locator'] == row.get('locator') and a['sha256'] == row.get('sha256')), None)
        if stock is None or stock['kind'] not in PLACEMENT_KINDS:return row
        return {**row, 'kind': stock['kind'], 'category': stock['category']}
    from .quest_sets import placement_kind
    kind = placement_kind({'name': row.get('name', ''), 'depth': row.get('depth', 0), 'locator': row.get('locator'), 'size': size})
    return {**row, 'kind': kind, 'category': 'Quests'} if kind else row


def encode(project, outputs, manifest):
    from . import VERSION
    from .modpack_import import file_tabs, key as file_key
    tabs = file_tabs(project)
    blobs = {};edits = []
    def include(digest):
        if digest in blobs:return
        data = project.object(digest)
        blobs[digest] = data
        # Card art, imported resources and model/sound descriptions reference
        # further content-addressed objects. Binary data is never interpreted.
        if data.startswith((b'{', b'[')):
            try:doc = json.loads(data)
            except (ValueError, UnicodeError):return
            def walk(value):
                if isinstance(value, dict):
                    for v in value.values():walk(v)
                elif isinstance(value, list):
                    for v in value:walk(v)
                elif isinstance(value, str) and re.fullmatch('[0-9a-f]{64}', value) and (project.root / 'objects' / value).is_file():include(value)
            walk(doc)
    for key, digest in project.edits.items():
        a = project.report['assets'][int(key)];row = describe(a)
        row['tabs'] = sorted(tabs.get(file_key(a['locator'][0]['path']), {a['category']}))
        row['object'] = digest;include(digest)
        if project.is_new_file(a['id']):
            row['added'] = True
            template = project.template_of(a['id'])
            if template is not None:row['template'] = describe(project.report['assets'][template])
        edits.append(row)
    doc = {'format': 'Caelum Modkit editable pack', 'schema': 2, 'modkit_version': VERSION,
           'source': {k: project.report['identity'].get(k) for k in ('disc_id', 'revision', 'region', 'header_sha256', 'fst_sha256')},
           'files': {k: hashlib.sha256(data).hexdigest() for k, (_, data) in outputs.items()},
           'edits': edits, 'objects': {digest: OBJECTS + digest for digest in blobs}, 'outputs': manifest}
    data = json.dumps(doc, ensure_ascii=False, separators=(',', ':')).encode('utf-8')
    if len(data) > MAX_SIZE:
        raise FormatError('The editing information for this pack is too large (256 MB limit). Split the project into smaller packs.')
    return data, [(OBJECTS + digest, raw) for digest, raw in sorted(blobs.items())]


def decode(blob, project, files, saved_objects=None, *, finished_on_mismatch=False):
    from .modpack_import import key
    try:
        doc = json.loads(blob)
        if doc['schema'] not in (1, 2) or doc['format'] != 'Caelum Modkit editable pack':raise ValueError('unsupported version')
        if any(doc['source'].get(k) != project.report['identity'].get(k) for k in ('disc_id', 'revision', 'region', 'header_sha256', 'fst_sha256')):
            if finished_on_mismatch:return None
            raise FormatError('This pack’s editing information belongs to a different disc. Open a project made from the same disc version first.')
        if doc['files'] != {k: hashlib.sha256(v[1]).hexdigest() for k, v in files.items()}:
            raise ValueError('the files no longer match the editing information')
        objects = {};total = 0
        if doc['schema'] == 2 and set(doc['objects']) != set(saved_objects or {}):raise ValueError('the saved editing files are incomplete')
        for digest, value in doc['objects'].items():
            if not re.fullmatch('[0-9a-f]{64}', digest) or not isinstance(value, str):raise ValueError('invalid saved file')
            if doc['schema'] == 2:
                if value != OBJECTS + digest:raise ValueError('invalid saved file name')
                raw = saved_objects[digest]
            else:
                if len(value) > (256 << 20) * 4 // 3 + 4:raise ValueError('invalid saved file')
                raw = base64.b64decode(value, validate=True)
            total += len(raw)
            if len(raw) > 256 << 20 or hashlib.sha256(raw).hexdigest() != digest:raise ValueError('a saved file is damaged or too large')
            objects[digest] = raw
        if not isinstance(doc['edits'], list) or len(doc['edits']) > 65535:raise ValueError('invalid file list')
        for row in doc['edits']:
            if row['object'] not in objects or not isinstance(row['category'], str):raise ValueError('invalid file entry')
            if key(row['name']) == NAME:raise ValueError('editing information cannot replace itself')
        return doc, objects
    except (ValueError, TypeError, KeyError, AttributeError, RecursionError) as error:
        raise FormatError(f'The modpack’s editing information could not be read: {error}. Rebuild the original modpack and try again.') from error


def apply(project, doc, objects, categories, overwrite, changes, card_mapping, merge_cards, protected_finished=()):
    """Restore native authoring objects; cards/text use the row-aware merger."""
    from . import new_cards, card_art, story_chars
    from .modpack_import import SPEC, _put, _json, _put_art
    from .modpack_import import key
    assets = {identity(a): a for a in project.report['assets'][:project.disc_count]}
    restored = set()
    for digest, raw in objects.items():project.store(raw)
    art = card_art.manifest(project)
    custom_ids = set()
    custom_cards = {}
    for row in doc['edits']:
        if row['name'] == new_cards.SPEC:
            custom_cards = {c['id']: c for c in json.loads(objects[row['object']])['cards']}
            custom_ids = set(custom_cards)
    spec = new_cards.spec_asset(project)
    if spec and str(spec['id']) in changes and card_mapping:
        doc_cards = json.loads(project.object(changes[str(spec['id'])]))
        by_id = {c['id']: c for c in doc_cards['cards']}
        for old, dest in card_mapping.items():
            for field in ('skin', 'sounds'):
                if custom_cards.get(old, {}).get(field):by_id[dest][field] = custom_cards[old][field]
        changes[str(spec['id'])] = project.store(_json(doc_cards))
    for row in doc['edits']:
        tabs = row.get('tabs', [row['category']])   # tab selection follows the pack's own tabs, also for older packs
        if row.get('added'):
            template = upgrade_row(project, row.get('template'))
            row = upgrade_row(project, row, len(objects[row['object']]))
            if template is not row.get('template'):
                row = {**row, 'template': template, 'kind': template['kind'], 'category': template['category']}
        else:
            row = upgrade_row(project, row)
        cat = row['category'];kind = row['kind']
        # (the Story Character list is merged row by row, with the cards' new numbers: modpack_import._story)
        if not categories.intersection(tabs) or row['name'] in (SPEC, new_cards.SPEC, story_chars.SPEC) or kind in ('Card definitions', 'Card text'):continue
        root_key = key(row['locator'][0]['path'])
        if not overwrite and root_key in protected_finished:
            restored.add(root_key);continue
        if card_art.is_archive(row):
            restored.add(key(card_art.ARCHIVE))
            incoming = json.loads(objects[row['object']])['members']
            for member, digest in incoming.items():
                member = int(member)
                strip_of = story_chars.strip_card(project, member)   # a new Story Character's strip: by its card's number
                if strip_of is not None:
                    if strip_of in custom_ids and strip_of not in card_mapping:continue
                    try:member = story_chars.new_strip_member(project, card_mapping.get(strip_of, strip_of))
                    except FormatError:continue
                    if overwrite and not merge_cards or member not in art:art[member] = digest
                    continue
                deck_of = story_chars.deck_card(project, member)     # ... and its Deck Image
                if deck_of is not None:
                    if deck_of in custom_ids and deck_of not in card_mapping:continue
                    try:member = story_chars.new_deck_member(project, card_mapping.get(deck_of, deck_of))
                    except FormatError:continue
                    if overwrite and not merge_cards or member not in art:art[member] = digest
                    continue
                old_card = card_art.card_of(member)
                if old_card in custom_ids and old_card not in card_mapping:continue
                dest = card_mapping.get(old_card, old_card)
                if old_card != dest:
                    version = card_art.version_of(member)
                    member = card_art.members(dest, version)[card_art.members(old_card, version).index(member)]
                if overwrite and not merge_cards or member not in art:art[member] = digest
            if art:_put_art(project, changes, art)
            continue
        if row.get('added'):
            # Public Project validation enforces the added-file whitelist and template kinds.
            existing = next((a for a in project.report['assets'][project.disc_count:] if a['name'] == row['name']), None)
            raw = objects[row['object']]
            if existing and str(existing['id']) in changes:
                if not overwrite:
                    if kind in ('New scenes', 'Scene culling settings'):
                        before = json.loads(project.object(changes[str(existing['id'])]));after = json.loads(raw)
                        after['scenes'].update(before['scenes']);changes[str(existing['id'])] = project.store(_json(after))
                    restored.add(key(row['name']))
                    continue
                ident = existing['id']
            elif existing:ident = existing['id']
            else:
                extra = {'category': cat}
                if row.get('template'):
                    template = assets.get(identity(row['template']))
                    if template is None:raise FormatError('A model or scene template in this pack does not match the project’s disc.')
                    extra['template'] = template['id']
                # add_files is used for all schema/name/type checks; collapse its
                # temporary checkpoint into the outer import's single checkpoint.
                saved_history, saved_cursor = project.state['history'], project.state['cursor']
                ident = project.add_files([(row['name'], kind, raw, extra)])[0]
                project.state['history'], project.state['cursor'] = saved_history, saved_cursor
            changes[str(ident)] = row['object']
            restored.add(key(row['name']))
        else:
            a = assets.get(identity(row))
            if a is None or a['sha256'] != row['sha256']:raise FormatError('An edited file in this pack does not match the project’s disc.')
            ident = a['id']
            restored.add(key(project.report['assets'][project.root_id(a)]['name']))
            if not overwrite and str(ident) in project.edits:continue
            project.baseline(ident)
            changes[str(ident)] = row['object']
    names = {a['name']: key(project.report['assets'][project.root_id(a)]['name']) for a in project.report['assets']}
    return {key(m['entry']) for m in doc.get('outputs', [])
            if names.get(m.get('path') or m.get('bank') or m.get('archive')) in restored}
