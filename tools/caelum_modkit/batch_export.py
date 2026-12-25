"""Files tab > Batch Export: every card picture as PNG and every music track as WAV, into a folder the user picks,
with a progress window (one export at a time; Cancel stops after the current file).

Card artwork: each card of the card table (the project's edited table when a project is open), plus the project's
new cards, as its largest version (card_art.largest: the big art 512x400, else the full art 184x145; a 2x / 4x
replacement in the project exports at its own scale), cropped to the part the game draws (card_art.cropped), the
picture as the modpack would show it (card_art.current_image). Left out:
- placeholders: the "C.A.R.D Revolution" picture the free card numbers hold (the same texture as 48 PAL full arts;
  card_art.sharing), and pictures with nothing drawn;
- duplicates: a picture identical pixel for pixel to one already written (PAL: card 695 Knight ACT 4 shows 678 Restrict Wave's big art) is written once,
  under the first card's name.
The file is named after the card: its English name, or its Japanese name on a Japanese disc (card table name entry,
cards.NAMES; the other language when that entry is empty; card_<number> for a name without letters, "???"). Characters no file system takes are replaced by "_"; a
second card with the same name gets its number added ("Name (123).png").

Textures: every texture of the disc the Modkit can read - the textures of every GVM bank (on its own, in a PRS file, a
BML archive or a 2D package) and every loose GVR texture (an AFS member, a .gvr file) - as PNG, named the way Dolphin's
"Dump Textures" and Caelum's own dump name them: tex1_<w>x<h>_<XXH64 of the texture data>[_<XXH64 of the palette part
used>]_<format>.png (textures.replacement_name, what a built modpack uses). That is the name Caelum and Dolphin match
a texture-pack PNG by, so an edited or upscaled copy of a file, kept under its name, replaces that texture in game
(any size, the same aspect). Only the base level is written; "_m" is left out (Caelum ignores it; Dolphin adds it for
mipmapped draws). The pictures are the disc's: project edits are not included (the names are the disc's in any case).
The textures are sorted by what they are used for, <group>/<disc file>/<name>.png (Caelum and Dolphin look into
subfolders; texture_group): Cards, UI, Scenes, Characters, NPCs, Creatures, Items, Props, Effects, Characters - Ep1&2,
Objects - Ep1&2, Other. A bank a tab's own list shows goes to that tab first (_list_owners: the creature and item
cards' banks, the field NPCs' banks, the props' banks); Characters holds the player characters' files only (the
Episode I/II leftovers on an Episode III disc carry that category too). Otherwise a file goes
to the tabs the Modkit lists it on (modpack_import.file_tabs: the same loader-derived file lists the tabs use), else by
its name (2D layout packages and menu / title / font / radar textures: UI; map_* and Scene/: Scenes; eff_*: Effects).
The Episode I/II leftovers no tab lists (texture files the executable still names) go by name to
Characters - Ep1&2 (enemies, bosses, NPC bodies) or Objects - Ep1&2 (field objects); the few left are Other.
On an Episode I&II disc the asset categories are not used (most BMLs read as Characters there): Creatures and NPCs are
the Modkit's own Episode I&II lists (ep12_models.creatures, character_catalog.ep12_field_npcs), by the bank's nearest
listed archive, Characters only the player part textures (pl?tex), and a member of an area GSL file (where most enemy
archives are) goes by its own name into <group>/<gsl file>/<member>. Each texture is written once: files are read in the group order, so a texture used in several places goes
to the first group (a card picture also in a menu stays under Cards); the others count as duplicates. Left out: palettes (.gvp), and colour-
indexed textures whose palette is not in their file (their name needs the palette the game uses at draw time; use
Caelum's in-game dump for those).

Music: every music stream (music_catalog.group_of "Music": the disc's .adx streams, the project's added tracks) and
the four jingles (adx.JINGLES), each as <stream name>.wav, decoded as the Audio tab's Export WAV does (project edits
included, loop in a smpl chunk).
"""
import hashlib
import queue
import re
import threading
from pathlib import Path, PurePosixPath

CARDS, MUSIC, TEXTURES = 'cards', 'music', 'textures'
MODELS = 'models'   # the selected models of a tab (gltf_exports.export_selected brings its own run)
TITLES = {CARDS: 'Export All Card Artwork', MUSIC: 'Export All Music Tracks', TEXTURES: 'Export All Textures',
          MODELS: 'Export selected models as glTF'}
_RESERVED = {'CON', 'PRN', 'AUX', 'NUL', *(f'COM{i}' for i in range(1, 10)), *(f'LPT{i}' for i in range(1, 10))}


def safe_name(name, fallback='unnamed'):
    """A file name every file system takes (Windows rules, the strictest): no <>:"/\\|?* or control characters, no
    trailing dot or space, not a reserved device name."""
    text = re.sub(r'[<>:"/\\|?*\x00-\x1f]', '_', str(name)).strip().rstrip('. ')
    if not text:text = fallback
    if text.split('.')[0].upper() in _RESERVED:text += '_'
    return text[:120]


class Names:
    """Unique file names in one folder (compared without case, as Windows and macOS do)."""
    def __init__(self):
        self.used = set()

    def take(self, name, number, extension):
        base = safe_name(name, f'card_{number:03d}' if isinstance(number, int) else str(number))
        candidate = base + extension
        if candidate.lower() in self.used:
            candidate = f'{base} ({number}){extension}'
        k = 2
        while candidate.lower() in self.used:
            candidate = f'{base} ({number}-{k}){extension}';k += 1
        self.used.add(candidate.lower())
        return candidate


# ---- what to export ----

def japanese(report):
    return (report.get('identity') or {}).get('region') == 'japan'


def card_jobs(report, project=None):
    """[(card id, file name stem)] of every card with a picture slot, in id order: the card table's (the project's
    edited names when one is open) and the project's new cards."""
    from . import cards, card_art, new_cards
    from .catalog import resolve
    first, second = ('name_jp', 'name_en') if japanese(report) else ('name_en', 'name_jp')
    asset = new_cards.table_asset(report)
    raw = None
    if project is not None:
        try:
            raw = project.card_bytes(asset['id'])
        except Exception:
            raw = None
    if raw is None:raw = resolve(report, asset['id'])
    found = {}
    for record in cards.records(raw):
        card = int.from_bytes(record[:4], 'big')
        if not 1 <= card < card_art.MAX_CARD:continue
        names = cards.names(record)
        found[card] = _card_name(names[first].strip() or names[second].strip(), card)
    if project is not None:
        try:
            added = new_cards.load(project)
        except Exception:
            added = []
        for new in added:
            card = int(new.get('id', 0))
            if 1 <= card < card_art.MAX_CARD and card not in found:
                found[card] = _card_name((new.get(first) or new.get(second) or '').strip(), card)
    return sorted(found.items())


def _card_name(name, card):
    """The card's name, or card_<number> when it has no letter or digit (PAL: the "???" class cards 72-79 and
    682-693 hold real pictures)."""
    return name if any(ch.isalnum() for ch in name) else f'card_{card:03d}'


def placeholder_key(report):
    """Picture key of the free card numbers' placeholder full art: the first number below card_art.MAX_CARD the disc's
    card table does not use (None when there is none)."""
    from . import cards, card_art, new_cards
    from .catalog import resolve
    taken = {int.from_bytes(r[:4], 'big') for r in cards.records(resolve(report, new_cards.table_asset(report)['id']))}
    free = next((c for c in range(1, card_art.MAX_CARD) if c not in taken), None)
    if free is None:return None
    try:
        picture, _ = card_art.image(report, free, card_art.FULL)
    except Exception:
        return None
    return picture_key(card_art.cropped(picture, card_art.FULL))


def picture_key(picture):
    return hashlib.sha1(b'%dx%d' % picture.size + picture.convert('RGBA').tobytes()).hexdigest()


def music_jobs(report, project=None):
    """[(asset id, file name stem)]: the music streams (Audio tab > Music; added tracks only when their file is in the
    project) and the jingles, in name order without repeats."""
    from . import adx, music_catalog
    out, seen = [], set()
    for asset in report['assets']:
        if not adx.is_asset(asset):continue
        if music_catalog.group_of(report, asset) not in ('Music', 'Jingles'):continue
        if asset['locator'][0].get('new') and not (project is not None and project.new_file_present(asset['id'])):continue
        stem = PurePosixPath(asset['name']).name.rsplit('.', 1)[0]
        if stem.lower() in seen:continue
        seen.add(stem.lower());out.append((asset['id'], stem))
    return sorted(out, key=lambda job: job[1].lower())


TEXTURE_GROUPS = ('Cards', 'UI', 'Scenes', 'Characters', 'NPCs', 'Creatures', 'Items', 'Props', 'Effects',
                  'Characters - Ep1&2', 'Objects - Ep1&2', 'Other')
# Modkit tabs -> group, in the groups' order (a file on several tabs goes to the first)
_TAB_GROUPS = (('Cards', 'Cards'), ('Scenes', 'Scenes'), ('Characters', 'Characters'), ('NPCs', 'NPCs'),
               ('Creatures', 'Creatures'), ('Items', 'Items'), ('Props', 'Props'))
# file names of 2D / menu textures that are not inside a layout package (title, logo, loading, radar, info icons,
# the per-language interface textures, the card city console, fonts, the simple map, card frames)
_UI_NAMES = re.compile(r'(title|logo|nowloading|infodsp|infoicon|radermap|texture(english|french|german|japanese|spanish)|'
                       r'ccconsole|simple_|cardwindow|cardtitle|cardtex_|kihon_|f\d{3}_|ed\d+_font|ed_\d+kabe|ending|staffroll)', re.I)
_SCENE_NAMES = re.compile(r'(map_|scene/|set/map|^fo\d+_sky)', re.I)
_NAME_GROUPS = ((re.compile(r'^(cardplayertex|pl[a-z0-9]?tex)', re.I), 'Characters'), (re.compile(r'^item', re.I), 'Items'),
                (re.compile(r'^card', re.I), 'Cards'))
_PLAYER_NAMES = re.compile(r'^(cardplayer|bm_cardplayer|pl[a-z0-9]?tex|bm_ply_|ply|pl[a-z0-9]{2}\d)', re.I)
_MODEL_PREFIX = re.compile(r'^(bm_ene_|bm_n_|bm_obj_|bm_)', re.I)


def _stem(name):
    return _MODEL_PREFIX.sub('', PurePosixPath(name).name.lower()).rsplit('.', 1)[0]


_EFFECT_NAMES = re.compile(r'(eff_|_eff[._]|^ef_|^effect|technic|tecregular|lens_flare|shockwave|indtex|_kage\.|inazuma|lightning|footstamp|soft_ball|biri_ball|figureeff)', re.I)
# Episode I/II leftovers no tab lists (texture files of their own the executable still names): enemies and NPCs
# (bm1_..bm9_, re*/me*/df* area enemies, bosses, *_body, ...) and field objects (fs_/fe_/fd_/de_obj, obj_, o_, ...)
_EP12_OBJECTS = re.compile(r'((^|_)obj|^o_|^bm_o_|warp|^mahoujin|^ryuuboku|_iwa|^r_guard|^[ls]_kusa|^shareobj|^crash_|^new_marker|^grid_norm|^item\.bml)', re.I)
_EP12_CHARACTERS = re.compile(r'(^(bm\d|re\d|me\d|df\d|pm|n_[a-z]\d|bm_boss|boss|[dhmr]_?boss|dboss|hboss|abgc|bat_|biter|bom_|darkand|devil|dkflower|farlla|flower_|gibb|gibon|gi_gue|grass_|hhm_|kabe_|kijisai|leilla|merillia|rico_|robby|roke|sinow|swim_|gee|bm_ene|enemy|cardene|darkfalz|pm_mdl|re_b_mark|modelparticle|bm_gee|bm_gun|bm_hik|bm_kenk|bm_nc|bm_npc)|_body[._])', re.I)


class _ReportOnly:
    """What modpack_import.file_tabs reads of a project: the report."""
    def __init__(self, report):
        self.report = report


def _stem_groups(tabs):
    """{name stem: group} of the files the tabs list (bm_ene_biter_body.bml -> biter_body), for texture files of their
    own that only share the model's name (biter_body.GVM)."""
    out = {}
    for name, on in tabs.items():
        for tab, group in _TAB_GROUPS[1:]:
            if tab in on and (group != 'Characters' or _PLAYER_NAMES.search(PurePosixPath(name).name)):
                out.setdefault(_stem(name), group);break
    return out


def texture_group(asset, tabs, stems=None):
    """The export group of a texture container: by the Modkit tabs its root file is on (tabs: file_tabs), a 2D layout
    package, then by name (a model of a tab with the same name, the name rules); Other for the rest."""
    from .modpack_import import key
    path = asset['locator'][0]['path']
    name = PurePosixPath(path).name
    on = tabs.get(key(path), set())
    if 'Cards' in on:return 'Cards'
    if any(step['op'] == 'pae' for step in asset['locator']) or _UI_NAMES.search(name):return 'UI'
    for tab, group in _TAB_GROUPS[1:]:
        # Characters: the player characters' files only; the Episode I/II leftovers the disc still holds (bosses,
        # field objects, NPC bodies) carry that category too and go by name below
        if tab in on and (group != 'Characters' or _PLAYER_NAMES.search(name)):return group
    if _SCENE_NAMES.search(path):return 'Scenes'
    for pattern, group in _NAME_GROUPS:
        if pattern.search(name):return group
    stems = stems if stems is not None else _stem_groups(tabs)
    if _stem(name) in stems:return stems[_stem(name)]
    if _EFFECT_NAMES.search(name):return 'Effects'
    if _EP12_OBJECTS.search(name):return 'Objects - Ep1&2'
    if _EP12_CHARACTERS.search(name):return 'Characters - Ep1&2'
    return 'Other'


def _list_owners(report, ep12):
    """{asset id: group} of the files the Modkit's own tabs list, so a bank goes where its tab shows it (before the
    file-tab and name rules; an archive id stands for every bank in it):
    - Creatures: Episode I&II every creature archive (ep12_models.creatures: normal, Ultimate, split-screen and event
      BMLs, most of them members of the area GSL files) with its extra texture files; Episode III the creature cards'
      texture banks (card_models.catalog: the row's own bank, else the model's positional bank);
    - Items: Episode III the item cards' texture banks (Episode I&II: ItemTexture.afs by name);
    - NPCs: every NPC model's texture bank and its archive (character_catalog.ep12_field_npcs / the build's
      field_npcs);
    - Props: every prop's texture bank (props.catalog).
    A file on two lists keeps the first (in that order). Errors leave a list out (the other rules then place it)."""
    from . import model_export
    out = {}
    assets = report['assets']
    try:
        if ep12:
            from . import ep12_models
            for row in ep12_models.creatures(report):
                for asset_id in [row['archive']] + list(row.get('extra') or ()):
                    out.setdefault(asset_id, 'Creatures')
        else:
            from . import card_models
            cards = card_models.catalog(report)
            for tab, part in (('Creatures', 'creatures'), ('Items', 'items')):
                for row in cards[part].values():
                    own = [row.get(k) for k in ('texture', 'texture_member', 'bank') if row.get(k) is not None]
                    if not own and tab == 'Creatures' and row.get('model') is not None:
                        banks, positional = model_export.candidate_banks(assets, assets[row['model']])
                        own = [banks[0]['id']] if banks and positional else []
                    for asset_id in own:
                        out.setdefault(asset_id, tab)
    except Exception:
        pass
    try:
        from . import character_catalog
        npcs = character_catalog.ep12_field_npcs(report) if ep12 else character_catalog.build(report)['field_npcs']
        for npc in npcs:
            for asset_id in (npc.get('texture_asset'), npc.get('model_asset')):
                if asset_id is None:
                    continue
                parent = assets[asset_id].get('parent')
                out.setdefault(asset_id, 'NPCs')
                if parent is not None and assets[parent]['kind'] == 'BML archive' and ep12:
                    out.setdefault(parent, 'NPCs')
    except Exception:
        pass
    try:
        from . import props
        for row in props.catalog(report)['rows'].values():
            if row.get('bank') is not None:
                out.setdefault(row['bank'], 'Props')
    except Exception:
        pass
    return out


def _owner(report, asset, owners):
    """The group of the nearest listed file in a texture container's archive chain (_list_owners), else None."""
    assets = report['assets']
    while asset is not None:
        if asset['id'] in owners:
            return owners[asset['id']]
        asset = assets[asset['parent']] if asset.get('parent') is not None else None
    return None


def _ep12_place(report, asset, owners, tabs, stems):
    """(group, folder) of an Episode I&II texture container. Its archive chain decides: a creature / NPC archive
    (owners) first; else the file's name: the member of an area GSL file (gsl_*.gsl) by its own name, other files by
    the disc file's. The Episode I&II asset categories are not used (most BMLs read as "Characters" there), so
    Characters holds the player part textures (pl?tex) only. The folder is "<group>/<disc file>", plus
    "/<member>" for a GSL member."""
    from .modpack_import import key
    assets = report['assets']
    chain, at = [], asset
    while at is not None:
        chain.append(at)
        at = assets[at['parent']] if at.get('parent') is not None else None
    path = asset['locator'][0]['path']
    member = chain[-2] if len(chain) > 1 and chain[-1]['name'].lower().endswith('.gsl') else None
    folder = safe_name(PurePosixPath(path).name, 'disc') + ('/' + safe_name(member['name'], 'member') if member else '')
    group = next((owners[a['id']] for a in chain if a['id'] in owners), None)
    name = member['name'] if member else PurePosixPath(path).name
    if group is None:
        on = tabs.get(key(name), set()) - {'Characters'}
        if any(step['op'] == 'pae' for step in asset['locator']) or _UI_NAMES.search(name):group = 'UI'
        elif _SCENE_NAMES.search(path if member is None else name):group = 'Scenes'
        else:
            group = next((g for pattern, g in _NAME_GROUPS if pattern.search(name)), None)
            group = group or next((g for tab, g in _TAB_GROUPS[1:] if tab in on and g != 'Characters'), None)
            if group is None:
                stem = stems.get(_stem(name))
                group = (stem if stem not in (None, 'Characters') else 'Effects' if _EFFECT_NAMES.search(name)
                         else 'Objects - Ep1&2' if _EP12_OBJECTS.search(name)
                         else 'Characters - Ep1&2' if _EP12_CHARACTERS.search(name) else 'Other')
    return group, group + '/' + folder


def texture_jobs(report):
    """[(asset id, folder, is a loose GVR)] of every texture container of the disc: GVM banks (Project.bank_asset's
    readable locators) and loose GVR textures (Project.loose_texture), folder "<group>/<disc file>", in the order of
    TEXTURE_GROUPS (then disc order). Added project files are not the disc's and are left out. Episode I&II discs
    are placed by their own lists (_ep12_place); on both games the tabs' lists come first (_list_owners)."""
    from . import palettes
    from .game_profiles import is_ep12
    from .modpack_import import file_tabs
    tabs = file_tabs(_ReportOnly(report))
    stems = _stem_groups(tabs)
    ep12 = is_ep12(report)
    owners = _list_owners(report, ep12)
    by_id = report['assets']
    out = []
    for asset in report['assets']:
        locator = asset.get('locator') or []
        if not locator or any(step.get('new') for step in locator):continue
        if asset['kind'] == 'GVM texture bank':
            if any(step['op'] not in ('file', 'prs', 'encrypted_prs', 'bml', 'slice', 'pae') for step in locator):continue
            loose = False
        elif asset['kind'] == 'GX texture/palette':
            parent = asset.get('parent')
            loose = (asset['depth'] == 0 and asset['name'].lower().endswith('.gvr')) if parent is None else \
                by_id[parent]['kind'] == 'AFS archive'
            if not loose or palettes.is_asset(asset):continue
        else:
            continue
        if ep12:
            group, folder = _ep12_place(report, asset, owners, tabs, stems)
        else:
            group = _owner(report, asset, owners) or texture_group(asset, tabs, stems)
            folder = group + '/' + safe_name(PurePosixPath(locator[0]['path']).name, 'disc')
        out.append((TEXTURE_GROUPS.index(group), asset['id'], folder, loose))
    out.sort(key=lambda job: job[:2])
    return [job[1:] for job in out]


def _texture_batches(report, jobs):
    """(jobs, bank bytes) groups of at most textures.DUMP_INPUT_LIMIT bytes, in order."""
    from .catalog import resolve
    from .textures import DUMP_INPUT_LIMIT, single_bank
    batch, data, size = [], [], 0
    for job in jobs:
        try:
            raw = bytes(resolve(report, job[0]))
            bank = single_bank(raw) if job[2] else raw
        except Exception as error:
            bank = error
        length = len(bank) if isinstance(bank, bytes) else 0
        if batch and (size + length > DUMP_INPUT_LIMIT or len(batch) >= 256):
            yield batch, data
            batch, data, size = [], [], 0
        batch.append(job);data.append(bank);size += length
    if batch:yield batch, data


def wav_of(report, project, asset_id):
    from . import adx
    from .catalog import resolve
    if project is not None:return project.export_audio(asset_id)
    return adx.to_wav(resolve(report, asset_id))


# ---- the export (worker thread) ----

def export(kind, report, project, folder, progress=lambda done, total, name: None, cancel=None):
    """Write every file of `kind` into `folder`. Returns {'written', 'total', 'duplicates', 'placeholders', 'failed':
    [(name, error)], 'cancelled'}. progress(done, total, name) is called before each file."""
    folder = Path(folder);folder.mkdir(parents=True, exist_ok=True)
    result = {'written': 0, 'total': 0, 'duplicates': 0, 'placeholders': 0, 'failed': [], 'cancelled': False}
    names = Names()
    if kind == CARDS:
        from . import card_art
        jobs = card_jobs(report, project)
        result['total'] = len(jobs)
        progress(0, len(jobs), '')
        placeholder = placeholder_key(report)
        seen = set()
        for index, (card, name) in enumerate(jobs):
            if cancel is not None and cancel.is_set():
                result['cancelled'] = True;break
            progress(index, len(jobs), name)
            try:
                version = card_art.largest(report, card)
                picture, _, _ = card_art.current_image(report, project, card, version)
                picture = card_art.cropped(picture, version)
                key = picture_key(picture)
                if key == placeholder or not picture.convert('RGB').getbbox():
                    result['placeholders'] += 1;continue
                if key in seen:
                    result['duplicates'] += 1;continue
                seen.add(key)
                picture.save(folder / names.take(name, card, '.png'))
                result['written'] += 1
            except Exception as error:
                result['failed'].append((f'{card} {name}', str(error)))
    elif kind == TEXTURES:
        from .formats import FormatError
        from .textures import dump_many
        jobs = texture_jobs(report)
        from .game_profiles import is_ep12
        result.update(total=len(jobs), textures=0, unnamed=0, ep12=is_ep12(report), groups={},
                      disc_id=((report.get('identity') or {}).get('disc_id') or 'GAMEID')[:6])
        progress(0, len(jobs), '')
        written, done = set(), 0
        for batch, banks in _texture_batches(report, jobs):
            if cancel is not None and cancel.is_set():
                result['cancelled'] = True;break
            progress(done, len(jobs), batch[0][1])
            readable = [b for b in banks if isinstance(b, bytes)]
            try:
                dumped = iter(dump_many(readable))
            except FormatError as error:
                if 'needs updating' in str(error):raise
                dumped = iter([error] * len(readable))
            for (asset_id, folder_name, _), bank in zip(batch, banks):
                outcome = next(dumped) if isinstance(bank, bytes) else bank
                name = report['assets'][asset_id]['name']
                if isinstance(outcome, Exception):
                    if 'external palette' in str(outcome):   # a whole bank of colour-indexed textures without their palette
                        result['unnamed'] += 1;continue
                    result['failed'].append((f'{folder_name}: {name}', str(outcome)));continue
                for texture_name, picture in outcome:
                    result['textures'] += 1
                    if texture_name is None:
                        result['unnamed'] += 1;continue
                    if texture_name.lower() in written:
                        result['duplicates'] += 1;continue
                    target = folder / folder_name
                    target.mkdir(parents=True, exist_ok=True)
                    picture.save(target / texture_name)
                    written.add(texture_name.lower());result['written'] += 1
                    group = folder_name.split('/', 1)[0]
                    result['groups'][group] = result['groups'].get(group, 0) + 1
            done += len(batch)
        progress(done, len(jobs), '')
        return result
    elif kind == MUSIC:
        jobs = music_jobs(report, project)
        result['total'] = len(jobs)
        for index, (asset_id, stem) in enumerate(jobs):
            if cancel is not None and cancel.is_set():
                result['cancelled'] = True;break
            progress(index, len(jobs), stem)
            try:
                (folder / names.take(stem, stem, '.wav')).write_bytes(wav_of(report, project, asset_id))
                result['written'] += 1
            except Exception as error:
                result['failed'].append((stem, str(error)))
    else:
        raise ValueError(kind)
    reached = result['written'] + result['duplicates'] + result['placeholders'] + len(result['failed'])
    progress(reached, result['total'], '')
    return result


def summary(kind, result, folder):
    """The text the window shows when the export ends."""
    what = {CARDS: 'card pictures', MUSIC: 'music tracks', TEXTURES: 'textures', MODELS: 'models'}[kind]
    lines = [f'Exported {result["written"]} {what} to {folder}.' if not result['cancelled'] else
             f'Cancelled: {result["written"]} {what} were exported to {folder} before it stopped.']
    if kind == TEXTURES:
        if result.get('ep12'):
            lines.append('All exported textures have the correct filename for use in texture packs. '
                         f'To use them in Dolphin, put the PNGs in Load/Textures/{result["disc_id"]}/ of Dolphin\'s user folder '
                         'and turn on Load Custom Textures.')
        else:
            lines.append('All exported textures have the correct filename for use in texture packs. '
                         'To use them in Caelum, put the PNGs in a modpack\'s texturepack/ folder.')
        if result.get('groups'):
            lines.append('\nBy use: ' + ', '.join(f'{group} {result["groups"][group]}' for group in TEXTURE_GROUPS
                                               if result['groups'].get(group)) + '.')
        if result['duplicates']:lines.append(f'Left out: {result["duplicates"]} textures found in more than one file (written once).')
        if result.get('unnamed'):
            lines.append(f'\nNot exported: {result["unnamed"]} colour-indexed textures without their palette (their name depends on '
                         'the palette the game uses; Caelum\'s Dump Textures option writes them as they are drawn).')
    if kind == CARDS and (result['duplicates'] or result['placeholders']):
        lines.append(f'\nLeft out: {result["duplicates"]} duplicate, {result["placeholders"]} placeholder pictures.')
    if result['failed']:
        lines.append(f'{len(result["failed"])} could not be exported:')
        lines += [f'{name}: {error}' for name, error in result['failed'][:8]]
        if len(result['failed']) > 8:lines.append('…')
    return '\n'.join(lines)


# ---- the window ----

class BatchWindow:
    """Progress bar, the file being written, Cancel; at the end the count of exported files and OK. run(progress, cancel)
    -> result does the work (default: export of this kind)."""
    def __init__(self, root, kind, report, project, folder, on_close=None, run=None):
        import tkinter as tk
        from tkinter import ttk
        self.kind, self.folder, self.on_close = kind, str(folder), on_close
        self.run = run or (lambda progress, cancel: export(kind, report, project, folder, progress, cancel))
        self.window = window = tk.Toplevel(root)
        window.title(TITLES[kind])
        window.transient(root)
        window.resizable(False, False)
        body = ttk.Frame(window, padding=16);body.pack(fill='both', expand=True)
        self.heading = tk.StringVar(value='Preparing the list…')
        ttk.Label(body, textvariable=self.heading, wraplength=460, justify='left').pack(anchor='w')
        self.bar = ttk.Progressbar(body, length=460, mode='determinate')
        self.bar.pack(fill='x', pady=(8, 4))
        self.current = tk.StringVar(value='')
        ttk.Label(body, textvariable=self.current, foreground='#555').pack(anchor='w')
        self.result_text = tk.StringVar(value='')
        self.result_label = ttk.Label(body, textvariable=self.result_text, wraplength=460, justify='left')
        buttons = ttk.Frame(body);buttons.pack(fill='x', pady=(12, 0))
        self.cancel = threading.Event()
        self.cancel_button = ttk.Button(buttons, text='Cancel', command=self.cancel.set)
        self.cancel_button.pack(side='right')
        self.ok_button = ttk.Button(buttons, text='OK', command=self.close)
        window.protocol('WM_DELETE_WINDOW', self.close_request)
        window.update_idletasks()
        x = root.winfo_rootx() + (root.winfo_width() - window.winfo_reqwidth()) // 2
        y = root.winfo_rooty() + (root.winfo_height() - window.winfo_reqheight()) // 3
        window.geometry(f'+{max(x, 0)}+{max(y, 0)}')
        self.events = queue.Queue()
        self.result = None
        self.thread = threading.Thread(target=self._run, daemon=True)
        self.thread.start()
        window.after(50, self._poll)

    def _run(self):
        try:
            result = self.run(lambda done, total, name: self.events.put(('progress', done, total, name)), self.cancel)
            self.events.put(('done', result))
        except Exception as error:
            self.events.put(('error', str(error)))

    def _poll(self):
        if not self.window.winfo_exists():return
        finished = False
        try:
            while True:
                event = self.events.get_nowait()
                if event[0] == 'progress':
                    _, done, total, name = event
                    self.bar.configure(maximum=max(total, 1), value=done)
                    self.heading.set(f'Exporting {done} of {total}…' if self.kind != TEXTURES else f'Reading texture file {done} of {total}…')
                    self.current.set(name)
                elif event[0] == 'done':
                    self.result = event[1];self._finish(summary(self.kind, event[1], self.folder));finished = True
                else:
                    self.result = {'error': event[1]};self._finish(f'The export failed: {event[1]}');finished = True
        except queue.Empty:
            pass
        if not finished:self.window.after(50, self._poll)

    def _finish(self, text):
        result = self.result or {}
        self.heading.set('Failed.' if 'error' in result else 'Cancelled.' if result.get('cancelled') else
                         'Finished with errors.' if result.get('failed') else 'Finished.')
        self.current.set('')
        if self.result and 'total' in self.result and not self.result.get('cancelled'):
            self.bar.configure(maximum=max(self.result['total'], 1), value=self.result['total'])
        self.result_text.set(text)
        self.result_label.pack(anchor='w', pady=(10, 0), before=self.cancel_button.master)
        self.cancel_button.pack_forget()
        self.ok_button.pack(side='right')
        self.window.bind('<Return>', lambda _: self.close())
        self.window.bind('<Escape>', lambda _: self.close())

    def close_request(self):
        """The window's close box: Cancel while running (the window stays to show what was written), else OK."""
        if self.result is None:
            self.cancel.set()
        else:
            self.close()

    def close(self):
        if self.window.winfo_exists():self.window.destroy()
        if self.on_close:self.on_close(self.result)
