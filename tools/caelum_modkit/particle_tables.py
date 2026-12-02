"""Particle effect tables (particleentry*.dat): read, edit and check the 0x98-byte records.

Where the layout comes from (the game's own code, PAL; ANALYSIS_PROGRESS.md Blocks 228, 229 and 237):
- PSO3_ParticleDefs_LoadBase 0x80035CE8 reads particleentry.dat into a 0x13000-byte buffer (512 records, ids
  0x000-0x1FF); PSO3_ParticleDefs_LoadArea 0x80035D3C reads particleentrya%02d.dat (per sub-scene) or
  particleentryacard.dat (battle stages) into a 0x2600-byte buffer (64 records, ids 0x200-0x23F). The record count is
  the file size / 0x98, so a file keeps its size here (the buffers are full).
- The developers' particle editor in the game (TParticleEditor, PSO3_TParticleEditor_UpdateInput 0x80037000 and its
  eleven field pages 0x800361EC-0x800366F4, labels drawn by PSO3_TParticleEditor_DrawParamLabels 0x80036C94) edits
  these records in place and saves them as the shipped files. Its field descriptors (0x804364B0..) give the screen row
  of each field, which matches it to its label, and the value range the editor allows (kept here as the hint).
- What the fields do comes from the element code, ported in caelum/port/render/particle.c and the element
  constructors (PSO3_ParticleElem{0,1,2}_Ctor / _Update / _Render, PSO3_TParticleCtrl_Update 0x80034C10).
- The texture field holds a GBIX global texture index of effect_nt.gvm: PSO3_TexList_LoadPvmFromEntry 0x80030EAC fills
  the 54-entry table 0x80497438 from that bank, and PSO3_ParticleTexId_Lookup 0x80030CB0 finds the record's value in it
  (no match: texture 0).
Bytes +0x78 (1.0 in the stock files) and +0x89..+0x97 are not read by the mapped code; they are kept as they are.
"""
import math
import re
import struct

from .formats import FormatError, ascii_fold

RECORD = 0x98
BASE_RECORDS, AREA_RECORDS = 512, 64          # the loaders' buffers: 0x13000 and 0x2600 bytes
MODES = ("Emit", "Spiral", "Vacuum")          # element classes 0 / 1 / 2 (the game editor's EMIT, SPAIRAL, VACUUM)
NAME_PATTERN = re.compile(r"particleentry(\d\d|a\d\d|a\d|acard)?\.dat")

# (key, offset, type, game editor label, name, group, what it does, editor range)
FIELDS = (
    ("spread_x", 0x18, "f", "POS X", "Spawn spread X", "Emission", "Particles appear within ± half this distance of the emitter (X).", (-99, 99)),
    ("spread_y", 0x1C, "f", "POS Y", "Spawn spread Y", "Emission", "The same for Y (with flag 'Fixed Y offset': a fixed height instead).", (-99, 99)),
    ("spread_z", 0x20, "f", "POS Z", "Spawn spread Z", "Emission", "The same for Z.", (-99, 99)),
    ("interval", 0x40, "f", "CR_RT", "Creation interval", "Emission", "0 = emit continuously at the creation rate each frame; otherwise the rate is modulated (sine) with this period.", (0, 99)),
    ("rate", 0x44, "f", "CREAT", "Creation rate", "Emission", "Particles created per frame (fractions add up over frames).", (0, 99)),
    ("size", 0x24, "f", "SCL", "Size", "Size", "Starting size of a particle.", (0, 99)),
    ("size_random", 0x28, "f", "+OFS", "Size random", "Size", "Up to this much is added to the starting size at random.", (0, 99)),
    ("size_multiplier", 0x2C, "f", "*MUL", "Size change per frame", "Size", "The size is multiplied by this every frame (1 = constant, below 1 shrinks).", (0, 99)),
    ("speed_x", 0x30, "f", "SPD X", "Speed X", "Motion", "Starting speed (first component); when both speeds and gravity are 0 the particle does not spin.", (-99, 99)),
    ("speed_y", 0x34, "f", "SPD Y", "Speed Y", "Motion", "Starting speed (second component).", (-99, 99)),
    ("speed_x_random", 0x38, "f", "SPXOF", "Speed X random", "Motion", "Random range added to speed X (Spiral uses option 5 instead).", (-99, 99)),
    ("speed_y_random", 0x3C, "f", "SPYOF", "Speed Y random", "Motion", "Random range added to speed Y (Spiral uses option 2 instead).", (-99, 99)),
    ("friction", 0x50, "f", "FRIC", "Speed kept per frame", "Motion", "The speed is multiplied by this every frame (1 = no slowdown).", (-99, 99)),
    ("gravity", 0x54, "f", "YACC", "Gravity", "Motion", "Added to the vertical speed every frame (negative falls).", (-99, 99)),
    ("lifetime", 0x48, "i", "TIME", "Lifetime (frames)", "Lifetime and fade", "How long a particle lives (flag 'Life = animation' uses the texture animation length instead).", (0, 999)),
    ("lifetime_random", 0x4C, "i", "+OFS", "Lifetime random (frames)", "Lifetime and fade", "Up to this many frames are added at random.", (0, 999)),
    ("fade_in", 0x58, "f", "APPER", "Fade-in (part of life)", "Lifetime and fade", "Fraction of the life (0..1) over which a particle fades in.", (0, 1)),
    ("fade_out", 0x5C, "f", "DISAP", "Fade-out (part of life)", "Lifetime and fade", "Fraction of the life (0..1) over which a particle fades out at the end.", (0, 1)),
    ("red", 0x7C, "f", "MAT R", "Colour red", "Colour", "Starting colour (0..1); a caller can supply its own colour instead.", (0, 1)),
    ("green", 0x80, "f", "MAT G", "Colour green", "Colour", "Starting colour green (0..1).", (0, 1)),
    ("blue", 0x84, "f", "MAT B", "Colour blue", "Colour", "Starting colour blue (0..1).", (0, 1)),
    ("option0", 0x60, "f", "OPT 0", "Option 0", "Mode options", "Emit: spin rate factor. Vacuum: streak length factor (with flag 'Stretch'). Spiral: extra speed base.", (-99, 99)),
    ("option1", 0x64, "f", "OPT 1", "Option 1", "Mode options", "Emit: spin from speed. Vacuum: streak width factor. Spiral: extra speed random.", (-99, 99)),
    ("option2", 0x68, "f", "OPT 2", "Option 2", "Mode options", "Spiral: random range of speed Y.", (-99, 99)),
    ("option3", 0x6C, "f", "OPT 3", "Colour change red", "Mode options", "Added to the red channel over the life (colour = start + this x age, clamped 0..1).", (-99, 99)),
    ("option4", 0x70, "f", "OPT 4", "Colour change green", "Mode options", "Added to the green channel over the life.", (-99, 99)),
    ("option5", 0x74, "f", "OPT 5", "Colour change blue", "Mode options", "Added to the blue channel over the life; Spiral: also the random range of speed X.", (-99, 99)),
)
FIELD = {f[0]: f for f in FIELDS}
GROUPS = ("Emission", "Size", "Motion", "Lifetime and fade", "Colour", "Mode options")
# +0x88 flag bits: (bit, game editor label, name, what it does)
FLAGS = (
    (0, "NOR", "Life = animation", "The lifetime is the texture animation's length."),
    (1, "JUM", "Fixed Y offset", "Spawn spread Y is a fixed height instead of a random range; particles that fall below it start again at the top."),
    (2, "SCL", "Stretch", "Vacuum: draw the particle stretched along its speed (a streak)."),
    (3, "REVER", "Ignore emitter angle", "The speed is not turned with the emitter."),
    (4, "LATE", "Frame = life", "The texture animation frame follows the life (otherwise it steps every frame)."),
    (5, "NEGA", "Second sprite set", "Use the second set of sprite frames."),
    (6, "CAMERA", "Camera scale", "Scale the particle by how it faces the camera."),
)
FLAGS_OFFSET = 0x88
FIXED = ((0x78, 0x7C), (0x89, RECORD))          # bytes the editor keeps as they are
LIMIT = 1.0e6                                   # floats beyond this are refused (the game editor's ranges are ±99)


def is_asset(asset):
    """A particle table on the disc: particleentry.dat or a per-area particleentry*.dat, whole records."""
    name = ascii_fold(asset["name"])
    return (asset["depth"] == 0 and len(asset["locator"]) == 1 and NAME_PATTERN.fullmatch(name) is not None
            and asset["size"] > 0 and asset["size"] % RECORD == 0)


def first_id(asset_or_name):
    """The particle id of record 0: 0x000 for the base table, 0x200 for the per-area tables."""
    name = ascii_fold(asset_or_name if isinstance(asset_or_name, str) else asset_or_name["name"])
    return 0x200 if name.startswith("particleentrya") else 0


def capacity(asset_or_name):
    return AREA_RECORDS if first_id(asset_or_name) else BASE_RECORDS


def records(data, base_id=0):
    if not data or len(data) % RECORD:
        raise FormatError("A particle table is a whole number of 0x98-byte records")
    if len(data) // RECORD > BASE_RECORDS:
        raise FormatError("A particle table holds at most 512 records")
    rows = []
    for index in range(len(data) // RECORD):
        start = index * RECORD
        rec = data[start:start + RECORD]
        raw_name = rec[:16]
        name = raw_name.split(b"\0", 1)[0].decode("ascii", "replace")
        mode, texture = struct.unpack_from(">II", rec, 0x10)
        values = {}
        for key, offset, kind, *_ in FIELDS:
            values[key] = struct.unpack_from(">f" if kind == "f" else ">i", rec, offset)[0]
        flags = rec[FLAGS_OFFSET]
        rows.append({"index": index, "id": base_id + index, "offset": start, "name": name, "mode": mode,
                     "texture": texture, "values": values, "flags": flags})
    return rows


def _check_name(text):
    if not isinstance(text, str):
        raise FormatError("The name is text")
    try:
        raw = text.encode("ascii")
    except UnicodeError as error:
        raise FormatError("Particle names use plain ASCII letters") from error
    if not 0 < len(raw) <= 15 or any(c < 0x20 or c > 0x7E for c in raw):
        raise FormatError("A particle name has 1 to 15 printable characters")
    return raw


def update(data, index, changes):
    """`changes`: name, mode (0..2), texture (u32 GBIX), flags (byte, bits 0..6), or a FIELDS key -> value."""
    rows = records(data)
    if type(index) is not int or not 0 <= index < len(rows):
        raise FormatError("Select an existing particle record")
    out = bytearray(data)
    start = rows[index]["offset"]
    for key, value in changes.items():
        if key == "name":
            raw = _check_name(value)
            out[start:start + 16] = raw + bytes(16 - len(raw))
        elif key == "mode":
            if type(value) is not int or value not in (0, 1, 2):
                raise FormatError("The element mode is 0 (Emit), 1 (Spiral) or 2 (Vacuum)")
            struct.pack_into(">I", out, start + 0x10, value)
        elif key == "texture":
            if type(value) is not int or not 0 <= value <= 0xFFFFFFFF:
                raise FormatError("The texture is a global texture index")
            struct.pack_into(">I", out, start + 0x14, value)
        elif key == "flags":
            if type(value) is not int or not 0 <= value <= 0x7F:
                raise FormatError("Particle flags are bits 0..6")
            out[start + FLAGS_OFFSET] = value
        elif key in FIELD:
            _, offset, kind, label, name, *_ = FIELD[key]
            if kind == "f":
                if not isinstance(value, (int, float)) or isinstance(value, bool) or not math.isfinite(value) or abs(value) > LIMIT:
                    raise FormatError(f"{name}: a number between -{LIMIT:g} and {LIMIT:g}")
                struct.pack_into(">f", out, start + offset, float(value))
            else:
                if type(value) is not int or not 0 <= value <= 100000:
                    raise FormatError(f"{name}: a whole number of frames, 0..100000")
                struct.pack_into(">i", out, start + offset, value)
        else:
            raise FormatError(f"Unknown particle field {key!r}")
    return bytes(out)


def restore(stock, current, index):
    """The current table with record `index` back to the stock bytes."""
    if len(stock) != len(current):
        raise FormatError("The particle table changed size")
    if not 0 <= index < len(stock) // RECORD:
        raise FormatError("Select an existing particle record")
    start = index * RECORD
    return current[:start] + stock[start:start + RECORD] + current[start + RECORD:]


def validate(stock, edited):
    """An edited table keeps the stock size and the bytes the editor does not write."""
    if len(stock) != len(edited):
        raise FormatError("A particle table keeps its size (the game's buffer holds exactly the stock count)")
    records(edited)
    for start in range(0, len(stock), RECORD):
        for a, b in FIXED:
            if stock[start + a:start + b] != edited[start + a:start + b]:
                raise FormatError("Particle record bytes outside the editable fields must stay unchanged")


def texture_bank(report):
    """The effect_nt.gvm asset (the particle textures), or None."""
    return next((a for a in report["assets"] if a["depth"] == 0 and ascii_fold(a["name"]) == "effect_nt.gvm"), None)


def textures(bank):
    """[(global index, name, member index)] of a GVM bank: GVMH, u32 LE size, u16 BE flags, u16 BE count, then per
    entry u16 id, name (28 bytes, flags 8), format (2, flags 4), dimensions (2, flags 2), global index (4, flags 1)."""
    if bank[:4] != b"GVMH":
        raise FormatError("effect_nt.gvm is not a GVM texture bank")
    flags, count = struct.unpack_from(">HH", bank, 8)
    if not flags & 1:
        raise FormatError("effect_nt.gvm has no global texture indices")
    out, p = [], 12
    for member in range(count):
        p += 2
        name = bank[p:p + 28].split(b"\0")[0].decode("ascii", "replace") if flags & 8 else f"texture {member}"
        p += (28 if flags & 8 else 0) + (2 if flags & 4 else 0) + (2 if flags & 2 else 0)
        gbix = struct.unpack_from(">I", bank, p)[0];p += 4
        out.append((gbix, name, member))
    return out
