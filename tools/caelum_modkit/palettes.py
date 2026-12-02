"""Loose GVPL palettes, following Nj_Tex_LoadPalette (0x80389688).

The game copies size-8 bytes from +0x10 and reads big-endian format/count
at +8/+0xE. Colour expansion follows GX TLUT formats, as in gvm_codec.h.
PNGs show one pixel per colour, left to right, with 16 colours per row.
"""
import struct

from .formats import FormatError


def is_asset(asset):
    return (asset['kind'] == 'GX texture/palette'
            and asset['name'].lower().endswith('.gvp')
            and asset['depth'] == 0 and asset['parent'] is None)


def layout(raw):
    if len(raw) < 16 or raw[:4] != b'GVPL':
        raise FormatError('This file is not a supported colour palette.')
    size = struct.unpack_from('<I', raw, 4)[0]
    fmt = struct.unpack_from('>H', raw, 8)[0]
    count = struct.unpack_from('>H', raw, 14)[0]
    # f256_hyouji_c.GVP declares six padding bytes which are absent on disc.
    # Require every colour, allowing only absent end padding within 32-byte alignment.
    if (fmt > 2 or not 0 < count <= 16384 or len(raw) < 16 + count * 2
            or size < len(raw) - 8 or size + 8 > (len(raw) + 31) // 32 * 32):
        raise FormatError('This colour palette is damaged or uses an unsupported format.')
    width = min(16, count)
    return fmt, count, (width, (count + width - 1) // width)


def expand(value, bits):
    return ((value << 5) | (value << 2) | (value >> 1)) if bits == 3 else (
        value * 17 if bits == 4 else (value << 3) | (value >> 2) if bits == 5 else (value << 2) | (value >> 4))


def colour(value, fmt):
    if fmt == 0:
        return (value & 255,) * 3 + (value >> 8,)
    if fmt == 1:
        return expand(value >> 11, 5), expand((value >> 5) & 63, 6), expand(value & 31, 5), 255
    if value & 0x8000:
        return expand((value >> 10) & 31, 5), expand((value >> 5) & 31, 5), expand(value & 31, 5), 255
    return expand((value >> 8) & 15, 4), expand((value >> 4) & 15, 4), expand(value & 15, 4), expand(value >> 12, 3)


def image(raw):
    from PIL import Image
    fmt, count, size = layout(raw)
    pixels = bytearray(size[0] * size[1] * 4)
    for i in range(count):
        pixels[i * 4:i * 4 + 4] = bytes(colour(struct.unpack_from('>H', raw, 16 + i * 2)[0], fmt))
    result = Image.frombytes('RGBA', size, bytes(pixels))
    result.info['caelum_palette'] = count
    return result


def quantize(value, bits):
    return min(range(1 << bits), key=lambda n: abs(expand(n, bits) - value))


def encode(pixel, fmt):
    r, g, b, a = pixel
    if fmt == 0:
        return a << 8 | round((r + g + b) / 3)
    if fmt == 1:
        return quantize(r, 5) << 11 | quantize(g, 6) << 5 | quantize(b, 5)
    opaque = 0x8000 | quantize(r, 5) << 10 | quantize(g, 5) << 5 | quantize(b, 5)
    alpha = quantize(a, 3) << 12 | quantize(r, 4) << 8 | quantize(g, 4) << 4 | quantize(b, 4)
    return min((opaque, alpha), key=lambda n: sum((x - y) ** 2 for x, y in zip(colour(n, fmt), pixel)))


def import_png(raw, path):
    from PIL import Image
    fmt, count, size = layout(raw)
    with Image.open(path) as source:
        if source.format != 'PNG' or source.size != size:
            raise FormatError(f'Select a PNG with matching dimensions {size[0]}×{size[1]}.')
        pixels = source.convert('RGBA').tobytes()
    result = bytearray(raw)
    for i in range(count):
        old = struct.unpack_from('>H', raw, 16 + i * 2)[0]
        # Keep even duplicate native encodings exactly when their displayed colour is unchanged.
        pixel = tuple(pixels[i * 4:i * 4 + 4])
        if pixel != colour(old, fmt):
            struct.pack_into('>H', result, 16 + i * 2, encode(pixel, fmt))
    return bytes(result)
