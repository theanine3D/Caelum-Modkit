"""AE packages (.pae): the game's 2D animation packages - menu screens and the character episodes' manga pictures.

Layout, from the ported loader (caelum/port/ui/ae.c: PSO3_AePackage_Parse 8024FEE0, PSO3_AeTexTable_Relocate
8024FDD0, PSO3_AeAnim_Relocate 8024FE0C, PSO3_AePackage_LoadFile 80250008; the file name is "%s.pae", PSO3_AePackage_Ctor
80250130):

    header (0x20 bytes, big-endian)
      +0x02 u16  flags: bit 0 = the body is PRS-compressed
      +0x04 u32  body size (decompressed)
      +0x0C u32  animation block offset   +0x10 u32 its size
      +0x14 u32  texture table offset     +0x18 u32 its size
      +0x1C u32  GVM offset (the textures, uploaded by Gvr_UploadToGX with the texture table)
    body: at +0x20 (PRS-compressed when flags bit 0), offsets relative to the body's start

    texture table: u32 entry-array offset, u32 count; count entries of 0xC bytes {u32 name offset, two words the
      loader fills in}; the offsets are relative to the table. Entry n names the GVM's texture n (ev_in07_01, ...).
    animation block: u32 offset of the sprite table, u32 offset of the element table (relative to the block); the
      elements are 0x3C bytes in groups ended by a zero halfword, two in a row end the table, words +0x20..+0x38 are
      pointers (relocated).

The character episodes' manga panels (Scenario/<character>NN.pae, loaded with illust_demo.pae) are the GVM's
textures: replacing a texture with one of the same size and format changes the panel; the animation (where and when
each piece shows) stays. formats.pae_payload hands the GVM to the texture pipeline; Project.wrap writes it back
(same size).
"""
import struct

from .formats import FormatError, prs_decode

HEADER = 0x20


def parse(data):
    """{'flags', 'size', 'anim': (offset, size), 'table': (offset, size), 'gvm': offset, 'names': [...],
    'elements': count} of a .pae file."""
    data = bytes(data)
    if len(data) < HEADER:
        raise FormatError('Truncated AE package header')
    flags, size = int.from_bytes(data[2:4], 'big'), int.from_bytes(data[4:8], 'big')
    ao, az, to, tz, go = struct.unpack_from('>5I', data, 12)
    body = prs_decode(data, HEADER)[0] if flags & 1 else data[HEADER:]
    body = body[:size]
    if len(body) < size or max(ao + az, to + tz) > size or go >= size or body[go:go + 4] != b'GVMH':
        raise FormatError('AE package offsets do not fit its body')
    table = body[to:to + tz]
    names = []
    if tz >= 8:
        array, count = struct.unpack_from('>2I', table, 0)
        for n in range(count):
            if array + 12 * n + 4 > len(table):
                raise FormatError('AE texture table is truncated')
            name_at = struct.unpack_from('>I', table, array + 12 * n)[0]
            end = table.find(b'\0', name_at)
            names.append(table[name_at:end if end >= 0 else len(table)].decode('ascii', 'replace'))
    elements = 0
    if az >= 8:   # count the 0x3C-byte elements (AeAnim_Relocate's walk)
        block = body[ao:ao + az]
        p = struct.unpack_from('>I', block, 4)[0]
        while p + 2 <= len(block) and struct.unpack_from('>H', block, p)[0]:
            while p + 2 <= len(block) and struct.unpack_from('>H', block, p)[0]:
                elements += 1;p += 0x3C
            p += 0x3C
    return {'flags': flags, 'size': size, 'anim': (ao, az), 'table': (to, tz), 'gvm': go, 'names': names, 'elements': elements}


def is_episode(asset):
    """A character episode's picture package (Scenario/<character>NN.pae)."""
    name = asset['name'].replace('\\', '/').lower()
    return name.startswith('scenario/') and name.endswith('.pae')


def picture_assets(report, asset_id):
    """The GVM textures of a .pae asset (the catalog's child <name>.pae.textures.gvm and its textures), in order."""
    assets = report['assets']
    gvm = next((a for a in assets if a.get('parent') == asset_id and a['kind'] == 'GVM texture bank'), None)
    if gvm is None:
        return []
    return [a for a in assets if a.get('parent') == gvm['id'] and a['kind'] == 'GX texture/palette']


def package_of(report, asset):
    """The .pae asset a texture belongs to (texture -> GVM -> .pae), or None."""
    assets = report['assets']
    gvm = assets[asset['parent']] if asset.get('parent') is not None else None
    if gvm is None or gvm['kind'] != 'GVM texture bank' or gvm.get('parent') is None:
        return None
    package = assets[gvm['parent']]
    return package if package['kind'] == 'PAE 2D package' else None


def _bank(report, project, asset_id):
    """(GVM asset id, its current bytes) of a .pae asset."""
    from .catalog import resolve
    gvm = next((a for a in report['assets'] if a.get('parent') == asset_id and a['kind'] == 'GVM texture bank'), None)
    if gvm is None:
        raise FormatError('This AE package has no textures')
    data = project.bank_bytes(gvm['id']) if project is not None else bytes(resolve(report, gvm['id']))
    return gvm['id'], data


def names_of(report, project, asset_id):
    """The picture names of a .pae asset (its texture table), falling back to texture_NNNN."""
    from .catalog import resolve
    pictures = picture_assets(report, asset_id)
    try:
        names = parse(resolve(report, asset_id))['names']
    except FormatError:
        names = []
    return [names[i] if i < len(names) and names[i] else f'texture_{i:04d}' for i in range(len(pictures))]


def export_pictures(report, project, asset_id, folder):
    """Every picture of the package as <name>.png in `folder` (the project's version). Existing files are not
    replaced: the call refuses before writing anything. Returns the written paths."""
    from pathlib import Path
    from .textures import image
    folder = Path(folder)
    _, bank = _bank(report, project, asset_id)
    names = names_of(report, project, asset_id)
    paths = [folder / f'{name}.png' for name in names]
    taken = [p.name for p in paths if p.exists()]
    if taken:
        raise FormatError(f'These files already exist in that folder: {", ".join(taken[:6])}{"…" if len(taken) > 6 else ""}')
    folder.mkdir(parents=True, exist_ok=True)
    for index, path in enumerate(paths):
        with path.open('xb') as output:
            image(bank, index).save(output, format='PNG')
    return paths


def import_pictures(project, asset_id, folder):
    """Replace the pictures that have a <name>.png in `folder` (same size as the picture), as one Undo step.
    Returns the names replaced; pictures without a file stay as they are."""
    from pathlib import Path
    from .textures import import_png
    report = project.report
    bank_id, current = _bank(report, project, asset_id)
    project.baseline(bank_id)
    updated, done = current, []
    for index, name in enumerate(names_of(report, project, asset_id)):
        path = Path(folder) / f'{name}.png'
        if path.is_file():
            try:
                changed = import_png(updated, index, path)
            except FormatError as error:
                raise FormatError(f'{name}.png: {error}') from None
            if changed != updated:
                updated = changed;done.append(name)
    if updated != current:
        changes = dict(project.edits)
        changes[str(bank_id)] = project.store(updated)
        project.change(changes)
    return done
