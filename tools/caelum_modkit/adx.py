"""Standalone ADX music/voice streams with PCM WAV interchange (runtime/host_audio.c format)."""
from pathlib import Path
import re
import shutil
import struct
import subprocess
import tempfile

from . import native
from .formats import FormatError

MAX_SIZE = 256 << 20
LOOP_ROOM = 0x2C
# Named jingles stream through the host audio player; authoring uses the normal pack file budget.
JINGLES = ("bass.acx", "map1.acx", "map2.acx", "quest.acx")
ACX_ENTRY_LIMIT = MAX_SIZE


def is_asset(asset):
    name = asset["name"].lower()
    return asset["depth"] == 0 and asset["size"] <= MAX_SIZE and (
        (asset["kind"] == "ADX stream" and name.endswith(".adx")) or name in JINGLES) or is_area_track(asset)


def is_area_track(asset):
    """A track of an Episode I&II area music bank (slbgm_<area>.afs, unnamed AFS members): edited like a standalone
    stream; the project rebuilds the AFS around it (Project.parent_bytes). Episode III has no slbgm banks."""
    steps = asset.get("locator") or ()
    return (asset.get("depth") == 1 and asset.get("kind") == "ADX stream" and asset.get("size", 0) <= MAX_SIZE
            and len(steps) == 2 and steps[1].get("op") == "slice" and "container" not in steps[1]
            and re.fullmatch(r"slbgm_\w+\.afs", steps[0].get("path", "").lower()) is not None)


def track_label(asset):
    """'slbgm_forest.afs #07' for an area-music track, else the asset name."""
    if is_area_track(asset):
        return f"{asset['locator'][0]['path']} #{asset['locator'][1].get('ordinal', 0):02d}"
    return asset["name"]


def unwrap(data):
    """The stream inside a one-entry jingle ACX (u32 0, u32 count, {offset, size}, ...); other data as it is."""
    if data[:8] == b"\0\0\0\0\0\0\0\x01" and len(data) >= 16:
        offset, size = struct.unpack(">II", data[8:16])
        if offset+size > len(data):
            raise FormatError("ACX entry outside its file")
        return data[offset:offset+size]
    return data


def info(data):
    data = unwrap(data)
    if len(data) < 0x14 or data[0] != 0x80 or data[1] != 0:
        raise FormatError("Not an ADX stream")
    if data[4] != 3 or data[5] != 18 or data[6] != 4 or data[0x12] != 3:
        raise FormatError("Only standard version 3 ADX (type 3, 18-byte blocks, 4 bit) is supported")
    start = int.from_bytes(data[2:4], "big") + 4
    channels = data[7]
    result = {"start": start, "channels": channels, "rate": int.from_bytes(data[8:12], "big"),
              "samples": int.from_bytes(data[12:16], "big"), "highpass": int.from_bytes(data[16:18], "big"), "loop": None}
    if channels not in (1, 2) or start > len(data) or data[start-6:start] != b"(c)CRI":
        raise FormatError("Unsupported ADX header")
    if start >= LOOP_ROOM and int.from_bytes(data[0x18:0x1C], "big"):
        loop = (int.from_bytes(data[0x1C:0x20], "big"), int.from_bytes(data[0x24:0x28], "big"))
        if loop[0] < loop[1] <= result["samples"]:
            result["loop"] = loop
    return result


def _bridge(*arguments):
    exe = native.bridge_path("adx_bridge")
    if not exe.is_file():
        raise FormatError(native.BUILD_HINT + " to build the ADX codec bridge")
    try:
        result = subprocess.run([str(exe), *map(str, arguments)], capture_output=True, timeout=600,
                                creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    except subprocess.TimeoutExpired:
        raise FormatError("ADX conversion timed out") from None
    if result.returncode:
        raise FormatError(f"ADX conversion failed (code {result.returncode})")


def decode(data):
    data = unwrap(data)
    info(data)
    with tempfile.TemporaryDirectory(prefix="caelum_adx_") as folder:
        source, target = Path(folder) / "in.adx", Path(folder) / "out.pcm"
        source.write_bytes(data)
        _bridge("decode", source, target)
        return target.read_bytes()


def to_wav(data):
    """Decoded PCM as a WAV file; a looped stream carries its loop in a smpl chunk."""
    data = unwrap(data)
    meta = info(data)
    return wav_bytes(decode(data), meta["channels"], meta["rate"], meta["loop"])


def wav_bytes(pcm, channels, rate, loop):
    chunks = [b"fmt " + struct.pack("<IHHIIHH", 16, 1, channels, rate, rate*channels*2, channels*2, 16)]
    if loop:
        body = struct.pack("<9I", 0, 0, 1000000000//rate, 60, 0, 0, 0, 1, 0)
        body += struct.pack("<6I", 0, 0, loop[0], loop[1]-1, 0, 0)
        chunks.append(b"smpl" + struct.pack("<I", len(body)) + body)
    chunks.append(b"data" + struct.pack("<I", len(pcm)) + pcm + (b"\0" if len(pcm) & 1 else b""))
    payload = b"WAVE" + b"".join(chunks)
    return b"RIFF" + struct.pack("<I", len(payload)) + payload


def parse_wav(raw):
    if len(raw) < 12 or raw[:4] != b"RIFF" or raw[8:12] != b"WAVE":
        raise FormatError("Select an uncompressed PCM WAV file")
    at, fmt, pcm, loop = 12, None, None, None
    while at + 8 <= len(raw):
        name, size = raw[at:at+4], int.from_bytes(raw[at+4:at+8], "little")
        body = raw[at+8:at+8+size]
        if len(body) != size:
            raise FormatError("Truncated WAV chunk")
        if name == b"fmt " and size >= 16:
            fmt = struct.unpack("<HHIIHH", body[:16])
            if fmt[0] == 0xFFFE and size >= 26:
                fmt = (int.from_bytes(body[24:26], "little"),) + fmt[1:]
        elif name == b"data":
            pcm = body
        elif name == b"smpl" and size >= 36 + 24 and int.from_bytes(body[28:32], "little") >= 1:
            first = struct.unpack("<6I", body[36:60])
            loop = (first[2], first[3]+1)
        at += 8 + size + (size & 1)
    if not fmt or pcm is None:
        raise FormatError("WAV lacks fmt or data")
    if fmt[0] != 1 or fmt[5] != 16:
        raise FormatError("WAV must be 16-bit PCM")
    if len(pcm) % (fmt[1]*2):
        raise FormatError("WAV data does not end on a whole sample")
    return {"channels": fmt[1], "rate": fmt[2], "pcm": pcm, "samples": len(pcm)//(fmt[1]*2), "loop": loop}


def _describe(raw):
    try:
        wav = parse_wav(raw)
    except FormatError:
        at = raw.find(b"fmt ", 12, 4096)
        if raw[:4] == b"RIFF" and at >= 0 and at+24 <= len(raw):
            _, channels, rate, _, _, bits = struct.unpack("<HHIIHH", raw[at+8:at+24])
            return None, f"{channels} channel(s) at {rate} Hz, {bits}-bit"
        return None, "not a readable WAV file"
    return wav, f"{wav['channels']} channel(s) at {wav['rate']} Hz, 16-bit"


def conform(raw, channels, rate):
    """(WAV bytes in the required format, note or None). Converts with FFmpeg when it is on PATH."""
    wav, found = _describe(raw)
    if wav and wav["channels"] == channels and wav["rate"] == rate:
        return raw, None
    required = f"{channels} channel(s) at {rate} Hz, 16-bit PCM"
    ffmpeg = shutil.which("ffmpeg")
    if not ffmpeg:
        raise FormatError(f"This WAV doesn't fit the game's format.\n\nRequired: {required}\nThis file: {found}\n\n"
                          "Convert it in your audio editor, or install FFmpeg and restart Modkit so WAV files are converted automatically.")
    with tempfile.TemporaryDirectory(prefix="caelum_ffmpeg_") as folder:
        source, target = Path(folder)/"in.wav", Path(folder)/"out.wav"
        source.write_bytes(raw)
        try:
            result = subprocess.run([ffmpeg, "-nostdin", "-v", "error", "-y", "-i", str(source), "-map_metadata", "-1", "-ac", str(channels),
                                     "-ar", str(rate), "-c:a", "pcm_s16le", "-f", "wav", str(target)],
                                    capture_output=True, timeout=600, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        except (OSError, subprocess.TimeoutExpired) as error:
            raise FormatError(f"FFmpeg could not run: {error}") from None
        if result.returncode or not target.is_file():
            detail = result.stderr.decode("utf-8", "replace").strip()[-300:]
            raise FormatError(f"FFmpeg could not convert this file to {required}.\n\n{detail}")
        converted = parse_wav(target.read_bytes())
    loop = None
    if wav and wav["loop"]:
        # FFmpeg drops the smpl chunk: carry the loop over, scaled to the new rate.
        scale = rate/wav["rate"]
        loop = (round(wav["loop"][0]*scale), min(round(wav["loop"][1]*scale), converted["samples"]))
    return wav_bytes(converted["pcm"], channels, rate, loop), f"converted by FFmpeg from {found} to {channels} channel(s) at {rate} Hz"


def _write_loop(header, start, channels, loop):
    block = 18*channels
    header[0x18:0x1C] = (1 if loop else 0).to_bytes(4, "big")
    if loop:
        header[0x1C:0x20] = loop[0].to_bytes(4, "big")
        header[0x20:0x24] = (start + loop[0]//32*block).to_bytes(4, "big")
        header[0x24:0x28] = loop[1].to_bytes(4, "big")
        header[0x28:0x2C] = (start + (loop[1]+31)//32*block).to_bytes(4, "big")


def set_loop(data, loop_start):
    """Change only the loop fields: no re-encoding. None removes the loop; the end stays, or becomes the stream's end."""
    stream = unwrap(data)
    meta = info(stream)
    if meta["start"] < LOOP_ROOM:
        raise FormatError("This stream's header has no room for a loop point")
    loop = None
    if loop_start is not None:
        end = meta["loop"][1] if meta["loop"] else meta["samples"]
        if not 0 <= loop_start < end:
            raise FormatError(f"Loop start must be before the loop's end ({format_time(end, meta['rate'])})")
        loop = (loop_start, end)
    header = bytearray(stream[:meta["start"]])
    _write_loop(header, meta["start"], meta["channels"], loop)
    edited = bytes(header) + stream[meta["start"]:]
    return edited if stream is data else data[:int.from_bytes(data[8:12], "big")] + edited


def parse_time(text, rate):
    """Sample number from m:ss, m:ss.mmm or plain seconds; blank means no loop."""
    text = text.strip()
    if not text:
        return None
    try:
        parts = text.split(":")
        if len(parts) > 2:
            raise ValueError
        seconds = float(parts[-1]) + (int(parts[0])*60 if len(parts) == 2 else 0)
        if seconds < 0 or seconds != seconds or (len(parts) == 2 and float(parts[1]) >= 60):
            raise ValueError
    except ValueError:
        raise FormatError(f"Enter the loop start as minutes:seconds, such as 1:34 or 1:34.5, not \"{text}\"") from None
    return round(seconds*rate)


def format_time(samples, rate):
    minutes, seconds = divmod(samples/rate, 60)
    return f"{int(minutes)}:{seconds:06.3f}"


def from_wav(stock, raw):
    """Encode a WAV with the stock stream's channels and rate; never converts them silently."""
    if unwrap(stock) is not stock:
        offset = int.from_bytes(stock[8:12], "big")
        stream = from_wav(unwrap(stock), raw)
        if offset + len(stream) > ACX_ENTRY_LIMIT:
            raise FormatError("Audio file is too large. Use a shorter song (maximum 256 MiB).")
        return stock[:12] + len(stream).to_bytes(4, "big") + stock[16:offset] + stream
    meta, wav = info(stock), parse_wav(raw)
    if wav["channels"] != meta["channels"] or wav["rate"] != meta["rate"]:
        raise FormatError(f"WAV must be {meta['channels']} channel(s) at {meta['rate']} Hz; this WAV is "
                          f"{wav['channels']} channel(s) at {wav['rate']} Hz. Convert it in your audio editor.")
    if not wav["samples"]:
        raise FormatError("WAV has no samples")
    loop = None
    if meta["loop"]:
        # A stock loop no longer fits a new length: loop the whole file until the author sets a point.
        loop = wav["loop"] or (meta["loop"] if wav["samples"] == meta["samples"] else (0, wav["samples"]))
        if not loop[0] < loop[1] <= wav["samples"]:
            raise FormatError("WAV loop points are outside its samples")
    elif wav["loop"] and meta["start"] < LOOP_ROOM:
        raise FormatError("This stream's header has no room for a loop; remove the loop from the WAV")
    elif wav["loop"]:
        loop = wav["loop"]
        if not loop[0] < loop[1] <= wav["samples"]:
            raise FormatError("WAV loop points are outside its samples")
    start, channels = meta["start"], meta["channels"]
    with tempfile.TemporaryDirectory(prefix="caelum_adx_") as folder:
        source, target = Path(folder) / "in.pcm", Path(folder) / "out.frames"
        source.write_bytes(wav["pcm"])
        _bridge("encode", source, target, channels, meta["rate"], meta["highpass"])
        frames = target.read_bytes()
    header = bytearray(stock[:start])
    header[12:16] = wav["samples"].to_bytes(4, "big")
    if loop or start >= LOOP_ROOM:
        _write_loop(header, start, channels, loop)
    # Stock ends with 8001 + padding length: to 18 bytes, or a sector for sector-sized files.
    used = start + len(frames) + 4
    pad = 14 if len(stock) % 0x800 else (-used) % 0x800
    result = bytes(header) + frames + b"\x80\x01" + pad.to_bytes(2, "big") + bytes(pad)
    if len(result) > MAX_SIZE:
        raise FormatError("Encoded audio is too large. Use a shorter song (maximum 256 MiB).")
    info(result)
    return result
