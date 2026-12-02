"""Read-only disc sources. Compressed formats use a private standalone nod.dll."""
from __future__ import annotations

from . import native

import ctypes
import hashlib
import os
import struct
from pathlib import Path


class DiscError(ValueError):
    pass


class Disc:
    def __init__(self, path):
        self.path = Path(path).resolve()
        self.handle = None
        self.file = None
        with self.path.open("rb") as stream:
            header = stream.read(0x440)
        if len(header) >= 0x440 and header[0x1C:0x20] == b"\xc2\x33\x9f\x3d":
            self.file = self.path.open("rb")
            self.size = self.path.stat().st_size
            self.backend = "raw read-only"
        else:
            dllpath = Path(__file__).parent / "bin" / native.library_name()
            if not dllpath.is_file():
                raise DiscError(f"Compressed image requires bin/{dllpath.name}. {native.BUILD_HINT}. Plain ISO/GCM images don't need it.")
            if os.name == "nt":
                self._directory = os.add_dll_directory(str(dllpath.parent))
            self.dll = ctypes.CDLL(str(dllpath))
            self.dll.nod_disc_open.argtypes = [ctypes.c_char_p, ctypes.c_void_p, ctypes.POINTER(ctypes.c_void_p)]
            self.dll.nod_disc_open.restype = ctypes.c_int
            self.dll.nod_read.argtypes = [ctypes.c_void_p, ctypes.c_void_p, ctypes.c_size_t]
            self.dll.nod_read.restype = ctypes.c_int64
            self.dll.nod_seek.argtypes = [ctypes.c_void_p, ctypes.c_int64, ctypes.c_int32]
            self.dll.nod_seek.restype = ctypes.c_int64
            self.dll.nod_disc_size.argtypes = [ctypes.c_void_p]
            self.dll.nod_disc_size.restype = ctypes.c_uint64
            self.dll.nod_free.argtypes = [ctypes.c_void_p]
            self.dll.nod_error_message.restype = ctypes.c_char_p
            handle = ctypes.c_void_p()
            if self.dll.nod_disc_open(str(self.path).encode("utf-8"), None, ctypes.byref(handle)):
                error = (self.dll.nod_error_message() or b"Unsupported image").decode("utf-8", "replace")
                if handle:
                    self.dll.nod_free(handle)
                self._directory.close()
                del self._directory
                raise DiscError(error)
            self.handle = handle
            self.size = self.dll.nod_disc_size(handle)
            self.backend = "standalone libnod"
        try:
            self.header = self.read(0, 0x440)
            if self.header[0x1C:0x20] != b"\xc2\x33\x9f\x3d":
                raise DiscError("This prototype supports GameCube disc images.")
            self.files, self.identity = self._fst()
        except BaseException:
            self.close()
            raise

    def read(self, offset, size):
        if offset < 0 or size < 0 or offset + size > self.size or size > 256 * 1024 * 1024:
            raise DiscError("Disc read outside bounds or above the 256 MiB read limit")
        if self.file:
            self.file.seek(offset)
            data = self.file.read(size)
        else:
            if self.dll.nod_seek(self.handle, offset, 0) < 0:
                raise DiscError("Disc seek failed")
            buf = ctypes.create_string_buffer(size)
            done = 0
            while done < size:
                n = self.dll.nod_read(self.handle, ctypes.byref(buf, done), size - done)
                if n <= 0:
                    raise DiscError("Disc read failed")
                done += n
            data = buf.raw
        if len(data) != size:
            raise DiscError("Truncated disc read")
        return data

    def _fst(self):
        dol, offset, size = struct.unpack_from(">III", self.header, 0x420)
        if not 12 <= size <= 32 * 1024 * 1024:
            raise DiscError("Invalid FST size")
        data = self.read(offset, size)
        kind, parent, count = struct.unpack_from(">III", data)
        if kind >> 24 != 1 or parent or not 1 <= count <= 200000 or count * 12 > size:
            raise DiscError("Invalid FST root/count")
        strings = count * 12
        stack = [("", count, 0)]
        files = []
        seen = set()
        for i in range(1, count):
            while stack and i >= stack[-1][1]:
                stack.pop()
            if not stack:
                raise DiscError("Invalid FST directory nesting")
            tag, start, length = struct.unpack_from(">III", data, i * 12)
            string = strings + (tag & 0xFFFFFF)
            end = data.find(b"\0", string)
            if string >= size or end < string or end - string > 1024:
                raise DiscError("Invalid FST filename")
            name = data[string:end].decode("latin-1")
            if not name or name in (".", "..") or any(c in name for c in "/\\\0"):
                raise DiscError("Unsafe FST filename")
            path = "/".join([x[0] for x in stack if x[0]] + [name])
            if path in seen:
                raise DiscError("Duplicate FST path")
            seen.add(path)
            if tag >> 24:
                if tag >> 24 != 1 or start != stack[-1][2] or not i < length <= stack[-1][1]:
                    raise DiscError("Invalid FST directory range/parent")
                stack.append((name, length, i))
            else:
                if start + length > self.size:
                    raise DiscError("FST file extends beyond disc")
                files.append({"path": path, "offset": start, "size": length, "fst_index": i})
        region = {b"P": "pal", b"E": "usa", b"J": "japan"}.get(self.header[3:4], "unknown")
        identity = {
            "disc_id": self.header[:6].decode("ascii", "replace"), "revision": self.header[7],
            "title": self.header[0x20:0x60].split(b"\0")[0].decode("ascii", "replace"),
            "region": region, "logical_bytes": self.size, "backend": self.backend,
            "fst_sha256": hashlib.sha256(data).hexdigest(), "header_sha256": hashlib.sha256(self.header).hexdigest(),
            "dol_offset": dol, "fst_offset": offset, "fst_size": size,
        }
        # PSO Episode III (GPS) opens fully; PSO Episode I&II (GPO, Plus included) opens in the limited mode
        # (game_profiles). Episode III identities keep exactly their old keys, so existing indexes and caches stay valid.
        from . import game_profiles
        game = game_profiles.game_of(identity["disc_id"])
        if game is None:
            raise DiscError("Not a supported PSO disc (expected a PSO Episode III (GPS) or Episode I&II (GPO) game ID)")
        if game == "ep12":
            identity["game"] = game
            identity["dol_sha256"] = game_profiles.dol_sha256(files, self.read)
            profile = game_profiles.describe(identity)
            identity.update(build=profile["build"], build_label=profile["label"], plus=profile["plus"],
                            verified=profile["verified"])
        return files, identity

    def close(self):
        if self.file:
            self.file.close()
            self.file = None
        if self.handle:
            self.dll.nod_free(self.handle)
            self.handle = None
        if hasattr(self, "_directory"):
            self._directory.close()
            del self._directory

    def __enter__(self):
        return self

    def __exit__(self, *_):
        self.close()
