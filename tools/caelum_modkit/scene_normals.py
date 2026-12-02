"""Existing static GX normal payloads, without creating arrays or changing lighting state.

8038AEC8 (ninja_model.c) loads the current matrix as both position and normal
matrix. GX normal fractions are fixed by type (GX SDK / ninja_reader.gx_value).
GLB stores directions; preserve the immutable native vector length on edits.
"""
import math
import struct

from . import ninja_reader as ninja
from .formats import FormatError

# Blender's custom-normal packing perturbs stock scene normals by up to .0085
# per normalized component in the acceptance corpus. Preserve source directions
# inside this explicit editor-noise budget; sub-degree edits are not authored.
TOLERANCE=.01


def encode(record,value):
    try:value=tuple(value)
    except TypeError as error:raise FormatError('Invalid native normal') from error
    if len(value)!=3 or any(type(v) not in (int,float) or not math.isfinite(v) for v in value):raise FormatError('Invalid native normal')
    if value==record.value:return record.raw
    if record.attribute!=10 or record.count!=0 or record.kind not in (1,3,4):raise FormatError('Unsupported native normal encoding')
    if math.hypot(*value)<=1e-12:raise FormatError('A native normal must have a nonzero direction')
    if not math.isclose(math.hypot(*value),math.hypot(*record.value),rel_tol=1e-6,abs_tol=1e-30):raise FormatError('Native normal length must be preserved')
    try:
        if record.kind==4:
            raw=struct.pack('>3f',*value)
            if any(not math.isfinite(v) for v in struct.unpack('>3f',raw)):raise ValueError('overflow')
            return b''.join(record.raw[i*4:i*4+4] if value[i]==record.value[i] else raw[i*4:i*4+4] for i in range(3))
        scale=1<<{1:6,3:14}[record.kind]
        values=[v*scale for v in value]
        if any(v!=round(v) for v in values):raise ValueError('quantization')
        return struct.pack('>'+{1:'3b',3:'3h'}[record.kind],*(int(v) for v in values))
    except (ValueError,OverflowError,struct.error) as error:raise FormatError('Normal is not representable in the native format') from error


def direction(value):
    length=math.hypot(*value)
    if not math.isfinite(length) or length<=1e-12:raise FormatError('A normal must have a nonzero finite direction')
    return tuple(v/length for v in value)


def local_value(record,desired,matrix,stock=None):
    from .character_import import invert3
    desired=direction(desired)
    original=ninja.gx_value(stock,record.offset,10,record.count,record.kind,record.fraction) if stock is not None else record.value
    # Restore exact source bytes after an editor round trip, including nonunit
    # source normals. Direction-only exchange cannot author their magnitude.
    world=direction(ninja.vector(matrix,original))
    if max(abs(a-b) for a,b in zip(desired,world))<=TOLERANCE:return original
    inv=invert3(matrix)
    local=direction(tuple(sum(desired[j]*inv[j][i] for j in range(3)) for i in range(3)))
    value=tuple(v*math.hypot(*original) for v in local)
    if record.kind in (1,3):
        scale=1<<{1:6,3:14}[record.kind]
        value=tuple(round(v*scale)/scale if abs(v*scale-round(v*scale))<.0001 else v for v in value)
    raw=encode(record,value)
    return ninja.gx_value(raw,0,10,record.count,record.kind,record.fraction)
