"""Server modpacks (pso_ep3_server_modpacks.md): turn a built modpack ZIP into one that only the named servers can
unlock. The container (header, index, file names) is written here; sealing uses the game's own code through the native
library (server_pack_lib.cpp -> bin/server_pack.dll / libserver_pack.so), so the bytes match what Caelum and Teaserv
read (caelum/shared/server_pack.hpp: write_header, write_index, entry_name, seal).

The project keeps one pack id and pack key (server-pack.key in the project folder), so rebuilding a pack keeps the
line the server admin put in caelum-server-keys.txt; only the SHA-256 in the server's mod list changes."""
import ctypes as C
import os
import re
import secrets
import tempfile
import zipfile
import zlib
from pathlib import Path

HEADER_FILE = "caelum_server_pack.txt"
INDEX_FILE = "caelum_server_pack.idx"
KEY_FILE = "server-pack.key"
_lib = None


class ServerPackError(Exception):
    pass


def library():
    global _lib
    if _lib is None:
        name = "server_pack.dll" if os.name == "nt" else "libserver_pack.so"
        path = Path(__file__).parent / "bin" / name
        if not path.exists():
            from .native import BUILD_HINT
            raise ServerPackError(f"The server modpack helper ({name}) is missing. {BUILD_HINT}.")
        lib = C.CDLL(str(path))
        for fn in (lib.sp_seal, lib.sp_open):
            fn.argtypes = [C.c_char_p, C.c_char_p, C.c_char_p, C.c_size_t, C.c_char_p, C.c_size_t, C.c_char_p]
            fn.restype = C.c_int
        lib.sp_identity_public.argtypes = [C.c_char_p, C.c_char_p]
        lib.sp_identity_public.restype = None
        _lib = lib
    return _lib


def seal(key, pack_id, label, plain):
    out = C.create_string_buffer(len(plain) + 40)
    lab = label.encode()
    if library().sp_seal(key, pack_id, lab, len(lab), plain, len(plain), out) != 0:
        raise ServerPackError("Sealing failed")
    return out.raw


def open_blob(key, pack_id, label, blob):
    if len(blob) < 40:
        raise ServerPackError("Damaged server modpack file")
    out = C.create_string_buffer(len(blob) - 40 or 1)
    lab = label.encode()
    if library().sp_open(key, pack_id, lab, len(lab), blob, len(blob), out) != 0:
        raise ServerPackError("Server modpack file does not match its key")
    return out.raw[:len(blob) - 40]


def identity_public(seed):
    out = C.create_string_buffer(32)
    library().sp_identity_public(seed, out)
    return out.raw


def parse_server_keys(text):
    """Server public keys (64 hex digits each), separated by commas, spaces or new lines. Blank = not a server pack."""
    keys = [k.lower() for k in re.split(r"[\s,;]+", text.strip()) if k]
    for k in keys:
        if not re.fullmatch("[0-9a-f]{64}", k):
            raise ServerPackError(f"A server public key is 64 hex digits (0-9, a-f): {k[:20]}…" if len(k) > 20 else
                                  f"A server public key is 64 hex digits (0-9, a-f): {k}")
    if len(keys) > 16:
        raise ServerPackError("At most 16 server public keys")
    if len(set(keys)) != len(keys):
        raise ServerPackError("A server public key is listed twice")
    return keys


def project_key(root):
    """(pack id, pack key) of a project, made on first use. The file is secret: it unlocks the pack."""
    path = Path(root) / KEY_FILE
    if path.exists():
        fields = dict(line.split("=", 1) for line in path.read_text(encoding="utf-8").split() if "=" in line)
        try:
            pack_id, key = bytes.fromhex(fields["id"]), bytes.fromhex(fields["key"])
        except (KeyError, ValueError):
            raise ServerPackError(f"{path} is damaged; restore it from a backup (the server's key line has the same values)")
        if len(pack_id) != 16 or len(key) != 32:
            raise ServerPackError(f"{path} is damaged; restore it from a backup")
        return pack_id, key
    pack_id, key = secrets.token_bytes(16), secrets.token_bytes(32)
    fd, temporary = tempfile.mkstemp(dir=root, suffix=".key.tmp")
    with os.fdopen(fd, "w", encoding="utf-8", newline="\n") as f:
        f.write("# Caelum server modpack key of this project. Keep it secret and back it up: the server needs it to\n"
                "# unlock the pack, and a lost key means the pack can never be unlocked again.\n"
                f"id={pack_id.hex()}\nkey={key.hex()}\n")
    os.replace(temporary, path)
    return pack_id, key


def key_line(pack_id, key, name):
    """The line for Teaserv's system/caelum-server-keys.txt."""
    return f"{pack_id.hex()} {key.hex()} {name}"


def build(plain_zip, target, servers, pack_id, key, progress=None):
    """Write target from the built plain modpack: mod.txt plain, every other file raw-deflated when that is smaller and
    sealed, the sealed index last. Every file is opened again and compared before the file is published; an older file
    of that name is replaced then, in one step."""
    target = Path(target)
    if target.is_dir():
        raise ServerPackError(f"{target.name} is a folder; choose another file name")
    header = f"CSPK1\nid={pack_id.hex()}\nservers={','.join(servers)}\n".encode()
    files = [(HEADER_FILE, header)]
    index_lines = []
    with zipfile.ZipFile(plain_zip) as source:
        infos = [i for i in source.infolist() if not i.is_dir()]
        sealed_count = 0
        for number, info in enumerate(infos):
            data = source.read(info)
            if info.filename.lower() == "mod.txt":
                files.insert(1, ("mod.txt", data))
                continue
            if progress:
                progress(number / max(1, len(infos)), info.filename)
            c = zlib.compressobj(9, zlib.DEFLATED, -15, 9)
            packed = c.compress(data) + c.flush()
            method = 8 if len(packed) < len(data) else 0
            payload = packed if method == 8 else data
            files.append((f"data/{sealed_count:06d}.bin", seal(key, pack_id, str(sealed_count), payload)))
            index_lines.append(f"{sealed_count}\t{method}\t{len(data)}\t{info.filename}\n")
            sealed_count += 1
    files.append((INDEX_FILE, seal(key, pack_id, "index", "".join(index_lines).encode("utf-8"))))
    target.parent.mkdir(parents=True, exist_ok=True)
    fd, temporary = tempfile.mkstemp(dir=target.parent, suffix=".zip.tmp")
    os.close(fd)
    try:
        with zipfile.ZipFile(temporary, "w", zipfile.ZIP_STORED, allowZip64=False) as archive:
            for name, data in files:
                info = zipfile.ZipInfo(name, (2026, 1, 1, 0, 0, 0))
                info.compress_type = zipfile.ZIP_STORED
                info.external_attr = 0o100644 << 16
                archive.writestr(info, data)
        if Path(temporary).stat().st_size > 1 << 30:
            raise ServerPackError("Pack exceeds runtime ZIP size limit")
        check(temporary, plain_zip, pack_id, key)
        try:
            os.replace(temporary, target)
        except PermissionError:
            raise ServerPackError(f"{target.name} is open in another program; close it there and build again") from None
    finally:
        Path(temporary).unlink(missing_ok=True)
    return target


def read(server_zip, key):
    """{path: bytes} of a server modpack opened with its key (mod.txt included)."""
    with zipfile.ZipFile(server_zip) as archive:
        text = archive.read(HEADER_FILE).decode()
        fields = dict(line.split("=", 1) for line in text.splitlines()[1:] if "=" in line)
        if text.splitlines()[0] != "CSPK1":
            raise ServerPackError("Not a server modpack")
        pack_id = bytes.fromhex(fields["id"])
        out = {"mod.txt": archive.read("mod.txt")}
        index = open_blob(key, pack_id, "index", archive.read(INDEX_FILE)).decode("utf-8")
        for line in index.splitlines():
            number, method, size, path = line.split("\t", 3)
            data = open_blob(key, pack_id, number, archive.read(f"data/{int(number):06d}.bin"))
            if method == "8":
                data = zlib.decompress(data, -15)
            if len(data) != int(size):
                raise ServerPackError(f"Size mismatch: {path}")
            out[path] = data
    return out


def check(server_zip, plain_zip, pack_id, key):
    with zipfile.ZipFile(plain_zip) as source:
        plain = {i.filename: source.read(i) for i in source.infolist() if not i.is_dir()}
    sealed = read(server_zip, key)
    if sealed != plain:
        raise ServerPackError("The server modpack does not match the built pack")
