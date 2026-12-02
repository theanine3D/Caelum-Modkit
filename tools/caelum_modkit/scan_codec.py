"""Native codec binding; absent helpers retain the strict Python implementation."""
import ctypes as C
from functools import lru_cache
import os
from pathlib import Path


@lru_cache(maxsize=1)
def library():
    try:
        lib=C.CDLL(str(Path(__file__).parent/'bin'/('scan_codec.dll' if os.name=='nt' else 'libscan_codec.so')))
        lib.mk_scan_codec_version.restype=C.c_uint
        # Version 1 helpers (an older build) still decode; version 2 adds the PRS encoder.
        lib.version=lib.mk_scan_codec_version()
        if lib.version not in (1,2):
            return None
        lib.mk_scan_prs.argtypes=[C.c_char_p,C.c_uint32,C.c_uint32,C.c_uint32,C.POINTER(C.c_void_p),C.POINTER(C.c_uint32),C.POINTER(C.c_uint32)]
        lib.mk_scan_prs.restype=C.c_int
        lib.mk_scan_v2.argtypes=[C.c_char_p,C.c_uint32,C.c_uint32,C.POINTER(C.c_void_p)]
        lib.mk_scan_v2.restype=C.c_int
        lib.mk_scan_free.argtypes=[C.c_void_p];lib.mk_scan_free.restype=None
        if lib.version>=2:
            lib.mk_scan_prs_compress.argtypes=[C.c_char_p,C.c_uint32,C.POINTER(C.c_void_p),C.POINTER(C.c_uint32)]
            lib.mk_scan_prs_compress.restype=C.c_int
        return lib
    except (OSError,AttributeError):
        return None


def enabled():
    return None if os.environ.get('CAELUM_MODKIT_PYTHON_CODECS')=='1' else library()


def prs(data,start,limit):
    lib=enabled()
    # Unusual public-call arguments retain reference Python behavior.
    if lib is None or not isinstance(data,bytes) or not (0<=start<=len(data)<=64*1024*1024 and 0<=limit<=64*1024*1024):
        return None
    output=C.c_void_p();length=C.c_uint32();end=C.c_uint32()
    code=lib.mk_scan_prs(data,len(data),start,limit,C.byref(output),C.byref(length),C.byref(end))
    if code:
        from .formats import FormatError
        if code==4:raise MemoryError('Native PRS allocation failed')
        raise FormatError({1:'Truncated PRS stream',2:'Invalid PRS back-reference',3:'PRS expansion limit exceeded'}.get(code,'Invalid native PRS result'))
    try:
        return C.string_at(output,length.value),end.value
    finally:
        lib.mk_scan_free(output)


def v2(data,seed):
    lib=enabled()
    if lib is None or not isinstance(data,bytes) or len(data)>64*1024*1024:
        from psocrypt import V2
        return V2(seed).crypt(data)
    output=C.c_void_p()
    code=lib.mk_scan_v2(data,len(data),seed&0xffffffff,C.byref(output))
    if code:raise MemoryError('Native V2 allocation failed')
    try:
        return C.string_at(output,len(data))
    finally:
        lib.mk_scan_free(output)


def prs_compress(data):
    """PRS-compress data natively: the same bytes as tools/prs_encode.py's Python encoder; None without the helper."""
    lib=enabled()
    if lib is None or lib.version<2 or len(data)>64*1024*1024:
        return None
    data=bytes(data)
    output=C.c_void_p();length=C.c_uint32()
    code=lib.mk_scan_prs_compress(data,len(data),C.byref(output),C.byref(length))
    if code==4:raise MemoryError('Native PRS allocation failed')
    if code:return None
    try:
        return C.string_at(output,length.value)
    finally:
        lib.mk_scan_free(output)
