"""PNG interchange through the existing native GVM editor codec."""
import struct
import hashlib
import threading
from collections import OrderedDict
import subprocess

from . import native
import tempfile
from pathlib import Path

from .formats import FormatError


def codec(bank, index=0, rgba=None, command="read"):
    exe = native.bridge_path("gvm_bridge")
    if not exe.is_file():
        raise FormatError(native.BUILD_HINT + " to build the GVM codec bridge")
    with tempfile.TemporaryDirectory(prefix="caelum_modkit_gvm_") as directory:
        root = Path(directory)
        (root / "bank.gvm").write_bytes(bank)
        output = root / "output.bin"
        args = [str(exe), ("replace" if command == "read" else command) if rgba is not None else command,
                str(root / "bank.gvm"), str(index)]
        if rgba is not None:
            (root / "pixels.bin").write_bytes(rgba)
            args.append(str(root / "pixels.bin"))
        args.append(str(output))
        result = subprocess.run(args, capture_output=True, timeout=20,
                                creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        if result.returncode:
            raise FormatError(result.stderr.decode("utf-8", "replace").strip())
        return output.read_bytes()


def single_bank(raw):
    """A one-entry GVM around a loose GVR (an AFS member), for the bank codec. The same wrapper the character preview
    uses; texture-pack names hash the texture data, not the container, so they match the runtime's."""
    if raw[:4] not in (b"GBIX", b"GVRT", b"GCIX"):
        raise FormatError("Not a GameCube texture (GVR)")
    return b"GVMH" + struct.pack("<I", 6) + struct.pack(">3H", 0, 1, 0) + raw


def replacement_name(stock, index):
    return codec(stock, index, command="name").decode("ascii")


def replacement_names(banks):
    """One native process for a bounded batch, using the exact single-name codec."""
    banks = list(banks)
    if not banks:return []
    raw = b''.join(struct.pack('<I', len(b)) + b for b in banks)
    if len(raw) > 64 << 20:raise FormatError('The texture name batch is too large.')
    with tempfile.TemporaryDirectory(prefix='caelum_names_') as folder:
        source, target = Path(folder) / 'banks.bin', Path(folder) / 'names.txt'
        source.write_bytes(raw)
        run = subprocess.run([str(native.bridge_path('gvm_bridge')), 'names', str(source), str(target)],
                             capture_output=True, timeout=30, creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0))
        if run.returncode:
            raise FormatError('The texture helper needs updating. ' + native.BUILD_HINT + '.')
        names = target.read_text(encoding='ascii').splitlines()
    if len(names) != len(banks):raise FormatError('The texture helper returned an incomplete file list.')
    return names


DUMP_INPUT_LIMIT = 16 << 20   # one dump-many process: the banks it reads (its output may reach 256 MiB)


def dump_many(banks):
    """Every texture of several banks in one native process (Batch Export > Export All Textures): a list with, per bank,
    [(texture-pack name or None, PIL RGBA image)] or a FormatError when the bank cannot be read. The names are
    replacement_name's (Dolphin's tex1_ naming, what Caelum matches); None for a texture that has none (a colour-
    indexed texture whose palette is not in its bank). A batch whose pictures pass the helper's 256 MiB is split."""
    from PIL import Image
    banks = list(banks)
    if not banks:return []
    raw = b''.join(struct.pack('<I', len(b)) + b for b in banks)
    if len(raw) > 64 << 20:raise FormatError('The texture batch is too large.')
    with tempfile.TemporaryDirectory(prefix='caelum_dump_') as folder:
        source, target = Path(folder) / 'banks.bin', Path(folder) / 'dump.bin'
        source.write_bytes(raw)
        run = subprocess.run([str(native.bridge_path('gvm_bridge')), 'dump-many', str(source), str(target)],
                             capture_output=True, timeout=300, creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0))
        if run.returncode:
            message = run.stderr.decode('utf-8', 'replace').strip()
            if 'exceeds 256 MiB' in message and len(banks) > 1:
                half = len(banks) // 2
                return dump_many(banks[:half]) + dump_many(banks[half:])
            if 'Unknown codec command' in message or 'Expected' in message:
                raise FormatError('The texture helper needs updating. ' + native.BUILD_HINT + '.')
            raise FormatError(message or 'The texture helper failed.')
        out = target.read_bytes()
    result, at = [], 0
    def u32():
        nonlocal at
        if at + 4 > len(out):raise FormatError('Truncated texture dump')
        value = struct.unpack_from('<I', out, at)[0];at += 4
        return value
    for _ in banks:
        count = u32()
        if count == 0xFFFFFFFF:
            size = u32();result.append(FormatError(out[at:at + size].decode('utf-8', 'replace')));at += size
            continue
        if count > 65535:raise FormatError('Invalid texture dump')
        textures = []
        for _ in range(count):
            size = u32();name = out[at:at + size].decode('ascii') if size else None;at += size
            w, h, size = u32(), u32(), u32()
            if not 0 < w <= 4096 or not 0 < h <= 4096 or size != w * h * 4 or at + size > len(out):raise FormatError('Invalid texture dump')
            textures.append((name, Image.frombytes('RGBA', (w, h), out[at:at + size])));at += size
        result.append(textures)
    if at != len(out):raise FormatError('Trailing texture dump bytes')
    return result


def dolphin_names(stock, index):
    """Dolphin's texture-pack file names for a texture (VideoCommon TextureInfo::CalculateTextureName): the same
    tex1_<w>x<h>_<XXH64 of the base level>[_<XXH64 of the palette range used>]_<format>.png as replacement_name, and
    the same with "_m" after the size. Dolphin adds "_m" when the game samples the texture with a mipmap filter at
    draw time, which the file does not decide: on a Dolphin dump of the USA disc the "_m" textures mostly but not
    always carry the GVR mipmap flag, and one texture content sits in banks with and without it
    (temp/ep12_phase5_1113/mip_rule.py). Both names are written; Dolphin uses the one the game asks for. The name
    for the bank's own flag comes first. Caelum's runtime ignores "_m"."""
    from .formats import children
    name = replacement_name(stock, index)
    chunks = list(children("stock.gvm", stock))
    if not 0 <= index < len(chunks):
        raise FormatError("Texture index out of range")
    size, rest = name[len("tex1_"):].split("_", 1)
    with_m = f"tex1_{size}_m_{rest}"
    chunk = chunks[index][2]
    return [with_m, name] if len(chunk) > 10 and chunk[10] & 0x01 else [name, with_m]


_decoded = OrderedDict()
_decoded_bytes = 0
_decoded_lock = threading.Lock()
DECODE_BUDGET = 64*1024*1024


def clear_cache():
    global _decoded_bytes
    with _decoded_lock:
        _decoded.clear();_decoded_bytes=0


def image(bank, index):
    if bank[:4] == b'GVPL':
        from . import palettes
        if index != 0:
            raise FormatError('Select the colour palette itself.')
        return palettes.image(bank)
    from PIL import Image
    global _decoded_bytes
    exe=native.bridge_path('gvm_bridge')
    if not exe.is_file():raise FormatError(native.BUILD_HINT+' to build the GVM codec bridge')
    stamp=exe.stat()
    key=(hashlib.sha256(bank).digest(),stamp.st_size,stamp.st_mtime_ns)
    with _decoded_lock:
        cached=_decoded.get(key)
        if cached is not None:_decoded.move_to_end(key)
    if cached is None:
        with tempfile.TemporaryDirectory(prefix='caelum_modkit_gvm_') as directory:
            root=Path(directory);(root/'bank.gvm').write_bytes(bank)
            result=subprocess.run([str(exe),'read-all',str(root/'bank.gvm'),str(root/'pixels.bin')],
                                  capture_output=True,timeout=20,creationflags=getattr(subprocess,'CREATE_NO_WINDOW',0))
            if result.returncode:
                # Old/missing batch support or oversized bank: retain the established bounded single-image path.
                raw=codec(bank,index);w,h=struct.unpack_from('<II',raw)
                return Image.frombytes('RGBA',(w,h),raw[8:])
            raw=(root/'pixels.bin').read_bytes()
        if len(raw)<4 or len(raw)>128*1024*1024:raise FormatError('Invalid decoded texture bank size')
        count=struct.unpack_from('<I',raw)[0];offset=4;images=[]
        if count>65535:raise FormatError('Invalid decoded texture count')
        for _ in range(count):
            if offset+12>len(raw):raise FormatError('Truncated decoded texture bank')
            w,h,size=struct.unpack_from('<III',raw,offset);offset+=12
            if not 0<w<=4096 or not 0<h<=4096 or size!=w*h*4 or offset+size>len(raw):raise FormatError('Invalid decoded texture dimensions')
            images.append((w,h,offset,size));offset+=size
        if offset!=len(raw):raise FormatError('Trailing decoded texture bytes')
        cached=(raw,images)
        with _decoded_lock:
            if len(raw)<=DECODE_BUDGET:
                old=_decoded.pop(key,None)
                if old:_decoded_bytes-=len(old[0])
                _decoded[key]=cached;_decoded_bytes+=len(raw)
                while _decoded_bytes>DECODE_BUDGET or len(_decoded)>256:
                    _,old=_decoded.popitem(last=False);_decoded_bytes-=len(old[0])
    raw,images=cached
    if not isinstance(index,int) or isinstance(index,bool) or not 0<=index<len(images):raise FormatError('Texture index out of range')
    w,h,offset,size=images[index]
    return Image.frombytes('RGBA',(w,h),raw[offset:offset+size])


def import_png(bank, index, path):
    from PIL import Image
    # Dimensions are checked before conversion/allocation; native codec checks again.
    reference = image(bank, index)
    with Image.open(path) as source:
        if source.format != "PNG" or source.size != reference.size:
            raise FormatError(f"Select a PNG with matching dimensions {reference.width}×{reference.height}")
        rgba = source.convert("RGBA").tobytes()
    if rgba == reference.tobytes():
        return bank
    updated = codec(bank, index, struct.pack("<II", *reference.size) + rgba)
    if len(updated) > 64 << 20:
        raise FormatError("Edited bank exceeds the current 64 MiB editing limit")
    return updated


def native_bank(stock, edited):
    """Experimental native export: retain CMPR storage, refuse unbudgeted growth.

    Project edits remain exact RGBA8. Only this export quantizes colors/alpha.
    Other native encoders and mip chain generation are intentionally unsupported.
    """
    from .formats import children
    original_chunks = list(children("stock.gvm", stock))
    if len(original_chunks) != len(list(children("edited.gvm", edited))):
        raise FormatError("Native texture export cannot change the texture count")
    result = stock
    for index, (_, step, chunk) in enumerate(original_chunks):
        before, after = image(stock, index), image(edited, index)
        if before.tobytes() == after.tobytes():
            continue
        fmt, flags = chunk[11], chunk[10]
        if flags or fmt not in (6, 14):
            raise FormatError("Native export supports only stock RGBA8 or CMPR without mipmaps/palette flags; build a PNG pack")
        if fmt == 14:
            result = codec(result, index, struct.pack("<II", *after.size) + after.tobytes(), command="replace-cmpr")
        else:
            # An RGBA8 project chunk already contains the exact tiled pixels.
            # Copy only that base level into the stock span, keeping its padding.
            replacement = list(children("edited.gvm", edited))[index][2]
            size = ((after.width + 3) // 4) * ((after.height + 3) // 4) * 64
            if len(chunk) < 16 + size or len(replacement) < 16 + size:
                raise FormatError("Truncated native RGBA8 base level")
            offset = step["offset"] + 16
            data = bytearray(result)
            data[offset:offset+size] = replacement[16:16+size]
            result = bytes(data)
    if len(result) > len(stock):
        raise FormatError("Native texture bank exceeds its original storage budget; build a PNG pack")
    return result
