"""Disposable, per-user disc indexes. Source images are always read-only."""
from __future__ import annotations

import gzip
import hashlib
import json
import os
from pathlib import Path
import tempfile
import time
import zlib

from . import VERSION
from .catalog import CAPABILITIES, Cancelled, scan
from .disc import Disc

MAX_JSON = 128 * 1024 * 1024
CACHE_SCHEMA = 1


def default_directory():
    if os.name == "nt":
        return Path(os.environ.get("LOCALAPPDATA", Path.home() / "AppData/Local")) / "CaelumModkit/index"
    return Path(os.environ.get("XDG_CACHE_HOME", Path.home() / ".cache")) / "CaelumModkit/index"


def parser_fingerprint():
    digest = hashlib.sha256()
    for name in ("catalog.py", "disc.py", "formats.py", "quest_sets.py", "scan_codec.py", "scan_codec.cpp", "index_cache.py",
                 "game_profiles.py", "game_profiles.json"):
        digest.update(Path(__file__).with_name(name).read_bytes())
    return digest.hexdigest()


def source_stamp(path):
    info = path.stat()
    return [info.st_size, info.st_mtime_ns, info.st_ctime_ns, info.st_dev, info.st_ino]


def check_cancel(cancel):
    if cancel and cancel.is_set():
        raise Cancelled("Scan cancelled; previous complete report retained")


def cache_path(path, directory):
    key = hashlib.sha256(os.path.normcase(str(path)).encode("utf-8")).hexdigest()
    return Path(directory) / (key + ".json.gz")


def write_cache(path, envelope, cancel):
    path.parent.mkdir(parents=True, exist_ok=True)
    handle, temporary = tempfile.mkstemp(prefix=path.name + ".", suffix=".tmp", dir=path.parent)
    try:
        with os.fdopen(handle, "wb") as stream:
            with gzip.GzipFile(fileobj=stream, mode="wb", compresslevel=1, mtime=0) as compressed:
                compressed.write(json.dumps(envelope, ensure_ascii=True, separators=(",", ":")).encode("utf-8"))
            stream.flush()
            os.fsync(stream.fileno())
        check_cancel(cancel)
        os.replace(temporary, path)
    finally:
        if os.path.exists(temporary):
            os.unlink(temporary)


def validate_report(report, source, identity):
    if (report["schema"] != 1 or report["complete"] is not True
            or report["source"] != str(source) or report["identity"] != identity
            or not isinstance(report["assets"], list)
            or len(report["assets"]) != report["assets_count"]
            or len(report["assets"]) > 150000):
        raise ValueError("Invalid cached index")
    for i, asset in enumerate(report["assets"]):
        if (asset["id"] != i or not asset["locator"]
                or (asset["parent"] is not None and not 0 <= asset["parent"] < i)):
            raise ValueError("Invalid cached asset")
        for key in ("name", "kind", "category", "depth", "status", "size", "sha256"):
            asset[key]
    for key in ("files_count", "issues", "elapsed_seconds", "categories", "formats", "representatives"):
        report[key]


def load_index(path, progress=None, cancel=None, *, force=False, cache_dir=None):
    """Use a complete matching cache, otherwise scan. Cache failures are nonfatal."""
    started = time.monotonic()
    source = Path(path).resolve()
    check_cancel(cancel)
    stamp = source_stamp(source)
    with Disc(source) as disc:
        identity = disc.identity
    fingerprint = parser_fingerprint()
    target = cache_path(source, cache_dir if cache_dir is not None else default_directory())
    if not force:
        try:
            if target.stat().st_size > MAX_JSON:
                raise ValueError("Oversized index cache")
            with gzip.open(target, "rb") as stream:
                data = stream.read(MAX_JSON + 1)
            if len(data) > MAX_JSON:
                raise ValueError("Oversized decoded index")
            cached = json.loads(data)
            if (cached["cache_schema"] != CACHE_SCHEMA or cached["parser"] != fingerprint
                    or cached["source_stamp"] != stamp):
                raise ValueError("Stale index")
            report = cached["report"]
            validate_report(report, source, identity)
            check_cancel(cancel)
            if source_stamp(source) != stamp:
                raise ValueError("Source changed while loading index")
            report["tool_version"] = VERSION
            report["capabilities"] = CAPABILITIES
            report["index_cache"] = {"hit": True, "seconds": round(time.monotonic() - started, 3)}
            return report
        except (OSError, EOFError, ValueError, KeyError, TypeError, OverflowError, zlib.error):
            pass
    check_cancel(cancel)
    report = scan(source, progress, cancel)
    check_cancel(cancel)
    warning = None
    if source_stamp(source) == stamp:
        try:
            write_cache(target, {"cache_schema": CACHE_SCHEMA, "parser": fingerprint,
                                 "source_stamp": stamp, "report": report}, cancel)
        except OSError as error:
            warning = "Index cache could not be saved: " + str(error)
    else:
        warning = "Source changed; index was not cached"
    report["index_cache"] = {"hit": False, "seconds": round(time.monotonic() - started, 3), "warning": warning}
    return report
