"""MusyX sound effect samples in sound.bin, per runtime/host_audio.c snd_load_group and samp_decode."""
import json
from pathlib import Path
import struct
import tempfile

from . import adx
from .formats import EP12_SOUND_BANKS, FormatError

ENTRY = 32
ALIGN = 32
_names = {}
EP12_BANKS = EP12_SOUND_BANKS
# What each Episode I&II bank holds: the fixed groups, or the floors whose sound route loads it (pso-decomp
# SoundPlayback.cpp floor_sound_bank_table and the route arrays of SoundControlState.cpp).
EP12_BANK_LABELS = {
    "player": "player characters", "weapon": "weapons", "technic": "techniques", "system": "menus and system",
    "city": "Pioneer 2 and the Lab", "f_enemy": "Forest enemies", "f_env": "Forest surroundings",
    "c_enemy": "Cave enemies", "c_env": "Cave surroundings", "m_enemy": "Mine enemies", "m_env": "Mine surroundings",
    "a_enemy": "Ruins enemies", "a_env": "Ruins surroundings", "b1_enemy": "Dragon", "b2_enemy": "De Rol Le",
    "b3_enemy": "Vol Opt", "b4_enemy": "Dark Falz", "d1_enemy": "Spaceship (battle) enemies",
    "d1_env": "Spaceship (battle) surroundings", "d2_enemy": "Palace (battle) enemies",
    "d2_env": "Palace (battle) surroundings", "j_enemy": "Central Control Area, Jungle, Mountain and Seaside enemies",
    "j_env": "Central Control Area, Jungle, Mountain and Seaside surroundings", "b7_enemy": "Gal Gryphon",
    "v1_enemy": "VR Temple enemies", "v1_env": "VR Temple surroundings", "v2_enemy": "VR Spaceship enemies",
    "v2_env": "VR Spaceship surroundings", "w_enemy": "Seabed enemies", "w_env": "Seabed surroundings",
    "b81_enemy": "Olga Flow", "b82_enemy": "Olga Flow (second form)", "b5_enemy": "Barba Ray",
    "nb_enemy": "Seaside at night enemies", "nb_env": "Seaside at night surroundings", "t_enemy": "Control Tower enemies",
    "t_env": "Control Tower surroundings", "b6_enemy": "Gol Dragon"}


def names(group, ep12=False):
    """{sample id: {"fx": [...], "callers": [...]}}: Episode III from sound_names.json (tools/build_modkit_sound_names.py,
    DOL call sites), Episode I&II from sound_names_ep12.json (tools/build_modkit_sound_names_ep12.py, pso-decomp)."""
    file = "sound_names_ep12.json" if ep12 else "sound_names.json"
    if file not in _names:
        path = Path(__file__).parent/file
        _names[file] = json.loads(path.read_text(encoding="utf-8"))["groups"] if path.is_file() else {}
    return _names[file].get(group, {})


def kind(asset):
    """('samp'|'sdir', group name) for a member of sound.bin, else None."""
    name = asset["name"]
    if asset["depth"] == 1 and asset["locator"][0].get("path", "").lower() == "sound.bin" and asset["locator"][1]["op"] == "slice":
        if asset["kind"] == "MusyX samples" and name.endswith(".samp"):
            return "samp", name[:-5]
        if asset["kind"] == "MusyX sample directory" and name.endswith(".sdir"):
            return "sdir", name[:-5]
    return None


def samples(sdir):
    rows, index = [], 0
    while True:
        entry = sdir[index*ENTRY:(index+1)*ENTRY]
        if len(entry) < 4:
            raise FormatError("Unterminated sample directory")
        if entry[:4] == b"\xff\xff\xff\xff":
            break
        if len(entry) != ENTRY or entry[0x10]:
            raise FormatError("Unsupported sample directory entry")
        rows.append({"index": index, "id": int.from_bytes(entry[:2], "big"), "offset": int.from_bytes(entry[4:8], "big"),
                     "key": entry[0xC], "rate": int.from_bytes(entry[0xE:0x10], "big"),
                     "samples": int.from_bytes(entry[0x11:0x14], "big"), "loop_start": int.from_bytes(entry[0x14:0x18], "big"),
                     "loop_length": int.from_bytes(entry[0x18:0x1C], "big"), "params": int.from_bytes(entry[0x1C:0x20], "big")})
        index += 1
    for row in rows:
        if row["params"] < index*ENTRY+4 or row["params"]+40 > len(sdir) or sdir[row["params"]:row["params"]+2] != b"\0\x08":
            raise FormatError("Unsupported sample parameter block")
    return rows


def loop_of(row):
    """The loop the player uses: one reaching past the sample's end counts as none (snd_load_group)."""
    if row["loop_length"] and row["loop_start"]+row["loop_length"] <= row["samples"]:
        return row["loop_start"], row["loop_start"]+row["loop_length"]
    return None


def frames_size(count):
    return (count+13)//14*8


def validate_pair(sdir, samp):
    rows = sorted(samples(sdir), key=lambda row: row["offset"])
    position = 0
    for row in rows:
        if row["offset"] < position or row["offset"] % ALIGN:
            raise FormatError("Overlapping or misaligned sound samples")
        position = row["offset"]+frames_size(row["samples"])
    if position > len(samp):
        raise FormatError("Sample data extends past its bank")
    return rows


def _coefficients(sdir, row):
    return sdir[row["params"]+8:row["params"]+40]


def decode(sdir, samp, index):
    """PCM s16le for one sample."""
    row = validate_pair(sdir, samp)
    row = next(r for r in row if r["index"] == index)
    with tempfile.TemporaryDirectory(prefix="caelum_dsp_") as folder:
        source, coefficients, target = Path(folder)/"in.dsp", Path(folder)/"coef.bin", Path(folder)/"out.pcm"
        source.write_bytes(samp[row["offset"]:row["offset"]+frames_size(row["samples"])])
        coefficients.write_bytes(_coefficients(sdir, row))
        adx._bridge("dspdec", source, coefficients, row["samples"], target)
        return target.read_bytes()


def to_wav(sdir, samp, index):
    row = next(r for r in samples(sdir) if r["index"] == index)
    return adx.wav_bytes(decode(sdir, samp, index), 1, row["rate"], loop_of(row))


def set_loop(sdir, samp, index, loop_start):
    """Change only one sample's loop fields; None removes the loop, and the loop's end stays or becomes the end."""
    rows = validate_pair(sdir, samp)
    row = next((r for r in rows if r["index"] == index), None)
    if row is None:
        raise FormatError("Select an existing sample")
    old = loop_of(row)
    end = old[1] if old else row["samples"]
    if loop_start is not None and not 0 <= loop_start < end:
        raise FormatError(f"Loop start must be before the loop's end ({adx.format_time(end, row['rate'])})")
    directory = bytearray(sdir)
    entry = index*ENTRY
    directory[entry+0x14:entry+0x18] = (loop_start or 0).to_bytes(4, "big")
    directory[entry+0x18:entry+0x1C] = (end-loop_start if loop_start is not None else 0).to_bytes(4, "big")
    directory[row["params"]+5] = samp[row["offset"]+loop_start//14*8] if loop_start is not None else 0
    return bytes(directory), samp


def replace(sdir, samp, index, raw):
    """New (sdir, samp) with one sample re-encoded using its stock predictor table; later offsets shift."""
    rows = validate_pair(sdir, samp)
    row = next((r for r in rows if r["index"] == index), None)
    if row is None:
        raise FormatError("Select an existing sample")
    wav = adx.parse_wav(raw)
    if wav["channels"] != 1 or wav["rate"] != row["rate"]:
        raise FormatError(f"WAV must be mono at {row['rate']} Hz; this WAV is {wav['channels']} channel(s) at {wav['rate']} Hz. "
                          "Convert it in your audio editor.")
    if not 0 < wav["samples"] < 1 << 24:
        raise FormatError("WAV length is outside the supported sample range")
    if wav["loop"]:
        loop = wav["loop"]
    elif loop_of(row) and wav["samples"] == row["samples"]:
        loop = loop_of(row)
    elif loop_of(row):
        loop = (0, wav["samples"])  # The stock loop no longer fits: loop the whole sample until a point is set.
    else:
        loop = None
    if loop and not loop[0] < loop[1] <= wav["samples"]:
        raise FormatError("WAV loop points are outside its samples")
    with tempfile.TemporaryDirectory(prefix="caelum_dsp_") as folder:
        source, coefficients, target = Path(folder)/"in.pcm", Path(folder)/"coef.bin", Path(folder)/"out.dsp"
        source.write_bytes(wav["pcm"])
        coefficients.write_bytes(_coefficients(sdir, row))
        adx._bridge("dspenc", source, coefficients, target)
        encoded = target.read_bytes()
    edited = encoded + bytes(-len(encoded) % ALIGN)
    output, directory, position = bytearray(), bytearray(sdir), 0
    for current in rows:
        output += samp[position:current["offset"]]
        position = current["offset"]
        directory[current["index"]*ENTRY+4:current["index"]*ENTRY+8] = len(output).to_bytes(4, "big")
        if current is row:
            output += edited
            position += frames_size(row["samples"])
            position += -position % ALIGN
        else:
            size = frames_size(current["samples"])
            output += samp[position:position+size]
            position += size
    output += samp[position:]
    entry = index*ENTRY
    directory[entry+0x11:entry+0x14] = wav["samples"].to_bytes(3, "big")
    directory[entry+0x14:entry+0x18] = (loop[0] if loop else 0).to_bytes(4, "big")
    directory[entry+0x18:entry+0x1C] = (loop[1]-loop[0] if loop else 0).to_bytes(4, "big")
    params = row["params"]
    directory[params+2] = 0
    directory[params+3] = encoded[0]
    directory[params+5] = encoded[loop[0]//14*8] if loop else 0
    result = bytes(directory), bytes(output)
    validate_pair(*result)
    return result
