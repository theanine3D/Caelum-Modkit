"""Card artwork (Cards tab 2D view and card art replacement), from the game's card texture loader.

Where the pictures are (PAL; the single PAL codebase runs every disc):
- A card picture is a card sprite of a kind (1-9) and an id: PSO3_BattleRes_GetSpriteUV 80226004 (port
  port_BattleRes_GetSpriteUV, render/sprite.c) takes texture `id - 1` of group `kind - 1`
  (PSO3_CardModTex_GetTexture 802272B0 -> PSO3_TCardModTex_GetTexIndexForGroup 8022763C, port cardhud.c: index +
  GAME_CARD_TEX_GROUP_BASE[group], u32[9] at 0x804773D8 = 0xD5A, 0x106A, 0, ...). PSO3_TCardTexLoad_Request 80227D94
  (port port_ui48_80227D94) loads that number (below 0x137A) as a member of cardtex_full.afs, a PRS-compressed GVM
  (DecodeAndUpload 80227C04, port port_ui20_80227C04); the compressed member must fit the loader's 0x9800-byte buffer
  (TCardTexLoad_Ctor 80228170).
- The id is the card id. A sprite trace of the Browse Card menu (play_1108_022927.q1, PSO_CARD_ART_TRACE) shows, for
  Slicer (card 11): kind 1 id 11 and kind 5 ids 141-144; Akiko's Frying Pan (19) is tiles 172-175. So for card c:
    full art   kind 1: member 0xD5A + c - 1, 256x256 texture, picture the top-left 184x145 (sprite record
                       GAME_CARD_TEX_TABLE 0x80477620 -> 0x80477520: u1 183, v1 144 over a texture size of 255, so
                       the UVs reach 183/255 x 256 = 183.7 and 144.6 texels; 184x145 holds every texel drawn);
    thumbnail  kind 2: member 0x106A + c - 1, 64x64 texture, picture the top-left 58x43 (record 0x80477540: u1 58,
                       v1 43 over 64);
    big art    kind 5: members 4 * (c + 24) + 0..3, four 256x256 tiles drawn 2x2 (top-left, top-right, bottom-left,
                       bottom-right; record 0x804775A0 0..255), picture the top 512x400 of the 512x512 square
                       (the Browse Card view). Story Character cards have 64x64 placeholder tiles there: no big art.
    large picture (the 24 Story Character cards only): the deck editor's character select screen draws the selected
                       character's picture from four 256x256 tiles, members 0..95 of the archive, picked by the
                       character's place in that screen's list: PSO3_TCDeckEdit_SubMenu_SelectChara_Render 802883F0
                       binds tile k to member [0x8041DDB8 + 16 * list index + 4 * k]; the list's card ids are the s16
                       table 0x804245F0 (SC_LARGE below is both tables joined). The whole 512x512 square is shown, with
                       transparency around the figure. It is a picture of its own (the full body), not a larger
                       version of the card picture, so it is never made from the card picture or the other way round.
- Some cards share one picture byte for byte (PAL: 48 full-art pictures are the same placeholder, 677 / 694 share one).
- The rest of each texture is never drawn: mostly black, though some stock textures hold stray pixels there (PAL: 42
  full arts and 96 big arts have content past the shown area, temp/card_crop_1111/measure.py), so the crop is the
  game's rectangle, not where the picture appears to end.

Export and import use the shown part: Export Card Art PNG writes each version cropped to PICTURE (big art 512x400,
full art 184x145, thumbnail 58x43; 2x / 4x of that for a sharper replacement), and Import takes those sizes back
unstretched, putting the black padding back (compose). The card's largest version (big art, else the full art: Story
Characters have no big art) is the master picture: its shown size makes every version; the shown size of a smaller
version replaces only that version.

Replacing art: an edit is a PNG of each changed texture (a big-art edit is four tile PNGs), never written into
cardtex_full.afs (73,711,616 bytes, above the Modkit's 64 MiB budget, so it is read by range from the disc). The
modpack carries them as texture-pack replacements "texturepack/tex1_<w>x<h>_<hash>_14.png" (textures.replacement_name
of the stock GVM), which the runtime swaps in when the game uploads that texture (aurora texture_replacement, matched
by content, so any disc region). Replacements may be 1x, 2x or 4x the texture size for sharper art. A slot whose stock
texture other slots draw too (own_member: the free numbers new cards use share the placeholder with 100 full-art / 200
thumbnail slots) gets its own member file instead, caelum_cardtex_<member>.gvm (the stock GVM with the picture as
CMPR, PRS-compressed within 0x9800 bytes), which Caelum serves for that member (runtime host.c cardtex_member_file,
ADXF_OpenAfs partition 0xB3), plus a texture-pack PNG named from the new texture when the picture is sharper. The project keeps a small manifest {member: PNG object} as the edit of the
cardtex_full.afs asset (never the 73 MB file), so Undo, Redo and Save work as for every other edit.
"""
import struct
import threading
from pathlib import Path

from .formats import FormatError, prs_decode

ARCHIVE = 'cardtex_full.afs'
MEMBERS = 0x137A               # TCardTexLoad_Request accepts numbers below this
MAX_CARD = 0x30C               # card ids the texture manager accepts (cardhud.c: card < 0x30C)
FULL, THUMB, BIG, LARGE = 0, 1, 2, 3
VERSIONS = (BIG, FULL, THUMB)                  # the versions of one card picture (the largest makes the others)
ALL_VERSIONS = (LARGE, BIG, FULL, THUMB)       # with the Story Characters' large picture, a picture of its own
TILED = (BIG, LARGE)                           # drawn from four 256x256 tiles
LABEL = {FULL: 'full art', THUMB: 'thumbnail', BIG: 'big art', LARGE: 'large picture'}
GROUP_BASE = {FULL: 0xD5A, THUMB: 0x106A}     # GAME_CARD_TEX_GROUP_BASE[0..1], 0x804773D8
BIG_BASE = 4 * 24                              # big art tiles: 4 * (card + 24) + tile
TILE = 256
TEXTURE = {FULL: 256, THUMB: 64, BIG: 512, LARGE: 512}     # BIG / LARGE: the 2x2 tile square
PICTURE = {FULL: (184, 145), THUMB: (58, 43), BIG: (512, 400), LARGE: (512, 512)}   # the shown part of each texture (see above)
# Story Character card -> the first of its four large-picture tiles (deck editor; DOL tables 0x804245F0 + 0x8041DDB8)
SC_LARGE = {0x004: 44, 0x002: 32, 0x003: 0, 0x006: 12, 0x112: 20, 0x113: 8, 0x111: 40, 0x001: 4, 0x005: 16, 0x110: 24,
            0x114: 36, 0x115: 28, 0x008: 64, 0x007: 60, 0x116: 80, 0x11E: 84, 0x11D: 56, 0x118: 72, 0x11C: 52, 0x119: 88,
            0x117: 76, 0x11B: 92, 0x11A: 68, 0x11F: 48}
SC_LARGE_CARD = {first // 4: card for card, first in SC_LARGE.items()}
MAX_SCALE = 4
COMPRESSED_LIMIT = 0x9800
GLOBAL_INDEX_BASE = 0x43410000   # member files' own texture global indices: base | member (member_file)


def size_note(report=None, card=None):
    """A few lines for the art import: the size Export Card Art PNG writes for the card's largest version (the size
    to paint at), the sharper sizes it takes, and what the other versions show."""
    top = largest(report, card) if report is not None and card is not None else BIG
    w, h = PICTURE[top];limit = 2 if top == BIG else MAX_SCALE
    sharper = [f'{k * w} x {k * h}' for k in (2, 4) if k <= limit]
    others = [f'{LABEL[v]} ({PICTURE[v][0]} x {PICTURE[v][1]})' for v in (FULL, THUMB) if v != top]
    where = 'the big art (Browse Card view)' if top == BIG else 'the full art (this card has no big art)'
    return (f'The largest picture the game shows for this card is {where}: {w} x {h} pixels, the size Export Card Art '
            'PNG writes (the unused black part of the texture is left out and put back on import). '
            f'{" or ".join(sharper)} {"gives" if len(sharper) == 1 else "give"} sharper art in Caelum. The '
            f'{" and the ".join(others)} {"is" if len(others) == 1 else "are"} made from the same picture. Other sizes '
            'work too: the picture is stretched to fit.')

_tables = {}
_shared = {}
_versions = {}
_archives = {}
_lock = threading.Lock()


def archive(report):
    # Cached per asset list (kept referenced, so its id stays unique): sharing() reads thousands of members, and the
    # linear scan per read made Build Modpack take ~20 s per new-card picture (0.7.16).
    assets = report['assets']
    with _lock:
        hit = _archives.get(id(assets))
        if hit is not None and hit[0] is assets:
            return hit[1]
    found = next((a for a in assets if is_archive(a)), None)
    with _lock:
        if len(_archives) > 16:_archives.clear()
        _archives[id(assets)] = (assets, found)
    return found


def is_archive(asset):
    return asset is not None and asset['depth'] == 0 and asset['name'].rsplit('/', 1)[-1].lower() == ARCHIVE


def _table(report):
    """(disc session, archive offset, member table) of the open disc's cardtex_full.afs."""
    from .asset_service import service, source_stamp
    asset = archive(report)
    if asset is None:raise FormatError('This disc has no cardtex_full.afs')
    path = Path(report['source']).resolve();stamp = source_stamp(path)
    key = (str(path), stamp, asset['sha256'])
    with _lock:
        if key in _tables:
            table, base = _tables[key]
            return service.session(path, stamp), base, table
        disc = service.session(path, stamp)
        base = asset['locator'][0]['offset']
        head = disc.read(base, 8)
        if head[:4] != b'AFS\0':raise FormatError('cardtex_full.afs is not an AFS archive')
        count = struct.unpack_from('<I', head, 4)[0]
        if count < MEMBERS:raise FormatError(f'cardtex_full.afs has {count} members; the game reads up to {MEMBERS}')
        table = disc.read(base + 8, 8 * count)
        _tables[key] = (table, base)
        return disc, base, table


def members(card, version=FULL):
    """Member numbers of a card's picture: one for the full art / thumbnail, four tiles for the big art."""
    card = int(card)
    if not 1 <= card <= MAX_CARD:raise FormatError(f'No card artwork slot for card {card}')
    if version == BIG:
        return [BIG_BASE + 4 * card + tile for tile in range(4)]
    if version == LARGE:
        if card not in SC_LARGE:raise FormatError(f'Card {card} has no large picture: only the 24 Story Character cards have one')
        return [SC_LARGE[card] + tile for tile in range(4)]
    if version not in GROUP_BASE:raise FormatError('Unknown card art version')
    return [GROUP_BASE[version] + card - 1]


def member_index(card, version=FULL):
    """The member of the full art or thumbnail."""
    if version in TILED:raise FormatError(f'The {LABEL[version]} has four members; use members()')
    return members(card, version)[0]


def new_story_large(card, picture):
    """{member: PNG bytes} of a NEW Story Character card's Large Portrait: Caelum draws it from the card's own
    big-art slot, members 4 * (card + 24) + 0..3 (runtime/story_char.h sc_list_tile), which hold placeholders on the
    disc, so the pack ships each as its own member file."""
    import io
    texture = compose(picture, LARGE)
    side = texture.width // 2
    out = {}
    for t in range(4):
        buffer = io.BytesIO()
        texture.crop(((t % 2) * side, (t // 2) * side, (t % 2 + 1) * side, (t // 2 + 1) * side)).save(buffer, format='PNG')
        out[BIG_BASE + 4 * int(card) + t] = buffer.getvalue()
    return out


def new_story_large_image(project, card):
    """A new Story Character card's Large Portrait as the project has it (its four tiles put together), or None when
    it has none yet."""
    from PIL import Image
    edits = manifest(project)
    numbers = [BIG_BASE + 4 * int(card) + t for t in range(4)]
    if not any(m in edits for m in numbers):return None
    parts = [_png_image(project, edits[m]) if m in edits else None for m in numbers]
    side = max(p.width for p in parts if p is not None)
    parts = [Image.new('RGBA', (side, side), (0, 0, 0, 0)) if p is None else
             p if p.width == side else p.resize((side, side), getattr(Image, 'Resampling', Image).LANCZOS) for p in parts]
    return _assemble(parts)


def version_of(member):
    if member >= GROUP_BASE[THUMB]:return THUMB
    if member >= GROUP_BASE[FULL]:return FULL
    return BIG if member >= BIG_BASE else LARGE


def card_of(member):
    version = version_of(member)
    if version == LARGE:return SC_LARGE_CARD[member // 4]
    return member - GROUP_BASE[version] + 1 if version != BIG else (member - BIG_BASE) // 4


def read_member(report, index):
    """The decoded GVM of one member."""
    return _member(*_table(report), index)


def _member(disc, base, table, index):
    """read_member with the archive's (disc session, offset, member table) already looked up: one _table call (path
    resolve, file stat) for a whole scan instead of one per member."""
    offset, size = struct.unpack_from('<II', table, 8 * index)
    if not size:raise FormatError(f'Member {index} of {ARCHIVE} is empty')
    data, _ = prs_decode(disc.read(base + offset, size))
    if data[:4] not in (b'GVMH', b'GCIX', b'GVRT'):raise FormatError(f'Member {index} is not a texture')
    return data


def gvm(report, card, version=FULL):
    """The decoded GVM of a card's full art or thumbnail and its member number."""
    index = member_index(card, version)
    return read_member(report, index), index


def _dimensions(data):
    at = data.find(b'GVRT')
    return struct.unpack_from('>HH', data, at + 12) if at >= 0 else (0, 0)


def has_version(report, card, version):
    """False for the big art of cards whose tiles are 64x64 placeholders (Story Characters). Cached per disc: stock
    data only (drawn_sharing asks it for each of ~300 placeholder slots per picture)."""
    asset = archive(report)
    key = (report.get('source'), asset['sha256'] if asset else None, int(card), version)
    with _lock:
        if key in _versions:return _versions[key]
    try:
        table = _table(report)
        result = all(_dimensions(_member(*table, m)) == ((TILE, TILE) if version in TILED else (TEXTURE[version],) * 2)
                     for m in members(card, version))
    except FormatError:
        result = False
    with _lock:
        _versions[key] = result
    return result


def versions(report, card):
    """The versions the card has, largest first."""
    return [v for v in VERSIONS if has_version(report, card, v)]


def largest(report, card):
    """The card's largest version: the big art, else (Story Characters, placeholder tiles) the full art."""
    found = versions(report, card)
    return found[0] if found else FULL


def _decode(data):
    from .textures import image as decode
    return decode(data, 0).convert('RGBA')


def _assemble(tiles):
    """The 2x2 big-art square from four tile images (each scaled alike)."""
    from PIL import Image
    side = tiles[0].width
    square = Image.new('RGBA', (2 * side, 2 * side))
    for t, tile in enumerate(tiles):square.paste(tile, ((t % 2) * side, (t // 2) * side))
    return square


def image(report, card, version=FULL):
    """(PIL image of the whole texture (the big art: its 512x512 square), [member numbers])."""
    numbers = members(card, version)
    if version in TILED:
        if not has_version(report, card, version):raise FormatError(f'Card {card} has no {LABEL[version]} (placeholder tiles)')
        return _assemble([_decode(read_member(report, m)) for m in numbers]), numbers
    return _decode(read_member(report, numbers[0])), numbers


def cropped(picture, version=None):
    """The part the game shows: the picture rectangle of a version (scaled with the texture), or else the texture
    without its black right/bottom padding."""
    if version is not None:
        scale = max(1, picture.width // TEXTURE[version]);w, h = PICTURE[version]
        return picture.crop((0, 0, w * scale, h * scale))
    box = picture.convert('RGB').getbbox()
    if not box:return picture
    return picture.crop((0, 0, box[2], box[3]))


# ---- replacement art (texture-pack PNGs; the project keeps a manifest under the archive's asset) ----

def manifest(project):
    """{member number: PNG object digest} of the project's current card art edits."""
    import json
    if project is None:return {}
    asset = archive(project.report)
    if asset is None or str(asset['id']) not in project.edits:return {}
    data = json.loads(project.object(project.edits[str(asset['id'])]).decode('utf-8'))
    if data.get('schema') != 2 or not isinstance(data.get('members'), dict):raise FormatError('Invalid card art manifest')
    return {int(k): v for k, v in data['members'].items()}


def _png_image(project, digest):
    import io
    from PIL import Image
    return Image.open(io.BytesIO(project.object(digest))).convert('RGBA')


def current_image(report, project, card, version=FULL):
    """(image, [members], edited) as the modpack would show it: edited members from the project, the rest from the
    disc (a big art with some tiles edited mixes both, each tile scaled to the largest)."""
    numbers = members(card, version)
    edits = manifest(project)
    if not any(m in edits for m in numbers):
        picture, _ = image(report, card, version)
        return picture, numbers, False
    parts = [_png_image(project, edits[m]) if m in edits else _decode(read_member(report, m)) for m in numbers]
    if version not in TILED:return parts[0], numbers, True
    side = max(p.width for p in parts)
    from PIL import Image
    parts = [p if p.width == side else p.resize((side, side), getattr(Image, 'Resampling', Image).LANCZOS) for p in parts]
    return _assemble(parts), numbers, True


def compose(picture, version):
    """The whole replacement texture for a picture: a texture-size image (or 2x / 4x of it) is used as it is; anything
    else is stretched into the shown rectangle, black elsewhere, at the smallest scale that keeps its detail (up to 4x;
    the big art up to 2x, its tiles then 512x512)."""
    from PIL import Image
    picture = picture.convert('RGBA');size = TEXTURE[version];w, h = PICTURE[version]
    limit = 2 if version in TILED else MAX_SCALE
    for scale in (1, 2, 4):
        if scale <= limit and picture.size == (size * scale, size * scale):return picture
    scale = 1
    while scale < limit and (picture.width > w * scale or picture.height > h * scale):scale *= 2
    # (the large picture fills its square and is drawn with its transparency: nothing black is added around it)
    canvas = Image.new('RGBA', (size * scale, size * scale), (0, 0, 0, 0) if version == LARGE else (0, 0, 0, 255))
    canvas.paste(picture.resize((w * scale, h * scale), getattr(Image, 'Resampling', Image).LANCZOS), (0, 0))
    return canvas


def split(card, version, texture):
    """{member: PNG bytes} of a composed texture (the big art cut into its four tiles)."""
    import io
    def png(img):
        buffer = io.BytesIO();img.save(buffer, format='PNG');return buffer.getvalue()
    numbers = members(card, version)
    if version not in TILED:return {numbers[0]: png(texture)}
    side = texture.width // 2
    return {m: png(texture.crop(((t % 2) * side, (t // 2) * side, (t % 2 + 1) * side, (t // 2 + 1) * side)))
            for t, m in enumerate(numbers)}


def shown_version(picture_size):
    """The version whose shown part (PICTURE, at 1x, 2x or 4x; the big art 1x or 2x) is this size, else None."""
    for version in VERSIONS:
        w, h = PICTURE[version]
        if any(picture_size == (k * w, k * h) for k in (1, 2, 4) if k <= (2 if version == BIG else MAX_SCALE)):
            return version
    return None


def versions_for(picture_size, available=None):
    """Which versions an imported picture replaces (None: every version the card has, made from it).
    A whole texture (64x64, 256x256, 512x512) replaces only that version, as before. A cropped export (the shown part,
    PICTURE, or 2x / 4x of it) of the card's largest version makes every version; of a smaller version, only that one.
    available: the card's versions, largest first (versions()); without it every version is taken as present."""
    for version, size in ((THUMB, 64), (FULL, 256), (BIG, 512)):
        # (a card without that version, such as a Story Character's 512x512 card picture: every version is made from it)
        if picture_size == (size, size):return (version,) if available is None or version in available else None
    version = shown_version(picture_size)
    top = (available or VERSIONS)[0]
    if version is None or version == top:return None
    return (version,)


def plan(report, project, card, picture, versions=None):
    """{member: PNG bytes} for a new picture of a card: every version it has (big art, full art, thumbnail), each
    made from the picture, or only `versions`."""
    # A Story Character's large picture is replaced only when the caller names it (versions=[LARGE]): a card picture
    # may be 512x512 or 1024x1024 too, so the size never decides (user 2026-11-20; the Cards tab asks which picture).
    if versions is None:versions = [v for v in VERSIONS if has_version(report, card, v)]
    if not versions:raise FormatError(f'Card {card} has no artwork slot on this disc')
    out = {}
    for version in versions:
        if not has_version(report, card, version):raise FormatError(f'Card {card} has no {LABEL[version]}')
        out.update(split(card, version, compose(picture, version)))
    return out


def _write(project, numbers):
    import json
    asset = archive(project.report)
    if asset is None:raise FormatError('This disc has no cardtex_full.afs')
    changes = dict(project.edits)
    if numbers:
        blob = json.dumps({'schema': 2, 'members': {str(k): v for k, v in sorted(numbers.items())}}, sort_keys=True).encode('utf-8')
        changes[str(asset['id'])] = project.store(blob)
    else:
        changes.pop(str(asset['id']), None)
    project.change(changes)


def texture_key(data):
    """What a texture-pack replacement matches: the texture data (from the GVRT chunk on), not the GVM header/names."""
    import hashlib
    at = data.find(b'GVRT')
    return hashlib.sha256(data[at if at >= 0 else 0:]).hexdigest()


def sharing(report):
    """{member: [members with byte-identical stock texture data]} over every version of every card number the texture
    manager takes (1..MAX_CARD: the card table's cards and the free numbers new cards use; cached). The free numbers'
    slots hold the "C.A.R.D Revolution" placeholder, the same texture as 100 full-art / 200 thumbnail slots (stock
    cards among them: P-Blade+, Assassin+, Castor, Pollux, 716-739), so a texture-pack picture for one of them shows on
    all of them."""
    asset = archive(report)
    key = (report.get('source'), asset['sha256'] if asset else None)
    with _lock:
        if key in _shared:return _shared[key]
    by_key = {}
    try:
        table = _table(report)
    except FormatError:   # no usable archive: no sharing (as when every member read failed)
        table = None
    for card in range(1, MAX_CARD + 1 if table else 1):
        for version in _slots(card):
            for m in members(card, version):
                try:
                    by_key.setdefault(texture_key(_member(*table, m)), []).append(m)
                except FormatError:
                    pass
    result = {m: group for group in by_key.values() for m in group}
    with _lock:
        _shared[key] = result
    return result


def drawn_sharing(report, member):
    """The members holding the same stock texture as `member` that the game draws (sharing() less the big-art
    placeholder tiles of cards without big art, never drawn)."""
    return [m for m in sharing(report).get(member, []) if version_of(m) not in TILED or has_version(report, card_of(m), version_of(m))]


def shared_cards(report, card, version=FULL):
    """Other card ids showing one of this version's textures (the same picture in the game files)."""
    own = set(members(card, version))
    found = set()
    for m in own:
        found |= {card_of(o) for o in drawn_sharing(report, m) if o not in own}
    found.discard(int(card))
    return sorted(found)


def own_member(report, member):
    """True when the slot's stock texture is drawn by another slot too (the free numbers new cards use share the
    placeholder with 100 full-art / 200 thumbnail slots; a few stock cards share a picture). A texture-pack PNG matched
    to that content would change every one of them, so such a slot ships its own member file instead
    (caelum_cardtex_<member>.gvm, served by Caelum's ADXF_OpenAfs, runtime host.c cardtex_member_file)."""
    return any(m != member for m in drawn_sharing(report, member))


def member_name(member):
    return 'caelum_cardtex_%04d.gvm' % member


def member_file(report, member, png):
    """(PRS-compressed GVM for the pack, its decoded GVM): the stock member with its texture replaced by the picture
    (scaled to the texture size, CMPR like the stock card art), within the loader's 0x9800-byte buffer."""
    import io
    import struct
    from PIL import Image
    from prs_encode import compress
    from .textures import codec
    stock = read_member(report, member)
    size = TEXTURE[version_of(member)] if version_of(member) not in TILED else TILE
    if version_of(member) in TILED and _dimensions(stock) != (TILE, TILE):
        # A tile slot that holds a 64x64 placeholder on the disc (a new Story Character's Large Portrait uses its
        # card's big-art slot, new_story_large): the file is laid out like a stock 256x256 portrait tile instead
        # (member 0, the first tile of a stock Story Character's large picture: CMPR, same header flags).
        stock = read_member(report, 0)
        if _dimensions(stock) != (TILE, TILE):raise FormatError('The disc has no 256x256 portrait tile to lay the new one out by')
    picture = Image.open(io.BytesIO(png)).convert('RGBA')
    if picture.size != (size, size):
        picture = picture.resize((size, size), getattr(Image, 'Resampling', Image).LANCZOS)
    # The placeholder slots (free numbers, PAL 4157-...) carry GVR data flag 0x08 on a CMPR texture of the plain CMPR
    # size (32,864-byte GVM like every full art: no palette data follows); the CMPR encoder only takes flag 0, so it
    # encodes with the flag cleared, and only the encoded texels (after the 16-byte GVRT header) replace the stock
    # ones: every header byte stays the disc's (the GVMH entry keeps a copy of the flags too).
    at = stock.find(b'GVRT')
    if at < 0:raise FormatError(f'Card art member {member} has no GVRT texture')
    plain = stock[:at + 10] + b'\0' + stock[at + 11:]
    encoded = codec(plain, 0, struct.pack('<II', size, size) + picture.tobytes(), command='replace-cmpr')
    if len(encoded) != len(stock) or encoded.find(b'GVRT') != at:
        raise FormatError(f'Card art member {member}: the encoded texture does not fit the stock layout')
    gvm = stock[:at + 16] + encoded[at + 16:]
    # Its own global index (GVMH entry +0x22, file offset 0x2E). Slots that share a picture share the index too (PAL:
    # every placeholder full art 0x19CD2, thumbnail 0x1A0BA), and the texture upload reuses an image already loaded
    # under the same index (PSO3_Gvr_UploadToGX 8038C7E0 -> 0x803884C0 "shares the previous entry's image", port
    # render/ninja_state.c): two new cards on screen showed the first one's picture (2026-11-11). 0x4341xxxx ("CA")
    # lies far from the disc's card art indices (0x19xxx-0x1Axxx).
    if struct.unpack_from('>H', gvm, 0x0A)[0] != 1:raise FormatError(f'Card art member {member} is not a one-texture GVM')
    gvm = gvm[:0x2E] + struct.pack('>I', GLOBAL_INDEX_BASE | member) + gvm[0x32:]
    packed = bytes(compress(gvm))
    if len(packed) > COMPRESSED_LIMIT:
        raise FormatError(f'Card art member {member}: {len(packed)} bytes compressed, above the game\'s {COMPRESSED_LIMIT}')
    return packed, gvm


def card_label(project, card):
    """'card 740 (NewSlay, new card)' / 'card 11 (Slicer)'."""
    from . import card_models, new_cards
    name = card_models.card_names(project.report).get(card)
    if name:
        return f'card {card} ({name[0]})'
    try:
        new = next((c for c in new_cards.load(project) if c.get('id') == card), None)
    except Exception:
        new = None
    return f'card {card} ({new.get("name_en") or "unnamed"}, new card)' if new else f'card {card}'


def apply(project, pngs):
    """Store new card art (from plan) as one Undo step. Each card slot keeps its own picture, also where several
    slots hold the same stock texture (pack_outputs gives those their own member files)."""
    for index, data in pngs.items():
        if not 0 <= index < MEMBERS:raise FormatError('Invalid card art member')
        if len(data) > 64 << 20:raise FormatError('Card art PNG too large')
    numbers = manifest(project)
    for index, data in pngs.items():
        numbers[index] = project.store(data)
    _write(project, numbers)


def _slots(card):
    """Every picture slot of a card: its versions, and for a Story Character card its large picture."""
    return ALL_VERSIONS if int(card) in SC_LARGE else VERSIONS


def edited_versions(project, card):
    edits = manifest(project)
    return [v for v in _slots(card) if any(m in edits for m in members(card, v))]


def restore(project, card):
    """Put every version of a card's art back to the disc's (one Undo step); False when nothing was replaced."""
    numbers = manifest(project)
    own = {m for v in _slots(card) for m in members(card, v)}
    if not own & set(numbers):return False
    _write(project, {k: v for k, v in numbers.items() if k not in own})
    return True


def pack_outputs(project, progress=None):
    """[(zip entry, bytes, stock member)] of the project's card art. A slot with its own stock texture: a texture-pack
    PNG named from that texture (content-matched, works on any Caelum). A slot whose stock texture other slots draw
    too (own_member): its member file caelum_cardtex_<member>.gvm (Caelum 2026-11-11 or newer), plus a texture-pack PNG
    named from the new member's texture when the picture is sharper than the texture. Raises FormatError naming the
    cards when two pictures would need the same texture-pack file. progress(done, total, label) before each picture."""
    from .textures import replacement_name
    out, names = [], {}
    report = project.report
    edits = sorted(manifest(project).items())
    for number, (index, digest) in enumerate(edits):
        if progress is not None:
            progress(number, len(edits), f'card {card_of(index)} {LABEL[version_of(index)]}')
        png = project.object(digest)
        if own_member(report, index):
            packed, gvm = member_file(report, index, png)
            out.append((member_name(index), packed, index))
            from PIL import Image
            import io
            size = TEXTURE[version_of(index)] if version_of(index) not in TILED else TILE
            with Image.open(io.BytesIO(png)) as picture:
                sharper = picture.width > size
            if not sharper:
                continue
            name = 'texturepack/' + replacement_name(gvm, 0)
        else:
            name = 'texturepack/' + replacement_name(read_member(report, index), 0)
        if name in names and names[name][1] != png:
            other = names[name][0]
            raise FormatError(
                f'{card_label(project, card_of(other))} {LABEL[version_of(other)]} and {card_label(project, card_of(index))} '
                f'{LABEL[version_of(index)]} have different pictures that would replace the same texture ({name}). On the '
                'Cards tab, use Restore Card Art (Import row) on one of them, or give both the same picture.')
        names[name] = (index, png)
        out.append((name, png, index))
    return out
