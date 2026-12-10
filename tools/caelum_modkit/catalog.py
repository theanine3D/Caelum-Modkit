"""Disc inventory and reproducible locators; all source access is read-only."""
from __future__ import annotations

import collections
import hashlib
import json
import os
import struct
import tempfile
import time
from pathlib import Path, PurePosixPath

from . import VERSION
from .disc import Disc
from .formats import LIMIT, FormatError, ascii_fold, bml_decode, children, classify, prs_decode, span, pae_payload


CAPABILITIES = [
    {"format": "Disc/FST", "read": "validated read-only FST; ISO/GCM and standalone libnod", "write": "nothing: the disc is never written; every change goes into the project and its modpack ZIP", "gate": "Never write the source image"},
    {"format": "PRS / V2 encrypted PRS", "read": "bounded expansion; framing/size validation", "write": "rewrapped automatically around edited contents (encrypted files keep their seed)", "gate": "Region-specific files stay bound to their region"},
    {"format": "GVM/GVRT", "read": "native GVM codec and PNG preview, including supported internal palettes", "write": "replace textures with PNGs (Textures tab, glTF imports); model replacements add new textures to the bank", "gate": "Power-of-two sides; CMPR is lossy (alpha cut at 128); palettes and mipmaps are kept, not re-encoded"},
    {"format": "GSL", "read": "named sector table (Episode I&II area, set and item archives)", "write": "rebuilt around edited members; same-name copies follow the edit", "gate": "254 members, 31-character names, 2,048-byte sectors"},
    {"format": "AFS", "read": "bounded member tables and recursive expansion", "write": "rebuilt around edited members (character textures, item models and textures)", "gate": "64 MiB; ordered sector layout; opaque gaps preserved or rejected"},
    {"format": "BML", "read": "bounded member tables and recursive expansion", "write": "rebuilt around edited model, texture and motion members", "gate": "Members must fit the game's BML read buffers (checked before writing)"},
    {"format": "Ninja/GJ/model REL", "read": "geometry, skinning and texture lists; textured 3D preview", "write": "shape, UV and face edits through glTF (characters, NPCs); full replacement of props, field NPCs, creature and item models", "gate": "Skinned models keep their skeleton; texture lists grow with their bank"},
    {"format": "Scene render/set/collision REL", "read": "fmt2 sections/instances, one GLB with collision, lighting, fog and texture animation", "write": "Scene GLB import: textures, vertex colours, UVs, positions, reshaped / new / deleted objects, collision, lighting and fog", "gate": "Game-checked on PAL scenes; quest-spawned objects live in placement sets (Quests)"},
    {"format": "Motion / PAE / TAM", "read": "player, town NPC and meka motions; PAE embedded GVMs; texture animation", "write": "motions through character / NPC glTF imports; PAE textures; texture animation through the scene GLB", "gate": "Motions keep their bone count and frame layout; PAE bank size unchanged"},
    {"format": "ADX/ACX/MusyX/Sofdec", "read": "stream headers/bank discovery; built-in player", "write": "Import WAV for music, voice and jingles; sound-effect samples; loop points", "gate": "16-bit PCM at the stream's rate and channels (FFmpeg converts others); Sofdec movies read-only"},
    {"format": "Cards", "games": ("ep3",), "read": "700 x 0x128 records and complete sentinel/tail", "write": "stats, names and existing ability slots (Edit → Card Stats…); models through the Creatures and Items tabs", "gate": "IDs read-only; no new ability slots or cards"},
    {"format": "NPC appearances", "games": ("ep3",), "read": "documented 0x50 records; assembled with the game's loader routines", "write": "textures, hair/cap shapes and proportion shape keys through Character glTF; new NPCs in the free NPC slots", "gate": "The records themselves (part choices, colours) are read-only"},
    {"format": "AIPrm personalities", "games": ("ep3",), "read": "30 verified named/faction record sets; signed parameters and recipe references", "write": "score/strategy/probability parameters; source-region-bound raw override", "gate": "Combo references, names, faction and record ordering read-only; full battle/planner acceptance pending"},
    {"format": "Other battle/parameter tables", "read": "profile-based discovery; existing validators", "write": "export raw only", "gate": "Typed schemas, counts, IDs and pointer fixups not written yet"},
    {"format": "Battle map grids/index", "games": ("ep3",), "read": "156 indexed maps per language; pinned PAL E/F/G/J/S and USA/Japan E/J", "write": "floor/blocked cells, start tiles and random spots with paired index updates", "gate": "Border/special cells, dimensions, cameras and text read-only"},
    {"format": "Map battle rules", "games": ("ep3",), "read": "20-byte map-specific default table", "write": "12 bounded existing override fields; inherit preserved; normal region-bound map PRS", "gate": "All-inherit maps, dialogue and reserved bytes read-only"},
    {"format": "Map CPU opponents", "games": ("ep3",), "read": "three stock deck/AI slots and CPU player mapping", "write": "15-byte names; same-faction Story Character swaps and card pools; global/embedded AI selection and map AI tables", "gate": "Existing 24 normal SC identities only; levels, player layout and boss/special decks read-only"},
    {"format": "TextCard", "games": ("ep3",), "read": "pinned PAL/USA/Japan E/F/G/J/S files; 753 IDs plus sentinel/trailer", "write": "existing translated pages; stock tokens/newlines and per-run byte budgets; region-bound raw overrides", "gate": "Observed glyphs only; no new pages or translations"},
    {"format": "Other text/quests", "games": ("ep3",), "read": "UI, dice, status and shop text; chapter scripts, dialogue, descriptors and placement sets", "write": "UI / dice / status / shop text; quest scripts (assembled), dialogue, chapter descriptors, placements, new chapters", "gate": "Glyphs the fonts have; script labels and relocation checked when assembling"},
]
# Episode I&II rows in place of the Episode III ones the game does not have (cards, battle maps, card text) or that
# read differently there; the other rows hold for both games.
CAPABILITIES_EP12 = [
    {"format": "NPC appearances", "read": "documented 0x50 records of npcplayerchar.dat / gameshowchar.dat; assembled with this build's loader tables", "write": "textures, hair/cap shapes and proportion shape keys through Character glTF", "gate": "The records themselves (part choices, colours) are read-only"},
    {"format": "Quests", "read": "quest and area scripts (Episode I&II opcode table), dialogue, placement sets and quest placement files", "write": "quest scripts (assembled), dialogue, placements", "gate": "Script labels and relocation checked when assembling"},
    {"format": "Creatures and items", "read": "enemy and boss archives of the game's resource descriptors; ItemPMT weapons, shields and mags", "write": "model, texture and motion replacement through glTF", "gate": "Unanimated GX items only by Replace Item Model; parameter tables read-only"},
]


def capabilities(game):
    """The Audit tab's format rows for a game ('ep3' / 'ep12')."""
    if game != "ep12":
        return CAPABILITIES
    rows = [c for c in CAPABILITIES if "ep12" in c.get("games", ("ep3", "ep12"))]
    return rows + CAPABILITIES_EP12


class Cancelled(Exception):
    pass


def atomic_json(path, value):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    handle, temporary = tempfile.mkstemp(prefix=path.name + ".", suffix=".tmp", dir=path.parent)
    try:
        with os.fdopen(handle, "w", encoding="utf-8") as stream:
            json.dump(value, stream, indent=2, ensure_ascii=True)
            stream.write("\n")
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(temporary, path)
    finally:
        if os.path.exists(temporary):
            os.unlink(temporary)


def scan(path, progress=None, cancel=None):
    started = time.monotonic()
    assets, issues = [], []
    expanded_total = 0
    expand_gsl = False   # GSL archives open up on Episode I&II discs only (formats.children)
    def check():
        if cancel and cancel.is_set():
            raise Cancelled("Scan cancelled; previous complete report retained")
    def discover(name, payload, locator, parent, depth):
        nonlocal expanded_total
        check()
        if len(assets) >= 150000:
            raise FormatError("Asset count limit reached")
        # inside: the disc file a nested asset comes from (Episode I&II placement sets are GSL members named like files)
        info = classify(name, payload[:1024], len(payload), inside=locator[0]["path"] if depth else None)
        if expand_gsl and info["kind"] == "Unused Episode I/II quest list":   # on an Episode I&II disc they are used
            info = dict(info, kind="Offline quest list", category="Quests", evidence="QtOff*: the offline quest / challenge lists")
        digest = hashlib.sha256(payload).hexdigest()
        item = {"id": len(assets), "name": name, "size": len(payload), "sha256": digest,
                "locator": locator, "parent": parent, "depth": depth, "status": "Discovered; read-only", **info}
        assets.append(item)
        if depth >= 8:
            issues.append({"asset": item["id"], "message": "Nested expansion depth limit reached"})
            return
        try:
            for childname, step, decoded in children(name, payload, gsl=expand_gsl and depth == 0):
                check()
                expanded_total += len(decoded)
                if expanded_total > 1024 * 1024 * 1024:
                    raise FormatError("Total decoded-byte budget reached (1 GiB)")
                discover(childname, decoded, locator + [step], item["id"], depth + 1)
                item["status"] = "Container parsed; read-only"
                if step.get("op") == "prs" and item["kind"] == "Data (schema unresolved)":
                    # a PRS-compressed archive member (card pictures, story character textures): its decoded
                    # contents are listed in their own tab, the compressed wrapper only in Files
                    item["kind"], item["category"], item["evidence"] = "PRS wrapper", "Files", "decoded member"
        except (FormatError, ValueError, IndexError, OverflowError, struct.error) as error:
            item["status"] = "Partial / parse issue"
            issues.append({"asset": item["id"], "message": str(error)})
    with Disc(path) as disc:
        from .game_profiles import game_of
        expand_gsl = game_of(disc.identity) == "ep12"
        before = disc.path.stat()
        for i, entry in enumerate(disc.files):
            check()
            name, size, offset = entry["path"], entry["size"], entry["offset"]
            locator = [{"op": "file", **entry}]
            if size <= LIMIT:
                discover(name, disc.read(offset, size), locator, None, 0)
            else:
                digest = hashlib.sha256()
                for start in range(0, size, 4 << 20):
                    check()
                    digest.update(disc.read(offset + start, min(4 << 20, size - start)))
                assets.append({"id": len(assets), "name": name, "size": size, "sha256": digest.hexdigest(),
                               "locator": locator, "parent": None, "depth": 0,
                               "status": "Header inspected; deep scan over 64 MiB limit",
                               **classify(name, disc.read(offset, min(size, 1024)), size)})
                parent_id = len(assets) - 1
                if disc.read(offset, 4) == b"AFS\0":
                    count = int.from_bytes(disc.read(offset + 4, 4), "little")
                    if 0 < count <= 8192 and 8 + count * 8 <= size:
                        table = disc.read(offset + 8, count * 8)
                        for ordinal in range(count):
                            check()
                            off, length = struct.unpack_from("<II", table, ordinal * 8)
                            if off < 8 + count * 8 or off + length > size or length > LIMIT:
                                issues.append({"asset": parent_id, "message": f"AFS member {ordinal} invalid or over member budget"})
                                continue
                            step = {"op": "slice", "offset": off, "size": length, "ordinal": ordinal}
                            discover(f"member_{ordinal:04d}.bin", disc.read(offset + off, length), locator + [step], parent_id, 1)
                        assets[parent_id]["status"] = "Streamed AFS table parsed; read-only"
                    else:
                        issues.append({"asset": parent_id, "message": "Invalid large AFS table"})
                else:
                    issues.append({"asset": parent_id, "message": "Deep expansion skipped: file exceeds 64 MiB per-resource budget"})
            if progress:
                progress(i + 1, len(disc.files), name)
        after = disc.path.stat()
        if (before.st_size, before.st_mtime_ns) != (after.st_size, after.st_mtime_ns):
            raise FormatError("Source image changed during scan")
        identity = disc.identity
        basename = collections.defaultdict(list)
        for entry in disc.files:
            basename[ascii_fold(PurePosixPath(entry["path"]).name)].append(entry["path"])
        collisions = {k: v for k, v in basename.items() if len(v) > 1}
    counts = collections.Counter(x["category"] for x in assets)
    kinds = collections.Counter(x["kind"] for x in assets)
    representatives = {}
    for asset in assets:
        key = asset["category"] + " / " + asset["kind"]
        if key not in representatives and asset["size"] <= LIMIT:
            representatives[key] = asset["id"]
    return {"schema": 1, "tool_version": VERSION, "complete": True, "source": str(Path(path).resolve()),
            "identity": identity, "files_count": sum(x["depth"] == 0 for x in assets),
            "assets_count": len(assets), "categories": dict(counts), "formats": dict(kinds),
            "unrecognized_count": sum(x["evidence"] == "unrecognized" for x in assets),
            "expanded_bytes": expanded_total, "issues": issues, "basename_collisions": collisions,
            "capabilities": CAPABILITIES, "representatives": representatives, "assets": assets,
            "elapsed_seconds": round(time.monotonic() - started, 3),
            "limits": {"resource_bytes": LIMIT, "total_expanded_bytes": 1 << 30, "depth": 8, "assets": 150000},
            "source_stat_unchanged": True}


def resolve(report, asset_id, *, fresh=False):
    if report["assets"][asset_id].get("clone_template") is not None:
        # a custom character's BML (Project.add_clone): its stock is the disc file it copies
        return resolve(report, report["assets"][asset_id]["clone_template"], fresh=fresh)
    if report["assets"][asset_id]["locator"][0].get("new"):
        raise FormatError("This file is added by the project; it has no copy on the disc (read it through the project)")
    if fresh:
        return resolve_uncached(report, asset_id)
    from .asset_service import service
    return service.resolve(report, asset_id, limit=LIMIT)


def resolve_uncached(report, asset_id):
    asset = report["assets"][asset_id]
    steps = asset["locator"]
    with Disc(report["source"]) as disc:
        for key in ("disc_id", "revision", "fst_sha256", "header_sha256"):
            if disc.identity[key] != report["identity"][key]:
                raise FormatError("Source identity changed; rescan before exporting or previewing")
        first = steps[0]
        start = 1
        if first["size"] > LIMIT:
            if len(steps) < 2 or steps[1]["op"] != "slice" or steps[1]["size"] > LIMIT or steps[1]["offset"] + steps[1]["size"] > first["size"]:
                raise FormatError("This resource is above the prototype's 64 MiB preview/export limit")
            data = disc.read(first["offset"] + steps[1]["offset"], steps[1]["size"])
            start = 2
        else:
            data = disc.read(first["offset"], first["size"])
    for step in steps[start:]:
        if step["op"] == "slice": data = span(data, step["offset"], step["size"])
        elif step["op"] == "prs": data = prs_decode(data, step["start"])[0]
        elif step["op"] == "bml":
            raw = span(data, step["offset"], step["size"])
            data = bml_decode(raw, step["expected"])
        elif step["op"] == "encrypted_prs":
            from psocrypt import V2
            data = prs_decode(V2(int.from_bytes(data[4:8], "big")).crypt(data[8:]))[0]
        elif step["op"] == "pae": data = pae_payload(data)
        else: raise FormatError("Unknown locator operation")
    if hashlib.sha256(data).hexdigest() != asset["sha256"]:
        raise FormatError("Asset bytes changed since inventory; rescan required")
    return data


def export_corpus(report, destination):
    """Exact local samples with hash/locator manifest; never embedded in release."""
    destination = Path(destination).resolve()
    if destination == Path(report["source"]).resolve() or destination.exists():
        raise FormatError("Choose a new corpus directory")
    destination.mkdir(parents=True)
    manifest = []
    try:
        for label, asset_id in report["representatives"].items():
            asset = report["assets"][asset_id]
            data = resolve(report, asset_id)
            filename = f"{asset_id:06d}_{asset['sha256'][:16]}.bin"
            (destination / filename).write_bytes(data)
            manifest.append({"label": label, "file": filename, "asset": asset_id, "sha256": asset["sha256"], "locator": asset["locator"]})
        atomic_json(destination / "corpus.json", {"identity": report["identity"], "samples": manifest, "private_game_data": True})
    except BaseException:
        (destination / "INCOMPLETE.txt").write_text("Corpus export did not complete; do not treat it as verified.")
        raise
    return manifest
